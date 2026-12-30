"""Tests for verified event reassessment in the deep event flow (AI optimisation §3.4).

The real production stage (``summarize_company_event_intelligence`` at deep depth) is exercised
with a stub AI client (scout + analyst only) and stubbed acquisition, covering the verified
applicable, verified exemption and incomplete-evidence paths. Gate-level tests cover duplicate,
future, conflicting and quantitative-magnitude guards. All offline; no live calls.
"""

# pylint: disable=missing-class-docstring,missing-function-docstring,line-too-long,too-many-public-methods

from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from invest.analysis.event_pipeline import _evidence_items_for_ai, summarize_company_event_intelligence
from invest.analysis.event_reassessment import evaluate_verified_event_reassessment

AS_OF = "2026-12-26"
EFFECTIVE = "2026-12-15"


class _Client:
    def __init__(self, payloads):
        self.payloads = payloads
        self.calls = 0
        self.spent_eur = 0.0

    def usage_summary(self):
        return {
            "calls": self.calls,
            "input_tokens": 100 * self.calls,
            "output_tokens": 50 * self.calls,
            "estimated_cost_eur": 0.001 * self.calls,
            "estimated_cost_usd": 0.001 * self.calls,
            "local_cache_calls": 0,
        }

    def chat_json(self, role, system, user, **_kwargs):  # pylint: disable=unused-argument
        self.calls += 1
        return copy.deepcopy(self.payloads[self.calls - 1])


def _document() -> dict:
    return {
        "ticker": "ACME",
        "as_of": AS_OF,
        "identity": {"ticker": "ACME", "company_id": "ACME", "name": "Acme Corp", "cik": "1"},
        "profile": {
            "company_name": "Acme Corp",
            "industry": "Semiconductors",
            "description": "Acme manufactures advanced chips and semiconductor manufacturing equipment sold to customers in China and the United States.",
            "products": ["advanced chips", "semiconductor manufacturing equipment"],
            "segments": ["Semiconductors"],
            "geography_revenue": [{"country": "China"}, {"country": "United States"}],
        },
        "research": {"business_model": {"summary": "Acme sells advanced chips to electronics manufacturers."}},
        "evidence": [],
    }


def _seed_item() -> dict:
    return {
        "item_id": "SEED_EV",
        "source_id": "google_news_rss",
        "title": "Acme faces possible export controls on advanced chips to China",
        "summary": "News reports Acme may face export controls on advanced chips sold to China; applicability unresolved.",
        "text": "News reports Acme may face export controls on advanced chips sold to China; applicability unresolved and no official rule text has been obtained.",
        "url": "https://news.example/acme-export-controls",
        "document_id": "SEED-DOC-1",
        "published_at": "2026-12-10T09:00:00Z",
        "accessible": False,
        "discovery_only": True,
        "publisher": "Example News",
        "entities": ["ACME"],
        "jurisdiction": ["China"],
        "event_category": "export_control",
    }


def _rule_item(*, outcome: str = "applicable", effective: str = EFFECTIVE) -> dict:
    if outcome == "exempt":
        text = (
            "FINAL RULE. The Bureau of Industry and Security final rule provides that exports of advanced chips to China "
            "are excluded from the licensing requirements; no license is required for advanced chips exports to China. "
            f"This final rule is effective {effective}."
        )
        title = "Final Rule: Exclusion for Advanced Chips Exports to China"
    else:
        text = (
            "FINAL RULE. The Bureau of Industry and Security adopts a final rule imposing licensing requirements on exports "
            "of advanced chips to China. Exporters must obtain a license for advanced chips shipments to China, and no license "
            f"exception applies to advanced chips exports to China. This final rule is effective {effective}."
        )
        title = "Final Rule: Licensing Requirements for Advanced Chips Exports to China"
    return {
        "item_id": "EV_RULE",
        "source_id": "federal_register",
        "title": title,
        "summary": text,
        "text": text,
        "url": "https://www.federalregister.gov/documents/2026/12/15/2026-90001/example",
        "document_id": "2026-90001",
        "published_at": "2026-12-15T09:00:00Z",
        "accessible": True,
        "discovery_only": False,
        "publisher": "Federal Register",
        "entities": [],
        "jurisdiction": ["China"],
        "products": ["advanced chips"],
        "metadata": {"type": "Rule", "lifecycle_stage": "enacted", "effective_on": effective},
    }


