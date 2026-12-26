"""Shared analytical cutoff resolution (no fixed-date fallbacks).

Historical execution requires an explicit cutoff supplied by the request, evidence document or
financial package. Current execution may use an explictly captured current-run timestamp. Missing
or malformed historical cutoffs return a classified refusal so no component can silently import
future evidence.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from typing import Any


@dataclass(frozen=True)
class CutoffResolution:
    status: str
    cutoff: datetime | None
    cutoff_date: date | None
    source: str | None
    refusal: dict[str, Any] | None

    @property
    def ok(self) -> bool:
        return self.status == "resolved" and self.cutoff is not None and self.cutoff_date is not None

    def as_dict(self) -> dict:
        payload = asdict(self)
        payload["cutoff"] = self.cutoff.isoformat() if self.cutoff else None
        payload["cutoff_date"] = self.cutoff_date.isoformat() if self.cutoff_date else None
        payload["ok"] = self.ok
        return payload


def _parse(raw: Any) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        cutoff = raw
    elif isinstance(raw, date):
        cutoff = datetime(raw.year, raw.month, raw.day, tzinfo=UTC)
    else:
        text = str(raw).strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            cutoff = datetime.fromisoformat(text)
        except ValueError:
            return None
    return cutoff if cutoff.tzinfo else cutoff.replace(tzinfo=UTC)


def resolve_analytical_cutoff(
    document: dict | None = None,
    *,
    as_of: str | datetime | date | None = None,
    current_run_timestamp: str | datetime | date | None = None,
) -> CutoffResolution:
    """Resolve an analytical cutoff using the shared point-in-time methodology.

    Precedence: explicit supplied ``as_of`` -> document ``as_of`` (or financial-data-quality
    ``as_of``) -> explicit ``current_run_timestamp`` for current execution. A missing or malformed
    value returns a classified refusal; there is no hardcoded date substitute.
    """
    if as_of is not None:
        raw, source = as_of, "supplied_analytical_cutoff"
    else:
        doc = document if isinstance(document, dict) else {}
        package = doc.get("financial_package") if isinstance(doc.get("financial_package"), dict) else {}
        fdq = package.get("financial_data_quality") if isinstance(package.get("financial_data_quality"), dict) else {}
        raw = doc.get("as_of") or fdq.get("as_of")
        source = "document_as_of"
        if raw is None and current_run_timestamp is not None:
            raw, source = current_run_timestamp, "explicit_current_run_timestamp"
    if raw is None or str(raw).strip() == "":
        return CutoffResolution(
            status="missing_analytical_cutoff",
            cutoff=None,
            cutoff_date=None,
            source=source,
            refusal={
                "code": "missing_analytical_cutoff",
                "detail": "no supplied as_of, document as_of or explicit current_run_timestamp; no fixed-date fallback is used",
                "stage": "cutoff_resolution",
            },
        )
    cutoff = _parse(raw)
    if cutoff is None:
        return CutoffResolution(
            status="malformed_analytical_cutoff",
            cutoff=None,
            cutoff_date=None,
            source=source,
            refusal={
                "code": "malformed_analytical_cutoff",
                "detail": f"could not parse analytical cutoff {raw!r}",
                "stage": "cutoff_resolution",
            },
        )
    return CutoffResolution(
        status="resolved",
        cutoff=cutoff,
        cutoff_date=cutoff.date(),
        source=source,
        refusal=None,
    )
