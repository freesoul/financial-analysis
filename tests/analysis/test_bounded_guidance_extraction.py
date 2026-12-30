"""Bounded AI extraction for guidance/KPIs after deterministic misses (§3.2).

Offline only: fake model callbacks return candidate facts; every gate, verifier
and projector is deterministic trusted code. No network, no live AI.
"""

from __future__ import annotations

import copy
import unittest
from dataclasses import replace
from datetime import date, datetime
from types import SimpleNamespace

from invest.ai.provider import PROVIDER_MODELS
from invest.analysis.bounded_guidance_extraction import (
    ai_disclosure_extractor,
    derive_driver_targets,
    derive_guidance_targets,
    guidance_extraction_eligible,
    has_unmatched_revision_cue,
    primary_support_evidence,
    project_guidance_facts,
    rebuild_guidance_with_extracted_commitments,
    verify_driver_facts,
    verify_guidance_facts,
)
from invest.analysis.operating_drivers import extract_operating_drivers, merge_extracted_driver_facts
from invest.analysis.research_loop import (
    collect_research_gaps,
    make_guidance_extraction_adapter,
    make_operating_driver_extraction_adapter,
    research_policy_for_depth,
    run_research_loop,
    validate_extraction_rows,
)

AS_OF = "2026-03-20"
DRIVER_AS_OF = date(2027, 2, 1)


def _record(eid, kind, text, *, company="ADBE", available="2026-03-15", currency="USD"):
    return {
        "evidence_id": eid,
        "kind": kind,
        "text": text,
        "company_id": company,
        "available_at": available,
        "source_url": f"https://example.test/{eid}.htm",
        "currency": currency,
    }


ORIGINAL_TEXT = "For fiscal 2027, the Company expects total revenue of $54.0 billion to $55.0 billion."
REVISED_TEXT = (
    "The Company is pleased to announce fourth quarter results. "
    "For fiscal 2027, the Company expects total revenue of $55.5 billion to $56.0 billion, up from $54.0 billion to $55.0 billion previously. "
    "For fiscal 2027, the Company expects adjusted operating margin of approximately 42% to 43%."
)
ARR_TEXT = "Annual recurring revenue (ARR) reached $4.2 billion at the end of fiscal 2026, up 18% year over year."


def _original_record():
    return _record("EV-ORIG", "filing_excerpt", ORIGINAL_TEXT, available="2025-12-10")


def _revised_record():
    return _record("EV-REV", "earnings_release_excerpt", REVISED_TEXT, available="2026-03-15")


def _deterministic_guidance():
    """Flattened deterministic guidance carrying only the original FY2027 range."""
    row = {
        "commitment_id": "revenue:FY2027",
        "metric": "revenue",
        "segment": None,
        "period": "FY2027",
        "basis": "reported",
        "accounting_basis": None,
        "currency": "USD",
        "change_type": "level",
        "sign": "positive",
        "unit": "m",
        "original_low": 54000.0,
        "original_high": 55000.0,
        "latest_low": 54000.0,
        "latest_high": 55000.0,
        "low": 54000.0,
        "high": 55000.0,
        "midpoint": 54500.0,
        "bound": None,
        "directional": False,
        "role": "management_expectation",
        "published": "2025-12-10",
        "source_excerpt": ORIGINAL_TEXT,
        "source_evidence_ids": ["EV-ORIG"],
        "revisions": [],
        "actual": None,
        "actual_period": "FY2027",
        "status": "outstanding",
        "external_shock": False,
        "definition_changed": False,
        "abandoned": False,
        "superseded_by_actual": False,
        "hit_at_bound": None,
    }
    return {
        "available": True,
        "coverage_complete": False,
        "commitments": [copy.deepcopy(row)],
        "by_metric": {"revenue": copy.deepcopy(row)},
        "limitations": [],
        "provenance": {"as_of": AS_OF, "currency": "USD"},
    }


def _revised_revenue_fact(**overrides):
    fact = {
        "evidence_id": "EV-REV",
        "quote": "For fiscal 2027, the Company expects total revenue of $55.5 billion to $56.0 billion, up from $54.0 billion to $55.0 billion previously.",
        "source_document": "https://example.test/EV-REV.htm",
        "metric": "revenue",
        "period": "FY2027",
        "date": "2026-03-15",
        "scope": "ADBE",
        "currency": "USD",
        "unit": "bn",
        "actual_vs_guidance": "guidance",
        "accounting_basis": None,
        "low": 55.5,
        "high": 56.0,
        "is_revision": True,
        "prior_low": 54.0,
        "prior_high": 55.0,
    }
    fact.update(overrides)
    return fact


def _adjusted_margin_fact(**overrides):
    fact = {
        "evidence_id": "EV-REV",
        "quote": "For fiscal 2027, the Company expects adjusted operating margin of approximately 42% to 43%.",
        "source_document": "https://example.test/EV-REV.htm",
        "metric": "operating_margin",
        "period": "FY2027",
        "date": "2026-03-15",
        "scope": "ADBE",
        "currency": None,
        "unit": "pct",
        "actual_vs_guidance": "guidance",
        "accounting_basis": "adjusted",
        "low": 42,
        "high": 43,
    }
    fact.update(overrides)
    return fact