def _issuer_item(*, outcome: str = "applicable", effective: str = EFFECTIVE) -> dict:
    if outcome == "exempt":
        text = (
            "Acme Corp disclosed that its exports of advanced chips to China are exempt under the BIS final rule "
            f"effective {effective}. No license is required for Acme advanced chips shipments to China, and the "
            "exclusion applies to Acme."
        )
    else:
        text = (
            "Acme Corp disclosed that its exports of advanced chips to China are subject to licensing requirements under "
            f"the BIS final rule effective {effective}. Acme must obtain a license for advanced chips shipments to China, "
            "and no license exception applies."
        )
    return {
        "item_id": "EV_ISSUER",
        "source_id": "sec_edgar",
        "title": "Acme Corp export licensing disclosure for advanced chips to China",
        "summary": text,
        "text": text,
        "url": "https://www.sec.gov/Archives/edgar/data/1/000000000126000002/acme-disclosure.htm",
        "document_id": "0000000001-26-000002",
        "published_at": "2026-12-16T09:00:00Z",
        "accessible": True,
        "discovery_only": False,
        "publisher": "SEC EDGAR",
        "entities": ["ACME"],
        "jurisdiction": ["China"],
        "products": ["advanced chips"],
        "metadata": {},
    }


def _fake_acquire(rule: dict | None, issuer: dict | None):
    def _fake(*, http, requests, as_of=None):  # pylint: disable=unused-argument
        items: list[dict] = []
        results = []
        for request in requests:
            source_id = request.get("source_id")
            found = []
            if source_id == "federal_register" and rule is not None:
                found = [copy.deepcopy(rule)]
            elif source_id == "sec_edgar" and issuer is not None:
                found = [copy.deepcopy(issuer)]
            items.extend(found)
            results.append({"source_id": source_id, "status": "operational", "items": found})
        return {
            "items": items,
            "results": results,
            "summary": {"providers_attempted": len(results), "providers_operational": len(results), "http_attempts": len(results), "http_successes": len(results)},
        }

    return _fake


def _run_deep(*, outcome: str = "applicable", effective: str = EFFECTIVE, include_issuer: bool = True):
    rule = _rule_item(outcome=outcome, effective=effective)
    issuer = _issuer_item(outcome=outcome, effective=effective) if include_issuer else None
    cited = ["EV_RULE", "EV_ISSUER"] if include_issuer else ["EV_RULE"]
    scout = {
        "developments": [{"title": "Possible export controls", "event_kind": "unverified_claim", "why_it_matters": "Unresolved applicability", "evidence_ids": ["SEED_EV"]}],
        "routine_or_non_event_items": [],
        "research_queries": [
            {"source_id": "federal_register", "query": "BIS final rule advanced chips exports China licensing", "purpose": "operative official rule", "max_items": 3},
            {"source_id": "sec_edgar", "query": "ACME advanced chips China export license disclosure", "purpose": "issuer primary disclosure", "max_items": 3},
        ],
    }
    analyst = {
        "developments": [{"title": rule["title"], "event_kind": "enacted_regulation", "summary": rule["summary"], "evidence_ids": cited}],
        "applicability": {
            "status": "no_supported_applicability" if (outcome == "exempt" and include_issuer) else "direct_legal_applicability_likely",
            "reasons": ["stub analyst applicability"],
            "evidence_ids": cited,
        },
        "financial_mechanisms": [
            {
                "channel": "revenue",
                "financial_line": "revenue",
                "direction": "negative",
                "mechanism": "licensing requirement on matched shipments",
                "evidence_ids": cited,
                "quantification_status": "scenario_assumption_required",
                "magnitude": 999999.0,
            }
        ],
        "beneficiaries": [],
        "thesis_impact": {"classification": "requires_additional_research", "reason": "stub", "evidence_ids": cited},
        "counterarguments": [],
        "missing_evidence": [],
        "falsifiers": [],
    }
    client = _Client([scout, analyst])
    with tempfile.TemporaryDirectory() as tmp, patch("invest.analysis.event_pipeline.acquire_source_bundle", _fake_acquire(rule, issuer)):
        summary = summarize_company_event_intelligence(
            _document(),
            depth="deep",
            online=True,
            http=object(),
            event_cache_dir=Path(tmp) / "events",
            event_bundle={"as_of": AS_OF, "documents": [_seed_item()]},
            ai_client=client,
        )
    return summary, client


