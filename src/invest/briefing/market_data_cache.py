"""Compact, read-only cache for the large recorded market-data artefact.

The repository's market-data file contains ~2500 daily observations for every
symbol (tens of MB). Parsing and deep-copying it on every briefing run costs
about a second even for a warm offline run. This helper keeps the same
production ``market_data`` shape (prices/FX/benchmark/risk-free histories plus
instrument metadata) but retains only the most recent observations needed for
point-in-time accounting and risk inputs, caching it by source file identity.

The source file and shared caches are never modified. The compact file lives in
the private, gitignored briefing cache directory. If an analytical cutoff falls
before the retained history window, the helper falls back to the full existing
loader so historical calculations remain correct.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from ..portfolio.risk_market import load_market_data
from .contracts import parse_datetime, sha256_json, utc_now_iso

COMPACT_SCHEMA = "m7_6_market_data_compact_v1"
DEFAULT_MAX_POINTS = 400


def _trim_series(rows, max_points: int) -> tuple[list, str | None]:
    if not isinstance(rows, list):
        return [], None
    trimmed = [row for row in rows if isinstance(row, dict)]
    trimmed.sort(key=lambda row: str(row.get("date") or row.get("as_of") or ""))
    if not trimmed:
        return [], None
    kept = trimmed[-max_points:]
    earliest = str(kept[0].get("date") or kept[0].get("as_of") or "") or None
    return kept, earliest


def _compact(normalized: dict, max_points: int) -> dict:
    payload = {
        "schema": COMPACT_SCHEMA,
        "built_at_utc": utc_now_iso(),
        "source": normalized.get("source"),
        "as_of": normalized.get("as_of"),
        "base_currency": normalized.get("base_currency"),
        "prices": {},
        "fx": {},
        "benchmark": {},
        "risk_free": {},
        "instrument_metadata": normalized.get("instrument_metadata") or {},
        "fx_evidence": normalized.get("fx_evidence") or {},
        "coverage": normalized.get("coverage") or {},
        "market_data_evidence": normalized.get("market_data_evidence") or {},
        "stress_periods": normalized.get("stress_periods") or {},
        "economic_factor_map": normalized.get("economic_factor_map") or {},
    }
    earliest_dates: list[str] = []
    for key, rows in (normalized.get("prices") or {}).items():
        trimmed, earliest = _trim_series(rows, max_points)
        if trimmed:
            payload["prices"][key] = trimmed
            if earliest:
                earliest_dates.append(earliest)
    for currency, rows in (normalized.get("fx") or {}).items():
        trimmed, earliest = _trim_series(rows, max_points)
        if trimmed:
            payload["fx"][currency] = trimmed
            if earliest:
                earliest_dates.append(earliest)
    for section in ("benchmark", "risk_free"):
        raw = normalized.get(section) or {}
        if isinstance(raw, dict):
            metadata = {key: value for key, value in raw.items() if key != "series"}
            series, earliest = _trim_series(raw.get("series") or [], max_points)
            payload[section] = {**metadata, "series": series}
            if earliest:
                earliest_dates.append(earliest)
    payload["retained_from_date"] = min(earliest_dates) if earliest_dates else None
    return payload


def _cache_path(cache_dir: Path, source: Path, stat_result, max_points: int) -> Path:
    identity = sha256_json({"path": str(source.resolve()), "size": stat_result.st_size, "mtime_ns": stat_result.st_mtime_ns, "max_points": max_points})
    return cache_dir / f"market_data_compact_{identity[:16]}.json"


def load_briefing_market_data(  # pylint: disable=too-many-return-statements
    path_or_payload=None,
    *,
    as_of=None,
    cache_dir: str | Path | None = None,
    max_points: int = DEFAULT_MAX_POINTS,
) -> dict | None:
    """Return normalized market data, using a compact fingerprint cache for large files.

    Returns ``None`` when no market data is available. A dict input is passed
    through the existing normalizer unchanged (useful for component stages).
    """
    if isinstance(path_or_payload, dict):
        if not path_or_payload:
            return None
        return load_market_data(path_or_payload)
    if not path_or_payload:
        return None
    source = Path(path_or_payload)
    if not source.is_file():
        return None
    cache_root = Path(cache_dir) if cache_dir is not None else Path(".cache/reports/briefing/cache")
    cutoff = parse_datetime(as_of)
    needs_full_history = False
    try:
        stat_result = source.stat()
        cache_file = _cache_path(cache_root, source, stat_result, max_points)
        if cache_file.is_file():
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and cached.get("schema") == COMPACT_SCHEMA:
                retained_from = cached.get("retained_from_date")
                if cutoff and retained_from and cutoff.date().isoformat() < retained_from:
                    needs_full_history = True
                else:
                    cached.pop("schema", None)
                    return cached
    except (OSError, ValueError):
        pass
    normalized = load_market_data(source)
    if needs_full_history:
        # A historical cutoff predates the retained window: return the complete
        # normalized history for this run rather than trimming it again.
        return normalized
    try:
        payload = _compact(normalized, max_points)
        retained_from = payload.get("retained_from_date")
        if cutoff and retained_from and cutoff.date().isoformat() < retained_from:
            return normalized
        cache_root.mkdir(parents=True, exist_ok=True)
        target = _cache_path(cache_root, source, source.stat(), max_points)
        temp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        temp.write_text(json.dumps(payload, separators=(",", ":"), default=str), encoding="utf-8")
        temp.replace(target)
        payload.pop("schema", None)
        return payload
    except (OSError, ValueError, TypeError):
        return normalized


__all__ = ["load_briefing_market_data"]
