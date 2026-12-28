"""Human-readable investment research report and consolidated comparison table."""

# ruff: noqa: E501
# pylint: disable=line-too-long,too-many-lines,too-many-return-statements,invalid-name,too-many-boolean-expressions

from __future__ import annotations

from ..coercion import to_float
from ..formatting import format_number, format_percent_points
from ..markdown import markdown_table
from ..reporting.dependency_diagram import dependency_mermaid


def _fmt(value, digits=2, suffix=""):
    return format_number(value, digits, suffix)


def _pct(value, digits=1):
    return format_percent_points(value, digits, thousands=False, on_error="str")


def _claim_lines(claims, limit=6):
    lines = []
    for claim in (claims or [])[:limit]:
        if isinstance(claim, dict):
            statement = claim.get("statement") or claim.get("claim") or ""
            ids = claim.get("evidence_ids") or []
            if statement:
                lines.append(f"- {statement}" + (f" _(evidence: {', '.join(str(i) for i in ids[:4])})_" if ids else ""))
    return lines


def _ai_claims(research: dict, role: str, limit=5):
    role_payload = ((research.get("ai_roles") or {}).get("outputs") or {}).get(role) or {}
    return _claim_lines(role_payload.get("claims"), limit=limit)


def _list_text(values, limit=4):
    """Render a list/str compactly without dumping a raw Python repr of nested structures."""
    if not values:
        return "none"
    if isinstance(values, str):
        return values
    items = list(values)
    rendered = [str(item) if not isinstance(item, (dict, list)) else str(item.get("name") or item.get("metric") or item.get("evidence_id") or item) for item in items[:limit]]
    suffix = f" (+{len(items) - limit} more)" if len(items) > limit else ""
    return "; ".join(rendered) + suffix


def _scenario_contributions_text(contributions) -> str:
    """Summarise per-scenario dependency contributions as readable 'scenario=x' pairs."""
    if not isinstance(contributions, dict) or not contributions:
        return "none"
    parts = []
    for scenario, row in contributions.items():
        value = row.get("sum_base", row.get("base")) if isinstance(row, dict) else row
        parts.append(f"{scenario}={_fmt(value, 2)}")
    return ", ".join(parts)


def _sector_cycle_summary(sec_cycle: dict) -> str:
    """Readable sector/cycle summary instead of a raw shared-conditions dict dump."""
    if not sec_cycle:
        return "sector/cycle context unavailable"
    parts = []
    for key in ("sector", "subsector", "cyclical_position", "cycle_position", "summary"):
        if sec_cycle.get(key):
            parts.append(f"{key.replace('_', ' ')}: {sec_cycle[key]}")
    macro = sec_cycle.get("macro_summary")
    if isinstance(macro, dict) and macro:
        bits = []
        for key, label in (
            ("headline_cpi_yoy", "CPI YoY"),
            ("core_cpi_yoy", "core CPI YoY"),
            ("unemployment_rate", "unemployment"),
            ("curve_10y_2y", "10y-2y"),
            ("hy_credit_spread", "HY spread"),
        ):
            item = macro.get(key)
            if isinstance(item, dict) and item.get("value") is not None:
                value = item.get("yoy") if key.endswith("_yoy") and item.get("yoy") is not None else item.get("value")
                unit = "%" if key.endswith("_yoy") or key == "unemployment_rate" else ""
                bits.append(f"{label} {value:.2f}{unit} ({str(item.get('date'))[:10]})" if isinstance(value, (int, float)) else f"{label} {value}")
        if bits:
            parts.append("macro: " + ", ".join(bits))
    source = sec_cycle.get("conditions_source")
    status = sec_cycle.get("conditions_status")
    if source:
        parts.append(f"conditions source: {source}" + (f" ({status})" if status else ""))
    shared = sec_cycle.get("shared_conditions")
    if isinstance(shared, dict) and shared:
        parts.append("shared conditions: " + _list_text([f"{k}={_readable_item(v)}" for k, v in shared.items()]))
    elif shared:
        parts.append(str(shared)[:300])
    return "; ".join(parts) if parts else "sector/cycle context unavailable"


def _d(value) -> dict:
    return value if isinstance(value, dict) else {}


def _lst(value) -> list:
    return list(value) if isinstance(value, (list, tuple)) else []


# Shared scalar coercion (rejects booleans and non-finite values).
_num_or_none = to_float


def _frac_pct(value, digits=1):
    """Format a fraction (0.05 -> '5.0%'); values already in percent (>1..100 range handled by callers when ambiguous)."""
    number = _num_or_none(value)
    return "n/a" if number is None else _pct(number * 100, digits)


def _share_pct(value, digits=1):
    """Format a share that may be a fraction (0.42) or an already-percent value (42)."""
    number = _num_or_none(value)
    if number is None:
        return "n/a"
    return _pct(number, digits) if number > 1 else _pct(number * 100, digits)


def _value_text(value):
    if value is None:
        return "n/a"
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return _fmt(value, 4) if abs(value) < 10 and value != 0 else _fmt(value, 2)
    if isinstance(value, (dict, list, tuple)):
        return _readable_item(value)
    return str(value)


def _truncate(text, limit=220):
    cleaned = " ".join(str(text or "").split())
    return cleaned if len(cleaned) <= limit else cleaned[:limit].rstrip() + "…"


def _readable_item(item, limit=5):
    """Human-readable rendering of one JSON value; never a Python dict/list repr."""
    if item is None:
        return "none"
    if isinstance(item, str):
        return item
    if isinstance(item, (int, float, bool)):
        return _value_text(item)
    if isinstance(item, (list, tuple)):
        return _readable_list(item, limit=limit)
    if isinstance(item, dict):
        for key in ("statement", "claim", "text", "description", "question", "reason", "detail", "message", "name", "metric"):
            if item.get(key):
                return _truncate(item[key], 260)
        for key in ("rule_id", "evidence_id", "gap_id", "factor_id", "edge_id", "dependency_id", "commitment_id", "driver_id", "pair_id"):
            if item.get(key):
                rest = _dict_scalars_text(item, exclude={key}, limit=3)
                return f"{item[key]}" + (f" ({rest})" if rest and rest != "none" else "")
        scalars = _dict_scalars_text(item, limit=4)
        return scalars if scalars != "none" else "n/a"
    return str(item)


def _readable_list(values, limit=6):
    if values is None:
        return "none"
    if isinstance(values, str):
        return values
    if isinstance(values, dict):
        return _dict_scalars_text(values, limit=limit)
    items = list(values) if isinstance(values, (list, tuple, set)) else [values]
    if not items:
        return "none"
    rendered = [_truncate(_readable_item(item), 180) for item in items[:limit]]
    suffix = f" (+{len(items) - limit} more)" if len(items) > limit else ""
    return "; ".join(rendered) + suffix


def _dict_scalars_text(payload, keys=None, exclude=(), limit=8):
    """Render selected scalar fields of a dict as 'k=v; …', skipping nested structures."""
    if not isinstance(payload, dict) or not payload:
        return "none"
    wanted = list(keys) if keys else list(payload.keys())
    parts = []
    for key in wanted:
        if key in exclude or key not in payload:
            continue
        value = payload.get(key)
        if isinstance(value, (dict, list, tuple)):
            # Keep a readable one-liner for short nested values, skip large blobs.
            rendered = _readable_list(value, limit=3) if isinstance(value, (list, tuple)) else ""
            if not rendered or rendered == "none":
                continue
            parts.append(f"{key}={_truncate(rendered, 160)}")
        elif value is not None:
            parts.append(f"{key}={_value_text(value)}")
        if len(parts) >= limit:
            break
    return "; ".join(parts) if parts else "none"


def _evidence_text(values, limit=4):
    ids = [str(item) for item in _lst(values) if item][:limit]
    extra = len(_lst(values)) - len(ids)
    return ", ".join(ids) + (f" (+{extra} more)" if extra > 0 else "") if ids else "none"


def _first_dict(*values) -> dict:
    for value in values:
        if isinstance(value, dict) and value:
            return value
    return {}


def _first_present(payloads, *keys):
    for payload in payloads:
        if isinstance(payload, dict):
            for key in keys:
                if payload.get(key) is not None:
                    return payload.get(key)
    return None


# --- Equibles report helpers (tolerant of the acquisition contract shapes) -------------------


def _equibles(result) -> dict:
    return _d(_d(result).get("equibles")) if isinstance(result, dict) else {}


def _payload_rows(payload, *preferred) -> list:
    """Dict rows from a list payload or the first recognised list field of a dict payload."""
    if isinstance(payload, (list, tuple)):
        return [row for row in payload if isinstance(row, dict)]
    if not isinstance(payload, dict):
        return []
    keys = [*list(preferred), "rows", "items", "data", "records", "observations", "events", "programs", "briefs", "entries", "results"]
    seen = set()
    for key in keys:
        if key in seen:
            continue
        seen.add(key)
        value = payload.get(key)
        if isinstance(value, (list, tuple)):
            return [row for row in value if isinstance(row, dict)]
    return []


def _payload_summary(payload) -> dict:
    return _d(_d(payload).get("summary"))


def _num_text(value) -> str:
    number = _num_or_none(value)
    if number is None:
        return "n/a"
    return _fmt(number, 1) if abs(number) >= 100 else _fmt(number, 2)


def _count_text(value) -> str:
    number = _num_or_none(value)
    if number is None:
        return "n/a"
    return _fmt(number, 0) if float(number).is_integer() else _fmt(number, 1) if abs(number) >= 100 else _fmt(number, 2)


def _ratio_text(value) -> str:
    number = _num_or_none(value)
    return "n/a" if number is None else f"{_fmt(number, 2)}x"


def _safe_url(value, limit=260) -> str:
    """URL for display with any query/fragment (possible credentials) stripped."""
    text = " ".join(str(value or "").split())
    if not text:
        return "n/a"
    text = text.split("?", 1)[0].split("#", 1)[0]
    return _truncate(text, limit)


def _line_text(value, limit=220) -> str:
    if value is None or value == "":
        return "n/a"
    if isinstance(value, bool):
        return str(value)
    text = _truncate(_readable_item(value), limit) if isinstance(value, (dict, list, tuple)) else _truncate(value, limit)
    return text.replace("|", "/")


def _evidence_ids_from(payload, *extra_keys) -> list:
    if not isinstance(payload, dict):
        if isinstance(payload, (list, tuple)):
            return [str(item) for item in payload if item]
        return [str(payload)] if payload else []
    keys = (
        "evidence_ids",
        "source_evidence_ids",
        "evidence_id",
        "document_ids",
        "document_id",
        "source_document_ids",
        "filing_ids",
        "newest_proxy_document_id",
        *extra_keys,
    )
    found: list[str] = []
    for key in keys:
        value = payload.get(key)
        candidates = value if isinstance(value, (list, tuple)) else [value] if value is not None else []
        for item in candidates:
            text = str(item).strip()
            if text and text not in found:
                found.append(text)
    return found


def _amount_payload_text(value) -> str:
    """Amount that may be a scalar or a small {amount, currency, period} dict; never a repr."""
    if isinstance(value, dict):
        amount = _first_present([value], "amount", "value", "total", "amount_m", "value_m")
        if amount is not None:
            bits = [_num_text(amount)]
            currency = _first_present([value], "currency", "unit", "units")
            if currency:
                bits.append(str(currency))
            period = _first_present([value], "period", "period_end", "as_of", "date")
            if period:
                bits.append(f"({period})")
            return " ".join(bits)
        return _truncate(_readable_item(value), 200)
    if isinstance(value, (list, tuple)):
        return _truncate(_readable_list(value, limit=4), 220)
    return _num_text(value)


def _change_value_text(value) -> str:
    """Previous/current value: range dicts, amount dicts and scalars, without raw reprs."""
    if value is None or value == "":
        return "n/a"
    if isinstance(value, dict):
        low = _first_present([value], "low", "low_value", "min")
        high = _first_present([value], "high", "high_value", "max")
        if low is not None or high is not None:
            bits = [f"{_num_text(low)}-{_num_text(high)}"]
            midpoint = _first_present([value], "midpoint", "mid")
            if midpoint is not None:
                bits.append(f"midpoint {_num_text(midpoint)}")
            unit = _first_present([value], "unit", "currency")
            if unit:
                bits.append(str(unit))
            period = _first_present([value], "period", "period_end")
            if period:
                bits.append(f"({period})")
            return " ".join(bits)
        if _first_present([value], "amount", "value", "total") is not None:
            return _amount_payload_text(value)
        return _truncate(_readable_item(value), 220)
    if isinstance(value, (list, tuple)):
        return _truncate(_readable_list(value, limit=4), 220)
    if _num_or_none(value) is not None:
        return _num_text(value)
    return _line_text(value, 220)


def _distinct_values(rows, *keys, limit=8) -> list:
    seen: list[str] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        value = _first_present([row], *keys)
        if value is None or value == "":
            continue
        text = _line_text(value, 120)
        if text not in seen:
            seen.append(text)
    return seen[:limit]


def _limitations_lines(lines, payloads, label="Limitations", limit=3):
    texts: list[str] = []
    for payload in payloads:
        if not isinstance(payload, dict):
            continue
        raw = payload.get("limitations")
        if raw is None:
            raw = payload.get("limitation")
        candidates = raw if isinstance(raw, (list, tuple)) else [raw] if raw is not None else []
        for item in candidates:
            text = _line_text(item, 200)
            if text and text != "n/a" and text not in texts:
                texts.append(text)
    if texts:
        lines.append(f"- {label}: " + _readable_list(texts, limit=limit).rstrip(".") + ".")
    return texts


def _is_withheld_row(row) -> bool:
    if not isinstance(row, dict):
        return False
    if row.get("comparable") is False or row.get("withheld") is True or row.get("basis_withheld"):
        return True
    status = str(row.get("status") or "").lower()
    return status in {"withheld", "incomparable", "not_comparable"}


def _redflag_findings(result: dict) -> list:
    sources = [
        _d(_d(result.get("red_flags")).get("findings")),
        _d(result.get("red_flags")).get("findings"),
        _d(result.get("red_flags")).get("all_findings"),
        _d(result.get("red_flags")).get("findings_dict"),
        _d(result.get("redflag_consequences")).get("findings"),
        result.get("findings"),
    ]
    for source in sources:
        items = _lst(source)
        if items:
            return [item for item in items if isinstance(item, dict)]
    return []


def _finding_matches(finding: dict, terms) -> bool:
    haystack = " ".join(str(finding.get(key) or "") for key in ("category", "subcategory", "rule_id", "cause", "claim_category", "statement", "detection")).lower()
    return any(term in haystack for term in terms)


def _finding_line(finding: dict) -> str:
    bits = [label for label in (finding.get("status"), finding.get("severity")) if label]
    suffix = f" [{'/'.join(str(b) for b in bits)}]" if bits else ""
    meta = "; ".join(f"{key} {finding[key]}" for key in ("confidence", "materiality") if finding.get(key) not in (None, ""))
    statement = _truncate(finding.get("statement") or finding.get("description") or finding.get("rule_id") or "finding", 200)
    return f"- **{finding.get('rule_id') or 'finding'}**{suffix}: {statement}" + (f" ({meta})" if meta else "")


def _path_text(values, rate=False, limit=7) -> str:
    items = _lst(values)
    if not items:
        return "n/a"
    shown = items[:limit]
    rendered = [(_frac_pct(v, 1) if rate else _fmt(_num_or_none(v), 2)) if _num_or_none(v) is not None else _readable_item(v) for v in shown]
    suffix = f", … (+{len(items) - limit} more)" if len(items) > limit else ""
    return ", ".join(rendered) + suffix


def _publication_withheld(result: dict) -> bool:
    """Whether authoritative headline valuation fields are withheld as diagnostic-only."""
    publication = result.get("publication") or {}
    if publication.get("authoritative_valuation_fields_withheld"):
        return True
    eligibility = result.get("eligibility") or {}
    if eligibility.get("point_estimate_publishable") is False:
        return True
    return bool(result.get("diagnostic_valuation")) and result.get("base_value_per_share_published") is None


def _diagnostic_value(result: dict, *path):
    """Return a diagnostic-only field from diagnostic_valuation (never authoritative)."""
    current = result.get("diagnostic_valuation") or {}
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def _render_executive_section(lines, identity, market, model, research, result, valuation):
    # Executive thesis
    lines.append("## Executive investment thesis — executive conclusion")
    synthesis = _ai_claims(research, "synthesis", 5) or _claim_lines(research.get("business_model", {}).get("claims"), 4)
    base = result.get("base_value_per_share_published")
    if base is not None:
        _vr = model.get("valuation_range") or {}
        _plaus = _vr.get("plausible_range") or {}
        _range_text = (
            f"{_fmt(_plaus.get('low'), 2)}-{_fmt(_plaus.get('high'), 2)} (combined plausible range incl. sensitivities and claim bounds)"
            if _plaus.get("low") is not None
            else f"{_fmt(_vr.get('low'), 2)}-{_fmt(_vr.get('high'), 2)} (scenarios/methods)"
        )
        lines.append(
            f"Internal independent base value is **{_fmt(base, 2)} {result.get('profile', {}).get('valuation_currency')} per share**, "
            f"versus reference price {_fmt(market.get('price'), 2)} ({_pct(valuation.get('base_upside_downside_pct'))} base case). "
            f"Plausible value range: {_range_text}."
        )
    else:
        diagnostic_base = _num_or_none(_diagnostic_value(result, "base_value_per_share"))
        if diagnostic_base is None:
            diagnostic_base = _num_or_none(result.get("base_value_per_share_conditional"))
        lines.append(
            f"**Authoritative point estimate withheld:** {_readable_list(result.get('point_estimate_refusal_reasons'), limit=5)}; "
            f"diagnostic-only calculation {_fmt(diagnostic_base, 2)} is not published as intrinsic value, upside/downside or investment attractiveness "
            "and is not eligible for valuation-driven allocation."
        )
    if synthesis:
        lines.extend(synthesis)
    else:
        lines.append(
            f"{identity.get('name')} is classified as {_d(research.get('business_model')).get('classification')}; "
            f"latest revenue is {_fmt(_num_or_none(_d(_d(research.get('financial_position')).get('facts')).get('revenue')), 1)} "
            f"{_d(result.get('financial_data_quality')).get('reporting_currency')}_m with operating margin "
            f"{_frac_pct(_d(_d(research.get('financial_position')).get('metrics')).get('operating_margin'))}."
        )
    lines.append("")


def _render_counter_thesis_section(lines, adversarial):
    lines.append("### Strongest counter-thesis")
    if adversarial.get("strongest_counter_thesis"):
        lines.append(adversarial["strongest_counter_thesis"])
    else:
        lines.append("No adversarial counter-thesis returned; review material challenges, red flags and scenario limitations below as the counter-case.")
    for challenge in [row for row in _lst(adversarial.get("material_challenges")) if isinstance(row, dict)][:4]:
        lines.append(f"- **{challenge.get('severity', 'medium')} risk — {challenge.get('assumption_metric')}:** {_truncate(challenge.get('challenge') or '', 240)}")
    lines.append("")


def _render_financial_position_section(lines, claims_bounds, fq, research, result):
    # Financial position (financial statement analysis; freshness/reconciliation above in header and here)
    lines.append("## Current financial position — financial statement analysis")
    fp = research.get("financial_position") or {}
    facts = fp.get("facts") or {}
    metrics = fp.get("metrics") or {}
    lines.append(
        f"- SEC anchor period: {fq.get('annual_report_date')} (`{fq.get('anchor_basis')}`); reporting currency {fq.get('reporting_currency')}; valuation currency {result.get('profile', {}).get('valuation_currency')}."
    )
    lines.append(
        f"- Revenue {_fmt(facts.get('revenue'), 1)}; operating income {_fmt(facts.get('operating_income'), 1)}; net income {_fmt(facts.get('net_income'), 1)}; "
        f"operating cash flow {_fmt(facts.get('operating_cash_flow'), 1)}; capex {_fmt(facts.get('capex'), 1)}; total debt {_fmt(facts.get('total_debt'), 1)}; "
        f"cash & investments {_fmt(facts.get('cash_and_equivalents'), 1)}; equity {_fmt(facts.get('equity'), 1)}."
    )
    lines.append(
        f"- Margins/ratios: operating margin {_pct((metrics.get('operating_margin') or 0) * 100 if metrics.get('operating_margin') is not None else None)}; "
        f"net margin {_pct((metrics.get('net_margin') or 0) * 100 if metrics.get('net_margin') is not None else None)}; "
        f"FCF margin {_pct((metrics.get('fcf_margin') or 0) * 100 if metrics.get('fcf_margin') is not None else None)}; "
        f"capex/revenue {_pct((metrics.get('capex_intensity') or 0) * 100 if metrics.get('capex_intensity') is not None else None)}; debt/assets {_pct((metrics.get('debt_to_assets') or 0) * 100 if metrics.get('debt_to_assets') is not None else None)}."
    )
    _suppressed = [
        f"{key.replace('_suppressed_reason', '')}: {value}"
        for key, value in sorted(metrics.items())
        if key.endswith("_suppressed_reason") and value
    ]
    if _suppressed:
        lines.append("- Mixed-period ratios suppressed rather than published as comparable: " + "; ".join(_suppressed) + ".")
    _actuals = _d(_d(result.get("profile")).get("actuals"))
    _tax_basis = _actuals.get("cash_tax_rate_basis")
    _tax_inputs = _d(_actuals.get("cash_tax_rate_inputs"))
    _metric_periods = _d(fq.get("metric_periods"))
    if _actuals.get("cash_tax_rate") is not None or _tax_basis or _tax_inputs:
        lines.append(
            f"- Cash tax rate basis: {_pct(_actuals.get('cash_tax_rate') * 100 if _actuals.get('cash_tax_rate') is not None else None)}"
            f" ({_tax_basis or 'basis unstated'}); inputs {_readable_item(_tax_inputs) if _tax_inputs else 'n/a'}; "
            f"metric periods {_dict_scalars_text({key: _metric_periods.get(key) for key in ('revenue', 'operating_income', 'net_income', 'operating_cash_flow', 'capex', 'pretax_income', 'income_tax_expense', 'cash_taxes_paid') if _metric_periods.get(key)}, limit=8)}."
        )
    _op_period = _metric_periods.get("operating_income")
    _rev_period = _metric_periods.get("revenue")
    if _op_period or _rev_period:
        lines.append(f"- Operating-margin input periods: operating income {_op_period or 'unstated'}, revenue {_rev_period or 'unstated'}.")
    interim = fq.get("interim_reconciliation") or {}
    lines.append(
        f"- Interim/TTM reconciliation: available={interim.get('available')}, latest quarter={((interim.get('latest_quarter') or {}).get('date'))}, "
        f"TTM revenue={_fmt(((interim.get('ttm') or {}).get('revenue_m')), 1)}, TTM operating income={_fmt(((interim.get('ttm') or {}).get('operating_income_m')), 1)}, "
        f"TTM supersedes annual={interim.get('ttm_supersedes_annual')}; subsequent filings captured={len(fq.get('subsequent_filings') or [])}."
    )
    annual_recon = fq.get("annual_reconciliation") or {}
    if isinstance(annual_recon, dict) and annual_recon.get("rows"):
        lines.append(
            "- Annual SEC/FMP reconciliation: "
            + "; ".join(f"{r.get('metric')} SEC {_fmt(r.get('sec_m'), 1)} vs FMP {_fmt(r.get('fmp_m'), 1)} [{r.get('status')}]" for r in annual_recon["rows"][:6] if isinstance(r, dict))
        )
    _alt_sources = fq.get("alternative_sources") if isinstance(fq.get("alternative_sources"), dict) else {}
    if _alt_sources.get("fallback_fields"):
        lines.append(
            "- Alternative-source claim fills: "
            + "; ".join(f"{row.get('field')}={_fmt(row.get('value_m'), 1)} ({row.get('source')})" for row in _alt_sources["fallback_fields"][:8] if isinstance(row, dict))
        )
    lines.append(
        f"- FX translation: {result.get('fx_translation', {}).get('label')} {result.get('fx_translation', {}).get('rate')} "
        f"({result.get('fx_translation', {}).get('source')}, observation {result.get('fx_translation', {}).get('observation_date')}); "
        f"ADS/listing ratio estimate {result.get('ads_ratio_estimate', {}).get('ratio')} ({result.get('ads_ratio_estimate', {}).get('status')})."
    )
    _valuation_payload = _d(result.get("valuation"))
    _claim_bridge_conditional = bool(_valuation_payload.get("claim_bridge_conditional")) or bool(claims_bounds.get("bridge_conditional"))
    _unresolved_claim_items = claims_bounds.get("unresolved_items") or []
    if _claim_bridge_conditional or _unresolved_claim_items:
        lines.append(
            f"- Claim bridge: base assumes unresolved items zero, marked conditional; bounded equity range {_fmt(claims_bounds.get('low_value_per_share'), 2)}-{_fmt(claims_bounds.get('high_value_per_share'), 2)} per share "
            f"(claim upper bound {_fmt(claims_bounds.get('total_claim_bound'), 1)} {result.get('profile', {}).get('valuation_currency')}_m; omitted-asset bound {_fmt(claims_bounds.get('total_asset_bound'), 1)})."
        )
    else:
        lines.append(
            f"- Claim bridge: observed claims resolved with no unresolved claim-bridge items; bounded equity range {_fmt(claims_bounds.get('low_value_per_share'), 2)}-{_fmt(claims_bounds.get('high_value_per_share'), 2)} per share "
            f"(claim upper bound {_fmt(claims_bounds.get('total_claim_bound'), 1)} {result.get('profile', {}).get('valuation_currency')}_m; omitted-asset bound {_fmt(claims_bounds.get('total_asset_bound'), 1)})."
        )
    if claims_bounds.get("unresolved_items"):
        lines.append(f"- Unresolved/bounded claim items: {_readable_list(claims_bounds.get('unresolved_items'), limit=6)}. Method: {_readable_item(claims_bounds.get('method'))}")
        for row in (*claims_bounds.get("claim_bounds", []), *claims_bounds.get("asset_bounds", []), *claims_bounds.get("unbounded_items", [])):
            lines.append(f"  - {row.get('item')} ({row.get('role')}): bound {_fmt(row.get('bound'), 1)} — {row.get('basis')}")
    lines.append("")


def _render_business_model_section(lines, research, result):
    # Business model / economic engine
    lines.append("## Business model and economic engine")
    bm = _d(research.get("business_model"))
    profile_payload = _d(result.get("profile"))
    profile_classification = _d(profile_payload.get("classification"))
    classification_label = bm.get("classification") or profile_classification.get("classification") or _d(result.get("report_context")).get("archetype") or "unavailable"
    canonical_archetype = profile_classification.get("canonical_archetype") or bm.get("canonical_archetype") or _d(result.get("report_context")).get("archetype")
    tags_text = _readable_list(bm.get("tags") or profile_classification.get("tags"), limit=8)
    lines.append(f"- Classification: **{classification_label}**" + (f"; canonical archetype: {canonical_archetype}" if canonical_archetype else "") + f"; business tags: {tags_text}.")
    market_payload = _d(result.get("market"))
    if market_payload.get("classification_confidence") is not None or market_payload.get("classification_ambiguity") or market_payload.get("secondary_archetypes"):
        ambiguity = market_payload.get("classification_ambiguity")
        lines.append(
            f"- Classification confidence: {_fmt(market_payload.get('classification_confidence'), 2)}; secondary archetypes: {_readable_list(market_payload.get('secondary_archetypes'), limit=5)}; "
            f"ambiguity: {(_dict_scalars_text(ambiguity, limit=4) if isinstance(ambiguity, dict) else _readable_item(ambiguity))}."
        )
    descriptive_bits = []
    for key in ("description", "sector", "industry", "subsector", "business_summary", "summary"):
        value = _first_present([bm, profile_classification, profile_payload, market_payload], key)
        if isinstance(value, str) and value.strip():
            descriptive_bits.append(f"{key}: {_truncate(value, 220)}")
    if descriptive_bits:
        lines.append("- Descriptive business fields: " + "; ".join(descriptive_bits) + ".")
    business_claims = _ai_claims(research, "business_model", 4)
    if business_claims:
        lines.extend(business_claims)
    elif bm.get("understanding"):
        lines.extend(_claim_lines(bm.get("understanding"), limit=4))
    else:
        lines.append("- AI business-model explanation unavailable; the classification above is the deterministic label only and is not expanded with invented description.")
    # Revenue streams: named sources only, never inferred from a label.
    revenue_stream_items = []
    seen_streams = set()
    for candidate in (bm.get("revenue_streams"), bm.get("revenue_sources"), bm.get("revenue_model")):
        for item in _lst(candidate) if isinstance(candidate, (list, tuple)) else ([candidate] if isinstance(candidate, str) and candidate else []):
            label = _readable_item(item) if isinstance(item, dict) else str(item)
            share = _share_pct(item.get("revenue_share")) if isinstance(item, dict) and item.get("revenue_share") is not None else None
            text = f"{label} ({share} of revenue)" if share and share != "n/a" else label
            if text not in seen_streams:
                seen_streams.add(text)
                revenue_stream_items.append(text)
    segment_financials_payload = profile_payload.get("segment_financials")
    segment_rows_for_streams = []
    if isinstance(segment_financials_payload, dict):
        segment_rows_for_streams = [{"name": name, **_d(row)} for name, row in segment_financials_payload.items()]
    elif isinstance(segment_financials_payload, list):
        segment_rows_for_streams = [row for row in segment_financials_payload if isinstance(row, dict)]
    for row in segment_rows_for_streams + _lst(profile_classification.get("segment_classifications")) + _lst(_d(result.get("research")).get("segment_classifications")):
        if not isinstance(row, dict) or not row.get("name"):
            continue
        suffix = ""
        if row.get("revenue_share") is not None:
            suffix += f" ({_share_pct(row.get('revenue_share'))} share)"
        model_label = row.get("business_model") or row.get("canonical_archetype")
        if model_label:
            suffix += f" — {model_label}"
        text = f"{row['name']}{suffix}"
        if text not in seen_streams:
            seen_streams.add(text)
            revenue_stream_items.append(text)
    if revenue_stream_items:
        lines.append("- Revenue streams / segments named in sourced evidence: " + "; ".join(revenue_stream_items[:8]) + ".")
    else:
        lines.append("- Revenue stream breakdown unavailable in the result; no segment revenue split is inferred from the classification label.")
    if bm.get("unknowns"):
        lines.append("- Stated business-model unknowns: " + _readable_list(bm.get("unknowns"), limit=4) + ".")
    lines.append("")
    return profile_payload, segment_rows_for_streams


