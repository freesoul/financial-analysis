"""Milestone 7.5.6 WP2: issuer-specific capital-claim evidence recovery tests.

Covers generic filing-text explicit-zero wording, scoped out-of-scope mentions,
SEC companyfacts current-vs-stale explicit zeros, package-level NCI/preferred
corroboration blockers, and peer-bound non-publishability. All offline.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from invest.analysis.financial_reconciliation import (
    _derive_tax_rate_anchors,
    _load_sec_companyfacts_zero_evidence,
    _nci_blocking_tags,
    _preferred_blocking_tags,
    extract_filing_claim_text_evidence,
    extract_sec_companyfacts_zero_evidence_from_facts,
    recompute_equity_bridge_after_claim_recovery,
    recover_frozen_financial_evidence,
)
from invest.analysis.reliability import _compute_claim_bounds
from invest.valuation.data import _to_millions

ROOT = Path(__file__).resolve().parents[2]

COMPLETE_BS_TEXT = (
    "CONSOLIDATED BALANCE SHEETS (In millions) Total assets 1,000 Total liabilities 600 "
    "Stockholders' equity: Common stock $0.01 par value 10 Additional paid-in capital 200 "
    "Retained earnings 190 Accumulated other comprehensive income 0 Total stockholders' equity 400 "
    "Total liabilities and stockholders' equity 1,000 "
    "CONSOLIDATED STATEMENTS OF OPERATIONS Net income 100 "
    "CONSOLIDATED STATEMENTS OF CASH FLOWS Net cash provided by operating activities 120"
)

CUTOFF = datetime(2026, 12, 23, tzinfo=UTC)


def _facts(tag_entries: dict) -> dict:
    return {"us-gaap": {tag: {"units": {unit: entries}} for tag, (unit, entries) in tag_entries.items()}}


def _entry(end, val, filed="2026-10-30", form="10-Q"):
    return {"end": end, "val": val, "accn": "acc-1", "form": form, "filed": filed}


class ExplicitZeroWordingTests(unittest.TestCase):
    def test_asml_cumulative_preference_zero(self):
        text = COMPLETE_BS_TEXT + " No cumulative preference shares have been issued. Each share carries one vote."
        row = extract_filing_claim_text_evidence(text)["preferred_stock"]
        self.assertEqual(row["status"], "explicitly_zero")
        self.assertEqual(row["value_m"], 0.0)
        self.assertIn("cumulative preference shares have been issued", row["snippet"])

    def test_amzn_table_no_shares_issued_or_outstanding(self):
        text = COMPLETE_BS_TEXT + " Stockholders' equity: Preferred stock ($0.01 par value; 500 shares authorized; no shares issued or outstanding) Common stock 10"
        row = extract_filing_claim_text_evidence(text)["preferred_stock"]
        self.assertEqual(row["status"], "explicitly_zero")
        self.assertEqual(row["value_m"], 0.0)

    def test_table_wrapped_multiline_variant(self):
        text = COMPLETE_BS_TEXT + "\nPreferred stock (\n$ 0.01 par value;\n500 shares authorized;\nno shares issued or outstanding)"
        row = extract_filing_claim_text_evidence(text)["preferred_stock"]
        self.assertEqual(row["status"], "explicitly_zero")
        self.assertEqual(row["value_m"], 0.0)

    def test_no_shares_of_cumulative_preference_stock(self):
        row = extract_filing_claim_text_evidence("No shares of cumulative preference stock have been issued.")["preferred_stock"]
        self.assertEqual(row["status"], "explicitly_zero")
        self.assertEqual(row["value_m"], 0.0)


class ScopedAbsenceTests(unittest.TestCase):
    def test_msft_fair_value_investment_mention_is_scoped_absence_not_zero(self):
        text = COMPLETE_BS_TEXT + (" Fair Value Measurements. Our Level 1 investments include U.S. government securities, common and preferred stock, and mutual funds.")
        row = extract_filing_claim_text_evidence(text)["preferred_stock"]
        self.assertEqual(row["status"], "independently_corroborated_absence")
        self.assertIsNone(row["value_m"])
        self.assertNotEqual(row["status"], "explicitly_zero")
        self.assertIn("out-of-scope", row["basis"].lower())
        self.assertIn("not treated as a verified numeric zero", row["basis"])
        self.assertTrue(row["term_outside_equity_section"])
        self.assertFalse(row["term_in_equity_section"])
        self.assertIn("preferred stock", row["snippet"].lower())

    def test_meta_charter_authorization_mention_is_scoped_absence(self):
        text = COMPLETE_BS_TEXT + (
            " Risk factors: our certificate of incorporation authorizes undesignated preferred stock, "
            "the terms of which may be established, and shares of which may be issued, without stockholder approval;"
        )
        row = extract_filing_claim_text_evidence(text)["preferred_stock"]
        self.assertEqual(row["status"], "independently_corroborated_absence")
        self.assertIsNone(row["value_m"])
        self.assertIn("out-of-scope", row["basis"].lower())

    def test_amzn_third_party_minority_mention_is_scoped_absence(self):
        text = COMPLETE_BS_TEXT + (" we hold an indirect minority interest in an entity that is a third-party seller on the marketplace.")
        row = extract_filing_claim_text_evidence(text)["minority_interest"]
        self.assertEqual(row["status"], "independently_corroborated_absence")
        self.assertIsNone(row["value_m"])
        self.assertIn("out-of-scope", row["basis"].lower())
        self.assertIn("not treated as a verified numeric zero", row["basis"])


class PackageBlockingTagTests(unittest.TestCase):
    def test_nonblocking_evidence_does_not_block_absence(self):
        # Equity-including-NCI alone, zero NCI tags, and merely-authorized/zero preferred
        # shares carry no outstanding claim and must not block corroborated absence.
        self.assertEqual(_nci_blocking_tags({"equity_including_nci": 112488.0, "stockholders_equity": 112488.0}), [])
        self.assertEqual(_nci_blocking_tags({"equity_including_nci": 112488.0}), [])
        self.assertEqual(_nci_blocking_tags({"minority_interest": 0.0, "noncontrolling_interest_income": 0.0}), [])
        self.assertEqual(_preferred_blocking_tags({"preferred_stock_shares_authorized": 500.0}), [])
        self.assertEqual(_preferred_blocking_tags({"preferred_stock_shares_outstanding": 0.0}), [])
        self.assertEqual(_preferred_blocking_tags({"preferred_stock": 0.0}), [])

    def test_actual_nci_balance_blocks_absence(self):
        self.assertIn("minority_interest_nonzero", _nci_blocking_tags({"minority_interest": 30.0}))
        self.assertIn("redeemable_noncontrolling_interest_nonzero", _nci_blocking_tags({"redeemable_noncontrolling_interest": 10.0}))
        self.assertIn("noncontrolling_interest_income_nonzero", _nci_blocking_tags({"noncontrolling_interest_income": 5.0}))

    def test_material_equity_difference_blocks_absence(self):
        blockers = _nci_blocking_tags({"equity_including_nci": 430.0, "stockholders_equity": 400.0})
        self.assertIn("equity_including_nci_minus_parent_equity_material", blockers)

    def test_preferred_outstanding_blocks_absence(self):
        self.assertIn("preferred_stock_shares_outstanding_nonzero", _preferred_blocking_tags({"preferred_stock_shares_outstanding": 100.0}))
        self.assertIn("preferred_stock_nonzero", _preferred_blocking_tags({"preferred_stock": 50.0}))


class SecCompanyfactsZeroTests(unittest.TestCase):
    def test_current_preferred_zero_accepted_with_provenance(self):
        facts = _facts(
            {
                "PreferredStockSharesOutstanding": (
                    "shares",
                    [
                        {"end": "2026-06-30", "val": 0, "accn": "0001-26-000026", "fy": 2026, "fp": "Q2", "form": "10-Q", "filed": "2026-07-31"},
                        {"end": "2026-09-30", "val": 0, "accn": "0001-26-000040", "fy": 2026, "fp": "Q3", "form": "10-Q", "filed": "2026-10-30"},
                    ],
                )
            }
        )
        accepted, rejected = extract_sec_companyfacts_zero_evidence_from_facts(facts, cutoff=CUTOFF, source_url="https://data.sec.gov/api/xbrl/companyfacts/CIK0000000001.json")
        self.assertEqual(rejected, [])
        row = accepted["preferred_stock"]
        self.assertEqual(row["status"], "explicitly_zero")
        self.assertEqual(row["value_m"], 0.0)
        self.assertEqual(row["tag"], "PreferredStockSharesOutstanding")
        self.assertEqual(row["period_end"], "2026-09-30")
        self.assertEqual(row["form"], "10-Q")
        self.assertEqual(row["unit"], "shares")
        self.assertIn("PreferredStockSharesOutstanding/shares/2026-09-30", row["locator"])

    def test_stale_preferred_zero_rejected(self):
        for period_end, filed in (("2017-12-31", "2018-02-07"), ("2012-09-30", "2012-10-24")):
            with self.subTest(period_end=period_end):
                facts = _facts(
                    {
                        "PreferredStockSharesOutstanding": (
                            "shares",
                            [{"end": period_end, "val": 0, "accn": "0001-12-000006", "form": "20-F", "filed": filed}],
                        ),
                        "PreferredStockValue": ("USD", [{"end": period_end, "val": 0, "accn": "0001-12-000006", "form": "10-K", "filed": filed}]),
                    }
                )
                accepted, rejected = extract_sec_companyfacts_zero_evidence_from_facts(facts, cutoff=CUTOFF)
                self.assertNotIn("preferred_stock", accepted)
                self.assertTrue(rejected)
                self.assertTrue(all(row["reason"].startswith("stale_zero") for row in rejected))

    def test_latest_nonzero_not_overridden_by_older_zero(self):
        facts = _facts(
            {
                "PreferredStockSharesOutstanding": (
                    "shares",
                    [
                        {"end": "2025-12-31", "val": 0, "accn": "a", "form": "10-K", "filed": "2026-02-06"},
                        {"end": "2026-09-30", "val": 543000000, "accn": "b", "form": "10-Q", "filed": "2026-10-30"},
                    ],
                )
            }
        )
        accepted, rejected = extract_sec_companyfacts_zero_evidence_from_facts(facts, cutoff=CUTOFF)
        self.assertNotIn("preferred_stock", accepted)
        self.assertEqual(rejected[0]["reason"], "latest_entry_before_cutoff_is_nonzero")

    def test_current_minority_zero_accepted_and_stale_rejected(self):
        current = _facts({"MinorityInterest": ("USD", [{"end": "2026-09-30", "val": 0, "accn": "a", "form": "10-Q", "filed": "2026-10-30"}])})
        accepted, _rejected = extract_sec_companyfacts_zero_evidence_from_facts(current, cutoff=CUTOFF)
        self.assertEqual(accepted["minority_interest"]["value_m"], 0.0)

        stale = _facts({"MinorityInterest": ("USD", [{"end": "2018-11-04", "val": 0, "accn": "a", "form": "10-K", "filed": "2018-12-21"}])})
        accepted, rejected = extract_sec_companyfacts_zero_evidence_from_facts(stale, cutoff=CUTOFF)
        self.assertNotIn("minority_interest", accepted)
        self.assertEqual(rejected[0]["reason"].split(":")[0], "stale_zero_period_before_window_start")

    def test_future_entry_after_cutoff_ignored(self):
        facts = _facts({"PreferredStockSharesOutstanding": ("shares", [{"end": "2027-03-31", "val": 0, "accn": "a", "form": "10-Q", "filed": "2027-04-30"}])})
        accepted, rejected = extract_sec_companyfacts_zero_evidence_from_facts(facts, cutoff=CUTOFF)
        self.assertEqual(accepted, {})
        self.assertEqual(rejected, [])

    def test_loader_reads_cached_companyfacts_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            url = "https://data.sec.gov/api/xbrl/companyfacts/CIK0000000123.json"
            (root / "meta.json").write_text(json.dumps({"url": url}), encoding="utf-8")
            (root / "meta.body").write_text(
                json.dumps(
                    {
                        "cik": 123,
                        "facts": _facts({"PreferredStockValue": ("USD", [{"end": "2026-11-01", "val": 0, "accn": "acc-1", "form": "10-K", "filed": "2026-12-16"}])}),
                    }
                ),
                encoding="utf-8",
            )
            accepted, rejected, source_url = _load_sec_companyfacts_zero_evidence(root, "123", CUTOFF)
            self.assertEqual(source_url, url)
            self.assertEqual(rejected, [])
            self.assertEqual(accepted["preferred_stock"]["tag"], "PreferredStockValue")


class ClaimBoundsTests(unittest.TestCase):
    def _bounds(self, claim_evidence=None):
        profile = {
            "claims": {"unresolved_claims": ["minority_interest"]},
            "actuals": {"revenue": 1000.0},
            "reporting_to_valuation_rate": 1.0,
            "shares": 1000.0,
        }
        if claim_evidence is not None:
            profile["claims"]["claim_evidence"] = {"minority_interest": claim_evidence}
        peers = {"peer_metrics": {"PEER1": {"included": True, "revenue_m": 1000.0, "minority_m": 30.0}}}
        valuation = {"base_equity_value": 10000.0, "base_value_per_share": 10.0, "valuation_currency": "USD", "unit": "USD_m"}
        return _compute_claim_bounds(profile, peers, {}, valuation)

    def test_peer_estimate_alone_is_not_publishable(self):
        result = self._bounds()
        self.assertTrue(result["point_estimate_refused"])
        self.assertEqual([row["item"] for row in result["unbounded_items"]], ["minority_interest"])
        self.assertFalse(result["peer_estimate_sensitivity"]["publishable_bound"])
        self.assertEqual(result["peer_estimate_sensitivity"]["status"], "conditional_sensitivity_only")

    def test_corroborated_absence_yields_zero_bound_not_numeric_claim_value(self):
        result = self._bounds(
            {
                "status": "independently_corroborated_absence",
                "basis": "complete audited statements contain no minority line; absence corroborated by structure",
                "value_m": None,
            }
        )
        self.assertFalse(result["point_estimate_refused"])
        self.assertEqual(result["unbounded_items"], [])
        self.assertEqual(result["claim_bounds"][0]["bound"], 0.0)
        self.assertEqual(result["claim_bounds"][0]["evidence_class"], "independently_corroborated_absence")

    def test_explicit_zero_yields_zero_bound(self):
        result = self._bounds({"status": "explicitly_zero", "basis": "issuer disclosed zero", "value_m": 0.0})
        self.assertFalse(result["point_estimate_refused"])
        self.assertEqual(result["claim_bounds"][0]["evidence_class"], "explicit_issuer_disclosed_zero")


class RecoverPackageCorroborationTests(unittest.TestCase):
    def _run_recover(self, actuals: dict):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        url = "https://www.sec.gov/Archives/edgar/data/123456/000000000026000001/test.htm"
        filing_dir = root / "test"
        filing_dir.mkdir()
        (filing_dir / "filing.json").write_text(json.dumps({"url": url}), encoding="utf-8")
        (filing_dir / "filing.body").write_text(f"<html><body>{COMPLETE_BS_TEXT}</body></html>", encoding="utf-8")
        document = {
            "identity": {"ticker": "TEST", "cik": "123456"},
            "as_of": "2026-12-23T00:00:00Z",
            "financial_package": {
                "company_inputs": {
                    "actuals": actuals,
                    "annual_filing": {
                        "accession": "0000000000-26-000001",
                        "primary_document": "test.htm",
                        "source_url": url,
                        "form": "10-K",
                        "report_date": "2025-12-31",
                    },
                },
                "reporting_currency": "USD",
                "financial_data_quality": {"annual_report_date": "2025-12-31"},
            },
        }
        corrected, recovery = recover_frozen_financial_evidence(document, cache_root=root)
        return corrected, recovery

    def _complete_actuals(self, **overrides):
        actuals = {
            "total_assets": 1000.0,
            "total_liabilities": 600.0,
            "stockholders_equity": 400.0,
            "equity_including_nci": 400.0,
            "revenue": 500.0,
            "operating_income": 100.0,
            "net_income": 80.0,
            "operating_cash_flow": 120.0,
            "claim_statuses": {},
            "claim_evidence": {},
        }
        actuals.update(overrides)
        return actuals

    def test_equity_including_nci_does_not_block_corroborated_absence(self):
        corrected, _recovery = self._run_recover(self._complete_actuals())
        actuals = corrected["financial_package"]["company_inputs"]["actuals"]
        self.assertEqual(actuals["claim_statuses"]["minority_interest"], "independently_corroborated_absence")
        self.assertIsNone(actuals.get("minority_interest"))
        evidence = actuals["claim_evidence"]["minority_interest"]
        self.assertIsNone(evidence["value_m"])
        self.assertEqual(evidence["form"], "10-K")
        self.assertEqual(evidence["period_end"], "2025-12-31")
        self.assertIn("test.htm", evidence["locator"])

    def test_material_equity_gap_blocks_absence(self):
        corrected, _recovery = self._run_recover(self._complete_actuals(equity_including_nci=430.0))
        actuals = corrected["financial_package"]["company_inputs"]["actuals"]
        self.assertEqual(actuals["claim_statuses"]["minority_interest"], "no_disclosure_detected")
        self.assertIn(
            "equity_including_nci_minus_parent_equity_material",
            actuals["claim_evidence"]["minority_interest"].get("corroboration_blockers", []),
        )


class RealCachedFilingTextTests(unittest.TestCase):
    def test_five_cached_filings_extract_expected_statuses(self):
        from invest.analysis.financial_reconciliation import _find_filing_body, _plain_document_text

        expected = {
            "asml": (("0001628280-26-011378", "asml-20251231.htm"), "preferred_stock", "explicitly_zero", 0.0),
            "msft": (("0001193125-26-323660", "msft-20260630.htm"), "preferred_stock", "independently_corroborated_absence", None),
            "amzn": (("0001018724-26-000004", "amzn-20251231.htm"), "minority_interest", "independently_corroborated_absence", None),
            "avgo": (("0001730168-26-000094", "avgo-20261101.htm"), "preferred_stock", "explicitly_zero", 0.0),
            "meta": (("0001628280-26-003942", "meta-20251231.htm"), "preferred_stock", "independently_corroborated_absence", None),
        }
        cache_root = ROOT / ".cache" / "invest" / "analyze"
        for ticker, ((accession, doc_name), claim, status, value) in expected.items():
            with self.subTest(ticker=ticker):
                body = _find_filing_body(cache_root, accession, doc_name)
                if body is None:
                    self.skipTest(f"cached filing unavailable for {ticker}")
                evidence = extract_filing_claim_text_evidence(_plain_document_text(body))
                self.assertEqual(evidence[claim]["status"], status)
                self.assertEqual(evidence[claim]["value_m"], value)


class SecZeroRigorTests(unittest.TestCase):
    """Milestone 7.5.6 review: 365-day currency, filing-date/accession, scope, conflicts."""

    def test_missing_filing_date_rejected_not_period_end(self):
        facts = _facts({"PreferredStockSharesOutstanding": ("shares", [{"end": "2026-09-30", "val": 0, "form": "10-Q", "accn": "a1"}])})
        accepted, rejected = extract_sec_companyfacts_zero_evidence_from_facts(facts, cutoff=CUTOFF)
        self.assertNotIn("preferred_stock", accepted)
        self.assertTrue(any(r.get("reason") == "missing_filing_date_not_replaced_by_period_end" for r in rejected))

    def test_zero_older_than_365_days_rejected_even_within_old_550(self):
        # 2025-06-30 is ~541 days before the cutoff: accepted under the old
        # 550-day window, rejected under the tighter 365-day currency window.
        facts = _facts({"PreferredStockSharesOutstanding": ("shares", [_entry("2025-06-30", 0, filed="2025-08-01")])})
        accepted, rejected = extract_sec_companyfacts_zero_evidence_from_facts(facts, cutoff=CUTOFF)
        self.assertNotIn("preferred_stock", accepted)
        self.assertTrue(any(r.get("reason", "").startswith("stale_zero") for r in rejected))

    def test_segment_scoped_entry_rejected(self):
        entry = _entry("2026-09-30", 0, filed="2026-10-30")
        entry["segment"] = "Automotive"
        facts = _facts({"PreferredStockSharesOutstanding": ("shares", [entry])})
        accepted, _rejected = extract_sec_companyfacts_zero_evidence_from_facts(facts, cutoff=CUTOFF)
        self.assertNotIn("preferred_stock", accepted)

    def test_zero_predating_bridge_period_rejected(self):
        facts = _facts({"PreferredStockSharesOutstanding": ("shares", [_entry("2025-06-30", 0, filed="2025-08-01")])})
        accepted, rejected = extract_sec_companyfacts_zero_evidence_from_facts(facts, cutoff=datetime(2026, 6, 30, tzinfo=UTC), expected_period_end="2025-12-31")
        self.assertNotIn("preferred_stock", accepted)
        self.assertTrue(any(r.get("reason", "").startswith("stale_zero") for r in rejected))

    def test_conflicting_temporary_equity_defeats_zero(self):
        facts = _facts(
            {
                "MinorityInterest": ("USD", [_entry("2026-09-30", 0, filed="2026-10-30")]),
                "TemporaryEquityCarryingAmountExcludingTemporaryEquitySubjectToMandatoryRedemption": (
                    "USD",
                    [_entry("2026-09-30", 250_000_000, filed="2026-10-30")],
                ),
            }
        )
        accepted, rejected = extract_sec_companyfacts_zero_evidence_from_facts(facts, cutoff=CUTOFF)
        self.assertNotIn("minority_interest", accepted)
        self.assertTrue(any("conflicting" in str(r.get("reason")) for r in rejected))

    def test_later_interim_zero_satisfies_bridge_period(self):
        facts = _facts({"PreferredStockSharesOutstanding": ("shares", [_entry("2026-09-30", 0, filed="2026-10-30")])})
        accepted, _rejected = extract_sec_companyfacts_zero_evidence_from_facts(facts, cutoff=CUTOFF, expected_period_end="2025-12-31")
        self.assertEqual(accepted["preferred_stock"]["status"], "explicitly_zero")


class FilingTextRigorTests(unittest.TestCase):
    """Qualitative immateriality, conflicting terms, and equity-section completeness."""

    def test_qualitative_not_material_stays_unresolved(self):
        text = COMPLETE_BS_TEXT + " Noncontrolling interests are not material to the consolidated financial position."
        evidence = extract_filing_claim_text_evidence(text)
        self.assertEqual(evidence["minority_interest"]["status"], "unresolved_material_uncertainty")
        self.assertIsNone(evidence["minority_interest"]["value_m"])

    def test_quantitative_bound_resolves_immaterial(self):
        text = COMPLETE_BS_TEXT + " Noncontrolling interests are not material, representing less than $50 million in the aggregate."
        evidence = extract_filing_claim_text_evidence(text)
        self.assertEqual(evidence["minority_interest"]["status"], "evidence_bounded_immaterial")
        self.assertEqual(evidence["minority_interest"]["quantitative_bound_m"], 50.0)

    def test_mezzanine_terminology_defeats_absence(self):
        text = COMPLETE_BS_TEXT + " The mezzanine equity balance was 25 at year end."
        evidence = extract_filing_claim_text_evidence(text)
        self.assertEqual(evidence["minority_interest"]["status"], "conflicting")
        self.assertIsNone(evidence["minority_interest"]["value_m"])

    def test_incomplete_equity_section_no_corroborated_absence(self):
        text = (
            "CONSOLIDATED BALANCE SHEETS Total assets 1,000 Total liabilities 600 "
            "Stockholders' equity: Common stock 10 Additional paid-in capital 200 Retained earnings 190 "
            "CONSOLIDATED STATEMENTS OF OPERATIONS Net income 100 "
            "CONSOLIDATED STATEMENTS OF CASH FLOWS Net cash provided by operating activities 120"
        )
        evidence = extract_filing_claim_text_evidence(text)
        self.assertEqual(evidence["minority_interest"]["status"], "incomplete_document_extraction")


class BridgeRecomputationTests(unittest.TestCase):
    """WP2 revalue-before-unlock: production bridge rebuild with recovered claims."""

    def _valuation(self):
        bridge = {
            "enterprise_value": 10000.0,
            "excess_cash": 1000.0,
            "nonoperating_assets": 0.0,
            "total_debt": 2000.0,
            "leases": 0.0,
            "minority_interest": 0.0,
            "preferred_stock": 0.0,
            "other_claims": 0.0,
            "equity_value": 9000.0,
            "diluted_shares": 100.0,
            "value_per_share": 90.0,
        }
        return {
            "base_value_per_share": 90.0,
            "base_equity_value": 9000.0,
            "price": 80.0,
            "claims": {"excess_cash": 1000.0, "total_debt": 2000.0, "leases": 0.0, "minority_interest": 0.0, "preferred_stock": 0.0, "other_claims": 0.0, "short_term_investments": 0.0},
            "methods": [
                {
                    "template_id": "consolidated_fcff_dcf",
                    "calculations": {"equity_bridge": dict(bridge), "outputs": {"equity_value": 9000.0, "value_per_share": 90.0}},
                    "outputs": {"equity_value": 9000.0, "value_per_share": 90.0},
                }
            ],
        }

    def test_recovered_minority_rebuilds_value_per_share(self):
        valuation = self._valuation()
        assessment = recompute_equity_bridge_after_claim_recovery(
            valuation,
            {
                "minority_interest": {
                    "status": "directly_verified",
                    "value_m": 900.0,
                    "canonical_claim": "minority_interest",
                    "economic_treatment": "deduct_noncontrolling_interest_once",
                    "overlap_assessment": "separate_from_equity",
                }
            },
        )
        self.assertTrue(assessment["executed"])
        self.assertEqual(assessment["before"]["base_value_per_share"], 90.0)
        # 10,000 EV + 1,000 excess cash - 2,000 debt - 900 minority = 8,100 on 100m shares.
        self.assertAlmostEqual(assessment["after"]["base_value_per_share"], 81.0, places=9)
        self.assertAlmostEqual(valuation["base_value_per_share"], 81.0, places=9)
        # Enterprise value is preserved (forecast discounting untouched).
        self.assertEqual(valuation["methods"][0]["calculations"]["equity_bridge"]["enterprise_value"], 10000.0)
        row = assessment["per_claim"][0]
        self.assertAlmostEqual(row["delta_m"], 900.0, places=9)
        self.assertAlmostEqual(row["delta_per_share"], -9.0, places=9)

    def test_operating_lease_not_deducted_us_gaap(self):
        valuation = self._valuation()
        assessment = recompute_equity_bridge_after_claim_recovery(
            valuation,
            {
                "lease_claim": {
                    "status": "directly_verified",
                    "value_m": 1159.0,
                    "canonical_claim": "operating_lease_liabilities",
                    "economic_treatment": "us_gaap_operating_expense_not_ev_claim_for_us_gaap_operating_leases",
                    "overlap_assessment": "separate_from_debt",
                }
            },
        )
        self.assertTrue(assessment["executed"])
        self.assertAlmostEqual(valuation["base_value_per_share"], 90.0, places=9)
        self.assertIn("operating lease expensed", assessment["per_claim"][0]["reason"])

    def test_finance_lease_embedded_in_debt_not_double_counted(self):
        valuation = self._valuation()
        valuation["methods"][0]["calculations"]["equity_bridge"]["total_debt"] = 2100.0
        valuation["methods"][0]["calculations"]["equity_bridge"]["equity_value"] = 8900.0
        valuation["base_equity_value"] = 8900.0
        valuation["base_value_per_share"] = 89.0
        assessment = recompute_equity_bridge_after_claim_recovery(
            valuation,
            {
                "lease_claim": {
                    "status": "directly_verified",
                    "value_m": 100.0,
                    "canonical_claim": "finance_lease_liabilities",
                    "economic_treatment": "already_included_in_financial_debt",
                    "overlap_assessment": "lease_liabilities_included_in_debt",
                }
            },
        )
        self.assertTrue(assessment["executed"])
        self.assertAlmostEqual(valuation["base_value_per_share"], 89.0, places=9)
        self.assertTrue(assessment["per_claim"][0]["already_included"])

    def test_corroborated_absence_is_not_numeric_zero_deduction(self):
        valuation = self._valuation()
        assessment = recompute_equity_bridge_after_claim_recovery(
            valuation,
            {"minority_interest": {"status": "independently_corroborated_absence", "value_m": None, "canonical_claim": "minority_interest"}},
        )
        self.assertTrue(assessment["executed"])
        self.assertAlmostEqual(valuation["base_value_per_share"], 90.0, places=9)
        self.assertEqual(assessment["per_claim"][0]["delta_m"], 0.0)
        self.assertIsNotNone(assessment["unchanged_explanation"])

    def test_missing_bridge_blocks_recomputation(self):
        assessment = recompute_equity_bridge_after_claim_recovery({"methods": []}, {"minority_interest": {"status": "directly_verified", "value_m": 10.0}})
        self.assertFalse(assessment["executed"])
        self.assertEqual(assessment["blocked_reason"], "no_equity_bridge_in_valuation_methods")


class ShareCountScaleTests(unittest.TestCase):
    """Companyfacts share-count scale normalization (absorbed from the former
    ``test_m7_5_6_share_units`` module)."""

    def test_raw_share_counts_are_scaled_to_millions(self):
        self.assertAlmostEqual(_to_millions({"val": 716_400_000.0, "unit": "shares"}, "USD", "flow"), 716.4, places=6)
        self.assertEqual(_to_millions({"val": 0.0, "unit": "shares"}, "USD", "instant"), 0.0)

    def test_weighted_average_shares_already_in_millions_are_not_divided_again(self):
        self.assertAlmostEqual(_to_millions({"val": 716.4, "unit": "shares"}, "USD", "flow"), 716.4, places=6)
        self.assertAlmostEqual(_to_millions({"val": 708.3, "unit": "shares"}, "USD", "flow"), 708.3, places=6)

    def test_monetary_and_percent_units_keep_existing_behavior(self):
        self.assertEqual(_to_millions({"val": 27_782_000_000.0, "unit": "USD"}, "USD", "flow"), 27782.0)
        self.assertEqual(_to_millions({"val": 0.237, "unit": "pure"}, "USD", "flow"), 0.237)


_ST_COMPLETE_STATEMENTS = (
    "CONSOLIDATED BALANCE SHEET Cash and equivalents $774 Total assets 10000 Total stockholders' equity 9750 "
    "CONSOLIDATED STATEMENTS OF INCOME Revenues 1000 Net income 500 "
    "CONSOLIDATED STATEMENTS OF CASH FLOWS Operating activities 600 "
    "Stockholders' equity: Common stock 10 Additional paid-in capital 200 Retained earnings 400"
)


class ShortTermInvestmentsAbsenceTests(unittest.TestCase):
    """Corroborated short-term-investments absence (absorbed from the former
    ``test_m7_5_6_short_term_investments_absence`` module)."""

    def test_complete_document_without_investment_terms_records_corroborated_absence(self):
        evidence = extract_filing_claim_text_evidence(_ST_COMPLETE_STATEMENTS)
        record = evidence["short_term_investments"]
        self.assertEqual(record["status"], "independently_corroborated_absence")
        self.assertIsNone(record["value_m"])
        self.assertTrue(record["document_complete"])

    def test_marketable_securities_mention_does_not_claim_absence(self):
        evidence = extract_filing_claim_text_evidence(_ST_COMPLETE_STATEMENTS + " Marketable securities 120")
        self.assertNotIn("short_term_investments", evidence)

    def test_incomplete_document_does_not_claim_absence(self):
        evidence = extract_filing_claim_text_evidence("Cash and equivalents 100")
        record = evidence.get("short_term_investments") or {}
        self.assertNotEqual(record.get("status"), "independently_corroborated_absence")


class TaxAnchorDerivationTests(unittest.TestCase):
    """Scale-anchor derivation from statement identities (absorbed from the former
    ``test_m7_5_6_short_term_investments_absence`` module)."""

    def test_missing_pretax_and_cash_rate_are_derived_from_statement_identities(self):
        ci = {
            "actuals": {
                "net_income": 8995.0,
                "income_tax_expense": 2334.0,
                "cash_taxes_paid": 2688.0,
                "cash_tax_rate": None,
                "pretax_income": None,
            }
        }
        recovery: dict = {}
        _derive_tax_rate_anchors(ci, recovery)
        actuals = ci["actuals"]
        self.assertAlmostEqual(actuals["pretax_income"], 11329.0)
        self.assertAlmostEqual(actuals["cash_tax_rate"], 2688.0 / 11329.0)
        self.assertEqual(recovery["derived_anchors"][0]["target"], "actuals")

    def test_existing_reported_values_are_never_overwritten(self):
        ci = {"actuals": {"net_income": 100.0, "income_tax_expense": 20.0, "pretax_income": 150.0, "cash_tax_rate": 0.2}}
        recovery: dict = {}
        _derive_tax_rate_anchors(ci, recovery)
        self.assertEqual(ci["actuals"]["pretax_income"], 150.0)
        self.assertEqual(ci["actuals"]["cash_tax_rate"], 0.2)
        self.assertNotIn("derived_anchors", recovery)


if __name__ == "__main__":
    unittest.main()
