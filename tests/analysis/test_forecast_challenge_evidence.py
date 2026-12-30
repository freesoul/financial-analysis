"""§3.3 forecast-challenge evidence check, tightened after review.

Decisive evidence is only a truly-new, explicit issuer-forward capex % of revenue
for one specific consumed forecast fiscal year. Historical money amounts, unrelated
numbers, absent/multi-year/wrong periods, adjusted bases and stale quotes are
falsifiers that leave manual review in place. No live calls.
"""

import unittest
from copy import deepcopy
from typing import ClassVar

from invest.analysis.forecast_challenge_evidence import (
    DECISIVE_FALSIFIERS,
    classify_forecast_challenge,
    run_forecast_challenge_evidence_check,
    select_highest_impact_credible_challenge,
)

AS_OF = "2026-01-01"
SUBJECT = {"company_id": "acme", "ticker": "ACME", "cik": "12345", "name": "Acme Inc"}
PROFILE = {
    "name": "Acme Inc",
    "company_id": "acme",
    "ticker": "ACME",
    "cik": "12345",
    "actuals": {"revenue": 10000.0, "period_end": "2025-12-31"},
}
# Distinct per-year capex values prove comparisons use the specific consumed year,
# never the horizon mean (mean would be 0.07).
ASSUMPTIONS = [
    {"metric": "revenue_growth", "values": [0.10] * 5},
    {"metric": "ebit_margin", "values": [0.20] * 5},
    {"metric": "cash_tax_rate", "values": [0.21] * 5},
    {"metric": "dep_amort_pct_revenue", "values": [0.04] * 5},
    {"metric": "capex_pct_revenue", "values": [0.05, 0.06, 0.07, 0.08, 0.09]},
    {"metric": "nwc_pct_incremental_revenue", "values": [0.05] * 5},
]


def _row(index, metric, *, severity="medium", credible=True, blocking=False, status="validated_material", raw=None):
    return {
        "challenge_id": f"challenge_{index}",
        "challenge_index": index,
        "assumption_metric": metric,
        "raw_severity": "high",
        "effective_severity": severity,
        "status": status,
        "blocking": blocking,
        "credible_unresolved": credible,
        "manual_review_required": bool(credible or blocking),
        "basis_type": "credible_unresolved_requires_manual_review" if credible else "other",
        "economic_mechanism": (raw or {}).get("mechanism_flaw", ""),
        "evidence_ids_valid": ["E_OLD"],
        "quantified_impact": {"numeric_token_count": 2, "context_corroborated_tokens": 1},
        "raw": raw
        or {
            "assumption_metric": metric,
            "challenge": "Forecast margin expansion depends on lower reinvestment than history supports.",
            "mechanism_flaw": "Lower capex/reinvestment flatters margin and cash conversion without a disclosed mechanism.",
            "suggested_review": "Check forward capex guidance as a percentage of revenue for the forecast year.",
            "severity": "high",
            "evidence_ids": ["E_OLD"],
        },
    }


def _validation(*rows):
    return {"schema": "adversarial_review_validation_v1", "challenges": list(rows)}


def _fwd(pct, year="fiscal 2026", phrase="capital expenditure"):
    return f"Management expects {phrase} of {pct}% of revenue in {year}."


def _capex_ai_payload(**overrides):
    payload = {
        "template_id": "forward_capex_percent_of_revenue",
        "metric": "capex_pct_revenue",
        "verification_target": {
            "disclosure_type": "capex_pct_revenue forward guidance in primary issuer filing",
            "rationale": "Issuer-forward capex as a share of revenue for one forecast year directly tests the reinvestment assumption.",
        },
        "two_sided_test": {
            "supports_forecast_if": "Forward capex as a share of revenue for that year is close to the consumed assumption for that year.",
            "contradicts_forecast_if": "Forward capex as a share of revenue for that year is materially above the consumed assumption for that year.",
            "decisive_basis": "Same metric, denominator, basis and single explicit forecast year.",
        },
    }
    payload.update(overrides)
    return payload


