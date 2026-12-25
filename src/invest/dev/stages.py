# ruff: noqa: E501
"""Independent offline execution of production research components on frozen evidence.

Lightweight component runner for developer diagnostics (Milestone 7.5.1). Each stage accepts a
frozen company analysis document (or a frozen portfolio report for portfolio_coverage), invokes
the existing production function directly, and returns relevant inputs, outputs, validation
failures and source references. No acquisition, research completion, AI call or portfolio
optimisation is performed implicitly; any unexpected network access is blocked by the offline
environment configured in ``scripts/dev.py``.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import time
from collections.abc import Callable
from pathlib import Path
from statistics import median
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = "m7_5_1_component_stage_v1"
DEFAULT_PORTFOLIO_REPORT = ROOT / ".cache" / "rebuild" / "portfolio" / "portfolio-analyze.json"

STAGE_ALIASES = {
    "financials": "financials",
    "statements": "financials",
    "financial_statement_normalization": "financials",
    "debt": "debt",
    "debt_extraction": "debt",
    "debt_and_claims_extraction": "debt",
    "claims": "debt",
    "cash_flow": "cash_flow",
    "cash-flow": "cash_flow",
    "cashflow": "cash_flow",
    "statement_cash_flow": "cash_flow",
    "financial-reconciliation": "financial_reconciliation",
    "financial_reconciliation": "financial_reconciliation",
    "capital-claims": "capital_claims",
    "capital_claims": "capital_claims",
    "equity-bridge": "equity_bridge",
    "equity_bridge": "equity_bridge",
    "reit-financials": "reit_financials",
    "reit_financials": "reit_financials",
    "geography": "geography",
    "geographic_extraction": "geography",
    "geopolitics": "geography",
    "segments": "segments",
    "segment_extraction": "segments",
    "operating_kpis": "operating_kpis",
    "operating_kpi_extraction": "operating_kpis",
    "kpis": "operating_kpis",
    "guidance": "guidance",
    "guidance_extraction": "guidance",
    "guidance_reconciliation": "guidance_reconciliation",
    "guidance_reconcile": "guidance_reconciliation",
    "management_redflags": "management_redflags",
    "management_and_red_flags": "management_redflags",
    "management_and_red_flag_evaluation": "management_redflags",
    "peers": "peers",
    "peer_financial_comparison": "peers",
    "news": "news",
    "news_classification": "news",
    "news_and_material_event_classification": "news",
    "forecast": "forecast",
    "forecast_construction": "forecast",
    "reinvestment": "reinvestment_validation",
    "reinvestment_validation": "reinvestment_validation",
    "valuation": "valuation",
    "valuation_eligibility": "valuation_eligibility",
    "eligibility": "valuation_eligibility",
    "expected_return": "expected_return",
    "expected_return_derivation": "expected_return",
    "portfolio_coverage": "portfolio_coverage",
    "coverage": "portfolio_coverage",
}

STAGE_FUNCTIONS = {
    "financials": "financial_package + statement completeness/reconciliation/debt/cash component reconstruction (analysis helpers)",
    "debt": "analysis.statement_components.reconstruct_debt + analysis.financials._apply_inline_xbrl_summary on frozen evidence",
    "cash_flow": "analysis.statement_components.reconstruct_cash + cash/investment reconciliation on frozen statements",
    "financial_reconciliation": "analysis.financial_reconciliation.reconcile_financial_statements on recovered frozen evidence",
    "capital_claims": "analysis.financial_reconciliation.assess_capital_claims on recovered frozen evidence",
    "equity_bridge": "analysis.financial_reconciliation.assess_capital_claims equity bridge and materiality",
    "reit_financials": "analysis.specialized_financials.extract_reit_ffo_affo / recovered specialized REIT evidence",
    "geography": "analysis.orchestrator._inline_geography_rows + analysis.geopolitical.investigate_geopolitical_exposure",
    "segments": "analysis.orchestrator._inline_segment_financials + frozen segment_financials summary",
    "operating_kpis": "analysis.operating_drivers.extract_operating_drivers",
    "guidance": "analysis.guidance.build_structured_guidance",
    "guidance_reconciliation": "analysis.guidance.build_structured_guidance + compare_guidance_to_forecast",
    "management_redflags": "analysis.orchestrator.attach_redflags_to_analysis",
    "peers": "portfolio.security_assessment._peers_component + frozen peer basket metrics",
    "news": "analysis.news.assess_news_evidence",
    "forecast": "analysis.economic_validation.validate_economic_forecast",
    "reinvestment_validation": "analysis.economic_validation.validate_economic_forecast (reinvestment/capex checks)",
    "valuation": "valuation.engine.value_company on frozen forecast/cost/capital evidence",
    "valuation_eligibility": "analysis.reliability._compute_claim_bounds + analysis.eligibility.assess_eligibility",
    "expected_return": "portfolio.expected_returns.investment_return_scenarios + bounded_expected_return",
    "portfolio_coverage": "portfolio.coverage.coverage_report on a frozen integrated portfolio report",
}


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------


def _num(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and math.isfinite(float(value)):
        return float(value)
    return None


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _unwrap(document: Any) -> dict:
    if isinstance(document, dict) and isinstance(document.get("results"), list) and document["results"]:
        document = document["results"][0]
    if not isinstance(document, dict):
        raise ValueError("frozen evidence document is not an object")
    return document


def _ticker_of(document: dict) -> str | None:
    for source in (document, document.get("identity") or {}):
        if isinstance(source, dict):
            for key in ("ticker", "symbol", "company_id"):
                value = source.get(key)
                if value:
                    return str(value).strip().upper()
    return None


def resolve_evidence_path(ticker: str, evidence: str | Path | None = None) -> Path:
    """Resolve frozen company evidence for a ticker without any network access."""
    if evidence:
        path = Path(evidence)
        if not path.exists():
            raise FileNotFoundError(f"evidence file not found: {path}")
        return path
    ticker = str(ticker or "").strip().upper()
    if not ticker:
        raise ValueError("ticker is required when --evidence is not supplied")
    lower = ticker.lower()
    candidates = [
        ROOT / "docs" / "audit" / f"m7_3_6_1_regression_{ticker}.json",
        ROOT / ".cache" / "reports" / "research" / f"{lower}.json",
        ROOT / ".cache" / "reports" / "research" / f"{ticker}.json",
        ROOT / ".cache" / "invest" / "analyze" / lower / "analysis.json",
    ]
    for path in candidates:
        if path.exists():
            return path
    # Prefix/name matching for suffixed cached artifacts (e.g. ADBE_72g.json, NFLX_72g2.json).
    report_dirs = [ROOT / ".cache" / "reports" / "research"]
    for directory in report_dirs:
        if not directory.exists():
            continue
        for path in sorted(directory.glob("*.json")):
            if path.stem.lower().split("_")[0] == lower:
                return path
    analyze_root = ROOT / ".cache" / "invest" / "analyze"
    if analyze_root.exists():
        for path in sorted(analyze_root.glob("*/analysis.json")):
            if path.parent.name.lower() == lower:
                return path
    raise FileNotFoundError(f"no frozen evidence found for ticker {ticker!r}; pass --evidence")


def load_evidence(ticker: str, evidence: str | Path | None = None) -> tuple[Path, dict, str]:
    path = resolve_evidence_path(ticker, evidence)
    raw = path.read_text(encoding="utf-8")
    return path, _unwrap(json.loads(raw)), _sha256(raw)


def _source_references(document: dict, *, evidence_ids: list[str] | None = None, urls: list[str] | None = None, limit: int = 12) -> list[dict]:
    """Compact source references from evidence records and explicit URLs."""
    wanted = {str(item) for item in (evidence_ids or []) if item}
    refs: list[dict] = []
    seen: set[str] = set()
    for record in document.get("evidence") or []:
        if not isinstance(record, dict):
            continue
        evidence_id = str(record.get("evidence_id") or "")
        if wanted and evidence_id not in wanted:
            continue
        key = evidence_id or str(record.get("source_url") or "")
        if not key or key in seen:
            continue
        seen.add(key)
        refs.append(
            {
                "evidence_id": evidence_id or None,
                "kind": record.get("kind"),
                "publisher": record.get("publisher"),
                "source_url": record.get("source_url"),
                "locator": record.get("locator"),
                "available_at": record.get("available_at"),
                "digest": record.get("digest"),
            }
        )
        if len(refs) >= limit:
            break
    for url in urls or []:
        if not url or url in seen:
            continue
        seen.add(url)
        refs.append({"evidence_id": None, "kind": "source_url", "publisher": None, "source_url": url, "locator": None, "available_at": None, "digest": None})
        if len(refs) >= limit:
            break
    return refs


def _check(checks: list[dict], name: str, status: str, detail: str) -> None:
    checks.append({"check": name, "status": status, "detail": detail})


def _validation(checks: list[dict]) -> dict:
    failures = [{"check": row["check"], "detail": row["detail"]} for row in checks if row["status"] == "fail"]
    warnings = [{"check": row["check"], "detail": row["detail"]} for row in checks if row["status"] == "warning"]
    status = "fail" if failures else ("warning" if warnings else "pass")
    return {"status": status, "checks": checks, "failures": failures, "warnings": warnings}


# ---------------------------------------------------------------------------
# Revalidation helpers (shared with valuation_eligibility / expected_return)
# ---------------------------------------------------------------------------


def revalidate_components(document: dict) -> dict:
    """Execute current production claim-bound and eligibility logic on a frozen document.

    Delegates to the shared production implementation in ``invest.analysis.revalidation`` so
    isolated revalidation and production never diverge.
    """
    from invest.analysis.revalidation import revalidate_components as _revalidate

    return _revalidate(document)


# ---------------------------------------------------------------------------
# Company component stages
# ---------------------------------------------------------------------------


def _required_actuals_check(actuals: dict) -> list[str]:
    keys = ("revenue", "operating_income", "cash_and_equivalents", "total_debt", "diluted_shares")
    return [key for key in keys if actuals.get(key) is None]


def stage_financials(document: dict) -> dict:
    fp = document.get("financial_package") or {}
    stage_mode = str(document.get("_dev_stage_mode") or "recompute").lower()
    inputs = fp.get("company_inputs") or {}
    actuals = inputs.get("actuals") or {}
    history = inputs.get("history") or []
    fdq = fp.get("financial_data_quality") or document.get("financial_data_quality") or {}
    claim_statuses = actuals.get("claim_statuses") or {}
    missing_required = _required_actuals_check(actuals)
    core = (
        "revenue",
        "operating_income",
        "net_income",
        "operating_cash_flow",
        "capex",
        "depreciation_amortization",
        "cash_and_equivalents",
        "total_debt",
        "diluted_shares",
    )
    normalized_actuals = {key: actuals.get(key) for key in core if key in actuals}
    periods = [{"period_end": row.get("period_end"), "revenue": (row.get("metrics") or {}).get("revenue"), "metric_count": len(row.get("metrics") or {})} for row in history if isinstance(row, dict)]
    unresolved_claims = sorted(key for key, status in claim_statuses.items() if str(status) in {"missing_unresolved", "missing_immaterial"})
    outputs = {
        "reporting_currency": fp.get("reporting_currency"),
        "valuation_currency": (document.get("profile") or {}).get("valuation_currency"),
        "scale": "millions",
        "normalized_actuals": normalized_actuals,
        "history_periods": periods,
        "claim_status_buckets": _counter_dict(claim_statuses.values()),
        "unresolved_claims": unresolved_claims,
        "missing_required_actuals": missing_required,
        "reconciliation": {
            "annual_filing": fdq.get("annual_filing"),
            "interim_reconciliation": {
                "available": (fdq.get("interim_reconciliation") or {}).get("available"),
                "source": (fdq.get("interim_reconciliation") or {}).get("source"),
            },
            "annual_reconciliation_warning_count": len(fdq.get("annual_reconciliation_warning_messages") or fdq.get("annual_reconciliation") or []),
            "history_cagr": fdq.get("history_cagr"),
        },
    }
    if stage_mode != "inspect" and fp:
        from invest.analysis.statement_components import assess_statement_components

        components = assess_statement_components(copy.deepcopy(fp))
        outputs["statement_components"] = components
        outputs["completeness_status"] = components["completeness"].get("status")
        outputs["recomputation"] = {
            "executed": True,
            "function": "invest.analysis.statement_components.assess_statement_components",
            "completeness": components["completeness"].get("status"),
            "reconciliation": components["reconciliation"].get("status"),
            "missing_priority_claims": components.get("missing_priority_claims"),
        }
    else:
        outputs["recomputation"] = {"executed": False, "mode": "inspect"}
    checks: list[dict] = []
    _check(checks, "required_actuals", "pass" if not missing_required else "fail", "all required actuals present" if not missing_required else f"missing: {', '.join(missing_required)}")
    _check(checks, "annual_filing", "pass" if fdq.get("annual_filing") else "warning", f"annual filing form={((fdq.get('annual_filing') or {}).get('form'))}")
    _check(checks, "history_periods", "pass" if len(history) >= 2 else "warning", f"{len(history)} historical periods surfaced")
    _check(checks, "fx_translation", "pass" if (fp.get("fx_translation") or {}).get("status") == "verified" else "warning", f"fx_translation.status={(fp.get('fx_translation') or {}).get('status')}")
    _check(
        checks,
        "required_claim_statuses",
        "pass" if all(str(claim_statuses.get(key) or "") not in {"missing_unresolved", "missing_immaterial"} for key in ("cash_and_equivalents", "total_debt")) else "fail",
        f"claim statuses={ {key: claim_statuses.get(key) for key in ('cash_and_equivalents', 'total_debt')} }",
    )
    urls = []
    annual = fdq.get("annual_filing") or {}
    for key in ("source_url", "url"):
        if isinstance(annual.get(key), str):
            urls.append(annual[key])
    evidence_ids = [e.get("evidence_id") for e in (document.get("evidence") or []) if isinstance(e, dict) and e.get("kind") in {"filing_fact", "filing_excerpt"}]
    return {
        "inputs": {
            "periods": len(history),
            "actual_fields": len(actuals),
            "claim_status_count": len(claim_statuses),
            "annual_filing_form": annual.get("form"),
        },
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, evidence_ids=evidence_ids, urls=urls, limit=8),
    }


def stage_debt(document: dict) -> dict:
    from invest.analysis.financials import _INLINE_XBRL_ACCOUNTING_KEYS, _apply_inline_xbrl_summary
    from invest.analysis.statement_components import reconstruct_debt

    fp = document.get("financial_package") or {}
    inputs = fp.get("company_inputs") or {}
    actuals = inputs.get("actuals") or {}
    stage_mode = str(document.get("_dev_stage_mode") or "recompute").lower()
    if stage_mode == "inspect":
        return {
            "inputs": {"actual_fields": len(actuals), "mode": "inspect"},
            "outputs": {
                "frozen_debt": {key: actuals.get(key) for key in ("total_debt", "short_term_borrowings", "long_term_debt_total", "lease_liabilities")},
                "recomputation": {"executed": False, "mode": "inspect"},
            },
            "validation": _validation([{"check": "inspection_only", "status": "warning", "detail": "INSPECT mode returns frozen debt fields without recomputation"}]),
            "source_references": [],
        }
    inline = fp.get("inline_xbrl") or {}
    anchor = inline.get("anchor_period_end")
    accounting: dict[str, float] = {}
    conflicts: list[str] = []
    selected: list[dict] = []
    debt_facts: list[tuple[str, float]] = []
    for record in fp.get("xbrl_evidence") or []:
        if not isinstance(record, dict):
            continue
        meta = record.get("metadata") or {}
        metric = meta.get("metric")
        if metric not in _INLINE_XBRL_ACCOUNTING_KEYS or not meta.get("numeric_use_allowed"):
            continue
        value = _num(meta.get("value_m"))
        if value is None:
            continue
        if anchor and meta.get("period_end") and str(meta.get("period_end")) != str(anchor) and meta.get("period_start") is None:
            # Instant debt facts must anchor to the same period; flow facts may vary.
            continue
        if metric in accounting and abs(accounting[metric] - value) > max(1e-6, 1e-6 * abs(value)):
            conflicts.append(f"{metric}:{accounting[metric]}!={value}")
        accounting[metric] = value
        selected.append(record)
        if "debt" in str(metric) or "borrow" in str(metric):
            debt_facts.append((metric, value))
    actuals_copy = copy.deepcopy(actuals)
    annual_filing = {
        "form": inline.get("form"),
        "filing_date": inline.get("filing_date"),
        "accession": inline.get("accession"),
        "anchor_period_end": anchor,
        "source_url": inline.get("source_url"),
    }
    if fp.get("xbrl_evidence") or inline.get("available"):
        for key in (
            "total_debt",
            "short_term_borrowings",
            "short_term_securitization_borrowings",
            "long_term_debt_noncurrent",
            "long_term_debt_current",
            "long_term_debt_total",
            "total_debt_components",
            "_inline_debt_derived",
            "_inline_xbrl_summary",
        ):
            actuals_copy.pop(key, None)
        summary = {"accounting": accounting, "anchor_period_end": anchor}
        issues = _apply_inline_xbrl_summary(actuals_copy, summary, annual_filing)
    else:
        issues = []
    has_inline = bool(fp.get("xbrl_evidence") or inline.get("available"))
    recomputed = _num(actuals_copy.get("total_debt"))
    frozen_total = _num(actuals.get("total_debt"))
    components = actuals_copy.get("total_debt_components") or {}
    outputs = {
        "inline_xbrl": {
            "available": bool(inline.get("available")),
            "attempted": bool(inline.get("attempted")),
            "form": inline.get("form"),
            "accession": inline.get("accession"),
            "anchor_period_end": anchor,
            "source_url": inline.get("source_url"),
            "accounting_keys_surfaced": sorted(accounting),
            "debt_facts": [{"metric": metric, "value_m": value} for metric, value in debt_facts],
        },
        "recomputed": {
            "total_debt_m": recomputed,
            "total_debt_components": components,
            "short_term_borrowings_m": _num(actuals_copy.get("short_term_borrowings")),
            "short_term_securitization_borrowings_m": _num(actuals_copy.get("short_term_securitization_borrowings")),
            "long_term_debt_noncurrent_m": _num(actuals_copy.get("long_term_debt_noncurrent")),
            "claim_status_total_debt": (actuals_copy.get("claim_statuses") or {}).get("total_debt"),
        },
        "frozen_observation": {"total_debt_m": frozen_total, "total_debt_components": actuals.get("total_debt_components")},
        "matches_frozen": bool(recomputed is not None and frozen_total is not None and abs(recomputed - frozen_total) <= max(1e-6, abs(frozen_total) * 1e-9)),
        "conflicts": conflicts,
        "issues": issues,
        "debt_components": reconstruct_debt(actuals_copy, actuals.get("claim_statuses") or {}),
        "recomputation": {"executed": True, "function": "invest.analysis.statement_components.reconstruct_debt" + (" + invest.analysis.financials._apply_inline_xbrl_summary" if has_inline else "")},
    }
    checks: list[dict] = []
    if has_inline:
        _check(checks, "inline_xbrl_available", "pass" if inline.get("available") else "fail", f"inline_xbrl.available={inline.get('available')} attempted={inline.get('attempted')}")
        _check(checks, "debt_components_found", "pass" if len(debt_facts) >= 1 else "warning", f"{len(debt_facts)} debt/borrowing facts in frozen XBRL evidence")
    else:
        _check(checks, "inline_xbrl_available", "not_applicable", "package uses direct financial_package actuals (no legacy inline_xbrl evidence block)")
    _check(checks, "total_debt_recomputed", "pass" if recomputed is not None and recomputed > 0 else "fail", f"recomputed total_debt={recomputed}")
    _check(checks, "matches_frozen_observation", "pass" if outputs["matches_frozen"] else "warning", f"recomputed={recomputed} frozen={frozen_total}")
    _check(checks, "xbrl_conflicts", "pass" if not conflicts else "fail", "no conflicting anchor-period facts" if not conflicts else "; ".join(conflicts))
    _check(checks, "derivation_issues", "pass" if not issues else "warning", "no inline-xbrl accounting issues" if not issues else "; ".join(str(item) for item in issues))
    evidence_ids = [r.get("evidence_id") for r in selected if "debt" in str((r.get("metadata") or {}).get("metric")) or "borrow" in str((r.get("metadata") or {}).get("metric"))]
    urls = [inline.get("source_url")] if isinstance(inline.get("source_url"), str) else []
    return {
        "inputs": {
            "xbrl_evidence_records": len(fp.get("xbrl_evidence") or []),
            "anchor_period_end": anchor,
            "frozen_total_debt_present": frozen_total is not None,
        },
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, evidence_ids=evidence_ids, urls=urls, limit=8),
    }


def stage_cash_flow(document: dict) -> dict:
    from invest.analysis.statement_components import reconstruct_cash

    fp = document.get("financial_package") or {}
    inputs = fp.get("company_inputs") or {}
    actuals = inputs.get("actuals") or {}
    stage_mode = str(document.get("_dev_stage_mode") or "recompute").lower()
    statuses = actuals.get("claim_statuses") if isinstance(actuals.get("claim_statuses"), dict) else {}
    frozen_cash = {key: actuals.get(key) for key in ("cash_and_equivalents", "short_term_investments", "cash_and_investments")}
    if stage_mode == "inspect":
        return {
            "inputs": {"actual_fields": len(actuals), "mode": "inspect"},
            "outputs": {"frozen_cash": frozen_cash, "recomputation": {"executed": False, "mode": "inspect"}},
            "validation": _validation([{"check": "inspection_only", "status": "warning", "detail": "INSPECT mode returns frozen cash fields without recomputation"}]),
            "source_references": [],
        }
    cash = reconstruct_cash(actuals, statuses)
    operating = _num(actuals.get("operating_cash_flow"))
    capex = _num(actuals.get("capex"))
    investing = _num(actuals.get("investing_cash_flow"))
    financing = _num(actuals.get("financing_cash_flow"))
    cash_flow_reconciliation = None
    if operating is not None and investing is not None and financing is not None:
        free_cash_flow = operating - abs(capex or 0.0)
        cash_flow_reconciliation = {
            "operating_cash_flow_m": operating,
            "investing_cash_flow_m": investing,
            "financing_cash_flow_m": financing,
            "net_change_from_reported_flows_m": operating + investing + financing,
            "free_cash_flow_m": free_cash_flow,
        }
    outputs = {
        "cash": cash,
        "cash_flow_components": cash_flow_reconciliation,
        "operating_cash_flow_m": operating,
        "capex_m": capex,
        "free_cash_flow_m": (operating - abs(capex)) if operating is not None and capex is not None else None,
        "recomputed": True,
        "recomputation": {"executed": True, "function": "invest.analysis.statement_components.reconstruct_cash"},
    }
    checks: list[dict] = []
    _check(
        checks,
        "cash_claim_present",
        "pass" if cash["cash_and_equivalents"]["value_m"] is not None else "warning",
        f"cash={cash['cash_and_equivalents']['value_m']} state={cash['cash_and_equivalents']['state']}",
    )
    _check(
        checks,
        "short_term_investments_classified",
        "pass" if cash["short_term_investments"]["state"] != "missing_and_unresolved" else "warning",
        f"short_term_investments state={cash['short_term_investments']['state']}",
    )
    _check(
        checks,
        "cash_and_investments_derived",
        "pass" if cash["cash_and_investments"]["value_m"] is not None else "warning",
        f"cash_and_investments={cash['cash_and_investments']['value_m']} basis={cash['cash_and_investments'].get('basis')}",
    )
    return {
        "inputs": {"actual_fields": len(actuals), "claim_status_count": len(statuses), "mode": "recompute"},
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": [],
    }


def _recovered_document(document: dict) -> dict:
    from invest.analysis.financial_reconciliation import recover_frozen_financial_evidence

    corrected, _recovery = recover_frozen_financial_evidence(document, cache_root=".cache/invest/analyze")
    return corrected


def stage_financial_reconciliation(document: dict) -> dict:
    from invest.analysis.financial_reconciliation import reconcile_financial_statements

    stage_mode = str(document.get("_dev_stage_mode") or "recompute").lower()
    if stage_mode == "inspect":
        return {
            "inputs": {"mode": "inspect"},
            "outputs": {
                "frozen_liability_reconciliation": (document.get("financial_package") or {}).get("company_inputs", {}).get("actuals", {}).get("liability_reconciliation_basis"),
                "recomputation": {"executed": False},
            },
            "validation": _validation([{"check": "inspection_only", "status": "warning", "detail": "INSPECT returns frozen liability basis without recomputation"}]),
            "source_references": [],
        }
    recovered = _recovered_document(document)
    fp = recovered.get("financial_package") or {}
    inputs = fp.get("company_inputs") or {}
    actuals = inputs.get("reconciliation_actuals") if isinstance(inputs.get("reconciliation_actuals"), dict) else (inputs.get("actuals") or {})
    result = reconcile_financial_statements(actuals, package=fp)
    checks = []
    checks.append(
        {
            "check": "balance_sheet_reconciliation_grade",
            "status": "pass" if result["balance_sheet_grade"] in {"A", "B", "C"} else "warning",
            "detail": f"grade={result['balance_sheet_grade']} basis={(result.get('liability_reconciliation') or {}).get('basis')}",
        }
    )
    checks.append(
        {
            "check": "no_material_balance_sheet_differences",
            "status": "pass" if not result.get("material_differences") else "fail",
            "detail": f"{len(result.get('material_differences') or [])} material balance-sheet differences",
        }
    )
    return {
        "inputs": {"actual_fields": len(actuals), "mode": "recompute"},
        "outputs": {
            "balance_sheet_grade": result["balance_sheet_grade"],
            "liability_reconciliation": result.get("liability_reconciliation"),
            "checks": result.get("checks"),
            "material_differences": result.get("material_differences"),
            "other_material_differences": result.get("other_material_differences"),
            "independent_reconciliation_ready": result.get("independent_reconciliation_ready"),
            "recomputation": {"executed": True, "function": "invest.analysis.financial_reconciliation.reconcile_financial_statements"},
        },
        "validation": _validation(checks),
        "source_references": [],
    }


def stage_capital_claims(document: dict) -> dict:
    from invest.analysis.financial_reconciliation import assess_capital_claims

    stage_mode = str(document.get("_dev_stage_mode") or "recompute").lower()
    if stage_mode == "inspect":
        return {
            "inputs": {"mode": "inspect"},
            "outputs": {"claims": (document.get("financial_package") or {}).get("completeness", {}).get("capital_claims"), "recomputation": {"executed": False}},
            "validation": _validation([{"check": "inspection_only", "status": "warning", "detail": "INSPECT returns frozen claims without recomputation"}]),
            "source_references": [],
        }
    recovered = _recovered_document(document)
    claims = assess_capital_claims(recovered, valuation=recovered.get("valuation"))
    checks = [
        {"check": "priority_claims_resolved", "status": "pass" if not claims.get("unresolved_priority_claims") else "warning", "detail": f"unresolved={claims.get('unresolved_priority_claims')}"},
        {
            "check": "financial_debt_not_total_liabilities",
            "status": "pass" if claims.get("claims", {}).get("financial_debt", {}).get("status") != "missing_and_unresolved" else "warning",
            "detail": f"status={claims.get('claims', {}).get('financial_debt', {}).get('status')}",
        },
    ]
    return {
        "inputs": {"mode": "recompute"},
        "outputs": {
            "business_model": claims.get("business_model"),
            "claims": claims.get("claims"),
            "unresolved_priority_claims": claims.get("unresolved_priority_claims"),
            "equity_bridge": claims.get("equity_bridge"),
            "materiality": claims.get("materiality"),
            "recomputation": {"executed": True, "function": "invest.analysis.financial_reconciliation.assess_capital_claims"},
        },
        "validation": _validation(checks),
        "source_references": [],
    }


def stage_equity_bridge(document: dict) -> dict:
    claims = stage_capital_claims(document)
    if claims["outputs"].get("recomputation", {}).get("executed") is False:
        return claims
    outputs = claims["outputs"]
    bridge = outputs.get("equity_bridge") or {}
    validation = _validation(
        [
            {"check": "equity_bridge_ready", "status": "pass" if bridge.get("ready") else "warning", "detail": f"missing={bridge.get('missing_claims')}"},
            {"check": "double_count_controls", "status": "pass" if all((bridge.get("double_count_controls") or {}).values()) else "warning", "detail": str(bridge.get("double_count_controls"))},
        ]
    )
    return {
        "inputs": claims["inputs"],
        "outputs": {
            "equity_bridge": bridge,
            "materiality": outputs.get("materiality"),
            "recomputation": {"executed": True, "function": "invest.analysis.financial_reconciliation.assess_capital_claims equity_bridge"},
        },
        "validation": validation,
        "source_references": [],
    }


def stage_reit_financials(document: dict) -> dict:
    from invest.analysis.specialized_financials import extract_reit_ffo_affo

    recovered = _recovered_document(document)
    fp = recovered.get("financial_package") or {}
    ready = (fp.get("specialized_financials") or {}).get("reit_ffo_affo")
    if not ready:
        # Recompute from frozen filing evidence if recovery cache is absent.
        from invest.analysis.financial_reconciliation import _find_filing_body, _plain_document_text

        filing = (fp.get("company_inputs") or {}).get("annual_filing") or {}
        body = _find_filing_body(Path(".cache/invest/analyze"), str(filing.get("accession") or ""), str(filing.get("primary_document") or ""), filing.get("source_url"))
        if body is None:
            body = _find_filing_body(Path(".cache/invest/esef"), str(filing.get("accession") or ""), str(filing.get("primary_document") or ""), filing.get("source_url"))
        ready = extract_reit_ffo_affo(_plain_document_text(body)) if body else {"found": False}
    return {
        "inputs": {"mode": "recompute"},
        "outputs": {"reit_ffo_affo": ready, "recomputation": {"executed": True, "function": "invest.analysis.specialized_financials.extract_reit_ffo_affo"}},
        "validation": _validation(
            [
                {
                    "check": "ffo_affo_extracted",
                    "status": "pass" if ready.get("found") else "warning",
                    "detail": f"ffo={ready.get('ffo_available_to_common_m')} affo={ready.get('affo_available_to_common_m')}",
                },
                {
                    "check": "ffo_reconciliation",
                    "status": "pass" if (ready.get("ffo_reconciliation") or {}).get("status") in {"reconciled", "disclosed_only"} else "warning",
                    "detail": str((ready.get("ffo_reconciliation") or {}).get("status")),
                },
            ]
        ),
        "source_references": [],
    }


def stage_geography(document: dict) -> dict:
    from invest.analysis.geopolitical import _canonical_geography_loose, investigate_geopolitical_exposure
    from invest.analysis.orchestrator import _inline_geography_rows, _select_inline_group

    fp = document.get("financial_package") or {}
    actuals = (fp.get("company_inputs") or {}).get("actuals") or {}
    rows = _inline_geography_rows(fp)
    selected = _select_inline_group(fp.get("geography_revenue") or [], "geography")
    reconciliation = ((selected or {}).get("group") or {}).get("reconciliation") or {}
    consolidated_revenue = _num(actuals.get("revenue")) or _num(((selected or {}).get("group") or {}).get("consolidated_revenue_m"))
    canonical: dict[str, float] = {}
    normalized_rows = []
    for row in rows:
        raw_name = str(row.get("name") or row.get("geography") or "")
        canonical_name = _canonical_geography_loose(raw_name) or raw_name or "unknown"
        revenue = _num(row.get("revenue"))
        if revenue is None:
            continue
        canonical[canonical_name] = canonical.get(canonical_name, 0.0) + revenue
        normalized_rows.append({**row, "canonical_geography": canonical_name})
    total_disclosed = sum(_num(row.get("revenue")) or 0.0 for row in rows)
    coverage_fraction = (total_disclosed / consolidated_revenue) if consolidated_revenue else None
    segments_payload = {
        "segments": [
            {
                "name": row.get("name"),
                "revenue": row.get("revenue"),
                "period": row.get("period"),
                "evidence_ids": row.get("evidence_ids") or [],
                "source_url": row.get("source_url"),
            }
            for row in rows
        ],
        "revenue": consolidated_revenue,
        "consolidated_revenue": consolidated_revenue,
        "currency": fp.get("reporting_currency"),
    }
    geopolitical = investigate_geopolitical_exposure(
        identity=document.get("identity") or {},
        classification={"archetype": (document.get("profile") or {}).get("archetype")},
        segments=segments_payload,
        evidence=document.get("evidence") or [],
        conditions=document.get("conditions_report") or {},
        as_of=document.get("as_of"),
    )
    outputs = {
        "reconciled": reconciliation.get("status") == "reconciled",
        "reconciliation": reconciliation,
        "consolidated_revenue_m": consolidated_revenue,
        "reporting_currency": fp.get("reporting_currency"),
        "period": (rows[0].get("period") if rows else None),
        "row_count": len(normalized_rows),
        "disclosed_revenue_m": total_disclosed,
        "coverage_fraction": round(coverage_fraction, 6) if coverage_fraction is not None else None,
        "undisclosed_remainder_fraction": round(1.0 - coverage_fraction, 6) if coverage_fraction is not None else None,
        "rows": normalized_rows,
        "canonical_geographies": {str(key): round(value, 4) for key, value in sorted(canonical.items(), key=lambda item: str(item[0]))},
        "geopolitical_assessment": {
            "available": geopolitical.get("available"),
            "coverage": geopolitical.get("coverage"),
            "jurisdiction_count": len(geopolitical.get("jurisdictions") or []),
            "jurisdictions": [
                {"geography": row.get("geography"), "canonical_geography": row.get("canonical_geography"), "share": row.get("share")} for row in (geopolitical.get("jurisdictions") or [])
            ],
            "exposure_count": len(geopolitical.get("exposures") or []),
            "refusals": geopolitical.get("refusals"),
            "limitations": geopolitical.get("limitations"),
        },
    }
    checks: list[dict] = []
    _check(checks, "geography_rows_surfaced", "pass" if rows else "fail", f"{len(rows)} geography rows from frozen inline XBRL")
    _check(checks, "geography_split_reconciled", "pass" if reconciliation.get("status") == "reconciled" else "fail" if rows else "warning", f"reconciliation.status={reconciliation.get('status')}")
    if coverage_fraction is not None:
        status = "pass" if coverage_fraction >= 0.999 else ("warning" if coverage_fraction > 0 else "fail")
        _check(checks, "consolidated_revenue_covered", status, f"disclosed coverage={coverage_fraction:.2%}; remainder is refused, not assumed zero")
    else:
        _check(checks, "consolidated_revenue_covered", "warning", "consolidated revenue unavailable; coverage fraction not computed")
    source_urls = []
    for row in rows[:3]:
        if isinstance(row.get("source_url"), str):
            source_urls.append(row["source_url"])
    if selected and isinstance((selected.get("group") or {}).get("source_url"), str):
        source_urls.append(selected["group"]["source_url"])
    return {
        "inputs": {
            "geography_groups": len(fp.get("geography_revenue") or []),
            "selected_members": len(rows),
            "consolidated_revenue_m": consolidated_revenue,
            "reporting_currency": fp.get("reporting_currency"),
        },
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, urls=source_urls, limit=6),
    }


def stage_segments(document: dict) -> dict:
    from invest.analysis.orchestrator import _inline_segment_financials

    fp = document.get("financial_package") or {}
    inline_segments = _inline_segment_financials(fp)
    raw_rows = fp.get("segment_financials") or []
    group_summaries = []
    for row in raw_rows:
        if not isinstance(row, dict):
            continue
        group_summaries.append(
            {
                "axis": row.get("axis"),
                "concept": row.get("concept"),
                "period_end": row.get("period_end") or (row.get("period") or {}).get("end"),
                "currency": row.get("currency"),
                "member_count": len(row.get("members") or []),
                "members": [{"name": member.get("member_name") or member.get("member"), "value_m": _num(member.get("value_m"))} for member in (row.get("members") or [])],
                "sum_leaf_members_m": _num(row.get("sum_leaf_members_m")),
                "sum_presented_members_m": _num(row.get("sum_presented_members_m")),
                "consolidated_revenue_m": _num(row.get("consolidated_revenue_m")),
                "reconciliation": row.get("reconciliation"),
                "source_url": row.get("source_url"),
                "available_at": row.get("available_at"),
            }
        )
    outputs = {
        "inline_segment_financials": inline_segments,
        "inline_segment_names": sorted(inline_segments) if isinstance(inline_segments, dict) else [],
        "frozen_segment_groups": group_summaries,
        "frozen_group_count": len(group_summaries),
    }
    checks: list[dict] = []
    reconciled_groups = [group for group in group_summaries if (group.get("reconciliation") or {}).get("status") == "reconciled"]
    _check(
        checks, "segment_evidence_surfaced", "pass" if inline_segments or group_summaries else "fail", f"{len(inline_segments or {})} normalized inline segments, {len(group_summaries)} frozen groups"
    )
    if group_summaries:
        _check(
            checks,
            "segment_group_reconciled",
            "pass" if reconciled_groups else "warning",
            f"{len(reconciled_groups)}/{len(group_summaries)} groups reconciled to consolidated revenue; unreconciled members are not used for revenue weights",
        )
    else:
        _check(checks, "segment_group_reconciled", "warning", "no segment rows in frozen evidence")
    urls = sorted({group["source_url"] for group in group_summaries if isinstance(group.get("source_url"), str)})
    return {
        "inputs": {
            "frozen_segment_rows": len(raw_rows),
            "axes": sorted({str(group.get("axis")) for group in group_summaries if group.get("axis")}),
            "reporting_currency": fp.get("reporting_currency"),
        },
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, urls=urls, limit=6),
    }


def stage_operating_kpis(document: dict) -> dict:
    from invest.analysis.operating_drivers import extract_operating_drivers
    from invest.analysis.orchestrator import _inline_segment_financials

    fp = document.get("financial_package") or {}
    segment_payload = _inline_segment_financials(fp) or (document.get("profile") or {}).get("segment_financials") or fp.get("segment_financials") or {}
    classification = {"archetype": (document.get("profile") or {}).get("archetype")}
    drivers = extract_operating_drivers(
        classification=classification,
        segment_financials=segment_payload,
        evidence=document.get("evidence") or [],
        as_of=document.get("as_of"),
        subject_id=_ticker_of(document),
    )
    inline = fp.get("inline_xbrl") or {}
    outputs = {
        "available": drivers.get("available"),
        "driver_count": drivers.get("driver_count"),
        "counts": drivers.get("counts"),
        "discovered_kinds": drivers.get("discovered_kinds"),
        "coverage": drivers.get("coverage"),
        "refusal_count": len(drivers.get("refusals") or []),
        "refusals": (drivers.get("refusals") or [])[:10],
        "limitations": drivers.get("limitations") or [],
        "drivers": (drivers.get("drivers") or [])[:12],
        "inline_kpi_observation_count": inline.get("kpi_observations"),
    }
    checks: list[dict] = []
    _check(checks, "operating_drivers_available", "pass" if drivers.get("available") else "warning", f"driver_count={drivers.get('driver_count')} kinds={drivers.get('discovered_kinds')}")
    if drivers.get("refusals"):
        _check(checks, "driver_refusals", "warning", f"{len(drivers.get('refusals') or [])} refused candidates (see outputs.refusals)")
    return {
        "inputs": {
            "evidence_records": len(document.get("evidence") or []),
            "segment_payload_keys": sorted(segment_payload) if isinstance(segment_payload, dict) else [],
            "as_of": document.get("as_of"),
            "reporting_currency": fp.get("reporting_currency"),
        },
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, evidence_ids=[eid for driver in (drivers.get("drivers") or [])[:8] for eid in (driver.get("evidence_ids") or [])], limit=8),
    }


def _build_guidance(document: dict) -> dict:
    from invest.analysis.guidance import build_structured_guidance

    fp = document.get("financial_package") or {}
    return build_structured_guidance(
        {"evidence": document.get("evidence") or [], "financial_package": fp},
        as_of=document.get("as_of"),
        currency=fp.get("reporting_currency") or (document.get("profile") or {}).get("valuation_currency"),
        subject_id=_ticker_of(document),
    )


def stage_guidance(document: dict) -> dict:
    fp = document.get("financial_package") or {}
    guidance = _build_guidance(document)
    commitments = guidance.get("commitments") or []
    forward = [row for row in commitments if str(row.get("status") or "") not in {"realised", "superseded"}]
    outputs = {
        "available": guidance.get("available"),
        "commitment_count": len(commitments),
        "forward_guidance_count": len(forward),
        "by_metric": guidance.get("by_metric"),
        "historical_accuracy": guidance.get("historical_accuracy"),
        "credibility": guidance.get("credibility"),
        "comparability": guidance.get("comparability"),
        "limitations": guidance.get("limitations") or [],
        "commitments": [
            {
                "commitment_id": row.get("commitment_id"),
                "metric": row.get("metric"),
                "period": row.get("period"),
                "low": row.get("low"),
                "high": row.get("high"),
                "midpoint": row.get("midpoint"),
                "unit": row.get("unit"),
                "currency": row.get("currency"),
                "basis": row.get("basis"),
                "role": row.get("role"),
                "evidence_ids": row.get("evidence_ids"),
                "source_excerpt": (row.get("source_excerpt") or "")[:240],
            }
            for row in commitments[:25]
        ],
    }
    checks: list[dict] = []
    _check(checks, "guidance_available", "pass" if guidance.get("available") else "warning", f"available={guidance.get('available')} commitments={len(commitments)}")
    _check(checks, "guidance_commitments_extracted", "pass" if commitments else "warning", f"{len(commitments)} structured commitments extracted; {len(forward)} forward")
    if guidance.get("limitations"):
        _check(checks, "guidance_limitations_disclosed", "warning", f"{len(guidance.get('limitations') or [])} limitation(s) disclosed; numeric-use limits honored")
    evidence_ids = [eid for row in commitments[:15] for eid in (row.get("evidence_ids") or [])]
    return {
        "inputs": {
            "evidence_records": len(document.get("evidence") or []),
            "as_of": document.get("as_of"),
            "currency": fp.get("reporting_currency"),
            "financial_package_present": bool(fp),
        },
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, evidence_ids=evidence_ids, limit=8),
    }


def stage_guidance_reconciliation(document: dict) -> dict:
    from invest.analysis.guidance import compare_guidance_to_forecast

    guidance = _build_guidance(document)
    forecast = document.get("forecast") or {}
    assumptions = forecast.get("assumptions") or []
    horizon = len((assumptions[0].get("values") if assumptions else []) or []) or document.get("horizon_years") or 5
    comparison = compare_guidance_to_forecast(
        guidance,
        assumptions,
        horizon=horizon,
        forecast_currency=(document.get("valuation") or {}).get("valuation_currency") or (document.get("profile") or {}).get("valuation_currency"),
    )
    summary = comparison.get("summary") or {}
    rows = comparison.get("rows") or []
    outputs = {
        "guidance_available": guidance.get("available"),
        "horizon_years": horizon,
        "summary": summary,
        "comparability": comparison.get("comparability"),
        "limitations": comparison.get("limitations") or [],
        "rows": rows[:30],
        "material_difference_rows": [row for row in rows if row.get("material")],
    }
    checks: list[dict] = []
    _check(checks, "guidance_available", "pass" if guidance.get("available") else "warning", f"guidance available={guidance.get('available')}")
    _check(
        checks,
        "comparison_computed",
        "pass" if rows or guidance.get("commitments") else "warning",
        f"{summary.get('total', 0)} guidance rows compared; agree={summary.get('agree', 0)} differ={summary.get('differ', 0)} incomparable={summary.get('incomparable', 0)}",
    )
    if summary.get("material_differences"):
        _check(checks, "material_differences", "warning", f"{summary.get('material_differences')} material guidance/forecast differences")
    _check(checks, "comparability_limitations", "warning" if comparison.get("limitations") or comparison.get("comparability") else "pass", f"comparability={comparison.get('comparability')!r}")
    evidence_ids = [eid for row in (guidance.get("commitments") or [])[:10] for eid in (row.get("evidence_ids") or [])]
    return {
        "inputs": {
            "guidance_commitments": len(guidance.get("commitments") or []),
            "forecast_assumptions": len(assumptions),
            "horizon_years": horizon,
            "forecast_currency": (document.get("valuation") or {}).get("valuation_currency"),
        },
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, evidence_ids=evidence_ids, limit=8),
    }


def stage_management_redflags(document: dict) -> dict:
    from invest.analysis.orchestrator import attach_redflags_to_analysis

    research = document.get("research") or {}
    management = research.get("management_and_governance") or {}
    management_summary = {
        "available": management.get("available"),
        "evidence_count": len(management.get("evidence") or management.get("claims") or []),
        "claims_count": len(management.get("claims") or []),
        "historical_indicators": management.get("historical_indicators"),
        "limitation": management.get("limitation"),
        "keys": sorted(management),
    }
    redflags = attach_redflags_to_analysis(copy.deepcopy(document))
    raw_findings = redflags.get("findings_dict") or redflags.get("findings") or []
    findings = [row.to_dict() if hasattr(row, "to_dict") else row for row in raw_findings]
    by_status: dict[str, int] = {}
    by_severity: dict[str, int] = {}
    for finding in findings:
        status = str(finding.get("status") or "unknown")
        severity = str(finding.get("severity") or "unknown")
        by_status[status] = by_status.get(status, 0) + 1
        by_severity[severity] = by_severity.get(severity, 0) + 1
    assessment = redflags.get("assessment") or {}
    coverage = redflags.get("coverage") or {}
    consequence = redflags.get("consequence") or {}
    outputs = {
        "management_evidence": management_summary,
        "red_flag_assessment": {
            "purchase_eligibility": assessment.get("purchase_eligibility"),
            "coverage_overall": coverage.get("overall"),
            "finding_count": len(findings),
            "by_status": by_status,
            "by_severity": by_severity,
            "critical_causes": consequence.get("critical_causes") or [],
            "manual_review_causes": consequence.get("manual_review_causes") or [],
            "reduced_confidence_causes": consequence.get("reduced_confidence_causes") or [],
            "top_findings": [
                {
                    "rule_id": row.get("rule_id"),
                    "status": row.get("status"),
                    "severity": row.get("severity"),
                    "summary": (row.get("summary") or "")[:240],
                }
                for row in findings[:15]
            ],
        },
    }
    checks: list[dict] = []
    _check(checks, "management_evidence_surfaced", "pass" if management else "warning", f"management evidence {'present' if management else 'absent'} in frozen research")
    _check(
        checks,
        "redflag_coverage",
        "pass" if coverage.get("overall") == "fully_assessed" else ("warning" if coverage.get("overall") else "fail"),
        f"coverage.overall={coverage.get('overall')!r} (missing coverage never implies health)",
    )
    _check(checks, "critical_red_flags", "fail" if consequence.get("critical_causes") else "pass", f"critical_causes={consequence.get('critical_causes') or []}")
    evidence_ids = [eid for row in findings[:10] for eid in (row.get("evidence_ids") or [])]
    return {
        "inputs": {
            "research_management_present": bool(management),
            "evidence_records": len(document.get("evidence") or []),
            "ticker": _ticker_of(document),
        },
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, evidence_ids=evidence_ids, limit=8),
    }


def stage_peers(document: dict) -> dict:
    from invest.portfolio.security_assessment import _peers_component

    peers = document.get("peers") or {}
    component = _peers_component({"peers": peers})
    peer_metrics = peers.get("peer_metrics") if isinstance(peers.get("peer_metrics"), dict) else {}
    metric_rows = [row for row in peer_metrics.values() if isinstance(row, dict) and row.get("included")]
    medians = {}
    for key in ("revenue_cagr", "operating_margin", "capex_pct_revenue", "ev_ebitda", "pe_ratio"):
        values = [_num(row.get(key)) for row in metric_rows]
        finite = [value for value in values if value is not None]
        medians[key] = float(median(finite)) if finite else None
    outputs = {
        "discovery_method": peers.get("discovery_method"),
        "candidate_count": peers.get("candidate_count"),
        "baskets": component.get("baskets"),
        "comparable_peers": component.get("comparable_peers"),
        "comparable_peer_tickers": component.get("comparable_peer_tickers"),
        "economic_financial_comparison_available": component.get("economic_financial_comparison_available"),
        "relative_valuation_adequate": component.get("relative_valuation_adequate"),
        "adequate_relative_valuation_baskets": component.get("adequate_relative_valuation_baskets"),
        "peer_metric_count": len(metric_rows),
        "peer_medians": medians,
        "peer_metric_tickers": sorted(peer_metrics)[:20],
    }
    checks: list[dict] = []
    _check(checks, "peer_research_surfaced", "pass" if peers else "fail", f"baskets={len(peers.get('baskets') or {})} peer_metrics={len(peer_metrics)}")
    _check(
        checks,
        "economic_financial_comparison_available",
        "pass" if component.get("economic_financial_comparison_available") else "warning",
        f"comparable_peers={component.get('comparable_peers')} (minimum 2 peers with financial observations for operating comparison)",
    )
    _check(
        checks,
        "relative_valuation_adequate",
        "pass" if component.get("relative_valuation_adequate") else "warning",
        f"adequate baskets={component.get('adequate_relative_valuation_baskets') or []}; minimum safeguard unchanged",
    )
    refs = []
    for basket in (peers.get("baskets") or {}).values():
        for row in (basket.get("peers") or [])[:2]:
            url = row.get("source_url")
            if isinstance(url, str):
                refs.append(url)
    return {
        "inputs": {
            "basket_names": sorted((peers.get("baskets") or {}).keys()),
            "peer_metric_rows": len(peer_metrics),
            "discovery_method": peers.get("discovery_method"),
        },
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, urls=refs, limit=8),
    }


def stage_news(document: dict) -> dict:
    from invest.analysis.news import assess_news_evidence

    research = document.get("research") or {}
    news_block = research.get("news_and_material_developments") or {}
    items = news_block.get("items") or []
    assessment = assess_news_evidence(
        items=items,
        identity=document.get("identity") or {},
        as_of=document.get("as_of"),
        primary_evidence=document.get("evidence") or [],
    )
    outputs = {
        "item_count": len(items),
        "summary": assessment.get("summary"),
        "event_count": len(assessment.get("events") or []),
        "events": [
            {
                "event_id": row.get("event_id"),
                "category": row.get("category"),
                "title": (row.get("title") or "")[:200],
                "verification_status": row.get("verification_status"),
                "material": row.get("material"),
            }
            for row in (assessment.get("events") or [])[:15]
        ],
        "material_events_ranked": (assessment.get("material_events_ranked") or [])[:10],
        "materiality_summary": assessment.get("materiality_summary"),
        "verification_attempt_count": len(assessment.get("verification_attempts") or []),
        "limitations": assessment.get("limitations") or [],
        "frozen_news_assessment_summary": (document.get("news_evidence_assessment") or {}).get("summary"),
    }
    checks: list[dict] = []
    _check(checks, "news_items_surfaced", "pass" if items else "warning", f"{len(items)} frozen news/development items")
    summary = assessment.get("summary") or {}
    if summary.get("conflicting"):
        _check(checks, "conflicting_sources", "fail", f"{summary.get('conflicting')} conflicting news events require review")
    if summary.get("unknown") or summary.get("single_source"):
        _check(checks, "unverified_news", "warning", f"unverified/single-source events: unknown={summary.get('unknown')} single_source={summary.get('single_source')}; qualitative-only limitation")
    _check(checks, "numeric_use_limitation", "pass", "news remains discovery/qualitative evidence only; no quantitative promotion")
    evidence_ids = [row.get("evidence_id") for row in items[:12] if row.get("evidence_id")]
    urls = [row.get("source_url") for row in items[:6] if isinstance(row.get("source_url"), str)]
    return {
        "inputs": {
            "research_news_items": len(items),
            "primary_evidence_records": len(document.get("evidence") or []),
            "as_of": document.get("as_of"),
        },
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, evidence_ids=evidence_ids, urls=urls, limit=8),
    }


def _validate_forecast(document: dict) -> dict:
    from invest.analysis.economic_validation import validate_economic_forecast

    fp = document.get("financial_package") or {}
    forecast = document.get("forecast") or {}
    assumptions = forecast.get("assumptions") or []
    horizon = len((assumptions[0].get("values") if assumptions else []) or []) or document.get("horizon_years") or 5
    result = validate_economic_forecast(
        profile=document.get("profile") or {},
        assumptions=assumptions,
        ai_validation=forecast.get("ai_validation") or {},
        history=(fp.get("company_inputs") or {}).get("history") or [],
        peers=document.get("peers") or {},
        evidence=document.get("evidence") or [],
        conditions=document.get("conditions_report") or {},
        dependencies=document.get("dependencies") or {},
        horizon=horizon,
    )
    frozen = forecast.get("economic_validation") or {}
    return {"validation": result, "frozen": frozen, "assumptions": assumptions, "horizon": horizon}


def stage_forecast(document: dict) -> dict:
    ctx = _validate_forecast(document)
    result = ctx["validation"]
    frozen = ctx["frozen"]
    outputs = {
        "horizon_years": ctx["horizon"],
        "assumption_count": len(ctx["assumptions"]),
        "assumption_metrics": sorted({str(row.get("metric")) for row in ctx["assumptions"] if isinstance(row, dict)}),
        "history_anchors": result.get("history_anchors"),
        "peer_medians": result.get("peer_medians"),
        "forecast_checks": result.get("forecast_checks"),
        "material_departures": result.get("material_departures"),
        "revisions": result.get("revisions"),
        "material_validation_failures": result.get("material_validation_failures"),
        "warnings": result.get("warnings"),
        "publication_status": result.get("publication_status"),
        "accepted_assumptions": len(result.get("accepted_assumptions") or []),
        "matches_frozen_checks": (result.get("forecast_checks") or []) == (frozen.get("forecast_checks") or []),
        "evidence_counts": {
            "guidance": result.get("guidance_evidence_count"),
            "capacity": result.get("capacity_evidence_count"),
            "pricing": result.get("pricing_evidence_count"),
            "competitive": result.get("competitive_evidence_count"),
            "dependency_coverage": result.get("dependency_coverage"),
        },
    }
    checks: list[dict] = []
    _check(checks, "forecast_assumptions_present", "pass" if ctx["assumptions"] else "fail", f"{len(ctx['assumptions'])} forecast assumptions")
    failures = result.get("material_validation_failures") or []
    _check(checks, "material_validation_failures", "fail" if failures else "pass", f"material validation failures={failures}" if failures else "no material validation failures")
    _check(
        checks,
        "forecast_checks_reproduced",
        "pass" if outputs["matches_frozen_checks"] else "warning",
        "recomputed forecast checks match frozen validation" if outputs["matches_frozen_checks"] else "recomputed checks differ from frozen observation",
    )
    if result.get("warnings"):
        _check(checks, "validation_warnings", "warning", f"{len(result.get('warnings') or [])} validation warning(s)")
    evidence_ids = [eid for row in ctx["assumptions"][:8] for eid in (row.get("evidence_ids") or [])]
    return {
        "inputs": {
            "assumptions": len(ctx["assumptions"]),
            "history_rows": len(((document.get("financial_package") or {}).get("company_inputs") or {}).get("history") or []),
            "horizon_years": ctx["horizon"],
            "peer_baskets": len((document.get("peers") or {}).get("baskets") or {}),
        },
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, evidence_ids=evidence_ids, limit=8),
    }


def stage_reinvestment_validation(document: dict) -> dict:
    ctx = _validate_forecast(document)
    result = ctx["validation"]
    assumptions = ctx["assumptions"]
    checks_out = [
        row
        for row in (result.get("forecast_checks") or [])
        if str(row.get("name")) in {"reinvestment_growth_consistency", "capex_pct_revenue_bounds"} or "reinvest" in str(row.get("name")) or "capex" in str(row.get("name"))
    ]
    failures = [item for item in (result.get("material_validation_failures") or []) if "capex" in str(item) or "reinvest" in str(item) or "depreciation" in str(item)]
    capex_assumptions = [row for row in assumptions if row.get("metric") in {"capex_pct_revenue", "dep_amort_pct_revenue"}]
    outputs = {
        "horizon_years": ctx["horizon"],
        "history_anchors": {
            key: (result.get("history_anchors") or {}).get(key)
            for key in ("revenue_cagr", "capex_pct_revenue_median", "operating_margin_avg", "da_pct_revenue_median")
            if (result.get("history_anchors") or {}).get(key) is not None
        },
        "reinvestment_checks": checks_out,
        "capex_assumptions": [
            {
                "assumption_id": row.get("assumption_id"),
                "metric": row.get("metric"),
                "values": row.get("values"),
                "unit": row.get("unit"),
                "evidence_ids": row.get("evidence_ids"),
                "rationale": (row.get("rationale") or "")[:240],
            }
            for row in capex_assumptions
        ],
        "material_validation_failures": failures,
        "all_material_validation_failures": result.get("material_validation_failures") or [],
        "warnings": result.get("warnings") or [],
        "publication_status": result.get("publication_status"),
    }
    checks: list[dict] = []
    reinvest = next((row for row in checks_out if row.get("name") == "reinvestment_growth_consistency"), None)
    if reinvest:
        status = "pass" if reinvest.get("status") == "pass" else "fail"
        _check(
            checks,
            "reinvestment_growth_consistency",
            status,
            f"average_growth={reinvest.get('average_growth')} average_capex_pct_revenue={reinvest.get('average_capex_pct_revenue')} historical_capex_pct_revenue={reinvest.get('historical_capex_pct_revenue')}",
        )
    else:
        _check(checks, "reinvestment_growth_consistency", "warning", "reinvestment consistency check not surfaced by economic validation")
    _check(checks, "material_capex_departures", "fail" if failures else "pass", f"material validation failures={failures}" if failures else "no material reinvestment/capex departures")
    _check(checks, "capex_assumptions_present", "pass" if capex_assumptions else "warning", f"{len(capex_assumptions)} capex/depreciation assumptions")
    evidence_ids = [eid for row in capex_assumptions for eid in (row.get("evidence_ids") or [])]
    return {
        "inputs": {
            "assumptions": len(assumptions),
            "history_rows": len(((document.get("financial_package") or {}).get("company_inputs") or {}).get("history") or []),
            "horizon_years": ctx["horizon"],
        },
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, evidence_ids=evidence_ids, limit=8),
    }


def stage_valuation(document: dict) -> dict:
    from invest.cases.stock_valuation import GENERIC_SCENARIOS
    from invest.valuation.engine import value_company

    forecast = document.get("forecast") or {}
    profile = copy.deepcopy(document.get("profile") or {})
    cost_cap = copy.deepcopy(document.get("cost_of_capital") or {})
    assumptions = forecast.get("assumptions") or []
    evidence_by_id = {str(row.get("evidence_id")): row for row in (document.get("evidence") or []) if isinstance(row, dict) and row.get("evidence_id")}
    peer_metrics = document.get("peer_metrics_for_engine") or (document.get("peers") or {}).get("peer_metrics") or {}
    horizon = len((assumptions[0].get("values") if assumptions else []) or []) or document.get("horizon_years") or 5
    recomputed = value_company(
        profile,
        cost_cap,
        base_assumptions=assumptions,
        assumptions_fixture=forecast.get("assumptions_fixture") or {},
        valuation_assumptions_all={"scenarios": GENERIC_SCENARIOS},
        evidence_by_id=evidence_by_id,
        peer_metrics=peer_metrics,
        ai_validation=forecast.get("ai_validation") or {},
        horizon=horizon,
    )
    frozen = document.get("valuation") or {}
    frozen_ps = _num(frozen.get("base_value_per_share"))
    new_ps = _num(recomputed.get("base_value_per_share"))
    match = bool(new_ps is not None and frozen_ps is not None and abs(new_ps - frozen_ps) <= max(1e-6, abs(frozen_ps) * 1e-6))
    methods = [
        {
            "method": row.get("method") or row.get("template_id") or row.get("name"),
            "applicable": row.get("applicable"),
            "value_per_share": _num(row.get("value_per_share") or row.get("value")),
            "weight": _num(row.get("weight")),
            "reason": row.get("reason") or row.get("refusal_reason"),
        }
        for row in (recomputed.get("methods") or [])[:10]
    ]
    outputs = {
        "base_value_per_share_recomputed": new_ps,
        "base_value_per_share_frozen": frozen_ps,
        "matches_frozen": match,
        "valuation_status": recomputed.get("valuation_status"),
        "frozen_valuation_status": frozen.get("valuation_status"),
        "valuation_currency": recomputed.get("valuation_currency"),
        "base_equity_value": _num(recomputed.get("base_equity_value")),
        "shares": _num(recomputed.get("shares")),
        "methods": methods,
        "method_combination": recomputed.get("method_combination"),
        "refused": recomputed.get("refused"),
        "refusal_reason": recomputed.get("refusal_reason"),
        "valuation_reliability": recomputed.get("valuation_reliability"),
        "methodology_audit": recomputed.get("methodology_audit"),
    }
    checks: list[dict] = []
    _check(checks, "base_value_computed", "pass" if new_ps is not None else "fail", f"recomputed base_value_per_share={new_ps}")
    _check(checks, "matches_frozen_value", "pass" if match else "warning", f"recomputed={new_ps} frozen={frozen_ps}")
    _check(checks, "valuation_refused", "fail" if recomputed.get("refused") else "pass", f"refused={recomputed.get('refused')} reason={recomputed.get('refusal_reason')}")
    if recomputed.get("valuation_status"):
        _check(checks, "valuation_status_disclosed", "pass", f"valuation_status={recomputed.get('valuation_status')}")
    urls = []
    for key in ("risk_free_source", "erp_source"):
        value = cost_cap.get(key)
        if isinstance(value, str) and value.startswith("http"):
            urls.append(value)
    return {
        "inputs": {
            "assumptions": len(assumptions),
            "horizon_years": horizon,
            "valuation_currency": profile.get("valuation_currency"),
            "archetype": profile.get("archetype"),
            "cost_of_capital_keys": sorted(cost_cap),
            "evidence_by_id_count": len(evidence_by_id),
        },
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, evidence_ids=[eid for row in assumptions[:6] for eid in (row.get("evidence_ids") or [])], urls=urls, limit=8),
    }


def stage_valuation_eligibility(document: dict) -> dict:
    revalidation = revalidate_components(document)
    eligibility = revalidation["eligibility"]
    original = document.get("eligibility") or {}
    claim_validation = eligibility.get("claim_bounds_validation") or {}
    outputs = {
        "financial_inputs_compatibility": revalidation["compatibility"],
        "claims_bounds": {
            "unresolved_items": revalidation["claims_bounds"].get("unresolved_items"),
            "claim_bounds": revalidation["claims_bounds"].get("claim_bounds"),
            "asset_bounds": revalidation["claims_bounds"].get("asset_bounds"),
            "unbounded_items": revalidation["claims_bounds"].get("unbounded_items"),
            "peer_estimates": revalidation["claims_bounds"].get("peer_estimates"),
            "peer_estimate_sensitivity": revalidation["claims_bounds"].get("peer_estimate_sensitivity"),
            "total_claim_bound": revalidation["claims_bounds"].get("total_claim_bound"),
            "total_asset_bound": revalidation["claims_bounds"].get("total_asset_bound"),
            "base_equity_value": revalidation["claims_bounds"].get("base_equity_value"),
            "low_value_per_share": revalidation["claims_bounds"].get("low_value_per_share"),
            "high_value_per_share": revalidation["claims_bounds"].get("high_value_per_share"),
            "claim_bounds_material": revalidation["claims_bounds"].get("claim_bounds_material"),
            "materiality_assessed": revalidation["claims_bounds"].get("materiality_assessed"),
            "materiality_threshold": revalidation["claims_bounds"].get("materiality_threshold"),
            "materiality_basis": revalidation["claims_bounds"].get("materiality_basis"),
            "currency": revalidation["claims_bounds"].get("currency"),
            "unit": revalidation["claims_bounds"].get("unit"),
            "scale": revalidation["claims_bounds"].get("scale"),
            "method": revalidation["claims_bounds"].get("method"),
        },
        "claim_bounds_validation": claim_validation,
        "provenance": revalidation["provenance"],
        "eligibility": {
            "research_available": eligibility.get("research_available"),
            "financial_statements_reconciled": eligibility.get("financial_statements_reconciled"),
            "forecast_economically_supported": eligibility.get("forecast_economically_supported"),
            "valuation_available": eligibility.get("valuation_available"),
            "valuation_mathematically_computed": eligibility.get("valuation_mathematically_computed"),
            "valuation_financially_defensible": eligibility.get("valuation_financially_defensible"),
            "conditional_valuation": eligibility.get("conditional_valuation"),
            "bounded_claim_uncertainty": eligibility.get("bounded_claim_uncertainty"),
            "point_estimate_publishable": eligibility.get("point_estimate_publishable"),
            "diagnostic_value_available": eligibility.get("diagnostic_value_available"),
            "eligible_for_portfolio_risk_analysis": eligibility.get("eligible_for_portfolio_risk_analysis"),
            "eligible_for_valuation_driven_allocation": eligibility.get("eligible_for_valuation_driven_allocation"),
            "manual_review_required": eligibility.get("manual_review_required"),
            "flags": eligibility.get("flags"),
            "analytical_blockers": eligibility.get("analytical_blockers"),
            "basis": {
                key: (eligibility.get("basis") or {}).get(key)
                for key in (
                    "adequate_peer_basket",
                    "model_uncertainty",
                    "financial_data_quality",
                    "company_business_risk",
                    "material_ai_instability",
                    "primary_outside_stability_range",
                    "short_window_beta",
                    "high_adversarial_challenges",
                    "economic_validation_revisions",
                    "high_adversarial_challenge_ids",
                    "fx_ads_low_confidence",
                    "bridge_conditional",
                )
            },
        },
        "publication_decision": {
            "publishable": eligibility.get("point_estimate_publishable"),
            "blockers": revalidation["publication_blockers"],
        },
        "allocation_decision": {
            "eligible": eligibility.get("eligible_for_valuation_driven_allocation"),
            "blockers": revalidation["allocation_blockers"],
        },
        "original_record_comparison": {
            "original_point_estimate_publishable": original.get("point_estimate_publishable"),
            "original_conditional_valuation": original.get("conditional_valuation"),
            "original_flags": original.get("flags"),
            "recomputed_flags": eligibility.get("flags"),
            "publishable_became": bool(eligibility.get("point_estimate_publishable") and original.get("point_estimate_publishable") is not True),
        },
    }
    checks: list[dict] = []
    _check(
        checks,
        "financial_inputs_compatible",
        "pass" if revalidation["compatibility"]["compatible"] else "fail",
        "required frozen financial inputs present and compatible" if revalidation["compatibility"]["compatible"] else f"missing: {revalidation['compatibility']['missing_required_actuals']}",
    )
    _check(
        checks,
        "claims_bounded_validated",
        "pass" if claim_validation.get("valid") else ("warning" if claim_validation.get("blockers") else "pass"),
        f"bounded optional claims valid={claim_validation.get('valid')} blockers={claim_validation.get('blockers')}",
    )
    _check(checks, "eligibility_recomputed", "pass", "current production assess_eligibility executed on frozen evidence")
    if not eligibility.get("point_estimate_publishable"):
        _check(checks, "point_estimate_publication", "warning", f"not publishable; blockers={revalidation['publication_blockers']}")
    else:
        _check(checks, "point_estimate_publication", "pass", "point estimate publishable under current production eligibility")
    _check(
        checks,
        "allocation_safeguards",
        "pass" if not eligibility.get("eligible_for_valuation_driven_allocation") or not eligibility.get("manual_review_required") else "warning",
        f"allocation eligible={eligibility.get('eligible_for_valuation_driven_allocation')} manual_review={eligibility.get('manual_review_required')}",
    )
    fp = document.get("financial_package") or {}
    annual = (fp.get("financial_data_quality") or {}).get("annual_filing") or {}
    urls = [annual.get("source_url")] if isinstance(annual.get("source_url"), str) else []
    urls.extend(url for url in ((fp.get("fx_translation") or {}).get("source_url"), (fp.get("ads_ratio") or {}).get("source_url")) if isinstance(url, str))
    return {
        "inputs": {
            "ticker": _ticker_of(document),
            "evidence_count": len(document.get("evidence") or []),
            "original_eligibility_present": bool(original),
            "claims_unresolved_items": revalidation["claims_bounds"].get("unresolved_items"),
            "financial_compatibility": revalidation["compatibility"]["compatible"],
            "as_of": document.get("as_of"),
        },
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, evidence_ids=[e.get("evidence_id") for e in (document.get("evidence") or [])[:5] if isinstance(e, dict)], urls=urls, limit=8),
    }


def stage_expected_return(document: dict) -> dict:
    from invest.portfolio.expected_returns import bounded_expected_return, investment_return_scenarios, valuation_publication

    revalidation = revalidate_components(document)
    corrected = revalidation["corrected_document"]
    publication = valuation_publication(corrected)
    authoritative = investment_return_scenarios(corrected)
    bounded = bounded_expected_return(authoritative)
    diagnostic = None
    if publication["withheld"]:
        diag_scenarios = investment_return_scenarios(corrected, allow_diagnostic=True)
        diagnostic = {
            "diagnostic_only": True,
            "available": diag_scenarios.get("status") == "available",
            "status": diag_scenarios.get("status"),
            "refusal_reason": diag_scenarios.get("refusal_reason"),
            "expected_return_annual": diag_scenarios.get("expected_return_annual"),
            "downside_return_annual": diag_scenarios.get("downside_return_annual"),
            "upside_return_annual": diag_scenarios.get("upside_return_annual"),
            "canonical_return_basis": diag_scenarios.get("canonical_return_basis"),
            "valuation_status": diag_scenarios.get("valuation_status"),
            "note": "Diagnostic research calculation only; excluded from authoritative coverage and allocation.",
        }
    outputs = {
        "publication": publication,
        "scenario_status": authoritative.get("status"),
        "refusal_reason": authoritative.get("refusal_reason"),
        "valuation_status": authoritative.get("valuation_status"),
        "horizon_years": authoritative.get("horizon_years"),
        "expected_return_annual": authoritative.get("expected_return_annual"),
        "downside_return_annual": authoritative.get("downside_return_annual"),
        "upside_return_annual": authoritative.get("upside_return_annual"),
        "canonical_return_basis": authoritative.get("canonical_return_basis"),
        "confidence": authoritative.get("confidence"),
        "bounded_expected_return": bounded,
        "diagnostic_expected_return": diagnostic,
        "company_specific_return_calculable": bool(bounded.get("available") and bounded.get("company_specific")),
        "publication_blockers": revalidation["publication_blockers"],
        "allocation_blockers": revalidation["allocation_blockers"],
    }
    checks: list[dict] = []
    _check(
        checks,
        "publication_gate",
        "pass" if publication.get("publishable") else "warning",
        f"publishable={publication.get('publishable')} status={publication.get('status')} reason={publication.get('reason')}",
    )
    if bounded.get("available"):
        _check(checks, "authoritative_expected_return", "pass", f"expected_return={bounded.get('expected_return')} basis={bounded.get('canonical_return_basis')}")
    else:
        _check(checks, "authoritative_expected_return", "warning", f"refused: {authoritative.get('refusal_reason')}")
    if diagnostic is not None:
        _check(checks, "diagnostic_only_preserved", "pass", f"diagnostic available={diagnostic.get('available')} expected_return_annual={diagnostic.get('expected_return_annual')}")
    return {
        "inputs": {
            "ticker": _ticker_of(document),
            "publishable": publication.get("publishable"),
            "valuation_base_value_per_share_present": (document.get("valuation") or {}).get("base_value_per_share") is not None,
            "market_price_present": (document.get("market") or {}).get("price") is not None,
        },
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(
            document, urls=[u for u in [((document.get("financial_package") or {}).get("financial_data_quality") or {}).get("annual_filing", {}).get("source_url")] if isinstance(u, str)], limit=6
        ),
    }


def _counter_dict(values) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        key = str(value)
        counts[key] = counts.get(key, 0) + 1
    return counts


# ---------------------------------------------------------------------------
# Portfolio coverage component stage
# ---------------------------------------------------------------------------


def _coverage_report_path(report: str | Path | None = None) -> Path:
    if report:
        path = Path(report)
        if not path.exists():
            raise FileNotFoundError(f"portfolio report not found: {path}")
        return path
    for candidate in (
        ROOT / ".cache" / "rebuild" / "portfolio" / "m7_5_1_revalidated_report.json",
        DEFAULT_PORTFOLIO_REPORT,
    ):
        if candidate.exists():
            return candidate
    raise FileNotFoundError("no frozen integrated portfolio report found; pass --report or run the offline report build")


def stage_portfolio_coverage(document: dict | None = None, *, report_path: str | Path | None = None) -> dict:
    from invest.portfolio.coverage import coverage_report

    if document is not None and report_path is None:
        integrated = document
    else:
        path = _coverage_report_path(report_path)
        integrated = json.loads(path.read_text(encoding="utf-8"))
    research = integrated.get("research") or {}
    assessments = integrated.get("security_assessments") or []
    rows = research.get("per_issuer_coverage") or []
    total_nav = _num((integrated.get("summary") or {}).get("nav"))
    holdings = {}
    for row in rows:
        issuer_id = str(row.get("issuer_id"))
        value = _num(row.get("value_base")) or 0.0
        holdings[issuer_id] = {
            "issuer_id": issuer_id,
            "ticker": row.get("ticker"),
            "issuer_name": row.get("issuer_name"),
            "value_base": value,
            "market_value_base": value,
            "research_eligible": row.get("research_eligible"),
            "asset_class": "equity" if row.get("research_eligible") is True else "other",
            "symbol": row.get("ticker"),
            "name": row.get("issuer_name"),
        }
    available_cash = _num((integrated.get("summary") or {}).get("available_cash")) or 0.0
    base = {
        "holdings": holdings,
        "nav": total_nav,
        "current_weights": {key: (value / total_nav if total_nav else 0.0) for key, value in ((k, row["value_base"]) for k, row in holdings.items())},
        "cash_weight": (available_cash / total_nav) if total_nav else 0.0,
        "investable_asset_ids": [row["issuer_id"] for row in rows if row.get("research_eligible") is True],
        "investable_value": sum(row["value_base"] for row in rows if row.get("research_eligible") is True),
    }
    denominators_block = research.get("coverage_denominators") or {}
    denominators = {}
    for key, value in denominators_block.items():
        if isinstance(value, dict):
            if key == "relevant_asset_class_nav" and value.get("by_asset_class"):
                denominators[key] = value.get("by_asset_class")
            elif value.get("nav") is not None:
                denominators[key] = value.get("nav")
        elif key == "relevant_asset_class_nav" and isinstance(value, dict):
            denominators[key] = value
    denominators_input = {key: value for key, value in denominators.items() if value is not None and key != "definitions" and key != "reconciliation"}
    eligibility_block = integrated.get("eligibility") or {}
    permissions_by_issuer = eligibility_block.get("permissions") if isinstance(eligibility_block.get("permissions"), dict) else {}
    decisions = integrated.get("decisions") or {}
    redflags_meta = {
        "total_nav": total_nav,
        "research_eligible_nav": (denominators_block.get("research_eligible_nav") or {}).get("nav") if isinstance(denominators_block.get("research_eligible_nav"), dict) else None,
    }
    try:
        recomputed = coverage_report(
            assessments,
            base=base,
            permissions_by_issuer=permissions_by_issuer,
            decisions=decisions,
            eligible_nav=redflags_meta["research_eligible_nav"],
            denominators=denominators_input or None,
            positions=[],
            as_of=integrated.get("as_of"),
        )
    except Exception as exc:  # pragma: no cover - surfaced as structured validation failure
        return {
            "inputs": {"report_assessments": len(assessments), "report_issues": len(rows)},
            "outputs": {"error": f"{type(exc).__name__}: {exc}"},
            "validation": _validation([{"check": "coverage_recalculation", "status": "fail", "detail": f"{type(exc).__name__}: {exc}"}]),
            "source_references": [],
        }
    current_coverage = research.get("coverage_funnel") or {}
    recomputed_funnel = recomputed.get("coverage_funnel") or {}
    stage_counts_current = {name: (current_coverage.get("stages") or {}).get(name, {}).get("counts_by_status") for name in (recomputed_funnel.get("stages") or {})}
    stage_counts_new = {name: entry.get("counts_by_status") for name, entry in (recomputed_funnel.get("stages") or {}).items()}
    changed_stages = sorted(name for name in stage_counts_new if stage_counts_current.get(name) != stage_counts_new[name])
    root_causes = [
        {
            "category": row.get("category"),
            "issuers": row.get("issuers"),
            "nav_fraction": row.get("nav_fraction"),
            "nav_fraction_of_research_eligible_nav": row.get("nav_fraction_of_research_eligible_nav"),
        }
        for row in ((recomputed.get("missing_coverage_root_causes") or {}).get("primary") or [])
        if row.get("issuers")
    ]
    outputs = {
        "coverage_denominator_reconciliation": (recomputed.get("denominators") or {}).get("reconciliation") if isinstance(recomputed.get("denominators"), dict) else None,
        "denominator_navs": recomputed.get("denominator_navs"),
        "company_specific_expected_return": recomputed.get("company_specific_expected_return"),
        "baseline_or_missing_expected_return": recomputed.get("baseline_or_missing_expected_return"),
        "capability_readiness": recomputed.get("capability_readiness"),
        "coverage_funnel_stages": {name: entry for name, entry in (recomputed_funnel.get("stages") or {}).items()},
        "root_causes": root_causes,
        "per_issuer_count": len(recomputed.get("per_issuer_funnel") or []),
        "unresolved_holdings_count": len(recomputed.get("unresolved_holdings") or []),
        "changed_stage_counts_vs_report": changed_stages,
        "note": "Red-flag per-issuer payload is not stored in the frozen integrated report, so red-flag-dependent stages may read differently; denominators, research stages and root causes are recomputed from frozen assessments/base.",
    }
    checks: list[dict] = []
    checks_obj = (recomputed.get("denominators") or {}).get("reconciliation") if isinstance(recomputed.get("denominators"), dict) else {}
    _check(
        checks,
        "coverage_recomputed",
        "pass",
        f"{len(recomputed.get('per_issuer_funnel') or [])} per-issuer rows and {len(recomputed.get('denominator_navs') or {})} denominators recomputed by production coverage_report",
    )
    _check(checks, "denominator_reconciliation", "pass" if (checks_obj or {}).get("reconciles") else "warning", f"reconciles={(checks_obj or {}).get('reconciles')}")
    if changed_stages:
        _check(checks, "report_stage_differences", "warning", f"stage counts differ from frozen report for: {', '.join(changed_stages)}")
    else:
        _check(checks, "report_stage_differences", "pass", "recomputed stage counts match frozen integrated report")
    return {
        "inputs": {
            "report_assessments": len(assessments),
            "report_issues": len(rows),
            "total_nav": total_nav,
            "permissions_issuers": len(permissions_by_issuer),
            "denominators_surfaced": sorted(denominators_input),
        },
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": [
            {
                "evidence_id": None,
                "kind": "frozen_portfolio_report",
                "publisher": None,
                "source_url": str(_coverage_report_path(report_path) if report_path or document is None else "in_memory"),
                "locator": None,
                "available_at": integrated.get("as_of"),
                "digest": None,
            }
        ],
    }


STAGE_RUNNERS: dict[str, Callable[[dict], dict]] = {
    "financials": stage_financials,
    "debt": stage_debt,
    "cash_flow": stage_cash_flow,
    "financial_reconciliation": stage_financial_reconciliation,
    "capital_claims": stage_capital_claims,
    "equity_bridge": stage_equity_bridge,
    "reit_financials": stage_reit_financials,
    "geography": stage_geography,
    "segments": stage_segments,
    "operating_kpis": stage_operating_kpis,
    "guidance": stage_guidance,
    "guidance_reconciliation": stage_guidance_reconciliation,
    "management_redflags": stage_management_redflags,
    "peers": stage_peers,
    "news": stage_news,
    "forecast": stage_forecast,
    "reinvestment_validation": stage_reinvestment_validation,
    "valuation": stage_valuation,
    "valuation_eligibility": stage_valuation_eligibility,
    "expected_return": stage_expected_return,
}


def run_stage(
    stage: str,
    *,
    ticker: str | None = None,
    evidence: str | Path | None = None,
    report: str | Path | None = None,
    offline: bool = True,
    mode: str = "recompute",
) -> dict:
    """Execute one production component independently on frozen evidence.

    ``mode`` distinguishes INSPECT (frozen-only summary), VALIDATE (checks + recompute)
    and RECOMPUTE (re-execute the production calculation from frozen upstream evidence).
    """
    started = time.perf_counter()
    canonical = STAGE_ALIASES.get(str(stage or "").strip().lower())
    if canonical is None:
        raise ValueError(f"unknown stage {stage!r}; supported stages: {', '.join(STAGE_RUNNERS)}")
    if not offline:
        raise ValueError("run-stage is offline-only; external acquisition/AI calls are not supported")
    payload: dict[str, Any]
    if canonical == "portfolio_coverage":
        path = _coverage_report_path(report)
        raw = path.read_text(encoding="utf-8")
        integrated = json.loads(raw)
        payload = stage_portfolio_coverage(integrated, report_path=path)
        source = {
            "path": str(path),
            "sha256": _sha256(raw),
            "ticker": None,
            "mode": "integrated_portfolio_report",
            "as_of": integrated.get("as_of"),
            "kind": "portfolio_report",
        }
    else:
        if not ticker:
            raise ValueError("--ticker is required for company component stages")
        path, document, digest = load_evidence(ticker, evidence)
        stage_document = dict(document)
        stage_document["_dev_stage_mode"] = str(mode or "recompute").strip().lower()
        payload = STAGE_RUNNERS[canonical](stage_document)
        source = {
            "path": str(path),
            "sha256": digest,
            "ticker": _ticker_of(document) or ticker.upper(),
            "mode": document.get("mode"),
            "as_of": document.get("as_of"),
            "kind": "frozen_company_analysis",
        }
    elapsed = round(time.perf_counter() - started, 4)
    return {
        "schema": SCHEMA,
        "stage": canonical,
        "stage_requested": stage,
        "ticker": (source.get("ticker") or (ticker or "").upper() or None) if canonical != "portfolio_coverage" else None,
        "offline": bool(offline),
        "execution_mode": str(mode or "recompute").strip().lower(),
        "elapsed_seconds": elapsed,
        "api_calls": 0,
        "external_calls": 0,
        "ai_calls": 0,
        "ai_eur": 0.0,
        "ai_cost_eur": 0.0,
        "source": source,
        # Expose the required component contract at top level as well as through the runner.
        "inputs": payload.get("inputs") or {},
        "outputs": payload.get("outputs") or {},
        "validation": payload.get("validation") or {"status": "unknown", "checks": [], "failures": [], "warnings": []},
        "validation_failures": (payload.get("validation") or {}).get("failures") or [],
        "source_references": payload.get("source_references") or [],
    }
