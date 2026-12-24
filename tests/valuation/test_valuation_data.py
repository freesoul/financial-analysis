"""Regression tests for historical XBRL selection, stale-tag rejection and accounting combinations."""

import unittest
from datetime import date, datetime

from invest.valuation.data import (
    _combine_debt,
    build_actuals_from_metrics,
    infer_reporting_currency,
    select_valuation_metrics,
)

AS_OF = datetime.fromisoformat("2026-12-22T12:00:00+00:00")
REPORT_DATE = date(2025, 12, 31)


def _rec(value, *, end="2025-12-31", start="2025-01-01", filed="2026-02-15", form="10-K", unit="USD", accn="0001"):
    row = {"val": value, "end": end, "filed": filed, "form": form, "unit": unit, "accn": accn}
    if start is not None:
        row["start"] = start
    return row


def _facts(entries):
    facts = {}
    for (taxonomy, tag), records in entries.items():
        units = {}
        for record in records:
            units.setdefault(record.get("unit", "USD"), []).append(record)
        facts.setdefault(taxonomy, {})[tag] = {"units": units}
    return {"facts": facts}


def _shares_facts(entries):
    facts = {}
    for (taxonomy, tag), records in entries.items():
        units = {}
        for record in records:
            units.setdefault("shares", []).append({**record, "unit": "shares"})
        facts.setdefault(taxonomy, {})[tag] = {"units": units}
    return {"facts": facts}


