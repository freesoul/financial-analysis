"""Phase A (M7.5.4A) production orchestration and forecast-review propagation tests."""
# pylint: disable=missing-class-docstring,missing-function-docstring,unsubscriptable-object,wrong-import-position,too-few-public-methods,protected-access,useless-return

from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
import types
import unittest
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from invest.analysis import orchestrator  # noqa: E402
from invest.analysis.eligibility import assess_eligibility  # noqa: E402
from invest.analysis.guidance import build_structured_guidance  # noqa: E402
from invest.analysis.independent_forecast import compute_independent_operating_forecast, reconcile_independent_with_guidance  # noqa: E402
from invest.analysis.operating_drivers import extract_operating_drivers, propose_driver_forecast  # noqa: E402
from invest.analysis.operating_history import acquire_operating_history  # noqa: E402
from invest.analysis.operating_intelligence import select_final_forecast_driver  # noqa: E402
from invest.analysis.orchestrator import analyze_ticker  # noqa: E402
from invest.analysis.peer_intelligence import run_peer_intelligence  # noqa: E402


def _load_adbe_document() -> dict:
    raw = json.loads((ROOT / "fixtures/real/research/m7_3_6_1_regression_ADBE.json").read_text())
    return raw["results"][0] if isinstance(raw.get("results"), list) and raw["results"] else raw


def _write_synthetic_operating_releases(root: Path, *, cik: str = "796343") -> None:
    periods = []
    year, quarter = 2024, 1
    for _ in range(11):
        month = {1: 3, 2: 6, 3: 9, 4: 12}[quarter]
        day = {3: 31, 6: 30, 9: 30, 12: 31}[month]
        periods.append(date(year, month, day))
        quarter += 1
        if quarter == 5:
            quarter = 1
            year += 1
    for index, current in enumerate(periods[4:]):
        prior = date(current.year - 1, current.month, {3: 31, 6: 30, 9: 30, 12: 31}[current.month])
        published = current + timedelta(days=30)
        current_month = {3: "March", 6: "June", 9: "September", 12: "December"}[current.month]
        prior_month = {3: "March", 6: "June", 9: "September", 12: "December"}[prior.month]

        def values(period: date) -> tuple[float, float, float]:
            offset = periods.index(period)
            members = 100.0 * (1.015**offset)
            arpu = 10.0 * (1.012**offset)
            revenue = ((members / 1.015 + members) / 2.0 if offset > 0 else members) * arpu
            return members, arpu, revenue

        mc, ac, rc = values(current)
        mp, ap, rp = values(prior)
        html = f"""<html><body><p>FOR IMMEDIATE RELEASE {published.strftime("%B %d, %Y")}</p>
        <p>In millions, except per membership amounts</p>
        <table><tr><td></td><td>Three Months Ended {current_month} {current.day}, {current.year}</td>
        <td>Three Months Ended {prior_month} {prior.day}, {prior.year}</td></tr>
        <tr><td>Global Streaming Paid Memberships</td><td>{mc:.1f}</td><td>{mp:.1f}</td></tr>
        <tr><td>Global average revenue per membership</td><td>${ac:.2f}</td><td>${ap:.2f}</td></tr>
        <tr><td>Subscription revenue</td><td>${rc:.1f}</td><td>${rp:.1f}</td></tr>
        <tr><td>Total revenue</td><td>${rc:.1f}</td><td>${rp:.1f}</td></tr>
        <tr><td>Operating income</td><td>${rc * 0.2:.1f}</td><td>${rp * 0.2:.1f}</td></tr>
        </table></body></html>"""
        name = f"release_{index}"
        (root / f"{name}.body").write_text(html, encoding="utf-8")
        url = f"https://www.sec.gov/Archives/edgar/data/{cik}/0000796343{index:02d}000001/ex991.htm"
        (root / f"{name}.json").write_text(json.dumps({"url": url}), encoding="utf-8")


class _FakeAI:
    def usage_summary(self) -> dict:
        return {"calls": 0, "input_tokens": 0, "output_tokens": 0, "estimated_cost_usd": 0.0, "estimated_cost_eur": 0.0}


