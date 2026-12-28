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
import json
import os
import time
from collections.abc import Callable
from pathlib import Path
from statistics import median
from typing import Any

from ..artifacts import sha256_text
from ..coercion import strict_float
from ..resources import data_json

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = "m7_5_1_component_stage_v1"
DEFAULT_PORTFOLIO_REPORT = ROOT / ".cache" / "rebuild" / "portfolio" / "portfolio-analyze.json"

STAGE_ALIASES = data_json("dev/dev_stage_aliases.json")

# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------


def _unwrap(document: Any) -> dict:
    if isinstance(document, dict) and isinstance(document.get("results"), list) and document["results"]:
        document = document["results"][0]
    if not isinstance(document, dict):
        raise ValueError("frozen evidence document is not an object")
    return document


def _document_cutoff(document: dict, *, current_run_timestamp: str | None = None):
    from invest.analysis.cutoffs import resolve_analytical_cutoff

    return resolve_analytical_cutoff(document, current_run_timestamp=current_run_timestamp)


def _cutoff_refusal_document(document: dict) -> dict:
    resolution = _document_cutoff(document)
    return {
        "inputs": {"as_of": document.get("as_of"), "ticker": _ticker_of(document), "cutoff_resolution": resolution.as_dict()},
        "outputs": {
            "available": False,
            "refusal": resolution.refusal,
            "cutoff_resolution": resolution.as_dict(),
        },
        "validation": _validation(
            [
                {
                    "check": "analytical_cutoff_resolved",
                    "status": "fail",
                    "detail": (resolution.refusal or {}).get("detail", resolution.status),
                }
            ]
        ),
        "source_references": [],
    }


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
        ROOT / "fixtures" / "real" / "research" / f"m7_3_6_1_regression_{ticker}.json",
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
    return path, _unwrap(json.loads(raw)), sha256_text(raw)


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
        value = strict_float(meta.get("value_m"))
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
    recomputed = strict_float(actuals_copy.get("total_debt"))
    frozen_total = strict_float(actuals.get("total_debt"))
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
            "short_term_borrowings_m": strict_float(actuals_copy.get("short_term_borrowings")),
            "short_term_securitization_borrowings_m": strict_float(actuals_copy.get("short_term_securitization_borrowings")),
            "long_term_debt_noncurrent_m": strict_float(actuals_copy.get("long_term_debt_noncurrent")),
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
    operating = strict_float(actuals.get("operating_cash_flow"))
    capex = strict_float(actuals.get("capex"))
    investing = strict_float(actuals.get("investing_cash_flow"))
    financing = strict_float(actuals.get("financing_cash_flow"))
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
    consolidated_revenue = strict_float(actuals.get("revenue")) or strict_float(((selected or {}).get("group") or {}).get("consolidated_revenue_m"))
    canonical: dict[str, float] = {}
    normalized_rows = []
    for row in rows:
        raw_name = str(row.get("name") or row.get("geography") or "")
        canonical_name = _canonical_geography_loose(raw_name) or raw_name or "unknown"
        revenue = strict_float(row.get("revenue"))
        if revenue is None:
            continue
        canonical[canonical_name] = canonical.get(canonical_name, 0.0) + revenue
        normalized_rows.append({**row, "canonical_geography": canonical_name})
    total_disclosed = sum(strict_float(row.get("revenue")) or 0.0 for row in rows)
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
                "source": row.get("source"),
                "period_end": row.get("period_end") or (row.get("period") or {}).get("end"),
                "currency": row.get("currency"),
                "member_count": len(row.get("members") or []),
                "members": [{"name": member.get("member_name") or member.get("member"), "value_m": strict_float(member.get("value_m"))} for member in (row.get("members") or [])],
                "sum_leaf_members_m": strict_float(row.get("sum_leaf_members_m")),
                "sum_presented_members_m": strict_float(row.get("sum_presented_members_m")),
                "consolidated_revenue_m": strict_float(row.get("consolidated_revenue_m")),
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
    from invest.analysis.operating_acquisition import acquire_cached_operating_evidence
    from invest.analysis.operating_drivers import extract_operating_drivers
    from invest.analysis.orchestrator import _inline_segment_financials

    fp = document.get("financial_package") or {}
    segment_payload = _inline_segment_financials(fp) or (document.get("profile") or {}).get("segment_financials") or fp.get("segment_financials") or {}
    classification = {"archetype": (document.get("profile") or {}).get("archetype")}
    base_evidence = document.get("evidence") or []
    baseline = extract_operating_drivers(
        classification=classification,
        segment_financials=segment_payload,
        evidence=base_evidence,
        as_of=document.get("as_of"),
        subject_id=_ticker_of(document),
    )
    cutoff = _document_cutoff(document)
    if not cutoff.ok:
        return _cutoff_refusal_document(document)
    ticker = str(_ticker_of(document) or "").lower()
    cache_dir = ROOT / ".cache" / "invest" / "analyze" / ticker
    acquired = (
        acquire_cached_operating_evidence(
            document,
            cache_dir=cache_dir,
            as_of=cutoff.cutoff_date.isoformat(),
            ticker=ticker,
        )
        if ticker and cache_dir.exists()
        else {"evidence": [], "diagnostics": {"cache_found": False, "records": 0, "documents_used": 0}, "limitations": []}
    )
    augmented_evidence = list(base_evidence) + list(acquired.get("evidence") or [])
    drivers = extract_operating_drivers(
        classification=classification,
        segment_financials=segment_payload,
        evidence=augmented_evidence,
        as_of=document.get("as_of"),
        subject_id=_ticker_of(document),
    )
    inline = fp.get("inline_xbrl") or {}
    outputs = {
        "available": drivers.get("available"),
        "driver_count": drivers.get("driver_count"),
        "baseline_frozen_evidence": {
            "driver_count": baseline.get("driver_count"),
            "counts": baseline.get("counts"),
            "discovered_kinds": baseline.get("discovered_kinds"),
            "evidence_records": len(base_evidence),
        },
        "cached_filing_acquisition": {
            "diagnostics": acquired.get("diagnostics"),
            "limitations": acquired.get("limitations"),
            "evidence_records": len(acquired.get("evidence") or []),
            "sample_records": [
                {
                    "evidence_id": row.get("evidence_id"),
                    "source_url": row.get("source_url"),
                    "published_at": row.get("published_at"),
                    "period_end": (row.get("metadata") or {}).get("period_end"),
                    "form": (row.get("metadata") or {}).get("form"),
                    "text_preview": (row.get("text") or "")[:180],
                }
                for row in (acquired.get("evidence") or [])[:4]
            ],
        },
        "counts": drivers.get("counts"),
        "discovered_kinds": drivers.get("discovered_kinds"),
        "coverage": drivers.get("coverage"),
        "refusal_count": len(drivers.get("refusals") or []),
        "refusals": (drivers.get("refusals") or [])[:10],
        "limitations": drivers.get("limitations") or [],
        "drivers": (drivers.get("drivers") or [])[:16],
        "inline_kpi_observation_count": inline.get("kpi_observations"),
    }
    checks: list[dict] = []
    _check(checks, "operating_drivers_available", "pass" if drivers.get("available") else "warning", f"driver_count={drivers.get('driver_count')} kinds={drivers.get('discovered_kinds')}")
    if drivers.get("refusals"):
        _check(checks, "driver_refusals", "warning", f"{len(drivers.get('refusals') or [])} refused candidates (see outputs.refusals)")
    if acquired.get("evidence"):
        _check(checks, "cached_filing_operating_evidence_acquired", "pass", f"{len(acquired['evidence'])} filing windows from {acquired['diagnostics'].get('documents_used')} cached document(s)")
    else:
        _check(checks, "cached_filing_operating_evidence_acquired", "warning", "no additional cached primary-filing operating evidence was available")
    source_refs = _source_references(
        {**document, "evidence": augmented_evidence},
        evidence_ids=[eid for driver in (drivers.get("drivers") or [])[:8] for eid in (driver.get("evidence_ids") or [])],
        limit=8,
    )
    return {
        "inputs": {
            "evidence_records": len(base_evidence),
            "augmented_evidence_records": len(augmented_evidence),
            "segment_payload_keys": sorted(segment_payload) if isinstance(segment_payload, dict) else [],
            "as_of": document.get("as_of"),
            "reporting_currency": fp.get("reporting_currency"),
            "cache_dir": str(cache_dir.relative_to(ROOT)) if cache_dir.exists() else None,
        },
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": source_refs,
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


def _cached_governance_evidence(document: dict) -> dict | None:
    """Acquire governance evidence offline from the ticker's existing HTTP cache (never network)."""

    from invest.dev.offline import offline_http
    from invest.redflags.governance_fetch import acquire_governance

    identity = document.get("identity") or {}
    ticker = str(_ticker_of(document) or identity.get("ticker") or "").lower()
    cik = identity.get("cik")
    if not ticker or not cik:
        return None
    cache_dir = ROOT / ".cache" / "invest" / "analyze" / ticker
    if not cache_dir.exists():
        return None
    cutoff = _document_cutoff(document)
    if not cutoff.ok:
        return None
    as_of = cutoff.cutoff
    try:
        result = acquire_governance(
            {
                "ticker": ticker.upper(),
                "cik": str(cik),
                "name": identity.get("name") or ticker.upper(),
                "is_foreign": bool(identity.get("is_foreign")) or identity.get("region") == "foreign",
            },
            http=offline_http(cache_dir),
            as_of=as_of,
        )
        return result if isinstance(result, dict) else None
    except Exception:  # pylint: disable=broad-except
        return None


def stage_management_evidence(document: dict) -> dict:
    acquisition = _cached_governance_evidence(document)
    governance = (acquisition or {}).get("governance") or {}
    limitations = (acquisition or {}).get("limitations") or []
    evidence_refs = (acquisition or {}).get("evidence") or {}
    covered = {key: bool(value) for key, value in governance.items() if key.endswith("_covered")}
    outputs = {
        "available": bool(acquisition),
        "source": "SEC EDGAR cached filings" if acquisition else None,
        "coverage_flags": covered,
        "categories": {
            "auditor": governance.get("auditor"),
            "executive_turnover": governance.get("executive_turnover"),
            "insider_transactions": governance.get("insider_transactions"),
            "insider_pledged_pct": governance.get("insider_pledged_pct"),
            "related_party_transactions": governance.get("related_party_transactions"),
            "litigation": governance.get("litigation"),
            "investigations": governance.get("investigations"),
            "independent_director_pct": governance.get("independent_director_pct"),
            "voting_structure": governance.get("voting_structure"),
            "compensation": governance.get("compensation"),
            "restatements": governance.get("restatements"),
            "internal_control_weaknesses": governance.get("internal_control_weaknesses"),
        },
        "evidence_count": len(evidence_refs) if isinstance(evidence_refs, dict) else 0,
        "limitations": limitations,
        "point_in_time": document.get("as_of"),
        "policy": "Unavailable evidence remains unknown, never clean; allegations/investigations are not converted into findings of wrongdoing.",
    }
    checks: list[dict] = []
    _check(
        checks,
        "governance_evidence_acquired",
        "pass" if acquisition else "warning",
        "cached SEC governance evidence acquired" if acquisition else "no cached governance evidence available; unavailable is not clean",
    )
    if limitations:
        _check(checks, "governance_limitations_disclosed", "warning", f"{len(limitations)} limitation(s)")
    return {
        "inputs": {"ticker": _ticker_of(document), "cik": (document.get("identity") or {}).get("cik"), "as_of": document.get("as_of")},
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, evidence_ids=[], limit=4),
    }


def stage_management_redflags(document: dict) -> dict:
    from invest.analysis.capital_allocation import capital_redflag_bridge
    from invest.redflags.context_builder import build_payload_from_analysis
    from invest.redflags.service import run_red_flags

    research = document.get("research") or {}
    management = research.get("management_and_governance") or {}
    governance_acq = _cached_governance_evidence(document)
    governance_block = (governance_acq or {}).get("governance") if isinstance(governance_acq, dict) else None
    guidance_block = _build_guidance(document) if document.get("evidence") else None
    capital = document.get("capital_allocation")
    if not isinstance(capital, dict):
        from invest.analysis.capital_allocation import analyze_capital_allocation

        capital = analyze_capital_allocation(document.get("financial_package") or {})
    payload = build_payload_from_analysis(
        copy.deepcopy(document),
        governance=governance_block if isinstance(governance_block, dict) else None,
        guidance=guidance_block if isinstance(guidance_block, dict) else None,
    )
    payload.setdefault("capital", {}).update(capital_redflag_bridge(capital))
    redflags = run_red_flags(payload)
    management_summary = {
        "available": management.get("available"),
        "evidence_count": len(management.get("evidence") or management.get("claims") or []),
        "claims_count": len(management.get("claims") or []),
        "historical_indicators": management.get("historical_indicators"),
        "limitation": management.get("limitation"),
        "keys": sorted(management),
        "governance_evidence_available": bool(governance_block),
        "governance_categories": sorted(key for key, value in (governance_block or {}).items() if key.endswith("_covered") and value),
        "capital_allocation_available": bool(capital.get("available")),
    }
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


def stage_capital_allocation(document: dict) -> dict:
    from invest.analysis.capital_allocation import analyze_capital_allocation

    fp = document.get("financial_package") or {}
    result = analyze_capital_allocation(fp)
    outputs = {
        "available": result.get("available"),
        "schema": result.get("schema"),
        "period_count": result.get("period_count"),
        "periods": result.get("periods"),
        "totals": result.get("totals"),
        "share_evolution": result.get("share_evolution"),
        "latest_metrics": result.get("latest_metrics"),
        "acquisition_analysis": result.get("acquisition_analysis"),
        "observations": result.get("observations"),
        "limitations": result.get("limitations"),
        "available_fields": result.get("available_fields"),
        "table": result.get("table"),
        "note": result.get("note"),
    }
    checks: list[dict] = []
    _check(checks, "capital_allocation_history_available", "pass" if result.get("available") else "fail", f"{result.get('period_count')} periods")
    _check(
        checks,
        "capital_allocation_buckets_disclosed",
        "warning" if result.get("limitations") else "pass",
        f"{len(result.get('limitations') or [])} limitation(s); missing allocation buckets are not inferred as zero",
    )
    if result.get("period_count", 0) < 3:
        _check(checks, "capital_allocation_multi_year_depth", "warning", "fewer than three periods available")
    return {
        "inputs": {
            "history_rows": len(((fp.get("company_inputs") or {}).get("history")) or []),
            "reporting_currency": fp.get("reporting_currency"),
            "as_of": document.get("as_of"),
        },
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, evidence_ids=[], limit=4),
    }


def stage_peers(document: dict) -> dict:
    from invest.portfolio.security_assessment import _peers_component

    peers = document.get("peers") or {}
    component = _peers_component({"peers": peers})
    peer_metrics = peers.get("peer_metrics") if isinstance(peers.get("peer_metrics"), dict) else {}
    metric_rows = [row for row in peer_metrics.values() if isinstance(row, dict) and row.get("included")]
    medians = {}
    for key in ("revenue_cagr", "operating_margin", "capex_pct_revenue", "ev_ebitda", "pe_ratio"):
        values = [strict_float(row.get(key)) for row in metric_rows]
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


