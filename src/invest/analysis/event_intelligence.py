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
from .event_understanding import (
    NON_EVENT_KINDS,
    assess_financial_materiality,
    assess_substantive_evidence,
    claim_substance,
    classify_event_kind,
    company_name_matches_text,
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

_STOP = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "that",
    "this",
    "those",
    "these",
    "into",
    "onto",
    "upon",
    "over",
    "under",
    "about",
    "after",
    "before",
    "during",
    "between",
    "through",
    "across",
    "against",
    "within",
    "without",
    "while",
    "when",
    "where",
    "which",
    "who",
    "whom",
    "whose",
    "what",
    "why",
    "how",
    "are",
    "was",
    "were",
    "been",
    "being",
    "has",
    "have",
    "had",
    "does",
    "did",
    "doing",
    "will",
    "would",
    "could",
    "should",
    "can",
    "may",
    "might",
    "must",
    "shall",
    "not",
    "any",
    "all",
    "other",
    "others",
    "more",
    "less",
    "than",
    "per",
    "each",
    "such",
    "also",
    "including",
    "include",
    "includes",
    "based",
    "related",
    "regarding",
    "pursuant",
    "section",
    "federal",
    "states",
    "united",
    "commission",
    "bureau",
    "administration",
    "regulations",
    "regulation",
    "rule",
    "rules",
    "act",
    "new",
    "inc",
    "corp",
    "corporation",
    "limited",
    "ltd",
    "plc",
    "company",
    "group",
    "holdings",
    "sa",
    "nv",
    "ag",
    "se",
    "product",
    "products",
    "service",
    "services",
    "system",
    "systems",
    "software",
    "technology",
    "technologies",
    "equipment",
    "year",
    "years",
    "annual",
    "quarter",
    "fiscal",
    "total",
    "volume",
    "volumes",
    "reported",
    "available",
    "output",
    "capacity",
    "utilization",
    "change",
    "growth",
    "demand",
    "price",
    "prices",
    "level",
    "quarterly",
    "spot",
    "rate",
    "standard",
}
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
    tokens = set()
    for raw_token in re.findall(r"[a-z0-9][a-z0-9\-]{1,}", (text or "").lower()):
        token = raw_token.replace("defence", "defense").replace("programme", "program")
        if token == "semiconductors":
            token = "semiconductor"
        if token in _STOP or len(token) <= 2 or token.isdigit():
            continue
        tokens.add(token)
    return tokens


_FACTOR_ID_SEGMENTS = frozenset({"annual", "capex", "change", "cycle", "demand", "global", "pct", "percent", "price", "quarterly", "standard"})


def _is_canonical_factor_id(value: object) -> bool:
    """True for dotted/snake-case canonical factor identifiers, never for a named counterparty."""
    text = str(value or "").strip()
    if not text:
        return False
    dotted = text.split(".")
    if len(dotted) >= 3 and all(re.fullmatch(r"[a-z0-9_]+", part) for part in dotted):
        return True
    parts = text.lower().split("_")
    return len(parts) >= 4 and " " not in text and any(part in _FACTOR_ID_SEGMENTS for part in parts)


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


def _member_rows(rows: object) -> list[dict]:
    """Flatten XBRL-style segment/geography rows into structured member observations."""
    out: list[dict] = []
    if not isinstance(rows, list):
        return out
    for row in rows:
        if not isinstance(row, dict):
            continue
        other_dims = row.get("other_dimensions") if isinstance(row.get("other_dimensions"), list) else []
        row_elimination = any("elimination" in str(dim.get("member") or "").lower() or "elimination" in str(dim.get("member_name") or "").lower() for dim in other_dims if isinstance(dim, dict))
        members = row.get("members") if isinstance(row.get("members"), list) else []
        positive_values = [abs(float(member.get("value_m"))) for member in members if isinstance(member, dict) and isinstance(member.get("value_m"), (int, float))]
        total = row.get("consolidated_revenue_m") if isinstance(row.get("consolidated_revenue_m"), (int, float)) else (sum(positive_values) or None)
        for member in members:
            if not isinstance(member, dict):
                continue
            name = member.get("member_name") or member.get("member") or ""
            if not name:
                continue
            value = member.get("value_m") if isinstance(member.get("value_m"), (int, float)) else None
            share = round(abs(float(value)) / abs(float(total)), 4) if value is not None and total else None
            axes = [str(dim.get("axis") or "") for dim in (member.get("dimensions") or []) if isinstance(dim, dict)]
            elimination = row_elimination or "elimination" in str(member.get("member") or "").lower() or "elimination" in str(member.get("member_name") or "").lower()
            out.append(
                {
                    "name": str(name).strip(),
                    "member": member.get("member"),
                    "value_m": float(value) if value is not None else None,
                    "share_pct": round(share * 100.0, 2) if share is not None else None,
                    "period_end": row.get("period_end") or (row.get("period") or {}).get("end") if isinstance(row.get("period"), dict) else row.get("period_end"),
                    "currency": row.get("currency"),
                    "axes": axes,
                    "other_dimensions": [str(dim.get("member") or dim.get("member_name") or "") for dim in other_dims if isinstance(dim, dict)],
                    "elimination": elimination,
                    "source": "structured_xbrl_members",
                }
            )
    return out


