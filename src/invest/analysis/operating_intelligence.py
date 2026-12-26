"""Shared production services for historical operating evidence, independent forecasts and reconciliation.

Both the isolated dev component runner and ordinary analysis orchestration call these functions so
there is one production implementation rather than parallel dev-only logic.
"""

from __future__ import annotations

from pathlib import Path

from .capital_allocation import analyze_capital_allocation
from .cutoffs import resolve_analytical_cutoff
from .independent_forecast import (
    compute_independent_operating_forecast,
    reconcile_independent_with_guidance,
)
from .operating_history import acquire_operating_history, comparable_series_summary


def build_operating_history_for_document(
    document: dict,
    *,
    cache_dir: str | Path,
    as_of: str | None = None,
    ticker: str | None = None,
    max_documents: int = 400,
) -> dict:
    """Acquire cutoff-aware historical operating observations through the production acquisition service."""
    return acquire_operating_history(document, cache_dir=cache_dir, as_of=as_of, ticker=ticker, max_documents=max_documents)


def build_independent_forecast_for_document(
    document: dict,
    *,
    history_data: dict,
    horizon: int = 5,
) -> dict:
    """Compute the frozen guidance-blind independent forecast from supplied operating history."""
    return compute_independent_operating_forecast(document, history_data=history_data, horizon=horizon)


def build_independent_forecast_from_cache(
    document: dict,
    *,
    cache_dir: str | Path,
    as_of: str | None = None,
    ticker: str | None = None,
    horizon: int = 5,
    history_data: dict | None = None,
) -> tuple[dict, dict]:
    """Build history when needed and return the independent forecast plus the history bundle."""
    if history_data is None:
        history_data = build_operating_history_for_document(document, cache_dir=cache_dir, as_of=as_of, ticker=ticker)
    forecast = build_independent_forecast_for_document(document, history_data=history_data, horizon=horizon)
    return forecast, history_data


def build_operating_intelligence(
    document: dict,
    *,
    cache_dir: str | Path,
    as_of: str | None = None,
    ticker: str | None = None,
    horizon: int = 5,
    structured_guidance: dict | None = None,
    history_data: dict | None = None,
    include_capital: bool = True,
) -> dict:
    """Single production bundle used by stage execution and ordinary analysis."""
    resolution = resolve_analytical_cutoff(document if as_of is None else None, as_of=as_of)
    if history_data is None and resolution.ok:
        history_data = build_operating_history_for_document(
            document,
            cache_dir=cache_dir,
            as_of=resolution.cutoff_date.isoformat(),
            ticker=ticker,
        )
    history_data = history_data or {
        "available": False,
        "cutoff_resolution": resolution.as_dict(),
        "refusal": resolution.refusal,
        "observations": [],
        "series": [],
        "conflicts": [],
        "documents": [],
        "limitations": [f"operating history refused: {resolution.status}"],
    }
    independent = (
        build_independent_forecast_for_document(document, history_data=history_data, horizon=horizon)
        if resolution.ok
        else {
            "available": False,
            "schema": "independent_operating_forecast_v1",
            "guidance_blind": True,
            "cutoff_resolution": resolution.as_dict(),
            "refusal": resolution.refusal,
            "limitations": [f"independent forecast refused: {resolution.status}"],
        }
    )
    reconciliation = reconcile_independent_with_guidance(independent, structured_guidance) if structured_guidance is not None else None
    capital = analyze_capital_allocation(document.get("financial_package") or {}) if include_capital else None
    return {
        "schema": "operating_intelligence_v1",
        "cutoff_resolution": resolution.as_dict(),
        "operating_history": history_data,
        "history_coverage": comparable_series_summary(history_data),
        "independent_forecast": independent,
        "guidance_reconciliation": reconciliation,
        "capital_allocation": capital,
        "guidance_used_in_independent_forecast": False,
    }


