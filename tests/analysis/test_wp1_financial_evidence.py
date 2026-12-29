"""WP1 focused tests: latest-as-of balances, exact-date guards, corroborated durations, claim recovery.

Synthetic fixtures only (values labelled by scenario in the plan). No fixture asserts that
claim recovery alone must publish a valuation.
"""

import unittest
from datetime import UTC, date, datetime

from invest.analysis.financial_reconciliation import (
    _funded_debt_zero_corroborated,
    extract_filing_text_numeric_observations,
)
from invest.analysis.financials import _extract_audited_statement_flow_observations, _sec_interim_ttm
from invest.statements.inline_statements import extract_inline_statements
from invest.valuation.data import (
    build_actuals_from_metrics,
    select_corroborated_flow_metric,
    select_instant_metrics_at_date,
    select_valuation_metrics,
)

AS_OF = datetime(2026, 12, 29, tzinfo=UTC)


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


def _vrtx_facts():
    return _facts(
        {
            ("us-gaap", "LongTermDebtNoncurrent"): [
                _rec(0, end="2025-12-31", start=None, filed="2026-02-13", form="10-K", accn="annual"),
                _rec(0, end="2025-12-31", start=None, filed="2026-11-03", form="10-Q", accn="q3comp"),
                _rec(3_497_000_000, end="2026-09-30", start=None, filed="2026-11-03", form="10-Q", accn="q3"),
            ],
            ("us-gaap", "LongTermDebtCurrent"): [
                _rec(0, end="2025-12-31", start=None, filed="2026-02-13", form="10-K", accn="annual"),
                _rec(0, end="2025-12-31", start=None, filed="2026-11-03", form="10-Q", accn="q3comp"),
                _rec(999_600_000, end="2026-09-30", start=None, filed="2026-11-03", form="10-Q", accn="q3"),
            ],
        }
    )


