"""Download, extract and provision the optional local IBKR Client Portal Gateway."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

GATEWAY_DOWNLOAD_URL = "https://download2.interactivebrokers.com/portal/clientportal.gw.zip"
GATEWAY_SETUP_GUIDE = "https://www.interactivebrokers.com/docs/web-api/authentication/cpgw/installation-authentication"
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_EXTRACTED_BYTES = 512 * 1024 * 1024
DOWNLOAD_TIMEOUT_SECONDS = 60.0
KEYTOOL_TIMEOUT_SECONDS = 60.0
MARKER_NAME = ".invest-gateway-ready"


class GatewaySetupError(RuntimeError):
    """The local IBKR Gateway could not be installed or provisioned."""


def default_gateway_home() -> Path:
    """Return the managed directory for the optional Gateway installation."""
    base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(base) / "invest" / "ibkr"


def default_gateway_dir() -> Path:
    """Return the managed extracted clientportal.gw directory."""
    return default_gateway_home() / "clientportal.gw"


def resolve_gateway_dir(config: dict) -> Path:
    """Use an explicit IBKR_GATEWAY_DIR when set, otherwise the managed directory."""
    value = config.get("gateway_dir")
    return Path(value).expanduser() if value else default_gateway_dir()


def gateway_ca_bundle_path(directory: Path) -> Path:
    """Return the CA bundle written for an Invest-provisioned Gateway certificate."""
    directory = directory.expanduser()
    if directory == default_gateway_dir():
        return default_gateway_home() / "localhost-ca.crt"
    return directory.parent / f".{directory.name}.invest-ca.crt"


def _script_name() -> str:
    return "run.bat" if os.name == "nt" else "run.sh"


def _layout_ready(directory: Path) -> bool:
    return (directory / "root" / "conf.yaml").is_file() and (directory / "bin" / _script_name()).is_file()


def _download_archive(destination: Path, *, url: str = GATEWAY_DOWNLOAD_URL) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "invest-broker-gateway-setup/0.1", "Accept": "application/zip"})
    digest = hashlib.sha256()
    total = 0
    try:
        with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response:
            if getattr(response, "status", 200) != 200:
                raise GatewaySetupError(f"IBKR Gateway download returned HTTP {response.status}")
            with destination.open("wb") as stream:
                while True:
                    chunk = response.read(65536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_ARCHIVE_BYTES:
                        raise GatewaySetupError("IBKR Gateway archive exceeded the size limit")
                    digest.update(chunk)
                    stream.write(chunk)
    except GatewaySetupError:
        raise
    except (OSError, urllib.error.URLError, ValueError):
        raise GatewaySetupError(f"Could not download the IBKR Gateway from {url}; install it manually per {GATEWAY_SETUP_GUIDE} and set IBKR_GATEWAY_DIR") from None
    destination.chmod(0o600)
    return digest.hexdigest()


def _extract_archive(archive_path: Path, destination: Path) -> None:
    try:
        with zipfile.ZipFile(archive_path) as archive:
            total = 0
            for info in archive.infolist():
                name = info.filename
                parts = PurePosixPath(name).parts
                if not name or name.startswith(("/", "\\")) or "\\" in name or ".." in parts or (parts and ":" in parts[0]):
                    raise GatewaySetupError("IBKR Gateway archive contains an unsafe path")
                if stat.S_ISLNK(info.external_attr >> 16):
                    raise GatewaySetupError("IBKR Gateway archive contains a symbolic link")
                total += max(0, info.file_size)
                if total > MAX_EXTRACTED_BYTES:
                    raise GatewaySetupError("IBKR Gateway archive expanded beyond the size limit")
            archive.extractall(destination)
    except GatewaySetupError:
        raise
    except (OSError, zipfile.BadZipFile):
        raise GatewaySetupError("Downloaded IBKR Gateway archive is invalid") from None


def _tls_settings(directory: Path) -> tuple[Path, str]:
    conf_path = directory / "root" / "conf.yaml"
    try:
        lines = conf_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        raise GatewaySetupError("IBKR Gateway root/conf.yaml is missing or unreadable") from None
    values = {}
    for line in lines:
        stripped = line.strip()
        if ":" not in stripped or stripped.startswith("#"):
            continue
        key, value = stripped.split(":", 1)
        if key in {"sslCert", "sslPwd"}:
            values[key] = value.strip().strip("\"'")
    cert_name = values.get("sslCert", "vertx.jks")
    password = values.get("sslPwd")
    if not cert_name or Path(cert_name).name != cert_name:
        raise GatewaySetupError("IBKR Gateway sslCert must be a file name inside root/")
    if not password:
        raise GatewaySetupError("IBKR Gateway root/conf.yaml does not define sslPwd")
    return directory / "root" / cert_name, password


def _keytool_path() -> str:
    keytool = shutil.which("keytool")
    if keytool:
        return keytool
    java = shutil.which("java")
    if java:
        candidate = Path(java).resolve().parent / "keytool"
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    raise GatewaySetupError(f"Java with keytool is required to generate the local Gateway certificate; install Java and retry ({GATEWAY_SETUP_GUIDE})")


def _run_keytool(arguments: list[str]) -> None:
    try:
        completed = subprocess.run([_keytool_path(), *arguments], capture_output=True, text=True, check=False, timeout=KEYTOOL_TIMEOUT_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        raise GatewaySetupError("Could not run keytool to generate the local Gateway certificate") from None
    if completed.returncode != 0:
        raise GatewaySetupError("Could not generate the local Gateway certificate; check the Java installation and retry")


def _provision_certificate(directory: Path, ca_bundle: Path) -> None:
    keystore, password = _tls_settings(directory)
    keystore.parent.mkdir(parents=True, exist_ok=True)
    ca_bundle.parent.mkdir(parents=True, exist_ok=True)
    temporary_keystore = keystore.with_name(f".{keystore.name}.tmp")
    temporary_ca = ca_bundle.with_name(f".{ca_bundle.name}.tmp")
    for path in (temporary_keystore, temporary_ca):
        path.unlink(missing_ok=True)
    try:
        _run_keytool(
            [
                "-genkeypair",
                "-alias",
                "localhost",
                "-keyalg",
                "RSA",
                "-keysize",
                "2048",
                "-validity",
                "3650",
                "-dname",
                "CN=localhost",
                "-ext",
                "SAN=dns:localhost,ip:127.0.0.1",
                "-ext",
                "bc:c",
                "-keystore",
                str(temporary_keystore),
                "-storetype",
                "JKS",
                "-storepass",
                password,
                "-keypass",
                password,
                "-noprompt",
            ]
        )
        _run_keytool(["-exportcert", "-alias", "localhost", "-keystore", str(temporary_keystore), "-storepass", password, "-rfc", "-file", str(temporary_ca)])
        temporary_keystore.chmod(0o600)
        temporary_ca.chmod(0o600)
        temporary_keystore.replace(keystore)
        temporary_ca.replace(ca_bundle)
    finally:
        for path in (temporary_keystore, temporary_ca):
            path.unlink(missing_ok=True)


def _write_marker(directory: Path, source_url: str) -> None:
    marker = directory / MARKER_NAME
    marker.write_text(json.dumps({"source": source_url}, sort_keys=True) + "\n", encoding="utf-8")
    marker.chmod(0o600)


def install_gateway(directory: Path, *, url: str = GATEWAY_DOWNLOAD_URL) -> Path:
    """Download, safely extract and provision a fresh Gateway in directory; return its CA bundle."""
    directory = directory.expanduser()
    if directory.exists():
        if not directory.is_dir():
            raise GatewaySetupError(f"IBKR Gateway path is not a directory: {directory}")
        if any(directory.iterdir()):
            raise GatewaySetupError(f"IBKR Gateway directory is not empty: {directory}; remove it or choose another IBKR_GATEWAY_DIR")
    try:
        directory.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if directory.parent == default_gateway_home():
            directory.parent.chmod(0o700)
        temporary = Path(tempfile.mkdtemp(prefix=".invest-gateway-", dir=directory.parent))
    except OSError:
        raise GatewaySetupError(f"Could not create the IBKR Gateway directory under {directory.parent}") from None
    ca_bundle = gateway_ca_bundle_path(directory)
    try:
        archive = temporary / "clientportal.gw.zip"
        _download_archive(archive, url=url)
        extracted = temporary / "extracted"
        extracted.mkdir(mode=0o700)
        _extract_archive(archive, extracted)
        if not _layout_ready(extracted):
            raise GatewaySetupError("Downloaded IBKR Gateway archive does not contain bin/run.sh and root/conf.yaml")
        run_script = extracted / "bin" / _script_name()
        run_script.chmod(0o700)
        extracted.chmod(0o700)
        _provision_certificate(extracted, ca_bundle)
        _write_marker(extracted, url)
        if directory.exists():
            directory.rmdir()
        extracted.replace(directory)
        return ca_bundle
    finally:
        shutil.rmtree(temporary, ignore_errors=True)


def ensure_gateway_installed(config: dict) -> tuple[Path, str]:
    """Ensure a usable Gateway exists and return (directory, CA bundle path)."""
    directory = resolve_gateway_dir(config)
    configured_ca = config.get("gateway_ca_bundle")
    ca_bundle = gateway_ca_bundle_path(directory)
    if _layout_ready(directory):
        if (directory / MARKER_NAME).is_file():
            return directory, str(ca_bundle)
        if configured_ca:
            return directory, str(configured_ca)
        _provision_certificate(directory, ca_bundle)
        _write_marker(directory, GATEWAY_DOWNLOAD_URL)
        return directory, str(ca_bundle)
    if directory.exists() and any(directory.iterdir()):
        raise GatewaySetupError(f"IBKR_GATEWAY_DIR exists but is not an extracted clientportal.gw directory: {directory}; remove it or choose another IBKR_GATEWAY_DIR")
    install_gateway(directory)
    return directory, str(ca_bundle)
