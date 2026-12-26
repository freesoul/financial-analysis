"""Offline CLI scaffolding for broker configuration status and setup guidance."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path

from ..portfolio.accounting import new_portfolio
from .broker_report import build_diagnostics, build_history, build_identity_coverage, build_reconciliation, render_diagnostics_text, render_history_text, render_reconciliation_text
from .capability_matrix import CAPABILITIES, broker_coverage
from .config import configuration_status, load_etoro_config, load_ibkr_config
from .errors import BrokerConfigurationError, BrokerError
from .etoro_gateway import EToroClient
from .http import BrokerHttpClient
from .ibkr_flex import IbkrFlexClient
from .ibkr_flex_connector import IbkrFlexConnector
from .ibkr_gateway import IbkrGatewayClient
from .ibkr_gateway_launcher import GatewayLauncherError, gateway_listening, open_browser, prepare_session
from .storage import PrivateBrokerStore
from .sync import sync_acquisition

BROKER_SETUP_GUIDE = "docs/milestones/m7.1.2_broker_integration.md"
BROKER_CACHE_DIR = Path(".cache") / "invest" / "brokers"
DEFAULT_PORTFOLIO_ID = "default"


def default_portfolio_name(broker: str, portfolio_id: str = DEFAULT_PORTFOLIO_ID) -> str:
    """Return the default file name, scoped by broker and portfolio id."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", portfolio_id or ""):
        raise BrokerConfigurationError("invalid portfolio id")
    return f"{broker}-{portfolio_id}.json"


def resolve_portfolio_path(value: str | None, broker: str = "ibkr", portfolio_id: str = DEFAULT_PORTFOLIO_ID) -> Path:
    """Resolve a portfolio path per broker and portfolio id; bare names land in ./.cache/invest/brokers."""
    path = Path(value or default_portfolio_name(broker, portfolio_id)).expanduser()
    if path.is_absolute() or len(path.parts) != 1:
        return path
    return BROKER_CACHE_DIR / path.name