class _FakeAI:
    def __init__(self, payload=None, *, error=None):
        self.payload = _capex_ai_payload() if payload is None else payload
        self.error = error
        self.calls = []

    def usage_summary(self):
        return {
            "input_tokens": 100 * len(self.calls),
            "output_tokens": 50 * len(self.calls),
            "estimated_cost_usd": 0.01 * len(self.calls),
            "estimated_cost_eur": 0.009 * len(self.calls),
        }

    def chat_json(self, role, system, user, **kwargs):
        self.calls.append({"role": role, "system": system, "user": user, "kwargs": kwargs})
        if self.error is not None:
            raise self.error
        return deepcopy(self.payload() if callable(self.payload) else self.payload)


class _Acquire:
    def __init__(self, result=None, *, error=None):
        self.result = result if result is not None else []
        self.error = error
        self.descriptors = []

    def __call__(self, descriptor):
        self.descriptors.append(deepcopy(descriptor))
        if self.error is not None:
            raise self.error
        return deepcopy(self.result)


def _filing(eid, text, **overrides):
    record = {
        "evidence_id": eid,
        "company_id": "acme",
        "kind": "filing_excerpt",
        "provider": "SEC EDGAR",
        "publisher": "SEC EDGAR / Acme Inc",
        "available_at": "2025-09-30",
        "metadata": {"period_end": "2025-09-30"},
        "text": text,
    }
    record.update(overrides)
    return record


EXISTING = [_filing("E_OLD", "Capital expenditure was 9% of revenue in the prior filing.")]


def _run(*, rows=None, ai=None, acquire=None, assumptions=None, evidence=None, profile=None, **kwargs):
    return run_forecast_challenge_evidence_check(
        ai_client=ai if ai is not None else _FakeAI(),
        adversarial_validation=_validation(*(rows if rows is not None else [_row(0, "ebit_margin")])),
        assumptions=deepcopy(assumptions if assumptions is not None else ASSUMPTIONS),
        evidence=deepcopy(evidence if evidence is not None else EXISTING),
        profile=deepcopy(profile if profile is not None else PROFILE),
        subject=dict(SUBJECT),
        as_of=AS_OF,
        acquire_filing=acquire,
        **kwargs,
    )


def _falsifiers(result):
    out = []
    for obs in result["audit"].get("observations", []):
        out.extend(obs.get("falsifiers") or [])
    return out


class SelectionAndClassificationTests(unittest.TestCase):
    def test_highest_impact_blocking_wins_over_earlier_credible(self):
        rows = [
            _row(0, "ebit_margin", severity="medium", credible=True),
            _row(1, "capex_pct_revenue", severity="high", credible=False, blocking=True),
            _row(2, "revenue_growth", severity="medium", credible=True, status="duplicate"),
            _row(3, "revenue_growth", severity="high", credible=False, status="resolved"),
        ]
        self.assertEqual(select_highest_impact_credible_challenge(rows)["challenge_index"], 1)

    def test_no_eligible_challenge_makes_no_ai_or_acquisition_call(self):
        ai, acquire = _FakeAI(), _Acquire([_filing("F1", _fwd(5))])
        result = _run(rows=[_row(0, "ebit_margin", credible=False, status="unsupported")], ai=ai, acquire=acquire)
        self.assertEqual(result["mode"], "no_eligible_challenge")
        self.assertEqual(ai.calls, [])
        self.assertEqual(acquire.descriptors, [])

    def test_margin_expansion_via_lower_reinvestment_classifies_as_reinvestment(self):
        ctype, contested = classify_forecast_challenge(_row(0, "ebit_margin"), assumptions=ASSUMPTIONS)
        self.assertEqual((ctype, contested), ("reinvestment_capex", "capex_pct_revenue"))

    def test_all_non_reinvestment_types_are_unsupported_without_ai(self):
        for metric, raw in [
            ("dep_amort_pct_revenue", None),
            (
                "ebit_margin",
                {
                    "assumption_metric": "ebit_margin",
                    "challenge": "Margin expansion lacks support.",
                    "mechanism_flaw": "Pricing cannot lift margin.",
                    "suggested_review": "Check guided margin.",
                    "evidence_ids": ["E_OLD"],
                },
            ),
            (
                "renewal_revenue",
                {
                    "assumption_metric": "renewal_revenue",
                    "challenge": "Renewal revenue may be optimistic.",
                    "mechanism_flaw": "Renewals might soften.",
                    "suggested_review": "Obtain a survey.",
                    "evidence_ids": ["E_OLD"],
                },
            ),
        ]:
            with self.subTest(metric=metric):
                ai, acquire = _FakeAI(), _Acquire([])
                result = _run(rows=[_row(0, metric, raw=raw)], ai=ai, acquire=acquire)
                self.assertEqual(result["mode"], "unsupported_challenge_type")
                self.assertTrue(result["manual_review_required"])
                self.assertEqual(ai.calls, [])
                self.assertEqual(acquire.descriptors, [])


