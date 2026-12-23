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
from .config import configuration_status, load_etoro_config, load_ibkr_config
from .errors import BrokerConfigurationError, BrokerError
from .etoro_gateway import EToroClient
from .ibkr_gateway import IbkrGatewayClient
from .ibkr_gateway_launcher import GatewayLauncherError, gateway_listening, open_browser, prepare_session
from .storage import PrivateBrokerStore
from .sync import sync_acquisition

BROKER_SETUP_GUIDE = "docs/07_2_broker_integration.md"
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
    if path.is_absolute() or path.parent != Path("."):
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
        command = brokers_sub.add_parser(name, help=f"{name.title()} the explicitly enabled read-only IBKR Gateway")
        command.add_argument("broker", choices=("ibkr", "etoro"))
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
Complete official setup guide: docs/07_2_broker_integration.md

Read-only scope
  - Explicitly opt in to a local Client Portal Gateway session. No trading or
    account-changing access is requested.
  - This command makes no broker network calls and does not test credentials.
  - Gateway test and sync use only read-only endpoints; live validation is pending.
  - Run the Gateway locally, log in manually in your browser and complete 2FA.

Flex Web Service configuration (set locally; never commit or share values):
  IBKR_FLEX_TOKEN=<Flex Web Service token>
  IBKR_FLEX_ACTIVITY_QUERY_ID=<Activity Flex query ID>
Optional query IDs for later statements and history:
  IBKR_FLEX_PORTFOLIO_QUERY_ID=<Portfolio Flex query ID>
  IBKR_FLEX_TRADES_QUERY_ID=<Trades Flex query ID>
Optional credential-age metadata (recommended):
  IBKR_FLEX_TOKEN_EXPIRES=<YYYY-MM-DD or ISO-8601 UTC>
  IBKR_FLEX_TOKEN_CREATED_AT=<YYYY-MM-DD or ISO-8601 UTC>
Optional local Client Portal Gateway (disabled by default; explicit opt-in required):
  IBKR_GATEWAY_ENABLED=true
  IBKR_GATEWAY_URL=https://localhost:5000/v1/api
  IBKR_GATEWAY_CA_BUNDLE=<optional trusted CA file>
  Certificate-chain verification is mandatory. For the bundled Gateway
  certificate, use a localhost certificate from a CA you trust and import it
  into root/vertx.jks; hostname matching applies to loopback only.
  Keep the Gateway running and authenticate again daily.

Profiles
  Append __<PROFILE> to variable names (for example IBKR_FLEX_TOKEN__PERSONAL) or set
  INVEST_BROKER_PROFILE / pass --profile to `invest brokers status`.

Portal steps
  Follow docs/07_2_broker_integration.md for exact IBKR portal navigation: enabling the
  Flex Web Service, token expiry and IP restrictions, Activity/Portfolio/Trades query
  templates (sections, columns, periods and XML detail), and mapping each query ID to
  the matching environment variable above.
  Official references:
    https://www.interactivebrokers.com/docs/web-api/flex-web-service/introduction
    https://www.interactivebrokers.com/docs/web-api/flex-web-service/using-flex-web-service/generate-the-report
    https://www.interactivebrokers.com/campus/ibkr-api-page/webapi-doc/

Check configuration presence only (offline):
  invest brokers status --format text
Start the local Gateway on the same machine and OS environment as the browser.
Once per UTC day, verify the read-only session:
  invest brokers login ibkr
Live read-only commands (reuse today's verified login):
  invest brokers test ibkr --profile default
  invest brokers sync ibkr --profile default --portfolio <private-portfolio.json> --dry-run
  invest brokers sync ibkr --profile default --portfolio <private-portfolio.json>
"""

ETORO_SETUP_TEXT = """eToro setup guidance (offline)
Complete official setup guide: docs/07_2_broker_integration.md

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
  Follow docs/07_2_broker_integration.md for exact eToro portal navigation: generating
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
    acquisition = connector.fetch()
    path = resolve_portfolio_path(args.portfolio, getattr(args, "broker", "ibkr"), getattr(args, "portfolio_id", DEFAULT_PORTFOLIO_ID))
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


def handle_brokers(args, *, env_map: dict[str, str] | None = None, store=None) -> str:
    """Handle broker diagnostics, setup, and explicitly opted-in gateway reads."""
    if args.brokers_command == "status":
        status = configuration_status(profile=args.profile, env_map=env_map, store=store)
        if args.output_format == "json":
            return json.dumps(status, sort_keys=True, indent=2, ensure_ascii=True) + "\n"
        return render_status_text(status)
    if args.brokers_command == "setup":
        return render_setup_text(args.broker)
    if args.brokers_command == "gateway":
        return _run_gateway_command(args, env_map=env_map)
    if args.brokers_command == "login":
        return _run_login_command(args, env_map=env_map)
    if args.brokers_command in {"test", "sync"}:
        active_store = store if store is not None else PrivateBrokerStore()
        if args.broker == "etoro":
            config = load_etoro_config(profile=getattr(args, "profile", None) or "default", env_map=env_map)
            connector = EToroClient(config, store=active_store)
            payload = connector.test_connection() if args.brokers_command == "test" else _sync_gateway(args, connector, active_store, config["profile"])
            if args.output_format == "json":
                return json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=True) + "\n"
            return "\n".join(f"{key}={value}" for key, value in payload.items()) + "\n"
        config = _gateway_config(args, env_map)
        try:
            prepare_session(config, active_store, open_login=args.brokers_command == "sync")
        except GatewayLauncherError as exc:
            raise BrokerConfigurationError(str(exc)) from None
        connector = IbkrGatewayClient(config, store=active_store)
        payload = connector.test_connection() if args.brokers_command == "test" else _sync_gateway(args, connector, active_store, config["profile"])
        if args.output_format == "json":
            return json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=True) + "\n"
        return "\n".join(f"{key}={value}" for key, value in payload.items()) + "\n"
    raise ValueError(f"unsupported brokers command: {args.brokers_command}")
