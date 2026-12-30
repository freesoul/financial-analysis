"""Bounded, evidence-grounded AI investigation for company events (Milestone 7.5.4B.1).

The AI proposes interpretations, applicability, transmission hypotheses and research queries; it
never sets prices, probabilities, valuation multipliers or unsupported numeric sensitivities.
Deterministic validators reject uncited claims, fabricated numbers, unauthorised queries and
unsupported applicability before anything reaches production assessments. Only public company
documents/evidence are supplied here - private portfolio data is excluded by construction.
"""
# pylint: disable=too-many-lines,line-too-long,too-many-return-statements,too-many-statements,too-many-branches,too-many-locals,too-many-arguments,too-many-positional-arguments,duplicate-code

from __future__ import annotations

import json
import re
from typing import Any

from ..resources import data_json
from .event_understanding import EVENT_KIND_LABELS, EVENT_KINDS

_EVENT_AI_RULES = data_json("analysis/event_ai_research_rules.json")
PROMPT_VERSION = _EVENT_AI_RULES["prompt_version"]
ALLOWED_QUERY_SOURCES = tuple(_EVENT_AI_RULES["allowed_query_sources"])
PRIVATE_DATA_RE = re.compile(r"\b(?:portfolio|holdings?|brokerage|broker|account\s+(?:number|balance)|my\s+(?:shares|positions?|account)|positions?|cost\s+basis|nav)\b", re.IGNORECASE)
FORBIDDEN_NUMBER_KEYS = tuple(_EVENT_AI_RULES["forbidden_number_keys"])
VALID_METHODS = tuple(_EVENT_AI_RULES["valid_methods"])
_EVENT_SCOUT_SYSTEM = _EVENT_AI_RULES["scout_system_prompt"]
_EVENT_ANALYST_SYSTEM = _EVENT_AI_RULES["analyst_system_prompt"]


def _compact_evidence(evidence: list[dict], *, max_items: int = 18, per_item_chars: int = 1100, total_chars: int = 24000) -> list[dict]:
    out = []
    used = 0
    for item in evidence or []:
        if not isinstance(item, dict):
            continue
        eid = item.get("evidence_id") or item.get("document_id") or item.get("url")
        if not eid:
            continue
        excerpt = str(item.get("excerpt") or item.get("text_excerpt") or item.get("summary") or item.get("text") or "")
        entry = {
            "evidence_id": str(eid),
            "title": str(item.get("title") or "")[:240],
            "source_id": item.get("source_id"),
            "source_name": item.get("publisher") or item.get("source_name"),
            "url": item.get("url") or item.get("source_url"),
            "published_at": item.get("published_at") or item.get("published"),
            "excerpt": excerpt[:per_item_chars],
            "substantive": bool(item.get("substantive", True)),
        }
        # Structured scope fields let the scout/analyst match the same product, destination and
        # effective date that the deterministic reassessment gate later verifies.
        for key in ("products", "jurisdictions", "entities"):
            values = item.get(key)
            if isinstance(values, list) and values:
                entry[key] = [str(value)[:120] for value in values[:8]]
        metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
        effective_on = metadata.get("effective_on") or metadata.get("effective_date") or item.get("effective_date")
        if effective_on:
            entry["effective_on"] = str(effective_on)[:40]
        used += len(str(entry))
        if len(out) >= max_items or used > total_chars:
            break
        out.append(entry)
    return out