def _render_segment_economics_section(lines, profile_payload, research, result, segment_rows_for_streams):
    # Segment economics
    lines.append("## Segment economics")
    segmentation = _first_dict(profile_payload.get("segmentation"), result.get("segmentation"), _d(research.get("segmentation")))
    seg_approach = segmentation.get("approach")
    seg_reason = segmentation.get("reason")
    if segmentation:
        if seg_approach == "sum_of_the_parts":
            interpretation = "multi-business company handled on a sum-of-the-parts approach"
        elif seg_approach == "consolidated" and seg_reason == "insufficient_segment_evidence":
            interpretation = "multi-business hints exist but sourced segment revenue/EBITDA are insufficient, so valuation stays consolidated — a disclosed limitation, not proof of a single business"
        elif seg_approach == "consolidated" and seg_reason == "reconciliation_failed":
            interpretation = "segment evidence did not reconcile to consolidated statements, so valuation stays consolidated"
        elif seg_approach == "consolidated":
            interpretation = "single-business / consolidated handling; no segment split is required"
        else:
            interpretation = "approach as recorded in the result JSON"
        lines.append(f"- Segmentation approach: **{seg_approach or 'unknown'}** (reason: {seg_reason or 'n/a'}); {interpretation}.")
        parts = [row for row in _lst(segmentation.get("parts")) if isinstance(row, dict)]
        if parts:
            for part in parts[:8]:
                value = part.get("value")
                lines.append(
                    f"  - {part.get('name') or 'segment'}: {part.get('value_driver') or 'driver'}={_fmt(_num_or_none(value), 1) if _num_or_none(value) is not None else _readable_item(value)}"
                    + (f"; basis {part.get('basis')}" if part.get("basis") else "")
                    + (f"; method {part.get('method')}" if part.get("method") else "")
                    + (f"; source {_readable_item(part.get('source'))}" if part.get("source") else "")
                    + f"; evidence: {_evidence_text(part.get('evidence_ids'))}."
                )
        else:
            lines.append("- Segment parts: none recorded in the segmentation decision (no SOTP parts).")
        recon = _d(segmentation.get("reconciliation"))
        if recon:
            lines.append(
                f"- Reconciliation to consolidated: consolidated revenue {_fmt(_num_or_none(recon.get('consolidated_revenue')), 1)}, segment revenue sum {_fmt(_num_or_none(recon.get('segment_revenue_sum')), 1)}, "
                f"unallocated revenue {_fmt(_num_or_none(recon.get('unallocated_revenue')), 1)}; issues: {_readable_list(recon.get('issues'), limit=4)}."
            )
        else:
            lines.append("- Segment-to-consolidated reconciliation: unavailable in the segmentation decision.")
        if segmentation.get("limitation"):
            lines.append(f"- Segmentation limitation: {_truncate(segmentation.get('limitation'), 260)}")
    else:
        lines.append("- Segmentation decision unavailable in the result; segment economics cannot be distinguished from consolidated economics here.")
    if segment_rows_for_streams:
        for row in segment_rows_for_streams[:8]:
            bits = []
            if row.get("revenue") is not None:
                bits.append(f"revenue {_fmt(_num_or_none(row.get('revenue')), 1)}")
            if row.get("ebitda") is not None:
                bits.append(f"EBITDA {_fmt(_num_or_none(row.get('ebitda')), 1)}")
            if row.get("ebit") is not None:
                bits.append(f"EBIT {_fmt(_num_or_none(row.get('ebit')), 1)}")
            if row.get("business_model"):
                bits.append(f"model {row.get('business_model')}")
            if row.get("canonical_archetype"):
                bits.append(f"archetype {row.get('canonical_archetype')}")
            lines.append(f"- Segment financials — {row.get('name')}: {'; '.join(bits) if bits else 'no sourced revenue/EBITDA recorded'}; evidence: {_evidence_text(row.get('evidence_ids'))}.")
    else:
        lines.append("- Segment financials unavailable; no segment revenue/EBITDA split is asserted.")
    lines.append("")


def _render_geographic_exposure_section(lines, profile_payload, research, result):
    # Geographic exposure (structured splits only; detail on rule exposures is in the geopolitical section below)
    lines.append("## Geographic exposure")
    geo_payload = _first_dict(
        result.get("geopolitical_exposure"),
        profile_payload.get("geopolitical_exposure"),
        research.get("geopolitical_exposure_assessment"),
    )
    jurisdictions = [row for row in _lst(geo_payload.get("jurisdictions")) if isinstance(row, dict)]
    if jurisdictions:
        for row in jurisdictions[:10]:
            value = row.get("value_or_share", row.get("share", row.get("value")))
            if row.get("value_basis") == "share" or row.get("unit") == "share":
                value_text = _share_pct(value)
            elif row.get("value_basis") == "amount":
                value_text = f"{_fmt(_num_or_none(value), 1)} {row.get('unit') or ''}".strip()
            else:
                value_text = _value_text(value)
            lines.append(
                f"- {row.get('geography') or 'geography'} ({row.get('metric') or 'metric'}): {value_text} of {row.get('denominator') or 'stated denominator'}; "
                f"period {row.get('reporting_period') or row.get('period') or 'n/a'}; status {row.get('status') or 'reported'}; evidence: {_evidence_text(row.get('evidence_ids'))}."
            )
        if len(jurisdictions) > 10:
            lines.append(f"- (+{len(jurisdictions) - 10} more structured geography rows in the result JSON.)")
        geo_coverage = _d(geo_payload.get("coverage"))
        if geo_coverage:
            lines.append(
                f"- Geography coverage: revenue geography known={geo_coverage.get('revenue_geography_known')}, assets geography known={geo_coverage.get('assets_geography_known')}, "
                f"disclosed share covered={_share_pct(geo_coverage.get('disclosed_share_covered'))}, undisclosed remainder={_share_pct(geo_coverage.get('undisclosed_remainder'))} (remainder is undisclosed, not allocated and not zero exposure)."
            )
    else:
        lines.append(
            "- No structured geographic revenue/asset split disclosed in the result: headquarters/domicile is not treated as a geography split, and an unknown jurisdiction share is not zero."
        )
        geo_coverage = _d(geo_payload.get("coverage"))
        if geo_coverage.get("revenue_geography_known") is False:
            lines.append("- Revenue geography is explicitly unknown in the structured assessment; revenue-weighted exposure is refused, not zero.")
    lines.append("")
    return geo_payload


def _render_what_changed_section(lines, result):
    # What changed since last quarter (supplied previous -> current only; causes are never inferred here)
    lines.append("## What changed since last quarter")
    change = _d(_equibles(result).get("change_summary"))
    items = _payload_rows(change, "items", "changes")
    if not items:
        lines.append(
            "- Change summary unavailable — no previous-versus-current comparison was supplied in the result, "
            "so this section does not assert that the position is unchanged."
        )
        _limitations_lines(lines, [change], label="Change-summary limitations", limit=3)
        lines.append("")
        return
    if change.get("available") is False:
        lines.append("- Change summary is marked unavailable in the result; the supplied items below are shown without adding any inference.")
    else:
        lines.append(
            f"- {len(items)} change item(s) supplied. Explanations/model implications and next observable tests are reproduced only where supplied in the item."
        )
    groups: dict[str, list] = {}
    for item in items:
        kind = str(_first_present([item], "kind", "type", "change_kind", "category") or "change")
        groups.setdefault(kind, []).append(item)
    shown = 0
    cap = 8
    for kind, group in groups.items():
        if shown >= cap:
            break
        lines.append(f"- **{kind}** ({len(group)} item(s)):")
        for item in group:
            if shown >= cap:
                break
            shown += 1
            label = _first_present([item], "metric", "title", "name", "label", "item", "subject") or kind
            is_guidance = "guidance" in kind.lower()
            is_commentary = "commentar" in kind.lower() or "transcript" in kind.lower() or "call" in kind.lower()
            is_ir = "ir_news" in kind.lower() or "ir news" in kind.lower() or "news" in kind.lower()
            previous = _first_present(
                [item, _d(item.get("guidance"))],
                "previous",
                "previous_value",
                "prior",
                "before",
                "original",
                "original_guidance",
                "previous_guidance",
            )
            current = _first_present(
                [item, _d(item.get("guidance"))],
                "current",
                "current_value",
                "revised",
                "revised_guidance",
                "current_guidance",
                "new",
                "new_value",
            )
            bits: list[str] = []
            if is_commentary:
                quote = _first_present([item], "quote", "excerpt", "text", "statement", "commentary")
                if quote:
                    bits.append(f"quote: {_line_text(quote, 220)}")
                speaker = _first_present([item], "speaker", "speaker_name", "name")
                role = _first_present([item], "speaker_role", "role")
                if speaker:
                    bits.append(f"speaker {_line_text(speaker, 120)}" + (f" ({_line_text(role, 80)})" if role and str(role) != str(speaker) else ""))
                call_date = _first_present([item], "call_date", "date", "callDate")
                if call_date:
                    bits.append(f"call date {_line_text(call_date, 60)}")
                period = _first_present([item], "period", "fiscal_period", "quarter", "fiscal_quarter")
                if period:
                    bits.append(f"period {_line_text(period, 80)}")
                section_value = item.get("section")
                if section_value:
                    bits.append(f"section {_line_text(section_value, 80)}")
            if is_ir:
                title = _first_present([item], "title", "headline", "name")
                if title and str(title) != str(label):
                    bits.append(f"title {_line_text(title, 180)}")
                date_value = _first_present([item], "date", "published_at", "published_date")
                if date_value:
                    bits.append(f"date {_line_text(date_value, 60)}")
                url = _first_present([item], "url", "link", "source_url")
                if url:
                    bits.append(f"link {_safe_url(url)}")
                ir_summary = _first_present([item], "summary", "excerpt", "description")
                if ir_summary:
                    bits.append(f"summary {_line_text(ir_summary, 220)}")
            if is_guidance:
                for key, field_label in (
                    ("change_direction", "direction"),
                    ("direction", "direction"),
                    ("withdrawn", "withdrawn"),
                    ("withdrawal", "withdrawal"),
                    ("actual", "actual"),
                    ("actual_period", "actual period"),
                    ("actual_verdict", "actual verdict"),
                    ("verdict", "verdict"),
                    ("outcome", "outcome"),
                    ("basis", "basis"),
                    ("accounting_basis", "basis"),
                    ("status", "status"),
                ):
                    if item.get(key) is not None and key != "direction":
                        bits.append(f"{field_label} {_line_text(item.get(key), 160)}")
                    elif key == "direction" and item.get("change_direction") is None and item.get("direction") is not None:
                        bits.append(f"direction {_line_text(item.get(key), 160)}")
                for key, field_label in (("low_change", "low change"), ("high_change", "high change")):
                    if item.get(key) is not None:
                        bits.append(f"{field_label} {_num_text(item.get(key))}")
                previous_dict, current_dict = _d(previous), _d(current)
                if previous_dict.get("filed_date"):
                    bits.append(f"original filed {_line_text(previous_dict.get('filed_date'), 60)}")
                if current_dict.get("filed_date"):
                    bits.append(f"current filed {_line_text(current_dict.get('filed_date'), 60)}")
                verdict_text = str(item.get("actual_verdict") or item.get("verdict") or "")
                if "withdraw" in verdict_text.lower():
                    bits.append("withdrawal recorded in verdict")
                change_number = _num_or_none(item.get("change"))
                if item.get("change_direction") is None and item.get("direction") is None and change_number is not None:
                    derived_direction = "lowered" if change_number < 0 else "raised" if change_number > 0 else "unchanged"
                    bits.append(f"direction {derived_direction} on supplied midpoints (change {_num_text(change_number)})")
            for key, field_label in (("previous_period", "previous period"), ("current_period", "current period")):
                if item.get(key):
                    bits.append(f"{field_label} {_line_text(item.get(key), 60)}")
            if item.get("change") is not None and not is_guidance:
                bits.append(f"change {_num_text(item.get('change'))}")
            if item.get("change_percent") is not None:
                bits.append(f"change percent {_growth_text(item.get('change_percent'))}")
            if item.get("unit") and not is_guidance:
                bits.append(f"unit {_line_text(item.get('unit'), 60)}")
            if item.get("accounting_basis"):
                bits.append(f"accounting basis {_line_text(item.get('accounting_basis'), 80)}")
            explanation = _first_present(
                [item],
                "explanation",
                "interpretation",
                "model_implication",
                "implication",
                "reason",
                "detail",
                "description",
            )
            if not explanation and not is_ir:
                explanation = item.get("summary")
            next_test = _first_present(
                [item],
                "next_test",
                "next_observable_test",
                "next_evidence",
                "monitoring_test",
                "next_check",
                "next_check_trigger",
            )
            if explanation:
                bits.append(f"explanation/model implication (as supplied): {_line_text(explanation, 260)}")
            if next_test:
                bits.append(f"next observable test (as supplied): {_line_text(next_test, 220)}")
            evidence_ids = _evidence_ids_from(item)
            source = _first_present([item], "source_url", "url", "link", "source")
            source_text = ""
            if source and not is_ir:
                source_text = f" {_safe_url(source) if isinstance(source, str) and source.startswith('http') else _line_text(source, 120)}"
            main = f"  - **{_line_text(label, 160)}**: previous {_change_value_text(previous)} -> current {_change_value_text(current)}"
            if bits:
                main += "; " + "; ".join(bits)
            main += f"; evidence: {_evidence_text(evidence_ids)}{source_text}."
            lines.append(main)
    if len(items) > shown:
        lines.append(f"- (+{len(items) - shown} more change item(s) supplied, not shown.)")
    _limitations_lines(lines, [change], label="Change-summary limitations", limit=3)
    lines.append("")


def _adjustments_text(row, summary) -> str:
    raw = _first_present([row, summary], "adjustments", "adjustment_items") if isinstance(row, dict) else None
    if isinstance(raw, (list, tuple)) and raw:
        parts = []
        for entry in raw[:5]:
            if isinstance(entry, dict):
                label = _first_present([entry], "label", "name", "type", "metric") or "adjustment"
                amount = _first_present([entry], "amount", "value", "total")
                parts.append(f"{_line_text(label, 80)} {_num_text(amount)}" if amount is not None else _line_text(label, 80))
            else:
                parts.append(_line_text(entry, 120))
        suffix = f" (+{len(raw) - 5} more)" if len(raw) > 5 else ""
        return "; ".join(parts) + suffix
    total = _first_present([row], "adjustment_total", "total_adjustments", "adjustments_total", "total_adjustment")
    if total is not None:
        return _num_text(total)
    if isinstance(raw, dict) and raw:
        return _truncate(_dict_scalars_text(raw, limit=5), 200)
    return "unknown (no supplied adjustment breakdown)"


def _render_equibles_non_gaap_lines(lines, result):
    eq = _equibles(result)
    non_gaap = _d(eq.get("non_gaap") or eq.get("non-gaap"))
    summary = _payload_summary(non_gaap)
    rows = _payload_rows(non_gaap, "rows", "reconciliations", "bridges", "periods")
    if not non_gaap or (not rows and not summary):
        lines.append("- Equibles non-GAAP reconciliation: unavailable in the result (no supplied reconciliation rows or summary); no adjusted figure is asserted.")
        _limitations_lines(lines, [non_gaap, summary], label="Non-GAAP limitations", limit=3)
        return
    lines.append("- Equibles non-GAAP reconciliation (issuer-defined adjustments; adjusted is not GAAP cash economics):")
    periods = summary.get("observed_periods") or summary.get("periods") or _distinct_values(rows, "period", "period_end", "period_ended", "fiscal_period", "fiscal_year")
    filings = summary.get("filing_dates") or summary.get("filings") or _distinct_values(rows, "filing_date", "filed", "filed_date", "document_date")
    metrics = summary.get("metrics") or _distinct_values(rows, "non_gaap_metric", "metric", "measure", "line_item", "gaap_metric")
    bits = []
    if periods:
        bits.append(f"observed periods {_readable_list(periods, limit=6)}")
    if filings:
        bits.append(f"filings/dates {_readable_list(filings, limit=6)}")
    if metrics:
        bits.append(f"metrics {_readable_list(metrics, limit=6)}")
    if bits:
        lines.append("  - " + "; ".join(bits) + ".")
    total_adjustments = _first_present(
        [summary, non_gaap], "total_adjustments", "total_adjustment", "adjustments_total", "aggregate_adjustments"
    )
    if total_adjustments is None and rows:
        row_totals = [_num_or_none(_first_present([row], "adjustment_total", "total_adjustments", "adjustments_total")) for row in rows]
        present = [value for value in row_totals if value is not None]
        if present and len(present) == len(rows):
            total_adjustments = sum(present)
            total_note = " (sum of supplied row adjustment totals)"
        else:
            total_note = ""
    else:
        total_note = ""
    lines.append(f"  - Total adjustments: {_amount_payload_text(total_adjustments) if total_adjustments is not None else 'unknown'}{total_note}.")
    recurring_supplied = _first_present([summary, non_gaap], "recurring_adjustments", "recurring_labels", "recurring_adjustment_labels")
    recurring_text = ""
    if isinstance(recurring_supplied, (list, tuple)) and recurring_supplied:
        rendered = []
        for entry in recurring_supplied[:6]:
            if isinstance(entry, dict):
                label = _first_present([entry], "label", "name", "type") or "adjustment"
                count = _first_present([entry], "period_count", "count", "periods")
                rendered.append(f"{_line_text(label, 100)}" + (f" ({_line_text(count, 80)})" if count is not None else ""))
            else:
                rendered.append(_line_text(entry, 120))
        recurring_text = "; ".join(rendered)
    elif rows:
        counts: dict[str, int] = {}
        for row in rows:
            labels_seen = set()
            for entry in _lst(row.get("adjustments")):
                if isinstance(entry, dict):
                    label = _first_present([entry], "label", "name", "type")
                    if label:
                        labels_seen.add(str(label))
                elif entry:
                    labels_seen.add(str(entry))
            for label in labels_seen:
                counts[label] = counts.get(label, 0) + 1
        recurring = [f"{label} (in {count} supplied period(s))" for label, count in counts.items() if count > 1]
        recurring_text = "; ".join(recurring[:6])
    lines.append(
        "  - Recurring adjustment labels flagged across periods: " + (recurring_text or "unknown (none flagged in the supplied summary/rows)") + "."
    )
    arithmetic_status = _first_present(
        [summary, non_gaap], "arithmetic_reconciliation_status", "reconciliation_status", "arithmetic_status", "reconciled", "status"
    )
    if arithmetic_status is None:
        check_statuses = {
            _line_text(check.get("status"), 80)
            for check in _lst(summary.get("reconciliation_checks"))
            if isinstance(check, dict) and check.get("status")
        }
        if len(check_statuses) == 1:
            arithmetic_status = "; ".join(sorted(check_statuses))
    if arithmetic_status is None and rows:
        statuses = {
            _line_text(
                _first_present([row], "reconciliation_status", "arithmetic_status", "status", "reconciled")
                or _d(row.get("reconciliation")).get("status"),
                80,
            )
            for row in rows
        }
        statuses.discard("n/a")
        arithmetic_status = "; ".join(sorted(statuses)[:3]) if len(statuses) == 1 else None
    lines.append(
        "  - Arithmetic reconciliation status (as supplied): " + (_line_text(arithmetic_status, 160) if arithmetic_status is not None else "unknown") + "."
    )
    for row in rows[:6]:
        period = _first_present([row], "period", "period_end", "period_ended", "fiscal_period") or "period unknown"
        metric = _first_present([row], "non_gaap_metric", "metric", "measure", "line_item")
        gaap_value = _first_present([row], "gaap_value", "gaap", "reported_value", "gaap_amount", "reported")
        non_gaap_value = _first_present([row], "non_gaap_value", "adjusted_value", "non_gaap", "adjusted", "non_gaap_amount")
        unit = _first_present([row], "unit", "currency") or ""
        status_text = _first_present([row], "reconciliation_status", "arithmetic_status", "status", "reconciled") or _d(
            row.get("reconciliation")
        ).get("status")
        quote = _first_present([row], "source_quote", "quote", "excerpt")
        context_bits = []
        if row.get("basis"):
            context_bits.append(f"basis {_line_text(row.get('basis'), 80)}")
        if row.get("form"):
            context_bits.append(f"form {_line_text(row.get('form'), 60)}")
        lines.append(
            f"  - {_line_text(metric, 100) if metric else _line_text(period, 100)} ({_line_text(period, 80)}): "
            f"GAAP {_num_text(gaap_value)} vs non-GAAP {_num_text(non_gaap_value)} {unit}".strip()
            + f"; adjustments: {_adjustments_text(row, summary)}; reconciliation {_line_text(status_text, 100) if status_text is not None else 'unknown'}"
            + (f"; {'; '.join(context_bits)}" if context_bits else "")
            + (f"; quote: {_line_text(quote, 180)}" if quote else "")
            + f"; evidence/document: {_evidence_text(_evidence_ids_from(row))}."
        )
    if len(rows) > 6:
        lines.append(f"  - (+{len(rows) - 6} more non-GAAP reconciliation row(s) supplied, not shown.)")
    elif not rows:
        lines.append("  - Rows: none supplied in the result (unknown, not zero adjustments).")
        if summary:
            lines.append("  - Summary as supplied: " + _truncate(_dict_scalars_text(summary, limit=6), 300) + ".")
    all_ids: list[str] = []
    for row in rows:
        for evidence_id in _evidence_ids_from(row):
            if evidence_id not in all_ids:
                all_ids.append(evidence_id)
    provenance = _d(non_gaap.get("provenance"))
    provenance_url = _first_present([provenance, non_gaap], "source_url", "url")
    source_line_bits = []
    if all_ids:
        source_line_bits.append(f"evidence/document IDs {_evidence_text(all_ids, limit=8)}")
    if provenance_url:
        source_line_bits.append(f"source {_safe_url(provenance_url)}")
    if source_line_bits:
        lines.append("  - Sources: " + "; ".join(source_line_bits) + ".")
    lines.append("  - Adjusted (non-GAAP) is not GAAP and is not GAAP cash economics; supplied adjustments remain issuer-defined even where arithmetic reconciles.")
    _limitations_lines(lines, [non_gaap, summary], label="Non-GAAP limitations", limit=3)


def _governance_evidence_line(lines, payloads_with_rows):
    ids: list[str] = []
    urls: list[str] = []
    for payload, rows in payloads_with_rows:
        candidates = list(rows)
        if isinstance(payload, dict):
            candidates.append(payload)
            candidates.append(_payload_summary(payload))
            candidates.append(_d(payload.get("provenance")))
            for evidence_row in _lst(payload.get("evidence")):
                if isinstance(evidence_row, dict):
                    candidates.append(evidence_row)
        for candidate in candidates:
            if isinstance(candidate, dict):
                for evidence_id in _evidence_ids_from(candidate):
                    if evidence_id not in ids:
                        ids.append(evidence_id)
                url = _first_present([candidate], "source_url", "url", "filing_url", "link")
                if url and _safe_url(url) not in urls:
                    urls.append(_safe_url(url))
    bits = []
    if ids:
        bits.append(f"evidence IDs {_evidence_text(ids, limit=8)}")
    if urls:
        bits.append("links " + "; ".join(urls[:4]))
    if bits:
        lines.append("- Equibles governance evidence: " + "; ".join(bits) + ".")


