"""WP-D1 tests: SEC guidance acquisition + research-loop adapter factories (offline).

All SEC documents are synthetic fixtures served by a fake HTTP transport: no network
or live AI is involved. The fake mirrors the real ``SecEdgarClient``/``CachedHttpClient``
surface used by ``promise_ledger.acquire_guidance_evidence`` (submissions JSON, filing
index JSON, exhibit documents).
"""

from __future__ import annotations

import os
import unittest
from datetime import UTC, datetime
from unittest import mock

from invest.analysis.evidence import ROUTE_CATALOG, initial_research_requests
from invest.analysis.research_loop import (
    ResearchGap,
    ResearchPolicy,
    make_dependencies_adapter,
    make_geopolitical_adapter,
    make_guidance_adapter,
    make_news_verification_adapter,
    make_operating_drivers_adapter,
    make_peers_adapter,
    make_segment_adapter,
    run_research_loop,
)
from invest.redflags.promise_ledger import acquire_guidance_evidence

AS_OF = datetime(2026, 12, 20, tzinfo=UTC)
CIK = "1234"


class _FakeResponse:
    def __init__(self, status: int = 200, body: bytes = b"", json_data=None):
        self.status = status
        self.body = body
        self._json = json_data

    def json(self):
        return self._json


class _FakeHttp:
    """Minimal CachedHttpClient stand-in: ``get`` + ``raise_for_status``."""

    def __init__(self, routes: dict):
        self.routes = routes
        self.requested: list[str] = []

    def get(self, url):
        self.requested.append(url)
        return self.routes.get(url) or _FakeResponse(404, b"not found")

    def raise_for_status(self, response):
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status}")


def _filing(accession, form, filing_date, accepted, items="", primary="primary.htm"):
    return {
        "accession": accession,
        "form": form,
        "filing_date": filing_date,
        "accepted": accepted,
        "items": items,
        "primary": primary,
    }


def _submissions(rows) -> dict:
    keys = ("accession", "form", "filing_date", "accepted", "items", "primary")
    recent = {
        "accessionNumber": [row["accession"] for row in rows],
        "form": [row["form"] for row in rows],
        "filingDate": [row["filing_date"] for row in rows],
        "acceptanceDateTime": [row["accepted"] for row in rows],
        "items": [row["items"] for row in rows],
        "primaryDocument": [row["primary"] for row in rows],
        "reportDate": [row["filing_date"] for row in rows],
        "isXBRL": [1 for _row in rows],
    }
    assert set(keys)
    return {"name": "Acme Inc", "filings": {"recent": recent}}


def _doc_routes(routes: dict, accession: str, docs: dict) -> None:
    nodash = accession.replace("-", "")
    index_url = f"https://www.sec.gov/Archives/edgar/data/{int(CIK)}/{nodash}/index.json"
    routes[index_url] = _FakeResponse(200, json_data={"directory": {"item": [{"name": name} for name in docs]}})
    for name, html in docs.items():
        routes[f"https://www.sec.gov/Archives/edgar/data/{int(CIK)}/{nodash}/{name}"] = _FakeResponse(200, body=html.encode("utf-8"))


def _exhibit(*paragraphs: str) -> str:
    body = "".join(f"<p>{text}</p>" for text in paragraphs)
    return f"<html><body>{body}</body></html>"


def _policy(**overrides) -> ResearchPolicy:
    values = {
        "objectives": (),
        "min_material_voi": 0.01,
        "max_actions": 8,
        "max_http_requests": 20,
        "max_document_bytes": 1_000_000,
        "max_ai_cost_eur": 1.0,
        "max_actions_per_gap": 2,
        "depth": "custom",
    }
    values.update(overrides)
    return ResearchPolicy(**values)


def _evidence_row(evidence_id: str, text: str | None = None) -> dict:
    return {
        "evidence_id": evidence_id,
        "company_id": "acme",
        "kind": "filing_excerpt",
        "text": text or f"evidence {evidence_id}",
        "available_at": "2026-12-01T00:00:00Z",
        "source_url": f"https://sec.gov/{evidence_id}",
    }


# --- synthetic SEC fixture set -------------------------------------------------------------

ACC_DEC = "0000001234-26-000003"
ACC_SEP = "0000001234-26-000002"
ACC_NOV6K = "0000001234-26-000004"
ACC_JAN = "0000001234-27-000001"
ACC_NON202 = "0000001234-26-000005"

