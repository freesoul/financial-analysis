"""Input loading, change-enrichment and selective-recomputation helpers for the daily briefing.

Split from :mod:`invest.briefing.orchestrator` to keep both modules focused and testable. All
functions here are pure/read-mostly adapters over existing production services.
"""

from __future__ import annotations

import contextlib
import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .. import progress
from ..coercion import to_float
from ..portfolio.selective_inputs import build_selective_invalidation_plan
from . import changes as changes_module
from .contracts import (
    iso_utc,
    make_development,
    parse_datetime,
    sha256_json,
    short_hash,
    utc_now,
)
from .market_data_cache import load_briefing_market_data

DEFAULT_CONDITIONS_GLOB = ".cache/reports/portfolio/*/conditions.json"
DEFAULT_EVENTS_FILE = ".cache/invest/events/events.json"
DEFAULT_THESIS_FILE = ".cache/redflags/thesis.json"
DEFAULT_MARKET_DATA = ".cache/reports/market_data.json"
DEFAULT_ANALYSES_DIR = ".cache/reports/research"
DEFAULT_CACHE_DIR = ".cache/invest/analyze"
MAX_AI_BUDGET_EUR = 1.0


_STAGE_PROGRESS_LABELS = {
    "watchlist": "loading watchlist",
    "portfolio_snapshot": "loading portfolio snapshot",
    "resolved_positions": "resolving positions and exposures",
    "research_inventory": "reading cached company research",
    "exposure_enrichment": "enriching exposures",
    "environment": "macro, sector and event conditions",
    "company_developments": "detecting company developments",
    "environment_developments": "detecting environment changes",
    "transmission": "economic transmission",
    "theses": "thesis monitoring",
    "valuation_attribution": "valuation comparison",
    "portfolio_reconciliation": "portfolio reconciliation",
    "risk": "portfolio risk",
    "opportunities": "opportunity analysis",
    "decisions": "decision support",
    "research_priorities": "research priorities",
    "upcoming_events": "upcoming events",
    "prioritization": "prioritization and deduplication",
    "quality": "quality and contradiction checks",
    "write_outputs": "preparing and writing private reports",
}


class _StageTimer:
    """Small per-stage monotonic timer for the economic execution summary."""

    def __init__(self) -> None:
        self.timings: dict[str, float] = {}
        self._starts: dict[str, float] = {}

    def start(self, name: str) -> None:
        """Start timing a stage and advance CLI progress when enabled."""
        self._starts[name] = time.perf_counter()
        progress.step(_STAGE_PROGRESS_LABELS.get(name, name.replace("_", " ")))

    def stop(self, name: str) -> float:
        """Stop timing a stage and return elapsed seconds."""
        started = self._starts.pop(name, None)
        elapsed = round(time.perf_counter() - started, 4) if started is not None else 0.0
        self.timings[name] = round(self.timings.get(name, 0.0) + elapsed, 4)
        return elapsed


def _parse_as_of(value: str | None, timezone_name: str) -> datetime:
    """Resolve the analytical cutoff in the investor's timezone."""
    if not value:
        return utc_now()
    text = str(value).strip()
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"invalid --as-of value {value!r}; expected ISO date or timestamp") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZoneInfo(timezone_name))
        # A bare date is an analytical day cutoff; anchor it to the start of the local day.
        if len(text) == 10:
            parsed = parsed.replace(hour=8, minute=0, second=0, microsecond=0)
    return parsed


