# pylint: disable=too-many-lines
"""Command-line entry points for offline cases, coverage, identity and replay."""

import argparse
import contextlib
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import webbrowser
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import quote

from . import progress
from .ai.cli import add_ai_parser, handle_ai
from .analysis.orchestrator import analyze_ticker
from .analysis.reporting import render_analysis_markdown, render_comparison_table, shared_factor_reuse_summary
from .artifacts import iso_utc
from .artifacts import parse_iso as parse_statements_iso
from .brokers.cli import add_brokers_parser, handle_brokers, resolve_portfolio_path
from .brokers.consolidate import ConsolidationError, consolidate_paths
from .brokers.fx_acquire import acquire_rates, to_portfolio_payload
from .brokers.manual_assets import add_asset, load_manual, remove_asset, save_manual
from .brokers.nav_bridge import build_nav_bridge, render_nav_bridge_text
from .brokers.storage import PrivateBrokerStore
from .cases.conditions_case import (
    DEFAULT_CONDITIONS_AS_OF,
    build_conditions_case_report,
    replay_conditions_case_report,
)
from .cases.data_case import (
    DEFAULT_REPORT_AS_OF,
    build_data_case_report,
    replay_data_case_report,
)
from .cases.data_case import parse_iso as parse_data_case_iso
from .cases.dependencies_case import (
    DEFAULT_DEPENDENCIES_AS_OF,
    build_dependencies_case_report,
    replay_dependencies_case_report,
)
from .cases.dependencies_research_case import (
    DEFAULT_M5_1_AS_OF,
    build_dependencies_research_report,
    replay_dependencies_research_report,
)
from .cases.offline_case import parse_iso as parse_case_iso
from .cases.offline_case import (
    replay_report,
    run_offline_case,
)
from .cases.offline_fixture import DEFAULT_AS_OF
from .cases.statements_case import (
    DEFAULT_STATEMENTS_AS_OF,
    build_statements_case_report,
    replay_statements_case_report,
)
from .cases.stock_valuation import run_stock_valuation_report
from .cases.valuation_report import DEFAULT_VALUATION_AS_OF, build_valuation_report, replay_valuation_report
from .company.ai import OpenAIClient
from .company.analysis import DEFAULT_COMPANY_AS_OF, build_company_case_report, replay_company_case_report
from .config import env, fixtures_dir, load_dotenv, sec_user_agent
from .data.coverage import build_coverage_snapshot, load_coverage_snapshot
from .data.evidence import EvidenceCache
from .data.http import CachedHttpClient
from .data.provider_status import build_provider_status_report
from .dependencies.model import DiscoveryConfig
from .errors import EvidenceError, InvestError, ProviderError, ValidationError
from .formatting import format_ratio_percent
from .market.identity import IdentityRegistry
from .portfolio.accounting import compute_portfolio, load_analysis_results, load_portfolio, merge_fx_rates, merge_import, new_portfolio, save_portfolio
from .portfolio.factors import economic_factor_exposure_analysis
from .portfolio.importers import parse_statement
from .portfolio.lookthrough import export_lookthrough
from .portfolio.reporting import render_portfolio_view
from .portfolio.risk_market import inject_market_fx, load_market_data, market_risk_correlation_analysis, performance_analysis
from .portfolio.risk_reporting import build_full_risk_report, render_risk_markdown, visualizations_svg, write_risk_excel
from .portfolio.stress import liquidity_analysis, load_stress_config, stress_test
from .reporting.markdown_html import render_markdown_html
from .reporting.research_html import render_analysis_html
from .reporting.render import (
    render_company_case_text,
    render_conditions_text,
    render_coverage_text,
    render_data_case_text,
    render_dependencies_mermaid,
    render_dependencies_research_mermaid,
    render_dependencies_research_text,
    render_dependencies_text,
    render_identity_text,
    render_provider_status_text,
    render_statements_text,
    render_stock_valuation_text,
    render_text,
    render_valuation_report_text,
    render_valuation_templates_text,
    report_to_json,
)
from .valuation.library import build_template_registry
from .valuation.workbook import export_valuation_workbook


def _top_stages(call_records: list) -> list:
    """Aggregate AI call cost by stage (or role) for the most expensive stages."""
    totals: dict[str, float] = {}
    for record in call_records:
        key = record.get("stage") or record.get("role") or "(unknown)"
        totals[key] = totals.get(key, 0.0) + float(record.get("cost_eur", 0.0) or 0.0)
    ranked = sorted(totals.items(), key=lambda item: item[1], reverse=True)
    return [{"stage": key, "cost_eur": round(cost, 6)} for key, cost in ranked[:5]]


def _default_cache_dir() -> str:
    """Repo-relative CLI cache dir, overridable via ``INVEST_CACHE_DIR`` (used to isolate parallel test workers)."""
    return os.environ.get("INVEST_CACHE_DIR") or ".cache/invest"


DEFAULT_REPORT_DIR = ".cache/reports/research"


def _default_report_dir() -> str:
    """Default directory for persisted CLI research reports, overridable via ``INVEST_REPORT_DIR``."""
    return os.environ.get("INVEST_REPORT_DIR") or DEFAULT_REPORT_DIR


def _report_base_name(tickers: list[str]) -> str:
    parts = []
    for ticker in tickers:
        cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", ticker.strip().lower()).strip("._-")
        if cleaned:
            parts.append(cleaned)
    return "_".join(parts) or "analysis"


def _analyze_report_paths(args, tickers: list[str]) -> dict[str, Path]:
    """Resolve Markdown, HTML and JSON destination paths for an ``invest analyze`` run."""
    base_dir = Path(getattr(args, "report_dir", None) or _default_report_dir())
    base = _report_base_name(tickers)
    report_arg = getattr(args, "report", None)
    html_arg = getattr(args, "html", None)
    output_arg = getattr(args, "output", None)
    markdown_path = Path(report_arg) if report_arg else base_dir / f"{base}.md"
    if html_arg:
        html_path = Path(html_arg)
    elif report_arg and markdown_path.suffix.lower() in {".md", ".markdown"}:
        html_path = markdown_path.with_suffix(".html")
    else:
        html_path = base_dir / f"{base}.html"
    json_path = Path(output_arg) if output_arg else base_dir / f"{base}.json"
    return {"markdown": markdown_path, "html": html_path, "json": json_path}


def _write_analyze_reports(args, tickers: list[str], report: dict, markdown: str, errors: list[dict]) -> dict[str, Path]:
    """Persist JSON, Markdown and HTML report outputs and return their paths."""
    paths = _analyze_report_paths(args, tickers)
    resolved = {key: path.resolve() for key, path in paths.items()}
    if len(set(resolved.values())) != len(resolved):
        raise ValueError("report output paths must be distinct: " + ", ".join(f"{key}={path}" for key, path in resolved.items()))
    markdown_payload = markdown + "\n## Run errors\n" + (json.dumps(errors, indent=2) if errors else "None") + "\n"
    title = f"Investment research report — {', '.join(tickers)}"
    # Persist the authoritative structured result independently before any
    # presentation output or destination directory creation for those formats.
    paths["json"].parent.mkdir(parents=True, exist_ok=True)
    paths["json"].write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    paths["markdown"].parent.mkdir(parents=True, exist_ok=True)
    paths["markdown"].write_text(markdown_payload, encoding="utf-8")
    if report.get("results"):
        html_payload = render_analysis_html(report, title=title, errors=errors)
    else:
        html_payload = render_markdown_html(markdown_payload, title=title)
    paths["html"].parent.mkdir(parents=True, exist_ok=True)
    paths["html"].write_text(html_payload, encoding="utf-8")
    return paths


def _wsl_distro_name() -> str | None:
    """Return the WSL distribution name when running under Windows Subsystem for Linux."""
    name = os.environ.get("WSL_DISTRO_NAME")
    if name:
        return name.strip()
    try:
        version = Path("/proc/version").read_text(encoding="utf-8")
    except OSError:
        return None
    if "microsoft" in version.casefold():
        return os.environ.get("WSL_DISTRO_NAME") or None
    return None


def _report_path_uri(path: Path) -> str:
    """Return a browser-openable file URI; use a Windows-accessible WSL URI under WSL."""
    resolved = path.resolve()
    uri = resolved.as_uri()
    distro = _wsl_distro_name()
    if distro and uri.startswith("file:///"):
        return f"file://wsl.localhost/{quote(distro, safe='')}/{uri[len('file:///'):]}"
    return uri


def _windows_wsl_path(path: Path, distro: str) -> str:
    """Convert a WSL path to its Windows UNC path."""
    relative = path.resolve().as_posix().lstrip("/").replace("/", "\\")
    return f"\\\\wsl.localhost\\{distro}\\{relative}"


def _print_report_output_paths(outputs: list[tuple[str, Path]]) -> None:
    lines = ["Report files generated:"]
    for label, path in outputs:
        lines.append(f"- {label}: {_report_path_uri(path)}")
    print("\n".join(lines))


def _print_report_links(paths: dict[str, Path]) -> None:
    labels = (("Markdown", "markdown"), ("HTML", "html"), ("JSON", "json"), ("Excel", "xlsx"))
    _print_report_output_paths([(label, paths[key]) for label, key in labels if key in paths])


def _json_text(payload: object) -> str:
    return json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=True) + "\n"


def _write_output(payload: str, output: str | None) -> None:
    if output is None:
        sys.stdout.write(payload)
        return
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(payload, encoding="utf-8")
    sys.stderr.write(f"wrote {path}\n")


def _render_offline_report(report: dict, output_format: str) -> str:
    if output_format == "json":
        return report_to_json(report)
    return render_text(report)


SECURITY_COMMANDS = ("security-assessment", "opportunities-existing", "optimize", "rebalance", "actions", "decision-report")


def _add_security_options(sub: argparse.ArgumentParser, *, analyze: bool = False) -> None:
    """Options shared by the 7.3/7.4 portfolio decision commands."""
    sub.add_argument("--latest", action="store_true", default=True, help="Use the latest synchronized consolidated portfolio (default)")
    sub.add_argument("--portfolio", default=None, help="Computed portfolio overview JSON (omit to consolidate the latest synchronized brokers)")
    sub.add_argument("--portfolio-id", default="default", help="Broker portfolio id to consolidate with --latest (default: default)")
    sub.add_argument("--brokers", default="ibkr,etoro", help="Comma-separated brokers to consolidate (default ibkr,etoro)")
    sub.add_argument("--base-currency", default="EUR", help="Base reporting currency for consolidation (default EUR)")
    sub.add_argument("--as-of", default=None, help="Point-in-time cutoff (YYYY-MM-DD)")
    sub.add_argument("--analysis-results", nargs="*", default=None, help="Compatibility flag (analyses are discovered from --analyses-dir)")
    sub.add_argument("--analyses-dir", default=".cache/reports/research", help="Directory of exported company analyses (default .cache/reports/research)")
    sub.add_argument("--market-data", default=None, help="Optional JSON market price/benchmark/FX/risk-free history file for security covariance")
    sub.add_argument("--cache-dir", default=None, help="Company-analysis cache root (default .cache/invest/analyze)")
    sub.add_argument("--config", default=None, help="Optional JSON constraint configuration (limits, turnover, cash floors)")
    sub.add_argument("--offline", dest="portfolio_offline", action="store_true", default=False, help="Use only cached analyses and no network (default: online)")
    sub.add_argument("--allow-network", dest="portfolio_offline", action="store_false", help="Allow network acquisition of missing company analyses (default; kept for compatibility)")
    sub.add_argument("--cached-only", action="store_true", default=False, help="Alias for --offline: cached-only execution")
    sub.add_argument("--no-ai", dest="portfolio_ai", action="store_false", default=True, help="Disable paid AI research/review (AI is enabled by default within --budget)")
    sub.add_argument("--budget", "--budget-eur", dest="budget_eur", type=float, default=3.0, help="Overall live research/AI budget cap in EUR (default 3.0; 0 disables paid AI)")
    sub.add_argument("--research-budget-eur", type=float, default=None, help="Optional separate cap for automatic portfolio research in EUR")
    sub.add_argument("--research-depth", choices=("auto", "cached", "quick", "standard", "deep"), default="standard", help="Research depth (auto/cached/quick/standard/deep)")
    sub.add_argument("--refresh-tickers", default=None, help="Comma-separated tickers/issuers to selectively refresh while preserving other caches")
    sub.add_argument("--contributions", type=float, default=0.0, help="Additional contribution to invest (base currency)")
    sub.add_argument("--withdrawals", type=float, default=0.0, help="Required withdrawal (base currency)")
    sub.add_argument("--contributions-only", action="store_true", help="Invest contributions only; no sales (rebalance)")
    sub.add_argument("--no-sales", action="store_true", help="Do not propose any sale (rebalance)")
    sub.add_argument("--high-confidence-only", action="store_true", help="Implement only high-confidence changes (rebalance)")
    sub.add_argument("--what-if", action="store_true", help="Simulate without implying execution (rebalance)")
    sub.add_argument("--profile", default=None, help="Risk-profile override JSON path")
    sub.add_argument("--preset", choices=("capital_preservation", "balanced", "growth", "aggressive_growth"), default=None, help="Risk-profile preset override")
    sub.add_argument("--jurisdiction", default="LU", help="Tax jurisdiction for lot/cost modelling (default LU)")
    sub.add_argument("--inflation", type=float, default=0.02, help="Assumed annual inflation for real returns (default 0.02)")
    sub.add_argument("--review-decisions", default=None, help="Dated analyst-review decisions JSON (portfolio.review-decisions)")
    sub.add_argument(
        "--mode",
        choices=(
            "security_selection_within_sleeve",
            "implement_strategic_allocation",
            "full_multiasset_rebalance",
            "strategic_soft_preference",
            "user_specified_target",
        ),
        default=None,
        help="Strategic allocation mode (default: within existing equity sleeve)",
    )
    sub.add_argument("--strategic-allocation", default=None, help="Path to a 7.2 strategic-allocation JSON (consumed read-only for the equity sleeve target/band)")
    sub.add_argument("--user-target", default=None, help="Path to a user-specified target allocation JSON (for user_specified_target mode)")
    sub.add_argument("--stress-correlation", type=float, default=None, help="Raise all positive correlations to at least this floor (crisis stress)")
    sub.add_argument("--out-dir", default=".cache/rebuild/portfolio", help="Private report directory (default .cache/rebuild/portfolio)")
    if analyze:
        sub.add_argument("--format", dest="portfolio_format", choices=("text", "json", "markdown", "xlsx", "html"), default="text", help="Output/report format")
        sub.add_argument("--report", default=None, help="Optional explicit path for the private integrated report (format follows the suffix, then --format)")
        sub.add_argument("--html", default=None, help="Optional explicit path for the interactive HTML report (default: <report-dir> sibling or --out-dir)")
        sub.add_argument("--plan-only", "--estimate-only", dest="estimate_only", action="store_true", default=False, help="Produce the research plan/estimates without executing new research or AI")
        sub.add_argument("--scenario", action="append", default=None, help="Stress scenario name (repeatable; defaults to the integrated scenario set)")
        sub.add_argument("--risk-config", default=None, help="Optional risk/stress configuration JSON")
        sub.add_argument("--refresh-missing", action="store_true", default=False, help="Refresh only missing/stale/incompatible research caches")
        sub.add_argument("--refresh-all", dest="refresh_all", action="store_true", default=False, help="Refresh all research caches (subject to budget/offline)")
        sub.add_argument("--state-path", default=None, help="Private research resume-state path (default under --out-dir)")
    else:
        sub.add_argument("--format", dest="portfolio_format", choices=("text", "json", "markdown"), default="text")
    sub.add_argument("--output", default=None, help="Optional output file for the chosen format")
    sub.add_argument("--output-format", dest="security_format", choices=("text", "json", "markdown", "xlsx"), default="text", help="Console output format")


def add_briefing_parser(subparsers) -> None:
    """Register the Milestone 7.6 daily investment briefing command."""
    briefing = subparsers.add_parser(
        "briefing",
        help="Daily investment briefing: incremental, prioritized, evidence-grounded portfolio monitoring (7.6)",
    )
    briefing.add_argument("--offline", action="store_true", default=False, help="No network and no AI; use recorded evidence only")
    briefing.add_argument("--refresh", action="store_true", default=False, help="Permit bounded refresh of stale portfolio/macro/essential data (ignored with --offline)")
    briefing.add_argument("--since", default=None, help="Comparison window: yesterday, 7d, session, week or ISO date/timestamp (default: previous authoritative briefing)")
    briefing.add_argument("--as-of", default=None, help="Analytical cutoff ISO date/timestamp (default: now at run time)")
    briefing.add_argument("--session", choices=("morning", "pre-us", "close", "intraday", "auto"), default="auto", help="Session label (default: inferred from the market calendar)")
    briefing.add_argument("--timezone", default=None, help="Investor timezone (default Europe/Luxembourg or INVEST_TIMEZONE)")
    briefing.add_argument("--ticker", action="append", default=None, help="Additional monitored ticker (repeatable or comma-separated; ad-hoc, does not edit the watchlist)")
    briefing.add_argument("--watchlist", action="store_true", default=False, help="Include the persistent private watchlist")
    briefing.add_argument("--watchlist-file", default=None, help="Watchlist JSON path (default .cache/reports/briefing/watchlist.json)")
    briefing.add_argument("--research-depth", choices=("quick", "standard", "deep", "cached"), default="quick", help="Economical execution depth (default quick)")
    briefing.add_argument("--budget", "--budget-eur", dest="budget_eur", type=float, default=0.0, help="Optional AI cap in EUR (reserved; deterministic briefing makes no paid AI calls; max 1.00)")
    briefing.add_argument("--plan-only", action="store_true", default=False, help="Preview proposed research and costs without acquisition, AI or baseline update")
    briefing.add_argument("--dry-run", action="store_true", default=False, help="Compute a preview without advancing the authoritative briefing baseline")
    briefing.add_argument("--changes-only", action="store_true", default=False, help="Show only new/revised material developments")
    briefing.add_argument("--portfolio", default=None, help="Portfolio overview/raw canonical JSON (omit to use the latest stored broker/consolidated snapshot)")
    briefing.add_argument("--portfolio-id", default="default", help="Broker portfolio id (default default)")
    briefing.add_argument("--base-currency", default="EUR", help="Portfolio/base presentation currency (default EUR)")
    briefing.add_argument("--brokers", default="ibkr,etoro", help="Saved broker snapshots to consolidate (comma-separated)")
    briefing.add_argument("--market-data", default=None, help="Recorded market data/FX JSON (default .cache/reports/market_data.json if present)")
    briefing.add_argument("--conditions-file", default=None, help="Cached conditions JSON (default newest .cache/reports/portfolio/*/conditions.json)")
    briefing.add_argument("--events-file", default=None, help="Event registry JSON (default .cache/invest/events/events.json)")
    briefing.add_argument("--thesis-file", default=".cache/redflags/thesis.json", help="Thesis store JSON (default .cache/redflags/thesis.json if present)")
    briefing.add_argument("--analyses-dir", default=".cache/reports/research", help="Cached company research directory")
    briefing.add_argument("--cache-dir", default=".cache/invest/analyze", help="Company analysis cache root")
    briefing.add_argument("--restricted-assets", default=None, help="Restricted/frozen asset declarations JSON")
    briefing.add_argument("--state-dir", default=".cache/reports/briefing", help="Private briefing state/report directory (default .cache/reports/briefing)")
    briefing.add_argument("--out-dir", default=None, help="Report output directory (default --state-dir)")
    briefing.add_argument("--no-save", action="store_true", default=False, help="Do not write private report files or advance state")
    briefing.add_argument("--format", choices=("text", "markdown", "json"), default="text", dest="output_format", help="Console output format (default text)")
    briefing.add_argument("--output", default=None, help="Write chosen output format to a file instead of stdout")
    briefing.add_argument("--no-open", action="store_true", default=False, help="Do not open the interactive HTML briefing in the browser")