def add_brokers_parser(subparsers) -> argparse.ArgumentParser:
    """Register the offline broker configuration command group."""
    brokers = subparsers.add_parser(
        "brokers",
        help="Broker configuration diagnostics and setup guidance (offline; no network calls)",
    )
    brokers_sub = brokers.add_subparsers(dest="brokers_command", required=True)

    status = brokers_sub.add_parser(
        "status",
        help="Show redacted broker configuration status for one profile",
    )
    status.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        dest="output_format",
        help="Output format (default: text)",
    )
    status.add_argument(
        "--profile",
        default=None,
        help="Credential profile name (default: INVEST_BROKER_PROFILE or 'default')",
    )
    status.add_argument("--output", default=None, help="Write output to a file")

    setup = brokers_sub.add_parser(
        "setup",
        help="Show read-only setup guidance for a broker (offline; no network calls)",
    )
    setup.add_argument("broker", choices=("ibkr", "etoro"), help="Broker to configure")
    setup.add_argument("--output", default=None, help="Write output to a file")
    for name in ("test", "sync"):
        command = brokers_sub.add_parser(name, help=f"{name.title()} one or all enabled read-only brokers")
        command.add_argument("broker", nargs="?", choices=("ibkr", "ibkr-flex", "etoro"), default=None, help="Broker/source to sync (ibkr=gateway, ibkr-flex=Flex, etoro; omit with --all)")
        command.add_argument("--all", action="store_true", dest="all_brokers", help="Sync every configured broker")
        command.add_argument("--profile", default=None)
        command.add_argument("--format", choices=("text", "json"), default="text", dest="output_format")
        command.add_argument("--output", default=None)
        if name == "sync":
            command.add_argument("--portfolio", default=None, help="Portfolio JSON path (default: <broker>-<portfolio-id>.json under ./.cache/invest/brokers)")
            command.add_argument("--portfolio-id", default=DEFAULT_PORTFOLIO_ID, help="Portfolio name resolved into the default file name (default: default)")
            command.add_argument("--base-currency", default="EUR", help="Base currency for a new portfolio")
            command.add_argument("--dry-run", action="store_true", help="Preview without writing portfolio or evidence")
    gateway = brokers_sub.add_parser("gateway", help="Check the local Gateway and open a same-machine login browser")
    gateway.add_argument("--profile", default=None)
    gateway.add_argument("--format", choices=("text", "json"), default="text", dest="output_format")
    gateway.add_argument("--output", default=None)
    login = brokers_sub.add_parser("login", help="Log in via the local Gateway and cache the read-only session for the UTC day")
    login.add_argument("broker", choices=("ibkr",))
    login.add_argument("--profile", default=None)
    login.add_argument("--wait", type=int, default=600, help="Seconds to wait for the browser login to complete (default: 600)")
    login.add_argument("--format", choices=("text", "json"), default="text", dest="output_format")
    login.add_argument("--output", default=None)
    coverage = brokers_sub.add_parser("coverage", help="Show documented, implemented and live-verified capabilities per broker")
    coverage.add_argument("broker", nargs="?", choices=("ibkr", "etoro"), default=None, help="Optional single broker (default: all)")
    coverage.add_argument("--format", choices=("text", "json"), default="text", dest="output_format")
    coverage.add_argument("--output", default=None)
    snap = brokers_sub.add_parser("snapshot", help="Idempotent daily snapshot: sync all brokers then record dated snapshots")
    snap.add_argument("--profile", default=None)
    snap.add_argument("--portfolio-id", default=DEFAULT_PORTFOLIO_ID)
    snap.add_argument("--format", choices=("text", "json"), default="text", dest="output_format")
    snap.add_argument("--output", default=None)
    for name, help_text in (
        ("reconcile", "Reconcile broker-reported totals against computed values per account (offline)"),
        ("history", "Summarize synced snapshot coverage and limitations per account (offline)"),
        ("diagnostics", "Show documented vs implemented broker capabilities (offline)"),
        ("identity", "Report instrument identity coverage by position count and NAV share (offline)"),
    ):
        cmd = brokers_sub.add_parser(name, help=help_text)
        cmd.add_argument("--portfolio-id", default=DEFAULT_PORTFOLIO_ID)
        cmd.add_argument("--base-currency", default="EUR")
        cmd.add_argument("--fx-rates", default=None, help="Optional JSON FX rates file for cross-currency reconciliation")
        cmd.add_argument("--tolerance", type=float, default=1.0)
        cmd.add_argument("--format", choices=("text", "json"), default="text", dest="output_format")
        cmd.add_argument("--output", default=None)
    return brokers


def _yes_no(value) -> str:
    return "yes" if bool(value) else "no"


def _render_fields(fields: list[dict] | None) -> list[str]:
    lines = []
    for item in fields or []:
        state = "configured" if item.get("configured") else "unset"
        secret = " secret" if item.get("secret") else ""
        lines.append(f"    {item.get('name')} [{item.get('env_var')}] {state}{secret} value={item.get('value')}")
    return lines


def _render_expiration(label: str, expiration: dict | None) -> list[str]:
    if not isinstance(expiration, dict):
        return [f"  {label}: {expiration}"]
    lines = [
        (
            f"  {label}: status={expiration.get('status')} expires_at={expiration.get('expires_at')} "
            f"days_remaining={expiration.get('days_remaining')} "
            f"rotation_recommended={_yes_no(expiration.get('rotation_recommended'))}"
        )
    ]
    if expiration.get("message"):
        lines.append(f"    {expiration['message']}")
    return lines


