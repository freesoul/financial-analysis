"""Milestone 7.2G-R3 — structured management guidance and promise-ledger integration.

Turns the deterministic promise-ledger extraction (:mod:`invest.redflags.promise_ledger`) into a
structured guidance object that can be consumed by forecasting, valuation cross-checks, research
and reporting. Everything here is pure and offline: the caller supplies an already-acquired
``analyze_ticker`` analysis (or pre-built ledger commitments), and the pure builders here never
perform network access or AI calls. WP-D1 re-exports ``acquire_guidance_evidence`` from
:mod:`invest.redflags.promise_ledger` so the orchestrator can wire bounded SEC earnings-release
guidance acquisition through the same module.

Responsibilities
----------------
* :func:`build_structured_guidance` — flat commitments, nearest forward range per metric,
  realised historical accuracy (from :func:`invest.redflags.ledger.evaluate_commitments`),
  a deterministic credibility score, limitations and provenance.
* :func:`compare_guidance_to_forecast` — classify each forward guidance commitment against the
  internal modeled assumption path as ``agree`` / ``differ`` / ``incomparable``. A material
  ``differ`` is never silently accepted: it carries the numeric departure and either the model's
  recorded mechanism or an explicit adversarial-review flag. Absolute-currency metrics (revenue,
  FCF, EPS, capex) are comparable only when both currencies are known and equal; rate metrics
  (growth, margin, tax rate) are currency-agnostic. Annual periods are aligned by fiscal-year label
  and flagged ``fiscal_calendar_assumed`` when the issuer's fiscal year end is unknown; quarterly
  guidance is incomparable rather than mapped onto assumed calendar quarter boundaries.
* :func:`guidance_assumption_hints` — bounded, evidence-cited anchor suggestions for a forecast
  proposer, only when the ledger-derived credibility clears a threshold.
* :func:`management_quality_from_ledger` — high/medium/low/unknown execution-quality rating.
* :func:`summary_for_research` — structured ``management_guidance_and_accuracy`` block with
  guidance-vs-model comparison counts.

Credibility mapping (deterministic, never fabricated)
-----------------------------------------------------
``credibility`` is the Laplace-smoothed ledger hit rate ``(hits + 1) / (evaluated + 2)`` when at
least ``MIN_EVALUATED_FOR_CREDIBILITY`` commitments have a like-for-like realised actual; below
that threshold it is ``None`` (the ledger refuses to score an unpriced promise). A credibility
of 0.5 means guidance has been met about as often as missed; above 0.5 it has historically been a
reliable anchor.
"""
# ruff: noqa: E501
# pylint: disable=missing-function-docstring, too-many-locals, too-many-branches

from __future__ import annotations

import re
from calendar import monthrange
from datetime import date

from ..redflags.ledger import accounting_basis_compatible, evaluate_commitments, normalise_accounting_basis
from ..redflags.promise_ledger import acquire_guidance_evidence, build_ledger_inputs
from .evidence_scope import subject_evidence

MIN_EVALUATED_FOR_CREDIBILITY = 3
MIN_EVALUATED_FOR_QUALITY = 3
QUALITY_HIGH_HIT_RATE = 0.75
QUALITY_MEDIUM_HIT_RATE = 0.5
DEFAULT_RATE_TOLERANCE = 0.005  # 50 bp for fraction-valued guidance (growth/margins)
DEFAULT_ABSOLUTE_TOLERANCE_FRACTION = 0.02  # 2% of the guidance midpoint for currency values
MATERIAL_RANGE_FRACTION = 0.25  # departures beyond this share of the guidance range are material

_PCT_METRICS = frozenset(
    {
        "revenue_growth",
        "operating_income_growth",
        "operating_margin",
        "gross_margin",
        "tax_rate",
        "arr_growth",
        "subscription_revenue_growth",
        "remaining_performance_obligations_growth",
        "current_remaining_performance_obligations_growth",
        "bookings_growth",
        "segment_revenue_growth",
    }
)
# Rate metrics are currency-agnostic: a 45% margin or a 9% growth rate compares across currencies.
# Every other supported metric (revenue, fcf, eps, capex, operating_income, operating_cash_flow) is
# absolute-currency and only comparable when both the guidance and forecast currencies are known and equal.
_RATE_METRICS = _PCT_METRICS | {"tax_rate"}
# Guidance metric -> the model assumption/forecast-line metric it is compared against.
_GUIDANCE_TO_MODEL_METRIC = {
    "revenue_growth": "revenue_growth",
    "operating_income_growth": "operating_income_growth",
    "operating_margin": "ebit_margin",
    "gross_margin": "gross_margin",
    "tax_rate": "tax_rate",
    "tax_rate_growth": "tax_rate_growth",
    "capex": "capex",
    "revenue": "revenue_level",
    "fcf": "fcf",
    "eps": "eps",
    "operating_income": "operating_income",
    "operating_cash_flow": "operating_cash_flow",
    # WP-D1 broadened metrics: same-name model lines/assumptions when the model provides
    # them, otherwise the comparison row is explicitly incomparable (never fabricated).
    "arr": "arr",
    "arr_growth": "arr_growth",
    "subscription_revenue": "subscription_revenue",
    "subscription_revenue_growth": "subscription_revenue_growth",
    "remaining_performance_obligations": "remaining_performance_obligations",
    "remaining_performance_obligations_growth": "remaining_performance_obligations_growth",
    "current_remaining_performance_obligations": "current_remaining_performance_obligations",
    "current_remaining_performance_obligations_growth": "current_remaining_performance_obligations_growth",
    "bookings": "bookings",
    "bookings_growth": "bookings_growth",
    "segment_revenue": "segment_revenue",
    "segment_revenue_growth": "segment_revenue_growth",
    "share_count": "share_count",
    "share_count_growth": "share_count_growth",
    "diluted_share_count": "diluted_share_count",
    "diluted_share_count_growth": "diluted_share_count_growth",
}
# Fraction metrics that map one-to-one onto a model rate assumption and are directly usable anchors.
_DIRECT_ANCHOR_METRICS = frozenset({"revenue_growth", "operating_margin", "gross_margin", "tax_rate"})


def _is_observation(item: dict) -> bool:
    """Whether a commitment is a reported level/growth observation worth surfacing.

    Annotation change types (prior-range revisions, bps impacts, FX-neutral growth, ...) remain
    raw observations but never become comparison rows or anchors. FX-neutral level targets are
    observations too, so comparison can surface them as incomparable instead of dropping them.
    """
    if item.get("role") in {"scenario_assumption", "historical_actual"}:
        return False
    change_type = item.get("change_type") or (item.get("original") or {}).get("change_type")
    if change_type is None:  # Existing, untyped ledger inputs retain their original contract.
        return True
    metric = str(item.get("metric") or "")
    return change_type == ("growth_reported" if metric.endswith("_growth") else "level")


def _is_comparable_target(item: dict) -> bool:
    """Whether a commitment is a like-for-like target for a reported-basis model/actual.

    Non-GAAP/custom accounting bases and FX-neutral/constant-currency targets are retained as
    observations but excluded from the hit rate, reported-basis anchors and assumption hints.
    """
    if not _is_observation(item):
        return False
    if str(item.get("basis") or "").strip().lower() in {"fx_neutral", "constant_currency"}:
        return False
    return normalise_accounting_basis(item.get("accounting_basis")) in {None, "reported"}