def _parse_since(value: str | None, as_of: datetime, timezone_name: str) -> dict:  # pylint: disable=too-many-return-statements
    """Interpret ``--since`` values (yesterday/7d/session/week/ISO) as a comparison window."""
    if not value:
        return {"raw": None, "kind": "previous_successful_briefing", "cutoff": None}
    text = str(value).strip().lower()

    local = as_of.astimezone(ZoneInfo(timezone_name))
    if text in {"yesterday", "1d", "24h"}:
        return {"raw": value, "kind": "previous_day", "cutoff": iso_utc(as_of - timedelta(days=1))}
    if text in {"session", "trading_session", "previous_session"}:
        return {"raw": value, "kind": "previous_trading_session", "cutoff": iso_utc(as_of - timedelta(days=1))}
    if text in {"week", "7d", "previous_week"}:
        return {"raw": value, "kind": "previous_week", "cutoff": iso_utc(as_of - timedelta(days=7))}
    if text.endswith("d") and text[:-1].isdigit():
        return {"raw": value, "kind": "explicit_window", "cutoff": iso_utc(as_of - timedelta(days=int(text[:-1])))}
    if text.endswith("h") and text[:-1].isdigit():
        return {"raw": value, "kind": "explicit_window", "cutoff": iso_utc(as_of - timedelta(hours=int(text[:-1])))}
    parsed = parse_datetime(value, default_tz=local.tzinfo)
    if parsed is None:
        raise ValueError(f"invalid --since value {value!r}; expected yesterday, 7d, session, week or ISO timestamp")
    if len(str(value).strip()) == 10:
        parsed = parsed.replace(hour=8, minute=0, second=0, microsecond=0)
    return {"raw": value, "kind": "explicit_analytical_date", "cutoff": iso_utc(parsed)}


def _conditions_report_eligible(path: Path, cutoff: datetime | None) -> bool:
    """Return whether a cached conditions report does not postdate the analytical cutoff."""
    if cutoff is None:
        return True
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    if not isinstance(payload, dict):
        return True
    report_as_of = parse_datetime(payload.get("as_of"))
    return report_as_of is None or report_as_of <= cutoff


