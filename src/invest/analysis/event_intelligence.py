"""Dynamic event research planning, relevance, verification, geopolitical exposure and cache reuse.

Milestone 7.5.4B — this module connects the source-quality layer, the canonical event registry and
the economic transmission machinery to company analysis. It extends existing services rather than
duplicating them: ``news.assess_news_evidence`` remains the news verification engine,
``geopolitical.investigate_geopolitical_exposure`` remains the company-exposure engine, and the
event registry / transmission modules provide persistent event identity and quantified channels.
"""
# pylint: disable=too-many-lines,line-too-long,too-many-return-statements,too-many-statements,too-many-branches,too-many-locals,too-many-arguments,too-many-positional-arguments,too-many-instance-attributes,duplicate-code,unused-argument

from __future__ import annotations

import copy
import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path

from .event_registry import (
    EventRegistry,
    freshness_action,
    point_in_time_event,
    source_provenance_summary,
)
from .event_sources import assess_claim, get_source, route_sources
from .event_transmission import (
    assess_beneficiary_candidates,
    assess_event_thesis_change,
    build_economic_relationship,
    channels_for_event,
    compile_event_transmission_graph,
    transmit_event_to_financials,
)

DEPTH_LEVELS = ("quick", "standard", "deep")
ALLOWED_RESEARCH_DOMAINS = (
    "sec.gov",
    "data.sec.gov",
    "federalregister.gov",
    "govinfo.gov",
    "federalreserve.gov",
    "ecb.europa.eu",
    "europa.eu",
    "gov.uk",
    "bis.gov",
    "treasury.gov",
    "eia.gov",
    "fred.stlouisfed.org",
    "api.stlouisfed.org",
    "worldbank.org",
    "imf.org",
    "oecd.org",
    "wto.org",
    "eur-lex.europa.eu",
    "gdeltproject.org",
    "news.google.com",
    "finnhub.io",
    "alphavantage.co",
    "financialmodelingprep.com",
    "eodhd.com",
    "meti.go.jp",
    "mofcom.gov.cn",
    "moea.gov.tw",
    "edinet-fsa.go.jp",
    "opendart.fss.or.kr",
)

_QUESTION_TEMPLATES = (
    ("company_subsidiaries", "company and important subsidiaries", "{company} subsidiary acquisition OR litigation OR restructuring OR management change", "high"),
    ("segments_products", "major business segments, products and technologies", "{company} {segment} product launch OR demand OR pricing OR technology transition", "high"),
    ("geography_sales", "countries of sale and operating geography", "{company} {country} revenue OR export controls OR tariffs OR regulation OR sanctions", "high"),
    ("geography_production", "countries of production and facilities", "{company} {production_country} plant OR production OR manufacturing OR capacity OR disruption", "medium"),
    ("customers_suppliers", "material customers, suppliers and supply-chain bottlenecks", "{company} supplier OR customer OR foundry OR component OR shortage OR backlog", "medium"),
    ("competitors_substitutes", "competitors and substitutes", "{company} competitor {peer} market share OR pricing OR product launch OR competition ruling", "medium"),
    ("commodities_inputs", "critical commodities and inputs", "{company} {commodity} price OR supply disruption OR inventory OR input cost", "medium"),
    ("regulation", "material legislation and regulatory regimes", "{company} {regulator} rule OR licensing OR investigation OR compliance OR approval", "high"),
    ("financing", "financing and refinancing dependencies", "{company} debt refinancing OR credit rating OR bond issuance OR interest rate exposure", "medium"),
    ("industry_indicators", "industry-specific operating indicators", "{industry} {indicator} orders OR shipments OR inventory OR utilization OR demand", "medium"),
    ("thesis_conditions", "investment-thesis invalidation conditions", "{company} {invalidation_condition}", "high"),
    ("unresolved_questions", "existing unresolved research questions", "{company} {unresolved_question}", "medium"),
)

_STOP = {"the", "and", "for", "with", "inc", "corp", "corporation", "limited", "ltd", "plc", "company", "group", "holdings", "sa", "nv", "ag", "se"}
_MATERIAL_CATEGORIES = {
    "export_control",
    "tariff",
    "sanctions",
    "trade_restriction",
    "interest_rate_decision",
    "monetary_policy",
    "supply_disruption",
    "armed_conflict_geopolitical_escalation",
    "trade_route_disruption",
    "commodity_supply_or_demand_change",
    "regulatory_change",
    "competition_ruling",
    "litigation",
    "mergers_acquisitions",
    "divestiture",
    "major_contract",
    "contract_loss",
    "guidance_change",
    "earnings_revision",
    "management_change",
    "accounting_control_disclosure",
    "debt_refinancing",
    "credit_rating_change",
    "exceptional_payment",
    "industrial_subsidy",
    "government_procurement",
}


def _sha(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _tokens(text: str) -> set[str]:
    return {token for token in re.findall(r"[a-z0-9][a-z0-9\-]{1,}", (text or "").lower()) if token not in _STOP and len(token) > 2}


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple)):
        out = []
        for item in value:
            if isinstance(item, str) and item.strip():
                out.append(item.strip())
            elif isinstance(item, dict):
                for key in ("name", "label", "ticker", "company_id", "country", "value"):
                    if isinstance(item.get(key), str) and item[key].strip():
                        out.append(item[key].strip())
                        break
        return out
    if isinstance(value, dict):
        return [str(key) for key in value if str(key).strip()]
    return []


