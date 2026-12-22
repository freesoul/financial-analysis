"""Versioned release and claim loader for corrected-release checks."""

import json
from datetime import UTC, datetime
from pathlib import Path

from .model import ClaimVersion, ReleaseVersion


def _parse_dt(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("release timestamp requires timezone")
    return parsed.astimezone(UTC)


def load_release_fixture(path: str | Path) -> dict:
    """Load recorded release documents and dated claim versions."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    releases = [
        ReleaseVersion(
            release_id=item["release_id"],
            issuer_id=item["issuer_id"],
            form=item["form"],
            accession=item["accession"],
            source_url=item["source_url"],
            published_at=_parse_dt(item["published_at"]),
            retrieved_at=_parse_dt(item["retrieved_at"]),
            language=item.get("language", "en"),
            version=int(item["version"]),
            supersedes=item.get("supersedes"),
            correction_reason=item.get("correction_reason", ""),
            content_digest=item.get("content_digest", ""),
        )
        for item in payload.get("releases", [])
    ]
    claims = [
        ClaimVersion(
            claim_id=item["claim_id"],
            claim_key=item["claim_key"],
            release_id=item["release_id"],
            text=item["text"],
            available_at=_parse_dt(item["available_at"]),
            first_observed_at=_parse_dt(item["first_observed_at"]),
            version=int(item["version"]),
            supersedes=item.get("supersedes"),
            source_url=item["source_url"],
            locator=item.get("locator", ""),
            numeric_value=(float(item["numeric_value"]) if item.get("numeric_value") is not None else None),
            unit=item.get("unit"),
        )
        for item in payload.get("claims", [])
    ]
    return {
        "issuer": payload.get("issuer", {}),
        "releases": releases,
        "claims": claims,
        "notes": payload.get("notes", ""),
    }