def _render_equibles_governance_lines(lines, result):
    gov = _d(_equibles(result).get("governance"))
    if not gov:
        lines.append("- Equibles executive compensation: unavailable/unknown in the result.")
        lines.append("- Equibles insider ownership: unavailable/unknown in the result.")
        lines.append("- Equibles shareholder votes: unavailable/unknown in the result.")
        return
    evidence_sources = []

    comp = _d(gov.get("executive_compensation"))
    comp_summary = _payload_summary(comp)
    comp_rows = _payload_rows(comp, "rows", "years", "observations", "compensation", "executives")
    evidence_sources.append((comp, comp_rows))
    if not comp or (comp.get("available") is False and not comp_rows and not comp_summary):
        lines.append("- Equibles executive compensation: unavailable/unknown in the result (no supplied years or totals).")
    else:
        years = comp_summary.get("years") or comp_summary.get("observed_years") or _distinct_values(
            comp_rows, "year", "fiscal_year", "period", "period_end", limit=10
        )
        total = _first_present([comp_summary, comp], "total", "total_compensation", "total_amount", "aggregate_total")
        summary_by_year = [row for row in _lst(comp_summary.get("summary_by_year")) if isinstance(row, dict)]
        newest_by_year = summary_by_year[0] if summary_by_year else {}
        newest_year_summary = _d(comp_summary.get("newest_year_summary"))
        mix = None
        mix_raw = _first_present([comp_summary, comp], "award_mix", "component_mix", "components", "mix")
        if isinstance(mix_raw, dict) and mix_raw:
            mix = "; ".join(f"{key} {_amount_payload_text(value)}" for key, value in list(mix_raw.items())[:6])
        elif newest_by_year.get("stock_awards_sum") is not None or newest_by_year.get("option_awards_sum") is not None:
            mix_bits = []
            for key, field_label in (("stock_awards_sum", "stock_awards"), ("option_awards_sum", "option_awards")):
                if newest_by_year.get(key) is not None:
                    mix_bits.append(f"{field_label} {_num_text(newest_by_year.get(key))}")
            mix = "; ".join(mix_bits) if mix_bits else None
        elif newest_year_summary.get("executives"):
            first_exec = _lst(newest_year_summary.get("executives"))[0] if _lst(newest_year_summary.get("executives")) else {}
            if isinstance(first_exec, dict):
                mix_bits = []
                for key in ("salary", "bonus", "stock_awards", "option_awards", "non_equity_incentive", "other_compensation", "award_share_of_total"):
                    if first_exec.get(key) is not None:
                        mix_bits.append(f"{key} {_num_text(first_exec.get(key))}")
                mix = "; ".join(mix_bits) if mix_bits else None
        elif comp_rows:
            latest = comp_rows[0]
            mix_bits = []
            for key in ("salary", "bonus", "stock_awards", "share_awards", "stock", "options", "option_awards", "non_equity_incentive", "other"):
                if latest.get(key) is not None:
                    mix_bits.append(f"{key} {_num_text(latest.get(key))}")
            mix = "; ".join(mix_bits) if mix_bits else None
        if total is not None:
            total_text = _amount_payload_text(total)
        elif newest_by_year.get("reported_total_sum") is not None:
            total_text = (
                f"{_num_text(newest_by_year.get('reported_total_sum'))} reported total sum for "
                f"{_line_text(newest_by_year.get('fiscal_year'), 40)} (newest year, as supplied)"
            )
        else:
            total_text = "unknown (no aggregate total supplied)"
        lines.append(
            f"- Equibles executive compensation: years {_readable_list(years, limit=10) if years else 'unknown'}; total {total_text}; "
            f"award mix {mix or 'unknown'}."
        )
        if newest_by_year.get("chief_executive_total") is not None:
            lines.append(
                f"  - Newest-year chief executive (as supplied): {_line_text(newest_by_year.get('chief_executive_name'), 120) or 'name unknown'} "
                f"total {_num_text(newest_by_year.get('chief_executive_total'))}."
            )
        if comp_summary.get("newest_proxy_document_id"):
            lines.append(
                f"  - Newest proxy document (as supplied): {_line_text(comp_summary.get('newest_proxy_document_id'), 160)}"
                + (f" (on file: {_line_text(comp_summary.get('newest_proxy_on_file'), 80)})" if comp_summary.get("newest_proxy_on_file") is not None else "")
                + "."
            )
        has_nested_executives = any(isinstance(row.get("executives"), (list, tuple)) for row in comp_rows)
        if has_nested_executives:
            for row in comp_rows[:3]:
                year = _first_present([row], "year", "fiscal_year", "period") or "year unknown"
                executives = [person for person in _lst(row.get("executives")) if isinstance(person, dict)]
                year_summary = next((item for item in summary_by_year if str(item.get("fiscal_year")) == str(year)), {})
                lines.append(
                    f"  - {_line_text(year, 60)}: {len(executives)} executive(s) supplied"
                    + (f"; reported total sum {_num_text(year_summary.get('reported_total_sum'))}" if year_summary.get("reported_total_sum") is not None else "")
                    + "."
                )
                for person in executives[:3]:
                    person_bits = []
                    for key in ("salary", "bonus", "stock_awards", "option_awards", "non_equity_incentive", "other_compensation"):
                        if person.get(key) is not None:
                            person_bits.append(f"{key} {_num_text(person.get(key))}")
                    person_total = _first_present([person], "total_compensation", "total", "total_pay")
                    lines.append(
                        f"    - {_line_text(_first_present([person], 'name', 'executive'), 120) or 'executive'}"
                        + (f" ({_line_text(person.get('role'), 100)})" if person.get("role") else "")
                        + f": total {_num_text(person_total) if person_total is not None else 'unknown'}"
                        + (f"; {'; '.join(person_bits)}" if person_bits else "")
                        + f"; evidence: {_evidence_text(_evidence_ids_from(person))}."
                    )
                if len(executives) > 3:
                    lines.append(f"    - (+{len(executives) - 3} more executive(s) supplied for this year, not shown.)")
            if len(comp_rows) > 3:
                lines.append(f"  - (+{len(comp_rows) - 3} more compensation year(s) supplied, not shown.)")
        else:
            for row in comp_rows[:4]:
                year = _first_present([row], "year", "fiscal_year", "period") or "year unknown"
                person = _first_present([row], "name", "executive", "role", "title")
                row_total = _first_present([row], "total_compensation", "total", "total_pay", "amount")
                component_bits = []
                for key in ("salary", "bonus", "stock_awards", "share_awards", "options", "option_awards", "non_equity_incentive", "other", "other_compensation"):
                    if row.get(key) is not None:
                        component_bits.append(f"{key} {_num_text(row.get(key))}")
                lines.append(
                    f"  - {_line_text(year, 60)}"
                    + (f" {_line_text(person, 120)}" if person else "")
                    + f": total {_num_text(row_total) if row_total is not None else 'unknown'}"
                    + (f"; {'; '.join(component_bits)}" if component_bits else "")
                    + f"; evidence: {_evidence_text(_evidence_ids_from(row))}."
                )
            if len(comp_rows) > 4:
                lines.append(f"  - (+{len(comp_rows) - 4} more compensation row(s) supplied, not shown.)")
    _limitations_lines(lines, [comp, comp_summary], label="Executive-compensation limitations", limit=2)

    own = _d(gov.get("insider_ownership"))
    own_summary = _payload_summary(own)
    own_rows = _payload_rows(own, "rows", "holders", "owners", "ownership", "observations")
    evidence_sources.append((own, own_rows))
    if not own or (own.get("available") is False and not own_rows and not own_summary):
        lines.append("- Equibles insider ownership: unavailable/unknown in the result.")
    else:
        count = _first_present(
            [own_summary, own], "count", "holder_count", "record_count", "number_of_holders", "holders", "row_count"
        )
        if count is None and own_rows:
            count = len(own_rows)
        total_shares = _first_present(
            [own_summary, own],
            "total_shares",
            "total_reported_shares",
            "aggregate_reported_shares",
            "shares_total",
            "total_shares_reported",
            "shares",
        )
        total_note = ""
        if total_shares is None and own_rows:
            share_values = [_num_or_none(_first_present([row], "shares", "shares_owned", "shares_reported", "reported_shares")) for row in own_rows]
            if share_values and all(value is not None for value in share_values):
                total_shares = sum(share_values)
                total_note = " (sum of supplied row shares)"
        as_of_text = _first_present([own_summary, own], "as_of", "date", "period_end")
        lines.append(
            f"- Equibles insider ownership: count/holders {_count_text(count) if count is not None else 'unknown'}; "
            f"total reported shares {_count_text(total_shares) if total_shares is not None else 'unknown'}{total_note}"
            + (f"; as of {_line_text(as_of_text, 60)}" if as_of_text else "")
            + "."
        )
        largest_holding = _d(own_summary.get("largest_reported_holding"))
        if largest_holding:
            lines.append(
                "  - Largest reported holding (as supplied): "
                f"{_line_text(_first_present([largest_holding], 'insider_name', 'name', 'insider'), 120) or 'holder unknown'}"
                + (f" ({_line_text(largest_holding.get('role'), 100)})" if largest_holding.get("role") else "")
                + f" with {_count_text(_first_present([largest_holding], 'shares_owned', 'shares'))} shares."
            )
        latest_txn = _first_present([own_summary, own], "latest_transaction", "latest_transactions")
        if latest_txn is None:
            txn_payload = _d(gov.get("insider_transactions"))
            latest_txn = _first_present([_payload_summary(txn_payload), txn_payload], "latest_transaction", "latest_transactions")
        if latest_txn is None and own_rows:
            dated_rows = [row for row in own_rows if row.get("last_transaction_date")]
            if dated_rows:
                latest_row = max(dated_rows, key=lambda row: str(row.get("last_transaction_date")))
                latest_txn = {
                    "date": latest_row.get("last_transaction_date"),
                    "type": latest_row.get("last_transaction_type"),
                    "insider": _first_present([latest_row], "insider_name", "insider", "name"),
                    "role": latest_row.get("role"),
                    "shares": _first_present([latest_row], "shares_owned", "shares"),
                }
        if isinstance(latest_txn, (list, tuple)):
            latest_txn = latest_txn[0] if latest_txn else None
        if isinstance(latest_txn, dict) and latest_txn:
            txn_bits = []
            for key in ("date", "transaction_date", "type", "transaction_type", "insider", "name", "role", "shares", "price", "value"):
                if latest_txn.get(key) is not None:
                    txn_bits.append(f"{key} {_line_text(latest_txn.get(key), 100)}")
            if txn_bits:
                lines.append("  - Latest transaction context (as supplied): " + "; ".join(txn_bits) + ".")
    _limitations_lines(lines, [own, own_summary], label="Insider-ownership limitations", limit=2)

    txn_payload = _d(gov.get("insider_transactions"))
    txn_rows = _payload_rows(txn_payload, "insider_transactions", "transactions", "rows")
    evidence_sources.append((txn_payload, txn_rows[:1]))

    votes = _d(gov.get("shareholder_votes"))
    votes_summary = _payload_summary(votes)
    meetings = _payload_rows(votes, "meetings", "rows", "results", "votes")
    evidence_sources.append((votes, meetings))
    if not votes or (votes.get("available") is False and not meetings and not votes_summary):
        lines.append("- Equibles shareholder votes: unavailable/unknown in the result.")
    else:
        withheld_total = _first_present(
            [votes_summary, votes], "withheld_total", "withheld", "total_withheld", "withheld_votes"
        )
        summary_bits = []
        for key in ("meeting_count", "meetings", "proposal_count", "proposals", "passed", "failed"):
            if votes_summary.get(key) is not None:
                summary_bits.append(f"{key} {_line_text(votes_summary.get(key), 60)}")
        lines.append(
            "- Equibles shareholder votes: "
            + ("; ".join(summary_bits) if summary_bits else "summary counts unknown")
            + f"; withheld (as supplied) {_line_text(withheld_total, 80) if withheld_total is not None else 'unknown'}."
        )
        shown_meetings = 0
        vote_count_keys = (
            "votes_for",
            "votes_against",
            "votes_abstain",
            "votes_withheld",
            "broker_non_votes",
            "for",
            "against",
            "abstain",
            "withheld",
            "for_votes",
            "against_votes",
            "withheld_votes",
        )
        for meeting in meetings[:3]:
            proposals = [row for row in _lst(meeting.get("proposals")) if isinstance(row, dict)] if isinstance(meeting.get("proposals"), (list, tuple)) else []
            if not proposals:
                for filing in _lst(meeting.get("filings")):
                    if not isinstance(filing, dict):
                        continue
                    for proposal in _lst(filing.get("proposals")):
                        if isinstance(proposal, dict):
                            enriched = dict(proposal)
                            if filing.get("document_id") and not enriched.get("document_id"):
                                enriched["document_id"] = filing.get("document_id")
                            if filing.get("filing_url") and not enriched.get("filing_url"):
                                enriched["filing_url"] = filing.get("filing_url")
                            proposals.append(enriched)
            meeting_label = _first_present([meeting], "meeting_date", "date", "meeting", "name") or "meeting"
            if proposals:
                shown_meetings += 1
                meeting_counts = []
                for key in ("passed_count", "failed_count", "proposal_count"):
                    if meeting.get(key) is not None:
                        meeting_counts.append(f"{key} {_line_text(meeting.get(key), 40)}")
                lines.append(
                    f"  - Meeting {_line_text(meeting_label, 100)}"
                    + (f" ({'; '.join(meeting_counts)})" if meeting_counts else "")
                    + ":"
                )
                for proposal in proposals[:6]:
                    title = _first_present([proposal], "title", "proposal", "name", "description") or "proposal"
                    outcome = _first_present([proposal], "outcome", "status", "result")
                    nominee = proposal.get("nominee_name")
                    count_bits = []
                    for key in vote_count_keys:
                        if proposal.get(key) is not None:
                            count_bits.append(f"{key} {_line_text(proposal.get(key), 60)}")
                    lines.append(
                        f"    - {_line_text(title, 180)}"
                        + (f" ({_line_text(nominee, 100)})" if nominee else "")
                        + f": outcome {_line_text(outcome, 80) if outcome else 'unknown'}"
                        + (f"; {'; '.join(count_bits)}" if count_bits else "; vote counts unknown")
                        + f"; evidence: {_evidence_text(_evidence_ids_from(proposal))}."
                    )
                if len(proposals) > 6:
                    lines.append(f"    - (+{len(proposals) - 6} more proposal(s) supplied, not shown.)")
        if not shown_meetings and meetings:
            for row in meetings[:6]:
                title = _first_present([row], "title", "proposal", "name", "description") or "proposal"
                outcome = _first_present([row], "outcome", "status", "result")
                count_bits = []
                for key in (*vote_count_keys, "meeting_date", "date"):
                    if row.get(key) is not None:
                        count_bits.append(f"{key} {_line_text(row.get(key), 60)}")
                lines.append(
                    f"  - {_line_text(title, 180)}: outcome {_line_text(outcome, 80) if outcome else 'unknown'}"
                    + (f"; {'; '.join(count_bits)}" if count_bits else "; vote counts unknown")
                    + f"; evidence: {_evidence_text(_evidence_ids_from(row))}."
                )
            if len(meetings) > 6:
                lines.append(f"  - (+{len(meetings) - 6} more vote row(s) supplied, not shown.)")
        elif not meetings:
            lines.append("  - Meetings/proposals: none supplied (unknown, not zero dissent).")
    _limitations_lines(lines, [votes, votes_summary], label="Shareholder-vote limitations", limit=2)
    lines.append("- The compensation, ownership and vote records above are factual supplied records; they do not by themselves support a misconduct inference.")
    _governance_evidence_line(lines, evidence_sources)


def _render_debt_financing_per_share_section(lines, result):
    # Debt, financing and per-share economics (reporting only; no forecast/valuation effect)
    lines.append("## Debt, financing and per-share economics")
    eq = _equibles(result)
    debt = _d(eq.get("debt_profile"))
    if debt:
        coverage = _d(debt.get("coverage"))
        extended_coverage = _d(debt.get("coverage_extended") or debt.get("extended_coverage"))
        coverage_bits = []
        for source, keys in (
            (debt, ("as_of", "provider", "instrument_count", "active_instrument_count", "covenant_disclosure_count", "currencies")),
            (coverage, ("examined_through", "latest_processed_filing_date", "unprocessed_filing_count", "unresolved_observation_count", "read_limit_reached", "statement")),
            (extended_coverage, tuple(extended_coverage.keys())),
        ):
            for key in keys:
                if source.get(key) is not None:
                    coverage_bits.append(f"{key} {_line_text(source.get(key), 140)}")
        lines.append("- Equibles debt profile" + (": " + "; ".join(coverage_bits[:10]) + "." if coverage_bits else " coverage as supplied in the profile."))
        lines.append("- Debt coverage caution: partial or unprocessed coverage is not evidence of no debt, no maturities or no covenants.")
        balances = _payload_rows(debt, "reported_balances", "balances", "reportedBalances")
        if balances:
            for row in balances[:6]:
                label = _first_present([row], "label", "concept", "name", "metric") or "balance"
                amount = _first_present([row], "amount", "value", "balance")
                currency = _first_present([row], "currency", "unit") or ""
                as_of_value = _first_present([row], "as_of", "asOfDate", "date")
                lines.append(
                    f"  - {_line_text(label, 120)}: {_num_text(amount)} {currency}".strip()
                    + (f"; as of {_line_text(as_of_value, 60)}" if as_of_value else "")
                    + f"; evidence: {_evidence_text(_evidence_ids_from(row))}."
                )
            if len(balances) > 6:
                lines.append(f"  - (+{len(balances) - 6} more reported debt balance(s) supplied, not shown.)")
        maturity_raw = debt.get("maturity_schedule")
        maturity_rows: list[dict] = []
        if isinstance(maturity_raw, dict):
            maturity_rows = _payload_rows(maturity_raw, "rows", "schedule", "maturities")
            if not maturity_rows:
                maturity_rows = [{"period": key, "amount": value} for key, value in sorted(maturity_raw.items(), key=lambda kv: str(kv[0])) if not isinstance(value, (dict, list))]
        elif isinstance(maturity_raw, (list, tuple)):
            maturity_rows = [row for row in maturity_raw if isinstance(row, dict)]
        if maturity_rows:
            lines.append("- Maturity schedule (as supplied):")
            for row in maturity_rows[:8]:
                period = _first_present([row], "period", "year", "date", "maturity_date", "period_end") or "period unknown"
                amount = _first_present([row], "principal_total", "amount", "principal_due", "principal", "value", "due")
                currency = _first_present([row], "currency", "unit") or ""
                maturity_bits = []
                if row.get("carrying_total") is not None:
                    maturity_bits.append(f"carrying total {_num_text(row.get('carrying_total'))}")
                if row.get("instrument_count") is not None:
                    maturity_bits.append(f"instruments {_count_text(row.get('instrument_count'))}")
                if isinstance(row.get("references"), (list, tuple)) and row.get("references"):
                    maturity_bits.append("references " + _readable_list(row.get("references"), limit=3))
                lines.append(
                    f"  - {_line_text(period, 80)}: {_num_text(amount)} {currency}".strip()
                    + (f"; {'; '.join(maturity_bits)}" if maturity_bits else "")
                    + "."
                )
            if len(maturity_rows) > 8:
                lines.append(f"  - (+{len(maturity_rows) - 8} more maturity row(s) supplied, not shown.)")
        else:
            lines.append("- Maturity schedule: unavailable/not supplied (unknown, not zero maturities).")
        instruments = _payload_rows(debt, "instruments")
        covenant_raw = debt.get("covenants")
        covenant_rows: list[dict] = []
        covenant_summary = {}
        if isinstance(covenant_raw, dict):
            covenant_rows = _payload_rows(covenant_raw, "rows", "covenants", "items")
            covenant_summary = _payload_summary(covenant_raw)
            if not covenant_rows and covenant_raw.get("available") is not None:
                covenant_summary = covenant_raw
        elif isinstance(covenant_raw, (list, tuple)):
            covenant_rows = [row for row in covenant_raw if isinstance(row, dict)]
        instrument_covenants: list[tuple[dict, object]] = []
        for instrument in instruments:
            for entry in _lst(instrument.get("covenants")):
                instrument_covenants.append((instrument, entry))
        if covenant_rows:
            lines.append("- Covenants (as supplied):")
            for row in covenant_rows[:6]:
                name = _first_present([row], "name", "type", "covenant", "label") or "covenant"
                bits = []
                for key in ("threshold", "level", "requirement", "status", "headroom", "compliance", "test_date", "as_of"):
                    if row.get(key) is not None:
                        bits.append(f"{key} {_line_text(row.get(key), 100)}")
                lines.append(f"  - {_line_text(name, 140)}" + (f": {'; '.join(bits)}" if bits else ": terms unknown") + f"; evidence: {_evidence_text(_evidence_ids_from(row))}.")
            if len(covenant_rows) > 6:
                lines.append(f"  - (+{len(covenant_rows) - 6} more covenant row(s) supplied, not shown.)")
        elif instrument_covenants:
            disclosure_count = _first_present([debt], "covenant_disclosure_count")
            lines.append(
                "- Covenants disclosed per instrument (as supplied"
                + (f"; instruments with covenant disclosures: {_count_text(disclosure_count)}" if disclosure_count is not None else "")
                + "; headroom is not inferred):"
            )
            for instrument, entry in instrument_covenants[:6]:
                owner_label = _first_present([instrument], "reference", "instrument_type", "type") or "instrument"
                entry_text = _truncate(_dict_scalars_text(entry, limit=4), 220) if isinstance(entry, dict) else _line_text(entry, 220)
                lines.append(f"  - {_line_text(owner_label, 100)}: {entry_text}; evidence: {_evidence_text(_evidence_ids_from(instrument))}.")
            if len(instrument_covenants) > 6:
                lines.append(f"  - (+{len(instrument_covenants) - 6} more per-instrument covenant disclosure(s) supplied, not shown.)")
        elif covenant_summary:
            lines.append("- Covenants summary (as supplied): " + _truncate(_dict_scalars_text(covenant_summary, limit=6), 260) + ".")
        else:
            lines.append("- Covenants: unavailable/not supplied — silence is not evidence that no covenants exist or that headroom is comfortable.")
        instruments = _payload_rows(debt, "instruments")
        if instruments:
            lines.append(f"- Debt instruments supplied: {len(instruments)} (extended instrument coverage as supplied per row).")
            for row in instruments[:6]:
                inst_type = _first_present([row], "instrument_type", "type", "instrument", "label") or "instrument"
                bits = []
                for key in ("status", "maturity_date", "outstanding_principal", "carrying_amount", "commitment", "availability", "currency", "legal_issuer", "reference", "covenant_count", "history_count"):
                    if row.get(key) is not None:
                        value = row.get(key)
                        bits.append(f"{key} {_num_text(value) if _num_or_none(value) is not None else _line_text(value, 100)}")
                if row.get("terms"):
                    bits.append(f"terms {_line_text(row.get('terms'), 140)}")
                extra_keys = [key for key in row if key not in {"instrument_type", "type", "instrument", "label", "status", "maturity_date", "outstanding_principal", "carrying_amount", "commitment", "availability", "currency", "legal_issuer", "reference", "evidence_ids", "evidence_id", "covenants", "covenant_count", "terms", "history_count", "history_summary"} and not isinstance(row.get(key), (dict, list))]
                for key in extra_keys[:3]:
                    bits.append(f"{key} {_line_text(row.get(key), 100)}")
                lines.append(f"  - {_line_text(inst_type, 120)}: {'; '.join(bits) if bits else 'terms unknown'}; evidence: {_evidence_text(_evidence_ids_from(row))}.")
            if len(instruments) > 6:
                lines.append(f"  - (+{len(instruments) - 6} more debt instrument(s) supplied, not shown.)")
        else:
            lines.append("- Debt instruments: none supplied in the debt profile (unknown, not proof that no instruments exist).")
        _limitations_lines(lines, [debt, coverage], label="Debt-profile limitations", limit=3)
    else:
        lines.append("- Equibles debt profile: unavailable in the result (unknown, not zero debt, maturities or covenants).")

    shares = _d(eq.get("shareholder_returns"))
    buybacks = _d(shares.get("buybacks"))
    if buybacks:
        authorized = _first_present([buybacks], "authorized_amount", "authorization_amount", "authorized")
        remaining = _first_present([buybacks], "remaining_authorized_amount", "remaining_amount", "remaining_authorization")
        unit = _first_present([buybacks], "authorized_unit", "currency", "unit") or ""
        lines.append(
            f"- Buyback authorization (capacity, not execution): authorized {_num_text(authorized) if authorized is not None else 'unknown'} {unit}".strip()
            + f"; remaining authorized {_num_text(remaining) if remaining is not None else 'unknown'} {unit}".strip()
            + "."
        )
        ytd = _d(buybacks.get("year_to_date") or buybacks.get("yearToDate"))
        if ytd:
            executed_dollars = _first_present([ytd], "dollars_repurchased", "amount", "executed_amount")
            executed_shares = _first_present([ytd], "shares_repurchased", "shares")
            if executed_dollars is not None or executed_shares is not None:
                lines.append(
                    f"  - Executed repurchases year-to-date (as supplied): dollars {_num_text(executed_dollars) if executed_dollars is not None else 'unknown'}; "
                    f"shares {_count_text(executed_shares) if executed_shares is not None else 'unknown'}."
                )
        programs = _payload_rows(buybacks, "programs")
        for row in programs[:4]:
            announced = _first_present([row], "announced_date", "announcedDate", "date")
            auth_amount = _first_present([row], "authorized_amount", "authorizedAmount", "amount")
            rem_amount = _first_present([row], "remaining_amount", "remainingAmount", "remaining")
            auth_shares = _first_present([row], "authorized_shares", "authorizedShares")
            rem_shares = _first_present([row], "remaining_shares", "remainingShares")
            lines.append(
                f"  - Buyback program announced {_line_text(announced, 60) if announced else 'date unknown'}: authorized {_num_text(auth_amount) if auth_amount is not None else 'unknown'}"
                + (f"; authorized shares {_count_text(auth_shares)}" if auth_shares is not None else "")
                + f"; remaining {_num_text(rem_amount) if rem_amount is not None else 'unknown'}"
                + (f"; remaining shares {_count_text(rem_shares)}" if rem_shares is not None else "")
                + "."
            )
        if len(programs) > 4:
            lines.append(f"  - (+{len(programs) - 4} more buyback program(s) supplied, not shown.)")
        lines.append("- Authorizations are not executed repurchases; executed amounts are shown only where separately supplied above.")
        _limitations_lines(lines, [buybacks], label="Buyback limitations", limit=2)
    else:
        lines.append("- Buyback authorizations/execution: unavailable/unknown in the result (authorization is not treated as execution).")

    atm = shares.get("atm_programs")
    atm_payload = _d(atm) if isinstance(atm, dict) else {}
    atm_rows = _payload_rows(atm, "programs", "rows")
    atm_summary = _payload_summary(atm_payload)
    if isinstance(atm, (list, tuple)):
        atm_rows = [row for row in atm if isinstance(row, dict)]
    if atm_rows or atm_summary or atm_payload.get("available") is True:
        if atm_summary:
            lines.append("- ATM programs summary (as supplied): " + _truncate(_dict_scalars_text(atm_summary, limit=8), 300) + ".")
            for label, key in (
                ("sold amount total by currency", "sold_amount_total_by_currency"),
                ("remaining amount total by currency", "remaining_amount_total_by_currency"),
            ):
                by_currency = atm_summary.get(key)
                if isinstance(by_currency, dict) and by_currency:
                    lines.append(
                        f"  - ATM {label} (as supplied): "
                        + "; ".join(f"{_line_text(currency, 40)} {_num_text(amount)}" for currency, amount in list(by_currency.items())[:4])
                        + "."
                    )
        for row in atm_rows[:4]:
            announced = _first_present([row], "announced_date", "announcedDate", "start_date", "date")
            authorized_amount = _first_present(
                [row], "capacity_amount", "authorized_amount", "authorizedAmount", "authorization_amount", "amount_authorized", "capacity"
            )
            authorized_shares = _first_present([row], "capacity_shares", "authorized_shares", "authorizedShares", "shares_authorized")
            sold_amount = _first_present([row], "sold_amount", "amount_sold", "issued_amount", "shares_issued", "shares_sold")
            sold_shares = _first_present([row], "sold_shares", "shares_sold_count", "sold_share_count")
            proceeds = _first_present([row], "gross_proceeds", "proceeds")
            remaining_amount = _first_present([row], "remaining_amount", "remainingAmount", "remaining_authorized_amount")
            remaining_shares = _first_present([row], "remaining_shares", "remainingShares")
            sold_as_of = _first_present([row], "sold_as_of", "soldSharesAsOf")
            remaining_as_of = _first_present([row], "remaining_as_of", "remainingSharesAsOf")
            lines.append(
                f"  - ATM program announced {_line_text(announced, 60) if announced else 'date unknown'}: authorized {_num_text(authorized_amount) if authorized_amount is not None else 'unknown'}"
                + (f"; authorized shares {_count_text(authorized_shares)}" if authorized_shares is not None else "")
                + f"; sold/issued {_num_text(sold_amount) if sold_amount is not None else 'unknown'}"
                + (f"; shares sold {_count_text(sold_shares)}" if sold_shares is not None else "")
                + (f"; gross proceeds {_num_text(proceeds)}" if proceeds is not None else "")
                + f"; remaining {_num_text(remaining_amount) if remaining_amount is not None else 'unknown'}"
                + (f"; remaining shares {_count_text(remaining_shares)}" if remaining_shares is not None else "")
                + (f"; sold as of {_line_text(sold_as_of, 60)}" if sold_as_of else "")
                + (f"; remaining as of {_line_text(remaining_as_of, 60)}" if remaining_as_of else "")
                + "."
            )
        if len(atm_rows) > 4:
            lines.append(f"  - (+{len(atm_rows) - 4} more ATM program(s) supplied, not shown.)")
        lines.append("- ATM authorization is capacity, not shares actually sold; sold/issued amounts above are shown only where supplied.")
        _limitations_lines(lines, [atm_payload, atm_summary], label="ATM limitations", limit=2)
    else:
        lines.append("- ATM programs: unavailable/unknown in the result (no authorization is treated as issuance).")

    dividends = shares.get("dividends")
    splits = shares.get("splits")
    if isinstance(dividends, (dict, list)) or isinstance(splits, (dict, list)):
        div_rows = _payload_rows(dividends) if isinstance(dividends, (dict, list)) else []
        div_summary = _payload_summary(dividends) if isinstance(dividends, dict) else {}
        div_count = _first_present([div_summary, _d(dividends)], "trailing_12m_count", "count", "record_count") if isinstance(dividends, dict) else None
        if div_count is None and div_rows:
            div_count = len(div_rows)
        split_rows = _payload_rows(splits) if isinstance(splits, (dict, list)) else []
        split_count = len(split_rows) if split_rows else (_d(splits).get("count") if isinstance(splits, dict) else None)
        lines.append(
            f"- Dividends/splits context: dividends {_count_text(div_count) if div_count is not None else 'unknown'} supplied observation(s); "
            f"splits {_count_text(split_count) if split_count is not None else 'unknown'} supplied event(s)."
        )

    capital = _d(result.get("capital_allocation")) if isinstance(result, dict) else {}
    per_share = _d(capital.get("equibles_per_share_economics"))
    if not per_share:
        lines.append("- Equibles per-share economics: unavailable/unknown in the result (buybacks, SBC and ATM effects are not asserted as zero).")
        _limitations_lines(lines, [capital], label="Per-share economics limitations", limit=2)
    elif per_share.get("available") is False:
        lines.append("- Equibles per-share economics: unavailable in the result as supplied; no buyback/SBC/ATM amount is asserted.")
        _limitations_lines(lines, [per_share], label="Per-share economics limitations", limit=3)
    else:
        buybacks_value = _first_present([per_share], "buybacks", "buybacks_total", "executed_buybacks")
        sbc_value = _first_present([per_share], "sbc", "sbc_total")
        lines.append(
            "- Equibles per-share economics: "
            f"buybacks {_amount_payload_text(buybacks_value) if buybacks_value is not None else 'unknown'}; "
            f"SBC {_amount_payload_text(sbc_value) if sbc_value is not None else 'unknown'}; "
            f"buybacks minus SBC {_amount_payload_text(per_share.get('buybacks_minus_sbc')) if per_share.get('buybacks_minus_sbc') is not None else 'unknown'}; "
            f"buybacks/SBC {_amount_payload_text(per_share.get('buybacks_over_sbc')) if _num_or_none(per_share.get('buybacks_over_sbc')) is None and isinstance(per_share.get('buybacks_over_sbc'), dict) else _ratio_text(per_share.get('buybacks_over_sbc'))}."
        )
        atm_value = per_share.get("atm") if per_share.get("atm") is not None else per_share.get("atm_programs")
        if isinstance(atm_value, dict) and ("sold_amounts_disclosed" in atm_value or "capacity_amounts" in atm_value):
            atm_bits = []
            if atm_value.get("program_count") is not None:
                atm_bits.append(f"programs {_count_text(atm_value.get('program_count'))}")
            for key, field_label in (
                ("sold_amounts_disclosed", "sold amounts disclosed"),
                ("sold_shares_disclosed", "sold shares disclosed"),
                ("remaining_amounts", "remaining amounts"),
                ("remaining_shares", "remaining shares"),
                ("capacity_amounts", "capacity amounts"),
                ("capacity_shares", "capacity shares"),
            ):
                values = [value for value in _lst(atm_value.get(key)) if value is not None]
                if values:
                    atm_bits.append(f"{field_label} {_readable_list(values, limit=4)}")
            if atm_bits:
                lines.append("  - ATM in per-share economics (as supplied): " + "; ".join(atm_bits) + ".")
        elif atm_value is not None:
            lines.append(f"  - ATM in per-share economics (as supplied): {_amount_payload_text(atm_value)}.")
        evolution = _d(per_share.get("share_evolution"))
        if evolution:
            first_shares = _first_present([evolution], "first_shares", "shares_first", "initial_shares")
            last_shares = _first_present([evolution], "last_shares", "shares_last", "final_shares")
            first_period = _first_present([evolution], "first_period", "start_period")
            last_period = _first_present([evolution], "last_period", "end_period")
            verdict = "whether the share count fell is unknown from the supplied evolution"
            first_num, last_num = _num_or_none(first_shares), _num_or_none(last_shares)
            if first_num is not None and last_num is not None:
                verdict = "share count fell" if last_num < first_num else "share count did not fall (it rose)" if last_num > first_num else "share count was unchanged on supplied endpoints"
            else:
                reduction = _num_or_none(_first_present([evolution], "net_reduction_pct"))
                change_pct = _num_or_none(_first_present([evolution], "net_change_pct"))
                if reduction is not None and reduction != 0:
                    verdict = "share count fell" if reduction > 0 else "share count did not fall (it rose)"
                elif change_pct is not None and change_pct != 0:
                    verdict = "share count fell" if change_pct < 0 else "share count did not fall (it rose)"
            lines.append(
                f"  - Share evolution: {_line_text(first_period, 60) if first_period else 'first period unknown'} {_count_text(first_shares)} -> "
                f"{_line_text(last_period, 60) if last_period else 'last period unknown'} {_count_text(last_shares)}; "
                f"net change {_frac_pct(evolution.get('net_change_pct')) if _num_or_none(evolution.get('net_change_pct')) is not None else 'unknown'}; "
                f"net reduction {_frac_pct(evolution.get('net_reduction_pct')) if _num_or_none(evolution.get('net_reduction_pct')) is not None else 'unknown'}; "
                f"basis {_line_text(evolution.get('basis'), 160) if evolution.get('basis') else 'unknown'}; conclusion: {verdict}."
            )
        else:
            lines.append("  - Share evolution: unavailable/unknown in the per-share economics (whether the share count fell cannot be told from buybacks alone).")
        assessment = per_share.get("per_share_assessment")
        if assessment is not None:
            lines.append(f"  - Per-share assessment (as supplied): {_line_text(assessment, 280)}.")
        observations = [row for row in _lst(per_share.get("observations")) if isinstance(row, (dict, str))]
        for row in observations[:4]:
            text = _first_present([row], "statement", "text", "observation") if isinstance(row, dict) else row
            if text:
                lines.append(f"  - Observation (as supplied): {_line_text(text, 240)}.")
        if len(observations) > 4:
            lines.append(f"  - (+{len(observations) - 4} more per-share observation(s) supplied, not shown.)")
        _limitations_lines(lines, [per_share], label="Per-share economics limitations", limit=3)
    lines.append("- This section is reporting context only and does not alter the forecast or valuation above/below.")
    lines.append("")


