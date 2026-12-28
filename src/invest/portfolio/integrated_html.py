"""Standalone interactive HTML renderer for the integrated portfolio report.

Builds the browser-openable report from the canonical integrated report object:
the section bodies come from the same Markdown renderer used for the Markdown
output, while the header surfaces key portfolio metrics and the interactive
renderer adds navigation, filtering, collapse controls and sortable tables.
The document is self-contained (inline CSS/JS only, works from ``file://``) and
uses only the standard library.
"""

from __future__ import annotations

import html
from typing import Any

from ..coercion import to_float
from ..formatting import format_number, format_ratio_percent
from ..reporting.markdown_html import render_interactive_markdown_html

__all__ = ["render_integrated_html"]


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _nav(value: Any) -> str:
    number = to_float(value)
    return "n/a" if number is None else format_number(number, 2)


def _card(label: str, value: Any, sub: str = "") -> str:
    sub_html = f'<div class="sub">{_esc(sub)}</div>' if sub else ""
    return (
        '<div class="card">'
        f'<div class="label">{_esc(label)}</div>'
        f'<div class="value">{_esc(value)}</div>'
        f"{sub_html}"
        "</div>"
    )


def _render_header(report: dict) -> str:
    integrated = report.get("integrated") or {}
    summary = integrated.get("executive_summary") or {}
    recommendation = integrated.get("recommendation") or {}
    coverage = summary.get("coverage") or {}
    currency = report.get("base_currency") or ""

    subtitle = (
        f'<p class="subtitle">As of <strong>{_esc(report.get("as_of"))}</strong> · '
        f"Base currency <strong>{_esc(currency)}</strong> · "
        f'Status <strong>{_esc(report.get("status"))}</strong></p>'
    )
    sources_block = integrated.get("portfolio_sources") or {}
    source_rows = [row for row in (sources_block.get("sources") or []) if isinstance(row, dict)]
    source_labels = ", ".join(str(row.get("label") or row.get("source")) for row in source_rows if (row.get("label") or row.get("source")))
    combined_nav_label = "Combined NAV" if len(source_rows) > 1 else "NAV"
    combined_nav_sub = f"{currency} · {source_labels}" if source_labels else currency
    cards = [
        _card(combined_nav_label, _nav(summary.get("nav")), combined_nav_sub),
    ]
    if len(source_rows) > 1:
        for row in source_rows:
            share = to_float(row.get("share_of_combined_nav"))
            share_text = f"{format_ratio_percent(share)} of combined NAV" if share is not None else "source NAV"
            cards.append(_card(f"{row.get('label') or row.get('source')} NAV", _nav(row.get("nav")), share_text))
    cards += [
        _card("Available cash", _nav(summary.get("available_cash")), "deployable cash"),
        _card("Restricted / locked", _nav(summary.get("restricted_or_locked_value")), "preserved, not spendable"),
        _card(
            "Recommendation",
            summary.get("counterfactual_selection") or "n/a",
            f"{summary.get('counterfactual_status') or ''} · {summary.get('counterfactual_reason_code') or ''}".strip(" ·"),
        ),
        _card(
            "Research coverage",
            f"{coverage.get('research_available', 'n/a')} / {coverage.get('research_plan_issuers', 'n/a')}",
            "available / planned issuers",
        ),
        _card(
            "Authoritative eligible",
            summary.get("authoritative_recommendation_eligible"),
            f"feasibility: {summary.get('feasibility_status') or 'n/a'} · mandate feasible: {summary.get('mandate_feasible')}",
        ),
    ]
    reason = recommendation.get("reason") or ""
    status = str(recommendation.get("status") or summary.get("counterfactual_status") or "")
    banner = ""
    if reason:
        banner_class = "info" if status == "selected" else ""
        banner = (
            f'<div class="banner {banner_class}">' if banner_class else '<div class="banner">'
        ) + (
            f"<strong>Recommendation:</strong> {_esc(recommendation.get('selection') or summary.get('counterfactual_selection') or 'n/a')}"
            f" — {_esc(status or 'n/a')}. {_esc(reason)}</div>"
        )
    return subtitle + '<div class="cards">' + "".join(cards) + "</div>" + banner


def render_integrated_html(report: dict) -> str:
    """Render the integrated portfolio report as a standalone interactive HTML page."""
    from .integrated import render_integrated_markdown  # pylint: disable=import-outside-toplevel

    portfolio_id = report.get("portfolio_id") or "default"
    title = f"Integrated portfolio analysis — {portfolio_id}"
    markdown = render_integrated_markdown(report)
    return render_interactive_markdown_html(
        markdown,
        title=title,
        header_html=_render_header(report),
        include_intro=False,
    )
