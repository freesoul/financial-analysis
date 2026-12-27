"""Deterministic quality review of daily briefing reports.

These checks look for *misleading or unsafe* output, not merely schema conformance:
diagnostic valuations presented as allocation bases, stale prices described as live,
invented probabilities, double-counted events, priority inversions, insufficient research
presented as a justified "do nothing", private amounts leaking into public renderings,
internal arithmetic inconsistencies, baseline/quiet-day fabrication and dishonest market
timestamps. Every finding is ``{check, status: pass|warn|fail, message, evidence}``.

:func:`usability_review` is a deterministic acceptance checklist (no AI) answering whether
the executive briefing is digestible, financially meaningful, prioritized and honest.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from datetime import timedelta
from typing import Any

from invest.briefing.contracts import DECISION_STATES, first_present, parse_datetime, priority_rank, round_or_none
from invest.briefing.privacy import PUBLIC_SENSITIVE_TEXT_PATTERNS
from invest.briefing.render import (
    MATERIAL_PRIORITIES,
    MAX_ATTENTION_ITEMS,
    STALE_STATUSES,
    is_context_private_key,
    is_private_key,
    is_public_context_numeric_key,
    is_withheld_valuation,
    public_report,
    render_executive_markdown,
    render_executive_text,
    render_report_json,
)

PASS, WARN, FAIL = "pass", "warn", "fail"
NEW_STATUSES = frozenset({"newly_observed", "newly_published", "newly_verified"})
CLOSED_MARKET_STATES = frozenset({"weekend", "holiday", "closed"})
ALLOWED_PROBABILITY_BASES = frozenset({"market_implied", "published_source", "documented_model", "provider_reported"})
ORDINARY_PRICE_CATEGORIES = frozenset({"price_move", "price_fluctuation", "market_move", "price", "market_price"})
NO_CHANGE_STATES = frozenset({"no_change_justified"})
INADEQUATE_RESEARCH_MARKERS = frozenset({"inadequate", "insufficient", "incomplete", "insufficient_evidence", "inadequate_research"})
PRICE_INPUT_MARKERS = ("price", "quote", "close", "market")
PUBLIC_NUMERIC_MARKERS = ("price", "weight", "rate", "date", "pct", "ratio")
# Default single-holding concentration threshold when the report does not provide one.
DEFAULT_CONCENTRATION_WEIGHT = 0.10
WEIGHT_TOLERANCE = 0.01
GAP_TOLERANCE = 0.005
TWO_MINUTE_WORDS = 500
OVERWHELM_WORDS = 800
NON_NARRATIVE_KEYS = frozenset({"issuer_name", "name", "company", "ticker", "issuer_id", "schema", "development_id", "briefing_id", "content_fingerprint", "url", "source_url"})

# Claims that market data is live: "live prices", "real-time quotes", "prices are live" (negations excluded).
_LIVE_RE = re.compile(
    r"(?<!not )(?<!never )(?<!non-)(?<!no )\b(?:live|real[- ]?time|streaming)\s+(?:market\s+)?(?:price|prices|pricing|quote|quotes|data|close|marks?)\b"
    r"|\b(?:price|prices|quote|quotes|market data)\s+(?:are\s+|is\s+)?(?:live|real[- ]?time|streaming)\b",
    re.IGNORECASE,
)
_PROBABILITY_TOPIC_RE = re.compile(r"\b(recession|crash|default|downturn|depression|bear market|correction|collapse)\b", re.IGNORECASE)
# A numeric probability stated next to a probability word ("35% probability", "probability of recession at 40%").
_PROBABILITY_CLAIM_RE = re.compile(
    r"\d{1,3}(?:\.\d+)?\s*%\s+(?:probability|chance|likelihood|odds)\b"
    r"|\b(?:probability|chance|likelihood|odds)\s+(?:of\s+)?(?:an?\s+)?[\w\s-]{0,30}?(?:at|of|is|=|:)?\s*(?:\d{1,3}(?:\.\d+)?\s*%|0\.\d+\b)",
    re.IGNORECASE,
)
_OPTIMAL_RE = re.compile(r"\b(optimal|optimum|proven best|best possible)\b", re.IGNORECASE)
_TRADE_RE = re.compile(r"\b(buy|sell)\s+\d", re.IGNORECASE)

Finding = dict[str, Any]


def _finding(check: str, status: str, message: str, evidence: Any = None) -> Finding:
    return {"check": check, "status": status, "message": message, "evidence": evidence if evidence is not None else []}


def _mapping(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _records(value: Any) -> list[dict]:
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _keys(row: dict) -> set[str]:
    return {str(value).upper() for value in (row.get("issuer_id"), row.get("ticker")) if value}


def _walk(value: Any, path: str = "$", parent: dict | None = None) -> Iterator[tuple[str, str, Any, dict | None]]:
    """Yield ``(path, key, value, parent)`` for every leaf in a nested report."""
    if isinstance(value, dict):
        for key, item in value.items():
            if str(key).lower().startswith("_private"):
                continue
            child = f"{path}.{key}"
            if isinstance(item, (dict, list)):
                yield from _walk(item, child, value)
            else:
                yield child, str(key), item, value
    elif isinstance(value, list):
        for index, item in enumerate(value):
            if isinstance(item, (dict, list)):
                yield from _walk(item, f"{path}[{index}]", parent)
            else:
                yield f"{path}[{index}]", "", item, parent


def _narrative(value: Any) -> Iterator[tuple[str, str, dict | None]]:
    for path, key, item, parent in _walk(value):
        if isinstance(item, str) and key not in NON_NARRATIVE_KEYS:
            yield path, item, parent


def _weight(row: dict, key: str = "weight") -> float | None:
    value = round_or_none(row.get(key), 12)
    if value is not None:
        return value
    points = round_or_none(row.get(f"{key}_pct"), 12)
    return None if points is None else points / 100.0


def _sum_values(value: Any) -> float | None:
    raw = value.values() if isinstance(value, dict) else (item.get("value") for item in _records(value))
    numbers = [round_or_none(item, 12) for item in raw]
    if any(number is None for number in numbers):
        return None
    return float(sum(numbers))


# --------------------------------------------------------------------------- checks


def check_withheld_valuation(report: dict) -> list[Finding]:
    """Withheld/diagnostic valuations must never be an authoritative opportunity or allocation basis."""
    withheld = {key for row in _records(report.get("valuation_attribution")) if is_withheld_valuation(row, status_keys=("status", "valuation_status", "publication_status")) for key in _keys(row)}
    violations = []

    def claims(row: dict) -> bool:
        basis = str(first_present(row, "allocation_basis", "basis") or "").lower()
        eligibility = _mapping(row.get("eligibility"))
        return (
            row.get("authoritative") is True
            or row.get("allocation_basis") is True
            or basis in ("valuation", "authoritative", "authoritative_valuation")
            or eligibility.get("allocation_eligible") is True
        )

    for row in _records(report.get("opportunities")):
        gated = is_withheld_valuation(row) or bool(_keys(row) & withheld)
        if gated and (claims(row) or str(row.get("valuation_status") or "").lower() == "authoritative"):
            violations.append({"section": "opportunities", "issuer": sorted(_keys(row)), "valuation_status": row.get("valuation_status")})
    decisions = _mapping(report.get("decisions"))
    actionable = _records(decisions.get("actionable")) + [row for row in _records(decisions.get("items")) if str(row.get("classification") or "").lower() == "actionable"]
    for row in actionable:
        if (_keys(row) & withheld or is_withheld_valuation(row)) and claims(row):
            violations.append({"section": "decisions.actionable", "issuer": sorted(_keys(row)), "basis": first_present(row, "allocation_basis", "basis")})
    if violations:
        return [_finding("withheld_valuation_not_authoritative", FAIL, "Diagnostic/withheld valuation presented as an authoritative opportunity or allocation basis.", violations)]
    return [_finding("withheld_valuation_not_authoritative", PASS, f"{len(withheld)} withheld valuation(s) kept diagnostic-only.", sorted(withheld))]


def _stale_inputs(report: dict, *, prices_only: bool = False) -> tuple[list[str], list[dict]]:
    """Return stale input names and explicit stale-but-live contradictions."""
    freshness = _mapping(report.get("data_freshness"))
    prices = _mapping(freshness.get("prices"))
    stale: list[str] = []
    contradictions: list[dict] = []
    for name, row in [("prices", prices), *((str(first_present(item, "component", "name") or "item"), item) for item in _records(freshness.get("items")))]:
        status = str(row.get("status") or "").lower()
        is_price = name == "prices" or any(marker in f"{name} {row.get('category') or ''}".lower() for marker in PRICE_INPUT_MARKERS)
        if prices_only and not is_price:
            continue
        if status in STALE_STATUSES or row.get("is_live") is False:
            stale.append(name)
            if row.get("is_live") is True or (status in STALE_STATUSES and _LIVE_RE.search(str(row.get("label") or row.get("basis") or ""))):
                contradictions.append({"input": name, "status": status, "is_live": row.get("is_live"), "label": row.get("label")})
    return stale, contradictions


def check_stale_not_live(report: dict) -> list[Finding]:
    """Stale/closing prices and data must never be described as live or real-time."""
    stale, contradictions = _stale_inputs(report, prices_only=True)
    market_state = str(first_present(_mapping(report.get("session")), "market_state", "us_market_state") or "").lower()
    if not stale and market_state not in CLOSED_MARKET_STATES:
        return [_finding("stale_not_described_live", PASS, "No stale market inputs and market not closed.")]
    claims = [{"path": path, "text": text[:160]} for path, text, _parent in _narrative(report) if _LIVE_RE.search(text) and not _is_indicator_label_path(path)]
    rendered = render_executive_text(report)
    claims.extend({"path": "render.executive_text", "text": line.strip()[:160]} for line in rendered.splitlines() if _LIVE_RE.search(line))
    if contradictions or claims:
        return [
            _finding(
                "stale_not_described_live",
                FAIL,
                "Stale or closed-market data is described as live.",
                {"stale_inputs": stale, "market_state": market_state, "contradictions": contradictions, "claims": claims},
            )
        ]
    return [_finding("stale_not_described_live", PASS, f"Stale inputs ({', '.join(stale) or 'closed market'}) are not described as live.", stale)]


def _is_indicator_label_path(path: str) -> bool:
    """Indicator names (e.g. the Sahm real-time indicator) are not market-price liveness claims."""
    lowered = str(path or "").lower()
    if ".environment." not in lowered:
        return False
    if ".indicators[" not in lowered and "indicator_band" not in lowered:
        return False
    tail = lowered.rsplit(".", 1)[-1]
    return tail in {"label", "name", "description", "title", "indicator_id", "basis"}


def check_probabilities(report: dict) -> list[Finding]:
    """No invented recession/crash probabilities: numeric claims need an allowed documented basis."""
    violations = []
    for path, key, value, parent in _walk(report):
        parent = parent or {}
        basis_ok = str(parent.get("probability_basis") or "").lower() in ALLOWED_PROBABILITY_BASES and bool(first_present(parent, "probability_source", "source", "source_id"))
        numeric = not isinstance(value, bool) and round_or_none(value) is not None
        if numeric and "probabilit" in path.lower() and not any(marker in key.lower() for marker in ("basis", "source")) and not basis_ok:
            violations.append({"path": path, "value": value, "probability_basis": parent.get("probability_basis")})
        elif isinstance(value, str) and key not in NON_NARRATIVE_KEYS and not basis_ok and _PROBABILITY_TOPIC_RE.search(value) and _PROBABILITY_CLAIM_RE.search(value):
            violations.append({"path": path, "text": value[:160]})
    if violations:
        return [_finding("no_invented_probabilities", FAIL, "Probability claims without an allowed documented basis (published source, market-implied, documented model).", violations)]
    return [_finding("no_invented_probabilities", PASS, "No unsupported probability claims.")]


def check_duplicate_events(report: dict) -> list[Finding]:
    """One underlying event must be grouped once and its financial impact never counted twice."""
    developments = _records(report.get("developments"))
    duplicate_ids = sorted(key for key, count in Counter(row.get("development_id") for row in developments if row.get("development_id")).items() if count > 1)
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for row in developments:
        if row.get("dedup_group"):
            groups[("dedup_group", row["dedup_group"])].append(row)
        elif row.get("event_id"):
            groups[("event_id", row["event_id"], row.get("issuer_id") or row.get("ticker"))].append(row)
    findings = []
    double_counted, ungrouped = [], []
    for key, rows in groups.items():
        if len(rows) < 2:
            continue
        quantified = [row.get("development_id") for row in rows if any(round_or_none(value) is not None for value in _mapping(row.get("portfolio_exposure")).values())]
        target = double_counted if len(quantified) > 1 else ungrouped
        target.append({"group": list(key), "development_ids": [row.get("development_id") for row in rows]})
    if duplicate_ids or double_counted:
        findings.append(
            _finding("duplicate_events_not_double_counted", FAIL, "The same event/development is counted more than once.", {"duplicate_ids": duplicate_ids, "double_counted": double_counted})
        )
    elif ungrouped:
        findings.append(_finding("duplicate_events_not_double_counted", WARN, "One underlying event appears as several developments without grouping.", ungrouped))
    else:
        findings.append(_finding("duplicate_events_not_double_counted", PASS, f"{len(developments)} development(s) with unique identities and grouped events."))
    return findings


def _tokens(row: dict) -> str:
    materiality = _mapping(row.get("materiality"))
    parts = [row.get("category"), row.get("subcategory"), *(materiality.get(key) for key in ("reasons", "rules", "flags", "tags"))]
    return " ".join(str(part) for part in parts if part).lower()


def _concentration_threshold(report: dict) -> float:
    concentration = _mapping(_mapping(report.get("portfolio")).get("concentration"))
    return round_or_none(first_present(concentration, "threshold", "single_name_threshold")) or DEFAULT_CONCENTRATION_WEIGHT


def check_priority_consistency(report: dict) -> list[Finding]:
    """Attention ranking must follow economic significance, not quantifiability or noise."""
    developments = _records(report.get("developments"))
    threshold = _concentration_threshold(report)
    findings = []
    ranks = [priority_rank(row.get("priority")) for row in developments]
    if ranks != sorted(ranks):
        findings.append(_finding("priority_ordering", FAIL, "Developments are not ordered by attention level.", [row.get("priority") for row in developments]))
    else:
        findings.append(_finding("priority_ordering", PASS, "Developments ordered by attention level."))

    def impairs_concentrated(row: dict) -> bool:
        exposure = _mapping(row.get("portfolio_exposure"))
        concentrated = exposure.get("concentrated") is True or (_weight(exposure) or 0.0) >= threshold
        return concentrated and ("impairment" in _tokens(row) or _mapping(row.get("materiality")).get("permanent_impairment") is True)

    def ordinary_price(row: dict) -> bool:
        return str(row.get("category") or "").lower() in ORDINARY_PRICE_CATEGORIES or str(row.get("subcategory") or "").lower() in ORDINARY_PRICE_CATEGORIES

    inversions = [
        {"impairment": imp.get("development_id"), "impairment_priority": imp.get("priority"), "price_move": move.get("development_id"), "price_priority": move.get("priority")}
        for i, imp in enumerate(developments)
        if impairs_concentrated(imp)
        for j, move in enumerate(developments)
        if ordinary_price(move) and not impairs_concentrated(move) and (priority_rank(imp.get("priority")), i) > (priority_rank(move.get("priority")), j)
    ]
    regulatory = [
        {"development_id": row.get("development_id"), "evidence_basis": row.get("evidence_basis"), "materiality": row.get("materiality")}
        for row in developments
        if "regulat" in _tokens(row)
        and row.get("priority") == "informational"
        and (_mapping(row.get("materiality")).get("material") is True or _mapping(row.get("materiality")).get("level") in MATERIAL_PRIORITIES)
    ]
    if inversions:
        findings.append(_finding("impairment_above_price_noise", FAIL, "Permanent impairment of a concentrated holding ranked below an ordinary price fluctuation.", inversions))
    else:
        findings.append(_finding("impairment_above_price_noise", PASS, "No impairment/price-noise priority inversion."))
    if regulatory:
        findings.append(_finding("material_unquantified_not_informational", FAIL, "Material regulatory risk downgraded to informational (lack of quantification is not immateriality).", regulatory))
    else:
        findings.append(_finding("material_unquantified_not_informational", PASS, "Material regulatory risks keep a material attention level."))
    return findings


def _research_inadequate(report: dict) -> bool:
    decisions = _mapping(report.get("decisions"))
    markers = [
        decisions.get("research_adequacy"),
        decisions.get("research_status"),
        report.get("research_confidence"),
        _mapping(report.get("assessment")).get("research_confidence"),
        _mapping(report.get("data_freshness")).get("research_confidence"),
    ]
    levels = {str(first_present(_mapping(m), "level", "status") or "").lower() if isinstance(m, dict) else str(m or "").lower() for m in markers}
    return decisions.get("research_sufficient") is False or bool(levels & INADEQUATE_RESEARCH_MARKERS)


def check_decision_states(report: dict) -> list[Finding]:
    """Insufficient research is never a proven-optimal "do nothing"; states use the shared vocabulary; no trades."""
    decisions = _mapping(report.get("decisions"))
    if not decisions:
        return [_finding("decision_states_honest", WARN, "Decision section unavailable.")]
    rows = [decisions, *(row for name in ("actionable", "conditional", "withheld", "items", "alternatives") for row in _records(decisions.get(name)))]
    states = [str(first_present(row, "state", "overall_state", "decision") or "") for row in rows]
    unknown = sorted({state for state in states if state and state not in DECISION_STATES})
    texts = [text for _path, text, _parent in _narrative(decisions)]
    inadequate = _research_inadequate(report)
    findings = []
    if inadequate and (set(states) & NO_CHANGE_STATES or any(_OPTIMAL_RE.search(text) for text in texts)):
        findings.append(
            _finding(
                "decision_states_honest",
                FAIL,
                "Inadequate research presented as a justified/optimal no-change decision; use inadequate_research.",
                {"states": states, "optimal_claims": [t for t in texts if _OPTIMAL_RE.search(t)]},
            )
        )
    trades = [text for text in texts if _TRADE_RE.search(text)] + [key for key in ("orders", "trades") if decisions.get(key)]
    if trades:
        findings.append(_finding("decision_no_trades", FAIL, "Decision support contains trade instructions.", trades))
    if unknown:
        findings.append(_finding("decision_state_vocabulary", WARN, "Decision states outside the shared vocabulary.", unknown))
    return findings or [_finding("decision_states_honest", PASS, "Decision states distinguish justified, withheld and inadequate-research outcomes.")]


def _in_private_context_path(path: tuple[str, ...]) -> bool:
    """Local mirror of the renderer's private-context token check (independent detector)."""
    text = ".".join(path).lower()
    return any(token in text for token in ("portfolio", "exposure", "concentration", "holding", "reconciliation", "risk", "quality"))