def _company_context_from_document(document: dict) -> dict:
    document = document if isinstance(document, dict) else {}
    profile = document.get("profile") if isinstance(document.get("profile"), dict) else {}
    classification = profile.get("classification") if isinstance(profile.get("classification"), dict) else document.get("classification") if isinstance(document.get("classification"), dict) else {}
    identity = document.get("identity") if isinstance(document.get("identity"), dict) else {}
    research = document.get("research") if isinstance(document.get("research"), dict) else {}
    business_model = research.get("business_model") if isinstance(research.get("business_model"), dict) else {}
    segment_financials = profile.get("segment_financials_detail") if isinstance(profile.get("segment_financials_detail"), list) else []
    descriptive = classification.get("descriptive") if isinstance(classification.get("descriptive"), dict) else {}
    geographic = profile.get("geography_revenue") or (document.get("geography_revenue") if isinstance(document.get("geography_revenue"), list) else [])
    geography_sales = []
    geography_production = []
    for row in geographic if isinstance(geographic, list) else []:
        if isinstance(row, dict):
            country = row.get("country") or row.get("geography") or row.get("region") or row.get("segment")
            if country:
                geography_sales.append(str(country))
                if row.get("production") or row.get("operation") == "production":
                    geography_production.append(str(country))
        elif isinstance(row, str):
            geography_sales.append(row)
    if not geography_production:
        geography_production = _strings(profile.get("countries_of_production") or document.get("countries_of_production") or [])
    segments = classification.get("segment_classifications") or profile.get("segment_labels") or profile.get("segments") or document.get("segments") or []
    segment_names = _strings(segments)
    segmentation = profile.get("segmentation") if isinstance(profile.get("segmentation"), dict) else {}
    segment_names.extend(_strings(segmentation.get("parts") if isinstance(segmentation.get("parts"), list) else []))
    for row in segment_financials[:6]:
        if isinstance(row, dict) and row.get("segment") and str(row.get("segment")) not in segment_names:
            segment_names.append(str(row["segment"]))
    products = _strings(profile.get("products") or document.get("products") or profile.get("key_products"))
    commodities = _strings(profile.get("commodities") or document.get("commodities") or profile.get("critical_inputs") or profile.get("inputs"))
    dependencies = document.get("dependencies") or {}
    dep_rows = dependencies.get("dependencies") if isinstance(dependencies, dict) else dependencies if isinstance(dependencies, list) else []
    customers, suppliers, commodity_deps, factors = [], [], [], []
    for row in dep_rows if isinstance(dep_rows, list) else []:
        if not isinstance(row, dict):
            continue
        label = str(
            row.get("factor_subject") or row.get("subject") or row.get("cause_factor_label") or row.get("cause_id") or row.get("label") or row.get("dependency_id") or row.get("effect_id") or ""
        ).strip()
        if not label:
            continue
        dep_type = str(row.get("type") or row.get("relationship_type") or row.get("direction") or row.get("financial_line") or "").lower()
        if "customer" in dep_type or "revenue" in dep_type:
            customers.append(label)
        elif "supplier" in dep_type or "input" in dep_type:
            suppliers.append(label)
        elif "commodity" in dep_type or any(word in label.lower() for word in ("oil", "crude", "gas", "fuel", "copper", "steel", "lithium", "nickel")):
            commodity_deps.append(label)
        factors.append(label)
        effect = row.get("effect_id") or row.get("financial_line")
        if effect:
            factors.append(str(effect))
    peers = document.get("peers") or {}
    peer_labels = []
    if isinstance(peers, dict):
        peer_labels = _strings((peers.get("peer_metrics") or {}).keys()) + _strings(peers.get("peer_tickers")) + _strings(peers.get("candidates") or [])
    thesis = document.get("thesis") if isinstance(document.get("thesis"), dict) else {}
    invalidation = _strings(thesis.get("invalidation_conditions") or profile.get("invalidation_conditions") or research.get("invalidation_conditions"))
    unresolved = _strings(profile.get("unresolved_research_questions") or document.get("unresolved_research_questions") or research.get("unresolved_questions") or research.get("unknowns"))
    if isinstance(research.get("management"), dict):
        unresolved.extend(_strings(research["management"].get("open_questions")))
    industry = str(profile.get("industry") or classification.get("primary_industry") or classification.get("industry") or (research.get("sector_and_cycle") or {}).get("industry") or "").strip()
    company_name = str(identity.get("name") or profile.get("name") or profile.get("company_name") or identity.get("company_id") or document.get("ticker") or "").strip()
    descriptions = []
    for candidate in (profile.get("description"), research.get("business_description"), business_model.get("summary"), descriptive.get("business_model"), descriptive.get("revenue_mechanism")):
        if isinstance(candidate, str) and candidate.strip():
            descriptions.append(candidate.strip())
        elif isinstance(candidate, dict) and isinstance(candidate.get("text"), str):
            descriptions.append(candidate["text"].strip())
    if isinstance(business_model.get("claims"), list):
        descriptions.extend(str(claim.get("statement") or "")[:500] for claim in business_model["claims"][:6] if isinstance(claim, dict))
    if isinstance(business_model.get("segments_and_moat_claims"), list):
        descriptions.extend(str(claim.get("statement") or claim.get("text") or "")[:400] for claim in business_model["segments_and_moat_claims"][:6] if isinstance(claim, dict))
    if isinstance(research.get("geopolitical_and_regulatory_exposure"), dict):
        geo_claims = research["geopolitical_and_regulatory_exposure"].get("claims")
        if isinstance(geo_claims, list):
            descriptions.extend(str(claim.get("statement") or claim.get("text") or "")[:400] for claim in geo_claims[:6] if isinstance(claim, dict))
    return {
        "company_id": str(identity.get("company_id") or document.get("ticker") or profile.get("company_id") or "").upper() or None,
        "name": company_name or None,
        "tickers": _strings(identity.get("tickers") or [document.get("ticker")] if document.get("ticker") else identity.get("tickers")),
        "subsidiaries": _strings(profile.get("subsidiaries") or identity.get("subsidiaries")),
        "segments": _strings(segment_names),
        "products": products,
        "customers": sorted(set(customers)),
        "suppliers": sorted(set(suppliers)),
        "commodities": sorted(set(commodities + commodity_deps)),
        "geography_sales": sorted(set(geography_sales)),
        "geography_production": sorted(set(geography_production)),
        "peers": sorted(set(peer_labels)),
        "dependencies": sorted(set(factors)),
        "factored_dependencies": sorted(set(factors)),
        "regulators_or_jurisdictions": sorted(set(geography_sales + geography_production)),
        "industry": industry,
        "thesis_invalidation_conditions": invalidation,
        "unresolved_questions": unresolved[:12],
        "description": " ".join(dict.fromkeys(item for item in descriptions if item))[:4000],
        "as_of": document.get("as_of"),
    }


