"""Investor-first offline HTML view; canonical Markdown remains the audit source."""

from __future__ import annotations

import html
import math
from datetime import datetime
from typing import Any

from ..coercion import to_float
from ..formatting import format_number, format_ratio_percent
from ..reporting.markdown_html import (
    render_interactive_markdown_html,
    render_markdown_fragment,
    split_markdown_sections,
)
from .investor_holdings import render_holdings, render_weights
from .investor_visuals import INVESTOR_STYLE, render_investor_exposure

__all__ = ["render_integrated_html"]


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _label(value: Any) -> str:
    return str(value or "Not available").replace("_", " ").capitalize()


def _percent(value: Any) -> str:
    number = to_float(value)
    return format_ratio_percent(number) if number is not None else "Not available"


def _money(value: Any) -> str:
    number = to_float(value)
    return format_number(number, 2) if number is not None else "Not available"


def _paragraph(text: Any) -> str:
    return f"<p>{_esc(text)}</p>"


def _list(items) -> str:
    rows = "".join(f"<li>{_esc(item)}</li>" for item in items if item)
    return f"<ul>{rows}</ul>" if rows else ""


def _card(label: str, value: str, sub: str) -> str:
    return (
        '<div class="card">'
        f'<div class="label">{_esc(label)}</div><div class="value">{_esc(value)}</div>'
        f'<div class="sub">{_esc(sub)}</div></div>'
    )


def _report_timestamp(value: Any) -> str:
    if isinstance(value, str) and "T" in value:
        try:
            timestamp = datetime.fromisoformat(value)
        except ValueError:
            pass
        else:
            if timestamp.utcoffset() is not None:
                timezone = "UTC" if timestamp.utcoffset().total_seconds() == 0 else timestamp.strftime("%z")
                clock = timestamp.strftime("%Y-%m-%d %H:%M:%S")
                return f'<time datetime="{_esc(value)}">{clock} {timezone}</time>'
    return "Not recorded"


def _render_header(report: dict, integrated: dict) -> str:
    summary = integrated.get("executive_summary") or {}
    currency = report.get("base_currency") or ""
    generated_at = (integrated.get("reproducibility") or {}).get("generated_at_utc")
    subtitle = (
        f'<p class="subtitle">Report generated <strong>{_report_timestamp(generated_at)}</strong> · '
        f'Portfolio as of <strong>{_esc(report.get("as_of") or "Not recorded")}</strong>'
        f' · Base currency <strong>{_esc(currency or "Not recorded")}</strong></p>'
    )
    return subtitle + '<div class="cards">' + "".join([
        _card("Portfolio value", _money(summary.get("nav")), f"Net asset value · {currency}"),
        _card("Available cash", _money(summary.get("available_cash")), f"Cash available to invest · {currency}"),
        _card("Restricted or locked", _money(summary.get("restricted_or_locked_value")), f"Not available to invest · {currency}"),
    ]) + "</div>"


def _decision(integrated: dict) -> str:
    summary = integrated.get("executive_summary") or {}
    rec = integrated.get("recommendation") or {}
    selection = rec.get("selection") or summary.get("counterfactual_selection")
    status = str(rec.get("status") or summary.get("counterfactual_status") or "")
    active = (
        bool(selection) and selection not in {"do_nothing", "wait", "deferred_pending_research"}
        and status in {"selected", "recommended"} and rec.get("authoritative_recommendation_eligible") is not False
    )
    if status.startswith("withheld"):
        message = "No active rebalance recommended"
    elif selection == "do_nothing":
        message = "Keep current holdings"
    elif active:
        message = f"Rebalance selected for review: {_label(selection)}"
    else:
        message = "No confirmed rebalance recommendation"
    reason = rec.get("reason")
    content = (
        f'<div class="banner{" info" if active else ""}"><strong>{_esc(message)}</strong>'
        + (_paragraph(reason) if reason else "")
        + "</div>"
    )
    actions = _list(summary.get("next_actions") or [])
    return content + ("<h3>What to do next</h3>" + actions if actions else "")


def _source_breakdown(integrated: dict, currency: str) -> str:
    rows = (integrated.get("portfolio_sources") or {}).get("sources") or []
    if not rows:
        return _paragraph("No broker-level breakdown was recorded.")
    items = []
    for row in rows:
        label = row.get("label") or row.get("source") or "Broker"
        share = to_float(row.get("share_of_combined_nav"))
        meter = (
            f'<meter min="0" max="1" value="{share}" aria-label="{_esc(label)} share of portfolio value"></meter>'
            if share is not None and math.isfinite(share) and 0 <= share <= 1 else ""
        )
        reconciliation = row.get("reconciliation_status")
        warning = _paragraph(f"Broker balance check: {_label(reconciliation)}.") if reconciliation in {"fail", "failed", "mismatch", "discrepancy"} else ""
        items.append(
            f'<li><div><strong>{_esc(label)}</strong> <span>{_esc(_percent(share))} of portfolio value</span></div>'
            f'<div>{_esc(_money(row.get("nav")))} {_esc(currency)} · '
            f'{_esc(_money(row.get("available_cash")))} {_esc(currency)} available cash</div>{meter}{warning}</li>'
        )
    return '<ul class="broker-breakdown">' + "".join(items) + "</ul>"


