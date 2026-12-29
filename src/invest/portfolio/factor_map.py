# pylint: disable=line-too-long
"""Registry-aware economic factor map for the real portfolio (Milestone 7.1.3D).

The factor engine maps each holding to an economic factor from an explicit
``economic_factor_map`` when present, else from the deterministic classification
and sector defaults. This module *seeds* that explicit map from trusted,
deterministic evidence so a real portfolio has a defensible baseline:

* company research dependencies: each analysed issuer's disclosed economic
  drivers are mapped to the shared taxonomy (the same shared-dependency graph the
  factor engine consumes);
* deterministic classification: sector/industry -> primary economic factor, with
  listed funds mapped to the dominant factor of their looked-through holdings
  when known, else a disclosed fund-level fallback.

The map is provenance-tagged per entry (``source``) so coverage is auditable, and
any instrument without a defensible mapping is left unmapped (reported, never
zeroed).
"""

from __future__ import annotations

from .factors import classify_economic_factor, is_direct_company_edge

SECTOR_FACTOR = {
    "Technology": "ai_infrastructure_capex",
    "Communication Services": "consumer_demand",
    "Health Care": "regulatory_changes",
    "Consumer Discretionary": "consumer_demand",
    "Consumer Staples": "consumer_demand",
    "Financials": "interest_rates",
    "Industrials": "supply_chain_disruptions",
    "Energy": "oil_energy",
    "Materials": "supply_chain_disruptions",
    "Utilities": "interest_rates",
    "Real Estate": "interest_rates",
    "Commodities": "inflation",
    "Digital Assets": "dynamic:crypto",
    "Cash & Money Market": "interest_rates",
}
INDUSTRY_FACTOR = (
    ("semiconductor", "semiconductor_demand_capacity"),
    ("chip", "semiconductor_demand_capacity"),
    ("aerospace", "tariffs_trade_restrictions"),
    ("defen", "geopolitical_concentration"),
    ("oil", "oil_energy"),
    ("gold", "inflation"),
    ("treasury", "interest_rates"),
    ("bond", "interest_rates"),
)


def factor_from_classification(classification: dict) -> tuple[str | None, str]:
    """Return ``(factor, source)`` from a deterministic classification record."""
    industry = str(classification.get("industry") or "").lower()
    for needle, factor in INDUSTRY_FACTOR:
        if needle in industry:
            return factor, "industry_keyword"
    sector = classification.get("sector")
    if sector in SECTOR_FACTOR:
        return SECTOR_FACTOR[sector], "sector_mapping"
    return None, "unmapped"


def seed_factor_map(portfolio: dict, analysis_results: dict | None = None, lookthrough: dict | None = None) -> dict:
    """Build ``{instrument_id: {factor, source}}`` entries for the factor engine.

    ``lookthrough`` (from the portfolio look-through) lets a fund inherit the
    dominant reported factor of its underlying holdings, by weight, instead of a
    generic fund fallback. Every entry carries its source; unmapped holdings are
    omitted and surfaced through coverage.
    """
    analysis_results = analysis_results or {}
    lookthrough_exposure: dict[str, dict[str, float]] = {}
    for fund in (lookthrough or {}).get("funds") or []:
        if not fund.get("holdings"):
            continue
        buckets: dict[str, float] = {}
        for holding in fund["holdings"]:
            holder_class = _classify_holding(holding) or {}
            factor, _ = factor_from_classification(holder_class)
            if factor:
                buckets[factor] = buckets.get(factor, 0.0) + float(holding.get("weight") or 0.0)
        if buckets:
            dominant = max(buckets.items(), key=lambda item: item[1])
            coverage_complete = (fund.get("coverage") or {}).get("status") == "complete"
            lookthrough_exposure[str(fund.get("ticker") or "").upper()] = {"factor": dominant[0], "weight": dominant[1], "coverage_complete": coverage_complete}

    mapping: dict[str, dict] = {}
    unmapped: list[str] = []
    for instrument_id, instrument in (portfolio.get("instruments") or {}).items():
        symbol = str(instrument.get("symbol") or "").upper()
        classification = instrument.get("classification") or {}
        # 1. Company-research disclosed dependencies (shared graph).
        record = analysis_results.get(symbol) or {}
        dependency_factor = _dominant_analysis_factor(record)
        if dependency_factor:
            mapping[str(instrument_id)] = {"factor": dependency_factor, "source": "company_research_dependency_graph"}
            continue
        # 2. Fund -> dominant looked-through factor.
        fund = lookthrough_exposure.get(symbol.split(".")[0]) if symbol else None
        if fund:
            # A partial top-holdings look-through can only justify a disclosed *assumption*
            # for the whole fund, not evidence-backed full coverage; record the looked-through
            # weight so the residual is visible rather than silently mapped.
            source = "fund_lookthrough_dominant_weight" if fund.get("coverage_complete") else "fund_lookthrough_dominant_weight_assumption"
            mapping[str(instrument_id)] = {"factor": fund["factor"], "source": source, "lookthrough_weight": round(fund["weight"], 4), "lookthrough_complete": bool(fund.get("coverage_complete"))}
            continue
        # 3. Deterministic classification.
        factor, source = factor_from_classification(classification)
        if factor:
            mapping[str(instrument_id)] = {"factor": factor, "source": source}
        else:
            unmapped.append(symbol or str(instrument_id))
    return {"map": mapping, "unmapped": sorted(set(unmapped)), "analysis_source_count": sum(1 for row in mapping.values() if row["source"] == "company_research_dependency_graph")}


