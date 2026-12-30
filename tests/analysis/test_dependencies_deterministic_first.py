# pylint: disable=line-too-long,missing-function-docstring
"""Section 2 deterministic-first dependency extraction (offline, stub AI only).

Covers: zero estimation AI call when disclosed proposals cover all material
candidates; filtered resolved evidence + resolved-factor context when
unresolved candidates remain; deterministic values prevailing over a duplicate
AI re-proposal; follow-up reruns never dropping/duplicating disclosed
proposals; and unsupported quantitative gaps staying qualitative without the
paid method-E fallback call.
"""

from __future__ import annotations

import copy
import unittest
from datetime import UTC, datetime
from pathlib import Path

from invest.analysis.dependencies import (
    _material_new_evidence_ids,
    _merge_disclosed_for_estimation,
    _merge_disclosed_proposals,
    _method_e_fallback_supported,
    _prepare_registry,
    run_generic_dependency_research,
)
from invest.analysis.disclosed_sensitivities import parse_disclosed_sensitivities
from invest.config import fixtures_dir

AS_OF = datetime(2026, 12, 26, tzinfo=UTC)
QUOTE = (
    "For the year 2026, a $1 per barrel change in the Brent price would have an approximately $700 million annual "
    "after-tax effect on Upstream consolidated plus equity company earnings, excluding the impact of derivative instruments."
)
JET_EVIDENCE_TEXT = "Jet fuel crack spread costs affect operating expense and operating profit."


def _parsed_sensitivity() -> dict:
    rows = parse_disclosed_sensitivities(QUOTE, source_url="https://sec.example/10k")
    assert len(rows) == 1
    row = dict(rows[0])
    row["evidence_id"] = "DISCLOSED_EV"
    return row


def _factor_id(fragment: str) -> str:
    registry, _shared = _prepare_registry({}, {}, AS_OF, fixtures_dir())
    for factor in registry.factors():
        if fragment in factor.factor_id:
            return factor.factor_id
    raise AssertionError(f"factor containing {fragment!r} not registered: {[f.factor_id for f in registry.factors()]}")


NO_REQUEST_PLAN = {
    "assessment": {"initial_evidence_sufficient": True, "missing_information": [], "economic_justification": "sufficient"},
    "research_requests": [],
    "stop_conditions": [],
}
JET_FOLLOWUP_PLAN = {
    "assessment": {"initial_evidence_sufficient": False, "missing_information": ["jet fuel sensitivity"], "economic_justification": "material jet fuel exposure needs quantification"},
    "research_requests": [
        {
            "request_id": "jet_sensitivity",
            "source_route": "sec_filing_search",
            "company_id": "testco",
            "forms": ["10-K"],
            "query_terms": ["jet fuel crack spread"],
            "reason": "quantified jet fuel sensitivity",
            "max_items": 2,
        }
    ],
    "stop_conditions": [],
}


class _StubExecutor:
    """Executor stub returning fixed new evidence records for planner requests."""

    def __init__(self, records: list[dict]):
        self.records = records
        self.calls = 0

    def execute(self, requests, catalog, *, as_of=None, company_id=None):
        self.calls += 1
        return {
            "evidence": copy.deepcopy(self.records),
            "series": {},
            "ledger": [{"source_route": req.get("source_route"), "status": "ok"} for req in requests],
            "source_urls": [],
        }


