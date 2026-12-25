"""Milestone 7.5.3 WP9-WP12 audit: promise ledgers, governance evidence, capital allocation, redflags."""

from __future__ import annotations

import copy
import json

# ruff: noqa: E501
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from invest.analysis.capital_allocation import analyze_capital_allocation, capital_redflag_bridge  # noqa: E402
from invest.analysis.guidance import build_structured_guidance  # noqa: E402
from invest.dev.offline import offline_http  # noqa: E402
from invest.redflags.context_builder import build_payload_from_analysis  # noqa: E402
from invest.redflags.governance_fetch import acquire_governance  # noqa: E402
from invest.redflags.promise_ledger import acquire_guidance_evidence  # noqa: E402
from invest.redflags.service import run_red_flags  # noqa: E402

LEDGER_CASES = {
    "NFLX": {"cik": "1065280", "doc": "docs/audit/m7_2g1_nflx_deep.json", "currency": "USD", "max_releases": 12, "max_documents": 30},
    "ADBE": {"cik": "796343", "doc": "docs/audit/m7_3_6_1_regression_ADBE.json", "currency": "USD", "max_releases": 12, "max_documents": 30},
    "ASML": {"cik": "937966", "doc": "docs/audit/m7_3_6_1_regression_ASML.json", "currency": "EUR", "max_releases": 30, "max_documents": 60},
}
GOVERNANCE_CASES = {
    "NFLX": {"cik": "1065280", "doc": "docs/audit/m7_2g1_nflx_deep.json", "foreign": False},
    "ADBE": {"cik": "796343", "doc": "docs/audit/m7_3_6_1_regression_ADBE.json", "foreign": False},
    "ASML": {"cik": "937966", "doc": "docs/audit/m7_3_6_1_regression_ASML.json", "foreign": True},
    "XOM": {"cik": "34088", "doc": ".cache/invest/dev/m736_groupA/xom_quick.json", "foreign": False},
    "JPM": {"cik": "19617", "doc": ".cache/invest/dev/m736_groupA/jpm_quick.json", "foreign": False},
    "O": {"cik": "726728", "doc": ".cache/invest/analyze/o/analysis.json", "foreign": False},
}
CAPITAL_CASES = {
    "NFLX": "docs/audit/m7_2g1_nflx_deep.json",
    "ADBE": "docs/audit/m7_3_6_1_regression_ADBE.json",
    "ASML": "docs/audit/m7_3_6_1_regression_ASML.json",
    "TSM": "docs/audit/m7_3_6_1_regression_TSM.json",
}


def _load(rel: str) -> dict:
    raw = json.loads((ROOT / rel).read_text(encoding="utf-8"))
    return raw["results"][0] if isinstance(raw.get("results"), list) and raw["results"] else raw


