"""Hermetic tests for frozen paired-issuer evaluation (docs/ai_optimization.md §2.3).

All invented numbers below are explicitly declared ``synthetic``. The one real-fixture test reads the
existing frozen NFLX report and asserts only extraction semantics (status-aware finding detection;
collected inventory is exposed separately and never manufactured into an accepted count), never
invented ground truth.
"""

from __future__ import annotations

import importlib.util
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from invest.dev.paired_eval import (
    PairedEvalError,
    build_live_comparison_hint,
    compare_paired,
    parse_labels,
    parse_run_artifact,
    percentile,
)

FROZEN_NFLX = Path(__file__).resolve().parents[2] / "fixtures" / "real" / "research" / "m7_2g1_nflx_deep.json"


def _labels(issuers=None, source="manual_review_of_filing_2026-12-20"):
    return parse_labels(
        {
            "schema": "paired_eval_labels_v1",
            "labels_source": source,
            "issuers": issuers
            if issuers is not None
            else {
                "AAA": [{"id": "AAA-MAT-001"}, {"id": "AAA-MAT-002", "match": ["RULE_X"]}],
                "BBB": [],
                "CCC": [{"id": "CCC-MAT-001"}],
                "DDD": [{"id": "DDD-MAT-001"}],
            },
        }
    )


def _manifest(runs, *, kind="synthetic", label="synthetic-demo", config=None):
    data = {"schema": "paired_eval_run_v1", "kind": kind, "label": label, "runs": runs}
    if config is not None:
        data["config"] = config
    return parse_run_artifact(data)


def _synthetic_sides():
    baseline = _manifest(
        [
            {
                "ticker": "AAA",
                "as_of": "2026-12-20",
                "runtime_seconds": 10.0,
                "cost_eur": 0.10,
                "ai_calls": 5,
                "accepted_evidence_count": 10,
                "collected_evidence_count": 12,
                "material_finding_ids": ["AAA-MAT-001"],
            },
            {"ticker": "BBB", "as_of": "2026-12-20", "runtime_seconds": 20.0, "cost_eur": 0.20, "ai_calls": 5, "accepted_evidence_count": 20, "collected_evidence_count": 25},
            {
                "ticker": "CCC",
                "as_of": "2026-12-20",
                "runtime_seconds": 30.0,
                "cost_eur": 0.30,
                "ai_calls": 5,
                "accepted_evidence_count": 30,
                "collected_evidence_count": 33,
                "material_finding_ids": ["CCC-MAT-001"],
            },
            {"ticker": "DDD", "as_of": "2026-12-20", "runtime_seconds": 40.0, "cost_eur": 0.40, "ai_calls": 5, "accepted_evidence_count": 40, "collected_evidence_count": 44},
        ],
        label="baseline-synthetic",
    )
    candidate = _manifest(
        [
            {
                "ticker": "AAA",
                "as_of": "2026-12-20",
                "runtime_seconds": 5.0,
                "cost_eur": 0.05,
                "ai_calls": 3,
                "accepted_evidence_count": 10,
                "collected_evidence_count": 12,
                "material_finding_ids": ["AAA-MAT-001", "RULE_X"],
            },
            {"ticker": "BBB", "as_of": "2026-12-20", "runtime_seconds": 10.0, "cost_eur": 0.10, "ai_calls": 3, "accepted_evidence_count": 20, "collected_evidence_count": 25},
            # CCC candidate: collected inventory (999) deliberately present, explicit accepted count deliberately absent.
            {"ticker": "CCC", "as_of": "2026-12-20", "runtime_seconds": 15.0, "cost_eur": 0.15, "ai_calls": 3, "collected_evidence_count": 999},
            {
                "ticker": "DDD",
                "as_of": "2026-12-20",
                "runtime_seconds": 20.0,
                "cost_eur": 0.20,
                "ai_calls": 3,
                "accepted_evidence_count": 40,
                "collected_evidence_count": 40,
                "material_finding_ids": ["DDD-MAT-001"],
            },
        ],
        label="candidate-synthetic",
    )
    return baseline, candidate


