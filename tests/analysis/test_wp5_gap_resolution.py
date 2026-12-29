"""WP5 tests: typed gap resolution, deterministic dependencies callback, validated extraction."""

# pylint: disable=missing-class-docstring,missing-function-docstring

from __future__ import annotations

import copy
import unittest
from datetime import UTC, datetime

from invest.analysis.research_loop import (
    ResearchPolicy,
    make_dependencies_adapter,
    make_deterministic_dependencies_callback,
    make_validated_extraction_adapter,
    run_research_loop,
    validate_extraction_rows,
)

AS_OF = datetime(2026, 12, 1, tzinfo=UTC)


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


def _dependencies_state() -> dict:
    return {
        "company_id": "acme",
        "guidance": {"available": True, "by_metric": {"revenue": {"evidence_ids": ["G1"]}}},
        "dependencies": {
            "dependencies": [
                {
                    "edge_id": "e-fx",
                    "factor_id": "fx",
                    "cause_id": "fx",
                    "direction": 1,
                    "effect_unit": "pct_of_revenue",
                    "sensitivity": {"low": None, "base": None, "high": None, "unit": "pct_of_revenue"},
                    "relationship": "qualitative",
                    "quantified": False,
                    "evidence_ids": [],
                    "supporting_evidence_ids": [],
                },
                {
                    "edge_id": "e-rates",
                    "factor_id": "rates",
                    "cause_id": "rates",
                    "direction": -1,
                    "effect_unit": "usd_m",
                    "sensitivity": {"low": None, "base": None, "high": None, "unit": "usd_m"},
                    "relationship": "qualitative",
                    "quantified": False,
                    "evidence_ids": [],
                    "supporting_evidence_ids": [],
                },
            ],
            "coverage": {"accepted_edges": 2, "quantitative_edges": 0, "qualitative_factor_ids": ["fx", "rates"]},
            "material_driver_candidates": [{"factor_id": "fx", "score": 3}, {"factor_id": "rates", "score": 1}],
        },
    }


def _quantitative_evidence() -> list[dict]:
    return [
        {
            "evidence_id": "E-FX",
            "text": "Fuel cost sensitivity for factor fx is 2.5% of revenue per 10% move.",
            "factor_id": "fx",
            "sensitivity": {"base": 2.5, "low": 2.0, "high": 3.0, "unit": "pct_of_revenue"},
        },
        {
            "evidence_id": "E-RATE",
            "text": "Rates exposure for factor rates changes profit by -0.8 USD_m per move.",
            "factor_id": "rates",
            "sensitivity": {"base": -0.8, "low": -1.0, "high": -0.5, "unit": "usd_m"},
        },
    ]


def _remaining(artifact):
    return {row["gap_id"]: row for row in artifact["remaining_questions"]}


