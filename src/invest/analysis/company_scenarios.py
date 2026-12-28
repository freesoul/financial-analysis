"""Company-specific adverse/favorable scenarios and market counter-thesis assessment.

Pure, deterministic, offline. Scenarios are built from the independent base forecast and
evidence-grounded anchors (history, disclosed guidance, operating drivers, competitive /
disruption findings). Where a parameter has no direct evidence anchor the scenario carries an
explicit ``stress_assumption`` label; it is never presented as a forecast or a probability-weighted
outcome. Market break-even values are compared with the evidence-grounded ranges rather than forced
into a result.
"""

from __future__ import annotations

import itertools
import math
from typing import Any


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _assumption_paths(base_assumptions: list[dict], horizon: int) -> dict[str, list[float]]:
    paths: dict[str, list[float]] = {}
    for row in base_assumptions or []:
        if not isinstance(row, dict):
            continue
        metric = str(row.get("metric") or "")
        values = row.get("values")
        if not metric or not isinstance(values, (list, tuple)) or not values:
            continue
        numbers = [_finite(value) for value in values]
        if any(number is None for number in numbers):
            continue
        path = [float(number) for number in numbers]  # type: ignore[arg-type]
        if len(path) < horizon:
            path = path + [path[-1]] * (horizon - len(path))
        paths[metric] = path[:horizon]
    return paths


def _history_metrics(history: list[dict] | None) -> dict:
    rows = []
    for row in history or []:
        if not isinstance(row, dict):
            continue
        metrics = row.get("metrics") or {}
        revenue = _finite(metrics.get("revenue"))
        operating_income = _finite(metrics.get("operating_income"))
        capex = _finite(metrics.get("capex"))
        period = str(row.get("period_end") or "")
        if revenue is None or revenue <= 0:
            continue
        rows.append(
            {
                "period_end": period,
                "revenue": revenue,
                "operating_margin": (operating_income / revenue) if operating_income is not None else None,
                "capex_pct_revenue": (capex / revenue) if capex is not None else None,
            }
        )
    rows.sort(key=lambda item: item["period_end"])
    growth = []
    for previous, current in itertools.pairwise(rows):
        if previous["revenue"] > 0:
            value = current["revenue"] / previous["revenue"] - 1.0
            if -0.9 < value < 3.0:
                growth.append(value)
    margins = [row["operating_margin"] for row in rows if row["operating_margin"] is not None and -1.0 < row["operating_margin"] < 1.0]
    capex_ratios = [row["capex_pct_revenue"] for row in rows if row["capex_pct_revenue"] is not None and 0.0 <= row["capex_pct_revenue"] < 0.75]
    cagr = None
    if len(rows) >= 2 and rows[0]["revenue"] > 0:
        years = max(1, len(rows) - 1)
        cagr = (rows[-1]["revenue"] / rows[0]["revenue"]) ** (1.0 / years) - 1.0
    return {
        "annual_growth": growth,
        "min_growth": min(growth) if growth else None,
        "cagr": cagr,
        "min_margin": min(margins) if margins else None,
        "max_margin": max(margins) if margins else None,
        "max_capex_ratio": max(capex_ratios) if capex_ratios else None,
    }


def _rate(value: Any) -> float | None:
    number = _finite(value)
    if number is None:
        return None
    if abs(number) > 1.5:
        number = number / 100.0
    return number


