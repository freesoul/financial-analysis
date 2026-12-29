# pylint: disable=too-many-lines
"""Presentation layer for the Milestone 7.6 daily briefing.

Two reading levels are produced from the single orchestrator report object
(see :mod:`invest.briefing.contracts`):

* an **executive** briefing (terminal text or Markdown) readable in about two minutes:
  a short assessment, at most :data:`MAX_ATTENTION_ITEMS` material developments, portfolio
  implications, evidence-backed opportunities, risks, upcoming events, research priorities,
  an explicit decision assessment and an honest freshness/limitations footer;
* a **detailed** Markdown report with every section expanded (collapsible ``<details>``
  blocks per development/opportunity) for local review.

Privacy: public-facing renderings are produced from :func:`public_report`, which removes
absolute portfolio amounts, quantities, balances, account identifiers, tax lots and cost
basis while keeping weights, issuers, evidence, calculations and conclusions. Private
amounts appear only when ``include_private=True`` (local, private use).

Rendering never invents values: missing sections are shown as explicit ``unavailable``
and stale market data is labelled as such, never as live.
"""

from __future__ import annotations

import json
import textwrap
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from invest.briefing.contracts import as_dict, canonical_json, date_text, first_present, record_rows, round_or_none, sort_developments
from invest.briefing.privacy import redact_identifiers
from invest.formatting import format_number, format_percent_points, format_ratio_percent
from invest.markdown import markdown_table
from invest.valuation.workbook import write_xlsx

MAX_ATTENTION_ITEMS = 10
MATERIAL_PRIORITIES = ("critical", "high", "medium")
UNAVAILABLE = "unavailable"
TEXT_WIDTH = 100

# Market-data states that are never live quotes.
STALE_STATUSES = frozenset({"stale", "closing", "close", "previous_close", "end_of_day", "delayed", "unavailable", "expired", "outdated"})
# Valuation publication states that are diagnostic only (never an allocation basis).
WITHHELD_VALUATION_STATUSES = frozenset({"withheld", "diagnostic", "diagnostic_only", "refused", "unavailable", "insufficient_evidence", "not_authoritative", "incompatible", "conditional_only"})
RISK_CHANGE_STATUSES = frozenset({"new", "newly_observed", "newly_published", "newly_verified", "deteriorated", "deteriorating", "revised", "escalated"})
DECISION_GROUPS = ("actionable", "conditional", "withheld")

# Keys whose values are private portfolio/broker information (matched case-insensitively).
PRIVATE_KEYS = frozenset(
    {
        "account",
        "account_id",
        "account_ids",
        "account_name",
        "account_number",
        "accounts",
        "broker_account",
        "broker_account_id",
        "broker_account_ids",
        "iban",
        "quantity",
        "quantities",
        "shares_held",
        "units_held",
        "position_quantity",
        "market_value",
        "position_value",
        "nav",
        "total_value",
        "portfolio_value",
        "net_liquidation",
        "net_liquidation_value",
        "cash",
        "cash_balance",
        "cash_balances",
        "available_cash",
        "balance",
        "balances",
        "broker_balance",
        "broker_balances",
        "buying_power",
        "tax_lot",
        "tax_lots",
        "lots",
        "cost_basis",
        "average_cost",
        "avg_cost",
        "book_cost",
        "unrealized_pnl",
        "realized_pnl",
        "restricted_or_locked_value",
        "restricted_value",
        "available_capital",
        "settled_cash",
        "reserved_cash",
        "unsettled_cash",
        "total_cash",
        "investable_nav",
        "accounting_nav",
        "conservative_nav",
        "real_accounting_nav",
        "position_id",
        "position_ids",
        "lot_id",
        "lot_ids",
    }
)
PRIVATE_VALUE_SUFFIXES = ("_value_base", "_exposure_base", "_nav_base", "_balance", "_capital", "_cash")
PUBLIC_NAV_RATIO_MARKERS = ("share_of_nav", "pct_of_nav", "weight_of_nav")
PRIVATE_CONTEXT_TOKENS = ("portfolio", "exposure", "concentration", "holding", "reconciliation", "risk", "quality")
PRIVATE_CONTEXT_KEYS = frozenset(
    {
        "value",
        "values",
        "amount",
        "amounts",
        "nav",
        "cash",
        "balance",
        "principal",
        "residual",
        "nav_change",
        "unexplained_residual",
        "contribution",
        "contributions",
        "withdrawal",
        "withdrawals",
        "deposit",
        "deposits",
        "trade",
        "trades",
        "trades_net",
        "dividend",
        "dividends",
        "fee",
        "fees",
        "proceeds",
        "quantity",
        "quantities",
        "shares",
        "units",
        "liquid_value",
        "broker_liquidity",
        "previous_value",
        "current_value",
        "settled_cash",
        "reserved_cash",
        "unsettled_cash",
        "total_cash",
    }
)
PRIVATE_CONTEXT_SUFFIXES = ("_value", "_amount", "_nav_base", "_cash", "_balance", "_base", "_capital", "_liquidity", "_principal", "_residual", "_proceeds", "_quantity")
PUBLIC_CONTEXT_NUMERIC_MARKERS = (
    "weight",
    "pct",
    "percent",
    "ratio",
    "share",
    "score",
    "count",
    "age",
    "days",
    "price",
    "upside",
    "gap",
    "year",
    "rank",
    "return",
    "yield",
    "beta",
    "volatility",
    "correlation",
    "impact",
    "duration",
    "maturity",
    "rate",
)
# EUR-denominated keys that describe run costs/budgets, not portfolio amounts.
PUBLIC_EUR_KEYS = frozenset({"cost_eur", "estimated_cost_eur", "actual_cost_eur", "ai_cost_eur", "budget_eur", "max_cost_eur", "budget_remaining_eur", "max_budget_eur"})


# --------------------------------------------------------------------------- privacy


def is_private_key(key: Any) -> bool:
    """Return whether a report key carries private portfolio/broker information.

    Private keys are :data:`PRIVATE_KEYS`, any ``_private*`` key, and any ``*_eur`` absolute
    amount except run-cost/budget keys in :data:`PUBLIC_EUR_KEYS`.
    """
    name = str(key).lower()
    if name in PRIVATE_KEYS or name.startswith("_private"):
        return True
    if name.endswith(PRIVATE_VALUE_SUFFIXES):
        return True
    if name.endswith("_nav") and not any(marker in name for marker in PUBLIC_NAV_RATIO_MARKERS):
        return True
    return name.endswith("_eur") and name not in PUBLIC_EUR_KEYS


def _in_private_context(path: tuple[str, ...]) -> bool:
    text = ".".join(path).lower()
    return any(token in text for token in PRIVATE_CONTEXT_TOKENS)


def is_context_private_key(path: tuple[str, ...], key: Any) -> bool:
    """Return whether a key represents a private amount/quantity inside a private context."""
    name = str(key).lower()
    if not _in_private_context(path):
        return False
    if any(marker in name for marker in PUBLIC_NAV_RATIO_MARKERS):
        return False
    if name in PRIVATE_CONTEXT_KEYS or name.endswith(PRIVATE_CONTEXT_SUFFIXES):
        return True
    return name.endswith("_nav")


def is_public_context_numeric_key(key: Any) -> bool:
    """Return whether a numeric leaf inside a private context is a public ratio/weight/price."""
    name = str(key or "").lower()
    if any(marker in name for marker in PUBLIC_NAV_RATIO_MARKERS):
        return True
    return any(marker in name for marker in PUBLIC_CONTEXT_NUMERIC_MARKERS)


def _strip_private(value: Any, path: tuple[str, ...] = ()) -> Any:
    if isinstance(value, dict):
        stripped: dict = {}
        private_context = _in_private_context(path)
        for key, item in value.items():
            if is_private_key(key) or is_context_private_key(path, key):
                continue
            if private_context and isinstance(item, (int, float)) and not isinstance(item, bool) and not is_public_context_numeric_key(key):
                continue
            stripped[key] = _strip_private(item, (*path, str(key)))
        return stripped
    if isinstance(value, (list, tuple)):
        return [_strip_private(item, path) for item in value]
    return value


