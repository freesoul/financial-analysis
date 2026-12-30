"""AI forecasting-assumption proposals with deterministic provenance/evidence validation."""

# ruff: noqa: E501
# pylint: disable=line-too-long

# pylint: disable=duplicate-code

from __future__ import annotations

import json
import re
from pathlib import Path

from ..company.ai import OpenAIClient, call_chat_json, result_cache_allowed_for
from ..company.prompt_context import dedupe_evidence
from ..errors import ProviderError, ValidationError
from .archetypes import profile_canonical_archetype, resolve_valuation_family
from .forecasting import SUPPORTED_ASSUMPTION_METRICS, validate_ai_forecast_proposal

FORECAST_PLANNER_PROMPT_VERSION = "forecast_planner_v1"
FORECAST_PLANNER_REPAIR_PROMPT_VERSION = "forecast_planner_repair_v1"


def _validate_forecast_payload(payload: dict) -> None:
    """Structural validator enabling validated result-cache reuse for ``forecast_planner``.

    :func:`validate_ai_forecast_proposal` remains authoritative downstream (partial acceptance
    of individual assumptions is preserved); this only rejects payloads whose shape cannot be a
    forecast proposal, so a stale/invalid cache entry is re-requested instead of used unvalidated.
    """
    if not isinstance(payload, dict):
        raise ValidationError("forecast payload must be a JSON object")
    for key in ("assumptions", "forecasting_requirements", "missing_information"):
        if key in payload and not isinstance(payload.get(key), list):
            raise ValidationError(f"forecast payload {key} must be a list")
    assumptions = payload.get("assumptions")
    if isinstance(assumptions, list) and any(not isinstance(item, dict) for item in assumptions):
        raise ValidationError("forecast payload assumptions items must be objects")


def _forecast_payload_cacheable(payload: dict) -> bool:
    """Cacheable forecast output: at least one assumption (empty/placeholder payloads are not persisted)."""
    if not isinstance(payload, dict):
        return False
    assumptions = payload.get("assumptions")
    return isinstance(assumptions, list) and len(assumptions) > 0


FORECAST_SYSTEM_PROMPT = (
    "You are a skeptical equity research forecasting assistant. Propose company-specific forecasting requirements and assumptions grounded in "
    "the supplied evidence and historical actuals. All arithmetic and valuation calculations are deterministic and performed outside this call. "
    "Never invent guidance, disclosures or evidence IDs. Clearly label every assumption as historical_observation, management_guidance, "
    "independent_forecast, empirical_estimate or scenario_assumption. Anchor forecasts to historical statements, guidance, competitive "
    "position, capital allocation, sector cycle, macro scenarios, quantitative dependencies and investment/capacity constraints. "
    "Provide uncertainty and missing information. Return only valid JSON."
)


