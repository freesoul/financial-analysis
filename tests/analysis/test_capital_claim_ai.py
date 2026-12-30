"""Section 3.1 bounded AI capital-claim locator tests (offline, scripted AI only).

The fake client returns candidate spans; trusted deterministic code must verify or reject them.
No live calls, no ``.env`` reads beyond what the production preparation already performs offline.
"""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from invest.analysis.capital_claim_ai import ROLE, recover_capital_claims_with_ai
from invest.analysis.financial_reconciliation import prepare_financial_package_evidence

_TRUE_TEXT = (
    "Acme Corp Consolidated Balance Sheets (in millions of U.S. dollars) December 31, 2025 December 31, 2024 "
    "Assets $ 500 $ 470 Total liabilities $ 270 $ 260 "
    "Stockholders' equity: Common stock $ 10 $ 10 Retained earnings $ 190 $ 180 "
    "Total stockholders' equity $ 200 $ 190 Noncontrolling interests 30 25 Total equity $ 230 $ 215 "
    "Consolidated Statements of Operations Net income $ 40 $ 35 "
    "Consolidated Statements of Cash Flows Operating activities cash provided $ 50"
)
_ZERO_TEXT = (
    "Acme Corp Consolidated Balance Sheets (in millions of U.S. dollars) December 31, 2025 December 31, 2024 "
    "Assets $ 500 $ 470 Total liabilities $ 300 $ 290 "
    "Stockholders' equity: Common stock $ 10 $ 10 Retained earnings $ 190 $ 180 "
    "Total stockholders' equity $ 200 $ 190 Noncontrolling interests 0 0 Total equity $ 200 $ 190"
)
_DASH_TEXT = (
    "Acme Corp Consolidated Balance Sheets (in millions of U.S. dollars) December 31, 2025 December 31, 2024 "
    "Assets $ 500 $ 470 Total liabilities $ 300 $ 290 "
    "Stockholders' equity: Common stock $ 10 $ 10 Retained earnings $ 190 $ 180 "
    "Total stockholders' equity $ 200 $ 190 Noncontrolling interests — — Total equity $ 200 $ 190"
)
_INVERTED_TEXT = (
    "Acme Corp Consolidated financial statements (in millions of U.S. dollars) December 31, 2025 "
    "Note 5 Investments. The Company holds a minority interest in an entity, Beta Corp, "
    "with a carrying amount of $40 million at December 31, 2025. "
    "Total stockholders' equity $ 200 Net income $ 40 Operating activities $ 50"
)

_FILING = {
    "form": "10-K",
    "accession": "0000123456-25-000001",
    "primary_document": "acme-20251231.htm",
    "source_url": "https://www.sec.gov/Archives/edgar/data/1234567890/000012345625000001/acme-20251231.htm",
    "report_date": "2025-12-31",
    "period_end": "2025-12-31",
    "filing_date": "2026-02-10",
    "cik": "1234567890",
}
_ISSUER = {"cik": "1234567890", "ticker": "ACME", "name": "Acme Corp"}


def _candidate(**overrides) -> dict:
    candidate = {
        "claim": "minority_interest",
        "excerpt_id": "excerpt-1",
        "quote": "Noncontrolling interests 30 25",
        "value_text": "30",
        "column_index": 0,
        "period_end": "2025-12-31",
        "scope": "consolidated",
        "currency": "USD",
        "scale": "millions",
        "issuer_cik": "1234567890",
        "ticker": "ACME",
        "accession": "0000123456-25-000001",
    }
    candidate.update(overrides)
    return candidate


class _FakeLocator:
    """Scripted locator client recording calls; optionally raises instead of returning."""

    def __init__(self, payload=None, *, error: Exception | None = None) -> None:
        self.payload = payload
        self.error = error
        self.calls: list[dict] = []
        self.stage = None
        self.ticker = None
        self.use_result_cache = True

    def chat_json(self, role, system, user, *, max_output_tokens=700, **kwargs):
        """Record the call and return the scripted payload (or raise the scripted error)."""
        self.calls.append(
            {"role": role, "system": system, "user": user, "max_output_tokens": max_output_tokens, "kwargs": kwargs}
        )
        if self.error is not None:
            raise self.error
        return copy.deepcopy(self.payload)

    def usage_summary(self) -> dict:
        """Return zero-cost synthetic usage."""
        return {"calls": len(self.calls), "estimated_cost_eur": 0.0}


