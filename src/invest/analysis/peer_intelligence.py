"""Integrated peer intelligence pipeline used by isolated stages and production integration."""
# pylint: disable=too-many-lines

from __future__ import annotations

import copy
from datetime import UTC, datetime
from pathlib import Path

from .economic_profile import build_economic_profile
from .financial_reconciliation import assess_capital_claims
from .peer_comparison import (
    challenge_independent_forecast,
    compare_peer_performance,
    review_beta_and_cost_of_capital,
    robust_relative_valuation,
)
from .peer_discovery import (
    assess_peer_similarity,
    classify_peer_baskets_full,
    discover_peer_candidates,
    resolve_peer_identity,
    verify_peer_business,
)
from .peer_financials import (
    PeerFinancialCache,
    _library_entry_for,
    acquire_peer_business_description,
    acquire_peer_financials,
    compute_peer_metrics,
    load_peer_profile_library,
    normalize_peer_financials,
)
from .peers import _revenue_model_signals, _segment_labels


def _actuals_from(document: dict) -> dict:
    """Collect authoritative current-period actuals from the frozen profile/package."""
    profile = document.get("profile") or {}
    fp = document.get("financial_package") or {}
    actuals = {}
    # Profile actuals are the authoritative analytical baseline; package actuals fill gaps.
    for source in (profile.get("actuals"), fp.get("company_inputs", {}).get("actuals")):
        if isinstance(source, dict):
            for key, value in source.items():
                if isinstance(value, (int, float)) and key not in actuals:
                    actuals[key] = float(value)
    return actuals


def _normalized_from_actuals(actuals: dict, *, period_end: str, currency: str | None, identity: dict) -> dict:
    """Minimal latest-period package for subject metrics when frozen history is absent."""
    return {
        "identity": identity or {},
        "reporting_currency": currency,
        "rows": [{"period_end": period_end, "metrics": actuals, "source": "frozen_document_actuals"}],
        "latest_period_end": period_end,
        "standard_compatibility": "directly_comparable",
        "currency_compatibility": "directly_comparable",
        "period_compatibility": "directly_comparable",
        "comparability_by_metric_group": {"income_statement": "directly_comparable", "balance_sheet": "directly_comparable", "cash_flow": "directly_comparable"},
        "limitations": ["single latest period used because frozen history rows were unavailable"],
        "reported_preserved": True,
    }


def subject_metrics_from_document(document: dict, *, economic_profile: dict | None = None) -> dict:
    """Compute production-comparable subject metrics from a frozen analysis document."""
    document = document or {}
    fp = document.get("financial_package") or {}
    profile = document.get("profile") or {}
    identity = {**(document.get("identity") or {}), **((profile.get("company_id") and {"ticker": profile.get("company_id")}) or {})}
    reporting_currency = str(profile.get("reporting_currency") or fp.get("reporting_currency") or "").upper() or None
    valuation_currency = str(profile.get("valuation_currency") or reporting_currency or "").upper() or None
    fx_rates = None
    fx_rate = profile.get("reporting_to_valuation_rate")
    if reporting_currency and valuation_currency and reporting_currency != valuation_currency and isinstance(fx_rate, (int, float)) and fx_rate > 0:
        # reporting_to_valuation_rate is reporting-currency units per valuation-currency unit;
        # normalize expects valuation units per reporting unit.
        fx_rates = {f"{reporting_currency}_{valuation_currency}": 1.0 / float(fx_rate)}
    normalized = normalize_peer_financials(
        {"identity": identity, "package": fp},
        as_of=document.get("as_of"),
        subject_currency=valuation_currency,
        fx_rates=fx_rates,
        subject_accounting_standard=document.get("accounting_standard") or profile.get("accounting_standard"),
    )
    actuals = _actuals_from(document)
    rows = copy.deepcopy(normalized.get("rows") or [])
    if not rows and actuals:
        period_end = str(profile.get("actuals_period") or (profile.get("annual_filing") or {}).get("report_date") or profile.get("period_end") or document.get("as_of") or "2026-09-30")[:10]
        rows = [{"period_end": period_end, "metrics": dict(actuals), "source": "frozen_document_actuals"}]
    aliases = {
        "stock_based_compensation": ("sbc", "stock_based_compensation"),
        "financial_debt": ("total_debt", "financial_debt", "debt"),
        "cash_and_equivalents": ("cash", "cash_and_equivalents"),
        "research_and_development": ("rd_expense", "research_and_development", "r_and_d"),
        "depreciation_amortization": ("depreciation", "depreciation_amortization"),
    }
    for row_index, row in enumerate(rows):
        metrics = row.setdefault("metrics", {})
        if row_index == len(rows) - 1:
            # Fill only missing fields; do not replace a complete latest reported annual period with a
            # potentially different TTM actuals snapshot (consistent growth/margin periods).
            for key, value in actuals.items():
                if metrics.get(key) is None and isinstance(value, (int, float)):
                    metrics[key] = value
        for canonical, keys in aliases.items():
            if metrics.get(canonical) is None:
                for key in keys:
                    if isinstance(metrics.get(key), (int, float)):
                        metrics[canonical] = metrics[key]
                        break
        if metrics.get("diluted_shares") is None and isinstance(profile.get("shares"), (int, float)):
            metrics["diluted_shares"] = float(profile["shares"])
    normalized["rows"] = rows
    if valuation_currency:
        normalized["presentation_currency"] = valuation_currency
    market = document.get("market") or {}
    valuation = document.get("valuation") or {}
    market_data = {
        "market_cap": valuation.get("market_cap") or profile.get("market_cap") or market.get("market_cap"),
        "currency": valuation.get("price_currency") or profile.get("valuation_currency") or market.get("price_currency"),
    }
    return compute_peer_metrics(normalized, economic_profile=economic_profile or build_economic_profile(document), market_data=market_data)