def render_status_text(status: dict) -> str:
    """Render redacted broker configuration status as human-readable text."""
    profiles = ", ".join(status.get("available_profiles") or []) or "-"
    lines = [
        "Broker configuration status (offline configuration presence only)",
        f"schema_version={status.get('schema_version')}",
        f"active_profile={status.get('active_profile')}",
        f"available_profiles={profiles}",
        "live_connectivity=not tested by this command; no broker network calls are made",
    ]

    ibkr = status.get("ibkr") or {}
    lines.extend(
        [
            "",
            "IBKR",
            f"  flex_configured={_yes_no(ibkr.get('flex_configured'))}",
            f"  flex_requires={', '.join(ibkr.get('flex_requires') or [])}",
        ]
    )
    query_ids = ibkr.get("query_ids") or {}
    if query_ids:
        lines.append("  query_ids: " + " ".join(f"{key}={_yes_no(value)}" for key, value in query_ids.items()))
    lines.extend(_render_expiration("token_expiration", ibkr.get("token_expiration")))
    token_format = ibkr.get("token_format") or {}
    if token_format:
        lines.append(f"  token_format: present={_yes_no(token_format.get('present'))} looks_numeric={_yes_no(token_format.get('looks_numeric'))} length={token_format.get('length')}")
    gateway = ibkr.get("gateway") or {}
    if gateway:
        lines.append(
            f"  gateway: enabled={_yes_no(gateway.get('enabled'))} "
            f"requires_explicit_opt_in={_yes_no(gateway.get('requires_explicit_opt_in'))} "
            f"brokerage_session_read_opt_in={_yes_no(gateway.get('brokerage_session_read_opt_in'))} "
            f"url={gateway.get('url')}"
        )
    lines.append("  fields:")
    lines.extend(_render_fields(ibkr.get("fields")))

    etoro = status.get("etoro") or {}
    lines.extend(
        [
            "",
            "eToro",
            (
                f"  configured={_yes_no(etoro.get('configured'))} environment={etoro.get('environment')} "
                f"real_configured={_yes_no(etoro.get('real_configured'))} "
                f"demo_configured={_yes_no(etoro.get('demo_configured'))}"
            ),
            f"  base_url={etoro.get('base_url')}",
        ]
    )
    lines.extend(_render_expiration("api_key_expiration", etoro.get("api_key_expiration")))
    lines.append("  fields:")
    lines.extend(_render_fields(etoro.get("fields")))

    private_storage = status.get("private_storage")
    if isinstance(private_storage, dict):
        lines.extend(["", "Private storage"])
        lines.extend(f"  {key}={value}" for key, value in private_storage.items())

    last_verification = status.get("last_verification")
    if isinstance(last_verification, dict):
        lines.extend(["", "Last verification (from local private state)"])
        for broker, value in last_verification.items():
            if value in (None, {}, []):
                lines.append(f"  {broker}: not recorded")
            else:
                lines.append(f"  {broker}: {json.dumps(value, sort_keys=True, ensure_ascii=True)}")

    return "\n".join(lines) + "\n"


IBKR_SETUP_TEXT = """IBKR setup guidance (offline)
Complete official setup guide: docs/milestones/m7.1.2_broker_integration.md

Read-only scope
  - The primary IBKR source is the local Client Portal Gateway. No trading or
    account-changing access is requested.
  - This command makes no broker network calls and does not test credentials.
  - Run the Gateway locally, log in manually in your browser and complete 2FA.

Client Portal Gateway (recommended; explicit opt-in required):
  IBKR_GATEWAY_ENABLED=true
  IBKR_GATEWAY_URL=https://localhost:5000/v1/api
  IBKR_GATEWAY_CA_BUNDLE=<path to the CA you trust for the localhost cert>
  Certificate-chain verification is mandatory. Import a trusted localhost cert
  into root/vertx.jks. Keep the Gateway running and re-authenticate once per UTC day.
  Reads: accounts, meta, summary, ledger, positions, pending orders.

Optional Flex Web Service (advanced; only if you want unattended end-of-day
reports without a running Gateway; requires Client Portal configuration):
  IBKR_FLEX_TOKEN=<Flex Web Service token>
  IBKR_FLEX_ACTIVITY_QUERY_ID=<Activity Flex query ID>
  IBKR_FLEX_TOKEN_EXPIRES=<YYYY-MM-DD or ISO-8601 UTC>

Profiles
  Append __<PROFILE> to variable names or set INVEST_BROKER_PROFILE / pass --profile.

Commands
  invest brokers status --format text      # config presence only (offline)
  invest brokers gateway                    # open same-machine login browser
  invest brokers login ibkr                 # once per UTC day, verify session
  invest brokers test ibkr --profile default
  invest brokers sync ibkr --profile default --dry-run
  invest brokers sync ibkr --profile default
"""