def _render_accounting_quality_section(lines, result):
    # Accounting quality
    lines.append("## Accounting quality")
    accounting_bridge = _first_dict(result.get("accounting_bridge"), _d(result.get("forecast")).get("accounting_bridge"))
    acc_verification = _first_dict(
        result.get("accounting_bridge_verification"),
        _d(_d(result.get("forecast")).get("ai_validation")).get("accounting_bridge_verification"),
    )
    all_findings = _redflag_findings(result)
    accounting_findings = [f for f in all_findings if _finding_matches(f, ("accounting", "capitaliz", "content", "intangible", "restatement", "auditor", "audit"))][:4]
    # Legacy research flags with accounting wording are supplementary only.
    if not accounting_bridge and not acc_verification and not accounting_findings:
        lines.append("- Accounting bridge assessment unavailable in the result; accounting quality is therefore not asserted (unavailable is not the same as no adjustment required).")
    else:
        archetype_label = accounting_bridge.get("archetype") or accounting_bridge.get("canonical_archetype")
        applies = accounting_bridge.get("applies_to_forecast")
        reverted = accounting_bridge.get("reverted") or acc_verification.get("reverted")
        verification_status = accounting_bridge.get("verification_status") or acc_verification.get("status")
        if reverted:
            disposition = f"**reverted** (verification status: {verification_status or 'not_verified'}); the adjustment was not left in the forecast"
        elif applies:
            disposition = f"**applied to forecast** (verification: {verification_status or 'recorded in the bridge'})"
        elif verification_status and verification_status != "not_applicable":
            disposition = f"not applied (verification: {verification_status})"
        elif accounting_bridge.get("limitation") and "not positive" in str(accounting_bridge.get("limitation")).lower():
            disposition = "**no adjustment required** on the reconciled evidence (no positive incremental investment)"
        elif archetype_label == "general" and not accounting_bridge.get("limitation"):
            disposition = "**no industry-specific adjustment required** on available evidence (general bridge)"
        elif accounting_bridge.get("limitation"):
            disposition = "**unavailable / refused** — a required bridge could not be reconstructed safely"
        else:
            disposition = "not applied on available evidence"
        lines.append(
            f"- Bridge: archetype {archetype_label or 'n/a'}"
            + (
                f" (canonical {accounting_bridge.get('canonical_archetype')})"
                if accounting_bridge.get("canonical_archetype") and accounting_bridge.get("canonical_archetype") != archetype_label
                else ""
            )
            + f"; disposition: {disposition}; applies_to_forecast={applies if applies is not None else 'n/a'}"
            + (f"; reconciled={accounting_bridge.get('reconciled')}" if accounting_bridge.get("reconciled") is not None else "")
            + (f"; reliability_cap={accounting_bridge.get('reliability_cap')}" if accounting_bridge.get("reliability_cap") else "")
            + "."
        )
        if accounting_bridge.get("content_investment_m") is not None:
            lines.append(f"- Content cash investment in FCFF capex base: {_fmt(_num_or_none(accounting_bridge.get('content_investment_m')), 1)}m (amount actually bridged, where the bridge applies).")
        detail = _d(accounting_bridge.get("detail"))
        detail_keys = [
            ("content_production_m", "content additions", False),
            ("content_amortization_m", "content amortization", False),
            ("content_cash_payments_m", "content cash payments", False),
            ("content_cash_additions_m", "content cash additions", False),
            ("content_liability_change_m", "content liability change", False),
            ("expected_cash_paid_m", "expected cash paid (additions - liability change)", False),
            ("reconciliation_discrepancy_m", "reconciliation discrepancy", False),
            ("reconciliation_tolerance_m", "reconciliation tolerance", False),
            ("capex_tangible_m", "tangible capex", False),
            ("capex_intangible_m", "capitalized intangible capex", False),
            ("intangible_intensity", "intangible intensity", True),
            ("reinvestment_gap_m", "reinvestment gap vs D&A", False),
            ("depreciation_amortization_m", "reported D&A", False),
            ("capex_base_m", "reported capex base", False),
        ]
        detail_bits = []
        for key, label, is_fraction in detail_keys:
            if detail.get(key) is not None:
                detail_bits.append(f"{label} {_frac_pct(detail.get(key)) if is_fraction else _fmt(_num_or_none(detail.get(key)), 1)}")
        if detail_bits:
            lines.append("- Bridge detail: " + "; ".join(detail_bits) + ".")
        overlap = _d(accounting_bridge.get("overlap_evidence") or detail.get("overlap_evidence"))
        if overlap:
            lines.append("- Overlap evidence (prevents double counting): " + _dict_scalars_text(overlap, limit=4) + ".")
        if accounting_bridge.get("missing_observations"):
            lines.append("- Missing observations preventing a bridge: " + _readable_list(accounting_bridge.get("missing_observations"), limit=5) + ".")
        if acc_verification:
            lines.append(
                f"- FCFF verification: status {acc_verification.get('status') or 'n/a'}; year-1 FCFF delta {_fmt(_num_or_none(acc_verification.get('fcff_delta_year1')), 1)}m, "
                f"total FCFF delta {_fmt(_num_or_none(acc_verification.get('fcff_delta_total')), 1)}m"
                + (f"; note: {_truncate(acc_verification.get('note'), 220)}" if acc_verification.get("note") else "")
                + "."
            )
        if accounting_bridge.get("limitation"):
            lines.append(f"- Limitation: {_truncate(accounting_bridge.get('limitation'), 300)}")
        elif not applies and not reverted:
            lines.append(
                "- Limitation: none recorded beyond the disposition above; 'no adjustment required' is distinguished from 'unavailable' by the limitation field (present = unavailable/refused, absent with a general/zero-investment bridge = no adjustment required)."
            )
    _render_equibles_non_gaap_lines(lines, result)
    if accounting_findings:
        lines.append("- Accounting-related red-flag findings:")
        lines.extend(_finding_line(f) for f in accounting_findings)
    lines.append("")
    return accounting_bridge, all_findings


def _render_operating_kpis_section(lines, profile_payload, research, result):
    # Operating KPIs and historical evolution
    lines.append("## Operating KPIs and historical evolution")
    operating = _first_dict(result.get("operating_drivers"), profile_payload.get("operating_drivers"), research.get("operating_drivers"))
    _KPI_MEANING = {
        "subscribers": "subscriber count",
        "members": "member count",
        "arpu": "average revenue per user/subscriber",
        "arm": "average revenue per member",
        "units": "units/shipments",
        "volume": "volume/production",
        "price": "price per unit",
        "occupancy": "occupancy rate",
        "stores": "store count",
        "restaurants": "restaurant count",
        "take_rate": "take rate",
        "backlog": "backlog",
        "revenue_growth": "revenue growth",
        "volume_growth": "volume growth",
        "price_growth": "price growth",
        "fx_neutral_growth": "FX-neutral growth",
        "operating_margin": "operating margin",
        "margin_change": "margin change",
        "same_store_sales": "comparable/same-store sales growth",
        "arr": "annual recurring revenue",
        "rpo": "remaining performance obligations",
        "reserves": "reserves/production capacity",
        "nim": "net interest margin",
        "loan_growth": "loan growth",
    }
    _RATE_KINDS_DISPLAY = {"occupancy", "take_rate", "revenue_growth", "volume_growth", "price_growth", "fx_neutral_growth", "fx", "operating_margin", "same_store_sales", "nim", "loan_growth"}
    if not operating:
        lines.append("- Operating-driver extraction unavailable in the result; no KPI history is asserted and missing KPIs are not zero.")
    else:
        drivers = [row for row in _lst(operating.get("drivers")) if isinstance(row, dict)]
        pairs = [row for row in _lst(operating.get("pairs")) if isinstance(row, dict)]
        lines.append(
            f"- Extraction: available={operating.get('available', bool(drivers))}; driver_count={operating.get('driver_count', len(drivers))}; "
            f"discovered kinds: {_readable_list(operating.get('discovered_kinds'), limit=10)}; counts: {_dict_scalars_text(_d(operating.get('counts')), limit=6)}."
        )
        if drivers:
            lines.append("- Drivers (ordered by KPI, then period, so historical evolution is visible; validated ≠ partial/refused):")
            ordered = sorted(drivers, key=lambda r: (str(r.get("kind") or ""), str(r.get("period_end") or r.get("period") or "")))
            for row in ordered[:14]:
                kind = row.get("kind") or "driver"
                value = row.get("normalized_value", row.get("value"))
                unit = row.get("normalized_unit") or row.get("unit") or ""
                currency = row.get("currency") or ""
                if kind in _RATE_KINDS_DISPLAY and _num_or_none(value) is not None:
                    value_text = _frac_pct(value) if abs(_num_or_none(value)) <= 1.5 else _pct(value)
                elif row.get("low") is not None or row.get("high") is not None:
                    low_text = _value_text(row.get("low")) if row.get("low") is not None else "n/a"
                    high_text = _value_text(row.get("high")) if row.get("high") is not None else "n/a"
                    value_text = f"bound {low_text}-{high_text} ({row.get('bound') or 'one-sided'})"
                else:
                    value_text = _value_text(value)
                period_text = row.get("period_end") or row.get("period") or "period not stated"
                if row.get("period_start"):
                    period_text = f"{row.get('period_start')} to {period_text}"
                period_suffix = f" ({row.get('period_type')})" if row.get("period_type") else ""
                basis_text = row.get("basis") or "basis not stated"
                lines.append(
                    f"  - **{kind}** ({_KPI_MEANING.get(kind, str(kind).replace('_', ' '))}): {value_text} {unit} {currency}".strip()
                    + f"; period {period_text}{period_suffix}; basis {basis_text}; segment {row.get('segment') or 'company/unstated'}; status **{row.get('status') or 'unstated'}**; evidence: {_evidence_text(row.get('evidence_ids'))}."
                    + (f" Limitation: {_truncate(_readable_list(row.get('limitations'), limit=2), 180)}" if row.get("limitations") else "")
                )
            if len(ordered) > 14:
                lines.append(f"  - (+{len(ordered) - 14} more driver observations in the result JSON.)")
        else:
            lines.append("- No operating KPI driver observations recorded; absence is not evidence of zero subscribers/units/price or any other KPI.")
        validated_pairs = [row for row in pairs if row.get("reconciled") or row.get("status") == "validated"]
        if pairs:
            lines.append(
                f"- Two-factor pairs (volume x price): {len(pairs)} recorded, {len(validated_pairs)} reconciled/validated; reconciled means the product matches reported segment revenue within tolerance."
            )
            for row in pairs[:6]:
                lines.append(
                    f"  - {row.get('volume_kind') or row.get('volume')} x {row.get('price_kind') or row.get('price')}: segment {row.get('segment') or 'unstated'}, period {row.get('period_end') or 'n/a'}, "
                    f"status {row.get('status') or 'n/a'} (reconciled={row.get('reconciled')}); computed revenue {_value_text(row.get('computed_revenue'))} vs reported {_value_text(row.get('reported_revenue', row.get('reported_revenue_absolute')))}"
                    + (f" (difference {_share_pct(row.get('difference_pct'))})" if row.get("difference_pct") is not None else "")
                    + (f"; reason: {_truncate(row.get('reason'), 180)}" if row.get("reason") else "")
                    + f"; evidence: {_evidence_text(row.get('evidence_ids'))}."
                )
        else:
            lines.append("- Two-factor volumexprice pairs: none recorded (no reconciled pair is asserted).")
        cov = _d(operating.get("coverage"))
        if cov:
            lines.append(
                f"- Driver coverage: multi_segment={cov.get('multi_segment')}, complete={cov.get('complete')}, coverage_fraction={_share_pct(cov.get('coverage_fraction'))}, "
                f"scope={cov.get('scope') or 'n/a'}; segments: {_readable_list(cov.get('segments'), limit=6)}."
            )
        refusals_od = [row for row in _lst(operating.get("refusals")) if isinstance(row, dict)]
        if refusals_od:
            lines.append("- Driver refusals (refused/partial values are never rewritten as zero):")
            for row in refusals_od[:5]:
                lines.append(
                    f"  - {row.get('stage') or 'extraction'}: {_truncate(row.get('reason') or row.get('detail') or _readable_item(row), 220)}"
                    + (f" (evidence: {_evidence_text(row.get('evidence_ids'))})" if row.get("evidence_ids") else "")
                    + "."
                )
        if operating.get("limitations"):
            lines.append("- Operating-driver limitations: " + _readable_list(operating.get("limitations"), limit=3) + ".")
    lines.append("")


def _render_management_quality_section(lines, all_findings, research, result):
    # Management quality and governance
    lines.append("## Management quality and governance")
    mgmt = _d(research.get("management_and_governance"))
    top_guidance = _d(result.get("management_guidance"))
    guidance_block = _d(research.get("management_guidance_and_accuracy"))
    quality_raw = top_guidance.get("management_quality", guidance_block.get("management_quality", mgmt.get("management_quality")))
    quality_basis = guidance_block.get("management_quality_basis") or mgmt.get("management_quality_basis")
    quality_label = None
    if isinstance(quality_raw, dict):
        quality_label = quality_raw.get("management_quality") or quality_raw.get("label") or quality_raw.get("quality")
        quality_basis = quality_basis or quality_raw.get("basis")
    elif quality_raw:
        quality_label = str(quality_raw)
    track_record = _first_dict(
        top_guidance.get("management_track_record"),
        top_guidance.get("historical_accuracy"),
        guidance_block.get("historical_accuracy"),
        guidance_block.get("management_track_record"),
        _d(quality_raw).get("guidance_track_record") if isinstance(quality_raw, dict) else {},
    )
    governance_findings = [f for f in all_findings if _finding_matches(f, ("governance", "management", "board", "auditor", "related_part", "insider", "compensation", "executive", "directors"))][:5]
    if quality_label:
        unknown_note = (
            " Unknown is not healthy or positive; it means execution/governance quality could not be inferred from the available like-for-like evidence."
            if str(quality_label).lower() in {"unknown", "unavailable", "none"}
            else ""
        )
        lines.append(f"- Management quality (guidance track-record based, where recorded): **{quality_label}**." + unknown_note)
    else:
        lines.append("- Management quality: **unknown** — no recorded management-quality verdict in the result; unknown is not healthy or positive.")
    if quality_basis:
        lines.append(f"- Basis: {_truncate(_readable_item(quality_basis) if isinstance(quality_basis, (dict, list)) else quality_basis, 300)}")
    if track_record:
        lines.append(
            f"- Guidance track record behind the verdict: evaluated={track_record.get('evaluated', 'n/a')}, hits={track_record.get('hits', 'n/a')}, misses={track_record.get('misses', 'n/a')}, "
            f"hit_rate={_share_pct(track_record.get('hit_rate')) if track_record.get('hit_rate') is not None else 'n/a'}."
        )
        misses_detail = [row for row in _lst(track_record.get("misses_detail")) if isinstance(row, dict)]
        if misses_detail:
            lines.append(
                "- Missed commitments (with actuals): "
                + "; ".join(
                    f"{r.get('metric')} {r.get('period')}: guidance {_value_text(r.get('guidance_low'))}-{_value_text(r.get('guidance_high'))} vs actual {_value_text(r.get('actual'))}"
                    for r in misses_detail[:4]
                )
                + "."
            )
    fiscal_block = _d(guidance_block.get("fiscal_calendar")) or _d(top_guidance.get("fiscal_calendar"))
    fiscal_growth = _d(guidance_block.get("fiscal_calendar_growth")) or _d(top_guidance.get("fiscal_calendar_growth"))
    if fiscal_block.get("fiscal_year_label"):
        fiscal_bits = [f"{fiscal_block.get('fiscal_year_label')} is a disclosed {fiscal_block.get('weeks')}-week fiscal year"]
        if fiscal_block.get("additional_week_quarter"):
            fiscal_bits.append(f"additional week in {fiscal_block.get('additional_week_quarter')}")
        if fiscal_block.get("extra_week_revenue_m") is not None:
            fiscal_bits.append(f"disclosed extra-week revenue ~{_fmt(_num_or_none(fiscal_block.get('extra_week_revenue_m')), 0)}m {fiscal_block.get('currency') or ''}".strip())
        if fiscal_growth.get("reported_growth") is not None or fiscal_growth.get("comparable_52_week_growth") is not None:
            fiscal_bits.append(
                f"reported growth {_frac_pct(fiscal_growth.get('reported_growth'))} vs comparable 52-week growth {_frac_pct(fiscal_growth.get('comparable_52_week_growth'))} "
                f"(base {fiscal_growth.get('base_period') or 'reported base'}); reported guidance is preserved unchanged"
            )
        lines.append("- Fiscal calendar (disclosed): " + "; ".join(fiscal_bits) + ".")
    if mgmt.get("assessment"):
        lines.append(f"- Research management assessment: {_truncate(_readable_item(mgmt.get('assessment')), 220)}")
    lines.extend(_ai_claims(research, "financials_management_guidance", 5))
    if not _ai_claims(research, "financials_management_guidance", 1):
        lines.append(f"- AI management assessment unavailable or failed grounding validation; management/governance evidence excerpts acquired: {mgmt.get('guidance_evidence_count', 0)}.")
    _render_equibles_governance_lines(lines, result)
    if governance_findings:
        lines.append("- Governance/management red-flag findings:")
        lines.extend(_finding_line(f) for f in governance_findings)
    else:
        lines.append("- Governance/management red-flag findings: none recorded in the authoritative findings list (absence of a finding is not, by itself, proof governance is healthy).")
    lines.append(
        f"- Governance/guidance evidence IDs: {_evidence_text(mgmt.get('guidance_evidence_ids') or guidance_block.get('guidance_evidence_ids') or top_guidance.get('guidance_evidence_ids'), limit=8)}"
    )
    lines.append("")
    return guidance_block, top_guidance, track_record


def _render_guidance_section(lines, guidance_block, top_guidance, track_record):
    # Guidance history and credibility
    lines.append("## Management guidance history and credibility")
    guidance = guidance_block
    commitments = [row for row in _lst(top_guidance.get("commitments") or guidance.get("structured_commitments")) if isinstance(row, dict)]
    lines.append(
        f"- Guidance/outlook evidence records: {guidance.get('guidance_evidence_count', top_guidance.get('guidance_evidence_count', len(commitments)))}; "
        f"IDs: {_evidence_text(guidance.get('guidance_evidence_ids') or top_guidance.get('guidance_evidence_ids'), limit=8)}; commitments recorded: {len(commitments)}."
    )
    if commitments:
        for row in commitments[:8]:
            low, high = row.get("low"), row.get("high")
            if row.get("bound") == "min" and low is not None:
                range_text = f"at least {_value_text(low)}"
            elif row.get("bound") == "max" and high is not None:
                range_text = f"at most {_value_text(high)}"
            elif low is not None and high is not None:
                range_text = f"{_value_text(low)}-{_value_text(high)}"
            elif low is not None:
                range_text = f"at least {_value_text(low)}"
            elif high is not None:
                range_text = f"at most {_value_text(high)}"
            else:
                range_text = "range not stated"
            midpoint_text = f" (midpoint {_value_text(row.get('midpoint'))})" if row.get("midpoint") is not None else ""
            actual_text = f"; actual {_value_text(row.get('actual'))} ({row.get('actual_period') or 'period n/a'})" if row.get("actual") is not None else ""
            lines.append(
                f"  - {row.get('metric') or 'metric'} {row.get('period') or 'period n/a'}: {range_text}{midpoint_text} {row.get('unit') or ''} {row.get('currency') or ''}".strip()
                + f"; basis {row.get('basis') or row.get('accounting_basis') or 'reported/unstated'}; status {row.get('status') or 'pending'}"
                + actual_text
                + f"; source evidence: {_evidence_text(row.get('source_evidence_ids') or row.get('evidence_ids'))}."
            )
        if len(commitments) > 8:
            lines.append(f"  - (+{len(commitments) - 8} more commitments in the result JSON.)")
    else:
        forward_by_metric = top_guidance.get("forward_guidance_by_metric") or guidance.get("forward_guidance")
        forward_rows = []
        if isinstance(forward_by_metric, dict):
            forward_rows = [{"metric": metric, **_d(row)} for metric, row in forward_by_metric.items()]
        elif isinstance(forward_by_metric, list):
            forward_rows = [row for row in forward_by_metric if isinstance(row, dict)]
        if forward_rows:
            lines.append("- Forward guidance by metric (structured commitments list absent):")
            for row in forward_rows[:6]:
                lines.append(
                    f"  - {row.get('metric')}: {_value_text(row.get('next_period_low', row.get('low')))}-{_value_text(row.get('next_period_high', row.get('high')))} for {row.get('period') or 'n/a'}; evidence: {_evidence_text(row.get('evidence_ids') or row.get('source_evidence_ids'))}."
                )
        else:
            lines.append("- No structured quantitative guidance commitments recorded; no guidance anchor or accuracy score is asserted (and credibility is not zero).")
    credibility = top_guidance.get("credibility", guidance.get("credibility"))
    hist = _first_dict(top_guidance.get("management_track_record"), top_guidance.get("historical_accuracy"), guidance.get("historical_accuracy"), track_record)
    if hist or credibility is not None:
        credibility_text = f"{_value_text(credibility)} ({_share_pct(credibility)})" if _num_or_none(credibility) is not None else "withheld"
        lines.append(
            f"- Credibility: {credibility_text}; evaluation counts: evaluated={hist.get('evaluated', 'n/a')}, hits={hist.get('hits', 'n/a')}, misses={hist.get('misses', 'n/a')}, "
            f"hit_rate={_share_pct(hist.get('hit_rate')) if hist.get('hit_rate') is not None else 'n/a'}, directionally_correct={hist.get('directionally_correct', 'n/a')}."
            + (" Credibility is withheld (not zero) until enough like-for-like realised commitments have been evaluated." if credibility is None else "")
        )
    comparison_summary = _first_dict(top_guidance.get("comparison_summary"), guidance.get("comparison_summary"))
    comparison_rows = [row for row in _lst(guidance.get("comparison_rows") or _d(top_guidance.get("comparison")).get("rows")) if isinstance(row, dict)]
    # comparison_summary may hold counts (agree/differ/incomparable) or grouped rows; render counts, never the raw object.
    if comparison_summary or comparison_rows:
        if comparison_summary:
            lines.append(
                f"- Guidance vs internal model: agree={comparison_summary.get('agree', 'n/a')}, differ={comparison_summary.get('differ', 'n/a')}, incomparable={comparison_summary.get('incomparable', 'n/a')}, "
                f"total={comparison_summary.get('total', len(comparison_rows) or 'n/a')}, material_differences={comparison_summary.get('material_differences', 'n/a')}, "
                f"unresolved_differences={comparison_summary.get('unresolved_differences', 'n/a')} (guidance never overrides the model)."
            )
        for row in comparison_rows[:6]:
            if row.get("status") in {"differ", "incomparable"}:
                lines.append(
                    f"  - {row.get('status')} — {row.get('metric')} {row.get('period') or ''}: model {_value_text(row.get('model_value'))} vs guidance {_value_text(row.get('guidance_low', row.get('low')))}-{_value_text(row.get('guidance_high', row.get('high')))}"
                    + (f"; reason: {_truncate(row.get('reason'), 180)}" if row.get("reason") else "")
                    + (f"; resolution: {row.get('resolution')}" if row.get("resolution") else "")
                    + "."
                )
    guidance_limitations = top_guidance.get("limitations") or guidance.get("limitations")
    if guidance_limitations:
        lines.append("- Guidance limitations: " + _readable_list(guidance_limitations, limit=3) + ".")
    elif guidance.get("limitation"):
        lines.append(f"- Limitation: {_truncate(guidance.get('limitation'), 260)}")
    lines.append("")
    return comparison_summary


def _render_business_driver_assessment_section(lines, result):
    """Report evidence-based vs explicitly unknown business drivers."""
    lines.append("## Business-driver assessment")
    assessment = _d(result.get("business_driver_assessment"))
    rows = [row for row in _lst(assessment.get("rows")) if isinstance(row, dict)]
    if not assessment or assessment.get("available") is False or not rows:
        lines.append("- Business-driver assessment unavailable or no drivers recorded; undisclosed drivers are not treated as observed.")
    else:
        for row in rows:
            lines.append(
                f"- **{row.get('driver')}** — status {row.get('status') or 'unknown'}; direction {row.get('current_direction') or 'unknown'}; "
                f"forecast relevance {row.get('forecast_relevance') or row.get('linked_assumption') or 'unstated'}; confidence {row.get('confidence') or 'unstated'}; "
                f"historical evidence: {_truncate(row.get('historical_evidence') or 'not disclosed', 240)}"
                + (f"; mitigations {_readable_list(row.get('mitigations'), limit=3)}" if row.get("mitigations") else "")
                + f"; evidence: {_evidence_text(row.get('evidence_ids'))}."
            )
    if assessment.get("limitations"):
        lines.append("- Driver-assessment limitations: " + _readable_list(assessment.get("limitations"), limit=4) + ".")
    lines.append("")


