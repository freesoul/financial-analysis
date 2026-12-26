"""Economic peer discovery, identity/business verification, similarity and purpose-separated baskets.


Builds on the existing ``analysis.peers`` discovery and similarity services. Candidate proposals
from filings, existing evidence, providers and AI remain hypotheses until identity and business
verification. Valuation multiples are never inputs to similarity or basket selection; eligibility
is assessed independently for each analytical purpose.
"""
# pylint: disable=too-many-lines

from __future__ import annotations

import copy
import json
import math
import re

from .economic_profile import build_economic_profile
from .peers import _overlap_ratio, _revenue_model_signals, _tokens

BASKET_NAMES = {
    "A": "direct_competitors",
    "B": "economic_comparables",
    "C": "segment_peers",
    "D": "relative_valuation_comparables",
    "E": "cost_of_capital_peers",
    "F": "operating_benchmark_peers",
    "G": "adjacent_substitute_businesses",
}
LEGACY_BASKET_ALIASES = {
    "direct_competitors": "direct_operating_competitors",
    "economic_comparables": "economic_analogues",
    "segment_peers": "segment_specific",
    "relative_valuation_comparables": "valuation_comparables",
    "cost_of_capital_peers": "cost_of_capital_comparables",
}

# Dimension weights are configured per analytical purpose/archetype, never one universal formula.
DEFAULT_DIMENSION_WEIGHTS = {
    "product_overlap": 1.4,
    "customer_overlap": 1.0,
    "revenue_model_similarity": 1.2,
    "segment_composition": 1.0,
    "revenue_growth": 0.6,
    "gross_margin": 0.7,
    "operating_margin": 0.9,
    "recurring_revenue": 0.8,
    "roic_reinvestment": 0.7,
    "asset_capital_intensity": 0.7,
    "geographic_exposure": 0.4,
    "size_maturity": 0.4,
    "leverage": 0.4,
    "cyclicality": 0.5,
    "regulatory_exposure": 0.4,
    "commodity_exposure": 0.5,
    "risk_factor_overlap": 0.5,
    "industry_value_chain_support": 0.5,
    "brand_pricing_power": 0.6,
    "specific_product_overlap": 1.0,
}
_GENERIC_OVERLAP_TOKENS = {
    "company",
    "companies",
    "business",
    "businesses",
    "products",
    "product",
    "services",
    "service",
    "market",
    "markets",
    "global",
    "international",
    "worldwide",
    "leading",
    "provider",
    "providers",
    "customer",
    "customers",
    "consumer",
    "consumers",
    "brand",
    "brands",
    "luxury",
    "premium",
    "performance",
    "manufacturing",
    "manufacturer",
    "manufacturers",
    "operating",
    "operations",
    "financial",
    "commercial",
    "portfolio",
    "offering",
    "offerings",
    "solutions",
    "platform",
}
_BRAND_TOKENS = {"luxury", "prestige", "prestigious", "exclusive", "scarcity", "heritage", "haute", "couture", "premium", "iconic"}
_PRICE_TIERS = {
    "ultra_luxury": ("ultra-luxury", "ultra luxury", "haute couture", "hypercar", "exclusive luxury"),
    "luxury": ("luxury", "prestige", "prestigious", "exclusive", "premium"),
    "performance": ("performance", "sports car", "racing", "supercar"),
    "mass_market": ("mass-market", "mass market", "economy", "budget", "low-cost", "entry-level"),
}
_CUSTOMER_GROUPS = {
    "affluent_discretionary": ("luxury", "affluent", "high-net-worth", "discretionary", "prestige"),
    "enterprise_business": ("enterprise", "business customers", "corporate", "commercial customers", "smb"),
    "mass_consumer": ("consumers", "retail customers", "mass market", "households"),
    "government": ("government", "public sector", "municipal"),
    "passenger_traveler": ("passenger", "travelers", "air travel"),
    "industrial_customer": ("industrial customers", "manufacturers", "utilities", "semiconductor manufacturers"),
}
_PRODUCT_CATEGORIES = {
    "automotive": ("automobile", "automobiles", "automotive", "car", "cars", "vehicle", "vehicles", "motorcycle", "motorcycles", "supercar", "sports car", "suv", "truck"),
    "luxury_goods": (
        "leather goods",
        "handbags",
        "handbag",
        "fashion",
        "apparel",
        "jewelry",
        "jewellery",
        "watches",
        "watchmaking",
        "perfumery",
        "perfume",
        "silk",
        "ready-to-wear",
        "haute couture",
        "wines",
        "cosmetics",
    ),
    "software": ("software", "saas", "application", "applications", "cloud platform", "software platform"),
    "streaming_video": ("streaming", "streaming service", "subscription video", "video content", "television series", "streaming entertainment"),
    "semiconductor": ("semiconductor", "semiconductors", "wafer", "wafers", "lithography", "foundry", "chip", "chips"),
    "airline": ("airline", "airlines", "air travel", "air transportation", "scheduled air", "air carrier", "network carrier", "low-cost carrier", "ultra low-cost", "passenger airline", "aircraft"),
    "energy": ("oil", "natural gas", "crude oil", "refining", "refinery", "upstream", "downstream", "petroleum"),
    "banking": ("bank", "banking", "deposits", "loans", "lending", "commercial bank"),
    "reit": ("real estate investment trust", "reit", "net lease", "net-lease", "commercial properties", "commercial property"),
}

_CHARACTERISTIC_KEYWORDS = {
    "recurring_revenue": ("subscription", "recurring", "renewal", "installed base", "long-term lease", "net lease", "rent"),
    "advertising_exposure": ("advertising", "ad-supported"),
    "commodity_exposure": ("commodity", "crude", "oil price", "natural gas", "fuel"),
    "cyclicality": ("cyclical", "economic cycle", "semiconductor cycle", "macroeconomic"),
    "brand_pricing_power": ("luxury", "prestige", "pricing power", "scarcity", "exclusive", "heritage", "brand"),
    "regulatory_environment": ("regulated", "regulation", "regulatory", "compliance", "bank capital"),
    "geographic_exposure": ("international", "global", "north america", "europe", "asia", "china"),
    "capital_intensity": ("capital intensive", "manufacturing", "fabrication", "fleet", "property", "equipment", "capex"),
    "content_investment": ("content", "film", "series", "production", "licensing"),
}