def _company_context_from_document(document: dict) -> dict:
    document = document if isinstance(document, dict) else {}
    profile = document.get("profile") if isinstance(document.get("profile"), dict) else {}
    classification = profile.get("classification") if isinstance(profile.get("classification"), dict) else document.get("classification") if isinstance(document.get("classification"), dict) else {}
    descriptive = classification.get("descriptive") if isinstance(classification.get("descriptive"), dict) else {}
    identity = document.get("identity") if isinstance(document.get("identity"), dict) else {}
    research = document.get("research") if isinstance(document.get("research"), dict) else {}
    business_model = research.get("business_model") if isinstance(research.get("business_model"), dict) else {}
    segment_financials = profile.get("segment_financials_detail") if isinstance(profile.get("segment_financials_detail"), list) else []
    geographic = profile.get("geography_revenue") or (document.get("geography_revenue") if isinstance(document.get("geography_revenue"), list) else [])
    segment_revenue_lines = _member_rows(segment_financials)
    geography_revenue_detail = _member_rows(geographic)
    geography_sales: list[str] = []
    geography_production: list[str] = []
    if geography_revenue_detail:
        for row in sorted((row for row in geography_revenue_detail if not row["elimination"]), key=lambda row: -(abs(row.get("value_m") or 0.0))):
            if row["name"] not in geography_sales:
                geography_sales.append(row["name"])
    else:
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
        if not geography_production and isinstance(profile.get("geopolitical_exposure"), dict):
            geopolitical_profile = profile["geopolitical_exposure"]
            for jur in geopolitical_profile.get("jurisdictions") or []:
                if isinstance(jur, dict) and jur.get("geography") and jur.get("metric") in {"assets", "production", "manufacturing"}:
                    geography_production.append(str(jur["geography"]))
    segments = classification.get("segment_classifications") or profile.get("segment_labels") or profile.get("segments") or document.get("segments") or []
    segment_names = _strings(segments)
    segmentation = profile.get("segmentation") if isinstance(profile.get("segmentation"), dict) else {}
    segment_names.extend(_strings(segmentation.get("parts") if isinstance(segmentation.get("parts"), list) else []))
    for row in segment_financials[:8]:
        if isinstance(row, dict):
            if row.get("segment") and str(row.get("segment")) not in segment_names:
                segment_names.append(str(row["segment"]))
            for dim in row.get("other_dimensions") or []:
                if isinstance(dim, dict) and "segment" in str(dim.get("axis") or "").lower():
                    label = dim.get("member_name") or dim.get("member")
                    if label and str(label) not in segment_names:
                        segment_names.append(str(label))
    # Recover product/service lines from structured members; preserve provenance and avoid eliminations.
    product_service_lines: list[str] = []
    for row in segment_revenue_lines:
        if row["elimination"] or not row.get("name"):
            continue
        name = row["name"]
        if any(word in name.lower() for word in ("elimination", "intersegment", "total", "consolidated", "reportable segment")):
            continue
        if not any(axis.endswith("ProductOrServiceAxis") or "ProductOrService" in axis for axis in row.get("axes") or []):
            continue
        if name not in product_service_lines:
            product_service_lines.append(name)
    explicit_products = _strings(profile.get("products") or document.get("products") or profile.get("key_products"))
    products = list(dict.fromkeys([*explicit_products, *product_service_lines]))
    commodities = _strings(profile.get("commodities") or document.get("commodities") or profile.get("critical_inputs") or profile.get("inputs"))
    dependencies = document.get("dependencies") or {}
    dep_rows = dependencies.get("dependencies") if isinstance(dependencies, dict) else dependencies if isinstance(dependencies, list) else []
    disclosed = dependencies.get("disclosed_sensitivities") if isinstance(dependencies, dict) else None
    if not isinstance(disclosed, dict):
        disclosed = document.get("disclosed_sensitivities") if isinstance(document.get("disclosed_sensitivities"), dict) else {}
    customers: list[str] = []
    suppliers: list[str] = []
    commodity_deps: list[str] = []
    factors: list[str] = []
    dependency_details: list[dict] = []
    for row in dep_rows if isinstance(dep_rows, list) else []:
        if not isinstance(row, dict):
            continue
        label = str(
            row.get("factor_subject") or row.get("subject") or row.get("cause_factor_label") or row.get("cause_id") or row.get("label") or row.get("dependency_id") or row.get("effect_id") or ""
        ).strip()
        if not label:
            continue
        # Relationship classification must come from an explicit relationship field. A
        # financial_line such as "revenue" describes the affected statement line, not a
        # customer relationship, and must never relabel a dependency factor as a customer.
        relation_type = str(row.get("type") or row.get("relationship_type") or "").lower()
        dep_type = relation_type or str(row.get("direction") or row.get("financial_line") or "").lower()
        detail = {
            "edge_id": row.get("edge_id") or row.get("dependency_id"),
            "cause_id": row.get("cause_id"),
            "effect_id": row.get("effect_id"),
            "financial_line": row.get("financial_line") or row.get("effect_id"),
            "mechanism": row.get("mechanism"),
            "direction": row.get("direction_status") or row.get("direction"),
            "estimation_method": row.get("estimation_method") or row.get("method"),
            "quantified": row.get("quantified"),
            "evidence_ids": row.get("evidence_ids"),
        }
        dependency_details.append(detail)
        explicit_customer = row.get("customer_name") or row.get("customer")
        if isinstance(explicit_customer, str) and explicit_customer.strip() and not _is_canonical_factor_id(explicit_customer):
            customers.append(explicit_customer.strip())
        elif "customer" in relation_type and not _is_canonical_factor_id(label):
            customers.append(label)
        elif ("supplier" in relation_type or relation_type == "input") and not _is_canonical_factor_id(label):
            suppliers.append(label)
        elif "commodity" in dep_type or any(word in label.lower() for word in ("oil", "crude", "gas", "fuel", "copper", "steel", "lithium", "nickel", "brent")):
            commodity_deps.append(label)
        factors.append(label)
        effect = row.get("effect_id") or row.get("financial_line")
        if effect:
            factors.append(str(effect))
    sensitivities = []
    for row in (disclosed.get("sensitivities") if isinstance(disclosed, dict) else []) or []:
        if not isinstance(row, dict):
            continue
        benchmark = str(row.get("benchmark") or (row.get("benchmark_factor_key") or {}).get("subject") or "").strip()
        if benchmark:
            commodity_deps.append(benchmark)
            sensitivities.append(
                {
                    "benchmark": benchmark,
                    "factor_unit": row.get("factor_unit"),
                    "sensitivity_per_unit_m": row.get("sensitivity_per_unit_m") if row.get("sensitivity_per_unit_m") is not None else row.get("amount_m"),
                    "sensitivity_units": row.get("sensitivity_units"),
                    "period_year": row.get("period_year"),
                    "period_type": row.get("period_type"),
                    "basis": row.get("basis") or row.get("source_basis"),
                    "raw": row,
                }
            )
    peers = document.get("peers") or {}
    peer_labels = []
    if isinstance(peers, dict):
        peer_labels = _strings((peers.get("peer_metrics") or {}).keys()) + _strings(peers.get("peer_tickers")) + _strings(peers.get("candidates") or [])
    thesis = document.get("thesis") if isinstance(document.get("thesis"), dict) else {}
    invalidation = _strings(thesis.get("invalidation_conditions") or profile.get("invalidation_conditions") or research.get("invalidation_conditions"))
    unresolved = _strings(profile.get("unresolved_research_questions") or document.get("unresolved_research_questions") or research.get("unresolved_questions") or research.get("unknowns"))
    management_research = research.get("management")
    if isinstance(management_research, dict):
        unresolved.extend(_strings(management_research.get("open_questions")))
    guidance_research = research.get("management_guidance_and_accuracy") if isinstance(research.get("management_guidance_and_accuracy"), dict) else {}
    guidance_claims = []
    for claim in guidance_research.get("claims") or []:
        if isinstance(claim, dict):
            statement = claim.get("statement") or claim.get("text")
            if statement:
                guidance_claims.append(str(statement)[:500])
        elif isinstance(claim, str):
            guidance_claims.append(claim[:500])
    for row in guidance_research.get("forward_guidance") or []:
        if isinstance(row, dict):
            statement = row.get("statement") or row.get("text") or row.get("guidance")
            if statement:
                guidance_claims.append(str(statement)[:500])
    business_claims = []
    if isinstance(business_model.get("claims"), list):
        business_claims = [str(claim.get("statement") or "")[:500] for claim in business_model["claims"][:10] if isinstance(claim, dict) and claim.get("statement")]
    operating_kpis = []
    drivers = profile.get("operating_drivers") if isinstance(profile.get("operating_drivers"), dict) else {}
    for row in drivers.get("drivers") or []:
        if isinstance(row, dict):
            operating_kpis.append(
                {
                    "driver_id": row.get("driver_id"),
                    "kind": row.get("kind"),
                    "segment": row.get("segment"),
                    "value": row.get("value"),
                    "unit": row.get("unit"),
                    "currency": row.get("currency"),
                    "period_end": row.get("period_end"),
                    "status": row.get("status") or row.get("binding_status"),
                }
            )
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
    limitations = []
    if not product_service_lines and not explicit_products:
        limitations.append("no structured product/service revenue lines or explicit products in the supplied profile")
    if not geography_sales:
        limitations.append("no structured revenue geography in the supplied profile")
    if not guidance_claims:
        limitations.append("no sourced management guidance statements found in the supplied research")
    if not sensitivities and not any("disclosed" in str(d.get("estimation_method") or "").lower() for d in dependency_details):
        limitations.append("no disclosed sensitivities extracted from filings")
    context = {
        "company_id": str(identity.get("company_id") or document.get("ticker") or profile.get("company_id") or "").upper() or None,
        "name": company_name or None,
        "tickers": _strings(identity.get("tickers") or [document.get("ticker")] if document.get("ticker") else identity.get("tickers")),
        "subsidiaries": _strings(profile.get("subsidiaries") or identity.get("subsidiaries")),
        "segments": _strings(segment_names),
        "segment_revenue_lines": segment_revenue_lines[:30],
        "products": products,
        "product_service_lines": product_service_lines,
        "customers": sorted(set(customers)),
        "suppliers": sorted(set(suppliers)),
        "commodities": sorted(set(commodities + commodity_deps)),
        "disclosed_sensitivities": sensitivities,
        "dependency_details": dependency_details,
        "geography_sales": sorted(set(geography_sales)),
        "geography_revenue_detail": geography_revenue_detail[:30],
        "geography_production": sorted(set(geography_production)),
        "peers": sorted(set(peer_labels)),
        "dependencies": sorted(set(factors)),
        "factored_dependencies": sorted(set(factors)),
        "regulators_or_jurisdictions": sorted(set(geography_sales + geography_production)),
        "industry": industry,
        "operating_kpis": operating_kpis,
        "guidance": guidance_claims,
        "business_model_claims": business_claims,
        "thesis_invalidation_conditions": invalidation,
        "thesis_conditions": invalidation,
        "unresolved_questions": unresolved[:12],
        "description": " ".join(dict.fromkeys(item for item in descriptions if item))[:4000],
        "as_of": document.get("as_of"),
        "business_context_provenance": {
            "segments": "structured profile.segment_financials_detail members or explicit segment labels",
            "products": "structured ProductOrServiceAxis members plus explicit profile products",
            "geography_sales": "structured profile.geography_revenue members or explicit geography rows",
            "guidance": "research.management_guidance_and_accuracy claims/forward_guidance",
            "operating_kpis": "profile.operating_drivers",
            "dependencies": "existing dependency graph and disclosed_sensitivities",
            "peers": "existing peer discovery",
        },
        "business_context_limitations": limitations,
    }
    return context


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