def _arr_fact(**overrides):
    fact = {
        "evidence_id": "EV-ARR",
        "quote": "Annual recurring revenue (ARR) reached $4.2 billion at the end of fiscal 2026",
        "source_document": "https://example.test/EV-ARR.htm",
        "kind": "arr",
        "period": "FY2026",
        "date": "2026-06-15",
        "scope": "ADBE",
        "currency": "USD",
        "unit": "bn",
        "actual_vs_guidance": "actual",
        "accounting_basis": None,
        "value": 4.2,
    }
    fact.update(overrides)
    return fact


def _arr_record():
    return _record("EV-ARR", "filing_excerpt", ARR_TEXT, available="2026-06-15")


def _run(state, adapters, policy, as_of):
    return run_research_loop(state=state, acquisition=[], policy=policy, adapters=adapters, as_of=datetime.fromisoformat(str(as_of)))


def _policy(stage, **overrides):
    base = research_policy_for_depth("deep")
    kwargs = {"objectives": (stage,), "max_actions": 4, "max_actions_per_gap": 2, "max_ai_cost_eur": 1.0}
    kwargs.update(overrides)
    return replace(base, **kwargs)


class FakeModel:
    """Recording fake model callback returning canned candidate facts."""
    def __init__(self, facts, *, cost=0.01, requests=1):
        self.facts = facts
        self.cost = cost
        self.requests = requests
        self.calls = 0
        self.seen_evidence: list[dict] = []

    def __call__(self, gap, state, evidence, budget):
        self.calls += 1
        self.seen_evidence = list(evidence or [])
        return {"candidate_facts": copy.deepcopy(self.facts), "requests": self.requests, "cost_eur": self.cost}


