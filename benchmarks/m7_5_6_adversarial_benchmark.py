#!/usr/bin/env python3
"""Milestone 7.5.6 WP6 — independent evaluation of adversarial-review validation on the frozen benchmarks.

Verifies each fixture SHA-256 against its recorded labels file before any evaluation (fails closed
on tampering), runs the deterministic production validator
(:func:`invest.analysis.economic_validation.validate_adversarial_review`) on every frozen context,
and writes sanitized aggregate metrics to ``m7_5_6_adversarial_benchmark_results.json`` with separate
``training`` and ``holdout`` sections. The holdout section is populated only when
``tests/fixtures/m7_5_6_adversarial_holdout.json`` and
``benchmarks/m7_5_6_adversarial_holdout_labels.sha256`` are present; otherwise it reports
``available: false`` honestly.

This is an offline deterministic evaluation: it makes no network or AI calls and never modifies
the frozen labels/fixtures. Ground truth is ``expected.blocking_high_count`` and
``expected.challenge_labels`` per case. Metrics measure agreement with frozen materiality labels,
not real-world predictive accuracy.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "src"))

from invest.analysis.economic_validation import validate_adversarial_review  # noqa: E402
from invest.analysis.eligibility import assess_eligibility  # noqa: E402

DEFAULT_FIXTURE = _REPO_ROOT / "tests" / "fixtures" / "m7_5_6_adversarial_benchmark.json"
DEFAULT_LABELS = _REPO_ROOT / "benchmarks" / "m7_5_6_adversarial_benchmark_labels.sha256"
DEFAULT_HOLDOUT_FIXTURE = _REPO_ROOT / "tests" / "fixtures" / "m7_5_6_adversarial_holdout.json"
DEFAULT_HOLDOUT_LABELS = _REPO_ROOT / "benchmarks" / "m7_5_6_adversarial_holdout_labels.sha256"
DEFAULT_OUT = _REPO_ROOT / ".cache" / "benchmarks" / "m7_5_6_adversarial_benchmark_results.json"


def _clean_eligibility_inputs() -> dict:
    """Clean eligibility base analogous to tests/analysis/test_generic_analysis EligibilityTests._inputs()."""
    return {
        "evidence_count": 20,
        "research": {"business_model": {"classification": "software"}, "financial_position": {"facts": {"revenue": 100.0}}},
        "financial_data_quality": {
            "annual_filing": {"form": "10-K"},
            "interim_reconciliation": {"available": True, "source": "SEC companyfacts 10-Q bridge"},
            "annual_reconciliation": {"warnings": []},
        },
        "valuation": {"base_value_per_share": 100.0, "methods": [{"template_id": "consolidated_fcff_dcf"}]},
        "claims_bounds": {"point_estimate_refused": False, "claim_bounds_material": False},
        "economic_validation": {"revisions": []},
        "adversarial": {"material_challenges": []},
        "peers": {"baskets": {"core": {"adequate": True}}},
        "confidence": {"category_assessment": {"model_uncertainty": {"label": "medium"}, "financial_data_quality": {"label": "medium"}, "company_business_risk": {"label": "medium"}}},
        "stability": {"material_instability_detected": False, "primary_comparison": {"within_observed_range": True}},
        "provenance": {
            "actuals": {
                "revenue": 100.0,
                "operating_income": 20.0,
                "cash_and_equivalents": 10.0,
                "total_debt": 5.0,
                "diluted_shares": 10.0,
                "claim_statuses": {"cash_and_equivalents": "verified", "total_debt": "verified", "diluted_shares": "verified"},
            },
            "claims": {"bridge_conditional": False},
            "short_window_beta": False,
            "fx_ads_low_confidence": False,
            "newer_interim_filed": False,
        },
    }


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 6) if denominator else None


def _case_context(case: dict) -> tuple[dict, dict, dict, dict]:
    """Extract (context, adversarial, expected, forecast_ctx) tolerating training/holdout schema variants."""
    context = case.get("context") if isinstance(case.get("context"), dict) else {}
    adversarial = case.get("adversarial_review") or case.get("adversarial")
    if not isinstance(adversarial, dict):
        adversarial = {
            "verdict": case.get("verdict") or context.get("verdict"),
            "material_challenges": case.get("material_challenges") or [],
            "missing_evidence": case.get("missing_evidence") or [],
        }
    expected = case.get("expected") if isinstance(case.get("expected"), dict) else {}
    forecast_ctx: dict = {}
    forecast_warnings = context.get("forecast_warnings") or case.get("forecast_warnings")
    if isinstance(context.get("forecast"), dict) and context["forecast"].get("forecast_warnings"):
        forecast_warnings = forecast_warnings or context["forecast"].get("forecast_warnings")
    if isinstance(case.get("forecast"), dict) and case["forecast"].get("forecast_warnings"):
        forecast_warnings = forecast_warnings or case["forecast"].get("forecast_warnings")
    if forecast_warnings:
        forecast_ctx["forecast_warnings"] = forecast_warnings
    if isinstance(context.get("forecast"), dict) and context["forecast"].get("warnings"):
        forecast_ctx.setdefault("warnings", context["forecast"]["warnings"])
    missing_evidence = context.get("missing_evidence") or case.get("missing_evidence")
    if missing_evidence:
        forecast_ctx["missing_evidence"] = missing_evidence
    return context, adversarial, expected, forecast_ctx


def _label_blocking(label: dict) -> bool:
    for key in ("blocking_high", "expected_blocking", "blocking"):
        if key in label:
            return bool(label[key])
    return False


def _label_severity(label: dict):
    return label.get("expected_calibrated_severity") or label.get("expected_severity") or label.get("calibrated_severity")


def _label_category(label: dict):
    return label.get("expected_category") or label.get("category")


def _label_duplicate_of(label: dict):
    for key in ("duplicate_of_index", "expected_duplicate_of_index", "duplicate_of"):
        if key in label:
            return label[key]
    return None


def _predicted_category(row: dict, expected_category=None) -> str:
    if expected_category == "credible_unresolved":
        return "credible_unresolved" if row.get("credible_unresolved") else "validated_material"
    status = row.get("status")
    if status == "validated_material":
        return "validated_material"
    if status == "duplicate":
        return "duplicate"
    if status == "resolved":
        return "resolved"
    if status in {"unsupported", "missing_evidence_only"}:
        return "unsupported"
    return str(status or "unsupported")


def _normalized_expected_category(category):
    if category == "missing_evidence_only":
        return "unsupported"
    return category


def _expected_manual_review(expected: dict, labels: dict) -> bool:
    if int(expected.get("blocking_high_count") or 0) > 0:
        return True
    if expected.get("expected_manual_review") or expected.get("manual_review_required"):
        return True
    for label in labels.values():
        if label.get("expected_manual_review") or label.get("manual_review_required"):
            return True
        if _label_category(label) == "credible_unresolved":
            return True
    return False


def evaluate(fixture_path: Path, labels_path: Path, dataset: str = "training") -> dict:
    fixture_bytes = fixture_path.read_bytes()
    actual_sha = hashlib.sha256(fixture_bytes).hexdigest()
    expected_sha = labels_path.read_text(encoding="utf-8").split()[0].strip().lower()
    if actual_sha != expected_sha:
        raise SystemExit(f"fixture sha256 mismatch: actual {actual_sha} != recorded {expected_sha}; refusing to evaluate a tampered fixture")
    fixture = json.loads(fixture_bytes.decode("utf-8"))
    cases = fixture.get("cases") or []

    tp = fp = fn = tn = 0
    raw_severity_agree = validated_severity_agree = severity_total = 0
    unsupported_total = unsupported_correct = 0
    category_total = category_correct = 0
    duplicate_total = duplicate_correct = 0
    no_challenge_total = no_challenge_correct = 0
    case_count_exact = 0
    groups: dict[str, dict] = {}
    eligibility_summary = {
        "expected_blocking_cases": 0,
        "expected_blocking_correctly_blocked": 0,
        "expected_blocking_cases_with_validated_blocking_high": 0,
        "expected_blocking_cases_routed_to_manual_review": 0,
        "expected_nonblocking_cases": 0,
        "expected_nonblocking_correctly_unblocked": 0,
        "expected_manual_review_cases": 0,
        "expected_manual_review_correctly_routed": 0,
        "mismatch_case_ids": [],
    }

    for case in cases:
        case_id = str(case.get("case_id") or "")
        group = str(case.get("group") or "unknown")
        context, adversarial, expected, forecast_ctx = _case_context(case)
        label_rows = expected.get("challenge_labels") or expected.get("labels") or case.get("challenge_labels") or []
        labels = {int(row["challenge_index"]): row for row in label_rows if isinstance(row, dict) and "challenge_index" in row}

        evidence_records = context.get("evidence") or case.get("evidence") or []
        evidence_by_id = {record["evidence_id"]: record for record in evidence_records if isinstance(record, dict) and record.get("evidence_id")}
        actuals = dict(context.get("actuals") or case.get("actuals") or {})
        context_values = context.get("context_values") or case.get("context_values")
        if isinstance(context_values, dict):
            actuals.update(context_values)
        assumptions = context["assumptions"] if "assumptions" in context else case.get("assumptions")
        revalidation = context["revalidation"] if "revalidation" in context else case.get("revalidation")

        validation = validate_adversarial_review(
            adversarial,
            evidence_by_id=evidence_by_id,
            assumptions=assumptions,
            actuals=actuals or None,
            revalidation=revalidation,
            forecast=forecast_ctx or None,
        )
        rows = {int(row["challenge_index"]): row for row in validation["challenges"]}

        g = groups.setdefault(
            group,
            {"contexts": 0, "challenges": 0, "tp": 0, "fp": 0, "fn": 0, "tn": 0, "severity_agree_validated": 0, "severity_total": 0},
        )
        g["contexts"] += 1
        expected_blocking = int(expected.get("blocking_high_count") or 0)
        expected_validated_high = int(expected.get("validated_high_count", expected.get("validated_high", 0)) or 0)
        if validation["blocking_high_count"] == expected_blocking and validation["validated_high_count"] == expected_validated_high:
            case_count_exact += 1
        # No-challenge verdict agreement: zero-challenge contexts must preserve the expected verdict.
        raw_challenges = adversarial.get("material_challenges") if isinstance(adversarial.get("material_challenges"), list) else []
        if not raw_challenges:
            expected_verdict = expected.get("expected_verdict") or expected.get("verdict")
            if expected_verdict is None and validation.get("raw_verdict") in {"mostly_supported", "insufficient_evidence"}:
                expected_verdict = validation.get("raw_verdict")
            if expected_verdict is not None:
                no_challenge_total += 1
                if validation.get("verdict") == expected_verdict:
                    no_challenge_correct += 1
        for index, label in sorted(labels.items()):
            g["challenges"] += 1
            row = rows.get(index) or {}
            exp_blocking = _label_blocking(label)
            pred_blocking = bool(row.get("blocking"))
            if pred_blocking and exp_blocking:
                tp += 1
                g["tp"] += 1
            elif pred_blocking and not exp_blocking:
                fp += 1
                g["fp"] += 1
            elif not pred_blocking and exp_blocking:
                fn += 1
                g["fn"] += 1
            else:
                tn += 1
                g["tn"] += 1
            exp_severity = _label_severity(label)
            if exp_severity is not None:
                severity_total += 1
                g["severity_total"] += 1
                raw_sev = str((row.get("raw") or {}).get("severity") or "").lower()
                if raw_sev == exp_severity:
                    raw_severity_agree += 1
                if row.get("effective_severity") == exp_severity:
                    validated_severity_agree += 1
                    g["severity_agree_validated"] += 1
            exp_category = _normalized_expected_category(_label_category(label))
            if exp_category is not None:
                category_total += 1
                if _predicted_category(row, exp_category) == exp_category:
                    category_correct += 1
            exp_duplicate_of = _label_duplicate_of(label)
            if exp_category == "duplicate" or exp_duplicate_of is not None:
                duplicate_total += 1
                if exp_duplicate_of is not None:
                    if row.get("duplicate_of_index") == exp_duplicate_of:
                        duplicate_correct += 1
                elif row.get("status") == "duplicate":
                    duplicate_correct += 1
            if exp_category in {"unsupported", "duplicate", "resolved"}:
                unsupported_total += 1
                if not pred_blocking:
                    unsupported_correct += 1

        # Eligibility consequence on the clean base: genuine blocking highs must force manual
        # review and block allocation; non-blocking cases must not block on the clean base.
        # Credible-unresolved expectations likewise require manual-review routing.
        inputs = _clean_eligibility_inputs()
        inputs["adversarial"] = adversarial
        eligibility = assess_eligibility(
            **inputs,
            evidence_by_id=evidence_by_id,
            assumptions=assumptions,
            actuals=actuals or None,
            revalidation=revalidation,
            forecast=forecast_ctx or None,
        )
        allocation_eligible = bool(eligibility.get("eligible_for_valuation_driven_allocation"))
        manual_review = bool(eligibility.get("manual_review_required"))
        expected_manual = _expected_manual_review(expected, labels)
        if expected_manual:
            eligibility_summary["expected_manual_review_cases"] += 1
            if manual_review and not allocation_eligible:
                eligibility_summary["expected_manual_review_correctly_routed"] += 1
        if expected_blocking > 0:
            eligibility_summary["expected_blocking_cases"] += 1
            # "Blocked" requires an actual validated blocking high (aligned with per-challenge
            # predictions); manual-review routing without a blocking high is reported separately
            # so credible-unresolved downgrades cannot hide recall failures.
            validated_blocking_present = int(validation.get("blocking_high_count") or 0) > 0
            if validated_blocking_present:
                eligibility_summary["expected_blocking_cases_with_validated_blocking_high"] += 1
            if manual_review and not allocation_eligible:
                eligibility_summary["expected_blocking_cases_routed_to_manual_review"] += 1
            if validated_blocking_present and not allocation_eligible and manual_review:
                eligibility_summary["expected_blocking_correctly_blocked"] += 1
            else:
                eligibility_summary["mismatch_case_ids"].append(case_id)
        else:
            eligibility_summary["expected_nonblocking_cases"] += 1
            expected_unblocked = allocation_eligible and not manual_review
            if expected_manual:
                # Credible-unresolved non-blocking cases are expected to route to manual review,
                # so unblocked is the wrong expectation for them.
                expected_unblocked = manual_review and not allocation_eligible
            if expected_unblocked:
                eligibility_summary["expected_nonblocking_correctly_unblocked"] += 1
            else:
                eligibility_summary["mismatch_case_ids"].append(case_id)

    total = tp + fp + fn + tn
    for g in groups.values():
        g["severity_agreement_validated"] = _rate(g["severity_agree_validated"], g["severity_total"])
        del g["severity_agree_validated"]
        g["precision"] = _rate(g["tp"], g["tp"] + g["fp"])
        g["recall"] = _rate(g["tp"], g["tp"] + g["fn"])
    unsupported_rate = _rate(unsupported_correct, unsupported_total)
    return {
        "available": True,
        "dataset": dataset,
        "schema": "m7_5_6_adversarial_benchmark_results_v1",
        "fixture_sha256": actual_sha,
        "fixture_path": f"tests/fixtures/{fixture_path.name}",
        "validator_schema": "adversarial_review_validation_v1",
        "counts": {
            "contexts": len(cases),
            "challenge_occurrences": total,
            "expected_blocking_high_challenges": tp + fn,
            "predicted_blocking_high_challenges": tp + fp,
        },
        "confusion_matrix_blocking_high": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
        "metrics": {
            "precision": _rate(tp, tp + fp),
            "recall": _rate(tp, tp + fn),
            "false_positive_rate": _rate(fp, fp + tn),
            "false_negative_rate": _rate(fn, tp + fn),
            "accuracy": _rate(tp + tn, total),
            "case_blocking_count_exact_rate": _rate(case_count_exact, len(cases)),
            "category_accuracy": _rate(category_correct, category_total),
            "category_agreement_counts": {"correct": category_correct, "total": category_total},
            "duplicate_linkage_accuracy": _rate(duplicate_correct, duplicate_total),
            "duplicate_linkage_counts": {"correct": duplicate_correct, "total": duplicate_total},
            "severity_agreement_raw": _rate(raw_severity_agree, severity_total),
            "severity_agreement_validated": _rate(validated_severity_agree, severity_total),
            "severity_agreement_counts": {"raw_agree": raw_severity_agree, "validated_agree": validated_severity_agree, "total": severity_total},
            "no_challenge_verdict_agreement": _rate(no_challenge_correct, no_challenge_total),
            "no_challenge_verdict_counts": {"correct": no_challenge_correct, "total": no_challenge_total},
            "unsupported_objection_correctly_nonblocking_rate": unsupported_rate,
            "unsupported_objection_rate": unsupported_rate,
            "unsupported_objection_counts": {"correctly_nonblocking": unsupported_correct, "total": unsupported_total},
        },
        "per_group": dict(sorted(groups.items())),
        "eligibility_consequences": eligibility_summary,
        "limitations": (
            "Deterministic labelled regression/holdout benchmark on frozen contexts (recorded public-model excerpts plus synthetic "
            "negatives). Metrics measure agreement with the frozen materiality labels, not real-world predictive accuracy. "
            "Eligibility consequences use a clean synthetic eligibility base analogous to the existing unit-test inputs; "
            "they do not use private portfolio data and do not by themselves establish live AI challenge quality."
        ),
    }


def _holdout_section(fixture_path: Path, labels_path: Path) -> dict:
    if not fixture_path.exists() and not labels_path.exists():
        return {
            "available": False,
            "dataset": "holdout",
            "reason": "holdout fixture and labels not present at evaluation time",
            "fixture_path": f"tests/fixtures/{fixture_path.name}",
        }
    if not fixture_path.exists() or not labels_path.exists():
        return {
            "available": False,
            "dataset": "holdout",
            "reason": "holdout fixture/labels incomplete: one of the pair is missing",
            "fixture_path": f"tests/fixtures/{fixture_path.name}",
        }
    return evaluate(fixture_path, labels_path, dataset="holdout")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
    parser.add_argument("--labels", type=Path, default=DEFAULT_LABELS)
    parser.add_argument("--holdout-fixture", type=Path, default=DEFAULT_HOLDOUT_FIXTURE)
    parser.add_argument("--holdout-labels", type=Path, default=DEFAULT_HOLDOUT_LABELS)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    training = evaluate(args.fixture, args.labels, dataset="training")
    holdout = _holdout_section(args.holdout_fixture, args.holdout_labels)
    # Top-level legacy keys mirror the training section for backward compatibility; the
    # authoritative breakdown is the separate training/holdout sections.
    results = {**training, "training": training, "holdout": holdout}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {args.out} sha256={results['fixture_sha256']}")
    print("training:", json.dumps(results["metrics"], indent=2, sort_keys=True))
    if holdout.get("available"):
        print("holdout:", json.dumps(holdout["metrics"], indent=2, sort_keys=True))
    else:
        print(f"holdout: unavailable ({holdout.get('reason')})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