class DeterministicDependenciesTests(unittest.TestCase):
    def test_resolves_from_refreshed_evidence_and_touches_only_dependencies(self):
        state = _dependencies_state()
        before = copy.deepcopy(state)
        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(),
            adapters={"dependencies": make_dependencies_adapter(extract_dependencies=make_deterministic_dependencies_callback(), evidence_source=_quantitative_evidence())},
            as_of=AS_OF,
        )
        self.assertEqual(artifact["final_gaps"][0]["status"], "resolved")
        self.assertEqual(state["dependencies"]["coverage"]["quantitative_edges"], 2)
        # Only the intended downstream field changed.
        self.assertEqual(state["guidance"], before["guidance"])
        self.assertEqual(state["company_id"], before["company_id"])
        action = artifact["actions"][0]
        self.assertEqual(action["reported_requests"], 0)
        self.assertEqual(action["reported_cost_eur"], 0.0)
        self.assertEqual(action["resolution_kind"], "resolved")
        self.assertEqual(set(action["evidence_ids"]), {"E-FX", "E-RATE"})
        self.assertEqual(action["provenance"]["matched_edge_ids"], ["e-fx", "e-rates"])
        # Verified coefficients are installed under the graph contract, not just flagged.
        edges = {row["edge_id"]: row for row in state["dependencies"]["dependencies"]}
        self.assertEqual(edges["e-fx"]["sensitivity"], {"low": 2.0, "base": 2.5, "high": 3.0, "unit": "pct_of_revenue"})
        self.assertEqual(edges["e-fx"]["relationship"], "linear")
        self.assertEqual(edges["e-fx"]["supporting_evidence_ids"], ["E-FX"])
        # Negative stated coefficient installs as magnitude; declared direction carries the sign.
        self.assertEqual(edges["e-rates"]["sensitivity"]["base"], 0.8)
        self.assertEqual(edges["e-rates"]["direction"], -1)
        self.assertEqual(action["provenance"]["installed_coefficients"]["e-fx"]["base"], 2.5)

    def test_partial_evidence_stays_in_progress_not_resolved(self):
        state = _dependencies_state()
        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(max_actions_per_gap=1),
            adapters={"dependencies": make_dependencies_adapter(extract_dependencies=make_deterministic_dependencies_callback(), evidence_source=_quantitative_evidence()[:1])},
            as_of=AS_OF,
        )
        self.assertEqual(state["dependencies"]["coverage"]["quantitative_edges"], 1)
        self.assertEqual(artifact["final_gaps"][0]["status"], "in_progress")

    def test_no_matching_evidence_is_insufficient_evidence_at_zero_spend(self):
        state = _dependencies_state()
        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(),
            adapters={"dependencies": make_dependencies_adapter(extract_dependencies=make_deterministic_dependencies_callback(), evidence_source=[])},
            as_of=AS_OF,
        )
        remaining = _remaining(artifact)["dependencies"]
        self.assertEqual(remaining["reason"], "insufficient_evidence")
        self.assertEqual(remaining["resolution_kind"], "insufficient_evidence")
        self.assertEqual(artifact["actions"][0]["charged_cost_eur"], 0.0)
        self.assertEqual(artifact["actions"][0]["charged_requests"], 0)

    def test_not_disclosed_evidence_is_typed_not_disclosed(self):
        state = _dependencies_state()
        evidence = [{"evidence_id": "E-ND", "text": "The filing states the fx sensitivity is not disclosed.", "factor_id": "fx"}]
        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(),
            adapters={"dependencies": make_dependencies_adapter(extract_dependencies=make_deterministic_dependencies_callback(), evidence_source=evidence)},
            as_of=AS_OF,
        )
        remaining = _remaining(artifact)["dependencies"]
        self.assertEqual(remaining["reason"], "not_disclosed")
        self.assertEqual(remaining["resolution_kind"], "not_disclosed")

    def test_provider_quota_evidence_is_typed_provider_quota(self):
        state = _dependencies_state()
        evidence = [{"evidence_id": "E-Q", "text": "provider quota exceeded: rate limit for fx", "factor_id": "fx"}]
        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(),
            adapters={"dependencies": make_dependencies_adapter(extract_dependencies=make_deterministic_dependencies_callback(), evidence_source=evidence)},
            as_of=AS_OF,
        )
        remaining = _remaining(artifact)["dependencies"]
        self.assertEqual(remaining["resolution_kind"], "provider_quota")
        self.assertIn("provider_quota", artifact["stopping_reasons"])
        self.assertEqual(artifact["actions"][0]["charged_cost_eur"], 0.0)

    def test_budget_deferred_callback_classification(self):
        callback = make_deterministic_dependencies_callback()
        result = callback([], _dependencies_state(), {"remaining_cost_eur": 0.0, "remaining_http_requests": 5})
        self.assertEqual(result["limitation_kind"], "budget_deferred")
        self.assertEqual(result["requests"], 0)
        self.assertEqual(result["cost_eur"], 0.0)

    def _single_edge_run(self, mutate_state, evidence):
        state = _dependencies_state()
        state["dependencies"]["dependencies"] = state["dependencies"]["dependencies"][:1]
        state["dependencies"]["coverage"] = {"accepted_edges": 1, "quantitative_edges": 0, "qualitative_factor_ids": ["fx"]}
        if mutate_state is not None:
            mutate_state(state)
        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(),
            adapters={"dependencies": make_dependencies_adapter(extract_dependencies=make_deterministic_dependencies_callback(), evidence_source=evidence)},
            as_of=AS_OF,
        )
        return state, artifact

    def test_metadata_only_quantified_marker_never_resolves(self):
        evidence = [{"evidence_id": "E-META", "text": "Fuel sensitivity for fx is described qualitatively.", "factor_id": "fx", "quantified": True, "metadata": {"quantified": True}}]
        state, artifact = self._single_edge_run(None, evidence)
        edge = state["dependencies"]["dependencies"][0]
        self.assertFalse(edge["quantified"])
        self.assertIsNone(edge["sensitivity"]["base"])
        self.assertNotEqual(artifact["final_gaps"][0]["status"], "resolved")
        self.assertEqual(_remaining(artifact)["dependencies"]["resolution_kind"], "insufficient_evidence")

    def test_arbitrary_value_without_sensitivity_contract_never_resolves(self):
        evidence = [{"evidence_id": "E-VAL", "text": "Fuel exposure for fx totals 999 units.", "factor_id": "fx", "value": 999, "unit": "pct_of_revenue"}]
        state, artifact = self._single_edge_run(None, evidence)
        self.assertFalse(state["dependencies"]["dependencies"][0]["quantified"])
        self.assertNotEqual(artifact["final_gaps"][0]["status"], "resolved")

    def test_wrong_unit_wrong_sign_missing_direction_and_absent_number_fail_closed(self):
        cases = [
            (
                {"evidence_id": "E-U", "text": "Fuel sensitivity for fx is 2.5 pct.", "factor_id": "fx", "sensitivity": {"base": 2.5, "unit": "usd_m"}},
                None,
            ),
            (
                {"evidence_id": "E-S", "text": "Fuel sensitivity for fx is -2.5 pct of revenue.", "factor_id": "fx", "sensitivity": {"base": -2.5, "unit": "pct_of_revenue"}},
                None,
            ),
            (
                {"evidence_id": "E-N", "text": "Fuel sensitivity for fx is 2.5 pct of revenue.", "factor_id": "fx", "sensitivity": {"base": 7.7, "unit": "pct_of_revenue"}},
                None,
            ),
            (
                {"evidence_id": "E-D", "text": "Fuel sensitivity for fx is 2.5 pct of revenue.", "factor_id": "fx", "sensitivity": {"base": 2.5, "unit": "pct_of_revenue"}},
                lambda state: state["dependencies"]["dependencies"][0].pop("direction"),
            ),
        ]
        for row, mutate in cases:
            with self.subTest(evidence_id=row["evidence_id"]):
                state, artifact = self._single_edge_run(mutate, [row])
                self.assertFalse(state["dependencies"]["dependencies"][0]["quantified"])
                self.assertNotEqual(artifact["final_gaps"][0]["status"], "resolved")

    def test_contradictory_coefficients_fail_closed(self):
        evidence = [
            {"evidence_id": "E-A", "text": "Fuel sensitivity for fx is 2.5 pct of revenue.", "factor_id": "fx", "sensitivity": {"base": 2.5, "unit": "pct_of_revenue"}},
            {"evidence_id": "E-B", "text": "Fuel sensitivity for fx is 3.0 pct of revenue.", "factor_id": "fx", "sensitivity": {"base": 3.0, "unit": "pct_of_revenue"}},
        ]
        state, artifact = self._single_edge_run(None, evidence)
        self.assertFalse(state["dependencies"]["dependencies"][0]["quantified"])
        self.assertIn("e-fx", artifact["actions"][0]["provenance"]["contradictory_edge_ids"])