class PercentileTests(unittest.TestCase):
    def test_linear_interpolation_and_edges(self):
        self.assertIsNone(percentile([], 50))
        self.assertEqual(percentile([7.0], 50), 7.0)
        self.assertEqual(percentile([7.0], 95), 7.0)
        self.assertEqual(percentile([10.0, 20.0, 30.0, 40.0], 50), 25.0)
        self.assertAlmostEqual(percentile([10.0, 20.0, 30.0, 40.0], 95), 38.5)
        self.assertEqual(percentile([40.0, 10.0], 0), 10.0)
        with self.assertRaises(PairedEvalError):
            percentile([1.0], 101)


class PairedComparisonTests(unittest.TestCase):
    def test_synthetic_paired_metrics(self):
        baseline, candidate = _synthetic_sides()
        result = compare_paired(baseline, candidate, _labels())
        self.assertEqual(result["schema"], "paired_eval_result_v1")
        self.assertTrue(result["provenance"]["any_synthetic"])
        self.assertTrue(result["provenance"]["synthetic"])
        self.assertFalse(result["provenance"]["mixed_kinds"])
        self.assertEqual(result["paired_issuers"], ["AAA", "BBB", "CCC", "DDD"])
        runtime = result["aggregate"]["runtime_seconds"]
        self.assertEqual(runtime["baseline"]["p50"], 25.0)
        self.assertEqual(runtime["baseline"]["p95"], 38.5)
        self.assertEqual(runtime["candidate"]["p50"], 12.5)
        self.assertEqual(runtime["candidate"]["p95"], 19.25)
        self.assertEqual(runtime["delta_p50_candidate_minus_baseline"], -12.5)
        self.assertEqual(result["aggregate"]["cost_eur"]["baseline_total"], 1.0)
        self.assertEqual(result["aggregate"]["cost_eur"]["candidate_total"], 0.5)
        self.assertEqual(result["aggregate"]["cost_eur"]["delta_pct"], -50.0)
        self.assertEqual(result["aggregate"]["ai_calls"]["delta_candidate_minus_baseline"], -8)
        # CCC candidate lacks an explicit accepted count (but has 999 collected) -> accepted stays
        # partial and cost-per-accepted stays unavailable; inventory is never substituted.
        self.assertEqual(result["aggregate"]["accepted_evidence"]["candidate_total"], 70)
        self.assertEqual(result["aggregate"]["accepted_evidence"]["coverage"]["candidate_issuers"], 3)
        self.assertIsNone(result["aggregate"]["cost_per_accepted_item_eur"]["candidate"])
        self.assertEqual(result["aggregate"]["collected_evidence_inventory"]["baseline_total"], 114)
        self.assertEqual(result["aggregate"]["collected_evidence_inventory"]["candidate_total"], 1076)
        self.assertEqual(result["aggregate"]["collected_evidence_inventory"]["coverage"], {"baseline_issuers": 4, "candidate_issuers": 4, "paired_issuers": 4})
        self.assertTrue(any("never substituted" in warning for warning in result["warnings"]))
        material = result["aggregate"]["material_findings"]
        self.assertEqual(material["total_labels"], 4)
        self.assertEqual(material["baseline_detected_count"], 2)
        self.assertEqual(material["baseline_missed_count"], 2)
        self.assertEqual(material["candidate_detected_count"], 3)
        self.assertEqual(material["candidate_missed_count"], 1)
        self.assertEqual(material["baseline_recall"], 0.5)
        self.assertEqual(material["candidate_recall"], 0.75)
        # Candidate finds AAA-MAT-002 (via RULE_X matcher) and DDD-MAT-001 that baseline missed.
        self.assertEqual(
            material["candidate_improvements_vs_baseline"],
            [{"ticker": "AAA", "id": "AAA-MAT-002"}, {"ticker": "DDD", "id": "DDD-MAT-001"}],
        )
        # CCC-MAT-001 was found by baseline but missed by candidate: a diagnostic regression, while the
        # labels-relative missed count above is the ground-truth metric.
        self.assertEqual(material["candidate_regressions_vs_baseline"], [{"ticker": "CCC", "id": "CCC-MAT-001"}])
        self.assertTrue(any("synthetic" in warning for warning in result["warnings"]))

    def test_cost_per_accepted_when_coverage_complete(self):
        def side(runtime, cost, accepted, findings):
            return _manifest([{"ticker": "AAA", "runtime_seconds": runtime, "cost_eur": cost, "ai_calls": 1, "accepted_evidence_count": accepted, "material_finding_ids": findings}])

        labels = parse_labels({"schema": "paired_eval_labels_v1", "labels_source": "manual_review", "issuers": {"AAA": [{"id": "AAA-MAT-001"}]}})
        result = compare_paired(side(2.0, 0.20, 20, ["AAA-MAT-001"]), side(1.0, 0.10, 20, []), labels)
        self.assertEqual(result["aggregate"]["cost_per_accepted_item_eur"], {"baseline": 0.01, "candidate": 0.005, "delta_candidate_minus_baseline": -0.005})
        self.assertEqual(result["aggregate"]["material_findings"]["candidate_missed_count"], 1)

    def test_zero_accepted_never_divides(self):
        def side(cost, accepted):
            return _manifest([{"ticker": "AAA", "cost_eur": cost, "accepted_evidence_count": accepted}])

        labels = parse_labels({"schema": "paired_eval_labels_v1", "labels_source": "manual_review", "issuers": {"AAA": []}})
        result = compare_paired(side(0.5, 0), side(0.25, 0), labels)
        self.assertIsNone(result["aggregate"]["cost_per_accepted_item_eur"]["baseline"])
        self.assertIsNone(result["aggregate"]["material_findings"]["baseline_recall"])  # no labels -> undefined, not 1.0

    def test_missing_accepted_is_not_manufactured_from_inventory(self):
        # Both sides report collected inventory (one via the evidence_count alias) but no explicit
        # accepted count: accepted/cost-per-accepted must stay missing, inventory reported separately.
        baseline = _manifest([{"ticker": "AAA", "cost_eur": 0.20, "collected_evidence_count": 50}])
        candidate = _manifest([{"ticker": "AAA", "cost_eur": 0.10, "evidence_count": 60}])
        self.assertIsNone(baseline.runs[0].accepted_evidence_count)
        self.assertIsNone(candidate.runs[0].accepted_evidence_count)
        self.assertEqual(candidate.runs[0].collected_evidence_count, 60)
        labels = parse_labels({"schema": "paired_eval_labels_v1", "labels_source": "manual_review", "issuers": {"AAA": []}})
        result = compare_paired(baseline, candidate, labels)
        per_issuer = result["per_issuer"][0]
        self.assertIsNone(per_issuer["baseline"]["accepted_evidence_count"])
        self.assertIsNone(per_issuer["candidate"]["accepted_evidence_count"])
        self.assertEqual(per_issuer["baseline"]["collected_evidence_count"], 50)
        self.assertEqual(per_issuer["candidate"]["collected_evidence_count"], 60)
        accepted = result["aggregate"]["accepted_evidence"]
        self.assertIsNone(accepted["baseline_total"])
        self.assertIsNone(accepted["candidate_total"])
        self.assertEqual(accepted["coverage"], {"baseline_issuers": 0, "candidate_issuers": 0, "paired_issuers": 1})
        self.assertIn("never substituted", accepted["denominator_note"])
        self.assertEqual(result["aggregate"]["cost_per_accepted_item_eur"], {"baseline": None, "candidate": None, "delta_candidate_minus_baseline": None})
        self.assertEqual(result["aggregate"]["collected_evidence_inventory"]["baseline_total"], 50)
        self.assertEqual(result["aggregate"]["collected_evidence_inventory"]["candidate_total"], 60)
        self.assertTrue(any("never manufactured from collected inventory" in warning for warning in result["warnings"]))

    def test_unpaired_and_as_of_guards(self):
        baseline, candidate = _synthetic_sides()
        extra = _manifest([{"ticker": "EEE", "runtime_seconds": 1.0}])

        def _as_dicts(side, count=None):
            runs = []
            for run in list(side.runs)[:count]:
                entry = {
                    "ticker": run.ticker,
                    "runtime_seconds": run.runtime_seconds,
                    "cost_eur": run.cost_eur,
                    "ai_calls": run.ai_calls,
                    "accepted_evidence_count": run.accepted_evidence_count,
                    "collected_evidence_count": run.collected_evidence_count,
                    "material_finding_ids": sorted(run.finding_ids),
                }
                if run.as_of:
                    entry["as_of"] = run.as_of
                runs.append({k: v for k, v in entry.items() if v is not None})
            return runs

        with self.assertRaises(PairedEvalError):
            compare_paired(baseline, _manifest(_as_dicts(candidate, 3)), _labels())
        result = compare_paired(baseline, _manifest(_as_dicts(candidate, 3)), _labels(), allow_unpaired=True)
        self.assertEqual(result["unpaired"], {"baseline_only": ["DDD"], "candidate_only": []})
        self.assertEqual(result["paired_issuers"], ["AAA", "BBB", "CCC"])
        with self.assertRaises(PairedEvalError):
            compare_paired(baseline, extra, _labels(), allow_unpaired=True)
        shifted = _manifest([{"ticker": "AAA", "as_of": "2026-12-21"}])
        single_labels = parse_labels({"schema": "paired_eval_labels_v1", "labels_source": "manual_review", "issuers": {"AAA": []}})
        with self.assertRaises(PairedEvalError):
            compare_paired(_manifest([{"ticker": "AAA", "as_of": "2026-12-20"}]), shifted, single_labels)


