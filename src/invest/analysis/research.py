"""Generic company research integration reusing M4 AI roles, business classification and red-flag logic."""

# ruff: noqa: E501
# pylint: disable=line-too-long

from __future__ import annotations

from ..company.analysis import (
    _financial_metrics,
    _red_flags,
    _run_ai_roles,
)
from ..conditions.sectors import SECTOR_PROXIES
from .classification import classify_business, is_boilerplate_or_cover
from .evidence import EVIDENCE_KIND_PRIORITY

BUSINESS_KEYWORDS = (
    "business",
    "product",
    "service",
    "segment",
    "customer",
    "platform",
    "subscription",
    "licens",
    "manufactur",
    "equipment",
    "drug",
    "pipeline",
    "network",
    "payment",
    "transaction",
    "chip",
    "gpu",
    "accelerator",
    "content",
    "streaming",
    "semiconductor",
)
RISK_KEYWORDS = (
    "risk factor",
    "litigation",
    "investigation",
    "regulatory",
    "antitrust",
    "export control",
    "sanction",
    "tariff",
    "privacy",
    "cybersecurity",
    "restatement",
    "material weakness",
    "impairment",
    "recall",
    "product liability",
)


def _canonical_sector_id(label: str) -> str | None:
    """Map a free-text sector label (SIC-derived or provider) to a canonical sector_id.

    Returns ``None`` when the label cannot be resolved so callers can keep the sector explicitly
    unresolved instead of silently selecting an unrelated default sector.
    """
    text = str(label or "").strip().lower()
    if not text:
        return None
    # Direct sector_id or name match against the monitored proxies, plus common synonyms.
    for _symbol, _ticker, name, sector_id in SECTOR_PROXIES:
        if sector_id in text or name.lower() in text:
            return sector_id
    synonyms = {
        "information_technology": ("technology", "tech", "software", "semiconductor", "internet", "information technology"),
        "communication_services": ("communication", "media", "telecom", "streaming", "entertainment", "publishing"),
        "consumer_discretionary": ("consumer discretionary", "retail", "automotive", "apparel", "restaurant"),
        "consumer_staples": ("consumer staples", "packaged", "beverages", "food"),
        "financials": ("financial", "bank", "insurance", "credit"),
        "industrials": ("industrial", "machinery", "aerospace", "defense", "transportation"),
        "health_care": ("health", "pharma", "biotech", "medical"),
        "energy": ("energy", "oil", "gas", "petroleum"),
        "utilities": ("utilit", "electric", "power"),
        "real_estate": ("real estate", "reit"),
        "materials": ("materials", "chemical", "steel", "metals", "mining"),
    }
    for sector_id, keys in synonyms.items():
        if any(key in text for key in keys):
            return sector_id
    return None


