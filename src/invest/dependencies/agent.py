"""AI research planning and estimation proposal prompts with deterministic validation."""

# ruff: noqa: E501
# pylint: disable=line-too-long

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from ..company.ai import OpenAIClient, call_chat_json, result_cache_allowed_for
from ..company.prompt_context import dedupe_evidence
from ..errors import ProviderError, ValidationError
from .estimation import METHOD_LABELS
from .research import ALLOWED_FACT_METRICS, ALLOWED_FILING_FORMS, ALLOWED_ROUTES, ResearchConfig

RESEARCH_PLANNER_PROMPT = (
    "You are a bounded, skeptical economic research planner. Decide whether missing information is worth acquiring and propose specific "
    "source requests from the allowed routes only. Use only the provided company identity, initial evidence and source catalog. "
    "Never invent URLs, evidence, values or sources. Prefer official filings and statistical series over news; reuse existing evidence "
    "and shared conditions before requesting more. News is context only and cannot be the sole quantitative evidence. "
    "Return only valid JSON matching the requested schema."
)

RESEARCH_PLANNER_PROMPT_VERSION = "research_planner_v1"
ESTIMATION_PLANNER_PROMPT_VERSION = "estimation_planner_v1"

ESTIMATION_PLANNER_PROMPT = (
    "You are a quantitative dependency estimation designer. Your job is to propose defensible estimation methods and the exact cited "
    "inputs required; you must NOT trust your own arithmetic. A deterministic engine will validate every input against cited evidence "
    "text, evaluate restricted formulas, run statistical tests and reject unsupported coefficients. "
    "Use methods A-F: A directly disclosed sensitivity; B deterministic derivation from disclosed operating data; C empirical "
    "historical relationship with explicit series, transform, lags and safeguards; D comparable-company benchmark; E explicit assumption "
    "range anchored on evidence; F qualitative-only with justified refusal and missing information. Cite only supplied evidence IDs. "
    "Do not invent coefficients, do not use news as the sole quantitative basis, and clearly separate facts, derivations, empirical "
    "estimates, proxies, assumption ranges and unsupported hypotheses. Avoid double counting overlapping routes. "
    "Return only valid JSON matching the requested schema."
)


@dataclass
class AICallRecord:
    """Captured AI call metadata for cost and replay reporting."""

    role: str
    ok: bool
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    estimated_cost_eur: float = 0.0
    error: str = ""
    provider: str | None = None
    model: str | None = None
    reasoning_effort: str | None = None

    def to_dict(self) -> dict:
        """Return serializable call metadata."""
        return {
            "role": self.role,
            "ok": self.ok,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "estimated_cost_usd": self.estimated_cost_usd,
            "estimated_cost_eur": self.estimated_cost_eur,
            "error": self.error,
            "provider": self.provider,
            "model": self.model,
            "reasoning_effort": self.reasoning_effort,
        }


def _usage_delta(before: dict, after: dict) -> dict:
    return {
        "input_tokens": int(after.get("input_tokens", 0)) - int(before.get("input_tokens", 0)),
        "output_tokens": int(after.get("output_tokens", 0)) - int(before.get("output_tokens", 0)),
        "estimated_cost_usd": float(after.get("estimated_cost_usd", 0.0)) - float(before.get("estimated_cost_usd", 0.0)),
        "estimated_cost_eur": float(after.get("estimated_cost_eur", 0.0)) - float(before.get("estimated_cost_eur", 0.0)),
    }


def _validate_research_plan_payload(payload: dict) -> None:
    """Structural validator enabling validated result-cache reuse for ``research_planner``.

    Downstream :func:`validate_research_plan` remains authoritative; this only rejects payloads
    whose shape cannot be a research plan at all, so a stale/invalid cache entry is re-requested.
    """
    if not isinstance(payload, dict):
        raise ValidationError("research plan payload must be a JSON object")
    if "assessment" in payload and not isinstance(payload.get("assessment"), dict):
        raise ValidationError("research plan assessment must be an object")
    if "research_requests" in payload and not isinstance(payload.get("research_requests"), list):
        raise ValidationError("research plan research_requests must be a list")
    if "stop_conditions" in payload and not isinstance(payload.get("stop_conditions"), list):
        raise ValidationError("research plan stop_conditions must be a list")