def _compact_company_context(company_context: dict) -> dict:
    """Public business context only. Never receives portfolio or private account data."""
    if not isinstance(company_context, dict):
        return {}
    keys = (
        "company_id",
        "name",
        "industry",
        "description",
        "segments",
        "products",
        "customers",
        "suppliers",
        "commodities",
        "geography_sales",
        "geography_production",
        "disclosed_sensitivities",
        "dependencies",
        "guidance",
        "operating_kpis",
        "business_model_claims",
        "business_context_limitations",
    )
    result = {}
    for key in keys:
        value = company_context.get(key)
        if value in (None, "", [], {}):
            continue
        if key == "description":
            result[key] = str(value)[:1800]
        elif key == "disclosed_sensitivities":
            result[key] = [
                {
                    "benchmark": row.get("benchmark"),
                    "factor_unit": row.get("factor_unit"),
                    "sensitivity_per_unit_m": row.get("sensitivity_per_unit_m"),
                    "sensitivity_units": row.get("sensitivity_units"),
                    "tax_basis": row.get("tax_basis") or (row.get("raw") or {}).get("tax_basis"),
                    "financial_metric": row.get("financial_metric") or (row.get("raw") or {}).get("financial_metric"),
                    "scope": row.get("scope") or (row.get("raw") or {}).get("scope"),
                    "exclusions": row.get("exclusions") or (row.get("raw") or {}).get("exclusions"),
                    "evidence_id": (row.get("raw") or {}).get("evidence_id") or row.get("evidence_id"),
                }
                for row in (value or [])[:8]
                if isinstance(row, dict)
            ]
        elif key in {"segments", "products", "customers", "suppliers", "commodities", "geography_sales", "geography_production", "dependencies", "guidance", "business_model_claims"}:
            result[key] = [str(entry)[:240] for entry in (value if isinstance(value, list) else [value])][:25]
        elif key == "operating_kpis":
            result[key] = value[:12] if isinstance(value, list) else value
        else:
            result[key] = value
    return result


def build_scout_prompt(event: dict, company_context: dict, evidence: list[dict]) -> tuple[str, str]:
    """Build the bounded scout system/user prompt from event seed, public context and evidence."""
    event_payload = {
        "event_id": event.get("canonical_event_id") or event.get("event_id"),
        "title": event.get("title"),
        "summary": event.get("summary"),
        "event_category": event.get("event_category"),
        "lifecycle_status": event.get("lifecycle_status"),
        "as_of": event.get("as_of"),
    }
    user = (
        "Public company context (no private portfolio data):\n"
        + _json_dumps(_compact_company_context(company_context))
        + "\n\nEvent seed:\n"
        + _json_dumps(event_payload)
        + "\n\nSupplied evidence (cite evidence_id values):\n"
        + _json_dumps(_compact_evidence(evidence))
        + "\n\nReturn the JSON object only."
    )
    return _EVENT_SCOUT_SYSTEM.replace("EVENT_KINDS", ", ".join(EVENT_KINDS)).replace("allowed sources", ", ".join(ALLOWED_QUERY_SOURCES)), user


def build_analyst_prompt(event: dict, company_context: dict, evidence: list[dict], scout_output: dict | None = None) -> tuple[str, str]:
    """Build the bounded analyst system/user prompt from validated scout notes and evidence."""
    event_payload = {
        "event_id": event.get("canonical_event_id") or event.get("event_id"),
        "title": event.get("title"),
        "summary": event.get("summary"),
        "event_category": event.get("event_category"),
        "lifecycle_status": event.get("lifecycle_status"),
        "as_of": event.get("as_of"),
    }
    user = (
        "Public company context (no private portfolio data):\n"
        + _json_dumps(_compact_company_context(company_context))
        + "\n\nEvent seed:\n"
        + _json_dumps(event_payload)
        + "\n\nValidated scout notes:\n"
        + _json_dumps(scout_output or {})
        + "\n\nSupplied evidence (cite evidence_id values):\n"
        + _json_dumps(_compact_evidence(evidence))
        + "\n\nReturn the JSON object only."
    )
    return _EVENT_ANALYST_SYSTEM.replace("EVENT_KINDS", ", ".join(EVENT_KINDS)), user