class AiStepTests(unittest.TestCase):
    def test_exactly_one_ai_call_with_single_allowed_template(self):
        ai = _FakeAI()
        result = _run(ai=ai, acquire=_Acquire([_filing("F1", _fwd(5))]))
        self.assertEqual(len(ai.calls), 1)
        self.assertEqual(result["verification_target"]["template_id"], "forward_capex_percent_of_revenue")
        self.assertIn("period_absent", result["two_sided_test"]["decisive_falsifiers"])
        self.assertEqual(result["two_sided_test"]["decisive_falsifiers"], list(DECISIVE_FALSIFIERS))

    def test_ai_url_or_wrong_template_fails_closed_before_acquisition(self):
        for payload in (
            _capex_ai_payload(template_id="capex_cashflow_reconciliation"),
            _capex_ai_payload(verification_target={"disclosure_type": "see https://example.com/filing.htm for capex", "rationale": "r" * 30}),
            {"template_id": "forward_capex_percent_of_revenue"},
        ):
            with self.subTest(payload=str(payload)[:60]):
                ai, acquire = _FakeAI(payload), _Acquire([])
                result = _run(ai=ai, acquire=acquire)
                self.assertEqual(result["mode"], "ai_invalid")
                self.assertEqual(acquire.descriptors, [])

    def test_ai_error_and_missing_client_fail_closed(self):
        result = _run(ai=_FakeAI(error=RuntimeError("boom")), acquire=_Acquire([]))
        self.assertEqual(result["mode"], "ai_error")
        direct = run_forecast_challenge_evidence_check(
            ai_client=None,
            adversarial_validation=_validation(_row(0, "ebit_margin")),
            assumptions=deepcopy(ASSUMPTIONS),
            evidence=deepcopy(EXISTING),
            profile=deepcopy(PROFILE),
            subject=dict(SUBJECT),
            as_of=AS_OF,
            acquire_filing=_Acquire([]),
        )
        self.assertEqual(direct["mode"], "ai_unavailable")
        self.assertFalse(direct["revalidate_once"])


class AcquisitionTests(unittest.TestCase):
    def test_descriptor_is_bounded_deterministic_and_url_free(self):
        acquire = _Acquire([_filing("F1", _fwd(5))])
        result = _run(acquire=acquire)
        self.assertEqual(len(acquire.descriptors), 1)
        descriptor = acquire.descriptors[0]
        self.assertEqual(descriptor["source_route"], "sec_filing_search")
        self.assertEqual(descriptor["max_filings"], 1)
        self.assertNotIn("http", str(descriptor).lower())
        self.assertTrue(set(descriptor["forms"]) <= {"10-K", "20-F", "10-Q", "8-K", "6-K"})
        self.assertEqual(result["acquisition"]["call_count"], 1)

    def test_acquisition_unavailable_or_error_leaves_manual_review(self):
        self.assertEqual(_run(acquire=None)["mode"], "acquisition_unavailable")
        errored = _run(acquire=_Acquire(error=RuntimeError("offline cache miss")))
        self.assertEqual(errored["mode"], "acquisition_error")
        self.assertFalse(errored["revalidate_once"])


