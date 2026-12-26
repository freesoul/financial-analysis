# ruff: noqa: E501
"""Milestone 7.5.3.1 WP7 — full-document guidance extraction benchmark (frozen independent labels)."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from invest.redflags.ledger import normalise_accounting_basis  # noqa: E402
from invest.redflags.promise_ledger import extract_commitments, extract_earnings_guidance  # noqa: E402

LABELS = ROOT / "docs/audit/m7_5_3_1_full_document_guidance_labels.json"
OUT = ROOT / "docs/audit/m7_5_3_1_guidance_benchmark.json"

METRIC_FAMILIES = {
    "eps": {"eps", "eps_diluted", "net_income_per_share"},
    "net_income_per_share": {"eps", "net_income_per_share", "eps_diluted"},
    "subscription_revenue": {"subscription_revenue", "segment_revenue", "revenue"},
    "revenue": {"revenue"},
    "revenue_growth": {"revenue_growth"},
    "arr_growth": {"arr_growth", "arr"},
    "operating_margin": {"operating_margin"},
    "gross_margin": {"gross_margin"},
    "operating_income": {"operating_income", "operating_profit"},
    "tax_rate": {"tax_rate"},
    "diluted_share_count": {"diluted_share_count", "share_count"},
    "fcf": {"fcf", "free_cash_flow"},
    "cloud_revenue": {"cloud_revenue"},
    "cloud_and_software_revenue": {"cloud_and_software_revenue"},
    "cloud_revenue_growth": {"cloud_revenue_growth"},
    "cloud_and_software_revenue_growth": {"cloud_and_software_revenue_growth"},
    "operating_income_growth": {"operating_income_growth"},
    "affo_per_share": {"affo_per_share"},
    "same_store_rent_growth": {"same_store_rent_growth", "same_store_growth"},
    "occupancy": {"occupancy"},
    "cash_ga_to_gross_asset_value": {"cash_ga_to_gross_asset_value", "cash_ga_ratio"},
    "property_expenses_to_revenue": {"property_expenses_to_revenue", "property_expense_ratio"},
    "income_tax_expense": {"income_tax_expense"},
    "investment_volume": {"investment_volume"},
    "lease_termination_income": {"lease_termination_income"},
    "gross_leverage": {"gross_leverage", "leverage", "net_leverage"},
    "fuel_price": {"fuel_price"},
}

METRIC_ALIASES = {
    "ebit": "operating_income",
    "operating_profit": "operating_income",
    "free_cash_flow": "fcf",
    "share_count": "diluted_share_count",
    "eps_diluted": "eps",
    "same_store_growth": "same_store_rent_growth",
    "cash_ga_ratio": "cash_ga_to_gross_asset_value",
    "property_expense_ratio": "property_expenses_to_revenue",
}


def _expected_canonical(item: dict) -> dict:
    metric = item.get("metric")
    low, high = item.get("low"), item.get("high")
    if low is None and item.get("value") is not None:
        low = high = item.get("value")
    if high is None:
        high = low
    unit = str(item.get("unit") or "").strip()
    low_v, high_v = float(low), float(high)
    out_unit = unit
    if unit.lower() in {"percent", "%"}:
        low_v, high_v, out_unit = low_v / 100.0, high_v / 100.0, "pct"
    elif "basis point" in unit.lower():
        low_v, high_v, out_unit = low_v / 10000.0, high_v / 10000.0, "pct"
    elif "billion" in unit.lower():
        low_v, high_v, out_unit = low_v * 1000.0, high_v * 1000.0, "m"
    elif "million" in unit.lower():
        out_unit = "m"
    elif "per share" in unit.lower():
        out_unit = "usd"
    elif "gallon" in unit.lower():
        out_unit = "usd/gal"
    elif "ratio" in unit.lower():
        out_unit = "ratio"
    elif unit.lower() in {"shares millions", "millions"}:
        out_unit = "m"
    metric_currency = None if metric in {"diluted_share_count", "share_count"} else item.get("currency")
    return {
        **item,
        "metric": metric,
        "low": low_v,
        "high": high_v,
        "unit": out_unit,
        "currency": metric_currency,
        "accounting_basis_norm": normalise_accounting_basis(item.get("accounting_basis")) or "reported",
        "basis_norm": "fx_neutral" if str(item.get("basis") or "").lower() in {"fx_neutral", "constant_currency", "constant currency"} else "reported",
    }


def _predicted_canonical(commitment: dict) -> dict:
    original = commitment.get("original") or {}
    low, high = original.get("low"), original.get("high")
    for revision in commitment.get("revisions") or []:
        if revision.get("low") is not None:
            low = revision["low"]
        if revision.get("high") is not None:
            high = revision["high"]
    if low is None and high is not None:
        low = high
    if high is None and low is not None:
        high = low
    return {
        "metric": commitment.get("metric"),
        "period": commitment.get("period"),
        "low": low,
        "high": high,
        "unit": original.get("unit") or commitment.get("unit"),
        "currency": commitment.get("currency"),
        "accounting_basis_norm": normalise_accounting_basis(commitment.get("accounting_basis")) or "reported",
        "basis_norm": "fx_neutral" if str(commitment.get("basis") or "").lower() == "fx_neutral" else "reported",
        "change_type": commitment.get("change_type"),
        "source_excerpt": (commitment.get("source_excerpt") or "")[:240],
        "commitment_id": commitment.get("commitment_id"),
    }


def _metric_matches(expected_metric: str, predicted_metric: str | None) -> bool:
    if not predicted_metric:
        return False
    expected_alias = METRIC_ALIASES.get(expected_metric, expected_metric)
    predicted_alias = METRIC_ALIASES.get(predicted_metric, predicted_metric)
    return predicted_alias in METRIC_FAMILIES.get(expected_metric, {expected_metric, expected_alias}) or predicted_metric == expected_metric


def _num_close(a, b, tol=0.01) -> bool:
    if a is None or b is None:
        return False
    return math.isclose(float(a), float(b), rel_tol=tol, abs_tol=0.01)


def _values_match(exp: dict, pred: dict) -> bool:
    if exp["low"] is None or exp["high"] is None:
        return False
    if _num_close(exp["low"], exp["high"]):
        # Threshold/approximate single-value targets (e.g. occupancy "Above 98.5%") may be
        # represented as a one-sided bound; the stated threshold still matches.
        for value in (pred.get("low"), pred.get("high")):
            if value is not None and _num_close(value, exp["low"]):
                return True
    if pred["low"] is None or pred["high"] is None:
        return False
    lo, hi = sorted((float(exp["low"]), float(exp["high"])))
    plo, phi = sorted((float(pred["low"]), float(pred["high"])))
    return _num_close(plo, lo) and _num_close(phi, hi)


def _unit_matches(exp_unit: str, pred_unit: str | None) -> bool:
    if not pred_unit:
        return False
    exp = str(exp_unit or "").lower()
    pred = str(pred_unit or "").lower()
    if exp in {"m", "millions", "million"}:
        return pred in {"m", "millions", "million", "usd_m", "eur_m"}
    if exp in {"usd", "usd_per_share", "per_share"}:
        return pred in {"usd", "usd_per_share", "per_share"}
    if exp in {"pct", "%", "fraction"}:
        return pred in {"pct", "%", "fraction", "bps"}
    if exp == "usd/gal":
        return pred in {"usd/gallon", "usd/gal", "usd_per_gallon"}
    if exp == "ratio":
        return pred in {"ratio", "x", "times", "multiple"}
    return exp == pred


def _accounting_basis_matches(exp: dict, pred: dict) -> bool:
    expected = exp["accounting_basis_norm"]
    actual = pred["accounting_basis_norm"]
    if expected == "reported":
        return actual in {"reported", "gaap", "ifrs"}
    if expected in {"gaap", "ifrs"}:
        return actual in {expected, "reported"}
    return actual == expected


def _basis_matches(exp: dict, pred: dict) -> bool:
    return exp["basis_norm"] == pred["basis_norm"] or (exp["basis_norm"] == "reported" and pred["basis_norm"] == "reported")


def _pair(expected: list[dict], predicted: list[dict], *, require_period: bool, require_values: bool) -> tuple[list[tuple[dict, dict]], list[dict], list[dict]]:
    used: set[int] = set()
    pairs = []
    for exp in expected:
        candidates = []
        for index, pred in enumerate(predicted):
            if index in used or not _metric_matches(exp["metric"], pred.get("metric")):
                continue
            if require_period and str(pred.get("period")) != str(exp["period"]):
                continue
            if require_values and not _values_match(exp, pred):
                continue
            score = 0
            score += 0 if str(pred.get("period")) == str(exp["period"]) else 10
            score += 0 if _values_match(exp, pred) else 5
            score += 0 if _accounting_basis_matches(exp, pred) else 2
            score += 0 if _unit_matches(exp["unit"], pred.get("unit")) else 1
            candidates.append((score, index, pred))
        if candidates:
            candidates.sort(key=lambda row: (row[0], str(row[2].get("metric"))))
            _, idx, pred = candidates[0]
            used.add(idx)
            pairs.append((exp, pred))
    unmatched_pred = [pred for index, pred in enumerate(predicted) if index not in used]
    unmatched_exp = [exp for exp in expected if not any(exp is pair[0] for pair in pairs)]
    return pairs, unmatched_exp, unmatched_pred


def _doc_metrics(label_doc: dict, predicted: list[dict]) -> dict:
    expected = [_expected_canonical(item) for item in label_doc.get("expected_commitments") or []]
    derived_duplicates = [_expected_canonical(item) for item in label_doc.get("derived_duplicate_expressions") or []]
    # 1) Detection matching: metric family only.
    det_pairs, det_fn, det_unmatched = _pair(expected, predicted, require_period=False, require_values=False)
    # 2) Commitment-level matching: metric family + period.
    comm_pairs, comm_fn, _comm_unmatched = _pair(expected, predicted, require_period=True, require_values=False)
    # 3) Fully correct matching: metric + period + values + unit + currency + basis + accounting basis.
    _full_pairs, _full_fn, _full_unmatched = _pair(expected, predicted, require_period=True, require_values=True)
    # Classify unmatched predictions as duplicates vs false positives.
    duplicates = []
    false_positives = []
    for pred in det_unmatched:
        is_dup = False
        for derivative in derived_duplicates:
            if _metric_matches(derivative["metric"], pred.get("metric")) and str(pred.get("period")) == str(derivative["period"]):
                is_dup = True
                break
        if not is_dup:
            for exp in expected:
                if _metric_matches(exp["metric"], pred.get("metric")) and str(pred.get("period")) == str(exp["period"]):
                    is_dup = True
                    break
        if is_dup:
            duplicates.append(pred)
        else:
            false_positives.append(pred)
    rows = []
    for exp, pred in comm_pairs:
        rows.append(
            {
                "expected_metric": exp["metric"],
                "expected_period": exp["period"],
                "predicted_metric": pred.get("metric"),
                "predicted_period": pred.get("period"),
                "numeric_correct": _values_match(exp, pred),
                "period_correct": str(pred.get("period")) == str(exp["period"]),
                "unit_correct": _unit_matches(exp["unit"], pred.get("unit")),
                "currency_correct": (str(pred.get("currency") or "").upper() == str(exp.get("currency") or "").upper()) if exp["unit"] in {"m", "usd"} else True,
                "accounting_basis_correct": _accounting_basis_matches(exp, pred),
                "basis_correct": _basis_matches(exp, pred),
            }
        )
    full_rows = []
    for exp, pred in comm_pairs:
        full_rows.append(
            {
                "expected": {k: exp.get(k) for k in ("metric", "period", "low", "high", "unit", "currency", "accounting_basis", "basis")},
                "predicted": pred,
                "numeric_correct": _values_match(exp, pred),
                "period_correct": str(pred.get("period")) == str(exp["period"]),
                "unit_correct": _unit_matches(exp["unit"], pred.get("unit")),
                "currency_correct": (str(pred.get("currency") or "").upper() == str(exp.get("currency") or "").upper()) if exp["unit"] in {"m", "usd"} else True,
                "accounting_basis_correct": _accounting_basis_matches(exp, pred),
                "basis_correct": _basis_matches(exp, pred),
                "fully_correct": bool(
                    str(pred.get("period")) == str(exp["period"])
                    and _values_match(exp, pred)
                    and _unit_matches(exp["unit"], pred.get("unit"))
                    and (str(pred.get("currency") or "").upper() == str(exp.get("currency") or "").upper() if exp["unit"] in {"m", "usd"} else True)
                    and _accounting_basis_matches(exp, pred)
                    and _basis_matches(exp, pred)
                ),
            }
        )
    return {
        "expected_commitment_count": len(expected),
        "predicted_commitment_count": len(predicted),
        "detection": {
            "true_positives": len(det_pairs),
            "false_negatives": len(det_fn),
            "false_positives": len(false_positives),
            "duplicates": len(duplicates),
        },
        "commitment_level": {
            "true_positives": len(comm_pairs),
            "false_negatives": len(comm_fn),
            "false_positives": len(false_positives),
            "duplicates": len(duplicates),
        },
        "fully_correct": {
            "true_positives": sum(1 for row in full_rows if row["fully_correct"]),
            "false_negatives": len(expected) - sum(1 for row in full_rows if row["fully_correct"]),
        },
        "numeric_accuracy": {
            "correct": sum(1 for row in full_rows if row["numeric_correct"]),
            "denominator": len(full_rows),
        },
        "currency_unit_accuracy": {
            "unit_correct": sum(1 for row in full_rows if row["unit_correct"]),
            "currency_correct": sum(1 for row in full_rows if row["currency_correct"]),
            "denominator": len(full_rows),
        },
        "fiscal_period_accuracy": {
            "correct": sum(1 for row in full_rows if row["period_correct"]),
            "denominator": len(full_rows),
        },
        "accounting_basis_accuracy": {
            "correct": sum(1 for row in full_rows if row["accounting_basis_correct"]),
            "denominator": len(full_rows),
        },
        "fx_basis_accuracy": {
            "correct": sum(1 for row in full_rows if row["basis_correct"]),
            "denominator": len(full_rows),
        },
        "false_positive_items": false_positives,
        "duplicate_prediction_items": duplicates,
        "false_negative_items": [{"expected": {k: item.get(k) for k in ("metric", "period", "low", "high", "unit", "currency", "accounting_basis", "basis", "segment")}} for item in det_fn],
        "matched_items": full_rows,
        "duplicates_within_expected": len(duplicates),
    }


def _aggregate(docs: list[dict]) -> dict:
    def total(path_fn):
        return sum(path_fn(doc["metrics"]) for doc in docs)

    exp = total(lambda m: m["expected_commitment_count"])
    pred = total(lambda m: m["predicted_commitment_count"])
    det_tp = total(lambda m: m["detection"]["true_positives"])
    det_fn = total(lambda m: m["detection"]["false_negatives"])
    det_fp = total(lambda m: m["detection"]["false_positives"])
    det_dup = total(lambda m: m["detection"]["duplicates"])
    comm_tp = total(lambda m: m["commitment_level"]["true_positives"])
    comm_fn = total(lambda m: m["commitment_level"]["false_negatives"])
    comm_fp = total(lambda m: m["commitment_level"]["false_positives"])
    comm_dup = total(lambda m: m["commitment_level"]["duplicates"])
    full_tp = total(lambda m: m["fully_correct"]["true_positives"])
    full_fn = total(lambda m: m["fully_correct"]["false_negatives"])
    numeric_corr = total(lambda m: m["numeric_accuracy"]["correct"])
    numeric_den = total(lambda m: m["numeric_accuracy"]["denominator"])
    unit_corr = total(lambda m: m["currency_unit_accuracy"]["unit_correct"])
    curr_corr = total(lambda m: m["currency_unit_accuracy"]["currency_correct"])
    period_corr = total(lambda m: m["fiscal_period_accuracy"]["correct"])
    basis_corr = total(lambda m: m["accounting_basis_accuracy"]["correct"])
    fx_corr = total(lambda m: m["fx_basis_accuracy"]["correct"])
    per_doc = [
        {
            "id": doc["id"],
            "ticker": doc["ticker"],
            "title": doc["title"],
            "expected": doc["metrics"]["expected_commitment_count"],
            "predicted": doc["metrics"]["predicted_commitment_count"],
            "false_positives": len(doc["metrics"]["false_positive_items"]),
            "false_negatives": len(doc["metrics"]["false_negative_items"]),
            "duplicates": len(doc["metrics"]["duplicate_prediction_items"]),
            "fully_correct": doc["metrics"]["fully_correct"]["true_positives"],
        }
        for doc in docs
    ]
    return {
        "documents": len(docs),
        "issuers": len({doc["ticker"] for doc in docs}),
        "foreign_issuers": sorted({doc["ticker"] for doc in docs if doc["ticker"] in {"ASML", "SAP", "TSM"}}),
        "documents_without_guidance": [doc["ticker"] for doc in docs if doc["metrics"]["expected_commitment_count"] == 0],
        "expected_commitments": exp,
        "predicted_commitments": pred,
        "detection": {
            "precision": round(det_tp / (det_tp + det_fp), 4) if (det_tp + det_fp) else None,
            "recall": round(det_tp / (det_tp + det_fn), 4) if (det_tp + det_fn) else None,
            "true_positives": det_tp,
            "false_positives": det_fp,
            "false_negatives": det_fn,
            "duplicates": det_dup,
            "precision_including_duplicates": round(det_tp / (det_tp + det_fp + det_dup), 4) if (det_tp + det_fp + det_dup) else None,
        },
        "commitment_level": {
            "precision": round(comm_tp / (comm_tp + comm_fp + comm_dup), 4) if (comm_tp + comm_fp + comm_dup) else None,
            "recall": round(comm_tp / (comm_tp + comm_fn), 4) if (comm_tp + comm_fn) else None,
            "true_positives": comm_tp,
            "false_positives": comm_fp,
            "false_negatives": comm_fn,
            "duplicates": comm_dup,
            "precision_excluding_duplicates": round(comm_tp / (comm_tp + comm_fp), 4) if (comm_tp + comm_fp) else None,
        },
        "fully_correct": {
            "precision": round(full_tp / pred, 4) if pred else None,
            "recall": round(full_tp / exp, 4) if exp else None,
            "true_positives": full_tp,
            "false_negatives": full_fn,
        },
        "numeric_accuracy": round(numeric_corr / numeric_den, 4) if numeric_den else None,
        "unit_accuracy": round(unit_corr / numeric_den, 4) if numeric_den else None,
        "currency_accuracy": round(curr_corr / numeric_den, 4) if numeric_den else None,
        "fiscal_period_accuracy": round(period_corr / numeric_den, 4) if numeric_den else None,
        "accounting_basis_accuracy": round(basis_corr / numeric_den, 4) if numeric_den else None,
        "fx_basis_accuracy": round(fx_corr / numeric_den, 4) if numeric_den else None,
        "duplicate_predictions": comm_dup,
        "false_positives_per_document": per_doc,
        "false_negatives_total": comm_fn,
    }


def main() -> int:
    labels = json.loads(LABELS.read_text(encoding="utf-8"))
    index = {}
    for ticker in sorted({doc["ticker"] for doc in labels["documents"]}):
        for meta in (ROOT / ".cache/invest/analyze" / ticker.lower()).glob("*.json"):
            body = meta.with_suffix(".body")
            if not body.exists():
                continue
            try:
                payload = json.loads(meta.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(payload, dict) and payload.get("url"):
                index[payload["url"]] = body
    docs_out = []
    for doc in labels["documents"]:
        body_path = index.get(doc["source_url"])
        if body_path is None:
            raise SystemExit(f"missing cached source document {doc['source_url']}")
        raw = body_path.read_bytes().decode("utf-8", errors="ignore")
        text = raw
        currency = "EUR" if doc["ticker"] in {"ASML", "SAP"} else "USD"
        disclosures = extract_earnings_guidance(
            text,
            published=doc["published"],
            source_url=doc["source_url"],
            evidence_id=f"FULLDOC_{doc['id']}",
            company_id=doc["ticker"].lower(),
            max_length=500_000,
        )
        commitments = extract_commitments(disclosures, metrics_series={}, as_of="2027-06-30", currency=currency)
        predicted = [_predicted_canonical(row) for row in commitments]
        metrics = _doc_metrics(doc, predicted)
        docs_out.append(
            {
                "id": doc["id"],
                "ticker": doc["ticker"],
                "issuer": doc["issuer"],
                "title": doc["title"],
                "source_url": doc["source_url"],
                "published": doc["published"],
                "form": doc["form"],
                "disclosure_count": len(disclosures),
                "disclosure_text_chars": sum(len(row.get("text") or "") for row in disclosures),
                "metrics": metrics,
                "predicted_commitments": predicted,
                "expected_commitments": [_expected_canonical(item) for item in doc.get("expected_commitments") or []],
                "derived_duplicate_expressions": [_expected_canonical(item) for item in doc.get("derived_duplicate_expressions") or []],
                "meaningful_negatives": doc.get("meaningful_negatives") or [],
                "known_ambiguity": "conditional management assumptions are labelled separately; prior-guidance columns, historical actuals and derived growth expressions are meaningful negatives/duplicates rather than additional unique commitments.",
            }
        )
    payload = {
        "schema": "m7_5_3_1_guidance_benchmark_v1",
        "execution_mode": "VALIDATE on complete cached primary documents; 0 AI; 0 external calls",
        "ai_calls": 0,
        "ai_cost_eur": 0.0,
        "labels_file": str(LABELS.relative_to(ROOT)),
        "labels_frozen_before_evaluation": True,
        "labels_origin": "Independently authored from complete primary documents; extractor output not used as ground truth.",
        "aggregate": _aggregate(docs_out),
        "documents": docs_out,
    }
    OUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    summary = payload["aggregate"]
    print(
        json.dumps(
            {
                k: summary[k]
                for k in (
                    "documents",
                    "issuers",
                    "foreign_issuers",
                    "documents_without_guidance",
                    "expected_commitments",
                    "predicted_commitments",
                    "detection",
                    "commitment_level",
                    "fully_correct",
                    "numeric_accuracy",
                    "unit_accuracy",
                    "fiscal_period_accuracy",
                    "accounting_basis_accuracy",
                    "duplicate_predictions",
                    "false_negatives_total",
                )
            },
            indent=2,
        )
    )
    for doc in docs_out:
        print(
            doc["ticker"],
            "exp",
            doc["metrics"]["expected_commitment_count"],
            "pred",
            doc["metrics"]["predicted_commitment_count"],
            "FP",
            len(doc["metrics"]["false_positive_items"]),
            "FN",
            len(doc["metrics"]["false_negative_items"]),
            "DUP",
            len(doc["metrics"]["duplicate_prediction_items"]),
            "full",
            doc["metrics"]["fully_correct"]["true_positives"],
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