def _json_dumps(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def validate_research_queries(queries: object, *, allowed_tickers: list[str] | None = None, max_queries: int = 4) -> tuple[list[dict], list[dict]]:
    """Deterministically validate AI-proposed acquisition queries before any network call."""
    accepted: list[dict] = []
    rejected: list[dict] = []
    for query in queries if isinstance(queries, list) else []:
        if not isinstance(query, dict):
            rejected.append({"query": query, "reason": "query_not_object"})
            continue
        text = str(query.get("query") or "").strip()
        source_id = str(query.get("source_id") or "").strip()
        purpose = str(query.get("purpose") or "").strip()
        try:
            max_items = int(query.get("max_items") or 10)
        except (TypeError, ValueError):
            max_items = 10
        issues = []
        if not text or len(text) > 240:
            issues.append("query_empty_or_too_long")
        if source_id not in ALLOWED_QUERY_SOURCES:
            issues.append(f"source_not_authorized:{source_id}")
        if PRIVATE_DATA_RE.search(text):
            issues.append("query_references_private_portfolio_or_account_data")
        if not purpose or len(purpose) > 240:
            issues.append("query_missing_bounded_purpose")
        if max_items < 1 or max_items > 20:
            issues.append("query_max_items_out_of_range")
        if (
            allowed_tickers
            and source_id in {"issuer_ir", "finnhub", "sec_edgar"}
            and not any(ticker.lower() in text.lower() for ticker in allowed_tickers)
            and not re.search(r"\b(?:macro|oil|brent|fed|rate|regulation|export|tariff|sanction|chips?|semiconductor|defen[cs]e)\b", text, re.IGNORECASE)
        ):
            issues.append("company_query_missing_allowed_ticker")
        private_scan = PRIVATE_DATA_RE.search(str(query))
        if issues:
            rejected.append({"query": query, "reason": issues[0], "issues": issues, "private_reference_found": bool(private_scan)})
            continue
        accepted.append({"source_id": source_id, "query": text, "purpose": purpose, "max_items": min(max_items, 10)})
        if len(accepted) >= max_queries:
            break
    return accepted, rejected


def _numbers_in(text: str) -> list[float]:
    values = []
    for match in re.finditer(r"(?<![\w.])-?\d+(?:,\d{3})*(?:\.\d+)?%?", text):
        token = match.group(0).replace(",", "").replace("%", "")
        try:
            values.append(float(token))
        except ValueError:
            continue
    return values


def _evidence_text(evidence_by_id: dict[str, dict], ids: list) -> str:
    parts = []
    for eid in ids:
        item = evidence_by_id.get(str(eid))
        if isinstance(item, dict):
            parts.append(" ".join(str(item.get(key) or "") for key in ("title", "excerpt", "summary", "text_excerpt")))
    return " ".join(parts)


def validate_evidence_payload(payload: dict, evidence: list[dict], *, _allowed_source_ids: list[str] | None = None) -> dict:
    """Validate evidence IDs, numeric support and forbidden probabilistic/valuation outputs."""
    evidence_by_id = {}
    for item in evidence or []:
        if isinstance(item, dict):
            eid = item.get("evidence_id") or item.get("document_id") or item.get("url")
            if eid:
                evidence_by_id[str(eid)] = item
    evidence_by_id_map = {str(key): value for key, value in evidence_by_id.items()}
    valid_ids = set(evidence_by_id_map)
    rejections: list[dict] = []
    warnings: list[str] = []
    validated: dict = {}
    if not isinstance(payload, dict):
        return {"valid": False, "validated": {}, "rejections": [{"reason": "payload_not_object"}], "evidence_ids_used": [], "warnings": warnings}
    for forbidden in FORBIDDEN_NUMBER_KEYS:
        if forbidden in payload:
            rejections.append({"field": forbidden, "reason": "forbidden_probability_or_valuation_output"})
    validated["developments"] = []
    for development in payload.get("developments") or []:
        if not isinstance(development, dict):
            continue
        ids = [str(eid) for eid in (development.get("evidence_ids") or []) if str(eid)]
        valid = [eid for eid in ids if eid in valid_ids]
        if not valid:
            rejections.append({"title": development.get("title"), "reason": "development_without_valid_evidence_id"})
            continue
        kind = str(development.get("event_kind") or "")
        if kind not in EVENT_KINDS:
            rejections.append({"title": development.get("title"), "reason": f"invalid_event_kind:{kind}"})
            continue
        cited_text = _evidence_text(evidence_by_id_map, valid)
        # Numeric claims stated as facts must appear in cited evidence text (or be marked assumptions).
        numeric_claims = development.get("numeric_claims") if isinstance(development.get("numeric_claims"), list) else []
        numbers = _numbers_in(str(development.get("why_it_matters") or "")) + [
            num for claim in numeric_claims for num in ([claim.get("value")] if isinstance(claim, dict) and isinstance(claim.get("value"), (int, float)) else [])
        ]
        cited_numbers = _numbers_in(cited_text)
        unsupported_numbers = []
        for number in numbers:
            if not any(abs(float(number) - value) <= max(0.01, abs(value) * 0.005) for value in cited_numbers):
                unsupported_numbers.append(number)
        if unsupported_numbers and not development.get("numbers_are_assumptions"):
            rejections.append({"title": development.get("title"), "reason": "unsupported_numeric_claim", "numbers": unsupported_numbers[:5]})
            continue
        validated["developments"].append(
            {
                **development,
                "event_kind": kind,
                "event_kind_label": EVENT_KIND_LABELS.get(kind, kind),
                "evidence_ids": valid,
                "validated": True,
            }
        )
    # Applicability: reject direct legal applicability without cited product/jurisdiction/rule evidence.
    applicability = payload.get("applicability") if isinstance(payload.get("applicability"), dict) else {}
    if applicability:
        ids = [str(eid) for eid in (applicability.get("evidence_ids") or []) if str(eid)]
        valid = [eid for eid in ids if eid in valid_ids]
        status = str(applicability.get("status") or "").strip()
        if not valid:
            rejections.append({"field": "applicability", "reason": "applicability_without_valid_evidence"})
        else:
            cited_text = _evidence_text(evidence_by_id_map, valid).lower()
            legal_terms = any(term in cited_text for term in ("effective", "prohibit", "restrict", "licens", "export control", "sanction", "tariff", "rule", "regulation"))
            if status == "direct_legal_applicability_likely" and not legal_terms:
                rejections.append({"field": "applicability", "reason": "direct_legal_applicability_without_legal_text_evidence"})
                applicability = {
                    **applicability,
                    "status": "unresolved_applicability",
                    "reasons": [*(applicability.get("reasons") or []), "AI direct-applicability claim rejected: no legal/restrictive text in cited evidence"],
                    "evidence_ids": valid,
                }
            else:
                applicability = {**applicability, "evidence_ids": valid}
        if (
            status
            not in {
                "direct_legal_applicability_likely",
                "geographic_exposure_without_direct_scope_match",
                "indirect_customer_exposure",
                "supply_chain_exposure",
                "contextual_relevance",
                "unresolved_applicability",
                "no_supported_applicability",
            }
            and status
        ):
            rejections.append({"field": "applicability", "reason": f"invalid_applicability_status:{status}"})
        validated["applicability"] = applicability
    mechanisms = []
    for mechanism in payload.get("financial_mechanisms") or []:
        if not isinstance(mechanism, dict):
            continue
        ids = [str(eid) for eid in (mechanism.get("evidence_ids") or []) if str(eid)]
        valid = [eid for eid in ids if eid in valid_ids]
        if not valid:
            rejections.append({"channel": mechanism.get("channel"), "reason": "mechanism_without_valid_evidence_id"})
            continue
        if mechanism.get("estimation_method") and str(mechanism.get("estimation_method")) not in VALID_METHODS:
            rejections.append({"channel": mechanism.get("channel"), "reason": "invalid_estimation_method"})
            continue
        if mechanism.get("magnitude") is not None and str(mechanism.get("quantification_status") or "") not in {"disclosed_sensitivity", "existing_dependency"}:
            rejections.append({"channel": mechanism.get("channel"), "reason": "ai_invented_magnitude_rejected"})
            mechanism = {
                **mechanism,
                "magnitude": None,
                "quantification_status": "scenario_assumption_required",
                "missing_bridge": "numeric magnitude rejected; requires disclosed sensitivity or explicit analyst assumption",
            }
        mechanisms.append({**mechanism, "evidence_ids": valid})
    validated["financial_mechanisms"] = mechanisms
    beneficiaries = []
    for candidate in payload.get("beneficiaries") or []:
        if not isinstance(candidate, dict):
            continue
        ids = [str(eid) for eid in (candidate.get("evidence_ids") or []) if str(eid)]
        valid = [eid for eid in ids if eid in valid_ids]
        reason = str(candidate.get("why_it_could_benefit") or "")
        if not valid or not reason or re.search(r"\b(?:stock (?:fell|dropped)|share price fell|cheap|low valuation)\b", reason, re.IGNORECASE):
            rejections.append({"company": candidate.get("company"), "reason": "beneficiary_without_supported_mechanism_or_evidence"})
            continue
        status = str(candidate.get("status") or "requires_evidence")
        if not candidate.get("available_capacity") and not candidate.get("customer_switching_costs"):
            status = "requires_evidence"
        beneficiaries.append({**candidate, "status": status, "evidence_ids": valid})
    validated["beneficiaries"] = beneficiaries
    thesis_impact = payload.get("thesis_impact") if isinstance(payload.get("thesis_impact"), dict) else {}
    if thesis_impact:
        ids = [str(eid) for eid in (thesis_impact.get("evidence_ids") or []) if str(eid)]
        valid = [eid for eid in ids if eid in valid_ids]
        if not valid:
            thesis_impact = {**thesis_impact, "classification": "requires_additional_research", "evidence_ids": [], "reason": "thesis impact lacked valid evidence citations"}
            rejections.append({"field": "thesis_impact", "reason": "thesis_impact_without_valid_evidence"})
        else:
            thesis_impact = {**thesis_impact, "evidence_ids": valid}
        if thesis_impact.get("classification") not in {
            "invalidates_material_assumption",
            "weakens_thesis",
            "strengthens_thesis",
            "introduces_new_risk",
            "changes_expected_timeline",
            "resolves_previous_concern",
            "no_material_relevance",
            "requires_additional_research",
        }:
            thesis_impact = {**thesis_impact, "classification": "requires_additional_research"}
            rejections.append({"field": "thesis_impact", "reason": "invalid_thesis_impact_classification"})
        validated["thesis_impact"] = thesis_impact
    validated["counterarguments"] = list(payload.get("counterarguments") or [])[:12]
    validated["missing_evidence"] = list(payload.get("missing_evidence") or [])[:12]
    validated["falsifiers"] = list(payload.get("falsifiers") or [])[:12]
    return {
        "valid": bool(validated.get("developments") or validated.get("applicability") or validated.get("financial_mechanisms")),
        "validated": validated,
        "rejections": rejections,
        "evidence_ids_used": sorted(
            {eid for row in validated.get("developments") or [] for eid in row.get("evidence_ids") or []}
            | {eid for row in validated.get("financial_mechanisms") or [] for eid in row.get("evidence_ids") or []}
        ),
        "forbidden_fields_rejected": [row["field"] for row in rejections if row.get("reason") == "forbidden_probability_or_valuation_output"],
        "warnings": warnings,
    }


def _usage_snapshot(client: Any) -> dict:
    try:
        return client.usage_summary()
    except Exception:  # pylint: disable=broad-except
        return {}


def _usage_delta(before: dict, after: dict) -> dict:
    return {
        "calls": int(after.get("calls", 0)) - int(before.get("calls", 0)),
        "input_tokens": int(after.get("input_tokens", 0)) - int(before.get("input_tokens", 0)),
        "output_tokens": int(after.get("output_tokens", 0)) - int(before.get("output_tokens", 0)),
        "estimated_cost_eur": round(float(after.get("estimated_cost_eur", 0.0)) - float(before.get("estimated_cost_eur", 0.0)), 6),
        "estimated_cost_usd": round(float(after.get("estimated_cost_usd", 0.0)) - float(before.get("estimated_cost_usd", 0.0)), 6),
        "cached_calls": int(after.get("local_cache_calls", 0)) - int(before.get("local_cache_calls", 0)),
    }


def run_event_ai_investigation(
    event: dict,
    company_context: dict,
    evidence: list[dict],
    *,
    ai_client: Any,
    acquisition_callback: Any = None,
    allowed_tickers: list[str] | None = None,
    max_queries: int = 3,
    budget_cap_eur: float | None = None,
    offline: bool = False,
) -> dict:
    """Run bounded two-step evidence-grounded event investigation.

    Step 1 (scout): identify candidate developments and propose validated public-source queries.
    Deterministic acquisition (optional callback) expands the evidence set.
    Step 2 (analyst): assess applicability, transmission mechanisms, beneficiaries and thesis impact.
    All outputs are validated; rejected claims and queries are preserved for audit.
    """
    usage_before = _usage_snapshot(ai_client)
    result = {
        "schema": "m7_5_4b_1_event_ai_investigation_v1",
        "prompt_version": PROMPT_VERSION,
        "event_id": event.get("canonical_event_id") or event.get("event_id"),
        "company_id": company_context.get("company_id") or event.get("company_id"),
        "status": "not_started",
        "offline": bool(offline),
        "private_portfolio_data_supplied": False,
        "initial_evidence_count": len(evidence or []),
        "evidence": [],
        "queries": {"proposed": [], "accepted": [], "rejected": [], "executed": []},
        "scout": {},
        "analysis": {},
        "validation": {},
        "metrics": {},
        "errors": [],
    }
    if ai_client is None:
        result["status"] = "skipped_no_ai_client"
        return result
    if budget_cap_eur is not None and getattr(ai_client, "spent_eur", 0.0) >= float(budget_cap_eur):
        result["status"] = "skipped_budget_cap_reached"
        return result

    scout_system, scout_user = build_scout_prompt(event, company_context, evidence)
    scout_payload: dict = {}
    try:
        scout_payload = ai_client.chat_json(
            "event_development_scout",
            scout_system,
            scout_user,
            max_output_tokens=1400,
            prompt_version=PROMPT_VERSION,
            stage="event_ai_scout",
            ticker=str(company_context.get("company_id") or event.get("company_id") or ""),
        )
    except Exception as exc:  # pylint: disable=broad-except
        result["errors"].append({"stage": "scout", "error": f"{type(exc).__name__}: {str(exc)[:240]}"})
    proposed = scout_payload.get("research_queries") if isinstance(scout_payload, dict) else []
    accepted_queries, rejected_queries = validate_research_queries(proposed, allowed_tickers=allowed_tickers, max_queries=max_queries)
    result["queries"]["proposed"] = list(proposed or [])[:10]
    result["queries"]["accepted"] = accepted_queries
    result["queries"]["rejected"] = rejected_queries
    combined_evidence = list(evidence or [])
    if acquisition_callback is not None and accepted_queries:
        try:
            acquired = acquisition_callback(accepted_queries)
            result["queries"]["executed"] = (acquired.get("executed") or accepted_queries) if isinstance(acquired, dict) else accepted_queries
            if isinstance(acquired, dict):
                new_items = acquired.get("evidence") or []
                existing_ids = {str(item.get("evidence_id") or item.get("document_id") or item.get("url")) for item in combined_evidence if isinstance(item, dict)}
                for item in new_items:
                    if not isinstance(item, dict):
                        continue
                    eid = str(item.get("evidence_id") or item.get("document_id") or item.get("url") or "")
                    if eid and eid not in existing_ids:
                        combined_evidence.append({**item, "discovered_by": "ai_proposed_query"})
                        existing_ids.add(eid)
                result["acquisition"] = {k: v for k, v in acquired.items() if k != "evidence"}
        except Exception as exc:  # pylint: disable=broad-except
            result["errors"].append({"stage": "acquisition", "error": f"{type(exc).__name__}: {str(exc)[:240]}"})
    result["evidence"] = combined_evidence
    scout_validation = validate_evidence_payload(scout_payload, combined_evidence)
    result["scout"] = {"raw_keys": sorted(scout_payload.keys()) if isinstance(scout_payload, dict) else [], "validation": scout_validation}
    scout_notes = {
        "developments": scout_validation.get("validated", {}).get("developments") or [],
        "routine_or_non_event_items": scout_payload.get("routine_or_non_event_items") if isinstance(scout_payload, dict) else [],
        "accepted_research_queries": result["queries"]["executed"] or accepted_queries,
    }

    analyst_system, analyst_user = build_analyst_prompt(event, company_context, combined_evidence, scout_notes)
    analyst_payload: dict = {}
    try:
        analyst_payload = ai_client.chat_json(
            "event_interpretation_analyst",
            analyst_system,
            analyst_user,
            max_output_tokens=6000,
            prompt_version=PROMPT_VERSION,
            stage="event_ai_analyst",
            ticker=str(company_context.get("company_id") or event.get("company_id") or ""),
        )
    except Exception as exc:  # pylint: disable=broad-except
        result["errors"].append({"stage": "analyst", "error": f"{type(exc).__name__}: {str(exc)[:240]}"})
    analyst_validation = validate_evidence_payload(analyst_payload, combined_evidence)
    result["analysis"] = analyst_validation.get("validated", {})
    result["validation"] = {
        "scout": scout_validation,
        "analyst": analyst_validation,
        "all_rejections": (scout_validation.get("rejections") or []) + (analyst_validation.get("rejections") or []),
        "all_evidence_ids_used": analyst_validation.get("evidence_ids_used") or [],
    }
    usage_after = _usage_snapshot(ai_client)
    usage = _usage_delta(usage_before, usage_after)
    initial_ids = {str(item.get("evidence_id") or item.get("document_id") or item.get("url")) for item in evidence or [] if isinstance(item, dict)}
    new_evidence = [item for item in combined_evidence if str(item.get("evidence_id") or item.get("document_id") or item.get("url")) not in initial_ids]
    result["metrics"] = {
        "ai_calls": usage["calls"],
        "input_tokens": usage["input_tokens"],
        "output_tokens": usage["output_tokens"],
        "cost_eur": usage["estimated_cost_eur"],
        "cost_usd": usage["estimated_cost_usd"],
        "cached_calls": usage["cached_calls"],
        "new_evidence_items_discovered": len(new_evidence),
        "new_primary_evidence_items": sum(1 for item in new_evidence if item.get("substantive", True)),
        "queries_proposed": len(result["queries"]["proposed"]),
        "queries_validated": len(accepted_queries),
        "queries_rejected": len(rejected_queries),
        "queries_executed": len(result["queries"]["executed"] or []),
        "incorrect_classifications_rejected": sum(1 for row in result["validation"]["all_rejections"] if "event_kind" in str(row.get("reason") or "") or "evidence" in str(row.get("reason") or "")),
        "unsupported_claims_or_numeric_rejected": sum(
            1
            for row in result["validation"]["all_rejections"]
            if "numeric" in str(row.get("reason") or "")
            or "forbidden" in str(row.get("reason") or "")
            or "magnitude" in str(row.get("reason") or "")
            or "applicability" in str(row.get("reason") or "")
        ),
        "validated_developments": len(result["analysis"].get("developments") or []),
        "validated_financial_mechanisms": len(result["analysis"].get("financial_mechanisms") or []),
        "validated_beneficiaries": len(result["analysis"].get("beneficiaries") or []),
    }
    if result["errors"] and not (result["analysis"].get("developments") or result["scout"].get("validation", {}).get("validated", {}).get("developments")):
        result["status"] = "failed_or_unavailable"
    elif result["metrics"]["ai_calls"] == 0:
        result["status"] = "no_ai_calls"
    else:
        result["status"] = "completed"
    return result