class ProductionOrchestrationPhaseATests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.doc = _load_adbe_document()
        cls._production_cache: dict[tuple, dict] = {}

    def _run_production(
        self,
        cache_root: Path,
        *,
        evidence: list[dict],
        ticker: str = "ADBE",
        offline: bool = True,
        peers_override: dict | None = None,
        extra_patches: list | None = None,
    ) -> dict:
        cache_key = None
        if not extra_patches:
            cache_key = (
                json.dumps(evidence, sort_keys=True, default=str),
                ticker,
                offline,
                json.dumps(peers_override, sort_keys=True, default=str) if peers_override is not None else None,
                tuple(sorted(path.name for path in cache_root.iterdir())),
            )
            cached = self._production_cache.get(cache_key)
            if cached is not None:
                return copy.deepcopy(cached)
        doc = copy.deepcopy(self.doc)
        identity = {**doc["identity"], "ticker": ticker}
        market = doc["market"]
        financial_package = doc["financial_package"]
        classification_payload = copy.deepcopy(doc["profile"].get("classification") or {"archetype": "software", "sector": "Technology", "segment_classifications": []})
        classification = types.SimpleNamespace(
            archetype=doc["profile"].get("archetype") or "software",
            sector="Technology",
            confidence=0.9,
            ambiguity=None,
            secondary_archetypes=[],
            segment_classifications=classification_payload.get("segment_classifications") or [],
            to_dict=lambda: classification_payload,
        )

        class FakeReference:
            def __init__(self, *_args, **_kwargs):
                pass

        class FakeSec:
            def __init__(self, *_args, **_kwargs):
                pass

            def fetch_submissions(self, _cik):
                return {"sic": "7372"}, {}

        robust_beta = {
            "selected_own_beta": market.get("beta", 1.0),
            "company_beta_detail": market.get("beta_detail") or {"beta": market.get("beta", 1.0), "source": "frozen", "window": "frozen"},
            "reliability": "frozen",
            "uncertainty_range": None,
            "selection_basis": "frozen",
            "candidates": [],
            "peer_betas": [],
            "warnings": [],
        }
        acquisition = {
            "evidence": copy.deepcopy(evidence),
            "conditions_report": doc.get("conditions_report") or {},
            "conditions_context": doc.get("conditions_context") or {},
        }
        governance_acquisition = {"governance": doc.get("governance") or {}, "evidence": {}, "limitations": []}
        # These tests assert forecast/peer/eligibility propagation through the production orchestrator.
        # Event intelligence and SEC guidance-release acquisition are covered by their own integration
        # suites; stubbing them here avoids unrelated live SEC/event acquisition in the online peer test
        # and removes ~4s of event deduplication per pipeline run.
        event_summary_stub = {
            "schema": "m7_5_4b_1_company_event_intelligence_summary_v2",
            "available": False,
            "limitations": ["event intelligence isolated in forecast/peer integration tests"],
            "ai_calls": 0,
            "ai_eur": 0.0,
        }
        patches = [
            patch("invest.analysis.event_pipeline.summarize_company_event_intelligence", lambda *_a, **_k: copy.deepcopy(event_summary_stub)),
            patch.object(orchestrator, "_acquire_guidance_release_evidence", lambda **_k: ({}, 0, None)),
            patch.object(orchestrator, "_market_reference", lambda _http: FakeReference()),
            patch.object(orchestrator, "resolve_unseen_company", lambda _http, _t: identity),
            patch.object(orchestrator, "_profile_snapshot", lambda *_a, **_k: market),
            patch.object(orchestrator, "acquire_financial_package", lambda **_k: financial_package),
            patch.object(
                orchestrator,
                "prepare_financial_package_evidence",
                lambda document, **_k: ({"financial_package": document["financial_package"]}, document["financial_package"].get("financial_evidence_assessment") or {}),
            ),
            patch.object(orchestrator, "SecEdgarClient", FakeSec),
            patch.object(
                orchestrator,
                "discover_peers",
                lambda **_k: copy.deepcopy(peers_override) if peers_override is not None else doc["peers"],
            ),
            patch.object(orchestrator, "estimate_robust_beta", lambda *_a, **_k: robust_beta),
            patch.object(orchestrator, "run_initial_acquisition", lambda **_k: acquisition),
            patch.object(orchestrator, "extract_disclosed_sensitivities", lambda *_a, **_k: doc.get("disclosed_sensitivities") or {"sensitivities": []}),
            patch.object(orchestrator, "run_generic_dependency_research", lambda **_k: doc.get("dependencies") or {"dependencies": []}),
            patch.object(orchestrator, "classify_company", lambda *_a, **_k: classification),
            patch.object(orchestrator, "_build_profile_with_deferred_claim_refusal", lambda *_a, **_k: (doc["profile"], None)),
            patch.object(orchestrator, "_run_r9_research_loop", lambda **_k: {}),
            patch.object(orchestrator, "build_company_research", lambda **_k: doc["research"]),
            patch.object(orchestrator, "investigate_geopolitical_exposure", lambda **_k: doc.get("geopolitical_exposure") or {}),
            patch.object(orchestrator, "assess_news_evidence", lambda **_k: doc.get("news_evidence_assessment") or {}),
            patch("invest.analysis.operating_acquisition.acquire_cached_operating_evidence", lambda *_a, **_k: {"evidence": [], "diagnostics": {}}),
            patch.object(orchestrator, "propose_forecast_assumptions", lambda *_a, **_k: {"payload": None, "mode": "offline", "call": None}),
            patch.object(
                orchestrator,
                "run_adversarial_review",
                lambda **_k: (doc.get("forecast") or {}).get("adversarial_review") or {"material_challenges": []},
            ),
            patch.object(orchestrator, "fetch_external_analyst_checks", lambda *_a, **_k: {}),
            patch("invest.redflags.governance_fetch.acquire_governance", lambda *_a, **_k: governance_acquisition),
        ]
        patches.extend(extra_patches or [])
        for patcher in patches:
            patcher.start()
        try:
            offline_env = {"INVEST_OFFLINE": "1" if offline else "0", "INVEST_PEER_CACHE_DIR": str(cache_root / "peer_financials")}
            with patch.dict(os.environ, offline_env):
                result = analyze_ticker(
                    ticker,
                    as_of=datetime(2026, 12, 20, tzinfo=UTC),
                    cache_dir=cache_root,
                    ai_client=_FakeAI(),
                    fixtures=ROOT / "fixtures" / "real",
                    refresh=False,
                    horizon=3,
                )
        finally:
            for patcher in reversed(patches):
                patcher.stop()
        if cache_key is not None:
            self._production_cache[cache_key] = result
        return result

    def _isolated(self, cache_root: Path, *, evidence: list[dict], ticker: str = "ADBE") -> dict:
        doc = copy.deepcopy(self.doc)
        identity = {**doc["identity"], "ticker": ticker}
        fp = doc["financial_package"]
        profile = doc["profile"]
        operating_document = {"financial_package": fp, "profile": profile, "identity": {**identity, "reporting_currency": fp.get("reporting_currency")}, "ticker": ticker, "as_of": "2026-12-20"}
        history = acquire_operating_history(operating_document, cache_dir=cache_root, as_of="2026-12-20", ticker=ticker.lower())
        independent = compute_independent_operating_forecast(operating_document, history_data=history, horizon=3)
        guidance = build_structured_guidance(
            {"evidence": evidence, "financial_package": fp},
            as_of="2026-12-20",
            currency=fp.get("reporting_currency"),
            subject_id=ticker.lower(),
        )
        reconciliation = reconcile_independent_with_guidance(independent, guidance)
        classification = doc["profile"].get("classification") or {}
        drivers = extract_operating_drivers(
            classification=classification,
            segment_financials=doc["profile"].get("segment_financials") or {},
            evidence=evidence,
            as_of=datetime(2026, 12, 20, tzinfo=UTC),
            subject_id=ticker.lower(),
        )
        history_rows = (fp.get("company_inputs") or {}).get("history") or []
        fallback = orchestrator._fallback_assumptions(history_rows, (fp.get("company_inputs") or {}).get("actuals") or {}, 3)
        fallback["archetype"] = doc["profile"].get("archetype") or "software"
        base_assumptions, _ = orchestrator.build_base_assumptions(fallback, None, horizon=3, evidence_by_id={}, profile=profile)
        growth_row = next((row for row in base_assumptions if row.get("metric") == "revenue_growth"), None)
        prior_growth_path = [float(x) for x in (growth_row or {}).get("values") or [] if isinstance(x, (int, float))]
        actual_revenue = (profile.get("actuals") or {}).get("revenue")
        rate = float(profile.get("reporting_to_valuation_rate") or fp.get("fx_translation", {}).get("reporting_per_valuation") or 1.0)
        reporting_revenue = float(actual_revenue) * rate if isinstance(actual_revenue, (int, float)) else None
        guidance_driver = propose_driver_forecast(
            drivers=drivers,
            history=history_rows,
            horizon=3,
            forward_guidance=guidance,
            base_revenue_override=reporting_revenue,
            subsequent_growth=prior_growth_path or None,
        )
        driver, adoption = select_final_forecast_driver(independent, reconciliation, guidance_driver)
        return {
            "history": history,
            "independent": independent,
            "guidance": guidance,
            "reconciliation": reconciliation,
            "driver": driver,
            "adoption": adoption,
        }

    def test_actual_orchestrator_preserves_accepted_forecast_through_valuation_and_eligibility(self):
        evidence = [
            {
                "evidence_id": f"E{i}",
                "kind": "filing_excerpt",
                "provider": "frozen",
                "title": "Business description",
                "text": "The company provides subscription software products and services to enterprise customers.",
                "available_at": "2026-01-01",
                "published_at": "2026-01-01",
            }
            for i in range(8)
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_synthetic_operating_releases(root)
            isolated = self._isolated(root, evidence=evidence)
            produced = self._run_production(root, evidence=evidence)
        independent = produced["independent_operating_forecast"]
        self.assertTrue(independent["available"])
        self.assertEqual(independent["basis_kind"], "memberships_x_observed_arpu")
        self.assertEqual(independent["forecast_classification"], "independently_forecast_factor")
        self.assertEqual(independent["input_fingerprint"], isolated["independent"]["input_fingerprint"])
        self.assertEqual(independent["revenue_growth"], isolated["independent"]["revenue_growth"])
        self.assertEqual(independent["operating_margin"], isolated["independent"]["operating_margin"])
        self.assertEqual(independent["factor_freshness"], isolated["independent"]["factor_freshness"])
        self.assertEqual(produced["guidance_reconciliation"]["outcomes"], isolated["reconciliation"]["outcomes"])
        self.assertEqual([r["outcome"] for r in produced["guidance_reconciliation"]["rows"]], [r["outcome"] for r in isolated["reconciliation"]["rows"]])
        self.assertEqual(produced["production_integration"]["final_adoption_policy"], isolated["adoption"])
        self.assertTrue(produced["forecast"]["operating_driver_application"]["applied"])
        self.assertEqual(produced["forecast"]["operating_driver_application"]["new_values"], isolated["driver"]["revenue_growth"])
        assumption_growth = next(row for row in produced["forecast"]["assumptions"] if row.get("metric") == "revenue_growth")
        assumption_margin = next(row for row in produced["forecast"]["assumptions"] if row.get("metric") == "ebit_margin")
        self.assertEqual(assumption_growth["values"], isolated["driver"]["revenue_growth"])
        self.assertEqual(assumption_margin["values"], isolated["driver"]["operating_margin"])
        rows = produced["valuation"]["base_forecast"]["rows"]
        self.assertAlmostEqual(rows[0]["revenue_growth"], isolated["driver"]["revenue_growth"][0], places=10)
        self.assertAlmostEqual(rows[0]["ebit_margin"], isolated["driver"]["operating_margin"][0], places=10)
        expected_year1_revenue = rows[0]["previous_revenue"] * (1 + isolated["driver"]["revenue_growth"][0])
        self.assertAlmostEqual(rows[0]["revenue"], expected_year1_revenue, places=6)
        expected_year1_ebit = rows[0]["revenue"] * isolated["driver"]["operating_margin"][0]
        self.assertAlmostEqual(rows[0]["base_ebit"], expected_year1_ebit, places=6)
        self.assertIsNotNone(produced["base_value_per_share_conditional"])
        self.assertIsNotNone(produced["valuation"]["methods"])
        self.assertEqual(produced["ai_usage"]["calls"], 0)
        self.assertEqual((produced["cache"]["http_metrics_totals"] or {}).get("external_calls"), 0)
        self.assertEqual(produced["guidance_reconciliation"]["outcomes"], ["insufficient_evidence"])
        self.assertFalse(produced["eligibility"]["forecast_review_required"])
        self.assertFalse(any(flag in {"unresolved_forecast_disagreement", "forecast_manual_review_required"} for flag in produced["eligibility"]["flags"]))
        # Publication is blocked by unrelated frozen claim/economic conditions; the accepted forecast
        # is still applied to the valuation calculation and exposed diagnostically.
        self.assertFalse(produced["eligibility"]["point_estimate_publishable"])
        self.assertTrue(produced["eligibility"]["conditional_valuation"])
        self.assertFalse(produced["eligibility"]["eligible_for_valuation_driven_allocation"])
        self.assertIn("point_estimate_refused_unbounded_claims", produced["eligibility"]["flags"])
        self.assertIn("base_value_per_share", produced.get("diagnostic_valuation") or {})

    def test_actual_orchestrator_propagates_unresolved_disagreement_and_preserves_manual_review_distinction(self):
        evidence = copy.deepcopy(self.doc.get("evidence") or [])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_synthetic_operating_releases(root)
            isolated = self._isolated(root, evidence=evidence)
            produced = self._run_production(root, evidence=evidence)
        self.assertIn("unresolved_disagreement", produced["guidance_reconciliation"]["outcomes"])
        self.assertTrue(produced["guidance_reconciliation"]["material_unresolved_disagreement"])
        self.assertTrue(produced["production_integration"]["final_adoption_policy"]["manual_review_required"])
        self.assertEqual(produced["production_integration"]["final_adoption_policy"], isolated["adoption"])
        self.assertFalse(produced["production_integration"]["final_adoption_policy"]["guidance_adopted_for_revenue"])
        self.assertEqual(produced["independent_operating_forecast"]["revenue_growth"], isolated["independent"]["revenue_growth"])
        self.assertTrue(produced["eligibility"]["forecast_review_required"])
        self.assertIn("material_unresolved_forecast_disagreement", produced["eligibility"]["forecast_review_reasons"])
        self.assertIn("unresolved_forecast_disagreement", produced["eligibility"]["flags"])
        self.assertEqual(
            sum(1 for flag in produced["eligibility"]["flags"] if flag in {"unresolved_forecast_disagreement", "forecast_manual_review_required"}),
            1,
        )
        self.assertTrue(produced["eligibility"]["manual_review_required"])
        self.assertFalse(produced["eligibility"]["eligible_for_valuation_driven_allocation"])
        self.assertTrue(produced["eligibility"]["research_available"])
        self.assertTrue(produced["eligibility"]["forecast_review_required"])
        self.assertEqual(produced["eligibility"]["forecast_review_reasons"], ["material_unresolved_forecast_disagreement"])
        self.assertFalse(produced["eligibility"]["eligible_for_valuation_driven_allocation"])

    def test_actual_orchestrator_handles_refused_independent_forecast_without_silent_overwrite(self):
        evidence = copy.deepcopy(self.doc.get("evidence") or [])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)  # no operating history cache -> refused forecast
            isolated = self._isolated(root, evidence=evidence)
            produced = self._run_production(root, evidence=evidence)
        self.assertFalse(produced["independent_operating_forecast"]["available"])
        self.assertEqual(produced["independent_operating_forecast"]["forecast_classification"], "insufficient_operating_evidence")
        self.assertFalse(isolated["independent"]["available"])
        self.assertEqual(produced["guidance_reconciliation"]["outcomes"], isolated["reconciliation"]["outcomes"])
        self.assertEqual(produced["production_integration"]["final_adoption_policy"]["adopted_variant"], isolated["adoption"]["adopted_variant"])
        self.assertTrue(
            produced["production_integration"]["final_adoption_policy"]["manual_review_required"] or produced["production_integration"]["final_adoption_policy"]["independent_used"] is False
        )
        self.assertIn("adopted_variant", produced["forecast"]["final_adoption_policy"])
        self.assertEqual(produced["forecast"]["final_adoption_policy"], produced["production_integration"]["final_adoption_policy"])
        self.assertFalse(produced["production_integration"]["final_adoption_policy"]["independent_used"])
        # Refused forecast is exposed in operating-history/independent-forecast refusal metadata,
        # not silently converted into an independent path.
        self.assertFalse(produced["operating_history_summary"]["available"])
        self.assertTrue(produced["operating_history_summary"]["limitations"] or produced["operating_history_summary"]["refusal"])
        refusal = produced["independent_operating_forecast"].get("refusal") or {}
        self.assertEqual(refusal.get("code"), "insufficient_operating_history")
        self.assertFalse(produced["production_integration"]["final_adoption_policy"]["independent_used"])
        self.assertTrue(produced["forecast"]["operating_driver_application"].get("applied"))
        self.assertNotEqual(produced["forecast"]["operating_driver_application"].get("source_kind"), "independent_operating_forecast")

    def test_peer_intelligence_production_result_equals_isolated_component_execution(self):
        evidence = copy.deepcopy(self.doc.get("evidence") or [])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_synthetic_operating_releases(root)
            produced = self._run_production(root, evidence=evidence)
        production_peer = produced.get("peer_economic_intelligence")
        self.assertIsInstance(production_peer, dict)
        self.assertTrue(production_peer.get("available"))
        direct = run_peer_intelligence(
            {
                "ticker": "ADBE",
                "identity": produced["identity"],
                "as_of": produced["as_of"],
                "financial_package": produced["financial_package"],
                "profile": produced["profile"],
                "market": produced["market"],
                "evidence": produced["evidence"],
                "peers": produced["peers"],
                "independent_operating_forecast": produced["independent_operating_forecast"],
                "guidance_reconciliation": produced["guidance_reconciliation"],
                "cost_of_capital": produced["cost_of_capital"],
            },
            config={"offline": True, "financial_level": 3},
        )
        self.assertEqual(production_peer["summary"]["candidate_count"], direct["summary"]["candidate_count"])
        self.assertEqual(production_peer["summary"]["basket_counts"], direct["summary"]["basket_counts"])
        self.assertEqual(production_peer["summary"]["relative_valuation_available"], direct["summary"]["relative_valuation_available"])
        self.assertEqual(production_peer["summary"]["beta_review_available"], direct["summary"]["beta_review_available"])
        self.assertEqual(production_peer["forecast_challenge"]["outcome"], direct["forecast_challenge"]["outcome"])
        self.assertEqual(production_peer["forecast_challenge"]["frozen_standalone_forecast_hash"], direct["forecast_challenge"]["frozen_standalone_forecast_hash"])

    def test_online_production_initiates_missing_peer_acquisition_while_offline_does_not(self):
        evidence = copy.deepcopy(self.doc.get("evidence") or [])
        peers_override = copy.deepcopy(self.doc.get("peers") or {})
        metrics = peers_override.setdefault("peer_metrics", {})
        metrics["ZZTEST"] = {
            "ticker": "ZZTEST",
            "name": "ZZ Test Software Inc.",
            "cik": "999123456",
            "currency": "USD",
            "revenue_m": 500.0,
            "operating_margin": 0.20,
            "revenue_cagr": 0.10,
            "market_cap_m": 5000.0,
            "price_currency": "USD",
            "valuation_currency": "USD",
            "identity_verified": True,
            "metrics_available": True,
            "similarity": {"description_token_overlap": 0.25, "industry_match": 1.0, "sector_match": 1.0, "sic_exact": 1.0, "size_similarity": 0.9},
        }
        acquisitions = []

        class FakeFmp:
            def __init__(self, *_args, **_kwargs):
                pass

            def profile(self, symbol):
                if symbol == "ZZTEST":
                    return {
                        "provider": "FMP profile",
                        "symbol": "ZZTEST",
                        "company_name": "ZZ Test Software Inc.",
                        "description": "ZZ Test Software Inc. provides subscription creative design software and cloud document collaboration tools to enterprise and creative customers.",
                        "industry": "Software - Application",
                        "sector": "Technology",
                        "country": "US",
                        "exchange": "NASDAQ",
                        "source_url": "https://provider.example/profile?symbol=ZZTEST&apikey=REDACTED",
                        "retrieved_at": "2026-12-26T16:00:00Z",
                        "sha256": "synthetic",
                    }
                return None

            def search_symbol(self, _query, **_kwargs):
                return {"results": []}

        class FakeFinnhub:
            def __init__(self, *_args, **_kwargs):
                pass

            def profile2(self, _symbol):
                raise RuntimeError("no finnhub profile in deterministic test")

        def fake_acquire_financials(query, **_kwargs):
            acquisitions.append(query)
            return None

        extra = [
            patch("invest.data.providers.FmpClient", FakeFmp),
            patch("invest.data.providers.FinnhubClient", FakeFinnhub),
            patch("invest.analysis.financial_acquisition.acquire_financials", fake_acquire_financials),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_synthetic_operating_releases(root)
            produced = self._run_production(root, evidence=evidence, peers_override=peers_override, offline=False, extra_patches=extra)
        peer_result = produced.get("peer_economic_intelligence") or {}
        row = next((item for item in peer_result.get("peer_candidates") or [] if item.get("ticker") == "ZZTEST"), None)
        self.assertIsNotNone(row)
        self.assertTrue(row.get("description"))
        self.assertTrue(row.get("business_description_evidence_available"))
        self.assertGreater(peer_result["summary"]["business_descriptions_acquired"], 0)
        zz_row = next((item for item in peer_result.get("peer_candidates") or [] if item.get("ticker") == "ZZTEST"), {})
        self.assertTrue((zz_row.get("description_source") or {}).get("provider") == "FMP profile")
        self.assertGreater(len(acquisitions), 0)
        self.assertEqual(peer_result["summary"]["ai_calls"], 0)
        # Offline mode does not acquire descriptions or launch financial acquisition.
        acquisitions.clear()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_synthetic_operating_releases(root)
            offline_produced = self._run_production(root, evidence=evidence, peers_override=peers_override, offline=True, extra_patches=extra)
        offline_peer = offline_produced.get("peer_economic_intelligence") or {}
        offline_row = next((item for item in offline_peer.get("peer_candidates") or [] if item.get("ticker") == "ZZTEST"), None)
        self.assertIsNotNone(offline_row)
        self.assertFalse(offline_row.get("description"))
        self.assertEqual(acquisitions, [])
        self.assertEqual(offline_peer["summary"]["external_calls"], 0)


class ForecastReviewEligibilityPropagationTests(unittest.TestCase):
    def _inputs(self, **overrides) -> dict:
        base = {
            "evidence_count": 20,
            "research": {"business_model": {"classification": "software"}, "financial_position": {"facts": {"revenue": 100.0}}},
            "financial_data_quality": {
                "annual_filing": {"form": "10-K"},
                "interim_reconciliation": {"available": True, "source": "SEC companyfacts 10-Q bridge"},
                "annual_reconciliation": {"warnings": []},
            },
            "valuation": {"base_value_per_share": 100.0, "methods": [{"template_id": "consolidated_fcff_dcf"}]},
            "claims_bounds": {"point_estimate_refused": False, "claim_bounds_material": False},
            "economic_validation": {"revisions": []},
            "adversarial": {"material_challenges": []},
            "peers": {"baskets": {"core": {"adequate": True}}},
            "confidence": {"category_assessment": {"model_uncertainty": {"label": "medium"}, "financial_data_quality": {"label": "medium"}, "company_business_risk": {"label": "medium"}}},
            "stability": {"material_instability_detected": False, "primary_comparison": {"within_observed_range": True}},
            "provenance": {
                "actuals": {
                    "revenue": 100.0,
                    "operating_income": 20.0,
                    "cash_and_equivalents": 10.0,
                    "total_debt": 5.0,
                    "diluted_shares": 10.0,
                    "claim_statuses": {"cash_and_equivalents": "verified", "total_debt": "verified", "diluted_shares": "verified"},
                },
                "claims": {"bridge_conditional": False},
                "short_window_beta": False,
                "fx_ads_low_confidence": False,
                "newer_interim_filed": False,
            },
        }
        base.update(overrides)
        return base

    def test_unresolved_forecast_review_blocks_allocation_only_without_double_counting_or_suppressing_research(self):
        baseline = assess_eligibility(**self._inputs())
        self.assertTrue(baseline["eligible_for_valuation_driven_allocation"])
        reconciliation = {
            "outcomes": ["unresolved_disagreement"],
            "material_disagreement": True,
            "material_unresolved_disagreement": True,
            "manual_review_required": True,
        }
        adoption = {"manual_review_required": True, "guidance_recommended_for_revenue": False, "guidance_recommended_for_margin": False}
        result = assess_eligibility(**self._inputs(forecast_reconciliation=reconciliation, forecast_adoption_policy=adoption))
        self.assertTrue(result["research_available"])
        self.assertTrue(result["eligible_for_portfolio_risk_analysis"])
        self.assertTrue(result["point_estimate_publishable"])
        self.assertFalse(result["conditional_valuation"])
        self.assertTrue(result["forecast_review_required"])
        self.assertTrue(result["manual_review_required"])
        self.assertFalse(result["eligible_for_valuation_driven_allocation"])
        self.assertFalse(result["eligible"])
        self.assertEqual(result["flags"].count("unresolved_forecast_disagreement"), 1)
        self.assertNotIn("forecast_manual_review_required", result["flags"])
        self.assertEqual(result["forecast_review_reasons"], ["material_unresolved_forecast_disagreement"])
        self.assertEqual(result["analytical_blockers"], baseline["analytical_blockers"])
        self.assertTrue(result["analytical_validity"]["forecast_economically_supported"])
        self.assertTrue(result["valuation_financially_defensible"])

    def test_guidance_more_credible_recommendation_is_review_only_and_corroboration_clears_review(self):
        recommendation = assess_eligibility(
            **self._inputs(
                forecast_reconciliation={"outcomes": ["guidance_more_credible"], "material_disagreement": True, "material_unresolved_disagreement": False, "manual_review_required": True},
                forecast_adoption_policy={"manual_review_required": True, "guidance_recommended_for_revenue": True, "guidance_recommended_for_margin": False},
            )
        )
        self.assertTrue(recommendation["forecast_review_required"])
        self.assertFalse(recommendation["eligible_for_valuation_driven_allocation"])
        self.assertIn("forecast_manual_review_required", recommendation["flags"])
        self.assertIn("guidance_more_credible_requires_explicit_review", recommendation["forecast_review_reasons"])
        self.assertTrue(recommendation["eligible_for_portfolio_risk_analysis"])
        corroborated = assess_eligibility(
            **self._inputs(
                forecast_reconciliation={"outcomes": ["independently_corroborated"], "material_disagreement": False, "material_unresolved_disagreement": False, "manual_review_required": False},
                forecast_adoption_policy={"manual_review_required": False, "guidance_recommended_for_revenue": False, "guidance_recommended_for_margin": False},
            )
        )
        self.assertFalse(corroborated["forecast_review_required"])
        self.assertTrue(corroborated["eligible_for_valuation_driven_allocation"])


if __name__ == "__main__":
    unittest.main()
