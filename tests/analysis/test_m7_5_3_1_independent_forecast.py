import copy
import unittest

from invest.analysis.independent_forecast import compute_independent_operating_forecast


def _obs(period_end, value, published="2026-02-01", evidence_id="e1"):
    return {
        "period_end": period_end,
        "period_start": period_end,
        "period_kind": "quarter",
        "value": value,
        "unit": "m",
        "currency": "USD",
        "accounting_basis": "reported",
        "definition": "Subscription",
        "published_at": published,
        "available_at": published,
        "evidence_id": evidence_id,
        "source_url": "https://example.test/release",
        "restatement_status": "original",
        "supersession_status": "current",
    }


def _periods_for(values):
    quarters = [(2024, 3), (2024, 6), (2024, 9), (2024, 12), (2025, 3), (2025, 6), (2025, 9), (2025, 12)]
    return [f"{year}-{month:02d}-28" for year, month in quarters[: len(values)]]


def _series(metric, values, definition, unit="m"):
    periods = _periods_for(values)
    observations = [_obs(period, value) for period, value in zip(periods, values, strict=False)]
    return {
        "canonical_metric": metric,
        "period_kind": "quarter",
        "unit": unit,
        "currency": "USD",
        "accounting_basis": "reported",
        "definition": definition,
        "observation_count": len(observations),
        "periods": periods,
        "values": values,
        "observations": observations,
        "comparable": True,
    }


def _history(subscription=(75, 85, 95, 105, 115, 125, 135, 145), other=10, margin_values=(0.2, 0.21, 0.22, 0.23, 0.24, 0.25, 0.26, 0.27)):
    # Product-line components: subscription + product + services reconcile to total revenue.
    product = tuple(other / 2 for _ in subscription)
    services = tuple(other / 2 for _ in subscription)
    revenue_values = [sub + p + sv for sub, p, sv in zip(subscription, product, services, strict=False)]
    series = [
        _series("revenue", revenue_values, "Revenue"),
        _series("subscription_revenue", list(subscription), "Subscription"),
        _series("product_revenue", list(product), "Product"),
        _series("services_revenue", list(services), "Services"),
        _series("operating_income", [r * m for r, m in zip(revenue_values, margin_values, strict=False)], "Operating income"),
    ]
    return {"available": True, "series": series, "observations": [o for s in series for o in s["observations"]], "conflicts": []}


def _document():
    return {
        "identity": {"ticker": "TST", "cik": "1"},
        "as_of": "2026-02-01T00:00:00Z",
        "financial_package": {
            "company_inputs": {
                "company_id": "tst",
                "actuals": {"revenue": 160.0, "operating_income": 43.2},
                "history": [{"period_end": "2025-12-31", "metrics": {"revenue": 160.0, "operating_income": 43.2}}],
                "annual_filing": {"report_date": "2025-12-31"},
            },
            "reporting_currency": "USD",
            "financial_data_quality": {"anchor_basis": "latest_annual_sec"},
        },
        "profile": {"actuals": {"revenue": 160.0, "operating_income": 43.2}, "archetype": "software"},
        "evidence": [],
    }


class IndependentForecastTests(unittest.TestCase):
    def test_guidance_isolation_changing_management_guidance_does_not_change_forecast(self):
        doc_a = _document()
        doc_b = copy.deepcopy(doc_a)
        doc_b["management_guidance"] = {"commitments": [{"metric": "revenue", "period": "FY2025", "low": 999, "high": 1000}]}
        doc_b["evidence"] = [{"text": "We expect FY2025 revenue of $100 billion.", "available_at": "2026-01-01"}]
        a = compute_independent_operating_forecast(doc_a, history_data=_history(), horizon=4)
        b = compute_independent_operating_forecast(doc_b, history_data=_history(), horizon=4)
        self.assertTrue(a["available"])
        self.assertTrue(a["guidance_blind"])
        self.assertEqual(a["revenue_growth"], b["revenue_growth"])
        self.assertEqual(a["operating_margin"], b["operating_margin"])
        self.assertEqual(a["input_fingerprint"], b["input_fingerprint"])

    def test_eligible_operating_kpi_changes_forecast_but_unrelated_kpi_does_not(self):
        base = compute_independent_operating_forecast(_document(), history_data=_history(), horizon=4)
        changed_sub = _history(subscription=(75, 88, 102, 120, 140, 160, 182, 205))
        changed = compute_independent_operating_forecast(_document(), history_data=changed_sub, horizon=4)
        self.assertNotEqual(base["revenue_growth"], changed["revenue_growth"])
        self.assertNotEqual(changed["revenue_growth"][0], base["revenue_growth"][0])
        # Unrelated inventory KPI is not part of the chosen mechanism and must not alter it.
        unrelated = _history()
        unrelated["series"].append(_series("inventory", [10, 11, 12, 13, 14, 15, 16, 17], "Inventory"))
        unrelated["observations"].extend(unrelated["series"][-1]["observations"])
        other = compute_independent_operating_forecast(_document(), history_data=unrelated, horizon=4)
        self.assertEqual(base["revenue_growth"], other["revenue_growth"])
        self.assertEqual(base["operating_margin"], other["operating_margin"])
        self.assertEqual(base["basis_kind"], other["basis_kind"])

    def test_identical_evidence_is_deterministic_and_missing_margin_not_fabricated(self):
        first = compute_independent_operating_forecast(_document(), history_data=_history(), horizon=4)
        second = compute_independent_operating_forecast(_document(), history_data=_history(), horizon=4)
        self.assertEqual(first, second)
        # With no operating income/margin and no reported actual operating income, margin path is refused.
        sparse = _history()
        sparse["series"] = [s for s in sparse["series"] if s["canonical_metric"] != "operating_income"]
        doc = _document()
        doc["financial_package"]["company_inputs"]["actuals"] = {"revenue": 160.0}
        doc["profile"]["actuals"] = {"revenue": 160.0}
        forecast = compute_independent_operating_forecast(doc, history_data=sparse, horizon=4)
        self.assertEqual(forecast["operating_margin"], [])
        self.assertIsNone(forecast["margin_basis_kind"])
        self.assertTrue(any("margin path refused" in item for item in forecast["limitations"]))

    def test_insufficient_or_missing_cutoff_refuses(self):
        doc = _document()
        doc["as_of"] = None
        refused = compute_independent_operating_forecast(doc, history_data=_history(), horizon=4)
        self.assertFalse(refused["available"])
        self.assertEqual(refused["refusal"]["code"], "missing_analytical_cutoff")
        malformed = _document()
        malformed["as_of"] = "bad-date"
        refused_malformed = compute_independent_operating_forecast(malformed, history_data=_history(), horizon=4)
        self.assertFalse(refused_malformed["available"])
        self.assertEqual(refused_malformed["refusal"]["code"], "malformed_analytical_cutoff")


if __name__ == "__main__":
    unittest.main()
