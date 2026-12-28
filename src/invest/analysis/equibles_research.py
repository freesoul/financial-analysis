"""Equibles Plus research normalizations (deterministic, offline-safe).

This module extends the original Equibles normalization in
:mod:`invest.analysis.equibles` with the additional evidence families described
in ``docs/equibles_plus_plan.md``: period financial statements used only to fill
canonical gaps, non-GAAP reconciliations, an extended debt profile, ATM
programs, governance supplements, IR news, earnings briefs, a deterministic
what-changed summary, and a capital-allocation augmentation.

Every normalizer here is pure and deterministic: point-in-time cutoffs are
enforced, explicit zeros are distinguished from missing data, authorizations
are never reported as executions, and disagreements with authoritative
canonical values are preserved as conflicts instead of overwriting them.
No HTTP transport, quota, forecasting or valuation logic lives here.
"""

from __future__ import annotations

import contextlib
import hashlib
import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

from .support import values_close

# --------------------------------------------------------------------------
# Small shared helpers (kept local so this module never imports its caller
# ``invest.analysis.equibles`` at module load time).
# --------------------------------------------------------------------------


def _clean_date(value: Any) -> date | None:
    if not value:
        return None
    text = str(value).strip()
    try:
        if "T" in text:
            return datetime.fromisoformat(text).date()
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _clean_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    if not value:
        return None
    text = str(value).strip()
    try:
        parsed = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
    except ValueError:
        parsed_date = _clean_date(text)
        return datetime(parsed_date.year, parsed_date.month, parsed_date.day, tzinfo=UTC) if parsed_date else None
    return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _as_of_date(as_of: datetime | date | str | None) -> date:
    if isinstance(as_of, datetime):
        return as_of.astimezone(UTC).date()
    if isinstance(as_of, date):
        return as_of
    parsed = _clean_date(as_of)
    return parsed or datetime.now(UTC).date()


def _as_of_datetime(as_of: datetime | date | str | None) -> datetime:
    if isinstance(as_of, datetime):
        return as_of.astimezone(UTC) if as_of.tzinfo else as_of.replace(tzinfo=UTC)
    parsed = _clean_date(as_of) or datetime.now(UTC).date()
    return datetime(parsed.year, parsed.month, parsed.day, tzinfo=UTC)


def _num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "")
    if not text or text.lower() in {"none", "null", "n/a", "-"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _pick(row: dict, *names: str) -> Any:
    for name in names:
        if isinstance(row, dict) and row.get(name) is not None:
            return row.get(name)
    return None


def _evidence_id(*parts: Any) -> str:
    digest = hashlib.sha256("|".join(str(part) for part in parts).encode("utf-8")).hexdigest()[:16]
    return f"equ-{digest}"


def _close(left: float, right: float) -> bool:
    return values_close(left, right, abs_tol=0.5, rel_tol=0.005, floor=1.0)


def _currency_from_unit(unit: Any) -> str | None:
    text = str(unit or "").strip().upper()
    if not text:
        return None
    head = re.split(r"[\s/]", text, maxsplit=1)[0].strip()
    if re.fullmatch(r"[A-Z]{3}", head):
        return head
    return None


def _reporting_currency(package: dict) -> tuple[str | None, bool, dict[str, Any]]:
    """Resolve (currency, inconsistent, contexts) exactly as the facts merger does."""
    inputs = package.get("company_inputs") if isinstance(package.get("company_inputs"), dict) else {}
    package_currency = str(package.get("reporting_currency") or "").upper() or None
    inputs_currency = str(inputs.get("reporting_currency") or "").upper() or None
    unit_text = str(inputs.get("unit") or "").strip().upper()
    unit_currency = unit_text[:3] if re.fullmatch(r"[A-Z]{3}_M", unit_text) else None
    inconsistent = len({c for c in (package_currency, inputs_currency, unit_currency) if c}) > 1
    currency = inputs_currency or unit_currency or package_currency
    return currency, inconsistent, {
        "package_reporting_currency": package_currency,
        "canonical_inputs_currency": currency,
        "unit_currency": unit_currency,
    }


def _truncate(text: Any, limit: int = 500) -> str | None:
    value = str(text or "").strip()
    if not value:
        return None
    return value if len(value) <= limit else value[: limit - 3].rstrip() + "..."


# --------------------------------------------------------------------------
# 2) Period financial statements: fill canonical gaps only.
# --------------------------------------------------------------------------

_BALANCE_MAP = {
    "cash and cash equivalents": "cash_and_equivalents",
    "short term investments": "short_term_investments",
    "total assets": "total_assets",
    "total liabilities": "total_liabilities",
    "total stockholders equity": "stockholders_equity",
    "total shareholders equity": "stockholders_equity",
    "long term debt": "long_term_debt",
    "operating lease liabilities": "operating_lease_liabilities",
    "operating lease assets": "operating_lease_assets",
}

_INCOME_MAP = {
    "revenue": "revenue",
    "total revenue": "revenue",
    "net revenue": "revenue",
    "total net revenue": "revenue",
    "operating income": "operating_income",
    "operating income loss": "operating_income",
    "income from operations": "operating_income",
    "net income": "net_income",
    "net income loss": "net_income",
    "net earnings": "net_income",
}

_CASHFLOW_MAP = {
    "net cash provided by operating activities": "operating_cash_flow",
    "net cash from operating activities": "operating_cash_flow",
    "net cash provided by used in operating activities": "operating_cash_flow",
    "cash flow from operating activities": "operating_cash_flow",
    "net cash operating activities": "operating_cash_flow",
}

STATEMENT_GAP_METRICS: dict[str, tuple[str, ...]] = {
    "balance": (
        "cash_and_equivalents",
        "short_term_investments",
        "total_assets",
        "total_liabilities",
        "stockholders_equity",
        "long_term_debt",
        "operating_lease_liabilities",
        "operating_lease_assets",
        "preferred_stock",
        "minority_interest",
    ),
    "income": ("revenue", "operating_income", "net_income"),
    "cashflow": ("operating_cash_flow", "capex"),
}


def _norm_label(label: Any) -> str:
    text = str(label or "").lower().replace("&", " and ").replace("\u2019", "'").replace("\u2018", "'")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split()).strip()


def _statement_metric(label: Any, statement: str) -> str | None:
    norm = _norm_label(label)
    if not norm:
        return None
    if statement == "balance":
        if norm in _BALANCE_MAP:
            return _BALANCE_MAP[norm]
        if "preferred stock" in norm:
            return "preferred_stock"
        # Minority / noncontrolling interest is a balance-sheet equity component;
        # an income-statement "noncontrolling interest" attribution line is not.
        if "income" not in norm and re.search(r"\b(?:noncontrolling|non controlling|minority)\s+interests?\b", norm):
            return "minority_interest"
        return None
    if statement == "income":
        return _INCOME_MAP.get(norm)
    if statement == "cashflow":
        if norm in _CASHFLOW_MAP:
            return "operating_cash_flow"
        if "capital expenditures" in norm or norm in {"capital expenditure", "purchase of property and equipment"}:
            return "capex"
        return None
    return None


def statement_gap_metrics(package: dict) -> dict[str, list[str]]:
    """Return, per statement kind, canonical metrics still missing after facts merge."""
    inputs = package.get("company_inputs") if isinstance(package.get("company_inputs"), dict) else {}
    actuals = inputs.get("actuals") if isinstance(inputs.get("actuals"), dict) else {}
    gaps: dict[str, list[str]] = {}
    for statement, metrics in STATEMENT_GAP_METRICS.items():
        missing = [metric for metric in metrics if not isinstance(actuals.get(metric), (int, float)) or isinstance(actuals.get(metric), bool)]
        gaps[statement] = missing
    return gaps


def _statement_scale(value: float, unit: Any) -> tuple[float, float]:
    text = str(unit or "").lower()
    if "billion" in text:
        return value * 1000.0, 1000.0
    if "million" in text:
        return value, 1.0
    if "thousand" in text:
        return value / 1000.0, 0.001
    return value / 1e6, 1e-6