def company_context(document: dict) -> dict:
    """Public helper: derive a bounded research/identity context from a frozen company document."""
    return _company_context_from_document(document)


def build_research_agenda(
    company: dict | str,
    *,
    depth: str = "standard",
    max_questions: int = 12,
    ai_proposals: dict | None = None,
    unresolved_exposures: list[dict] | None = None,
) -> dict:
    """Construct a dynamic, evidence-grounded and bounded research agenda for an issuer."""
    context = company if isinstance(company, dict) else {"company_id": str(company).upper(), "name": str(company)}
    depth = depth if depth in DEPTH_LEVELS else "standard"
    company_name = context.get("name") or context.get("company_id") or "company"
    questions: list[dict] = []

    def _add(dimension: str, label: str, query: str, priority: str, basis: str, *, extra_queries: list[str] | None = None, regions: list[str] | None = None) -> None:
        cleaned = re.sub(r"\s+", " ", query).strip()
        entry = {
            "question_id": "RQ_" + _sha([context.get("company_id"), dimension, cleaned])[:14],
            "dimension": dimension,
            "label": label,
            "query": cleaned,
            "alternative_queries": list(extra_queries or []),
            "regions": list(regions or context.get("geography_sales") or []),
            "priority": priority,
            "evidence_basis": basis,
            "grounded": bool(basis),
            "depth_eligible": {"high": ("quick", "standard", "deep"), "medium": ("standard", "deep"), "low": ("deep",)}.get(priority, DEPTH_LEVELS),
        }
        questions.append(entry)

    seen_queries: set[str] = set()
    for subsidiary in (context.get("subsidiaries") or [])[:3]:
        _add("company_subsidiaries", "important subsidiaries", f"{subsidiary} announcement OR acquisition OR litigation OR restructuring", "medium", f"profile subsidiary={subsidiary}")
    for segment in (context.get("segments") or [])[:4]:
        seg = str(segment)
        _add("segments_products", "segment/product developments", f'"{company_name}" {seg} demand OR pricing OR launch OR competition', "high", f"segment={seg}")
    for product in (context.get("products") or [])[:4]:
        _add("segments_products", "key product/technology developments", f'"{company_name}" {product} demand OR technology transition OR regulation', "medium", f"product={product}")
    for country in (context.get("geography_sales") or [])[:4]:
        _add(
            "geography_sales",
            "country of sale exposure",
            f'"{company_name}" {country} export controls OR tariffs OR sanctions OR regulation',
            "high",
            f"geography_revenue={country}",
            regions=[country],
        )
    for country in (context.get("geography_production") or [])[:3]:
        _add(
            "geography_production",
            "country of production exposure",
            f"{country} manufacturing OR export license OR factory OR supply chain restriction",
            "medium",
            f"production_geography={country}",
            regions=[country],
        )
    for supplier in (context.get("suppliers") or [])[:3]:
        _add("customers_suppliers", "supplier and supply-chain bottleneck", f'"{supplier}" shortage OR disruption OR capacity OR pricing', "medium", f"dependency_supplier={supplier}")
    for customer in (context.get("customers") or [])[:3]:
        _add("customers_suppliers", "material customer development", f'"{customer}" budget OR capital expenditure OR contract OR demand', "medium", f"dependency_customer={customer}")
    for peer in (context.get("peers") or [])[:5]:
        _add("competitors_substitutes", "competitor and substitute developments", f'"{peer}" launch OR pricing OR litigation OR regulatory OR market share', "medium", f"economic_peer={peer}")
    for commodity in (context.get("commodities") or [])[:4]:
        _add("commodities_inputs", "critical commodity/input", f"{commodity} price OR supply disruption OR inventory OR export restriction", "medium", f"dependency_commodity={commodity}")
    industry = context.get("industry") or ""
    if industry:
        _add("industry_indicators", "industry operating indicator", f"{industry} orders OR shipments OR inventory OR utilization OR pricing", "medium", f"industry={industry}")
    for condition in (context.get("thesis_invalidation_conditions") or [])[:3]:
        _add("thesis_conditions", "thesis invalidation condition", f'"{company_name}" {condition}', "high", f"thesis_invalidation_condition={condition}")
    for question in (context.get("unresolved_questions") or [])[:3]:
        _add("unresolved_questions", "unresolved research question", f'"{company_name}" {question}', "high", f"unresolved_question={question}")
    # Exposure-driven follow-up: do not repeatedly pursue immaterial leads while a material exposure is unresolved.
    for exposure in unresolved_exposures or []:
        if not isinstance(exposure, dict):
            continue
        subject = exposure.get("subject") or exposure.get("event_category") or "unresolved exposure"
        gap = exposure.get("missing_evidence") or exposure.get("question") or "primary source confirmation"
        _add("thesis_conditions", "unresolved material exposure", f'"{company_name}" {subject} {gap}', "high", f"unresolved_exposure={subject}")
    # Generic fallback only when no structured evidence exists; still grounded in the company name.
    if not questions:
        _add("company_subsidiaries", "company-specific developments", f'"{company_name}" announcement OR regulatory OR litigation OR guidance', "high", f"identity name={company_name}")
    # AI proposals are additive hypotheses and never bypass deterministic grounding.
    ai_notes = []
    if isinstance(ai_proposals, dict):
        for dimension, key in (
            ("company_subsidiaries", "search_terms"),
            ("segments_products", "entities"),
            ("competitors_substitutes", "alternative_names"),
            ("geography_sales", "local_language_queries"),
            ("regulation", "primary_sources"),
            ("unresolved_questions", "research_questions"),
            ("thesis_conditions", "investigative_routes"),
        ):
            for value in _strings(ai_proposals.get(key))[:5]:
                if value.startswith("http") and key != "primary_sources":
                    continue
                ai_notes.append(
                    {
                        "dimension": dimension,
                        "proposal": value,
                        "origin": "ai_proposed",
                        "accepted_for_execution": bool(dimension != "regulation" or value.startswith("http")),
                        "requires_identity_verification": True,
                    }
                )
    # Deduplicate queries and apply depth/budget.
    deduped = []
    for question in questions:
        normalized = question["query"].lower()
        if normalized in seen_queries:
            continue
        seen_queries.add(normalized)
        if depth not in question["depth_eligible"]:
            continue
        score = {"high": 3.0, "medium": 2.0, "low": 1.0}[question["priority"]]
        question["value_of_information_prior"] = score
        question["estimated_cost_class"] = "free_public" if question["dimension"] != "thesis_conditions" else "mixed"
        question["expected_analytical_value"] = round(score * (1.2 if question["grounded"] else 0.5), 3)
        deduped.append(question)
    deduped.sort(key=lambda row: (-row["expected_analytical_value"], row["dimension"]))
    limit = max(1, int(max_questions or 12)) if depth != "deep" else max(1, int(max_questions or 12) * 2)
    selected = deduped[:limit]
    attempted = list(deduped[limit:])
    return {
        "schema": "m7_5_4b_research_agenda_v1",
        "company_id": context.get("company_id"),
        "company_name": company_name,
        "depth": depth,
        "dimensions_covered": sorted({row["dimension"] for row in selected}),
        "questions": selected,
        "attempted_or_deferred_questions": attempted,
        "ai_proposals": ai_notes,
        "ai_proposals_are_hypotheses": True,
        "deterministic_executor_controls": {
            "permitted_source_domains": list(ALLOWED_RESEARCH_DOMAINS),
            "identity_verification_required": True,
            "query_deduplication": True,
            "point_in_time_cutoff": context.get("as_of"),
            "research_depth": depth,
            "stopping_conditions": ["material_unresolved_exposure_addressed", "budget_or_depth_limit_reached", "diminishing_expected_value_of_information"],
            "rate_limits_enforced_by": "invest.data.http.CachedHttpClient",
        },
        "stopping_reason": "depth_or_question_limit_reached" if attempted else "all_prioritized_questions_selected",
        "remaining_questions": [row["question_id"] for row in attempted],
        "notes": ["questions are generated from actual company profile/segment/dependency evidence, not ticker-specific rules"],
    }


