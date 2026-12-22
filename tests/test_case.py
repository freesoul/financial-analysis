"""Tests for the fictional offline case and replay."""

import json
import unittest
from dataclasses import replace

from invest.cases.offline_case import replay_report, run_offline_case
from invest.cases.offline_fixture import (
    DUTY_RATE_KEY,
    EARLY_AS_OF,
    REVISED_AS_OF,
    fixture_evidence,
)
from invest.data.evidence import EvidenceCache, FixtureProvider
from invest.errors import EvidenceError, ModelValidationError, UnitMismatchError, ValidationError
from invest.reporting.render import report_to_json


class CountingProvider(FixtureProvider):
    """Test provider that counts fetch calls per factor."""

    def __init__(self, records):
        super().__init__(records)
        self.fetch_counts = {}

    def fetch(self, factor_key):
        """Fetch evidence or data from a provider."""
        self.fetch_counts[factor_key] = self.fetch_counts.get(factor_key, 0) + 1
        return super().fetch(factor_key)


def _company(report, company_id):
    return next(item for item in report["companies"] if item["company_id"] == company_id)


class CaseTests(unittest.TestCase):
    """Tests for the fictional offline case and replay."""

    def test_early_cutoff_uses_five_percent_duty_and_hand_checked_results(self):
        report = run_offline_case(as_of=EARLY_AS_OF)
        aurora = _company(report, "aurora")
        self.assertAlmostEqual(aurora["base_valuation"]["enterprise_value"], 1552.293578, places=6)
        self.assertAlmostEqual(aurora["base_valuation"]["value_per_share"], 6.761468, places=6)
        self.assertAlmostEqual(aurora["duty_exposure"]["duty_rate"], 0.05)
        self.assertAlmostEqual(aurora["duty_result"]["annual_ebit_loss"], 20.0)
        self.assertAlmostEqual(aurora["duty_result"]["annual_after_tax_cash_cost"], 15.0)
        self.assertAlmostEqual(aurora["duty_result"]["one_year_impact_per_share"], 0.068807, places=6)
        self.assertAlmostEqual(aurora["duty_result"]["three_year_impact_per_share"], 0.189847, places=6)
        self.assertAlmostEqual(aurora["duty_result"]["value_per_share"], 6.692661, places=6)
        self.assertEqual(aurora["evidence_by_role"]["duty_rate"], "EV_DUTY_RATE_V1")

        borealis = _company(report, "borealis")
        self.assertAlmostEqual(borealis["duty_exposure"]["duty_rate"], 0.05)
        self.assertAlmostEqual(borealis["duty_result"]["annual_ebit_loss"], 14.0)
        self.assertAlmostEqual(borealis["duty_result"]["annual_after_tax_cash_cost"], 11.2)
        self.assertAlmostEqual(borealis["duty_result"]["three_year_impact_per_share"], 0.348159, places=6)
        self.assertEqual(borealis["evidence_by_role"]["duty_rate"], "EV_DUTY_RATE_V1")

    def test_two_listings_of_same_issuer_are_converted_without_changing_issuer(self):
        report = run_offline_case(as_of=EARLY_AS_OF)
        aurora = _company(report, "aurora")
        listings = {item["ticker"]: item for item in aurora["listings"]}
        self.assertEqual(set(listings), {"AURA", "AURAY"})
        self.assertEqual(listings["AURA"]["mic"], "XETR")
        self.assertEqual(listings["AURA"]["currency"], "EUR")
        self.assertEqual(listings["AURAY"]["mic"], "XNYS")
        self.assertEqual(listings["AURAY"]["currency"], "USD")
        self.assertEqual(aurora["issuer"]["issuer_id"], "ISSUER_AURORA")
        self.assertAlmostEqual(listings["AURA"]["base_value_per_listing_unit"], 6.761468, places=6)
        self.assertAlmostEqual(
            listings["AURAY"]["base_value_per_listing_unit"],
            6.761468 * 2.0 * 1.10,
            places=5,
        )

    def test_dated_revision_updates_both_companies_from_one_shared_version(self):
        provider = CountingProvider(fixture_evidence())
        cache = EvidenceCache()
        early = run_offline_case(as_of=EARLY_AS_OF, provider=provider, cache=cache)
        late = run_offline_case(as_of=REVISED_AS_OF, provider=provider, cache=cache)

        for company_id in ("aurora", "borealis"):
            early_company = _company(early, company_id)
            late_company = _company(late, company_id)
            self.assertEqual(early_company["evidence_by_role"]["duty_rate"], "EV_DUTY_RATE_V1")
            self.assertEqual(late_company["evidence_by_role"]["duty_rate"], "EV_DUTY_RATE_V2")
            self.assertAlmostEqual(early_company["duty_exposure"]["duty_rate"], 0.05)
            self.assertAlmostEqual(late_company["duty_exposure"]["duty_rate"], 0.07)
            self.assertNotEqual(
                early_company["duty_result"]["value_per_share"],
                late_company["duty_result"]["value_per_share"],
            )
        self.assertEqual(provider.fetch_counts[DUTY_RATE_KEY], 2)

    def test_changing_one_company_recovery_leaves_other_valuation_unchanged(self):
        provider = CountingProvider(fixture_evidence())
        cache = EvidenceCache()
        baseline = run_offline_case(REVISED_AS_OF, provider=provider, cache=cache)
        changed = run_offline_case(
            REVISED_AS_OF,
            provider=provider,
            cache=cache,
            overrides={"aurora.recovery_rate": 0.80},
        )
        self.assertNotAlmostEqual(
            _company(baseline, "aurora")["duty_result"]["value_per_share"],
            _company(changed, "aurora")["duty_result"]["value_per_share"],
        )
        self.assertEqual(_company(changed, "aurora")["duty_exposure"]["recovery_origin"], "override")
        self.assertEqual(
            _company(baseline, "borealis")["duty_result"],
            _company(changed, "borealis")["duty_result"],
        )
        self.assertEqual(
            _company(baseline, "borealis")["base_valuation"],
            _company(changed, "borealis")["base_valuation"],
        )
        self.assertNotEqual(baseline["manifest"]["fingerprint"], changed["manifest"]["fingerprint"])

    def test_earlier_cutoff_cannot_see_later_correction(self):
        early = run_offline_case(EARLY_AS_OF)
        evidence_ids = {item["evidence_id"] for item in early["manifest"]["evidence"]}
        self.assertIn("EV_DUTY_RATE_V1", evidence_ids)
        self.assertNotIn("EV_DUTY_RATE_V2", evidence_ids)
        for company in early["companies"]:
            self.assertNotIn("EV_DUTY_RATE_V2", company["evidence_ids"])
            self.assertAlmostEqual(company["duty_exposure"]["duty_rate"], 0.05)

    def test_repeated_unchanged_run_makes_zero_external_calls_and_same_fingerprint(self):
        provider = CountingProvider(fixture_evidence())
        cache = EvidenceCache()
        first = run_offline_case(REVISED_AS_OF, provider=provider, cache=cache)
        self.assertEqual(first["cost_summary"]["external_calls"], 9)
        self.assertEqual(first["cost_summary"]["cache_hits"], 0)
        first_fetch_total = sum(provider.fetch_counts.values())
        self.assertEqual(first_fetch_total, 9)

        second = run_offline_case(REVISED_AS_OF, provider=provider, cache=cache)
        self.assertEqual(second["cost_summary"]["external_calls"], 0)
        self.assertEqual(second["cost_summary"]["cache_hits"], 9)
        self.assertEqual(sum(provider.fetch_counts.values()), first_fetch_total)
        self.assertEqual(second["manifest"]["fingerprint"], first["manifest"]["fingerprint"])
        self.assertEqual(second["companies"], first["companies"])
        self.assertEqual(second["cost_summary"]["estimated_cost_eur"], 0.0)

    def test_invalid_units_and_invalid_override_are_rejected(self):
        broken = [
            replace(record, unit="EUR_m") if record.factor_key == DUTY_RATE_KEY else record
            for record in fixture_evidence()
        ]
        with self.assertRaises(UnitMismatchError):
            run_offline_case(
                EARLY_AS_OF,
                provider=FixtureProvider(broken),
                cache=EvidenceCache(),
            )
        with self.assertRaises(ModelValidationError):
            run_offline_case(
                EARLY_AS_OF,
                cache=EvidenceCache(),
                overrides={"aurora.recovery_rate": 1.5},
            )
        with self.assertRaises(ValidationError):
            run_offline_case(
                EARLY_AS_OF,
                cache=EvidenceCache(),
                overrides={"unknown.key": 0.5},
            )

    def test_replay_reproduces_report_from_frozen_manifest_with_zero_calls(self):
        report = run_offline_case(EARLY_AS_OF)
        round_tripped = json.loads(report_to_json(report))
        replayed = replay_report(round_tripped)
        self.assertEqual(replayed["manifest"]["fingerprint"], report["manifest"]["fingerprint"])
        self.assertEqual(replayed["companies"], report["companies"])
        self.assertEqual(replayed["cost_summary"]["external_calls"], 0)
        self.assertTrue(replayed["manifest"]["replay_verification"]["verified"])
        self.assertEqual(replayed["manifest"]["run_id"], report["manifest"]["run_id"])
        with self.assertRaises(EvidenceError):
            tampered = json.loads(report_to_json(report))
            tampered["manifest"]["evidence"][0]["value"] += 0.01
            replay_report(tampered)


if __name__ == "__main__":
    unittest.main()
