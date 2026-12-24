"""Milestone 7.2E — market-aware research eligibility and per-instrument funnel.

The earlier portfolio service defaulted research eligibility to ``asset_class == "equity"``.
That silently excluded genuine operating companies that a broker classified differently — for
example eToro reports US stocks as ``asset_class="other", instrument_type="real_asset"`` with a
proper ``sector`` — while still counting some exchange-traded funds as equities. This module
replaces that default with an authoritatively-classified decision:

* An issuer is **research-eligible** when it is an *operating company* with a real economic
  identifier (ticker/ISIN/CIK/LEI) that can be acquired and assessed.
* **Research-ineligible** covers instruments that are not single operating companies: funds/ETFs,
  exchange-traded commodities/trusts, listed precious metals, cash/money-market, crypto, and
  restricted/untradable exposure. These stay in total NAV but are outside the research
  denominator.
* A research-eligible issuer whose acquisition failed is **eligible-but-unassessed**, which is
  distinct from an ineligible asset and is never used to shrink the denominator.

Signals are re-used from the existing economic classification (``classification_asset_class``,
``sector``, ``instrument_type``, ``instrument_type`` flags, canonical issuer identity). Missing
provider data never demotes an otherwise-identified company to ineligible: an operating company
with an unresolved ticker is still eligible and simply unassessed pending resolution.

The funnel produced by :func:`research_funnel` explains every excluded instrument with an explicit
reason and its NAV contribution, so coverage is auditable rather than quietly reduced.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, invalid-name, redefined-outer-name, unused-argument, line-too-long

from __future__ import annotations

import re

# Sectors that identify a real-estate investment trust (operating company, researchable).
_REIT_SECTOR = {"real estate"}
_FUND_SECTORS = {"funds & etfs", "funds and etfs", "funds", "etfs", "money market", "cash & money market"}
_NONCOMPANY_SECTORS = {"commodities", "digital assets", "crypto", "precious metals", "cash", "bonds", "fixed income"}

# instrument_type values that are definitively not single operating companies.
_NONCOMPANY_TYPES = frozenset(
    {
        "etf",
        "etc",
        "etn",
        "mutual_fund",
        "money_market",
        "cash",
        "crypto",
        "commodity",
        "gold",
        "listed_precious_metal",
        "precious_metal",
        "trust",
        "fund",
        "bond",
        "government_bond",
        "corporate_bond",
    }
)
_OPERATING_TYPES = frozenset({"stk", "stock", "common", "common_stock", "real_asset", "equity", "adr", "gdr", "shares", "stock_cfd", "cfd"})

_FUND_NAME = re.compile(
    r"\b(etf|etc|etn|ucits|s&p\s*500|msci|index fund|ishares|vanguard|spdr|xtrackers|invesco|amundi|wisdomtree|physical gold|physical silver|"
    r"money market|money-market|overnight rate|overnight|eur cash|fixed income|bond fund|aggregate bond|treasury bill|treasury bond)\b",
    re.IGNORECASE,
)


def _text(value) -> str:
    return str(value or "").strip()


def classify_research_eligibility(row: dict) -> dict:
    """Return ``{"research_eligible": bool, "reason": str, "kind": str}`` for one unique issuer row.

    ``kind`` is one of ``operating_company``, ``fund_or_etf``, ``commodity_or_trust``,
    ``cash_or_money_market``, ``crypto``, ``restricted``, ``unidentified``.
    """
    sector = _text(row.get("sector")).lower()
    itype = _text(row.get("instrument_type")).lower().replace(" ", "_")
    name = _text(row.get("name") or row.get("issuer_name") or row.get("symbol"))
    cls_asset = _text(row.get("classification_asset_class")).lower()
    asset_class = _text(row.get("asset_class")).lower()
    restricted = bool(row.get("restricted") or row.get("nontradable"))

    if restricted:
        return {"research_eligible": False, "reason": "restricted or untradable position (retained as exposure, not researched)", "kind": "restricted"}

    # Explicit non-company classification (authoritative).
    if cls_asset in {"equity_etf", "government_bond", "corporate_bond", "short_duration_bond", "money_market", "overnight_rate", "listed_precious_metal", "physical_precious_metal", "crypto", "cash"}:
        mapping = {
            "equity_etf": ("fund_or_etf", "exchange-traded fund/ETF"),
            "government_bond": ("fund_or_etf", "government-bond fund/instrument"),
            "corporate_bond": ("fund_or_etf", "corporate-bond fund/instrument"),
            "short_duration_bond": ("fund_or_etf", "short-duration bond fund/instrument"),
            "money_market": ("cash_or_money_market", "money-market/cash instrument"),
            "overnight_rate": ("cash_or_money_market", "overnight-rate/cash instrument"),
            "listed_precious_metal": ("commodity_or_trust", "listed precious-metal ETC/trust"),
            "physical_precious_metal": ("commodity_or_trust", "physical precious-metal holding"),
            "crypto": ("crypto", "crypto asset"),
            "cash": ("cash_or_money_market", "cash"),
        }
        kind, reason = mapping[cls_asset]
        return {"research_eligible": False, "reason": f"classified as {reason}", "kind": kind}

    if asset_class == "cash":
        return {"research_eligible": False, "reason": "cash position", "kind": "cash_or_money_market"}
    if asset_class == "crypto":
        return {"research_eligible": False, "reason": "crypto asset", "kind": "crypto"}

    if itype in _NONCOMPANY_TYPES:
        return {"research_eligible": False, "reason": f"instrument type '{itype}' is not a single operating company", "kind": "fund_or_etf"}

    if sector in _FUND_SECTORS:
        return {"research_eligible": False, "reason": f"sector '{_text(row.get('sector'))}' is a fund/ETF class, not an operating company", "kind": "fund_or_etf"}
    if sector in _NONCOMPANY_SECTORS:
        kind = "crypto" if "digital" in sector or "crypto" in sector else "commodity_or_trust"
        return {"research_eligible": False, "reason": f"sector '{_text(row.get('sector'))}' is not an operating company", "kind": kind}

    # REITs, banks, insurers and ordinary equities are operating companies.
    if sector in _REIT_SECTOR or cls_asset == "reit":
        return {"research_eligible": True, "reason": "real-estate operating company (REIT) — researchable", "kind": "operating_company"}

    # Name-based fund guard only for otherwise unidentified rows (never override a real sector).
    if not sector or sector == "unknown":
        if _FUND_NAME.search(name):
            return {"research_eligible": False, "reason": "name indicates a fund/ETF/ETC rather than a single operating company", "kind": "fund_or_etf"}
        if itype in _OPERATING_TYPES:
            return {"research_eligible": True, "reason": "operating-company instrument (no sector assigned yet; researched if resolvable)", "kind": "operating_company"}
        if asset_class == "equity":
            return {"research_eligible": True, "reason": "broker equity instrument (operating company; researched if resolvable)", "kind": "operating_company"}
        return {"research_eligible": False, "reason": "unidentified instrument with no operating-company evidence", "kind": "unidentified"}

    # Any concrete non-fund sector with a stock/real-asset instrument is an operating company.
    if itype in _OPERATING_TYPES or itype == "real_asset" or asset_class in {"equity", "other"}:
        return {"research_eligible": True, "reason": f"operating company (sector '{_text(row.get('sector'))}')", "kind": "operating_company"}

    return {"research_eligible": False, "reason": "could not establish that the instrument is an operating company", "kind": "unidentified"}


def research_funnel(unique_issuers: list[dict], *, resolved_tickers: dict | None = None, assessed: set | None = None) -> dict:
    """Build an instrument-level coverage funnel from the resolved unique-issuer rows.

    Each stage is a subset of the previous one, and every exclusion carries an explicit reason
    and NAV contribution. ``resolved_tickers`` maps issuer_id -> resolved public ticker (or None);
    ``assessed`` is the set of issuer_ids that produced a red-flag assessment.
    """
    resolved_tickers = resolved_tickers or {}
    assessed = assessed or set()
    stages = {
        "unique_issuers": [],
        "operating_companies": [],
        "research_eligible": [],
        "resolved_identifier": [],
        "assessed": [],
    }
    excluded: list[dict] = []
    eligible_but_unresolved: list[dict] = []
    eligible_acquisition_failed: list[dict] = []
    for row in unique_issuers:
        issuer_id = row.get("issuer_id")
        nav = float(row.get("nav") or 0.0)
        stages["unique_issuers"].append(issuer_id)
        verdict = classify_research_eligibility(row)
        if not verdict["research_eligible"]:
            excluded.append({"issuer_id": issuer_id, "name": row.get("name") or row.get("isssuer_name"), "nav": nav, "kind": verdict["kind"], "reason": verdict["reason"]})
            continue
        stages["operating_companies"].append(issuer_id)
        stages["research_eligible"].append(issuer_id)
        ticker = resolved_tickers.get(issuer_id) if resolved_tickers else row.get("ticker")
        if ticker:
            stages["resolved_identifier"].append(issuer_id)
        else:
            eligible_but_unresolved.append({"issuer_id": issuer_id, "name": row.get("name"), "nav": nav, "reason": "operating company but no verified public identifier resolved yet"})
        if issuer_id in assessed:
            stages["assessed"].append(issuer_id)
        elif ticker:
            eligible_acquisition_failed.append(
                {"issuer_id": issuer_id, "name": row.get("name"), "nav": nav, "ticker": ticker, "reason": "identifier resolved but acquisition/diagnostics did not complete"}
            )

    def _nav(ids):
        return round(sum(float(r.get("nav") or 0.0) for r in unique_issuers if r.get("issuer_id") in set(ids)), 2)

    recorded = {}
    for stage, ids in stages.items():
        recorded[stage] = {"count": len(ids), "nav": _nav(ids)}
    return {
        "stages": recorded,
        "order": [
            "broker_lots",
            "unique_issuers",
            "operating_companies",
            "research_eligible",
            "resolved_identifier",
            "assessed",
        ],
        "excluded": excluded,
        "eligible_but_unresolved": eligible_but_unresolved,
        "eligible_acquisition_failed": eligible_acquisition_failed,
        "note": (
            "Excluded instruments are not single operating companies (funds/ETC/cash/crypto/restricted) and stay in total NAV "
            "but outside the research denominator. A research-eligible company whose identifier or acquisition failed is "
            "reported as unassessed, never removed from the denominator."
        ),
    }


__all__ = ["classify_research_eligibility", "research_funnel"]
