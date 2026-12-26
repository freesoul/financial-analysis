"""Canonical economic business profile used by peer discovery and comparative analysis.

This module extends the existing company classification/profile instead of introducing a
second classification system. Deterministic extraction records explicit facts/calculations
with provenance; optional AI proposals are validated and stored as classifications or
hypotheses, never as disclosed facts or numeric values.
"""

from __future__ import annotations

import copy
import json
import re

# Industry templates are generic analytical guidance, not ticker mappings.
ARCHETYPE_TEMPLATES = {
    "software": {
        "dimensions": ["recurring_revenue", "gross_margin", "operating_margin", "revenue_growth", "sbc_intensity", "rule_of_40", "reinvestment"],
        "valuation_metrics": ["ev_ebit", "ev_ebitda", "ev_revenue", "price_free_cash_flow", "free_cash_flow_yield"],
        "operating_metrics": ["arr_growth", "rpo_growth", "subscription_growth", "rule_of_40", "sbc_pct_revenue", "customer_retention"],
    },
    "streaming": {
        "dimensions": ["recurring_revenue", "content_investment", "advertising_exposure", "geographic_exposure", "revenue_growth", "operating_margin"],
        "valuation_metrics": ["ev_ebit", "ev_ebitda", "ev_revenue", "price_free_cash_flow"],
        "operating_metrics": ["monetization_arpu", "content_cash_conversion", "advertising_revenue_share", "regional_growth", "operating_margin"],
    },
    "semiconductor_equipment": {
        "dimensions": ["gross_margin", "capex_intensity", "r_and_d_intensity", "installed_base_recurring", "cyclicality", "customer_concentration"],
        "valuation_metrics": ["ev_ebit", "ev_ebitda", "ev_revenue", "price_free_cash_flow", "free_cash_flow_yield"],
        "operating_metrics": ["gross_margin", "capacity_utilization", "capex_pct_revenue", "r_and_d_pct_revenue", "inventory_days", "backlog", "service_mix"],
    },
    "semiconductor_foundry": {
        "dimensions": ["gross_margin", "capex_intensity", "r_and_d_intensity", "advanced_node_mix", "geographic_exposure", "cyclicality"],
        "valuation_metrics": ["ev_ebit", "ev_ebitda", "ev_revenue", "price_free_cash_flow"],
        "operating_metrics": ["gross_margin", "capacity_utilization", "capex_pct_revenue", "r_and_d_pct_revenue", "inventory", "node_mix"],
    },
    "airline": {
        "dimensions": ["capacity", "load_factor", "pricing_yield", "fuel_intensity", "fleet_capital_intensity", "leverage", "cyclicality"],
        "valuation_metrics": ["ev_ebit", "ev_ebitda", "ev_revenue", "price_free_cash_flow"],
        "operating_metrics": ["rasm", "casm", "passenger_yield", "load_factor", "fuel_intensity", "net_debt_to_ebitda"],
    },
    "integrated_energy": {
        "dimensions": ["commodity_exposure", "production", "capital_intensity", "reserve_life", "cyclicality", "geographic_exposure"],
        "valuation_metrics": ["ev_ebit", "ev_ebitda", "ev_revenue", "price_free_cash_flow", "free_cash_flow_yield"],
        "operating_metrics": ["production_growth", "realized_price", "unit_operating_cost", "reserve_replacement", "capex_pct_revenue"],
    },
    "bank": {
        "dimensions": ["net_interest_margin", "credit_cost", "capital_adequacy", "loan_growth", "efficiency", "regulatory_environment", "leverage"],
        "valuation_metrics": ["price_earnings", "price_tangible_book"],
        "operating_metrics": ["net_interest_margin", "cet1", "loan_growth", "cost_of_risk", "efficiency_ratio", "return_on_tangible_equity"],
    },
    "reit": {
        "dimensions": ["occupancy", "same_store_noi", "rent_escalators", "asset_capital_intensity", "leverage", "debt_maturity", "interest_coverage"],
        "valuation_metrics": ["price_affo", "price_ffo", "dividend_yield"],
        "operating_metrics": ["ffo_per_share", "affo_per_share", "occupancy", "same_store_noi", "net_debt_to_ebitda", "debt_maturity", "dividend_coverage"],
    },
    "luxury": {
        "dimensions": ["brand_pricing_power", "scarcity", "gross_margin", "inventory_turnover", "distribution", "geographic_exposure", "capital_intensity"],
        "valuation_metrics": ["ev_ebit", "ev_ebitda", "price_earnings", "price_free_cash_flow"],
        "operating_metrics": ["organic_growth", "pricing_power", "gross_margin", "inventory_turnover", "brand_concentration", "distribution_mix"],
    },
    "diversified": {
        "dimensions": ["segment_composition", "revenue_model", "geographic_exposure", "capital_intensity", "cyclicality"],
        "valuation_metrics": ["ev_ebit", "ev_ebitda", "price_earnings", "price_free_cash_flow"],
        "operating_metrics": ["organic_growth", "segment_margin", "capital_intensity", "geographic_mix"],
    },
}