def _guidance_anchors(guidance: dict | None, actuals: dict) -> dict:
    """Extract evidence-backed first-year revenue growth and operating-margin anchors."""
    guidance = guidance or {}
    base_revenue = _finite(actuals.get("revenue"))
    commitments = guidance.get("commitments") if isinstance(guidance.get("commitments"), list) else []
    anchors: dict[str, Any] = {
        "revenue_growth": None,
        "operating_margin": None,
        "evidence_ids": [],
        "sources": [],
        "notes": [],
    }
    def _forward(metric_names: set[str]) -> list[dict]:
        rows = []
        for row in commitments:
            if not isinstance(row, dict):
                continue
            metric = str(row.get("metric") or "").lower()
            period = str(row.get("period") or "")
            if metric not in metric_names:
                continue
            # Only annual forward periods are comparable to the forecast year; quarterly guidance is
            # left out rather than mapped onto assumed calendar boundaries.
            if not period.upper().startswith("FY") and "ANNUAL" not in period.upper():
                continue
            low = _finite(row.get("low"))
            high = _finite(row.get("high"))
            midpoint = _finite(row.get("midpoint"))
            if midpoint is None and low is not None and high is not None:
                midpoint = (low + high) / 2.0
            if midpoint is None:
                midpoint = low if low is not None else high
            if midpoint is None:
                continue
            rows.append({**row, "midpoint": midpoint, "low": low, "high": high, "metric": metric, "period": period})
        return sorted(rows, key=lambda item: (str(item.get("period")), str(item.get("metric")), str(item.get("commitment_id"))))

    growth_rows = _forward({"revenue_growth"})
    if growth_rows:
        row = growth_rows[0]
        value = _rate(row.get("midpoint"))
        if value is not None:
            anchors["revenue_growth"] = value
            anchors["evidence_ids"].extend(row.get("source_evidence_ids") or row.get("evidence_ids") or [])
            anchors["sources"].append(f"disclosed annual revenue growth guidance {row.get('period')} midpoint {value:.2%}")

    level_rows = _forward({"revenue"})
    if level_rows and base_revenue and base_revenue > 0:
        row = level_rows[0]
        midpoint = _finite(row.get("midpoint"))
        if midpoint is not None and midpoint > 0:
            # Guidance levels are in the same reporting currency unit as actuals (millions).
            implied = midpoint / base_revenue - 1.0
            if -0.9 < implied < 2.0:
                anchor = implied
                if anchors["revenue_growth"] is None:
                    anchors["revenue_growth"] = anchor
                    anchors["evidence_ids"].extend(row.get("source_evidence_ids") or row.get("evidence_ids") or [])
                    anchors["sources"].append(f"disclosed annual revenue guidance level {row.get('period')} midpoint implies {anchor:.2%} growth over current revenue")
                else:
                    anchors["notes"].append(f"disclosed revenue level guidance implies {anchor:.2%}, retained as cross-check")
                anchors["revenue_level_implied_growth"] = anchor

    margin_rows = _forward({"operating_margin", "ebit_margin"})
    if margin_rows:
        row = margin_rows[0]
        value = _rate(row.get("midpoint"))
        if value is not None and 0.0 < value < 1.0:
            anchors["operating_margin"] = value
            anchors["evidence_ids"].extend(row.get("source_evidence_ids") or row.get("evidence_ids") or [])
            anchors["sources"].append(f"disclosed annual operating margin guidance {row.get('period')} midpoint {value:.2%}")

    anchors["evidence_ids"] = list(dict.fromkeys(str(item) for item in anchors["evidence_ids"] if str(item)))
    return anchors


def _scenario_evidence(competitive_intelligence: dict | None, business_driver_assessment: dict | None) -> dict:
    competitive = competitive_intelligence or {}
    links = [row for row in competitive.get("assumption_links") or [] if isinstance(row, dict)]
    risk_links = [row for row in links if row.get("direction") == "risk"]
    support_links = [row for row in links if row.get("direction") == "support"]
    moat = competitive.get("moat") or {}
    deterioration = [
        row
        for row in moat.get("deterioration_indicators") or []
        if isinstance(row, dict) and row.get("status") == "observed"
    ]
    driver_rows = [row for row in (business_driver_assessment or {}).get("rows") or [] if isinstance(row, dict)]
    driver_support = [row for row in driver_rows if row.get("status") == "evidence_based" and row.get("current_direction") == "improving"]
    driver_risk = [row for row in driver_rows if row.get("status") == "evidence_based" and row.get("current_direction") == "deteriorating"]

    def _ids(rows: list[dict]) -> list[str]:
        ids: list[str] = []
        for row in rows:
            ids.extend(str(item) for item in row.get("evidence_ids") or [] if str(item))
        return ids

    risk_ids = list(dict.fromkeys([*_ids(risk_links), *_ids(deterioration), *_ids(driver_risk)]))
    support_ids = list(dict.fromkeys([*_ids(support_links), *_ids(driver_support)]))
    return {
        "risk_links": risk_links,
        "support_links": support_links,
        "deterioration": deterioration,
        "support_rows": driver_support,
        "risk_rows": driver_risk,
        "risk_evidence_ids": risk_ids,
        "support_evidence_ids": support_ids,
    }