def build_parser() -> argparse.ArgumentParser:  # pylint: disable=too-many-statements
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        prog="invest",
        description="Offline-first global investment research engine",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    offline = subparsers.add_parser(
        "offline-case",
        help="Run the milestone 0 offline fixture case",
    )
    offline.add_argument(
        "--as-of",
        default=DEFAULT_AS_OF.isoformat().replace("+00:00", "Z"),
        help="Point-in-time cutoff in ISO-8601 UTC, for example 2026-05-01T00:00:00Z",
    )
    offline.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        dest="output_format",
    )
    offline.add_argument("--output", default=None, help="Write the report to a file")
    offline.add_argument(
        "--cache-dir",
        default=_default_cache_dir(),
        help="Directory for the dated evidence cache",
    )
    offline.add_argument(
        "--recovery-aurora",
        type=float,
        default=None,
        help="Override Aurora's customer recovery assumption (0 to 1)",
    )
    offline.add_argument(
        "--recovery-borealis",
        type=float,
        default=None,
        help="Override Borealis's customer recovery assumption (0 to 1)",
    )

    coverage = subparsers.add_parser(
        "coverage",
        help="Show the pilot market-by-field coverage scorecard",
    )
    coverage.add_argument("--live", action="store_true", help="Probe providers live")
    coverage.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        dest="output_format",
    )
    coverage.add_argument("--output", default=None, help="Write output to a file")
    coverage.add_argument(
        "--save-snapshot",
        default=None,
        help="Write the coverage snapshot JSON to a file",
    )
    coverage.add_argument(
        "--cache-dir",
        default=_default_cache_dir(),
        help="Directory for cached live HTTP snapshots",
    )

    identity = subparsers.add_parser(
        "identity",
        help="Resolve an issuer, security and listing from the verified registry",
    )
    identity.add_argument("--isin", default=None, help="Security ISIN")
    identity.add_argument("--ticker", default=None, help="Ticker symbol")
    identity.add_argument("--mic", default=None, help="Market identifier code for ticker resolution")
    identity.add_argument(
        "--as-of",
        default="2026-12-22",
        help="Resolution date in YYYY-MM-DD",
    )
    identity.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        dest="output_format",
    )
    identity.add_argument("--output", default=None, help="Write output to a file")

    data_case = subparsers.add_parser(
        "data-case",
        help="Run the milestone 1 data and identity report",
    )
    data_case.add_argument(
        "--as-of",
        default=DEFAULT_REPORT_AS_OF.isoformat().replace("+00:00", "Z"),
        help="Point-in-time cutoff in ISO-8601 UTC",
    )
    data_case.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        dest="output_format",
    )
    data_case.add_argument("--output", default=None, help="Write the report to a file")

    statements_case = subparsers.add_parser(
        "statements-case",
        help="Run the global statements and cash-flow model report",
    )
    statements_case.add_argument(
        "--as-of",
        default=DEFAULT_STATEMENTS_AS_OF.isoformat().replace("+00:00", "Z"),
        help="Point-in-time cutoff in ISO-8601 UTC",
    )
    statements_case.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        dest="output_format",
    )
    statements_case.add_argument("--output", default=None, help="Write the report to a file")

    conditions_case = subparsers.add_parser(
        "conditions-case",
        help="Run the shared macro, volatility, event-duration and sector conditions report",
    )
    conditions_case.add_argument(
        "--as-of",
        default=DEFAULT_CONDITIONS_AS_OF.isoformat().replace("+00:00", "Z"),
        help="Point-in-time cutoff in ISO-8601 UTC",
    )
    conditions_case.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        dest="output_format",
    )
    conditions_case.add_argument("--output", default=None, help="Write the report to a file")

    company_case = subparsers.add_parser(
        "company-case",
        help="Evidence-based company intelligence report",
    )
    company_case.add_argument("--companies", default="ferrari,salesforce")
    company_case.add_argument("--as-of", default=DEFAULT_COMPANY_AS_OF.isoformat().replace("+00:00", "Z"))
    company_case.add_argument("--format", choices=("text", "json"), default="text", dest="output_format")
    company_case.add_argument("--output", default=None)
    company_case.add_argument("--live-ai", action="store_true")
    drivers_case = subparsers.add_parser(
        "drivers-case",
        help="Inspect economic dependency graphs, shared factors, shocks and recursive-discovery validation",
    )
    drivers_case.add_argument("--company", default="ferrari,salesforce", help="Comma-separated company ids to inspect")
    drivers_case.add_argument("--format", dest="drivers_format", choices=("text", "json", "mermaid"), default="text")
    drivers_case.add_argument("--shock", action="append", default=None, help="Factor shock FACTOR_ID=SPEC, e.g. brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly=+10")
    drivers_case.add_argument("--shock-duration", type=int, default=1, help="Duration in periods for CLI shocks")
    drivers_case.add_argument("--live-ai", action="store_true")
    drivers_case.add_argument("--save-ai-snapshot", default=None)
    drivers_case.add_argument("--model", default="gpt-6.1-terra")
    drivers_case.add_argument("--ai-budget-eur", type=float, default=0.5)
    drivers_case.add_argument("--max-depth", type=int, default=2)
    drivers_case.add_argument("--max-nodes", type=int, default=8)
    drivers_case.add_argument("--max-calls", type=int, default=2)
    drivers_case.add_argument("--as-of", default=None)
    drivers_case.add_argument("--output", default=None)
    drivers_research = subparsers.add_parser(
        "drivers-research",
        help="Milestone 5.1 real-evidence quantitative dependency research reports, scenarios and safeguards",
    )
    drivers_research.add_argument("--company", default="xom,dal,tsmc,ferrari,salesforce", help="Comma-separated company ids to report")
    drivers_research.add_argument("--format", dest="research_format", choices=("text", "json", "mermaid"), default="text")
    drivers_research.add_argument("--live-ai", action="store_true")
    drivers_research.add_argument("--save-ai-snapshot", default=None)
    drivers_research.add_argument("--save-evidence", default=None)
    drivers_research.add_argument("--model", default="gpt-6.1-terra")
    drivers_research.add_argument("--budget-eur", type=float, default=3.0)
    drivers_research.add_argument("--as-of", default=None)
    drivers_research.add_argument("--output", default=None)
    valuation_case = subparsers.add_parser(
        "valuation-case",
        help="Milestone 6 independent valuation cases, cost of capital, scenarios, sensitivity and external cross-checks",
    )
    valuation_case.add_argument("--company", default=None, help="Optional comma-separated company ids to display")
    valuation_case.add_argument("--format", dest="valuation_format", choices=("text", "json"), default="text")
    valuation_case.add_argument("--xlsx", default=None, help="Optional Excel workbook output path")
    valuation_case.add_argument("--as-of", default=None)
    valuation_case.add_argument("--output", default=None)
    portfolio_parser = subparsers.add_parser("portfolio", help="Read-only portfolio inventory, accounting, validation and exposure views")
    portfolio_sub = portfolio_parser.add_subparsers(dest="portfolio_command", required=True)
    p_import = portfolio_sub.add_parser("import", help="Import a broker/generic/manual statement into a canonical portfolio")
    p_import.add_argument("--broker", required=True, choices=("ibkr", "etoro", "generic", "manual"))
    p_import.add_argument("--file", required=True, help="Statement/CSV/XLSX? file (CSV/JSON supported)")
    p_import.add_argument("--portfolio", required=True, help="Canonical portfolio JSON path (created or updated)")
    p_import.add_argument("--base-currency", default="EUR")
    p_import.add_argument("--portfolio-id", default="default")
    p_import.add_argument("--account", default=None, help="Optional account id override")
    p_import.add_argument("--fx-rates", default=None, help="Optional JSON FX rates file (base currency per unit of foreign currency)")
    p_import.add_argument("--as-of", default=None)
    p_import.add_argument("--statement-date", default=None, help="Optional statement/snapshot date override (YYYY-MM-DD)")
    p_import.add_argument("--format", dest="portfolio_format", choices=("text", "json"), default="text")
    p_import.add_argument("--output", default=None)
    for pname, help_text in (
        ("validate", "Validate accounting, claims and broker reconciliation"),
        ("overview", "Consolidated portfolio overview"),
        ("accounts", "Account breakdown"),
        ("asset-classes", "Asset-class breakdown"),
        ("currencies", "Currency exposure"),
        ("exposures", "Sector and geographical exposure"),
        ("issuers", "Issuer concentration"),
        ("data-quality", "Data quality, missing information and provenance"),
    ):
        sub = portfolio_sub.add_parser(pname, help=help_text)
        sub.add_argument("--portfolio", default=None, help="Portfolio JSON path (omit with --latest)")
        sub.add_argument("--latest", action="store_true", help="Use the consolidated view of all synced broker portfolios")
        sub.add_argument("--portfolio-id", default="default", help="Broker portfolio id to consolidate with --latest (default: default)")
        sub.add_argument("--as-of", default=None)
        sub.add_argument("--analysis-results", nargs="*", default=None, help="Optional existing company analysis JSON file(s)/directory for enrichment only")
        sub.add_argument("--market-data", default=None, help="Optional JSON FX/price file injected before computing totals")
        sub.add_argument("--fx-rates", default=None, help="Optional JSON FX rates file (base currency per unit of foreign currency)")
        sub.add_argument("--tolerance", type=float, default=1.0, help="Broker reconciliation tolerance in base currency")
        sub.add_argument("--format", dest="portfolio_format", choices=("text", "json"), default="text")
        sub.add_argument("--output", default=None)
    for pname, help_text in (
        ("risk", "Portfolio risk metrics, drawdown, VaR/CVaR and benchmark-relative risk"),
        ("correlations", "Correlation, stress correlation, stabilized covariance and risk contributions"),
        ("stress", "Historical/hypothetical/custom stress scenarios with methodology reconciliation"),
        ("factors", "Look-through economic factor exposure using the shared dependency graph"),
        ("liquidity", "Liquidity horizons, forced-sale exposure and survivability under stress"),
        ("performance", "Historical portfolio performance (TWR, XIRR, FX, benchmark, gains and flows)"),
        ("risk-report", "Consolidated risk report with JSON, Markdown, Excel and SVG visualizations"),
        ("readiness", "Allocation-readiness audit with structured condition codes and NAV coverage"),
        ("nav-bridge", "NAV reconciliation bridge: broker-accounted vs independent market revaluation"),
        ("lookthrough", "Fund look-through, combined issuer exposure and company-research coverage"),
        ("policy", "Investor profile policy (horizon, objectives, risk, liquidity, leverage) with presets"),
        ("assumptions", "Capital market assumptions per asset class and horizon (scenarios, uncertainty, provenance)"),
        ("strategic-allocation", "Strategic asset allocation across methodologies with capital and risk contribution"),
        ("tactical-allocation", "Tactical overrides, dynamic cash reserves and sector/geographic positioning"),
        ("allocation-compare", "Compare allocation methodologies side by side"),
        ("allocation-stress", "Stress and robustness of a proposed allocation"),
        ("allocation-report", "Consolidated strategic+tactical allocation report"),
    ):
        sub = portfolio_sub.add_parser(pname, help=help_text)
        sub.add_argument("--portfolio", default=None, help="Portfolio JSON path (omit with --latest)")
        sub.add_argument("--latest", action="store_true", help="Use the consolidated view of all synced broker portfolios")
        sub.add_argument("--portfolio-id", default="default", help="Broker portfolio id to consolidate with --latest (default: default)")
        sub.add_argument("--as-of", default=None)
        sub.add_argument("--analysis-results", nargs="*", default=None, help="Company analysis JSON file(s)/directory for research reuse and validated fundamental sensitivities")
        sub.add_argument("--market-data", default=None, help="JSON market price/benchmark/FX/risk-free history file")
        sub.add_argument("--fx-rates", default=None, help="Optional JSON FX rates file (base currency per unit of foreign currency)")
        sub.add_argument("--config", default=None, help="Optional JSON risk/stress configuration file")
        sub.add_argument("--scenario", action="append", default=None, help="Stress scenario name/alias (repeatable or comma-separated)")
        sub.add_argument("--window", type=int, default=None, help="Observation window in periods")
        sub.add_argument("--confidence", type=float, default=None, help="VaR/CVaR confidence level (e.g. 0.95)")
        sub.add_argument("--rolling-window", type=int, default=None)
        sub.add_argument("--frequency", choices=("monthly", "daily"), default=None, help="Risk calculation observation frequency where daily data permits")
        sub.add_argument("--min-tail-observations", type=int, default=None)
        sub.add_argument("--format", dest="portfolio_format", choices=("text", "json"), default="text")
        sub.add_argument("--output", default=None)
        sub.add_argument("--report", default=None, help="Markdown report output (risk-report)")
        sub.add_argument("--xlsx", default=None, help="Excel workbook output (risk-report)")
        sub.add_argument("--visualizations-dir", default=None, help="Directory for SVG visualizations (risk-report)")
        sub.add_argument("--fx-provider", choices=("yahoo", "eodhd"), default=None, help="Primary FX source for nav-bridge auto market data (default yahoo; the other provider cross-checks)")
        sub.add_argument("--restricted-assets", default=None, help="Path to a restricted/frozen asset declarations JSON (default .cache/invest/brokers/restricted-assets-<portfolio>.json)")
        # Allocation-specific options (7.2); ignored by non-allocation commands.
        sub.add_argument("--profile", default=None, help="Investor profile JSON path (7.2 allocation commands)")
        sub.add_argument("--preset", choices=("capital_preservation", "balanced", "growth", "aggressive_growth"), default=None, help="Investor profile preset (7.2)")
        sub.add_argument("--cmas", default=None, help="Capital market assumptions JSON path (7.2); defaults to anchored assumptions")
        sub.add_argument("--cmas-source", choices=("auto", "default"), default="auto", help="CMA source: auto (live FRED-observed anchors) or default (static, labelled)")
        sub.add_argument(
            "--covariance",
            choices=("static", "empirical", "shrinkage", "stress", "forward"),
            default="empirical",
            help="Covariance source for allocation (empirical/shrinkage/stress/forward from benchmark returns; static = predefined fallback)",
        )
        sub.add_argument("--horizon-years", type=int, default=None, help="Allocation CMA horizon in years (1/3/5/10; default 5)")
        sub.add_argument("--method", action="append", default=None, help="Allocation method(s) to compute (7.2 strategic-allocation)")
        sub.add_argument("--conditions", default=None, help="Optional M3 conditions JSON (else auto-built from fixtures) for tactical signals")
        sub.add_argument("--no-conditions", dest="use_conditions", action="store_false", default=True, help="Use neutral tactical signals (ignore economic conditions)")
        sub.add_argument("--no-ai", dest="use_ai", action="store_false", default=True, help="Disable controlled AI economic interpretation (public facts only; budget-capped)")
    p_asset = portfolio_sub.add_parser("asset", help="Manage manual external assets (gold/metals, cash, crypto, other)")
    p_asset.add_argument("asset_command", choices=("add", "list", "remove"))
    p_asset.add_argument("--kind", choices=("gold", "metal", "cash", "crypto", "other"), default=None)
    p_asset.add_argument("--name", default=None)
    p_asset.add_argument("--symbol", default=None)
    p_asset.add_argument("--currency", default=None)
    p_asset.add_argument("--quantity", type=float, default=None)
    p_asset.add_argument("--amount", type=float, default=None)
    p_asset.add_argument("--unit-price", type=float, default=None)
    p_asset.add_argument("--weight-grams", type=float, default=None)
    p_asset.add_argument("--purity", type=float, default=None)
    p_asset.add_argument("--spot-price-per-gram", type=float, default=None)
    p_asset.add_argument("--acquisition-price", type=float, default=None)
    p_asset.add_argument("--acquisition-date", default=None)
    p_asset.add_argument("--premium-pct", type=float, default=None)
    p_asset.add_argument("--liquidation-spread-pct", type=float, default=None)
    p_asset.add_argument("--valuation-source", default=None)
    p_asset.add_argument("--locked", action="store_true")
    p_asset.add_argument("--lot-id", default=None)
    p_asset.add_argument("--real", action="store_true", help="Explicitly target the live personal portfolio namespace")
    p_asset.add_argument("--portfolio-id", default="default")
    p_asset.add_argument("--format", dest="portfolio_format", choices=("text", "json"), default="text")
    p_asset.add_argument("--output", default=None)
    p_refresh = portfolio_sub.add_parser("refresh", help="Sync all configured brokers, then show the consolidated portfolio and data quality")
    p_refresh.add_argument("--portfolio-id", default="default", help="Broker portfolio id to sync and consolidate (default: default)")
    p_refresh.add_argument("--profile", default=None)
    p_refresh.add_argument("--base-currency", default="EUR")
    p_refresh.add_argument("--as-of", default=None)
    p_refresh.add_argument("--analysis-results", nargs="*", default=None)
    p_refresh.add_argument("--tolerance", type=float, default=1.0)
    p_refresh.add_argument("--brokers", default="ibkr,etoro", help="Comma-separated brokers to sync (default: ibkr,etoro)")
    p_refresh.add_argument("--fx-rates", default=None, help="Optional JSON FX rates file applied to the consolidated view")
    p_refresh.add_argument("--market-data", default=None, help="Optional JSON FX/price file injected before computing totals")
    p_refresh.add_argument("--skip-sync", action="store_true", help="Do not contact brokers; only show the last consolidated state")
    p_refresh.add_argument("--format", dest="portfolio_format", choices=("text", "json"), default="text")
    p_refresh.add_argument("--output", default=None)
    for pname, help_text in (
        ("red-flags", "Red flags across the latest synchronized portfolio (7.2E)"),
        ("thesis-changes", "Thesis changes across the latest synchronized portfolio (7.2E)"),
        ("management", "Management and governance coverage across the latest synchronized portfolio (7.2E)"),
        ("guidance-history", "Management guidance ledger across the latest synchronized portfolio (7.2E)"),
    ):
        sub = portfolio_sub.add_parser(pname, help=help_text)
        sub.add_argument("--latest", action="store_true", default=True, help="Use the latest synchronized consolidated portfolio (default)")
        sub.add_argument("--portfolio", default=None, help="Computed portfolio overview JSON (from 'portfolio overview --format json'); omit to consolidate the latest synchronized brokers")
        sub.add_argument("--portfolio-id", default="default", help="Broker portfolio id to consolidate with --latest (default: default)")
        sub.add_argument("--as-of", default=None, help="Point-in-time analysis cutoff (YYYY-MM-DD)")
        sub.add_argument("--analyses-dir", default=".cache/reports/research", help="Directory of exported company analyses (default .cache/reports/research)")
        sub.add_argument("--cache-dir", default=None, help="Root cache directory for automatic company acquisition (default .cache/invest/analyze)")
        sub.add_argument("--thesis-file", default=".cache/redflags/thesis.json", help="Thesis store JSON (default .cache/redflags/thesis.json)")
        sub.add_argument("--format", choices=("text", "json", "markdown"), default="text", dest="output_format")
        sub.add_argument("--report", default=None, help="Optional Markdown report output path")
        sub.add_argument("--json", dest="json_output", default=None, help="Optional JSON report output path")
        sub.add_argument("--xlsx", dest="xlsx_output", default=None, help="Optional Excel workbook output path")
        sub.add_argument("--out-dir", default=".cache/redflags/portfolio", help="Private report directory (default .cache/redflags/portfolio)")
        sub.add_argument("--no-ai", dest="portfolio_ai", action="store_false", default=True, help="Disable AI acquisition (public company data only; budget-capped)")
        sub.add_argument("--budget-eur", type=float, default=0.75, help="Total AI budget cap in EUR (default 0.75; 0 disables paid AI)")
        sub.add_argument("--offline", dest="portfolio_offline", action="store_true", default=False, help="Do not contact the network; use only current cached analyses")
        sub.add_argument("--no-governance", dest="portfolio_governance", action="store_false", default=True, help="Skip governance/filing acquisition")
        sub.add_argument("--max-workers", type=int, default=4, help="Concurrency for company-analysis acquisition (default 4)")
        if pname == "thesis-changes":
            sub.add_argument("--event-driven", action="store_true", dest="event_driven", help="Use event-derived thesis changes instead of the red-flag thesis monitor (7.5.4B)")
            sub.add_argument("--events-file", default=None, dest="events_file", help="Issuer event assessments JSON for --event-driven")
            sub.add_argument("--output", default=None, help="Write event-driven thesis changes to a file")
    for pname, help_text in (
        ("news", "Event/news exposure across the portfolio (7.5.4B)"),
        ("events", "Aggregated portfolio event exposure, concentration and unresolved priorities (7.5.4B)"),
    ):
        sub = portfolio_sub.add_parser(pname, help=help_text)
        sub.add_argument("--latest", action="store_true", default=True)
        sub.add_argument("--portfolio", default=None, help="Computed portfolio overview JSON (omit to consolidate the latest synchronized brokers)")
        sub.add_argument("--portfolio-id", default="default")
        sub.add_argument("--base-currency", default="EUR")
        sub.add_argument("--as-of", default=None)
        sub.add_argument("--events-file", default=None, dest="events_file", help="Issuer event assessments JSON (default .cache/invest/events/portfolio_event_assessments.json)")
        sub.add_argument("--out-dir", default=".cache/invest/events", dest="out_dir")
        sub.add_argument("--format", choices=("text", "json", "markdown"), default="text", dest="output_format")
        sub.add_argument("--output", default=None)
        sub.add_argument("--offline", dest="portfolio_offline", action="store_true", default=False)
    p_event_thesis = portfolio_sub.add_parser("event-thesis-changes", help="Event-driven thesis changes across the portfolio (7.5.4B)")
    p_event_thesis.add_argument("--latest", action="store_true", default=True)
    p_event_thesis.add_argument("--portfolio", default=None)
    p_event_thesis.add_argument("--portfolio-id", default="default")
    p_event_thesis.add_argument("--base-currency", default="EUR")
    p_event_thesis.add_argument("--as-of", default=None)
    p_event_thesis.add_argument("--events-file", default=None, dest="events_file")
    p_event_thesis.add_argument("--out-dir", default=".cache/invest/events", dest="out_dir")
    p_event_thesis.add_argument("--format", choices=("text", "json"), default="text", dest="output_format")
    p_event_thesis.add_argument("--output", default=None)
    p_event_thesis.add_argument("--offline", dest="portfolio_offline", action="store_true", default=False)
    p_security = portfolio_sub.add_parser("security-assessment", help="Unified security assessment with forward-looking expected returns (7.3A)")
    for sub in (p_security,):
        _add_security_options(sub)
    p_opportunities = portfolio_sub.add_parser("opportunities-existing", help="Existing-position opportunities ranked by expected return (7.3A)")
    _add_security_options(p_opportunities)
    p_optimize = portfolio_sub.add_parser("optimize", help="Security-level portfolio optimization with position sizing (7.3B)")
    _add_security_options(p_optimize)
    p_rebalance = portfolio_sub.add_parser("rebalance", help="Broker/tax-lot/cost-aware rebalancing simulation (7.3C)")
    _add_security_options(p_rebalance)
    p_actions = portfolio_sub.add_parser("actions", help="Prioritised security actions (7.3D)")
    _add_security_options(p_actions)
    p_decision = portfolio_sub.add_parser("decision-report", help="Consolidated actionable portfolio decision report (7.3D)")
    _add_security_options(p_decision)
    p_analyze = portfolio_sub.add_parser("analyze", help="Unified integrated portfolio analysis: research, coverage, risk, stress, allocation, optimization, transactions and counterfactuals (7.4)")
    _add_security_options(p_analyze, analyze=True)
    p_analyze.set_defaults(research_depth="auto")
    p_identify = portfolio_sub.add_parser("identify", help="Resolve portfolio issuers to typed identifiers and validate potential SEC coverage issuer by issuer (free, 7.2F)")
    p_identify.add_argument("--latest", action="store_true", default=True, help="Use the latest synchronized consolidated portfolio (default)")
    p_identify.add_argument("--portfolio", default=None, help="Computed portfolio overview JSON (omit to consolidate the latest synchronized brokers)")
    p_identify.add_argument("--portfolio-id", default="default", help="Broker portfolio id to consolidate with --latest (default: default)")
    p_identify.add_argument("--as-of", default=None, help="Point-in-time cutoff (YYYY-MM-DD)")
    p_identify.add_argument("--offline", dest="portfolio_offline", action="store_true", default=False, help="Do not contact the network; use only cached identifiers")
    p_identify.add_argument("--validate", action="store_true", default=False, help="Confirm SEC reachability per issuer via SEC submissions (adds SEC calls)")
    p_identify.add_argument("--esef", action="store_true", default=False, help="Attempt ESEF/IFRS acquisition for non-SEC EU/UK issuers (GLEIF + filings.xbrl.org)")
    p_identify.add_argument("--funds", action="store_true", default=False, help="Attempt official fund-holdings download for held funds (writes fund_holdings.json for look-through)")
    p_identify.add_argument("--cache-dir", default=None, help="Root cache directory for the identifier/response cache (default .cache/invest/analyze)")
    p_identify.add_argument("--format", choices=("text", "json"), default="text", dest="portfolio_format")
    p_identify.add_argument("--output", default=None, help="Optional output file")
    analyze = subparsers.add_parser(
        "analyze",
        help="Unified production generic research and valuation pipeline for arbitrary SEC-supported tickers",
    )
    analyze.add_argument("ticker", nargs="+", help="Ticker(s), optionally comma-separated (e.g. NVDA or NVDA,V,ASML)")
    analyze.add_argument("--exchange", default=None, help="Optional listing exchange/venue context")
    analyze.add_argument("--as-of", default=None, help="Analysis cutoff ISO-8601 with timezone")
    analyze.add_argument("--reporting-currency", default=None, help="Optional override for SEC reporting currency")
    analyze.add_argument("--research-depth", choices=("quick", "standard", "deep"), default="standard")
    analyze.add_argument("--budget", "--budget-eur", dest="budget_eur", type=float, default=5.0, help="Additional live AI budget cap in EUR")
    analyze.add_argument("--refresh", action="store_true", help="Acquire evidence into a new fresh cache rather than reusing existing cache")
    analyze.add_argument("--refresh-tickers", default=None, help="Comma-separated tickers to selectively invalidate/refresh evidence caches while preserving other ticker caches")
    analyze.add_argument("--cache-dir", default=None, help="Cache directory for cold/warm research")
    analyze.add_argument("--output", default=None, help="Write structured comparison JSON to this path (default: <report-dir>/<ticker>.json)")
    analyze.add_argument("--report", default=None, help="Write complete human-readable Markdown research report to this path (default: <report-dir>/<ticker>.md)")
    analyze.add_argument("--html", default=None, help="Write standalone browser-openable HTML research report to this path (default: <report-dir>/<ticker>.html)")
    analyze.add_argument("--report-dir", default=None, help="Directory for default Markdown/HTML/JSON reports (default .cache/reports/research or $INVEST_REPORT_DIR)")
    analyze.add_argument("--format", dest="analyze_format", choices=("text", "json"), default="text")
    analyze.add_argument("--stability-runs", type=int, default=0, help="Repeated independent AI forecast runs per selected stability ticker")
    analyze.add_argument("--stability-tickers", default=None, help="Comma-separated tickers for AI stability testing (default first 3)")
    analyze.add_argument("--stability-budget", type=float, default=0.75, help="Live AI budget per stability ticker in EUR")
    analyze.add_argument("--estimate-only", action="store_true", help="Print a dry-run AI cost estimate and exit (no billable inference)")
    analyze.add_argument("--no-ai-cache", action="store_true", help="Do not reuse the local AI response cache (fresh provider calls; billable)")
    analyze.add_argument("--max-ai-calls", type=int, default=None, help="Hard cap on AI calls for this run (deterministic refusal beyond it)")
    analyze.add_argument("--offline", action="store_true", help="Use only recorded local caches; any external provider/AI request fails explicitly (never silently live)")
    news_parser = subparsers.add_parser("news", help="Event/news research entry point: dynamic agenda, source routing and bounded acquisition (7.5.4B)")
    news_parser.add_argument("ticker", help="Ticker")
    news_parser.add_argument("--evidence", default=None, help="Optional frozen company analysis document")
    news_parser.add_argument("--as-of", default=None)
    news_parser.add_argument("--depth", choices=("quick", "standard", "deep"), default="standard")
    news_parser.add_argument("--max-questions", type=int, default=8, dest="max_questions")
    news_parser.add_argument("--cik", default=None, help="Verified SEC CIK for filing events")
    news_parser.add_argument("--cache-dir", default=None, help="Event cache directory (default .cache/invest/events)")
    news_parser.add_argument("--offline", action="store_true", help="Cache-only (default)")
    news_parser.add_argument("--live", action="store_true", help="Explicitly permit bounded live public acquisition")
    news_parser.add_argument("--format", choices=("text", "json", "markdown"), default="text", dest="output_format")
    news_parser.add_argument("--output", default=None)
    events_parser = subparsers.add_parser("events", help="Event intelligence: canonical events, verification, duration, exposure and thesis relevance (7.5.4B)")
    events_parser.add_argument("ticker", help="Ticker")
    events_parser.add_argument("--evidence", default=None, help="Optional frozen company analysis document")
    events_parser.add_argument("--as-of", default=None)
    events_parser.add_argument("--depth", choices=("quick", "standard", "deep"), default="standard")
    events_parser.add_argument("--cik", default=None)
    events_parser.add_argument("--cache-dir", default=None)
    events_parser.add_argument("--offline", action="store_true", help="Cache/frozen-only (default)")
    events_parser.add_argument("--live", action="store_true", help="Explicitly permit bounded live public acquisition")
    events_parser.add_argument("--format", choices=("text", "json", "markdown"), default="json", dest="output_format")
    events_parser.add_argument("--output", default=None)
    valuation_stock = subparsers.add_parser(
        "valuation-stock",
        help="Generic cold-cache stock valuation for arbitrary SEC-supported tickers using the production engine",
    )
    valuation_stock.add_argument("--ticker", required=True, help="Comma-separated ticker(s), e.g. ADBE,KO,NVS")
    valuation_stock.add_argument("--format", dest="stock_format", choices=("text", "json"), default="text")
    valuation_stock.add_argument("--as-of", default=None)
    valuation_stock.add_argument("--cache-dir", default=None, help="Fresh cache directory for cold-cache evidence acquisition")
    valuation_stock.add_argument("--budget-eur", type=float, default=3.0, help="Additional live AI budget cap (max 3.0 EUR for this audit)")
    valuation_stock.add_argument("--output", default=None)
    valuation_templates = subparsers.add_parser("valuation-templates", help="List versioned valuation template contracts and status")
    valuation_templates.add_argument("--format", choices=("text", "json"), default="text")
    valuation_templates.add_argument("--output", default=None)
    company_case.add_argument("--model", default="gpt-6.1-terra")
    company_case.add_argument("--ai-budget-eur", type=float, default=3.0)

    providers_parser = subparsers.add_parser(
        "providers",
        help="Provider diagnostics and configuration status",
    )
    providers_sub = providers_parser.add_subparsers(dest="providers_command", required=True)
    status_parser = providers_sub.add_parser("status", help="Show provider health and daily usage")
    status_parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        dest="output_format",
    )
    status_parser.add_argument("--output", default=None, help="Write output to a file")
    status_parser.add_argument(
        "--cache-dir",
        default=_default_cache_dir(),
        help="Cache directory containing http/metrics.json and http/quotas.json",
    )

    add_ai_parser(subparsers)

    add_brokers_parser(subparsers)

    add_briefing_parser(subparsers)

    replay = subparsers.add_parser(
        "replay",
        help="Replay a saved JSON report from its frozen manifest",
    )
    replay.add_argument("report_file", help="Path to a saved JSON report")
    replay.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        dest="output_format",
    )
    replay.add_argument("--output", default=None, help="Write the replayed report to a file")

    for name, helptext in (
        ("red-flags", "Advanced red flags for an issuer (7.2E)"),
        ("management", "Management and governance red flags (7.2E)"),
        ("guidance-history", "Management promise / guidance ledger (7.2E)"),
        ("capital-allocation", "Capital-allocation quality red flags (7.2E)"),
        ("thesis", "Investment thesis assessment and history (7.2E)"),
    ):
        sub = subparsers.add_parser(name, help=helptext)
        sub.add_argument("ticker", help="Issuer id or ticker")
        sub.add_argument("--context", default=None, help="Path to a normalized JSON context/fixture (optional; omit to auto-analyze from company research)")
        sub.add_argument("--thesis-file", default=None, help="Path to the thesis store (JSON) for assessment/history")
        sub.add_argument("--history", action="store_true", help="Show thesis history (thesis command)")
        sub.add_argument("--cache-dir", default=None, help="Cache directory for automatic company analysis (default .cache/invest/analyze/<ticker>)")
        sub.add_argument("--as-of", default=None, help="Point-in-time cutoff (ISO date/datetime) for automatic analysis")
        sub.add_argument("--offline", dest="redflag_offline", action="store_true", default=False, help="Do not contact the network; use only cached analysis")
        sub.add_argument("--no-governance", dest="redflag_governance", action="store_false", default=True, help="Skip governance/filing acquisition (faster)")
        sub.add_argument("--no-ai", dest="redflag_ai", action="store_false", default=True, help="Disable controlled AI investigation for material anomalies (public facts only; budget-capped)")
        sub.add_argument("--budget-eur", type=float, default=0.75, help="AI budget cap (EUR) for AI runs (default 0.75)")
        sub.add_argument("--format", choices=("text", "json", "markdown"), default="text", dest="output_format")
        sub.add_argument("--output", default=None, help="Write the report to a file")
    return parser


