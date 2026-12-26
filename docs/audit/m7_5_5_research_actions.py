#!/usr/bin/env python3
"""Bounded targeted research actions for Milestone 7.5.5 checkpoints C–F.

Only public cached evidence is sent to the model. No portfolio weights, holdings,
account identifiers, private amounts or prioritization are included. Every action
is a single bounded structured call (one repair retry at most), recorded in the
private experiment directory and the normal AI usage ledger. Checkpoint cumulative
caps: C EUR 1, D EUR 2, E EUR 3, F EUR 5 (hard application cap EUR 5).

Usage:
    python docs/audit/m7_5_5_research_actions.py --offline        # validate evidence/prompts, no network/AI
    python docs/audit/m7_5_5_research_actions.py --live --checkpoint C
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "docs" / "audit"))

import m7_5_5_common as common  # noqa: E402

EXP = common.EXP
ACTIONS_DIR = EXP / "ai_actions"
CANONICAL_LEDGER = ROOT / ".cache" / "invest" / "ai" / "usage" / "ledger.jsonl"
TOTAL_APP_CAP_EUR = 5.0
CHECKPOINT_CUMULATIVE_CAPS_EUR = {"C": 1.0, "D": 2.0, "E": 3.0, "F": 5.0}
PER_ACTION_CAP_EUR = 0.50
PROMPT_VERSION = "m7_5_5_targeted_research_v1"
ROLE = "targeted_research_analyst"

SYSTEM_PROMPT = """You are a skeptical financial research analyst performing one bounded evidence-grounded research task.