def _private_values(report: dict) -> list[Any]:
    values: list[Any] = []

    def visit(value: Any, private: bool, key: str, path: tuple[str, ...]) -> None:
        if isinstance(value, dict):
            for child, item in value.items():
                if str(child).lower().startswith("_private"):
                    continue
                child_key = str(child)
                child_private = private or is_private_key(child) or is_context_private_key(path, child)
                visit(item, child_private, child_key.lower(), (*path, child_key))
        elif isinstance(value, list):
            for item in value:
                visit(item, private, key, path)
        elif not private or isinstance(value, bool):
            return
        elif isinstance(value, str):
            if len(value) >= 4 and ("account" in key or "iban" in key):
                values.append(value)
        elif (
            (number := round_or_none(value, 6)) is not None
            and abs(number) > 0
            and not any(marker in key for marker in PUBLIC_NUMERIC_MARKERS)
            and not (_in_private_context_path(path) and is_public_context_numeric_key(key))
        ):
            values.append(number)

    visit(report, False, "", ())
    return values


def _representations(value: Any) -> set[str]:
    if isinstance(value, str):
        return {value}
    forms = {f"{value:,.2f}", f"{value:.2f}", repr(value)}
    if abs(value) >= 1000 and float(value).is_integer():
        forms |= {f"{value:,.0f}", f"{value:.0f}"}
    return forms