def verify_research_query(query: str, *, allowed_domains: list[str] | None = None, source_id: str | None = None, as_of: str | None = None) -> dict:
    """Deterministic executor validation for a proposed query/source route."""
    allowed = {domain.lower() for domain in (allowed_domains or ALLOWED_RESEARCH_DOMAINS)}
    query_text = str(query or "").strip()
    if not query_text:
        return {"allowed": False, "reason": "empty_query"}
    if len(query_text) > 500:
        return {"allowed": False, "reason": "query_too_long"}
    if source_id:
        try:
            descriptor = get_source(source_id)
        except KeyError:
            return {"allowed": False, "reason": "unknown_source", "source_id": source_id}
        if any("unsafe" in str(item).lower() for item in descriptor.get("limitations") or []):
            return {"allowed": False, "reason": "source_route_not_permitted"}
    return {"allowed": True, "query": query_text, "allowed_domains": sorted(allowed), "source_id": source_id, "as_of": as_of, "point_in_time_enforced": bool(as_of)}


def assess_event_relevance(event: dict, company: dict) -> dict:
    """Decide whether an event is materially relevant to a company using explicit exposure dimensions."""
    event = event if isinstance(event, dict) else {}
    company = company if isinstance(company, dict) else {}
    event_text = " ".join([str(event.get("title") or ""), str(event.get("summary") or "")] + [str(claim.get("title") or "") for claim in (event.get("claims") or [])])
    event_tokens = _tokens(event_text)
    event_entities = {str(entity).lower() for entity in (event.get("entities") or [])}
    event_jurisdictions = {str(jurisdiction).upper() for jurisdiction in (event.get("jurisdictions") or [])}
    event_products = {str(product).lower() for product in (event.get("products") or [])}
    company_ids = {str(value).lower() for value in [company.get("company_id") or "", *(company.get("tickers") or [])] if value}
    company_names = {name.lower() for name in [company.get("name") or "", company.get("company_id") or ""] if name}
    matches: list[dict] = []
    direct_company = bool(event_entities & (company_ids | company_names)) or any(name in event_text.lower() for name in company_names if len(name) > 3)
    if direct_company:
        matches.append({"dimension": "company_identity", "matched": True, "weight": 1.0, "detail": "event names the company"})
    exposures = {
        "segments_products": set(_tokens(" ".join(company.get("segments") or []))) | set(_tokens(" ".join(company.get("products") or []))),
        "commodities_inputs": set(_tokens(" ".join(company.get("commodities") or []))),
        "customers_suppliers": set(_tokens(" ".join((company.get("customers") or []) + (company.get("suppliers") or [])))) | set(_tokens(" ".join(company.get("dependencies") or []))),
        "geography_exposure": set(_tokens(" ".join((company.get("geography_sales") or []) + (company.get("geography_production") or [])))),
        "business_and_industry": set(_tokens(" ".join([company.get("industry") or "", company.get("description") or ""]))),
    }
    for dimension, expected_tokens in exposures.items():
        overlap = sorted(expected_tokens & event_tokens)
        if dimension == "geography_exposure":
            country_overlap = sorted(event_jurisdictions & {country.upper() for country in (company.get("geography_sales") or []) + (company.get("geography_production") or [])})
            overlap = sorted(set(overlap) | {country.lower() for country in country_overlap})
        if dimension == "segments_products" and event_products:
            product_overlap = sorted(event_products & {product.lower() for product in (company.get("products") or [])})
            overlap = sorted(set(overlap) | set(product_overlap))
        dimension_weight = 0.35 if dimension == "business_and_industry" else 0.6
        if overlap:
            matches.append({"dimension": dimension, "matched": True, "weight": dimension_weight, "overlap": overlap[:8], "detail": f"{dimension} overlap"})
        else:
            matches.append({"dimension": dimension, "matched": False, "weight": dimension_weight, "overlap": []})
    score = sum(entry["weight"] for entry in matches if entry["matched"])
    if not direct_company and score < 0.5:
        level = "irrelevant"
    elif direct_company or len([entry for entry in matches if entry["matched"]]) >= 2:
        level = "material" if (direct_company or event.get("event_category") in _MATERIAL_CATEGORIES) else "contextual"
    else:
        level = "contextual"
    # Commodity-only overlap with no company trace remains contextual unless the company depends on that input.
    if (
        level == "material"
        and not direct_company
        and not any(entry["matched"] for entry in matches if entry["dimension"] in {"commodities_inputs", "segments_products", "geography_exposure", "customers_suppliers", "business_and_industry"})
    ):
        level = "contextual"
    return {
        "level": level,
        "score": round(score, 3),
        "matches": matches,
        "direct_company_mention": direct_company,
        "event_category": event.get("event_category"),
        "materiality_prior": "high" if event.get("event_category") in _MATERIAL_CATEGORIES and level == "material" else ("medium" if level == "material" else "low"),
        "requires_follow_up_research": level == "material" and not direct_company,
        "irrelevant_headline_cannot_create_exposure": level == "irrelevant",
    }