def _compact_table(headers: tuple[str, ...], rows: list[tuple], *, highlight: int, numeric: tuple[int, ...]) -> str:
    columns = "".join(
        f'<th scope="col" class="sortable" aria-sort="none"><button type="button" class="sort-btn">{_esc(h)}</button></th>'
        for h in headers
    )
    data = "".join(
        "<tr>" + "".join(
            f'<td class="{"primary-cell " if index == highlight else ""}{"num" if index in numeric else ""}">{_esc(cell)}</td>'
            for index, cell in enumerate(row)
        ) + "</tr>"
        for row in rows
    )
    return f'<div class="table-wrap" tabindex="0" role="region" aria-label="{_esc(headers[highlight])} table"><table><thead><tr>{columns}</tr></thead><tbody>{data}</tbody></table></div>'


def _valuations(integrated: dict, assessments: dict) -> str:
    valuation_rows = (integrated.get("valuation") or {}).get("rows") or []
    published = [r for r in valuation_rows if r.get("publishable") is True and not r.get("withheld") and r.get("base_value_per_share") is not None]
    if not published:
        return _paragraph("No company valuation met the threshold for publication. An unpublished estimate is not a zero valuation.")
    rows = []
    for row in published:
        assessment = assessments.get(row.get("issuer_id")) or {}
        price_date = ((assessment.get("components") or {}).get("listing_price") or {}).get("as_of")
        value_ccy, price_ccy = row.get("valuation_currency"), row.get("market_price_currency")
        comparable = bool(value_ccy and price_ccy and value_ccy == price_ccy)
        currencies = (value_ccy if comparable else f"{value_ccy or 'Unknown'} / {price_ccy or 'Unknown'}")
        rows.append((
            row.get("ticker") or row.get("issuer_id") or "Not available",
            assessment.get("analysis_ticker") or "Not recorded",
            _money(row.get("base_value_per_share")), _money(row.get("market_price")),
            str(price_date).split("T", 1)[0] if price_date else "Not recorded",
            currencies, _percent(row.get("upside_to_base")) if comparable else "Not comparable",
            _label((row.get("uncertainty") or {}).get("confidence_label")),
        ))
    note = (
        "Only published estimates are shown. Values and market prices refer to the researched listing, which may differ from the listing you hold. "
        "Upside or downside is shown only when the two amounts use the same currency."
    )
    return _paragraph(note) + _compact_table(
        ("Holding", "Research ticker", "Estimated value per share", "Market price", "Price as of", "Currency (value / price)", "Upside / downside", "Confidence"),
        rows, highlight=6, numeric=(2, 3, 6),
    )


def _return_outlook(integrated: dict) -> str:
    expected = integrated.get("expected_returns") or {}
    rows = [
        row for row in expected.get("rows") or []
        if row.get("company_specific") is True and row.get("point_estimate_publishable") is True
        and not row.get("withheld") and row.get("expected_return_annual") is not None
    ]
    note = "Market-wide assumptions are not company forecasts. Missing estimates are not treated as zero."
    if not rows:
        return _paragraph("No company-specific expected returns met the threshold for publication. " + note)
    return _paragraph("These are conditional estimates, not promises. " + note) + _compact_table(
        ("Security", "Annual estimate", "Downside", "Upside", "Return basis", "Horizon (years)"),
        [(
            r.get("ticker") or r.get("issuer_id") or "Not available",
            _percent(r.get("expected_return_annual")), _percent(r.get("downside")),
            _percent(r.get("upside")), _label(r.get("canonical_return_basis") or r.get("return_basis")), r.get("horizon_years") or "Not available",
        ) for r in rows], highlight=1, numeric=(1, 2, 3, 5),
    )


def _risk(integrated: dict) -> str:
    risk = integrated.get("risk") or {}
    stress = integrated.get("stress") or {}
    covariance = risk.get("covariance") or {}
    status = covariance.get("status")
    if not status or status == "unavailable":
        overview = "There was not enough usable market data to estimate how holdings move together. This does not imply low risk."
    else:
        overview = f"Model for how holdings move together: {_label(status)}. Check the detailed risk evidence before relying on model estimates."
    def stress_percent(value):
        # Stress reports store percentages (e.g. 4.2), not NAV fractions.
        number = to_float(value)
        return f"{number:.2f}%" if number is not None else "Not available"

    scenarios = [
        (row.get("label") or name, stress_percent(row.get("loss_pct_nav")), stress_percent(row.get("unresolved_exposure_pct_nav")))
        for name, row in (stress.get("scenarios") or {}).items() if row.get("applicable") is not False
    ]
    if not scenarios:
        reason = stress.get("reason")
        return _paragraph(overview) + _paragraph("No applicable portfolio stress-test results were reported." + (f" {reason}" if reason else ""))
    return _paragraph(overview) + _compact_table(
        ("Stress scenario", "Loss (% of portfolio)", "Exposure not modeled (% of portfolio)"),
        scenarios, highlight=1, numeric=(1, 2),
    )