def _research_plan_cacheable(payload: dict) -> bool:
    """Cacheable planner output: real requests or a substantive assessment (not an empty placeholder)."""
    if not isinstance(payload, dict):
        return False
    if payload.get("research_requests"):
        return True
    assessment = payload.get("assessment") if isinstance(payload.get("assessment"), dict) else {}
    return bool(assessment.get("missing_information") or assessment.get("economic_justification") or assessment.get("initial_evidence_sufficient") is not None)


def _estimation_payload_cacheable(payload: dict) -> bool:
    """Cacheable estimation output: at least one dependency (refusal-only/empty payloads are not persisted)."""
    if not isinstance(payload, dict):
        return False
    dependencies = payload.get("dependencies")
    return isinstance(dependencies, list) and len(dependencies) > 0


def _validate_estimation_payload(payload: dict) -> None:
    """Structural validator enabling validated result-cache reuse for ``estimation_planner``.

    Downstream normalization and the deterministic estimator remain authoritative (partial
    acceptance is preserved); this only rejects payloads whose shape cannot be an estimation
    proposal, so a stale/invalid cache entry is re-requested instead of returned unvalidated.
    """
    if not isinstance(payload, dict):
        raise ValidationError("estimation payload must be a JSON object")
    for key in ("dependencies", "refusals", "additional_research_needed"):
        if key in payload and not isinstance(payload.get(key), list):
            raise ValidationError(f"estimation payload {key} must be a list")
    for key in ("dependencies", "refusals"):
        items = payload.get(key)
        if isinstance(items, list) and any(not isinstance(item, dict) for item in items):
            raise ValidationError(f"estimation payload {key} items must be objects")


def _evidence_context(evidence: list[dict], *, max_chars: int = 1500, max_items: int = 40) -> list[dict]:
    rows = []
    for record in dedupe_evidence(list(evidence or []))[:max_items]:
        rows.append(
            {
                "evidence_id": record["evidence_id"],
                "company_id": record.get("company_id"),
                "kind": record.get("kind"),
                "publisher": record.get("publisher"),
                "locator": record.get("locator"),
                "available_at": record.get("available_at"),
                "text": (record.get("text") or "")[:max_chars],
                "numeric_use_allowed": (record.get("metadata") or {}).get("numeric_use_allowed", True),
            }
        )
    return rows


def _series_context(series: dict[str, dict]) -> list[dict]:
    rows = []
    for series_id, payload in sorted(series.items()):
        observations = payload.get("observations", [])
        meta = payload.get("metadata", {})
        rows.append(
            {
                "series_id": series_id,
                "evidence_id": payload.get("evidence_id"),
                "title": meta.get("title"),
                "units": meta.get("units"),
                "frequency": meta.get("frequency"),
                "observation_count": len(observations),
                "coverage": [observations[0]["date"], observations[-1]["date"]] if observations else [],
                "vintage": (payload.get("provenance") or {}).get("realtime_start"),
            }
        )
    return rows


def _effective_call_provenance(before: dict, after: dict, role: str) -> dict:
    """Effective provider/model/reasoning of the call just made, from real client call records."""
    records = after.get("call_records") or []
    start = int(before.get("calls", 0) or 0)
    for record in reversed(records[start:]):
        if isinstance(record, dict) and record.get("role") == role:
            return {
                "provider": record.get("provider"),
                "model": record.get("model"),
                "reasoning_effort": record.get("reasoning_effort"),
            }
    # No actual call record for this attempt (e.g. failed before dispatch): leave routed
    # provenance unset rather than misattributing the client's baseline provider/model.
    return {"provider": None, "model": None, "reasoning_effort": None}


def _chat_json(
    ai_client: OpenAIClient,
    role: str,
    system: str,
    user: str,
    *,
    max_output_tokens: int,
    prompt_version: str | None = None,
    validate=None,
    cacheable=None,
) -> tuple[dict | None, AICallRecord]:
    before = ai_client.usage_summary()
    try:
        payload = call_chat_json(
            ai_client,
            role,
            system,
            user,
            max_output_tokens=max_output_tokens,
            prompt_version=prompt_version,
            validate=validate,
            use_result_cache=result_cache_allowed_for(ai_client),
            point_in_time_cache=True,
            cacheable=cacheable,
        )
        after = ai_client.usage_summary()
        delta = _usage_delta(before, after)
        return payload, AICallRecord(role=role, ok=True, **delta, **_effective_call_provenance(before, after, role))
    except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
        after = ai_client.usage_summary()
        delta = _usage_delta(before, after)
        return None, AICallRecord(role=role, ok=False, error=f"{type(exc).__name__}: {exc}", **delta, **_effective_call_provenance(before, after, role))


