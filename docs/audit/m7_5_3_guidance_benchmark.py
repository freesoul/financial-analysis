"""Milestone 7.5.3 WP8 — independent guidance precision/recall benchmark (offline, 0 AI)."""

from __future__ import annotations

import json
import math
from collections import Counter
from pathlib import Path

from invest.redflags.ledger import normalise_accounting_basis
from invest.redflags.promise_ledger import extract_commitments

ROOT = Path(__file__).resolve().parents[2]
LABELS = ROOT / "docs/audit/m7_5_3_guidance_benchmark_labels.json"
OUT_JSON = ROOT / "docs/audit/m7_5_3_guidance_benchmark.json"

METRIC_ALIASES = {
    "NII excluding Markets": "net_interest_income",
    "adjusted expense": "operating_expense",
    "Card Services net charge-off rate": "net_charge_off_rate",
    "same-store rent growth": "same_store_rent_growth",
    "AFFO/diluted share": "affo_per_share",
    "investment volume at 100%": "investment_volume",
}

PERCENT_METRICS = {
    "revenue_growth",
    "operating_income_growth",
    "operating_margin",
    "gross_margin",
    "tax_rate",
    "net_charge_off_rate",
    "same_store_rent_growth",
    "arr_growth",
}


def _expected_canonical(item: dict) -> dict:
    metric = item.get("metric")
    metric = METRIC_ALIASES.get(metric, metric)
    low, high = item.get("low"), item.get("high")
    if low is None and item.get("value") is not None:
        low = item.get("value")
    if high is None and item.get("value") is not None:
        high = item.get("value")
    unit = str(item.get("unit") or "").strip()
    low_u, high_u = map(float, (low, high))
    out_unit = unit
    if unit.lower() in {"percent", "%"}:
        low_u, high_u = low_u / 100.0, high_u / 100.0
        out_unit = "pct"
    elif "boe/day" in unit.lower():
        out_unit = "mboe/d"
    elif "billion" in unit.lower():
        low_u, high_u = low_u * 1000.0, high_u * 1000.0
        out_unit = "m"
    elif "million" in unit.lower():
        out_unit = "m"
    elif "per share" in unit.lower():
        out_unit = "usd"
    elif "gallon" in unit.lower():
        out_unit = "usd/gallon"
    return {
        "metric": metric,
        "period": item.get("period"),
        "low": low_u,
        "high": high_u,
        "unit": out_unit,
        "currency": item.get("currency"),
        "accounting_basis": normalise_accounting_basis(item.get("accounting_basis")) or "reported",
        "basis": item.get("basis") or "reported",
        "segment": item.get("segment"),
    }


def _predicted_canonical(commitment: dict) -> dict:
    original = commitment.get("original") or {}
    low = original.get("low")
    high = original.get("high")
    revisions = commitment.get("revisions") or []
    for revision in revisions:
        if revision.get("low") is not None:
            low = revision["low"]
        if revision.get("high") is not None:
            high = revision["high"]
    if low is None and high is not None:
        low = high
    if high is None and low is not None:
        high = low
    evidence = commitment.get("evidence") or []
    first_ev = evidence[0] if evidence else {}
    return {
        "metric": commitment.get("metric"),
        "period": commitment.get("period"),
        "low": low,
        "high": high,
        "unit": original.get("unit"),
        "currency": commitment.get("currency"),
        "accounting_basis": normalise_accounting_basis(commitment.get("accounting_basis")) or "reported",
        "basis": "fx_neutral" if str(commitment.get("basis")) == "fx_neutral" else "reported",
        "segment": commitment.get("segment"),
        "commitment_id": commitment.get("commitment_id"),
        "revision_cue": commitment.get("revision_cue") or original.get("revision_cue"),
        "change_type": commitment.get("change_type") or original.get("change_type"),
        "published": str(commitment.get("published") or first_ev.get("published_at") or "")[:10],
        "company_id": first_ev.get("company_id"),
        "source_excerpt": commitment.get("source_excerpt"),
    }


def _num_close(a, b, tol=1e-3) -> bool:
    if a is None or b is None:
        return False
    return math.isclose(float(a), float(b), rel_tol=tol, abs_tol=1e-6)


