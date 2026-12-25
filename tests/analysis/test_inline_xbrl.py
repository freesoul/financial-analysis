"""Offline inline XBRL extraction/normalisation tests (Milestone 7.3.6 WP-A1)."""

# ruff: noqa: E501

import unittest

from invest.analysis.evidence_scope import classify_evidence_scope, is_subject_consolidated
from invest.analysis.financials import _apply_inline_xbrl_summary
from invest.analysis.inline_xbrl import extract_inline_xbrl_facts, summarize_inline_xbrl_facts

_HEADER = """<html xmlns:ix="http://www.xbrl.org/2013/inlineXBRL" xmlns:xbrli="http://www.xbrl.org/2003/instance"
xmlns:xbrldi="http://xbrl.org/2006/xbrldi" xmlns:us-gaap="http://www.fasb.org/us-gaap/2024"
xmlns:acme="http://example.com/acme" xmlns:srt="http://fasb.org/srt/2023" xmlns:country="http://xbrl.org/2005/country">
<head><ix:header><ix:hidden>
<ix:nonNumeric name="dei:EntityCentralIndexKey" contextRef="c-i25">123</ix:nonNumeric>
</ix:hidden><ix:references><link:schemaRef xmlns:link="http://www.xbrl.org/2003/linkbase"/></ix:references></ix:header></head>
<body>
<ix:context id="c-y25"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">123</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:startDate>2025-01-01</xbrli:startDate><xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period></ix:context>
<ix:context id="c-y24"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">123</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:startDate>2024-01-01</xbrli:startDate><xbrli:endDate>2024-12-31</xbrli:endDate></xbrli:period></ix:context>
<ix:context id="c-i25"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">123</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:instant>2025-12-31</xbrli:instant></xbrli:period></ix:context>
<ix:context id="c-i24"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">123</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:instant>2024-12-31</xbrli:instant></xbrli:period></ix:context>
<ix:context id="c-geo-us"><xbrli:entity><xbrli:segment><xbrldi:explicitMember dimension="srt:StatementGeographicalAxis">country:US</xbrldi:explicitMember><xbrldi:explicitMember dimension="srt:ProductOrServiceAxis">acme:SubscriptionMember</xbrldi:explicitMember></xbrli:segment></xbrli:entity><xbrli:period><xbrli:startDate>2025-01-01</xbrli:startDate><xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period></ix:context>
<ix:context id="c-geo-eu"><xbrli:entity><xbrli:segment><xbrldi:explicitMember dimension="srt:StatementGeographicalAxis">country:DE</xbrldi:explicitMember><xbrldi:explicitMember dimension="srt:ProductOrServiceAxis">acme:SubscriptionMember</xbrldi:explicitMember></xbrli:segment></xbrli:entity><xbrli:period><xbrli:startDate>2025-01-01</xbrli:startDate><xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period></ix:context>
<ix:context id="c-seg"><xbrli:entity><xbrli:segment><xbrldi:explicitMember dimension="srt:ProductOrServiceAxis">acme:SubscriptionMember</xbrldi:explicitMember></xbrli:segment></xbrli:entity><xbrli:period><xbrli:startDate>2025-01-01</xbrli:startDate><xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period></ix:context>
<ix:units><ix:unit id="usd"><ix:measure>iso4217:USD</ix:measure></ix:unit>
<ix:unit id="eur"><ix:measure>iso4217:EUR</ix:measure></ix:unit>
<ix:unit id="pure"><ix:measure>xbrli:pure</ix:measure></ix:unit>
<ix:unit id="sh"><ix:measure>xbrli:shares</ix:measure></ix:unit></ix:units>"""

_FOOTER = "</body></html>"


def _fact(name, context, value, *, unit="usd", scale=None, sign=None, decimals="-3", fact_id=None, tag="nonFraction", fmt=None):
    parts = [f'name="{name}"', f'contextRef="{context}"', f'decimals="{decimals}"']
    if unit:
        parts.append(f'unitRef="{unit}"')
    if scale is not None:
        parts.append(f'scale="{scale}"')
    if sign:
        parts.append(f'sign="{sign}"')
    if fact_id:
        parts.append(f'id="{fact_id}"')
    if fmt:
        parts.append(f'format="{fmt}"')
    return f"<ix:{tag} {' '.join(parts)}>{value}</ix:{tag}>"