class TestGuidanceExtractionLoop(unittest.TestCase):
    """Guidance loop projection: revisions, conflicts, duplicates, rebuild."""
    def test_adobe_like_revision_appends_and_preserves_original(self):
        model = FakeModel([_revised_revenue_fact(), _adjusted_margin_fact()])
        evidence = [_original_record(), _revised_record()]
        state = {"company_id": "ADBE", "guidance": _deterministic_guidance()}
        adapters = {
            "guidance": make_guidance_extraction_adapter(
                extract=model, evidence_source=evidence, subject_id="ADBE", currency="USD", depth="standard", target_metrics=["revenue", "operating_margin"]
            )
        }
        artifact = _run(state, adapters, _policy("guidance"), AS_OF)
        self.assertEqual(model.calls, 1)
        self.assertAlmostEqual(artifact["budget_used"]["cost_eur"], 0.01)
        # Narrow envelope: only primary records, and the non-numeric filler sentence is gone.
        self.assertEqual({row["evidence_id"] for row in model.seen_evidence}, {"EV-ORIG", "EV-REV"})
        self.assertTrue(all("pleased to announce" not in row["text"] for row in model.seen_evidence))

        guidance = state["guidance"]
        revenue = next(row for row in guidance["commitments"] if row["metric"] == "revenue")
        self.assertEqual(revenue["original_low"], 54000.0)
        self.assertEqual(revenue["original_high"], 55000.0)
        self.assertEqual(len(revenue["revisions"]), 1)
        self.assertEqual(revenue["revisions"][0]["low"], 55500.0)
        self.assertEqual(revenue["revisions"][0]["high"], 56000.0)
        self.assertEqual(revenue["low"], 55500.0)
        self.assertEqual(revenue["high"], 56000.0)
        self.assertEqual(revenue.get("extraction_source"), "validated_ai_extraction")
        self.assertFalse(revenue.get("forecast_adoption"))

        margin = next(row for row in guidance["commitments"] if row["metric"] == "operating_margin")
        self.assertEqual(margin["original_low"], 0.42)
        self.assertEqual(margin["original_high"], 0.43)
        self.assertEqual(margin["accounting_basis"], "non_gaap")
        self.assertEqual(margin.get("extraction_source"), "validated_ai_extraction")

        extraction = state["guidance_extraction"]
        self.assertTrue(extraction["available"])
        self.assertFalse(extraction["forecast_adoption"])
        self.assertTrue(extraction["comparator_only"])
        self.assertEqual(len(extraction["commitments"]), 2)
        self.assertEqual(extraction["conflicts"], [])
        gaps = {gap["stage"]: gap for gap in artifact["final_gaps"]}
        self.assertEqual(gaps["guidance"]["status"], "resolved")

    def test_rebuild_from_deterministic_plus_extracted_commitments(self):
        model = FakeModel([_revised_revenue_fact()])
        evidence = [_original_record(), _revised_record()]
        deterministic = _deterministic_guidance()
        state = {"company_id": "ADBE", "guidance": copy.deepcopy(deterministic)}
        adapters = {"guidance": make_guidance_extraction_adapter(extract=model, evidence_source=evidence, subject_id="ADBE", currency="USD", depth="deep")}
        _run(state, adapters, _policy("guidance"), AS_OF)
        rebuilt = rebuild_guidance_with_extracted_commitments(
            deterministic, state["guidance_extraction"], as_of=AS_OF, currency="USD", subject_id="ADBE", evidence_rows=evidence
        )
        revenue = next(row for row in rebuilt["commitments"] if row["metric"] == "revenue")
        self.assertEqual(revenue["original_low"], 54000.0)
        self.assertEqual(len(revenue["revisions"]), 1)
        self.assertEqual(revenue["revisions"][0]["high"], 56000.0)
        self.assertFalse(rebuilt["provenance"]["ai_extraction"]["forecast_adoption"])
        self.assertTrue(any("comparator-only" in line for line in rebuilt["limitations"]))
        # The deterministic input itself is untouched.
        self.assertEqual(deterministic["commitments"][0]["revisions"], [])

    def test_conflicting_non_revision_fact_preserves_deterministic_row(self):
        conflicting_record = _record(
            "EV-CONF",
            "earnings_release_excerpt",
            "For fiscal 2027, the Company expects total revenue of $56.0 billion to $57.0 billion.",
            available="2026-03-15",
        )
        fact = _revised_revenue_fact(
            evidence_id="EV-CONF", source_document="https://example.test/EV-CONF.htm", low=56.0, high=57.0, is_revision=False, prior_low=None, prior_high=None
        )
        fact["quote"] = "For fiscal 2027, the Company expects total revenue of $56.0 billion to $57.0 billion."
        state = {"company_id": "ADBE", "guidance": _deterministic_guidance()}
        updates = project_guidance_facts([fact], state, None, registry_rows=[_original_record(), conflicting_record], as_of=AS_OF, currency="USD", subject_id="ADBE")
        self.assertIn("guidance", updates)
        revenue = next(row for row in updates["guidance"]["commitments"] if row["metric"] == "revenue")
        self.assertEqual(revenue["low"], 54000.0)
        self.assertEqual(revenue["revisions"], [])
        self.assertEqual(len(updates["guidance_extraction"]["conflicts"]), 1)
        self.assertFalse(updates["guidance_extraction"]["forecast_adoption"])

    def test_duplicate_range_corroborates_without_new_commitment(self):
        state = {"company_id": "ADBE", "guidance": _deterministic_guidance()}
        fact = _revised_revenue_fact(low=54.0, high=55.0, is_revision=False)
        fact["quote"] = ORIGINAL_TEXT
        fact["evidence_id"] = "EV-ORIG"
        fact["source_document"] = "https://example.test/EV-ORIG.htm"
        fact["date"] = "2025-12-10"
        updates = project_guidance_facts([fact], state, None, registry_rows=[_original_record()], as_of=AS_OF, currency="USD", subject_id="ADBE")
        self.assertEqual(set(updates), {"guidance_extraction"})
        self.assertFalse(updates["guidance_extraction"]["available"])
        self.assertEqual(updates["guidance_extraction"]["commitments"], [])


class TestGuidanceVerification(unittest.TestCase):
    """Quote-binding verification of guidance facts."""
    def _verify(self, facts, records=None, **kwargs):
        return verify_guidance_facts(facts, registry_rows=records or [_original_record(), _revised_record()], subject_id="ADBE", as_of=AS_OF, **kwargs)

    def test_actual_fact_cannot_become_guidance(self):
        record = _record("EV-ACT", "earnings_release_excerpt", "Total revenue was $55.0 billion in fiscal 2026, above the prior outlook.", available="2026-03-15")
        fact = _revised_revenue_fact(
            evidence_id="EV-ACT", source_document="https://example.test/EV-ACT.htm", period="FY2026", actual_vs_guidance="guidance", is_revision=False, prior_low=None, prior_high=None
        )
        fact["quote"] = "Total revenue was $55.0 billion in fiscal 2026, above the prior outlook."
        fact["value"] = 55.0
        fact.pop("low")
        fact.pop("high")
        valid, rejections = self._verify([fact], records=[record])
        self.assertEqual(valid, [])
        reasons = rejections[0]["reasons"]
        self.assertTrue(any("actual_vs_outlook" in reason for reason in reasons), reasons)

    def test_adjusted_basis_mismatch_rejected(self):
        fact = _adjusted_margin_fact(accounting_basis="reported")
        valid, rejections = self._verify([fact])
        self.assertEqual(valid, [])
        self.assertIn("accounting_basis_mismatch", rejections[0]["reasons"])

    def test_invented_range_endpoint_rejected(self):
        fact = _revised_revenue_fact(high=59.0)
        valid, rejections = self._verify([fact])
        self.assertEqual(valid, [])
        self.assertTrue(any("invented_value_not_in_quote" in reason or "not_bound" in reason for reason in rejections[0]["reasons"]))

    def test_transcript_headline_foreign_and_post_cutoff_rejected(self):
        cases = []
        transcript = _record("EV-TR", "earnings_call_transcript_excerpt", REVISED_TEXT)
        cases.append((_revised_revenue_fact(evidence_id="EV-TR", source_document="https://example.test/EV-TR.htm"), [transcript], "non_primary_kind"))
        headline = _record("EV-HL", "news_headline", REVISED_TEXT)
        cases.append((_revised_revenue_fact(evidence_id="EV-HL", source_document="https://example.test/EV-HL.htm"), [headline], "non_primary_kind"))
        foreign = _record("EV-FOR", "filing_excerpt", REVISED_TEXT, company="MSFT")
        cases.append((_revised_revenue_fact(evidence_id="EV-FOR", source_document="https://example.test/EV-FOR.htm"), [foreign], "foreign_owner"))
        future = _record("EV-FUT", "filing_excerpt", REVISED_TEXT, available="2026-04-01")
        cases.append((_revised_revenue_fact(evidence_id="EV-FUT", source_document="https://example.test/EV-FUT.htm", date="2026-04-01"), [future], "source_after_as_of"))
        for fact, records, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(primary_support_evidence(records, subject_id="ADBE", as_of=AS_OF), [])
                valid, rejections = self._verify([fact], records=records)
                self.assertEqual(valid, [])
                self.assertTrue(any(expected in reason for reason in rejections[0]["reasons"]), rejections[0]["reasons"])


