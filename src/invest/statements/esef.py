"""European ESEF xBRL-JSON parser and client."""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from ..data.http import CachedHttpClient
from .model import (
    COMMON_IFRS_METRIC_MAP,
    FactContext,
    StatementFact,
    dedupe_statement_facts,
    normalize_statement_fact,
)

ESEF_METRIC_MAP = {
    **COMMON_IFRS_METRIC_MAP,
    "ifrs-full:EquityAttributableToOwnersOfParent": "equity_parent",
    "ifrs-full:PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities": "capex",
}

_ALLOWED_DIMENSIONS = {"concept", "entity", "period", "unit", "language"}


class EsefClient:
    """Client for ESEF xBRL-JSON documents."""

    def __init__(self, http: CachedHttpClient) -> None:
        self.http = http

    def fetch_xbrl_json(self, url: str) -> tuple[dict, dict]:
        """Fetch an ESEF xBRL-JSON document from a public URL."""
        response = self.http.get(url, headers={"Accept": "application/json"})
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ValueError(f"ESEF HTTP {response.status} for {url}")
        metadata = {
            "source_url": response.url,
            "retrieved_at": response.retrieved_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "sha256": response.sha256,
            "http_status": response.status,
        }
        return response.json(), metadata


def _period_boundary(value: str, *, end_boundary: bool) -> date:
    parsed = datetime.fromisoformat(value)
    if end_boundary and parsed.hour == 0 and parsed.minute == 0 and parsed.second == 0:
        return (parsed - timedelta(days=1)).date()
    return parsed.date()


def _parse_period(value: str) -> tuple[date | None, date, date | None]:
    if "/" in value:
        start_raw, end_raw = value.split("/", 1)
        start = _period_boundary(start_raw, end_boundary=False)
        end = _period_boundary(end_raw, end_boundary=True)
        return start, end, None
    instant = _period_boundary(value, end_boundary=True)
    return None, instant, instant


def parse_esef_xbrl_json(
    payload: dict,
    *,
    metadata: dict,
    source_id: str,
    entity_name: str | None = None,
    report_url: str | None = None,
) -> dict:
    """Parse ESEF xBRL-JSON facts into normalized statement facts."""
    retrieved_at_raw = metadata.get("retrieved_at", datetime.now(UTC).isoformat())
    available_at = datetime.fromisoformat(str(retrieved_at_raw)).astimezone(UTC)
    source_url = metadata.get("source_url", "")
    publication_date = metadata.get("publication_date")
    if publication_date:
        available_raw = publication_date if "T" in publication_date else f"{publication_date}T00:00:00+00:00"
        available_at = datetime.fromisoformat(available_raw).astimezone(UTC)
    entity_lei = None
    facts: list[StatementFact] = []
    for fact_id, fact in payload.get("facts", {}).items():
        dimensions = fact.get("dimensions", {})
        concept = dimensions.get("concept", "")
        metric = ESEF_METRIC_MAP.get(concept)
        if metric is None:
            continue
        if set(dimensions) - _ALLOWED_DIMENSIONS:
            continue
        language = dimensions.get("language") or "en"
        if language != "en":
            continue
        entity = str(dimensions.get("entity", ""))
        if entity.startswith("scheme:"):
            entity_lei = entity_lei or entity.split(":", 1)[1]
        unit_raw = str(dimensions.get("unit", "iso4217:EUR"))
        currency = unit_raw.rsplit(":", maxsplit=1)[-1] if ":" in unit_raw else unit_raw
        try:
            raw_value = float(str(fact.get("value", "")).replace(",", ""))
        except ValueError:
            continue
        period_raw = str(dimensions.get("period", ""))
        if not period_raw:
            continue
        period_start, period_end, _instant = _parse_period(period_raw)
        context = FactContext(
            source_id=source_id,
            entity_id=entity_lei or "unknown",
            currency=currency,
            available_at=available_at,
            accounting_basis="IFRS as adopted by the EU (ESEF)",
            language=language,
            source_url=source_url,
        )
        facts.append(
            normalize_statement_fact(
                context,
                metric=metric,
                concept=concept,
                raw_value=raw_value,
                raw_unit=currency,
                source_multiplier=1.0,
                period_start=period_start,
                period_end=period_end,
                locator=(f"fact {fact_id}; concept={concept}; period={period_raw}; decimals={fact.get('decimals')}"),
            )
        )
    deduped = dedupe_statement_facts(facts)
    return {
        "document": {
            "source_id": source_id,
            "provider": "ESEF / filings.xbrl.org",
            "entity_lei": entity_lei,
            "entity_name": entity_name,
            "source_url": source_url,
            "report_url": report_url,
            "retrieved_at": retrieved_at_raw,
            "publication_date": publication_date,
            "publication_date_source": metadata.get("publication_date_source"),
            "publication_date_confidence": metadata.get("publication_date_confidence"),
            "validation_messages_status": metadata.get("validation_messages_status"),
            "validation_messages_reason": metadata.get("validation_messages_reason"),
            "validation_counts": {
                "errors": metadata.get("validation_error_count"),
                "warnings": metadata.get("validation_warning_count"),
                "inconsistencies": metadata.get("validation_inconsistency_count"),
            },
            "recovery_attempts": metadata.get("recovery_attempts", []),
            "sha256": metadata.get("sha256"),
            "language": "en",
            "fact_count": len(payload.get("facts", {})),
        },
        "facts": deduped,
    }


def load_esef_snapshot(path: str | Path) -> dict:
    """Load a recorded trimmed ESEF xBRL-JSON snapshot and parse it."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    metadata = payload.get("provider_metadata", {})
    return parse_esef_xbrl_json(
        payload,
        metadata=metadata,
        source_id=payload.get("source_id", Path(path).stem),
        entity_name=payload.get("entity_name"),
        report_url=payload.get("report_url"),
    )