def public_report(report: dict) -> dict:
    """Return a sanitized deep copy of ``report`` safe for public-facing output.

    Removes private amounts, balances, quantities, account identifiers, tax lots, cost basis
    and absolute EUR values (see :func:`is_private_key`) at every nesting level while keeping
    weights, percentages, issuers, evidence, calculations and conclusions. The input is never
    mutated; a ``privacy.public_sanitized`` marker is added to the copy.
    """
    sanitized = redact_identifiers(_strip_private(report if isinstance(report, dict) else {}))
    sanitized["privacy"] = {**_mapping(sanitized.get("privacy")), "public_sanitized": True}
    return sanitized


# --------------------------------------------------------------------------- coercion helpers


_mapping = as_dict
_records = record_rows


def _items(value: Any) -> list:
    if value is None or value == "":
        return []
    return list(value) if isinstance(value, (list, tuple)) else [value]


def _clean(value: Any) -> str:
    return " ".join(str(value).split())


def _text(value: Any, default: str = UNAVAILABLE) -> str:
    """Render any report value as compact human text; empty values become ``default``."""
    if value is None or value in ("", [], {}):
        return default
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, dict):
        head = first_present(value, "label", "level", "state", "status")
        body = first_present(value, "summary", "assessment", "reason", "message", "description", "title", "text")
        parts = [_clean(part) for part in (head, body) if part not in (None, "")]
        if parts:
            return " — ".join(parts)
        pairs = [f"{str(key).replace('_', ' ')}: {_text(item, '')}" for key, item in value.items() if _text(item, "")]
        return "; ".join(pairs) or default
    if isinstance(value, (list, tuple)):
        joined = "; ".join(part for part in (_text(item, "") for item in value) if part)
        return joined or default
    return _clean(value)


def _label(value: Any, default: str = UNAVAILABLE) -> str:
    return _text(value, default).replace("_", " ")


def _ratio(value: Any, digits: int = 1, *, signed: bool = False) -> str:
    number = round_or_none(value, 12)
    if number is None:
        return UNAVAILABLE
    text = format_ratio_percent(number, digits)
    return f"+{text}" if signed and number > 0 else text


def _points(value: Any, digits: int = 1, *, signed: bool = False) -> str:
    number = round_or_none(value, 12)
    if number is None:
        return UNAVAILABLE
    text = format_percent_points(number, digits, thousands=False)
    return f"+{text}" if signed and number > 0 else text


def _share(row: dict, key: str, *, signed: bool = False) -> str:
    """Format ``row[key]`` (a fraction) or ``row[key + '_pct']`` (percent points)."""
    if round_or_none(row.get(key)) is not None:
        return _ratio(row.get(key), signed=signed)
    if round_or_none(row.get(f"{key}_pct")) is not None:
        return _points(row.get(f"{key}_pct"), signed=signed)
    return UNAVAILABLE


def _money(value: Any, currency: str = "EUR") -> str:
    number = round_or_none(value, 2)
    return UNAVAILABLE if number is None else f"{format_number(number, 2, on_error='n/a')} {currency}"


def _number(value: Any, digits: int = 2) -> str:
    number = round_or_none(value, 10)
    return _text(value) if number is None else format_number(number, digits, on_error="n/a")


def _hours(value: Any) -> str:
    number = round_or_none(value, 4)
    if number is None:
        return UNAVAILABLE
    if number < 1:
        return f"{number * 60:.0f} min"
    if number < 48:
        return f"{number:.1f} h"
    return f"{number / 24:.1f} days"


def _snapshot_age_hours(row: dict) -> float | None:
    hours = round_or_none(first_present(row, "broker_snapshot_age_hours", "age_hours"), 4)
    if hours is not None:
        return hours
    days = round_or_none(first_present(row, "broker_snapshot_age_days", "age_days"), 6)
    return None if days is None else days * 24.0


def _issuer(row: dict, default: str = "Portfolio-wide") -> str:
    name = first_present(row, "issuer_name", "name", "company")
    ticker = first_present(row, "ticker", "issuer_id")
    if name and ticker and str(name) != str(ticker):
        return f"{_clean(name)} ({_clean(ticker)})"
    return _text(name or ticker, default)


def _issuer_keys(row: dict) -> set[str]:
    return {str(value).upper() for value in (row.get("issuer_id"), row.get("ticker")) if value}


def _priority(row: dict) -> str:
    level = str(row.get("priority") or "informational")
    return level.upper() if level == "critical" else level.capitalize()


def is_withheld_valuation(row: dict, *, status_keys: tuple[str, ...] = ("valuation_status", "publication_status")) -> bool:
    """Return whether a valuation/opportunity row is diagnostic-only (not an allocation basis)."""
    status = str(first_present(row, *status_keys) or "").lower()
    eligibility = _mapping(row.get("eligibility"))
    return status in WITHHELD_VALUATION_STATUSES or eligibility.get("authoritative") is False or str(eligibility.get("status") or "").lower() in WITHHELD_VALUATION_STATUSES


def _material_developments(report: dict) -> list[dict]:
    return [row for row in sort_developments(_records(report.get("developments"))) if row.get("priority") in MATERIAL_PRIORITIES]


def _view(report: Any, include_private: bool) -> dict:
    report = report if isinstance(report, dict) else {}
    return report if include_private else public_report(report)


def _private_amounts(portfolio: dict) -> dict:
    return {**portfolio, **_mapping(portfolio.get("_private"))}


# --------------------------------------------------------------------------- section model


@dataclass(frozen=True)
class _Table:
    headers: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    widths: tuple[int, ...]


@dataclass
class _Section:
    title: str
    blocks: list[str | _Table] = field(default_factory=list)


def _header(view: dict) -> tuple[str, str]:
    session = _mapping(view.get("session"))
    day = session.get("date") or date_text(view.get("as_of")) or "date unavailable"
    label = session.get("label") or (f"{_label(session.get('session'))} session" if session.get("session") else "session unavailable")
    zone = session.get("timezone") or "timezone unavailable"
    subtitle = f"{day} | {_clean(label)} | {zone}"
    meta = [f"as of {view.get('as_of') or UNAVAILABLE}"]
    if session.get("local_time"):
        meta.append(f"local {session['local_time']}")
    market_state = first_present(session, "market_state", "us_market_state")
    if market_state:
        meta.append(f"US market {_label(market_state)}")
    baseline = _mapping(view.get("baseline"))
    if baseline.get("is_baseline"):
        meta.append("first briefing (baseline)")
    elif baseline.get("comparison_cutoff"):
        meta.append(f"changes since {baseline['comparison_cutoff']}")
    return subtitle, " · ".join(meta)


def _assessment_section(view: dict) -> _Section:
    assessment = _mapping(view.get("assessment"))
    risk = _mapping(view.get("risk"))
    environment = _mapping(view.get("environment"))
    portfolio = _mapping(view.get("portfolio"))
    freshness = _mapping(view.get("data_freshness"))
    rows = (
        ("Portfolio risk", first_present(assessment, "portfolio_risk") or first_present(risk, "assessment", "summary", "level", "status")),
        ("Economic environment", first_present(assessment, "economic_environment") or first_present(environment, "assessment", "summary", "regime", "status")),
        ("Liquidity", first_present(assessment, "liquidity") or first_present(environment, "liquidity") or first_present(portfolio, "liquidity")),
        (
            "Research confidence",
            first_present(assessment, "research_confidence") or first_present(view, "research_confidence") or first_present(freshness, "research_confidence"),
        ),
    )
    section = _Section("Executive assessment", [f"- {name}: {_text(value)}" for name, value in rows])
    critical = [row for row in _material_developments(view) if row.get("priority") == "critical"]
    if critical:
        titles = "; ".join(_text(row.get("title")) for row in critical[:3])
        section.blocks.insert(0, f"- URGENT: {len(critical)} critical development(s) — {titles}")
    return section