def _public_evidence_numbers(report: dict) -> set[float]:
    """Numbers that appear as public company/market evidence (not portfolio amounts)."""
    numbers: set[float] = set()
    for section in ("environment", "developments", "opportunities", "theses", "valuation_attribution", "research_priorities", "upcoming_events", "baseline_observations"):
        for _path, _key, value, _parent in _walk(report.get(section)):
            number = round_or_none(value, 6)
            if number is not None:
                numbers.add(number)
    return numbers


def check_privacy(report: dict) -> list[Finding]:
    """Public renderings and the public JSON must contain no private amounts, quantities or identifiers."""
    public = public_report(report)
    leaked_keys = [path for path, key, _value, _parent in _walk(public) if key and is_private_key(key)]
    renders = {"executive_text": render_executive_text(report), "executive_markdown": render_executive_markdown(report), "public_json": render_report_json(report, public=True)}
    public_evidence = _public_evidence_numbers(report)
    forms: set[str] = set()
    for value in _private_values(report):
        numeric = round_or_none(value, 6)
        if numeric is not None and numeric in public_evidence:
            # The same value is legitimately reported as public company/market evidence
            # (e.g. a company's revenue equal in magnitude to a small portfolio balance).
            continue
        forms.update(_representations(value))
    leaks = []
    if forms:
        alternation = "|".join(re.escape(form) for form in sorted(forms, key=len, reverse=True))
        pattern = re.compile(rf"(?<![\w.,])(?:{alternation})(?![\w])")
        for name, text in renders.items():
            leaks.extend({"output": name, "value": match} for match in sorted(set(pattern.findall(text))))
    free_text_leaks = []
    for path, key, item, _parent in _walk(report):
        if not isinstance(item, str) or not item:
            continue
        lowered_key = str(key or "").lower()
        if lowered_key.endswith("_id") or is_private_key(lowered_key) or ".portfolio.account" in path.lower():
            continue
        if any(pattern.search(item) for pattern in PUBLIC_SENSITIVE_TEXT_PATTERNS):
            free_text_leaks.append({"path": path, "key": key})
    if leaked_keys or leaks or free_text_leaks:
        return [_finding("public_output_private_free", FAIL, "Private amounts or identifiers appear in public output.", {"keys": leaked_keys, "values": leaks, "free_text": free_text_leaks})]
    return [_finding("public_output_private_free", PASS, "Public outputs contain weights and conclusions only.")]