DEC_HTML = _exhibit(
    "We expect full-year FY2027 revenue of $10.0 billion to $10.5 billion.",
    "We expect full-year FY2027 revenue of $10.0 billion to $10.5 billion.",
    "We expect non-GAAP operating margin of approximately 45% for FY2027.",
    "We expect GAAP earnings per share of $2.00 to $2.20 for FY2027.",
    "We expect non-GAAP earnings per share of $2.80 to $3.00 for FY2027.",
    "In constant currency, we expect revenue growth of 9% for FY2027.",
    "We expect operating cash flow of at least $3.0 billion for FY2027.",
    "We expect capital expenditures of up to $900 million for FY2027.",
    "We expect ending ARR to grow approximately 3% for FY2027.",
    "We expect Cloud segment revenue of $2.0 billion for FY2027.",
    "We expect Data segment revenue of $3.0 billion for FY2027.",
    "We expect subscription revenue of between $8.0 billion and $8.2 billion for FY2027.",
    "We expect remaining performance obligations of at least $9.0 billion for FY2027.",
    "We expect bookings of $4.0 billion for FY2027.",
    "We expect diluted share count of approximately 380 million for FY2027.",
)

SEP_HTML = "<html><body><p>The following table summarizes Acme's FY2027 targets:</p><table><tr><td>Total revenue</td><td>$9.0 billion to $9.5 billion</td></tr></table></body></html>"

NOV6K_HTML = _exhibit("We expect full-year FY2027 operating income of $1.5 billion to $1.7 billion.")
JAN_HTML = _exhibit("We expect full-year FY2027 revenue of $99.0 billion to $100.0 billion.")


def _fake_http() -> _FakeHttp:
    rows = [
        _filing(ACC_JAN, "8-K", "2027-01-15", "2027-01-15T21:00:00Z", items="2.02", primary="acme8k.htm"),
        _filing(ACC_DEC, "8-K", "2026-12-09", "2026-12-09T21:00:00Z", items="2.02", primary="acme8k.htm"),
        _filing(ACC_NON202, "8-K", "2026-12-10", "2026-12-10T21:00:00Z", items="5.02", primary="acme8k.htm"),
        _filing(ACC_NOV6K, "6-K", "2026-11-05", "2026-11-05T12:00:00Z", items="", primary="acme6k.htm"),
        _filing(ACC_SEP, "8-K", "2026-09-09", "2026-09-09T21:00:00Z", items="2.02", primary="acme8k.htm"),
    ]
    routes = {
        "https://data.sec.gov/submissions/CIK0000001234.json": _FakeResponse(200, json_data=_submissions(rows)),
    }
    _doc_routes(routes, ACC_DEC, {"acme8k.htm": "<html>primary</html>", "acmeex991q3.htm": DEC_HTML})
    _doc_routes(routes, ACC_SEP, {"acmeex991q2.htm": SEP_HTML})
    _doc_routes(routes, ACC_NOV6K, {"acme6k.htm": NOV6K_HTML})
    _doc_routes(routes, ACC_JAN, {"acmeex991q1.htm": JAN_HTML})
    _doc_routes(routes, ACC_NON202, {"acmeex991q5.htm": _exhibit("We expect full-year FY2027 revenue of $50.0 billion.")})
    return _FakeHttp(routes)


def _by_id(result) -> dict:
    return {item["commitment_id"]: item for item in result["commitments"]}