class TestDriverExtraction(unittest.TestCase):
    """Operating-driver extraction and merge behaviour."""
    def test_arr_actual_fact_becomes_validated_driver(self):
        model = FakeModel([_arr_fact()])
        record = _arr_record()
        deterministic = extract_operating_drivers(classification={}, segment_financials={}, evidence=[], as_of=DRIVER_AS_OF, subject_id="ADBE")
        state = {"company_id": "ADBE", "operating_drivers": deterministic}
        adapters = {
            "operating_drivers": make_operating_driver_extraction_adapter(
                extract=model, evidence_source=[record], subject_id="ADBE", depth="standard", target_kinds=["arr"]
            )
        }
        artifact = _run(state, adapters, _policy("operating_drivers"), DRIVER_AS_OF)
        self.assertEqual(model.calls, 1)
        payload = state["operating_drivers"]
        arr = next(row for row in payload["drivers"] if row["kind"] == "arr")
        self.assertEqual(arr["status"], "validated")
        self.assertAlmostEqual(arr["value"], 4.2e9)
        self.assertEqual(arr["evidence_ids"], ["EV-ARR"])
        self.assertEqual(arr.get("extraction_source"), "validated_ai_extraction")
        extraction = state["operating_driver_extraction"]
        self.assertTrue(extraction["available"])
        self.assertFalse(extraction["forecast_adoption"])
        self.assertEqual(len(extraction["drivers"]), 1)
        gaps = {gap["stage"]: gap for gap in artifact["final_gaps"]}
        self.assertEqual(gaps["operating_drivers"]["status"], "resolved")

    def test_outlook_labelled_actual_driver_rejected(self):
        valid, rejections = verify_driver_facts(
            [_arr_fact(actual_vs_guidance="guidance")], registry_rows=[_arr_record()], subject_id="ADBE", as_of=DRIVER_AS_OF.isoformat()
        )
        self.assertEqual(valid, [])
        self.assertIn("actual_vs_outlook_mismatch", rejections[0]["reasons"])

    def test_merge_preserves_deterministic_row_and_records_conflict(self):
        existing_row = {
            "driver_id": "arr:consolidated:2026-12-31:period:validated",
            "kind": "arr",
            "segment": None,
            "period_start": None,
            "period_end": "2026-12-31",
            "value": 4.0e9,
            "unit": "currency",
            "currency": "USD",
            "basis": "period",
            "evidence_ids": ["EV-DET"],
            "status": "validated",
            "limitations": [],
            "low": None,
            "high": None,
            "bound": None,
            "category": "operating_kpi",
            "value_scale": 1e9,
            "value_scale_source": "explicit_word",
            "value_scale_text": "billion",
            "normalized_value": 4000.0,
            "normalized_unit": "USD millions",
            "period_type": "annual",
            "currency_basis": "reported",
            "accounting_basis": None,
        }
        base = extract_operating_drivers(classification={}, segment_financials={}, evidence=[], as_of=DRIVER_AS_OF, subject_id="ADBE")
        base["drivers"] = [copy.deepcopy(existing_row)]
        by_id = {"EV-ARR": _arr_record(), "EV-DET": _record("EV-DET", "filing_excerpt", "ARR was $4.0 billion.", available="2026-06-15")}

        conflicted = merge_extracted_driver_facts(base, [_arr_fact()], evidence_by_id=by_id, as_of=DRIVER_AS_OF, subject_id="ADBE")
        arr = next(row for row in conflicted["drivers"] if row["kind"] == "arr")
        self.assertAlmostEqual(arr["value"], 4.0e9)
        self.assertEqual(arr["evidence_ids"], ["EV-DET"])
        self.assertTrue(any(row["reason"] == "ai_extraction_conflicts_with_deterministic_driver" for row in conflicted["refusals"]))
        self.assertFalse(conflicted["provenance"]["ai_extraction"]["forecast_adoption"])

        record40 = _record("EV-ARR40", "filing_excerpt", "Annual recurring revenue (ARR) reached $4.0 billion at the end of fiscal 2026.", available="2026-06-15")
        by_id["EV-ARR40"] = record40
        fact40 = _arr_fact(evidence_id="EV-ARR40", source_document="https://example.test/EV-ARR40.htm", value=4.0)
        fact40["quote"] = "Annual recurring revenue (ARR) reached $4.0 billion at the end of fiscal 2026"
        corroborated = merge_extracted_driver_facts(base, [fact40], evidence_by_id=by_id, as_of=DRIVER_AS_OF, subject_id="ADBE")
        arr = next(row for row in corroborated["drivers"] if row["kind"] == "arr")
        self.assertEqual(arr["evidence_ids"], ["EV-ARR40", "EV-DET"])
        self.assertEqual(len([row for row in corroborated["drivers"] if row["kind"] == "arr"]), 1)


