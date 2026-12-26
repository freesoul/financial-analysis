"""Milestone 7.5.3.2 — mathematical and metamorphic forecast-integrity tests."""

from __future__ import annotations

import copy
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from invest.analysis.independent_forecast import (  # noqa: E402  # pylint: disable=wrong-import-position
    _damped_growth_path,
    _factor_eligible_for_independent_forecast,
    _factor_forecast_path,
    _factor_record,
    _series_freshness,
    compute_independent_operating_forecast,
    reconcile_independent_with_guidance,
)
from invest.analysis.operating_intelligence import (  # noqa: E402  # pylint: disable=wrong-import-position
    build_operating_intelligence,
    independent_forecast_as_driver,
    select_final_forecast_driver,
)

QUARTERS = [
    "2023-12-31",
    "2024-03-31",
    "2024-06-30",
    "2024-09-30",
    "2024-12-31",
    "2025-03-31",
    "2025-06-30",
    "2025-09-30",
    "2025-12-31",
    "2026-03-31",
    "2026-06-30",
    "2026-09-30",
]


def _publish(period: str, kind: str) -> str:
    year, month, day = (int(part) for part in period.split("-"))
    days = 45 if kind == "quarter" else 75
    return (date(year, month, day) + timedelta(days=days)).isoformat()


def _series(metric: str, definition: str, kind: str, unit: str, pairs: list[tuple[str, float]], *, accounting_basis: str = "reported") -> dict:
    observations = [
        {
            "period_end": period,
            "period_kind": kind,
            "value": float(value),
            "available_at": _publish(period, kind),
            "published_at": _publish(period, kind),
            "evidence_id": f"EV_{metric}_{period}",
        }
        for period, value in pairs
    ]
    return {
        "canonical_metric": metric,
        "definition": definition,
        "period_kind": kind,
        "unit": unit,
        "currency": "USD",
        "accounting_basis": accounting_basis,
        "observation_count": len(observations),
        "observations": observations,
        "periods": [row["period_end"] for row in observations],
        "values": [row["value"] for row in observations],
        "comparable": len(observations) >= 2,
        "evidence_ids": [row["evidence_id"] for row in observations],
    }


def _document(revenue: float, *, operating_income: float | None = None, base_period: str = "2026-09-30", as_of: str = "2026-12-20", currency: str = "USD") -> dict:
    margin_income = operating_income if operating_income is not None else revenue * 0.20
    return {
        "ticker": "TEST",
        "identity": {"ticker": "TEST", "cik": "0000000001", "reporting_currency": currency},
        "as_of": as_of + "T23:59:59+00:00",
        "financial_package": {
            "reporting_currency": currency,
            "company_inputs": {
                "actuals": {"revenue": revenue, "operating_income": margin_income},
                "history": [{"period_end": base_period, "metrics": {"revenue": revenue, "operating_income": margin_income}}],
            },
            "financial_data_quality": {"anchor_basis": "latest_actual"},
        },
        "profile": {"actuals": {"revenue": revenue, "operating_income": margin_income}},
    }


def _history(series: list[dict], *, conflicts: list[dict] | None = None) -> dict:
    return {
        "available": True,
        "series": series,
        "observations": [row for item in series for row in item["observations"]],
        "conflicts": conflicts or [],
        "limitations": [],
    }


def _membership_case(member_growth: float = 0.04, arpu_growth: float = 0.02, *, include_arpu: bool = True, arpu_values: list[float] | None = None) -> tuple[dict, dict, list[str]]:
    periods = QUARTERS
    members = [100.0 * ((1.0 + member_growth) ** index) for index in range(len(periods))]
    arpu = arpu_values or [10.0 * ((1.0 + arpu_growth) ** index) for index in range(len(periods))]
    average_members = [members[0]] + [(members[index - 1] + members[index]) / 2.0 for index in range(1, len(periods))]
    revenue = [average_members[index] * arpu[index] for index in range(len(periods))]
    series = [
        _series("memberships", "Global Streaming Paid Memberships", "quarter", "millions", list(zip(periods, members, strict=False))),
        _series("subscription_revenue", "Subscription revenue", "quarter", "m", list(zip(periods, revenue, strict=False))),
        _series("revenue", "Total revenue", "quarter", "m", list(zip(periods, revenue, strict=False))),
    ]
    if include_arpu:
        series.append(_series("arpu", "Global average revenue per membership", "quarter", "currency_per_unit", list(zip(periods, arpu, strict=False))))
    document = _document(revenue[-1], base_period=periods[-1])
    return document, _history(series), periods