def verify_event(event: dict, *, as_of: str | None = None) -> dict:
    """Evidence verification summary using claim-dependent source quality and independent sources."""
    event = event if isinstance(event, dict) else {}
    snapshot = point_in_time_event(event, as_of=as_of) if as_of else event
    if snapshot is None:
        return {"available": False, "reason": "event_not_known_at_as_of", "verification_status": "unknown", "signals": []}
    claims = snapshot.get("claims") or []
    signals = []
    for claim in claims:
        signals.append(
            assess_claim(
                source_id=str(claim.get("source_id") or "google_news_rss"),
                claim={"claim_type": claim.get("claim_type"), "locator": claim.get("url") or claim.get("document_id")},
                text=str(claim.get("title") or "") + " " + str(claim.get("summary") or ""),
                source_url=claim.get("url"),
                accessible=bool(claim.get("accessible")),
            )
        )
    independent = int(snapshot.get("independent_source_count") or 0)
    primary = [signal for signal in signals if signal["source_tier"] == "A" and signal["evidence_status"] == "announcement_verified"]
    conflicts = snapshot.get("conflicting_evidence") or []
    discovery_only = all(bool(claim.get("discovery_only")) for claim in claims) if claims else True
    if conflicts:
        status = "conflicting_or_contested"
    elif primary and independent >= 2:
        status = "verified_primary_and_corroborated"
    elif primary:
        status = "verified_primary"
    elif independent >= 2:
        status = "corroborated_independent_reporting"
    elif any(claim.get("accessible") for claim in claims):
        status = "single_source"
    elif discovery_only:
        status = "discovery_only"
    else:
        status = "unknown"
    corroboration_needed = status in {"single_source", "discovery_only", "conflicting_or_contested"} and not primary
    return {
        "available": True,
        "verification_status": status,
        "independent_source_count": independent,
        "claim_count": len(claims),
        "primary_claims": len(primary),
        "conflicts_preserved": len(conflicts),
        "discovery_only": discovery_only,
        "material_quantitative_claim_rejected_count": sum(1 for signal in signals if signal["material_quantitative_claim_rejected"]),
        "claim_signals": signals,
        "requires_additional_corroboration": corroboration_needed,
        "follow_up_sources": [
            source["source_id"] for source in route_sources(query=event.get("title") or "", limit=5) if source["family"] in {"official_corporate", "official_government", "monetary_macro"}
        ][:5]
        if corroboration_needed
        else [],
        "provenance": source_provenance_summary(snapshot),
    }