class DeepFlowReassessmentTests(unittest.TestCase):
    def test_applicable_verified_pair_reassesses_selected_event_once_without_quantification(self):
        summary, client = _run_deep(outcome="applicable")
        self.assertEqual(client.calls, 2)  # scout + analyst only; reassessment is deterministic
        self.assertEqual(len(summary["events"]), 1)
        row = summary["events"][0]
        record = row["reassessment"]
        self.assertEqual(record["decision"], "reassessed_applicable")
        self.assertTrue(record["applied"])
        self.assertEqual(record["reassessments_applied"], 1)
        self.assertEqual(record["ai_calls"], 0)
        self.assertEqual(record["evidence_ids"], ["EV_RULE", "EV_ISSUER"])
        self.assertEqual(record["matched_dimensions"]["effective_date"], EFFECTIVE)
        self.assertIn("advanced chips", record["matched_dimensions"]["product"])
        self.assertEqual(record["matched_dimensions"]["destination_codes"], ["CN"])
        self.assertTrue(record["matched_dimensions"]["exceptions_matched"])
        # Previous assessment preserved; new assessment is the verified one.
        previous = record["previous_assessment"]
        self.assertIsNotNone(previous)
        self.assertNotEqual(previous["materiality_classification"], "verified_material_event")
        self.assertNotEqual(previous["geopolitical_applicability"]["status"], "direct_legal_applicability_likely")
        self.assertEqual(record["new_assessment"]["materiality_classification"], "verified_material_event")
        self.assertEqual(row["materiality_classification"], "verified_material_event")
        # Classification comes from deterministic assess_financial_materiality (missing-element
        # invariant intact), never forced from applicability; applicability is labelled qualitative.
        self.assertEqual(row["materiality"]["missing_for_materiality"], [])
        self.assertTrue(row["materiality"]["applicability_qualitative_only"])
        self.assertEqual(row["materiality"]["reassessment_applicability"]["outcome"], "applicable")
        self.assertTrue(row["materiality"]["reassessment_applicability"]["qualitative_only"])
        self.assertEqual(row["relevance_level"], "material")
        self.assertEqual(row["geopolitical_applicability"]["status"], "direct_legal_applicability_likely")
        self.assertIn("advanced chips", row["geopolitical_applicability"]["matched_products"])
        self.assertIn(row["verified_status"], {"verified_primary", "verified_primary_and_corroborated"})
        # No magnitude/activation from regional revenue or the invented analyst magnitude.
        self.assertFalse(record["quantitative"]["allowed"])
        self.assertFalse(record["regional_revenue_used"])
        self.assertFalse(record["activation_created"])
        self.assertIsNone(record["valuation_magnitude"])
        self.assertIn("quantitative_magnitude_unsupported", row["evidence_gaps"])
        self.assertEqual(summary["event_scenarios"], [])
        self.assertEqual(summary["ai_investigation"]["reassessment"]["decision"], "reassessed_applicable")
        self.assertTrue(summary["production_integration"]["event_reassessment_applied"])

    def test_verified_exemption_reassesses_to_no_direct_applicability(self):
        summary, client = _run_deep(outcome="exempt")
        self.assertEqual(client.calls, 2)
        row = summary["events"][0]
        record = row["reassessment"]
        self.assertEqual(record["decision"], "reassessed_exempt")
        self.assertEqual(record["reason"], "verified_exemption")
        self.assertEqual(record["evidence_ids"], ["EV_RULE", "EV_ISSUER"])
        self.assertEqual(record["matched_dimensions"]["effective_date"], EFFECTIVE)
        # The exemption changes the applicability label only. Materiality classification is the
        # deterministic function's own result (direct-mention path), NOT forced to immaterial
        # from applicability; its missing-element invariant holds and the label is qualitative.
        self.assertEqual(row["materiality_classification"], "verified_material_event")
        self.assertEqual(row["materiality"]["missing_for_materiality"], [])
        self.assertTrue(row["materiality"]["applicability_qualitative_only"])
        self.assertEqual(row["materiality"]["reassessment_applicability"]["outcome"], "exempt")
        self.assertTrue(row["materiality"]["reassessment_applicability"]["qualitative_only"])
        self.assertEqual(row["relevance_level"], "material")
        self.assertEqual(row["geopolitical_applicability"]["status"], "no_supported_applicability")
        self.assertTrue(row["geopolitical_applicability"]["distinctions"]["verified_exemption"])
        self.assertFalse(record["quantitative"]["allowed"])
        self.assertEqual(summary["event_scenarios"], [])
        self.assertIsNotNone(record["previous_assessment"])
        self.assertEqual(record["new_assessment"]["geopolitical_applicability"]["status"], "no_supported_applicability")

    def test_incomplete_evidence_keeps_previous_assessment_unchanged(self):
        summary, client = _run_deep(outcome="applicable", include_issuer=False)
        self.assertEqual(client.calls, 2)
        row = summary["events"][0]
        record = row["reassessment"]
        self.assertEqual(record["decision"], "unchanged")
        self.assertEqual(record["reason"], "missing_issuer_disclosure")
        self.assertFalse(record["applied"])
        self.assertEqual(record["reassessments_applied"], 0)
        previous = record["previous_assessment"]
        self.assertEqual(record["new_assessment"], previous)
        self.assertEqual(row["materiality_classification"], previous["materiality_classification"])
        self.assertEqual(row["geopolitical_applicability"]["status"], previous["geopolitical_applicability"]["status"])
        self.assertEqual(row["claim_count"], 1)
        self.assertEqual(summary["event_scenarios"], [])


