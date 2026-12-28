"""Launch a same-machine browser for the local IBKR Gateway and verify its session."""

from __future__ import annotations

import os
import shutil
import signal
import socket
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from .errors import BrokerConfigurationError, BrokerError
from .ibkr_gateway import IbkrGatewayClient
from .ibkr_gateway_setup import MARKER_NAME, GatewaySetupError, ensure_gateway_installed, gateway_ca_bundle_path, resolve_gateway_dir
from .storage import PrivateBrokerStore

BROWSER_NAMES = ("google-chrome", "chromium", "chromium-browser")
BROWSERS_DIR = Path.home() / ".cache" / "ms-playwright"
BROWSER_PROFILE = Path.home() / ".cache" / "invest-ibkr-browser"
BROWSER_STATE = "ibkr_gateway_browser"
LOGIN_URL = "https://localhost:5000/sso/Login?forwardTo=22"
GATEWAY_START_TIMEOUT = 30.0
LOGIN_POLL_SECONDS = 6.0
BROWSER_CLOSE_TIMEOUT = 5.0
BROWSER_CLOSE_GRACE_SECONDS = 15.0
GATEWAY_NOT_LISTENING = (
    "Local IBKR Gateway is not listening. Run 'invest brokers gateway' to install and start it automatically, "
    "or check the IBKR_GATEWAY_DIR override and see docs/broker_integration.md."
)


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


def _running_browser_pid() -> int | None:
    """Return the main dedicated profile browser process, if one is open."""
    try:
        output = subprocess.run(["pgrep", "-f", str(BROWSER_PROFILE)], text=True, capture_output=True, check=False).stdout
    except OSError:
        return None
    for token in output.split():
        if not token.isdigit():
            continue
        pid = int(token)
        try:
            arguments = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        except OSError:
            return pid
        if not arguments or not arguments[0]:
            continue
        if any(argument.startswith(b"--type=") for argument in arguments):
            continue
        if b"chrome" in arguments[0].lower() or b"chromium" in arguments[0].lower():
            return pid
    return None


def _already_running(browser: str) -> bool:
    del browser
    return _running_browser_pid() is not None


def browser_running(pid: int | None) -> bool:
    """Return whether the login browser process is still alive."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        if os.waitpid(pid, os.WNOHANG)[0] == pid:
            return False
    except ChildProcessError:
        pass
    except OSError:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def open_browser(url: str, *, reuse: bool = True) -> dict:
    """Open the Gateway login page in a dedicated browser profile on this machine."""
    running_pid = _running_browser_pid() if reuse else None
    if running_pid is not None:
        return {"opened": False, "reused": True, "pid": running_pid, "message": "Browser already open; complete the login there."}
    browser = find_browser()
    BROWSER_PROFILE.mkdir(mode=0o700, parents=True, exist_ok=True)
    BROWSER_PROFILE.chmod(0o700)
    command = [browser, f"--user-data-dir={BROWSER_PROFILE}", "--no-first-run", "--no-default-browser-check", "--ignore-certificate-errors", "--new-window", url]
    try:
        process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)  # pylint: disable=consider-using-with
    except OSError:
        raise GatewayLauncherError("Could not launch the browser for the local Gateway") from None
    return {"opened": True, "reused": False, "pid": process.pid, "message": "Log in with 2FA until 'Client login succeeds'."}


def close_browser(pid: int | None, *, timeout: float = BROWSER_CLOSE_TIMEOUT) -> bool:
    """Terminate the dedicated login browser process group started by open_browser."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.killpg(pid, signal.SIGTERM)
    except OSError:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            return False
    deadline = time.monotonic() + max(0.0, timeout)
    while time.monotonic() < deadline:
        try:
            if os.waitpid(pid, os.WNOHANG)[0] == pid:
                return True
        except ChildProcessError:
            try:
                os.kill(pid, 0)
            except OSError:
                return True
        except OSError:
            return False
        time.sleep(0.1)
    try:
        os.killpg(pid, signal.SIGKILL)
    except OSError:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        os.waitpid(pid, 0)
    except OSError:
        pass
    return True


def _gateway_launch_command(directory: Path) -> list[str]:
    """Build the local Gateway command after validating the extracted layout."""
    if not directory.is_dir():
        raise GatewayLauncherError(f"IBKR_GATEWAY_DIR is not a directory: {directory}; {GATEWAY_NOT_LISTENING}")
    if not (directory / "root" / "conf.yaml").is_file():
        raise GatewayLauncherError(f"IBKR_GATEWAY_DIR is missing root/conf.yaml: {directory}; {GATEWAY_NOT_LISTENING}")
    if os.name == "nt":
        script = directory / "bin" / "run.bat"
        if not script.is_file():
            raise GatewayLauncherError(f"IBKR_GATEWAY_DIR is missing bin/run.bat: {directory}; {GATEWAY_NOT_LISTENING}")
        return ["cmd", "/c", str(script), "root/conf.yaml"]
    script = directory / "bin" / "run.sh"
    if not script.is_file():
        raise GatewayLauncherError(f"IBKR_GATEWAY_DIR is missing bin/run.sh: {directory}; {GATEWAY_NOT_LISTENING}")
    if not os.access(script, os.X_OK):
        raise GatewayLauncherError(f"IBKR_GATEWAY_DIR bin/run.sh is not executable: {script}")
    return [str(script), "root/conf.yaml"]


