"""Novelty, deduplication and explainable materiality for briefing developments.

Rule thresholds live in ``data/briefing/materiality_rules.json``. Event
lifecycle vocabulary is reused from :mod:`invest.analysis.event_registry` so
rumor-to-confirmed and rumor-to-disproved transitions mean the same thing in
the registry and in the briefing.
"""

from __future__ import annotations

import copy
import re
from typing import Any

from ..analysis.event_registry import LIFECYCLE_STATUSES, classify_event_category, detect_substantive_change, infer_lifecycle_status
from ..resources import data_json
from .contracts import ATTENTION_LEVELS, ATTENTION_RANK, CHANGE_STATUSES, first_present, priority_rank, round_or_none, sha256_json, short_hash

_RULES: dict = data_json("briefing/materiality_rules.json")
_STOPWORDS = set(_RULES.get("token_stopwords") or [])
_CONCENTRATION_THRESHOLD = float(_RULES.get("concentration_threshold", 0.10))
_LARGE_CONCENTRATION_THRESHOLD = float(_RULES.get("large_concentration_threshold", 0.20))
_PERMANENT_CRITICAL_WEIGHT = float(_RULES.get("permanent_impairment_min_weight_for_critical", 0.10))
_PERMANENT_HIGH_WEIGHT = float(_RULES.get("permanent_impairment_min_weight_for_high", 0.02))
_LARGE_MOVE_THRESHOLD = float(_RULES.get("large_move_threshold", 0.05))
_REGULATORY_CATEGORIES = set(_RULES.get("regulatory_categories") or [])
_GEOPOLITICAL_CATEGORIES = set(_RULES.get("geopolitical_categories") or [])
_PRICE_CATEGORIES = set(_RULES.get("price_fluctuation_categories") or [])
_LOW_RELIABILITY = set(_RULES.get("low_reliability_values") or [])
_HIGH_RELIABILITY = set(_RULES.get("high_reliability_values") or [])
_VERIFIED_LIFECYCLE = set(_RULES.get("verified_lifecycle_statuses") or [])
_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9\-\.]*")
_UNAVAILABLE_STATUSES = {"unavailable", "missing", "unknown", "insufficient_evidence", "insufficient"}
_DETERIORATED_STATUSES = {"deteriorated", "weakened", "invalidated", "under_pressure"}
_IMPROVED_STATUSES = {"strengthened", "improved"}


def _tokens(*texts: Any) -> set[str]:
    """Return normalized content tokens from text fragments."""
    found: set[str] = set()
    for text in texts:
        for token in _TOKEN_RE.findall(str(text or "").lower()):
            token = token.strip(".")
            if len(token) > 2 and token not in _STOPWORDS:
                found.add(token)
    return found


def _containment(left: set[str], right: set[str]) -> float:
    """Return overlap containment of the smaller token set in the larger."""
    if not left or not right:
        return 0.0
    return len(left & right) / min(len(left), len(right))


def _status_text(value: Any, keys: tuple[str, ...] = ("status", "change_status", "lifecycle_status", "lifecycle", "state", "thesis_state", "condition", "evidence_status")) -> str | None:
    """Extract a normalized status word from a string or mapping."""
    if isinstance(value, str):
        return value.strip().lower() or None
    if isinstance(value, dict):
        for key in keys:
            raw = value.get(key)
            if isinstance(raw, str) and raw.strip():
                return raw.strip().lower()
        payload = value.get("payload") if isinstance(value.get("payload"), dict) else {}
        parameters = value.get("parameters") if isinstance(value.get("parameters"), dict) else {}
        for source in (payload, parameters):
            for key in ("lifecycle_status", "status", "state"):
                raw = source.get(key)
                if isinstance(raw, str) and raw.strip():
                    return raw.strip().lower()
    return None


def _present(value: Any) -> bool:
    """Return whether a previous/current observation carries any content."""
    if value is None:
        return False
    if isinstance(value, dict):
        return bool(value)
    if isinstance(value, str):
        return bool(value.strip())
    return bool(value)


def _is_unavailable(status: str | None) -> bool:
    """Return whether a status word means evidence is unavailable."""
    return status is not None and (status in _UNAVAILABLE_STATUSES or status.startswith("insufficient"))


_STRONG_VERIFIED_LIFECYCLE = {"enacted", "effective", "formally_adopted"}