def _implication(row: dict) -> str:
    text = _text(first_present(row, "thesis_implication", "financial_significance", "what_changed", "what_happened"))
    if row.get("evidence_basis") == "qualitative_only" and row.get("priority") in ("critical", "high"):
        text += " (material, not quantifiable from evidence)"
    return text


def _attention_section(view: dict) -> _Section:
    section = _Section("What deserves attention")
    baseline = _mapping(view.get("baseline"))
    developments = _records(view.get("developments"))
    material = _material_developments(view)
    if baseline.get("is_baseline"):
        section.blocks.append("First briefing: this run establishes the baseline. Existing holdings and conditions are context, not new developments.")
    if not material:
        since = f" since {baseline['comparison_cutoff']}" if baseline.get("comparison_cutoff") else ""
        section.blocks.append(f"Quiet day: no material developments{since}. {len(developments)} informational item(s) are kept in the detailed report.")
        return section
    shown = material[:MAX_ATTENTION_ITEMS]
    rows = tuple((_priority(row), _issuer(row, _label(row.get("category"), "Portfolio-wide")), _text(row.get("title")), _implication(row)) for row in shown)
    section.blocks.append(_Table(("Priority", "Company", "Development", "Implication"), rows, (9, 22, 34, 50)))
    filtered = len(developments) - len(shown)
    if filtered > 0:
        section.blocks.append(f"{filtered} lower-priority item(s) filtered to the detailed report.")
    return section


def _top_holdings(portfolio: dict) -> list[dict]:
    exposures = _mapping(portfolio.get("exposures"))
    rows = _records(first_present(exposures, "top_holdings", "holdings") or first_present(portfolio, "top_holdings", "positions") or [])
    return sorted(rows, key=lambda row: -(round_or_none(row.get("weight")) or (round_or_none(row.get("weight_pct")) or 0.0) / 100.0))


def _change_text(item: Any) -> str:
    row = _mapping(item)
    if row and ("from_weight" in row or "to_weight" in row):
        text = f"{_issuer(row)}: weight {_ratio(row.get('from_weight'))} → {_ratio(row.get('to_weight'))}"
        return f"{text} ({_text(row['reason'])})" if row.get("reason") else text
    return _text(item)


def _portfolio_section(view: dict, include_private: bool) -> _Section:
    portfolio = _mapping(view.get("portfolio"))
    section = _Section("Portfolio implications")
    if not portfolio:
        section.blocks.append("- Portfolio snapshot unavailable; no portfolio implications computed.")
        return section
    changes = _items(first_present(portfolio, "changes", "implications"))
    section.blocks.extend(f"- {_change_text(item)}" for item in changes[:5])
    if not changes:
        is_baseline = _mapping(view.get("baseline")).get("is_baseline")
        section.blocks.append("- Baseline snapshot recorded; no prior snapshot to compare." if is_baseline else "- No change in holdings or weights versus the comparison snapshot.")
    holdings = _top_holdings(portfolio)[:3]
    if holdings:
        section.blocks.append("- Largest weights: " + ", ".join(f"{_issuer(row, '?')} {_share(row, 'weight')}" for row in holdings))
    concentration = _mapping(portfolio.get("concentration"))
    for warning in _items(first_present(concentration, "warnings", "flags", "breaches"))[:3]:
        section.blocks.append(f"- Concentration: {_text(warning)}")
    reconciliation = portfolio.get("reconciliation")
    if reconciliation:
        section.blocks.append(f"- Reconciliation: {_label(reconciliation)}")
    if include_private:
        amounts = _private_amounts(portfolio)
        nav = first_present(amounts, "nav_eur", "total_value_eur", "nav", "total_value")
        cash = first_present(amounts, "cash_eur", "available_cash_eur", "cash", "available_cash")
        section.blocks.append(f"- Private: NAV {_money(nav)}; cash {_money(cash)}")
    return section


def _opportunity_line(row: dict) -> str:
    issuer, kind, gated, summary, evidence, uncertainty, _status, _basis = _opportunity_fields(row)
    line = f"- {issuer} [{kind}]: {_text(summary, 'summary unavailable')}. Evidence: {_text(evidence, 'no evidence recorded')}. Key uncertainties: {_text(uncertainty, 'not stated')}."
    if gated:
        line += " Valuation is diagnostic only, not an allocation basis."
    return line


def _opportunities_section(view: dict) -> _Section:
    section = _Section("Opportunities")
    if "opportunities" not in view:
        section.blocks.append("- Opportunity analysis unavailable.")
        return section
    rows = _records(view.get("opportunities"))
    section.blocks.extend(_opportunity_line(row) for row in rows[:5])
    if not rows:
        section.blocks.append("- None justified by current evidence.")
    elif len(rows) > 5:
        section.blocks.append(f"- {len(rows) - 5} further idea(s) in the detailed report.")
    return section


def _risk_line(row: dict) -> str:
    detail = _text(first_present(row, "summary", "description", "implication", "reason"), "")
    status = _label(first_present(row, "status", "change"), "")
    text = f"- {_text(first_present(row, 'title', 'risk', 'name'))}"
    text += f" ({status})" if status else ""
    return f"{text}: {detail}" if detail else text


def _risks_section(view: dict) -> _Section:
    section = _Section("Risks")
    risk = _mapping(view.get("risk"))
    if not risk:
        section.blocks.append("- Risk assessment unavailable.")
        return section
    changes = [row for row in _records(risk.get("changes")) if str(row.get("status") or "").lower() in RISK_CHANGE_STATUSES]
    unquantifiable = [row for row in _records(risk.get("unquantifiable")) if row.get("material", True)]
    section.blocks.extend(_risk_line(row) for row in changes[:5])
    section.blocks.extend(f"{_risk_line(row)} [not quantifiable]" for row in unquantifiable[:3])
    stress = _records(risk.get("stress"))
    worst = min(stress, key=lambda row: round_or_none(row.get("portfolio_impact")) or (round_or_none(row.get("portfolio_impact_pct")) or 0.0) / 100.0, default=None)
    if worst:
        impact = round_or_none(worst.get("portfolio_impact"))
        if impact is None:
            impact = round_or_none(worst.get("portfolio_impact_pct"))
        if impact is not None:
            section.blocks.append(f"- Worst modelled stress: {_text(first_present(worst, 'scenario', 'name'))} {_share(worst, 'portfolio_impact', signed=True)} of portfolio")
        else:
            section.blocks.append(f"- Modelled stress: {len(stress)} separated scenario/methodology result(s); impacts are not summed into one portfolio number (see detailed report).")
    if not changes and not unquantifiable:
        section.blocks.insert(0, "- No material change in portfolio risk.")
    return section


def _event_line(row: dict, label: str) -> str:
    when = _text(first_present(row, "date", "scheduled_at", "event_date", "at"), "date unavailable")
    issuer = _issuer(row, "")
    title = _text(first_present(row, "title", "event", "name"))
    return f"- {label}: {when} — {issuer + ': ' if issuer else ''}{title}"


def _upcoming_section(view: dict) -> _Section:
    section = _Section("Upcoming events")
    upcoming = _mapping(view.get("upcoming_events"))
    if not upcoming:
        section.blocks.append("- Upcoming-event calendar unavailable.")
        return section
    for bucket, label in (("next_24h", "Next 24h"), ("next_7d", "Next 7 days")):
        section.blocks.extend(_event_line(row, label) for row in _records(upcoming.get(bucket))[:5])
    if not section.blocks:
        section.blocks.append("- No scheduled events in the next 7 days.")
    later = len(_records(upcoming.get("next_30d")))
    if later:
        section.blocks.append(f"- Next 30 days: {later} event(s) monitored (detailed report).")
    return section


def _priority_line(index: int, row: dict) -> str:
    question = _text(first_present(row, "question", "investigation", "title"))
    reason = _text(first_present(row, "reason", "why"), "")
    bound = _text(first_present(row, "bound", "budget", "scope"), "")
    text = f"- #{index} {_issuer(row)}: {question}"
    text += f" — {reason}" if reason else ""
    return f"{text} [{bound}]" if bound else text


