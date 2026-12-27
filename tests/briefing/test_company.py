"""Offline tests for briefing company research extraction and change detection."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from invest.briefing.company import (
    assess_theses,
    attribute_valuation_change,
    build_company_state_payload,
    build_research_inventory,
    compare_valuations,
    detect_company_developments,
    extract_company_summary,
)
from invest.redflags.thesis import create_thesis


def make_analysis(
    *,
    ticker="ACME",
    as_of="2026-12-20",
    price=80.0,
    base_value=120.0,
    period_end="2026-09-30",
    revenue=1000.0,
    operating_income=200.0,
    guidance_rows=None,
    red_flags=None,
    news=None,
    thesis=None,
    distributions=None,
    method="consolidated_fcff_dcf",
    publishable=True,
    wacc=0.08,
):
    """Build a minimal schema-compatible synthetic full analysis."""
    analysis = {
        "ticker": ticker,
        "as_of": as_of,
        "identity": {"ticker": ticker, "name": f"{ticker} Corp", "cik": "0001234567", "sector": "Technology", "country": "United States"},
        "profile": {"ticker": ticker, "name": f"{ticker} Corp"},
        "market": {"price": price, "price_currency": "USD", "price_date": as_of, "provider": "synthetic", "beta": 1.1, "market_cap": price * 1000},
        "financial_package": {
            "company_inputs": {"ticker": ticker},
            "statements": [
                {
                    "period_end": period_end,
                    "currency": "USD",
                    "revenue": revenue,
                    "operating_income": operating_income,
                    "net_income": operating_income * 0.7,
                    "operating_cash_flow": operating_income * 1.2,
                    "capex": 50.0,
                    "depreciation_amortization": 30.0,
                    "free_cash_flow": operating_income * 1.2 - 50.0,
                    "cash": 300.0,
                    "debt": 400.0,
                    "diluted_shares": 100.0,
                },
                {
                    "period_end": "2026-06-30",
                    "currency": "USD",
                    "revenue": revenue * 0.9,
                    "operating_income": operating_income * 0.9,
                    "net_income": operating_income * 0.63,
                    "operating_cash_flow": operating_income,
                    "capex": 45.0,
                    "free_cash_flow": operating_income - 45.0,
                    "cash": 280.0,
                    "debt": 420.0,
                    "diluted_shares": 100.0,
                },
            ],
        },
        "valuation": {
            "valuation_status": "publishable" if publishable else "conditional",
            "base_value_per_share": base_value,
            "price": price,
            "valuation_currency": "USD",
            "method": method,
            "template_id": "consolidated_fcff_dcf",
            "methodology_fingerprint": "meth-v1",
            "cost_of_capital": {"wacc": wacc, "terminal_growth": 0.02},
            "terminal_growth": 0.02,
            "assumptions": {"revenue_growth": 0.05, "operating_margin": 0.2},
            "forecast": {"rows": [{"year": 1, "revenue": revenue, "fcff": 100.0}]},
            "missing_information": [] if publishable else ["independent valuation publication evidence"],
        },
        "eligibility": {
            "valuation_available": publishable,
            "point_estimate_publishable": publishable,
            "eligible_for_valuation_driven_allocation": publishable,
            "manual_review_required": not publishable,
            "flags": [],
            "minimum_additional_evidence": [] if publishable else ["publishable valuation"],
        },
        "publication": {"point_estimate_publishable": publishable},
        "management_guidance": {
            "rows": guidance_rows if guidance_rows is not None else [{"metric": "revenue", "period": "FY2027", "guidance_low": 1100.0, "guidance_high": 1200.0, "status": "active"}],
            "guidance_evidence_ids": ["EV-GUIDE-1"],
            "fiscal_calendar": {"fiscal_year_end": "12-31"},
        },
        "red_flags": red_flags or [],
        "news": news or [],
        "distributions": distributions if distributions is not None else {"dps": 1.0, "cadence": "quarterly", "ex_date": "2026-10-01", "pay_date": "2026-10-15"},
    }
    if thesis is not None:
        analysis["thesis"] = thesis
    if not publishable:
        analysis["eligibility"]["point_estimate_publishable"] = False
        analysis["publication"] = {"point_estimate_publishable": False, "authoritative_valuation_fields_withheld": True}
    return analysis


def inventory_for(tmp, analysis, ticker="ACME"):
    """Write one analysis into a temp analyses dir and build its inventory."""
    analyses = Path(tmp) / "analyses"
    analyses.mkdir(parents=True, exist_ok=True)
    (analyses / f"{ticker}.json").write_text(json.dumps(analysis), encoding="utf-8")
    return build_research_inventory(
        [{"issuer_id": ticker.lower(), "ticker": ticker, "name": f"{ticker} Corp"}],
        analyses_dir=str(analyses),
        cache_root=str(Path(tmp) / "cache"),
        as_of="2026-12-27",
    )


class InventoryTests(unittest.TestCase):
    """Targeted lookup, point-in-time refusal, schema gate and cache reuse."""

    def test_targeted_lookup_and_compact_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            inventory = inventory_for(tmp, make_analysis())
            self.assertEqual(inventory["cache_stats"]["files_loaded"], 1)
            summary = inventory["companies"]["acme"]
            self.assertEqual(summary["identity"]["ticker"], "ACME")
            self.assertEqual(summary["valuation"]["base_value_per_share"], 120.0)
            self.assertEqual(summary["valuation"]["upside_downside"], 0.5)
            self.assertEqual(summary["fundamentals"]["latest"]["revenue"], 1000.0)
            self.assertTrue(summary["fingerprints"]["valuation"])
            json.dumps(summary)  # JSON-serializable
            payload = build_company_state_payload(inventory)
            self.assertIn("acme", payload["companies"])
            self.assertEqual(payload["companies"]["acme"]["source"]["schema_status"], "compatible")

    def test_point_in_time_refusal(self):
        with tempfile.TemporaryDirectory() as tmp:
            inventory = inventory_for(tmp, make_analysis(as_of="2027-01-15"))
            self.assertEqual(inventory["summaries"], [])
            self.assertIn("point_in_time_refused", inventory["missing"][0]["reason"])

    def test_incompatible_schema_explicit(self):
        bad = make_analysis()
        for key in ("identity", "market", "profile"):
            del bad[key]
        with tempfile.TemporaryDirectory() as tmp:
            inventory = inventory_for(tmp, bad)
            self.assertEqual(inventory["summaries"], [])
            self.assertIn("incompatible_schema", inventory["missing"][0]["reason"])

    def test_extraction_cache_reuse_via_cache_and_previous_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = inventory_for(tmp, make_analysis())
            second = build_research_inventory(
                [{"issuer_id": "acme", "ticker": "ACME"}],
                analyses_dir=str(Path(tmp) / "analyses"),
                cache_root=str(Path(tmp) / "cache"),
                as_of="2026-12-27",
                extraction_cache=first["extraction_cache"],
            )
            self.assertEqual(second["cache_stats"]["files_loaded"], 0)
            self.assertGreaterEqual(second["cache_stats"]["cache_hits"], 1)
            self.assertGreater(second["cache_stats"]["bytes_skipped"], 0)
            state = build_company_state_payload(first)
            third = build_research_inventory(
                [{"issuer_id": "acme", "ticker": "ACME"}],
                analyses_dir=str(Path(tmp) / "analyses"),
                cache_root=str(Path(tmp) / "cache"),
                as_of="2026-12-27",
                previous_state=state,
            )
            self.assertEqual(third["cache_stats"]["files_loaded"], 0)

    def test_watchlist_missing_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            inventory = build_research_inventory(
                [],
                analyses_dir=str(Path(tmp) / "analyses"),
                cache_root=str(Path(tmp) / "cache"),
                as_of="2026-12-27",
                watchlist=[{"ticker": "ZZZZ", "name": "Missing Co", "notes": "watch"}],
            )
            self.assertTrue(any(row["ticker"] == "ZZZZ" for row in inventory["missing"]))

    def test_withheld_valuation_not_authoritative(self):
        summary = extract_company_summary(make_analysis(publishable=False))
        self.assertIsNone(summary["valuation"]["base_value_per_share"])
        self.assertTrue(summary["valuation"]["diagnostic_only"])
        self.assertFalse(summary["valuation"]["publication"]["publishable"])


class DevelopmentTests(unittest.TestCase):
    """Material-change detection against a previous briefing state."""

    def _pair(self, tmp, previous, current):
        first = inventory_for(tmp, previous)
        state = build_company_state_payload(first)
        # Rewrite the file then build the current inventory in a fresh dir.
        second_dir = Path(tmp) / "second"
        second_dir.mkdir(exist_ok=True)
        (second_dir / "ACME.json").write_text(json.dumps(current), encoding="utf-8")
        second = build_research_inventory(
            [{"issuer_id": "acme", "ticker": "ACME"}],
            analyses_dir=str(second_dir),
            cache_root=str(Path(tmp) / "cache2"),
            as_of="2026-12-27",
        )
        return state, second

    def test_baseline_first_briefing_no_new_claims(self):
        with tempfile.TemporaryDirectory() as tmp:
            inventory = inventory_for(tmp, make_analysis())
            self.assertEqual(detect_company_developments(None, inventory), [])
            self.assertEqual(detect_company_developments({}, inventory), [])

    def test_new_quarterly_results_and_required_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            state, current = self._pair(
                tmp,
                make_analysis(),
                make_analysis(period_end="2026-12-31", revenue=1150.0, operating_income=260.0, as_of="2026-12-26"),
            )
            developments = detect_company_developments(state, current)
            results = [d for d in developments if d["category"] == "financial_results"]
            self.assertTrue(results, developments)
            dev = results[0]
            for field in ("what_happened", "previous_expectation", "what_changed", "financial_significance", "thesis_implication", "uncertainty", "monitor_next", "source"):
                self.assertTrue(dev[field], field)
            self.assertNotIn("priced in", dev["uncertainty"].casefold().replace("cannot be priced-in assessed", ""))

    def test_guidance_revision_and_withdrawal(self):
        with tempfile.TemporaryDirectory() as tmp:
            revised = make_analysis(guidance_rows=[{"metric": "revenue", "period": "FY2027", "guidance_low": 900.0, "guidance_high": 1000.0, "status": "active"}])
            state, current = self._pair(tmp, make_analysis(), revised)
            developments = detect_company_developments(state, current)
            self.assertTrue(any(d["subcategory"] == "guidance_revision" for d in developments), developments)
        with tempfile.TemporaryDirectory() as tmp:
            withdrawn = make_analysis(guidance_rows=[])
            withdrawn["management_guidance"]["withdrawals"] = [{"metric": "revenue", "period": "FY2027"}]
            state, current = self._pair(tmp, make_analysis(), withdrawn)
            developments = detect_company_developments(state, current)
            self.assertTrue(any(d["subcategory"] == "guidance_withdrawal" for d in developments), developments)

    def test_new_and_resolved_red_flags(self):
        flag = {"finding_id": "RF-1", "category": "accounting", "rule_id": "R1", "status": "warning", "severity": "high", "statement": "Receivables spike", "evidence_ids": ["EV-1"]}
        with tempfile.TemporaryDirectory() as tmp:
            state, current = self._pair(tmp, make_analysis(), make_analysis(red_flags=[flag]))
            developments = detect_company_developments(state, current)
            self.assertTrue(any(d["subcategory"] == "new_red_flag" for d in developments), developments)
        with tempfile.TemporaryDirectory() as tmp:
            resolved = dict(flag, status="clear")
            state, current = self._pair(tmp, make_analysis(red_flags=[flag]), make_analysis(red_flags=[resolved]))
            developments = detect_company_developments(state, current)
            self.assertTrue(any(d["subcategory"] == "red_flag_resolved" for d in developments), developments)

    def test_dividend_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            state, current = self._pair(
                tmp,
                make_analysis(),
                make_analysis(distributions={"dps": 1.5, "cadence": "quarterly", "ex_date": "2027-01-02", "pay_date": "2027-01-16"}),
            )
            developments = detect_company_developments(state, current)
            self.assertTrue(any(d["category"] == "distributions" for d in developments), developments)

    def test_management_departure_and_insider_news(self):
        news = [
            {"evidence_id": "EV-MGMT", "title": "Chief executive resigns", "date": "2026-12-26", "source": "filing", "lifecycle": "confirmed", "summary": "CEO departing"},
            {"evidence_id": "EV-INS", "title": "Director insider purchase", "date": "2026-12-26", "source": "filing", "lifecycle": "confirmed", "summary": "Insider bought shares"},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            state, current = self._pair(tmp, make_analysis(), make_analysis(news=news))
            developments = detect_company_developments(state, current)
            categories = {d["subcategory"] for d in developments}
            self.assertIn("management_change", categories)
            self.assertIn("insider_transaction", categories)

    def test_anticipated_event_not_new_surprise(self):
        news = [{"evidence_id": "EV-EVENT", "title": "Export restriction enacted", "date": "2026-12-01", "lifecycle": "enacted", "summary": "Restriction enacted"}]
        with tempfile.TemporaryDirectory() as tmp:
            state, current = self._pair(tmp, make_analysis(news=news), make_analysis(news=copy.deepcopy(news)))
            developments = detect_company_developments(state, current)
            self.assertFalse(any(d.get("dedup_group") == "event:EV-EVENT" for d in developments), developments)

    def test_shared_shock_grouped_across_issuers(self):
        with tempfile.TemporaryDirectory() as tmp:
            analyses = Path(tmp) / "analyses"
            analyses.mkdir()
            for ticker in ("ACME", "BETA"):
                (analyses / f"{ticker}.json").write_text(json.dumps(make_analysis(ticker=ticker)), encoding="utf-8")
            first = build_research_inventory(
                [{"issuer_id": "acme", "ticker": "ACME"}, {"issuer_id": "beta", "ticker": "BETA"}],
                analyses_dir=str(analyses),
                cache_root=str(Path(tmp) / "cache"),
                as_of="2026-12-27",
            )
            state = build_company_state_payload(first)
            events = [
                {"event_id": "EV-COMMODITY", "ticker": "ACME", "title": "Commodity price spike benefits producer", "lifecycle": "enacted"},
                {"event_id": "EV-COMMODITY", "ticker": "BETA", "title": "Commodity price spike benefits producer", "lifecycle": "enacted"},
            ]
            developments = detect_company_developments(state, first, events=events)
            groups = [d["dedup_group"] for d in developments]
            merged = [d for d in developments if d.get("affected_issuers")]
            shared_ok = any(groups.count(group) == 2 for group in groups) or any(len(d.get("affected_issuers") or []) == 2 for d in merged)
            self.assertTrue(shared_ok, developments)

    def test_fundamental_deterioration_without_price_decline_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            state, current = self._pair(
                tmp,
                make_analysis(),
                make_analysis(period_end="2026-12-31", revenue=800.0, operating_income=100.0, price=80.0, as_of="2026-12-26"),
            )
            developments = detect_company_developments(state, current)
            self.assertTrue(any(d["category"] == "financial_results" for d in developments), developments)


class ThesisValuationTests(unittest.TestCase):
    """Thesis evolution must follow fundamentals, not price alone."""

    def _store(self, tmp, issuer_id="acme"):
        path = Path(tmp) / "thesis.json"
        create_thesis(
            path,
            {
                "issuer_id": issuer_id,
                "origin": "user",
                "rationale": "Margin expansion thesis",
                "as_of": "2026-01-01",
                "falsifiable_assumptions": ["margin expansion"],
                "invalidation_conditions": ["structural margin decline"],
                "critical_thresholds": {"revenue": 500.0},
            },
        )
        return path

    def test_falling_price_alone_does_not_invalidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = self._store(tmp)
            previous = inventory_for(tmp, make_analysis(price=100.0, base_value=120.0))
            state = build_company_state_payload(previous)
            current_dir = Path(tmp) / "cur"
            current_dir.mkdir()
            (current_dir / "ACME.json").write_text(json.dumps(make_analysis(price=60.0, base_value=120.0)), encoding="utf-8")
            current = build_research_inventory([{"issuer_id": "acme", "ticker": "ACME"}], analyses_dir=str(current_dir), cache_root=str(Path(tmp) / "c2"), as_of="2026-12-27")
            theses = assess_theses(current, store, previous_state=state)
            self.assertEqual(theses[0]["state"], "unchanged")
            self.assertNotEqual(theses[0]["state"], "invalidated")

    def test_rising_price_alone_does_not_validate(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = self._store(tmp)
            previous = inventory_for(tmp, make_analysis(price=80.0))
            state = build_company_state_payload(previous)
            current_dir = Path(tmp) / "cur"
            current_dir.mkdir()
            (current_dir / "ACME.json").write_text(json.dumps(make_analysis(price=140.0)), encoding="utf-8")
            current = build_research_inventory([{"issuer_id": "acme", "ticker": "ACME"}], analyses_dir=str(current_dir), cache_root=str(Path(tmp) / "c2"), as_of="2026-12-27")
            theses = assess_theses(current, store, previous_state=state)
            self.assertNotEqual(theses[0]["state"], "strengthened")

    def test_weakened_and_invalidated_on_assumption_evidence(self):
        weakened_thesis = {
            "evidence_basis": {"falsified_assumptions": ["margin expansion"]},
            "revisions": [{"as_of": "2026-12-26", "origin": "ai", "rationale": "updated"}],
        }
        summary = extract_company_summary(make_analysis(thesis=weakened_thesis))
        inventory = {"companies": {"acme": summary}, "issuers": [], "summaries": [summary]}
        with tempfile.TemporaryDirectory() as tmp:
            store = self._store(tmp)
            theses = assess_theses(inventory, store)
            self.assertEqual(theses[0]["state"], "weakened")
            self.assertIn("margin expansion", theses[0]["failed_assumptions"])
        invalidated_thesis = {
            "evidence_basis": {"falsified_assumptions": ["margin expansion"], "invalidated_conditions_met": ["structural margin decline"]},
            "revisions": [{"as_of": "2026-12-26", "origin": "ai", "rationale": "updated"}],
        }
        summary2 = extract_company_summary(make_analysis(thesis=invalidated_thesis))
        with tempfile.TemporaryDirectory() as tmp:
            store = self._store(tmp)
            theses = assess_theses({"companies": {"acme": summary2}, "summaries": [summary2], "issuers": []}, store)
            self.assertEqual(theses[0]["state"], "invalidated")

    def test_missing_thesis_is_insufficient_not_invented(self):
        inventory = {"companies": {"acme": extract_company_summary(make_analysis())}, "summaries": [], "issuers": []}
        theses = assess_theses(inventory, Path("/nonexistent/thesis.json"))
        self.assertEqual(theses[0]["state"], "insufficient_evidence")

    def test_valuation_gap_comparison_and_incompatible_method(self):
        with tempfile.TemporaryDirectory() as tmp:
            previous = inventory_for(tmp, make_analysis(price=100.0, base_value=120.0))
            state = build_company_state_payload(previous)
            current_dir = Path(tmp) / "cur"
            current_dir.mkdir()
            (current_dir / "ACME.json").write_text(json.dumps(make_analysis(price=80.0, base_value=120.0)), encoding="utf-8")
            current = build_research_inventory([{"issuer_id": "acme", "ticker": "ACME"}], analyses_dir=str(current_dir), cache_root=str(Path(tmp) / "c2"), as_of="2026-12-27")
            rows = compare_valuations(state, current)
            self.assertTrue(rows[0]["comparison_available"], rows)
            self.assertAlmostEqual(rows[0]["changes"]["price_change"], -0.2)
        with tempfile.TemporaryDirectory() as tmp:
            previous = inventory_for(tmp, make_analysis(method="old_method"))
            state = build_company_state_payload(previous)
            current_dir = Path(tmp) / "cur"
            current_dir.mkdir()
            (current_dir / "ACME.json").write_text(json.dumps(make_analysis(method="new_method")), encoding="utf-8")
            current = build_research_inventory([{"issuer_id": "acme", "ticker": "ACME"}], analyses_dir=str(current_dir), cache_root=str(Path(tmp) / "c2"), as_of="2026-12-27")
            rows = compare_valuations(state, current)
            self.assertFalse(rows[0]["comparison_available"])
            self.assertIn("method differs", rows[0]["reason"])

    def test_discount_rate_only_attribution_reconciles(self):
        base = {
            "base_value_per_share": 100.0,
            "market_price": 90.0,
            "valuation_currency": "USD",
            "method": "dcf",
            "wacc": 0.08,
            "terminal_growth": 0.02,
            "assumptions": {"revenue_growth": 0.05},
            "publication": {"publishable": True},
        }
        changed = copy.deepcopy(base)
        changed["base_value_per_share"] = 80.0
        changed["wacc"] = 0.10
        result = attribute_valuation_change(base, changed)
        self.assertEqual(result["status"], "available")
        self.assertEqual(result["components"], {"cost_of_capital": -20.0})
        reconciliation = result.get("reconciliation") or {}
        total = reconciliation.get("components_sum", 0.0) + (result.get("interactions") or 0.0) + (result.get("residual") or 0.0)
        self.assertAlmostEqual(total, result.get("total_change"), places=6)
        self.assertTrue(reconciliation.get("within_tolerance"))

    def test_incompatible_methodology_attribution_unavailable(self):
        prev = {"base_value_per_share": 100.0, "market_price": 90.0, "method": "dcf_v1", "publication": {"publishable": True}}
        curr = {"base_value_per_share": 80.0, "market_price": 90.0, "method": "sotp_v2", "publication": {"publishable": True}}
        result = attribute_valuation_change(prev, curr)
        self.assertEqual(result["status"], "unavailable")
        self.assertIn("method differs", result["reasons"][0])

    def test_multiple_drivers_qualitative_not_fabricated(self):
        prev = {
            "base_value_per_share": 100.0,
            "market_price": 90.0,
            "wacc": 0.08,
            "terminal_growth": 0.02,
            "assumptions": {"revenue_growth": 0.05},
            "publication": {"publishable": True},
        }
        curr = copy.deepcopy(prev)
        curr["base_value_per_share"] = 110.0
        curr["wacc"] = 0.07
        curr["terminal_growth"] = 0.03
        result = attribute_valuation_change(prev, curr)
        self.assertEqual(result["status"], "qualitative_only")
        self.assertEqual(result["components"], {})
        self.assertAlmostEqual(result["residual"], result["total_change"])


if __name__ == "__main__":
    unittest.main()