def _initial_transition(current: Any, curr_status: str | None, kind: str | None) -> str | None:
    """Classify a first observation (no previous state)."""
    if curr_status in _STRONG_VERIFIED_LIFECYCLE:
        return "newly_verified"
    if kind in {"event", "claim", "development"} and isinstance(current, dict):
        source = current.get("source") if isinstance(current.get("source"), dict) else {}
        if current.get("published_at") or source:
            return "newly_published"
    return "newly_observed"


def _lifecycle_transition(prev_status: str | None, curr_status: str | None) -> str | None:
    """Classify event/claim lifecycle transitions (rumor confirm/disprove, supersession)."""
    if curr_status not in LIFECYCLE_STATUSES and prev_status not in LIFECYCLE_STATUSES:
        return None
    if curr_status == "superseded" and prev_status != "superseded":
        return "superseded"
    if curr_status in {"reversed", "expired", "resolved"} and prev_status not in {"reversed", "expired", "resolved", "superseded"}:
        return "resolved"
    if prev_status == "rumored" and curr_status in _VERIFIED_LIFECYCLE:
        return "newly_verified"
    if prev_status in {"resolved", "superseded", "expired", "reversed"} and curr_status in LIFECYCLE_STATUSES:
        return "revised"
    return None


def _direction_transition(prev_status: str | None, curr_status: str | None) -> str | None:
    """Classify improvement/deterioration/recovery status movements."""
    if curr_status == "recovered" and prev_status != "recovered":
        return "recovered"
    if curr_status in _DETERIORATED_STATUSES and prev_status != curr_status:
        return "deteriorated"
    if curr_status in _IMPROVED_STATUSES and prev_status != curr_status:
        return "improved"
    return None


def _substantive_transition(previous: Any, current: Any, kind: str | None) -> str | None:
    """Use the event registry's economic-field diff for event snapshots."""
    if kind != "event" or not isinstance(previous, dict) or not isinstance(current, dict):
        return None
    if not (previous.get("facts_fingerprint") or current.get("facts_fingerprint") or previous.get("lifecycle_status") or current.get("lifecycle_status")):
        return None
    return "persistent" if not detect_substantive_change(previous, current)["substantive_change"] else "revised"


def _equality_transition(prev_status: str | None, curr_status: str | None, kind: str | None) -> str | None:
    """Classify unchanged/persistent observations and evidence upgrades."""
    if curr_status == "verified" and prev_status not in (None, "verified"):
        return "newly_verified"
    if prev_status and curr_status and prev_status == curr_status:
        return "persistent" if kind == "event" else "unchanged"
    return None


def _numeric_transition(previous: Any, current: Any, kind: str | None) -> str | None:
    """Classify numeric value movements for valuation/thesis-like mappings."""
    if not isinstance(previous, dict) or not isinstance(current, dict):
        return None
    prev_number = round_or_none(first_present(previous, "value", "score", "rating"))
    curr_number = round_or_none(first_present(current, "value", "score", "rating"))
    if prev_number is None or curr_number is None:
        return None
    if curr_number == prev_number:
        return "unchanged"
    if kind in {"thesis", "valuation"}:
        return "improved" if curr_number > prev_number else "deteriorated"
    return "revised"


def _transition_status(value: Any, kind: str | None) -> str | None:
    """Extract the status governing a transition (lifecycle first for events)."""
    if kind in {"event", "claim", "development"}:
        lifecycle = _status_text(value, keys=("lifecycle_status", "lifecycle"))
        if lifecycle:
            return lifecycle
    return _status_text(value)


def classify_transition(previous: dict | str | None, current: dict | str | None, *, kind: str | None = None) -> str:
    """Classify the transition between two observations into a CHANGE_STATUSES value.

    Accepts mappings with status/evidence/lifecycle keys or plain strings.
    Event/claim kinds reuse the event-registry lifecycle vocabulary (rumored
    to verified is ``newly_verified``; rumored to reversed/expired is
    ``resolved``; supersession is ``superseded``).
    """
    prev_status = _transition_status(previous, kind)
    curr_status = _transition_status(current, kind)
    if curr_status is None and kind in {"event", "claim", "development"} and isinstance(current, dict):
        curr_status = infer_lifecycle_status(
            title=str(current.get("title") or ""),
            text=str(current.get("what_happened") or current.get("summary") or ""),
            explicit=None,
        )
    if not _present(previous) and not _present(current):
        return "unavailable"
    if not _present(previous):
        return _initial_transition(current, curr_status, kind) or "newly_observed"
    if not _present(current) or _is_unavailable(curr_status):
        return "unavailable"
    if _is_unavailable(prev_status):
        return "recovered"
    checks = (
        _lifecycle_transition(prev_status, curr_status),
        _direction_transition(prev_status, curr_status),
        _substantive_transition(previous, current, kind),
        _equality_transition(prev_status, curr_status, kind),
        _numeric_transition(previous, current, kind),
    )
    for result in checks:
        if result in CHANGE_STATUSES:
            return result
    return "revised"