def _research_section(view: dict) -> _Section:
    section = _Section("Research priorities")
    if "research_priorities" not in view:
        section.blocks.append("- Research priorities unavailable.")
        return section
    rows = _records(view.get("research_priorities"))
    section.blocks.extend(_priority_line(index, row) for index, row in enumerate(rows[:2], start=1))
    if len(rows) > 2:
        section.blocks.append(f"- {len(rows) - 2} further priorit(ies) in the detailed report.")
    if not rows:
        section.blocks.append("- No outstanding research priorities.")
    return section


def _decision_item(item: Any) -> str:
    row = _mapping(item)
    if not row:
        return _text(item)
    state = _label(first_present(row, "state", "decision"), "")
    rationale = _text(first_present(row, "rationale", "condition", "reason", "summary"), "")
    head = _issuer(row) + (f": {state}" if state else "")
    return f"{head} — {rationale}" if rationale else head


def _decision_groups(decisions: dict) -> dict[str, list]:
    groups: dict[str, list] = {name: list(_items(decisions.get(name))) for name in DECISION_GROUPS}
    for item in _records(decisions.get("items")):
        group = str(item.get("classification") or "").lower()
        if group in groups:
            groups[group].append(item)
    return groups


def _decisions_section(view: dict) -> _Section:
    section = _Section("Decision assessment")
    decisions = _mapping(view.get("decisions"))
    if not decisions:
        section.blocks.append("- Decision support unavailable; no action is implied.")
        return section
    state = _label(first_present(decisions, "state", "overall_state"))
    summary = _text(first_present(decisions, "summary", "rationale"), "")
    section.blocks.append(f"- Overall: {state}" + (f" — {summary}" if summary else ""))
    for name, items in _decision_groups(decisions).items():
        rendered = "; ".join(_decision_item(item) for item in items[:3]) or "none"
        extra = f" (+{len(items) - 3} more in detailed report)" if len(items) > 3 else ""
        section.blocks.append(f"- {name.capitalize()}: {rendered}{extra}")
    section.blocks.append("- No trades are generated; every decision requires investor review.")
    return section


def _freshness_entries(freshness: dict) -> tuple[list[tuple[str, Any]], list[str]]:
    """Classify freshness items as (stale ``(name, as_of)`` entries, unavailable names)."""
    stale: list[tuple[str, Any]] = []
    unavailable: list[str] = []
    for row in _records(freshness.get("items")):
        status = str(row.get("status") or "").lower()
        name = _label(first_present(row, "component", "name", "source"))
        if status == "unavailable":
            unavailable.append(name)
        elif status in STALE_STATUSES:
            stale.append((name, row.get("as_of")))
    stale.extend((_text(item), None) for item in _items(freshness.get("stale")))
    unavailable.extend(_text(item) for item in _items(freshness.get("unavailable")))
    return stale, unavailable

def _freshness_items(freshness: dict) -> tuple[list[str], list[str]]:
    stale_entries, unavailable = _freshness_entries(freshness)
    stale = [f"{name} (as of {as_of})" if as_of else name for name, as_of in stale_entries]
    return list(dict.fromkeys(stale)), list(dict.fromkeys(unavailable))


def _price_line(prices: dict) -> str:
    status = str(prices.get("status") or UNAVAILABLE).lower()
    as_of = prices.get("as_of") or "unknown time"
    if status in STALE_STATUSES or prices.get("is_live") is False:
        basis = _label(prices.get("basis") or status)
        return f"- Prices: {basis} as of {as_of}; not live."
    if prices.get("is_live") is True:
        return f"- Prices: live quotes as of {as_of}."
    return f"- Prices: {_label(status)} as of {as_of}."


def _freshness_section(view: dict) -> _Section:
    section = _Section("Data freshness & limitations")
    freshness = _mapping(view.get("data_freshness"))
    snapshot = _mapping(_mapping(view.get("portfolio")).get("snapshot"))
    age = _snapshot_age_hours(freshness) or _snapshot_age_hours(snapshot)
    stale_flag = " (stale)" if freshness.get("broker_snapshot_stale") or snapshot.get("stale") else ""
    section.blocks.append(f"- Broker snapshot age: {_hours(age)}{stale_flag}")
    prices = _mapping(freshness.get("prices"))
    section.blocks.append(_price_line(prices) if prices else "- Prices: freshness unavailable; treat as not live.")
    stale, unavailable = _freshness_items(freshness)
    if stale:
        section.blocks.append(f"- Stale: {', '.join(stale)}")
    if unavailable:
        section.blocks.append(f"- Unavailable: {', '.join(unavailable)}")
    if freshness and not stale and not unavailable:
        section.blocks.append("- All tracked inputs within freshness limits.")
    if not freshness:
        section.blocks.append("- Data-freshness summary unavailable.")
    missing = _items(view.get("missing_information"))
    if missing:
        section.blocks.append(f"- Missing information ({len(missing)}): {_text(missing[:2])}" + (" …" if len(missing) > 2 else ""))
    limitations = _items(view.get("limitations"))
    for item in limitations[:2]:
        section.blocks.append(f"- Limitation: {_text(item)}")
    if len(limitations) > 2:
        section.blocks.append(f"- {len(limitations) - 2} further limitation(s) in the detailed report.")
    return section


def _executive_sections(view: dict, include_private: bool) -> list[_Section]:
    return [
        _assessment_section(view),
        _attention_section(view),
        _portfolio_section(view, include_private),
        _opportunities_section(view),
        _risks_section(view),
        _upcoming_section(view),
        _research_section(view),
        _decisions_section(view),
        _freshness_section(view),
    ]


# --------------------------------------------------------------------------- executive renderers


def _text_table(table: _Table) -> list[str]:
    lines = ["  ".join(header.upper().ljust(width) for header, width in zip(table.headers, table.widths, strict=True)).rstrip()]
    lines.append("  ".join("─" * width for width in table.widths))
    for row in table.rows:
        wrapped = [textwrap.wrap(cell, width) or [""] for cell, width in zip(row, table.widths, strict=True)]
        for index in range(max(len(cell) for cell in wrapped)):
            lines.append("  ".join((cell[index] if index < len(cell) else "").ljust(width) for cell, width in zip(wrapped, table.widths, strict=True)).rstrip())
    return lines


def render_executive_text(report: dict, *, include_private: bool = False) -> str:
    """Render the two-minute terminal briefing.

    Sanitized by default (weights only, no absolute amounts, quantities or account data);
    ``include_private=True`` adds absolute amounts for local private use.
    """
    view = _view(report, include_private)
    subtitle, meta = _header(view)
    lines = ["DAILY INVESTMENT BRIEFING", subtitle, meta, "═" * 72]
    for section in _executive_sections(view, include_private):
        lines.extend(["", section.title.upper(), "─" * len(section.title)])
        for block in section.blocks:
            if isinstance(block, _Table):
                lines.extend(f"  {line}" for line in _text_table(block))
            else:
                hanging = "    " if block.startswith("- ") else "  "
                lines.extend(textwrap.wrap(block, TEXT_WIDTH, initial_indent="  ", subsequent_indent=hanging) or [""])
    return "\n".join(lines) + "\n"


def _cell(value: Any) -> str:
    return _text(value, "n/a").replace("|", "\\|")


def _markdown_blocks(blocks: list[str | _Table]) -> list[str]:
    lines: list[str] = []
    for block in blocks:
        if isinstance(block, _Table):
            lines.extend(["", *markdown_table(block.headers, block.rows, formatter=_cell), ""])
        elif block.startswith("- "):
            lines.append(block)
        else:
            lines.extend(["", block, ""])
    return lines


def _markdown_header(view: dict, title: str) -> list[str]:
    subtitle, meta = _header(view)
    return [f"# {title}", "", f"**{subtitle}**  ", f"_{meta}_", ""]