class GuidanceAcquisitionTests(unittest.TestCase):
    def test_acquires_point_in_time_guidance_with_history_and_bounds(self):
        http = _fake_http()
        result = acquire_guidance_evidence(CIK, http, as_of="2026-12-20", subject_id="acme", max_releases=10, max_documents=10)
        diagnostics = result["diagnostics"]
        self.assertEqual(diagnostics["candidate_filings_before_as_of"], 3)
        self.assertEqual(diagnostics["filings_after_as_of_excluded"], 1)
        self.assertEqual(diagnostics["documents_fetched"], 3)
        self.assertEqual(diagnostics["releases_with_guidance"], 3)
        # 7 base requests + 1 SEC filing-index probe used to discover a non-ex_99 release exhibit.
        self.assertEqual(diagnostics["requests_used"], 8)
        self.assertFalse(diagnostics["truncated"])
        # Post-as_of and non-Item-2.02 filings are never fetched.
        self.assertFalse(any("000000123427000001" in url for url in http.requested))
        self.assertFalse(any("000000123426000005" in url for url in http.requested))

        evidence = result["evidence"]
        self.assertEqual(len(evidence), 3)
        dec = next(row for row in evidence if row["metadata"]["accession"] == ACC_DEC)
        self.assertEqual(dec["company_id"], "acme")
        self.assertEqual(dec["kind"], "earnings_release_excerpt")
        self.assertEqual(dec["source_url"], f"https://www.sec.gov/Archives/edgar/data/{int(CIK)}/000000123426000003/acmeex991q3.htm")
        self.assertEqual(dec["available_at"], "2026-12-09T21:00:00Z")
        self.assertIn(ACC_DEC, dec["locator"])
        self.assertEqual(dec["metadata"]["form"], "8-K")
        self.assertEqual(dec["metadata"]["items"], "2.02")
        self.assertEqual(len(dec["digest"]), 64)
        nov = next(row for row in evidence if row["metadata"]["accession"] == ACC_NOV6K)
        self.assertEqual(nov["metadata"]["form"], "6-K")

        by_id = _by_id(result)
        revenue = by_id["revenue:FY2027"]
        self.assertAlmostEqual(revenue["original"]["low"], 9000.0)
        self.assertEqual(len(revenue["revisions"]), 1)
        self.assertAlmostEqual(revenue["revisions"][0]["low"], 10000.0)
        self.assertAlmostEqual(by_id["operating_margin:FY2027:non_gaap"]["original"]["low"], 0.45)
        self.assertAlmostEqual(by_id["eps:FY2027:reported"]["original"]["low"], 2.0)
        self.assertAlmostEqual(by_id["eps:FY2027:non_gaap"]["original"]["low"], 2.8)
        fx = next(item for item in result["commitments"] if item["metric"] == "revenue_growth")
        self.assertEqual(fx["change_type"], "growth_fx_neutral")
        self.assertEqual(by_id["operating_cash_flow:FY2027"]["bound"], "min")
        self.assertEqual(by_id["capex:FY2027"]["bound"], "max")
        self.assertAlmostEqual(by_id["arr_growth:FY2027"]["original"]["low"], 0.03)
        self.assertEqual(by_id["segment_revenue:FY2027:cloud"]["segment"], "Cloud")
        self.assertEqual(by_id["segment_revenue:FY2027:data"]["segment"], "Data")
        self.assertAlmostEqual(by_id["subscription_revenue:FY2027"]["original"]["low"], 8000.0)
        self.assertEqual(by_id["remaining_performance_obligations:FY2027"]["bound"], "min")
        self.assertAlmostEqual(by_id["bookings:FY2027"]["original"]["low"], 4000.0)
        shares = by_id["diluted_share_count:FY2027"]
        self.assertAlmostEqual(shares["original"]["low"], 380.0)
        self.assertIsNone(shares["currency"])
        self.assertAlmostEqual(by_id["operating_income:FY2027"]["original"]["low"], 1500.0)
        # No realised actuals supplied: credibility stays withheld, counts are exposed.
        self.assertEqual(diagnostics["evaluated_count"], 0)
        self.assertGreaterEqual(diagnostics["eligible_count"], 5)
        self.assertIsNone(diagnostics["credibility"])
        self.assertTrue(any("credibility withheld" in item for item in result["limitations"]))

    def test_document_budget_truncates_to_most_recent_release(self):
        http = _fake_http()
        result = acquire_guidance_evidence(CIK, http, as_of="2026-12-20", subject_id="acme", max_releases=10, max_documents=1)
        self.assertEqual(result["diagnostics"]["documents_fetched"], 1)
        self.assertTrue(result["diagnostics"]["truncated"])
        self.assertEqual(len(result["evidence"]), 1)
        self.assertEqual(result["evidence"][0]["metadata"]["accession"], ACC_DEC)

    def test_earlier_as_of_sees_only_earlier_guidance(self):
        http = _fake_http()
        result = acquire_guidance_evidence(CIK, http, as_of="2026-10-01", subject_id="acme", max_releases=10, max_documents=10)
        self.assertEqual(result["diagnostics"]["candidate_filings_before_as_of"], 1)
        self.assertEqual(result["diagnostics"]["filings_after_as_of_excluded"], 3)
        by_id = _by_id(result)
        self.assertAlmostEqual(by_id["revenue:FY2027"]["original"]["low"], 9000.0)
        self.assertNotIn("eps:FY2027:reported", by_id)

    def test_no_http_client_degrades_honestly(self):
        result = acquire_guidance_evidence(CIK, None, as_of="2026-12-20")
        self.assertEqual(result["evidence"], [])
        self.assertTrue(result["diagnostics"]["source_unavailable"])
        self.assertTrue(any("no http client" in item for item in result["limitations"]))

    def test_cache_dir_without_cached_submissions_is_source_unavailable_offline(self):
        import tempfile

        env = {"INVEST_OFFLINE": "1", "SEC_USER_AGENT_CONTACT": "research@example.com"}
        with tempfile.TemporaryDirectory() as cache_dir, mock.patch.dict(os.environ, env):
            result = acquire_guidance_evidence(CIK, None, as_of="2026-12-20", cache_dir=cache_dir)
        self.assertEqual(result["evidence"], [])
        self.assertTrue(result["diagnostics"]["source_unavailable"])

    def test_withdrawal_revision_and_definition_change_history(self):
        rows = [
            _filing("0000001234-26-000011", "8-K", "2026-03-09", "2026-03-09T21:00:00Z", items="2.02", primary="a.htm"),
            _filing("0000001234-26-000012", "8-K", "2026-06-09", "2026-06-09T21:00:00Z", items="2.02", primary="a.htm"),
            _filing("0000001234-26-000013", "8-K", "2026-09-09", "2026-09-09T21:00:00Z", items="2.02", primary="a.htm"),
            _filing("0000001234-26-000014", "8-K", "2026-10-09", "2026-10-09T21:00:00Z", items="2.02", primary="a.htm"),
        ]
        routes = {"https://data.sec.gov/submissions/CIK0000001234.json": _FakeResponse(200, json_data=_submissions(rows))}
        _doc_routes(
            routes,
            "0000001234-26-000011",
            {
                "ex991.htm": _exhibit(
                    "We expect full-year FY2026 revenue growth of 8% to 10%.",
                    "We expect full-year FY2026 operating margin of 40% to 42%.",
                    "We expect Creativity subscription revenue of $2.0 billion for FY2027.",
                )
            },
        )
        _doc_routes(routes, "0000001234-26-000012", {"ex991.htm": _exhibit("We are raising our full-year FY2026 revenue growth outlook to 11% to 12%.")})
        _doc_routes(
            routes,
            "0000001234-26-000013",
            {"ex991.htm": _exhibit("Given the tariff shock, we no longer provide full-year FY2026 revenue growth guidance.")},
        )
        _doc_routes(
            routes,
            "0000001234-26-000014",
            {"ex991.htm": _exhibit("Beginning in FY2027, we will report subscription revenue across Creativity and Productivity; the definition of subscription revenue has changed.")},
        )
        result = acquire_guidance_evidence(CIK, _FakeHttp(routes), as_of="2026-12-20", subject_id="acme", max_releases=10, max_documents=10)
        by_metric = {(item["metric"], item["period"]): item for item in result["commitments"]}
        growth = by_metric[("revenue_growth", "FY2026")]
        self.assertTrue(growth["abandoned"])
        self.assertEqual(len(growth["revisions"]), 1)
        self.assertAlmostEqual(growth["revisions"][0]["low"], 0.11)
        self.assertFalse(by_metric[("operating_margin", "FY2026")]["abandoned"])
        subscription = by_metric[("subscription_revenue", "FY2027")]
        self.assertTrue(subscription["definition_changed"])