def _payload_of(event: dict) -> dict:
    """Return a development's payload mapping (or an empty mapping)."""
    payload = event.get("payload")
    return payload if isinstance(payload, dict) else {}


def _issuer_of(event: dict) -> tuple[str | None, str | None]:
    """Return ``(issuer_id, ticker)`` for a development-like mapping."""
    payload = _payload_of(event)
    issuer_id = first_present(event, "issuer_id") or first_present(payload, "issuer_id")
    ticker = first_present(event, "ticker", "symbol") or first_present(payload, "ticker", "symbol")
    return (str(issuer_id) if issuer_id else None, str(ticker).upper() if ticker else None)


def _category_of(event: dict) -> str | None:
    """Return the normalized event/development category."""
    raw = first_present(event, "category", "event_category", "subcategory") or first_present(_payload_of(event), "category", "event_category")
    return str(raw).strip().lower() if raw else None


def canonical_event_key(event: dict) -> str:
    """Return a stable canonical identity string for one development/event.

    Explicit canonical/event ids win; otherwise a deterministic signature over
    category, issuer and normalized title/what-happened tokens is used.
    """
    row = event if isinstance(event, dict) else {}
    explicit = first_present(row, "canonical_event_id", "event_id")
    if explicit:
        return f"event:{explicit}"
    group = row.get("dedup_group")
    if group:
        return f"group:{group}"
    issuer_id, ticker = _issuer_of(row)
    signature = sha256_json(
        {
            "category": _category_of(row),
            "issuer_id": issuer_id,
            "ticker": ticker,
            "tokens": sorted(_tokens(row.get("title"), row.get("what_happened") or row.get("summary")))[:14],
        }
    )[:20]
    return f"sig:{_category_of(row)}|{issuer_id or ticker or ''}|{signature}"


def _previous_rows(previous_state: dict | None) -> list[dict]:
    """Extract development-like rows from a persisted state entry."""
    if not isinstance(previous_state, dict):
        return []
    sections: list[Any] = [previous_state.get("significant_events"), previous_state.get("developments")]
    payload = previous_state.get("state_payload") if isinstance(previous_state.get("state_payload"), dict) else {}
    sections.extend([payload.get("significant_events"), payload.get("developments")])
    rows: list[dict] = []
    for section in sections:
        for row in section or []:
            if isinstance(row, dict):
                rows.append(row)
            elif row:
                rows.append({"development_id": str(row)})
    return rows


def _previous_index(previous_state: dict | None) -> dict[str, dict]:
    """Index previous developments by development id, event id and canonical key."""
    index: dict[str, dict] = {}
    for row in _previous_rows(previous_state):
        for key in (row.get("development_id"), row.get("event_id"), canonical_event_key(row)):
            if key:
                index[str(key)] = row
    return index


def _find_previous(development: dict, index: dict[str, dict]) -> dict | None:
    """Find the previous-state row matching a development, if any."""
    keys = [development.get("development_id"), development.get("event_id"), canonical_event_key(development)]
    keys.extend(development.get("merged_development_ids") or [])
    for key in keys:
        if key and str(key) in index:
            return index[str(key)]
    return None


def _transition_against_previous(current: dict, previous_row: dict) -> str:
    """Classify a development against its previous-state row."""
    kind = "event" if (current.get("event_id") or previous_row.get("event_id") or current.get("lifecycle_status")) else None
    return classify_transition(previous_row, current, kind=kind)