def _ai_evidence(item: dict) -> dict:
    return {
        "evidence_id": item["item_id"],
        "title": item["title"],
        "summary": item["summary"],
        "excerpt": item["text"],
        "text": item["text"],
        "source_id": item["source_id"],
        "url": item["url"],
        "document_id": item["document_id"],
        "published_at": item["published_at"],
        "accessible": True,
        "substantive": True,
        "discovery_only": False,
        "products": item.get("products") or [],
        "jurisdictions": item.get("jurisdiction") or [],
        "entities": item.get("entities") or [],
        "metadata": item.get("metadata") or {},
    }


class ReassessmentGateTests(unittest.TestCase):
    def setUp(self):
        self.context = {
            "company_id": "ACME",
            "name": "Acme Corp",
            "tickers": ["ACME"],
            "products": ["advanced chips"],
            "geography_sales": ["China", "United States"],
            "geography_revenue_detail": [{"name": "China", "value_m": 900.0, "share_pct": 90.0}],
            "segments": ["Semiconductors"],
        }
        self.event = {
            "canonical_event_id": "E1",
            "title": "Acme faces possible export controls on advanced chips to China",
            "summary": "Acme may face export controls on advanced chips sold to China.",
            "jurisdictions": ["China"],
            "claims": [{"title": "Acme faces possible export controls", "summary": "Acme advanced chips China export controls unresolved.", "text_excerpt": "Acme advanced chips China"}],
        }
        self.previous = {
            "event_id": "E1",
            "materiality_classification": "potential_important_lead",
            "geopolitical_applicability": {"status": "unresolved_applicability", "matched_products": [], "reasons": []},
        }
        seed = _seed_item()
        self.initial = [
            {
                "evidence_id": seed["item_id"],
                "title": seed["title"],
                "summary": seed["summary"],
                "excerpt": seed["text"],
                "text": seed["text"],
                "source_id": seed["source_id"],
                "url": seed["url"],
                "document_id": seed["document_id"],
                "published_at": seed["published_at"],
                "accessible": False,
                "substantive": False,
                "discovery_only": True,
                "jurisdictions": ["China"],
                "metadata": {},
            }
        ]

    def _evaluate(self, combined, *, mechanisms=None):
        return evaluate_verified_event_reassessment(
            selected_event=self.event,
            company_context=self.context,
            initial_evidence=self.initial,
            combined_evidence=combined,
            as_of=AS_OF,
            previous_assessment=self.previous,
            analyst_mechanisms=mechanisms,
        )

    def test_duplicate_evidence_keeps_assessment_unchanged(self):
        record = self._evaluate(list(self.initial))
        self.assertEqual(record["decision"], "unchanged")
        self.assertEqual(record["reason"], "duplicate_evidence")
        self.assertEqual(record["new_assessment"], self.previous)

    def test_future_rule_keeps_assessment_unchanged(self):
        combined = [
            *self.initial,
            _ai_evidence(_rule_item(effective="2027-06-01")),
            _ai_evidence(_issuer_item(effective="2027-06-01")),
        ]
        record = self._evaluate(combined)
        self.assertEqual(record["decision"], "unchanged")
        self.assertEqual(record["reason"], "future_effective_date")
        self.assertEqual(record["new_assessment"], self.previous)

    def test_conflicting_exemption_polarity_keeps_assessment_unchanged(self):
        combined = [*self.initial, _ai_evidence(_rule_item(outcome="exempt")), _ai_evidence(_issuer_item(outcome="applicable"))]
        record = self._evaluate(combined)
        self.assertEqual(record["decision"], "unchanged")
        self.assertEqual(record["reason"], "conflicting_evidence")
        self.assertEqual(record["new_assessment"], self.previous)

    def test_topical_overlap_and_regional_revenue_do_not_reassess(self):
        issuer = _issuer_item()
        issuer["text"] = "Acme Corp sells advanced chips and earns most of its revenue in China from electronics manufacturers."
        issuer["summary"] = issuer["text"]
        combined = [*self.initial, _ai_evidence(_rule_item()), _ai_evidence(issuer)]
        record = self._evaluate(combined)
        self.assertEqual(record["decision"], "unchanged")
        self.assertFalse(record["quantitative"]["allowed"])
        self.assertFalse(record["regional_revenue_used"])
        self.assertEqual(record["new_assessment"], self.previous)

    def test_destination_named_only_in_prose_still_matches(self):
        # Issuing jurisdiction is the US on both items and the company context lists only US
        # sales; the restricted destination (China) appears only in the matched prose.
        self.context = {**self.context, "geography_sales": ["United States"], "geography_revenue_detail": []}
        rule = _rule_item()
        rule["jurisdiction"] = ["US"]
        issuer = _issuer_item()
        issuer["jurisdiction"] = ["US"]
        combined = [*self.initial, _ai_evidence(rule), _ai_evidence(issuer)]
        record = self._evaluate(combined)
        self.assertEqual(record["decision"], "reassessed_applicable")
        self.assertEqual(record["matched_dimensions"]["destination_codes"], ["CN"])

    def test_earlier_unrelated_effective_date_does_not_satisfy_operative_date(self):
        # Reproducer: the rule's own date is in the future; only an earlier guidance date
        # (which the issuer also mentions) is past. The old any-date intersection reassessed.
        rule = _rule_item(effective="2027-06-01")
        rule["metadata"] = {}
        rule["text"] = "Earlier guidance was effective 2020-01-01. " + rule["text"]
        rule["summary"] = rule["text"]
        issuer = _issuer_item(effective="2020-01-01")
        record = self._evaluate([*self.initial, _ai_evidence(rule), _ai_evidence(issuer)])
        self.assertEqual(record["decision"], "unchanged")
        self.assertEqual(record["reason"], "future_effective_date")
        self.assertEqual(record["new_assessment"], self.previous)

    def test_mere_issuer_location_and_jurisdiction_metadata_are_not_destination(self):
        # Reproducer: China appears only as the issuer's headquarters location and in
        # jurisdiction metadata, never bound to a product flow sentence.
        issuer = _issuer_item()
        issuer["title"] = "Acme Corp Form 8-K"
        issuer["text"] = (
            "Acme Corp, headquartered in China, disclosed that its advanced chips shipments are subject to licensing "
            "requirements under the BIS final rule effective 2026-12-15. Acme must obtain a license for advanced chips, "
            "and no license exception applies."
        )
        issuer["summary"] = issuer["text"]
        record = self._evaluate([*self.initial, _ai_evidence(_rule_item()), _ai_evidence(issuer)])
        self.assertEqual(record["decision"], "unchanged")
        self.assertEqual(record["reason"], "product_destination_mismatch")
        self.assertEqual(record["new_assessment"], self.previous)

    def test_named_exception_ids_must_match_exactly(self):
        # Reproducer: both sides name a license exception, but different ones (ENC vs STA).
        # Sharing the no-exception status alone must not count as matched exceptions.
        rule = _rule_item()
        rule["text"] = rule["text"].replace(
            "no license exception applies to advanced chips exports to China",
            "License Exception ENC is not available for advanced chips exports to China",
        )
        rule["summary"] = rule["text"]
        issuer = _issuer_item()
        issuer["text"] = issuer["text"].replace(
            "no license exception applies",
            "License Exception STA is not available for these shipments",
        )
        issuer["summary"] = issuer["text"]
        record = self._evaluate([*self.initial, _ai_evidence(rule), _ai_evidence(issuer)])
        self.assertEqual(record["decision"], "unchanged")
        self.assertEqual(record["reason"], "exceptions_unmatched")
        issuer_same = _issuer_item()
        issuer_same["text"] = issuer_same["text"].replace(
            "no license exception applies",
            "License Exception ENC is not available for these shipments",
        )
        issuer_same["summary"] = issuer_same["text"]
        record_same = self._evaluate([*self.initial, _ai_evidence(rule), _ai_evidence(issuer_same)])
        self.assertEqual(record_same["decision"], "reassessed_applicable")
        self.assertEqual(record_same["matched_dimensions"]["exceptions"]["shared_exception_ids"], ["ENC"])

    def test_production_shaped_raw_fields_reach_safe_pair_without_inferred_fields(self):
        # Actual production shapes: Federal Register items carry metadata.effective_on and
        # abstract text but no products/entities fields and jurisdiction=["US"]; SEC items
        # carry a substantive excerpt, jurisdiction=["US"], no entities, and an unbound
        # metadata.effective_dates list. The safe pair must be reachable from prose alone.
        raw_rule = {
            "item_id": "EVSRC_RULE1",
            "source_id": "federal_register",
            "source_family": "official_government",
            "title": "Final rule imposing licensing requirements on advanced chips",
            "url": "https://www.federalregister.gov/documents/2026/12/15/2026-90001/example",
            "canonical_url": "https://www.federalregister.gov/documents/2026/12/15/2026-90001/example",
            "publisher": "US Federal Register",
            "published_at": "2026-12-15",
            "available_at": "2026-12-15",
            "summary": (
                "The Bureau of Industry and Security final rule imposes licensing requirements on exports of "
                "advanced chips to China. Exporters must obtain a license for advanced chips shipments to China, "
                "and no license exception applies. This final rule is effective 2026-12-15."
            ),
            "text": (
                "The Bureau of Industry and Security final rule imposes licensing requirements on exports of "
                "advanced chips to China. Exporters must obtain a license for advanced chips shipments to China, "
                "and no license exception applies. This final rule is effective 2026-12-15."
            ),
            "accessible": True,
            "language": "en",
            "jurisdiction": ["US"],
            "entities": [],
            "document_id": "2026-90001",
            "discovery_only": False,
            "metadata": {
                "document_number": "2026-90001",
                "type": "Rule",
                "lifecycle_stage": "enacted",
                "effective_on": "2026-12-15",
                "substantive_sections_acquired": False,
            },
        }
        raw_issuer = {
            "item_id": "EVSRC_ISSUER1",
            "source_id": "sec_edgar",
            "source_family": "official_corporate",
            "title": "Acme Corp 8-K filed 2026-12-16",
            "url": "https://www.sec.gov/Archives/edgar/data/1/000000000126000002/acme.htm",
            "canonical_url": "https://www.sec.gov/Archives/edgar/data/1/000000000126000002/acme.htm",
            "publisher": "SEC EDGAR",
            "published_at": "2026-12-16T10:00:00Z",
            "available_at": "2026-12-16T10:00:00Z",
            "summary": (
                "Acme Corp disclosed that its exports of advanced chips to China are subject to licensing "
                "requirements under the BIS final rule effective 2026-12-15. Acme must obtain a license for "
                "advanced chips shipments to China, and no license exception applies."
            ),
            "text": (
                "Acme Corp disclosed that its exports of advanced chips to China are subject to licensing "
                "requirements under the BIS final rule effective 2026-12-15. Acme must obtain a license for "
                "advanced chips shipments to China, and no license exception applies."
            ),
            "accessible": True,
            "language": "en",
            "jurisdiction": ["US"],
            "entities": [],
            "document_id": "0000000001-26-000002",
            "discovery_only": False,
            "metadata": {"cik": "0000000001", "form": "8-K", "metadata_only": False, "effective_dates": ["2020-01-01"]},
        }
        mapped = _evidence_items_for_ai({"documents": [raw_rule, raw_issuer]})
        self.assertEqual(len(mapped), 2)
        record = self._evaluate([*self.initial, *mapped])
        self.assertEqual(record["decision"], "reassessed_applicable", record["reasons"])
        self.assertEqual(record["matched_dimensions"]["destination_codes"], ["CN"])
        self.assertEqual(record["matched_dimensions"]["effective_date"], EFFECTIVE)

    def test_quantitative_path_stays_qualitative_without_independent_exposure(self):
        combined = [*self.initial, _ai_evidence(_rule_item()), _ai_evidence(_issuer_item())]
        mechanisms = [
            {
                "channel": "revenue",
                "financial_line": "revenue",
                "magnitude": 500.0,
                "quantification_status": "disclosed_sensitivity",
                "exposure_basis": "regional_revenue",
                "evidence_ids": ["EV_RULE", "EV_ISSUER"],
            }
        ]
        record = self._evaluate(combined, mechanisms=mechanisms)
        self.assertEqual(record["decision"], "reassessed_applicable")
        self.assertTrue(record["quantitative"]["magnitude_supported"])
        self.assertFalse(record["quantitative"]["exposure_supported"])
        self.assertFalse(record["quantitative"]["allowed"])
        self.assertFalse(record["quantitative"]["regional_revenue_used"])
        self.assertIsNone(record["valuation_magnitude"])


if __name__ == "__main__":
    unittest.main()
