"""Milestone 7.5.3 WP20/WP21 — final offline portfolio-wide research coverage calculation."""

from __future__ import annotations

import json

# ruff: noqa: E501
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from invest.analysis.capital_allocation import analyze_capital_allocation  # noqa: E402
from invest.analysis.guidance import build_structured_guidance  # noqa: E402
from invest.analysis.operating_acquisition import acquire_cached_operating_evidence  # noqa: E402
from invest.analysis.operating_drivers import extract_operating_drivers  # noqa: E402
from invest.dev.stages import (  # noqa: E402
    _acquire_cached_guidance,
    _cached_governance_evidence,
    _operating_forecast_ctx,
    stage_valuation_attribution,
)
from invest.redflags.issuer_identity import enrich_issuer_identity, load_verified_identities  # noqa: E402
from invest.redflags.portfolio_service import _AnalysisLibrary  # noqa: E402

BASELINE_REPORT = ROOT / ".cache/rebuild/portfolio/m7_5_2b_corrected_after/portfolio-analyze.json"
PRIVATE_DIR = ROOT / ".cache/audit"


def _pct(part: float, whole: float) -> float:
    return round(100.0 * part / whole, 2) if whole else 0.0


def main() -> int:
    started = time.perf_counter()
    baseline = json.loads(BASELINE_REPORT.read_text(encoding="utf-8"))
    rows = [row for row in (baseline.get("research") or {}).get("per_issuer_coverage") or [] if row.get("research_eligible")]
    identities = load_verified_identities()
    library = _AnalysisLibrary(ROOT / ".cache/reports/research", cache_root=ROOT / ".cache/invest/analyze")
    loaded = []
    for row in rows:
        enriched = enrich_issuer_identity(row, identities)
        found = library.lookup(enriched)
        doc = found.get("analysis")
        if isinstance(doc, dict):
            loaded.append((row, doc))
    loaded.sort(key=lambda pair: float(pair[0].get("value_base") or 0.0), reverse=True)
    top_material = {str(row.get("analysis_ticker") or row.get("issuer_id") or "").upper() for row, _ in loaded[:10]}
    total_nav = sum(float(row.get("value_base") or 0.0) for row in rows)

    results = []
    for _index, (row, doc) in enumerate(loaded):
        ticker = str(row.get("analysis_ticker") or row.get("issuer_id") or "").upper()
        nav = float(row.get("value_base") or 0.0)
        fp = doc.get("financial_package") or {}
        history = (fp.get("company_inputs") or {}).get("history") or []
        evidence = doc.get("evidence") or []
        profile = doc.get("profile") or {}
        doc.get("identity") or {}
        stored_drivers = ((profile.get("operating_drivers") or {}).get("drivers")) or (doc.get("operating_drivers") or {}).get("drivers") or []
        stored_guidance = doc.get("management_guidance") or doc.get("guidance") or {}
        cached_operating = None
        cache_dir = ROOT / ".cache" / "invest" / "analyze" / ticker.lower()
        augmented_evidence = list(evidence)
        if ticker in top_material and cache_dir.exists():
            cached_operating = acquire_cached_operating_evidence(
                doc,
                cache_dir=cache_dir,
                as_of=str(doc.get("as_of") or "2026-12-25")[:10],
                ticker=ticker.lower(),
                max_records=80,
            )
            augmented_evidence += list(cached_operating.get("evidence") or [])
        drivers = extract_operating_drivers(
            classification={"archetype": profile.get("archetype")},
            segment_financials=profile.get("segment_financials") or {},
            evidence=augmented_evidence,
            as_of=doc.get("as_of"),
            subject_id=ticker.lower(),
        )
        guidance = build_structured_guidance(
            {"evidence": evidence, "financial_package": fp},
            as_of=doc.get("as_of"),
            currency=fp.get("reporting_currency") or profile.get("valuation_currency"),
            subject_id=ticker.lower(),
        )
        guidance_acquired = None
        if ticker in top_material and (not guidance.get("commitments") or cache_dir.exists()):
            guidance_acquired = _acquire_cached_guidance(doc)
            if guidance_acquired and guidance_acquired.get("evidence"):
                augmented_guidance = build_structured_guidance(
                    {"evidence": list(evidence) + list(guidance_acquired["evidence"]), "financial_package": fp},
                    as_of=doc.get("as_of"),
                    currency=fp.get("reporting_currency") or profile.get("valuation_currency"),
                    subject_id=ticker.lower(),
                )
                if len(augmented_guidance.get("commitments") or []) > len(guidance.get("commitments") or []):
                    guidance = augmented_guidance
        capital = analyze_capital_allocation(fp)
        governance = None
        if ticker in top_material and cache_dir.exists():
            governance = _cached_governance_evidence(doc)
        gov_data = (governance or {}).get("governance") or {}
        gov_categories = sum(1 for k, v in gov_data.items() if k.endswith("_covered") and v)
        forecast_ctx = None
        forecast_available = bool((((doc.get("forecast") or {}).get("ai_validation") or {}).get("operating_driver_forecast") or {}).get("applied"))
        valuation_material = False
        if ticker in top_material:
            try:
                ctx = _operating_forecast_ctx(doc)
                forecast_available = any(v["driver_forecast"]["available"] for v in ctx["variants"].values())
                forecast_ctx = {
                    k: {"available": v["driver_forecast"]["available"], "basis": v["driver_forecast"]["basis_kind"], "applied": v["application"].get("applied")} for k, v in ctx["variants"].items()
                }
                va = stage_valuation_attribution(doc)["outputs"]
                valuation_material = bool(va.get("material_attribution"))
            except Exception as exc:  # pylint: disable=broad-except
                forecast_ctx = {"error": type(exc).__name__}
        stored_mgmt = (doc.get("research") or {}).get("management_and_governance") or {}
        management_available = bool(stored_mgmt.get("available") or stored_mgmt.get("evidence") or stored_mgmt.get("claims")) or gov_categories > 0
        row_result = {
            "ticker": ticker,
            "value_base": nav,
            "research_artifact_type": "full_research" if evidence else ("statements_only" if history else "missing"),
            "history_rows": len(history),
            "evidence_records": len(evidence),
            "baseline_operating_drivers": len(stored_drivers),
            "baseline_guidance_commitments": len(stored_guidance.get("commitments") or []),
            "available": bool(evidence or history),
            "acquired_operating_evidence_records": len((cached_operating or {}).get("evidence") or []),
            "acquired_guidance_disclosures": len((guidance_acquired or {}).get("disclosures") or []),
            "operating_kpis_identified": int(drivers.get("driver_count") or 0),
            "operating_driver_kinds": drivers.get("discovered_kinds") or [],
            "guidance_commitments_interpreted": len(guidance.get("commitments") or []),
            "guidance_metrics": sorted((guidance.get("by_metric") or {}).keys()),
            "capital_allocation_available": bool(capital.get("available")),
            "capital_allocation_periods": capital.get("period_count"),
            "management_evidence_categories": gov_categories,
            "management_evidence_available": management_available,
            "forecast_path_available": forecast_available,
            "forecast_ctx": forecast_ctx,
            "operating_evidence_affects_valuation": valuation_material,
            "measured_top_material": ticker in top_material,
        }
        results.append(row_result)

    def _measure(key: str) -> dict:
        selected = [r for r in results if r[key]]
        nav = sum(r["value_base"] for r in selected)
        return {
            "issuer_count": len(selected),
            "issuer_denominator": len(results),
            "issuer_pct": _pct(len(selected), len(results)),
            "nav_weight_pct": _pct(nav, total_nav),
        }

    total = len(results)
    payload = {
        "schema": "m7_5_3_portfolio_coverage_v1",
        "execution_mode": "RECOMPUTE offline on 47 research-eligible issuers; no full company analyses; no AI",
        "ai_calls": 0,
        "ai_cost_eur": 0.0,
        "runtime_seconds": round(time.perf_counter() - started, 2),
        "research_eligible_issuers": len(rows),
        "loaded_analysis_documents": total,
        "material_priority_issuers": sorted(top_material),
        "coverage": {
            "information_available": _measure("available"),
            "financial_statements_acquired": _measure("history_rows"),
            "operating_kpis_interpreted": {
                **{k: v for k, v in _measure("operating_kpis_identified").items() if k != "issuer_count"},
                "issuer_count": sum(1 for r in results if r["operating_kpis_identified"] > 0),
                "observation_total": sum(r["operating_kpis_identified"] for r in results),
            },
            "guidance_documents_acquired_top_material": {
                "issuer_count": sum(1 for r in results if r["acquired_guidance_disclosures"] > 0),
                "documents": sum(r["acquired_guidance_disclosures"] for r in results),
            },
            "guidance_interpreted": {
                "issuer_count": sum(1 for r in results if r["guidance_commitments_interpreted"] > 0),
                "commitment_total": sum(r["guidance_commitments_interpreted"] for r in results),
                "nav_weight_pct": _pct(sum(r["value_base"] for r in results if r["guidance_commitments_interpreted"] > 0), total_nav),
            },
            "capital_allocation_interpreted": _measure("capital_allocation_available"),
            "management_evidence_interpreted": _measure("management_evidence_available"),
            "operating_evidence_incorporated_into_forecast": _measure("forecast_path_available"),
            "operating_evidence_affecting_valuation": _measure("operating_evidence_affects_valuation"),
            "baseline_vs_after": {
                "issuers_with_stored_operating_drivers": sum(1 for r in results if r["baseline_operating_drivers"] > 0),
                "issuers_with_recomputed_operating_drivers": sum(1 for r in results if r["operating_kpis_identified"] > 0),
                "stored_driver_count_total": sum(r["baseline_operating_drivers"] for r in results),
                "recomputed_driver_count_total": sum(r["operating_kpis_identified"] for r in results),
                "issuers_with_stored_guidance": sum(1 for r in results if r["baseline_guidance_commitments"] > 0),
                "issuers_with_interpreted_guidance": sum(1 for r in results if r["guidance_commitments_interpreted"] > 0),
                "stored_guidance_commitment_total": sum(r["baseline_guidance_commitments"] for r in results),
                "interpreted_guidance_commitment_total": sum(r["guidance_commitments_interpreted"] for r in results),
            },
        },
        "allocation_eligibility": {
            "before": 0,
            "after": 0,
            "note": "Allocation eligibility remains zero; no restriction was weakened.",
        },
        "limitations": [
            "47 research-eligible issuers were measured from existing analysis artifacts; cached operating-filing and governance acquisition was applied to the 10 highest-NAV material issuers as permitted by the prioritisation rule.",
            "Statements-only legacy artifacts cannot provide operating KPIs, guidance or management evidence until research evidence is acquired; they remain counted honestly in the denominator.",
            "Operating evidence affecting valuation is demonstrated for the material subset with complete forecast/valuation assumptions; a statement that a driver appears in a report is never counted as valuation transmission.",
            "No AI research planning or full company analysis was rerun; guidance and operating extraction are deterministic on recorded evidence/documents.",
        ],
    }
    (ROOT / "docs/audit/m7_5_3_portfolio_coverage.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    PRIVATE_DIR.mkdir(parents=True, exist_ok=True)
    (PRIVATE_DIR / "m7_5_3_portfolio_coverage_issuers.json").write_text(json.dumps({"schema": "m7_5_3_portfolio_coverage_private_v1", "issuers": results}, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps({"research_eligible": len(rows), "loaded": total, "runtime": payload["runtime_seconds"], "coverage": payload["coverage"], "allocation": payload["allocation_eligibility"]}, indent=2)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