def merge_equibles_statement(
    package: dict,
    payload: dict,
    provenance: dict,
    *,
    statement: str = "balance",
    as_of: datetime | date | str | None = None,
) -> dict:
    """Merge one Equibles period statement into the canonical package, filling gaps only.

    Existing authoritative canonical values are never overwritten: matching
    values are corroborations and differing values are recorded as conflicts.
    Rows after the cutoff, rows in a mismatched currency (or an inconsistent
    package currency context), ambiguous duplicates and unverifiable flow
    periods are rejected and recorded. Absence of a line never creates a zero;
    only an explicit reported zero (notably a preferred-stock line) produces a
    ``verified_zero`` fill. Restricted cash is never conflated with unrestricted
    cash or short-term investments.
    """
    cutoff = _as_of_date(as_of)
    statement = str(statement or "balance").strip().lower()
    inputs = package.setdefault("company_inputs", {})
    actuals = inputs.setdefault("actuals", {})
    claim_evidence = actuals.setdefault("claim_evidence", {}) if isinstance(actuals.get("claim_evidence"), dict) else {}
    if not isinstance(actuals.get("claim_evidence"), dict):
        actuals["claim_evidence"] = claim_evidence
    history = inputs.get("history") if isinstance(inputs.get("history"), list) else []
    reporting_currency, currency_inconsistent, currency_context = _reporting_currency(package)
    company_id = str(inputs.get("company_id") or package.get("ticker") or "").strip().lower() or None
    ticker = str(package.get("ticker") or inputs.get("ticker") or "").strip()

    rows_raw: list[Any] = []
    if isinstance(payload, dict):
        for key in ("data", "rows", "lineItems", "items"):
            if isinstance(payload.get(key), list):
                rows_raw = payload[key]
                break
    elif isinstance(payload, list):
        rows_raw = payload

    summary: dict[str, Any] = {
        "provider": "Equibles",
        "endpoint": f"/stocks/{{ticker}}/financial-statements/{statement}",
        "statement": statement,
        "provenance": provenance,
        "as_of": cutoff.isoformat(),
        "reporting_currency": reporting_currency,
        "currency_context": "inconsistent_package_and_inputs_currency" if currency_inconsistent else "consistent",
        "currency_contexts": currency_context,
        "rows_considered": len(rows_raw),
        "checked": [],
        "matched": [],
        "accepted_actuals": [],
        "corroborated_actuals": [],
        "conflicting_actuals": [],
        "rejected": [],
        "derived": [],
        "evidence_records": [],
        "limitations": [],
    }
    if statement not in {"balance", "income", "cashflow"}:
        summary["limitations"].append(f"unsupported statement kind {statement!r}; no rows merged")
        summary["rejected"].append({"reason": "unsupported_statement", "statement": statement})
        return summary

    eligible: list[dict] = []
    restricted_cash_seen = False
    for row in rows_raw:
        if not isinstance(row, dict):
            summary["rejected"].append({"reason": "malformed_row", "line_item": None})
            continue
        label = _pick(row, "lineItem", "line_item", "label", "name", "item")
        metric = _statement_metric(label, statement)
        norm = _norm_label(label)
        if norm.startswith("restricted cash"):
            restricted_cash_seen = True
        raw_value = _num(_pick(row, "value", "amount"))
        unit = _pick(row, "unit", "currency")
        currency = _currency_from_unit(unit)
        period_end = _clean_date(_pick(row, "periodEnd", "period_end"))
        period_start = _clean_date(_pick(row, "periodStart", "period_start"))
        filed = _clean_date(_pick(row, "filedDate", "filed", "filed_date"))
        checked: dict[str, Any] = {
            "line_item": label,
            "metric": metric,
            "raw_value": raw_value,
            "unit": unit,
            "currency": currency,
            "period_end": period_end.isoformat() if period_end else None,
            "filed": filed.isoformat() if filed else None,
            "disposition": "unmapped",
            "reason": None,
        }
        summary["checked"].append(checked)
        if metric is None:
            continue
        # Point-in-time and currency guards apply before any fill is considered.
        reason = None
        if label is None or raw_value is None:
            reason = "missing_line_item_or_value"
        elif period_end is None:
            reason = "missing_period_end"
        elif period_end > cutoff:
            reason = "future_period_end"
        elif filed is not None and filed > cutoff:
            reason = "filed_after_cutoff"
        elif currency_inconsistent and currency:
            reason = "currency_context_inconsistent"
        elif reporting_currency and currency and currency != reporting_currency:
            reason = "currency_mismatch"
        elif reporting_currency is None and currency is None:
            reason = "currency_unknown"
        if reason:
            checked["disposition"] = "rejected"
            checked["reason"] = reason
            summary["rejected"].append(
                {
                    "line_item": label,
                    "metric": metric,
                    "reason": reason,
                    "period_end": checked["period_end"],
                    "filed": checked["filed"],
                    "currency": currency,
                    "reporting_currency": reporting_currency,
                }
            )
            continue
        # Flow statements (income/cashflow) may only fill annual canonical
        # actuals from a verifiably annual-length period; balance-sheet stocks
        # are point-in-time and may come from the latest interim period.
        is_flow = statement in {"income", "cashflow"}
        if is_flow:
            duration = (period_end - period_start).days if (period_start and period_end) else None
            if duration is None or duration < 300:
                checked["disposition"] = "rejected"
                checked["reason"] = "flow_period_not_verifiably_annual"
                summary["rejected"].append(
                    {
                        "line_item": label,
                        "metric": metric,
                        "reason": "flow_period_not_verifiably_annual",
                        "period_start": period_start.isoformat() if period_start else None,
                        "period_end": checked["period_end"],
                    }
                )
                continue
        value_m, scale = _statement_scale(abs(raw_value) if metric == "capex" else raw_value, unit)
        value_m = round(value_m, 6)
        checked["value_m"] = value_m
        checked["disposition"] = "eligible"
        eligible.append(
            {
                "label": label,
                "norm_label": norm,
                "metric": metric,
                "raw_value": raw_value,
                "value_m": value_m,
                "scale": scale,
                "unit": unit,
                "currency": currency or reporting_currency,
                "period_end": period_end,
                "period_start": period_start,
                "filed": filed,
                "form": _pick(row, "form"),
                "document_id": _pick(row, "documentId", "document_id", "accessionNumber", "accession_number"),
                "basis": _pick(row, "basis", "accountingBasis", "accounting_basis"),
                "checked": checked,
            }
        )

    if restricted_cash_seen:
        summary["limitations"].append(
            "restricted-cash line(s) present in the statement were not mapped to cash_and_equivalents or short_term_investments; restricted cash is not conflated with unrestricted liquidity"
        )
    if not eligible:
        summary["limitations"].append("no eligible mapped statement lines before cutoff")

    # Group eligible rows per metric/period/currency. Latest period wins.
    groups: dict[tuple[str, str, str], list[dict]] = {}
    for item in eligible:
        key = (item["metric"], item["period_end"].isoformat(), str(item["currency"] or ""))
        groups.setdefault(key, []).append(item)
    latest_by_metric: dict[str, tuple[tuple[str, str, str], list[dict]]] = {}
    for key, items in groups.items():
        metric = key[0]
        current = latest_by_metric.get(metric)
        if current is None or key[1] > current[0][1]:
            latest_by_metric[metric] = (key, items)

    for metric in sorted(latest_by_metric):
        _key, items = latest_by_metric[metric]
        rows_for_metric = [item for item in eligible if item["metric"] == metric]
        # Only rows from the selected latest period are candidates; older
        # periods for the same metric are recorded as superseded in checked.
        selected_period = items[0]["period_end"]
        for item in rows_for_metric:
            if item["period_end"] != selected_period and item["checked"]["disposition"] == "eligible":
                item["checked"]["disposition"] = "superseded_by_latest_period"
                item["checked"]["reason"] = "earlier_period_than_latest_eligible_statement_period"
        components = [{"line_item": item["label"], "value_m": item["value_m"], "currency": item["currency"]} for item in items]
        summed = False
        if len(items) == 1:
            value_m = items[0]["value_m"]
        elif metric == "operating_lease_liabilities" and len({item["norm_label"] for item in items}) == 1:
            # Explicit current + noncurrent duplicates with an identical
            # normalized label, same period and currency (group key): sum them
            # and disclose the limitation rather than guessing a split.
            value_m = round(sum(item["value_m"] for item in items), 6)
            summed = True
            summary["derived"].append(
                {"metric": metric, "value_m": value_m, "period_end": selected_period.isoformat(), "formula": "sum of identical-label operating lease liability rows", "components": components}
            )
            summary["limitations"].append(
                "operating_lease_liabilities was derived by summing duplicate rows with the identical normalized label "
                "'Operating Lease Liabilities' for the same period/currency; if a duplicate were a restatement "
                "rather than a current/noncurrent pair, this sum would overstate the liability"
            )
        elif all(_close(items[0]["value_m"], item["value_m"]) for item in items[1:]):
            value_m = items[0]["value_m"]
        else:
            for item in items:
                item["checked"]["disposition"] = "rejected"
                item["checked"]["reason"] = "ambiguous_duplicate_values"
            summary["rejected"].append(
                {"metric": metric, "reason": "ambiguous_duplicate_values", "period_end": selected_period.isoformat(), "components": components}
            )
            continue
        representative = items[0]
        source = {
            "provider": "Equibles",
            "concept": representative["label"],
            "line_item": representative["label"],
            "statement": statement,
            "period_end": representative["period_end"].isoformat(),
            "filed": representative["filed"].isoformat() if representative["filed"] else None,
            "form": representative["form"],
            "document_id": representative["document_id"],
            "unit": representative["unit"],
            "currency": representative["currency"],
            "basis": representative["basis"],
            "source_url": provenance.get("source_url") if isinstance(provenance, dict) else None,
            "retrieved_at": provenance.get("retrieved_at") if isinstance(provenance, dict) else None,
            "sha256": provenance.get("sha256") if isinstance(provenance, dict) else None,
        }
        existing = actuals.get(metric)
        existing_value = float(existing) if isinstance(existing, (int, float)) and not isinstance(existing, bool) else None
        if existing_value is None:
            actuals[metric] = value_m
            status = "verified_zero" if value_m == 0 else "directly_verified"
            if metric == "preferred_stock" and value_m == 0:
                basis_text = (
                    f"Equibles {statement} statement explicit preferred-stock line item '{representative['label']}' reported 0 "
                    f"for period ending {representative['period_end'].isoformat()} (filed {representative['filed']}, {representative['form'] or 'statement'}); "
                    "the reported zero is an explicit disclosure, not inferred from absence."
                )
            elif summed:
                basis_text = (
                    f"Equibles {statement} statement operating lease liabilities summed from {len(items)} identical-label rows "
                    f"for period ending {representative['period_end'].isoformat()} (filed {representative['filed']}); see derived components in the statement summary."
                )
            else:
                basis_text = (
                    f"Equibles {statement} statement line item '{representative['label']}' reported {value_m:g} million {representative['currency'] or ''} "
                    f"for period ending {representative['period_end'].isoformat()} (filed {representative['filed']}, {representative['form'] or 'statement'}), unit {representative['unit']}; "
                    "source is issuer filing extraction and fills a missing canonical metric only."
                )
            claim_evidence[metric] = {
                "status": status,
                "value_m": value_m,
                "basis": basis_text,
                "provider": "Equibles",
                "source": source,
                "period_end": representative["period_end"].isoformat(),
                "filed": representative["filed"].isoformat() if representative["filed"] else None,
                "concept": representative["label"],
                "line_item": representative["label"],
                "statement": statement,
                "currency": representative["currency"],
                "unit": representative["unit"],
                "source_independence": "issuer_filing_extraction",
            }
            # Fill the same-period history row only when one already exists:
            # an interim statement period is never invented as an annual row.
            for hist_row in history:
                if isinstance(hist_row, dict) and str(hist_row.get("period_end")) == representative["period_end"].isoformat():
                    hist_metrics = hist_row.setdefault("metrics", {})
                    if hist_metrics.get(metric) is None:
                        hist_metrics[metric] = value_m
                        hist_row.setdefault("sources", {})[metric] = {
                            "filed": representative["filed"].isoformat() if representative["filed"] else None,
                            "tag": f"equibles:financial-statement:{statement}",
                            "provider": "Equibles",
                            "concept": representative["label"],
                            "line_item": representative["label"],
                            "form": representative["form"],
                            "source_url": source["source_url"],
                            "sha256": source["sha256"],
                            "unit": representative["unit"],
                        }
                    break
            outcome = "accepted"
            summary["accepted_actuals"].append(metric)
        elif _close(existing_value, value_m):
            outcome = "corroborated"
            summary["corroborated_actuals"].append(metric)
        else:
            outcome = "conflict"
            summary["conflicting_actuals"].append(
                {
                    "metric": metric,
                    "existing_value_m": existing_value,
                    "statement_value_m": value_m,
                    "equibles_source": source,
                    "resolution": "existing_authoritative_value_retained",
                    "interpretation": "statement disagreement requires investigation; no averaging or silent substitution performed",
                }
            )
        for item in items:
            item["checked"]["disposition"] = outcome
            if outcome == "conflict":
                item["checked"]["reason"] = "existing_authoritative_value_retained"
        summary["matched"].append(
            {
                "metric": metric,
                "line_item": representative["label"],
                "value_m": value_m,
                "period_end": representative["period_end"].isoformat(),
                "filed": representative["filed"].isoformat() if representative["filed"] else None,
                "currency": representative["currency"],
                "outcome": outcome,
                "summed_components": len(items) if summed else 1,
            }
        )
        published = (representative["filed"] or representative["period_end"]).isoformat() + "T00:00:00+00:00"
        evidence_text = (
            f"[Equibles financial statement ({statement})] {representative['label']} reported {value_m:g} million {representative['currency'] or ''} "
            f"for period ending {representative['period_end'].isoformat()} (filed {representative['filed']}); mapped to canonical {metric} ({outcome})."
        )
        summary["evidence_records"].append(
            {
                "evidence_id": _evidence_id("statement", ticker, statement, metric, representative["period_end"].isoformat()),
                "kind": "equibles_statement_observation",
                "company_id": company_id,
                "ticker": ticker or None,
                "published_at": published,
                "available_at": published,
                "text": evidence_text,
                "excerpt": evidence_text[:500],
                "source_url": source["source_url"],
                "source_locator": f"Equibles financial-statement {statement} line_item={representative['label']}",
                "provider": "Equibles",
                "provider_endpoint": summary["endpoint"],
                "provider_sha256": source["sha256"],
                "metric": metric,
                "statement": statement,
                "period_end": representative["period_end"].isoformat(),
                "filed": representative["filed"].isoformat() if representative["filed"] else None,
                "outcome": outcome,
            }
        )

    inputs.setdefault("source_urls", {})[f"equibles_financial_statement_{statement}"] = provenance.get("source_url") if isinstance(provenance, dict) else None
    package.setdefault("equibles_enrichment", {})[f"financial_statement_{statement}"] = {
        key: summary[key]
        for key in ("provider", "endpoint", "statement", "as_of", "accepted_actuals", "corroborated_actuals", "conflicting_actuals", "rejected", "limitations")
    }
    return summary