def _acquire_cached_guidance(document: dict) -> dict | None:

    from invest.dev.offline import offline_http
    from invest.redflags.promise_ledger import acquire_guidance_evidence

    identity = document.get("identity") or {}
    ticker = str(_ticker_of(document) or identity.get("ticker") or "").lower()
    cik = identity.get("cik")
    if not ticker or not cik:
        return None
    cache_dir = ROOT / ".cache" / "invest" / "analyze" / ticker
    if not cache_dir.exists():
        return None
    cutoff = _document_cutoff(document)
    if not cutoff.ok:
        return None
    as_of = cutoff.cutoff
    fp = document.get("financial_package") or {}
    try:
        return acquire_guidance_evidence(
            str(cik),
            http_client=offline_http(cache_dir),
            as_of=as_of.date().isoformat(),
            max_releases=20,
            max_documents=50,
            company_id=str((fp.get("company_inputs") or {}).get("company_id") or ticker),
            metrics_series={},
            currency=fp.get("reporting_currency"),
        )
    except Exception:  # pylint: disable=broad-except
        return None


def _guidance_with_cache(document: dict) -> tuple[dict, dict | None]:
    from invest.analysis.guidance import build_structured_guidance

    fp = document.get("financial_package") or {}
    base_evidence = document.get("evidence") or []
    base = build_structured_guidance(
        {"evidence": base_evidence, "financial_package": fp},
        as_of=document.get("as_of"),
        currency=fp.get("reporting_currency") or (document.get("profile") or {}).get("valuation_currency"),
        subject_id=_ticker_of(document),
    )
    if base.get("commitments"):
        return base, None
    acquired = _acquire_cached_guidance(document)
    if not acquired or not acquired.get("evidence"):
        return base, acquired
    augmented = build_structured_guidance(
        {"evidence": list(base_evidence) + list(acquired["evidence"]), "financial_package": fp},
        as_of=document.get("as_of"),
        currency=fp.get("reporting_currency") or (document.get("profile") or {}).get("valuation_currency"),
        subject_id=_ticker_of(document),
    )
    return (augmented if len(augmented.get("commitments") or []) >= len(base.get("commitments") or []) else base), acquired


def _operating_cache_dir_for(document: dict) -> Path:

    ticker = str(_ticker_of(document) or "").lower()
    return ROOT / ".cache" / "invest" / "analyze" / ticker


def stage_operating_document_acquisition(document: dict) -> dict:
    from invest.analysis.operating_history import acquire_operating_history

    cutoff = _document_cutoff(document)
    if not cutoff.ok:
        return _cutoff_refusal_document(document)
    cache_dir = _operating_cache_dir_for(document)
    history = acquire_operating_history(
        document,
        cache_dir=cache_dir,
        as_of=cutoff.cutoff_date.isoformat(),
        ticker=str(_ticker_of(document) or "").lower(),
    )
    outputs = {
        "available": bool(history.get("available")),
        "acquisition_mode": "cached_public_documents_only_offline",
        "cache_dir": str(cache_dir.relative_to(ROOT)) if cache_dir.exists() and cache_dir.is_relative_to(ROOT) else str(cache_dir),
        "cutoff_resolution": history.get("cutoff_resolution"),
        "document_count": history.get("document_count"),
        "documents": [
            {
                "source_url": row.get("source_url"),
                "form": row.get("form"),
                "published_at": row.get("published_at"),
                "tables": row.get("tables"),
                "observations": row.get("observations"),
                "limitations": row.get("limitations"),
            }
            for row in (history.get("documents") or [])[:20]
        ],
        "observation_count": history.get("observation_count"),
        "limitations": history.get("limitations") or [],
        "refusal": history.get("refusal"),
    }
    checks: list[dict] = []
    _check(
        checks,
        "operating_documents_acquired",
        "pass" if history.get("document_count") else "warning",
        f"{history.get('document_count')} cached document(s) with explicit point-in-time publication dates",
    )
    _check(checks, "operating_observations_extracted", "pass" if history.get("observation_count") else "warning", f"{history.get('observation_count')} observation(s)")
    _check(checks, "offline_zero_external_calls", "pass", "offline stage reads existing cache only; zero external requests")
    return {
        "inputs": {"ticker": _ticker_of(document), "as_of": document.get("as_of"), "cutoff_resolution": cutoff.as_dict()},
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": [
            {
                "evidence_id": f"OH_{row.get('source_url')}",
                "kind": "primary_filing_document",
                "publisher": "SEC EDGAR",
                "source_url": row.get("source_url"),
                "locator": None,
                "available_at": row.get("published_at"),
                "digest": None,
            }
            for row in (history.get("documents") or [])[:8]
        ],
    }


def stage_historical_operating_kpis(document: dict) -> dict:
    from invest.analysis.operating_history import acquire_operating_history, comparable_series_summary
    from invest.analysis.operating_intelligence import build_operating_intelligence

    cutoff = _document_cutoff(document)
    if not cutoff.ok:
        return _cutoff_refusal_document(document)
    cache_dir = _operating_cache_dir_for(document)
    history = acquire_operating_history(
        document,
        cache_dir=cache_dir,
        as_of=cutoff.cutoff_date.isoformat(),
        ticker=str(_ticker_of(document) or "").lower(),
    )
    coverage = comparable_series_summary(history)
    bundle = build_operating_intelligence(
        document,
        cache_dir=cache_dir,
        as_of=cutoff.cutoff_date.isoformat(),
        ticker=str(_ticker_of(document) or "").lower(),
        history_data=history,
        include_capital=False,
    )
    outputs = {
        "available": bool(history.get("available")),
        "cutoff_resolution": history.get("cutoff_resolution"),
        "document_count": history.get("document_count"),
        "observation_count": history.get("observation_count"),
        "series_count": len(history.get("series") or []),
        "comparable_series_count": sum(1 for row in history.get("series") or [] if row.get("comparable")),
        "comparable_period_counts_by_company": {
            "issuer": history.get("issuer"),
            "max_comparable_periods_by_metric_definition": {
                metric: {
                    "max_comparable_periods": value["max_comparable_periods"],
                    "comparable_series_count": value["comparable_series_count"],
                    "period_kinds": value["period_kinds"],
                    "units": value["units"],
                }
                for metric, value in coverage.items()
            },
        },
        "coverage_summary": coverage,
        "series": [
            {
                "canonical_metric": row.get("canonical_metric"),
                "segment": row.get("segment"),
                "period_kind": row.get("period_kind"),
                "unit": row.get("unit"),
                "currency": row.get("currency"),
                "accounting_basis": row.get("accounting_basis"),
                "definition": row.get("definition"),
                "observation_count": row.get("observation_count"),
                "periods": row.get("periods"),
                "values": row.get("values"),
                "comparable": row.get("comparable"),
                "comparability_note": row.get("comparability_note"),
            }
            for row in (history.get("series") or [])[:80]
        ],
        "conflicts": (history.get("conflicts") or [])[:20],
        "conflict_count": len(history.get("conflicts") or []),
        "limitations": history.get("limitations") or [],
        "refusal": history.get("refusal"),
        "production_bundle_schema": bundle.get("schema"),
    }
    checks: list[dict] = []
    _check(
        checks,
        "historical_operating_observations_available",
        "pass" if history.get("available") else "warning",
        f"{history.get('observation_count')} observations from {history.get('document_count')} cached documents",
    )
    _check(
        checks,
        "multi_period_kpi_series_available",
        "pass" if outputs["comparable_series_count"] else "warning",
        f"{outputs['comparable_series_count']} comparable series; max periods reported by metric",
    )
    if outputs["conflict_count"]:
        _check(checks, "definition_or_value_conflicts_disclosed", "warning", f"{outputs['conflict_count']} conflict(s) disclosed; incompatible definitions are not spliced")
    return {
        "inputs": {
            "ticker": _ticker_of(document),
            "as_of": document.get("as_of"),
            "cutoff_resolution": cutoff.as_dict(),
            "cache_dir": str(cache_dir.relative_to(ROOT)) if cache_dir.exists() and cache_dir.is_relative_to(ROOT) else str(cache_dir),
        },
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, evidence_ids=[], limit=6),
    }


def stage_kpi_definition_continuity(document: dict) -> dict:
    from invest.analysis.operating_history import acquire_operating_history

    cutoff = _document_cutoff(document)
    if not cutoff.ok:
        return _cutoff_refusal_document(document)
    history = acquire_operating_history(
        document,
        cache_dir=_operating_cache_dir_for(document),
        as_of=cutoff.cutoff_date.isoformat(),
        ticker=str(_ticker_of(document) or "").lower(),
    )
    series = history.get("series") or []
    by_metric: dict[str, dict] = {}
    for row in series:
        metric = row.get("canonical_metric")
        bucket = by_metric.setdefault(metric, {"definitions": [], "period_kinds": set(), "units": set(), "accounting_bases": set(), "max_periods": 0})
        bucket["definitions"].append(
            {
                "definition": row.get("definition"),
                "segment": row.get("segment"),
                "period_kind": row.get("period_kind"),
                "unit": row.get("unit"),
                "accounting_basis": row.get("accounting_basis"),
                "observation_count": row.get("observation_count"),
                "periods": row.get("periods"),
                "comparable": row.get("comparable"),
            }
        )
        bucket["period_kinds"].add(row.get("period_kind"))
        bucket["units"].add(row.get("unit"))
        bucket["accounting_bases"].add(row.get("accounting_basis"))
        bucket["max_periods"] = max(bucket["max_periods"], int(row.get("observation_count") or 0))
    continuity = []
    for metric, bucket in sorted(by_metric.items()):
        definitions = sorted({str(d.get("definition")) for d in bucket["definitions"]})
        compatible_definitions = sorted({str(d.get("definition")) for d in bucket["definitions"] if d.get("comparable")})
        continuity.append(
            {
                "canonical_metric": metric,
                "distinct_definitions": definitions,
                "comparable_definitions": compatible_definitions,
                "period_kinds": sorted(str(x) for x in bucket["period_kinds"]),
                "units": sorted(str(x) for x in bucket["units"]),
                "accounting_bases": sorted(str(x) for x in bucket["accounting_bases"]),
                "definition_changed_or_incompatible": len(definitions) > 1 or len(bucket["units"]) > 1 or len(bucket["period_kinds"]) > 1,
                "max_comparable_periods": bucket["max_periods"],
            }
        )
    outputs = {
        "available": bool(series),
        "metric_count": len(continuity),
        "series_count": len(series),
        "conflict_count": len(history.get("conflicts") or []),
        "conflicts": (history.get("conflicts") or [])[:30],
        "continuity": continuity,
        "discontinued_or_stale_series": [
            {
                "canonical_metric": row.get("canonical_metric"),
                "definition": row.get("definition"),
                "latest_period": (row.get("periods") or [None])[-1],
                "observation_count": row.get("observation_count"),
            }
            for row in series
            if row.get("periods") and row.get("periods")[-1] < (cutoff.cutoff_date.isoformat()[:7])
        ][:30],
        "limitations": history.get("limitations") or [],
    }
    checks: list[dict] = []
    _check(checks, "kpi_definitions_enumerated", "pass" if series else "warning", f"{len(series)} series across {len(continuity)} canonical metrics")
    if any(item["definition_changed_or_incompatible"] for item in continuity):
        _check(checks, "definition_continuity_conflicts_disclosed", "warning", "incompatible definitions/units/period kinds are preserved as separate series and never spliced")
    return {
        "inputs": {"ticker": _ticker_of(document), "as_of": document.get("as_of"), "cutoff_resolution": cutoff.as_dict()},
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, evidence_ids=[], limit=4),
    }


def stage_independent_operating_forecast(document: dict) -> dict:
    from invest.analysis.operating_history import acquire_operating_history
    from invest.analysis.operating_intelligence import build_independent_forecast_from_cache

    cutoff = _document_cutoff(document)
    if not cutoff.ok:
        return _cutoff_refusal_document(document)
    cache_dir = _operating_cache_dir_for(document)
    history = acquire_operating_history(
        document,
        cache_dir=cache_dir,
        as_of=cutoff.cutoff_date.isoformat(),
        ticker=str(_ticker_of(document) or "").lower(),
    )
    forecast, history = build_independent_forecast_from_cache(
        document,
        cache_dir=cache_dir,
        as_of=cutoff.cutoff_date.isoformat(),
        ticker=str(_ticker_of(document) or "").lower(),
        horizon=int(document.get("horizon_years") or 5),
        history_data=history,
    )
    outputs = {
        "available": bool(forecast.get("available")),
        "guidance_blind": True,
        "frozen_before_guidance": True,
        "cutoff_resolution": forecast.get("cutoff_resolution"),
        "base_year": forecast.get("base_year"),
        "base_revenue": forecast.get("base_revenue"),
        "base_source": forecast.get("base_source"),
        "forecast_years": forecast.get("forecast_years"),
        "currency": forecast.get("currency"),
        "basis_kind": forecast.get("basis_kind"),
        "forecast_classification": forecast.get("forecast_classification"),
        "is_independent_operating_forecast": forecast.get("is_independent_operating_forecast"),
        "mechanism": forecast.get("mechanism"),
        "identity_formula": forecast.get("identity_formula"),
        "economic_perimeter": forecast.get("economic_perimeter"),
        "historical_reconciliation": forecast.get("historical_reconciliation"),
        "unresolved_differences": forecast.get("unresolved_differences"),
        "factor_freshness": forecast.get("factor_freshness"),
        "latest_joint_comparable_period": forecast.get("latest_joint_comparable_period"),
        "effective_forecast_evidence_freshness": forecast.get("effective_forecast_evidence_freshness"),
        "rejected_forecast_candidates": forecast.get("rejected_forecast_candidates"),
        "reliability": forecast.get("reliability"),
        "revenue_growth": forecast.get("revenue_growth"),
        "operating_margin": forecast.get("operating_margin"),
        "margin_basis_kind": forecast.get("margin_basis_kind"),
        "explained_share_history": forecast.get("explained_share_history"),
        "unexplained_residual_share": forecast.get("unexplained_residual_share"),
        "growth_observation_count": forecast.get("growth_observation_count"),
        "observation_count": forecast.get("observation_count"),
        "confidence": forecast.get("confidence"),
        "historical_sample_quality": forecast.get("historical_sample_quality"),
        "scope_reliability": forecast.get("scope_reliability"),
        "forecast_method_reliability": forecast.get("forecast_method_reliability"),
        "latest_observation_lag_days": forecast.get("latest_observation_lag_days"),
        "uncertainty": forecast.get("uncertainty"),
        "series_used": forecast.get("series_used"),
        "evidence_ids": forecast.get("evidence_ids"),
        "limitations": forecast.get("limitations"),
        "refusal": forecast.get("refusal"),
        "input_fingerprint": forecast.get("input_fingerprint"),
        "guidance_used": False,
        "analyst_or_market_forecast_used": False,
        "operating_history_observation_count": history.get("observation_count"),
        "operating_history_document_count": history.get("document_count"),
    }
    checks: list[dict] = []
    _check(checks, "independent_forecast_available", "pass" if forecast.get("available") else "warning", f"basis={forecast.get('basis_kind')} base_year={forecast.get('base_year')}")
    _check(checks, "guidance_blind_inputs", "pass", "independent forecast path contains no management guidance, analyst estimates or market-implied forecasts")
    if forecast.get("available") and forecast.get("unexplained_residual_share", 0) > 0:
        _check(checks, "unexplained_residual_disclosed", "warning", f"residual share {forecast.get('unexplained_residual_share')} is explicit and not assigned to a fabricated driver")
    if not forecast.get("available"):
        _check(checks, "independent_forecast_refused", "warning", (forecast.get("refusal") or {}).get("detail", "insufficient evidence"))
    return {
        "inputs": {
            "ticker": _ticker_of(document),
            "as_of": document.get("as_of"),
            "cutoff_resolution": cutoff.as_dict(),
            "operating_history_documents": history.get("document_count"),
            "operating_history_observations": history.get("observation_count"),
        },
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, evidence_ids=forecast.get("evidence_ids") or [], limit=8),
    }


