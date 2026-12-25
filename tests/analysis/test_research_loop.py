"""Deterministic offline tests for the Milestone 7.2G R9 research loop.

The loop is exercised with synthetic research state and pure fake adapters: no network, AI or provider
imports. The suite covers gap collection/status, the VOI heuristic, deterministic VOI ordering, every
material stopping criterion, metamorphic invariants (order, dedupe, threshold monotonicity, deep-vs-quick
budgets, hard budget clamping) and replay determinism.
"""

from __future__ import annotations

import json
import unittest
from dataclasses import replace
from datetime import UTC, datetime

from invest.analysis.research_loop import (
    DEFAULT_MATERIALITY_PRIOR,
    STAGE_MATERIALITY_PRIORS,
    VOI_FORMULA_VERSION,
    ResearchGap,
    ResearchPolicy,
    collect_research_gaps,
    research_policy_for_depth,
    run_research_loop,
    score_research_gap,
)
from invest.errors import ValidationError

AS_OF = datetime(2026, 12, 1, tzinfo=UTC)


def _evidence(evidence_id: str, text: str | None = None) -> dict:
    return {"evidence_id": evidence_id, "kind": "filing_excerpt", "text": text or f"evidence {evidence_id}", "provider": "test"}


def _policy(**overrides) -> ResearchPolicy:
    values = {
        "objectives": (),
        "min_material_voi": 0.01,
        "max_actions": 8,
        "max_http_requests": 20,
        "max_document_bytes": 1_000_000,
        "max_ai_cost_eur": 1.0,
        "max_actions_per_gap": 2,
        "depth": "custom",
    }
    values.update(overrides)
    return ResearchPolicy(**values)


def _yielding_adapter(prefix: str = "EV", *, requests: int = 1, cost_eur: float = 0.0, cache_hit: bool = False, updates: dict | None = None, resolved: bool = False):
    def adapter(gap: ResearchGap, state: dict, budget: dict) -> dict:
        del state, budget
        return {
            "evidence": [_evidence(f"{prefix}-{gap.gap_id}")],
            "new_usable_evidence_count": 1,
            "requests": requests,
            "cost_eur": cost_eur,
            "cache_hit": cache_hit,
            "resolved": resolved,
            "error": None,
            "state_updates": dict(updates or {}),
        }

    return adapter


def _gap_pair_state(news_impact: float, geopolitical_impact: float) -> dict:
    return {
        "company_id": "testco",
        "news": {"items": []},
        "geopolitical": {"risk_evidence": []},
        "gap_inputs": {
            "news": {"impact_low": news_impact, "uncertainty": 1.0, "resolvability": 1.0},
            "geopolitical": {"impact_low": geopolitical_impact, "uncertainty": 1.0, "resolvability": 1.0},
        },
    }


def _news_state(impact: float = 0.5) -> dict:
    return {"company_id": "testco", "news": {"items": []}, "gap_inputs": {"news": {"impact_low": impact, "uncertainty": 1.0, "resolvability": 1.0}}}


def _full_state() -> dict:
    """Synthetic state exercising every gap family with mixed statuses."""
    return {
        "company_id": "testco",
        "classification": {
            "archetype": "operating company",
            "confidence": 0.5,
            "ambiguity": {"status": "material_conflict", "competing_archetypes": ["operating company", "commodity producer"]},
        },
        "guidance": {"available": True, "by_metric": {"revenue": {"evidence_ids": ["G1"]}}},
        "peers": {"peer_metrics": {"PEER1": {"included": True}}, "baskets": {"direct": {"adequate": True}}, "refusals": []},
        "dependencies": {
            "dependencies": [
                {"edge_id": "e1", "quantified": True, "evidence_ids": ["D1"]},
                {"edge_id": "e2", "quantified": False, "evidence_ids": ["D2"]},
            ],
            "coverage": {"accepted_edges": 2, "quantitative_edges": 1, "qualitative_factor_ids": ["fx"]},
            "material_driver_candidates": [{"factor_id": "fx", "score": 2}],
        },
        "accounting_bridge": {"applies_to_forecast": False, "limitation": "content investment not fully reconstructed"},
        "segmentation": {"approach": "consolidated", "reason": "insufficient_segment_evidence"},
        "research": {
            "geopolitical_and_regulatory_exposure": {"risk_evidence": []},
            "news_and_material_developments": {"items": []},
        },
    }


class PresetTests(unittest.TestCase):
    """Depth preset thresholds and override validation."""

    def test_depth_presets_and_budget_overrides(self):
        quick = research_policy_for_depth("quick")
        self.assertEqual(quick.depth, "quick")
        self.assertEqual(quick.objectives, ("decision_blockers", "peers", "news"))
        self.assertEqual(quick.min_material_voi, 0.02)
        self.assertEqual(quick.max_actions, 4)

        standard = research_policy_for_depth("standard")
        self.assertEqual(standard.min_material_voi, 0.01)
        self.assertEqual(standard.max_actions, 8)
        for stage in ("operating_drivers", "segments", "dependencies"):
            self.assertIn(stage, standard.objectives)

        deep = research_policy_for_depth("deep")
        self.assertEqual(deep.min_material_voi, 0.005)
        self.assertEqual(deep.max_actions, 12)
        for stage in ("geopolitical", "corroboration"):
            self.assertIn(stage, deep.objectives)

        custom = research_policy_for_depth("deep", budget_overrides={"max_actions": 20, "max_http_requests": 5})
        self.assertEqual(custom.max_actions, 20)
        self.assertEqual(custom.max_http_requests, 5)
        self.assertEqual(custom.depth, "deep")

        with self.assertRaises(ValidationError):
            research_policy_for_depth("unknown")
        with self.assertRaises(ValidationError):
            research_policy_for_depth("quick", budget_overrides={"not_a_policy_field": 1})


class GapCollectionTests(unittest.TestCase):
    """Gap registry construction, statuses and order invariance."""

    def test_collects_every_gap_family_with_status(self):
        gaps = {gap.gap_id: gap for gap in collect_research_gaps(_full_state(), as_of=AS_OF)}
        self.assertEqual(
            set(gaps),
            {
                "classification_ambiguity",
                "guidance",
                "peers",
                "dependencies",
                "operating_drivers",
                "segment_accounting",
                "geopolitical_exposure",
                "news_and_events",
            },
        )
        self.assertEqual(gaps["classification_ambiguity"].status, "open")
        self.assertTrue(gaps["classification_ambiguity"].decision_blocker)
        self.assertEqual(gaps["guidance"].status, "resolved")
        self.assertEqual(gaps["guidance"].evidence_ids, ("G1",))
        self.assertEqual(gaps["peers"].status, "resolved")
        self.assertEqual(gaps["dependencies"].status, "open")
        self.assertEqual(gaps["dependencies"].evidence_ids, ("D2",))
        self.assertTrue(gaps["dependencies"].decision_blocker)
        self.assertEqual(gaps["operating_drivers"].status, "open")
        self.assertEqual(gaps["segment_accounting"].status, "open")
        self.assertTrue(gaps["segment_accounting"].decision_blocker)
        self.assertEqual(gaps["geopolitical_exposure"].status, "open")
        self.assertEqual(gaps["news_and_events"].status, "open")
        # Every gap is a JSON-serialisable registry entry.
        json.dumps([gap.to_dict() for gap in gaps.values()])

    def test_collection_is_insertion_order_invariant(self):
        state = _full_state()
        state["gap_inputs"] = {"news": {"impact_low": 0.1}, "peers": {"uncertainty": 0.2}}
        forward = [gap.to_dict() for gap in collect_research_gaps(state, as_of=AS_OF)]
        reordered = dict(reversed(list(state.items())))
        reordered["gap_inputs"] = dict(reversed(list(state["gap_inputs"].items())))
        backward = [gap.to_dict() for gap in collect_research_gaps(reordered, as_of=AS_OF)]
        self.assertEqual(forward, backward)

    def test_terminal_statuses_come_from_state(self):
        state = {
            "company_id": "testco",
            "guidance": {"refused": True},
            "peers": {"peer_metrics": {}, "baskets": {}, "refusals": [{"reason": "no comparable peers"}]},
            "dependencies": {"status": "refused", "refusal_reason": "no dependency evidence"},
            "operating_drivers": {"status": "unavailable"},
            "news": {"items": [], "unavailable": True},
            "corroboration": {"independent_sources": 2},
        }
        gaps = {gap.gap_id: gap for gap in collect_research_gaps(state, as_of=AS_OF)}
        self.assertEqual(gaps["guidance"].status, "refused")
        self.assertEqual(gaps["guidance"].refusal_reason, "management_guidance_refused")
        self.assertEqual(gaps["peers"].status, "refused")
        self.assertIn("no comparable peers", gaps["peers"].refusal_reason)
        self.assertEqual(gaps["dependencies"].status, "refused")
        self.assertEqual(gaps["dependencies"].refusal_reason, "no dependency evidence")
        self.assertEqual(gaps["news_and_events"].status, "unavailable")
        self.assertEqual(gaps["evidence_corroboration"].status, "resolved")
        self.assertTrue(all(gap.status != "open" for gap in gaps.values()))

    def test_missing_domains_produce_no_gaps(self):
        self.assertEqual(collect_research_gaps({}, as_of=AS_OF), [])