# --------------------------------------------------------------------------
# 3) Guidance scorecard (deterministic original -> revised -> latest).
# --------------------------------------------------------------------------


def _expand_period_text(period: Any, fiscal_year: Any = None) -> str:
    text = str(period or "").strip()

    def _expand(match: re.Match) -> str:
        two = int(match.group(1))
        return f"FY{2000 + two if two < 70 else 1900 + two}"

    text = re.sub(r"\bFY\s?(\d{2})\b", _expand, text, flags=re.IGNORECASE)
    if fiscal_year and str(fiscal_year) not in text:
        with contextlib.suppress(TypeError, ValueError):
            text = f"{text} FY{int(fiscal_year)}".strip()
    return text


def build_guidance_scorecard(entries: list[dict]) -> list[dict]:
    """Build a per-metric/period/basis guidance scorecard from prepared entries.

    Each entry must carry ``metric``, ``period``, ``basis``, ``filed_date`` and
    range fields; actual-verdict fields are preserved from the latest entry
    that reports an actual. Original is the earliest filed range, current is
    the latest filed range, and every intervening filing is listed as a
    revision, so original -> current movements stay traceable.
    """
    grouped: dict[tuple[str, str, str], list[dict]] = {}
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        key = (
            str(entry.get("metric") or entry.get("metric_kind") or "metric"),
            str(entry.get("period") or ""),
            str(entry.get("basis") or ""),
        )
        grouped.setdefault(key, []).append(entry)
    scorecard: list[dict] = []
    for (metric, period, basis), group in grouped.items():
        ordered = sorted(group, key=lambda row: (str(row.get("filed_date") or ""), str(row.get("low") or ""), str(row.get("high") or "")))

        def _point(row: dict) -> dict:
            return {"filed_date": row.get("filed_date"), "low": row.get("low"), "high": row.get("high"), "midpoint": row.get("midpoint")}

        original = _point(ordered[0])
        current = _point(ordered[-1])
        revisions = [_point(row) for row in ordered[1:]]
        actual_entry = next((row for row in reversed(ordered) if row.get("actual") is not None), ordered[-1])
        scorecard.append(
            {
                "metric": metric,
                "period": period,
                "basis": basis or None,
                "unit": ordered[-1].get("unit"),
                "original": original,
                "current": current,
                "latest": dict(current),
                "revisions": revisions,
                "revision_count": len(revisions),
                "entries_count": len(ordered),
                "actual": actual_entry.get("actual"),
                "actual_verdict": actual_entry.get("actual_verdict"),
                "actual_is_derived": actual_entry.get("actual_is_derived"),
                "prior_actual": actual_entry.get("prior_actual"),
                "period_ended": actual_entry.get("period_ended") or actual_entry.get("period_end") or ordered[-1].get("period_ended") or ordered[-1].get("period_end"),
                "change_vs_prior": actual_entry.get("change_vs_prior"),
                "quote": actual_entry.get("quote") or ordered[-1].get("quote"),
                "evidence_ids": [row.get("evidence_id") for row in ordered if row.get("evidence_id")],
            }
        )
    scorecard.sort(key=lambda row: (str(row.get("period_ended") or ""), str(row.get("period") or ""), str(row.get("metric") or ""), str(row.get("basis") or "")))
    return scorecard


# --------------------------------------------------------------------------
# 5) Non-GAAP bridge
# --------------------------------------------------------------------------


def _adjustment_rows(raw: Any) -> list[dict]:
    rows: list[dict] = []
    if isinstance(raw, dict):
        iterable = [{"label": key, "amount": value} for key, value in raw.items()]
    elif isinstance(raw, list):
        iterable = raw
    else:
        return rows
    for item in iterable:
        if isinstance(item, dict):
            label = _pick(item, "label", "name", "adjustmentName", "adjustment_name", "metric", "item")
            amount = _num(_pick(item, "amount", "value"))
        else:
            label, amount = item, None
        if label is not None:
            rows.append({"label": str(label), "amount": amount})
    return rows


def normalise_non_gaap_bridge(
    payload: dict,
    provenance: dict,
    *,
    company_id: str = "",
    ticker: str = "",
    as_of: datetime | date | str | None = None,
) -> dict:
    """Normalize non-GAAP reconciliations with arithmetic checks and recurring labels."""
    cutoff = _as_of_date(as_of)
    raw_rows: list[Any] = []
    if isinstance(payload, dict):
        for key in ("data", "bridges", "rows", "nonGaapBridge", "reconciliations"):
            if isinstance(payload.get(key), list):
                raw_rows = payload[key]
                break
    elif isinstance(payload, list):
        raw_rows = payload
    rows: list[dict] = []
    skipped = 0
    reconciliation_checks: list[dict] = []
    label_periods: dict[str, set[str]] = {}
    for raw in raw_rows:
        if not isinstance(raw, dict):
            continue
        filed = _clean_date(_pick(raw, "filedDate", "filed_date", "filed"))
        period_ended = _clean_date(_pick(raw, "periodEnded", "period_ended", "periodEnd"))
        if (filed and filed > cutoff) or (period_ended and period_ended > cutoff):
            skipped += 1
            continue
        adjustments = _adjustment_rows(_pick(raw, "adjustments", "adjustmentItems", "bridgeItems", "items"))
        adjustment_total = round(sum(item["amount"] for item in adjustments if item["amount"] is not None), 6) if any(item["amount"] is not None for item in adjustments) else None
        non_gaap_value = _num(_pick(raw, "nonGaapValue", "non_gaap_value", "adjustedValue"))
        gaap_value = _num(_pick(raw, "gaapValue", "gaap_value"))
        period = _expand_period_text(_pick(raw, "period"), _pick(raw, "fiscalYear", "fiscal_year"))
        fiscal_year = _pick(raw, "fiscalYear", "fiscal_year")
        reconciliation: dict[str, Any] = {"status": "not_checked", "expected_non_gaap": None, "difference": None}
        if non_gaap_value is not None and gaap_value is not None and adjustment_total is not None:
            expected = round(gaap_value + adjustment_total, 6)
            difference = round(non_gaap_value - expected, 6)
            tolerance = max(1.0, 0.005 * max(abs(non_gaap_value), abs(expected), 1.0))
            reconciliation = {
                "status": "reconciled" if abs(difference) <= tolerance else "does_not_reconcile",
                "expected_non_gaap": expected,
                "difference": difference,
            }
        row = {
            "non_gaap_metric": _pick(raw, "nonGaapMetricName", "non_gaap_metric", "nonGaapMetric", "metric"),
            "gaap_metric": _pick(raw, "gaapMetricName", "gaap_metric", "gaapMetric"),
            "period": period,
            "fiscal_year": fiscal_year,
            "period_ended": period_ended.isoformat() if period_ended else _pick(raw, "periodEnded", "period_ended"),
            "non_gaap_value": non_gaap_value,
            "gaap_value": gaap_value,
            "unit": _pick(raw, "unit", "currency"),
            "basis": _pick(raw, "basis"),
            "adjustments": adjustments,
            "adjustment_total": adjustment_total,
            "source_quote": _truncate(_pick(raw, "sourceQuote", "source_quote", "quote"), 600),
            "filed_date": filed.isoformat() if filed else _pick(raw, "filedDate", "filed_date"),
            "form": _pick(raw, "form"),
            "document_id": _pick(raw, "documentId", "document_id"),
            "reconciliation": reconciliation,
        }
        rows.append(row)
        reconciliation_checks.append(
            {"non_gaap_metric": row["non_gaap_metric"], "period": row["period"], "period_ended": row["period_ended"], "status": reconciliation["status"], "difference": reconciliation["difference"]}
        )
        period_key = str(row["period_ended"] or row["period"] or row["fiscal_year"] or "")
        if period_key:
            for adjustment in adjustments:
                label_periods.setdefault(str(adjustment["label"]), set()).add(period_key)
    rows.sort(key=lambda row: (str(row.get("period_ended") or ""), str(row.get("period") or ""), str(row.get("non_gaap_metric") or "")), reverse=True)
    recurring = [
        {"label": label, "periods": sorted(periods), "period_count": len(periods)}
        for label, periods in sorted(label_periods.items())
        if len(periods) > 1
    ]
    limitations = [
        "Adjusted (non-GAAP) measures are shown with their reported GAAP reconciliation; adjusted results are not equated with GAAP cash economics.",
    ]
    if skipped:
        limitations.append(f"{skipped} non-GAAP row(s) filed or period-ended after the cutoff were excluded")
    if any(check["status"] == "does_not_reconcile" for check in reconciliation_checks):
        limitations.append("at least one reported bridge does not arithmetically reconcile (GAAP + adjustments != non-GAAP) within tolerance; the reported values are preserved and flagged")
    summary: dict[str, Any] = {
        "provider": "Equibles",
        "endpoint": "/stocks/{ticker}/non-gaap-bridge",
        "provenance": provenance,
        "as_of": cutoff.isoformat(),
        "rows_considered": len(raw_rows),
        "rows_accepted": len(rows),
        "skipped_after_cutoff": skipped,
        "recurring_adjustment_labels": recurring,
        "reconciliation_checks": reconciliation_checks,
        "limitations": limitations,
    }
    evidence: list[dict] = []
    for row in rows:
        published = f"{row['filed_date']}T00:00:00+00:00" if row.get("filed_date") else None
        labels = ", ".join(str(item["label"]) for item in row["adjustments"]) or "no itemised adjustments"
        text = (
            f"[Equibles non-GAAP reconciliation] {row.get('non_gaap_metric')} ({row.get('period') or row.get('period_ended')}, basis {row.get('basis') or 'n/s'}): "
            f"non-GAAP {row.get('non_gaap_value')} vs GAAP {row.get('gaap_value')} {row.get('unit') or ''}; adjustments total {row.get('adjustment_total')} ({labels}); "
            f"reconciliation {row['reconciliation']['status']}. Adjusted results are not GAAP cash economics."
        )
        evidence.append(
            {
                "evidence_id": _evidence_id("non-gaap", ticker, row.get("non_gaap_metric"), row.get("period"), row.get("period_ended"), row.get("document_id")),
                "kind": "equibles_non_gaap_reconciliation",
                "company_id": company_id or None,
                "ticker": ticker or None,
                "published_at": published,
                "available_at": published,
                "text": text,
                "excerpt": (row.get("source_quote") or text)[:500],
                "source_url": (provenance or {}).get("source_url"),
                "source_locator": f"Equibles non-gaap-bridge metric={row.get('non_gaap_metric')} period={row.get('period')}",
                "provider": "Equibles",
                "provider_endpoint": "/stocks/{ticker}/non-gaap-bridge",
                "provider_sha256": (provenance or {}).get("sha256"),
                "non_gaap_metric": row.get("non_gaap_metric"),
                "period": row.get("period"),
                "reconciliation_status": row["reconciliation"]["status"],
            }
        )
    return {"rows": rows, "summary": summary, "evidence": evidence, "provenance": provenance}