def _component_case(periods: list[str] | None = None, *, growth_scale: float = 1.0, overlap: float = 0.0) -> tuple[dict, dict]:
    periods = periods or QUARTERS
    subscription = [100.0 * ((1.08 * growth_scale) ** index) for index in range(len(periods))]
    product = [40.0 * ((1.03 * growth_scale) ** index) for index in range(len(periods))]
    revenue = [(subscription[index] + product[index]) * (1.0 - overlap) for index in range(len(periods))]
    series = [
        _series("subscription_revenue", "Subscription", "quarter", "m", list(zip(periods, subscription, strict=False))),
        _series("product_revenue", "Product", "quarter", "m", list(zip(periods, product, strict=False))),
        _series("revenue", "Total revenue", "quarter", "m", list(zip(periods, revenue, strict=False))),
    ]
    return _document(revenue[-1], base_period=periods[-1]), _history(series)


def _independent_reconciliation_document() -> dict:
    return {
        "available": True,
        "basis_kind": "component_revenue_trend",
        "forecast_classification": "independently_forecast_factor",
        "is_independent_operating_forecast": True,
        "effective_forecast_evidence_freshness": "current",
        "confidence": "high",
        "historical_sample_quality": "high",
        "scope_reliability": "high",
        "forecast_method_reliability": "high",
        "explained_share_history": 1.0,
        "base_year": 2026,
        "base_revenue": 1000.0,
        "currency": "USD",
        "forecast_years": [2027, 2028, 2029],
        "revenue_growth": [0.10, 0.08, 0.06],
        "operating_margin": [0.20, 0.21, 0.22],
        "margin_basis_kind": "reported_financial_margin_trend",
        "evidence_ids": ["EV_IND_1"],
    }


def _guidance(commitments: list[dict], *, credibility: float | None = 0.8, evaluated: int = 5, hit_rate: float = 0.8, history: list[dict] | None = None) -> dict:
    all_commitments = list(commitments) + list(history or [])
    return {
        "commitments": all_commitments,
        "credibility": credibility,
        "historical_accuracy": {
            "evaluated": evaluated,
            "hit_rate": hit_rate,
            "hits": round(hit_rate * evaluated),
        },
    }


def _revenue_commitment(period: str = "FY2027", midpoint: float = 1050.0, *, basis: str = "reported", accounting: str = "reported", change_type: str = "level") -> dict:
    return {
        "commitment_id": f"REV_{period}",
        "metric": "revenue",
        "period": period,
        "midpoint": midpoint,
        "low": midpoint - 10,
        "high": midpoint + 10,
        "unit": "m",
        "currency": "USD",
        "change_type": change_type,
        "basis": basis,
        "accounting_basis": accounting,
        "status": "pending",
        "published": "2026-12-01",
        "source_evidence_ids": ["EV_GUIDE_REV"],
        "source_excerpt": f"FY2027 revenue ${midpoint:.0f}m",
        "revisions": [],
    }


