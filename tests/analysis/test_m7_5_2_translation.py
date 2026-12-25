"""Milestone 7.5.2 WP1/WP2 — translation treatment and eligibility provenance regression tests."""

from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from invest.analysis.financials import _extract_cover_share_info
from invest.analysis.translation import (
    TREATMENT_AMBIGUOUS,
    TREATMENT_NOT_APPLICABLE,
    TREATMENT_REQUIRED_UNAVAILABLE,
    TREATMENT_UNVERIFIED_SHARE_CLASS,
    TREATMENT_VERIFIED_IDENTITY,
    TREATMENT_VERIFIED_NON_IDENTITY,
    assess_translation_treatment,
    build_eligibility_provenance,
)
from invest.dev.stages import revalidate_components

ROOT = Path(__file__).resolve().parents[2]
RESEARCH = ROOT / ".cache" / "reports" / "research"
ANALYZE = ROOT / ".cache" / "invest" / "analyze"
FIXTURES = ROOT / "fixtures" / "real" / "statements"


class _FakeSec:
    def __init__(self, text: str):
        self.text = text

    def fetch_filing_document(self, *_args, **_kwargs):
        return self.text.encode("utf-8"), type("Response", (), {"retrieved_at": "recorded"})()


def _load_doc(path: Path) -> dict:
    document = json.loads(path.read_text(encoding="utf-8"))
    return document["results"][0] if isinstance(document.get("results"), list) and document["results"] else document


def _cover_fixture(name: str) -> dict:
    text = (FIXTURES / name).read_text(encoding="utf-8")
    return _extract_cover_share_info(_FakeSec(text), "0", {"accession": "fixture", "primary_document": name, "form": "20-F"})


def _with_cover(document: dict, cover: dict) -> dict:
    updated = copy.deepcopy(document)
    fp = updated.setdefault("financial_package", {})
    quality = fp.setdefault("financial_data_quality", {})
    listing = quality.setdefault("listing_security", {})
    listing["filing_cover_extraction"] = cover
    listing["instrument_kind"] = cover.get("instrument_kind")
    if cover.get("ads_ratio") and cover.get("instrument_kind") == "depositary_receipt":
        listing["ads_ratio_estimate"] = {
            "ratio": cover["ads_ratio"],
            "confidence": "high",
            "status": "verified_from_annual_filing_cover_ads_disclosure",
            "source": "annual filing ADS ratio disclosure",
        }
        fp["ads_ratio"] = listing["ads_ratio_estimate"]
        updated["ads_ratio_estimate"] = listing["ads_ratio_estimate"]
    return updated


class CoverSecurityIdentityExtractionTests(unittest.TestCase):
    """The cover-page registration table distinguishes ordinary shares from depositary receipts."""

    def test_ordinary_share_cross_listings(self):
        asml = _cover_fixture("asml_20f_cover_excerpt.htm")
        race = _cover_fixture("race_20f_cover_excerpt.htm")
        for cover, symbol in ((asml, "ASML"), (race, "RACE")):
            self.assertEqual(cover["instrument_kind"], "ordinary_share")
            self.assertIsNone(cover["ads_ratio"])
            self.assertIn(symbol, cover["security_title"])

    def test_depositary_receipts_and_ratios(self):
        tsm = _cover_fixture("tsm_20f_cover_excerpt.htm")
        nvo = _cover_fixture("nvo_20f_cover_excerpt.htm")
        self.assertEqual(tsm["instrument_kind"], "depositary_receipt")
        self.assertEqual(tsm["ads_ratio"], 5.0)
        self.assertEqual(nvo["instrument_kind"], "depositary_receipt")
        self.assertEqual(nvo["ads_ratio"], 1.0)