_ARCHETYPE_KEYWORDS = {
    "luxury": ("luxury goods", "luxury", "haute couture", "prestige", "exclusive products", "heritage brand"),
    "streaming": ("streaming", "subscription video", "streaming entertainment", "streaming service", "stream this content", "stream content"),
    "software": ("software", "saas", "cloud software", "enterprise software", "subscription software", "software licenses"),
    "semiconductor_foundry": ("semiconductor foundry", "foundry", "wafer fabrication", "pure-play foundry", "advanced node"),
    "semiconductor_equipment": ("semiconductor equipment", "lithography", "wafer inspection", "wafer etch", "wafer deposition", "installed base management", "semiconductor manufacturing equipment"),
    "airline": ("airline", "airlines", "scheduled air transportation", "passenger airline", "network carrier"),
    "integrated_energy": ("integrated energy", "oil and gas", "crude oil", "natural gas", "petroleum", "refining", "upstream", "downstream"),
    "bank": ("bank", "banking", "bank holding", "financial holding", "net interest margin", "cet1", "capital adequacy"),
    "reit": ("real estate investment trust", "reit", "ffo", "affo", "same-store noi", "property trust"),
    "diversified": ("diversified", "conglomerate", "multiple segments", "portfolio of businesses"),
}

_CHARACTERISTIC_PATTERNS = {
    "recurring_revenue": ("subscription", "recurring", "renewal", "installed base", "rent", "long-term contract", "annuity"),
    "advertising_exposure": ("advertising", "ad-supported", "advertising revenue"),
    "commodity_exposure": ("commodity", "crude", "oil price", "natural gas", "fuel", "commodity prices"),
    "cyclicality": ("cyclical", "economic cycle", "semiconductor cycle", "seasonal", "macroeconomic"),
    "brand_pricing_power": ("brand", "pricing power", "premium pricing", "scarcity", "waiting list", "pricing discipline"),
    "regulatory_environment": ("regulated", "regulation", "regulatory", "compliance", "bank capital", "emissions"),
    "customer_concentration": ("customer concentration", "largest customer", "significant customer", "top customer"),
    "geographic_exposure": ("international", "geographic", "north america", "europe", "asia", "china", "rest of world"),
    "technological_dependencies": ("technology", "artificial intelligence", "ai", "cloud", "proprietary", "research and development"),
    "capital_intensity": ("capital intensive", "manufacturing", "fabrication", "fleet", "property", "equipment", "capex"),
    "content_investment": ("content", "film", "series", "production", "licensing"),
    "consumer_sensitivity": ("consumer", "discretionary", "luxury", "retail"),
}