class TypedResolutionLoopTests(unittest.TestCase):
    def test_no_route_claims_no_spend(self):
        state = {"company_id": "acme", "news": {"items": []}}
        artifact = run_research_loop(state=state, acquisition={"evidence": []}, policy=_policy(), adapters={}, as_of=AS_OF)
        action = artifact["actions"][0]
        self.assertEqual(action["reported_requests"], 0)
        self.assertEqual(action["reported_cost_eur"], 0.0)
        self.assertEqual(action["charged_requests"], 0)
        self.assertEqual(action["charged_cost_eur"], 0.0)
        self.assertEqual(action["resolution_kind"], "no_route")
        remaining = _remaining(artifact)["news_and_events"]
        self.assertEqual(remaining["reason"], "no_route")
        self.assertEqual(remaining["resolution_kind"], "no_route")

    def test_budget_deferred_adapter_is_typed_and_spends_nothing(self):
        def denied(gap, state, budget):
            return {"error": "budget_deferred:remaining cap exhausted", "limitation_kind": "budget_deferred", "requests": 0, "cost_eur": 0.0}

        state = {"company_id": "acme", "news": {"items": []}}
        artifact = run_research_loop(state=state, acquisition={"evidence": []}, policy=_policy(), adapters={"news": denied}, as_of=AS_OF)
        remaining = _remaining(artifact)["news_and_events"]
        self.assertEqual(remaining["resolution_kind"], "budget_deferred")
        self.assertEqual(artifact["actions"][0]["charged_cost_eur"], 0.0)
        self.assertEqual(artifact["budget_used"]["cost_eur"], 0.0)