class LatestBalanceAsOfTests(unittest.TestCase):
    def test_vrtx_latest_balance_supersedes_annual_zero(self):
        metrics, _stale = select_valuation_metrics(
            _vrtx_facts(), annual_report_date=date(2025, 12, 31), as_of=AS_OF, reporting_currency="USD"
        )
        actuals = build_actuals_from_metrics(metrics)
        self.assertAlmostEqual(actuals["total_debt"], 4496.6)
        self.assertEqual(metrics["total_debt"]["period_end"], "2026-09-30")
        self.assertEqual(metrics["total_debt"]["freshness"], "latest_instant_as_of")
        self.assertEqual(actuals["claim_statuses"]["total_debt"], "verified")

    def test_vrtx_exact_date_comparative_recovers_historical_zero(self):
        at_date = select_instant_metrics_at_date(
            _vrtx_facts(), period_end=date(2025, 12, 31), as_of=AS_OF, reporting_currency="USD"
        )
        actuals = build_actuals_from_metrics(at_date)
        self.assertEqual(actuals["total_debt"], 0.0)
        self.assertEqual(actuals["claim_statuses"]["total_debt"], "verified_zero")

    def test_future_interim_filing_never_leaks_into_historical_run(self):
        metrics, _stale = select_valuation_metrics(
            _vrtx_facts(),
            annual_report_date=date(2025, 12, 31),
            as_of=datetime(2026, 6, 1, tzinfo=UTC),
            reporting_currency="USD",
        )
        actuals = build_actuals_from_metrics(metrics)
        self.assertEqual(actuals["total_debt"], 0.0)
        self.assertEqual(metrics["total_debt"]["period_end"], "2025-12-31")

    def test_lhx_total_tag_reconciles_components_without_double_counting(self):
        facts = _facts(
            {
                ("us-gaap", "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities"): [
                    _rec(11_116_000_000, end="2026-01-02", start=None, filed="2026-02-12", accn="lhx")
                ],
                ("us-gaap", "LongTermDebtNoncurrent"): [
                    _rec(10_443_000_000, end="2026-01-02", start=None, filed="2026-02-12", accn="lhx")
                ],
                ("us-gaap", "LongTermDebtAndCapitalLeaseObligationsCurrent"): [
                    _rec(673_000_000, end="2026-01-02", start=None, filed="2026-02-12", accn="lhx")
                ],
            }
        )
        metrics, _ = select_valuation_metrics(
            facts, annual_report_date=date(2026, 1, 2), as_of=datetime(2026, 3, 1, tzinfo=UTC), reporting_currency="USD"
        )
        actuals = build_actuals_from_metrics(metrics)
        self.assertAlmostEqual(actuals["total_debt"], 11116.0)

    def test_component_sum_requires_exact_date(self):
        metrics = {
            "total_debt": {
                "metric": "LongTermDebtNoncurrent",
                "original_tag": "us-gaap:LongTermDebtNoncurrent",
                "value_m": 100.0,
                "period_end": "2025-12-31",
            },
            "short_term_debt": {
                "metric": "LongTermDebtCurrent",
                "original_tag": "us-gaap:LongTermDebtCurrent",
                "value_m": 20.0,
                "period_end": "2025-09-30",
            },
            "operating_lease_current": {
                "metric": "OperatingLeaseLiabilityCurrent",
                "original_tag": "us-gaap:OperatingLeaseLiabilityCurrent",
                "value_m": 3.0,
                "period_end": "2025-12-31",
            },
            "operating_lease_noncurrent": {
                "metric": "OperatingLeaseLiabilityNoncurrent",
                "original_tag": "us-gaap:OperatingLeaseLiabilityNoncurrent",
                "value_m": 7.0,
                "period_end": "2025-09-30",
            },
        }
        actuals = build_actuals_from_metrics(metrics)
        # Fail-closed (reviewer): a noncurrent component whose current portion sits at
        # another date is partial evidence, never a promoted current total.
        self.assertNotIn("total_debt", actuals)
        self.assertEqual(actuals["claim_statuses"]["total_debt"], "partial_component_unresolved")
        self.assertNotIn("operating_lease_liabilities", actuals)
        guards = {(row["combination"], row["reason"]) for row in actuals.get("period_combination_guards", [])}
        self.assertIn(("total_debt", "debt_components_not_at_latest_balance_sheet_snapshot"), guards)
        self.assertIn(("operating_lease_liabilities", "period_mismatch_not_combined"), guards)

    def test_september_zero_noncurrent_plus_june_current_900_is_not_verified_zero(self):
        # Reviewer probe: partial/stale components at different balance-sheet dates
        # must not promote to a current verified-zero total debt claim.
        metrics = {
            "total_debt": {
                "metric": "LongTermDebtNoncurrent",
                "original_tag": "us-gaap:LongTermDebtNoncurrent",
                "value_m": 0.0,
                "period_end": "2026-09-30",
            },
            "short_term_debt": {
                "metric": "LongTermDebtCurrent",
                "original_tag": "us-gaap:LongTermDebtCurrent",
                "value_m": 900.0,
                "period_end": "2026-06-30",
            },
        }
        actuals = build_actuals_from_metrics(metrics)
        self.assertNotIn("total_debt", actuals)
        self.assertEqual(actuals["claim_statuses"]["total_debt"], "partial_component_unresolved")
        evidence = actuals["claim_evidence"]["total_debt"]
        self.assertEqual(evidence["status"], "partial_component_unresolved")
        self.assertIn(900.0, [row["value_m"] for row in evidence["components"]])

    def test_partial_debt_components_alone_never_promote_to_total(self):
        cases = [
            # noncurrent only, no same-date current portion observed
            {"total_debt": {"metric": "LongTermDebtNoncurrent", "original_tag": "us-gaap:LongTermDebtNoncurrent", "value_m": 500.0, "period_end": "2025-12-31"}},
            # short-term borrowings only
            {"short_term_borrowings": {"metric": "ShortTermBorrowings", "original_tag": "us-gaap:ShortTermBorrowings", "value_m": 700.0, "period_end": "2025-12-31"}},
            # current portion only
            {"short_term_debt": {"metric": "LongTermDebtCurrent", "original_tag": "us-gaap:LongTermDebtCurrent", "value_m": 300.0, "period_end": "2025-12-31"}},
            # explicit total older than a newer borrowings balance sheet
            {
                "total_debt": {"metric": "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities", "original_tag": "us-gaap:LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities", "value_m": 1000.0, "period_end": "2026-06-30"},
                "short_term_borrowings": {"metric": "ShortTermBorrowings", "original_tag": "us-gaap:ShortTermBorrowings", "value_m": 200.0, "period_end": "2026-09-30"},
            },
        ]
        for metrics in cases:
            with self.subTest(metrics=list(metrics)):
                actuals = build_actuals_from_metrics(metrics)
                self.assertNotIn("total_debt", actuals)
                self.assertEqual(actuals["claim_statuses"]["total_debt"], "partial_component_unresolved")

    def test_explicit_total_at_latest_excludes_older_borrowings_with_guard(self):
        # LHX Dec shape: explicit consolidated total at the latest snapshot promotes;
        # an older short-term borrowings row is excluded (guarded), never added.
        metrics = {
            "total_debt": {"metric": "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities", "original_tag": "us-gaap:LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities", "value_m": 10996.0, "period_end": "2026-10-02"},
            "short_term_borrowings": {"metric": "ShortTermBorrowings", "original_tag": "us-gaap:ShortTermBorrowings", "value_m": 350.0, "period_end": "2026-04-03"},
        }
        actuals = build_actuals_from_metrics(metrics)
        self.assertAlmostEqual(actuals["total_debt"], 10996.0)
        reasons = [row["reason"] for row in actuals.get("period_combination_guards", [])]
        self.assertIn("older_short_term_borrowings_excluded_not_at_snapshot", reasons)

    def test_explicit_total_at_latest_snapshot_adds_only_same_date_borrowings(self):
        metrics = {
            "total_debt": {"metric": "LongTermDebt", "original_tag": "us-gaap:LongTermDebt", "value_m": 1000.0, "period_end": "2025-12-31"},
            "short_term_debt": {"metric": "LongTermDebtCurrent", "original_tag": "us-gaap:LongTermDebtCurrent", "value_m": 999.0, "period_end": "2025-12-31"},
            "short_term_borrowings": {"metric": "ShortTermBorrowings", "original_tag": "us-gaap:ShortTermBorrowings", "value_m": 50.0, "period_end": "2025-12-31"},
        }
        actuals = build_actuals_from_metrics(metrics)
        # Current portion is already inside the explicit total (not added); separate
        # short-term borrowings at the same snapshot date are additive.
        self.assertAlmostEqual(actuals["total_debt"], 1050.0)

    def test_lulu_scoped_zeros_do_not_prove_total_debt_zero(self):
        facts = _facts(
            {
                ("us-gaap", "OtherBorrowings"): [_rec(0, end="2026-02-01", start=None, filed="2026-03-17")],
                ("us-gaap", "ShortTermBorrowings"): [_rec(0, end="2026-02-01", start=None, filed="2026-03-17")],
            }
        )
        metrics, _ = select_valuation_metrics(
            facts, annual_report_date=date(2026, 2, 1), as_of=AS_OF, reporting_currency="USD"
        )
        actuals = build_actuals_from_metrics(metrics)
        self.assertNotIn("total_debt", actuals)
        self.assertEqual(actuals["other_borrowings"], 0.0)
        self.assertEqual(actuals["claim_statuses"]["total_debt"], "scoped_zero_unresolved")
        self.assertEqual(actuals["claim_statuses"]["other_borrowings"], "scoped_zero_unresolved")