Rules:
- Use ONLY the supplied evidence records. Do not use outside knowledge, forecasts from memory, or unstated facts.
- Every factual finding must cite one or more supplied evidence_ids. If the evidence does not support a point, mark it unknown or insufficient.
- Distinguish reported facts, analytical inferences, and unknowns. Never turn an inference into a fact.
- Consider counterevidence and what would falsify your conclusion.
- Do not give investment advice, price targets, buy/sell recommendations, or portfolio sizing.
- Do not assert causal claims from price movements.
- Return a single JSON object matching the requested schema exactly. Keep each statement concise and specific."""

ACTION_SPECS: list[dict[str, Any]] = [
    {
        "action_id": "C1_adbe_guidance_forecast_reconciliation",
        "checkpoint": "C",
        "ticker": "ADBE",
        "issuer_id": "Adobe Systems Inc",
        "question": "Assess whether the supplied primary evidence supports or undermines an independent FY2027 revenue growth forecast near 11.3%, separating management guidance, the disclosed 53rd-week contribution, ARR trajectory, AI-first revenue disclosure, and cash-flow quality. Identify what is established, what would falsify the independent forecast, and what remains unresolved.",
        "terms": ["guidance", "FY27", "27.90", "28.10", "520", "53-week", "additional week", "ARR", "AI-first", "subscription", "operating cash flow", "repurchase"],
        "sources": ["doc", "event"],
        "event_prefixes": ["53dc0cdf"],
        "max_output_tokens": 6000,
    },
    {
        "action_id": "C2_vici_reit_economics",
        "checkpoint": "C",
        "ticker": "VICI",
        "issuer_id": "VICI Properties Inc",
        "question": "Using the supplied primary filings/financial facts, identify the evidence for VICI's REIT economics: rental/lease revenue quality, tenant and property concentration, debt/leverage, dividends, and any disclosed FFO/AFFO or acquisition metrics. State clearly whether a conventional DCF is appropriate or whether REIT-specific inputs are required, and what remains missing.",
        "terms": ["FFO", "AFFO", "tenant", "lease", "rent", "dividend", "acquisition", "debt", "Casino", "Properties"],
        "sources": ["cache_bodies"],
        "max_output_tokens": 6000,
    },
    {
        "action_id": "C3_unh_medical_cost_trend",
        "checkpoint": "C",
        "ticker": "UNH",
        "issuer_id": "UNH",
        "question": "Using the supplied primary filing evidence and financial facts, assess the evidence on medical cost trend, utilization, medical loss ratio, membership, Medicare/ACA exposure, and management guidance. Identify what is verified and what cannot be concluded from the supplied evidence.",
        "terms": ["medical cost", "medical loss ratio", "utilization", "guidance", "membership", "Medicare", "ACA", "claims", "premium"],
        "sources": ["cache_bodies"],
        "max_output_tokens": 6000,
    },
    {
        "action_id": "D1_asml_export_customers",
        "checkpoint": "D",
        "ticker": "ASML",
        "issuer_id": "ASML",
        "question": "Critically evaluate the supplied evidence on ASML's export restrictions, China/geographic exposure, customer concentration, backlog and guidance. Separate verified facts from inferences; explain the economic transmission channels and where quantification is unsupported.",
        "terms": ["export", "China", "customer", "concentration", "backlog", "guidance", "EUV", "net sales", "restriction", "semiconductor", "controls", "controlled", "license", "quantum"],
        "sources": ["doc", "event"],
        "event_prefixes": ["d5d3a53c13cfcadddcf4bd3179a3d79d1a4708d5c9aac21bd3c64d718ba332c5", "9f0b1c40755f4ba05b14084bfc404630495b83f5586d9aaa839d514a11b4c9be"],
        "max_output_tokens": 6000,
    },
    {
        "action_id": "D2_nflx_content_obligations",
        "checkpoint": "D",
        "ticker": "NFLX",
        "issuer_id": "NFC",
        "question": "Using the supplied evidence, evaluate Netflix's content obligations, sports/rights exposure (including any live-event or World Cup claims actually evidenced), pricing and membership drivers, and guidance. Distinguish verified contractual disclosures from media speculation and identify unresolved economic applicability.",
        "terms": ["content obligation", "sports", "World Cup", "rights", "membership", "pricing", "guidance", "content amortization", "competition"],
        "sources": ["doc", "event"],
        "event_prefixes": [],
        "max_output_tokens": 6000,
    },
    {
        "action_id": "D3_ko_management_capital",
        "checkpoint": "D",
        "ticker": "KO",
        "issuer_id": "Coca-Cola",
        "question": "Using the supplied primary filing evidence and financial facts, assess Coca-Cola's management guidance, organic revenue/margin drivers, currency exposure, capital allocation (dividends/buybacks), and what evidence is missing. Do not infer guidance if absent from the supplied evidence.",
        "terms": ["guidance", "organic revenue", "operating margin", "dividend", "buyback", "repurchase", "currency", "unit case", "concentrate"],
        "sources": ["cache_bodies"],
        "max_output_tokens": 6000,
    },
    {
        "action_id": "E1_goog_valuation_gap",
        "checkpoint": "E",
        "ticker": "GOOG",
        "issuer_id": "ABEC",
        "question": "Critically examine the supplied evidence for why the independent DCF value may sit far below the observed market price. Identify which forecast assumptions are least supported (capital intensity, margins, growth, terminal value, share count), what counterevidence exists, and what would need to change for the market-implied expectations to be plausible. Do not assert the market is wrong.",
        "terms": ["capital expenditure", "property and equipment", "operating cash flow", "advertising", "cloud", "operating income", "guidance", "compute", "antitrust", "competition"],
        "sources": ["doc"],
        "include_valuation_summary": True,
        "max_output_tokens": 6000,
    },
    {
        "action_id": "E2_avgo_red_flags_allocation",
        "checkpoint": "E",
        "ticker": "AVGO",
        "issuer_id": "1YD",
        "question": "Critically assess the supplied evidence for Broadcom's customer concentration, AI/semiconductor demand durability, software mix, red-flag/governance issues and why valuation-driven allocation remains blocked. Separate verified facts, unsupported claims and missing evidence.",
        "terms": ["customer", "concentration", "AI", "backlog", "semiconductor", "software", "VMware", "guidance", "risk", "debt"],
        "sources": ["doc"],
        "max_output_tokens": 6000,
    },
]


def load_env() -> None:
    try:
        from dotenv import load_dotenv  # type: ignore

        load_dotenv(ROOT / ".env")
        return
    except Exception:  # pragma: no cover
        env_path = ROOT / ".env"
        if env_path.exists():
            for line in env_path.read_text(errors="replace").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, value = line.split("=", 1)
                    os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def strip_html(text: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    for old, new in (("&#8217;", "'"), ("&#8220;", '"'), ("&#8221;", '"'), ("&#58;", ":"), ("&#160;", " "), ("&nbsp;", " "), ("&amp;", "&"), ("&#039;", "'"), ("&rsquo;", "'"), ("&#39;", "'")):
        text = text.replace(old, new)
    return re.sub(r"\s+", " ", text).strip()


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _best_windows(text: str, terms: list[str], *, max_windows: int = 2, window_chars: int = 1100) -> list[str]:
    low_terms = [term.lower() for term in terms if term]
    if not text or not low_terms:
        return []
    lowered = text.lower()
    step = max(200, window_chars // 2)
    best: list[tuple[tuple[int, int], int, str]] = []
    for start in range(0, max(1, len(text)), step):
        window = text[start : start + window_chars]
        if not window:
            break
        lowered_window = window.lower()
        present = [term for term in low_terms if term in lowered_window]
        if not present:
            continue
        hits = sum(lowered_window.count(term) for term in present)
        best.append(((len(present), hits), start, window))
    if not best:
        return []
    best.sort(key=lambda row: row[0], reverse=True)
    chosen: list[tuple[int, str]] = []
    for _, start, window in best:
        if any(abs(start - existing_start) < window_chars // 2 for existing_start, _ in chosen):
            continue
        chosen.append((start, window))
        if len(chosen) >= max_windows:
            break
    return [window for _, window in chosen]


def _meta_date(meta: dict) -> str | None:
    for key in ("published_at", "available_at", "retrieved_at", "filing_date", "date"):
        if meta.get(key):
            return str(meta.get(key))
    return None


def collect_doc_evidence(doc: dict, terms: list[str], *, max_items: int = 7) -> list[dict]:
    evidence = doc.get("evidence")
    if not isinstance(evidence, list):
        return []
    scored = []
    for item in evidence:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "")
        low = text.lower()
        score = sum(1 for term in terms if term.lower() in low)
        if score:
            scored.append((score, len(text), item))
    scored.sort(key=lambda row: (row[0], row[1]), reverse=True)
    out = []
    for _, _, item in scored[:max_items]:
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        out.append(
            {
                "evidence_id": str(item.get("evidence_id")),
                "source": str(item.get("provider") or item.get("publisher") or "cached_document_evidence"),
                "url": item.get("source_url"),
                "date": item.get("available_at") or item.get("retrieved_at"),
                "locator": item.get("locator"),
                "text": text[:1800],
            }
        )
    return out


def collect_event_evidence(prefixes: list[str], terms: list[str], *, max_items: int = 3) -> list[dict]:
    out = []
    events_dir = ROOT / ".cache" / "invest" / "events"
    paths = []
    if prefixes:
        for prefix in prefixes:
            paths.extend(sorted(events_dir.glob(f"{prefix}*.body")))
    else:
        paths.extend(sorted(events_dir.glob("*.body")))
    seen_urls = set()
    for path in paths:
        meta_path = path.with_suffix(".json")
        meta = common.read_json(meta_path, {}) or {}
        url = str(meta.get("url") or "")
        if not url or url in seen_urls:
            continue
        if any(bad in url for bad in ("news.google.com", "bing.com", "incapsula")):
            continue
        if not prefixes and not any(host in url for host in ("sec.gov", "europa.eu", "federalregister.gov", "rheinmetall.com", "leonardo.com", "investor.", "ir.")):
            continue
        text = strip_html(path.read_text(encoding="utf-8", errors="replace"))
        if len(text) < 100:
            continue
        windows = _best_windows(text, terms, max_windows=3, window_chars=1700)
        if not windows and not prefixes:
            continue
        if not windows:
            windows = [text[:1700]]
        seen_urls.add(url)
        for idx, window in enumerate(windows):
            out.append(
                {
                    "evidence_id": f"EVENT_{path.stem[:12]}_{idx}",
                    "source": "cached_primary_event_document",
                    "url": url,
                    "date": meta.get("retrieved_at"),
                    "locator": f"cached HTTP body sha256 {meta.get('sha256') or path.stem}",
                    "text": window,
                }
            )
            if len(out) >= max_items:
                return out
    return out


def collect_cache_body_evidence(ticker: str, terms: list[str], *, max_items: int = 6) -> list[dict]:
    # Find the cache directory slug by matching analysis.json ticker when possible.
    base = ROOT / ".cache" / "invest" / "analyze"
    candidate_dirs = [base / ticker.lower()]
    if not candidate_dirs[0].exists():
        for analysis in base.glob("*/analysis.json"):
            try:
                doc = common.unwrap_analysis(common.read_json(analysis, {}))
                if str(doc.get("ticker") or "").lower() == ticker.lower():
                    candidate_dirs = [analysis.parent]
                    break
            except Exception:  # pylint: disable=broad-except
                continue
    files: list[tuple[int, Path, str, str]] = []
    for directory in candidate_dirs:
        if not directory.exists():
            continue
        for path in sorted(directory.glob("*.body")):
            if path.stat().st_size > 9_000_000 or path.stat().st_size < 300:
                continue
            meta = common.read_json(path.with_suffix(".json"), {}) or {}
            url = str(meta.get("url") or "")
            if not url:
                continue
            if any(bad in url for bad in ("companyfacts", "company_tickers", "submissions", "frames")):
                # JSON provider payloads can still contain facts, but skip huge machine JSON when HTML filings exist.
                if path.stat().st_size > 2_500_000:
                    continue
            raw = path.read_text(encoding="utf-8", errors="replace")
            text = strip_html(raw) if raw.lstrip().startswith("<") else re.sub(r"\s+", " ", raw)
            low = text.lower()
            score = sum(low.count(term.lower()) for term in terms)
            if score:
                files.append((score, path, url, text))
    files.sort(key=lambda row: (row[0], -row[1].stat().st_size), reverse=True)
    out = []
    for score, path, url, text in files[: max(3, max_items // 2)]:
        meta = common.read_json(path.with_suffix(".json"), {}) or {}
        windows = _best_windows(text, terms, max_windows=2, window_chars=1400)
        for idx, window in enumerate(windows):
            out.append(
                {
                    "evidence_id": f"FILING_{ticker.upper()}_{path.stem[:8]}_{idx}",
                    "source": "cached_filing_or_provider_document",
                    "url": url,
                    "date": meta.get("retrieved_at"),
                    "locator": f"cache {path.relative_to(ROOT)} sha256={meta.get('sha256') or path.stem}",
                    "text": window,
                }
            )
            if len(out) >= max_items:
                return out
    return out


def collect_financial_facts_evidence(matrix_row: dict | None, ticker: str) -> list[dict]:
    """Supply a compact structured financial-facts summary from cached analysis as evidence."""
    if not matrix_row:
        return []
    doc = None
    # Find cached document via ticker.
    for analysis in (ROOT / ".cache" / "invest" / "analyze").glob("*/analysis.json"):
        candidate = common.unwrap_analysis(common.read_json(analysis, {}))
        if str(candidate.get("ticker") or "").lower() == ticker.lower():
            doc = candidate
            break
    if not doc:
        return []
    fp = doc.get("financial_package") or {}
    ci = fp.get("company_inputs") or {}
    actuals = ci.get("actuals") or {}
    if not actuals:
        return []
    facts = {
        key: actuals.get(key)
        for key in (
            "revenue",
            "operating_income",
            "net_income",
            "operating_cash_flow",
            "capex",
            "total_debt",
            "cash_and_equivalents",
            "shares_outstanding",
            "diluted_shares",
            "minority_interest",
            "preferred_stock",
            "dividends_paid",
            "buybacks",
        )
        if actuals.get(key) is not None
    }
    text = "Cached structured financial facts (from primary SEC/companyfacts evidence): " + json.dumps(facts, sort_keys=True)
    return [
        {
            "evidence_id": f"FIN_{ticker.upper()}_STRUCTURED_FACTS",
            "source": "cached_structured_financial_facts",
            "url": None,
            "date": doc.get("as_of"),
            "locator": "cached analysis financial_package.company_inputs.actuals",
            "text": text[:1800],
        }
    ]


def collect_valuation_summary_evidence(row: dict | None, doc: dict, ticker: str) -> list[dict]:
    """Provide cached valuation-model outputs and key assumptions as an explicit evidence record."""
    if not doc:
        return []
    valuation = doc.get("valuation") or {}
    cost_of_capital = doc.get("cost_of_capital") or valuation.get("cost_of_capital") or {}
    forecast_rows = ((valuation.get("base_forecast") or {}).get("rows")) or []
    compact_rows = []
    for forecast in forecast_rows:
        if not isinstance(forecast, dict):
            continue
        compact_rows.append(
            {
                key: forecast.get(key)
                for key in ("year", "revenue_growth", "ebit_margin", "revenue", "ebit", "depreciation_amortization", "capex", "nwc_change", "sbc", "sbc_addback", "fcff", "share_dilution_pct")
                if forecast.get(key) is not None
            }
        )
    methods = []
    for method in (valuation.get("methods") or [])[:6]:
        if isinstance(method, dict):
            methods.append(
                {
                    "template_id": method.get("template_id") or method.get("method") or method.get("method_id"),
                    "status": method.get("status"),
                    "value_per_share": (method.get("outputs") or {}).get("value_per_share") if isinstance(method.get("outputs"), dict) else method.get("value_per_share"),
                    "key_outputs": {
                        k: v
                        for k, v in (method.get("outputs") or {}).items()
                        if k in ("value_per_share", "enterprise_value", "equity_value", "terminal_value", "terminal_value_share", "net_debt", "shares_outstanding")
                    }
                    if isinstance(method.get("outputs"), dict)
                    else {},
                    "method_assumptions": {k: v for k, v in method.items() if k in ("growth_assumption", "terminal_growth", "wacc", "margins", "assumption_summary")},
                }
            )
    raw_assumptions = valuation.get("assumptions") or []
    assumptions = []
    if isinstance(raw_assumptions, list):
        for item in raw_assumptions[:12]:
            if isinstance(item, dict):
                assumptions.append({key: item.get(key) for key in ("assumption_id", "metric", "values", "unit", "provenance", "valid_range", "confidence") if item.get(key) is not None})
    elif isinstance(raw_assumptions, dict):
        assumptions = raw_assumptions
    payload = {
        "ticker": ticker,
        "as_of": doc.get("as_of"),
        "valuation_status": valuation.get("valuation_status"),
        "valuation_currency": valuation.get("valuation_currency") or valuation.get("currency"),
        "base_value_per_share": valuation.get("base_value_per_share") or (row or {}).get("base_value_per_share"),
        "market_price": valuation.get("market_price") or (row or {}).get("market_price"),
        "base_upside_downside_pct": valuation.get("base_upside_downside_pct") or (row or {}).get("base_upside_downside_pct"),
        "terminal_growth": valuation.get("terminal_growth") or ((valuation.get("assumptions") or {}).get("terminal_growth") if isinstance(valuation.get("assumptions"), dict) else None),
        "wacc": cost_of_capital.get("wacc"),
        "cost_of_equity": cost_of_capital.get("cost_of_equity"),
        "selected_beta": cost_of_capital.get("selected_beta"),
        "risk_free_rate": cost_of_capital.get("risk_free_rate"),
        "equity_risk_premium": cost_of_capital.get("equity_risk_premium"),
        "assumptions": assumptions,
        "methods": methods,
        "base_forecast_rows": len(compact_rows),
        "base_forecast": compact_rows,
        "reverse_dcf": valuation.get("reverse_dcf"),
        "market_implied_expectations": valuation.get("market_implied_expectations"),
        "break_even": valuation.get("break_even"),
        "valuation_reliability": valuation.get("valuation_reliability"),
        "confidence": valuation.get("confidence"),
        "missing_information": valuation.get("missing_information"),
        "data_gaps": valuation.get("data_gaps"),
    }
    header = (
        f"Base value/share={payload['base_value_per_share']} {payload['valuation_currency']}; "
        f"market price={payload['market_price']} {payload['valuation_currency']}; "
        f"gap={payload['base_upside_downside_pct']}%; WACC={payload['wacc']}; "
        f"terminal growth={payload['terminal_growth']}; status={payload['valuation_status']}. "
    )
    text = header + "Cached production valuation model summary (internal model output, not a market fact): " + json.dumps(payload, sort_keys=False, default=str)
    return [
        {
            "evidence_id": f"VALUATION_MODEL_{ticker.upper()}",
            "source": "cached_production_valuation_model",
            "url": None,
            "date": doc.get("as_of"),
            "locator": "cached analysis valuation/cost_of_capital/financial forecast",
            "text": text[:6500],
        }
    ]


def build_action_evidence(action: dict, report: dict) -> list[dict]:
    matrix_preview = common.build_readiness_matrix(report)
    row = next(
        (
            r
            for r in matrix_preview["eligible_rows"]
            if str(action.get("issuer_id")) in {str(r.get("issuer_id")), str(r.get("ticker")), str(r.get("issuer_name"))}
            or str(action.get("ticker")) in {str(r.get("issuer_id")), str(r.get("ticker"))}
            or (str(action.get("issuer_id")) and str(action.get("issuer_id")).lower() in str(r.get("issuer_name") or "").lower())
        ),
        None,
    )
    doc_index = common.build_doc_index(report)
    key = str(row.get("issuer_id")) if row else str(action.get("issuer_id") or "")
    entry = doc_index.get(key) or doc_index.get(str(action.get("issuer_id") or "")) or {}
    doc = entry.get("document") or {}
    evidence: list[dict] = []
    for source in action.get("sources") or []:
        if source == "doc":
            evidence.extend(collect_doc_evidence(doc, action["terms"], max_items=7))
        elif source == "event":
            evidence.extend(collect_event_evidence(action.get("event_prefixes") or [], action["terms"], max_items=3))
        elif source == "cache_bodies":
            evidence.extend(collect_cache_body_evidence(action["ticker"], action["terms"], max_items=6))
    # attach compact facts when available (not for full_research docs that already have structured evidence)
    if not evidence or action["checkpoint"] in {"C", "D"}:
        extra = collect_financial_facts_evidence(row, action["ticker"])
        existing_ids = {item["evidence_id"] for item in evidence}
        for item in extra:
            if item["evidence_id"] not in existing_ids:
                evidence.append(item)
    if action.get("include_valuation_summary"):
        extra_val = collect_valuation_summary_evidence(row, doc, action["ticker"])
        existing_ids = {item["evidence_id"] for item in evidence}
        for item in extra_val:
            if item["evidence_id"] not in existing_ids:
                evidence.append(item)
    # de-duplicate and bound prompt size
    unique = []
    seen = set()
    total = 0
    for item in evidence:
        ident = item.get("evidence_id")
        text = str(item.get("text") or "")
        if not ident or ident in seen or not text:
            continue
        if total + len(text) > 18_000 and unique:
            continue
        seen.add(ident)
        unique.append(item)
        total += len(text)
    return unique


def validator_for(allowed_ids: set[str]):
    def validate(payload: dict) -> None:
        if not isinstance(payload, dict):
            raise ValueError("payload must be an object")
        findings = payload.get("findings")
        if not isinstance(findings, list) or not findings:
            raise ValueError("findings must be a non-empty list")
        for item in findings:
            if not isinstance(item, dict):
                raise ValueError("each finding must be an object")
            statement = item.get("statement")
            if not isinstance(statement, str) or len(statement.strip()) < 10:
                raise ValueError("finding.statement must be a substantive string")
            if item.get("claim_type") not in {"fact", "inference", "unknown"}:
                raise ValueError("finding.claim_type must be fact|inference|unknown")
            ids = item.get("evidence_ids")
            if not isinstance(ids, list):
                raise ValueError("finding.evidence_ids must be a list")
            if item["claim_type"] == "fact" and not ids:
                raise ValueError("fact findings require at least one evidence_id")
            for ident in ids:
                if ident not in allowed_ids:
                    raise ValueError(f"unknown evidence_id {ident!r}")
        for key in ("supported_conclusions", "unresolved_questions", "contradicting_evidence", "proposed_next_checks"):
            value = payload.get(key)
            if value is None:
                continue
            if not isinstance(value, list):
                raise ValueError(f"{key} must be a list")
        materiality = payload.get("materiality")
        if materiality not in {"high", "medium", "low", "unknown", None}:
            raise ValueError("materiality must be high|medium|low|unknown")

    return validate


def action_prompt(action: dict, evidence: list[dict]) -> str:
    evidence_block = []
    for item in evidence:
        evidence_block.append(f"[{item['evidence_id']}]\nsource: {item.get('source')}\nurl: {item.get('url')}\ndate: {item.get('date')}\nlocator: {item.get('locator')}\ntext: {item.get('text')}\n")
    schema = {
        "findings": [{"statement": "string", "evidence_ids": ["string"], "claim_type": "fact|inference|unknown", "confidence": "high|medium|low"}],
        "supported_conclusions": ["string"],
        "unresolved_questions": ["string"],
        "contradicting_evidence": ["string"],
        "materiality": "high|medium|low|unknown",
        "proposed_next_checks": ["string"],
    }
    return (
        f"TICKER: {action['ticker']}\n"
        f"RESEARCH QUESTION: {action['question']}\n\n"
        "EVIDENCE RECORDS (only these may be cited):\n"
        + "\n".join(evidence_block)
        + "\nReturn JSON with this exact top-level schema:\n"
        + json.dumps(schema, indent=2)
        + "\nKeep total output under 800 words. Cite only listed evidence_ids. If evidence is insufficient, say so explicitly."
    )


def ledger_total(path: Path = CANONICAL_LEDGER) -> float:
    total = 0.0
    if path.exists():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            with contextlib.suppress(ValueError, TypeError):
                total += float(json.loads(line).get("cost_eur") or 0.0)
    return round(total, 6)


def action_result_path(action_id: str) -> Path:
    return ACTIONS_DIR / f"{action_id}.json"


def run_actions(checkpoint: str, *, live: bool, action_ids: set[str] | None = None, report: dict | None = None) -> dict:
    manifest = common.load_manifest()
    baseline = float(((manifest.get("budget") or {}).get("baseline_ledger") or {}).get("total_cost_eur_all_history") or ledger_total())
    cap = CHECKPOINT_CUMULATIVE_CAPS_EUR[checkpoint]
    report = report or common.load_report("A")
    ACTIONS_DIR.mkdir(parents=True, exist_ok=True)
    if live:
        load_env()
        from invest.company.ai import OpenAIClient  # local import

    summary = {"checkpoint": checkpoint, "mode": "live" if live else "offline_validation", "baseline_eur": baseline, "checkpoint_cap_eur": cap, "actions": []}
    for action in ACTION_SPECS:
        if action["checkpoint"] != checkpoint:
            continue
        if action_ids and action["action_id"] not in action_ids:
            continue
        existing = common.read_json(action_result_path(action["action_id"]), None)
        if existing and not live:
            summary["actions"].append({"action_id": action["action_id"], "status": "already_recorded", "cost_eur": existing.get("cost_eur")})
            continue
        if existing and live and existing.get("status") == "completed" and not os.environ.get("M7_5_5_FORCE_RERUN_ACTION"):
            # Idempotent replay: preserve paid results and report zero incremental cost.
            summary["actions"].append({"action_id": action["action_id"], "status": "warm_replay_skipped", "cost_eur": 0.0})
            continue
        evidence = build_action_evidence(action, report)
        if len(evidence) < 2:
            summary["actions"].append({"action_id": action["action_id"], "status": "insufficient_supplied_evidence", "evidence_count": len(evidence)})
            continue
        prompt = action_prompt(action, evidence)
        allowed = {item["evidence_id"] for item in evidence}
        prompt_sha = _sha(SYSTEM_PROMPT + "\n" + prompt)
        record = {
            "action_id": action["action_id"],
            "checkpoint": checkpoint,
            "ticker": action["ticker"],
            "question": action["question"],
            "evidence_ids": sorted(allowed),
            "evidence_records": evidence,
            "evidence_count": len(evidence),
            "evidence_prompt_bytes": len(prompt.encode("utf-8")),
            "prompt_sha256": prompt_sha,
            "prompt_version": PROMPT_VERSION,
            "model": "gpt-6.1-terra",
            "privacy": "public cached company/primary evidence only; no portfolio weights, holdings, balances or prioritization",
            "executed_at_utc": common.now_utc(),
        }
        if not live:
            record["status"] = "dry_run_validated"
            record["cost_eur"] = 0.0
            summary["actions"].append({"action_id": action["action_id"], "status": record["status"], "evidence_count": len(evidence), "prompt_bytes": record["evidence_prompt_bytes"]})
            continue
        overall_spent = ledger_total()
        additional = overall_spent - baseline
        remaining_overall = TOTAL_APP_CAP_EUR - additional
        remaining_checkpoint = cap - additional
        allowed_budget = min(PER_ACTION_CAP_EUR, remaining_overall, remaining_checkpoint)
        if allowed_budget <= 0.005:
            record["status"] = "skipped_budget_cap_reached"
            record["cost_eur"] = 0.0
            common.write_json(action_result_path(action["action_id"]), record)
            summary["actions"].append({"action_id": action["action_id"], "status": record["status"], "cost_eur": 0.0})
            continue
        client = OpenAIClient(
            api_key=os.environ.get("OPENAI_API_KEY"),
            budget_eur=allowed_budget,
            cache_dir=ROOT / ".cache" / "invest" / "ai",
            usage_root=ROOT / ".cache" / "invest",
            result_cache_root=ROOT / ".cache" / "invest",
            prompt_cache_key="m755_targeted_research",
        )
        client.as_of_cutoff = manifest.get("analytical_cutoff_utc")
        calls = []
        payload = None
        error = None
        for attempt in range(2):
            role = ROLE if attempt == 0 else f"{ROLE}_repair"
            try:
                payload = client.chat_json(
                    role,
                    SYSTEM_PROMPT,
                    prompt,
                    max_output_tokens=int(action.get("max_output_tokens") or 6000),
                    repair=attempt > 0,
                    prompt_version=PROMPT_VERSION,
                    validate=validator_for(allowed),
                    stage=f"m755:{action['action_id']}:attempt{attempt + 1}",
                    ticker=action["ticker"],
                )
                error = None
                break
            except Exception as exc:  # pylint: disable=broad-except
                error = f"{type(exc).__name__}: {exc}"
                calls.append(client.usage_summary())
                if "BudgetExceeded" in type(exc).__name__ or "Authentication" in type(exc).__name__:
                    break
        usage = client.usage_summary()
        record["usage"] = usage
        record["call_records"] = usage.get("call_records")
        record["cost_eur"] = round(float(usage.get("estimated_cost_eur") or 0.0), 6)
        if payload is not None:
            record["status"] = "completed"
            record["result"] = payload
        else:
            record["status"] = "failed"
            record["error"] = error
        record["cumulative_additional_eur_after_action"] = round(ledger_total() - baseline, 6)
        common.write_json(action_result_path(action["action_id"]), record)
        summary["actions"].append({"action_id": action["action_id"], "status": record["status"], "cost_eur": record["cost_eur"], "error": error})
    summary["additional_spend_eur_total"] = round(ledger_total() - baseline, 6)
    summary["generated_at_utc"] = common.now_utc()
    common.write_json(ACTIONS_DIR / f"checkpoint_{checkpoint}_run.json", summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", choices=("C", "D", "E", "F"), required=True)
    parser.add_argument("--live", action="store_true", help="Execute paid live calls (hard-capped)")
    parser.add_argument("--action", action="append", default=None, help="Limit to specific action_id(s)")
    args = parser.parse_args()
    result = run_actions(args.checkpoint, live=args.live, action_ids=set(args.action) if args.action else None)
    print(json.dumps(result, indent=2)[:4000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
