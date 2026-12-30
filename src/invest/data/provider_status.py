"""Diagnostic provider status and configuration summary."""

import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ..artifacts import iso_utc
from ..config import fixtures_dir
from .policies import DEFAULT_PROVIDER_POLICIES
from .resilience import shared_quota_path


@dataclass(frozen=True)
class ProviderDefinition:
    """Provider metadata used by the diagnostic status command."""

    provider_id: str
    name: str
    policy_id: str | None
    env_var: str | None = None
    key_required: bool = False
    integrated: bool = True
    mode: str = "live"
    note: str = ""


PROVIDERS = [
    ProviderDefinition(
        "sec",
        "SEC EDGAR",
        "sec",
        "SEC_USER_AGENT_CONTACT",
        True,
        True,
        "live",
        "Requires declared contact email in SEC_USER_AGENT_CONTACT",
    ),
    ProviderDefinition("gleif", "GLEIF", "gleif", None, False, True, "live", "Public API"),
    ProviderDefinition(
        "openfigi",
        "OpenFIGI",
        "openfigi",
        "OPENFIGI_API_KEY",
        False,
        True,
        "live",
        "Anonymous tier works; optional key raises limits",
    ),
    ProviderDefinition(
        "marketstack",
        "Marketstack",
        "marketstack",
        "MARKETSTACK_API_KEY",
        True,
        True,
        "live",
        "Existing configured key required for live calls",
    ),
    ProviderDefinition(
        "finnhub",
        "Finnhub",
        "finnhub",
        "FINNHUB_API_KEY",
        True,
        True,
        "live",
        "Existing configured key required for live calls",
    ),
    ProviderDefinition("fmp", "FMP", "fmp", "FMP_API_KEY", True, True, "live", "Existing configured key required for live calls"),
    ProviderDefinition(
        "eodhd",
        "EODHD",
        "eodhd",
        "EODHD_API_KEY",
        True,
        True,
        "live",
        "Existing configured key required; EOD-only plan",
    ),
    ProviderDefinition("ecb", "ECB Data Portal", "ecb", None, False, True, "live", "Public API"),
    ProviderDefinition(
        "esef",
        "ESEF",
        "esef",
        None,
        False,
        True,
        "live",
        "Known recorded issue: validation endpoint TLS timeout/403; publication date recovered from secondary mirror",
    ),
    ProviderDefinition("mops", "TWSE / MOPS", "mops", None, False, True, "live", "Taiwan MOPS public filings"),
    ProviderDefinition(
        "cboe",
        "Cboe",
        "cboe",
        None,
        False,
        True,
        "snapshot",
        "Recorded daily VIX/SPX snapshot; live refresh not wired in CLI",
    ),
    ProviderDefinition(
        "treasury",
        "US Treasury",
        "treasury",
        None,
        False,
        True,
        "snapshot",
        "Recorded yield-curve snapshot; live refresh not wired in CLI",
    ),
    ProviderDefinition(
        "worldbank",
        "World Bank",
        "worldbank",
        None,
        False,
        True,
        "snapshot",
        "Recorded annual indicator snapshot; live refresh not wired in CLI",
    ),
    ProviderDefinition(
        "federalregister",
        "Federal Register",
        "federalregister",
        None,
        False,
        True,
        "snapshot",
        "Recorded event document snapshot; live refresh not wired in CLI",
    ),
    ProviderDefinition(
        "fred",
        "FRED",
        None,
        "FRED_API_KEY",
        True,
        False,
        "unconfigured",
        "Free key needed for live FRED/ALFRED macro vintages",
    ),
    ProviderDefinition(
        "edinet",
        "EDINET",
        None,
        "EDINET_API_KEY",
        True,
        False,
        "unconfigured",
        "Free registration key needed for Japan local filings",
    ),
    ProviderDefinition(
        "opendart",
        "OpenDART",
        None,
        "OPENDART_API_KEY",
        True,
        False,
        "unconfigured",
        "Free key needed; Korea local integration not implemented",
    ),
    ProviderDefinition(
        "equibles",
        "Equibles",
        "equibles",
        "EQUIBLES_API_KEY",
        True,
        True,
        "live",
        "Equibles REST API: Free 100 requests/day, Plus 10,000 requests/day shared with MCP; automated budget default 8,000/day (INVEST_EQUIBLES_DAILY_BUDGET)",
    ),
    ProviderDefinition(
        "openai",
        "OpenAI",
        "openai",
        "OPENAI_API_KEY",
        True,
        True,
        "live",
        "Live AI research with budget guard; token usage and estimated cost recorded",
    ),
    ProviderDefinition(
        "openrouter",
        "OpenRouter",
        "openrouter",
        "OPENROUTER_API_KEY",
        True,
        True,
        "live",
        "Selectable via INVEST_AI_PROVIDER=openrouter; live AI research with budget guard; only the matching provider key is used",
    ),
]


def _load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _credential_ok(definition: ProviderDefinition, env_map: dict) -> tuple[bool, str]:
    if definition.env_var is None:
        return True, ""
    value = str(env_map.get(definition.env_var, "")).strip()
    placeholder = value in ("", "you@example.com") or value.endswith(".invalid")
    if definition.env_var == "SEC_USER_AGENT_CONTACT":
        placeholder = placeholder or "@" not in value
    if placeholder:
        if not definition.key_required:
            return True, ""
        return False, f"Missing or placeholder {definition.env_var}"
    return True, ""


