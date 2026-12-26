# pylint: disable=line-too-long,missing-class-docstring,missing-function-docstring,too-many-lines
"""Milestone 7.5.6 WP4: distribution evidence classification and integration.

Synthetic cached companyfacts bodies are written to a temporary cache root
(metadata JSON with the companyfacts URL + ``.body`` payload), matching the
production cache layout.  No network access is involved.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from invest.analysis.distributions import extract_distribution_evidence
from invest.portfolio.expected_returns import (
    bounded_expected_return,
    extract_valuation_inputs,
    investment_return_scenarios,
    scenario_return,
)

CIK = 1234567
URL = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{CIK:010d}.json"


def _annual_row(end, start, val, filed="2026-02-01"):
    return {"end": end, "start": start, "val": val, "form": "10-K", "filed": filed, "fp": "FY", "accn": "0001234567-26-000001"}


def _write_cache(root, facts, cik=CIK, url=URL):
    sub = Path(root) / "synthetic"
    sub.mkdir(parents=True, exist_ok=True)
    meta = sub / "abc123meta.json"
    body_path = sub / "abc123meta.body"
    meta.write_text(json.dumps({"url": url, "sha256": "x", "status": 200}))
    body_path.write_text(json.dumps({"cik": cik, "entityName": "Test Co", "facts": facts}))
    return meta, body_path


def _history_entry(period_end, metrics):
    sources = {k: {"tag": f"us-gaap:{k}", "filed": "2026-02-01"} for k in metrics}
    return {"period_end": period_end, "metrics": metrics, "sources": sources}


def _doc(*, history=None, research=None, price=100.0, cik=CIK):
    # As-of cutoff is after the synthetic filing dates (2026-02-01) so the
    # filing/as-of cutoff filter (Milestone 7.5.6 review) admits them; facts
    # filed after the cutoff are excluded by design and tested separately below.
    return {
        "ticker": "TST",
        "as_of": "2026-06-01",
        "market": {"price": price, "price_currency": "USD", "cik": cik},
        "financial_package": {
            "company_inputs": {
                "cik": str(cik),
                "ticker": "TST",
                "reporting_currency": "USD",
                "unit": "USD_m",
                "history": history or [],
                "actuals": {},
                "facts": {},
                "source_urls": {"companyfacts": URL if cik == CIK else f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"},
            }
        },
        "research": research or {},
    }


def _payer_facts(dps_by_year=None, totals=True):
    dps_by_year = dps_by_year or {2022: 1.0, 2023: 1.1, 2024: 1.1}
    facts = {
        "us-gaap": {
            "CommonStockDividendsPerShareDeclared": {
                "label": "Common Stock, Dividends, Per Share, Declared",
                "units": {"USD/shares": [_annual_row(f"{y}-12-31", f"{y}-01-01", v) for y, v in sorted(dps_by_year.items())]},
            },
            "PaymentsForRepurchaseOfCommonStock": {
                "label": "Payments for Repurchase of Common Stock",
                "units": {"USD": [_annual_row("2024-12-31", "2024-01-01", 500_000_000)]},
            },
            "WeightedAverageNumberOfDilutedSharesOutstanding": {
                "label": "Weighted Average Number of Diluted Shares Outstanding",
                "units": {"shares": [_annual_row(f"{y}-12-31", f"{y}-01-01", 100_000_000) for y in sorted(dps_by_year)]},
            },
        }
    }
    if totals:
        facts["us-gaap"]["PaymentsOfDividends"] = {
            "label": "Payments of Dividends",
            "units": {"USD": [_annual_row(f"{y}-12-31", f"{y}-01-01", int(v * 100_000_000)) for y, v in sorted(dps_by_year.items())]},
        }
    return facts


def _shareholder_analysis(*, price=100.0, value_ps=100.0, share_dilution_pct=0.0, dividend_yield=None, extra=None):
    shares = 100.0
    wacc, tg = 0.08, 0.0
    fcff_year = value_ps * shares * wacc
    rows = []
    for k in range(5):
        row = {
            "year": k + 1,
            "fcff": fcff_year,
            "nopat": fcff_year * 0.8,
            "depreciation_amortization": fcff_year * 0.2,
            "revenue": 100.0 * (1.02**k),
        }
        if share_dilution_pct is not None:
            row["share_dilution_pct"] = share_dilution_pct
        rows.append(row)
    df = [(1 + wacc) ** (k + 1) for k in range(5)]
    tv = fcff_year * (1 + tg) / (wacc - tg)
    ev = sum(fcff_year / df[k] for k in range(5)) + tv / df[-1]
    analysis = {
        "valuation": {
            "price": price,
            "base_value_per_share": value_ps,
            "forecast": {"rows": rows},
            "methods": [
                {
                    "template_id": "consolidated_fcff_dcf",
                    "calculations": {
                        "equity_bridge": {"enterprise_value": ev, "equity_value": ev, "diluted_shares": shares, "value_per_share": value_ps},
                        "discounting": {"discount_factors": df, "terminal_value": tv},
                    },
                }
            ],
            "cost_of_capital": {"wacc": wacc, "terminal_growth": tg},
            "valuation_currency": "USD",
        },
        "confidence": {"confidence_label": "high"},
        "eligibility": {"valuation_available": True, "point_estimate_publishable": True, "eligible_for_valuation_driven_allocation": True},
        "market": {"price": price, "price_currency": "USD"},
    }
    if dividend_yield is not None:
        analysis["dividend_yield"] = dividend_yield
    if extra:
        analysis.update(extra)
    return analysis


class ClassificationTests(unittest.TestCase):
    def test_verified_payer_with_reported_dps_and_buybacks_not_in_yield(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_cache(tmp, _payer_facts())
            history = [
                _history_entry("2022-12-31", {"revenue": 1000.0, "dividends_paid": 100.0, "buybacks": 300.0, "diluted_shares": 100.0}),
                _history_entry("2023-12-31", {"revenue": 1100.0, "dividends_paid": 110.0, "buybacks": 400.0, "diluted_shares": 100.0}),
                _history_entry("2024-12-31", {"revenue": 1200.0, "dividends_paid": 110.0, "buybacks": 500.0, "diluted_shares": 100.0}),
            ]
            ev = extract_distribution_evidence(_doc(history=history), cache_root=tmp)
            self.assertEqual(ev["state"], "payer_with_forecast_evidence")
            self.assertEqual(ev["classification_basis"], "multi_year_ordinary_dividend_history_conditional_hold_current_dps")
            forecast = ev["forecast"]
            self.assertIsNotNone(forecast)
            # Latest reported annual DPS 1.10 on price 100 -> 1.1% simple cash yield.
            # The $500m buyback is evidence only and must not enter the yield.
            self.assertAlmostEqual(forecast["annual_ordinary_dps"], 1.10, places=9)
            self.assertAlmostEqual(forecast["annual_yield_on_initial_price"], 0.011, places=9)
            self.assertTrue(forecast["conditional"])
            self.assertFalse(forecast["explicit"])
            self.assertIsNone(forecast["growth_assumption"])
            self.assertFalse(forecast["buybacks_included_in_yield"])
            self.assertIn("simple_additivity", forecast["timing_convention"])
            # Provenance: companyfacts cache record carries URL/tag/period/unit/form.
            dps_rec = forecast["annual_ordinary_dps_source"]
            self.assertEqual(dps_rec["source_type"], "companyfacts_cache")
            self.assertEqual(dps_rec["tag"], "us-gaap:CommonStockDividendsPerShareDeclared")
            self.assertEqual(dps_rec["period_end"], "2024-12-31")
            self.assertEqual(dps_rec["unit"], "USD/shares")
            self.assertEqual(dps_rec["form"], "10-K")
            self.assertEqual(dps_rec["source_url"], URL)
            self.assertEqual(ev["sources"]["companyfacts_url"], URL)
            self.assertEqual(ev["sources"]["document_cik"], CIK)
            self.assertIsNotNone(ev["sources"]["companyfacts_cache_file"])

    def test_history_only_payer_derived_dps(self):
        with tempfile.TemporaryDirectory() as tmp:
            history = [_history_entry(f"{y}-12-31", {"revenue": 1000.0, "dividends_paid": div, "diluted_shares": 100.0}) for y, div in ((2022, 100.0), (2023, 110.0), (2024, 110.0))]
            ev = extract_distribution_evidence(_doc(history=history), cache_root=tmp)
            self.assertEqual(ev["state"], "payer_with_forecast_evidence")
            derived = [r for r in ev["dividends"]["derived_annual_dps"] if r["period_end"] == "2024-12-31"]
            self.assertEqual(len(derived), 1)
            self.assertEqual(derived[0]["value_kind"], "derived_total_dividends_divided_by_diluted_shares")
            self.assertAlmostEqual(ev["forecast"]["annual_ordinary_dps"], 1.10, places=9)
            self.assertAlmostEqual(ev["forecast"]["annual_yield_on_initial_price"], 0.011, places=9)

    def test_explicit_continue_policy_with_single_year(self):
        # Superseded expectation (Milestone 7.5.6 review): analyst/AI research
        # prose no longer qualifies as issuer policy.  The continue-policy
        # statement must come from an issuer filing excerpt (kind=filing_excerpt),
        # mirroring the production MU evidence shape.
        with tempfile.TemporaryDirectory() as tmp:
            _write_cache(tmp, _payer_facts(dps_by_year={2024: 2.0}))
            doc = _doc()
            doc["evidence"] = [
                {
                    "kind": "filing_excerpt",
                    "provider": "SEC EDGAR",
                    "text": "We currently expect quarterly dividends to continue in future periods and aim to grow our dividend payments over time, subject to Board approval.",
                }
            ]
            ev = extract_distribution_evidence(doc, cache_root=tmp)
            self.assertEqual(ev["state"], "payer_with_forecast_evidence")
            self.assertEqual(ev["classification_basis"], "explicit_management_dividend_continue_policy_conditional_hold_current_dps")
            self.assertAlmostEqual(ev["forecast"]["annual_ordinary_dps"], 2.0, places=9)
            # "aims to grow" is not quantified: no growth is extrapolated.
            self.assertIsNone(ev["forecast"]["growth_assumption"])

    def test_payer_without_forecast_evidence_insufficient(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_cache(tmp, _payer_facts(dps_by_year={2024: 1.0}))
            ev = extract_distribution_evidence(_doc(), cache_root=tmp)
            self.assertEqual(ev["state"], "payer_insufficient_forecast_evidence")
            self.assertIsNone(ev["forecast"])
            self.assertTrue(ev["is_payer_evidence"])

    def test_two_year_payer_insufficient(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_cache(tmp, _payer_facts(dps_by_year={2024: 1.0, 2025: 1.1}))
            ev = extract_distribution_evidence(_doc(), cache_root=tmp)
            self.assertEqual(ev["state"], "payer_insufficient_forecast_evidence")
            self.assertEqual(ev["dividends"]["positive_annual_periods"], ["2024-12-31", "2025-12-31"])

    def test_special_only_not_extrapolated(self):
        with tempfile.TemporaryDirectory() as tmp:
            facts = {
                "us-gaap": {
                    "SpecialDividendPayment": {
                        "label": "Special Dividend Payment",
                        "units": {"USD": [_annual_row("2024-12-31", "2024-01-01", 1_000_000_000)]},
                    }
                }
            }
            _write_cache(tmp, facts)
            ev = extract_distribution_evidence(_doc(), cache_root=tmp)
            self.assertEqual(ev["state"], "payer_insufficient_forecast_evidence")
            self.assertEqual(ev["classification_basis"], "special_dividends_only_not_extrapolated")
            self.assertIsNone(ev["forecast"])
            self.assertEqual(len(ev["dividends"]["special_dividend_records"]), 1)

    def test_special_alongside_ordinary_not_in_forecast_dps(self):
        with tempfile.TemporaryDirectory() as tmp:
            facts = _payer_facts(dps_by_year={2022: 1.0, 2023: 1.0, 2024: 1.0})
            facts["us-gaap"]["SpecialDividendPayment"] = {
                "label": "Special Dividend Payment",
                "units": {"USD": [_annual_row("2024-12-31", "2024-01-01", 5_000_000_000)]},
            }
            _write_cache(tmp, facts)
            ev = extract_distribution_evidence(_doc(), cache_root=tmp)
            self.assertEqual(ev["state"], "payer_with_forecast_evidence")
            self.assertAlmostEqual(ev["forecast"]["annual_ordinary_dps"], 1.0, places=9)
            self.assertTrue(ev["forecast"]["special_dividends_excluded"])
            self.assertEqual(len(ev["dividends"]["special_dividend_records"]), 1)

    def test_verified_non_payer_explicit_no_dividend(self):
        # Issuer filing disclosure (not analyst prose) is required for the
        # explicit no-dividend route under the stricter review rules.
        with tempfile.TemporaryDirectory() as tmp:
            history = [_history_entry(f"{y}-12-31", {"revenue": 1000.0, "dividends_paid": 0.0, "buybacks": 100.0}) for y in (2022, 2023, 2024)]
            doc = _doc(history=history)
            doc["evidence"] = [{"kind": "filing_excerpt", "provider": "SEC EDGAR", "text": "The Company does not currently pay dividends and has no present intention to declare dividends."}]
            ev = extract_distribution_evidence(doc, cache_root=tmp)
            self.assertEqual(ev["state"], "verified_non_payer")
            self.assertEqual(ev["classification_basis"], "explicit_no_dividend_disclosure")
            self.assertIsNone(ev["forecast"])

    def test_verified_non_payer_explicit_zero_periods(self):
        with tempfile.TemporaryDirectory() as tmp:
            facts = {
                "us-gaap": {
                    "PaymentsOfDividends": {
                        "label": "Payments of Dividends",
                        "units": {"USD": [_annual_row(f"{y}-12-31", f"{y}-01-01", 0) for y in (2022, 2023, 2024)]},
                    },
                    "PaymentsForRepurchaseOfCommonStock": {
                        "label": "Payments for Repurchase of Common Stock",
                        "units": {"USD": [_annual_row(f"{y}-12-31", f"{y}-01-01", 100_000_000) for y in (2022, 2023, 2024)]},
                    },
                }
            }
            _write_cache(tmp, facts)
            ev = extract_distribution_evidence(_doc(), cache_root=tmp)
            self.assertEqual(ev["state"], "verified_non_payer")
            self.assertEqual(ev["classification_basis"], "verified_zero_ordinary_dividends_complete_recent_annual_periods")

    def test_verified_non_payer_complete_dataset_no_dividend_tag(self):
        with tempfile.TemporaryDirectory() as tmp:
            facts = {
                "us-gaap": {
                    "PaymentsForRepurchaseOfCommonStock": {
                        "label": "Payments for Repurchase of Common Stock",
                        "units": {"USD": [_annual_row(f"{y}-12-31", f"{y}-01-01", 100_000_000) for y in (2022, 2023, 2024)]},
                    },
                    "NetCashProvidedByUsedInOperatingActivities": {
                        "label": "Net Cash Provided by Operating Activities",
                        "units": {"USD": [_annual_row(f"{y}-12-31", f"{y}-01-01", 900_000_000) for y in (2022, 2023, 2024)]},
                    },
                }
            }
            _write_cache(tmp, facts)
            history = [_history_entry(f"{y}-12-31", {"revenue": 1000.0, "buybacks": 100.0, "diluted_shares": 100.0}) for y in (2022, 2023, 2024)]
            ev = extract_distribution_evidence(_doc(history=history), cache_root=tmp)
            self.assertEqual(ev["state"], "verified_non_payer")
            self.assertEqual(ev["classification_basis"], "complete_companyfacts_no_ordinary_dividend_tag_no_dividend_references")

    def test_missing_data_remains_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            ev = extract_distribution_evidence(_doc(), cache_root=tmp)
            self.assertEqual(ev["state"], "missing_evidence")
            self.assertIsNone(ev["forecast"])
            # Buyback history alone, with no companyfacts body, is still missing
            # dividend evidence (absence is not a verified zero).
            history = [_history_entry(f"{y}-12-31", {"revenue": 1000.0, "buybacks": 100.0}) for y in (2022, 2023, 2024)]
            ev2 = extract_distribution_evidence(_doc(history=history), cache_root=tmp)
            self.assertEqual(ev2["state"], "missing_evidence")

    def test_wrong_cik_body_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_cache(tmp, _payer_facts(), cik=9999999, url=URL)
            ev = extract_distribution_evidence(_doc(), cache_root=tmp)
            self.assertEqual(ev["state"], "missing_evidence")


class IntegrationTests(unittest.TestCase):
    def _payer_history(self):
        return [_history_entry(f"{y}-12-31", {"revenue": 1000.0, "dividends_paid": div, "buybacks": 500.0, "diluted_shares": 100.0}) for y, div in ((2022, 100.0), (2023, 110.0), (2024, 110.0))]

    def _doc_with_history(self, history):
        return {
            "financial_package": {
                "company_inputs": {"cik": str(CIK), "ticker": "TST", "reporting_currency": "USD", "unit": "USD_m", "history": history, "actuals": {}, "facts": {}, "source_urls": {"companyfacts": URL}}
            }
        }

    def test_verified_non_payer_zero_yield_integration(self):
        with tempfile.TemporaryDirectory() as tmp:
            history = [_history_entry(f"{y}-12-31", {"revenue": 1000.0, "dividends_paid": 0.0, "buybacks": 100.0}) for y in (2022, 2023, 2024)]
            extra = self._doc_with_history(history)
            # Issuer filing excerpt + as-of cutoff aligned with synthetic filing
            # dates (stricter current-evidence rules supersede the analyst-prose shape).
            extra["as_of"] = "2026-06-01"
            extra["evidence"] = [{"kind": "filing_excerpt", "provider": "SEC EDGAR", "text": "The Company does not currently pay dividends."}]
            analysis = _shareholder_analysis(extra=extra)
            inputs = extract_valuation_inputs(analysis, cache_root=tmp)
            self.assertEqual(inputs["distribution_state"], "verified_non_payer")
            self.assertEqual(inputs["distribution_basis"], "verified_non_payer")
            self.assertEqual(inputs["dividend_yield"], 0.0)
            self.assertTrue(inputs["distribution_available"])
            scenarios = investment_return_scenarios(analysis, cache_root=tmp)
            self.assertEqual(scenarios["canonical_return_basis"], "verified_total_return")
            self.assertEqual(scenarios["distribution_yield_used"], 0.0)
            # Numeric central equals the price-only builder (zero yield adds nothing).
            price_only = investment_return_scenarios(_shareholder_analysis(), cache_root=tmp)
            self.assertEqual(price_only["canonical_return_basis"], "price_only_return")
            self.assertAlmostEqual(scenarios["expected_return_annual"], price_only["expected_return_annual"], places=9)

    def test_evidenced_payer_yield_buyback_not_double_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            extra = self._doc_with_history(self._payer_history())
            analysis = _shareholder_analysis(share_dilution_pct=-0.02, extra=extra)
            inputs = extract_valuation_inputs(analysis, cache_root=tmp)
            self.assertEqual(inputs["distribution_state"], "payer_with_forecast_evidence")
            self.assertEqual(inputs["distribution_basis"], "evidenced_conditional_dividend_policy")
            self.assertFalse(inputs["distribution_explicit"])
            self.assertAlmostEqual(inputs["dividend_yield"], 0.011, places=9)
            self.assertTrue(inputs["buybacks_represented_in_dcf_share_forecast"])
            self.assertIn("never added as a dividend yield", inputs["buyback_tracking_note"])
            scenarios = investment_return_scenarios(analysis, cache_root=tmp)
            self.assertEqual(scenarios["canonical_return_basis"], "conditional_total_return")
            row = scenarios["horizons"]["5"]
            # Distribution component is exactly the evidenced yield (no buyback yield added).
            self.assertAlmostEqual(row["distribution_yield_annual"], 0.011, places=9)
            bounded = bounded_expected_return(scenarios)
            self.assertTrue(bounded["available"])
            self.assertEqual(bounded["canonical_return_basis"], "conditional_total_return")

    def test_payer_without_dcf_share_forecast_no_fabricated_buyback_yield(self):
        with tempfile.TemporaryDirectory() as tmp:
            extra = self._doc_with_history(self._payer_history())
            analysis = _shareholder_analysis(share_dilution_pct=None, extra=extra)
            inputs = extract_valuation_inputs(analysis, cache_root=tmp)
            self.assertFalse(inputs["buybacks_represented_in_dcf_share_forecast"])
            self.assertIn("not fabricated into a yield", inputs["buyback_tracking_note"])
            self.assertAlmostEqual(inputs["dividend_yield"], 0.011, places=9)

    def test_explicit_dividend_yield_override_retained(self):
        with tempfile.TemporaryDirectory() as tmp:
            history = [_history_entry(f"{y}-12-31", {"revenue": 1000.0, "dividends_paid": 0.0}) for y in (2022, 2023, 2024)]
            extra = self._doc_with_history(history)
            extra["as_of"] = "2026-06-01"
            extra["evidence"] = [{"kind": "filing_excerpt", "provider": "SEC EDGAR", "text": "The Company does not currently pay dividends."}]
            analysis = _shareholder_analysis(dividend_yield=0.025, extra=extra)
            inputs = extract_valuation_inputs(analysis, cache_root=tmp)
            self.assertEqual(inputs["dividend_yield"], 0.025)
            self.assertEqual(inputs["distribution_basis"], "reported_distribution")
            self.assertEqual(inputs["distribution_state"], "verified_non_payer")
            scenarios = investment_return_scenarios(analysis, cache_root=tmp)
            self.assertEqual(scenarios["canonical_return_basis"], "verified_total_return")
            self.assertAlmostEqual(scenarios["horizons"]["5"]["distribution_yield_annual"], 0.025, places=9)

    def test_insufficient_and_missing_stay_price_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing_inputs = extract_valuation_inputs(_shareholder_analysis(), cache_root=tmp)
            self.assertEqual(missing_inputs["distribution_state"], "missing_evidence")
            self.assertIsNone(missing_inputs["dividend_yield"])
            self.assertFalse(missing_inputs["distribution_available"])
            history = [_history_entry("2024-12-31", {"revenue": 1000.0, "dividends_paid": 110.0, "diluted_shares": 100.0})]
            analysis = _shareholder_analysis(extra=self._doc_with_history(history))
            inputs = extract_valuation_inputs(analysis, cache_root=tmp)
            self.assertEqual(inputs["distribution_state"], "payer_insufficient_forecast_evidence")
            self.assertIsNone(inputs["dividend_yield"])
            scenarios = investment_return_scenarios(analysis, cache_root=tmp)
            self.assertEqual(scenarios["canonical_return_basis"], "price_only_return")

    def test_simple_additivity_timing_memo(self):
        # Price 100, yield 3%, 5y: simple additivity -> +15% cumulative distributions.
        with tempfile.TemporaryDirectory() as tmp:
            analysis = _shareholder_analysis(price=100.0, value_ps=100.0, dividend_yield=0.03)
            inputs = extract_valuation_inputs(analysis, cache_root=tmp)
            row = scenario_return(inputs, 5, 0.5)
            self.assertTrue(row["available"])
            self.assertAlmostEqual(row["distribution_return_central"], 0.15, places=9)
            self.assertAlmostEqual(row["price_return_total_central"], 0.0, places=9)
            self.assertAlmostEqual(row["cumulative_return_central"], 0.15, places=9)
            self.assertAlmostEqual(row["annualized_return_central"], 1.15**0.2 - 1.0, places=6)


def _interim_row(end, start, val, filed):
    return {"end": end, "start": start, "val": val, "form": "10-Q", "filed": filed, "fp": "Q1", "accn": "0001234567-26-000002"}


def _issuer_excerpt(text):
    return {"kind": "filing_excerpt", "provider": "SEC EDGAR", "text": text}


class DistributionRigorTests(unittest.TestCase):
    """Milestone 7.5.6 independent-review rigor: cutoff, interim, specials-in-totals,
    issuer-policy provenance, splits/ADS/FX, price-currency match, initiation/suspension."""

    def test_facts_filed_after_cutoff_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            facts = _payer_facts(dps_by_year={2022: 1.0, 2023: 1.1, 2024: 1.1})
            for tag in facts["us-gaap"].values():
                for rows in tag["units"].values():
                    for row in rows:
                        row["filed"] = "2027-01-15"  # after the 2026-06-01 as-of cutoff
            _write_cache(tmp, facts)
            ev = extract_distribution_evidence(_doc(), cache_root=tmp)
            self.assertEqual(ev["state"], "missing_evidence")
            self.assertGreater(ev["current_evidence"]["facts_excluded_after_cutoff_count"], 0)
            self.assertEqual(ev["dividends"]["positive_annual_periods"], [])

    def test_stale_annual_evidence_insufficient(self):
        with tempfile.TemporaryDirectory() as tmp:
            facts = _payer_facts(dps_by_year={2019: 1.0, 2020: 1.0, 2021: 1.0})
            for tag in facts["us-gaap"].values():
                for rows in tag["units"].values():
                    for row in rows:
                        row["filed"] = "2022-02-01"
            _write_cache(tmp, facts)
            ev = extract_distribution_evidence(_doc(), cache_root=tmp)
            self.assertTrue(ev["current_evidence"]["annual_is_stale"])
            self.assertEqual(ev["state"], "payer_insufficient_forecast_evidence")
            self.assertEqual(ev["classification_basis"], "stale_annual_dividend_evidence")

    def test_interim_continuity_upgrades_two_year_payer(self):
        with tempfile.TemporaryDirectory() as tmp:
            facts = _payer_facts(dps_by_year={2024: 1.0, 2025: 1.1})
            quarters = [
                ("2025-03-31", "2025-01-01", "2025-05-01"),
                ("2025-06-30", "2025-04-01", "2025-08-01"),
                ("2025-09-30", "2025-07-01", "2025-11-01"),
                ("2025-12-31", "2025-10-01", "2026-02-01"),
                ("2026-03-31", "2026-01-01", "2026-05-01"),
            ]
            facts["us-gaap"]["CommonStockDividendsPerShareDeclared"]["units"]["USD/shares"] += [_interim_row(e, s, 0.275, f) for e, s, f in quarters]
            _write_cache(tmp, facts)
            ev = extract_distribution_evidence(_doc(), cache_root=tmp)
            self.assertTrue(ev["dividends"]["interim_continuity"]["qualifies"])
            self.assertEqual(ev["state"], "payer_with_forecast_evidence")
            self.assertEqual(ev["classification_basis"], "interim_dividend_continuity_conditional_hold_current_dps")
            self.assertAlmostEqual(ev["forecast"]["annual_ordinary_dps"], 1.1, places=9)

    def test_interim_annualized_forecast_when_annual_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            facts = _payer_facts(dps_by_year={2020: 1.0, 2021: 1.0, 2022: 1.0})
            for tag in facts["us-gaap"].values():
                for rows in tag["units"].values():
                    for row in rows:
                        row["filed"] = "2023-02-01"
            quarters = [
                ("2025-06-30", "2025-04-01", "2025-08-01"),
                ("2025-09-30", "2025-07-01", "2025-11-01"),
                ("2025-12-31", "2025-10-01", "2026-02-01"),
                ("2026-03-31", "2026-01-01", "2026-05-01"),
            ]
            facts["us-gaap"]["CommonStockDividendsPerShareDeclared"]["units"]["USD/shares"] += [_interim_row(e, s, 0.5, f) for e, s, f in quarters]
            _write_cache(tmp, facts)
            ev = extract_distribution_evidence(_doc(), cache_root=tmp)
            self.assertEqual(ev["state"], "payer_with_forecast_evidence")
            self.assertTrue(ev["forecast"]["forecast_dps_from_interim_annualized"])
            self.assertAlmostEqual(ev["forecast"]["annual_ordinary_dps"], 2.0, places=9)

    def test_special_embedded_in_broad_total_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            facts = {
                "us-gaap": {
                    "PaymentsOfDividends": {
                        "label": "Payments of Dividends",
                        "units": {"USD": [_annual_row(f"{y}-12-31", f"{y}-01-01", 150_000_000) for y in (2022, 2023, 2024)]},
                    },
                    "SpecialDividendPayment": {
                        "label": "Special Dividend Payment",
                        "units": {"USD": [_annual_row(f"{y}-12-31", f"{y}-01-01", 50_000_000) for y in (2022, 2023, 2024)]},
                    },
                    "WeightedAverageNumberOfDilutedSharesOutstanding": {
                        "label": "Weighted Average Number of Diluted Shares Outstanding",
                        "units": {"shares": [_annual_row(f"{y}-12-31", f"{y}-01-01", 100_000_000) for y in (2022, 2023, 2024)]},
                    },
                }
            }
            _write_cache(tmp, facts)
            ev = extract_distribution_evidence(_doc(), cache_root=tmp)
            latest_total = ev["dividends"]["annual_ordinary_totals"][-1]
            self.assertEqual(latest_total["dividend_total_scope"], "broad_total_including_possible_specials")
            self.assertEqual(latest_total["ordinary_adjusted_value"], 100_000_000)
            self.assertEqual(ev["state"], "payer_with_forecast_evidence")
            # Derived DPS uses the ordinary (special-removed) total: 100m / 100m shares.
            self.assertAlmostEqual(ev["forecast"]["annual_ordinary_dps"], 1.0, places=9)
            self.assertEqual(len(ev["dividends"]["special_adjustments_to_broad_totals"]), 3)

    def test_analyst_policy_prose_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_cache(tmp, _payer_facts(dps_by_year={2024: 2.0}))
            research = {
                "management_guidance_and_accuracy": {"claims": [{"statement": "Management expects quarterly dividends to continue and aims to grow payments over time, subject to board approval."}]}
            }
            ev = extract_distribution_evidence(_doc(research=research), cache_root=tmp)
            self.assertEqual(ev["policy_text"]["continue_policy"], [])
            self.assertTrue(ev["policy_text"]["analyst_policy_references"])
            self.assertEqual(ev["state"], "payer_insufficient_forecast_evidence")

    def test_split_adjusted_dps(self):
        with tempfile.TemporaryDirectory() as tmp:
            facts = _payer_facts(dps_by_year={2022: 10.0, 2023: 10.0, 2024: 10.0})
            _write_cache(tmp, facts)
            doc = _doc()
            doc["corporate_actions"] = [{"type": "split", "ratio": 10.0, "effective_date": "2025-06-01"}]
            ev = extract_distribution_evidence(doc, cache_root=tmp)
            # Pre-split DPS of 10.0 is 1.0 per current (post-split) share.
            self.assertAlmostEqual(ev["forecast"]["annual_ordinary_dps_split_adjusted_value"], 1.0, places=9)
            self.assertAlmostEqual(ev["forecast"]["annual_ordinary_dps"], 1.0, places=9)
            self.assertAlmostEqual(ev["forecast"]["annual_yield_on_initial_price"], 0.01, places=9)

    def test_ads_fx_conversion(self):
        with tempfile.TemporaryDirectory() as tmp:
            facts = {
                "us-gaap": {
                    "CommonStockDividendsPerShareDeclared": {
                        "label": "Common Stock, Dividends, Per Share, Declared",
                        "units": {"EUR/shares": [_annual_row(f"{y}-12-31", f"{y}-01-01", 5.0) for y in (2022, 2023, 2024)]},
                    },
                    "PaymentsOfOrdinaryDividends": {
                        "label": "Payments of Ordinary Dividends",
                        "units": {"EUR": [_annual_row(f"{y}-12-31", f"{y}-01-01", 500_000_000) for y in (2022, 2023, 2024)]},
                    },
                }
            }
            _write_cache(tmp, facts)
            doc = _doc()
            doc["fx_translation"] = {"rate": 1.2, "operation": "multiply", "label": "USD per EUR"}
            doc["ads_ratio_estimate"] = {"ratio": 2.0}
            ev = extract_distribution_evidence(doc, cache_root=tmp)
            self.assertEqual(ev["state"], "payer_with_forecast_evidence")
            # 5 EUR * 1.2 USD/EUR * 2 ordinary shares per ADS = 12 USD per ADS.
            self.assertAlmostEqual(ev["forecast"]["annual_ordinary_dps"], 12.0, places=9)
            self.assertAlmostEqual(ev["forecast"]["annual_yield_on_initial_price"], 0.12, places=9)

    def test_price_currency_mismatch_yield_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_cache(tmp, _payer_facts())
            doc = _doc()
            doc["valuation"] = {"valuation_currency": "USD"}
            doc["market"] = {"price": 100.0, "price_currency": "EUR"}
            ev = extract_distribution_evidence(doc, cache_root=tmp)
            self.assertEqual(ev["state"], "payer_with_forecast_evidence")
            self.assertIsNone(ev["forecast"]["annual_yield_on_initial_price"])
            self.assertIn("price_currency_mismatch", ev["forecast"]["yield_basis_note"])

    def test_suspension_blocks_forecast(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_cache(tmp, _payer_facts())
            doc = _doc()
            doc["evidence"] = [_issuer_excerpt("The Board announced that the dividend was suspended until further notice.")]
            # A suspended buyback program alone must not trigger this (adjacent-dividend patterns).
            doc["evidence"].append(_issuer_excerpt("Our share repurchase program may be suspended at any time at our discretion."))
            suspension_excerpts = " ".join(h["text"] for h in doc["evidence"])
            self.assertIn("dividend was suspended", suspension_excerpts)
            ev = extract_distribution_evidence(doc, cache_root=tmp)
            self.assertEqual(ev["state"], "payer_insufficient_forecast_evidence")
            self.assertEqual(ev["classification_basis"], "issuer_dividend_suspension_contradiction")
            self.assertTrue(ev["dividends"]["suspension_evidence"])

    def test_initiation_contradicts_verified_non_payer(self):
        with tempfile.TemporaryDirectory() as tmp:
            facts = {
                "us-gaap": {
                    "NetCashProvidedByUsedInOperatingActivities": {
                        "label": "Net Cash Provided by Operating Activities",
                        "units": {"USD": [_annual_row(f"{y}-12-31", f"{y}-01-01", 900_000_000) for y in (2022, 2023, 2024)]},
                    },
                }
            }
            _write_cache(tmp, facts)
            doc = _doc()
            doc["evidence"] = [_issuer_excerpt("The Board declared its first dividend of $0.25 per share.")]
            ev = extract_distribution_evidence(doc, cache_root=tmp)
            self.assertNotEqual(ev["state"], "verified_non_payer")
            self.assertEqual(ev["dividends"]["initiation_evidence"] != [], True)

    def test_verified_non_payer_stale_complete_dataset_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            facts = {
                "us-gaap": {
                    "NetCashProvidedByUsedInOperatingActivities": {
                        "label": "Net Cash Provided by Operating Activities",
                        "units": {"USD": [_annual_row(f"{y}-12-31", f"{y}-01-01", 900_000_000, filed="2023-02-01") for y in (2020, 2021, 2022)]},
                    },
                }
            }
            _write_cache(tmp, facts)
            ev = extract_distribution_evidence(_doc(), cache_root=tmp)
            self.assertEqual(ev["state"], "missing_evidence")

    def test_interim_positive_contradicts_verified_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            facts = {
                "us-gaap": {
                    "PaymentsOfDividends": {
                        "label": "Payments of Dividends",
                        "units": {"USD": [_annual_row(f"{y}-12-31", f"{y}-01-01", 0) for y in (2022, 2023, 2024)]},
                    },
                    "CommonStockDividendsPerShareDeclared": {
                        "label": "Common Stock, Dividends, Per Share, Declared",
                        "units": {"USD/shares": [_interim_row("2025-03-31", "2025-01-01", 0.25, "2025-05-01")]},
                    },
                }
            }
            _write_cache(tmp, facts)
            ev = extract_distribution_evidence(_doc(), cache_root=tmp)
            self.assertNotEqual(ev["state"], "verified_non_payer")
            self.assertEqual(ev["state"], "payer_insufficient_forecast_evidence")

    def test_multiyear_forecast_is_conditional_scenario_not_continuity_proof(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_cache(tmp, _payer_facts(dps_by_year={2022: 1.0, 2023: 1.0, 2024: 1.0}))
            ev = extract_distribution_evidence(_doc(), cache_root=tmp)
            self.assertEqual(ev["state"], "payer_with_forecast_evidence")
            self.assertTrue(ev["forecast"]["conditional"])
            self.assertFalse(ev["forecast"]["continuity_proof"])
            self.assertEqual(ev["forecast"]["forecast_kind"], "conditional_scenario_hold_current_dps_not_continuity_proof")


class RealDocumentTests(unittest.TestCase):
    def _load(self, name):
        path = Path(f".cache/reports/research/{name}")
        if not path.exists():
            self.skipTest(f"real document {name} not present")
        doc = json.loads(path.read_text())
        return doc["results"][0] if isinstance(doc.get("results"), list) and doc["results"] else doc

    def test_baseline_documents(self):
        expectations = {
            # Superseded (7.5.6 review): interim declarations now count toward
            # classification — GOOG has two positive annual years plus sustained
            # quarterly declarations through 2026, giving a conditional forecast.
            "goog.json": ("payer_with_forecast_evidence", 0.83),
            "nvda.json": ("payer_with_forecast_evidence", 0.04),
            "NFLX_72g2.json": ("verified_non_payer", None),
            "ADBE_72g.json": ("verified_non_payer", None),
            "mu.json": ("payer_with_forecast_evidence", 0.53),
        }
        for name, (state, dps) in expectations.items():
            with self.subTest(name=name):
                doc = self._load(name)
                ev = extract_distribution_evidence(doc)
                self.assertEqual(ev["state"], state, ev["classification_basis"])
                if dps is not None:
                    self.assertAlmostEqual(ev["forecast"]["annual_ordinary_dps"], dps, places=6)
                    self.assertGreater(ev["forecast"]["annual_yield_on_initial_price"], 0.0)
                else:
                    self.assertIsNone(ev["forecast"])

    def test_wrapper_document_unwrapped(self):
        path = Path(".cache/reports/research/NFLX_72g2.json")
        if not path.exists():
            self.skipTest("frozen NFLX document not present")
        doc = json.loads(path.read_text())
        ev = extract_distribution_evidence(doc)  # wrapper with results[0]
        self.assertEqual(ev["state"], "verified_non_payer")


if __name__ == "__main__":
    unittest.main()
