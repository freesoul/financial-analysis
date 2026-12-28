"""Offline broker configuration and redacted diagnostics."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlsplit

from .errors import BrokerConfigurationError
from .security import redact_value

IBKR_ENV_VARS = {
    "token": "IBKR_FLEX_TOKEN",
    "activity_query_id": "IBKR_FLEX_ACTIVITY_QUERY_ID",
    "portfolio_query_id": "IBKR_FLEX_PORTFOLIO_QUERY_ID",
    "trades_query_id": "IBKR_FLEX_TRADES_QUERY_ID",
    "token_expires": "IBKR_FLEX_TOKEN_EXPIRES",
    "token_created_at": "IBKR_FLEX_TOKEN_CREATED_AT",
    "gateway_enabled": "IBKR_GATEWAY_ENABLED",
    "gateway_url": "IBKR_GATEWAY_URL",
    "gateway_ca_bundle": "IBKR_GATEWAY_CA_BUNDLE",
    "gateway_dir": "IBKR_GATEWAY_DIR",
}
ETORO_ENV_VARS = {
    "api_key": "ETORO_API_KEY",
    "user_key": "ETORO_USER_KEY",
    "environment": "ETORO_ENVIRONMENT",
    "sync_enabled": "ETORO_SYNC_ENABLED",
    "demo_api_key": "ETORO_DEMO_API_KEY",
    "demo_user_key": "ETORO_DEMO_USER_KEY",
    "api_key_expires": "ETORO_KEY_EXPIRES",
    "api_key_created_at": "ETORO_KEY_CREATED_AT",
    "demo_key_expires": "ETORO_DEMO_KEY_EXPIRES",
    "demo_key_created_at": "ETORO_DEMO_KEY_CREATED_AT",
}
REQUIRED_FIELDS = {"ibkr_flex": {"token", "activity_query_id"}, "ibkr_gateway": {"gateway_enabled"}, "etoro": {"api_key", "user_key"}}


def _profile(profile: str | None, env_map: dict[str, str]) -> str:
    value = profile or env_map.get("INVEST_BROKER_PROFILE") or "default"
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", value):
        raise BrokerConfigurationError("invalid broker profile")
    return value


def _profile_key(base: str, profile: str) -> str:
    return base if profile == "default" else f"{base}__{profile.upper()}"


def available_profiles(env_map: dict[str, str] | None = None) -> list[str]:
    """Discover profiles only from unambiguous double-underscore suffixes."""
    env_map = env_map if env_map is not None else os.environ
    profiles = {"default"}
    for key in env_map:
        for prefix in ("IBKR_FLEX_TOKEN__", "ETORO_API_KEY__", "ETORO_DEMO_API_KEY__"):
            if key.startswith(prefix):
                suffix = key[len(prefix) :].lower()
                if re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", suffix):
                    profiles.add(suffix)
    return sorted(profiles)


@dataclass
class FieldStatus:
    """A field value that cannot be disclosed through repr or status."""

    name: str
    env_var: str
    configured: bool
    secret: bool
    value: str | None = field(default=None, repr=False)

    def to_dict(self) -> dict:
        """Return presence only: configuration values may contain secrets."""
        return {"name": self.name, "env_var": self.env_var, "configured": self.configured, "secret": self.secret, "value": redact_value(self.value)}


@dataclass
class ExpirationDiagnostic:
    """Validated expiration metadata."""

    status: str
    message: str
    expires_at: str | None = None
    days_remaining: int | None = None
    rotation_recommended: bool = False

    def to_dict(self) -> dict:
        """Return diagnostic fields."""
        return vars(self).copy()


@dataclass
class BrokerConfig:
    """Resolved profile configuration; values are omitted from repr."""

    broker: str
    profile: str
    fields: dict[str, FieldStatus] = field(default_factory=dict, repr=False)
    environment: str = "real"

    @property
    def configured(self) -> bool:
        """Require every field in the corresponding broker contract."""
        if self.broker == "ibkr_gateway":
            return (self.get("gateway_enabled") or "").lower() == "true"
        required = REQUIRED_FIELDS.get(self.broker, set())
        return bool(required) and all(name in self.fields and self.fields[name].configured for name in required)

    def get(self, name: str, default: str | None = None) -> str | None:
        """Return the requested value to the connector, not for logging."""
        item = self.fields.get(name)
        return item.value if item and item.configured else default

    def require(self, *names: str) -> dict[str, str]:
        """Return required values or a non-sensitive error."""
        if any(name not in self.fields or not self.fields[name].configured for name in names):
            raise BrokerConfigurationError("broker configuration is incomplete")
        return {name: self.fields[name].value for name in names}

    def redacted_status(self) -> dict:
        """Return a safe configuration status."""
        return {"broker": self.broker, "profile": self.profile, "environment": self.environment, "configured": self.configured, "fields": [item.to_dict() for item in self.fields.values()]}


def _expiration_diagnostic(expires: str | None, created_at: str | None, *, label: str, now: datetime | None = None) -> ExpirationDiagnostic:
    current = (now or datetime.now(UTC)).date()
    try:
        expiry = date.fromisoformat(expires) if expires else None
        created = date.fromisoformat(created_at) if created_at else None
    except ValueError:
        return ExpirationDiagnostic("invalid", f"{label} date is invalid.", rotation_recommended=True)
    if created and created > current:
        return ExpirationDiagnostic("invalid", f"{label} creation date is in the future.", rotation_recommended=True)
    rotate = bool(created and current - created > timedelta(days=180))
    if expiry is None:
        return ExpirationDiagnostic("expiry_not_configured", f"{label} expiry is not configured.", rotation_recommended=rotate)
    remaining = (expiry - current).days
    status = "expired" if remaining < 0 else "expiring_soon" if remaining <= 14 else "valid"
    return ExpirationDiagnostic(status, f"{label} expiry: {status}.", expiry.isoformat(), remaining, rotate or remaining <= 14)


def _fields(mapping: dict[str, str], profile: str, env_map: dict[str, str]) -> dict[str, FieldStatus]:
    result = {}
    for name, base in mapping.items():
        env_var = _profile_key(base, profile)
        value = env_map.get(env_var)
        result[name] = FieldStatus(name, env_var, bool(value), True, value)
    return result


def _gateway_url(value: str | None) -> str:
    url = value or "https://localhost:5000/v1/api"
    try:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.hostname not in {"localhost", "127.0.0.1", "::1"} or parts.username is not None or parts.password is not None:
            raise ValueError
        if parts.query or parts.fragment or parts.path != "/v1/api" or not 1 <= (443 if parts.port is None else parts.port) <= 65535:
            raise ValueError
    except ValueError as exc:
        raise BrokerConfigurationError("gateway URL must be an HTTPS loopback /v1/api endpoint") from exc
    return url


def _local_path(value: str | None, label: str) -> str | None:
    if value is None or value == "":
        return None
    if "\x00" in value or any(ord(char) < 32 for char in value):
        raise BrokerConfigurationError(f"{label} path is invalid")
    return value


def _gateway_ca_bundle(value: str | None) -> str | None:
    return _local_path(value, "gateway CA bundle")


def _gateway_dir(value: str | None) -> str | None:
    return _local_path(value, "gateway directory")


def load_ibkr_config(profile: str | None = None, env_map: dict[str, str] | None = None) -> dict:
    """Resolve one profile without falling back to default credentials."""
    env_map = env_map if env_map is not None else os.environ
    profile = _profile(profile, env_map)
    fields = _fields(IBKR_ENV_VARS, profile, env_map)
    fields["gateway_enabled"].value = (fields["gateway_enabled"].value or "false").lower()
    enabled = fields["gateway_enabled"].value
    if enabled not in {"true", "false"}:
        raise BrokerConfigurationError("gateway enabled must be true or false")
    return {
        "profile": profile,
        "ibkr_flex": BrokerConfig("ibkr_flex", profile, fields),
        "ibkr_gateway": BrokerConfig("ibkr_gateway", profile, fields),
        "gateway_enabled": enabled == "true",
        "gateway_url": _gateway_url(fields["gateway_url"].value),
        "gateway_ca_bundle": _gateway_ca_bundle(fields["gateway_ca_bundle"].value),
        "gateway_dir": _gateway_dir(fields["gateway_dir"].value),
        "token_expiration": _expiration_diagnostic(fields["token_expires"].value, fields["token_created_at"].value, label="IBKR token"),
    }


def load_etoro_config(profile: str | None = None, env_map: dict[str, str] | None = None) -> dict:
    """Resolve real or demo credentials without cross-environment fallback."""
    env_map = env_map if env_map is not None else os.environ
    profile = _profile(profile, env_map)
    fields = _fields(ETORO_ENV_VARS, profile, env_map)
    environment = fields["environment"].value or "real"
    if environment not in {"real", "demo"}:
        raise BrokerConfigurationError("eToro environment must be real or demo")
    real_configured = fields["api_key"].configured and fields["user_key"].configured
    demo_configured = fields["demo_api_key"].configured and fields["demo_user_key"].configured
    if environment == "demo":
        fields["api_key"] = fields["demo_api_key"]
        fields["user_key"] = fields["demo_user_key"]
    expiry_name = "demo_key_expires" if environment == "demo" else "api_key_expires"
    created_name = "demo_key_created_at" if environment == "demo" else "api_key_created_at"
    sync_enabled = (fields["sync_enabled"].value or "false").lower()
    if sync_enabled not in {"true", "false"}:
        raise BrokerConfigurationError("eToro sync enabled must be true or false")
    return {
        "profile": profile,
        "etoro": BrokerConfig("etoro", profile, fields, environment),
        "environment": environment,
        "real_configured": real_configured,
        "demo_configured": demo_configured,
        "base_url": "https://public-api.etoro.com/api/v1",
        "sync_enabled": sync_enabled == "true",
        "api_key_expiration": _expiration_diagnostic(fields[expiry_name].value, fields[created_name].value, label="eToro key"),
    }


def configuration_status(profile: str | None = None, env_map: dict[str, str] | None = None, store=None) -> dict:
    """Build an offline-only, redacted diagnostic report."""
    ibkr = load_ibkr_config(profile, env_map)
    etoro = load_etoro_config(profile, env_map)
    active = ibkr["profile"]
    flex = ibkr["ibkr_flex"]
    status = {
        "schema_version": "broker-config-v1",
        "active_profile": active,
        "available_profiles": available_profiles(env_map),
        "ibkr": {
            "flex_configured": flex.configured,
            "flex_requires": sorted(REQUIRED_FIELDS["ibkr_flex"]),
            "query_ids": {f"{name}_configured": flex.fields[f"{name}_query_id"].configured for name in ("activity", "portfolio", "trades")},
            "token_expiration": ibkr["token_expiration"].to_dict(),
            "gateway": {
                "enabled": ibkr["gateway_enabled"],
                "url": ibkr["gateway_url"],
                "requires_explicit_opt_in": True,
                "read_only": True,
                "ca_bundle_configured": bool(ibkr["gateway_ca_bundle"]),
                "gateway_dir_configured": bool(ibkr["gateway_dir"]),
                "brokerage_session_read_opt_in": False,
            },
            "fields": flex.redacted_status()["fields"],
        },
        "etoro": {
            "configured": etoro["etoro"].configured,
            "environment": etoro["environment"],
            "real_configured": etoro["real_configured"],
            "demo_configured": etoro["demo_configured"],
            "base_url": etoro["base_url"],
            "sync_enabled": etoro["sync_enabled"],
            "api_key_expiration": etoro["api_key_expiration"].to_dict(),
            "fields": etoro["etoro"].redacted_status()["fields"],
        },
    }
    if store is not None:
        status["private_storage"] = store.describe()
        status["last_verification"] = {
            "ibkr": store.read_state("last_verification_ibkr", profile=active, environment="real"),
            "etoro": store.read_state("last_verification_etoro", profile=active, environment=etoro["environment"]),
        }
    return status
