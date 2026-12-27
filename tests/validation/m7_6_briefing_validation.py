#!/usr/bin/env python3
"""Milestone 7.6 -- independent verification of a daily briefing report (offline).

Independently re-derives, from the report object (and optional independent evidence),
the quantities a briefing presents and compares them with what it reports:

  1. portfolio NAV from positions (quantity x price x FX, or recorded market value) plus
     cash, lot quantities versus position quantities, and weights versus values / NAV;
  2. development identities (no duplicates), attention ordering and reported counts;
  3. valuation gap from price and intrinsic value, and the direction of the convergence
     component of expected return versus the gap;
  4. valuation attribution: components + interactions + residual = total;
  5. risk contributions summing to one;
  6. opportunity gating: withheld/diagnostic valuations never eligible as allocation basis;
  7. baseline/new-event claims against the comparison cutoff;
  8. upcoming-event buckets (24h / 7d / 30d) relative to ``as_of``;
  9. shared-shock attribution signs consistent with declared adverse/beneficial exposure,
     including opposite directions for opposite exposures to the same shock.

INDEPENDENCE: standard library only. It does NOT import ``invest`` (no rendering, quality,
contract or production helpers); every number is recomputed here.

Offline: no network, no AI, no cache mutation. Usage::

    python3 tests/validation/m7_6_briefing_validation.py REPORT.json [--evidence EVIDENCE.json]

``evidence`` (optional) overrides report inputs with independently sourced values:
``{"positions": [...], "cash": float, "prices": {TICKER: price}, "intrinsic_values": {TICKER: value}, "as_of": "..."}``.
Checks without the required inputs are reported as ``skipped`` with a reason, never as passed.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

PRIORITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "informational": 3}
NEW_STATUSES = {"newly_observed", "newly_published", "newly_verified"}
WITHHELD = {"withheld", "diagnostic", "diagnostic_only", "refused", "unavailable", "insufficient_evidence", "not_authoritative", "incompatible", "conditional_only"}
BUCKET_DAYS = {"next_24h": 1, "next_7d": 7, "next_30d": 30}
NAV_REL_TOL = 1e-3
WEIGHT_TOL = 1e-3
GAP_TOL = 1e-3


def num(value: Any) -> float | None:
    """Return a finite float, or ``None`` for missing/boolean/non-numeric values."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def as_dict(value: Any) -> dict:
    """Return ``value`` when it is a dict, else an empty dict."""
    return value if isinstance(value, dict) else {}


def as_rows(value: Any) -> list[dict]:
    """Return the dict items of a list (empty for non-lists)."""
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def pick(row: dict, *keys: str) -> Any:
    """Return the first non-None value among ``keys``."""
    for key in keys:
        if row.get(key) is not None:
            return row[key]
    return None


def fraction(row: dict, key: str) -> float | None:
    """Read a fraction from ``key`` or percent points from ``key_pct``."""
    value = num(row.get(key))
    if value is not None:
        return value
    points = num(row.get(f"{key}_pct"))
    return None if points is None else points / 100.0


def parse_when(value: Any) -> datetime | date | None:
    """Parse an ISO date (returned as ``date``) or timestamp (returned as aware ``datetime``)."""
    if not value:
        return None
    text = str(value).strip()
    if len(text) == 10:
        try:
            return date.fromisoformat(text)
        except ValueError:
            return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def issuer(row: dict) -> str:
    """Return the issuer key of a row (ticker preferred)."""
    return str(pick(row, "ticker", "issuer_id") or "").upper()


def result(check: str, status: str, details: Any = None) -> dict:
    """Build one check result."""
    return {"check": check, "status": status, "details": details if details is not None else {}}


# --------------------------------------------------------------------------- checks


