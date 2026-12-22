"""Independent repeated AI forecast generation stability tests and deterministic replay contrast."""

# ruff: noqa: E501
# pylint: disable=line-too-long

from __future__ import annotations

import copy
import hashlib
import json
import math
import statistics
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from ..company.ai import OpenAIClient
from ..config import env, sec_user_agent
from ..data.http import CachedHttpClient
from ..valuation.engine import value_company
from ..valuation.forecast_ai import propose_forecast_assumptions
from ..valuation.methods import build_base_assumptions, build_frozen_valuation_payload
from .economic_validation import _median, validate_economic_forecast


def _mean(values):
    clean = [float(v) for v in values if v is not None]
    return sum(clean) / len(clean) if clean else None


def _std(values):
    clean = [float(v) for v in values if v is not None]
    return statistics.pstdev(clean) if len(clean) > 1 else 0.0 if clean else None


def _correlation(xs, ys):
    pairs = [(float(x), float(y)) for x, y in zip(xs, ys, strict=True) if x is not None and y is not None]
    if len(pairs) < 2:
        return None
    xs2 = [p[0] for p in pairs]
    ys2 = [p[1] for p in pairs]
    mx, my = sum(xs2) / len(xs2), sum(ys2) / len(ys2)
    cov = sum((x - mx) * (y - my) for x, y in pairs)
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs2))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys2))
    return cov / (dx * dy) if dx and dy else None


def _terminal_override(fallback: dict, accepted_rows: list[dict], _horizon: int) -> tuple[dict, dict]:
    override = copy.deepcopy(fallback)
    selected = {}
    for row in accepted_rows:
        metric = row.get("metric")
        if metric in {"terminal_growth", "terminal_roi", "terminal_margin"} and row.get("values"):
            value = float(row["values"][-1])
            if metric == "terminal_growth" and not -0.05 <= value <= 0.08:
                continue
            if metric in {"terminal_roi", "terminal_margin"} and not 0 < value <= 1:
                continue
            override[metric] = value
            selected[metric] = {"value": value, "provenance": row.get("provenance"), "rationale": row.get("rationale"), "mechanism": row.get("mechanism")}
    return override, selected


def _metrics_from_run(assumptions_rows: list[dict], assumptions_fixture: dict) -> dict:
    amap = {row["metric"]: row["values"] for row in assumptions_rows if row.get("values")}
    return {
        "revenue_growth_start": (amap.get("revenue_growth") or [None])[0],
        "revenue_growth_end": (amap.get("revenue_growth") or [None])[-1],
        "ebit_margin_start": (amap.get("ebit_margin") or [None])[0],
        "ebit_margin_end": (amap.get("ebit_margin") or [None])[-1],
        "capex_pct_revenue_mean": _mean(amap.get("capex_pct_revenue") or []),
        "dep_amort_pct_revenue_mean": _mean(amap.get("dep_amort_pct_revenue") or []),
        "nwc_pct_incremental_mean": _mean(amap.get("nwc_pct_incremental_revenue") or []),
        "terminal_growth": assumptions_fixture.get("terminal_growth"),
        "terminal_roi": assumptions_fixture.get("terminal_roi"),
        "terminal_margin": assumptions_fixture.get("terminal_margin"),
    }