def _render_competitive_intelligence_section(lines, result):
    """Report competitor/substitute discovery, moat quality and structural-disruption evidence."""
    payload = _d(result.get("competitive_intelligence"))
    lines.append("## Competitive landscape and structural disruption")
    if not payload or payload.get("available") is False:
        lines.append("- Competitive/disruption intelligence unavailable; competitor and substitution claims are not asserted.")
        if payload.get("limitations"):
            lines.append("- Limitations: " + _readable_list(payload.get("limitations"), limit=3) + ".")
        lines.append("")
        return
    landscape = _d(payload.get("competitive_landscape"))
    for key, label in (
        ("direct_competitors", "Direct competitors"),
        ("emerging_competitors", "Emerging competitors"),
        ("substitutes", "Substitutes / alternative ways to solve the need"),
        ("open_source_internal_alternatives", "Open-source or internal alternatives"),
        ("economic_comparables", "Economic comparables (not necessarily direct competitors)"),
    ):
        rows = [row for row in _lst(landscape.get(key) or landscape.get("open_source_or_internal" if key == "open_source_internal_alternatives" else key)) if isinstance(row, dict)]
        if rows:
            bits = []
            for row in rows[:8]:
                bits.append(
                    f"{row.get('name') or row.get('ticker') or 'unnamed'}"
                    + (f" ({row.get('ticker')})" if row.get("ticker") else "")
                    + f" [{row.get('verification_status') or row.get('source_type') or 'unverified'}; {_truncate(row.get('basis') or '', 120)}]"
                )
            lines.append(f"- {label}: " + "; ".join(bits) + ".")
        else:
            lines.append(f"- {label}: none evidenced in the supplied evidence register (not asserted absent).")
    if landscape.get("gaps"):
        lines.append("- Landscape gaps: " + _readable_list(landscape.get("gaps"), limit=5) + ".")
    structure = _d(payload.get("market_structure"))
    for row in [item for item in _lst(structure.get("findings")) if isinstance(item, dict)][:6]:
        if row.get("status") != "evidenced":
            continue
        value_bits = []
        if row.get("value") is not None:
            value_bits.append(f"{_fmt(_num_or_none(row.get('value')), 2)} {row.get('currency') or ''} {row.get('scale') or ''}".strip())
        if row.get("percent") is not None:
            value_bits.append(_fmt(_num_or_none(row.get("percent")), 1) + "%")
        lines.append(
            f"- Market structure — {row.get('dimension') or row.get('topic') or 'finding'}"
            + (f" ({', '.join(value_bits)})" if value_bits else "")
            + f": {_truncate(row.get('excerpt') or row.get('statement') or row.get('note') or '', 220)}; evidence: {_evidence_text(row.get('evidence_ids'))}."
        )
    if structure.get("gaps"):
        lines.append("- Market-structure gaps: " + _readable_list(structure.get("gaps"), limit=5) + ".")
    moat = _d(payload.get("moat"))
    advantages = [row for row in _lst(moat.get("advantages")) if isinstance(row, dict)]
    if advantages:
        evidenced = [row for row in advantages if row.get("status") == "evidenced"]
        asserted = [row for row in advantages if row.get("status") != "evidenced"]
        lines.append(
            f"- Moat assessment: {moat.get('overall_status') or moat.get('assessment') or 'unassessed'}; evidenced advantages {len(evidenced)}, management/unverified assertions {len(asserted)}."
            + (f" {_truncate(moat.get('overall_assessment'), 280)}" if moat.get("overall_assessment") else "")
        )
        for row in advantages[:8]:
            lines.append(
                f"  - {row.get('mechanism') or 'advantage'} [{row.get('status') or 'unverified'}]: {_truncate(row.get('description') or row.get('excerpt') or row.get('note') or row.get('statement') or '', 200)}; "
                f"evidence {_evidence_text(row.get('evidence_ids'))}"
                + (f"; counter-evidence {_evidence_text(row.get('counter_evidence_ids'))}" if row.get("counter_evidence_ids") else "")
                + "."
            )
    else:
        lines.append(
            "- Moat advantages: none evidenced; management assertions are not treated as demonstrated advantages."
            + (f" {_truncate(moat.get('overall_assessment'), 240)}" if moat.get("overall_assessment") else "")
        )
    deterioration = [row for row in _lst(moat.get("deterioration_indicators")) if isinstance(row, dict)]
    if deterioration:
        lines.append(
            "- Deterioration indicators: "
            + "; ".join(
                f"{row.get('indicator') or 'indicator'} [{row.get('status') or 'insufficient_evidence'}]"
                + (f" — {_truncate(row.get('excerpt'), 140)}" if row.get("excerpt") else "")
                + f" ({_evidence_text(row.get('evidence_ids'))})"
                for row in deterioration[:8]
            )
            + "."
        )
    disruptions = [row for row in _lst(payload.get("disruptions")) if isinstance(row, dict)]
    if disruptions:
        for topic in disruptions:
            lines.append(f"- **Structural disruption: {topic.get('label') or topic.get('topic')}**")
            dimensions = _d(topic.get("dimensions"))
            for dim_name, dim in dimensions.items():
                if not isinstance(dim, dict):
                    continue
                status_value = dim.get("status") or "insufficient_evidence"
                notes = [str(note) for note in _lst(dim.get("notes")) if note]
                text_value = dim.get("summary") or dim.get("note") or " | ".join(notes[:2])
                lines.append(f"  - {dim_name.replace('_', ' ')}: {status_value}" + (f" — {_truncate(text_value, 180)}" if text_value else "") + f" (evidence {_evidence_text(dim.get('evidence_ids'))})")
            measurable = [row for row in _lst(topic.get("measurable_revenue")) if isinstance(row, dict)]
            if measurable:
                for row in measurable[:4]:
                    lines.append(
                        f"  - Measurable disruption revenue: {_fmt(_num_or_none(row.get('value')), 2)} {row.get('currency') or ''} {row.get('scale') or ''} ({row.get('period') or 'period not stated'}); "
                        f"definition/scope: {_truncate(row.get('definition_scope') or 'not disclosed', 160)}; incremental vs cannibalized: {row.get('incremental_vs_cannibalized') or 'not_disclosed'}; evidence {_evidence_text(_evidence_ids_from(row))}."
                    )
            else:
                lines.append("  - Measurable disruption revenue: no quantified company disclosure extracted; qualitative/marketing statements are not treated as measured revenue.")
            infra = _d(topic.get("infrastructure_costs") or topic.get("infrastructure_cost"))
            if infra:
                cost_bits = []
                for cost in [item for item in _lst(infra.get("costs")) if isinstance(item, dict)][:3]:
                    cost_bits.append(
                        f"{cost.get('treatment') or 'unknown'}"
                        + (f" {_fmt(_num_or_none(cost.get('value')), 2)} {cost.get('currency') or ''} {cost.get('scale') or ''}" if cost.get("value") is not None else "")
                        + (f" ({cost.get('period')})" if cost.get("period") else "")
                    )
                lines.append(
                    f"  - Infrastructure/disruption cost: treatment {infra.get('treatment') or 'unknown'}"
                    + (f" ({'; '.join(cost_bits)})" if cost_bits else " — no quantified cost disclosure extracted")
                    + f"; expensed disclosure {infra.get('expensed_disclosure') or 'unknown'}; capitalised disclosure {infra.get('capitalised_disclosure') or 'unknown'}; evidence {_evidence_text(infra.get('evidence_ids'))}."
                )
    else:
        lines.append("- Structural-disruption topics: none evidenced in the supplied evidence register; no disruption revenue or cost is asserted.")
    links = [row for row in _lst(payload.get("assumption_links")) if isinstance(row, dict)]
    if links:
        lines.append("- Competitive/disruption links to forecast assumptions:")
        for row in links[:8]:
            lines.append(
                f"  - {row.get('assumption')}: direction {row.get('direction')} ({row.get('status') or 'unverified'}); mechanism {_truncate(row.get('mechanism') or '', 180)}; evidence {_evidence_text(row.get('evidence_ids'))}."
            )
    if payload.get("limitations"):
        lines.append("- Competitive/disruption limitations: " + _readable_list(payload.get("limitations"), limit=4) + ".")
    lines.append("")


def _render_competitive_positioning_section(lines, peers, research, result, valuation):
    # Competitive positioning and peers
    lines.append("## Competitive positioning and Peer comparisons")
    peers = _d(peers)
    lines.append(
        f"- Discovery method: {_readable_item(peers.get('discovery_method')) if peers.get('discovery_method') is not None else 'unavailable'} (selection does not use observed valuation multiples as economic evidence)."
    )
    if peers.get("candidate_count") is not None:
        lines.append(f"- Candidates considered: {peers.get('candidate_count')}")
    lines.extend(_ai_claims(research, "segments_and_moat", 4))
    moat_payload = _d(research.get("segments_and_moat"))
    if moat_payload.get("advantages") or moat_payload.get("threats"):
        if moat_payload.get("advantages"):
            lines.append("- Stated competitive advantages: " + _readable_list(moat_payload.get("advantages"), limit=3) + ".")
        if moat_payload.get("threats"):
            lines.append("- Competitive threats: " + _readable_list(moat_payload.get("threats"), limit=3) + ".")
    baskets = peers.get("baskets") if isinstance(peers.get("baskets"), dict) else {}
    if baskets:
        for basket_name, basket in baskets.items():
            if not isinstance(basket, dict):
                continue
            med = _d(basket.get("median"))
            lines.append(
                f"- **{basket_name}:** included {_readable_item(basket.get('included'))} (count {basket.get('count')}, adequate={basket.get('adequate')}); "
                f"median EV/EBITDA {_fmt(med.get('ev_ebitda'), 1)}x, EV/EBIT {_fmt(med.get('ev_ebit'), 1)}x, P/E {_fmt(med.get('pe'), 1)}x, "
                f"revenue CAGR {_frac_pct(med.get('revenue_cagr'))}, operating margin {_frac_pct(med.get('operating_margin'))}, capex/revenue {_frac_pct(med.get('capex_pct_revenue'))}."
            )
    else:
        lines.append("- Peer baskets: none recorded; competitive positioning below rests only on per-peer metrics/similarity that are present.")
    similarity_summary = _d(peers.get("economic_similarity"))
    if _d(similarity_summary.get("counts")):
        lines.append(
            "- Economic-similarity verdict counts: "
            + _dict_scalars_text(_d(similarity_summary.get("counts")), limit=5)
            + " (pass required for peer-multiple use; fail excluded from both multiple and beta use)."
        )
    peer_metrics = peers.get("peer_metrics") if isinstance(peers.get("peer_metrics"), dict) else {}
    if peer_metrics:
        for ticker_peer, row in sorted(peer_metrics.items())[:12]:
            if not isinstance(row, dict):
                continue
            sim = _d(row.get("economic_similarity"))
            sim_text = ""
            if sim:
                components = _d(sim.get("components"))
                component_bits = []
                for comp_key in ("industry_match", "sector_match", "description_token_overlap", "sic_exact", "size_similarity"):
                    if components.get(comp_key) is not None:
                        comp_value = components.get(comp_key)
                        component_bits.append(f"{comp_key}={_share_pct(comp_value) if comp_key.endswith('_match') or comp_key == 'sic_exact' else _value_text(comp_value)}")
                sim_text = f"; similarity **{sim.get('verdict') or 'unstated'}** ({sim.get('reason') or 'no reason recorded'}; {'; '.join(component_bits) if component_bits else 'components n/a'})"
            eligibility_text = ""
            if row.get("peer_multiple_eligible") is not None or row.get("beta_eligible") is not None:
                eligibility_text = f"; peer-multiple eligible={row.get('peer_multiple_eligible')}, beta eligible={row.get('beta_eligible')}"
            refusal_text = row.get("reason") or row.get("exclusion_reason") or row.get("refusal_reason") or row.get("refusal_reasons")
            lines.append(
                f"  - {ticker_peer} ({row.get('name')}): period {row.get('period_end')}, {row.get('accounting_standard')}, revenue {_fmt(row.get('revenue_m'), 1)} USD_m, "
                f"op margin {_frac_pct(row.get('operating_margin'))}, EV/EBITDA {_fmt(row.get('ev_ebitda'), 1)}x, EV/EBIT {_fmt(row.get('ev_ebit'), 1)}x, P/E {_fmt(row.get('pe'), 1)}x, "
                f"period drift {row.get('period_compatibility_days')}d, warnings {_readable_list(row.get('comparability_warnings'), limit=3)}"
                + sim_text
                + eligibility_text
                + (f"; excluded/refused: {_truncate(_readable_item(refusal_text), 180)}" if refusal_text else "")
                + "."
            )
        if len(peer_metrics) > 12:
            lines.append(f"  - (+{len(peer_metrics) - 12} more peers in the result JSON.)")
    else:
        lines.append("- Per-peer metrics: none recorded.")
    if peers.get("refusals"):
        lines.append("- Peer-discovery refusals: " + _readable_list(peers.get("refusals"), limit=4) + ".")
    peer_methods = [m for m in _lst(_d(valuation).get("methods")) if isinstance(m, dict) and m.get("template_id") == "peer_valuation"]
    peer_refused = False
    for m in peer_methods:
        outputs = _d(m.get("outputs"))
        range_value = outputs.get("value_per_share_range")
        range_text = ""
        if isinstance(range_value, (list, tuple)) and len(range_value) == 2:
            range_text = f"{_fmt(_num_or_none(range_value[0]), 2)}-{_fmt(_num_or_none(range_value[1]), 2)}"
        elif range_value is not None:
            range_text = _readable_item(range_value)
        if m.get("applicable", True):
            lines.append(f"- Peer valuation method: {_fmt(_num_or_none(outputs.get('value_per_share')), 2)} per share" + (f" (range {range_text})" if range_text else "") + ".")
        else:
            peer_refused = True
            lines.append(f"- Peer valuation refused: {_readable_list(m.get('refusal_reasons'), limit=4)}.")
    if peer_refused:
        lines.append(
            "- Competitive insight is still available above (baskets, similarity verdicts and median operating metrics) even though a peer-multiple valuation was refused; refused multiples do not erase peer comparison."
        )
    sec_cycle = _first_dict(research.get("sector_and_cycle"), result.get("conditions_context"), _d(result.get("conditions_report")).get("sector_and_cycle"))
    if not sec_cycle and isinstance(result.get("conditions_context"), dict):
        sec_cycle = result.get("conditions_context")
    lines.append("- Sector and economic cycle context is detailed in the next section.")
    lines.append("")
    return baskets


def _render_sector_cycle_section(lines, research, result):
    # Sector and economic cycle
    lines.append("## Sector and economic cycle")
    sec_cycle = _first_dict(research.get("sector_and_cycle"), result.get("conditions_context"), _d(result.get("conditions_report")).get("sector_and_cycle"))
    lines.append(f"- {_sector_cycle_summary(sec_cycle)}")
    # Best-effort cycle fields beyond the shared helper's scalar summary.
    cycle_bits = []
    for key in ("cyclical_position", "cycle_position", "demand_trend", "pricing_trend", "capacity_trend", "outlook"):
        value = sec_cycle.get(key) if isinstance(sec_cycle, dict) else None
        if isinstance(value, str) and value.strip():
            cycle_bits.append(f"{key.replace('_', ' ')}: {_truncate(value, 180)}")
    if cycle_bits:
        lines.append("- Cycle context: " + "; ".join(cycle_bits) + ".")
    elif sec_cycle:
        lines.append("- No additional cyclical-position field recorded beyond the summary above.")
    else:
        lines.append("- Sector/cycle conditions unavailable in the result; no cycle position is asserted.")
    lines.append("")


def _render_macro_dependencies_section(lines, geo_payload, research):
    # Macro dependencies / geopolitical & regulatory exposure / material news
    lines.append("## Macro dependencies, geopolitical and regulatory exposure, and material news")
    lines.append(
        "- Macro dependencies are quantified in the recursive dependency analysis below (shared factors, scenario contributions and isolated sensitivities); the summary here covers jurisdiction/rule exposure and news quality so those inputs are not duplicated."
    )
    lines.append("### Geopolitical and regulatory exposure")
    geo_exposures = [row for row in _lst(geo_payload.get("exposures")) if isinstance(row, dict)]
    if geo_exposures:
        for row in geo_exposures[:8]:
            limitations_geo = _lst(row.get("limitations"))
            materiality_bits = []
            for mat_key in (
                "materiality_level",
                "materiality",
                "transmission_mechanism",
                "transmission",
                "transmission_channel",
                "affected_financial_variables",
                "direction",
                "duration",
                "lifecycle_stage",
                "reversibility",
                "monitoring_indicators",
                "effect",
                "impact",
            ):
                mat_value = row.get(mat_key) or (row.get("expected_duration") if mat_key == "duration" else None)
                if mat_value:
                    materiality_bits.append(f"{mat_key} {_truncate(_readable_item(mat_value), 140)}")
            rule_payload = _d(row.get("rule"))
            if rule_payload.get("name"):
                materiality_bits.append(
                    f"rule {_truncate(str(rule_payload.get('name')), 80)} ({rule_payload.get('effective_date') or rule_payload.get('date') or 'date n/a'}; status {rule_payload.get('status') or 'n/a'})"
                )
            lines.append(
                f"- **{row.get('jurisdiction') or 'jurisdiction'} — {row.get('risk_type') or 'risk'}** ({row.get('product_market_operation') or 'scope unstated'}): status {row.get('status') or 'identified'}"
                + (f"; {'; '.join(materiality_bits)}" if materiality_bits else "; materiality/duration/transmission not separately quantified in the row (qualitative exposure)")
                + f"; issuer evidence: {_evidence_text(row.get('issuer_link_evidence_ids') or row.get('evidence_ids'))}; external rule evidence: {_evidence_text(row.get('external_rule_evidence_ids'))}."
                + (f" Limitation: {_truncate(_readable_item(limitations_geo[0]) if limitations_geo else '', 180)}" if limitations_geo else "")
            )
        if len(geo_exposures) > 8:
            lines.append(f"- (+{len(geo_exposures) - 8} more geopolitical exposures in the result JSON.)")
    else:
        lines.append("- No sourced geopolitical/regulatory exposure recorded (a keyword mention alone is a lead, not an exposure; unknown jurisdiction share is refused, not zero).")
    geo_refusals = [row for row in _lst(geo_payload.get("refusals")) if isinstance(row, dict)]
    if geo_refusals:
        lines.append("- Geopolitical refusals: " + "; ".join(_truncate(_readable_item(r.get("detail") or r), 160) for r in geo_refusals[:3]) + ".")
    monitoring = [row for row in _lst(geo_payload.get("monitoring_list") or geo_payload.get("monitoring")) if isinstance(row, dict)]
    if monitoring:
        lines.append("- Monitoring triggers:")
        for row in monitoring[:4]:
            lines.append(
                f"  - {row.get('issue') or 'monitoring item'} ({row.get('affected_scope') or 'scope n/a'}; source {row.get('source') or 'n/a'}): next check — {_truncate(row.get('next_check_trigger') or '', 180)}"
            )
    narrative = _d(geo_payload.get("narrative_links"))
    legacy_geo = _d(research.get("geopolitical_and_regulatory_exposure"))
    risk_evidence_rows = [row for row in _lst(legacy_geo.get("risk_evidence") or narrative.get("risk_evidence")) if isinstance(row, dict)]
    if risk_evidence_rows:
        lines.append(
            "- Narrative risk-evidence leads (leads only; not converted exposures without a dated rule + issuer link): "
            + "; ".join(f"{r.get('evidence_id')}: {_truncate(r.get('text') or '', 120)}" for r in risk_evidence_rows[:3])
            + "."
        )
    if geo_payload.get("limitations"):
        lines.append("- Geopolitical limitations: " + _readable_list(geo_payload.get("limitations"), limit=2) + ".")


def _render_material_news_section(lines, research, result):
    lines.append("### Material company news")
    news_payload = _first_dict(result.get("news_evidence_assessment"), _d(research.get("news_and_material_developments")).get("evidence_assessment"), research.get("news_evidence_assessment"))
    news_events = [row for row in _lst(news_payload.get("events")) if isinstance(row, dict)]
    news_summary = _d(news_payload.get("summary"))
    if news_payload or news_events:
        if news_summary:
            lines.append("- News verdict counts: " + _dict_scalars_text(news_summary, limit=8) + " (headlines/discovery items are leads, not verified facts).")
        material_events = [row for row in news_events if row.get("relevance") == "material" and row.get("verdict") not in {"irrelevant", "stale"}]
        verified_events = [row for row in news_events if row.get("verdict") == "verified_event"]
        single_events = [row for row in news_events if row.get("verdict") in {"single_source", "discovery_only"}]
        lines.append(
            f"- Material events shown: {len(material_events) if material_events else 0} material (verified={len(verified_events)}, single-source/discovery={len(single_events)}); "
            "only material, issuer-matched events are listed below — single-source/discovery items remain leads."
        )
        shown_events = material_events[:6] if material_events else []
        for row in shown_events:
            what_when = _d(row.get("what_when"))
            lines.append(
                f"- **{_truncate(what_when.get('what') or row.get('headline') or row.get('title') or 'material event', 160)}** ({what_when.get('when') or 'date n/a'}; freshness {what_when.get('freshness') or 'n/a'}): "
                f"verdict {row.get('verdict')}, relevance {row.get('relevance')}, independent sources {row.get('independent_source_count', 'n/a')}, corroboration {_readable_item(row.get('corroboration'))}; evidence: {_evidence_text(row.get('evidence_ids'))}."
            )
        if not shown_events:
            lines.append("- No material verified/single-source news event recorded; discovery headlines, if any in the JSON, are treated as unverified leads and are not promoted to facts.")
        if news_payload.get("limitations"):
            lines.append("- News limitations: " + _readable_list(news_payload.get("limitations"), limit=2) + ".")
    else:
        lines.append("- News evidence assessment unavailable in the result; no material news event is asserted and headlines (if any) would be leads only.")
    ir_news_payload = _d(_equibles(result).get("ir_news"))
    if ir_news_payload or "ir_news" in _equibles(result):
        ir_items = _payload_rows(ir_news_payload, "items", "rows", "news", "articles")
        ir_summary = _payload_summary(ir_news_payload)
        lines.append("- Equibles IR news (issuer/press context only; may duplicate other evidence and is not independent corroboration):")
        if ir_summary:
            lines.append("  - Summary as supplied: " + _truncate(_dict_scalars_text(ir_summary, limit=6), 260) + ".")
        for row in ir_items[:4]:
            title = _first_present([row], "title", "headline", "name") or "IR item"
            date_value = _first_present([row], "date", "published_at", "published_date", "datetime")
            url = _first_present([row], "url", "link", "source_url")
            summary_text = _first_present([row], "summary", "excerpt", "description", "text")
            lines.append(
                f"  - {_line_text(title, 180)}"
                + (f" ({_line_text(date_value, 60)})" if date_value else "")
                + (f" {_safe_url(url)}" if url else "")
                + (f": {_line_text(summary_text, 200)}" if summary_text else "")
                + f"; evidence: {_evidence_text(_evidence_ids_from(row))}."
            )
        if len(ir_items) > 4:
            lines.append(f"  - (+{len(ir_items) - 4} more IR news item(s) supplied, not shown.)")
        if not ir_items:
            lines.append("  - IR items: none supplied (unknown, not evidence that no IR news exists).")
        _limitations_lines(lines, [ir_news_payload, ir_summary], label="IR news limitations", limit=2)


def _render_event_intelligence_section(lines, research, result, valuation):
    event_intel = _first_dict(result.get("event_intelligence"), research.get("event_intelligence_summary"))
    if event_intel:
        lines.append("### Canonical event intelligence")
        lines.append(
            f"- Canonical events: {event_intel.get('canonical_event_count', 0)}; verified primary: {(event_intel.get('verification_summary') or {}).get('verified_primary', 0)}; "
            f"research agenda questions: {(event_intel.get('agenda_summary') or {}).get('questions', 0)}; event AI calls: {event_intel.get('ai_calls', 0)}."
        )
        acquisition = event_intel.get("acquisition_summary") or {}
        if acquisition:
            lines.append(
                f"- Evidence condition: {((event_intel.get('production_integration') or {}).get('evidence_condition')) or 'unknown'}; "
                f"cached verified events: {event_intel.get('cached_verified_event_count', 0)}; material events: {event_intel.get('material_event_count', 0)}; "
                f"potential leads: {event_intel.get('potential_lead_count', 0)}; acquisition performed: {bool(acquisition.get('acquisition_performed'))}."
            )
        for row in (event_intel.get("events") or [])[:6]:
            materiality = row.get("materiality") or {}
            duration = row.get("duration") or {}
            applicability = row.get("geopolitical_applicability") or {}
            lines.append(
                f"- [{row.get('lifecycle_status')}] {row.get('event_kind') or row.get('event_category')} "
                f"({row.get('event_category')}): {_truncate(row.get('title') or '', 140)} — "
                f"verification={row.get('verified_status') or 'unknown'}; materiality={row.get('materiality_classification') or 'unclassified'}; "
                f"relevance={row.get('relevance_level') or 'unknown'}; applicability={applicability.get('status') or 'unresolved'}; "
                f"duration={('available' if duration.get('duration_available') else (duration.get('applicability') or 'unknown'))}"
                f" (independent sources {row.get('independent_source_count', 0)}; versions {row.get('version_count', 0)})."
            )
            if materiality.get("mechanism"):
                lines.append(f"  - Mechanism/scope: {_truncate(str(materiality.get('mechanism')), 180)}; scope: {materiality.get('exposure_scope') or 'unknown'}.")
            if row.get("evidence_gaps"):
                lines.append("  - Evidence gaps: " + _readable_list(row.get("evidence_gaps"), limit=4) + ".")
        for scenario in (event_intel.get("event_scenarios") or [])[:3]:
            activation = scenario.get("dependency_activation") or {}
            valuation = scenario.get("valuation") or {}
            if activation.get("activations"):
                lines.append(
                    f"- Event scenario '{scenario.get('scenario')}': {len(activation.get('activations') or [])} dependency channel(s) activated; "
                    f"missing bridges: {len(activation.get('missing_bridges') or [])}."
                )
            if valuation.get("status") == "completed":
                change = valuation.get("intrinsic_value_change") or {}
                lines.append(
                    f"  - Authoritative valuation recomputation: intrinsic value/share {valuation.get('original_intrinsic_value', {}).get('value_per_share')} -> "
                    f"{valuation.get('adjusted_intrinsic_value', {}).get('value_per_share')} ({change.get('value_per_share')} per share); "
                    "market-price change is not treated as intrinsic-value change."
                )
            elif valuation.get("status") == "refused":
                lines.append(f"  - Valuation scenario refused: {', '.join(valuation.get('reasons') or [])}.")
        exposures = event_intel.get("geopolitical_exposure_summary") or []
        if exposures and not event_intel.get("events"):
            lines.append("- Event applicability: " + "; ".join(f"{row.get('event_id')}: {row.get('applicability_status')}" for row in exposures[:3]) + ".")
        if event_intel.get("limitations"):
            lines.append("- Event limitations: " + _readable_list(event_intel.get("limitations"), limit=3) + ".")
    lines.append("")
    return valuation


