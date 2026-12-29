"""Real-evidence valuation input extraction from SEC company facts, statements and market profiles."""

from __future__ import annotations

from datetime import date, datetime

from ..config import env
from ..data.http import CachedHttpClient, sanitize_url
from ..data.providers import FmpClient
from ..data.sec import SecCompanySnapshot, SecEdgarClient
from ..errors import EvidenceError, ProviderError
from ..resources import data_json

# Metric -> (taxonomy, tag) candidates in preference order, plus the instant
# (balance-sheet) metrics. Pure data lives in data/valuation/valuation_metric_tags.json.
_METRIC_TAG_DATA = data_json("valuation/valuation_metric_tags.json")
METRIC_TAGS = {
    metric: [(taxonomy, tag) for taxonomy, tag in candidates]
    for metric, candidates in _METRIC_TAG_DATA["metric_tags"].items()
}
CONTEXT_METRIC_TAGS = {
    metric: [(taxonomy, tag) for taxonomy, tag in candidates]
    for metric, candidates in (_METRIC_TAG_DATA.get("context_metric_tags") or {}).items()
}
REQUIRED_METRIC_GROUPS = tuple(tuple(group) for group in (_METRIC_TAG_DATA.get("required_metric_groups") or []))
CAPEX_COMPONENTS = ("capex", "capex_intangible")
INSTANT_METRICS = set(_METRIC_TAG_DATA["instant_metrics"])
COVER_METRICS = {"shares_outstanding"}
SHARE_COUNT_METRICS = {
    "shares_outstanding",
    "diluted_shares",
    "preferred_stock_shares_authorized",
    "preferred_stock_shares_issued",
    "preferred_stock_shares_outstanding",
}
COMPONENT_METRICS = {
    "capex",
    "capex_intangible",
    "operating_lease_current",
    "operating_lease_noncurrent",
    "finance_lease_current",
    "finance_lease_noncurrent",
    "lease_current",
    "lease_noncurrent",
    "interest_expense_long_term",
    "interest_expense_short_term",
    "debt_and_capital_leases",
    "other_borrowings",
    "depreciation_ppe",
    "depreciation_rou",
    "amortization_intangible",
}


def _raw_fact_records(facts: dict, taxonomy: str, tag: str, unit: str | None) -> list[dict]:
    payload = facts.get("facts", {}).get(taxonomy, {}).get(tag)
    if not payload:
        return []
    units = payload.get("units", {})
    if unit and unit not in units:
        return []
    selected_units = [unit] if unit else list(units)
    rows = []
    for selected_unit in selected_units:
        for record in units.get(selected_unit, []):
            if "val" in record and "end" in record and "form" in record and "filed" in record:
                rows.append({**record, "unit": selected_unit})
    return rows


def _eligible_record(  # pylint: disable=too-many-return-statements
    record: dict,
    *,
    forms: tuple[str, ...],
    as_of_date: date,
    kind: str,
    report_date: date | None,
) -> tuple[bool, bool]:
    """Return (eligible, fresh) for one XBRL fact anchored to the latest annual filing."""
    if record.get("form") not in forms:
        return False, False
    try:
        filed_date = date.fromisoformat(str(record["filed"]))
        end_date = date.fromisoformat(str(record["end"]))
    except ValueError:
        return False, False
    if filed_date > as_of_date or end_date > as_of_date:
        return False, False
    if kind == "flow":
        if "start" not in record:
            return False, False
        try:
            start_date = date.fromisoformat(str(record["start"]))
        except ValueError:
            return False, False
        if not 300 <= (end_date - start_date).days <= 400:
            return False, False
    elif "start" in record:
        return False, False
    if report_date is None:
        return True, True
    drift = (end_date - report_date).days
    if kind == "cover":
        fresh = -14 <= drift <= 120
    elif kind == "instant":
        # Balance-sheet facts are chosen as the latest verified instant available as of
        # the run, independently of the income/flow anchor: the annual snapshot date or
        # any later interim snapshot filed on/before as_of qualifies. Older instants
        # remain stale candidates and are never backfilled as current balances.
        fresh = drift >= -14
    else:
        fresh = abs(drift) <= 14
    return True, fresh


def _to_millions(record: dict, local_unit: str, _kind: str) -> float:
    scaled = float(record["val"])
    unit = str(record.get("unit") or "")
    # Share-count facts are normally raw share counts (hundreds of millions) but some
    # filers/facts report weighted-average share counts already in millions (e.g. 716.4).
    # Normalise by magnitude only for the share unit so a second division by 1e6 cannot
    # shrink a valid 716.4 million count into 0.0007164.
    if unit == "shares":
        if abs(scaled) < 10_000.0:
            return scaled
        return scaled / 1_000_000.0
    # Scale any monetary unit (a 3-letter ISO code), not just a hard-coded USD/EUR/TWD set.
    # Non-monetary units (percent, ratios) pass through unchanged.
    is_monetary = (len(unit) == 3 and unit.isalpha()) or unit == local_unit
    if is_monetary:
        return scaled / 1_000_000.0
    return scaled


def _metric_kind(metric: str) -> str:
    if metric in COVER_METRICS:
        return "cover"
    if metric in INSTANT_METRICS:
        return "instant"
    return "flow"


def _select_metric(
    facts: dict,
    candidates: list[tuple[str, str]],
    *,
    forms: tuple[str, ...],
    as_of: datetime,
    local_unit: str,
    kind: str,
    report_date: date | None = None,
) -> dict | None:
    # ``forms`` for this call already encodes the kind-specific form pool (annual forms
    # for flows; annual + interim forms for instants). The freshness label records how
    # the selected fact relates to the annual anchor without changing the value.
    as_of_date = as_of.date()
    best_candidate = None
    for candidate_index, (taxonomy, tag) in enumerate(candidates):
        records = _raw_fact_records(facts, taxonomy, tag, local_unit)
        selected = None
        for record in records:
            eligible, fresh = _eligible_record(record, forms=forms, as_of_date=as_of_date, kind=kind, report_date=report_date)
            if not eligible or not fresh:
                continue
            end_date = date.fromisoformat(str(record["end"]))
            filed_date = date.fromisoformat(str(record["filed"]))
            key = (end_date, filed_date, -candidate_index, record.get("accn", ""))
            if selected is None or key > selected[0]:
                selected = (key, record)
        if selected is None:
            continue
        key, record = selected
        if best_candidate is None or key > best_candidate[0]:
            best_candidate = (key, taxonomy, tag, record, candidate_index)
    if best_candidate is None:
        return None
    _, taxonomy, tag, record, candidate_index = best_candidate
    end_text = str(record["end"])
    duration_days = None
    if record.get("start"):
        try:
            duration_days = (date.fromisoformat(end_text) - date.fromisoformat(str(record["start"]))).days
        except ValueError:
            duration_days = None
    if kind == "instant" and report_date is not None:
        if end_text > report_date.isoformat():
            freshness = "latest_instant_as_of"
        elif str(record.get("form") or "") not in ("10-K", "20-F", "40-F"):
            # Exact-date comparative instant reported in a later interim filing.
            freshness = "exact_date_comparative_instant"
        else:
            freshness = "current_annual_period"
    else:
        freshness = "current_annual_period"
    return {
        "metric": tag,
        "taxonomy": taxonomy,
        "original_tag": f"{taxonomy}:{tag}",
        "raw_value": float(record["val"]),
        "value_m": _to_millions(record, local_unit, kind),
        "unit": record.get("unit"),
        "period_end": end_text,
        "period_start": str(record.get("start")) if record.get("start") else None,
        "duration_days": duration_days,
        "filed": str(record["filed"]),
        "form": record.get("form"),
        "accession": record.get("accn"),
        "priority_index": candidate_index,
        "freshness": freshness,
    }