class DecisiveYearMatchedTests(unittest.TestCase):
    def test_support_uses_specific_year_value_not_horizon_mean(self):
        # FY2026 consumed value is 5%; the horizon mean 7% would not support 5%.
        result = _run(acquire=_Acquire([_filing("F1", _fwd(5, "fiscal 2026"))]))
        self.assertEqual(result["evidence_disposition"], "decisive_support")
        self.assertTrue(result["revalidate_once"])
        self.assertEqual(result["decisive_evidence_ids"], ["F1"])
        obs = result["audit"]["observations"][0]
        self.assertEqual((obs["fiscal_year"], obs["forecast_index"], obs["forecast_value"]), (2026, 0, 0.05))
        self.assertEqual(result["forecast_values"], [0.05, 0.06, 0.07, 0.08, 0.09])
        self.assertNotIn("forecast_value", result)
        self.assertFalse(result["overwrite_forecast"])

    def test_relative_next_fiscal_year_matches_first_consumed_year(self):
        result = _run(acquire=_Acquire([_filing("F1", "Management expects capital expenditure of 5% of revenue next fiscal year.")]))
        self.assertEqual(result["evidence_disposition"], "decisive_support")

    def test_contradiction_uses_that_years_value(self):
        # FY2027 consumed value is 6%; 12% contradicts that year specifically.
        result = _run(acquire=_Acquire([_filing("F1", _fwd(12, "fiscal 2027", phrase="capex"))]))
        self.assertEqual(result["evidence_disposition"], "decisive_contradiction")
        self.assertTrue(result["revalidate_once"])

    def test_explicit_assumption_years_take_priority(self):
        assumptions = deepcopy(ASSUMPTIONS)
        for row in assumptions:
            if row["metric"] == "capex_pct_revenue":
                row["years"] = [2027, 2028, 2029, 2030, 2031]
        result = _run(assumptions=assumptions, acquire=_Acquire([_filing("F1", _fwd(5, "fiscal 2027"))]))
        self.assertEqual(result["evidence_disposition"], "decisive_support")
        self.assertEqual(result["audit"]["contested_assumption"]["base_year_source"], "assumption_row_years")

    def test_distinct_decisive_values_same_year_are_contested_mixed(self):
        acquire = _Acquire([_filing("F1", _fwd(6, "fiscal 2027")), _filing("F2", _fwd(7, "fiscal 2027"))])
        result = _run(acquire=acquire)
        self.assertEqual(result["evidence_disposition"], "mixed")
        self.assertFalse(result["revalidate_once"])
        self.assertEqual(result["verified_evidence"], [])

    def test_grey_zone_vs_specific_year_is_inconclusive(self):
        result = _run(acquire=_Acquire([_filing("F1", _fwd(8, "fiscal 2026"))]))  # 5% year: 3pp gap
        self.assertFalse(result["revalidate_once"])
        self.assertTrue(result["manual_review_required"])