class _StubAI:
    """Recording stub: planner returns a no-request plan (or a follow-up plan after call 1)."""

    def __init__(
        self,
        *,
        estimation_payload: dict | list[dict] | None = None,
        followup_planner_payload: dict | None = None,
    ):
        self.calls: list[dict] = []
        self._estimation_queue: list[dict] | None = list(estimation_payload) if isinstance(estimation_payload, list) else None
        self.estimation_payload = {"dependencies": [], "refusals": [], "additional_research_needed": []} if estimation_payload is None or isinstance(estimation_payload, list) else estimation_payload
        self.followup_planner_payload = followup_planner_payload
        self._planner_calls = 0
        self.budget_eur = 10.0
        self.spent_eur = 0.0
        self.as_of_cutoff: str | None = None
        self.offline = False
        self.use_result_cache = False

    def chat_json(self, role, system, user, *, max_output_tokens=700, **kwargs):
        self.calls.append({"role": role, "system": system, "user": user, "kwargs": dict(kwargs)})
        if role.startswith("research_planner"):
            self._planner_calls += 1
            if self._planner_calls > 1 and self.followup_planner_payload is not None:
                return copy.deepcopy(self.followup_planner_payload)
            return copy.deepcopy(NO_REQUEST_PLAN)
        if role.startswith("estimation_planner"):
            if self._estimation_queue:
                payload = self._estimation_queue[0]
                if len(self._estimation_queue) > 1:
                    self._estimation_queue.pop(0)
                return copy.deepcopy(payload)
            return copy.deepcopy(self.estimation_payload)
        return {}

    def usage_summary(self) -> dict:
        return {
            "calls": len(self.calls),
            "input_tokens": 0,
            "output_tokens": 0,
            "estimated_cost_usd": 0.0,
            "estimated_cost_eur": 0.0,
            "call_records": [],
        }

    def estimation_calls(self) -> list[dict]:
        return [call for call in self.calls if call["role"].startswith("estimation_planner")]


def _evidence(*, with_jet: bool) -> list[dict]:
    rows = [
        {"evidence_id": "DISCLOSED_EV", "company_id": "testco", "kind": "disclosed_sensitivity_excerpt", "text": QUOTE},
        {
            "evidence_id": "EV_REVENUE",
            "company_id": "testco",
            "kind": "sec_company_fact",
            "text": "testco revenue = 10,000.000 USD million from SEC companyfacts annual period 2026-01-01.",
            "metadata": {"metric": "revenue"},
        },
        {
            "evidence_id": "EV_OPINC",
            "company_id": "testco",
            "kind": "sec_company_fact",
            "text": "testco operating_income = 2,000.000 USD million from SEC companyfacts annual period 2026-01-01.",
            "metadata": {"metric": "operating_income"},
        },
        {"evidence_id": "EV_BRENT", "company_id": "testco", "kind": "filing_excerpt", "text": "Brent crude production earnings are sensitive to Brent crude prices."},
    ]
    if with_jet:
        rows.append({"evidence_id": "EV_JET", "company_id": "testco", "kind": "filing_excerpt", "text": JET_EVIDENCE_TEXT})
    return rows


def _run(*, client: _StubAI, evidence: list[dict], sensitivities: list[dict], market: dict, depth: str = "standard", executor: _StubExecutor | None = None) -> dict:
    acquisition = {
        "conditions_report": {"as_of": AS_OF.isoformat()},
        "series": {},
        "evidence": list(evidence),
        "evidence_by_id": {record["evidence_id"]: record for record in evidence},
        "catalog": {"companies": {"testco": {"name": "TestCo Energy"}}, "routes": {}, "fred_series_allowed": {}},
        "company_context": {"company_id": "testco", "name": "TestCo Energy"},
        "ledger": [],
    }
    if executor is not None:
        acquisition["executor"] = executor
    return run_generic_dependency_research(
        company_id="testco",
        identity={"name": "TestCo Energy"},
        financial_package={
            "reporting_currency": "USD",
            "company_inputs": {"actuals": {"revenue": 10000.0, "operating_income": 2000.0, "capex": 500.0, "net_income": 1500.0}},
        },
        acquisition=acquisition,
        market=market,
        ai_client=client,
        as_of=AS_OF,
        depth=depth,
        fixtures=Path(fixtures_dir()),
        disclosed_sensitivities={"available": bool(sensitivities), "sensitivities": sensitivities},
    )


def _jet_qualitative_payload(*, additional: list[str] | None = None) -> dict:
    return {
        "dependencies": [
            {
                "dependency_id": "jet_qual",
                "existing_factor_id": _factor_id("jet_fuel_crack_spread"),
                "effect_node": "testco.operating_profit",
                "effect_unit": "USD_m",
                "financial_line": "operating_profit",
                "mechanism": "Jet fuel crack spread affects operating profit through fuel expense.",
                "direction": "negative",
                "estimation_method": "F_qualitative_only",
                "evidence_ids": ["EV_JET"],
                "missing_information": ["quantified jet fuel sensitivity"],
                "limitations": ["no quantified coefficient in evidence"],
            }
        ],
        "refusals": [],
        "additional_research_needed": additional or [],
    }


