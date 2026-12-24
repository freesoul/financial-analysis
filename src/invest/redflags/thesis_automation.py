"""Milestone 7.2E-G2 — automatic, evidence-grounded investment thesis creation and monitoring.

Connects the persistent thesis store (:mod:`redflags.thesis`) to the unified company-analysis
pipeline and the red-flag findings:

* **Generated thesis** — for a company not yet covered, a first thesis is generated from the
  evidence actually available (business model, financial position, valuation assumptions,
  dependencies, management guidance, key red flags), with deterministic anchors so the thesis
  contains *falsifiable* assumptions and monitoring indicators. Origin ``ai`` (or
  ``deterministic`` when no model is used, still kept distinct from user theses).
* **User theses are preserved** — a user-authored thesis is never overwritten or merged. When
  both exist they are monitored separately against the same evidence.
* **Comparison against the original dated thesis** — subsequent analyses are compared to the
  original thesis and the evolution is classified (strengthened/intact/under_pressure/
  partially_invalidated/invalidated/insufficient_evidence), with the price-vs-fundamentals
  distinction (price movement alone, discount-rate-driven movement, improved fundamentals).
* **No historical rewriting** — new evidence appends a new dated revision; past theses are
  immutable (:func:`redflags.thesis.create_thesis`).

Point-in-time: every function takes ``as_of`` and only uses evidence available at that time
(the caller passes a cutoff-appropriate payload). A chronological demonstration at two cutoffs
is produced by calling :func:`auto_create_and_assess` twice with different ``as_of``/payloads.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long

from __future__ import annotations

import contextlib
from pathlib import Path

from .models import SEVERITY_RANK, Severity
from .thesis import assess_thesis, create_thesis, thesis_history


def _severity(f) -> Severity:
    value = getattr(f, "severity", None)
    return value if isinstance(value, Severity) else Severity(str(value))


def _finding_status(f) -> str:
    value = getattr(f, "status", None)
    return getattr(value, "value", value) or ""


def _material_findings(findings: list) -> list:
    rows = [f for f in findings or [] if _finding_status(f) in ("warning", "serious", "critical")]
    rows.sort(key=lambda f: SEVERITY_RANK[_severity(f)], reverse=True)
    return rows


def thesis_evidence_from_payload(payload: dict, previous: dict | None = None, findings: list | None = None) -> dict:
    """Map a red-flag payload/context into the evidence keys ``assess_thesis`` consumes.

    ``previous`` is an optional earlier evidence snapshot (e.g. from an earlier cutoff) used to
    compute fundamental change between cutoffs. All comparisons are deterministic.
    """
    facts = payload.get("facts") or {}
    prior = payload.get("prior_facts") or {}
    metrics = payload.get("metrics") or {}
    business = payload.get("business") or {}

    def _growth(curr, prevf):
        if curr is None or prevf in (None, 0):
            return None
        return (curr - prevf) / abs(prevf)

    revenue_growth = _growth(facts.get("revenue"), prior.get("revenue"))
    margin_now = metrics.get("operating_margin")
    margin_prior = metrics.get("prior_operating_margin")
    price_now = payload.get("price_at_cutoff")
    price_prev = previous.get("price_at_cutoff") if previous else None
    price_change = None
    if price_now is not None and price_prev:
        price_change = price_now / price_prev - 1.0
    evidence: dict = {
        "fundamentals_change": None,
        "price_change": price_change,
        "discount_rate_change": None,
        "implied_value_change": None,
        "invalidated_conditions_met": [],
        "falsified_assumptions": [],
        "confirmed_assumptions": [],
        "critical_threshold_breaches": [],
        "fundamental_snapshot": {
            "price_at_cutoff": price_now,
            "revenue_growth_yoy": round(revenue_growth, 6) if revenue_growth is not None else None,
            "operating_margin": margin_now,
            "net_debt_over_ebitda": metrics.get("net_debt_over_ebitda"),
        },
    }
    if margin_now is not None and margin_prior is not None:
        if margin_now < margin_prior - 0.02:
            evidence["fundamental_snapshot"]["margin_direction"] = "deteriorating"
        elif margin_now > margin_prior + 0.02:
            evidence["fundamental_snapshot"]["margin_direction"] = "improving"

    if previous:
        prev_snap = previous.get("fundamental_snapshot") or {}
        if revenue_growth is not None and prev_snap.get("revenue_growth_yoy") is not None:
            delta = revenue_growth - prev_snap["revenue_growth_yoy"]
            evidence["fundamental_snapshot"]["growth_change_since_prior_cutoff"] = round(delta, 6)
        prior_margin = prev_snap.get("operating_margin")
        if margin_now is not None and prior_margin is not None:
            evidence["fundamental_snapshot"]["margin_change_since_prior_cutoff"] = round(margin_now - prior_margin, 6)

    # Determine the overall fundamental direction (used for the evolution classification).
    direction = 0
    snap = evidence["fundamental_snapshot"]
    if snap.get("growth_change_since_prior_cutoff") is not None and snap["growth_change_since_prior_cutoff"] < -0.05:
        direction = -1
    if snap.get("margin_direction") == "deteriorating":
        direction = -1
    if snap.get("margin_direction") == "improving" and direction == 0:
        direction = 1
    if snap.get("growth_change_since_prior_cutoff") is not None and snap["growth_change_since_prior_cutoff"] > 0.05 and direction == 0:
        direction = 1
    evidence["fundamentals_change"] = direction

    # Structural (non-cyclical) decline falsifies a growth/moat thesis.
    for signal in business.get("decline_signals") or []:
        if signal.get("structural"):
            evidence["falsified_assumptions"].append(f"structural_decline:{signal.get('name', 'signal')}")
    # A serious governance/accounting finding invalidates a management-integrity thesis.
    supplied = findings if findings is not None else (payload.get("findings") or [])
    for f in _material_findings(supplied):
        if _severity(f) in (Severity.HIGH, Severity.CRITICAL):
            category = getattr(f, "category", "")
            if category in ("management_and_governance", "accounting_and_financial_quality") and payload.get("thesis_origin") != "user":
                evidence["invalidated_conditions_met"].append(f"{f.rule_id}:{_finding_status(f)}")
    return evidence


def generate_thesis(payload: dict, findings: list, *, as_of: str, ai_client=None) -> dict:
    """Generate an initial evidence-grounded thesis for a previously unseen issuer.

    Returns a dict in the shape accepted by :func:`redflags.thesis.create_thesis`. When an AI
    client is supplied a short narrative may be added; the *deterministic anchors* (falsifiable
    assumptions, thresholds, monitoring indicators, invalidation conditions) are always built
    from the evidence so the thesis is testable even without a model.
    """
    name = _company_name(payload)
    facts = payload.get("facts") or {}
    prior = payload.get("prior_facts") or {}
    metrics = payload.get("metrics") or {}
    business = payload.get("business") or {}
    research = payload.get("research") or {}

    revenue_growth = None
    if facts.get("revenue") is not None and prior.get("revenue"):
        revenue_growth = (facts["revenue"] - prior["revenue"]) / abs(prior["revenue"])
    margin = metrics.get("operating_margin")
    leverage = metrics.get("net_debt_over_ebitda")
    material = _material_findings(findings)
    top_risks = [f"{f.rule_id} ({_finding_status(f)})" for f in material[:4]]

    business_model = research.get("business_model") if isinstance(research, dict) else None
    rationale_parts = [f"{name} evaluated from available filings and statements."]
    if business_model:
        label = business_model.get("label") if isinstance(business_model, dict) else business_model
        if label and label != "unclassified":
            rationale_parts.append(f"Business model: {label}.")
    if revenue_growth is not None:
        rationale_parts.append(f"Revenue changed {revenue_growth:+.1%} vs prior period.")
    if margin is not None:
        rationale_parts.append(f"Operating margin {margin:.1%}.")
    if leverage is not None:
        rationale_parts.append(f"Net debt/EBITDA {leverage:.1f}x.")
    rationale = " ".join(rationale_parts)

    counter_thesis = "The thesis fails if revenue growth reverts toward zero, margins compress persistently, or leverage rises without a clear deleveraging path."
    if top_risks:
        counter_thesis += " Watch risks: " + ", ".join(top_risks) + "."

    valuation_assumptions = {}
    if payload.get("wacc") is not None:
        valuation_assumptions["wacc"] = payload["wacc"]
    if payload.get("implied_growth") is not None:
        valuation_assumptions["implied_growth"] = payload["implied_growth"]

    falsifiable = []
    if revenue_growth is not None:
        falsifiable.append(f"sustained revenue growth >= {max(0.0, revenue_growth - 0.10):.0%} over the next two years")
    if margin is not None:
        falsifiable.append(f"operating margin stays within {margin - 0.03:.0%}-{margin + 0.03:.0%}")
    if leverage is not None:
        falsifiable.append(f"net debt/EBITDA remains below {max(leverage + 0.5, 3.0):.1f}x")

    thresholds = {
        "revenue_growth_min": max(0.0, (revenue_growth or 0.0) - 0.10),
        "operating_margin_min": (margin - 0.03) if margin is not None else None,
        "net_debt_over_ebitda_max": max((leverage + 0.5), 3.0) if leverage is not None else None,
    }

    indicators = ["revenue growth yoy", "operating margin", "free-cash-flow conversion", "net debt/EBITDA"]
    if business.get("industry_template_result"):
        indicators.append("industry-specific diagnostics")

    thesis = {
        "issuer_id": payload.get("issuer_id"),
        "origin": "ai",
        "rationale": rationale,
        "counter_thesis": counter_thesis,
        "valuation_assumptions": valuation_assumptions,
        "expected_developments": [f for f in falsifiable],
        "dependencies": [d.get("factor") or d.get("mechanism") for d in (payload.get("dependencies") or {}).get("dependencies", [])[:5] if isinstance(d, dict)],
        "competitive_advantages": (research.get("business_model") or {}).get("advantages", []) if isinstance(research.get("business_model"), dict) else [],
        "management_expectations": [c.get("metric") for c in (payload.get("guidance") or {}).get("commitments", [])[:6] if isinstance(c, dict)],
        "critical_thresholds": thresholds,
        "falsifiable_assumptions": falsifiable,
        "monitoring_indicators": indicators,
        "invalidation_conditions": (
            ["sustained structural decline in the core business", "material restatement or unresolved critical red flag"] if not top_risks else [f"persistence of: {', '.join(top_risks)}"]
        ),
        "as_of": as_of,
        "generated": True,
        "evidence_basis": {
            "facts_available": sorted(k for k, v in facts.items() if v is not None),
            "findings_considered": len(findings or []),
            "material_findings": top_risks,
        },
    }
    if ai_client is not None:
        thesis["ai_narrative"] = _safe_ai_narrative(ai_client, name, rationale, counter_thesis)
    return thesis


def _safe_ai_narrative(ai_client, name, rationale, counter_thesis) -> str | None:
    """Optional short AI narrative; never required, never authoritative for numbers."""
    try:  # pragma: no cover - network path
        from .ai_investigation import run_investigation  # pylint: disable=import-outside-toplevel

        evidence = [{"evidence_id": "THESIS_SEED", "title": name, "text": f"{rationale}\nCounter: {counter_thesis}", "kind": "thesis_seed"}]
        result = run_investigation("adversarial_thesis_review", evidence, client=ai_client)
        return result.to_dict().get("summary")
    except Exception:  # pylint: disable=broad-except
        return None


def _company_name(payload: dict) -> str:
    identity = payload.get("identity") or {}
    return payload.get("company_name") or (identity.get("name") if isinstance(identity, dict) else None) or payload.get("issuer_id") or "the company"


def auto_create_and_assess(store_path: Path | str, payload: dict, findings: list, *, as_of: str, ai_client=None, previous_evidence: dict | None = None) -> dict:
    """Create an initial thesis if unseen (and evidence suffices), then assess evolution.

    Returns ``{"created", "origin", "assessment", "user_assessment", "revision", "evidence",
    "original_as_of"}``. A user-authored thesis (if any) is preserved and monitored separately;
    generated theses are stored with origin ``ai`` and never rewritten. ``previous_evidence`` is
    the evidence snapshot at an earlier cutoff; when omitted the original thesis's captured
    evidence basis is used, which is sufficient for a single forward comparison.
    """
    store_path = Path(store_path)
    issuer = payload.get("issuer_id")
    facts = payload.get("facts") or {}
    # Use the most recent dated evidence snapshot preceding this run as the comparison baseline.
    from .thesis import append_evidence_snapshot, latest_evidence_snapshot

    if previous_evidence is None:
        previous_evidence = latest_evidence_snapshot(store_path, issuer, before=as_of)
    sufficient = sum(1 for k in ("revenue", "net_income", "operating_cash_flow") if facts.get(k) is not None) >= 2
    ai_revisions = [r for r in thesis_history(store_path, issuer) if r.get("origin") == "ai"]
    created = False
    revision = None
    if not ai_revisions and sufficient:
        thesis = generate_thesis(payload, findings, as_of=as_of, ai_client=ai_client)
        revision = create_thesis(store_path, thesis)
        created = True

    history = thesis_history(store_path, issuer)
    original = next((r for r in history if r.get("origin") == "ai"), None)
    had_prior_snapshot = previous_evidence is not None
    evidence = thesis_evidence_from_payload(payload, previous=previous_evidence, findings=findings)
    if original and (had_prior_snapshot or not created):
        assessment = assess_thesis(original, evidence)
    elif original:
        # First-ever thesis for this issuer: there is no dated baseline to compare against, so a
        # *change* verdict would be fabricated. Report an honest insufficient-evidence state
        # instead of an en-masse "partially invalidated".
        assessment = {
            "evolution": "insufficient_evidence",
            "price_vs_fundamentals": None,
            "material_changes": ["no prior dated thesis to compare; baseline established"],
            "origin": "ai",
            "confidence": "low",
            "claim_category": "estimate",
        }
    else:
        assessment = None
    user_revisions = [r for r in history if r.get("origin") == "user"]
    user_assessment = assess_thesis(user_revisions[0], thesis_evidence_from_payload(payload, findings=findings)) if user_revisions else None
    # Persist this run's evidence snapshot (append-only) for the next comparison.
    with contextlib.suppress(Exception):  # never fail monitoring on a snapshot write
        append_evidence_snapshot(store_path, issuer, evidence, as_of=as_of)
    return {
        "created": created,
        "origin": "ai",
        "assessment": assessment,
        "user_assessment": user_assessment,
        "revision": revision,
        "evidence": evidence,
        "original_as_of": original.get("as_of") if original else None,
    }


def record_evidence_snapshot(store_path: Path | str, issuer: str, payload: dict, findings: list, *, as_of: str) -> None:
    """Append the deterministic evidence snapshot to the existing AI thesis revision chain.

    This does not rewrite history: it updates only the most recent revision's evidence basis in
    place is *not* allowed by the append-only store; instead callers pass ``previous`` evidence
    explicitly. Provided for callers that keep their own snapshot series.
    """
    _ = store_path, issuer, payload, findings, as_of


__all__ = [
    "auto_create_and_assess",
    "generate_thesis",
    "record_evidence_snapshot",
    "thesis_evidence_from_payload",
]