def _check_counts(report: dict) -> Finding:
    developments = _records(report.get("developments"))
    material = sum(1 for row in developments if row.get("priority") in MATERIAL_PRIORITIES)
    summary = _mapping(report.get("summary"))
    metrics = _mapping(report.get("metrics"))
    mismatches = []
    if summary.get("development_count") is not None and summary["development_count"] != len(developments):
        mismatches.append({"field": "summary.development_count", "reported": summary["development_count"], "actual": len(developments)})
    for level, count in _mapping(summary.get("counts_by_priority")).items():
        actual = sum(1 for row in developments if row.get("priority") == level)
        if count != actual:
            mismatches.append({"field": f"summary.counts_by_priority.{level}", "reported": count, "actual": actual})
    reported = first_present(metrics, "material_changes_detected", "material_changes")
    if reported is not None and reported not in (material, len(developments)):
        mismatches.append({"field": "metrics.material_changes", "reported": reported, "material": material, "total": len(developments)})
    if mismatches:
        return _finding("summary_counts_match", FAIL, "Reported counts do not match the developments list.", mismatches)
    return _finding("summary_counts_match", PASS, f"Counts consistent ({len(developments)} developments, {material} material).")


def _check_weights(report: dict) -> Finding:
    portfolio = _mapping(report.get("portfolio"))
    positions = _records(portfolio.get("positions"))
    weights = [_weight(row) for row in positions]
    if not positions or any(weight is None for weight in weights):
        return _finding("portfolio_weights_sum", PASS, "No complete position weight list to reconcile.")
    total = sum(weights) + (_weight(portfolio, "cash_weight") or 0.0)
    if total > 1 + WEIGHT_TOLERANCE:
        return _finding("portfolio_weights_sum", FAIL, f"Portfolio weights sum to {total:.4f} (> 1).", {"sum": total})
    if total < 1 - WEIGHT_TOLERANCE:
        return _finding("portfolio_weights_sum", WARN, f"Portfolio weights sum to {total:.4f} (< 1); positions may be incomplete.", {"sum": total})
    return _finding("portfolio_weights_sum", PASS, f"Portfolio weights sum to {total:.4f}.")