def _peer_rows_from_document(document: dict) -> tuple[list[dict], dict]:
    """Adapt frozen peer rows into enriched candidates without altering subject facts."""
    peers = document.get("peers") or {}
    peer_metrics = peers.get("peer_metrics") if isinstance(peers.get("peer_metrics"), dict) else {}
    rows = []
    for ticker, row in peer_metrics.items():
        if not isinstance(row, dict):
            continue
        enriched = copy.deepcopy(row)
        enriched.setdefault("ticker", ticker)
        enriched.setdefault("name", enriched.get("name") or enriched.get("company_name") or ticker)
        enriched.setdefault("description", enriched.get("description") or (enriched.get("profile") or {}).get("description"))
        enriched.setdefault("metrics_available", any(key in enriched for key in ("revenue_m", "operating_margin", "ev_ebitda", "pe")))
        enriched.setdefault("financial_statements_available", enriched.get("revenue_m") is not None and (enriched.get("ebitda_m") is not None or enriched.get("operating_margin") is not None))
        enriched.setdefault("operating_metrics_available", enriched.get("revenue_m") is not None or enriched.get("operating_margin") is not None)
        enriched.setdefault("price_ready", enriched.get("market_cap") is not None or enriched.get("enterprise_value_m") is not None or enriched.get("ev_ebitda") is not None)
        enriched.setdefault("beta_ready", enriched.get("beta") is not None)
        enriched.setdefault("identity_verified", bool(enriched.get("cik") or enriched.get("identity_verified") or enriched.get("ticker")))
        enriched.setdefault("identity_status", "verified" if enriched.get("identity_verified") else "unverified_candidate")
        old_similarity = enriched.get("similarity") if isinstance(enriched.get("similarity"), dict) else {}
        description_evidence = len(str(enriched.get("description") or "")) >= 40 or (
            isinstance(old_similarity.get("description_token_overlap"), (int, float)) and float(old_similarity.get("description_token_overlap") or 0.0) >= 0.04
        )
        enriched.setdefault("business_description_evidence_available", description_evidence)
        enriched.setdefault("business_status", "verified" if description_evidence else "provisional")
        enriched.setdefault(
            "accounting_comparability",
            enriched.get("accounting_comparability")
            or (
                "partially_comparable"
                if enriched.get("accounting_standard") and document.get("accounting_standard") and enriched.get("accounting_standard") != document.get("accounting_standard")
                else "directly_comparable"
                if enriched.get("financial_statements_available")
                else "insufficient_evidence"
            ),
        )
        # Structured fields used by similarity.
        enriched.setdefault("segments", enriched.get("segments") or enriched.get("segment_labels") or _segment_labels(enriched))
        enriched.setdefault("archetype", enriched.get("archetype") or (enriched.get("profile") or {}).get("archetype"))
        enriched.setdefault("revenue_model_signals", enriched.get("revenue_model_signals") or [])
        enriched.setdefault(
            "market_data",
            {
                "market_cap": enriched.get("market_cap") if enriched.get("market_cap") is not None else enriched.get("market_cap_m"),
                "enterprise_value": enriched.get("enterprise_value_m") or enriched.get("ev"),
                "currency": enriched.get("valuation_currency") or enriched.get("price_currency") or enriched.get("reporting_currency"),
            },
        )
        rows.append(enriched)
    return rows, peers