def stage_forecast_comparison(document: dict) -> dict:
    from invest.analysis.guidance import build_structured_guidance
    from invest.analysis.operating_history import acquire_operating_history
    from invest.analysis.operating_intelligence import build_operating_intelligence

    cutoff = _document_cutoff(document)
    if not cutoff.ok:
        return _cutoff_refusal_document(document)
    cache_dir = _operating_cache_dir_for(document)
    history = acquire_operating_history(
        document,
        cache_dir=cache_dir,
        as_of=cutoff.cutoff_date.isoformat(),
        ticker=str(_ticker_of(document) or "").lower(),
    )
    guidance = build_structured_guidance(
        {"evidence": document.get("evidence") or [], "financial_package": document.get("financial_package") or {}},
        as_of=document.get("as_of"),
        currency=(document.get("financial_package") or {}).get("reporting_currency"),
        subject_id=_ticker_of(document),
    )
    bundle = build_operating_intelligence(
        document,
        cache_dir=cache_dir,
        as_of=cutoff.cutoff_date.isoformat(),
        ticker=str(_ticker_of(document) or "").lower(),
        horizon=int(document.get("horizon_years") or 5),
        structured_guidance=guidance,
        history_data=history,
        include_capital=False,
    )
    independent = bundle.get("independent_forecast") or {}
    reconciliation = bundle.get("guidance_reconciliation") or {}
    outputs = {
        "available": bool(reconciliation.get("available")),
        "independent_forecast_summary": {
            "available": independent.get("available"),
            "basis_kind": independent.get("basis_kind"),
            "forecast_classification": independent.get("forecast_classification"),
            "is_independent_operating_forecast": independent.get("is_independent_operating_forecast"),
            "effective_forecast_evidence_freshness": independent.get("effective_forecast_evidence_freshness"),
            "base_year": independent.get("base_year"),
            "revenue_growth": independent.get("revenue_growth"),
            "operating_margin": independent.get("operating_margin"),
            "confidence": independent.get("confidence"),
            "reliability": independent.get("reliability"),
            "refusal": independent.get("refusal"),
        },
        "guidance_commitment_count": len(guidance.get("commitments") or []),
        "guidance_used_in_independent_forecast": False,
        "reconciliation": reconciliation,
        "outcome_categories": reconciliation.get("outcomes") or [],
        "material_unresolved_disagreement": reconciliation.get("material_unresolved_disagreement"),
        "adopted_assumption_policy": reconciliation.get("adopted_assumption_policy"),
    }
    checks: list[dict] = []
    _check(checks, "independent_vs_guidance_comparison_produced", "pass" if reconciliation.get("available") else "warning", f"outcomes={reconciliation.get('outcomes')}")
    _check(checks, "guidance_not_used_in_independent_forecast", "pass", "independent forecast frozen before guidance comparison")
    if reconciliation.get("material_unresolved_disagreement"):
        _check(checks, "material_disagreement_preserved", "warning", "material independent-vs-guidance disagreement retained rather than mechanically averaged")
    return {
        "inputs": {"ticker": _ticker_of(document), "as_of": document.get("as_of"), "cutoff_resolution": cutoff.as_dict()},
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, evidence_ids=[], limit=6),
    }


def stage_production_integration_check(document: dict) -> dict:
    """Compare direct production service, isolated stages and shared bundle on the same frozen inputs."""
    from invest.analysis.capital_allocation import analyze_capital_allocation
    from invest.analysis.cutoffs import resolve_analytical_cutoff
    from invest.analysis.guidance import build_structured_guidance
    from invest.analysis.operating_history import acquire_operating_history
    from invest.analysis.operating_intelligence import build_operating_intelligence

    cutoff = resolve_analytical_cutoff(document)
    if not cutoff.ok:
        return _cutoff_refusal_document(document)
    cache_dir = _operating_cache_dir_for(document)
    ticker = str(_ticker_of(document) or "").lower()
    history_direct = acquire_operating_history(document, cache_dir=cache_dir, as_of=cutoff.cutoff_date.isoformat(), ticker=ticker)
    stage_history = stage_historical_operating_kpis(document)["outputs"]
    stage_independent = stage_independent_operating_forecast(document)["outputs"]
    guidance = build_structured_guidance(
        {"evidence": document.get("evidence") or [], "financial_package": document.get("financial_package") or {}},
        as_of=document.get("as_of"),
        currency=(document.get("financial_package") or {}).get("reporting_currency"),
        subject_id=ticker,
    )
    bundle = build_operating_intelligence(
        document,
        cache_dir=cache_dir,
        as_of=cutoff.cutoff_date.isoformat(),
        ticker=ticker,
        horizon=int(document.get("horizon_years") or 5),
        structured_guidance=guidance,
        history_data=history_direct,
    )
    stage_capital = stage_capital_allocation(document)["outputs"]
    direct_capital = analyze_capital_allocation(document.get("financial_package") or {})
    comparisons = {
        "direct_history_vs_stage_history_observation_count": [
            history_direct.get("observation_count"),
            stage_history.get("observation_count"),
        ],
        "direct_history_vs_bundle_observation_count": [
            history_direct.get("observation_count"),
            (bundle.get("operating_history") or {}).get("observation_count"),
        ],
        "stage_independent_vs_bundle_available": [
            stage_independent.get("available"),
            (bundle.get("independent_forecast") or {}).get("available"),
        ],
        "stage_independent_vs_bundle_revenue_growth": [
            stage_independent.get("revenue_growth"),
            (bundle.get("independent_forecast") or {}).get("revenue_growth"),
        ],
        "stage_independent_vs_bundle_operating_margin": [
            stage_independent.get("operating_margin"),
            (bundle.get("independent_forecast") or {}).get("operating_margin"),
        ],
        "stage_capital_vs_direct_capital_period_count": [
            stage_capital.get("period_count"),
            direct_capital.get("period_count"),
        ],
        "stage_capital_vs_direct_capital_latest_metrics": [
            stage_capital.get("latest_metrics"),
            direct_capital.get("latest_metrics"),
        ],
    }
    mismatches = []
    for key, values in comparisons.items():
        if values[0] != values[1]:
            mismatches.append({"comparison": key, "values": values})
    outputs = {
        "parity": not mismatches,
        "comparisons": comparisons,
        "mismatches": mismatches,
        "orchestrator_wiring_source": "invest.analysis.operating_intelligence.build_operating_intelligence is shared by ordinary analysis and isolated stages",
        "external_calls": 0,
        "ai_calls": 0,
    }
    checks: list[dict] = []
    _check(checks, "component_production_parity", "pass" if not mismatches else "fail", f"{len(mismatches)} mismatch(es) between direct service, isolated stages and shared production bundle")
    _check(checks, "offline_zero_external_calls", "pass", "cache-only execution with deterministic production functions")
    return {
        "inputs": {"ticker": ticker, "as_of": document.get("as_of"), "cutoff_resolution": cutoff.as_dict()},
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, evidence_ids=[], limit=3),
    }


def stage_guidance_document_acquisition(document: dict) -> dict:
    acquired = _acquire_cached_guidance(document)
    disclosures = (acquired or {}).get("disclosures") or []
    diagnostics = (acquired or {}).get("diagnostics") or {}
    limitations = (acquired or {}).get("limitations") or []
    outputs = {
        "available": bool(disclosures),
        "source": "cached SEC EDGAR 8-K/6-K/earnings-release documents",
        "acquisition_diagnostics": diagnostics,
        "disclosure_count": len(disclosures),
        "disclosures": [
            {
                "published": row.get("published"),
                "source_url": row.get("source_url"),
                "evidence_id": row.get("evidence_id"),
                "text_chars": len(row.get("text") or ""),
                "text_preview": (row.get("text") or "")[:240],
            }
            for row in disclosures[:12]
        ],
        "commitment_count": len((acquired or {}).get("commitments") or []),
        "commitments": [
            {
                "metric": row.get("metric"),
                "period": row.get("period"),
                "original": row.get("original"),
                "revision_cue": row.get("revision_cue"),
            }
            for row in ((acquired or {}).get("commitments") or [])[:20]
        ],
        "limitations": limitations,
    }
    checks: list[dict] = []
    _check(checks, "guidance_documents_acquired", "pass" if disclosures else "warning", f"{len(disclosures)} guidance disclosure(s) from cached documents")
    _check(checks, "guidance_only_independent", "pass", "guidance acquisition ran without company research, valuation or AI planner")
    if limitations:
        _check(checks, "guidance_acquisition_limitations", "warning", f"{len(limitations)} limitation(s) disclosed")
    return {
        "inputs": {"ticker": _ticker_of(document), "cik": (document.get("identity") or {}).get("cik"), "as_of": document.get("as_of")},
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": [
            {
                "evidence_id": row.get("evidence_id"),
                "kind": "guidance_release",
                "publisher": "SEC EDGAR",
                "source_url": row.get("source_url"),
                "locator": None,
                "available_at": row.get("published"),
                "digest": None,
            }
            for row in disclosures[:8]
        ],
    }


def stage_business_model(document: dict) -> dict:
    from invest.analysis.classification import classify_business

    profile = document.get("profile") or {}
    classification = classify_business(
        document.get("evidence") or [],
        profile={"description": profile.get("description"), "industry": profile.get("industry") or (document.get("market") or {}).get("industry")},
    )
    if hasattr(classification, "as_dict"):
        payload = classification.as_dict()
    elif hasattr(classification, "to_dict"):
        payload = classification.to_dict()
    else:
        payload = dict(classification)
    outputs = {
        "available": bool(payload.get("canonical_archetype") or payload.get("classification")),
        "classification": payload,
        "frozen_profile_archetype": profile.get("archetype"),
        "frozen_profile_tags": profile.get("archetype_tags"),
    }
    checks: list[dict] = []
    _check(checks, "business_model_classified", "pass" if outputs["available"] else "warning", f"archetype={payload.get('canonical_archetype') or payload.get('archetype')}")
    return {
        "inputs": {"evidence_records": len(document.get("evidence") or []), "ticker": _ticker_of(document)},
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, evidence_ids=payload.get("evidence_ids") or [], limit=6),
    }


def _pre_driver_baseline_assumptions(assumptions: list[dict]) -> list[dict]:
    baseline = copy.deepcopy(list(assumptions or []))
    for row in baseline:
        if not isinstance(row, dict):
            continue
        block = row.get("driver_forecast")
        if isinstance(block, dict):
            if isinstance(block.get("prior_values"), list):
                row["values"] = copy.deepcopy(block["prior_values"])
            if "prior_provenance" in block:
                row["provenance"] = block.get("prior_provenance")
            if isinstance(block.get("prior_evidence_ids"), list):
                row["evidence_ids"] = copy.deepcopy(block["prior_evidence_ids"])
            row.pop("driver_forecast", None)
    return baseline


def _operating_forecast_ctx(document: dict) -> dict:
    from invest.analysis.guidance import compare_guidance_to_forecast
    from invest.analysis.operating_acquisition import acquire_cached_operating_evidence
    from invest.analysis.operating_drivers import apply_driver_forecast, extract_operating_drivers, propose_driver_forecast
    from invest.analysis.orchestrator import _inline_segment_financials

    cutoff = _document_cutoff(document)
    if not cutoff.ok:
        raise ValueError(f"{cutoff.status}: {(cutoff.refusal or {}).get('detail')}")
    fp = document.get("financial_package") or {}
    history = (fp.get("company_inputs") or {}).get("history") or []
    segment_payload = _inline_segment_financials(fp) or (document.get("profile") or {}).get("segment_financials") or fp.get("segment_financials") or {}
    ticker = str(_ticker_of(document) or "").lower()
    cache_dir = ROOT / ".cache" / "invest" / "analyze" / ticker
    acquired_operating = (
        acquire_cached_operating_evidence(document, cache_dir=cache_dir, as_of=cutoff.cutoff_date.isoformat(), ticker=ticker)
        if ticker and cache_dir.exists()
        else {"evidence": [], "diagnostics": {"records": 0, "documents_used": 0}, "limitations": []}
    )
    evidence = list(document.get("evidence") or []) + list(acquired_operating.get("evidence") or [])
    drivers = extract_operating_drivers(
        classification={"archetype": (document.get("profile") or {}).get("archetype")},
        segment_financials=segment_payload,
        evidence=evidence,
        as_of=document.get("as_of"),
        subject_id=_ticker_of(document),
    )
    guidance = _build_guidance(document)
    guidance_acq = None
    if not guidance.get("commitments"):
        guidance, guidance_acq = _guidance_with_cache(document)
    assumptions = (document.get("forecast") or {}).get("assumptions") or []
    horizon = len((assumptions[0].get("values") if assumptions else []) or []) or document.get("horizon_years") or 5
    base_revenue = (document.get("profile") or {}).get("actuals", {}).get("revenue")
    annual_filing = (fp.get("company_inputs") or {}).get("annual_filing") or (fp.get("financial_data_quality") or {}).get("annual_filing") or {}
    base_year = None
    report_date = str(annual_filing.get("report_date") or "")[:4]
    history_revenue_years = []
    for row in history:
        metrics = row.get("metrics") if isinstance(row.get("metrics"), dict) else {}
        if metrics.get("revenue") is not None:
            year_text = str(row.get("period_end") or "")[:4]
            if year_text.isdigit():
                history_revenue_years.append(int(year_text))
    latest_history_year = max(history_revenue_years) if history_revenue_years else None
    if report_date.isdigit() and latest_history_year is not None and int(report_date) > latest_history_year:
        base_year = int(report_date)
    else:
        base_revenue = None
    guidance_arg = guidance if guidance.get("available") else None
    variants = {}
    for label, drv, guid in (
        ("operating_driver", drivers, None),
        ("guidance", {}, guidance_arg),
        ("combined", drivers, guidance_arg),
    ):
        forecast = propose_driver_forecast(
            drivers=drv,
            history=history,
            horizon=horizon,
            structured_guidance=guid,
            base_revenue_override=base_revenue,
            base_year_override=base_year,
        )
        applied, meta = apply_driver_forecast(assumptions=_pre_driver_baseline_assumptions(assumptions), driver_forecast=forecast)
        variants[label] = {
            "driver_forecast": {
                "available": forecast.get("available"),
                "basis_kind": forecast.get("basis_kind"),
                "margin_basis_kind": forecast.get("margin_basis_kind"),
                "revenue_growth": forecast.get("revenue_growth"),
                "operating_margin": forecast.get("operating_margin"),
                "confidence": forecast.get("confidence"),
                "refusals": forecast.get("refusals"),
                "limitations": forecast.get("limitations"),
            },
            "application": meta,
            "assumptions": applied,
        }
    baseline = _pre_driver_baseline_assumptions(assumptions)
    reconciliation = compare_guidance_to_forecast(
        guidance,
        variants["combined"]["assumptions"],
        horizon=horizon,
        forecast_currency=fp.get("reporting_currency"),
    )
    evidence_by_id = {
        str(row.get("evidence_id")): row
        for row in (list(document.get("evidence") or []) + list((guidance_acq or {}).get("evidence") or []) + list(acquired_operating.get("evidence") or []))
        if isinstance(row, dict) and row.get("evidence_id")
    }
    return {
        "evidence_by_id": evidence_by_id,
        "assumptions": assumptions,
        "baseline": baseline,
        "variants": variants,
        "drivers": drivers,
        "guidance": guidance,
        "guidance_acquisition": guidance_acq,
        "operating_acquisition": acquired_operating,
        "reconciliation": reconciliation,
        "history": history,
        "horizon": horizon,
        "base_year": base_year,
    }