# --------------------------------------------------------------------------
# 5) Debt profile extension (backward-compatible additions only)
# --------------------------------------------------------------------------

_INACTIVE_DEBT_STATUSES = ("redeemed", "repaid", "matured", "expired", "terminated", "cancelled", "canceled", "paid in full", "extinguished")


def _compact_history(raw: Any) -> tuple[int, list[dict]]:
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, dict):
        items = [raw]
    else:
        return 0, []
    compact: list[dict] = []
    for item in items[-2:]:
        if isinstance(item, dict):
            compact.append({str(key): (str(value)[:120] if isinstance(value, str) else value) for key, value in item.items() if isinstance(value, (str, int, float, bool)) or value is None})
        else:
            compact.append({"value": str(item)[:120]})
    return len(items), compact


def _compact_covenants(raw: Any) -> list[Any]:
    if raw is None:
        return []
    if isinstance(raw, str):
        return [_truncate(raw, 300)] if raw.strip() else []
    if isinstance(raw, dict):
        return [_truncate(str(raw), 300)]
    if isinstance(raw, list):
        out: list[Any] = []
        for item in raw[:5]:
            if isinstance(item, dict):
                out.append({str(key): (str(value)[:200] if isinstance(value, str) else value) for key, value in item.items() if isinstance(value, (str, int, float, bool)) or value is None})
            else:
                out.append(_truncate(item, 300))
        return [item for item in out if item not in (None, "", {})]
    return []


def extend_debt_profile(
    summary: dict,
    payload: dict,
    provenance: dict,
    *,
    company_id: str = "",
    ticker: str = "",
    as_of: datetime | date | str | None = None,
) -> dict:
    """Extend an ``extract_debt_profile_summary`` result in place (shape preserved).

    Adds per-instrument covenants/terms/history summaries, a maturity schedule
    by year and currency, and coverage limitations. Unknowns stay unknown:
    silence on covenants or maturities is never turned into headroom or a date.
    """
    cutoff = _as_of_date(as_of)
    raw_instruments: list[Any] = []
    if isinstance(payload, dict) and isinstance(payload.get("instruments"), list):
        raw_instruments = payload["instruments"]
    instruments: list[dict] = summary.get("instruments") if isinstance(summary.get("instruments"), list) else []
    active_count = 0
    covenant_count = 0
    schedule: dict[tuple[int, str], dict[str, Any]] = {}
    currencies: set[str] = set()
    evidence: list[dict] = []
    for index, instrument in enumerate(instruments):
        if not isinstance(instrument, dict):
            continue
        raw = raw_instruments[index] if index < len(raw_instruments) and isinstance(raw_instruments[index], dict) else {}
        covenants = _compact_covenants(_pick(raw, "covenants", "covenantTerms", "covenant_terms", "creditAgreementCovenants", "covenant"))
        terms = _truncate(_pick(raw, "terms", "instrumentTerms", "description", "summaryTerms"), 500)
        history_count, history_summary = _compact_history(_pick(raw, "history", "instrumentHistory", "paymentHistory"))
        instrument["covenants"] = covenants
        instrument["covenant_count"] = len(covenants)
        instrument["terms"] = terms
        instrument["history_count"] = history_count
        instrument["history_summary"] = history_summary
        if covenants:
            covenant_count += 1
        status_text = str(instrument.get("status") or "").strip().lower()
        is_active = not any(token in status_text for token in _INACTIVE_DEBT_STATUSES)
        if is_active:
            active_count += 1
        currency = str(instrument.get("currency") or "").strip().upper() or None
        if currency:
            currencies.add(currency)
        maturity = _clean_date(instrument.get("maturity_date"))
        principal = _num(instrument.get("outstanding_principal"))
        carrying = _num(instrument.get("carrying_amount"))
        if maturity:
            key = (maturity.year, currency or "unknown")
            bucket = schedule.setdefault(key, {"year": maturity.year, "currency": currency, "principal_total": 0.0, "carrying_total": 0.0, "instrument_count": 0, "references": []})
            bucket["principal_total"] = round(bucket["principal_total"] + (principal if principal is not None else carrying or 0.0), 6)
            bucket["carrying_total"] = round(bucket["carrying_total"] + (carrying or 0.0), 6)
            bucket["instrument_count"] += 1
            if instrument.get("reference"):
                bucket["references"].append(instrument["reference"])
        if is_active:
            text = (
                f"[Equibles debt instrument] {instrument.get('instrument_type') or 'instrument'} reference {instrument.get('reference') or 'n/s'} "
                f"(status {instrument.get('status') or 'not reported'}, legal issuer {instrument.get('legal_issuer') or 'n/s'}): "
                f"outstanding principal {instrument.get('outstanding_principal')}, carrying amount {instrument.get('carrying_amount')}, "
                f"currency {instrument.get('currency') or 'n/s'}, maturity {instrument.get('maturity_date') or 'not disclosed'}."
            )
            published_date = _clean_date(instrument.get("balance_as_of"))
            published = (published_date or cutoff).isoformat() + "T00:00:00+00:00"
            evidence.append(
                {
                    "evidence_id": _evidence_id("debt-instrument", ticker, instrument.get("reference"), instrument.get("instrument_type"), instrument.get("maturity_date")),
                    "kind": "equibles_debt_observation",
                    "company_id": company_id or None,
                    "ticker": ticker or None,
                    "published_at": published,
                    "available_at": published,
                    "text": text,
                    "excerpt": text[:500],
                    "source_url": (provenance or {}).get("source_url"),
                    "source_locator": f"Equibles debt-profile instrument={instrument.get('reference') or instrument.get('instrument_type')}",
                    "provider": "Equibles",
                    "provider_endpoint": "/stocks/{ticker}/debt-profile",
                    "provider_sha256": (provenance or {}).get("sha256"),
                    "instrument_reference": instrument.get("reference"),
                    "maturity_date": instrument.get("maturity_date"),
                    "status": instrument.get("status"),
                }
            )
            if covenants:
                covenant_text = (
                    f"[Equibles disclosed debt covenant] Instrument {instrument.get('reference') or instrument.get('instrument_type') or 'n/s'}: "
                    + "; ".join(str(item)[:220] for item in covenants)
                    + ". Covenant headroom is not inferred from this disclosure alone."
                )
                evidence.append(
                    {
                        "evidence_id": _evidence_id("debt-covenant", ticker, instrument.get("reference"), str(covenants)[:120]),
                        "kind": "equibles_debt_observation",
                        "company_id": company_id or None,
                        "ticker": ticker or None,
                        "published_at": published,
                        "available_at": published,
                        "text": covenant_text,
                        "excerpt": covenant_text[:500],
                        "source_url": (provenance or {}).get("source_url"),
                        "source_locator": f"Equibles debt-profile covenants instrument={instrument.get('reference') or 'n/s'}",
                        "provider": "Equibles",
                        "provider_endpoint": "/stocks/{ticker}/debt-profile",
                        "provider_sha256": (provenance or {}).get("sha256"),
                        "instrument_reference": instrument.get("reference"),
                        "covenants": covenants,
                    }
                )
    summary["maturity_schedule"] = [schedule[key] for key in sorted(schedule)]
    summary["currencies"] = sorted(currencies)
    summary["instrument_count"] = len(instruments)
    summary["active_instrument_count"] = active_count
    summary["covenant_disclosure_count"] = covenant_count
    limitations = list(summary.get("limitations") or [])
    with_maturity = sum(bucket["instrument_count"] for bucket in schedule.values())
    if instruments and with_maturity < len(instruments):
        limitations.append(f"maturity schedule covers {with_maturity} of {len(instruments)} instruments with disclosed maturity dates; missing maturities are not inferred")
    limitations.append("covenant information is limited to explicitly disclosed covenant fields; absence of a covenant disclosure is not evidence of covenant headroom")
    summary["limitations"] = limitations
    summary.setdefault("provenance", provenance)
    return {"summary": summary, "evidence": evidence}


# --------------------------------------------------------------------------
# 5) ATM programs
# --------------------------------------------------------------------------


