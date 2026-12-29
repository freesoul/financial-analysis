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
    return format_number(to_float(value), 2)


def _card(label: str, value: Any, sub: str = "") -> str:
    sub_html = f'<div class="sub">{_esc(sub)}</div>' if sub else ""
    return (
        '<div class="card">'
        f'<div class="label">{_esc(label)}</div>'
        f'<div class="value">{_esc(value)}</div>'
        f"{sub_html}"
        "</div>"
    )


def _coverage_card_sub(coverage: dict) -> str:
    """WP0 header sublabel: published/diagnostic/decision-ready counts are
    separate from available/planned execution counts (same stage summary as
    the coverage funnel section)."""
    stage_summary = coverage.get("outcome_stage_summary") if isinstance(coverage.get("outcome_stage_summary"), dict) else {}
    stages = stage_summary.get("stages") if isinstance(stage_summary.get("stages"), dict) else {}

    def _count(key):
        row = stages.get(key)
        return row.get("issuers") if isinstance(row, dict) else None

    published = _count("published_valuation")
    if published is not None:
        diagnostic = _count("diagnostic_valuation")
        decision_ready = _count("decision_ready")
        return (
            f"available / planned issuers · published {published} · "
            f"diagnostic {diagnostic if diagnostic is not None else 'n/a'} · "
            f"decision-ready {decision_ready if decision_ready is not None else 'n/a'}"
        )
    return "available / planned issuers"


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
            _coverage_card_sub(coverage),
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


def _factor_rows_for_diagram(integrated: dict):
    """Return usable factor-exposure data for the §9 diagram, or ``None``.

    A factors-by-id mapping is passed through unchanged (the diagram helper
    accepts both a mapping and a sequence of mappings); a list/tuple is
    filtered to mapping rows only.  Malformed sources yield ``None`` so the
    figure is safely skipped instead of raising (e.g. ``.sort()``/slicing a
    mapping, or ``.get`` on a non-mapping row).
    """
    from collections.abc import Mapping as _Mapping

    econ = integrated.get("economic_exposure") or {}
    factors = econ.get("factors") if isinstance(econ, dict) else None
    sources = [
        factors.get("factor_exposure_rows") if isinstance(factors, dict) else None,
        econ.get("factor_exposure_rows") if isinstance(econ, dict) else None,
        integrated.get("factor_exposure_rows"),
    ]
    for source in sources:
        if isinstance(source, _Mapping):
            if source:
                return source
            continue
        if isinstance(source, (list, tuple)):
            rows = [row for row in source if isinstance(row, _Mapping)]
            if rows:
                return rows
            continue
        # Malformed source (str/int/...): skip it, try the next location.
    return None


def render_integrated_html(report: dict, *, link_base_dir=None) -> str:
    """Render the integrated portfolio report as a standalone interactive HTML page.

    Markdown is rendered without Mermaid fences (``include_diagrams=False``);
    the portfolio exposure diagram is injected into §9 as a native-SVG
    figure via ``section_extras`` instead, keeping the page offline with no
    external JavaScript or CDN.
    """
    from .integrated import render_integrated_markdown  # pylint: disable=import-outside-toplevel

    portfolio_id = report.get("portfolio_id") or "default"
    title = f"Integrated portfolio analysis — {portfolio_id}"
    markdown = render_integrated_markdown(report, link_base_dir=link_base_dir, include_diagrams=False)
    integrated = report.get("integrated") or {}
    factor_rows = _factor_rows_for_diagram(integrated if isinstance(integrated, dict) else {})
    figure_html = ""
    if factor_rows is not None:
        try:
            from ..reporting.dependency_diagram import render_exposure_figure  # pylint: disable=import-outside-toplevel

            figure_html = render_exposure_figure(factor_rows, base_currency=report.get("base_currency")) or ""
        except Exception:  # pylint: disable=broad-except
            figure_html = ""
    section_extras = {"9. Economic exposure and dependency graph": figure_html} if figure_html else None
    return render_interactive_markdown_html(
        markdown,
        title=title,
        header_html=_render_header(report),
        include_intro=False,
        section_extras=section_extras,
    )