ARCHETYPE_DIMENSION_OVERRIDES = {
    "bank": {"revenue_model_similarity": 1.5, "regulatory_exposure": 1.2, "leverage": 0.8, "asset_capital_intensity": 0.0, "gross_margin": 0.0, "operating_margin": 0.6, "commodity_exposure": 0.0},
    "reit": {"asset_capital_intensity": 1.2, "leverage": 0.9, "recurring_revenue": 1.1, "gross_margin": 0.0, "commodity_exposure": 0.0},
    "bank_like": {"leverage": 0.4},
    "luxury": {"product_overlap": 1.2, "customer_overlap": 1.0, "gross_margin": 1.0, "operating_margin": 0.7, "asset_capital_intensity": 0.6, "brand_pricing_power": 1.2},
    "airline": {"asset_capital_intensity": 1.2, "leverage": 0.9, "cyclicality": 0.8, "commodity_exposure": 0.8},
    "semiconductor_foundry": {"asset_capital_intensity": 1.4, "cyclicality": 0.8, "geographic_exposure": 0.6, "gross_margin": 0.9},
    "semiconductor_equipment": {"asset_capital_intensity": 0.9, "cyclicality": 0.8, "gross_margin": 0.8},
    "integrated_energy": {"commodity_exposure": 1.5, "asset_capital_intensity": 1.2, "cyclicality": 1.0},
    "streaming": {"recurring_revenue": 1.1, "customer_overlap": 1.0, "revenue_model_similarity": 1.3, "asset_capital_intensity": 0.5},
}
SIMILARITY_THRESHOLDS = {
    "direct_competitors": {"score": 0.05, "coverage": 0.10},
    "economic_comparables": {"score": 0.25, "coverage": 0.25},
    "segment_peers": {"score": 0.0, "coverage": 0.0},
    "relative_valuation_comparables": {"score": 0.28, "coverage": 0.30},
    "cost_of_capital_peers": {"score": 0.25, "coverage": 0.25},
    "operating_benchmark_peers": {"score": 0.25, "coverage": 0.28},
    "adjacent_substitute_businesses": {"score": 0.30, "coverage": 0.30},
}


def canonical_issuer_key(candidate: dict) -> str:
    """Stable economic-issuer key independent of listing/exchange/share class."""
    for field in ("cik", "isin", "lei"):
        value = str(candidate.get(field) or "").strip().upper()
        if value:
            if field == "cik":
                digits = re.sub(r"\D", "", value)
                if digits:
                    return f"cik:{int(digits)}"
            else:
                return f"{field}:{value}"
    legal_name = re.sub(r"[^a-z0-9]+", " ", str(candidate.get("legal_name") or candidate.get("name") or "").lower()).strip()
    generic = {"", "unknown", "n a", "na"}
    if legal_name not in generic and len(legal_name) >= 3:
        return f"name:{legal_name}"
    ticker = str(candidate.get("ticker") or candidate.get("symbol") or "").strip().upper()
    return f"ticker:{ticker}" if ticker else "unidentified"


def resolve_peer_identity(candidate: dict) -> dict:
    """Resolve listing/security/canonical issuer identity without confusing exchange with domicile."""
    row = copy.deepcopy(candidate or {})
    cik = str(row.get("cik") or row.get("canonical_cik") or "").strip()
    if cik:
        digits = re.sub(r"\D", "", cik)
        cik = str(int(digits)) if digits else ""
    isin = str(row.get("isin") or "").strip().upper()
    lei = str(row.get("lei") or "").strip().upper()
    name = row.get("legal_name") or row.get("name") or row.get("company_name")
    ticker = str(row.get("ticker") or row.get("symbol") or "").strip().upper()
    listing = {
        "ticker": ticker or None,
        "exchange": row.get("exchange") or row.get("listing_exchange"),
        "trading_currency": row.get("trading_currency") or row.get("currency"),
        "security_type": row.get("security_type") or ("adr" if row.get("adr_ratio") else "ordinary_share" if ticker else "unknown"),
        "adr_ratio": row.get("adr_ratio"),
    }
    verified_sources = []
    if cik:
        verified_sources.append("sec_cik")
    if isin:
        verified_sources.append("isin")
    if lei:
        verified_sources.append("lei")
    if row.get("identity_verified_by") or row.get("identity_source"):
        verified_sources.append(str(row.get("identity_verified_by") or row.get("identity_source")))
    identity_verified = bool((cik or isin or lei) and name) or bool(row.get("identity_verified"))
    row.update(
        {
            "canonical_issuer_key": canonical_issuer_key({"cik": cik, "isin": isin, "lei": lei, "legal_name": name, "ticker": ticker}),
            "canonical_ticker": ticker or row.get("canonical_ticker"),
            "legal_name": name,
            "cik": cik or None,
            "isin": isin or None,
            "lei": lei or None,
            "domicile": row.get("domicile") or row.get("country_of_domicile") or row.get("country"),
            "listing": listing,
            "listings": row.get("listings") or ([listing] if ticker else []),
            "security_type": listing["security_type"],
            "trading_currency": listing["trading_currency"],
            "reporting_currency": row.get("reporting_currency") or row.get("financial_currency"),
            "identity_status": "verified" if identity_verified else "unverified_candidate",
            "identity_verified": identity_verified,
            "identity_verification_sources": verified_sources,
            "listing_exchange_is_not_domicile": True,
        }
    )
    return row