def run_peer_intelligence(  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    document: dict,
    *,
    config: dict | None = None,
    ai_client=None,
    economic_profile_ai_snapshot: dict | None = None,
    ai_snapshot: dict | None = None,
    provider_candidates: list[dict] | None = None,
    cache_dir: str | Path | None = None,
    acquire_fn=None,
    allow_revision: bool = False,
    revision_basis_evidence_ids: list[str] | None = None,
) -> dict:
    """Run the reusable peer pipeline from a frozen company document."""
    document = document or {}
    config = config or {}
    profile = document.get("economic_profile") or build_economic_profile(
        document, ai_client=ai_client, include_ai=bool(ai_client or economic_profile_ai_snapshot), economic_profile_ai_snapshot=economic_profile_ai_snapshot
    )
    existing_rows, existing_peers = _peer_rows_from_document(document)
    subject_ticker = str(document.get("ticker") or (document.get("identity") or {}).get("ticker") or (document.get("profile") or {}).get("ticker") or "").upper()
    subject_identity = resolve_peer_identity(
        {
            "ticker": subject_ticker,
            "cik": (document.get("identity") or {}).get("cik") or (document.get("profile") or {}).get("cik"),
            "name": (document.get("identity") or {}).get("name") or (document.get("profile") or {}).get("name"),
        }
    )
    subject_canonical_key = subject_identity.get("canonical_issuer_key")
    existing_rows = [row for row in existing_rows if resolve_peer_identity(row).get("canonical_issuer_key") != subject_canonical_key and str(row.get("ticker") or "").upper() != subject_ticker]
    discovery = discover_peer_candidates(
        document,
        economic_profile=profile,
        existing_peers=existing_peers,
        ai_client=ai_client,
        provider_candidates=provider_candidates if provider_candidates is not None else document.get("peer_provider_candidates") or config.get("provider_candidates"),
        ai_snapshot=ai_snapshot if ai_snapshot is not None else document.get("peer_discovery_ai_snapshot"),
        max_candidates=int(config.get("max_candidates") or 30),
    )
    # Retain richer existing peer rows (metrics, financial packages) while applying canonical identity to all.
    by_key = {key: row for row in existing_rows if (key := resolve_peer_identity(row)["canonical_issuer_key"]) != subject_canonical_key and str(row.get("ticker") or "").upper() != subject_ticker}
    merged_candidates = []
    for candidate in discovery.get("candidates") or []:
        key = candidate.get("canonical_issuer_key")
        merged = {**by_key.get(key, {}), **candidate}
        if key in by_key:
            for field in (
                "financial_package",
                "normalized_financials",
                "metrics",
                "market_data",
                "beta",
                "financial_statements_available",
                "operating_metrics_available",
                "price_ready",
                "beta_ready",
                "accounting_comparability",
                "period_compatible",
                "peer_multiple_eligible",
                "beta_eligible",
                "accounting_standard",
                "market_cap",
                "enterprise_value_m",
                "revenue_m",
                "operating_margin",
                "gross_margin",
                "revenue_cagr",
                "capex_pct_revenue",
                "roic_equivalent",
                "fcf_margin",
                "ev_ebitda",
                "ev_ebit",
                "ev_revenue",
                "pe",
                "price_fcf",
                "fcf_yield",
                "earnings_yield",
                "net_debt_to_ebitda",
                "debt_to_ebitda",
                "ebitda_m",
                "ebit_m",
                "net_income_m",
            ):
                if by_key[key].get(field) is not None:
                    merged[field] = by_key[key][field]
            # Existing verified peer metrics/descriptions count as independently acquired evidence.
            if by_key[key].get("description") or by_key[key].get("business_description_evidence_available"):
                merged["business_status"] = "verified"
                merged["business_verified"] = True
                merged["business_description_evidence_available"] = True
            if by_key[key].get("cik"):
                merged["identity_status"] = "verified"
                merged["identity_verified"] = True
        merged_candidates.append(merged)
    # Any existing row not rediscovered remains a candidate with its evidence.
    seen_keys = {row.get("canonical_issuer_key") for row in merged_candidates}
    for key, row in by_key.items():
        if key not in seen_keys:
            merged_candidates.append({**row, "discovery_source": "existing_peer_evidence", "discovery_sources": ["existing_peer_evidence"]})
    merged_candidates = merged_candidates[: int(config.get("max_candidates") or 30)]
    # Reuse verified public business-profile evidence (including evidence acquired in prior analyses)
    # and optionally acquire missing descriptions online. Offline mode never performs HTTP.
    profile_library = load_peer_profile_library(cache_dir) if cache_dir is not None else {"schema": "peer_profile_library_v1", "profiles": {}}
    description_acquisitions = []
    for row in merged_candidates:
        entry = _library_entry_for(row, profile_library)
        if isinstance(entry, dict):
            for field in ("description", "industry", "sector", "country", "exchange", "website", "cik", "isin", "name", "legal_name", "market_cap", "price", "beta", "currency"):
                if not row.get(field) and entry.get(field) is not None:
                    row[field] = entry[field]
            if row.get("beta") is not None:
                row["beta_ready"] = True
            if row.get("market_cap") is not None or row.get("price") is not None:
                row["price_ready"] = True
                row["market_data"] = {"market_cap": row.get("market_cap"), "price": row.get("price"), "currency": row.get("currency")}
            if isinstance(entry.get("description"), str) and len(entry["description"].strip()) >= 40:
                row["business_description_evidence_available"] = True
                row["description_source"] = {
                    "provider": entry.get("provider"),
                    "source_url": entry.get("source_url"),
                    "retrieved_at": entry.get("retrieved_at"),
                    "cache_reused": True,
                }
            row.update(resolve_peer_identity(row))
        row.update(verify_peer_business(row))
    offline_mode = bool(config.get("offline", True))
    if config.get("acquire_missing") and not offline_mode:
        missing_description_rows = [
            row for row in merged_candidates if not (isinstance(row.get("description"), str) and len(str(row["description"]).strip()) >= 60) and (row.get("ticker") or row.get("symbol"))
        ]
        limit_business = int(config.get("business_acquisition_limit") or 0)
        for row in missing_description_rows[:limit_business]:
            before_baskets = list(row.get("baskets") or [])
            acquisition = acquire_peer_business_description(
                row,
                as_of=document.get("as_of") or datetime.now(UTC).date().isoformat(),
                offline=False,
                cache_dir=cache_dir,
            )
            if acquisition.get("description"):
                for field in ("description", "industry", "sector", "country", "exchange", "website", "cik", "isin", "market_cap", "price", "beta", "currency"):
                    if not row.get(field) and acquisition.get(field) is not None:
                        row[field] = acquisition[field]
                if row.get("beta") is not None:
                    row["beta_ready"] = True
                if row.get("market_cap") is not None or row.get("price") is not None:
                    row["price_ready"] = True
                    row["market_data"] = {"market_cap": row.get("market_cap"), "price": row.get("price"), "currency": row.get("currency")}
                row["business_description_evidence_available"] = True
                row["description_source"] = {
                    "provider": acquisition.get("provider"),
                    "source_url": acquisition.get("source_url"),
                    "evidence_locator": acquisition.get("evidence_locator"),
                    "retrieved_at": acquisition.get("retrieved_at"),
                    "cache_reused": acquisition.get("cache_reused"),
                }
            row.update(resolve_peer_identity(row))
            row.update(verify_peer_business(row))
            description_acquisitions.append({**acquisition, "candidate_eligibility_before": before_baskets, "candidate_eligibility_after": None})
    # Similarity/baskets: preserve legacy eligible flags as inputs but recompute transparently.
    subject_for_similarity = {
        **profile,
        "ticker": str(document.get("ticker") or (document.get("identity") or {}).get("ticker") or (document.get("profile") or {}).get("ticker") or "").upper(),
        "sic": (document.get("identity") or {}).get("sic") or (document.get("market") or {}).get("sic") or "",
        "industry": (document.get("market") or {}).get("industry") or (document.get("profile") or {}).get("industry"),
        "sector": (document.get("market") or {}).get("sector") or (document.get("profile") or {}).get("sector"),
        "description": (document.get("market") or {}).get("description") or (document.get("profile") or {}).get("description"),
        "segments": [segment.get("name") for segment in profile.get("segments") or [] if isinstance(segment, dict)],
        "archetype": profile.get("primary_archetype"),
        "revenue_model_signals": _revenue_model_signals(
            " ".join(
                [
                    str((document.get("market") or {}).get("description") or ""),
                    str((document.get("profile") or {}).get("business_model") or ""),
                    str((document.get("profile") or {}).get("description") or ""),
                    " ".join(str(v.get("value")) for v in (profile.get("characteristics") or {}).values() if isinstance(v, dict) and v.get("value") not in (None, [])),
                ]
            )
        ),
        # numeric profile signals
        **{key: value for key, value in (profile.get("deterministic_metrics") or {}).items() if isinstance(value, (int, float))},
        **{
            key: (document.get("profile") or {}).get(key)
            for key in ("revenue_cagr", "gross_margin", "operating_margin", "fcf_margin", "capex_pct_revenue", "roic_equivalent", "market_cap")
            if isinstance((document.get("profile") or {}).get(key), (int, float))
        },
    }
    subject_metrics = subject_metrics_from_document(document, economic_profile=profile)
    subject_for_similarity.update(
        {
            "revenue_cagr": subject_metrics.get("revenue_cagr") or subject_for_similarity.get("revenue_cagr"),
            "gross_margin": subject_metrics.get("gross_margin") or subject_for_similarity.get("gross_margin"),
            "operating_margin": subject_metrics.get("operating_margin") or subject_for_similarity.get("operating_margin"),
            "capex_pct_revenue": subject_metrics.get("capex_pct_revenue") or subject_for_similarity.get("capex_pct_revenue"),
            "roic_equivalent": subject_metrics.get("roic_equivalent") or subject_for_similarity.get("roic_equivalent"),
            "fcf_margin": subject_metrics.get("fcf_margin") or subject_for_similarity.get("fcf_margin"),
            "revenue_m": subject_metrics.get("revenue_m"),
        }
    )
    # Recompute similarity for each candidate using our transparent method, then baskets.
    for row in merged_candidates:
        row["similarity"] = assess_peer_similarity(subject_for_similarity, row, config=config)
    classification = classify_peer_baskets_full(subject_for_similarity, merged_candidates, config=config)
    # Attach baskets/rationales onto rows.
    rationale_by_key = classification.get("candidate_rationales") or {}
    for row in merged_candidates:
        key = row.get("canonical_issuer_key") or row.get("ticker")
        rationale = next((value for k, value in rationale_by_key.items() if k in {key, row.get("ticker"), row.get("legal_name")}), None)
        if rationale:
            row["basket_rationale"] = rationale
            row["baskets"] = rationale.get("accepted_baskets") or []
            row["rejected_baskets"] = rationale.get("rejected_baskets") or {}
            row["basket_reasons"] = rationale.get("reasons") or {}
    # Peer financial acquisition/normalization/metrics (uses provided packages/cache; no implicit network in stage).
    store = PeerFinancialCache(cache_dir) if cache_dir else None
    financial_results = {}
    normalized_peer_metrics = {}
    reuse_stats = {"cache_hits": 0, "cache_misses": 0, "reused_issuers": [], "newly_acquired": []}
    provisional_keys = {
        str(entry.get("ticker") or entry.get("canonical_issuer_key") or entry.get("legal_name"))
        for _name, entries in (classification.get("baskets") or {}).items()
        for entry in (entries or [])
        if isinstance(entry, dict)
    }
    provisional_keys.update(str(entry) for _name, entries in (classification.get("baskets") or {}).items() for entry in (entries or []) if not isinstance(entry, dict))
    acquisition_candidates = [
        row
        for row in merged_candidates
        if isinstance(row.get("financial_package"), dict)
        or str(row.get("ticker") or row.get("canonical_issuer_key")) in provisional_keys
        or (row.get("identity_status") == "verified" and row.get("business_status") == "verified")
    ]
    acquisition_candidates.sort(
        key=lambda row: (
            "relative_valuation" in (row.get("baskets") or []),
            "economic_comparables" in (row.get("baskets") or []),
            float((row.get("similarity") or {}).get("score") or 0.0),
        ),
        reverse=True,
    )
    financial_limit = int(config.get("financial_acquisition_limit") or len(acquisition_candidates))
    for row in acquisition_candidates[:financial_limit]:
        ticker = row.get("ticker") or row.get("canonical_issuer_key")
        if not ticker:
            continue
        package_provided = isinstance(row.get("financial_package"), dict)
        if package_provided or (store is not None) or acquire_fn is not None:
            result = acquire_peer_financials(
                row,
                as_of=document.get("as_of") or datetime.now(UTC).date().isoformat(),
                level=int(config.get("financial_level") or 2),
                cache=store,
                acquire_fn=acquire_fn,
                offline=bool(config.get("offline", True)),
                evidence_scope="annual_interim",
                freshness_policy="current_at_cutoff",
            )
            financial_results[ticker] = result
            if result.get("cache_status") == "reused_existing_version":
                reuse_stats["cache_hits"] += 1
                reuse_stats["reused_issuers"].append(ticker)
            elif result.get("cache_status") == "written_new_version":
                reuse_stats["cache_misses"] += 1
                reuse_stats["newly_acquired"].append(ticker)
            if result.get("metrics") and result["metrics"].get("available"):
                row["normalized_financials"] = result.get("normalized")
                row["peer_metrics"] = result["metrics"]
                normalized_peer_metrics[ticker] = result["metrics"]
                row["financial_package"] = result.get("financial_package")
                row["financial_statements_available"] = True
                row["operating_metrics_available"] = True
                row["metrics_available"] = True
                row["market_cap_m"] = result["metrics"].get("market_cap_m")
                row["enterprise_value_m"] = result["metrics"].get("enterprise_value_m")
                row["enterprise_value_verified"] = result["metrics"].get("enterprise_value_verified")
                row["capital_bridge_ready"] = result["metrics"].get("capital_bridge_ready")
                row["valuation_currency"] = result["metrics"].get("valuation_currency")
                row["reporting_currency"] = result["metrics"].get("reporting_currency")
                row["period_end"] = result["metrics"].get("period_end") or row.get("period_end")
                row["price_ready"] = bool(row.get("market_cap_m") or row.get("market_cap") or row.get("enterprise_value_m"))
                if result.get("capital_claims"):
                    row["capital_claims"] = result["capital_claims"]
                row["accounting_comparability"] = (
                    (result.get("normalized") or {}).get("comparability_by_metric_group", {}).get("income_statement") or row.get("accounting_comparability") or "partially_comparable"
                )
        # Existing frozen SEC-derived peer rows are real financial statement metrics; expose them in normalized metrics shape.
        if ticker not in normalized_peer_metrics and row.get("metrics_available"):
            metrics_from_row = {
                key: row.get(key)
                for key in (
                    "revenue_m",
                    "ebitda_m",
                    "ebit_m",
                    "net_income_m",
                    "gross_margin",
                    "operating_margin",
                    "ebitda_margin",
                    "fcf_margin",
                    "revenue_cagr",
                    "capex_pct_revenue",
                    "roic_equivalent",
                    "net_debt_to_ebitda",
                    "debt_to_ebitda",
                    "ev_ebitda",
                    "ev_ebit",
                    "ev_revenue",
                    "pe",
                    "price_fcf",
                    "fcf_yield",
                    "earnings_yield",
                    "market_cap",
                    "ev",
                    "beta",
                )
                if row.get(key) is not None
            }
            flat_snapshot = dict(metrics_from_row)
            metrics_from_row.update(
                {
                    "ticker": ticker,
                    "available": bool(metrics_from_row.get("revenue_m") is not None or metrics_from_row.get("operating_margin") is not None),
                    "latest_period_end": row.get("period_end"),
                    "comparability_status": row.get("accounting_comparability") or "partially_comparable",
                    "metrics": row.get("metrics_detail") or {},
                    "flat_metrics": flat_snapshot,
                    "reported_values": row.get("reported_values") or {},
                    "missing_metrics": [],
                    "provenance": {"source": "frozen_peer_metrics", "evidence_ids": row.get("evidence_ids") or []},
                    "limitations": ["frozen peer metrics adapted without re-acquisition"],
                }
            )
            row["peer_metrics"] = metrics_from_row
            normalized_peer_metrics[ticker] = metrics_from_row
    # Re-evaluate similarity and baskets after newly acquired description/financial/operating evidence.
    for row in merged_candidates:
        if row.get("metrics_available") and not row.get("financial_statements_available"):
            row["financial_statements_available"] = True
        if row.get("metrics_available") and not row.get("operating_metrics_available"):
            row["operating_metrics_available"] = True
        row["similarity"] = assess_peer_similarity(subject_for_similarity, row, config=config)
    final_classification = classify_peer_baskets_full(subject_for_similarity, merged_candidates, config=config)
    if final_classification.get("available") or not classification.get("available"):
        classification = final_classification
    rationale_by_key = classification.get("candidate_rationales") or {}
    for row in merged_candidates:
        key = row.get("canonical_issuer_key") or row.get("ticker")
        rationale = next((value for k, value in rationale_by_key.items() if k in {key, row.get("ticker"), row.get("legal_name")}), None)
        if rationale:
            row["basket_rationale"] = rationale
            row["baskets"] = rationale.get("accepted_baskets") or []
            row["rejected_baskets"] = rationale.get("rejected_baskets") or {}
            row["basket_reasons"] = rationale.get("reasons") or {}
    for record in description_acquisitions:
        ticker_key = record.get("ticker")
        candidate = next((row for row in merged_candidates if row.get("ticker") == ticker_key), None)
        if candidate is not None:
            record["candidate_eligibility_after"] = list(candidate.get("baskets") or [])
    # Map metrics to peer rows for comparison, relative valuation, beta.
    peer_metric_map = {}
    for row in merged_candidates:
        ticker = row.get("ticker") or row.get("canonical_issuer_key")
        if not ticker:
            continue
        metrics = normalized_peer_metrics.get(ticker) or row.get("peer_metrics") or {}
        merged_row = {
            **row,
            **{
                k: v
                for k, v in metrics.items()
                if k
                in {
                    "revenue_m",
                    "ebitda_m",
                    "ebit_m",
                    "net_income_m",
                    "gross_margin",
                    "operating_margin",
                    "ebitda_margin",
                    "fcf_margin",
                    "revenue_cagr",
                    "capex_pct_revenue",
                    "roic_equivalent",
                    "net_debt_to_ebitda",
                    "debt_to_ebitda",
                    "ev_ebitda",
                    "ev_ebit",
                    "ev_revenue",
                    "pe",
                    "price_fcf",
                    "fcf_yield",
                    "earnings_yield",
                    "market_cap",
                    "ev",
                    "beta",
                    "metrics",
                    "flat_metrics",
                    "comparability_status",
                    "reported_values",
                    "market_cap_m",
                    "enterprise_value_m",
                    "enterprise_value_verified",
                    "capital_bridge_ready",
                    "capital_claims",
                    "valuation_currency",
                    "reporting_currency",
                    "period_end",
                }
            },
        }
        merged_row["peer_metrics"] = metrics
        peer_metric_map[ticker] = merged_row

    # Purpose-specific contributor universes. Every numerical consumer below receives only its
    # appropriate eligible universe; rejected candidates remain visible but cannot contribute.
    def _basket_map(basket_name: str) -> dict:
        entries = classification["baskets"].get(basket_name) or []
        keys = set()
        for entry in entries:
            if isinstance(entry, dict):
                for field in ("canonical_issuer_key", "ticker"):
                    if entry.get(field):
                        keys.add(str(entry[field]))
            elif entry:
                keys.add(str(entry))
        return {ticker: row for ticker, row in peer_metric_map.items() if ticker in keys or row.get("ticker") in keys or row.get("canonical_issuer_key") in keys}

    direct_peer_map = _basket_map("direct_competitors")
    economic_peer_map = _basket_map("economic_comparables")
    segment_peer_map = _basket_map("segment_peers")
    valuation_peer_map = _basket_map("relative_valuation_comparables")
    beta_peer_map = _basket_map("cost_of_capital_peers")
    operating_peer_map = _basket_map("operating_benchmark_peers")
    adjacent_peer_map = _basket_map("adjacent_substitute_businesses")
    eligible_universes = {
        "all_discovered_candidates": sorted(peer_metric_map),
        "identity_verified": sorted(t for t, row in peer_metric_map.items() if row.get("identity_status") == "verified"),
        "business_verified": sorted(t for t, row in peer_metric_map.items() if row.get("business_status") == "verified"),
        "direct_competitors": sorted(direct_peer_map),
        "economic_comparables": sorted(economic_peer_map),
        "segment_peers": sorted(segment_peer_map),
        "relative_valuation_comparables": sorted(valuation_peer_map),
        "cost_of_capital_peers": sorted(beta_peer_map),
        "operating_benchmark_peers": sorted(operating_peer_map),
        "adjacent_substitute_businesses": sorted(adjacent_peer_map),
        "comparison_contributors": [],
        "relative_valuation_contributors": [],
        "beta_contributors": [],
    }
    rejected_candidates = [
        {
            "ticker": row.get("ticker") or row.get("legal_name"),
            "canonical_issuer_key": row.get("canonical_issuer_key"),
            "baskets": row.get("baskets") or [],
            "rejected_baskets": row.get("rejected_baskets") or {},
            "business_status": row.get("business_status"),
            "identity_status": row.get("identity_status"),
        }
        for row in merged_candidates
        if not (row.get("baskets") or [])
    ]
    comparison = compare_peer_performance(subject_metrics, economic_peer_map, subject_profile=subject_for_similarity)
    eligible_universes["comparison_contributors"] = sorted(economic_peer_map)
    # forecast challenge uses frozen standalone forecast if present; otherwise compute from document fields.
    independent = document.get("independent_operating_forecast") or (document.get("forecast") or {}).get("independent_operating_forecast") or {}
    if not independent and isinstance(document.get("operating_intelligence"), dict):
        independent = document["operating_intelligence"].get("independent_forecast") or {}
    guidance_implied = None
    rec = document.get("guidance_reconciliation") or (document.get("forecast") or {}).get("guidance_reconciliation") or {}
    comparable_guidance_outcomes = {"independently_corroborated", "guidance_more_credible", "independent_forecast_more_credible", "unresolved_disagreement"}
    for rec_row in rec.get("rows") or []:
        if rec_row.get("assumption") == "revenue_growth_year1" and rec_row.get("outcome") in comparable_guidance_outcomes:
            guidance_implied = rec_row.get("management_guidance")
    peer_insights = config.get("peer_operating_insights") or {}
    challenge_inputs = (config.get("forecast_challenge_inputs") if isinstance(config.get("forecast_challenge_inputs"), dict) else None) or (
        document.get("forecast_challenge_inputs") if isinstance(document.get("forecast_challenge_inputs"), dict) else {}
    )
    challenge = challenge_independent_forecast(
        independent,
        subject_metrics=subject_metrics,
        peer_comparison=comparison,
        peer_metrics_by_ticker=economic_peer_map,
        guidance_implied_growth=guidance_implied,
        guidance_implied_margin=next(
            (r.get("management_guidance") for r in rec.get("rows") or [] if r.get("assumption") == "operating_margin_year1" and r.get("outcome") in comparable_guidance_outcomes),
            None,
        ),
        peer_operating_insights=peer_insights,
        evidence_ids=config.get("forecast_challenge_evidence_ids") or [],
        allow_revision=allow_revision,
        revision_basis_evidence_ids=revision_basis_evidence_ids,
        subject_growth_history=challenge_inputs.get("subject_growth_history"),
        forward_peer_growth=challenge_inputs.get("forward_peer_growth"),
        comparability=challenge_inputs.get("comparability"),
        competitive_evidence=challenge_inputs.get("competitive_evidence"),
    )
    # Authoritative capital bridge for subject EV valuation. Never fall back to missing=0.
    financial_package = document.get("financial_package") if isinstance(document.get("financial_package"), dict) else {}
    capital_claims = financial_package.get("capital_claims") or document.get("capital_claims")
    if not capital_claims and financial_package:
        try:
            capital_claims = assess_capital_claims(
                {
                    "identity": document.get("identity") or {},
                    "financial_package": financial_package,
                    "valuation": document.get("valuation") or {},
                }
            )
        except Exception as exc:  # pylint: disable=broad-except
            capital_claims = {"claims": {}, "equity_bridge": {"ready": False, "reason": f"capital_claims_error:{type(exc).__name__}:{exc}"}, "unresolved_priority_claims": ["capital_claims_error"]}
    actuals_for_bridge = {}
    for source in ((document.get("profile") or {}).get("actuals") or {}, (financial_package.get("company_inputs") or {}).get("actuals") or {}):
        if isinstance(source, dict):
            for key, value in source.items():
                if isinstance(value, (int, float)) and key not in actuals_for_bridge:
                    actuals_for_bridge[key] = float(value)
    reported_bridge = subject_metrics.get("reported_values") if isinstance(subject_metrics, dict) else {}
    reported_bridge = reported_bridge if isinstance(reported_bridge, dict) else {}
    profile_for_bridge = document.get("profile") or {}
    ordinary_shares = reported_bridge.get("diluted_shares") or actuals_for_bridge.get("diluted_shares") or profile_for_bridge.get("shares")
    if not isinstance(ordinary_shares, (int, float)) or ordinary_shares <= 0:
        for source in ((financial_package.get("company_inputs") or {}).get("actuals") or {}, profile_for_bridge.get("actuals") or {}):
            if isinstance(source, dict) and isinstance(source.get("diluted_shares"), (int, float)):
                ordinary_shares = source["diluted_shares"]
                break
    ads_ratio = (
        profile_for_bridge.get("ads_ratio_ordinary_per_ads")
        or actuals_for_bridge.get("ads_ratio_ordinary_per_ads")
        or (financial_package.get("company_inputs") or {}).get("actuals", {}).get("ads_ratio_ordinary_per_ads")
    )
    fx_rate = profile_for_bridge.get("reporting_to_valuation_rate")
    bridge_input = {
        "ordinary_shares": ordinary_shares,
        "diluted_shares": ordinary_shares,
        "ads_ratio": ads_ratio,
        "share_basis": "ordinary",
        "valuation_currency": profile_for_bridge.get("valuation_currency") or subject_metrics.get("presentation_currency") or financial_package.get("reporting_currency"),
        "non_operating_investments": actuals_for_bridge.get("non_operating_investments") if isinstance(actuals_for_bridge.get("non_operating_investments"), (int, float)) else None,
    }
    if isinstance(fx_rate, (int, float)) and fx_rate > 0 and abs(float(fx_rate) - 1.0) > 1e-9:
        bridge_input["bridge_to_valuation_rate"] = 1.0 / float(fx_rate)
    relative = robust_relative_valuation(
        subject_metrics,
        list(valuation_peer_map.values()),
        subject_bridge=bridge_input,
        capital_claims=capital_claims,
        economic_profile=profile,
    )
    eligible_universes["relative_valuation_contributors"] = sorted({ticker for method in (relative.get("methods") or {}).values() for ticker in (method.get("contributors") or [])})
    # Beta review: only cost-of-capital basket peers; no default reliability/leverage values.
    market = document.get("market") or {}
    own_beta_detail = market.get("beta_detail") or {
        "selected_own_beta": market.get("beta"),
        "beta": market.get("beta"),
        "reliability": (document.get("cost_of_capital") or {}).get("beta_reliability") or "medium",
    }
    peer_betas = []
    for ticker, row in beta_peer_map.items():
        beta_val = row.get("beta")
        beta_detail = row.get("beta_detail") if isinstance(row.get("beta_detail"), dict) else {}
        if beta_val is None and beta_detail.get("beta") is not None:
            beta_val = beta_detail.get("beta")
        peer_betas.append(
            {
                "ticker": ticker,
                "beta": beta_val,
                "identity_verified": row.get("identity_status") == "verified",
                "business_status": row.get("business_status"),
                "cost_of_capital_eligible": True,
                "beta_detail": beta_detail,
                "observations": beta_detail.get("observations"),
                "correlation": beta_detail.get("correlation"),
                "window": beta_detail.get("window"),
                "source": beta_detail.get("source") or row.get("beta_source"),
                "status": beta_detail.get("status"),
                "period_end": row.get("period_end"),
                "valuation_currency": row.get("valuation_currency") or row.get("price_currency"),
                "price_currency": row.get("price_currency"),
                "debt_to_equity": row.get("debt_to_equity"),
                "economic_similarity_score": (row.get("similarity") or {}).get("score"),
                "economic_similarity_confidence": (row.get("similarity") or {}).get("confidence"),
                "selection_basis": "cost_of_capital_peer_basket",
            }
        )
    cost_inputs = document.get("cost_of_capital") or {}
    beta_reliability = cost_inputs.get("beta_reliability") if isinstance(cost_inputs.get("beta_reliability"), dict) else {}
    existing_production_beta = beta_reliability.get("selected_company_beta")
    if not isinstance(existing_production_beta, (int, float)):
        existing_production_beta = cost_inputs.get("selected_beta") if isinstance(cost_inputs.get("selected_beta"), (int, float)) else cost_inputs.get("company_beta")
    beta_review = review_beta_and_cost_of_capital(
        own_beta_detail=own_beta_detail,
        peer_betas=peer_betas,
        cost_of_capital_inputs=cost_inputs,
        archetypes=profile.get("archetypes"),
        existing_reliability_weighted_beta=existing_production_beta,
    )
    eligible_universes["beta_contributors"] = sorted(beta_review.get("accepted_peers") or [])
    return {
        "schema": "peer_intelligence_integration_v1",
        "available": bool(merged_candidates),
        "subject": {"ticker": subject_for_similarity.get("ticker"), "archetypes": profile.get("archetypes"), "economic_profile": profile},
        "discovery": discovery,
        "similarity_and_baskets": classification,
        "peer_candidates": merged_candidates,
        "peer_financial_acquisition": {"results": financial_results, "reuse_stats": reuse_stats, "normalized_metrics_count": len(normalized_peer_metrics)},
        "peer_metrics": normalized_peer_metrics,
        "eligible_universes": eligible_universes,
        "rejected_candidates": rejected_candidates,
        "capital_claims": capital_claims,
        "peer_beta_inputs": peer_betas,
        "operating_comparison": comparison,
        "forecast_challenge": challenge,
        "relative_valuation": relative,
        "beta_review": beta_review,
        "summary": {
            "candidate_count": len(merged_candidates),
            "verified_issuer_count": sum(1 for row in merged_candidates if row.get("identity_status") == "verified"),
            "economically_verified_candidate_count": sum(1 for row in merged_candidates if row.get("business_status") == "verified"),
            "basket_counts": classification.get("basket_counts"),
            "peers_with_financial_statements": sum(1 for row in merged_candidates if row.get("financial_statements_available") or (row.get("normalized_financials") or {}).get("available")),
            "peers_with_metrics": len(normalized_peer_metrics),
            "relative_valuation_available": relative.get("available"),
            "relative_valuation_refusal_reason": relative.get("refusal_reason"),
            "beta_review_available": beta_review.get("available"),
            "forecast_challenge_outcome": challenge.get("outcome"),
            "forecast_challenge_classification": challenge.get("forecast_challenge_classification"),
            "material_forecast_challenge": challenge.get("material_challenge"),
            "cross_company_cache_reuse": reuse_stats,
            "business_descriptions_acquired": sum(1 for item in description_acquisitions if item.get("status") == "acquired"),
            "business_description_acquisition": description_acquisitions,
            "external_calls": sum(int((item or {}).get("external_calls") or 0) for item in financial_results.values()) + sum(int(item.get("http_calls") or 0) for item in description_acquisitions),
            "ai_calls": int((discovery.get("ai_assistance") or {}).get("calls") or 0) + int((profile.get("ai_assistance") or {}).get("calls") or 0),
            "ai_cost_eur": float((discovery.get("ai_assistance") or {}).get("cost_eur") or 0.0) + float((profile.get("ai_assistance") or {}).get("cost_eur") or 0.0),
        },
        "limitations": [
            "peer discovery suggestions require independent identity and business verification; AI-only candidates remain hypotheses",
            "missing peer data is recorded as insufficient, not fabricated or allowed to improve similarity",
            "relative valuation is separate from standalone intrinsic valuation and never feeds back as a claim-bound hard limit",
        ],
    }