class FalsifierTests(unittest.TestCase):
    CASES: ClassVar[list] = [
        ("historical_past", "Capital expenditure was 5% of revenue in fiscal 2025.", "historical_not_forward"),
        ("historical_money_no_denominator", "Purchases of property and equipment were $500 million in fiscal 2026.", "metric_not_bound_to_percentage"),
        (
            "unrelated_percentage_same_sentence",
            "Management expects capital expenditure of 5% of revenue in fiscal 2026, while revenue growth of 20% is expected.",
            "unrelated_number_in_sentence",
        ),
        (
            "unrelated_money_same_sentence",
            "Management expects capital expenditure of 5% of revenue in fiscal 2026 on $500 million of planned spending.",
            "unrelated_number_in_sentence",
        ),
        ("period_absent", "Management expects capital expenditure of 5% of revenue.", "period_absent"),
        ("multi_year", "Management expects capital expenditure of 5% of revenue over the next five years.", "multi_year_or_range_scope"),
        ("range_period", "Management expects capital expenditure of 5% of revenue in fiscal years 2026-2028.", "multi_year_or_range_scope"),
        ("base_year", _fwd(5, "fiscal 2025"), "period_is_base_or_past_year"),
        ("not_consumed_year", _fwd(5, "fiscal 2031"), "period_not_a_consumed_forecast_year"),
        (
            "adjusted_basis",
            "Management expects adjusted capital expenditure of 5% of revenue in fiscal 2026 on a constant currency basis.",
            "adjusted_or_noncomparable_basis",
        ),
        ("maintenance_subset", _fwd(5, "fiscal 2026", phrase="maintenance capital expenditure"), "net_or_maintenance_capex_subset_scope"),
        ("third_party", "Analysts expect capital expenditure of 5% of revenue in fiscal 2026.", "third_party_attribution"),
        ("hedged", "Capital expenditure may be 5% of revenue in fiscal 2026.", "hedged_or_conditional"),
    ]

    def test_each_falsifier_stays_corroborative_manual(self):
        for name, sentence, falsifier in self.CASES:
            with self.subTest(name=name):
                result = _run(acquire=_Acquire([_filing("F1", sentence)]))
                self.assertFalse(result["revalidate_once"], result)
                self.assertEqual(result["verified_evidence"], [])
                self.assertTrue(result["manual_review_required"])
                self.assertIn(falsifier, _falsifiers(result), result["audit"].get("observations"))

    def test_stale_quote_under_new_id_is_not_new_evidence(self):
        sentence = _fwd(5, "fiscal 2026")
        existing = [_filing("E_OLD", sentence)]
        result = _run(evidence=existing, acquire=_Acquire([_filing("FRESH_ID", sentence)]))
        self.assertFalse(result["revalidate_once"])
        self.assertEqual(result["verified_evidence"], [])
        self.assertIn("quote_not_new_existing_evidence", result["rejected_evidence"][0]["reasons"])

    def test_negated_disclosure_stays_manual(self):
        result = _run(acquire=_Acquire([_filing("F1", "Management does not expect capital expenditure of 5% of revenue in fiscal 2026.")]))
        self.assertFalse(result["revalidate_once"])
        self.assertEqual(result["verified_evidence"], [])


class FailClosedVerificationTests(unittest.TestCase):
    def test_subject_mismatch_undated_future_and_not_fresh_are_rejected(self):
        cases = [
            _filing("F1", _fwd(5), company_id="peerco", publisher="SEC EDGAR / Peer Co"),
            _filing("F2", _fwd(5), available_at="", metadata={}),
            _filing("F3", _fwd(5), available_at="2026-06-30", metadata={"period_end": "2026-06-30"}),
            _filing("E_OLD", _fwd(6)),
            _filing("F4", _fwd(5), kind="news_headline"),
            _filing("F5", "Revenue commentary mentioned pricing and market share gains."),
        ]
        for record in cases:
            with self.subTest(eid=record["evidence_id"]):
                result = _run(acquire=_Acquire([record]))
                self.assertFalse(result["revalidate_once"])
                self.assertEqual(result["verified_evidence"], [])
                self.assertTrue(result["rejected_evidence"])

    def test_unrelated_challenges_are_never_cleared_or_overwritten(self):
        rows = [
            _row(0, "ebit_margin"),
            _row(
                1,
                "revenue_growth",
                raw={
                    "assumption_metric": "revenue_growth",
                    "challenge": "Growth too high.",
                    "mechanism_flaw": "Demand falls.",
                    "suggested_review": "Review.",
                    "evidence_ids": [],
                },
            ),
        ]
        result = _run(rows=rows, acquire=_Acquire([_filing("F1", _fwd(5))]))
        self.assertEqual(result["selected_challenge"]["challenge_index"], 0)
        self.assertFalse(result["overwrite_forecast"])
        self.assertFalse(result["clear_selected_challenge"])
        self.assertEqual(result["two_sided_test"]["forecast_year_values"][0], {"index": 0, "fiscal_year": 2026, "value": 0.05})


if __name__ == "__main__":
    unittest.main()