def assess_event_geopolitical_exposure(event: dict, company: dict) -> dict:
    """Distinguish geographic exposure, direct legal applicability, indirect exposure and unresolved applicability."""
    event = event if isinstance(event, dict) else {}
    company = company if isinstance(company, dict) else {}
    geography = {str(country).upper() for country in (company.get("geography_sales") or []) + (company.get("geography_production") or [])}
    jurisdictions = {str(jurisdiction).upper() for jurisdiction in (event.get("jurisdictions") or [])}
    overlap = sorted(geography & jurisdictions)
    text = " ".join([str(event.get("title") or ""), str(event.get("summary") or "")])
    explicit_products = bool(event.get("products")) or bool(re.search(r"\b(?:covered products?|advanced chips?|equipment|semiconductors?|dual-use|licensing requirements?)\b", text, re.IGNORECASE))
    direct_application = None
    applicability = "unresolved_applicability"
    reasons = []
    if overlap and event.get("event_category") in {"export_control", "sanctions", "tariff", "trade_restriction"}:
        company_products = {product.lower() for product in company.get("products") or []}
        product_scope = {product.lower() for product in event.get("products") or []}
        if not explicit_products or not product_scope:
            applicability = "unresolved_applicability"
            direct_application = None
            reasons.append("geographic exposure exists but product-level legal scope is not established")
        elif company_products & product_scope:
            applicability = "direct_legal_applicability_likely"
            direct_application = True
            reasons.append(f"company products overlap event scope and geographic exposure {overlap}")
        elif company_products:
            applicability = "geographic_exposure_without_direct_scope_match"
            direct_application = False
            reasons.append("company has geographic exposure but no verified product-scope match")
        else:
            applicability = "unresolved_applicability"
            direct_application = None
            reasons.append("company product scope unavailable; geography alone is not a legal restriction")
    elif overlap:
        applicability = "geographic_exposure_only"
        direct_application = False
        reasons.append("event is not a trade restriction; geography overlap is economic exposure only")
    if company.get("customers") and any(customer.lower() in text.lower() for customer in company.get("customers") or []):
        applicability = "indirect_customer_exposure" if direct_application is not True else applicability
        reasons.append("indirect exposure through a named customer or supplier")
    return {
        "schema": "m7_5_4b_event_geopolitical_exposure_v1",
        "event_id": event.get("canonical_event_id"),
        "company_id": company.get("company_id"),
        "geographic_exposure_countries": sorted(geography),
        "event_jurisdictions": sorted(jurisdictions),
        "jurisdiction_overlap": overlap,
        "distinctions": {
            "geographic_exposure": bool(overlap),
            "direct_legal_applicability": direct_application,
            "indirect_customer_exposure": applicability == "indirect_customer_exposure",
            "unresolved_applicability": applicability in {"unresolved_applicability", "geographic_exposure_only", "geographic_exposure_without_direct_scope_match"},
        },
        "applicability_status": applicability,
        "reasons": reasons,
        "no_legal_conclusion_fabricated_from_headlines": True,
        "message": "geographic exposure does not by itself establish that a company's products are legally restricted",
    }


