"""Investor-first holdings and recommended-weights HTML fragments.

Two body-only renderers over the canonical integrated report object
(:func:`render_holdings` / :func:`render_weights`), meant to be injected as
trusted markup into the parent integrated HTML report (e.g. via
``section_extras``).  They never reopen caches or analysis files: every value
comes from the report dict handed in by the caller.

Exact per-issuer research metrics (accepted research as-of, actual
scope/depth, dependency counts and recorded AI cost in USD) are read from
the assembly block ``integrated["investor_holdings"]["rows"]`` when present
(new reports, built by ``integrated.build_integrated_analysis``).  For older
frozen reports without that block the same fields are derived best-effort
from ``security_assessments`` and the plan/execution rows already in the
report; anything not recorded there is shown as unavailable/unknown rather
than invented.  Dates, depths, statements-only scope and artifact USD are
published only on affirmative accepted/successful provenance: cache
candidates, rejected, failed and deferred runs never publish a date or an
achieved depth (requested depth is labelled as requested).

Definitions (also rendered as footnotes under each table):

* *Accepted research as-of* is the accepted artifact's own as-of date (its
  data cutoff), never the portfolio as-of date and never a wall-clock run
  time.
* *Actual scope/depth* is the depth the accepted artifact actually achieved
  (``achieved_depth`` / artifact ``research_depth``, or positively completed
  ``statements only``); requested/planned/target depth is shown separately
  and never substituted for an actual result.
* *Dependencies found* counts accepted economic dependency edges in the
  company's research: the total is split into quantitative edges (with a
  quantified sensitivity) and qualitative edges (non-quantified).  It is
  not a portfolio factor exposure.
* *Artifact AI cost (USD)* is the per-artifact recorded cost estimate in
  the research artifact's ``ai_usage`` (not cumulative run cost, and not a
  settled invoice unless labelled actual basis).  A positively completed
  statements-only acquisition is a real ``$0.00`` zero; missing USD is
  ``Unavailable`` (``unknown``, or ``partial`` when only an EUR estimate
  fallback exists for the run).

The detailed audit (execution cost bases in EUR, optimizer vs implementable
weights, risk contributions, coverage funnel) stays in the parent report;
these fragments are the focused investor view over the same canonical data.
"""

# pylint: disable=line-too-long,too-many-lines
from __future__ import annotations

import html
from collections.abc import Callable, Mapping
from typing import Any

from ..coercion import parse_date, to_float
from ..formatting import format_number, format_ratio_percent
from ..reporting.research_html import _data_table

__all__ = ["render_holdings", "render_weights"]

_UNAVAILABLE = "Unavailable"
_DEPTHS = ("quick", "standard", "deep")
_NO_ACTION = frozenset({"do_nothing", "wait", "deferred_pending_research", ""})
# Direct USD field names, in priority order, on execution/assessment/assembly rows.
_USD_FIELDS = (
    "recorded_ai_spend_usd",
    "actual_cost_usd",
    "ai_spend_usd",
    "estimated_cost_usd",
    "estimated_ai_cost_usd",
)


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _num(value: Any) -> float | None:
    return to_float(value)


def _mapping(report: Mapping[str, Any], *keys: str) -> dict[str, Any]:
    """First dict found walking ``keys`` from ``report`` (empty dict if none)."""
    current: Any = report
    for key in keys:
        if not isinstance(current, Mapping):
            return {}
        current = current.get(key)
    return current if isinstance(current, Mapping) else {}


def _integrated(report: Mapping[str, Any]) -> dict[str, Any]:
    return _mapping(report, "integrated")


def _nav(report: Mapping[str, Any]) -> float | None:
    for candidate in (
        _mapping(_integrated(report), "executive_summary").get("nav"),
        _mapping(report, "summary").get("nav"),
        _mapping(_integrated(report), "accounting_and_nav").get("nav"),
        _mapping(_mapping(_integrated(report), "portfolio_sources"), "combined").get("nav"),
    ):
        value = _num(candidate)
        if value is not None:
            return value
    return None


def _base_currency(report: Mapping[str, Any]) -> str:
    for candidate in (
        report.get("base_currency"),
        _mapping(_integrated(report), "portfolio_sources").get("base_currency"),
        _mapping(report, "summary").get("base_currency"),
    ):
        if candidate:
            return str(candidate)
    return ""


def _date_iso(value: Any) -> str | None:
    """ISO calendar date for a recorded research timestamp, else ``None``."""
    parsed = parse_date(value)
    return parsed.isoformat() if parsed is not None else None


def _first_usd(*rows: Mapping[str, Any]) -> tuple[float | None, str | None]:
    """First direct USD spend field across ``rows`` (``(value, field)``)."""
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        for field in _USD_FIELDS:
            if field in row:
                value = _num(row.get(field))
                if value is not None:
                    return value, field
    return None, None


def _rows_by_key(rows: Any, *fields: str) -> dict[str, dict[str, Any]]:
    """Map rows by each id-like field, exact and upper-cased."""
    result: dict[str, dict[str, Any]] = {}
    if not isinstance(rows, (list, tuple)):
        return result
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        for field in fields:
            value = row.get(field)
            if value:
                result[str(value)] = dict(row)
                result[str(value).upper()] = dict(row)
    return result


