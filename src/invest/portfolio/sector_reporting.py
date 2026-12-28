"""Sector exposure and direct-holding concentration for the integrated portfolio report.

The integrated report's strategic-groups section previously exposed only the raw
economic-factor concentration payload.  This module adds a human-readable,
deterministic analysis of:

* direct sector exposure (market value, % NAV, % invested positions, position count,
  largest holdings and classification coverage);
* concentration across positions, issuers and sectors (HHI, effective count, top-N
  shares);
* a compact JSON-friendly payload stored under
  ``integrated.strategic_groups.sector_analysis``.

Fund look-through is deliberately not applied here: direct holding exposure is what
the investor owns, and the existing fund look-through remains a separate exposure
view that is never added to NAV.  Unclassified holdings stay explicit ``Unknown``;
company-research sector evidence is used only when it is available in the already
executed analyses (no new acquisition or AI call).
"""

from __future__ import annotations

from typing import Any

from ..coercion import to_float
from ..formatting import format_number, format_ratio_percent
from ..markdown import markdown_table
from .classification import SECTORS

__all__ = ["build_sector_analysis", "render_sector_analysis"]

_SECTOR_ALIASES = {
    "consumer defensive": "Consumer Staples",
    "consumer staples": "Consumer Staples",
    "consumer cyclical": "Consumer Discretionary",
    "consumer discretionary": "Consumer Discretionary",
    "healthcare": "Health Care",
    "health care": "Health Care",
    "real estate": "Real Estate",
    "real estate investment trusts": "Real Estate",
    "financial services": "Financials",
    "financials": "Financials",
    "basic materials": "Materials",
    "materials": "Materials",
    "mining": "Materials",
    "information technology": "Technology",
    "technology": "Technology",
    "communication services": "Communication Services",
    "industrials": "Industrials",
    "energy": "Energy",
    "utilities": "Utilities",
    "commodities": "Commodities",
    "cash & money market": "Cash & Money Market",
    "funds & etfs": "Funds & ETFs",
    "digital assets": "Digital Assets",
}
_SECTOR_LOOKUP = {sector.casefold(): sector for sector in SECTORS}


def _number(value: Any) -> float | None:
    return to_float(value)


def _normalize_sector(value: Any) -> str:
    text = str(value or "").strip()
    if not text or text.casefold() in {"unknown", "n/a", "none", "unclassified", "ambiguous"}:
        return "Unknown"
    canonical = _SECTOR_LOOKUP.get(text.casefold())
    if canonical:
        return canonical
    alias = _SECTOR_ALIASES.get(text.casefold())
    if alias:
        return alias
    return text


def _analysis_sector(analysis: dict | None) -> str | None:
    """Return a sector from an already-executed company analysis record, if evidenced."""
    if not isinstance(analysis, dict):
        return None
    candidates = [analysis.get("sector")]
    for container in ("market", "profile", "identity", "classification", "economic_classification"):
        row = analysis.get(container)
        if isinstance(row, dict):
            candidates.append(row.get("sector"))
    for candidate in candidates:
        sector = _normalize_sector(candidate)
        if sector != "Unknown":
            return sector
    return None


def _analysis_country(analysis: dict | None) -> str | None:
    if not isinstance(analysis, dict):
        return None
    candidates = []
    for container in ("market", "profile", "identity"):
        row = analysis.get(container)
        if isinstance(row, dict):
            candidates.append(row.get("country"))
    for candidate in candidates:
        text = str(candidate or "").strip()
        if text and text.casefold() not in {"unknown", "n/a", "none"}:
            return text
    return None


def _analysis_lookup(keys: list[Any], analysis_map: dict | None) -> dict | None:
    if not isinstance(analysis_map, dict) or not analysis_map:
        return None
    normalised = {str(key).upper(): value for key, value in analysis_map.items() if value is not None}
    for key in keys:
        if key is None:
            continue
        text = str(key).strip()
        if not text:
            continue
        if text.upper() in normalised:
            return normalised[text.upper()]
        if ":" in text:
            suffix = text.split(":", 1)[1].strip()
            if suffix and suffix.upper() in normalised:
                return normalised[suffix.upper()]
    return None


