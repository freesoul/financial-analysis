# pylint: disable=line-too-long,too-many-locals,too-many-branches,too-many-statements,too-many-arguments,too-many-return-statements,import-outside-toplevel
"""Milestone 7.4 WP14 — unified integrated portfolio analysis and reporting.

One production workflow composes the existing engines (research orchestration, red flags,
fundamental valuation, expected returns, risk/covariance, economic exposure, shared-factor
stress, strategic allocation, optimization constraints, transaction simulation and
counterfactuals) into a single private report rendered coherently as JSON, Markdown, Excel
and standalone interactive HTML.

The report is intentionally private: absolute balances, positions, tax lots and broker details
are written only under the gitignored cache directory. Public documentation/audit artifacts
contain only sanitized aggregates and counts.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote as _url_quote

from .. import progress
from ..coercion import to_float
from ..formatting import format_number, format_ratio_percent
from ..markdown import markdown_cell, markdown_table
from ..redflags.portfolio_service import DEFAULT_ANALYSES_DIR, DEFAULT_CACHE_DIR, _AnalysisLibrary
from ..reporting.render import report_to_json
from ..valuation.workbook import write_xlsx
from .company_report_artifacts import write_company_research_reports
from .coverage import _outcome_stage_summary
from .decision_engine import build_decision_report
from .factors import economic_factor_exposure_analysis
from .integrated_html import render_integrated_html
from .research_orchestration import base_total_and_currency, build_research_plan, execute_research_plan, load_research_state, normalise_unique_issuers, resolve_parallel_workers
from .research_outcomes import assessment_outcome
from .research_signals import collect_priority_context
from .sector_reporting import build_sector_analysis, render_sector_analysis
from .selective_inputs import build_selective_invalidation_plan
from .stress import default_stress_scenarios, stress_test

INTEGRATED_SCHEMA = "m7_4_integrated_portfolio_analysis_v1"
DEFAULT_SCENARIOS = (
    "equity_decline_20",
    "global_recession",
    "stagflation",
    "rates_up_100bp",
    "semiconductor_decline_40",
    "ai_capex_contraction",
    "taiwan_supply_chain_disruption",
    "oil_increase_50",
    "crypto_collapse_60",
)

REPORT_SECTIONS = (
    (1, "Executive summary"),
    (2, "Inputs and provenance"),
    (3, "Portfolio sources and combined breakdown"),
    (4, "Accounting and NAV reconciliation"),
    (5, "Data quality and disclosures"),
    (6, "Research plan and automatic acquisition"),
    (7, "Coverage funnel and missing-evidence root causes"),
    (8, "Company findings"),
    (9, "Economic exposure and dependency graph"),
    (10, "Industry and strategic groups"),
    (11, "Fundamental scenarios"),
    (12, "Valuation ranges"),
    (13, "Expected returns"),
    (14, "Risk and covariance"),
    (15, "Integrated stress testing"),
    (16, "Strategic allocation"),
    (17, "Feasibility and optimization methods"),
    (18, "Constraint enforcement statuses"),
    (19, "Recommended portfolio and security weights"),
    (20, "Transactions, costs, funding and tax lots"),
    (21, "Counterfactuals and alternatives"),
    (22, "Final recommendation, limitations and matters requiring review"),
    (23, "Reproducibility and provenance"),
)


# Shared scalar coercion (rejects booleans and non-finite values).
_num = to_float


def _round(value, digits=6):
    number = _num(value)
    return None if number is None else round(number, digits)


def _analysis_map_for_positions(computed: dict, execution_analyses: dict, provided: dict | None = None) -> dict:
    """Key acquired analyses by every position identifier the risk/stress engines consult."""
    result: dict = {}
    for key, value in (provided or {}).items():
        if isinstance(value, dict):
            result[str(key).upper()] = value
    analyses = execution_analyses or {}
    positions = computed.get("positions") or []
    for position in positions:
        issuer_id = str(position.get("issuer_id") or "")
        analysis = analyses.get(issuer_id)
        if analysis is None:
            ticker = str(position.get("symbol") or position.get("ticker") or "").upper()
            for candidate in (ticker, issuer_id.upper()):
                if candidate in analyses:
                    analysis = analyses[candidate]
                    break
        if analysis is None:
            # match against identity ticker/name
            for record in analyses.values():
                identity = record.get("identity") if isinstance(record.get("identity"), dict) else {}
                tickers = {str(record.get("ticker") or "").upper(), str(identity.get("ticker") or "").upper()}
                if issuer_id.upper() in tickers or ticker in tickers:
                    analysis = record
                    break
        if analysis is None:
            continue
        for key in (position.get("listing_id"), position.get("symbol"), position.get("issuer_id"), position.get("instrument_id")):
            if key is not None:
                result[str(key).upper()] = analysis
    return result


def _summarize_stress(stress_result: dict | None, scenarios: list[str] | tuple[str, ...] | None = None) -> dict:
    if not stress_result:
        return {"status": "unavailable", "reason": "no market data supplied", "scenarios": {}}
    definitions = default_stress_scenarios()
    rows = {}
    for name, scenario in (stress_result.get("scenarios") or {}).items():
        if not isinstance(scenario, dict):
            continue
        definition = definitions.get(name) or {}
        factor_shocks = definition.get("factor_shocks") or {}
        rows[name] = {
            "label": scenario.get("label") or definition.get("label") or name,
            "applicable": scenario.get("applicable"),
            "methodology": scenario.get("methodology"),
            "transmitted_to_market_value": scenario.get("transmitted_to_market_value"),
            "loss_base": _round(scenario.get("loss_base"), 2),
            "loss_pct_nav": _round(scenario.get("loss_pct_nav"), 4),
            "loss_by_factor": scenario.get("loss_by_factor"),
            "loss_by_asset_class": scenario.get("loss_by_asset_class"),
            "factor_shocks": factor_shocks,
            "shared_factor_scenario": bool(factor_shocks),
            "unresolved_stress_risks": scenario.get("unresolved_stress_risks"),
            "unresolved_exposure_base": _round(scenario.get("unresolved_exposure_base"), 2),
            "unresolved_exposure_pct_nav": _round(scenario.get("unresolved_exposure_pct_nav"), 4),
            "does_not_imply_zero_impact_for_unresolved": scenario.get("does_not_imply_zero_impact_for_unresolved"),
        }
    shared = {name: row for name, row in rows.items() if row.get("shared_factor_scenario")}
    worst = max(
        ((name, row) for name, row in rows.items() if row.get("loss_base") is not None),
        key=lambda item: float(item[1].get("loss_base") or 0.0),
        default=(None, None),
    )
    return {
        "status": stress_result.get("status") or "computed",
        "scenario_names": list(rows.keys()),
        "scenarios": rows,
        "shared_factor_scenarios": shared,
        "worst_scenario": {"name": worst[0], **(worst[1] or {})} if worst[0] else None,
        "unresolved_stress_risks": stress_result.get("unresolved_stress_risks"),
        "note": stress_result.get("note") or "Unresolved exposures are reported explicitly and are not treated as zero impact.",
    }


def _summarize_factors(factor_analysis: dict | None, *, nav: float | None = None) -> dict:
    if not factor_analysis:
        return {"status": "unavailable", "reason": "market data or factor inputs unavailable", "factor_exposures": {}, "shared_factors": []}
    rows = []
    exposures = factor_analysis.get("factor_exposures") or {}
    if not isinstance(exposures, Mapping):
        exposures = {}
    for factor_id, row in exposures.items():
        if not isinstance(row, dict):
            continue
        allocated = row.get("allocated_exposure_base")
        pct_nav = row.get("allocated_exposure_pct_nav")
        if pct_nav is None and nav and allocated is not None:
            pct_nav = float(allocated) / float(nav)
        rows.append(
            {
                "factor_id": factor_id,
                "label": row.get("label"),
                "allocated_exposure_base": allocated,
                "allocated_exposure_pct_nav": _round(pct_nav, 6),
                "unresolved_risk": row.get("unresolved_risk"),
                "positions": row.get("positions") or row.get("contributors"),
                "evidence": row.get("evidence"),
            }
        )
    rows.sort(key=lambda row: abs(float(row.get("allocated_exposure_base") or 0.0)), reverse=True)
    shared = [
        row
        for row in rows
        if (isinstance(row.get("positions"), (list, tuple)) and len(row.get("positions") or []) > 1) or row.get("unresolved_risk")
    ]
    return {
        "status": factor_analysis.get("status") or "computed",
        "factor_exposures": {row["factor_id"]: row for row in rows},
        "factor_exposure_rows": rows,
        "shared_factors": shared[:15],
        "dependency_summary": factor_analysis.get("dependency_summary") or factor_analysis.get("summary"),
        "missing_dependencies": factor_analysis.get("missing_exposures") or factor_analysis.get("unresolved"),
        "note": factor_analysis.get("note"),
    }


def _company_findings(assessments: list[dict], decisions: dict | None = None) -> dict:
    decisions_by_issuer = {str(item.get("issuer_id") or item.get("ticker")): item for item in ((decisions or {}).get("decisions") or []) if isinstance(item, dict)}
    categories: dict[str, dict] = {}
    per_issuer = []
    for assessment in assessments or []:
        issuer_id = str(assessment.get("issuer_id") or assessment.get("ticker"))
        components = assessment.get("components") or {}
        states = {}
        notes = {}
        for key, value in components.items():
            if isinstance(value, dict):
                state = value.get("state") or value.get("status")
                if state is not None:
                    states[key] = state
                for note_key in ("reason", "note", "summary"):
                    if value.get(note_key):
                        notes[key] = str(value.get(note_key))[:300]
                        break
        decision = decisions_by_issuer.get(issuer_id) or {}
        expected = assessment.get("expected_return_bounded") or {}
        per_issuer.append(
            {
                "issuer_id": issuer_id,
                "ticker": assessment.get("ticker") or assessment.get("analysis_ticker"),
                "issuer_name": assessment.get("issuer_name"),
                "status": assessment.get("status"),
                "reason": assessment.get("reason"),
                "classification": decision.get("classification"),
                "action_type": decision.get("action_type"),
                "reasoning": decision.get("economic_rationale") or decision.get("reason"),
                "principal_risks": decision.get("principal_risks") or [],
                "counter_thesis": decision.get("counter_thesis") or [],
                "component_states": states,
                "component_notes": notes,
                "red_flags_state": (components.get("red_flags") or {}).get("state") if isinstance(components.get("red_flags"), dict) else None,
                "expected_return_basis": expected.get("canonical_return_basis") or expected.get("return_basis"),
                "expected_return_company_specific": bool(expected.get("company_specific")),
                "eligibility": assessment.get("eligibility"),
                "research_outcome": assessment.get("research_outcome"),
                "calculation_status": (assessment.get("publication_evidence") or {}).get("calculation_status") or assessment.get("calculation_status"),
                "publication_typed_reasons": list((assessment.get("publication_evidence") or {}).get("typed_reasons") or []),
                "identity_quarantined": bool(assessment.get("identity_quarantined")),
            }
        )
        for key, state in states.items():
            entry = categories.setdefault(key, {"categories": key, "issuers": 0, "available_or_partial": 0, "notable": 0, "examples": []})
            entry["issuers"] += 1
            if state in {"available", "partial"}:
                entry["available_or_partial"] += 1
            if notes.get(key):
                entry["notable"] += 1
                if len(entry["examples"]) < 5:
                    entry["examples"].append({"issuer_id": issuer_id, "state": state, "note": notes[key]})
    return {
        "categories": {key: value for key, value in sorted(categories.items())},
        "per_issuer": per_issuer,
        "note": (
            "Red flags, management, guidance, thesis, capital allocation, financial quality, "
            "competitive position and economic validation are reported from the same acquisition "
            "used for expected returns; unavailable evidence is never treated as healthy."
        ),
    }


def _valuation_summary(assessments: list[dict]) -> dict:
    rows = []
    for assessment in assessments or []:
        components = assessment.get("components") or {}
        intrinsic = components.get("intrinsic_valuation") or {}
        price = components.get("listing_price") or {}
        uncertainty = components.get("valuation_uncertainty") or {}
        dispersion = components.get("method_dispersion") or {}
        reverse = components.get("reverse_dcf") or {}
        bounded = assessment.get("expected_return_bounded") or {}
        rows.append(
            {
                "issuer_id": assessment.get("issuer_id"),
                "ticker": assessment.get("ticker"),
                "status": assessment.get("status"),
                "reason": assessment.get("reason"),
                "valuation_state": intrinsic.get("state") or intrinsic.get("valuation_status"),
                "base_value_per_share": intrinsic.get("base_value_per_share"),
                "valuation_currency": assessment.get("valuation_currency"),
                "market_price": price.get("price"),
                "market_price_currency": price.get("currency") or assessment.get("price_currency"),
                "upside_to_base": _round(
                    (float(intrinsic.get("base_value_per_share")) / float(price.get("price")) - 1.0) if _num(intrinsic.get("base_value_per_share")) and _num(price.get("price")) else None
                ),
                "uncertainty": {
                    "confidence_label": uncertainty.get("confidence_label"),
                    "confidence_score": uncertainty.get("confidence_score"),
                    "uncertainty_band": uncertainty.get("uncertainty_band"),
                    "expected_return_confidence": uncertainty.get("expected_return_confidence"),
                    "method_dispersion": dispersion.get("dispersion_pct"),
                    "cross_method_dispersion": dispersion.get("cross_method_dispersion_pct", dispersion.get("dispersion_pct")),
                    "dcf_method_dispersion": dispersion.get("dcf_dispersion_pct"),
                    "dispersion_basis": dispersion.get("dispersion_basis"),
                    "dcf_dispersion_basis": dispersion.get("dcf_dispersion_basis"),
                },
                "reverse_dcf": reverse,
                "research_outcome": assessment.get("research_outcome") or (assessment_outcome(assessment) or {}).get("outcome"),
                "publishable": bool((assessment.get("publication_evidence") or {}).get("publishable")),
                "withheld": bool((assessment.get("publication_evidence") or {}).get("withheld")),
                "allocation_eligible": (assessment.get("eligibility") or {}).get("eligible_for_valuation_driven_allocation"),
                "expected_return_publishable": bounded.get("point_estimate_publishable"),
                "publication_evidence": assessment.get("publication_evidence"),
                # WP0: calculation vs publication stay independent; typed
                # reasons and their resolution evidence are propagated so a
                # withheld row names the blocking input, not a generic gate.
                "calculation_status": (assessment.get("publication_evidence") or {}).get("calculation_status") or assessment.get("calculation_status"),
                "publication_typed_reasons": list((assessment.get("publication_evidence") or {}).get("typed_reasons") or []),
                "publication_blockers": list((assessment.get("publication_evidence") or {}).get("publication_blockers") or []),
                "resolution_evidence": list((assessment.get("publication_evidence") or {}).get("resolution_evidence") or []),
                "bounded_range": (assessment.get("publication_evidence") or {}).get("bounded_range"),
                "bounded_range_supported": bool((assessment.get("publication_evidence") or {}).get("bounded_range_supported")),
                "identity_status": assessment.get("identity_status"),
                "identity_quarantined": bool(assessment.get("identity_quarantined")),
                "diagnostic_expected_return": assessment.get("diagnostic_expected_return"),
                "valuation_withheld": (assessment.get("publication_evidence") or {}).get("withheld"),
                "missing_information": intrinsic.get("missing_information") or [],
                "unresolved_claims": intrinsic.get("unresolved_claims") or [],
                "target_depth": assessment.get("target_depth"),
                "achieved_depth": assessment.get("achieved_depth"),
                "coverage_status": assessment.get("coverage_status"),
                "coverage_action": assessment.get("coverage_action"),
                "next_action": assessment.get("next_action"),
                "policy_version": assessment.get("policy_version"),
                "queue_since": assessment.get("queue_since"),
                "deferral_count": assessment.get("deferral_count"),
            }
        )
    return {
        "issuers": len(rows),
        "rows": rows,
        "note": "Valuation ranges preserve method dispersion, conditional status and unresolved claims; withheld valuations are not promoted to point estimates.",
    }


def _expected_return_summary(assessments: list[dict], provenance: dict | None) -> dict:
    rows = []
    for assessment in assessments or []:
        bounded = assessment.get("expected_return_bounded") or {}
        full = assessment.get("expected_returns") or {}
        rows.append(
            {
                "issuer_id": assessment.get("issuer_id"),
                "ticker": assessment.get("ticker"),
                "available": bounded.get("available"),
                "expected_return_annual": bounded.get("expected_return"),
                "downside": bounded.get("downside"),
                "upside": bounded.get("upside"),
                "confidence": bounded.get("confidence"),
                "return_basis": bounded.get("return_basis"),
                "canonical_return_basis": bounded.get("canonical_return_basis") or full.get("canonical_return_basis"),
                "total_return_conditional": bounded.get("total_return_conditional"),
                "distribution_available": full.get("distribution_available", bounded.get("distribution_available")),
                "distribution_basis": full.get("distribution_basis") or bounded.get("distribution_basis"),
                "distribution_state": full.get("distribution_state") or bounded.get("distribution_state"),
                "distribution_classification": full.get("distribution_classification") or full.get("distribution_state") or bounded.get("distribution_state"),
                "refusal_reason": bounded.get("reason") or full.get("refusal_reason"),
                "expected_return_capped": bounded.get("capped"),
                "expected_return_uncapped": bounded.get("uncapped", full.get("expected_return_annual")),
                "expected_return_cap": bounded.get("cap"),
                "expected_return_floor": bounded.get("floor"),
                "downside_uncapped": bounded.get("downside_uncapped"),
                "upside_uncapped": bounded.get("upside_uncapped"),
                "bounds_semantics": bounded.get("bounds_semantics") or full.get("bounds_semantics"),
                "bounds_inconsistent": bounded.get("bounds_inconsistent", full.get("bounds_inconsistent")),
                "return_reconciliation_note": full.get("return_reconciliation_note"),
                "return_limitations": full.get("return_limitations") or [],
                "company_specific": bounded.get("company_specific"),
                "company_specific_observation": bounded.get("company_specific_observation"),
                "point_estimate_publishable": bool((assessment.get("publication_evidence") or {}).get("publishable")),
                "publishable": bool((assessment.get("publication_evidence") or {}).get("publishable")),
                "withheld": bool((assessment.get("publication_evidence") or {}).get("withheld")),
                "publication_status": (assessment.get("publication_evidence") or {}).get("status"),
                "publication_reason": (assessment.get("publication_evidence") or {}).get("reason"),
                "publication_evidence": assessment.get("publication_evidence"),
                "calculation_status": (assessment.get("publication_evidence") or {}).get("calculation_status") or assessment.get("calculation_status"),
                "publication_typed_reasons": list((assessment.get("publication_evidence") or {}).get("typed_reasons") or []),
                "identity_quarantined": bool(assessment.get("identity_quarantined")),
                "return_lifecycle": assessment.get("return_lifecycle"),
                "diagnostic_expected_return": assessment.get("diagnostic_expected_return"),
                "horizon_years": bounded.get("horizon_years") or full.get("headline_horizon_years"),
                "horizons_supported": full.get("horizons_supported"),
                "horizons": full.get("horizons"),
                "expected_return_cumulative": full.get("expected_return_cumulative"),
                "downside_return_cumulative": full.get("downside_return_cumulative"),
                "upside_return_cumulative": full.get("upside_return_cumulative"),
                "uncertainty": full.get("uncertainty") or full.get("uncertainty_band"),
                "share_count_audit": full.get("share_count_audit"),
            }
        )
    return {
        "issuers": len(rows),
        "rows": rows,
        "provenance": provenance,
        "note": "Annualized and cumulative horizons are reported separately with basis, provenance and share-count audit; price-only returns are not presented as total shareholder returns.",
    }


def _work_disposition_summary(plan: dict, execution: dict, assessments: list[dict]) -> dict:
    """WP0 planned / executed / reused / deferred work, with counts and NAV.

    Execution disposition is mutually exclusive per issuer (deferred >
    executed > reused > other); the planned entry is a pre-execution view
    and may overlap execution categories.  NAV is summed from assessment
    listing values keyed by issuer so it agrees with the coverage funnel.
    """
    nav_by_issuer: dict[str, float] = {}
    for assessment in assessments or []:
        if not isinstance(assessment, dict) or not assessment.get("issuer_id"):
            continue
        total = 0.0
        for row in assessment.get("listings") or []:
            if isinstance(row, dict):
                total += float(_num(row.get("market_value_base")) or 0.0)
        key = str(assessment.get("issuer_id"))
        nav_by_issuer[key] = nav_by_issuer.get(key, 0.0) + total

    def entry(key, issuer_ids):
        chosen = [str(item) for item in issuer_ids if str(item) in nav_by_issuer or True]
        nav_amount = round(sum(nav_by_issuer.get(item, 0.0) for item in chosen), 2)
        return {"category": key, "issuers": len(chosen), "issuer_ids": chosen, "nav": nav_amount}

    execution_rows = [row for row in (execution.get("issuers") or []) if isinstance(row, dict) and row.get("issuer_id")]
    deferred, executed, reused, other = [], [], [], []
    for row in execution_rows:
        issuer_id = str(row.get("issuer_id"))
        status = str(row.get("status") or "")
        budget_status = str(row.get("budget_status") or "")
        if status.startswith("deferred_") or budget_status.startswith("deferred_"):
            deferred.append(issuer_id)
        elif status == "researched":
            executed.append(issuer_id)
        elif status == "cached":
            reused.append(issuer_id)
        else:
            other.append(issuer_id)
    planned_ids = [
        str(row.get("issuer_id"))
        for row in (plan.get("issuers") or [])
        if isinstance(row, dict) and row.get("issuer_id") and str(row.get("planned_depth") or "") in {"quick", "standard", "deep"}
    ]
    return {
        "planned": entry("planned", planned_ids),
        "executed": entry("executed", executed),
        "reused": entry("reused", reused),
        "deferred": entry("deferred", deferred),
        "other": entry("other", other),
        "note": (
            "Planned is the pre-execution plan view; executed/reused/deferred/other are the mutually "
            "exclusive execution disposition. Deferred work is not completed coverage and reused cached "
            "research is not newly executed work."
        ),
    }


def _wp0_outcome_stage_summary(research: dict, assessments: list[dict]) -> dict:
    """Recompute WP0 stage counts+NAV after assessment enrichment.

    The decision-report coverage funnel is built before integrated enriches
    assessments with execution target/achieved depth and identity status, so
    merge those typed fields into funnel rows and reuse the coverage helper
    (single predicate implementation) for the reported summary.
    """
    funnel = (research or {}).get("coverage_funnel") if isinstance((research or {}).get("coverage_funnel"), dict) else {}
    rows = [row for row in (funnel.get("per_issuer") or []) if isinstance(row, dict)]
    if not rows:
        return dict((research or {}).get("outcome_stage_summary") or {})
    by_issuer = {str(a.get("issuer_id")): a for a in assessments or [] if isinstance(a, dict) and a.get("issuer_id")}
    merged = []
    for row in rows:
        assessment = by_issuer.get(str(row.get("issuer_id"))) or {}
        merged_row = dict(row)
        for key in ("target_depth", "achieved_depth", "coverage_status", "coverage_action", "identity_status", "identity_conflict"):
            if assessment.get(key) is not None:
                merged_row[key] = assessment.get(key)
        if assessment.get("identity_unverified") is True:
            merged_row["identity_unverified"] = True
        if assessment.get("identity_quarantined") is True:
            merged_row["publishable_valuation"] = False
            merged_row["decision_ready"] = False
            if merged_row.get("calculation_status") == "published_point":
                merged_row["calculation_status"] = "diagnostic_calculation" if merged_row.get("diagnostic_only_valuation") else "no_calculation"
        merged.append(merged_row)
    denominators_flat = dict(funnel.get("denominator_navs") or {})
    if not denominators_flat:
        raw = research.get("coverage_denominators") or {}
        denominators_flat = {
            key: (value.get("nav") if isinstance(value, dict) else value)
            for key, value in raw.items()
            if key in {"total_accounting_nav", "research_eligible_nav"}
        }
    return _outcome_stage_summary(merged, denominators_flat)


def _investor_holdings_block(assessments: list[dict], plan: dict, execution: dict, source_breakdown: dict, risk_decision_audit: dict, nav) -> dict:
    """Exact per-issuer research metrics for the investor holdings view.

    Built only from objects already in memory during assembly (assessments,
    plan/execution rows and the executed analyses); no cache is reopened.
    Provenance is gated on acceptance: dates/depths/spend are published only
    from the accepted analysis artifact (its own ``as_of`` first) or an
    affirmative successful execution/assessment record.  Cache-candidate,
    rejected, failed and deferred dates are never published, and requested
    depth is recorded separately (``requested_depth``) instead of being
    shown as achieved.  ``recorded_ai_spend_usd`` is the per-artifact USD
    recorded in ``ai_usage`` (a recorded cost *estimate*, not cumulative
    run cost) unless the execution cost basis is actual; positively
    completed statements-only acquisition records a real zero, an EUR-only
    estimate fallback is ``partial``, and anything else unrecorded stays
    ``unknown``.  Dependencies are the accepted economic dependency edges
    in the artifact: total ``dependencies_found`` split into quantitative
    (with a quantified sensitivity) and qualitative (non-quantified) edges.
    """
    nav_value = _num(nav)
    plan_rows = {str(row.get("issuer_id")): row for row in (plan.get("issuers") or []) if isinstance(row, dict) and row.get("issuer_id")}
    non_eligible_rows = {
        str(row.get("issuer_id")): row
        for row in (plan.get("non_eligible") or [])
        if isinstance(row, dict) and row.get("issuer_id")
    }
    execution_rows = {
        str(row.get("issuer_id")): row for row in (execution.get("issuers") or []) if isinstance(row, dict) and row.get("issuer_id")
    }
    analyses = execution.get("analyses") or {}
    outcomes = execution.get("outcomes") or {}
    asset_by_symbol: dict[str, str] = {}
    for row in source_breakdown.get("holdings") or []:
        if isinstance(row, dict) and row.get("symbol") and row.get("asset_class"):
            asset_by_symbol[str(row["symbol"]).upper()] = str(row["asset_class"])
    audit_asset_by_issuer: dict[str, str] = {}
    for row in (risk_decision_audit or {}).get("per_security") or []:
        if isinstance(row, dict) and row.get("issuer_id") and row.get("asset_class"):
            audit_asset_by_issuer[str(row["issuer_id"])] = str(row["asset_class"])

    def _date_part(value) -> str | None:
        if not value:
            return None
        text = str(value).strip()
        try:
            return datetime.fromisoformat(text[:10]).date().isoformat()
        except ValueError:
            return None

    def _pick(row_map: dict, *keys):
        for key in keys:
            if key and str(key) in row_map:
                return row_map[str(key)]
        return {}

    rows = []
    for assessment in assessments or []:
        if not isinstance(assessment, dict):
            continue
        issuer_id = str(assessment.get("issuer_id") or assessment.get("ticker") or "")
        if not issuer_id:
            continue
        ticker = str(assessment.get("ticker") or assessment.get("analysis_ticker") or issuer_id)
        keys = (issuer_id, assessment.get("analysis_ticker"), ticker)
        exec_row = _pick(execution_rows, *keys)
        plan_row = _pick(plan_rows, *keys)
        non_eligible = _pick(non_eligible_rows, issuer_id, ticker)
        analysis = {}
        for key in keys:
            candidate = analyses.get(str(key)) if isinstance(analyses, dict) else None
            if isinstance(candidate, dict):
                analysis = candidate
                break
        listings = [row for row in (assessment.get("listings") or []) if isinstance(row, dict)]
        parts = [_num(row.get("market_value_base")) for row in listings]
        value = sum(part or 0.0 for part in parts) if any(part is not None for part in parts) else None
        weight = (value / nav_value) if value is not None and nav_value else None
        if weight is None and _num(non_eligible.get("nav_weight")) is not None:
            weight = _num(non_eligible.get("nav_weight"))
            if value is None and nav_value is not None and weight is not None:
                value = round(weight * nav_value, 2)
        outcome = outcomes.get(issuer_id) if isinstance(outcomes, dict) else None
        outcome = outcome if isinstance(outcome, dict) else {}
        research_eligible = assessment.get("research_eligible") if isinstance(assessment.get("research_eligible"), bool) else (False if non_eligible else None)
        exec_status = str(exec_row.get("status") or "")
        successful_exec = exec_status in {"cached", "researched", "cached_reused", "skipped_completed"}
        failed_exec = bool(exec_status) and not successful_exec
        outcome_available = outcome.get("analysis_available") is True
        accepted_artifact = bool(analysis) and not failed_exec and (successful_exec or outcome_available or not exec_row)
        assessment_accepted = (
            not failed_exec
            and bool(assessment.get("as_of"))
            and str(assessment.get("research_outcome") or "") not in {"failed", "missing", "excluded"}
            and assessment.get("status") != "insufficient_evidence"
        )
        artifact_accepted = accepted_artifact or assessment_accepted
        if artifact_accepted:
            provenance = "accepted"
        elif exec_status.startswith("deferred"):
            provenance = "deferred"
        elif failed_exec:
            provenance = "failed"
        elif research_eligible is False or non_eligible:
            provenance = "none"
        else:
            provenance = "unknown"
        spend_usd = None
        spend_basis = None
        spend_kind = None
        actual_cost_bases = {"actual_ai_settled", "actual_reported"}
        for source_row, fields, source_kind in (
            (exec_row, ("recorded_ai_spend_usd", "actual_cost_usd", "ai_spend_usd"), "actual"),
            (exec_row, ("estimated_cost_usd",), "estimate"),
            (outcome.get("ai_usage") if isinstance(outcome.get("ai_usage"), dict) else {}, ("estimated_cost_usd",), "estimate"),
            (analysis.get("ai_usage") if isinstance(analysis.get("ai_usage"), dict) else {}, ("estimated_cost_usd",), "estimate"),
            (analysis.get("costs") if isinstance(analysis.get("costs"), dict) else {}, ("estimated_ai_cost_usd", "estimated_cost_usd"), "estimate"),
        ):
            for field in fields:
                if _num(source_row.get(field)) is not None:
                    spend_usd = _num(source_row.get(field))
                    spend_basis = f"analysis_ai_usage.{field}" if source_row is (analysis.get("ai_usage") or {}) else field
                    spend_kind = source_kind if not (source_kind == "actual" and exec_row.get("cost_basis") not in actual_cost_bases) else "estimate"
                    break
            if spend_usd is not None:
                break
        if not artifact_accepted:
            # No accepted artifact: artifact USD is not publishable for this run.
            spend_usd, spend_basis, spend_kind = None, None, None
        raw_kind = exec_row.get("acquisition_kind") or assessment.get("acquisition_kind")
        if not raw_kind and accepted_artifact and str(analysis.get("mode") or "") == "statements_only":
            raw_kind = "statements_only"
        acquisition_kind = raw_kind if artifact_accepted else None
        statements_completed = artifact_accepted and acquisition_kind == "statements_only"
        if spend_usd is not None:
            spend_status = "real_zero" if spend_usd == 0.0 else "recorded"
        elif statements_completed:
            spend_usd, spend_status, spend_basis = 0.0, "real_zero", "statements_only_no_ai"
        elif exec_row.get("cost_basis") == "estimated_fallback":
            spend_status = "partial"
        else:
            spend_status = "unknown"
        summary = analysis.get("dependency_summary") if isinstance(analysis.get("dependency_summary"), dict) else {}
        component = ((assessment.get("components") or {}).get("economic_exposure") or {}) if isinstance(assessment.get("components"), dict) else {}
        if summary and accepted_artifact:
            quant = _num(summary.get("quantitative_edges"))
            qual = _num(summary.get("qualitative_edges"))
            found = _num(summary.get("accepted_edges"))
            if found is None and quant is not None and qual is not None:
                found = quant + qual
            dependencies = {
                "found": None if found is None else int(found),
                "quantitative": None if quant is None else int(quant),
                "qualitative": None if qual is None else int(qual),
                "state": "available" if found is not None else "unknown",
            }
        elif isinstance(component, dict) and component.get("state") == "available" and artifact_accepted:
            quant = _num(component.get("quantitative_edges"))
            qual = _num(component.get("qualitative_edges"))
            found = _num(component.get("accepted_edges"))
            if found is None and quant is not None and qual is not None:
                found = quant + qual
            dependencies = {
                "found": None if found is None else int(found),
                "quantitative": None if quant is None else int(quant),
                "qualitative": None if qual is None else int(qual),
                "state": "available" if found is not None else "unknown",
            }
        elif research_eligible is False or non_eligible:
            dependencies = {"found": None, "quantitative": None, "qualitative": None, "state": "no_company_research"}
        else:
            dependencies = {"found": None, "quantitative": None, "qualitative": None, "state": "unknown"}
        achieved = exec_row.get("achieved_depth") or assessment.get("achieved_depth")
        if artifact_accepted and achieved in ("quick", "standard", "deep"):
            actual_depth = achieved
        elif accepted_artifact and str(analysis.get("research_depth") or "") in ("quick", "standard", "deep"):
            actual_depth = analysis.get("research_depth")
        elif successful_exec and artifact_accepted and str(exec_row.get("research_depth") or "") in ("quick", "standard", "deep"):
            actual_depth = exec_row.get("research_depth")
        elif assessment_accepted and str(assessment.get("research_depth") or "") in ("quick", "standard", "deep"):
            actual_depth = assessment.get("research_depth")
        else:
            # Requested depth on failed/deferred rows is never shown as achieved.
            actual_depth = None
        requested_depth = None
        if not artifact_accepted:
            for candidate in (exec_row.get("research_depth"), exec_row.get("planned_depth"), plan_row.get("planned_depth")):
                if candidate in ("quick", "standard", "deep"):
                    requested_depth = candidate
                    break
        if accepted_artifact:
            last_research_date = _date_part(
                analysis.get("as_of") or assessment.get("as_of") or (exec_row.get("analysis_as_of") if successful_exec else None)
            )
        elif assessment_accepted:
            last_research_date = _date_part(assessment.get("as_of"))
        else:
            last_research_date = None
        symbols = []
        for row in listings:
            symbol = row.get("symbol")
            if symbol and str(symbol) not in symbols:
                symbols.append(str(symbol))
        asset_class = (
            non_eligible.get("asset_class")
            or assessment.get("asset_class")
            or audit_asset_by_issuer.get(issuer_id)
            or next((asset_by_symbol[symbol.upper()] for symbol in symbols if symbol.upper() in asset_by_symbol), None)
        )
        rows.append(
            {
                "issuer_id": issuer_id,
                "ticker": ticker,
                "name": assessment.get("issuer_name") or ticker,
                "asset_class": asset_class,
                "research_eligible": research_eligible,
                "non_eligible_reason": non_eligible.get("reason") or assessment.get("reason"),
                "value_base": value,
                "weight_nav": weight,
                "listings_count": len(listings),
                "listing_symbols": symbols,
                "last_research_date": last_research_date,
                "actual_depth": actual_depth,
                "acquisition_kind": acquisition_kind,
                "requested_depth": requested_depth,
                "research_provenance": provenance,
                "execution_status": exec_status or None,
                "planned_depth": plan_row.get("planned_depth") or exec_row.get("planned_depth"),
                "target_depth": exec_row.get("target_depth") or assessment.get("target_depth") or plan_row.get("target_depth"),
                "dependencies": dependencies,
                "recorded_ai_spend_usd": spend_usd,
                "recorded_ai_spend_status": spend_status,
                "recorded_ai_spend_basis": spend_basis,
                "recorded_ai_spend_kind": spend_kind,
                "actual_cost_eur": exec_row.get("actual_cost_eur"),
                "cost_basis": exec_row.get("cost_basis"),
            }
        )
    rows.sort(key=lambda row: (-(float(row.get("weight_nav") or 0.0)), str(row.get("name") or "").casefold()))
    return {
        "schema": "investor_holdings_v1",
        "rows": rows,
        "note": (
            "Exact per-issuer research metrics from accepted artifacts only: last_research_date is the accepted "
            "artifact as-of (never a cache candidate, failed/deferred, or portfolio as-of), actual_depth is achieved "
            "depth (requested/planned/target shown separately, never substituted), dependencies are accepted edges "
            "in the artifact split quantitative/qualitative, and recorded_ai_spend_usd is the per-artifact recorded "
            "cost estimate (actual only on an actual cost basis; real_zero vs partial vs unknown preserved)."
        ),
    }


def _build_risk_decision_audit(report: dict, assessments: list[dict], construction: dict, counterfactuals: dict, optimizer: dict, computed: dict | None = None) -> dict:
    """Machine-readable per-security risk/decision auditability block (Milestone 7.5 WP3).

    Exposes per-security current/optimizer/alternative/implementable weights, marginal and
    component risk contributions, covariance coverage (including holdings excluded from the
    security covariance and their NAV weight), optimizer-target vs implementable-target gaps and
    expected-return provenance per holding, with explicit reconciliation checks.
    """
    base_summary = construction.get("base_summary") or {}
    base_weights = {str(k): float(v or 0.0) for k, v in (base_summary.get("current_weights") or {}).items()}
    metadata = base_summary.get("metadata") or {}
    excluded_reasons = {str(row.get("asset_id")): list(row.get("reasons") or []) for row in (base_summary.get("excluded_holdings") or []) if isinstance(row, dict) and row.get("asset_id")}
    targets_rows = (report.get("rebalance") or {}).get("targets") or []
    implementable = {str(row.get("asset_id")): float(row.get("target_weight") or 0.0) for row in targets_rows if isinstance(row, dict) and row.get("asset_id")}
    target_labels = {str(row.get("asset_id")): {"symbol": row.get("symbol"), "name": row.get("name")} for row in targets_rows if isinstance(row, dict) and row.get("asset_id")}
    selection = (counterfactuals.get("recommendation") or {}).get("selection")
    selected_alt = (counterfactuals.get("alternatives") or {}).get(selection or "") or {}
    alternative_weights = {str(k): float(v or 0.0) for k, v in (selected_alt.get("target_weights") or selected_alt.get("weights") or {}).items()}
    methods = optimizer.get("methods") or {}
    recommended_method_raw = optimizer.get("recommended_method")
    recommended_method = recommended_method_raw.get("method") if isinstance(recommended_method_raw, dict) else recommended_method_raw
    method_result = methods.get(recommended_method) or methods.get("current") or {}
    optimizer_weights = {str(k): float(v or 0.0) for k, v in (method_result.get("nav_weights") or method_result.get("weights") or {}).items()}
    risk_contrib = {str(k): float(v or 0.0) for k, v in (method_result.get("risk_contributions") or {}).items()}
    marginal_contrib = {str(k): float(v or 0.0) for k, v in (method_result.get("marginal_risk_contributions") or {}).items()}
    method_volatility = _num(method_result.get("volatility"))
    expected_rows = optimizer.get("expected_return_rows") or {}
    assessments_by_issuer = {str(a.get("issuer_id")): a for a in (assessments or []) if a.get("issuer_id")}
    cov = construction.get("covariance") or {}
    cov_order = [str(a) for a in (cov.get("asset_order") or [])]
    cov_set = set(cov_order)
    estimated = {str(a) for a in (cov.get("estimated_assets") or [])}
    substituted = {str(a) for a in (cov.get("substituted_assets") or [])}
    missing_obs = {str(a) for a in (cov.get("missing_assets") or [])}

    def _issuer_for(asset_id: str) -> str | None:
        meta = metadata.get(asset_id) or {}
        issuer_id = meta.get("issuer_id") or meta.get("issuer")
        if issuer_id:
            return str(issuer_id)
        return asset_id.split("issuer:", 1)[1] if asset_id.startswith("issuer:") else None

    all_assets = sorted(set(base_weights) | set(implementable) | set(optimizer_weights) | set(alternative_weights))
    per_security = []
    excluded_by_class: dict[str, float] = {}
    covered_weight = 0.0
    excluded_weight = 0.0
    estimated_weight = 0.0
    substituted_weight = 0.0
    marginal_covered_missing_weight = 0.0
    for asset_id in all_assets:
        meta = metadata.get(asset_id) or {}
        labels = target_labels.get(asset_id) or {}
        issuer_id = _issuer_for(asset_id)
        assessment = assessments_by_issuer.get(issuer_id or "") or {}
        current_weight = float(base_weights.get(asset_id, 0.0))
        opt_weight = float(optimizer_weights.get(asset_id, current_weight))
        alt_weight = float(alternative_weights.get(asset_id, current_weight))
        impl_weight = float(implementable.get(asset_id, current_weight))
        if asset_id in cov_set:
            covered_weight += current_weight
            if asset_id in estimated:
                estimated_weight += current_weight
            if asset_id in substituted:
                substituted_weight += current_weight
            cov_status = "substituted" if asset_id in substituted else ("estimated" if asset_id in estimated else ("missing_observations" if asset_id in missing_obs else "included"))
        else:
            excluded_weight += current_weight
            asset_class = str(meta.get("asset_class") or "unknown")
            excluded_by_class[asset_class] = excluded_by_class.get(asset_class, 0.0) + current_weight
            cov_status = "excluded_from_security_covariance" if asset_id in excluded_reasons else "not_in_covariance"
        if asset_id in missing_obs and asset_id not in cov_set:
            marginal_covered_missing_weight += current_weight
        contribution = float(risk_contrib.get(asset_id, 0.0))
        bounded = assessment.get("expected_return_bounded") or {}
        expected_row = expected_rows.get(asset_id) or {}
        evidence = assessment.get("publication_evidence") or _evidence_from_eligibility(assessment)
        lifecycle = assessment.get("return_lifecycle") or {}
        diagnostic = assessment.get("diagnostic_expected_return")
        per_security.append(
            {
                "asset_id": asset_id,
                "issuer_id": issuer_id,
                "symbol": labels.get("symbol") or meta.get("symbol") or asset_id,
                "name": labels.get("name"),
                "asset_class": meta.get("asset_class"),
                "current_weight_nav": _round(current_weight, 8),
                "optimizer_target_weight_nav": _round(opt_weight, 8),
                "selected_alternative_target_weight_nav": _round(alt_weight, 8),
                "implementable_target_weight_nav": _round(impl_weight, 8),
                "optimizer_vs_implementable_gap": _round(impl_weight - opt_weight, 8),
                "marginal_risk_contribution": _round(marginal_contrib.get(asset_id), 8) if asset_id in marginal_contrib else None,
                "component_risk_contribution": _round(contribution, 8) if asset_id in risk_contrib else None,
                "component_risk_contribution_pct_of_volatility": _round(contribution / method_volatility, 6) if method_volatility and asset_id in risk_contrib else None,
                "covariance_status": cov_status,
                "excluded_from_covariance_reasons": excluded_reasons.get(asset_id) or [],
                "expected_return": {
                    "company_specific": bool(bounded.get("company_specific")),
                    "company_specific_observation": bool(bounded.get("company_specific_observation", expected_row.get("company_specific_observation"))),
                    "allocation_eligible": bool(assessment.get("eligibility", {}).get("eligible_for_valuation_driven_allocation") is True),
                    "basis": expected_row.get("basis") or bounded.get("basis"),
                    "canonical_return_basis": expected_row.get("canonical_return_basis") or bounded.get("canonical_return_basis"),
                    "expected_return": expected_row.get("expected_return", bounded.get("expected_return")),
                    "observed_expected_return": expected_row.get("observed_expected_return"),
                    "refusal_reason": bounded.get("reason") or expected_row.get("refusal_reason"),
                    "capped": bounded.get("capped"),
                    "uncapped": bounded.get("uncapped"),
                    "bounds_semantics": bounded.get("bounds_semantics") or expected_row.get("bounds_semantics"),
                    "bounds_inconsistent": bounded.get("bounds_inconsistent", expected_row.get("bounds_inconsistent")),
                    "distribution_state": bounded.get("distribution_state") or expected_row.get("distribution_state"),
                    "distribution_basis": bounded.get("distribution_basis") or expected_row.get("distribution_basis"),
                    "publishable": bool(evidence.get("publishable")) if isinstance(evidence, dict) else False,
                    "publication_status": evidence.get("status") if isinstance(evidence, dict) else None,
                    "diagnostic_only_present": diagnostic is not None,
                    "diagnostic_only_available": bool((diagnostic or {}).get("available")) if isinstance(diagnostic, dict) else False,
                    "diagnostic_expected_return": (diagnostic or {}).get("expected_return_annual") if isinstance(diagnostic, dict) else None,
                    "return_lifecycle": lifecycle,
                },
            }
        )

    component_sum = sum(risk_contrib.values())
    volatility_gap = abs(component_sum - method_volatility) if method_volatility is not None else None
    volatility_reconciles = volatility_gap is not None and volatility_gap <= max(1e-6, abs(method_volatility) * 1e-6)
    cash_weight = float(base_summary.get("cash_weight") or 0.0)
    nav_for_weights = _num(base_summary.get("nav")) or _num((report.get("summary") or {}).get("nav"))
    totals = (computed or {}).get("totals") or {}
    total_cash = _num(totals.get("total_cash"))
    non_deployable_cash_weight = 0.0
    if nav_for_weights and total_cash is not None:
        available_cash = _num(totals.get("available_cash"))
        if available_cash is not None:
            # Reserved/locked/unsettled/unclassified cash is not deployable; keep it visible so the
            # NAV weight decomposition reconciles to 1.0 instead of silently disappearing.
            non_deployable_cash_weight = max(0.0, (total_cash - available_cash) / nav_for_weights)
    weight_gaps = [
        {
            "asset_id": row["asset_id"],
            "symbol": row["symbol"],
            "optimizer_target_weight_nav": row["optimizer_target_weight_nav"],
            "selected_alternative_target_weight_nav": row["selected_alternative_target_weight_nav"],
            "implementable_target_weight_nav": row["implementable_target_weight_nav"],
            "optimizer_vs_implementable_gap": row["optimizer_vs_implementable_gap"],
        }
        for row in per_security
        if abs(float(row.get("optimizer_vs_implementable_gap") or 0.0)) > 1e-9
    ]
    weight_gaps.sort(key=lambda row: abs(float(row.get("optimizer_vs_implementable_gap") or 0.0)), reverse=True)
    total_accounted = covered_weight + excluded_weight + cash_weight + non_deployable_cash_weight
    top_contributors = sorted(
        (
            {
                "asset_id": asset_id,
                "symbol": (target_labels.get(asset_id) or {}).get("symbol") or asset_id,
                "component_risk_contribution": _round(value, 8),
                "pct_of_volatility": _round(value / method_volatility, 6) if method_volatility else None,
            }
            for asset_id, value in risk_contrib.items()
        ),
        key=lambda row: abs(float(row.get("component_risk_contribution") or 0.0)),
        reverse=True,
    )[:12]
    return {
        "schema": "m7_5_risk_decision_audit_v1",
        "method": recommended_method,
        "selected_alternative": selection,
        "per_security": per_security,
        "risk_coverage": {
            "covariance_status": cov.get("status"),
            "covariance_basis": cov.get("basis"),
            "assets_in_covariance": len(cov_order),
            "shrinkage": cov.get("shrinkage"),
            "proxy_correlation": cov.get("proxy_correlation"),
            "psd": cov.get("psd"),
            "n_observations": cov.get("n_observations"),
            "estimated_assets": sorted(estimated),
            "substituted_assets": sorted(substituted),
            "missing_observation_assets": sorted(missing_obs),
            "weights": {
                "covered_by_security_covariance_nav": _round(covered_weight, 6),
                "estimated_covariance_weight_nav": _round(estimated_weight, 6),
                "substituted_covariance_weight_nav": _round(substituted_weight, 6),
                "excluded_from_security_covariance_nav": _round(excluded_weight, 6),
                "excluded_by_asset_class": {k: _round(v, 6) for k, v in sorted(excluded_by_class.items())},
                "excluded_without_covariance_mapping_nav": _round(marginal_covered_missing_weight, 6),
                "cash_weight_nav": _round(cash_weight, 6),
                "non_deployable_cash_weight_nav": _round(non_deployable_cash_weight, 6),
                "total_accounted_weight_nav": _round(total_accounted, 6),
                "reconciles": abs(total_accounted - 1.0) <= 1e-4,
            },
            "note": ("Holdings excluded from the security-level covariance remain visible with their NAV weight and exclusion reasons; they are never silently dropped from risk disclosure."),
        },
        "risk_contributions": {
            "method": recommended_method,
            "expected_return": _round(method_result.get("expected_return"), 8),
            "volatility": _round(method_volatility, 8),
            "sum_component_contributions": _round(component_sum, 8),
            "sum_nav_weights": _round(sum(optimizer_weights.values()), 8),
            "reconciles": volatility_reconciles,
            "max_abs_reconciliation_error": _round(volatility_gap, 12),
            "top_contributors": top_contributors,
            "note": (
                "component_risk_contribution_i = w_i * (Sigma w)_i / volatility; components sum to "
                "portfolio volatility. marginal_risk_contribution_i = (Sigma w)_i / volatility = "
                "d(volatility)/d(w_i)."
            ),
        },
        "optimizer_vs_implementable": {
            "selection": selection,
            "optimizer_method": recommended_method,
            "assets_compared": len(all_assets),
            "assets_with_material_gap": len(weight_gaps),
            "max_abs_weight_gap_nav": _round(max((abs(float(row.get("optimizer_vs_implementable_gap") or 0.0)) for row in weight_gaps), default=0.0), 8),
            "differences": weight_gaps[:20],
            "implementable_target_sum_nav": _round(sum(implementable.values()), 6),
            "optimizer_target_sum_nav": _round(sum(optimizer_weights.values()), 6),
            "note": "Implementable targets reflect permission/liquidity/no-sale/cash constraints actually applied; the gap against the optimizer target is explicit.",
        },
        "expected_return_provenance_by_holding": [
            {
                "asset_id": row["asset_id"],
                "symbol": row["symbol"],
                "current_weight_nav": row["current_weight_nav"],
                "implementable_target_weight_nav": row["implementable_target_weight_nav"],
                **row["expected_return"],
            }
            for row in per_security
        ],
        "reconciliation": {
            "weight_accounted_total": _round(total_accounted, 6),
            "weight_reconciles": abs(total_accounted - 1.0) <= 1e-4,
            "risk_contributions_reconcile_to_volatility": volatility_reconciles,
            "risk_reconciliation_error": _round(volatility_gap, 12),
        },
    }


def _evidence_from_eligibility(assessment: dict) -> dict:
    """Return the publication-evidence block, derived from the eligibility flag when absent."""
    eligibility = assessment.get("eligibility") or {}
    evidence = eligibility.get("publication_evidence")
    if isinstance(evidence, dict):
        return evidence
    return {"publishable": eligibility.get("point_estimate_publishable") is True, "status": "derived_from_eligibility_flag"}


_SOURCE_LABELS = {"ibkr": "IBKR", "etoro": "eToro", "generic": "Generic", "manual": "Manual"}


def _account_metadata(portfolio: dict) -> dict[str, dict]:
    """Return account metadata keyed by account id, accepting dict or list storage."""
    raw = portfolio.get("accounts") if isinstance(portfolio, dict) else None
    accounts: dict[str, dict] = {}
    if isinstance(raw, dict):
        for account_id, account in raw.items():
            if isinstance(account, dict):
                accounts[str(account_id)] = account
    elif isinstance(raw, list):
        for account in raw:
            if isinstance(account, dict) and account.get("account_id") is not None:
                accounts[str(account["account_id"])] = account
    return accounts


def _source_label(broker: str) -> str:
    key = broker.casefold()
    if key in _SOURCE_LABELS:
        return _SOURCE_LABELS[key]
    return broker.upper() if len(broker) <= 4 else broker.title()


def _amount(value) -> float:
    number = _num(value)
    return 0.0 if number is None else float(number)


def _reconciliation_summary(statuses: list[str]) -> str | None:
    if not statuses:
        return None
    if all(status == "pass" for status in statuses):
        return "pass"
    if any(status == "discrepancy" for status in statuses):
        return "discrepancy"
    return statuses[0]


def _asset_class_mix(values: dict[str, float], source_nav: float, combined_nav: float) -> list[dict]:
    rows = []
    for asset_class, value in sorted(values.items(), key=lambda item: abs(item[1]), reverse=True):
        rows.append(
            {
                "asset_class": asset_class,
                "value": value,
                "weight_in_source": (value / source_nav) if source_nav else None,
                "weight_of_combined": (value / combined_nav) if combined_nav else None,
            }
        )
    return rows


def _portfolio_source_breakdown(portfolio: dict, computed: dict, *, as_of: str | None = None) -> dict:
    """Per-broker source totals, asset-class mix and holdings plus the combined portfolio.

    Sources are grouped by the ``broker`` attached to each account so the consolidated
    report makes visible what each broker contributes and how the sources add up to the
    combined figures used by the rest of the report.
    """
    base_currency = computed.get("base_currency") or portfolio.get("base_currency") or "EUR"
    accounts = computed.get("accounts") or {}
    account_meta = _account_metadata(portfolio)
    reconciliations = {
        str(row.get("account_id")): row
        for row in ((computed.get("broker_reconciliation") or {}).get("accounts") or [])
        if isinstance(row, dict) and row.get("account_id") is not None
    }
    positions = [row for row in (computed.get("positions") or []) if isinstance(row, dict)]
    positions_by_account: dict[str, int] = {}
    for position in positions:
        aid = str(position.get("account_id"))
        positions_by_account[aid] = positions_by_account.get(aid, 0) + 1
    sources: dict[str, dict] = {}
    account_source: dict[str, str] = {}
    omitted_accounts: list[str] = []
    for account_id in sorted(accounts):
        row = accounts.get(account_id) or {}
        meta = account_meta.get(str(account_id)) or {}
        broker = str(meta.get("broker") or row.get("broker") or "unclassified").strip() or "unclassified"
        key = broker.casefold()
        account_source[str(account_id)] = key
        nav = _amount(row.get("total_net_assets"))
        total_cash = _amount(row.get("total_cash"))
        positions_count = int(row.get("positions_count") or 0)
        if positions_count == 0 and nav == 0.0 and total_cash == 0.0 and str(account_id) not in positions_by_account:
            omitted_accounts.append(str(account_id))
            continue
        bucket = sources.setdefault(
            key,
            {
                "source": key,
                "label": _source_label(broker),
                "account_ids": [],
                "currencies": set(),
                "nav": 0.0,
                "invested_value": 0.0,
                "liquid_positions_value": 0.0,
                "available_cash": 0.0,
                "total_cash": 0.0,
                "positions_count": 0,
                "broker_reported_nav": None,
                "reconciliation_difference": None,
                "_reconciliation_statuses": [],
            },
        )
        bucket["account_ids"].append(str(account_id))
        bucket["currencies"].add(str(meta.get("base_currency") or row.get("currency") or base_currency))
        bucket["nav"] += nav
        bucket["invested_value"] += _amount(row.get("invested_value"))
        bucket["liquid_positions_value"] += _amount(row.get("liquid_positions_value"))
        bucket["available_cash"] += _amount(row.get("available_cash"))
        bucket["total_cash"] += total_cash
        bucket["positions_count"] += positions_count
        rec = reconciliations.get(str(account_id)) or {}
        broker_total = _num(rec.get("broker_total_base"))
        if broker_total is not None:
            bucket["broker_reported_nav"] = (bucket["broker_reported_nav"] or 0.0) + float(broker_total)
        difference = _num(rec.get("difference_base"))
        if difference is not None:
            bucket["reconciliation_difference"] = (bucket["reconciliation_difference"] or 0.0) + float(difference)
        if rec.get("status"):
            bucket["_reconciliation_statuses"].append(str(rec.get("status")))

    holdings: dict[tuple[str, str], dict] = {}
    for position in positions:
        source_key = account_source.get(str(position.get("account_id"))) or "unclassified"
        instrument_key = str(position.get("instrument_id") or position.get("listing_id") or position.get("symbol") or position.get("name") or "unknown")
        row = holdings.setdefault(
            (source_key, instrument_key),
            {
                "source": source_key,
                "source_label": _source_label(source_key),
                "symbol": position.get("symbol"),
                "name": position.get("issuer_name") or position.get("name") or position.get("symbol"),
                "asset_class": position.get("asset_class") or "other",
                "currency": position.get("currency"),
                "quantity": 0.0,
                "market_value_base": None,
                "lots": 0,
            },
        )
        row["lots"] += 1
        quantity = _num(position.get("quantity"))
        if quantity is not None:
            row["quantity"] += float(quantity)
        market_value = _num(position.get("market_value_base"))
        if market_value is not None:
            row["market_value_base"] = (row["market_value_base"] or 0.0) + float(market_value)

    totals = computed.get("totals") or {}
    combined_nav = _amount(totals.get("total_net_assets"))
    combined_invested = _amount(totals.get("invested_value"))
    combined_liquid_positions = _amount(totals.get("liquid_positions_value"))
    combined_available_cash = _amount(totals.get("available_cash"))
    combined_total_cash = _amount(totals.get("total_cash"))
    combined_restricted = _amount(totals.get("illiquid_or_restricted_value"))
    combined_positions_count = sum(1 for position in positions if position.get("market_value_base") is not None)

    asset_values: dict[str, dict[str, float]] = {}
    combined_asset_values: dict[str, float] = {}
    for row in holdings.values():
        market_value = row.get("market_value_base")
        if market_value is None:
            continue
        asset_class = str(row.get("asset_class") or "other")
        asset_values.setdefault(row["source"], {})[asset_class] = asset_values.setdefault(row["source"], {}).get(asset_class, 0.0) + float(market_value)
        combined_asset_values[asset_class] = combined_asset_values.get(asset_class, 0.0) + float(market_value)

    source_rows = []
    for key in sorted(sources, key=lambda item: (-(sources[item]["nav"] or 0.0), item)):
        bucket = sources[key]
        statuses = bucket.pop("_reconciliation_statuses")
        cash_value = bucket["total_cash"]
        if cash_value:
            asset_values.setdefault(key, {})["cash"] = asset_values.setdefault(key, {}).get("cash", 0.0) + cash_value
            combined_asset_values["cash"] = combined_asset_values.get("cash", 0.0) + cash_value
        bucket["currencies"] = sorted(bucket["currencies"])
        bucket["account_ids"] = sorted(bucket["account_ids"])
        bucket["restricted_or_locked_value"] = max(0.0, bucket["invested_value"] - bucket["liquid_positions_value"]) + max(
            0.0, bucket["total_cash"] - bucket["available_cash"]
        )
        bucket["share_of_combined_nav"] = (bucket["nav"] / combined_nav) if combined_nav else None
        bucket["reconciliation_status"] = _reconciliation_summary(statuses)
        bucket["asset_classes"] = _asset_class_mix(asset_values.get(key, {}), bucket["nav"], combined_nav)
        source_rows.append(bucket)

    source_nav = {row["source"]: row["nav"] for row in source_rows}
    source_order = {row["source"]: index for index, row in enumerate(source_rows)}
    holding_rows = []
    for row in sorted(
        holdings.values(),
        key=lambda item: (
            source_order.get(item["source"], len(source_order)),
            -(item.get("market_value_base") or 0.0),
            str(item.get("symbol") or ""),
        ),
    ):
        market_value = row.get("market_value_base")
        nav = source_nav.get(row["source"])
        row["weight_in_source_nav"] = (market_value / nav) if market_value is not None and nav else None
        row["weight_of_combined_nav"] = (market_value / combined_nav) if market_value is not None and combined_nav else None
        holding_rows.append(row)

    broker_reported_values = [
        float(value) for value in (_num(row.get("broker_total_base")) for row in reconciliations.values()) if value is not None
    ]
    difference_values = [
        float(value) for value in (_num(row.get("difference_base")) for row in reconciliations.values()) if value is not None
    ]
    combined_statuses = [str(row.get("status")) for row in reconciliations.values() if row.get("status")]
    combined = {
        "source": "combined",
        "label": "Combined",
        "account_ids": sorted({aid for row in source_rows for aid in row["account_ids"]}),
        "currencies": sorted({currency for row in source_rows for currency in row["currencies"]}),
        "nav": combined_nav,
        "invested_value": combined_invested,
        "liquid_positions_value": combined_liquid_positions,
        "available_cash": combined_available_cash,
        "total_cash": combined_total_cash,
        "restricted_or_locked_value": combined_restricted,
        "positions_count": combined_positions_count,
        "broker_reported_nav": sum(broker_reported_values) if broker_reported_values else None,
        "reconciliation_difference": sum(difference_values) if difference_values else None,
        "reconciliation_status": _reconciliation_summary(combined_statuses),
        "share_of_combined_nav": 1.0 if combined_nav else None,
        "asset_classes": _asset_class_mix(combined_asset_values, combined_nav, combined_nav),
    }
    return {
        "as_of": as_of or computed.get("as_of") or portfolio.get("as_of"),
        "base_currency": base_currency,
        "grouping": "broker",
        "note": (
            "Sources are grouped by the broker recorded on each account; amounts are converted to the report base currency. "
            "Combined equals the consolidated portfolio used by the rest of this report."
        ),
        "sources": source_rows,
        "combined": combined,
        "holdings": holding_rows,
        "omitted_empty_accounts": sorted(omitted_accounts),
    }


def _input_provenance(portfolio: dict, computed: dict, report: dict, execution: dict, plan: dict) -> dict:
    accounts = []
    totals_by_account = {
        str(total.get("account_id")): total
        for total in (portfolio.get("broker_totals") or [])
        if isinstance(total, dict) and total.get("account_id") is not None
    }
    for account_id, account in _account_metadata(portfolio).items():
        if not isinstance(account, dict):
            continue
        total = totals_by_account.get(account_id) or {}
        accounts.append(
            {
                "account_id": account.get("account_id") or account_id,
                "broker": account.get("broker"),
                "base_currency": account.get("base_currency"),
                "as_of": account.get("as_of") or account.get("statement_date") or total.get("as_of"),
                "session_status": account.get("session_status") or account.get("status"),
            }
        )
    prices = []
    for position in computed.get("positions") or []:
        prices.append(
            {
                "symbol": position.get("symbol"),
                "listing_id": position.get("listing_id"),
                "price_date": position.get("price_date") or position.get("price_as_of"),
                "price_source": position.get("price_source") or position.get("price_provider"),
                "price_currency": position.get("price_currency") or position.get("currency"),
                "accounting_date": position.get("accounting_date") or position.get("as_of"),
            }
        )
    acquisitions = (report.get("research") or {}).get("acquisition_diagnostics") or {}
    return {
        "portfolio_id": portfolio.get("portfolio_id") or computed.get("portfolio_id"),
        "as_of": report.get("as_of"),
        "base_currency": report.get("base_currency"),
        "broker_accounts": accounts,
        "fx_rates_present": bool(portfolio.get("fx_rates")),
        "fx_provenance": portfolio.get("fx_rates_metadata") or portfolio.get("fx_provenance"),
        "corporate_actions": portfolio.get("corporate_actions") or [],
        "position_prices": prices,
        "research_cache_reused": {
            "succeeded": acquisitions.get("succeeded"),
            "attempted": acquisitions.get("attempted"),
            "success_by_source": acquisitions.get("success_by_source"),
            "cache_match_basis_counts": acquisitions.get("cache_match_basis_counts"),
            "schema_status_counts": acquisitions.get("schema_status_counts"),
        },
        "research_plan_estimated_cost_eur": (plan.get("summary") or {}).get("estimated_expenditure_eur") if isinstance(plan, dict) else None,
        "research_execution_summary": (execution or {}).get("summary"),
        "tax_jurisdiction": report.get("tax") or (report.get("rebalance") or {}).get("tax"),
        "restricted_declarations": (report.get("disclosures") or {}).get("restricted_assets"),
        "corporate_action_staleness": (report.get("disclosures") or {}).get("corporate_actions") or "not separately surfaced",
        "analysis_schema_status": acquisitions.get("schema_status_counts"),
    }


def _limitations(report: dict, execution: dict, stress_summary: dict) -> list[str]:
    out: list[str] = []
    disclosures = report.get("disclosures") or {}
    fx_conversion = disclosures.get("fx_conversion") or {}
    if fx_conversion.get("status") == "incomplete" or (fx_conversion.get("missing_fx_error_count") or 0) > 0:
        currencies_text = ", ".join(fx_conversion.get("currencies") or []) or "unknown"
        out.append(
            "FX conversion is incomplete: "
            f"{fx_conversion.get('missing_fx_error_count')} missing-FX value(s) for currencies "
            f"{currencies_text} were excluded from base-currency NAV/weights; supply --market-data "
            "or FX rates. NAV and weights cover included lots only."
        )
    reconciliation_errors = [
        row
        for row in ((report.get("integrated") or {}).get("data_quality") or {}).get("computed_data_quality", {}).get("errors") or []
        if isinstance(row, dict) and "reconcil" in str(row.get("type") or "")
    ]
    if reconciliation_errors:
        out.append(f"{len(reconciliation_errors)} broker reconciliation discrepancy(ies) are reported in data quality; reconcile broker totals before executing transactions.")
    if disclosures.get("stale_broker_sessions"):
        out.append(f"{len(disclosures['stale_broker_sessions'])} broker session(s) are stale relative to the requested as-of cutoff.")
    if disclosures.get("stale_prices"):
        out.append(f"{len(disclosures['stale_prices'])} price(s) are stale relative to the freshness threshold.")
    if disclosures.get("restricted_assets"):
        out.append("Restricted/locked assets are preserved and never sold or treated as spendable capital.")
    root_causes = (report.get("research") or {}).get("missing_coverage_root_causes") or []
    nonempty = [row for row in root_causes if isinstance(row, dict) and row.get("issuers")]
    for row in nonempty[:8]:
        out.append(f"Missing coverage root cause `{row.get('category')}` affects {row.get('issuers')} issuer(s).")
    training = (execution or {}).get("summary") or {}
    if training.get("deferred_offline"):
        out.append(f"{training['deferred_offline']} issuer(s) had research deferred because execution was offline or cached-only.")
    if training.get("deferred_budget"):
        out.append(f"{training['deferred_budget']} issuer(s) were deferred by the deterministic research budget cap; completed work was preserved.")
    if training.get("deferred_memory"):
        out.append(f"{training['deferred_memory']} issuer(s) were deferred by low-memory protection; completed and cached work was preserved and in-flight work was not cancelled.")
    if stress_summary.get("status") == "unavailable":
        out.append("Integrated stress testing is unavailable because market data was not supplied; no zero-impact assumption is made.")
    provenance = (report.get("counterfactuals") or {}).get("expected_return_provenance") or (report.get("research") or {}).get("expected_return_provenance")
    if isinstance(provenance, dict):
        company_fraction = provenance.get("company_specific_weight_fraction") or provenance.get("company_specific_financial_research_weight_fraction")
        if company_fraction is not None and company_fraction < 0.5:
            out.append(f"Company-specific research covers only {float(company_fraction):.1%} of weighted expected return; the current portfolio is not presented as proven optimal.")
    if not out:
        out.append("No material limitation detected in the surfaced inputs; this is not a guarantee that hidden inputs are complete.")
    return out


def _stored_research_link_path(path_text: str) -> str:
    """Store a research link relative to the cwd when under it, else absolute POSIX.

    Keeps absolute home paths out of normal ``.cache`` report outputs while
    leaving off-tree paths absolute so they still resolve from anywhere.
    """
    raw = str(path_text or "")
    if not raw:
        return raw
    candidate = Path(raw)
    try:
        target = candidate.resolve()
    except (OSError, ValueError, RuntimeError):
        return candidate.absolute().as_posix()
    try:
        cwd = Path.cwd().resolve()
    except (OSError, ValueError, RuntimeError):
        return target.as_posix()
    try:
        return target.relative_to(cwd).as_posix()
    except ValueError:
        return target.as_posix()


@contextmanager
def _scoped_research_ai_budget(ai_client, research_cap):
    """Temporarily cap the shared AI client to the research sub-budget.

    If a separate ``--research-budget-eur`` cap is lower than the overall AI
    budget, research execution must not spend beyond it (the shared client's
    overall cap still applies). The original cap is restored afterwards so
    remaining budget is available to later AI review stages.
    """
    original_budget = None
    if ai_client is not None:
        try:
            original_budget = float(ai_client.budget_eur)
            spent_before = float(getattr(ai_client, "spent_eur", 0.0) or 0.0)
            ai_client.budget_eur = min(original_budget, spent_before + max(0.0, float(research_cap or 0.0)))
        except (AttributeError, TypeError, ValueError):
            original_budget = None
    try:
        yield
    finally:
        if original_budget is not None:
            with suppress(AttributeError, TypeError, ValueError):
                ai_client.budget_eur = original_budget


def build_integrated_analysis(
    portfolio: dict,
    computed: dict,
    *,
    analyses_dir: str | Path | None = DEFAULT_ANALYSES_DIR,
    cache: str | Path | None = DEFAULT_CACHE_DIR,
    market_data: dict | None = None,
    factor_analysis: dict | None = None,
    as_of: str | None = None,
    offline: bool = True,
    ai_client=None,
    budget_eur: float = 0.0,
    research_budget_eur: float | None = None,
    research_depth: str = "auto",
    refresh_tickers=None,
    refresh_missing: bool = False,
    force_refresh: bool = False,
    estimate_only: bool = False,
    state_path: str | Path | None = None,
    scenarios: list[str] | tuple[str, ...] | None = None,
    risk_config: dict | None = None,
    analysis_results: dict | None = None,
    priority_context: dict | None = None,
    http=None,
    event_cache_dir: str | Path | None = None,
    include_news: bool = True,
    include_events: bool = True,
    max_event_scan: int = 5,
    max_workers: int = 1,
    parallelize: int | bool | None = None,
    **decision_kwargs,
) -> dict:
    """Build the unified 7.4 portfolio analysis report (private, JSON-serializable)."""
    worker_count = resolve_parallel_workers(parallelize if parallelize is not None else max_workers)
    as_of_text = as_of or computed.get("as_of") or datetime.now(UTC).date().isoformat()
    cache_root = Path(cache) if cache else DEFAULT_CACHE_DIR
    analyses_root = Path(analyses_dir) if analyses_dir else DEFAULT_ANALYSES_DIR
    analysis_library = _AnalysisLibrary(analyses_root, cache_root=cache_root)
    base_currency = computed.get("base_currency") or portfolio.get("base_currency") or "EUR"

    depth_mode = str(research_depth or "auto")
    if depth_mode in {"cached-only", "cached_only", "cached"}:
        depth_mode = "cached_only"
    research_cap = float(research_budget_eur) if research_budget_eur is not None else (float(budget_eur or 0.0) if not offline and depth_mode != "cached_only" else 0.0)
    if not offline and not estimate_only and ai_client is None:
        # Paid AI explicitly disabled: a zero cap makes execute_research_plan
        # defer planned research (deferred_budget) instead of calling
        # analyze_ticker with ai_client=None, which would create a paid local
        # client behind the caller's back (--no-ai / zero-budget semantics).
        research_cap = 0.0

    # 1. Signals and research plan (always deterministic/estimate-only; no paid call here).
    progress.step("portfolio analysis: building signals and research plan")
    resume_state = load_research_state(state_path) if state_path and Path(state_path).is_file() else None
    base_total, _ = base_total_and_currency(computed, base_currency)
    unique_issuers, _ = normalise_unique_issuers(computed, base_total=base_total, as_of_text=as_of_text)
    scan_cursor = int((resume_state or {}).get("signal_scan_cursor") or 0)
    research_context, cursor_out = collect_priority_context(
        unique_issuers,
        market_data=market_data,
        as_of=as_of_text,
        cache_root=cache_root,
        analyses_dir=analyses_root,
        existing_context=priority_context,
        http=http,
        offline=offline,
        estimate_only=estimate_only,
        depth_mode=depth_mode,
        event_cache_dir=event_cache_dir,
        include_news=include_news,
        include_events=include_events,
        max_event_scan=max_event_scan,
        scan_cursor=scan_cursor,
        analysis_library=analysis_library,
    )
    if isinstance(resume_state, dict):
        resume_state = {**resume_state, "signal_scan_cursor": cursor_out}
    plan = build_research_plan(
        {"issuers": unique_issuers, "normalized": True},
        base=computed,
        cache_root=cache_root,
        analyses_dir=analyses_root,
        as_of=as_of_text,
        mode=depth_mode,
        budget_eur=research_cap,
        refresh_tickers=refresh_tickers,
        full_refresh=force_refresh,
        refresh_missing=refresh_missing,
        resume_state=resume_state,
        priority_context=research_context,
        base_currency=base_currency,
        preview=estimate_only,
        analysis_library=analysis_library,
    )
    # 2. Execute the plan (offline or live if permitted and budgeted). In plan/estimate-only mode the
    # research execution is forced cache-only so planning never incurs paid expenditure.
    progress.step("portfolio analysis: executing research plan and selective acquisition")
    with _scoped_research_ai_budget(None if estimate_only else ai_client, research_cap):
        execution = execute_research_plan(
            plan,
            offline=True if estimate_only else bool(offline),
            ai_client=None if estimate_only else ai_client,
            cache_root=cache_root,
            analyses_dir=analyses_root,
            as_of=as_of_text,
            budget_eur=0.0 if estimate_only else research_cap,
            state_path=None if estimate_only else state_path,
            resume_state=resume_state,
            skip_governance=True,
            max_workers=worker_count,
            analysis_library=analysis_library,
        )
    if estimate_only:
        # Retain the plan's cached availability; execution above used cached-only lookups.
        execution["estimate_only"] = True
        execution["note"] = "estimate-only plan: no new research or AI expenditure was executed."
    estimated_spend = float(execution.get("estimated_spent_eur") or 0.0)
    actual_spend = execution.get("actual_spent_eur")
    spent_for_remaining = float(actual_spend) if isinstance(actual_spend, (int, float)) and not isinstance(actual_spend, bool) else estimated_spend
    remaining_budget = max(0.0, float(budget_eur or 0.0) - spent_for_remaining) if not offline else 0.0

    # Per-company research artifacts (available individual stock research HTML
    # links): generate/report-link them from the executed analyses. Failures
    # are isolated per analysis and must never fail the integrated build.
    research_links: dict[str, str] = {}
    try:
        raw_links = write_company_research_reports(
            execution.get("analyses") or {},
            analyses_root=analyses_root,
            plan=plan,
            execution_rows=execution.get("issuers") or [],
            generate=not estimate_only,
        )
        research_links = {str(key): _stored_research_link_path(str(value)) for key, value in (raw_links or {}).items()}
    except Exception:  # pylint: disable=broad-except
        research_links = {}

    # Build a position-keyed analysis map for factors/stress without re-running acquisition.
    progress.step("portfolio analysis: mapping analyses and factor exposures")
    analysis_map = _analysis_map_for_positions(computed, execution.get("analyses") or {}, analysis_results)
    # (Re)compute factor exposures with the analyses now available: any
    # factor_analysis supplied by the caller predates research execution, so
    # dependencies of newly acquired analyses would be missing from §9.
    # Recompute whenever analyses are actually available (cached ones
    # discovered during execution count, not only freshly researched ones)
    # or market data was supplied — the factor engine accepts missing
    # market_data.  On success the fresh result replaces the supplied one,
    # and on error the previous value is kept.
    if analysis_map or market_data:
        try:
            _fresh_factors = economic_factor_exposure_analysis(computed, portfolio, analysis_map, market_data)
            if isinstance(_fresh_factors, dict):
                factor_analysis = _fresh_factors
        except Exception:  # pylint: disable=broad-except
            pass

    # 3. Decision engine reuses the executed research outcomes (no duplicate acquisition/budget).
    progress.step("portfolio analysis: decision engine (assessments, allocation, counterfactuals)")
    report = build_decision_report(
        portfolio,
        computed,
        analyses_dir=analyses_root,
        cache=cache_root,
        market_data=market_data,
        factor_analysis=factor_analysis,
        as_of=as_of_text,
        offline=offline,
        ai_client=None if estimate_only else ai_client,
        budget_eur=remaining_budget if (ai_client is not None and not estimate_only) else 0.0,
        research_plan_result=plan,
        research_execution=execution,
        **decision_kwargs,
    )
    report["command"] = "analyze"
    report["view"] = "analyze"
    report["milestone"] = "7.4"
    report["schema_version"] = INTEGRATED_SCHEMA
    report["status"] = "estimate_only" if estimate_only else ("partial" if execution.get("status") != "complete" else "complete")

    # 4. Integrated economic exposure and shared-factor stress testing.
    stress_summary = {"status": "unavailable", "reason": "no market data supplied", "scenarios": {}, "shared_factor_scenarios": {}}
    progress.step("portfolio analysis: integrated stress testing")
    if market_data:
        try:
            selected_scenarios = list(scenarios) if scenarios else list(DEFAULT_SCENARIOS)
            stress_result = stress_test(
                computed,
                portfolio,
                market_data,
                scenario_names=selected_scenarios,
                analysis_results=analysis_map,
                config=risk_config,
                as_of=None,
            )
            stress_summary = _summarize_stress(stress_result, selected_scenarios)
        except Exception as exc:  # pylint: disable=broad-except
            stress_summary = {"status": "error", "reason": f"{type(exc).__name__}: {str(exc)[:240]}", "scenarios": {}, "shared_factor_scenarios": {}}
    factor_summary = _summarize_factors(factor_analysis, nav=_num((report.get("summary") or {}).get("nav")))

    # 5. Structured sections (all derived from the same canonical report values).
    progress.step("portfolio analysis: assembling integrated report sections")
    assessments = report.get("security_assessments") or []
    plan_rows_by_id = {str(row.get("issuer_id")): row for row in (plan.get("issuers") or []) if isinstance(row, dict) and row.get("issuer_id")}
    execution_rows_by_id = {str(row.get("issuer_id")): row for row in (execution.get("issuers") or []) if isinstance(row, dict) and row.get("issuer_id")}
    for assessment in assessments:
        if not isinstance(assessment, dict):
            continue
        keys = [
            str(value)
            for value in (
                assessment.get("issuer_id"),
                assessment.get("analysis_ticker"),
                assessment.get("ticker"),
            )
            if value
        ]
        plan_row = next((plan_rows_by_id[key] for key in keys if key in plan_rows_by_id), None)
        execution_row = next((execution_rows_by_id[key] for key in keys if key in execution_rows_by_id), None)
        if execution_row is not None:
            assessment.update(
                {
                    "target_depth": execution_row.get("target_depth"),
                    "achieved_depth": execution_row.get("achieved_depth"),
                    "analysis_as_of": execution_row.get("analysis_as_of"),
                    "research_depth": execution_row.get("research_depth"),
                    "acquisition_kind": execution_row.get("acquisition_kind"),
                    "planned_depth": execution_row.get("planned_depth"),
                    "coverage_status": execution_row.get("coverage_status"),
                    "coverage_contract_version": execution_row.get("coverage_contract_version"),
                    "coverage_action": execution_row.get("coverage_action"),
                    "queue_since": execution_row.get("queue_since"),
                    "first_deferred_seq": execution_row.get("first_deferred_seq"),
                    "deferral_count": execution_row.get("deferral_count"),
                    "policy_version": plan_row.get("policy_version") if isinstance(plan_row, dict) else plan.get("policy_version"),
                    "identity_status": execution_row.get("identity_status", assessment.get("identity_status")),
                    "identity_conflict": execution_row.get("identity_conflict", assessment.get("identity_conflict")),
                }
            )
        elif plan_row is not None:
            assessment.update(
                {
                    "target_depth": plan_row.get("target_depth"),
                    "achieved_depth": plan_row.get("achieved_depth"),
                    "analysis_as_of": plan_row.get("analysis_as_of"),
                    "planned_depth": plan_row.get("planned_depth"),
                    "coverage_status": plan_row.get("coverage_status"),
                    "coverage_contract_version": plan_row.get("coverage_contract_version"),
                    "coverage_action": plan_row.get("coverage_action"),
                    "queue_since": plan_row.get("queue_since"),
                    "first_deferred_seq": plan_row.get("first_deferred_seq"),
                    "deferral_count": plan_row.get("deferral_count"),
                    "policy_version": plan_row.get("policy_version"),
                    "identity_status": plan_row.get("identity_status", assessment.get("identity_status")),
                    "identity_conflict": plan_row.get("identity_conflict", assessment.get("identity_conflict")),
                }
            )
    research = report.get("research") or {}
    construction = report.get("portfolio_construction") or {}
    optimizer = construction.get("optimizer") or {}
    strategic = construction.get("strategic") or {}
    counterfactuals = report.get("counterfactuals") or {}
    recommendation = counterfactuals.get("recommendation") or {}
    provenance = report.get("sources_provenance") or _input_provenance(portfolio, computed, report, execution, plan)
    source_breakdown = _portfolio_source_breakdown(portfolio, computed, as_of=as_of_text)
    invalidation_plan = build_selective_invalidation_plan(
        [{"kind": "price_only", "assets": []}],
        issuers=sorted({str(a.get("issuer_id")) for a in assessments if a.get("issuer_id")}),
    )
    research_coverage = {
        "capabilities_by_issuer_and_nav": research.get("capabilities_by_issuer_and_nav"),
        "company_specific_expected_return": research.get("company_specific_expected_return"),
        "baseline_or_missing_expected_return": research.get("baseline_or_missing_expected_return"),
        "denominators": research.get("coverage_denominators"),
        "funnel": research.get("coverage_funnel"),
        "root_causes": research.get("missing_coverage_root_causes"),
        "secondary_root_causes": research.get("secondary_coverage_root_causes"),
        "capability_readiness": research.get("capability_readiness"),
    }
    outcome_rows = [assessment_outcome(assessment) for assessment in assessments]
    outcome_counts = {}
    for row in outcome_rows:
        key = row.get("outcome") or "unknown"
        outcome_counts[key] = outcome_counts.get(key, 0) + 1
    wp0_stage_summary = _wp0_outcome_stage_summary(research, assessments)
    work_disposition = _work_disposition_summary(plan, execution, assessments)
    research_coverage.update(
        {
            "policy_version": plan.get("policy_version"),
            "coverage_contract_version": plan.get("coverage_contract_version"),
            "outcome_stage_summary": wp0_stage_summary,
            "work_disposition": work_disposition,
            "coverage_status_counts": (execution.get("summary") or {}).get("coverage_status_counts") or {},
            "coverage_action_counts": (execution.get("summary") or {}).get("coverage_action_counts") or {},
            "target_met_count": (execution.get("summary") or {}).get("target_met", 0),
            "quick_baseline_achieved_count": (execution.get("summary") or {}).get("quick_baseline_achieved", 0),
            "target_coverage_nav_before": (plan.get("summary") or {}).get("nav_coverage_before"),
            "quick_coverage_nav_before": (plan.get("summary") or {}).get("quick_nav_coverage_before"),
            "target_coverage_nav_expected_within_budget": (plan.get("summary") or {}).get("nav_coverage_after_budget"),
            "queue_count": (execution.get("summary") or {}).get("queue_count", 0),
            "note": "Achieved coverage is artifact-based; expected-within-budget coverage is plan-only and not completed coverage.",
        }
    )
    research_summary = {
        "policy_version": plan.get("policy_version"),
        "coverage_contract_version": plan.get("coverage_contract_version"),
        "target_coverage_nav_before": (plan.get("summary") or {}).get("nav_coverage_before"),
        "quick_coverage_nav_before": (plan.get("summary") or {}).get("quick_nav_coverage_before"),
        "target_coverage_nav_expected_within_budget": (plan.get("summary") or {}).get("nav_coverage_after_budget"),
        "quick_coverage_nav_expected_within_budget": (plan.get("summary") or {}).get("quick_nav_coverage_after_budget"),
        "achieved_target_coverage_count": (execution.get("summary") or {}).get("target_met", 0),
        "quick_baseline_achieved_count": (execution.get("summary") or {}).get("quick_baseline_achieved", 0),
        "coverage_status_counts": (execution.get("summary") or {}).get("coverage_status_counts") or {},
        "coverage_action_counts": (execution.get("summary") or {}).get("coverage_action_counts") or {},
        "queue_count": (execution.get("summary") or {}).get("queue_count", 0),
        "plan": plan,
        "execution": {
            "status": execution.get("status"),
            "stop_reason": execution.get("stop_reason"),
            "offline": execution.get("offline"),
            "budget_eur": execution.get("budget_eur"),
            "estimated_spent_eur": execution.get("estimated_spent_eur"),
            "actual_spent_eur": execution.get("actual_spent_eur"),
            "actual_spent_complete": execution.get("actual_spent_complete"),
            "parallelization": execution.get("parallelization"),
            "remaining_budget_eur": execution.get("remaining_budget_eur"),
            "summary": execution.get("summary"),
            "remaining_priorities": execution.get("remaining_priorities"),
            "triage_priorities": execution.get("triage_priorities"),
            "issuers": execution.get("issuers"),
            "estimate_only": execution.get("estimate_only", False),
            "note": execution.get("note"),
        },
        "outcome_counts": outcome_counts,
        "outcome_stage_summary": wp0_stage_summary,
        "work_disposition": work_disposition,
        "research_complete_count": sum(1 for row in outcome_rows if row.get("research_complete")),
        "readiness": "target_met" if assessments and all(
            row.get("coverage_status") == "target_met" or row.get("research_outcome") == "excluded" for row in assessments
        ) else "incomplete",
        "note": "Achieved target-depth coverage is based on validated artifacts; plan-only expected coverage is reported separately. Research run completion, publication eligibility and allocation eligibility remain distinct.",
    }
    risk_summary = {
        "covariance": construction.get("covariance"),
        "covariance_fingerprint": construction.get("covariance_fingerprint"),
        "stress_correlation": construction.get("stress_correlation"),
        "optimizer_covariance_notes": optimizer.get("covariance_notes"),
        "note": "Risk sources, covariance proxy substitutions, missing observations and limitations are reported explicitly; backtested volatility is not a forecast.",
    }
    economic_summary = {
        "factors": factor_summary,
        "stress": stress_summary,
        "note": (
            "Economic exposures and shared-factor stress scenarios are transmitted through the "
            "shared factor/dependency graph across all holdings; unresolved sensitivities are "
            "reported, never assumed to have zero impact."
        ),
    }
    strategic_summary = {
        **strategic,
        "mode": strategic.get("mode") or decision_kwargs.get("mode"),
        "integration_semantic": strategic.get("integration_semantic"),
        "equity_band": {"lower": strategic.get("equity_lower"), "upper": strategic.get("equity_upper")},
        "gaps": strategic.get("implementation_gaps"),
        "whole_portfolio_vs_sleeve": strategic.get("target_scope_note") or "targets are fractions of NAV; the equity sleeve is not renormalised to the whole portfolio",
        "security_weights": (report.get("rebalance") or {}).get("targets"),
    }
    feasibility = {
        "recommended_method": optimizer.get("recommended_method"),
        "methods": optimizer.get("methods"),
        "feasibility_status": optimizer.get("feasibility_status"),
        "mathematical_feasibility": optimizer.get("mathematical_feasibility"),
        "economic_eligibility": optimizer.get("economic_eligibility"),
        "implementation_feasibility": optimizer.get("implementation_feasibility"),
        "recommendation_eligibility": optimizer.get("recommendation_eligibility"),
        "mandate_feasible": optimizer.get("mandate_feasible"),
        "mandate_infeasible_reasons": optimizer.get("mandate_infeasible_reasons"),
        "mandatory_constraints_satisfied": optimizer.get("mandatory_constraints_satisfied"),
        "authoritative_recommendation_eligible": optimizer.get("authoritative_recommendation_eligible"),
        "pre_solve_conflicts": optimizer.get("pre_solve_conflicts"),
    }
    constraints_summary = {
        "enforcement": optimizer.get("constraint_enforcement"),
        "mandatory_constraints_satisfied": optimizer.get("mandatory_constraints_satisfied"),
        "unsatisfied_mandatory_constraints": optimizer.get("unsatisfied_mandatory_constraints"),
        "note": (
            "Each constraint has an explicit status: enforced, partially_enforced, unsupported or not_applicable. Unsupported mandatory constraints prevent authoritative recommendation publication."
        ),
    }
    transaction_summary = report.get("rebalance") or {}
    trades_payload = transaction_summary.get("trades") if isinstance(transaction_summary.get("trades"), dict) else {}
    trade_list = list(trades_payload.get("trades") or [])
    known_cost_total = 0.0
    for trade in trade_list:
        cost = trade.get("cost") if isinstance(trade.get("cost"), dict) else {}
        value = cost.get("total_base") if cost.get("total_base") is not None else cost.get("total")
        known_cost_total += float(value or 0.0)
    recommendation_summary = {
        "selection": recommendation.get("selection"),
        "status": recommendation.get("status"),
        "reason_code": recommendation.get("reason_code"),
        "reason": recommendation.get("reason"),
        "candidates": recommendation.get("candidates"),
        "rejections": recommendation.get("rejections"),
        "mandate_feasible": optimizer.get("mandate_feasible"),
        "authoritative_recommendation_eligible": optimizer.get("authoritative_recommendation_eligible"),
        "expected_return_provenance": provenance.get("expected_return_provenance") if isinstance(provenance, dict) else None,
    }
    summary = report.get("summary") or {}
    denominators = research.get("coverage_denominators") or {}
    exec_summary = execution.get("summary") or {}
    coverage_overview = {
        "issuers_assessed": research.get("issuers"),
        "research_plan_issuers": (plan.get("summary") or {}).get("unique_issuers"),
        "research_available": exec_summary.get("succeeded"),
        "research_deferred": (exec_summary.get("deferred_offline") or 0) + (exec_summary.get("deferred_budget") or 0) + (exec_summary.get("deferred_memory") or 0),
        "denominators": {k: (v.get("nav") if isinstance(v, dict) else v) for k, v in denominators.items()} if isinstance(denominators, dict) else denominators,
        "root_cause_count": len([row for row in (research.get("missing_coverage_root_causes") or []) if isinstance(row, dict) and row.get("issuers")]),
        "outcome_stage_summary": wp0_stage_summary,
        "work_disposition": work_disposition,
        "published_valuation_issuers": ((wp0_stage_summary.get("stages") or {}).get("published_valuation") or {}).get("issuers"),
        "diagnostic_valuation_issuers": ((wp0_stage_summary.get("stages") or {}).get("diagnostic_valuation") or {}).get("issuers"),
        "decision_ready_issuers": ((wp0_stage_summary.get("stages") or {}).get("decision_ready") or {}).get("issuers"),
        "manual_review_required_issuers": ((wp0_stage_summary.get("stages") or {}).get("manual_review_required") or {}).get("issuers"),
    }
    risk_decision_audit = _build_risk_decision_audit(report, assessments, construction, counterfactuals, optimizer, computed)
    investor_holdings = _investor_holdings_block(assessments, plan, execution, source_breakdown, risk_decision_audit, summary.get("nav"))
    sector_analysis = build_sector_analysis(computed=computed, decision_report=report, analysis_map=analysis_map)
    report["integrated"] = {
        "schema": INTEGRATED_SCHEMA,
        "status": report["status"],
        "sections": [{"id": idx, "title": title} for idx, title in REPORT_SECTIONS],
        "research_links": research_links,
        "executive_summary": {
            **{
                k: summary.get(k)
                for k in (
                    "nav",
                    "available_cash",
                    "restricted_or_locked_value",
                    "research_eligible_nav",
                    "recommended_method",
                    "counterfactual_selection",
                    "counterfactual_status",
                    "counterfactual_reason_code",
                    "mandate_feasible",
                    "feasibility_status",
                    "mandatory_constraints_satisfied",
                    "authoritative_recommendation_eligible",
                )
            },
            "coverage": coverage_overview,
            "research_plan_cost_estimate_eur": (plan.get("summary") or {}).get("estimated_expenditure_eur"),
            "research_execution_status": execution.get("status"),
            "research_stop_reason": execution.get("stop_reason"),
            "research_readiness": research_summary.get("readiness"),
            "next_actions": _next_actions(report, execution, stress_summary),
        },
        "inputs_and_provenance": provenance,
        "portfolio_sources": source_breakdown,
        "accounting_and_nav": {
            "nav": summary.get("nav"),
            "available_cash": summary.get("available_cash"),
            "restricted_or_locked_value": summary.get("restricted_or_locked_value"),
            "broker_totals": portfolio.get("broker_totals"),
            "accounting": computed.get("accounting"),
            "tax": report.get("tax"),
        },
        "data_quality": {
            "disclosures": report.get("disclosures"),
            "eligibility": report.get("eligibility"),
            "computed_data_quality": {
                "status": (computed.get("data_quality") or {}).get("status"),
                "errors": (computed.get("data_quality") or {}).get("errors") or [],
                "warnings": (computed.get("data_quality") or {}).get("warnings") or [],
            },
        },
        "research": research_summary,
        "coverage": research_coverage,
        "company_findings": _company_findings(assessments, report.get("decisions")),
        "economic_exposure": economic_summary,
        "strategic_groups": {
            "strategic": strategic_summary,
            "concentration": construction.get("concentration"),
            "sector_analysis": sector_analysis,
            "asset_class_targets": construction.get("asset_class_targets"),
        },
        "fundamental_scenarios": {
            "note": (
                "Fundamental downside/central/upside scenarios and convergence cases come from the "
                "same company research expected-return engine; they are conditional on available "
                "distributions and evidence."
            ),
            "security_assessments": [
                {
                    "issuer_id": a.get("issuer_id"),
                    "ticker": a.get("ticker"),
                    "expected_return_bounded": a.get("expected_return_bounded"),
                    "eligibility": a.get("eligibility"),
                    "research_outcome": a.get("research_outcome"),
                    "target_depth": a.get("target_depth"),
                    "achieved_depth": a.get("achieved_depth"),
                    "coverage_status": a.get("coverage_status"),
                    "coverage_action": a.get("coverage_action"),
                    "next_action": a.get("next_action"),
                    "policy_version": a.get("policy_version"),
                }
                for a in assessments
            ],
        },
        "valuation": _valuation_summary(assessments),
        "expected_returns": _expected_return_summary(assessments, report.get("research", {}).get("expected_return_provenance")),
        "risk": risk_summary,
        "risk_decision_audit": risk_decision_audit,
        "investor_holdings": investor_holdings,
        "stress": stress_summary,
        "strategic_allocation": strategic_summary,
        "feasibility": feasibility,
        "constraints": constraints_summary,
        "recommended_portfolio": {
            "current_weights": optimizer.get("current_weights") or construction.get("current_weights"),
            "target_weights": (report.get("rebalance") or {}).get("targets"),
            "recommended_method": optimizer.get("recommended_method"),
            "note": "Security target weights are fractions of NAV consistent with the selected alternative and constraints; implementation is simulated only.",
        },
        "transactions": {
            "status": trades_payload.get("status") or transaction_summary.get("status"),
            "trades": trade_list,
            "sells": list(trades_payload.get("sells") or []),
            "funded_buys": list(trades_payload.get("funded_buys") or []),
            "unfunded_buys": list(trades_payload.get("unfunded_buys") or []),
            "rejected": list(trades_payload.get("rejected") or []),
            "restricted_or_unsellable": list(trades_payload.get("restricted_or_unsellable") or []),
            "cash": trades_payload.get("cash") or transaction_summary.get("cash"),
            "costs": {
                "total_base": known_cost_total,
                "trade_count": len(trade_list),
                "per_trade": [
                    {"symbol": t.get("symbol"), "side": t.get("side"), "cost_base": ((t.get("cost") or {}).get("total_base") if isinstance(t.get("cost"), dict) else None)} for t in trade_list
                ],
            },
            "tax": transaction_summary.get("tax") or trades_payload.get("tax"),
            "warnings": trades_payload.get("warnings") or transaction_summary.get("warnings"),
        },
        "counterfactuals": counterfactuals,
        "recommendation": recommendation_summary,
        "limitations": _limitations(report, execution, stress_summary),
        "reproducibility": {
            "schema_version": INTEGRATED_SCHEMA,
            "generated_at_utc": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "as_of": report.get("as_of"),
            "base_currency": report.get("base_currency"),
            "research_depth": depth_mode,
            "research_policy_version": plan.get("policy_version"),
            "coverage_contract_version": plan.get("coverage_contract_version"),
            "estimate_only": bool(estimate_only),
            "offline": bool(offline),
            "budget_eur": round(float(budget_eur or 0.0), 6),
            "research_budget_eur": research_cap,
            "budget_spent_estimate_eur": round(estimated_spend, 6),
            "budget_spent_actual_eur": actual_spend,
            "budget_actual_complete": execution.get("actual_spent_complete"),
            "budget_remaining_eur": execution.get("remaining_budget_eur"),
            "research_stop_reason": execution.get("stop_reason"),
            "covariance_fingerprint": construction.get("covariance_fingerprint"),
            "correlation_fingerprint": construction.get("stress_fingerprint") or construction.get("correlation_fingerprint"),
            "selective_invalidation": invalidation_plan,
            "analysis_cache_reuse": (provenance or {}).get("research_cache_reused"),
            "artifacts_are_private": True,
            "note": (
                "The same report object is rendered to JSON, Markdown, Excel and interactive HTML; "
                "values agree across formats. Reproducibility preserves caches and provenance instead of deleting shared data."
            ),
        },
    }
    # Ensure the report references itself consistently for sections that read top-level fields.
    report["selective_invalidation"] = invalidation_plan
    return report


def _next_actions(report: dict, execution: dict, stress_summary: dict) -> list[str]:
    actions = []
    recommendation = (report.get("counterfactuals") or {}).get("recommendation") or {}
    if recommendation.get("selection") == "do_nothing" and recommendation.get("reason_code") == "insufficient_company_specific_research":
        actions.append("Complete company-specific research for material unresolved holdings before revising portfolio weights.")
    if execution.get("remaining_priorities") or []:
        actions.append("Resume deferred research in priority order within the remaining budget cap.")
    if (report.get("disclosures") or {}).get("stale_prices"):
        actions.append("Refresh stale prices/sessions before executing any transaction.")
    if (report.get("disclosures") or {}).get("restricted_assets"):
        actions.append("Confirm restricted/locked asset treatment with the broker and tax advisor.")
    if stress_summary.get("status") == "unavailable":
        actions.append("Supply market data to enable covariance-based risk and shared-factor stress testing.")
    if not actions:
        actions.append("Review material limitations and execute only after manual confirmation; nothing is placed automatically.")
    return actions


# ---------------------------------------------------------------------------
# Rendering (Markdown / text / Excel) — all derived from the same report object
# ---------------------------------------------------------------------------


# Dict/list-safe summariser; never stringify nested containers (see ``markdown_cell``).
_cell = markdown_cell


def _names_summary(values, *, limit: int = 5) -> str:
    names = [str(value) for value in (values or []) if value not in (None, "")]
    if not names:
        return "none"
    shown = ", ".join(names[:limit])
    return shown if len(names) <= limit else f"{shown} (+{len(names) - limit} more)"


def _table(headers: list[str], rows: list[list]) -> list[str]:
    return markdown_table(headers, rows, formatter=_cell, pipe_replacement="/")


def _pct(value):
    # ``_num`` rejects booleans/malformed; the formatting helpers map ``None`` to ``"n/a"``.
    return format_ratio_percent(_num(value), digits=2)


def _nav(value):
    return format_number(_num(value), 2)


def _quantity(value):
    return format_number(_num(value), 6).rstrip("0").rstrip(".") or "0"


def _identity_linker(label, *candidates):  # pylint: disable=unused-argument
    return label


def _make_research_href_resolver(integrated, link_base_dir=None):
    """Build an exact-key resolver for local research links in either report format.

    Only exact normalized (uppercase) keys link: no base-symbol derivation
    (``RMS.PA`` -> ``RMS``), no dotless fuzzy match and no suffix splitting,
    so suffixed tickers sharing a base (``BRK.A``/``BRK.B``) can never
    cross-link. The resolver returns an href only when a mapped
    file exists; the href is computed relative to ``link_base_dir`` (default
    ``Path.cwd()``), converted to POSIX form, URL-encoded and guaranteed to
    start with ``./``, ``../`` or ``/``.
    """
    links_raw = integrated.get("research_links") if isinstance(integrated, dict) else None
    claims: dict[str, set[str]] = {}
    if isinstance(links_raw, Mapping):
        for key, value in links_raw.items():
            if key is None or value is None:
                continue
            norm = str(key).strip().upper()
            if norm:
                claims.setdefault(norm, set()).add(str(value))
    # A normalized key claimed by two different files is ambiguous: omit it.
    links: dict[str, str] = {key: next(iter(paths)) for key, paths in claims.items() if len(paths) == 1}
    if not links:
        return lambda *_candidates: None
    base_dir = Path(link_base_dir) if link_base_dir is not None else Path.cwd()
    try:
        base_abs = base_dir.resolve()
    except Exception:  # pylint: disable=broad-except
        base_abs = base_dir.absolute()
    try:
        cwd_abs = Path.cwd().resolve()
    except Exception:  # pylint: disable=broad-except
        cwd_abs = Path.cwd().absolute()

    def _href_for(raw_path: str) -> str | None:
        if not raw_path or not str(raw_path).strip():
            return None
        candidate = Path(str(raw_path))
        target: Path | None = None
        if candidate.is_absolute():
            try:
                target = candidate if candidate.is_file() else None
            except Exception:  # pylint: disable=broad-except
                return None
        else:
            # Stored paths are cwd-relative: resolve against the cwd first,
            # then fall back to the link base directory.
            for option in (cwd_abs / candidate, base_abs / candidate, candidate):
                try:
                    if option.is_file():
                        target = option
                        break
                except Exception:  # pylint: disable=broad-except
                    continue
        if target is None:
            return None
        try:
            target_abs = target.resolve()
        except Exception:  # pylint: disable=broad-except
            target_abs = target.absolute()
        try:
            rel = os.path.relpath(str(target_abs), str(base_abs))
        except (ValueError, OSError):
            rel = str(target_abs)
        href = Path(rel).as_posix()
        if href in ("", "."):
            return None
        if not href.startswith(("./", "../", "/")):
            href = f"./{href}"
        return _url_quote(href, safe="/._-~")

    def _resolve(*candidates):
        ordered: list[str] = []
        for cand in candidates:
            if cand is None:
                continue
            norm = str(cand).strip().upper()
            if norm and norm not in ordered:
                ordered.append(norm)
        for key in ordered:
            raw = links.get(key)
            if raw is None:
                continue
            href = _href_for(raw)
            if href:
                return href
        return None

    return _resolve


def _make_research_linker(integrated, link_base_dir=None):
    """Format the resolved local links for the Markdown report."""
    resolve = _make_research_href_resolver(integrated, link_base_dir)

    def _link(label, *candidates):
        if label is None or label == "":
            return label
        href = resolve(*(candidates or (label,)))
        if not href:
            return label
        # Brackets and newlines would break the Markdown link syntax.
        label_text = str(label).replace("[", "").replace("]", "").replace("\r", " ").replace("\n", " ").strip()
        return f"[{label_text}]({href})" if label_text else label

    return _link


def _render_executive_summary_section(lines, integrated, summary):
    # 1 Executive summary
    lines += ["## 1. Executive summary", ""]
    rec = integrated.get("recommendation") or {}
    lines.append(f"Recommendation: **{rec.get('selection')}** — {rec.get('status')} ({rec.get('reason_code')}). {rec.get('reason') or ''}")
    lines.append("")
    cov = summary.get("coverage") or {}
    # Nested WP0 stage/work-disposition summaries render in the coverage
    # funnel section; the executive table shows flat scalar metrics only.
    lines += _table(
        ["Coverage metric", "Value"],
        [[k, v] for k, v in cov.items() if k not in {"denominators", "outcome_stage_summary", "work_disposition"}],
    )
    lines.append("")
    lines += [f"- {action}" for action in (summary.get("next_actions") or [])]
    return rec


def _render_inputs_provenance_section(lines, integrated):
    # 2 Inputs & provenance
    prov = integrated.get("inputs_and_provenance") or {}
    broker_accounts = prov.get("broker_accounts")
    broker_account_rows = [row for row in broker_accounts if isinstance(row, dict)] if isinstance(broker_accounts, list) else []
    lines += ["", "## 2. Inputs and provenance", ""]
    lines += _table(
        ["Item", "Value"],
        [
            ["Portfolio id", prov.get("portfolio_id")],
            ["As of", prov.get("as_of")],
            ["Base currency", prov.get("base_currency")],
            ["Broker accounts", f"{len(broker_account_rows)} account(s)" if isinstance(broker_accounts, list) else broker_accounts],
            ["FX rates present", prov.get("fx_rates_present")],
            ["Corporate actions", prov.get("corporate_actions")],
            ["Research cache reuse", prov.get("research_cache_reused")],
            ["Analysis schema status", prov.get("analysis_schema_status")],
            ["Research plan estimated cost (EUR)", prov.get("research_plan_estimated_cost_eur")],
        ],
    )
    if broker_account_rows:
        lines += ["", "Broker accounts:"]
        lines += _table(
            ["Account", "Broker", "Base currency", "As of"],
            [
                [row.get("account_id"), row.get("broker"), row.get("base_currency"), row.get("as_of")]
                for row in broker_account_rows
            ],
        )
    lines += ["", f"Position price provenance: {_cell(prov.get('position_prices'))}."]


def _render_portfolio_sources_section(lines, integrated, linker=None):
    # 3 Portfolio sources & combined breakdown
    link = linker or _identity_linker
    block = integrated.get("portfolio_sources") or {}
    sources = [row for row in (block.get("sources") or []) if isinstance(row, dict)]
    combined = block.get("combined") if isinstance(block.get("combined"), dict) else {}
    lines += ["", "## 3. Portfolio sources and combined breakdown", ""]
    source_labels = ", ".join(str(row.get("label") or row.get("source")) for row in sources) or "n/a"
    lines.append(
        f"Sources: **{source_labels}** · base currency: **{block.get('base_currency') or 'n/a'}** · "
        f"as of: **{block.get('as_of') or 'n/a'}**. {block.get('note') or ''}".strip()
    )
    lines.append("")
    rows = []
    for row in [*sources, combined]:
        if not row:
            continue
        status = row.get("reconciliation_status")
        difference = row.get("reconciliation_difference")
        if status is None:
            reconciliation = "n/a"
        elif difference is None:
            reconciliation = str(status)
        else:
            reconciliation = f"{status} (diff {_nav(difference)})"
        rows.append(
            [
                row.get("label") or row.get("source"),
                ", ".join(row.get("account_ids") or []) or "n/a",
                ", ".join(row.get("currencies") or []) or "n/a",
                _nav(row.get("nav")),
                _pct(row.get("share_of_combined_nav")),
                _nav(row.get("invested_value")),
                _nav(row.get("available_cash")),
                _nav(row.get("restricted_or_locked_value")),
                row.get("positions_count"),
                reconciliation,
            ]
        )
    lines += _table(
        [
            "Source",
            "Accounts",
            "Currencies",
            "NAV",
            "Share of combined NAV",
            "Positions value",
            "Available cash",
            "Restricted/locked",
            "Positions",
            "Broker reconciliation",
        ],
        rows,
    )
    asset_rows = []
    for row in [*sources, combined]:
        if not row:
            continue
        for item in row.get("asset_classes") or []:
            asset_rows.append(
                [
                    row.get("label") or row.get("source"),
                    item.get("asset_class"),
                    _nav(item.get("value")),
                    _pct(item.get("weight_in_source")),
                    _pct(item.get("weight_of_combined")),
                ]
            )
    if asset_rows:
        lines += ["", "### Asset-class mix by source", ""]
        lines += _table(
            ["Source", "Asset class", "Value", "Weight in source NAV", "Weight of combined NAV"],
            asset_rows,
        )
    holdings = [row for row in (block.get("holdings") or []) if isinstance(row, dict)]
    if holdings:
        lines += ["", "### Holdings by source", ""]
        lines += _table(
            [
                "Source",
                "Symbol",
                "Name",
                "Asset class",
                "Currency",
                "Quantity",
                "Market value",
                "Weight in source NAV",
                "Weight of combined NAV",
            ],
            [
                [
                    row.get("source_label") or row.get("source"),
                    link(row.get("symbol") or "n/a", row.get("symbol"), row.get("ticker"), row.get("issuer_id")),
                    row.get("name") or "n/a",
                    row.get("asset_class") or "n/a",
                    row.get("currency") or "n/a",
                    _quantity(row.get("quantity")),
                    _nav(row.get("market_value_base")),
                    _pct(row.get("weight_in_source_nav")),
                    _pct(row.get("weight_of_combined_nav")),
                ]
                for row in holdings
            ],
        )


def _render_accounting_nav_section(lines, integrated):
    # 4 Accounting & NAV
    accounting = integrated.get("accounting_and_nav") or {}
    broker_totals = accounting.get("broker_totals")
    broker_total_rows = [row for row in broker_totals if isinstance(row, dict)] if isinstance(broker_totals, list) else []
    lines += ["", "## 4. Accounting and NAV reconciliation", ""]
    lines += _table(
        ["Item", "Value"],
        [
            ["NAV", _nav(accounting.get("nav"))],
            ["Available cash", _nav(accounting.get("available_cash"))],
            ["Restricted/locked value", _nav(accounting.get("restricted_or_locked_value"))],
            ["Broker totals", f"{len(broker_total_rows)} account(s)" if isinstance(broker_totals, list) else broker_totals],
            ["Tax rules", accounting.get("tax")],
        ],
    )
    if broker_total_rows:
        lines += ["", "Broker-reported totals (native currency):"]
        lines += _table(
            ["Account", "As of", "Currency", "Total net assets", "Cash", "Positions value"],
            [
                [
                    row.get("account_id"),
                    row.get("as_of"),
                    row.get("currency"),
                    _nav(row.get("total_net_assets")),
                    _nav(row.get("cash")),
                    _nav(row.get("positions_market_value")),
                ]
                for row in broker_total_rows
            ],
        )


def _render_data_quality_section(lines, integrated):
    # 5 Data quality
    lines += ["", "## 5. Data quality and disclosures", ""]
    disclosures = (integrated.get("data_quality") or {}).get("disclosures") or {}
    for key in ("stale_broker_sessions", "stale_prices", "transaction_history", "tax_lot_coverage", "restricted_assets", "cash_by_account"):
        lines.append(f"- **{key}**: {_cell(disclosures.get(key))}")
    if disclosures.get("note"):
        lines.append(f"- {disclosures['note']}")


def _render_research_plan_section(lines, execution, plan, linker=None):
    # 5 Research plan & acquisition
    link = linker or _identity_linker
    parallel = execution.get("parallelization") or {}
    lines += ["", "## 6. Research plan and automatic acquisition", ""]
    lines += _table(
        ["Plan metric", "Value"],
        [
            ["Mode", plan.get("mode") or plan.get("research_depth")],
            ["Estimated provider requests", (plan.get("summary") or {}).get("estimated_provider_requests")],
            ["Estimated AI calls", (plan.get("summary") or {}).get("estimated_ai_calls")],
            ["Estimated cost (EUR)", (plan.get("summary") or {}).get("estimated_expenditure_eur")],
            ["Actual settled spend (EUR)", execution.get("actual_spent_eur") if execution.get("actual_spent_complete") else "not available; estimates were used for budget gating"],
            ["Budget (EUR)", plan.get("budget_eur")],
            ["Research outcomes", (plan.get("summary") or {}).get("outcome_counts")],
            ["Research policy", plan.get("policy_version")],
            ["Target-depth NAV coverage (achieved before run)", (plan.get("summary") or {}).get("nav_coverage_before")],
            ["Quick-baseline NAV coverage (achieved before run)", (plan.get("summary") or {}).get("quick_nav_coverage_before")],
            ["Target-depth NAV expected within budget (plan only)", (plan.get("summary") or {}).get("nav_coverage_after_budget")],
            ["Coverage contract counts", (execution.get("summary") or {}).get("coverage_status_counts")],
            ["Coverage actions", (execution.get("summary") or {}).get("coverage_action_counts")],
            ["Queued incomplete items", (execution.get("summary") or {}).get("queue_count")],
            ["Issuers", (plan.get("summary") or {}).get("unique_issuers")],
            ["Execution status", execution.get("status")],
            ["Execution stop reason", execution.get("stop_reason")],
            ["Workers (requested / peak concurrent)", f"{parallel.get('requested_workers')} / {parallel.get('peak_concurrent_workers')}" if parallel else None],
            ["Memory admission", parallel.get("low_memory_reason")],
            ["Execution summary", execution.get("summary")],
            ["Remaining priorities", execution.get("remaining_priorities")],
            ["Targeted-evidence triage priorities", execution.get("triage_priorities")],
        ],
    )
    non_eligible = plan.get("non_eligible") or []
    if non_eligible:
        lines += ["", "Held non-company positions (not turned into research jobs):"]
        lines += _table(
            ["Issuer", "Ticker", "Asset class", "Reason", "NAV weight"],
            [
                [
                    link(row.get("issuer_id") or row.get("ticker"), row.get("issuer_id"), row.get("ticker"), row.get("ticker")),
                    row.get("ticker"),
                    row.get("asset_class"),
                    row.get("reason"),
                    _pct(row.get("nav_weight")),
                ]
                for row in non_eligible
            ],
        )
    priorities = (plan.get("issuers") or [])[:10]
    if priorities:
        lines += ["", "Top research priorities:"]
        lines += _table(
            ["Rank", "Issuer", "Target", "Achieved", "Coverage", "Coverage action", "Next depth", "Next cost EUR", "Queue since", "Planned depth", "Outcome", "Priority score", "Reason"],
            [
                [
                    row.get("priority_rank"),
                    link(row.get("issuer_id") or row.get("ticker"), row.get("issuer_id"), row.get("ticker"), row.get("symbol")),
                    row.get("target_depth"),
                    row.get("achieved_depth"),
                    row.get("coverage_status"),
                    row.get("coverage_action"),
                    row.get("coverage_action_target_depth"),
                    row.get("coverage_action_estimated_cost_eur"),
                    row.get("queue_since"),
                    row.get("planned_depth"),
                    row.get("research_outcome"),
                    row.get("priority_score"),
                    row.get("priority_reason"),
                ]
                for row in priorities
            ],
        )


def _render_coverage_funnel_section(lines, coverage):
    # 6 Coverage funnel
    lines += ["", "## 7. Coverage funnel and missing-evidence root causes", ""]
    denominator_rows = []
    contract_rows = [
        ["Policy version", coverage.get("policy_version")],
        ["Coverage contract version", coverage.get("coverage_contract_version")],
        ["Target met (achieved artifacts)", coverage.get("target_met_count")],
        ["Quick baseline achieved", coverage.get("quick_baseline_achieved_count")],
        ["Coverage status counts", coverage.get("coverage_status_counts")],
        ["Coverage action counts", coverage.get("coverage_action_counts")],
        ["Target-depth NAV achieved before run", _pct(coverage.get("target_coverage_nav_before"))],
        ["Quick-baseline NAV achieved before run", _pct(coverage.get("quick_coverage_nav_before"))],
        ["Target-depth NAV expected within budget (plan only)", _pct(coverage.get("target_coverage_nav_expected_within_budget"))],
        ["Queued incomplete items", coverage.get("queue_count")],
    ]
    if coverage.get("coverage_contract_version"):
        lines += _table(["Research coverage contract", "Value"], contract_rows)
        lines.append("")
    for key, value in (coverage.get("denominators") or {}).items():
        if isinstance(value, dict):
            # Structured denominator entries carry ``nav``/``source``; documentation-only
            # entries (``definitions``, ``reconciliation``) are not NAV values.
            if "nav" not in value:
                continue
            value = value.get("nav")
        denominator_rows.append([key, _nav(value)])
    lines += _table(["Denominator", "NAV"], denominator_rows)
    funnel = coverage.get("funnel") or {}
    stage_rows = []
    for stage in funnel.get("order") or []:
        stage_data = (funnel.get("stages") or {}).get(stage)
        if not isinstance(stage_data, dict):
            stage_rows.append([stage, _cell(stage_data)])
            continue
        stage_rows.append(
            [
                stage,
                stage_data.get("issuers"),
                stage_data.get("issuers_total"),
                stage_data.get("available_issuers"),
                stage_data.get("partial_issuers"),
                _nav(stage_data.get("nav")),
                _pct(stage_data.get("nav_fraction")),
                _pct(stage_data.get("available_nav_fraction")),
            ]
        )
    lines.append("")
    lines += _table(
        ["Funnel stage", "Issuers covered", "Issuers total", "Available", "Partial", "Covered NAV", "Covered NAV %", "Available NAV %"],
        stage_rows,
    )
    root_causes = [row for row in (coverage.get("root_causes") or []) if isinstance(row, dict) and row.get("issuers")]
    if root_causes:
        lines += ["", "Missing-coverage root causes (primary, one per unresolved holding):"]
        lines += _table(
            ["Category", "Issuers", "NAV fraction", "Publishable valuation", "Expected return", "Allocation", "Purchase"],
            [
                [
                    row.get("category"),
                    row.get("issuers"),
                    row.get("nav_fraction"),
                    ((row.get("impact") or {}).get("publishable_valuation") or {}).get("issuers"),
                    ((row.get("impact") or {}).get("expected_return") or {}).get("issuers"),
                    ((row.get("impact") or {}).get("allocation_eligibility") or {}).get("issuers"),
                    ((row.get("impact") or {}).get("purchase_eligibility") or {}).get("issuers"),
                ]
                for row in root_causes
            ],
        )
    readiness = coverage.get("capability_readiness") or {}
    if readiness:
        lines += ["", "Capability readiness:"]
        lines += _table(["Capability", "Status", "Reasons"], [[k, (v or {}).get("status"), (v or {}).get("reasons")] for k, v in readiness.items()])
    # WP0 counts + NAV by outcome stage (JSON/Markdown/HTML share this data).
    stage_summary = coverage.get("outcome_stage_summary") if isinstance(coverage.get("outcome_stage_summary"), dict) else {}
    stages_dict = stage_summary.get("stages") if isinstance(stage_summary.get("stages"), dict) else {}
    if stages_dict:
        lines += ["", "Outcome stages (counts and NAV):", ""]
        lines += _table(
            ["Stage", "Issuers", "NAV", "% of total NAV", "% of research-eligible NAV"],
            [
                [
                    stage.get("stage"),
                    stage.get("issuers"),
                    _nav(stage.get("nav")),
                    _pct(stage.get("nav_fraction_of_total_accounting_nav")),
                    _pct(stage.get("nav_fraction_of_research_eligible_nav")),
                ]
                for stage in (stages_dict.get(key) for key in stage_summary.get("order") or stages_dict)
                if isinstance(stage, dict)
            ],
        )
        lines.append("")
        lines.append(
            "Diagnostic valuations are not published values; statements-only results are not complete research. "
            "Manual review and allocation readiness are reported separately from publication."
        )
        by_calculation = stage_summary.get("by_calculation_status") if isinstance(stage_summary.get("by_calculation_status"), dict) else {}
        if by_calculation:
            lines += ["", "Calculation vs publication:", ""]
            lines += _table(
                ["Calculation status", "Issuers", "NAV"],
                [[key, row.get("issuers"), _nav(row.get("nav"))] for key, row in by_calculation.items() if isinstance(row, dict)],
            )
    disposition = coverage.get("work_disposition") if isinstance(coverage.get("work_disposition"), dict) else {}
    if disposition:
        lines += ["", "Research work disposition (planned, executed, reused, deferred):", ""]
        lines += _table(
            ["Disposition", "Issuers", "NAV"],
            [[key, row.get("issuers"), _nav(row.get("nav"))] for key, row in disposition.items() if isinstance(row, dict) and key != "note"],
        )
        if disposition.get("note"):
            lines.append(f"Note: {disposition['note']}")


def _render_company_findings_section(lines, integrated, linker=None):
    # 7 Company findings
    link = linker or _identity_linker
    findings = integrated.get("company_findings") or {}
    lines += ["", "## 8. Company findings", ""]
    lines += _table(
        ["Category", "Issuers", "Available/partial", "Notes surfaced"],
        [[key, row.get("issuers"), row.get("available_or_partial"), row.get("notable")] for key, row in (findings.get("categories") or {}).items()],
    )
    for row in (findings.get("per_issuer") or [])[:40]:
        lines.append(
            f"- **{link(row.get('issuer_id'), row.get('issuer_id'), row.get('ticker'))}** — classification: {row.get('classification') or 'n/a'}; "
            f"basis: {row.get('expected_return_basis') or 'n/a'}; "
            f"company-specific: {row.get('expected_return_company_specific')}; red flags: {row.get('red_flags_state') or 'n/a'}; reason: {row.get('reason') or 'n/a'}"
        )

    # 8 Economic exposure & stress
    econ = integrated.get("economic_exposure") or {}
    factors = econ.get("factors") or {}
    if not (isinstance(factors, dict) and factors.get("factor_exposure_rows")):
        fallback_rows = econ.get("factor_exposure_rows") or integrated.get("factor_exposure_rows")
        if fallback_rows:
            factors = {**(factors if isinstance(factors, dict) else {}), "factor_exposure_rows": fallback_rows}
    stress = integrated.get("stress") or {}
    return factors, stress


def _render_economic_exposure_section(lines, factors, *, include_diagrams=True, base_currency=None):
    lines += ["", "## 9. Economic exposure and dependency graph", ""]
    if isinstance(factors, (list, tuple)):
        factors = {"factor_exposure_rows": list(factors)}
    elif not isinstance(factors, dict):
        factors = {}
    raw_rows = factors.get("factor_exposure_rows")
    if isinstance(raw_rows, Mapping):
        # Factors-by-id mapping form: normalize to a list of mapping rows
        # (slicing/iterating a mapping directly would raise or yield keys).
        factor_rows = [
            {**value, "factor_id": value.get("factor_id") or key}
            for key, value in raw_rows.items()
            if isinstance(value, Mapping)
        ]
    elif isinstance(raw_rows, (list, tuple)):
        factor_rows = [row for row in raw_rows if isinstance(row, Mapping)]
    else:
        factor_rows = []
    if factor_rows:
        def _shared(row) -> bool:
            positions = row.get("positions") or row.get("contributors")
            return isinstance(positions, (list, tuple)) and len(positions) > 1

        lines += _table(
            ["Factor", "Exposure base", "Exposure % NAV", "Unresolved risk", "Shared"],
            [
                [row.get("factor_id"), row.get("allocated_exposure_base"), row.get("allocated_exposure_pct_nav"), row.get("unresolved_risk"), _shared(row)]
                for row in factor_rows[:20]
            ],
        )
    else:
        lines.append(f"Factor exposure: {_cell(factors.get('status'))} — {factors.get('reason') or 'see provenance'}")
    if include_diagrams and factor_rows:
        mermaid = None
        try:
            from ..reporting.dependency_diagram import exposure_mermaid  # pylint: disable=import-outside-toplevel

            mermaid = exposure_mermaid(factor_rows, base_currency=base_currency)
        except Exception:  # pylint: disable=broad-except
            mermaid = None
        if mermaid:
            lines += [
                "",
                (
                    "Shared factor exposures: allocated exposure is non-additive across overlapping "
                    "channels, and overlapping channels are not independent risks."
                ),
                "",
                "```mermaid",
                mermaid,
                "```",
            ]


def _render_strategic_groups_section(lines, integrated):
    # 10 Strategic groups
    lines += ["", "## 10. Industry and strategic groups", ""]
    groups = integrated.get("strategic_groups") or {}
    render_sector_analysis(lines, groups.get("sector_analysis"))
    strategic = groups.get("strategic") or {}
    lines += ["", f"Strategic mode: **{strategic.get('mode') or 'n/a'}**"]

    targets = groups.get("asset_class_targets")
    if isinstance(targets, dict) and targets:
        lines += ["", "### Asset class targets", ""]
        lines += _table(
            ["Asset class", "Target % NAV"],
            [
                [str(asset_class), _pct(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else _cell(value)]
                for asset_class, value in targets.items()
            ],
        )
    elif targets:
        lines += ["", f"Asset class targets: {_cell(targets)}"]

    concentration = groups.get("concentration") or {}
    if not isinstance(concentration, dict) or not concentration:
        lines += ["", "No concentration analysis available."]
        return
    lines += ["", "### Hidden economic concentration", ""]
    coverage = concentration.get("coverage") or {}
    if isinstance(coverage, dict) and coverage:
        lines.append(
            f"Factor-data coverage: {coverage.get('positions_with_factor_data', 'n/a')}/{coverage.get('positions', 'n/a')} positions "
            f"({coverage.get('factor_data_source') or 'n/a'}); unmapped share of NAV: {_pct(concentration.get('unmapped_share_of_nav'))}."
        )
    factor_rows = [row for row in (concentration.get("factor_exposure") or []) if isinstance(row, dict)]
    if factor_rows:
        lines += ["", "#### Factor exposures", ""]
        lines += _table(
            ["Factor", "Gross % NAV", "Net % NAV", "Overlapping % NAV", "Positions", "Held by"],
            [
                [
                    row.get("factor"),
                    _pct(row.get("gross_exposure")),
                    _pct(row.get("net_exposure")),
                    _pct(row.get("overlapping_share")),
                    row.get("positions_count") if row.get("positions_count") is not None else len(row.get("positions") or []),
                    _names_summary(row.get("positions")),
                ]
                for row in factor_rows[:20]
            ],
        )
    severe = concentration.get("severe_scenarios") or {}
    severe_rows = [[str(name).replace("_", " "), _pct(row.get("portfolio_return")), _pct(row.get("coverage"))] for name, row in severe.items() if isinstance(row, dict)]
    if severe_rows:
        lines += ["", "#### Severe scenarios (asset-class shocks)", ""]
        lines += _table(["Scenario", "Portfolio return", "Coverage"], severe_rows)

    impacts = concentration.get("marginal_impacts") or {}
    if isinstance(impacts, dict) and impacts:
        marginal = impacts.get("marginal") or {}
        lines += ["", "### Position marginal impact", ""]
        lines.append(
            f"Portfolio expected return {_pct(impacts.get('portfolio_expected_return'))}; volatility {_pct(impacts.get('portfolio_volatility'))}; "
            f"HHI {format_number(impacts.get('hhi'), 4)}; effective positions {format_number(impacts.get('effective_positions'), 1)}; "
            f"liquidity total {format_number(impacts.get('liquidity_total'), 2)}."
        )
        if isinstance(marginal, dict) and marginal:
            ordered = sorted(
                ((asset_id, row) for asset_id, row in marginal.items() if isinstance(row, dict)),
                key=lambda item: abs(float(item[1].get("weight") or 0.0)),
                reverse=True,
            )[:10]
            lines += ["", "Largest positions:", ""]
            lines += _table(
                ["Position", "Weight % NAV", "ER contribution", "Volatility contribution", "Share of risk", "Liquidity share", "Scenario return"],
                [
                    [
                        asset_id,
                        _pct(row.get("weight")),
                        _pct(row.get("marginal_expected_return")),
                        _cell(row.get("volatility_contribution")),
                        _pct(row.get("share_of_risk")),
                        _pct(row.get("liquidity_share")),
                        _pct(row.get("scenario_return")),
                    ]
                    for asset_id, row in ordered
                ],
            )
        if impacts.get("note"):
            lines += ["", str(impacts.get("note"))]

    correlated = [row for row in (concentration.get("correlated_groups") or []) if isinstance(row, dict)]
    if correlated:
        lines += ["", f"#### Highly correlated positions (correlation >= 0.60; {len(correlated)} pair(s))", ""]
        lines += _table(
            ["Position A", "Position B", "Correlation"],
            [[row.get("a"), row.get("b"), _cell(row.get("correlation"))] for row in correlated[:20]],
        )
    if concentration.get("note"):
        lines += ["", str(concentration.get("note"))]


def _render_fundamental_scenarios_section(lines, integrated, linker=None):
    # 10 Fundamental scenarios
    link = linker or _identity_linker
    lines += ["", "## 11. Fundamental scenarios", ""]
    lines.append((integrated.get("fundamental_scenarios") or {}).get("note") or "No fundamental scenarios available.")
    scenarios_rows = []
    for a in ((integrated.get("fundamental_scenarios") or {}).get("security_assessments") or []):
        if a.get("ticker"):
            issuer_cell = a.get("issuer_id")
            ticker_cell = link(a.get("ticker"), a.get("ticker"), a.get("issuer_id"))
        else:
            issuer_cell = link(a.get("issuer_id"), a.get("issuer_id"))
            ticker_cell = a.get("ticker")
        scenarios_rows.append(
            [
                issuer_cell,
                ticker_cell,
                (a.get("expected_return_bounded") or {}).get("downside"),
                (a.get("expected_return_bounded") or {}).get("expected_return"),
                (a.get("expected_return_bounded") or {}).get("upside"),
                (a.get("expected_return_bounded") or {}).get("confidence"),
            ]
        )
    if scenarios_rows:
        lines += _table(["Issuer", "Ticker", "Downside", "Central", "Upside", "Confidence"], scenarios_rows)

    # 11 Valuation ranges
    valuation = integrated.get("valuation") or {}
    return valuation


def _render_valuation_ranges_section(lines, integrated, valuation, linker=None):
    link = linker or _identity_linker
    lines += ["", "## 12. Valuation ranges", ""]
    lines += _table(
        [
            "Issuer",
            "Ticker",
            "Target",
            "Achieved",
            "Coverage",
            "Coverage action",
            "Value/share",
            "Price",
            "Upside",
            "Confidence",
            "Dispersion (all methods)",
            "DCF dispersion",
            "Outcome",
            "Publishable",
            "Withheld",
            "Calculation",
            "Publication status",
            "Publication reason",
            "Missing",
        ],
        [
            [
                row.get("issuer_id"),
                link(row.get("ticker"), row.get("ticker"), row.get("issuer_id")),
                row.get("target_depth"),
                row.get("achieved_depth"),
                row.get("coverage_status"),
                row.get("coverage_action"),
                row.get("base_value_per_share"),
                row.get("market_price"),
                row.get("upside_to_base"),
                (row.get("uncertainty") or {}).get("confidence_label"),
                (row.get("uncertainty") or {}).get("method_dispersion"),
                (row.get("uncertainty") or {}).get("dcf_method_dispersion"),
                row.get("research_outcome"),
                row.get("publishable"),
                row.get("withheld"),
                row.get("calculation_status") or ((row.get("publication_evidence") or {}).get("calculation_status") if isinstance(row.get("publication_evidence"), dict) else None),
                row.get("publication_evidence", {}).get("status") if isinstance(row.get("publication_evidence"), dict) else row.get("publication_status"),
                "; ".join(row.get("publication_typed_reasons") or [])
                or (row.get("publication_evidence", {}).get("reason") if isinstance(row.get("publication_evidence"), dict) else row.get("publication_reason")),
                row.get("missing_information"),
            ]
            for row in (valuation.get("rows") or [])
        ],
    )

    # 12 Expected returns
    er = integrated.get("expected_returns") or {}
    return er


def _render_expected_return_provenance(lines, provenance):
    if not isinstance(provenance, dict) or not provenance:
        return
    scalar_rows = [
        [key, value]
        for key, value in provenance.items()
        if key != "note" and not isinstance(value, (dict, list, tuple))
    ]
    if scalar_rows:
        lines += ["", "Expected-return provenance:", ""]
        lines += _table(["Provenance field", "Value"], scalar_rows)
    categories = provenance.get("categories")
    if isinstance(categories, dict) and categories:
        rows = [
            [
                name,
                _pct(row.get("weight_fraction")),
                _pct(row.get("expected_return_contribution")),
                _pct(row.get("share_of_covered_expected_return")),
            ]
            for name, row in categories.items()
            if isinstance(row, dict)
        ]
        if rows:
            lines += ["", "Provenance by expected-return source:", ""]
            lines += _table(["Source", "Weight fraction", "ER contribution", "Share of covered ER"], rows)
    by_basis = provenance.get("by_canonical_basis")
    if isinstance(by_basis, dict) and by_basis:
        rows = [
            [name, _pct(row.get("weight_fraction")), _pct(row.get("weight"))]
            for name, row in by_basis.items()
            if isinstance(row, dict)
        ]
        if rows:
            lines += ["", "Provenance by return basis:", ""]
            lines += _table(["Return basis", "Weight fraction", "Weight"], rows)
    other = [
        [key, _cell(value)]
        for key, value in provenance.items()
        if key not in {"note", "categories", "by_canonical_basis"} and isinstance(value, (dict, list, tuple))
    ]
    if other:
        lines += ["", "Other provenance details:", ""]
        lines += _table(["Provenance field", "Value"], other)
    if provenance.get("note"):
        lines += ["", str(provenance.get("note"))]


def _render_expected_returns_section(lines, er, integrated, linker=None):
    link = linker or _identity_linker
    lines += ["", "## 13. Expected returns", ""]
    lines += _table(
        ["Issuer", "Ticker", "Annual", "Downside", "Upside", "Basis", "Conditional", "Company-specific", "Horizon", "Confidence"],
        [
            [
                row.get("issuer_id"),
                link(row.get("ticker"), row.get("ticker"), row.get("issuer_id")),
                row.get("expected_return_annual"),
                row.get("downside"),
                row.get("upside"),
                row.get("canonical_return_basis") or row.get("return_basis"),
                row.get("total_return_conditional"),
                row.get("company_specific"),
                row.get("horizon_years"),
                row.get("confidence"),
            ]
            for row in (er.get("rows") or [])
        ],
    )
    provenance = er.get("provenance") or {}
    if provenance:
        _render_expected_return_provenance(lines, provenance)

    # 13 Risk & covariance
    risk = integrated.get("risk") or {}
    return risk


def _render_risk_covariance_section(lines, integrated, risk):
    lines += ["", "## 14. Risk and covariance", ""]
    lines += _table(
        ["Item", "Value"],
        [
            ["Covariance", risk.get("covariance")],
            ["Covariance fingerprint", risk.get("covariance_fingerprint")],
            ["Stress correlation floor", risk.get("stress_correlation")],
            ["Notes", risk.get("optimizer_covariance_notes")],
        ],
    )

    audit = integrated.get("risk_decision_audit") or {}
    if audit:
        coverage_audit = audit.get("risk_coverage") or {}
        weights_audit = coverage_audit.get("weights") or {}
        contributions_audit = audit.get("risk_contributions") or {}
        gap_audit = audit.get("optimizer_vs_implementable") or {}
        lines += ["", "### 14.1 Risk and decision auditability (per security)", ""]
        lines += _table(
            ["Coverage item", "NAV weight"],
            [
                ["Covered by security covariance", _pct(weights_audit.get("covered_by_security_covariance_nav"))],
                ["Estimated covariance weight", _pct(weights_audit.get("estimated_covariance_weight_nav"))],
                ["Substituted covariance weight", _pct(weights_audit.get("substituted_covariance_weight_nav"))],
                ["Excluded from security covariance (funds/gold/crypto/restricted)", _pct(weights_audit.get("excluded_from_security_covariance_nav"))],
                ["Deployable cash", _pct(weights_audit.get("cash_weight_nav"))],
                ["Non-deployable cash (reserved/locked/unsettled)", _pct(weights_audit.get("non_deployable_cash_weight_nav"))],
                ["Total accounted", _pct(weights_audit.get("total_accounted_weight_nav"))],
            ],
        )
        lines += _table(
            ["Risk reconciliation", "Value"],
            [
                ["Method", contributions_audit.get("method")],
                ["Volatility", contributions_audit.get("volatility")],
                ["Sum of component risk contributions", contributions_audit.get("sum_component_contributions")],
                ["Reconciles to volatility", contributions_audit.get("reconciles")],
                ["Optimizer target sum", gap_audit.get("optimizer_target_sum_nav")],
                ["Implementable target sum", gap_audit.get("implementable_target_sum_nav")],
                ["Assets with material optimizer/implementable gap", gap_audit.get("assets_with_material_gap")],
                ["Max absolute weight gap", gap_audit.get("max_abs_weight_gap_nav")],
            ],
        )
        top_rows = contributions_audit.get("top_contributors") or []
        if top_rows:
            lines += ["", "Top component risk contributions:"]
            lines += _table(
                ["Asset", "Component contribution", "% of volatility"],
                [[row.get("symbol"), row.get("component_risk_contribution"), row.get("pct_of_volatility")] for row in top_rows],
            )
        per_security_rows = sorted(audit.get("per_security") or [], key=lambda row: abs(float(row.get("current_weight_nav") or 0.0)), reverse=True)[:20]
        if per_security_rows:
            lines += [
                "",
                "Per-security weights, risk contribution, covariance coverage and expected-return provenance (material holdings):",
            ]
            lines += _table(
                [
                    "Asset",
                    "Current %",
                    "Optimizer %",
                    "Implementable %",
                    "Risk contrib",
                    "% vol",
                    "Covariance",
                    "ER basis",
                    "Company-specific",
                    "Publishable",
                    "Allocation eligible",
                    "Diagnostic only",
                ],
                [
                    [
                        row.get("symbol"),
                        _pct(row.get("current_weight_nav")),
                        _pct(row.get("optimizer_target_weight_nav")),
                        _pct(row.get("implementable_target_weight_nav")),
                        row.get("component_risk_contribution"),
                        row.get("component_risk_contribution_pct_of_volatility"),
                        row.get("covariance_status"),
                        (row.get("expected_return") or {}).get("canonical_return_basis"),
                        (row.get("expected_return") or {}).get("company_specific"),
                        (row.get("expected_return") or {}).get("publishable"),
                        (row.get("expected_return") or {}).get("allocation_eligible"),
                        (row.get("expected_return") or {}).get("diagnostic_only_present"),
                    ]
                    for row in per_security_rows
                ],
            )
        if excluded_by_class := weights_audit.get("excluded_by_asset_class"):
            lines += ["", f"Excluded-from-security-covariance NAV by asset class: {_cell(excluded_by_class)}"]


def _render_stress_testing_section(lines, integrated, stress):
    # 14 Integrated stress
    lines += ["", "## 15. Integrated stress testing", ""]
    stress_rows = stress.get("scenarios") or {}
    if stress_rows:
        lines += _table(
            ["Scenario", "Loss base", "Loss % NAV", "Applicable", "Shared factor", "Unresolved % NAV", "Factor shocks"],
            [
                [
                    row.get("label") or name,
                    row.get("loss_base"),
                    row.get("loss_pct_nav"),
                    row.get("applicable"),
                    row.get("shared_factor_scenario"),
                    row.get("unresolved_exposure_pct_nav"),
                    row.get("factor_shocks"),
                ]
                for name, row in stress_rows.items()
            ],
        )
        shared = stress.get("shared_factor_scenarios") or {}
        lines += ["", f"Shared-factor scenarios: {', '.join(shared.keys()) if shared else 'none'}. Worst scenario: {(stress.get('worst_scenario') or {}).get('label') or 'n/a'}."]
    else:
        lines.append(f"Stress testing {stress.get('status')}: {stress.get('reason') or 'see provenance'}")

    # 15 Strategic allocation
    strategic = integrated.get("strategic_allocation") or {}
    return strategic


def _render_strategic_allocation_section(lines, integrated, strategic):
    lines += ["", "## 16. Strategic allocation", ""]
    lines += _table(
        ["Item", "Value"],
        [
            ["Mode", strategic.get("mode")],
            ["Semantic", strategic.get("integration_semantic")],
            ["Equity target", strategic.get("equity_target")],
            ["Equity band", strategic.get("equity_band")],
            ["Hard mandate", strategic.get("hard_mandate")],
            ["Gaps", strategic.get("gaps") or strategic.get("implementation_gaps")],
            ["Scope note", strategic.get("whole_portfolio_vs_sleeve")],
        ],
    )

    # 16 Feasibility & optimization
    feasibility = integrated.get("feasibility") or {}
    return feasibility


def _render_feasibility_optimization_section(lines, feasibility, integrated):
    lines += ["", "## 17. Feasibility and optimization methods", ""]
    lines += _table(
        ["Item", "Value"],
        [
            [key, feasibility.get(key)]
            for key in (
                "feasibility_status",
                "mathematical_feasibility",
                "economic_eligibility",
                "implementation_feasibility",
                "recommendation_eligibility",
                "mandate_feasible",
                "mandate_infeasible_reasons",
                "mandatory_constraints_satisfied",
                "authoritative_recommendation_eligible",
                "pre_solve_conflicts",
            )
        ],
    )
    method_rows = ((feasibility.get("methods") or {}).items()) if isinstance(feasibility.get("methods"), dict) else []
    if method_rows:
        lines += [""]
        lines += _table(
            ["Method", "Expected return", "Volatility", "Turnover", "Cash", "Feasible", "Authoritative"],
            [
                [
                    name,
                    m.get("expected_return"),
                    m.get("volatility"),
                    m.get("turnover_vs_current"),
                    m.get("cash_weight"),
                    m.get("feasible") if m.get("feasible") is not None else m.get("feasibility_status"),
                    m.get("authoritative_recommendation_eligible"),
                ]
                for name, m in method_rows
            ],
        )

    # 17 Constraints
    constraints = integrated.get("constraints") or {}
    return constraints


def _render_constraint_statuses_section(lines, constraints, integrated):
    lines += ["", "## 18. Constraint enforcement statuses", ""]
    enforcement = constraints.get("enforcement") or {}
    if enforcement:
        lines += _table(
            ["Constraint", "Status", "Mandatory", "Mechanism", "Reason", "Evidence"],
            [[key, row.get("status"), row.get("mandatory"), row.get("mechanism"), row.get("reason"), row.get("evidence")] for key, row in enforcement.items()],
        )
    lines.append("")
    lines.append(constraints.get("note") or "")

    # 18 Recommended portfolio
    portfolio_block = integrated.get("recommended_portfolio") or {}
    return portfolio_block


def _render_recommended_portfolio_section(lines, integrated, portfolio_block, linker=None):
    link = linker or _identity_linker
    lines += ["", "## 19. Recommended portfolio and security weights", ""]
    targets = portfolio_block.get("target_weights") or []
    if targets:
        lines += _table(
            ["Symbol", "Current weight", "Target weight", "Delta value"],
            [
                [
                    link(t.get("symbol") or t.get("asset_id"), t.get("symbol"), t.get("asset_id")),
                    t.get("current_weight"),
                    t.get("target_weight"),
                    t.get("delta_value_base"),
                ]
                for t in targets[:80]
            ],
        )
    else:
        lines.append("No target weight vector produced (current portfolio retained).")

    # 19 Transactions
    transactions = integrated.get("transactions") or {}
    return transactions


def _render_transactions_section(lines, integrated, transactions):
    lines += ["", "## 20. Transactions, costs, funding and tax lots", ""]
    lines += _table(
        ["Item", "Value"],
        [
            ["Status", transactions.get("status")],
            ["Trades", transactions.get("trades")],
            ["Sells", transactions.get("sells")],
            ["Funded buys", transactions.get("funded_buys")],
            ["Unfunded buys", transactions.get("unfunded_buys")],
            ["Rejected", transactions.get("rejected")],
            ["Restricted/unsellable", transactions.get("restricted_or_unsellable")],
            ["Cash", transactions.get("cash")],
            ["Costs", transactions.get("costs")],
            ["Tax", transactions.get("tax")],
            ["Warnings", transactions.get("warnings")],
        ],
    )

    # 20 Counterfactuals
    cf = integrated.get("counterfactuals") or {}
    return cf


def _render_counterfactuals_section(lines, cf):
    lines += ["", "## 21. Counterfactuals and alternatives", ""]
    cf_rec = cf.get("recommendation") or {}
    lines.append(f"Selection **{cf_rec.get('selection')}** — status **{cf_rec.get('status')}**, reason code **{cf_rec.get('reason_code')}**. {cf_rec.get('reason') or ''}")
    lines.append("")
    candidates = cf_rec.get("candidates") or {}
    if candidates:
        lines += _table(
            ["Alternative", "Available", "Feasible", "Expected return", "Volatility", "Turnover", "Turnover cost", "Reason"],
            [
                [
                    name,
                    c.get("available"),
                    c.get("feasible"),
                    c.get("expected_annual_return"),
                    c.get("volatility"),
                    c.get("turnover"),
                    c.get("turnover_cost_fraction"),
                    c.get("available_reason") or c.get("rejection_reason") or c.get("status"),
                ]
                for name, c in candidates.items()
            ],
        )
    rejections = cf_rec.get("rejections") or {}
    if rejections:
        lines += ["", "Rejections: " + "; ".join(f"{k}: {v}" for k, v in rejections.items())]


def _render_final_recommendation_section(lines, integrated, rec):
    # 21 Recommendation & limitations
    lines += ["", "## 22. Final recommendation, limitations and matters requiring review", ""]
    lines.append(f"- Selection: **{rec.get('selection')}** ({rec.get('status')}; {rec.get('reason_code')})")
    lines.append(f"- {rec.get('reason') or ''}")
    for item in integrated.get("limitations") or []:
        lines.append(f"- Limitation: {item}")

    # 22 Reproducibility
    repro = integrated.get("reproducibility") or {}
    return repro


def _render_reproducibility_section(lines, repro):
    lines += ["", "## 23. Reproducibility and provenance", ""]
    lines += _table(
        ["Item", "Value"],
        [
            ["Schema", repro.get("schema_version")],
            ["Generated at", repro.get("generated_at_utc")],
            ["As of", repro.get("as_of")],
            ["Research depth", repro.get("research_depth")],
            ["Estimate only", repro.get("estimate_only")],
            ["Offline", repro.get("offline")],
            ["Budget (EUR)", repro.get("budget_eur")],
            ["Research budget (EUR)", repro.get("research_budget_eur")],
            ["Estimated spend (EUR)", repro.get("budget_spent_estimate_eur")],
            ["Covariance fingerprint", repro.get("covariance_fingerprint")],
            ["Correlation fingerprint", repro.get("correlation_fingerprint")],
            ["Cache reuse", repro.get("analysis_cache_reuse")],
        ],
    )
    lines.append("")
    lines.append(repro.get("note") or "")


def render_integrated_markdown(report: dict, *, link_base_dir: str | Path | None = None, include_diagrams: bool = True) -> str:
    """Render the 23-section integrated report as Markdown from the canonical report object."""
    integrated = report.get("integrated") or {}
    linker = _make_research_linker(integrated, link_base_dir)
    summary = integrated.get("executive_summary") or {}
    research = integrated.get("research") or {}
    plan = research.get("plan") or {}
    execution = research.get("execution") or {}
    coverage = integrated.get("coverage") or {}
    lines = [
        f"# Integrated portfolio analysis — {report.get('portfolio_id') or 'default'}",
        "",
        f"- As of: **{report.get('as_of')}** | Base currency: **{report.get('base_currency')}** | Status: **{report.get('status')}**",
        f"- NAV: **{_nav(summary.get('nav'))}** | Available cash: **{_nav(summary.get('available_cash'))}** | Restricted/locked: **{_nav(summary.get('restricted_or_locked_value'))}**",
        f"- Counterfactual selection: **{summary.get('counterfactual_selection')}** ({summary.get('counterfactual_status')}; {summary.get('counterfactual_reason_code')})",
        (
            f"- Mandate feasible: **{summary.get('mandate_feasible')}** | Feasibility: **{summary.get('feasibility_status')}** | "
            f"Authoritative recommendation eligible: **{summary.get('authoritative_recommendation_eligible')}**"
        ),
        "",
    ]
    rec = _render_executive_summary_section(lines, integrated, summary)
    _render_inputs_provenance_section(lines, integrated)
    _render_portfolio_sources_section(lines, integrated, linker)
    _render_accounting_nav_section(lines, integrated)
    _render_data_quality_section(lines, integrated)
    _render_research_plan_section(lines, execution, plan, linker)
    _render_coverage_funnel_section(lines, coverage)
    factors, stress = _render_company_findings_section(lines, integrated, linker)
    _render_economic_exposure_section(lines, factors, include_diagrams=include_diagrams, base_currency=report.get("base_currency"))
    _render_strategic_groups_section(lines, integrated)
    valuation = _render_fundamental_scenarios_section(lines, integrated, linker)
    er = _render_valuation_ranges_section(lines, integrated, valuation, linker)
    risk = _render_expected_returns_section(lines, er, integrated, linker)
    _render_risk_covariance_section(lines, integrated, risk)
    strategic = _render_stress_testing_section(lines, integrated, stress)
    feasibility = _render_strategic_allocation_section(lines, integrated, strategic)
    constraints = _render_feasibility_optimization_section(lines, feasibility, integrated)
    portfolio_block = _render_constraint_statuses_section(lines, constraints, integrated)
    transactions = _render_recommended_portfolio_section(lines, integrated, portfolio_block, linker)
    cf = _render_transactions_section(lines, integrated, transactions)
    _render_counterfactuals_section(lines, cf)
    repro = _render_final_recommendation_section(lines, integrated, rec)
    _render_reproducibility_section(lines, repro)
    return "\n".join(lines).rstrip() + "\n"


def render_integrated_text(report: dict, *, link_base_dir: str | Path | None = None, include_diagrams: bool = True) -> str:
    """Console-friendly text: the same Markdown structure without relying on an external renderer."""
    return render_integrated_markdown(report, link_base_dir=link_base_dir, include_diagrams=include_diagrams)


def _integrated_sheets(report: dict) -> list[dict]:
    integrated = report.get("integrated") or {}
    summary = integrated.get("executive_summary") or {}
    source_block = integrated.get("portfolio_sources") or {}
    source_rows = [row for row in (source_block.get("sources") or []) if isinstance(row, dict)]
    if isinstance(source_block.get("combined"), dict) and source_block.get("combined"):
        source_rows.append(source_block["combined"])
    sheets = [
        {
            "name": "Executive Summary",
            "rows": [["Metric", "Value"]]
            + [[key, value] for key, value in summary.items() if key not in {"coverage", "next_actions"}]
            + [["Coverage", summary.get("coverage")]]
            + [["Next actions", summary.get("next_actions")]],
        },
        {
            "name": "Portfolio Sources",
            "rows": [
                [
                    "Source",
                    "Accounts",
                    "Currencies",
                    "NAV",
                    "Share of combined NAV",
                    "Positions value",
                    "Available cash",
                    "Restricted/locked",
                    "Positions",
                    "Broker-reported NAV",
                    "Reconciliation difference",
                    "Reconciliation status",
                ]
            ]
            + [
                [
                    row.get("label") or row.get("source"),
                    ", ".join(row.get("account_ids") or []),
                    ", ".join(row.get("currencies") or []),
                    row.get("nav"),
                    row.get("share_of_combined_nav"),
                    row.get("invested_value"),
                    row.get("available_cash"),
                    row.get("restricted_or_locked_value"),
                    row.get("positions_count"),
                    row.get("broker_reported_nav"),
                    row.get("reconciliation_difference"),
                    row.get("reconciliation_status"),
                ]
                for row in source_rows
            ],
        },
        {
            "name": "Source Holdings",
            "rows": [
                ["Source", "Symbol", "Name", "Asset class", "Currency", "Quantity", "Market value", "Weight in source NAV", "Weight of combined NAV"]
            ]
            + [
                [
                    row.get("source_label") or row.get("source"),
                    row.get("symbol"),
                    row.get("name"),
                    row.get("asset_class"),
                    row.get("currency"),
                    row.get("quantity"),
                    row.get("market_value_base"),
                    row.get("weight_in_source_nav"),
                    row.get("weight_of_combined_nav"),
                ]
                for row in (source_block.get("holdings") or [])
                if isinstance(row, dict)
            ],
        },
        {
            "name": "Research Plan",
            "rows": [["Rank", "Issuer", "Target", "Achieved", "Coverage", "Coverage action", "Next depth", "Next cost EUR", "Queue since", "Planned depth", "Outcome", "Priority score", "Estimated cost EUR", "Reason"]]
            + [
                [
                    row.get("priority_rank"),
                    row.get("issuer_id") or row.get("ticker"),
                    row.get("target_depth"),
                    row.get("achieved_depth"),
                    row.get("coverage_status"),
                    row.get("coverage_action"),
                    row.get("coverage_action_target_depth"),
                    row.get("coverage_action_estimated_cost_eur"),
                    row.get("queue_since"),
                    row.get("planned_depth"),
                    row.get("research_outcome"),
                    row.get("priority_score"),
                    (row.get("estimated") or {}).get("cost_eur"),
                    row.get("priority_reason"),
                ]
                for row in ((integrated.get("research") or {}).get("plan", {}).get("issuers") or [])
            ],
        },
        {
            "name": "Coverage Root Causes",
            "rows": [["Category", "Issuers", "NAV fraction", "Valuation impact", "Expected return impact", "Allocation impact", "Purchase impact"]]
            + [
                [
                    row.get("category"),
                    row.get("issuers"),
                    row.get("nav_fraction"),
                    ((row.get("impact") or {}).get("publishable_valuation") or {}).get("issuers"),
                    ((row.get("impact") or {}).get("expected_return") or {}).get("issuers"),
                    ((row.get("impact") or {}).get("allocation_eligibility") or {}).get("issuers"),
                    ((row.get("impact") or {}).get("purchase_eligibility") or {}).get("issuers"),
                ]
                for row in ((integrated.get("coverage") or {}).get("root_causes") or [])
                if isinstance(row, dict)
            ],
        },
        {
            "name": "Valuation Ranges",
            "rows": [["Issuer", "Ticker", "Outcome", "Publishable", "Withheld", "Publication status", "Publication reason", "Base value per share", "Price", "Price currency", "Upside"]]
            + [
                [
                    row.get("issuer_id"),
                    row.get("ticker"),
                    row.get("research_outcome"),
                    row.get("publishable"),
                    row.get("withheld"),
                    (row.get("publication_evidence") or {}).get("status"),
                    (row.get("publication_evidence") or {}).get("reason"),
                    row.get("base_value_per_share"),
                    row.get("market_price"),
                    row.get("market_price_currency"),
                    row.get("upside_to_base"),
                ]
                for row in ((integrated.get("valuation") or {}).get("rows") or [])
            ],
        },
        {
            "name": "Expected Returns",
            "rows": [["Issuer", "Ticker", "Annual", "Downside", "Upside", "Basis", "Company specific", "Confidence", "Publishable", "Publication status", "Publication reason"]]
            + [
                [
                    row.get("issuer_id"),
                    row.get("ticker"),
                    row.get("expected_return_annual"),
                    row.get("downside"),
                    row.get("upside"),
                    row.get("canonical_return_basis"),
                    row.get("company_specific"),
                    row.get("confidence"),
                    row.get("publishable"),
                    row.get("publication_status"),
                    row.get("publication_reason"),
                ]
                for row in ((integrated.get("expected_returns") or {}).get("rows") or [])
            ],
        },
        {
            "name": "Risk and Stress",
            "rows": [["Scenario", "Loss base", "Loss % NAV", "Shared factor", "Unresolved % NAV"]]
            + [
                [row.get("label") or name, row.get("loss_base"), row.get("loss_pct_nav"), row.get("shared_factor_scenario"), row.get("unresolved_exposure_pct_nav")]
                for name, row in ((integrated.get("stress") or {}).get("scenarios") or {}).items()
            ],
        },
        {
            "name": "Allocation",
            "rows": [["Symbol", "Current weight", "Target weight", "Delta value"]]
            + [
                [t.get("symbol") or t.get("asset_id"), t.get("current_weight"), t.get("target_weight"), t.get("delta_value_base")]
                for t in ((integrated.get("recommended_portfolio") or {}).get("target_weights") or [])
            ],
        },
        {
            "name": "Constraints",
            "rows": [["Constraint", "Status", "Mandatory", "Mechanism", "Reason"]]
            + [[key, row.get("status"), row.get("mandatory"), row.get("mechanism"), row.get("reason")] for key, row in (((integrated.get("constraints") or {}).get("enforcement") or {}).items())],
        },
        {
            "name": "Counterfactuals",
            "rows": [["Alternative", "Available", "Feasible", "Expected return", "Volatility", "Turnover", "Reason"]]
            + [
                [name, c.get("available"), c.get("feasible"), c.get("expected_annual_return"), c.get("volatility"), c.get("turnover"), c.get("available_reason") or c.get("rejection_reason")]
                for name, c in (((integrated.get("counterfactuals") or {}).get("recommendation") or {}).get("candidates") or {}).items()
            ],
        },
        {
            "name": "Provenance",
            "rows": [["Item", "Value"]] + [[key, value] for key, value in ((integrated.get("reproducibility") or {}).items()) if key != "selective_invalidation"],
        },
    ]
    return sheets


def export_integrated_report(report: dict, path: str | Path, output_format: str | None = None) -> Path:
    """Write the integrated report to an explicit path in the chosen format."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fmt = str(output_format or target.suffix.lstrip(".") or "json").casefold()
    if fmt == "json":
        target.write_text(report_to_json(report), encoding="utf-8")
    elif fmt in {"md", "markdown"}:
        target.write_text(render_integrated_markdown(report, link_base_dir=target.parent), encoding="utf-8")
    elif fmt in {"xlsx", "excel"}:
        write_xlsx(_integrated_sheets(report), target)
    elif fmt in {"html", "htm"}:
        target.write_text(render_integrated_html(report, link_base_dir=target.parent), encoding="utf-8")
    elif fmt in {"text", "txt"}:
        target.write_text(render_integrated_text(report, link_base_dir=target.parent), encoding="utf-8")
    else:
        raise ValueError(f"unknown output format: {output_format}")
    return target