# --- structured extraction -----------------------------------------------------------------


def build_structured_guidance(
    analysis: dict,
    *,
    as_of: str,
    currency: str | None = None,
    disclosures: list[dict] | None = None,
    commitments: list[dict] | None = None,
    subject_id: str | None = None,
) -> dict:
    """Build the structured guidance object from an analysis payload or pre-built commitments.

    ``analysis`` is a unified ``analyze_ticker`` result (or normalized payload). When
    ``commitments`` is supplied the ledger extraction is skipped and those commitments are
    evaluated directly (they must carry any reconciled ``actual`` already). ``disclosures`` is
    forwarded to :func:`promise_ledger.build_ledger_inputs` to add or override filing excerpts.
    ``currency`` labels commitments when the ledger did not derive a reporting currency.
    Point-in-time selection happens inside the promise ledger: only disclosures published on or
    before ``as_of`` are considered.

    Returns::

        {
          "available": bool,
          "commitments": [{metric, period, low, high, midpoint, unit, currency, published,
                           status, actual, source_evidence_ids, ...}],
          "by_metric": {metric: {period, next_period_low, next_period_high, midpoint, ...}},
          "historical_accuracy": {evaluated, hits, misses, hit_rate, directionally_correct, ...},
          "credibility": float | None,
          "comparability": {"agree": [], "differ": [], "incomparable": []},
          "limitations": [str],
          "provenance": {...},
        }

    ``comparability`` starts empty; :func:`compare_guidance_to_forecast` produces the grouped
    rows once a forecast exists.
    """
    if commitments is not None:
        raw = list(commitments)
        built = {"commitments": raw, "sources": [], "limitations": []}
    else:
        # Ownership enforcement: only subject-owned disclosures may produce management guidance.
        scoped_analysis = analysis
        if subject_id is not None and isinstance(analysis, dict) and isinstance(analysis.get("evidence"), list):
            scoped_analysis = {**analysis, "evidence": subject_evidence(analysis["evidence"], subject_id=subject_id)}
        built = build_ledger_inputs(scoped_analysis, as_of=str(as_of), disclosures=disclosures, subject_id=subject_id)
        raw = list(built.get("commitments") or [])

    ledger = evaluate_commitments([item for item in raw if _is_comparable_target(item)])
    ledger_rows = {row.get("commitment_id"): row for row in ledger.get("commitments") or []}
    flattened = [_flatten_commitment(commitment, ledger_rows.get(commitment.get("commitment_id"))) for commitment in raw]

    fiscal_year_end_month = _fiscal_year_end_month_from_analysis(analysis)
    cutoff = _iso_date(as_of)
    _supersede_expired_with_actuals(
        flattened,
        analysis,
        fiscal_year_end_month=fiscal_year_end_month,
        cutoff=cutoff,
    )
    accuracy = _historical_accuracy(ledger, flattened)
    credibility = _credibility(accuracy)
    forward = _nearest_forward_by_metric(flattened, as_of=as_of, fiscal_year_end_month=fiscal_year_end_month)
    history_latest = _history_latest_period_end(analysis)
    effective_currency = _effective_currency(analysis, currency, raw)

    limitations = [str(item) for item in built.get("limitations") or [] if item]
    if not flattened:
        limitations.append("no explicit quantitative management guidance parsed; no guidance assumption anchor or accuracy score is available")
    if flattened and not forward:
        limitations.append("no forward-period quantitative guidance remains after the as-of cutoff; guidance cannot anchor the forecast")
    if credibility is None:
        limitations.append(
            f"guidance credibility withheld: {accuracy['evaluated']} evaluated commitment(s) (of {accuracy.get('eligible', 0)} eligible), fewer than {MIN_EVALUATED_FOR_CREDIBILITY} commitments with like-for-like realised actuals were evaluated"
        )
    unevaluated = sum(1 for item in flattened if item["status"] == "pending")
    if unevaluated > 0:
        limitations.append(
            f"{unevaluated} commitment(s) were not evaluated against a realised actual (pending period, missing like-for-like actual, or incompatible definition) and are excluded from the hit rate"
        )
    superseded = sum(1 for item in flattened if item.get("superseded_by_actual"))
    if superseded:
        limitations.append(f"{superseded} commitment(s) were superseded by compatible reported actuals and are excluded from forward guidance anchors")
    abandoned = sum(1 for item in flattened if item["abandoned"])
    if abandoned:
        limitations.append(f"{abandoned} commitment(s) were withdrawn/abandoned and are excluded from forward anchors")
    non_reported = [item for item in flattened if normalise_accounting_basis(item.get("accounting_basis")) not in {None, "reported"}]
    if non_reported:
        limitations.append(
            f"{len(non_reported)} non-GAAP/custom-accounting-basis commitment(s) are retained as observations but excluded from the hit rate, reported-basis anchors and model comparison"
        )
    fx_neutral = [item for item in flattened if str(item.get("basis") or "").strip().lower() in {"fx_neutral", "constant_currency"}]
    if fx_neutral:
        limitations.append(f"{len(fx_neutral)} FX-neutral/constant-currency commitment(s) are retained as observations but excluded from the reconciled hit rate and reported-basis anchors")
    if flattened and not effective_currency:
        limitations.append("guidance currency is unknown; currency-sensitive comparisons are withheld")

    return {
        "available": bool(flattened),
        "commitments": flattened,
        "observations": flattened,
        "by_metric": forward,
        "historical_accuracy": accuracy,
        "credibility": credibility,
        "comparability": {"agree": [], "differ": [], "incomparable": []},
        "limitations": _dedupe(limitations),
        "provenance": {
            "as_of": str(as_of),
            "currency": effective_currency,
            "source": "invest.redflags.promise_ledger.build_ledger_inputs",
            "extraction": "deterministic_numeric_guidance",
            "commitment_count": len(flattened),
            "eligible_count": accuracy.get("eligible", 0),
            "evaluated_count": accuracy["evaluated"],
            "credibility_minimum_evaluated": MIN_EVALUATED_FOR_CREDIBILITY,
            "sources": list(built.get("sources") or []),
            "history_latest_period_end": history_latest,
            "forecast_start_year": (int(history_latest[:4]) + 1) if history_latest else None,
            "fiscal_year_end_month": fiscal_year_end_month,
            "credibility_mapping": "laplace_smoothed_hit_rate=(hits+1)/(evaluated+2) when evaluated>=3; None below the minimum",
        },
    }