def validate_research_plan(payload: dict, company_id: str, catalog: dict, config: ResearchConfig) -> tuple[dict, list[dict]]:
    """Validate and sanitize an AI research plan against allowlisted routes and bounds."""
    rejected: list[dict] = []
    if not isinstance(payload, dict):
        return {"assessment": {}, "research_requests": [], "stop_conditions": []}, [{"reason": "plan_not_object"}]
    assessment = payload.get("assessment") if isinstance(payload.get("assessment"), dict) else {}
    requests = []
    raw_requests = payload.get("research_requests") or []
    if not isinstance(raw_requests, list):
        rejected.append({"reason": "research_requests_not_list"})
        raw_requests = []
    for index, raw in enumerate(raw_requests):
        if len(requests) >= config.max_requests:
            rejected.append({"index": index, "reason": "max_requests_exceeded_in_plan"})
            continue
        if not isinstance(raw, dict):
            rejected.append({"index": index, "reason": "request_not_object"})
            continue
        route = str(raw.get("source_route") or raw.get("route") or "").strip()
        if route not in ALLOWED_ROUTES:
            rejected.append({"index": index, "request": raw, "reason": f"source_route_not_allowed:{route}"})
            continue
        target_company = str(raw.get("company_id") or company_id)
        if route != "fred_series" and target_company not in catalog.get("companies", {}):
            rejected.append({"index": index, "request": raw, "reason": f"unknown_company_id:{target_company}"})
            continue
        peer_id = raw.get("peer_company_id")
        if peer_id and peer_id not in catalog.get("companies", {}):
            rejected.append({"index": index, "request": raw, "reason": f"unknown_peer_company_id:{peer_id}"})
            continue
        forms = [str(form) for form in (raw.get("forms") or []) if str(form) in ALLOWED_FILING_FORMS]
        allowed_series = set((catalog.get("fred_series_allowed") or {}).keys())
        series_ids = [str(sid).upper() for sid in (raw.get("series_ids") or []) if re.fullmatch(r"[A-Z0-9_]{1,24}", str(sid).upper())]
        if allowed_series:
            series_ids = [sid for sid in series_ids if sid in allowed_series]
        metrics = [str(metric) for metric in (raw.get("metrics") or []) if str(metric) in ALLOWED_FACT_METRICS]
        query_terms = [str(term).strip() for term in (raw.get("query_terms") or []) if str(term).strip()][:10]
        reason = str(raw.get("reason") or "").strip()
        if not reason:
            rejected.append({"index": index, "request": raw, "reason": "missing_economic_justification"})
            continue
        if route == "fred_series" and not series_ids:
            rejected.append({"index": index, "request": raw, "reason": "fred_series_requires_series_ids"})
            continue
        if route in ("sec_filing_search", "sec_earnings_release", "public_news_rss") and not query_terms:
            rejected.append({"index": index, "request": raw, "reason": "search_route_requires_query_terms"})
            continue
        max_items = raw.get("max_items", config.max_items_per_request)
        try:
            max_items = max(1, min(int(max_items), config.max_items_per_request))
        except (TypeError, ValueError):
            max_items = config.max_items_per_request
        requests.append(
            {
                "request_id": str(raw.get("request_id") or f"{company_id}_req_{index}"),
                "source_route": route,
                "company_id": target_company,
                "peer_company_id": peer_id,
                "forms": forms,
                "query_terms": query_terms,
                "series_ids": series_ids,
                "metrics": metrics,
                "observation_start": raw.get("observation_start"),
                "observation_end": raw.get("observation_end"),
                "max_items": max_items,
                "reason": reason,
                "expected_evidence": str(raw.get("expected_evidence") or ""),
                "priority": str(raw.get("priority") or "medium"),
                "estimated_cost_eur": float(raw.get("estimated_cost_eur") or 0.0),
            }
        )
    return (
        {
            "assessment": {
                "initial_evidence_sufficient": bool(assessment.get("initial_evidence_sufficient")),
                "missing_information": list(assessment.get("missing_information") or []),
                "economic_justification": str(assessment.get("economic_justification") or ""),
            },
            "research_requests": requests,
            "stop_conditions": list(payload.get("stop_conditions") or []),
            "no_research_reason": payload.get("no_research_reason"),
        },
        rejected,
    )