def _recorded_esef_issue(fixtures: Path) -> str:
    path = fixtures / "statements" / "ferrari_esef_2025.json"
    payload = _load_json(path)
    metadata = payload.get("provider_metadata", {}) if payload else {}
    if metadata.get("validation_messages_status") == "unavailable":
        return "ESEF validation endpoint unavailable (TLS timeout/403); publication date from secondary mirror"
    return ""


def _build_provider_row(
    definition: ProviderDefinition,
    env_map: dict,
    metrics_by_provider: dict,
    quota_payload: dict,
    today: str,
    esef_issue: str,
) -> dict:
    credential_ok, credential_note = _credential_ok(definition, env_map)
    row = {
        "provider_id": definition.provider_id,
        "provider": definition.name,
        "status": "Healthy",
        "requests_today": 0,
        "cache_hit_pct": None,
        "errors": None,
        "notes": definition.note,
    }
    if not credential_ok:
        row["status"] = "Missing key"
        row["notes"] = credential_note
        return row
    if not definition.integrated:
        row["status"] = "Unconfigured"
        return row
    provider_metrics = metrics_by_provider.get(definition.policy_id, {})
    requests = int(provider_metrics.get("requests", 0))
    errors = int(provider_metrics.get("errors", 0))
    quota_state = quota_payload.get(definition.policy_id, {})
    if requests == 0 and quota_state.get("day") == today:
        requests = int(quota_state.get("day_count", 0))
    cache_hits = int(provider_metrics.get("cache_hits", 0))
    row["requests_today"] = requests
    row["errors"] = errors
    if requests > 0:
        row["cache_hit_pct"] = cache_hits / requests
    policy = DEFAULT_PROVIDER_POLICIES.get(definition.policy_id or "")
    day_quota = policy.daily_quota if policy else None
    provider_remaining = None
    if quota_state.get("day") == today and quota_state.get("provider_remaining_day") == today and quota_state.get("provider_remaining") is not None:
        try:
            provider_remaining = int(quota_state["provider_remaining"])
        except (TypeError, ValueError):
            provider_remaining = None
    if provider_remaining is not None:
        row["provider_quota_remaining"] = provider_remaining
    if policy and quota_state.get("day") == today and day_quota is not None and int(quota_state.get("day_count", 0)) >= day_quota:
        row["status"] = "Degraded"
        row["notes"] = f"Daily quota reached ({day_quota}); {definition.note}".strip()
    elif provider_remaining is not None and provider_remaining <= 0:
        row["status"] = "Degraded"
        row["notes"] = f"Provider-reported daily quota exhausted; {definition.note}".strip()
    elif errors > 0:
        row["status"] = "Degraded"
        error_types = provider_metrics.get("errors_by_type", {})
        detail = ", ".join(f"{name}:{count}" for name, count in sorted(error_types.items()))
        row["notes"] = f"Recent errors ({detail})" if detail else "Recent errors"
    elif definition.provider_id == "esef" and requests == 0 and esef_issue:
        row["status"] = "Degraded"
        row["notes"] = esef_issue
    return row


def build_provider_status_report(
    cache_dir: str | Path = ".cache/invest",
    env_map: dict | None = None,
    now: datetime | None = None,
) -> dict:
    """Build a local provider health/configuration and daily-usage report."""
    now = now or datetime.now(UTC)
    env_map = dict(os.environ if env_map is None else env_map)
    cache = Path(cache_dir)
    http_dir = cache / "http"
    metrics_payload = _load_json(http_dir / "metrics.json")
    today = now.astimezone(UTC).date().isoformat()
    metrics_by_provider = metrics_payload.get("providers", {}) if metrics_payload.get("date") == today else {}
    quota_payload = _load_json(http_dir / "quotas.json")
    shared_equibles_path = shared_quota_path("equibles", cache_base=cache)
    if shared_equibles_path is not None and shared_equibles_path != http_dir / "quotas.json":
        shared_payload = _load_json(shared_equibles_path)
        if isinstance(shared_payload.get("equibles"), dict):
            quota_payload = {**quota_payload, "equibles": shared_payload["equibles"]}
    esef_issue = _recorded_esef_issue(fixtures_dir())
    rows = [
        _build_provider_row(
            definition,
            env_map,
            metrics_by_provider,
            quota_payload,
            today,
            esef_issue,
        )
        for definition in PROVIDERS
    ]
    summary = {
        "total": len(rows),
        "healthy": sum(1 for row in rows if row["status"] == "Healthy"),
        "degraded": sum(1 for row in rows if row["status"] == "Degraded"),
        "missing_key": sum(1 for row in rows if row["status"] == "Missing key"),
        "unconfigured": sum(1 for row in rows if row["status"] == "Unconfigured"),
    }
    return {
        "title": "Provider status",
        "generated_at": iso_utc(now),
        "date": today,
        "cache_dir": str(cache),
        "summary": summary,
        "providers": rows,
    }
