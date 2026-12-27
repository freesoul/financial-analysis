"""Event/development transmission to companies, financial lines and portfolio exposure.

This module normalizes existing dependency edges (``invest.dependencies``) and
event economic relationships (``invest.analysis.event_transmission`` /
``event_financial_integration``) into one explainable chain. It does not create
a parallel estimation engine: numerical sensitivities are reused only when an
existing edge/relationship already carries them with traceable evidence, and
the A-F hierarchy is preserved. Qualitative or unsupported links stay
qualitative/unresolved and no numerical sensitivity is invented.
"""

from __future__ import annotations

import math
from typing import Any

from ..analysis.event_portfolio import resolve_event_portfolio_positions
from ..analysis.event_transmission import assess_beneficiary_candidates, build_economic_relationship, channels_for_event
from ..dependencies.estimation import METHOD_LABELS, normalize_method
from ..errors import ValidationError
from ..portfolio.factors import classify_economic_factor, classify_exposure_scope
from .contracts import EVIDENCE_BASES, first_present, round_or_none

_METHOD_TO_EVIDENCE_BASIS = {
    "A": "verified_numeric",
    "B": "verified_numeric",
    "C": "evidence_based_estimated",
    "D": "evidence_based_estimated",
    "E": "conditional_scenario",
    "F": "qualitative_only",
}
_PERIOD_MONTHS = {"monthly": 1.0, "quarterly": 3.0, "semi-annual": 6.0, "annual": 12.0}
_BASIS_RANK = {"unresolved_applicability": 0, "qualitative_only": 1, "explicit_assumption": 2, "conditional_scenario": 3, "evidence_based_estimated": 4, "verified_numeric": 5}


def _num(value: Any) -> float | None:
    """Return a finite float for numeric input, else ``None``."""
    return round_or_none(value, 6)


def _text(value: Any) -> str:
    return str(value or "").strip()


def _strings(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(v) for v in value if str(v).strip()]
    if isinstance(value, str) and value.strip():
        return [value]
    return []


def _evidence_ids(*candidates: Any) -> list[str]:
    """Collect stable evidence identifiers from heterogeneous edge shapes."""
    ids: list[str] = []
    for candidate in candidates:
        if candidate is None:
            continue
        items = candidate if isinstance(candidate, list) else [candidate]
        for item in items:
            if isinstance(item, str) and item.strip():
                ids.append(item.strip())
            elif isinstance(item, dict):
                locator = first_present(item, "evidence_id", "document_id", "source_url", "url", "id")
                if locator:
                    ids.append(str(locator))
    return list(dict.fromkeys(ids))


def _normalize_method(raw: Any) -> str:
    """Normalize an A-F method code/label, defaulting unknown values to F (qualitative)."""
    if raw is None or str(raw).strip() == "":
        return "F"
    try:
        return normalize_method(str(raw))
    except ValidationError:
        text = str(raw).strip().upper()
        return text[:1] if text[:1] in METHOD_LABELS else "F"


def _edge_sensitivity(edge: dict[str, Any]) -> tuple[float | None, str | None, str | None]:
    """Return (magnitude, unit, period_basis) from a dependency or event-relationship edge."""
    magnitude = None
    unit = None
    sensitivity = edge.get("sensitivity") if isinstance(edge.get("sensitivity"), dict) else {}
    if isinstance(sensitivity.get("base"), (int, float)) and not isinstance(sensitivity.get("base"), bool):
        magnitude = _num(sensitivity["base"])
        unit = sensitivity.get("unit") or edge.get("effect_unit") or edge.get("factor_unit")
    if magnitude is None:
        for key in ("magnitude", "sensitivity_per_unit_m", "sensitivity_per_unit", "annual_sensitivity_per_unit_m"):
            if isinstance(edge.get(key), (int, float)) and not isinstance(edge.get(key), bool) and math.isfinite(float(edge[key])):
                magnitude = _num(edge[key])
                break
    if unit is None:
        unit = first_present(edge, "unit", "factor_unit", "effect_unit", "sensitivity_units")
    # A numeric quantitative claim with no unit for an absolute financial effect is
    # kept but flagged by the caller via unit=None; fractional magnitudes carry %.
    period_basis = edge.get("period_basis") or edge.get("source_period_basis")
    return magnitude, str(unit) if unit else None, str(period_basis) if period_basis else None


def _edge_direction(edge: dict[str, Any]) -> str:  # pylint: disable=too-many-return-statements
    """Return positive/negative/mixed/unknown direction from an existing edge."""
    raw = edge.get("direction")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        if float(raw) > 0:
            return "positive"
        if float(raw) < 0:
            return "negative"
        return "unknown"
    text = str(raw or "").strip().lower()
    if text in ("positive", "beneficial", "up", "increase"):
        return "positive"
    if text in ("negative", "adverse", "down", "decrease"):
        return "negative"
    if text in ("mixed", "both"):
        return "mixed"
    return "unknown"