def _conditions_summary(conditions_report: dict, market: dict) -> dict:
    region = str(market.get("country") or "United States").lower()
    regional_map = conditions_report.get("regional_conditions") or {}
    region_alias = {
        "united states": "us",
        "usa": "us",
        "us": "us",
        "germany": "europe",
        "france": "europe",
        "italy": "europe",
        "spain": "europe",
        "netherlands": "europe",
        "united kingdom": "europe",
        "china": "asia",
        "japan": "asia",
        "india": "asia",
        "taiwan": "asia",
        "south korea": "asia",
    }
    regional_key = region_alias.get(region, region)
    regional = regional_map.get(regional_key) if isinstance(regional_map, dict) else None
    if not regional and isinstance(regional_map, dict):
        for key, value in regional_map.items():
            if region[:3] in str(key).lower() or str(key).lower() in region or str(key).lower() == regional_key:
                regional = value
                break
    if not regional and isinstance(regional_map, dict):
        regional = regional_map.get("global") or regional_map.get("us")
    sector_conditions = conditions_report.get("sector_conditions") or {}
    sectors = sector_conditions.get("sectors") if isinstance(sector_conditions, dict) else None
    sector = None
    sector_resolution = "provided_without_index"
    if isinstance(sectors, list):
        # Check whether the panel itself carries a sector-id caveat (e.g. Materials shown by default).
        canonical = _canonical_sector_id(market.get("sector") or "")
        sector_resolution = "unresolved_sector_label" if canonical is None else "matched_canonical_sector"
        if canonical is not None:
            for row in sectors:
                if str(row.get("sector_id", "")).lower() == canonical or canonical in str(row.get("sector_id", "")).lower():
                    sector = row
                    break
        # Never silently select an unrelated default sector (previously sectors[0] => Materials/XLB).
    elif isinstance(sector_conditions, dict):
        sector = sector_conditions
        sector_resolution = "provided_without_index"
    event = conditions_report.get("event_duration") or {}
    return {
        "as_of": conditions_report.get("as_of"),
        "region": region,
        "macro_summary": {
            k: v
            for k, v in (regional or {}).get("macro", {}).items()
            if k
            in (
                "region",
                "currency",
                "policy_rate",
                "hicp",
                "inflation",
                "employment",
                "headline_cpi_yoy",
                "core_cpi_yoy",
                "unemployment_rate",
                "industrial_production_yoy",
                "consumer_sentiment",
                "curve_10y_2y",
                "real_yield_10y",
                "hy_credit_spread",
                "financial_conditions",
                "brent_oil",
            )
        }
        if isinstance(regional, dict)
        else None,
        "market_risk": (regional or {}).get("market_risk") if isinstance(regional, dict) else None,
        "risk_bands": (conditions_report.get("structured_inputs") or {}).get("risk_bands"),
        "sector": sector,
        "sector_resolution": sector_resolution if sector is not None else "unresolved_no_sector_match",
        "sector_requested": market.get("sector"),
        "conditions_source": conditions_report.get("conditions_source"),
        "conditions_status": conditions_report.get("status"),
        "conditions_stale_series": conditions_report.get("stale_series"),
        "conditions_unavailable_reason": conditions_report.get("conditions_unavailable_reason"),
        "event_duration": {
            "event_id": event.get("event_id"),
            "jurisdiction": event.get("jurisdiction"),
            "probability_basis": event.get("probability_basis"),
            "expected_duration_months": (event.get("duration_model") or {}).get("expected_duration_months"),
        },
        "condition_ids": (conditions_report.get("structured_inputs") or {}).get("condition_ids"),
    }


def _facts_for_m4(profile: dict, history: list[dict], _company_inputs: dict) -> dict:
    actuals = profile.get("actuals") or {}
    ticker = str(profile.get("ticker") or "").upper()
    rows = sorted(history or [], key=lambda row: str(row.get("period_end")))
    prior_revenue = None
    if len(rows) >= 2 and (rows[-2].get("metrics") or {}).get("revenue"):
        prior_revenue = float(rows[-2]["metrics"]["revenue"])
    facts = {
        "revenue": actuals.get("revenue"),
        "operating_income": actuals.get("operating_income"),
        "net_income": actuals.get("net_income"),
        "operating_cash_flow": actuals.get("operating_cash_flow"),
        "capex": actuals.get("capex"),
        "assets": actuals.get("total_assets"),
        "total_debt": actuals.get("total_debt"),
        "equity": actuals.get("stockholders_equity"),
        "cash_and_equivalents": actuals.get("cash_and_investments", actuals.get("cash_and_equivalents")),
        "prior_revenue": prior_revenue,
        "operating_margin": (float(actuals["operating_income"]) / float(actuals["revenue"])) if actuals.get("revenue") and actuals.get("operating_income") is not None else None,
        "benchmark_history": rows,
        "_evidence_ids": {
            "revenue": f"FACT_{ticker}_REVENUE",
            "operating_income": f"FACT_{ticker}_OPERATING_INCOME",
            "net_income": f"FACT_{ticker}_NET_INCOME",
            "operating_cash_flow": f"FACT_{ticker}_OPERATING_CASH_FLOW",
            "capex": f"FACT_{ticker}_CAPEX",
            "total_debt": f"FACT_{ticker}_TOTAL_DEBT",
            "assets": f"FACT_{ticker}_TOTAL_ASSETS",
            "cash_and_equivalents": f"FACT_{ticker}_CASH_AND_EQUIVALENTS",
        },
    }
    return facts


