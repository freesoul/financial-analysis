"""Canonical mapping from raw asset-class labels to portfolio asset-class keys."""

from __future__ import annotations


def asset_class_key(asset_class: str | None) -> str:
    value = str(asset_class or "").lower()
    if value in {"equity", "adr", "reit", "equity_etf"}:
        return "equities"
    if value in {"government_bond", "short_duration", "money_market", "overnight_rate_etf"}:
        return "government_bonds"
    if value == "corporate_bond":
        return "corporate_bonds"
    if value == "cash":
        return "cash"
    if value in {"physical_precious_metal", "listed_precious_metal"}:
        return "gold"
    if value == "commodity":
        return "commodities"
    if value == "crypto":
        return "crypto"
    if value == "real_estate":
        return "real_estate"
    return "equities" if value else "other"