def _target(**overrides) -> dict:
    target = {
        "stockholders_equity": 200.0,
        "equity_including_nci": 230.0,
        "claim_statuses": {"minority_interest": "no_disclosure_detected"},
        "claim_evidence": {
            "minority_interest": {"status": "no_disclosure_detected", "basis": "term present, no value extracted", "value_m": None}
        },
    }
    target.update(overrides)
    return target


def _run(ai_client, plain_text: str, targets: list[dict], **overrides) -> dict:
    kwargs = {
        "ai_client": ai_client,
        "plain_text": plain_text,
        "filing": dict(_FILING),
        "issuer": dict(_ISSUER),
        "expected_period_end": "2025-12-31",
        "reporting_currency": "USD",
        "cutoff": "2026-03-01T00:00:00Z",
        "unresolved_claims": ["minority_interest"],
        "targets": targets,
    }
    kwargs.update(overrides)
    return recover_capital_claims_with_ai(**kwargs)


def _rejected_reasons(audit: dict) -> str:
    return " ".join(reason for row in audit["rejected"] for reason in row.get("reasons", [])).lower()


class TrueClaimTests(unittest.TestCase):
    """Verified-span acceptance paths."""

    def test_true_consolidated_nci_cell_is_verified_and_applied_once(self):
        target = _target()
        ai = _FakeLocator({"candidates": [_candidate()]})
        audit = _run(ai, _TRUE_TEXT, [target])

        self.assertEqual(audit["status"], "accepted")
        self.assertEqual(audit["calls"], 1)
        self.assertEqual(len(ai.calls), 1)
        self.assertEqual(ai.calls[0]["role"], ROLE)
        self.assertLessEqual(ai.calls[0]["max_output_tokens"], 700)
        self.assertIn("Noncontrolling interests 30 25", ai.calls[0]["user"])
        self.assertEqual(target["minority_interest"], 30.0)
        self.assertEqual(target["claim_statuses"]["minority_interest"], "directly_verified")
        evidence = target["claim_evidence"]["minority_interest"]
        self.assertEqual(evidence["value_m"], 30.0)
        self.assertEqual(evidence["period_end"], "2025-12-31")
        self.assertEqual(evidence["currency"], "USD")
        self.assertEqual(evidence["scale"], "millions")
        self.assertEqual(audit["accepted"][0]["value_m"], 30.0)
        self.assertTrue(audit["issuer_binding"]["evidenced_in_filing_text"])
        self.assertEqual(audit["issuer_binding"]["evidence"], "issuer_name_in_filing_text")

    def test_explicit_zero_cell_is_verified_zero(self):
        target = _target(equity_including_nci=200.0, stockholders_equity=200.0)
        ai = _FakeLocator(
            {"candidates": [_candidate(quote="Noncontrolling interests 0 0", value_text="0")]}
        )
        audit = _run(ai, _ZERO_TEXT, [target])

        self.assertEqual(audit["status"], "accepted")
        self.assertEqual(target["minority_interest"], 0.0)
        self.assertEqual(target["claim_statuses"]["minority_interest"], "verified_zero")

    def test_dash_cell_stays_unresolved_not_zero(self):
        target = _target(equity_including_nci=200.0, stockholders_equity=200.0)
        before = copy.deepcopy(target)
        ai = _FakeLocator(
            {"candidates": [_candidate(quote="Noncontrolling interests — —", value_text="—")]}
        )
        audit = _run(ai, _DASH_TEXT, [target])

        self.assertEqual(audit["status"], "rejected_all_unchanged")
        self.assertEqual(target, before)
        self.assertNotIn("minority_interest", target)
        self.assertIn("dash_cell_is_not_explicit_zero", _rejected_reasons(audit))

    def test_inferred_zero_without_explicit_cell_is_rejected(self):
        target = _target()
        before = copy.deepcopy(target)
        ai = _FakeLocator({"candidates": [_candidate(quote="Noncontrolling interests", value_text="0")]})
        audit = _run(ai, _TRUE_TEXT, [target])

        self.assertNotEqual(audit["status"], "accepted")
        self.assertEqual(target, before)
        self.assertIn("value", _rejected_reasons(audit))