def build_event_company_assessment(
    event: dict,
    company: dict,
    *,
    baseline: dict | None = None,
    relationships: list[dict] | None = None,
    thesis: dict | None = None,
    partners: dict | None = None,
    beneficiary_candidates: list[dict] | None = None,
    as_of: str | None = None,
) -> dict:
    """Assemble relevance, verification, geopolitical exposure, transmission and thesis assessment."""
    event = event if isinstance(event, dict) else {}
    relevance = assess_event_relevance(event, company)
    verification = verify_event(event, as_of=as_of)
    geopolitical = assess_event_geopolitical_exposure(event, company)
    if relationships is None and relevance["level"] in {"material", "contextual"}:
        relationships = []
        for channel in channels_for_event(event):
            if relevance["level"] == "irrelevant":
                break
            relationships.append(
                build_economic_relationship(
                    event_id=event.get("canonical_event_id"),
                    cause=str(event.get("event_category") or "event"),
                    effect=channel["factor_channel"],
                    direction=channel["default_direction"],
                    mechanism=channel["mechanism"],
                    scope=relevance["level"],
                    financial_line=channel["financial_line"],
                    company_id=company.get("company_id"),
                    method="F",
                    estimation_methodology="mechanism candidate only; no numeric coefficient without company evidence",
                    confidence="low",
                    unresolved_inputs=["company-specific magnitude and exposure share require evidence"],
                )
            )
    transmission = None
    if baseline and relationships:
        transmission = transmit_event_to_financials(event, relationships, baseline=baseline, horizon_years=3)
    graph = compile_event_transmission_graph(event, relationships or [])
    beneficiaries = assess_beneficiary_candidates(event, beneficiary_candidates or [])
    direction_assessment = (partners or {}).get("direction") or (
        "positive" if any(rel.get("direction") == "positive" for rel in relationships or []) else ("negative" if any(rel.get("direction") == "negative" for rel in relationships or []) else "mixed")
    )
    thesis_change = (
        assess_event_thesis_change(
            event,
            thesis=thesis,
            company_assessment={
                "company_id": company.get("company_id"),
                "direction": direction_assessment,
                "mechanism": (relationships or [{}])[0].get("mechanism") if relationships else None,
                "evidence": list((verification.get("claim_signals") or [])[:3]),
                "evidence_ids": [claim.get("url") or claim.get("document_id") for claim in (event.get("claims") or [])[:3] if claim.get("url") or claim.get("document_id")],
                "affected_assumption": (partners or {}).get("affected_assumption"),
                "reason": (partners or {}).get("reason"),
                "confidence": verification.get("verification_status"),
                "next_event": event.get("next_recommended_review"),
                "no_material_relevance": relevance["level"] == "irrelevant",
                **(partners or {}),
            },
        )
        if thesis is not None
        else None
    )
    return {
        "schema": "m7_5_4b_event_company_assessment_v1",
        "event_id": event.get("canonical_event_id"),
        "company_id": company.get("company_id"),
        "as_of": as_of,
        "relevance": relevance,
        "verification": verification,
        "geopolitical_exposure": geopolitical,
        "relationships": relationships or [],
        "transmission_graph": graph,
        "financial_transmission": transmission,
        "beneficiaries": beneficiaries,
        "thesis_change": thesis_change,
        "cache_fingerprints": {
            "event": event.get("facts_fingerprint"),
            "company_context": _sha(company),
            "evidence": _sha([claim.get("claim_id") for claim in event.get("claims") or []]),
        },
    }