def _latest_stale_candidate(
    facts: dict,
    candidates: list[tuple[str, str]],
    *,
    forms: tuple[str, ...],
    as_of: datetime,
    local_unit: str,
    kind: str,
    report_date: date | None,
) -> dict | None:
    as_of_date = as_of.date()
    latest = None
    for taxonomy, tag in candidates:
        for record in _raw_fact_records(facts, taxonomy, tag, local_unit):
            eligible, fresh = _eligible_record(record, forms=forms, as_of_date=as_of_date, kind=kind, report_date=report_date)
            if not eligible or fresh:
                continue
            key = (str(record["end"]), str(record["filed"]), f"{taxonomy}:{tag}")
            if latest is None or key > latest[0]:
                latest = (key, taxonomy, tag, record)
    if latest is None:
        return None
    _, taxonomy, tag, record = latest
    return {
        "metric": tag,
        "taxonomy": taxonomy,
        "original_tag": f"{taxonomy}:{tag}",
        "period_end": str(record["end"]),
        "filed": str(record["filed"]),
        "form": record.get("form"),
        "reason": "stale_vs_latest_annual_report_date",
        "value_m": _to_millions(record, local_unit, kind),
    }


def _forms_for_kind(kind: str, forms: tuple[str, ...]) -> tuple[str, ...]:
    """Form pool per kind: flows stay on annual forms; instants also allow interim filings.

    Balance-sheet (instant) facts may be reported in a later 10-Q as a newer snapshot
    or as an exact-date comparative for the annual date. Filed/end dates are still
    capped at as_of in _eligible_record, so future filings never leak into a run.
    """
    if kind == "instant":
        return tuple(dict.fromkeys([*forms, "10-Q"]))
    return forms


def select_valuation_metrics(
    facts: dict,
    *,
    annual_report_date: date,
    as_of: datetime,
    forms: tuple[str, ...] = ("10-K", "20-F", "40-F"),
    reporting_currency: str = "USD",
) -> tuple[dict, dict]:
    """Select valuation facts: annual flows anchored to the annual report date, instants latest as of run.

    Flow metrics require the annual period (300-400 day duration ending near the annual
    report date). Instant (balance-sheet) metrics independently choose the most recent
    verified fact filed/ended on or before as_of at or after the annual snapshot date,
    including exact-date comparatives in later interim filings.
    """
    local_unit = reporting_currency.upper()
    metrics = {}
    stale = {}
    for metric, candidates in METRIC_TAGS.items():
        kind = _metric_kind(metric)
        unit = "shares" if metric in SHARE_COUNT_METRICS else local_unit
        selected = _select_metric(
            facts,
            candidates,
            forms=_forms_for_kind(kind, forms),
            as_of=as_of,
            local_unit=unit,
            kind=kind,
            report_date=annual_report_date,
        )
        if selected is not None:
            metrics[metric] = selected
        else:
            old = _latest_stale_candidate(
                facts,
                candidates,
                forms=_forms_for_kind(kind, forms),
                as_of=as_of,
                local_unit=unit,
                kind=kind,
                report_date=annual_report_date,
            )
            if old is not None:
                stale[metric] = old
    return metrics, stale


def select_context_metrics(
    facts: dict,
    *,
    annual_report_date: date,
    as_of: datetime,
    forms: tuple[str, ...] = ("10-K", "20-F", "40-F"),
    reporting_currency: str = "USD",
) -> tuple[dict, dict]:
    """Select supplemental balance-sheet/income context facts for red-flag and ratio analysis.

    These are kept separate from valuation metric completeness: absence of an inventory or
    content-asset line does not reduce data-quality confidence, while presence enables
    evidence-based diagnostics (goodwill concentration, working capital, gross margin, Altman /
    Beneish / Piotroski inputs).
    """
    local_unit = reporting_currency.upper()
    metrics: dict = {}
    stale: dict = {}
    for metric, candidates in CONTEXT_METRIC_TAGS.items():
        kind = _metric_kind(metric)
        unit = "shares" if metric in SHARE_COUNT_METRICS else local_unit
        selected = _select_metric(
            facts,
            candidates,
            forms=_forms_for_kind(kind, forms),
            as_of=as_of,
            local_unit=unit,
            kind=kind,
            report_date=annual_report_date,
        )
        if selected is not None:
            metrics[metric] = selected
        else:
            old = _latest_stale_candidate(
                facts,
                candidates,
                forms=_forms_for_kind(kind, forms),
                as_of=as_of,
                local_unit=unit,
                kind=kind,
                report_date=annual_report_date,
            )
            if old is not None:
                stale[metric] = old
    return metrics, stale