class StrictRejectionTests(unittest.TestCase):
    """Deterministic rejection of unverifiable or conflicting spans."""

    def test_issuer_own_minority_investment_in_another_entity_is_rejected(self):
        target = _target()
        before = copy.deepcopy(target)
        candidate = _candidate(
            quote="minority interest in an entity, Beta Corp, with a carrying amount of $40 million",
            value_text="40",
            column_index=None,
        )
        ai = _FakeLocator({"candidates": [candidate]})
        audit = _run(ai, _INVERTED_TEXT, [target])

        self.assertEqual(audit["status"], "rejected_all_unchanged")
        self.assertEqual(len(ai.calls), 1)
        self.assertEqual(target, before)
        self.assertIn("investment_in_other_entity", _rejected_reasons(audit))

    def test_stale_other_period_column_is_rejected(self):
        target = _target()
        before = copy.deepcopy(target)
        ai = _FakeLocator(
            {"candidates": [_candidate(value_text="25", column_index=1, period_end="2024-12-31")]}
        )
        audit = _run(ai, _TRUE_TEXT, [target])

        self.assertEqual(target, before)
        self.assertIn("period", _rejected_reasons(audit))

    def test_ambiguous_column_without_index_is_rejected(self):
        target = _target()
        before = copy.deepcopy(target)
        candidate = _candidate()
        candidate.pop("column_index")
        ai = _FakeLocator({"candidates": [candidate]})
        audit = _run(ai, _TRUE_TEXT, [target])

        self.assertEqual(target, before)
        self.assertIn("ambiguous_period", _rejected_reasons(audit))

    def test_note_reference_number_is_not_a_row_cell(self):
        # Regression: "(Note 5)" must never supply a column-0 value of 5, and the whole row
        # fails closed even when the candidate points at the genuine first cell (30).
        text = _TRUE_TEXT.replace(
            "Noncontrolling interests 30 25", "Noncontrolling interests (Note 5) 30 25"
        )
        for value_text in ("5", "30"):
            with self.subTest(value_text=value_text):
                target = _target()
                before = copy.deepcopy(target)
                ai = _FakeLocator(
                    {
                        "candidates": [
                            _candidate(
                                quote="Noncontrolling interests (Note 5) 30 25",
                                value_text=value_text,
                            )
                        ]
                    }
                )
                audit = _run(ai, text, [target])

                self.assertEqual(target, before)
                self.assertIn("note_reference", _rejected_reasons(audit))

    def test_truncated_row_fails_closed(self):
        target = _target()
        before = copy.deepcopy(target)
        ai = _FakeLocator(
            {"candidates": [_candidate(quote="Noncontrolling interests 30", value_text="30")]}
        )
        audit = _run(ai, _TRUE_TEXT, [target])

        self.assertEqual(target, before)
        self.assertIn("truncated_or_misaligned_row_cells", _rejected_reasons(audit))

    def test_row_without_claim_label_fails_closed(self):
        target = _target()
        before = copy.deepcopy(target)
        ai = _FakeLocator({"candidates": [_candidate(quote="30 25", value_text="30")]})
        audit = _run(ai, _TRUE_TEXT, [target])

        self.assertEqual(target, before)
        self.assertIn("row_label_missing_claim_term", _rejected_reasons(audit))

    def test_non_cell_between_row_cells_fails_closed(self):
        text = _TRUE_TEXT.replace(
            "Noncontrolling interests 30 25", "Noncontrolling interests 30 total 25"
        )
        target = _target()
        before = copy.deepcopy(target)
        ai = _FakeLocator(
            {
                "candidates": [
                    _candidate(
                        quote="Noncontrolling interests 30 total 25",
                        value_text="30",
                    )
                ]
            }
        )
        audit = _run(ai, text, [target])

        self.assertEqual(target, before)
        self.assertIn("non_cell_field_after_first_row_cell", _rejected_reasons(audit))

    def test_implied_nci_conflict_in_any_target_rejects(self):
        # Regression: an agreeing first target must not hide a conflicting second target.
        for order in ("agree_first", "conflict_first"):
            with self.subTest(order=order):
                agree = _target(equity_including_nci=230.0, stockholders_equity=200.0)
                conflict = _target(equity_including_nci=260.0, stockholders_equity=200.0)
                targets = [agree, conflict] if order == "agree_first" else [conflict, agree]
                before = copy.deepcopy(targets)
                ai = _FakeLocator({"candidates": [_candidate()]})
                audit = _run(ai, _TRUE_TEXT, targets)

                self.assertEqual(targets, before)
                self.assertIn("conflicting_with_reported_equity_subtotals", _rejected_reasons(audit))

    def test_currency_and_scale_mismatches_are_rejected(self):
        for overrides, marker in (
            ({"currency": "EUR"}, "currency"),
            ({"scale": "billions"}, "scale"),
        ):
            with self.subTest(overrides=overrides):
                target = _target()
                before = copy.deepcopy(target)
                ai = _FakeLocator({"candidates": [_candidate(**overrides)]})
                audit = _run(ai, _TRUE_TEXT, [target])
                self.assertEqual(target, before)
                self.assertIn(marker, _rejected_reasons(audit))

    def test_generic_dollar_sign_does_not_prove_currency(self):
        target = _target()
        before = copy.deepcopy(target)
        generic_text = _TRUE_TEXT.replace(" of U.S. dollars", "")
        self.assertIn("$", generic_text)
        ai = _FakeLocator({"candidates": [_candidate()]})
        audit = _run(ai, generic_text, [target])

        self.assertEqual(target, before)
        self.assertIn("currency", _rejected_reasons(audit))

    def test_issuer_and_filing_binding_mismatches_are_rejected(self):
        for overrides, marker in (
            ({"issuer_cik": "9999999999"}, "issuer_cik_mismatch"),
            ({"ticker": "OTHER"}, "issuer_ticker_mismatch"),
            ({"accession": "0000999999-25-000009"}, "accession_mismatch"),
        ):
            with self.subTest(overrides=overrides):
                target = _target()
                before = copy.deepcopy(target)
                ai = _FakeLocator({"candidates": [_candidate(**overrides)]})
                audit = _run(ai, _TRUE_TEXT, [target])
                self.assertEqual(target, before)
                self.assertIn(marker, _rejected_reasons(audit))

    def test_invented_quote_and_value_are_rejected(self):
        target = _target()
        before = copy.deepcopy(target)
        ai = _FakeLocator(
            {"candidates": [_candidate(quote="Noncontrolling interests 999 888", value_text="999")]}
        )
        audit = _run(ai, _TRUE_TEXT, [target])

        self.assertEqual(target, before)
        self.assertIn("excerpt", _rejected_reasons(audit))

    def test_conflicting_verified_candidates_write_nothing(self):
        target = _target(equity_including_nci=None, stockholders_equity=None)
        before = _target(equity_including_nci=None, stockholders_equity=None)
        other_text = _TRUE_TEXT + " Noncontrolling interests 45 44"
        candidates = [
            _candidate(),
            _candidate(quote="Noncontrolling interests 45 44", value_text="45"),
        ]
        ai = _FakeLocator({"candidates": candidates})
        audit = _run(ai, other_text, [target])

        self.assertEqual(target, before)
        self.assertIn("conflicting_verified_candidates", _rejected_reasons(audit))