class GuidanceAdapterTests(unittest.TestCase):
    def _gap(self) -> ResearchGap:
        return ResearchGap(gap_id="guidance_outlook", stage="guidance", question="q", scope="acme", action="guidance_evidence_search")

    def test_guidance_adapter_acquires_builds_and_reports(self):
        calls = {}

        def fake_acquire(cik, http_client, **kwargs):
            calls["cik"] = cik
            calls.update(kwargs)
            return {
                "evidence": [_evidence_row("EARN-1", "We expect FY2027 revenue of $10 billion.")],
                "disclosures": [{"text": "x"}],
                "commitments": [{"commitment_id": "revenue:FY2027"}],
                "diagnostics": {"requests_used": 2, "documents_fetched": 1},
                "limitations": [],
            }

        def fake_build(analysis, **kwargs):
            calls["evidence_ids"] = [row["evidence_id"] for row in analysis["evidence"]]
            calls["build_kwargs"] = kwargs
            return {"available": True, "commitments": [{"commitment_id": "revenue:FY2027"}], "by_metric": {}}

        adapter = make_guidance_adapter(cik=CIK, acquire=fake_acquire, build_guidance=fake_build, max_documents=4, max_releases=3)
        result = adapter(self._gap(), {"company_id": "acme"}, {"as_of": "2026-12-20", "remaining_http_requests": 5})
        self.assertTrue(result["resolved"])
        self.assertEqual(result["requests"], 2)
        self.assertEqual(result["cost_eur"], 0.0)
        self.assertEqual(calls["as_of"], "2026-12-20")
        self.assertEqual(calls["max_documents"], 4)
        self.assertEqual(calls["evidence_ids"], ["EARN-1"])
        self.assertEqual(result["state_updates"]["guidance_evidence"][0]["evidence_id"], "EARN-1")

    def test_guidance_adapter_source_unavailable(self):
        def fake_acquire(cik, http_client, **kwargs):
            return {"evidence": [], "disclosures": [], "commitments": [], "diagnostics": {"requests_used": 1, "source_unavailable": True}, "limitations": ["x"]}

        adapter = make_guidance_adapter(cik=CIK, acquire=fake_acquire, build_guidance=lambda *a, **k: {"available": False})
        result = adapter(self._gap(), {}, {"as_of": "2026-12-20"})
        self.assertTrue(result["error"].startswith("source_unavailable"))
        self.assertEqual(result["limitation_kind"], "source_unavailable")

    def test_guidance_adapter_in_loop_updates_state_and_acquisition(self):
        def fake_acquire(cik, http_client, **kwargs):
            return {
                "evidence": [_evidence_row("EARN-9", "We expect FY2027 revenue of $10 billion.")],
                "disclosures": [],
                "commitments": [{"commitment_id": "revenue:FY2027"}],
                "diagnostics": {"requests_used": 2},
                "limitations": [],
            }

        adapter = make_guidance_adapter(cik=CIK, acquire=fake_acquire, build_guidance=lambda *a, **k: {"available": True, "commitments": [{}], "by_metric": {}})
        state = {"company_id": "acme", "guidance": {"available": False, "commitments": [], "by_metric": {}}}
        acquisition = {"evidence": []}
        artifact = run_research_loop(state=state, acquisition=acquisition, policy=_policy(), adapters={"guidance": adapter}, as_of=AS_OF)
        self.assertTrue(state["guidance"]["available"])
        self.assertEqual([row["evidence_id"] for row in acquisition["evidence"]], ["EARN-9"])
        self.assertEqual(artifact["actions"][0]["route"], "guidance_evidence_search")
        self.assertEqual(artifact["final_gaps"][0]["status"], "resolved")


