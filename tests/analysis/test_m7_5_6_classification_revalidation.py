"""Milestone 7.5.6 WP1: a document without evidence or a label must not be given a confident label.

The previous cache-backed tests in this module asserted the stored labels of
specific developer-cache documents (``.cache/reports/research/*.json``,
skipped entirely when that cache was absent). Those historical-state checks
were removed: the automotive-mislabelling correction is covered synthetically
in ``test_m7_5_6_classification.py``. This synthetic case is kept because it
exercises the no-evidence refusal path of ``_revalidated_cached_analysis``
without needing any local cache.
"""

from __future__ import annotations

import unittest

from invest.redflags.portfolio_service import _revalidated_cached_analysis


class NoEvidenceClassificationRevalidationTests(unittest.TestCase):
    def test_document_without_evidence_or_label_is_not_given_a_confident_label(self):
        document = {"research": {"business_model": {}}, "evidence": [], "profile": {}}
        revalidated = _revalidated_cached_analysis({**document, "mode": "statements_only"}, cache_root=None)
        business_model = (revalidated.get("research") or {}).get("business_model") or {}
        effective = str(business_model.get("classification") or "").lower()
        self.assertTrue(effective in {"", "unclassified business model (insufficient evidence)", "unclassified"}, effective)


if __name__ == "__main__":
    unittest.main()