def _values_match(exp: dict, pred: dict) -> bool:
    # Accept one-sided direction where the expected target is the bound.
    if exp["low"] is not None and exp["high"] is not None and pred["low"] is not None and pred["high"] is not None:
        lo = min(exp["low"], exp["high"])
        hi = max(exp["low"], exp["high"])
        return _num_close(pred["low"], lo) and _num_close(pred["high"], hi)
    return _num_close(pred["low"], exp["low"]) or _num_close(pred["high"], exp["high"])


def _compare_example(example: dict, predictions: list[dict]) -> dict:
    expected = [_expected_canonical(item) for item in example.get("expected") or []]
    predicted = [_predicted_canonical(item) for item in predictions]
    exp_metrics = {item["metric"] for item in expected}
    Counter(item["metric"] for item in predicted)
    detection = {
        "expected_positive": bool(expected),
        "predicted_positive": bool(predicted),
    }
    item_rows = []
    used_pred = set()
    for exp in expected:
        candidates = [(index, pred) for index, pred in enumerate(predicted) if index not in used_pred and pred["metric"] == exp["metric"]]
        if not candidates:
            item_rows.append({"expected": exp, "matched": False, "metric_correct": False, "full_correct": False})
            continue
        # Prefer the closest values if several candidates share the metric.
        best_index, best = min(
            candidates,
            key=lambda pair: abs((pair[1]["low"] or 0.0) - (exp["low"] or 0.0)) + abs((pair[1]["high"] or 0.0) - (exp["high"] or 0.0)),
        )
        used_pred.add(best_index)
        metric_correct = True
        numerical = _values_match(exp, best)
        period_correct = str(best["period"]) == str(exp["period"])
        unit_correct = str(best["unit"] or "").lower() == str(exp["unit"] or "").lower()
        currency_correct = True
        if exp["unit"] == "m":
            currency_correct = str(best["currency"] or "").upper() == str(exp["currency"] or "").upper()
        basis_correct = best["accounting_basis"] == exp["accounting_basis"]
        fx_correct = (best["basis"] == "fx_neutral") == (exp["basis"] == "fx_neutral")
        segment_correct = True
        if exp["segment"]:
            segment_correct = str(best.get("segment") or "").lower() == str(exp["segment"]).lower()
        full_correct = all([metric_correct, numerical, period_correct, unit_correct, currency_correct, basis_correct, fx_correct, segment_correct])
        item_rows.append(
            {
                "expected": exp,
                "predicted": best,
                "matched": True,
                "metric_correct": metric_correct,
                "numerical_correct": numerical,
                "period_correct": period_correct,
                "unit_correct": unit_correct,
                "currency_correct": currency_correct,
                "accounting_basis_correct": basis_correct,
                "fx_basis_correct": fx_correct,
                "segment_correct": segment_correct,
                "full_correct": full_correct,
            }
        )
    false_positive_items = [pred for index, pred in enumerate(predicted) if index not in used_pred and (not expected or pred["metric"] not in exp_metrics)]
    # Issuer ownership: evidence company_id must equal the labelled issuer when present.
    ownership_ok = all((not pred["company_id"]) or str(pred["company_id"]).upper() == str(example["issuer"]).upper() for pred in predicted)
    return {
        **detection,
        "expected_items": len(expected),
        "predicted_items": len(predicted),
        "item_rows": item_rows,
        "false_positive_items": false_positive_items,
        "ownership_ok": ownership_ok,
        "predicted_metrics": [pred["metric"] for pred in predicted],
        "expected_metrics": sorted(exp_metrics),
    }