def development_content_signature(development: dict) -> str:
    """Return a substantive fingerprint of a development's observed content.

    Status labels alone cannot distinguish two successive material revisions with the same
    transition name (for example two ``revised`` macroeconomic observations), so persisted
    state and change detection compare this content fingerprint as well.
    """
    row = development if isinstance(development, dict) else {}
    payload = _payload_of(row)
    change = payload.get("environment_change") if isinstance(payload.get("environment_change"), dict) else {}
    return sha256_json(
        {
            "category": _category_of(row),
            "subcategory": row.get("subcategory") or payload.get("subcategory"),
            "title": row.get("title"),
            "what_happened": row.get("what_happened") or row.get("summary"),
            "what_changed": row.get("what_changed"),
            "available_at": row.get("available_at") or row.get("published_at"),
            "current_value": change.get("current_value"),
            "previous_value": change.get("previous_value"),
        }
    )[:24]


def _status_against_previous(current: dict, previous_row: dict) -> str:
    """Return the status to stamp on a development already seen previously."""
    previous_status = _status_text(previous_row)
    current_payload = _payload_of(current)
    previous_payload = _payload_of(previous_row)
    current_underlying = str(current_payload.get("underlying_status") or _status_text(current) or "").strip().lower()
    previous_underlying = str(previous_payload.get("underlying_status") or previous_row.get("underlying_status") or previous_status or "").strip().lower()
    meaningful = {"newly_verified", "resolved", "superseded", "revised", "recovered", "improved", "deteriorated"}
    content_previous = str(previous_row.get("content_signature") or development_content_signature(previous_row))
    content_current = str(current.get("content_signature") or development_content_signature(current))
    if content_previous and content_current and content_previous != content_current:
        # Same event identity but different observed content: a genuine revision, never unchanged.
        # Check lifecycle transitions first so rumor->confirmed still maps to newly_verified.
        transition = _transition_against_previous(current, previous_row)
        if transition in meaningful:
            return transition
        if current_underlying in meaningful:
            return current_underlying
        return "revised"
    if previous_status in {"persistent", "unchanged"} and current_underlying == previous_underlying:
        return "persistent" if (current.get("event_id") or previous_row.get("event_id")) else "unchanged"
    comparison_previous = dict(previous_row)
    if previous_underlying:
        comparison_previous["status"] = previous_underlying
    comparison_current = dict(current)
    if current_underlying:
        comparison_current["status"] = current_underlying
    transition = _transition_against_previous(comparison_current, comparison_previous)
    meaningful = {"newly_verified", "resolved", "superseded", "revised", "recovered", "improved", "deteriorated"}
    if transition in meaningful:
        return transition
    return "persistent" if (current.get("event_id") or previous_row.get("event_id")) else "unchanged"


def _source_tier(development: dict) -> str | None:
    """Return the normalized source tier for a development, where present."""
    source = development.get("source") if isinstance(development.get("source"), dict) else {}
    raw = first_present(development, "source_tier") or first_present(source, "tier", "source_tier", "reliability") or first_present(_payload_of(development), "source_tier", "source_reliability")
    return str(raw).strip().lower() if raw else None


def _representative_rank(development: dict) -> tuple[int, int, int]:
    """Rank developments so verified/high-tier reports represent merged groups."""
    tier = _source_tier(development)
    lifecycle = _status_text(development, keys=("lifecycle_status", "status"))
    tier_rank = 3 if tier in _HIGH_RELIABILITY else (0 if tier in _LOW_RELIABILITY else 1)
    lifecycle_rank = 2 if lifecycle in _VERIFIED_LIFECYCLE else (0 if lifecycle == "rumored" else 1)
    return (tier_rank, lifecycle_rank, -priority_rank(development.get("priority")))


def _same_development(left: dict, right: dict) -> bool:
    """Return whether two developments describe the same underlying event."""
    if canonical_event_key(left) == canonical_event_key(right):
        return True
    left_event, right_event = left.get("event_id"), right.get("event_id")
    if left_event and right_event:
        return str(left_event) == str(right_event)
    if left.get("dedup_group") and right.get("dedup_group"):
        return left.get("dedup_group") == right.get("dedup_group")
    for source_row, other_row in ((left, right), (right, left)):
        parent = first_present(_payload_of(source_row), "consequence_of", "parent_event_id", "caused_by_event_id")
        if parent and other_row.get("event_id") and str(parent) == str(other_row.get("event_id")):
            return True
    if not _compatible_category(left, right) or not _compatible_issuer(left, right):
        return False
    left_tokens = _tokens(left.get("title"), left.get("what_happened") or left.get("summary"))
    right_tokens = _tokens(right.get("title"), right.get("what_happened") or right.get("summary"))
    return _containment(left_tokens, right_tokens) >= 0.6