class ForecastMathematicalIntegrityTests(unittest.TestCase):  # pylint: disable=too-many-public-methods
    """Mathematical, freshness and reconciliation integrity tests for M7.5.3.2."""

    def test_membership_identity_reconciles_and_is_independently_forecast(self):
        document, history, periods = _membership_case(member_growth=0.04, arpu_growth=0.02)
        result = compute_independent_operating_forecast(document, history_data=history, horizon=4)
        self.assertTrue(result["available"])
        self.assertEqual(result["forecast_classification"], "independently_forecast_factor")
        self.assertTrue(result["is_independent_operating_forecast"])
        self.assertEqual(result["basis_kind"], "memberships_x_observed_arpu")
        self.assertEqual(result["effective_forecast_evidence_freshness"], "current")
        self.assertEqual(result["latest_joint_comparable_period"], periods[-1])
        self.assertAlmostEqual(result["explained_share_history"], 1.0, places=4)
        self.assertAlmostEqual(result["unexplained_residual_share"], 0.0, places=4)
        row = result["historical_reconciliation"]["rows"][-1]
        self.assertAlmostEqual(row["identity_revenue"], row["reported_perimeter_revenue"], places=6)
        self.assertAlmostEqual(row["residual"], 0.0, places=6)
        for factor in result["factor_freshness"]:
            self.assertEqual(factor["freshness_status"], "current")
            self.assertEqual(factor["joint_freshness_status"], "current")

    def test_higher_membership_growth_increases_forecast_at_fixed_arpu(self):
        baseline_doc, baseline_history, _ = _membership_case(member_growth=0.02, arpu_growth=0.03)
        higher_doc, higher_history, _ = _membership_case(member_growth=0.05, arpu_growth=0.03)
        baseline = compute_independent_operating_forecast(baseline_doc, history_data=baseline_history, horizon=3)
        higher = compute_independent_operating_forecast(higher_doc, history_data=higher_history, horizon=3)
        self.assertEqual(baseline["basis_kind"], "memberships_x_observed_arpu")
        self.assertEqual(higher["basis_kind"], "memberships_x_observed_arpu")
        self.assertGreater(higher["revenue_growth"][0], baseline["revenue_growth"][0])

    def test_higher_arpu_growth_increases_forecast_at_fixed_memberships(self):
        baseline_doc, baseline_history, _ = _membership_case(member_growth=0.02, arpu_growth=0.01)
        higher_doc, higher_history, _ = _membership_case(member_growth=0.02, arpu_growth=0.04)
        baseline = compute_independent_operating_forecast(baseline_doc, history_data=baseline_history, horizon=3)
        higher = compute_independent_operating_forecast(higher_doc, history_data=higher_history, horizon=3)
        self.assertGreater(higher["revenue_growth"][0], baseline["revenue_growth"][0])

    def test_derived_arpu_is_rejected_as_circular_and_classified_identity_reconstruction(self):
        document, history, _ = _membership_case(include_arpu=False)
        result = compute_independent_operating_forecast(document, history_data=history, horizon=4)
        self.assertTrue(result["available"])
        self.assertFalse(result["is_independent_operating_forecast"])
        self.assertEqual(result["forecast_classification"], "historical_revenue_trend")
        self.assertNotEqual(result["basis_kind"], "memberships_x_observed_arpu")
        rejected = result["rejected_forecast_candidates"]
        self.assertTrue(any(item["forecast_classification"] == "historical_identity_reconstruction" for item in rejected))
        self.assertTrue(any("derived ARPU" in item or "revenue / memberships" in item for item in result["identity_audit"]))
        self.assertEqual(result["confidence"], "low")

    def test_ambiguous_regional_arpu_scope_is_not_selected(self):
        document, history, periods = _membership_case(include_arpu=False)
        # Two distinct regional ARPU definitions lack geographic labels; both would pass a loose
        # identity tolerance, so the selector must refuse to guess rather than cherry-pick.
        members = [row["value"] for row in history["series"][0]["observations"]]
        average = [members[0]] + [(members[index - 1] + members[index]) / 2.0 for index in range(1, len(members))]
        revenue = [row["value"] for row in history["series"][1]["observations"]]
        arpu_full = [revenue[index] / average[index] for index in range(len(periods))]
        arpu_low = [value * 0.90 for value in arpu_full]
        history["series"].append(_series("arpu", "Regional average revenue per membership", "quarter", "currency_per_unit", list(zip(periods, arpu_full, strict=False))))
        history["series"].append(_series("arpu", "Regional average revenue per membership", "quarter", "currency_per_unit", list(zip(periods, arpu_low, strict=False))))
        result = compute_independent_operating_forecast(document, history_data=history, horizon=3)
        self.assertNotEqual(result["basis_kind"], "memberships_x_observed_arpu")
        self.assertFalse(result["is_independent_operating_forecast"])
        self.assertTrue(any("multiple distinct ARPU" in note for note in result["identity_audit"]))

    def test_discontinued_memberships_drive_low_confidence_fallback(self):
        document, history, periods = _membership_case(member_growth=0.05, arpu_growth=0.02)
        old_periods = [period for period in periods if period <= "2024-12-31"]
        for series in history["series"]:
            if series["canonical_metric"] in {"memberships", "arpu"}:
                series["observations"] = [row for row in series["observations"] if row["period_end"] in old_periods]
                series["periods"] = [row["period_end"] for row in series["observations"]]
                series["values"] = [row["value"] for row in series["observations"]]
                series["observation_count"] = len(series["observations"])
        result = compute_independent_operating_forecast(document, history_data=history, horizon=3)
        self.assertEqual(result["forecast_classification"], "historical_revenue_trend")
        self.assertFalse(result["is_independent_operating_forecast"])
        self.assertEqual(result["confidence"], "low")
        self.assertTrue(any("discontinued" in note and "2024-12-31" in note for note in result["identity_audit"]))

    def test_freshness_statuses_and_joint_comparable_period_gating(self):
        cutoff = date(2026, 12, 20)
        current = _series("memberships", "Global memberships", "quarter", "millions", list(zip(QUARTERS[-4:], [1, 2, 3, 4], strict=False)))
        self.assertEqual(_series_freshness(current, cutoff)["freshness_status"], "current")
        delayed = _series("memberships", "Global memberships", "quarter", "millions", list(zip(QUARTERS[-5:-1], [1, 2, 3, 4], strict=False)))
        self.assertEqual(_series_freshness(delayed, cutoff)["freshness_status"], "delayed")
        stale = _series("memberships", "Global memberships", "quarter", "millions", list(zip(QUARTERS[-6:-2], [1, 2, 3, 4], strict=False)))
        self.assertEqual(_series_freshness(stale, cutoff)["freshness_status"], "stale")
        discontinued = _series("memberships", "Global memberships", "quarter", "millions", list(zip(QUARTERS[:4], [1, 2, 3, 4], strict=False)))
        self.assertEqual(_series_freshness(discontinued, cutoff)["freshness_status"], "discontinued")
        one_point = _series("memberships", "Global memberships", "quarter", "millions", [(QUARTERS[-1], 4)])
        self.assertEqual(_series_freshness(one_point, cutoff)["freshness_status"], "insufficient_history")
        empty = {**current, "observations": []}
        self.assertEqual(_series_freshness(empty, cutoff)["freshness_status"], "unavailable")
        matched_conflict = {"canonical_metric": "memberships", "period_end": QUARTERS[-1], "existing_value": 4.0, "restated_value": 9.0}
        history = _history([current], conflicts=[matched_conflict])
        changed = _factor_record(current, cutoff_date=cutoff, history_data=history, factor_role="independently_observed_factor", essential=True, latest_joint_period=QUARTERS[-2])
        self.assertEqual(changed["freshness_status"], "definition_changed")
        self.assertFalse(_factor_eligible_for_independent_forecast(changed))
        # Raw factor is current, but the joint comparable period is stale; eligibility uses the joint view.
        joint = _factor_record(current, cutoff_date=cutoff, history_data=_history([current]), factor_role="independently_observed_factor", essential=True, latest_joint_period=QUARTERS[-3])
        self.assertEqual(joint["freshness_status"], "current")
        self.assertEqual(joint["joint_freshness_status"], "stale")
        self.assertFalse(_factor_eligible_for_independent_forecast(joint))

    def test_cross_definition_conflict_does_not_invalidate_total_component(self):
        document, history = _component_case()
        # Conflict belongs to another definition (values do not match this series). This is the
        # MSFT-style segment/table conflict and must not mark the consolidated component changed.
        latest_period = QUARTERS[-1]
        history["conflicts"] = [
            {
                "canonical_metric": "product_revenue",
                "period_end": latest_period,
                "existing_value": 99999.0,
                "restated_value": 88888.0,
                "resolution": "different definition",
            }
        ]
        result = compute_independent_operating_forecast(document, history_data=history, horizon=3)
        self.assertEqual(result["basis_kind"], "component_revenue_trend")
        self.assertEqual(result["effective_forecast_evidence_freshness"], "current")
        self.assertTrue(all(item["freshness_status"] == "current" for item in result["factor_freshness"]))

    def test_matching_conflict_marks_definition_changed_and_blocks_forecast(self):
        document, history = _component_case()
        latest_period = QUARTERS[-1]
        product_value = history["series"][1]["observations"][-1]["value"]
        history["conflicts"] = [
            {
                "canonical_metric": "product_revenue",
                "period_end": latest_period,
                "existing_value": product_value,
                "restated_value": product_value * 2.0,
                "resolution": "restated definition",
            }
        ]
        result = compute_independent_operating_forecast(document, history_data=history, horizon=3)
        self.assertNotEqual(result["basis_kind"], "component_revenue_trend")
        self.assertFalse(result["is_independent_operating_forecast"])
        self.assertTrue(any("definition_changed" in note for note in result["identity_audit"]))

    def test_future_period_and_future_publication_are_ignored(self):
        document, history = _component_case()
        baseline = compute_independent_operating_forecast(document, history_data=history, horizon=3)
        altered = copy.deepcopy(history)
        future_value = altered["series"][0]["observations"][-1]["value"] * 100.0
        altered["series"][0]["observations"].append(
            {
                "period_end": "2026-12-31",
                "period_kind": "quarter",
                "value": future_value,
                "available_at": "2027-02-15",
                "published_at": "2027-02-15",
                "evidence_id": "EV_FUTURE",
            }
        )
        altered["series"][0]["periods"].append("2026-12-31")
        altered["series"][0]["values"].append(future_value)
        altered["series"][0]["observation_count"] += 1
        result = compute_independent_operating_forecast(document, history_data=altered, horizon=3)
        self.assertEqual(result["revenue_growth"], baseline["revenue_growth"])
        self.assertEqual(result["latest_joint_comparable_period"], baseline["latest_joint_comparable_period"])

    def test_component_identity_and_metamorphic_growth(self):
        document, history = _component_case(growth_scale=1.0)
        baseline = compute_independent_operating_forecast(document, history_data=history, horizon=3)
        higher_document, higher_history = _component_case(growth_scale=1.2)
        higher = compute_independent_operating_forecast(higher_document, history_data=higher_history, horizon=3)
        self.assertEqual(baseline["basis_kind"], "component_revenue_trend")
        self.assertAlmostEqual(baseline["explained_share_history"], 1.0, places=4)
        row = baseline["historical_reconciliation"]["rows"][-1]
        self.assertAlmostEqual(row["component_sum"], row["reported_total"], places=6)
        self.assertAlmostEqual(row["residual"], 0.0, places=6)
        self.assertGreater(higher["revenue_growth"][0], baseline["revenue_growth"][0])
        # Forecast growth is exactly the compounded sum of independently forecast components from the base.
        component_latest = [series["observations"][-1]["value"] for series in history["series"][:2]]
        paths = baseline["component_paths"]
        year1_total = sum(component_latest[index] * (1.0 + paths[metric][0]) for index, metric in enumerate(("subscription_revenue", "product_revenue")))
        self.assertAlmostEqual(year1_total / row["reported_total"] - 1.0, baseline["revenue_growth"][0], places=6)

    def test_overlapping_components_are_rejected(self):
        document, history = _component_case(overlap=0.20)
        result = compute_independent_operating_forecast(document, history_data=history, horizon=3)
        self.assertNotEqual(result["basis_kind"], "component_revenue_trend")
        self.assertFalse(result["is_independent_operating_forecast"])
        self.assertTrue(any("overlapping" in note for note in result["identity_audit"]))

    def test_airline_identity_preserves_residual_and_bounds_load_factor(self):
        years = ["2023-12-31", "2024-12-31", "2025-12-31"]
        asm = [1000.0, 1050.0, 1100.0]
        load = [0.80, 0.81, 0.82]
        yields = [20.0, 20.5, 21.0]
        passenger = [asm[index] * load[index] * yields[index] * 0.01 for index in range(3)]
        residual = [60.0, 62.0, 65.0]
        revenue = [passenger[index] + residual[index] for index in range(3)]
        series = [
            _series("available_seat_miles", "Available seat miles", "annual", "millions", list(zip(years, asm, strict=False))),
            _series("load_factor", "Passenger load factor", "annual", "fraction", list(zip(years, load, strict=False))),
            _series("passenger_yield", "Passenger yield", "annual", "currency_per_unit", list(zip(years, yields, strict=False))),
            _series("revenue", "Total revenue", "annual", "m", list(zip(years, revenue, strict=False))),
            _series("operating_income", "Operating income", "annual", "m", list(zip(years, [revenue[i] * 0.1 for i in range(3)], strict=False))),
        ]
        document = _document(revenue[-1], operating_income=revenue[-1] * 0.1, base_period=years[-1])
        result = compute_independent_operating_forecast(document, history_data=_history(series), horizon=3)
        self.assertTrue(result["available"])
        self.assertEqual(result["basis_kind"], "capacity_load_yield")
        self.assertEqual(result["forecast_classification"], "conditional_operating_forecast")
        rows = result["historical_reconciliation"]["rows"]
        for row in rows:
            self.assertAlmostEqual(row["passenger_revenue"] + row["residual"], row["reported_revenue"], places=6)
            self.assertGreater(row["residual"], 0.0)
        self.assertAlmostEqual(result["historical_reconciliation"]["residual_share"], 1.0 - result["explained_share_history"], places=4)
        levels, _growths, _method = _factor_forecast_path(
            _series("load_factor", "Passenger load factor", "annual", "fraction", list(zip(years, [0.95, 0.99, 1.05], strict=False))), "annual", 4, factor="load_factor"
        )
        self.assertTrue(all(0.0 <= value <= 1.0 for value in levels))

    def test_damped_growth_bounds_extreme_observations_and_converges(self):
        path = _damped_growth_path([1.0, 1.2, 1.1], 50)
        self.assertTrue(all(-0.65 <= value <= 0.75 for value in path))
        self.assertLess(abs(path[-1]), abs(path[0]))
        self.assertAlmostEqual(path[-1], 0.06, places=6)
        self.assertLessEqual(max(path), 0.75)
        self.assertGreaterEqual(min(path), -0.65)

    def test_reconciliation_retains_unresolved_adobe_like_disagreement_without_averaging(self):
        independent = _independent_reconciliation_document()
        history = [
            {
                "commitment_id": f"REV_FY{year}",
                "metric": "revenue",
                "period": f"FY{year}",
                "actual": 1000.0 + year,
                "benchmark_outcome": "favourable_beat",
                "low": 900.0,
                "high": 950.0,
                "status": "missed",
                "achieved": False,
            }
            for year in (2024, 2025, 2026)
        ]
        guidance = _guidance([_revenue_commitment(midpoint=1050.0)], credibility=0.43, evaluated=5, hit_rate=0.8, history=history)
        result = reconcile_independent_with_guidance(independent, guidance)
        row = result["rows"][0]
        self.assertEqual(row["outcome"], "unresolved_disagreement")
        self.assertEqual(row["adopted_assumption"], 0.10)
        self.assertNotAlmostEqual(row["adopted_assumption"], (0.10 + 0.05) / 2.0)
        self.assertAlmostEqual(row["management_guidance"], 0.05, places=6)
        self.assertTrue(row["manual_review_required"])
        self.assertEqual(result["management_evidence_assessment"]["revenue_growth_year1"]["assessment"], "limited_or_biased_history")
        self.assertTrue(result["management_evidence_assessment"]["revenue_growth_year1"]["conservative_bias_observed"])
        self.assertIn("economic_explanation_of_discrepancy", row)
        self.assertIn("base-period", row["economic_explanation_of_discrepancy"])

    def test_missing_management_evidence_does_not_imply_independent_superiority(self):
        independent = _independent_reconciliation_document()
        guidance = _guidance([_revenue_commitment(midpoint=1050.0)], credibility=None, evaluated=0, hit_rate=0.0)
        result = reconcile_independent_with_guidance(independent, guidance)
        row = result["rows"][0]
        self.assertEqual(row["outcome"], "unresolved_disagreement")
        self.assertEqual(row["management_evidence_assessment"]["assessment"], "insufficient")
        self.assertEqual(row["adopted_assumption"], 0.10)
        self.assertIn("missing or ambiguous management evidence", row["reason"])

    def test_validated_weak_management_and_strong_independent_can_favor_independent(self):
        independent = _independent_reconciliation_document()
        guidance = _guidance([_revenue_commitment(midpoint=1050.0)], credibility=0.20, evaluated=6, hit_rate=0.2)
        result = reconcile_independent_with_guidance(independent, guidance)
        row = result["rows"][0]
        self.assertEqual(row["outcome"], "independent_forecast_more_credible")
        self.assertEqual(row["adopted_assumption"], 0.10)

    def test_guidance_more_credible_is_recommendation_not_automatic_adoption(self):
        independent = _independent_reconciliation_document()
        independent.update(
            {
                "forecast_classification": "historical_revenue_trend",
                "is_independent_operating_forecast": False,
                "confidence": "low",
                "historical_sample_quality": "low",
                "scope_reliability": "low",
                "explained_share_history": 0.0,
            }
        )
        guidance = _guidance([_revenue_commitment(midpoint=1050.0)], credibility=0.80, evaluated=6, hit_rate=0.9)
        result = reconcile_independent_with_guidance(independent, guidance)
        row = result["rows"][0]
        self.assertEqual(row["outcome"], "guidance_more_credible")
        self.assertEqual(row["adopted_assumption"], 0.10)
        self.assertEqual(row["recommended_assumption"], 0.05)
        self.assertEqual(row["adoption_status"], "guidance_recommended_requires_explicit_review")
        self.assertTrue(row["manual_review_required"])
        self.assertFalse(result["guidance_used_in_independent_forecast"])

    def test_corroboration_within_tolerance_and_noncomparable_bases(self):
        independent = _independent_reconciliation_document()
        corroborated = reconcile_independent_with_guidance(independent, _guidance([_revenue_commitment(midpoint=1105.0)]))
        row = corroborated["rows"][0]
        self.assertEqual(row["outcome"], "independently_corroborated")
        self.assertFalse(row["manual_review_required"])
        self.assertEqual(row["adopted_assumption"], 0.10)
        fx = reconcile_independent_with_guidance(independent, _guidance([_revenue_commitment(midpoint=1050.0, basis="fx_neutral")]))
        self.assertEqual(fx["rows"][0]["outcome"], "incompatible_basis")
        self.assertIn("FX-neutral", fx["rows"][0]["reason"])
        nongaap_margin = {
            "commitment_id": "MARGIN_FY2027",
            "metric": "operating_margin",
            "period": "FY2027",
            "midpoint": 0.25,
            "low": 0.24,
            "high": 0.26,
            "unit": "fraction",
            "currency": "USD",
            "change_type": "level",
            "basis": "reported",
            "accounting_basis": "non_gaap",
            "status": "pending",
            "published": "2026-12-01",
            "source_evidence_ids": ["EV_MARGIN"],
            "revisions": [],
        }
        margin = reconcile_independent_with_guidance(independent, _guidance([nongaap_margin]))
        margin_row = next(item for item in margin["rows"] if item["assumption"] == "operating_margin_year1")
        self.assertEqual(margin_row["outcome"], "incompatible_basis")
        self.assertIn("non-GAAP", margin_row["reason"])

    def test_base_year_guidance_selects_current_period_not_old_interim(self):
        independent = _independent_reconciliation_document()
        old_interim = {
            "commitment_id": "REV_Q12024",
            "metric": "revenue_growth",
            "period": "Q12024",
            "midpoint": 0.12,
            "low": 0.11,
            "high": 0.13,
            "unit": "fraction",
            "currency": "USD",
            "change_type": "growth_reported",
            "basis": "reported",
            "accounting_basis": "reported",
            "status": "pending",
            "published": "2024-01-01",
            "source_evidence_ids": [],
            "revisions": [],
        }
        base_year = _revenue_commitment(period="FY2026", midpoint=1100.0, change_type="level")
        base_year["metric"] = "revenue_growth"
        base_year["midpoint"] = 0.13
        base_year["low"] = 0.12
        base_year["high"] = 0.14
        base_year["unit"] = "fraction"
        base_year["change_type"] = "growth_reported"
        result = reconcile_independent_with_guidance(independent, _guidance([old_interim, base_year]))
        row = result["rows"][0]
        self.assertEqual(row["outcome"], "incompatible_basis")
        self.assertEqual(row["guidance_period"], "FY2026")
        self.assertIn("FY2026", row["reason"])

    def test_stage_and_orchestrator_style_operating_intelligence_are_runtime_identical(self):
        document, history = _component_case()
        document["evidence"] = []
        document["horizon_years"] = 3
        orchestrator_document = {
            "financial_package": document["financial_package"],
            "profile": document["profile"],
            "identity": document["identity"],
            "ticker": "TEST",
            "as_of": document["as_of"],
        }
        guidance = _guidance([_revenue_commitment(midpoint=history["series"][2]["observations"][-1]["value"] * 1.05)], credibility=None, evaluated=0, hit_rate=0.0)
        with patch("invest.analysis.operating_intelligence.build_operating_history_for_document", return_value=history):
            stage_bundle = build_operating_intelligence(
                document,
                cache_dir="/unused-cache",
                as_of="2026-12-20",
                ticker="test",
                horizon=3,
                structured_guidance=guidance,
                history_data=history,
                include_capital=False,
            )
            orchestrator_bundle = build_operating_intelligence(
                orchestrator_document,
                cache_dir="/unused-cache",
                as_of="2026-12-20",
                ticker="test",
                horizon=3,
                structured_guidance=None,
                include_capital=False,
            )
        stage_independent = stage_bundle["independent_forecast"]
        orchestrator_independent = orchestrator_bundle["independent_forecast"]
        self.assertEqual(stage_independent["input_fingerprint"], orchestrator_independent["input_fingerprint"])
        self.assertEqual(stage_independent["revenue_growth"], orchestrator_independent["revenue_growth"])
        self.assertEqual(stage_independent["operating_margin"], orchestrator_independent["operating_margin"])
        self.assertEqual(stage_independent["forecast_classification"], "independently_forecast_factor")
        self.assertEqual(stage_independent["effective_forecast_evidence_freshness"], "current")
        # Orchestrator reconciles after guidance is acquired; this must equal the stage bundle result.
        reconciled = reconcile_independent_with_guidance(orchestrator_independent, guidance)
        self.assertEqual(reconciled["outcomes"], stage_bundle["guidance_reconciliation"]["outcomes"])
        self.assertEqual(
            [row["outcome"] for row in reconciled["rows"]],
            [row["outcome"] for row in stage_bundle["guidance_reconciliation"]["rows"]],
        )

    def test_shared_final_selection_never_auto_adopts_guidance_more_credible(self):
        independent = _independent_reconciliation_document()
        independent.update(
            {
                "forecast_classification": "historical_revenue_trend",
                "is_independent_operating_forecast": False,
                "confidence": "low",
                "historical_sample_quality": "low",
                "scope_reliability": "low",
                "explained_share_history": 0.0,
            }
        )
        guidance = _guidance([_revenue_commitment(midpoint=1050.0)], credibility=0.8, evaluated=6, hit_rate=0.9)
        reconciliation = reconcile_independent_with_guidance(independent, guidance)
        driver, adoption = select_final_forecast_driver(independent, reconciliation, None)
        expected = independent_forecast_as_driver(independent)
        self.assertEqual(reconciliation["rows"][0]["outcome"], "guidance_more_credible")
        self.assertEqual(driver["revenue_growth"], expected["revenue_growth"])
        self.assertFalse(adoption["guidance_adopted_for_revenue"])
        self.assertTrue(adoption["guidance_recommended_for_revenue"])
        self.assertTrue(adoption["manual_review_required"])
        self.assertEqual(adoption["adopted_variant"], "evidence_reconciled_final")


if __name__ == "__main__":
    unittest.main()