def _aggregate(records: list[dict]) -> dict:
    tp_examples = sum(1 for row in records if row["expected_positive"] and row["predicted_positive"])
    fn_examples = sum(1 for row in records if row["expected_positive"] and not row["predicted_positive"])
    fp_examples = sum(1 for row in records if not row["expected_positive"] and row["predicted_positive"])
    tn_examples = sum(1 for row in records if not row["expected_positive"] and not row["predicted_positive"])
    precision = tp_examples / (tp_examples + fp_examples) if (tp_examples + fp_examples) else None
    recall = tp_examples / (tp_examples + fn_examples) if (tp_examples + fn_examples) else None
    f1 = (2 * precision * recall / (precision + recall)) if precision is not None and recall is not None and (precision + recall) else None
    expected_items = sum(row["expected_items"] for row in records)
    matched_items = [item for row in records for item in row["item_rows"] if item["matched"]]
    full_correct = sum(1 for item in matched_items if item.get("full_correct"))
    numerical = sum(1 for item in matched_items if item.get("numerical_correct"))
    period = sum(1 for item in matched_items if item.get("period_correct"))
    unit = sum(1 for item in matched_items if item.get("unit_correct"))
    basis_den = sum(1 for item in matched_items if item.get("numerical_correct"))
    basis = sum(1 for item in matched_items if item.get("numerical_correct") and item.get("accounting_basis_correct"))
    fx = sum(1 for item in matched_items if item.get("numerical_correct") and item.get("fx_basis_correct"))
    predicted_items = sum(row["predicted_items"] for row in records)
    wrong_metric_predictions = sum(len(row["false_positive_items"]) for row in records)
    revision_records = [row for row in records if row.get("expected_revision_cue")]
    revision_correct = 0
    for row in revision_records:
        cues = {item.get("revision_cue") for item in row["predictions"] if item.get("revision_cue")}
        if row["expected_revision_cue"] in cues:
            revision_correct += 1
    leakage = sum(1 for row in records for item in row["predictions"] if item.get("published") and str(item["published"]) > str(row["as_of"])[:10])
    return {
        "examples": len(records),
        "positive_examples": sum(1 for row in records if row["expected_positive"]),
        "negative_examples": sum(1 for row in records if not row["expected_positive"]),
        "detection": {
            "true_positive_examples": tp_examples,
            "false_negative_examples": fn_examples,
            "false_positive_examples": fp_examples,
            "true_negative_examples": tn_examples,
            "precision": round(precision, 4) if precision is not None else None,
            "recall": round(recall, 4) if recall is not None else None,
            "f1": round(f1, 4) if f1 is not None else None,
        },
        "item_level": {
            "expected_commitment_items": expected_items,
            "predicted_commitment_items": predicted_items,
            "metric_matched_items": len(matched_items),
            "metric_precision": round((expected_items - sum(row["expected_items"] for row in records if not row["predicted_positive"])) / predicted_items, 4) if predicted_items else None,
            "metric_recall": round(len(matched_items) / expected_items, 4) if expected_items else None,
            "numerical_accuracy": round(numerical / len(matched_items), 4) if matched_items else None,
            "period_accuracy": round(period / len(matched_items), 4) if matched_items else None,
            "unit_accuracy": round(unit / len(matched_items), 4) if matched_items else None,
            "accounting_basis_accuracy": round(basis / basis_den, 4) if basis_den else None,
            "fx_basis_accuracy": round(fx / basis_den, 4) if basis_den else None,
            "full_interpretation_accuracy": round(full_correct / expected_items, 4) if expected_items else None,
            "false_positive_items": wrong_metric_predictions,
            "numerators": {
                "full_correct": full_correct,
                "numerical_correct": numerical,
                "period_correct": period,
                "unit_correct": unit,
                "accounting_basis_correct": basis,
                "accounting_basis_denominator": basis_den,
                "fx_basis_correct": fx,
            },
        },
        "issuer_ownership_accuracy": round(sum(1 for row in records if row["ownership_ok"]) / len(records), 4) if records else None,
        "revision_classification": {
            "labelled_examples": len(revision_records),
            "correct": revision_correct,
            "accuracy": round(revision_correct / len(revision_records), 4) if revision_records else None,
        },
        "future_information_leakage": leakage,
    }