def _timing(edge: dict[str, Any]) -> dict[str, Any]:
    """Normalize timing/lag/duration fields without inventing a duration."""
    lag_months = _num(first_present(edge, "lag_months"))
    lag_periods = _num(first_present(edge, "lag_periods", "lag_period"))
    period_basis = str(first_present(edge, "period_basis", "source_period_basis") or "")
    if lag_months is None and lag_periods is not None:
        factor = _PERIOD_MONTHS.get(period_basis.lower(), 3.0 if period_basis == "" else None)
        if factor is not None:
            lag_months = round(lag_periods * factor, 6)
    duration_months = _num(first_present(edge, "duration_months"))
    duration_periods = _num(first_present(edge, "duration_periods"))
    if duration_months is None and duration_periods is not None:
        factor = _PERIOD_MONTHS.get(period_basis.lower(), 3.0 if period_basis == "" else None)
        if factor is not None:
            duration_months = round(duration_periods * factor, 6)
    return {
        "lag_months": lag_months,
        "lag_periods": lag_periods,
        "duration_months": duration_months,
        "duration_periods": duration_periods,
        "period_basis": period_basis or None,
        "note": "Timing reused from the source edge; unknown duration is not filled with a generic default.",
    }


def _collect_dependency_graph_edges(graph: Any) -> list[dict[str, Any]]:
    """Flatten supported dependency-graph shapes into edge dicts with a graph company hint."""
    rows: list[dict[str, Any]] = []
    if graph is None:
        return rows
    if isinstance(graph, list):
        return [dict(row) for row in graph if isinstance(row, dict)]
    if not isinstance(graph, dict):
        return rows
    for edge in graph.get("edges") or graph.get("active_edges") or []:
        if isinstance(edge, dict):
            rows.append(dict(edge))
    for key in ("companies", "company_dependencies", "documents", "analyses"):
        container = graph.get(key)
        if isinstance(container, dict):
            for company_key, company_value in container.items():
                rows.extend(_edges_from_company_doc(company_key, company_value))
        elif isinstance(container, list):
            for company_value in container:
                rows.extend(_edges_from_company_doc(str(company_value.get("company_id") or company_value.get("ticker") or ""), company_value))
    # A graph keyed directly by issuer -> document/edge-list.
    for key, value in graph.items():
        if key in ("edges", "active_edges", "nodes", "companies", "company_dependencies", "documents", "analyses"):
            continue
        if isinstance(value, (dict, list)):
            rows.extend(_edges_from_company_doc(str(key), value))
    return rows


def _edges_from_company_doc(company_key: str, value: Any) -> list[dict[str, Any]]:
    """Extract dependency edges (and disclosed sensitivities as edges) from one company document."""
    rows: list[dict[str, Any]] = []
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                rows.append({**item, "_graph_company": company_key})
        return rows
    if not isinstance(value, dict):
        return rows
    graph = value.get("dependency_graph") if isinstance(value.get("dependency_graph"), dict) else value
    dependencies = graph.get("dependencies") or graph.get("edges") or value.get("dependencies") or []
    if isinstance(dependencies, dict):
        # Orchestrator-normalized shape: {"dependencies": [edges]} inside a summary.
        dependencies = dependencies.get("dependencies") or dependencies.get("edges") or []
    if isinstance(dependencies, list):
        for edge in dependencies:
            if isinstance(edge, dict):
                rows.append({**edge, "_graph_company": company_key})
    summaries = value.get("disclosed_sensitivities") or value.get("sensitivities") or []
    if isinstance(summaries, list):
        for row in summaries:
            if isinstance(row, dict):
                rows.append(
                    {
                        **row,
                        "_graph_company": company_key,
                        "cause_id": row.get("cause_id") or row.get("benchmark") or row.get("factor_id"),
                        "effect_id": row.get("financial_metric") or row.get("financial_line"),
                        "magnitude": row.get("sensitivity_per_unit_m") or row.get("sensitivity"),
                        "unit": row.get("sensitivity_units") or row.get("factor_unit"),
                        "estimation_method": "A",
                        "supporting_evidence_ids": _evidence_ids(row.get("evidence_id"), row.get("source_url"), row.get("evidence")),
                    }
                )
    return rows


def _company_summaries_map(company_summaries: dict | None) -> dict[str, dict[str, Any]]:
    """Normalize company summaries keyed by any issuer identifier (case-insensitive lookup later)."""
    mapping: dict[str, dict[str, Any]] = {}
    if isinstance(company_summaries, dict):
        for key, value in company_summaries.items():
            if isinstance(value, dict):
                mapping[str(key)] = value
    elif isinstance(company_summaries, list):
        for value in company_summaries:
            if isinstance(value, dict):
                mapping[str(first_present(value, "issuer_id", "ticker", "company_id", "symbol") or "")] = value
    return mapping


def _issuer_keys(row: dict[str, Any]) -> list[str]:
    """Return lookup keys for one issuer-bearing row."""
    values = [first_present(row, "issuer_id", "company_id", "ticker", "symbol"), row.get("_graph_company")]
    if isinstance(row.get("tickers"), list):
        values.extend(row["tickers"])
    keys = []
    for value in values:
        if value:
            text = str(value).strip()
            keys.append(text)
            keys.append(text.upper())
            keys.append(text.lower())
            keys.append(text.split(".", maxsplit=1)[0].upper())
    return list(dict.fromkeys(k for k in keys if k))