def extract_competitor_candidates_from_evidence(document: dict) -> list[dict]:
    """Extract competitor disclosures from annual/regulatory/earnings evidence as candidate hypotheses."""
    candidates: list[dict] = []
    patterns = [
        re.compile(r"(?:principal\s+)?competitors?(?:\s+(?:include|were|are|consist\s+of))?\s*[:\-]?\s*([^.;]{3,240})", re.IGNORECASE),
        re.compile(r"compete(?:s|d)?\s+(?:primarily\s+)?with\s+([^.;]{3,240})", re.IGNORECASE),
        re.compile(r"competition\s+(?:from|includes?)\s+([^.;]{3,240})", re.IGNORECASE),
    ]
    for record in document.get("evidence") or []:
        if not isinstance(record, dict):
            continue
        text = str(record.get("text") or "")
        if not text:
            continue
        for pattern in patterns:
            for match in pattern.finditer(text):
                clause = match.group(1)
                # Extract explicit ticker annotations first, then comma/and separated company names.
                annotated = re.findall(r"([A-Z][A-Za-z0-9&.\- ]{2,60}?)\s*\((?:NASDAQ|NYSE|NYSE American|LSE|Euronext|TYO|HKEX|TSX|ASX|SIX|XETRA|BIT)\s*[:\-]?\s*([A-Z0-9.\-]{1,10})\)", clause)
                for name, ticker in annotated:
                    candidates.append(
                        {
                            "name": name.strip(" ,"),
                            "ticker": ticker.strip(),
                            "discovery_source": "issuer_filing_competitor_disclosure",
                            "discovery_evidence_ids": [record.get("evidence_id")] if record.get("evidence_id") else [],
                            "discovery_excerpt": match.group(0)[:300],
                            "identity_status": "unverified_candidate",
                            "business_status": "unverified_candidate",
                            "hypothesis_only": True,
                        }
                    )
                # Capture unannotated names only for short, clearly enumerated clauses.
                cleaned = re.sub(r"\([^)]*\)", "", clause)
                parts = [part.strip(" .\t\n") for part in re.split(r",|\band\b", cleaned) if part.strip(" .\t\n")]
                for part in parts[:10]:
                    if not 2 <= len(part) <= 80:
                        continue
                    if any(word in part.lower() for word in ("competitor", "company", "businesses", "including", "such as", "our ")):
                        continue
                    words = part.split()
                    if len(words) > 8 or not all(word[:1].isupper() or word.lower() in {"of", "the", "and", "de", "van", "der"} for word in words):
                        continue
                    candidates.append(
                        {
                            "name": part,
                            "ticker": None,
                            "discovery_source": "issuer_filing_competitor_disclosure",
                            "discovery_evidence_ids": [record.get("evidence_id")] if record.get("evidence_id") else [],
                            "discovery_excerpt": match.group(0)[:300],
                            "identity_status": "unverified_candidate",
                            "business_status": "provisional_disclosure_peer",
                            "hypothesis_only": True,
                        }
                    )
    return candidates


def propose_peer_candidates_ai(ai_client, *, company_id: str, economic_profile: dict, evidence: list[dict], max_candidates: int = 12, stage: str = "peer_discovery") -> dict:
    """Controlled AI candidate proposals; identity/business verification remains deterministic and required."""
    if ai_client is None:
        return {"used": False, "reason": "ai_client_not_available", "candidates": [], "calls": 0, "cost_eur": 0.0}
    # Only public company identity/business evidence is transmitted; portfolio data is never accepted here.
    safe_evidence = [{"evidence_id": r.get("evidence_id"), "kind": r.get("kind"), "text": str(r.get("text") or "")[:600]} for r in evidence or [] if isinstance(r, dict)][:14]
    system = (
        "You are a skeptical equity research peer-discovery analyst. Propose genuinely comparable public companies "
        "using the supplied public evidence and economic profile. Candidate suggestions are hypotheses only. "
        'Do not invent financial metrics, prices, guidance or evidence IDs. Return JSON: {"candidates": '
        '[{"ticker":str,"name":str,"exchange":str,"domicile":str,"rationale":str,"discovery_evidence_ids":[str],'
        '"similarities":[str],"differences":[str]}], "missing_information":[str]}.'
    )
    user = json.dumps(
        {
            "company_id": company_id,
            "economic_profile": {
                "archetypes": economic_profile.get("archetypes"),
                "segments": economic_profile.get("segments"),
                "dimensions": economic_profile.get("dimensions"),
                "characteristics": {k: v.get("value") for k, v in (economic_profile.get("characteristics") or {}).items() if v.get("value") not in (None, [])},
            },
            "public_evidence": safe_evidence,
            "maximum_candidates": max_candidates,
            "privacy": "public companies and public evidence only; no portfolio holdings",
        },
        ensure_ascii=False,
    )
    try:
        payload = ai_client.chat_json(
            role=f"peer_discovery:{company_id}",
            system=system,
            user=user,
            max_output_tokens=2600,
            stage=stage,
            ticker=company_id,
            prompt_version="peer_discovery_v1",
        )
        if not isinstance(payload, dict) or not isinstance(payload.get("candidates"), list):
            raise ValueError("AI peer discovery payload missing candidates list")
        valid_ids = {str(r.get("evidence_id")) for r in evidence or [] if isinstance(r, dict) and r.get("evidence_id")}
        candidates = []
        for item in payload["candidates"][:max_candidates]:
            if not isinstance(item, dict) or not (item.get("ticker") or item.get("name")):
                continue
            cited = [str(x) for x in (item.get("discovery_evidence_ids") or [])]
            unknown = [x for x in cited if x not in valid_ids]
            if unknown:
                continue
            candidates.append(
                {
                    "ticker": str(item.get("ticker") or "").strip().upper() or None,
                    "name": str(item.get("name") or "").strip() or None,
                    "exchange": item.get("exchange"),
                    "domicile": item.get("domicile"),
                    "discovery_source": "ai_proposed_candidate_hypothesis",
                    "discovery_reason": item.get("rationale"),
                    "discovery_evidence_ids": cited,
                    "ai_proposed_similarities": item.get("similarities") or [],
                    "ai_proposed_differences": item.get("differences") or [],
                    "identity_status": "unverified_candidate",
                    "business_status": "unverified_candidate",
                    "hypothesis_only": True,
                    "requires_independent_verification": True,
                }
            )
        return {
            "used": True,
            "reason": None,
            "candidates": candidates,
            "missing_information": payload.get("missing_information") or [],
            "calls": 1,
            "cost_eur": float((ai_client.usage_summary() or {}).get("estimated_cost_eur") or 0.0),
            "policy": "AI suggestions remain unverified candidate hypotheses until independent identity and business-model verification",
        }
    except Exception as exc:  # pylint: disable=broad-except
        return {"used": False, "reason": f"{type(exc).__name__}: {exc}", "candidates": [], "calls": 1, "cost_eur": float((ai_client.usage_summary() or {}).get("estimated_cost_eur") or 0.0)}