def render_executive_markdown(report: dict, *, include_private: bool = False) -> str:
    """Render the executive briefing as Markdown (same content and privacy rules as text)."""
    view = _view(report, include_private)
    lines = _markdown_header(view, "Daily Investment Briefing")
    for section in _executive_sections(view, include_private):
        lines.extend([f"## {section.title}", "", *_markdown_blocks(section.blocks), ""])
    return _squash_blank_lines(lines)


def _squash_blank_lines(lines: list[str]) -> str:
    out: list[str] = []
    for line in lines:
        if line == "" and (not out or out[-1] == ""):
            continue
        out.append(line)
    return "\n".join(out).rstrip() + "\n"


# --------------------------------------------------------------------------- detailed report


def _table(headers: tuple[str, ...], rows: list[list[Any]], empty: str) -> list[str]:
    if not rows:
        return [f"_{empty}_", ""]
    return [*markdown_table(headers, rows, formatter=_cell), ""]


def _details(summary: str, body: list[str]) -> list[str]:
    return ["<details>", f"<summary>{summary}</summary>", "", *body, "</details>", ""]


def _region_rows(environment: dict) -> list[dict]:
    regions = environment.get("regions")
    if isinstance(regions, dict):
        return [{"region": key, **_mapping(value)} for key, value in regions.items()]
    return _records(regions)


# ---------------------------------------------------------------------------
# Shared row extraction for detailed Markdown and HTML: plain builders return
# row values; paired builders return (display, sort) cells.
# ---------------------------------------------------------------------------

def _indicator_rows(region: dict) -> list[list[Any]]:
    return [
        [
            first_present(r, "name", "indicator", "series_id"),
            first_present(r, "current", "value"),
            first_present(r, "previous", "prior"),
            first_present(r, "date", "as_of", "observed_at"),
            first_present(r, "freshness", "status"),
            r.get("implication"),
        ]
        for r in _records(region.get("indicators"))
    ]


def _sector_rows(environment: dict) -> list[list[Any]]:
    return [
        [
            first_present(r, "sector", "name"),
            r.get("fundamentals"),
            first_present(r, "market_price", "market"),
            first_present(r, "assessment", "summary"),
            r.get("freshness"),
        ]
        for r in _records(environment.get("sectors"))
    ]


def _news_event_rows(environment: dict) -> list[list[Any]]:
    return [
        [
            first_present(r, "title", "event", "event_id"),
            first_present(r, "lifecycle", "lifecycle_state", "status"),
            first_present(r, "verification", "verification_status"),
            r.get("transmission"),
            first_present(r, "affected_issuers", "affected"),
        ]
        for r in _records(environment.get("events"))
    ]


def _thesis_rows(view: dict) -> list[list[Any]]:
    return [
        [
            _issuer(r),
            first_present(r, "previous_state", "previous"),
            first_present(r, "state", "current_state"),
            first_present(r, "reason", "what_changed", "driver"),
            r.get("confidence"),
        ]
        for r in _records(view.get("theses"))
    ]


def _attribution_cells(row: dict) -> list[tuple[Any, Any]]:
    price = first_present(row, "price_change", "price_change_pct")
    value_change = first_present(row, "value_change", "value_change_pct")
    status = first_present(row, "status", "valuation_status", "publication_status")
    return [
        (_issuer(row), None),
        (_label(status), None),
        (_attribution_value(price, row), price),
        (_attribution_value(value_change, row), value_change),
        (_components_text(row.get("components"), row), None),
        (_components_text(row.get("interactions"), row) if row.get("interactions") else "n/a", None),
        (_attribution_value(row.get("residual"), row), row.get("residual")),
        (_attribution_value(row.get("total"), row), row.get("total")),
        (_share(row, "valuation_gap", signed=True), row.get("valuation_gap")),
    ]


def _valuation_rows(view: dict) -> list[list[tuple[Any, Any]]]:
    return [_attribution_cells(row) for row in _records(view.get("valuation_attribution"))]


def _valuation_notes(records: list[dict]) -> list[str]:
    notes = []
    for row in records:
        withheld = is_withheld_valuation(row, status_keys=("status", "valuation_status", "publication_status")) or bool(
            row.get("withheld_reasons")
        )
        incompatible = _items(row.get("incompatibilities"))
        if withheld:
            reasons = _items(first_present(row, "withheld_reasons", "diagnostics"))
            notes.append(f"{_issuer(row)}: diagnostic only, not an allocation basis — {_text(incompatible + reasons, 'no reason recorded')}")
        elif incompatible:
            notes.append(f"{_issuer(row)}: numerical comparison unavailable — {_text(incompatible, 'incompatible methodology')}")
    return notes


def _weight_sort(row: dict) -> Any:
    """Return the numeric weight for table sorting without rejecting malformed input."""
    if row.get("weight") is not None:
        return row.get("weight")
    try:
        return float(row.get("weight_pct") or 0.0) / 100.0
    except (TypeError, ValueError):
        return None


def _exposure_rows(portfolio: dict) -> list[tuple[str, list[list[tuple[Any, Any]]]]]:
    result = []
    for dimension, values in sorted(_mapping(portfolio.get("exposures")).items()):
        if dimension in ("top_holdings", "holdings", "positions") or not isinstance(values, list):
            continue
        rows = [
            [
                (first_present(i, "key", "name", dimension), None),
                (_share(i, "weight"), _weight_sort(i)),
            ]
            for i in _records(values)
        ]
        result.append((dimension, rows))
    return result


def _holding_rows(portfolio: dict, *, include_private: bool, issuer_default: str = "Portfolio-wide") -> list[list[tuple[Any, Any]]]:
    rows = []
    for row in _top_holdings(portfolio):
        cells = [
            (_issuer(row, issuer_default), None),
            (_share(row, "weight"), _weight_sort(row)),
            (row.get("sector"), None),
            (row.get("country"), None),
            (row.get("currency"), None),
        ]
        if include_private:
            value = first_present(row, "market_value_eur", "market_value")
            cells.extend([(row.get("quantity"), row.get("quantity")), (value, value)])
        rows.append(cells)
    return rows


def _risk_change_rows(risk: dict) -> list[list[Any]]:
    return [
        [
            first_present(r, "title", "risk", "name"),
            r.get("status"),
            first_present(r, "summary", "description", "implication"),
        ]
        for r in _records(risk.get("changes"))
    ]


def _risk_stress_rows(risk: dict) -> list[list[tuple[Any, Any]]]:
    rows = []
    for row in _records(risk.get("stress")):
        impact = row.get("portfolio_impact") if row.get("portfolio_impact") is not None else row.get("portfolio_impact_pct")
        rows.append(
            [
                (first_present(row, "scenario", "name"), None),
                (_share(row, "portfolio_impact", signed=True), impact),
                (first_present(row, "basis", "evidence_basis"), None),
            ]
        )
    return rows


def _risk_unquantifiable_rows(risk: dict, *, summary_first: bool) -> list[list[Any]]:
    # Detailed Markdown and HTML historically prefer different detail keys; preserve both.
    keys = ("summary", "description") if summary_first else ("description", "summary")
    return [
        [
            first_present(r, "title", "risk"),
            first_present(r, *keys),
            r.get("materiality"),
        ]
        for r in _records(risk.get("unquantifiable"))
    ]


def _risk_contribution_rows(risk: dict, *, issuer_default: str = "Portfolio-wide") -> list[list[tuple[Any, Any]]]:
    return [
        [(_issuer(r, issuer_default), None), (_share(r, "contribution"), r.get("contribution"))]
        for r in _records(risk.get("contributions"))
    ]


def _decision_alternative_rows(decisions: dict) -> list[list[Any]]:
    return [
        [
            first_present(r, "alternative", "name", "title"),
            first_present(r, "state", "decision"),
            r.get("rationale"),
            first_present(r, "conditions", "condition"),
        ]
        for r in _records(decisions.get("alternatives"))
    ]


def _upcoming_event_rows(records: list[dict]) -> list[list[Any]]:
    return [
        [
            first_present(r, "date", "scheduled_at", "event_date"),
            _issuer(r, "—"),
            first_present(r, "title", "event"),
            first_present(r, "why", "reason", "category"),
        ]
        for r in records
    ]