def _find(by_key: Mapping[str, dict[str, Any]], *candidates: Any) -> dict[str, Any]:
    for candidate in candidates:
        if candidate:
            found = by_key.get(str(candidate)) or by_key.get(str(candidate).upper())
            if found:
                return found
    return {}


def _plan_and_execution(report: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """``(plan_by_key, execution_by_key, non_eligible_by_key)`` from the report."""
    research = _mapping(_integrated(report), "research")
    plan = research.get("plan") if isinstance(research.get("plan"), Mapping) else {}
    execution = research.get("execution") if isinstance(research.get("execution"), Mapping) else {}
    plan_by_key = _rows_by_key(plan.get("issuers"), "issuer_id", "ticker")
    exec_by_key = _rows_by_key(execution.get("issuers"), "issuer_id", "ticker")
    non_eligible_by_key = _rows_by_key(plan.get("non_eligible"), "issuer_id", "ticker")
    return plan_by_key, exec_by_key, non_eligible_by_key


def _audit_by_issuer(report: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    per_security = _mapping(_integrated(report), "risk_decision_audit").get("per_security")
    result: dict[str, dict[str, Any]] = {}
    if isinstance(per_security, (list, tuple)):
        for row in per_security:
            if not isinstance(row, Mapping):
                continue
            for candidate in (row.get("issuer_id"), row.get("symbol"), row.get("asset_id")):
                if candidate:
                    key = str(candidate)
                    result[key] = dict(row)
                    result[key.upper()] = dict(row)
                    result[f"issuer:{key}"] = dict(row)
                    result[f"issuer:{key.upper()}"] = dict(row)
    return result


def _source_asset_classes(report: Mapping[str, Any]) -> dict[str, str]:
    """Symbol (upper) -> asset class from the portfolio-sources holdings."""
    holdings = _mapping(_integrated(report), "portfolio_sources").get("holdings")
    result: dict[str, str] = {}
    if isinstance(holdings, (list, tuple)):
        for row in holdings:
            if isinstance(row, Mapping) and row.get("symbol") and row.get("asset_class"):
                result[str(row["symbol"]).upper()] = str(row["asset_class"])
    return result


_SUCCESSFUL_EXEC = frozenset({"cached", "researched", "cached_reused", "skipped_completed"})
_ACTUAL_COST_BASES = frozenset({"actual_ai_settled", "actual_reported"})


def _exec_class(exec_row: Mapping[str, Any] | None) -> str:
    """Execution provenance class: accepted / deferred / failed / unknown."""
    status = str((exec_row or {}).get("status") or "")
    if status in _SUCCESSFUL_EXEC:
        return "accepted"
    if status.startswith("deferred"):
        return "deferred"
    if status:
        return "failed"
    return "unknown"


def _assessment_accepted(assessment: Mapping[str, Any]) -> bool:
    """Affirmative artifact provenance from an assessment record alone."""
    return bool(
        assessment.get("as_of")
        and str(assessment.get("research_outcome") or "") not in {"failed", "missing", "excluded"}
        and assessment.get("status") != "insufficient_evidence"
    )


def _spend_kind_for(row: Mapping[str, Any], usd: float | None, field: str | None = None) -> str | None:
    """``actual`` / ``estimate`` / ``None`` for an artifact USD value.

    Artifact ``ai_usage`` USD is a recorded estimate (a per-analysis
    estimate at creation, not cumulative cost); only a direct USD field on
    an actual cost basis (``actual_ai_settled`` / ``actual_reported``)
    counts as actual.
    """
    if usd is None:
        return None
    explicit = str(row.get("recorded_ai_spend_kind") or "").strip().lower()
    if explicit in {"actual", "estimate"}:
        return explicit
    basis = str(row.get("recorded_ai_spend_basis") or "")
    if basis == "statements_only_no_ai":
        return None
    source_field = field or basis
    if "estimated" in source_field:
        return "estimate"
    if str(row.get("cost_basis") or "") in _ACTUAL_COST_BASES and source_field.startswith(("actual", "recorded")):
        return "actual"
    return "estimate"


def _spend_status(row: Mapping[str, Any], usd: float | None) -> tuple[str, str | None]:
    """Classify a USD value as recorded / real zero / partial / unknown."""
    provenance = str(row.get("research_provenance") or "")
    explicit = str(row.get("recorded_ai_spend_status") or "").strip().lower()
    if explicit in {"recorded", "real_zero", "partial", "unknown"}:
        basis = str(row["recorded_ai_spend_basis"]) if row.get("recorded_ai_spend_basis") else None
        if explicit == "real_zero" and basis == "statements_only_no_ai" and provenance in {"failed", "deferred", "none", "unknown"}:
            return "unknown", None
        return explicit, basis
    if usd is not None:
        return ("real_zero" if usd == 0.0 else "recorded"), None
    cost_basis = str(row.get("cost_basis") or "")
    if cost_basis == "estimated_fallback" or str(row.get("spend_type") or "") == "estimated_fallback":
        return "partial", None
    if str(row.get("acquisition_kind") or "") == "statements_only" and provenance == "accepted":
        # Positively completed deterministic statements acquisition ran no AI.
        return "real_zero", "statements_only_no_ai"
    return "unknown", None


def _dependencies_from_assessment(assessment: Mapping[str, Any], *, no_company: bool) -> dict[str, Any]:
    component = {}
    components = assessment.get("components")
    if isinstance(components, Mapping) and isinstance(components.get("economic_exposure"), Mapping):
        component = components["economic_exposure"]
    if component.get("state") == "available" or any(
        component.get(key) is not None for key in ("accepted_edges", "quantitative_edges", "qualitative_edges")
    ):
        quantitative = _num(component.get("quantitative_edges"))
        qualitative = _num(component.get("qualitative_edges"))
        found = _num(component.get("accepted_edges"))
        if found is None and quantitative is not None and qualitative is not None:
            found = quantitative + qualitative
        return {
            "found": None if found is None else int(found),
            "quantitative": None if quantitative is None else int(quantitative),
            "qualitative": None if qualitative is None else int(qualitative),
            "state": "available",
        }
    if no_company:
        return {"found": None, "quantitative": None, "qualitative": None, "state": "no_company_research"}
    return {"found": None, "quantitative": None, "qualitative": None, "state": "unknown"}


def _fallback_holdings_rows(report: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Issuer-level holdings derived from assessments (older frozen reports)."""
    assessments = report.get("security_assessments")
    if not isinstance(assessments, (list, tuple)):
        assessments = _integrated(report).get("security_assessments") or []
    plan_by_key, exec_by_key, non_eligible_by_key = _plan_and_execution(report)
    audit_by_issuer = _audit_by_issuer(report)
    # Older frozen reports carry achieved/target depth on valuation rows
    # rather than on the assessments; they are still canonical report data.
    valuation_by_key = _rows_by_key(_mapping(_integrated(report), "valuation").get("rows"), "issuer_id", "ticker")
    asset_by_symbol = _source_asset_classes(report)
    nav = _nav(report)
    rows: list[dict[str, Any]] = []
    for assessment in assessments:
        if not isinstance(assessment, Mapping):
            continue
        issuer_id = str(assessment.get("issuer_id") or assessment.get("ticker") or "")
        if not issuer_id:
            continue
        ticker = str(assessment.get("ticker") or assessment.get("analysis_ticker") or issuer_id)
        exec_row = _find(exec_by_key, issuer_id, assessment.get("analysis_ticker"), ticker)
        plan_row = _find(plan_by_key, issuer_id, assessment.get("analysis_ticker"), ticker)
        non_eligible = _find(non_eligible_by_key, issuer_id, ticker)
        audit_row = _find(audit_by_issuer, issuer_id, ticker)
        valuation_row = _find(valuation_by_key, issuer_id, ticker)
        listings = assessment.get("listings") if isinstance(assessment.get("listings"), (list, tuple)) else []
        listing_rows = [row for row in listings if isinstance(row, Mapping)]
        value: float | None = None
        if listing_rows:
            parts = [_num(row.get("market_value_base")) for row in listing_rows]
            if any(part is not None for part in parts):
                value = sum(part or 0.0 for part in parts)
        weight = (value / nav) if value is not None and nav else None
        if weight is None:
            weight = _num(audit_row.get("current_weight_nav"))
        if weight is None and _num(non_eligible.get("nav_weight")) is not None:
            weight = _num(non_eligible.get("nav_weight"))
            if value is None and nav is not None and weight is not None:
                value = round(weight * nav, 2)
        research_eligible = assessment.get("research_eligible")
        if not isinstance(research_eligible, bool):
            research_eligible = False if non_eligible else None
        no_company = research_eligible is False or bool(non_eligible)
        asset_class = (
            assessment.get("asset_class")
            or non_eligible.get("asset_class")
            or audit_row.get("asset_class")
            or next(
                (asset_by_symbol[str(row.get("symbol")).upper()] for row in listing_rows if str(row.get("symbol") or "").upper() in asset_by_symbol),
                None,
            )
        )
        exec_class = _exec_class(exec_row)
        assessment_ok = _assessment_accepted(assessment)
        accepted = exec_class not in {"failed", "deferred"} and (
            assessment_ok
            or (
                exec_class == "accepted"
                and (
                    exec_row.get("achieved_depth") in _DEPTHS
                    or valuation_row.get("achieved_depth") in _DEPTHS
                    or bool(exec_row.get("analysis_as_of"))
                )
            )
        )
        if accepted:
            provenance = "accepted"
        elif exec_class == "deferred":
            provenance = "deferred"
        elif exec_class == "failed":
            provenance = "failed"
        elif no_company:
            provenance = "none"
        else:
            provenance = "unknown"
        # Recorded USD only (never plan/predicted costs), accepted artifacts only.
        usd, usd_field = _first_usd(assessment, exec_row)
        raw_kind = exec_row.get("acquisition_kind") or assessment.get("acquisition_kind")
        acquisition_kind = raw_kind if accepted else None
        statements_completed = accepted and acquisition_kind == "statements_only"
        if not accepted:
            usd, usd_field = None, None
        elif usd is None and statements_completed:
            usd = 0.0
        spend_probe = {**exec_row, **assessment, "research_provenance": provenance, "acquisition_kind": acquisition_kind}
        spend_status, spend_basis = _spend_status(spend_probe, usd)
        if usd is None and spend_status == "real_zero":
            usd = 0.0
        spend_kind = None if statements_completed else _spend_kind_for(spend_probe, usd, usd_field)
        if accepted:
            requested_depth = None
            achieved = exec_row.get("achieved_depth") or assessment.get("achieved_depth") or valuation_row.get("achieved_depth")
            if achieved in _DEPTHS:
                actual_depth = achieved
            elif exec_class == "accepted" and exec_row.get("research_depth") in _DEPTHS:
                actual_depth = exec_row.get("research_depth")
            elif assessment_ok and assessment.get("research_depth") in _DEPTHS:
                actual_depth = assessment.get("research_depth")
            else:
                actual_depth = None
            if assessment_ok and assessment.get("as_of"):
                # Artifact-derived assessment date beats execution/cache-candidate dates.
                last_date = _date_iso(assessment.get("as_of"))
            elif exec_class == "accepted":
                last_date = _date_iso(exec_row.get("analysis_as_of") or assessment.get("as_of") or plan_row.get("analysis_as_of"))
            else:
                last_date = None
        else:
            actual_depth = None
            last_date = None
            requested_depth = next(
                (cand for cand in (exec_row.get("research_depth"), exec_row.get("planned_depth"), plan_row.get("planned_depth")) if cand in _DEPTHS),
                None,
            )
        dependencies = _dependencies_from_assessment(assessment, no_company=no_company)
        if provenance in {"failed", "deferred"} and not no_company:
            dependencies = {"found": None, "quantitative": None, "qualitative": None, "state": "unknown"}
        rows.append(
            {
                "issuer_id": issuer_id,
                "ticker": ticker,
                "name": str(assessment.get("issuer_name") or ticker),
                "asset_class": str(asset_class) if asset_class else None,
                "research_eligible": research_eligible,
                "non_eligible_reason": non_eligible.get("reason") or assessment.get("reason"),
                "value_base": value,
                "weight_nav": weight,
                "listings_count": len(listing_rows),
                "last_research_date": last_date,
                "actual_depth": actual_depth,
                "acquisition_kind": acquisition_kind,
                "requested_depth": requested_depth,
                "research_provenance": provenance,
                "execution_status": exec_row.get("status") or None,
                "planned_depth": plan_row.get("planned_depth") or exec_row.get("planned_depth"),
                "target_depth": exec_row.get("target_depth") or assessment.get("target_depth") or plan_row.get("target_depth") or valuation_row.get("target_depth"),
                "dependencies": dependencies,
                "recorded_ai_spend_usd": usd,
                "recorded_ai_spend_status": spend_status,
                "recorded_ai_spend_basis": spend_basis,
                "recorded_ai_spend_kind": spend_kind,
                "actual_cost_eur": _num(exec_row.get("actual_cost_eur")),
                "cost_basis": exec_row.get("cost_basis"),
            }
        )
    rows.sort(key=lambda row: (-(row.get("weight_nav") or 0.0), str(row.get("name") or "").casefold()))
    return rows


def _assembly_holdings_rows(report: Mapping[str, Any]) -> list[dict[str, Any]] | None:
    """Rows from the assembly block, normalised to the renderer shape."""
    block = _mapping(_integrated(report), "investor_holdings") or _mapping(report, "investor_holdings")
    raw_rows = block.get("rows")
    if not isinstance(raw_rows, (list, tuple)) or not raw_rows:
        return None
    rows: list[dict[str, Any]] = []
    for raw in raw_rows:
        if not isinstance(raw, Mapping):
            continue
        dependencies = raw.get("dependencies") if isinstance(raw.get("dependencies"), Mapping) else {}
        provenance = str(raw.get("research_provenance") or "")
        usd_field = "recorded_ai_spend_usd" if "recorded_ai_spend_usd" in raw else None
        usd = _num(raw.get("recorded_ai_spend_usd"))
        if usd is None:
            usd, usd_field = _first_usd(raw)
        if provenance in {"failed", "deferred"}:
            # Defence in depth: never publish artifact metrics from a failed/deferred row.
            usd, usd_field = None, None
            spend_status = "partial" if str(raw.get("cost_basis") or "") == "estimated_fallback" else "unknown"
            spend_basis = None
        else:
            spend_status, spend_basis = _spend_status(raw, usd)
            if usd is None and spend_status == "real_zero":
                usd = 0.0
        spend_kind = None if spend_basis == "statements_only_no_ai" else _spend_kind_for(raw, usd, usd_field)
        found_raw = _num(dependencies.get("found"))
        if found_raw is None:
            found_raw = _num(raw.get("dependencies_found"))
        quant_raw = _num(dependencies.get("quantitative"))
        qual_raw = _num(dependencies.get("qualitative"))
        deps_state = str(dependencies.get("state") or raw.get("dependencies_state") or "unknown")
        if provenance in {"failed", "deferred"} and raw.get("research_eligible") is not False:
            found_raw = quant_raw = qual_raw = None
            deps_state = "unknown"
        gated = provenance in {"failed", "deferred"}
        rows.append(
            {
                "issuer_id": str(raw.get("issuer_id") or raw.get("ticker") or ""),
                "ticker": str(raw.get("ticker") or raw.get("issuer_id") or ""),
                "name": str(raw.get("name") or raw.get("issuer_name") or raw.get("ticker") or raw.get("issuer_id") or ""),
                "asset_class": str(raw["asset_class"]) if raw.get("asset_class") else None,
                "research_eligible": raw.get("research_eligible") if isinstance(raw.get("research_eligible"), bool) else None,
                "non_eligible_reason": raw.get("non_eligible_reason") or raw.get("reason"),
                "value_base": _num(raw.get("value_base") if raw.get("value_base") is not None else raw.get("market_value_base")),
                "weight_nav": _num(raw.get("weight_nav") if raw.get("weight_nav") is not None else raw.get("current_weight")),
                "listings_count": int(_num(raw.get("listings_count")) or 0),
                "last_research_date": None if gated else _date_iso(raw.get("last_research_date") or raw.get("analysis_as_of")),
                "actual_depth": None if gated else (raw.get("actual_depth") if str(raw.get("actual_depth") or "") in _DEPTHS else None),
                "acquisition_kind": None if gated else (raw.get("acquisition_kind") or raw.get("actual_scope")),
                "requested_depth": raw.get("requested_depth") if str(raw.get("requested_depth") or "") in _DEPTHS else None,
                "research_provenance": provenance,
                "execution_status": raw.get("execution_status"),
                "planned_depth": raw.get("planned_depth"),
                "target_depth": raw.get("target_depth"),
                "dependencies": {
                    "found": None if found_raw is None else int(found_raw),
                    "quantitative": None if quant_raw is None else int(quant_raw),
                    "qualitative": None if qual_raw is None else int(qual_raw),
                    "state": deps_state,
                },
                "recorded_ai_spend_usd": usd,
                "recorded_ai_spend_status": spend_status,
                "recorded_ai_spend_basis": spend_basis,
                "recorded_ai_spend_kind": spend_kind,
                "actual_cost_eur": _num(raw.get("actual_cost_eur")),
                "cost_basis": raw.get("cost_basis"),
            }
        )
    rows.sort(key=lambda row: (-(row.get("weight_nav") or 0.0), str(row.get("name") or "").casefold()))
    return rows


def _humanize(value: Any) -> str:
    return str(value or "").replace("_", " ").strip()


def _asset_label(row: Mapping[str, Any]) -> str:
    asset_class = str(row.get("asset_class") or "").strip().lower()
    labels = {
        "equity": "Equity",
        "stock": "Equity",
        "cash": "Cash",
        "crypto": "Crypto",
        "other": "Other — not classified as equity in the report",
    }
    if asset_class in labels:
        return labels[asset_class]
    if asset_class:
        return _esc(_humanize(asset_class))
    return "Asset class unknown in report"


def _primary_holdings_cell(row: Mapping[str, Any], href: str | None = None) -> tuple[str, str]:
    name = str(row.get("name") or row.get("ticker") or row.get("issuer_id") or "Unknown holding")
    ticker = str(row.get("ticker") or "")
    title = _esc(name)
    if ticker and ticker.casefold() != name.casefold():
        title += f' <span class="muted">({_esc(ticker)})</span>'
    sub_parts = [_asset_label(row)]
    if row.get("research_eligible") is False:
        reason = _humanize(row.get("non_eligible_reason"))
        sub_parts.append(f"no company research{': ' + _esc(reason) if reason else ''}")
    listings_count = _num(row.get("listings_count")) or 0
    if listings_count > 1:
        sub_parts.append(f"{int(listings_count)} listing lots aggregated (issuer total)")
    elif listings_count == 1:
        sub_parts.append("issuer total")
    sub = " · ".join(sub_parts)
    # ``sub`` is already escaped piece-wise above except for the plain labels.
    html_text = f"<strong>{title}</strong><br><span class=\"muted\">{sub}</span>"
    if href:
        html_text += f'<br><a class="holding-research-link" href="{_esc(href)}" aria-label="View research for {_esc(name)}">View research</a>'
    label = f"{name} {ticker}".strip().casefold()
    return html_text, f'class="primary-cell" data-sort="{_esc(label)}"'


def _num_cell(text: str, sort_value: float | None) -> tuple[str, str]:
    sort_attr = f'data-sort="{sort_value}"' if sort_value is not None else 'data-sort=""'
    return _esc(text), f'class="num" {sort_attr}'


def _pct_cell(fraction: Any) -> tuple[str, str]:
    value = _num(fraction)
    if value is None:
        return _esc(_UNAVAILABLE), 'class="num" data-sort=""'
    return _num_cell(format_ratio_percent(value, 2), value)


def _value_cell(value: Any) -> tuple[str, str]:
    number = _num(value)
    if number is None:
        return _esc(_UNAVAILABLE), 'class="num" data-sort=""'
    return _num_cell(format_number(number, 2), number)


def _date_cell(value: Any) -> tuple[str, str]:
    iso = _date_iso(value)
    if iso is None:
        return _esc(_UNAVAILABLE), 'data-sort=""'
    return _esc(iso), f'data-sort="{_esc(iso)}"'


def _depth_cell(row: Mapping[str, Any]) -> tuple[str, str]:
    actual_depth = str(row.get("actual_depth") or "")
    provenance = str(row.get("research_provenance") or "")
    if provenance == "failed":
        main = "<strong>No accepted research</strong>"
        sort_label = "no accepted research"
    elif provenance == "deferred":
        main = "<strong>Research deferred</strong>"
        sort_label = "research deferred"
    elif actual_depth in _DEPTHS:
        main = f"<strong>{_esc(actual_depth)}</strong><span class=\"muted\"> (achieved)</span>"
        sort_label = actual_depth
    elif str(row.get("acquisition_kind") or "") == "statements_only" and provenance in {"accepted", ""}:
        main = "<strong>Statements only</strong><span class=\"muted\"> (deterministic; no full research depth)</span>"
        sort_label = "statements only"
    elif row.get("research_eligible") is False or row.get("dependencies", {}).get("state") == "no_company_research":
        main = "<strong>No company research</strong>"
        sort_label = "no company research"
    elif actual_depth:
        main = f"<strong>{_esc(_humanize(actual_depth))}</strong>"
        sort_label = actual_depth
    else:
        main = f"<strong>{_esc(_UNAVAILABLE)}</strong>"
        sort_label = ""
    parts = []
    requested = row.get("requested_depth") if str(row.get("requested_depth") or "") in _DEPTHS else None
    planned = row.get("planned_depth")
    target = row.get("target_depth")
    if requested:
        parts.append(f"requested: {_esc(requested)}")
    if planned and str(planned) != str(requested or ""):
        parts.append(f"planned: {_esc(_humanize(planned))}")
    if target:
        parts.append(f"target: {_esc(_humanize(target))}")
    sub = f'<br><span class="muted">{" · ".join(parts)}</span>' if parts else ""
    return main + sub, f'data-sort="{_esc(sort_label)}"'


def _dependencies_cell(row: Mapping[str, Any]) -> tuple[str, str]:
    deps = row.get("dependencies") if isinstance(row.get("dependencies"), Mapping) else {}
    found = _num(deps.get("found"))
    if found is not None:
        parts = []
        if _num(deps.get("quantitative")) is not None:
            parts.append(f"{int(_num(deps.get('quantitative')) or 0)} quantitative")
        if _num(deps.get("qualitative")) is not None:
            parts.append(f"{int(_num(deps.get('qualitative')) or 0)} qualitative")
        sub = f'<br><span class="muted">{" · ".join(parts)}</span>' if parts else ""
        return f"<strong>{int(found)} found</strong>{sub}", f'class="num" data-sort="{int(found)}"'
    if deps.get("state") == "no_company_research":
        return _esc("n/a") + '<br><span class="muted">no company research</span>', 'data-sort=""'
    return _esc(_UNAVAILABLE), 'data-sort=""'


def _spend_cell(row: Mapping[str, Any]) -> tuple[str, str]:
    usd = _num(row.get("recorded_ai_spend_usd"))
    status = str(row.get("recorded_ai_spend_status") or "")
    if usd is None:
        label = "partial — EUR estimate only, USD not recorded" if status == "partial" else "unknown — not recorded in report"
        return _esc(_UNAVAILABLE) + f'<br><span class="muted">{_esc(label)}</span>', 'class="num" data-sort=""'
    kind = _spend_kind_for(row, usd)
    if usd == 0.0:
        text = "$0.00"
        if str(row.get("recorded_ai_spend_basis") or "") == "statements_only_no_ai" or (
            str(row.get("acquisition_kind") or "") == "statements_only" and str(row.get("research_provenance") or "") == "accepted"
        ):
            label = "real zero — statements only, no AI"
        elif kind == "actual":
            label = "real zero (actual basis)"
        elif kind == "estimate":
            label = "real zero (recorded estimate)"
        else:
            label = "real zero (recorded)"
    else:
        text = f"${usd:,.4f}"
        label = "recorded (actual basis)" if kind == "actual" else "recorded estimate"
    return _esc(text) + f'<br><span class="muted">{_esc(label)}</span>', f'class="num" data-sort="{usd}"'


def _run_spend_cell(row: Mapping[str, Any]) -> tuple[str, str]:
    cost = _num(row.get("actual_cost_eur"))
    basis = row.get("cost_basis")
    if cost is None or basis == "estimated_fallback":
        return _UNAVAILABLE, 'class="num" data-sort=""'
    note = '<br><span class="muted">reused research</span>' if basis == "cache_hit_no_spend" else ""
    return f"€{cost:,.4f}{note}", f'class="num" data-sort="{cost}"'


def render_holdings(report: dict, *, research_href: Callable[..., str | None] | None = None) -> str:
    """Investor holdings fragment (body only) for a canonical report dict."""
    if not isinstance(report, Mapping):
        return "<p>No holdings are available in the report.</p>"
    rows = _assembly_holdings_rows(report)
    if rows is None:
        rows = _fallback_holdings_rows(report)
    if not rows:
        return "<p>No holdings are available in the report.</p>"
    currency = _base_currency(report)
    has_run_spend = any(row.get("actual_cost_eur") is not None and row.get("cost_basis") != "estimated_fallback" for row in rows)
    value_header = f"Value ({currency})" if currency else "Value"
    headers = ("Holding", "Weight", value_header, "Accepted research as-of", "Actual scope / depth", "Dependencies found", "Recorded AI cost (USD)")
    if has_run_spend:
        headers += ("Spent this run (EUR)",)
    body_rows = []
    has_links = False
    for row in rows:
        href = research_href(row.get("issuer_id"), row.get("ticker")) if research_href else None
        has_links |= bool(href)
        cells = (
            _primary_holdings_cell(row, href),
            _pct_cell(row.get("weight_nav")),
            _value_cell(row.get("value_base")),
            _date_cell(row.get("last_research_date")),
            _depth_cell(row),
            _dependencies_cell(row),
            _spend_cell(row),
        )
        if has_run_spend:
            cells += (_run_spend_cell(row),)
        body_rows.append(tuple((content, f'{attrs} data-label="{_esc(label)}"') for (content, attrs), label in zip(cells, headers, strict=True)))
    table = _data_table(
        headers,
        body_rows,
        sortable=set(range(len(headers))),
        table_class="holdings-table",
    )
    as_of = _date_iso(report.get("as_of"))
    as_of_note = f" The portfolio as-of date ({_esc(as_of)}) is not used as a research date." if as_of else " The portfolio as-of date is not used as a research date."
    notes = (
        f'<p class="muted">Issuer totals aggregate every listing/lot held for that issuer; weights are shares of NAV.</p>'
        f'<p class="muted">Accepted research as-of is the as-of date (data cutoff) of the accepted research '
        f"artifact used here, not when research was run; dates appear only on affirmative accepted/successful "
        f"provenance — failed, deferred or rejected cache-candidate dates are never shown.{as_of_note} "
        f"Actual scope/depth is what the accepted artifact achieved; requested/planned/target depth (muted) is shown "
        f"separately and requested depth after a failed or deferred run is never presented as achieved. "
        f"Dependencies found are accepted economic dependency edges in the company research "
        f"(quantitative = with a quantified sensitivity, qualitative = non-quantified), not portfolio factor exposures. "
        f"Artifact AI cost (USD) is the recorded cost estimate stored in that issuer's research artifact "
        f"(a per-analysis estimate, not cumulative portfolio cost and not a settled invoice unless labelled "
        f"actual basis): $0.00 from a positively completed statements-only acquisition is a real zero, "
        f"while Unavailable means no USD cost was recorded in the canonical report (unknown), or only an EUR estimate exists (partial). "
        f"Spent this run (when shown) is the recorded cost of this portfolio run only; zero for reused research does not mean the original research was free. "
        f"Execution cost bases, coverage and other audit detail remain in the parent report sections.</p>"
    )
    guidance = (
        '<p class="holdings-intro">Holdings are ordered by portfolio weight. Select <strong>View research</strong> under a holding to open '
        'its saved report, where available.</p>'
        if has_links
        else '<p class="holdings-intro">Holdings are ordered by portfolio weight. No individual research reports are linked in this view.</p>'
    )
    return guidance + table + notes


def _recommendation(report: Mapping[str, Any]) -> dict[str, Any]:
    integrated = _integrated(report)
    for candidate in (
        integrated.get("recommendation"),
        _mapping(integrated, "counterfactuals").get("recommendation"),
        _mapping(report, "counterfactuals").get("recommendation"),
    ):
        if isinstance(candidate, Mapping):
            return dict(candidate)
    summary = _mapping(integrated, "executive_summary")
    return {
        "selection": summary.get("counterfactual_selection"),
        "status": summary.get("counterfactual_status"),
        "reason_code": summary.get("counterfactual_reason_code"),
    }


def _weights_rows(report: Mapping[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any], bool]:
    """``(rows, recommendation, actionable)`` from the canonical targets/audit."""
    integrated = _integrated(report)
    recommendation = _recommendation(report)
    selection = str(recommendation.get("selection") or "")
    status = str(recommendation.get("status") or "")
    actionable = selection not in _NO_ACTION and status in {"recommended", "selected"} and recommendation.get("authoritative_recommendation_eligible") is not False

    portfolio_block = integrated.get("recommended_portfolio") if isinstance(integrated.get("recommended_portfolio"), Mapping) else {}
    targets = portfolio_block.get("target_weights")
    if not isinstance(targets, (list, tuple)):
        targets = _mapping(report, "rebalance").get("targets") or []
    per_security = _mapping(integrated, "risk_decision_audit").get("per_security")

    by_key: dict[str, dict[str, Any]] = {}

    def _slot(key: str) -> dict[str, Any]:
        return by_key.setdefault(key, {"asset_id": key, "symbol": None, "name": None, "current": None, "target": None})

    current_weights = portfolio_block.get("current_weights")
    if isinstance(current_weights, Mapping):
        for asset_id, weight in current_weights.items():
            _slot(str(asset_id))["current"] = _num(weight)
    for row in per_security or []:
        if not isinstance(row, Mapping) or not row.get("asset_id"):
            continue
        slot = _slot(str(row["asset_id"]))
        slot["symbol"] = slot["symbol"] or row.get("symbol")
        slot["name"] = slot["name"] or row.get("name")
        if slot["current"] is None:
            slot["current"] = _num(row.get("current_weight_nav"))
    for row in targets:
        if not isinstance(row, Mapping):
            continue
        key = str(row.get("asset_id") or row.get("symbol") or "")
        if not key:
            continue
        if not key.startswith("issuer:") and row.get("symbol"):
            key = f"issuer:{row['symbol']}" if key == str(row.get("symbol")) else key
        slot = _slot(key)
        slot["symbol"] = row.get("symbol") or slot["symbol"]
        slot["name"] = row.get("name") or slot["name"]
        if _num(row.get("current_weight")) is not None:
            slot["current"] = _num(row.get("current_weight"))
        slot["target"] = _num(row.get("target_weight"))

    rows: list[dict[str, Any]] = []
    for slot in by_key.values():
        current = slot["current"]
        if actionable:
            proposed = slot["target"]
            basis = "rebalance target" if proposed is not None else None
        else:
            # Withheld / do-nothing: the canonical proposal is to retain the
            # current weight.  Targets in a do-nothing report already equal
            # current; stating current explicitly is the retained proposal,
            # not an invented equal-weight or subset selection.
            proposed = current
            basis = "current retained — active change withheld" if current is not None else None
        rows.append(
            {
                "asset_id": slot["asset_id"],
                "symbol": slot["symbol"],
                "name": slot["name"],
                "current": current,
                "proposed": proposed,
                "basis": basis,
            }
        )
    rows.sort(key=lambda row: (-(row.get("current") or 0.0), str(row.get("symbol") or row.get("asset_id") or "").casefold()))
    return rows, recommendation, actionable


def _pp_text(change: float | None) -> str:
    if change is None:
        return _UNAVAILABLE
    if change == 0.0:
        return "0.00 pp"
    return f"{change:+.2f} pp"


def render_weights(report: dict) -> str:
    """Recommended-weights fragment (body only) for a canonical report dict."""
    if not isinstance(report, Mapping):
        return "<p>No weight recommendation is available in the report.</p>"
    rows, recommendation, actionable = _weights_rows(report)
    if not rows:
        return "<p>No weight recommendation is available in the report.</p>"
    selection = str(recommendation.get("selection") or "n/a")
    status = str(recommendation.get("status") or "n/a")
    reason_code = str(recommendation.get("reason_code") or "")
    if actionable and any(row["proposed"] is not None for row in rows):
        banner = (
            f'<p><strong>Selected rebalance:</strong> {_esc(_humanize(selection))}. '
            f"Proposed weights are targets before trading, not executed or post-trade weights. "
            f"Check Implementation and limits for simulated funding and costs.</p>"
        )
    elif actionable:
        banner = '<p><strong>No proposed weights available:</strong> the report selected a rebalance but did not record its target weights.</p>'
    else:
        reason_text = str(recommendation.get("reason") or "").strip()
        code_text = f" ({_esc(reason_code)})" if reason_code else ""
        banner = (
            f'<p><strong>Withheld — no active change proposed:</strong> {_esc(selection)} — {_esc(status)}{code_text}. '
            f"Proposed weights therefore equal current weights for every holding; retaining current holdings is not presented "
            f"as a proven-optimal portfolio.</p>"
        )
        if reason_text:
            banner += f'<p class="muted">{_esc(reason_text[:600])}</p>'
    body_rows = []
    for row in rows:
        symbol = str(row.get("symbol") or "")
        name = str(row.get("name") or "")
        label = symbol or str(row.get("asset_id") or "Unknown holding")
        title = _esc(name) if name and name.casefold() != symbol.casefold() else _esc(label)
        if symbol and name and symbol.casefold() != name.casefold():
            title += f' <span class="muted">({_esc(symbol)})</span>'
        primary = (
            f"<strong>{title}</strong><br><span class=\"muted\">{_esc(row.get('asset_id') or '')}</span>",
            f'class="primary-cell" data-sort="{_esc(label.casefold())}"',
        )
        current = _num(row.get("current"))
        proposed = _num(row.get("proposed"))
        change = (proposed - current) * 100.0 if current is not None and proposed is not None else None
        basis_text = str(row.get("basis") or "")
        if not actionable:
            basis_html = _esc(basis_text or "withheld")
        elif proposed is not None:
            basis_html = _esc(basis_text or "rebalance target")
        else:
            basis_html = _esc("no rebalance target recorded")
        body_rows.append(
            (
                primary,
                _pct_cell(current),
                _pct_cell(proposed),
                _num_cell(_pp_text(change), round(change, 6) if change is not None else None),
                basis_html,
            )
        )
    table = _data_table(
        ("Holding", "Current weight", "Proposed weight", "Change", "Basis"),
        body_rows,
        sortable={0, 1, 2, 3, 4},
        table_class="weights-table",
    )
    notes = (
        '<p class="muted">Change is proposed minus current, expressed in percentage points (pp): '
        "for example +1.00 pp means the proposed weight is one percentage point higher "
        "(e.g. 6.00% → 7.00%), not a 1% relative increase. "
        "No equal-weight or subset selection is invented here: when the recommendation is withheld, "
        "every proposed weight is simply the current weight retained.</p>"
        '<p class="muted">Optimizer targets, implementable-target gaps, risk contributions and transaction simulations remain in the parent report audit sections.</p>'
    )
    return banner + table + notes