class ExtractionAdapterTests(unittest.TestCase):
    def test_segment_adapter_reruns_extraction_over_refreshed_evidence(self):
        seen = {}

        def extract_segments(evidence, state, budget):
            seen["evidence_ids"] = [row["evidence_id"] for row in evidence]
            seen["as_of"] = budget.get("as_of")
            return {
                "segmentation": {"approach": "segment", "evidence_ids": ["SEG-1"]},
                "accounting_bridge": {"applies_to_forecast": True, "evidence_ids": ["SEG-1"]},
                "evidence": [_evidence_row("SEG-1", "Cloud segment revenue was $2 billion.")],
            }

        refreshed = [_evidence_row("REFRESH-1"), {**_evidence_row("FUTURE-1"), "available_at": "2027-06-01T00:00:00Z"}]
        adapter = make_segment_adapter(extract_segments=extract_segments, evidence_source=refreshed)
        gap = ResearchGap(gap_id="segments", stage="segments", question="q", scope="acme", action="segment_evidence_search")
        result = adapter(gap, {}, {"as_of": "2026-12-20"})
        self.assertTrue(result["resolved"])
        self.assertEqual(seen["evidence_ids"], ["REFRESH-1"])
        self.assertEqual(result["provenance"]["pit_rejected_count"], 1)
        self.assertEqual(result["state_updates"]["segmentation"]["approach"], "segment")

    def test_operating_drivers_and_geopolitical_adapters_resolve_in_loop(self):
        def extract_drivers(evidence, state, budget):
            return {"operating_drivers": [{"driver_id": "subs", "quantified": True, "evidence_ids": ["OD-1"]}], "evidence": [_evidence_row("OD-1", "subscribers grew")]}

        def assess(evidence, state, budget):
            return {"geopolitical": {"risk_evidence": [{"evidence_id": "GEO-1"}]}, "evidence": [_evidence_row("GEO-1", "tariff exposure")]}

        state = {
            "company_id": "acme",
            "operating_drivers": [{"driver_id": "subs", "quantified": False}],
            "geopolitical": {"risk_evidence": []},
        }
        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(),
            adapters={
                "operating_drivers": make_operating_drivers_adapter(extract_drivers=extract_drivers),
                "geopolitical": make_geopolitical_adapter(assess=assess),
            },
            as_of=AS_OF,
        )
        statuses = {gap["gap_id"]: gap["status"] for gap in artifact["final_gaps"]}
        self.assertEqual(statuses["operating_drivers"], "resolved")
        self.assertEqual(statuses["geopolitical_exposure"], "resolved")

    def test_dependencies_deferred_without_callback_and_resolved_with_callback(self):
        state = {
            "company_id": "acme",
            "dependencies": {
                "dependencies": [{"edge_id": "e1", "quantified": False, "evidence_ids": ["D1"]}],
                "coverage": {"accepted_edges": 1, "quantitative_edges": 0, "qualitative_factor_ids": ["fx"]},
                "material_driver_candidates": [{"factor_id": "fx", "score": 2}],
            },
        }
        deferred = run_research_loop(
            state={**state, "dependencies": state["dependencies"]},
            acquisition={"evidence": []},
            policy=_policy(),
            adapters={"dependencies": make_dependencies_adapter()},
            as_of=AS_OF,
        )
        remaining = {row["stage"]: row for row in deferred["remaining_questions"]}
        self.assertEqual(remaining["dependencies"]["reason"], "deferred_no_route")
        self.assertIn("dependency_acquisition", remaining["dependencies"]["suggested_next_source"])
        self.assertIn("routes_unavailable", deferred["stopping_reasons"])

        def extract_dependencies(evidence, state, budget):
            return {
                "dependencies": {
                    "dependencies": [{"edge_id": "e1", "quantified": True, "evidence_ids": ["D9"]}],
                    "coverage": {"accepted_edges": 1, "quantitative_edges": 1, "qualitative_factor_ids": []},
                },
                "evidence": [_evidence_row("D9", "fx sensitivity quantified")],
                "resolved": True,
            }

        resolved_state = {
            "company_id": "acme",
            "dependencies": {
                "dependencies": [{"edge_id": "e1", "quantified": False, "evidence_ids": ["D1"]}],
                "coverage": {"accepted_edges": 1, "quantitative_edges": 0, "qualitative_factor_ids": ["fx"]},
                "material_driver_candidates": [{"factor_id": "fx", "score": 2}],
            },
        }
        resolved = run_research_loop(
            state=resolved_state,
            acquisition={"evidence": []},
            policy=_policy(),
            adapters={"dependencies": make_dependencies_adapter(extract_dependencies=extract_dependencies)},
            as_of=AS_OF,
        )
        self.assertEqual(resolved["final_gaps"][0]["status"], "resolved")

    def test_peers_adapter_with_and_without_callback(self):
        gap = ResearchGap(gap_id="peers", stage="peers", question="q", scope="acme", action="peer_validation")
        refused = make_peers_adapter()(gap, {}, {"as_of": "2026-12-20"})
        self.assertIn("deferred", refused["error"])
        self.assertEqual(refused["limitation_kind"], "deferred_no_callback")

        def rediscover(gap, state, evidence, budget):
            return {
                "peers": {
                    "peer_metrics": {"PEER1": {"included": True, "evidence_ids": ["PEER-E1"]}},
                    "baskets": {"direct": {"adequate": True}},
                    "refusals": [],
                },
                "evidence": [_evidence_row("PEER-E1", "peer metrics")],
            }

        state = {
            "company_id": "acme",
            "peers": {"peer_metrics": {}, "baskets": {}, "refusals": []},
            "gap_inputs": {"peers": {"impact_low": 0.5, "uncertainty": 1.0, "resolvability": 1.0}},
        }
        artifact = run_research_loop(state=state, acquisition={"evidence": []}, policy=_policy(), adapters={"peers": make_peers_adapter(rediscover=rediscover)}, as_of=AS_OF)
        self.assertEqual(artifact["final_gaps"][0]["status"], "resolved")