def _handle_offline_case(args) -> None:
    """Run the fictional offline case and write its report."""
    overrides = {}
    if args.recovery_aurora is not None:
        overrides["aurora.recovery_rate"] = args.recovery_aurora
    if args.recovery_borealis is not None:
        overrides["borealis.recovery_rate"] = args.recovery_borealis
    cache = EvidenceCache(Path(args.cache_dir) / "evidence-cache.json")
    report = run_offline_case(
        as_of=parse_case_iso(args.as_of),
        cache=cache,
        overrides=overrides,
    )
    _write_output(_render_offline_report(report, args.output_format), args.output)


def _handle_coverage(args) -> None:
    """Build or load a coverage snapshot and write its scorecard."""
    if args.live:
        registry = json.loads((fixtures_dir() / "identity_registry.json").read_text(encoding="utf-8"))
        http = CachedHttpClient(
            cache_dir=Path(args.cache_dir) / "http",
            user_agent=sec_user_agent(),
            min_interval_seconds=0.25,
        )
        snapshot = build_coverage_snapshot(
            registry,
            http,
            openfigi_api_key=env("OPENFIGI_API_KEY"),
            marketstack_api_key=env("MARKETSTACK_API_KEY"),
            finnhub_api_key=env("FINNHUB_API_KEY"),
            fmp_api_key=env("FMP_API_KEY"),
            eodhd_api_key=env("EODHD_API_KEY"),
        )
    else:
        snapshot = load_coverage_snapshot(fixtures_dir() / "pilot_coverage.json")
    if args.save_snapshot:
        snapshot_path = Path(args.save_snapshot)
        snapshot_path.parent.mkdir(parents=True, exist_ok=True)
        snapshot_path.write_text(_json_text(snapshot), encoding="utf-8")
    payload = _json_text(snapshot) if args.output_format == "json" else render_coverage_text(snapshot)
    _write_output(payload, args.output)


def _handle_identity(args, parser: argparse.ArgumentParser) -> None:
    """Resolve an identity from the verified registry and write it."""
    if not args.isin and not args.ticker:
        parser.error("identity requires --isin or --ticker")
    if args.isin and args.ticker:
        parser.error("identity accepts either --isin or --ticker, not both")
    registry_payload = json.loads((fixtures_dir() / "identity_registry.json").read_text(encoding="utf-8"))
    registry = IdentityRegistry.from_dict(registry_payload)
    on_date = date.fromisoformat(args.as_of)
    resolution = registry.resolve_by_isin(args.isin, on_date) if args.isin else registry.resolve_by_ticker(args.ticker, args.mic, on_date)
    payload = _json_text(resolution.to_dict()) if args.output_format == "json" else render_identity_text(resolution.to_dict())
    _write_output(payload, args.output)


def _handle_data_case(args) -> None:
    """Build the combined data report and write it."""
    report = build_data_case_report(as_of=parse_data_case_iso(args.as_of))
    payload = report_to_json(report) if args.output_format == "json" else render_data_case_text(report)
    _write_output(payload, args.output)


def _handle_statements_case(args) -> None:
    """Build the global statements report and write it."""
    report = build_statements_case_report(as_of=parse_statements_iso(args.as_of))
    payload = report_to_json(report) if args.output_format == "json" else render_statements_text(report)
    _write_output(payload, args.output)


def _handle_conditions_case(args) -> None:
    """Build the shared conditions report and write it."""
    report = build_conditions_case_report(as_of=parse_statements_iso(args.as_of))
    payload = report_to_json(report) if args.output_format == "json" else render_conditions_text(report)
    _write_output(payload, args.output)


def _handle_providers(args) -> None:
    """Build and write provider status diagnostics."""
    report = build_provider_status_report(cache_dir=args.cache_dir)
    payload = report_to_json(report) if args.output_format == "json" else render_provider_status_text(report)
    _write_output(payload, args.output)


def _handle_brokers(args) -> None:
    """Show broker configuration or run an explicitly enabled read-only Gateway operation."""
    store = PrivateBrokerStore(read_only=True) if args.brokers_command == "status" else None
    _write_output(handle_brokers(args, store=store), getattr(args, "output", None))


def _handle_company_case(args) -> None:
    """Build company intelligence report, optionally with controlled live AI."""
    progress.step("loading company case inputs")
    ai_client = None
    if args.live_ai:
        ai_client = OpenAIClient(api_key=env("OPENAI_API_KEY"), model=args.model, budget_eur=args.ai_budget_eur)
    progress.step("building company intelligence report")
    report = build_company_case_report(
        company_ids=tuple(x.strip() for x in args.companies.split(",") if x.strip()),
        as_of=parse_statements_iso(args.as_of),
        ai_client=ai_client,
    )
    payload = report_to_json(report) if args.output_format == "json" else render_company_case_text(report)
    _write_output(payload, args.output)


def _parse_company_as_of(value: str | None):
    """Parse CLI as_of with the existing dependencies/company default."""
    if value is None:
        return DEFAULT_DEPENDENCIES_AS_OF
    return parse_statements_iso(value)


def _handle_drivers_case(args) -> None:
    """Inspect dependency graph(s), exposures, unresolved risks and factor shocks."""
    ai_client = None
    if args.live_ai:
        ai_client = OpenAIClient(api_key=env("OPENAI_API_KEY"), model=args.model, budget_eur=args.ai_budget_eur)
    custom_shocks = None
    if args.shock:
        custom_shocks = []
        for item in args.shock:
            if "=" not in item:
                raise ValueError(f"invalid --shock value {item!r}; expected FACTOR_ID=SPEC")
            factor_id, spec = item.split("=", 1)
            custom_shocks.append({"factor_id": factor_id.strip(), "spec": spec.strip(), "duration_periods": args.shock_duration})
    config = DiscoveryConfig(max_depth=args.max_depth, max_new_nodes=args.max_nodes, max_model_calls=args.max_calls, max_cost_eur=args.ai_budget_eur)
    company_filter = [item.strip() for item in args.company.split(",") if item.strip()]
    report = build_dependencies_case_report(
        as_of=_parse_company_as_of(args.as_of),
        ai_client=ai_client,
        config=config,
        company_filter=company_filter,
        custom_shocks=custom_shocks,
        save_snapshot_path=Path(args.save_ai_snapshot) if args.save_ai_snapshot else None,
    )
    if args.drivers_format == "json":
        payload = report_to_json(report)
    elif args.drivers_format == "mermaid":
        payload = render_dependencies_mermaid(report, company_filter[0] if len(company_filter) == 1 else None)
    else:
        payload = render_dependencies_text(report)
    _write_output(payload, args.output)


def _handle_drivers_research(args) -> None:
    """Inspect real-world quantitative dependency research reports and scenarios."""
    progress.step("loading dependency research inputs")
    ai_client = None
    if args.live_ai:
        ai_client = OpenAIClient(api_key=env("OPENAI_API_KEY"), model=args.model, budget_eur=args.budget_eur)
    company_filter = [item.strip() for item in args.company.split(",") if item.strip()]
    progress.step("building dependency research report")
    report = build_dependencies_research_report(
        as_of=DEFAULT_M5_1_AS_OF if args.as_of is None else parse_statements_iso(args.as_of),
        ai_client=ai_client,
        company_filter=company_filter,
        save_snapshot_path=Path(args.save_ai_snapshot) if args.save_ai_snapshot else None,
        save_evidence_path=Path(args.save_evidence) if args.save_evidence else None,
    )
    if args.research_format == "json":
        payload = report_to_json(report)
    elif args.research_format == "mermaid":
        if len(company_filter) != 1:
            raise ValueError("mermaid output requires exactly one --company")
        payload = render_dependencies_research_mermaid(report, company_filter[0])
    else:
        payload = render_dependencies_research_text(report)
    _write_output(payload, args.output)


def _handle_valuation_case(args) -> None:
    """Inspect independent valuation cases, scenarios, sensitivities and frozen external cross-checks."""
    report = build_valuation_report(as_of=DEFAULT_VALUATION_AS_OF if args.as_of is None else parse_statements_iso(args.as_of))
    if args.company:
        requested = [item.strip() for item in args.company.split(",") if item.strip()]
        unknown = [item for item in requested if item not in report["companies"]]
        if unknown:
            raise ValueError(f"unknown valuation company id(s): {', '.join(unknown)}")
        report = copy.deepcopy(report)
        report["company_order"] = [cid for cid in report["company_order"] if cid in requested]
        report["companies"] = {cid: report["companies"][cid] for cid in report["company_order"]}
    if args.xlsx:
        export_valuation_workbook(report, Path(args.xlsx))
    payload = report_to_json(report) if args.valuation_format == "json" else render_valuation_report_text(report)
    _write_output(payload, args.output)


def _broker_portfolio_paths(brokers: list[str], portfolio_id: str) -> list[Path]:
    return [resolve_portfolio_path(None, broker, portfolio_id) for broker in brokers]


def _write_consolidated_temp(args) -> Path:
    """Consolidate every synced broker file for --latest and return a temporary path."""
    brokers = [b.strip() for b in str(getattr(args, "brokers", "ibkr,etoro")).split(",") if b.strip()]
    portfolio_id = getattr(args, "portfolio_id", "default") or "default"
    paths = _broker_portfolio_paths(brokers, portfolio_id)
    manual_path = resolve_portfolio_path(None, "manual", portfolio_id)
    if manual_path.is_file():
        paths.append(manual_path)
    base_currency = getattr(args, "base_currency", "EUR") or "EUR"
    try:
        consolidated = consolidate_paths(paths, base_currency=base_currency)
    except ConsolidationError as exc:
        raise EvidenceError(str(exc)) from None
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", prefix="invest-consolidated-", delete=False, encoding="utf-8") as handle:
        json.dump(consolidated, handle, ensure_ascii=False)
        handle.write("\n")
        temp_path = handle.name
    return Path(temp_path)


def _auto_acquire_fx(portfolio: dict, as_of) -> None:
    """Fetch reference FX for the portfolio's currencies so analysis needs no manual rates.

    Responses are cached on disk so a prior successful ECB acquisition is reused and an
    intermittent network failure does not silently drop FX (which would understate NAV).
    """
    from pathlib import Path  # pylint: disable=import-outside-toplevel

    cache_dir = Path(".cache/invest/fx_ecb")

    def http_get(url):
        cached = cache_dir / (hashlib.sha256(url.encode()).hexdigest() + ".csv")
        try:
            with urllib.request.urlopen(url, timeout=15) as resp:
                text = resp.read().decode("utf-8")
            if text:
                cache_dir.mkdir(parents=True, exist_ok=True)
                cached.write_text(text, encoding="utf-8")
                return text
        except Exception:  # pylint: disable=broad-exception-caught
            if cached.is_file():
                return cached.read_text(encoding="utf-8")
            raise
        return cached.read_text(encoding="utf-8") if cached.is_file() else ""

    reference = as_of or date.today()
    try:
        rates = acquire_rates(portfolio, http_get, reference)
    except Exception:  # pylint: disable=broad-exception-caught
        return
    if rates:
        merge_fx_rates(portfolio, to_portfolio_payload(rates))