def _freshness_item_rows(freshness: dict, *, include_source: bool = False) -> list[list[tuple[Any, Any]]]:
    # HTML historically also falls back to ``source`` for the component name.
    keys = ("component", "name", "source") if include_source else ("component", "name")
    return [
        [
            (first_present(r, *keys), None),
            (r.get("status"), None),
            (r.get("as_of"), None),
            (_hours(r.get("age_hours")), r.get("age_hours")),
            (r.get("note"), None),
        ]
        for r in _records(freshness.get("items"))
    ]


def _source_rows(view: dict, *, key_mode: str = "canonical") -> list[list[Any]]:
    # De-duplicate by canonical source dict (Markdown) or URL/title (HTML).
    seen: dict[str, list[Any]] = {}

    def _key(source: dict) -> str:
        if key_mode == "url":
            return _text(source.get("url") or source.get("source_url") or source.get("title") or _source_text(source))
        return canonical_json(source)

    def _add(source: dict, row: dict, used_by: str) -> None:
        if source:
            seen.setdefault(
                _key(source),
                [
                    _source_text(source),
                    first_present(source, "available_at", "published_at") or row.get("available_at"),
                    used_by,
                    source.get("url") or source.get("source_url"),
                ],
            )

    for row in _records(view.get("developments")):
        _add(_mapping(row.get("source")), row, row.get("development_id"))
    for source in _records(_mapping(view.get("environment")).get("sources")):
        _add(source, source, "environment")
    return list(seen.values())


def _research_rows(view: dict, *, for_html: bool = False) -> list[list[tuple[Any, Any]]]:
    question_keys = ("question", "investigation", "title") if for_html else ("question", "investigation")
    reason_keys = ("reason_full", "reason", "why_full", "why") if for_html else ("reason", "why")
    bound_keys = ("bound", "scope", "bounded_investigation_plan", "constraints") if for_html else ("bound", "budget", "scope")
    rows = []
    for index, row in enumerate(_records(view.get("research_priorities")), start=1):
        rank = first_present(row, "rank", "priority") or index
        rank_sort = rank if isinstance(rank, (int, float)) and not isinstance(rank, bool) else index
        rows.append(
            [
                (rank, rank_sort),
                (_issuer(row), None),
                (first_present(row, *question_keys), None),
                (first_present(row, *reason_keys), None),
                (first_present(row, *bound_keys), None),
            ]
        )
    return rows


def _opportunity_fields(row: dict) -> tuple:
    # (issuer, kind, gated, summary, evidence, uncertainties, valuation_status, allocation_basis)
    return (
        _issuer(row, "?"),
        _label(first_present(row, "kind", "type", "category"), "idea"),
        is_withheld_valuation(row),
        first_present(row, "summary", "thesis", "title", "rationale"),
        first_present(row, "evidence", "evidence_summary"),
        first_present(row, "key_uncertainties", "uncertainties", "uncertainty"),
        first_present(row, "valuation_status", "publication_status"),
        row.get("allocation_basis"),
    )


def _macro_lines(environment: dict) -> list[str]:
    lines = ["## Macro & economic indicators", ""]
    if not environment:
        return [*lines, "_Economic environment unavailable._", ""]
    lines.extend([f"- Assessment: {_text(first_present(environment, 'assessment', 'summary', 'regime'))}", f"- Liquidity: {_text(environment.get('liquidity'))}"])
    if environment.get("volatility"):
        lines.append(f"- Volatility: {_text(environment['volatility'])}")
    lines.append("")
    regions = _region_rows(environment)
    if not regions:
        lines.extend(["_Regional indicators unavailable._", ""])
    for region in regions:
        lines.extend([f"### {_text(first_present(region, 'region', 'name'))}", ""])
        if region.get("assessment") or region.get("summary"):
            lines.extend([_text(first_present(region, "assessment", "summary")), ""])
        lines.extend(_table(("Indicator", "Current", "Previous", "Date", "Freshness", "Implication"), _indicator_rows(region), "No indicators recorded."))
        lines.extend(f"- Contradiction: {_text(item)}" for item in _items(region.get("contradictions")))
        lines.extend(f"- Missing: {_text(item)}" for item in _items(region.get("missing")))
        lines.append("")
    return lines


def _sector_lines(environment: dict) -> list[str]:
    rows = _sector_rows(environment)
    return ["## Sector conditions", "", *_table(("Sector", "Fundamentals", "Market price", "Assessment", "Freshness"), rows, "Sector conditions unavailable.")]


def _events_lines(environment: dict) -> list[str]:
    rows = _news_event_rows(environment)
    return ["## Verified news & events", "", *_table(("Event", "Lifecycle", "Verification", "Transmission", "Affected"), rows, "No verified events recorded.")]


_DEVELOPMENT_FIELDS = (
    ("What happened", "what_happened"),
    ("Available at", "available_at"),
    ("Source", "source"),
    ("Previous expectation", "previous_expectation"),
    ("What changed", "what_changed"),
    ("Financial significance", "financial_significance"),
    ("Thesis implication", "thesis_implication"),
    ("Confidence", "confidence"),
    ("Uncertainty", "uncertainty"),
    ("Monitor next", "monitor_next"),
    ("Evidence basis", "evidence_basis"),
    ("Transmission", "transmission"),
    ("Portfolio exposure", "portfolio_exposure"),
    ("Development id", "development_id"),
)


def _source_text(source: Any) -> str:
    row = _mapping(source)
    if not row:
        return _text(source)
    parts = [first_present(row, "provider", "publisher", "name"), first_present(row, "title", "document"), first_present(row, "url", "source_url")]
    return " · ".join(_clean(part) for part in parts if part) or _text(row)


def _exposure_text(exposure: Any) -> str:
    row = _mapping(exposure)
    if not row:
        return _text(exposure)
    parts = [f"weight {_share(row, 'weight')}" if _share(row, "weight") != UNAVAILABLE else ""]
    parts.extend(f"{_label(key)}: {_text(value)}" for key, value in sorted(row.items()) if key not in ("weight", "weight_pct"))
    return "; ".join(part for part in parts if part)


def _development_lines(view: dict) -> list[str]:
    developments = sort_developments(_records(view.get("developments")))
    lines = ["## Companies & developments", ""]
    if not developments:
        return [*lines, "_No developments recorded for this briefing._", ""]
    for row in developments:
        rows = []
        for label, key in _DEVELOPMENT_FIELDS:
            value = row.get(key)
            if key == "source":
                value = _source_text(value)
            elif key == "portfolio_exposure":
                value = _exposure_text(value)
            rows.append([label, value])
        summary = f"{_priority(row)} · {_issuer(row, _label(row.get('category'), 'Portfolio-wide'))} · {_clean(row.get('title') or 'untitled')} ({_label(row.get('status'), 'status n/a')})"
        lines.extend(_details(summary, _table(("Field", "Value"), rows, "")))
    return lines


def _thesis_lines(view: dict) -> list[str]:
    rows = _thesis_rows(view)
    return ["## Thesis evolution", "", *_table(("Company", "Previous", "Current", "Change driver", "Confidence"), rows, "Thesis monitoring unavailable.")]


def _components_text(value: Any, row: dict) -> str:
    items = value.items() if isinstance(value, dict) else ((first_present(item, "name", "component"), item.get("value")) for item in _records(value))
    return ", ".join(f"{_label(name)} {_attribution_value(amount, row)}" for name, amount in items) or "n/a"


def _attribution_value(value: Any, row: dict) -> str:
    if str(row.get("unit") or "").lower() in ("pct", "percent", "percent_points", "pct_points"):
        return _points(value, 2, signed=True)
    return _ratio(value, 2, signed=True)