def _run_once(
    *,
    company_id: str,
    profile: dict,
    cost_cap: dict,
    fallback: dict,
    evidence: list[dict],
    valuation_assumptions_all: dict,
    peer_metrics: dict,
    horizon: int,
    run_index: int,
    budget_eur: float,
    cache_root: Path,
    payload: dict | None = None,
) -> dict:
    cache_dir = cache_root / f"run_{run_index}"
    cache_dir.mkdir(parents=True, exist_ok=True)
    http = CachedHttpClient(cache_dir=cache_dir, user_agent=sec_user_agent(), min_interval_seconds=0.0)
    client = OpenAIClient(api_key=env("OPENAI_API_KEY"), budget_eur=budget_eur, http=http, cache_dir=cache_dir)
    payload = payload or {}
    prompt_profile = payload.get("prompt_profile") or {
        "company_id": company_id,
        "name": profile.get("name"),
        "ticker": profile.get("ticker"),
        "archetype": profile.get("archetype"),
        "reporting_currency": profile.get("reporting_currency"),
        "valuation_currency": profile.get("valuation_currency"),
        "shares_m": profile.get("shares"),
        "actuals": profile.get("actuals"),
    }
    history = payload.get("history") or []
    peers = payload.get("peers") or {}
    conditions = payload.get("conditions") or {}
    dependencies = payload.get("dependencies") or {}
    prompt_digest = hashlib.sha256(json.dumps(prompt_profile, sort_keys=True, default=str).encode("utf-8")).hexdigest()
    evidence_digest = hashlib.sha256(json.dumps([r.get("evidence_id") for r in evidence], sort_keys=True).encode("utf-8")).hexdigest()
    before = client.usage_summary()
    result = propose_forecast_assumptions(
        client,
        company_id=company_id,
        profile=prompt_profile,
        evidence=evidence,
        dependencies_summary={"status": "stability_test_identical_evidence", "note": "Independent generation run; identical evidence and configuration; no price or analyst targets in prompt."},
        horizon=horizon,
        compact=True,
    )
    after = client.usage_summary()
    call = dict(result.get("call") or {})
    call["mode"] = result.get("mode")
    call["campaign_run"] = run_index
    usage = {
        "calls": int(after.get("calls", 0)) - int(before.get("calls", 0)),
        "input_tokens": int(after.get("input_tokens", 0)) - int(before.get("input_tokens", 0)),
        "output_tokens": int(after.get("output_tokens", 0)) - int(before.get("output_tokens", 0)),
        "estimated_cost_usd": float(after.get("estimated_cost_usd", 0.0)) - float(before.get("estimated_cost_usd", 0.0)),
        "estimated_cost_eur": float(after.get("estimated_cost_eur", 0.0)) - float(before.get("estimated_cost_eur", 0.0)),
    }
    evidence_by_id = {record["evidence_id"]: record for record in evidence}
    base_assumptions, ai_validation = build_base_assumptions(
        fallback,
        result if result.get("payload") else None,
        horizon=horizon,
        evidence_by_id=evidence_by_id,
        profile=profile,
    )
    accepted = ai_validation.get("accepted", [])
    terminal_fixture, selected_terminal = _terminal_override(fallback, accepted, horizon)
    economic = validate_economic_forecast(
        profile=profile,
        assumptions=base_assumptions,
        ai_validation=ai_validation,
        history=history,
        peers=peers,
        evidence=evidence,
        conditions=conditions,
        dependencies=dependencies,
        horizon=horizon,
    )
    base_assumptions = economic.get("accepted_assumptions", base_assumptions)
    ai_validation["economic_validation_summary"] = {
        "material_departures": len(economic.get("material_departures", [])),
        "revisions": economic.get("revisions", []),
        "warnings": economic.get("warnings", []),
    }
    ai_validation["selected_terminal_assumptions"] = selected_terminal
    valuation = value_company(
        profile,
        cost_cap,
        base_assumptions=base_assumptions,
        assumptions_fixture=terminal_fixture,
        valuation_assumptions_all=valuation_assumptions_all,
        evidence_by_id=evidence_by_id,
        peer_metrics=peer_metrics,
        ai_validation=ai_validation,
        horizon=horizon,
        dependency_schedule_provider=None,
    )
    metrics = _metrics_from_run(base_assumptions, terminal_fixture)
    return {
        "run": run_index,
        "call": call,
        "usage": usage,
        "accepted_metrics": [row.get("metric") for row in accepted],
        "rejected": ai_validation.get("rejected", []),
        "assumptions": base_assumptions,
        "terminal_assumptions": selected_terminal,
        "terminal_fixture": terminal_fixture,
        "metrics": metrics,
        "base_value_per_share": valuation.get("base_value_per_share"),
        "base_upside_downside_pct": valuation.get("base_upside_downside_pct"),
        "base_forecast": valuation.get("base_forecast"),
        "methods": [{"template_id": m["template_id"], "value_per_share": (m.get("outputs") or {}).get("value_per_share")} for m in valuation.get("methods", []) if m.get("applicable", True)],
        "economic_validation_live": {
            "material_departures": len(economic.get("material_departures", [])),
            "revisions": economic.get("revisions", []),
            "warnings": economic.get("warnings", []),
        },
        "prompt_profile_digest": prompt_digest,
        "evidence_digest": evidence_digest,
    }