BRENT_MARKET = {"industry": "Brent crude oil production", "sector": "Energy", "description": "Upstream Brent crude producer", "country": "US"}
JET_MARKET = {"industry": "Airline jet fuel operations", "sector": "Industrials", "description": "Airline exposed to jet fuel crack spread", "country": "US"}


class DeterministicFirstTests(unittest.TestCase):
    def test_zero_estimation_call_when_disclosed_covers_material_candidates(self):
        client = _StubAI(estimation_payload={"dependencies": [{"dependency_id": "should_not_be_used"}], "refusals": [], "additional_research_needed": []})
        result = _run(client=client, evidence=_evidence(with_jet=False), sensitivities=[_parsed_sensitivity()], market=BRENT_MARKET)
        self.assertEqual(client.estimation_calls(), [])
        self.assertEqual(result["research"]["mode"], "deterministic_only")
        self.assertTrue(result["research"]["payload"]["deterministic_only"])
        self.assertTrue(result["research"]["call"]["deterministic_only"])
        diagnostics = result["disclosed_proposal_diagnostics"]
        self.assertTrue(diagnostics["deterministic_only"])
        self.assertEqual(diagnostics["unresolved_material_candidate_factor_ids"], [])
        self.assertIn(_factor_id("brent_crude"), diagnostics["covered_factor_ids"])
        brent_rows = [row for row in result["dependencies"] if row["cause_id"] == _factor_id("brent_crude")]
        self.assertEqual(len(brent_rows), 1)
        self.assertTrue(brent_rows[0]["quantified"])
        self.assertAlmostEqual(brent_rows[0]["uncertainty"]["base"], 175.0)  # annual 700 / quarters_per_year

    def test_filtered_evidence_and_resolved_context_when_unresolved_remain(self):
        client = _StubAI(estimation_payload=_jet_qualitative_payload())
        result = _run(client=client, evidence=_evidence(with_jet=True), sensitivities=[_parsed_sensitivity()], market=BRENT_MARKET)
        self.assertEqual(len(client.estimation_calls()), 1)  # first estimation only; no fallback call
        user = client.estimation_calls()[0]["user"]
        self.assertNotIn("DISCLOSED_EV", user)
        self.assertNotIn("$700 million", user)
        self.assertIn("EV_JET", user)  # evidence for the unresolved exposure preserved
        self.assertIn("already resolved quantitatively", user)
        self.assertIn(_factor_id("jet_fuel_crack_spread"), user)  # unresolved candidate passed to the model
        self.assertIn(_factor_id("brent_crude"), diagnostics_covered(result))
        # Deterministic Brent edge still quantified at the disclosed value.
        brent_rows = [row for row in result["dependencies"] if row["cause_id"] == _factor_id("brent_crude")]
        self.assertEqual(len(brent_rows), 1)
        self.assertAlmostEqual(brent_rows[0]["uncertainty"]["base"], 175.0)

    def test_deterministic_value_prevails_over_duplicate_ai_reproposal(self):
        payload = _jet_qualitative_payload()
        payload["dependencies"].insert(
            0,
            {
                "dependency_id": "ai_brent_wrong",
                "existing_factor_id": _factor_id("brent_crude"),
                "effect_node": "testco.net_income",
                "effect_unit": "USD_m",
                "financial_line": "upstream_earnings_after_tax",
                "mechanism": "AI reproposal of the disclosed Brent sensitivity.",
                "direction": "positive",
                "estimation_method": "A_direct_disclosed_sensitivity",
                "formula": "disclosed_annual_sensitivity_m / quarters_per_year",
                "inputs": [{"name": "disclosed_annual_sensitivity_m", "low": 9999, "base": 9999, "high": 9999, "unit": "USD_m", "evidence_ids": ["DISCLOSED_EV"], "assumption": False}],
                "evidence_ids": ["DISCLOSED_EV"],
            },
        )
        client = _StubAI(estimation_payload=payload)
        result = _run(client=client, evidence=_evidence(with_jet=True), sensitivities=[_parsed_sensitivity()], market=BRENT_MARKET)
        payload_deps = result["research"]["payload"]["dependencies"]
        brent_deps = [dep for dep in payload_deps if dep.get("existing_factor_id") == _factor_id("brent_crude")]
        self.assertEqual(len(brent_deps), 1)
        self.assertEqual(brent_deps[0]["dependency_id"], payload_deps[0]["dependency_id"])  # deterministic prepended
        self.assertAlmostEqual(brent_deps[0]["inputs"][0]["base"], 700.0)
        brent_rows = [row for row in result["dependencies"] if row["cause_id"] == _factor_id("brent_crude")]
        self.assertEqual(len(brent_rows), 1)
        self.assertAlmostEqual(brent_rows[0]["uncertainty"]["base"], 175.0)

    def test_followup_rerun_never_drops_or_duplicates_disclosed(self):
        client = _StubAI(estimation_payload=_jet_qualitative_payload(additional=["quantified jet fuel sensitivity"]))
        result = _run(client=client, evidence=_evidence(with_jet=True), sensitivities=[_parsed_sensitivity()], market=BRENT_MARKET)
        self.assertEqual(len(client.estimation_calls()), 2)  # first + post-follow-up rerun
        payload_deps = result["research"]["payload"]["dependencies"]
        disclosed_ids = result["research"]["payload"]["prepended_disclosed_sensitivity_proposals"]
        self.assertEqual(len(disclosed_ids), 1)
        self.assertEqual([dep["dependency_id"] for dep in payload_deps].count(disclosed_ids[0]), 1)
        brent_rows = [row for row in result["dependencies"] if row["cause_id"] == _factor_id("brent_crude")]
        self.assertEqual(len(brent_rows), 1)
        self.assertAlmostEqual(brent_rows[0]["uncertainty"]["base"], 175.0)

    def test_unsupported_gap_stays_qualitative_without_fallback_call(self):
        evidence = [record for record in _evidence(with_jet=True) if record["evidence_id"] != "DISCLOSED_EV"]
        client = _StubAI(estimation_payload=_jet_qualitative_payload())
        result = _run(client=client, evidence=evidence, sensitivities=[], market=JET_MARKET)
        self.assertEqual(len(client.estimation_calls()), 1)  # no paid method-E fallback call
        attempt = result["assumption_fallback_attempt"]
        self.assertTrue(attempt["skipped"])
        self.assertEqual(attempt["reason"], "quantitative_range_not_supported_by_new_evidence")
        self.assertFalse(result["coverage"]["assumption_fallback_used"])
        jet_rows = [row for row in result["dependencies"] if row["cause_id"] == _factor_id("jet_fuel_crack_spread")]
        self.assertEqual(len(jet_rows), 1)
        self.assertFalse(jet_rows[0]["quantified"])

    def test_no_material_hints_is_not_proof_of_completeness(self):
        # Disclosed Brent proposal exists, but market/evidence yields no material candidate hints:
        # absence of hints must not skip AI estimation.
        evidence = [record for record in _evidence(with_jet=False) if record["evidence_id"] == "DISCLOSED_EV" or record["kind"] == "sec_company_fact"]
        evidence.append({"evidence_id": "EV_GENERIC", "company_id": "testco", "kind": "filing_excerpt", "text": "The group reported results for the period."})
        generic_market = {"industry": "Holding company", "sector": "Financials", "description": "Diversified holding group", "country": "US"}
        client = _StubAI(estimation_payload={"dependencies": [], "refusals": [], "additional_research_needed": []})
        result = _run(client=client, evidence=evidence, sensitivities=[_parsed_sensitivity()], market=generic_market)
        self.assertEqual(len(client.estimation_calls()), 1)  # AI still consulted
        self.assertFalse(result["disclosed_proposal_diagnostics"]["deterministic_only"])
        self.assertEqual(result["disclosed_proposal_diagnostics"]["material_candidate_factor_ids"], [])
        brent_rows = [row for row in result["dependencies"] if row["cause_id"] == _factor_id("brent_crude")]
        self.assertEqual(len(brent_rows), 1)  # validated disclosed edge still quantified via merge
        self.assertAlmostEqual(brent_rows[0]["uncertainty"]["base"], 175.0)

    def test_unvalidated_disclosed_proposal_does_not_exclude_factor(self):
        # Sensitivity row says $700m but the cited evidence text no longer contains that figure:
        # the estimator probe rejects the disclosed edge, so Brent stays unresolved for AI.
        evidence = _evidence(with_jet=False)
        for record in evidence:
            if record["evidence_id"] == "DISCLOSED_EV":
                record["text"] = "Sensitivities are discussed in the notes without quantified amounts."
        client = _StubAI(estimation_payload={"dependencies": [], "refusals": [], "additional_research_needed": []})
        result = _run(client=client, evidence=evidence, sensitivities=[_parsed_sensitivity()], market=BRENT_MARKET)
        self.assertEqual(len(client.estimation_calls()), 1)
        self.assertIn("DISCLOSED_EV", client.estimation_calls()[0]["user"])  # evidence not filtered out
        diagnostics = result["disclosed_proposal_diagnostics"]
        self.assertEqual(diagnostics["covered_factor_ids"], [])
        self.assertEqual(diagnostics["validated_disclosed_proposal_count"], 0)
        self.assertEqual(len(diagnostics["estimator_rejected_disclosed_proposal_ids"]), 1)
        self.assertFalse(diagnostics["deterministic_only"])

    def test_unvalidated_disclosed_does_not_shadow_valid_same_route_ai_estimate(self):
        # Reproducer: disclosed Brent proposal is unvalidated (cited text lacks the $700m figure).
        # A valid same-route AI estimate must survive; the disclosed proposal stays auditable.
        evidence = _evidence(with_jet=False)
        for record in evidence:
            if record["evidence_id"] == "DISCLOSED_EV":
                record["text"] = "Sensitivities are discussed in the notes without quantified amounts."
        evidence.append(
            {
                "evidence_id": "EV_BRENT_NUM",
                "company_id": "testco",
                "kind": "filing_excerpt",
                "text": "A $1 per barrel Brent price change would affect annual earnings by approximately $800 million.",
            }
        )
        ai_payload = {
            "dependencies": [
                {
                    "dependency_id": "ai_brent_valid",
                    "existing_factor_id": _factor_id("brent_crude"),
                    "effect_node": "testco.net_income",
                    "effect_unit": "USD_m",
                    "financial_line": "upstream_earnings_after_tax",
                    "mechanism": "Brent price change affects upstream after-tax earnings.",
                    "direction": "positive",
                    "estimation_method": "A_direct_disclosed_sensitivity",
                    "formula": "disclosed_annual_sensitivity_m / quarters_per_year",
                    "inputs": [
                        {
                            "name": "disclosed_annual_sensitivity_m",
                            "low": 800,
                            "base": 800,
                            "high": 800,
                            "unit": "USD_m",
                            "evidence_ids": ["EV_BRENT_NUM"],
                            "assumption": False,
                        }
                    ],
                    "evidence_ids": ["EV_BRENT_NUM"],
                }
            ],
            "refusals": [],
            "additional_research_needed": [],
        }
        client = _StubAI(estimation_payload=ai_payload)
        result = _run(client=client, evidence=evidence, sensitivities=[_parsed_sensitivity()], market=BRENT_MARKET)
        self.assertEqual(len(client.estimation_calls()), 1)
        payload_deps = result["research"]["payload"]["dependencies"]
        payload_ids = [dep.get("dependency_id") for dep in payload_deps]
        self.assertIn("ai_brent_valid", payload_ids)
        disclosed_deps = [dep for dep in payload_deps if dep.get("existing_factor_id") == _factor_id("brent_crude") and dep.get("dependency_id") != "ai_brent_valid"]
        self.assertEqual(len(disclosed_deps), 1)  # unvalidated disclosed remains auditable in payload
        self.assertEqual(payload_ids.count(disclosed_deps[0]["dependency_id"]), 1)
        brent_rows = [row for row in result["dependencies"] if row["cause_id"] == _factor_id("brent_crude") and row["quantified"]]
        self.assertEqual(len(brent_rows), 1)
        self.assertAlmostEqual(brent_rows[0]["uncertainty"]["base"], 200.0)  # AI 800/4, not shadowed by invalid disclosed
        rejected = result["coverage"]["estimator_rejected"]
        self.assertIn(disclosed_deps[0]["dependency_id"], str(rejected))

    def test_successful_fallback_merges_and_preserves_prior_outputs(self):
        # Reproducer: prior pass finds a qualitative jet-F exposure (+ refusal provenance);
        # follow-up adds material jet evidence; fallback quantifies Brent only. Prior F/refusal
        # must survive the successful fallback instead of being overwritten.
        evidence = [record for record in _evidence(with_jet=True) if record["evidence_id"] != "DISCLOSED_EV"]
        executor = _StubExecutor([{"evidence_id": "EV_NEW_JET", "company_id": "testco", "kind": "filing_excerpt", "text": "Jet fuel crack spread widened during the quarter."}])
        refusal = {"dependency_id": "jet_refusal", "existing_factor_id": _factor_id("jet_fuel_crack_spread"), "estimation_method": "F_qualitative_only", "reason": "unsupported coefficient"}
        first = _jet_qualitative_payload(additional=["quantified jet fuel sensitivity"])
        first["refusals"] = [dict(refusal)]
        rerun = _jet_qualitative_payload()
        rerun["refusals"] = [dict(refusal)]
        brent_e = {
            "dependencies": [
                {
                    "dependency_id": "brent_e",
                    "existing_factor_id": _factor_id("brent_crude"),
                    "effect_node": "testco.net_income",
                    "effect_unit": "USD_m",
                    "financial_line": "upstream_earnings_after_tax",
                    "mechanism": "Brent price affects upstream earnings.",
                    "direction": "positive",
                    "estimation_method": "E_explicit_assumption_range",
                    "formula": "assumption_sensitivity_m",
                    "inputs": [
                        {
                            "name": "assumption_sensitivity_m",
                            "low": 90,
                            "base": 100,
                            "high": 110,
                            "unit": "USD_m",
                            "assumption": True,
                            "evidence_ids": ["EV_BRENT"],
                            "reason": "wide assumption anchored to Brent exposure evidence",
                        }
                    ],
                    "evidence_ids": ["EV_BRENT"],
                }
            ],
            "refusals": [],
            "additional_research_needed": [],
        }
        client = _StubAI(estimation_payload=[first, rerun, brent_e], followup_planner_payload=JET_FOLLOWUP_PLAN)
        result = _run(client=client, evidence=evidence, sensitivities=[], market=JET_MARKET, executor=executor)
        self.assertEqual(len(client.estimation_calls()), 3)
        self.assertTrue(result["coverage"]["assumption_fallback_used"])
        payload_deps = result["research"]["payload"]["dependencies"]
        payload_ids = [dep.get("dependency_id") for dep in payload_deps]
        self.assertIn("brent_e", payload_ids)
        self.assertIn("jet_qual", payload_ids)  # prior method-F preserved through successful fallback
        self.assertIn("jet_qual", result["assumption_fallback_attempt"].get("preserved_prior_dependency_ids", []))
        self.assertIn(refusal, result["research"]["payload"]["refusals"])  # refusal provenance kept
        jet_rows = [row for row in result["dependencies"] if row["cause_id"] == _factor_id("jet_fuel_crack_spread")]
        self.assertEqual(len(jet_rows), 1)
        self.assertFalse(jet_rows[0]["quantified"])
        brent_rows = [row for row in result["dependencies"] if row["cause_id"] == _factor_id("brent_crude")]
        self.assertEqual(len(brent_rows), 1)
        self.assertTrue(brent_rows[0]["quantified"])
        self.assertAlmostEqual(brent_rows[0]["uncertainty"]["base"], 100.0)

    def test_rerun_preserves_prior_qualitative_findings_when_rerun_returns_none(self):
        client = _StubAI(
            estimation_payload=[
                _jet_qualitative_payload(additional=["quantified jet fuel sensitivity"]),
                {"dependencies": [], "refusals": [], "additional_research_needed": []},
            ]
        )
        result = _run(client=client, evidence=_evidence(with_jet=True), sensitivities=[_parsed_sensitivity()], market=BRENT_MARKET)
        self.assertEqual(len(client.estimation_calls()), 2)
        jet_rows = [row for row in result["dependencies"] if row["cause_id"] == _factor_id("jet_fuel_crack_spread")]
        self.assertEqual(len(jet_rows), 1)  # prior qualitative finding preserved across the rerun
        self.assertFalse(jet_rows[0]["quantified"])

    def test_nonmaterial_followup_evidence_does_not_unlock_fallback(self):
        evidence = [record for record in _evidence(with_jet=True) if record["evidence_id"] != "DISCLOSED_EV"]
        executor = _StubExecutor([{"evidence_id": "EV_NEW_UNRELATED", "company_id": "testco", "kind": "filing_excerpt", "text": "The company appointed a new chief financial officer."}])
        client = _StubAI(
            estimation_payload=[_jet_qualitative_payload(additional=["quantified jet fuel sensitivity"]), _jet_qualitative_payload()],
            followup_planner_payload=JET_FOLLOWUP_PLAN,
        )
        result = _run(client=client, evidence=evidence, sensitivities=[], market=JET_MARKET, executor=executor)
        self.assertEqual(executor.calls, 1)
        self.assertEqual(len(client.estimation_calls()), 2)  # first + rerun, no fallback call
        attempt = result["assumption_fallback_attempt"]
        self.assertTrue(attempt["skipped"])
        self.assertEqual(attempt["new_evidence_ids"], ["EV_NEW_UNRELATED"])
        self.assertEqual(attempt["material_new_evidence_ids"], [])
        jet_rows = [row for row in result["dependencies"] if row["cause_id"] == _factor_id("jet_fuel_crack_spread")]
        self.assertEqual(len(jet_rows), 1)
        self.assertFalse(jet_rows[0]["quantified"])

    def test_material_followup_evidence_preserves_fallback(self):
        evidence = [record for record in _evidence(with_jet=True) if record["evidence_id"] != "DISCLOSED_EV"]
        executor = _StubExecutor([{"evidence_id": "EV_NEW_JET", "company_id": "testco", "kind": "filing_excerpt", "text": "Jet fuel crack spread widened during the quarter."}])
        client = _StubAI(
            estimation_payload=[
                _jet_qualitative_payload(additional=["quantified jet fuel sensitivity"]),
                _jet_qualitative_payload(),
                _jet_qualitative_payload(),
            ],
            followup_planner_payload=JET_FOLLOWUP_PLAN,
        )
        result = _run(client=client, evidence=evidence, sensitivities=[], market=JET_MARKET, executor=executor)
        self.assertEqual(executor.calls, 1)
        self.assertEqual(len(client.estimation_calls()), 3)  # first + rerun + preserved fallback pass
        self.assertTrue(result["coverage"]["assumption_fallback_used"])
        jet_rows = [row for row in result["dependencies"] if row["cause_id"] == _factor_id("jet_fuel_crack_spread")]
        # The fallback stub again returns only qualitative F; the preserved deterministic
        # method-E construction adds the quantified edge alongside the qualitative finding.
        self.assertEqual(sum(1 for row in jet_rows if row["quantified"]), 1)
        self.assertTrue(any(row["estimation_method"] == "E_explicit_assumption_range" for row in jet_rows))