def select_instant_metrics_at_date(
    facts: dict,
    *,
    period_end: date,
    as_of: datetime,
    forms: tuple[str, ...] = ("10-K", "20-F", "40-F"),
    reporting_currency: str = "USD",
) -> dict:
    """Select instant metrics at exactly ``period_end`` (annual forms plus interim comparatives).

    Used to recover a historical balance-sheet snapshot (for example the annual
    comparative column in a later 10-Q) after conflict checks: within a tag the
    latest-filed record for that exact date wins (restatement), tag priority breaks
    ties across candidate tags, and records filed/ended after as_of are excluded.
    Metrics with no exact-date fact are omitted, never filled from another date.
    """
    local_unit = reporting_currency.upper()
    as_of_date = as_of.date()
    instant_forms = _forms_for_kind("instant", forms)
    selected_metrics: dict = {}
    all_tags = {**METRIC_TAGS, **CONTEXT_METRIC_TAGS}
    for metric, candidates in all_tags.items():
        if _metric_kind(metric) != "instant":
            continue
        unit = "shares" if metric in SHARE_COUNT_METRICS else local_unit
        best = None
        for candidate_index, (taxonomy, tag) in enumerate(candidates):
            for record in _raw_fact_records(facts, taxonomy, tag, unit):
                eligible, _fresh = _eligible_record(
                    record, forms=instant_forms, as_of_date=as_of_date, kind="instant", report_date=period_end
                )
                if not eligible or str(record["end"]) != period_end.isoformat():
                    continue
                key = (date.fromisoformat(str(record["filed"])), -candidate_index, str(record.get("accn") or ""))
                if best is None or key > best[0]:
                    best = (key, taxonomy, tag, record, candidate_index)
        if best is None:
            continue
        _key, taxonomy, tag, record, candidate_index = best
        selected_metrics[metric] = {
            "metric": tag,
            "taxonomy": taxonomy,
            "original_tag": f"{taxonomy}:{tag}",
            "raw_value": float(record["val"]),
            "value_m": _to_millions(record, local_unit, "instant"),
            "unit": record.get("unit"),
            "period_end": str(record["end"]),
            "period_start": None,
            "duration_days": None,
            "filed": str(record["filed"]),
            "form": record.get("form"),
            "accession": record.get("accn"),
            "priority_index": candidate_index,
            "freshness": "exact_date_comparative_instant" if str(record.get("form") or "") not in forms else "current_annual_period",
        }
    return selected_metrics


def select_corroborated_flow_metric(
    facts: dict,
    metric: str,
    *,
    corroboration: dict,
    as_of: datetime,
    local_unit: str,
    forms: tuple[str, ...] = ("10-K", "20-F", "40-F"),
) -> dict | None:
    """Recover a suspicious-duration annual flow tag corroborated by an audited statement.

    The annual-duration check is not relaxed globally: a fact is accepted only when
    (1) it ends exactly on the corroborated annual period_end, was filed in an annual
    form on/before as_of, (2) its XBRL duration is outside the normal 300-400 day
    annual window, and (3) its value matches the independently extracted audited
    statement value within rounding tolerance. Uncorroborated or conflicting matches
    return None and the metric stays missing/stale.
    """
    candidates = METRIC_TAGS.get(metric) or CONTEXT_METRIC_TAGS.get(metric)
    if not candidates:
        return None
    period_end_text = str(corroboration.get("period_end") or "")
    corroborated_value = corroboration.get("value_m")
    if not period_end_text or corroborated_value is None:
        return None
    try:
        period_end = date.fromisoformat(period_end_text)
        corroborated_value = float(corroborated_value)
    except (TypeError, ValueError):
        return None
    as_of_date = as_of.date()
    unit = "shares" if metric in SHARE_COUNT_METRICS else local_unit.upper()
    tolerance = max(1.0, 0.001 * abs(corroborated_value))
    matches = []
    for candidate_index, (taxonomy, tag) in enumerate(candidates):
        for record in _raw_fact_records(facts, taxonomy, tag, unit):
            if str(record.get("form") or "") not in forms or str(record.get("end") or "") != period_end.isoformat():
                continue
            if not record.get("start"):
                continue
            try:
                filed_date = date.fromisoformat(str(record["filed"]))
                start_date = date.fromisoformat(str(record["start"]))
            except ValueError:
                continue
            if filed_date > as_of_date or period_end > as_of_date:
                continue
            duration_days = (period_end - start_date).days
            if 300 <= duration_days <= 400:
                continue  # normal annual duration: the standard selector owns this fact
            value_m = _to_millions(record, local_unit, "flow")
            if abs(value_m - corroborated_value) > tolerance:
                continue
            matches.append((candidate_index, taxonomy, tag, record, duration_days, value_m))
    if not matches:
        return None
    best_index = min(row[0] for row in matches)
    pool = sorted(
        (row for row in matches if row[0] == best_index),
        key=lambda row: (str(row[3].get("filed") or ""), str(row[3].get("accn") or "")),
    )
    candidate_index, taxonomy, tag, record, duration_days, value_m = pool[-1]
    return {
        "metric": tag,
        "taxonomy": taxonomy,
        "original_tag": f"{taxonomy}:{tag}",
        "raw_value": float(record["val"]),
        "value_m": value_m,
        "unit": record.get("unit"),
        "period_end": str(record["end"]),
        "period_start": str(record.get("start")),
        "duration_days": duration_days,
        "filed": str(record["filed"]),
        "form": record.get("form"),
        "accession": record.get("accn"),
        "priority_index": candidate_index,
        "freshness": "corroborated_annual_duration",
        "corroboration": {
            "value_m": corroborated_value,
            "period_end": period_end.isoformat(),
            "locator": corroboration.get("locator"),
            "row_label": corroboration.get("row_label"),
            "source": corroboration.get("source") or "audited_statement_table",
        },
    }


def classify_metric_completeness(missing_metrics, stale_metrics) -> dict:
    """Split missing/stale valuation metrics into required core groups vs optional fields.

    Required groups describe inputs the valuation/forecast model actually needs (with alternatives
    such as diluted shares vs shares outstanding). Optional metrics cover archetype- or
    standard-specific fields (content assets, finance/IFRS leases, inventory, periodic interest
    splits); their absence is reported but should not dominate data-quality confidence.
    """
    missing_set = {str(item) for item in (missing_metrics or [])}
    required_members = {metric for group in REQUIRED_METRIC_GROUPS for metric in group}
    missing_required_groups = ["/".join(group) for group in REQUIRED_METRIC_GROUPS if all(metric in missing_set for metric in group)]
    missing_optional = sorted(metric for metric in missing_set if metric not in required_members)
    stale_set = set((stale_metrics or {}).keys()) if isinstance(stale_metrics, dict) else {str(item) for item in (stale_metrics or [])}
    stale_required = sorted(metric for metric in stale_set if metric in required_members)
    stale_optional = sorted(metric for metric in stale_set if metric not in required_members)
    return {
        "missing_required_metrics": missing_required_groups,
        "missing_optional_metrics": missing_optional,
        "missing_required_metric_count": len(missing_required_groups),
        "missing_optional_metric_count": len(missing_optional),
        "stale_required_metrics": stale_required,
        "stale_optional_metrics": stale_optional,
        "stale_required_metric_count": len(stale_required),
        "stale_optional_metric_count": len(stale_optional),
    }


def infer_reporting_currency(facts: dict) -> str | None:
    """Infer reporting currency from recent annual revenue/assets units in companyfacts."""
    preferred_tags = [
        ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"),
        ("us-gaap", "Revenues"),
        ("ifrs-full", "Revenue"),
        ("us-gaap", "Assets"),
        ("ifrs-full", "Assets"),
    ]
    found = []
    for taxonomy, tag in preferred_tags:
        for record in _raw_fact_records(facts, taxonomy, tag, None):
            unit = str(record.get("unit") or "")
            if len(unit) == 3 and unit.isalpha():
                found.append((str(record.get("end") or ""), unit))
    if not found:
        return None
    found.sort(reverse=True)
    return found[0][1]