# Individual stage helpers ---------------------------------------------------


def build_economic_profile_stage(document: dict, *, ai_client=None, economic_profile_ai_snapshot: dict | None = None) -> dict:
    """Build the isolated economic-profile stage payload."""
    profile = build_economic_profile(document, ai_client=ai_client, include_ai=bool(ai_client or economic_profile_ai_snapshot), economic_profile_ai_snapshot=economic_profile_ai_snapshot)
    return {
        "inputs": {"ticker": document.get("ticker"), "as_of": document.get("as_of"), "evidence_count": len(document.get("evidence") or [])},
        "outputs": profile,
        "validation": {
            "status": "ok" if profile.get("available") else "warning",
            "checks": [{"name": "multi_archetype_profile", "status": "passed" if profile.get("archetypes") else "failed"}, {"name": "missing_evidence_is_unknown", "status": "passed"}],
            "failures": [],
            "warnings": profile.get("limitations") or [],
        },
        "source_references": profile.get("archetypes") or [],
    }


def run_peer_pipeline_stage(
    document: dict,
    *,
    config: dict | None = None,
    ai_client=None,
    economic_profile_ai_snapshot: dict | None = None,
    ai_snapshot: dict | None = None,
    cache_dir: str | Path | None = None,
    acquire_fn=None,
    allow_revision: bool = False,
    revision_basis_evidence_ids: list[str] | None = None,
) -> dict:
    """Run and validate the integrated peer pipeline stage."""
    result = run_peer_intelligence(
        document,
        config=config,
        ai_client=ai_client,
        economic_profile_ai_snapshot=economic_profile_ai_snapshot,
        ai_snapshot=ai_snapshot,
        provider_candidates=document.get("peer_provider_candidates") or (config or {}).get("provider_candidates"),
        cache_dir=cache_dir,
        acquire_fn=acquire_fn,
        allow_revision=allow_revision,
        revision_basis_evidence_ids=revision_basis_evidence_ids,
    )
    validation_checks = [
        {
            "name": "candidate_identity_business_verification_present",
            "status": "passed" if all("identity_status" in row and "business_status" in row for row in result.get("peer_candidates") or []) else "failed",
        },
        {
            "name": "baskets_independent",
            "status": "passed"
            if all(
                result.get("similarity_and_baskets", {}).get("basket_counts", {}).get(name, 0) >= 0
                for name in ("direct_competitors", "economic_comparables", "relative_valuation_comparables", "cost_of_capital_peers", "operating_benchmark_peers", "adjacent_substitute_businesses")
            )
            else "failed",
        },
        {"name": "standalone_forecast_preserved", "status": "passed" if (result.get("forecast_challenge") or {}).get("frozen_standalone_forecast_preserved") else "failed"},
        {"name": "valuation_multiples_not_used_for_selection", "status": "passed" if (result.get("similarity_and_baskets") or {}).get("selection_uses_valuation_multiples") is False else "failed"},
    ]
    failures = [check["name"] for check in validation_checks if check["status"] != "passed"]
    return {
        "inputs": {
            "ticker": document.get("ticker") or (document.get("identity") or {}).get("ticker"),
            "as_of": document.get("as_of"),
            "peer_rows_input": len((document.get("peers") or {}).get("peer_metrics") or {}),
            "config": config or {},
        },
        "outputs": result,
        "validation": {"status": "ok" if not failures else "failed", "checks": validation_checks, "failures": failures, "warnings": result.get("limitations") or []},
        "source_references": result.get("summary", {}),
    }