class TestExtractionGates(unittest.TestCase):
    """Depth/budget/support/coverage zero-spend gates."""
    def _guidance_adapter(self, model, **kwargs):
        kwargs.setdefault("evidence_source", [_revised_record()])
        kwargs.setdefault("subject_id", "ADBE")
        kwargs.setdefault("currency", "USD")
        return make_guidance_extraction_adapter(extract=model, **kwargs)

    def _call_adapter(self, adapter, state):
        gaps = collect_research_gaps(state, as_of=AS_OF)
        gap = next(item for item in gaps if item.stage == "guidance")
        budget = {"as_of": AS_OF, "remaining_cost_eur": 1.0, "remaining_actions": 5, "remaining_gap_actions": 1, "remaining_http_requests": 5, "remaining_document_bytes": 100000}
        return adapter(gap, state, budget)

    def test_depth_gate_spends_nothing(self):
        model = FakeModel([_revised_revenue_fact()])
        adapter = self._guidance_adapter(model, depth="quick")
        result = self._call_adapter(adapter, {"company_id": "ADBE", "guidance": _deterministic_guidance()})
        self.assertEqual(model.calls, 0)
        self.assertEqual(result["cost_eur"], 0.0)
        self.assertEqual(result["limitation_kind"], "provider_restriction")

    def test_zero_budget_gate_spends_nothing(self):
        model = FakeModel([_revised_revenue_fact()])
        adapter = self._guidance_adapter(model, depth="standard")
        state = {"company_id": "ADBE", "guidance": _deterministic_guidance()}
        gap = next(item for item in collect_research_gaps(state, as_of=AS_OF) if item.stage == "guidance")
        result = adapter(gap, state, {"as_of": AS_OF, "remaining_cost_eur": 0.0, "remaining_actions": 5, "remaining_gap_actions": 1})
        self.assertEqual(model.calls, 0)
        self.assertEqual(result["limitation_kind"], "budget_deferred")

    def test_model_cost_above_remaining_budget_rejected(self):
        model = FakeModel([_revised_revenue_fact()], cost=0.05)
        adapter = self._guidance_adapter(model, depth="standard")
        state = {"company_id": "ADBE", "guidance": _deterministic_guidance()}

        gap = next(item for item in collect_research_gaps(state, as_of=AS_OF) if item.stage == "guidance")
        result = adapter(gap, state, {"as_of": AS_OF, "remaining_cost_eur": 0.01, "remaining_actions": 5, "remaining_gap_actions": 1})
        self.assertEqual(model.calls, 1)
        self.assertEqual(result["evidence"], [])
        self.assertEqual(result["limitation_kind"], "budget_deferred")
        self.assertNotIn("state_updates", result)

    def test_no_primary_support_never_calls_model(self):
        model = FakeModel([_revised_revenue_fact()])
        headline = _record("EV-HL", "news_headline", REVISED_TEXT)
        state = {"company_id": "ADBE", "guidance": {"available": False, "commitments": [], "by_metric": {}}}
        adapters = {"guidance": make_guidance_extraction_adapter(extract=model, evidence_source=[headline], subject_id="ADBE", depth="standard")}
        artifact = _run(state, adapters, _policy("guidance"), AS_OF)
        self.assertEqual(model.calls, 0)
        self.assertEqual(artifact["budget_used"]["cost_eur"], 0.0)
        self.assertNotIn("guidance_extraction", state)
        guidance_actions = [action for action in artifact["actions"] if action.get("stage") == "guidance"]
        self.assertTrue(guidance_actions)
        self.assertTrue(all(action.get("status") != "resolved" for action in guidance_actions))

    def test_deterministic_coverage_gate_spends_nothing(self):
        model = FakeModel([_revised_revenue_fact()])
        guidance = _deterministic_guidance()
        guidance["coverage_complete"] = True
        adapter = self._guidance_adapter(model, depth="standard", target_metrics=["revenue"], evidence_source=[_original_record()])
        result = self._call_adapter(adapter, {"company_id": "ADBE", "guidance": guidance})
        self.assertEqual(model.calls, 0)
        self.assertEqual(result["cost_eur"], 0.0)