def _implementation(integrated: dict) -> str:
    tx = integrated.get("transactions") or {}
    trades = tx.get("trades") or []
    unfunded = len(tx.get("unfunded_buys") or [])
    rejected = len(tx.get("rejected") or [])
    exceptions = _paragraph(f"{unfunded} simulated buy(s) lack funding; {rejected} proposed order(s) were rejected.") if unfunded or rejected else ""
    if not trades:
        return _paragraph("No trades are proposed in this report." if tx.get("status") == "no_action" else "No simulated trades were recorded.") + exceptions + _list(tx.get("warnings") or [])
    costs = (tx.get("costs") or {}).get("total_base")
    return _paragraph(f"{len(trades)} simulated trade(s); none executed by this report. Recorded costs in the portfolio currency: {_money(costs)}.") + exceptions + _list(tx.get("warnings") or [])


def _limitations(integrated: dict) -> str:
    rows = [item for item in integrated.get("limitations") or [] if not str(item).startswith("Missing coverage root cause")]
    return _list(rows) or _paragraph("No additional limitations were recorded. This does not guarantee data completeness.")


def _detail(title: str, markdown: str, *, audit: bool = False) -> str:
    cls = "report-detail technical-detail" if audit else "report-detail"
    return f'<details class="{cls}"><summary>{_esc(title)}</summary>{render_markdown_fragment(markdown)}</details>'


_PRESENTATION_STYLE = """
.report-detail { margin-top: 1rem; border-top: 1px solid var(--line); padding-top: .65rem; }
.report-detail summary { cursor: pointer; color: var(--blue); font-weight: 600; }
.report-detail summary:focus-visible { outline: 2px solid var(--blue); outline-offset: 3px; }
.technical-detail { padding-inline: .5rem; }
.broker-breakdown { padding: 0; display: grid; gap: .75rem; grid-template-columns: repeat(auto-fit, minmax(min(100%, 16rem), 1fr)); }
.broker-breakdown li { list-style: none; padding: .85rem 1rem; background: var(--card); border-radius: var(--radius); }
.broker-breakdown span { display: block; color: var(--muted); font-size: .9em; }
.broker-breakdown meter { width: 100%; }
"""


def render_integrated_html(report: dict, *, link_base_dir=None) -> str:
    """Keep the investor view concise without dropping canonical report evidence."""
    from .integrated import _make_research_href_resolver, render_integrated_markdown  # pylint: disable=import-outside-toplevel

    integrated = report.get("integrated") or {}
    currency = report.get("base_currency") or ""
    canonical = render_integrated_markdown(report, link_base_dir=link_base_dir, include_diagrams=False)
    _, sections = split_markdown_sections(canonical)
    source_sections = {heading.split(".", 1)[0]: (heading, "\n".join(lines).strip()) for heading, lines in sections}
    panels: dict[str, str] = {}

    def add(title: str, body: str, *section_numbers: str) -> None:
        details = "".join(_detail(*source_sections.pop(number)) for number in section_numbers if number in source_sections)
        panels[title] = body + details

    add("Investment decision", _decision(integrated))
    add("Where your money is held", _source_breakdown(integrated, currency), "3")
    exposure = render_investor_exposure(integrated, currency)
    add("Shared economic exposures", exposure or _paragraph("There is not enough mapped exposure data to draw a chart."), "9", "10")
    add("Holdings and research", render_holdings(report, research_href=_make_research_href_resolver(integrated, link_base_dir)))
    add("Proposed weight changes", render_weights(report), "19")
    assessments = {row.get("issuer_id"): row for row in report.get("security_assessments") or []}
    add("Valuation and return outlook", _valuations(integrated, assessments) + "<h3>Expected returns</h3>" + _return_outlook(integrated), "11", "12", "13")
    add("Portfolio risk and stress tests", _risk(integrated), "14", "15")
    add("Implementation and limits", _implementation(integrated) + _limitations(integrated), "16", "20")
    panels["Technical appendix"] = (
        _paragraph("Expand a section to inspect the underlying inputs, research checks, and decision trail.")
        + "".join(_detail(heading, body, audit=True) for heading, body in source_sections.values())
    )

    return render_interactive_markdown_html(
        "\n\n".join(f"## {title}" for title in panels),
        title=f"Integrated portfolio analysis — {report.get('portfolio_id') or 'default'}",
        header_html=_render_header(report, integrated),
        section_extras=panels,
        extra_css=INVESTOR_STYLE + _PRESENTATION_STYLE,
    )