def _text_of(document: dict) -> str:
    parts = []
    for record in document.get("evidence") or []:
        if isinstance(record, dict) and record.get("text"):
            parts.append(str(record.get("text")))
    research = document.get("research") or {}
    for key in ("business_model", "business_summary", "overview"):
        value = research.get(key) if isinstance(research, dict) else None
        if isinstance(value, str):
            parts.append(value)
        elif isinstance(value, dict):
            parts.append(" ".join(str(v) for v in value.values() if isinstance(v, str)))
    profile = document.get("profile") or {}
    for key in ("description", "business_model", "overview"):
        if isinstance(profile.get(key), str):
            parts.append(profile[key])
    market = document.get("market") or {}
    if isinstance(market.get("description"), str):
        parts.append(market["description"])
    return " ".join(parts)[:20000]


def _evidence_hits(document: dict, tokens: tuple[str, ...]) -> tuple[list[str], list[str]]:
    ids, excerpts = [], []
    for record in document.get("evidence") or []:
        if not isinstance(record, dict):
            continue
        text = str(record.get("text") or "")
        if any(token in text.lower() for token in tokens):
            eid = str(record.get("evidence_id") or "")
            if eid and eid not in ids:
                ids.append(eid)
            if len(excerpts) < 3:
                excerpt = text[:220]
                if excerpt not in excerpts:
                    excerpts.append(excerpt)
    return ids, excerpts


def _matches_keywords(text: str, keywords: tuple[str, ...]) -> bool:
    lowered = str(text or "").lower()
    return any(re.search(r"(?<![a-z0-9])" + re.escape(keyword.lower()) + r"(?![a-z0-9])", lowered) for keyword in keywords)


def _archetypes(document: dict, text: str) -> list[str]:  # pylint: disable=too-many-branches
    profile = document.get("profile") or {}
    explicit = []
    explicit_texts = []
    for value in (
        profile.get("archetype"),
        profile.get("canonical_archetype"),
        (profile.get("classification") or {}).get("archetype") if isinstance(profile.get("classification"), dict) else profile.get("classification"),
        ((document.get("classification") or {}) if isinstance(document.get("classification"), dict) else {}).get("archetype"),
    ):
        if isinstance(value, str) and value.strip():
            explicit_texts.append(value.strip())
            normalized = value.strip().lower().replace("-", "_").replace(" ", "_")
            for name in ARCHETYPE_TEMPLATES:
                if (name in normalized or normalized in name) and name not in explicit:
                    explicit.append(name)
            for name, keywords in _ARCHETYPE_KEYWORDS.items():
                if _matches_keywords(value, keywords) and name not in explicit:
                    explicit.append(name)
    segment_labels = []
    for segment in profile.get("segments") or (profile.get("classification") or {}).get("segment_classifications") or []:
        if isinstance(segment, dict):
            segment_labels.append(str(segment.get("name") or segment.get("segment") or segment.get("archetype") or ""))
        else:
            segment_labels.append(str(segment))
    # Restrict inferred text to company descriptions and explicit segment labels; large filing text can
    # mention unrelated industries in risk factors and must not create spurious archetypes.
    market_description = str((document.get("market") or {}).get("description") or "")
    profile_description = str(profile.get("description") or "")
    descriptor_text = " ".join([market_description, profile_description, " ".join(segment_labels)])
    inferred = []
    if not explicit or all(value.lower() in {"operating company", "operating_company", "company", "diversified"} for value in explicit_texts):
        for name, keywords in _ARCHETYPE_KEYWORDS.items():
            if _matches_keywords(descriptor_text or text[:3000], keywords):
                inferred.append(name)
    else:
        # Retain explicit primary archetypes; add a second segment archetype only when segments name it.
        for name, keywords in _ARCHETYPE_KEYWORDS.items():
            if _matches_keywords(" ".join(segment_labels), keywords) and name not in explicit:
                inferred.append(name)
    # Deterministic archetype inference from canonical financial statement fields when
    # classification/descriptions are absent (e.g. acquisition-only international documents).
    actual_keys = set()
    for source in ((profile.get("actuals") or {}), (((document.get("financial_package") or {}).get("company_inputs") or {}).get("actuals") or {})):
        if isinstance(source, dict):
            actual_keys.update(str(key).lower() for key in source)
    if not explicit and not inferred:
        if any(key in actual_keys for key in ("customer_deposits", "loans_and_advances_to_customers", "net_interest_margin", "cet1", "deposits")):
            inferred.append("bank")
        elif any(key in actual_keys for key in ("ffo", "affo", "same_store_noi", "occupancy")):
            inferred.append("reit")
        elif any(key in actual_keys for key in ("available_seat_miles", "load_factor", "passenger_yield", "rasm", "casm")):
            inferred.append("airline")
        elif any(key in actual_keys for key in ("arr", "rpo", "subscription_revenue")):
            inferred.append("software")
        elif any(key in actual_keys for key in ("production", "proved_reserves", "refining_throughput")):
            inferred.append("integrated_energy")
    combined = []
    for name in [*explicit, *inferred]:
        if name not in combined:
            combined.append(name)
    if len([name for name in combined if name != "diversified"]) > 2 and "diversified" not in combined:
        combined.append("diversified")
    return combined or ["diversified"]