def _holding_label(issuer_id: str | None, ticker: Any, name: Any) -> str:
    ticker_text = str(ticker or "").strip()
    name_text = str(name or "").strip()
    if name_text and ticker_text and name_text.upper() != ticker_text.upper():
        return f"{name_text} ({ticker_text})"
    return name_text or ticker_text or str(issuer_id or "Unclassified")


def _hhi(weights: list[float]) -> dict[str, Any]:
    positive = [float(weight) for weight in weights if weight is not None and float(weight) > 0]
    total = sum(positive)
    if total <= 0:
        return {
            "hhi": None,
            "effective_count": None,
            "top_1_weight": None,
            "top_3_weight": None,
            "top_5_weight": None,
            "top_10_weight": None,
        }
    normalized = sorted((weight / total for weight in positive), reverse=True)
    hhi = sum(weight * weight for weight in normalized)
    return {
        "hhi": round(hhi, 6),
        "effective_count": round(1.0 / hhi, 4) if hhi > 0 else None,
        "top_1_weight": round(normalized[0], 6),
        "top_3_weight": round(sum(normalized[:3]), 6),
        "top_5_weight": round(sum(normalized[:5]), 6),
        "top_10_weight": round(sum(normalized[:10]), 6),
    }


def _holdings_from_base_summary(
    decision_report: dict | None,
    computed: dict,
    analysis_map: dict | None,
) -> tuple[list[dict], float, float]:
    """Build per-holding rows from the resolved decision-engine base when available."""
    report = decision_report or {}
    base_summary = ((report.get("portfolio_construction") or {}).get("base_summary")) or {}
    current_weights = base_summary.get("current_weights") or {}
    metadata = base_summary.get("metadata") or {}
    assessments = {
        str(row.get("issuer_id")): row
        for row in (report.get("security_assessments") or [])
        if isinstance(row, dict) and row.get("issuer_id")
    }
    nav = _number(base_summary.get("nav")) or _number((computed.get("totals") or {}).get("total_net_assets")) or 0.0
    holdings: list[dict] = []
    for asset_id, raw_weight in current_weights.items():
        weight = _number(raw_weight)
        if weight is None or weight <= 0:
            continue
        meta = metadata.get(asset_id) if isinstance(metadata.get(asset_id), dict) else {}
        issuer_id = str(meta.get("issuer_id") or "").strip()
        if not issuer_id:
            issuer_id = str(asset_id).split(":", 1)[1] if ":" in str(asset_id) else str(asset_id)
        assessment = assessments.get(issuer_id) or {}
        ticker = assessment.get("ticker") or meta.get("symbol")
        name = assessment.get("issuer_name") or meta.get("name")
        analysis = _analysis_lookup(
            [issuer_id, asset_id, ticker, name, assessment.get("ticker"), assessment.get("issuer_name")],
            analysis_map,
        )
        sector = _normalize_sector(meta.get("sector"))
        if sector == "Unknown":
            sector = _analysis_sector(analysis) or "Unknown"
        country = str(meta.get("country") or "").strip() or None
        if not country or country.casefold() == "unknown":
            country = _analysis_country(analysis) or "Unknown"
        holdings.append(
            {
                "asset_id": str(asset_id),
                "issuer_id": issuer_id,
                "ticker": ticker,
                "name": name,
                "label": _holding_label(issuer_id, ticker, name),
                "sector": sector,
                "country": country,
                "asset_class": meta.get("asset_class"),
                "weight_of_nav": weight,
                "market_value_base": weight * nav if nav else None,
            }
        )
    return holdings, nav, len(current_weights)