class ScoringTests(unittest.TestCase):
    """VOI formula, unknown-impact materiality priors and review priority."""

    def test_voi_formula_and_inputs(self):
        gap = ResearchGap(gap_id="g", stage="dependencies", question="q", scope="testco", impact_low=-0.2, impact_high=0.1, uncertainty=0.5, resolvability=0.5)
        score = score_research_gap(gap, state={})
        self.assertAlmostEqual(score["voi"], 0.05)
        self.assertFalse(score["impact_unknown"])
        self.assertTrue(score["impact_quantified"])
        self.assertIsNone(score["impact_prior"])
        self.assertAlmostEqual(score["priority"], 0.05)
        self.assertEqual(score["inputs"]["potential_impact"], 0.2)
        self.assertEqual(score["formula_version"], VOI_FORMULA_VERSION)
        self.assertEqual(score["materiality_basis"], "quantified")

    def test_unquantified_material_gap_gets_bounded_prior_not_fabricated_point_impact(self):
        blocker = ResearchGap(gap_id="g", stage="guidance", question="q", scope="testco", decision_blocker=True, uncertainty=0.8, resolvability=0.7)
        score = score_research_gap(blocker, state={})
        self.assertTrue(score["impact_unknown"])
        self.assertFalse(score["impact_quantified"])
        self.assertIsNone(score["inputs"]["impact_low"])
        self.assertIsNone(score["inputs"]["impact_high"])
        self.assertEqual(score["impact_prior"], STAGE_MATERIALITY_PRIORS["guidance"])
        self.assertAlmostEqual(score["voi"], STAGE_MATERIALITY_PRIORS["guidance"] * 0.8 * 0.7)
        self.assertAlmostEqual(score["priority"], score["voi"] + 1.0)
        self.assertEqual(score["materiality_basis"], "stage_prior")

        # A core objective-stage gap is material even without a decision_blocker flag.
        news = ResearchGap(gap_id="news_and_events", stage="news", question="q", scope="testco", uncertainty=0.5, resolvability=0.75)
        news_score = score_research_gap(news, state={})
        self.assertFalse(news_score["impact_quantified"])
        self.assertTrue(news_score["impact_unknown"])
        self.assertEqual(news_score["impact_prior"], STAGE_MATERIALITY_PRIORS["news"])
        self.assertAlmostEqual(news_score["voi"], STAGE_MATERIALITY_PRIORS["news"] * 0.5 * 0.75)

        # A non-core, non-blocking gap does not fabricate an impact or a prior.
        peer = ResearchGap(gap_id="peers", stage="peers", question="q", scope="testco")
        peer_score = score_research_gap(peer, state={})
        self.assertIsNone(peer_score["voi"])
        self.assertIsNone(peer_score["impact_prior"])
        self.assertTrue(peer_score["impact_unknown"])
        self.assertEqual(peer_score["priority"], 0.0)
        self.assertEqual(peer_score["materiality_basis"], "no_material_prior")

    def test_materiality_prior_is_configurable_and_sensitivity_wins(self):
        news = ResearchGap(gap_id="news_and_events", stage="news", question="q", scope="testco")
        configured = score_research_gap(news, state={"materiality_priors": {"news": 0.045}})
        self.assertEqual(configured["impact_prior"], 0.045)
        self.assertEqual(configured["materiality_basis"], "configured_prior")

        sensitivity = score_research_gap(news, state={"gap_inputs": {"news": {"sensitivity": 0.07}}})
        self.assertEqual(sensitivity["impact_prior"], 0.07)
        self.assertEqual(sensitivity["materiality_basis"], "caller_sensitivity")

        gap_sensitivity = score_research_gap(replace(news, sensitivity=0.06), state={})
        self.assertEqual(gap_sensitivity["impact_prior"], 0.06)
        self.assertEqual(gap_sensitivity["materiality_basis"], "caller_sensitivity")

        # Any other stage with a decision blocker gets the documented default prior.
        corroboration = ResearchGap(gap_id="g", stage="corroboration", question="q", scope="testco", decision_blocker=True)
        default = score_research_gap(corroboration, state={})
        self.assertEqual(default["impact_prior"], STAGE_MATERIALITY_PRIORS["corroboration"])
        unknown_stage = ResearchGap(gap_id="g2", stage="other", question="q", scope="testco", decision_blocker=True)
        self.assertEqual(score_research_gap(unknown_stage, state={})["impact_prior"], DEFAULT_MATERIALITY_PRIOR)

    def test_state_gap_inputs_can_update_materiality(self):
        gap = ResearchGap(gap_id="news_and_events", stage="news", question="q", scope="testco")
        score = score_research_gap(gap, state={})
        self.assertFalse(score["impact_quantified"])
        self.assertEqual(score["impact_prior"], STAGE_MATERIALITY_PRIORS["news"])
        state = {"gap_inputs": {"news": {"impact_low": 0.4, "uncertainty": 0.5, "resolvability": 0.5}}}
        score = score_research_gap(gap, state=state)
        self.assertAlmostEqual(score["voi"], 0.1)
        self.assertFalse(score["impact_unknown"])
        self.assertTrue(score["impact_quantified"])
        self.assertIsNone(score["impact_prior"])

    def test_decision_blocker_review_priority_is_separate_from_voi(self):
        gap = ResearchGap(gap_id="g", stage="guidance", question="q", scope="testco", decision_blocker=True, impact_low=0.1, uncertainty=1.0, resolvability=1.0)
        score = score_research_gap(gap, state={})
        self.assertAlmostEqual(score["voi"], 0.1)
        self.assertAlmostEqual(score["priority"], 1.1)