def _blend_path(start: float, end: float, horizon: int) -> list[float]:
    if horizon <= 1:
        return [max(-0.95, min(1.0, start))]
    return [start + (end - start) * index / (horizon - 1) for index in range(horizon)]


def _favorable_terminal_growth(scenarios: dict) -> float:
    favorable = scenarios.get("company_favorable") or {}
    value = _finite((favorable.get("terminal_assumption_overrides") or {}).get("terminal_growth"))
    return float(value) if value is not None else 0.0


def build_company_scenarios(
    *,
    base_assumptions: list[dict],
    assumptions_fixture: dict | None,
    profile: dict | None,
    history: list[dict] | None = None,
    guidance: dict | None = None,
    guidance_comparison: dict | None = None,
    economic_validation: dict | None = None,
    operating_drivers: dict | None = None,
    business_driver_assessment: dict | None = None,
    competitive_intelligence: dict | None = None,
    operating_history: dict | None = None,
) -> dict:
    """Build deterministic company-specific scenarios from base assumptions and evidence anchors."""
    del economic_validation, operating_drivers, operating_history  # inputs preserved for callers; anchors extracted below
    fixture = assumptions_fixture or {}
    profile = profile or {}
    actuals = profile.get("actuals") or {}
    base_paths = _assumption_paths(base_assumptions or [], horizon=len((base_assumptions or [{}])[0].get("values") or []) if base_assumptions else 0)
    growth = base_paths.get("revenue_growth")
    margin = base_paths.get("ebit_margin")
    if not growth or not margin:
        return {
            "available": False,
            "scenarios": {},
            "base_paths": base_paths,
            "plausible_ranges": {},
            "limitations": ["company-specific scenarios require base revenue_growth and ebit_margin assumption paths"],
            "evidence_summary": {"supporting_evidence_ids": [], "opposing_evidence_ids": []},
        }
    horizon = len(growth)
    hist = _history_metrics(history)
    guidance_anchors = _guidance_anchors(guidance, actuals)
    evidence = _scenario_evidence(competitive_intelligence, business_driver_assessment)
    terminal_growth = _finite(fixture.get("terminal_growth"))
    terminal_roi = _finite(fixture.get("terminal_roi"))
    terminal_margin = _finite(fixture.get("terminal_margin"))
    # --- Company-specific adverse case: joint growth, margin, reinvestment and terminal stress.
    base_growth_y1 = growth[0]
    growth_anchors: list[tuple[float, str]] = []
    if guidance_anchors.get("revenue_growth") is not None:
        growth_anchors.append((float(guidance_anchors["revenue_growth"]), "disclosed management revenue guidance"))
    if hist.get("cagr") is not None:
        growth_anchors.append((float(hist["cagr"]), "historical revenue CAGR"))
    if hist.get("min_growth") is not None and float(hist["min_growth"]) > -0.15:
        growth_anchors.append((float(hist["min_growth"]), "weakest historical annual revenue growth"))
    adverse_candidates = [base_growth_y1 - 0.03, *[value for value, _source in growth_anchors]]
    adverse_growth_y1 = max(-0.10, min(adverse_candidates), base_growth_y1 - 0.10)
    if guidance_anchors.get("revenue_growth") is not None:
        adverse_growth_y1 = min(adverse_growth_y1, float(guidance_anchors["revenue_growth"]) + 0.0)
    # Do not manufacture a lower first-year growth than disclosed guidance unless a historical
    # observation supports it; the explicit base-minus stress is used only when no anchor exists.
    if guidance_anchors.get("revenue_growth") is not None:
        adverse_growth_y1 = max(adverse_growth_y1, min(base_growth_y1, float(guidance_anchors["revenue_growth"])) - 0.01)
    adverse_terminal_growth = max(0.0, (terminal_growth if terminal_growth is not None else max(0.0, growth[-1] - 0.01)) - 0.01)
    growth_end = min(base_growth_y1, growth[-1], max(adverse_terminal_growth, growth[-1] - 0.03))
    growth_end = max(adverse_terminal_growth, min(growth_end, adverse_growth_y1))
    adverse_growth_path = [min(base, value) for base, value in zip(growth, _blend_path(adverse_growth_y1, growth_end, horizon), strict=True)]

    historical_margin_floor = (
        max(float(hist["min_margin"]), margin[0] - 0.10)
        if hist.get("min_margin") is not None
        else margin[0] - 0.02
    )
    guidance_margin_floor = (
        max(float(guidance_anchors["operating_margin"]), margin[0] - 0.10)
        if guidance_anchors.get("operating_margin") is not None
        else margin[0] - 0.02
    )
    adverse_margin_start = min(
        margin[0] - 0.02,
        historical_margin_floor,
        guidance_margin_floor,
        margin[0],
    )
    adverse_margin_start = max(0.01, min(margin[0], adverse_margin_start))
    adverse_margin_end = max(0.01, min(margin[-1], adverse_margin_start))
    adverse_margin_path = [min(base, value) for base, value in zip(margin, _blend_path(adverse_margin_start, adverse_margin_end, horizon), strict=True)]

    overrides: dict[str, Any] = {
        "revenue_growth": {
            "values": [round(value, 6) for value in adverse_growth_path],
            "basis": "joint adverse growth path anchored to disclosed guidance/history where available and an explicit stress when absent",
        },
        "ebit_margin": {
            "values": [round(value, 6) for value in adverse_margin_path],
            "basis": "joint adverse margin path anchored to historical minimum / disclosed margin guidance and an explicit cost-pressure stress",
        },
    }
    capex = base_paths.get("capex_pct_revenue")
    adverse_capex_end = None
    if capex:
        capex_floor = max([value for value in [hist.get("max_capex_ratio"), capex[0] + 0.005] if value is not None])
        capex_floor = min(0.50, max(capex_floor, capex[0]))
        adverse_capex_path = [min(0.50, max(base, capex_floor)) for base in capex]
        overrides["capex_pct_revenue"] = {
            "values": [round(value, 6) for value in adverse_capex_path],
            "basis": "reinvestment stress raises capital expenditure toward the historical maximum or +0.5pp of revenue",
        }
        adverse_capex_end = adverse_capex_path[-1]
    adverse_terminal = {
        "terminal_growth": round(adverse_terminal_growth, 6),
        "terminal_roi": round(max(0.02, (terminal_roi if terminal_roi is not None else 0.15) * 0.7), 6),
    }
    if terminal_margin is not None or margin:
        adverse_terminal["terminal_margin"] = round(min(terminal_margin if terminal_margin is not None else margin[-1], adverse_margin_path[-1]), 6)

    supporting_ids = list(dict.fromkeys(evidence["support_evidence_ids"]))
    opposing_ids = list(evidence["risk_evidence_ids"])
    guidance_growth = guidance_anchors.get("revenue_growth")
    if guidance_growth is not None and guidance_growth >= base_growth_y1:
        opposing_ids.extend(guidance_anchors.get("evidence_ids", [])[:1])
    elif guidance_growth is not None and guidance_growth < base_growth_y1:
        supporting_ids.extend(guidance_anchors.get("evidence_ids", []))
    opposing_ids = list(dict.fromkeys(opposing_ids))
    supporting_ids = list(dict.fromkeys(supporting_ids))
    stress_assumptions = [
        "scenario is an explicit company-specific stress, not a probability-weighted forecast",
        f"first-year revenue growth {adverse_growth_path[0]:.2%} vs base {base_growth_y1:.2%}",
        f"first-year operating margin {adverse_margin_path[0]:.2%} vs base {margin[0]:.2%}",
    ]
    if adverse_capex_end is not None:
        stress_assumptions.append(f"capex/revenue raised to {adverse_capex_end:.2%} vs base {capex[-1]:.2%}")
    stress_assumptions.append(
        f"terminal growth {adverse_terminal['terminal_growth']:.2%}, terminal ROIC {adverse_terminal['terminal_roi']:.2%}"
        + (f", terminal margin {adverse_terminal['terminal_margin']:.2%}" if adverse_terminal.get("terminal_margin") is not None else "")
    )
    evidence_bits = []
    if guidance_anchors.get("sources"):
        evidence_bits.extend(guidance_anchors["sources"])
    if hist.get("cagr") is not None:
        evidence_bits.append(f"historical revenue CAGR {hist['cagr']:.2%}")
    if hist.get("min_margin") is not None:
        evidence_bits.append(f"historical minimum operating margin {hist['min_margin']:.2%}")
    if hist.get("max_capex_ratio") is not None:
        evidence_bits.append(f"historical maximum capex/revenue {hist['max_capex_ratio']:.2%}")
    if evidence["risk_links"]:
        evidence_bits.append(f"{len(evidence['risk_links'])} competitive/disruption risk link(s) to forecast assumptions")
    if not evidence_bits:
        evidence_bits.append("no direct evidence anchor for adverse parameters; explicit stress assumptions recorded")
    adverse = {
        "label": "Company-specific structural disruption and margin compression (adverse)",
        "description": (
            "Joint company-specific adverse case: slower revenue growth, operating-margin compression, "
            "higher reinvestment and weaker terminal economics. Parameters are anchored to disclosed guidance "
            "and history where available and explicitly labelled stress assumptions otherwise."
        ),
        "scenario_type": "company_specific",
        "scenario_semantics": "company_specific_adverse_case",
        "is_company_specific": True,
        "comprehensive_adverse_base_favorable_case": True,
        "factor_direction": "adverse_company_specific",
        "assumption_overrides": overrides,
        "terminal_assumption_overrides": adverse_terminal,
        "wacc_shift": 0.0,
        "channels_omitted": ["balance-sheet/financing feedback", "management mitigation beyond explicit scenario assumptions"],
        "evidence_ids": list(dict.fromkeys([*evidence["risk_evidence_ids"], *guidance_anchors.get("evidence_ids", [])])),
        "supporting_evidence_ids": supporting_ids,
        "opposing_evidence_ids": list(dict.fromkeys(opposing_ids)),
        "stress_assumptions": stress_assumptions,
        "observable_indicators": [
            "renewal/retention rates and net revenue retention",
            "pricing changes and seat/volume growth",
            "operating margin trajectory and infrastructure/AI servicing cost disclosure",
            "capital expenditure and capitalized software intensity",
        ],
        "evidence_basis": "; ".join(evidence_bits),
        "interpretation_note": "Company-specific joint adverse case; evidence for/against and stress assumptions are recorded. Not a probability-weighted outcome.",
    }
    scenarios = {"company_adverse": adverse}

    # --- Company-specific favorable case only when evidence/guidance supports it.
    favorable_support = bool(evidence["support_links"] or evidence["support_rows"]) or (
        guidance_anchors.get("revenue_growth") is not None and float(guidance_anchors["revenue_growth"]) >= base_growth_y1 + 0.005
    )
    if favorable_support:
        favorable_growth_y1 = max(base_growth_y1, min(float(guidance_anchors.get("revenue_growth") or base_growth_y1), base_growth_y1 + 0.03))
        favorable_growth_path = [max(base, value) for base, value in zip(growth, _blend_path(favorable_growth_y1, min(1.0, growth[-1] + 0.01), horizon), strict=True)]
        favorable_margin_start = max(margin[0], min(0.95, margin[0] + 0.01))
        favorable_margin_path = [max(base, value) for base, value in zip(margin, _blend_path(favorable_margin_start, min(0.95, margin[-1] + 0.01), horizon), strict=True)]
        favorable_terminal = {
            "terminal_growth": round(min(0.055, (terminal_growth if terminal_growth is not None else growth[-1]) + 0.005), 6),
            "terminal_roi": round(min(1.0, (terminal_roi if terminal_roi is not None else 0.15) * 1.1), 6),
        }
        if terminal_margin is not None:
            favorable_terminal["terminal_margin"] = round(max(terminal_margin, favorable_margin_path[-1]), 6)
        scenarios["company_favorable"] = {
            "label": "Company-specific favorable monetization and operating leverage",
            "description": "Company-specific favorable case supported by disclosed guidance or evidenced operating/competitive drivers; explicit favorable stress assumptions are recorded.",
            "scenario_type": "company_specific",
            "scenario_semantics": "company_specific_favorable_case",
            "is_company_specific": True,
            "comprehensive_adverse_base_favorable_case": True,
            "factor_direction": "favorable_company_specific",
            "assumption_overrides": {
                "revenue_growth": {
                    "values": [round(value, 6) for value in favorable_growth_path],
                    "basis": "favorable growth path anchored to supporting guidance/driver evidence",
                },
                "ebit_margin": {
                    "values": [round(value, 6) for value in favorable_margin_path],
                    "basis": "favorable operating leverage path anchored to supporting evidence; explicit stress otherwise",
                },
            },
            "terminal_assumption_overrides": favorable_terminal,
            "wacc_shift": 0.0,
            "channels_omitted": ["competitive response", "balance-sheet/financing feedback"],
            "evidence_ids": list(dict.fromkeys([*evidence["support_evidence_ids"], *guidance_anchors.get("evidence_ids", [])])),
            "supporting_evidence_ids": list(dict.fromkeys([*evidence["support_evidence_ids"], *guidance_anchors.get("evidence_ids", [])])),
            "opposing_evidence_ids": list(dict.fromkeys(evidence["risk_evidence_ids"])),
            "stress_assumptions": [
                "scenario is an explicit company-specific favorable case, not a probability-weighted forecast",
                f"first-year revenue growth {favorable_growth_path[0]:.2%} vs base {base_growth_y1:.2%}",
                f"first-year operating margin {favorable_margin_path[0]:.2%} vs base {margin[0]:.2%}",
            ],
            "observable_indicators": [
                "evidenced growth driver adoption and pricing realization",
                "retention and expansion metrics",
                "operating margin and reinvestment discipline",
            ],
            "evidence_basis": "; ".join(evidence_bits),
            "interpretation_note": "Company-specific favorable case; evidence supporting and opposing it are recorded. Not a probability-weighted outcome.",
        }
    return {
        "available": True,
        "scenarios": scenarios,
        "base_paths": base_paths,
        "plausible_ranges": {
            "revenue_growth_year1": {
                "low": round(adverse_growth_path[0], 6),
                "high": round(max(base_growth_y1, scenarios.get("company_favorable", {}).get("assumption_overrides", {}).get("revenue_growth", {}).get("values", [base_growth_y1])[0]), 6),
                "basis": "company adverse stress vs base/favorable evidence-grounded path",
            },
            "operating_margin_year1": {
                "low": round(adverse_margin_path[0], 6),
                "high": round(max(margin[0], scenarios.get("company_favorable", {}).get("assumption_overrides", {}).get("ebit_margin", {}).get("values", [margin[0]])[0]), 6),
                "basis": "company adverse stress vs base/favorable evidence-grounded path",
            },
            "terminal_growth": {
                "low": adverse_terminal["terminal_growth"],
                "high": round(max(terminal_growth if terminal_growth is not None else growth[-1], _favorable_terminal_growth(scenarios)), 6),
                "basis": "company adverse terminal stress vs base/favorable terminal assumption",
            },
            "terminal_roi": {
                "low": adverse_terminal["terminal_roi"],
                "high": round(max(terminal_roi if terminal_roi is not None else 0.15, scenarios.get("company_favorable", {}).get("terminal_assumption_overrides", {}).get("terminal_roi", 0.0)), 6),
                "basis": "company adverse terminal-return stress vs base/favorable terminal assumption",
            },
        },
        "limitations": [
            "Company-specific scenarios are deterministic stress cases, not probability-weighted forecasts.",
            "Undisclosed operating metrics remain unknown; stress magnitudes are explicitly labelled when direct evidence is absent.",
        ],
        "evidence_summary": {
            "supporting_evidence_ids": list(dict.fromkeys([*evidence["support_evidence_ids"], *guidance_anchors.get("evidence_ids", [])])),
            "opposing_evidence_ids": list(dict.fromkeys(evidence["risk_evidence_ids"])),
            "guidance_anchors": {key: value for key, value in guidance_anchors.items() if key != "evidence_ids"},
            "history_anchors": {key: value for key, value in hist.items() if not isinstance(value, list)},
            "favorable_case_available": "company_favorable" in scenarios,
        },
    }