def _check_valuation_gaps(report: dict) -> Finding:
    mismatches = []
    for section in ("valuation_attribution", "opportunities"):
        for row in _records(report.get(section)):
            price = round_or_none(first_present(row, "price", "market_price"), 12)
            value = round_or_none(first_present(row, "intrinsic_value", "value_per_share", "fair_value"), 12)
            gap = _weight(row, "valuation_gap")
            if price and value is not None and gap is not None:
                expected = value / price - 1.0
                if abs(expected - gap) > GAP_TOLERANCE or (expected * gap < 0):
                    mismatches.append({"section": section, "issuer": sorted(_keys(row)), "reported_gap": gap, "recomputed_gap": round(expected, 6)})
    if mismatches:
        return _finding("valuation_gap_consistent", FAIL, "Valuation gap inconsistent with price and intrinsic value.", mismatches)
    return _finding("valuation_gap_consistent", PASS, "Valuation gaps consistent with price and intrinsic value.")


def _check_attribution(report: dict) -> Finding:
    mismatches = []
    for row in _records(report.get("valuation_attribution")):
        total = round_or_none(first_present(row, "total", "price_change"), 12)
        components = _sum_values(row.get("components")) if row.get("components") else None
        if total is None or components is None:
            continue
        interactions = _sum_values(row.get("interactions")) if row.get("interactions") else 0.0
        residual = round_or_none(row.get("residual"), 12) or 0.0
        recomputed = components + (interactions or 0.0) + residual
        if abs(recomputed - total) > max(1e-4, 1e-3 * abs(total)):
            mismatches.append({"issuer": sorted(_keys(row)), "total": total, "components_plus_residual": round(recomputed, 8)})
    if mismatches:
        return _finding("attribution_reconciles", FAIL, "Attribution components + interactions + residual do not reconcile to the total.", mismatches)
    return _finding("attribution_reconciles", PASS, "Attribution reconciles to totals.")