class LabelsDisciplineTests(unittest.TestCase):
    def test_baseline_derived_labels_refused(self):
        for source in ("baseline", "Baseline findings", "derived_from_baseline"):
            with self.assertRaises(PairedEvalError, msg=source):
                _labels(source=source)

    def test_missing_label_entry_refused_but_empty_list_valid(self):
        baseline, candidate = _synthetic_sides()
        incomplete = parse_labels({"schema": "paired_eval_labels_v1", "labels_source": "manual_review", "issuers": {"AAA": [], "BBB": [], "CCC": []}})
        with self.assertRaises(PairedEvalError):
            compare_paired(baseline, candidate, incomplete)
        result = compare_paired(baseline, candidate, _labels(issuers={"AAA": [], "BBB": [], "CCC": [], "DDD": []}))
        self.assertEqual(result["aggregate"]["material_findings"]["total_labels"], 0)

    def test_duplicate_and_malformed_labels_refused(self):
        with self.assertRaises(PairedEvalError):
            _labels(issuers={"AAA": [{"id": "AAA-MAT-001"}, {"id": "aaa-mat-001"}]})
        with self.assertRaises(PairedEvalError):
            _labels(issuers={"AAA": [{"id": "bad id!"}]})
        with self.assertRaises(PairedEvalError):
            _labels(issuers={"AAA": [{"id": "AAA-MAT-001", "surprise": 1}]})
        with self.assertRaises(PairedEvalError):
            parse_labels({"schema": "paired_eval_labels_v1", "issuers": {"AAA": []}})