class NewsVerificationAdapterTests(unittest.TestCase):
    def _gap(self, stage="news", action="news_discovery") -> ResearchGap:
        return ResearchGap(gap_id="n1", stage=stage, question="q", scope="acme", action=action)

    def _state(self) -> dict:
        return {"company_id": "acme", "news": {"events": [{"event_key": "ev1", "company_id": "acme", "sources": []}], "items": []}}

    def test_verified_event_is_corroborated_and_only_verified_items_promoted(self):
        def verify(*, event, executor, catalog, as_of, remaining_budget):
            updated = {
                **event,
                "verdict": "verified_event",
                "sources": [
                    {"publisher": "Reuters", "url": "https://example.com/a", "published": "2026-11-01", "accessible": True, "independent": True, "evidence_id": "SRC-A"},
                    {"publisher": "SEC filing", "url": "https://sec.gov/b", "published": "2026-11-02", "accessible": True, "independent": True, "evidence_id": "SRC-B"},
                ],
            }
            return {"event": updated, "verdict": "verified_event", "requests": 2}

        adapter = make_news_verification_adapter(verify=verify)
        result = adapter(self._gap(), self._state(), {"as_of": "2026-12-20", "remaining_http_requests": 5})
        self.assertTrue(result["resolved"])
        self.assertTrue(result["corroborated"])
        self.assertEqual(len(result["evidence"]), 2)
        self.assertTrue(all(row["metadata"]["numeric_use_allowed"] is False for row in result["evidence"]))
        self.assertEqual(len(result["state_updates"]["news"]["items"]), 1)
        self.assertEqual(len(result["state_updates"]["news"]["events"]), 1)

    def test_discovery_only_headline_is_never_promoted(self):
        def verify(*, event, executor, catalog, as_of, remaining_budget):
            return {"event": {**event, "verdict": "discovery_only", "sources": []}, "verdict": "discovery_only", "requests": 1}

        adapter = make_news_verification_adapter(verify=verify)
        result = adapter(self._gap(), self._state(), {"as_of": "2026-12-20", "remaining_http_requests": 5})
        self.assertFalse(result["resolved"])
        self.assertEqual(result["state_updates"]["news"]["items"], [])
        self.assertEqual(len(result["state_updates"]["news"]["events"]), 1)

    def test_conflicting_verification_signals_unresolved_contradiction(self):
        def verify(*, event, executor, catalog, as_of, remaining_budget):
            return {"event": {**event, "verdict": "conflicting", "conflict": True, "sources": []}, "verdict": "conflicting", "requests": 1}

        adapter = make_news_verification_adapter(verify=verify)
        result = adapter(self._gap(), self._state(), {"as_of": "2026-12-20", "remaining_http_requests": 5})
        self.assertFalse(result["resolved"])
        self.assertTrue(result["unresolved_contradiction"])

    def test_missing_executor_is_provider_restriction(self):
        adapter = make_news_verification_adapter()
        result = adapter(self._gap(), self._state(), {"as_of": "2026-12-20", "remaining_http_requests": 5})
        self.assertTrue(result["provider_restricted"])
        self.assertIn("provider_restriction", result["error"])

    def test_corroboration_gap_resolves_in_loop_with_two_sources(self):
        def verify(*, event, executor, catalog, as_of, remaining_budget):
            updated = {
                **event,
                "verdict": "verified_event",
                "sources": [
                    {"publisher": "Reuters", "url": "https://example.com/a", "published": "2026-11-01", "accessible": True, "independent": True, "evidence_id": "SRC-A"},
                    {"publisher": "SEC filing", "url": "https://sec.gov/b", "published": "2026-11-02", "accessible": True, "independent": True, "evidence_id": "SRC-B"},
                ],
            }
            return {"event": updated, "verdict": "verified_event", "requests": 2}

        event = {"event_key": "ev1", "company_id": "acme", "sources": []}
        state = {
            "company_id": "acme",
            "news": {"events": [event], "items": []},
            "corroboration": {"independent_sources": 1, "evidence_ids": ["OLD"], "events": [event]},
            "gap_inputs": {"corroboration": {"impact_low": 0.5, "uncertainty": 1.0, "resolvability": 1.0}},
        }
        artifact = run_research_loop(
            state=state,
            acquisition={"evidence": []},
            policy=_policy(),
            adapters={"corroboration": make_news_verification_adapter(verify=verify)},
            as_of=AS_OF,
        )
        statuses = {gap["gap_id"]: gap["status"] for gap in artifact["final_gaps"]}
        self.assertEqual(statuses["evidence_corroboration"], "resolved")
        self.assertIn("corroborated_evidence", artifact["stopping_reasons"])


