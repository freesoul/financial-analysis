"""Milestone 7.3.5 — AI failure accounting, reasoning controls and classification recovery (offline)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from invest.analysis.classification import (
    CLASSIFICATION_MAX_OUTPUT_TOKENS,
    CLASSIFICATION_REASONING_EFFORT,
    build_classification_messages,
    classify_company,
)
from invest.company.ai import CitationError, EmptyAIResponseError, OpenAIClient
from invest.data.http import CachedHttpClient
from invest.data.policies import ProviderPolicy
from invest.errors import ValidationError


class _ConfigurableTransport:
    """Transport returning a configurable chat-completions body (captures the request payload)."""

    def __init__(self, *, content='{"ok": true}', finish_reason="stop", prompt_tokens=1200, completion_tokens=1400, reasoning_tokens=0):
        self.content = content
        self.finish_reason = finish_reason
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.reasoning_tokens = reasoning_tokens
        self.payloads: list[dict] = []

    def request(self, method, url, headers, body, timeout):
        self.payloads.append(json.loads(body.decode("utf-8")))
        payload = {
            "choices": [{"message": {"content": self.content}, "finish_reason": self.finish_reason}],
            "usage": {
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "total_tokens": self.prompt_tokens + self.completion_tokens,
                "prompt_tokens_details": {"cached_tokens": 0},
                "completion_tokens_details": {"reasoning_tokens": self.reasoning_tokens},
            },
        }
        return 200, "application/json", json.dumps(payload).encode(), {}


def _client(transport, **kwargs) -> OpenAIClient:
    http = CachedHttpClient(
        transport=transport,
        policies={"openai": ProviderPolicy(provider="openai", display_name="OpenAI")},
        min_interval_seconds=0,
    )
    return OpenAIClient(api_key="test-key", http=http, **kwargs)


class FailureAccountingTests(unittest.TestCase):
    def test_empty_content_is_one_billed_error_record(self):
        # The observed classification failure: 1400-token cap fully consumed by reasoning -> empty content.
        transport = _ConfigurableTransport(content="", finish_reason="length", prompt_tokens=3332, completion_tokens=1400, reasoning_tokens=1400)
        client = _client(transport)
        with self.assertRaises(EmptyAIResponseError):
            client.chat_json("classification_analyst", "sys", "user", max_output_tokens=1400)
        # Exactly ONE record for the call (no duplicate ok+error pair).
        self.assertEqual(len(client.calls), 1)
        record = client.calls[0]
        self.assertEqual(record.status, "error")
        self.assertEqual(record.error, "EmptyAIResponseError")
        # The response was billable: actual tokens/cost are retained, not zeroed.
        self.assertEqual(record.input_tokens, 3332)
        self.assertEqual(record.output_tokens, 1400)
        self.assertEqual(record.reasoning_tokens, 1400)
        self.assertGreater(record.cost_eur, 0.0)
        self.assertAlmostEqual(client.spent_eur, record.cost_eur)
        self.assertEqual(client._reserved_eur, 0.0)  # pylint: disable=protected-access

    def test_malformed_json_is_one_billed_error_record(self):
        transport = _ConfigurableTransport(content="{not valid json")
        client = _client(transport)
        with self.assertRaises(json.JSONDecodeError):
            client.chat_json("forecast", "sys", "user")
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(client.calls[0].status, "error")
        self.assertEqual(client.calls[0].error, "JSONDecodeError")
        self.assertGreater(client.calls[0].cost_eur, 0.0)

    def test_validation_failure_not_cached_and_single_error_record(self):
        transport = _ConfigurableTransport(content='{"ok": true}')
        with tempfile.TemporaryDirectory() as tmp:
            client = _client(transport, usage_root=Path(tmp))

            def reject(_payload):
                raise CitationError("bad citation")

            with self.assertRaises(CitationError):
                client.chat_json("business_model", "sys", "user", validate=reject)
            self.assertEqual(len(client.calls), 1)
            self.assertEqual(client.calls[0].status, "error")
            self.assertEqual(client.calls[0].input_tokens, 1200)
            # Nothing invalid was stored in the result cache: a later identical call reaches the provider again.
            with self.assertRaises(CitationError):
                client.chat_json("business_model", "sys", "user", validate=reject)
            self.assertEqual(transport.payloads.__len__(), 2)

    def test_per_call_reasoning_effort_is_sent_and_keys_the_result_cache(self):
        transport = _ConfigurableTransport()
        with tempfile.TemporaryDirectory() as tmp:
            client = _client(transport, usage_root=Path(tmp))
            client.chat_json("classification_analyst", "sys", "user", max_output_tokens=100, reasoning_effort="low", validate=lambda _p: None)
            self.assertEqual(transport.payloads[-1].get("reasoning_effort"), "low")
            # Same prompt with a different reasoning effort is a different result-cache key.
            key_low = client.result_cache.key(
                model=client.model,
                role="classification_analyst",
                prompt_version=None,
                system="sys",
                user="user",
                max_output_tokens=100,
                reasoning_effort="low",
                verbosity=None,
                as_of_cutoff=None,
            )
            key_high = client.result_cache.key(
                model=client.model,
                role="classification_analyst",
                prompt_version=None,
                system="sys",
                user="user",
                max_output_tokens=100,
                reasoning_effort="high",
                verbosity=None,
                as_of_cutoff=None,
            )
            self.assertNotEqual(key_low, key_high)

    def test_conservative_input_token_estimate(self):
        client = _client(_ConfigurableTransport())
        # chars//3+64 is deliberately conservative relative to the naive chars//4 estimate.
        self.assertGreater(client._estimate_input_tokens_upper("s" * 3000, "u" * 6000), (3000 + 6000) // 4)


class _RecordingClient:
    """Fake AI client that records the arguments and raises a configured error (or returns a payload)."""

    def __init__(self, *, error=None, payload=None):
        self.error = error
        self.payload = payload
        self.calls: list[dict] = []

    def chat_json(self, role, system, user, *, max_output_tokens=700, **kwargs):
        self.calls.append({"role": role, "max_output_tokens": max_output_tokens, "kwargs": dict(kwargs), "user": user})
        if self.error is not None:
            raise self.error
        return self.payload


_EVIDENCE = [{"evidence_id": "E1", "kind": "filing_excerpt", "text": "The company operates a subscription streaming service."}]
_MARKET = {"name": "Example", "sector": "Communication Services", "industry": "Entertainment", "country": "United States"}


class ClassificationRecoveryTests(unittest.TestCase):
    def test_prompt_reused_and_tuned_call_parameters(self):
        system, user = build_classification_messages(_MARKET, _EVIDENCE)
        self.assertIn("Company market metadata", user)
        self.assertIn("E1", user)
        self.assertTrue(system)
        client = _RecordingClient(payload={"archetype": "media company", "sector": "Communication Services", "industry": "Entertainment", "claims": []})
        classify_company(client, _EVIDENCE, _MARKET)
        call = client.calls[0]
        self.assertEqual(call["role"], "classification_analyst")
        self.assertEqual(call["max_output_tokens"], CLASSIFICATION_MAX_OUTPUT_TOKENS)
        self.assertEqual(call["kwargs"].get("reasoning_effort"), CLASSIFICATION_REASONING_EFFORT)
        self.assertGreater(CLASSIFICATION_MAX_OUTPUT_TOKENS, 1400)

    def test_empty_ai_classification_falls_back_honestly_with_warning(self):
        client = _RecordingClient(error=EmptyAIResponseError("empty AI content"))
        result = classify_company(client, _EVIDENCE, _MARKET)
        self.assertTrue(any(w.startswith("ai_classification_unavailable:EmptyAIResponseError") for w in result.warnings))
        # Not silently presented as an AI classification.
        self.assertNotEqual(result.source, "ai")


if __name__ == "__main__":
    unittest.main()


class ValidatorHardeningTests(unittest.TestCase):
    def test_unhashable_evidence_id_is_a_citation_error_not_typeerror(self):
        from invest.company.ai import validate_citations

        with self.assertRaises(CitationError):
            validate_citations({"claims": [{"statement": "x", "category": "fact", "evidence_ids": [{"ref": "E1"}]}]}, {"E1"})
        with self.assertRaises(CitationError):
            validate_citations({"claims": [{"statement": "x", "category": "fact", "evidence_ids": [123]}]}, {"E1"})

    def test_non_dict_response_is_one_billed_error_record(self):
        transport = _ConfigurableTransport(content="[1, 2, 3]")
        client = _client(transport)
        with self.assertRaises(ValidationError):
            client.chat_json("forecast", "s", "u")
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(client.calls[0].status, "error")
        self.assertGreater(client.calls[0].cost_eur, 0.0)

    def test_unexpected_validator_exception_still_records_one_billed_record(self):
        transport = _ConfigurableTransport(content='{"ok": true}')
        client = _client(transport)

        def explode(_payload):
            raise TypeError("unexpected structure")

        with self.assertRaises(TypeError):
            client.chat_json("forecast", "s", "u", validate=explode)
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(client.calls[0].status, "error")
        self.assertEqual(client.calls[0].error, "TypeError")
        self.assertEqual(client.calls[0].input_tokens, 1200)
        self.assertGreater(client.calls[0].cost_eur, 0.0)
        self.assertAlmostEqual(client.spent_eur, client.calls[0].cost_eur)
        self.assertEqual(client._reserved_eur, 0.0)  # pylint: disable=protected-access