class HistoricalFactSelectionTests(unittest.TestCase):
    """Unit tests for current-period XBRL selection and explicit accounting combination."""

    def test_current_lower_priority_tag_beats_stale_preferred_tag(self):
        facts = _facts(
            {
                ("us-gaap", "LongTermDebt"): [_rec(100_000_000_000, end="2013-12-31", start="2013-01-01", filed="2014-02-15")],
                ("us-gaap", "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities"): [_rec(435_206_000_000, start=None, accn="current")],
                ("us-gaap", "ShortTermBorrowings"): [_rec(64_776_000_000, start=None, accn="current")],
            }
        )
        metrics, stale = select_valuation_metrics(facts, annual_report_date=REPORT_DATE, as_of=AS_OF, reporting_currency="USD")
        actuals = build_actuals_from_metrics(metrics)
        self.assertAlmostEqual(actuals["total_debt"], 499_982.0)
        self.assertEqual(metrics["total_debt"]["period_end"], "2025-12-31")
        self.assertNotIn("total_debt", stale)

    def test_stale_only_metric_is_missing_not_backfilled_with_old_fact(self):
        facts = _facts(
            {
                ("us-gaap", "OperatingIncomeLoss"): [_rec(321_000_000, end="2020-12-31", start="2020-01-01", filed="2021-02-15")],
            }
        )
        metrics, stale = select_valuation_metrics(facts, annual_report_date=REPORT_DATE, as_of=AS_OF, reporting_currency="USD")
        self.assertNotIn("operating_income", metrics)
        self.assertEqual(stale["operating_income"]["period_end"], "2020-12-31")
        self.assertEqual(stale["operating_income"]["reason"], "stale_vs_latest_annual_report_date")

    def test_stale_diluted_shares_fall_back_to_current_shares_outstanding(self):
        currency_facts = _facts({("us-gaap", "Revenues"): [_rec(100_000_000_000)]})
        share_facts = _shares_facts(
            {
                ("us-gaap", "WeightedAverageNumberOfDilutedSharesOutstanding"): [_rec(4_419_000_000, end="2013-12-31", start="2013-01-01", filed="2014-02-15", accn="old")],
                ("dei", "EntityCommonStockSharesOutstanding"): [_rec(4_166_763_453, end="2026-01-31", start=None, filed="2026-02-25", unit="shares", accn="cover")],
            }
        )
        facts = {"facts": {**currency_facts["facts"], **share_facts["facts"]}}
        metrics, stale = select_valuation_metrics(facts, annual_report_date=REPORT_DATE, as_of=AS_OF, reporting_currency="USD")
        actuals = build_actuals_from_metrics(metrics)
        self.assertAlmostEqual(actuals["diluted_shares"], 4166.763453, places=6)
        self.assertEqual(actuals["share_basis"], "shares_outstanding_fallback")
        self.assertIn("diluted_shares", stale)

    def test_total_capex_includes_capitalised_intangibles(self):
        facts = _facts(
            {
                ("ifrs-full", "Revenue"): [_rec(7_145_770_000, form="20-F", unit="EUR", accn="rev")],
                ("ifrs-full", "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"): [_rec(485_210_000, form="20-F", unit="EUR")],
                ("ifrs-full", "PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities"): [_rec(457_976_000, form="20-F", unit="EUR")],
            }
        )
        metrics, _ = select_valuation_metrics(facts, annual_report_date=REPORT_DATE, as_of=AS_OF, forms=("20-F",), reporting_currency="EUR")
        actuals = build_actuals_from_metrics(metrics)
        self.assertAlmostEqual(actuals["capex_tangible"], 485.21, places=3)
        self.assertAlmostEqual(actuals["capex_intangible"], 457.976, places=3)
        self.assertAlmostEqual(actuals["capex"], 943.186, places=3)
        self.assertEqual(actuals["reporting_standard"], "IFRS")
        self.assertEqual(infer_reporting_currency(facts), "EUR")

    def test_depreciation_component_sum_for_ifrs(self):
        facts = _facts(
            {
                ("ifrs-full", "DepreciationPropertyPlantAndEquipment"): [_rec(951_000_000, form="20-F")],
                ("ifrs-full", "DepreciationRightofuseAssets"): [_rec(276_000_000, form="20-F")],
            }
        )
        metrics, _ = select_valuation_metrics(facts, annual_report_date=REPORT_DATE, as_of=AS_OF, forms=("20-F",))
        actuals = build_actuals_from_metrics(metrics)
        self.assertAlmostEqual(actuals["depreciation_amortization"], 1227.0)

    def test_current_preferred_and_minority_tags_are_used_and_statuses_explicit(self):
        facts = _facts(
            {
                ("us-gaap", "PreferredStockIncludingAdditionalPaidInCapitalNetOfDiscount"): [_rec(20_045_000_000, start=None)],
                ("us-gaap", "MinorityInterest"): [_rec(7_240_000_000, start=None)],
            }
        )
        metrics, _ = select_valuation_metrics(facts, annual_report_date=REPORT_DATE, as_of=AS_OF)
        actuals = build_actuals_from_metrics(metrics)
        self.assertAlmostEqual(actuals["preferred_stock"], 20_045.0)
        self.assertAlmostEqual(actuals["minority_interest"], 7_240.0)
        self.assertEqual(actuals["claim_statuses"]["minority_interest"], "verified")
        self.assertNotIn("nonoperating_assets", actuals)
        self.assertEqual(actuals["claim_statuses"]["nonoperating_assets"], "unavailable_assumed_zero")

    def test_zero_preferred_stock_is_verified_zero(self):
        facts = _facts({("us-gaap", "PreferredStockValue"): [_rec(0, start=None)]})
        metrics, _ = select_valuation_metrics(facts, annual_report_date=REPORT_DATE, as_of=AS_OF)
        actuals = build_actuals_from_metrics(metrics)
        self.assertEqual(actuals["preferred_stock"], 0.0)
        self.assertEqual(actuals["claim_statuses"]["preferred_stock"], "verified_zero")

    def test_unit_mismatch_is_not_silently_scaled(self):
        facts = {
            "facts": {
                "us-gaap": {
                    "Revenues": {"units": {"USD": [_rec(100_000_000_000, unit="USD")]}},
                }
            }
        }
        metrics, stale = select_valuation_metrics(facts, annual_report_date=REPORT_DATE, as_of=AS_OF, reporting_currency="EUR")
        self.assertNotIn("revenue", metrics)
        self.assertNotIn("revenue", stale)

    def test_noncurrent_debt_plus_current_portion_and_short_term_borrowings(self):
        facts = _facts(
            {
                ("us-gaap", "LongTermDebtNoncurrent"): [_rec(30_696_000_000, start=None)],
                ("us-gaap", "LongTermDebtCurrent"): [_rec(2_000_000_000, start=None)],
                ("us-gaap", "ShortTermBorrowings"): [_rec(5_514_000_000, start=None)],
            }
        )
        metrics, _ = select_valuation_metrics(facts, annual_report_date=REPORT_DATE, as_of=AS_OF)
        _combine_debt(metrics)
        self.assertAlmostEqual(metrics["total_debt"]["value_m"], 38_210.0)
        self.assertEqual(len(metrics["total_debt"]["components"]), 3)

    def test_total_debt_including_current_is_not_combined_with_its_current_portion(self):
        facts = _facts(
            {
                ("us-gaap", "LongTermDebt"): [_rec(40_294_000_000, start=None)],
                ("us-gaap", "LongTermDebtCurrent"): [_rec(9_227_000_000, start=None)],
            }
        )
        metrics, _ = select_valuation_metrics(facts, annual_report_date=REPORT_DATE, as_of=AS_OF)
        actuals = build_actuals_from_metrics(metrics)
        self.assertAlmostEqual(actuals["total_debt"], 40_294.0)


if __name__ == "__main__":
    unittest.main()