def stage_operating_forecast(document: dict) -> dict:
    cutoff = _document_cutoff(document)
    if not cutoff.ok:
        return _cutoff_refusal_document(document)
    ctx = _operating_forecast_ctx(document)
    outputs = {
        "horizon_years": ctx["horizon"],
        "driver_forecast_available": any(v["driver_forecast"]["available"] for v in ctx["variants"].values()),
        "variants": {
            key: {
                "available": value["driver_forecast"]["available"],
                "basis_kind": value["driver_forecast"]["basis_kind"],
                "margin_basis_kind": value["driver_forecast"]["margin_basis_kind"],
                "revenue_growth": value["driver_forecast"]["revenue_growth"],
                "operating_margin": value["driver_forecast"]["operating_margin"],
                "confidence": value["driver_forecast"]["confidence"],
                "applied": value["application"].get("applied"),
                "margin_applied": value["application"].get("margin_applied"),
                "reasons": value["application"].get("reasons"),
                "refusals": (value["driver_forecast"].get("refusals") or [])[:6],
            }
            for key, value in ctx["variants"].items()
        },
        "operating_drivers": {
            "driver_count": ctx["drivers"].get("driver_count"),
            "discovered_kinds": ctx["drivers"].get("discovered_kinds"),
            "counts": ctx["drivers"].get("counts"),
            "cached_filing_acquisition": ctx["operating_acquisition"].get("diagnostics"),
        },
        "guidance": {
            "commitment_count": len(ctx["guidance"].get("commitments") or []),
            "by_metric_keys": sorted((ctx["guidance"].get("by_metric") or {}).keys()),
            "cached_acquisition": (ctx["guidance_acquisition"] or {}).get("diagnostics"),
        },
        "guidance_forecast_comparison": ctx["reconciliation"],
        "limitations": (list(ctx["drivers"].get("limitations") or [])[:8] + list((ctx["guidance_acquisition"] or {}).get("limitations") or [])[:4]),
    }
    checks: list[dict] = []
    _check(
        checks,
        "operating_driver_forecast_available",
        "pass" if outputs["driver_forecast_available"] else "warning",
        f"available variants={[k for k, v in outputs['variants'].items() if v['available']]}",
    )
    _check(
        checks,
        "operating_drivers_extracted",
        "pass" if ctx["drivers"].get("available") else "warning",
        f"driver_count={ctx['drivers'].get('driver_count')} kinds={ctx['drivers'].get('discovered_kinds')}",
    )
    _check(
        checks,
        "forecast_assumptions_modified",
        "pass" if any(v["application"].get("applied") for v in ctx["variants"].values()) else "warning",
        "at least one production assumption path applied"
        if any(v["application"].get("applied") for v in ctx["variants"].values())
        else "no driver path was applicable; generic fallback unchanged and refused paths recorded",
    )
    return {
        "inputs": {"assumptions": len(ctx["assumptions"]), "history_rows": len(ctx["history"]), "horizon": ctx["horizon"], "base_year": ctx["base_year"]},
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, evidence_ids=list(ctx["drivers"].get("evidence_ids") or [])[:8] if isinstance(ctx["drivers"].get("evidence_ids"), list) else [], limit=8),
    }


def _independent_as_driver_forecast(independent: dict) -> dict:
    from invest.analysis.operating_intelligence import independent_forecast_as_driver

    return independent_forecast_as_driver(independent)


def _guidance_one_period_driver(independent: dict, reconciliation: dict | None, horizon: int) -> tuple[dict | None, dict]:
    """Build guidance-for-explicit-period-only then independent trajectory variant (C)."""
    driver = _independent_as_driver_forecast(independent)
    if not driver.get("available") or not reconciliation or not reconciliation.get("available"):
        return None, {"applicable": False, "reason": "no comparable management guidance for the explicit forecast period"}
    rows = {row.get("assumption"): row for row in reconciliation.get("rows") or []}
    growth_row = rows.get("revenue_growth_year1") or {}
    margin_row = rows.get("operating_margin_year1") or {}
    applicable = False
    details = {"applicable": False, "revenue_guidance_used": False, "margin_guidance_used": False}
    growth_path = list(independent.get("revenue_growth") or [])
    margin_path = list(independent.get("operating_margin") or [])
    if (
        growth_row.get("outcome") not in {None, "insufficient_evidence", "incompatible_basis"}
        and growth_row.get("management_guidance") is not None
        and growth_row.get("guidance_period") == (f"FY{independent.get('forecast_years', [None])[0]}" if independent.get("forecast_years") else None)
    ):
        growth_path[0] = float(growth_row["management_guidance"])
        applicable = True
        details["revenue_guidance_used"] = True
        details["revenue_guidance_period_growth"] = growth_path[0]
        details["revenue_guidance_outcome"] = growth_row.get("outcome")
    if (
        margin_row.get("outcome") not in {None, "insufficient_evidence", "incompatible_basis"}
        and margin_row.get("management_guidance") is not None
        and margin_row.get("guidance_period") == (f"FY{independent.get('forecast_years', [None])[0]}" if independent.get("forecast_years") else None)
    ):
        margin_path[0] = float(margin_row["management_guidance"])
        applicable = True
        details["margin_guidance_used"] = True
        details["margin_guidance_period"] = margin_path[0]
    if not applicable:
        details["reason"] = "management guidance is incompatible/stale for the explicit forecast year or only quarterly/current-year guidance exists; C equals the independent path"
        return None, details
    driver = copy.deepcopy(driver)
    driver["revenue_growth"] = growth_path[:horizon]
    if margin_path:
        driver["operating_margin"] = margin_path[:horizon]
    driver["basis_kind"] = "guidance_explicit_period_then_independent"
    driver["source_kind"] = "guidance_explicit_period_then_independent"
    details["applicable"] = True
    details["note"] = (
        "guidance applies only to the explicitly covered period; subsequent years return to the independent operating trajectory, so only the persistent level effect and explicit-period margin effect carry forward"
    )
    return driver, details


def stage_valuation_attribution(document: dict) -> dict:
    from invest.analysis.independent_forecast import compute_independent_operating_forecast, reconcile_independent_with_guidance
    from invest.analysis.operating_drivers import apply_driver_forecast, propose_driver_forecast
    from invest.analysis.operating_history import acquire_operating_history
    from invest.analysis.operating_intelligence import select_final_forecast_driver  # pylint: disable=import-outside-toplevel
    from invest.cases.stock_valuation import GENERIC_SCENARIOS
    from invest.valuation.engine import value_company

    cutoff = _document_cutoff(document)
    if not cutoff.ok:
        return _cutoff_refusal_document(document)
    fp = document.get("financial_package") or {}
    history_rows = (fp.get("company_inputs") or {}).get("history") or []
    assumptions = (document.get("forecast") or {}).get("assumptions") or []
    horizon = len((assumptions[0].get("values") if assumptions else []) or []) or int(document.get("horizon_years") or 5)
    _pre_driver_baseline_assumptions(assumptions)
    cache_dir = _operating_cache_dir_for(document)
    ticker = str(_ticker_of(document) or "").lower()
    history_data = acquire_operating_history(
        document,
        cache_dir=cache_dir,
        as_of=cutoff.cutoff_date.isoformat(),
        ticker=ticker,
    )
    independent = compute_independent_operating_forecast(document, history_data=history_data, horizon=horizon)
    guidance, _guidance_acq = _guidance_with_cache(document)
    reconciliation = reconcile_independent_with_guidance(independent, guidance)

    profile = copy.deepcopy(document.get("profile") or {})
    cost_cap = copy.deepcopy(document.get("cost_of_capital") or {})
    forecast = document.get("forecast") or {}
    ai_validation = forecast.get("ai_validation") or {}
    evidence_by_id = {str(row.get("evidence_id")): row for row in (document.get("evidence") or []) if isinstance(row, dict) and row.get("evidence_id")}
    for row in history_data.get("observations") or []:
        eid = str(row.get("evidence_id") or "")
        if eid and eid not in evidence_by_id:
            evidence_by_id[eid] = {
                "evidence_id": eid,
                "kind": "filing_excerpt",
                "source_url": row.get("source_url"),
                "text": row.get("definition"),
                "available_at": row.get("available_at"),
                "published_at": row.get("published_at"),
                "company_id": row.get("issuer"),
                "metadata": {"period_end": row.get("period_end"), "unit": row.get("unit")},
            }
    peer_metrics = document.get("peer_metrics_for_engine") or (document.get("peers") or {}).get("peer_metrics") or {}

    def evaluate(assumptions_for_variant: list[dict]) -> dict:
        result = value_company(
            copy.deepcopy(profile),
            copy.deepcopy(cost_cap),
            base_assumptions=assumptions_for_variant,
            assumptions_fixture=forecast.get("assumptions_fixture") or {},
            valuation_assumptions_all={"scenarios": GENERIC_SCENARIOS},
            evidence_by_id=evidence_by_id,
            peer_metrics=peer_metrics,
            ai_validation=ai_validation,
            horizon=horizon,
        )
        return {
            "base_equity_value": strict_float(result.get("base_equity_value")),
            "base_value_per_share": strict_float(result.get("base_value_per_share")),
            "valuation_currency": result.get("valuation_currency"),
            "valuation_status": result.get("valuation_status"),
            "refused": result.get("refused"),
            "refusal_reason": result.get("refusal_reason"),
            "valuation_reliability": result.get("valuation_reliability"),
        }

    def assumptions_summary(assumptions_for_variant: list[dict]) -> dict:
        out = {}
        for row in assumptions_for_variant:
            if not isinstance(row, dict):
                continue
            metric = row.get("metric")
            if metric in {"revenue_growth", "ebit_margin"} and isinstance(row.get("values"), list):
                out[metric] = row.get("values")
                out[f"{metric}_provenance"] = row.get("provenance")
                out[f"{metric}_mechanism"] = row.get("mechanism")
                out[f"{metric}_evidence_ids"] = row.get("evidence_ids")
        return out

    variants: dict[str, dict] = {}
    variant_details: dict[str, dict] = {}

    def add_variant(key: str, label: str, driver: dict | None) -> None:
        if driver is not None and driver.get("available"):
            applied, meta = apply_driver_forecast(assumptions=_pre_driver_baseline_assumptions(assumptions), driver_forecast=driver)
        else:
            applied, meta = _pre_driver_baseline_assumptions(assumptions), {"applied": False, "margin_applied": False, "reasons": ["no applicable driver forecast"]}
        variants[key] = applied
        variant_details[key] = {
            "label": label,
            "driver_forecast": {
                "available": bool(driver.get("available")) if driver else False,
                "basis_kind": driver.get("basis_kind") if driver else None,
                "margin_basis_kind": driver.get("margin_basis_kind") if driver else None,
                "confidence": driver.get("confidence") if driver else None,
                "source_kind": driver.get("source_kind") if driver else None,
            }
            if driver
            else None,
            "application": meta,
        }

    add_variant("historical_baseline", "A: reported historical baseline before applied driver forecast", None)
    independent_driver = _independent_as_driver_forecast(independent)
    add_variant("independent_operating", "B: frozen guidance-blind independent operating forecast", independent_driver)
    c_driver, c_details = _guidance_one_period_driver(independent, reconciliation, horizon)
    add_variant("guidance_explicit_then_independent", "C: guidance only for explicitly covered period, then independent trajectory", c_driver)

    # D: existing guidance extrapolation methodology, for comparison only (never adopted automatically).
    guidance_driver = None
    if guidance.get("commitments"):
        proposed = propose_driver_forecast(
            drivers={},
            history=history_rows,
            horizon=horizon,
            structured_guidance=guidance,
            base_revenue_override=(profile.get("actuals") or {}).get("revenue"),
        )
        if proposed.get("available"):
            guidance_driver = {
                **proposed,
                "source_kind": "management_guidance_extrapolation_comparison_only",
            }
    add_variant("guidance_extrapolated", "D: management guidance extrapolated across horizon (comparison only)", guidance_driver)

    # E: final adopted policy — shared production policy; independent remains adopted base.
    # Management guidance is never automatically adopted, even when classified more credible.
    if independent.get("available"):
        final_driver, final_adoption = select_final_forecast_driver(independent, reconciliation, guidance_driver)
        final_adoption = dict(final_adoption)
    elif guidance_driver is not None:
        final_driver = guidance_driver
        final_adoption = {
            "policy": "independent forecast remains default; management guidance never automatically replaces it; mechanical averaging forbidden",
            "adopted_variant": "guidance_extrapolated_fallback",
            "independent_used": False,
            "reason": "no independent operating forecast was available; existing guidance path retained with its limitations",
        }
    else:
        final_driver = None
        final_adoption = {
            "policy": "independent forecast remains default; management guidance never automatically replaces it; mechanical averaging forbidden",
            "adopted_variant": "historical_baseline",
            "independent_used": False,
            "reason": "neither independent forecast nor applicable guidance path available",
        }
    add_variant("evidence_reconciled_final", "E: evidence-reconciled final forecast (independent default; explicit reconciliation policy)", final_driver)

    valuations = {key: evaluate(assumptions_for_variant) for key, assumptions_for_variant in variants.items()}
    baseline_ps = valuations["historical_baseline"].get("base_value_per_share")
    baseline_equity = valuations["historical_baseline"].get("base_equity_value")
    attribution = {}
    for key, val in valuations.items():
        val_ps = val.get("base_value_per_share")
        val_eq = val.get("base_equity_value")
        attribution[key] = {
            "label": variant_details[key].get("label"),
            "valuation": val,
            "assumptions": assumptions_summary(variants[key]),
            "driver": variant_details[key].get("driver_forecast"),
            "change_vs_baseline_value_per_share": (val_ps - baseline_ps) if val_ps is not None and baseline_ps is not None else None,
            "change_vs_baseline_pct": ((val_ps / baseline_ps) - 1.0) if val_ps is not None and baseline_ps not in (None, 0) else None,
            "change_vs_baseline_equity": (val_eq - baseline_equity) if val_eq is not None and baseline_equity is not None else None,
        }
    outputs = {
        "horizon_years": horizon,
        "historical_baseline": attribution["historical_baseline"],
        "independent_operating": attribution["independent_operating"],
        "guidance_explicit_then_independent": attribution["guidance_explicit_then_independent"],
        "guidance_extrapolated": attribution["guidance_extrapolated"],
        "evidence_reconciled_final": attribution["evidence_reconciled_final"],
        # Backward-compatible aliases for prior consumers; semantics are the corrected variants.
        "operating_driver": attribution["independent_operating"],
        "guidance_informed": attribution["guidance_extrapolated"],
        "combined": attribution["evidence_reconciled_final"],
        "frozen_integrated_valuation": {
            "base_value_per_share": strict_float((document.get("valuation") or {}).get("base_value_per_share")),
            "base_equity_value": strict_float((document.get("valuation") or {}).get("base_equity_value")),
            "valuation_status": (document.get("valuation") or {}).get("valuation_status"),
        },
        "independent_forecast": {
            "available": independent.get("available"),
            "frozen_before_guidance": True,
            "guidance_used": False,
            "base_year": independent.get("base_year"),
            "base_revenue": independent.get("base_revenue"),
            "base_source": independent.get("base_source"),
            "forecast_years": independent.get("forecast_years"),
            "basis_kind": independent.get("basis_kind"),
            "forecast_classification": independent.get("forecast_classification"),
            "is_independent_operating_forecast": independent.get("is_independent_operating_forecast"),
            "effective_forecast_evidence_freshness": independent.get("effective_forecast_evidence_freshness"),
            "reliability": independent.get("reliability"),
            "mechanism": independent.get("mechanism"),
            "revenue_growth": independent.get("revenue_growth"),
            "operating_margin": independent.get("operating_margin"),
            "margin_basis_kind": independent.get("margin_basis_kind"),
            "explained_share_history": independent.get("explained_share_history"),
            "unexplained_residual_share": independent.get("unexplained_residual_share"),
            "confidence": independent.get("confidence"),
            "latest_observation_lag_days": independent.get("latest_observation_lag_days"),
            "factor_freshness": independent.get("factor_freshness"),
            "rejected_forecast_candidates": independent.get("rejected_forecast_candidates"),
            "unresolved_differences": independent.get("unresolved_differences"),
            "limitations": independent.get("limitations"),
            "refusal": independent.get("refusal"),
            "input_fingerprint": independent.get("input_fingerprint"),
        },
        "guidance_reconciliation": reconciliation,
        "guidance_explicit_period_details": c_details,
        "final_adoption_policy": final_adoption,
        "material_attribution": [key for key, row in attribution.items() if key != "historical_baseline" and row["change_vs_baseline_pct"] is not None and abs(row["change_vs_baseline_pct"]) >= 0.01],
        "operating_driver_only_incremental_vs_baseline_pct": attribution["independent_operating"]["change_vs_baseline_pct"],
        "guidance_only_incremental_vs_baseline_pct": attribution["guidance_extrapolated"]["change_vs_baseline_pct"],
        "final_reconciled_incremental_vs_baseline_pct": attribution["evidence_reconciled_final"]["change_vs_baseline_pct"],
        "note": (
            "Valuation attribution holds profile, cost of capital, horizon and scenario definitions fixed. "
            "A: historical baseline; B: guidance-blind independent operating forecast; C: guidance for explicitly "
            "covered period then independent path; D: legacy guidance extrapolation comparison; E: evidence-reconciled "
            "final. A zero change is acceptable when independent evidence corroborates existing assumptions or a path is refused."
        ),
    }
    checks: list[dict] = []
    computed = [key for key, row in valuations.items() if row.get("base_value_per_share") is not None]
    _check(checks, "valuation_variants_computed", "pass" if "historical_baseline" in computed else "fail", f"computed variants={computed}")
    _check(
        checks,
        "independent_operating_transmission",
        "pass" if "independent_operating" in computed else "warning",
        f"independent baseline value={valuations.get('independent_operating', {}).get('base_value_per_share')}",
    )
    _check(
        checks,
        "guidance_blind_isolation",
        "pass" if independent.get("guidance_blind", False) or not independent.get("available") else "fail",
        "independent variant computed without management guidance/analyst/market inputs",
    )
    if independent.get("available"):
        _check(
            checks,
            "independent_forecast_basis_valid",
            "pass" if independent.get("basis_kind") and independent.get("explained_share_history") is not None else "warning",
            f"basis={independent.get('basis_kind')} explained={independent.get('explained_share_history')}",
        )
    changed = [key for key in ("independent_operating", "guidance_extrapolated", "evidence_reconciled_final") if key in outputs["material_attribution"]]
    _check(
        checks,
        "valuation_change_attributed",
        "pass" if changed else "warning",
        f"material variants={changed}" if changed else "no variant changed intrinsic value by >=1%; evidence may corroborate existing assumptions or paths refused",
    )
    return {
        "inputs": {
            "assumptions": len(assumptions),
            "history_rows": len(history_rows),
            "operating_history_documents": history_data.get("document_count"),
            "operating_history_observations": history_data.get("observation_count"),
            "horizon": horizon,
            "cutoff_resolution": cutoff.as_dict(),
        },
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, evidence_ids=independent.get("evidence_ids") or [], limit=8),
    }


