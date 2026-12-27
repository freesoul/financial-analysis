"""Milestone 7.2E-K2 — real-data historical validation set.

The earlier harness (``validation.py``) deliberately keeps **two** credible synthetic cases and
must not be described as evidence of general detection accuracy. This module adds a broader,
real-data historical validation set built from **point-in-time reconstructed facts** for real
public issuers across the required categories:

* accounting manipulation / restatement
* governance failure
* excessive leverage
* aggressive acquisitions
* guidance credibility problems
* healthy (high-quality) companies
* temporary cyclical deterioration
* complex-but-legitimate accounting

Two hard rules govern this module:

1. **No rule tuning to recognise specific companies.** Cases are described by financial
   evidence only; the harness never sees the label, ticker or narrative when evaluating. Rules
   and thresholds are the production defaults.
2. **Retrospective knowledge contamination is documented.** The facts are reconstructed from
   figures that were public by each ``as_of`` cutoff, but the *selection* of cases (and any
   AI assistance) is necessarily retrospective. A case is scored as a **detection** only if the
   deterministic rules flag it using only pre-event data; missing detections are reported as
   such rather than being tuned away.

The report returns honest sample statistics with Wilson 95% confidence intervals, false
positives, defensible false negatives and coverage, so sample-size uncertainty is explicit.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long, too-many-locals

from __future__ import annotations

from math import sqrt

from ..resources import repo_json
from .context import CompanyContext
from .engine import evaluate_all
from .integration import consequence_model
from .ledger import evaluate_commitments, ledger_findings
from .registry import build_default_registry

# Each case: category label (for grouping only), industry, as_of cutoff, and a point-in-time
# fact reconstruction. Values are in millions of the issuer's reporting currency. Facts are
# intentionally *reconstructed* line items (rounded, directionally accurate) — not verbatim
# filings — and the harness treats an unresolved case as a miss, never as a pass.
#
# Label semantics used by the harness:
#   expect = "flag"  -> the deterministic rules should surface at least a WARNING for the case's
#                        characteristic cause (a "detection" if any rule of that cause fires).
#   expect = "clear" -> a credible business; a serious/critical finding is a false positive.
REAL_CASES: dict[str, dict] = repo_json("fixtures", "real", "redflags", "real_validation_cases.json")


def _ctx(case: dict) -> CompanyContext:
    return CompanyContext(
        issuer_id=case.get("case_id", "REAL"),
        industry=case.get("industry"),
        facts=case.get("facts", {}),
        prior_facts=case.get("prior_facts", {}),
        metrics=case.get("metrics", {}),
        governance=case.get("governance", {}),
        capital=case.get("capital", {}),
        business=case.get("business", {}),
        guidance=case.get("guidance", {}),
        dependencies=case.get("dependencies", {}),
        as_of=case.get("as_of"),
        extra=case.get("extra", {}),
    )


def _evaluate(case: dict) -> dict:
    ctx = _ctx(case)
    findings = evaluate_all(ctx, build_default_registry())
    commitments = (case.get("guidance") or {}).get("commitments") or case.get("commitments") or []
    if commitments:
        findings = findings + ledger_findings(evaluate_commitments(commitments), ctx.issuer_id)
    consequence = consequence_model(findings)
    actionable_causes = {cause for cause, group in consequence["by_cause"].items() if group["actionable_count"] > 0}
    highest = consequence["purchase_eligibility"]
    severities = [f.severity.value for f in findings if f.status.value in ("warning", "serious", "critical")]
    return {
        "findings": findings,
        "actionable_causes": actionable_causes,
        "actionable_rules": sorted({f.rule_id for f in findings if f.status.value in ("warning", "serious", "critical")}),
        "highest_severity": ("critical" if "critical" in severities else "high" if "high" in severities else "medium" if "medium" in severities else "none"),
        "purchase_eligibility": ("blocked" if not highest["automatic_purchase_allowed"] else "manual_review" if highest["requires_manual_review"] else "allowed"),
    }


def _wilson(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    phat = successes / n
    denom = 1 + z * z / n
    centre = (phat + z * z / (2 * n)) / denom
    half = (z * sqrt(phat * (1 - phat) / n + z * z / (4 * n * n))) / denom
    return (round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4))


def run_real_case(name: str) -> dict:
    case = dict(REAL_CASES[name])
    case["case_id"] = name
    result = _evaluate(case)
    result.pop("findings", None)
    result.update({"case": name, "category": case["category"], "expect": case["expect"], "note": case.get("note"), "as_of": case.get("as_of")})
    return result


def real_validation_report() -> dict:
    """Run the real-data set and report honest detection/FP statistics with uncertainty."""
    results = {name: run_real_case(name) for name in REAL_CASES}
    should_flag = [n for n, c in REAL_CASES.items() if c["expect"] == "flag"]
    should_clear = [n for n, c in REAL_CASES.items() if c["expect"] == "clear"]

    detections = []
    missed = []
    for name in should_flag:
        cause = REAL_CASES[name].get("characteristic_cause")
        if cause in results[name]["actionable_causes"]:
            detections.append(name)
        else:
            missed.append({"case": name, "category": REAL_CASES[name]["category"], "note": "characteristic cause not flagged by deterministic rules at this cutoff"})

    false_positives = []
    for name in should_clear:
        result = results[name]
        require = REAL_CASES[name].get("if_flagged_require")
        if result["highest_severity"] in ("high", "critical") and (require is None or (require == "not_structural" and "BUS_STRUCTURAL_DECLINE" in result["actionable_rules"])):
            false_positives.append(name)

    detection_rate = len(detections) / len(should_flag) if should_flag else None
    ci = _wilson(len(detections), len(should_flag))
    fp_rate = len(false_positives) / len(should_clear) if should_clear else None
    fp_ci = _wilson(len(false_positives), len(should_clear))
    by_category: dict[str, dict] = {}
    for case in REAL_CASES.values():
        by_category.setdefault(case["category"], {"n": 0})["n"] += 1
    return {
        "cases": results,
        "sample": {
            "total": len(REAL_CASES),
            "should_flag": len(should_flag),
            "should_clear": len(should_clear),
            "by_category": by_category,
        },
        "detection": {
            "n": len(should_flag),
            "detected": len(detections),
            "detected_cases": detections,
            "missed": missed,
            "rate": round(detection_rate, 4) if detection_rate is not None else None,
            "wilson_95_ci": ci,
        },
        "false_positives": {
            "n": len(should_clear),
            "cases": false_positives,
            "rate": round(fp_rate, 4) if fp_rate is not None else None,
            "wilson_95_ci": fp_ci,
        },
        "contamination": {
            "point_in_time_facts": True,
            "retrospective_case_selection": True,
            "ai_assisted_recognition_counted": False,
            "note": (
                "Facts are reconstructed from figures public by each cutoff; case selection and any AI recognition "
                "are retrospective and excluded from detection counts. Samples are small; Wilson intervals quantify uncertainty."
            ),
        },
        "do_not_tune": "Cases are described by evidence only; labels/tickers/narratives are never seen by the rules. Misses are reported as missed, not tuned away.",
        "note": (
            "This broader real-data historical set complements (does NOT replace) the two synthetic "
            "regression fixtures in validation.py, which remain regression cases and are not evidence of "
            "general detection accuracy."
        ),
    }


__all__ = ["REAL_CASES", "_wilson", "real_validation_report", "run_real_case"]