def _auto_acquire_market_data(portfolio: dict, as_of, *, fx_provider: str = "yahoo", lookback_years: int = 10) -> dict:
    """Acquire real market data (prices/FX/benchmark/risk-free) for the portfolio.

    Uses the keyless Yahoo chart route plus optional configured EODHD/Finnhub
    fallbacks; network failures degrade to fewer parameters (a missing symbol is
    reported by the risk engine), never to fabricated prices.
    """
    import urllib.request  # pylint: disable=import-outside-toplevel

    from .brokers.market_data_acquire import build_market_data  # pylint: disable=import-outside-toplevel
    from .data.providers import EodhdClient  # pylint: disable=import-outside-toplevel

    def http_get(url):
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; invest-research/0.1)", "Accept": "application/json"})
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read()

    eodhd = None
    eodhd_key = env("EODHD_API_KEY")
    if eodhd_key:
        eodhd = EodhdClient(CachedHttpClient(cache_dir=Path(".cache/invest/http"), user_agent="invest/0.1"), eodhd_key)
    try:
        market = build_market_data(portfolio, http_get, as_of=as_of, lookback_years=lookback_years, eodhd=eodhd, fx_provider=fx_provider)
    except Exception as exc:  # pylint: disable=broad-exception-caught
        import sys  # pylint: disable=import-outside-toplevel

        print(f"market data acquisition failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return {}
    if not market.get("prices"):
        return {}
    market.setdefault("data_classification", "real_market_data_public_source")
    return market


BROKER_CACHE_DIR = Path(".cache") / "invest" / "brokers"
LIVE_PORTFOLIO_ID = "default"


def _handle_asset(args) -> None:
    """Add, list or remove manual external assets; live namespace requires explicit --real."""
    portfolio_id = getattr(args, "portfolio_id", LIVE_PORTFOLIO_ID) or LIVE_PORTFOLIO_ID
    action = args.asset_command
    # Strict isolation: mutating the live personal portfolio requires an explicit
    # opt-in; demonstration/example assets must use a non-live portfolio id.
    if action in {"add", "remove"} and portfolio_id == LIVE_PORTFOLIO_ID and not getattr(args, "real", False):
        raise EvidenceError("refusing to modify the live portfolio without --real; use --portfolio-id <demo|synthetic|name> for demonstration assets")
    manual_path = resolve_portfolio_path(None, "manual", portfolio_id)
    doc = load_manual(manual_path)
    if action == "add":
        if not args.kind:
            raise EvidenceError("--kind is required for asset add")
        spec = {
            "name": args.name,
            "symbol": args.symbol,
            "currency": args.currency,
            "quantity": args.quantity,
            "amount": args.amount,
            "unit_price": args.unit_price,
            "weight_grams": args.weight_grams,
            "purity": args.purity if args.purity is not None else 1.0,
            "spot_price_per_gram": args.spot_price_per_gram,
            "acquisition_price": args.acquisition_price,
            "acquisition_date": args.acquisition_date,
            "acquisition_premium_pct": args.premium_pct,
            "liquidation_spread_pct": args.liquidation_spread_pct,
            "valuation_source": args.valuation_source,
            "locked": args.locked,
        }
        add_asset(doc, args.kind, spec)
        save_manual(manual_path, doc)
        payload = {"status": "added", "kind": args.kind, "path": str(manual_path), "assets": len(doc.get("lots", []))}
    elif action == "remove":
        if not args.lot_id:
            raise EvidenceError("--lot-id is required for asset remove")
        removed = remove_asset(doc, args.lot_id)
        if removed:
            save_manual(manual_path, doc)
        payload = {"status": "removed" if removed else "not_found", "lot_id": args.lot_id, "assets": len(doc.get("lots", []))}
    else:
        payload = {
            "path": str(manual_path),
            "assets": [
                {"lot_id": row.get("lot_id"), "kind": row.get("metadata", {}).get("kind"), "currency": row.get("currency"), "market_value": row.get("market_value"), "locked": row.get("locked")}
                for row in doc.get("lots", [])
            ],
        }
    text = report_to_json(payload) if getattr(args, "portfolio_format", "text") == "json" else "\n".join(f"{k}={v}" for k, v in payload.items()) + "\n"
    _write_output(text, getattr(args, "output", None))


def _restricted_declarations_path(args) -> Path:
    portfolio_id = getattr(args, "portfolio_id", "default") or "default"
    explicit = getattr(args, "restricted_assets", None)
    if explicit:
        return Path(explicit).expanduser()
    return BROKER_CACHE_DIR / f"restricted-assets-{portfolio_id}.json"


def _attach_restricted_declarations(portfolio: dict, args) -> None:
    """Merge persisted restricted/frozen asset declarations onto the portfolio.

    Declarations are user-supplied (status, reason, recovery scenarios) and live in a
    gitignored file so they survive re-consolidation from broker snapshots. They never
    alter accounting value; they mark assets as non-investable and non-rebalanceable.
    """
    path = _restricted_declarations_path(args)
    if not path.is_file():
        return
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    entries = payload.get("restricted_assets") if isinstance(payload, dict) else payload
    if not isinstance(entries, list):
        return
    from .portfolio.restricted_assets import declare_restricted_asset  # pylint: disable=import-outside-toplevel

    for entry in entries:
        if isinstance(entry, dict):
            try:
                declare_restricted_asset(portfolio, entry)
            except ValueError:
                continue


def _apply_classification_inputs(portfolio: dict, market_data: dict, analysis: dict) -> None:
    """Attach deterministic classification inputs (provider names, company sectors).

    Instruments are matched to market-data metadata by listing/instrument id (the
    keys the acquisition layer writes), and to company analyses by ticker/symbol.
    Company analyses are the most authoritative deterministic sector evidence
    available offline; provider names fill fund structure.
    """
    from .portfolio.classification import classification_from_provider_metadata  # pylint: disable=import-outside-toplevel
    from .portfolio.classification_apply import classify_portfolio  # pylint: disable=import-outside-toplevel

    company_markets = {}
    for instrument_id, instrument in (portfolio.get("instruments") or {}).items():
        ticker = str(instrument.get("symbol") or "").upper()
        analysis_row = analysis.get(ticker) if isinstance(analysis, dict) else None
        market = (analysis_row or {}).get("market") or (analysis_row or {}).get("profile") or {}
        if isinstance(market, dict) and (market.get("sector") or market.get("industry")):
            company_markets[instrument_id] = {"sector": market.get("sector"), "industry": market.get("industry"), "country": market.get("country")}
    metadata = classification_from_provider_metadata(market_data, company_markets)
    for instrument_id, inputs in metadata.items():
        instrument = (portfolio.get("instruments") or {}).get(instrument_id)
        if instrument:
            instrument["provider_name"] = inputs.get("provider_name") or inputs.get("name")
            instrument["classification_inputs"] = inputs
    summary = classify_portfolio(portfolio)
    if market_data:
        # Seed an explicit economic factor map from trusted deterministic evidence
        # (company-research dependencies, fund look-through, classification).
        from .portfolio.factor_map import apply_factor_map_to_market_data, seed_factor_map  # pylint: disable=import-outside-toplevel

        seeded = seed_factor_map(portfolio, analysis, summary.get("fund_lookthrough") if isinstance(summary, dict) else None)
        apply_factor_map_to_market_data(market_data, seeded)
        return summary


def _asset_class_weights(computed: dict, portfolio: dict | None = None) -> dict:
    """Map current positions into 7.2 coarse asset-class buckets via the canonical mapper.

    Uses classification + currency model; unrecognised/restricted weight is reported
    separately (see _asset_class_classification) and is not silently folded into equities.
    """
    from .portfolio.allocation_mapping import classify_positions_for_allocation, optimisable_weights  # pylint: disable=import-outside-toplevel

    classification = classify_positions_for_allocation(computed, portfolio)
    return optimisable_weights(classification)


def _asset_class_classification(computed: dict, portfolio: dict | None = None) -> dict:
    from .portfolio.allocation_mapping import classify_positions_for_allocation  # pylint: disable=import-outside-toplevel

    return classify_positions_for_allocation(computed, portfolio)


def _allocation_profile(args) -> dict:
    from .portfolio.assumptions import USER_PROFILE, build_investor_profile  # pylint: disable=import-outside-toplevel

    if getattr(args, "profile", None):
        payload = json.loads(Path(args.profile).read_text(encoding="utf-8"))
        return build_investor_profile(payload)
    if getattr(args, "preset", None):
        return build_investor_profile(preset=args.preset)
    return build_investor_profile(USER_PROFILE)


def _allocation_cmas(args, computed: dict | None = None) -> dict:
    from .portfolio.assumptions import build_capital_market_assumptions  # pylint: disable=import-outside-toplevel

    if getattr(args, "cmas", None):
        return json.loads(Path(args.cmas).read_text(encoding="utf-8"))
    base = (computed or {}).get("base_currency") or getattr(args, "base_currency", "EUR") or "EUR"
    as_of_raw = (computed or {}).get("as_of") or getattr(args, "as_of", None)
    as_of = date.fromisoformat(as_of_raw[:10]) if as_of_raw else date.today()
    source = getattr(args, "cmas_source", "auto") or "auto"
    if source == "default":
        cmas = build_capital_market_assumptions(None, base_currency=base, as_of=as_of.isoformat())
        cmas["data_quality"] = {"sources_complete": False, "all_observed": False, "current_market_informed": False, "note": "explicit default-only assumption set (--cmas-source default)"}
        cmas["current_market_informed"] = False
        return cmas
    if source == "auto" and env("FRED_API_KEY"):
        try:
            from .data.fred import FredClient  # pylint: disable=import-outside-toplevel
            from .portfolio.cma_acquisition import build_anchored_cmas  # pylint: disable=import-outside-toplevel

            client = CachedHttpClient(cache_dir=Path(".cache/invest/http"), user_agent="invest/0.1", min_interval_seconds=0.2)

            def _http_get(url):
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; invest-research/0.1)", "Accept": "application/json"})
                with urllib.request.urlopen(req, timeout=20) as resp:
                    return resp.read().decode("utf-8")

            cmas = build_anchored_cmas(FredClient(client, env("FRED_API_KEY")), as_of=as_of, base_currency=base, http_get=_http_get)
            return cmas
        except Exception as exc:  # pylint: disable=broad-exception-caught
            import sys as _sys  # pylint: disable=import-outside-toplevel

            print(f"CMA acquisition failed, using labelled defaults: {type(exc).__name__}: {exc}", file=_sys.stderr)
    # Offline / no FRED key: clearly-labelled default set.
    cmas = build_capital_market_assumptions(None, base_currency=base, as_of=as_of.isoformat())
    cmas["data_quality"] = {"sources_complete": False, "all_observed": False, "current_market_informed": False, "note": "no live macro provider available; labelled default assumptions"}
    cmas["current_market_informed"] = False
    return cmas


def _allocation_covariance(args, computed: dict | None = None) -> dict | None:
    """Acquire empirical asset-class covariance from benchmark proxies (or None for static)."""
    mode = getattr(args, "covariance", "empirical") or "empirical"
    if mode == "static":
        return None
    method = {"empirical": "shrinkage", "shrinkage": "shrinkage", "stress": "stress_regime", "forward": "forward_adjusted"}.get(mode, "shrinkage")
    try:
        import urllib.request  # pylint: disable=import-outside-toplevel

        from .portfolio.empirical_covariance import build_empirical_covariance  # pylint: disable=import-outside-toplevel

        def http_get(url):
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; invest-research/0.1)", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read()

        base = (computed or {}).get("base_currency") or (computed or {}).get("base_currency") or "EUR"
        as_of_raw = (computed or {}).get("as_of")
        as_of = date.fromisoformat(as_of_raw[:10]) if as_of_raw else date.today()
        return build_empirical_covariance(http_get, base_currency=base, as_of=as_of, method=method)
    except Exception as exc:  # pylint: disable=broad-exception-caught
        import sys as _sys  # pylint: disable=import-outside-toplevel

        print(f"empirical covariance acquisition failed, using static fallback: {type(exc).__name__}", file=_sys.stderr)
        return None


def _run_economic_intelligence(cmas: dict, weights: dict | None) -> dict:
    """Opt-in controlled AI economic interpretation (public facts + weights only, capped)."""
    from .portfolio.economic_intelligence import economic_intelligence  # pylint: disable=import-outside-toplevel

    if not env("OPENAI_API_KEY"):
        return {"status": "unavailable", "reason": "no OPENAI_API_KEY configured"}
    try:
        from .company.ai import OpenAIClient  # pylint: disable=import-outside-toplevel

        ai_client = OpenAIClient(api_key=env("OPENAI_API_KEY"), budget_eur=4.0, http=CachedHttpClient(cache_dir=Path(".cache/invest/ai"), user_agent="invest/0.1"), cache_dir=Path(".cache/invest/ai"))
        facts = {k: (v.get("value") if isinstance(v, dict) else v) for k, v in (((cmas.get("acquisition") or {}).get("inputs")) or {}).items()}
        return economic_intelligence(ai_client, economic_facts=facts, asset_class_weights=weights, enabled=True)
    except Exception as exc:  # pylint: disable=broad-exception-caught
        return {"status": "error", "error": f"{type(exc).__name__}: {str(exc)[:150]}"}


def _post_tactical_constraints(weights: dict, profile: dict, current: dict | None) -> dict:
    """Revalidate investor constraints after tactical adjustments (tolerance vs capacity)."""
    from .portfolio.constraints import audit_constraints  # pylint: disable=import-outside-toplevel

    ctx = {"previous_weights": (current or {}).get("weights")}
    return audit_constraints(weights, profile=profile, portfolio_context=ctx, after_tactical=True)