def _summary_for(mapping: dict[str, dict[str, Any]], row: dict[str, Any]) -> dict[str, Any] | None:
    """Find a company summary for an edge/position row."""
    for key in _issuer_keys(row):
        if key in mapping:
            return mapping[key]
    lowered = {k.lower(): v for k, v in mapping.items()}
    for key in _issuer_keys(row):
        if key.lower() in lowered:
            return lowered[key.lower()]
    return None


def _development_ref(development: dict[str, Any]) -> dict[str, Any]:
    """Normalize the development/event reference and extract factor/shock facts."""
    payload = development.get("payload") if isinstance(development.get("payload"), dict) else {}
    merged = {**payload, **development}
    ticker = first_present(merged, "ticker", "issuer_ticker")
    return {
        "development_id": first_present(merged, "development_id", "canonical_event_id", "event_id", "id", "dedup_group"),
        "event_id": first_present(merged, "event_id", "canonical_event_id"),
        "category": first_present(merged, "category", "event_category", "subcategory") or "unclassified",
        "title": str(first_present(merged, "title", "what_happened") or "Untitled development")[:500],
        "summary": str(first_present(merged, "what_happened", "summary", "description") or "")[:1000],
        "issuer_id": first_present(merged, "issuer_id", "company_id"),
        "ticker": ticker,
        "source_ids": _strings(first_present(merged, "source_ids", "evidence_ids")) or _evidence_ids(merged.get("source")),
    }


def _factor_for(development: dict[str, Any], ref: dict[str, Any], edges: list[dict[str, Any]]) -> dict[str, Any]:
    """Derive the economic factor from the development first, then from edge causes."""
    payload = development.get("payload") if isinstance(development.get("payload"), dict) else {}
    transmission = development.get("transmission") if isinstance(development.get("transmission"), dict) else {}
    explicit = (
        first_present(payload, "factor", "factor_id", "economic_factor")
        or first_present(transmission, "factor", "factor_id", "cause_id")
        or first_present(development, "factor", "factor_id", "cause_id")
    )
    cause_text = ""
    factor_id = None
    factor_name = None
    if isinstance(explicit, dict):
        factor_id = explicit.get("factor_id") or explicit.get("id") or explicit.get("cause_id")
        factor_name = explicit.get("name") or explicit.get("label")
        cause_text = " ".join(str(explicit.get(k) or "") for k in ("factor_id", "name", "label", "mechanism"))
    elif explicit:
        factor_id = str(explicit)
        cause_text = factor_id
    if not factor_id and edges:
        for edge in edges:
            candidate = first_present(edge, "cause_id", "factor_id", "cause", "benchmark")
            if candidate:
                factor_id = str(candidate)
                cause_text = f"{candidate} {edge.get('mechanism') or ''}"
                factor_name = str(edge.get("factor_name") or edge.get("name") or candidate)
                break
    if not factor_id:
        factor_id = str(ref.get("category") or "event_specific_economic_channel")
        cause_text = f"{factor_id} {ref.get('title') or ''}"
    taxonomy = classify_economic_factor(str(factor_id), name=str(factor_name or ""), mechanism=cause_text)
    shock = first_present(payload, "shock", "factor_move", "delta") or first_present(development, "shock", "factor_move", "factor_delta")
    shock_value = _num(first_present(payload, "factor_delta", "delta", "shock_value")) if isinstance(payload, dict) else None
    if shock_value is None and isinstance(shock, dict):
        shock_value = _num(first_present(shock, "value", "delta", "factor_delta", "change"))
    unit = None
    if isinstance(explicit, dict):
        unit = explicit.get("unit") or explicit.get("factor_unit")
    if unit is None and edges:
        unit = first_present(edges[0], "factor_unit", "unit")
    return {
        "factor_id": str(factor_id),
        "name": str(factor_name or factor_id),
        "taxonomy": taxonomy,
        "label": str(factor_name or factor_id),
        "unit": str(unit) if unit else None,
        "shock_value": shock_value,
        "shock_direction": "positive" if shock_value is not None and shock_value > 0 else ("negative" if shock_value is not None and shock_value < 0 else "unspecified"),
        "group_key": taxonomy,
    }


def _edge_company_identity(edge: dict[str, Any], summary: dict[str, Any] | None) -> dict[str, Any]:
    """Return issuer identity for an edge, preferring explicit fields then graph/summary hints."""
    merged = {**(summary or {}), **edge}
    ticker = first_present(merged, "ticker", "symbol") or edge.get("_graph_company")
    issuer_id = first_present(edge, "issuer_id", "company_id") or first_present(summary or {}, "issuer_id", "company_id") or edge.get("_graph_company") or ticker
    name = first_present(merged, "name", "issuer_name", "company_name")
    base_ticker = str(ticker).split(".", maxsplit=1)[0].upper() if ticker else None
    return {"issuer_id": str(issuer_id) if issuer_id else None, "ticker": base_ticker, "name": str(name) if name else None}