def diagnostics_covered(result: dict) -> list[str]:
    return result["disclosed_proposal_diagnostics"]["covered_factor_ids"]


class MergeAndFallbackGateTests(unittest.TestCase):
    def test_merge_dedupes_by_id_and_route_keeping_deterministic_first(self):
        disclosed = [{"dependency_id": "d1", "existing_factor_id": "f1", "effect_node": "c.rev", "financial_line": "revenue", "inputs": [{"base": 700}]}]
        ai_deps = [
            {"dependency_id": "d1", "existing_factor_id": "other", "effect_node": "c.rev", "financial_line": "revenue"},
            {"dependency_id": "ai_dup", "existing_factor_id": "f1", "effect_node": "c.rev", "financial_line": "revenue", "inputs": [{"base": 9999}]},
            {"dependency_id": "ai_other_route", "existing_factor_id": "f1", "effect_node": "c.profit", "financial_line": "operating_profit"},
        ]
        merged = _merge_disclosed_proposals(disclosed, ai_deps)
        self.assertEqual([dep["dependency_id"] for dep in merged], ["d1", "ai_other_route"])
        self.assertEqual(merged[0]["inputs"][0]["base"], 700)

    def test_merge_disclosed_for_estimation_validated_only_displaces(self):
        validated = [{"dependency_id": "v1", "existing_factor_id": "f1", "effect_node": "c.rev", "financial_line": "revenue", "inputs": [{"base": 700}]}]
        unvalidated = [{"dependency_id": "u1", "existing_factor_id": "f2", "effect_node": "c.rev", "financial_line": "revenue", "inputs": [{"base": 999}]}]
        ai_deps = [
            {"dependency_id": "ai_same_as_validated", "existing_factor_id": "f1", "effect_node": "c.rev", "financial_line": "revenue"},
            {"dependency_id": "ai_same_as_unvalidated", "existing_factor_id": "f2", "effect_node": "c.rev", "financial_line": "revenue"},
            {"dependency_id": "u1", "existing_factor_id": "other", "effect_node": "c.other", "financial_line": "other"},
        ]
        merged = _merge_disclosed_for_estimation(validated, unvalidated, ai_deps)
        ids = [dep["dependency_id"] for dep in merged]
        self.assertNotIn("ai_same_as_validated", ids)  # validated disclosed displaces same-route AI
        self.assertIn("ai_same_as_unvalidated", ids)  # unvalidated disclosed does NOT shadow valid AI
        self.assertEqual(ids.count("u1"), 1)  # unvalidated remains once (auditable tail, id-deduped)
        self.assertEqual(ids[0], "v1")

    def test_fallback_gate_requires_new_evidence_and_support(self):
        nodes = [
            {"node_id": "test.operating_expense", "unit": "USD_m", "financial_line": "operating_expense", "baseline_value": 1000.0},
            {"node_id": "test.operating_profit", "unit": "USD_m", "financial_line": "operating_profit", "baseline_value": 200.0},
        ]
        payload = {
            "dependencies": [
                {
                    "dependency_id": "fuel",
                    "estimation_method": "F_qualitative_only",
                    "effect_node": "test.operating_expense",
                    "existing_factor_id": "jet_fuel_crack_spread",
                    "cause_factor_key": {"subject": "jet fuel", "metric": "price"},
                    "factor_name": "jet fuel",
                    "direction": "positive",
                    "mechanism": "Higher jet fuel prices increase fuel expense.",
                    "evidence_ids": ["E1"],
                }
            ]
        }
        evidence = {"E1": {"text": "Fuel prices affect operating expenses."}}
        self.assertFalse(_method_e_fallback_supported(payload, nodes, evidence, "test", material_new_evidence=False))
        self.assertTrue(_method_e_fallback_supported(payload, nodes, evidence, "test", material_new_evidence=True))
        self.assertFalse(_method_e_fallback_supported(payload, nodes, {}, "test", material_new_evidence=True))

    def test_material_new_evidence_ids_by_term_citation_and_coverage(self):
        hints = [{"factor_id": "jet", "name": "jet fuel crack spread", "matched_terms": ["fuel", "crack", "spread"], "score": 3}]
        records = [
            {"evidence_id": "BY_TERM", "text": "The jet fuel crack spread widened."},
            {"evidence_id": "BY_CITATION", "text": "An unrelated sentence about governance."},
            {"evidence_id": "BY_COVERAGE", "text": "Another unrelated sentence about logistics."},
            {"evidence_id": "UNRELATED", "text": "The company appointed a new chief financial officer."},
        ]
        material = _material_new_evidence_ids(
            records,
            unresolved_material_candidates=hints,
            raw_dependencies=[{"dependency_id": "q", "evidence_ids": ["BY_CITATION"]}],
            covered_evidence_ids={"BY_COVERAGE"},
        )
        self.assertEqual(material, ["BY_TERM", "BY_CITATION", "BY_COVERAGE"])
        self.assertEqual(
            _material_new_evidence_ids([], unresolved_material_candidates=hints, raw_dependencies=[], covered_evidence_ids=set()),
            [],
        )


if __name__ == "__main__":
    unittest.main()