def _same_period(first: dict, second: dict, *, flow: bool = False) -> bool:
    """Exact-date guard: components may only be summed on one coherent snapshot/period."""
    if not first or not second:
        return False
    if not first.get("period_end") or first.get("period_end") != second.get("period_end"):
        return False
    if flow and first.get("period_start") and second.get("period_start"):
        return first["period_start"] == second["period_start"]
    return True


_NONCURRENT_ONLY_DEBT_TAGS = {"LongTermDebtNoncurrent", "LongtermBorrowings"}


def _combine_debt(metrics: dict, guards: list | None = None) -> dict | None:
    """Promote debt to a current total only from a complete, same-date snapshot.

    Fail-closed contract:
    - an explicit consolidated total tag, or a noncurrent-only tag completed by its
      current portion (plus short-term borrowings when reported), is promoted only
      when every observed debt component sits at the most recent verified debt
      balance-sheet date (the snapshot = max period_end across debt rows);
    - a noncurrent-only tag without its same-date current portion is partial and
      is never promoted (e.g. Sep noncurrent 0 + Jun current 900 is not zero debt);
    - short-term borrowings / current portion alone are components, never a total.

    Returns partial-claim evidence when promotion is refused, else None. On refusal
    the total_debt candidate is removed from ``metrics`` so no stale/partial value
    can surface as a current claim downstream.
    """
    total = metrics.get("total_debt")
    borrowings = metrics.get("short_term_borrowings")
    current_portion = metrics.get("short_term_debt")
    rows = {
        key: row
        for key, row in (("total_debt", total), ("short_term_borrowings", borrowings), ("short_term_debt", current_portion))
        if row
    }
    if not rows:
        return None
    period_ends = [str(row.get("period_end") or "") for row in rows.values()]
    snapshot = max(period_ends) if period_ends else ""
    component_rows = [
        {"tag": row.get("original_tag"), "value_m": row.get("value_m"), "period_end": row.get("period_end")}
        for row in rows.values()
    ]

    def _refuse(reason: str) -> dict:
        if guards is not None:
            guards.append(
                {
                    "combination": "total_debt",
                    "reason": reason,
                    "components": [row.get("tag") for row in component_rows],
                    "period_ends": [row.get("period_end") for row in component_rows],
                    "snapshot_period_end": snapshot or None,
                }
            )
        metrics.pop("total_debt", None)
        all_zero = all(float(row.get("value_m") or 0.0) == 0.0 for row in component_rows)
        status = "scoped_zero_unresolved" if total is None and all_zero else "partial_component_unresolved"
        components_text = ", ".join(
            "{}={}@{}".format(row.get("tag"), row.get("value_m"), row.get("period_end")) for row in component_rows
        )
        return {
            "status": status,
            "value_m": None,
            "basis": (
                "total debt not promoted: no explicit consolidated total or complete same-date "
                f"nonoverlapping components at the most recent verified debt balance sheet ({snapshot or 'unknown'}); "
                f"observed components: {components_text}. "
                "Partial or older components are not a current total-debt claim."
            ),
            "components": component_rows,
            "period_ends": [row.get("period_end") for row in component_rows],
            "snapshot_period_end": snapshot or None,
            "reason": reason,
        }

    if total is None:
        return _refuse("no_consolidated_total_partial_components_only")
    if total.get("metric") in _NONCURRENT_ONLY_DEBT_TAGS and any(
        str(row.get("period_end") or "") != snapshot for row in rows.values()
    ):
        # Component-derived totals require every observed component at the snapshot:
        # an older component cannot certify completeness at the latest balance sheet.
        return _refuse("debt_components_not_at_latest_balance_sheet_snapshot")
    if total.get("metric") in _NONCURRENT_ONLY_DEBT_TAGS:
        # Noncurrent-only tag is a component: complete only with its same-date current
        # portion. Short-term borrowings, when reported, must share the snapshot date
        # (checked above) and are then additive (separate balance-sheet line).
        if current_portion is None:
            return _refuse("noncurrent_only_debt_without_same_date_current_portion")
        components = [
            {"tag": total["original_tag"], "value_m": total["value_m"]},
            {"tag": current_portion["original_tag"], "value_m": current_portion["value_m"]},
        ]
        total_value = float(total["value_m"]) + float(current_portion["value_m"])
        if borrowings:
            components.append({"tag": borrowings["original_tag"], "value_m": borrowings["value_m"]})
            total_value += float(borrowings["value_m"])
        total["value_m"] = total_value
        total["components"] = components
        return None
    # Explicit consolidated total (noncurrent-only tags excluded above): promotable
    # only at the most recent verified debt balance sheet (a newer component means
    # this total is stale for current-claim purposes). Never gross up with its
    # current portion (already included; adding would double count). Short-term
    # borrowings are a separate line: additive only at the same snapshot date;
    # an older borrowings row is excluded with a guard, not silently added.
    if str(total.get("period_end") or "") != snapshot:
        return _refuse("consolidated_total_not_at_latest_balance_sheet_snapshot")
    if borrowings and str(borrowings.get("period_end") or "") == snapshot:
        total["components"] = [
            {"tag": total["original_tag"], "value_m": total["value_m"]},
            {"tag": borrowings["original_tag"], "value_m": borrowings["value_m"]},
        ]
        total["value_m"] = float(total["value_m"]) + float(borrowings["value_m"])
    elif borrowings and guards is not None:
        guards.append(
            {
                "combination": "total_debt",
                "reason": "older_short_term_borrowings_excluded_not_at_snapshot",
                "components": [total.get("original_tag"), borrowings.get("original_tag")],
                "period_ends": [total.get("period_end"), borrowings.get("period_end")],
                "snapshot_period_end": snapshot or None,
            }
        )
    return None


def _combine_components(metrics: dict, total_key: str, current_key: str, noncurrent_key: str, label: str, guards: list | None = None) -> None:
    if total_key in metrics:
        return
    current = metrics.get(current_key)
    noncurrent = metrics.get(noncurrent_key)
    if current and noncurrent:
        if not _same_period(current, noncurrent):
            if guards is not None:
                guards.append(
                    {
                        "combination": total_key,
                        "reason": "period_mismatch_not_combined",
                        "components": [current.get("original_tag"), noncurrent.get("original_tag")],
                        "period_ends": [current.get("period_end"), noncurrent.get("period_end")],
                    }
                )
            return
        metrics[total_key] = {
            **current,
            "metric": label,
            "original_tag": f"{current['original_tag']}+{noncurrent['original_tag']}",
            "value_m": current["value_m"] + noncurrent["value_m"],
            "period_end": current["period_end"],
        }