class CorroboratedDurationTests(unittest.TestCase):
    def _lhx_revenue_facts(self):
        return _facts(
            {
                ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"): [
                    _rec(21_865_000_000, end="2026-01-02", start="2025-10-04", filed="2026-02-12", accn="lhx10k")
                ]
            }
        )

    def test_malformed_duration_rejected_without_corroboration(self):
        metrics, stale = select_valuation_metrics(
            self._lhx_revenue_facts(),
            annual_report_date=date(2026, 1, 2),
            as_of=datetime(2026, 3, 1, tzinfo=UTC),
            reporting_currency="USD",
        )
        self.assertNotIn("revenue", metrics)
        self.assertNotIn("revenue", stale)  # ineligible duration is not a stale candidate either

    def test_corroborated_duration_recovers_annual_value(self):
        selected = select_corroborated_flow_metric(
            self._lhx_revenue_facts(),
            "revenue",
            corroboration={"value_m": 21865.0, "period_end": "2026-01-02", "locator": "test-table"},
            as_of=datetime(2026, 3, 1, tzinfo=UTC),
            local_unit="USD",
        )
        self.assertIsNotNone(selected)
        self.assertAlmostEqual(selected["value_m"], 21865.0)
        self.assertEqual(selected["duration_days"], 90)
        self.assertEqual(selected["freshness"], "corroborated_annual_duration")

    def test_segment_value_does_not_corroborate_consolidated_fact(self):
        selected = select_corroborated_flow_metric(
            self._lhx_revenue_facts(),
            "revenue",
            corroboration={"value_m": 5673.0, "period_end": "2026-01-02", "locator": "segment-table"},
            as_of=datetime(2026, 3, 1, tzinfo=UTC),
            local_unit="USD",
        )
        self.assertIsNone(selected)

    def test_audited_statement_table_extraction(self):
        raw = b"""<html><body>
        <p>CONSOLIDATED STATEMENT OF OPERATIONS (dollars in millions)</p>
        <table>
          <tr><td></td><td>Fiscal Year</td></tr>
          <tr><td>(In millions, except per share amounts)</td><td>2025</td><td>2024</td></tr>
          <tr><td>Revenue</td><td></td><td></td></tr>
          <tr><td>Products</td><td>$</td><td>15,487</td><td>$</td><td>15,134</td></tr>
          <tr><td>Total revenue</td><td>21,865</td><td>21,325</td></tr>
          <tr><td>Operating income</td><td>2,110</td><td>1,918</td></tr>
        </table></body></html>"""
        observations = _extract_audited_statement_flow_observations(raw, "2026-01-02", "USD", "test-locator")
        by_metric = {obs["metric"]: obs["value_m"] for obs in observations}
        self.assertEqual(by_metric.get("revenue"), 21865.0)
        self.assertEqual(by_metric.get("operating_income"), 2110.0)