class TestRangeValidationGate(unittest.TestCase):
    """Generic extraction-gate range and percent handling."""
    def test_range_fact_validates_and_invented_endpoint_rejected(self):
        record = _revised_record()
        base = {
            "evidence_id": "EV-REV",
            "quote": "For fiscal 2027, the Company expects total revenue of $55.5 billion to $56.0 billion, up from $54.0 billion to $55.0 billion previously.",
            "source_document": "https://example.test/EV-REV.htm",
            "metric": "revenue",
            "period": "FY2027",
            "date": "2026-03-15",
            "scope": "ADBE",
            "currency": "USD",
            "unit": "bn",
            "actual_vs_guidance": "guidance",
            "low": 55.5,
            "high": 56.0,
        }
        valid, rejections = validate_extraction_rows([base], registry_rows=[record], as_of=AS_OF)
        self.assertEqual(len(valid), 1, rejections)
        invented = {**base, "high": 59.0}
        valid, rejections = validate_extraction_rows([invented], registry_rows=[record], as_of=AS_OF)
        self.assertEqual(valid, [])
        self.assertIn("invented_value_not_in_quote", rejections[0]["reasons"])

    def test_percent_fraction_fact_needs_no_currency(self):
        record = _revised_record()
        fact = {
            "evidence_id": "EV-REV",
            "quote": "For fiscal 2027, the Company expects adjusted operating margin of approximately 42% to 43%.",
            "source_document": "https://example.test/EV-REV.htm",
            "metric": "operating_margin",
            "period": "FY2027",
            "date": "2026-03-15",
            "scope": "ADBE",
            "unit": "pct",
            "actual_vs_guidance": "guidance",
            "low": 0.42,
            "high": 0.43,
        }
        valid, rejections = validate_extraction_rows([fact], registry_rows=[record], as_of=AS_OF)
        self.assertEqual(len(valid), 1, rejections)


class _QuotaExhaustedError(Exception):
    pass


class _BudgetExceededError(Exception):
    pass


class _StubAIClient:
    """Minimal chat_json client recording scoped call records (no network)."""

    def __init__(self, *, provider=None, model=None, payload=None, exc=None, record_cost=0.02, record_on_error=True, offline=False):
        """Configure the stub client behaviour."""
        self.provider = provider
        self.model = model
        self.offline = offline
        self.payload = payload if payload is not None else {"candidate_facts": []}
        self.exc = exc
        self.record_cost = record_cost
        self.record_on_error = record_on_error
        self.calls: list[dict] = []
        self.chat_calls = 0
        self.kwargs_history: list[dict] = []
        self.users: list[str] = []

    def chat_json(self, role, system, user, **kwargs):  # pylint: disable=unused-argument
        """Record a foreign + own call, then raise or return the canned payload."""
        self.chat_calls += 1
        self.users.append(user)
        self.kwargs_history.append(kwargs)
        # Simulate a concurrent parallel-portfolio call sharing this client.
        self.calls.append({"role": role, "prompt_version": "foreign-other-ticker", "cost_eur": 9.99})
        if self.exc is not None:
            if self.record_on_error:
                self.calls.append({"role": role, "prompt_version": kwargs.get("prompt_version"), "cost_eur": self.record_cost})
            raise self.exc
        self.calls.append({"role": role, "prompt_version": kwargs.get("prompt_version"), "cost_eur": self.record_cost})
        return copy.deepcopy(self.payload)

    def usage_summary(self):
        """Return recorded stub call records."""
        return {"call_records": list(self.calls), "estimated_cost_eur": sum(row["cost_eur"] for row in self.calls)}