def _event_substance_and_kind(event: dict, company: dict | None = None, *, as_of: str | None = None) -> tuple[dict, str]:
    """Return substantive-evidence summary and event kind for a canonical event or raw event dict."""
    event = event if isinstance(event, dict) else {}
    claims = event.get("claims") if isinstance(event.get("claims"), list) else []
    if claims:
        primary_claim = max(
            claims,
            key=lambda claim: (bool(claim.get("accessible")), not bool(claim.get("discovery_only")), int(claim.get("substantive") is True)),
        )
        substance = claim_substance(primary_claim)
        kind = str(event.get("event_kind") or primary_claim.get("event_kind") or classify_event_kind(primary_claim, as_of=as_of, substance=substance))
        if event.get("event_kind"):
            kind = str(event["event_kind"])
        return substance, kind
    claim_for_kind = {
        "title": event.get("title") or "",
        "summary": event.get("summary") or "",
        "text": event.get("raw_text") or event.get("text") or "",
        "source_id": event.get("source_id") or "",
        "source_family": event.get("source_family") or "",
        "accessible": event.get("accessible", True),
        "discovery_only": event.get("discovery_only", False),
        "metadata": event.get("metadata") if isinstance(event.get("metadata"), dict) else {},
        "claim_type": event.get("claim_type") or "",
        "published_at": event.get("published_at") or event.get("first_known_at"),
    }
    substance = assess_substantive_evidence(claim_for_kind)
    kind = str(event.get("event_kind") or classify_event_kind(claim_for_kind, as_of=as_of, substance=substance))
    return substance, kind