class TtmBridgeTests(unittest.TestCase):
    def _bridge_facts(self, *, prior_days_start="2025-01-04"):
        return _facts(
            {
                ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"): [
                    _rec(17_685_000_000, end="2026-10-02", start="2026-01-03", filed="2026-11-04", form="10-Q"),
                    _rec(16_217_000_000, end="2025-10-03", start=prior_days_start, filed="2025-10-30", form="10-Q"),
                ],
                ("us-gaap", "PaymentsToAcquirePropertyPlantAndEquipment"): [
                    _rec(600_000_000, end="2026-10-02", start="2026-01-03", filed="2026-11-04", form="10-Q"),
                    _rec(500_000_000, end="2025-10-03", start=prior_days_start, filed="2025-10-30", form="10-Q"),
                ],
                ("us-gaap", "PaymentsToAcquireIntangibleAssets"): [
                    _rec(120_000_000, end="2026-10-02", start="2026-01-03", filed="2026-11-04", form="10-Q"),
                    _rec(100_000_000, end="2025-10-03", start=prior_days_start, filed="2025-10-30", form="10-Q"),
                ],
            }
        )

    def test_lhx_ttm_bridge_and_capex_matched_definitions(self):
        actuals = {"revenue": 21865.0, "capex_tangible": 800.0, "capex_intangible": 100.0, "capex": 900.0}
        status = _sec_interim_ttm(self._bridge_facts(), actuals, "2026-01-02", AS_OF, "USD")
        self.assertTrue(status["available"], status)
        ttm = status["ttm"]
        self.assertAlmostEqual(ttm["revenue_m"], 23333.0)
        self.assertAlmostEqual(ttm["capex_tangible_m"], 900.0)
        self.assertAlmostEqual(ttm["capex_m"], 1020.0)
        self.assertEqual(ttm["capex_basis"], "tangible_ttm_plus_intangible_ttm_matched_definitions")
        revenue_inputs = status["bridge_inputs"]["revenue"]
        self.assertEqual(revenue_inputs["annual_m"], 21865.0)
        self.assertEqual(revenue_inputs["ytd_current_period"]["end"], "2026-10-02")
        self.assertEqual(revenue_inputs["ytd_prior_period"]["end"], "2025-10-03")

    def _aligned_revenue_records(self):
        return [
            _rec(17_685_000_000, end="2026-10-02", start="2026-01-03", filed="2026-11-04", form="10-Q"),
            _rec(16_217_000_000, end="2025-10-03", start="2025-01-04", filed="2025-10-30", form="10-Q"),
        ]

    def test_capex_misaligned_fiscal_periods_fail_closed(self):
        # Reviewer probe: Feb-Oct current capex against Jan-Oct prior capex must not
        # bridge, even though ends/durations fall inside the loose search windows.
        facts = _facts(
            {
                ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"): self._aligned_revenue_records(),
                ("us-gaap", "PaymentsToAcquirePropertyPlantAndEquipment"): [
                    _rec(600_000_000, end="2026-10-02", start="2026-02-01", filed="2026-11-04", form="10-Q"),
                    _rec(500_000_000, end="2025-10-03", start="2025-01-04", filed="2025-10-30", form="10-Q"),
                ],
            }
        )
        actuals = {"revenue": 21865.0, "capex_tangible": 800.0, "capex": 800.0}
        status = _sec_interim_ttm(facts, actuals, "2026-01-02", AS_OF, "USD")
        self.assertTrue(status["available"], status)
        self.assertIsNone(status["ttm"].get("capex_m"))
        self.assertIsNone(status["ttm"].get("capex_tangible_m"))
        self.assertIn("fiscal_alignment_mismatch", status["bridge_inputs"]["capex"]["reason"])

    def test_tangible_only_ttm_fail_closed_when_material_intangible_unbridged(self):
        facts = _facts(
            {
                ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"): self._aligned_revenue_records(),
                ("us-gaap", "PaymentsToAcquirePropertyPlantAndEquipment"): [
                    _rec(600_000_000, end="2026-10-02", start="2026-01-03", filed="2026-11-04", form="10-Q"),
                    _rec(500_000_000, end="2025-10-03", start="2025-01-04", filed="2025-10-30", form="10-Q"),
                ],
            }
        )
        actuals = {"revenue": 21865.0, "capex_tangible": 800.0, "capex_intangible": 100.0, "capex": 900.0}
        status = _sec_interim_ttm(facts, actuals, "2026-01-02", AS_OF, "USD")
        self.assertTrue(status["available"], status)
        ttm = status["ttm"]
        self.assertIsNone(ttm["capex_m"])  # never overwrites decomposed annual total
        self.assertAlmostEqual(ttm["capex_tangible_m"], 900.0)  # informational only
        self.assertEqual(ttm["capex_basis"], "tangible_ttm_only_material_intangible_not_bridged_fail_closed")
        self.assertEqual(status["bridge_inputs"]["capex"]["total_status"], "not_bridged")

    def test_revenue_gate_feb_jul_vs_jan_jun_prior_not_comparable(self):
        facts = _facts(
            {
                ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"): [
                    _rec(9_000_000_000, end="2026-07-31", start="2026-02-01", filed="2026-08-28", form="10-Q"),
                    _rec(8_000_000_000, end="2025-06-30", start="2025-01-01", filed="2025-08-29", form="10-Q"),
                ]
            }
        )
        status = _sec_interim_ttm(facts, {"revenue": 15000.0}, "2026-01-02", AS_OF, "USD")
        self.assertFalse(status["available"])
        self.assertIn("not comparable", status["reason"])
        self.assertEqual(status["bridge_gate"]["status"], "not_comparable")

    def test_malformed_prior_ytd_duration_blocks_bridge(self):
        actuals = {"revenue": 21865.0}
        status = _sec_interim_ttm(
            self._bridge_facts(prior_days_start="2025-07-04"),  # ~90-day quarter, not YTD
            actuals,
            "2026-01-02",
            AS_OF,
            "USD",
        )
        self.assertFalse(status["available"])
        self.assertIn("prior-year comparative", status["reason"])