def _segment_profiles(document: dict, archetypes: list[str]) -> list[dict]:
    profile = document.get("profile") or {}
    segments = profile.get("segments") or (profile.get("classification") or {}).get("segment_classifications") or []
    if not segments and profile.get("segment_financials"):
        segments = profile.get("segment_financials")
    out = []
    for item in segments or []:
        if isinstance(item, str):
            row = {"name": item}
        elif isinstance(item, dict):
            row = dict(item)
        else:
            continue
        name = str(row.get("name") or row.get("segment") or row.get("label") or "").strip()
        if not name:
            continue
        lowered = name.lower()
        segment_archetype = next((name_key for name_key, keys in _ARCHETYPE_KEYWORDS.items() if any(k in lowered for k in keys)), None)
        if segment_archetype is None:
            for archetype in archetypes:
                if archetype in lowered:
                    segment_archetype = archetype
                    break
        out.append(
            {
                "name": name,
                "archetype": segment_archetype or (archetypes[0] if archetypes else "diversified"),
                "revenue_share": row.get("revenue_share"),
                "operating_margin": row.get("operating_margin"),
                "source": "existing_profile_segment_classification",
                "provenance": "reported_or_classified_in_existing_profile",
            }
        )
    if not out:
        out.append(
            {
                "name": profile.get("company_name") or document.get("ticker") or "Consolidated company",
                "archetype": archetypes[0] if archetypes else "diversified",
                "revenue_share": 1.0,
                "source": "consolidated_profile_fallback",
                "provenance": "deterministic_fallback",
            }
        )
    return out


def _characteristic(document: dict, token_map: dict, text: str) -> dict:
    ids, excerpts = _evidence_hits(document, token_map["tokens"])
    if ids:
        return {
            "value": list(token_map["labels"]) if token_map.get("labels") else [token_map["label"]],
            "provenance": "disclosed_fact_or_evidence_excerpt",
            "evidence_ids": ids,
            "excerpts": excerpts,
        }
    if token_map["label"] in text.lower():
        return {"value": [token_map["label"]], "provenance": "profile_description_signal", "evidence_ids": []}
    return {"value": None, "provenance": "unknown", "evidence_ids": []}


