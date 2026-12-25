"""Milestone 7.5.3 WP2-WP5 coordinate audit: operating research baseline and recovered evidence."""

from __future__ import annotations

import json

# ruff: noqa: E501
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from invest.analysis.guidance import build_structured_guidance  # noqa: E402
from invest.analysis.operating_acquisition import acquire_cached_operating_evidence  # noqa: E402
from invest.analysis.operating_drivers import extract_operating_drivers  # noqa: E402
from invest.dev.stages import _acquire_cached_guidance, _operating_forecast_ctx, stage_valuation_attribution  # noqa: E402

DOCS = {
    "NFLX": "docs/audit/m7_2g1_nflx_deep.json",
    "ADBE": "docs/audit/m7_3_6_1_regression_ADBE.json",
    "ASML": "docs/audit/m7_3_6_1_regression_ASML.json",
    "TSM": "docs/audit/m7_3_6_1_regression_TSM.json",
    "DE": "docs/audit/m7_3_6_1_regression_DE.json",
    "NVDA": ".cache/reports/research/nvda.json",
    "MSFT": ".cache/reports/research/msft.json",
    "AMZN": ".cache/reports/research/amzn.json",
    "GOOG": ".cache/reports/research/goog.json",
    "XOM": ".cache/invest/dev/m736_groupA/xom_quick.json",
    "DAL": ".cache/invest/dev/m736_groupA/dal_quick.json",
    "JPM": ".cache/invest/dev/m736_groupA/jpm_quick.json",
    "SAP": ".cache/invest/dev/m736_groupA/sap_quick.json",
    "O": ".cache/invest/analyze/o/analysis.json",
}


def _load(ticker: str) -> dict:
    raw = json.loads((ROOT / DOCS[ticker]).read_text(encoding="utf-8"))
    if isinstance(raw.get("results"), list) and raw["results"]:
        return raw["results"][0]
    return raw


def _count_observations(drivers: dict) -> int:
    return sum(1 for d in drivers.get("drivers") or [] if isinstance(d, dict) and d.get("status") in {"validated", "partial"} and d.get("normalized_value") is not None)


def _comparable_period_count(drivers: dict) -> int:
    groups: dict[tuple, set] = {}
    for d in drivers.get("drivers") or []:
        if not isinstance(d, dict) or d.get("status") != "validated" or not d.get("period_end"):
            continue
        key = (
            d.get("kind"),
            d.get("segment"),
            d.get("unit"),
            d.get("currency"),
            d.get("basis"),
            d.get("period_type"),
            d.get("currency_basis"),
            d.get("accounting_basis"),
        )
        groups.setdefault(key, set()).add(str(d.get("period_end"))[:4])
    return max((len(v) for v in groups.values()), default=0)