class KindAndValidationTests(unittest.TestCase):
    def test_kind_never_inferred_and_conflicts_refused(self):
        with self.assertRaises(PairedEvalError):
            parse_run_artifact({"schema": "paired_eval_run_v1", "runs": [{"ticker": "AAA"}]})
        with self.assertRaises(PairedEvalError):
            parse_run_artifact({"schema": "paired_eval_run_v1", "kind": "guessed", "runs": [{"ticker": "AAA"}]})
        with self.assertRaises(PairedEvalError):
            parse_run_artifact({"schema": "paired_eval_run_v1", "kind": "measured", "runs": [{"ticker": "AAA"}]}, kind="synthetic")
        with self.assertRaises(PairedEvalError):  # frozen report without explicit kind
            parse_run_artifact({"results": [{"ticker": "AAA", "evidence": []}]})

    def test_mixed_kinds_refused_unless_explicit(self):
        labels = _labels(issuers={"AAA": []})
        measured = _manifest([{"ticker": "AAA", "cost_eur": 0.1}], kind="measured")
        synthetic = _manifest([{"ticker": "AAA", "cost_eur": 0.1}], kind="synthetic")
        with self.assertRaises(PairedEvalError):
            compare_paired(measured, synthetic, labels)
        result = compare_paired(measured, synthetic, labels, allow_mixed_kinds=True)
        self.assertTrue(result["provenance"]["mixed_kinds"])
        self.assertTrue(result["provenance"]["any_synthetic"])
        self.assertFalse(result["provenance"]["synthetic"])

    def test_invalid_numbers_duplicates_and_unknown_fields_refused(self):
        bad_runs = [
            [{"ticker": "AAA", "cost_eur": -1.0}],
            [{"ticker": "AAA", "runtime_seconds": float("nan")}],
            [{"ticker": "AAA", "cost_eur": True}],
            [{"ticker": "AAA", "ai_calls": 1.5}],
            [{"ticker": "AAA"}, {"ticker": "aaa"}],
            [{"ticker": "AAA", "unknown_field": 1}],
            [{"cost_eur": 0.1}],
        ]
        for runs in bad_runs:
            with self.assertRaises(PairedEvalError, msg=str(runs)):
                _manifest(runs)
        with self.assertRaises(PairedEvalError):
            parse_run_artifact({"schema": "paired_eval_run_v1", "kind": "synthetic", "runs": [], "bogus": 1})
        # Aliases are accepted and agree; conflicting aliases are refused. evidence_count is
        # collected inventory, NOT an accepted alias; accepted_count is the explicit alias.
        side = _manifest([{"ticker": "AAA", "duration_seconds": 3.0, "runtime_seconds": 3.0, "estimated_cost_eur": 0.2, "calls": 2, "evidence_count": 4}])
        self.assertEqual(side.runs[0].runtime_seconds, 3.0)
        self.assertIsNone(side.runs[0].accepted_evidence_count)
        self.assertEqual(side.runs[0].collected_evidence_count, 4)
        accepted_alias = _manifest([{"ticker": "AAA", "accepted_count": 6, "collected_evidence_count": 9}])
        self.assertEqual(accepted_alias.runs[0].accepted_evidence_count, 6)
        self.assertEqual(accepted_alias.runs[0].collected_evidence_count, 9)
        with self.assertRaises(PairedEvalError):
            _manifest([{"ticker": "AAA", "duration_seconds": 3.0, "runtime_seconds": 4.0}])

    def test_routing_config_reuses_provider_validation(self):
        side = _manifest(
            [{"ticker": "AAA"}],
            kind="measured",
            config={"provider": "openai", "model": "gpt-6.1-sol", "reasoning_effort": "LOW", "task_routes": {"red_flags": {"model": "gpt-6.1-terra", "reasoning_effort": "low"}}},
        )
        self.assertEqual(side.config["provider"], "openai")
        self.assertEqual(side.config["model"], "gpt-6.1-sol")
        self.assertEqual(side.config["reasoning_effort"], "low")
        self.assertEqual(side.config["task_routes"], ["red_flags"])
        with self.assertRaises(PairedEvalError):
            _manifest([{"ticker": "AAA"}], kind="measured", config={"provider": "openai", "model": "not-a-model"})
        with self.assertRaises(PairedEvalError):
            _manifest([{"ticker": "AAA"}], kind="measured", config={"reasoning_effort": "turbo"})


