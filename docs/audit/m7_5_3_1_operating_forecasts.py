# ruff: noqa: E501
"""Milestone 7.5.3.1 WP4/WP5/WP9 — guidance-blind independent forecasts and historical sanity check."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from invest.analysis.guidance import build_structured_guidance  # noqa: E402
from invest.analysis.independent_forecast import (  # noqa: E402
    compute_independent_operating_forecast,
    reconcile_independent_with_guidance,
)
from invest.analysis.operating_history import acquire_operating_history  # noqa: E402
from invest.dev.offline import offline_http  # noqa: E402
from invest.redflags.promise_ledger import acquire_guidance_evidence  # noqa: E402

DOCS = {
    "NFLX": {"doc": "docs/audit/m7_2g1_nflx_deep.json", "cik": "1065280", "currency": "USD", "cutoff": "2024-12-31"},
    "ADBE": {"doc": "docs/audit/m7_3_6_1_regression_ADBE.json", "cik": "796343", "currency": "USD", "cutoff": "2024-12-31"},
    "ASML": {"doc": "docs/audit/m7_3_6_1_regression_ASML.json", "cik": "937966", "currency": "EUR", "cutoff": "2024-12-31"},
    "DAL": {"doc": ".cache/invest/dev/m736_groupA/dal_quick.json", "cik": "27904", "currency": "USD", "cutoff": "2025-06-30"},
    "MSFT": {"doc": ".cache/reports/research/msft.json", "cik": "789019", "currency": "USD", "cutoff": "2025-06-30"},
}


def _load(path: str) -> dict:
    raw = json.loads((ROOT / path).read_text(encoding="utf-8"))
    return raw["results"][0] if isinstance(raw.get("results"), list) and raw["results"] else raw


def _guidance_for(doc: dict, ticker: str, cik: str, as_of: str, currency: str) -> dict:
    acquired = acquire_guidance_evidence(
        cik,
        http_client=offline_http(ROOT / ".cache/invest/analyze" / ticker.lower()),
        as_of=as_of,
        max_releases=20,
        max_documents=50,
        company_id=ticker.lower(),
        metrics_series={},
        currency=currency,
    )
    return build_structured_guidance(
        {"evidence": acquired.get("evidence") or [], "financial_package": doc.get("financial_package") or {}},
        as_of=as_of,
        currency=currency,
        subject_id=ticker.lower(),
    )


def _point_in_time_document(doc: dict, cutoff: str) -> tuple[dict, float | None, int | None]:
    int(cutoff[:4])
    pit = copy.deepcopy(doc)
    pit["as_of"] = cutoff + "T23:59:59+00:00"
    fp = pit.get("financial_package") or {}
    ci = fp.setdefault("company_inputs", {})
    history = [row for row in ci.get("history") or [] if str(row.get("period_end") or "")[:10] <= cutoff]
    ci["history"] = history
    actuals = None
    base_year = None
    latest = None
    for row in sorted(history, key=lambda r: str(r.get("period_end") or "")):
        metrics = row.get("metrics") or {}
        if metrics.get("revenue") is not None:
            latest = row
    if latest is not None:
        base_year = int(str(latest.get("period_end"))[:4])
        actuals = copy.deepcopy(latest.get("metrics") or {})
        ci["actuals"] = actuals
        (fp.get("financial_data_quality") or {}).setdefault("anchor_basis", "latest_annual_sec")
        fdq = fp.setdefault("financial_data_quality", {})
        fdq["anchor_basis"] = "latest_annual_sec"
        fdq.pop("interim_reconciliation", None)
        ci["annual_filing"] = {"report_date": str(latest.get("period_end"))[:10], "form": "10-K"}
        pit.setdefault("profile", {})["actuals"] = {
            "revenue": actuals.get("revenue"),
            "operating_income": actuals.get("operating_income"),
        }
    # Realized next-year revenue from the *full* historical record (later than cutoff).
    realized = None
    if base_year is not None:
        for row in (doc.get("financial_package") or {}).get("company_inputs", {}).get("history") or []:
            if str(row.get("period_end") or "")[:4] == str(base_year + 1):
                rev = (row.get("metrics") or {}).get("revenue")
                if isinstance(rev, (int, float)) and rev > 0:
                    realized = float(rev)
                    break
    return pit, realized, base_year


def main() -> int:
    cases = {}
    for ticker, meta in DOCS.items():
        doc = _load(meta["doc"])
        as_of = str(doc.get("as_of") or "2026-12-25")[:10]
        cutoff_date = as_of
        history_data = acquire_operating_history(
            doc,
            cache_dir=ROOT / ".cache/invest/analyze" / ticker.lower(),
            as_of=cutoff_date,
            ticker=ticker.lower(),
        )
        independent = compute_independent_operating_forecast(doc, history_data=history_data, horizon=int(doc.get("horizon_years") or 5))
        guidance = _guidance_for(doc, ticker, meta["cik"], cutoff_date, meta["currency"])
        reconciliation = reconcile_independent_with_guidance(independent, guidance)
        cases[ticker] = {
            "as_of": cutoff_date,
            "independent_forecast": {
                key: independent.get(key)
                for key in (
                    "available",
                    "guidance_blind",
                    "base_year",
                    "base_revenue",
                    "base_source",
                    "forecast_years",
                    "basis_kind",
                    "mechanism",
                    "revenue_growth",
                    "operating_margin",
                    "margin_basis_kind",
                    "explained_share_history",
                    "unexplained_residual_share",
                    "growth_observation_count",
                    "observation_count",
                    "confidence",
                    "latest_observation_lag_days",
                    "uncertainty",
                    "series_used",
                    "limitations",
                    "refusal",
                    "input_fingerprint",
                )
            },
            "guidance_reconciliation": reconciliation,
            "operating_history": {
                "document_count": history_data.get("document_count"),
                "observation_count": history_data.get("observation_count"),
                "conflict_count": len(history_data.get("conflicts") or []),
                "comparable_series_count": sum(1 for row in history_data.get("series") or [] if row.get("comparable")),
                "max_comparable_periods": max((int(row.get("observation_count") or 0) for row in history_data.get("series") or [] if row.get("comparable")), default=0),
                "limitations": history_data.get("limitations"),
            },
        }

    # Point-in-time historical sanity check (diagnostic, small sample; no predictive-accuracy claim).
    backtests = {}
    for ticker in ("ADBE", "ASML", "NFLX"):
        meta = DOCS[ticker]
        doc = _load(meta["doc"])
        cutoff = meta["cutoff"]
        pit_doc, realized, base_year = _point_in_time_document(doc, cutoff)
        history_pit = acquire_operating_history(
            pit_doc,
            cache_dir=ROOT / ".cache/invest/analyze" / ticker.lower(),
            as_of=cutoff,
            ticker=ticker.lower(),
        )
        independent = compute_independent_operating_forecast(pit_doc, history_data=history_pit, horizon=3)
        history_rows = (pit_doc.get("financial_package") or {}).get("company_inputs", {}).get("history") or []
        annual_rev = sorted(
            [(str(row.get("period_end"))[:4], float((row.get("metrics") or {}).get("revenue"))) for row in history_rows if isinstance((row.get("metrics") or {}).get("revenue"), (int, float))]
        )
        base_revenue = float((pit_doc.get("financial_package") or {}).get("company_inputs", {}).get("actuals", {}).get("revenue") or (independent.get("base_revenue") or 0.0))
        trend_growth = None
        if len(annual_rev) >= 2:
            growths = [annual_rev[i][1] / annual_rev[i - 1][1] - 1.0 for i in range(1, len(annual_rev)) if annual_rev[i - 1][1] > 0]
            if growths:
                trend_growth = sum(growths[-3:]) / len(growths[-3:])
        guidance = _guidance_for(pit_doc, ticker, meta["cik"], cutoff, meta["currency"])
        guidance_growth = None
        target_period = f"FY{base_year + 1}" if base_year else None
        for commitment in guidance.get("commitments") or []:
            if commitment.get("period") != target_period or commitment.get("change_type") not in {None, "level", "growth_reported"}:
                continue
            if commitment.get("metric") == "revenue_growth" and commitment.get("midpoint") is not None:
                guidance_growth = float(commitment["midpoint"])
                break
            if commitment.get("metric") == "revenue" and commitment.get("midpoint") is not None and base_revenue > 0:
                guidance_growth = float(commitment["midpoint"]) / base_revenue - 1.0
                break
        comparison = {}
        for label, growth in (
            ("flat_baseline", 0.0),
            ("historical_financial_trend", trend_growth),
            ("independent_operating_forecast", (independent.get("revenue_growth") or [None])[0] if independent.get("available") else None),
            ("management_guidance_available_at_cutoff", guidance_growth),
        ):
            if growth is None or base_revenue <= 0:
                comparison[label] = None
                continue
            forecast_revenue = base_revenue * (1.0 + growth)
            comparison[label] = {
                "growth": round(float(growth), 6),
                "forecast_revenue": round(forecast_revenue, 2),
                "realized_revenue": round(realized, 2) if realized is not None else None,
                "absolute_error": round(forecast_revenue - realized, 2) if realized is not None else None,
                "percentage_error": round((forecast_revenue / realized - 1.0), 4) if realized else None,
            }
        backtests[ticker] = {
            "cutoff": cutoff,
            "base_year": base_year,
            "base_revenue": base_revenue,
            "realized_next_year_revenue": realized,
            "realized_next_year_source": "frozen financial history row for base_year+1 (used only for evaluation, not forecast input)",
            "independent_forecast": {
                "available": independent.get("available"),
                "basis_kind": independent.get("basis_kind"),
                "revenue_growth": (independent.get("revenue_growth") or [None])[0] if independent.get("available") else None,
                "confidence": independent.get("confidence"),
                "refusal": independent.get("refusal"),
                "limitations": independent.get("limitations"),
                "latest_observation_lag_days": independent.get("latest_observation_lag_days"),
            },
            "comparison": comparison,
            "operating_history_documents": history_pit.get("document_count"),
            "operating_history_observations": history_pit.get("observation_count"),
            "operating_history_cutoff": history_pit.get("cutoff_resolution"),
        }

    payload = {
        "schema": "m7_5_3_1_operating_forecasts_v1",
        "execution_mode": "RECOMPUTE on frozen evidence + cached public documents; 0 AI; 0 external calls",
        "ai_calls": 0,
        "ai_cost_eur": 0.0,
        "guidance_blind_method": "independent forecast consumes only point-in-time historical operating observations and reported financial history; it has no management-guidance, analyst, market-implied or guidance-influenced assumption inputs",
        "current_cases": cases,
        "historical_point_in_time_diagnostic": {
            "note": "Small-sample diagnostic only; not a claim of predictive accuracy; comprehensive calibration/backtesting deferred to Milestone 9. Historical vintages are restricted by point-in-time publication cutoff.",
            "cases": backtests,
        },
    }
    (ROOT / "docs/audit/m7_5_3_1_operating_forecasts.json").write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "current": {
                    t: {
                        "available": c["independent_forecast"]["available"],
                        "basis": c["independent_forecast"]["basis_kind"],
                        "growth1": round((c["independent_forecast"]["revenue_growth"] or [0])[0], 3) if c["independent_forecast"]["revenue_growth"] else None,
                        "margin1": round((c["independent_forecast"]["operating_margin"] or [0])[0], 3) if c["independent_forecast"]["operating_margin"] else None,
                        "conf": c["independent_forecast"]["confidence"],
                        "outcomes": (c["guidance_reconciliation"] or {}).get("outcomes"),
                    }
                    for t, c in cases.items()
                },
                "backtest": {t: {"base_year": b["base_year"], "realized": b["realized_next_year_revenue"], "comparison": b["comparison"]} for t, b in backtests.items()},
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