def main() -> int:
    rows = []
    for ticker, rel in DOCS.items():
        doc = _load(ticker)
        fp = doc.get("financial_package") or {}
        history = (fp.get("company_inputs") or {}).get("history") or []
        base_evidence = doc.get("evidence") or []
        profile = doc.get("profile") or {}
        stored_drivers = (profile.get("operating_drivers") or {}).get("drivers") or doc.get("operating_drivers", {}).get("drivers") or []
        stored_guidance = doc.get("management_guidance") or doc.get("guidance") or {}
        stored_commitments = stored_guidance.get("commitments") or []

        if ticker == "O":
            # Statements-only legacy document: keep the honest gap; acquire cached guidance separately.
            identity = doc.get("identity") or {}
            acquired_guidance = _acquire_cached_guidance(
                {**doc, "identity": {**identity, "cik": identity.get("cik") or "726728"}, "as_of": doc.get("as_of") or doc.get("point_in_time", {}).get("requested_as_of") or "2026-12-23"}
            )
            guidance = build_structured_guidance(
                {"evidence": (acquired_guidance or {}).get("evidence") or [], "financial_package": fp},
                as_of="2026-12-25",
                currency=fp.get("reporting_currency"),
                subject_id="o",
            )
            operating_acq = {"evidence": [], "diagnostics": {"records": 0, "documents_used": 0}}
            drivers = {
                "available": False,
                "driver_count": 0,
                "counts": {},
                "discovered_kinds": [],
                "drivers": [],
                "limitations": ["statements-only legacy document: no research evidence or operating driver extraction"],
            }
            forecast_available = False
            variant_basis = None
            attribution = {"available": False, "note": "statements-only document: no forecast/valuation assumptions for attribution"}
        else:
            as_of_text = str(doc.get("as_of") or "2026-12-25")[:10]
            cache_dir = ROOT / ".cache" / "invest" / "analyze" / ticker.lower()
            operating_acq = (
                acquire_cached_operating_evidence(
                    doc,
                    cache_dir=cache_dir,
                    as_of=as_of_text,
                    ticker=ticker.lower(),
                )
                if cache_dir.exists()
                else {"evidence": [], "diagnostics": {"records": 0, "documents_used": 0}, "limitations": []}
            )
            evidence = list(base_evidence) + list(operating_acq.get("evidence") or [])
            drivers = extract_operating_drivers(
                classification={"archetype": profile.get("archetype")},
                segment_financials=profile.get("segment_financials") or {},
                evidence=evidence,
                as_of=doc.get("as_of"),
                subject_id=ticker.lower(),
            )
            guidance = build_structured_guidance(
                {"evidence": base_evidence, "financial_package": fp},
                as_of=doc.get("as_of"),
                currency=fp.get("reporting_currency") or profile.get("valuation_currency"),
                subject_id=ticker.lower(),
            )
            acquired_guidance = _acquire_cached_guidance(doc)
            if acquired_guidance and acquired_guidance.get("evidence"):
                augmented_guidance = build_structured_guidance(
                    {"evidence": list(base_evidence) + list(acquired_guidance["evidence"]), "financial_package": fp},
                    as_of=doc.get("as_of"),
                    currency=fp.get("reporting_currency") or profile.get("valuation_currency"),
                    subject_id=ticker.lower(),
                )
                if len(augmented_guidance.get("commitments") or []) > len(guidance.get("commitments") or []):
                    guidance = augmented_guidance
            try:
                ctx = _operating_forecast_ctx(doc)
                forecast_available = any(v["driver_forecast"]["available"] for v in ctx["variants"].values())
                variant_basis = {
                    key: {
                        "available": value["driver_forecast"]["available"],
                        "basis_kind": value["driver_forecast"]["basis_kind"],
                        "margin_basis_kind": value["driver_forecast"]["margin_basis_kind"],
                        "applied": value["application"].get("applied"),
                    }
                    for key, value in ctx["variants"].items()
                }
            except Exception as exc:  # pylint: disable=broad-except
                forecast_available = False
                variant_basis = {"error": type(exc).__name__}
            try:
                va = stage_valuation_attribution(doc)
                out_va = va.get("outputs") or {}
                attribution = {
                    "available": bool(out_va.get("historical_baseline", {}).get("valuation", {}).get("base_value_per_share") is not None),
                    "material_attribution": out_va.get("material_attribution") or [],
                    "baseline_value_per_share": out_va.get("historical_baseline", {}).get("valuation", {}).get("base_value_per_share"),
                    "combined_value_per_share": (out_va.get("combined") or {}).get("valuation", {}).get("base_value_per_share"),
                    "combined_change_pct": (out_va.get("combined") or {}).get("change_vs_baseline_pct"),
                    "operating_driver_value_per_share": (out_va.get("operating_driver") or {}).get("valuation", {}).get("base_value_per_share"),
                    "guidance_value_per_share": (out_va.get("guidance_informed") or {}).get("valuation", {}).get("base_value_per_share"),
                }
            except Exception as exc:  # pylint: disable=broad-except
                attribution = {"available": False, "error": type(exc).__name__, "note": "valuation attribution not computed or refused"}

        segment_rows = profile.get("segment_financials") or fp.get("segment_financials") or {}
        segment_count = len(segment_rows.get("segments") or []) if isinstance(segment_rows, dict) else (len(segment_rows) if isinstance(segment_rows, list) else 0)
        classification_available = bool(profile.get("archetype"))
        guidance_available = bool(guidance.get("commitments"))
        fields = {k: v for k, v in (drivers.get("counts") or {}).items()}
        driver_count = drivers.get("driver_count") or 0
        observations = _count_observations(drivers)
        comparable_periods = _comparable_period_count(drivers)
        levels = {
            "1_financial_statements_acquired": bool(history),
            "2_business_identified": classification_available,
            "3_material_products_segments_identified": segment_count > 0,
            "4_operating_kpis_identified": driver_count > 0,
            "5_historical_kpi_observations_acquired": observations > 0,
            "6_operating_economics_understood": bool(driver_count >= 2 and (guidance_available or forecast_available or (drivers.get("pairs") or []))),
            "7_economic_drivers_linked_to_statements": bool((fields.get("reconciled_identities") or 0) > 0 or (drivers.get("pairs") and any(p.get("reconciled") for p in drivers.get("pairs") or []))),
            "8_economic_drivers_incorporated_into_forecasts": bool(forecast_available or stored_guidance.get("driver_forecast")),
            "9_economic_drivers_affecting_intrinsic_valuation": bool(attribution.get("material_attribution")),
        }
        rows.append(
            {
                "ticker": ticker,
                "source_document": rel,
                "reporting_currency": fp.get("reporting_currency"),
                "history_rows": len(history),
                "financial_statements_acquired": bool(history),
                "classification_archetype": profile.get("archetype"),
                "segment_count": segment_count,
                "stored_driver_count": len(stored_drivers),
                "recomputed_driver_count": driver_count,
                "discovered_kinds": drivers.get("discovered_kinds") or [],
                "validated_or_partial_observations": observations,
                "max_comparable_periods_per_definition": comparable_periods,
                "cached_filing_evidence_records": len(operating_acq.get("evidence") or []),
                "cached_filing_documents_used": (operating_acq.get("diagnostics") or {}).get("documents_used"),
                "stored_guidance_commitments": len(stored_commitments),
                "recomputed_guidance_commitments": len(guidance.get("commitments") or []),
                "guidance_metrics": sorted((guidance.get("by_metric") or {}).keys()),
                "guidance_historical_evaluated": (guidance.get("historical_accuracy") or {}).get("evaluated"),
                "guidance_credibility": guidance.get("credibility"),
                "forecast_path_available": forecast_available,
                "forecast_variant_basis": variant_basis,
                "valuation_attribution": attribution,
                "levels": levels,
                "achieved_level": max((int(k.split("_", 1)[0]) for k, v in levels.items() if v), default=0),
                "highest_level_name": next((k for k, v in reversed(list(levels.items())) if v), None),
                "gaps": [k for k, v in levels.items() if not v],
            }
        )

    summary = {
        "issuers": len(rows),
        "with_statements": sum(1 for r in rows if r["levels"]["1_financial_statements_acquired"]),
        "business_identified": sum(1 for r in rows if r["levels"]["2_business_identified"]),
        "segments_identified": sum(1 for r in rows if r["levels"]["3_material_products_segments_identified"]),
        "operating_kpis_identified": sum(1 for r in rows if r["levels"]["4_operating_kpis_identified"]),
        "kpi_observations_acquired": sum(1 for r in rows if r["levels"]["5_historical_kpi_observations_acquired"]),
        "kpi_observations_total": sum(r["validated_or_partial_observations"] for r in rows),
        "drivers_total": sum(r["recomputed_driver_count"] for r in rows),
        "drivers_improved_vs_stored": sum(1 for r in rows if r["recomputed_driver_count"] > r["stored_driver_count"]),
        "guidance_available": sum(1 for r in rows if r["recomputed_guidance_commitments"] > 0),
        "guidance_total_commitments": sum(r["recomputed_guidance_commitments"] for r in rows),
        "forecast_transmission_available": sum(1 for r in rows if r["forecast_path_available"]),
        "valuation_material_transmission": sum(1 for r in rows if r["valuation_attribution"].get("material_attribution")),
        "level_distribution": dict(Counter(r["achieved_level"] for r in rows)),
    }
    payload = {
        "schema": "m7_5_3_operating_economics_v1",
        "execution_mode": "RECOMPUTE",
        "ai_calls": 0,
        "ai_cost_eur": 0.0,
        "benchmark_scope": {
            "issuers": list(DOCS),
            "note": "Includes NFLX, ADBE, ASML, TSM, NVDA, MSFT, AMZN, GOOG, XOM, DAL, JPM, SAP and REIT Realty Income (O, statements-only document) plus DE. Levels are strictly cumulative and not interchangeable.",
        },
        "summary": summary,
        "levels_definition": {
            "1": "financial statements acquired",
            "2": "business identified (archetype classification)",
            "3": "material products/segments identified",
            "4": "operating KPIs identified",
            "5": "historical operating KPI observations acquired",
            "6": "operating economics understood (multiple drivers plus guidance/forecast/pairs)",
            "7": "economic drivers linked to financial statements (reconciled identities/pairs)",
            "8": "economic drivers incorporated into forecast assumptions (production path applied)",
            "9": "economic drivers affecting intrinsic valuation (material attribution vs historical baseline)",
        },
        "issuers_detail": rows,
    }
    (ROOT / "docs/audit/m7_5_3_operating_economics.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