def check_nav(report: dict, evidence: dict) -> list[dict]:
    """Recompute NAV, position values, lot quantities and weights."""
    portfolio = as_dict(report.get("portfolio"))
    private = {**portfolio, **as_dict(portfolio.get("_private"))}
    positions = as_rows(evidence.get("positions")) or as_rows(portfolio.get("positions"))
    prices = as_dict(evidence.get("prices"))
    values: dict[str, float] = {}
    mismatches = []
    lot_mismatches = []
    for row in positions:
        key = issuer(row)
        quantity = num(row.get("quantity"))
        price = num(prices.get(key)) if key in prices else num(pick(row, "price", "market_price"))
        recorded = num(pick(row, "market_value_eur", "market_value"))
        computed = quantity * price * (num(row.get("fx_rate")) or 1.0) if quantity is not None and price is not None else None
        if computed is not None and recorded is not None and abs(computed - recorded) > max(0.01, NAV_REL_TOL * abs(recorded)):
            mismatches.append({"issuer": key, "recorded_value": recorded, "recomputed_value": round(computed, 2)})
        if computed is not None or recorded is not None:
            values[key] = computed if computed is not None else recorded
        lots = as_rows(row.get("lots") or row.get("tax_lots"))
        lot_quantity = sum(num(lot.get("quantity")) or 0.0 for lot in lots)
        if lots and quantity is not None and abs(lot_quantity - quantity) > 1e-6:
            lot_mismatches.append({"issuer": key, "position_quantity": quantity, "lot_quantity": lot_quantity})
    reported_nav = num(pick(private, "nav_eur", "total_value_eur", "nav", "total_value"))
    if not values or reported_nav is None:
        return [result("nav_reconstruction", "skipped", {"reason": "no private position amounts or reported NAV (public report)"})]
    cash = num(evidence.get("cash")) if evidence.get("cash") is not None else num(pick(private, "cash_eur", "cash", "available_cash")) or 0.0
    nav = sum(values.values()) + cash
    out = []
    nav_ok = abs(nav - reported_nav) <= max(1.0, NAV_REL_TOL * abs(reported_nav))
    out.append(result("nav_reconstruction", "pass" if nav_ok and not mismatches else "fail", {"reported_nav": reported_nav, "recomputed_nav": round(nav, 2), "position_mismatches": mismatches}))
    out.append(result("lot_quantities", "fail" if lot_mismatches else "pass", lot_mismatches))
    weight_errors = []
    for row in positions:
        weight = fraction(row, "weight")
        value = values.get(issuer(row))
        if weight is not None and value is not None and abs(weight - value / reported_nav) > WEIGHT_TOL:
            weight_errors.append({"issuer": issuer(row), "reported_weight": weight, "recomputed_weight": round(value / reported_nav, 6)})
    out.append(result("weights_from_values", "fail" if weight_errors else "pass", weight_errors))
    return out


def check_developments(report: dict, _evidence: dict) -> list[dict]:
    """Verify development identity uniqueness, attention ordering and reported counts."""
    developments = as_rows(report.get("developments"))
    if "developments" not in report:
        return [result("development_identity", "skipped", {"reason": "developments section absent"})]
    ids = Counter(row.get("development_id") for row in developments if row.get("development_id"))
    duplicates = sorted(key for key, count in ids.items() if count > 1)
    ranks = [PRIORITY_ORDER.get(str(row.get("priority")), 4) for row in developments]
    inversions = [
        {"position": index, "priority": developments[index].get("priority"), "after": developments[index - 1].get("priority")} for index in range(1, len(ranks)) if ranks[index] < ranks[index - 1]
    ]
    out = [result("development_identity", "fail" if duplicates else "pass", {"duplicates": duplicates, "count": len(developments)})]
    out.append(result("priority_ordering", "fail" if inversions else "pass", inversions))
    summary = as_dict(report.get("summary"))
    metrics = as_dict(report.get("metrics"))
    material = sum(1 for row in developments if row.get("priority") in ("critical", "high", "medium"))
    count_errors = []
    if summary.get("development_count") is not None and summary["development_count"] != len(developments):
        count_errors.append({"field": "summary.development_count", "reported": summary["development_count"], "actual": len(developments)})
    reported_material = pick(metrics, "material_changes_detected", "material_changes")
    if reported_material is not None and reported_material not in (material, len(developments)):
        count_errors.append({"field": "metrics.material_changes", "reported": reported_material, "material": material})
    if summary.get("development_count") is None and reported_material is None:
        out.append(result("development_counts", "skipped", {"reason": "no reported counts"}))
    else:
        out.append(result("development_counts", "fail" if count_errors else "pass", count_errors))
    return out


def check_valuation_gaps(report: dict, evidence: dict) -> list[dict]:
    """Recompute valuation gaps and the expected-return convergence direction."""
    prices = as_dict(evidence.get("prices"))
    values = as_dict(evidence.get("intrinsic_values"))
    checked, gap_errors, direction_errors = 0, [], []
    for section in ("valuation_attribution", "opportunities"):
        for row in as_rows(report.get(section)):
            key = issuer(row)
            price = num(prices.get(key)) if key in prices else num(pick(row, "price", "market_price"))
            value = num(values.get(key)) if key in values else num(pick(row, "intrinsic_value", "value_per_share", "fair_value"))
            if not price or value is None:
                continue
            gap = value / price - 1.0
            checked += 1
            reported = fraction(row, "valuation_gap")
            if reported is not None and abs(reported - gap) > GAP_TOL:
                gap_errors.append({"section": section, "issuer": key, "reported_gap": reported, "recomputed_gap": round(gap, 6)})
            expected = as_dict(row.get("expected_return"))
            convergence = num(pick(expected, "convergence", "convergence_component", "valuation_convergence"))
            if convergence is not None and abs(gap) > GAP_TOL and convergence * gap < 0:
                direction_errors.append({"section": section, "issuer": key, "gap": round(gap, 6), "convergence": convergence})
    if not checked:
        return [result("valuation_gap", "skipped", {"reason": "no rows with both price and intrinsic value"})]
    return [
        result("valuation_gap", "fail" if gap_errors else "pass", {"checked": checked, "errors": gap_errors}),
        result("expected_return_direction", "fail" if direction_errors else "pass", direction_errors),
    ]