class TranslationTreatmentTests(unittest.TestCase):
    """Explicit mapping of instrument/currency evidence to treatment outcomes."""

    def test_us_domestic_ordinary_share_with_low_ads_fallback_never_requires_adr_conversion(self):
        for name, _expected_ratio in (("ADBE_72g.json", 5.47), ("NFLX_72g2.json", None), ("amzn.json", None)):
            path = RESEARCH / name
            if not path.exists():
                continue
            document = _load_doc(path)
            treatment = assess_translation_treatment(document=document)
            self.assertEqual(treatment["instrument"]["kind"], "ordinary_share")
            self.assertFalse(treatment["share_ratio"]["required"])
            self.assertTrue(treatment["share_ratio"]["verified"])
            self.assertFalse(treatment["blocking"])
            self.assertIn(treatment["treatment"], {TREATMENT_NOT_APPLICABLE, TREATMENT_VERIFIED_IDENTITY})
            self.assertEqual(treatment["currencies"]["reporting"], treatment["currencies"]["valuation"])
            self.assertEqual(treatment["currencies"]["reporting"], "USD")
            self.assertTrue(treatment["fx"]["same_currency"])
            self.assertFalse(treatment["fx"]["required"])

    def test_asml_and_ferrari_are_cross_listed_ordinary_shares_requiring_fx_only(self):
        asml = _with_cover(_load_doc(RESEARCH / "asml.json"), _cover_fixture("asml_20f_cover_excerpt.htm"))
        race = _with_cover(_load_doc(ANALYZE / "race" / "analysis.json"), _cover_fixture("race_20f_cover_excerpt.htm"))
        for document in (asml, race):
            treatment = assess_translation_treatment(document=document)
            self.assertEqual(treatment["instrument"]["kind"], "ordinary_share")
            self.assertFalse(treatment["share_ratio"]["required"])
            self.assertEqual(treatment["share_ratio"]["ratio"], 1.0)
            self.assertTrue(treatment["fx"]["required"])
            self.assertTrue(treatment["fx"]["verified"])
            self.assertFalse(treatment["blocking"])
            self.assertEqual(treatment["treatment"], TREATMENT_VERIFIED_NON_IDENTITY)

    def test_tsm_and_nvo_depositary_receipts_have_verified_disclosed_ratios(self):
        tsm = _load_doc(ANALYZE / "tsm" / "analysis.json")
        treatment = assess_translation_treatment(document=tsm)
        self.assertEqual(treatment["instrument"]["kind"], "depositary_receipt")
        self.assertTrue(treatment["share_ratio"]["required"])
        self.assertTrue(treatment["share_ratio"]["verified"])
        self.assertEqual(treatment["share_ratio"]["ratio"], 5.0)
        self.assertTrue(treatment["fx"]["required"])
        self.assertTrue(treatment["fx"]["verified"])
        self.assertEqual(treatment["treatment"], TREATMENT_VERIFIED_NON_IDENTITY)

        generic = json.loads((ROOT / "docs" / "audit" / "generic_analysis_results_final.json").read_text(encoding="utf-8"))
        nvo = next(row for row in generic["results"] if row.get("ticker") == "NVO")
        # Recorded low-confidence fallback is not accepted as ratio 1 by itself.
        unverified = assess_translation_treatment(document=nvo)
        self.assertEqual(unverified["instrument"]["kind"], "ambiguous")
        self.assertTrue(unverified["blocking"])
        self.assertEqual(unverified["treatment"], TREATMENT_AMBIGUOUS)
        # Verified filing-cover disclosure resolves it to a 1:1 depositary receipt.
        resolved = assess_translation_treatment(document=_with_cover(nvo, _cover_fixture("nvo_20f_cover_excerpt.htm")))
        self.assertEqual(resolved["instrument"]["kind"], "depositary_receipt")
        self.assertEqual(resolved["share_ratio"]["ratio"], 1.0)
        self.assertTrue(resolved["share_ratio"]["verified"])
        self.assertFalse(resolved["blocking"])
        self.assertEqual(resolved["treatment"], TREATMENT_VERIFIED_NON_IDENTITY)

    def test_unverified_share_class_and_required_fx_remain_blocked(self):
        doc = {
            "identity": {"ticker": "XYZ", "cik": "123", "exchange": "NYSE"},
            "market": {"price_currency": "USD", "exchange": "NYSE"},
            "financial_package": {
                "reporting_currency": "EUR",
                "fx_translation": {"status": "verified", "rate": 1.1},
                "financial_data_quality": {"annual_filing": {"form": "20-F"}},
                "ads_ratio": {"ratio": 1.0, "confidence": "low", "status": "fallback_one_no_market_cross_check"},
            },
        }
        ambiguous = assess_translation_treatment(document=doc)
        self.assertEqual(ambiguous["instrument"]["kind"], "ambiguous")
        self.assertEqual(ambiguous["treatment"], TREATMENT_AMBIGUOUS)
        doc["financial_package"]["financial_data_quality"]["listing_security"] = {
            "filing_cover_extraction": {"instrument_kind": "depositary_receipt"},
            "ads_ratio_estimate": {"ratio": 1.0, "confidence": "low", "status": "fallback_one_no_market_cross_check"},
        }
        unverified = assess_translation_treatment(document=doc)
        self.assertEqual(unverified["treatment"], TREATMENT_UNVERIFIED_SHARE_CLASS)
        self.assertTrue(unverified["blocking"])
        doc["financial_package"]["financial_data_quality"]["listing_security"]["ads_ratio_estimate"] = {
            "ratio": 2.0,
            "confidence": "high",
            "status": "verified_from_annual_filing_cover_ads_disclosure",
        }
        doc["financial_package"]["ads_ratio"] = doc["financial_package"]["financial_data_quality"]["listing_security"]["ads_ratio_estimate"]
        doc["financial_package"]["fx_translation"] = {"status": "missing"}
        fx_missing = assess_translation_treatment(document=doc)
        self.assertEqual(fx_missing["treatment"], TREATMENT_REQUIRED_UNAVAILABLE)
        self.assertTrue(fx_missing["blocking"])

    def test_share_ratio_also_distinguishes_same_currency_ordinary_identity(self):
        doc = {
            "identity": {"ticker": "ABC", "cik": "1", "exchange": "NYSE"},
            "market": {"price_currency": "USD"},
            "financial_package": {
                "reporting_currency": "USD",
                "fx_translation": {"status": "verified", "rate": 1.0, "source": "same_currency"},
                "financial_data_quality": {"annual_filing": {"form": "10-K"}},
                "ads_ratio": {"ratio": 1.0, "confidence": "low", "status": "estimated_from_sec_shares_vs_market_cap_and_price"},
            },
        }
        treatment = assess_translation_treatment(document=doc)
        self.assertEqual(treatment["instrument"]["kind"], "ordinary_share")
        self.assertFalse(treatment["share_ratio"]["required"])
        self.assertTrue(treatment["fx"]["same_currency"])
        self.assertEqual(treatment["treatment"], TREATMENT_VERIFIED_IDENTITY)
        self.assertFalse(treatment["blocking"])