class UnchangedObservationTests(unittest.TestCase):
    """Refusals, failures and protected observations never mutate targets."""

    def test_refusal_leaves_observations_unchanged(self):
        target = _target()
        before = copy.deepcopy(target)
        ai = _FakeLocator({"refusal": True, "candidates": []})
        audit = _run(ai, _TRUE_TEXT, [target])

        self.assertEqual(audit["status"], "refused_unchanged")
        self.assertEqual(audit["calls"], 1)
        self.assertEqual(target, before)
        self.assertNotIn("minority_interest", target)

    def test_locator_failure_leaves_observations_unchanged_without_leaking_message(self):
        target = _target()
        before = copy.deepcopy(target)
        ai = _FakeLocator(error=RuntimeError("boom-secret-detail"))
        audit = _run(ai, _TRUE_TEXT, [target])

        self.assertEqual(audit["status"], "failed:RuntimeError")
        self.assertEqual(target, before)
        self.assertNotIn("boom-secret-detail", json.dumps(audit))

    def test_verified_observation_is_never_modified(self):
        target = _target(
            minority_interest=12.0,
            claim_statuses={"minority_interest": "directly_verified"},
            claim_evidence={"minority_interest": {"status": "directly_verified", "value_m": 12.0, "basis": "original"}},
        )
        before = copy.deepcopy(target)
        ai = _FakeLocator({"candidates": [_candidate()]})
        audit = _run(ai, _TRUE_TEXT, [target])

        self.assertEqual(target, before)
        self.assertEqual(audit["accepted"], [])
        self.assertIn("not_modified", _rejected_reasons(audit))

    def test_conflicting_observation_is_never_modified(self):
        target = _target(
            claim_statuses={"minority_interest": "conflicting"},
            claim_evidence={"minority_interest": {"status": "conflicting", "value_m": None, "basis": "redeemable claim present"}},
        )
        before = copy.deepcopy(target)
        ai = _FakeLocator({"candidates": [_candidate()]})
        audit = _run(ai, _TRUE_TEXT, [target])

        self.assertEqual(target, before)
        self.assertIn("not_modified", _rejected_reasons(audit))