def assess_market_counterthesis(
    valuation: dict | None,
    company_scenarios: dict | None,
    cost_of_capital: dict | None,
    *,
    guidance: dict | None = None,
) -> dict:
    """Compare reverse-DCF break-evens with evidence-grounded plausible ranges.

    Never forces a conclusion: if no single break-even falls inside the evidence range the result says
    so; if several do, the relevant supporting and opposing evidence is reported and the joint
    assumptions remain a review question.
    """
    valuation = valuation or {}
    scenarios = company_scenarios or {}
    ranges = scenarios.get("plausible_ranges") or {}
    review = valuation.get("reverse_dcf") or {}
    break_even = valuation.get("break_even") or {}
    cost_cap = cost_of_capital or {}
    assessments: dict[str, dict] = {}

    def _status(value: float | None, low: float | None, high: float | None) -> str:
        if value is None:
            return "not_solved"
        if low is None or high is None:
            return "no_evidence_range"
        if low - 1e-9 <= value <= high + 1e-9:
            return "within_evidence_range"
        return "outside_evidence_range"

    growth_range = ranges.get("revenue_growth_year1") or {}
    growth_result = review.get("growth_shift") or {}
    implied_growth_path = growth_result.get("implied_path") or []
    implied_growth_y1 = _finite(implied_growth_path[0]) if implied_growth_path else None
    assessments["growth_shift"] = {
        "implied_parameter": _finite(growth_result.get("implied_parameter")),
        "solved": bool(growth_result.get("solved")),
        "implied_first_year_growth": implied_growth_y1,
        "evidence_range": {"low": growth_range.get("low"), "high": growth_range.get("high"), "basis": growth_range.get("basis")},
        "status": _status(implied_growth_y1, _finite(growth_range.get("low")), _finite(growth_range.get("high"))),
        "evidence_for": list((company_scenarios or {}).get("evidence_summary", {}).get("opposing_evidence_ids") or []),
        "evidence_against": list((company_scenarios or {}).get("evidence_summary", {}).get("supporting_evidence_ids") or []),
    }

    margin_range = ranges.get("operating_margin_year1") or {}
    margin_result = review.get("margin_shift") or {}
    implied_margin_path = margin_result.get("implied_path") or []
    implied_margin_y1 = _finite(implied_margin_path[0]) if implied_margin_path else None
    assessments["margin_shift"] = {
        "implied_parameter": _finite(margin_result.get("implied_parameter")),
        "solved": bool(margin_result.get("solved")),
        "implied_first_year_margin": implied_margin_y1,
        "evidence_range": {"low": margin_range.get("low"), "high": margin_range.get("high"), "basis": margin_range.get("basis")},
        "status": _status(implied_margin_y1, _finite(margin_range.get("low")), _finite(margin_range.get("high"))),
        "evidence_for": list((company_scenarios or {}).get("evidence_summary", {}).get("opposing_evidence_ids") or []),
        "evidence_against": list((company_scenarios or {}).get("evidence_summary", {}).get("supporting_evidence_ids") or []),
    }

    # WACC plausibility from the cost-of-capital beta uncertainty range (same formula, no new inputs).
    beta_range = cost_cap.get("beta_uncertainty_range") or {}
    wacc_low = wacc_high = None
    capital = cost_cap.get("capital_structure") or {}
    if all(isinstance(cost_cap.get(key), (int, float)) for key in ("risk_free_rate", "equity_risk_premium")):
        rf = float(cost_cap["risk_free_rate"])
        erp = float(cost_cap["equity_risk_premium"])
        crp = float(cost_cap.get("country_risk_premium_weighted") or 0.0)
        equity_weight = float(capital.get("equity_weight") or 0.0)
        debt_weight = float(capital.get("debt_weight") or 0.0)
        after_tax_kd = float(cost_cap.get("after_tax_cost_of_debt") or 0.0)
        low_beta = _finite(beta_range.get("low"))
        high_beta = _finite(beta_range.get("high"))
        if low_beta is not None and high_beta is not None and equity_weight > 0:
            wacc_for = lambda beta: equity_weight * (rf + beta * erp + crp) + debt_weight * after_tax_kd  # noqa: E731
            wacc_low, wacc_high = sorted([wacc_for(low_beta), wacc_for(high_beta)])
    wacc_result = review.get("wacc") or {}
    implied_wacc = _finite(wacc_result.get("implied_parameter"))
    assessments["wacc"] = {
        "implied_parameter": implied_wacc,
        "solved": bool(wacc_result.get("solved")),
        "evidence_range": {
            "low": round(wacc_low, 6) if wacc_low is not None else None,
            "high": round(wacc_high, 6) if wacc_high is not None else None,
            "basis": "WACC recomputed at the company beta uncertainty range low/high with existing cost-of-capital inputs",
        },
        "status": _status(implied_wacc, wacc_low, wacc_high),
        "evidence_for": [],
        "evidence_against": [],
    }

    tg_range = ranges.get("terminal_growth") or {}
    tg_result = review.get("terminal_growth") or {}
    implied_tg = _finite(tg_result.get("implied_parameter"))
    assessments["terminal_growth"] = {
        "implied_parameter": implied_tg,
        "solved": bool(tg_result.get("solved")),
        "evidence_range": {"low": tg_range.get("low"), "high": tg_range.get("high"), "basis": tg_range.get("basis")},
        "status": _status(implied_tg, _finite(tg_range.get("low")), _finite(tg_range.get("high"))),
        "evidence_for": [],
        "evidence_against": [],
    }

    solved = {key: row for key, row in assessments.items() if row.get("solved")}
    within = [key for key, row in solved.items() if row.get("status") == "within_evidence_range"]
    outside = [key for key, row in solved.items() if row.get("status") == "outside_evidence_range"]
    if not solved:
        conclusion = "market_price_not_explained_by_available_reverse_dcf_solutions"
    elif within and not outside:
        conclusion = "market_price_explainable_by_plausible_single_variable_break_even"
    elif within:
        conclusion = "market_price_partially_explainable_requires_outside_range_assumptions"
    else:
        conclusion = "market_price_requires_assumptions_outside_evidence_grounded_range"
    return {
        "available": bool(solved) or bool(break_even.get("break_even_drivers")),
        "conclusion": conclusion,
        "break_even_assessment": assessments,
        "plausible_ranges": ranges,
        "evidence_for": list(dict.fromkeys((company_scenarios or {}).get("evidence_summary", {}).get("opposing_evidence_ids") or [])),
        "evidence_against": list(dict.fromkeys((company_scenarios or {}).get("evidence_summary", {}).get("supporting_evidence_ids") or [])),
        "unresolved_questions": [
            "Is revenue growth structurally decelerating?",
            "Is the market anticipating significant technological disruption?",
            "Is long-term pricing power deteriorating?",
            "Is the current margin structure sustainable?",
            "Are current reinvestment requirements underestimated?",
            "Is the selected cost of capital too low?",
            "Is the terminal return on invested capital sustainable?",
        ],
        "note": (
            "Single-variable break-evens are not a uniquely identified forecast of market expectations; "
            "ranges come from the company-specific stress scenarios and existing cost-of-capital inputs."
        ),
    }


__all__ = ["assess_market_counterthesis", "build_company_scenarios"]