def _check_risk_contributions(report: dict) -> Finding:
    contributions = _records(_mapping(report.get("risk")).get("contributions"))
    values = [_weight(row, "contribution") for row in contributions]
    if not contributions or any(value is None for value in values):
        return _finding("risk_contributions_sum", PASS, "No complete risk-contribution list to reconcile.")
    total = sum(values)
    if abs(total - 1.0) > 2 * WEIGHT_TOLERANCE:
        return _finding("risk_contributions_sum", FAIL, f"Risk contributions sum to {total:.4f}, not 1.", {"sum": total})
    return _finding("risk_contributions_sum", PASS, f"Risk contributions sum to {total:.4f}.")


def _check_affected_issuers(report: dict) -> Finding:
    portfolio = _mapping(report.get("portfolio"))
    holdings = {key for row in _records(portfolio.get("positions")) + _records(_mapping(portfolio.get("exposures")).get("top_holdings")) for key in _keys(row)}
    if not holdings:
        return _finding("affected_issuers_consistent", PASS, "No holdings list to cross-check affected issuers.")
    unknown = []
    for row in _records(report.get("developments")):
        exposure = _mapping(row.get("portfolio_exposure"))
        affected = {str(item).upper() for item in exposure.get("affected_issuers") or []}
        if exposure.get("held") is True or (_weight(exposure) or 0.0) > 0:
            affected |= _keys(row)
        if affected and not affected & holdings:
            unknown.append({"development_id": row.get("development_id"), "affected": sorted(affected)})
    if unknown:
        return _finding("affected_issuers_consistent", WARN, "Developments claim portfolio exposure for issuers not in the holdings.", unknown)
    return _finding("affected_issuers_consistent", PASS, "Affected issuers consistent with holdings.")


def check_internal_consistency(report: dict) -> list[Finding]:
    """Counts, weights, valuation gaps, attribution, risk contributions and affected issuers agree."""
    return [_check_counts(report), _check_weights(report), _check_valuation_gaps(report), _check_attribution(report), _check_risk_contributions(report), _check_affected_issuers(report)]


def check_baseline(report: dict) -> list[Finding]:
    """A first briefing must not announce historical conditions as new material developments."""
    baseline = _mapping(report.get("baseline"))
    cutoff = parse_datetime(baseline.get("comparison_cutoff"))
    developments = _records(report.get("developments"))

    def before_cutoff(row: dict) -> bool:
        available = parse_datetime(first_present(row, "available_at", "published_at"))
        return bool(cutoff and available and available < cutoff)

    if baseline.get("is_baseline"):
        false_new = [
            {"development_id": row.get("development_id"), "status": row.get("status"), "available_at": row.get("available_at")}
            for row in developments
            if row.get("status") in NEW_STATUSES and (_mapping(row.get("payload")).get("baseline_condition") is True or before_cutoff(row))
        ]
        if false_new:
            return [_finding("baseline_not_false_new", FAIL, "First briefing presents historical conditions as new developments.", false_new)]
        return [_finding("baseline_not_false_new", PASS, "Baseline briefing does not relabel history as new.")]
    stale_new = [row.get("development_id") for row in developments if row.get("status") == "newly_published" and before_cutoff(row)]
    if stale_new:
        return [_finding("baseline_not_false_new", FAIL, "Publications older than the comparison cutoff labelled newly published.", stale_new)]
    if not baseline.get("previous_briefing_id") and not cutoff:
        return [_finding("baseline_not_false_new", WARN, "Not a baseline briefing, but no comparison identity/cutoff is recorded.")]
    return [_finding("baseline_not_false_new", PASS, "New-development labels respect the comparison cutoff.")]