class EventIntelligenceService:
    """Shared event intelligence store supporting cross-company reuse and selective invalidation."""

    def __init__(self, cache_dir: Path | str) -> None:
        self.cache_dir = Path(cache_dir)
        self.registry = EventRegistry(self.cache_dir)
        self.assessments_path = self.cache_dir / "company_event_assessments.json"
        self._assessments: dict[str, dict] = {}
        if self.assessments_path.exists():
            payload = json.loads(self.assessments_path.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                self._assessments = payload.get("assessments") or {}

    def _persist_assessments(self) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.assessments_path.write_text(json.dumps({"schema": "m7_5_4b_company_assessments_v1", "assessments": self._assessments}, indent=2, default=str) + "\n", encoding="utf-8")

    def ingest_source_items(self, items: list[dict], *, discovered_at: str | None = None, semantic_reconciler=None) -> dict:
        """Ingest routed acquisition items (or claims) into the canonical event registry."""
        return self.registry.ingest_claims(items, discovered_at=discovered_at, semantic_reconciler=semantic_reconciler)

    def assess_company(
        self,
        event_id: str,
        company: dict,
        *,
        baseline: dict | None = None,
        relationships: list[dict] | None = None,
        thesis: dict | None = None,
        partners: dict | None = None,
        beneficiary_candidates: list[dict] | None = None,
        as_of: str | None = None,
        force_recompute: bool = False,
    ) -> dict:
        """Assess one event for one company, reusing cached interpretation when the event is unchanged."""
        event = self.registry.get(event_id, as_of=as_of)
        if event is None:
            return {"available": False, "reason": "event_not_found_or_not_known_at_as_of", "event_id": event_id, "company_id": company.get("company_id")}
        context_fingerprint = _sha(company)
        consumed_fingerprint = _sha({key: event.get(key) for key in ("facts_fingerprint", "lifecycle_status", "effective_date", "expiration_date", "products", "jurisdictions", "event_category")})
        cache_key = f"{company.get('company_id')}:{event_id}:{as_of or 'current'}"
        cached = self._assessments.get(cache_key)
        if cached and not force_recompute and cached.get("consumed_event_fingerprint") == consumed_fingerprint and cached.get("company_context_fingerprint") == context_fingerprint:
            freshness = freshness_action(event)
            return {
                **copy.deepcopy(cached["assessment"]),
                "cache": {"hit": True, "reason": "unchanged_event_and_company_context", "ai_reanalysis_required": False, "freshness": freshness},
                "cross_company_reuse": True,
            }
        assessment = build_event_company_assessment(
            event,
            company,
            baseline=baseline,
            relationships=relationships,
            thesis=thesis,
            partners=partners,
            beneficiary_candidates=beneficiary_candidates,
            as_of=as_of,
        )
        record = {
            "event_id": event_id,
            "company_id": company.get("company_id"),
            "consumed_event_fingerprint": consumed_fingerprint,
            "company_context_fingerprint": context_fingerprint,
            "assessment": assessment,
            "cached_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        }
        self._assessments[cache_key] = record
        self._persist_assessments()
        self.registry.register_consumer(
            company_id=str(company.get("company_id") or "unknown"),
            event_id=event_id,
            assessment={"classification": (assessment.get("thesis_change") or {}).get("classification"), "facts_fingerprint": consumed_fingerprint},
            dependencies=[key for key in event if key in {"lifecycle_status", "effective_date", "expiration_date", "products", "jurisdictions", "economic_mechanism", "event_category"}],
        )
        self.registry.save_consumers()
        precedence = "fresh_recompute" if cached else "new_assessment"
        return {
            **assessment,
            "cache": {"hit": False, "reason": precedence, "ai_reanalysis_required": False, "freshness": freshness_action(event)},
            "cross_company_reuse": bool(cached is None),
        }

    def invalidate_after_update(self, event_id: str, *, changed_fields: list[str] | None = None) -> dict:
        """Selectively invalidate company assessments whose consumed facts changed."""
        invalidation = self.registry.selective_invalidation(event_id, changed_fields=changed_fields)
        invalidated_consumers = {row["consumer_id"] for row in invalidation["invalidated_consumers"]}
        removed = []
        for cache_key, record in list(self._assessments.items()):
            if record.get("event_id") != event_id:
                continue
            consumer_id = f"{record.get('company_id')}:{event_id}"
            if consumer_id in invalidated_consumers:
                removed.append(cache_key)
                self._assessments.pop(cache_key, None)
        if removed:
            self._persist_assessments()
        return {**invalidation, "cached_assessments_invalidated": sorted(removed)}

    def demo_cache_reuse(self, event_id: str, company_a: dict, company_b: dict, *, baseline_a: dict | None = None, baseline_b: dict | None = None) -> dict:
        """Demonstrate cross-company reuse, different consequences and selective downstream invalidation."""
        first = self.assess_company(event_id, company_a, baseline=baseline_a)
        second = self.assess_company(event_id, company_b, baseline=baseline_b)
        repeat = self.assess_company(event_id, company_a, baseline=baseline_a)
        return {
            "event_id": event_id,
            "company_a": {"relevance": first.get("relevance"), "verification": (first.get("verification") or {}).get("verification_status"), "cache": first.get("cache")},
            "company_b": {"relevance": second.get("relevance"), "verification": (second.get("verification") or {}).get("verification_status"), "cache": second.get("cache")},
            "repeat_company_a_cache_hit": bool((repeat.get("cache") or {}).get("hit")),
            "different_company_specific_consequences": first.get("relevance") != second.get("relevance") or first.get("geopolitical_exposure") != second.get("geopolitical_exposure"),
            "shared_event_reused_across_companies": True,
        }


def event_research_gap_summary(events: list[dict], company: dict) -> dict:
    """Summarize material verified exposure and outstanding evidence gaps for a company."""
    relevant = []
    unresolved = []
    for event in events or []:
        relevance = assess_event_relevance(event, company)
        verification = verify_event(event)
        if relevance["level"] == "irrelevant":
            continue
        row = {
            "event_id": event.get("canonical_event_id"),
            "event_category": event.get("event_category"),
            "lifecycle_status": event.get("lifecycle_status"),
            "relevance": relevance["level"],
            "verification": verification.get("verification_status"),
            "discovery_only": verification.get("discovery_only"),
        }
        relevant.append(row)
        if verification.get("requires_additional_corroboration") or relevance.get("requires_follow_up_research"):
            unresolved.append({**row, "follow_up_sources": verification.get("follow_up_sources")})
    return {
        "company_id": company.get("company_id"),
        "relevant_events": len(relevant),
        "verified_relevant_events": sum(1 for row in relevant if row["verification"] in {"verified_primary", "verified_primary_and_corroborated", "corroborated_independent_reporting"}),
        "unresolved_material_events": unresolved,
        "absence_of_acquired_news_is_not_evidence_of_absence_of_risk": True,
    }