def _compatible_category(left: dict, right: dict) -> bool:
    """Return whether two developments' categories can describe the same event."""
    left_category, right_category = _category_of(left), _category_of(right)
    if not left_category or not right_category or left_category == right_category:
        return True
    inferred_left = classify_event_category(title=str(left.get("title") or ""), text=str(left.get("what_happened") or ""), explicit=left_category)
    inferred_right = classify_event_category(title=str(right.get("title") or ""), text=str(right.get("what_happened") or ""), explicit=right_category)
    return inferred_left == inferred_right


def _compatible_issuer(left: dict, right: dict) -> bool:
    """Return whether two developments can share an issuer/event subject."""
    left_issuer, right_issuer = _issuer_of(left), _issuer_of(right)
    if left_issuer == right_issuer or not all(left_issuer) or not all(right_issuer):
        return True
    shared_left = {(row.get("issuer_id"), row.get("ticker")) for row in left.get("affected_issuers") or [] if isinstance(row, dict)}
    shared_right = {(row.get("issuer_id"), row.get("ticker")) for row in right.get("affected_issuers") or [] if isinstance(row, dict)}
    return bool(shared_left & shared_right)


def _merge_group(rows: list[dict]) -> dict:
    """Merge duplicate developments, keeping the best-corroborated representative."""
    representative = copy.deepcopy(max(rows, key=_representative_rank))
    source_ids = sorted({str(source_id) for row in rows for source_id in [*(row.get("source_ids") or []), row.get("source_id")] if source_id})
    representative["source_ids"] = source_ids
    representative["merged_development_ids"] = [row.get("development_id") for row in rows if row.get("development_id")]
    representative["merged_statuses"] = sorted({str(row.get("status")) for row in rows if row.get("status")})
    best_priority = min(rows, key=lambda row: priority_rank(row.get("priority"))).get("priority")
    if best_priority in ATTENTION_LEVELS:
        representative["priority"] = best_priority
    if len(rows) > 1 and not representative.get("dedup_group"):
        representative["dedup_group"] = f"DEDUP_{short_hash(canonical_event_key(representative), 16)}"
    return representative


def deduplicate_developments(developments: list[dict], *, previous_state: dict | None = None) -> tuple[list[dict], dict]:
    """Collapse syndicated/repeated/consequential reports of one event into one development.

    Developments already present in ``previous_state`` are stamped
    ``persistent``/``unchanged`` (or a meaningful transition such as
    ``newly_verified`` for rumor-to-confirmed), so repeated runs never
    re-announce the same event as new. Returns ``(developments, summary)``.
    """
    rows = [copy.deepcopy(row) for row in developments or [] if isinstance(row, dict)]
    groups: list[list[dict]] = []
    for row in rows:
        for group in groups:
            if any(_same_development(row, member) for member in group):
                group.append(row)
                break
        else:
            groups.append([row])
    previous_index = _previous_index(previous_state)
    output: list[dict] = []
    persistent_count = 0
    for group in groups:
        merged = _merge_group(group)
        previous_row = _find_previous(merged, previous_index)
        if previous_row is not None:
            stamped = _status_against_previous(merged, previous_row)
            merged["previous_status"] = _status_text(previous_row)
            merged["status"] = stamped
            if stamped in {"persistent", "unchanged"}:
                persistent_count += 1
        output.append(merged)
    summary = {
        "input_count": len(rows),
        "output_count": len(output),
        "duplicates_merged": len(rows) - len(output),
        "persistent_count": persistent_count,
        "new_count": len(output) - persistent_count,
    }
    return output, summary


def _exposure_value(development: dict, *keys: str) -> float | None:
    """Return a portfolio exposure fraction from a development, where present."""
    exposure = development.get("portfolio_exposure") if isinstance(development.get("portfolio_exposure"), dict) else {}
    for key in keys:
        value = round_or_none(first_present(development, key))
        if value is None:
            value = round_or_none(first_present(exposure, key))
        if value is None:
            value = round_or_none(first_present(_payload_of(development), key))
        if value is not None:
            return value / 100.0 if key.endswith("_pct") else value
    return None


def _price_move_fraction(development: dict) -> float | None:
    """Return the absolute price-move fraction carried by a development, if any."""
    payload = _payload_of(development)
    for key in ("price_move", "move_pct", "change_pct", "price_change_pct"):
        value = round_or_none(first_present(development, key) or first_present(payload, key))
        if value is not None:
            return abs(value) / 100.0 if abs(value) > 1.0 else abs(value)
    return None