class ReportExtractionTests(unittest.TestCase):
    def _report(self, results, **top):
        return parse_run_artifact({"results": results, **top}, kind="measured")

    def test_status_aware_findings_and_evidence_sources(self):
        side = self._report(
            [
                {
                    "ticker": "AAA",
                    "as_of": "2026-12-20",
                    "ai_usage": {"calls": 4, "estimated_cost_eur": 0.12},
                    "evidence": [{"evidence_id": "E1"}, {"evidence_id": "E2"}],
                    "red_flags": {
                        "findings": [
                            {"finding_id": "RF-CLEAR-1", "rule_id": "RULE_CLEAR", "status": "clear"},
                            {"finding_id": "RF-WARN-1", "rule_id": "RULE_WARN", "status": "warning"},
                            {"finding_id": "RF-SERIOUS-1", "rule_id": "RULE_SERIOUS", "status": "serious"},
                            {"finding_id": "RF-UNKNOWN-1", "rule_id": "RULE_UNKNOWN", "status": "unknown"},
                        ]
                    },
                }
            ]
        )
        run = side.runs[0]
        self.assertEqual(run.cost_eur, 0.12)
        self.assertEqual(run.ai_calls, 4)
        # No explicit accepted count in this report: len(evidence)=2 is collected inventory only.
        self.assertIsNone(run.accepted_evidence_count)
        self.assertEqual(run.collected_evidence_count, 2)
        self.assertIn("RULE_WARN", run.finding_ids)
        self.assertIn("RF-SERIOUS-1", run.finding_ids)
        self.assertNotIn("RULE_CLEAR", run.finding_ids)
        self.assertNotIn("RULE_UNKNOWN", run.finding_ids)
        self.assertIsNone(run.runtime_seconds)  # not recorded -> missing, never zero-filled

    def test_explicit_accepted_count_is_distinct_from_inventory(self):
        # Explicit traceable acceptance field wins as accepted; total_records/len(evidence) stay inventory.
        side = self._report(
            [
                {
                    "ticker": "AAA",
                    "evaluation": {"accepted_evidence_count": 7},
                    "evidence_summary": {"total_records": 99},
                    "evidence": [{"evidence_id": "E1"}, {"evidence_id": "E2"}],
                }
            ]
        )
        self.assertEqual(side.runs[0].accepted_evidence_count, 7)
        self.assertEqual(side.runs[0].collected_evidence_count, 99)
        # total_records alone (no explicit accepted field) manufactures nothing.
        inventory_only = self._report([{"ticker": "AAA", "evidence_summary": {"total_records": 99}, "evidence": [{}]}])
        self.assertIsNone(inventory_only.runs[0].accepted_evidence_count)
        self.assertEqual(inventory_only.runs[0].collected_evidence_count, 99)

    def test_explicit_material_ids_override_status(self):
        side = self._report([{"ticker": "AAA", "material_finding_ids": ["AAA-MAT-001"], "evidence": []}])
        self.assertEqual(side.runs[0].finding_ids, frozenset({"AAA-MAT-001"}))
        self.assertIsNone(side.runs[0].accepted_evidence_count)
        self.assertEqual(side.runs[0].collected_evidence_count, 0)

    def test_whole_run_totals_only_for_single_issuer_reports(self):
        single = self._report(
            [{"ticker": "AAA", "evidence": []}],
            ai_efficiency={"duration_seconds": 9.0, "estimated_cost_eur": 0.9, "calls": 7},
        )
        self.assertEqual((single.runs[0].runtime_seconds, single.runs[0].cost_eur, single.runs[0].ai_calls), (9.0, 0.9, 7))
        multi = self._report(
            [{"ticker": "AAA", "evidence": []}, {"ticker": "BBB", "evidence": []}],
            ai_efficiency={"duration_seconds": 9.0, "estimated_cost_eur": 0.9, "calls": 7},
        )
        for run in multi.runs:
            self.assertIsNone(run.runtime_seconds)
            self.assertIsNone(run.cost_eur)
            self.assertIsNone(run.ai_calls)

    @unittest.skipUnless(FROZEN_NFLX.exists(), "frozen NFLX report fixture not present")
    def test_real_frozen_nflx_extraction_is_status_aware(self):
        from invest.dev.paired_eval import load_run_artifact

        side = load_run_artifact(FROZEN_NFLX, kind="measured")
        self.assertEqual([run.ticker for run in side.runs], ["NFLX"])
        run = side.runs[0]
        # The frozen NFLX report records collected inventory (evidence_summary.total_records /
        # len(evidence)) but no explicit accepted count: accepted stays missing, never manufactured.
        self.assertIsNone(run.accepted_evidence_count)
        self.assertIsNotNone(run.collected_evidence_count)
        self.assertGreater(run.collected_evidence_count, 0)
        self.assertIsNotNone(run.ai_calls)
        self.assertGreater(run.ai_calls, 0)
        # ACC_ACCRUALS is a *clear* NFLX red-flag evaluation there, not a detected finding.
        self.assertNotIn("ACC_ACCRUALS", run.finding_ids)


