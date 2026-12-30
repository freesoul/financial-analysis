# pylint: disable=line-too-long,missing-function-docstring,protected-access
"""Section 2 validated result-cache reuse for repeat-heavy AI stages (offline).

Covers research_planner, estimation_planner, forecast_planner and
classification_analyst with a real OpenAIClient over a stub transport:
identical second run makes no new provider call; changed evidence/as_of/
prompt-version misses; an invalid cached payload is rejected and re-requested;
offline runs never read or write the persistent result cache; and budget /
usage accounting stays correct (cache hits are free and consume no call cap).
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from invest.company.ai import OpenAIClient
from invest.data.http import CachedHttpClient, OfflineViolation
from invest.data.policies import ProviderPolicy

TERRA = "gpt-6.1-terra"
AS_OF_A = "2026-12-01T00:00:00Z"
AS_OF_B = "2026-12-20T00:00:00Z"

PLANNER_PAYLOAD = {
    "assessment": {"initial_evidence_sufficient": False, "missing_information": ["fuel sensitivity"], "economic_justification": "material fuel exposure"},
    "research_requests": [],
    "stop_conditions": [],
}
ESTIMATION_PAYLOAD = {
    "dependencies": [
        {
            "dependency_id": "d1",
            "existing_factor_id": "f1",
            "estimation_method": "F_qualitative_only",
            "mechanism": "Qualitative exposure.",
            "evidence_ids": ["EV1"],
        }
    ],
    "refusals": [],
    "additional_research_needed": [],
}
FORECAST_PAYLOAD = {
    "assumptions": [
        {
            "assumption_id": "rev_growth",
            "metric": "revenue_growth",
            "values": [0.10, 0.10, 0.10, 0.10, 0.10],
            "provenance": "independent_forecast",
            "evidence_ids": ["EV1"],
            "rationale": "Subscription revenue momentum.",
            "economic_mechanism": "Recurring revenue grows with subscribers.",
            "confidence": "medium",
            "uncertainty": {"low": 0.05, "high": 0.15, "basis": "historical growth range"},
        }
    ],
    "forecasting_requirements": [],
    "missing_information": [],
}
CLASSIFICATION_PAYLOAD = {
    "archetype": "subscription software company",
    "sector": "Technology",
    "industry": "Software",
    "descriptive": {"business_model": "subscription software", "revenue_mechanism": "recurring subscriptions"},
    "claims": [{"statement": "The company sells subscription software.", "evidence_ids": ["EV1"], "category": "fact"}],
    "template_candidates": [],
    "segments": [],
    "canonical_concepts": [],
}


class _PayloadTransport:
    """Stub transport returning one fixed JSON payload; counts calls and records bodies."""

    def __init__(self, payload: dict):
        self.payload = payload
        self.calls = 0
        self.bodies: list[dict] = []

    def request(self, method, url, headers, body, timeout):
        self.calls += 1
        self.bodies.append(json.loads(body))
        envelope = {"choices": [{"message": {"content": json.dumps(self.payload)}}], "usage": {"prompt_tokens": 1000, "completion_tokens": 200, "total_tokens": 1200}}
        return 200, "application/json", json.dumps(envelope).encode(), {}


def _client(transport, root: Path, **kwargs) -> OpenAIClient:
    kwargs.setdefault("provider", "openai")
    kwargs.setdefault("model", TERRA)
    kwargs.setdefault("budget_eur", 5.0)
    http = CachedHttpClient(
        transport=transport,
        policies={"openai": ProviderPolicy(provider="openai", display_name="OpenAI")},
        min_interval_seconds=0,
    )
    client = OpenAIClient(api_key="test-key", http=http, usage_root=root, **kwargs)
    client.as_of_cutoff = AS_OF_A
    return client


def _tamper_cached_payload(root: Path, payload: dict) -> int:
    """Rewrite every stored result-cache payload under root; returns entry count tampered."""
    count = 0
    for path in sorted(root.rglob("*.json")):
        try:
            record = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(record, dict) and "cache_format_version" in record:
            record["payload"] = payload
            path.write_text(json.dumps(record))
            count += 1
    return count


def _cache_root(tmp: str) -> Path:
    return Path(tmp) / "ai_cache"


def _offline_client(tmp: str) -> OpenAIClient:
    from invest.dev.offline import offline_ai_client

    with mock.patch.dict(os.environ, {"INVEST_OFFLINE": "1"}):
        return offline_ai_client(_cache_root(tmp), provider="openai", model=TERRA, budget_eur=5.0)


EVIDENCE = [{"evidence_id": "EV1", "company_id": "acme", "kind": "filing_excerpt", "text": "The company sells subscription software to enterprise customers."}]
MARKET = {"name": "Acme", "sector": "Technology", "industry": "Software", "country": "United States"}
CATALOG = {"companies": {"acme": {"name": "Acme"}}, "routes": {}, "fred_series_allowed": {}}


def _plan(client: OpenAIClient, *, evidence: list[dict] | None = None) -> dict:
    from invest.dependencies.agent import plan_research
    from invest.dependencies.research import ResearchConfig

    return plan_research(client, company={"name": "Acme"}, company_id="acme", catalog=CATALOG, initial_evidence=evidence or EVIDENCE, config=ResearchConfig())


def _estimate(client: OpenAIClient, *, evidence: list[dict] | None = None) -> dict:
    from invest.dependencies.agent import propose_estimates

    return propose_estimates(
        client,
        company={"company_id": "acme", "name": "Acme"},
        company_id="acme",
        catalog=CATALOG,
        evidence=evidence or EVIDENCE,
        series={},
        research_plan={},
    )


def _forecast(client: OpenAIClient, *, evidence: list[dict] | None = None) -> dict:
    from invest.valuation.forecast_ai import propose_forecast_assumptions

    return propose_forecast_assumptions(
        client,
        company_id="acme",
        profile={"name": "Acme", "ticker": "ACM", "actuals": {}},
        evidence=evidence or EVIDENCE,
        horizon=5,
    )


def _classify(client: OpenAIClient, *, evidence: list[dict] | None = None):
    from invest.analysis.classification import classify_company

    return classify_company(client, evidence or EVIDENCE, MARKET)


class ResearchPlannerCacheTests(unittest.TestCase):
    def test_identical_second_run_no_new_call_and_misses_on_change(self):
        from invest.dependencies import agent as agent_module

        with tempfile.TemporaryDirectory() as tmp:
            transport = _PayloadTransport(PLANNER_PAYLOAD)
            client = _client(transport, _cache_root(tmp))
            first = _plan(client)
            self.assertTrue(first["call"]["ok"])
            _plan(client)
            self.assertEqual(transport.calls, 1)
            self.assertEqual(client.calls[-1].cache_source, "ai_result_cache")
            self.assertEqual(client.usage_summary()["local_cache_calls"], 1)
            # Changed evidence misses.
            changed = [dict(EVIDENCE[0], text="A completely different subscription software text about churn and pricing.")]
            _plan(client, evidence=changed)
            self.assertEqual(transport.calls, 2)
            # Changed as_of cutoff misses the result cache (HTTP cache may still serve the prompt).
            client.as_of_cutoff = AS_OF_B
            _plan(client)
            self.assertNotEqual(client.calls[-1].cache_source, "ai_result_cache")
            self.assertEqual(client.usage_summary()["local_cache_calls"], 1)
            # Changed prompt/schema version misses the result cache.
            client.as_of_cutoff = AS_OF_A
            with mock.patch.object(agent_module, "RESEARCH_PLANNER_PROMPT_VERSION", "research_planner_v99"):
                _plan(client)
            self.assertNotEqual(client.calls[-1].cache_source, "ai_result_cache")

    def test_invalid_cached_payload_rejected_and_re_requested(self):
        with tempfile.TemporaryDirectory() as tmp:
            transport = _PayloadTransport(PLANNER_PAYLOAD)
            client = _client(transport, _cache_root(tmp))
            _plan(client)
            self.assertEqual(_tamper_cached_payload(_cache_root(tmp), {"research_requests": "not-a-list"}), 1)
            again = _plan(client)
            self.assertEqual(transport.calls, 2)  # re-requested, invalid entry not returned
            self.assertTrue(again["call"]["ok"])
            self.assertEqual(again["plan"]["research_requests"], [])

    def test_offline_never_reads_or_writes_result_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            transport = _PayloadTransport(PLANNER_PAYLOAD)
            online = _client(transport, _cache_root(tmp))
            _plan(online)  # populates the persistent result cache
            before = online.result_cache.stats()["entries"]
            offline_client = _offline_client(tmp)
            offline_client.as_of_cutoff = AS_OF_A
            with self.assertRaises(OfflineViolation):
                _plan(offline_client)  # no cache read -> live attempt -> offline violation
            self.assertEqual(offline_client.result_cache.stats()["entries"], before)  # no write either


class EstimationPlannerCacheTests(unittest.TestCase):
    def test_identical_second_run_no_new_call_and_filters_resolved_excerpts(self):
        evidence = [
            {"evidence_id": "EV_RESOLVED", "company_id": "acme", "kind": "disclosed_sensitivity_excerpt", "text": "A $1 Brent change would add $700 million."},
            dict(EVIDENCE[0]),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            transport = _PayloadTransport(ESTIMATION_PAYLOAD)
            client = _client(transport, _cache_root(tmp))
            from invest.dependencies.agent import propose_estimates

            kwargs = dict(
                company={"company_id": "acme", "name": "Acme"},
                company_id="acme",
                catalog=CATALOG,
                evidence=evidence,
                series={},
                research_plan={},
                resolved_factors=[{"factor_id": "brent_factor", "evidence_ids": ["EV_RESOLVED"]}],
                unresolved_material_candidates=[{"factor_id": "jet_factor", "name": "jet fuel"}],
            )
            propose_estimates(client, **kwargs)
            user = transport.bodies[0]["messages"][1]["content"]
            self.assertNotIn("EV_RESOLVED", user)
            self.assertNotIn("$700 million", user)
            self.assertIn("EV1", user)
            self.assertIn("already resolved quantitatively", user)
            self.assertIn("jet_factor", user)
            propose_estimates(client, **kwargs)
            self.assertEqual(transport.calls, 1)

    def test_invalid_cached_payload_rejected_and_re_requested(self):
        with tempfile.TemporaryDirectory() as tmp:
            transport = _PayloadTransport(ESTIMATION_PAYLOAD)
            client = _client(transport, _cache_root(tmp))
            _estimate(client)
            self.assertEqual(_tamper_cached_payload(_cache_root(tmp), {"dependencies": "bad"}), 1)
            again = _estimate(client)
            self.assertEqual(transport.calls, 2)
            self.assertEqual([dep.get("dependency_id") for dep in again["payload"]["dependencies"]], ["d1"])


class ForecastPlannerCacheTests(unittest.TestCase):
    def test_identical_second_run_no_new_call_budget_and_misses(self):
        with tempfile.TemporaryDirectory() as tmp:
            transport = _PayloadTransport(FORECAST_PAYLOAD)
            client = _client(transport, _cache_root(tmp), max_calls=2)
            first = _forecast(client)
            self.assertEqual(first["validation"]["accepted"][0]["metric"], "revenue_growth")
            spent_after_first = client.spent_eur
            second = _forecast(client)
            self.assertEqual(transport.calls, 1)  # served from result cache
            self.assertEqual(second["validation"]["accepted"][0]["metric"], "revenue_growth")
            self.assertAlmostEqual(client.spent_eur, spent_after_first)  # cache hit is free
            summary = client.usage_summary()
            self.assertEqual(summary["calls"], 2)
            self.assertEqual(summary["local_cache_calls"], 1)
            # Changed evidence misses; changed as_of misses the result cache.
            _forecast(client, evidence=[dict(EVIDENCE[0], text="Updated filing text about subscription growth and churn.")])
            self.assertEqual(transport.calls, 2)
            client.as_of_cutoff = AS_OF_B
            _forecast(client)
            self.assertNotEqual(client.calls[-1].cache_source, "ai_result_cache")
            self.assertEqual(client.usage_summary()["local_cache_calls"], 1)

    def test_invalid_cached_payload_rejected_and_re_requested(self):
        with tempfile.TemporaryDirectory() as tmp:
            transport = _PayloadTransport(FORECAST_PAYLOAD)
            client = _client(transport, _cache_root(tmp))
            _forecast(client)
            self.assertEqual(_tamper_cached_payload(_cache_root(tmp), {"assumptions": "bad"}), 1)
            again = _forecast(client)
            self.assertEqual(transport.calls, 2)
            self.assertEqual(again["validation"]["accepted"][0]["metric"], "revenue_growth")

    def test_offline_never_reads_or_writes_result_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            transport = _PayloadTransport(FORECAST_PAYLOAD)
            online = _client(transport, _cache_root(tmp))
            _forecast(online)
            before = online.result_cache.stats()["entries"]
            offline_client = _offline_client(tmp)
            offline_client.as_of_cutoff = AS_OF_A
            with self.assertRaises(OfflineViolation):
                _forecast(offline_client)
            self.assertEqual(offline_client.result_cache.stats()["entries"], before)


class ClassificationCacheTests(unittest.TestCase):
    def test_identical_second_run_no_new_call_and_misses(self):
        from invest.analysis import classification as classification_module

        with tempfile.TemporaryDirectory() as tmp:
            transport = _PayloadTransport(CLASSIFICATION_PAYLOAD)
            client = _client(transport, _cache_root(tmp))
            first = _classify(client)
            self.assertEqual(first.source, "ai")
            second = _classify(client)
            self.assertEqual(transport.calls, 1)
            self.assertEqual(second.source, "ai")
            changed = [dict(EVIDENCE[0], text="The company manufactures industrial turbines for power generation.")]
            _classify(client, evidence=changed)
            self.assertEqual(transport.calls, 2)
            with mock.patch.object(classification_module, "CLASSIFICATION_PROMPT_VERSION", "classification_analyst_v99"):
                _classify(client)
            self.assertEqual(transport.calls, 3)

    def test_invalid_cached_payload_rejected_and_re_requested(self):
        with tempfile.TemporaryDirectory() as tmp:
            transport = _PayloadTransport(CLASSIFICATION_PAYLOAD)
            client = _client(transport, _cache_root(tmp))
            _classify(client)
            self.assertEqual(_tamper_cached_payload(_cache_root(tmp), {"claims": "bad"}), 1)
            again = _classify(client)
            self.assertEqual(transport.calls, 2)
            self.assertEqual(again.source, "ai")

    def test_offline_never_reads_or_writes_result_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            transport = _PayloadTransport(CLASSIFICATION_PAYLOAD)
            online = _client(transport, _cache_root(tmp))
            _classify(online)
            before = online.result_cache.stats()["entries"]
            offline_client = _offline_client(tmp)
            offline_client.as_of_cutoff = AS_OF_A
            with self.assertRaises(OfflineViolation):
                _classify(offline_client)
            self.assertEqual(offline_client.result_cache.stats()["entries"], before)


class ResultCacheKeyTests(unittest.TestCase):
    def test_point_in_time_key_includes_provider_model_and_as_of(self):
        from invest.ai.result_cache import AIConclusionCache

        with tempfile.TemporaryDirectory() as tmp:
            cache = AIConclusionCache(tmp)
            base = dict(model=TERRA, role="forecast_planner:acme", prompt_version="v1", system="s", user="u", as_of_cutoff=AS_OF_A, point_in_time=True)
            self.assertNotEqual(cache.key(provider="openai", **base), cache.key(provider="openrouter", **base))
            self.assertNotEqual(
                cache.key(provider="openai", **base),
                cache.key(provider="openai", **{**base, "as_of_cutoff": AS_OF_B}),
            )
            self.assertNotEqual(cache.key(provider="openai", **base), cache.key(provider="openai", **{**base, "model": "gpt-other"}))
            self.assertNotEqual(cache.key(provider="openai", **base), cache.key(provider="openai", **{**base, "point_in_time": False}))

    def test_legacy_key_is_byte_identical_to_historical_v1(self):
        from invest.ai.result_cache import AIConclusionCache
        from invest.artifacts import sha256_text

        with tempfile.TemporaryDirectory() as tmp:
            cache = AIConclusionCache(tmp)
            legacy_material = json.dumps([1, TERRA, "forecast_planner:acme", "v1", "s", "u", 700, None, None, AS_OF_A])
            expected = sha256_text(legacy_material)
            self.assertEqual(
                cache.key(model=TERRA, role="forecast_planner:acme", prompt_version="v1", system="s", user="u", as_of_cutoff=AS_OF_A),
                expected,
            )
            # Legacy keys ignore provider (historical semantics preserved); PIT keys include it.
            self.assertEqual(
                cache.key(
                    provider="openrouter",
                    model=TERRA,
                    role="forecast_planner:acme",
                    prompt_version="v1",
                    system="s",
                    user="u",
                    as_of_cutoff=AS_OF_A,
                ),
                expected,
            )

    def test_per_call_use_result_cache_false_bypasses_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            transport = _PayloadTransport({"ok": True})
            client = _client(transport, _cache_root(tmp))
            client.chat_json("forecast_planner:acme", "s", "u", validate=lambda _p: None)
            client.chat_json("forecast_planner:acme", "s", "u", validate=lambda _p: None)
            self.assertEqual(transport.calls, 1)
            client.chat_json("forecast_planner:acme", "s", "u", validate=lambda _p: None, use_result_cache=False)
            self.assertEqual(transport.calls, 2)


class AnalysisCutoffScopeTests(unittest.TestCase):
    def test_stricter_bound_wins_and_nesting_restores(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = _client(_PayloadTransport({"ok": True}), _cache_root(tmp))
            self.assertEqual(client.effective_as_of_cutoff, AS_OF_A)  # explicit only
            with client.analysis_cutoff(AS_OF_B):  # later scope cannot widen earlier explicit bound
                self.assertEqual(client.effective_as_of_cutoff, AS_OF_A)
                with client.analysis_cutoff("2026-11-01T00:00:00Z"):  # earlier scope wins
                    self.assertEqual(client.effective_as_of_cutoff, "2026-11-01T00:00:00Z")
                self.assertEqual(client.effective_as_of_cutoff, AS_OF_A)
            self.assertEqual(client.effective_as_of_cutoff, AS_OF_A)
            self.assertEqual(client.as_of_cutoff, AS_OF_A)  # explicit attribute never mutated by scopes

    def test_scope_without_explicit_and_none_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = _client(_PayloadTransport({"ok": True}), _cache_root(tmp))
            client.as_of_cutoff = None
            self.assertIsNone(client.effective_as_of_cutoff)
            with client.analysis_cutoff(None):
                self.assertIsNone(client.effective_as_of_cutoff)
            with client.analysis_cutoff(AS_OF_B):
                self.assertEqual(client.effective_as_of_cutoff, AS_OF_B)
            self.assertIsNone(client.effective_as_of_cutoff)

    def test_thread_and_async_isolation(self):
        import asyncio
        import threading

        with tempfile.TemporaryDirectory() as tmp:
            client = _client(_PayloadTransport({"ok": True}), _cache_root(tmp))
            client.as_of_cutoff = None
            seen: dict[str, str | None] = {}

            def worker() -> None:
                with client.analysis_cutoff(AS_OF_B):
                    seen["thread"] = client.effective_as_of_cutoff

            thread = threading.Thread(target=worker)
            thread.start()
            thread.join()
            self.assertEqual(seen["thread"], AS_OF_B)
            self.assertIsNone(client.effective_as_of_cutoff)  # worker scope does not leak to main thread

            async def probe() -> str | None:
                with client.analysis_cutoff(AS_OF_A):
                    await asyncio.sleep(0)
                    return client.effective_as_of_cutoff

            self.assertEqual(asyncio.run(probe()), AS_OF_A)
            self.assertIsNone(client.effective_as_of_cutoff)

    def test_point_in_time_cache_uses_effective_cutoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            transport = _PayloadTransport(FORECAST_PAYLOAD)
            client = _client(transport, _cache_root(tmp))  # explicit AS_OF_A
            _forecast(client)
            self.assertEqual(transport.calls, 1)
            with client.analysis_cutoff(AS_OF_B):  # later scope: effective stays AS_OF_A -> hit
                _forecast(client)
                self.assertEqual(transport.calls, 1)
                self.assertEqual(client.calls[-1].cache_source, "ai_result_cache")
            with client.analysis_cutoff("2026-11-01T00:00:00Z"):  # earlier scope: miss
                _forecast(client)
                self.assertNotEqual(client.calls[-1].cache_source, "ai_result_cache")

    def test_dependency_entrypoint_scopes_without_mutating_client(self):
        # Standalone wiring: run_generic_dependency_research must not set client.as_of_cutoff.
        from tests.analysis.test_dependencies_deterministic_first import BRENT_MARKET, _evidence, _parsed_sensitivity, _run, _StubAI

        client = _StubAI()
        # _StubAI has no analysis_cutoff method: wrapper must fall back gracefully (nullcontext).
        result = _run(client=client, evidence=_evidence(with_jet=False), sensitivities=[_parsed_sensitivity()], market=BRENT_MARKET)
        self.assertIsNone(client.as_of_cutoff)
        self.assertEqual(result["research"]["mode"], "deterministic_only")


class RefusalNotCachedTests(unittest.TestCase):
    def test_estimation_refusal_only_payload_not_cached_but_returned(self):
        refusal_payload = {
            "dependencies": [],
            "refusals": [{"existing_factor_id": "f1", "estimation_method": "F_qualitative_only", "reason": "unsupported"}],
            "additional_research_needed": [],
        }
        with tempfile.TemporaryDirectory() as tmp:
            transport = _PayloadTransport(refusal_payload)
            client = _client(transport, _cache_root(tmp))
            first = _estimate(client)
            self.assertEqual(first["payload"]["refusals"], refusal_payload["refusals"])  # returned live
            self.assertEqual(client.result_cache.stats()["entries"], 0)  # never persisted
            _estimate(client)
            self.assertNotEqual(client.calls[-1].cache_source, "ai_result_cache")

    def test_forecast_empty_assumptions_not_cached(self):
        with tempfile.TemporaryDirectory() as tmp:
            transport = _PayloadTransport({"assumptions": [], "forecasting_requirements": [], "missing_information": []})
            client = _client(transport, _cache_root(tmp))
            _forecast(client)
            self.assertEqual(client.result_cache.stats()["entries"], 0)
            _forecast(client)
            self.assertNotEqual(client.calls[-1].cache_source, "ai_result_cache")

    def test_classification_placeholder_not_cached(self):
        placeholder = {"archetype": "unknown", "sector": "", "industry": "", "descriptive": {}, "claims": [], "template_candidates": [], "segments": [], "canonical_concepts": []}
        with tempfile.TemporaryDirectory() as tmp:
            transport = _PayloadTransport(placeholder)
            client = _client(transport, _cache_root(tmp))
            _classify(client)
            self.assertEqual(client.result_cache.stats()["entries"], 0)  # placeholder never persisted
            _classify(client)
            self.assertNotEqual(client.calls[-1].cache_source, "ai_result_cache")

    def test_planner_placeholder_not_cached(self):
        with tempfile.TemporaryDirectory() as tmp:
            transport = _PayloadTransport({"assessment": {}, "research_requests": [], "stop_conditions": []})
            client = _client(transport, _cache_root(tmp))
            _plan(client)
            self.assertEqual(client.result_cache.stats()["entries"], 0)
            _plan(client)
            self.assertNotEqual(client.calls[-1].cache_source, "ai_result_cache")


if __name__ == "__main__":
    unittest.main()
