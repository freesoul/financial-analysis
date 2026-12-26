#!/usr/bin/env python3
"""Generate the Milestone 7.5.5 private investor report (MD/JSON/XLSX) and audit extracts."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "docs" / "audit"))

import m7_5_5_common as common  # noqa: E402

EXP = common.EXP
REPORT_DIR = common.REPORT_DIR
PRIVATE_MD = REPORT_DIR / "portfolio_research.md"
PRIVATE_JSON = REPORT_DIR / "portfolio_research.json"
PRIVATE_XLSX = REPORT_DIR / "portfolio_research.xlsx"


def fmt_pct(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "n/a"
    return f"{100.0 * float(value):.{digits}f}%"


def fmt_num(value: Any, digits: int = 2) -> str:
    if value is None:
        return "n/a"
    try:
        return f"{float(value):,.{digits}f}"
    except (TypeError, ValueError):
        return str(value)


def fmt_eur(value: Any, digits: int = 0) -> str:
    if value is None:
        return "n/a"
    try:
        return f"€{float(value):,.{digits}f}"
    except (TypeError, ValueError):
        return str(value)


def md_table(headers: list[str], rows: list[list[Any]]) -> str:
    out = ["| " + " | ".join(str(h) for h in headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    for row in rows:
        out.append("| " + " | ".join("" if cell is None else str(cell).replace("|", "\\|").replace("\n", " ") for cell in row) + " |")
    return "\n".join(out)


def _load_actions() -> list[dict]:
    rows = []
    directory = EXP / "ai_actions"
    if not directory.exists():
        return rows
    for path in sorted(directory.glob("*.json")):
        if path.name.startswith("checkpoint_"):
            continue
        payload = common.read_json(path, {}) or {}
        rows.append(payload)
    return rows


def _load_checkpoint_summaries() -> list[dict]:
    rows = []
    for letter in ("A", "B", "C", "D", "E", "F"):
        payload = common.read_json(EXP / "checkpoints" / letter / "summary.json", None)
        if payload:
            rows.append(payload)
    return rows


def _load_verification() -> dict:
    return common.read_json(EXP / "verification.json", {}) or {}


def _load_warm_cache() -> dict:
    return common.read_json(EXP / "warm_cache.json", {}) or {}


def _load_financial_quality() -> dict:
    return common.read_json(ROOT / "docs" / "audit" / "m7_5_5_financial_quality.json", {}) or {}


def _denominators(report: dict) -> list[dict]:
    summary = report.get("summary") or {}
    denoms = summary.get("coverage_denominators") or {}
    rows = [
        ("Total accounting NAV", "total_accounting_nav", "All positions once; look-through excluded"),
        ("Investable securities NAV", "investable_nav", "Non-cash accessible securities"),
        ("Operating-company equity NAV (research eligible)", "research_eligible_nav", "Fundamental company research universe"),
        ("Asset-class analysis eligible NAV", "asset_class_analysis_eligible_nav", "Funds/ETFs/ETCs/crypto/bonds at asset-class level"),
        ("Deployable cash", "deployable_cash", "Settled available cash; not double-counted in securities"),
        ("Restricted / unresolved capital", "restricted_and_unresolved_capital", "Restricted, locked, unresolved identity, reserved cash"),
        ("Valuation-driven allocation universe", "valuation_driven_allocation_universe", "Publishable valuation AND allocation eligible"),
    ]
    out = []
    for label, key, note in rows:
        payload = denoms.get(key) or {}
        nav = payload.get("nav") if isinstance(payload, dict) else None
        out.append(
            {
                "label": label,
                "key": key,
                "nav_eur": nav,
                "share_total": (float(nav) / float(denoms.get("total_accounting_nav", {}).get("nav") or 1) if nav is not None else None),
                "note": note,
                "source": payload.get("source") if isinstance(payload, dict) else None,
            }
        )
    return out


def _stress_assessment(stress_rows: list[dict]) -> list[dict]:
    out = []
    for row in stress_rows:
        impact = row.get("impact_pct_nav")
        unresolved = row.get("unresolved_exposure_pct_nav") or 0.0
        if impact and impact > 0:
            status = "partially_quantified"
        elif unresolved > 1.0:
            status = "insufficient_evidence_large_unresolved_exposure"
        else:
            status = "computed_zero_applicable_exposure"
        out.append({**row, "assessment_status": status})
    return out


def _conditional_conclusions(analysis: dict, actions: list[dict], financial_quality: dict) -> list[dict]:
    rows: list[dict] = []
    rows.extend(
        [
            {
                "id": "CC1",
                "type": "verified_observation",
                "horizon": "near_term",
                "scope": "portfolio_evidence",
                "statement": "Publishable independent valuations exist for a minority of the research-eligible company universe; all remaining publishable issuers are still blocked from valuation-driven allocation by manual-review/adversarial-challenge/claim-bounds safeguards.",
                "evidence": "checkpoint A/B/F readiness matrix and valuation publication gates",
                "status": "supported_by_execution",
                "counterevidence_or_limit": "Publication permission is not purchase or allocation permission; zero allocation eligibility is a safeguard, not a routing failure.",
            },
            {
                "id": "CC2",
                "type": "verified_observation",
                "horizon": "near_term",
                "scope": "financial_calendar",
                "statement": "Adobe's FY2027 guidance includes a disclosed 53rd week (~$520m) in Q1/FY2027; on the reported FY2026 base, reported growth is ~5.1% versus ~3.1% comparable 52-week growth. The earlier FY2026 attribution is corrected.",
                "evidence": "cached SEC Exhibit 99.1 (Dec 9, 2026) and fiscal-calendar regression tests",
                "status": "supported_by_primary_evidence",
                "counterevidence_or_limit": "The extra-week amount is management's estimate; it is not an audited disaggregation.",
            },
            {
                "id": "CC3",
                "type": "verified_observation",
                "horizon": "long_term",
                "scope": "dependencies",
                "statement": "ExxonMobil's disclosed $700m per $1/bbl annual after-tax Brent sensitivity reproduces consistently as an annual $3,500m effect for +$5/bbl sustained 12 months, with correct partial-year and extrapolation flags.",
                "evidence": "10-K disclosure in cached dependency result; WP1.1 tests",
                "status": "supported_by_primary_evidence",
                "counterevidence_or_limit": "The disclosure is annual-after-tax over its supported period; multi-year extrapolation is flagged and not treated as a permanent law.",
            },
            {
                "id": "CC4",
                "type": "verified_observation",
                "horizon": "near_term",
                "scope": "primary_evidence_acquisition",
                "statement": "Targeted free SEC acquisition recovered structured guidance evidence for six statements-only equity issuers (24 primary release excerpts, 41 commitments), improving guidance coverage without paid AI or publishable-valuation permission.",
                "evidence": "acquisition/summary.json; checkpoint B summary",
                "status": "supported_by_execution",
                "counterevidence_or_limit": "Structured guidance commitments are not a complete company research assessment and do not establish intrinsic value; three missing international issuers remain unacquired.",
            },
            {
                "id": "CC5",
                "type": "verified_observation",
                "horizon": "near_term",
                "scope": "event_verification",
                "statement": "The Adobe weak-guidance discovery-only lead is confirmed by a cached primary SEC Exhibit 99.1; the three Netflix World Cup-rights leads remain insufficient_evidence with explicit access/routing/classification reasons rather than fabricated confirmation.",
                "evidence": "WP1.3 follow-up reevaluation and tests",
                "status": "supported_by_primary_evidence",
                "counterevidence_or_limit": "Confirmation of the earnings document does not establish that the media interpretation of 'weak guidance' is investment-relevant in isolation.",
            },
        ]
    )
    if actions:
        completed = [a for a in actions if a.get("status") == "completed"]
        rows.append(
            {
                "id": "CC6",
                "type": "conditional_inference",
                "horizon": "near_term",
                "scope": "targeted_research",
                "statement": f"{len(completed)} bounded research action(s) produced evidence-cited findings on public primary evidence; unresolved questions remain explicit, and no action created new publishable valuations or allocation permission.",
                "evidence": "ai_actions/*.json and checkpoint C–F summaries",
                "status": "partially_supported",
                "counterevidence_or_limit": "AI outputs are hypotheses validated only against supplied evidence; they were not fed into locked production gates.",
            }
        )
    rows.extend(
        [
            {
                "id": "CC7",
                "type": "unresolved",
                "horizon": "medium_term",
                "scope": "valuation",
                "statement": "The direction and size of intrinsic value for most issuers cannot be concluded: most statements-only issuers lack full company research, guidance coverage is still partial (11/47 issuers after acquisition), and every publishable valuation carries listed review conditions.",
                "evidence": "readiness matrix summary and valuation publication flags",
                "status": "unresolved",
                "counterevidence_or_limit": "Statements-only data are usable for preliminary accounting review but not a substitute for valuation-grade research.",
            },
            {
                "id": "CC8",
                "type": "unresolved",
                "horizon": "medium_term",
                "scope": "scenario_risk",
                "statement": "Several factor stress scenarios (AI capex contraction, oil +50%, rates +100bp, Taiwan supply-chain disruption, semiconductor decline) have large unresolved portfolio exposure; their zero or partial loss estimates must not be read as zero risk.",
                "evidence": "stress scenarios and unresolved_exposure_pct_nav",
                "status": "unresolved",
                "counterevidence_or_limit": "Global equity, recession and stagflation scenarios have computed impacts but rely on factor mappings and static shock assumptions.",
            },
            {
                "id": "CC9",
                "type": "conditional_inference",
                "horizon": "long_term",
                "scope": "valuation_gap",
                "statement": "Large gaps between independent DCF values and observed market prices for several publishable issuers are most likely sensitive to capital-intensity, margin, growth/terminal assumptions and share-count treatment; the evidence does not establish that the market is wrong.",
                "evidence": "valuation reverse-DCF/break-even and E-checkpoint actions",
                "status": "conditional",
                "counterevidence_or_limit": "No reverse-engineering of market expectations into a revised fair value was adopted into production; peer-relative methods can diverge sharply from DCF.",
            },
            {
                "id": "CC10",
                "type": "unresolved",
                "horizon": "near_term",
                "scope": "macro_sector",
                "statement": "US/global macro levels are dated and several FRED series are stale; the sector view is a 1-year ETF price proxy without operating/valuation cycle coverage, and cannot support sector-rotation recommendations.",
                "evidence": "macro_context status ok_with_stale and sector_conditions",
                "status": "unresolved_insufficient_evidence",
                "counterevidence_or_limit": "Price momentum is not an operating-cycle signal.",
            },
            {
                "id": "CC11",
                "type": "verified_observation",
                "horizon": "near_term",
                "scope": "event_quality",
                "statement": "Residual event-quality defects (materiality token fragments, first-version timeline noise, customer factor-ID labeling, fabricated duration milestones) were fixed with generic logic and targeted tests; verified event interpretation remains conditional on primary evidence and economic applicability.",
                "evidence": "WP1.4 fixes and tests; event quality benchmark artifacts",
                "status": "supported_by_tests",
                "counterevidence_or_limit": "Passing targeted unit tests is not proof of live news-feed quality across all issuers; strict verified-material recall remains limited.",
            },
        ]
    )
    return rows


def build_report_payload() -> dict:
    manifest = common.load_manifest()
    report = common.load_report("F")
    analysis = common.build_private_analysis(report)
    acquisition = common.read_json(EXP / "acquisition" / "summary.json", {}) or {}
    actions = _load_actions()
    checkpoints = _load_checkpoint_summaries()
    verification = _load_verification()
    warm = _load_warm_cache()
    financial_quality = _load_financial_quality()
    exposures = analysis["exposures"]
    stress = _stress_assessment(exposures["stress_rows"])
    matrix_rows = analysis["readiness"]["eligible_rows"]
    matrix_by_id = {row["issuer_id"]: row for row in matrix_rows}
    weights = exposures.get("current_weights") or {}
    top_rows = []
    for key, weight in sorted(weights.items(), key=lambda item: float(item[1] or 0), reverse=True)[:15]:
        issuer_id = key.split(":", 1)[1] if ":" in key else key
        row = matrix_by_id.get(issuer_id)
        if not row:
            row = next((r for r in matrix_rows if r["ticker"] == issuer_id or r["issuer_name"] == issuer_id), None)
        top_rows.append(
            {
                "key": key,
                "weight_of_total_nav": weight,
                "issuer_id": issuer_id,
                "ticker": row["ticker"] if row else None,
                "issuer_name": row["issuer_name"] if row else issuer_id,
                "mode": row["mode"] if row else "unmatched",
                "publishable": row["publication_evidence"]["publishable"] if row else False,
                "valuation_status": row["valuation_status"] if row else None,
                "expected_return_basis": row["expected_return_basis"] if row else None,
                "top_blocks": [b for b in (row["root_cause_candidates"] if row else [])][:2],
            }
        )
    denominators = _denominators(report)
    conditional = _conditional_conclusions(analysis, actions, financial_quality)
    payload = {
        "schema": "m7_5_5_private_portfolio_research_v1",
        "generated_at_utc": common.now_utc(),
        "privacy": "PRIVATE - contains portfolio holdings, weights, issuer identities and amounts; stored only under gitignored .cache; never transmitted to AI providers, which received public company evidence only.",
        "scope": {
            "authoritative_snapshot": (manifest.get("portfolio_snapshot") or {}).get("path"),
            "snapshot_sha256": (manifest.get("portfolio_snapshot") or {}).get("sha256"),
            "analytical_cutoff_utc": manifest.get("analytical_cutoff_utc"),
            "manifest_sha256_file": str(EXP / "manifest.sha256"),
            "experiment_status": "research and verification only; no automatic trades, no order placement; authoritative recommendation eligibility remains constrained by production safeguards.",
            "currency": "EUR reporting currency; local valuation currency noted where relevant.",
        },
        "dashboard": {
            "denominators": denominators,
            "research_eligible_issuers": analysis["readiness"]["summary"]["research_eligible_issuers"],
            "full_research_documents": analysis["readiness"]["summary"]["documents_full_research"],
            "statements_only_documents": analysis["readiness"]["summary"]["documents_statements_only"],
            "missing_research_documents": analysis["readiness"]["summary"]["documents_missing"],
            "financial_statements_usable": analysis["readiness"]["summary"]["with_statements_usable"],
            "guidance_coverage_issuers": analysis["readiness"]["summary"]["with_guidance"],
            "publishable_valuations": analysis["valuations"]["publishable_count"],
            "publishable_nav_share_research_eligible": analysis["valuations"]["publishable_nav_share_research_eligible"],
            "allocation_eligible": analysis["valuations"]["allocation_eligibility_count"],
            "purchase_eligible": analysis["readiness"]["summary"]["with_purchase_eligibility"],
            "quantified_dependency_issuers": analysis["dependencies"]["with_quantified_dependencies"],
            "top_factor_exposures": exposures["factor_exposures"][:8],
            "stress_assessments": stress,
            "macro_status": analysis["macro"]["status"],
            "sector_status": analysis["macro"]["sector_status"],
            "data_freshness_summary": {
                "portfolio_statement_dates": (manifest.get("dates") or {}).get("portfolio_statement_dates"),
                "price_dates": ((manifest.get("dates") or {}).get("price_observation_dates") or {}).get("unique_dates"),
                "fx_dates": (manifest.get("dates") or {}).get("fx_observation_dates"),
                "market_data_as_of": (manifest.get("dates") or {}).get("market_data_as_of"),
            },
        },
        "top_holdings": top_rows,
        "readiness_summary": analysis["readiness"]["summary"],
        "readiness_matrix": matrix_rows,
        "recovery_funnel": analysis["recovery"],
        "research_priorities": analysis["priorities"],
        "valuations": analysis["valuations"],
        "financial_quality": financial_quality,
        "macro_sector": analysis["macro"],
        "exposures": exposures,
        "stress": stress,
        "dependencies": analysis["dependencies"],
        "events_and_thesis": analysis["events_and_thesis"],
        "acquisition": acquisition,
        "incremental_research_actions": actions,
        "checkpoint_progression": checkpoints,
        "cost_value": _cost_value_summary(manifest, actions, acquisition, warm, checkpoints),
        "warm_cache": warm,
        "verification": verification,
        "conditional_conclusions": conditional,
        "limitations": [
            "Most research-eligible issuers (34 statements-only, 3 missing) have no full company research or independent valuation; coverage of 41/47 usable statements is evidence presence, not valuation readiness.",
            "Full offline production replay is authoritative for production gates; this report's private overlays only attach recovered guidance evidence and do not unlock publishable valuations or allocation permission.",
            "Sector conditions use a 1-year cached ETF price-only proxy view because the full operating/valuation sector builder lacked required live inputs; macro series include stale flags.",
            "Portfolio stress factor mappings leave large unresolved exposures for key scenarios; zero computed loss for unresolved exposures means 'not computable', not 'no risk'.",
            "AI research actions are single-call evidence-grounded summaries on public cached excerpts; they were not independently re-run or promoted into production valuations.",
            "Allocation eligibility is zero because publication permission is not allocation permission; manual-review/adversarial-challenge/claim-bounds safeguards remain active and economically necessary.",
            "Three international issuers remain unacquired (ESEF directory unavailable / issuer identity collision / exempt non-filer); no paid source was substituted.",
            "Fiscal-calendar extraction is generic but sentence-window based; non-disclosed extra-week contributions are not fabricated.",
        ],
        "next_priorities": _next_priorities(analysis, actions, acquisition),
        "xlsx_sheets": _sheet_rows(analysis, payload_preview=None) if False else [],
    }
    payload["xlsx_sheets"] = _sheet_rows(analysis, payload)
    return payload


def _cost_value_summary(manifest: dict, actions: list[dict], acquisition: dict, warm: dict, checkpoints: list[dict]) -> dict:
    baseline = float(((manifest.get("budget") or {}).get("baseline_ledger") or {}).get("total_cost_eur_all_history") or 0.0)
    current = common.ledger_total()
    action_cost = round(sum(float(a.get("cost_eur") or 0.0) for a in actions), 6)
    completed = [a for a in actions if a.get("status") == "completed"]
    failed = [a for a in actions if a.get("status") == "failed"]
    findings = sum(len((a.get("result") or {}).get("findings") or []) for a in completed)
    conclusions = sum(len((a.get("result") or {}).get("supported_conclusions") or []) for a in completed)
    return {
        "baseline_ledger_eur": baseline,
        "current_total_ledger_eur_all_history": current,
        "additional_application_ai_spend_eur": round(current - baseline, 6),
        "budget_cap_eur": 5.0,
        "remaining_budget_eur": round(5.0 - max(0.0, current - baseline), 6),
        "completed_actions": len(completed),
        "failed_actions": len(failed),
        "action_recorded_cost_eur": action_cost,
        "failed_attempt_sunk_cost_eur": round(max(0.0, (current - baseline) - action_cost), 6),
        "verified_fact_findings": sum(sum(1 for f in ((a.get("result") or {}).get("findings") or []) if isinstance(f, dict) and f.get("claim_type") == "fact") for a in completed),
        "total_findings": findings,
        "supported_conclusions": conclusions,
        "free_acquisition_disclosures": ((acquisition.get("guidance_acquisition") or {}).get("guidance_disclosures") or 0),
        "free_acquisition_commitments": ((acquisition.get("guidance_acquisition") or {}).get("structured_guidance_commitments") or 0),
        "new_primary_cache_bodies": ((acquisition.get("guidance_acquisition") or {}).get("new_primary_documents") or 0),
        "warm_cache_replay_ai_eur": warm.get("incremental_ai_eur"),
        "warm_cache_saving_eur": warm.get("cached_replay_saving_eur"),
        "cost_per_completed_action_eur": round((current - baseline) / len(completed), 6) if completed else None,
        "assessment": "Low-cost bounded calls added evidence-cited findings and reproof questions without changing production valuation/allocation gates; the dominant value came from free primary-document acquisition and offline recovery, not paid AI volume. Marginal value of additional AI calls is currently low relative to fixing the statements-only/full-research queue.",
    }


def _next_priorities(analysis: dict, actions: list[dict], acquisition: dict) -> list[dict]:
    priorities = analysis["priorities"]["rows"]
    rows = []
    for item in priorities[:15]:
        rows.append(
            {
                "rank": item["priority_rank"],
                "ticker": item["ticker"],
                "mode": item["mode"],
                "weight_of_research_eligible": item["nav_weight_of_research_eligible"],
                "primary_root_cause": item["primary_root_cause"],
                "blockers": item["blockers"],
                "next_step": item["evidence_needed_first"],
            }
        )
    return rows


def _sheet_rows(analysis: dict, payload: dict) -> list[dict]:
    read = analysis["readiness"]
    rows = read["eligible_rows"]
    sheets = [
        {
            "name": "Dashboard",
            "rows": [["Metric", "Value"]]
            + [[d["label"], d["nav_eur"]] for d in payload["dashboard"]["denominators"]]
            + [
                ["Research eligible issuers", payload["dashboard"]["research_eligible_issuers"]],
                ["Full research docs", payload["dashboard"]["full_research_documents"]],
                ["Statements-only docs", payload["dashboard"]["statements_only_documents"]],
                ["Missing docs", payload["dashboard"]["missing_research_documents"]],
                ["Usable statements", payload["dashboard"]["financial_statements_usable"]],
                ["Guidance coverage issuers", payload["dashboard"]["guidance_coverage_issuers"]],
                ["Publishable valuations", payload["dashboard"]["publishable_valuations"]],
                ["Allocation eligible", payload["dashboard"]["allocation_eligible"]],
            ],
        },
        {
            "name": "Denominators",
            "rows": [["Label", "Key", "NAV (EUR)", "Share of total accounting NAV", "Source", "Definition"]]
            + [[d["label"], d["key"], d["nav_eur"], d["share_total"], d["source"], d["note"]] for d in payload["dashboard"]["denominators"]],
        },
        {
            "name": "Top Holdings",
            "rows": [["Weight of total NAV", "Issuer ID", "Ticker", "Name", "Research mode", "Publishable", "Valuation status", "Expected return basis", "Key blockers"]]
            + [
                [r["weight_of_total_nav"], r["issuer_id"], r["ticker"], r["issuer_name"], r["mode"], r["publishable"], r["valuation_status"], r["expected_return_basis"], "; ".join(r["top_blocks"])]
                for r in payload["top_holdings"]
            ],
        },
        {
            "name": "Readiness Matrix",
            "rows": [["Field"] + [r["ticker"] for r in rows]]
            + [
                [field] + [(r.get(field) if not isinstance(r.get(field), (list, dict)) else json.dumps(r.get(field), default=str)[:200]) for r in rows]
                for field in (
                    "issuer_name",
                    "nav_weight",
                    "mode",
                    "cache_status",
                    "business_archetype",
                    "valuation_methodology",
                    "annual_history_periods",
                    "ttm_ready",
                    "statement_usable",
                    "statement_reconciled",
                    "reconciliation_grade",
                    "guidance_evidence_count",
                    "management_evidence_present",
                    "independent_forecast_present",
                    "peer_count",
                    "cost_of_capital_present",
                    "independent_valuation_present",
                    "publishable_valuation",
                    "company_specific_expected_return",
                    "allocation_eligibility",
                    "purchase_eligibility",
                    "dependencies_quantitative_edges",
                    "primary_reported_root_cause",
                    "classification_issue",
                )
            ],
        },
        {
            "name": "Research Priorities",
            "rows": [["Rank", "Ticker", "Research-eligible NAV weight", "Mode", "Primary root cause", "Blockers", "Next step"]]
            + [[i["rank"], i["ticker"], i["weight_of_research_eligible"], i["mode"], i["primary_root_cause"], "; ".join(i["blockers"]), i["next_step"]] for i in payload["next_priorities"]],
        },
        {
            "name": "Valuations",
            "rows": [["Ticker", "Issuer", "Publishable", "Status", "Valuation currency", "Methodology", "Base value", "Market price", "Gap %", "Expected return", "Expected return basis", "Flags"]]
            + [
                [
                    v["ticker"],
                    v["issuer_name"],
                    v["publishable"],
                    v["valuation_status"],
                    v["valuation_currency"],
                    ", ".join(v["methodology"]),
                    v["base_value_per_share"],
                    v["market_price"],
                    v["gap_pct"],
                    v["expected_return"],
                    v["expected_return_basis"],
                    "; ".join(v["flags"]),
                ]
                for v in analysis["valuations"]["annotated"]
            ],
        },
        {
            "name": "Guidance & Quality",
            "rows": [["Ticker", "Mode", "Guidance disclosures", "Guidance commitments", "Guidance metrics", "Statement usable", "TTM ready", "Reconciliation grade", "Risk principal"]]
            + [
                [
                    r["ticker"],
                    r["mode"],
                    r.get("acquired_guidance_disclosures"),
                    r.get("acquired_guidance_commitments"),
                    ", ".join(r.get("acquired_guidance_metrics") or []),
                    r["statement_usable"],
                    r["ttm_ready"],
                    r["reconciliation_grade"],
                    r["primary_reported_root_cause"],
                ]
                for r in rows
                if r.get("acquired_guidance_commitments") or r["mode"] == "full_research"
            ],
        },
        {
            "name": "Macro & Sector",
            "rows": [["Sector", "Proxy ETF", "Return 1m", "Return 3m", "Return 6m", "Return 12m", "Relative 6m", "Relative 12m", "Above 200d", "Note"]]
            + [
                [
                    s.get("sector"),
                    s.get("proxy_etf"),
                    s.get("return_1m"),
                    s.get("return_3m"),
                    s.get("return_6m"),
                    s.get("return_12m"),
                    s.get("relative_6m"),
                    s.get("relative_12m"),
                    s.get("above_200d_average"),
                    s.get("source_note") or s.get("signal"),
                ]
                for s in analysis["macro"]["sector_conditions"]
            ],
        },
        {
            "name": "Exposures",
            "rows": [["Factor", "Label", "Allocated Exposure % NAV", "Positions", "Evidence"]]
            + [[f.get("factor_id"), f.get("label"), f.get("allocated_exposure_pct_nav"), f.get("positions"), f.get("evidence")] for f in analysis["exposures"]["factor_exposures"]],
        },
        {
            "name": "Scenarios",
            "rows": [["Scenario", "Computed loss % NAV", "Unresolved exposure % NAV", "Assessment", "Unresolved risks", "Methodology"]]
            + [[s["label"], s.get("impact_pct_nav"), s.get("unresolved_exposure_pct_nav"), s["assessment_status"], s.get("unresolved_stress_risks"), s.get("methodology")] for s in payload["stress"]],
        },
        {
            "name": "Dependencies",
            "rows": [["Ticker", "Active edges", "Quantitative edges", "Affecting statements", "Affecting valuation"]]
            + [[d["ticker"], d["active_edges"], d["quantitative_edges"], d["affecting_statements"], d["affecting_valuation"]] for d in analysis["dependencies"]["rows"]],
        },
        {
            "name": "AI Research Actions",
            "rows": [["Action ID", "Checkpoint", "Ticker", "Status", "Cost EUR", "Findings", "Facts", "Supported conclusions", "Unresolved questions", "Materiality"]]
            + [
                [
                    a.get("action_id"),
                    a.get("checkpoint"),
                    a.get("ticker"),
                    a.get("status"),
                    a.get("cost_eur"),
                    len((a.get("result") or {}).get("findings") or []),
                    sum(1 for f in ((a.get("result") or {}).get("findings") or []) if isinstance(f, dict) and f.get("claim_type") == "fact"),
                    " | ".join((a.get("result") or {}).get("supported_conclusions") or []),
                    " | ".join((a.get("result") or {}).get("unresolved_questions") or []),
                    (a.get("result") or {}).get("materiality"),
                ]
                for a in payload["incremental_research_actions"]
            ],
        },
        {
            "name": "Checkpoints",
            "rows": [
                [
                    "Checkpoint",
                    "Cumulative AI EUR",
                    "Cumulative incremental spend EUR",
                    "Financial statements",
                    "Guidance evidence",
                    "Publishable valuation",
                    "Allocation eligible",
                    "Quantified dependencies",
                    "Verified facts generated",
                ]
            ]
            + [
                [
                    c["checkpoint"],
                    c["cost"].get("cumulative_ai_actual_ledger_eur", c["cost"].get("cumulative_ai_eur")),
                    c["cost"].get("cumulative_incremental_spend_eur"),
                    c["metrics"]["coverage"]["financial_statements"]["issuers"],
                    c["metrics"]["coverage"]["guidance_evidence"]["issuers"],
                    c["metrics"]["coverage"]["publishable_valuation"]["issuers"],
                    c["metrics"]["coverage"]["allocation_eligibility"]["issuers"],
                    c["metrics"]["coverage"]["quantified_dependencies"]["issuers"],
                    c["metrics"].get("verified_observations_generated"),
                ]
                for c in payload["checkpoint_progression"]
            ],
        },
        {
            "name": "Conditional Conclusions",
            "rows": [["ID", "Type", "Horizon", "Scope", "Statement", "Evidence", "Status", "Counterevidence / limit"]]
            + [[c["id"], c["type"], c["horizon"], c["scope"], c["statement"], c["evidence"], c["status"], c["counterevidence_or_limit"]] for c in payload["conditional_conclusions"]],
        },
        {
            "name": "Limitations",
            "rows": [["Limitation"]] + [[item] for item in payload["limitations"]],
        },
    ]
    return sheets


def render_markdown(payload: dict) -> str:
    dash = payload["dashboard"]
    lines: list[str] = []
    lines.append("# Portfolio Fundamental Research Report — M7.5.5")
    lines.append("")
    lines.append("**PRIVATE — contains portfolio identities, weights and amounts. Stored only under gitignored `.cache`; never sent to AI or committed. No trade orders were placed.**")
    lines.append("")
    lines.append(f"- Generated: {payload['generated_at_utc']}")
    lines.append(f"- Analytical cutoff: {payload['scope']['analytical_cutoff_utc']}")
    lines.append(f"- Snapshot: `{payload['scope']['authoritative_snapshot']}` (sha256 `{str(payload['scope']['snapshot_sha256'])[:16]}…`)")
    lines.append(f"- Status: {payload['scope']['experiment_status']}")
    lines.append("")
    lines.append("## 1. Executive dashboard")
    lines.append("")
    lines.append(
        f"The authoritative snapshot has **{dash['research_eligible_issuers']} research-eligible operating-company issuers**. "
        f"Of these, **{dash['full_research_documents']}** have full research documents, **{dash['statements_only_documents']}** are statements-only, and **{dash['missing_research_documents']}** remain without cached documents. "
        f"Usable financial statements exist for **{dash['financial_statements_usable']}**, guidance evidence for **{dash['guidance_coverage_issuers']}**, publishable independent valuations for **{dash['publishable_valuations']} issuer(s)** "
        f"({fmt_pct(dash['publishable_nav_share_research_eligible'])} of research-eligible NAV), and valuation-driven allocation eligibility for **{dash['allocation_eligible']}**. "
        f"Quantified dependency graphs exist for **{dash['quantified_dependency_issuers']}** issuers."
    )
    lines.append("")
    lines.append(
        "**Decision status:** this report is diagnostic research, not an actionable allocation. Production publication/allocation safeguards remain active: every publishable valuation still carries manual-review, adversarial-challenge, claim-bounds or model-uncertainty conditions. "
        f"The {fmt_pct(payload['readiness_summary'].get('nav_share_missing_research'))} missing-research NAV and the statements-only majority ({dash['statements_only_documents']}/{dash['research_eligible_issuers']}) are the main reasons a decision-ready valuation is unavailable for most of the book."
    )
    lines.append("")
    lines.append("### NAV denominator reconciliation (EUR)")
    lines.append("")
    lines.append(
        md_table(["Denominator", "NAV", "Share of total accounting NAV", "Definition"], [[d["label"], fmt_eur(d["nav_eur"]), fmt_pct(d["share_total"]), d["note"]] for d in dash["denominators"]])
    )
    lines.append("")
    lines.append(
        "All denominators are additive as documented; fund look-through rows are excluded from total NAV to avoid double counting. The deployable cash and restricted/unresolved buckets are not inside investable securities NAV."
    )
    lines.append("")
    lines.append("### Key exposures and stress state")
    lines.append("")
    lines.append(
        md_table(
            ["Factor exposure", "Allocated exposure % NAV", "Positions"],
            [[f.get("label") or f.get("factor_id"), fmt_pct(f.get("allocated_exposure_pct_nav")), f.get("positions")] for f in dash["top_factor_exposures"]],
        )
    )
    lines.append("")
    lines.append(
        md_table(
            ["Stress scenario", "Computed loss % NAV", "Unresolved exposure % NAV", "Assessment"],
            [
                [
                    s["label"],
                    "n/a" if s.get("impact_pct_nav") is None else fmt_pct((s.get("impact_pct_nav") or 0) / 100, 2),
                    fmt_pct((s.get("unresolved_exposure_pct_nav") or 0) / 100, 2),
                    s["assessment_status"],
                ]
                for s in dash["stress_assessments"]
            ],
        )
    )
    lines.append("")
    lines.append(
        "**Important:** computed 0% for scenarios with large unresolved exposure means the impact is *not computable* from available mapped dependencies, not that the portfolio is immune. See Section 9."
    )
    lines.append("")
    lines.append("### Largest holdings and research readiness")
    lines.append("")
    lines.append(
        md_table(
            ["Weight of total NAV", "Issuer", "Mode", "Publishable valuation", "Valuation status", "Expected-return basis", "Top blockers"],
            [
                [
                    fmt_pct(r["weight_of_total_nav"]),
                    f"{r['ticker']} — {r['issuer_name']}",
                    r["mode"],
                    r["publishable"],
                    r["valuation_status"] or "n/a",
                    r["expected_return_basis"] or "n/a",
                    "; ".join(r["top_blocks"]) or "n/a",
                ]
                for r in payload["top_holdings"]
            ],
        )
    )
    lines.append("")
    lines.append("Full per-issuer readiness (40+ fields) is in the JSON and the `Readiness Matrix` worksheet of the XLSX workbook.")
    lines.append("")
    lines.append("## 2. Evidence coverage and research progress")
    lines.append("")
    rec = payload["recovery_funnel"]
    lines.append(
        f"Physical library: {rec['files_in_library']} analysis/research files; {rec['discovered_documents_for_eligible']}/{rec['eligible_issuers']} research-eligible issuers have a discovered document, "
        f"{rec['usable_for_financial_analysis']} are usable for preliminary financial analysis, {rec['compatible_valid_schema']} pass structural compatibility, and {rec['incorporated_into_components']} have full-research components incorporated. "
        f"The funnel deliberately separates presence, compatibility, usability, incorporation and contribution to report conclusions."
    )
    lines.append("")
    if payload["checkpoint_progression"]:
        lines.append(
            md_table(
                [
                    "Checkpoint",
                    "Incremental AI € (actual ledger)",
                    "Cumulative spend €",
                    "Statements",
                    "Guidance evidence",
                    "Publishable valuations",
                    "Allocation eligible",
                    "Quantified dependencies",
                    "New verified facts",
                ],
                [
                    [
                        c["checkpoint"],
                        f"{c['cost'].get('incremental_ai_actual_ledger_eur', c['cost'].get('incremental_ai_eur', 0)):.4f}",
                        f"{c['cost'].get('cumulative_incremental_spend_eur', 0):.4f}",
                        c["metrics"]["coverage"]["financial_statements"]["issuers"],
                        c["metrics"]["coverage"]["guidance_evidence"]["issuers"],
                        c["metrics"]["coverage"]["publishable_valuation"]["issuers"],
                        c["metrics"]["coverage"]["allocation_eligibility"]["issuers"],
                        c["metrics"]["coverage"]["quantified_dependencies"]["issuers"],
                        c["metrics"].get("verified_observations_generated"),
                    ]
                    for c in payload["checkpoint_progression"]
                ],
            )
        )
        lines.append("")
    lines.append(
        "**Checkpoint narrative:** A is the frozen-snapshot offline replay at zero network/AI cost. B adds free SEC primary-document acquisition for six statements-only issuers (24 guidance excerpts, 41 structured commitments; guidance coverage 5→11 issuers) with zero paid AI; it also attempted the three missing international issuers and recorded explicit access/format/identity failures. C–E add bounded, evidence-cited AI research on public evidence only; none changed production valuation/allocation permissions. F is stopped where marginal value is low and documented."
    )
    lines.append("")
    lines.append(
        f"**Free acquisition detail:** {((payload['acquisition'].get('guidance_acquisition') or {}).get('tickers_with_disclosures'))} of {((payload['acquisition'].get('guidance_acquisition') or {}).get('tickers_attempted'))} guidance targets returned disclosures; {((payload['acquisition'].get('guidance_acquisition') or {}).get('new_primary_documents'))} HTTP response bodies ({fmt_num(float((payload['acquisition'].get('guidance_acquisition') or {}).get('new_primary_bytes') or 0) / 1_000_000, 2)} MB) were cached, all from public SEC endpoints at zero monetary cost. Missing international issuers: {((payload['acquisition'].get('financial_acquisition') or {}).get('classification'))}"
    )
    lines.append("")
    lines.append("## 3. Financial data quality and corrections")
    lines.append("")
    lines.append("### Production corrections verified in this milestone")
    lines.append("")
    lines.append(
        md_table(
            ["Correction", "Before", "After", "Evidence"],
            [
                [
                    "ExxonMobil sensitive period basis",
                    "Fragile magnitude heuristic decided ×4; could double/under-annualize or depend on arbitrary magnitude thresholds",
                    "Explicit period_basis on edges/proposals; annual ×1, quarterly ×4, semi-annual ×2, monthly ×12; $5/bbl sustained 12m = $3,500m after-tax (6m=$1,750m, 3m=$875m); extrapolation beyond disclosed 12m flagged",
                    "10-K annual $700m per $1/bbl; 24 new WP1.1 tests",
                ],
                [
                    "Adobe fiscal calendar",
                    "Earlier milestone attributed ~$520m extra week to FY2026",
                    "Disclosure applies to FY2027 (53-week year, additional week in Q1); FY2027 guidance 27.90–28.10bn vs FY2026 26.642bn = ~5.1% reported vs ~3.1% comparable 52-week growth",
                    "Cached SEC Exhibit 99.1 (Dec 9, 2026); 18 new tests",
                ],
                [
                    "Material headline follow-up",
                    "Discovery-only material leads could remain permanently unverified or be over-promoted",
                    "Bounded follow-up with outcome ladder; 2 Adobe duplicate leads confirmed from cached primary exhibit, 3 Netflix World Cup leads remain insufficient_evidence with explicit reasons; benchmark labels unchanged",
                    "11 new WP1.3 tests; no label mutation",
                ],
                [
                    "Residual event quality",
                    "Token-fragment materiality, initial-version timeline noise, customer factor-ID mislabeling, invented duration milestones",
                    "Structured phrase matches; initial version marked non-material change; explicit relationship basis; unknown duration stays unknown with conditional paths only",
                    "Generic fixes + tests in WP1.3/1.4 suite",
                ],
            ],
        )
    )
    lines.append("")
    fq = payload.get("financial_quality") or {}
    if fq:
        lines.append(
            "The full financial-quality audit (accounting claims, balance-sheet reconciliation grades, guidance credibility and unresolved method/accounting gaps) is in `docs/audit/m7_5_5_financial_quality.md`; audit-level findings recorded in its JSON:"
        )
        lines.append("")
        for item in fq.get("corrections") or []:
            lines.append(f"- **{item.get('id')} {item.get('title')}:** {item.get('status')}")
        for item in (fq.get("discrepancies_found") or [])[:5]:
            lines.append(f"- **Audit discrepancy:** {item.get('item')} — brief={item.get('brief_value')}, verified={item.get('verified_value')} ({item.get('source')})")
        for item in (fq.get("limitations") or [])[:4]:
            text = item.get("item") if isinstance(item, dict) else str(item)
            lines.append(f"- **Audit limitation:** {text}")
        lines.append("")
    lines.append("### Accounting/reconciliation read across the research-eligible universe")
    lines.append("")
    grade_counts: dict[str, int] = {}
    for row in payload["readiness_matrix"]:
        grade = str(row.get("reconciliation_grade") or "not_reported")
        grade_counts[grade] = grade_counts.get(grade, 0) + 1
    lines.append(
        md_table(
            ["Statement metric", "Issuers"],
            [
                ["Statements usable for preliminary analysis", sum(1 for r in payload["readiness_matrix"] if r["statement_usable"])],
                ["Interim or TTM usable", sum(1 for r in payload["readiness_matrix"] if r["ttm_ready"] or r["interim_available"])],
                ["Reconciliation grade D or not fully reconciled", sum(v for k, v in grade_counts.items() if k.upper() == "D" or k == "not_reported")],
                ["Share count verified in cached document", sum(1 for r in payload["readiness_matrix"] if r["share_count_verified"])],
                ["Debt claim verified/present", sum(1 for r in payload["readiness_matrix"] if r["debt_evidence"] in {"verified", "present"} or r["debt_evidence"])],
                ["Cash claim verified/present", sum(1 for r in payload["readiness_matrix"] if r["cash_evidence"] in {"verified", "present"} or r["cash_evidence"])],
                ["Guidance evidence", sum(1 for r in payload["readiness_matrix"] if r["guidance_evidence_count"] > 0)],
                ["Independent forecast present", sum(1 for r in payload["readiness_matrix"] if r["independent_forecast_present"])],
            ],
        )
    )
    lines.append("")
    lines.append(
        "_Grade D / usable-not-fully-reconciled is not a failure to throw the statements away; it prevents valuation-grade reliance until reconciliation gaps and missing claims are resolved. Claim statuses (cash, debt, leases, minority, preferred, shares) are kept per issuer in the XLSX matrix._"
    )
    lines.append("")
    lines.append("## 4. Independent valuations, expected returns and anomalies")
    lines.append("")
    vals = payload["valuations"]
    lines.append(
        f"Publishable independent valuations: **{vals['publishable_count']}** issuer(s), **{fmt_pct(vals['publishable_nav_share_research_eligible'])}** of research-eligible NAV. Diagnostic/withheld: {vals['diagnostic_only_count']}; "
        f"high absolute gaps ≥40%: {vals['high_gap_count_ge_40pct']}; median absolute gap among publishable: {fmt_num(vals['median_abs_gap_pct'])}%; "
        f"valuation-currency/market mismatch: {vals['valuation_currency_mismatch_count']}."
    )
    lines.append("")
    lines.append(
        md_table(
            ["Issuer", "Publishable", "Status", "Base value/share", "Market price", "Gap %", "Expected return", "Basis", "Flags"],
            [
                [
                    f"{v['ticker']} — {v['issuer_name']}",
                    v["publishable"],
                    v["valuation_status"],
                    fmt_num(v["base_value_per_share"]),
                    fmt_num(v["market_price"]),
                    fmt_num(v["gap_pct"]),
                    fmt_num(v["expected_return"], 4),
                    v["expected_return_basis"],
                    "; ".join(v["flags"]),
                ]
                for v in vals["annotated"]
            ],
        )
    )
    lines.append("")
    lines.append("**Anomaly investigation:**")
    lines.append(
        "- The independent DCF values for several large issuers sit far below observed market prices while peer-relative outputs can be much higher. Reverse-DCF/break-even evidence indicates implausible terminal-growth or growth/margin assumptions would be required to bridge some gaps. This is treated as a model-assumption and market-expectations question, not proof the market is wrong; no valuation target is presented as a trade instruction."
    )
    lines.append(
        "- Publishable Adobe is the notable opposite gap (intrinsic above market) and carries unresolved-guidance/adversarial conditions; its FY2027 guidance is materially below an earlier independent forecast, so the gap should not be read as an automatic buying opportunity."
    )
    lines.append(
        "- Five full-research issuers are withheld at `conditional_on_unresolved_claims` or `complete_claims_observed` by the current claim-bounds/stability gates. The earlier frozen report recorded 10 publishable valuations; the current snapshot has 5 publishable and 5 withheld by claim-bounds validation. The stricter gate is economically meaningful, although the exact share of the difference attributable to gate changes versus snapshot/evidence state was not isolated in the audit; claim-bounds packaging of cached evidence is a tractable improvement."
    )
    lines.append(
        "- **Verification warning:** one conditional publishable expected return lies above its production-reported upside bound (both negative); bound ordering/definition should be reviewed. It does not affect allocation because allocation eligibility is zero and no automated action consumes the figure."
    )
    lines.append(
        f"- Allocation eligibility is **{vals['allocation_eligibility_count']}** because publication permission is not allocation permission. Recurring blockers are high-severity adversarial challenges, red-flag coverage gaps, manual review, claim-bounds validation gaps and model uncertainty. This is currently a necessary safeguard rather than an apparent routing defect; zero allocation eligibility means no automatic valuation-driven action."
    )
    lines.append("")
    lines.append("## 5. Company research findings and thesis watch items")
    lines.append("")
    if payload["incremental_research_actions"]:
        for action in payload["incremental_research_actions"]:
            result = action.get("result") or {}
            lines.append(f"### {action.get('ticker')} — {action.get('action_id')} ({action.get('status')}, €{float(action.get('cost_eur') or 0):.4f})")
            lines.append("")
            lines.append(f"*Research question:* {action.get('question')}")
            lines.append("")
            for finding in (result.get("findings") or [])[:8]:
                if not isinstance(finding, dict):
                    continue
                cite = ", ".join(finding.get("evidence_ids") or [])[:160]
                lines.append(f"- **{finding.get('claim_type', 'unknown')}**: {finding.get('statement')} _(evidence: {cite or 'none'}; confidence: {finding.get('confidence', 'n/a')})_")
            if result.get("supported_conclusions"):
                lines.append("")
                lines.append("**Supported conclusions:** " + " ".join(f"{c}" for c in result["supported_conclusions"][:4]))
            if result.get("unresolved_questions"):
                lines.append("")
                lines.append("**Unresolved questions:** " + "; ".join(str(q) for q in result["unresolved_questions"][:5]))
            if result.get("contradicting_evidence"):
                lines.append("")
                lines.append("**Counterevidence/limits:** " + "; ".join(str(q) for q in result["contradicting_evidence"][:4]))
            lines.append("")
    else:
        lines.append("No live targeted research actions have been completed yet.")
        lines.append("")
    lines.append("### Existing verified case-study context (public evidence)")
    lines.append("")
    lines.append(
        "- **Oil sensitivity (ExxonMobil/Delta):** the corrected period-basis chain gives a usable after-tax sensitivity for scenario activation; the full chain preserves tax scope and flags extrapolation beyond the disclosed annual period. It does not by itself become a trade."
    )
    lines.append(
        "- **European defence orders (Rheinmetall/Leonardo):** verified order/call-off evidence exists for part of the value chain, but international issuer financial-statement acquisition remains blocked by format/identity constraints; portfolio exposure cannot be valued from these documents alone."
    )
    lines.append(
        "- **Semiconductor export restrictions (ASML/TSMC/NVIDIA):** the rule and product scope are documented, but a quantified earnings effect requires issuer-specific revenue/product exposure and duration evidence; no automatic quantification is adopted."
    )
    lines.append(
        "- **Thesis watch items:** monitor management guidance credibility, ARR/booking deceleration, content/sports rights obligations, export-control scope changes, medical-cost/utilization trends, lease/tenant concentration for REITs, and factor-sensitive capital intensity. Verified observations are separated from conditional inferences in the JSON and XLSX."
    )
    lines.append("")
    lines.append("## 6. Macroeconomic and sector context")
    lines.append("")
    macro = payload["macro_sector"]
    us = macro.get("us_macro") or {}
    glob = macro.get("global_macro") or {}
    lines.append(
        f"Status: **{macro.get('status')}** as of {macro.get('as_of')}; stale series: {', '.join(macro.get('stale_series') or []) or 'none'}; missing: {', '.join(macro.get('missing_series') or []) or 'none'}."
    )
    lines.append("")
    lines.append(
        md_table(
            ["Macro indicator", "Value", "Note"],
            [
                ["US headline CPI YoY", fmt_pct(us.get("headline_cpi_yoy"), 2), f"date {us.get('headline_cpi_date')}"],
                ["US core CPI YoY", fmt_pct(us.get("core_cpi_yoy"), 2), "dated FRED series"],
                ["US unemployment rate", fmt_num(us.get("unemployment_rate"), 1), "percent"],
                ["US industrial production YoY", fmt_pct(us.get("industrial_production_yoy"), 2), "dated"],
                ["US consumer sentiment", fmt_num(us.get("consumer_sentiment"), 1), "index"],
                ["Global 10y-2y curve", fmt_num(glob.get("curve_10y_2y"), 2), "pp"],
                ["Global 10y real yield", fmt_num(glob.get("real_yield_10y"), 2), "percent"],
                ["Global HY spread", fmt_num(glob.get("hy_credit_spread"), 2), "percent"],
                ["Global financial conditions", fmt_num(glob.get("financial_conditions"), 2), "NFCI index"],
                ["Brent oil", fmt_num(glob.get("brent_oil"), 2), "USD/bbl"],
            ],
        )
    )
    lines.append("")
    lines.append(f"Sector view: **{macro.get('sector_status')}** (price-only cached ETF proxy; ~1-year window).")
    lines.append("")
    lines.append(
        md_table(
            ["Sector", "Proxy", "1m", "3m", "6m", "12m", "Relative 6m vs SPY", "Above 200d", "Signal"],
            [
                [
                    s.get("sector"),
                    s.get("proxy_etf"),
                    fmt_pct(s.get("return_1m")),
                    fmt_pct(s.get("return_3m")),
                    fmt_pct(s.get("return_6m")),
                    fmt_pct(s.get("return_12m")),
                    fmt_pct(s.get("relative_6m")),
                    s.get("above_200d_average"),
                    s.get("signal") or s.get("source_note"),
                ]
                for s in macro.get("sector_conditions") or []
            ],
        )
    )
    lines.append("")
    lines.append(
        "These are dated, limited inputs. The full sector operating/valuation builder lacked required live inputs; no sector-rotation call is made. Macro conditions do not substitute for company-level verified evidence."
    )
    lines.append("")
    lines.append("## 7. Shared economic exposures, dependencies and scenarios")
    lines.append("")
    dep = payload["dependencies"]
    lines.append(
        f"Quantified dependency graphs exist for **{dep['with_quantified_dependencies']}** of **{dep['eligible_issuers']}** research-eligible issuers, covering **{fmt_pct(dep['quantified_issuers_weight_share'])}** of research-eligible NAV. Active dependency edges: {dep['with_active_dependencies']}. Coverage is concentrated in the full-research subset; this is not portfolio-wide sensitivity."
    )
    lines.append("")
    if dep["rows"]:
        lines.append(
            md_table(
                ["Ticker", "Active edges", "Quantitative edges", "Affecting statements", "Affecting valuation"],
                [[d["ticker"], d["active_edges"], d["quantitative_edges"], d["affecting_statements"], d["affecting_valuation"]] for d in dep["rows"]],
            )
        )
        lines.append("")
    lines.append("### Stress and hypothetical scenario reconstruction")
    lines.append("")
    lines.append(
        md_table(
            ["Scenario", "Computed loss % NAV", "Unresolved exposure % NAV", "Assessment", "Unresolved risk count"],
            [
                [
                    s["label"],
                    "n/a" if s.get("impact_pct_nav") is None else fmt_pct((s.get("impact_pct_nav") or 0) / 100, 2),
                    fmt_pct((s.get("unresolved_exposure_pct_nav") or 0) / 100, 2),
                    s["assessment_status"],
                    s.get("unresolved_stress_risks"),
                ]
                for s in payload["stress"]
            ],
        )
    )
    lines.append("")
    lines.append(
        "**Conditional scenario interpretations (hypothetical, not forecasts):** a global equity drawdown of 20% is estimated at ~18.7% NAV loss from the production stress map; a global recession at ~23.4%; stagflation at ~14.0%. AI capex contraction, oil +50%, rates +100bp, Taiwan disruption and semiconductor decline show 8.9–38.3% of NAV in unresolved exposure, so no point estimate is trusted. Double-counting and shared-factor overlap are flagged in the stress engine and not eliminated."
    )
    lines.append("")
    lines.append("## 8. Portfolio usefulness, conditional conclusions and non-actions")
    lines.append("")
    lines.append(
        md_table(
            ["ID", "Type", "Horizon", "Scope", "Statement", "Status", "Counterevidence / limit"],
            [[c["id"], c["type"], c["horizon"], c["scope"], c["statement"], c["status"], c["counterevidence_or_limit"]] for c in payload["conditional_conclusions"]],
        )
    )
    lines.append("")
    lines.append(
        "No event-created opportunity clears all required criteria (verified event + supported economic transmission + no conflict with existing thesis + price adds expected return + sizing/risk eligibility); therefore no automatic buy/sell action is reported. Event-driven opportunities remain conditional on missing evidence rather than treated as noise or as trades."
    )
    lines.append("")
    lines.append("## 9. Costs, warm-cache experiment and verification")
    lines.append("")
    cv = payload["cost_value"]
    lines.append(
        md_table(
            ["Cost/value metric", "Value"],
            [
                ["Baseline AI ledger (all history)", fmt_eur(cv["baseline_ledger_eur"], 6)],
                ["Additional application AI spend this experiment", fmt_eur(cv["additional_application_ai_spend_eur"], 6)],
                ["Budget cap", fmt_eur(cv["budget_cap_eur"], 2)],
                ["Completed / failed actions", f"{cv['completed_actions']} / {cv['failed_actions']}"],
                ["Findings (verified facts / total)", f"{cv['verified_fact_findings']} / {cv['total_findings']}"],
                ["Supported conclusions", cv["supported_conclusions"]],
                ["Free acquisition primary disclosures / structured commitments", f"{cv['free_acquisition_disclosures']} / {cv['free_acquisition_commitments']}"],
                ["Warm-cache incremental AI cost", fmt_eur(cv.get("warm_cache_replay_ai_eur"), 6)],
                ["Warm-cache saving vs cold replay", fmt_eur(cv.get("warm_cache_saving_eur"), 6)],
            ],
        )
    )
    lines.append("")
    lines.append(cv["assessment"])
    lines.append("")
    if payload.get("warm_cache"):
        lines.append("**Warm-cache experiment:** " + json.dumps({k: v for k, v in payload["warm_cache"].items() if k not in {"notes"}}, default=str)[:1000])
        lines.append("")
    if payload.get("verification"):
        lines.append("**Independent verification:** " + json.dumps(payload["verification"], indent=1, default=str)[:1800])
        lines.append("")
    lines.append("## 10. Research priorities and next actions")
    lines.append("")
    lines.append(
        md_table(
            ["Rank", "Ticker", "Research-eligible NAV weight", "Mode", "Primary root cause", "Blockers", "Next step"],
            [[i["rank"], i["ticker"], fmt_pct(i["weight_of_research_eligible"]), i["mode"], i["primary_root_cause"], "; ".join(i["blockers"]), i["next_step"]] for i in payload["next_priorities"]],
        )
    )
    lines.append("")
    lines.append("### What would improve confidence most")
    lines.append("")
    for idx, item in enumerate(payload["next_priorities"][:5], start=1):
        lines.append(f"{idx}. **{item['ticker']}** — {item['next_step']}. First blockers: {', '.join(item['blockers'][:4])}. This is a research-evidence priority, not a recommendation to trade.")
    lines.append("")
    lines.append("### Remaining priorities beyond this milestone")
    lines.append("")
    lines.append("- Complete the statements-only to full-research pipeline for economically weighted issuers; do not mistake accounting usability for valuation readiness.")
    lines.append("- Resolve claim-bounds packaging/identity for the five full-research issuers currently withheld at publication, then rigorously keep allocation safeguards.")
    lines.append("- Add an international primary-source route (ESEF direct-report or equivalent) for the three missing issuers; no paid substitute.")
    lines.append("- Build operating-cycle sector views from dated filings/FRED series and refresh stale macro series within a documented cutoff.")
    lines.append("- Expand quantified dependency mapping beyond the 10 full-research issuers, prioritizing shared energy/rates/AI-capex channels.")
    lines.append("")
    lines.append("## 11. Limitations and audit trail")
    lines.append("")
    for item in payload["limitations"]:
        lines.append(f"- {item}")
    lines.append("")
    lines.append(
        "**Reproducibility artifacts:** manifest at `.cache/rebuild/portfolio/m7_5_5/manifest.json` + sha256; snapshot at `.cache/rebuild/portfolio/m7_5_5/inputs/portfolio_snapshot.json`; per-checkpoint summaries under `checkpoints/<A–F>/`; private AI action records including supplied evidence and validation status under `ai_actions/`; acquisition summary under `acquisition/`. Committed sanitized audit documents: `docs/audit/m7_5_5_acceptance.md`, `m7_5_5_progressive_experiment.json`, `m7_5_5_financial_quality.md`, `m7_5_5_cost_benefit.md`, `m7_5_5_remaining_priorities.md`."
    )
    lines.append("")
    lines.append(
        "This report does not constitute personalised investment advice and does not place orders. Market prices, FX and cached filings are dated as recorded in the manifest; stale or missing inputs are treated as unknown, not neutral."
    )
    return "\n".join(lines)


def main() -> int:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    payload = build_report_payload()
    common.write_json(PRIVATE_JSON, payload)
    PRIVATE_MD.write_text(render_markdown(payload) + "\n", encoding="utf-8")
    from invest.valuation.workbook import write_xlsx

    write_xlsx(payload["xlsx_sheets"], PRIVATE_XLSX)
    print(
        json.dumps(
            {"md": str(PRIVATE_MD), "json": str(PRIVATE_JSON), "xlsx": str(PRIVATE_XLSX), "md_chars": PRIVATE_MD.stat().st_size, "sheets": [s["name"] for s in payload["xlsx_sheets"]]}, indent=2
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