def _holdings_from_positions(
    computed: dict,
    analysis_map: dict | None,
) -> tuple[list[dict], float, float]:
    """Fallback: aggregate computed positions when the decision base summary is absent."""
    positions = [row for row in (computed.get("positions") or []) if isinstance(row, dict)]
    nav = _number((computed.get("totals") or {}).get("total_net_assets")) or 0.0
    grouped: dict[str, dict] = {}
    for position in positions:
        value = _number(position.get("market_value_base"))
        if value is None or value <= 0:
            continue
        issuer_id = str(position.get("issuer_id") or "").strip()
        symbol = str(position.get("symbol") or "").strip()
        name = str(position.get("name") or "").strip()
        key = issuer_id or symbol.upper() or name or str(position.get("instrument_id") or position.get("listing_id"))
        analysis = _analysis_lookup(
            [
                issuer_id,
                symbol,
                position.get("ticker"),
                name,
                position.get("instrument_id"),
                position.get("listing_id"),
            ],
            analysis_map,
        )
        sector = _normalize_sector(position.get("sector"))
        if sector == "Unknown":
            sector = _analysis_sector(analysis) or "Unknown"
        country = str(position.get("country") or "").strip() or None
        if not country or country.casefold() == "unknown":
            country = _analysis_country(analysis) or "Unknown"
        holder = grouped.setdefault(
            key,
            {
                "asset_id": key,
                "issuer_id": issuer_id or symbol or name or key,
                "ticker": symbol or None,
                "name": name or None,
                "label": _holding_label(issuer_id or symbol or name, symbol, name),
                "sector": sector,
                "country": country,
                "asset_class": position.get("asset_class"),
                "market_value_base": 0.0,
                "weight_of_nav": 0.0,
                "positions_count": 0,
            },
        )
        holder["market_value_base"] = float(holder.get("market_value_base") or 0.0) + value
        holder["weight_of_nav"] = float(holder.get("weight_of_nav") or 0.0) + (value / nav if nav else 0.0)
        holder["positions_count"] = int(holder.get("positions_count") or 0) + 1
    return list(grouped.values()), nav, len(positions)