def _latest_cached_conditions(explicit: str | None, as_of: datetime | None = None) -> Path | None:
    """Locate the newest cutoff-eligible cached production conditions report (read-only)."""
    cutoff = as_of if isinstance(as_of, datetime) else parse_datetime(as_of)
    if explicit:
        path = Path(explicit)
        return path if path.is_file() and _conditions_report_eligible(path, cutoff) else None
    candidates = sorted(Path(".cache/reports/portfolio").glob("*/conditions.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for candidate in candidates:
        if _conditions_report_eligible(candidate, cutoff):
            return candidate
    fallback = Path(".cache/reports/conditions.json")
    if fallback.is_file() and _conditions_report_eligible(fallback, cutoff):
        return fallback
    return None


def _load_events(path: str | None, information_cutoff: datetime) -> list[dict]:
    """Load point-in-time event registry records (bounded to the cutoff and recent window)."""
    target = Path(path) if path else Path(DEFAULT_EVENTS_FILE)
    if not target.is_file():
        return []
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    events = payload.get("events") if isinstance(payload, dict) else payload
    if not isinstance(events, list):
        return []
    recent_floor = information_cutoff - timedelta(days=365)
    selected: list[dict] = []
    for event in events:
        if not isinstance(event, dict):
            continue
        stamp = parse_datetime(event.get("publication_date") or event.get("announcement_date") or event.get("first_known_at") or event.get("created_at"))
        if stamp is None:
            continue
        if stamp > information_cutoff:
            continue
        if stamp < recent_floor:
            continue
        selected.append(event)
    selected.sort(key=lambda row: str(row.get("publication_date") or row.get("announcement_date") or row.get("first_known_at") or ""), reverse=True)
    return selected[:200]


def _load_market_data(explicit: str | None, *, cache_dir: Path | None = None, as_of: datetime | None = None) -> dict | None:
    """Load optional market price/FX/history evidence; never acquire it implicitly."""
    target = Path(explicit) if explicit else Path(DEFAULT_MARKET_DATA)
    if not target.is_file():
        return None
    try:
        return load_briefing_market_data(target, as_of=as_of, cache_dir=cache_dir)
    except Exception:  # pylint: disable=broad-exception-caught
        return None


def _load_conditions_report(path: Path | None) -> dict | None:
    """Read a cached conditions JSON document safely."""
    if path is None or not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _portfolio_scope(*, brokers, portfolio_id: str, base_currency: str, portfolio_path: str | None) -> dict:
    """Return a stable portfolio comparison scope for state isolation/validation."""
    selected = sorted(str(b).strip() for b in (brokers or []) if str(b).strip())
    explicit = str(Path(portfolio_path).expanduser().resolve()) if portfolio_path else None
    payload = {
        "brokers": selected,
        "portfolio_id": str(portfolio_id or "default"),
        "base_currency": str(base_currency or "EUR").upper(),
        "portfolio_path": explicit,
    }
    return {**payload, "scope_id": f"SCOPE_{short_hash(payload, 16)}"}


def _normalise_ticker_list(values) -> list[str]:
    """Flatten repeated/comma-separated ticker CLI options."""
    result: list[str] = []
    for item in values or []:
        for part in str(item or "").split(","):
            ticker = part.strip().upper()
            if ticker and ticker not in result:
                result.append(ticker)
    return result


def _inventory_rows(inventory: dict | None) -> list[dict]:
    """Return inventory issuer rows whether the module returned a list or mapping."""
    rows = (inventory or {}).get("issuers") if isinstance(inventory, dict) else None
    if isinstance(rows, dict):
        rows = list(rows.values())
    return [row for row in (rows or []) if isinstance(row, dict)]


def _previous_for_companies(previous_state: dict | None) -> dict | None:
    """Project persisted state into the shape company change detectors expect."""
    if not isinstance(previous_state, dict):
        return None
    payload = previous_state.get("state_payload") if isinstance(previous_state.get("state_payload"), dict) else {}
    return {
        **previous_state,
        "companies": previous_state.get("companies") or payload.get("companies") or {},
        "developments": previous_state.get("developments") or payload.get("developments") or [],
        "significant_events": previous_state.get("significant_events") or payload.get("developments") or payload.get("significant_events") or [],
        "research_attempts": previous_state.get("research_attempts") or payload.get("research_attempts") or {},
        "attempted_research_keys": list(payload.get("research_attempts") or previous_state.get("research_attempts") or []),
    }


def _enrich_research_issuers(resolved: list[dict]) -> list[dict]:
    """Add canonical/listing ticker candidates so targeted cached-research lookup finds broker-local symbols."""
    enriched: list[dict] = []
    for row in resolved:
        if not isinstance(row, dict):
            continue
        if not (row.get("research_eligible") or row.get("nontradable") or row.get("restricted") or row.get("locked")):
            continue
        identity = row.get("resolved_identity") if isinstance(row.get("resolved_identity"), dict) else {}
        canonical = row.get("canonical_ticker") or identity.get("canonical_ticker")
        candidates: list[str] = []
        for value in (row.get("ticker"), row.get("symbol"), row.get("canonical_ticker"), identity.get("canonical_ticker"), identity.get("listing_symbol"), row.get("listing_symbol")):
            if not value:
                continue
            text = str(value).strip()
            candidates.append(text)
            if "." in text:
                candidates.append(text.split(".", 1)[0])
        for text in list(candidates):
            lowered = text.casefold()
            if lowered not in {item.casefold() for item in candidates}:
                candidates.append(lowered)
        name = str(row.get("canonical_name") or row.get("name") or row.get("issuer_name") or "").strip()
        if name:
            slug = "".join(ch for ch in name.casefold() if ch.isalnum())
            if slug and len(slug) >= 3:
                candidates.append(slug)
        # Preserve order and case-insensitive uniqueness.
        unique: list[str] = []
        seen: set[str] = set()
        for value in candidates:
            key = value.casefold()
            if key and key not in seen:
                seen.add(key)
                unique.append(value)
        copy_row = dict(row)
        copy_row["tickers"] = unique
        copy_row["analysis_ticker"] = canonical or row.get("ticker") or row.get("symbol")
        copy_row["name"] = row.get("canonical_name") or row.get("name") or row.get("issuer_name")
        enriched.append(copy_row)
    return enriched


def _issuer_exposure_map(computed: dict, resolved: list[dict]) -> dict:
    """Map issuer ids to private exposure details (weights, value, restricted/eligible flags)."""
    totals = computed.get("totals") or {}
    nav = to_float(totals.get("total_net_assets")) or 0.0
    result: dict = {}
    for row in resolved:
        issuer_id = str(row.get("issuer_id") or row.get("ticker") or "").strip()
        if not issuer_id:
            continue
        value = to_float(row.get("nav")) or 0.0
        result[issuer_id] = {
            "issuer_id": issuer_id,
            "ticker": row.get("ticker") or row.get("symbol"),
            "name": row.get("name") or row.get("issuer_name") or issuer_id,
            "weight": round(value / nav, 6) if nav else None,
            "value_base": round(value, 2),
            "research_eligible": bool(row.get("research_eligible")),
            "asset_class": row.get("asset_class"),
            "restricted": bool(row.get("nontradable") or row.get("restricted") or row.get("locked")),
            "lookthrough": bool(row.get("lookthrough")),
        }
    return result


def _flatten_portfolio_weights(exposure: dict) -> dict:
    """Return a public-safe issuer -> weight mapping for materiality scoring."""
    return {key: value.get("weight") for key, value in exposure.items() if value.get("weight") is not None}


def _assess_environment_developments(  # pylint: disable=unused-argument
    environment: dict, *, exposure: dict, previous_environment: dict | None, observed_at: str
) -> list[dict]:
    """Convert material environment changes into briefing developments (Agent B shapes)."""
    developments: list[dict] = []
    indicator_by_id: dict[str, dict] = {}
    for region_payload in (environment.get("regions") or {}).values():
        if isinstance(region_payload, dict):
            for indicator in region_payload.get("indicators") or []:
                if isinstance(indicator, dict) and indicator.get("indicator_id"):
                    indicator_by_id[str(indicator["indicator_id"])] = indicator
    for change in (environment.get("changes") or {}).get("material_changes") or []:
        if not isinstance(change, dict):
            continue
        status = str(change.get("status") or "revised")
        if status == "unchanged":
            continue
        indicator = indicator_by_id.get(str(change.get("indicator_id"))) or {}
        label = indicator.get("label") or change.get("indicator_id") or "Economic indicator"
        region = change.get("region") or indicator.get("region") or "global"
        current_value = change.get("current_value")
        previous_value = change.get("previous_value")
        unit = indicator.get("unit") or ""
        description = (
            f"{label} ({region}) {status}: {previous_value} -> {current_value} {unit}".strip()
            if previous_value is not None and current_value is not None
            else f"{label} ({region}) {status}: {current_value if current_value is not None else 'unavailable'}"
        )
        materiality = changes_module.assess_materiality(
            {"category": "environment", "evidence_basis": "qualitative_only", "payload": {"change": change}},
            novelty=status not in {"persistent", "unchanged"},
            quantified=bool(current_value is not None),
            source_reliability="official" if indicator.get("source") else None,
            severity="medium",
        )
        implications = indicator.get("implications") or []
        developments.append(
            {
                "development_id": f"DEV_{short_hash({'category': 'environment', 'indicator_id': change.get('indicator_id'), 'status': status, 'value': current_value}, 20)}",
                "schema": "m7_6_briefing_development_v1",
                "category": "environment",
                "subcategory": change.get("category") or indicator.get("category") or "macro",
                "title": f"{label}: {status.replace('_', ' ')}",
                "priority": materiality["level"],
                "status": status,
                "issuer_id": None,
                "ticker": None,
                "issuer_name": None,
                "what_happened": description,
                "available_at": change.get("current_date") or indicator.get("date") or observed_at,
                "observed_at": observed_at,
                "source": indicator.get("source") if isinstance(indicator.get("source"), dict) else {"name": "conditions report"},
                "source_ids": [change.get("indicator_id")] if change.get("indicator_id") else [],
                "previous_expectation": f"previous observation {previous_value} ({change.get('previous_date')})" if previous_value is not None else None,
                "what_changed": f"{previous_value} -> {current_value}" if previous_value is not None and current_value is not None else status,
                "financial_significance": implications[0] if implications else indicator.get("material_change_reason"),
                "thesis_implication": None,
                "confidence": "medium" if indicator.get("freshness") == "fresh" else "low",
                "uncertainty": f"freshness={indicator.get('freshness')}; observation date={change.get('current_date')}",
                "monitor_next": [f"next {change.get('indicator_id')} release ({region})"],
                "dedup_group": f"environment:{change.get('indicator_id') or label}",
                "event_id": None,
                "evidence_basis": "verified_numeric" if current_value is not None and indicator.get("freshness") == "fresh" else "qualitative_only",
                "transmission": {},
                "portfolio_exposure": {},
                "materiality": materiality,
                "payload": {"environment_change": change, "indicator": indicator},
            }
        )
    geo = environment.get("geopolitical_regulatory") or {}
    geo_candidates: list[dict] = []
    for event in geo.get("items") or []:
        if not isinstance(event, dict):
            continue
        affected = event.get("affected_holdings") or []
        # Keep developments that map to a holding or are verified established facts;
        # unverified discovery-only/generic headlines without holding applicability are noise.
        if not affected and not event.get("established_fact"):
            continue
        geo_candidates.append(event)
    for event in geo_candidates[:12]:
        lifecycle = str(event.get("lifecycle_status") or "newly_observed")
        label = str(event.get("lifecycle_label") or "")
        status = "newly_observed"
        if lifecycle in {"confirmed", "enacted", "implemented", "effective"}:
            status = "newly_verified"
        elif lifecycle in {"resolved", "suspended", "withdrawn", "disproved"}:
            status = "resolved" if lifecycle != "withdrawn" else "superseded"
        elif "rumor" in lifecycle or "proposal" in lifecycle or "rumor" in label or "proposal" in label:
            status = "newly_observed"
        affected = event.get("affected_holdings") or []
        reliability = "low" if ("rumor" in label or "proposal" in label or "unverified" in label) else ("primary" if event.get("established_fact") else "secondary")
        best_weight = None
        for holding in affected:
            if isinstance(holding, dict):
                weight = (exposure.get(str(holding.get("issuer_id") or "")) or {}).get("weight")
                if weight is not None and (best_weight is None or weight > best_weight):
                    best_weight = weight
        raw_category = str(event.get("category") or event.get("event_category") or "").strip().lower()
        category_text = f"{raw_category} {event.get('title') or ''}".casefold()
        known_categories = changes_module.SHARED_SUBJECT_CATEGORIES
        if raw_category in known_categories:
            materiality_category = raw_category
        elif any(term in category_text for term in ("regulat", "tariff", "export control", "sanction", "antitrust", "trade restriction", "tax")):
            materiality_category = "regulatory"
        else:
            materiality_category = "geopolitical"
        materiality = changes_module.assess_materiality(
            {
                "category": materiality_category,
                "title": event.get("title"),
                "evidence_basis": event.get("evidence_basis"),
                "payload": {"lifecycle": lifecycle},
            },
            novelty=True,
            quantified=False,
            source_reliability=reliability,
            thesis_sensitive=bool(affected),
            urgency="high" if event.get("established_fact") else "medium",
            portfolio_weight=best_weight,
            concentration=best_weight,
        )
        title = event.get("title") or "Regulatory/geopolitical development"
        unresolved_holdings = event.get("unresolved_applicability_holdings") or []
        uncertainty = "company-specific applicability unresolved for: " + ", ".join(str(x) for x in unresolved_holdings) if unresolved_holdings else None
        developments.append(
            {
                "development_id": f"DEV_{short_hash({'category': 'geopolitical_regulatory', 'event': event.get('event_id') or title}, 20)}",
                "schema": "m7_6_briefing_development_v1",
                "category": "geopolitical_regulatory",
                "subcategory": event.get("category"),
                "title": title,
                "priority": materiality["level"],
                "status": status,
                "issuer_id": None,
                "ticker": None,
                "issuer_name": None,
                "what_happened": event.get("note") or title,
                "available_at": ((event.get("timeline") or [{}])[-1].get("known_at") if isinstance(event.get("timeline"), list) and event.get("timeline") else observed_at) or observed_at,
                "observed_at": observed_at,
                "source": event.get("source") if isinstance(event.get("source"), dict) else {"name": "event registry"},
                "source_ids": [event.get("event_id")] if event.get("event_id") else [],
                "previous_expectation": None,
                "what_changed": f"lifecycle={lifecycle}; established_fact={event.get('established_fact')}",
                "financial_significance": event.get("mechanism_text"),
                "thesis_implication": "Company-specific applicability must be verified per affected holding." if event.get("unresolved_applicability_holdings") else None,
                "confidence": "medium" if event.get("established_fact") else "low",
                "uncertainty": uncertainty,
                "monitor_next": ["verify company-specific applicability and implementation dates"],
                "dedup_group": event.get("event_family") or event.get("event_id"),
                "event_id": event.get("event_id"),
                "evidence_basis": event.get("evidence_basis") or "unresolved_applicability",
                "transmission": {},
                "portfolio_exposure": {"affected_issuers": affected},
                "materiality": materiality,
                "payload": {"event": event},
            }
        )
    return developments


def _research_availability_developments(previous_state: dict | None, inventory: dict, exposure: dict, *, baseline: bool, observed_at: str) -> list[dict]:
    """Report research that transitioned from unavailable/missing to available since the baseline."""
    if baseline or not isinstance(previous_state, dict):
        return []
    payload = previous_state.get("state_payload") if isinstance(previous_state.get("state_payload"), dict) else {}
    previous_companies = payload.get("companies") if isinstance(payload.get("companies"), dict) else {}
    previous_missing: set[str] = set()
    for row in payload.get("missing_evidence") or payload.get("missing_information") or []:
        if not isinstance(row, dict):
            continue
        if str(row.get("area") or "").casefold() != "company_research":
            continue
        for key in ("issuer_id", "ticker"):
            if row.get(key):
                previous_missing.add(str(row[key]).upper())
    if not previous_missing:
        return []
    developments: list[dict] = []
    for row in _inventory_rows(inventory):
        issuer_id = str(row.get("issuer_id") or "").strip()
        summary = row.get("summary") if isinstance(row.get("summary"), dict) else {}
        if not issuer_id or not summary or issuer_id in previous_companies:
            continue
        ticker = str((summary.get("identity") or {}).get("ticker") or row.get("ticker") or issuer_id).upper()
        if issuer_id.upper() not in previous_missing and ticker not in previous_missing:
            continue
        valuation = summary.get("valuation") if isinstance(summary.get("valuation"), dict) else {}
        publishable = valuation.get("publishable") is True or (summary.get("eligibility") or {}).get("point_estimate_publishable") is True
        source = row.get("source") if isinstance(row.get("source"), dict) else {}
        development = make_development(
            category="research_availability",
            subcategory="new_research_available",
            title=f"{ticker}: company research became available",
            what_happened=f"Cached company research for {ticker} became available after the comparison cutoff (as_of {row.get('as_of') or summary.get('as_of')}).",
            status="newly_published",
            priority="medium" if publishable else "informational",
            issuer_id=issuer_id,
            ticker=ticker,
            issuer_name=(summary.get("identity") or {}).get("name") or row.get("name"),
            available_at=row.get("as_of") or summary.get("as_of") or observed_at,
            observed_at=observed_at,
            source={"name": "cached company research", "path": source.get("path"), "as_of": row.get("as_of")},
            previous_expectation="Research was unavailable or refused at the comparison cutoff.",
            what_changed=f"Research coverage transitioned from unavailable to available (publishable valuation: {publishable}).",
            financial_significance="New research may change valuation, thesis and decision conclusions; review the detailed evidence.",
            thesis_implication="Reassess the thesis with the newly available evidence before drawing conclusions.",
            confidence="medium" if publishable else "low",
            uncertainty="Newly available cached research; verify publication date and methodology compatibility.",
            monitor_next=["review updated valuation, guidance and red flags for the affected holding"],
            dedup_group=f"research_availability:{issuer_id}",
            evidence_basis="verified_numeric" if publishable else "qualitative_only",
            portfolio_exposure={"weight": (exposure.get(issuer_id) or {}).get("weight")},
            payload={"research_availability": True, "publishable": publishable},
        )
        materiality = changes_module.assess_materiality(
            development,
            portfolio_weight=(exposure.get(issuer_id) or {}).get("weight"),
            concentration=(exposure.get(issuer_id) or {}).get("weight"),
            novelty=True,
            quantified=publishable,
            severity="medium" if publishable else "low",
        )
        development["materiality"] = materiality
        development["priority"] = materiality.get("level") or development["priority"]
        developments.append(development)
    return developments


def _collect_analysis_map(inventory: dict) -> dict:
    """Map tickers/issuer ids to extracted company summaries for transmission."""
    result: dict = {}
    for row in _inventory_rows(inventory):
        issuer_id = str(row.get("issuer_id") or "").strip()
        summary = row.get("summary") if isinstance(row.get("summary"), dict) else {}
        if not issuer_id or not summary:
            continue
        dependencies = summary.get("dependencies")
        if isinstance(dependencies, list):
            dependencies = {"dependencies": dependencies}
        normalized = {**summary, "issuer_id": issuer_id, "dependencies": dependencies or {"dependencies": []}}
        result[issuer_id] = normalized
        ticker = row.get("ticker") or (summary.get("identity") or {}).get("ticker")
        if ticker:
            result[str(ticker).upper()] = normalized
    return result


def _version_source(source: dict | None) -> dict:
    """Return the stable part of a research source record (exclude hit/miss cache telemetry)."""
    source = source if isinstance(source, dict) else {}
    return {
        "path": source.get("path"),
        "sha256": source.get("sha256"),
        "as_of": source.get("as_of"),
        "schema_status": source.get("schema_status"),
        "fingerprint": source.get("fingerprint"),
    }


def _company_versions(company_state: dict) -> dict:
    """Compact current company version map for comparison against persisted state."""
    result = {}
    for issuer_id, row in (company_state.get("companies") or {}).items():
        if not isinstance(row, dict):
            continue
        result[str(issuer_id)] = {
            "source": _version_source(row.get("source")),
            "as_of": row.get("as_of"),
            "fingerprints": row.get("fingerprints"),
        }
    return result


def _valuations_from_companies(company_state: dict) -> dict:
    """Compact current valuation map from the company state payload."""
    return {str(issuer_id): row.get("valuation") for issuer_id, row in (company_state.get("companies") or {}).items() if isinstance(row, dict) and row.get("valuation")}


def _calendar_summaries(analysis_map: dict) -> dict:
    """Keep only calendar-relevant summary fields for the upcoming-events walker."""
    picked_keys = (
        "ticker",
        "issuer_id",
        "identity",
        "distributions",
        "debt_maturities",
        "management_guidance",
        "guidance",
        "fiscal_calendar",
        "thesis",
        "calendar",
        "upcoming_events",
        "scheduled_events",
        "shareholder_meetings",
        "investor_days",
        "dividend_calendar",
        "capital_structure",
        "debt_schedule",
    )
    result: dict = {}
    for key, summary in (analysis_map or {}).items():
        if not isinstance(summary, dict):
            continue
        issuer_id = str(summary.get("issuer_id") or key)
        if issuer_id in result:
            continue
        trimmed = {name: summary.get(name) for name in picked_keys if summary.get(name) is not None}
        if trimmed:
            result[issuer_id] = trimmed
            ticker = summary.get("ticker")
            if ticker:
                result.setdefault(str(ticker).upper(), trimmed)
    return result


def _selective_recomputation(previous_state: dict | None, *, snapshot: dict, inventory: dict, environment: dict, portfolio_info: dict) -> dict:
    """Build the explainable selective-invalidation/recomputation record."""
    previous_payload = (previous_state or {}).get("state_payload") or {}
    payload = {
        "changes": [],
        "components_reused": [],
        "components_invalidated": [],
        "components_recomputed": [],
        "reasons": {},
        "avoided_work": {},
        "actual_cost_eur": 0.0,
        "estimated_avoided_work": {},
    }
    if previous_state is None:
        payload["components_recomputed"] = [
            "portfolio_snapshot",
            "portfolio_accounting",
            "macro_conditions",
            "sector_conditions",
            "company_research",
            "valuation",
            "risk",
            "opportunities",
            "decisions",
            "upcoming_events",
            "research_priorities",
        ]
        payload["reasons"] = {"baseline": "first briefing establishes the baseline; all briefing views computed from cached evidence"}
        return payload
    changes: list[dict] = []
    prev_snapshot_id = previous_payload.get("portfolio", {}).get("snapshot_identity") or previous_payload.get("portfolio", {}).get("snapshot_fingerprint")
    current_snapshot_id = snapshot.get("snapshot_fingerprint") or snapshot.get("fingerprint")
    if prev_snapshot_id and current_snapshot_id and prev_snapshot_id != current_snapshot_id:
        changes.append({"kind": "company_evidence" if portfolio_info.get("position_changes") else "corporate_action", "assets": [], "reason": "portfolio snapshot identity changed"})
        changes.append({"kind": "price_only", "assets": [], "reason": "positions/prices changed"})
    previous_env = previous_payload.get("environment") or {}
    if sha256_json(previous_env.get("fingerprint_payload") or previous_env) != sha256_json(environment.get("fingerprint_payload") or environment):
        changes.append({"kind": "macro_factor", "factor_ids": list(environment.get("changed_factor_ids") or []), "reason": "macro/sector conditions changed"})
    prev_versions = previous_payload.get("company_versions") or {}
    for row in _inventory_rows(inventory):
        issuer_id = str(row.get("issuer_id") or "").strip()
        if not issuer_id:
            continue
        summary = row.get("summary") if isinstance(row.get("summary"), dict) else {}
        current_version = {
            "source": _version_source(row.get("source")),
            "as_of": row.get("as_of"),
            "fingerprints": summary.get("fingerprints") if summary else row.get("fingerprints"),
        }
        previous_version = prev_versions.get(issuer_id)
        if isinstance(previous_version, dict):
            previous_version = {**previous_version, "source": _version_source(previous_version.get("source"))}
        if previous_version is None:
            previous_company = (previous_payload.get("companies") or {}).get(issuer_id) or {}
            previous_version = {
                "source": _version_source(previous_company.get("source")),
                "as_of": previous_company.get("as_of"),
                "fingerprints": previous_company.get("fingerprints"),
            }
        if current_version != previous_version and row.get("summary"):
            changes.append({"kind": "company_evidence", "issuer_ids": [issuer_id], "reason": "company research/evidence changed"})
    if not changes:
        changes.append({"kind": "unchanged", "reason": "no input changed since previous authoritative briefing"})
    payload["changes"] = changes
    with contextlib.suppress(Exception):
        invalidation = build_selective_invalidation_plan(changes, issuers=[str(row.get("issuer_id")) for row in _inventory_rows(inventory) if row.get("issuer_id")])
        payload["invalidation_plan"] = invalidation
        for entry in invalidation.get("affected") or []:
            payload["components_invalidated"].append(entry.get("consumer_key"))
        for entry in invalidation.get("unaffected") or []:
            payload["components_reused"].append(entry.get("consumer_key"))
    kinds = {change.get("kind") for change in changes}
    if kinds & {"unchanged", "macro_factor"}:
        payload["components_reused"].extend(["company_research", "valuation", "thesis_monitoring", "red_flags"])
    if "company_evidence" in kinds:
        payload["components_recomputed"].extend(["company_research", "thesis_monitoring", "red_flags", "valuation_attribution"])
    if kinds & {"price_only", "fx", "corporate_action", "company_evidence"}:
        payload["components_recomputed"].extend(["portfolio_accounting", "risk", "valuation", "opportunities"])
    else:
        payload["components_recomputed"].extend(["macro_conditions", "sector_conditions", "research_priorities"])
    payload["components_reused"] = sorted(set(payload["components_reused"]))
    payload["components_invalidated"] = sorted(set(payload["components_invalidated"]))
    payload["components_recomputed"] = sorted(set(payload["components_recomputed"]))
    payload["reasons"] = {str(change.get("reason")): change.get("issuer_ids") or change.get("kind") for change in changes}
    companies_total = len(inventory.get("issuers") or {})
    company_changes = [change for change in changes if change.get("kind") == "company_evidence" and change.get("issuer_ids")]
    reused_companies = max(0, companies_total - len(company_changes))
    payload["avoided_work"] = {
        "company_research_reports_reused": reused_companies,
        "company_research_reports_refreshed": len(company_changes),
        "full_company_pipeline_avoided": True,
        "note": "Unchanged company research is reused from cache; no full company analysis pipeline was re-executed.",
    }
    payload["estimated_avoided_work"] = {
        "companies_not_rerun": reused_companies,
        "estimated_ai_calls_avoided": 0 if reused_companies == 0 else reused_companies,
        "basis": "one saved company-research pass per unchanged company is avoided (conservative planning estimate, not a billed amount)",
    }
    return payload
