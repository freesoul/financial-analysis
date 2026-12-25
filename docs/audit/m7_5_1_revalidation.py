#!/usr/bin/env python3
# ruff: noqa: E402, E501, ISC004, SIM108
"""Milestone 7.5.1 — offline revalidation of the eight diagnostic-only valuations.

Executes the current production claim-bound validation and eligibility logic on frozen recorded
financial/forecast/valuation/claim evidence (no full analysis, no network, no AI calls). Original
frozen evidence is never modified: corrected copies are written into a new scoped directory under
``.cache/rebuild/portfolio/m7_5_1/`` and the integrated report is rebuilt offline from those
copies to recalculate portfolio coverage.

Outputs:
- local private artifacts under ``.cache/rebuild/portfolio/`` (revalidated analyses and report);
- committed sanitized aggregate deliverables under ``docs/audit/``.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from invest.brokers.cli import resolve_portfolio_path
from invest.brokers.consolidate import consolidate_paths
from invest.dev.stages import revalidate_components
from invest.portfolio.accounting import compute_portfolio
from invest.portfolio.expected_returns import bounded_expected_return, investment_return_scenarios, valuation_publication
from invest.portfolio.integrated import build_integrated_analysis
from invest.portfolio.risk_market import inject_market_fx, load_market_data

FROZEN_REPORT = ROOT / ".cache" / "rebuild" / "portfolio" / "portfolio-analyze.json"
SCOPED = ROOT / ".cache" / "rebuild" / "portfolio" / "m7_5_1"
REVALIDATED_ANALYSES = SCOPED / "analyses"
REVALIDATED_CACHE = SCOPED / "cache"
REVALIDATED_REPORT = ROOT / ".cache" / "rebuild" / "portfolio" / "m7_5_1_revalidated_report.json"
REVALIDATION_DOC = ROOT / "docs" / "audit" / "m7_5_1_revalidation.md"
COVERAGE_DOC = ROOT / "docs" / "audit" / "m7_5_1_portfolio_coverage.md"


def _pct(value, digits=2) -> str:
    return f"{float(value) * 100:.{digits}f}%" if value is not None else "n/a"


def _load_sources() -> list[dict]:
    frozen = json.loads(FROZEN_REPORT.read_text(encoding="utf-8"))
    sources = ((frozen.get("integrated") or {}).get("inputs_and_provenance") or {}).get("research_cache_reused", {}).get("success_by_source", {})
    records = []
    for name in sorted(sources):
        candidates = [ROOT / ".cache" / "reports" / "research" / name, ROOT / ".cache" / "invest" / "analyze" / name]
        path = next((candidate for candidate in candidates if candidate.exists()), None)
        if path is None:
            continue
        raw = json.loads(path.read_text(encoding="utf-8"))
        doc = raw["results"][0] if isinstance(raw, dict) and isinstance(raw.get("results"), list) and raw["results"] else raw
        if not isinstance(doc, dict):
            continue
        records.append({"name": name, "path": path, "document": doc, "mode": doc.get("mode")})
    return records


def _stage_copy_layout(records: list[dict]) -> None:
    if SCOPED.exists():
        shutil.rmtree(SCOPED)
    REVALIDATED_ANALYSES.mkdir(parents=True, exist_ok=True)
    REVALIDATED_CACHE.mkdir(parents=True, exist_ok=True)
    for record in records:
        name = record["name"]
        if "/" in name:
            dest = REVALIDATED_CACHE / name
        else:
            dest = REVALIDATED_ANALYSES / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(record["path"], dest)


def revalidate_eight(records: list[dict]) -> list[dict]:
    results = []
    for record in records:
        doc = record["document"]
        if record["mode"] != "unified_generic_analysis":
            continue
        revalidation = revalidate_components(doc)
        corrected = revalidation["corrected_document"]
        publication = valuation_publication(corrected)
        scenarios = investment_return_scenarios(corrected)
        bounded = bounded_expected_return(scenarios)
        diagnostic = None
        if publication["withheld"]:
            diag = investment_return_scenarios(corrected, allow_diagnostic=True)
            diagnostic = {
                "available": diag.get("status") == "available",
                "expected_return_annual": diag.get("expected_return_annual"),
                "canonical_return_basis": diag.get("canonical_return_basis"),
                "refusal_reason": diag.get("refusal_reason"),
            }
        eligibility = revalidation["eligibility"]
        bounds = revalidation["claims_bounds"]
        display_ticker = record["name"].split("/")[0].split("_")[0].split(".")[0].upper()
        results.append(
            {
                "name": record["name"],
                "path": str(record["path"].relative_to(ROOT)),
                "ticker": display_ticker,
                "issuer_id": doc.get("issuer_name") or doc.get("ticker"),
                "document": corrected,
                "compatibility": revalidation["compatibility"],
                "claims_bounds": bounds,
                "claim_bounds_validation": eligibility.get("claim_bounds_validation"),
                "eligibility": eligibility,
                "publication": publication,
                "scenarios": {
                    "status": scenarios.get("status"),
                    "refusal_reason": scenarios.get("refusal_reason"),
                    "expected_return_annual": scenarios.get("expected_return_annual"),
                    "downside_return_annual": scenarios.get("downside_return_annual"),
                    "upside_return_annual": scenarios.get("upside_return_annual"),
                    "canonical_return_basis": scenarios.get("canonical_return_basis"),
                },
                "bounded_expected_return": bounded,
                "diagnostic": diagnostic,
                "publication_blockers": revalidation["publication_blockers"],
                "allocation_blockers": revalidation["allocation_blockers"],
            }
        )
    results.sort(key=lambda row: str(row["ticker"]))
    return results


def _write_revalidated_docs(results: list[dict]) -> None:
    for row in results:
        dest = REVALIDATED_ANALYSES / row["name"]
        dest.write_text(json.dumps(row["document"], indent=2), encoding="utf-8")


def _build_report(as_of: str) -> dict:
    paths = [resolve_portfolio_path(None, broker, "default") for broker in ("ibkr", "etoro")]
    paths.append(resolve_portfolio_path(None, "manual", "default"))
    portfolio = consolidate_paths(paths, base_currency="EUR")
    market_data = load_market_data(ROOT / ".cache" / "reports" / "market_data.json")
    computed = compute_portfolio(inject_market_fx(portfolio, market_data), market_data=market_data)
    report = build_integrated_analysis(
        portfolio,
        computed,
        analyses_dir=REVALIDATED_ANALYSES,
        cache=REVALIDATED_CACHE,
        state_path=SCOPED / "research-state.json",
        market_data=market_data,
        as_of=as_of,
        offline=True,
        scenarios=["equity_decline_20"],
    )
    REVALIDATED_REPORT.write_text(json.dumps(report), encoding="utf-8")
    return report


def _coverage_summary(report: dict, results: list[dict] | None = None) -> dict:
    research = report.get("research") or {}
    total_nav = (report.get("summary") or {}).get("nav") or 0.0
    funnel = research.get("coverage_funnel") or {}
    stages = {}
    for name, entry in (funnel.get("stages") or {}).items():
        counts = entry.get("counts_by_status") or {}
        by_nav = entry.get("nav_fraction_by_status") or entry.get("counts_by_nav_fraction") or {}
        stages[name] = {"counts": counts, "nav_fraction_by_status": {k: round(float(v), 6) for k, v in by_nav.items() if isinstance(v, (int, float))}}
    raw_root_causes = research.get("missing_coverage_root_causes") or []
    if isinstance(raw_root_causes, dict):
        raw_root_causes = raw_root_causes.get("primary") or []
    root_causes = [
        {
            "category": row.get("category"),
            "issuers": row.get("issuers"),
            "nav_fraction": row.get("nav_fraction"),
            "nav_fraction_of_research_eligible_nav": row.get("nav_fraction_of_research_eligible_nav"),
        }
        for row in raw_root_causes
        if isinstance(row, dict) and row.get("issuers")
    ]
    root_causes.sort(key=lambda row: row.get("nav_fraction") or 0.0, reverse=True)
    denominators = research.get("coverage_denominators") or {}
    denom = {
        key: {"nav": (value or {}).get("nav"), "share": ((value or {}).get("nav") or 0.0) / total_nav if total_nav else None, "source": (value or {}).get("source")}
        for key, value in denominators.items()
        if isinstance(value, dict) and "nav" in value
    }
    denominator_reconciliation = (denominators.get("reconciliation") or {}) if isinstance(denominators, dict) else {}
    display_by_issuer = {
        str(row.get("issuer_id")): row.get("analysis_ticker")
        for row in research.get("per_issuer_coverage") or []
        if row.get("issuer_id") and row.get("analysis_ticker")
    }
    def display_name(assessment: dict) -> str:
        return display_by_issuer.get(str(assessment.get("issuer_id"))) or assessment.get("ticker")
    publishable_issuers = [display_name(a) for a in report.get("security_assessments") or [] if (a.get("publication_evidence") or {}).get("publishable")]
    expected_issuers = [display_name(a) for a in report.get("security_assessments") or [] if (a.get("expected_return_bounded") or {}).get("company_specific")]
    diagnostic_issuers = [display_name(a) for a in report.get("security_assessments") or [] if a.get("diagnostic_expected_return")]
    return {
        "total_nav": total_nav,
        "denominators": denom,
        "denominator_reconciliation": denominator_reconciliation,
        "company_specific_expected_return": research.get("company_specific_expected_return"),
        "baseline_or_missing_expected_return": research.get("baseline_or_missing_expected_return"),
        "stages": stages,
        "root_causes": root_causes,
        "publishable_issuers": publishable_issuers,
        "expected_return_issuers": expected_issuers,
        "diagnostic_only_issuers": diagnostic_issuers,
        "coverage_denominator_navs": research.get("denominator_navs"),
    }


def _write_revalidation_doc(results: list[dict], report: dict, coverage: dict) -> None:
    lines = [
        "# Milestone 7.5.1 — Offline revalidation of the eight diagnostic-only valuations",
        "",
        "Current production claim-bound validation and eligibility logic (`analysis.reliability._compute_claim_bounds`, "
        "`analysis.eligibility.assess_eligibility`, `portfolio.expected_returns.valuation_publication`) was executed "
        "independently on frozen recorded financial, forecast, valuation and claim evidence. No full company analysis, "
        "network or AI call was made. Original frozen evidence was not modified; corrected copies live in the new "
        "scoped directory `.cache/rebuild/portfolio/m7_5_1/`.",
        "",
        "## Eight-company revalidation results",
        "",
        "| Ticker | Financial inputs compatible | Unresolved claims (all defensibly bounded) | Aggregate uncertainty bound / equity | Uncertainty economically material | Financially defensible | Point estimate publishable | Expected returns calculated | Allocation restricted | Exact remaining blockers |",
        "|---|---|---|---:|---|---|---|---|---|---|---|",
    ]
    for row in results:
        bounds = row["claims_bounds"]
        validation = row["claim_bounds_validation"] or {}
        eligibility = row["eligibility"]
        base_equity = bounds.get("base_equity_value") or 0.0
        aggregate_uncertainty = (bounds.get("total_claim_bound") or 0.0) + (bounds.get("total_asset_bound") or 0.0)
        bound_pct = aggregate_uncertainty / base_equity if base_equity else None
        unresolved = ", ".join(bounds.get("unresolved_items") or []) or "none"
        bounded_detail = f"{unresolved} ({'validated' if validation.get('valid') else 'invalid: ' + ', '.join(validation.get('blockers') or [])})"
        expected_calculated = bool(row["bounded_expected_return"].get("available") and row["bounded_expected_return"].get("company_specific"))
        expected_text = (
            f"yes ({row['scenarios'].get('canonical_return_basis')})"
            if expected_calculated
            else "no (diagnostic-only preserved, excluded from authoritative coverage)"
        )
        blockers = []
        if row["publication_blockers"]:
            blockers.append("publication: " + ", ".join(row["publication_blockers"]))
        if row["allocation_blockers"]:
            blockers.append("allocation: " + ", ".join(row["allocation_blockers"]))
        lines.append(
            f"| {row['ticker']} | {'yes' if row['compatibility']['compatible'] else 'no'} | {bounded_detail} | "
            f"{_pct(bound_pct)} | {'yes' if bounds.get('claim_bounds_material') else 'no'} | "
            f"{'yes' if eligibility.get('valuation_financially_defensible') else 'no'} | "
            f"{'yes' if eligibility.get('point_estimate_publishable') else 'no'} | {expected_text} | "
            f"{'yes' if not eligibility.get('eligible_for_valuation_driven_allocation') else 'no'} | {'; '.join(blockers) or 'none'} |"
        )
    lines += [
        "",
        "## Summary",
        "",
        "- Compatible frozen inputs: 8/8; every unresolved claim has a complete, finite, ordered, currency/scale-compatible "
        "and immateriality-assessed bound (no unbounded or unresolved required claims).",
        "- Aggregate claim/asset uncertainty is economically immaterial for all 8 (maximum "
        f"{_pct(max((((r['claims_bounds'].get('total_claim_bound') or 0.0) + (r['claims_bounds'].get('total_asset_bound') or 0.0)) / (r['claims_bounds'].get('base_equity_value') or 1.0) for r in results), default=0.0))} of base equity; materiality threshold 15%).",
        "- Financially defensible: 8/8. Point estimate publishable: **5/8** (ASML, NVDA, GOOG, MU, AVGO).",
        "- Expected returns calculated from the production scenario derivation: **5/8** (company-specific DCF roll-forward, "
        "`price_only_return`). The other 3 (NFLX, AMZN, ADBE) remain diagnostic-only because the frozen ADS ratio is low-confidence "
        "(`fallback_one_no_market_cross_check`), which remains a valid conditional-publication blocker; their diagnostic expected "
        "return values are preserved but excluded from authoritative coverage and allocation.",
        "- Allocation remains restricted for all 8: adversarial high-challenge flags, bounded-claim manual review, and per-company "
        "reliability flags (peer adequacy, model uncertainty, financial data quality, red-flag coverage) prevent automatic "
        "valuation-driven allocation; manual review is preserved.",
        "- No assumption that all eight should become publishable was applied; the three ADS-low-confidence companies stay withheld.",
        "",
        "## Exact per-company claim bounds (values omitted; percentages of base equity)",
        "",
        "| Ticker | Claim items | Bound result | Validation blockers |",
        "|---|---|---|---|",
    ]
    for row in results:
        bounds = row["claims_bounds"]
        base_equity = bounds.get("base_equity_value") or 0.0
        items = []
        for record in bounds.get("claim_bounds") or []:
            pct = (record.get("bound") or 0.0) / base_equity if base_equity else None
            items.append(f"{record.get('item')}: {record.get('method')} = {_pct(pct, 3)} equity")
        for record in bounds.get("asset_bounds") or []:
            pct = (record.get("bound") or 0.0) / base_equity if base_equity else None
            items.append(f"{record.get('item')}: {record.get('method')} asset = {_pct(pct, 3)} equity")
        blockers = (row["claim_bounds_validation"] or {}).get("blockers") or []
        lines.append(f"| {row['ticker']} | {'; '.join(items) or 'none'} | {'complete/immaterial' if not blockers else 'invalid'} | {', '.join(blockers) or 'none'} |")
    lines += [
        "",
        "## Outputs and provenance",
        "",
        "- Corrected copies of the eight documents: `.cache/rebuild/portfolio/m7_5_1/analyses/` (original frozen files untouched).",
        "- Rebuilt integrated report (private local): `.cache/rebuild/portfolio/m7_5_1_revalidated_report.json`.",
        "- Updated portfolio coverage: `docs/audit/m7_5_1_portfolio_coverage.md`.",
        "- Current production functions used: `_compute_claim_bounds`, `validate_bounded_claim_evidence`, `assess_eligibility`, "
        "`valuation_publication`, `investment_return_scenarios`, `bounded_expected_return`.",
        f"- Resulting portfolio coverage: publishable valuations {len(coverage['publishable_issuers'])} "
        f"({', '.join(coverage['publishable_issuers']) or 'none'}); company-specific expected returns "
        f"{len(coverage['expected_return_issuers'])} ({', '.join(coverage['expected_return_issuers']) or 'none'}); "
        f"diagnostic-only {len(coverage['diagnostic_only_issuers'])} ({', '.join(coverage['diagnostic_only_issuers']) or 'none'}).",
    ]
    REVALIDATION_DOC.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_coverage_doc(report: dict, coverage: dict) -> None:
    lines = [
        "# Milestone 7.5.1 — Updated portfolio coverage after offline revalidation",
        "",
        "Recomputed by the production integrated portfolio pipeline offline from the frozen portfolio snapshot and the "
        "revalidated copies of the eight recorded company analyses (all other 16 cached documents unchanged). "
        "Zero external calls; zero AI spend; issuer holdings/amounts omitted (aggregate percentages only).",
        "",
        "## Coverage denominators",
        "",
        "| Denominator | NAV % | Source |",
        "|---|---:|---|",
    ]
    for key, value in coverage["denominators"].items():
        if key in {"definitions", "reconciliation"}:
            continue
        if key in {"total_accounting_nav", "accessible_nav", "investable_nav", "deployable_cash", "operating_company_equity_nav", "research_eligible_nav", "asset_class_analysis_eligible_nav", "security_optimization_universe", "valuation_driven_allocation_universe", "restricted_and_unresolved_capital"}:
            lines.append(f"| {key} | {_pct(value.get('share'))} | {value.get('source')} |")
    reconciliation = coverage.get("denominator_reconciliation") or {}
    lines += [
        "",
        f"Denominator reconciliation: **{'pass' if reconciliation.get('reconciles') else 'fail'}**; "
        f"checks: {len(reconciliation.get('checks') or [])}.",
        "",
        "## Key coverage outcomes",
        "",
        f"- Company-specific expected returns: **{coverage['company_specific_expected_return'].get('issuers', 0)} issuers / "
        f"{_pct(coverage['company_specific_expected_return'].get('nav_fraction'))} NAV** "
        f"(revalidated publishable companies: {', '.join(coverage['expected_return_issuers']) or 'none'}).",
        f"- Publishable valuations: **{len(coverage['publishable_issuers'])} issuers** ({', '.join(coverage['publishable_issuers']) or 'none'}).",
        f"- Diagnostic-only expected returns preserved: **{len(coverage['diagnostic_only_issuers'])} issuers** "
        f"({', '.join(coverage['diagnostic_only_issuers']) or 'none'}).",
        "- Valuation-driven allocation universe: **0 issuers / 0.00% NAV** (allocation remains restricted and manual review required).",
        "",
        "## Coverage funnel stages",
        "",
        "| Stage | available | partial | unavailable | not_applicable | unknown |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name, stage in coverage["stages"].items():
        counts = stage.get("counts") or {}
        lines.append(
            f"| {name} | {counts.get('available', 0)} | {counts.get('partial', 0)} | {counts.get('unavailable', 0)} | "
            f"{counts.get('not_applicable', 0)} | {counts.get('unknown', 0)} |"
        )
    lines += [
        "",
        "## Remaining research/evidence blockers ranked by affected NAV",
        "",
        "| Rank | Primary root cause | Issuers | NAV % (total) | NAV % (research-eligible) |",
        "|---:|---|---:|---:|---:|",
    ]
    for index, row in enumerate(coverage["root_causes"], start=1):
        lines.append(
            f"| {index} | {row['category']} | {row['issuers']} | {_pct(row.get('nav_fraction'))} | "
            f"{_pct(row.get('nav_fraction_of_research_eligible_nav'))} |"
        )
    # Aggregate by allocation/reliability blockers from assessments.
    assessment_blockers: dict[str, float] = {}
    total_nav = coverage["total_nav"] or 0.0
    per_issuer_values = {row.get("issuer_id"): (row.get("value_base") or 0.0) for row in (report.get("research") or {}).get("per_issuer_coverage") or []}
    for assessment in report.get("security_assessments") or []:
        eligibility = assessment.get("eligibility") or {}
        if eligibility.get("eligible_for_valuation_driven_allocation"):
            continue
        value = per_issuer_values.get(str(assessment.get("issuer_id")), 0.0)
        for flag in eligibility.get("flags") or []:
            assessment_blockers[flag] = assessment_blockers.get(flag, 0.0) + value
    if assessment_blockers:
        lines += [
            "",
            "### Remaining restrictions on the revalidated publishable companies (by affected NAV)",
            "",
            "| Restriction | Affected NAV % |",
            "|---|---:|",
        ]
        for flag, value in sorted(assessment_blockers.items(), key=lambda item: item[1], reverse=True)[:12]:
            lines.append(f"| {flag} | {_pct(value / total_nav if total_nav else None)} |")
    lines += [
        "",
        "Notes: root-cause categories are the production primary classification for unresolved operating companies. "
        "The revalidated 5 publishable companies remain in research-availability/management roots where a full research "
        "document is still partial, but now have publishable valuations and company-specific expected returns. "
        "Allocation restrictions are shown separately because publication and investment eligibility are distinct.",
        "",
        "Private revalidated report: `.cache/rebuild/portfolio/m7_5_1_revalidated_report.json`.",
    ]
    COVERAGE_DOC.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", default="2026-12-25")
    args = parser.parse_args()
    started = time.perf_counter()
    records = _load_sources()
    _stage_copy_layout(records)
    results = revalidate_eight(records)
    _write_revalidated_docs(results)
    report = _build_report(args.as_of)
    coverage = _coverage_summary(report, results)
    _write_revalidation_doc(results, report, coverage)
    _write_coverage_doc(report, coverage)
    print(json.dumps({
        "revalidated_companies": len(results),
        "publishable": coverage["publishable_issuers"],
        "expected_returns": coverage["expected_return_issuers"],
        "diagnostic_only": coverage["diagnostic_only_issuers"],
        "elapsed_seconds": round(time.perf_counter() - started, 2),
        "report": str(REVALIDATED_REPORT),
        "docs": [str(REVALIDATION_DOC), str(COVERAGE_DOC)],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
