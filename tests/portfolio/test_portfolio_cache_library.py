"""OPT: portfolio cached-analysis library must not inflate memory (offline).

Regression coverage for the measured OOM root cause: building the library
used to parse, revalidate and retain every cached document (plus a second
library per cache miss). The library now keeps metadata only, revalidates
only the winning candidate, retains a bounded number of bodies, and can be
shared across workers via ``_acquire_analyses(..., library=...)``.

No network/AI calls; all documents are synthetic tempdir fixtures.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import invest.redflags.portfolio_service as portfolio_service
from invest.redflags.portfolio_service import (
    _MAX_RETAINED_ANALYSES,
    _acquire_analyses,
    _analysis_from_cache_root,
    _AnalysisLibrary,
)

AS_OF = "2026-03-31"
FRESH = "2026-03-01T00:00:00Z"
AS_OF_DT = datetime(2026, 3, 31, tzinfo=UTC)


def _analysis(ticker, name, *, as_of=FRESH, isin=None, cik="111111", company_id=None, depth="standard", **extra):
    document = {
        "ticker": ticker,
        "as_of": as_of,
        "research_depth": depth,
        "identity": {
            "ticker": ticker,
            "tickers": [ticker],
            "name": name,
            "cik": cik,
            "company_id": company_id or f"{ticker.lower()}_inc",
            "isin": isin,
        },
        "market": {"ticker": ticker, "company_name": name, "isin": isin, "cik": cik, "price_currency": "USD", "exchange": "NYSE"},
        "financial_package": {"company_inputs": {"ticker": ticker, "entity_name": name, "facts": {"revenue": 1}}},
        "research": {"business": {"summary": "operating company"}},
        "valuation": {"value": 1},
        "peers": [{"present": True}],
        "dependencies": [{"present": True}],
        "red_flags": {"items": []},
    }
    document.update(extra)
    return document


def _write(path: Path, document) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(document, str):
        path.write_text(document, encoding="utf-8")
    else:
        path.write_text(json.dumps(document), encoding="utf-8")
    return path


class _Env:
    def __init__(self, case: unittest.TestCase):
        tmp = tempfile.TemporaryDirectory()
        case.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.analyses = self.root / "analyses"
        self.cache = self.root / "cache" / "analyze"
        self.analyses.mkdir(parents=True)
        self.cache.mkdir(parents=True)

    def library(self):
        return _AnalysisLibrary(self.analyses, cache_root=self.cache)

    def write_cache(self, ticker, document):
        return _write(self.cache / ticker.casefold() / "analysis.json", document)

    def issuer(self, issuer_id, ticker, name, **extra):
        row = {"issuer_id": issuer_id, "ticker": ticker, "symbol": ticker, "name": name, "issuer_name": name, "asset_class": "equity", "research_eligible": True}
        row.update(extra)
        return row


class NoOffTargetHydrationTests(unittest.TestCase):
    def test_canonical_hit_loads_and_revalidates_only_the_target(self):
        env = _Env(self)
        target = env.write_cache("TGT", _analysis("TGT", "Target Co", cik="101"))
        for ticker in ("AAA", "BBB", "CCC"):
            env.write_cache(ticker, _analysis(ticker, f"{ticker} Co", cik="102", payload="x" * 4096))
        _write(env.analyses / "OFF1.json", _analysis("OFF1", "Offtarget One Co", cik="103", payload="y" * 4096))
        library = env.library()

        original_load = portfolio_service._load_analysis_file
        original_revalidate = portfolio_service._revalidated_cached_analysis
        loaded_paths: list[Path] = []
        revalidated_tickers: list[str] = []

        def recording_load(path, cache_root=None):
            loaded_paths.append(Path(path))
            return original_load(path, cache_root=cache_root)

        def recording_revalidate(analysis, cache_root=None):
            revalidated_tickers.append(str(analysis.get("ticker")))
            return original_revalidate(analysis, cache_root=cache_root)

        with (
            patch.object(portfolio_service, "_load_analysis_file", side_effect=recording_load),
            patch.object(portfolio_service, "_revalidated_cached_analysis", side_effect=recording_revalidate),
        ):
            result = library.lookup({"ticker": "TGT", "name": "Target Co"})

        self.assertIsNotNone(result["analysis"])
        self.assertEqual(result["analysis"]["ticker"], "TGT")
        self.assertEqual(result["path"], target)
        self.assertEqual(loaded_paths, [target])
        self.assertEqual(revalidated_tickers, ["TGT"])
        # Winner selection uses the full shared metadata index (one transient
        # decode per file, bodies discarded): off-target files contribute
        # metadata only — never loaded, revalidated, or retained as bodies.
        self.assertEqual(len(library._metadata), 5)
        self.assertIsNotNone(library._index)
        self.assertTrue(all(entry.get("document") is None for entry in library._entries))
        self.assertLessEqual(len(library._loaded), _MAX_RETAINED_ANALYSES)

    def test_retained_bodies_are_bounded_across_distinct_lookups(self):
        env = _Env(self)
        tickers = ("ONE1", "TWO2", "THR3", "FOU4")
        for ticker in tickers:
            env.write_cache(ticker, _analysis(ticker, f"{ticker} Co", cik="201"))
        library = env.library()
        for ticker in tickers:
            result = library.lookup({"ticker": ticker, "name": f"{ticker} Co"})
            self.assertEqual(result["analysis"]["ticker"], ticker)
            self.assertLessEqual(len(library._loaded), _MAX_RETAINED_ANALYSES)
        self.assertTrue(all(entry.get("document") is None for entry in library._entries))

    def test_diagnostics_never_retains_bodies(self):
        env = _Env(self)
        env.write_cache("GOOD", _analysis("GOOD", "Good Co", cik="301"))
        _write(env.analyses / "broken.json", "{not json")
        _write(env.analyses / "list.json", "[1, 2, 3]")
        library = env.library()
        diagnostics = library.diagnostics()
        self.assertEqual(diagnostics["files_indexed"], 3)
        self.assertEqual(diagnostics["compatible_files"], 1)
        self.assertEqual(diagnostics["rejected_files"], {"incompatible_schema": 2})
        self.assertEqual(diagnostics["retained_bodies"], 0)
        self.assertEqual(len(library._loaded), 0)
        self.assertTrue(all(entry.get("document") is None for entry in library._entries))


class IdentityAndAliasTests(unittest.TestCase):
    def test_content_identity_overrides_misleading_filename(self):
        env = _Env(self)
        _write(env.analyses / "WRONG.json", _analysis("RIGHT", "Right Co", cik="999"))
        _write(env.cache / "zzz" / "analysis.json", _analysis("AAA", "Aaa Co", cik="998"))
        library = env.library()

        wrong = library.lookup({"ticker": "WRONG", "name": "Wrong Co"})
        self.assertIsNone(wrong["analysis"])
        self.assertEqual(wrong["reason_code"], "no_match")

        by_content_ticker = library.lookup({"ticker": "RIGHT", "name": "Broker Label"})
        self.assertIsNotNone(by_content_ticker["analysis"])
        self.assertEqual(by_content_ticker["analysis"]["ticker"], "RIGHT")

        by_content_in_cache = library.lookup({"ticker": "AAA", "name": "Broker Label"})
        self.assertIsNotNone(by_content_in_cache["analysis"])
        self.assertEqual(by_content_in_cache["analysis"]["ticker"], "AAA")

        zzz = library.lookup({"ticker": "ZZZ", "name": "Zzz Broker"})
        self.assertIsNone(zzz["analysis"])

    def test_lookup_by_cik_isin_company_id_canonical_and_exact_name(self):
        env = _Env(self)
        _write(env.cache / "abc" / "analysis.json", _analysis("ABC", "Acme Inc", cik="777001", isin="US777001ISIN", company_id="acme_global"))
        _write(env.cache / "msft" / "analysis.json", _analysis("MSFT", "Microsoft Corp", cik="789019"))
        _write(env.analyses / "export-final_v2.json", _analysis("EXP", "Export Co", cik="555"))
        library = env.library()

        by_cik = library.lookup({"ticker": "ZZZ", "name": "Broker Label", "cik": "0777001"})
        self.assertEqual(by_cik["cache_match_basis"], "cik")
        self.assertEqual(by_cik["analysis"]["ticker"], "ABC")

        by_isin = library.lookup({"ticker": "ZZY", "name": "Broker Label", "isin": "US777001ISIN"})
        self.assertEqual(by_isin["cache_match_basis"], "isin")
        self.assertEqual(by_isin["analysis"]["ticker"], "ABC")

        by_company = library.lookup({"ticker": "ZZX", "name": "Broker Label", "company_id": "ACME_GLOBAL"})
        self.assertEqual(by_company["cache_match_basis"], "company_id")
        self.assertEqual(by_company["analysis"]["ticker"], "ABC")

        by_canonical = library.lookup({"ticker": "MSF", "symbol": "MSF", "name": "Broker Label", "canonical_ticker": "MSFT"})
        self.assertEqual(by_canonical["cache_match_basis"], "ticker")
        self.assertEqual(by_canonical["analysis"]["ticker"], "MSFT")

        by_exact_name = library.lookup({"ticker": "ZZW", "name": "Acme Corporation"})
        self.assertEqual(by_exact_name["cache_match_basis"], "exact_name")
        self.assertEqual(by_exact_name["analysis"]["ticker"], "ABC")

    def test_uncanonical_and_malformed_filenames_do_not_break_or_hide_files(self):
        env = _Env(self)
        _write(env.analyses / "AdBe_Analysis.json", _analysis("ADBE", "Adobe Inc", cik="401"))
        _write(env.analyses / "export-final_v2.json", _analysis("EXP", "Export Co", cik="402"))
        _write(env.cache / "MsFt" / "analysis.json", _analysis("MSFT", "Microsoft Corp", cik="403"))
        _write(env.analyses / "broken.json", "{not json")
        _write(env.analyses / "listdoc.json", "[1, 2, 3]")
        library = env.library()

        for ticker, expected in (("ADBE", "ADBE"), ("EXP", "EXP"), ("MSFT", "MSFT")):
            result = library.lookup({"ticker": ticker, "name": "Broker Label"})
            self.assertIsNotNone(result["analysis"], ticker)
            self.assertEqual(result["analysis"]["ticker"], expected)

        miss = library.lookup({"ticker": "MISS", "name": "Missing Co"})
        self.assertIsNone(miss["analysis"])
        self.assertEqual(miss["reason_code"], "no_match")


class SelectionPriorityTests(unittest.TestCase):
    def test_deeper_newer_duplicate_wins_over_analyses_dir(self):
        env = _Env(self)
        _write(env.analyses / "AAA.json", _analysis("AAA", "Aaa Co", cik="501", depth="quick", as_of="2026-01-01T00:00:00Z"))
        cached = env.write_cache("AAA", _analysis("AAA", "Aaa Co", cik="501", depth="deep", as_of=FRESH))
        result = env.library().lookup({"ticker": "AAA", "name": "Aaa Co"})
        self.assertEqual(result["path"], cached)

    def test_analyses_dir_wins_exact_ties(self):
        env = _Env(self)
        exported = _write(env.analyses / "TIE.json", _analysis("TIE", "Tie Co", cik="502"))
        env.write_cache("TIE", _analysis("TIE", "Tie Co", cik="502"))
        result = env.library().lookup({"ticker": "TIE", "name": "Tie Co"})
        self.assertEqual(result["path"], exported)

    def test_point_in_time_valid_duplicate_wins_over_future_deeper_file(self):
        env = _Env(self)
        _write(env.analyses / "AAA.json", _analysis("AAA", "Aaa Co", cik="503", depth="standard", as_of=FRESH))
        env.write_cache("AAA", _analysis("AAA", "Aaa Co", cik="503", depth="deep", as_of="2026-06-01T00:00:00Z"))
        result = env.library().lookup({"ticker": "AAA", "name": "Aaa Co"}, as_of_dt=AS_OF_DT)
        self.assertIsNotNone(result["analysis"])
        self.assertEqual(result["path"], env.analyses / "AAA.json")

    def test_below_top_key_compatible_candidate_wins_over_legacy_top_key(self):
        env = _Env(self)
        # Higher-priority CIK key matches only a legacy document (nonstandard name);
        # the canonical ticker file is compatible and must win on compatibility.
        _write(env.analyses / "legacy-co.json", _analysis("LEGX", "Legacy Co", cik="111", schema_version="legacy-1"))
        compatible = _write(env.analyses / "AAA.json", _analysis("AAA", "Aaa Co", cik="222"))
        result = env.library().lookup({"ticker": "AAA", "name": "Aaa Co", "cik": "111"})
        self.assertIsNotNone(result["analysis"])
        self.assertEqual(result["path"], compatible)
        self.assertEqual(result["cache_match_basis"], "ticker")

    def test_legacy_named_rejection_still_reports_legacy_schema(self):
        env = _Env(self)
        _write(env.analyses / "LEG.json", _analysis("LEG", "Legacy Co", cik="601", schema_version="legacy-1"))
        result = env.library().lookup({"ticker": "LEG", "name": "Legacy Co"})
        self.assertIsNone(result["analysis"])
        self.assertEqual(result["reason_code"], "legacy_schema")


class LegacyFilenameCompetesTests(unittest.TestCase):
    """Equal/higher-priority legacy-named candidates compete with canonical files."""

    def test_newer_legacy_named_duplicate_beats_canonical_older_before_diagnostics(self):
        env = _Env(self)
        _write(env.analyses / "AAA.json", _analysis("AAA", "Aaa Co", cik="901", depth="standard", as_of="2026-01-01T00:00:00Z"))
        legacy = _write(env.analyses / "export-final_v2.json", _analysis("AAA", "Aaa Co", cik="901", depth="deep", as_of="2026-03-15T00:00:00Z"))
        library = env.library()
        self.assertIsNone(library._index)
        # No diagnostics() call before lookup: selection must already see the
        # legacy-named newer/deeper duplicate sharing the same ticker key.
        result = library.lookup({"ticker": "AAA", "name": "Aaa Co"})
        self.assertIsNotNone(result["analysis"])
        self.assertEqual(result["path"], legacy)
        diagnostics = library.diagnostics()
        self.assertEqual(diagnostics["files_indexed"], 2)
        self.assertEqual(diagnostics["compatible_files"], 2)

    def test_legacy_named_higher_priority_key_beats_canonical_ticker_candidate(self):
        env = _Env(self)
        _write(env.analyses / "AAA.json", _analysis("AAA", "Aaa Co", cik="222", depth="standard"))
        legacy = _write(env.analyses / "archive-copy.json", _analysis("AAA", "Aaa Co", cik="111", depth="deep"))
        result = env.library().lookup({"ticker": "AAA", "name": "Aaa Co", "cik": "111"})
        self.assertIsNotNone(result["analysis"])
        self.assertEqual(result["path"], legacy)
        self.assertEqual(result["cache_match_basis"], "cik")

    def test_future_legacy_named_duplicate_loses_to_pit_valid_canonical(self):
        env = _Env(self)
        canonical = _write(env.analyses / "AAA.json", _analysis("AAA", "Aaa Co", cik="902", depth="standard", as_of=FRESH))
        _write(env.analyses / "export-final_v2.json", _analysis("AAA", "Aaa Co", cik="902", depth="deep", as_of="2026-06-01T00:00:00Z"))
        result = env.library().lookup({"ticker": "AAA", "name": "Aaa Co"}, as_of_dt=AS_OF_DT)
        self.assertIsNotNone(result["analysis"])
        self.assertEqual(result["path"], canonical)


class HydrationFailClosedTests(unittest.TestCase):
    """A file changed after its metadata snapshot must never be reused."""

    def test_identity_change_after_snapshot_fails_closed(self):
        env = _Env(self)
        path = env.write_cache("AAA", _analysis("AAA", "Aaa Co", cik="1001"))
        library = env.library()
        library._ensure_index()
        _write(path, _analysis("BBB", "Bee Co", cik="1002"))
        result = library.lookup({"ticker": "AAA", "name": "Aaa Co"})
        self.assertIsNone(result["analysis"])
        self.assertEqual(result["reason_code"], "cache_snapshot_changed")

    def test_pit_change_after_snapshot_fails_closed(self):
        env = _Env(self)
        path = env.write_cache("AAA", _analysis("AAA", "Aaa Co", cik="1003", as_of=FRESH))
        library = env.library()
        library._ensure_index()
        _write(path, _analysis("AAA", "Aaa Co", cik="1003", as_of="2026-06-01T00:00:00Z", depth="deep"))
        result = library.lookup({"ticker": "AAA", "name": "Aaa Co"}, as_of_dt=AS_OF_DT)
        self.assertIsNone(result["analysis"])
        self.assertEqual(result["reason_code"], "cache_snapshot_changed")

    def test_same_stat_identity_swap_fails_closed_on_hydration_recheck(self):
        env = _Env(self)
        swapped = _analysis("BBB", "Bee Co", cik="1005", pad="")
        swapped_base_len = len(json.dumps(swapped))
        original_empty = _analysis("AAA", "Aaa Co", cik="1004", pad="")
        original = dict(original_empty)
        original["pad"] = "o" * (swapped_base_len - len(json.dumps(original_empty)) + 32)
        original_text = json.dumps(original)
        swapped["pad"] = "x" * (len(original_text) - swapped_base_len)
        swapped_text = json.dumps(swapped)
        self.assertGreater(len(swapped["pad"]), 0)
        self.assertEqual(len(swapped_text), len(original_text))
        path = env.write_cache("AAA", original)
        original_stat = path.stat()
        self.assertEqual(len(path.read_text(encoding="utf-8")), len(original_text))
        library = env.library()
        library._ensure_index()
        path.write_text(swapped_text, encoding="utf-8")
        os.utime(path, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
        current = path.stat()
        self.assertEqual((current.st_size, current.st_mtime_ns), (original_stat.st_size, original_stat.st_mtime_ns))
        result = library.lookup({"ticker": "AAA", "name": "Aaa Co"})
        self.assertIsNone(result["analysis"])
        self.assertEqual(result["reason_code"], "cache_snapshot_changed")

    def test_unchanged_file_still_hydrates_after_snapshot(self):
        env = _Env(self)
        env.write_cache("AAA", _analysis("AAA", "Aaa Co", cik="1006"))
        library = env.library()
        library._ensure_index()
        result = library.lookup({"ticker": "AAA", "name": "Aaa Co"}, as_of_dt=AS_OF_DT)
        self.assertEqual(result["analysis"]["ticker"], "AAA")


class IsolatedCacheRootRevalidationTests(unittest.TestCase):
    """Library hydration must revalidate against the library's own cache root."""

    def test_library_load_passes_its_cache_root_to_revalidation(self):
        env = _Env(self)
        path = env.write_cache("ISO", _analysis("ISO", "Iso Co", cik="1201"))
        library = env.library()
        original_revalidate = portfolio_service._revalidated_cached_analysis
        seen_roots: list = []

        def recording_revalidate(analysis, cache_root=None):
            seen_roots.append(cache_root)
            return original_revalidate(analysis, cache_root=cache_root)

        with patch.object(portfolio_service, "_revalidated_cached_analysis", side_effect=recording_revalidate):
            result = library.lookup({"ticker": "ISO", "name": "Iso Co"})
            self.assertEqual(result["analysis"]["ticker"], "ISO")
            self.assertEqual(seen_roots, [env.cache])

            seen_roots.clear()
            document = portfolio_service._load_analysis_file(path)
            self.assertEqual(document["ticker"], "ISO")
            self.assertEqual(seen_roots, [None])

            seen_roots.clear()
            document = portfolio_service._load_analysis_file(path, cache_root=env.cache)
            self.assertEqual(document["ticker"], "ISO")
            self.assertEqual(seen_roots, [env.cache])