def write_integrated_reports(report: dict, *, out_dir: str | Path = ".cache/rebuild/portfolio", formats: tuple[str, ...] = ("json", "md", "xlsx", "html")) -> dict[str, str]:
    """Write the private integrated report in JSON, Markdown, Excel and interactive HTML (same report object)."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    base = "portfolio-analyze"
    paths: dict[str, str] = {}
    for output_format in formats:
        if output_format == "json":
            path = out / f"{base}.json"
            path.write_text(report_to_json(report), encoding="utf-8")
        elif output_format in {"md", "markdown"}:
            path = out / f"{base}.md"
            path.write_text(render_integrated_markdown(report, link_base_dir=path.parent), encoding="utf-8")
        elif output_format in {"xlsx", "excel"}:
            path = out / f"{base}.xlsx"
            write_xlsx(_integrated_sheets(report), path)
        elif output_format in {"html", "htm"}:
            path = out / f"{base}.html"
            path.write_text(render_integrated_html(report, link_base_dir=path.parent), encoding="utf-8")
        elif output_format in {"text", "txt"}:
            path = out / f"{base}.txt"
            path.write_text(render_integrated_text(report, link_base_dir=path.parent), encoding="utf-8")
        else:
            raise ValueError(f"unknown format: {output_format}")
        paths[output_format] = str(path)
    return paths


__all__ = [
    "DEFAULT_SCENARIOS",
    "INTEGRATED_SCHEMA",
    "REPORT_SECTIONS",
    "build_integrated_analysis",
    "export_integrated_report",
    "render_integrated_html",
    "render_integrated_markdown",
    "render_integrated_text",
    "write_integrated_reports",
]