def _mechanisms_from(edge: dict[str, Any], summary: dict[str, Any] | None) -> dict[str, Any]:
    """Collect mechanism modifiers (capacity/pricing/geography/FX/contracts/hedging/pass-through)."""
    profile = (summary or {}).get("profile") if isinstance((summary or {}).get("profile"), dict) else {}
    economic = (summary or {}).get("economic_profile") if isinstance((summary or {}).get("economic_profile"), dict) else {}
    characteristics = economic.get("characteristics") if isinstance(economic.get("characteristics"), dict) else {}

    def pick(*sources: Any) -> Any:
        for source in sources:
            if source is not None and source != "" and source != [] and source != {}:
                return source
        return None

    hedging = pick(edge.get("hedging"), edge.get("hedge_basis"), profile.get("hedging"))
    return {
        "capacity_constraints": pick(edge.get("capacity_constraints"), edge.get("available_capacity"), characteristics.get("capacity")),
        "pricing_power": pick(edge.get("pricing_power"), characteristics.get("pricing_power")),
        "geographic_exposure": pick(edge.get("exposure_geography"), edge.get("geography_exposure"), profile.get("geography_sales"), profile.get("geography_production")),
        "currency_sensitivity": pick(edge.get("currency_sensitivity"), edge.get("fx_sensitivity"), characteristics.get("currency_exposure")),
        "contractual_protections": pick(edge.get("contractual_protections"), edge.get("contract_lock"), edge.get("locked_until_period")),
        "hedging": hedging,
        "hedge_coverage": _num(first_present(edge, "hedge_coverage")),
        "cost_pass_through": pick(edge.get("cost_pass_through"), edge.get("pass_through")),
        "pass_through": _num(first_present(edge, "pass_through")),
        "substitution": pick(edge.get("substitution"), edge.get("substitute_products")),
        "affected_share": _num(first_present(edge, "affected_share")),
        "mitigating_factors": _strings(edge.get("mitigating_factors")),
    }


def _classify_edge(edge: dict[str, Any], unresolved_applicability: bool) -> tuple[str, str, float | None, list[str]]:  # pylint: disable=too-many-return-statements
    """Return (evidence_basis, method, usable_magnitude, reasons) applying A-F safeguards."""
    method = _normalize_method(first_present(edge, "estimation_method", "method", "estimation_method_label"))
    magnitude, unit, _basis = _edge_sensitivity(edge)
    evidence = _evidence_ids(edge.get("supporting_evidence_ids"), edge.get("evidence_ids"), edge.get("evidence"), edge.get("evidence_id"), edge.get("source_url"))
    reasons: list[str] = []
    if unresolved_applicability:
        reasons.append("company-specific applicability is unresolved; any magnitude is not presented as verified for this company")
        return "unresolved_applicability", method, None, reasons
    if method in ("A", "B", "C", "D"):
        if not evidence:
            reasons.append("numeric effect refused: methods A-D require traceable evidence ids (existing build_economic_relationship safeguard)")
            return "qualitative_only", method, None, reasons
        if magnitude is None:
            reasons.append("no numeric sensitivity supplied by the existing edge; kept qualitative rather than inventing a coefficient")
            return "qualitative_only", method, None, reasons
        basis = _METHOD_TO_EVIDENCE_BASIS[method]
        if method == "A":
            reasons.append("direct disclosed sensitivity (method A) with traceable evidence")
        elif method == "B":
            reasons.append("derived from reported inputs (method B) with traceable evidence")
        elif method == "C":
            reasons.append("historical empirical estimate (method C) with traceable evidence")
        else:
            reasons.append("comparable-company evidence (method D) with traceable evidence")
        if unit is None and str(edge.get("financial_line") or "") in ("cogs", "revenue", "capex", "working_capital", "financing_cost", "opex"):
            reasons.append("magnitude unit unresolved for an absolute financial-line effect; value preserved but flagged")
        return basis, method, magnitude, reasons
    if method == "E":
        assumption_range = edge.get("assumption_range")
        if assumption_range:
            reasons.append("explicit analyst assumption range supplied (method E); treated as conditional scenario, not a disclosed fact")
            return "conditional_scenario", method, magnitude, reasons
        reasons.append("method E without an explicit assumption range cannot support a numeric magnitude")
        return "explicit_assumption", method, None, reasons
    reasons.append("qualitative-only relationship (method F or unspecified); no numeric coefficient invented")
    return "qualitative_only", method, None, reasons


def _role_for(edge: dict[str, Any], direction: str, beneficiary_status: str | None) -> str:  # pylint: disable=too-many-return-statements
    """Derive the company role for this development."""
    if beneficiary_status == "supported_potential_beneficiary":
        return "potential_beneficiary"
    if beneficiary_status:
        return "potential_beneficiary_unverified"
    explicit = str(first_present(edge, "role", "company_role", "relationship_role") or "")
    if explicit:
        return explicit
    text = " ".join(str(edge.get(k) or "") for k in ("scope", "category", "mechanism", "substitution", "cause_id")).lower()
    if "supplier" in text or "vendor" in text or "feedstock" in text:
        return "supplier"
    if "customer" in text:
        return "customer"
    if "substitut" in text:
        return "substitute_provider"
    if "competitor" in text or "disadvantaged" in text:
        return "disadvantaged_competitor" if direction == "negative" else "competitor"
    if classify_exposure_scope(edge) in ("supplier", "customer", "manufacturing"):
        return classify_exposure_scope(edge)
    return "directly_affected" if direction != "unknown" else "indirectly_affected"