def assess_event_relevance(event: dict, company: dict) -> dict:
    """Decide whether an event is materially relevant to a company using explicit exposure dimensions.

    Keyword overlap can establish topical relevance but never financial materiality: filing cover
    pages, commentary, speculation, individual trades and statistical observations are capped at
    background/contextual relevance.
    """
    event = event if isinstance(event, dict) else {}
    company = company if isinstance(company, dict) else {}
    substance, event_kind = _event_substance_and_kind(event, company, as_of=event.get("as_of"))
    event_text = " ".join([str(event.get("title") or ""), str(event.get("summary") or "")] + [str(claim.get("title") or "") for claim in (event.get("claims") or [])])
    event_tokens = _tokens(event_text)
    if event_tokens & {"chip", "chips", "chipmaker", "chipmakers", "chipmaking"}:
        event_tokens.add("semiconductor")
    event_entities = {str(entity).lower() for entity in (event.get("entities") or [])}
    event_jurisdictions = {str(jurisdiction).upper() for jurisdiction in (event.get("jurisdictions") or [])}
    event_products = {str(product).lower() for product in (event.get("products") or [])}
    company_ids = {str(value).lower() for value in [company.get("company_id") or "", *(company.get("tickers") or [])] if value}
    matches: list[dict] = []
    direct_company = bool(event_entities & company_ids) or company_name_matches_text(company, event_text)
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
        dimension_weight = 0.5 if dimension == "business_and_industry" else 0.6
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
    if (
        level == "material"
        and not direct_company
        and not any(entry["matched"] for entry in matches if entry["dimension"] in {"commodities_inputs", "segments_products", "geography_exposure", "customers_suppliers", "business_and_industry"})
    ):
        level = "contextual"
    verification = verify_event(event, as_of=event.get("as_of"))
    geopolitical = assess_event_geopolitical_exposure(event, company)
    evidence_for_materiality = substance
    materiality = assess_financial_materiality(
        {**event, "event_kind": event_kind},
        company,
        verification=verification,
        geopolitical=geopolitical,
        evidence=evidence_for_materiality,
    )
    if event_kind in NON_EVENT_KINDS or event_kind == "regulatory_proposal":
        commodity_context = event_kind in {
            "commodity_price_movement",
            "economic_observation",
            "unverified_claim",
            "market_commentary",
            "speculation",
        } and any(entry["matched"] for entry in matches if entry["dimension"] == "commodities_inputs")
        proposal_context = event_kind == "regulatory_proposal" and (
            direct_company or any(entry["matched"] for entry in matches if entry["dimension"] in {"segments_products", "geography_exposure", "commodities_inputs", "business_and_industry"})
        )
        commentary_context = direct_company and event_kind in {
            "market_commentary",
            "speculation",
            "unverified_claim",
            "document_publication",
        }
        trade_disclosure = bool(
            re.search(
                r"(?:\brep\.|\brepresentative\b|\bsenator\b|\bcongressman\b|\bcongresswoman\b|\bpolitician\b).{0,80}\b(?:holdings?|shares?|stock|sells?|sold|buys?|bought|trade)\b",
                event_text,
                re.IGNORECASE,
            )
        )
        if trade_disclosure:
            level = "irrelevant"
        elif commodity_context or proposal_context or commentary_context:
            level = "contextual"
        else:
            level = "irrelevant"
        materiality = assess_financial_materiality({**event, "event_kind": event_kind}, company, verification=verification, geopolitical=geopolitical, evidence=evidence_for_materiality)
    elif materiality.get("classification") == "verified_material_event":
        level = "material"
    elif materiality.get("classification") in {"potential_important_lead", "relevant_but_immaterial", "background_or_commentary"}:
        if level == "material":
            level = "contextual"
    elif materiality.get("classification") == "irrelevant":
        level = "irrelevant"
    return {
        "level": level,
        "score": round(score, 3),
        "matches": matches,
        "direct_company_mention": direct_company,
        "event_category": event.get("event_category"),
        "event_kind": event_kind,
        "event_kind_label": materiality.get("event_kind_label"),
        "materiality_prior": "high" if event.get("event_category") in _MATERIAL_CATEGORIES and level == "material" else ("medium" if level == "material" else "low"),
        "requires_follow_up_research": level in {"material", "contextual"} and not direct_company,
        "irrelevant_headline_cannot_create_exposure": level == "irrelevant",
        "materiality_assessment": materiality,
        "relevance_is_not_materiality": True,
    }


