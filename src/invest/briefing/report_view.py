"""Report-shape compatibility, privacy redaction and output helpers for the daily briefing.

Split from :mod:`invest.briefing.orchestrator` to keep the orchestrator focused on flow.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from ..coercion import to_float
from . import render as render_module
from .contracts import (
    BRIEFING_SCHEMA,
    DECISION_STATES,
    first_present,
    iso_utc,
    parse_datetime,
    round_or_none,
)
from .inputs import _inventory_rows


def _research_coverage(inventory: dict, exposure: dict) -> dict:
    """Summarize research coverage and publication eligibility from inventory."""
    rows = _inventory_rows(inventory)
    eligible_total = sum((exposure.get(key) or {}).get("value_base") or 0.0 for key, row in exposure.items() if row.get("research_eligible"))
    analyzed = 0
    published = 0
    analyzed_value = 0.0
    published_value = 0.0
    missing: list[dict] = []
    for row in rows:
        issuer_id = str(row.get("issuer_id") or "").strip()
        if not issuer_id:
            continue
        summary = row.get("summary") if isinstance(row.get("summary"), dict) else {}
        exposure_row = exposure.get(issuer_id) or {}
        value = to_float(exposure_row.get("value_base")) or 0.0
        if summary and row.get("status", "available") == "available":
            analyzed += 1
            analyzed_value += value
            valuation = summary.get("valuation") or {}
            eligibility = summary.get("eligibility") or {}
            if valuation.get("publishable") is True or eligibility.get("point_estimate_publishable") is True:
                published += 1
                published_value += value
        else:
            missing.append(
                {
                    "issuer_id": issuer_id,
                    "ticker": row.get("ticker") or exposure_row.get("ticker"),
                    "name": row.get("name") or exposure_row.get("name"),
                    "reason": row.get("reason") or row.get("compatibility") or "no compatible cached research",
                    "weight": exposure_row.get("weight"),
                }
            )
    return {
        "issuers_total": len(rows),
        "issuers_with_research": analyzed,
        "issuers_with_publishable_valuation": published,
        "research_eligible_nav": round(eligible_total, 2),
        "research_coverage_nav_ratio": round(analyzed_value / eligible_total, 6) if eligible_total else None,
        "publishable_coverage_nav_ratio": round(published_value / eligible_total, 6) if eligible_total else None,
        "missing": missing,
    }


def _risk_label(risk: dict, portfolio_info: dict) -> dict:
    """Derive an explainable headline risk label from existing risk/concentration facts."""
    if not isinstance(risk, dict) or risk.get("status") in {"unavailable", "skipped", None, "error"}:
        return {"label": "unavailable", "basis": risk.get("reason") if isinstance(risk, dict) else "risk inputs unavailable"}
    positions = ((portfolio_info.get("exposures") or {}).get("positions") or []) if isinstance(portfolio_info, dict) else []
    weights = sorted((float(row.get("weight") or 0.0) for row in positions if isinstance(row, dict) and row.get("weight") is not None), reverse=True)
    if not weights:
        weights = sorted(
            (float(row.get("value") or 0.0) for row in (risk.get("top_holdings_by_weight") or []) if isinstance(row, dict)),
            reverse=True,
        )
    if weights and weights[0] > 0:
        top_weight = weights[0]
        if top_weight >= 0.25:
            label, threshold = "elevated", "largest position weight >= 25% of NAV"
        elif top_weight >= 0.10:
            label, threshold = "moderate", "largest position weight 10-25% of NAV (above the 10% single-name threshold)"
        else:
            label, threshold = "diversified", "largest position weight < 10% of NAV"
        return {
            "label": label,
            "top_position_weight": round(top_weight, 6),
            "basis": f"derived from current accounting weights: {threshold}; risk engine status={risk.get('status')}",
        }
    return {"label": "available", "basis": f"risk engine status={risk.get('status')}; concentration weights unavailable"}


def _portfolio_assessment(snapshot: dict, computed: dict, portfolio_info: dict, risk: dict, exposure: dict | None = None) -> dict:
    """Build the headline portfolio assessment from explicit computed/derived facts."""
    totals = computed.get("totals") or {}
    nav = to_float(totals.get("total_net_assets"))
    cash = to_float(totals.get("available_cash"))
    cash_ratio = (cash / nav) if nav and cash is not None else None
    restricted = computed.get("restricted_assets") or {}
    investable_nav = restricted.get("investable_nav") if isinstance(restricted, dict) else None
    if cash_ratio is None:
        liquidity = {"label": "unavailable", "basis": "available cash or NAV unavailable"}
    elif cash_ratio >= 0.10:
        liquidity = {"label": "strong", "cash_weight": round(cash_ratio, 4), "basis": "available cash >= 10% of accounting NAV"}
    elif cash_ratio >= 0.03:
        liquidity = {"label": "adequate", "cash_weight": round(cash_ratio, 4), "basis": "available cash 3-10% of accounting NAV"}
    else:
        liquidity = {"label": "tight", "cash_weight": round(cash_ratio, 4), "basis": "available cash < 3% of accounting NAV"}
    exposure_rows = [row for row in (exposure or {}).values() if isinstance(row, dict)]
    risk_assessment = _risk_label(risk, {"exposures": {"positions": exposure_rows}})
    return {
        "accounting_nav": round(nav, 2) if nav is not None else None,
        "investable_nav": investable_nav or totals.get("investable_value"),
        "available_cash": round(cash, 2) if cash is not None else None,
        "available_cash_weight": round(cash_ratio, 6) if cash_ratio is not None else None,
        "restricted_or_locked_value": to_float(totals.get("locked_or_restricted_positions_value")),
        "portfolio_risk": risk_assessment,
        "liquidity": liquidity,
        "snapshot_age_days": snapshot.get("age_days"),
        "snapshot_stale": bool(snapshot.get("stale")),
        "snapshot_identity": snapshot.get("snapshot_fingerprint") or snapshot.get("fingerprint"),
        "reconciliation": portfolio_info.get("reconciliation"),
        "downstream_restricted": bool(portfolio_info.get("downstream_restricted")),
        "downstream_restricted_reasons": portfolio_info.get("downstream_reasons") or portfolio_info.get("restrictions") or [],
        "position_changes": portfolio_info.get("position_changes") or [],
    }


def _decision_assessment(decisions: dict, risk: dict, coverage: dict) -> dict:
    """Ensure decision states and withholding are explicit and never imply optimality."""
    payload = dict(decisions or {})
    payload.setdefault("status", "unavailable")
    payload.setdefault("trade_submitted", False)
    items = payload.get("items") or []
    withheld_states = {"inadequate_research", "manual_review_required", "await_information", "infeasible_mandate"}
    payload["actionable"] = [item for item in items if item.get("action") == "investigate" and item.get("state") not in withheld_states]
    payload["conditional"] = [item for item in items if item.get("state") not in withheld_states and item.get("action") != "investigate"]
    payload["withheld"] = [item for item in items if item.get("state") in withheld_states]
    payload.setdefault(
        "distinction_note",
        "No change, no implementable improvement, inadequate research, infeasible mandate and manual review are distinct states; insufficient research is never a justified no-change conclusion.",
    )
    payload["research_coverage"] = coverage
    payload["risk_restricted"] = bool(risk.get("unquantifiable_risks") or risk.get("downstream_restricted"))
    return payload


def _research_confidence_label(coverage: dict) -> str:
    """Derive an explainable research-confidence label from publishable coverage."""
    ratio = coverage.get("publishable_coverage_nav_ratio")
    research_ratio = coverage.get("research_coverage_nav_ratio")
    total = coverage.get("issuers_total") or 0
    publishable = coverage.get("issuers_with_publishable_valuation") or 0
    if total == 0 or ratio is None:
        return "unavailable"
    if ratio >= 0.5:
        label = "moderate"
    elif ratio >= 0.2:
        label = "low"
    else:
        label = "inadequate"
    suffix = f"; research coverage {research_ratio:.0%}" if research_ratio is not None else ""
    return f"{label} ({publishable}/{total} issuers with publishable valuation; {ratio:.0%} of research-eligible NAV{suffix})"


def _sanitize_data_quality(data_quality) -> dict:
    """Return a privacy-safe summary of portfolio data-quality messages (no account ids/amounts)."""

    if not isinstance(data_quality, dict):
        return {}
    result = {"status": data_quality.get("status"), "counts": {}, "items": []}
    for level in ("errors", "warnings", "info"):
        rows = data_quality.get(level) or []
        result["counts"][level] = len(rows) if isinstance(rows, list) else 0
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            message = str(row.get("message") or "")
            message = re.sub(r"\b(?:ibkr|etoro|manual|generic)_[A-Za-z0-9_]+", "[account-id]", message, flags=re.IGNORECASE)
            message = re.sub(r"\bU\d{6,12}\b", "[account-id]", message)
            message = re.sub(r"\b\d[\d,]*\.?\d*\b", "[value]", message)
            result["items"].append({"level": level, "code": row.get("code"), "message": message})
    return result


def _redact_identifiers(value):
    """Replace private broker position/lot/account identifiers in report strings."""

    pattern = re.compile(r"\b(?:ibkr|etoro|manual|generic)_[A-Za-z0-9_]+|\bU\d{6,12}\b", re.IGNORECASE)

    def scrub(item):
        if isinstance(item, dict):
            return {key: scrub(val) for key, val in item.items()}
        if isinstance(item, list):
            return [scrub(val) for val in item]
        if isinstance(item, str):
            return pattern.sub("[redacted-id]", item).replace(",]", "]")
        return item

    return scrub(value)


def _stress_rows(stress) -> list[dict]:
    """Normalize separated stress buckets into renderer-friendly rows without summing them."""
    rows: list[dict] = []
    if not isinstance(stress, dict):
        return rows
    labels = {
        "immediate_market_price_stress": "Immediate market-price stress",
        "fundamental_intrinsic_value_stress": "Fundamental intrinsic-value stress",
        "multi_period_cash_flow_stress": "Multi-period cash-flow stress",
    }
    for key, label in labels.items():
        bucket = stress.get(key)
        if not bucket:
            continue
        if isinstance(bucket, list):
            for row in bucket[:10]:
                if isinstance(row, dict):
                    rows.append(
                        {
                            "scenario": row.get("scenario") or row.get("name") or label,
                            "summary": row.get("summary") or row.get("description") or row.get("basis"),
                            "portfolio_impact": row.get("portfolio_impact") if row.get("portfolio_impact") is not None else row.get("portfolio_impact_pct"),
                            "basis": "separated existing stress bucket; not summed with other buckets",
                            "bucket": key,
                        }
                    )
        elif isinstance(bucket, dict):
            rows.append(
                {
                    "scenario": label,
                    "summary": ", ".join(f"{k}={v}" for k, v in list(bucket.items())[:4]),
                    "portfolio_impact": bucket.get("portfolio_impact") if isinstance(bucket, dict) else None,
                    "basis": "separated existing stress bucket; not summed with other buckets",
                    "bucket": key,
                }
            )
    return rows


def _attach_report_compat(  # pylint: disable=too-many-branches,too-many-statements
    report: dict, *, portfolio_summary: dict, coverage: dict, environment: dict, snapshot: dict, market_data: dict | None
) -> None:
    """Add renderer/quality-compatible views derived from the production component outputs."""
    assessment = report.get("assessment") if isinstance(report.get("assessment"), dict) else {}
    confidence = _research_confidence_label(coverage)
    environment_summary = environment.get("summary") if isinstance(environment.get("summary"), dict) else {}
    assessment.update(
        {
            "portfolio_risk": first_present(portfolio_summary.get("portfolio_risk"), "label") or "unavailable",
            "economic_environment": first_present(environment_summary, "overall_label", "label", "environment") or environment.get("status") or "unavailable",
            "liquidity": first_present(portfolio_summary.get("liquidity"), "label") or "unavailable",
            "research_confidence": confidence,
        }
    )
    report["assessment"] = assessment
    report["research_confidence"] = confidence
    portfolio = report.get("portfolio") if isinstance(report.get("portfolio"), dict) else {}
    portfolio.setdefault("status", snapshot.get("status"))
    age_days = snapshot.get("age_days")
    portfolio["snapshot"] = {
        "as_of": snapshot.get("snapshot_as_of"),
        "age_days": age_days,
        "age_hours": round(float(age_days) * 24.0, 4) if age_days is not None else None,
        "stale": bool(snapshot.get("stale")),
        "source": snapshot.get("source"),
    }
    exposures = portfolio.get("exposures") if isinstance(portfolio.get("exposures"), dict) else {}
    all_positions = [row for row in exposures.get("positions") or [] if isinstance(row, dict)]
    positions = [
        row
        for row in all_positions
        if str(row.get("asset_class") or "").casefold() not in {"cash", "money_market_cash"} and str(row.get("issuer_id") or row.get("ticker") or "").upper() not in {"CASH", "USD_CASH", "EUR_CASH"}
    ]
    portfolio["positions"] = positions
    portfolio["cash_weight"] = portfolio_summary.get("available_cash_weight")
    changes_detail = portfolio.get("changes") if isinstance(portfolio.get("changes"), dict) else {}
    raw_changes = changes_detail.get("position_changes") if isinstance(changes_detail.get("position_changes"), list) else []
    portfolio["changes"] = [
        {
            "issuer_id": row.get("issuer_id"),
            "ticker": row.get("ticker"),
            "name": row.get("name"),
            "from_weight": row.get("previous_weight") if row.get("previous_weight") is not None else row.get("from_weight"),
            "to_weight": row.get("current_weight") if row.get("current_weight") is not None else row.get("to_weight"),
            "reason": row.get("reason") or row.get("change_kind") or "position change",
        }
        for row in raw_changes
        if isinstance(row, dict)
    ]
    top_weight = max((to_float(row.get("weight")) or 0.0 for row in positions), default=0.0)
    concentration_warnings = []
    if top_weight > 0.10:
        concentration_warnings.append(f"Largest position weight {top_weight:.0%} exceeds the 10% single-name threshold")
    portfolio["concentration"] = {"threshold": 0.10, "top_weight": round(top_weight, 6), "warnings": concentration_warnings}
    reconciliation = changes_detail.get("reconciliation") if isinstance(changes_detail.get("reconciliation"), dict) else {}
    reconciliation_status = changes_detail.get("status") or reconciliation.get("status") or "unavailable"
    if changes_detail.get("downstream_restricted") and reconciliation_status == "reconciled":
        reconciliation_status = "reconciled_with_restrictions"
    portfolio["reconciliation"] = reconciliation_status
    portfolio["reconciliation_details"] = reconciliation
    report["portfolio"] = portfolio

    # data freshness compatibility
    freshness = report.get("data_freshness") if isinstance(report.get("data_freshness"), dict) else {}
    market_as_of = (market_data or {}).get("as_of") or snapshot.get("market_price_as_of") or snapshot.get("snapshot_as_of")
    if market_data:
        local_as_of_date = str(report.get("as_of") or "")[:10]
        prices_status = "closing" if str(market_as_of or "")[:10] == local_as_of_date else "stale"
        prices = {"status": prices_status, "as_of": market_as_of, "is_live": False, "basis": "latest recorded close (not live)", "source": (market_data or {}).get("source")}
    else:
        prices = {"status": "unavailable", "as_of": snapshot.get("snapshot_as_of"), "is_live": False, "basis": "no recorded market data supplied", "source": None}
    freshness["prices"] = prices
    snapshot_status = "unavailable" if snapshot.get("status") not in {"available", "ok"} else ("stale" if snapshot.get("stale") else "fresh")
    env_stale = (environment.get("freshness") or {}).get("stale_series") if isinstance(environment.get("freshness"), dict) else environment.get("stale_series")
    env_missing = (environment.get("freshness") or {}).get("missing_series") if isinstance(environment.get("freshness"), dict) else environment.get("missing_series")
    company_research_freshness = freshness.get("company_research") if isinstance(freshness.get("company_research"), dict) else {}
    research_dates = sorted({str(value) for value in company_research_freshness.get("as_of_dates") or [] if value})
    research_status = "fresh" if research_dates else "unavailable"
    if research_dates:
        latest_research = parse_datetime(research_dates[-1])
        as_of_dt = parse_datetime(report.get("as_of"))
        if latest_research and as_of_dt and (as_of_dt - latest_research).days > 14:
            research_status = "stale"
    items = [
        {"component": "portfolio snapshot", "status": snapshot_status, "as_of": snapshot.get("snapshot_as_of"), "source": snapshot.get("source")},
        {"component": "company research", "status": research_status, "as_of": research_dates[-1] if research_dates else None, "source": "cached company analyses"},
        {
            "component": "macro/sector conditions",
            "status": "unavailable" if environment.get("status") == "unavailable" else ("stale" if env_stale else "fresh"),
            "as_of": environment.get("as_of"),
            "source": environment.get("source"),
        },
    ]
    freshness["items"] = items
    # Legacy summary lists kept empty: the structured items + prices already drive
    # freshness rendering and quality checks without duplicating component names.
    freshness["stale"] = []
    freshness["unavailable"] = []
    freshness["broker_snapshot_age_hours"] = round(float(age_days) * 24.0, 4) if age_days is not None else None
    freshness["broker_snapshot_stale"] = bool(snapshot.get("stale"))
    freshness["research_confidence"] = confidence
    freshness["environment_stale_series"] = env_stale or []
    freshness["environment_missing_series"] = env_missing or []
    report["data_freshness"] = freshness

    # risk compatibility
    risk = report.get("risk") if isinstance(report.get("risk"), dict) else {}
    if risk:
        stress_detail = risk.get("stress")
        risk["stress_detail"] = stress_detail
        risk["stress"] = _stress_rows(stress_detail)
        risk["changes"] = []
        for row in risk.get("weight_changes") or []:
            if not isinstance(row, dict):
                continue
            change = to_float(row.get("change"))
            if change is None or abs(change) < 1e-9:
                continue
            risk["changes"].append(
                {
                    "title": f"{row.get('ticker') or row.get('issuer_id')} position weight",
                    "status": "revised",
                    "summary": f"weight {row.get('previous_weight')} -> {row.get('current_weight')} ({change:+.4f})",
                }
            )
        unquantifiable = []
        for row in risk.get("unquantifiable_exposures") or []:
            if not isinstance(row, dict):
                continue
            detail = row.get("detail")
            summary = f"{len(detail)} exposure(s) cannot be quantified from current evidence" if isinstance(detail, list) else str(detail or row.get("reason") or "exposure cannot be quantified")
            unquantifiable.append({"title": str(row.get("kind") or "unquantifiable exposure").replace("_", " "), "summary": summary, "material": True, "materiality": "material_unquantified"})
        risk["unquantifiable"] = unquantifiable
        contributors = [row for row in risk.get("top_risk_contributors") or [] if isinstance(row, dict)]
        if contributors and all(round_or_none(row.get("risk_contribution")) is not None for row in contributors):
            total = sum(float(row["risk_contribution"]) for row in contributors)
            if abs(total - 1.0) <= 0.02:
                risk["contributions"] = [
                    {"issuer_id": row.get("issuer_id"), "ticker": row.get("ticker"), "contribution": row.get("risk_contribution"), "weight": row.get("weight")} for row in contributors
                ]
        report["risk"] = risk

    # decisions compatibility
    decisions = report.get("decisions") if isinstance(report.get("decisions"), dict) else {}
    if decisions:
        items = decisions.get("items") or []
        if decisions.get("state") not in DECISION_STATES:
            if any(isinstance(row, dict) and row.get("state") == "inadequate_research" for row in items):
                decisions["state"] = "inadequate_research"
            elif any(isinstance(row, dict) and row.get("state") == "manual_review_required" for row in items):
                decisions["state"] = "manual_review_required"
            else:
                decisions["state"] = "await_information"
        decisions.setdefault("conditional", [])
        if not decisions.get("summary"):
            if decisions.get("state") == "inadequate_research":
                decisions["summary"] = (
                    f"Research is insufficient for {len(items)} assessed item(s); valuation-driven recommendations are withheld rather than treated as a justified no-change conclusion."
                )
            else:
                decisions["summary"] = f"{len(items)} assessed item(s); every conclusion requires review before any action."
        report["decisions"] = decisions

    material_priorities = ("critical", "high", "medium")
    material_count = sum(1 for row in report.get("developments") or [] if isinstance(row, dict) and row.get("priority") in material_priorities)
    report["quiet_day"] = material_count == 0
    report["summary"] = {
        "development_count": len(report.get("developments") or []),
        "counts_by_priority": {
            level: sum(1 for row in report.get("developments") or [] if isinstance(row, dict) and row.get("priority") == level) for level in ("critical", "high", "medium", "informational")
        },
        "quiet_day": material_count == 0,
    }


def _write_outputs(report: dict, *, out_dir: Path, report_format: str | None = None) -> dict:
    """Write detailed private and executive reports to latest + dated locations."""
    out_dir.mkdir(parents=True, exist_ok=True)
    date_dir = out_dir / "briefings" / str(report.get("as_of") or "")[:10]
    date_dir.mkdir(parents=True, exist_ok=True)
    briefing_id = str(report.get("briefing_id") or "briefing")
    detailed_json = render_module.render_report_json(report, public=False)
    detailed_md = render_module.render_detailed_markdown(report, include_private=True)
    executive_md = render_module.render_executive_markdown(report, include_private=False)
    dated_json = date_dir / f"{briefing_id}.json"
    dated_md = date_dir / f"{briefing_id}.md"
    dated_exec = date_dir / f"{briefing_id}.executive.md"
    for path, text in ((dated_json, detailed_json), (dated_md, detailed_md), (dated_exec, executive_md)):
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
    latest_json = out_dir / "latest.json"
    latest_md = out_dir / "latest.md"
    latest_exec = out_dir / "latest_executive.md"
    for path, text in ((latest_json, detailed_json), (latest_md, detailed_md), (latest_exec, executive_md)):
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
    paths = {
        "latest_json": str(latest_json),
        "latest_markdown": str(latest_md),
        "latest_executive": str(latest_exec),
        "dated_json": str(dated_json),
        "dated_markdown": str(dated_md),
        "dated_executive": str(dated_exec),
    }
    if report_format in {"json", "markdown", "text"}:
        paths["requested_format"] = report_format
    return paths


def _build_report_skeleton(*, as_of: datetime, session: dict, mode: dict, baseline: dict, observed_at: str) -> dict:
    """Create the report skeleton with explicit unavailable defaults."""
    return {
        "schema": BRIEFING_SCHEMA,
        "briefing_id": None,
        "content_fingerprint": None,
        "generated_at_utc": observed_at,
        "as_of": iso_utc(as_of),
        "information_cutoff": iso_utc(as_of),
        "session": session,
        "mode": mode,
        "baseline": baseline,
        "status": "complete",
        "portfolio": {"status": "unavailable", "summary": {}, "exposures": {}, "changes": {}},
        "environment": {"status": "unavailable", "reason": "conditions not supplied"},
        "developments": [],
        "theses": [],
        "valuation_attribution": [],
        "risk": {"status": "unavailable", "reason": "risk inputs not supplied"},
        "opportunities": [],
        "decisions": {"status": "unavailable", "items": [], "withheld": [], "trade_submitted": False},
        "upcoming_events": {"status": "unavailable", "buckets": {"next_24h": [], "next_7d": [], "next_30d": []}, "missing_evidence": []},
        "research_priorities": [],
        "data_freshness": {},
        "missing_information": [],
        "limitations": [],
        "metrics": {},
        "state_payload": {},
        "quality": {},
    }