def _document(*facts):
    return _HEADER + "\n".join(facts) + _FOOTER


class InlineXbrlExtractionTests(unittest.TestCase):
    def _extract(self, doc, **kwargs):
        kwargs.setdefault("source_url", "https://www.sec.gov/Archives/edgar/data/123/acc/acme-10k.htm")
        kwargs.setdefault("available_at", "2026-02-01T00:00:00Z")
        kwargs.setdefault("form", "10-K")
        kwargs.setdefault("accession", "0001234567-26-000001")
        kwargs.setdefault("filing_date", "2026-02-01")
        return extract_inline_xbrl_facts(doc, **kwargs)

    def test_scale_sign_commas_units_and_periods(self):
        doc = _document(
            _fact("acme:AdditionstoStreamingContentAssets", "c-y25", "17,096,617", scale=3, fact_id="f-1"),
            _fact("acme:ChangeInStreamingContentLiabilities", "c-y25", "610,838", scale=3, sign="-", fact_id="f-2"),
            _fact("acme:CostofServicesAmortizationofStreamingContentAssets", "c-y25", "16,422,166", scale=3, fact_id="f-3"),
        )
        result = self._extract(doc)
        facts = {f["fact_id"]: f for f in result["facts"]}
        self.assertAlmostEqual(facts["f-1"]["value"], 17_096_617_000.0)
        self.assertAlmostEqual(facts["f-2"]["value"], -610_838_000.0)
        self.assertEqual(facts["f-1"]["currency"], "USD")
        self.assertEqual(facts["f-1"]["prefix"], "acme")
        self.assertEqual(facts["f-1"]["tag"], "AdditionstoStreamingContentAssets")
        self.assertEqual(facts["f-1"]["namespace_uri"], "http://example.com/acme")
        self.assertEqual(facts["f-1"]["period"]["start"], "2025-01-01")
        self.assertEqual(facts["f-1"]["period"]["days"], 364)
        self.assertTrue(facts["f-1"]["locator"].startswith("ix:nonFraction id=f-1"))
        summary = summarize_inline_xbrl_facts(result, reporting_currency="USD", as_of="2026-06-01", company_id="acme", ticker="ACME")
        self.assertAlmostEqual(summary["accounting"]["content_production"], 17096.617)
        self.assertAlmostEqual(summary["accounting"]["content_liability_change"], -610.838)
        self.assertAlmostEqual(summary["accounting"]["content_amortization"], 16422.166)

    def test_lowercase_tag_and_fixed_zero_and_nonnumeric(self):
        doc = _document(
            '<ix:nonfraction name="acme:AdditionstoContentAssets" contextref="c-y25" unitref="usd" scale="6" decimals="-6" id="f-low">1,234</ix:nonfraction>',
            _fact("us-gaap:PaymentsToAcquirePropertyPlantAndEquipment", "c-y25", "\u2014", scale=6, fact_id="f-zero", fmt="ixt:fixed-zero"),
            _fact("acme:PolicyTextBlock", "c-i25", "Produced content is amortized.", tag="nonNumeric", fact_id="f-text", unit=None),
        )
        result = self._extract(doc)
        by_id = {f["fact_id"]: f for f in result["facts"]}
        self.assertAlmostEqual(by_id["f-low"]["value"], 1_234_000_000.0)
        self.assertEqual(by_id["f-zero"]["value"], 0.0)
        self.assertIsNone(by_id["f-text"]["value"])
        self.assertEqual(by_id["f-text"]["text"], "Produced content is amortized.")
        self.assertEqual(result["diagnostics"]["non_numeric"], 2)  # hidden dei fact + policy block

    def test_continued_nonnumeric_fact_joins_continuation_segment(self):
        doc = _document(
            '<ix:nonNumeric name="acme:PolicyTextBlock" contextRef="c-i25" id="f-c1" continuedAt="f-c1-1" escape="true">First part </ix:nonNumeric>'
            '<ix:continuation id="f-c1-1">second part.</ix:continuation>'
        )
        result = self._extract(doc)
        block = next(f for f in result["facts"] if f["fact_id"] == "f-c1")
        self.assertIn("First part second part.", block["text"])
        self.assertGreaterEqual(result["diagnostics"]["continued_joined"], 1)

    def test_dimensions_segment_and_geography_reconcile_to_consolidated(self):
        doc = _document(
            _fact("us-gaap:Revenues", "c-y25", "100,000", scale=6, fact_id="f-rev"),
            _fact("us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax", "c-geo-us", "60,000", scale=6, fact_id="f-us"),
            _fact("us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax", "c-geo-eu", "40,000", scale=6, fact_id="f-eu"),
            _fact("us-gaap:Revenues", "c-seg", "100,000", scale=6, fact_id="f-seg"),
        )
        result = self._extract(doc)
        geo_fact = next(f for f in result["facts"] if f["fact_id"] == "f-us")
        self.assertEqual(len(geo_fact["dimensions"]), 2)
        summary = summarize_inline_xbrl_facts(result, reporting_currency="USD", as_of="2026-06-01", company_id="acme", ticker="ACME")
        self.assertEqual(len(summary["geography_revenue"]), 1)
        geo = summary["geography_revenue"][0]
        self.assertEqual({m["member"] for m in geo["members"]}, {"country:US", "country:DE"})
        self.assertAlmostEqual(geo["sum_leaf_members_m"], 100000.0)
        self.assertEqual(geo["reconciliation"]["status"], "reconciled")
        self.assertEqual(len(summary["segment_financials"]), 1)
        self.assertAlmostEqual(summary["segment_financials"][0]["members"][0]["value_m"], 100000.0)
        self.assertTrue(any("geography_revenue" in e["metadata"]["metric"] for e in summary["xbrl_evidence"]))

    def test_conflicting_same_period_values_are_rejected(self):
        doc = _document(
            _fact("acme:AmortizationOfContentAssets", "c-y25", "100", scale=6, fact_id="f-a"),
            _fact("acme:AmortizationOfContentAssets", "c-y25", "140", scale=6, fact_id="f-b"),
        )
        summary = summarize_inline_xbrl_facts(self._extract(doc), reporting_currency="USD", as_of="2026-06-01")
        self.assertNotIn("content_amortization", summary["accounting"])
        self.assertTrue(any(c["key"] == "content_amortization" for c in summary["diagnostics"]["conflicts"]))

    def test_point_in_time_filtering_and_foreign_currency_exclusion(self):
        doc = _document(
            _fact("acme:AdditionstoContentAssets", "c-y25", "500", scale=6, fact_id="f-usd"),
            _fact("us-gaap:ResearchAndDevelopmentExpense", "c-y25", "700", unit="eur", scale=6, fact_id="f-eur"),
        )
        extraction = self._extract(doc)
        future = summarize_inline_xbrl_facts(extraction, reporting_currency="USD", as_of="2026-01-01", company_id="acme", ticker="ACME")
        self.assertNotIn("content_production", future["accounting"])
        self.assertEqual(future["xbrl_evidence"], [])
        present = summarize_inline_xbrl_facts(extraction, reporting_currency="USD", as_of="2026-06-01", company_id="acme", ticker="ACME")
        self.assertIn("content_production", present["accounting"])
        self.assertNotIn("rd_expense", present["accounting"])
        self.assertGreaterEqual(present["diagnostics"]["excluded_foreign_currency"], 1)
        eur_obs = next(o for o in present["accounting_observations"] if o["key"] == "rd_expense")
        self.assertIsNone(eur_obs["value_m"])
        self.assertEqual(eur_obs["currency"], "EUR")

    def test_kpi_observations_rpo_and_subscribers(self):
        doc = _document(
            _fact("us-gaap:RevenueRemainingPerformanceObligation", "c-i25", "22,520", scale=6, fact_id="f-rpo"),
            _fact("acme:NumberOfPaidSubscribers", "c-i25", "301,000,000", unit="pure", scale=0, fact_id="f-subs"),
        )
        summary = summarize_inline_xbrl_facts(self._extract(doc), reporting_currency="USD", as_of="2026-06-01", company_id="acme", ticker="ACME")
        self.assertAlmostEqual(summary["accounting"]["rpo"], 22520.0)
        kinds = {o["kpi_kind"] for o in summary["operating_kpi_anchor"]}
        self.assertIn("rpo", kinds)
        self.assertIn("subscribers", kinds)
        rpo_record = next(e for e in summary["xbrl_evidence"] if e["metadata"]["metric"] == "rpo")
        self.assertIn("RPO of USD 22,520.000 million", rpo_record["text"])
        subs_record = next(e for e in summary["xbrl_evidence"] if e["metadata"]["metric"] == "subscribers")
        self.assertIn("subscribers of 301,000,000", subs_record["text"])

    def test_evidence_records_are_subject_owned_and_point_in_time(self):
        doc = _document(_fact("acme:AdditionstoContentAssets", "c-y25", "500", scale=6, fact_id="f-ev"))
        summary = summarize_inline_xbrl_facts(
            self._extract(doc), reporting_currency="USD", as_of="2026-06-01", company_id="acme", ticker="ACME"
        )
        record = next(e for e in summary["xbrl_evidence"] if e["metadata"]["metric"] == "content_production")
        self.assertEqual(record["company_id"], "acme")
        self.assertEqual(record["kind"], "filing_fact")
        self.assertLessEqual(record["available_at"], "2026-06-01T00:00:00Z")
        self.assertTrue(record["source_url"].startswith("https://www.sec.gov/"))
        self.assertIn("content_production", record["text"])
        scope = classify_evidence_scope(record, subject_id="acme")
        self.assertEqual(scope.ownership, "subject")
        self.assertTrue(is_subject_consolidated(record, subject_id="acme"))
        self.assertEqual(classify_evidence_scope(record, subject_id="other").ownership, "peer")

    def test_malformed_and_empty_documents_do_not_crash(self):
        empty = self._extract("<html><body>no facts</body></html>")
        self.assertEqual(empty["facts"], [])
        summary = summarize_inline_xbrl_facts(empty, reporting_currency="USD", as_of="2026-06-01", company_id="acme", ticker="ACME")
        self.assertEqual(summary["accounting"], {})
        unclosed = self._extract(_document('<ix:nonFraction name="acme:Revenues" contextRef="c-y25" unitRef="usd">5'))
        self.assertEqual(unclosed["diagnostics"]["unclosed_fact"], 1)
        self.assertNotIn("acme:Revenues", {f["concept"] for f in unclosed["facts"]})