class LiveHintTests(unittest.TestCase):
    def test_only_bounded_classification_role_is_default_suggested(self):
        bounded = build_live_comparison_hint("classification_analyst", report="frozen.json", budget_eur=0.05, model="gpt-6.1-sol")
        self.assertIn("eval-role classification_analyst", bounded["command"])
        self.assertIn("--live", bounded["command"])
        self.assertIn("--budget 0.05", bounded["command"])
        self.assertIn("--model gpt-6.1-sol", bounded["command"])
        self.assertTrue(bounded["bounded_extraction_or_classification"])
        self.assertTrue(bounded["default_suggested"])
        self.assertFalse(bounded["explicit_user_selected"])
        self.assertEqual(bounded["role_selection"], "bounded_classification_default")

        # A broad company-research role is formatted only as the user's explicit selection.
        explicit = build_live_comparison_hint("red_flags", report="frozen.json", budget_eur=0.05)
        self.assertIn("eval-role red_flags", explicit["command"])
        self.assertFalse(explicit["bounded_extraction_or_classification"])
        self.assertFalse(explicit["default_suggested"])
        self.assertTrue(explicit["explicit_user_selected"])
        self.assertEqual(explicit["role_selection"], "explicit_user_selected")
        self.assertIn("explicitly selected by the user", explicit["note"])

        # No explicit role at all -> no hint (compare_paired leaves live_comparison_hint as None).
        baseline = _manifest([{"ticker": "AAA", "cost_eur": 0.1}])
        result = compare_paired(baseline, baseline, parse_labels({"schema": "paired_eval_labels_v1", "labels_source": "manual_review", "issuers": {"AAA": []}}))
        self.assertIsNone(result["live_comparison_hint"])

        with self.assertRaises(PairedEvalError):
            build_live_comparison_hint("not_a_role")
        with self.assertRaises(PairedEvalError):
            build_live_comparison_hint("classification_analyst", budget_eur=0)


