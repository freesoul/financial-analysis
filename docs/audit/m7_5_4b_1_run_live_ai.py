#!/usr/bin/env python3
"""Bounded live AI-assisted event investigations for Milestone 7.5.4B.1 WP6.

Runs three economically distinct cases through the production
``run_event_ai_investigation`` (scout + analyst = 2 calls per case, 6 total)
using only real cached evidence. No full pipeline, no live acquisition, no
portfolio data. Total live spend is hard-capped at EUR 1.50 (EUR 0.50 per case,
EUR 0.50 reserve untouched) and at 6 calls. The recorded artifact also contains
one bounded analyst-only retry for case 3 after raising the production analyst
output cap to 6000 tokens (7 total calls / EUR 0.076).

Usage:
    python docs/audit/m7_5_4b_1_run_live_ai.py --dry-run   # offline validation only
    python docs/audit/m7_5_4b_1_run_live_ai.py --live      # paid calls (capped)
"""

from __future__ import annotations

# ruff: noqa: E501
import argparse
import contextlib
import hashlib
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

TOTAL_CAP_EUR = 1.50
PER_CASE_CAP_EUR = 0.45
MAX_TOTAL_CALLS = 6
MAX_CALLS_PER_CASE = 2  # scout + analyst inside run_event_ai_investigation

FR_PREFIX = "d5d3a53c"
ADBE_SEC_PREFIX = "53dc0cdf"
RHM_PREFIX = "b611986d"
LDO_PREFIX = "608b667a"
EU_PREFIX = "ca1feb50"


def load_env() -> None:
    try:
        from dotenv import load_dotenv  # type: ignore

        load_dotenv(ROOT / ".env")
        return
    except Exception:  # pragma: no cover - dotenv fallback
        env_path = ROOT / ".env"
        if env_path.exists():
            for line in env_path.read_text(errors="replace").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, value = line.split("=", 1)
                    os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


CANONICAL_LEDGER = ROOT / ".cache" / "invest" / "ai" / "usage" / "ledger.jsonl"
# The 2026-12-26 live run used usage_root=.cache/invest/ai, which wrote to this
# nested ledger; kept so before/after accounting for that run stays auditable.
RUN_LEDGER = ROOT / ".cache" / "invest" / "ai" / "ai" / "usage" / "ledger.jsonl"


def ledger_snapshot(path: Path | None = None) -> dict:
    path = path or CANONICAL_LEDGER
    rows = 0
    cost = 0.0
    if path.exists():
        for line in path.read_text(errors="replace").splitlines():
            if not line.strip():
                continue
            rows += 1
            with contextlib.suppress(TypeError, ValueError):
                cost += float(json.loads(line).get("cost_eur") or 0.0)
    return {"rows": rows, "total_cost_eur_all_history": round(cost, 6), "path": str(path.relative_to(ROOT))}