def _render_dependencies_section(lines, coverage, dependencies, result):
    # Dependencies
    lines.append("## Economic dependency analysis — recursive dependency analysis")
    deps_payload = _d(dependencies)
    summary = _first_dict(result.get("dependency_summary"), _d(deps_payload.get("coverage")))
    coverage = _d(deps_payload.get("coverage"))

    # Each lifecycle stage is reported separately so silent attrition between stages is visible.
    def _lifecycle_count(*keys):
        for source in (summary, coverage):
            for key in keys:
                if source.get(key) is not None:
                    return source.get(key)
        return "n/a"

    lines.append("- Lifecycle counts (each stage separately):")
    lines.append(f"  - discovered: {_lifecycle_count('discovered_edges')}")
    lines.append(f"  - validated/accepted: {_lifecycle_count('validated_edges', 'accepted_edges')}")
    lines.append(f"  - quantified: {_lifecycle_count('quantitative_edges', 'quantified_dependencies', 'quantified_edges')}")
    lines.append(f"  - qualitative/unquantified: {_lifecycle_count('qualitative_edges')}")
    lines.append(f"  - compiled (compiled active): {_lifecycle_count('compiled_active_dependencies')} (quantitative compiled active: {_lifecycle_count('compiled_active_quantitative_dependencies')})")
    lines.append(f"  - scenario activated: {_lifecycle_count('scenario_activated_dependencies')} (quantitative scenario activated: {_lifecycle_count('scenario_activated_quantitative_dependencies')})")
    lines.append(f"  - affecting financial statements: {_lifecycle_count('dependencies_affecting_financial_statements', 'compiled_active_quantitative_affecting_financial_statements')}")
    lines.append(f"  - affecting valuation: {_lifecycle_count('dependencies_affecting_valuation', 'compiled_active_quantitative_affecting_valuation')}")
    lines.append(f"  - material inactive: {_lifecycle_count('material_inactive_dependencies', 'material_inactive_blocked_edges')}")
    blocked_by_reason = _first_present([summary, coverage], "edges_by_blocked_reason")
    if isinstance(blocked_by_reason, dict) and blocked_by_reason:
        lines.append(f"  - edges by blocked reason: {_dict_scalars_text(blocked_by_reason, limit=6)}")
    lines.append(f"  - planner rounds: {_lifecycle_count('research_rounds')}")
    inactive_counts = _dict_scalars_text(summary, keys=[k for k in summary if "inactive" in k.lower()], limit=4) if any("inactive" in k.lower() for k in summary) else ""
    if inactive_counts and inactive_counts != "none":
        lines.append(f"  - inactive counts as recorded: {inactive_counts}")
    lines.append(f"- Stopping reasons: {_readable_list(summary.get('stopping_reasons') or coverage.get('stopping_reasons'), limit=5)}")
    lines.append(
        f"- Shared-factor reuse: {_readable_list(coverage.get('factor_reuse_ids'), limit=8)} (shared registry factors: {deps_payload.get('registry_factor_count')}; unique shared keys: {len(_lst(deps_payload.get('shared_factor_keys')))}; "
        f"quantitative reuse: {_readable_list(coverage.get('quantitative_factor_reuse_ids'), limit=6)}); "
        f"compiled active quantitative affecting valuation: {_lifecycle_count('compiled_active_quantitative_affecting_valuation')}."
    )
    dep_rows = [row for row in _lst(deps_payload.get("dependencies")) if isinstance(row, dict)]
    for dep in dep_rows[:12]:
        lifecycle = _d(dep.get("lifecycle"))
        evidence_ids_dep = dep.get("evidence_ids") or dep.get("supporting_evidence_ids")
        lines.append(
            f"- **{dep.get('financial_line')}** ← {dep.get('cause_id')} via {dep.get('estimation_method')} ({'quantified' if dep.get('quantified') else 'unquantified/refused'}; direction {dep.get('direction')}/{dep.get('direction_status')}): {_truncate(dep.get('mechanism') or '', 220)} "
            f"[compiled active {lifecycle.get('compiled_active')}; activated {lifecycle.get('scenario_activated', dep.get('scenario_activated'))}; statements {lifecycle.get('affects_financial_statements')}; valuation {lifecycle.get('affects_valuation')}; "
            f"superseded by {lifecycle.get('superseded_by_edge_id')}; scenario contributions {_scenario_contributions_text(dep.get('scenario_contributions'))}; missing {_list_text(dep.get('missing_information'))}; evidence: {_evidence_text(evidence_ids_dep)}]"
        )
    # Inactive material dependencies: rows present but not compiled-active, or carrying explicit inactive/blocked reasons.
    inactive_rows = []
    for dep in dep_rows:
        lifecycle = _d(dep.get("lifecycle"))
        inactive_reasons = dep.get("inactive_reasons") or lifecycle.get("inactive_reasons") or dep.get("inactive_reason") or lifecycle.get("inactive_reason")
        blocked_reason = dep.get("blocked_reason") or lifecycle.get("blocked_reason") or dep.get("blocked")
        status_value = str(dep.get("status") or lifecycle.get("status") or "").lower()
        if inactive_reasons or blocked_reason or lifecycle.get("material_inactive") or lifecycle.get("compiled_active") is False or "inactive" in status_value or "refus" in status_value:
            inactive_rows.append((dep, inactive_reasons, blocked_reason))
    if inactive_rows:
        lines.append("- Inactive / blocked dependencies, including material inactive dependencies (reasons and next evidence as recorded; activation is never faked):")
        for dep, inactive_reasons, blocked_reason in inactive_rows[:8]:
            lifecycle = _d(dep.get("lifecycle"))
            reason_text = _readable_list(inactive_reasons, limit=3) if inactive_reasons else "none recorded"
            blocked_detail = dep.get("blocked_detail") or lifecycle.get("blocked_detail")
            next_evidence = dep.get("next_evidence") or lifecycle.get("next_evidence")
            blocked_text = _truncate(_readable_item(blocked_reason), 180) if blocked_reason and blocked_reason is not True else ("blocked (no reason recorded)" if blocked_reason else "none recorded")
            if blocked_detail:
                blocked_text += f" ({_truncate(_readable_item(blocked_detail), 160)})"
            material_bits = []
            if lifecycle.get("material_inactive"):
                material_bits.append("material inactive")
            elif dep.get("material") or lifecycle.get("material"):
                material_bits.append("material")
            material_payload = dep.get("materiality") or lifecycle.get("materiality") or dep.get("importance")
            if isinstance(material_payload, dict):
                material_bits.append(_dict_scalars_text(material_payload, limit=3))
            elif material_payload:
                material_bits.append(_truncate(_readable_item(material_payload), 120))
            lines.append(
                f"  - **{dep.get('financial_line')}** ← {dep.get('cause_id')}: inactive reasons: {reason_text}; blocked reason: {blocked_text}"
                + (f"; next evidence: {_truncate(_readable_item(next_evidence), 160)}" if next_evidence else "")
                + (f"; materiality: {'; '.join(b for b in material_bits if b and b != 'none')}" if material_bits else "")
                + f"; quantified={dep.get('quantified')}, compiled_active={lifecycle.get('compiled_active')}, activated={lifecycle.get('scenario_activated', dep.get('scenario_activated'))}; missing: {_list_text(dep.get('missing_information'))}."
            )
    else:
        lines.append("- Inactive material dependencies: none recorded with inactive/blocked reasons in the dependency rows (quantitative/qualitative counts above still apply).")
    graph_recon = _d(deps_payload.get("graph_reconciliation"))
    if graph_recon:
        recon = graph_recon
        if recon.get("duplicates_removed"):
            lines.append(
                "- Dependency reconciliation: "
                + "; ".join(
                    f"{item.get('classification')}: dropped {_readable_item(item.get('dropped_edge_id'))} → kept {_readable_item(item.get('kept_edge_id'))}"
                    for item in recon["duplicates_removed"][:10]
                    if isinstance(item, dict)
                )
            )
        if recon.get("overlap_resolutions"):
            lines.append(
                "- Overlapping economic effects: "
                + "; ".join(
                    f"{item.get('overlap_group')}: dropped {_readable_list(_lst(item.get('dropped_edge_ids')) or item.get('dropped_edge_id'), limit=3)} → kept {_readable_list(_lst(item.get('kept_edge_ids')) or item.get('kept_edge_id'), limit=3)} ({_truncate(_readable_item(item.get('reason')), 140)})"
                    for item in recon["overlap_resolutions"][:10]
                    if isinstance(item, dict)
                )
            )
    qualitative_deps = [row for row in _lst(deps_payload.get("qualitative_dependencies")) if isinstance(row, (dict, str))]
    if qualitative_deps:
        lines.append("- Unquantified/qualitative dependencies:")
        for row in qualitative_deps[:5]:
            if isinstance(row, dict):
                lines.append(
                    f"  - {row.get('financial_line') or row.get('effect') or 'dependency'} ← {row.get('cause_id') or row.get('cause') or 'cause n/a'} ({row.get('scenario_id') or 'scenario n/a'}): {_truncate(row.get('mechanism') or row.get('description') or _readable_item(row), 180)}"
                )
            else:
                lines.append(f"  - {_truncate(row, 180)}")
    isolated_valuations = result.get("isolated_factor_valuations") if isinstance(result.get("isolated_factor_valuations"), dict) else {}
    if isolated_valuations:
        lines.append("- Isolated single-factor dependency sensitivities (generic overlays held at zero; one factor at a time):")
        for factor_id, impact in list(isolated_valuations.items())[:10]:
            if not isinstance(impact, dict):
                continue
            iv = _d(impact.get("intrinsic_value_per_share"))
            ff = _d(impact.get("forecast_fcff"))
            edge_ids = ", ".join(str(c.get("edge_id")) for c in _lst(impact.get("dependency_edges"))[:3] if isinstance(c, dict)) or "none"
            lines.append(
                f"  - {factor_id}: {impact.get('status') or 'evaluated'}; edges {edge_ids}; "
                f"year-1 FCFF {_fmt(_num_or_none(ff.get('base_year1')), 2)} → {_fmt(_num_or_none(ff.get('shocked_year1')), 2)} (Δ {_fmt(_num_or_none(ff.get('delta_year1')), 2)}); "
                f"value/share {_fmt(_num_or_none(iv.get('base')), 2)} → {_fmt(_num_or_none(iv.get('shocked')), 2)} (Δ {_fmt(_num_or_none(iv.get('value_change')), 2)}); dependency_only={impact.get('dependency_only')}."
            )
    else:
        lines.append("- Isolated single-factor dependency sensitivities: none recorded.")
    combined_impacts = result.get("dependency_value_impacts") if isinstance(result.get("dependency_value_impacts"), dict) else {}
    if combined_impacts:
        lines.append("- Combined shared-scenario dependency valuation effects (labeled by actual transmission source):")
        for sid, impact in list(combined_impacts.items())[:10]:
            if not isinstance(impact, dict):
                continue
            lines.append(
                f"  - {sid}: {_fmt(_num_or_none(impact.get('value_delta_per_share')), 2)} per share ({_pct(impact.get('value_change_pct'))}), channels {_readable_list(impact.get('channels_modeled'), limit=5)}; "
                f"dependency_only={impact.get('dependency_only')}; generic_overlay_applied={impact.get('generic_overlay_applied')}; source {_readable_item(impact.get('dependency_schedule_source'))}"
            )
    else:
        lines.append("- Combined shared-scenario dependency valuation effects: none recorded separately from the scenario section below.")
    diagram = dependency_mermaid(result) if isinstance(result, dict) else None
    if diagram:
        lines.append("- Dependency diagram (renders in Mermaid-capable Markdown viewers; the tables and text above remain the record if rendering is unavailable):")
        lines.append("")
        lines.append("```mermaid")
        lines.append(diagram)
        lines.append("```")
        lines.append("")
    lines.append("")


def _render_cost_of_capital_section(lines, model, result):
    # Cost of capital reliability
    cc = model.get("cost_of_capital") or result.get("cost_of_capital") or {}
    vr = result.get("valuation_reliability") or model.get("valuation_reliability") or {}
    checks = vr.get("checks") or {}
    detail = cc.get("company_beta_detail") or {}
    lines.append("## Cost of capital and terminal reliability")
    lines.append(
        f"- Beta: selected {_fmt(cc.get('selected_beta'), 4)} (company input {_fmt(cc.get('company_beta'), 4)}; raw company beta {_fmt(detail.get('raw_beta'), 4)}; "
        f"source {detail.get('source')}; window {detail.get('window')}; observations {detail.get('observations')}; correlation {_fmt(detail.get('correlation'), 3)}; reliability {detail.get('reliability') or (cc.get('beta_reliability') or {}).get('status')})."
    )
    lines.append(
        f"- Beta selection: {_readable_item(detail.get('selection_basis') or cc.get('beta_selection_basis'))}; uncertainty range: {_readable_item(detail.get('uncertainty_range') or cc.get('beta_uncertainty_range'))}."
    )
    lines.append(
        f"- WACC {_pct((cc.get('wacc') or 0) * 100 if cc.get('wacc') is not None else None)}; COE {_pct((cc.get('cost_of_equity') or 0) * 100 if cc.get('cost_of_equity') is not None else None)}; country CRP {_pct((cc.get('country_risk_premium_weighted') or 0) * 100 if cc.get('country_risk_premium_weighted') is not None else None)} ({cc.get('country_exposure_basis')})."
    )
    lines.append(
        f"- Reliability: {vr.get('status')}; WACC-terminal growth spread {_pct((checks.get('wacc_minus_terminal_growth') or 0) * 100 if checks.get('wacc_minus_terminal_growth') is not None else None)}; "
        f"terminal share {_pct((checks.get('terminal_value_share') or 0) * 100 if checks.get('terminal_value_share') is not None else None)}; "
        f"WACC +1pp value change {_pct((checks.get('wacc_plus_1pp_relative_change') or 0) * 100 if checks.get('wacc_plus_1pp_relative_change') is not None else None)}; "
        f"g +0.5pp value change {_pct((checks.get('terminal_growth_0_5pp_relative_change') or 0) * 100 if checks.get('terminal_growth_0_5pp_relative_change') is not None else None)}; refusal reasons {_readable_list(vr.get('refusal_reasons'), limit=4)}."
    )
    lines.append("")
    return cc


def _render_forecast_assumptions_section(lines, accounting_bridge, economic, horizon, model, result, valuation):
    # Forecast assumptions
    lines.append("## Forecast assumptions")
    forecast_payload = _d(result.get("forecast"))
    assumption_rows = [row for row in _lst(forecast_payload.get("assumptions") or _d(valuation).get("assumptions")) if isinstance(row, dict)]
    _RATE_ASSUMPTION_METRICS = {
        "revenue_growth",
        "ebit_margin",
        "gross_margin",
        "operating_expense_growth",
        "cash_tax_rate",
        "dep_amort_pct_revenue",
        "capex_pct_revenue",
        "nwc_pct_incremental_revenue",
        "sbc_pct_revenue",
        "share_dilution_pct",
        "dividend_payout_ratio",
        "interest_expense_pct_debt",
        "terminal_growth",
        "terminal_roi",
        "terminal_margin",
    }
    _PROVENANCE_LABELS = {
        "historical_observation": "historical anchor/observation",
        "management_guidance": "management guidance",
        "independent_forecast": "AI independent forecast",
        "empirical_estimate": "empirical estimate",
        "derived_calculation": "derived calculation (driver/accounting/dependency link where noted)",
        "scenario_assumption": "scenario assumption",
    }
    if assumption_rows:
        for row in assumption_rows[:12]:
            metric = row.get("metric") or "metric"
            is_rate = metric in _RATE_ASSUMPTION_METRICS
            provenance = row.get("provenance") or "unstated"
            provenance_label = _PROVENANCE_LABELS.get(str(provenance), str(provenance))
            uncertainty = row.get("uncertainty") if isinstance(row.get("uncertainty"), dict) else {}
            range_bits = []
            valid_range = row.get("valid_range")
            if isinstance(valid_range, (list, tuple)) and len(valid_range) == 2:
                if is_rate:
                    range_bits.append(f"valid range {_frac_pct(valid_range[0])}-{_frac_pct(valid_range[1])}")
                else:
                    range_bits.append(f"valid range {_value_text(valid_range[0])}-{_value_text(valid_range[1])}")
            for key in ("basis", "low", "high", "range", "sources", "source"):
                if uncertainty.get(key) is not None:
                    range_bits.append(f"uncertainty {key}: {_truncate(_readable_item(uncertainty.get(key)), 120)}")
            driver_bits = []
            driver_forecast = _d(row.get("driver_forecast"))
            if driver_forecast:
                driver_bits.append(f"operating-driver basis {_readable_list(driver_forecast.get('pair_ids'), limit=3)}")
                if driver_forecast.get("sources"):
                    driver_bits.append(f"sources {_truncate(_readable_item(driver_forecast.get('sources')), 120)}")
            if accounting_bridge.get("applies_to_forecast") and metric in {"capex_pct_revenue", "dep_amort_pct_revenue"}:
                driver_bits.append("accounting bridge applied to the capex/D&A base (see Accounting quality)")
            source_text = row.get("source_note") or row.get("rationale") or ""
            lines.append(
                f"- **{metric}**: {_path_text(row.get('values') or ([] if row.get('value') is None else [row.get('value')]), rate=is_rate, limit=horizon)}"
                + (f" ({row.get('unit')})" if row.get("unit") and not is_rate else "")
                + f"; provenance: {provenance_label} ({provenance})"
                + (f"; confidence: {row.get('confidence')}" if row.get("confidence") else "")
                + (f"; {'; '.join(range_bits)}" if range_bits else "")
                + (f"; {' ; '.join(driver_bits)}" if driver_bits else "")
                + f"; evidence: {_evidence_text(row.get('evidence_ids'))}."
                + (f" Source/rationale: {_truncate(source_text, 160)}" if source_text else "")
                + (f" Mechanism: {_truncate(row.get('mechanism'), 160)}" if row.get("mechanism") else "")
            )
        if len(assumption_rows) > 12:
            lines.append(f"- (+{len(assumption_rows) - 12} more forecast assumptions in the result JSON.)")
    else:
        lines.append("- Base forecast assumptions unavailable in the result; no forecast path is asserted.")
    base_forecast = _first_dict(forecast_payload.get("base_forecast"), _d(valuation).get("base_forecast"))
    base_rows_forecast = [row for row in _lst(base_forecast.get("rows")) if isinstance(row, dict)]
    if base_rows_forecast:
        first_row, last_row = base_rows_forecast[0], base_rows_forecast[-1]
        lines.append(
            f"- Base forecast summary: year 1 revenue {_fmt(_num_or_none(first_row.get('adjusted_revenue', first_row.get('revenue'))), 1)}, EBIT {_fmt(_num_or_none(first_row.get('ebit')), 1)}, FCFF {_fmt(_num_or_none(first_row.get('fcff')), 1)}; "
            f"final year revenue {_fmt(_num_or_none(last_row.get('adjusted_revenue', last_row.get('revenue'))), 1)}, EBIT {_fmt(_num_or_none(last_row.get('ebit')), 1)}, FCFF {_fmt(_num_or_none(last_row.get('fcff')), 1)}."
        )
    history_anchors = _d(economic.get("history_anchors"))
    if history_anchors:
        lines.append(
            f"- Historical anchors for deviation checks: revenue CAGR {_frac_pct(history_anchors.get('revenue_cagr'))}, operating margin average {_frac_pct(history_anchors.get('operating_margin_avg'))}, "
            f"capex/revenue median {_frac_pct(history_anchors.get('capex_pct_revenue_median'))}."
        )
    material_departures = [row for row in _lst(economic.get("material_departures")) if isinstance(row, dict)]
    if material_departures:
        lines.append("- Explicit deviations from history/peer anchors (material departures require a recorded mechanism or were reset to the anchor):")
        for row in material_departures[:6]:
            lines.append(
                f"  - {row.get('metric')}: reasons {_readable_list(row.get('material_reasons'), limit=4)}; mechanism present={row.get('mechanism_present')}; "
                f"path {_path_text(row.get('values'), rate=row.get('metric') in _RATE_ASSUMPTION_METRICS)}; evidence: {_evidence_text(row.get('evidence_ids'))}."
            )
    else:
        lines.append("- Material departures from historical anchors: none recorded in economic validation.")
    revisions = [row for row in _lst(economic.get("revisions")) if isinstance(row, dict)]
    if revisions:
        lines.append("- Economic-validation revisions applied to assumptions:")
        for row in revisions[:6]:
            revised_values = row.get("revised_values") or row.get("values")
            lines.append(
                f"  - {row.get('metric')}: action {row.get('action') or 'revised'}"
                + (f"; revised path {_path_text(revised_values, rate=row.get('metric') in _RATE_ASSUMPTION_METRICS)}" if revised_values else "")
                + (f"; rationale: {_truncate(row.get('rationale') or row.get('reason') or '', 160)}" if (row.get("rationale") or row.get("reason")) else "")
                + "."
            )
    assumptions_fixture = _d(forecast_payload.get("assumptions_fixture"))
    lines.append(
        f"- Terminal assumptions: terminal growth {_frac_pct(assumptions_fixture.get('terminal_growth'))}, "
        f"terminal ROIC {_frac_pct(assumptions_fixture.get('terminal_roi'))}, "
        f"terminal margin {_frac_pct(assumptions_fixture.get('terminal_margin'))}; terminal value share {_frac_pct(_d(model.get('terminal_value_dependence')).get('terminal_value_share'))}."
    )
    lines.append("")
    return assumption_rows, assumptions_fixture, history_anchors


def _is_rate_assumption(metric) -> bool:
    name = str(metric or "")
    return name.endswith(("_pct_revenue", "_growth", "_margin", "_rate", "_pct")) or name in {
        "revenue_growth",
        "ebit_margin",
        "operating_margin",
        "gross_margin",
        "cash_tax_rate",
        "share_dilution_pct",
        "terminal_growth",
        "terminal_roi",
        "terminal_margin",
    }


def _render_market_counterthesis_section(lines, result):
    """Report company-specific scenario assumptions and market break-even plausibility."""
    lines.append("### Company-specific scenarios and market counter-thesis")
    counter = _d(result.get("market_counterthesis"))
    bundle = _d(result.get("company_scenarios"))
    scenarios_payload = _d(bundle.get("scenarios"))
    if scenarios_payload:
        for sid, scenario in scenarios_payload.items():
            if not isinstance(scenario, dict):
                continue
            lines.append(
                f"- **{scenario.get('label') or sid}** [`{sid}`]: {_truncate(scenario.get('description') or '', 260)} "
                f"Evidence basis: {_truncate(scenario.get('evidence_basis') or 'explicit stress assumptions', 240)}."
            )
            for metric, spec in _d(scenario.get("assumption_overrides")).items():
                values = spec.get("values") if isinstance(spec, dict) else spec
                lines.append(
                    f"  - {metric}: {_path_text(values, rate=_is_rate_assumption(metric), limit=10)}"
                    + (f"; basis {_truncate(spec.get('basis'), 180)}" if isinstance(spec, dict) and spec.get("basis") else "")
                )
            terminal = _d(scenario.get("terminal_assumption_overrides"))
            if terminal:
                lines.append(
                    "  - Terminal assumptions: "
                    + "; ".join(f"{key} {_frac_pct(value)}" for key, value in terminal.items() if value is not None)
                    + "."
                )
            if scenario.get("supporting_evidence_ids"):
                lines.append(f"  - Supporting evidence: {_evidence_text(scenario.get('supporting_evidence_ids'))}.")
            if scenario.get("opposing_evidence_ids"):
                lines.append(f"  - Opposing evidence: {_evidence_text(scenario.get('opposing_evidence_ids'))}.")
            if scenario.get("stress_assumptions"):
                lines.append("  - Stress assumptions: " + _readable_list(scenario.get("stress_assumptions"), limit=6) + ".")
            if scenario.get("observable_indicators"):
                lines.append("  - Observable indicators: " + _readable_list(scenario.get("observable_indicators"), limit=6) + ".")
    else:
        lines.append("- Company-specific adverse/favorable scenarios unavailable; the shared macro scenarios above are not company-level bear/bull cases.")
    if counter.get("conclusion"):
        lines.append(
            f"- Market counter-thesis conclusion: **{counter.get('conclusion')}**. "
            + (f"Evidence for: {_evidence_text(counter.get('evidence_for'))}; " if counter.get("evidence_for") else "")
            + (f"evidence against: {_evidence_text(counter.get('evidence_against'))}." if counter.get("evidence_against") else "")
        )
        for key, row in sorted(_d(counter.get("break_even_assessment")).items()):
            if not isinstance(row, dict):
                continue
            erange = _d(row.get("evidence_range"))
            lines.append(
                f"  - {key}: status {row.get('status') or 'unassessed'}; solved={row.get('solved')}; implied parameter {_value_text(row.get('implied_parameter'))}; "
                f"implied path first value {_value_text(row.get('implied_first_year_growth') if row.get('implied_first_year_growth') is not None else row.get('implied_first_year_margin'))}; "
                f"evidence range {_value_text(erange.get('low'))}-{_value_text(erange.get('high'))} ({_truncate(erange.get('basis') or '', 160)})."
            )
        if counter.get("unresolved_questions"):
            lines.append("- Counter-thesis evidence still needed: " + _readable_list(counter.get("unresolved_questions"), limit=5) + ".")
    lines.append("")


def _render_scenario_sensitivity_section(lines, model, result, valuation, valuation_withheld):
    # Scenarios and sensitivity (dependency/overlay reconciliation in the audit lines)
    lines.append("## Scenario and sensitivity analysis")
    if valuation_withheld:
        lines.append("- Diagnostic-only scenario values: authoritative scenario valuation comparisons are withheld; values below are not publishable.")
    scenario_rows = _d(model.get("scenarios") or _d(valuation).get("scenarios") or (_diagnostic_value(result, "scenarios") if valuation_withheld else None))
    scenario_audit = _d(valuation.get("scenario_audit") or _d(model.get("scenario_audit")))
    if scenario_rows:
        for sid, row in scenario_rows.items():
            if not isinstance(row, dict):
                continue
            fin = _d(row.get("financial_estimates"))
            first = _d(fin.get("year_1") or fin.get("year1"))
            last = _d(fin.get("year_5") or fin.get("year5") or fin.get("final") or fin.get("final_year"))
            # Engine shape nests estimates as revenue: {year1, year5}; accept both shapes.
            revenue_est = _d(fin.get("revenue"))
            ebit_est = _d(fin.get("ebit"))
            if revenue_est:
                first = {**first, "revenue": revenue_est.get("year1", first.get("revenue")), "ebit": ebit_est.get("year1", first.get("ebit"))}
                last = {**last, "revenue": revenue_est.get("year5", last.get("revenue")), "ebit": ebit_est.get("year5", last.get("ebit"))}
            lines.append(
                f"- **{row.get('scenario_label') or sid}** [`{sid}`] — factor direction: {row.get('factor_direction') or 'generic/base'}; company outcome: **{row.get('company_outcome_class') or 'not_classified'}**; "
                f"value {_fmt(_num_or_none(row.get('value_per_share')), 2)} ({_pct(row.get('upside_downside_pct'))} vs market; Δ {_fmt(_num_or_none(row.get('value_change_vs_base_per_share')), 2)} vs base); type={row.get('scenario_type')}; "
                f"company-level bear/bull: {row.get('is_comprehensive_company_level_bear_bull')}; channels modeled {_readable_list(row.get('channels_modeled'), limit=5)}; omitted {_readable_list(row.get('channels_omitted'), limit=5)}; "
                f"year1 revenue/EBIT {_fmt(_num_or_none(first.get('revenue')), 1)}/{_fmt(_num_or_none(first.get('ebit')), 1)}; final revenue/EBIT {_fmt(_num_or_none(last.get('revenue')), 1)}/{_fmt(_num_or_none(last.get('ebit')), 1)}."
            )
            if row.get("is_company_specific"):
                evidence_bag = _d(row.get("scenario_evidence"))
                if evidence_bag:
                    lines.append(
                        f"  - Company-specific scenario evidence: supporting {_evidence_text(evidence_bag.get('supporting_evidence_ids'))}; "
                        f"opposing {_evidence_text(evidence_bag.get('opposing_evidence_ids'))}; evidence basis {_truncate(evidence_bag.get('evidence_basis') or 'explicit stress assumptions', 200)}."
                    )
                for change in [item for item in _lst(row.get("assumption_changes")) if isinstance(item, dict)][:8]:
                    metric = change.get("metric") or "metric"
                    lines.append(
                        f"  - Company-specific assumption change {metric}: {_path_text(change.get('base_values'), rate=_is_rate_assumption(metric), limit=10)} -> "
                        f"{_path_text(change.get('new_values'), rate=_is_rate_assumption(metric), limit=10)}; basis {_truncate(change.get('basis') or 'explicit stress', 160)}."
                    )
                terminal = _d(row.get("terminal_assumptions"))
                if terminal:
                    lines.append(
                        "  - Company-specific terminal assumptions: "
                        + "; ".join(f"{key} {_frac_pct(value) if key != 'wacc' else _pct(value * 100 if value is not None else None)}" for key, value in terminal.items() if value is not None)
                        + "."
                    )
            audit = _d(scenario_audit.get(sid))
            if audit:
                schedule_audit = _d(audit.get("dependency_schedule"))
                recon_audit = _d(audit.get("reconciliation"))
                audit_bits = []
                if schedule_audit.get("source"):
                    audit_bits.append(f"dependency schedule source {schedule_audit.get('source')}")
                audit_bits.append(f"generic overlay applied={audit.get('generic_overlay_applied')}")
                if recon_audit.get("method"):
                    audit_bits.append(f"reconciliation method {recon_audit.get('method')}")
                if recon_audit.get("reconciled_value_per_share") is not None:
                    audit_bits.append(f"reconciled value {_fmt(_num_or_none(recon_audit.get('reconciled_value_per_share')), 2)}")
                if recon_audit.get("double_count_eliminated_per_share") is not None:
                    audit_bits.append(f"double-count eliminated {_fmt(_num_or_none(recon_audit.get('double_count_eliminated_per_share')), 2)}/share")
                if recon_audit.get("overlay_channels_retained"):
                    audit_bits.append(f"overlay channels retained {_readable_list(recon_audit.get('overlay_channels_retained'), limit=4)}")
                lines.append(f"  - Scenario audit [{sid}]: {'; '.join(audit_bits)}.")
    else:
        lines.append(
            "- Scenario forecasts unavailable in the result; scenario and sensitivity analysis therefore rests on the isolated/combined dependency sensitivities above and the valuation sensitivities below."
        )
    lines.append(
        "- Scenario interpretation: shared macro scenarios are factor-direction scenarios with consistent factor realizations across companies; their company-level economic outcome depends on company exposures and may invert relative to the macro label (for example, an airline can benefit from lower oil prices in a global contraction). "
        "They are not mechanically reordered and are distinct from isolated single-factor sensitivities in the dependency section."
    )
    lines.append("")


