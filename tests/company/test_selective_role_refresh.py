"""Company-role refresh decisions (docs/ai_optimization section 2, conservative final design).

Precise behaviour under test: every run (first routine, deep, default) sends the existing
full prompts for all seven roles. The only reuse is the existing validated result cache on an
exact prompt+route+as-of key inside ``OpenAIClient.chat_json``; ``--no-ai-cache``
is honoured and unresolved routine conclusions are not written to that cache.
There is no narrowed prompt and no caller-supplied prior-output path,
so an irrelevant evidence change re-evaluates all roles (omitted-evidence irrelevance cannot
be proved). Stub/transport counts measure cache behaviour only, not live AI quality.
"""

from __future__ import annotations

import copy
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from invest.company.analysis import AI_ROLES, _run_ai_roles
from invest.company.role_refresh import cache_reuse_allowed, is_routine_refresh, normalize_as_of, payload_unresolved

AS_OF = "2026-12-22T10:35:13+00:00"

BIZ_TEXT = "Revenue grew 12% to $5.0B. Subscription software demand remained strong across enterprise customers."
BIZ_TEXT_CHANGED = "Revenue grew 12% to $5.0B. Subscription software demand remained strong across global enterprise customers."
NEWS_TEXT = "Supplier disruption eased as backup manufacturing capacity came online in Asia."


def _evidence(biz_text=BIZ_TEXT, news_text=NEWS_TEXT):
    return [
        {
            "evidence_id": "EV_BIZ",
            "kind": "filing_excerpt",
            "text": biz_text,
            "locator": "10-K filed 2026-01-23 accession 0001 chars 100-900",
            "source_url": "https://example.test/filing",
        },
        {
            "evidence_id": "EV_NEWS",
            "kind": "news_headline",
            "text": news_text,
            "locator": "news wire 2026-12-01",
            "source_url": "https://example.test/news",
            "publisher": "Wire",
        },
    ]


def _company():
    return {
        "company_id": "tst",
        "name": "Testco",
        "region": "US",
        "sector_id": "Technology",
        "guidance": [],
        "segments": [],
        "_peer_candidate_context": [],
    }


def _conditions():
    return {"as_of": AS_OF, "risk_bands": {"recession_risk_6m": "moderate"}}


_ITEM_RE = re.compile(r'\{"ref":"(E\d+)"(?:(?!\{"ref":).)*?"text":"((?:[^"\\]|\\.)*)"\}', re.DOTALL)


def _payload_from_user(user: str, *, unresolved: bool = False) -> dict:
    if unresolved:
        return {
            "role": "x",
            "company_id": "tst",
            "claims": [{"statement": "Evidence is insufficient to conclude", "evidence_ids": [], "category": "unknown"}],
            "key_findings": [],
            "unknowns": ["insufficient evidence"],
            "driver_hypotheses": [],
        }
    ref = "EV_BIZ"
    for match in _ITEM_RE.finditer(user):
        if "Revenue" in match.group(2):
            ref = match.group(1)
            break
    statement = "Revenue grew to strong levels"
    return {
        "role": "x",
        "company_id": "tst",
        "claims": [{"statement": statement, "evidence_ids": [ref], "category": "fact"}],
        "key_findings": [statement],
        "unknowns": [],
        "driver_hypotheses": [],
    }


class StubClient:
    """Non-OpenAIClient stub: records calls, returns grounded payloads citing prompt refs."""

    def __init__(self, *, provider="stub-provider", model="stub-model", reasoning_effort="low", unresolved=False, use_result_cache=True):
        self.provider = provider
        self.model = model
        self.reasoning_effort = reasoning_effort
        self.unresolved = unresolved
        self.use_result_cache = use_result_cache
        self.calls: list[str] = []
        self.users: dict[str, list[str]] = {}
        self.prompt_cache_key = None
        self.stage = None
        self.ticker = None

    def chat_json(self, role, system, user, *, max_output_tokens=700, **kwargs):
        self.calls.append(role)
        self.users.setdefault(role, []).append(user)
        return _payload_from_user(user, unresolved=self.unresolved)


def _run(client, evidence=None, *, depth="standard", as_of=AS_OF, snapshot=None):
    return _run_ai_roles(
        client,
        _company(),
        evidence if evidence is not None else _evidence(),
        {"revenue": 5000.0},
        {"net_margin": 0.25},
        _conditions(),
        snapshot or {},
        research_depth=depth,
        as_of=as_of,
    )