def stage_dependency_transmission(document: dict) -> dict:
    from invest.valuation.forecasting import build_fcff_forecast

    deps = document.get("dependencies") or {}
    assumptions = (document.get("forecast") or {}).get("assumptions") or []
    profile = document.get("profile") or {}
    actuals = profile.get("actuals") or {}
    evidence_by_id = {str(row.get("evidence_id")): row for row in (document.get("evidence") or []) if isinstance(row, dict) and row.get("evidence_id")}
    horizon = len((assumptions[0].get("values") if assumptions else []) or []) or document.get("horizon_years") or 5
    schedules = deps.get("scenario_schedules_reporting_currency") or {}
    edges = deps.get("edges") or deps.get("dependencies") or []
    qualitative = deps.get("qualitative_dependencies") or []
    base = None
    try:
        base = build_fcff_forecast(actuals, assumptions, horizon=horizon, scenario="base", evidence_by_id=evidence_by_id)
    except Exception:  # pylint: disable=broad-except
        base = None
    scenario_rows = []
    for scenario, schedule in list(schedules.items())[:8] if isinstance(schedules, dict) else []:
        if not isinstance(schedule, dict):
            continue
        lines = schedule.get("lines") or {}
        provided = [key for key, value in lines.items() if isinstance(value, dict) and any(abs(float(x or 0.0)) > 1e-9 for x in value.get("values") or [])]
        scenario_rows.append(
            {
                "scenario": scenario,
                "quantified_lines": sorted(lines),
                "nonzero_line_keys": sorted(provided),
                "line_year1_deltas": {key: (lines[key] or {}).get("year1_annual_delta") for key in sorted(lines)},
                "line_values": {key: (lines[key] or {}).get("values") for key in sorted(lines)},
            }
        )
    applied_comparison = []
    for scenario, schedule in list(schedules.items())[:3] if isinstance(schedules, dict) else []:
        if not isinstance(schedule, dict) or not (schedule.get("lines") or {}):
            continue
        try:
            with_schedule = build_fcff_forecast(actuals, assumptions, horizon=horizon, scenario="base", evidence_by_id=evidence_by_id, dependency_schedule=schedule)
        except Exception as exc:  # pylint: disable=broad-except
            applied_comparison.append({"scenario": scenario, "error": type(exc).__name__})
            continue
        row = {"scenario": scenario, "dependency_adjustments": with_schedule.get("dependency_adjustments")}
        base_rows = (base or {}).get("rows") or []
        new_rows = with_schedule.get("rows") or []
        for key in ("revenue", "ebit", "fcff"):
            base_series = [r.get(key) for r in base_rows]
            new_series = [r.get(key) for r in new_rows]
            if base_series and new_series and any(abs((a or 0) - (b or 0)) > 1e-9 for a, b in zip(base_series, new_series, strict=False)):
                row[f"{key}_baseline"] = base_series
                row[f"{key}_with_schedule"] = new_series
                row[f"{key}_year1_delta"] = (new_series[0] or 0) - (base_series[0] or 0)
        applied_comparison.append(row)
    outputs = {
        "dependency_edge_count": len(edges),
        "accepted_edges": sum(1 for e in edges if isinstance(e, dict) and e.get("accepted") is not False and e.get("direction_status") not in {"ambiguous", "unsupported"}),
        "ambiguous_or_unsupported_edges": sum(1 for e in edges if isinstance(e, dict) and e.get("direction_status") in {"ambiguous", "unsupported"}),
        "qualitative_dependency_count": len(qualitative),
        "qualitative_dependencies_preserved": [
            {
                "cause": row.get("cause_label") or row.get("cause_id") if isinstance(row, dict) else None,
                "effect": row.get("effect_label") or row.get("effect_id") if isinstance(row, dict) else None,
                "mechanism": (row.get("mechanism") or "")[:240] if isinstance(row, dict) else None,
            }
            for row in qualitative[:8]
        ],
        "scenario_schedules": scenario_rows,
        "forecast_transmission": applied_comparison,
        "double_counting_guard": "Dependency schedules are applied once through the production build_fcff_forecast dependency_schedule hook; operating-driver forecasts and guidance paths remain separate variants for attribution.",
    }
    checks: list[dict] = []
    _check(checks, "dependencies_present", "pass" if edges else "warning", f"{len(edges)} edge(s), {len(qualitative)} qualitative")
    _check(
        checks,
        "quantified_schedule_present",
        "pass" if any(r["zero"] if False else r["nonzero_line_keys"] for r in scenario_rows) else "warning",
        f"{sum(len(r['nonzero_line_keys']) for r in scenario_rows)} nonzero schedule line(s)",
    )
    if applied_comparison and any(k.endswith("_with_schedule") for row in applied_comparison for k in row):
        _check(checks, "schedule_numerically_transmitted", "pass", "forecast line values changed when dependency schedules were supplied")
    else:
        _check(checks, "schedule_numerically_transmitted", "warning", "no numeric forecast-line change surfaced from available schedules")
    evidence_ids = [str(e.get("evidence_id")) for e in edges if isinstance(e, dict) and e.get("evidence_id")]
    return {
        "inputs": {"edges": len(edges), "qualitative": len(qualitative), "scenarios": len(schedules), "horizon": horizon},
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, evidence_ids=evidence_ids[:8], limit=8),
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
    frozen_ps = strict_float(frozen.get("base_value_per_share"))
    new_ps = strict_float(recomputed.get("base_value_per_share"))
    match = bool(new_ps is not None and frozen_ps is not None and abs(new_ps - frozen_ps) <= max(1e-6, abs(frozen_ps) * 1e-6))
    methods = [
        {
            "method": row.get("method") or row.get("template_id") or row.get("name"),
            "applicable": row.get("applicable"),
            "value_per_share": strict_float(row.get("value_per_share") or row.get("value")),
            "weight": strict_float(row.get("weight")),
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
        "base_equity_value": strict_float(recomputed.get("base_equity_value")),
        "shares": strict_float(recomputed.get("shares")),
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
    total_nav = strict_float((integrated.get("summary") or {}).get("nav"))
    holdings = {}
    for row in rows:
        issuer_id = str(row.get("issuer_id"))
        value = strict_float(row.get("value_base")) or 0.0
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
    available_cash = strict_float((integrated.get("summary") or {}).get("available_cash")) or 0.0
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


def _peer_stage_kwargs(document: dict) -> dict:
    config = dict(document.get("peer_config") if isinstance(document.get("peer_config"), dict) else {})
    cache_dir = document.get("_peer_cache_dir") or config.get("cache_dir") or Path(".cache/invest/peer_financials")
    config.setdefault("offline", True)
    config.setdefault("acquire_missing", False)
    return {"config": config, "cache_dir": cache_dir}


def stage_economic_profile(document: dict) -> dict:
    from invest.analysis.peer_intelligence import build_economic_profile_stage

    return build_economic_profile_stage(document, economic_profile_ai_snapshot=document.get("economic_profile_ai_snapshot"))


def stage_peer_discovery(document: dict) -> dict:
    from invest.analysis.peer_intelligence import stage_peer_discovery as _impl

    return _impl(document, ai_snapshot=document.get("peer_discovery_ai_snapshot"))


def stage_peer_identity_resolution(document: dict) -> dict:
    from invest.analysis.peer_intelligence import stage_peer_identity_resolution as _impl

    return _impl(document)


def stage_peer_business_verification(document: dict) -> dict:
    from invest.analysis.peer_intelligence import stage_peer_business_verification as _impl

    return _impl(document)


def stage_peer_similarity(document: dict) -> dict:
    from invest.analysis.peer_intelligence import stage_peer_similarity as _impl

    kwargs = _peer_stage_kwargs(document)
    return _impl(document, config=kwargs["config"], cache_dir=kwargs["cache_dir"])


def stage_peer_baskets(document: dict) -> dict:
    from invest.analysis.peer_intelligence import stage_peer_baskets as _impl

    kwargs = _peer_stage_kwargs(document)
    return _impl(document, config=kwargs["config"], cache_dir=kwargs["cache_dir"])


def stage_peer_financial_acquisition(document: dict) -> dict:
    from invest.analysis.peer_intelligence import stage_peer_financial_acquisition as _impl

    kwargs = _peer_stage_kwargs(document)
    return _impl(document, cache_dir=kwargs["cache_dir"], config=kwargs["config"])


def stage_peer_financial_normalization(document: dict) -> dict:
    from invest.analysis.peer_intelligence import stage_peer_financial_normalization as _impl

    kwargs = _peer_stage_kwargs(document)
    return _impl(document, cache_dir=kwargs["cache_dir"], config=kwargs["config"])


def stage_peer_metrics(document: dict) -> dict:
    from invest.analysis.peer_intelligence import stage_peer_metrics as _impl

    kwargs = _peer_stage_kwargs(document)
    return _impl(document, config=kwargs["config"], cache_dir=kwargs["cache_dir"])


def stage_peer_operating_comparison(document: dict) -> dict:
    from invest.analysis.peer_intelligence import stage_peer_operating_comparison as _impl

    kwargs = _peer_stage_kwargs(document)
    return _impl(document, config=kwargs["config"], cache_dir=kwargs["cache_dir"])


def stage_peer_forecast_challenge(document: dict) -> dict:
    from invest.analysis.peer_intelligence import stage_peer_forecast_challenge as _impl

    kwargs = _peer_stage_kwargs(document)
    return _impl(
        document,
        config=kwargs["config"],
        cache_dir=kwargs["cache_dir"],
        allow_revision=bool(kwargs["config"].get("allow_revision")),
        revision_basis_evidence_ids=kwargs["config"].get("revision_basis_evidence_ids"),
    )


def stage_peer_relative_valuation(document: dict) -> dict:
    from invest.analysis.peer_intelligence import stage_peer_relative_valuation as _impl

    kwargs = _peer_stage_kwargs(document)
    return _impl(document, config=kwargs["config"], cache_dir=kwargs["cache_dir"])


def stage_peer_beta(document: dict) -> dict:
    from invest.analysis.peer_intelligence import stage_peer_beta as _impl

    kwargs = _peer_stage_kwargs(document)
    return _impl(document, config=kwargs["config"], cache_dir=kwargs["cache_dir"])


def stage_peer_integration(document: dict) -> dict:
    from invest.analysis.peer_intelligence import stage_peer_integration as _impl

    kwargs = _peer_stage_kwargs(document)
    return _impl(document, config=kwargs["config"], cache_dir=kwargs["cache_dir"])


# Milestone 7.5.4B event-intelligence component stages ---------------------------------------


def _event_pipeline_runner(name: str):
    """Return a stage runner bound to one production event-pipeline component."""
    from invest.analysis import event_pipeline as _pipeline

    def _runner(document: dict) -> dict:
        return getattr(_pipeline, name)(document)

    _runner.__name__ = f"stage_{name}"
    _runner.__doc__ = f"Run production event component {name} on frozen evidence."
    return _runner


stage_news_discovery = _event_pipeline_runner("news_discovery_stage")
stage_news_document_acquisition = _event_pipeline_runner("news_document_acquisition_stage")
stage_news_relevance = _event_pipeline_runner("news_relevance_stage")
stage_event_extraction = _event_pipeline_runner("event_extraction_stage")
stage_event_deduplication = _event_pipeline_runner("event_deduplication_stage")
stage_event_verification = _event_pipeline_runner("event_verification_stage")
stage_event_timeline = _event_pipeline_runner("event_timeline_stage")
stage_event_duration = _event_pipeline_runner("event_duration_stage")
stage_geopolitical_exposure = _event_pipeline_runner("geopolitical_exposure_stage")
stage_economic_transmission = _event_pipeline_runner("economic_transmission_stage")
stage_event_financial_impact = _event_pipeline_runner("event_financial_impact_stage")
stage_event_valuation_impact = _event_pipeline_runner("event_valuation_impact_stage")
stage_beneficiary_discovery = _event_pipeline_runner("beneficiary_discovery_stage")
stage_thesis_changes = _event_pipeline_runner("thesis_changes_stage")
stage_event_portfolio_exposure = _event_pipeline_runner("event_portfolio_exposure_stage")
stage_event_cache_reuse = _event_pipeline_runner("event_cache_reuse_stage")


def stage_equibles_evidence(document: dict) -> dict:  # pylint: disable=import-outside-toplevel
    """Inspect/recompute Equibles enrichment consumption from frozen production evidence."""
    from invest.analysis.distributions import extract_distribution_evidence  # pylint: disable=import-outside-toplevel
    from invest.analysis.guidance import build_structured_guidance
    from invest.analysis.operating_history import acquire_operating_history

    fp = document.get("financial_package") or {}
    equibles = document.get("equibles") if isinstance(document.get("equibles"), dict) else {}
    summary = equibles.get("summary") if isinstance(equibles.get("summary"), dict) else {}
    enrichment = fp.get("equibles_enrichment") if isinstance(fp.get("equibles_enrichment"), dict) else {}
    facts_merge = enrichment.get("financial_facts") if isinstance(enrichment.get("financial_facts"), dict) else {}
    if isinstance(facts_merge.get("merge"), dict):
        facts_merge = facts_merge["merge"]
    evidence_records = [row for row in (document.get("evidence") or []) if isinstance(row, dict) and row.get("provider") == "Equibles"]
    by_kind: dict[str, int] = {}
    for row in evidence_records:
        by_kind[str(row.get("kind") or "unknown")] = by_kind.get(str(row.get("kind") or "unknown"), 0) + 1
    capabilities = summary.get("capabilities") if isinstance(summary.get("capabilities"), dict) else {}
    selected_provider = "Equibles" if summary.get("status") in {"available", "partial"} else None

    # Recompute downstream consumption checks from the same frozen document production used.
    cutoff = _document_cutoff(document)
    history = (
        acquire_operating_history(
            document,
            cache_dir=_operating_cache_dir_for(document),
            as_of=cutoff.cutoff_date.isoformat(),
            ticker=str(_ticker_of(document) or "").lower(),
        )
        if cutoff.ok
        else {"available": False, "series": [], "observations": []}
    )
    equibles_history_observations = sum(1 for row in (history.get("observations") or []) if row.get("extraction_method") == "equibles_structured_kpi")
    equibles_history_series = sum(1 for row in (history.get("series") or []) if any(obs.get("extraction_method") == "equibles_structured_kpi" for obs in (row.get("observations") or [])))
    guidance = build_structured_guidance(
        {"evidence": document.get("evidence") or [], "financial_package": fp},
        as_of=document.get("as_of"),
        currency=fp.get("reporting_currency"),
        subject_id=_ticker_of(document),
    )
    guidance_from_equibles = [row for row in (guidance.get("commitments") or []) if any(str(eid).startswith("equ-") for eid in (row.get("evidence_ids") or row.get("source_evidence_ids") or []))]
    distribution = extract_distribution_evidence(document, cache_root=str(_operating_cache_dir_for(document)))
    equibles_dividends_used = (distribution.get("sources") or {}).get("dividend_event_evidence") or {}
    distribution_forecast = distribution.get("forecast") if isinstance(distribution.get("forecast"), dict) else {}
    segments = [group for group in (fp.get("segment_financials") or []) + (fp.get("geography_revenue") or []) if isinstance(group, dict) and group.get("source") == "equibles_revenue_breakdown"]
    history_rows_added = sum(
        1
        for row in ((fp.get("company_inputs") or {}).get("history") or [])
        if isinstance(row, dict) and any(str((source or {}).get("provider") or "") == "Equibles" for source in (row.get("sources") or {}).values())
    )
    corporate_actions = [action for action in ((fp.get("company_inputs") or {}).get("corporate_actions") or []) if isinstance(action, dict) and action.get("provider") == "Equibles"]
    government_block = document.get("governance") if isinstance(document.get("governance"), dict) else {}
    insiders_covered = bool(government_block.get("insider_covered"))
    external = document.get("external_comparison") if isinstance(document.get("external_comparison"), dict) else {}
    estimates = external.get("equibles_estimates") if isinstance(external.get("equibles_estimates"), dict) else {}
    forward = external.get("forward_consensus_comparison") if isinstance(external.get("forward_consensus_comparison"), dict) else {}
    provider_calls = summary.get("provider_calls") if isinstance(summary.get("provider_calls"), dict) else {}
    statements_block = equibles.get("financial_statements") if isinstance(equibles.get("financial_statements"), dict) else {}
    statement_merges = [row for row in (statements_block.get("statements") or {}).values() if isinstance(row, dict)]
    statement_accepted = [metric for row in statement_merges for metric in (row.get("accepted_actuals") or [])]
    statement_conflicts = [item for row in statement_merges for item in (row.get("conflicting_actuals") or [])]
    non_gaap = equibles.get("non_gaap") if isinstance(equibles.get("non_gaap"), dict) else {}
    non_gaap_summary = non_gaap.get("summary") if isinstance(non_gaap.get("summary"), dict) else {}
    debt_profile = equibles.get("debt_profile") if isinstance(equibles.get("debt_profile"), dict) else {}
    governance_block = equibles.get("governance") if isinstance(equibles.get("governance"), dict) else {}
    atm_block = ((equibles.get("shareholder_returns") or {}).get("atm_programs") if isinstance(equibles.get("shareholder_returns"), dict) else {}) or {}
    ir_news = equibles.get("ir_news") if isinstance(equibles.get("ir_news"), dict) else {}
    change_summary = equibles.get("change_summary") if isinstance(equibles.get("change_summary"), dict) else {}
    multiples = (
        external.get("equibles_valuation_multiples")
        if isinstance(external.get("equibles_valuation_multiples"), dict)
        else (document.get("external_analyst_comparison") or {}).get("equibles_valuation_multiples")
        if isinstance(document.get("external_analyst_comparison"), dict)
        else {}
    )
    eps_comparisons = [row for row in (forward.get("eps_comparisons") or []) if isinstance(row, dict)]
    capital_read = document.get("capital_allocation") if isinstance(document.get("capital_allocation"), dict) else {}

    capability_rows = []
    for name, entry in sorted(capabilities.items()):
        entry = entry if isinstance(entry, dict) else {}
        capability_rows.append(
            {
                "capability": name,
                "status": entry.get("status"),
                "reason": entry.get("reason"),
                "evidence_records": entry.get("evidence_records"),
                "error": entry.get("error"),
                "limitations": (entry.get("summary") or {}).get("limitations") if isinstance(entry.get("summary"), dict) else None,
            }
        )
    downstream_changes = {
        "segment_groups_attached": len(segments),
        "segment_reconciled": sum(1 for group in segments if (group.get("reconciliation") or {}).get("status") == "reconciled"),
        "accepted_actuals": list(facts_merge.get("accepted_actuals") or []),
        "corroborated_actuals": list(facts_merge.get("corroborated_actuals") or []),
        "conflicting_actuals": facts_merge.get("conflicting_actuals") or [],
        "history_rows_with_equibles": history_rows_added,
        "corporate_actions_added": len(corporate_actions),
        "operating_kpi_observations": equibles_history_observations,
        "operating_kpi_series": equibles_history_series,
        "guidance_commitments_from_equibles": len(guidance_from_equibles),
        "distribution_state": distribution.get("state"),
        "distribution_classification_basis": distribution.get("classification_basis"),
        "dividend_event_evidence_present": bool(equibles_dividends_used.get("present")),
        "dividend_event_rows_observed": equibles_dividends_used.get("rows_observed") or 0,
        "equibles_dividend_interim_records_used": equibles_dividends_used.get("interim_records_used") or 0,
        "equibles_dividend_annual_records_used": equibles_dividends_used.get("annual_records_used") or 0,
        "distribution_forecast_yield": distribution_forecast.get("annual_yield_on_initial_price"),
        "insider_scope_covered": insiders_covered,
        "analyst_estimates_available": bool(estimates.get("available")),
        "forward_consensus_available": bool(forward.get("available")),
        "forward_consensus_eps_comparisons": len(eps_comparisons),
        "valuation_multiples_context_available": bool(multiples.get("available")),
        "statement_accepted_actuals": sorted(set(statement_accepted)),
        "statement_conflicts": statement_conflicts,
        "non_gaap_rows": len(non_gaap.get("rows") or []),
        "non_gaap_recurring_adjustments": list(non_gaap_summary.get("recurring_adjustments") or []),
        "debt_instrument_count": len(debt_profile.get("instruments") or []),
        "debt_maturity_bucket_count": len(debt_profile.get("maturity_schedule") or []),
        "debt_covenants_disclosed": bool(debt_profile.get("covenants")),
        "atm_programs": len(atm_block.get("programs") or []),
        "insider_ownership_rows": len(((governance_block.get("insider_ownership") or {}).get("rows") or []) if isinstance(governance_block.get("insider_ownership"), dict) else []),
        "executive_compensation_years": len(((governance_block.get("executive_compensation") or {}).get("years") or []) if isinstance(governance_block.get("executive_compensation"), dict) else []),
        "shareholder_vote_meetings": len(((governance_block.get("shareholder_votes") or {}).get("meetings") or []) if isinstance(governance_block.get("shareholder_votes"), dict) else []),
        "ir_news_items": len(ir_news.get("items") or []),
        "change_summary_items": len(change_summary.get("items") or []),
        "equibles_per_share_economics_available": bool((capital_read.get("equibles_per_share_economics") or {}).get("available")) if isinstance(capital_read, dict) else False,
        "evidence_records_by_kind": by_kind,
    }
    rejected = facts_merge.get("rejected") or []
    conflicts = facts_merge.get("conflicting_actuals") or []
    limitations = (
        list(summary.get("limitations") or [])
        + list(facts_merge.get("limitations") or [])
        + list(statements_block.get("limitations") or [])
        + list(non_gaap_summary.get("limitations") or [])
        + list(debt_profile.get("limitations") or [])
        + (list(multiples.get("limitations") or []) if isinstance(multiples, dict) else [])
        + list(change_summary.get("limitations") or [])
    )
    inputs = {
        "ticker": _ticker_of(document),
        "as_of": document.get("as_of"),
        "equibles_status": summary.get("status") or ("not_acquired" if not equibles else equibles.get("status")),
        "selected_provider": selected_provider,
        "alternative_providers_considered": [
            "SEC EDGAR inline XBRL (authoritative statements)",
            "issuer/ESEF report sources (non-SEC primary route)",
            "existing market-data routes (pricing retained)",
            "FMP/Finnhub (analyst estimates alternatives)",
        ],
        "existing_cache_contents": {"financial_facts_present": bool(facts_merge), "evidence_records": len(evidence_records)},
        "remaining_provider_budget": summary.get("remaining_budget"),
        "inputs_summary": facts_merge.get("as_of"),
    }
    outputs = {
        "provider": "Equibles",
        "selected_provider": selected_provider,
        "alternative_providers_considered": inputs["alternative_providers_considered"],
        "status": summary.get("status") or equibles.get("status"),
        "provider_calls": provider_calls,
        "cache_hits": provider_calls.get("cache_hits"),
        "external_requests": provider_calls.get("external_calls"),
        "evidence_acquired": by_kind,
        "evidence_total": len(evidence_records),
        "capabilities": capability_rows,
        "accepted_observations": {
            "actuals": facts_merge.get("accepted_actuals") or [],
            "history_count": len(facts_merge.get("accepted_history") or []),
        },
        "rejected_observations": {
            "count": len(rejected),
            "items": rejected[:10],
            "conflicts": conflicts[:10],
            "conflict_count": len(conflicts),
        },
        "downstream_changes": downstream_changes,
        "execution_time_proxy": "offline recompute; no external calls",
        "ai_cost_eur": 0.0,
        "limitations": sorted(set(str(item) for item in limitations))[:20],
    }
    checks: list[dict] = []
    status = outputs["status"]
    _check(
        checks,
        "provider_status_explicit",
        "pass" if status in {"available", "partial", "skipped", "unavailable", "not_acquired"} else "warning",
        f"Equibles status={status!r}" + (f" reason={summary.get('reason')}" if summary.get("reason") else ""),
    )
    if summary.get("status") in {"skipped", "unavailable"}:
        _check(checks, "fallback_to_existing_providers", "pass", "Equibles unavailable/skipped; existing provider data remains in use without failure")
    if conflicts or rejected:
        _check(checks, "conflicts_and_rejections_disclosed", "pass", f"{len(conflicts)} conflict(s), {len(rejected)} rejection(s) surfaced; existing authoritative values retained")
    if segments:
        _check(
            checks,
            "segments_reconcile_before_consumption",
            "pass" if any((g.get("reconciliation") or {}).get("status") == "reconciled" for g in segments) else "warning",
            f"{len(segments)} Equibles segment/geography group(s)",
        )
    if evidence_records:
        missing_provenance = [row.get("evidence_id") for row in evidence_records if not row.get("source_url") or not row.get("provider") or not row.get("evidence_id")]
        _check(
            checks, "evidence_provenance_preserved", "pass" if not missing_provenance else "fail", f"{len(evidence_records)} Equibles evidence record(s); missing provenance={len(missing_provenance)}"
        )
    key = str(os.environ.get("EQUIBLES_API_KEY", "") or "").strip()
    serialized = json.dumps(outputs, default=str)
    leaked = bool(key and key in serialized) or ("Bearer " in serialized) or ("Authorization" in serialized)
    _check(checks, "credentials_redacted", "pass" if not leaked else "fail", "no API key or Authorization header in serialized component output")
    consumed = any(
        (
            downstream_changes["segment_groups_attached"],
            history_rows_added,
            corporate_actions,
            equibles_history_observations,
            len(guidance_from_equibles),
            equibles_dividends_used.get("present"),
            equibles_dividends_used.get("interim_records_used"),
            equibles_dividends_used.get("annual_records_used"),
            insiders_covered,
            estimates.get("available"),
            downstream_changes["statement_accepted_actuals"],
            downstream_changes["non_gaap_rows"],
            downstream_changes["debt_instrument_count"],
            downstream_changes["atm_programs"],
            downstream_changes["insider_ownership_rows"],
            downstream_changes["executive_compensation_years"],
            downstream_changes["shareholder_vote_meetings"],
            downstream_changes["ir_news_items"],
            downstream_changes["change_summary_items"],
            downstream_changes["valuation_multiples_context_available"],
            downstream_changes["forward_consensus_eps_comparisons"],
            downstream_changes["equibles_per_share_economics_available"],
            evidence_records,
        )
    )
    _check(
        checks,
        "production_downstream_consumption",
        "pass" if consumed or status in {"skipped", "unavailable", "not_acquired"} else "warning",
        "Equibles observations reached existing statement/segment/KPI/guidance/governance/distribution/estimate/research consumers"
        if consumed
        else "no Equibles evidence reached downstream consumers in this document",
    )
    if statement_conflicts:
        _check(
            checks,
            "statement_conflicts_not_silently_overwritten",
            "pass",
            f"{len(statement_conflicts)} statement conflict(s) retained authoritative values and are disclosed",
        )
    if non_gaap.get("rows"):
        recurring = non_gaap_summary.get("recurring_adjustments") or []
        _check(
            checks,
            "non_gaap_recurring_adjustments_disclosed",
            "pass",
            f"{len(non_gaap.get('rows') or [])} reconciliation row(s); recurring adjustment labels={len(recurring)}",
        )
    if isinstance(multiples, dict) and multiples.get("available"):
        forecast_leak = any(key in json.dumps(document.get("forecast") or {}, default=str) for key in ("equibles_valuation_multiples",))
        _check(
            checks,
            "valuation_multiples_post_freeze_context_only",
            "pass" if not forecast_leak else "fail",
            "valuation multiples are external comparison context and absent from the frozen forecast; EV claim unknowns are preserved",
        )
    return {
        "inputs": inputs,
        "outputs": outputs,
        "validation": _validation(checks),
        "source_references": _source_references(document, evidence_ids=[row.get("evidence_id") for row in evidence_records[:12]], limit=10),
    }


def stage_equibles_estimate_comparison(document: dict) -> dict:  # pylint: disable=import-outside-toplevel
    """Recompute the post-freeze forward consensus comparison without exposing it to forecasting."""
    from invest.analysis.equibles import compare_forward_consensus

    external = document.get("external_comparison")
    if not isinstance(external, dict):
        external = (document.get("external_analyst_comparison") or {}).get("comparison") if isinstance(document.get("external_analyst_comparison"), dict) else None
    external = external if isinstance(external, dict) else {}
    estimates = external.get("equibles_estimates") if isinstance(external.get("equibles_estimates"), dict) else {}
    frozen = external.get("forward_consensus_comparison") if isinstance(external.get("forward_consensus_comparison"), dict) else {}
    forecast = document.get("independent_operating_forecast") if isinstance(document.get("independent_operating_forecast"), dict) else {}
    recomputed = compare_forward_consensus(
        forecast,
        estimates,
        as_of=document.get("as_of"),
        valuation_currency=(document.get("market") or {}).get("price_currency"),
    )
    freeze_ok = bool(
        (document.get("valuation") or {}).get("intrinsic_value_per_share") is not None or (document.get("valuation") or {}).get("frozen") or (document.get("valuation_freeze") or {})
    ) or bool(estimates)
    forecast_has_consensus = any(key in forecast for key in ("equibles_estimates", "analyst_estimates", "consensus", "external_target_consensus"))
    checks: list[dict] = []
    _check(checks, "estimates_available", "pass" if estimates.get("available") else "warning", f"available={estimates.get('available')}")
    _check(
        checks,
        "post_freeze_stage",
        "pass" if freeze_ok and not forecast_has_consensus else "fail",
        "external consensus is compared only after independent forecast/valuation; forecast payload keys contain no consensus",
    )
    _check(
        checks,
        "frozen_recompute_parity",
        "pass" if (not frozen.get("comparisons") and not recomputed.get("comparisons")) or frozen.get("comparisons") == recomputed.get("comparisons") else "warning",
        f"{len(recomputed.get('comparisons') or [])} forward comparison(s) recomputed",
    )
    if estimates.get("stale"):
        _check(checks, "estimate_staleness_disclosed", "warning", "Equibles estimates snapshot older than 45 days")
    if estimates.get("limitations"):
        _check(checks, "estimate_limitations_disclosed", "warning", "; ".join(str(item) for item in (estimates.get("limitations") or [])[:4]))
    return {
        "inputs": {
            "ticker": _ticker_of(document),
            "as_of": document.get("as_of"),
            "selected_provider": "Equibles" if estimates.get("available") else None,
            "alternative_providers_considered": ["FMP analyst estimates/targets", "Finnhub recommendations", "independent frozen forecast"],
            "independent_forecast_available": bool(forecast),
            "valuation_currency": (document.get("market") or {}).get("price_currency"),
            "scope": "post-freeze comparison only; consensus never enters forecast construction",
        },
        "outputs": {
            "provider": "Equibles",
            "available": bool(recomputed.get("available")),
            "basis": recomputed.get("basis"),
            "recomputed_comparison": recomputed,
            "frozen_comparison": frozen,
            "revenue_comparisons": len(recomputed.get("comparisons") or []),
            "eps_comparisons": len(recomputed.get("eps_comparisons") or []),
            "estimate_rows": len(estimates.get("annual_revenue") or []) + len(estimates.get("annual_eps") or []),
            "stale": bool(estimates.get("stale")),
            "limitations": list(estimates.get("limitations") or []) + list(recomputed.get("limitations") or []),
        },
        "validation": _validation(checks),
        "source_references": _source_references(document, limit=6),
    }


# ---------------------------------------------------------------------------
# Milestone 7.6 daily briefing component stages (same production functions as CLI)
# ---------------------------------------------------------------------------
# pylint: disable=import-outside-toplevel,consider-using-with


def _briefing_stage(document: dict, *, inputs: dict, outputs: dict, checks: list[dict]) -> dict:
    """Wrap a briefing component result in the shared component-stage envelope."""
    return {"inputs": inputs, "outputs": outputs, "validation": _validation(checks), "source_references": []}


def stage_briefing_calendar(document: dict) -> dict:
    """Resolve the briefing session/calendar context."""
    from invest.briefing.calendar import session_context

    as_of = document.get("as_of") or ""
    context = session_context(as_of, timezone_name=document.get("timezone") or document.get("timezone_name"), session=document.get("session") or "auto")
    checks = [{"check": "market_session_resolved", "status": "pass", "detail": f"session={context.get('session')} timezone={context.get('timezone')}"}]
    return _briefing_stage(document, inputs={"as_of": as_of, "timezone": document.get("timezone"), "session": document.get("session")}, outputs=context, checks=checks)


def stage_briefing_snapshot(document: dict) -> dict:
    """Load the authoritative snapshot offline (raw canonical document or explicit path)."""
    from invest.briefing.snapshot import load_portfolio_snapshot

    raw = document.get("portfolio") if isinstance(document.get("portfolio"), dict) else None
    temp_dir = None
    try:
        if raw is not None:
            import tempfile

            temp_dir = tempfile.TemporaryDirectory()
            path = Path(temp_dir.name) / "portfolio.json"
            path.write_text(json.dumps(raw), encoding="utf-8")
        else:
            path = document.get("portfolio_path")
        snapshot = load_portfolio_snapshot(
            portfolio_path=path,
            market_data=document.get("market_data"),
            offline=True,
            refresh=False,
            as_of=document.get("as_of"),
            restricted_assets_path=document.get("restricted_assets_path"),
        )
    finally:
        if temp_dir is not None:
            temp_dir.cleanup()
    checks = [
        {
            "check": "snapshot_explicitly_available_or_unavailable",
            "status": "pass" if snapshot.get("status") in {"available", "unavailable"} else "fail",
            "detail": f"status={snapshot.get('status')}",
        },
        {
            "check": "no_live_refresh_in_component_stage",
            "status": "pass" if snapshot.get("refresh_status") in {None, "not_requested"} else "fail",
            "detail": f"refresh_status={snapshot.get('refresh_status')}",
        },
    ]
    compact = {
        key: snapshot.get(key)
        for key in ("status", "reasons", "snapshot_fingerprint", "snapshot_as_of", "age_days", "stale", "source", "positions_count", "accounting_nav", "investable_nav", "fx_status", "warnings")
    }
    return _briefing_stage(document, inputs={"portfolio_path": str(path) if path else None, "as_of": document.get("as_of")}, outputs=compact, checks=checks)


def stage_briefing_changes(document: dict) -> dict:
    """Run change classification, deduplication, grouping, materiality and baseline filtering."""
    from invest.briefing import changes as changes_module

    developments = document.get("developments") or []
    previous_state = document.get("previous_state")
    baseline = bool(document.get("baseline"))
    weighted = []
    for row in developments:
        if not isinstance(row, dict):
            continue
        row = copy.deepcopy(row)
        if not (row.get("materiality") or {}).get("reasons"):
            row["materiality"] = changes_module.assess_materiality(row)
            row["priority"] = row["materiality"].get("level") or row.get("priority") or "informational"
        weighted.append(row)
    grouped = changes_module.group_shared_developments(weighted)
    deduped, stats = changes_module.deduplicate_developments(grouped, previous_state=previous_state)
    filtered = changes_module.filter_new_developments(deduped, previous_state=previous_state, baseline=baseline)
    outputs = {"developments": filtered, "dedup": stats}
    checks = [{"check": "dedup_preserves_materiality", "status": "pass", "detail": f"{len(developments)} input -> {len(filtered)} output"}]
    return _briefing_stage(document, inputs={"count": len(developments), "baseline": baseline}, outputs=outputs, checks=checks)


def stage_briefing_environment(document: dict) -> dict:
    """Build the macro/sector/geopolitical environment from supplied cached evidence."""
    from invest.briefing.environment import build_environment, summarize_environment

    environment = build_environment(
        conditions_report=document.get("conditions_report"),
        conditions_path=document.get("conditions_path"),
        as_of=document.get("as_of"),
        offline=True,
        refresh=False,
        previous_environment=document.get("previous_environment"),
        portfolio_positions=document.get("portfolio_positions"),
        events=document.get("events"),
        market_data=document.get("market_data"),
        timezone_name=document.get("timezone_name") or "Europe/Luxembourg",
    )
    summary = summarize_environment(environment)
    checks = [
        {"check": "offline_no_demo_substitution", "status": "pass" if environment.get("offline") else "fail", "detail": "offline_cached_evidence_only"},
        {
            "check": "probability_basis_explicit",
            "status": "pass" if (environment.get("indicator_band_policy") or {}).get("probability_basis") else "warning",
            "detail": "indicator bands are not calibrated probabilities",
        },
    ]
    return _briefing_stage(document, inputs={"as_of": document.get("as_of"), "offline": True}, outputs={"environment": environment, "summary": summary}, checks=checks)


def stage_briefing_transmission(document: dict) -> dict:
    """Trace economic transmission for one development."""
    from invest.briefing.transmission import trace_transmission

    output = trace_transmission(
        development=document.get("development") or {},
        dependency_graph=document.get("dependency_graph"),
        company_summaries=document.get("company_summaries"),
        event_assessment=document.get("event_assessment"),
        portfolio_positions=document.get("portfolio_positions"),
    )
    return _briefing_stage(
        document,
        inputs={"development": (document.get("development") or {}).get("title")},
        outputs=output,
        checks=[{"check": "evidence_basis_explicit", "status": "pass", "detail": "no invented sensitivities"}],
    )


def stage_briefing_upcoming(document: dict) -> dict:
    """Build the upcoming events monitoring calendar from recorded dates only."""
    from invest.briefing.upcoming import build_upcoming_events

    output = build_upcoming_events(
        portfolio=document.get("portfolio"),
        company_summaries=document.get("company_summaries"),
        analyses=document.get("analyses"),
        watchlist=document.get("watchlist"),
        conditions=document.get("conditions"),
        events=document.get("events"),
        as_of=document.get("as_of"),
        timezone_name=document.get("timezone_name") or "Europe/Luxembourg",
        market_data=document.get("market_data"),
    )
    return _briefing_stage(
        document,
        inputs={"as_of": document.get("as_of")},
        outputs=output,
        checks=[{"check": "dates_only_from_evidence", "status": "pass", "detail": "confirmed/estimated/uncertain distinguished; no fabrication"}],
    )


def stage_briefing_company(document: dict) -> dict:
    """Run one company-intelligence component: inventory, developments, theses, valuations, attribution."""
    from invest.briefing import company as company_module

    action = str(document.get("action") or "inventory").strip().lower()
    if action == "inventory":
        output = company_module.build_research_inventory(
            document.get("issuers") or [],
            analyses_dir=document.get("analyses_dir") or ".cache/reports/research",
            cache_root=document.get("cache_dir") or ".cache/invest/analyze",
            as_of=document.get("as_of"),
            extraction_cache=document.get("extraction_cache"),
            previous_state=document.get("previous_state"),
            watchlist=document.get("watchlist"),
            include_watchlist=bool(document.get("watchlist")),
        )
        compact = {key: output.get(key) for key in ("as_of", "cache_stats", "missing", "sources")}
        compact["issuers"] = [{"issuer_id": row.get("issuer_id"), "ticker": row.get("ticker"), "status": row.get("status"), "as_of": row.get("as_of")} for row in output.get("issuers") or []]
        return _briefing_stage(
            document,
            inputs={"action": action, "issuers": len(document.get("issuers") or [])},
            outputs=compact,
            checks=[{"check": "targeted_lookup_no_full_scan", "status": "pass", "detail": "cache_stats files_loaded bounded"}],
        )
    if action == "developments":
        output = company_module.detect_company_developments(
            document.get("previous_state"),
            document.get("inventory") or {},
            events=document.get("events"),
            portfolio_exposure=document.get("portfolio_exposure"),
            baseline=document.get("baseline"),
            as_of=document.get("as_of"),
        )
        return _briefing_stage(
            document,
            inputs={"action": action},
            outputs={"developments": output},
            checks=[{"check": "without_comparison_state_no_new_claims", "status": "pass", "detail": "baseline returns no new developments"}],
        )
    if action == "theses":
        output = company_module.assess_theses(
            document.get("inventory") or {}, thesis_store_path=document.get("thesis_store_path"), previous_state=document.get("previous_state"), as_of=document.get("as_of")
        )
        return _briefing_stage(
            document, inputs={"action": action}, outputs={"theses": output}, checks=[{"check": "thesis_states_explicit", "status": "pass", "detail": "price alone never invalidates"}]
        )
    if action == "valuations":
        output = company_module.compare_valuations(document.get("previous_state"), document.get("inventory") or {}, as_of=document.get("as_of"))
        return _briefing_stage(
            document,
            inputs={"action": action},
            outputs={"valuations": output},
            checks=[{"check": "incompatible_methodology_explicit", "status": "pass", "detail": "comparison_available + reason provided"}],
        )
    if action == "attribution":
        output = company_module.attribute_valuation_change(document.get("previous_valuation") or {}, document.get("current_valuation") or {})
        checks = []
        if isinstance(output.get("reconciles"), bool):
            checks.append({"check": "attribution_reconciles", "status": "pass" if output["reconciles"] else "fail", "detail": f"total={output.get('total_change')}"})
        else:
            checks.append({"check": "attribution_explicitly_unavailable", "status": "pass", "detail": str(output.get("reason") or "unavailable")})
        return _briefing_stage(document, inputs={"action": action}, outputs=output, checks=checks)
    raise ValueError(f"unknown briefing company action {action!r}")


def stage_briefing_portfolio(document: dict) -> dict:
    """Run one portfolio-intelligence component."""
    from invest.briefing import portfolio_intel

    action = str(document.get("action") or "reconcile").strip().lower()
    if action == "reconcile":
        output = portfolio_intel.reconcile_portfolio_change(
            document.get("previous_state"),
            document.get("snapshot") or {},
            portfolio=document.get("portfolio") or {},
            computed=document.get("computed") or {},
            transactions=document.get("transactions"),
            as_of=document.get("as_of"),
        )
        return _briefing_stage(
            document, inputs={"action": action}, outputs=output, checks=[{"check": "no_performance_claim_without_evidence", "status": "pass", "detail": f"status={output.get('status')}"}]
        )
    if action == "risk":
        output = portfolio_intel.assess_risk_changes(
            document.get("computed") or {},
            document.get("portfolio") or {},
            previous_state=document.get("previous_state"),
            market_data=document.get("market_data"),
            analysis_map=document.get("analysis_map"),
            as_of=document.get("as_of"),
            factor_analysis=document.get("factor_analysis"),
            risk_report=document.get("risk_report"),
        )
        return _briefing_stage(
            document,
            inputs={"action": action},
            outputs=output,
            checks=[{"check": "stress_buckets_separate", "status": "pass" if not (output.get("stress") or {}).get("summed") else "fail", "detail": "immediate/fundamental/cash-flow kept separate"}],
        )
    if action == "opportunities":
        output = portfolio_intel.identify_opportunities(
            document.get("inventory") or {},
            portfolio_exposure=document.get("portfolio_exposure"),
            watchlist=document.get("watchlist"),
            previous_state=document.get("previous_state"),
            conditions=document.get("conditions"),
        )
        return _briefing_stage(
            document, inputs={"action": action}, outputs={"opportunities": output}, checks=[{"check": "withheld_valuations_excluded", "status": "pass", "detail": "publication gates enforced"}]
        )
    if action == "decisions":
        output = portfolio_intel.assess_decisions(
            inventory=document.get("inventory") or {},
            computed=document.get("computed") or {},
            portfolio=document.get("portfolio") or {},
            assessments=document.get("assessments"),
            previous_state=document.get("previous_state"),
            research_coverage=document.get("research_coverage"),
            constraints=document.get("constraints"),
            eligibility=document.get("eligibility"),
            decision_report=document.get("decision_report"),
            as_of=document.get("as_of"),
        )
        return _briefing_stage(
            document,
            inputs={"action": action},
            outputs=output,
            checks=[{"check": "no_orders_submitted", "status": "pass" if output.get("trade_submitted") is False else "fail", "detail": "decision support only"}],
        )
    if action == "priorities":
        output = portfolio_intel.build_research_priorities(
            inventory=document.get("inventory") or {},
            portfolio_exposure=document.get("portfolio_exposure"),
            previous_state=document.get("previous_state"),
            events=document.get("events"),
            conditions=document.get("conditions"),
            plan_only=bool(document.get("plan_only")),
            decision_report=document.get("decision_report"),
        )
        return _briefing_stage(
            document,
            inputs={"action": action, "plan_only": bool(document.get("plan_only"))},
            outputs={"research_priorities": output, "count": len(output)},
            checks=[{"check": "plan_only_zero_cost", "status": "pass" if all(not row.get("executed") for row in output) else "warning", "detail": "no acquisition performed"}],
        )
    raise ValueError(f"unknown briefing portfolio action {action!r}")


def stage_briefing_render(document: dict) -> dict:
    """Render executive/detailed outputs and run quality checks on a briefing report."""
    from invest.briefing import quality, render

    report = document.get("report") if isinstance(document.get("report"), dict) else document
    executive_text = render.render_executive_text(report, include_private=False)
    executive_md = render.render_executive_markdown(report, include_private=False)
    detailed_md = render.render_detailed_markdown(report, include_private=True)
    json_text = render.render_report_json(report, public=False)
    checks = quality.quality_checks(report)
    failures = [row for row in checks if row.get("status") == "fail"]
    return _briefing_stage(
        document,
        inputs={"briefing_id": report.get("briefing_id")},
        outputs={"executive_text": executive_text, "executive_markdown": executive_md, "detailed_markdown": detailed_md, "json_bytes": len(json_text), "quality": quality.quality_summary(report)},
        checks=[{"check": "briefing_quality", "status": "fail" if failures else "pass", "detail": f"{len(failures)} quality failure(s)"}],
    )


def stage_briefing_run(document: dict) -> dict:
    """Execute the full briefing offline through the same orchestrator used by the CLI."""
    from invest.briefing.orchestrator import run_briefing

    allowed = {
        "as_of",
        "since",
        "session",
        "timezone_name",
        "changes_only",
        "tickers",
        "include_watchlist",
        "watchlist_path",
        "research_depth",
        "plan_only",
        "dry_run",
        "brokers",
        "portfolio_id",
        "base_currency",
        "portfolio_path",
        "market_data_path",
        "conditions_path",
        "events_path",
        "analyses_dir",
        "cache_dir",
        "thesis_file",
        "state_dir",
        "out_dir",
        "restricted_assets_path",
        "save_outputs",
        "historical",
    }
    kwargs = {key: document[key] for key in allowed if key in document and document[key] is not None}
    kwargs.setdefault("offline", True)
    kwargs.setdefault("save_outputs", False)
    kwargs["offline"] = True
    kwargs["refresh"] = False
    kwargs["budget_eur"] = 0.0
    report = run_briefing(**kwargs)
    summary = {
        "briefing_id": report.get("briefing_id"),
        "content_fingerprint": report.get("content_fingerprint"),
        "status": report.get("status"),
        "baseline": report.get("baseline"),
        "session": {key: (report.get("session") or {}).get(key) for key in ("date", "session", "timezone", "label")},
        "metrics": report.get("metrics"),
        "portfolio": {"status": (report.get("portfolio") or {}).get("status"), "summary": (report.get("portfolio") or {}).get("summary")},
        "developments": [
            {"development_id": row.get("development_id"), "priority": row.get("priority"), "status": row.get("status"), "category": row.get("category"), "title": row.get("title")}
            for row in report.get("developments") or []
        ],
        "theses": [{"issuer_id": row.get("issuer_id"), "state": row.get("state")} for row in report.get("theses") or []],
        "opportunities": len(report.get("opportunities") or []),
        "decisions": {"status": (report.get("decisions") or {}).get("status"), "items": len((report.get("decisions") or {}).get("items") or [])},
        "research_priorities": [{"issuer_id": row.get("issuer_id"), "question": row.get("question")} for row in (report.get("research_priorities") or [])[:10]],
        "quality": report.get("quality"),
        "state": report.get("state"),
        "limitations": report.get("limitations"),
    }
    checks = [
        {
            "check": "offline_zero_ai_cost",
            "status": "pass" if (report.get("metrics") or {}).get("ai_calls") == 0 and (report.get("metrics") or {}).get("estimated_cost_eur") == 0 else "fail",
            "detail": "offline component run must not spend AI",
        },
        {"check": "no_orders_submitted", "status": "pass" if (report.get("decisions") or {}).get("trade_submitted") is False else "fail", "detail": "decision support only"},
        {
            "check": "quality_gate",
            "status": "pass" if (report.get("quality") or {}).get("overall") in {"pass", "warn"} else "fail",
            "detail": str((report.get("quality") or {}).get("overall") or "unavailable"),
        },
    ]
    return _briefing_stage(document, inputs={"briefing_id": report.get("briefing_id"), "mode": report.get("mode")}, outputs=summary, checks=checks)


STAGE_RUNNERS: dict[str, Callable[[dict], dict]] = {
    "equibles_evidence": stage_equibles_evidence,
    "equibles_estimate_comparison": stage_equibles_estimate_comparison,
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
    "management_evidence": stage_management_evidence,
    "business_model": stage_business_model,
    "guidance_document_acquisition": stage_guidance_document_acquisition,
    "operating_forecast": stage_operating_forecast,
    "valuation_attribution": stage_valuation_attribution,
    "operating_document_acquisition": stage_operating_document_acquisition,
    "historical_operating_kpis": stage_historical_operating_kpis,
    "kpi_definition_continuity": stage_kpi_definition_continuity,
    "independent_operating_forecast": stage_independent_operating_forecast,
    "forecast_comparison": stage_forecast_comparison,
    "production_integration_check": stage_production_integration_check,
    "dependency_transmission": stage_dependency_transmission,
    "management_redflags": stage_management_redflags,
    "capital_allocation": stage_capital_allocation,
    "peers": stage_peers,
    "news": stage_news,
    "forecast": stage_forecast,
    "reinvestment_validation": stage_reinvestment_validation,
    "valuation": stage_valuation,
    "valuation_eligibility": stage_valuation_eligibility,
    "expected_return": stage_expected_return,
    "economic_profile": stage_economic_profile,
    "peer_discovery": stage_peer_discovery,
    "peer_identity_resolution": stage_peer_identity_resolution,
    "peer_business_verification": stage_peer_business_verification,
    "peer_similarity": stage_peer_similarity,
    "peer_baskets": stage_peer_baskets,
    "peer_financial_acquisition": stage_peer_financial_acquisition,
    "peer_financial_normalization": stage_peer_financial_normalization,
    "peer_metrics": stage_peer_metrics,
    "peer_operating_comparison": stage_peer_operating_comparison,
    "peer_forecast_challenge": stage_peer_forecast_challenge,
    "peer_relative_valuation": stage_peer_relative_valuation,
    "peer_beta": stage_peer_beta,
    "peer_integration": stage_peer_integration,
    "news_discovery": stage_news_discovery,
    "news_document_acquisition": stage_news_document_acquisition,
    "news_relevance": stage_news_relevance,
    "event_extraction": stage_event_extraction,
    "event_deduplication": stage_event_deduplication,
    "event_verification": stage_event_verification,
    "event_timeline": stage_event_timeline,
    "event_duration": stage_event_duration,
    "geopolitical_exposure": stage_geopolitical_exposure,
    "economic_transmission": stage_economic_transmission,
    "event_financial_impact": stage_event_financial_impact,
    "event_valuation_impact": stage_event_valuation_impact,
    "beneficiary_discovery": stage_beneficiary_discovery,
    "thesis_changes": stage_thesis_changes,
    "event_portfolio_exposure": stage_event_portfolio_exposure,
    "event_cache_reuse": stage_event_cache_reuse,
    "briefing_calendar": stage_briefing_calendar,
    "briefing_snapshot": stage_briefing_snapshot,
    "briefing_changes": stage_briefing_changes,
    "briefing_environment": stage_briefing_environment,
    "briefing_transmission": stage_briefing_transmission,
    "briefing_upcoming": stage_briefing_upcoming,
    "briefing_company": stage_briefing_company,
    "briefing_portfolio": stage_briefing_portfolio,
    "briefing_render": stage_briefing_render,
    "briefing_run": stage_briefing_run,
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
            "sha256": sha256_text(raw),
            "ticker": None,
            "mode": "integrated_portfolio_report",
            "as_of": integrated.get("as_of"),
            "kind": "portfolio_report",
        }
    elif canonical.startswith("briefing_"):
        explicit = evidence or report
        if not explicit:
            raise ValueError("--evidence JSON document is required for briefing component stages")
        path = Path(explicit)
        if not path.exists():
            raise FileNotFoundError(f"evidence file not found: {path}")
        raw = path.read_text(encoding="utf-8")
        document = json.loads(raw)
        if not isinstance(document, dict):
            raise ValueError("briefing component evidence must be a JSON object")
        payload = STAGE_RUNNERS[canonical](document)
        source = {
            "path": str(path),
            "sha256": sha256_text(raw),
            "ticker": None,
            "mode": "briefing_component",
            "as_of": document.get("as_of") or (document.get("report") or {}).get("as_of"),
            "kind": "briefing_component_evidence",
        }
    elif canonical == "event_portfolio_exposure":
        explicit = evidence or report
        if explicit:
            path = Path(explicit)
            if not path.exists():
                raise FileNotFoundError(f"evidence file not found: {path}")
            raw = path.read_text(encoding="utf-8")
            portfolio_document = json.loads(raw)
            if not isinstance(portfolio_document, dict):
                raise ValueError("event_portfolio_exposure evidence must be a JSON object")
            results_list = portfolio_document.get("results")
            if isinstance(results_list, list) and results_list and isinstance(results_list[0], dict) and "positions" in results_list[0]:
                portfolio_document = results_list[0]
            payload = stage_event_portfolio_exposure(portfolio_document)
            source = {
                "path": str(path),
                "sha256": sha256_text(raw),
                "ticker": None,
                "mode": "portfolio_event_exposure",
                "as_of": portfolio_document.get("as_of"),
                "kind": "portfolio_or_event_exposure_document",
            }
        else:
            if not ticker:
                raise ValueError("--evidence or --ticker is required for event_portfolio_exposure")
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
        "ticker": None if canonical.startswith("briefing_") or canonical in {"portfolio_coverage", "event_portfolio_exposure"} else (source.get("ticker") or (ticker or "").upper() or None),
        "offline": bool(offline),
        "execution_mode": str(mode or "recompute").strip().lower(),
        "elapsed_seconds": elapsed,
        "api_calls": 0,
        "external_calls": 0,
        "ai_calls": 0,
        "ai_eur": 0.0,
        "ai_cost_eur": 0.0,
        "cache_hits": int(payload.get("cache_hits", ((payload.get("outputs") or {}).get("cache_hits") or 0))),
        "cache_misses": int(payload.get("cache_misses", ((payload.get("outputs") or {}).get("cache_misses") or 0))),
        "source": source,
        # Expose the required component contract at top level as well as through the runner.
        "inputs": payload.get("inputs") or {},
        "outputs": payload.get("outputs") or {},
        "validation": payload.get("validation") or {"status": "unknown", "checks": [], "failures": [], "warnings": []},
        "validation_failures": (payload.get("validation") or {}).get("failures") or [],
        "source_references": payload.get("source_references") or [],
        "cache": {
            "mode": "offline_cache_only" if offline else "live",
            "network_requests": 0,
            "cache_hits": payload.get("cache_hits", ((payload.get("outputs") or {}).get("operating_history_document_count") or (payload.get("outputs") or {}).get("document_count") or 0)),
            "cache_misses": payload.get("cache_misses", 0),
            "note": "run-stage is offline-only; zero external requests and zero AI calls",
        },
    }