def merge_candidates(candidates: list[dict]) -> list[dict]:
    """Deduplicate economic issuers across listings and merge discovery evidence."""
    merged: dict[str, dict] = {}
    for raw in candidates:
        if not isinstance(raw, dict):
            continue
        row = resolve_peer_identity(raw)
        key = row["canonical_issuer_key"]
        if key not in merged:
            row["discovery_sources"] = sorted({row.get("discovery_source")} - {None})
            row["discovery_evidence_ids"] = sorted({str(x) for x in (row.get("discovery_evidence_ids") or []) if x})
            merged[key] = row
            continue
        existing = merged[key]
        sources = set(existing.get("discovery_sources") or [])
        if row.get("discovery_source"):
            sources.add(row["discovery_source"])
        existing["discovery_sources"] = sorted(sources)
        existing["discovery_evidence_ids"] = sorted(set(existing.get("discovery_evidence_ids") or []) | {str(x) for x in (row.get("discovery_evidence_ids") or []) if x})
        listings = existing.get("listings") or []
        if row.get("listing") and row["listing"].get("ticker") and row["listing"]["ticker"] not in {entry.get("ticker") for entry in listings if isinstance(entry, dict)}:
            listings.append(row["listing"])
        existing["listings"] = listings
        # Preserve the strongest verified identity fields.
        for field in (
            "cik",
            "isin",
            "lei",
            "legal_name",
            "name",
            "domicile",
            "reporting_currency",
            "description",
            "business_model",
            "archetype",
            "segments",
            "segment_labels",
            "risk_factors",
            "industry",
            "sector",
            "identity_source",
        ):
            if not existing.get(field) and row.get(field):
                existing[field] = row[field]
        if row.get("identity_status") == "verified":
            existing["identity_status"] = "verified"
        existing["aliases"] = sorted(set(existing.get("aliases") or []) | ({row.get("ticker")} if row.get("ticker") else set()) - {existing.get("ticker")})
    return sorted(merged.values(), key=lambda item: item.get("ticker") or item.get("legal_name") or "")


def verify_peer_business(candidate: dict) -> dict:
    """Deterministic business-model verification; AI/disclosure-only hypotheses stay provisional."""
    row = copy.deepcopy(candidate or {})
    description = str(row.get("description") or row.get("business_description") or "")
    segments = row.get("segments") or row.get("segment_labels") or []
    profile = row.get("profile") if isinstance(row.get("profile"), dict) else {}
    business_text = " ".join([description, str(row.get("business_model") or ""), str(profile.get("description") or "")])
    sources = row.get("discovery_sources") or ([row.get("discovery_source")] if row.get("discovery_source") else [])
    description_source = row.get("description_source") if isinstance(row.get("description_source"), dict) else {}
    independent_profile = bool(description_source.get("provider") and str(description_source.get("provider")).lower() not in {"candidate_evidence", "ai_proposed_candidate_hypothesis"})
    only_ai_or_disclosure = bool(sources) and all(source in {"ai_proposed_candidate_hypothesis", "issuer_filing_competitor_disclosure"} for source in sources) and not independent_profile
    old_similarity = row.get("similarity") if isinstance(row.get("similarity"), dict) else {}
    old_description_evidence = isinstance(old_similarity.get("description_token_overlap"), (int, float)) and float(old_similarity.get("description_token_overlap") or 0.0) >= 0.04
    has_substance = (
        len(business_text.strip()) >= 60
        or bool(row.get("business_description_evidence_available"))
        or old_description_evidence
        or (bool(segments) and bool(row.get("archetype") or row.get("business_model")))
    )
    if has_substance and not only_ai_or_disclosure:
        status = "verified"
        reason = "independent_business_description_or_segment_evidence"
    elif has_substance:
        status = "provisional"
        reason = "business description/segment exists but only candidate/AI/disclosure evidence; independent acquisition verification required"
    else:
        status = "unverified_candidate"
        reason = "no substantive independent business description or segment evidence"
    row.update(
        {
            "business_status": status,
            "business_verification_reason": reason,
            "business_verified": status == "verified",
            "revenue_model_signals": row.get("revenue_model_signals") or _revenue_model_signals(business_text),
            "segments": segments,
            "segment_labels": segments,
        }
    )
    return row


def _profile_characteristic(profile: dict, name: str):
    characteristics = profile.get("characteristics") or {}
    item = characteristics.get(name)
    if isinstance(item, dict):
        value = item.get("value")
        if value not in (None, [], ""):
            return value
    if profile.get(name) not in (None, [], ""):
        return profile.get(name)
    if name in (profile.get("deterministic_metrics") or {}):
        return (profile.get("deterministic_metrics") or {}).get(name)
    return None


def _numeric_similarity(subject, candidate, tolerance: float) -> float | None:
    if not isinstance(subject, (int, float)) or not isinstance(candidate, (int, float)):
        return None
    if not (math.isfinite(float(subject)) and math.isfinite(float(candidate))):
        return None
    return max(0.0, 1.0 - abs(float(subject) - float(candidate)) / max(tolerance, abs(float(subject)), abs(float(candidate)), 1e-9))


def _binary_similarity(subject_values, candidate_values) -> float | None:
    left = {str(v).lower() for v in (subject_values if isinstance(subject_values, (list, tuple, set)) else [subject_values]) if v}
    right = {str(v).lower() for v in (candidate_values if isinstance(candidate_values, (list, tuple, set)) else [candidate_values]) if v}
    if not left or not right:
        return None
    return 1.0 if left & right else 0.0


def _configured_weights(archetypes: list[str], override: dict | None = None) -> dict:
    weights = dict(DEFAULT_DIMENSION_WEIGHTS)
    for archetype in archetypes or []:
        weights.update(ARCHETYPE_DIMENSION_OVERRIDES.get(archetype, {}))
    if override:
        weights.update(override)
    return weights


def _specific_tokens(text: str) -> set[str]:
    return {token for token in _tokens(text) if token not in _GENERIC_OVERLAP_TOKENS}


def _specific_overlap_raw(subject_text: str, candidate_text: str) -> float | None:
    left, right = _specific_tokens(subject_text), _specific_tokens(candidate_text)
    if not left or not right:
        return None
    return _overlap_ratio(left, right)


def _product_categories(text: str) -> set[str]:
    lowered = str(text or "").lower()
    return {name for name, needles in _PRODUCT_CATEGORIES.items() if any(needle in lowered for needle in needles)}


def _price_tiers(text: str) -> set[str]:
    lowered = str(text or "").lower()
    return {name for name, needles in _PRICE_TIERS.items() if any(needle in lowered for needle in needles)}


def _customer_groups_from_text(text: str) -> set[str]:
    lowered = str(text or "").lower()
    return {name for name, needles in _CUSTOMER_GROUPS.items() if any(needle in lowered for needle in needles)}


def _infer_binary_characteristics(text: str) -> set[str]:
    lowered = str(text or "").lower()
    return {name for name, needles in _CHARACTERISTIC_KEYWORDS.items() if any(needle in lowered for needle in needles)}


