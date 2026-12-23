"""Offline CLI scaffolding for broker configuration status and setup guidance."""

from __future__ import annotations

import argparse
import json

from .config import configuration_status

BROKER_SETUP_GUIDE = "docs/07_2_broker_integration.md"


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
  - Use read-only IBKR Flex Web Service credentials, or explicitly opt in to a local
    Client Portal Gateway session. No trading or write access is requested.
  - This command makes no broker network calls and does not test credentials.
  - No broker test, sync, or trading commands are implemented yet.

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
  IBKR_GATEWAY_ENABLED=false
  IBKR_GATEWAY_URL=https://localhost:5000/v1/api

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
"""

ETORO_SETUP_TEXT = """eToro setup guidance (offline)
Complete official setup guide: docs/07_2_broker_integration.md

Read-only scope
  - Create personal API credentials with read-only permissions in the eToro portal.
  - This command makes no broker network calls and does not test credentials.
  - No broker test, sync, or trading commands are implemented yet.

Real-environment configuration (set locally; never commit or share values):
  ETORO_API_KEY=<eToro API key>
  ETORO_USER_KEY=<eToro user key>
  ETORO_ENVIRONMENT=real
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
"""


def render_setup_text(broker: str) -> str:
    """Return static read-only setup guidance for one broker without secrets."""
    if broker == "ibkr":
        return IBKR_SETUP_TEXT
    if broker == "etoro":
        return ETORO_SETUP_TEXT
    raise ValueError(f"unsupported broker setup target: {broker}")


def handle_brokers(args, *, env_map: dict[str, str] | None = None, store=None) -> str:
    """Handle offline broker status and setup guidance commands."""
    if args.brokers_command == "status":
        status = configuration_status(profile=args.profile, env_map=env_map, store=store)
        if args.output_format == "json":
            return json.dumps(status, sort_keys=True, indent=2, ensure_ascii=True) + "\n"
        return render_status_text(status)
    if args.brokers_command == "setup":
        return render_setup_text(args.broker)
    raise ValueError(f"unsupported brokers command: {args.brokers_command}")
