"""Persistent user-managed watchlist for the daily briefing (Milestone 7.6).

The watchlist is intentionally local and private (stored under the gitignored
``.cache/reports/briefing/`` tree by default). It contains only public ticker
symbols, optional names/notes and provenance metadata — never portfolio amounts,
account identifiers or quantities. Entries are normalized and de-duplicated by
ticker; malformed entries are skipped with explicit warnings rather than crashing
the briefing.
"""

from __future__ import annotations

from pathlib import Path

from ..artifacts import write_json_atomic
from .contracts import DEFAULT_REPORT_DIR, utc_now_iso

WATCHLIST_SCHEMA = "m7_6_watchlist_v1"
DEFAULT_WATCHLIST_PATH = Path(DEFAULT_REPORT_DIR) / "watchlist.json"


def _normalise_ticker(value) -> str | None:
    text = str(value or "").strip().upper()
    if not text:
        return None
    cleaned = "".join(ch for ch in text if ch.isalnum() or ch in {".", "-", "_"})
    return cleaned or None


def empty_watchlist() -> dict:
    """Return an empty watchlist document."""
    return {"schema": WATCHLIST_SCHEMA, "entries": [], "updated_at": None, "notes": "Private local user-managed watchlist; tickers only, no portfolio data."}


def normalise_entries(raw_entries) -> tuple[list[dict], list[str]]:
    """Normalize watchlist entries (list/string/dict shapes) and report warnings."""
    entries: list[dict] = []
    warnings: list[str] = []
    seen: set[str] = set()
    if isinstance(raw_entries, (str, dict)):
        raw_entries = [raw_entries]
    for index, row in enumerate(raw_entries or []):
        if isinstance(row, str):
            row = {"ticker": row}
        if not isinstance(row, dict):
            warnings.append(f"watchlist entry {index} is not a ticker/object; skipped")
            continue
        ticker = _normalise_ticker(row.get("ticker") or row.get("symbol"))
        if not ticker:
            warnings.append(f"watchlist entry {index} has no usable ticker; skipped")
            continue
        if ticker in seen:
            continue
        seen.add(ticker)
        entries.append(
            {
                "ticker": ticker,
                "name": str(row.get("name") or "").strip() or None,
                "notes": str(row.get("notes") or "").strip() or None,
                "added_at": row.get("added_at"),
                "source": row.get("source") or "user",
            }
        )
    return entries, warnings


def load_watchlist(path: str | Path | None = None) -> dict:
    """Load the private watchlist document; missing/corrupt files yield an empty list + warning."""
    target = Path(path) if path else DEFAULT_WATCHLIST_PATH
    if not target.is_file():
        return {**empty_watchlist(), "path": str(target), "exists": False, "warnings": []}
    try:
        import json  # pylint: disable=import-outside-toplevel

        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {**empty_watchlist(), "path": str(target), "exists": True, "warnings": [f"watchlist could not be read ({type(exc).__name__}); treating as empty"]}
    raw = payload.get("entries") if isinstance(payload, dict) else payload
    entries, warnings = normalise_entries(raw)
    return {
        "schema": WATCHLIST_SCHEMA,
        "entries": entries,
        "updated_at": payload.get("updated_at") if isinstance(payload, dict) else None,
        "notes": payload.get("notes") if isinstance(payload, dict) else None,
        "path": str(target),
        "exists": True,
        "warnings": warnings,
    }


def save_watchlist(entries: list[dict] | dict, path: str | Path | None = None) -> dict:
    """Persist the watchlist atomically (private local file only)."""
    target = Path(path) if path else DEFAULT_WATCHLIST_PATH
    raw = entries.get("entries") if isinstance(entries, dict) else entries
    normalised, warnings = normalise_entries(raw)
    payload = {"schema": WATCHLIST_SCHEMA, "entries": normalised, "updated_at": utc_now_iso(), "notes": "Private local user-managed watchlist; tickers only, no portfolio data."}
    write_json_atomic(target, payload, sort_keys=True)
    return {**payload, "path": str(target), "warnings": warnings}


def upsert_entry(entry: dict | str, path: str | Path | None = None) -> dict:
    """Add or update one watchlist entry."""
    current = load_watchlist(path)
    incoming, warnings = normalise_entries([entry])
    if not incoming:
        return {**current, "warnings": [*current.get("warnings", []), *warnings]}
    by_ticker = {row["ticker"]: row for row in current.get("entries", [])}
    for row in incoming:
        merged = {**by_ticker.get(row["ticker"], {}), **{key: value for key, value in row.items() if value is not None}}
        merged["ticker"] = row["ticker"]
        if not merged.get("added_at"):
            merged["added_at"] = utc_now_iso()
        by_ticker[row["ticker"]] = merged
    return save_watchlist(list(by_ticker.values()), path)


def remove_entry(ticker: str, path: str | Path | None = None) -> dict:
    """Remove one watchlist ticker (idempotent)."""
    target = _normalise_ticker(ticker)
    current = load_watchlist(path)
    remaining = [row for row in current.get("entries", []) if row.get("ticker") != target]
    return save_watchlist(remaining, path)


def watchlist_tickers(path: str | Path | None = None) -> list[str]:
    """Return the ordered watchlist tickers."""
    return [row["ticker"] for row in load_watchlist(path).get("entries", [])]


__all__ = [
    "DEFAULT_WATCHLIST_PATH",
    "WATCHLIST_SCHEMA",
    "empty_watchlist",
    "load_watchlist",
    "normalise_entries",
    "remove_entry",
    "save_watchlist",
    "upsert_entry",
    "watchlist_tickers",
]