ETORO_SETUP_TEXT = """eToro setup guidance (offline)
Complete official setup guide: docs/milestones/m7.1.2_broker_integration.md

Read-only scope
  - Create personal API credentials with read-only permissions in the eToro portal.
  - This command makes no broker network calls and does not test credentials.
  - Live read-only portfolio sync is available after explicit opt-in (ETORO_SYNC_ENABLED=true).

Real-environment configuration (set locally; never commit or share values):
  ETORO_API_KEY=<eToro API key>
  ETORO_USER_KEY=<eToro user key>
  ETORO_ENVIRONMENT=real
  ETORO_SYNC_ENABLED=true            # opt in to live read-only portfolio sync
Optional demo-environment configuration:
  ETORO_DEMO_API_KEY=<eToro demo API key>
  ETORO_DEMO_USER_KEY=<eToro demo user key>
Optional credential-age metadata (recommended):
  ETORO_KEY_EXPIRES=<YYYY-MM-DD or ISO-8601 UTC>
  ETORO_KEY_CREATED_AT=<YYYY-MM-DD or ISO-8601 UTC>

Profiles
  Append __<PROFILE> to variable names (for example ETORO_API_KEY__PERSONAL) or set
  INVEST_BROKER_PROFILE / pass --profile to `invest brokers status`.

Portal steps
  Follow docs/milestones/m7.1.2_broker_integration.md for exact eToro portal navigation: generating
  personal API and user keys, granting read-only real/demo permissions, verifying
  credential sources and expiry, and setting ETORO_ENVIRONMENT to real or demo.
  Official references:
    https://api-portal.etoro.com/
    https://api-portal.etoro.com/core/getting-started/authentication
    https://builders.etoro.com/learn/portfolio-management-and-positions

Check configuration presence only (offline):
  invest brokers status --format text
Live read-only commands (after ETORO_SYNC_ENABLED=true):
  invest brokers test etoro --profile default
  invest brokers sync etoro --profile default --portfolio <private>.json --dry-run
  invest brokers sync etoro --profile default --portfolio <private>.json
"""


def render_setup_text(broker: str) -> str:
    """Return static read-only setup guidance for one broker without secrets."""
    if broker == "ibkr":
        return IBKR_SETUP_TEXT
    if broker == "etoro":
        return ETORO_SETUP_TEXT
    raise ValueError(f"unsupported broker setup target: {broker}")


def _render_coverage_text(coverage: dict) -> str:
    lines = ["Broker capability coverage (documented, implemented, live-verified are distinct)"]
    for broker, rows in coverage.items():
        documented = sum(1 for row in rows.values() if row.get("officially_documented"))
        implemented = sum(1 for row in rows.values() if row.get("implemented"))
        live = sum(1 for row in rows.values() if row.get("successfully_tested_live"))
        lines.append(f"{broker}: documented={documented} implemented={implemented} live_verified={live}")
        for key in CAPABILITIES:
            row = rows[key]
            flags = []
            flags.append("doc" if row.get("officially_documented") else "-")
            flags.append("impl" if row.get("implemented") else "-")
            flags.append("live" if row.get("successfully_tested_live") else "-")
            if row.get("permission_restricted"):
                flags.append("restricted")
            lines.append(f"  {'/'.join(flags):<22} {key}")
    return "\n".join(lines) + "\n"


