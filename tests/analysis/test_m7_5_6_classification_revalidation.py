"""Milestone 7.5.6 WP1 integration: cached research revalidation corrects legacy labels."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from invest.redflags.portfolio_service import _revalidated_cached_analysis

ROOT = Path(__file__).resolve().parents[2]
CACHE_ROOT = ROOT / ".cache" / "invest" / "analyze"


def _load(name: str) -> dict:
    path = ROOT / ".cache" / "reports" / "research" / f"{name}.json"
    if not path.exists():
        raise unittest.SkipTest(f"cached research document {path} unavailable")
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw.get("results"), list) and raw["results"]:
        return raw["results"][0]
    return raw


@unittest.skipUnless(CACHE_ROOT.exists(), "shared analysis cache unavailable")
class CachedResearchClassificationRevalidationTests(unittest.TestCase):
    def test_previously_automotive_mislabeled_documents_are_reconciled_in_memory(self):
        for name in ("asml", "nvda", "meta", "mu"):
            document = _load(name)
            stored_label = str((((document.get("research") or {}).get("business_model") or {}).get("classification")) or "")
            self.assertEqual(stored_label, "automotive manufacturer")
            revalidated = _revalidated_cached_analysis(document, cache_root=CACHE_ROOT)
            business_model = (revalidated.get("research") or {}).get("business_model") or {}
            effective = str(business_model.get("classification") or "").lower()
            self.assertNotIn("automotive", effective, name)
            self.assertEqual(business_model.get("stored_classification"), stored_label)
            self.assertTrue((business_model.get("classification_reconciliation") or {}).get("changed"), name)
            self.assertNotIn("automotive", business_model.get("tags") or [], name)
            self.assertEqual(business_model.get("stored_tags"), (document.get("research") or {}).get("business_model", {}).get("tags"))

    def test_amazon_legacy_luxury_automotive_label_is_reconciled(self):
        document = _load("amzn")
        revalidated = _revalidated_cached_analysis(document, cache_root=CACHE_ROOT)
        business_model = (revalidated.get("research") or {}).get("business_model") or {}
        self.assertNotIn("automotive", str(business_model.get("classification") or "").lower())
        self.assertTrue((business_model.get("classification_reconciliation") or {}).get("changed"))

    def test_cached_file_is_not_mutated(self):
        path = ROOT / ".cache" / "reports" / "research" / "asml.json"
        if not path.exists():
            self.skipTest("cached ASML document unavailable")
        before = path.read_bytes()
        _revalidated_cached_analysis(_load("asml"), cache_root=CACHE_ROOT)
        self.assertEqual(path.read_bytes(), before)

    def test_document_without_evidence_or_label_is_not_given_a_confident_label(self):
        document = {"research": {"business_model": {}}, "evidence": [], "profile": {}}
        revalidated = _revalidated_cached_analysis({**document, "mode": "statements_only"}, cache_root=CACHE_ROOT)
        business_model = (revalidated.get("research") or {}).get("business_model") or {}
        effective = str(business_model.get("classification") or "").lower()
        self.assertTrue(effective in {"", "unclassified business model (insufficient evidence)", "unclassified"}, effective)


if __name__ == "__main__":
    unittest.main()