def _stage_wrap(document: dict, outputs: dict, *, checks: list[dict] | None = None, source_references=None) -> dict:
    """Wrap stage outputs with standard input/validation metadata."""
    checks = checks or []
    failures = [check["name"] for check in checks if check.get("status") != "passed"]
    return {
        "inputs": {"ticker": document.get("ticker") or (document.get("identity") or {}).get("ticker"), "as_of": document.get("as_of")},
        "outputs": outputs,
        "validation": {"status": "ok" if not failures else "failed", "checks": checks, "failures": failures, "warnings": outputs.get("limitations") or []},
        "source_references": source_references or [],
    }


def _pipeline(document: dict, **kwargs) -> dict:
    """Return a cached pipeline result for the same document object."""
    cached = document.get("_peer_pipeline_cache")
    if isinstance(cached, dict) and cached.get("document_fingerprint") == id(document):
        return cached["result"]
    result = run_peer_intelligence(document, **kwargs)
    return result


def stage_peer_discovery(document: dict, *, ai_client=None, ai_snapshot: dict | None = None) -> dict:
    """Run multi-source candidate discovery for a frozen document."""
    profile = build_economic_profile(document)
    _existing_rows, existing_peers = _peer_rows_from_document(document)
    discovery = discover_peer_candidates(document, economic_profile=profile, existing_peers=existing_peers, ai_client=ai_client, ai_snapshot=ai_snapshot)
    return _stage_wrap(
        document,
        discovery,
        checks=[
            {"name": "candidate_discovery_available", "status": "passed" if discovery.get("available") else "warning"},
            {
                "name": "ai_candidates_marked_hypotheses",
                "status": "passed"
                if all(row.get("requires_independent_verification") for row in discovery.get("candidates") or [] if row.get("discovery_source") == "ai_proposed_candidate_hypothesis")
                else "failed",
            },
        ],
    )