class SharedLibraryTests(unittest.TestCase):
    def _acquire_kwargs(self, env):
        return {
            "analyses_dir": env.analyses,
            "cache_root": env.cache,
            "as_of_text": AS_OF,
            "offline": True,
            "ai_client": None,
            "budget_eur": 0.0,
            "skip_governance": True,
            "max_workers": 1,
        }

    def test_acquire_analyses_uses_prebuilt_library_without_rebuilding(self):
        env = _Env(self)
        env.write_cache("HIT", _analysis("HIT", "Hit Co", cik="701"))
        shared = env.library()
        issuers = [env.issuer("HIT", "HIT", "Hit Co"), env.issuer("MISS", "MISS", "Miss Co")]
        with patch.object(portfolio_service, "_AnalysisLibrary", side_effect=AssertionError("library must not be rebuilt")):
            outcomes = _acquire_analyses(issuers, library=shared, **self._acquire_kwargs(env))
        self.assertEqual(outcomes["HIT"]["analysis"]["ticker"], "HIT")
        self.assertIsNone(outcomes["MISS"]["analysis"])
        self.assertGreater(len(shared._metadata), 0)

    def test_acquire_analyses_default_still_builds_a_library(self):
        env = _Env(self)
        env.write_cache("HIT", _analysis("HIT", "Hit Co", cik="702"))
        outcomes = _acquire_analyses([env.issuer("HIT", "HIT", "Hit Co")], **self._acquire_kwargs(env))
        self.assertEqual(outcomes["HIT"]["analysis"]["ticker"], "HIT")

    def test_analysis_from_cache_root_reuses_shared_library(self):
        env = _Env(self)
        env.write_cache("TSM", _analysis("TSM", "TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD", cik="703"))
        shared = env.library()
        with patch.object(portfolio_service, "_AnalysisLibrary", side_effect=AssertionError("library must not be rebuilt")):
            direct, path = _analysis_from_cache_root(env.cache, "TSM", library=shared)
            by_name, _path = _analysis_from_cache_root(env.cache, "TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD", library=shared)
        self.assertEqual(direct["ticker"], "TSM")
        self.assertTrue(str(path).endswith("analysis.json"))
        self.assertEqual(by_name["ticker"], "TSM")

    def test_shared_library_force_refresh_semantics_unchanged(self):
        env = _Env(self)
        env.write_cache("HIT", _analysis("HIT", "Hit Co", cik="704"))
        shared = env.library()
        outcomes = _acquire_analyses([env.issuer("HIT", "HIT", "Hit Co")], library=shared, force_refresh=True, **self._acquire_kwargs(env))
        self.assertIsNone(outcomes["HIT"]["analysis"])
        self.assertEqual(outcomes["HIT"]["rejection_reason"], "force_refresh")


class ConcurrentLookupTests(unittest.TestCase):
    def test_concurrent_lookups_are_consistent(self):
        env = _Env(self)
        tickers = ("AAA", "BBB", "CCC", "DDD")
        for ticker in tickers:
            env.write_cache(ticker, _analysis(ticker, f"{ticker} Co", cik="801"))
        library = env.library()

        def lookup_ticker(ticker):
            found = library.lookup({"ticker": ticker, "name": f"{ticker} Co"})
            return ticker, found["analysis"]["ticker"] if found.get("analysis") else None

        tasks = [ticker for ticker in tickers for _round in range(5)]
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lookup_ticker, tasks))
        self.assertEqual(results, [(ticker, ticker) for ticker in tasks])
        self.assertLessEqual(len(library._loaded), _MAX_RETAINED_ANALYSES)
        self.assertEqual(len(library._metadata), 4)


if __name__ == "__main__":
    unittest.main()