def _is_rumor(development: dict, reliability: str | None) -> bool:
    """Return whether a development is an unverified rumor-grade report."""
    if reliability in _LOW_RELIABILITY:
        return True
    return _status_text(development, keys=("lifecycle_status", "status")) == "rumored"


def _raise(level: str, candidate: str) -> str:
    """Return the more attention-worthy of two levels."""
    return candidate if ATTENTION_RANK[candidate] < ATTENTION_RANK[level] else level


def assess_materiality(
    development: dict,
    *,
    portfolio_weight: float | None = None,
    concentration: float | None = None,
    severity: str | None = None,
    quantified: bool = True,
    novelty: bool = True,
    source_reliability: str | None = None,
    thesis_sensitive: bool = False,
    urgency: str | None = None,
    duration: str | None = None,
    already_reflected: bool | None = None,
    permanent_impairment: bool = False,
) -> dict:
    """Assess materiality with ordered, explainable rules (no opaque numeric score).

    Rule order: permanent impairment on a concentrated holding is critical;
    material unquantifiable regulatory/geopolitical events can be high
    (missing quantification is never itself low materiality); thesis-sensitive
    high-severity items are high; ordinary price fluctuation without a
    fundamental change is medium/informational unless concentration and move
    size are both large. Low-reliability rumors are capped at medium and
    already-reflected developments are downgraded one level, each with an
    explicit reason.
    """
    row = development if isinstance(development, dict) else {}
    payload = _payload_of(row)
    weight = portfolio_weight if portfolio_weight is not None else _exposure_value(row, "weight", "weight_pct")
    conc = concentration if concentration is not None else _exposure_value(row, "concentration", "weight", "weight_pct")
    if conc is None:
        conc = weight  # a single holding's portfolio weight is its concentration
    effective_severity = str(severity or first_present(row, "severity") or first_present(payload, "severity") or "").strip().lower() or None
    category = _category_of(row)
    reliability_raw = source_reliability or _source_tier(row)
    reliability = reliability_raw.strip().lower() if isinstance(reliability_raw, str) else None
    effective_quantified = bool(payload["quantified"]) if "quantified" in payload else bool(quantified)
    effective_novelty = bool(novelty) and row.get("status") not in {"persistent", "unchanged"}
    effective_reflected = bool(already_reflected) if already_reflected is not None else bool(first_present(row, "already_reflected") or first_present(payload, "already_reflected"))
    effective_permanent = bool(permanent_impairment or first_present(row, "permanent_impairment") or first_present(payload, "permanent_impairment"))
    thesis_flag = bool(thesis_sensitive or first_present(payload, "thesis_sensitive") or row.get("thesis_implication"))
    move_fraction = _price_move_fraction(row)
    rules: list[str] = []
    reasons: list[str] = []
    level = "informational"
    if effective_permanent:
        if (weight is not None and weight >= _PERMANENT_CRITICAL_WEIGHT) or (conc is not None and conc >= _PERMANENT_CRITICAL_WEIGHT):
            level = _raise(level, "critical")
            rules.append("permanent_impairment_concentrated")
            reasons.append("permanent impairment affecting a concentrated holding outranks ordinary market fluctuation")
        elif weight is None or weight >= _PERMANENT_HIGH_WEIGHT:
            level = _raise(level, "high")
            rules.append("permanent_impairment")
            reasons.append("permanent impairment is fundamentally material even without a precise portfolio weight")
        else:
            level = _raise(level, "medium")
            rules.append("permanent_impairment_small_holding")
            reasons.append("permanent impairment confined to a small holding")
    if category in _REGULATORY_CATEGORIES | _GEOPOLITICAL_CATEGORIES and not effective_quantified:
        level = _raise(level, "high")
        rules.append("material_unquantifiable_regulatory_or_geopolitical")
        reasons.append("material regulatory/geopolitical development without quantification; missing quantification is not low materiality")
    if thesis_flag and effective_severity in {"high", "critical"}:
        level = _raise(level, "high")
        rules.append("thesis_sensitive_high_severity")
        reasons.append("development is sensitive to the investment thesis at high severity")
        if conc is not None and conc >= _LARGE_CONCENTRATION_THRESHOLD:
            level = _raise(level, "critical")
            rules.append("thesis_sensitive_concentrated")
            reasons.append("thesis-sensitive development on a highly concentrated holding")
    if effective_severity == "critical":
        level = _raise(level, "critical" if (conc is not None and conc >= _CONCENTRATION_THRESHOLD) else "high")
        rules.append("critical_severity")
        reasons.append("critical severity development")
    elif effective_severity == "high":
        level = _raise(level, "high" if (weight is not None and weight >= _CONCENTRATION_THRESHOLD) else "medium")
        rules.append("high_severity")
        reasons.append("high severity development")
    is_price_move = category in _PRICE_CATEGORIES or effective_severity in {"large_move", "price_move", "large_price_move"}
    if is_price_move and not rules:
        large = (conc is not None and conc >= _LARGE_CONCENTRATION_THRESHOLD) and (
            effective_severity in {"large_move", "price_move", "large_price_move"} or (move_fraction is not None and move_fraction >= _LARGE_MOVE_THRESHOLD)
        )
        level = "medium" if large else "informational"
        rules.append("ordinary_price_fluctuation")
        reasons.append(
            "ordinary price fluctuation without a fundamental change is material only with both concentration and a large move" if large else "ordinary price fluctuation without a fundamental change"
        )
    if not rules:
        level = "medium" if effective_severity == "medium" else "informational"
        rules.append("default_severity")
        reasons.append(f"no higher rule fired; severity={effective_severity or 'unspecified'}")
    if _is_rumor(row, reliability) and ATTENTION_RANK[level] < ATTENTION_RANK["medium"]:
        level = "medium"
        rules.append("low_reliability_rumor_cap")
        reasons.append("low-reliability rumor is capped at medium and can never be critical")
    if effective_reflected:
        downgraded = ATTENTION_LEVELS[min(ATTENTION_RANK[level] + 1, len(ATTENTION_LEVELS) - 1)]
        if downgraded != level:
            reasons.append("already reflected in prices or prior assessment; downgraded one level")
        level = downgraded
        rules.append("already_reflected_downgrade")
    factors = {
        "portfolio_weight": weight,
        "concentration": conc,
        "severity": effective_severity,
        "category": category,
        "quantified": effective_quantified,
        "novelty": effective_novelty,
        "source_reliability": reliability,
        "thesis_sensitive": thesis_flag,
        "urgency": urgency,
        "duration": duration,
        "already_reflected": effective_reflected,
        "permanent_impairment": effective_permanent,
        "price_move_fraction": move_fraction,
        "rules_version": _RULES.get("version"),
    }
    return {"level": level, "reasons": reasons, "rules": rules, "factors": factors}