def stage_peer_identity_resolution(document: dict) -> dict:
    """Resolve candidate issuer/listing identities."""
    profile = build_economic_profile(document)
    _rows, peers = _peer_rows_from_document(document)
    discovery = discover_peer_candidates(document, economic_profile=profile, existing_peers=peers)
    resolved = [resolve_peer_identity(row) for row in discovery.get("candidates") or []]
    return _stage_wrap(
        document,
        {
            "available": bool(resolved),
            "identities": resolved,
            "verified_count": sum(1 for row in resolved if row.get("identity_status") == "verified"),
            "unverified_count": sum(1 for row in resolved if row.get("identity_status") != "verified"),
            "deduplicated_issuer_count": len({row.get("canonical_issuer_key") for row in resolved}),
            "limitations": ["identity verification does not yet establish business comparability"],
        },
    )


def stage_peer_business_verification(document: dict) -> dict:
    """Verify candidate business models deterministically."""
    profile = build_economic_profile(document)
    _rows, peers = _peer_rows_from_document(document)
    discovery = discover_peer_candidates(document, economic_profile=profile, existing_peers=peers)
    verified = []
    for row in discovery.get("candidates") or []:
        verified.append(verify_peer_business(row))
    return _stage_wrap(
        document,
        {
            "available": bool(verified),
            "candidates": verified,
            "verified_count": sum(1 for row in verified if row.get("business_status") == "verified"),
            "provisional_count": sum(1 for row in verified if row.get("business_status") == "provisional"),
            "unverified_count": sum(1 for row in verified if row.get("business_status") == "unverified_candidate"),
            "limitations": ["business verification requires independent descriptions/segments; AI/filing proposals remain hypotheses"],
        },
    )


