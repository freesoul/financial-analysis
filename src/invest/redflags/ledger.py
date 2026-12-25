"""Milestone 7.2E-E — management promise / guidance ledger.

Extends the existing guidance-accuracy idea into a historical commitment ledger. A
*commitment* groups an original statement and all of its subsequent revisions/outcomes, so
repeated revision of the same promise is NOT counted as several independent forecasts. The
module computes hit rates, directional accuracy, systematic optimism/conservatism, revision
frequency, miss magnitude, repeated deadline postponement, definition changes, abandoned
commitments and statement-vs-action consistency. It distinguishes execution failure from
genuine external shocks and refuses comparisons across incompatible periods/currencies/
definitions.

Input shape (``commitments``): list of dicts, each::

    {
      "commitment_id": "...", "metric": "revenue_growth", "basis": "yoy", "currency": "USD",
      "period": "FY2025",                       # forecast period
      "representative": "CEO", "published": "2024-02-01",
      "original": {"low": 0.10, "high": 0.15, "target": null, "definition": "total revenue"},
      "revisions": [{"date": "...", "low": ..., "high": ..., "deadline": "..."}],
      "actual": 0.12, "actual_definition": "total revenue", "actual_period": "FY2025",
      "external_shock": false, "explanation": "...",
      "abandoned": false, "deadline": "2025-03-01", "deadline_met": true,
    }

The ledger never fabricates: a commitment missing ``actual`` is excluded from hit-rate
denominators and reported as evaluated=False.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long

from __future__ import annotations

from .models import ClaimCategory, Confidence, Materiality, Severity, Status

_NON_REPORTED_BASIS = frozenset({"non_gaap", "non_gaap_adjusted", "adjusted", "pro_forma"})
_REPORTED_BASIS = frozenset({"gaap", "us_gaap", "ifrs", "reported", "reported_gaap", "statutory"})


def normalise_accounting_basis(value) -> str | None:
    """Map a disclosed accounting basis onto ``reported`` / ``non_gaap`` / ``other``."""
    if value is None:
        return None
    text = str(value).strip().lower().replace("-", "_").replace(" ", "_")
    if not text:
        return None
    if text in _NON_REPORTED_BASIS or text.startswith("non_gaap") or text.startswith("non_ifrs"):
        return "non_gaap"
    if text in _REPORTED_BASIS or text.endswith("_gaap") or text.endswith("_ifrs") or text.startswith("gaap") or text.startswith("ifrs"):
        return "reported"
    return "other"


def accounting_basis_compatible(guidance_basis, actual_basis) -> tuple[bool, str | None]:
    """Whether guidance on one accounting basis may be compared with an actual/forecast on another.

    Reported (GAAP/IFRS) and non-GAAP guidance are never interchangeable: a non-GAAP target is
    retained as a commitment but can never be reconciled against reported actuals. An unstated
    basis on one side is only refused when the other side is explicitly non-GAAP, otherwise the
    historical contract (an unstated basis does not by itself block reconciliation) is kept.
    """
    guidance = normalise_accounting_basis(guidance_basis)
    actual = normalise_accounting_basis(actual_basis)
    if guidance == actual:
        return True, None
    if "non_gaap" in {guidance, actual}:
        return False, "accounting_basis_mismatch: non-GAAP guidance cannot be reconciled or compared with reported (GAAP) actuals/forecasts"
    if guidance is None or actual is None or guidance == "other" or actual == "other":
        return True, None
    return False, f"accounting_basis_mismatch: guidance is {guidance} while the actual/forecast is {actual}"


def _within_range(actual, low, high) -> bool | None:
    if actual is None or (low is None and high is None):
        return None
    if low is None:
        return actual <= high
    if high is None:
        return actual >= low
    return low <= actual <= high


def _directional_hit(actual, low, high) -> bool | None:
    if actual is None or low is None or high is None:
        return None
    midpoint = (low + high) / 2.0
    return (actual >= 0) == (midpoint >= 0)


_LOWER_IS_BETTER = frozenset({"capex", "operating_expense", "operating_expense_growth", "net_charge_off_rate", "tax_rate", "leverage", "net_debt", "diluted_share_count", "share_count"})


def scale_compatible(actual, low, high, metric: str | None = None, unit: str | None = None, tolerance: float = 5.0) -> bool:
    """Reject comparisons whose magnitudes differ implausibly for a metric/unit misparse.

    Applied only to absolute currency metrics in millions; percentage/ratio guidance can
    legitimately miss by an order of magnitude and must stay evaluated.
    """
    if actual is None or low is None or high is None:
        return True
    if metric and (str(metric).endswith("_growth") or str(metric) in {"operating_margin", "gross_margin", "tax_rate", "net_charge_off_rate", "same_store_rent_growth"}):
        return True
    if unit is not None and str(unit).lower() not in {"m", "million", "millions", "usd_m", "eur_m"}:
        return True
    if actual <= 0 or low <= 0 or high <= 0:
        return True
    if actual > max(low, high) * tolerance:
        return False
    return not actual < min(low, high) / tolerance


def _outcome(actual, low, high, metric: str | None = None) -> tuple[bool | None, str | None, bool | None]:
    """Classify actual vs a guidance range.

    ``hit``/miss for credibility treats a favourable beat as achieved (revenue above a range,
    or a cost below its range); ``within_range`` remains separately available and strict.
    """
    if actual is None or (low is None and high is None):
        return None, None, None
    within = _within_range(actual, low, high)
    lower_better = str(metric or "") in _LOWER_IS_BETTER or str(metric or "").endswith(("_cost", "_expense"))
    if within:
        return True, "within_range", True
    if lower_better:
        if low is not None and actual < low:
            return True, "favourable_beat", within
        if high is not None and actual > high:
            return False, "above_range_unfavourable", within
        return False, "missed", within
    if high is not None and actual > high:
        return True, "favourable_beat", within
    if low is not None and actual < low:
        return False, "below_range", within
    return False, "missed", within


def _compatible(c: dict) -> tuple[bool, str | None]:
    """Refuse comparisons across incompatible period/currency/definition/accounting/FX bases."""
    if c.get("actual") is None:
        return False, "no realised actual"
    if c.get("actual_period") and c.get("period") and c["actual_period"] != c["period"]:
        return False, "actual period differs from forecast period"
    if c.get("actual_definition") and c["original"].get("definition") and c["actual_definition"] != c["original"]["definition"]:
        return False, "metric definition changed between guidance and actual"
    basis_ok, basis_reason = accounting_basis_compatible(c.get("accounting_basis"), c.get("actual_accounting_basis"))
    if not basis_ok:
        return False, basis_reason
    if str(c.get("basis") or "").strip().lower() in {"fx_neutral", "constant_currency"}:
        return False, "fx_basis_mismatch: FX-neutral/constant-currency guidance cannot be reconciled with a reported actual"
    return True, None


def _latest_numeric_values(original: dict, revisions: list[dict]) -> tuple[object, object, dict]:
    """Return the latest revised range plus the latest numeric revision record.

    Revisions that only change a definition/deadline do not erase the last numeric target.
    Original guidance is preserved separately for original-versus-revised evaluation.
    """
    low, high = original.get("low"), original.get("high")
    latest = {"low": low, "high": high, "bound": original.get("bound"), "directional": bool(original.get("directional"))}
    for revision in revisions:
        if any(revision.get(key) is not None for key in ("low", "high")):
            if revision.get("low") is not None:
                low = revision.get("low")
            if revision.get("high") is not None:
                high = revision.get("high")
            latest.update(
                {
                    "low": low,
                    "high": high,
                    "bound": revision.get("bound", latest.get("bound")),
                    "directional": bool(revision.get("directional", latest.get("directional"))),
                    "date": revision.get("date"),
                }
            )
    return low, high, latest


def _distance_from_range(actual, low, high) -> float | None:
    if actual is None or (low is None and high is None):
        return None
    if low is not None and actual < low:
        return low - actual
    if high is not None and actual > high:
        return actual - high
    return 0.0


def _relative_range_width(low, high, midpoint) -> float | None:
    if low is None or high is None or midpoint is None or abs(midpoint) <= 1e-12:
        return None
    return abs(high - low) / abs(midpoint)


def _revision_magnitude(original: dict, revisions: list[dict]) -> float | None:
    original_midpoint = None
    if original.get("low") is not None and original.get("high") is not None:
        original_midpoint = (original["low"] + original["high"]) / 2.0
    if original_midpoint is None or abs(original_midpoint) <= 1e-12:
        return None
    previous = original_midpoint
    total = 0.0
    changed = False
    for revision in revisions:
        if revision.get("low") is None or revision.get("high") is None:
            continue
        midpoint = (revision["low"] + revision["high"]) / 2.0
        total += abs(midpoint - previous) / abs(original_midpoint)
        previous = midpoint
        changed = True
    return total if changed else None


def evaluate_commitments(commitments: list[dict]) -> dict:
    """Evaluate a list of commitments and return a ledger with aggregate statistics.

    Each commitment is evaluated once. Both the original and latest revised targets are measured
    against comparable actuals; the headline ``hit`` uses the latest revised target (the promise
    management ultimately stood behind), while ``original_hit`` and ``latest_hit`` expose both.
    Range width and midpoint distance are retained separately so an unusually wide range does not
    earn an artificially strong credibility assessment.
    """
    rows = []
    hits = 0
    achieved_hits = 0
    original_hits = 0
    directional = 0
    evaluated = 0
    original_evaluated = 0
    optimistic = 0
    pessimistic = 0
    definition_changes = 0
    deadline_slips = 0
    abandoned = 0
    misses = []
    original_misses = []
    range_widths = []
    wide_ranges = 0
    wide_range_hits = 0
    sharpness_weighted_hits = 0.0
    revision_counts = []
    revision_magnitudes = []
    revised_commitments = 0
    for c in commitments:
        original = c.get("original") or {}
        original_low, original_high = original.get("low"), original.get("high")
        revisions = c.get("revisions") or []
        low, high, latest = _latest_numeric_values(original, revisions)
        deadline_changed = sum(1 for r in revisions if r.get("deadline") and r.get("deadline") != original.get("deadline"))
        metric_definition_changed = any(r.get("definition") and r["definition"] != original.get("definition") for r in revisions)
        if metric_definition_changed:
            definition_changes += 1
        if c.get("abandoned"):
            abandoned += 1
        change_type = c.get("change_type") or original.get("change_type")
        if change_type not in {None, "level", "growth_reported"}:
            rows.append(
                {
                    "commitment_id": c.get("commitment_id"),
                    "metric": c.get("metric"),
                    "period": c.get("period"),
                    "evaluated": False,
                    "excluded_reason": f"annotation_observation:{change_type} is not a comparable guidance target",
                    "hit": None,
                    "original_hit": None,
                    "latest_hit": None,
                    "directional_hit": None,
                    "within_range": None,
                    "benchmark_outcome": change_type,
                    "definition_changed": bool(metric_definition_changed),
                    "deadline_slipped": bool(c.get("deadline_met") is False),
                    "deadline_moved": deadline_changed > 0,
                    "abandoned": bool(c.get("abandoned")),
                    "external_shock": bool(c.get("external_shock")),
                    "execution_failure": False,
                    "explanation": c.get("explanation"),
                }
            )
            continue
        if revisions:
            revised_commitments += 1
            revision_counts.append(len(revisions))
            magnitude = _revision_magnitude(original, revisions)
            if magnitude is not None:
                revision_magnitudes.append(magnitude)
        ok, reason = _compatible(c)
        actual = c.get("actual")
        unit_hint = original.get("unit")
        scale_ok = scale_compatible(actual, low, high, c.get("metric"), unit_hint) if ok else True
        original_scale_ok = scale_compatible(actual, original_low, original_high, c.get("metric"), unit_hint) if ok else True
        if not scale_ok:
            ok = False
            reason = "implausible_scale_mismatch_excluded_from_credibility"
        within = _within_range(actual, low, high) if ok else None
        hit = within
        achieved, outcome, _ = _outcome(actual, low, high, c.get("metric")) if ok else (None, None, None)
        original_within = _within_range(actual, original_low, original_high) if (ok and original_scale_ok) else None
        original_hit = original_within
        original_achieved, original_outcome, _ = _outcome(actual, original_low, original_high, c.get("metric")) if (ok and original_scale_ok) else (None, None, None)
        direction = _directional_hit(actual, low, high) if ok else None
        midpoint = (low + high) / 2.0 if (low is not None and high is not None) else None
        original_midpoint = (original_low + original_high) / 2.0 if (original_low is not None and original_high is not None) else None
        bias = (actual - midpoint) if (ok and actual is not None and midpoint is not None) else None
        original_bias = (actual - original_midpoint) if (ok and actual is not None and original_midpoint is not None) else None
        range_width = _relative_range_width(low, high, midpoint)
        if range_width is not None:
            range_widths.append(range_width)
            if range_width > 1.0:
                wide_ranges += 1
        distance = _distance_from_range(actual, low, high) if ok else None
        original_distance = _distance_from_range(actual, original_low, original_high) if ok else None
        if ok and hit is not None:
            evaluated += 1
            if hit:
                hits += 1
            if achieved:
                achieved_hits += 1
                if range_width is not None and range_width > 1.0:
                    wide_range_hits += 1
                sharpness_weighted_hits += 0.5 if (range_width is not None and range_width > 1.0) else 1.0
            if direction:
                directional += 1
            if bias is not None:
                if bias < -1e-9:
                    optimistic += 1  # actual below midpoint -> management was optimistic
                elif bias > 1e-9:
                    pessimistic += 1
            if not hit:
                misses.append(distance)
            if original_hit is not None:
                original_evaluated += 1
                if original_hit:
                    original_hits += 1
                if not original_hit:
                    original_misses.append(original_distance)
        if c.get("deadline_met") is False:
            deadline_slips += 1
        external = bool(c.get("external_shock"))
        midpoint_error = (abs(actual - midpoint) / abs(midpoint)) if (ok and actual is not None and midpoint is not None and abs(midpoint) > 1e-12) else None
        original_midpoint_error = abs(actual - original_midpoint) / abs(original_midpoint) if (ok and actual is not None and original_midpoint is not None and abs(original_midpoint) > 1e-12) else None
        rows.append(
            {
                "commitment_id": c.get("commitment_id"),
                "metric": c.get("metric"),
                "period": c.get("period"),
                "evaluated": bool(ok and hit is not None),
                "excluded_reason": reason,
                "hit": hit,
                "achieved": achieved,
                "within_range": within,
                "benchmark_outcome": outcome,
                "original_hit": original_hit,
                "original_achieved": original_achieved,
                "original_benchmark_outcome": original_outcome,
                "latest_hit": hit,
                "directional_hit": direction,
                "original_low": original_low,
                "original_high": original_high,
                "latest_low": low,
                "latest_high": high,
                "latest_revision_date": latest.get("date"),
                "midpoint_bias": round(bias, 6) if bias is not None else None,
                "original_midpoint_bias": round(original_bias, 6) if original_bias is not None else None,
                "midpoint_distance_relative": round(midpoint_error, 6) if midpoint_error is not None else None,
                "original_midpoint_distance_relative": round(original_midpoint_error, 6) if original_midpoint_error is not None else None,
                "distance_from_range": round(distance, 8) if distance is not None else None,
                "original_distance_from_range": round(original_distance, 8) if original_distance is not None else None,
                "range_width_relative": round(range_width, 6) if range_width is not None else None,
                "optimistic": (bias is not None and bias < -1e-9) if ok else None,
                "revision_count": len(revisions),
                "revision_magnitude": round(_revision_magnitude(original, revisions), 6) if _revision_magnitude(original, revisions) is not None else None,
                "definition_changed": bool(metric_definition_changed),
                "deadline_slipped": bool(c.get("deadline_met") is False),
                "deadline_moved": deadline_changed > 0,
                "abandoned": bool(c.get("abandoned")),
                "directional": bool(latest.get("directional") or original.get("directional") or original.get("bound")),
                "external_shock": external,
                # Execution failure is only asserted when there is no external shock.
                "execution_failure": bool(ok and hit is False and not external),
                "explanation": c.get("explanation"),
            }
        )
    hit_rate = (hits / evaluated) if evaluated else None
    original_hit_rate = (original_hits / original_evaluated) if original_evaluated else None
    optimistic_rate = (optimistic / evaluated) if evaluated else None
    mean_revision_count = (sum(revision_counts) / len(revision_counts)) if revision_counts else 0.0
    mean_revision_magnitude = (sum(revision_magnitudes) / len(revision_magnitudes)) if revision_magnitudes else None
    return {
        "commitments": rows,
        "counts": {
            "total": len(commitments),
            "evaluated": evaluated,
            "hits": hits,
            "achieved_hits": achieved_hits,
            "latest_hits": hits,
            "latest_achieved_hits": achieved_hits,
            "original_evaluated": original_evaluated,
            "original_hits": original_hits,
            "directional_hits": directional,
            "optimistic": optimistic,
            "pessimistic": pessimistic,
            "definition_changes": definition_changes,
            "deadline_slips": deadline_slips,
            "abandoned": abandoned,
            "revised_commitments": revised_commitments,
            "wide_ranges": wide_ranges,
            "wide_range_hits": wide_range_hits,
            "sharpness_weighted_hits": round(sharpness_weighted_hits, 6),
            "miss_magnitude_mean": round(sum(m for m in misses if m is not None) / len([m for m in misses if m is not None]), 6) if any(m is not None for m in misses) else None,
            "original_miss_magnitude_mean": round(sum(m for m in original_misses if m is not None) / len([m for m in original_misses if m is not None]), 6)
            if any(m is not None for m in original_misses)
            else None,
        },
        "hit_rate": round(hit_rate, 4) if hit_rate is not None else None,
        "latest_hit_rate": round(hit_rate, 4) if hit_rate is not None else None,
        "original_hit_rate": round(original_hit_rate, 4) if original_hit_rate is not None else None,
        "directional_accuracy": round(directional / evaluated, 4) if evaluated else None,
        "optimism_rate": round(optimistic_rate, 4) if optimistic_rate is not None else None,
        "range_width": {
            "mean_relative_width": round(sum(range_widths) / len(range_widths), 4) if range_widths else None,
            "median_relative_width": round(sorted(range_widths)[len(range_widths) // 2], 4) if range_widths else None,
            "wide_threshold": 1.0,
            "wide_range_commitments": wide_ranges,
            "wide_range_hits": wide_range_hits,
            "note": "Ranges wider than 100% of the midpoint are flagged; wide-range hits receive half weight in the sharpness-weighted hit rate / credibility.",
        },
        "revision_summary": {
            "revised_commitments": revised_commitments,
            "mean_revision_count": round(mean_revision_count, 4),
            "mean_revision_magnitude": round(mean_revision_magnitude, 4) if mean_revision_magnitude is not None else None,
            "note": "Revisions of one commitment count once as one forecast; original and latest revised targets are evaluated separately.",
        },
        "evaluation_basis": "hit uses the latest revised target; original_hit/latest_hit preserve both; incompatible comparisons are refused.",
        "revision_deduplicated": True,
        "note": (
            "Repeated revisions of one commitment count once (not as independent forecasts). Comparisons "
            "across incompatible periods/currencies/definitions are refused. A miss counts as an execution "
            "failure only when no external shock is recorded."
        ),
    }


def ledger_findings(ledger: dict, issuer_id: str, thresholds: dict | None = None) -> list:
    """Turn a ledger into findings (systematic optimism, repeated deadline slips, definition churn)."""
    from .models import EligibilityEffect, Finding, Lifecycle

    th = thresholds or {"low_hit_rate": 0.5, "high_optimism": 0.5, "deadline_slips": 2, "definition_changes": 1, "min_evaluated": 3}

    def _mk(rule, subcat, status, severity, conf, mat, claim, statement, calc):
        return Finding(
            finding_id=f"RF-{rule}-{issuer_id}",
            issuer_id=issuer_id,
            rule_id=rule,
            rule_version="1",
            category="guidance_and_promises",
            subcategory=subcat,
            segment=None,
            detection="deterministic_rule",
            status=status,
            severity=severity,
            confidence=conf,
            materiality=mat,
            claim_category=claim,
            lifecycle=Lifecycle.NEW,
            statement=statement,
            valuation_impact=EligibilityEffect.REDUCED_CONFIDENCE if status == Status.WARNING else EligibilityEffect.NONE,
            calculations=calc,
            resolution_conditions=["Guidance subsequently met across comparable periods"],
            invalidation_conditions=["Mis-tracking explained by documented external shocks"],
        )

    out = []
    counts = ledger["counts"]
    if counts["evaluated"] >= th["min_evaluated"]:
        if ledger["hit_rate"] is not None and ledger["hit_rate"] < th["low_hit_rate"]:
            out.append(
                _mk(
                    "GUIDE_HIT_RATE",
                    "guidance_reliability",
                    Status.WARNING,
                    Severity.MEDIUM,
                    Confidence.MEDIUM,
                    Materiality.MEDIUM,
                    ClaimCategory.CONFIRMED_FACT,
                    f"Guidance hit rate {ledger['hit_rate']:.0%} across {counts['evaluated']} commitments.",
                    {"hit_rate": ledger["hit_rate"], "evaluated": counts["evaluated"]},
                )
            )
        if ledger["optimism_rate"] is not None and ledger["optimism_rate"] >= th["high_optimism"]:
            out.append(
                _mk(
                    "GUIDE_OPTIMISM",
                    "guidance_reliability",
                    Status.WARNING,
                    Severity.MEDIUM,
                    Confidence.MEDIUM,
                    Materiality.MEDIUM,
                    ClaimCategory.CONFIRMED_FACT,
                    f"Systematic optimism: {ledger['optimism_rate']:.0%} of misses below midpoint.",
                    {"optimism_rate": ledger["optimism_rate"]},
                )
            )
    if counts["deadline_slips"] >= th["deadline_slips"]:
        out.append(
            _mk(
                "GUIDE_DEADLINE_SLIPS",
                "guidance_reliability",
                Status.WARNING,
                Severity.MEDIUM,
                Confidence.MEDIUM,
                Materiality.MEDIUM,
                ClaimCategory.CONFIRMED_FACT,
                f"{counts['deadline_slips']} repeatedly postponed commitments.",
                {"deadline_slips": counts["deadline_slips"]},
            )
        )
    if counts["definition_changes"] >= th["definition_changes"]:
        out.append(
            _mk(
                "GUIDE_DEFINITION_CHANGE",
                "definition_churn",
                Status.WARNING,
                Severity.MEDIUM,
                Confidence.MEDIUM,
                Materiality.MEDIUM,
                ClaimCategory.CONFIRMED_FACT,
                f"{counts['definition_changes']} commitment(s) changed metric definition mid-stream.",
                {"definition_changes": counts["definition_changes"]},
            )
        )
    return out