class TestAiDisclosureExtractor(unittest.TestCase):
    """Model-facing ai_disclosure_extractor policy."""
    def _gap(self):
        return SimpleNamespace(stage="guidance")

    def _extractor(self, client, **kwargs):
        kwargs.setdefault("role", "guidance_extraction")
        kwargs.setdefault("subject_id", "ADBE")
        return ai_disclosure_extractor(client, **kwargs)

    def _budget(self, remaining=1.0):
        return {"as_of": AS_OF, "remaining_cost_eur": remaining, "remaining_actions": 5, "remaining_gap_actions": 1}

    def test_scoped_cost_excludes_concurrent_foreign_calls(self):

        model = min(PROVIDER_MODELS["openrouter"])
        client = _StubAIClient(provider="openrouter", model=model, payload={"candidate_facts": [_revised_revenue_fact()], "state_updates": {"x": 1}})
        result = self._extractor(client)(self._gap(), {"company_id": "ADBE"}, [_revised_record()], self._budget())
        self.assertEqual(client.chat_calls, 1)
        self.assertEqual(len(result["candidate_facts"]), 1)
        self.assertEqual(result["requests"], 1)
        self.assertAlmostEqual(result["cost_eur"], 0.02)
        self.assertEqual(result["provenance"]["ignored_model_keys"], ["state_updates"])
        self.assertEqual(result["provenance"]["reserve_source"], "route_aware")
        self.assertEqual(result["provenance"]["model"], model)
        kwargs = client.kwargs_history[0]
        self.assertTrue(kwargs.get("point_in_time_cache"))
        self.assertTrue(callable(kwargs.get("validate")))
        self.assertIs(kwargs.get("use_result_cache"), True)

    def test_reserve_above_remaining_budget_skips_call(self):
        client = _StubAIClient(payload={"candidate_facts": [_revised_revenue_fact()]})
        result = self._extractor(client, reserve_eur=0.5)(self._gap(), {"company_id": "ADBE"}, [_revised_record()], self._budget(remaining=0.1))
        self.assertEqual(client.chat_calls, 0)
        self.assertEqual(result["requests"], 0)
        self.assertEqual(result["cost_eur"], 0.0)
        self.assertEqual(result["limitation_kind"], "budget_deferred")

    def test_quota_exception_charges_billed_record_and_types_kind(self):
        client = _StubAIClient(exc=_QuotaExhaustedError("quota"), record_cost=0.03)
        result = self._extractor(client)(self._gap(), {"company_id": "ADBE"}, [_revised_record()], self._budget())
        self.assertEqual(result["candidate_facts"], [])
        self.assertEqual(result["limitation_kind"], "provider_quota")
        self.assertEqual(result["requests"], 1)
        self.assertAlmostEqual(result["cost_eur"], 0.03)

    def test_budget_guard_exception_is_zero_spend(self):
        client = _StubAIClient(exc=_BudgetExceededError("budget"), record_on_error=False)
        result = self._extractor(client)(self._gap(), {"company_id": "ADBE"}, [_revised_record()], self._budget())
        self.assertEqual(result["limitation_kind"], "budget_deferred")
        self.assertEqual(result["requests"], 0)
        self.assertEqual(result["cost_eur"], 0.0)

    def test_prompt_too_large_never_calls_model(self):
        client = _StubAIClient()
        result = self._extractor(client, max_input_chars=10)(self._gap(), {"company_id": "ADBE"}, [_revised_record()], self._budget())
        self.assertEqual(client.chat_calls, 0)
        self.assertEqual(result["limitation_kind"], "insufficient_evidence")

    def test_malformed_payload_zero_facts_with_scoped_cost(self):
        client = _StubAIClient(payload={"nope": 1})
        result = self._extractor(client)(self._gap(), {"company_id": "ADBE"}, [_revised_record()], self._budget())
        self.assertEqual(result["candidate_facts"], [])
        self.assertEqual(result["requests"], 1)
        self.assertAlmostEqual(result["cost_eur"], 0.02)

    def test_end_to_end_guidance_loop_with_ai_extractor(self):
        client = _StubAIClient(payload={"candidate_facts": [_revised_revenue_fact()]}, record_cost=0.02)
        evidence = [_original_record(), _revised_record()]
        state = {"company_id": "ADBE", "guidance": _deterministic_guidance()}
        adapters = {
            "guidance": make_guidance_extraction_adapter(
                extract=self._extractor(client), evidence_source=evidence, subject_id="ADBE", currency="USD", depth="standard"
            )
        }
        artifact = _run(state, adapters, _policy("guidance"), AS_OF)
        self.assertEqual(client.chat_calls, 1)
        self.assertAlmostEqual(artifact["budget_used"]["cost_eur"], 0.02)
        revenue = next(row for row in state["guidance"]["commitments"] if row["metric"] == "revenue")
        self.assertEqual(len(revenue["revisions"]), 1)
        self.assertEqual(revenue["revisions"][0]["low"], 55500.0)