def assess_peer_similarity(  # pylint: disable=too-many-statements,too-many-locals
    subject: dict, candidate: dict, *, weights: dict | None = None, config: dict | None = None
) -> dict:
    """Business-model-aware similarity with explicit missing/internal differences and coverage.

    Missing dimensions contribute zero numerator but remain in the denominator, so they never
    increase similarity because observed dimensions happen to match. Valuation multiples are not
    used anywhere in this calculation.
    """
    subject = subject or {}
    candidate = candidate or {}
    archetypes = subject.get("archetypes") or ([subject.get("archetype")] if subject.get("archetype") else [])
    effective_weights = _configured_weights([str(a) for a in archetypes], weights)
    if config and isinstance(config.get("dimension_weights"), dict):
        effective_weights.update(config["dimension_weights"])
    subject_profile = subject.get("profile_source") if isinstance(subject.get("profile_source"), dict) else subject
    candidate_profile = candidate.get("profile") if isinstance(candidate.get("profile"), dict) else candidate
    subject_text = " ".join([str(subject.get("description") or ""), str(subject_profile.get("description") or ""), str(subject_profile.get("business_model") or "")])
    candidate_text = " ".join(
        [
            str(candidate.get("description") or ""),
            str(candidate_profile.get("description") or ""),
            str(candidate_profile.get("business_model") or ""),
            str(candidate.get("discovery_excerpt") or ""),
        ]
    )
    subject_tokens = _tokens(subject_text)
    candidate_tokens = _tokens(candidate_text)
    provided_similarity = candidate.get("similarity") if isinstance(candidate.get("similarity"), dict) else {}
    raw_description_overlap = _overlap_ratio(subject_tokens, candidate_tokens) if subject_tokens and candidate_tokens else None
    if raw_description_overlap is None and isinstance(provided_similarity.get("description_token_overlap"), (int, float)):
        raw_description_overlap = float(provided_similarity["description_token_overlap"])
    values = {}
    # Calibrate the description-evidence floor used by the existing peer service: 4% token
    # overlap is meaningful independent description evidence; 8%+ is strong similarity.
    values["product_overlap"] = max(0.0, min(1.0, raw_description_overlap / 0.08)) if raw_description_overlap is not None else None
    values["industry_value_chain_support"] = (
        1.0
        if raw_description_overlap is not None and raw_description_overlap >= 0.04 and any(float(provided_similarity.get(key) or 0.0) >= 1.0 for key in ("industry_match", "sic_exact", "sector_match"))
        else None
    )
    subject_customers = _profile_characteristic(subject, "customer_types") or subject.get("customers") or subject.get("end_markets")
    candidate_customers = candidate.get("customer_types") or candidate.get("customers") or _profile_characteristic(candidate_profile, "customer_types") or candidate.get("end_markets")
    customer_overlap = _binary_similarity(subject_customers, candidate_customers)
    if customer_overlap is None:
        customer_overlap = _overlap_ratio(_customer_groups_from_text(subject_text), _customer_groups_from_text(candidate_text))
    values["customer_overlap"] = customer_overlap
    subject_categories, candidate_categories = _product_categories(subject_text), _product_categories(candidate_text)
    raw_specific_overlap = _specific_overlap_raw(subject_text, candidate_text)
    if subject_categories and candidate_categories:
        values["specific_product_overlap"] = 1.0 if subject_categories & candidate_categories else 0.0
    else:
        values["specific_product_overlap"] = raw_specific_overlap
    subject_tiers, candidate_tiers = _price_tiers(subject_text), _price_tiers(candidate_text)
    values["price_segment_overlap"] = (1.0 if subject_tiers & candidate_tiers else 0.0) if subject_tiers and candidate_tiers else (None if not subject_tiers else 0.0)
    subject_models = set(subject.get("revenue_model_signals") or _revenue_model_signals(subject_text))
    candidate_models = set(candidate.get("revenue_model_signals") or _revenue_model_signals(candidate_text))
    revenue_model_overlap = _overlap_ratio(subject_models, candidate_models) if subject_models and candidate_models else None
    if revenue_model_overlap is None and isinstance(provided_similarity.get("revenue_model_overlap"), (int, float)):
        revenue_model_overlap = float(provided_similarity["revenue_model_overlap"])
    values["revenue_model_similarity"] = revenue_model_overlap
    subject_segments = {str(x).lower() for x in (subject.get("segments") or subject_profile.get("segments") or []) if x}
    candidate_segments = {str(x).lower() for x in (candidate.get("segments") or candidate.get("segment_labels") or candidate_profile.get("segments") or []) if x}
    if candidate.get("segment_matches_subject") is True:
        values["segment_composition"] = 1.0
    else:
        values["segment_composition"] = _overlap_ratio(subject_segments, candidate_segments) if subject_segments and candidate_segments else None
    # Numeric dimensions: candidate may use peer-metric row keys or profile fields.
    subject_metrics = subject.get("deterministic_metrics") or subject.get("metrics") or {}
    candidate_metrics = candidate.get("metrics") if isinstance(candidate.get("metrics"), dict) else candidate

    def _sval(*keys):
        for key in keys:
            value = subject.get(key)
            if isinstance(value, (int, float)):
                return float(value)
            value = subject_metrics.get(key)
            if isinstance(value, (int, float)):
                return float(value)
            value = _profile_characteristic(subject_profile, key)
            if isinstance(value, (int, float)):
                return float(value)
        return None

    def _cval(*keys):
        for key in keys:
            value = candidate.get(key)
            if isinstance(value, (int, float)):
                return float(value)
            value = candidate_metrics.get(key)
            if isinstance(value, (int, float)):
                return float(value)
            value = candidate_profile.get(key)
            if isinstance(value, (int, float)):
                return float(value)
        return None

    for dimension, keys, tolerance in (
        ("revenue_growth", ("revenue_cagr", "revenue_growth"), 0.12),
        ("gross_margin", ("gross_margin",), 0.15),
        ("operating_margin", ("operating_margin", "ebit_margin"), 0.12),
        ("roic_reinvestment", ("roic_equivalent", "roic"), 0.12),
        ("asset_capital_intensity", ("capex_pct_revenue", "asset_intensity"), 0.10),
        ("leverage", ("net_debt_to_ebitda", "debt_to_equity", "leverage"), 1.0),
    ):
        left = _sval(*keys)
        right = _cval(*keys)
        if dimension == "leverage" and any(a in {"bank", "reit"} for a in archetypes):
            # Bank/REIT leverage is industry-specific; do not compare it with an industrial Hamada basis.
            values[dimension] = None if dimension == "leverage" and "bank" in archetypes else _numeric_similarity(left, right, tolerance)
        else:
            values[dimension] = _numeric_similarity(left, right, tolerance)
    subject_inferred = _infer_binary_characteristics(subject_text) | _infer_binary_characteristics(
        " ".join(str(v.get("value")) for v in (subject.get("characteristics") or {}).values() if isinstance(v, dict) and v.get("value") not in (None, []))
    )
    candidate_inferred = _infer_binary_characteristics(candidate_text)
    for dimension, keys in (
        ("recurring_revenue", ("recurring_revenue",)),
        ("geographic_exposure", ("geographic_exposure",)),
        ("cyclicality", ("cyclicality",)),
        ("regulatory_exposure", ("regulatory_exposure", "regulatory_environment")),
        ("commodity_exposure", ("commodity_exposure",)),
        ("brand_pricing_power", ("brand_pricing_power",)),
    ):
        left = _profile_characteristic(subject, keys[0]) or subject.get(keys[0]) or (keys[1] if len(keys) > 1 and _profile_characteristic(subject, keys[1]) else None) or (keys[0] in subject_inferred)
        right = candidate.get(keys[0]) or _profile_characteristic(candidate_profile, keys[0]) or (keys[0] in candidate_inferred)
        values[dimension] = _binary_similarity(left, right)
    if isinstance(provided_similarity.get("size_similarity"), (int, float)):
        values["size_maturity"] = float(provided_similarity["size_similarity"])
    else:
        subject_size = subject.get("market_cap_m") or subject.get("revenue_m") or _sval("revenue_m")
        candidate_size = candidate.get("market_cap_m") or candidate.get("revenue_m") or _cval("revenue_m")
        if isinstance(subject_size, (int, float)) and isinstance(candidate_size, (int, float)) and subject_size > 0 and candidate_size > 0:
            values["size_maturity"] = max(0.0, 1.0 - min(1.0, abs(math.log10(float(candidate_size) / float(subject_size))) / 2.0))
        else:
            values["size_maturity"] = None
    subject_risks = {str(x).lower() for x in (subject.get("risk_factors") or []) if x}
    candidate_risks = {str(x).lower() for x in (candidate.get("risk_factors") or []) if x}
    values["risk_factor_overlap"] = _overlap_ratio(subject_risks, candidate_risks) if subject_risks and candidate_risks else None
    # Config may remove non-applicable dimensions by zero weight.
    applicable = {dim: value for dim, value in values.items() if effective_weights.get(dim, 0.0) > 0}
    total_weight = sum(effective_weights.get(dim, 0.0) for dim in applicable)
    observed = {dim: value for dim, value in applicable.items() if value is not None}
    observed_weight = sum(effective_weights.get(dim, 0.0) for dim in observed)
    observed_weighted_average = sum(effective_weights.get(dim, 0.0) * float(value) for dim, value in observed.items()) / observed_weight if observed_weight > 0 else 0.0
    coverage = observed_weight / total_weight if total_weight > 0 else 0.0
    # Missing dimensions are never treated as matches: they do not enter the numerator and lower
    # coverage, which both discounts the score and caps confidence.
    score = observed_weighted_average * (0.60 + 0.40 * coverage) if total_weight > 0 else 0.0
    missing = sorted(dim for dim, value in applicable.items() if value is None)
    material_differences = [
        {"dimension": dim, "subject_value": subject.get(dim), "candidate_value": candidate.get(dim), "similarity": round(float(value), 4)}
        for dim, value in observed.items()
        if float(value) < 0.35 and effective_weights.get(dim, 0.0) >= 0.6
    ]
    similar_dimensions = [dim for dim, value in observed.items() if float(value) >= 0.65]
    evidence_quality = "verified" if candidate.get("business_status") == "verified" or candidate.get("business_verified") else "provisional"
    confidence = (
        "high"
        if coverage >= 0.70 and evidence_quality == "verified" and candidate.get("identity_status") == "verified"
        else "medium"
        if coverage >= 0.45 and evidence_quality in {"verified", "provisional"}
        else "low"
    )
    comparable_observed = len(observed)
    return {
        "method": "business_model_aware_weighted_similarity_v1",
        "score": round(score, 6),
        "coverage": round(coverage, 6),
        "confidence": confidence,
        "evidence_quality": evidence_quality,
        "comparable_dimensions_observed": comparable_observed,
        "dimensions": {dim: (round(float(value), 6) if isinstance(value, (int, float)) else value) for dim, value in values.items()},
        "specific_product_categories": {"subject": sorted(subject_categories), "candidate": sorted(candidate_categories)},
        "price_segments": {"subject": sorted(subject_tiers), "candidate": sorted(candidate_tiers)},
        "weights": {dim: effective_weights.get(dim, 0.0) for dim in values},
        "observed_dimensions": sorted(observed),
        "missing_dimensions": missing,
        "missing_weight_share": round(1.0 - coverage, 6),
        "similarities": sorted(similar_dimensions),
        "material_differences": material_differences,
        "missing_evidence_penalised": True,
        "valuation_multiples_used": False,
        "description_token_overlap": raw_description_overlap,
        "industry_match": provided_similarity.get("industry_match"),
        "sector_match": provided_similarity.get("sector_match"),
        "sic_exact": provided_similarity.get("sic_exact"),
        "size_similarity": provided_similarity.get("size_similarity"),
        "circular_valuation_selection_prohibited": True,
    }


