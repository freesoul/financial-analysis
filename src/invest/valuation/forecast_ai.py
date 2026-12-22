"""AI forecasting-assumption proposals with deterministic provenance/evidence validation."""

# pylint: disable=duplicate-code

from __future__ import annotations

import json
import re
from pathlib import Path

from ..company.ai import OpenAIClient
from ..errors import ProviderError, ValidationError
from .forecasting import SUPPORTED_ASSUMPTION_METRICS, validate_ai_forecast_proposal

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
        excerpts = [record for record in company_evidence if record.get("kind") != "sec_company_fact"]
        facts = [record for record in company_evidence if record.get("kind") == "sec_company_fact"]
        selected = (excerpts[:10] + facts[:14])[:22]
        sanitized_profile = {key: value for key, value in (profile or {}).items() if key not in {"price", "market_cap", "market_price", "market_cap_provider", "market_source"}}
        context = {
            "company_id": company_id,
            "profile": sanitized_profile,
            "evidence": [{"evidence_id": r["evidence_id"], "kind": r.get("kind"), "text": (r.get("text") or "")[:900]} for r in selected],
            "dependencies_summary": dependencies_summary or {},
            "horizon_years": horizon,
            "allowed_assumption_metrics": sorted(SUPPORTED_ASSUMPTION_METRICS),
            "provenance_labels_allowed": ["historical_observation", "management_guidance", "independent_forecast", "empirical_estimate", "scenario_assumption"],
            "constraints": [
                (
                    "Return 5-year paths (or scalar broadcast) for key forecast assumptions: revenue_growth, ebit_margin, cash_tax_rate, "
                    "dep_amort_pct_revenue, capex_pct_revenue, nwc_pct_incremental_revenue; optional sbc_pct_revenue, share_dilution_pct; "
                    "for banks return roe_path/terminal_roe/terminal_growth/payout_ratio; for REITs return affo_multiple/noi_cap_rate/noi_growth."
                ),
                "All numeric values must be fractions (0.10 = 10%), not percentage points.",
                "Use evidence IDs supplied. Historical/management_guidance/empirical assumptions require valid evidence_ids; do not invent guidance numbers or evidence.",
                "Independent forecasts/scenario assumptions are allowed only with rationale and confidence/uncertainty; label them clearly.",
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
                        "confidence": "medium",
                        "uncertainty": {"low": 0.05, "high": 0.15, "basis": "..."},
                    }
                ],
                "missing_information": ["..."],
                "scenario_differences": {"bear": {"revenue_growth_shift": -0.02, "ebit_margin_shift": -0.01}, "bull": {"revenue_growth_shift": 0.02, "ebit_margin_shift": 0.01}},
                "stop_reason": "why further research not needed",
            },
        }
        user = (
            f"Propose forecasting requirements and assumptions for {profile.get('name', company_id)} ({company_id}). "
            f"Return JSON matching the schema. Keep concise (at most 8 assumptions). Context:\n{json.dumps(context, ensure_ascii=False)[:24000]}"
        )
        before = ai_client.usage_summary()
        try:
            payload = ai_client.chat_json(f"forecast_planner:{company_id}", FORECAST_SYSTEM_PROMPT, user, max_output_tokens=4200)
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
    return {"company_id": company_id, "mode": mode, "payload": payload, "call": call, "validation": validation}