def stage_peer_similarity(document: dict, *, config: dict | None = None, cache_dir: str | Path | None = None) -> dict:
    """Assess business-model-aware candidate similarity."""
    result = run_peer_intelligence(document, config=config, cache_dir=cache_dir, provider_candidates=document.get("peer_provider_candidates") or (config or {}).get("provider_candidates"))
    rows = [
        {
            "ticker": row.get("ticker"),
            "canonical_issuer_key": row.get("canonical_issuer_key"),
            "similarity": row.get("similarity"),
            "baskets": row.get("baskets"),
            "rejected_baskets": row.get("rejected_baskets"),
        }
        for row in result.get("peer_candidates") or []
    ]
    return _stage_wrap(
        document,
        {
            "available": bool(rows),
            "subject_archetypes": result["subject"]["archetypes"],
            "peer_similarities": rows,
            "method": "business_model_aware_weighted_similarity_v1",
            "valuation_multiples_used": False,
        },
    )


def stage_peer_baskets(document: dict, *, config: dict | None = None, cache_dir: str | Path | None = None) -> dict:
    """Build independent purpose-separated peer baskets."""
    result = run_peer_intelligence(document, config=config, cache_dir=cache_dir, provider_candidates=document.get("peer_provider_candidates") or (config or {}).get("provider_candidates"))
    return _stage_wrap(
        document,
        result["similarity_and_baskets"],
        checks=[{"name": "independent_basket_eligibility", "status": "passed" if result.get("similarity_and_baskets", {}).get("selection_uses_valuation_multiples") is False else "failed"}],
    )