class GuidanceConsistencyTests(unittest.TestCase):
    def test_context_builder_uses_acquired_guidance_evidence_once(self):
        from invest.redflags.context_builder import _default_guidance

        analysis = {
            "identity": {"company_id": "acme", "ticker": "ACME"},
            "evidence": [],
            "guidance_evidence": [
                {
                    "evidence_id": "EARN-ACME-1",
                    "company_id": "acme",
                    "kind": "earnings_release_excerpt",
                    "text": "We expect full-year FY2027 revenue of $10.0 billion to $10.5 billion.",
                    "available_at": "2026-12-09T21:00:00Z",
                    "published_at": "2026-12-09",
                    "source_url": "https://sec.gov/acmeex991.htm",
                }
            ],
            "financial_package": {"company_inputs": {"company_id": "acme", "reporting_currency": "USD", "history": []}},
        }
        block, limitations = _default_guidance(analysis, "2026-12-20", "acme")
        self.assertEqual([item["metric"] for item in block["commitments"]], ["revenue"])
        self.assertEqual(block["evidence_ids"], ["EARN-ACME-1"])
        self.assertEqual(block["evaluated_count"], 0)
        self.assertEqual(block["eligible_count"], 1)
        self.assertEqual(block["historical_accuracy"]["minimum_evaluated_for_credibility"], 3)
        self.assertEqual(limitations, [])

    def test_missing_guidance_is_not_healthy(self):
        from invest.redflags.context_builder import _default_guidance

        block, limitations = _default_guidance({"identity": {"company_id": "acme"}, "evidence": []}, "2026-12-20", "acme")
        self.assertEqual(block["commitments"], [])
        self.assertTrue(any("no explicit quantitative guidance" in item for item in limitations))