class SelectionTests(unittest.TestCase):
    """Deterministic selection order and adapter contract."""

    def test_executes_adapters_in_voi_order(self):
        state = _gap_pair_state(news_impact=0.9, geopolitical_impact=0.1)
        calls = []

        def record(stage):
            def adapter(gap, state, budget):
                del state, budget
                calls.append(gap.gap_id)
                return {"evidence": [_evidence(f"{stage}-{gap.gap_id}")], "requests": 1, "cost_eur": 0.0, "resolved": True}

            return adapter

        adapters = {"news": record("news"), "geopolitical": record("geo")}
        artifact = run_research_loop(state=state, acquisition={"evidence": []}, policy=_policy(max_actions=5), adapters=adapters, as_of=AS_OF)
        self.assertEqual(calls, ["news_and_events", "geopolitical_exposure"])
        self.assertEqual([row["gap_id"] for row in artifact["actions"]], calls)
        self.assertEqual(artifact["stopping_reasons"], ["all_gaps_resolved"])
        self.assertTrue(all(gap["status"] == "resolved" for gap in artifact["final_gaps"]))
        self.assertEqual(artifact["budget_used"]["actions"], 2)

    def test_equal_voi_tie_breaks_by_stage_then_gap_id(self):
        state = _gap_pair_state(news_impact=0.5, geopolitical_impact=0.5)
        calls = []

        def record(gap, state, budget):
            del state, budget
            calls.append(gap.gap_id)
            return {"evidence": [_evidence(f"EV-{gap.gap_id}")], "requests": 1, "resolved": True}

        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(max_actions=5),
            adapters={"news": record, "geopolitical": record},
            as_of=AS_OF,
        )
        # Ascending stage name is the deterministic tie-break: geopolitical < news.
        self.assertEqual(calls, ["geopolitical_exposure", "news_and_events"])
        self.assertEqual(artifact["budget_used"]["actions"], 2)

    def test_decision_blockers_are_eligible_even_with_unknown_impact(self):
        state = {
            "company_id": "testco",
            "classification": {"archetype": "operating company", "ambiguity": {"status": "material_conflict", "competing_archetypes": ["a", "b"]}},
        }
        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(min_material_voi=0.99, max_actions=2),
            adapters={"classification": _yielding_adapter(resolved=True)},
            as_of=AS_OF,
        )
        self.assertEqual([row["gap_id"] for row in artifact["actions"]], ["classification_ambiguity"])
        score_inputs = artifact["actions"][0]["score_inputs"]
        self.assertTrue(score_inputs["impact_unknown"])
        self.assertFalse(score_inputs["impact_quantified"])
        self.assertEqual(score_inputs["impact_prior"], STAGE_MATERIALITY_PRIORS["classification"])
        self.assertGreater(score_inputs["potential_impact"], 0)
        self.assertEqual(artifact["final_gaps"][0]["status"], "resolved")

    def test_adapter_contract_applies_state_updates_evidence_and_budget(self):
        state = _news_state()
        seen = {}

        def adapter(gap, research_state, budget):
            seen["gap_id"] = gap.gap_id
            seen["budget"] = budget
            seen["state_is_same"] = research_state is state
            return {
                "evidence": [_evidence("NEWS-1", "material development")],
                "new_usable_evidence_count": 1,
                "requests": 2,
                "document_bytes": 19,
                "cache_hit": True,
                "cost_eur": 0.25,
                "error": None,
                "state_updates": {"news": {"items": [{"evidence_id": "NEWS-1"}]}},
            }

        acquisition = {"evidence": [], "evidence_by_id": {}}
        artifact = run_research_loop(
            state=state,
            acquisition=acquisition,
            policy=_policy(max_actions=2),
            adapters={"news": adapter},
            as_of=AS_OF,
        )
        self.assertEqual(seen["gap_id"], "news_and_events")
        self.assertTrue(seen["state_is_same"])
        self.assertEqual(seen["budget"]["remaining_actions"], 2)
        self.assertEqual(seen["budget"]["remaining_http_requests"], 20)
        self.assertEqual(seen["budget"]["remaining_gap_actions"], 2)
        self.assertEqual(state["news"]["items"], [{"evidence_id": "NEWS-1"}])
        self.assertEqual([row["evidence_id"] for row in acquisition["evidence"]], ["NEWS-1"])
        self.assertEqual(acquisition["evidence_by_id"]["NEWS-1"]["text"], "material development")
        action = artifact["actions"][0]
        self.assertTrue(action["cache_hit"])
        self.assertEqual(action["status"], "resolved")
        self.assertTrue(action["resolved"])
        self.assertEqual(action["reported_requests"], 2)
        self.assertEqual(action["reported_document_bytes"], 19)
        self.assertAlmostEqual(action["reported_cost_eur"], 0.25)
        self.assertEqual(action["charged_requests"], 2)
        self.assertEqual(action["charged_document_bytes"], 19)
        self.assertAlmostEqual(action["charged_cost_eur"], 0.25)
        self.assertFalse(action["budget_overrun"])
        self.assertEqual(
            artifact["budget_used"],
            {
                "actions": 1,
                "http_requests": 2,
                "document_bytes": 19,
                "cost_eur": 0.25,
                "reported_overrun": {"http_requests": 0, "document_bytes": 0, "cost_eur": 0.0},
            },
        )
        # The adapter-reported state update resolves the gap on recompute.
        self.assertEqual(artifact["final_gaps"][0]["status"], "resolved")


class ResolutionSignalTests(unittest.TestCase):
    """Evidence alone is progress; only an explicit signal resolves a gap."""

    def test_evidence_without_resolution_signal_stays_in_progress(self):
        state = _news_state()
        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(max_actions_per_gap=1),
            adapters={"news": _yielding_adapter()},
            as_of=AS_OF,
        )
        action = artifact["actions"][0]
        self.assertEqual(action["status"], "in_progress")
        self.assertFalse(action["resolved"])
        self.assertEqual(action["new_usable_evidence_count"], 1)
        self.assertEqual(artifact["final_gaps"][0]["status"], "in_progress")
        self.assertFalse(artifact["gap_yield"]["news_and_events"]["resolved"])
        self.assertIn("action_cap", artifact["stopping_reasons"])

    def test_explicit_resolved_flag_resolves_gap(self):
        artifact = run_research_loop(
            state=_news_state(),
            acquisition={"evidence": []},
            policy=_policy(),
            adapters={"news": _yielding_adapter(resolved=True)},
            as_of=AS_OF,
        )
        self.assertEqual(artifact["actions"][0]["status"], "resolved")
        self.assertTrue(artifact["gap_yield"]["news_and_events"]["resolved"])
        self.assertEqual(artifact["final_gaps"][0]["status"], "resolved")
        self.assertEqual(artifact["stopping_reasons"], ["all_gaps_resolved"])

    def test_state_update_declared_resolved_status_resolves_gap(self):
        def resolving_state_update(gap, research_state, budget):
            del gap, research_state, budget
            return {
                "evidence": [_evidence("STATE-1")],
                "requests": 1,
                "state_updates": {"gap_inputs": {"news_and_events": {"status": "resolved"}}},
            }

        artifact = run_research_loop(state=_news_state(), acquisition={"evidence": []}, policy=_policy(), adapters={"news": resolving_state_update}, as_of=AS_OF)
        self.assertEqual(artifact["actions"][0]["status"], "resolved")
        self.assertEqual(artifact["final_gaps"][0]["status"], "resolved")

    def test_in_progress_gap_is_eligible_for_a_later_resolution_signal(self):
        calls = []

        def staged(gap, research_state, budget):
            del gap, research_state, budget
            calls.append(1)
            if len(calls) == 1:
                return {"evidence": [_evidence("STEP-1")], "requests": 0}
            return {"evidence": [], "requests": 0, "resolved": True}

        artifact = run_research_loop(state=_news_state(), acquisition={"evidence": []}, policy=_policy(max_actions_per_gap=2), adapters={"news": staged}, as_of=AS_OF)
        self.assertEqual(len(calls), 2)
        self.assertEqual([row["status"] for row in artifact["actions"]], ["in_progress", "resolved"])
        self.assertEqual(artifact["final_gaps"][0]["status"], "resolved")

    def test_empty_text_evidence_is_not_usable_yield(self):
        acquisition = {"evidence": []}

        def blank(gap, research_state, budget):
            del gap, research_state, budget
            return {"evidence": [{"evidence_id": "BLANK", "kind": "filing_excerpt", "text": "   "}], "requests": 1}

        artifact = run_research_loop(state=_news_state(), acquisition=acquisition, policy=_policy(), adapters={"news": blank}, as_of=AS_OF)
        action = artifact["actions"][0]
        self.assertEqual(action["new_usable_evidence_count"], 0)
        self.assertEqual(action["evidence_ids"], [])
        self.assertEqual(artifact["gap_yield"]["news_and_events"]["new_usable_evidence_count"], 0)
        self.assertFalse(artifact["gap_yield"]["news_and_events"]["resolved"])
        self.assertNotEqual(artifact["final_gaps"][0]["status"], "resolved")
        self.assertEqual(acquisition["evidence"], [])