def build_sector_analysis(
    *,
    computed: dict,
    decision_report: dict | None = None,
    analysis_map: dict | None = None,
) -> dict:
    """Compute direct sector exposure and holding/issuer/sector concentration."""
    holdings, nav, source_positions = _holdings_from_base_summary(decision_report, computed, analysis_map)
    if not holdings:
        holdings, nav, source_positions = _holdings_from_positions(computed, analysis_map)
    holdings = [row for row in holdings if (row.get("weight_of_nav") or 0.0) > 0]
    if nav <= 0:
        nav = _number((computed.get("totals") or {}).get("total_net_assets")) or 0.0
    position_weight = sum(float(row.get("weight_of_nav") or 0.0) for row in holdings)
    if position_weight > 0 and any(row.get("market_value_base") is None for row in holdings) and nav:
        for row in holdings:
            row["market_value_base"] = float(row.get("weight_of_nav") or 0.0) * nav

    # Sector aggregation.
    sector_buckets: dict[str, dict] = {}
    for row in holdings:
        sector = row.get("sector") or "Unknown"
        bucket = sector_buckets.setdefault(
            sector,
            {
                "sector": sector,
                "market_value_base": 0.0,
                "weight_of_nav": 0.0,
                "positions_count": 0,
                "holdings": [],
            },
        )
        bucket["market_value_base"] += float(row.get("market_value_base") or 0.0)
        bucket["weight_of_nav"] += float(row.get("weight_of_nav") or 0.0)
        bucket["positions_count"] += 1
        bucket["holdings"].append(row)

    sector_rows = []
    for bucket in sector_buckets.values():
        ordered = sorted(bucket.pop("holdings"), key=lambda item: float(item.get("weight_of_nav") or 0.0), reverse=True)
        bucket["weight_of_invested"] = bucket["weight_of_nav"] / position_weight if position_weight else None
        bucket["top_holdings"] = [
            {
                "label": row.get("label"),
                "issuer_id": row.get("issuer_id"),
                "ticker": row.get("ticker"),
                "weight_of_nav": round(float(row.get("weight_of_nav") or 0.0), 6),
                "market_value_base": round(float(row.get("market_value_base") or 0.0), 2) if row.get("market_value_base") is not None else None,
            }
            for row in ordered[:5]
        ]
        bucket["market_value_base"] = round(bucket["market_value_base"], 2)
        bucket["weight_of_nav"] = round(bucket["weight_of_nav"], 6)
        sector_rows.append(bucket)
    sector_rows.sort(key=lambda item: float(item.get("weight_of_nav") or 0.0), reverse=True)

    # Issuer aggregation.
    issuer_buckets: dict[str, dict] = {}
    for row in holdings:
        issuer_key = str(row.get("issuer_id") or row.get("label") or "Unknown")
        bucket = issuer_buckets.setdefault(
            issuer_key,
            {
                "issuer_id": row.get("issuer_id") or issuer_key,
                "ticker": row.get("ticker"),
                "label": row.get("label"),
                "sector": row.get("sector"),
                "asset_class": row.get("asset_class"),
                "market_value_base": 0.0,
                "weight_of_nav": 0.0,
                "positions_count": 0,
            },
        )
        bucket["market_value_base"] += float(row.get("market_value_base") or 0.0)
        bucket["weight_of_nav"] += float(row.get("weight_of_nav") or 0.0)
        bucket["positions_count"] += 1
    issuer_rows = []
    for bucket in issuer_buckets.values():
        bucket["market_value_base"] = round(bucket["market_value_base"], 2)
        bucket["weight_of_nav"] = round(bucket["weight_of_nav"], 6)
        bucket["weight_of_invested"] = bucket["weight_of_nav"] / position_weight if position_weight else None
        issuer_rows.append(bucket)
    issuer_rows.sort(key=lambda item: float(item.get("weight_of_nav") or 0.0), reverse=True)

    # Position rows (largest first).
    position_rows = sorted(holdings, key=lambda item: float(item.get("weight_of_nav") or 0.0), reverse=True)
    for row in position_rows:
        row["weight_of_invested"] = row["weight_of_nav"] / position_weight if position_weight else None

    position_metrics = _hhi([row["weight_of_nav"] for row in position_rows])
    issuer_metrics = _hhi([row["weight_of_nav"] for row in issuer_rows])
    sector_metrics = _hhi([row["weight_of_nav"] for row in sector_rows])

    classified_weight = sum(row["weight_of_nav"] for row in holdings if (row.get("sector") or "Unknown") != "Unknown")
    unknown_weight = position_weight - classified_weight
    return {
        "basis": "Direct holdings only (fund look-through not applied); weights are fractions of total NAV; HHI uses invested positions as denominator.",
        "nav": round(nav, 2) if nav else None,
        "source_positions": source_positions,
        "position_count": len(holdings),
        "invested_weight_of_nav": round(position_weight, 6),
        "cash_or_unallocated_weight_of_nav": round(max(0.0, 1.0 - position_weight), 6) if nav else None,
        "classification": {
            "classified_weight_of_nav": round(classified_weight, 6),
            "unclassified_weight_of_nav": round(max(0.0, unknown_weight), 6),
            "classified_positions": sum(1 for row in holdings if (row.get("sector") or "Unknown") != "Unknown"),
            "unclassified_positions": sum(1 for row in holdings if (row.get("sector") or "Unknown") == "Unknown"),
            "sector_count": len([row for row in sector_rows if row.get("sector") != "Unknown"]),
            "sector_bucket_count": len(sector_rows),
        },
        "sector_exposure": sector_rows,
        "concentration": {
            "position": {
                **position_metrics,
                "top_positions": [
                    {
                        "label": row.get("label"),
                        "issuer_id": row.get("issuer_id"),
                        "sector": row.get("sector"),
                        "weight_of_nav": round(float(row.get("weight_of_nav") or 0.0), 6),
                        "weight_of_invested": round(float(row.get("weight_of_invested") or 0.0), 6),
                        "market_value_base": round(float(row.get("market_value_base") or 0.0), 2) if row.get("market_value_base") is not None else None,
                    }
                    for row in position_rows[:10]
                ],
            },
            "issuer": {
                **issuer_metrics,
                "issuer_count": len(issuer_rows),
                "top_issuers": [
                    {
                        "issuer_id": row.get("issuer_id"),
                        "label": row.get("label"),
                        "sector": row.get("sector"),
                        "weight_of_nav": round(float(row.get("weight_of_nav") or 0.0), 6),
                        "weight_of_invested": round(float(row.get("weight_of_invested") or 0.0), 6),
                        "market_value_base": row.get("market_value_base"),
                    }
                    for row in issuer_rows[:10]
                ],
            },
            "sector": {
                **sector_metrics,
                "top_sectors": [
                    {
                        "sector": row.get("sector"),
                        "weight_of_nav": row.get("weight_of_nav"),
                        "weight_of_invested": round(float(row.get("weight_of_invested") or 0.0), 6) if row.get("weight_of_invested") is not None else None,
                        "market_value_base": row.get("market_value_base"),
                    }
                    for row in sector_rows
                ],
            },
        },
    }