def _flatten_commitment(commitment: dict, ledger_row: dict | None) -> dict:
    original = commitment.get("original") or {}
    revisions = commitment.get("revisions") or []
    original_low = original.get("low")
    original_high = original.get("high")
    low, high = original_low, original_high
    bound = original.get("bound") or commitment.get("bound")
    directional = bool(bound or original.get("directional") or commitment.get("directional"))
    latest_revision_date = None
    for revision in revisions:
        if any(revision.get(key) is not None for key in ("low", "high")):
            if revision.get("low") is not None:
                low = revision.get("low")
            if revision.get("high") is not None:
                high = revision.get("high")
            bound = revision.get("bound", bound)
            directional = bool(revision.get("directional", directional))
            latest_revision_date = revision.get("date")
    metric = commitment.get("metric")
    period = commitment.get("period")
    evidence = commitment.get("evidence") or []
    source_ids = sorted({item.get("evidence_id") for item in evidence if item.get("evidence_id")})
    accounting_basis_ok = normalise_accounting_basis(commitment.get("accounting_basis")) in {None, "reported"}
    return {
        "commitment_id": commitment.get("commitment_id") or f"{metric}:{period}",
        "metric": metric,
        "segment": commitment.get("segment"),
        "period": period,
        "low": low,
        "high": high,
        "midpoint": _midpoint(low, high),
        "original_low": original_low,
        "original_high": original_high,
        "original_midpoint": _midpoint(original_low, original_high),
        "latest_low": low,
        "latest_high": high,
        "latest_midpoint": _midpoint(low, high),
        "latest_revision_date": latest_revision_date,
        "revision_count": len(revisions),
        "revision_magnitude": (ledger_row or {}).get("revision_magnitude"),
        "revision_cue": commitment.get("revision_cue") or original.get("revision_cue"),
        "change_type": commitment.get("change_type") or original.get("change_type"),
        "original_achieved": (ledger_row or {}).get("original_achieved"),
        "original_hit": (ledger_row or {}).get("original_hit"),
        "achieved": (ledger_row or {}).get("achieved"),
        "within_range": (ledger_row or {}).get("within_range"),
        "benchmark_outcome": (ledger_row or {}).get("benchmark_outcome"),
        "latest_hit": (ledger_row or {}).get("latest_hit"),
        "distance_from_range": (ledger_row or {}).get("distance_from_range"),
        "midpoint_distance_relative": (ledger_row or {}).get("midpoint_distance_relative"),
        "range_width_relative": (ledger_row or {}).get("range_width_relative"),
        "revisions": revisions,
        "unit": original.get("unit"),
        "currency": commitment.get("currency"),
        "basis": commitment.get("basis"),
        "accounting_basis": commitment.get("accounting_basis"),
        "accounting_basis_compatible": accounting_basis_ok,
        "sign": commitment.get("sign") or original.get("sign"),
        "comparison_reference": commitment.get("comparison_reference") or original.get("comparison_reference"),
        "reference_metric": commitment.get("reference_metric") or original.get("reference_metric"),
        "role": commitment.get("role") or original.get("role"),
        "source_excerpt": commitment.get("source_excerpt") or ((evidence[0].get("quote")) if evidence else None),
        "published": commitment.get("published"),
        "bound": bound,
        "directional": directional,
        "status": _commitment_status(commitment, ledger_row),
        "actual": commitment.get("actual"),
        "actual_period": commitment.get("actual_period"),
        "external_shock": bool(commitment.get("external_shock")),
        "definition_changed": bool(commitment.get("definition_changed")),
        "abandoned": bool(commitment.get("abandoned")),
        "superseded_by_actual": bool(commitment.get("superseded_by_actual") or (ledger_row or {}).get("superseded_by_actual")),
        "superseded_reason": commitment.get("superseded_reason") or (ledger_row or {}).get("superseded_reason"),
        "period_ended": bool(commitment.get("period_ended")),
        "source_evidence_ids": source_ids,
    }


def _commitment_status(commitment: dict, ledger_row: dict | None) -> str:
    if commitment.get("abandoned"):
        return "abandoned"
    if ledger_row and ledger_row.get("evaluated"):
        if ledger_row.get("hit"):
            return "met"
        if ledger_row.get("achieved") and ledger_row.get("directional"):
            return "met"
        return "missed"
    return "pending"


def _historical_accuracy(ledger: dict, flattened: list[dict]) -> dict:
    counts = ledger.get("counts") or {}
    evaluated_ids = [item["commitment_id"] for item in flattened if item["status"] in {"met", "missed"}]
    evaluated = len(evaluated_ids)
    hits = sum(1 for item in flattened if item["status"] in {"met", "missed"} and item.get("achieved", item["status"] == "met") is True)
    original_hits = sum(1 for item in flattened if item.get("original_achieved", item.get("original_hit")) is True)
    achieved_hits = hits
    return {
        "eligible": int(counts.get("total") or 0),
        "minimum_evaluated_for_credibility": MIN_EVALUATED_FOR_CREDIBILITY,
        "evaluated": evaluated,
        "hits": hits,
        "latest_hits": achieved_hits,
        "original_hits": original_hits,
        "original_evaluated": int(counts.get("original_evaluated", evaluated) or 0),
        "misses": max(0, evaluated - hits),
        "hit_rate": (hits / evaluated) if evaluated else None,
        "latest_hit_rate": (hits / evaluated) if evaluated else None,
        "original_hit_rate": (original_hits / evaluated) if evaluated else None,
        "directionally_correct": int(counts.get("directional_hits") or 0),
        "directional_accuracy": ledger.get("directional_accuracy"),
        "optimism_rate": ledger.get("optimism_rate"),
        "evaluated_commitment_ids": evaluated_ids,
        "range_width": ledger.get("range_width"),
        "revision_summary": ledger.get("revision_summary"),
        "wide_range_hits": int(counts.get("wide_range_hits") or 0),
        "sharpness_weighted_hits": counts.get("sharpness_weighted_hits"),
    }


def _credibility(accuracy: dict) -> float | None:
    evaluated = int(accuracy.get("evaluated") or 0)
    if evaluated < MIN_EVALUATED_FOR_CREDIBILITY:
        return None
    weighted_hits = accuracy.get("sharpness_weighted_hits")
    hits = float(weighted_hits) if weighted_hits is not None else float(accuracy.get("hits") or 0)
    return round((hits + 1.0) / (evaluated + 2.0), 4)


def _fiscal_year_end_month_from_analysis(analysis: dict | None) -> int | None:
    """Infer the issuer fiscal year-end month from annual report metadata when available."""
    if not isinstance(analysis, dict):
        return None
    financial_package = analysis.get("financial_package")
    candidates = []
    if isinstance(financial_package, dict):
        quality = financial_package.get("financial_data_quality") or {}
        candidates.append(quality.get("annual_report_date"))
        candidates.append(((financial_package.get("company_inputs") or {}).get("annual_filing") or {}).get("report_date"))
    profile = analysis.get("profile")
    if isinstance(profile, dict):
        candidates.append((profile.get("annual_filing") or {}).get("report_date"))
    for raw in candidates:
        text = str(raw or "")[:10]
        match = re.match(r"^\d{4}-(\d{2})-\d{2}$", text)
        if match:
            month = int(match.group(1))
            if 1 <= month <= 12:
                return month
    return None


def _fiscal_period_end(year: int, kind: str, quarter: int, fiscal_year_end_month: int | None) -> date:
    """Return an approximate fiscal period end date respecting the issuer's fiscal calendar."""
    fye_month = fiscal_year_end_month or 12
    fy_end_year = year + (1 if fye_month <= 2 else 0)
    months = fy_end_year * 12 + (fye_month - 1)
    if kind == "Q":
        months -= (4 - quarter) * 3
    end_year, end_month_index = divmod(months, 12)
    end_month = end_month_index + 1
    return date(end_year, end_month, monthrange(end_year, end_month)[1])