def trace_transmission(  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    *,
    development: dict,
    dependency_graph: dict | None = None,
    company_summaries: dict | None = None,
    event_assessment: dict | None = None,
    portfolio_positions: list[dict] | None = None,
) -> dict[str, Any]:
    """Trace one development through factor, operating driver, financial lines to portfolio exposure.

    Existing dependency/event edges are normalized and reused (including the A-F
    estimation hierarchy and beneficiary-capture safeguards). Missing coefficients
    remain qualitative/unresolved; no sensitivity, probability or valuation effect
    is invented. A shared factor can affect companies in opposite directions via
    per-company edge signs.
    """
    development = development if isinstance(development, dict) else {}
    ref = _development_ref(development)
    summaries = _company_summaries_map(company_summaries)
    edges = _collect_dependency_graph_edges(dependency_graph)
    # Edges embedded in company summaries are also existing evidence (not a new engine).
    for key, summary in summaries.items():
        for edge in _edges_from_company_doc(key, summary):
            if edge not in edges:
                edges.append(edge)
    # Event-assessment relationships (build_event_company_assessment shape) are existing edges too.
    assessment = event_assessment if isinstance(event_assessment, dict) else {}
    assessment_relationships: list[dict[str, Any]] = []
    if isinstance(assessment.get("relationships"), list):
        assessment_relationships = [dict(r) for r in assessment["relationships"] if isinstance(r, dict)]
    for row in assessment_relationships:
        edges.append({**row, "_graph_company": row.get("company_id") or row.get("_graph_company")})
    # Beneficiary candidates through the existing capture safeguard.
    beneficiary_rows: list[dict[str, Any]] = []
    beneficiary_candidates = assessment.get("beneficiary_candidates") or assessment.get("beneficiaries") or development.get("beneficiary_candidates") or []
    if isinstance(beneficiary_candidates, dict) and isinstance(beneficiary_candidates.get("candidates"), list):
        beneficiary_candidates = beneficiary_candidates["candidates"]
    if isinstance(beneficiary_candidates, list) and beneficiary_candidates:
        event_for_beneficiaries = {**development, "canonical_event_id": ref.get("event_id") or ref.get("development_id"), "event_category": ref.get("category")}
        try:
            assessed = assess_beneficiary_candidates(event_for_beneficiaries, [dict(c) for c in beneficiary_candidates if isinstance(c, dict)])
            beneficiary_rows = list(assessed.get("candidates") or [])
        except (ValidationError, ValueError, TypeError, KeyError):
            beneficiary_rows = []
    factor = _factor_for(development, ref, edges)
    # Channel template from the existing event-transmission machinery when no edges cover a company.
    channel_rows = channels_for_event({"event_category": ref.get("category")}) if ref.get("category") else []

    # Applicability unresolved companies from the event assessment (geopolitical/relevance layers).
    geo_unresolved: set[str] = set()
    geo_block = assessment.get("geopolitical_exposure") if isinstance(assessment.get("geopolitical_exposure"), dict) else {}
    if geo_block.get("applicability_status") in ("unresolved_applicability", "geographic_exposure_only", "geographic_exposure_without_direct_scope_match"):
        cid = str(geo_block.get("company_id") or "").upper()
        if cid:
            geo_unresolved.add(cid)

    companies_map: dict[str, dict[str, Any]] = {}
    unresolved: list[str] = []

    def ensure_company(identity: dict[str, Any]) -> dict[str, Any]:
        key = str(identity.get("issuer_id") or identity.get("ticker") or "unknown").upper()
        row = companies_map.setdefault(
            key,
            {
                "issuer_id": identity.get("issuer_id"),
                "ticker": identity.get("ticker"),
                "name": identity.get("name"),
                "role": "indirectly_affected",
                "direction": "unknown",
                "evidence_basis": "qualitative_only",
                "magnitude": None,
                "unit": None,
                "timing": {},
                "mechanisms": [],
                "mechanism_details": {},
                "evidence_ids": [],
                "sources": [],
                "applicability": "unresolved",
                "reasons": [],
                "_directions": [],
                "_bases": [],
                "_methods": [],
            },
        )
        if identity.get("name") and not row.get("name"):
            row["name"] = identity["name"]
        return row

    def record_edge(edge: dict[str, Any]) -> None:
        summary = _summary_for(summaries, edge)
        identity = _edge_company_identity(edge, summary)
        company = ensure_company(identity)
        unresolved_here = str(identity.get("issuer_id") or "").upper() in geo_unresolved or str(edge.get("status") or "").lower() in ("hypothesis", "unresolved")
        basis, method, magnitude, reasons = _classify_edge(edge, unresolved_here)
        direction = _edge_direction(edge)
        # Shock sign flips the factor-to-company direction when a signed factor move is supplied.
        if factor.get("shock_value") is not None and float(factor["shock_value"]) < 0 and direction in ("positive", "negative"):
            direction = "negative" if direction == "positive" else "positive"
        role = _role_for(edge, direction, None)
        company["role"] = role if company.get("_directions") == [] else company["role"]
        company["_directions"].append(direction)
        company["_bases"].append(basis)
        company["_methods"].append(method)
        if magnitude is not None and company.get("magnitude") is None:
            company["magnitude"] = magnitude
            _m, unit, period_basis = _edge_sensitivity(edge)
            company["unit"] = unit
            if period_basis:
                company["unit_period_basis"] = period_basis
            company["sensitivity"] = edge.get("sensitivity") if isinstance(edge.get("sensitivity"), dict) else {"base": magnitude, "unit": unit}
        company["timing"] = _timing(edge) if not company["timing"] else company["timing"]
        mechanism_text = str(first_present(edge, "mechanism", "effect", "effect_id") or "")
        if mechanism_text and mechanism_text not in company["mechanisms"]:
            company["mechanisms"].append(mechanism_text)
        details = _mechanisms_from(edge, summary)
        for key, value in details.items():
            if value is not None and company["mechanism_details"].get(key) is None:
                company["mechanism_details"][key] = value
        evidence = _evidence_ids(edge.get("supporting_evidence_ids"), edge.get("evidence_ids"), edge.get("evidence"), edge.get("evidence_id"), edge.get("source_url"), edge.get("source"))
        for eid in evidence:
            if eid not in company["evidence_ids"]:
                company["evidence_ids"].append(eid)
        source = first_present(edge, "source", "estimation_methodology")
        if source and str(source) not in company["sources"]:
            company["sources"].append(str(source))
        financial_line = str(first_present(edge, "financial_line", "effect_id") or "")
        if financial_line and financial_line not in company.get("financial_lines", []):
            company.setdefault("financial_lines", []).append(financial_line)
        company["reasons"].extend(reasons)
        if basis == "unresolved_applicability":
            company["applicability"] = "unresolved"
        unresolved.extend([f"{identity.get('issuer_id') or identity.get('ticker')}: {reason}" for reason in reasons if basis in ("unresolved_applicability", "qualitative_only")])

    for edge in edges:
        record_edge(edge)

    # Beneficiary candidates without edges still appear, gated by the existing safeguard.
    for row in beneficiary_rows:
        cid = str(row.get("company_id") or "unknown")
        summary = _summary_for(summaries, {"issuer_id": cid, "ticker": cid})
        identity = _edge_company_identity({"issuer_id": cid, "ticker": cid}, summary)
        company = ensure_company(identity)
        status = str(row.get("status") or "")
        if status == "supported_potential_beneficiary":
            company["role"] = "potential_beneficiary"
            company["direction"] = "positive"
            company["_directions"] = ["positive"] if not company["_directions"] else company["_directions"]
            company["evidence_basis"] = "evidence_based_estimated" if row.get("evidence_ids") else company.get("evidence_basis", "qualitative_only")
            company["applicability"] = "unresolved"
            company["reasons"].extend(
                ["beneficiary capture supported by existing assess_beneficiary_candidates (mechanism + evidence + capacity); research candidate only, not an automatic opportunity"]
            )
        else:
            company["role"] = "potential_beneficiary_unverified"
            company["evidence_basis"] = "unresolved_applicability"
            company["applicability"] = "unresolved"
            company["reasons"].extend(
                [f"beneficiary refused/unverified by existing safeguard ({status}): {'; '.join(row.get('rejection_reasons') or [])}; competitor weakness alone does not prove capture capacity"]
            )
            unresolved.append(f"{cid}: beneficiary_unverified:{status}")
        if row.get("why_it_could_benefit") and str(row["why_it_could_benefit"]) not in company["mechanisms"]:
            company["mechanisms"].append(str(row["why_it_could_benefit"]))
        for eid in row.get("evidence_ids") or []:
            if eid not in company["evidence_ids"]:
                company["evidence_ids"].append(eid)

    # Companies named only in summaries/assessment with no edge remain qualitative-unresolved.
    handled_keys = set(companies_map)
    summary_keys = list(summaries.keys())
    assessment_company = assessment.get("company_id") or (assessment.get("relevance") or {}).get("company_id") if isinstance(assessment.get("relevance"), dict) else assessment.get("company_id")
    extra_ids: list[str] = []
    if assessment_company:
        extra_ids.append(str(assessment_company))
    # Only surface summary-only companies when the development/assessment names them or edges are absent
    # for the whole transmission (otherwise every summary would be asserted as affected).
    if not edges and not beneficiary_rows:
        extra_ids.extend(summary_keys)
        for channel in channel_rows:
            # Reuse the existing relationship builder (method F) so refusals/shape stay canonical.
            try:
                rel = build_economic_relationship(
                    event_id=ref.get("event_id") or ref.get("development_id"),
                    cause=str(ref.get("category") or "event"),
                    effect=str(channel.get("factor_channel") or "economic_channel"),
                    direction=str(channel.get("default_direction") or "mixed"),
                    mechanism=str(channel.get("mechanism") or "mechanism must be established from evidence"),
                    scope="hypothesis",
                    financial_line=str(channel.get("financial_line") or "revenue"),
                    method="F",
                    estimation_methodology="channel template only; no numeric coefficient without company evidence",
                    confidence="low",
                    unresolved_inputs=["company-specific magnitude and exposure share require evidence"],
                )
                if rel.get("refusals"):
                    unresolved.append(f"channel_template:{rel['refusals']}")
            except (ValidationError, ValueError, TypeError, KeyError):
                pass
    for cid in dict.fromkeys(extra_ids):
        if not cid or cid.upper() in {k.upper() for k in handled_keys}:
            continue
        summary = _summary_for(summaries, {"issuer_id": cid, "ticker": cid})
        identity = _edge_company_identity({"issuer_id": cid, "ticker": cid}, summary)
        company = ensure_company(identity)
        company["role"] = "indirectly_affected"
        company["evidence_basis"] = "unresolved_applicability"
        company["applicability"] = "unresolved"
        company["reasons"].append("no existing dependency edge/relationship supplied for this company; applicability and magnitude unresolved, not zero")
        company["_directions"] = ["unknown"]
        if channel_rows:
            for channel in channel_rows:
                if channel.get("mechanism") and str(channel["mechanism"]) not in company["mechanisms"]:
                    company["mechanisms"].append(str(channel["mechanism"]))
                if channel.get("financial_line"):
                    company.setdefault("financial_lines", []).append(str(channel["financial_line"]))
        unresolved.append(f"{cid}: no_existing_edge_supplied")

    # Finalize per-company direction/basis (mixed when edges disagree).
    companies: list[dict[str, Any]] = []
    for key in sorted(companies_map):
        company = companies_map[key]
        directions = [d for d in company.pop("_directions", []) if d and d != "unknown"]
        if company.get("direction") in ("positive", "negative") and company["direction"] not in directions:
            directions.append(company["direction"])
        uniq = list(dict.fromkeys(directions))
        company["direction"] = uniq[0] if len(uniq) == 1 else ("mixed" if len(uniq) > 1 else "unknown")
        bases = [b for b in company.pop("_bases", []) if b in EVIDENCE_BASES]
        methods = company.pop("_methods", [])
        if company.get("evidence_basis") == "unresolved_applicability" and "unresolved_applicability" in bases:
            pass
        elif bases:
            # Weakest-link presentation: unresolved > qualitative > conditional > estimated > verified.
            company["evidence_basis"] = min(bases, key=lambda b: _BASIS_RANK.get(b, 1))
        company["methods"] = list(dict.fromkeys(methods))
        company["method_labels"] = {m: METHOD_LABELS.get(m) for m in company["methods"]}
        if company.get("evidence_basis") == "unresolved_applicability":
            company["applicability"] = "unresolved"
            company["magnitude"] = None
        elif company.get("evidence_basis") == "verified_numeric" and company.get("applicability") != "verified":
            company["applicability"] = "verified" if "_directions" not in company else company["applicability"]
            # A verified numeric edge with evidence establishes applicability for that channel.
            if any(m in ("A", "B") for m in methods):
                company["applicability"] = "verified"
        company["reasons"] = list(dict.fromkeys(company.get("reasons") or []))
        company["evidence_ids"] = list(dict.fromkeys(company.get("evidence_ids") or []))
        company.setdefault("financial_lines", [])
        companies.append(company)
    companies.sort(key=lambda row: (str(row.get("issuer_id") or ""), str(row.get("ticker") or "")))

    # Portfolio exposure via the existing event-portfolio resolver (weights only as public-safe output).
    if portfolio_positions is None:
        portfolio_exposure: dict[str, Any] = {
            "status": "unavailable",
            "reason": "portfolio_positions_not_supplied; exposure weights unknown, not zero",
            "by_direction": {},
            "affected_weight": None,
            "held_companies": [],
        }
    else:
        resolved = resolve_event_portfolio_positions({"positions": portfolio_positions})
        weight_by_key: dict[str, float | None] = {}
        # Prefer explicit supplied weights; fall back to resolver-computed NAV weights.
        for raw_pos in portfolio_positions or []:
            if not isinstance(raw_pos, dict):
                continue
            raw_weight = _num(first_present(raw_pos, "nav_weight", "weight", "weight_fraction"))
            if raw_weight is None:
                pct = _num(first_present(raw_pos, "nav_weight_pct", "weight_pct", "weight_percent"))
                raw_weight = round(pct / 100.0, 6) if pct is not None else None
            for candidate in (raw_pos.get("issuer_id"), raw_pos.get("company_id"), raw_pos.get("ticker"), raw_pos.get("symbol")):
                if candidate and raw_weight is not None:
                    weight_by_key[str(candidate).upper()] = raw_weight
                    weight_by_key[str(candidate).split(".", maxsplit=1)[0].upper()] = raw_weight
        for pos in resolved.get("positions") or []:
            for candidate in (pos.get("issuer_id"), pos.get("ticker")):
                if candidate and str(candidate).upper() not in weight_by_key:
                    weight_by_key[str(candidate).upper()] = _num(pos.get("nav_weight"))
                    weight_by_key[str(candidate).split(".", maxsplit=1)[0].upper()] = _num(pos.get("nav_weight"))
        by_direction: dict[str, dict[str, Any]] = {}
        held: list[str] = []
        for company in companies:
            keys = [str(company.get("issuer_id") or "").upper(), str(company.get("ticker") or "").upper()]
            weight = next((weight_by_key[k] for k in keys if k in weight_by_key), None)
            company["held"] = weight is not None
            company["nav_weight"] = weight
            if weight is not None:
                held.append(str(company.get("issuer_id") or company.get("ticker")))
                bucket = by_direction.setdefault(company["direction"], {"weight": 0.0, "known_weight": True, "issuers": []})
                if weight is not None:
                    bucket["weight"] = round(float(bucket["weight"]) + float(weight), 6)
                bucket["issuers"].append(company.get("issuer_id") or company.get("ticker"))
        affected_weight = round(sum(float(b["weight"]) for b in by_direction.values()), 6) if by_direction else 0.0
        portfolio_exposure = {
            "status": "available" if held else "available_no_held_companies_identified",
            "total_nav": resolved.get("total_nav"),
            "denominator_basis": resolved.get("denominator_basis"),
            "held_companies": held,
            "by_direction": by_direction,
            "affected_weight": affected_weight,
            "weight_basis": "nav_weight from resolve_event_portfolio_positions; absolute private amounts are not copied into this briefing output",
            "note": "Opposite per-company signs are preserved (e.g. an oil producer can gain while an airline loses from the same factor); weights are summed only within each direction bucket.",
        }

    # Chain stages reuse channel/edge facts; the weakest stage governs quantification honesty.
    financial_lines = sorted({line for c in companies for line in (c.get("financial_lines") or []) if line})
    driver_labels = sorted({m for c in companies for m in (c.get("mechanisms") or []) if m})
    chain = [
        {
            "step": 1,
            "stage": "development",
            "label": ref.get("title"),
            "event_id": ref.get("event_id") or ref.get("development_id"),
            "category": ref.get("category"),
            "evidence_basis": "qualitative_only" if ref.get("category") == "unclassified" else "evidence_based_estimated",
            "evidence_ids": ref.get("source_ids") or [],
        },
        {
            "step": 2,
            "stage": "economic_factor",
            "factor_id": factor.get("factor_id"),
            "label": factor.get("name"),
            "taxonomy": factor.get("taxonomy"),
            "unit": factor.get("unit"),
            "shock_value": factor.get("shock_value"),
            "shock_direction": factor.get("shock_direction"),
            "group_key": factor.get("group_key"),
            "evidence_basis": "verified_numeric" if factor.get("shock_value") is not None else "qualitative_only",
        },
        {
            "step": 3,
            "stage": "company_operating_driver",
            "drivers": driver_labels[:10],
            "company_count": len(companies),
            "evidence_basis": "qualitative_only",
            "note": "Operating drivers reused from existing edges/channels; no new driver is invented.",
        },
        {"step": 4, "stage": "financial_statement_line", "financial_lines": financial_lines, "lines": financial_lines, "evidence_basis": "qualitative_only"},
        {
            "step": 5,
            "stage": "cash_flow_impact",
            "direction_by_company": {str(c.get("issuer_id") or c.get("ticker")): c.get("direction") for c in companies},
            "magnitude_available": any(c.get("magnitude") is not None for c in companies),
            "evidence_basis": min((c.get("evidence_basis") for c in companies), key=lambda b: _BASIS_RANK.get(b, 1)) if companies else "unresolved_applicability",
            "note": "Cash-flow magnitudes are shown per company only where an existing verified/estimated edge supplies them; otherwise the impact direction/mechanism is qualitative.",
        },
        {
            "step": 6,
            "stage": "intrinsic_valuation_impact",
            "valuation_sensitivities": {str(c.get("issuer_id") or c.get("ticker")): c.get("sensitivity") for c in companies if c.get("sensitivity")},
            "evidence_basis": "conditional_scenario" if any(c.get("evidence_basis") == "conditional_scenario" for c in companies) else "qualitative_only",
            "note": "Intrinsic-value impact is not re-estimated here; it follows only from supplied valuation sensitivities or remains conditional/qualitative.",
        },
        {
            "step": 7,
            "stage": "portfolio_exposure",
            "status": portfolio_exposure.get("status"),
            "affected_weight": portfolio_exposure.get("affected_weight"),
            "by_direction": portfolio_exposure.get("by_direction") if isinstance(portfolio_exposure.get("by_direction"), dict) else {},
            "evidence_basis": "verified_numeric" if portfolio_exposure.get("status", "").startswith("available") else "unresolved_applicability",
        },
    ]
    if not edges:
        unresolved.append("no_existing_dependency_edges_supplied; transmission beyond the factor stage is template/qualitative only")
        chain[2]["evidence_basis"] = "unresolved_applicability"
        chain[3]["evidence_basis"] = "unresolved_applicability"
    return {
        "schema": "m7_6_transmission_v1",
        "development_ref": ref,
        "factor": factor,
        "chain": chain,
        "companies": companies,
        "unresolved": list(dict.fromkeys(unresolved)),
        "portfolio_exposure": portfolio_exposure,
        "note": (
            "Built by normalizing existing dependency/event edges (A-F hierarchy preserved). No numerical sensitivity, duration or "
            "valuation effect was invented; competitor-beneficiary claims require capacity/substitution/capture evidence via assess_beneficiary_candidates."
        ),
    }


__all__ = ["trace_transmission"]