def _render_independent_valuation_section(lines, model, result, valuation, valuation_withheld):
    # Independent valuation
    valuation_withheld = _publication_withheld(result)
    if valuation_withheld:
        lines.append("## Diagnostic valuation calculations — not publishable as authoritative")
        lines.append(
            f"- Authoritative point estimate withheld: {_readable_list(result.get('point_estimate_refusal_reasons'), limit=5)}. "
            "The calculations, ranges and scenarios below are diagnostic only; they must not be presented as authoritative intrinsic value, upside/downside or investment attractiveness."
        )
    else:
        lines.append("## Independent valuation ranges and methods")
    vr = _d(model.get("valuation_range") or _d(valuation).get("valuation_range") or (_diagnostic_value(result, "valuation_range") if valuation_withheld else None))
    if valuation_withheld:
        lines.append("- Diagnostic scenario/method range (not publishable as authoritative):")
    lines.append(
        f"- Scenario/method range: low {_fmt(_num_or_none(vr.get('low')), 2)}, base {_fmt(_num_or_none(vr.get('base')), 2)}, high {_fmt(_num_or_none(vr.get('high')), 2)}; basis: {_truncate(_readable_item(vr.get('basis')), 220)}."
    )
    sens = _d(vr.get("sensitivity_range"))
    if sens.get("low") is not None:
        lines.append(
            f"- Determination sensitivity range: {_fmt(_num_or_none(sens.get('low')), 2)}-{_fmt(_num_or_none(sens.get('high')), 2)} ({sens.get('count')} one-at-a-time perturbations; deterministic, not a statistical confidence interval)."
        )
    plaus = _d(vr.get("plausible_range"))
    if plaus.get("low") is not None:
        recon_text = plaus.get("reconciliation")
        recon_rendered = _dict_scalars_text(recon_text, limit=5) if isinstance(recon_text, dict) else _truncate(_readable_item(recon_text), 260)
        lines.append(
            f"- Combined plausible range (scenarios + methods + claim bounds + sensitivities): {_fmt(_num_or_none(plaus.get('low')), 2)}-{_fmt(_num_or_none(plaus.get('high')), 2)}. Reconciliation: {recon_rendered}"
        )
    if vr.get("claim_bound_low") is not None or vr.get("claim_bound_high") is not None:
        lines.append(f"- Claim-bound endpoints (included in combined range): {_fmt(_num_or_none(vr.get('claim_bound_low')), 2)} to {_fmt(_num_or_none(vr.get('claim_bound_high')), 2)}.")
    method_rows = [row for row in _lst(_d(valuation).get("methods") or model.get("methods")) if isinstance(row, dict)]
    for m in method_rows:
        outputs = _d(m.get("outputs"))
        lines.append(
            f"- {m.get('template_id')} (applicable={m.get('applicable', True)}): value {_fmt(_num_or_none(outputs.get('value_per_share')), 2)}; warnings {_readable_list(m.get('warnings'), limit=4)}; refusal {_readable_list(m.get('refusal_reasons'), limit=4)}"
        )
    if not method_rows:
        lines.append("- Valuation methods: none recorded; the base value above (where published) is the only internal estimate in this result.")
    lines.append("")
    return valuation_withheld


def _render_reverse_valuation_section(lines, assumption_rows, assumptions_fixture, baskets, cc, external, frozen, history_anchors, horizon, model, result, valuation):
    # Reverse DCF and market-implied expectations (formatted; never fitted to the market)
    lines.append("## Market-implied expectations and reverse valuation (reverse DCF)")
    lines.append(
        f"- Internal valuation was frozen before external retrieval (frozen_before_external as recorded: {external.get('retrieved_after_internal_freeze')}; freeze at {_d(result.get('freeze_order')).get('internal_frozen_at')}; fingerprint `{frozen.get('fingerprint')}`); "
        "reverse DCF uses the observed market price only as a target after that freeze and never feeds back into internal assumptions."
    )
    reverse_payload = _first_dict(_d(valuation).get("reverse_dcf"), model.get("reverse_dcf"), _d(valuation).get("market_implied"))
    # Base/history/peer comparators from the same JSON (no new numbers invented).
    base_paths = {}
    for row in assumption_rows:
        if row.get("metric") in {"revenue_growth", "ebit_margin"} and _lst(row.get("values")):
            base_paths[row["metric"]] = _lst(row.get("values"))
    peer_median_bits = []
    core_basket = _d(_d(baskets.get("core")).get("median")) if isinstance(baskets, dict) else {}
    if core_basket:
        peer_median_bits.append(f"core-basket median revenue CAGR {_frac_pct(core_basket.get('revenue_cagr'))}, operating margin {_frac_pct(core_basket.get('operating_margin'))}")
    history_bits = []
    if history_anchors.get("revenue_cagr") is not None:
        history_bits.append(f"historical revenue CAGR {_frac_pct(history_anchors.get('revenue_cagr'))}")
    if history_anchors.get("operating_margin_avg") is not None:
        history_bits.append(f"historical operating margin average {_frac_pct(history_anchors.get('operating_margin_avg'))}")
    comparator_text = ""
    if history_bits or peer_median_bits:
        comparator_text = " Comparators from the same result: " + "; ".join(history_bits + peer_median_bits) + "."
    if isinstance(reverse_payload, dict) and reverse_payload and all(isinstance(v, dict) for v in reverse_payload.values()):
        for unknown_key, row in sorted(reverse_payload.items()):
            if not isinstance(row, dict):
                continue
            label = {"growth_shift": "implied revenue-growth shift", "margin_shift": "implied EBIT-margin shift", "terminal_growth": "implied terminal growth", "wacc": "implied WACC"}.get(
                unknown_key, f"implied {unknown_key}"
            )
            if row.get("error"):
                lines.append(f"- **{label}**: not solved — {_truncate(row.get('error'), 180)}")
                continue
            implied_value = row.get("implied_parameter", row.get("implied"))
            implied_path = _lst(row.get("implied_path"))
            if implied_value is not None:
                if unknown_key in {"growth_shift", "margin_shift"}:
                    implied_text = f"{_frac_pct(implied_value)} shift" if abs(_num_or_none(implied_value) or 0) <= 1.5 else _value_text(implied_value)
                elif unknown_key in {"terminal_growth", "wacc"}:
                    implied_text = _frac_pct(implied_value)
                else:
                    implied_text = _value_text(implied_value)
                path_text = f"; implied path {_path_text(implied_path, rate=True, limit=horizon)}" if implied_path else ""
                base_metric = "revenue_growth" if unknown_key == "growth_shift" else "ebit_margin" if unknown_key == "margin_shift" else None
                base_text = f"; base path {_path_text(base_paths.get(base_metric), rate=True, limit=horizon)}" if base_metric and base_paths.get(base_metric) else ""
                if unknown_key == "wacc":
                    base_text = f"; internal WACC {_frac_pct(cc.get('wacc'))}"
                elif unknown_key == "terminal_growth":
                    base_text = f"; internal terminal growth {_frac_pct(assumptions_fixture.get('terminal_growth'))}"
                lines.append(
                    f"- **{label}**: {implied_text} (target {_fmt(_num_or_none(row.get('target_value_per_share')), 2)} per share; solved={row.get('solved')}, solutions={_readable_list(row.get('solutions'), limit=3)}){path_text}{base_text}.{comparator_text}"
                )
            elif row.get("solutions"):
                lines.append(f"- **{label}**: solutions {_readable_list(row.get('solutions'), limit=3)} (target {_fmt(_num_or_none(row.get('target_value_per_share')), 2)}).{comparator_text}")
            else:
                lines.append(f"- **{label}**: no solution recorded (solved={row.get('solved')}, no_solution={row.get('no_solution')}); bounds {_readable_list(row.get('bounds'), limit=2)}.")
    else:
        implied_obj = _first_dict(_d(valuation).get("market_implied_expectations"), _d(valuation).get("market_implied"), model.get("market_implied"))
        expectations = [row for row in _lst(implied_obj.get("expectations")) if isinstance(row, dict)]
        if expectations:
            for row in expectations[:6]:
                lines.append(
                    f"- **{row.get('expectation')}**: implied {_value_text(row.get('implied'))} (solved={row.get('solved')}; feasibility: {_readable_item(row.get('feasible'))}).{comparator_text}"
                )
            if implied_obj.get("unsolved"):
                lines.append(f"- Unsolved market-implied expectations: {_readable_list(implied_obj.get('unsolved'), limit=5)}.")
        elif reverse_payload:
            lines.append(f"- Reverse DCF summary: {_truncate(_readable_item(reverse_payload), 300)}.{comparator_text}")
        else:
            lines.append("- Reverse DCF / market-implied expectations unavailable in the result; no implied growth, margin or WACC is asserted.")
    sensitivities_payload = model.get("sensitivities") or _d(valuation).get("sensitivity") or _d(valuation).get("sensitivities")
    if isinstance(sensitivities_payload, dict) and sensitivities_payload:
        lines.append(f"- Sensitivity tables recorded: {_readable_list(list(sensitivities_payload.keys()), limit=6)} (WACC x terminal growth and growth x margin grids in the result JSON).")
    lines.append("")


def _growth_text(value) -> str:
    number = _num_or_none(value)
    if number is None:
        return "n/a"
    return _frac_pct(number) if abs(number) <= 1.5 else _pct(number)


def _render_equibles_forward_lines(lines, external, result, valuation_withheld):
    comparison = _d(external.get("comparison")) if isinstance(external, dict) else {}
    forward = _d(comparison.get("forward_consensus_comparison")) or _d(external.get("forward_consensus_comparison")) if isinstance(external, dict) else {}
    raw_external = _d(external.get("raw")) if isinstance(external, dict) else {}
    estimates = _d(raw_external.get("equibles_estimates"))
    if forward:
        meta_sources = [forward, _d(forward.get("consensus_metadata")), _d(forward.get("metadata"))]
        captured = _first_present(meta_sources, "captured_at", "captured_date", "consensus_captured_at", "consensus_as_of", "captured", "as_of")
        age_value = _first_present(meta_sources, "age_days", "consensus_age_days", "age", "stale_age_days")
        if isinstance(age_value, dict):
            age_value = _first_present([age_value], "days", "age_days", "value")
        revision_note = _first_present(meta_sources, "revision_note", "revision", "consensus_revision_note")
        top_analyst_count = _first_present(meta_sources, "analyst_count", "number_of_analysts")
        top_currency = _first_present(meta_sources, "valuation_currency", "currency", "unit") or _d(result.get("profile")).get("valuation_currency")
        if valuation_withheld:
            lines.append(
                "- Forward revenue/EPS consensus comparison withheld: the internal valuation is diagnostic only, "
                "so no independent-versus-consensus comparison is shown; any external context below is post-freeze context only, not an internal comparison."
            )
        else:
            revenue_rows = _payload_rows(forward, "comparisons", "revenue_comparisons")
            eps_raw = forward.get("eps_comparisons")
            eps_rows = _payload_rows(eps_raw, "rows", "comparisons") if isinstance(eps_raw, (dict, list)) else []
            if not eps_rows and isinstance(eps_raw, (list, tuple)):
                eps_rows = [row for row in eps_raw if isinstance(row, dict)]
            lines.append("- Forward consensus comparison (post-freeze cross-check only; the internal forecast was frozen before external retrieval):")
            meta_bits = []
            if captured is not None:
                meta_bits.append(f"captured/as of {_line_text(captured, 80)}")
            if age_value is not None:
                meta_bits.append(f"age {_line_text(age_value, 60)}")
            if revision_note:
                meta_bits.append(f"revision {_line_text(revision_note, 160)}")
            if top_analyst_count is not None:
                meta_bits.append(f"analyst count {_count_text(top_analyst_count)}")
            if top_currency:
                meta_bits.append(f"currency/unit {_line_text(top_currency, 80)}")
            if meta_bits:
                lines.append("  - Consensus metadata: " + "; ".join(meta_bits) + ".")
            withheld_rows = 0
            for row in revenue_rows[:5]:
                period = _first_present([row], "period_end", "period") or "period unknown"
                if _is_withheld_row(row):
                    withheld_rows += 1
                    reason = _first_present([row], "withheld_reason", "reason", "basis_withheld", "basis", "currency") or "basis/currency not comparable as supplied"
                    lines.append(f"  - Revenue {_line_text(period, 80)}: comparison withheld — {_line_text(reason, 180)}.")
                    continue
                independent = _first_present(
                    [row], "independent_forecast_revenue_growth", "independent_revenue_growth", "internal_revenue_growth", "forecast_revenue_growth"
                )
                consensus = _first_present(
                    [row], "equibles_consensus_revenue_growth", "consensus_revenue_growth", "consensus_growth", "equibles_consensus_growth"
                )
                difference = _first_present([row], "difference", "growth_difference")
                if difference is None and _num_or_none(independent) is not None and _num_or_none(consensus) is not None:
                    difference = _num_or_none(independent) - _num_or_none(consensus)
                low = _first_present([row], "consensus_low", "low", "range_low")
                high = _first_present([row], "consensus_high", "high", "range_high")
                avg_amount = _first_present([row], "consensus_revenue_average", "consensus_average", "average")
                analyst_count = _first_present([row], "analyst_count", "number_of_analysts") or top_analyst_count
                row_captured = _first_present([row], "captured_at", "captured_date", "as_of") or captured
                row_revision = _first_present([row], "revision_note", "revision") or revision_note
                basis = _first_present([row], "basis", "currency") or top_currency
                lines.append(
                    f"  - Revenue {_line_text(period, 80)}: independent {_growth_text(independent)} vs consensus {_growth_text(consensus)} "
                    f"(difference {_growth_text(difference)}); consensus range {_num_text(low)}-{_num_text(high)}"
                    + (f"; consensus average {_num_text(avg_amount)}" if avg_amount is not None else "")
                    + f"; analysts {_count_text(analyst_count) if analyst_count is not None else 'unknown'}; captured {_line_text(row_captured, 80) if row_captured else 'unknown'}"
                    + (f"; revision {_line_text(row_revision, 140)}" if row_revision else "")
                    + (f"; basis/currency {_line_text(basis, 100)}" if basis else "")
                    + "."
                )
            if len(revenue_rows) > 5:
                lines.append(f"  - (+{len(revenue_rows) - 5} more revenue comparison row(s) supplied, not shown.)")
            for row in eps_rows[:5]:
                period = _first_present([row], "period_end", "period") or "period unknown"
                if _is_withheld_row(row):
                    withheld_rows += 1
                    reason = _first_present([row], "withheld_reason", "reason", "basis_withheld", "basis", "currency") or "basis/currency not comparable as supplied"
                    lines.append(f"  - EPS {_line_text(period, 80)}: comparison withheld — {_line_text(reason, 180)}.")
                    continue
                independent_eps = _first_present(
                    [row], "independent_forecast_eps", "independent_eps", "internal_forecast_eps", "forecast_eps", "independent_forecast", "internal_eps"
                )
                consensus_eps = _first_present(
                    [row],
                    "consensus_eps_average",
                    "consensus_eps",
                    "equibles_consensus_eps",
                    "consensus_average",
                    "average",
                    "consensus",
                )
                difference = row.get("difference")
                if difference is None and _num_or_none(independent_eps) is not None and _num_or_none(consensus_eps) is not None:
                    difference = _num_or_none(independent_eps) - _num_or_none(consensus_eps)
                low = _first_present([row], "consensus_low", "low", "range_low")
                high = _first_present([row], "consensus_high", "high", "range_high")
                analyst_count = _first_present([row], "analyst_count", "number_of_analysts") or top_analyst_count
                row_captured = _first_present([row], "captured_at", "captured_date", "as_of") or captured
                row_age = _first_present([row], "age_days", "age") or age_value
                row_revision = _first_present([row], "revision_note", "revision") or revision_note
                basis = _first_present([row], "basis", "currency", "unit") or top_currency
                lines.append(
                    f"  - EPS {_line_text(period, 80)}: independent {_num_text(independent_eps)} vs consensus {_num_text(consensus_eps)} "
                    f"(difference {_num_text(difference)}); consensus range {_num_text(low)}-{_num_text(high)}; "
                    f"analysts {_count_text(analyst_count) if analyst_count is not None else 'unknown'}; "
                    f"captured {_line_text(row_captured, 80) if row_captured else 'unknown'}"
                    + (f"; age {_line_text(row_age, 60)}" if row_age is not None else "")
                    + (f"; revision {_line_text(row_revision, 140)}" if row_revision else "")
                    + (f"; basis/currency {_line_text(basis, 100)}" if basis else "")
                    + "."
                )
            if len(eps_rows) > 5:
                lines.append(f"  - (+{len(eps_rows) - 5} more EPS comparison row(s) supplied, not shown.)")
            if not revenue_rows and not eps_rows:
                lines.append("  - Forward comparisons: unavailable/no comparable rows supplied (unknown, not a zero difference).")
            if withheld_rows:
                lines.append(f"  - Withheld comparisons: {withheld_rows} row(s) above were withheld for basis/currency comparability as supplied.")
            _limitations_lines(lines, [forward], label="Forward consensus limitations", limit=3)
    else:
        lines.append("- Forward revenue/EPS consensus comparison: unavailable in the result (unknown, not a zero difference).")
    if estimates:
        estimates_bits = _dict_scalars_text(
            estimates, keys=["stale", "row_count", "consensus_row_count", "as_of", "provider", "available"], limit=6
        )
        if estimates_bits and estimates_bits != "none":
            lines.append(f"- Equibles estimates (post-freeze context only): {estimates_bits}.")
        _limitations_lines(lines, [estimates], label="Equibles estimates limitations", limit=2)


def _render_equibles_multiples_lines(lines, external, valuation_withheld):
    raw_external = _d(external.get("raw")) if isinstance(external, dict) else {}
    payload = raw_external.get("equibles_valuation_multiples")
    if payload is None and isinstance(external, dict):
        payload = external.get("equibles_valuation_multiples") or _d(external.get("comparison")).get("equibles_valuation_multiples")
    if payload is None or payload == {} or payload == []:
        lines.append("- Equibles valuation multiples context: unavailable in the result.")
        return
    payload_dict = _d(payload)
    rows = _payload_rows(payload, "rows", "multiples", "valuations", "items")
    if not rows and isinstance(payload_dict.get("multiples"), dict):
        rows = [{"metric": key, "value": value} for key, value in payload_dict["multiples"].items()]
    if not rows and payload_dict:
        envelope = {"available", "as_of", "date", "captured_at", "ev_definition", "enterprise_value_definition", "industry_context", "industry", "claim_unknowns", "unknown_claims", "limitations", "summary", "rows", "multiples", "status", "provider"}
        rows = [
            {"metric": key, "value": value}
            for key, value in payload_dict.items()
            if key not in envelope and _num_or_none(value) is not None
        ]
    top_as_of = _first_present([payload_dict], "as_of", "date", "captured_at", "captured_date")
    top_ev = _first_present([payload_dict], "ev_definition", "enterprise_value_definition", "evdefinition")
    top_industry = _first_present([payload_dict], "industry_context", "industry", "peer_context")
    top_unknowns = _first_present([payload_dict], "claim_unknowns", "unknown_claims", "claims_unknown")
    context_note = (
        "external context only; no internal comparison is shown because the internal valuation is withheld"
        if valuation_withheld
        else "post-freeze cross-check only; it does not change the internal valuation"
    )
    if rows:
        lines.append(f"- Equibles valuation multiples ({context_note}):")
        for row in rows[:8]:
            metric = _first_present([row], "metric", "name", "multiple", "label") or "multiple"
            value = _first_present([row], "value", "multiple_value", "ratio")
            date_value = _first_present([row], "as_of", "date", "period_end", "captured_at") or top_as_of
            ev_definition = _first_present([row], "ev_definition", "enterprise_value_definition") or top_ev
            industry = _first_present([row], "industry_context", "industry", "peer_context") or top_industry
            unknowns = _first_present([row], "claim_unknowns", "unknown_claims", "claims_unknown")
            if unknowns is None:
                unknowns = top_unknowns
            unknown_text = _readable_list(unknowns, limit=3) if isinstance(unknowns, (list, tuple)) else _line_text(unknowns, 160) if unknowns is not None else "unknown"
            lines.append(
                f"  - {_line_text(metric, 120)}: {_ratio_text(value) if _num_or_none(value) is not None else _line_text(value, 120)}"
                + (f"; as of {_line_text(date_value, 80)}" if date_value else "; date unknown")
                + f"; EV definition {_line_text(ev_definition, 180) if ev_definition else 'unknown'}"
                + f"; industry context {_line_text(industry, 180) if industry else 'unknown'}"
                + f"; claim unknowns preserved: {unknown_text}; evidence: {_evidence_text(_evidence_ids_from(row))}."
            )
        if len(rows) > 8:
            lines.append(f"  - (+{len(rows) - 8} more valuation multiple(s) supplied, not shown.)")
    elif payload_dict.get("available") is False:
        lines.append("- Equibles valuation multiples context: unavailable in the result as supplied.")
    else:
        summary = _payload_summary(payload_dict)
        summary_bits = _dict_scalars_text(summary or payload_dict, limit=6)
        lines.append(f"- Equibles valuation multiples context ({context_note}): {summary_bits if summary_bits != 'none' else 'unknown'}.")
    _limitations_lines(lines, [payload_dict], label="Valuation-multiples limitations", limit=3)


def _render_external_analyst_section(lines, external, external_diff, frozen, result, valuation_withheld):
    # External cross-checks (comparison only; never fitted to the market)
    lines.append("## External analyst comparison — external cross-checks")
    lines.append(
        f"- Frozen before external retrieval: {external.get('retrieved_after_internal_freeze')} (freeze at {_d(result.get('freeze_order')).get('internal_frozen_at')}); fingerprint `{frozen.get('fingerprint')}`."
    )
    availability = _first_present([external, _d(external.get("comparison"))], "availability", "status", "available")
    if availability is not None:
        lines.append(f"- External-data availability: {_truncate(_readable_item(availability), 200)}.")
    if valuation_withheld:
        lines.append(
            f"- External target consensus {_fmt(_num_or_none(external_diff.get('external_target_consensus')), 2)}; "
            "internal-vs-external valuation comparison withheld because the internal point estimate is diagnostic only; "
            f"external grades consensus {_readable_item(external_diff.get('external_grades_consensus'))}."
        )
    else:
        lines.append(
            f"- External target consensus {_fmt(_num_or_none(external_diff.get('external_target_consensus')), 2)}; internal vs external {_pct(external_diff.get('internal_vs_external_pct'))}; external grades consensus {_readable_item(external_diff.get('external_grades_consensus'))}."
        )
    raw_external = _d(external.get("raw"))
    if raw_external.get("warnings"):
        lines.append(f"- External-data warnings: {_readable_list(raw_external.get('warnings'), limit=5)}.")
    _render_equibles_forward_lines(lines, external, result, valuation_withheld)
    _render_equibles_multiples_lines(lines, external, valuation_withheld)
    lines.append("- Use: external targets/grades are cross-check context only; they were retrieved after the internal freeze and never fitted back into internal assumptions or values.")
    lines.append("")


def _render_redflags_section(lines, all_findings, economic, research, result):
    # Economic validation and red flags (7.2E service is authoritative)
    lines.append("## Economic validation, financial and management red flags")
    peer_medians_econ = _d(economic.get("peer_medians"))
    peer_median_bits = []
    for basket_name, median_row in peer_medians_econ.items():
        med = _d(median_row)
        bits = []
        if med.get("revenue_cagr") is not None:
            bits.append(f"revenue CAGR {_frac_pct(med.get('revenue_cagr'))}")
        if med.get("operating_margin") is not None:
            bits.append(f"operating margin {_frac_pct(med.get('operating_margin'))}")
        if med.get("ev_ebitda") is not None:
            bits.append(f"EV/EBITDA {_fmt(_num_or_none(med.get('ev_ebitda')), 1)}x")
        peer_median_bits.append(f"{basket_name}: {', '.join(bits) if bits else _dict_scalars_text(med, limit=3)}")
    lines.append(
        f"- Economic validation: material departures {len(_lst(economic.get('material_departures')))}; revisions {len(_lst(economic.get('revisions')))}; peer medians ({'; '.join(peer_median_bits[:3]) if peer_median_bits else 'none recorded'}); "
        f"guidance evidence {economic.get('guidance_evidence_count')}, capacity evidence {economic.get('capacity_evidence_count')}, pricing {economic.get('pricing_evidence_count')}, competitive {economic.get('competitive_evidence_count')}."
    )

    def _checks_text(rows):
        items = [row for row in _lst(rows) if isinstance(row, dict)]
        if not items:
            return _readable_list(rows, limit=4) if rows else "none recorded"
        failed = [row for row in items if row.get("passed") is False or str(row.get("status") or "").lower() in {"failed", "fail", "error"}]
        label = "; ".join(_readable_item(r.get("name") or r.get("check") or r.get("metric")) for r in (failed or items)[:4])
        return f"{len(items)} checks ({len(failed)} failed/warned: {label})" if failed else f"{len(items)} checks ({label})"

    lines.append(f"- Forecast checks: {_checks_text(economic.get('forecast_checks'))}; macro/sector checks: {_checks_text(economic.get('macro_sector_checks'))}")
    _redflag = _d(result.get("redflag_consequences"))
    _by_cause = _redflag.get("by_cause") if isinstance(_redflag.get("by_cause"), dict) else {}
    _cov = _first_dict(_redflag.get("coverage"), result.get("redflag_coverage"))
    if _cov:
        lines.append(
            f"- 7.2E red-flag coverage: overall **{_cov.get('overall')}** (assessed {_frac_pct(_cov.get('assessed_fraction'))}; "
            f"{_cov.get('applicable_rules')} applicable rules; counts {_dict_scalars_text(_d(_cov.get('counts')), limit=6)})."
        )
        _critical = _d(_cov.get("critical_coverage"))
        if _critical:
            lines.append(
                f"- 7.2E critical-rule coverage: {_frac_pct(_critical.get('assessed_fraction'))} of {_critical.get('applicable_rules', _critical.get('total_applicable'))} applicable critical rules; "
                f"unassessed/pending {_readable_list(_critical.get('unassessed_rules'), limit=8)}; counts {_dict_scalars_text(_d(_critical.get('counts')), limit=6)}."
            )
    _research_requests = [row for row in _lst((_d(result.get("red_flags"))).get("research_requests") or result.get("redflag_research_requests")) if isinstance(row, dict)]
    if _research_requests:
        lines.append("- Prioritized research requests for unassessed red-flag rules (missing evidence is not low risk):")
        for req in _research_requests[:6]:
            lines.append(
                f"  - [{req.get('materiality')}] {req.get('rule_id')} ({req.get('state')}, {req.get('diagnostic')}): {_truncate(req.get('research_question') or '', 200)}; "
                f"source acquired={req.get('source_acquired')}; likely source {_readable_list(req.get('likely_authoritative_source'), limit=2)}; "
                f"reason {_truncate(req.get('reason') or '', 140)}."
            )
        if len(_research_requests) > 6:
            lines.append(f"  - (+{len(_research_requests) - 6} more research requests in the result JSON.)")
    if isinstance(_by_cause, dict) and _by_cause:
        lines.append("- Authoritative 7.2E findings by cause (financial-data-quality, business-durability, management/governance, model-uncertainty), with severity/confidence/materiality:")
        for cause, row in _by_cause.items():
            if not isinstance(row, dict):
                continue
            lines.append(
                f"  - **{cause}**: findings {row.get('finding_count')}, actionable {row.get('actionable_count')}, max severity {row.get('max_severity')}/{row.get('max_materiality')}; "
                f"representative {row.get('representative_rule')}: {_truncate(row.get('representative_statement') or '', 160)}"
            )
    if all_findings:
        severity_rank = {"critical": 0, "serious": 1, "warning": 2, "high": 3, "medium": 4, "low": 5}

        def _sev_key(finding):
            return severity_rank.get(str(finding.get("severity") or finding.get("status") or "").lower(), 6)

        lines.append("- Most severe individual findings:")
        for finding in sorted(all_findings, key=_sev_key)[:6]:
            lines.append("  " + _finding_line(finding).lstrip("- "))
    lines.extend(_ai_claims(research, "red_flags", 4))
    _legacy_flags = [row for row in _lst(research.get("red_flags")) if isinstance(row, dict)]
    if _legacy_flags:
        # Legacy heuristics are retained only as supplementary context; they are not authoritative and must
        # not compete with the service above. Shown compactly, not as competing conclusions.
        lines.append(
            "- Supplementary legacy heuristic diagnostics (non-authoritative; superseded by 7.2E where both apply): "
            + _list_text([f"{flag.get('name')}={flag.get('status')}" for flag in _legacy_flags[:8]])
        )
    lines.append("")