class HelperTests(unittest.TestCase):
    def test_payload_unresolved_requires_material_cited_claim(self):
        self.assertTrue(payload_unresolved(None))
        self.assertTrue(payload_unresolved({"claims": []}))
        self.assertTrue(payload_unresolved({"claims": [{"statement": "x", "evidence_ids": [], "category": "unknown"}]}))
        self.assertTrue(payload_unresolved({"claims": [{"statement": "x", "evidence_ids": [], "category": "fact"}]}))
        self.assertFalse(payload_unresolved({"claims": [{"statement": "x", "evidence_ids": ["E1"], "category": "fact"}]}))

    def test_normalize_as_of_z_and_datetime_equivalent(self):
        from datetime import UTC, datetime

        self.assertEqual(normalize_as_of("2026-12-22T10:35:13Z"), normalize_as_of(datetime(2026, 12, 22, 10, 35, 13, tzinfo=UTC)))
        self.assertEqual(normalize_as_of(None), "")

    def test_routine_depths_and_cache_flag(self):
        self.assertTrue(is_routine_refresh("quick"))
        self.assertTrue(is_routine_refresh("Standard"))
        self.assertFalse(is_routine_refresh("deep"))
        self.assertFalse(is_routine_refresh(None))
        self.assertTrue(cache_reuse_allowed(StubClient()))
        self.assertFalse(cache_reuse_allowed(StubClient(use_result_cache=False)))
        self.assertTrue(cache_reuse_allowed(None))


class FullPromptPreservationTests(unittest.TestCase):
    def test_first_routine_run_preserves_full_prompt_coverage(self):
        client = StubClient()
        _outputs, status = _run(client)
        self.assertEqual(client.calls, AI_ROLES)
        self.assertEqual(status["errors"], [])
        # Identical shared prefix (full evidence/context) for every role, including synthesis/news.
        prefixes = {user.split("\n\nRole:")[0] for users in client.users.values() for user in users}
        self.assertEqual(len(prefixes), 1)
        for role in ("news_and_conditions", "synthesis"):
            user = client.users[role][0]
            self.assertIn("Revenue grew", user)
            self.assertIn("Subscription software", user)
            self.assertIn("Supplier disruption", user)
        selective = status["selective_refresh"]
        self.assertTrue(selective["enabled"])
        self.assertEqual(selective["research_depth"], "standard")
        self.assertEqual(selective["as_of"], AS_OF)
        self.assertEqual(selective["reused_roles"], [])
        self.assertEqual(selective["rerun_roles"], ["news_and_conditions", "synthesis"])
        self.assertEqual(selective["unresolved_roles"], [])
        for role in ("news_and_conditions", "synthesis"):
            info = selective["roles"][role]
            self.assertEqual(info["decision"], "fresh_full")
            self.assertEqual(info["reason"], "routine_full_cache_miss")
            self.assertIsNone(info["cache_source"])
            self.assertFalse(info["unresolved"])
            self.assertEqual(info["as_of"], AS_OF)
            self.assertEqual(info["effective_route"]["model"], "stub-model")

    def test_deep_and_default_record_full_reasons(self):
        for depth, reason in (("deep", "deep_full"), (None, "default_full")):
            with self.subTest(depth=depth):
                client = StubClient()
                _outputs, status = _run(client, depth=depth)
                self.assertEqual(client.calls, AI_ROLES)
                selective = status["selective_refresh"]
                self.assertFalse(selective["enabled"])
                for role in ("news_and_conditions", "synthesis"):
                    self.assertEqual(selective["roles"][role]["decision"], "fresh_full")
                    self.assertEqual(selective["roles"][role]["reason"], reason)
                    self.assertIn("Subscription software", client.users[role][0])

    def test_unresolved_fresh_payloads_marked(self):
        client = StubClient(unresolved=True)
        _outputs, status = _run(client)
        self.assertEqual(status["errors"], [])
        selective = status["selective_refresh"]
        self.assertEqual(sorted(selective["unresolved_roles"]), ["news_and_conditions", "synthesis"])
        for role in ("news_and_conditions", "synthesis"):
            self.assertEqual(selective["roles"][role]["decision"], "fresh_full")
            self.assertTrue(selective["roles"][role]["unresolved"])

    def test_snapshot_decision_recorded(self):
        client1 = StubClient()
        outputs1, _status1 = _run(client1, depth="deep")
        snapshot = {"news_and_conditions": copy.deepcopy(outputs1["news_and_conditions"])}
        client2 = StubClient()
        outputs2, status2 = _run(client2, depth="deep", snapshot=snapshot)
        self.assertNotIn("news_and_conditions", client2.calls)
        self.assertEqual(outputs2["news_and_conditions"], snapshot["news_and_conditions"])
        info = status2["selective_refresh"]["roles"]["news_and_conditions"]
        self.assertEqual(info["decision"], "snapshot")
        self.assertEqual(info["reason"], "recorded_snapshot")
        self.assertFalse(info["unresolved"])

    def test_no_ai_cache_reason_on_stub(self):
        client = StubClient(use_result_cache=False)
        _outputs, status = _run(client)
        for role in ("news_and_conditions", "synthesis"):
            self.assertEqual(status["selective_refresh"]["roles"][role]["reason"], "no_ai_cache")

    def test_offline_no_client_early_return(self):
        outputs, status = _run(None)
        self.assertEqual(outputs, {})
        self.assertEqual(status["status"], "not_requested")
        self.assertTrue(status["selective_refresh"]["enabled"])
        self.assertEqual(status["selective_refresh"]["roles"], {})