def _report_paths(args) -> list:
    return [resolve_portfolio_path(None, broker, getattr(args, "portfolio_id", DEFAULT_PORTFOLIO_ID)) for broker in ("ibkr", "etoro")]


def _run_report_command(args) -> str:
    command = args.brokers_command
    if command == "diagnostics":
        report = build_diagnostics()
        return _render(report, args.output_format) if args.output_format == "json" else render_diagnostics_text(report)
    if command == "history":
        report = build_history(_report_paths(args))
        return _render(report, args.output_format) if args.output_format == "json" else render_history_text(report)
    if command == "identity":
        fx = json.loads(Path(args.fx_rates).read_text(encoding="utf-8")) if getattr(args, "fx_rates", None) else None
        report = build_identity_coverage(_report_paths(args), base_currency=args.base_currency, fx_rates=fx)
        if args.output_format == "json":
            return _render(report, "json")
        lines = [f"Instrument identity coverage (files: {', '.join(report['files'])})"]
        for broker, stats in report.get("brokers", {}).items():
            lines.append(f"- {broker}: {stats['resolved']}/{stats['positions']} resolved ({stats['count_pct']}% by count, {stats['nav_pct']}% by NAV)")
        return "\n".join(lines) + "\n"
    fx = None
    if getattr(args, "fx_rates", None):
        fx = json.loads(Path(args.fx_rates).read_text(encoding="utf-8"))
    report = build_reconciliation(_report_paths(args), base_currency=args.base_currency, fx_rates=fx, tolerance=args.tolerance)
    return _render(report, args.output_format) if args.output_format == "json" else render_reconciliation_text(report)


def _run_coverage_command(args) -> str:
    brokers = [args.broker] if getattr(args, "broker", None) else ["ibkr", "etoro"]
    coverage = {broker: broker_coverage(broker) for broker in brokers}
    if args.output_format == "json":
        return json.dumps(coverage, sort_keys=True, indent=2, ensure_ascii=True) + "\n"
    return _render_coverage_text(coverage)