class StoppingTests(unittest.TestCase):
    """Every material stopping criterion."""

    def test_stops_on_voi_below_materiality(self):
        state = {"company_id": "testco", "news": {"items": []}, "gap_inputs": {"news": {"impact_low": 0.001, "uncertainty": 1.0, "resolvability": 1.0}}}
        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(min_material_voi=0.02),
            adapters={"news": _yielding_adapter()},
            as_of=AS_OF,
        )
        self.assertEqual(artifact["actions"], [])
        self.assertEqual(artifact["stopping_reasons"], ["voi_below_materiality"])
        self.assertEqual(artifact["final_gaps"][0]["status"], "open")
        remaining = {row["gap_id"]: row for row in artifact["remaining_questions"]}
        self.assertTrue(remaining["news_and_events"]["impact_quantified"])
        self.assertEqual(remaining["news_and_events"]["reason"], "immaterial")

    def test_unquantified_non_material_gap_can_stop_as_voi_below_materiality(self):
        state = {"company_id": "testco", "peers": {"peer_metrics": {}, "baskets": {}}}
        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(min_material_voi=0.01),
            adapters={"peers": _yielding_adapter(resolved=True)},
            as_of=AS_OF,
        )
        self.assertEqual(artifact["actions"], [])
        self.assertEqual(artifact["stopping_reasons"], ["voi_below_materiality"])
        remaining = {row["gap_id"]: row for row in artifact["remaining_questions"]}
        self.assertTrue(remaining["peers"]["impact_unknown"])
        self.assertIsNone(remaining["peers"]["impact_prior"])
        self.assertEqual(remaining["peers"]["reason"], "immaterial")
        self.assertEqual(remaining["peers"]["progress"], "identified")

    def test_material_prior_gap_is_attempted_and_not_declared_immaterial(self):
        state = {"company_id": "testco", "guidance": {"available": False}}
        calls = []

        def adapter(gap, research_state, budget):
            del research_state, budget
            calls.append(gap.gap_id)
            return {"evidence": [_evidence("GUIDE-1")], "requests": 1}

        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(min_material_voi=0.99, max_actions=1, max_actions_per_gap=1),
            adapters={"guidance": adapter},
            as_of=AS_OF,
        )
        self.assertEqual(calls, ["guidance"])
        self.assertNotIn("voi_below_materiality", artifact["stopping_reasons"])
        self.assertIn("action_cap", artifact["stopping_reasons"])
        action = artifact["actions"][0]
        self.assertFalse(action["score_inputs"]["impact_quantified"])
        self.assertTrue(action["score_inputs"]["impact_unknown"])
        self.assertEqual(action["score_inputs"]["impact_prior"], STAGE_MATERIALITY_PRIORS["guidance"])
        self.assertGreater(action["score_inputs"]["potential_impact"], 0)
        self.assertEqual(action["status"], "in_progress")
        remaining = {row["gap_id"]: row for row in artifact["remaining_questions"]}
        self.assertEqual(remaining["guidance"]["reason"], "action_cap")
        self.assertEqual(remaining["guidance"]["progress"], "succeeded")

    def test_no_route_gap_is_recorded_as_remaining_question(self):
        state = {"company_id": "testco", "news": {"items": []}}
        artifact = run_research_loop(state=state, acquisition={"evidence": []}, policy=_policy(), adapters={}, as_of=AS_OF)
        self.assertEqual(len(artifact["actions"]), 1)
        self.assertEqual(artifact["attempted"][0]["gap_id"], "news_and_events")
        self.assertEqual(artifact["attempted"][0]["outcome"], "no_route")
        remaining = {row["gap_id"]: row for row in artifact["remaining_questions"]}
        self.assertEqual(remaining["news_and_events"]["reason"], "no_route")
        self.assertEqual(remaining["news_and_events"]["progress"], "failed")
        self.assertIn("routes_unavailable", artifact["stopping_reasons"])

    def test_budget_exhausted_reports_material_gaps_remaining(self):
        state = {"company_id": "testco", "geopolitical": {"risk_evidence": []}, "news": {"items": []}}
        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(max_actions=5, max_http_requests=1),
            adapters={"geopolitical": _yielding_adapter(requests=1), "news": _yielding_adapter(requests=1)},
            as_of=AS_OF,
        )
        self.assertEqual(artifact["budget_used"]["http_requests"], 1)
        self.assertIn("budget_exhausted", artifact["stopping_reasons"])
        remaining = {row["gap_id"]: row for row in artifact["remaining_questions"]}
        self.assertEqual(set(remaining), {"geopolitical_exposure", "news_and_events"})
        self.assertTrue(all(row["reason"] == "budget" for row in remaining.values()))
        self.assertTrue(all(row["impact_quantified"] is False for row in remaining.values()))
        self.assertTrue(all(row["impact_prior"] for row in remaining.values()))

    def test_agenda_attempted_resolved_and_remaining_are_populated(self):
        state = {
            "company_id": "testco",
            "guidance": {"available": False},
            "news": {"items": []},
            "gap_inputs": {"news": {"impact_low": 0.05}},
        }
        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(max_actions=4, max_actions_per_gap=1),
            adapters={"guidance": _yielding_adapter(prefix="G"), "news": _yielding_adapter(prefix="N", resolved=True)},
            as_of=AS_OF,
        )
        agenda = {row["gap_id"]: row for row in artifact["agenda"]}
        self.assertEqual(set(agenda), {"guidance", "news_and_events"})
        self.assertFalse(agenda["guidance"]["impact_quantified"])
        self.assertTrue(agenda["guidance"]["impact_unknown"])
        self.assertEqual(agenda["guidance"]["impact_prior"], STAGE_MATERIALITY_PRIORS["guidance"])
        self.assertEqual(agenda["guidance"]["materiality_basis"], "stage_prior")
        self.assertEqual(agenda["guidance"]["route"], "guidance_evidence_search")
        self.assertEqual(agenda["guidance"]["progress"], "succeeded")
        self.assertEqual(agenda["guidance"]["attempted_actions"], 1)
        self.assertTrue(agenda["news_and_events"]["impact_quantified"])
        self.assertIsNone(agenda["news_and_events"]["impact_prior"])
        self.assertEqual(agenda["news_and_events"]["materiality_basis"], "quantified")
        self.assertEqual(agenda["news_and_events"]["progress"], "resolved")

        attempted = {row["gap_id"]: row for row in artifact["attempted"]}
        self.assertEqual(attempted["guidance"]["route"], "guidance_evidence_search")
        self.assertEqual(attempted["guidance"]["outcome"], "evidence_acquired")
        self.assertEqual(attempted["news_and_events"]["outcome"], "resolved")
        self.assertEqual([row["gap_id"] for row in artifact["resolved_questions"]], ["news_and_events"])
        remaining = {row["gap_id"]: row for row in artifact["remaining_questions"]}
        self.assertEqual(remaining["guidance"]["reason"], "action_cap")
        self.assertEqual(remaining["guidance"]["progress"], "succeeded")

    def test_blocked_material_gaps_do_not_report_immateriality(self):
        """The live defect: material gaps must not look immaterial just because a coefficient is missing."""
        state = {
            "company_id": "testco",
            "classification": {"archetype": "operating company", "ambiguity": {"status": "material_conflict", "competing_archetypes": ["a", "b"]}},
            "guidance": {"available": False},
            "operating_drivers": [{"driver_id": "subs", "quantified": False}],
            "news": {"items": []},
            "peers": {"peer_metrics": {}, "baskets": {}},
        }

        def empty(gap, research_state, budget):
            del gap, research_state, budget
            return {"evidence": [], "requests": 0}

        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(max_actions=6),
            adapters={"operating_drivers": empty, "news": empty},
            as_of=AS_OF,
        )
        self.assertNotIn("voi_below_materiality", artifact["stopping_reasons"])
        self.assertIn("routes_unavailable", artifact["stopping_reasons"])
        self.assertIn("zero_yield", artifact["stopping_reasons"])
        remaining = {row["gap_id"]: row for row in artifact["remaining_questions"]}
        self.assertEqual(remaining["classification_ambiguity"]["reason"], "no_route")
        self.assertEqual(remaining["guidance"]["reason"], "no_route")
        self.assertEqual(remaining["operating_drivers"]["reason"], "attempt_failed")
        self.assertEqual(remaining["news_and_events"]["reason"], "attempt_failed")
        self.assertEqual(remaining["peers"]["reason"], "immaterial")
        self.assertEqual(
            {row["gap_id"] for row in artifact["agenda"]},
            {"classification_ambiguity", "guidance", "operating_drivers", "news_and_events"},
        )
        self.assertTrue(all(row["impact_prior"] for row in artifact["agenda"]))

    def test_zero_yield_suppresses_only_that_gap(self):
        state = _gap_pair_state(news_impact=0.9, geopolitical_impact=0.1)
        calls = []

        def empty(gap, research_state, budget):
            del research_state, budget
            calls.append(gap.gap_id)
            return {"evidence": [], "requests": 1, "cost_eur": 0.0, "error": None}

        def geo_ok(gap, research_state, budget):
            calls.append(gap.gap_id)
            return _yielding_adapter(resolved=True)(gap, research_state, budget)

        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(max_actions=5),
            adapters={"news": empty, "geopolitical": geo_ok},
            as_of=AS_OF,
        )
        self.assertEqual(calls, ["news_and_events", "geopolitical_exposure"])
        # A per-gap zero yield is not a global stopping reason when another gap yields.
        self.assertNotIn("zero_yield", artifact["stopping_reasons"])
        self.assertIn("all_gaps_resolved", artifact["stopping_reasons"])
        final = {gap["gap_id"]: gap for gap in artifact["final_gaps"]}
        self.assertEqual(final["news_and_events"]["status"], "unavailable")
        self.assertEqual(final["news_and_events"]["refusal_reason"], "zero_usable_evidence_yield")
        self.assertEqual(final["geopolitical_exposure"]["status"], "resolved")
        self.assertEqual(artifact["gap_yield"]["news_and_events"]["new_usable_evidence_count"], 0)
        self.assertEqual(artifact["gap_yield"]["news_and_events"]["reason"], "zero_yield")

    def test_global_zero_yield_recorded_when_no_gap_yields(self):
        state = _news_state()

        def empty(gap, research_state, budget):
            del gap, research_state, budget
            return {"evidence": [], "requests": 1, "cost_eur": 0.0, "error": None}

        artifact = run_research_loop(state=state, acquisition={"evidence": []}, policy=_policy(), adapters={"news": empty}, as_of=AS_OF)
        self.assertIn("zero_yield", artifact["stopping_reasons"])
        self.assertIn("all_gaps_resolved", artifact["stopping_reasons"])
        self.assertEqual(artifact["final_gaps"][0]["status"], "unavailable")

    def test_stops_on_budget_exhausted(self):
        state = _gap_pair_state(news_impact=0.9, geopolitical_impact=0.5)
        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(max_http_requests=1),
            adapters={"news": _yielding_adapter(requests=1), "geopolitical": _yielding_adapter(requests=1)},
            as_of=AS_OF,
        )
        self.assertEqual(len(artifact["actions"]), 1)
        self.assertEqual(artifact["budget_used"]["http_requests"], 1)
        self.assertIn("budget_exhausted", artifact["stopping_reasons"])
        final = {gap["gap_id"]: gap for gap in artifact["final_gaps"]}
        self.assertEqual(final["geopolitical_exposure"]["status"], "open")

    def test_stops_on_action_cap(self):
        state = _gap_pair_state(news_impact=0.9, geopolitical_impact=0.5)
        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(max_actions=1),
            adapters={"news": _yielding_adapter(), "geopolitical": _yielding_adapter()},
            as_of=AS_OF,
        )
        self.assertEqual(len(artifact["actions"]), 1)
        self.assertEqual(artifact["stopping_reasons"], ["action_cap"])
        final = {gap["gap_id"]: gap for gap in artifact["final_gaps"]}
        self.assertEqual(final["geopolitical_exposure"]["status"], "open")

    def test_stops_when_all_gaps_resolved(self):
        state = _news_state()
        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(),
            adapters={"news": _yielding_adapter(resolved=True)},
            as_of=AS_OF,
        )
        self.assertEqual(artifact["stopping_reasons"], ["all_gaps_resolved"])
        self.assertTrue(all(gap["status"] == "resolved" for gap in artifact["final_gaps"]))

    def test_depth_objectives_met_stops_before_deeper_gaps(self):
        state = {
            "company_id": "testco",
            "peers": {"peer_metrics": {"PEER1": {"included": True}}},
            "research": {"news_and_material_developments": {"items": [{"evidence_id": "N1"}]}},
            "dependencies": {"coverage": {"accepted_edges": 1, "quantitative_edges": 1, "qualitative_factor_ids": ["fx"]}},
        }
        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=research_policy_for_depth("quick"),
            adapters={"operating_drivers": _yielding_adapter()},
            as_of=AS_OF,
        )
        self.assertEqual(artifact["actions"], [])
        self.assertEqual(artifact["stopping_reasons"], ["depth_objectives_met"])
        final = {gap["gap_id"]: gap for gap in artifact["final_gaps"]}
        self.assertEqual(final["operating_drivers"]["status"], "open")
        self.assertEqual(final["peers"]["status"], "resolved")
        self.assertEqual(final["news_and_events"]["status"], "resolved")

    def test_routes_unavailable_is_recorded_and_bounded(self):
        state = _news_state()
        artifact = run_research_loop(state=state, acquisition={"evidence": []}, policy=_policy(), adapters={}, as_of=AS_OF)
        self.assertIn("routes_unavailable", artifact["stopping_reasons"])
        self.assertIn("all_gaps_resolved", artifact["stopping_reasons"])
        self.assertEqual(len(artifact["actions"]), 1)
        self.assertEqual(artifact["actions"][0]["refusal"], "no_adapter_for_route:news_search")
        self.assertEqual(artifact["final_gaps"][0]["status"], "unavailable")

    def test_adapter_error_marks_gap_unavailable_and_continues(self):
        state = _gap_pair_state(news_impact=0.9, geopolitical_impact=0.5)

        def broken(gap, research_state, budget):
            del gap, research_state, budget
            raise RuntimeError("provider route failed")

        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(max_actions=5),
            adapters={"news": broken, "geopolitical": _yielding_adapter(resolved=True)},
            as_of=AS_OF,
        )
        final = {gap["gap_id"]: gap for gap in artifact["final_gaps"]}
        self.assertEqual(final["news_and_events"]["status"], "unavailable")
        self.assertIn("RuntimeError: provider route failed", final["news_and_events"]["refusal_reason"])
        self.assertEqual(final["geopolitical_exposure"]["status"], "resolved")
        self.assertIn("routes_unavailable", artifact["stopping_reasons"])
        self.assertEqual(len(artifact["actions"]), 2)