def _adopt_managed_ca(config: dict) -> None:
    directory = resolve_gateway_dir(config)
    ca_bundle = gateway_ca_bundle_path(directory)
    if ca_bundle.is_file() and (directory / MARKER_NAME).is_file():
        config["gateway_ca_bundle"] = str(ca_bundle)


def ensure_gateway_running(config: dict, *, timeout: float = GATEWAY_START_TIMEOUT) -> dict:
    """Return a listening local Gateway, installing and starting clientportal.gw when needed."""
    url = config.get("gateway_url", "https://localhost:5000/v1/api")
    if gateway_listening(url):
        _adopt_managed_ca(config)
        return {"started": False, "listening": True, "url": url}
    try:
        directory, ca_bundle = ensure_gateway_installed(config)
    except GatewaySetupError as exc:
        raise GatewayLauncherError(str(exc)) from None
    config["gateway_ca_bundle"] = ca_bundle
    command = _gateway_launch_command(directory)
    try:
        subprocess.Popen(command, cwd=directory, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)  # pylint: disable=consider-using-with
    except OSError:
        raise GatewayLauncherError(f"Could not start the IBKR Gateway from {directory}; check Java and run 'bin/run.sh root/conf.yaml' manually") from None
    if not gateway_listening(url, timeout=timeout):
        raise GatewayLauncherError(f"Started the IBKR Gateway from {directory} but it is not listening at {url}; check its console output and Java installation")
    return {"started": True, "listening": True, "url": url}


def verify_session(store: PrivateBrokerStore, config: dict, *, wait_seconds: float = 0.0, browser_pid: int | None = None) -> dict:
    """Confirm the Gateway session with one read-only tickle and cache its UTC date."""
    client = IbkrGatewayClient(config, store=store)
    deadline = time.monotonic() + max(0.0, wait_seconds)
    browser_closed_deadline = None
    while True:
        try:
            state = client.session_state()
        except BrokerConfigurationError:
            raise
        except BrokerError:
            state = None
        if state and state.get("session") and state.get("authenticated") and state.get("established"):
            break
        now = time.monotonic()
        effective_deadline = deadline
        if browser_pid is not None and browser_closed_deadline is None and not browser_running(browser_pid):
            browser_closed_deadline = min(deadline, now + BROWSER_CLOSE_GRACE_SECONDS)
            effective_deadline = browser_closed_deadline
        elif browser_closed_deadline is not None:
            effective_deadline = browser_closed_deadline
        if now >= effective_deadline:
            if browser_closed_deadline is not None and now >= browser_closed_deadline:
                raise GatewayLauncherError("Login window was closed before IBKR confirmed an established session; run 'invest brokers login ibkr' again when ready")
            raise GatewayLauncherError("Gateway login is not complete; finish the browser login with 2FA, then rerun the command")
        time.sleep(min(LOGIN_POLL_SECONDS, max(0.0, effective_deadline - now)))
    today = datetime.now(UTC).date().isoformat()
    payload = {"status": "success", "result": "connected", "checked_at": datetime.now(UTC).isoformat()}
    store.write_state(BROWSER_STATE, payload)
    return {"date": today, "authenticated": True, "established": bool(state.get("established")), "account_count": state.get("account_count", 0)}


def prepare_session(config: dict, store: PrivateBrokerStore, *, wait_seconds: float = 0.0, open_login: bool = True) -> dict:
    """Ensure a same-day Gateway login exists, starting the Gateway and opening the browser when needed."""
    gateway = ensure_gateway_running(config)
    opened = {"opened": False, "reused": False, "pid": None}
    try:
        try:
            state = verify_session(store, config)
        except GatewayLauncherError:
            if not open_login:
                raise GatewayLauncherError("Gateway login is not complete; run 'invest brokers login ibkr' first") from None
            opened = open_browser(LOGIN_URL)
            state = verify_session(store, config, wait_seconds=wait_seconds, browser_pid=opened.get("pid"))
    finally:
        if opened.get("pid"):
            close_browser(opened["pid"])
    state = {
        "status": "success",
        "message": "IBKR login successful; session verified." if opened["opened"] else "Existing IBKR session verified.",
        **state,
    }
    state["gateway_started"] = gateway["started"]
    state["browser_opened"] = opened["opened"]
    state["cached_for_utc_date"] = datetime.now(UTC).date().isoformat()
    state["reauthentication"] = "IBKR requires a new browser login on the next UTC day"
    return state