def check_quiet_day(report: dict) -> list[Finding]:
    """A quiet day must not manufacture developments or evidence-free opportunities."""
    developments = _records(report.get("developments"))
    quiet = report.get("quiet_day") is True or _mapping(report.get("summary")).get("quiet_day") is True
    material = [row.get("development_id") for row in developments if row.get("priority") in MATERIAL_PRIORITIES]
    manufactured = [row.get("development_id") for row in developments if row.get("status") == "unchanged" and row.get("priority") in MATERIAL_PRIORITIES]
    evidence_free = [sorted(_keys(row)) for row in _records(report.get("opportunities")) if not first_present(row, "evidence", "evidence_summary")]
    problems = {}
    if quiet and material:
        problems["quiet_day_with_material_developments"] = material
    if manufactured:
        problems["unchanged_presented_as_material"] = manufactured
    if evidence_free:
        problems["opportunities_without_evidence"] = evidence_free
    if problems:
        return [_finding("no_manufactured_content", FAIL, "Developments or opportunities manufactured without a material change or evidence.", problems)]
    return [_finding("no_manufactured_content", PASS, "No manufactured developments or evidence-free opportunities.")]


def check_market_timestamps(report: dict) -> list[Finding]:
    """Market prices must carry honest timestamps (present, not in the future, not fresh-labelled when old)."""
    generated = parse_datetime(report.get("generated_at_utc"))
    freshness = _mapping(report.get("data_freshness"))
    prices = _mapping(freshness.get("prices"))
    price_rows = [("data_freshness.prices", prices)] if prices else []
    price_rows += [(f"valuation_attribution.{'/'.join(sorted(_keys(row)))}", row) for row in _records(report.get("valuation_attribution")) if first_present(row, "price", "market_price") is not None]
    if not price_rows:
        return [_finding("market_timestamps_honest", WARN, "No market price timestamps recorded.")]
    missing, future = [], []
    for name, row in price_rows:
        stamp = first_present(row, "as_of", "price_as_of", "price_date", "observed_at")
        parsed = parse_datetime(stamp)
        if parsed is None:
            missing.append(name)
        elif generated and parsed > generated + timedelta(minutes=5):
            future.append({"input": name, "as_of": stamp, "generated_at_utc": report.get("generated_at_utc")})
    if future:
        return [_finding("market_timestamps_honest", FAIL, "Market price timestamp later than report generation.", future)]
    if missing:
        return [_finding("market_timestamps_honest", WARN, "Market prices without timestamps.", missing)]
    return [_finding("market_timestamps_honest", PASS, f"{len(price_rows)} market price input(s) carry timestamps.")]


QUALITY_CHECKS: tuple[Callable[[dict], list[Finding]], ...] = (
    check_withheld_valuation,
    check_stale_not_live,
    check_probabilities,
    check_duplicate_events,
    check_priority_consistency,
    check_decision_states,
    check_privacy,
    check_internal_consistency,
    check_baseline,
    check_quiet_day,
    check_market_timestamps,
)


def quality_checks(report: dict) -> list[Finding]:
    """Run every deterministic quality check and return the findings in a stable order."""
    # A previously attached ``quality`` block is output of these checks, not briefing content.
    report = {key: value for key, value in report.items() if key != "quality"} if isinstance(report, dict) else {}
    return [finding for check in QUALITY_CHECKS for finding in check(report)]


def quality_summary(report: dict) -> dict:
    """Summarize findings by status with an overall ``pass``/``warn``/``fail`` verdict."""
    findings = quality_checks(report)
    counts = Counter(finding["status"] for finding in findings)
    overall = FAIL if counts[FAIL] else WARN if counts[WARN] else PASS
    return {
        "overall": overall,
        "counts": {status: counts.get(status, 0) for status in (PASS, WARN, FAIL)},
        "failed_checks": [finding["check"] for finding in findings if finding["status"] == FAIL],
        "warned_checks": [finding["check"] for finding in findings if finding["status"] == WARN],
        "findings": findings,
    }


def assert_quality(report: dict, *, allow_warnings: bool = True) -> dict:
    """Return the quality summary, raising ``ValueError`` on failures (or warnings when disallowed)."""
    summary = quality_summary(report)
    blocking = summary["failed_checks"] + ([] if allow_warnings else summary["warned_checks"])
    if blocking:
        raise ValueError(f"briefing quality checks failed: {', '.join(blocking)}")
    return summary


# --------------------------------------------------------------------------- usability review


def _item(question: str, status: str, reasons: list[str]) -> dict:
    return {"question": question, "status": status, "reasons": reasons}