def main() -> int:
    labels = json.loads(LABELS.read_text(encoding="utf-8"))
    items = labels["items"]
    records = []
    failures = []
    for example in items:
        as_of = "2027-06-30"
        disclosure = {
            "text": example["text"],
            "published": example["published"],
            "source_url": example["source_url"],
            "evidence_id": f"GB-{example['id']}",
            "kind": "earnings_release",
            "company_id": example["issuer"],
        }
        commitments = extract_commitments([disclosure], metrics_series={}, as_of=as_of, currency="USD" if example["issuer"] not in {"SAP", "ASML"} else "EUR")
        comparison = _compare_example(example, commitments)
        comparison.update(
            {
                "id": example["id"],
                "issuer": example["issuer"],
                "split": example["split"],
                "category": example["category"],
                "published": example["published"],
                "as_of": as_of,
                "expected_revision_cue": example.get("expected_revision_cue"),
                "predictions": [_predicted_canonical(item) for item in commitments],
                "text": example["text"],
            }
        )
        records.append(comparison)
        failed_items = [item["expected"] for item in comparison["item_rows"] if not item.get("full_correct")]
        if (comparison["expected_positive"] and not comparison["predicted_positive"]) or failed_items or (not comparison["expected_positive"] and comparison["predicted_positive"]):
            failures.append(
                {
                    "id": example["id"],
                    "issuer": example["issuer"],
                    "split": example["split"],
                    "category": example["category"],
                    "expected_metrics": comparison["expected_metrics"],
                    "predicted_metrics": comparison["predicted_metrics"],
                    "failed_items": failed_items,
                    "predicted": comparison["predictions"],
                    "text": example["text"],
                }
            )
    # Future-information leakage probe: a document published after the as-of date must be ignored.
    probe = next(item for item in items if item["expected"])
    future_disclosures = [
        {
            "text": probe["text"],
            "published": "2027-01-15",
            "source_url": probe["source_url"],
            "evidence_id": "GB-FUTURE",
            "kind": "earnings_release",
            "company_id": probe["issuer"],
        }
    ]
    future_commitments = extract_commitments(future_disclosures, metrics_series={}, as_of="2026-12-31", currency="USD")
    overall = _aggregate(records)
    heldout = _aggregate([row for row in records if row["split"] == "heldout"])
    dev = _aggregate([row for row in records if row["split"] == "dev"])
    payload = {
        "schema": "m7_5_3_guidance_benchmark_v1",
        "dataset": str(LABELS.relative_to(ROOT)),
        "execution_mode": "VALIDATE",
        "ai_calls": 0,
        "ai_cost_eur": 0.0,
        "labels_origin": "Independently authored from primary source documents; parser output not used as ground truth.",
        "issuers": sorted({item["issuer"] for item in items}),
        "categories": dict(Counter(item["category"] for item in items)),
        "overall": overall,
        "dev": dev,
        "heldout": heldout,
        "future_information_leakage_probe": {
            "as_of": "2026-12-31",
            "document_published": "2027-01-15",
            "commitments_returned": len(future_commitments),
            "leakage_detected": bool(future_commitments),
        },
        "acceptance_targets": {
            "precision_target": 0.95,
            "recall_target": 0.90,
            "precision_met": (overall["detection"]["precision"] or 0.0) >= 0.95,
            "recall_met": (overall["detection"]["recall"] or 0.0) >= 0.90,
        },
        "failed_examples": failures,
        "item_results": [
            {
                "id": row["id"],
                "issuer": row["issuer"],
                "split": row["split"],
                "category": row["category"],
                "expected_positive": row["expected_positive"],
                "predicted_positive": row["predicted_positive"],
                "expected_metrics": row["expected_metrics"],
                "predicted_metrics": row["predicted_metrics"],
                "item_rows": [
                    {
                        "expected": item["expected"],
                        "matched": item["matched"],
                        "numerical_correct": item.get("numerical_correct"),
                        "period_correct": item.get("period_correct"),
                        "unit_correct": item.get("unit_correct"),
                        "accounting_basis_correct": item.get("accounting_basis_correct"),
                        "fx_basis_correct": item.get("fx_basis_correct"),
                        "full_correct": item.get("full_correct"),
                        "predicted": item.get("predicted"),
                    }
                    for item in row["item_rows"]
                ],
            }
            for row in records
        ],
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"overall": overall, "heldout": heldout, "failures": len(failures), "probe": payload["future_information_leakage_probe"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