def plan_research(
    ai_client: OpenAIClient | None,
    *,
    company: dict,
    company_id: str,
    catalog: dict,
    initial_evidence: list[dict],
    config: ResearchConfig,
    gaps: list[str] | None = None,
    snapshot: dict | None = None,
) -> dict:
    """Ask AI (or replay snapshot) to plan bounded additional research, then validate the plan."""
    snapshot_entry = (snapshot or {}).get(company_id) if snapshot else None
    if snapshot_entry is not None:
        payload = json.loads(json.dumps(snapshot_entry))
        call_record = AICallRecord(role=f"research_planner:{company_id}", ok=True, error="replayed_from_snapshot")
        mode = "recorded_snapshot"
    elif ai_client is None:
        return {
            "company_id": company_id,
            "mode": "offline_no_ai",
            "plan": {"assessment": {}, "research_requests": [], "stop_conditions": []},
            "rejected_requests": [],
            "call": AICallRecord(role=f"research_planner:{company_id}", ok=False, error="ai_client_not_available").to_dict(),
            "evidence_considered": len(initial_evidence),
        }
    else:
        schema = {
            "role": "economic_research_planner",
            "company_id": company_id,
            "assessment": {"initial_evidence_sufficient": False, "missing_information": ["..."], "economic_justification": "..."},
            "research_requests": [
                {
                    "request_id": "short_id",
                    "source_route": "sec_filing_search|sec_company_facts|sec_earnings_release|fred_series|public_news_rss|shared_conditions",
                    "company_id": company_id,
                    "peer_company_id": None,
                    "forms": ["10-K", "20-F", "10-Q", "8-K", "6-K"],
                    "query_terms": ["exact phrase or concept"],
                    "series_ids": ["FRED_SERIES_ID"],
                    "metrics": ["revenue", "operating_income"],
                    "observation_start": "2015-01-01",
                    "observation_end": "2025-12-31",
                    "max_items": 3,
                    "reason": "why this evidence matters economically",
                    "expected_evidence": "specific sensitivity/fact required",
                    "priority": "high|medium|low",
                    "estimated_cost_eur": 0,
                }
            ],
            "stop_conditions": ["..."],
            "do_not_research_reason": None,
        }
        context = {
            "company": company,
            "initial_evidence": _evidence_context(initial_evidence, max_chars=900, max_items=12),
            "research_gaps_to_prioritize": gaps or [],
            "allowed_routes": catalog.get("routes", {}),
            "fred_series_allowed": catalog.get("fred_series_allowed", {}),
            "catalog_companies": {cid: {"name": c.get("name"), "tickers": c.get("tickers"), "peer_ids": c.get("peer_ids")} for cid, c in catalog.get("companies", {}).items()},
            "budget": config.to_dict(),
        }
        user = (
            f"Plan additional research for {company.get('name', company_id)} ({company_id}). Identify missing information that could change "
            f"quantitative dependency estimates, and request only economically justified, bounded evidence. Return JSON resembling {json.dumps(schema)}. "
            f"Prefer SEC filings/notes and FRED statistical series; news is context only. Context:\n{json.dumps(context, ensure_ascii=False)[:17000]}"
        )
        payload, call_record = _chat_json(
            ai_client,
            f"research_planner:{company_id}",
            RESEARCH_PLANNER_PROMPT,
            user,
            max_output_tokens=3500,
            prompt_version=RESEARCH_PLANNER_PROMPT_VERSION,
            validate=_validate_research_plan_payload,
            cacheable=_research_plan_cacheable,
        )
        mode = "live"
    if payload is None:
        return {
            "company_id": company_id,
            "mode": mode,
            "plan": {"assessment": {}, "research_requests": [], "stop_conditions": []},
            "rejected_requests": [{"reason": "ai_call_failed"}],
            "call": call_record.to_dict(),
            "evidence_considered": len(initial_evidence),
        }
    validated, rejected = validate_research_plan(payload, company_id, catalog, config)
    return {
        "company_id": company_id,
        "mode": mode,
        "plan": validated,
        "raw_assessment": payload.get("assessment", {}) if isinstance(payload, dict) else {},
        "rejected_requests": rejected,
        "call": call_record.to_dict(),
        "evidence_considered": len(initial_evidence),
    }