def component_sum(value: Any) -> float | None:
    """Sum attribution components given as ``{name: value}`` or ``[{name, value}]``."""
    numbers = [num(item) for item in value.values()] if isinstance(value, dict) else [num(row.get("value")) for row in as_rows(value)]
    return None if not numbers or any(number is None for number in numbers) else sum(numbers)


def check_attribution(report: dict, _evidence: dict) -> list[dict]:
    """Components + interactions + residual must equal the attributed total."""
    rows = [row for row in as_rows(report.get("valuation_attribution")) if row.get("components")]
    if not rows:
        return [result("attribution_sum", "skipped", {"reason": "no attribution components"})]
    errors = []
    for row in rows:
        total = num(pick(row, "total", "price_change"))
        components = component_sum(row.get("components"))
        if total is None or components is None:
            errors.append({"issuer": issuer(row), "reason": "total or components not numeric"})
            continue
        recomputed = components + (component_sum(row.get("interactions")) or 0.0) + (num(row.get("residual")) or 0.0)
        if abs(recomputed - total) > max(1e-4, 1e-3 * abs(total)):
            errors.append({"issuer": issuer(row), "total": total, "recomputed": round(recomputed, 8)})
    return [result("attribution_sum", "fail" if errors else "pass", {"checked": len(rows), "errors": errors})]


def check_risk_contributions(report: dict, _evidence: dict) -> list[dict]:
    """Risk contributions (fractions) must sum to one."""
    rows = as_rows(as_dict(report.get("risk")).get("contributions"))
    values = [fraction(row, "contribution") for row in rows]
    if not rows or any(value is None for value in values):
        return [result("risk_contribution_sum", "skipped", {"reason": "no complete risk contributions"})]
    total = sum(values)
    return [result("risk_contribution_sum", "pass" if abs(total - 1.0) <= 0.02 else "fail", {"sum": round(total, 6)})]


def is_withheld(row: dict, keys: tuple[str, ...]) -> bool:
    """Return whether a row's valuation is diagnostic/withheld."""
    status = str(pick(row, *keys) or "").lower()
    eligibility = as_dict(row.get("eligibility"))
    return status in WITHHELD or eligibility.get("authoritative") is False


def check_opportunity_gating(report: dict, _evidence: dict) -> list[dict]:
    """Opportunities on withheld valuations must not be authoritative/allocation-eligible."""
    opportunities = as_rows(report.get("opportunities"))
    if not opportunities:
        return [result("opportunity_gating", "skipped", {"reason": "no opportunities"})]
    withheld = {issuer(row) for row in as_rows(report.get("valuation_attribution")) if is_withheld(row, ("status", "valuation_status", "publication_status"))}
    errors = []
    for row in opportunities:
        gated = issuer(row) in withheld or is_withheld(row, ("valuation_status", "publication_status"))
        eligible = (
            row.get("authoritative") is True or row.get("allocation_basis") in (True, "valuation", "authoritative_valuation") or as_dict(row.get("eligibility")).get("allocation_eligible") is True
        )
        if gated and (eligible or str(row.get("valuation_status") or "").lower() == "authoritative"):
            errors.append({"issuer": issuer(row)})
    return [result("opportunity_gating", "fail" if errors else "pass", {"withheld": sorted(withheld), "errors": errors})]


def check_baseline_claims(report: dict, _evidence: dict) -> list[dict]:
    """A baseline must not label pre-cutoff evidence as new."""
    baseline = as_dict(report.get("baseline"))
    cutoff = parse_when(baseline.get("comparison_cutoff"))
    if not baseline.get("is_baseline"):
        return [result("baseline_new_claims", "skipped", {"reason": "not a baseline briefing"})]
    if cutoff is None:
        return [result("baseline_new_claims", "skipped", {"reason": "baseline without comparison cutoff"})]
    cutoff_dt = cutoff if isinstance(cutoff, datetime) else datetime(cutoff.year, cutoff.month, cutoff.day, tzinfo=UTC)
    errors = []
    for row in as_rows(report.get("developments")):
        available = parse_when(row.get("available_at"))
        if isinstance(available, date) and not isinstance(available, datetime):
            available = datetime(available.year, available.month, available.day, tzinfo=UTC)
        if row.get("status") in NEW_STATUSES and available is not None and available < cutoff_dt:
            errors.append({"development_id": row.get("development_id"), "available_at": row.get("available_at")})
    return [result("baseline_new_claims", "fail" if errors else "pass", errors)]