def _quarter_label_for_date(value, *, fiscal_year_end_month: int | None) -> str | None:
    parsed = _iso_date(value)
    if parsed is None:
        return None
    fye_month = fiscal_year_end_month or 12
    fiscal_year = parsed.year if parsed.month <= fye_month else parsed.year + 1
    for quarter in (4, 3, 2, 1):
        end = _fiscal_period_end(fiscal_year, "Q", quarter, fiscal_year_end_month)
        if abs((parsed - end).days) <= 20:
            return f"Q{quarter}{fiscal_year}"
    return None


def _fiscal_year_label_for_date(value, *, fiscal_year_end_month: int | None) -> str | None:
    parsed = _iso_date(value)
    if parsed is None:
        return None
    fye_month = fiscal_year_end_month or 12
    fiscal_year = parsed.year if parsed.month <= fye_month else parsed.year + 1
    end = _fiscal_period_end(fiscal_year, "FY", 4, fiscal_year_end_month)
    if abs((parsed - end).days) <= 20:
        return f"FY{fiscal_year}"
    return None


def _supersede_expired_with_actuals(
    flattened: list[dict],
    analysis: dict | None,
    *,
    fiscal_year_end_month: int | None,
    cutoff: date | None,
) -> None:
    """Mark ended guidance superseded when compatible actuals are available.

    Uses parsed earnings-release preliminary quarter/full-year actuals (revenue, operating income,
    net income and diluted share count). Only matching metric/period/basis/unit observations are
    compared; otherwise the commitment remains pending and expiry is recorded explicitly.
    """
    financial_package = (analysis or {}).get("financial_package") if isinstance(analysis, dict) else None
    if not isinstance(financial_package, dict):
        return
    quality = financial_package.get("financial_data_quality") or {}
    prelim = quality.get("earnings_release_preliminary") or {}
    latest_quarter = prelim.get("latest_quarter") or {}
    ttm = prelim.get("ttm") or {}
    quarter_label = _quarter_label_for_date(latest_quarter.get("date"), fiscal_year_end_month=fiscal_year_end_month)
    annual_label = _fiscal_year_label_for_date(ttm.get("period_end"), fiscal_year_end_month=fiscal_year_end_month)
    metric_map = {
        "revenue": "revenue_m",
        "operating_income": "operating_income_m",
        "net_income": "net_income_m",
        "diluted_share_count": "diluted_shares_m",
    }
    actuals_by_period: dict[str, dict[str, tuple[float, str]]] = {}
    for period, source, source_name in (
        (quarter_label, latest_quarter, "latest_earnings_release_quarter"),
        (annual_label, ttm, "latest_earnings_release_full_year"),
    ):
        if not period:
            continue
        values: dict[str, tuple[float, str]] = {}
        for metric, field in metric_map.items():
            raw = source.get(field)
            if isinstance(raw, (int, float)):
                values[metric] = (float(raw), source_name)
        if values:
            actuals_by_period[period] = values

    for item in flattened:
        if item.get("change_type") not in {None, "level", "growth_reported"}:
            continue
        period = item.get("period")
        parsed_period = _parse_period(period)
        if parsed_period is not None and cutoff is not None:
            kind, year, quarter = parsed_period
            item["period_ended"] = _fiscal_period_end(year, kind, quarter, fiscal_year_end_month) <= cutoff
        actual_row = actuals_by_period.get(period, {})
        metric = item.get("metric")
        if metric not in actual_row:
            if item.get("period_ended") and item.get("status") == "pending":
                item["superseded_reason"] = item.get("superseded_reason") or "period_ended_no_compatible_actual"
            continue
        actual_value, source = actual_row[metric]
        low, high = item.get("low"), item.get("high")
        basis_ok = normalise_accounting_basis(item.get("accounting_basis")) in {None, "reported"}
        unit_ok = str(item.get("unit") or "").lower() in {"m", "million", "millions", "usd_m", ""} or metric == "diluted_share_count"
        if not (basis_ok and unit_ok):
            item["superseded_reason"] = "period_ended_actual_incompatible_basis_or_unit"
            continue
        if low is not None and high is not None:
            from ..redflags.ledger import _outcome  # pylint: disable=import-outside-toplevel

            achieved, outcome, within = _outcome(actual_value, low, high, metric)
            hit = within
            item["benchmark_outcome"] = outcome
            item["within_range"] = within
            item["achieved"] = achieved
        elif item.get("midpoint") is not None:
            mid = float(item["midpoint"])
            hit = abs(actual_value - mid) <= max(abs(mid) * 0.01, 1e-6)
            achieved = hit
        else:
            hit = None
            achieved = None
        if hit is not None and item.get("status") not in {"met", "missed"}:
            item["status"] = "met" if hit or (achieved and item.get("directional")) else "missed"
        item["actual"] = actual_value
        item["actual_period"] = period
        item["actual_source"] = source
        item["superseded_by_actual"] = True
        item["superseded_reason"] = "period_ended_and_compatible_actual_available"


def _nearest_forward_by_metric(commitments: list[dict], *, as_of: str, fiscal_year_end_month: int | None = None) -> dict:
    """Return the nearest still-forward, non-abandoned commitment per metric.

    One-sided commitments (``bound`` is ``min``/``max``) are kept: their unstated side is ``None``
    rather than a fabricated number, so a directional target can still anchor a floor/ceiling.
    """
    cutoff = _iso_date(as_of)
    selected: dict[str, tuple[tuple[int, int], dict]] = {}
    for commitment in commitments:
        if commitment.get("abandoned") or not _is_comparable_target(commitment):
            continue
        low, high = commitment.get("low"), commitment.get("high")
        if low is None and high is None:
            continue
        period = commitment.get("period")
        ordinal = _period_ordinal(period)
        if ordinal is None:
            continue
        if not _period_is_forward(period, cutoff=cutoff, fiscal_year_end_month=fiscal_year_end_month):
            continue
        metric = commitment.get("metric")
        # Segment-scoped guidance for the same metric must not collide in by_metric.
        segment = commitment.get("segment")
        metric = f"{metric}#{segment}" if segment else metric
        if metric not in selected or ordinal < selected[metric][0]:
            selected[metric] = (ordinal, commitment)
    return {
        metric: {
            "segment": commitment.get("segment"),
            "commitment_id": commitment.get("commitment_id"),
            "period": commitment.get("period"),
            "next_period_low": commitment.get("low"),
            "next_period_high": commitment.get("high"),
            "midpoint": commitment.get("midpoint"),
            "unit": commitment.get("unit"),
            "change_type": commitment.get("change_type"),
            "currency": commitment.get("currency"),
            "published": commitment.get("published"),
            "bound": commitment.get("bound"),
            "directional": bool(commitment.get("directional") or commitment.get("bound")),
            "evidence_ids": list(commitment.get("source_evidence_ids") or []),
        }
        for metric, (_ordinal, commitment) in sorted(selected.items())
    }


# --- guidance vs forecast comparison --------------------------------------------------------