def _dispersion(values: list) -> dict:
    clean = [float(v) for v in values if v is not None]
    if not clean:
        return {"mean": None, "median": None, "std": None, "min": None, "max": None, "range": None, "coefficient_of_variation": None, "relative_range_to_mean": None}
    mean = sum(clean) / len(clean)
    std = statistics.pstdev(clean) if len(clean) > 1 else 0.0
    return {
        "mean": mean,
        "median": _median(clean),
        "std": std,
        "min": min(clean),
        "max": max(clean),
        "range": max(clean) - min(clean),
        "coefficient_of_variation": (std / abs(mean)) if mean else None,
        "relative_range_to_mean": ((max(clean) - min(clean)) / abs(mean)) if mean else None,
    }


def run_forecast_stability(
    *,
    companies: dict[str, dict],
    runs_per_company: int = 5,
    budget_eur: float = 1.5,
    horizon: int = 5,
    cache_root: Path | None = None,
) -> dict:
    """Run repeated independent forecast generations for contrasting companies and measure dispersion.

    Each item in ``companies`` must contain: profile, cost_cap, fallback, evidence, valuation_assumptions_all, peer_metrics.
    A fresh HTTP cache directory is used per run so repeated identical prompts are genuinely generated independently.
    """
    root = Path(cache_root) if cache_root else Path(tempfile.mkdtemp(prefix="invest_ai_stability_"))
    root.mkdir(parents=True, exist_ok=True)
    remaining = float(budget_eur)
    company_results = {}
    total_usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "estimated_cost_usd": 0.0, "estimated_cost_eur": 0.0}
    for company_id, payload in companies.items():
        runs = []
        # Per-run cap prevents one failed reservation from consuming the whole campaign budget.
        max_per_run = max(0.02, min(0.20, remaining / max(1, runs_per_company)))
        for run_index in range(1, runs_per_company + 1):
            if remaining <= 0.005:
                break
            try:
                run = _run_once(
                    company_id=company_id,
                    profile=payload["profile"],
                    cost_cap=payload["cost_cap"],
                    fallback=payload["fallback"],
                    evidence=payload["evidence"],
                    valuation_assumptions_all=payload["valuation_assumptions_all"],
                    peer_metrics=payload["peer_metrics"],
                    horizon=horizon,
                    run_index=run_index,
                    budget_eur=min(max_per_run, remaining),
                    cache_root=root,
                    payload=payload,
                )
            except Exception as exc:  # pylint: disable=broad-exception-caught
                runs.append({"run": run_index, "error": f"{type(exc).__name__}: {exc}", "call": {"ok": False}, "usage": {}})
                continue
            runs.append(run)
            for key in total_usage:
                total_usage[key] += float(run["usage"].get(key, 0) or 0)
            remaining -= float(run["usage"].get("estimated_cost_eur", 0.0) or 0.0)
        successful = [run for run in runs if run.get("base_value_per_share") is not None]
        metric_names = [
            "revenue_growth_start",
            "revenue_growth_end",
            "ebit_margin_start",
            "ebit_margin_end",
            "capex_pct_revenue_mean",
            "dep_amort_pct_revenue_mean",
            "nwc_pct_incremental_mean",
            "terminal_growth",
            "terminal_roi",
            "terminal_margin",
        ]
        metrics_dispersion = {}
        for name in metric_names:
            metrics_dispersion[name] = _dispersion([run.get("metrics", {}).get(name) for run in successful])
        values = [run.get("base_value_per_share") for run in successful]
        value_dispersion = _dispersion(values)
        # Identify which assumptions co-move most with value dispersion.
        drivers = []
        if len(successful) >= 2 and value_dispersion.get("std"):
            for name in metric_names:
                xs = [run.get("metrics", {}).get(name) for run in successful]
                if all(x is None for x in xs):
                    continue
                corr = _correlation(xs, values)
                std = metrics_dispersion[name].get("std") or 0.0
                scale = abs(value_dispersion.get("mean") or 1.0)
                score = abs(corr) * std / scale if corr is not None and scale else 0.0
                drivers.append({"metric": name, "correlation_with_value": corr, "dispersion_std": std, "instability_score": score})
            drivers.sort(key=lambda row: row["instability_score"], reverse=True)
        # Deterministic replay check: same deterministic inputs -> same frozen payload/value without AI.
        deterministic_replay = {}
        try:
            first_valuation = value_company(
                payload["profile"],
                payload["cost_cap"],
                base_assumptions=payload["fallback"]["base_assumptions"],
                assumptions_fixture=payload["fallback"],
                valuation_assumptions_all=payload["valuation_assumptions_all"],
                evidence_by_id={r["evidence_id"]: r for r in payload["evidence"]},
                peer_metrics=payload["peer_metrics"],
                ai_validation=payload["fallback"]["ai_validation"],
                horizon=horizon,
            )
            second_valuation = value_company(
                payload["profile"],
                payload["cost_cap"],
                base_assumptions=payload["fallback"]["base_assumptions"],
                assumptions_fixture=payload["fallback"],
                valuation_assumptions_all=payload["valuation_assumptions_all"],
                evidence_by_id={r["evidence_id"]: r for r in payload["evidence"]},
                peer_metrics=payload["peer_metrics"],
                ai_validation=payload["fallback"]["ai_validation"],
                horizon=horizon,
            )
            fp1 = build_frozen_valuation_payload(payload["profile"], first_valuation, datetime.now(UTC), include_refused_methods=False)
            fp2 = build_frozen_valuation_payload(payload["profile"], second_valuation, datetime.now(UTC), include_refused_methods=False)
            fp1["as_of"] = fp2["as_of"]
            deterministic_replay = {
                "value_run_1": first_valuation.get("base_value_per_share"),
                "value_run_2": second_valuation.get("base_value_per_share"),
                "payloads_identical": fp1 == fp2,
                "replay_reproducible": fp1 == fp2 and abs(float(first_valuation.get("base_value_per_share") or 0) - float(second_valuation.get("base_value_per_share") or 0)) < 1e-9,
                "note": "Deterministic replay uses fixed assumptions/evidence and no new AI generation; independent AI stability above uses fresh uncached AI calls.",
            }
        except Exception as exc:  # pylint: disable=broad-exception-caught
            deterministic_replay = {"replay_reproducible": False, "error": f"{type(exc).__name__}: {exc}"}
        material_unstable = [name for name, row in metrics_dispersion.items() if row.get("relative_range_to_mean") is not None and row["relative_range_to_mean"] > 0.25]
        if value_dispersion.get("relative_range_to_mean") is not None and value_dispersion["relative_range_to_mean"] > 0.15:
            material_unstable.append("base_value_per_share")
        primary_value = payload.get("primary_value")
        primary_metrics = payload.get("primary_metrics") or {}
        primary_outside = False
        primary_metrics_outside = []
        z_score = None
        if primary_value is not None and value_dispersion.get("min") is not None and value_dispersion.get("max") is not None:
            primary_outside = bool(primary_value < value_dispersion["min"] or primary_value > value_dispersion["max"])
            if value_dispersion.get("std"):
                z_score = (primary_value - float(value_dispersion["mean"])) / float(value_dispersion["std"])
            for name in metric_names:
                row = metrics_dispersion.get(name) or {}
                pval = primary_metrics.get(name)
                if pval is not None and row.get("min") is not None and row.get("max") is not None and (pval < row["min"] or pval > row["max"]):
                    primary_metrics_outside.append({"metric": name, "primary_value": pval, "stability_min": row["min"], "stability_max": row["max"], "stability_mean": row.get("mean")})
        evidence_digests = {run.get("evidence_digest") for run in successful if run.get("evidence_digest")}
        prompt_digests = {run.get("prompt_profile_digest") for run in successful if run.get("prompt_profile_digest")}
        company_results[company_id] = {
            "config_consistency": {
                "evidence_digest": next(iter(evidence_digests)) if len(evidence_digests) == 1 else None,
                "all_runs_same_evidence": len(evidence_digests) <= 1,
                "prompt_profile_digest": next(iter(prompt_digests)) if len(prompt_digests) == 1 else None,
                "all_runs_same_prompt_profile": len(prompt_digests) <= 1,
                "market_price": (payload.get("profile") or {}).get("price"),
                "as_of": payload.get("as_of"),
                "horizon": horizon,
                "wacc": (payload.get("cost_cap") or {}).get("wacc"),
                "forecast_policy": "same compact proposal path + deterministic validation + economic validation; no price/analyst targets in prompt",
                "deterministic_inputs": {
                    "fallback_digest": hashlib.sha256(json.dumps((payload.get("fallback") or {}).get("assumptions", {}), sort_keys=True, default=str).encode("utf-8")).hexdigest(),
                    "claims_diluted_shares": (payload.get("profile") or {}).get("shares"),
                },
            },
            "primary_comparison": {
                "primary_value_per_share": primary_value,
                "stability_mean": value_dispersion.get("mean"),
                "stability_min": value_dispersion.get("min"),
                "stability_max": value_dispersion.get("max"),
                "primary_difference_vs_mean_pct": ((primary_value / value_dispersion["mean"] - 1.0) * 100.0) if primary_value is not None and value_dispersion.get("mean") else None,
                "primary_z_score": z_score,
                "within_observed_range": not primary_outside if primary_value is not None else None,
                "primary_metrics_outside_range": primary_metrics_outside,
                "requires_review": bool(primary_outside or material_unstable),
                "explanation": (
                    "Primary value deviates outside the five independent AI generations despite the same evidence snapshot/profile/cost of capital/valuation date and deterministic engine; this is AI-generation sample variability, not a deterministic arithmetic difference."
                    if primary_outside
                    else "Primary value lies inside the observed independent-generation range; residual dispersion still informs uncertainty."
                ),
            },
            "runs_requested": runs_per_company,
            "runs_completed": len(successful),
            "runs": runs,
            "value_dispersion": value_dispersion,
            "metric_dispersion": metrics_dispersion,
            "instability_drivers": drivers[:6],
            "material_unstable_metrics": material_unstable,
            "material_instability_detected": bool(material_unstable),
            "deterministic_replay": deterministic_replay,
            "recommended_action": (
                "Evidence-based reconciliation or wider uncertainty intervals required; do not average incompatible theses or force convergence."
                if material_unstable
                else "Dispersion within configured tolerance; retain normal uncertainty intervals and analyst review."
            ),
        }
    return {
        "runs_per_company": runs_per_company,
        "budget_eur": float(budget_eur),
        "estimated_cost_eur": total_usage["estimated_cost_eur"],
        "estimated_cost_usd": total_usage["estimated_cost_usd"],
        "budget_remaining_eur": max(0.0, float(budget_eur) - total_usage["estimated_cost_eur"]),
        "usage": total_usage,
        "companies": company_results,
        "method_note": (
            "Each run used identical evidence and configuration but a fresh HTTP cache so prompts were independently generated. "
            "Deterministic replay uses no new AI generation and verifies engine reproducibility separately from AI generation dispersion."
        ),
    }