class DevCliTests(unittest.TestCase):
    def _load_dev_script(self):
        path = Path(__file__).resolve().parents[2] / "scripts" / "dev.py"
        spec = importlib.util.spec_from_file_location("invest_dev_script_paired", path)
        module = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        had_offline = "INVEST_OFFLINE" in os.environ
        previous_offline = os.environ.get("INVEST_OFFLINE", "")
        try:
            spec.loader.exec_module(module)
        finally:
            if had_offline:
                os.environ["INVEST_OFFLINE"] = previous_offline
            else:
                os.environ.pop("INVEST_OFFLINE", None)
        return module

    def test_eval_paired_cli_synthetic_and_error_paths(self):
        dev = self._load_dev_script()
        baseline, candidate = _synthetic_sides()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, side in (("base.json", baseline), ("cand.json", candidate)):
                payload = {
                    "schema": "paired_eval_run_v1",
                    "kind": side.kind,
                    "label": side.label,
                    "runs": [
                        {
                            "ticker": run.ticker,
                            "as_of": run.as_of,
                            "runtime_seconds": run.runtime_seconds,
                            "cost_eur": run.cost_eur,
                            "ai_calls": run.ai_calls,
                            "accepted_evidence_count": run.accepted_evidence_count,
                            "collected_evidence_count": run.collected_evidence_count,
                            "material_finding_ids": sorted(run.finding_ids),
                        }
                        for run in side.runs
                    ],
                }
                (root / name).write_text(json.dumps(payload), encoding="utf-8")
            (root / "labels.json").write_text(
                json.dumps(
                    {
                        "schema": "paired_eval_labels_v1",
                        "labels_source": "manual_review_of_filing_2026-12-20",
                        "issuers": {
                            "AAA": [{"id": "AAA-MAT-001"}, {"id": "AAA-MAT-002", "match": ["RULE_X"]}],
                            "BBB": [],
                            "CCC": [{"id": "CCC-MAT-001"}],
                            "DDD": [{"id": "DDD-MAT-001"}],
                        },
                    }
                ),
                encoding="utf-8",
            )
            out = StringIO()
            with redirect_stdout(out):
                rc = dev.main(
                    [
                        "eval-paired",
                        "--baseline",
                        str(root / "base.json"),
                        "--candidate",
                        str(root / "cand.json"),
                        "--labels",
                        str(root / "labels.json"),
                        "--live-role",
                        "classification_analyst",
                        "--live-report",
                        str(root / "cand.json"),
                    ]
                )
            self.assertEqual(rc, 0)
            payload = json.loads(out.getvalue())
            self.assertTrue(payload["provenance"]["synthetic"])
            self.assertEqual(payload["aggregate"]["runtime_seconds"]["baseline"]["p95"], 38.5)
            self.assertIn("eval-role classification_analyst", payload["live_comparison_hint"]["command"])
            self.assertTrue(payload["live_comparison_hint"]["default_suggested"])

            bad_labels = root / "bad_labels.json"
            bad_labels.write_text(json.dumps({"schema": "paired_eval_labels_v1", "labels_source": "baseline", "issuers": {"AAA": []}}), encoding="utf-8")
            out = StringIO()
            with redirect_stdout(out):
                rc = dev.main(["eval-paired", "--baseline", str(root / "base.json"), "--candidate", str(root / "cand.json"), "--labels", str(bad_labels)])
            self.assertEqual(rc, 2)
            self.assertIn("error", json.loads(out.getvalue()))


if __name__ == "__main__":
    unittest.main()