class RevalidationProvenanceTests(unittest.TestCase):
    """WP1 isolated revalidation must pass the same stale metrics and treatment as production."""

    def test_revalidation_uses_stale_metrics_and_translation_treatment(self):
        path = RESEARCH / "asml.json"
        if not path.exists():
            self.skipTest("cached ASML research fixture unavailable")
        document = _load_doc(path)
        document = _with_cover(document, _cover_fixture("asml_20f_cover_excerpt.htm"))
        stale = (document["financial_package"].get("company_inputs") or {}).get("stale_metrics") or {}
        self.assertTrue(stale)
        result = revalidate_components(document)
        self.assertEqual(result["provenance"]["stale_metric_count"], len(stale))
        self.assertEqual(result["provenance"]["stale_metrics_used"], sorted(stale))
        self.assertEqual(result["provenance"]["translation_treatment"], TREATMENT_VERIFIED_NON_IDENTITY)
        self.assertFalse(result["provenance"]["fx_ads_low_confidence"])
        # Claim-bound records retain the stale observation evidence instead of dropping it.
        records = [*(result["claims_bounds"].get("claim_bounds") or []), *(result["claims_bounds"].get("unbounded_items") or [])]
        self.assertTrue(any(row.get("stale_observation") for row in records))

    def test_stale_observation_changes_claim_bound_interpretation_without_peer_evidence(self):
        path = RESEARCH / "lly.json"
        if not path.exists():
            self.skipTest("cached LLY research fixture unavailable")
        document = _load_doc(path)
        # Remove the peer ratio evidence so the only surviving evidence is the stale observation.
        document["peers"] = {"peer_metrics": {}}
        stale = (document["financial_package"].get("company_inputs") or {}).get("stale_metrics") or {}
        self.assertIn("minority_interest", stale)
        result = revalidate_components(document)
        records = result["claims_bounds"].get("unbounded_items") or []
        lease = next(row for row in records if row.get("item") == "minority_interest")
        self.assertIsNone(lease["bound"])
        self.assertEqual(lease["method"], "unbounded")
        self.assertIsNotNone(lease["stale_observation"])
        self.assertIn("stale observation", lease["basis"])
        self.assertIn("minority_interest", lease["stale_observation"]["source"])
        # With stale_metrics omitted (the old WP1.1 bug) the same record loses its stale evidence.
        old = copy.deepcopy(document)
        old["financial_package"].setdefault("company_inputs", {})["stale_metrics"] = {}
        old_result = revalidate_components(old)
        old_lease = next(row for row in (old_result["claims_bounds"].get("unbounded_items") or []) if row.get("item") == "minority_interest")
        self.assertIsNone(old_lease["stale_observation"])
        self.assertIn("no stale observation", old_lease["basis"])

    def test_ordinary_share_low_ads_no_longer_produces_translation_refusal(self):
        path = RESEARCH / "NFLX_72g2.json"
        if not path.exists():
            self.skipTest("cached NFLX research fixture unavailable")
        document = _load_doc(path)
        result = revalidate_components(document)
        self.assertFalse(result["provenance"]["fx_ads_low_confidence"])
        self.assertNotIn("low_confidence_fx_ads_translation", result["publication_blockers"])
        # WP1 (7.5.3): peer-derived claim percentiles are sensitivity-only; the frozen NFLX document
        # without post-WP1 issuer-specific corroboration is no longer publishable even though the
        # inappropriate ADS/FX translation refusal is removed.
        self.assertFalse(result["eligibility"]["point_estimate_publishable"])
        self.assertTrue(any("unbounded_senior_claims" in item for item in result["eligibility"].get("analytical_blockers") or []))
        provenance, treatment = build_eligibility_provenance(document=document)
        self.assertFalse(provenance["fx_ads_low_confidence"])
        self.assertEqual(treatment["instrument"]["kind"], "ordinary_share")


if __name__ == "__main__":
    unittest.main()