def main() -> int:
    ledgers = {}
    for ticker, meta in LEDGER_CASES.items():
        doc = _load(meta["doc"])
        fp = doc.get("financial_package") or {}
        cache_dir = ROOT / ".cache" / "invest" / "analyze" / ticker.lower()
        acquired = acquire_guidance_evidence(
            meta["cik"],
            http_client=offline_http(cache_dir),
            as_of="2026-12-25",
            max_releases=meta["max_releases"],
            max_documents=meta["max_documents"],
            company_id=ticker.lower(),
            metrics_series={},
            currency=meta["currency"],
        )
        guidance = build_structured_guidance(
            {"evidence": acquired.get("evidence") or [], "financial_package": fp},
            as_of="2026-12-25",
            currency=fp.get("reporting_currency") or meta["currency"],
            subject_id=ticker.lower(),
        )
        accuracy = guidance.get("historical_accuracy") or {}
        commitments = guidance.get("commitments") or []
        ledgers[ticker] = {
            "business_model": (doc.get("profile") or {}).get("archetype"),
            "as_of": "2026-12-25",
            "disclosures": len(acquired.get("disclosures") or []),
            "commitment_count": len(commitments),
            "evaluated": accuracy.get("evaluated"),
            "latest_hits": accuracy.get("hits"),
            "original_hits": accuracy.get("original_hits"),
            "latest_hit_rate": accuracy.get("hit_rate"),
            "original_hit_rate": accuracy.get("original_hit_rate"),
            "credibility": guidance.get("credibility"),
            "credibility_method": "Laplace-smoothed (hits+1)/(evaluated+2) with wide-range hits (>100% of midpoint) half-weighted; withheld below 3 evaluated comparable commitments.",
            "directionally_correct": accuracy.get("directionally_correct"),
            "directional_accuracy": accuracy.get("directional_accuracy"),
            "optimism_rate": accuracy.get("optimism_rate"),
            "range_width": accuracy.get("range_width"),
            "revision_summary": accuracy.get("revision_summary"),
            "limitations": guidance.get("limitations") or [],
            "evaluated_commitments": [
                {
                    "metric": c.get("metric"),
                    "period": c.get("period"),
                    "status": c.get("status"),
                    "latest_low": c.get("low"),
                    "latest_high": c.get("high"),
                    "original_low": c.get("original_low"),
                    "original_high": c.get("original_high"),
                    "actual": c.get("actual"),
                    "benchmark_outcome": c.get("benchmark_outcome"),
                    "within_range": c.get("within_range"),
                    "original_achieved": c.get("original_achieved"),
                    "revision_count": c.get("revision_count"),
                    "revision_cue": c.get("revision_cue"),
                    "midpoint_distance_relative": c.get("midpoint_distance_relative"),
                    "range_width_relative": c.get("range_width_relative"),
                    "source_excerpt": (c.get("source_excerpt") or "")[:220],
                }
                for c in commitments
                if c.get("status") in {"met", "missed"}
            ],
        }

    governance_summary = {}
    capital_summary = {}
    redflag_comparison = {}
    for ticker, meta in GOVERNANCE_CASES.items():
        cache_dir = ROOT / ".cache" / "invest" / "analyze" / ticker.lower()
        try:
            acquired_gov = acquire_governance(
                {"ticker": ticker, "cik": meta["cik"], "name": ticker, "is_foreign": meta["foreign"]},
                http=offline_http(cache_dir),
                as_of=datetime(2026, 12, 25, tzinfo=UTC),
            )
            gov = acquired_gov.get("governance") or {}
            governance_summary[ticker] = {
                "source": "cached SEC EDGAR filings (DEF 14A/10-K/20-F/8-K)",
                "evidence_records": len(acquired_gov.get("evidence") or {}),
                "coverage_flags": {k: bool(v) for k, v in gov.items() if k.endswith("_covered")},
                "categories": {
                    "auditor": gov.get("auditor"),
                    "executive_turnover": gov.get("executive_turnover"),
                    "insider_transactions": gov.get("insider_transactions"),
                    "related_party_transactions": gov.get("related_party_transactions"),
                    "litigation": gov.get("litigation"),
                    "independent_director_pct": gov.get("independent_director_pct"),
                    "compensation": gov.get("compensation"),
                    "voting_structure": gov.get("voting_structure"),
                    "restatements": gov.get("restatements"),
                    "internal_control_weaknesses": gov.get("internal_control_weaknesses"),
                },
                "limitations": acquired_gov.get("limitations") or [],
            }
        except Exception as exc:  # pylint: disable=broad-except
            governance_summary[ticker] = {"available": False, "error": type(exc).__name__}

        if meta["doc"] and Path(ROOT / meta["doc"]).exists():
            doc = _load(meta["doc"])
            if doc.get("forecast") and doc.get("profile"):
                try:

                    def _attrs(result):
                        findings = result.get("findings") or []
                        ids = sorted({str(getattr(f, "rule_id", None)) for f in findings})
                        sorted(
                            {
                                str(getattr(f, "rule_id", None))
                                for f in findings
                                if str(getattr(getattr(f, "status", None), "value", getattr(f, "status", ""))).lower()
                                in {"confirmed_concern", "potential_concern", "insufficient_evidence", "manual_review"}
                            }
                            and False
                        )
                        by_status = {}
                        for f in findings:
                            status = str(getattr(getattr(f, "status", None), "value", getattr(f, "status", "")))
                            by_status[status] = by_status.get(status, 0) + 1
                        return len(findings), ids, by_status

                    baseline = run_red_flags(build_payload_from_analysis(copy.deepcopy(doc)))
                    b_count, b_ids, b_status = _attrs(baseline)
                    guidance = build_structured_guidance(
                        {"evidence": doc.get("evidence") or [], "financial_package": doc.get("financial_package") or {}},
                        as_of=doc.get("as_of"),
                        currency=(doc.get("financial_package") or {}).get("reporting_currency"),
                        subject_id=ticker.lower(),
                    )
                    gov_block = governance_summary.get(ticker, {}).get("categories")
                    payload = build_payload_from_analysis(
                        copy.deepcopy(doc),
                        governance=(acquired_gov.get("governance") if "acquired_gov" in locals() else None),
                        guidance=guidance if guidance.get("available") else None,
                    )
                    capital = analyze_capital_allocation(doc.get("financial_package"))
                    if capital.get("available"):
                        payload.setdefault("capital", {}).update(capital_redflag_bridge(capital))
                    enhanced = run_red_flags(payload)
                    e_count, e_ids, e_status = _attrs(enhanced)
                    redflag_comparison[ticker] = {
                        "baseline_findings": b_count,
                        "enhanced_findings": e_count,
                        "baseline_by_status": b_status,
                        "enhanced_by_status": e_status,
                        "new_rule_ids": sorted(set(e_ids) - set(b_ids)),
                        "removed_rule_ids": sorted(set(b_ids) - set(e_ids)),
                        "governance_evidence_supplied": bool(gov_block),
                        "guidance_supplied": bool(guidance.get("available")),
                        "capital_allocation_supplied": bool(capital.get("available")),
                    }
                except Exception as exc:  # pylint: disable=broad-except
                    redflag_comparison[ticker] = {"error": type(exc).__name__, "detail": str(exc)[:180]}

    for ticker, rel in CAPITAL_CASES.items():
        doc = _load(rel)
        result = analyze_capital_allocation(doc.get("financial_package"))
        capital_summary[ticker] = {
            "available": result.get("available"),
            "period_count": result.get("period_count"),
            "periods": result.get("periods"),
            "latest_metrics": result.get("latest_metrics"),
            "totals": result.get("totals"),
            "share_evolution": result.get("share_evolution"),
            "observations": result.get("observations"),
            "limitations": result.get("limitations"),
            "acquisition_analysis": result.get("acquisition_analysis"),
        }

    payload = {
        "schema": "m7_5_3_management_execution_v1",
        "execution_mode": "RECOMPUTE on cached evidence; ACQUIRE replays cached public filings; 0 AI",
        "ai_calls": 0,
        "ai_cost_eur": 0.0,
        "promise_ledgers": ledgers,
        "promise_ledger_corrections": {
            "revisions_applied": "latest revised target used in headline hit/forward guidance; original target retained and evaluated separately",
            "favourable_beat": "strict containment remains in within_range; achieved/hit treats a favourable beat (revenue above range or cost below range) as met",
            "scale_mismatch": "implausible magnitude mismatches (>5x for currency millions) are excluded from credibility instead of counted as beats",
            "annotation_observations": "contribution/impact/FX annotations are not evaluated as standalone guidance targets",
            "reasons": "Netflix FY2024 margin and FCF guidance were beats under strict containment; Adobe FY2024 revenue had a scale-mismatched original value; ASML quarterly values had been attached to annual periods. These were investigated and corrected rather than adjusted with score thresholds.",
        },
        "governance_evidence": governance_summary,
        "capital_allocation": capital_summary,
        "redflags_integration": redflag_comparison,
    }
    (ROOT / "docs/audit/m7_5_3_management_execution.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "ledgers": {t: {k: v[k] for k in ("evaluated", "latest_hits", "original_hits", "credibility", "commitment_count")} for t, v in ledgers.items()},
                "governance_issuers": list(governance_summary),
                "dashboard": {t: {"available": v.get("available"), "periods": v.get("period_count"), "latest": v.get("latest_metrics")} for t, v in capital_summary.items()},
                "redflags": {t: {k: v.get(k) for k in ("baseline_findings", "enhanced_findings", "new_rule_ids")} for t, v in redflag_comparison.items()},
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