def _cell(value: Any, *, digits: int = 4) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return format_number(value, digits)
    return str(value)


def _pct(value: Any, *, digits: int = 2) -> str:
    number = _number(value)
    return "n/a" if number is None else format_ratio_percent(number, digits=digits)


def _table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    return markdown_table(headers, rows, formatter=_cell)


def render_sector_analysis(lines: list[str], analysis: dict | None) -> list[str]:
    """Render sector exposure and holding/issuer/sector concentration as Markdown lines."""
    if not isinstance(analysis, dict) or not analysis:
        lines += ["", "### Sector exposure and concentration", "", "Sector analysis is not available for this report."]
        return lines
    lines += ["", "### Sector exposure (direct holdings)", ""]
    basis = analysis.get("basis")
    if basis:
        lines.append(str(basis))
        lines.append("")
    sector_rows = [row for row in (analysis.get("sector_exposure") or []) if isinstance(row, dict)]
    if sector_rows:
        lines += _table(
            ["Sector", "Market value", "% NAV", "% invested", "Positions", "Largest holdings"],
            [
                [
                    row.get("sector"),
                    _cell(row.get("market_value_base"), digits=2),
                    _pct(row.get("weight_of_nav")),
                    _pct(row.get("weight_of_invested")),
                    row.get("positions_count"),
                    ", ".join(
                        f"{holding.get('label')} ({_pct(holding.get('weight_of_nav'))})"
                        for holding in (row.get("top_holdings") or [])
                        if isinstance(holding, dict)
                    )
                    or "n/a",
                ]
                for row in sector_rows
            ],
        )
    else:
        lines.append("No sector exposure rows available.")

    classification = analysis.get("classification") or {}
    lines += [
        "",
        (
            f"Classification coverage: {classification.get('classified_positions', 'n/a')} classified position(s) "
            f"({_pct(classification.get('classified_weight_of_nav'))} of NAV) and "
            f"{classification.get('unclassified_positions', 'n/a')} unclassified position(s) "
            f"({_pct(classification.get('unclassified_weight_of_nav'))} of NAV). "
            f"Invested positions cover {_pct(analysis.get('invested_weight_of_nav'))} of NAV; "
            f"cash/unallocated balances are {_pct(analysis.get('cash_or_unallocated_weight_of_nav'))} of NAV."
        ),
    ]
    if (classification.get("unclassified_positions") or 0) > 0:
        lines.append(
            "Unclassified holdings are reported as Unknown rather than assigned a guessed sector; "
            "company-research sector evidence is used only when it was available from an executed analysis."
        )

    concentration = analysis.get("concentration") or {}
    position = concentration.get("position") or {}
    issuer = concentration.get("issuer") or {}
    sector = concentration.get("sector") or {}
    issuer_rows = [row for row in (issuer.get("top_issuers") or []) if isinstance(row, dict)]
    position_rows = [row for row in (position.get("top_positions") or []) if isinstance(row, dict)]
    same_grouping = (
        len(issuer_rows) == len(position_rows)
        and all(
            str(issuer_row.get("label") or issuer_row.get("issuer_id")) == str(position_row.get("label") or position_row.get("issuer_id"))
            and round(float(issuer_row.get("weight_of_nav") or 0.0), 6) == round(float(position_row.get("weight_of_nav") or 0.0), 6)
            for issuer_row, position_row in zip(issuer_rows, position_rows, strict=True)
        )
        and issuer.get("issuer_count") == analysis.get("position_count")
    )
    lines += ["", "### Concentration", ""]
    metric_rows: list[list[Any]] = []
    if same_grouping:
        metric_rows += [
            ["Holdings/issuers considered", analysis.get("position_count")],
            ["Holding/issuer HHI", _cell(issuer.get("hhi"), digits=6)],
            ["Effective holdings/issuers", _cell(issuer.get("effective_count"), digits=2)],
            ["Top holding/issuer (% invested)", _pct(issuer.get("top_1_weight"))],
            ["Top 5 holdings/issuers (% invested)", _pct(issuer.get("top_5_weight"))],
            ["Top 10 holdings/issuers (% invested)", _pct(issuer.get("top_10_weight"))],
        ]
    else:
        metric_rows += [
            ["Positions considered", analysis.get("position_count")],
            ["Position HHI", _cell(position.get("hhi"), digits=6)],
            ["Effective positions", _cell(position.get("effective_count"), digits=2)],
            ["Top position (% invested)", _pct(position.get("top_1_weight"))],
            ["Top 5 positions (% invested)", _pct(position.get("top_5_weight"))],
            ["Top 10 positions (% invested)", _pct(position.get("top_10_weight"))],
            ["Issuers considered", issuer.get("issuer_count")],
            ["Issuer HHI", _cell(issuer.get("hhi"), digits=6)],
            ["Effective issuers", _cell(issuer.get("effective_count"), digits=2)],
            ["Top issuer (% invested)", _pct(issuer.get("top_1_weight"))],
            ["Top 5 issuers (% invested)", _pct(issuer.get("top_5_weight"))],
        ]
    metric_rows += [
        ["Classified sectors", classification.get("sector_count")],
        ["Sector buckets (including Unknown)", classification.get("sector_bucket_count")],
        ["Sector HHI (all buckets including Unknown)", _cell(sector.get("hhi"), digits=6)],
        ["Effective sectors (all buckets including Unknown)", _cell(sector.get("effective_count"), digits=2)],
        ["Top sector bucket (% invested)", _pct(sector.get("top_1_weight"))],
        ["Top 3 sector buckets (% invested)", _pct(sector.get("top_3_weight"))],
    ]
    lines += _table(["Concentration metric", "Value"], metric_rows)

    if same_grouping and issuer_rows:
        lines += ["", "#### Largest holdings (issuer-grouped)", ""]
        lines += _table(
            ["Holding/issuer", "Ticker/ID", "Sector", "Market value", "% NAV", "% invested"],
            [
                [
                    row.get("label") or row.get("issuer_id"),
                    row.get("issuer_id"),
                    row.get("sector"),
                    _cell(row.get("market_value_base"), digits=2),
                    _pct(row.get("weight_of_nav")),
                    _pct(row.get("weight_of_invested")),
                ]
                for row in issuer_rows
            ],
        )
    else:
        if issuer_rows:
            lines += ["", "#### Largest issuer exposures", ""]
            lines += _table(
                ["Issuer", "Ticker/ID", "Sector", "Market value", "% NAV", "% invested"],
                [
                    [
                        row.get("label") or row.get("issuer_id"),
                        row.get("issuer_id"),
                        row.get("sector"),
                        _cell(row.get("market_value_base"), digits=2),
                        _pct(row.get("weight_of_nav")),
                        _pct(row.get("weight_of_invested")),
                    ]
                    for row in issuer_rows
                ],
            )
        if position_rows:
            lines += ["", "#### Largest positions", ""]
            lines += _table(
                ["Position", "Sector", "Market value", "% NAV", "% invested"],
                [
                    [
                        row.get("label") or row.get("issuer_id"),
                        row.get("sector"),
                        _cell(row.get("market_value_base"), digits=2),
                        _pct(row.get("weight_of_nav")),
                        _pct(row.get("weight_of_invested")),
                    ]
                    for row in position_rows
                ],
            )
    return lines