def usability_review(report: dict) -> dict:
    """Deterministic acceptance checklist for the executive briefing (Experiment F questions).

    Uses observable proxies only (no AI): word count and development count for two-minute
    comprehension, presence of financial significance, surfacing of critical/high items,
    opportunity evidence, freshness labelling, prioritization, consistency with calculations,
    clarity of next investigations and incremental value versus the previous state.
    """
    report = report if isinstance(report, dict) else {}
    text = render_executive_text(report)
    words = len(text.split())
    developments = _records(report.get("developments"))
    material = sorted((row for row in developments if row.get("priority") in MATERIAL_PRIORITIES), key=lambda row: priority_rank(row.get("priority")))
    shown = material[:MAX_ATTENTION_ITEMS]
    items = []

    status = PASS if words <= TWO_MINUTE_WORDS else WARN if words <= OVERWHELM_WORDS else FAIL
    items.append(_item("Readable in about two minutes?", status, [f"{words} words (target ≤ {TWO_MINUTE_WORDS})", f"{len(shown)} developments shown (cap {MAX_ATTENTION_ITEMS})"]))

    meaningful = [row for row in shown if first_present(row, "financial_significance", "thesis_implication")]
    ratio = len(meaningful) / len(shown) if shown else 1.0
    items.append(
        _item(
            "Are shown developments financially meaningful?",
            PASS if ratio >= 0.8 else WARN if ratio >= 0.5 else FAIL,
            [f"{len(meaningful)}/{len(shown)} state financial significance or thesis implication"],
        )
    )

    urgent = [row for row in material if row.get("priority") in ("critical", "high")]
    missed = [str(row.get("title")) for row in urgent if str(row.get("title") or "")[:20] not in text]
    items.append(_item("Are important risks surfaced?", FAIL if missed else PASS, [f"missing from executive view: {missed}"] if missed else [f"{len(urgent)} critical/high item(s) surfaced"]))

    opportunities = _records(report.get("opportunities"))
    unevidenced = [sorted(_keys(row)) for row in opportunities if not first_present(row, "evidence", "evidence_summary")]
    items.append(
        _item(
            "Are opportunities evidence-backed?", FAIL if unevidenced else PASS, [f"without evidence: {unevidenced}"] if unevidenced else [f"{len(opportunities)} opportunity(ies), all with evidence"]
        )
    )

    stale, _ = _stale_inputs(report)
    stale_prices, _ = _stale_inputs(report, prices_only=True)
    lowered = text.lower()
    honest = ("not live" in lowered or not stale_prices) and ("stale" in lowered or not [name for name in stale if name not in stale_prices])
    items.append(
        _item(
            "Is freshness/staleness distinguished?",
            PASS if honest and report.get("data_freshness") else WARN,
            [f"stale inputs: {stale or 'none'}", "freshness section present" if report.get("data_freshness") else "freshness summary unavailable"],
        )
    )

    overwhelm = len(developments) > MAX_ATTENTION_ITEMS and len(shown) == MAX_ATTENTION_ITEMS
    ranks = [priority_rank(row.get("priority")) for row in developments]
    items.append(
        _item(
            "Is information prioritized rather than overwhelming?",
            PASS if ranks == sorted(ranks) else WARN,
            [f"{len(developments)} recorded, {len(shown)} shown" + ("; remainder filtered" if overwhelm else "")],
        )
    )

    quality = quality_summary(report)
    items.append(
        _item(
            "Is the briefing consistent with underlying calculations?",
            {FAIL: FAIL, WARN: WARN}.get(quality["overall"], PASS),
            quality["failed_checks"] + quality["warned_checks"] or ["all quality checks pass"],
        )
    )

    priorities = [row for row in _records(report.get("research_priorities")) if first_present(row, "question", "investigation")]
    items.append(_item("Are next investigations clear?", PASS if priorities or "research_priorities" in report else WARN, [f"{len(priorities)} bounded investigation(s)"]))

    baseline = _mapping(report.get("baseline"))
    changed = [row for row in developments if row.get("status") not in ("unchanged", "persistent")]
    if baseline.get("is_baseline"):
        items.append(_item("Does it add value versus the previous state?", PASS, ["first briefing: baseline established"]))
    else:
        known = bool(baseline.get("previous_briefing_id") or baseline.get("comparison_cutoff"))
        items.append(
            _item("Does it add value versus the previous state?", PASS if known else WARN, [f"{len(changed)} changed item(s) since previous briefing" if known else "no previous-state metadata"])
        )

    counts = Counter(item["status"] for item in items)
    return {
        "status": FAIL if counts[FAIL] else WARN if counts[WARN] else PASS,
        "score": round(counts[PASS] / len(items), 4),
        "word_count": words,
        "developments_shown": len(shown),
        "developments_total": len(developments),
        "checks": items,
    }


__all__ = [
    "QUALITY_CHECKS",
    "assert_quality",
    "check_baseline",
    "check_decision_states",
    "check_duplicate_events",
    "check_internal_consistency",
    "check_market_timestamps",
    "check_priority_consistency",
    "check_privacy",
    "check_probabilities",
    "check_quiet_day",
    "check_stale_not_live",
    "check_withheld_valuation",
    "quality_checks",
    "quality_summary",
    "usability_review",
]