class MetamorphicTests(unittest.TestCase):
    """Order, dedupe, threshold, depth and budget invariants."""

    def test_reordering_state_does_not_change_artifact(self):
        inputs = {
            "classification": {"impact_low": 0.2, "uncertainty": 1.0, "resolvability": 1.0},
            "dependencies": {"impact_low": 0.15, "uncertainty": 1.0, "resolvability": 1.0},
            "operating_drivers": {"impact_low": 0.1, "uncertainty": 1.0, "resolvability": 1.0},
            "segments": {"impact_low": 0.05, "uncertainty": 1.0, "resolvability": 1.0},
            "geopolitical": {"impact_low": 0.03, "uncertainty": 1.0, "resolvability": 1.0},
            "news": {"impact_low": 0.01, "uncertainty": 1.0, "resolvability": 1.0},
        }
        state_a = _full_state()
        state_a["gap_inputs"] = dict(inputs)
        state_b = dict(reversed(list(state_a.items())))
        state_b["gap_inputs"] = dict(reversed(list(inputs.items())))
        adapters_a = {stage: _yielding_adapter(prefix="A") for stage in inputs}
        adapters_b = {stage: _yielding_adapter(prefix="A") for stage in reversed(list(inputs))}
        policy = _policy(max_actions=20, max_http_requests=100, max_document_bytes=10_000_000, max_ai_cost_eur=5.0)
        artifact_a = run_research_loop(state=state_a, acquisition={"evidence": []}, policy=policy, adapters=adapters_a, as_of=AS_OF)
        artifact_b = run_research_loop(state=state_b, acquisition={"evidence": []}, policy=policy, adapters=adapters_b, as_of=AS_OF)
        self.assertEqual(json.dumps(artifact_a, sort_keys=True), json.dumps(artifact_b, sort_keys=True))
        self.assertEqual([row["gap_id"] for row in artifact_a["actions"]], [row["gap_id"] for row in artifact_b["actions"]])

    def test_duplicate_evidence_does_not_increase_yield(self):
        state = _news_state()
        acquisition = {"evidence": [_evidence("DUP", "identical text")], "evidence_by_id": {"DUP": _evidence("DUP", "identical text")}}

        def adapter(gap, research_state, budget):
            del gap, research_state, budget
            return {
                "evidence": [_evidence("DUP", "identical text"), _evidence("DUP-COPY", "identical text"), _evidence("NEW", "unique text")],
                "new_usable_evidence_count": 3,
                "requests": 1,
            }

        artifact = run_research_loop(state=state, acquisition=acquisition, policy=_policy(), adapters={"news": adapter}, as_of=AS_OF)
        self.assertEqual(artifact["actions"][0]["new_usable_evidence_count"], 1)
        self.assertEqual(artifact["actions"][0]["evidence_ids"], ["NEW"])
        self.assertEqual([row["evidence_id"] for row in acquisition["evidence"]], ["DUP", "NEW"])
        self.assertIn("NEW", acquisition["evidence_by_id"])
        self.assertNotIn("DUP-COPY", acquisition["evidence_by_id"])

    def test_adapter_that_already_appended_evidence_is_not_duplicated(self):
        """Planner-backed adapters (run_planner_round) append before returning; the loop must not duplicate."""
        state = _news_state()
        acquisition = {"evidence": [], "evidence_by_id": {}}

        def planner_style(gap, research_state, budget):
            del gap, research_state, budget
            record = _evidence("PLANNER-1")
            acquisition["evidence"].append(record)
            acquisition["evidence_by_id"]["PLANNER-1"] = record
            return {"evidence": [record], "new_usable_evidence_count": 1, "requests": 1, "cost_eur": 0.0, "resolved": True}

        artifact = run_research_loop(state=state, acquisition=acquisition, policy=_policy(), adapters={"news": planner_style}, as_of=AS_OF)
        self.assertEqual([row["evidence_id"] for row in acquisition["evidence"]], ["PLANNER-1"])
        self.assertEqual(artifact["actions"][0]["new_usable_evidence_count"], 1)
        self.assertEqual(artifact["actions"][0]["evidence_ids"], ["PLANNER-1"])
        self.assertEqual(artifact["final_gaps"][0]["status"], "resolved")

    def test_content_duplicate_alone_yields_zero(self):
        state = _news_state()
        acquisition = {"evidence": [_evidence("DUP", "identical text")], "evidence_by_id": {}}

        def adapter(gap, research_state, budget):
            del gap, research_state, budget
            return {"evidence": [_evidence("DUP-COPY", "identical text")], "new_usable_evidence_count": 1, "requests": 1}

        artifact = run_research_loop(state=state, acquisition=acquisition, policy=_policy(), adapters={"news": adapter}, as_of=AS_OF)
        self.assertEqual(artifact["actions"][0]["new_usable_evidence_count"], 0)
        self.assertIn("zero_yield", artifact["stopping_reasons"])
        self.assertEqual(artifact["final_gaps"][0]["status"], "unavailable")

    def test_raising_materiality_threshold_cannot_add_actions(self):
        state = _gap_pair_state(news_impact=0.5, geopolitical_impact=0.02)
        low = run_research_loop(
            state=dict(state),
            acquisition={"evidence": []},
            policy=_policy(min_material_voi=0.001),
            adapters={"news": _yielding_adapter(resolved=True), "geopolitical": _yielding_adapter(resolved=True)},
            as_of=AS_OF,
        )
        high = run_research_loop(
            state=dict(state),
            acquisition={"evidence": []},
            policy=_policy(min_material_voi=0.1),
            adapters={"news": _yielding_adapter(resolved=True), "geopolitical": _yielding_adapter(resolved=True)},
            as_of=AS_OF,
        )
        low_ids = [row["gap_id"] for row in low["actions"]]
        high_ids = [row["gap_id"] for row in high["actions"]]
        self.assertLessEqual(set(high_ids), set(low_ids))
        self.assertLessEqual(len(high_ids), len(low_ids))
        self.assertEqual(high_ids, ["news_and_events"])

    def test_deeper_policy_exposes_more_actions_without_exceeding_budget(self):
        state = {
            "company_id": "testco",
            "news": {"items": []},
            "geopolitical": {"risk_evidence": []},
            "peers": {"peer_metrics": {}, "baskets": {}},
            "gap_inputs": {
                "news": {"impact_low": 0.03, "uncertainty": 1.0, "resolvability": 1.0},
                "geopolitical": {"impact_low": 0.015, "uncertainty": 1.0, "resolvability": 1.0},
                "peers": {"impact_low": 0.008, "uncertainty": 1.0, "resolvability": 1.0},
            },
        }
        quick = replace(research_policy_for_depth("quick"), objectives=())
        deep = replace(research_policy_for_depth("deep"), objectives=())
        adapters = {"news": _yielding_adapter(resolved=True), "geopolitical": _yielding_adapter(resolved=True), "peers": _yielding_adapter(resolved=True)}
        quick_artifact = run_research_loop(state=dict(state), acquisition={"evidence": []}, policy=quick, adapters=adapters, as_of=AS_OF)
        deep_artifact = run_research_loop(state=dict(state), acquisition={"evidence": []}, policy=deep, adapters=adapters, as_of=AS_OF)
        self.assertEqual([row["gap_id"] for row in quick_artifact["actions"]], ["news_and_events"])
        self.assertEqual([row["gap_id"] for row in deep_artifact["actions"]], ["news_and_events", "geopolitical_exposure", "peers"])
        self.assertGreater(len(deep_artifact["actions"]), len(quick_artifact["actions"]))
        self.assertLessEqual(deep_artifact["budget_used"]["actions"], deep.max_actions)
        for artifact, policy in ((quick_artifact, quick), (deep_artifact, deep)):
            self.assertLessEqual(artifact["budget_used"]["http_requests"], policy.max_http_requests)
            self.assertLessEqual(artifact["budget_used"]["document_bytes"], policy.max_document_bytes)
            self.assertLessEqual(artifact["budget_used"]["cost_eur"], policy.max_ai_cost_eur + 1e-12)

    def test_prior_scoring_is_reorder_and_replay_invariant(self):
        state_a = {
            "company_id": "testco",
            "guidance": {"available": False},
            "operating_drivers": [{"driver_id": "subs", "quantified": False}],
            "geopolitical": {"risk_evidence": []},
            "news": {"items": []},
        }
        state_b = dict(reversed(list(state_a.items())))
        policy = _policy(max_actions=10, max_actions_per_gap=1)

        def adapters(prefix):
            counts = {}

            def adapter(gap, research_state, budget):
                del research_state, budget
                counts[gap.gap_id] = counts.get(gap.gap_id, 0) + 1
                return {"evidence": [_evidence(f"{prefix}-{gap.gap_id}-{counts[gap.gap_id]}")], "requests": 0}

            return {stage: adapter for stage in ("guidance", "operating_drivers", "geopolitical", "news")}

        artifact_a = run_research_loop(state=state_a, acquisition={"evidence": []}, policy=policy, adapters=adapters("A"), as_of=AS_OF)
        artifact_b = run_research_loop(state=state_b, acquisition={"evidence": []}, policy=policy, adapters=adapters("A"), as_of=AS_OF)
        self.assertEqual(json.dumps(artifact_a, sort_keys=True), json.dumps(artifact_b, sort_keys=True))
        self.assertEqual([row["gap_id"] for row in artifact_a["actions"]], [row["gap_id"] for row in artifact_b["actions"]])
        self.assertTrue(all(row["impact_prior"] for row in artifact_a["agenda"]))
        self.assertTrue(all(row["impact_quantified"] is False for row in artifact_a["agenda"]))

    def test_adding_an_unrelated_immaterial_gap_does_not_change_material_actions(self):
        base = {"company_id": "testco", "guidance": {"available": False}, "news": {"items": []}}
        extended = {**base, "peers": {"peer_metrics": {}, "baskets": {}}}
        adapters = {"guidance": _yielding_adapter(prefix="G"), "news": _yielding_adapter(prefix="N"), "peers": _yielding_adapter(prefix="P")}
        policy = _policy(max_actions=5, max_actions_per_gap=1)
        base_artifact = run_research_loop(state=dict(base), acquisition={"evidence": []}, policy=policy, adapters=adapters, as_of=AS_OF)
        extended_artifact = run_research_loop(state=dict(extended), acquisition={"evidence": []}, policy=policy, adapters=adapters, as_of=AS_OF)
        self.assertEqual([row["gap_id"] for row in base_artifact["actions"]], [row["gap_id"] for row in extended_artifact["actions"]])
        self.assertEqual(base_artifact["stopping_reasons"], extended_artifact["stopping_reasons"])
        remaining = {row["gap_id"]: row for row in extended_artifact["remaining_questions"]}
        self.assertEqual(remaining["peers"]["reason"], "immaterial")
        self.assertIsNone(remaining["peers"]["impact_prior"])

    def test_depth_presets_invest_more_without_claiming_immateriality(self):
        state = {
            "company_id": "testco",
            "guidance": {"available": False},
            "operating_drivers": [{"driver_id": "subs", "quantified": False}],
            "geopolitical": {"risk_evidence": []},
            "news": {"items": []},
        }

        def adapters(prefix):
            counts = {}

            def adapter(gap, research_state, budget):
                del research_state, budget
                counts[gap.gap_id] = counts.get(gap.gap_id, 0) + 1
                return {"evidence": [_evidence(f"{prefix}-{gap.gap_id}-{counts[gap.gap_id]}")], "requests": 0}

            return {stage: adapter for stage in ("guidance", "operating_drivers", "geopolitical", "news")}

        quick = run_research_loop(
            state=dict(state),
            acquisition={"evidence": []},
            policy=research_policy_for_depth("quick"),
            adapters=adapters("Q"),
            as_of=AS_OF,
        )
        deep = run_research_loop(
            state=dict(state),
            acquisition={"evidence": []},
            policy=research_policy_for_depth("deep"),
            adapters=adapters("D"),
            as_of=AS_OF,
        )
        self.assertGreater(len(deep["actions"]), len(quick["actions"]))
        self.assertNotIn("voi_below_materiality", quick["stopping_reasons"])
        self.assertNotIn("voi_below_materiality", deep["stopping_reasons"])
        self.assertIn("action_cap", quick["stopping_reasons"])
        self.assertEqual(
            {row["gap_id"] for row in quick["remaining_questions"]},
            {"guidance", "operating_drivers", "geopolitical_exposure", "news_and_events"},
        )
        self.assertTrue(all(row["reason"] == "action_cap" for row in quick["remaining_questions"]))
        self.assertLessEqual(deep["budget_used"]["actions"], deep["policy"]["max_actions"])
        self.assertLessEqual(quick["budget_used"]["actions"], quick["policy"]["max_actions"])

    def test_overrun_reports_true_usage_and_charges_the_allowance(self):
        state = _news_state()

        def overreporting(gap, research_state, budget):
            del gap, research_state, budget
            return {"evidence": [], "requests": 10, "cost_eur": 100.0, "error": None}

        policy = _policy(max_actions=2, max_http_requests=2, max_ai_cost_eur=2.0)
        artifact = run_research_loop(state=state, acquisition={"evidence": []}, policy=policy, adapters={"news": overreporting}, as_of=AS_OF)
        action = artifact["actions"][0]
        self.assertEqual(action["reported_requests"], 10)
        self.assertAlmostEqual(action["reported_cost_eur"], 100.0)
        self.assertEqual(action["charged_requests"], 2)
        self.assertAlmostEqual(action["charged_cost_eur"], 2.0)
        self.assertTrue(action["budget_overrun"])
        self.assertIn("adapter_exceeded_allocated_budget", action["error"])
        self.assertEqual(artifact["budget_used"]["http_requests"], 2)
        self.assertAlmostEqual(artifact["budget_used"]["cost_eur"], 2.0)
        self.assertEqual(artifact["budget_used"]["reported_overrun"]["http_requests"], 8)
        self.assertAlmostEqual(artifact["budget_used"]["reported_overrun"]["cost_eur"], 98.0)
        self.assertIn("budget_exceeded", artifact["stopping_reasons"])

    def test_total_budget_never_exceeded_when_adapter_overreports(self):
        state = _gap_pair_state(news_impact=0.9, geopolitical_impact=0.5)

        def greedy(gap, research_state, budget):
            del gap, research_state, budget
            return {"evidence": [_evidence("HUGE", "x" * 1000)], "requests": 999, "cost_eur": 999.0}

        policy = _policy(max_actions=10, max_http_requests=5, max_document_bytes=500, max_ai_cost_eur=1.0)
        artifact = run_research_loop(state=state, acquisition={"evidence": []}, policy=policy, adapters={"news": greedy, "geopolitical": greedy}, as_of=AS_OF)
        self.assertLessEqual(artifact["budget_used"]["actions"], policy.max_actions)
        self.assertLessEqual(artifact["budget_used"]["http_requests"], policy.max_http_requests)
        self.assertLessEqual(artifact["budget_used"]["document_bytes"], policy.max_document_bytes)
        self.assertLessEqual(artifact["budget_used"]["cost_eur"], policy.max_ai_cost_eur + 1e-12)
        self.assertEqual(artifact["budget_used"]["http_requests"], policy.max_http_requests)
        self.assertEqual(artifact["budget_used"]["document_bytes"], policy.max_document_bytes)
        self.assertAlmostEqual(artifact["budget_used"]["cost_eur"], policy.max_ai_cost_eur)
        action = artifact["actions"][0]
        self.assertEqual(action["reported_requests"], 999)
        self.assertEqual(action["charged_requests"], policy.max_http_requests)
        self.assertEqual(action["reported_document_bytes"], 1000)
        self.assertEqual(action["charged_document_bytes"], policy.max_document_bytes)
        self.assertAlmostEqual(action["reported_cost_eur"], 999.0)
        self.assertAlmostEqual(action["charged_cost_eur"], policy.max_ai_cost_eur)
        self.assertTrue(action["budget_overrun"])
        self.assertIn("adapter_exceeded_allocated_budget", action["error"])
        self.assertEqual(artifact["budget_used"]["reported_overrun"]["http_requests"], 994)
        self.assertEqual(artifact["budget_used"]["reported_overrun"]["document_bytes"], 500)
        self.assertAlmostEqual(artifact["budget_used"]["reported_overrun"]["cost_eur"], 998.0)
        self.assertIn("budget_exceeded", artifact["stopping_reasons"])
        self.assertIn("budget_exhausted", artifact["stopping_reasons"])

    def test_replay_determinism(self):
        state = _full_state()
        scene = {
            "classification": {"impact_low": 0.2, "uncertainty": 1.0, "resolvability": 1.0},
            "dependencies": {"impact_low": 0.15, "uncertainty": 1.0, "resolvability": 1.0},
            "operating_drivers": {"impact_low": 0.1, "uncertainty": 1.0, "resolvability": 1.0},
            "segments": {"impact_low": 0.05, "uncertainty": 1.0, "resolvability": 1.0},
            "geopolitical": {"impact_low": 0.03, "uncertainty": 1.0, "resolvability": 1.0},
            "news": {"impact_low": 0.01, "uncertainty": 1.0, "resolvability": 1.0},
        }
        state["gap_inputs"] = scene
        adapters = {stage: _yielding_adapter(prefix="R") for stage in scene}
        policy = _policy(max_actions=20, max_http_requests=100, max_document_bytes=10_000_000, max_ai_cost_eur=5.0)
        first = run_research_loop(state=dict(state), acquisition={"evidence": []}, policy=policy, adapters=adapters, as_of=AS_OF)
        second = run_research_loop(state=dict(state), acquisition={"evidence": []}, policy=policy, adapters=adapters, as_of=AS_OF)
        self.assertEqual(json.dumps(first, sort_keys=True), json.dumps(second, sort_keys=True))