def compare_guidance_to_forecast(
    guidance: dict,
    forecast_assumptions: dict | list,
    *,
    horizon: int,
    forecast_currency: str | None = None,
    start_year: int | None = None,
    fiscal_year_end_month: int | None = None,
    rate_tolerance: float = DEFAULT_RATE_TOLERANCE,
) -> dict:
    """Compare forward guidance commitments with the internal modeled assumption path.

    ``forecast_assumptions`` may be a list of validated assumption rows (``{"metric", "values",
    "mechanism", ...}``), a ``{metric: [values]}`` mapping, or a forecast dict containing
    ``assumptions`` and optionally ``rows`` (forecast line rows with ``revenue``/``capex``). Model
    year 1 is aligned with ``start_year`` when supplied, else with the first fiscal year after the
    analysis' latest historical period end, else with the earliest forward guidance period.

    ``fiscal_year_end_month`` supplies the issuer's fiscal year-end month when known; it is used to
    place annual guidance relative to the as-of cutoff. When omitted, annual periods are aligned by
    fiscal year label (year index) and each compared row carries the ``fiscal_calendar_assumed``
    limitation instead of silently mapping every fiscal year to 31 December.

    Classification per metric/period:

    * ``agree`` — model inside the guidance range, or outside it within comparison tolerance /
      below the materiality threshold (``max(tolerance, 25% of the guidance range width)``).
    * ``differ`` — model materially outside the range. The row carries the numeric departure and
      either the model's own ``mechanism`` (``resolution="model_justification_recorded"``) or
      ``requires_adversarial_review=True``. Guidance is surfaced, never silently accepted.
    * ``incomparable`` — unknown currency for absolute-currency guidance (``currency_unknown``),
      currency mismatch, accounting-basis mismatch (non-GAAP guidance vs the reported model),
      FX-neutral/constant-currency guidance vs a reported-currency forecast, quarterly guidance vs
      annual model assumptions, period outside the modeled horizon, abandoned guidance, or no
      comparable model value. Rate metrics (growth, margin, tax rate) are currency-agnostic;
      absolute-currency metrics (revenue, FCF, EPS, capex) require both currencies known and equal.

    Returns ``{"rows", "summary", "comparability", "limitations", "basis"}``; the
    ``comparability`` grouping has the same ``agree``/``differ``/``incomparable`` shape as the
    block on :func:`build_structured_guidance` output, so callers may attach it without
    re-shaping.
    """
    assumption_rows, forecast_rows = _split_forecast_inputs(forecast_assumptions)
    assumptions_by_metric = {row.get("metric"): row for row in assumption_rows if row.get("metric")}
    commitments = [item for item in guidance.get("commitments") or [] if isinstance(item, dict)]
    cutoff = _iso_date((guidance.get("provenance") or {}).get("as_of"))
    forward = _forward_commitments(commitments, cutoff=cutoff, fiscal_year_end_month=fiscal_year_end_month)
    base_year = start_year or (guidance.get("provenance") or {}).get("forecast_start_year") or _earliest_forward_year(forward)

    rows = []
    for commitment in forward:
        rows.append(
            _compare_commitment(
                commitment,
                horizon=horizon,
                base_year=base_year,
                forecast_currency=forecast_currency,
                guidance_currency=(guidance.get("provenance") or {}).get("currency"),
                fiscal_year_end_month=fiscal_year_end_month,
                assumptions_by_metric=assumptions_by_metric,
                forecast_rows=forecast_rows,
                rate_tolerance=rate_tolerance,
            )
        )

    summary = {
        "agree": sum(1 for row in rows if row["status"] == "agree"),
        "differ": sum(1 for row in rows if row["status"] == "differ"),
        "incomparable": sum(1 for row in rows if row["status"] == "incomparable"),
        "total": len(rows),
        "material_differences": sum(1 for row in rows if row["status"] == "differ" and row["material"]),
        "unresolved_differences": sum(1 for row in rows if row["requires_adversarial_review"]),
        "horizon_years": int(horizon),
    }
    limitations = []
    if not commitments:
        limitations.append("no structured guidance commitments are available; there is nothing to compare with the forecast")
    elif not forward:
        limitations.append("no forward-period guidance remains after the as-of cutoff; historical guidance is excluded from model comparison")
    basis_mismatches = sum(1 for row in rows if str(row.get("reason") or "").startswith(("accounting_basis_mismatch", "fx_basis_mismatch")))
    if basis_mismatches:
        limitations.append(f"{basis_mismatches} guidance commitment(s) use a non-reported accounting or FX basis and were surfaced as incomparable rather than compared with the reported model")
    if summary["incomparable"] - basis_mismatches:
        limitations.append(f"{summary['incomparable'] - basis_mismatches} guidance commitment(s) could not be compared (period, currency, unsupported metric or missing model value)")
    if summary["differ"]:
        limitations.append(f"{summary['differ']} material guidance-vs-model difference(s) surfaced; each requires an explicit departure mechanism or adversarial review")
    return {
        "rows": rows,
        "summary": summary,
        "comparability": {
            "agree": [row for row in rows if row["status"] == "agree"],
            "differ": [row for row in rows if row["status"] == "differ"],
            "incomparable": [row for row in rows if row["status"] == "incomparable"],
        },
        "limitations": limitations,
        "basis": "Each forward guidance commitment is compared with the internal modeled assumption path for the matching forecast year; departures beyond the range plus materiality tolerance are surfaced as differ and require a recorded mechanism or adversarial review. Guidance never overrides the model.",
    }


def _split_forecast_inputs(forecast_assumptions: dict | list) -> tuple[list[dict], list[dict]]:
    if isinstance(forecast_assumptions, dict):
        assumptions = forecast_assumptions.get("assumptions")
        forecast_rows = forecast_assumptions.get("rows")
        if not isinstance(forecast_rows, list) and isinstance(forecast_assumptions.get("base_forecast"), dict):
            forecast_rows = forecast_assumptions["base_forecast"].get("rows")
        rows = forecast_rows if isinstance(forecast_rows, list) else []
        if isinstance(assumptions, list):
            return [row for row in assumptions if isinstance(row, dict)], rows
        return (
            [{"metric": metric, "values": values} for metric, values in forecast_assumptions.items() if metric not in {"rows", "assumptions"}],
            rows,
        )
    if isinstance(forecast_assumptions, list):
        if any(isinstance(row, dict) and row.get("metric") for row in forecast_assumptions):
            return [row for row in forecast_assumptions if isinstance(row, dict)], []
        return [], [row for row in forecast_assumptions if isinstance(row, dict)]
    return [], []


def _forward_commitments(commitments: list[dict], *, cutoff: date | None, fiscal_year_end_month: int | None = None) -> list[dict]:
    forward = [commitment for commitment in commitments if _is_observation(commitment) and _period_is_forward(commitment.get("period"), cutoff=cutoff, fiscal_year_end_month=fiscal_year_end_month)]
    forward.sort(key=lambda item: (_period_ordinal(item.get("period")) or (9999, 9), str(item.get("metric") or "")))
    return forward


def _earliest_forward_year(forward: list[dict]) -> int | None:
    years = [parsed[1] for item in forward if (parsed := _parse_period(item.get("period"))) is not None]
    return min(years) if years else None