_REGISTRY = [{"evidence_id": "NOTE1", "text": "Revenue was EUR 125 million in FY2025; adjusted revenue 126 million.", "source_document": "10-K 2025", "available_at": "2026-02-01"}]


def _fact(**overrides):
    fact = {
        "evidence_id": "NOTE1",
        "quote": "Revenue was EUR 125 million in FY2025",
        "source_document": "10-K 2025",
        "metric": "revenue",
        "date": "2026-02-01",
        "scope": "acme",
        "currency": "EUR",
        "unit": "million",
        "actual_vs_guidance": "actual",
        "value": 125,
    }
    fact.update(overrides)
    return fact


class ValidatedExtractionTests(unittest.TestCase):
    def test_valid_fact_passes_and_invented_value_is_rejected(self):
        valid, rejections = validate_extraction_rows([_fact()], registry_rows=_REGISTRY, as_of="2026-12-01")
        self.assertEqual(len(valid), 1)
        self.assertEqual(rejections, [])
        valid, rejections = validate_extraction_rows([_fact(value=999)], registry_rows=_REGISTRY, as_of="2026-12-01")
        self.assertEqual(valid, [])
        self.assertIn("invented_value_not_in_quote", rejections[0]["reasons"])

    def test_missing_fields_source_mismatch_and_future_date_are_rejected(self):
        cases = [
            (_fact(currency=None, unit=None), "missing_currency_or_unit"),
            (_fact(evidence_id="UNKNOWN"), "source_mismatch:evidence_not_in_registry"),
            (_fact(quote="Revenue was USD 77 million elsewhere"), "source_mismatch:quote_not_in_source_text"),
            (_fact(date="2027-01-01"), "date_after_as_of"),
            (_fact(source_document="Other filing"), "source_mismatch:source_document"),
            (_fact(actual_vs_guidance="forecast"), "missing_or_invalid_actual_vs_guidance"),
        ]
        for fact, reason in cases:
            with self.subTest(reason=reason):
                valid, rejections = validate_extraction_rows([fact], registry_rows=_REGISTRY, as_of="2026-12-01")
                self.assertEqual(valid, [])
                self.assertIn(reason, rejections[0]["reasons"])

    def test_duplicate_and_contradictory_facts_are_rejected(self):
        _, rejections = validate_extraction_rows([_fact(), _fact()], registry_rows=_REGISTRY, as_of="2026-12-01")
        self.assertEqual(len(rejections), 1)
        self.assertIn("duplicate_fact", rejections[0]["reasons"])
        contradictory = _fact(quote="adjusted revenue 126 million", value=126)
        valid, rejections = validate_extraction_rows([_fact(), contradictory], registry_rows=_REGISTRY, as_of="2026-12-01")
        self.assertEqual(len(valid), 1)
        self.assertIn("contradictory_fact", rejections[0]["reasons"])

    def test_valid_extraction_resolves_and_changes_only_dependencies(self):
        state = _dependencies_state()
        before = copy.deepcopy(state)

        def extract(gap, research_state, evidence, budget):
            del gap, research_state, evidence, budget
            return {"candidate_facts": [_fact()], "requests": 1, "cost_eur": 0.01}

        def projector(facts, research_state, gap):
            del research_state, gap
            cited = facts[0]["evidence_id"]
            return {
                "dependencies": {
                    "dependencies": [
                        {"edge_id": "e-fx", "factor_id": "fx", "quantified": True, "evidence_ids": [cited]},
                        {"edge_id": "e-rates", "factor_id": "rates", "quantified": True, "evidence_ids": [cited]},
                    ],
                    "coverage": {"accepted_edges": 2, "quantitative_edges": 2, "qualitative_factor_ids": []},
                }
            }

        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(),
            adapters={"dependencies": make_validated_extraction_adapter(extract=extract, evidence_source=_REGISTRY, state_keys=("dependencies",), projector=projector)},
            as_of=AS_OF,
        )
        self.assertEqual(artifact["final_gaps"][0]["status"], "resolved")
        self.assertEqual(state["guidance"], before["guidance"])
        self.assertEqual(state["dependencies"]["coverage"]["quantitative_edges"], 2)
        self.assertEqual(artifact["actions"][0]["provenance"]["validated_count"], 1)
        self.assertEqual(artifact["actions"][0]["charged_cost_eur"], 0.01)

    def test_malformed_extraction_applies_no_state_updates(self):
        state = _dependencies_state()
        before = copy.deepcopy(state)
        projector_calls = []

        def extract(gap, research_state, evidence, budget):
            del gap, research_state, evidence, budget
            return {"candidate_facts": [_fact(value=999)], "requests": 1, "cost_eur": 0.01}

        def projector(facts, research_state, gap):
            projector_calls.append(facts)
            return {"dependencies": {"dependencies": [], "coverage": {"accepted_edges": 2, "quantitative_edges": 2}}}

        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(),
            adapters={"dependencies": make_validated_extraction_adapter(extract=extract, evidence_source=_REGISTRY, state_keys=("dependencies",), projector=projector)},
            as_of=AS_OF,
        )
        self.assertEqual(projector_calls, [])
        self.assertEqual(state["dependencies"], before["dependencies"])
        remaining = _remaining(artifact)["dependencies"]
        self.assertEqual(remaining["resolution_kind"], "insufficient_evidence")
        action = artifact["actions"][0]
        self.assertEqual(action["provenance"]["validated_count"], 0)
        self.assertEqual(action["provenance"]["rejected_count"], 1)
        # Honest accounting: the rejected call still reports/charges its spend.
        self.assertEqual(action["reported_cost_eur"], 0.01)
        self.assertEqual(action["charged_cost_eur"], 0.01)

    def test_numberless_quote_cannot_support_invented_value(self):
        registry = [{"evidence_id": "NOTE2", "text": "Revenue grew strongly year over year.", "source_document": "10-K 2025", "available_at": "2026-02-01"}]
        fact = _fact(evidence_id="NOTE2", quote="Revenue grew strongly year over year", value=999)
        valid, rejections = validate_extraction_rows([fact], registry_rows=registry, as_of="2026-12-01")
        self.assertEqual(valid, [])
        self.assertIn("invented_value_not_in_quote", rejections[0]["reasons"])

    def test_absent_registry_and_unverifiable_source_fail_closed(self):
        valid, rejections = validate_extraction_rows([_fact()], registry_rows=None, as_of="2026-12-01")
        self.assertEqual(valid, [])
        self.assertIn("source_mismatch:evidence_registry_empty", rejections[0]["reasons"])
        sourceless = [{"evidence_id": "NOTE1", "text": _REGISTRY[0]["text"], "available_at": "2026-02-01"}]
        valid, rejections = validate_extraction_rows([_fact()], registry_rows=sourceless, as_of="2026-12-01")
        self.assertEqual(valid, [])
        self.assertIn("source_mismatch:source_document_unverifiable", rejections[0]["reasons"])

    def test_updates_without_any_candidate_facts_apply_nothing(self):
        state = _dependencies_state()
        before = copy.deepcopy(state)
        projector_calls = []

        def extract(gap, research_state, evidence, budget):
            del gap, research_state, evidence, budget
            return {
                "state_updates": {"dependencies": {"dependencies": [], "coverage": {"accepted_edges": 2, "quantitative_edges": 2, "qualitative_factor_ids": []}}},
                "requests": 1,
                "cost_eur": 0.01,
                "resolved": True,
            }

        def projector(facts, research_state, gap):
            projector_calls.append(facts)
            return {"dependencies": {"dependencies": [], "coverage": {"accepted_edges": 2, "quantitative_edges": 2}}}

        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(),
            adapters={"dependencies": make_validated_extraction_adapter(extract=extract, evidence_source=_REGISTRY, state_keys=("dependencies",), projector=projector)},
            as_of=AS_OF,
        )
        self.assertEqual(projector_calls, [])
        self.assertEqual(state["dependencies"], before["dependencies"])
        self.assertNotEqual(artifact["final_gaps"][0]["status"], "resolved")
        self.assertEqual(_remaining(artifact)["dependencies"]["resolution_kind"], "insufficient_evidence")
        # Usage accounting is preserved even though nothing was applied.
        self.assertEqual(artifact["actions"][0]["charged_cost_eur"], 0.01)

    def test_undeclared_projected_updates_are_rejected_wholesale(self):
        state = _dependencies_state()
        before = copy.deepcopy(state)

        def extract(gap, research_state, evidence, budget):
            del gap, research_state, evidence, budget
            return {"candidate_facts": [_fact()], "requests": 1, "cost_eur": 0.01}

        def projector(facts, research_state, gap):
            del research_state, gap
            return {
                "guidance": {"available": True, "resolved_by_extraction": True, "evidence_ids": [facts[0]["evidence_id"]]},
                "dependencies": {"dependencies": [], "coverage": {"accepted_edges": 2, "quantitative_edges": 2, "qualitative_factor_ids": []}, "evidence_ids": [facts[0]["evidence_id"]]},
            }

        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(),
            adapters={"dependencies": make_validated_extraction_adapter(extract=extract, evidence_source=_REGISTRY, state_keys=("dependencies",), projector=projector)},
            as_of=AS_OF,
        )
        self.assertEqual(state["guidance"], before["guidance"])
        self.assertEqual(state["dependencies"], before["dependencies"])
        provenance = artifact["actions"][0]["provenance"]
        self.assertIn("guidance", provenance["undeclared_state_keys"])
        self.assertFalse(artifact["actions"][0]["resolved"])

    def test_updates_citing_foreign_or_no_evidence_are_rejected(self):
        cases = [
            {"dependencies": [], "coverage": {"accepted_edges": 2, "quantitative_edges": 2}, "evidence_ids": ["FAKE"]},
            {"dependencies": [], "coverage": {"accepted_edges": 2, "quantitative_edges": 2}},
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                state = _dependencies_state()
                before = copy.deepcopy(state)

                def extract(gap, research_state, evidence, budget):
                    del gap, research_state, evidence, budget
                    return {"candidate_facts": [_fact()], "requests": 1, "cost_eur": 0.01}

                def projector(facts, research_state, gap, payload=payload):
                    del facts, research_state, gap
                    return {"dependencies": payload}

                artifact = run_research_loop(
                    state=state,
                    acquisition={"evidence": []},
                    policy=_policy(),
                    adapters={"dependencies": make_validated_extraction_adapter(extract=extract, evidence_source=_REGISTRY, state_keys=("dependencies",), projector=projector)},
                    as_of=AS_OF,
                )
                self.assertEqual(state["dependencies"], before["dependencies"])
                self.assertFalse(artifact["actions"][0]["resolved"])
                self.assertTrue(artifact["actions"][0]["provenance"].get("rejected_state_updates"))

    def test_invented_downstream_value_with_matching_citation_cannot_update(self):
        # Regression: a model return citing the READY valid fact id but carrying an
        # invented downstream numeric/state write must not update anything; only the
        # trusted projector's fact-derived payload may write the declared key.
        state = _dependencies_state()
        before = copy.deepcopy(state)

        def extract(gap, research_state, evidence, budget):
            del gap, research_state, evidence, budget
            return {
                "candidate_facts": [_fact()],
                "state_updates": {
                    "dependencies": {
                        "dependencies": [],
                        "coverage": {"accepted_edges": 2, "quantitative_edges": 2, "qualitative_factor_ids": []},
                        "evidence_ids": ["NOTE1"],
                        "invented_value": 999,
                    }
                },
                "resolved": True,
                "requests": 1,
                "cost_eur": 0.01,
            }

        # Without a projector the model-controlled write/resolved flags apply nothing.
        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(max_actions_per_gap=1),
            adapters={"dependencies": make_validated_extraction_adapter(extract=extract, evidence_source=_REGISTRY, state_keys=("dependencies",))},
            as_of=AS_OF,
        )
        self.assertEqual(state["dependencies"], before["dependencies"])
        self.assertNotEqual(artifact["final_gaps"][0]["status"], "resolved")
        self.assertEqual(set(artifact["actions"][0]["provenance"]["ignored_model_controlled_keys"]), {"state_updates", "resolved"})

        # With a trusted projector, only its fact-derived payload reaches the declared key.
        def projector(facts, research_state, gap):
            del research_state, gap
            return {
                "dependencies": {
                    "dependencies": [
                        {"edge_id": "e-fx", "factor_id": "fx", "quantified": True, "evidence_ids": [facts[0]["evidence_id"]]},
                        {"edge_id": "e-rates", "factor_id": "rates", "quantified": True, "evidence_ids": [facts[0]["evidence_id"]]},
                    ],
                    "coverage": {"accepted_edges": 2, "quantitative_edges": 2, "qualitative_factor_ids": []},
                    "projected_value": facts[0]["value"],
                }
            }

        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(),
            adapters={"dependencies": make_validated_extraction_adapter(extract=extract, evidence_source=_REGISTRY, state_keys=("dependencies",), projector=projector)},
            as_of=AS_OF,
        )
        self.assertEqual(artifact["final_gaps"][0]["status"], "resolved")
        self.assertEqual(state["dependencies"]["projected_value"], 125)
        self.assertNotIn("invented_value", state["dependencies"])
        self.assertEqual(state["guidance"], before["guidance"])


if __name__ == "__main__":
    unittest.main()