def build_valuation_evidence(
    company_inputs: dict,
    *,
    research_evidence: list[dict] | None = None,
    valuation_evidence: list[dict] | None = None,
) -> list[dict]:
    """Build a unified evidence register from SEC valuation facts, research evidence and acquired excerpts."""
    records = []
    for cid, company in company_inputs.get("companies", {}).items():
        facts = company.get("facts", {})
        source_url = (company.get("source_urls") or {}).get("companyfacts", "")
        digest = (company.get("source_digests") or {}).get("companyfacts_sha256", "")
        retrieved = company.get("retrieved_at", "")
        for metric, fact in facts.items():
            eid = f"VAL_FACT_{cid.upper()}_{metric.upper()}"
            text = (
                f"{company.get('entity_name')} {fact.get('form')} period ending {fact.get('period_end')} filed {fact.get('filed')}: "
                f"{metric} = {fact.get('value_m'):,.3f} {company.get('unit')} (tag {fact.get('original_tag')}, accession {fact.get('accession')})."
            )
            records.append(
                {
                    "evidence_id": eid,
                    "company_id": cid,
                    "kind": "sec_company_fact",
                    "provider": "SEC EDGAR",
                    "publisher": f"SEC EDGAR / {company.get('entity_name')}",
                    "source_url": source_url,
                    "locator": f"companyfacts {fact.get('original_tag')} period {fact.get('period_end')} form {fact.get('form')} accession {fact.get('accession')}",
                    "available_at": str(fact.get("filed", "")),
                    "retrieved_at": retrieved,
                    "sha256": digest,
                    "rights": "SEC public XBRL company facts; normalized to reporting-currency millions",
                    "text": text,
                    "metadata": {"metric": metric, "numeric_use_allowed": True, "company_inputs_derived": True},
                }
            )
        # Add company-specific valuation evidence excerpts (e.g. AFFO/NOI/capex notes).
        for extra in company.get("extra_evidence", []) or []:
            records.append(extra)
    existing_ids = {record["evidence_id"] for record in records}
    for record in valuation_evidence or []:
        if record.get("evidence_id") not in existing_ids:
            records.append(record)
            existing_ids.add(record["evidence_id"])
    for record in research_evidence or []:
        if record.get("company_id") in {"xom", "dal", "tsmc", "ferrari", "salesforce"} and record.get("evidence_id") not in existing_ids:
            records.append(record)
            existing_ids.add(record["evidence_id"])
    msft_excerpt_path = Path("fixtures/real/msft_10k_fy2026_excerpt.htm")
    if "microsoft" in company_inputs.get("companies", {}) and "VAL_MSFT_10K_EXCERPT" not in existing_ids and msft_excerpt_path.exists():
        raw = msft_excerpt_path.read_text(encoding="utf-8", errors="replace")
        text = re.sub(r"(?is)<script.*?</script>|<style.*?</style>", " ", raw)
        text = re.sub(r"(?is)<[^>]+>", " ", text)
        text = re.sub(r"\s+", " ", text).strip()
        records.append(
            {
                "evidence_id": "VAL_MSFT_10K_EXCERPT",
                "company_id": "microsoft",
                "kind": "filing_excerpt",
                "provider": "SEC EDGAR",
                "publisher": "SEC EDGAR / Microsoft",
                "source_url": "fixtures/real/msft_10k_fy2026_excerpt.htm",
                "locator": "FY2026 10-K excerpt",
                "available_at": "2026-07-29",
                "retrieved_at": "2026-12-22T00:00:00Z",
                "sha256": "",
                "rights": "SEC public filing excerpt",
                "text": text[:6000],
                "metadata": {"numeric_use_allowed": True},
            }
        )
    return records