def _tactical_signals(args, cmas: dict, previous_signals: dict | None = None) -> dict:
    """Build tactical signal readings from M3 conditions (auto from fixtures or a supplied file)."""
    from .portfolio.tactical import conditions_to_signals  # pylint: disable=import-outside-toplevel

    conditions = {}
    cond_path = getattr(args, "conditions", None)
    if cond_path:
        try:
            conditions = json.loads(Path(cond_path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            conditions = {}
    if not conditions:
        try:
            from datetime import UTC, datetime  # pylint: disable=import-outside-toplevel

            from .cases.conditions_case import build_conditions_case_report  # pylint: disable=import-outside-toplevel

            as_of_raw = getattr(args, "as_of", None)
            as_of_dt = datetime.fromisoformat(as_of_raw[:10]).replace(tzinfo=UTC) if as_of_raw else datetime.now(UTC)
            conditions = build_conditions_case_report(as_of=as_of_dt)
        except Exception:  # pylint: disable=broad-exception-caught
            conditions = {}
    return conditions_to_signals(conditions, cmas=cmas, previous_signals=previous_signals)


def _handle_allocation(command: str, args, portfolio: dict, computed: dict, market_data: dict, analysis: dict) -> None:  # pylint: disable=unused-argument
    """Dispatch Milestone 7.2 allocation commands."""
    from .portfolio.allocation import ASSET_ORDER, strategic_allocation  # pylint: disable=import-outside-toplevel
    from .portfolio.assumptions import cma_annual_returns  # pylint: disable=import-outside-toplevel

    fmt = getattr(args, "portfolio_format", "text")
    profile = _allocation_profile(args)
    cmas = _allocation_cmas(args, computed)
    horizon = int(getattr(args, "horizon_years", None) or 5)

    if command == "policy":
        payload = {"profile": profile}
        text = report_to_json(payload) if fmt == "json" else _render_policy_text(profile)
    elif command == "assumptions":
        payload = cmas
        text = report_to_json(payload) if fmt == "json" else _render_assumptions_text(cmas)
    else:
        current = _asset_class_weights(computed, portfolio)
        current_classification = _asset_class_classification(computed, portfolio)
        covariance_override = _allocation_covariance(args, computed)
        strategic = strategic_allocation(cmas, profile, current_weights=current, horizon=horizon, methods=getattr(args, "method", None), covariance_override=covariance_override)
        strategic["current_classification"] = current_classification
        infeasible = bool(strategic.get("infeasible"))
        recommendation = strategic.get("recommendation") or {}
        rec_weights = recommendation.get("weights") or {}
        if command == "strategic-allocation":
            payload = strategic
            text = report_to_json(payload) if fmt == "json" else _render_strategic_text(strategic)
        elif command == "allocation-compare":
            payload = {"comparison": strategic["comparison"], "horizon_years": horizon, "infeasible": infeasible, "binding_constraints": strategic.get("binding_constraints")}
            text = report_to_json(payload) if fmt == "json" else _render_compare_text(strategic)
        elif command in {"tactical-allocation", "allocation-stress", "allocation-report"} and infeasible:
            # Infeasible mandate: refuse downstream allocation work; never propagate a least-bad mix.
            payload = {
                "status": "infeasible",
                "infeasible": True,
                "binding_constraints": strategic.get("binding_constraints"),
                "diagnostic_alternatives": strategic.get("diagnostic_alternatives"),
                "note": "No recommendation exists because every candidate violates a mandatory constraint; tactical/stress/report are withheld.",
            }
            text = report_to_json(payload) if fmt == "json" else _render_strategic_text(strategic)
        elif command == "tactical-allocation":
            from .portfolio.allocation_sim import covariance_model_from_override  # pylint: disable=import-outside-toplevel
            from .portfolio.tactical import tactical_allocation  # pylint: disable=import-outside-toplevel

            signals = _tactical_signals(args, cmas).get("signals") if getattr(args, "use_conditions", True) else None
            _vols = {a: float((cmas["assumptions"].get(a) or {}).get("volatility_annual", 0.1)) for a in ASSET_ORDER}
            _model = covariance_model_from_override(_vols, covariance_override)
            payload = tactical_allocation(rec_weights, signals, covariance_model=_model)
            payload["covariance"] = {k: _model.get(k) for k in ("source", "method", "fingerprint")}
            payload["constraints_after_tactical"] = _post_tactical_constraints(payload["tactical_weights"], profile, current)
            text = report_to_json(payload) if fmt == "json" else _render_tactical_text(payload)
        elif command == "allocation-stress":
            from .portfolio.allocation_sim import allocation_stress, covariance_model_from_override, default_stress_scenarios, robustness_tests  # pylint: disable=import-outside-toplevel

            weights = rec_weights
            vols = {a: float((cmas["assumptions"].get(a) or {}).get("volatility_annual", 0.1)) for a in weights}
            mu = cma_annual_returns(cmas, f"central_{horizon}y")
            model = covariance_model_from_override(vols, covariance_override)
            payload = {
                "weights": weights,
                "stress": allocation_stress(weights, default_stress_scenarios()),
                "robustness": robustness_tests(mu, vols, weights),
                "covariance": {k: model.get(k) for k in ("source", "method", "fingerprint")},
            }
            text = report_to_json(payload) if fmt == "json" else _render_stress_text(payload)
        elif command == "allocation-report":
            from .portfolio.allocation_report import allocation_workbook_sheets, build_allocation_report, render_allocation_markdown  # pylint: disable=import-outside-toplevel
            from .portfolio.allocation_sim import covariance_model_from_override  # pylint: disable=import-outside-toplevel
            from .portfolio.tactical import tactical_allocation  # pylint: disable=import-outside-toplevel

            signals = _tactical_signals(args, cmas).get("signals") if getattr(args, "use_conditions", True) else None
            _vols = {a: float((cmas["assumptions"].get(a) or {}).get("volatility_annual", 0.1)) for a in ASSET_ORDER}
            _model = covariance_model_from_override(_vols, covariance_override)
            tactical = tactical_allocation(rec_weights, signals, covariance_model=_model)
            tactical["constraints_after_tactical"] = _post_tactical_constraints(tactical["tactical_weights"], profile, current)
            env = {}
            try:
                cond = _tactical_signals(args, cmas)
                env = {"signal_summary": cond.get("summary"), "signals": {k: v.get("status") for k, v in (cond.get("signals") or {}).items()}}
            except Exception:  # pylint: disable=broad-exception-caught
                env = {}
            total_nav = float((computed.get("totals") or {}).get("total_net_assets") or 0.0) or None
            comprehensive = build_allocation_report(
                profile=profile,
                cmas=cmas,
                strategic=strategic,
                tactical=tactical,
                current_classification=current_classification,
                portfolio_summary={"total_net_assets": total_nav, "base_currency": computed.get("base_currency")},
                economic_environment=env,
                readiness={"note": "see portfolio readiness"},
                total_nav=total_nav,
                horizon_years=horizon,
                covariance_override=covariance_override,
            )
            if getattr(args, "use_ai", True):
                comprehensive["20_economic_intelligence"] = _run_economic_intelligence(cmas, tactical.get("tactical_weights"))
            if getattr(args, "report", None):
                Path(args.report).parent.mkdir(parents=True, exist_ok=True)
                Path(args.report).write_text(render_allocation_markdown(comprehensive), encoding="utf-8")
            if getattr(args, "xlsx", None):
                from .valuation.workbook import write_xlsx  # pylint: disable=import-outside-toplevel

                write_xlsx(allocation_workbook_sheets(comprehensive), Path(args.xlsx))
            text = report_to_json(comprehensive) if fmt == "json" else render_allocation_markdown(comprehensive)
        else:  # pragma: no cover
            raise EvidenceError(f"unknown allocation command {command}")
    _write_output(text, getattr(args, "output", None))


def _fmt_pct(value) -> str:
    return format_ratio_percent(value, digits=1)


def _render_policy_text(profile: dict) -> str:
    lines = [f"Investor profile: {profile.get('name')}", f"- Horizon: {profile.get('horizon_years')} years; objective: {profile.get('objective')}"]
    lines.append(
        f"- Risk tolerance {_fmt_pct(profile.get('risk_tolerance'))}, capacity {_fmt_pct(profile.get('risk_capacity'))}; max acceptable drawdown {_fmt_pct(profile.get('max_acceptable_drawdown'))}."
    )
    lines.append(
        f"- Min cash {_fmt_pct(profile.get('min_cash_fraction'))}; min liquidity {profile.get('min_liquidity_base')} "
        f"({profile.get('min_liquidity_months')} months); leverage allowed: {profile.get('leverage_allowed')}."
    )
    lines.append(f"- Currency preference: {profile.get('currency_preference')}; geography: {profile.get('geographic_preference')}; tax: {profile.get('tax_preference')}.")
    return "\n".join(lines) + "\n"


def _render_assumptions_text(cmas: dict) -> str:
    informed = cmas.get("current_market_informed")
    label = "CURRENT-MARKET-INFORMED (auto)" if informed else "DEFAULT / NOT market-informed"
    lines = [f"Capital market assumptions [{label}] (base {cmas.get('base_currency')}, inflation {_fmt_pct(cmas.get('inflation_assumption'))})"]
    dq = ((cmas.get("acquisition") or {}).get("data_quality")) or cmas.get("data_quality") or {}
    if dq:
        lines.append(f"- Data quality: material inputs observed {dq.get('material_inputs_observed')}; fallbacks {dq.get('fallback_default_count')}; stale {dq.get('stale_inputs')}")
    for asset, data in (cmas.get("assumptions") or {}).items():
        h5 = data["horizons"].get(5) or {}
        lines.append(
            f"- {asset}: 5y central {_fmt_pct(h5.get('nominal_annual_central'))} (down {_fmt_pct(h5.get('nominal_annual_downside'))} "
            f"/ up {_fmt_pct(h5.get('nominal_annual_upside'))}), vol {_fmt_pct(data.get('volatility_annual'))}, confidence {h5.get('confidence')}"
        )
    acq_inputs = ((cmas.get("acquisition") or {}).get("inputs")) or {}
    for key in ("policy_rate", "inflation", "govt_bond_yield", "credit_spread_ig", "equity_earnings_yield", "real_yield_10y"):
        row = acq_inputs.get(key)
        if row:
            lines.append(
                f"  · anchor {key} = {row.get('value')} [{row.get('data_class')}, {row.get('freshness')}, conf {row.get('confidence')}, obs {row.get('observation_date')}] {row.get('rationale')}"
            )
    lines.append(f"- Method: {cmas.get('method')}")
    return "\n".join(lines) + "\n"


def _render_strategic_text(result: dict) -> str:
    rec = result.get("recommendation") or {}
    lines = [f"Strategic allocation (horizon {result.get('horizon_years')}y, method {result.get('recommendation_method')})"]
    cls = result.get("current_classification") or {}
    if cls:
        lines.append(f"- Current unresolved/restricted weight: {_fmt_pct(cls.get('unresolved_weight'))} (not redistributed); restricted {_fmt_pct(cls.get('restricted_weight'))}.")
    if result.get("infeasible") or result.get("status") == "infeasible":
        lines.append("- STATUS: INFEASIBLE — no recommendation. Every candidate violates a mandatory constraint:")
        for b in result.get("binding_constraints") or []:
            lines.append(f"  - {b.get('constraint')}: {b.get('detail')}")
        diag = result.get("diagnostic_alternatives") or {}
        for c in diag.get("candidates") or []:
            lines.append(f"  - (diagnostic only) {c.get('candidate')}: {'; '.join(c.get('violations') or [])}")
        return "\n".join(lines) + "\n"
    lines.append("Recommended weights and risk contribution:")
    for asset, weight in (rec.get("weights") or {}).items():
        rc = (rec.get("risk_contribution") or {}).get(asset, 0.0)
        lines.append(f"  - {asset}: {_fmt_pct(weight)} capital, {_fmt_pct(rc)} of risk")
    fit = result.get("profile_fit") or {}
    lines.append(
        f"- Expected return {_fmt_pct(rec.get('expected_return_annual'))}, volatility {_fmt_pct(rec.get('volatility_annual'))}; "
        f"approx drawdown {_fmt_pct(fit.get('approx_drawdown_horizon'))} vs tolerance {_fmt_pct(fit.get('max_acceptable_drawdown'))}."
    )
    if result.get("incompatibility"):
        lines.append(f"- INCOMPATIBILITY: {result.get('incompatibility')}")
    return "\n".join(lines) + "\n"


def _render_compare_text(result: dict) -> str:
    lines = [f"Allocation methodology comparison (horizon {result.get('horizon_years')}y)"]
    for row in result.get("comparison") or []:
        lines.append(
            f"- {row['method']}: ret {_fmt_pct(row['expected_return_annual'])}, vol {_fmt_pct(row['volatility_annual'])}, "
            f"equities {_fmt_pct(row['equities'])}, cash {_fmt_pct(row['cash'])}, top risk {row['top_risk_class']}"
        )
    return "\n".join(lines) + "\n"


def _render_tactical_text(result: dict) -> str:
    lines = [(f"Tactical overlay (tracking error {_fmt_pct(result.get('tracking_error_vs_strategic'))} vs strategic, capped={result.get('tracking_error_capped')})")]
    for adj in result.get("adjustments") or []:
        lines.append(f"  - {adj['asset_class']} {adj['tilt']:+.2%} via {adj['signal']} (conf {adj['confidence']:.2f}, duration {adj['expected_duration_months']}m): {adj['evidence']}")
    cash = result.get("dynamic_cash_reserve") or {}
    lines.append(f"- Cash reserve target {_fmt_pct(cash.get('tactical_cash_target'))} (strategic {_fmt_pct(cash.get('strategic_cash'))}).")
    if not result.get("adjustments"):
        lines.append("- No tactical adjustments (neutral signals).")
    return "\n".join(lines) + "\n"


def _render_stress_text(result: dict) -> str:
    lines = ["Allocation stress and robustness"]
    for name, data in (result.get("stress") or {}).items():
        flag = " [incomplete]" if data.get("incomplete_scenario") else ""
        lines.append(f"  - {name}: portfolio {_fmt_pct(data.get('portfolio_return'))}{flag}")
    return "\n".join(lines) + "\n"


def _lookthrough_payload(computed: dict, portfolio: dict) -> dict:
    """Assemble the look-through/report payload from a computed portfolio."""
    exposure = computed.get("lookthrough_exposure") or {}
    fund_rows = (exposure.get("fund_lookthrough") or {}).get("funds") or []
    return export_lookthrough(
        {
            "as_of": computed.get("as_of"),
            "base_currency": computed.get("base_currency"),
            "fund_lookthrough": exposure.get("fund_lookthrough") or {},
            "combined_issuer_exposure": exposure.get("combined_issuer_exposure") or [],
            "company_analysis_coverage": exposure.get("company_analysis_coverage") or {},
            "direct_issuer_concentration": computed.get("issuer_concentration") or [],
            "funds": fund_rows,
        }
    )


def render_lookthrough_text(payload: dict) -> str:  # pylint: disable=too-many-locals
    """Render the look-through/report payload as aligned text."""
    coverage = (payload.get("fund_lookthrough") or {}).get("coverage") or {}
    lines = [
        f"Fund look-through ({payload.get('as_of')}, base {payload.get('base_currency')})",
        (
            f"- Funds: {coverage.get('fund_count')} funds ({coverage.get('funds_with_holdings')} with holdings); "
            f"looked-through {coverage.get('looked_through_value')} = {coverage.get('looked_through_weight_pct_of_fund_nav')}% "
            "of fund NAV (exposure only, not added to NAV)."
        ),
    ]
    for fund in payload.get("funds") or []:
        cov = fund.get("coverage") or {}
        lines.append(f"  - {fund.get('ticker')}: {cov.get('status')}; looked-through {cov.get('looked_through_weight')}; source {fund.get('source') or 'n/a'} @ {fund.get('as_of') or 'n/a'}")
    lines.append("Combined issuer exposure (direct + look-through; overlap flagged):")
    for row in (payload.get("combined_issuer_exposure") or [])[:15]:
        lines.append(
            f"  - {row.get('name')}: direct {row.get('direct_value_base')} + look-through {row.get('lookthrough_value_base')} = {row.get('total_exposure_base')}"
            + (" [OVERLAP]" if row.get("overlap") else "")
            + (f" via {', '.join(row.get('funds') or [])}" if row.get("funds") else "")
        )
    company = payload.get("company_analysis_coverage") or {}
    lines.append(
        f"Company-research coverage: {company.get('analyzed_positions')}/{company.get('equity_positions')} equity positions analysed; "
        f"equity invested value covered {company.get('nav_weight_coverage_pct')}% ({company.get('invested_value_covered_base')} of {company.get('invested_value_eligible_base')})."
    )
    return "\n".join(lines) + "\n"


def _handle_portfolio_refresh(args) -> None:
    """Sync all configured brokers, then render the consolidated portfolio with data quality."""
    brokers = [b.strip() for b in str(getattr(args, "brokers", "ibkr,etoro")).split(",") if b.strip()]
    sync_status = {}
    if not getattr(args, "skip_sync", False):
        for broker in brokers:
            progress.step(f"syncing broker snapshot: {broker}")
            broker_args = argparse.Namespace(
                brokers_command="sync",
                broker=broker,
                all_brokers=False,
                profile=getattr(args, "profile", None),
                output_format="json",
                output=None,
                portfolio=None,
                portfolio_id=getattr(args, "portfolio_id", "default"),
                base_currency=getattr(args, "base_currency", "EUR"),
                dry_run=False,
            )
            try:
                payload = json.loads(handle_brokers(broker_args))
            except Exception as exc:  # pylint: disable=broad-exception-caught
                sync_status[broker] = {"status": "error", "detail": str(exc)}
                continue
            sync_status[broker] = {"status": payload.get("status"), "accepted": payload.get("accepted"), "duplicates": payload.get("duplicates")}
    progress.step("consolidating broker accounts and computing portfolio")
    consolidated_path = _write_consolidated_temp(args)
    args.portfolio = str(consolidated_path)
    view_args = argparse.Namespace(**{**vars(args), "portfolio_command": "overview"})
    _handle_portfolio(view_args)


def _consolidated_portfolio(args) -> dict:
    """Consolidate every synced broker file for --latest without writing portfolio data to disk."""
    brokers = [b.strip() for b in str(getattr(args, "brokers", "ibkr,etoro")).split(",") if b.strip()]
    portfolio_id = getattr(args, "portfolio_id", "default") or "default"
    paths = _broker_portfolio_paths(brokers, portfolio_id)
    manual_path = resolve_portfolio_path(None, "manual", portfolio_id)
    if manual_path.is_file():
        paths.append(manual_path)
    try:
        return consolidate_paths(paths, base_currency=getattr(args, "base_currency", "EUR") or "EUR")
    except ConsolidationError as exc:
        raise EvidenceError(str(exc)) from None


def _portfolio_document_for_redflags(args) -> dict:
    """Load a computed portfolio overview, computing a canonical portfolio when needed."""
    document = load_portfolio(Path(args.portfolio)) if getattr(args, "portfolio", None) else _consolidated_portfolio(args)
    if "positions" in document:
        return document
    _attach_restricted_declarations(document, args)
    as_of_date = date.fromisoformat(str(args.as_of)[:10]) if getattr(args, "as_of", None) else None
    if not getattr(args, "portfolio_offline", False) and not document.get("fx_rates"):
        _auto_acquire_fx(document, as_of_date)
    return compute_portfolio(document, as_of=as_of_date)


def _portfolio_inputs(args, market_data: dict | None, analysis: dict | None = None):
    """Load raw portfolio + computed overview with market FX injected BEFORE accounting.

    Market prices/FX must be applied to the raw consolidated document (lots are in their
    trading/reporting currency) before ``compute_portfolio`` converts base-currency values.
    Injecting FX into an already-computed overview cannot recover lots excluded for missing FX.
    """
    raw = _portfolio_raw_for_redflags(args)
    if isinstance(raw, dict) and "positions" in raw and "totals" in raw:
        return raw, raw
    as_of_date = date.fromisoformat(str(getattr(args, "as_of", None))[:10]) if getattr(args, "as_of", None) else None
    offline = bool(getattr(args, "portfolio_offline", False)) or bool(getattr(args, "cached_only", False))
    raw_for_compute = inject_market_fx(raw, market_data) if market_data else raw
    if not offline and not raw_for_compute.get("fx_rates"):
        with contextlib.suppress(Exception):
            _auto_acquire_fx(raw_for_compute, as_of_date)
    computed = compute_portfolio(raw_for_compute, as_of=as_of_date, analysis_results=analysis or {}, market_data=market_data or None)
    return raw_for_compute, computed


def _portfolio_symbol_resolver(offline: bool):
    """Resolve broker-local issuer symbols to analyzable tickers (public identifiers only)."""
    if offline:
        return None
    from .redflags.issuer_resolution import make_resolver  # pylint: disable=import-outside-toplevel

    return make_resolver(allow_network=True)


def _handle_portfolio_identify(args) -> None:  # pylint: disable=too-many-locals
    """Resolve portfolio issuers to typed identifiers and validate potential SEC coverage (7.2F)."""
    from .redflags.international_coverage import (  # pylint: disable=import-outside-toplevel
        acquire_non_sec_statements,
        build_coverage_funnel,
        identify_portfolio_issuers,
        render_identification_text,
        validate_sec_reachability,
    )
    from .redflags.issuer_resolution import IssuerResolutionService  # pylint: disable=import-outside-toplevel
    from .redflags.portfolio_service import identification_http  # pylint: disable=import-outside-toplevel

    portfolio = _portfolio_document_for_redflags(args)
    cache_root = Path(getattr(args, "cache_dir", None) or ".cache/invest/analyze")
    resolver = IssuerResolutionService(http=None, cache=None) if getattr(args, "portfolio_offline", False) else IssuerResolutionService(http=identification_http(cache_root))
    identified = identify_portfolio_issuers(portfolio, resolver=resolver)
    validation = None
    if getattr(args, "validate", False) and not getattr(args, "portfolio_offline", False):
        validation = validate_sec_reachability(identified, http=identification_http(cache_root), as_of=getattr(args, "as_of", None))
    if getattr(args, "esef", False) and not getattr(args, "portfolio_offline", False):
        as_of_dt = None
        if getattr(args, "as_of", None):
            from datetime import datetime as _dt

            as_of_dt = _dt.fromisoformat(args.as_of).replace(tzinfo=UTC)
        identified["esef"] = acquire_non_sec_statements(identified, http=identification_http(cache_root), as_of=as_of_dt)
        if validation is not None:
            validation["esef"] = identified["esef"]
    if getattr(args, "funds", False) and not getattr(args, "portfolio_offline", False):
        from .portfolio.fund_holdings import acquire_fund_holdings  # pylint: disable=import-outside-toplevel

        fund_tickers = [{"ticker": r.get("symbol")} for r in identified.get("funds") or []]
        identified["funds_acquisition"] = acquire_fund_holdings(funds=fund_tickers, http=identification_http(cache_root), cache_dir=Path(cache_root))
    funnel = build_coverage_funnel(identified, validation)
    payload = {"as_of": identified.get("as_of"), "funnel": funnel, "identified": identified, "validation": validation}
    if getattr(args, "portfolio_format", "text") == "json":
        text = report_to_json(payload)
    else:
        text = render_identification_text(identified, validation)
        # Limitations: unresolved and non-SEC issuers, with values.
        if identified.get("unresolved"):
            text += "\nUnresolved (unassessed): " + ", ".join(f"{r.get('symbol')}" for r in identified.get("unresolved"))
        if identified.get("non_sec_equity"):
            text += "\nNon-SEC equity (local filing route): " + ", ".join(f"{r.get('symbol')}" for r in identified.get("non_sec_equity"))
    if getattr(args, "output", None):
        target = Path(args.output)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    sys.stdout.write(text if text.endswith("\n") else text + "\n")


def _handle_portfolio_redflags(args) -> None:  # pylint: disable=too-many-locals,too-many-statements,too-many-branches
    """Run the 7.2E portfolio red-flag, thesis, management or guidance report."""
    from .redflags.portfolio_service import (  # pylint: disable=import-outside-toplevel
        build_portfolio_report,
        public_report,
        render_portfolio_markdown,
        render_portfolio_text,
        write_portfolio_reports,
        write_portfolio_xlsx,
    )

    progress.step("loading portfolio and company research")
    portfolio = _portfolio_document_for_redflags(args)
    as_of_text = getattr(args, "as_of", None) or portfolio.get("as_of")
    cache_root = Path(args.cache_dir) if getattr(args, "cache_dir", None) else None
    ai_client = None
    budget = float(getattr(args, "budget_eur", 0.0) or 0.0) if getattr(args, "portfolio_ai", True) else 0.0
    if budget > 0:
        ai_client = OpenAIClient(api_key=env("OPENAI_API_KEY"), budget_eur=budget, cache_dir=(cache_root or Path(".cache/invest/analyze")) / "_ai_cache")
    progress.step("evaluating portfolio red flags, theses and guidance")
    report = build_portfolio_report(
        portfolio,
        analyses_dir=Path(args.analyses_dir),
        cache=cache_root,
        thesis_store=Path(args.thesis_file) if getattr(args, "thesis_file", None) else None,
        as_of=as_of_text,
        ai_client=ai_client,
        budget_eur=budget,
        skip_governance=not bool(getattr(args, "portfolio_governance", True)),
        offline=bool(getattr(args, "portfolio_offline", False)),
        max_workers=int(getattr(args, "max_workers", 4) or 4),
        resolve_ticker=_portfolio_symbol_resolver(getattr(args, "portfolio_offline", False)),
    )
    report["command"] = args.portfolio_command
    out_dir = Path(getattr(args, "out_dir", ".cache/redflags/portfolio") or ".cache/redflags/portfolio")
    progress.step("writing portfolio reports")
    paths = write_portfolio_reports(report, out_dir=out_dir)
    if getattr(args, "report", None):
        target = Path(args.report)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(render_portfolio_markdown(report), encoding="utf-8")
    if getattr(args, "json_output", None):
        target = Path(args.json_output)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(report_to_json(report), encoding="utf-8")
    if getattr(args, "xlsx_output", None):
        write_portfolio_xlsx(report, Path(args.xlsx_output))
    public = public_report(report)
    if args.output_format == "json":
        text = report_to_json(public)
    elif args.output_format == "markdown":
        text = render_portfolio_markdown(public)
    else:
        text = render_portfolio_text(public, view=args.portfolio_command)
    sys.stdout.write(text if text.endswith("\n") else text + "\n")
    sys.stderr.write(f"private portfolio reports written under {out_dir}: {', '.join(paths.values())}\n")


def _security_constraints(args) -> dict:
    """Load optional security-level constraint overrides (config JSON)."""
    if getattr(args, "config", None):
        return json.loads(Path(args.config).read_text(encoding="utf-8"))
    return {}


def _handle_portfolio_security(args) -> None:  # pylint: disable=too-many-locals,too-many-statements,too-many-branches
    """Run the 7.3 security optimization / rebalancing decision commands (read-only, private)."""
    from .portfolio.decision_engine import (  # pylint: disable=import-outside-toplevel
        DEFAULT_OUT_DIR,
        build_decision_report,
        public_report,
        render_decision_markdown,
        render_view_text,
        write_decision_reports,
    )

    view = args.portfolio_command
    progress.step(f"loading portfolio inputs for {view}")
    # Heavy market/company inputs are injected when a market-data file or analyses are supplied.
    market_data = load_market_data(args.market_data) if getattr(args, "market_data", None) else {}
    analysis = {}
    analysis_paths = []
    for item in getattr(args, "analysis_results", None) or []:
        p = Path(item)
        if p.is_dir():
            analysis_paths.extend(sorted(p.glob("*.json")))
        else:
            analysis_paths.append(p)
    if analysis_paths:
        analysis = load_analysis_results(analysis_paths)
    portfolio_for_compute, computed = _portfolio_inputs(args, market_data or None, analysis)
    portfolio = portfolio_for_compute
    as_of = getattr(args, "as_of", None) or (portfolio.get("as_of") if isinstance(portfolio, dict) else None) or (computed.get("as_of") if isinstance(computed, dict) else None)
    factor_analysis = None
    try:
        factor_analysis = economic_factor_exposure_analysis(computed, portfolio_for_compute, analysis, market_data or None)
    except Exception as exc:  # pylint: disable=broad-except
        sys.stderr.write(f"factor analysis unavailable: {type(exc).__name__}: {exc}\n")
    offline = bool(getattr(args, "portfolio_offline", False)) or bool(getattr(args, "cached_only", False))
    ai_client = None
    budget = float(getattr(args, "budget_eur", 0.0) or 0.0) if getattr(args, "portfolio_ai", True) else 0.0
    if budget > 0 and not offline:
        cache_root = Path(args.cache_dir) if getattr(args, "cache_dir", None) else Path(".cache/invest/analyze")
        ai_client = OpenAIClient(api_key=env("OPENAI_API_KEY"), budget_eur=budget, cache_dir=cache_root / "_ai_cache")
    constraints = _security_constraints(args)
    progress.step(f"running {view}: assessments, optimization and counterfactuals")
    report = build_decision_report(
        portfolio,
        computed,
        analyses_dir=Path(args.analyses_dir),
        cache=Path(args.cache_dir) if getattr(args, "cache_dir", None) else None,
        market_data=market_data or None,
        factor_analysis=factor_analysis,
        as_of=as_of,
        offline=offline,
        ai_client=ai_client,
        budget_eur=budget,
        constraints=constraints,
        contributions=float(getattr(args, "contributions", 0.0) or 0.0),
        withdrawals=float(getattr(args, "withdrawals", 0.0) or 0.0),
        contributions_only=bool(getattr(args, "contributions_only", False)),
        no_sales=bool(getattr(args, "no_sales", False)),
        high_confidence_only=bool(getattr(args, "high_confidence_only", False)),
        what_if=bool(getattr(args, "what_if", False)),
        brokers=[b.strip() for b in str(getattr(args, "brokers", "ibkr,etoro")).split(",") if b.strip()],
        jurisdiction=getattr(args, "jurisdiction", "LU") or "LU",
        inflation=float(getattr(args, "inflation", 0.02) or 0.0),
        review_decisions_path=Path(args.review_decisions) if getattr(args, "review_decisions", None) else None,
        strategic_allocation=json.loads(Path(args.strategic_allocation).read_text(encoding="utf-8")) if getattr(args, "strategic_allocation", None) else None,
        mode=getattr(args, "mode", None),
        stress_correlation=getattr(args, "stress_correlation", None),
    )
    report["command"] = view
    report["view"] = view
    out_dir = Path(getattr(args, "out_dir", DEFAULT_OUT_DIR) or DEFAULT_OUT_DIR)
    paths = write_decision_reports(report, out_dir=out_dir, view=view)
    output_format = getattr(args, "security_format", "text") or "text"
    if output_format == "json":
        text = report_to_json(report)
    elif output_format == "markdown":
        text = render_decision_markdown(report, view=view) if view in {"decision-report", "rebalance"} else render_view_text(report, view)
    else:
        text = render_view_text(report, view)
    target = getattr(args, "output", None)
    if target:
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        Path(target).write_text(text, encoding="utf-8")
    sys.stdout.write(text if text.endswith("\n") else text + "\n")
    sys.stderr.write(f"private 7.3 reports written under {out_dir}: {', '.join(paths.values())}\n")
    _ = public_report  # available for future console-only aggregate rendering


def _handle_portfolio_analyze(args) -> None:  # pylint: disable=too-many-locals,too-many-statements,too-many-branches
    """Run the unified Milestone 7.4 integrated portfolio analysis (private, read-only)."""
    from .portfolio.decision_engine import DEFAULT_OUT_DIR  # pylint: disable=import-outside-toplevel
    from .portfolio.integrated import (  # pylint: disable=import-outside-toplevel
        build_integrated_analysis,
        export_integrated_report,
        write_integrated_reports,
    )

    progress.step("loading portfolio inputs, market data and analyses")
    market_data = load_market_data(args.market_data) if getattr(args, "market_data", None) else {}
    analysis = {}
    analysis_paths = []
    for item in getattr(args, "analysis_results", None) or []:
        path = Path(item)
        if path.is_dir():
            analysis_paths.extend(sorted(path.glob("*.json")))
        else:
            analysis_paths.append(path)
    if analysis_paths:
        analysis = load_analysis_results(analysis_paths)
    portfolio, computed = _portfolio_inputs(args, market_data or None, analysis)
    portfolio_for_compute = portfolio
    progress.step("computing economic factor exposures")
    as_of = getattr(args, "as_of", None) or (portfolio.get("as_of") if isinstance(portfolio, dict) else None) or (computed.get("as_of") if isinstance(computed, dict) else None)
    factor_analysis = None
    try:
        factor_analysis = economic_factor_exposure_analysis(computed, portfolio_for_compute, analysis, market_data or None)
    except Exception as exc:  # pylint: disable=broad-except
        sys.stderr.write(f"factor analysis unavailable: {type(exc).__name__}: {exc}\n")
    offline = bool(getattr(args, "portfolio_offline", False)) or bool(getattr(args, "cached_only", False))
    budget = float(getattr(args, "budget_eur", 0.0) or 0.0)
    ai_client = None
    if budget > 0 and getattr(args, "portfolio_ai", True) and not offline:
        cache_root = Path(args.cache_dir) if getattr(args, "cache_dir", None) else Path(".cache/invest/analyze")
        ai_client = OpenAIClient(api_key=env("OPENAI_API_KEY"), budget_eur=budget, cache_dir=cache_root / "_ai_cache")
    constraints = _security_constraints(args)
    strategic_allocation = json.loads(Path(args.strategic_allocation).read_text(encoding="utf-8")) if getattr(args, "strategic_allocation", None) else None
    user_target = json.loads(Path(args.user_target).read_text(encoding="utf-8")) if getattr(args, "user_target", None) else None
    risk_config = json.loads(Path(args.risk_config).read_text(encoding="utf-8")) if getattr(args, "risk_config", None) else None
    refresh_list = None
    if getattr(args, "refresh_tickers", None):
        refresh_list = [item.strip() for item in str(args.refresh_tickers).split(",") if item.strip()]
    out_dir = Path(getattr(args, "out_dir", DEFAULT_OUT_DIR) or DEFAULT_OUT_DIR)
    state_path = Path(args.state_path) if getattr(args, "state_path", None) else out_dir / "research-state.json"
    research_budget = getattr(args, "research_budget_eur", None)
    if research_budget is None:
        research_budget = budget if budget > 0 and not offline else 0.0
    progress.step("building integrated analysis")
    report = build_integrated_analysis(
        portfolio,
        computed,
        analyses_dir=Path(args.analyses_dir),
        cache=Path(args.cache_dir) if getattr(args, "cache_dir", None) else None,
        market_data=market_data or None,
        factor_analysis=factor_analysis,
        as_of=as_of,
        offline=offline,
        ai_client=ai_client,
        budget_eur=budget,
        research_budget_eur=float(research_budget or 0.0),
        research_depth=getattr(args, "research_depth", "auto") or "auto",
        refresh_tickers=refresh_list,
        refresh_missing=bool(getattr(args, "refresh_missing", False)),
        force_refresh=bool(getattr(args, "refresh_all", False)),
        estimate_only=bool(getattr(args, "estimate_only", False)),
        state_path=state_path,
        scenarios=getattr(args, "scenario", None),
        risk_config=risk_config,
        analysis_results=analysis or None,
        constraints=constraints,
        contributions=float(getattr(args, "contributions", 0.0) or 0.0),
        withdrawals=float(getattr(args, "withdrawals", 0.0) or 0.0),
        contributions_only=bool(getattr(args, "contributions_only", False)),
        no_sales=bool(getattr(args, "no_sales", False)),
        high_confidence_only=bool(getattr(args, "high_confidence_only", False)),
        what_if=bool(getattr(args, "what_if", False)),
        brokers=[b.strip() for b in str(getattr(args, "brokers", "ibkr,etoro")).split(",") if b.strip()],
        jurisdiction=getattr(args, "jurisdiction", "LU") or "LU",
        inflation=float(getattr(args, "inflation", 0.02) or 0.0),
        review_decisions_path=Path(args.review_decisions) if getattr(args, "review_decisions", None) else None,
        strategic_allocation=strategic_allocation,
        mode=getattr(args, "mode", None),
        stress_correlation=getattr(args, "stress_correlation", None),
        user_target=user_target,
    )
    progress.step("writing private integrated reports")
    output_format = str(getattr(args, "portfolio_format", "text") or "text").casefold()
    written: list[tuple[str, Path]] = []

    def _record_output(label: str, path: Path) -> None:
        resolved = path.resolve()
        if not any(existing.resolve() == resolved for _, existing in written):
            written.append((label, path))

    paths = write_integrated_reports(report, out_dir=out_dir, formats=("json", "md", "xlsx", "html"))
    for key, label in (("md", "Markdown"), ("html", "HTML"), ("json", "JSON"), ("xlsx", "Excel")):
        if key in paths:
            _record_output(label, Path(paths[key]))

    report_arg = getattr(args, "report", None)
    html_arg = getattr(args, "html", None)
    format_labels = {
        "json": "JSON",
        "markdown": "Markdown",
        "md": "Markdown",
        "xlsx": "Excel",
        "excel": "Excel",
        "html": "HTML",
        "htm": "HTML",
        "text": "Text",
        "txt": "Text",
    }
    report_path = Path(report_arg) if report_arg else None
    report_fmt = None
    if report_path is not None:
        report_fmt = report_path.suffix.lstrip(".").casefold() or output_format
        export_integrated_report(report, report_path, report_fmt)
        _record_output(f"Report ({format_labels.get(report_fmt, report_fmt)})", report_path)
    html_path = Path(html_arg) if html_arg else None
    if html_path is None and report_path is not None and report_fmt in {"md", "markdown"}:
        html_path = report_path.with_suffix(".html")
    if html_path is not None:
        export_integrated_report(report, html_path, "html")
        _record_output("HTML (report)", html_path)

    target = getattr(args, "output", None)
    if target:
        output_export_format = {
            "json": "json",
            "markdown": "md",
            "md": "md",
            "xlsx": "xlsx",
            "excel": "xlsx",
            "html": "html",
            "htm": "html",
        }.get(output_format, "text")
        export_integrated_report(report, target, output_export_format)
        _record_output(f"Output ({format_labels.get(output_export_format, output_export_format)})", Path(target))

    if output_format == "json":
        text = report_to_json(report)
        sys.stdout.write(text if text.endswith("\n") else text + "\n")
    else:
        _print_report_output_paths(written)


def _portfolio_raw_for_redflags(args) -> dict:
    """Return the raw consolidated portfolio document (not the computed overview).

    Restricted/frozen/inaccessible declarations are attached here so every integrated
    analysis path (not only the legacy overview command) preserves accounting NAV while
    excluding acknowledged restricted assets from investable/research denominators.
    """
    raw = load_portfolio(Path(args.portfolio)) if getattr(args, "portfolio", None) else _consolidated_portfolio(args)
    if isinstance(raw, dict) and not ("positions" in raw and "totals" in raw):
        _attach_restricted_declarations(raw, args)
    return raw


def _handle_portfolio(args) -> None:  # pylint: disable=too-many-branches,too-many-statements,too-many-return-statements
    """Read-only portfolio import, validation, overview and exposure/inventory views."""
    command = args.portfolio_command
    if command in {"news", "events", "event-thesis-changes"}:
        _handle_portfolio_event_command(args, "thesis-changes" if command == "event-thesis-changes" else command)
        return
    if command == "thesis-changes" and getattr(args, "event_driven", False):
        _handle_portfolio_event_command(args, "thesis-changes")
        return
    if command in {"red-flags", "thesis-changes", "management", "guidance-history"}:
        _handle_portfolio_redflags(args)
        return
    if command == "analyze":
        _handle_portfolio_analyze(args)
        return
    if command in SECURITY_COMMANDS:
        _handle_portfolio_security(args)
        return
    if command == "identify":
        _handle_portfolio_identify(args)
        return
    if command == "asset":
        _handle_asset(args)
        return
    if command == "refresh":
        _handle_portfolio_refresh(args)
        return
    progress.step(f"loading portfolio inputs for {command}")
    if getattr(args, "latest", False):
        consolidated_path = _write_consolidated_temp(args)
        args.portfolio = str(consolidated_path)
    elif not getattr(args, "portfolio", None):
        raise EvidenceError("provide --portfolio or --latest")
    portfolio_path = Path(args.portfolio)
    as_of = date.fromisoformat(args.as_of[:10]) if getattr(args, "as_of", None) else None
    if command == "import":
        source = Path(args.file)
        if not source.exists():
            raise EvidenceError(f"statement file not found: {source}")
        existing = load_portfolio(portfolio_path) if portfolio_path.exists() else new_portfolio(base_currency=args.base_currency, portfolio_id=args.portfolio_id)
        parsed = parse_statement(
            source,
            broker=args.broker,
            base_currency=args.base_currency,
            account_id=args.account,
            statement_date=getattr(args, "statement_date", None),
            as_of=as_of,
        )
        fx_rates = None
        if args.fx_rates:
            fx_payload = json.loads(Path(args.fx_rates).read_text(encoding="utf-8"))
            fx_rates = fx_payload
        merge_fx_rates(existing, fx_rates)
        merge_result = merge_import(existing, parsed, fx_rates=fx_rates, as_of=as_of)
        save_portfolio(existing, portfolio_path)
        computed = compute_portfolio(existing, as_of=as_of)
        payload = {
            "import": merge_result,
            "portfolio_path": str(portfolio_path),
            "overview": computed.get("totals"),
            "broker_reconciliation": computed.get("broker_reconciliation"),
            "data_quality": computed.get("data_quality"),
        }
        if getattr(args, "portfolio_format", "text") == "json":
            text = report_to_json(payload)
        else:
            text = f"Imported {parsed.get('broker')} {source.name}: {merge_result}\nPortfolio saved to {portfolio_path}\n" + render_portfolio_view(computed, "overview")
        if getattr(args, "output", None):
            Path(args.output).parent.mkdir(parents=True, exist_ok=True)
            Path(args.output).write_text(text, encoding="utf-8")
        print(text)
        return
    if not portfolio_path.exists():
        raise EvidenceError(f"portfolio file not found: {portfolio_path} (run 'invest portfolio import' first)")
    portfolio = load_portfolio(portfolio_path)
    fx_path = getattr(args, "fx_rates", None)
    if fx_path:
        fx_payload = json.loads(Path(fx_path).read_text(encoding="utf-8"))
        merge_fx_rates(portfolio, fx_payload)
    elif not portfolio.get("fx_rates"):
        _auto_acquire_fx(portfolio, as_of)
    analysis_paths = []
    for item in getattr(args, "analysis_results", None) or []:
        p = Path(item)
        if p.is_dir():
            analysis_paths.extend(sorted(p.glob("*.json")))
        else:
            analysis_paths.append(p)
    analysis = load_analysis_results(analysis_paths)
    risk_commands = {"risk", "correlations", "stress", "factors", "liquidity", "performance", "risk-report", "readiness", "nav-bridge", "lookthrough"}
    _attach_restricted_declarations(portfolio, args)
    market_data = load_market_data(args.market_data) if getattr(args, "market_data", None) else {}
    if market_data and market_data.get("source") == "auto_provider_matrix":
        # Real public provider series (prices/FX/benchmark) acquired into the risk engine.
        market_data.setdefault("data_classification", "real_market_data_public_source")
    _apply_classification_inputs(portfolio, market_data, analysis)
    config = {}
    if getattr(args, "config", None):
        config = load_stress_config(args.config)
    for key, attr in (
        ("observation_window", "window"),
        ("confidence_level", "confidence"),
        ("rolling_window", "rolling_window"),
        ("data_frequency", "frequency"),
        ("min_tail_observations", "min_tail_observations"),
    ):
        if getattr(args, attr, None) is not None:
            config[key] = getattr(args, attr)
    progress.step("computing portfolio accounting and exposures")
    portfolio_for_compute = inject_market_fx(portfolio, market_data) if market_data else portfolio
    computed = compute_portfolio(
        portfolio_for_compute,
        as_of=as_of,
        analysis_results=analysis,
        market_data=market_data or None,
        tolerance=getattr(args, "tolerance", 1.0),
    )
    allocation_commands = {"policy", "assumptions", "strategic-allocation", "tactical-allocation", "allocation-compare", "allocation-stress", "allocation-report"}
    if command in allocation_commands:
        _handle_allocation(command, args, portfolio, computed, market_data, analysis)
        return
    if command == "lookthrough":
        as_of_date = date.fromisoformat(computed.get("as_of")[:10]) if computed.get("as_of") else date.today()
        if market_data:
            portfolio_for_compute = inject_market_fx(portfolio, market_data)
            computed = compute_portfolio(portfolio_for_compute, as_of=as_of_date, analysis_results=analysis, market_data=market_data)
        payload = _lookthrough_payload(computed, portfolio)
        text = report_to_json(payload) if getattr(args, "portfolio_format", "text") == "json" else render_lookthrough_text(payload)
        _write_output(text, getattr(args, "output", None))
        print(text)
        return
    if command == "nav-bridge":
        as_of_date = date.fromisoformat(computed.get("as_of")[:10]) if computed.get("as_of") else date.today()
        broker_computed = compute_portfolio(portfolio, as_of=as_of_date, analysis_results=analysis, tolerance=getattr(args, "tolerance", 1.0))
        if not market_data:
            resolved = _auto_acquire_market_data(portfolio, as_of_date, fx_provider=getattr(args, "fx_provider", None) or "yahoo")
            if resolved:
                market_data = resolved
                computed = compute_portfolio(inject_market_fx(portfolio, market_data), as_of=as_of_date, analysis_results=analysis, market_data=market_data, tolerance=getattr(args, "tolerance", 1.0))
        restricted_ids = {row.get("instrument_id") for row in ((computed.get("restricted_assets") or {}).get("restricted_positions") or [])}
        bridge = build_nav_bridge(broker_computed, computed, market_data, as_of=as_of_date, restricted_instrument_ids=restricted_ids)
        text = report_to_json(bridge) if getattr(args, "portfolio_format", "text") == "json" else render_nav_bridge_text(bridge)
        _write_output(text, getattr(args, "output", None))
        print(text)
        return
    if command in risk_commands:
        progress.step(f"running {command} analysis")
        as_of_date = date.fromisoformat(computed.get("as_of")[:10]) if computed.get("as_of") else date.today()
        scenario_list = None
        if getattr(args, "scenario", None):
            scenario_list = []
            for raw in args.scenario:
                scenario_list.extend([part.strip() for part in str(raw).split(",") if part.strip()])
        if command == "performance":
            payload = performance_analysis(portfolio_for_compute, computed, market_data, as_of=as_of_date, config=config)
            text = (
                report_to_json(payload)
                if getattr(args, "portfolio_format", "text") == "json"
                else render_risk_markdown(
                    {
                        "portfolio_id": computed.get("portfolio_id"),
                        "as_of": computed.get("as_of"),
                        "base_currency": computed.get("base_currency"),
                        "overview": {"totals": computed.get("totals")},
                        "performance": payload,
                        "risk": payload.get("risk"),
                    }
                )
            )
        elif command == "risk":
            perf = performance_analysis(portfolio_for_compute, computed, market_data, as_of=as_of_date, config=config)
            corr = market_risk_correlation_analysis(computed, market_data, as_of=as_of_date, config=config)
            payload = {
                "overview": {"totals": computed.get("totals")},
                "risk_metrics": perf.get("risk"),
                "performance": {k: perf.get(k) for k in ("performance_basis", "time_weighted_return", "money_weighted_return_xirr", "benchmark_total_return", "excess_return_vs_benchmark")},
                "correlations": corr,
                "coverage": perf.get("coverage"),
            }
            text = (
                report_to_json(payload)
                if getattr(args, "portfolio_format", "text") == "json"
                else render_risk_markdown(
                    {
                        "portfolio_id": computed.get("portfolio_id"),
                        "as_of": computed.get("as_of"),
                        "base_currency": computed.get("base_currency"),
                        "overview": {"totals": computed.get("totals")},
                        "performance": perf,
                        "risk": perf.get("risk"),
                        "correlations": corr,
                        "factors": {},
                        "stress": {},
                        "liquidity": {},
                    }
                )
            )
        elif command == "correlations":
            payload = market_risk_correlation_analysis(computed, market_data, as_of=as_of_date, config=config)
            text = (
                report_to_json(payload)
                if getattr(args, "portfolio_format", "text") == "json"
                else render_risk_markdown(
                    {
                        "portfolio_id": computed.get("portfolio_id"),
                        "as_of": computed.get("as_of"),
                        "base_currency": computed.get("base_currency"),
                        "overview": {"totals": computed.get("totals")},
                        "performance": {},
                        "risk": {},
                        "correlations": payload,
                        "factors": {},
                        "stress": {},
                        "liquidity": {},
                    }
                )
            )
        elif command == "stress":
            payload = stress_test(computed, portfolio_for_compute, market_data, scenario_names=scenario_list, analysis_results=analysis, config=config, as_of=as_of_date)
            text = (
                report_to_json(payload)
                if getattr(args, "portfolio_format", "text") == "json"
                else render_risk_markdown(
                    {
                        "portfolio_id": computed.get("portfolio_id"),
                        "as_of": computed.get("as_of"),
                        "base_currency": computed.get("base_currency"),
                        "overview": {"totals": computed.get("totals")},
                        "performance": {},
                        "risk": {},
                        "correlations": {},
                        "factors": {},
                        "stress": payload,
                        "liquidity": {},
                    }
                )
            )
        elif command == "factors":
            payload = economic_factor_exposure_analysis(computed, portfolio_for_compute, analysis, market_data, config=config)
            text = (
                report_to_json(payload)
                if getattr(args, "portfolio_format", "text") == "json"
                else render_risk_markdown(
                    {
                        "portfolio_id": computed.get("portfolio_id"),
                        "as_of": computed.get("as_of"),
                        "base_currency": computed.get("base_currency"),
                        "overview": {"totals": computed.get("totals")},
                        "performance": {},
                        "risk": {},
                        "correlations": {},
                        "factors": payload,
                        "stress": {},
                        "liquidity": {},
                    }
                )
            )
        elif command == "liquidity":
            stress_payload = None
            if scenario_list:
                stress_payload = stress_test(computed, portfolio_for_compute, market_data, scenario_names=scenario_list, analysis_results=analysis, config=config, as_of=as_of_date)
            payload = liquidity_analysis(computed, portfolio_for_compute, market_data, config=config, stress_result=stress_payload, scenario_name=scenario_list[0] if scenario_list else None)
            text = (
                report_to_json(payload)
                if getattr(args, "portfolio_format", "text") == "json"
                else render_risk_markdown(
                    {
                        "portfolio_id": computed.get("portfolio_id"),
                        "as_of": computed.get("as_of"),
                        "base_currency": computed.get("base_currency"),
                        "overview": {"totals": computed.get("totals")},
                        "performance": {},
                        "risk": {},
                        "correlations": {},
                        "factors": {},
                        "stress": {},
                        "liquidity": payload,
                    }
                )
            )
        else:  # risk-report or readiness
            report = build_full_risk_report(portfolio_for_compute, computed, market_data, analysis, config=config, as_of=as_of_date, stress_scenarios=scenario_list)
            if getattr(args, "visualizations_dir", None):
                vis_dir = Path(args.visualizations_dir)
                vis_dir.mkdir(parents=True, exist_ok=True)
                for filename, content in visualizations_svg(report).items():
                    (vis_dir / filename).write_text(content, encoding="utf-8")
            if getattr(args, "xlsx", None):
                write_risk_excel(report, Path(args.xlsx))
            if getattr(args, "report", None):
                Path(args.report).parent.mkdir(parents=True, exist_ok=True)
                Path(args.report).write_text(render_risk_markdown(report, visualizations_dir=args.visualizations_dir), encoding="utf-8")
            payload = report
            if command == "readiness":
                readiness = report.get("allocation_readiness") or {}
                payload = readiness
                if getattr(args, "portfolio_format", "text") == "json":
                    text = report_to_json(readiness)
                else:
                    lines = ["Allocation readiness audit"]
                    lines.append(f"data: {readiness.get('data_quality')}")
                    acov = (report.get("factors") or {}).get("analysis_coverage") or {}
                    lines.append(
                        "nav_coverage: validated_analysis_nav_share="
                        f"{acov.get('validated_analysis_nav_share')} market_data_real="
                        f"{readiness.get('data_quality', {}).get('data_is_real_observed')} "
                        f"observations={(report.get('performance') or {}).get('coverage', {}).get('observations')}"
                    )
                    for name, entry in (readiness.get("statuses") or {}).items():
                        lines.append(
                            f"- {name}: status={entry.get('status')} decision_use={entry.get('eligible_for_decision_use')} "
                            f"blocking={entry.get('blocking_codes')} conditions={entry.get('condition_codes')}"
                        )
                    text = "\n".join(lines) + "\n"
            else:
                text = report_to_json(payload) if getattr(args, "portfolio_format", "text") == "json" else render_risk_markdown(report, visualizations_dir=getattr(args, "visualizations_dir", None))
        if getattr(args, "output", None):
            Path(args.output).parent.mkdir(parents=True, exist_ok=True)
            if getattr(args, "portfolio_format", "text") == "json" or command == "risk-report":
                Path(args.output).write_text(report_to_json(payload), encoding="utf-8")
            else:
                Path(args.output).write_text(text, encoding="utf-8")
        print(text)
        return
    text = report_to_json(computed) if getattr(args, "portfolio_format", "text") == "json" else render_portfolio_view(computed, command)
    if getattr(args, "output", None):
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(text, encoding="utf-8")
    print(text)


def _resolve_analyze_cache_dirs(args) -> tuple[Path, Path]:
    """Resolve the (evidence, AI) cache directories for `invest analyze`.

    Persistent, freshness-aware caching is the default for reusable research/provider data:
    - explicit ``--cache-dir DIR``: use that dir (isolated experiments / shared dev cache);
    - ``--refresh``: fresh temporary dir (cold experiment; never mutates the persistent cache);
    - otherwise: ``<cache>/analyze`` (reused across runs; freshness per provider decides what is refetched,
      so a price refresh does not invalidate stable filings/research cached under other request keys).
    ``--no-ai-cache`` uses a temporary AI-response cache (fresh provider calls) while keeping evidence reuse.
    """
    if args.refresh:
        base = Path(tempfile.mkdtemp(prefix="invest_refresh_analyze_"))
    elif args.cache_dir:
        base = Path(args.cache_dir)
    else:
        base = Path(_default_cache_dir()) / "analyze"
    base.mkdir(parents=True, exist_ok=True)
    ai_cache = Path(tempfile.mkdtemp(prefix="invest_ai_nocache_")) if getattr(args, "no_ai_cache", False) else base / "_ai_cache"
    ai_cache.mkdir(parents=True, exist_ok=True)
    return base, ai_cache


def _analyze_result_cache_root(args, base_cache: Path, usage_root: Path) -> Path | None:
    """Resolve the AI result-cache root for `invest analyze` (isolated from the persistent cache on demand).

    - ``--refresh``: ``None`` (cold AI experiment; no result-cache reuse and nothing persisted);
    - explicit ``--cache-dir``: ``base_cache`` (the experiment's own result cache);
    - default persistent cache: ``usage_root`` (shared with the persistent usage ledger).
    """
    if getattr(args, "refresh", False):
        return None
    if getattr(args, "cache_dir", None):
        return base_cache
    return usage_root


def _handle_analyze(args) -> None:
    """Run unified generic research and valuation for one or more arbitrary tickers."""
    run_started = time.monotonic()
    tickers = []
    for raw in args.ticker:
        tickers.extend([item.strip().upper() for item in raw.split(",") if item.strip()])
    if not tickers:
        raise ValueError("at least one ticker is required")
    offline_requested = bool(getattr(args, "offline", False)) or str(os.environ.get("INVEST_OFFLINE", "")).strip().lower() in {"1", "true", "yes", "on"}
    if offline_requested:
        os.environ["INVEST_OFFLINE"] = "1"
    if getattr(args, "estimate_only", False):
        from .ai.cli import _render_estimate, estimate_ticker

        for ticker in tickers:
            print(_render_estimate(estimate_ticker(ticker, args.research_depth, usage_root=Path(_default_cache_dir()))))
        return 0
    as_of = None if args.as_of is None else parse_statements_iso(args.as_of)
    base_cache, ai_cache = _resolve_analyze_cache_dirs(args)
    ai_http = CachedHttpClient(cache_dir=ai_cache, user_agent=sec_user_agent(), min_interval_seconds=0.0)
    usage_root = Path(_default_cache_dir())
    # Result-cache isolation: --refresh is a cold AI experiment (no reuse, nothing persisted); an explicit
    # --cache-dir keeps its AI result cache inside that experiment dir; the default persistent cache shares
    # the global result cache with the usage ledger.
    result_cache_root = _analyze_result_cache_root(args, base_cache, usage_root)
    ai_client = OpenAIClient(
        api_key=env("OPENAI_API_KEY"),
        budget_eur=args.budget_eur,
        http=ai_http,
        cache_dir=ai_cache,
        usage_root=usage_root,
        result_cache_root=result_cache_root,
        max_calls=getattr(args, "max_ai_calls", None),
    )
    ai_client.as_of_cutoff = as_of.isoformat() if as_of is not None else None
    if getattr(args, "no_ai_cache", False) or args.refresh:
        ai_client.use_result_cache = False
    stability_tickers = [item.strip().upper() for item in (args.stability_tickers or "").split(",") if item.strip()]
    refresh_tickers = {item.strip().upper() for item in (getattr(args, "refresh_tickers", None) or "").split(",") if item.strip()}
    if args.stability_runs > 1 and not stability_tickers:
        stability_tickers = tickers[:3]
    progress.info(f"research depth={args.research_depth}, budget EUR {args.budget_eur:.2f}, offline={offline_requested}, tickers={len(tickers)}")
    results = []
    errors = []
    for index, ticker in enumerate(tickers, start=1):
        # Selective refresh: acquire the ticker into a fresh scope (outside the persistent cache), then merge
        # the refreshed responses into the canonical ticker dir on success; other tickers' caches untouched.
        selective_refresh = ticker in refresh_tickers and not args.refresh
        ticker_cache = Path(tempfile.mkdtemp(prefix=f"invest_refresh_{ticker.lower()}_")) if selective_refresh else base_cache / ticker.lower()
        with progress.task(f"{ticker} ({index}/{len(tickers)})", detail="selective refresh" if selective_refresh else None) as task:
            try:
                result = analyze_ticker(
                    ticker,
                    exchange=args.exchange,
                    as_of=as_of,
                    reporting_currency=args.reporting_currency,
                    research_depth=args.research_depth,
                    budget_eur=args.budget_eur,
                    refresh=False,
                    cache_dir=ticker_cache,
                    ai_client=ai_client,
                    stability_runs=args.stability_runs if ticker in stability_tickers else 0,
                    stability_budget_eur=args.stability_budget,
                )
                results.append(result)
                if selective_refresh:
                    with contextlib.suppress(OSError):
                        shutil.copytree(ticker_cache, base_cache / ticker.lower(), dirs_exist_ok=True)
            except (ValidationError, ProviderError, EvidenceError, ValueError, KeyError, OSError) as exc:
                task.fail(exc)
                errors.append({"ticker": ticker, "error": f"{type(exc).__name__}: {exc}"})
            finally:
                if selective_refresh:
                    shutil.rmtree(ticker_cache, ignore_errors=True)
    progress.step("aggregating results, usage and report outputs")
    usage = ai_client.usage_summary()
    stability_calls = 0
    stability_cost_eur = 0.0
    for result in results:
        stability = result.get("ai_stability") or {}
        for run in stability.get("runs", []):
            stability_calls += int((run.get("usage") or {}).get("calls", 0) or 0)
            stability_cost_eur += float((run.get("usage") or {}).get("estimated_cost_eur", 0.0) or 0.0)
    statuses = [(result.get("analysis_status") or {}).get("status") for result in results]
    if not results:
        run_status = "failed"
    elif all(status == "complete" for status in statuses):
        run_status = "complete"
    elif any(status in {"partial", "refused", None} for status in statuses) or errors:
        run_status = "partial"
    else:
        run_status = "complete"
    exit_code = {"complete": 0, "partial": 1, "failed": 2}.get(run_status, 1)
    report = {
        "mode": "unified_generic_analysis_report",
        "run_status": run_status,
        "as_of": results[0]["as_of"] if results else (iso_utc(as_of) if as_of else None),
        "tickers": tickers,
        "results": results,
        "errors": errors,
        "comparison_table": render_comparison_table(results),
        "shared_factor_reuse_verification": shared_factor_reuse_summary(results),
        "ai_usage_main": usage,
        "ai_usage_stability": {"calls": stability_calls, "estimated_cost_eur": round(stability_cost_eur, 6)},
        "ai_usage_total": {"calls": int(usage.get("calls", 0)) + stability_calls, "estimated_cost_eur": round(float(usage.get("estimated_cost_eur", 0.0)) + stability_cost_eur, 6)},
        "ai_efficiency": {
            "calls": int(usage.get("calls", 0)),
            "calls_avoided_local_cache": int(usage.get("local_cache_calls", 0)),
            "input_tokens": int(usage.get("input_tokens", 0)),
            "cached_input_tokens": int(usage.get("cached_input_tokens", 0)),
            "cached_input_share": usage.get("cached_input_share", 0.0),
            "output_tokens": int(usage.get("output_tokens", 0)),
            "reasoning_tokens": int(usage.get("reasoning_tokens", 0)),
            "estimated_cost_eur": usage.get("estimated_cost_eur", 0.0),
            "local_cache_savings_eur": usage.get("local_cache_savings_eur", 0.0),
            "provider_prompt_cache_calls": int(usage.get("provider_prompt_cache_calls", 0)),
            "budget_eur": args.budget_eur,
            "budget_remaining_eur": round(float(args.budget_eur) - float(usage.get("estimated_cost_eur", 0.0)), 6),
            "expensive_stages": _top_stages(usage.get("call_records") or []),
            "duration_seconds": round(time.monotonic() - run_started, 3),
        },
        "budget_eur": args.budget_eur,
        "cache_root": str(base_cache),
        "refresh": bool(args.refresh),
        "refresh_tickers": sorted(refresh_tickers),
        "research_depth": args.research_depth,
    }
    progress.step("writing Markdown/HTML/JSON reports")
    markdown = render_analysis_markdown(results, errors)
    report_paths = _write_analyze_reports(args, tickers, report, markdown, errors)
    if args.analyze_format == "json":
        print(report_to_json(report))
    else:
        _print_report_links(report_paths)
        if errors:
            print("\n## Run errors\n" + json.dumps(errors, indent=2))
    return exit_code


def _handle_valuation_stock(args) -> None:
    """Run genuine generic cold-cache valuations for arbitrary SEC-supported tickers."""
    tickers = [item.strip() for item in args.ticker.split(",") if item.strip()]
    if not tickers:
        raise ValueError("--ticker must contain at least one ticker")
    as_of = None if args.as_of is None else parse_statements_iso(args.as_of)
    progress.step(f"running stock valuation for {', '.join(tickers)}")
    report = run_stock_valuation_report(
        tickers,
        as_of=as_of,
        cache_root=Path(args.cache_dir) if args.cache_dir else None,
        budget_eur=args.budget_eur,
    )
    payload = report_to_json(report) if args.stock_format == "json" else render_stock_valuation_text(report)
    _write_output(payload, args.output)


def _handle_valuation_templates(args) -> None:
    """List versioned valuation templates."""
    specs = build_template_registry().specs()
    payload = report_to_json({"library_version": "valuation-templates-v1", "templates": specs}) if args.format == "json" else render_valuation_templates_text(specs)
    _write_output(payload, args.output)


def _load_redflag_context(args) -> dict:
    """Load a normalized red-flag context: --context (replay) or automatic company analysis.

    Ordinary company analysis must not require a hand-prepared ``--context`` file. Without one,
    the production adapter reuses cached/acquired company research; ``--offline`` forbids the
    network and ``--no-governance`` skips filing acquisition.
    """
    if getattr(args, "context", None):
        payload = json.loads(Path(args.context).read_text(encoding="utf-8"))
        payload.setdefault("issuer_id", args.ticker)
        return payload
    from .redflags.context_builder import payload_for_cli  # pylint: disable=import-outside-toplevel

    as_of = None
    if getattr(args, "as_of", None):
        as_of = datetime.fromisoformat(args.as_of)
    payload = payload_for_cli(
        args.ticker,
        context_path=None,
        cache_dir=Path(args.cache_dir) if getattr(args, "cache_dir", None) else None,
        as_of=as_of,
        allow_live=not getattr(args, "redflag_offline", False),
        governance=bool(getattr(args, "redflag_governance", True)),
        ai=bool(getattr(args, "redflag_ai", True)),
        budget_eur=float(getattr(args, "budget_eur", 0.75)),
    )
    payload.setdefault("issuer_id", args.ticker)
    return payload


def _handle_redflags(args) -> None:
    """Handle red-flags / management / guidance-history / capital-allocation commands (7.2E)."""
    from .redflags.service import render_markdown, render_text, run_red_flags  # pylint: disable=import-outside-toplevel

    progress.step("loading company research and red-flag context")
    payload = _load_redflag_context(args)
    category = None
    if args.command == "management":
        category = "management_and_governance"
    elif args.command == "capital-allocation":
        category = "capital_allocation"
    elif args.command == "guidance-history":
        category = "guidance_and_promises"
    progress.step(f"running {args.command} rules and ledger analysis")
    result = run_red_flags(payload, category_filter=category)
    progress.step("rendering report output")
    if args.command == "guidance-history":
        text = json.dumps(result.get("ledger") or {"commitments": []}, indent=2) if args.output_format == "json" else _render_ledger_text(result.get("ledger"))
    elif args.output_format == "json":
        serializable = {k: v for k, v in result.items() if k not in ("findings", "all_findings")}
        text = report_to_json(serializable)
    elif args.output_format == "markdown":
        text = render_markdown(result)
    else:
        text = render_text(result)
    _emit(text, args.output)


def _render_ledger_text(ledger) -> str:
    if not ledger:
        return "No commitments supplied.\n"
    c = ledger["counts"]
    return (
        f"Guidance ledger: hit rate {ledger['hit_rate']}, directional {ledger['directional_accuracy']}, "
        f"optimism {ledger['optimism_rate']}; evaluated {c['evaluated']}/{c['total']}, "
        f"deadline slips {c['deadline_slips']}, definition changes {c['definition_changes']}, abandoned {c['abandoned']}.\n"
    )


def _handle_thesis(args) -> None:
    """Handle the thesis command: assess against a stored thesis or show its history (7.2E)."""
    from .redflags.thesis import assess_thesis, thesis_finding, thesis_history  # pylint: disable=import-outside-toplevel

    progress.step("loading thesis store")
    store = Path(args.thesis_file or ".cache/redflags/thesis.json")
    if args.history:
        hist = thesis_history(store, args.ticker)
        text = json.dumps(hist, indent=2) if args.output_format == "json" else "\n".join(f"{r['as_of']} [{r['origin']}] {r['rationale']}" for r in hist) + "\n"
        _emit(text, args.output)
        return
    hist = thesis_history(store, args.ticker)
    if not hist:
        _emit(f"No thesis stored for {args.ticker}.\n", args.output)
        return
    progress.step("assessing thesis evidence")
    original = hist[0]
    evidence = {}
    if getattr(args, "context", None):
        evidence = (json.loads(Path(args.context).read_text(encoding="utf-8"))).get("thesis_evidence") or {}
    assessment = assess_thesis(original, evidence)
    finding = thesis_finding(args.ticker, assessment)
    payload = {"issuer_id": args.ticker, "assessment": assessment, "finding": finding}
    if args.output_format == "json":
        text = report_to_json(payload)
    elif args.output_format == "markdown":
        changes = "; ".join(assessment["material_changes"]) or "none"
        text = f"# Thesis - {args.ticker}\n\n- Evolution: **{assessment['evolution']}**\n- Price vs fundamentals: {assessment.get('price_vs_fundamentals')}\n- Material changes: {changes}\n"
    else:
        text = f"Thesis {args.ticker}: {assessment['evolution']} ({assessment.get('price_vs_fundamentals')}); changes: {'; '.join(assessment['material_changes']) or 'none'}\n"
    _emit(text, args.output)


def _emit(text: str, output) -> None:
    if output:
        Path(output).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text if text.endswith("\n") else text + "\n")


# Milestone 7.5.4B event commands --------------------------------------------------------------


def _events_cache_root(args=None) -> Path:
    explicit = getattr(args, "cache_dir", None) if args is not None else None
    return Path(explicit) if explicit else (Path(_default_cache_dir()) / "events")


def _load_event_document(args, ticker: str) -> dict:
    evidence = getattr(args, "evidence", None)
    if evidence:
        document = json.loads(Path(evidence).read_text(encoding="utf-8"))
        if isinstance(document, dict) and isinstance(document.get("results"), list) and document["results"]:
            document = document["results"][0]
        return document
    from .analysis.event_pipeline import _items_from_document  # pylint: disable=import-outside-toplevel

    try:
        from .dev.stages import load_evidence  # pylint: disable=import-outside-toplevel

        _path, document, _digest = load_evidence(ticker, None)
        return document
    except Exception:  # pylint: disable=broad-exception-caught
        return {"ticker": ticker, "research": {}, "news_items": [], "_items_from_document": bool(_items_from_document)}


def _event_requests_for(ticker: str, queries: list[str], *, cik: str | None, as_of: str, days: int = 30, max_records: int = 20) -> list[dict]:
    from datetime import timedelta  # pylint: disable=import-outside-toplevel

    requests: list[dict] = []
    for query in queries[:2] or [f'"{ticker}" regulator OR tariff OR export controls OR supply OR competition']:
        requests.append({"source_id": "gdelt", "query": query, "days": days, "max_records": max_records})
        requests.append({"source_id": "google_news_rss", "query": query, "max_items": max_records})
        requests.append({"source_id": "federal_register", "query": query, "days": max(days, 30), "per_page": min(max_records, 20)})
    requests.append({"source_id": "federal_reserve", "limit": 10})
    requests.append({"source_id": "ecb", "limit": 10})
    requests.append({"source_id": "finnhub", "symbol": ticker.upper(), "from_date": (date.fromisoformat(as_of[:10]) - timedelta(days=days)).isoformat(), "to_date": as_of[:10]})
    if cik:
        requests.append({"source_id": "sec_edgar", "cik": cik, "days": max(days, 90), "max_filings": min(max_records, 20)})
    return requests


def _live_event_bundle(args, ticker: str, queries: list[str], cache: Path, as_of: str) -> dict:
    from .analysis.event_sources import acquire_source_bundle  # pylint: disable=import-outside-toplevel
    from .data.policies import DEFAULT_PROVIDER_POLICIES  # pylint: disable=import-outside-toplevel

    document = _load_event_document(args, ticker)
    cik = getattr(args, "cik", None)
    if not cik:
        identity = document.get("identity") if isinstance(document.get("identity"), dict) else {}
        cik = identity.get("cik") or identity.get("canonical_cik")
    os.environ.pop("INVEST_OFFLINE", None)
    user_agent = "PersonalResearchInvest/0.1"
    contact = env("SEC_USER_AGENT_CONTACT")
    if contact and "@" in contact:
        user_agent = f"PersonalResearchInvest/0.1 (contact: {contact})"
    http = CachedHttpClient(cache_dir=cache, user_agent=user_agent, min_interval_seconds=0.2, policies=DEFAULT_PROVIDER_POLICIES)
    bundle = acquire_source_bundle(http=http, requests=_event_requests_for(ticker, queries, cik=str(cik) if cik else None, as_of=as_of), as_of=as_of)
    cache.mkdir(parents=True, exist_ok=True)
    acquisition_payload = {
        "schema": "m7_5_4b_news_acquisition_command_v1",
        "mode": "ACQUIRE_LIVE",
        "ticker": ticker.upper(),
        "as_of": as_of,
        "cache_dir": str(cache),
        "source_acquisition": bundle,
    }
    (cache / f"{ticker.lower()}_news_acquisition.json").write_text(
        json.dumps(acquisition_payload, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    return bundle


def _cached_event_bundle(_args, ticker: str, cache: Path) -> dict | None:
    path = cache / f"{ticker.lower()}_news_acquisition.json"
    if path.exists():
        payload = json.loads(path.read_text(encoding="utf-8"))
        acquisition = payload.get("source_acquisition") if isinstance(payload, dict) else None
        if isinstance(acquisition, dict):
            return {"as_of": payload.get("as_of") or acquisition.get("as_of"), "source_acquisition": acquisition, "documents": acquisition.get("items") or []}
    events_path = cache / f"{ticker.lower()}_events.json"
    if events_path.exists():
        payload = json.loads(events_path.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and isinstance(payload.get("events"), list):
            return {"as_of": payload.get("as_of"), "events": payload.get("events"), "source_acquisition": payload.get("source_acquisition")}
    return None


def _handle_news(args) -> None:
    """Event/news research entry point: dynamic agenda, source routing and bounded acquisition."""
    from .analysis.event_intelligence import build_research_agenda, company_context  # pylint: disable=import-outside-toplevel

    ticker = str(args.ticker).strip().upper()
    cache = _events_cache_root(args)
    as_of = getattr(args, "as_of", None) or "2026-12-25"
    document = _load_event_document(args, ticker)
    context = company_context(document)
    context.setdefault("company_id", ticker)
    progress.step("building news research agenda")
    agenda = build_research_agenda(context, depth=getattr(args, "depth", "standard"), max_questions=int(getattr(args, "max_questions", 8) or 8))
    queries = [question["query"] for question in agenda["questions"][:3]]
    progress.step("acquiring live public news evidence" if getattr(args, "live", False) else "loading cached news evidence")
    bundle = _live_event_bundle(args, ticker, queries, cache, as_of) if getattr(args, "live", False) else _cached_event_bundle(args, ticker, cache)
    progress.step("formatting news report")
    items = (bundle or {}).get("documents") or (bundle or {}).get("items") or []
    acquisition = (bundle or {}).get("source_acquisition") or {}
    source_results = []
    for result in acquisition.get("results") or []:
        if not isinstance(result, dict):
            continue
        source_results.append(
            {
                "source_id": result.get("source_id"),
                "status": result.get("status"),
                "request": result.get("query") or result.get("symbol") or result.get("cik") or result.get("series_id"),
                "request_url": result.get("request_url"),
                "http_status": result.get("http_status"),
                "http_attempts": result.get("http_attempts"),
                "http_successes": result.get("http_successes"),
                "item_count": len(result.get("items") or []),
                "limitations": result.get("limitations"),
                "error": result.get("error"),
            }
        )
    payload = {
        "schema": "m7_5_4b_news_command_v1",
        "ticker": ticker,
        "mode": "ACQUIRE_LIVE" if getattr(args, "live", False) else "ACQUIRE_CACHE_ONLY",
        "as_of": as_of,
        "cache_dir": str(cache),
        "research_agenda": agenda,
        "source_acquisition_summary": acquisition.get("summary"),
        "source_results": source_results,
        "item_count": len(items),
        "items": [
            {
                "title": item.get("title"),
                "source_id": item.get("source_id"),
                "source_tier": item.get("source_tier"),
                "publisher": item.get("publisher"),
                "published_at": item.get("published_at"),
                "discovery_only": item.get("discovery_only"),
                "url": item.get("url"),
                "claim_type": (item.get("quality") or {}).get("claim_type"),
                "evidence_status": (item.get("quality") or {}).get("evidence_status"),
            }
            for item in items[:50]
        ],
        "ai_calls": 0,
        "ai_eur": 0.0,
        "limitations": ["news is discovery/qualitative evidence until underlying primary documents establish a claim", "absence of acquired news is not evidence of absence of risk"],
    }
    if getattr(args, "output_format", "text") == "json":
        text = json.dumps(payload, indent=2, default=str) + "\n"
    elif getattr(args, "output_format", "text") == "markdown":
        lines = [f"# News research agenda — {ticker}", "", f"Mode: {payload['mode']}; as of {as_of}; items: {len(items)}.", "", "## Sources fetched"]
        if source_results:
            for row in source_results:
                detail_parts = []
                if row.get("request"):
                    detail_parts.append(f"request: {row['request']}")
                if row.get("error"):
                    detail_parts.append(f"error: {row['error']}")
                detail = f" ({'; '.join(detail_parts)})" if detail_parts else ""
                item_count = int(row.get("item_count") or 0)
                lines.append(f"- {row.get('source_id')}: {row.get('status')} — {item_count} item{'s' if item_count != 1 else ''}{detail}")
        else:
            lines.append("- no source acquisition metadata available (cache-only run without acquisition file)")
        lines.extend(["", "## Prioritized questions"])
        lines.extend(f"- [{q['priority']}] {q['dimension']}: {q['query']}" for q in agenda["questions"][:10])
        lines.extend(["", "## Acquired items"])
        for row in payload["items"]:
            if not row.get("title"):
                continue
            label = str(row["title"])[:180]
            if row.get("url"):
                label = f"[{label}]({row['url']})"
            meta = ", ".join(str(part) for part in (row.get("source_id"), row.get("source_tier"), row.get("evidence_status"), row.get("published_at")) if part)
            lines.append(f"- {label}" + (f" — {meta}" if meta else ""))
        if len(items) > len(payload["items"]):
            lines.append(f"- ... {len(items) - len(payload['items'])} more items in {cache / (ticker.lower() + '_news_acquisition.json')}")
        text = "\n".join(lines) + "\n"
    else:
        sources = ", ".join(f"{row['source_id']}={row['status']}({row['item_count']})" for row in source_results) or "no source metadata"
        text = f"News {ticker}: {len(items)} acquired items, {len(agenda['questions'])} prioritized questions; mode={payload['mode']}; sources: {sources}; ai_calls=0\n"
    _write_output(text, getattr(args, "output", None))


def _handle_events(args) -> None:
    """Event intelligence entry point: canonical events, verification, duration, exposure and thesis relevance."""
    from .analysis.event_pipeline import (  # pylint: disable=import-outside-toplevel
        economic_transmission_stage,
        event_deduplication_stage,
        event_duration_stage,
        event_extraction_stage,
        event_timeline_stage,
        event_verification_stage,
        geopolitical_exposure_stage,
        news_relevance_stage,
        thesis_changes_stage,
    )

    ticker = str(args.ticker).strip().upper()
    cache = _events_cache_root(args)
    as_of = getattr(args, "as_of", None) or "2026-12-25"
    document = _load_event_document(args, ticker)
    document = {**document, "ticker": ticker}
    bundle = None
    if getattr(args, "live", False):
        from .analysis.event_intelligence import build_research_agenda, company_context  # pylint: disable=import-outside-toplevel

        progress.step("building event research agenda")
        agenda = build_research_agenda(company_context(document), depth=getattr(args, "depth", "standard"), max_questions=6)
        progress.step("acquiring live public event evidence")
        _live_event_bundle(args, ticker, [q["query"] for q in agenda["questions"][:3]], cache, as_of)
    progress.step("loading cached event evidence")
    bundle = _cached_event_bundle(args, ticker, cache) or {"as_of": as_of}
    stage_document = {**document, "event_bundle": bundle}
    progress.step("extracting and deduplicating events")
    extraction = event_extraction_stage(stage_document)
    dedup = event_deduplication_stage(stage_document)
    events = dedup["outputs"]["events"]
    stage_document = {**stage_document, "event_bundle": {**bundle, "events": events}}
    progress.step("verifying events, timelines and duration")
    verification = event_verification_stage(stage_document)
    timeline = event_timeline_stage(stage_document)
    duration = event_duration_stage(stage_document)
    progress.step("assessing geopolitical exposure, transmission and thesis relevance")
    geography = geopolitical_exposure_stage(stage_document)
    relevance = news_relevance_stage(stage_document)
    transmission = economic_transmission_stage(stage_document)
    thesis = thesis_changes_stage(stage_document)
    progress.step("rendering event report")
    payload = {
        "schema": "m7_5_4b_events_command_v1",
        "ticker": ticker,
        "as_of": as_of,
        "mode": "ACQUIRE_LIVE" if getattr(args, "live", False) else "ACQUIRE_CACHE_ONLY",
        "event_count": len(events),
        "events": [
            {
                "event_id": event.get("canonical_event_id"),
                "event_category": event.get("event_category"),
                "lifecycle_status": event.get("lifecycle_status"),
                "summary": (event.get("claims") or [{}])[0].get("title"),
                "independent_source_count": event.get("independent_source_count"),
                "versions": len(event.get("versions") or []),
            }
            for event in events
        ],
        "extraction": extraction["outputs"],
        "deduplication": dedup["outputs"]["deduplication"],
        "verification": verification["outputs"],
        "timeline": timeline["outputs"],
        "duration": duration["outputs"],
        "geopolitical_exposure": geography["outputs"],
        "relevance": relevance["outputs"],
        "economic_transmission": {"relationships": len(transmission["outputs"]["relationships"]), "graphs": len(transmission["outputs"]["transmission_graphs"])},
        "thesis_changes": thesis["outputs"],
        "ai_calls": 0,
        "ai_eur": 0.0,
        "limitations": [
            "events are conditional on acquired/cached evidence",
            "discovery-only headlines cannot establish material quantitative claims",
            "duration scenarios are unweighted unless explicitly supported",
        ],
    }
    text = ""
    if getattr(args, "output_format", "json") == "json":
        text = json.dumps(payload, indent=2, default=str) + "\n"
    if getattr(args, "output_format", "json") != "json":
        lines = [f"# Events — {ticker}", "", f"As of {as_of}; canonical events: {len(events)}; mode={payload['mode']}.", ""]
        for row in payload["events"][:15]:
            lines.append(f"- [{row['lifecycle_status']}] {row['event_category']}: {row['summary']} (independent sources: {row['independent_source_count']})")
        duration_lines = []
        for row in duration["outputs"]["duration_assessments"][:10]:
            median = (row.get("duration_model") or {}).get("median_duration_months")
            basis = (row.get("probability_basis") or {}).get("type")
            duration_lines.append(f"- {row.get('event_id')}: median {median if median is not None else 'unavailable'} months; basis {basis}")
        lines.extend(["", "## Duration", *duration_lines])
        geography_lines = [f"- {row.get('event_id')}: {row.get('applicability_status')}" for row in geography["outputs"]["exposures"][:10]]
        lines.extend(["", "## Geopolitical applicability", *geography_lines])
        text = "\n".join(lines) + "\n"
    _write_output(text, getattr(args, "output", None))


def _load_portfolio_event_assessments(args) -> tuple[list[dict], dict]:
    explicit = getattr(args, "events_file", None)
    path = Path(explicit) if explicit else (Path(_default_cache_dir()) / "events" / "portfolio_event_assessments.json")
    payload = {}
    if path.exists():
        payload = json.loads(path.read_text(encoding="utf-8"))
    elif getattr(args, "portfolio", None):
        raw = json.loads(Path(args.portfolio).read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("issuer_event_assessments"), list):
            payload = raw
    if isinstance(payload, list):
        return payload, {"source": str(path), "schema": None}
    assessments = payload.get("issuer_event_assessments") or payload.get("assessments") or []
    if not isinstance(assessments, list):
        assessments = []
    metadata = {
        "source": str(path) if path.exists() else None,
        "schema": payload.get("schema") if isinstance(payload, dict) else None,
        "events": payload.get("events") if isinstance(payload, dict) else None,
    }
    return assessments, metadata


def _handle_portfolio_event_command(args, command: str) -> None:
    from .analysis.event_portfolio import aggregate_portfolio_event_exposure, render_event_portfolio_briefing  # pylint: disable=import-outside-toplevel

    progress.step("loading portfolio and event assessments")
    portfolio = _portfolio_document_for_redflags(args)
    assessments, metadata = _load_portfolio_event_assessments(args)
    progress.step("aggregating portfolio event exposure and thesis changes")
    report = aggregate_portfolio_event_exposure(portfolio, assessments, events=metadata.get("events") if isinstance(metadata.get("events"), list) else None, include_private_amounts=False)
    report["input_metadata"] = {"assessments_file": metadata.get("source"), "assessments_count": len(assessments)}
    out_dir = Path(getattr(args, "out_dir", None) or (Path(_default_cache_dir()) / "events"))
    out_dir.mkdir(parents=True, exist_ok=True)
    progress.step("rendering portfolio event briefing")
    briefing = render_event_portfolio_briefing(report)
    (out_dir / "portfolio_events_briefing.md").write_text(briefing, encoding="utf-8")
    payload = report
    if command == "thesis-changes":
        rows = []
        for assessment in assessments:
            change = assessment.get("thesis_change") if isinstance(assessment.get("thesis_change"), dict) else None
            if change and change.get("classification") not in {None, "no_material_relevance"}:
                rows.append(
                    {
                        "issuer_id": assessment.get("issuer_id") or assessment.get("company_id"),
                        "event_id": assessment.get("event_id"),
                        "classification": change.get("classification"),
                        "previous_belief": change.get("previous_belief"),
                        "affected_assumption": change.get("affected_assumption"),
                        "reason_for_reassessment": change.get("reason_for_reassessment"),
                        "confidence": change.get("confidence"),
                        "origin_preserved": change.get("origin_preserved"),
                        "trade_or_order_triggered": change.get("trade_or_order_triggered", False),
                    }
                )
        payload = {
            "schema": "m7_5_4b_portfolio_event_thesis_changes_v1",
            "thesis_changes": rows,
            "count": len(rows),
            "original_theses_unchanged": True,
            "trade_or_order_triggered": False,
            "ai_calls": 0,
        }
        if getattr(args, "output_format", "text") == "json":
            text = json.dumps(payload, indent=2, default=str) + "\n"
        else:
            text_rows = [f"- {row['issuer_id']} / {row['event_id']}: {row['classification']} — {row['reason_for_reassessment']}" for row in rows]
            text = "\n".join(text_rows) + ("\n" if rows else "No event-driven thesis changes.\n")
        _write_output(text, getattr(args, "output", None))
        return
    if getattr(args, "output_format", "text") == "json":
        text = json.dumps(payload, indent=2, default=str) + "\n"
    elif getattr(args, "output_format", "text") == "markdown":
        text = briefing
    else:
        summary = report.get("exposure_summary") or {}
        text = (
            f"Portfolio event exposure: NAV potentially exposed {summary.get('nav_pct_potentially_exposed')}%; "
            f"gross adverse {summary.get('gross_adverse_exposure')}, gross beneficial {summary.get('gross_beneficial_exposure')}, net {summary.get('net_exposure')}; "
            f"assessments {len(assessments)}; private amounts hidden; ai_calls=0.\n"
        )
    _write_output(text, getattr(args, "output", None))


def _handle_replay(args) -> None:
    """Replay a saved report according to its manifest milestone."""
    report_path = Path(args.report_file)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    milestone = report.get("manifest", {}).get("milestone")
    if milestone == "6":
        replayed = replay_valuation_report(report)
        payload = report_to_json(replayed) if args.output_format == "json" else render_valuation_report_text(replayed)
    elif milestone == "5.1":
        replayed = replay_dependencies_research_report(report)
        payload = report_to_json(replayed) if args.output_format == "json" else render_dependencies_research_text(replayed)
    elif milestone == "5":
        replayed = replay_dependencies_case_report(report)
        payload = report_to_json(replayed) if args.output_format == "json" else render_dependencies_text(replayed)
    elif milestone == "4":
        replayed = replay_company_case_report(report)
        payload = report_to_json(replayed) if args.output_format == "json" else render_company_case_text(replayed)
    elif milestone == "3":
        replayed = replay_conditions_case_report(report)
        payload = report_to_json(replayed) if args.output_format == "json" else render_conditions_text(replayed)
    elif milestone == "2":
        replayed = replay_statements_case_report(report)
        payload = report_to_json(replayed) if args.output_format == "json" else render_statements_text(replayed)
    elif milestone == "1":
        replayed = replay_data_case_report(report)
        payload = report_to_json(replayed) if args.output_format == "json" else render_data_case_text(replayed)
    else:
        replayed = replay_report(report)
        payload = _render_offline_report(replayed, args.output_format)
    _write_output(payload, args.output)


def _handle_briefing(args) -> None:
    """Run the Milestone 7.6 daily investment briefing."""
    from .briefing.orchestrator import run_briefing  # pylint: disable=import-outside-toplevel
    from .briefing.render import render_executive_markdown, render_executive_text, render_report_json  # pylint: disable=import-outside-toplevel

    report = run_briefing(
        as_of=args.as_of,
        since=args.since,
        session=args.session,
        timezone_name=args.timezone,
        offline=bool(args.offline),
        refresh=bool(args.refresh),
        changes_only=bool(args.changes_only),
        tickers=args.ticker,
        include_watchlist=bool(args.watchlist),
        watchlist_path=args.watchlist_file,
        research_depth=args.research_depth,
        budget_eur=args.budget_eur,
        plan_only=bool(args.plan_only),
        dry_run=bool(args.dry_run),
        brokers=args.brokers,
        portfolio_id=args.portfolio_id,
        base_currency=args.base_currency,
        portfolio_path=args.portfolio,
        market_data_path=args.market_data,
        conditions_path=args.conditions_file,
        events_path=args.events_file,
        analyses_dir=args.analyses_dir,
        cache_dir=args.cache_dir,
        thesis_file=args.thesis_file,
        state_dir=args.state_dir,
        out_dir=args.out_dir,
        restricted_assets_path=args.restricted_assets,
        save_outputs=not bool(args.no_save),
    )
    if args.output_format == "json":
        payload = render_report_json(report, public=False)
    elif args.output_format == "markdown":
        payload = render_executive_markdown(report, include_private=False)
    else:
        payload = render_executive_text(report, include_private=False)
        metrics = report.get("metrics") or {}
        payload = (
            payload.rstrip()
            + "\n\nExecution: "
            + f"{metrics.get('elapsed_seconds', 0):.2f}s | snapshot age {metrics.get('broker_snapshot_age_days')}d"
            + f" | providers {metrics.get('provider_requests', 0)} | AI calls {metrics.get('ai_calls', 0)} (EUR {metrics.get('estimated_cost_eur', 0):.2f})"
            + f" | companies refreshed {metrics.get('companies_refreshed', 0)}, reused {metrics.get('companies_reused', 0)}"
            + f" | changes {metrics.get('material_changes_detected', 0)} | research gaps {metrics.get('outstanding_research_gaps', 0)}\n"
        )
    _write_output(payload, args.output)
    _announce_briefing_html(report, open_browser=not bool(getattr(args, "no_open", False)))


def _briefing_html_path(report: dict) -> Path | None:
    """Return the published interactive HTML briefing path when it exists."""
    outputs = (report.get("state") or {}).get("outputs") or {}
    raw = outputs.get("latest_executive_html") or outputs.get("dated_executive_html")
    if not raw:
        return None
    path = Path(str(raw))
    return path if path.is_file() else None


def _announce_briefing_html(report: dict, *, open_browser: bool = True) -> Path | None:
    """Print the interactive HTML briefing path and open it in a browser when interactive."""
    path = _briefing_html_path(report)
    if path is None:
        return None
    resolved = path.resolve()
    sys.stdout.flush()
    sys.stderr.write(f"HTML briefing: {_report_path_uri(resolved)}\n")
    if open_browser and sys.stdout.isatty() and not os.environ.get("INVEST_NO_BROWSER"):
        if not _open_in_browser(resolved):
            sys.stderr.write("(could not open a browser automatically; open the path above)\n")
    return resolved


def _browser_executable() -> str | None:
    """Return a GUI browser executable when one is available (Linux fallback for gio)."""
    for name in ("google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    browsers_dir = Path.home() / ".cache" / "ms-playwright"
    for candidate in sorted(browsers_dir.glob("chromium-*/chrome-linux64/chrome")):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def _windows_cmd_executable() -> str | None:
    """Return Windows cmd.exe through WSL interop when available."""
    found = shutil.which("cmd.exe")
    if found:
        return found
    for candidate in ("/mnt/c/Windows/System32/cmd.exe", "/mnt/c/WINDOWS/system32/cmd.exe"):
        if Path(candidate).is_file():
            return candidate
    return None


def _open_in_browser(path: Path) -> bool:
    """Try to open a local HTML report in the desktop browser."""
    distro = _wsl_distro_name()
    if distro:
        windows_cmd = _windows_cmd_executable()
        if windows_cmd:
            try:
                subprocess.Popen(  # pylint: disable=consider-using-with
                    [windows_cmd, "/c", "start", "", _windows_wsl_path(path, distro)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return True
            except OSError:
                pass
    uri = _report_path_uri(path)
    if sys.platform.startswith("linux") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        binary = _browser_executable()
        if binary:
            try:
                subprocess.Popen(  # pylint: disable=consider-using-with
                    [binary, "--no-first-run", "--no-default-browser-check", "--new-window", uri],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return True
            except OSError:
                pass
    try:
        return bool(webbrowser.open(uri))
    except Exception:  # pylint: disable=broad-exception-caught
        return False


def _command_label(args) -> str:
    """Return a human-friendly command label for progress output."""
    base = str(getattr(args, "command", "invest"))
    if base == "portfolio":
        return f"portfolio {getattr(args, 'portfolio_command', '') or 'command'}".strip()
    if base == "brokers":
        return f"brokers {getattr(args, 'brokers_command', '') or 'command'}".strip()
    if base == "ai":
        return f"ai {getattr(args, 'ai_command', '') or 'command'}".strip()
    if base == "providers":
        return f"providers {getattr(args, 'providers_command', '') or 'command'}".strip()
    return base


def main(argv: list[str] | None = None) -> int:
    """Run the command-line interface."""
    load_dotenv()
    parser = build_parser()
    args = parser.parse_args(argv)
    progress.configure_from_env(sys.stderr)
    handlers = {
        "offline-case": lambda: _handle_offline_case(args),
        "coverage": lambda: _handle_coverage(args),
        "identity": lambda: _handle_identity(args, parser),
        "data-case": lambda: _handle_data_case(args),
        "statements-case": lambda: _handle_statements_case(args),
        "conditions-case": lambda: _handle_conditions_case(args),
        "company-case": lambda: _handle_company_case(args),
        "drivers-case": lambda: _handle_drivers_case(args),
        "drivers-research": lambda: _handle_drivers_research(args),
        "analyze": lambda: _handle_analyze(args),
        "news": lambda: _handle_news(args),
        "events": lambda: _handle_events(args),
        "portfolio": lambda: _handle_portfolio(args),
        "valuation-case": lambda: _handle_valuation_case(args),
        "valuation-stock": lambda: _handle_valuation_stock(args),
        "valuation-templates": lambda: _handle_valuation_templates(args),
        "providers": lambda: _handle_providers(args),
        "ai": lambda: handle_ai(args),
        "brokers": lambda: _handle_brokers(args),
        "briefing": lambda: _handle_briefing(args),
        "replay": lambda: _handle_replay(args),
        "red-flags": lambda: _handle_redflags(args),
        "management": lambda: _handle_redflags(args),
        "guidance-history": lambda: _handle_redflags(args),
        "capital-allocation": lambda: _handle_redflags(args),
        "thesis": lambda: _handle_thesis(args),
    }
    try:
        with progress.task(_command_label(args)):
            result = handlers[args.command]()
        return 0 if result is None else int(result)
    except (InvestError, ValueError, OSError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