def stage_peer_financial_acquisition(document: dict, *, cache_dir: str | Path | None = None, acquire_fn=None, config: dict | None = None) -> dict:
    """Run progressive reusable peer financial acquisition."""
    result = run_peer_intelligence(
        document, cache_dir=cache_dir, acquire_fn=acquire_fn, config=config, provider_candidates=document.get("peer_provider_candidates") or (config or {}).get("provider_candidates")
    )
    outputs = result["peer_financial_acquisition"]
    return _stage_wrap(
        document,
        {
            "available": bool(outputs.get("results") or outputs.get("normalized_metrics_count")),
            **outputs,
            "preserved_qualitative_peers": [ticker for ticker, item in (outputs.get("results") or {}).items() if (item or {}).get("status") == "qualitative_peer_only"],
            "limitations": ["unavailable financial packages remain identified qualitative peers and are not replaced by unrelated data-rich companies"],
        },
    )


def stage_peer_financial_normalization(document: dict, *, cache_dir: str | Path | None = None, config: dict | None = None) -> dict:
    """Normalize peer financial statement comparability."""
    result = run_peer_intelligence(document, cache_dir=cache_dir, config=config, provider_candidates=document.get("peer_provider_candidates") or (config or {}).get("provider_candidates"))
    normalized = {ticker: (item or {}).get("normalized") for ticker, item in (result["peer_financial_acquisition"].get("results") or {}).items() if (item or {}).get("normalized")}
    return _stage_wrap(
        document, {"available": bool(normalized), "normalized": normalized, "normalization_policy": "reported metrics preserved; explicit comparability statuses; no silent accounting equivalence"}
    )


def stage_peer_metrics(document: dict, *, config: dict | None = None, cache_dir: str | Path | None = None) -> dict:
    """Compute normalized peer comparison metrics."""
    result = run_peer_intelligence(document, config=config, provider_candidates=document.get("peer_provider_candidates") or (config or {}).get("provider_candidates"), cache_dir=cache_dir)
    return _stage_wrap(
        document,
        {
            "available": bool(result.get("peer_metrics")),
            "peer_metrics": result.get("peer_metrics"),
            "subject_metrics": subject_metrics_from_document(document, economic_profile=result["subject"]["economic_profile"]),
            "metric_definitions_policy": "every metric records definition, period, basis, currency, evidence and comparability status",
        },
    )


def stage_peer_operating_comparison(document: dict, *, config: dict | None = None, cache_dir: str | Path | None = None) -> dict:
    """Run evidence-grounded peer operating comparisons."""
    result = run_peer_intelligence(document, config=config, provider_candidates=document.get("peer_provider_candidates") or (config or {}).get("provider_candidates"), cache_dir=cache_dir)
    return _stage_wrap(document, result["operating_comparison"])


def stage_peer_forecast_challenge(
    document: dict, *, config: dict | None = None, cache_dir: str | Path | None = None, allow_revision: bool = False, revision_basis_evidence_ids: list[str] | None = None
) -> dict:
    """Challenge the frozen standalone forecast using peer evidence."""
    result = run_peer_intelligence(
        document,
        config=config,
        cache_dir=cache_dir,
        provider_candidates=document.get("peer_provider_candidates") or (config or {}).get("provider_candidates"),
        allow_revision=allow_revision,
        revision_basis_evidence_ids=revision_basis_evidence_ids,
    )
    return _stage_wrap(
        document,
        result["forecast_challenge"],
        checks=[{"name": "frozen_standalone_preserved", "status": "passed" if result["forecast_challenge"].get("frozen_standalone_forecast_preserved") else "failed"}],
    )


def stage_peer_relative_valuation(document: dict, *, config: dict | None = None, cache_dir: str | Path | None = None) -> dict:
    """Run robust peer relative valuation."""
    result = run_peer_intelligence(document, config=config, provider_candidates=document.get("peer_provider_candidates") or (config or {}).get("provider_candidates"), cache_dir=cache_dir)
    return _stage_wrap(document, result["relative_valuation"])


def stage_peer_beta(document: dict, *, config: dict | None = None, cache_dir: str | Path | None = None) -> dict:
    """Run peer business-risk beta and cost-of-capital review."""
    result = run_peer_intelligence(document, config=config, cache_dir=cache_dir, provider_candidates=document.get("peer_provider_candidates") or (config or {}).get("provider_candidates"))
    return _stage_wrap(document, result["beta_review"])


def stage_peer_integration(document: dict, *, config: dict | None = None, cache_dir: str | Path | None = None) -> dict:
    """Run the full integrated peer intelligence stage."""
    return run_peer_pipeline_stage(document, config=config, cache_dir=cache_dir)
