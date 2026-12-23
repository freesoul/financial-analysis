"""Launch a same-machine browser for the local IBKR Gateway and verify its session."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from .errors import BrokerConfigurationError, BrokerError
from .ibkr_gateway import IbkrGatewayClient
from .storage import PrivateBrokerStore

BROWSER_NAMES = ("google-chrome", "chromium", "chromium-browser")
BROWSERS_DIR = Path.home() / ".cache" / "ms-playwright"
BROWSER_PROFILE = Path.home() / ".cache" / "invest-ibkr-browser"
BROWSER_STATE = "ibkr_gateway_browser"
LOGIN_URL = "https://localhost:5000/sso/Login?forwardTo=22"


class GatewayLauncherError(RuntimeError):
    """The local Gateway browser could not be started."""


def find_browser() -> str:
    """Return an installed browser executable for the same-instant same-machine login."""
    for name in BROWSER_NAMES:
        path = shutil.which(name)
        if path:
            return path
    for candidate in sorted(BROWSERS_DIR.glob("chromium-*/chrome-linux64/chrome")):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    raise GatewayLauncherError("No browser found; install Chromium/Chrome in this environment (same machine as the Gateway)")


def gateway_listening(url: str, timeout: float = 5.0) -> bool:
    """Check that the local Gateway accepts TLS connections."""
    parts = urlsplit(url)
    hostname = parts.hostname or "localhost"
    port = parts.port or 443
    target = "127.0.0.1" if hostname == "localhost" else hostname
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((target, port), timeout=1):
                return True
        except OSError:
            time.sleep(0.5)
    return False


def _already_running(browser: str) -> bool:
    try:
        output = subprocess.run(["pgrep", "-f", str(BROWSER_PROFILE)], text=True, capture_output=True, check=False).stdout
    except OSError:
        return False
    return bool(output.strip())


def open_browser(url: str, *, reuse: bool = True) -> dict:
    """Open the Gateway login page in a dedicated browser profile on this machine."""
    if reuse and _already_running("browser"):
        return {"opened": False, "reused": True, "message": "Browser already open; complete the login there."}
    browser = find_browser()
    BROWSER_PROFILE.mkdir(mode=0o700, parents=True, exist_ok=True)
    BROWSER_PROFILE.chmod(0o700)
    command = [browser, f"--user-data-dir={BROWSER_PROFILE}", "--no-first-run", "--no-default-browser-check", "--ignore-certificate-errors", "--new-window", url]
    try:
        subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)  # pylint: disable=consider-using-with
    except OSError:
        raise GatewayLauncherError("Could not launch the browser for the local Gateway") from None
    return {"opened": True, "reused": False, "message": "Log in with 2FA until 'Client login succeeds'."}


def verify_session(store: PrivateBrokerStore, config: dict, *, wait_seconds: float = 0.0) -> dict:
    """Confirm the Gateway session with one read-only tickle and cache its UTC date."""
    client = IbkrGatewayClient(config, store=store)
    deadline = time.monotonic() + max(0.0, wait_seconds)
    while True:
        try:
            state = client.session_state()
        except BrokerConfigurationError:
            raise
        except BrokerError:
            state = None
        if state and state.get("session") and state.get("authenticated"):
            break
        if time.monotonic() >= deadline:
            raise GatewayLauncherError("Gateway login is not complete; finish the browser login with 2FA, then rerun the command")
        time.sleep(3.0)
    today = datetime.now(UTC).date().isoformat()
    payload = {"status": "success", "result": "connected", "checked_at": datetime.now(UTC).isoformat()}
    store.write_state(BROWSER_STATE, payload)
    return {"date": today, "authenticated": True, "established": bool(state.get("established")), "account_count": state.get("account_count", 0)}


def stored_session_date(store: PrivateBrokerStore) -> str | None:
    """Return the UTC date of the last verified login, without exposing session data."""
    state = store.read_state(BROWSER_STATE)
    checked = state.get("checked_at")
    if not checked:
        return None
    try:
        parsed = datetime.fromisoformat(checked)
    except ValueError:
        return None
    return parsed.astimezone(UTC).date().isoformat()


def session_is_fresh(store: PrivateBrokerStore) -> bool:
    """Treat a login as valid only on the same UTC day."""
    return stored_session_date(store) == datetime.now(UTC).date().isoformat()


def prepare_session(config: dict, store: PrivateBrokerStore, *, wait_seconds: float = 0.0, open_login: bool = True) -> dict:
    """Ensure a same-day Gateway login exists, opening the same-machine browser when needed."""
    url = config.get("gateway_url", "https://localhost:5000/v1/api")
    if not gateway_listening(url):
        raise GatewayLauncherError("Local Gateway is not listening; start it with 'invest brokers gateway'")
    try:
        state = verify_session(store, config)
    except GatewayLauncherError:
        if not open_login:
            raise GatewayLauncherError("Gateway login is not complete; run 'invest brokers login ibkr' first") from None
        open_browser(LOGIN_URL)
        state = verify_session(store, config, wait_seconds=wait_seconds)
    state["cached_for_utc_date"] = datetime.now(UTC).date().isoformat()
    state["reauthentication"] = "IBKR requires a new browser login on the next UTC day"
    return state