def _compare_commitment(  # pylint: disable=too-many-arguments
    commitment: dict,
    *,
    horizon: int,
    base_year: int | None,
    forecast_currency: str | None,
    guidance_currency: str | None,
    fiscal_year_end_month: int | None,
    assumptions_by_metric: dict,
    forecast_rows: list[dict],
    rate_tolerance: float,
) -> dict:
    metric = commitment.get("metric")
    period = commitment.get("period")
    row = _comparison_row(commitment)
    if commitment.get("abandoned"):
        return _incomparable(row, "guidance was withdrawn/abandoned and cannot be compared with the forecast")
    if str(commitment.get("basis") or "").strip().lower() in {"fx_neutral", "constant_currency"}:
        return _incomparable(row, "fx_basis_mismatch: FX-neutral/constant-currency guidance cannot be compared with a reported-currency forecast")
    currency = commitment.get("currency") or guidance_currency
    if metric not in _RATE_METRICS:
        if not currency or not forecast_currency:
            return _incomparable(row, "currency_unknown: absolute-currency guidance requires both guidance and forecast currency")
        if str(currency).upper() != str(forecast_currency).upper():
            return _incomparable(row, f"currency mismatch: guidance is in {currency} while the model is in {forecast_currency}")
    parsed = _parse_period(period)
    if parsed is None:
        return _incomparable(row, "guidance period could not be parsed into an annual/quarterly period")
    kind, fiscal_year, _quarter = parsed
    if kind == "Q":
        return _incomparable(row, "quarterly guidance period cannot be compared with annual model assumptions")
    if base_year is None:
        return _incomparable(row, "no forecast start year is available to align the guidance period with a model year")
    year_index = fiscal_year - int(base_year) + 1
    if year_index < 1:
        return _incomparable(row, f"guidance period {period} precedes forecast year 1")
    if year_index > int(horizon):
        return _incomparable(row, f"guidance period {period} falls after the {horizon}-year forecast horizon")
    if fiscal_year_end_month is None:
        row["limitations"] = ["fiscal_calendar_assumed"]

    model_metric = _GUIDANCE_TO_MODEL_METRIC.get(metric)
    model_value, model_row = _model_value(metric, year_index - 1, assumptions_by_metric, forecast_rows)
    model_basis = (model_row or {}).get("accounting_basis") or "reported"
    basis_ok, basis_reason = accounting_basis_compatible(commitment.get("accounting_basis"), model_basis)
    if not basis_ok:
        return _incomparable(row, basis_reason or "accounting_basis_mismatch", model_metric=model_metric, year_index=year_index)
    if model_metric is None or model_value is None:
        target = model_metric or metric
        return _incomparable(row, f"the forecast provides no comparable {target} value for model year {year_index}", model_metric=model_metric, year_index=year_index)

    low, high = commitment.get("low"), commitment.get("high")
    bound = commitment.get("bound")
    midpoint = commitment.get("midpoint")
    if low is None and high is None:
        return _incomparable(row, "guidance value is unavailable", model_metric=model_metric, year_index=year_index)
    tolerance = _tolerance(commitment.get("unit"), midpoint, metric, rate_tolerance)
    if bound == "min" and low is not None and high is None:
        status, deviation, material, explanation = _classify_one_sided(float(model_value), float(low), "min", tolerance)
    elif bound == "max" and low is None and high is not None:
        status, deviation, material, explanation = _classify_one_sided(float(model_value), float(high), "max", tolerance)
    elif low is not None and high is not None:
        status, deviation, material, explanation = _classify_deviation(float(model_value), float(low), float(high), tolerance)
    else:
        return _incomparable(row, "guidance range endpoints are unavailable", model_metric=model_metric, year_index=year_index)
    mechanism = str((model_row or {}).get("mechanism") or (model_row or {}).get("economic_mechanism") or "").strip() or None
    requires_review = status == "differ" and mechanism is None
    row.update(
        {
            "model_metric": model_metric,
            "forecast_year": year_index,
            "model_value": float(model_value),
            "status": status,
            "material": material,
            "deviation": round(deviation, 6) if deviation is not None else None,
            "reason": _deviation_reason(explanation, status, model_metric, model_value, low, high, period),
            "model_mechanism": mechanism,
            "requires_adversarial_review": requires_review,
            "resolution": ("flagged_for_adversarial_review" if requires_review else "model_justification_recorded") if status == "differ" else None,
        }
    )
    return row


def _comparison_row(commitment: dict) -> dict:
    return {
        "commitment_id": commitment.get("commitment_id"),
        "metric": commitment.get("metric"),
        "period": commitment.get("period"),
        "model_metric": _GUIDANCE_TO_MODEL_METRIC.get(commitment.get("metric")),
        "forecast_year": None,
        "model_value": None,
        "guidance_low": commitment.get("low"),
        "guidance_high": commitment.get("high"),
        "guidance_midpoint": commitment.get("midpoint"),
        "unit": commitment.get("unit"),
        "currency": commitment.get("currency"),
        "basis": commitment.get("basis"),
        "accounting_basis": commitment.get("accounting_basis"),
        "bound": commitment.get("bound"),
        "status": "incomparable",
        "material": False,
        "deviation": None,
        "reason": None,
        "model_mechanism": None,
        "requires_adversarial_review": False,
        "resolution": None,
        "limitations": [],
        "evidence_ids": list(commitment.get("source_evidence_ids") or []),
    }


def _incomparable(row: dict, reason: str, *, model_metric: str | None = None, year_index: int | None = None) -> dict:
    row.update(
        {
            "status": "incomparable",
            "reason": reason,
            "model_metric": model_metric or row.get("model_metric"),
            "forecast_year": year_index,
        }
    )
    return row


def _model_value(metric: str, index: int, assumptions_by_metric: dict, forecast_rows: list[dict]) -> tuple[float | None, dict | None]:
    """Return the modeled value for a guidance metric and its source assumption row."""
    model_metric = _GUIDANCE_TO_MODEL_METRIC.get(metric)
    line = forecast_rows[index] if 0 <= index < len(forecast_rows) and isinstance(forecast_rows[index], dict) else {}

    if metric == "capex":
        direct = _path_value(assumptions_by_metric.get("capex"), index)
        if direct is not None:
            return direct, assumptions_by_metric.get("capex")
        if line.get("capex") is not None:
            return float(line["capex"]), None
        revenue = line.get("revenue")
        ratio = _path_value(assumptions_by_metric.get("capex_pct_revenue"), index)
        if revenue is not None and ratio is not None:
            return float(revenue) * ratio, assumptions_by_metric.get("capex_pct_revenue")
        return None, None
    if metric == "revenue":
        direct = _path_value(assumptions_by_metric.get("revenue_level"), index)
        if direct is not None:
            return direct, assumptions_by_metric.get("revenue_level")
        if line.get("revenue") is not None:
            return float(line["revenue"]), None
        return None, None
    if model_metric in {"fcf", "eps"}:
        if line.get(model_metric) is not None:
            return float(line[model_metric]), None
        return None, None
    assumption_row = assumptions_by_metric.get(model_metric) if model_metric else None
    value = _path_value(assumption_row, index)
    if value is not None:
        return value, assumption_row
    if line.get(model_metric) is not None:
        return float(line[model_metric]), None
    return None, None


