"""Offline tests for change classification, dedup and materiality."""

from __future__ import annotations

import unittest

from invest.briefing.changes import (
    assess_materiality,
    canonical_event_key,
    classify_transition,
    deduplicate_developments,
    filter_new_developments,
    group_shared_developments,
)
from invest.briefing.contracts import make_development


def _dev(title: str, *, event_id: str | None = None, ticker: str = "ACME", category: str = "earnings", status: str = "newly_observed", source_id: str | None = None, **extra) -> dict:
    row = make_development(
        category=category,
        title=title,
        what_happened=title,
        status=status,
        ticker=ticker,
        issuer_id=f"issuer_{ticker.lower()}",
        event_id=event_id,
        source_ids=[source_id] if source_id else [],
    )
    row.update(extra)
    return row


class ClassifyTransitionTests(unittest.TestCase):
    """Transition vocabulary for events, theses and generic observations."""

    def test_first_observation(self):
        self.assertEqual(classify_transition(None, {"status": "announced"}), "newly_observed")
        self.assertEqual(classify_transition(None, "something happened"), "newly_observed")
        self.assertEqual(classify_transition(None, None), "unavailable")

    def test_rumor_confirmed_and_disproved(self):
        self.assertEqual(classify_transition({"lifecycle_status": "rumored"}, {"lifecycle_status": "effective"}, kind="event"), "newly_verified")
        self.assertEqual(classify_transition("rumored", "reversed", kind="event"), "resolved")
        self.assertEqual(classify_transition({"status": "rumored"}, {"status": "superseded"}, kind="event"), "superseded")

    def test_persistent_and_unchanged(self):
        self.assertEqual(classify_transition("announced", "announced", kind="event"), "persistent")
        self.assertEqual(classify_transition("open", "open"), "unchanged")
        self.assertEqual(classify_transition({"status": "stable"}, {"status": "stable"}), "unchanged")

    def test_unavailable_and_recovered(self):
        self.assertEqual(classify_transition({"status": "open"}, {"status": "unavailable"}), "unavailable")
        self.assertEqual(classify_transition({"status": "unavailable"}, {"status": "open"}), "recovered")
        self.assertEqual(classify_transition({"status": "open"}, None), "unavailable")

    def test_thesis_direction_and_revised(self):
        self.assertEqual(classify_transition({"state": "unchanged"}, {"state": "weakened"}), "deteriorated")
        self.assertEqual(classify_transition({"state": "under_pressure"}, {"state": "strengthened"}), "improved")
        self.assertEqual(classify_transition({"status": "announced"}, {"status": "proposed"}, kind="event"), "revised")


class CanonicalKeyTests(unittest.TestCase):
    """Canonical event identity prefers explicit ids, else a stable signature."""

    def test_explicit_event_id_wins(self):
        self.assertEqual(canonical_event_key({"event_id": "EVT_1", "title": "Anything"}), "event:EVT_1")
        self.assertEqual(canonical_event_key({"canonical_event_id": "EVT_2"}), "event:EVT_2")

    def test_signature_stable_for_same_content(self):
        first = _dev("Acme raises dividend by five percent")
        second = _dev("Acme raises dividend by five percent")
        self.assertEqual(canonical_event_key(first), canonical_event_key(second))


class DeduplicationTests(unittest.TestCase):
    """Syndication, repeated announcements and consequences collapse to one."""

    def test_syndicated_stories_merge_source_ids(self):
        rows = [
            _dev("ECB cuts rates by 25 basis points", event_id="EVT_ECB", source_id="src_a"),
            _dev("ECB cuts rates by 25 basis points - Reuters", event_id="EVT_ECB", ticker="OTHER", source_id="src_b"),
            _dev("European Central Bank lowers policy rate a quarter point", event_id="EVT_ECB", source_id="src_c"),
        ]
        rows[1]["issuer_id"] = rows[0]["issuer_id"]
        deduped, summary = deduplicate_developments(rows)
        self.assertEqual(len(deduped), 1)
        self.assertEqual(summary["duplicates_merged"], 2)
        self.assertEqual(deduped[0]["source_ids"], ["src_a", "src_b", "src_c"])
        self.assertTrue(deduped[0]["dedup_group"])

    def test_token_signature_merges_without_shared_event_id(self):
        rows = [
            _dev("Acme wins major contract from NorthWind energy group"),
            _dev("Acme wins major contract from NorthWind energy group, sources say"),
        ]
        deduped, _summary = deduplicate_developments(rows)
        self.assertEqual(len(deduped), 1)

    def test_distinct_events_stay_separate(self):
        rows = [
            _dev("Acme reports record third quarter revenue growth"),
            _dev("Acme announces share buyback programme repurchase"),
        ]
        deduped, summary = deduplicate_developments(rows)
        self.assertEqual(len(deduped), 2)
        self.assertEqual(summary["duplicates_merged"], 0)

    def test_consequence_of_event_collapses(self):
        rows = [
            _dev("Export controls expanded on advanced chips", event_id="EVT_CTRL"),
            _dev("Chip supplier guides down on export controls", payload={"consequence_of": "EVT_CTRL"}),
        ]
        deduped, _summary = deduplicate_developments(rows)
        self.assertEqual(len(deduped), 1)

    def test_previous_state_seen_event_is_persistent_not_new(self):
        previous_row = _dev("Acme wins major contract", event_id="EVT_WIN")
        previous_state = {"significant_events": [previous_row]}
        current = _dev("Acme wins major contract", event_id="EVT_WIN")
        deduped, summary = deduplicate_developments([current], previous_state=previous_state)
        self.assertEqual(deduped[0]["status"], "persistent")
        self.assertEqual(summary["persistent_count"], 1)
        self.assertEqual(summary["new_count"], 0)

    def test_rumor_to_confirmed_across_runs_is_newly_verified(self):
        previous_row = _dev("Acme merger rumor circulates", event_id="EVT_MERGE", status="newly_observed")
        previous_row["lifecycle_status"] = "rumored"
        previous_state = {"significant_events": [previous_row]}
        current = _dev("Acme merger confirmed by filing", event_id="EVT_MERGE", status="newly_observed")
        current["lifecycle_status"] = "effective"
        deduped, summary = deduplicate_developments([current], previous_state=previous_state)
        self.assertEqual(deduped[0]["status"], "newly_verified")
        self.assertEqual(summary["persistent_count"], 0)