class FilingTextClaimRecoveryTests(unittest.TestCase):
    def test_brk_segment_sum_recovered_from_debt_note(self):
        text = (
            "(in millions) Consolidated Balance Sheets Insurance and other: Accounts payable 44,583 38,019 "
            "Notes payable and other borrowings 45,763 44,885 305,937 Railroad, Utilities and Energy: "
            "Notes payable and other borrowings 83,318 79,877 109,581 Total liabilities 540,279 502,473 "
            "Note disclosures (dollars in millions) Notes payable and other borrowings: Insurance and other "
            "45,763 40,924 - 40,892 32 Railroad, utilities and energy 83,318 76,803 - 76,803 - December 31, 2024 notes follow."
        )
        observations = extract_filing_text_numeric_observations(text)
        debt = observations["total_debt"]
        self.assertAlmostEqual(debt["value_m"], 129081.0)
        self.assertEqual([row["value_m"] for row in debt["components"]], [45763.0, 83318.0])
        self.assertEqual(debt["scope"], "consolidated_notes_payable_and_other_borrowings_segment_sum")

    def test_brk_segment_sum_rejected_without_balance_sheet_corroboration(self):
        text = (
            "(in millions) somewhere Notes payable and other borrowings: Insurance and other "
            "45,763 40,924 Railroad, utilities and energy 83,318 76,803 December 31, 2024 notes follow."
        )
        observations = extract_filing_text_numeric_observations(text)
        self.assertNotIn("total_debt", observations)

    def test_lulu_no_borrowings_text_is_scoped_and_requires_corroboration(self):
        text = (
            "(in millions) As of February 1, 2026, no borrowings were outstanding under this credit "
            "facility other than letters of credit and guarantee of $6.4 million."
        )
        observations = extract_filing_text_numeric_observations(text)
        record = observations["total_debt"]
        self.assertEqual(record["value_m"], 0.0)
        self.assertTrue(record["requires_structured_zero_corroboration"])
        self.assertEqual(record["as_of_text"], "February 1, 2026")
        self.assertIn("letters of credit", record["excluded_contingent_scope"])

        facts = {"other_borrowings": {"value_m": 0.0, "period_end": "2026-11-01"}}
        self.assertTrue(_funded_debt_zero_corroborated({"other_borrowings": 0.0}, record, facts))
        self.assertFalse(_funded_debt_zero_corroborated({}, record, {}))
        stale_facts = {"other_borrowings": {"value_m": 0.0, "period_end": "2025-01-01"}}
        self.assertFalse(_funded_debt_zero_corroborated({"other_borrowings": 0.0}, record, stale_facts))
        self.assertFalse(_funded_debt_zero_corroborated({"long_term_debt": 100.0, "other_borrowings": 0.0}, record, facts))