def _combine_interest(metrics: dict, guards: list | None = None) -> None:
    if "interest_expense" in metrics:
        return
    long_term = metrics.get("interest_expense_long_term")
    short_term = metrics.get("interest_expense_short_term")
    if long_term and short_term:
        if not _same_period(long_term, short_term, flow=True):
            if guards is not None:
                guards.append(
                    {
                        "combination": "interest_expense",
                        "reason": "period_mismatch_not_combined",
                        "components": [long_term.get("original_tag"), short_term.get("original_tag")],
                        "period_ends": [long_term.get("period_end"), short_term.get("period_end")],
                    }
                )
            return
        metrics["interest_expense"] = {
            **long_term,
            "metric": "InterestExpenseLongTermDebt+InterestExpenseShortTermBorrowings",
            "original_tag": f"{long_term['original_tag']}+{short_term['original_tag']}",
            "value_m": long_term["value_m"] + short_term["value_m"],
            "period_end": long_term["period_end"],
        }
    elif long_term:
        metrics["interest_expense"] = long_term


def build_actuals_from_metrics(metrics: dict) -> dict:
    """Combine selected facts into valuation actuals, including capex, debt, leases and claim statuses."""
    metrics = {key: dict(value) for key, value in metrics.items()}
    combination_guards: list[dict] = []
    debt_partial_evidence = _combine_debt(metrics, combination_guards)
    direct_liabilities = "total_liabilities" in metrics
    _combine_components(metrics, "total_liabilities", "total_current_liabilities", "total_noncurrent_liabilities", "LiabilitiesCurrent+LiabilitiesNoncurrent", combination_guards)
    _combine_components(metrics, "operating_lease_liabilities", "operating_lease_current", "operating_lease_noncurrent", "OperatingLeaseLiability", combination_guards)
    _combine_components(metrics, "finance_lease_liabilities", "finance_lease_current", "finance_lease_noncurrent", "FinanceLeaseLiability", combination_guards)
    _combine_components(metrics, "lease_liabilities", "lease_current", "lease_noncurrent", "LeaseLiabilities", combination_guards)
    _combine_interest(metrics, combination_guards)
    if "depreciation_amortization" not in metrics:
        da_parts = [metrics[key] for key in ("depreciation_ppe", "depreciation_rou", "amortization_intangible") if key in metrics]
        if da_parts and all(_same_period(da_parts[0], part, flow=True) for part in da_parts[1:]):
            metrics["depreciation_amortization"] = {
                **da_parts[0],
                "metric": "D&A component sum",
                "original_tag": "+".join(part["original_tag"] for part in da_parts),
                "value_m": sum(part["value_m"] for part in da_parts),
                "period_end": da_parts[0]["period_end"],
            }
        elif len(da_parts) > 1:
            combination_guards.append(
                {
                    "combination": "depreciation_amortization",
                    "reason": "period_mismatch_not_combined",
                    "components": [part.get("original_tag") for part in da_parts],
                    "period_ends": [part.get("period_end") for part in da_parts],
                }
            )
    actuals = {}
    for metric, selected in metrics.items():
        if metric in COMPONENT_METRICS and metric not in {"capex", "capex_intangible"}:
            continue
        actuals[metric] = selected["value_m"]
    capex_rows = [metrics[key] for key in CAPEX_COMPONENTS if key in metrics]
    if capex_rows:
        actuals["capex_tangible"] = metrics.get("capex", {}).get("value_m")
        actuals["capex_intangible"] = metrics.get("capex_intangible", {}).get("value_m")
        actuals["capex"] = sum(row["value_m"] for row in capex_rows)
    uses_ifrs = any(row.get("taxonomy") == "ifrs-full" for row in metrics.values())
    actuals["reporting_standard"] = "IFRS" if uses_ifrs else "US_GAAP"
    derived_metrics: dict[str, str] = {}
    if "cash_and_equivalents" in actuals:
        cash_row = metrics.get("cash_and_equivalents") or {}
        sti_row = metrics.get("short_term_investments") or {}
        if actuals.get("short_term_investments") is not None and _same_period(cash_row, sti_row):
            actuals["cash_and_investments"] = actuals["cash_and_equivalents"] + actuals["short_term_investments"]
            actuals["cash_and_investments_basis"] = "derived_cash_plus_reported_short_term_investments"
            derived_metrics["cash_and_investments"] = "cash_and_equivalents + short_term_investments"
        elif actuals.get("short_term_investments") is not None:
            if cash_row and sti_row:
                combination_guards.append(
                    {
                        "combination": "cash_and_investments",
                        "reason": "period_mismatch_not_combined",
                        "components": [cash_row.get("original_tag"), sti_row.get("original_tag")],
                        "period_ends": [cash_row.get("period_end"), sti_row.get("period_end")],
                    }
                )
            actuals["cash_and_investments"] = actuals["cash_and_equivalents"]
            actuals["cash_and_investments_basis"] = "cash_only_short_term_investments_period_mismatch_unresolved"
            derived_metrics["cash_and_investments"] = "cash_only_short_term_investments_period_mismatch_unresolved"
        else:
            actuals["cash_and_investments"] = actuals["cash_and_equivalents"]
            actuals["cash_and_investments_basis"] = "cash_only_short_term_investments_unresolved"
            derived_metrics["cash_and_investments"] = "cash_only_short_term_investments_unresolved"
    pretax = actuals.get("pretax_income")
    if pretax and pretax > 0:
        if "cash_taxes_paid" in actuals:
            actuals["cash_tax_rate"] = actuals["cash_taxes_paid"] / pretax
        elif "income_tax_expense" in actuals:
            actuals["cash_tax_rate"] = actuals["income_tax_expense"] / pretax
    elif pretax and "income_tax_expense" in actuals:
        actuals["cash_tax_rate"] = 0.0
    if "diluted_shares" in metrics:
        actuals["diluted_shares"] = metrics["diluted_shares"]["value_m"]
        actuals["share_basis"] = "diluted_weighted_average"
    elif "shares_outstanding" in metrics:
        actuals["diluted_shares"] = metrics["shares_outstanding"]["value_m"]
        actuals["share_basis"] = "shares_outstanding_fallback"
    if "shares_outstanding" in metrics:
        actuals["shares_outstanding"] = metrics["shares_outstanding"]["value_m"]
    actuals.pop("short_term_debt", None)
    # Keep useful D&A components available to evidence-based diagnostics and economic validation
    # (they remain excluded from double-counted total D&A above).
    for component_key in ("amortization_intangible", "depreciation_ppe", "depreciation_rou"):
        component = metrics.get(component_key)
        if component is not None and component.get("value_m") is not None:
            actuals[component_key] = component["value_m"]
    if metrics.get("other_borrowings") is not None and metrics["other_borrowings"].get("value_m") is not None:
        # Scoped component only: exposed for corroboration, never added to total debt
        # here (its coverage relative to other debt tags is not established by the tag).
        actuals["other_borrowings"] = metrics["other_borrowings"]["value_m"]
    # Supplemental accounting-identity derivations from context facts (only when components exist
    # at the exact same period; mixed-date arithmetic would silently manufacture totals).
    if (
        actuals.get("goodwill_and_intangibles") is None
        and actuals.get("goodwill") is not None
        and actuals.get("intangible_assets_net") is not None
        and _same_period(metrics.get("goodwill") or {}, metrics.get("intangible_assets_net") or {})
    ):
        actuals["goodwill_and_intangibles"] = float(actuals["goodwill"]) + float(actuals["intangible_assets_net"])
        derived_metrics["goodwill_and_intangibles"] = "goodwill + intangible_assets_net"
    if (
        actuals.get("working_capital") is None
        and actuals.get("current_assets") is not None
        and actuals.get("current_liabilities") is not None
        and _same_period(metrics.get("current_assets") or {}, metrics.get("current_liabilities") or {})
    ):
        actuals["working_capital"] = float(actuals["current_assets"]) - float(actuals["current_liabilities"])
        derived_metrics["working_capital"] = "current_assets - current_liabilities"
    if (
        actuals.get("cogs") is None
        and actuals.get("gross_profit") is not None
        and actuals.get("revenue") is not None
        and _same_period(metrics.get("gross_profit") or {}, metrics.get("revenue") or {}, flow=True)
    ):
        actuals["cogs"] = float(actuals["revenue"]) - float(actuals["gross_profit"])
        derived_metrics["cogs"] = "revenue - gross_profit"
    if (
        actuals.get("sga") is None
        and actuals.get("selling_marketing") is not None
        and actuals.get("general_administrative") is not None
        and _same_period(metrics.get("selling_marketing") or {}, metrics.get("general_administrative") or {}, flow=True)
    ):
        actuals["sga"] = float(actuals["selling_marketing"]) + float(actuals["general_administrative"])
        derived_metrics["sga"] = "selling_marketing + general_administrative"
    total_tag = metrics.get("total_debt", {}).get("metric", "")
    debt_and_leases = metrics.get("debt_and_capital_leases")
    finance_lease = actuals.get("finance_lease_liabilities")
    includes_finance_lease = "CapitalLeaseObligations" in total_tag
    if (
        not includes_finance_lease
        and finance_lease
        and debt_and_leases
        and _same_period(metrics.get("total_debt") or {}, debt_and_leases)
        and total_tag == "LongTermDebt"
        and abs((actuals.get("total_debt", 0.0) - finance_lease) - debt_and_leases["value_m"]) <= max(15.0, 0.02 * debt_and_leases["value_m"])
    ):
        includes_finance_lease = True
    actuals["debt_includes_finance_leases"] = includes_finance_lease
    actuals["lease_policy"] = "IFRS16_lease_liability_debt" if uses_ifrs else "US_GAAP_operating_expense_finance_lease_debt"
    if direct_liabilities:
        actuals["liability_reconciliation_basis"] = "direct_reported_liabilities"
    elif "total_liabilities" in metrics:
        actuals["liability_reconciliation_basis"] = "independent_component_reconstruction"
        actuals["total_liabilities_components"] = {
            "total_current_liabilities": actuals.get("total_current_liabilities"),
            "total_noncurrent_liabilities": actuals.get("total_noncurrent_liabilities"),
            "components": [
                metrics.get("total_current_liabilities", {}).get("original_tag"),
                metrics.get("total_noncurrent_liabilities", {}).get("original_tag"),
            ],
        }

    claim_evidence = {}
    # Minority interest: recover from independently reported total-equity and parent-equity subtotals.
    if (
        actuals.get("minority_interest") is None
        and actuals.get("equity_including_nci") is not None
        and actuals.get("stockholders_equity") is not None
        and _same_period(metrics.get("equity_including_nci") or {}, metrics.get("stockholders_equity") or {})
    ):
        equity_source = str(metrics.get("stockholders_equity", {}).get("metric") or "")
        total_incl_sources = {"StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", "Equity"}
        if equity_source not in total_incl_sources:
            difference = float(actuals["equity_including_nci"]) - float(actuals["stockholders_equity"])
            tolerance = max(1.0, 0.001 * max(abs(float(actuals["equity_including_nci"])), abs(float(actuals["stockholders_equity"]))))
            if abs(difference) <= tolerance:
                actuals["minority_interest"] = 0.0
                claim_evidence["minority_interest"] = {
                    "status": "explicitly_zero",
                    "value_m": 0.0,
                    "basis": "reported parent equity equals reported total equity including noncontrolling interests",
                    "components": [metrics.get("stockholders_equity", {}).get("original_tag"), metrics.get("equity_including_nci", {}).get("original_tag")],
                }
            elif difference > 0:
                actuals["minority_interest"] = difference
                claim_evidence["minority_interest"] = {
                    "status": "independently_derived",
                    "value_m": difference,
                    "basis": "reported total equity including NCI minus reported parent equity",
                    "components": [metrics.get("equity_including_nci", {}).get("original_tag"), metrics.get("stockholders_equity", {}).get("original_tag")],
                }
            else:
                claim_evidence["minority_interest"] = {
                    "status": "conflicting",
                    "value_m": None,
                    "basis": "reported total equity including NCI is below parent equity",
                    "components": [metrics.get("equity_including_nci", {}).get("original_tag"), metrics.get("stockholders_equity", {}).get("original_tag")],
                }
    # Preferred stock: explicit unissued/outstanding zero from share-count facts.
    if actuals.get("preferred_stock") is None:
        outstanding_metric = metrics.get("preferred_stock_shares_outstanding") or metrics.get("preferred_stock_shares_issued")
        authorized_metric = metrics.get("preferred_stock_shares_authorized")
        if outstanding_metric is not None:
            shares_value = float(outstanding_metric.get("value_m") or 0.0)
            if shares_value == 0.0:
                actuals["preferred_stock"] = 0.0
                claim_evidence["preferred_stock"] = {
                    "status": "explicitly_zero",
                    "value_m": 0.0,
                    "shares_outstanding": 0.0,
                    "shares_authorized": float(authorized_metric.get("value_m")) if authorized_metric else None,
                    "basis": "reported preferred shares issued/outstanding equal zero; authorized but unissued preferred shares create no financial obligation",
                    "source_tag": outstanding_metric.get("original_tag"),
                }
            else:
                claim_evidence["preferred_stock"] = {
                    "status": "missing_and_unresolved",
                    "value_m": None,
                    "shares_outstanding": shares_value,
                    "shares_authorized": float(authorized_metric.get("value_m")) if authorized_metric else None,
                    "basis": "preferred shares are outstanding but no carrying value was extracted; economic claim unresolved",
                    "source_tag": outstanding_metric.get("original_tag"),
                }
        elif authorized_metric is not None and float(authorized_metric.get("value_m") or 0.0) > 0:
            claim_evidence["preferred_stock"] = {
                "status": "missing_and_unresolved",
                "value_m": None,
                "shares_authorized": float(authorized_metric.get("value_m")),
                "basis": "preferred shares are authorized but issued/outstanding status was not disclosed in selected facts",
                "source_tag": authorized_metric.get("original_tag"),
            }

    # Scoped borrowing zeros: an explicit zero on OtherBorrowings / ShortTermBorrowings /
    # the current portion covers only that component's scope. It never proves total
    # funded debt is zero without corroboration (see financial_reconciliation).
    if metrics.get("other_borrowings") is not None:
        other_row = metrics["other_borrowings"]
        other_value = float(other_row.get("value_m") or 0.0)
        claim_evidence["other_borrowings"] = {
            "status": (
                "scoped_zero_unresolved"
                if other_value == 0.0 and actuals.get("total_debt") is None
                else ("scoped_component_not_added_to_total_debt" if actuals.get("total_debt") is not None else "scoped_component_unresolved")
            ),
            "value_m": other_value,
            "basis": (
                "OtherBorrowings is a scoped borrowing component; its value is not added to total debt "
                "and a zero alone does not establish that total funded debt is zero"
            ),
            "source_tag": other_row.get("original_tag"),
            "period_end": other_row.get("period_end"),
        }
    if actuals.get("total_debt") is None and debt_partial_evidence is not None:
        claim_evidence["total_debt"] = debt_partial_evidence
    if actuals.get("total_debt") is None and "total_debt" not in claim_evidence:
        scoped_zero_rows = [
            metrics[key]
            for key in ("other_borrowings", "short_term_borrowings", "short_term_debt")
            if metrics.get(key) is not None and float(metrics[key].get("value_m") or 0.0) == 0.0
        ]
        if scoped_zero_rows:
            claim_evidence["total_debt"] = {
                "status": "scoped_zero_unresolved",
                "value_m": None,
                "basis": (
                    "only scoped borrowing components explicitly report zero "
                    f"({', '.join(str(row.get('original_tag')) for row in scoped_zero_rows)}); "
                    "no total-debt candidate was observed, so total funded debt remains unresolved "
                    "until corroborated (e.g. filing-text no-borrowings disclosure at a compatible date)"
                ),
                "components": [row.get("original_tag") for row in scoped_zero_rows],
                "period_ends": [row.get("period_end") for row in scoped_zero_rows],
            }

    def _status(key: str) -> str:
        if key in claim_evidence and claim_evidence[key].get("status"):
            return str(claim_evidence[key]["status"])
        if key not in actuals or actuals.get(key) is None:
            return "missing_unresolved"
        return "verified" if float(actuals[key]) != 0 else "verified_zero"

    actuals["claim_statuses"] = {
        "cash_and_equivalents": _status("cash_and_equivalents"),
        "short_term_investments": _status("short_term_investments"),
        "total_debt": _status("total_debt"),
        "operating_lease_liabilities": _status("operating_lease_liabilities"),
        "finance_lease_liabilities": _status("finance_lease_liabilities"),
        "lease_liabilities": _status("lease_liabilities"),
        "minority_interest": _status("minority_interest"),
        "preferred_stock": _status("preferred_stock"),
        "other_borrowings": _status("other_borrowings"),
        "nonoperating_assets": "unavailable_assumed_zero",
        "other_claims": "unavailable_assumed_zero",
    }
    if claim_evidence:
        actuals["claim_evidence"] = claim_evidence
    if derived_metrics:
        actuals.setdefault("derived_metrics", {}).update(derived_metrics)
    if combination_guards:
        actuals["period_combination_guards"] = combination_guards
    return actuals