class EvidenceRequestTests(unittest.TestCase):
    def test_standard_requests_cover_segments_geography_kpis_accounting_and_guidance(self):
        requests = initial_research_requests("acme", "standard")
        self.assertEqual(len(requests), 9)
        by_id = {row["request_id"]: row for row in requests}
        self.assertIn("8-K", by_id["guidance"]["forms"])
        self.assertIn("6-K", by_id["guidance"]["forms"])
        terms = {term.lower() for row in requests for term in row["query_terms"]}
        for term in (
            "segment revenue",
            "geographic revenue",
            "revenue by geography",
            "arr",
            "subscription revenue",
            "remaining performance obligations",
            "bookings",
            "accounting policies",
            "revenue recognition",
            "operating margin",
            "share count",
        ):
            self.assertIn(term, terms)
        self.assertTrue(all(row["source_route"] in ROUTE_CATALOG for row in requests))
        self.assertTrue(all(row["max_items"] <= 8 for row in requests))

    def test_quick_requests_still_cover_guidance_within_budget(self):
        requests = initial_research_requests("acme", "quick")
        self.assertEqual([row["request_id"] for row in requests], ["business_segments", "management_governance", "interim_results", "dependency_sensitivities"])
        interim = next(row for row in requests if row["request_id"] == "interim_results")
        self.assertIn("8-K", interim["forms"])
        terms = {term.lower() for row in requests for term in row["query_terms"]}
        self.assertIn("guidance", terms)
        self.assertIn("segment revenue", terms)


if __name__ == "__main__":
    unittest.main()
