#!/usr/bin/env python3
"""Milestone 7.5.5 WP2/WP19 — authoritative immutable experiment manifest.

Freezes the real portfolio snapshot, provenance, cache inventory, code/config
fingerprints, old private reports and the AI usage-ledger baseline before any
incremental research.  Writes only to the private experiment directory
(``.cache/rebuild/portfolio/m7_5_5/``) and never contacts the network or AI.

Usage:
    python docs/audit/m7_5_5_build_manifest.py
    python docs/audit/m7_5_5_build_manifest.py --cutoff 2026-12-26T19:20:00Z
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

EXPERIMENT_DIR = ROOT / ".cache" / "rebuild" / "portfolio" / "m7_5_5"
INPUT_DIR = EXPERIMENT_DIR / "inputs"
MANIFEST_PATH = EXPERIMENT_DIR / "manifest.json"
MANIFEST_HASH_PATH = EXPERIMENT_DIR / "manifest.sha256"

CANONICAL_LEDGER = ROOT / ".cache" / "invest" / "ai" / "usage" / "ledger.jsonl"
NESTED_RUN_LEDGER = ROOT / ".cache" / "invest" / "ai" / "ai" / "usage" / "ledger.jsonl"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str | None:
    try:
        return sha256_bytes(Path(path).read_bytes())
    except OSError:
        return None


def tree_fingerprint(root: Path, *, suffixes: tuple[str, ...] = ("*.py",), exclude: tuple[str, ...] = ("__pycache__",)) -> dict:
    files = sorted(path for path in root.rglob("*") if path.is_file() and any(path.match(pattern) for pattern in suffixes))
    files = [path for path in files if not any(part in exclude for part in path.parts)]
    digest = hashlib.sha256()
    total_bytes = 0
    for path in files:
        rel = str(path.relative_to(ROOT))
        digest.update(rel.encode())
        try:
            data = path.read_bytes()
        except OSError:
            data = b""
        total_bytes += len(data)
        digest.update(sha256_bytes(data).encode())
    return {"files": len(files), "bytes": total_bytes, "sha256": digest.hexdigest()}


def ledger_state(path: Path) -> dict:
    rows = 0
    billed = 0
    cached = 0
    cost = 0.0
    last_timestamp = None
    if path.exists():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            rows += 1
            status = str(row.get("status") or "")
            if status == "cached":
                cached += 1
            else:
                billed += 1
            try:
                cost += float(row.get("cost_eur") or 0.0)
            except (TypeError, ValueError):
                pass
            timestamp = row.get("timestamp")
            if timestamp and (last_timestamp is None or str(timestamp) > str(last_timestamp)):
                last_timestamp = str(timestamp)
    return {
        "path": str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path),
        "exists": path.exists(),
        "records": rows,
        "billed_records": billed,
        "local_cache_records": cached,
        "total_cost_eur_all_history": round(cost, 6),
        "last_timestamp": last_timestamp,
        "sha256": sha256_file(path),
    }


def _git(*args: str) -> str:
    try:
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:  # pylint: disable=broad-except
        return ""


def _file_meta(path: Path) -> dict:
    stat = path.stat()
    return {
        "path": str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path),
        "bytes": stat.st_size,
        "mtime_utc": datetime.fromtimestamp(stat.st_mtime, tz=UTC).isoformat(),
        "sha256": sha256_file(path),
    }


def _directory_inventory(root: Path, pattern: str = "*") -> dict:
    files = [path for path in sorted(root.glob(pattern)) if path.is_file()]
    total = sum(path.stat().st_size for path in files)
    digest = hashlib.sha256()
    newest = None
    oldest = None
    for path in files:
        digest.update(str(path.relative_to(ROOT)).encode())
        digest.update((sha256_file(path) or "").encode())
        mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
        newest = mtime if newest is None or mtime > newest else newest
        oldest = mtime if oldest is None or mtime < oldest else oldest
    return {
        "files": len(files),
        "bytes": total,
        "sha256": digest.hexdigest(),
        "oldest_mtime_utc": oldest.isoformat() if oldest else None,
        "newest_mtime_utc": newest.isoformat() if newest else None,
    }


def _old_reports() -> list[dict]:
    candidates = [
        ROOT / ".cache" / "rebuild" / "portfolio" / "portfolio-analyze.json",
        ROOT / ".cache" / "rebuild" / "portfolio" / "portfolio-analyze.md",
        ROOT / ".cache" / "rebuild" / "portfolio" / "portfolio-analyze.xlsx",
        ROOT / ".cache" / "rebuild" / "portfolio" / "portfolio-decision-report.json",
        ROOT / ".cache" / "rebuild" / "portfolio" / "portfolio-decision-report.md",
        ROOT / ".cache" / "rebuild" / "portfolio" / "portfolio-decision-report.xlsx",
        ROOT / ".cache" / "rebuild" / "portfolio" / "m7_5_research_bottleneck.json",
        ROOT / ".cache" / "rebuild" / "portfolio" / "m7_4_frozen_portfolio.json",
        ROOT / ".cache" / "rebuild" / "portfolio" / "m7_5_2_after" / "portfolio-analyze.json",
        ROOT / ".cache" / "rebuild" / "portfolio" / "m7_5_2b_corrected_after" / "portfolio-analyze.json",
        ROOT / ".cache" / "reports" / "readiness.json",
        ROOT / ".cache" / "reports" / "risk-report.json",
        ROOT / ".cache" / "reports" / "risk-report.md",
        ROOT / ".cache" / "reports" / "risk-report.xlsx",
        ROOT / ".cache" / "reports" / "consolidated-overview.json",
    ]
    rows = []
    for path in candidates:
        if path.exists() and path.is_file():
            rows.append(_file_meta(path))
    return rows


def build_manifest(cutoff: str) -> dict:
    from invest.ai.pricing import DEFAULT_EUR_PER_USD, MODEL_PRICING  # pylint: disable=import-outside-toplevel
    from invest.brokers.cli import resolve_portfolio_path  # pylint: disable=import-outside-toplevel
    from invest.brokers.consolidate import consolidate_paths  # pylint: disable=import-outside-toplevel
    from invest.portfolio.risk_market import load_market_data  # pylint: disable=import-outside-toplevel

    INPUT_DIR.mkdir(parents=True, exist_ok=True)
    broker_paths = [resolve_portfolio_path(None, broker, "default") for broker in ("ibkr", "etoro")]
    broker_paths.append(resolve_portfolio_path(None, "manual", "default"))
    restricted_path = ROOT / ".cache" / "invest" / "brokers" / "restricted-assets-default.json"
    portfolio = consolidate_paths(broker_paths, base_currency="EUR")

    snapshot_path = INPUT_DIR / "portfolio_snapshot.json"
    snapshot_bytes = (json.dumps(portfolio, indent=2, sort_keys=True, default=str) + "\n").encode("utf-8")
    snapshot_path.write_bytes(snapshot_bytes)
    snapshot_hash = sha256_bytes(snapshot_bytes)

    # Stable snapshot projection (no generated-at timestamps).
    statement_dates = sorted({str(row.get("statement_date")) for row in portfolio.get("imports") or [] if row.get("statement_date")})
    imported_timestamps = sorted({str(row.get("imported_at")) for row in portfolio.get("imports") or [] if row.get("imported_at")})
    broker_meta = []
    for path in broker_paths:
        if not path.exists():
            continue
        raw = json.loads(path.read_text(encoding="utf-8"))
        broker_meta.append(
            {
                **_file_meta(path),
                "portfolio_id": raw.get("portfolio_id"),
                "updated_at": raw.get("updated_at"),
                "imports": len(raw.get("imports") or []),
                "lots": len(raw.get("lots") or []),
                "cash_positions": len(raw.get("cash_positions") or []),
                "statement_dates": sorted({str(row.get("statement_date")) for row in raw.get("imports") or [] if row.get("statement_date")}),
            }
        )
    market_data_path = ROOT / ".cache" / "reports" / "market_data.json"
    market_data = load_market_data(market_data_path) if market_data_path.exists() else {}
    price_dates: dict[str, str] = {}
    for ticker, series in (market_data.get("prices") or {}).items():
        if isinstance(series, list) and series:
            last = series[-1]
            if isinstance(last, dict):
                price_dates[str(ticker)] = str(last.get("date") or last.get("timestamp") or "")
        elif isinstance(series, dict):
            rows = series.get("rows") or series.get("prices") or []
            if rows and isinstance(rows[-1], dict):
                price_dates[str(ticker)] = str(rows[-1].get("date") or rows[-1].get("timestamp") or "")
    price_dates = {key: value for key, value in price_dates.items() if value}
    unique_price_dates = sorted(set(price_dates.values()))
    fx_evidence = market_data.get("fx_evidence") or {}

    broker_files = sorted((ROOT / ".cache" / "invest" / "brokers").glob("*.json"))
    cache_dirs = {
        "analyze": ROOT / ".cache" / "invest" / "analyze",
        "events": ROOT / ".cache" / "invest" / "events",
        "esef": ROOT / ".cache" / "invest" / "esef",
        "ai_cache": ROOT / ".cache" / "invest" / "ai",
        "research_reports": ROOT / ".cache" / "reports" / "research",
    }
    inventory = {}
    for name, directory in cache_dirs.items():
        if directory.exists():
            inventory[name] = _directory_inventory(directory, "**/*")
            inventory[name]["directory"] = str(directory.relative_to(ROOT))
    analysis_docs = []
    for path in sorted((ROOT / ".cache" / "invest" / "analyze").glob("*/analysis.json")):
        meta = _file_meta(path)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            doc = raw["results"][0] if isinstance(raw, dict) and isinstance(raw.get("results"), list) and raw["results"] else raw
            meta["ticker"] = doc.get("ticker")
            meta["mode"] = doc.get("mode")
            meta["as_of"] = doc.get("as_of")
        except Exception:  # pylint: disable=broad-except
            pass
        analysis_docs.append(meta)
    research_exports = []
    for path in sorted((ROOT / ".cache" / "reports" / "research").glob("*.json")):
        meta = _file_meta(path)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            doc = raw["results"][0] if isinstance(raw, dict) and isinstance(raw.get("results"), list) and raw["results"] else raw
            meta["ticker"] = doc.get("ticker")
            meta["mode"] = doc.get("mode")
            meta["as_of"] = doc.get("as_of")
        except Exception:  # pylint: disable=broad-except
            pass
        research_exports.append(meta)
    event_files = sorted((ROOT / ".cache" / "invest" / "events").glob("*"))
    event_meta = {
        "files": len([path for path in event_files if path.is_file()]),
        "bodies": len([path for path in event_files if path.suffix == ".body"]),
        "metadata_files": len([path for path in event_files if path.suffix == ".json"]),
        "registry_files": [str(path.relative_to(ROOT)) for path in event_files if path.is_file() and ("event" in path.name or "registry" in path.name)][:40],
    }
    if (ROOT / ".cache" / "invest" / "events" / "registry.json").exists():
        event_meta["registry_sha256"] = sha256_file(ROOT / ".cache" / "invest" / "events" / "registry.json")

    git_commit = _git("rev-parse", "HEAD")
    git_status_short = _git("status", "--short").splitlines()
    git_diff_hash = sha256_bytes(_git("diff").encode()) if _git("diff") else None
    config_files = [ROOT / "kilo.json", ROOT / "AGENTS.md", ROOT / "docs" / "milestones" / "m7.5.5.md"]
    config_fingerprint = {
        "files": {str(path.relative_to(ROOT)): sha256_file(path) for path in config_files if path.exists()},
        "application": tree_fingerprint(ROOT / "src" / "invest"),
        "prompts": tree_fingerprint(ROOT / "src" / "invest" / "company"),
    }
    model_config = {
        "default_model": "gpt-6.1-terra",
        "pricing_models": {
            name: {"input_usd_per_m": p.input_usd_per_m, "output_usd_per_m": p.output_usd_per_m, "cached_input_usd_per_m": p.cached_input_usd_per_m} for name, p in MODEL_PRICING.items()
        },
        "eur_per_usd": DEFAULT_EUR_PER_USD,
        "research_depth": "auto/standard (fixed per experiment action)",
        "application_budget_cap_eur": 5.0,
        "offline_default": True,
    }
    baseline = ledger_state(CANONICAL_LEDGER)
    nested = ledger_state(NESTED_RUN_LEDGER)
    snapshot_stats = {
        "portfolio_id": portfolio.get("portfolio_id"),
        "base_currency": portfolio.get("base_currency"),
        "lots": len(portfolio.get("lots") or []),
        "cash_positions": len(portfolio.get("cash_positions") or []),
        "pending_orders": len(portfolio.get("pending_orders") or []),
        "accounts": len(portfolio.get("accounts") or []),
        "imports": len(portfolio.get("imports") or []),
        "lookthrough_holdings": len(portfolio.get("lookthrough_holdings") or []),
        "active_import_issues": len(portfolio.get("import_issues") or []),
        "statement_dates": statement_dates,
        "oldest_import_utc": imported_timestamps[0] if imported_timestamps else None,
        "newest_import_utc": imported_timestamps[-1] if imported_timestamps else None,
        "broker_updated_at_max": max((str(meta.get("updated_at") or "") for meta in broker_meta), default=None),
    }
    manifest = {
        "schema": "m7_5_5_experiment_manifest_v1",
        "created_at_utc": datetime.now(UTC).isoformat(),
        "analytical_cutoff_utc": cutoff,
        "git": {
            "commit": git_commit,
            "working_tree_changed_file_count": len(git_status_short),
            "working_tree_diff_sha256": git_diff_hash,
            "untracked_files": [row[3:] for row in git_status_short if row.startswith("??")][:40],
        },
        "configuration_fingerprint": config_fingerprint,
        "application_model_configuration": model_config,
        "portfolio_snapshot": {
            "path": str(snapshot_path.relative_to(ROOT)),
            "sha256": snapshot_hash,
            "bytes": len(snapshot_bytes),
            "stats": snapshot_stats,
            "broker_files": broker_meta,
            "restricted_declarations": _file_meta(restricted_path) if restricted_path.exists() else None,
            "manual_demo_isolated": "manual-demo.json is not part of the consolidated default portfolio",
        },
        "dates": {
            "portfolio_statement_dates": statement_dates,
            "fx_observation_dates": {code: (row or {}).get("date") for code, row in fx_evidence.items() if isinstance(row, dict)},
            "price_observation_dates": {"unique_dates": unique_price_dates, "instrument_count": len(price_dates), "sample": dict(list(sorted(price_dates.items()))[:8])},
            "market_data_as_of": market_data.get("as_of"),
            "broker_position_age_days_at_cutoff": (
                round((datetime.fromisoformat(cutoff.replace("Z", "+00:00")) - datetime.fromisoformat(str(snapshot_stats["broker_updated_at_max"]).replace("Z", "+00:00"))).total_seconds() / 86400, 2)
                if snapshot_stats.get("broker_updated_at_max")
                else None
            ),
        },
        "source_freshness": {
            "market_data_file": _file_meta(market_data_path) if market_data_path.exists() else None,
            "registry_source": market_data.get("source"),
            "broker_files_latest_updated_at": snapshot_stats.get("broker_updated_at_max"),
            "price_series_dates": unique_price_dates[-8:],
        },
        "cache_inventory": inventory,
        "company_analysis_versions": {
            "statements_only_cache_documents": analysis_docs,
            "research_export_documents": research_exports,
        },
        "event_registry_versions": event_meta,
        "scenario_versions": {
            "stress_scenarios_module": tree_fingerprint(ROOT / "src" / "invest" / "portfolio", suffixes=("stress.py", "scenarios.py")),
            "events_module": tree_fingerprint(ROOT / "src" / "invest" / "analysis", suffixes=("event_*.py",)),
        },
        "budget": {
            "additional_application_ai_cap_eur": 5.0,
            "baseline_ledger": baseline,
            "nested_run_ledger": nested,
            "policy": "Additional spend is measured against baseline_ledger.total_cost_eur_all_history; local-cache calls cost €0 and are reported separately. Cumulative ceilings: C €1, D €2, E €3, F €5 hard cap. No private portfolio data to external models.",
        },
        "denominator_definitions": {
            "broker_accounting_nav": "Broker/accounting total NAV from consolidated broker exports (cash and positions at broker accounting prices; no new prices substituted).",
            "market_revalued_nav": "Independently market-revalued NAV using current market_data prices/FX available at cutoff; frozen separately to distinguish from broker-accounting NAV.",
            "investable_nav": "Market value of accessible non-cash securities (operating companies + asset-class instruments); excludes cash and restricted/unresolved capital.",
            "restricted_capital": "Restricted/locked/nontradable positions and non-deployable cash (reserved/locked/unsettled), plus restricted declarations.",
            "unresolved_capital": "Holdings with unresolved issuer identity/classification excluded from accessible/investable NAV.",
            "research_eligible_nav": "Operating-company equity/ADR/REIT NAV eligible for fundamental company research; excludes funds/ETFs/ETCs, crypto, bonds, gold and cash.",
            "funds_and_other_asset_classes": "Asset-class-analysis-eligible NAV for funds/ETFs/ETCs/crypto/bonds/gold; not counted as missing company research.",
            "available_cash": "Deployable cash: settled minus reserved minus locked (base currency).",
            "lookthrough_vs_direct": "Direct holdings are consolidated broker lots; look-through fund holdings are kept separate and never double counted in total NAV.",
        },
        "previous_reports": _old_reports(),
        "immutability": "This manifest and inputs/portfolio_snapshot.json are frozen before incremental research; later checkpoints go to separate files and an append-only experiment log.",
        "privacy": "Private local artifacts only; no balances, issuers, account identifiers or holdings are committed. Committed audit files contain aggregate counts, percentages and generic issue categories.",
    }
    raw = (json.dumps(manifest, indent=2, sort_keys=True, default=str) + "\n").encode("utf-8")
    manifest_sha = sha256_bytes(raw)
    if MANIFEST_PATH.exists():
        existing = MANIFEST_PATH.read_bytes()
        if existing != raw:
            # Re-running manifest is allowed only in an explicit fresh private directory; refuse silent overwrite.
            if os.environ.get("M7_5_5_ALLOW_MANIFEST_REWRITE") != "1":
                raise SystemExit(f"refusing to overwrite immutable manifest {MANIFEST_PATH}; set M7_5_5_ALLOW_MANIFEST_REWRITE=1 only for an intentional reset")
    MANIFEST_PATH.write_bytes(raw)
    MANIFEST_HASH_PATH.write_text(f"{manifest_sha}  manifest.json\n", encoding="utf-8")
    return {"manifest": str(MANIFEST_PATH), "sha256": manifest_sha, "snapshot_sha256": snapshot_hash, "cutoff": cutoff, "portfolio_stats": snapshot_stats, "baseline_ledger": baseline}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cutoff", default="2026-12-26T19:20:00Z", help="Single analytical cutoff (ISO-8601 UTC) for the whole experiment")
    args = parser.parse_args()
    result = build_manifest(args.cutoff)
    print(json.dumps(result, indent=2)[:4000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