def _atomic_portfolio_write(path: Path, portfolio: dict) -> None:
    """Replace the portfolio only after a fully flushed owner-only write."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".invest-broker-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(portfolio, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        Path(temporary).replace(path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _read_portfolio(path: Path, currency: str, portfolio_id: str = DEFAULT_PORTFOLIO_ID) -> dict:
    if path.is_symlink():
        raise BrokerError("Portfolio path must not be a symbolic link")
    if not path.exists():
        return new_portfolio(base_currency=currency, portfolio_id=portfolio_id)
    with path.open(encoding="utf-8") as stream:
        data = json.load(stream)
    if not isinstance(data, dict):
        raise BrokerError("Invalid portfolio document")
    return data


def _save_evidence(store, profile: str, acquisition, accepted_ids: set[str]) -> None:
    evidence = {hashlib.sha256(raw).hexdigest(): (name, raw, kind) for name, raw, kind in acquisition.evidence}
    for batch in acquisition.batches:
        if batch.get("import_id") not in accepted_ids:
            continue
        digest = batch.get("source_sha256")
        accounts = batch.get("accounts")
        if digest not in evidence or not isinstance(accounts, dict) or len(accounts) != 1:
            raise BrokerError("Accepted account snapshot lacks private evidence")
        name, raw, kind = evidence[digest]
        broker = batch.get("broker") or "ibkr"
        environment = batch.get("environment") or "real"
        store.save_raw_evidence(broker=broker, environment=environment, profile=profile, account_ref=next(iter(accounts)), name=name, content=raw, content_type=kind, fetched_at=batch["fetched_at"])


def _sync_gateway(args, connector, store, profile):
    return _sync_acquisition_to_file(args, connector.fetch(), store, profile)


def _sync_flex(args, connector, client, store, profile):
    return _sync_acquisition_to_file(args, connector.fetch(client), store, profile)


def _sync_acquisition_to_file(args, acquisition, store, profile):
    broker = getattr(args, "broker", None) or "ibkr"
    path = resolve_portfolio_path(args.portfolio, broker, getattr(args, "portfolio_id", DEFAULT_PORTFOLIO_ID))
    if args.dry_run:
        result = sync_acquisition(_read_portfolio(path, args.base_currency, getattr(args, "portfolio_id", DEFAULT_PORTFOLIO_ID)), acquisition)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = path.parent / f".{path.name}.broker.lock"
        lock = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            info = os.fstat(lock)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1:
                raise BrokerError("Portfolio lock is not private")
            fcntl.flock(lock, fcntl.LOCK_EX)
            existing = _read_portfolio(path, args.base_currency, getattr(args, "portfolio_id", DEFAULT_PORTFOLIO_ID))
            prior_ids = {row.get("import_id") for row in existing.get("imports", [])}
            result = sync_acquisition(existing, acquisition)
            if result.status["accepted"]:
                accepted_ids = {row.get("import_id") for row in result.portfolio.get("imports", [])} - prior_ids
                _save_evidence(store, profile, acquisition, accepted_ids)
                _atomic_portfolio_write(path, result.portfolio)
        finally:
            os.close(lock)
    return {"status": "partial" if acquisition.warnings or result.status["rejected"] else "complete", "read_only": True, "dry_run": args.dry_run, **result.status, "warnings": acquisition.warnings}


def _render(payload: dict, output_format: str) -> str:
    if output_format == "json":
        return json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=True) + "\n"
    return "\n".join(f"{key}={value}" for key, value in payload.items()) + "\n"


def _run_flex(args, store, env_map) -> dict:
    """Test or sync the IBKR Flex source (generate, poll, normalize)."""
    config = load_ibkr_config(profile=getattr(args, "profile", None) or "default", env_map=env_map)
    connector = IbkrFlexConnector(config)
    client = IbkrFlexClient(BrokerHttpClient(store=store), config["ibkr_flex"].get("token"))
    if args.brokers_command == "test":
        acquisition = connector.fetch(client)
        positions = sum(len(batch.get("lots", [])) for batch in acquisition.batches)
        return {"status": "partial" if acquisition.warnings else "connected", "read_only": True, "source": "ibkr_flex", "statements": len(acquisition.batches), "position_count": positions}
    return _sync_flex(args, connector, client, store, config["profile"])


def _gateway_config(args, env_map, *, port=None):
    config = load_ibkr_config(profile=getattr(args, "profile", None) or "default", env_map=env_map)
    if not config["gateway_enabled"]:
        raise BrokerConfigurationError("IBKR Gateway is disabled; set IBKR_GATEWAY_ENABLED=true to opt in")
    if port is not None:
        config["gateway_url"] = f"https://localhost:{port}/v1/api"
    return config


def _run_gateway_command(args, *, env_map=None):
    """Start the local Gateway, open a same-machine login browser and cache the session."""
    config = _gateway_config(args, env_map)
    try:
        if gateway_listening(config["gateway_url"]):
            opened = open_browser("https://localhost:5000/sso/Login?forwardTo=22")
            lines = [f"Gateway listening at {config['gateway_url'].removesuffix('/v1/api')}", opened["message"], "Then run: invest brokers test ibkr"]
            if args.output_format == "json":
                return _render({"status": "listening", "read_only": True, "browser_opened": opened["opened"], "browser_reused": opened["reused"]}, "json")
            return "\n".join(lines) + "\n"
        raise GatewayLauncherError("Local Gateway is not listening; start clientportal.gw with bin/run.sh root/conf.yaml first")
    except GatewayLauncherError as exc:
        raise BrokerConfigurationError(str(exc)) from None


def _run_login_command(args, *, env_map=None):
    """Log in once, verify the read-only session and cache it for the UTC day."""
    config = _gateway_config(args, env_map)
    active_store = PrivateBrokerStore()
    try:
        if gateway_listening(config["gateway_url"]):
            opened = open_browser("https://localhost:5000/sso/Login?forwardTo=22")
        else:
            opened = {"opened": False, "reused": False, "message": "Gateway is not listening"}
        state = prepare_session(config, active_store, wait_seconds=float(args.wait))
    except GatewayLauncherError as exc:
        raise BrokerConfigurationError(str(exc)) from None
    state["browser_opened"] = opened["opened"]
    return _render(state, args.output_format)


def handle_brokers(args, *, env_map: dict[str, str] | None = None, store=None) -> str:  # pylint: disable=too-many-return-statements
    """Handle broker diagnostics, setup, coverage and explicitly opted-in reads."""
    command = args.brokers_command
    if command == "status":
        status = configuration_status(profile=args.profile, env_map=env_map, store=store)
        return _render(status, args.output_format)
    if command == "setup":
        return render_setup_text(args.broker)
    if command == "snapshot":
        args.brokers_command = "sync"
        args.all_brokers = True
        args.dry_run = False
        args.portfolio = None
        args.base_currency = "EUR"
        return _run_test_or_sync(args, env_map=env_map, store=store)
    if command == "coverage":
        return _run_coverage_command(args)
    if command in {"reconcile", "history", "diagnostics", "identity"}:
        return _run_report_command(args)
    if command == "gateway":
        return _run_gateway_command(args, env_map=env_map)
    if command == "login":
        return _run_login_command(args, env_map=env_map)
    if command in {"test", "sync"}:
        return _run_test_or_sync(args, env_map=env_map, store=store)
    raise ValueError(f"unsupported brokers command: {command}")


def _run_test_or_sync(args, *, env_map, store) -> str:
    active_store = store if store is not None else PrivateBrokerStore()
    if getattr(args, "all_brokers", False):
        brokers = ["ibkr", "etoro"]
    elif args.broker:
        brokers = [args.broker]
    else:
        raise BrokerConfigurationError("specify a broker or --all")
    if len(brokers) == 1:
        return _render_payload(_run_single_broker(args, brokers[0], active_store, env_map), args.output_format)
    results = {broker: _run_single_broker(args, broker, active_store, env_map) for broker in brokers}
    if args.output_format == "json":
        return json.dumps(results, sort_keys=True, indent=2, ensure_ascii=True) + "\n"
    return "\n".join(f"[{broker}] " + " ".join(f"{key}={value}" for key, value in payload.items()) for broker, payload in results.items()) + "\n"


def _render_payload(payload: dict, output_format: str) -> str:
    if output_format == "json":
        return json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=True) + "\n"
    return "\n".join(f"{key}={value}" for key, value in payload.items()) + "\n"


def _run_single_broker(args, broker: str, active_store, env_map) -> dict:
    """Run one broker's test/sync and return the safe payload dict."""
    previous = getattr(args, "broker", None)
    args.broker = broker
    try:
        if broker == "ibkr-flex":
            return _run_flex(args, active_store, env_map)
        if broker == "etoro":
            config = load_etoro_config(profile=getattr(args, "profile", None) or "default", env_map=env_map)
            connector = EToroClient(config, store=active_store)
            if args.brokers_command == "test":
                return connector.test_connection()
            return _sync_gateway(args, connector, active_store, config["profile"])
        config = _gateway_config(args, env_map)
        try:
            prepare_session(config, active_store, open_login=args.brokers_command == "sync")
        except GatewayLauncherError as exc:
            raise BrokerConfigurationError(str(exc)) from None
        connector = IbkrGatewayClient(config, store=active_store)
        if args.brokers_command == "test":
            return connector.test_connection()
        return _sync_gateway(args, connector, active_store, config["profile"])
    finally:
        args.broker = previous