def normalise_atm_programs(
    payload: dict,
    provenance: dict,
    *,
    company_id: str = "",
    ticker: str = "",
    as_of: datetime | date | str | None = None,
) -> dict:
    """Normalize ATM programs, separating authorization capacity from executed sales."""
    cutoff = _as_of_date(as_of)
    raw_programs: list[Any] = []
    if isinstance(payload, dict):
        for key in ("programs", "data", "rows"):
            if isinstance(payload.get(key), list):
                raw_programs = payload[key]
                break
    elif isinstance(payload, list):
        raw_programs = payload
    programs: list[dict] = []
    skipped = 0
    for raw in raw_programs:
        if not isinstance(raw, dict):
            continue
        announced = _clean_date(_pick(raw, "announcedDate", "announced_date"))
        last_observed = _clean_date(_pick(raw, "lastObservedFiledDate", "last_observed_filed_date", "lastObservedDate"))
        applicable = announced or last_observed
        if applicable and applicable > cutoff:
            skipped += 1
            continue
        remaining_as_of = _clean_date(_pick(raw, "remainingAsOf", "remaining_as_of"))
        sold_as_of = _clean_date(_pick(raw, "soldAsOf", "sold_as_of"))
        remaining_amount = _num(_pick(raw, "remainingAmount", "remaining_amount"))
        remaining_shares = _num(_pick(raw, "remainingShares", "remaining_shares"))
        sold_amount = _num(_pick(raw, "soldAmount", "sold_amount"))
        sold_shares = _num(_pick(raw, "soldShares", "sold_shares"))
        # Amounts observed only after the cutoff describe a future state and
        # must not be presented as known at the cutoff.
        if remaining_as_of and remaining_as_of > cutoff:
            remaining_amount = None
            remaining_shares = None
            remaining_as_of = None
        if sold_as_of and sold_as_of > cutoff:
            sold_amount = None
            sold_shares = None
            sold_as_of = None
        programs.append(
            {
                "announced_date": announced.isoformat() if announced else _pick(raw, "announcedDate", "announced_date"),
                "last_amended_date": _pick(raw, "lastAmendedDate", "last_amended_date"),
                "expires_date": _pick(raw, "expiresDate", "expires_date", "expiryDate"),
                "capacity_amount": _num(_pick(raw, "capacity", "capacityAmount", "capacity_amount", "authorizedAmount")),
                "capacity_shares": _num(_pick(raw, "capacityShares", "capacity_shares", "authorizedShares")),
                "currency": _pick(raw, "currency"),
                "remaining_amount": remaining_amount,
                "remaining_as_of": remaining_as_of.isoformat() if remaining_as_of else None,
                "remaining_shares": remaining_shares,
                "remaining_shares_as_of": _pick(raw, "remainingSharesAsOf", "remaining_shares_as_of"),
                "sold_amount": sold_amount,
                "sold_as_of": sold_as_of.isoformat() if sold_as_of else None,
                "sold_shares": sold_shares,
                "sold_shares_as_of": _pick(raw, "soldSharesAsOf", "sold_shares_as_of"),
                "form": _pick(raw, "latestForm", "form", "latest_form"),
                "filed_date": last_observed.isoformat() if last_observed else _pick(raw, "lastObservedFiledDate", "last_observed_filed_date"),
                "filing_url": _pick(raw, "latestFilingUrl", "filing_url", "filingUrl"),
                "is_fully_utilized": raw.get("isFullyUtilized", raw.get("is_fully_utilized")),
                "is_expired": raw.get("isExpired", raw.get("is_expired")),
            }
        )
    sold_by_currency: dict[str, float] = {}
    remaining_by_currency: dict[str, float] = {}
    for program in programs:
        cur = str(program.get("currency") or "").upper()
        if program.get("sold_amount") is not None and cur:
            sold_by_currency[cur] = round(sold_by_currency.get(cur, 0.0) + float(program["sold_amount"]), 6)
        if program.get("remaining_amount") is not None and cur:
            remaining_by_currency[cur] = round(remaining_by_currency.get(cur, 0.0) + float(program["remaining_amount"]), 6)
    summary: dict[str, Any] = {
        "provider": "Equibles",
        "endpoint": "/stocks/{ticker}/atm-programs",
        "provenance": provenance,
        "as_of": cutoff.isoformat(),
        "program_count": len(programs),
        "programs_considered": len(raw_programs),
        "skipped_after_cutoff": skipped,
        "sold_amount_total_by_currency": sold_by_currency or None,
        "remaining_amount_total_by_currency": remaining_by_currency or None,
        "sold_shares_total": round(sum(p["sold_shares"] for p in programs if p.get("sold_shares") is not None), 6) if any(p.get("sold_shares") is not None for p in programs) else None,
        "limitations": [
            "ATM capacity/authorization is not executed issuance; sold amounts and shares are shown only where explicitly disclosed, with their own as-of dates.",
            "Program totals sum disclosed values whose as-of dates may differ; they are not a point-in-time position.",
        ],
    }
    evidence: list[dict] = []
    for program in programs:
        published_date = _clean_date(program.get("announced_date")) or _clean_date(program.get("filed_date")) or cutoff
        published = published_date.isoformat() + "T00:00:00+00:00"
        text = (
            f"[Equibles ATM program] Announced {program.get('announced_date') or 'n/s'} (form {program.get('form') or 'n/s'}, filed {program.get('filed_date') or 'n/s'}): "
            f"capacity {program.get('capacity_amount')} {program.get('currency') or ''} / {program.get('capacity_shares')} shares; "
            f"reported sold {program.get('sold_amount')} ({program.get('sold_as_of') or 'as-of n/s'}) and remaining "
            f"{program.get('remaining_amount')} ({program.get('remaining_as_of') or 'as-of n/s'}). "
            "Authorization capacity is distinguished from executed sales."
        )
        evidence.append(
            {
                "evidence_id": _evidence_id("atm", ticker, program.get("announced_date"), program.get("filed_date"), program.get("capacity_shares")),
                "kind": "equibles_atm_program",
                "company_id": company_id or None,
                "ticker": ticker or None,
                "published_at": published,
                "available_at": published,
                "text": text,
                "excerpt": text[:500],
                "source_url": program.get("filing_url") or (provenance or {}).get("source_url"),
                "source_locator": f"Equibles atm-programs announced={program.get('announced_date')}",
                "provider": "Equibles",
                "provider_endpoint": "/stocks/{ticker}/atm-programs",
                "provider_sha256": (provenance or {}).get("sha256"),
                "announced_date": program.get("announced_date"),
                "sold_amount": program.get("sold_amount"),
                "remaining_amount": program.get("remaining_amount"),
            }
        )
    return {"programs": programs, "summary": summary, "evidence": evidence, "provenance": provenance}


# --------------------------------------------------------------------------
# 5) Governance supplements
# --------------------------------------------------------------------------


def _governance_evidence(company_id: str, ticker: str, provenance: dict, endpoint: str, key: str, text: str, published: str | None, extra: dict | None = None) -> dict:
    record = {
        "evidence_id": _evidence_id("governance", key, ticker, text[:160]),
        "kind": "equibles_governance_observation",
        "company_id": company_id or None,
        "ticker": ticker or None,
        "published_at": published,
        "available_at": published,
        "text": text,
        "excerpt": text[:500],
        "source_url": (provenance or {}).get("source_url"),
        "source_locator": f"Equibles {endpoint}",
        "provider": "Equibles",
        "provider_endpoint": endpoint,
        "provider_sha256": (provenance or {}).get("sha256"),
    }
    if extra:
        record.update(extra)
    return record


def normalise_insider_ownership(
    payload: dict,
    provenance: dict,
    *,
    company_id: str = "",
    ticker: str = "",
    as_of: datetime | date | str | None = None,
) -> dict:
    """Normalize reported insider ownership rows with a validated aggregate."""
    cutoff = _as_of_date(as_of)
    raw_rows: list[Any] = []
    if isinstance(payload, dict):
        for key in ("data", "rows", "ownership"):
            if isinstance(payload.get(key), list):
                raw_rows = payload[key]
                break
    elif isinstance(payload, list):
        raw_rows = payload
    rows: list[dict] = []
    skipped = 0
    for raw in raw_rows:
        if not isinstance(raw, dict):
            continue
        last_txn = _clean_date(_pick(raw, "lastTransactionDate", "last_transaction_date"))
        if last_txn and last_txn > cutoff:
            skipped += 1
            continue
        rows.append(
            {
                "insider_name": _pick(raw, "insiderName", "insider_name", "name"),
                "role": _pick(raw, "role", "title"),
                "shares_owned": _num(_pick(raw, "sharesOwned", "shares_owned", "shares")),
                "last_transaction_type": _pick(raw, "lastTransactionType", "last_transaction_type"),
                "last_transaction_date": last_txn.isoformat() if last_txn else _pick(raw, "lastTransactionDate", "last_transaction_date"),
            }
        )
    aggregate = round(sum(row["shares_owned"] for row in rows if row["shares_owned"] is not None), 6) if any(row["shares_owned"] is not None for row in rows) else None
    largest = max((row for row in rows if row["shares_owned"] is not None), key=lambda row: float(row["shares_owned"]), default=None)
    summary: dict[str, Any] = {
        "provider": "Equibles",
        "endpoint": "/stocks/{ticker}/insider-ownership",
        "provenance": provenance,
        "as_of": cutoff.isoformat(),
        "row_count": len(rows),
        "rows_considered": len(raw_rows),
        "skipped_after_cutoff": skipped,
        "aggregate_reported_shares": aggregate,
        "largest_reported_holding": ({"insider_name": largest["insider_name"], "role": largest["role"], "shares_owned": largest["shares_owned"]} if largest else None),
        "limitations": [
            (
                "Aggregate reported shares sums explicitly reported sharesOwned values at or before the cutoff; rows may have older "
                "last-transaction dates and the total is not a verified beneficial-ownership position."
            )
        ],
    }
    evidence: list[dict] = []
    if rows:
        text = (
            f"[Equibles insider ownership] {len(rows)} insider row(s) reported at or before {cutoff.isoformat()}; "
            f"aggregate reported shares owned {aggregate}."
        )
        if largest:
            text += f" Largest reported holding: {largest.get('insider_name')} ({largest.get('role') or 'n/s'}) with {largest['shares_owned']:g} shares."
        evidence.append(
            _governance_evidence(
                company_id,
                ticker,
                provenance,
                "/stocks/{ticker}/insider-ownership",
                "insider_ownership",
                text,
                cutoff.isoformat() + "T00:00:00+00:00",
                {"aggregate_reported_shares": aggregate},
            )
        )
    return {"rows": rows, "summary": summary, "evidence": evidence, "provenance": provenance}


