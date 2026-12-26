# ruff: noqa: E501, RUF001
"""Regenerate 7.5.3.1 Markdown audit deliverables from authoritative JSON artifacts."""

from __future__ import annotations

import json
from pathlib import Path

AUDIT = Path(__file__).resolve().parent


def load(name: str) -> dict:
    return json.loads((AUDIT / name).read_text(encoding="utf-8"))


def write(name: str, lines: list[str]) -> None:
    (AUDIT / name).write_text("\n".join(lines) + "\n", encoding="utf-8")


def decomposition_md() -> None:
    dec = load("m7_5_3_1_valuation_decomposition.json")
    lines = [
        "# Milestone 7.5.3.1 WP6 — Decomposition of the four existing large valuation changes",
        "",
        "Mode: **RECOMPUTE** on frozen inputs; 0 AI / €0. Machine-readable: `m7_5_3_1_valuation_decomposition.json`.",
        "Generated from the JSON by `m7_5_3_1_generate_markdown.py`; the acceptance runner verifies consistency.",
        "",
        "Exact sequential shift-share bridge in declared order (first-year revenue/margin, subsequent growth, margin convergence, working capital, capex/depreciation, tax, terminal profitability, terminal ROI, claims/currency/shares), plus order-independent one-at-a-time effects and interaction residual. Unrelated inputs held fixed; production `value_company` used; sequential sum reconciles to total within 1e-4 (asserted).",
        "",
        "| Company | A baseline | D legacy guidance | Old change | Explicit PV Δ | Terminal PV Δ | Bridge Δ | Recon error | Top sequential dimensions |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for ticker, case in dec["cases"].items():
        rep, d = case["reproduced_old_case"], case["decomposition"]
        top = ", ".join(
            f"{name}={value:+.2f}"
            for name, value in sorted(
                [(row["dimension"], row["delta_value_per_share"]) for row in case["sequential_bridge"]],
                key=lambda pair: abs(pair[1] or 0.0),
                reverse=True,
            )[:4]
        )
        lines.append(
            f"| {ticker} | {rep['historical_baseline']:.2f} | {rep['old_guidance_or_combined']:.2f} | {(rep['change_pct'] or 0) * 100:+.2f}% | "
            f"{d['delta_pv_explicit_total']:,.1f} | {d['delta_pv_terminal_value_total']:,.1f} | {d['delta_equity_bridge_total']:,.1f} | "
            f"{d['sequential_reconciliation_error']:.8f} | {top} |"
        )
    lines += ["", "## Verified economic/mathematical causes", ""]
    for ticker, case in dec["cases"].items():
        lines.append(f"### {ticker}")
        lines += [f"- {finding}" for finding in case["guidance_verification"]["verification_findings"]]
        d = case["decomposition"]
        lines.append(
            f"- Exact delta {d['total_delta_value_per_share']:.2f}/share; OAT sum {d['sum_one_at_a_time_deltas']:.2f}; interaction {d['interaction_residual']:.2f}; "
            f"PV explicit {d['delta_pv_explicit_total']:,.1f} vs PV terminal {d['delta_pv_terminal_value_total']:,.1f} (reporting m)."
        )
        lines.append("")
    lines += [
        "## Extrapolation comparison (A–E)",
        "",
        "| Company | A baseline | B independent | B Δ% | C explicit-period guidance then independent | C Δ% | D legacy guidance | D Δ% | E reconciled final | E Δ% | Independent basis |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for ticker, case in dec["cases"].items():
        ex = case["extrapolation_comparison"]

        def fmt(value, pct=False):
            if value is None:
                return "n/a"
            return f"{value * 100:+.2f}%" if pct else f"{value:.2f}"

        lines.append(
            f"| {ticker} | {fmt(ex['A_historical_baseline'])} | {fmt(ex['B_independent_operating'])} | {fmt(ex['B_change_pct'], True)} | "
            f"{fmt(ex['C_guidance_explicit_then_independent'])} | {fmt(ex['C_change_pct'], True)} | {fmt(ex['D_legacy_guidance_extrapolation'])} | "
            f"{fmt(ex['D_change_pct'], True)} | {fmt(ex['E_evidence_reconciled_final'])} | {fmt(ex['E_change_pct'], True)} | {ex['independent_basis_kind'] or 'refused'} |"
        )
    lines += [
        "",
        "C applies guidance only for its explicitly covered period and then returns to the independent path (persistent level effect only); D reproduces the old full-horizon guidance extrapolation; E is the adopted final forecast (independent default). TSM has no guidance-blind identity and E remains the historical baseline rather than applying stale FY2026 guidance.",
    ]
    write("m7_5_3_1_valuation_decomposition.md", lines)


def forecasts_md() -> None:
    of = load("m7_5_3_1_operating_forecasts.json")
    lines = [
        "# Milestone 7.5.3.1 WP4/WP5 — Independent operating forecasts and guidance reconciliation",
        "",
        "Mode: **RECOMPUTE** on frozen evidence + cached public documents; 0 AI / €0. Machine-readable: `m7_5_3_1_operating_forecasts.json`.",
        "",
        "The independent path accepts only point-in-time historical operating observations and reported financial history; it has no management-guidance, analyst, market-implied or guidance-influenced assumption inputs and is frozen before guidance reconciliation.",
        "",
        "| Company | Available | Basis / mechanism | Base year | Base revenue | Forecast years | Growth history (3) | Operating margin y1 | Explained share | Residual | Observations | Confidence | Reconciliation outcomes |",
        "|---|---|---|---:|---:|---|---:|---:|---:|---:|---:|---|---|",
    ]
    for ticker, case in of["current_cases"].items():
        f, r = case["independent_forecast"], case["guidance_reconciliation"]
        growth = ", ".join(f"{x * 100:.1f}%" for x in (f.get("revenue_growth") or [])[:3]) or "n/a"
        margin = f"{f['operating_margin'][0]:.1%}" if f.get("operating_margin") else "n/a"
        lines.append(
            f"| {ticker} | {f.get('available')} | {f.get('basis_kind') or 'refused'} | {f.get('base_year') or 'n/a'} | {f.get('base_revenue') or 0:,.1f} | "
            f"{f.get('forecast_years')} | {growth} | {margin} | {f.get('explained_share_history') if f.get('explained_share_history') is not None else 'n/a'} | "
            f"{f.get('unexplained_residual_share') if f.get('unexplained_residual_share') is not None else 'n/a'} | {f.get('observation_count') or 0} | "
            f"{f.get('confidence') or 'n/a'} | {', '.join(r.get('outcomes') or []) or 'n/a'} |"
        )
    lines += [
        "",
        "Basis distinction: NFLX memberships x derived ARPU; ADBE/MSFT product-line component revenue trends with explicit residual; ASML new-system units x realized price; DAL capacity x load factor x yield with explicit 18% non-passenger residual; TSM refused. Guidance never automatically replaces the independent forecast; material disagreement is retained with wider scenario uncertainty, and incompatible/stale/current-year guidance is marked `incompatible_basis`.",
        "",
        "## Historical point-in-time diagnostic",
        "",
        "| Company | Cutoff | Base year | Base revenue | Realized next year | Flat error | Trend error | Independent error | Guidance@cutoff error |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for ticker, b in of["historical_point_in_time_diagnostic"]["cases"].items():
        comps = b["comparison"]

        def err(key, comps=comps):
            value = comps.get(key)
            return "n/a" if value is None else f"{value['percentage_error'] * 100:+.2f}%"

        lines.append(
            f"| {ticker} | {b['cutoff']} | {b['base_year']} | {b['base_revenue']:,.0f} | {b['realized_next_year_revenue']:,.0f} | "
            f"{err('flat_baseline')} | {err('historical_financial_trend')} | {err('independent_operating_forecast')} | {err('management_guidance_available_at_cutoff')} |"
        )
    lines += [
        "",
        of["historical_point_in_time_diagnostic"]["note"],
        "",
        "Limitations: many issuers lack multi-period comparable KPI histories; segment coverage is weak; ASML lacks enough comparable vintage observations at 2024-12-31 (refused there but available at current cutoff); DAL is low-confidence two-annual-period identity; NFLX memberships disclosure stops at 2024-12-31 and is preserved/marked stale.",
    ]
    write("m7_5_3_1_operating_forecasts.md", lines)


def guidance_md() -> None:
    gb = load("m7_5_3_1_guidance_benchmark.json")
    agg = gb["aggregate"]
    lines = [
        "# Milestone 7.5.3.1 WP7 — Full-document guidance benchmark",
        "",
        "Mode: **VALIDATE** on complete cached primary documents; 0 AI / €0. Labels independently authored and frozen before evaluation (`m7_5_3_1_full_document_guidance_labels.json`); extractor output not ground truth. Machine-readable: `m7_5_3_1_guidance_benchmark.json`.",
        "",
        "| Document | Issuer | Form | Expected | Predicted | Detection TP/FP/FN | Commitment precision / recall | Fully correct TP | FP | FN | Duplicates |",
        "|---|---|---|---:|---:|---|---|---:|---:|---:|---:|",
    ]
    for doc in gb["documents"]:
        m = doc["metrics"]
        cc = m["commitment_level"]
        prec = cc["true_positives"] / (cc["true_positives"] + cc["false_positives"] + cc["duplicates"]) if (cc["true_positives"] + cc["false_positives"] + cc["duplicates"]) else None
        rec = cc["true_positives"] / (cc["true_positives"] + cc["false_negatives"]) if (cc["true_positives"] + cc["false_negatives"]) else None
        lines.append(
            f"| {doc['title']} | {doc['ticker']} | {doc['form']} | {m['expected_commitment_count']} | {m['predicted_commitment_count']} | "
            f"{m['detection']['true_positives']}/{m['detection']['false_positives']}/{m['detection']['false_negatives']} | "
            f"{'n/a' if prec is None else f'{prec * 100:.2f}%'} / {'n/a' if rec is None else f'{rec * 100:.2f}%'} | {m['fully_correct']['true_positives']} | {cc['false_positives']} | {cc['false_negatives']} | {cc['duplicates']} |"
        )
    lines += [
        "",
        "## Aggregate",
        "",
        "| Metric | Numerator / denominator | Actual | Target |",
        "|---|---:|---:|---:|",
        f"| Commitment-level precision incl. duplicates | {agg['commitment_level']['true_positives']}/{agg['commitment_level']['true_positives'] + agg['commitment_level']['false_positives'] + agg['commitment_level']['duplicates']} | {agg['commitment_level']['precision']:.2%} | ≥95% |",
        f"| Commitment-level precision excl. duplicates | {agg['commitment_level']['true_positives']}/{agg['commitment_level']['true_positives'] + agg['commitment_level']['false_positives']} | {agg['commitment_level']['precision_excluding_duplicates']:.2%} | — |",
        f"| Commitment-level recall | {agg['commitment_level']['true_positives']}/{agg['commitment_level']['true_positives'] + agg['commitment_level']['false_negatives']} | {agg['commitment_level']['recall']:.2%} | ≥90% |",
        f"| Fully correct precision | {agg['fully_correct']['true_positives']}/{agg['predicted_commitments']} | {agg['fully_correct']['precision']:.2%} | — |",
        f"| Fully correct recall | {agg['fully_correct']['true_positives']}/{agg['expected_commitments']} | {agg['fully_correct']['recall']:.2%} | — |",
        f"| Numeric accuracy | — | {agg['numeric_accuracy']:.2%} | — |",
        f"| Unit accuracy | — | {agg['unit_accuracy']:.2%} | — |",
        f"| Fiscal-period accuracy | — | {agg['fiscal_period_accuracy']:.2%} | — |",
        f"| Accounting-basis accuracy | — | {agg['accounting_basis_accuracy']:.2%} | — |",
        f"| FX/currency-neutral accuracy | — | {agg['fx_basis_accuracy']:.2%} | — |",
        f"| Duplicate predictions | — | {agg['duplicate_predictions']} | report |",
        "",
        f"Documents: {agg['documents']} across {agg['issuers']} issuers; foreign {', '.join(agg['foreign_issuers'])}; no-guidance document {', '.join(agg['documents_without_guidance'])}. One duplicate historical table-row prediction remains (DAL adjusted operating margin 11.1%); failures are preserved in JSON.",
    ]
    write("m7_5_3_1_guidance_benchmark.md", lines)


def component_md() -> None:
    comp = load("m7_5_3_1_component_testing.json")
    ts = comp["timing_summary"]
    lines = [
        "# Milestone 7.5.3.1 WP8/WP9 — Component execution and perturbation checks",
        "",
        "All offline; 0 external calls; 0 AI; €0. Machine-readable: `m7_5_3_1_component_testing.json`.",
        "",
        "| Command | Elapsed (s) | External | AI | Validation | Cache |",
        "|---|---:|---:|---:|---|---|",
    ]
    for row in comp["commands"]:
        cache = row.get("cache") or {}
        lines.append(
            f"| `{row['command']}` | {row['elapsed_seconds']:.3f} | {row['external_calls']} | {row['ai_calls']} | {row['validation_status']} | {cache.get('mode')} hits={cache.get('cache_hits')} misses={cache.get('cache_misses')} |"
        )
    lines += [
        "",
        f"Max stage time **{ts['max_stage_seconds']:.3f}s**; all <5s **{ts['under_five_seconds_all']}**; total **{ts['total_wall_seconds']:.2f}s**; all returncodes zero **{ts['all_returncodes_zero']}**; zero external/AI **{ts['all_zero_external_calls'] and ts['all_zero_ai_calls']}**.",
        "",
        "## Perturbations",
        "",
        "| Perturbation | Result |",
        "|---|---|",
    ]
    g = comp["perturbations"]["management_guidance_to_commitments_and_independent_isolation"]
    k = comp["perturbations"]["operating_kpi_to_independent_forecast"]
    v = comp["perturbations"]["upstream_operating_kpi_to_intrinsic_value"]
    lines += [
        f"| Guidance change | commitments {g['before_commitments']} → {g['after_commitments']} with new FY2028 target {g['new_fy2028_revenue']}; independent forecast unchanged={g['independent_forecast_unchanged']} |",
        f"| Eligible KPI perturbation | changed series={k['eligible_kpi_series_changed']}; forecast changed={k['eligible_kpi_changes_forecast']}; unrelated KPI changed={k['unrelated_kpi_changes_forecast']} |",
        f"| Eligible KPI → forecast → valuation | {v['baseline_forecast_value_per_share']:.2f} → {v['eligible_kpi_perturbed_forecast_value_per_share']:.2f}; changed={v['changed']} |",
        "",
        "## Stage map",
        "",
    ]
    lines += [f"- **{name}**: `{cmd}`" for name, cmd in comp["required_stage_map"].items()]
    lines += [
        "",
        "Every stage exposes inputs, selected evidence, outputs, refusals/missing information, validation checks, elapsed/external/AI/cost and cache fields through `run-stage`. Targeted live public acquisition: `scripts/dev.py acquire-operating-documents --live` and `acquire-guidance --live`; offline stages make zero external requests.",
    ]
    write("m7_5_3_1_component_testing.md", lines)


def production_md() -> None:
    pi = load("m7_5_3_1_production_integration.json")
    lines = [
        "# Milestone 7.5.3.1 WP2 — Production integration audit",
        "",
        "Mode: static wiring audit + isolated parity check on frozen ADBE inputs; 0 external / 0 AI. Machine-readable: `m7_5_3_1_production_integration.json`.",
        "",
        "## Wiring checks",
        "",
    ]
    lines += [f"- {'PASS' if value else 'FAIL'} — `{key}`" for key, value in pi["wiring_checks"].items()]
    lines += [
        "",
        f"All wiring checks pass **{pi['all_wiring_checks_pass']}**; parity **{pi['parity_stage_result']['parity']}**; mismatches {pi['parity_stage_result']['mismatches']}; parity stage elapsed {pi['parity_stage_result']['elapsed_seconds']}s.",
        "",
        "## Discrepancies discovered and fixed",
        "",
        "| ID | Capability | Before | After |",
        "|---|---|---|---|",
    ]
    for item in pi["discrepancies"]:
        lines.append(f"| {item['id']} | {item['capability']} | {item['before']} | {item['after']} |")
    lines += ["", "Shared production services:", ""]
    lines += [f"- `{name}`" for name in pi["shared_production_services"]]
    lines += [
        "",
        "Verification: direct production service execution, isolated component execution, production orchestration calling shared functions with parity check on frozen inputs, deterministic offline test doubles; no live full-pipeline run required.",
    ]
    write("m7_5_3_1_production_integration.md", lines)


def main() -> int:
    decomposition_md()
    forecasts_md()
    guidance_md()
    component_md()
    production_md()
    print("generated 5 markdown audit artifacts from JSON")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