def verify_event(event: dict, *, as_of: str | None = None) -> dict:
    """Evidence verification summary using claim-dependent source quality and substantive content.

    Primary verification applies to a specific, substantive claim. Document headers, cover pages and
    boilerplate never establish primary verification of a material regulatory or financial event.
    """
    event = event if isinstance(event, dict) else {}
    snapshot = point_in_time_event(event, as_of=as_of) if as_of else event
    if snapshot is None:
        return {"available": False, "reason": "event_not_known_at_as_of", "verification_status": "unknown", "signals": [], "substantive_claims": 0}
    claims = snapshot.get("claims") or []
    synthetic_claims = False
    if not claims and (snapshot.get("title") or snapshot.get("summary") or snapshot.get("raw_text") or snapshot.get("text")):
        claims = [
            {
                "title": snapshot.get("title") or "",
                "summary": snapshot.get("summary") or "",
                "text": snapshot.get("raw_text") or snapshot.get("text") or "",
                "source_id": snapshot.get("source_id") or "google_news_rss",
                "accessible": snapshot.get("accessible", True),
                "discovery_only": snapshot.get("discovery_only", False),
                "claim_type": snapshot.get("claim_type") or "",
                "metadata": snapshot.get("metadata") if isinstance(snapshot.get("metadata"), dict) else {},
                "published_at": snapshot.get("published_at") or snapshot.get("first_known_at"),
            }
        ]
        synthetic_claims = True
    signals = []
    substantive_claims = []
    header_only_claims = []
    for claim in claims:
        substance = claim_substance(claim)
        signal = assess_claim(
            source_id=str(claim.get("source_id") or "google_news_rss"),
            claim={"claim_type": claim.get("claim_type"), "locator": claim.get("url") or claim.get("document_id")},
            text=str(claim.get("title") or "") + " " + str(claim.get("summary") or ""),
            source_url=claim.get("url"),
            accessible=bool(claim.get("accessible")),
        )
        substantive = bool(substance.get("substantive") and substance.get("supports_event_claim"))
        signal["substantive"] = bool(substance.get("substantive"))
        signal["supports_specific_event_claim"] = substantive
        signal["evidence_status_class"] = substance.get("evidence_status_class")
        if substantive:
            substantive_claims.append(claim)
        elif substance.get("evidence_status_class") == "header_or_boilerplate_only":
            header_only_claims.append(claim)
        signals.append(signal)
    independent = 0 if synthetic_claims else int(snapshot.get("independent_source_count") or 0)
    primary = []
    for signal, claim in zip(signals, claims, strict=False):
        if signal["evidence_status"] != "announcement_verified" or not signal.get("supports_specific_event_claim"):
            continue
        descriptor = get_source(str(claim.get("source_id") or "google_news_rss"))
        if signal["source_tier"] == "A":
            primary.append(signal)
        elif (
            signal["source_tier"] == "B"
            and descriptor["family"] == "official_corporate"
            and signal.get("claim_type") in {"official_statement", "verified_fact"}
            and claim.get("accessible")
            and not claim.get("discovery_only")
        ):
            # Issuer IR is authoritative for a specific, substantive factual announcement (e.g. a
            # signed contract) but not for headers, management expectations or independent assessment.
            primary.append(signal)
    conflicts = snapshot.get("conflicting_evidence") or []
    discovery_only = all(bool(claim.get("discovery_only")) for claim in claims) if claims else True
    if conflicts:
        status = "conflicting_or_contested"
    elif primary and independent >= 2 and len({str(claim.get("publisher") or "").lower() for claim in substantive_claims}) >= 2:
        status = "verified_primary_and_corroborated"
    elif primary:
        status = "verified_primary"
    elif independent >= 2 and len(substantive_claims) >= 2:
        status = "corroborated_independent_reporting"
    elif claims and header_only_claims and len(header_only_claims) == len(claims):
        status = "header_only_or_boilerplate_only"
    elif any(claim.get("accessible") for claim in claims):
        status = "single_source"
    elif discovery_only:
        status = "discovery_only"
    else:
        status = "unknown"
    corroboration_needed = status in {"single_source", "discovery_only", "conflicting_or_contested", "header_only_or_boilerplate_only"} and not primary
    return {
        "available": True,
        "verification_status": status,
        "independent_source_count": independent,
        "claim_count": 0 if synthetic_claims else len(claims),
        "primary_claims": len(primary),
        "substantive_claim_count": len(substantive_claims),
        "header_only_claim_count": len(header_only_claims),
        "supports_material_event_claim": bool(primary or (len(substantive_claims) >= 2 and independent >= 2)),
        "primary_verification_basis": "specific_substantive_claim_only" if primary else None,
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


_GENERIC_SCOPE_TOKENS = {
    "a",
    "an",
    "and",
    "or",
    "of",
    "for",
    "the",
    "to",
    "in",
    "on",
    "with",
    "by",
    "from",
    "other",
    "new",
    "used",
    "product",
    "products",
    "service",
    "services",
    "system",
    "systems",
    "software",
    "technology",
    "technologies",
    "equipment",
    "solution",
    "solutions",
    "platform",
    "platforms",
    "component",
    "components",
    "material",
    "materials",
    "industry",
    "market",
    "markets",
    "company",
    "business",
    "segment",
    "segments",
    "sale",
    "sales",
    "global",
}


def _product_scope_matches(event: dict, company: dict, text: str) -> tuple[bool, list[str], str]:
    event_products = {str(product).lower() for product in (event.get("products") or []) if str(product).strip()}
    company_products = {str(product).lower() for product in (company.get("products") or []) if str(product).strip()}
    if not event_products:
        return False, [], "event_product_scope_not_specified"
    direct = sorted(company_products & event_products)
    if direct:
        return True, direct, "exact_product_label_match"
    event_tokens = set(_tokens(" ".join(event_products))) - _GENERIC_SCOPE_TOKENS
    company_tokens = (set(_tokens(" ".join(company_products))) | set(_tokens(" ".join(company.get("segments") or []))) | set(_tokens(str(company.get("industry") or "")))) - _GENERIC_SCOPE_TOKENS
    token_overlap = sorted(event_tokens & company_tokens)
    if token_overlap:
        return True, token_overlap, "product_or_industry_token_overlap"
    # Restriction text may name a covered product class that overlaps the company's disclosed product lines by substring.
    matched = []
    for product in company_products:
        if product and any(product in event_product or event_product in product for event_product in event_products if len(product) >= 4 and len(event_product) >= 4):
            matched.append(product)
    if matched:
        return True, matched, "product_name_substring_match"
    return False, [], "no_product_scope_match"


def assess_event_geopolitical_exposure(event: dict, company: dict) -> dict:
    """Distinguish geographic exposure, direct legal applicability, indirect, supply-chain and contextual exposure."""
    event = event if isinstance(event, dict) else {}
    company = company if isinstance(company, dict) else {}
    geography = {str(country).upper() for country in (company.get("geography_sales") or []) + (company.get("geography_production") or [])}
    jurisdictions = {str(jurisdiction).upper() for jurisdiction in (event.get("jurisdictions") or [])}
    overlap = sorted(geography & jurisdictions)
    text = " ".join([str(event.get("title") or ""), str(event.get("summary") or ""), str(event.get("raw_text") or "")])
    event_products = [str(product) for product in (event.get("products") or []) if str(product).strip()]
    explicit_products = bool(event_products) or bool(
        re.search(r"\b(?:covered products?|advanced chips?|lithography|semiconductor manufacturing equipment|equipment|semiconductors?|dual-use|licensing requirements?)\b", text, re.IGNORECASE)
    )
    direct_application = None
    applicability = "unresolved_applicability"
    reasons: list[str] = []
    matched_products: list[str] = []
    product_scope_basis = "not_evaluated"
    restriction_category = event.get("event_category") in {"export_control", "sanctions", "tariff", "trade_restriction", "regulatory_change"}
    if overlap and restriction_category:
        matched, matched_products, product_scope_basis = _product_scope_matches(event, company, text)
        if not explicit_products or not event_products:
            applicability = "unresolved_applicability"
            direct_application = None
            reasons.append("geographic exposure exists but product-level legal scope is not established by an explicit product list")
        elif matched:
            applicability = "direct_legal_applicability_likely"
            direct_application = True
            reasons.append(f"company products overlap event scope and geographic exposure {overlap}")
        else:
            applicability = "geographic_exposure_without_direct_scope_match"
            direct_application = False
            reasons.append("company has geographic exposure but no verified product-scope match")
    else:
        # No direct restriction applicability: distinguish supply-chain, indirect customer and contextual exposure.
        customer_match = bool(company.get("customers") and any(customer.lower() in text.lower() for customer in company.get("customers") or []))
        supply_match = any(str(supplier).lower() in text.lower() for supplier in (company.get("suppliers") or []) if supplier) or any(
            commodity.lower() in text.lower() for commodity in (company.get("commodities") or []) if commodity
        )
        if customer_match:
            applicability = "indirect_customer_exposure"
            direct_application = False
            reasons.append("indirect exposure through a named customer or supplier")
        elif supply_match:
            applicability = "supply_chain_exposure"
            direct_application = False
            reasons.append("company input/supply-chain dependency appears in the event; no direct legal applicability established")
        elif overlap:
            applicability = "geographic_exposure_only"
            direct_application = False
            reasons.append("event is not a trade restriction; geography overlap is economic exposure only")
        else:
            applicability = "no_supported_applicability"
            direct_application = False
            reasons.append("no supported jurisdiction, product, customer, supplier or input exposure")
    if company.get("customers") and any(customer.lower() in text.lower() for customer in company.get("customers") or []) and applicability != "direct_legal_applicability_likely":
        applicability = "indirect_customer_exposure"
        reasons.append("indirect exposure through a named customer or supplier")
    if applicability == "geographic_exposure_without_direct_scope_match" and any(str(supplier).lower() in text.lower() for supplier in (company.get("suppliers") or []) if supplier):
        reasons.append("supplier named in the event establishes an indirect supply-chain channel, not direct legal applicability")
    return {
        "schema": "m7_5_4b_event_geopolitical_exposure_v1",
        "event_id": event.get("canonical_event_id"),
        "company_id": company.get("company_id"),
        "geographic_exposure_countries": sorted(geography),
        "event_jurisdictions": sorted(jurisdictions),
        "jurisdiction_overlap": overlap,
        "event_products": event_products,
        "matched_products": matched_products,
        "product_scope_basis": product_scope_basis,
        "distinctions": {
            "geographic_exposure": bool(overlap),
            "direct_legal_applicability": direct_application,
            "indirect_customer_exposure": applicability == "indirect_customer_exposure",
            "supply_chain_exposure": applicability == "supply_chain_exposure",
            "contextual_relevance": applicability in {"contextual_relevance", "geographic_exposure_only", "geographic_exposure_without_direct_scope_match", "unresolved_applicability"},
            "unresolved_applicability": applicability in {"unresolved_applicability", "geographic_exposure_only", "geographic_exposure_without_direct_scope_match"},
            "no_supported_applicability": applicability == "no_supported_applicability",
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
    substance, event_kind = _event_substance_and_kind(event, company, as_of=as_of)
    materiality = assess_financial_materiality(
        {**event, "event_kind": event_kind},
        company,
        verification=verification,
        geopolitical=geopolitical,
        evidence=substance,
    )
    return {
        "schema": "m7_5_4b_1_event_company_assessment_v2",
        "event_id": event.get("canonical_event_id"),
        "company_id": company.get("company_id"),
        "as_of": as_of,
        "event_kind": event_kind,
        "relevance": relevance,
        "verification": verification,
        "geopolitical_exposure": geopolitical,
        "financial_materiality": materiality,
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