def _record_basket_decision(accepted: list, rejected: dict, reasons: dict, baskets: dict, row: dict, name: str, condition: bool, reason: str) -> None:
    """Record one independent basket decision for a candidate."""
    if condition:
        accepted.append(name)
        baskets[name].append(row)
        reasons[name] = {"accepted": True, "reason": reason}
    else:
        rejected[name] = reason
        reasons[name] = {"accepted": False, "reason": reason}


def _basis(text: str, fallback: str = "insufficient_evidence") -> str:
    return text or fallback


def classify_peer_baskets_full(  # pylint: disable=too-many-statements
    subject: dict, candidates: list[dict], *, config: dict | None = None
) -> dict:
    """Assign independent eligibility per seven analytical purposes with reasons for accept/reject."""
    config = config or {}
    baskets = {name: [] for name in BASKET_NAMES.values()}
    rationales = {}
    for candidate in candidates:
        row = verify_peer_business(resolve_peer_identity(candidate))
        similarity = (
            row.get("similarity")
            if isinstance(row.get("similarity"), dict) and row.get("similarity", {}).get("method") == "business_model_aware_weighted_similarity_v1"
            else assess_peer_similarity(subject, row, config=config)
        )
        row["similarity"] = similarity
        identity_verified = row.get("identity_status") == "verified"
        business_verified = row.get("business_status") == "verified"
        provisional_business = row.get("business_status") == "provisional"
        score = float(similarity.get("score") or 0.0)
        coverage = float(similarity.get("coverage") or 0.0)
        observed = int(similarity.get("comparable_dimensions_observed") or 0)
        dims = similarity.get("dimensions") or {}
        financial_ready = bool(row.get("financial_package") or row.get("financial_statements_available") or row.get("metrics_available") or row.get("revenue_m") is not None)
        price_ready = bool(row.get("price_ready") or row.get("market_cap") is not None or row.get("market_price") is not None or row.get("enterprise_value_m") is not None)
        beta_ready = bool(row.get("beta") is not None or row.get("beta_ready"))
        operating_ready = bool(row.get("operating_metrics_available") or row.get("revenue_m") is not None or row.get("operating_margin") is not None or financial_ready)
        accounting_status = str(row.get("accounting_comparability") or row.get("comparability_status") or ("directly_comparable" if row.get("accounting_compatible") else "insufficient_evidence"))
        period_compatible = row.get("period_compatible") is not False
        industry = str(row.get("industry") or row.get("sector") or "").lower()
        is_bank_or_insurer = any(token in " ".join([str(a).lower() for a in subject.get("archetypes") or []]) + " " + industry for token in ("bank", "insurer", "insurance", "capital markets"))
        accepted, rejected = [], {}
        reasons = {}
        thresholds = {name: {**SIMILARITY_THRESHOLDS[name], **((config.get("thresholds") or {}).get(name, {}) if isinstance(config.get("thresholds"), dict) else {})} for name in BASKET_NAMES.values()}

        core_overlap = max(
            float(dims.get("product_overlap") or 0.0),
            float(dims.get("revenue_model_similarity") or 0.0),
            float(dims.get("industry_value_chain_support") or 0.0),
            float(dims.get("brand_pricing_power") or 0.0),
            float(dims.get("specific_product_overlap") or 0.0),
        )
        specific_product = float(dims.get("specific_product_overlap") or 0.0)
        price_overlap = dims.get("price_segment_overlap")
        explicit_direct = bool(row.get("direct_competitor_evidence") or row.get("direct_product_overlap") is True)
        subject_price_segments = (similarity.get("price_segments") or {}).get("subject") or []
        price_ok = row.get("price_segment_matches_subject") is True or ((bool(subject_price_segments) and price_overlap is not None and price_overlap >= 0.5) or not subject_price_segments)
        direct_ok = identity_verified and business_verified and (explicit_direct or (specific_product >= 0.06 and price_ok)) and score >= thresholds["direct_competitors"]["score"]
        _record_basket_decision(
            accepted,
            rejected,
            reasons,
            baskets,
            row,
            "direct_competitors",
            direct_ok,
            "verified direct product/customer/price-segment overlap from independent business evidence"
            if direct_ok
            else (
                "requires verified issuer + independently verified business + affirmative specific product AND relevant "
                "price-segment/customer overlap; generic brand, manufacturing or broad consumer exposure is insufficient"
            ),
        )
        econ_ok = (
            identity_verified
            and business_verified
            and core_overlap >= 0.30
            and coverage >= thresholds["economic_comparables"]["coverage"]
            and score >= thresholds["economic_comparables"]["score"]
            and observed >= 3
        )
        _record_basket_decision(
            accepted,
            rejected,
            reasons,
            baskets,
            row,
            "economic_comparables",
            econ_ok,
            f"economic similarity score={score:.3f}, coverage={coverage:.2f}, observed={observed}"
            if econ_ok
            else f"insufficient comparable economic dimensions/evidence (score={score:.3f}, coverage={coverage:.2f}, observed={observed})",
        )
        segment_match = bool(row.get("segment_matches_subject") or (dims.get("segment_composition") or 0.0) >= 0.5 or row.get("segment_peer_evidence"))
        _record_basket_decision(
            accepted,
            rejected,
            reasons,
            baskets,
            row,
            "segment_peers",
            identity_verified and segment_match and (business_verified or provisional_business or row.get("segment_matches_subject")),
            "explicit segment-level match to a subject business"
            if identity_verified and segment_match
            else "requires verified issuer and explicit matching segment; consolidated similarity alone is insufficient",
        )
        valuation_ok = (
            identity_verified
            and business_verified
            and financial_ready
            and price_ready
            and period_compatible
            and accounting_status != "incompatible"
            and coverage >= thresholds["relative_valuation_comparables"]["coverage"]
            and score >= thresholds["relative_valuation_comparables"]["score"]
        )
        valuation_reason = (
            "verified economic/accounting/period-compatible peer with market and financial data"
            if valuation_ok
            else (
                "requires verified identity/business, acceptable similarity/accounting/period compatibility, "
                "financial statements and independent market price; valuation multiples not used for selection"
            )
        )
        _record_basket_decision(accepted, rejected, reasons, baskets, row, "relative_valuation_comparables", valuation_ok, valuation_reason)
        beta_ok = (
            identity_verified
            and not (row.get("business_status") == "unverified_candidate" and not row.get("financial_package"))
            and (beta_ready or financial_ready)
            and score >= thresholds["cost_of_capital_peers"]["score"]
        )
        _record_basket_decision(
            accepted,
            rejected,
            reasons,
            baskets,
            row,
            "cost_of_capital_peers",
            beta_ok,
            "business-risk / co-movement candidate for beta only"
            if beta_ok
            else "requires verified issuer and business-risk/market data; unsuitable or unverified candidates excluded from beta peers",
        )
        op_ok = (
            identity_verified
            and (business_verified or provisional_business)
            and operating_ready
            and score >= thresholds["operating_benchmark_peers"]["score"]
            and coverage >= thresholds["operating_benchmark_peers"]["coverage"]
        )
        _record_basket_decision(
            accepted,
            rejected,
            reasons,
            baskets,
            row,
            "operating_benchmark_peers",
            op_ok,
            "operating metrics/comparison available without requiring market prices"
            if op_ok
            else "requires verified issuer, business evidence and comparable operating metrics (market price not required)",
        )
        adjacent_ok = (
            identity_verified
            and (business_verified or provisional_business)
            and (row.get("adjacent_or_substitute") is True or float(dims.get("customer_overlap") or 0.0) >= 0.5 or "substitute" in str(row.get("description") or "").lower())
            and score >= thresholds["adjacent_substitute_businesses"]["score"]
        )
        _record_basket_decision(
            accepted,
            rejected,
            reasons,
            baskets,
            row,
            "adjacent_substitute_businesses",
            adjacent_ok,
            "customer-budget/substitute overlap from verified business evidence" if adjacent_ok else "requires verified issuer and explicit customer/end-market/substitute overlap evidence",
        )
        row["baskets"] = sorted(accepted)
        row["rejected_baskets"] = rejected
        row["basket_reasons"] = reasons
        row["bank_or_insurer_industrial_leverage_warning"] = bool(is_bank_or_insurer)
        row["accounting_comparability"] = accounting_status
        rationales[row.get("canonical_issuer_key") or row.get("ticker") or row.get("legal_name") or "unknown"] = {
            "identity": {k: row.get(k) for k in ("ticker", "legal_name", "cik", "domicile", "exchange", "listing", "identity_status", "identity_verification_sources")},
            "business_status": row.get("business_status"),
            "business_verification_reason": row.get("business_verification_reason"),
            "discovery_sources": row.get("discovery_sources"),
            "discovery_evidence_ids": row.get("discovery_evidence_ids"),
            "similarity": similarity,
            "accepted_baskets": sorted(accepted),
            "rejected_baskets": rejected,
            "reasons": reasons,
            "confidence": similarity.get("confidence"),
            "missing_information_worth_acquiring": [
                *(("business_description_or_segment_evidence") if not business_verified else ()),
                *(("financial_statements") if not financial_ready else ()),
                *(("market_price_for_valuation") if not price_ready else ()),
                *(("beta_or_market_returns") if not beta_ready else ()),
            ],
        }
    return {
        "available": bool(candidates),
        "baskets": baskets,
        "legacy_basket_aliases": {LEGACY_BASKET_ALIASES[name]: value for name, value in baskets.items() if name in LEGACY_BASKET_ALIASES},
        "basket_counts": {name: len(rows) for name, rows in baskets.items()},
        "candidate_rationales": rationales,
        "excluded_candidates": [key for key, item in rationales.items() if not item["accepted_baskets"]],
        "subject_archetypes": subject.get("archetypes"),
        "selection_uses_valuation_multiples": False,
        "selection_policy": "independent eligibility per basket; missing evidence does not raise similarity; valuation peer selection does not use observed valuation multiples",
    }


