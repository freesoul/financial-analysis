"""Environment, .env loading and fixture path configuration."""

import os
from pathlib import Path


def load_dotenv(path: str | Path = ".env") -> None:
    """Load key-value pairs from a .env file into the environment."""
    env_path = Path(path)
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if value.startswith(("'", '"')) and value.endswith(("'", '"')) and len(value) >= 2:
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)


def env(name: str, default: str | None = None) -> str | None:
    """Return an environment variable value or its default."""
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def sec_contact() -> str | None:
    """Return the configured SEC contact email."""
    return env("SEC_USER_AGENT_CONTACT")


def sec_user_agent() -> str:
    """Return a compliant SEC User-Agent string."""
    contact = sec_contact()
    if not contact or "@" not in contact or contact.endswith(".invalid") or contact == "you@example.com":
        raise ValueError("SEC_USER_AGENT_CONTACT must be set to a real contact email before live SEC requests")
    return f"PersonalResearchInvest/0.1 (contact: {contact})"


def fixtures_dir() -> Path:
    """Return the directory containing recorded real fixtures."""
    override = env("INVEST_FIXTURES_DIR")
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[2] / "fixtures" / "real"