class InlineXbrlApplicationTests(unittest.TestCase):
    """financials.py application of a summary onto actuals (no acquisition/network)."""

    def _summary(self, accounting, all_periods=None, anchor="2025-12-31"):
        return {
            "accounting": accounting,
            "accounting_all_periods": all_periods or {},
            "anchor_period_end": anchor,
            "source": {"source_url": "https://example/acme.htm"},
        }

    def test_apply_fills_missing_and_derives_balance_change(self):
        actuals = {"revenue": 45000.0, "depreciation_amortization": 333.389}
        summary = self._summary(
            {
                "content_production": 17096.617,
                "content_amortization": 16422.166,
                "content_liability_change": -610.838,
                "content_liabilities_current": 4084.854,
                "content_liabilities_noncurrent": 1579.476,
                "content_assets_noncurrent": 32778.392,
                "content_assets": 32778.392,
                "depreciation_amortization_inline": 333.389,
            },
            all_periods={
                "content_liabilities_current": {"2025-12-31": 4084.854, "2024-12-31": 4393.681},
                "content_liabilities_noncurrent": {"2025-12-31": 1579.476, "2024-12-31": 1780.806},
                "content_assets_noncurrent": {"2025-12-31": 32778.392, "2024-12-31": 32452.462},
            },
        )
        issues = _apply_inline_xbrl_summary(actuals, summary, {"form": "10-K", "accession": "acc-1", "available_at": "2026-01-23T00:00:00Z"})
        self.assertEqual(issues, [])
        self.assertAlmostEqual(actuals["content_cash_derived_from_additions"], 17707.455)
        self.assertAlmostEqual(actuals["content_liability_balance_change"], -510.157)
        self.assertAlmostEqual(actuals["content_asset_rollforward_residual"], 32778.392 - (32452.462 + 17096.617 - 16422.166))
        self.assertAlmostEqual(actuals["content_liabilities"], 5664.330)
        self.assertIs(actuals["content_amortization_included_in_da"], False)
        self.assertTrue(actuals["_inline_xbrl_search"]["searched"])
        self.assertNotIn("content_cash_payments", actuals)

    def test_apply_conflict_keeps_existing_and_capex_intangible_only_when_missing(self):
        actuals = {"content_production": 100.0, "capex_intangible": 42.0}
        summary = self._summary({"content_production": 999.0, "payments_to_develop_software": 300.0})
        issues = _apply_inline_xbrl_summary(actuals, summary, {"form": "10-K", "accession": "acc-1"})
        self.assertAlmostEqual(actuals["content_production"], 100.0)
        self.assertAlmostEqual(actuals["capex_intangible"], 42.0)
        self.assertTrue(any("conflicts" in issue for issue in issues))
        actuals2 = {"capex_intangible": None}
        _apply_inline_xbrl_summary(actuals2, self._summary({"payments_to_develop_software": 300.0}), {"form": "10-K", "accession": "acc-1"})
        self.assertAlmostEqual(actuals2["capex_intangible"], 300.0)

    def test_inline_values_clear_superseded_table_parser_issues(self):
        actuals = {
            "revenue": 45000.0,
            "_accounting_observation_issues": [
                "content_production: numeric column ambiguous",
                "content_liability_change: numeric column ambiguous",
                "content_amortization: table value not found",
                "capex: unrelated issue stays",
            ],
        }
        summary = self._summary(
            {
                "content_production": 17096.617,
                "content_liability_change": -610.838,
                "content_amortization": 16422.166,
            }
        )
        issues = _apply_inline_xbrl_summary(actuals, summary, {"form": "10-K", "accession": "acc-1"})
        self.assertEqual(issues, [])
        self.assertEqual(actuals["_accounting_observation_issues"], ["capex: unrelated issue stays"])
        self.assertAlmostEqual(actuals["content_production"], 17096.617)

    def test_anchor_flow_prefers_annual_over_same_date_q4_duration(self):
        base = {
            "tag": "AdditionstoStreamingContentAssets",
            "concept": "acme:AdditionstoStreamingContentAssets",
            "numeric": True,
            "currency": "USD",
            "unit": "USD",
            "dimensions": [],
            "available_at": "2026-02-01T00:00:00Z",
            "locator": "a",
            "precision_m": 0.1,
        }
        extraction = {
            "facts": [
                {**base, "value": 100_000_000.0, "period": {"start": "2025-01-01", "end": "2025-12-31", "days": 364}},
                {**base, "value": 30_000_000.0, "period": {"start": "2025-10-01", "end": "2025-12-31", "days": 91}, "locator": "b"},
            ],
            "source": {"source_url": "https://www.sec.gov/x", "form": "10-K", "accession": "acc", "available_at": "2026-02-01T00:00:00Z", "filing_date": "2026-02-01"},
        }
        summary = summarize_inline_xbrl_facts(extraction, reporting_currency="USD", as_of="2026-06-01", company_id="acme", ticker="ACME")
        self.assertAlmostEqual(summary["accounting"]["content_production"], 100.0)
        self.assertAlmostEqual(summary["accounting_all_periods"]["content_production"]["2025-12-31"], 100.0)


if __name__ == "__main__":
    unittest.main()