def _path_value(row: dict | None, index: int) -> float | None:
    values = (row or {}).get("values")
    if not isinstance(values, list) or index < 0 or index >= len(values):
        return None
    value = values[index]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _tolerance(unit: str | None, midpoint, metric: str | None, rate_tolerance: float) -> float:
    if unit == "pct" or (unit is None and metric in _PCT_METRICS):
        return float(rate_tolerance)
    base = abs(float(midpoint)) if midpoint is not None else 1.0
    return DEFAULT_ABSOLUTE_TOLERANCE_FRACTION * max(base, 1.0)


def _classify_deviation(model_value: float, low: float, high: float, tolerance: float) -> tuple[str, float | None, bool, str]:
    if low <= model_value <= high:
        return "agree", 0.0, False, "model value is inside the guidance range"
    deviation = (low - model_value) if model_value < low else (model_value - high)
    materiality = max(tolerance, MATERIAL_RANGE_FRACTION * max(0.0, high - low))
    if deviation <= tolerance:
        return "agree", deviation, False, "model value is outside the guidance range but within comparison tolerance"
    if deviation <= materiality:
        return "agree", deviation, False, "model value is outside the guidance range but below the materiality threshold"
    return "differ", deviation, True, "model value is outside the guidance range beyond the materiality threshold"


def _classify_one_sided(model_value: float, threshold: float, bound: str, tolerance: float) -> tuple[str, float | None, bool, str]:
    """Classify a model value against an explicit ``min``/``max`` guidance bound."""
    satisfied = model_value >= threshold if bound == "min" else model_value <= threshold
    if satisfied:
        return "agree", 0.0, False, f"model value satisfies the one-sided {bound} guidance bound"
    deviation = (threshold - model_value) if bound == "min" else (model_value - threshold)
    if deviation <= tolerance:
        return "agree", deviation, False, f"model value is outside the one-sided {bound} guidance bound but within comparison tolerance"
    return "differ", deviation, True, f"model value is outside the one-sided {bound} guidance bound beyond the comparison tolerance"


def _deviation_reason(explanation: str, status: str, model_metric: str, model_value, low, high, period: str) -> str:
    if status != "differ":
        return explanation
    if high is None and low is not None:
        guidance_text = f"one-sided minimum guidance >= {float(low):.6g}"
        direction = "below" if float(model_value) < float(low) else "above"
    elif low is None and high is not None:
        guidance_text = f"one-sided maximum guidance <= {float(high):.6g}"
        direction = "above" if float(model_value) > float(high) else "below"
    else:
        guidance_text = f"management guidance [{float(low):.6g}, {float(high):.6g}]"
        direction = "below" if float(model_value) < float(low) else "above"
    return (
        f"modeled {model_metric} ({float(model_value):.6g}) is {direction} {guidance_text} for {period}: {explanation}; "
        "an explicit departure mechanism is required or the difference must go to adversarial review"
    )


# --- forecast anchors and management quality -----------------------------------------------


def guidance_assumption_hints(guidance: dict, *, credibility_min: float = 0.5) -> dict:
    """Return bounded, evidence-cited forecast anchor suggestions from forward guidance.

    Hints are ranges (never point estimates) and only produced when the ledger-derived
    ``credibility`` reaches ``credibility_min``. Low or unavailable credibility yields an empty
    hint set with an explicit note, so unproven guidance is never injected as an anchor.
    """
    credibility = guidance.get("credibility")
    base = {
        "available": False,
        "credibility": credibility,
        "credibility_min": float(credibility_min),
        "hints": {},
        "note": None,
    }
    if not guidance.get("available") or not guidance.get("by_metric"):
        base["note"] = "no forward quantitative management guidance is available to anchor the forecast"
        return base
    if credibility is None:
        base["note"] = f"guidance credibility is unavailable (fewer than {MIN_EVALUATED_FOR_CREDIBILITY} evaluated commitments); guidance is not used as a forecast anchor"
        return base
    if float(credibility) < float(credibility_min):
        base["note"] = f"guidance credibility {float(credibility):.4f} is below the anchor threshold {float(credibility_min):.4f}; guidance is context only, not an anchor"
        return base

    hints = {}
    for metric, row in sorted((guidance.get("by_metric") or {}).items()):
        if not _is_comparable_target({"metric": metric, "change_type": row.get("change_type")}):
            continue
        low, high = row.get("next_period_low"), row.get("next_period_high")
        if low is None and high is None:
            continue
        bound = row.get("bound")
        directional = bool(row.get("directional") or bound)
        direct = metric in _DIRECT_ANCHOR_METRICS and row.get("unit") == "pct"
        if direct and directional and bound == "min":
            usage_note = "one-sided minimum guidance: anchor only the floor; do not infer an upper bound"
        elif direct and directional and bound == "max":
            usage_note = "one-sided maximum guidance: anchor only the ceiling; do not infer a lower bound"
        elif direct:
            usage_note = "anchor the modeled range to this management guidance range; do not treat the midpoint as a point forecast"
        else:
            usage_note = "guidance context only: the model exposes no directly comparable assumption metric without additional conversion inputs"
        hints[metric] = {
            "forecast_metric": _GUIDANCE_TO_MODEL_METRIC.get(metric),
            "low": low,
            "high": high,
            "midpoint": row.get("midpoint"),
            "unit": row.get("unit"),
            "period": row.get("period"),
            "currency": row.get("currency"),
            "bound": bound,
            "directional": directional,
            "credibility": credibility,
            "evidence_ids": list(row.get("evidence_ids") or []),
            "usable_as_model_anchor": direct,
            "usage_note": usage_note,
        }
    base["available"] = bool(hints)
    base["hints"] = hints
    base["note"] = "guidance credibility clears the anchor threshold; use bounded ranges and cite the guidance evidence ids" if hints else "forward guidance has no usable numeric range"
    return base