def normalise_executive_compensation(
    payload: dict,
    provenance: dict,
    *,
    company_id: str = "",
    ticker: str = "",
    as_of: datetime | date | str | None = None,
) -> dict:
    """Normalize executive compensation by year without evaluative judgement."""
    cutoff = _as_of_date(as_of)
    raw_years: list[Any] = []
    if isinstance(payload, dict):
        for key in ("years", "data", "rows"):
            if isinstance(payload.get(key), list):
                raw_years = payload[key]
                break
    years: list[dict] = []
    for raw in raw_years:
        if not isinstance(raw, dict):
            continue
        fiscal_year = _pick(raw, "fiscalYear", "fiscal_year", "year")
        executives: list[dict] = []
        for person in raw.get("executives") or raw.get("people") or []:
            if not isinstance(person, dict):
                continue
            executives.append(
                {
                    "name": _pick(person, "fullName", "name", "personName"),
                    "role": _pick(person, "role", "title"),
                    "salary": _num(_pick(person, "salary")),
                    "bonus": _num(_pick(person, "bonus")),
                    "stock_awards": _num(_pick(person, "stockAwards", "stock_awards")),
                    "option_awards": _num(_pick(person, "optionAwards", "option_awards")),
                    "non_equity_incentive": _num(_pick(person, "nonEquityIncentive", "non_equity_incentive")),
                    "other_compensation": _num(_pick(person, "otherCompensation", "other_compensation")),
                    "total": _num(_pick(person, "total", "totalCompensation")),
                }
            )
        years.append({"fiscal_year": fiscal_year, "executives": executives})
    years.sort(key=lambda row: str(row.get("fiscal_year") or ""), reverse=True)
    summary_by_year: list[dict] = []
    for year in years:
        execs = year["executives"]
        total_sum = round(sum(e["total"] for e in execs if e["total"] is not None), 6) if any(e["total"] is not None for e in execs) else None
        stock_sum = round(sum(e["stock_awards"] or 0.0 for e in execs if e["stock_awards"] is not None), 6) if any(e["stock_awards"] is not None for e in execs) else None
        option_sum = round(sum(e["option_awards"] or 0.0 for e in execs if e["option_awards"] is not None), 6) if any(e["option_awards"] is not None for e in execs) else None
        ceo = next((e for e in execs if re.search(r"chief executive|\bceo\b", str(e.get("role") or ""), re.IGNORECASE)), None)
        summary_by_year.append(
            {
                "fiscal_year": year["fiscal_year"],
                "executive_count": len(execs),
                "reported_total_sum": total_sum,
                "stock_awards_sum": stock_sum,
                "option_awards_sum": option_sum,
                "chief_executive_total": ceo["total"] if ceo else None,
                "chief_executive_name": ceo["name"] if ceo else None,
            }
        )
    newest = years[0] if years else None
    newest_summary = None
    if newest:
        newest_summary = {
            "fiscal_year": newest["fiscal_year"],
            "executives": [
                {
                    "name": e["name"],
                    "role": e["role"],
                    "total": e["total"],
                    "stock_awards": e["stock_awards"],
                    "option_awards": e["option_awards"],
                    "award_share_of_total": (
                        round(((e["stock_awards"] or 0.0) + (e["option_awards"] or 0.0)) / e["total"], 6)
                        if e["total"] and (e["stock_awards"] is not None or e["option_awards"] is not None)
                        else None
                    ),
                }
                for e in newest["executives"]
            ],
        }
    summary: dict[str, Any] = {
        "provider": "Equibles",
        "endpoint": "/stocks/{ticker}/executive-compensation",
        "provenance": provenance,
        "as_of": cutoff.isoformat(),
        "years": [year["fiscal_year"] for year in years],
        "year_count": len(years),
        "summary_by_year": summary_by_year,
        "newest_year_summary": newest_summary,
        "newest_proxy_on_file": payload.get("newestProxyOnFile") if isinstance(payload, dict) else None,
        "newest_proxy_document_id": payload.get("newestProxyDocumentId") if isinstance(payload, dict) else None,
        "limitations": ["Compensation figures are provider-reported proxy disclosures reproduced factually; no evaluative conclusion is derived from their level alone."],
    }
    evidence: list[dict] = []
    if newest_summary:
        ceo_row = next((row for row in summary_by_year if row["fiscal_year"] == newest["fiscal_year"]), {})
        text = (
            f"[Equibles executive compensation] Newest fiscal year {newest['fiscal_year']}: {len(newest['executives'])} executive(s) reported; "
            f"chief executive total reported {ceo_row.get('chief_executive_total')}."
        )
        evidence.append(
            _governance_evidence(
                company_id,
                ticker,
                provenance,
                "/stocks/{ticker}/executive-compensation",
                "executive_compensation",
                text,
                f"{newest['fiscal_year']}-12-31T00:00:00+00:00" if str(newest.get("fiscal_year") or "").isdigit() else None,
                {"fiscal_year": newest["fiscal_year"]},
            )
        )
    return {"years": years, "summary": summary, "evidence": evidence, "provenance": provenance}


def normalise_shareholder_votes(
    payload: dict,
    provenance: dict,
    *,
    company_id: str = "",
    ticker: str = "",
    as_of: datetime | date | str | None = None,
) -> dict:
    """Normalize shareholder vote meetings/proposals with cutoff filtering."""
    cutoff = _as_of_date(as_of)
    raw_meetings: list[Any] = []
    if isinstance(payload, dict):
        for key in ("data", "meetings", "rows"):
            if isinstance(payload.get(key), list):
                raw_meetings = payload[key]
                break
    meetings: list[dict] = []
    skipped = 0
    for raw in raw_meetings:
        if not isinstance(raw, dict):
            continue
        meeting_date = _clean_date(_pick(raw, "meetingDate", "meeting_date"))
        if meeting_date and meeting_date > cutoff:
            skipped += 1
            continue
        filings: list[dict] = []
        for filing in raw.get("filings") or []:
            if not isinstance(filing, dict):
                continue
            source = filing.get("source") if isinstance(filing.get("source"), dict) else {}
            filed = _clean_date(_pick(source, "filedDate", "filed_date") or _pick(filing, "filedDate", "filed_date"))
            if filed and filed > cutoff:
                continue
            proposals: list[dict] = []
            for proposal in filing.get("proposals") or []:
                if not isinstance(proposal, dict):
                    continue
                proposals.append(
                    {
                        "number": _pick(proposal, "number", "proposalNumber"),
                        "title": _pick(proposal, "title"),
                        "kind": _pick(proposal, "kind", "type"),
                        "nominee_name": _pick(proposal, "nomineeName", "nominee_name"),
                        "votes_for": _num(_pick(proposal, "votesFor", "votes_for")),
                        "votes_against": _num(_pick(proposal, "votesAgainst", "votes_against")),
                        "votes_abstain": _num(_pick(proposal, "votesAbstain", "votes_abstain")),
                        "votes_withheld": _num(_pick(proposal, "votesWithheld", "votes_withheld")),
                        "broker_non_votes": _num(_pick(proposal, "brokerNonVotes", "broker_non_votes")),
                        "outcome": _pick(proposal, "outcome"),
                    }
                )
            filings.append(
                {
                    "role": filing.get("role"),
                    "form": _pick(source, "form") or filing.get("form"),
                    "filed_date": filed.isoformat() if filed else None,
                    "document_id": _pick(source, "documentId", "document_id"),
                    "filing_url": _pick(source, "filingUrl", "filing_url"),
                    "proposals": proposals,
                }
            )
        if raw.get("filings") and not filings:
            skipped += 1
            continue
        proposal_count = sum(len(f["proposals"]) for f in filings)
        passed = sum(1 for f in filings for p in f["proposals"] if str(p.get("outcome") or "").lower() == "passed")
        failed = sum(1 for f in filings for p in f["proposals"] if str(p.get("outcome") or "").lower() == "failed")
        meetings.append(
            {
                "meeting_date": meeting_date.isoformat() if meeting_date else _pick(raw, "meetingDate", "meeting_date"),
                "filings": filings,
                "proposal_count": proposal_count,
                "passed_count": passed,
                "failed_count": failed,
            }
        )
    summary: dict[str, Any] = {
        "provider": "Equibles",
        "endpoint": "/stocks/{ticker}/shareholder-votes",
        "provenance": provenance,
        "as_of": cutoff.isoformat(),
        "status": payload.get("status") if isinstance(payload, dict) else None,
        "meetings_on_record": payload.get("meetingsOnRecord") if isinstance(payload, dict) else None,
        "coverage": payload.get("coverage") if isinstance(payload, dict) else None,
        "meeting_count": len(meetings),
        "proposal_count": sum(m["proposal_count"] for m in meetings),
        "skipped_after_cutoff": skipped,
        "limitations": ["Vote outcomes and counts are reported results reproduced factually; no inference about conduct or misconduct is drawn from vote counts alone."],
    }
    unpublished = payload.get("unpublishedFilings") if isinstance(payload, dict) else None
    if unpublished:
        summary["limitations"].append(f"{len(unpublished)} filing(s) on record are unpublished/unextracted and are not treated as meetings or outcomes")
    evidence: list[dict] = []
    for meeting in meetings:
        filed_dates = [f["filed_date"] for f in meeting["filings"] if f.get("filed_date")]
        text = (
            f"[Equibles shareholder votes] Meeting {meeting.get('meeting_date') or 'n/s'}: {meeting['passed_count']} passed, {meeting['failed_count']} failed "
            f"out of {meeting['proposal_count']} proposal row(s) (filed {', '.join(filed_dates) or 'n/s'})."
        )
        published = (filed_dates[0] + "T00:00:00+00:00") if filed_dates else ((meeting.get("meeting_date") or "") + "T00:00:00+00:00" if meeting.get("meeting_date") else None)
        evidence.append(
            _governance_evidence(
                company_id,
                ticker,
                provenance,
                "/stocks/{ticker}/shareholder-votes",
                "shareholder_votes",
                text,
                published,
                {"meeting_date": meeting.get("meeting_date"), "proposal_count": meeting["proposal_count"]},
            )
        )
    return {"meetings": meetings, "summary": summary, "evidence": evidence, "provenance": provenance}


# --------------------------------------------------------------------------
# 5) IR news and earnings briefs
# --------------------------------------------------------------------------


def normalise_ir_news(
    payload: dict,
    provenance: dict,
    *,
    company_id: str = "",
    ticker: str = "",
    as_of: datetime | date | str | None = None,
) -> dict:
    """Normalize issuer IR headlines filtered to the cutoff and deduped by document."""
    cutoff_dt = _as_of_datetime(as_of)
    cutoff = cutoff_dt.date()
    raw_items: list[Any] = []
    if isinstance(payload, dict):
        for key in ("data", "news", "items", "rows"):
            if isinstance(payload.get(key), list):
                raw_items = payload[key]
                break
    elif isinstance(payload, list):
        raw_items = payload
    items: list[dict] = []
    seen_documents: set[str] = set()
    skipped = 0
    duplicates = 0
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        published_raw = _pick(raw, "publishedAt", "published_at", "publishedDate", "date")
        published_dt = _clean_datetime(published_raw)
        if published_dt and published_dt > cutoff_dt:
            skipped += 1
            continue
        document_id = _pick(raw, "documentId", "document_id", "id")
        if document_id:
            if str(document_id) in seen_documents:
                duplicates += 1
                continue
            seen_documents.add(str(document_id))
        items.append(
            {
                "published_at": published_raw,
                "title": _truncate(_pick(raw, "title", "headline"), 300),
                "url": _pick(raw, "url", "link"),
                "summary": _truncate(_pick(raw, "summary", "excerpt", "description"), 600),
                "document_id": document_id,
            }
        )
    items.sort(key=lambda row: str(row.get("published_at") or ""), reverse=True)
    summary: dict[str, Any] = {
        "provider": "Equibles",
        "endpoint": "/stocks/{ticker}/ir-news",
        "provenance": provenance,
        "as_of": cutoff.isoformat(),
        "coverage": payload.get("coverage") if isinstance(payload, dict) else None,
        "item_count": len(items),
        "rows_considered": len(raw_items),
        "skipped_after_cutoff": skipped,
        "duplicates_removed": duplicates,
        "limitations": ["IR headlines are issuer-published items surfaced by the provider for discovery; a headline alone is not independent verification of its contents."],
    }
    evidence: list[dict] = []
    for item in items:
        text = f"[Issuer IR news via Equibles (provider-reported headline; discovery source)] {item.get('title')} ({item.get('published_at')}) {item.get('url') or ''}".strip()
        evidence.append(
            {
                "evidence_id": _evidence_id("ir_news", ticker, item.get("document_id") or item.get("title"), item.get("published_at")),
                "kind": "provider_ir_news",
                "company_id": company_id or None,
                "ticker": ticker or None,
                "published_at": item.get("published_at"),
                "available_at": item.get("published_at"),
                "text": text,
                "excerpt": (item.get("summary") or item.get("title") or "")[:500],
                "source_url": item.get("url") or (provenance or {}).get("source_url"),
                "source_locator": f"Equibles ir-news documentId={item.get('document_id')}",
                "provider": "Equibles",
                "provider_endpoint": "/stocks/{ticker}/ir-news",
                "provider_sha256": (provenance or {}).get("sha256"),
                "title": item.get("title"),
                "document_id": item.get("document_id"),
            }
        )
    return {"items": items, "summary": summary, "evidence": evidence, "provenance": provenance}