class ResearchIntegrationTests(unittest.TestCase):
    def _build(self, client, *, depth="standard"):
        from invest.analysis.research import build_company_research

        return build_company_research(
            profile={
                "company_id": "tst",
                "name": "Testco",
                "ticker": "TST",
                "actuals": {"revenue": 5000.0, "operating_income": 1000.0, "net_income": 500.0},
            },
            company_inputs={},
            history=[],
            evidence=_evidence(),
            conditions_report={
                "as_of": AS_OF,
                "regional_conditions": {},
                "sector_conditions": {},
                "event_duration": {},
                "structured_inputs": {},
            },
            market={"sector": "Technology", "country": "United States", "industry": "Software"},
            peers={},
            financial_data_quality={},
            ai_client=client,
            research_depth=depth,
            as_of=AS_OF,
        )

    def test_build_company_research_records_decisions(self):
        client1 = StubClient()
        research1 = self._build(client1)
        self.assertEqual(client1.calls, AI_ROLES)
        selective1 = research1["ai_roles"]["status"]["selective_refresh"]
        self.assertTrue(selective1["enabled"])
        self.assertEqual(selective1["roles"]["synthesis"]["decision"], "fresh_full")
        self.assertTrue(research1["business_model"]["claims"])

        client3 = StubClient()
        research3 = self._build(client3, depth="deep")
        self.assertEqual(client3.calls, AI_ROLES)
        selective3 = research3["ai_roles"]["status"]["selective_refresh"]
        self.assertFalse(selective3["enabled"])
        self.assertEqual(selective3["roles"]["news_and_conditions"]["reason"], "deep_full")


class _CountingTransport:
    def __init__(self, *, unresolved=False):
        self.count = 0
        self.unresolved = unresolved

    def request(self, method, url, headers, body, timeout):
        self.count += 1
        request = json.loads(body.decode("utf-8"))
        user = request["messages"][-1]["content"]
        payload = _payload_from_user(user, unresolved=self.unresolved)
        response = {"choices": [{"message": {"content": json.dumps(payload)}}], "usage": {"prompt_tokens": 100, "completion_tokens": 50}}
        return 200, "application/json", json.dumps(response).encode(), {}


def _make_client(transport, root, *, effort="low", use_result_cache=True, as_of_cutoff=AS_OF):
    from invest.company.ai import OpenAIClient
    from invest.data.http import CachedHttpClient
    from invest.data.policies import ProviderPolicy

    http = CachedHttpClient(
        transport=transport,
        policies={"openai": ProviderPolicy(provider="openai", display_name="OpenAI")},
        min_interval_seconds=0,
    )
    # The only transport here is the injected in-memory fake (or OfflineTransport).
    # Exercise writable result-cache behavior even under the suite's offline guard.
    with patch.dict(os.environ, {"INVEST_OFFLINE": "0"}):
        client = OpenAIClient(
            api_key="test",
            provider="openai",
            model="gpt-6.1-terra",
            http=http,
            budget_eur=5.0,
            result_cache_root=root,
            reasoning_effort=effort,
        )
    client.as_of_cutoff = as_of_cutoff
    client.use_result_cache = use_result_cache
    return client