def _select_role_evidence(evidence: list[dict]) -> list[dict]:
    """Select role evidence by kind priority, but guarantee material guidance/management evidence
    reaches the roles even when the corpus is large (evidence routing, not a first-N cutoff)."""
    ranked = sorted(evidence, key=lambda record: (EVIDENCE_KIND_PRIORITY.get(record.get("kind"), 9), -len(str(record.get("text") or ""))))
    selected = ranked[:26]
    selected_ids = {record.get("evidence_id") for record in selected}
    guidance_terms = ("guidance", "outlook", "expects", "expect", "target", "full year", "full-year", "we reaffirm", "raised", "guidance range", "operating cash flow")
    material = [record for record in ranked if record.get("evidence_id") not in selected_ids and any(term in str(record.get("text") or "").lower() for term in guidance_terms)]
    return selected + material[:6]


def company_role_inputs(
    *,
    profile: dict,
    company_inputs: dict,
    history: list[dict],
    evidence: list[dict],
    conditions_report: dict,
    market: dict,
    peers: dict,
    financial_data_quality: dict,
) -> tuple[dict, list[dict], dict, dict, dict]:
    """Assemble the company-research role inputs (company, role evidence, facts, metrics, conditions).

    Shared by the production research path and the offline role-evaluation/measurement utilities so a prompt
    change can be evaluated for one role against frozen report data without re-running the pipeline.
    """
    facts = _facts_for_m4(profile, history, company_inputs)
    facts["_metric_periods"] = (financial_data_quality or {}).get("metric_periods") or {}
    metrics = _financial_metrics(facts)
    role_evidence = _select_role_evidence(evidence)
    conditions_ctx = _conditions_summary(conditions_report, market)
    company = {
        "company_id": profile["company_id"],
        "name": profile.get("name"),
        "region": str(market.get("country") or "global"),
        "sector_id": str(market.get("sector") or "unknown"),
        "_evidence": role_evidence,
        "guidance": [],
        "segments": [],
        "_peer_candidate_context": [
            {
                "company_id": ticker.lower(),
                "name": row.get("name"),
                "ticker": ticker,
                "region": row.get("country") or "",
                "description": f"{row.get('name')} {row.get('industry') or ''}",
                "metrics_available": True,
            }
            for ticker, row in sorted((peers.get("peer_metrics") or {}).items())
            if row.get("included")
        ],
    }
    return company, role_evidence, facts, metrics, conditions_ctx