def build_earnings_brief_evidence(
    source: Any,
    provenance: dict,
    *,
    company_id: str = "",
    ticker: str = "",
    as_of: datetime | date | str | None = None,
) -> list[dict]:
    """Convert compact provider earnings briefs into clearly labelled summary evidence.

    Briefs are provider-generated summaries, never independent facts: every
    record states that provenance in its text so downstream research cannot
    mistake a brief for a filing observation.
    """
    cutoff = _as_of_date(as_of)
    briefs: list[Any] = []
    if isinstance(source, dict):
        for key in ("briefs", "data", "rows"):
            if isinstance(source.get(key), list):
                briefs = source[key]
                break
    elif isinstance(source, list):
        briefs = source
    evidence: list[dict] = []
    for brief in briefs:
        if not isinstance(brief, dict):
            continue
        call_date = _clean_date(_pick(brief, "callDate", "call_date"))
        if call_date and call_date > cutoff:
            continue
        tldr = _truncate(_pick(brief, "tldr", "summary", "text", "brief"), 1200)
        if not tldr:
            continue
        fiscal_year = _pick(brief, "fiscalYear", "fiscal_year")
        fiscal_quarter = _pick(brief, "fiscalQuarter", "fiscal_quarter")
        period_label = f"Q{fiscal_quarter} FY{fiscal_year}" if fiscal_year and fiscal_quarter else (f"FY{fiscal_year}" if fiscal_year else "earnings call")
        text = f"[Equibles earnings brief (provider-generated summary; not an independent fact)] {period_label} call {call_date.isoformat() if call_date else 'n/s'}: {tldr}"
        published = (call_date or cutoff).isoformat() + "T00:00:00+00:00"
        evidence.append(
            {
                "evidence_id": _evidence_id("earnings-brief", ticker, fiscal_year, fiscal_quarter, call_date.isoformat() if call_date else "", tldr[:120]),
                "kind": "provider_earnings_brief",
                "company_id": company_id or None,
                "ticker": ticker or None,
                "published_at": published,
                "available_at": published,
                "text": text,
                "excerpt": tldr[:500],
                "source_url": (provenance or {}).get("source_url"),
                "source_locator": f"Equibles earnings-briefs {period_label}",
                "provider": "Equibles",
                "provider_endpoint": "/stocks/{ticker}/earnings-briefs",
                "provider_sha256": (provenance or {}).get("sha256"),
                "fiscal_year": fiscal_year,
                "fiscal_quarter": fiscal_quarter,
                "call_date": call_date.isoformat() if call_date else None,
                "provider_summary_not_independent_fact": True,
            }
        )
    return evidence


# --------------------------------------------------------------------------
# 8) What-changed summary
# --------------------------------------------------------------------------


def build_change_summary(equibles_doc: dict, as_of: datetime | date | str | None = None) -> dict:
    """Build a deterministic what-changed summary from an Equibles document.

    Covers the latest two comparable KPI points per (metric, basis, unit),
    guidance revisions from the scorecard, latest transcript commentary and
    latest IR news. Interpretations state only the reported movement and
    unknown causes remain unknown; no explanation is inferred.
    """
    cutoff = _as_of_date(as_of)
    doc = equibles_doc if isinstance(equibles_doc, dict) else {}
    eq = doc.get("equibles") if isinstance(doc.get("equibles"), dict) and "kpis" not in doc else doc
    ticker = str(eq.get("ticker") or "")
    limitations: list[str] = []

    # --- KPI changes -------------------------------------------------------
    kpis_block = eq.get("kpis") if isinstance(eq.get("kpis"), dict) else {}
    points = kpis_block.get("points") if isinstance(kpis_block.get("points"), list) else (eq.get("kpis") if isinstance(eq.get("kpis"), list) else [])
    grouped: dict[tuple[str, str, str], list[dict]] = {}
    definitions_by_metric: dict[str, set[str]] = {}
    for point in points or []:
        if not isinstance(point, dict):
            continue
        metric_key = str(point.get("metric_key") or "")
        if not metric_key or point.get("value") is None:
            continue
        definition = str(point.get("definition") or point.get("canonical_label") or metric_key)
        definitions_by_metric.setdefault(metric_key, set()).add(definition)
        key = (metric_key, str(point.get("accounting_basis") or ""), str(point.get("unit") or ""))
        grouped.setdefault(key, []).append(point)
    for metric_key, definitions in sorted(definitions_by_metric.items()):
        if len(definitions) > 1:
            limitations.append(f"KPI definition/label changed for {metric_key} ({', '.join(sorted(definitions))}); comparability of older points should be checked before relying on the change")
    kpi_changes: list[dict] = []
    insufficient = 0
    for (metric_key, basis, unit), series in sorted(grouped.items()):
        currencies = {str(p.get("currency")) for p in series if p.get("currency")}
        if len(currencies) > 1:
            limitations.append(f"KPI {metric_key} ({basis}, {unit}) mixes currencies {', '.join(sorted(currencies))}; no change computed across currencies")
            continue
        by_period: dict[str, dict] = {}
        for point in series:
            period = str(point.get("period_end") or "")
            if not period:
                continue
            existing = by_period.get(period)
            if existing is None or str(point.get("published_at") or "") >= str(existing.get("published_at") or ""):
                by_period[period] = point
        ordered = [by_period[period] for period in sorted(by_period)]
        if len(ordered) < 2:
            insufficient += 1
            continue
        previous, current = ordered[-2], ordered[-1]
        prev_def = str(previous.get("definition") or previous.get("canonical_label") or metric_key)
        curr_def = str(current.get("definition") or current.get("canonical_label") or metric_key)
        if prev_def != curr_def:
            limitations.append(f"KPI {metric_key} definition differs between {previous.get('period_end')} and {current.get('period_end')}; change not computed across a definition change")
            continue
        prev_value = _num(previous.get("value"))
        curr_value = _num(current.get("value"))
        if prev_value is None or curr_value is None:
            insufficient += 1
            continue
        change = round(curr_value - prev_value, 6)
        change_percent = round(change / abs(prev_value), 6) if prev_value not in (0, 0.0, None) else None
        if change_percent is None:
            limitations.append(f"KPI {metric_key} change percent unavailable for {current.get('period_end')} because the previous value/denominator is missing or zero")
        direction = "rose" if change > 0 else "fell" if change < 0 else "was unchanged"
        label = curr_def
        if _clean_date(current.get("period_end")) and (_clean_date(current.get("period_end")) < cutoff - timedelta(days=800)):  # type: ignore[operator]
            limitations.append(f"latest comparable {label} point is from {current.get('period_end')}, stale relative to cutoff {cutoff.isoformat()}")
        evidence_ids = [_evidence_id("kpi", ticker, metric_key, curr_def)] if ticker else []
        kpi_changes.append(
            {
                "kind": "operating_kpi_change",
                "label": label,
                "metric_key": metric_key,
                "previous_period": previous.get("period_end"),
                "previous_value": prev_value,
                "current_period": current.get("period_end"),
                "current_value": curr_value,
                "change": change,
                "change_percent": change_percent,
                "unit": unit,
                "accounting_basis": basis or None,
                "evidence_ids": evidence_ids,
                "interpretation": (
                    f"Reported {label} {direction} from {prev_value:g} to {curr_value:g} {unit} between "
                    f"{previous.get('period_end')} and {current.get('period_end')}; the cause is not established by this data."
                ),
                "next_test": f"Check whether {label} remains at the {curr_value:g} {unit} level in the next comparable period.",
            }
        )
    kpi_changes.sort(key=lambda row: (str(row.get("current_period") or ""), str(row.get("metric_key") or "")), reverse=True)
    if insufficient:
        limitations.append(f"{insufficient} KPI series lacked two comparable points (missing prior period) and no change was computed for them")

    # --- Guidance revisions --------------------------------------------------
    guidance_block = eq.get("guidance") if isinstance(eq.get("guidance"), dict) else {}
    scorecard: list[dict] = []
    if isinstance(guidance_block.get("scorecard"), list):
        scorecard = guidance_block["scorecard"]
    elif isinstance((guidance_block.get("summary") or {}).get("scorecard"), list):
        scorecard = guidance_block["summary"]["scorecard"]
    guidance_revisions: list[dict] = []
    for entry in scorecard:
        if not isinstance(entry, dict):
            continue
        if not ((entry.get("revision_count") or 0) >= 1 or entry.get("actual_verdict")):
            continue
        original = entry.get("original") or {}
        current = entry.get("current") or entry.get("latest") or {}
        orig_mid = _num(original.get("midpoint"))
        curr_mid = _num(current.get("midpoint"))
        change = round(curr_mid - orig_mid, 6) if orig_mid is not None and curr_mid is not None else None
        metric = entry.get("metric")
        period = entry.get("period")
        verdict = entry.get("actual_verdict")
        if verdict:
            interpretation = (
                f"Guidance for {metric} ({period}, {entry.get('basis') or 'basis n/s'}) was originally {original.get('low')} to {original.get('high')} {entry.get('unit') or ''} "
                f"filed {original.get('filed_date')}, subsequently revised to {current.get('low')} to {current.get('high')} filed {current.get('filed_date')}; reported actual verdict: {verdict}."
            )
        else:
            interpretation = (
                f"Guidance for {metric} ({period}, {entry.get('basis') or 'basis n/s'}) was originally {original.get('low')} to {original.get('high')} {entry.get('unit') or ''} "
                f"filed {original.get('filed_date')} and revised to {current.get('low')} to {current.get('high')} filed {current.get('filed_date')}; no actual verdict is reported in this data."
            )
        guidance_revisions.append(
            {
                "kind": "guidance_revision",
                "metric": metric,
                "period": period,
                "basis": entry.get("basis"),
                "previous": {"filed_date": original.get("filed_date"), "low": original.get("low"), "high": original.get("high"), "midpoint": original.get("midpoint")},
                "current": {"filed_date": current.get("filed_date"), "low": current.get("low"), "high": current.get("high"), "midpoint": current.get("midpoint")},
                "change": change,
                "low_change": round(float(current["low"]) - float(original["low"]), 6) if _num(current.get("low")) is not None and _num(original.get("low")) is not None else None,
                "high_change": round(float(current["high"]) - float(original["high"]), 6) if _num(current.get("high")) is not None and _num(original.get("high")) is not None else None,
                "actual": entry.get("actual"),
                "actual_verdict": verdict,
                "evidence_ids": list(entry.get("evidence_ids") or []),
                "interpretation": interpretation,
                "next_test": f"Compare the next reported actual for {metric} ({period}) against the current range {current.get('low')} to {current.get('high')} {entry.get('unit') or ''}.",
            }
        )
    if guidance_block and not scorecard:
        limitations.append("guidance was acquired without a scorecard; no original-to-current guidance revision could be derived from the stored summary")

    # --- Management commentary ----------------------------------------------
    transcript = eq.get("transcript") if isinstance(eq.get("transcript"), dict) else {}
    excerpts = transcript.get("excerpts") if isinstance(transcript.get("excerpts"), list) else []
    fiscal_year = transcript.get("fiscal_year")
    fiscal_quarter = transcript.get("fiscal_quarter")
    period_label = f"Q{fiscal_quarter} FY{fiscal_year}" if fiscal_year and fiscal_quarter else (f"FY{fiscal_year}" if fiscal_year else transcript.get("call_date"))
    commentary: list[dict] = []
    for excerpt in excerpts[:4]:
        if not isinstance(excerpt, dict):
            continue
        commentary.append(
            {
                "kind": "management_commentary",
                "period": period_label,
                "call_date": transcript.get("call_date"),
                "speaker": excerpt.get("speaker"),
                "speaker_role": excerpt.get("speaker_role"),
                "section": excerpt.get("section"),
                "excerpt": excerpt.get("excerpt"),
                "evidence_id": excerpt.get("evidence_id"),
            }
        )

    # --- Latest IR news -------------------------------------------------------
    ir_block = eq.get("ir_news") if isinstance(eq.get("ir_news"), dict) else {}
    ir_items: list[dict] = []
    if isinstance(ir_block.get("items"), list):
        ir_items = ir_block["items"]
    elif isinstance(ir_block.get("news"), list):
        ir_items = ir_block["news"]
    elif isinstance(eq.get("ir_news"), list):
        ir_items = eq["ir_news"]
    news_items: list[dict] = []
    for item in sorted((i for i in ir_items if isinstance(i, dict)), key=lambda row: str(row.get("published_at") or ""), reverse=True)[:5]:
        evidence_id = item.get("evidence_id") or _evidence_id("ir_news", ticker, item.get("document_id") or item.get("title"), item.get("published_at"))
        news_items.append(
            {
                "kind": "ir_news",
                "published_at": item.get("published_at"),
                "title": item.get("title"),
                "url": item.get("url"),
                "summary": item.get("summary"),
                "evidence_id": evidence_id,
            }
        )

    items = kpi_changes + guidance_revisions + commentary + news_items
    return {
        "provider": "Equibles",
        "as_of": cutoff.isoformat(),
        "cutoff": cutoff.isoformat(),
        "operating_kpi_changes": kpi_changes,
        "guidance_revisions": guidance_revisions,
        "management_commentary": commentary,
        "ir_news": news_items,
        "items": items,
        "counts": {
            "operating_kpi_changes": len(kpi_changes),
            "guidance_revisions": len(guidance_revisions),
            "management_commentary": len(commentary),
            "ir_news": len(news_items),
        },
        "limitations": limitations,
    }