class MaterialityTests(unittest.TestCase):
    """Explainable rule ordering for attention levels."""

    def test_permanent_impairment_concentrated_is_critical(self):
        result = assess_materiality({}, portfolio_weight=0.25, permanent_impairment=True, severity="high")
        self.assertEqual(result["level"], "critical")
        self.assertIn("permanent_impairment_concentrated", result["rules"])
        self.assertTrue(result["reasons"])

    def test_permanent_impairment_outranks_ordinary_move(self):
        impairment = assess_materiality({}, portfolio_weight=0.25, permanent_impairment=True)
        ordinary = assess_materiality(_dev("Shares move two percent", category="price_move"), portfolio_weight=0.25, severity="large_move")
        self.assertEqual(impairment["level"], "critical")
        self.assertEqual(ordinary["level"], "medium")

    def test_unquantifiable_regulatory_can_be_high(self):
        result = assess_materiality(
            _dev("New export licence regime proposed", category="export_control"),
            portfolio_weight=0.03,
            quantified=False,
            severity="medium",
        )
        self.assertEqual(result["level"], "high")
        self.assertIn("material_unquantifiable_regulatory_or_geopolitical", result["rules"])

    def test_ordinary_fluctuation_informational_by_default(self):
        result = assess_materiality(_dev("Shares drift lower", category="price_move"), portfolio_weight=0.05)
        self.assertEqual(result["level"], "informational")

    def test_low_reliability_rumor_never_critical(self):
        result = assess_materiality(
            {"lifecycle_status": "rumored"},
            portfolio_weight=0.30,
            permanent_impairment=True,
            source_reliability="low",
        )
        self.assertEqual(result["level"], "medium")
        self.assertIn("low_reliability_rumor_cap", result["rules"])

    def test_already_reflected_downgrades_with_reason(self):
        result = assess_materiality(
            {},
            portfolio_weight=0.15,
            severity="high",
            already_reflected=True,
        )
        self.assertEqual(result["level"], "medium")  # high downgraded one level
        self.assertIn("already_reflected_downgrade", result["rules"])
        self.assertTrue(any("already reflected" in reason for reason in result["reasons"]))

    def test_critical_severity_small_holding_is_high_not_critical(self):
        result = assess_materiality({}, portfolio_weight=0.01, severity="critical")
        self.assertEqual(result["level"], "high")


class FilterAndGroupingTests(unittest.TestCase):
    """Baseline marking, quiet days and shared-event grouping."""

    def test_quiet_day_produces_empty_list(self):
        self.assertEqual(filter_new_developments([], previous_state=None, baseline=False), [])
        self.assertEqual(filter_new_developments([], previous_state=None, baseline=True), [])
        deduped, summary = deduplicate_developments([])
        self.assertEqual(deduped, [])
        self.assertEqual(summary["output_count"], 0)

    def test_first_briefing_baseline_not_claimed_as_new(self):
        rows = [_dev("Acme holds a large market share position"), _dev("Beta exposure remains elevated")]
        filtered = filter_new_developments(rows, previous_state=None, baseline=True)
        self.assertEqual(len(filtered), 2)
        for row in filtered:
            self.assertTrue(row["baseline"])
            self.assertFalse(row["is_new"])
            self.assertEqual(row["status"], "persistent")

    def test_seen_items_filtered_out_on_later_runs(self):
        previous_row = _dev("Acme wins contract", event_id="EVT_WIN")
        current_seen = _dev("Acme wins contract", event_id="EVT_WIN")
        current_new = _dev("Acme launches new product line", event_id="EVT_NEW")
        filtered = filter_new_developments(
            [current_seen, current_new],
            previous_state={"significant_events": [previous_row]},
            baseline=False,
        )
        self.assertEqual([row["event_id"] for row in filtered], ["EVT_NEW"])
        self.assertTrue(filtered[0]["is_new"])

    def test_shared_event_groups_multiple_issuers(self):
        rows = [
            _dev("Oil supply disruption lifts Brent crude prices sharply", ticker="ACME", category="supply_disruption"),
            _dev("Oil supply disruption lifts Brent crude prices sharply", ticker="BETA", category="supply_disruption"),
        ]
        rows[1]["issuer_id"] = "issuer_beta"
        grouped = group_shared_developments(rows)
        self.assertEqual(len(grouped), 1)
        self.assertEqual(len(grouped[0]["affected_issuers"]), 2)
        self.assertEqual(len(grouped[0]["issuer_exposures"]), 2)
        tickers = {entry["ticker"] for entry in grouped[0]["affected_issuers"]}
        self.assertEqual(tickers, {"ACME", "BETA"})

    def test_unshared_developments_pass_through(self):
        rows = [_dev("Acme reports revenue growth"), _dev("Beta cuts dividend", ticker="BETA")]
        rows[1]["issuer_id"] = "issuer_beta"
        grouped = group_shared_developments(rows)
        self.assertEqual(len(grouped), 2)


if __name__ == "__main__":
    unittest.main()