def _render_confidence_section(lines, confidence, result, valuation_withheld):
    # Confidence/uncertainty and evidence coverage
    lines.append("## Confidence, uncertainty and evidence coverage")
    confidence_payload = _d(confidence)
    lines.append(f"- Overall confidence: **{confidence_payload.get('confidence_label')}** ({confidence_payload.get('overall_score_0_100')}/100).")
    category_assessment = confidence_payload.get("category_assessment") if isinstance(confidence_payload.get("category_assessment"), dict) else {}
    for category, row in category_assessment.items():
        row_payload = _d(row)
        lines.append(f"- {category}: {row_payload.get('label')} ({row_payload.get('score')}/100) — {_readable_list(row_payload.get('issues'), limit=4)}")
    lines.append(f"- Dominant uncertainty inputs: {_readable_list(confidence_payload.get('dominant_uncertainty_inputs'), limit=6)}")
    if valuation_withheld:
        lines.append("- Attractiveness note: withheld — valuation-derived investment attractiveness is not publishable because the point estimate is diagnostic only.")
    else:
        lines.append(f"- Attractiveness note: {_readable_item(confidence_payload.get('investment_attractiveness_note'))}")
    lines.append(f"- Uncertainty interval note: {_readable_item(confidence_payload.get('uncertainty_interval_note'))}")
    ev_summary_early = _d(result.get("evidence_summary"))
    if ev_summary_early:
        lines.append(
            f"- Evidence coverage: {ev_summary_early.get('total_records')} records; kinds {_dict_scalars_text(_d(ev_summary_early.get('by_kind')), limit=8)}; "
            f"unique source URLs {ev_summary_early.get('unique_source_urls')}; sources/providers {_readable_list(ev_summary_early.get('unique_domains_or_sources'), limit=6)}."
        )
    if result.get("ai_stability"):
        st = _d(result.get("ai_stability"))
        dispersion = _d(st.get("value_dispersion"))
        lines.append(
            f"- AI generation stability ({st.get('runs_completed')} runs): base value dispersion mean {_fmt(_num_or_none(dispersion.get('mean')), 2)}, "
            f"min {_fmt(_num_or_none(dispersion.get('min')), 2)}, max {_fmt(_num_or_none(dispersion.get('max')), 2)}, "
            f"relative range {_frac_pct(dispersion.get('relative_range_to_mean'))}; "
            f"material unstable metrics {_readable_list(st.get('material_unstable_metrics'), limit=5)}; drivers {_readable_list(st.get('instability_drivers'), limit=4)}; "
            f"deterministic replay reproducible={_d(st.get('deterministic_replay')).get('replay_reproducible')}."
        )
    lines.append("")


def _render_eligibility_section(lines, result):
    # Eligibility
    eligibility = _d(result.get("eligibility"))
    if eligibility:
        lines.append("## Research capability and eligibility statuses")
        for key in (
            "research_available",
            "financially_reconciled",
            "valuation_available",
            "conditional_valuation",
            "eligible_for_portfolio_risk_analysis",
            "eligible_for_valuation_driven_allocation",
            "manual_review_required",
        ):
            lines.append(f"- {key}: **{eligibility.get(key)}**")
        lines.append(f"- Flags: {_readable_list(eligibility.get('flags'), limit=8)}")
        basis_value = eligibility.get("basis")
        lines.append(f"- Basis: {_dict_scalars_text(basis_value, limit=8) if isinstance(basis_value, dict) else _readable_item(basis_value)}")
        lines.append("")


def _render_invalidation_conditions_section(lines, adversarial, assumption_rows, claims_bounds, comparison_summary, economic):
    # Invalidation conditions (enriched from assumption uncertainty / adversarial adjustments when present)
    lines.append("## Conditions that would invalidate the thesis")
    invalidation_rendered = False
    adversarial_payload = _d(adversarial)
    if adversarial_payload.get("invalidation_conditions"):
        for item in _lst(adversarial_payload.get("invalidation_conditions"))[:8]:
            lines.append(f"- {_truncate(_readable_item(item), 260)}")
        invalidation_rendered = True
    for adj in [row for row in _lst(adversarial_payload.get("uncertainty_adjustments")) if isinstance(row, dict)][:4]:
        lines.append(
            f"- Assumption uncertainty requiring reset if evidence contradicts ({adj.get('metric') or 'metric n/a'}): {_truncate(adj.get('recommendation') or adj.get('rationale') or _readable_item(adj), 220)}"
        )
        invalidation_rendered = True
    for row in assumption_rows:
        uncertainty_payload = _d(row.get("uncertainty"))
        for key, value in uncertainty_payload.items():
            if ("invalid" in key.lower() or "trigger" in key.lower() or "invalidate" in key.lower()) and value:
                lines.append(f"- Invalidation trigger for {row.get('metric')}: {_truncate(_readable_item(value), 220)}")
                invalidation_rendered = True
    if economic.get("material_departures"):
        departure_metrics = ", ".join(str(d.get("metric")) for d in economic["material_departures"][:4] if isinstance(d, dict))
        if departure_metrics:
            lines.append(f"- Evidence contradicting material assumption departures ({departure_metrics}) would require assumption reset.")
            invalidation_rendered = True
    if claims_bounds.get("unresolved_items"):
        lines.append(f"- Discovery of material unrecorded claims ({_readable_list(claims_bounds.get('unresolved_items'), limit=5)}) above bounded assumptions would lower equity value.")
        invalidation_rendered = True
    if comparison_summary.get("unresolved_differences"):
        lines.append(
            f"- Resolution of the {comparison_summary.get('unresolved_differences')} unresolved guidance-vs-model difference(s) against the model (or new evidence supporting the departure) is required; unresolved differ rows are listed under Guidance history."
        )
        invalidation_rendered = True
    if not invalidation_rendered and not adversarial_payload.get("invalidation_conditions"):
        lines.append("- Evidence contradicting the historical/peer-anchored forecast, funding/capacity constraints, or regulatory/competitive shocks would invalidate the base case.")
    lines.append("")


def _render_information_acquisition_section(lines, result):
    # Information still worth acquiring (research loop)
    lines.append("## Information still worth acquiring")
    research_loop = _d(result.get("research_loop"))
    if research_loop:
        remaining = [row for row in _lst(research_loop.get("remaining_questions")) if isinstance(row, dict)]
        agenda_rows = [row for row in _lst(research_loop.get("agenda")) if isinstance(row, dict)]
        attempted_rows = [row for row in _lst(research_loop.get("attempted")) if isinstance(row, dict)]
        stopping_reasons_loop = research_loop.get("stopping_reasons")
        budget_used = _d(research_loop.get("budget_used"))
        blockers = [row for row in _lst(research_loop.get("unresolved_material_blockers")) if isinstance(row, dict)]
        if remaining:
            ordered_remaining = sorted(remaining, key=lambda r: (0 if r.get("decision_blocker") else 1, 0 if r.get("material") else 1))
            lines.append(f"- Remaining research questions: {len(remaining)} (decision blockers first):")
            for row in ordered_remaining[:8]:
                suggested_source = row.get("suggested_next_source") or row.get("next_source") or row.get("suggested_source") or row.get("route") or row.get("action") or "source not specified"
                lines.append(
                    f"  - {_truncate(row.get('question') or row.get('gap_id') or 'question n/a', 220)}"
                    f"; reason: {row.get('reason') or row.get('refusal_reason') or row.get('status') or 'unresolved'}"
                    f"; suggested next source/route: {_truncate(_readable_item(suggested_source), 160)}"
                    f"; decision_blocker={row.get('decision_blocker')}" + (f"; stage {row.get('stage')}" if row.get("stage") else "") + f"; evidence: {_evidence_text(row.get('evidence_ids'))}."
                )
            if len(remaining) > 8:
                lines.append(f"  - (+{len(remaining) - 8} more remaining questions in the result JSON.)")
        else:
            lines.append("- Remaining research questions: none recorded in the research-loop artifact (explicitly empty, not merely omitted).")
        if blockers:
            lines.append("- Unresolved material decision blockers: " + "; ".join(_truncate(r.get("question") or r.get("gap_id") or _readable_item(r), 140) for r in blockers[:4]) + ".")
        if agenda_rows:
            lines.append("- Material agenda: " + "; ".join(f"{r.get('question') or r.get('gap_id')} (attempted {r.get('attempted_actions', 'n/a')})" for r in agenda_rows[:4]) + ".")
        if attempted_rows:
            lines.append(f"- Attempted acquisitions: {len(attempted_rows)} recorded; latest shown:")
            for row in attempted_rows[-4:]:
                lines.append(
                    f"  - {_truncate(row.get('question') or row.get('gap_id') or 'attempt', 160)}: route {_readable_item(row.get('route'))}, outcome {_readable_item(row.get('outcome') or row.get('status'))}"
                    + (f", new evidence {row.get('new_usable_evidence_count')}" if row.get("new_usable_evidence_count") is not None else "")
                    + (f", refusal {_truncate(_readable_item(row.get('refusal') or row.get('error')), 140)}" if (row.get("refusal") or row.get("error")) else "")
                    + "."
                )
        lines.append(f"- Research-loop stopping reasons: {_readable_list(stopping_reasons_loop, limit=5)}.")
        if budget_used:
            overrun = _d(budget_used.get("reported_overrun"))
            lines.append(
                f"- Research budget used: actions={budget_used.get('actions', 'n/a')}, http_requests={budget_used.get('http_requests', 'n/a')}, "
                f"document_bytes={budget_used.get('document_bytes', 'n/a')}, cost_eur={budget_used.get('cost_eur', 'n/a')}"
                + (f"; reported overrun: {_dict_scalars_text(overrun, limit=3)}" if overrun else "")
                + "."
            )
        policy_loop = _d(research_loop.get("policy"))
        if policy_loop:
            lines.append("- Research-loop policy caps: " + _dict_scalars_text(policy_loop, keys=[k for k in policy_loop if k.startswith("max_") or k in {"objectives", "depth"}], limit=6) + ".")
    else:
        lines.append("- Research-loop artifact unavailable in the result; it cannot be asserted that nothing material remains to acquire.")
    lines.append("")


def _render_evidence_provenance_section(lines, result):
    # Evidence/provenance and limitations
    lines.append("## Evidence, provenance, interventions and limitations")
    ev_summary = _d(result.get("evidence_summary"))
    lines.append(
        f"- Evidence register: {ev_summary.get('total_records')} records; kinds {_dict_scalars_text(_d(ev_summary.get('by_kind')), limit=10)}; unique source URLs {ev_summary.get('unique_source_urls')}; providers {_readable_list(ev_summary.get('unique_domains_or_sources'), limit=8)}."
    )
    lines.append(f"- Source URLs sample: {_readable_list(ev_summary.get('source_urls'), limit=8)}")
    lines.append(f"- Interventions/fallbacks: {_readable_list(result.get('interventions'), limit=8)}")
    result_limitations = [row for row in _lst(result.get("limitations")) if isinstance(row, str)]
    if result_limitations:
        lines.append("- Limitations:")
        for item in result_limitations[:12]:
            lines.append(f"  - {_truncate(item, 260)}")
        if len(result_limitations) > 12:
            lines.append(f"  - (+{len(result_limitations) - 12} more limitations in the result JSON.)")
    else:
        lines.append(f"- Limitations: {_readable_list(result.get('limitations'), limit=6)}")
    cache = _d(result.get("cache"))
    lines.append(
        f"- Cache: {cache.get('warm_or_cold')} (pre-existing {len(_lst(cache.get('pre_existing_files')))}, created files {cache.get('created_files')}); HTTP totals {_dict_scalars_text(_d(cache.get('http_metrics_totals')), limit=6)}; AI usage {_dict_scalars_text(_d(result.get('ai_usage')), limit=6)}."
    )
    lines.append("")


def render_company_report(result: dict) -> str:  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    """Render one company's complete investment research report as Markdown text."""
    ticker = result.get("ticker")
    identity = result.get("identity") or {}
    market = result.get("market") or {}
    valuation = result.get("valuation") or {}
    model = result.get("valuation_model") or {}
    research = result.get("research") or {}
    dependencies = result.get("dependencies") or {}
    peers = result.get("peers") or {}
    _raw_conf = result.get("confidence") or result.get("valuation_model", {}).get("uncertainty_confidence")
    confidence = _raw_conf if isinstance(_raw_conf, dict) else ({"confidence_label": _raw_conf} if isinstance(_raw_conf, str) and _raw_conf.strip() else {})
    claims_bounds = result.get("claim_bounds") or {}
    adversarial = (result.get("forecast") or {}).get("adversarial_review") or {}
    economic = (result.get("forecast") or {}).get("economic_validation") or {}
    fq = result.get("financial_data_quality") or {}
    external = result.get("external_analyst_comparison") or {}
    external_diff = (external.get("comparison") or {}).get("difference") or {}
    frozen = result.get("frozen_valuation") or {}
    horizon = int(result.get("horizon_years") or 5)
    lines = [f"# Investment Research Report — {identity.get('name') or ticker} ({ticker})", ""]
    valuation_withheld = _publication_withheld(result)
    base_headline = "withheld (diagnostic only)" if valuation_withheld else _fmt(result.get("base_value_per_share_published"), 2)
    upside_headline = "withheld (diagnostic only)" if valuation_withheld else _pct(valuation.get("base_upside_downside_pct"))
    lines.append(
        f"**As of:** {result.get('as_of')} | **Price:** {_fmt(market.get('price'), 2)} {market.get('price_currency')} | "
        f"**Valuation currency:** {result.get('profile', {}).get('valuation_currency')} | **Base intrinsic value:** "
        f"{base_headline} | **Upside/(downside):** {upside_headline} | "
        f"**Confidence:** {confidence.get('confidence_label')}"
    )
    lines.append(
        f"**Point-in-time observation:** market snapshot {result.get('point_in_time', {}).get('market_retrieved_at')} "
        f"({result.get('point_in_time', {}).get('status')}); requested cutoff {result.get('point_in_time', {}).get('requested_as_of')}"
    )
    lines.append(f"**Research depth:** {result.get('research_depth')} | **Horizon:** {result.get('horizon_years')} years | **Frozen fingerprint:** `{frozen.get('fingerprint')}`")
    status = result.get("analysis_status") or {}
    fresh = fq.get("financial_freshness") or {}
    coverage = (result.get("redflag_consequences") or {}).get("coverage") or {}
    critical_coverage = coverage.get("critical_coverage") or {}
    lines.append(
        f"**Analysis status:** {status.get('label') or status.get('status') or 'unknown'} — {status.get('reason') or ''} | "
        f"**Financial freshness:** {fresh.get('status') or 'n/a'} (anchor {fresh.get('anchor_period_end') or 'n/a'}) | "
        f"**Red-flag coverage:** {_pct((coverage.get('assessed_fraction') or 0) * 100 if coverage.get('assessed_fraction') is not None else None)}"
        + (
            f" (critical rules {_frac_pct(critical_coverage.get('assessed_fraction'))}; unassessed critical {_readable_list(critical_coverage.get('unassessed_rules'), limit=4)})"
            if critical_coverage
            else ""
        )
    )
    lines.append("")
    _render_executive_section(lines, identity, market, model, research, result, valuation)
    _render_counter_thesis_section(lines, adversarial)
    _render_financial_position_section(lines, claims_bounds, fq, research, result)
    _render_debt_financing_per_share_section(lines, result)
    profile_payload, segment_rows_for_streams = _render_business_model_section(lines, research, result)
    _render_segment_economics_section(lines, profile_payload, research, result, segment_rows_for_streams)
    geo_payload = _render_geographic_exposure_section(lines, profile_payload, research, result)
    accounting_bridge, all_findings = _render_accounting_quality_section(lines, result)
    _render_operating_kpis_section(lines, profile_payload, research, result)
    _render_business_driver_assessment_section(lines, result)
    guidance_block, top_guidance, track_record = _render_management_quality_section(lines, all_findings, research, result)
    comparison_summary = _render_guidance_section(lines, guidance_block, top_guidance, track_record)
    _render_what_changed_section(lines, result)
    baskets = _render_competitive_positioning_section(lines, peers, research, result, valuation)
    _render_competitive_intelligence_section(lines, result)
    _render_sector_cycle_section(lines, research, result)
    _render_macro_dependencies_section(lines, geo_payload, research)
    _render_material_news_section(lines, research, result)
    valuation = _render_event_intelligence_section(lines, research, result, valuation)
    _render_dependencies_section(lines, coverage, dependencies, result)
    cc = _render_cost_of_capital_section(lines, model, result)
    assumption_rows, assumptions_fixture, history_anchors = _render_forecast_assumptions_section(lines, accounting_bridge, economic, horizon, model, result, valuation)
    _render_scenario_sensitivity_section(lines, model, result, valuation, valuation_withheld)
    _render_market_counterthesis_section(lines, result)
    valuation_withheld = _render_independent_valuation_section(lines, model, result, valuation, valuation_withheld)
    _render_reverse_valuation_section(lines, assumption_rows, assumptions_fixture, baskets, cc, external, frozen, history_anchors, horizon, model, result, valuation)
    _render_external_analyst_section(lines, external, external_diff, frozen, result, valuation_withheld)
    _render_redflags_section(lines, all_findings, economic, research, result)
    _render_confidence_section(lines, confidence, result, valuation_withheld)
    _render_eligibility_section(lines, result)
    _render_invalidation_conditions_section(lines, adversarial, assumption_rows, claims_bounds, comparison_summary, economic)
    _render_information_acquisition_section(lines, result)
    _render_evidence_provenance_section(lines, result)
    return "\n".join(lines) + "\n"


def render_comparison_table(results: list[dict]) -> str:
    """Render a consolidated comparison table for one or more analyzed companies."""
    lines = [
        "# Consolidated Investment Research Comparison",
        "",
        "| Ticker | Company | Price / ccy | Base value | Upside/(downside) | Global contraction / Base / Stronger growth (shared scenarios; company outcome varies) | WACC / COE (β) | TV % EV | Peer basket count | Quant. dep. edges | External target (internal vs target) | Claim status | Confidence | Data / Model / Business | Risk eligible | Allocation eligible | Manual review |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|---|---|---|---|",
    ]
    for r in results:
        ticker = r.get("ticker")
        market = r.get("market") or {}
        valuation = r.get("valuation") or {}
        model = r.get("valuation_model") or {}
        cc = r.get("cost_of_capital") or {}
        withheld = _publication_withheld(r)
        scenarios = {} if withheld else (model.get("scenarios") or {})
        bear = None if withheld else (scenarios.get("bear") or {}).get("value_per_share")
        bull = None if withheld else (scenarios.get("bull") or {}).get("value_per_share")
        ext = ((r.get("external_analyst_comparison") or {}).get("comparison") or {}).get("difference") or {}
        ext_target = ext.get("external_target_consensus")
        ext_pct = None if withheld else ext.get("internal_vs_external_pct")
        peers = r.get("peers") or {}
        adequate = [name for name, basket in (peers.get("baskets") or {}).items() if basket.get("adequate")]
        _raw_conf = r.get("confidence")
        conf = _raw_conf if isinstance(_raw_conf, dict) else ({"confidence_label": _raw_conf} if isinstance(_raw_conf, str) and _raw_conf.strip() else {})
        cats = conf.get("category_assessment") or {}
        claims = r.get("claims") or {}
        claim_status = (
            "diagnostic_only_not_publishable" if withheld else ("refused" if r.get("point_estimate_justified") is False else ("conditional" if claims.get("bridge_conditional") else "observed"))
        )
        eligibility = r.get("eligibility") or {}
        base_published = r.get("base_value_per_share_published")
        scenario_text = "withheld (diagnostic)" if withheld else f"{_fmt(bear, 2)} / {_fmt(base_published, 2)} / {_fmt(bull, 2)}"
        lines.append(
            f"| {ticker} | {r.get('identity', {}).get('name')} | {_fmt(market.get('price'), 2)} {market.get('price_currency')} | "
            f"{'withheld (diagnostic)' if withheld else _fmt(base_published, 2)} | "
            f"{'withheld (diagnostic)' if withheld else _pct(valuation.get('base_upside_downside_pct'))} | "
            f"{scenario_text} | "
            f"{_pct((cc.get('wacc') or 0) * 100 if cc.get('wacc') is not None else None)} / {_pct((cc.get('cost_of_equity') or 0) * 100 if cc.get('cost_of_equity') is not None else None)} (β {_fmt(cc.get('selected_beta'), 2)}) | "
            f"{_pct(((model.get('terminal_value_dependence') or {}).get('terminal_value_share') or 0) * 100)} | "
            f"{', '.join(f'{name}:{peers.get(chr(98) + chr(97) + chr(115) + chr(107) + chr(101) + chr(116) + chr(115)).get(name, {}).get(chr(99) + chr(111) + chr(117) + chr(110) + chr(116))}' for name in adequate) or 'inadequate'} | "
            f"{(r.get('dependencies', {}).get('coverage') or {}).get('quantitative_edges', 0)} | "
            f"{_fmt(ext_target, 2) if ext_target is not None else 'n/a'} ({'withheld' if withheld else (_pct(ext_pct) if ext_pct is not None else 'n/a')}) | {claim_status} | {conf.get('confidence_label')} | "
            f"{(cats.get('financial_data_quality') or {}).get('label')} / {(cats.get('model_uncertainty') or {}).get('label')} / {(cats.get('company_business_risk') or {}).get('label')} | "
            f"{eligibility.get('eligible_for_portfolio_risk_analysis')} | {eligibility.get('eligible_for_valuation_driven_allocation')} | {eligibility.get('manual_review_required')} |"
        )
    lines.append("")
    lines.append(
        "**Notes:** Confidence is separate from business risk, data quality and investment attractiveness. All valuations are independent internal estimates frozen before external analyst retrieval; external targets are comparison context only and never feed back into assumptions. Conditional claim status means unresolved optional/senior claims are bounded in the range; refused means an unbounded claim prevented point-estimate publication."
    )
    lines.append("")
    return "\n".join(lines) + "\n"


def render_run_status_banner(results: list[dict], errors: list[dict] | None = None) -> str:
    """Render a prominent status banner (errors first) distinguishing complete/partial/failed/refused."""
    errors = errors or []
    lines = ["# Analysis run status", ""]
    if errors or any((r.get("analysis_status") or {}).get("status") in {"failed", "refused", "partial"} for r in results):
        lines.append("> **ATTENTION — this run did not complete cleanly.** Failures and degradations are listed below before any analysis.")
        lines.append("")
    if errors:
        lines.append("## ❌ Failed tickers")
        for err in errors:
            lines.append(f"- **{err.get('ticker')}**: {err.get('error')}")
        lines.append("")
    if results:
        lines.append("## Per-ticker status")
        status_rows = []
        for r in results:
            status = r.get("analysis_status") or {}
            sections = status.get("sections_present") or []
            status_rows.append([r.get("ticker"), status.get("label") or status.get("status") or "unknown", status.get("reason") or "", ", ".join(sections) or "none"])
        lines.extend(markdown_table(["Ticker", "Status", "Reason", "Independent research sections"], status_rows))
        lines.append("")
        for r in results:
            md = r.get("market_data") or {}
            if md.get("quote_state") != "ok" or md.get("fallback_used"):
                lines.append(f"**{r.get('ticker')} market data:** provider={md.get('provider')} price={_fmt(md.get('price'), 2)} {md.get('currency') or ''}; fallback_used={md.get('fallback_used')}.")
                for diag in md.get("diagnostics") or []:
                    lines.append(f"- {diag}")
                if md.get("unavailable_reason"):
                    lines.append(f"- **Price unavailable:** {md.get('unavailable_reason')}; valuation refused, independent research continued.")
                lines.append("")
    if not errors and all((r.get("analysis_status") or {}).get("status") == "complete" for r in results) and results:
        lines.append("> Status: **Complete.** Every ticker acquired a market price and published a bounded valuation.")
        lines.append("")
    return "\n".join(lines) + "\n"


def render_analysis_markdown(results: list[dict], errors: list[dict] | None = None) -> str:
    """Render consolidated table, shared-factor verification and full report for each company."""
    parts = [render_run_status_banner(results, errors)]
    parts.append(render_comparison_table(results))
    reuse = shared_factor_reuse_summary(results)
    parts.append("\n## Shared-factor reuse verification\n")
    parts.append(f"- Companies analyzed: {', '.join(reuse['companies_analyzed'])}")
    parts.append(f"- Companies with shared-factor registry: {reuse['companies_with_shared_factor_registry']}; common registry factor IDs: {reuse['common_shared_registry_factor_count']}")
    parts.append(f"- Shared scenario factor paths common to {reuse['scenario_factor_paths_common_across']} companies: {_readable_list(reuse['common_scenario_factor_ids'], limit=8)}")
    _reuse_edges = reuse["quantitative_edges_reused_across_multiple_companies"] if isinstance(reuse["quantitative_edges_reused_across_multiple_companies"], dict) else {}
    parts.append(
        "- Quantitative edge factor reuse across companies: "
        + ("; ".join(f"{factor} ({_readable_list(_lst(tickers), limit=4)})" for factor, tickers in list(_reuse_edges.items())[:8]) if _reuse_edges else "none")
    )
    parts.append(f"- Verification note: {reuse['verification']}")
    for result in results:
        parts.append("\n---\n")
        parts.append(render_company_report(result))
    return "\n".join(parts)


def shared_factor_reuse_summary(results: list[dict]) -> dict:
    """Explicitly verify shared-factor registry/scenario reuse and quantitative edge reuse across companies."""
    reuse: dict[str, list[str]] = {}
    shared_key_sets = []
    scenario_factor_sets = []
    for result in results:
        ticker = result.get("ticker")
        deps = result.get("dependencies") or {}
        coverage = deps.get("coverage") or {}
        quantitative_ids = coverage.get("quantitative_factor_reuse_ids")
        if quantitative_ids is None:
            # Backward-compatible fallback for older result artifacts: derive from edges.
            quantitative_ids = sorted(
                {edge.get("cause_id") for edge in (deps.get("edges") or []) if edge.get("cause_id") and isinstance(edge.get("sensitivity"), dict) and edge["sensitivity"].get("base") not in (None, 0)}
            )
        for factor_id in quantitative_ids or []:
            reuse.setdefault(factor_id, []).append(ticker)
        keys = {item.get("factor_id") for item in (deps.get("shared_factor_keys") or []) if isinstance(item, dict) and item.get("factor_id")}
        if keys:
            shared_key_sets.append(keys)
        scenario_results = deps.get("scenario_results") or {}
        factor_ids = set()
        for scenario in scenario_results.values():
            for path in scenario.get("factor_paths") or []:
                if isinstance(path, dict) and path.get("factor_id"):
                    factor_ids.add(path["factor_id"])
        if factor_ids:
            scenario_factor_sets.append(factor_ids)
    common = set.intersection(*shared_key_sets) if shared_key_sets else set()
    scenario_common = set.intersection(*scenario_factor_sets) if scenario_factor_sets else set()
    reused = {factor: tickers for factor, tickers in reuse.items() if len(set(tickers)) > 1}
    transmission = {}
    for result in results:
        ticker = result.get("ticker")
        coverage = (result.get("dependencies") or {}).get("coverage") or {}
        rows = (result.get("dependencies") or {}).get("dependencies") or []
        affecting_statements = sorted(
            {
                row.get("cause_id")
                for row in rows
                if (row.get("lifecycle") or {}).get("compiled_active") and (row.get("lifecycle") or {}).get("quantified") and (row.get("lifecycle") or {}).get("affects_financial_statements")
            }
        )
        affecting_valuation = sorted(
            {
                row.get("cause_id")
                for row in rows
                if (row.get("lifecycle") or {}).get("compiled_active") and (row.get("lifecycle") or {}).get("quantified") and (row.get("lifecycle") or {}).get("affects_valuation")
            }
        )
        isolated = sorted(factor for factor, impact in (result.get("isolated_factor_valuations") or {}).items() if impact.get("affects_valuation"))
        transmission[ticker] = {
            "compiled_active_quantitative_dependencies": coverage.get("compiled_active_quantitative_affecting_valuation"),
            "quantified_factors_affecting_financial_statements": affecting_statements,
            "quantified_factors_affecting_valuation": affecting_valuation,
            "isolated_factors_affecting_valuation": isolated,
        }
    reused_valuation_factors = {}
    for ticker, row in transmission.items():
        for factor in set(row.get("quantified_factors_affecting_valuation") or []) | set(row.get("isolated_factors_affecting_valuation") or []):
            reused_valuation_factors.setdefault(factor, []).append(ticker)
    reused_valuation = {factor: sorted(set(tickers)) for factor, tickers in reused_valuation_factors.items() if len(set(tickers)) > 1}
    return {
        "companies_analyzed": sorted({r.get("ticker") for r in results if r.get("ticker")}),
        "companies_with_shared_factor_registry": len(shared_key_sets),
        "common_shared_registry_factor_count": len(common),
        "common_shared_registry_factor_ids": sorted(common),
        "scenario_factor_paths_common_across": len(scenario_factor_sets),
        "common_scenario_factor_ids": sorted(scenario_common),
        "quantitative_edge_factor_reuse": {factor: sorted(set(tickers)) for factor, tickers in reuse.items()},
        "quantitative_edges_reused_across_multiple_companies": reused,
        "quantitative_transmission_by_company": transmission,
        "quantitative_valuation_transmission_reused_across_companies": reused_valuation,
        "qualitative_factor_ids_by_company": {
            r.get("ticker"): sorted(
                {
                    edge.get("cause_id")
                    for edge in ((r.get("dependencies") or {}).get("edges") or [])
                    if edge.get("cause_id") and not (isinstance(edge.get("sensitivity"), dict) and edge["sensitivity"].get("base") not in (None, 0))
                }
            )
            for r in results
        },
        "verification": (
            "Shared-factor registry IDs and shared scenario paths are necessary but NOT sufficient evidence of quantitative integration. "
            "Quantitative transmission is verified separately through compiled active edges, financial-statement effects, isolated-factor schedules without generic overlays, and actual valuation scenario audits. "
            "If registry IDs match but no factor appears in quantitative_valuation_transmission_reused_across_companies, the shared factor was not demonstrated to transmit numerically into valuation for multiple companies."
        ),
    }
