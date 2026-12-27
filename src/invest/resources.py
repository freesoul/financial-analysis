"""Load JSON data tables stored outside Python code (``config/`` and repo fixtures).

Pure-data lookup tables live in JSON files so the Python modules keep only
logic; every such table is read through the helpers below, anchored at the
repository root derived from this file's location.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]


def repo_path(*parts: str | Path) -> Path:
    """Return the absolute path of ``parts`` relative to the repository root."""
    return _REPO_ROOT.joinpath(*parts)


def config_json(name: str) -> Any:
    """Load and return the JSON document stored at ``config/<name>``."""
    return json.loads(repo_path("config", name).read_text(encoding="utf-8"))


def repo_json(*parts: str | Path) -> Any:
    """Load and return the JSON document at the repository-relative ``parts`` path."""
    return json.loads(repo_path(*parts).read_text(encoding="utf-8"))