def extract_sec_company_inputs(
    *,
    company_id: str,
    ticker: str,
    cik: str,
    reporting_currency: str,
    as_of: datetime,
    http: CachedHttpClient,
    forms: tuple[str, ...] = ("10-K", "20-F", "40-F"),
) -> dict:
    """Fetch SEC facts/submissions and select current annual valuation inputs with provenance."""
    sec = SecEdgarClient(http)
    facts, facts_response = sec.fetch_companyfacts(cik)
    submissions, submissions_response = sec.fetch_submissions(cik)
    snapshot = SecCompanySnapshot({"cik": cik, "submissions": submissions, "companyfacts": facts})
    annual = snapshot.latest_filing(as_of, forms=forms)
    if annual is None:
        raise EvidenceError(f"no annual filing found for {ticker} CIK {cik} before {as_of.isoformat()}")
    report_date = annual.report_date if isinstance(annual.report_date, date) else date.fromisoformat(str(annual.report_date))
    metrics, stale = select_valuation_metrics(
        facts,
        annual_report_date=report_date,
        as_of=as_of,
        forms=forms,
        reporting_currency=reporting_currency,
    )
    context_metrics, context_stale = select_context_metrics(
        facts,
        annual_report_date=report_date,
        as_of=as_of,
        forms=forms,
        reporting_currency=reporting_currency,
    )
    merged_metrics = {**metrics, **context_metrics}
    actuals = build_actuals_from_metrics(merged_metrics)
    missing_valuation = sorted(set(METRIC_TAGS) - set(metrics))
    completeness = classify_metric_completeness(missing_valuation, stale)
    instant_period_ends = {
        metric: row.get("period_end")
        for metric, row in merged_metrics.items()
        if _metric_kind(metric) == "instant" and row.get("period_end")
    }
    balance_snapshot = {
        "basis": "latest_instant_facts_as_of_independent_of_annual_flow_anchor",
        "annual_report_date": report_date.isoformat(),
        "latest_balance_period_end": max(instant_period_ends.values()) if instant_period_ends else None,
        "metric_period_ends": instant_period_ends,
        "as_of": as_of.date().isoformat(),
    }
    return {
        "company_id": company_id,
        "ticker": ticker,
        "cik": cik,
        "entity_name": snapshot.entity_name,
        "reporting_currency": reporting_currency,
        "unit": f"{reporting_currency}_m",
        "annual_filing": annual.to_dict(),
        "balance_snapshot": balance_snapshot,
        "actuals": actuals,
        "facts": merged_metrics,
        "missing_metrics": missing_valuation,
        **completeness,
        "context_stale_metrics": context_stale,
        "stale_metrics": stale,
        "source_urls": {
            "companyfacts": sanitize_url(facts_response.url),
            "submissions": sanitize_url(submissions_response.url),
        },
        "source_digests": {
            "companyfacts_sha256": facts_response.sha256,
            "submissions_sha256": submissions_response.sha256,
        },
        "retrieved_at": max(facts_response.retrieved_at, submissions_response.retrieved_at).isoformat().replace("+00:00", "Z"),
        "notes": (
            "Annual flow facts selected from companyfacts by annual duration (~300-400 days) ending near "
            "the latest annual filing; instant (balance-sheet) facts independently select the most recent "
            "verified snapshot filed/ended on or before as_of (annual or interim forms, including exact-date "
            "comparatives). Future filings never leak into a historical run. Obsolete preferred tags are "
            "rejected when stale; stale candidates are reported in stale_metrics. Component sums require "
            "exact-date coherence. Capex combines PP&E/product assets with capitalised intangibles/software "
            "outflows. Values converted to reporting-currency millions; shares in millions."
        ),
    }