def propose_economic_profile_ai(ai_client, *, company_id: str, document: dict, evidence: list[dict] | None = None, stage: str = "economic_profile") -> dict:
    """Ask AI for economic classifications; always return unverified hypotheses for validation."""
    if ai_client is None:
        return {"used": False, "reason": "ai_client_not_available", "proposals": [], "calls": 0, "cost_eur": 0.0}
    excerpts = [{"evidence_id": r.get("evidence_id"), "kind": r.get("kind"), "text": str(r.get("text") or "")[:900]} for r in (evidence or document.get("evidence") or []) if isinstance(r, dict)][:18]
    profile = {k: v for k, v in (document.get("profile") or {}).items() if k in {"company_name", "archetype", "description", "business_model", "segments"}}
    system = (
        "You are a skeptical equity-research business-model analyst. Classify the company's economic profile. "
        "Use only supplied public evidence. Do not invent facts, evidence_ids or financial numbers. "
        "Return JSON with keys archetypes (list), segments (list), characteristics (object), hypotheses (list), missing_information (list). "
        "Every proposed characteristic must include provenance='ai_classification' or 'hypothesis' and any evidence_ids it relies on."
    )
    user = json.dumps({"company_id": company_id, "profile": profile, "evidence": excerpts}, ensure_ascii=False)
    call = {
        "role": f"peer_economic_profile:{company_id}",
        "system": system,
        "user": user,
        "max_output_tokens": 1200,
        "stage": stage,
        "ticker": company_id,
        "prompt_version": "peer_economic_profile_v1",
    }
    try:
        payload = ai_client.chat_json(**call)
        valid_ids = {str(r.get("evidence_id")) for r in (evidence or document.get("evidence") or []) if isinstance(r, dict) and r.get("evidence_id")}
        if not isinstance(payload, dict):
            raise ValueError("AI profile payload is not an object")
        for key in ("archetypes", "segments", "characteristics", "hypotheses", "missing_information"):
            if key in payload and not isinstance(payload[key], (list, dict)):
                raise ValueError(f"AI profile field {key} has invalid type")
        unknown = []
        for item in payload.get("characteristics", {}).values() if isinstance(payload.get("characteristics"), dict) else []:
            if isinstance(item, dict):
                for eid in item.get("evidence_ids") or []:
                    if str(eid) not in valid_ids:
                        unknown.append(str(eid))
        if unknown:
            raise ValueError(f"AI profile cited unknown evidence_ids: {sorted(set(unknown))}")
        return {
            "used": True,
            "reason": None,
            "proposals": payload,
            "calls": 1,
            "cost_eur": float((ai_client.usage_summary() or {}).get("estimated_cost_eur") or 0.0),
            "provenance_policy": "all AI classifications are hypotheses/classifications, never disclosed facts or numeric values",
        }
    except Exception as exc:  # pylint: disable=broad-except
        return {"used": False, "reason": f"{type(exc).__name__}: {exc}", "proposals": [], "calls": 1, "cost_eur": float((ai_client.usage_summary() or {}).get("estimated_cost_eur") or 0.0)}


