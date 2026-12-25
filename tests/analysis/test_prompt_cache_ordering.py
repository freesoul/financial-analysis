"""Milestone 7.3.5 — prompt-cache-friendly company-role ordering (offline)."""

from __future__ import annotations

import unittest

from invest.company.analysis import _run_ai_roles


class _CaptureClient:
    """Fake client that records the exact (role, user) prompts and prompt_cache_key at call time."""

    def __init__(self):
        self.calls = []
        self.prompt_cache_key = None
        self.stage = None
        self.ticker = None

    def chat_json(self, role, system, user, *, max_output_tokens=700, **kwargs):
        self.calls.append({"role": role, "system": system, "user": user, "cache_key": self.prompt_cache_key})
        # Minimal citation-valid response referencing the first evidence reference code present in the prompt
        # (the compact context uses short refs like "E1" that the production code resolves back to canonical ids).
        marker = '"ref":"'
        start = user.find(marker)
        ref = "E1"
        if start >= 0:
            begin = start + len(marker)
            ref = user[begin : user.find('"', begin)]
        return {
            "role": role,
            "company_id": "test_co",
            "claims": [{"statement": "Revenue grew 12% to $5.0B", "evidence_ids": [ref], "category": "fact"}],
            "key_findings": [],
            "unknowns": [],
            "driver_hypotheses": [],
        }


def _company():
    return {
        "company_id": "test_co",
        "name": "Testco",
        "region": "US",
        "sector_id": "industrials",
        "guidance": [],
        "segments": [],
    }


def _evidence():
    return [{"evidence_id": "EV1", "kind": "filing_excerpt", "text": "Revenue grew 12% to $5.0B.", "company_id": "test_co"}]


class PromptCacheOrderingTests(unittest.TestCase):
    def test_shared_context_is_the_stable_prefix_before_role_tail(self):
        client = _CaptureClient()
        outputs, _status = _run_ai_roles(client, _company(), _evidence(), facts={}, metrics={}, conditions={}, ai_snapshot={})
        self.assertTrue(outputs)
        # Every user prompt must start with the shared context block, not the role label.
        for call in client.calls:
            self.assertTrue(call["user"].startswith("Evidence/facts/context (JSON):"), call["user"][:60])
            context_end = call["user"].index("Role:")
            prefix = call["user"][:context_end]
            # The shared compact context carries the evidence text and short references (not long ids).
            self.assertIn("Revenue grew 12%", prefix)
            self.assertIn('"ref":"E1"', prefix)

    def test_shared_prefix_identical_across_roles(self):
        client = _CaptureClient()
        _run_ai_roles(client, _company(), _evidence(), facts={}, metrics={}, conditions={}, ai_snapshot={})
        prefixes = {call["user"][: call["user"].index("Role:")] for call in client.calls}
        self.assertEqual(len(prefixes), 1, "all role calls must share one identical reusable prefix")

    def test_prompt_cache_key_set_and_restored(self):
        client = _CaptureClient()
        client.prompt_cache_key = "original-key"
        _run_ai_roles(client, _company(), _evidence(), facts={}, metrics={}, conditions={}, ai_snapshot={})
        self.assertTrue(all(call["cache_key"] == "company_roles:test_co" for call in client.calls))
        # Restored after the role suite.
        self.assertEqual(client.prompt_cache_key, "original-key")


if __name__ == "__main__":
    unittest.main()