def _valuation_lines(view: dict) -> list[str]:
    records = _records(view.get("valuation_attribution"))
    rows = [[display for display, _sort in row] for row in _valuation_rows(view)]
    lines = ["## Valuation attribution", "", *_table(("Company", "Status", "Price Δ", "Value Δ", "Components", "Interactions", "Residual", "Total", "Gap"), rows, "Valuation attribution unavailable.")]
    lines.extend(f"- {note}" for note in _valuation_notes(records))
    return [*lines, ""]


def _portfolio_lines(view: dict, include_private: bool) -> list[str]:
    portfolio = _mapping(view.get("portfolio"))
    lines = ["## Portfolio exposures & reconciliation", ""]
    if not portfolio:
        return [*lines, "_Portfolio snapshot unavailable._", ""]
    snapshot = _mapping(portfolio.get("snapshot"))
    snapshot_id = _text(first_present(snapshot, "snapshot_id", "id") or portfolio.get("snapshot_id"))
    snapshot_as_of = _text(first_present(snapshot, "as_of", "captured_at"))
    lines.extend([f"- Snapshot: {snapshot_id} as of {snapshot_as_of} (age {_hours(snapshot.get('age_hours'))})", f"- Reconciliation: {_text(portfolio.get('reconciliation'))}"])
    if include_private:
        amounts = _private_amounts(portfolio)
        lines.append(
            f"- Private: NAV {_money(first_present(amounts, 'nav_eur', 'total_value_eur', 'nav', 'total_value'))}; cash {_money(first_present(amounts, 'cash_eur', 'cash', 'available_cash'))}"
        )
    lines.append("")
    headers: tuple[str, ...] = ("Company", "Weight", "Sector", "Country", "Currency")
    if include_private:
        headers = (*headers, "Quantity", "Value EUR")
    rows = [[display for display, _sort in row] for row in _holding_rows(portfolio, include_private=include_private)]
    if include_private:
        for cells in rows:
            quantity = round_or_none(cells[5], 6)
            cells[5] = _number(quantity, 0 if quantity is not None and quantity.is_integer() else 4)
            cells[6] = _number(cells[6])
    lines.extend(_table(headers, rows, "Holdings unavailable."))
    for dimension, exposure_rows in _exposure_rows(portfolio):
        lines.extend([f"### Exposure by {_label(dimension)}", "", *_table(("Key", "Weight"), [[d for d, _s in r] for r in exposure_rows], "Unavailable.")])
    return lines


def _risk_lines(view: dict) -> list[str]:
    risk = _mapping(view.get("risk"))
    lines = ["## Risk & stress", ""]
    if not risk:
        return [*lines, "_Risk assessment unavailable._", ""]
    lines.extend([f"- Assessment: {_text(first_present(risk, 'assessment', 'summary', 'level'))}", ""])
    lines.extend(["### Risk changes", "", *_table(("Risk", "Status", "Detail"), _risk_change_rows(risk), "No risk changes recorded.")])
    lines.extend(["### Stress scenarios", "", *_table(("Scenario", "Portfolio impact", "Basis"), [[d for d, _s in r] for r in _risk_stress_rows(risk)], "No stress results recorded.")])
    lines.extend(["### Material but unquantifiable", "", *_table(("Risk", "Description", "Materiality"), _risk_unquantifiable_rows(risk, summary_first=False), "None recorded.")])
    lines.extend(["### Risk contributions", "", *_table(("Company", "Contribution"), [[d for d, _s in r] for r in _risk_contribution_rows(risk)], "Risk contributions unavailable.")])
    return lines


def _opportunity_lines(view: dict) -> list[str]:
    lines = ["## Opportunity analysis", ""]
    rows = _records(view.get("opportunities"))
    if not rows:
        return [*lines, "_No opportunity is justified by current evidence._" if "opportunities" in view else "_Opportunity analysis unavailable._", ""]
    for row in rows:
        issuer, kind, gated, summary, evidence, uncertainty, status, allocation_basis = _opportunity_fields(row)
        body = _table(
            ("Field", "Value"),
            [
                ["Summary", summary],
                ["Evidence", evidence],
                ["Key uncertainties", uncertainty],
                ["Valuation status", status],
                ["Allocation basis", "no — diagnostic valuation only" if gated else _text(allocation_basis)],
                ["Valuation gap", _share(row, "valuation_gap", signed=True)],
                ["Expected return", _text(row.get("expected_return"))],
            ],
            "",
        )
        lines.extend(_details(f"{issuer} · {kind}{' · diagnostic only' if gated else ''}", body))
    return lines


def _decision_lines(view: dict) -> list[str]:
    decisions = _mapping(view.get("decisions"))
    lines = ["## Decision alternatives", ""]
    if not decisions:
        return [*lines, "_Decision support unavailable; no action is implied._", ""]
    lines.extend([f"- Overall state: **{_label(first_present(decisions, 'state', 'overall_state'))}**", f"- Rationale: {_text(first_present(decisions, 'summary', 'rationale'))}"])
    for name, items in _decision_groups(decisions).items():
        lines.append(f"- {name.capitalize()}: {'; '.join(_decision_item(item) for item in items) or 'none'}")
    lines.append("")
    lines.extend(_table(("Alternative", "State", "Rationale", "Conditions"), _decision_alternative_rows(decisions), "No alternatives recorded."))
    lines.append(
        "No trades are generated. `no_change_justified` requires adequate research; `inadequate_research`, `infeasible_mandate` and `manual_review_required` are withheld states, not recommendations."
    )
    return [*lines, ""]


def _research_lines(view: dict) -> list[str]:
    lines = ["## Research coverage & priorities", ""]
    coverage = first_present(view, "research_coverage") or first_present(_mapping(view.get("data_freshness")), "research_coverage")
    lines.extend([f"- Coverage: {_text(coverage)}", ""])
    rows = [[display for display, _sort in row] for row in _research_rows(view)]
    return [*lines, *_table(("Rank", "Company", "Question", "Reason", "Bound"), rows, "No outstanding research priorities.")]


def _upcoming_lines(view: dict) -> list[str]:
    upcoming = _mapping(view.get("upcoming_events"))
    lines = ["## Upcoming events", ""]
    if not upcoming:
        return [*lines, "_Upcoming-event calendar unavailable._", ""]
    for bucket, label in (("next_24h", "Next 24 hours"), ("next_7d", "Next 7 days"), ("next_30d", "Next 30 days")):
        rows = _upcoming_event_rows(_records(upcoming.get(bucket)))
        lines.extend([f"### {label}", "", *_table(("Date", "Company", "Event", "Why it matters"), rows, "None scheduled.")])
    return lines


def _sources_lines(view: dict) -> list[str]:
    rows = [row[:3] for row in _source_rows(view)]
    return ["## Evidence sources", "", *_table(("Source", "Available at", "Used by"), rows, "No sources recorded.")]


def _limitations_lines(view: dict) -> list[str]:
    mode = _mapping(view.get("mode"))
    lines = ["## Missing information", ""]
    missing = _items(view.get("missing_information"))
    lines.extend([f"- {_text(item)}" for item in missing] or ["_None recorded._"])
    lines.extend(["", "## Methodology & limitations", ""])
    lines.append(f"- Mode: {_text(mode, 'unavailable') if not mode else ', '.join(f'{_label(key)}={_text(value)}' for key, value in sorted(mode.items()))}")
    lines.append("- Deterministic presentation of existing research, portfolio, risk, event and macro services; no values, probabilities, dates or sensitivities are invented.")
    lines.extend(f"- {_text(item)}" for item in _items(view.get("limitations")))
    return [*lines, ""]