class GateTests(unittest.TestCase):
    """Zero-call gates before any locator invocation."""

    def test_no_call_without_unresolved_supported_claim(self):
        ai = _FakeLocator({"candidates": [_candidate()]})
        audit = _run(ai, _TRUE_TEXT, [_target()], unresolved_claims=["preferred_stock"])

        self.assertEqual(audit["status"], "skipped_no_unresolved_supported_claims")
        self.assertEqual(ai.calls, [])

    def test_no_call_without_matching_excerpts(self):
        ai = _FakeLocator({"candidates": [_candidate()]})
        audit = _run(ai, "Consolidated statements with no relevant claim term or number.", [_target()])

        self.assertEqual(audit["status"], "skipped_no_matching_cached_filing_excerpts")
        self.assertEqual(ai.calls, [])

    def test_no_call_when_issuer_not_evidenced_in_filing_text(self):
        # A perfectly echoing model cannot rescue a filing whose own text never identifies the
        # expected issuer: binding is proven from filing text/metadata, before any call.
        target = _target()
        before = copy.deepcopy(target)
        unbound_text = _TRUE_TEXT.replace("Acme Corp ", "")
        ai = _FakeLocator({"candidates": [_candidate()]})
        audit = _run(ai, unbound_text, [target])

        self.assertEqual(audit["status"], "skipped_issuer_identity_not_evidenced_in_filing_text")
        self.assertFalse(audit["issuer_binding"]["evidenced_in_filing_text"])
        self.assertEqual(ai.calls, [])
        self.assertEqual(target, before)

    def test_no_call_without_ai_client(self):
        target = _target()
        before = copy.deepcopy(target)
        audit = _run(None, _TRUE_TEXT, [target])

        self.assertEqual(audit["status"], "skipped_no_ai_client")
        self.assertEqual(target, before)


def _integration_package() -> dict:
    actuals = {
        "revenue": 100.0,
        "operating_income": 20.0,
        "net_income": 40.0,
        "assets": 500.0,
        "total_assets": 500.0,
        "liabilities": 270.0,
        "total_liabilities": 270.0,
        "equity": 200.0,
        "stockholders_equity": 200.0,
        "equity_including_nci": 230.0,
        "cash_and_equivalents": 50.0,
        "short_term_investments": 10.0,
        "operating_cash_flow": 30.0,
        "capex": 5.0,
        "depreciation_amortization": 8.0,
        "shares_outstanding": 100.0,
        "diluted_shares": 100.0,
        "total_debt": 20.0,
        "preferred_stock": 0.0,
        "lease_liabilities": 0.0,
    }
    return {
        "company_inputs": {
            "actuals": actuals,
            "annual_filing": dict(_FILING),
            "history": [
                {"period_end": "2024-12-31", "metrics": {"operating_cash_flow": 25.0}},
                {"period_end": "2025-12-31", "metrics": {"operating_cash_flow": 30.0}},
            ],
        },
        "reporting_currency": "USD",
        "financial_data_quality": {"annual_report_date": "2025-12-31", "annual_filing": dict(_FILING)},
    }