def propose_estimates(  # pylint: disable=unused-argument
    ai_client: OpenAIClient | None,
    *,
    company: dict,
    company_id: str,
    catalog: dict,
    evidence: list[dict],
    series: dict[str, dict],
    research_plan: dict,
    existing_factors: list[dict] | None = None,
    allowed_nodes: list[dict] | None = None,
    snapshot: dict | None = None,
    assumption_fallback: bool = False,
    resolved_factors: list | None = None,
    unresolved_material_candidates: list | None = None,
) -> dict:
    """Ask AI (or replay snapshot) for estimation proposals; arithmetic is executed deterministically afterward.

    ``resolved_factors`` are factors already resolved quantitatively by deterministic disclosed-
    sensitivity extraction: their dedicated disclosed-sensitivity excerpts are filtered from the
    estimator payload and the model is told not to re-propose them. ``unresolved_material_candidates``
    (defaulting to ``company["material_driver_candidates"]``) scopes the estimation to the
    exposures that still need a proposal.
    """
    snapshot_entry = (snapshot or {}).get(company_id) if snapshot else None
    if snapshot_entry is not None:
        payload = json.loads(json.dumps(snapshot_entry))
        call_record = AICallRecord(role=f"estimation_planner:{company_id}", ok=True, error="replayed_from_snapshot")
        mode = "recorded_snapshot"
    elif ai_client is None:
        return {
            "company_id": company_id,
            "mode": "offline_no_ai",
            "payload": {"dependencies": [], "refusals": [], "additional_research_needed": []},
            "call": AICallRecord(role=f"estimation_planner:{company_id}", ok=False, error="ai_client_not_available").to_dict(),
            "evidence_considered": len(evidence),
        }
    else:
        schema = {
            "role": "quantitative_dependency_estimator",
            "company_id": company_id,
            "dependencies": [
                {
                    "dependency_id": "short_id",
                    "existing_factor_id": "REQUIRED canonical existing factor ID when the driver matches an existing factor",
                    "cause_factor_key": {
                        "subject": "economic subject",
                        "metric": "price|volume|rate|spread|tariff|demand|utilization|cost|fx|margin",
                        "geography": "global|united states|taiwan|...",
                        "grade": "standard or reference grade",
                        "unit": "USD_per_bbl|USD_m|TWD_m|percent|index|count",
                        "currency": "USD|EUR|TWD|none",
                        "basis": "spot|contract|level|yoy|all_in|change",
                        "time_bucket": "quarterly|daily",
                    },
                    "cause_node_id": "optional exact allowed company driver node id for chained company edge",
                    "factor_name": "human readable factor",
                    "effect_node": "EXACT allowed company node id from allowed_effect_nodes",
                    "effect_unit": "exact unit of effect node",
                    "financial_line": "financial line label for effect node",
                    "mechanism": "one sentence mechanism grounded in cited evidence",
                    "direction": "positive|negative",
                    "estimation_method": "A_direct_disclosed_sensitivity|B_derived_from_disclosed_operating_data|C_empirical_historical_relationship|D_comparable_company_or_industry_benchmark|E_explicit_assumption_range|F_qualitative_only",
                    "formula": "restricted arithmetic using declared input names and exact allowed physical constant names only",
                    "inputs": [
                        {"name": "input", "base": 0, "low": 0, "high": 0, "unit": "unit", "evidence_ids": ["ID"], "assumption": False, "evidence_quote": "exact quote", "source": "evidence|assumption"}
                    ],
                    "empirical": {
                        "dependent_series_id": "DJFUELUSGULF",
                        "independent_series_id": "DCOILBRENTEU",
                        "transform": "differences",
                        "frequency": "daily",
                        "lag_candidates": [0, 1, 2],
                        "sample_start": "2015-01-01",
                        "sample_end": "2025-12-31",
                        "min_observations": 52,
                        "structural_break_date": "2020-01-01",
                        "threshold": {"variable": "independent_level", "value": 60, "base_regime": "high"},
                    },
                    "benchmark": {"metric": "fuel_gallons_m", "values": [{"company_id": "ual", "value": 4663, "unit": "million_gallons", "evidence_ids": ["ID"]}]},
                    "evidence_ids": ["ID"],
                    "affected_share": 1.0,
                    "pass_through": 0.0,
                    "hedge_coverage": 0.0,
                    "lag_periods": 0,
                    "duration_periods": 4,
                    "scenario_overrides": {},
                    "confidence": "low|medium|high",
                    "uncertainty": {"low": 0, "base": 0, "high": 0, "basis": "..."},
                    "limitations": ["..."],
                    "missing_information": ["..."],
                    "materiality": {"potential_impact_pct_operating_profit": 0, "criticality": "high|medium|low", "uncertainty": 0.0},
                    "causal_status": "...",
                    "falsifier": "...",
                }
            ],
            "refusals": [
                {
                    "dependency_id": "refusal_id",
                    "existing_factor_id": "ID or null",
                    "cause_factor_key": {},
                    "effect_node": "exact allowed node",
                    "effect_unit": "unit",
                    "financial_line": "line",
                    "mechanism": "...",
                    "evidence_ids": ["ID"],
                    "refusal_reason": "...",
                    "missing_information": ["..."],
                    "limitations": ["..."],
                }
            ],
            "additional_research_needed": ["..."],
        }
        resolved_factor_rows: list[dict] = []
        resolved_evidence_ids: set[str] = set()
        for item in resolved_factors or []:
            if isinstance(item, dict):
                resolved_factor_rows.append(item)
                resolved_evidence_ids.update(str(eid) for eid in (item.get("evidence_ids") or []) if eid)
            elif item:
                resolved_factor_rows.append({"factor_id": str(item)})
        unresolved_candidates = list(unresolved_material_candidates) if unresolved_material_candidates is not None else list(company.get("material_driver_candidates") or [])
        # Filter already-resolved disclosed-sensitivity excerpts (dedicated single-purpose records);
        # all other evidence — including filing excerpts needed for unresolved exposures — is preserved.
        company_evidence = [
            record
            for record in evidence
            if (record.get("company_id") in (company_id, "global") or record.get("kind") == "peer_financial_metric")
            and not (record.get("kind") == "disclosed_sensitivity_excerpt" and str(record.get("evidence_id")) in resolved_evidence_ids)
        ]
        compact_factors = [
            {
                "factor_id": item.get("factor_id"),
                "name": item.get("name"),
                "key": item.get("key"),
                "unit": item.get("unit"),
                "baseline": item.get("baseline"),
            }
            for item in (existing_factors or [])
        ]
        compact_nodes = [
            {
                "node_id": item.get("node_id"),
                "kind": item.get("kind"),
                "unit": item.get("unit"),
                "financial_line": item.get("financial_line"),
                "baseline_value": item.get("baseline_value"),
                "name": item.get("name"),
            }
            for item in (allowed_nodes or [])
        ]
        context = {
            "company": company,
            "existing_shared_factors": compact_factors,
            "allowed_effect_nodes": compact_nodes,
            "physical_constants_allowed": [
                "one",
                "zero",
                "ten",
                "hundred",
                "thousand",
                "percent_scale",
                "percent_fraction",
                "cents_per_dollar",
                "gallons_per_barrel",
                "days_per_year",
                "quarters_per_year",
                "months_per_year",
            ],
            "method_hierarchy": METHOD_LABELS,
            "important_constraints": [
                "REUSE existing_shared_factors by exact existing_factor_id whenever the economic driver matches; do not create near-duplicate keys.",
                "USE EXACT effect_node IDs from allowed_effect_nodes and their effect_unit/financial_line; for chained company edges use cause_node_id from allowed_effect_nodes and set factor_unit equal to that node's unit.",
                "Model periods are QUARTERS. For every annual disclosed/derived sensitivity, divide by quarters_per_year in the formula so a persistent four-quarter shock sums to the annual effect. A price pass-through slope (e.g., Brent -> jet fuel) is per-quarter/contemporaneous and should not be divided by 4 unless applied to annual flow.",
                "Use ONLY input names declared in inputs plus the exact physical constants listed. Do not invent constants such as percent_per_fraction.",
                "Every non-assumption input value (low/base/high) must appear in cited evidence text (scale-aware); assumptions are allowed ONLY for method E with assumption=true and reason.",
                "For method C empirical, set formula to convert the deterministic regression slope to edge units using allowed constants (e.g., 'slope * gallons_per_barrel'), include evidence IDs for both FRED series, and set base_regime/threshold only if justified; causal_status must remain not established by statistics.",
                "For method D benchmark, benchmark.values must contain peer values supported by cited evidence.",
                (
                    "For a material exposure where supplied evidence supports direction/mechanism but not a precise coefficient, you may propose method E "
                    "with a wide explicit assumption range (assumption=true, low/base/high, basis/uncertainty/limitations/missing_information/falsifier) "
                    "anchored to disclosed scale or peer evidence; label it explicitly as an assumption, not a fact. Refuse with method F when even the "
                    "mechanism/direction is unsupported."
                ),
                "Do not use a company's own revenue/cost as a causal factor for itself; use external/shared factors or explicit operating drivers from allowed_effect_nodes.",
                "Method F must use a valid existing_factor_id or cause_factor_key, an allowed effect_node, no formula/inputs, and explicit missing_information.",
                "You MUST use allowed_effect_nodes exactly. Do not invent effect nodes. You MUST reuse existing_shared_factors exactly via existing_factor_id. If allowed_effect_nodes or existing_shared_factors are present, do not say they are missing.",
                "Sensitivity magnitudes must be non-negative; put economic sign ONLY in the direction field (e.g., use formula 'one' with direction 'negative' for cost->profit).",
                "CHAINING: when a driver node (operating margin, fuel expense, etc.) also flows to a financial-line node in allowed_effect_nodes, include the follow-on edge with cause_node_id equal to the driver node id, factor_unit equal to that driver node's unit, and a positive magnitude (direction negative for cost->profit).",
                "LEVEL/FLOW: FX->margin percentage-point or price->price pass-through edges are level/rate relationships and must NOT be divided by quarters_per_year. Only annual monetary flow disclosures (annual earnings/expense amounts) are divided by quarters_per_year; a follow-on margin->profit edge uses quarterly revenue (annual revenue / 4 / 100 per percentage point).",
                "Where comparable peer operating metrics are present in peer_financial_metric evidence, evaluate method D benchmark as a reasonableness range if it adds information.",
                (
                    "ASSESS MULTIPLE MATERIAL DRIVERS: evaluate up to 5 distinct material factor/effect pairs supported by the company's business model, evidence and active factors; "
                    "do not stop after finding one convenient dependency. Return one entry per assessed driver as a dependency or refusal, and state the method attempted "
                    "(A direct disclosed sensitivity, B derived from disclosed operating data, C empirical historical relationship, D comparable benchmark, E explicit assumption range, "
                    "F qualitative only) in priority order. Do not force a quantitative coefficient when evidence is insufficient."
                ),
                "Method C empirical transform must be 'differences' or 'levels' (or frequency 'quarterly' with transform containing 'differences'); lag_candidates and sample bounds are deterministic inputs; formula converts regression slope to edge units with allowed constants.",
            ],
            "resolved_factors": [
                {key: value for key, value in row.items() if key != "evidence_ids"} for row in resolved_factor_rows
            ],
            "unresolved_material_candidates": unresolved_candidates,
            "evidence": _evidence_context(company_evidence, max_chars=1000, max_items=24),
            "series_available_for_empirical": _series_context(series),
            "research_plan_summary": {
                "assessment": research_plan.get("plan", {}).get("assessment", {}),
                "requests": [{"route": req.get("source_route"), "reason": req.get("reason"), "status": req.get("status")} for req in research_plan.get("ledger", [])],
            },
        }
        resolved_instruction = ""
        if resolved_factor_rows:
            resolved_ids = [str(row.get("factor_id")) for row in resolved_factor_rows if row.get("factor_id")]
            context["important_constraints"].append(
                "RESOLVED FACTORS: the factors in resolved_factors are already resolved quantitatively by deterministic "
                "disclosed-sensitivity extraction and will be prepended by the deterministic engine. Do NOT re-propose them "
                "(no dependency, refusal or assumption range for a resolved factor); their disclosed-sensitivity excerpts "
                "have been filtered from the evidence. Propose only for unresolved_material_candidates and other "
                "unresolved material exposures supported by the remaining evidence."
            )
            resolved_instruction = f" Factors already resolved quantitatively (do not re-propose): {', '.join(resolved_ids)}. Focus only on unresolved material exposures."
        fallback_instruction = (
            " This is a method-E explicit-assumption fallback pass. Return wide quantitative dependencies for each distinct material exposure supported by a plausible mechanism and evidence "
            "(normally 2-3, up to 5; do not stop at one convenient dependency), using the exact method E label from METHOD_LABELS, assumption=true, low/base/high, reason/basis, uncertainty, "
            "limitations, missing_information and falsifier. First reuse exact existing_shared_factors IDs that are economically relevant (for example commodity/input prices, FX, rates, tariff, "
            "semiconductor capex/utilization, enterprise demand); create a new factor only when no shared factor is plausibly relevant. Cite company-scale fact evidence (revenue/operating income/operating expense) "
            "plus shared-factor/business evidence. Label every edge as a wide assumption range, never as a disclosed fact or precise elasticity. Include method-F refusals for drivers that are material but lack a defensible mechanism; "
            "do not return only refusals when existing shared factors plausibly transmit to the business."
            if assumption_fallback
            else ""
        )
        user = (
            f"Propose quantitatively grounded dependencies for {company.get('name', company_id)} ({company_id}) using the evidence below. "
            f"Prioritize directly disclosed sensitivities and deterministic derivations; use empirical/comparable/assumption methods only where justified; explicitly refuse unsupported exposures with method F."
            f"{resolved_instruction}{fallback_instruction} "
            f"Return JSON resembling {json.dumps(schema)}. Keep at most 5 quantitative dependencies + 2 refusals; be concise. Context:\n{json.dumps(context, ensure_ascii=False)[:36000]}"
        )
        payload, call_record = _chat_json(
            ai_client,
            f"estimation_planner:{company_id}",
            ESTIMATION_PLANNER_PROMPT,
            user,
            max_output_tokens=5000,
            prompt_version=f"{ESTIMATION_PLANNER_PROMPT_VERSION}:{'assumption_fallback' if assumption_fallback else 'standard'}",
            validate=_validate_estimation_payload,
            cacheable=_estimation_payload_cacheable,
        )
        mode = "live"
    if payload is None:
        return {
            "company_id": company_id,
            "mode": mode,
            "payload": {"dependencies": [], "refusals": [], "additional_research_needed": []},
            "call": call_record.to_dict(),
            "evidence_considered": len(evidence),
        }
    # Normalize refusal entries into method-F dependency proposals if they are not already present.
    normalized = json.loads(json.dumps(payload))
    dependencies = normalized.get("dependencies") if isinstance(normalized.get("dependencies"), list) else []
    refusals = normalized.get("refusals") if isinstance(normalized.get("refusals"), list) else []
    existing_ids = {str(item.get("dependency_id")) for item in dependencies if isinstance(item, dict)}
    for refusal in refusals:
        if not isinstance(refusal, dict):
            continue
        rid = str(refusal.get("dependency_id") or "refusal")
        if rid in existing_ids:
            continue
        dependencies.append(
            {
                "dependency_id": rid,
                "existing_factor_id": refusal.get("existing_factor_id"),
                "cause_factor_key": refusal.get("cause_factor_key"),
                "cause_node_id": refusal.get("cause_node_id"),
                "factor_name": refusal.get("factor_name"),
                "effect_node": refusal.get("effect_node"),
                "effect_unit": refusal.get("effect_unit"),
                "financial_line": refusal.get("financial_line"),
                "mechanism": refusal.get("mechanism") or "Unsupported exposure",
                "direction": refusal.get("direction", "negative"),
                "estimation_method": "F_qualitative_only",
                "evidence_ids": refusal.get("evidence_ids", []),
                "refusal_reason": refusal.get("refusal_reason", "Insufficient evidence for quantitative estimate"),
                "missing_information": refusal.get("missing_information", []),
                "limitations": refusal.get("limitations", []),
                "confidence": "low",
                "materiality": refusal.get("materiality", {}),
                "uncertainty": refusal.get("uncertainty", {}),
            }
        )
    normalized["dependencies"] = dependencies[:10]
    normalized["refusals"] = refusals[:4]
    return {
        "company_id": company_id,
        "mode": mode,
        "payload": normalized,
        "call": call_record.to_dict(),
        "evidence_considered": len(evidence),
    }