def propose_forecast_assumptions(
    ai_client: OpenAIClient | None,
    *,
    company_id: str,
    profile: dict,
    evidence: list[dict],
    dependencies_summary: dict | None = None,
    horizon: int = 5,
    snapshot: dict | None = None,
    compact: bool = False,
    guidance_hints: dict | None = None,
) -> dict:
    """Ask AI (or replay snapshot) for forecast requirements/assumptions, then validate deterministically."""
    if snapshot is not None:
        payload = json.loads(json.dumps(snapshot))
        call = {"role": f"forecast_planner:{company_id}", "ok": True, "error": "replayed_from_snapshot"}
        mode = "recorded_snapshot"
    elif ai_client is None:
        return {
            "company_id": company_id,
            "mode": "offline_no_ai",
            "payload": {"assumptions": [], "forecasting_requirements": [], "missing_information": []},
            "call": {"role": f"forecast_planner:{company_id}", "ok": False, "error": "ai_client_not_available"},
            "validation": {"accepted": [], "rejected": [], "warnings": []},
        }
    else:
        evidence_by_id = {record["evidence_id"]: record for record in evidence}
        company_evidence = [record for record in evidence if record.get("company_id") in (company_id, "global")]
        # Prefer filing/evidence excerpts, then selected fact records, keeping context compact.
        priority = {
            "filing_excerpt": 0,
            "earnings_release_excerpt": 1,
            "news_headline": 2,
            "shared_condition_event": 3,
            "shared_condition": 4,
            "peer_financial_metric": 5,
            "market_profile_observation": 6,
            "sec_company_fact_history": 7,
        }
        excerpts = sorted([record for record in company_evidence if record.get("kind") not in {"sec_company_fact", "sec_company_fact_history"}], key=lambda record: priority.get(record.get("kind"), 9))
        facts = [record for record in company_evidence if record.get("kind") == "sec_company_fact"]
        selected = (excerpts[:10] + facts[:14])[:22]
        # Guarantee material guidance/outlook evidence reaches the forecast planner even if the excerpt
        # budget is consumed by higher-priority kinds (e.g. Adobe FY2027 operating-cash-flow target).
        selected_ids = {r.get("evidence_id") for r in selected}
        guidance_terms = ("guidance", "outlook", "expects", "expect", "target", "full year", "full-year", "reaffirm", "operating cash flow")
        guidance_extra = [r for r in company_evidence if r.get("evidence_id") not in selected_ids and any(t in str(r.get("text") or "").lower() for t in guidance_terms)][:6]
        selected = dedupe_evidence(selected + guidance_extra)
        sanitized_profile = {key: value for key, value in (profile or {}).items() if key not in {"price", "market_cap", "market_price", "market_cap_provider", "market_source"}}
        # WP3: specialized parameters belong to their validated input contracts,
        # not the generic operating forecast. Tell the proposer the canonical
        # routing so it cannot smuggle e.g. insurer parameters for a managed-care
        # issuer or guidance AFFO/NOI as actuals for a REIT.
        canonical_archetype = profile_canonical_archetype(profile or {})
        valuation_family = resolve_valuation_family(profile or {})
        family_constraints = {
            "managed_care": "Managed care: do NOT propose P&C insurer parameters (combined ratio, reserve development, solvency), an insurer P/B template, or a standalone consolidated book/ROE multiple; managed-care inputs are scoped underwriting/services segment book values reconciled to consolidated equity after explicit eliminations, plus explicit regulated-capital inputs.",
            "reit": "REIT: guidance/outlook AFFO, FFO or NOI must be labelled management_guidance and never presented as reported actuals; actual AFFO/NOI and sourced recurring capex are separate typed contract inputs.",
            "mixed_holding": "Mixed holding/diversified: do NOT substitute consolidated operating assumptions for genuinely valued parts plus an explicit parent bridge (ownership, eliminations, parent-only debt); list missing valued parts instead.",
            "insurer": "Insurer: use insurer contract inputs only; do not relabel managed-care economics as P&C underwriting.",
        }.get(valuation_family)
        context = {
            "company_id": company_id,
            "canonical_business_archetype": canonical_archetype,
            "valuation_family": valuation_family,
            "profile": sanitized_profile,
            "evidence": [{"evidence_id": r["evidence_id"], "kind": r.get("kind"), "text": (r.get("text") or "")[:900]} for r in selected],
            "dependencies_summary": dependencies_summary or {},
            "horizon_years": horizon,
            "guidance_hints": guidance_hints or {},
            "allowed_assumption_metrics": sorted(SUPPORTED_ASSUMPTION_METRICS),
            "provenance_labels_allowed": ["historical_observation", "management_guidance", "independent_forecast", "empirical_estimate", "scenario_assumption"],
            "constraints": [
                (
                    f"Return {horizon}-year paths (or scalar broadcast) for key forecast assumptions: revenue_growth, ebit_margin, cash_tax_rate, "
                    "dep_amort_pct_revenue, capex_pct_revenue, nwc_pct_incremental_revenue; optional sbc_pct_revenue, share_dilution_pct, "
                    "terminal_growth, terminal_roi, terminal_margin; for banks return roe_path/terminal_roe/terminal_growth/payout_ratio; "
                    "for REITs return affo_multiple/noi_cap_rate/noi_growth."
                ),
                f"All numeric values must be fractions (0.10 = 10%), not percentage points; provide exactly {horizon} values for a path.",
                "Use evidence IDs supplied. Historical/management_guidance/empirical assumptions require valid evidence_ids; do not invent guidance numbers or evidence.",
                "Independent forecasts/scenario assumptions are allowed only with rationale and confidence/uncertainty; label them clearly.",
                (
                    "Every material assumption must include an economic_mechanism explaining how the company achieves it (market size/share, capacity/utilization, "
                    "pricing, competitive dynamics, capital intensity, working capital or cycle) and why it departs from history or peers where material."
                ),
                "Do not anchor assumptions to current share prices, market capitalization or external analyst targets; avoid circular market-price reasoning.",
                *([family_constraints] if family_constraints else []),
                (
                    "Be realistic and grounded in the actuals: margins/capex/tax rates should be near disclosed history unless evidence justifies a change; "
                    "capex may be elevated for AI/semiconductor capacity cycles."
                ),
                "Scenario differences should be explicit assumption labels, not probability claims.",
            ],
            "schema": {
                "company_id": company_id,
                "forecasting_requirements": [{"metric": "revenue_growth", "why_needed": "...", "evidence_gap": "...", "evidence_ids": ["ID"]}],
                "assumptions": [
                    {
                        "assumption_id": "rev_growth",
                        "metric": "revenue_growth",
                        "values": [0.1, 0.09, 0.08, 0.07, 0.06],
                        "provenance": "independent_forecast",
                        "evidence_ids": ["ID"],
                        "rationale": "why defensible",
                        "economic_mechanism": "how the economic mechanism produces this path (capacity, share, pricing, costs, capital)",
                        "confidence": "medium",
                        "uncertainty": {"low": 0.05, "high": 0.15, "basis": "..."},
                    }
                ],
                "missing_information": ["..."],
                "scenario_differences": {"bear": {"revenue_growth_shift": -0.02, "ebit_margin_shift": -0.01}, "bull": {"revenue_growth_shift": 0.02, "ebit_margin_shift": 0.01}},
                "stop_reason": "why further research not needed",
            },
        }
        if compact:
            compact_ev = [{"evidence_id": r["evidence_id"], "kind": r.get("kind"), "text": (r.get("text") or "")[:550]} for r in selected[:12]]
            compact_context = {
                "canonical_business_archetype": canonical_archetype,
                "valuation_family": valuation_family,
                "company": f"{profile.get('name', company_id)} ({profile.get('ticker', company_id)})",
                "reporting_currency": profile.get("reporting_currency"),
                "valuation_currency": profile.get("valuation_currency"),
                "horizon_years": horizon,
                "actuals": {
                    key: profile.get("actuals", {}).get(key)
                    for key in (
                        "revenue",
                        "operating_income",
                        "net_income",
                        "cash_tax_rate",
                        "depreciation_amortization",
                        "capex",
                        "capex_intangible",
                        "operating_cash_flow",
                        "cash_and_equivalents",
                        "total_debt",
                        "stockholders_equity",
                        "minority_interest",
                        "preferred_stock",
                    )
                },
                "history": (profile.get("history") or [])[-4:],
                "dependencies": dependencies_summary or {},
                "evidence": compact_ev,
            }
            example = {
                "assumptions": [
                    {
                        "assumption_id": "revenue_growth",
                        "metric": "revenue_growth",
                        "values": [0.12, 0.10, 0.08, 0.06, 0.05],
                        "provenance": "independent_forecast",
                        "evidence_ids": [compact_ev[0]["evidence_id"] if compact_ev else "ID"],
                        "rationale": "why defensible",
                        "economic_mechanism": "how the economic mechanism produces this path",
                        "confidence": "medium",
                        "uncertainty": {"low": 0.05, "high": 0.20, "basis": "range"},
                    }
                ]
            }
            user = (
                "Return ONLY valid JSON with the top-level array field 'assumptions'. Every item MUST have: "
                "'metric' exactly one of revenue_growth, ebit_margin, cash_tax_rate, dep_amort_pct_revenue, capex_pct_revenue, nwc_pct_incremental_revenue, sbc_pct_revenue, share_dilution_pct "
                "(optional terminal_growth, terminal_roi, terminal_margin); 'values' as decimal fractions with exactly "
                f"{horizon} numbers (never percentages or annual_pct); 'provenance' one of historical_observation, management_guidance, independent_forecast, empirical_estimate, scenario_assumption; "
                "'evidence_ids' drawn only from supplied evidence IDs; 'rationale'; 'economic_mechanism'; 'confidence'; 'uncertainty'. "
                "Do NOT use topic, assumption, classification, annual_pct or basis fields. Include all eight operating metrics; omit terminal metrics only if no view. "
                "Anchor to history/evidence, label independent judgments explicitly, do not use share price or analyst targets, and explain material departures through capacity/share/pricing/competition/capital mechanisms. "
                f"Context: {json.dumps(compact_context, ensure_ascii=False)[:11000]} Example schema: {json.dumps(example)}"
            )
        else:
            user = (
                f"Propose forecasting requirements and assumptions for {profile.get('name', company_id)} ({company_id}). "
                f"Return JSON matching the schema. Keep concise (at most 8 assumptions). Context:\n{json.dumps(context, ensure_ascii=False)[:24000]}"
            )
        before = ai_client.usage_summary()
        try:
            payload = call_chat_json(
                ai_client,
                f"forecast_planner:{company_id}",
                FORECAST_SYSTEM_PROMPT,
                user,
                max_output_tokens=5200,
                prompt_version=FORECAST_PLANNER_PROMPT_VERSION,
                validate=_validate_forecast_payload,
                use_result_cache=result_cache_allowed_for(ai_client),
                point_in_time_cache=True,
                cacheable=_forecast_payload_cacheable,
            )
            after = ai_client.usage_summary()
            call = {
                "role": f"forecast_planner:{company_id}",
                "ok": True,
                "input_tokens": int(after.get("input_tokens", 0)) - int(before.get("input_tokens", 0)),
                "output_tokens": int(after.get("output_tokens", 0)) - int(before.get("output_tokens", 0)),
                "estimated_cost_usd": float(after.get("estimated_cost_usd", 0.0)) - float(before.get("estimated_cost_usd", 0.0)),
                "estimated_cost_eur": float(after.get("estimated_cost_eur", 0.0)) - float(before.get("estimated_cost_eur", 0.0)),
            }
            mode = "live"
        except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
            after = ai_client.usage_summary()
            call = {
                "role": f"forecast_planner:{company_id}",
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
                "input_tokens": int(after.get("input_tokens", 0)) - int(before.get("input_tokens", 0)),
                "output_tokens": int(after.get("output_tokens", 0)) - int(before.get("output_tokens", 0)),
                "estimated_cost_usd": float(after.get("estimated_cost_usd", 0.0)) - float(before.get("estimated_cost_usd", 0.0)),
                "estimated_cost_eur": float(after.get("estimated_cost_eur", 0.0)) - float(before.get("estimated_cost_eur", 0.0)),
            }
            payload = None
            mode = "live"
    if payload is None:
        return {
            "company_id": company_id,
            "mode": mode,
            "payload": {"assumptions": [], "forecasting_requirements": [], "missing_information": []},
            "call": call,
            "validation": {"accepted": [], "rejected": [], "warnings": []},
        }
    evidence_by_id = {record["evidence_id"]: record for record in evidence}
    validation = validate_ai_forecast_proposal(payload, horizon=horizon, evidence_by_id=evidence_by_id)
    repair_call = None
    if ai_client is not None and mode == "live" and not validation["accepted"] and validation["rejected"]:
        # One concise schema-repair attempt when the model returns aliases/percentage points instead of the contract.
        repair_user = (
            "Your previous JSON failed schema validation. Return ONLY valid JSON with exact fields: "
            "assumptions: [{assumption_id, metric, values: [fractions], provenance: one of historical_observation|management_guidance|independent_forecast|empirical_estimate|scenario_assumption, "
            "evidence_ids: [supplied IDs], rationale, economic_mechanism, confidence, uncertainty}]. "
            "Do NOT use classification, annual_pct, basis or percentage points; numeric paths must be decimal fractions with exactly "
            f"{horizon} values. Allowed metrics: {sorted(SUPPORTED_ASSUMPTION_METRICS)}. "
            f"Validation errors: {json.dumps(validation['rejected'][:8])}. "
            f"Your previous payload: {json.dumps(payload)[:3500]}"
        )
        try:
            before_repair = ai_client.usage_summary()
            repaired = call_chat_json(
                ai_client,
                f"forecast_planner_repair:{company_id}",
                FORECAST_SYSTEM_PROMPT,
                repair_user,
                max_output_tokens=4500,
                prompt_version=FORECAST_PLANNER_REPAIR_PROMPT_VERSION,
                validate=_validate_forecast_payload,
                use_result_cache=result_cache_allowed_for(ai_client),
                point_in_time_cache=True,
                cacheable=_forecast_payload_cacheable,
            )
            after_repair = ai_client.usage_summary()
            repair_call = {
                "role": f"forecast_planner_repair:{company_id}",
                "ok": True,
                "input_tokens": int(after_repair.get("input_tokens", 0)) - int(before_repair.get("input_tokens", 0)),
                "output_tokens": int(after_repair.get("output_tokens", 0)) - int(before_repair.get("output_tokens", 0)),
                "estimated_cost_usd": float(after_repair.get("estimated_cost_usd", 0.0)) - float(before_repair.get("estimated_cost_usd", 0.0)),
                "estimated_cost_eur": float(after_repair.get("estimated_cost_eur", 0.0)) - float(before_repair.get("estimated_cost_eur", 0.0)),
            }
            repaired_validation = validate_ai_forecast_proposal(repaired, horizon=horizon, evidence_by_id=evidence_by_id)
            if repaired_validation["accepted"]:
                payload = repaired
                validation = repaired_validation
                mode = "live_repaired"
                for key in ("input_tokens", "output_tokens", "estimated_cost_usd", "estimated_cost_eur"):
                    call[key] = float(call.get(key, 0.0)) + float(repair_call.get(key, 0.0))
                call["repair_used"] = True
            else:
                validation["repair_rejected"] = repaired_validation.get("rejected", [])
        except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
            repair_call = {"role": f"forecast_planner_repair:{company_id}", "ok": False, "error": f"{type(exc).__name__}: {exc}"}
    return {"company_id": company_id, "mode": mode, "payload": payload, "call": call, "repair_call": repair_call, "validation": validation}