class ArtifactTests(unittest.TestCase):
    """Artifact schema, JSON serialisability and unresolved blockers."""

    def test_artifact_schema_and_unresolved_blockers(self):
        state = {
            "company_id": "testco",
            "classification": {"archetype": "operating company", "ambiguity": {"status": "material_conflict", "competing_archetypes": ["a", "b"]}},
        }
        artifact = run_research_loop(state=state, acquisition={"evidence": []}, policy=_policy(), adapters={}, as_of=AS_OF)
        for key in (
            "initial_gaps",
            "final_gaps",
            "policy",
            "agenda",
            "attempted",
            "resolved_questions",
            "remaining_questions",
            "actions",
            "stopping_reasons",
            "unresolved_material_blockers",
            "budget_used",
            "depth",
            "gap_yield",
        ):
            self.assertIn(key, artifact)
        self.assertEqual(set(artifact["budget_used"]), {"actions", "http_requests", "document_bytes", "cost_eur", "reported_overrun"})
        action = artifact["actions"][0]
        for key in (
            "gap_id",
            "stage",
            "question",
            "score_inputs",
            "route",
            "status",
            "resolved",
            "new_usable_evidence_count",
            "evidence_ids",
            "reported_requests",
            "reported_document_bytes",
            "reported_cost_eur",
            "charged_requests",
            "charged_document_bytes",
            "charged_cost_eur",
            "budget_overrun",
            "cache_hit",
            "error",
            "refusal",
        ):
            self.assertIn(key, action)
        self.assertFalse(action["score_inputs"]["impact_quantified"])
        self.assertTrue(action["score_inputs"]["impact_unknown"])
        self.assertEqual(action["score_inputs"]["impact_prior"], STAGE_MATERIALITY_PRIORS["classification"])
        agenda = {row["gap_id"]: row for row in artifact["agenda"]}
        self.assertEqual(set(agenda), {"classification_ambiguity"})
        self.assertEqual(agenda["classification_ambiguity"]["materiality_basis"], "stage_prior")
        self.assertEqual(artifact["attempted"][0]["outcome"], "no_route")
        self.assertEqual([row["gap_id"] for row in artifact["remaining_questions"]], ["classification_ambiguity"])
        self.assertEqual(artifact["remaining_questions"][0]["reason"], "no_route")
        self.assertEqual(artifact["resolved_questions"], [])
        self.assertEqual([row["gap_id"] for row in artifact["unresolved_material_blockers"]], ["classification_ambiguity"])
        self.assertEqual(artifact["depth"], "custom")
        self.assertEqual(artifact["as_of"], AS_OF.isoformat())
        json.dumps(artifact)

    def test_resolved_gap_that_disappears_from_the_registry_is_still_reported(self):
        state = {
            "company_id": "testco",
            "classification": {"archetype": "operating company", "ambiguity": {"status": "material_conflict", "competing_archetypes": ["a", "b"]}},
        }

        def resolving_adapter(gap, research_state, budget):
            del gap, research_state, budget
            return {
                "evidence": [_evidence("CLS-1")],
                "requests": 1,
                "resolved": True,
                "state_updates": {"classification": {"ambiguity": {"status": "resolved"}}},
            }

        artifact = run_research_loop(state=state, acquisition={"evidence": []}, policy=_policy(), adapters={"classification": resolving_adapter}, as_of=AS_OF)
        self.assertEqual([gap["gap_id"] for gap in artifact["final_gaps"]], ["classification_ambiguity"])
        self.assertEqual(artifact["final_gaps"][0]["status"], "resolved")
        self.assertEqual([row["gap_id"] for row in artifact["resolved_questions"]], ["classification_ambiguity"])
        self.assertEqual(artifact["resolved_questions"][0]["progress"], "resolved")
        self.assertEqual([row["gap_id"] for row in artifact["agenda"]], ["classification_ambiguity"])
        self.assertEqual(artifact["agenda"][0]["progress"], "resolved")
        self.assertEqual(artifact["remaining_questions"], [])
        self.assertEqual(artifact["unresolved_material_blockers"], [])
        self.assertEqual(artifact["stopping_reasons"], ["all_gaps_resolved"])