def _inline_doc(*facts: str) -> bytes:
    entity = '<xbrli:entity><xbrli:identifier scheme="http://www.esma.europa.eu/xbrl/role/corereport">549300TESTLEI</xbrli:identifier></xbrli:entity>'
    contexts = (
        f'<xbrli:context id="c-period">{entity}<xbrli:period><xbrli:startDate>2025-01-01</xbrli:startDate><xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period></xbrli:context>'
        f'<xbrli:context id="c-instant">{entity}<xbrli:period><xbrli:instant>2025-12-31</xbrli:instant></xbrli:period></xbrli:context>'
    )
    units = '<xbrli:unit id="u1"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>'
    body = "".join(facts)
    xhtml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:ix="http://www.xbrl.org/2013/inlineXBRL" '
        'xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:ifrs-full="http://xbrl.ifrs.org/taxonomy/2023-03-23/ifrs-full">'
        f"<head><title>Test</title></head><body><div>{contexts}</div><div>{units}</div><div>{body}</div></body></html>"
    )
    return xhtml.encode("utf-8")


def _fact(concept: str, value: float, *, instant: bool = False) -> str:
    ref = "c-instant" if instant else "c-period"
    return f'<ix:nonFraction name="{concept}" contextRef="{ref}" unitRef="u1" scale="6" decimals="-6">{value}</ix:nonFraction>'


class InlineStatementGuardTests(unittest.TestCase):
    def test_partial_debt_components_never_promoted_to_total(self):
        document = _inline_doc(
            _fact("ifrs-full:Revenue", 1000.0),
            _fact("ifrs-full:CashAndCashEquivalents", 300.0, instant=True),
            _fact("ifrs-full:CurrentBorrowingsAndLeaseLiabilities", 200.0, instant=True),
        )
        package = extract_inline_statements(document, reporting_currency="USD", as_of="2026-12-29", source_url="x")
        actuals = package["company_inputs"]["actuals"]
        self.assertNotIn("total_debt", actuals)
        self.assertEqual(actuals["current_financial_debt"], 200.0)

    def test_both_debt_components_derive_total(self):
        document = _inline_doc(
            _fact("ifrs-full:Revenue", 1000.0),
            _fact("ifrs-full:CurrentBorrowingsAndLeaseLiabilities", 200.0, instant=True),
            _fact("ifrs-full:NoncurrentBorrowingsAndLeaseLiabilities", 800.0, instant=True),
        )
        package = extract_inline_statements(document, reporting_currency="USD", as_of="2026-12-29", source_url="x")
        self.assertEqual(package["company_inputs"]["actuals"]["total_debt"], 1000.0)


if __name__ == "__main__":
    unittest.main()