def filter_new_developments(developments: list[dict], *, previous_state: dict | None = None, baseline: bool) -> list[dict]:
    """Keep only genuinely new developments, or mark baseline observations on first runs.

    With ``baseline=True`` every development is kept but stamped as a baseline
    observation (``is_new=False``) so a first briefing never claims existing
    conditions are new. Otherwise previously-seen items are stamped
    persistent/unchanged and removed; a quiet day returns an empty list.
    """
    rows = [copy.deepcopy(row) for row in developments or [] if isinstance(row, dict)]
    previous_index = _previous_index(previous_state)
    marked: list[dict] = []
    for row in rows:
        previous_row = _find_previous(row, previous_index)
        if previous_row is not None:
            row["previous_status"] = _status_text(previous_row)
            row["status"] = _status_against_previous(row, previous_row)
        row["is_new"] = row.get("status") not in {"persistent", "unchanged"}
        if baseline:
            row["baseline"] = True
            row["is_new"] = False
            if row.get("status") in {"newly_observed", "newly_published", "newly_verified"}:
                row["pre_baseline_status"] = row.get("status")
                row["status"] = "persistent"
        marked.append(row)
    if baseline:
        return marked
    return [row for row in marked if row.get("status") not in {"persistent", "unchanged"}]


def _shared_key(development: dict) -> str | None:
    """Return an explicit shared-event grouping key, where one is supplied."""
    payload = _payload_of(development)
    raw = first_present(development, "shared_event_id", "shared_group_id") or first_present(payload, "shared_event_id", "shared_group", "group_id")
    return str(raw) if raw else None