def independent_forecast_as_driver(independent: dict | None) -> dict:
    """Convert an independent forecast to the existing apply_driver_forecast input shape."""
    if not isinstance(independent, dict):
        return {"available": False}
    return {
        "available": bool(independent.get("available") and independent.get("revenue_growth")),
        "basis_kind": independent.get("basis_kind"),
        "forecast_classification": independent.get("forecast_classification"),
        "is_independent_operating_forecast": independent.get("is_independent_operating_forecast"),
        "effective_forecast_evidence_freshness": independent.get("effective_forecast_evidence_freshness"),
        "reliability": independent.get("reliability"),
        "revenue_growth": independent.get("revenue_growth"),
        "operating_margin": independent.get("operating_margin") or None,
        "margin_basis_kind": independent.get("margin_basis_kind"),
        "confidence": independent.get("confidence"),
        "evidence_ids": independent.get("evidence_ids") or [],
        "margin_evidence_ids": independent.get("evidence_ids") or [],
        "source_kind": "independent_operating_forecast",
        "explained_share_history": independent.get("explained_share_history"),
        "unexplained_residual_share": independent.get("unexplained_residual_share"),
        "margin_confidence": independent.get("confidence"),
    }


def select_final_forecast_driver(
    independent: dict | None,
    reconciliation: dict | None,
    guidance_driver: dict | None = None,
) -> tuple[dict | None, dict]:
    """Shared final-adoption policy used by ordinary analysis and attribution stages.

    The frozen independent forecast remains the adopted base. Management guidance is never
    automatically adopted, even when reconciliation classifies it as more credible; such a
    classification is surfaced as a recommendation requiring explicit review. Disagreement is
    retained, uncertainty is widened by scenario ranges, and guidance is never mechanically
    averaged into the independent view.
    """
    independent = independent if isinstance(independent, dict) else {}
    reconciliation = reconciliation if isinstance(reconciliation, dict) else {}
    if independent.get("available"):
        driver = independent_forecast_as_driver(independent)
        rows = {row.get("assumption"): row for row in reconciliation.get("rows") or []}
        guidance_recommended_revenue = rows.get("revenue_growth_year1", {}).get("outcome") == "guidance_more_credible"
        guidance_recommended_margin = rows.get("operating_margin_year1", {}).get("outcome") == "guidance_more_credible"
        driver["basis_kind"] = "independent_operating_forecast_reconciled"
        driver["source_kind"] = "evidence_reconciled_final"
        manual_review_required = bool(
            guidance_recommended_revenue or guidance_recommended_margin or reconciliation.get("manual_review_required") or reconciliation.get("material_unresolved_disagreement")
        )
        meta = {
            "adopted_variant": "evidence_reconciled_final",
            "independent_used": True,
            "guidance_adopted_for_revenue": False,
            "guidance_adopted_for_margin": False,
            "guidance_recommended_for_revenue": guidance_recommended_revenue,
            "guidance_recommended_for_margin": guidance_recommended_margin,
            "manual_review_required": manual_review_required,
            "reconciliation_outcomes": reconciliation.get("outcomes"),
            "material_unresolved_disagreement": bool(reconciliation.get("material_unresolved_disagreement")),
            "policy": (
                "independent forecast remains the adopted base; management guidance never automatically replaces it; "
                "guidance_more_credible is a recommendation for explicit review; mechanical averaging forbidden"
            ),
            "reason": (
                "guidance was assessed more credible for at least one assumption, but adoption requires explicit review; "
                "the frozen independent forecast remains the adopted base and the competing management view is preserved"
                if (guidance_recommended_revenue or guidance_recommended_margin)
                else ("material independent-vs-guidance disagreement retained with the independent forecast as the adopted base assumption; uncertainty widened by scenario ranges")
                if reconciliation.get("material_unresolved_disagreement")
                else ("independent forecast retained; guidance corroborates, is incompatible/stale, or is insufficient rather than overriding the independent view")
            ),
        }
        return driver, meta
    if isinstance(guidance_driver, dict) and guidance_driver.get("available"):
        return guidance_driver, {
            "adopted_variant": "guidance_extrapolated_fallback",
            "independent_used": False,
            "guidance_adopted_for_revenue": True,
            "guidance_adopted_for_margin": True,
            "manual_review_required": True,
            "policy": "independent forecast unavailable; existing guidance path retained as an explicit fallback with manual review required",
            "reason": "no independent operating forecast was available; guidance fallback is not an independent forecast and requires explicit review before allocation",
        }
    return None, {
        "adopted_variant": "historical_baseline",
        "independent_used": False,
        "guidance_adopted_for_revenue": False,
        "guidance_adopted_for_margin": False,
        "manual_review_required": True,
        "policy": "neither independent forecast nor applicable guidance path available",
        "reason": "no independent forecast or guidance path could be applied; historical baseline retained with manual review required",
    }