def discover_peer_candidates(
    document: dict,
    *,
    economic_profile: dict | None = None,
    existing_peers: dict | None = None,
    ai_client=None,
    provider_candidates: list[dict] | None = None,
    ai_snapshot: dict | None = None,
    max_candidates: int = 30,
) -> dict:
    """Multi-source candidate discovery; all non-filing/AI suggestions remain hypotheses until verification."""
    document = document or {}
    profile = economic_profile or build_economic_profile(document)
    subject_ticker = str(document.get("ticker") or (document.get("identity") or {}).get("ticker") or "").upper()
    raw_candidates: list[dict] = []
    if isinstance(existing_peers, dict):
        rows = existing_peers.get("peer_metrics") or existing_peers.get("candidates") or {}
        if isinstance(rows, dict):
            for ticker, row in rows.items():
                if isinstance(row, dict) and str(ticker).upper() != subject_ticker:
                    raw_candidates.append(
                        {
                            **row,
                            "ticker": row.get("ticker") or ticker,
                            "discovery_source": "existing_peer_evidence",
                            "discovery_evidence_ids": row.get("evidence_ids") or [],
                            "identity_verified": bool(row.get("cik") or row.get("identity_verified")),
                            "description": row.get("description") or (row.get("profile") or {}).get("description"),
                        }
                    )
        elif isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict) and str(row.get("ticker") or "").upper() != subject_ticker:
                    raw_candidates.append({**row, "discovery_source": row.get("discovery_source") or "existing_peer_evidence"})
    for row in existing_peers.get("candidates", []) if isinstance(existing_peers, dict) else []:
        if isinstance(row, dict):
            raw_candidates.append({**row, "discovery_source": row.get("discovery_source") or "existing_peer_evidence"})
    raw_candidates.extend(extract_competitor_candidates_from_evidence(document))
    for row in provider_candidates or []:
        if isinstance(row, dict):
            raw_candidates.append({**row, "discovery_source": row.get("discovery_source") or "provider_search_or_industry_classification"})
    ai_result = {"used": False, "reason": "not_requested", "candidates": [], "calls": 0, "cost_eur": 0.0}
    if ai_snapshot is not None:
        proposals = ai_snapshot.get("proposals") if isinstance(ai_snapshot, dict) and "proposals" in ai_snapshot else ai_snapshot
        ai_result = {"used": True, "reason": "replayed_recorded_snapshot", "candidates": copy.deepcopy(proposals.get("candidates") if isinstance(proposals, dict) else []), "calls": 0, "cost_eur": 0.0}
    elif ai_client is not None:
        ai_result = propose_peer_candidates_ai(
            ai_client, company_id=subject_ticker.lower() or "unknown", economic_profile=profile, evidence=document.get("evidence") or [], max_candidates=max_candidates
        )
    for row in ai_result.get("candidates") or []:
        raw_candidates.append(
            {
                **row,
                "discovery_source": "ai_proposed_candidate_hypothesis",
                "identity_status": "unverified_candidate",
                "business_status": "unverified_candidate",
                "hypothesis_only": True,
                "requires_independent_verification": True,
            }
        )
    merged = merge_candidates(raw_candidates)
    # Remove subject itself and canonical duplicates.
    subject_key = canonical_issuer_key(resolve_peer_identity({"ticker": subject_ticker, "cik": (document.get("identity") or {}).get("cik"), "name": (document.get("identity") or {}).get("name")}))
    candidates = []
    for row in merged:
        verified = verify_peer_business(row)
        if verified.get("canonical_issuer_key") == subject_key or str(verified.get("ticker") or "").upper() == subject_ticker:
            continue
        verified["discovery_sources"] = sorted(set(verified.get("discovery_sources") or []) | {verified.get("discovery_source")} - {None})
        candidates.append(verified)
    return {
        "available": bool(candidates),
        "candidate_count": len(candidates),
        "raw_candidate_count": len(raw_candidates),
        "candidates": candidates[:max_candidates],
        "identity_verified_count": sum(1 for row in candidates if row.get("identity_status") == "verified"),
        "business_verified_count": sum(1 for row in candidates if row.get("business_status") == "verified"),
        "provisional_or_unverified_count": sum(1 for row in candidates if row.get("business_status") != "verified"),
        "deduplicated_canonical_issuers": len({row["canonical_issuer_key"] for row in candidates}),
        "sources_used": sorted({source for row in candidates for source in (row.get("discovery_sources") or [])}),
        "ai_assistance": {k: v for k, v in ai_result.items() if k != "candidates"},
        "privacy": "public company identities/evidence only; no private portfolio data",
        "policy": "AI/filing/provider suggestions remain unverified hypotheses until independent identity and business-model verification; exchange never determines issuer domicile",
    }