class TestTargetDerivation(unittest.TestCase):
    """Deterministic derivation of extraction targets from primary text + state."""

    def test_guidance_targets_include_uncovered_and_revised_metrics(self):
        targets, unmatched = derive_guidance_targets(
            [_original_record(), _revised_record()], _deterministic_guidance(), subject_id="ADBE", as_of=AS_OF
        )
        self.assertIn("revenue", targets)
        self.assertIn("operating_margin", targets)
        self.assertTrue(unmatched)
        self.assertTrue(has_unmatched_revision_cue([_revised_record()], _deterministic_guidance(), subject_id="ADBE", as_of=AS_OF))

    def test_guidance_targets_empty_when_text_matches_deterministic(self):
        targets, unmatched = derive_guidance_targets([_original_record()], _deterministic_guidance(), subject_id="ADBE", as_of=AS_OF)
        self.assertEqual(targets, set())
        self.assertFalse(unmatched)
        self.assertFalse(has_unmatched_revision_cue([_original_record()], _deterministic_guidance(), subject_id="ADBE", as_of=AS_OF))
        self.assertFalse(guidance_extraction_eligible(_deterministic_guidance(), [_original_record()], subject_id="ADBE", as_of=AS_OF))

    def test_guidance_eligible_when_unavailable_or_revised(self):
        self.assertTrue(guidance_extraction_eligible({"available": False}, [_revised_record()], subject_id="ADBE", as_of=AS_OF))
        self.assertTrue(guidance_extraction_eligible(_deterministic_guidance(), [_revised_record()], subject_id="ADBE", as_of=AS_OF))
        self.assertFalse(guidance_extraction_eligible({"available": False}, [], subject_id="ADBE", as_of=AS_OF))

    def test_driver_targets_exclude_deterministically_covered_kinds(self):
        targets = derive_driver_targets([_arr_record()], {"drivers": []}, subject_id="ADBE", as_of="2027-02-01")
        self.assertIn("arr", targets)
        covered_payload = {"drivers": [{"kind": "arr", "status": "validated", "value": 4.2e9}]}
        self.assertNotIn("arr", derive_driver_targets([_arr_record()], covered_payload, subject_id="ADBE", as_of="2027-02-01"))

    def test_wrapper_auto_derives_targets_and_spends_nothing_when_none(self):
        model = FakeModel([_revised_revenue_fact()])
        adapter = make_guidance_extraction_adapter(
            extract=model, evidence_source=[_original_record()], subject_id="ADBE", currency="USD", depth="standard"
        )
        state = {"company_id": "ADBE", "guidance": _deterministic_guidance()}
        gap = next(item for item in collect_research_gaps(state, as_of=AS_OF) if item.stage == "guidance")
        result = adapter(
            gap,
            state,
            {"as_of": AS_OF, "remaining_cost_eur": 1.0, "remaining_actions": 5, "remaining_gap_actions": 1},
        )
        self.assertEqual(model.calls, 0)
        self.assertEqual(result["cost_eur"], 0.0)
        self.assertEqual(result["limitation_kind"], "insufficient_evidence")
        self.assertEqual(result["provenance"]["derived_targets"], [])


class TestMetadataPublicationDate(unittest.TestCase):
    """Authoritative stamp living only in record metadata reaches model + verifier."""

    def _metadata_record(self):
        return {
            "evidence_id": "EV-META",
            "kind": "filing_excerpt",
            "text": ARR_TEXT,
            "company_id": "ADBE",
            "source_url": "https://example.test/EV-META.htm",
            "metadata": {"published_at": "2026-06-15", "currency": "USD"},
        }

    def test_metadata_stamp_is_primary_support_and_verifier_authority(self):
        record = self._metadata_record()
        self.assertEqual([row["evidence_id"] for row in primary_support_evidence([record], subject_id="ADBE", as_of="2027-02-01")], ["EV-META"])
        fact = _arr_fact(evidence_id="EV-META", source_document="https://example.test/EV-META.htm")
        valid, rejections = verify_driver_facts([fact], registry_rows=[record], subject_id="ADBE", as_of="2027-02-01")
        self.assertEqual(len(valid), 1, rejections)
        wrong_date = {**fact, "date": "2026-06-16"}
        valid, rejections = verify_driver_facts([wrong_date], registry_rows=[record], subject_id="ADBE", as_of="2027-02-01")
        self.assertEqual(valid, [])
        self.assertIn("date_mismatch_registry", rejections[0]["reasons"])

    def test_extractor_prompt_carries_metadata_published_at_and_currency(self):

        client = _StubAIClient(payload={"candidate_facts": [_arr_fact(evidence_id="EV-META", source_document="https://example.test/EV-META.htm")]})
        extractor = ai_disclosure_extractor(client, role="operating_driver_extraction", subject_id="ADBE")
        result = extractor(
            SimpleNamespace(stage="operating_drivers"),
            {"company_id": "ADBE"},
            [self._metadata_record()],
            {"as_of": "2027-02-01", "remaining_cost_eur": 1.0},
        )
        self.assertEqual(len(result["candidate_facts"]), 1)
        self.assertEqual(len(client.users), 1)
        self.assertIn('"published_at": "2026-06-15"', client.users[0])
        self.assertIn('"currency": "USD"', client.users[0])

    def test_offline_client_disables_result_cache_via_shared_wrapper(self):
        client = _StubAIClient(payload={"candidate_facts": []}, offline=True)
        extractor = ai_disclosure_extractor(client, role="guidance_extraction", subject_id="ADBE")
        result = extractor(
            SimpleNamespace(stage="guidance"),
            {"company_id": "ADBE"},
            [_revised_record()],
            {"as_of": AS_OF, "remaining_cost_eur": 1.0},
        )
        self.assertEqual(client.chat_calls, 1)
        self.assertIs(client.kwargs_history[0].get("use_result_cache"), False)
        self.assertIs(result["provenance"]["use_result_cache"], False)


if __name__ == "__main__":
    unittest.main()