def management_quality_from_ledger(guidance: dict) -> dict:
    """Rate management execution quality from the realised guidance track record.

    Deterministic classification, only when at least ``MIN_EVALUATED_FOR_QUALITY`` commitments
    have a like-for-like actual: ``high`` at hit rate >= 0.75, ``medium`` at >= 0.5, ``low``
    below 0.5, ``unknown`` otherwise. Below the minimum the basis distinguishes absent guidance
    evidence (``unavailable``) from an observed but too-short track record. Misses are listed with
    actuals so external shocks are distinguishable from execution failures; the hit rate itself
    remains the rating basis.
    """
    accuracy = guidance.get("historical_accuracy") or {}
    evaluated = int(accuracy.get("evaluated") or 0)
    hits = int(accuracy.get("hits") or 0)
    hit_rate = accuracy.get("hit_rate")
    commitments = [item for item in guidance.get("commitments") or [] if isinstance(item, dict)]
    misses_detail = [
        {
            "metric": item.get("metric"),
            "period": item.get("period"),
            "guidance_low": item.get("low"),
            "guidance_high": item.get("high"),
            "actual": item.get("actual"),
            "external_shock": bool(item.get("external_shock")),
            "execution_failure": bool(item.get("actual") is not None and not item.get("external_shock")),
            "evidence_ids": list(item.get("source_evidence_ids") or []),
        }
        for item in commitments
        if item.get("status") == "missed"
    ]
    track_record = {
        "hit_rate": hit_rate,
        "evaluated": evaluated,
        "hits": hits,
        "misses": int(accuracy.get("misses") or 0),
        "directionally_correct": accuracy.get("directionally_correct"),
        "directional_accuracy": accuracy.get("directional_accuracy"),
        "optimism_rate": accuracy.get("optimism_rate"),
        "evidence_available": bool(commitments),
        "misses_detail": misses_detail,
    }
    if evaluated < MIN_EVALUATED_FOR_QUALITY or hit_rate is None:
        if not commitments:
            basis = "unknown: no quantitative management guidance evidence is available at the cutoff; execution quality cannot be observed from absent evidence (this is not a negative assessment)"
        else:
            basis = f"unknown: fewer than {MIN_EVALUATED_FOR_QUALITY} commitments have a like-for-like realised actual; management execution quality is not inferred from too little evidence"
        return {
            "guidance_track_record": track_record,
            "management_quality": "unknown",
            "basis": basis,
        }
    rate = float(hit_rate)
    if rate >= QUALITY_HIGH_HIT_RATE:
        quality = "high"
    elif rate >= QUALITY_MEDIUM_HIT_RATE:
        quality = "medium"
    else:
        quality = "low"
    return {
        "guidance_track_record": track_record,
        "management_quality": quality,
        "basis": f"{quality}: ledger hit rate {rate:.4f} across {evaluated} evaluated commitment(s) (high >= {QUALITY_HIGH_HIT_RATE}, medium >= {QUALITY_MEDIUM_HIT_RATE}, low below); external-shock misses remain in the hit rate but are flagged in misses_detail",
    }


def summary_for_research(guidance: dict, *, comparison: dict | None = None) -> dict:
    """Build the structured ``management_guidance_and_accuracy`` research/report block.

    ``comparison`` is the output of :func:`compare_guidance_to_forecast` (or may be attached to
    ``guidance["comparison"]`` by the caller). Prose fields are plain strings; structured data
    stays in lists/dicts so reports can render it without dumping raw blobs.
    """
    comparison = comparison or guidance.get("comparison") or {}
    quality = management_quality_from_ledger(guidance)
    commitments = [item for item in guidance.get("commitments") or [] if isinstance(item, dict)]
    evidence_ids = sorted({evidence_id for item in commitments for evidence_id in item.get("source_evidence_ids") or []})
    forward = guidance.get("by_metric") or {}
    limitations = [str(item) for item in guidance.get("limitations") or [] if item]
    return {
        "available": bool(guidance.get("available")),
        "guidance_evidence_count": len(evidence_ids),
        "guidance_evidence_ids": evidence_ids[:12],
        "structured_commitment_count": len(commitments),
        "structured_commitments": commitments,
        "forward_guidance": [{"metric": metric, **row} for metric, row in sorted(forward.items())],
        "historical_accuracy": guidance.get("historical_accuracy") or {},
        "credibility": guidance.get("credibility"),
        "management_quality": quality["management_quality"],
        "management_quality_basis": quality["basis"],
        "management_track_record": quality["guidance_track_record"],
        "comparison_summary": (comparison.get("summary") if comparison else None),
        "comparison_rows": list(comparison.get("rows") or []) if comparison else [],
        "limitations": limitations,
        "limitation": "; ".join(limitations) if limitations else None,
        "basis": "Deterministic structured extraction of quantitative management guidance from disclosures, evaluated against realised actuals (promise ledger) and, when supplied, the internal forecast (agree/differ/incomparable). Guidance is a cross-check and anchor candidate, not a substitute for independent modelling.",
    }


# --- helpers --------------------------------------------------------------------------------


def _effective_currency(analysis: dict, explicit: str | None, commitments: list[dict]) -> str | None:
    for commitment in commitments:
        if commitment.get("currency"):
            return str(commitment["currency"])
    if explicit:
        return str(explicit)
    return _currency_from_analysis(analysis)


def _currency_from_analysis(analysis: dict) -> str | None:
    package = analysis.get("financial_package") if isinstance(analysis.get("financial_package"), dict) else {}
    inputs = package.get("company_inputs") if isinstance(package.get("company_inputs"), dict) else {}
    currency = inputs.get("reporting_currency") or inputs.get("currency")
    if currency:
        return str(currency)
    identity = analysis.get("identity") if isinstance(analysis.get("identity"), dict) else {}
    return str(identity["reporting_currency"]) if identity.get("reporting_currency") else None


def _history_latest_period_end(analysis: dict) -> str | None:
    package = analysis.get("financial_package") if isinstance(analysis.get("financial_package"), dict) else {}
    inputs = package.get("company_inputs") if isinstance(package.get("company_inputs"), dict) else analysis
    history = inputs.get("history") if isinstance(inputs.get("history"), list) else []
    period_ends = [str(row.get("period_end")) for row in history if isinstance(row, dict) and row.get("period_end")]
    return max(period_ends) if period_ends else None


def _midpoint(low, high) -> float | None:
    if low is None or high is None:
        return None
    return (float(low) + float(high)) / 2.0


def _iso_date(value) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _parse_period(period) -> tuple[str, int, int | None] | None:
    """Parse ``FY2027``/``Q32027`` into ``(kind, fiscal_year, quarter)`` without inventing a date."""
    if not period:
        return None
    text = str(period)
    annual = re.fullmatch(r"FY(\d{4})", text)
    if annual:
        return "FY", int(annual.group(1)), None
    quarter = re.fullmatch(r"Q([1-4])(\d{4})", text)
    if quarter:
        return "Q", int(quarter.group(2)), int(quarter.group(1))
    return None


def _period_ordinal(period) -> tuple[int, int] | None:
    """Deterministic ``(fiscal_year, slot)`` ordering; annual slots follow the year's quarters."""
    parsed = _parse_period(period)
    if parsed is None:
        return None
    kind, year, quarter = parsed
    return year, (quarter if kind == "Q" else 5)


def _period_is_forward(period, *, cutoff: date | None, fiscal_year_end_month: int | None) -> bool:
    """Whether a period may be current/forward at the cutoff.

    Annual periods use the issuer's fiscal year-end month when known; otherwise they are compared at
    year level (which the caller flags as ``fiscal_calendar_assumed``). Quarter periods are only used
    for surfacing (they are incomparable to annual model assumptions).
    """
    parsed = _parse_period(period)
    if parsed is None or cutoff is None:
        return True
    kind, year, quarter = parsed
    if fiscal_year_end_month is not None:
        return _fiscal_period_end(year, kind, quarter if kind == "Q" else 4, fiscal_year_end_month) > cutoff
    if kind == "FY":
        return year >= cutoff.year
    return _month_end(year, quarter * 3) > cutoff


def _month_end(year: int, month: int) -> date:
    return date(year, month, monthrange(year, month)[1])


def _dedupe(items: list[str]) -> list[str]:
    return list(dict.fromkeys(item for item in items if item))


__all__ = [
    "acquire_guidance_evidence",
    "build_structured_guidance",
    "compare_guidance_to_forecast",
    "guidance_assumption_hints",
    "management_quality_from_ledger",
    "summary_for_research",
]