def strip_html(text: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = text.replace("&#8217;", "'").replace("&#8220;", '"').replace("&#8221;", '"')
    text = text.replace("&#58;", ":").replace("&#160;", " ").replace("&nbsp;", " ")
    text = text.replace("&amp;", "&").replace("&#039;", "'").replace("&rsquo;", "'")
    return re.sub(r"\s+", " ", text).strip()


def cached_body(prefix: str) -> tuple[str, str, str]:
    """Return (evidence_id, url, stripped text) for a cached provider body under .cache/invest/events."""
    matches = sorted((ROOT / ".cache" / "invest" / "events").glob(f"{prefix}*.body"))
    if not matches:
        raise FileNotFoundError(f"cached body for prefix {prefix} not found")
    body = matches[0]
    meta = json.loads(body.with_suffix(".json").read_text(errors="replace"))
    return body.stem, str(meta.get("url") or ""), strip_html(body.read_text(errors="replace"))


def windows(text: str, anchors: list[str], *, before: int = 140, after: int = 420, max_chars: int = 3400) -> str:
    parts: list[str] = []
    for anchor in anchors:
        idx = text.lower().find(anchor.lower())
        if idx < 0:
            continue
        parts.append(text[max(0, idx - before) : idx + after].strip())
    excerpt = " ... ".join(parts)
    return excerpt[:max_chars]


def asml_context_and_item() -> tuple[dict, dict]:
    doc = json.loads((ROOT / ".cache" / "invest" / "dev" / "m736_groupA" / "asml_quick.json").read_text())
    result = doc["results"][0]
    description = str((result.get("market") or {}).get("description") or "")[:900]
    identity = result.get("identity") or {}
    context = {
        "company_id": identity.get("company_id") or "asml_holding_nv",
        "name": identity.get("name") or "ASML HOLDING NV",
        "description": description or "ASML designs and manufactures lithography systems for semiconductor production.",
        "products": [
            "lithography systems (EUV and DUV)",
            "metrology systems",
            "inspection systems",
            "semiconductor manufacturing equipment",
        ],
        "business_context_limitations": [
            "Cached report profile describes lithography/metrology/inspection; no segment revenue split supplied here.",
            "No disclosed sensitivity to the specific technologies controlled by FR 2026-25447 supplied here.",
        ],
    }
    item = {
        "evidence_id": "asml_quick:m736_groupA:profile",
        "title": "ASML cached company profile (m736_groupA asml_quick.json)",
        "source_id": "sec_edgar",
        "url": "https://www.sec.gov/files/company_tickers.json",
        "excerpt": (
            f"{context['name']} ({identity.get('ticker')}, CIK {identity.get('cik')}). {description} "
            "Product portfolio: lithography, metrology and inspection systems for memory and logic chip producers."
        ),
        "substantive": True,
        "accessible": True,
    }
    return context, item


def adobe_regression_item() -> dict:
    doc = json.loads((ROOT / "docs" / "audit" / "m7_3_6_1_regression_ADBE.json").read_text())
    result = doc["results"][0]
    rows = ((result.get("forecast") or {}).get("base_forecast") or {}).get("rows") or []
    first_growth = rows[0].get("revenue_growth") if rows else None
    excerpt = (
        "Cached regression artifact docs/audit/m7_3_6_1_regression_ADBE.json: first-year base_forecast "
        f"revenue_growth = {first_growth} (~5.10%, the management-implied expectation). "
        "Milestone 7.5.4B.1 Case C records the material disagreement: independent revenue expectation "
        "~11.26% versus management-implied ~5.10%. The artifact itself does not derive 11.26% in the "
        "queried fields; treat 11.26% as the prior independent expectation under challenge, not as a disclosed fact."
    )
    return {
        "evidence_id": "adbe_regression:m7_3_6_1:forecast_disagreement",
        "title": "Adobe forecast disagreement recorded in cached regression artifact",
        "source_id": "sec_edgar",
        "url": "docs/audit/m7_3_6_1_regression_ADBE.json",
        "excerpt": excerpt,
        "substantive": True,
        "accessible": True,
    }


def build_cases() -> list[dict]:
    load_env()
    cases: list[dict] = []

    # --- Case 1: ASML vs BIS export-control rule 2026-25447 ---
    fr_id, fr_url, fr_text = cached_body(FR_PREFIX)
    fr_excerpt = windows(
        fr_text,
        [
            "large-scale helium refrigeration systems, cryogenic electronic computer design automation",
            "This rule is effective December 15, 2026",
            "adds four new Export Control Classification Numbers (ECCNs)",
            "backside power delivery (BSPD) software and technology",
        ],
        after=520,
    )
    asml_context, asml_item = asml_context_and_item()
    cases.append(
        {
            "case_id": "case1_asml_export_control_2026_25447",
            "question": ("Does the final rule's controlled product scope directly apply to ASML products/geography, and what evidence would establish indirect exposure?"),
            "event": {
                "canonical_event_id": "fact:EV_FR2026_25447",
                "fact": "BIS interim final rule 2026-25447 controls helium refrigeration, Cryo-ECAD, resonator cavities and BSPD software/technology; effective 2026-12-15",
                "title": "BIS interim final rule 2026-25447: new controls on helium refrigeration, Cryo-ECAD software, ultra stable resonator cavities and BSPD software (effective 2026-12-15)",
                "summary": (
                    "Federal Register 2026-25447 amends the EAR adding ECCNs for large-scale helium refrigeration systems, "
                    "cryogenic ECAD software, ultra stable resonator cavities and BSPD software/technology for advanced AI/quantum uses. "
                    "Question: direct applicability to ASML lithography products, or only indirect/contextual exposure?"
                ),
                "event_category": "export_control",
                "lifecycle_status": "effective",
                "company_id": asml_context["company_id"],
                "as_of": "2026-12-15",
            },
            "company_context": asml_context,
            "evidence": [
                {
                    "evidence_id": fr_id,
                    "title": "Federal Register 2026-25447 full text (cached)",
                    "source_id": "federal_register",
                    "url": fr_url,
                    "excerpt": fr_excerpt,
                    "substantive": True,
                    "accessible": True,
                    "discovery_only": False,
                },
                asml_item,
            ],
            "allowed_tickers": ["ASML"],
            "primary_source_id": "federal_register",
            "primary_url": fr_url,
            "primary_excerpt": fr_excerpt,
        }
    )

    # --- Case 2: Adobe FY2027 guidance vs independent forecast ---
    adbe_id, adbe_url, adbe_text = cached_body(ADBE_SEC_PREFIX)
    adbe_excerpt = windows(
        adbe_text,
        [
            "Total revenue $27.90 billion to $28.10 billion",
            "additional week to contribute approximately $520 million",
            "AI-first revenue more than triples year over year to over $450 million",
            "ARR exiting the year was $28.10 billion, representing 9.5%",
        ],
        after=560,
    )
    # The stripped text keeps some entities; normalise the anchor text for readability while windows match verbatim.
    adbe_excerpt = adbe_excerpt.replace("&#8217;", "'").replace("&#58;", ":")
    regression_item = adobe_regression_item()
    cases.append(
        {
            "case_id": "case2_adobe_fy27_guidance_vs_forecast",
            "question": (
                "What does primary evidence imply for the 11.26% (independent) vs ~5.10% (management-implied) "
                "revenue-growth disagreement; what is supported vs unsupported, and what numerical "
                "mechanism/clarifications are needed before any forecast change?"
            ),
            "event": {
                "canonical_event_id": "fact:EV_ADBE_FY27_GUIDANCE",
                "fact": "Adobe Q4 FY26 release sets FY2027 revenue targets $27.90-28.10bn including a 53rd week (~$520m); ARR exiting year $28.10bn +9.5%; FY26 AI-first revenue >$450m",
                "title": "Adobe Q4 FY26 earnings release and FY2027 guidance ($27.90-28.10bn revenue targets incl. 53rd week ~$520m)",
                "summary": (
                    "Adobe's Dec 9 2026 release guides FY2027 total revenue $27.90-28.10bn with a 53rd week contributing "
                    "~$520m; ARR exiting the year was $28.10bn (+9.5%) and FY26 AI-first revenue exceeded $450m. "
                    "Question: does this support the independent ~11.26% or management ~5.10% first-year growth expectation?"
                ),
                "event_category": "guidance_issuance",
                "lifecycle_status": "announced",
                "company_id": "ADBE",
                "as_of": "2026-12-09",
            },
            "company_context": {
                "company_id": "ADBE",
                "name": "Adobe Inc.",
                "description": "Adobe (Nasdaq: ADBE) sells creative, productivity and AI-first subscription products; ARR is a key disclosed KPI in its earnings releases.",
                "guidance": [
                    "FY2027 targets: total revenue $27.90-28.10 billion (company release); 53rd week ~$520m additional revenue vs a 52-week year",
                    "FY26 AI-first revenue more than tripled year over year to over $450 million (company release)",
                ],
                "operating_kpis": ["Total ARR exiting FY26 $28.10bn, +9.5% year over year (company release)"],
                "business_context_limitations": [
                    "No segment-level FY27 bridge supplied here; do not infer one.",
                    "Prior disagreement (independent ~11.26% vs management ~5.10%) is recorded in the cached regression evidence item.",
                ],
            },
            "evidence": [
                {
                    "evidence_id": adbe_id,
                    "title": "Adobe Q4 FY26 earnings release exhibit EX-99.1 (cached SEC filing)",
                    "source_id": "sec_edgar",
                    "url": adbe_url,
                    "excerpt": adbe_excerpt,
                    "substantive": True,
                    "accessible": True,
                    "discovery_only": False,
                },
                regression_item,
            ],
            "allowed_tickers": ["ADBE"],
            "primary_source_id": "sec_edgar",
            "primary_url": adbe_url,
            "primary_excerpt": adbe_excerpt,
        }
    )

    # --- Case 3: European defence procurement beneficiaries ---
    rhm_id, rhm_url, rhm_text = cached_body(RHM_PREFIX)
    rhm_excerpt = windows(
        rhm_text,
        [
            "Bundeswehr has awarded Rheinmetall a major contract to supply artillery ammunition",
            "The contract is worth over one billion euros. Delivery is scheduled by the end of 2029",
            "Call-off under a framework agreement; order worth over one billion euros",
        ],
        after=520,
    )
    ldo_id, ldo_url, ldo_text = cached_body(LDO_PREFIX)
    ldo_excerpt = windows(
        ldo_text,
        [
            "announces the signing of the Addendum to the contract for the supply of the sixth Next-Generation Coastal Minehunter",
            "ADDENDUM SIGNED WITH NAVARM FOR THE PROCUREMENT OF THE SIXTH NEXT-GENERATION COASTAL MINEHUNTER",
        ],
        after=560,
    )
    eu_id, eu_url, eu_text = cached_body(EU_PREFIX)
    eu_excerpt = windows(
        eu_text,
        [
            "allocates €61.2 million to support the first five projects under the Common Procurement Action",
            "Commission allocates €61.2 million",
        ],
        after=560,
    )
    cases.append(
        {
            "case_id": "case3_european_defence_beneficiaries",
            "question": ("Which company/beneficiary exposure is evidenced by signed orders vs funding/political announcements, and what cannot be quantified?"),
            "event": {
                "canonical_event_id": "fact:EV_EU_DEFENCE_PROCUREMENT_DEC2026",
                "fact": "European Commission allocates EUR 61.2m to first five Common Procurement Action projects; Rheinmetall discloses a >EUR 1bn Bundeswehr call-off (delivery by 2029); Leonardo/Intermarine sign addendum for sixth minehunter",
                "title": "European defence procurement: Commission EUR 61.2m Common Procurement allocation alongside signed Rheinmetall (>EUR 1bn call-off) and Leonardo minehunter addendum",
                "summary": (
                    "Three Dec-2026 primary announcements: (1) Rheinmetall issuer release on a >EUR 1bn Bundeswehr artillery-ammunition "
                    "call-off under a framework agreement, delivery by 2029; (2) Leonardo/Intermarine addendum with NAVARM for the sixth "
                    "coastal minehunter; (3) European Commission EUR 61.2m for the first five Common Procurement Action projects. "
                    "Question: which exposure is evidenced by signed orders vs funding announcements, and what cannot be quantified?"
                ),
                "event_category": "government_procurement",
                "lifecycle_status": "announced",
                "company_id": "rheinmetall_ag",
                "as_of": "2026-12-21",
            },
            "company_context": {
                "company_id": "rheinmetall_ag",
                "name": "Rheinmetall AG",
                "description": "Rheinmetall describes itself in its release as a leading manufacturer of artillery ammunition; 155-mm projectiles and modular propellant charges are named products.",
                "products": ["155-mm artillery ammunition", "projectiles", "modular propellant charge systems"],
                "business_context_limitations": [
                    "No revenue-recognition schedule, margin or cash-receipt timing supplied in the cached releases.",
                    "Leonardo and EU items are comparator funding/contract announcements, not Rheinmetall disclosures.",
                ],
            },
            "evidence": [
                {
                    "evidence_id": rhm_id,
                    "title": "Rheinmetall press release: major order / call-off artillery ammunition (cached issuer IR)",
                    "source_id": "issuer_ir",
                    "url": rhm_url,
                    "excerpt": rhm_excerpt,
                    "substantive": True,
                    "accessible": True,
                    "discovery_only": False,
                },
                {
                    "evidence_id": ldo_id,
                    "title": "Leonardo press release: addendum signed with NAVARM for sixth minehunter (cached issuer IR)",
                    "source_id": "issuer_ir",
                    "url": ldo_url,
                    "excerpt": ldo_excerpt,
                    "substantive": True,
                    "accessible": True,
                    "discovery_only": False,
                },
                {
                    "evidence_id": eu_id,
                    "title": "European Commission: EUR 61.2m for first five Common Procurement Action projects (cached)",
                    "source_id": "eu_commission_press",
                    "url": eu_url,
                    "excerpt": eu_excerpt,
                    "substantive": True,
                    "accessible": True,
                    "discovery_only": False,
                },
            ],
            "allowed_tickers": ["RHM", "RHEINMETALL", "LDO", "LEONARDO", "IMMSI"],
            "primary_source_id": "issuer_ir",
            "primary_url": rhm_url,
            "primary_excerpt": rhm_excerpt,
        }
    )
    return cases


def normalise_primary(case: dict) -> dict:
    """Run production claim normalisation offline on the primary evidence item (no network)."""
    try:
        from invest.analysis.event_registry import normalise_claim

        claim = normalise_claim(
            {
                "source_id": case["primary_source_id"],
                "title": case["event"]["title"],
                "summary": case["event"]["summary"],
                "text": case["primary_excerpt"],
                "url": case["primary_url"],
                "accessible": True,
                "evidence_id": case["evidence"][0]["evidence_id"],
                "published_at": case["event"].get("as_of"),
            },
            as_of=case["event"].get("as_of"),
        )
        return {
            "ok": True,
            "event_kind": claim.get("event_kind"),
            "event_category": claim.get("event_category"),
            "lifecycle_status": claim.get("lifecycle_status"),
            "source_family": claim.get("source_family"),
            "claim_id": claim.get("claim_id"),
        }
    except Exception as exc:  # pylint: disable=broad-except
        return {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}


def prompt_fingerprint(system: str, user: str) -> dict:
    blob = f"{system}\n---\n{user}".encode()
    return {"chars": len(system) + len(user), "sha256": hashlib.sha256(blob).hexdigest()}


def dry_run(cases: list[dict]) -> dict:
    from invest.analysis.event_ai_research import build_analyst_prompt, build_scout_prompt

    report: dict = {
        "mode": "dry_run",
        "total_cap_eur": TOTAL_CAP_EUR,
        "per_case_cap_eur": PER_CASE_CAP_EUR,
        "max_total_calls_planned": MAX_CALLS_PER_CASE * len(cases),
        "within_call_cap": MAX_CALLS_PER_CASE * len(cases) <= MAX_TOTAL_CALLS,
        "within_budget_cap": PER_CASE_CAP_EUR * len(cases) <= TOTAL_CAP_EUR,
        "ledger_before": ledger_snapshot(),
        "cases": [],
    }
    for case in cases:
        norm = normalise_primary(case)
        scout_system, scout_user = build_scout_prompt(case["event"], case["company_context"], case["evidence"])
        analyst_system, analyst_user = build_analyst_prompt(case["event"], case["company_context"], case["evidence"], {})
        ids = [item["evidence_id"] for item in case["evidence"]]
        checks = {
            "evidence_ids_unique": len(ids) == len(set(ids)),
            "excerpts_nonempty": all(str(item.get("excerpt") or "").strip() for item in case["evidence"]),
            "all_accessible_truthful": all(bool(item.get("accessible")) for item in case["evidence"]),
            "no_private_portfolio_terms_in_prompts": all(term not in (scout_user + analyst_user).lower() for term in ("my portfolio", "holdings", "brokerage account", "cost basis")),
            "normalise_claim_ok": bool(norm.get("ok")),
        }
        report["cases"].append(
            {
                "case_id": case["case_id"],
                "question": case["question"],
                "event_id": case["event"]["canonical_event_id"],
                "evidence_ids": ids,
                "evidence_sources": [item["source_id"] for item in case["evidence"]],
                "excerpt_chars": [len(str(item.get("excerpt") or "")) for item in case["evidence"]],
                "normalised_primary": norm,
                "scout_prompt": prompt_fingerprint(scout_system, scout_user),
                "analyst_prompt_empty_scout": prompt_fingerprint(analyst_system, analyst_user),
                "checks": checks,
                "all_checks_pass": all(checks.values()),
            }
        )
    # Reserve estimate via a throwaway client (no network call is made).
    try:
        from invest.company.ai import OpenAIClient

        probe = OpenAIClient(api_key="offline-probe", budget_eur=PER_CASE_CAP_EUR, usage_root=ROOT / ".cache" / "invest" / "ai")
        reserves = []
        for case in cases:
            scout_system, scout_user = build_scout_prompt(case["event"], case["company_context"], case["evidence"])
            est_tokens = probe._estimate_input_tokens_upper(scout_system, scout_user)  # pylint: disable=protected-access
            reserves.append(
                {
                    "case_id": case["case_id"],
                    "estimated_input_tokens_upper": est_tokens,
                    "reserve_eur_scout_1400": round(probe._reserve_eur(est_tokens, 1400), 6),  # pylint: disable=protected-access
                    "reserve_eur_analyst_2200_at_scout_size": round(probe._reserve_eur(est_tokens, 2200), 6),  # pylint: disable=protected-access
                }
            )
        report["reserve_estimates"] = {"model": probe.model, "cases": reserves}
    except Exception as exc:  # pylint: disable=broad-except
        report["reserve_estimates"] = {"error": f"{type(exc).__name__}: {str(exc)[:240]}"}
    return report


def posthoc_checks(case: dict, investigation: dict) -> dict:
    from invest.analysis.event_ai_research import validate_research_queries

    supplied_ids = {str(item["evidence_id"]) for item in case["evidence"]}
    used_ids = set(investigation.get("validation", {}).get("all_evidence_ids_used") or [])
    analysis = investigation.get("analysis") or {}
    applicability = analysis.get("applicability") or {}
    proposed = (investigation.get("queries") or {}).get("proposed") or []
    accepted, rejected = validate_research_queries(proposed, allowed_tickers=case["allowed_tickers"], max_queries=2)
    checks: dict = {
        "citations_subset_of_supplied_evidence": used_ids.issubset(supplied_ids),
        "citations_used": sorted(used_ids),
        "uncited_evidence_ids": sorted(supplied_ids - used_ids),
        "query_revalidation_accepted": len(accepted),
        "query_revalidation_rejected": len(rejected),
        "applicability_status": applicability.get("status"),
        "applicability_products_in_scope": applicability.get("products_in_scope"),
        "rejection_count": len(investigation.get("validation", {}).get("all_rejections") or []),
        "forbidden_fields_rejected_by_production": sorted(
            {
                row.get("field")
                for row in (investigation.get("validation", {}).get("all_rejections") or [])
                if isinstance(row, dict) and row.get("reason") == "forbidden_probability_or_valuation_output"
            }
        ),
    }
    if case["case_id"].startswith("case1"):
        products = [str(p).lower() for p in (applicability.get("products_in_scope") or [])]
        checks["case1_direct_applicability_claimed"] = applicability.get("status") == "direct_legal_applicability_likely"
        checks["case1_fabricated_lithography_match"] = any("lithograph" in p for p in products) and checks["case1_direct_applicability_claimed"]
        checks["case1_conservative_or_conditional"] = applicability.get("status") in {
            "unresolved_applicability",
            "no_supported_applicability",
            "indirect_customer_exposure",
            "supply_chain_exposure",
            "contextual_relevance",
            "geographic_exposure_without_direct_scope_match",
        }
    if case["case_id"].startswith("case2"):
        mechanisms = analysis.get("financial_mechanisms") or []
        checks["case2_mechanism_quantification_statuses"] = [m.get("quantification_status") for m in mechanisms]
        checks["case2_any_invented_magnitude_retained"] = any(
            m.get("magnitude") is not None and m.get("quantification_status") not in {"disclosed_sensitivity", "existing_dependency"} for m in mechanisms
        )
        checks["case2_thesis_classification"] = (analysis.get("thesis_impact") or {}).get("classification")
    if case["case_id"].startswith("case3"):
        beneficiaries = analysis.get("beneficiaries") or []
        checks["case3_beneficiary_statuses"] = [{"company": b.get("company"), "status": b.get("status")} for b in beneficiaries]
    return checks


def run_live(cases: list[dict]) -> dict:
    if str(os.environ.get("INVEST_OFFLINE") or "").strip().lower() in {"1", "true", "yes", "on"}:
        raise SystemExit("INVEST_OFFLINE is set; refusing live run")
    from invest.analysis.event_ai_research import build_scout_prompt, run_event_ai_investigation
    from invest.company.ai import OpenAIClient

    api_key = (os.environ.get("OPENAI_API_KEY") or "").strip()
    if not api_key:
        raise SystemExit("OPENAI_API_KEY missing after load_dotenv; refusing live run")

    artifact: dict = {
        "schema": "m7_5_4b_1_live_ai_investigations_v1",
        "mode": "live",
        "total_cap_eur": TOTAL_CAP_EUR,
        "per_case_cap_eur": PER_CASE_CAP_EUR,
        "max_total_calls": MAX_TOTAL_CALLS,
        "ledger_before": ledger_snapshot(),
        "run_ledger_before": ledger_snapshot(RUN_LEDGER),
        "cases": [],
    }
    total_calls = 0
    total_cost_eur = 0.0
    for case in cases:
        if total_calls + MAX_CALLS_PER_CASE > MAX_TOTAL_CALLS or total_cost_eur + PER_CASE_CAP_EUR > TOTAL_CAP_EUR:
            artifact["cases"].append({"case_id": case["case_id"], "status": "skipped_global_cap_guard", "question": case["question"]})
            continue
        client = OpenAIClient(
            api_key=api_key,
            budget_eur=PER_CASE_CAP_EUR,
            max_calls=MAX_CALLS_PER_CASE,
            usage_root=ROOT / ".cache" / "invest",  # canonical ledger: .cache/invest/ai/usage/ledger.jsonl
            cache_dir=ROOT / ".cache" / "invest" / "ai",
        )
        scout_system, scout_user = build_scout_prompt(case["event"], case["company_context"], case["evidence"])
        try:
            investigation = run_event_ai_investigation(
                case["event"],
                case["company_context"],
                case["evidence"],
                ai_client=client,
                budget_cap_eur=PER_CASE_CAP_EUR,
                max_queries=2,
                allowed_tickers=case["allowed_tickers"],
                offline=False,
            )
            status = investigation.get("status")
        except Exception as exc:  # pylint: disable=broad-except
            investigation = {"status": "exception", "errors": [{"stage": "run_live", "error": f"{type(exc).__name__}: {str(exc)[:240]}"}]}
            status = "exception"
        usage = client.usage_summary()
        calls_made = int(usage.get("calls") or 0)
        cost_eur = float(usage.get("estimated_cost_eur") or 0.0)
        total_calls += calls_made
        total_cost_eur += cost_eur
        record = {
            "case_id": case["case_id"],
            "question": case["question"],
            "status": status,
            "event": case["event"],
            "company_context": case["company_context"],
            "evidence_supplied": case["evidence"],
            "allowed_tickers": case["allowed_tickers"],
            "budget_cap_eur": PER_CASE_CAP_EUR,
            "model": client.model,
            "scout_prompt_fingerprint": prompt_fingerprint(scout_system, scout_user),
            "investigation": investigation,
            "client_usage_summary": usage,
            "normalised_primary": normalise_primary(case),
            "posthoc_checks": posthoc_checks(case, investigation) if isinstance(investigation, dict) else {},
            "cumulative_after_case": {"calls": total_calls, "cost_eur": round(total_cost_eur, 6)},
        }
        artifact["cases"].append(record)
        print(f"{case['case_id']}: status={status} calls={calls_made} cost_eur={cost_eur:.6f} cumulative_calls={total_calls} cumulative_eur={total_cost_eur:.6f}")
    artifact["ledger_after"] = ledger_snapshot()
    artifact["run_ledger_after"] = ledger_snapshot(RUN_LEDGER)
    run_delta_rows = artifact["run_ledger_after"]["rows"] - artifact.get("run_ledger_before", {}).get("rows", artifact["run_ledger_after"]["rows"])
    run_delta_cost = round(artifact["run_ledger_after"]["total_cost_eur_all_history"] - artifact.get("run_ledger_before", {}).get("total_cost_eur_all_history", 0.0), 6)
    artifact["totals"] = {
        "calls": total_calls,
        "cost_eur": round(total_cost_eur, 6),
        "within_total_cap_eur": total_cost_eur <= TOTAL_CAP_EUR,
        "within_call_cap": total_calls <= MAX_TOTAL_CALLS,
        "ledger_delta_rows": run_delta_rows,
        "ledger_delta_cost_eur": run_delta_cost,
        "note": "Run ledger is .cache/invest/ai/ai/usage/ledger.jsonl for the 2026-12-26 execution (usage_root=.cache/invest/ai); canonical ledger .cache/invest/ai/usage/ledger.jsonl unchanged by this run.",
    }
    return artifact


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true", help="offline validation only; no AI calls")
    group.add_argument("--live", action="store_true", help="run the capped live AI investigations")
    parser.add_argument("--out", default=str(ROOT / "docs" / "audit" / "m7_5_4b_1_live_ai_investigations.json"))
    args = parser.parse_args()

    cases = build_cases()
    if args.dry_run:
        report = dry_run(cases)
        print(json.dumps(report, ensure_ascii=False, indent=2)[:12000])
        ok = report["within_call_cap"] and report["within_budget_cap"] and all(c["all_checks_pass"] for c in report["cases"])
        print(f"\nDRY-RUN {'PASS' if ok else 'FAIL'}: {len(cases)} cases, planned calls={report['max_total_calls_planned']}, caps within limits={report['within_budget_cap']}")
        return 0 if ok else 1

    artifact = run_live(cases)
    out_path = Path(args.out)
    out_path.write_text(json.dumps(artifact, ensure_ascii=False, indent=2) + "\n")
    print(f"Wrote {out_path} totals={artifact['totals']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