class WPD1SignalTests(unittest.TestCase):
    """WP-D1: VOI contradiction/cost/probability inputs, adapter signals, suggested sources."""

    def _quantified_gap(self, **overrides) -> ResearchGap:
        values = {
            "gap_id": "g1",
            "stage": "news",
            "question": "q",
            "scope": "testco",
            "impact_low": -0.2,
            "impact_high": 0.1,
            "uncertainty": 0.5,
            "resolvability": 0.5,
            "action": "news_discovery",
        }
        values.update(overrides)
        return ResearchGap(**values)

    def test_voi_uses_contradiction_probability_and_cost(self):
        base = score_research_gap(self._quantified_gap())
        self.assertAlmostEqual(base["voi"], 0.05)
        self.assertEqual(base["inputs"]["contradiction"], 0.0)
        self.assertEqual(base["inputs"]["probability"], 0.5)
        self.assertIsNone(base["inputs"]["expected_cost_eur"])

        contradicted = score_research_gap(self._quantified_gap(contradiction=1.0))
        self.assertAlmostEqual(contradicted["voi"], 0.10)
        self.assertEqual(contradicted["inputs"]["contradiction_factor"], 2.0)

        costly = score_research_gap(self._quantified_gap(expected_cost_eur=1.0))
        self.assertAlmostEqual(costly["voi"], 0.025)
        self.assertAlmostEqual(costly["inputs"]["cost_factor"], 0.5)

        unlikely = score_research_gap(self._quantified_gap(probability=0.25))
        self.assertAlmostEqual(unlikely["voi"], 0.025)
        self.assertEqual(unlikely["inputs"]["probability"], 0.25)

    def test_remaining_question_carries_reason_and_suggested_next_source(self):
        artifact = run_research_loop(state=_news_state(), acquisition={"evidence": []}, policy=_policy(), adapters={}, as_of=AS_OF)
        remaining = {row["stage"]: row for row in artifact["remaining_questions"]}
        self.assertEqual(remaining["news"]["reason"], "no_route")
        self.assertIn("news_verification", remaining["news"]["suggested_next_source"])

    def test_adapter_source_unavailable_signal(self):
        def adapter(gap, state, budget):
            del state, budget
            return {"error": "source_unavailable:cache_miss", "source_unavailable": True, "evidence": [], "requests": 1, "cost_eur": 0.0}

        artifact = run_research_loop(state=_news_state(), acquisition={"evidence": []}, policy=_policy(), adapters={"news": adapter}, as_of=AS_OF)
        self.assertIn("source_unavailable", artifact["stopping_reasons"])
        remaining = {row["stage"]: row for row in artifact["remaining_questions"]}
        self.assertEqual(remaining["news"]["reason"], "source_unavailable")
        self.assertIn("news_verification", remaining["news"]["suggested_next_source"])
        self.assertEqual(artifact["attempted"][0]["limitation_kind"], "source_unavailable")

    def test_adapter_corroborated_signal_recorded(self):
        def adapter(gap, state, budget):
            del state, budget
            return {"evidence": [_evidence("CORR-1")], "requests": 1, "cost_eur": 0.0, "resolved": True, "corroborated": True}

        artifact = run_research_loop(state=_news_state(), acquisition={"evidence": []}, policy=_policy(), adapters={"news": adapter}, as_of=AS_OF)
        self.assertIn("corroborated_evidence", artifact["stopping_reasons"])
        self.assertIn("all_gaps_resolved", artifact["stopping_reasons"])
        self.assertTrue(artifact["attempted"][0]["corroborated"])

    def test_allowed_operations_restricts_adapter_execution(self):
        called = []

        def adapter(gap, state, budget):
            called.append(gap.gap_id)
            return {"evidence": [_evidence("X-1")], "requests": 1, "cost_eur": 0.0, "resolved": True}

        artifact = run_research_loop(
            state=_news_state(),
            acquisition={"evidence": []},
            policy=_policy(allowed_operations=("peers",)),
            adapters={"news": adapter},
            as_of=AS_OF,
        )
        self.assertEqual(called, [])
        self.assertIn("provider_restriction", artifact["stopping_reasons"])
        remaining = {row["stage"]: row for row in artifact["remaining_questions"]}
        self.assertEqual(remaining["news"]["reason"], "provider_restriction")
        self.assertIn("news_verification", remaining["news"]["suggested_next_source"])


if __name__ == "__main__":
    unittest.main()