def fetch_market_snapshot(
    ticker: str,
    *,
    http: CachedHttpClient,
    currency: str = "USD",
) -> dict:
    """Fetch profile/price/market cap from configured FMP provider."""
    fmp = FmpClient(http, env("FMP_API_KEY"))
    profile = fmp.profile(ticker)
    if profile.get("price") is None:
        raise ProviderError(f"FMP profile missing price for {ticker}")
    return {
        "ticker": ticker,
        "company_name": profile.get("company_name"),
        "price": float(profile["price"]),
        "price_currency": profile.get("currency"),
        "market_cap": float(profile["market_cap"]) if profile.get("market_cap") is not None else None,
        "cik": profile.get("cik"),
        "exchange": profile.get("exchange"),
        "industry": profile.get("industry"),
        "sector": profile.get("sector"),
        "country": profile.get("country"),
        "description": profile.get("description"),
        "employees": profile.get("employees"),
        "beta": float(profile["beta"]) if profile.get("beta") is not None else None,
        "currency": currency,
        "source_url": sanitize_url(profile.get("source_url", "")),
        "retrieved_at": profile.get("retrieved_at"),
        "sha256": profile.get("sha256"),
        "provider": "FMP",
    }



def extract_annual_history(
    facts: dict,
    *,
    as_of: datetime,
    forms: tuple[str, ...] = ("10-K", "20-F", "40-F"),
    reporting_currency: str = "USD",
    max_years: int = 5,
) -> list[dict]:
    """Extract up to five statement-based annual observations per metric from companyfacts.

    Filing cover pages carry share counts dated weeks after the fiscal year-end. Those cover
    records must not create sparse pseudo-periods that displace fiscal years; share counts are
    attached to the nearest preceding statement period instead. Periods without any core
    statement fact (revenue or total assets) are ignored.
    """
    local_unit = reporting_currency.upper()
    by_period: dict[str, dict] = {}
    cover_only_metrics = {
        "shares_outstanding",
        "preferred_stock_shares_authorized",
        "preferred_stock_shares_issued",
        "preferred_stock_shares_outstanding",
    }
    skipped_metrics = {
        "operating_lease_current",
        "operating_lease_noncurrent",
        "finance_lease_current",
        "finance_lease_noncurrent",
        "lease_current",
        "lease_noncurrent",
        "interest_expense_long_term",
        "interest_expense_short_term",
        "debt_and_capital_leases",
    }
    all_tags = {**METRIC_TAGS, **CONTEXT_METRIC_TAGS}
    cover_records: dict[str, list[dict]] = {}
    for metric, candidates in all_tags.items():
        if metric in skipped_metrics:
            continue
        if metric in cover_only_metrics:
            for candidate_index, (taxonomy, tag) in enumerate(candidates):
                for record in _raw_fact_records(facts, taxonomy, tag, "shares"):
                    eligible, _fresh = _eligible_record(record, forms=forms, as_of_date=as_of.date(), kind="instant", report_date=None)
                    if not eligible:
                        continue
                    try:
                        end = str(record["end"])
                        filed = str(record["filed"])
                    except KeyError:
                        continue
                    cover_records.setdefault(metric, []).append(
                        {"end": end, "filed": filed, "tag": f"{taxonomy}:{tag}", "priority": -candidate_index, "record": record}
                    )
            continue
        kind = _metric_kind(metric)
        unit = "shares" if metric in SHARE_COUNT_METRICS else local_unit
        for candidate_index, (taxonomy, tag) in enumerate(candidates):
            for record in _raw_fact_records(facts, taxonomy, tag, unit):
                eligible, _fresh = _eligible_record(record, forms=forms, as_of_date=as_of.date(), kind=kind, report_date=None)
                if not eligible:
                    continue
                try:
                    period_end = str(record["end"])
                    filed = str(record["filed"])
                except KeyError:
                    continue
                row = by_period.setdefault(period_end, {"period_end": period_end, "metrics": {}, "sources": {}})
                existing = row["metrics"].get(metric)
                key = (filed, -candidate_index)
                if existing is None or key > existing["_key"]:
                    row["metrics"][metric] = {
                        "value": _to_millions(record, local_unit, kind),
                        "tag": f"{taxonomy}:{tag}",
                        "filed": filed,
                        "_key": key,
                    }
    # Keep statement periods only: cover-page rows and sparse stray facts never become fiscal years.
    statement_periods = [
        period_end
        for period_end, row in by_period.items()
        if row["metrics"].get("revenue") is not None or row["metrics"].get("total_assets") is not None or len(row["metrics"]) >= 3
    ]
    periods = sorted(statement_periods, reverse=True)[:max_years]
    # Attach cover-page share counts to the nearest preceding fiscal period (up to 120 days after).
    if periods:
        from datetime import date as _date
        selected_dates = sorted((_date.fromisoformat(period), period) for period in periods)
        for metric, records in cover_records.items():
            best_by_period: dict[str, dict] = {}
            for record in records:
                try:
                    record_date = _date.fromisoformat(record["end"])
                except ValueError:
                    continue
                candidates = [(period_date, period) for period_date, period in selected_dates if period_date <= record_date and (record_date - period_date).days <= 120]
                if not candidates:
                    continue
                _period_date, period = candidates[-1]
                key = (record["filed"], record["priority"])
                existing = best_by_period.get(period)
                if existing is None or key > existing[0]:
                    best_by_period[period] = (key, record)
            for period, (_key, record) in best_by_period.items():
                row = by_period[period]
                record_obj = record["record"]
                row["metrics"][metric] = {
                    "value": _to_millions(record_obj, local_unit, "instant"),
                    "tag": record["tag"],
                    "filed": record["filed"],
                    "_key": (_key[0], _key[1]),
                }
    history = []
    for period_end in sorted(periods):
        row = by_period[period_end]
        history.append(
            {
                "period_end": period_end,
                "metrics": {metric: data["value"] for metric, data in row["metrics"].items()},
                "sources": {metric: {"tag": data["tag"], "filed": data["filed"]} for metric, data in row["metrics"].items()},
            }
        )
    return history