def check_upcoming_buckets(report: dict, evidence: dict) -> list[dict]:
    """Upcoming events must lie in the future and within their bucket horizon."""
    upcoming = as_dict(report.get("upcoming_events"))
    as_of = parse_when(evidence.get("as_of") or report.get("as_of"))
    if not upcoming or as_of is None:
        return [result("upcoming_buckets", "skipped", {"reason": "no upcoming events or as_of"})]
    as_of_date = as_of.date() if isinstance(as_of, datetime) else as_of
    errors, checked = [], 0
    for bucket, days in BUCKET_DAYS.items():
        for row in as_rows(upcoming.get(bucket)):
            when = parse_when(pick(row, "date", "scheduled_at", "event_date", "at"))
            if when is None:
                errors.append({"bucket": bucket, "title": row.get("title"), "reason": "missing date"})
                continue
            checked += 1
            if isinstance(when, datetime) and isinstance(as_of, datetime):
                delta = when - as_of
                bad = delta < -timedelta(hours=1) or delta > timedelta(days=days, hours=1)
            else:
                day_delta = ((when.date() if isinstance(when, datetime) else when) - as_of_date).days
                bad = day_delta < 0 or day_delta > days
            if bad:
                errors.append({"bucket": bucket, "title": row.get("title"), "date": str(when), "as_of": str(as_of)})
    return [result("upcoming_buckets", "fail" if errors else "pass", {"checked": checked, "errors": errors})]


def check_shared_shocks(report: dict, _evidence: dict) -> list[dict]:
    """Shared-shock components must carry the sign implied by the declared exposure direction."""
    by_shock: dict[str, list[tuple[str, str, float]]] = {}
    for row in as_rows(report.get("valuation_attribution")):
        components = row.get("components")
        for component in as_rows(components) if isinstance(components, list) else []:
            value = num(component.get("value"))
            shock = component.get("shock_id")
            direction = str(component.get("exposure_direction") or "").lower()
            if shock and direction in ("adverse", "beneficial") and value is not None:
                by_shock.setdefault(str(shock), []).append((issuer(row), direction, value))
    if not by_shock:
        return [result("shared_shock_signs", "skipped", {"reason": "no shared-shock components with declared direction"})]
    errors = []
    for shock, rows in by_shock.items():
        for name, direction, value in rows:
            if (direction == "adverse" and value > 0) or (direction == "beneficial" and value < 0):
                errors.append({"shock_id": shock, "issuer": name, "direction": direction, "value": value})
        directions = {direction for _name, direction, _value in rows}
        nonzero = [value for _name, _direction, value in rows if value]
        if directions == {"adverse", "beneficial"} and nonzero and (all(v > 0 for v in nonzero) or all(v < 0 for v in nonzero)):
            errors.append({"shock_id": shock, "reason": "opposite exposures attributed the same sign"})
    return [result("shared_shock_signs", "fail" if errors else "pass", {"shocks": sorted(by_shock), "errors": errors})]


CHECKS = (
    check_nav,
    check_developments,
    check_valuation_gaps,
    check_attribution,
    check_risk_contributions,
    check_opportunity_gating,
    check_baseline_claims,
    check_upcoming_buckets,
    check_shared_shocks,
)


def validate_briefing_report(report: dict, *, evidence: dict | None = None) -> dict:
    """Independently verify a briefing report; returns checks and pass/fail/warn/skip counts."""
    report = report if isinstance(report, dict) else {}
    evidence = evidence if isinstance(evidence, dict) else {}
    checks = [item for check in CHECKS for item in check(report, evidence)]
    counts = Counter(item["status"] for item in checks)
    return {
        "schema": "m7_6_briefing_independent_validation_v1",
        "briefing_id": report.get("briefing_id"),
        "checks": checks,
        "passed": counts.get("pass", 0),
        "failed": counts.get("fail", 0),
        "warnings": counts.get("warn", 0),
        "skipped": counts.get("skipped", 0),
        "ok": counts.get("fail", 0) == 0,
        "failed_checks": [item["check"] for item in checks if item["status"] == "fail"],
    }


def main(argv: list[str] | None = None) -> int:
    """CLI: validate a report JSON (optionally with independent evidence) and print a JSON summary."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("report", type=Path)
    parser.add_argument("--evidence", type=Path)
    args = parser.parse_args(argv)
    report = json.loads(args.report.read_text(encoding="utf-8"))
    evidence = json.loads(args.evidence.read_text(encoding="utf-8")) if args.evidence else None
    summary = validate_briefing_report(report, evidence=evidence)
    sys.stdout.write(json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n")
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