def _write_filing_cache(root: Path, text: str) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "filing.json").write_text(json.dumps({"url": _FILING["source_url"]}), encoding="utf-8")
    (root / "filing.body").write_text(text, encoding="utf-8")


class PrepareIntegrationTests(unittest.TestCase):
    """End-to-end prepare_financial_package_evidence wiring on a cached filing."""

    def _document(self, package: dict) -> dict:
        return {
            "identity": {"ticker": "ACME", "cik": "1234567890", "name": "Acme Corp"},
            "as_of": "2026-03-01T00:00:00Z",
            "financial_package": package,
        }

    def test_prepare_accepts_true_claim_and_reruns_bridge(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_root = Path(tmp) / "analyze"
            _write_filing_cache(cache_root, _TRUE_TEXT)
            package = _integration_package()
            ai = _FakeLocator({"candidates": [_candidate()]})
            prepared, assessment = prepare_financial_package_evidence(
                self._document(package),
                package=package,
                cache_root=cache_root,
                as_of="2026-03-01T00:00:00Z",
                ai_client=ai,
            )

        self.assertEqual(len(ai.calls), 1)
        actuals = prepared["financial_package"]["company_inputs"]["actuals"]
        self.assertEqual(actuals["minority_interest"], 30.0)
        self.assertEqual(assessment["ai_capital_claim_recovery"]["status"], "accepted")
        claims = prepared["financial_package"]["capital_claims"]
        self.assertEqual(claims["claims"]["minority_interest"]["status"], "directly_verified")
        self.assertEqual(claims["claims"]["minority_interest"]["value_m"], 30.0)
        self.assertNotIn("minority_interest", claims["unresolved_priority_claims"])
        self.assertEqual(claims["equity_bridge"]["components"]["minority_interest_deduction_m"], 30.0)
        completeness_claims = (prepared["financial_package"]["completeness"].get("capital_claims") or {})
        if completeness_claims:
            self.assertNotIn(
                (completeness_claims.get("minority_interest") or {}).get("status"),
                {"missing_and_unresolved", "no_disclosure_detected"},
            )

    def test_prepare_refusal_leaves_bridge_unresolved_and_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_root = Path(tmp) / "analyze"
            _write_filing_cache(cache_root, _TRUE_TEXT)
            package = _integration_package()
            ai = _FakeLocator({"refusal": True, "candidates": []})
            prepared, assessment = prepare_financial_package_evidence(
                self._document(package),
                package=package,
                cache_root=cache_root,
                as_of="2026-03-01T00:00:00Z",
                ai_client=ai,
            )

        actuals = prepared["financial_package"]["company_inputs"]["actuals"]
        self.assertIsNone(actuals.get("minority_interest"))
        self.assertEqual(assessment["ai_capital_claim_recovery"]["status"], "refused_unchanged")
        claims = prepared["financial_package"]["capital_claims"]
        self.assertIn("minority_interest", claims["unresolved_priority_claims"])
        self.assertFalse(claims["equity_bridge"]["ready"])

    def test_prepare_without_client_makes_no_ai_attempt(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_root = Path(tmp) / "analyze"
            _write_filing_cache(cache_root, _TRUE_TEXT)
            package = _integration_package()
            prepared, assessment = prepare_financial_package_evidence(
                self._document(package),
                package=package,
                cache_root=cache_root,
                as_of="2026-03-01T00:00:00Z",
            )

        actuals = prepared["financial_package"]["company_inputs"]["actuals"]
        self.assertIsNone(actuals.get("minority_interest"))
        audit = assessment["ai_capital_claim_recovery"]
        self.assertEqual(audit["status"], "skipped_no_ai_client")
        self.assertEqual(audit["calls"], 0)


if __name__ == "__main__":
    unittest.main()