def build_company_research(
    *,
    profile: dict,
    company_inputs: dict,
    history: list[dict],
    evidence: list[dict],
    conditions_report: dict,
    market: dict,
    peers: dict,
    financial_data_quality: dict,
    ai_client=None,
) -> dict:
    """Build business, management, guidance, red-flag, news, geopolitical and sector/cycle analysis."""
    company, role_evidence, facts, metrics, conditions_ctx = company_role_inputs(
        profile=profile,
        company_inputs=company_inputs,
        history=history,
        evidence=evidence,
        conditions_report=conditions_report,
        market=market,
        peers=peers,
        financial_data_quality=financial_data_quality,
    )
    ai_outputs, ai_status = _run_ai_roles(ai_client, company, role_evidence, facts, metrics, conditions_ctx, {})
    classification = classify_business(role_evidence, profile=profile, ai_business_payload=ai_outputs.get("business_model"))
    business_model = classification.classification
    deterministic_flags = _red_flags(company, facts, metrics, [record["evidence_id"] for record in role_evidence])
    # Add evidence-grounded risk keyword flags not covered by M4 deterministic checks.
    for keyword in RISK_KEYWORDS:
        matches = [record for record in role_evidence if keyword in str(record.get("text") or "").lower()]
        if not matches:
            continue
        existing = any(keyword in str(flag.get("statement", "")).lower() for flag in deterministic_flags)
        if existing:
            continue
        deterministic_flags.append(
            {
                "name": f"evidence_keyword:{keyword.replace(' ', '_')}",
                "status": "flagged",
                "severity": "medium",
                "statement": f"Filing/release evidence discusses {keyword}; assess materiality and quantification.",
                "evidence_ids": [matches[0]["evidence_id"]],
                "category": "fact",
                "consequence": "Potential legal, regulatory, operational or financial risk requiring monitoring.",
                "resolution": "Review cited passage and quantify exposure where possible.",
            }
        )
    # Financial data-quality and claims red flags.
    fq = financial_data_quality or {}
    annual_recon = fq.get("annual_reconciliation") or {}
    if annual_recon.get("warnings"):
        deterministic_flags.append(
            {
                "name": "annual_interim_reconciliation",
                "status": "flagged",
                "severity": "medium",
                "statement": f"Annual SEC/FMP reconciliation has {len(annual_recon['warnings'])} warning(s).",
                "evidence_ids": [],
                "category": "estimate",
                "consequence": "Anchor financial values may differ by source or period.",
                "resolution": "Inspect reconciliation table and reconcile differences.",
            }
        )
    interim = fq.get("interim_reconciliation") or {}
    if not interim.get("available"):
        deterministic_flags.append(
            {
                "name": "interim_numeric_unavailable",
                "status": "flagged",
                "severity": "medium",
                "statement": "Quarterly/interim numeric statements unavailable; annual anchors used with qualitative current filings.",
                "evidence_ids": [],
                "category": "unknown",
                "consequence": "Latest run-rate or subsequent deterioration may not be reflected in forecast anchors.",
                "resolution": "Acquire interim statements from filing exhibits or a provider with foreign-statement access.",
            }
        )
    stale = list((company_inputs.get("stale_metrics") or {}).keys())
    if stale:
        deterministic_flags.append(
            {
                "name": "stale_xbrl_facts_rejected",
                "status": "flagged",
                "severity": "low",
                "statement": f"Stale XBRL metrics rejected: {', '.join(stale[:8])}.",
                "evidence_ids": [],
                "category": "fact",
                "consequence": "Missing current facts may force alternative-source or bounded assumptions.",
                "resolution": "Verify current values from latest filing or alternative source.",
            }
        )
    claim_issues = [
        key
        for key, status in (company_inputs.get("actuals", {}).get("claim_statuses") or {}).items()
        if status not in {"verified", "verified_zero", "verified_fmp_alternative", "verified_fmp_alternative_zero", "verified_embedded_in_total_debt", "not_applicable_bound_zero"}
    ]
    if claim_issues:
        deterministic_flags.append(
            {
                "name": "unresolved_claim_bridge_items",
                "status": "flagged",
                "severity": "medium",
                "statement": f"Claim bridge includes unresolved/bounded items: {', '.join(claim_issues)}.",
                "evidence_ids": [],
                "category": "estimate",
                "consequence": "Equity value is conditional on bounded or zero-assumed claims.",
                "resolution": "Reconcile claims or apply published claim-bound range.",
            }
        )
    news_items = [
        {
            "evidence_id": record["evidence_id"],
            "title": str(record.get("text") or "")[:240],
            "publisher": record.get("publisher"),
            "source_url": record.get("source_url"),
            "locator": record.get("locator"),
            "kind": record.get("kind"),
        }
        for record in evidence
        if (
            record.get("kind") in {"news_headline", "earnings_release_excerpt"} or (record.get("kind") == "filing_excerpt" and any(form in str(record.get("locator") or "") for form in ("8-K", "6-K")))
        )
        and not is_boilerplate_or_cover(str(record.get("text") or ""))
    ]
    # Deterministic summary blocks usable even if AI roles fail.
    business_claims = (ai_outputs.get("business_model") or {}).get("claims", [])
    segment_claims = (ai_outputs.get("segments_and_moat") or {}).get("claims", [])
    management_claims = (ai_outputs.get("financials_management_guidance") or {}).get("claims", [])
    red_flag_claims = (ai_outputs.get("red_flags") or {}).get("claims", [])
    news_claims = (ai_outputs.get("news_and_conditions") or {}).get("claims", [])
    synthesis_claims = (ai_outputs.get("synthesis") or {}).get("claims", [])
    guidance_records = [
        record
        for record in role_evidence
        if record.get("kind") in {"filing_excerpt", "earnings_release_excerpt"}
        and any(term in str(record.get("text") or "").lower() for term in ("guidance", "outlook", "expects", "target", "full year"))
    ]
    return {
        "source": "Reused Milestone 4 AI roles + deterministic business classification, financial metrics and red-flag rules applied to dynamically acquired evidence.",
        "business_model": {
            "classification": business_model,
            "tags": classification.tags,
            # Canonical fields are stored once here so downstream consumers never need to
            # recompute an archetype from the (volatile) legacy label+tags.
            "canonical_archetype": classification.canonical_archetype,
            "canonical_evidence": classification.canonical_evidence,
            "canonical_conflicts": (classification.canonical_evidence or {}).get("conflicts", []),
            "classification_source": classification.source,
            "classification_evidence_ids": classification.evidence_ids[:20],
            "classification_scoping": {
                "scoping_enabled": classification.scoping_enabled,
                "business_excerpt_count": classification.business_excerpt_count,
                "note": classification.note,
            },
            "claims": business_claims,
            "segments_and_moat_claims": segment_claims,
            "summary": " ".join(str(c.get("statement")) for c in business_claims[:3]) or f"{profile.get('name')} classified as {business_model}; segment detail requires filing excerpts/AI claims.",
        },
        "financial_position": {
            "facts": {k: v for k, v in facts.items() if k not in {"_evidence_ids", "benchmark_history"}},
            "metrics": metrics,
            "claims": management_claims,
            "annual_reconciliation": annual_recon,
            "interim_reconciliation": interim,
            "subsequent_filings": fq.get("subsequent_filings", []),
            "fx_translation": fq.get("fx_translation"),
            "ads_ratio": (fq.get("listing_security") or {}).get("ads_ratio_estimate"),
        },
        "management_and_governance": {
            "claims": management_claims,
            "guidance_evidence_count": len(guidance_records),
            "guidance_evidence_ids": [record["evidence_id"] for record in guidance_records[:6]],
            "assessment_basis": "Filing excerpts covering management, board, governance, compensation, capital allocation and guidance; AI claims citation-validated by M4 role runner.",
        },
        "management_guidance_and_accuracy": {
            "guidance_evidence_count": len(guidance_records),
            "guidance_evidence_ids": [record["evidence_id"] for record in guidance_records[:6]],
            "historical_indicators": {"revenue_cagr": (financial_data_quality or {}).get("history_cagr") if isinstance(financial_data_quality, dict) else None, "history": history[-5:]},
            "claims": management_claims,
            "limitation": "Numeric guidance-vs-actual accuracy requires structured historical guidance ranges; evidence snippets and historical actuals are exposed for review where numerical guidance was not structured.",
        },
        "red_flags": deterministic_flags,
        "ai_red_flag_claims": red_flag_claims,
        "news_and_material_developments": {
            "items": news_items[:10],
            "claims": news_claims,
            "count": len(news_items),
        },
        "geopolitical_and_regulatory_exposure": {
            "risk_evidence": [
                {"evidence_id": record["evidence_id"], "locator": record.get("locator"), "text": str(record.get("text") or "")[:500]}
                for record in role_evidence
                if any(
                    term in str(record.get("text") or "").lower()
                    for term in ("tariff", "export control", "sanction", "antitrust", "regulatory", "privacy", "geopolitical", "china", "europe", "jurisdiction")
                )
            ][:8],
            "shared_conditions": conditions_ctx.get("event_duration"),
            "claims": [*red_flag_claims, *news_claims],
        },
        "sector_and_cycle": {
            "sector": market.get("sector"),
            "industry": market.get("industry"),
            "shared_conditions": conditions_ctx.get("sector"),
            "conditions_source": conditions_ctx.get("conditions_source"),
            "conditions_status": conditions_ctx.get("conditions_status"),
            "conditions_stale_series": conditions_ctx.get("conditions_stale_series"),
            "macro_summary": conditions_ctx.get("macro_summary"),
            "market_risk": conditions_ctx.get("market_risk"),
            "peer_medians": {name: basket.get("median") for name, basket in (peers.get("baskets") or {}).items()},
            "claims": news_claims,
        },
        "synthesis_claims": synthesis_claims,
        "ai_roles": {"status": ai_status, "outputs": ai_outputs},
        "unknowns": [text for role_payload in ai_outputs.values() for text in (role_payload.get("unknowns") or [])],
    }