def render_metrics_text(metrics: dict) -> str:
    """Render the execution summary (elapsed time, freshness, provider/AI usage, cost, coverage)."""
    metrics = _mapping(metrics)
    if not metrics:
        return "Execution metrics unavailable.\n"
    rows = (
        ("Elapsed", f"{_number(first_present(metrics, 'elapsed_seconds', 'elapsed_s'), 1)} s"),
        ("Broker snapshot age", _hours(_snapshot_age_hours(metrics))),
        ("Provider requests", _text(metrics.get("provider_requests"))),
        ("Cached responses", _text(first_present(metrics, "cached_responses", "cache_hits"))),
        ("AI calls", _text(metrics.get("ai_calls"))),
        ("Estimated cost", _money(first_present(metrics, "estimated_cost_eur", "cost_eur"))),
        ("Companies refreshed", _text(metrics.get("companies_refreshed"))),
        ("Companies reused", _text(metrics.get("companies_reused"))),
        ("Material changes detected", _text(first_present(metrics, "material_changes_detected", "material_changes"))),
        ("Outstanding research gaps", _text(metrics.get("outstanding_research_gaps"))),
    )
    width = max(len(name) for name, _ in rows)
    return "\n".join(f"{name.ljust(width)}  {value}" for name, value in rows) + "\n"


def _metrics_lines(view: dict) -> list[str]:
    freshness = _mapping(view.get("data_freshness"))
    rows = [[display for display, _sort in row] for row in _freshness_item_rows(freshness)]
    return [
        "## Metrics, costs & freshness",
        "",
        "```text",
        render_metrics_text(_mapping(view.get("metrics"))).rstrip(),
        "```",
        "",
        *_table(("Input", "Status", "As of", "Age", "Note"), rows, "Freshness detail unavailable."),
    ]


def render_detailed_markdown(report: dict, *, include_private: bool = True) -> str:
    """Render the detailed Markdown report with every section expanded.

    Private by default (local detailed use); pass ``include_private=False`` for a sanitized
    variant that keeps weights, evidence and conclusions but no absolute amounts.
    """
    view = _view(report, include_private)
    environment = _mapping(view.get("environment"))
    lines = _markdown_header(view, "Daily Investment Briefing — Detailed Report")
    lines.extend([f"- Briefing id: `{view.get('briefing_id') or UNAVAILABLE}` · information cutoff {view.get('information_cutoff') or UNAVAILABLE}", ""])
    summary = _assessment_section(view)
    lines.extend(["## Summary", "", *_markdown_blocks(summary.blocks), ""])
    for part in (
        _macro_lines(environment),
        _sector_lines(environment),
        _events_lines(environment),
        _development_lines(view),
        _thesis_lines(view),
        _valuation_lines(view),
        _portfolio_lines(view, include_private),
        _risk_lines(view),
        _opportunity_lines(view),
        _decision_lines(view),
        _research_lines(view),
        _upcoming_lines(view),
        _sources_lines(view),
        _limitations_lines(view),
        _metrics_lines(view),
    ):
        lines.extend(part)
    return _squash_blank_lines(lines)


# --------------------------------------------------------------------------- machine-readable outputs


def render_report_json(report: dict, *, public: bool = False) -> str:
    """Serialize the report as deterministic pretty JSON; ``public=True`` sanitizes it first."""
    payload = public_report(report) if public else (report if isinstance(report, dict) else {})
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False, default=str) + "\n"


def _xlsx_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple)) and all(not isinstance(item, (dict, list)) for item in value):
        return "; ".join(str(item) for item in value)
    return canonical_json(value)


def _record_sheet(name: str, records: list[dict], preferred: tuple[str, ...]) -> dict:
    extra = sorted({key for row in records for key in row} - set(preferred))
    columns = [*preferred, *extra]
    return {"name": name, "rows": [columns, *([_xlsx_value(row.get(column)) for column in columns] for row in records)]}


def _summary_sheet(report: dict) -> dict:
    session = _mapping(report.get("session"))
    baseline = _mapping(report.get("baseline"))
    developments = _records(report.get("developments"))
    rows: list[list[Any]] = [
        ["Field", "Value"],
        ["Briefing id", report.get("briefing_id")],
        ["Date", session.get("date") or date_text(report.get("as_of"))],
        ["Session", session.get("label") or session.get("session")],
        ["Timezone", session.get("timezone")],
        ["As of", report.get("as_of")],
        ["Information cutoff", report.get("information_cutoff")],
        ["Generated at (UTC)", report.get("generated_at_utc")],
        ["First briefing (baseline)", bool(baseline.get("is_baseline"))],
        ["Comparison cutoff", baseline.get("comparison_cutoff")],
    ]
    rows.extend([block.removeprefix("- ").split(": ", 1) for block in _assessment_section(report).blocks if isinstance(block, str) and ": " in block])
    rows.extend([f"Developments ({level})", sum(1 for row in developments if row.get("priority") == level)] for level in ("critical", "high", "medium", "informational"))
    rows.append(["Opportunities", len(_records(report.get("opportunities")))])
    rows.append(["Decision state", first_present(_mapping(report.get("decisions")), "state", "overall_state")])
    return {"name": "Executive Summary", "rows": [[_xlsx_value(cell) for cell in row] for row in rows]}


def _bucket_records(mapping: dict, key_name: str) -> list[dict]:
    return [{key_name: bucket, **row} for bucket, rows in mapping.items() for row in _records(rows)]


def export_xlsx(report: dict, path: str | Path) -> Path:
    """Write the private briefing workbook (one sheet per section) and return its path.

    The workbook is a private local artifact: it keeps absolute amounts. Missing sections
    produce header-only sheets instead of failing.
    """
    report = report if isinstance(report, dict) else {}
    portfolio = _mapping(report.get("portfolio"))
    risk = _mapping(report.get("risk"))
    decisions = _mapping(report.get("decisions"))
    risk_rows = [{"kind": kind, **row} for kind in ("changes", "stress", "unquantifiable", "contributions") for row in _records(risk.get(kind))]
    decision_rows = [{"group": name, **(_mapping(item) or {"summary": item})} for name, items in _decision_groups(decisions).items() for item in items]
    decision_rows.extend({"group": "alternative", **row} for row in _records(decisions.get("alternatives")))
    metrics = _mapping(report.get("metrics"))
    sheets = [
        _summary_sheet(report),
        _record_sheet("Developments", sort_developments(_records(report.get("developments"))), ("priority", "status", "category", "ticker", "issuer_name", "title", "what_happened", "available_at")),
        _record_sheet("Theses", _records(report.get("theses")), ("issuer_id", "ticker", "previous_state", "state", "reason", "confidence")),
        _record_sheet("Valuation Attribution", _records(report.get("valuation_attribution")), ("issuer_id", "ticker", "status", "price_change", "value_change", "components", "residual", "total")),
        _record_sheet("Portfolio Exposures", _top_holdings(portfolio), ("issuer_id", "ticker", "name", "weight", "sector", "country", "currency")),
        _record_sheet("Risk", risk_rows, ("kind", "title", "status", "scenario", "portfolio_impact")),
        _record_sheet("Opportunities", _records(report.get("opportunities")), ("issuer_id", "ticker", "kind", "summary", "evidence", "key_uncertainties", "valuation_status")),
        _record_sheet("Decisions", decision_rows, ("group", "issuer_id", "state", "rationale")),
        _record_sheet("Upcoming Events", _bucket_records(_mapping(report.get("upcoming_events")), "bucket"), ("bucket", "date", "ticker", "title")),
        _record_sheet("Research Priorities", _records(report.get("research_priorities")), ("rank", "issuer_id", "question", "reason", "bound")),
        _record_sheet("Data Freshness", _records(_mapping(report.get("data_freshness")).get("items")), ("component", "status", "as_of", "age_hours")),
        {"name": "Metrics", "rows": [["Metric", "Value"], *([key, _xlsx_value(value)] for key, value in sorted(metrics.items()))]},
    ]
    target = Path(path)
    write_xlsx(sheets, target)
    return target


__all__ = [
    "MATERIAL_PRIORITIES",
    "MAX_ATTENTION_ITEMS",
    "PRIVATE_KEYS",
    "PUBLIC_EUR_KEYS",
    "STALE_STATUSES",
    "WITHHELD_VALUATION_STATUSES",
    "export_xlsx",
    "is_private_key",
    "is_withheld_valuation",
    "public_report",
    "render_detailed_markdown",
    "render_executive_markdown",
    "render_executive_text",
    "render_metrics_text",
    "render_report_json",
]