class ResultCacheExactnessTests(unittest.TestCase):
    """Existing validated result cache alone: exact prompt+route+as_of hits, everything else fresh."""

    def test_exact_hit_and_route_asof_misses(self):
        transport = _CountingTransport()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _o1, status1 = _run(_make_client(transport, root))
            self.assertEqual(status1["errors"], [])
            self.assertEqual(transport.count, len(AI_ROLES))
            for role in ("news_and_conditions", "synthesis"):
                self.assertEqual(status1["selective_refresh"]["roles"][role]["decision"], "fresh_full")

            _o2, status2 = _run(_make_client(transport, root))
            self.assertEqual(status2["errors"], [])
            self.assertEqual(transport.count, len(AI_ROLES))  # exact-prompt result-cache hits
            selective2 = status2["selective_refresh"]
            self.assertEqual(sorted(selective2["reused_roles"]), ["news_and_conditions", "synthesis"])
            for role in ("news_and_conditions", "synthesis"):
                info = selective2["roles"][role]
                self.assertEqual(info["decision"], "cache_reused_exact")
                self.assertEqual(info["reason"], "exact_prompt_result_cache_hit")
                self.assertEqual(info["cache_source"], "ai_result_cache")

            _o3, status3 = _run(_make_client(transport, root, effort="high"))
            self.assertEqual(status3["errors"], [])
            self.assertEqual(transport.count, 2 * len(AI_ROLES))  # different effective effort -> fresh

            _o4, status4 = _run(_make_client(transport, root, as_of_cutoff="2027-01-01T00:00:00+00:00"))
            self.assertEqual(status4["errors"], [])
            self.assertEqual(transport.count, 3 * len(AI_ROLES))  # different as-of cutoff -> fresh

    def test_no_ai_cache_honoured(self):
        transport = _CountingTransport()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for expected in (len(AI_ROLES), 2 * len(AI_ROLES)):
                _outputs, status = _run(_make_client(transport, root, use_result_cache=False))
                self.assertEqual(status["errors"], [])
                self.assertEqual(transport.count, expected)
                for role in ("news_and_conditions", "synthesis"):
                    info = status["selective_refresh"]["roles"][role]
                    self.assertEqual(info["decision"], "fresh_full")
                    self.assertEqual(info["reason"], "no_ai_cache")

    def test_irrelevant_change_reruns_all_roles(self):
        # Precise limitation: omitted-evidence irrelevance is unprovable, so a non-news filing
        # text change busts the exact full prompt for every role (no selective skipping).
        transport = _CountingTransport()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _o1, status1 = _run(_make_client(transport, root))
            self.assertEqual(status1["errors"], [])
            self.assertEqual(transport.count, len(AI_ROLES))
            _o2, status2 = _run(_make_client(transport, root), _evidence(biz_text=BIZ_TEXT_CHANGED))
            self.assertEqual(status2["errors"], [])
            self.assertEqual(transport.count, 2 * len(AI_ROLES))
            self.assertEqual(status2["selective_refresh"]["reused_roles"], [])

    def test_unresolved_routine_payload_not_reused_as_a_conclusion(self):
        transport = _CountingTransport(unresolved=True)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _o1, status1 = _run(_make_client(transport, root))
            self.assertEqual(status1["errors"], [])
            self.assertEqual(sorted(status1["selective_refresh"]["unresolved_roles"]), ["news_and_conditions", "synthesis"])
            transport.unresolved = False
            outputs2, status2 = _run(_make_client(transport, root))
            self.assertEqual(status2["errors"], [])
            self.assertEqual(transport.count, len(AI_ROLES) + 2)
            for role in ("news_and_conditions", "synthesis"):
                info = status2["selective_refresh"]["roles"][role]
                self.assertEqual(info["decision"], "fresh_full")
                self.assertFalse(info["unresolved"])
                self.assertFalse(payload_unresolved(outputs2[role]))

    def test_offline_warm_cache_hit_and_cold_explicit_failure(self):
        from invest.data.http import OfflineTransport, OfflineViolation

        transport = _CountingTransport()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _o1, status1 = _run(_make_client(transport, root))
            self.assertEqual(status1["errors"], [])
            self.assertEqual(transport.count, len(AI_ROLES))

            offline_client = _make_client(OfflineTransport(), root)
            _o2, status2 = _run(offline_client)
            self.assertEqual(status2["errors"], [])
            for role in ("news_and_conditions", "synthesis"):
                self.assertEqual(status2["selective_refresh"]["roles"][role]["decision"], "cache_reused_exact")

            cold_root = root / "cold"
            with self.assertRaises(OfflineViolation):
                _run(_make_client(OfflineTransport(), cold_root))


if __name__ == "__main__":
    unittest.main()