def _explicit_event_identity(development: dict) -> str | None:
    """Return an explicit canonical/e registry event identity for conflict checks."""
    payload = _payload_of(development)
    raw = first_present(development, "canonical_event_id", "event_id") or first_present(payload, "canonical_event_id", "event_id")
    return str(raw) if raw else None


def _affected_entry(development: dict) -> dict:
    """Return one issuer entry for a shared development's affected list."""
    issuer_id, ticker = _issuer_of(development)
    entry: dict[str, Any] = {"issuer_id": issuer_id, "ticker": ticker}
    exposure = development.get("portfolio_exposure") if isinstance(development.get("portfolio_exposure"), dict) else {}
    weight = _exposure_value(development, "weight", "weight_pct")
    if weight is not None:
        entry["weight"] = weight
    if exposure:
        entry["exposure"] = copy.deepcopy(exposure)
    return entry


SHARED_SUBJECT_CATEGORIES = frozenset(
    {
        "environment",
        "macro",
        "sector",
        "sectors",
        "geopolitical",
        "geopolitics",
        "geopolitical_regulatory",
        "regulatory",
        "regulatory_change",
        "export_control",
        "trade_restriction",
        "tariff",
        "sanctions",
        "commodity_supply_or_demand_change",
        "commodities",
        "supply_disruption",
        "commodity_shock",
        "energy_supply",
        "shipping_disruption",
        "armed_conflict",
        "armed_conflict_geopolitical_escalation",
        "technology_restriction",
        "competition_ruling",
        "taxation",
        "industry",
        "currency",
        "interest_rates",
        "material_development",
    }
)


def group_shared_developments(developments: list[dict]) -> list[dict]:
    """Group shared events affecting multiple holdings under one development.

    Rows sharing an explicit shared-event key, or the same category/subject
    across different issuers, collapse into one development carrying
    ``affected_issuers`` and per-issuer ``issuer_exposures`` (the original
    rows), preserving each holding's exposure detail.
    """
    rows = [copy.deepcopy(row) for row in developments or [] if isinstance(row, dict)]
    groups: list[list[dict]] = []
    for row in rows:
        placed = False
        for group in groups:
            head = group[0]
            row_key, head_key = _shared_key(row), _shared_key(head)
            same_key = row_key is not None and row_key == head_key
            row_event, head_event = _explicit_event_identity(row), _explicit_event_identity(head)
            conflicting_event_ids = bool(row_event and head_event and row_event != head_event and not same_key)
            row_issuer, head_issuer = _issuer_of(row), _issuer_of(head)
            both_have_distinct_issuers = all(row_issuer) and all(head_issuer) and row_issuer != head_issuer
            same_subject = (
                not conflicting_event_ids
                and both_have_distinct_issuers
                and _category_of(row) == _category_of(head)
                and _category_of(row) in SHARED_SUBJECT_CATEGORIES
                and _containment(_tokens(row.get("title"), row.get("what_happened")), _tokens(head.get("title"), head.get("what_happened"))) >= 0.6
            )
            if same_key or same_subject:
                group.append(row)
                placed = True
                break
        if not placed:
            groups.append([row])
    output: list[dict] = []
    for group in groups:
        if len(group) == 1:
            output.append(group[0])
            continue
        merged = copy.deepcopy(group[0])
        issuers: list[dict] = []
        seen: set[tuple[Any, Any]] = set()
        for member in group:
            entry = _affected_entry(member)
            identity = (entry.get("issuer_id"), entry.get("ticker"))
            if identity not in seen:
                seen.add(identity)
                issuers.append(entry)
        merged["affected_issuers"] = issuers
        merged["issuer_exposures"] = group
        merged["merged_development_ids"] = [row.get("development_id") for row in group if row.get("development_id")]
        source_ids = sorted({str(s) for row in group for s in [*(row.get("source_ids") or []), row.get("source_id")] if s})
        merged["source_ids"] = source_ids
        best_row = min(group, key=lambda row: priority_rank(row.get("priority")))
        best_priority = best_row.get("priority")
        if best_priority in ATTENTION_LEVELS:
            merged["priority"] = best_priority
            if best_row is not group[0] and isinstance(best_row.get("materiality"), dict):
                merged["materiality"] = copy.deepcopy(best_row["materiality"])
        output.append(merged)
    return output


__all__ = [
    "assess_materiality",
    "canonical_event_key",
    "classify_transition",
    "deduplicate_developments",
    "filter_new_developments",
    "group_shared_developments",
]