def build_economic_profile(document: dict, *, ai_client=None, include_ai: bool = False, economic_profile_ai_snapshot: dict | None = None) -> dict:
    """Build a reusable, multi-archetype canonical economic profile."""
    document = document or {}
    text = _text_of(document)
    profile = document.get("profile") or {}
    archetypes = _archetypes(document, text)
    segments = _segment_profiles(document, archetypes)
    characteristics = {}
    for name, tokens in _CHARACTERISTIC_PATTERNS.items():
        characteristics[name] = _characteristic(document, {"tokens": tokens, "label": name, "labels": [name]}, text)
    # Deterministic calculations from existing financial profile/actuals.
    actuals = {}
    for container in (profile.get("actuals"), (document.get("financial_package") or {}).get("company_inputs", {}).get("actuals")):
        if isinstance(container, dict):
            for key, value in container.items():
                if isinstance(value, (int, float)) and key not in actuals:
                    actuals[key] = float(value)
    deterministic = {}
    if actuals.get("revenue"):
        rev = actuals["revenue"]
        deterministic["capex_pct_revenue"] = actuals.get("capex", 0.0) / rev if "capex" in actuals else None
        deterministic["sbc_pct_revenue"] = actuals.get("stock_based_compensation", 0.0) / rev if "stock_based_compensation" in actuals else None
        deterministic["operating_margin"] = actuals.get("operating_income", 0.0) / rev if "operating_income" in actuals else None
        deterministic["r_and_d_pct_revenue"] = actuals.get("research_and_development", 0.0) / rev if "research_and_development" in actuals else None
    for key in list(deterministic):
        if deterministic[key] is None:
            deterministic.pop(key)
    ai_result = {"used": False, "reason": "not_requested", "proposals": [], "calls": 0, "cost_eur": 0.0}
    if include_ai:
        if economic_profile_ai_snapshot is not None:
            ai_result = {"used": True, "reason": "replayed_recorded_snapshot", "proposals": copy.deepcopy(economic_profile_ai_snapshot), "calls": 0, "cost_eur": 0.0}
        else:
            ai_result = propose_economic_profile_ai(ai_client, company_id=str(document.get("ticker") or profile.get("ticker") or "unknown").lower(), document=document)
    ai_text_notes = []
    if ai_result.get("used") and isinstance(ai_result.get("proposals"), dict):
        proposals = ai_result["proposals"]
        for name, item in (proposals.get("characteristics") or {}).items() if isinstance(proposals.get("characteristics"), dict) else []:
            if name in characteristics and characteristics[name].get("provenance") == "unknown" and isinstance(item, (str, list, dict)):
                value = item.get("value") if isinstance(item, dict) else item
                characteristics[name] = {
                    "value": value,
                    "provenance": "ai_classification_hypothesis",
                    "evidence_ids": item.get("evidence_ids") if isinstance(item, dict) else [],
                    "requires_verification": True,
                }
                ai_text_notes.append(name)
        if isinstance(proposals.get("segments"), list) and proposals["segments"]:
            for seg in proposals["segments"]:
                if isinstance(seg, dict) and seg.get("name") and not any(s.get("name") == seg["name"] for s in segments):
                    segments.append({**seg, "provenance": "ai_classified_hypothesis", "requires_verification": True})
    missing = sorted(name for name, item in characteristics.items() if item.get("value") in (None, []))
    template_names = []
    for archetype in archetypes:
        for metric in (ARCHETYPE_TEMPLATES.get(archetype) or {}).get("dimensions", []):
            if metric not in template_names:
                template_names.append(metric)
    suggested_new_metrics = sorted(
        {
            "organic_growth",
            "customer_retention",
            "pricing_power",
        }
        - {m for archetype in archetypes for m in (ARCHETYPE_TEMPLATES.get(archetype) or {}).get("operating_metrics", [])}
    )
    return {
        "schema": "economic_profile_v1",
        "company_id": str(document.get("ticker") or profile.get("ticker") or "").lower() or None,
        "company_name": profile.get("company_name") or document.get("company_name"),
        "available": bool(archetypes),
        "archetypes": archetypes,
        "primary_archetype": archetypes[0],
        "segments": segments,
        "characteristics": characteristics,
        "deterministic_metrics": deterministic,
        "dimensions": {
            "configured": template_names,
            "observed": sorted(name for name, item in characteristics.items() if item.get("provenance") != "unknown" and item.get("value") not in (None, [])),
            "missing": missing,
        },
        "archetype_templates": {archetype: ARCHETYPE_TEMPLATES.get(archetype, ARCHETYPE_TEMPLATES["diversified"]) for archetype in archetypes},
        "suggested_additional_metrics": suggested_new_metrics,
        "provenance_summary": {
            "facts_or_evidence": sum(1 for item in characteristics.values() if item.get("provenance") == "disclosed_fact_or_evidence_excerpt"),
            "existing_profile_signals": sum(1 for item in characteristics.values() if item.get("provenance") == "profile_description_signal"),
            "deterministic_calculations": len(deterministic),
            "ai_classifications_or_hypotheses": len(ai_text_notes) + sum(1 for s in segments if str(s.get("provenance") or "").startswith("ai_")),
            "unknown": len(missing),
        },
        "ai_assistance": ai_result,
        "limitations": [
            "characteristics without evidence are recorded as unknown rather than inferred as facts",
            "multiple archetypes may coexist within one diversified company; segment-level comparisons are required where economics differ",
        ],
    }