def _classify_holding(holding: dict) -> dict:
    """Minimal classification for a looked-through holding from its ticker/name."""
    from .classification import _CURATED, _SECTOR_LOOKUP, infer_from_name  # pylint: disable=import-outside-toplevel

    ticker = str(holding.get("ticker") or "").upper()
    curated = _CURATED.get(ticker)
    if curated:
        return curated
    lookup = _SECTOR_LOOKUP.get(ticker)
    if lookup:
        sector, industry, country, asset_class = lookup
        return {"sector": sector, "industry": industry, "country": country, "asset_class": asset_class}
    return infer_from_name(holding.get("name"))


def _dominant_analysis_factor(record: dict) -> str | None:
    """Map analyzed company dependencies to the shared taxonomy and pick the dominant one."""
    if not record:
        return None
    dependencies = record.get("dependencies") or {}
    rows = dependencies.get("dependencies") if isinstance(dependencies, dict) else []
    buckets: dict[str, float] = {}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        # Deep upstream factor-to-factor propagation edges are not
        # independent votes for the holding's dominant factor; only direct
        # seed-factor -> company edges count (legacy rows without an
        # effect/company identifier are kept by the helper).
        if not is_direct_company_edge(row, record):
            continue
        factor = classify_economic_factor(row.get("cause_id") or "", row.get("name") or "", row.get("mechanism") or "", row.get("factor_key"))
        if factor and factor != "unmapped":
            buckets[factor] = buckets.get(factor, 0.0) + 1.0
    if not buckets:
        sector = (record.get("market") or {}).get("sector") if isinstance(record.get("market"), dict) else None
        factor, _ = factor_from_classification({"sector": sector})
        return factor
    return max(buckets.items(), key=lambda item: item[1])[0]


def apply_factor_map_to_market_data(market_data: dict, seeded: dict) -> dict:
    """Merge the seeded map into ``market_data['economic_factor_map']`` without clobbering explicit entries."""
    target = market_data.setdefault("economic_factor_map", {})
    for instrument_id, entry in (seeded.get("map") or {}).items():
        if instrument_id not in target:
            target[instrument_id] = entry["factor"]
    market_data["factor_map_seed"] = {
        "entries": len(seeded.get("map") or {}),
        "sources": _source_counts(seeded.get("map") or {}),
        "unmapped": seeded.get("unmapped") or [],
        "note": "Seeded from company-research dependencies, fund look-through and deterministic classification; explicit entries are preserved.",
    }
    return market_data


def _source_counts(mapping: dict) -> dict:
    counts: dict[str, int] = {}
    for entry in mapping.values():
        counts[entry["source"]] = counts.get(entry["source"], 0) + 1
    return counts