# --------------------------------------------------------------------------
# 9) Capital-allocation augmentation
# --------------------------------------------------------------------------


def _history_metric_total(financial_package: dict | None, metric: str) -> tuple[float | None, int]:
    package = financial_package if isinstance(financial_package, dict) else {}
    inputs = package.get("company_inputs") if isinstance(package.get("company_inputs"), dict) else {}
    history = inputs.get("history") if isinstance(inputs.get("history"), list) else []
    values: list[float] = []
    for row in history:
        if isinstance(row, dict):
            value = _num((row.get("metrics") or {}).get(metric))
            if value is not None:
                values.append(value)
    return (round(sum(values), 6), len(values)) if values else (None, 0)


def augment_capital_allocation_with_equibles(
    capital_allocation: dict | None,
    equibles_doc: dict | None,
    financial_package: dict | None = None,
) -> dict:
    """Add ``equibles_per_share_economics`` to a capital-allocation result.

    The input result is copied, never mutated in place, and no forecast,
    expected-return or valuation field is touched. Buybacks are described as
    a net share-count reduction only when share-count evidence shows one;
    ATM authorizations are kept strictly separate from executed sales.
    """
    eq = equibles_doc if isinstance(equibles_doc, dict) else {}
    base: dict[str, Any] = dict(capital_allocation) if isinstance(capital_allocation, dict) else {}
    totals = base.get("totals") if isinstance(base.get("totals"), dict) else {}

    def _total(metric: str) -> tuple[float | None, int]:
        value = _num(totals.get(metric))
        if value is not None:
            return value, 0
        return _history_metric_total(financial_package, metric)

    buybacks_total, buyback_periods = _total("buybacks")
    sbc_total, sbc_periods = _total("sbc")
    share_evolution = base.get("share_evolution") if isinstance(base.get("share_evolution"), dict) else None
    buybacks_minus_sbc = round(buybacks_total - sbc_total, 6) if buybacks_total is not None and sbc_total is not None else None
    buybacks_over_sbc = round(buybacks_total / sbc_total, 6) if buybacks_total is not None and sbc_total not in (None, 0, 0.0) else None

    shareholder_returns = eq.get("shareholder_returns") if isinstance(eq.get("shareholder_returns"), dict) else {}
    atm_block = shareholder_returns.get("atm_programs") if isinstance(shareholder_returns.get("atm_programs"), dict) else None
    if isinstance(shareholder_returns.get("atm_programs"), list):
        atm_block = {"programs": shareholder_returns["atm_programs"]}
    atm_programs = (atm_block or {}).get("programs") if isinstance(atm_block, dict) else []
    atm_programs = [p for p in (atm_programs or []) if isinstance(p, dict)]
    atm_summary = {
        "program_count": len(atm_programs),
        "capacity_amounts": [p.get("capacity_amount") for p in atm_programs],
        "capacity_shares": [p.get("capacity_shares") for p in atm_programs],
        "sold_amounts_disclosed": [p.get("sold_amount") for p in atm_programs if p.get("sold_amount") is not None],
        "sold_shares_disclosed": [p.get("sold_shares") for p in atm_programs if p.get("sold_shares") is not None],
        "remaining_amounts": [p.get("remaining_amount") for p in atm_programs if p.get("remaining_amount") is not None],
        "remaining_shares": [p.get("remaining_shares") for p in atm_programs if p.get("remaining_shares") is not None],
        "basis": "ATM authorizations/capacity are reported separately from explicitly disclosed executed sales; remaining capacity is as reported with its own as-of dates.",
    }
    buybacks_block = shareholder_returns.get("buybacks") if isinstance(shareholder_returns.get("buybacks"), dict) else {}

    observations: list[str] = []
    limitations: list[str] = []
    if buybacks_total is not None and sbc_total is not None:
        observations.append(
            f"Cumulative buybacks {buybacks_total:g} versus cumulative SBC {sbc_total:g} (buybacks minus SBC {buybacks_minus_sbc:g}); "
            "this cash comparison shows the SBC offset scale but does not by itself prove a net share-count reduction."
        )
    elif buybacks_total is not None:
        observations.append(f"Cumulative buybacks {buybacks_total:g} are reported; no SBC total is available for an offset comparison.")
    if buybacks_block:
        observations.append(
            "Buyback program authorizations are not executed repurchases; executed buyback history is reported separately from program capacity/remaining authorization."
        )
    if atm_programs:
        observations.append(
            f"{len(atm_programs)} ATM program(s) are on record: capacity authorizes issuance, while sold amounts "
            f"({atm_summary['sold_amounts_disclosed'] or 'none disclosed'}) reflect only explicitly reported execution."
        )
    if share_evolution and share_evolution.get("net_reduction_pct") is not None:
        reduction = float(share_evolution["net_reduction_pct"])
        observations.append(
            f"Reported share count {'decreased' if reduction > 0 else 'did not decrease'} by {abs(reduction) * 100:.1f}% over "
            f"{share_evolution.get('first_period')} to {share_evolution.get('last_period')} on the reported share-count basis."
        )
    else:
        limitations.append("no share-count evolution evidence is available, so buybacks are not described as a net share-count reduction")
    if sbc_total is None:
        limitations.append("SBC total unavailable; buybacks_over_sbc is not computed and missing SBC is not treated as zero")
    if buybacks_total is None:
        limitations.append("buyback total unavailable in capital-allocation history and Equibles return inputs; no buyback total is inferred")
    if not atm_programs:
        limitations.append("ATM program data not acquired in this Equibles document; no ATM authorization or issuance is inferred")

    record = {
        "provider": "Equibles",
        "as_of": eq.get("as_of"),
        "buybacks_total": buybacks_total,
        "buyback_history_periods": buyback_periods or None,
        "sbc_total": sbc_total,
        "sbc_history_periods": sbc_periods or None,
        "buybacks_minus_sbc": buybacks_minus_sbc,
        "buybacks_over_sbc": buybacks_over_sbc,
        "share_evolution": share_evolution,
        "executed_buyback_history_rows_added": buybacks_block.get("executed_history_added") if buybacks_block else None,
        "buyback_authorization": (
            {
                "authorized_amount": buybacks_block.get("authorized_amount"),
                "authorized_unit": buybacks_block.get("authorized_unit"),
                "authorized_as_of": buybacks_block.get("authorized_as_of"),
                "remaining_authorized_amount": buybacks_block.get("remaining_authorized_amount"),
                "remaining_authorized_as_of": buybacks_block.get("remaining_authorized_as_of"),
            }
            if buybacks_block
            else None
        ),
        "atm_programs": atm_summary,
        "observations": observations,
        "limitations": limitations,
        "scope": "factual per-share economics augmentation only; expected returns, forecasts and valuation are not altered",
    }
    base["equibles_per_share_economics"] = record
    return base


__all__ = [
    "STATEMENT_GAP_METRICS",
    "augment_capital_allocation_with_equibles",
    "build_change_summary",
    "build_earnings_brief_evidence",
    "build_guidance_scorecard",
    "extend_debt_profile",
    "merge_equibles_statement",
    "normalise_atm_programs",
    "normalise_executive_compensation",
    "normalise_insider_ownership",
    "normalise_ir_news",
    "normalise_non_gaap_bridge",
    "normalise_shareholder_votes",
    "statement_gap_metrics",
]
