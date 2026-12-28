"""Equibles response normalization and production enrichment.

This module is the provider-specific boundary: it interprets Equibles payloads and maps them into
the existing canonical financial package, evidence records, operating-history observations,
shareholder-return inputs, governance records, peer/risk scopes and post-freeze estimate
comparisons. It owns no HTTP transport, cache, quota, valuation, forecasting, guidance or red-flag
engine; those remain the shared implementations.
"""

from __future__ import annotations

# Provider normalization spans several schemas and orchestration steps by design; keep the
# complexity suppressions local to this provider boundary rather than altering shared modules.
# pylint: disable=too-many-lines,too-many-locals,too-many-branches,too-many-statements,too-many-return-statements,too-many-nested-blocks
import calendar
import hashlib
import json
import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

from ..config import env
from ..data.http import OfflineTransport
from ..errors import AuthenticationError, MissingDataError, ProviderError, QuotaExhaustedError, TransientProviderError
from ..resources import data_json
from .equibles_research import (  # noqa: F401  (re-exported provider research normalizations)
    augment_capital_allocation_with_equibles,
    build_change_summary,
    build_earnings_brief_evidence,
    build_guidance_scorecard,
    extend_debt_profile,
    merge_equibles_statement,
    normalise_atm_programs,
    normalise_executive_compensation,
    normalise_insider_ownership,
    normalise_ir_news,
    normalise_non_gaap_bridge,
    normalise_shareholder_votes,
    statement_gap_metrics,
)
from .support import values_close

_FACT_TOLERANCE_ABS_M = 0.5
_FACT_TOLERANCE_REL = 0.005
_KPI_WINDOW_DAYS = 12 * 366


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


def response_provenance(response: Any) -> dict:
    """Compact acquisition provenance without request headers or credentials."""
    url = str(getattr(response, "url", "") or "")
    return {
        "provider": "Equibles",
        "source_url": url,
        "retrieved_at": getattr(response, "retrieved_at", None).isoformat() if getattr(response, "retrieved_at", None) else None,
        "sha256": getattr(response, "sha256", None),
        "from_cache": bool(getattr(response, "from_cache", False)),
        "stale": bool(getattr(response, "stale", False)),
        "status": int(getattr(response, "status", 0) or 0),
    }


def _evidence_id(*parts: Any) -> str:
    digest = hashlib.sha256("|".join(str(part) for part in parts).encode("utf-8")).hexdigest()[:16]
    return f"equ-{digest}"


def load_concept_map() -> dict:
    """Load the data-driven Equibles->canonical metric mapping."""
    return data_json("analysis/equibles_concept_map.json")


def _eligible_annual_records(fact: dict, as_of: date) -> list[dict]:
    records = [row for row in fact.get("annual") or [] if isinstance(row, dict)]
    eligible = []
    for row in records:
        period_end = _clean_date(row.get("periodEnd"))
        filed = _clean_date(row.get("filedDate"))
        if period_end is None or filed is None or period_end > as_of or filed > as_of:
            continue
        if str(row.get("fiscalPeriod") or "").upper().startswith("FY") or row.get("isComparableAnnual") is True:
            eligible.append(row)
    return eligible


def _latest_fact_record(fact: dict, as_of: date) -> dict | None:
    records = _eligible_annual_records(fact, as_of)
    if not records:
        return None
    # Prefer comparable annual records, then latest period, then latest filing (restatements).
    records.sort(
        key=lambda row: (
            1 if row.get("isComparableAnnual") is True else 0,
            str(row.get("periodEnd") or ""),
            str(row.get("filedDate") or ""),
            str(row.get("documentId") or ""),
        )
    )
    return records[-1]


def _scaled_fact_value(raw_value: float, unit_kind: str) -> float:
    if unit_kind == "currency_per_share":
        return float(raw_value)
    return float(raw_value) / 1e6


def _infer_share_scale(raw_value: float | None, existing_candidates: list[float]) -> tuple[float | None, str]:
    """Infer a provider share-count scale without silently accepting an implausible unit.

    Equibles reports share counts with unit ``shares``, but at least one issuer reports the value
    already expressed in millions under that unit. When an existing canonical observation is
    available, a consistent factor among {raw shares, thousands, millions} is corroborated; otherwise
    a raw count >= 1 million is converted from shares to millions and smaller ambiguous values are
    rejected rather than guessed.
    """
    if raw_value is None:
        return None, "missing_value"
    for candidate in existing_candidates:
        if candidate is None or abs(candidate) <= 0:
            continue
        for factor in (1e-6, 1e-3, 1.0):
            if _values_close(float(raw_value) * factor, float(candidate), abs_tol=0.5, rel_tol=0.005):
                return factor, "inferred_from_existing_canonical_observation"
    if abs(float(raw_value)) >= 1_000_000:
        return 1e-6, "standard_shares_to_millions"
    return None, "ambiguous_share_scale_rejected"


def _currency_from_unit(unit: str) -> str | None:
    text = str(unit or "").strip().upper()
    head = text.split("/", 1)[0].strip()
    if re.fullmatch(r"[A-Z]{3}", head):
        return head
    return None


def _values_close(left: float, right: float, *, abs_tol: float = _FACT_TOLERANCE_ABS_M, rel_tol: float = _FACT_TOLERANCE_REL) -> bool:
    return values_close(left, right, abs_tol=abs_tol, rel_tol=rel_tol, floor=1.0)


def _fact_source(concept: str, record: dict, unit: str, provenance: dict) -> dict:
    return {
        "provider": "Equibles",
        "concept": concept,
        "unit": unit,
        "form": record.get("form"),
        "filed": record.get("filedDate"),
        "period_end": record.get("periodEnd"),
        "document_id": record.get("documentId"),
        "source_url": provenance.get("source_url"),
        "retrieved_at": provenance.get("retrieved_at"),
        "sha256": provenance.get("sha256"),
    }


def merge_equibles_facts(
    package: dict,
    payload: dict,
    provenance: dict,
    *,
    as_of: datetime | date | str | None,
) -> dict:
    """Merge Equibles financial-facts observations into the canonical financial package.

    Existing SEC-derived observations are authoritative and never overwritten. Equibles fills
    missing canonical metrics and history periods, corroborates matching values, and records
    disagreements as conflicts for investigation. Point-in-time filtering requires both
    periodEnd <= as_of and filedDate <= as_of.
    """
    cutoff = _as_of_date(as_of)
    concept_map = load_concept_map()
    mappings: dict = concept_map.get("facts") or {}
    history_metrics = set(concept_map.get("history_metrics") or [])
    history_source_concepts: dict = concept_map.get("history_source_concepts") or {}
    inputs = package.setdefault("company_inputs", {})
    actuals = inputs.setdefault("actuals", {})
    facts_block = inputs.setdefault("facts", {})
    history = inputs.setdefault("history", [])
    claim_evidence = actuals.setdefault("claim_evidence", {}) if isinstance(actuals.get("claim_evidence"), dict) else {}
    if not isinstance(actuals.get("claim_evidence"), dict):
        actuals["claim_evidence"] = claim_evidence
    package_currency = str(package.get("reporting_currency") or "").upper() or None
    inputs_currency = str(inputs.get("reporting_currency") or "").upper() or None
    unit_currency = None
    unit_text = str(inputs.get("unit") or "").strip().upper()
    if re.fullmatch(r"[A-Z]{3}_M", unit_text):
        unit_currency = unit_text[:3]
    reporting_currency = inputs_currency or unit_currency or package_currency
    currency_context_inconsistent = len({item for item in (package_currency, inputs_currency, unit_currency) if item}) > 1
    quality = package.get("financial_data_quality") if isinstance(package.get("financial_data_quality"), dict) else {}
    annual_filing = inputs.get("annual_filing") if isinstance(inputs.get("annual_filing"), dict) else {}
    anchor_period = _clean_date(quality.get("annual_report_date") or annual_filing.get("report_date") or annual_filing.get("period_end"))
    if anchor_period is None:
        metric_periods = [
            _clean_date(row.get("period_end")) for row in history if isinstance(row, dict) and isinstance(row.get("metrics"), dict) and any(value is not None for value in row["metrics"].values())
        ]
        metric_periods = [item for item in metric_periods if item is not None and item <= cutoff]
        if metric_periods:
            anchor_period = max(metric_periods)
    recovery_conflicts = (inputs.get("financial_evidence_recovery") or {}).get("conflicts") if isinstance(inputs.get("financial_evidence_recovery"), dict) else []

    summary: dict[str, Any] = {
        "provider": "Equibles",
        "endpoint": "/stocks/{ticker}/financial-facts",
        "provenance": provenance,
        "as_of": cutoff.isoformat(),
        "company_facts_through": payload.get("companyFactsThrough"),
        "anchor_period_end": anchor_period.isoformat() if anchor_period else None,
        "package_reporting_currency": package_currency,
        "canonical_inputs_currency": reporting_currency,
        "currency_context": "inconsistent_package_and_inputs_currency" if currency_context_inconsistent else "consistent",
        "source_independence": "issuer_filing_extraction_not_independent_of_issuer_filings",
        "common_source_lineage": {
            "provider_source": "issuer filings (SEC/ESEF/company releases) extracted by Equibles",
            "independent_of_existing_filings": False,
            "downstream_deduplication": (
                "evidence records preserve Equibles provenance; same-filing facts are not treated as independent corroboration; promise ledger keys deduplicate repeated guidance"
            ),
        },
        "accepted_actuals": [],
        "corroborated_actuals": [],
        "conflicting_actuals": [],
        "accepted_history": [],
        "corroborated_history": [],
        "conflicting_history": [],
        "rejected": [],
        "limitations": [],
        "derived": [],
    }

    fact_by_concept: dict[str, dict] = {}
    for entry in payload.get("data") or []:
        if isinstance(entry, dict) and entry.get("concept"):
            fact_by_concept[str(entry["concept"])] = entry

    resolved_units: dict[str, str] = {}
    # Existing canonical share observations provide scale evidence without overwriting values.
    existing_share_candidates: dict[str, list[float]] = {}
    for share_metric in ("diluted_shares", "weighted_average_shares_basic", "shares_outstanding"):
        candidates: list[float] = []
        existing_actual = actuals.get(share_metric)
        if isinstance(existing_actual, (int, float)) and not isinstance(existing_actual, bool):
            candidates.append(float(existing_actual))
        for hist_row in history:
            if not isinstance(hist_row, dict):
                continue
            hist_value = (hist_row.get("metrics") or {}).get(share_metric)
            if isinstance(hist_value, (int, float)) and not isinstance(hist_value, bool):
                candidates.append(float(hist_value))
        existing_share_candidates[share_metric] = candidates
    for concept, mapping in mappings.items():
        entry = fact_by_concept.get(concept)
        if not entry:
            continue
        unit = str(entry.get("unit") or "").strip()
        unit_kind = str(mapping.get("unit") or "currency")
        metric = str(mapping.get("metric") or "")
        if not metric:
            continue
        currency = _currency_from_unit(unit)
        if unit_kind in {"currency", "currency_per_share"} and currency:
            if currency_context_inconsistent:
                summary["rejected"].append(
                    {
                        "concept": concept,
                        "metric": metric,
                        "reason": "currency_context_inconsistent",
                        "provider_currency": currency,
                        "package_reporting_currency": package_currency,
                        "canonical_inputs_currency": reporting_currency,
                    }
                )
                continue
            if reporting_currency and currency != reporting_currency:
                summary["rejected"].append(
                    {
                        "concept": concept,
                        "metric": metric,
                        "reason": "currency_mismatch",
                        "provider_currency": currency,
                        "reporting_currency": reporting_currency,
                    }
                )
                continue
        if unit_kind in {"currency", "currency_per_share"} and currency:
            resolved_units[metric] = currency
        share_factor = 1e-6
        if unit_kind == "shares":
            scale_probe = _latest_fact_record(entry, cutoff)
            probe_raw = scale_probe.get("value") if scale_probe else None
            try:
                probe_float = float(probe_raw) if probe_raw is not None else None
            except (TypeError, ValueError):
                probe_float = None
            share_factor, scale_basis = _infer_share_scale(probe_float, existing_share_candidates.get(metric, []))
            if share_factor is None:
                summary["rejected"].append(
                    {
                        "concept": concept,
                        "metric": metric,
                        "reason": scale_basis,
                        "raw_value": probe_raw,
                        "unit": unit,
                    }
                )
                continue
            if share_factor != 1e-6:
                summary["limitations"].append(f"{metric} concept {concept} reported raw value {probe_raw} with unit {unit}; scale factor {share_factor:g} {scale_basis}")
        # History rows across all eligible annual periods (restatements choose latest filed).
        history_by_period: dict[str, dict] = {}
        for record in _eligible_annual_records(entry, cutoff):
            period_end = str(record.get("periodEnd"))
            existing = history_by_period.get(period_end)
            if existing is None or (str(record.get("filedDate") or ""), str(record.get("documentId") or "")) > (
                str(existing.get("filedDate") or ""),
                str(existing.get("documentId") or ""),
            ):
                history_by_period[period_end] = record

        latest = _latest_fact_record(entry, cutoff)
        if latest is None:
            continue
        latest_period = _clean_date(latest.get("periodEnd"))
        if anchor_period is not None and latest_period is not None and (anchor_period - latest_period).days > 400:
            summary["rejected"].append(
                {
                    "concept": concept,
                    "metric": metric,
                    "reason": "stale_concept_period",
                    "period_end": latest.get("periodEnd"),
                    "anchor_period_end": anchor_period.isoformat(),
                    "coverage_note": entry.get("coverageNote"),
                }
            )
            continue
        raw = latest.get("value")
        if raw is None:
            continue
        try:
            value = round(float(raw) * share_factor if unit_kind == "shares" else _scaled_fact_value(float(raw), unit_kind), 6)
        except (TypeError, ValueError):
            continue
        source = _fact_source(concept, latest, unit, provenance)
        existing_value = actuals.get(metric)
        if isinstance(existing_value, bool):
            existing_value = None
        if existing_value is None:
            actuals[metric] = value
            status = "verified_zero" if value == 0 else "directly_verified"
            claim_evidence[metric] = {
                "status": status,
                "value_m": value,
                "basis": (
                    f"Equibles financial-facts concept '{concept}' reported {value:g} "
                    f"for period ending {latest.get('periodEnd')} (filed {latest.get('filedDate')}, "
                    f"{latest.get('form') or 'filing'}), unit {unit}; source is issuer filing extraction."
                ),
                "provider": "Equibles",
                "source": source,
                "period_end": latest.get("periodEnd"),
                "filed": latest.get("filedDate"),
                "concept": concept,
                "source_independence": "issuer_filing_extraction",
                "unit_scale_factor": share_factor if unit_kind == "shares" else (1.0 if unit_kind == "currency_per_share" else 1e-6),
            }
            summary["accepted_actuals"].append(metric)
        else:
            try:
                existing_float = float(existing_value)
            except (TypeError, ValueError):
                existing_float = None
            if existing_float is not None and _values_close(existing_float, value):
                summary["corroborated_actuals"].append(metric)
            else:
                matches_recovery = any(
                    isinstance(rc, dict) and rc.get("metric") == metric and isinstance(rc.get("recovered"), (int, float)) and _values_close(float(rc["recovered"]), value)
                    for rc in (recovery_conflicts or [])
                )
                summary["conflicting_actuals"].append(
                    {
                        "metric": metric,
                        "existing_value_m": existing_float,
                        "equibles_value_m": value,
                        "equibles_source": source,
                        "resolution": "existing_authoritative_value_retained",
                        "matches_existing_recovery_value": matches_recovery,
                        "interpretation": (
                            "Equibles agrees with the existing SEC recovery candidate; the package's existing value is retained and the discrepancy remains disclosed for investigation"
                            if matches_recovery
                            else "provider disagreement requires investigation; no averaging or silent substitution performed"
                        ),
                    }
                )
        if metric not in facts_block:
            facts_block[metric] = {
                "raw_value": raw,
                "value_m": value,
                "unit": unit,
                "period_end": latest.get("periodEnd"),
                "period_start": latest.get("periodStart"),
                "filed": latest.get("filedDate"),
                "form": latest.get("form"),
                "original_tag": f"equibles:{concept}",
                "taxonomy": "equibles",
                "provider": "Equibles",
                "source_url": provenance.get("source_url"),
                "sha256": provenance.get("sha256"),
                "unit_scale_factor": share_factor if unit_kind == "shares" else (1.0 if unit_kind == "currency_per_share" else 1e-6),
            }
        if metric not in history_metrics:
            continue
        source_concept = history_source_concepts.get(metric, concept)
        for period_end, record in sorted(history_by_period.items()):
            raw_hist = record.get("value")
            if raw_hist is None:
                continue
            try:
                hist_value = round(float(raw_hist) * share_factor if unit_kind == "shares" else _scaled_fact_value(float(raw_hist), unit_kind), 6)
            except (TypeError, ValueError):
                continue
            if metric in {"dividends_paid", "buybacks"}:
                hist_value = abs(hist_value)
            row = next(
                (item for item in history if isinstance(item, dict) and str(item.get("period_end")) == period_end),
                None,
            )
            if row is None:
                row = {"period_end": period_end, "metrics": {}, "sources": {}}
                history.append(row)
            row_metrics = row.setdefault("metrics", {})
            row_sources = row.setdefault("sources", {})
            existing_metric = row_metrics.get(metric)
            if existing_metric is None:
                row_metrics[metric] = hist_value
                row_sources[metric] = {
                    "filed": record.get("filedDate"),
                    "tag": f"equibles:{source_concept}",
                    "provider": "Equibles",
                    "concept": source_concept,
                    "form": record.get("form"),
                    "source_url": provenance.get("source_url"),
                    "sha256": provenance.get("sha256"),
                    "unit": unit,
                }
                summary["accepted_history"].append({"metric": metric, "period_end": period_end})
            else:
                try:
                    existing_hist = float(existing_metric)
                except (TypeError, ValueError):
                    existing_hist = None
                if existing_hist is not None and _values_close(existing_hist, hist_value, abs_tol=1.0):
                    summary["corroborated_history"].append({"metric": metric, "period_end": period_end})
                else:
                    summary["conflicting_history"].append(
                        {
                            "metric": metric,
                            "period_end": period_end,
                            "existing_value": existing_hist,
                            "equibles_value": hist_value,
                            "resolution": "existing_authoritative_value_retained",
                        }
                    )
            # Keep a deterministic order and de-duplicate identical rows (same period_end).
    # Deterministic history ordering and duplicate-period collapse.
    unique_history: dict[str, dict] = {}
    for row in history:
        if not isinstance(row, dict):
            continue
        key = str(row.get("period_end") or "")
        if key and key in unique_history:
            base = unique_history[key]
            for metric, value in (row.get("metrics") or {}).items():
                base.setdefault("metrics", {}).setdefault(metric, value)
            for metric, value in (row.get("sources") or {}).items():
                base.setdefault("sources", {}).setdefault(metric, value)
        else:
            unique_history[key] = row
    inputs["history"] = [unique_history[key] for key in sorted(unique_history)]

    # Derived total debt only when both current and non-current borrowings have explicit observations
    # (including reported zero); a missing component is never inferred as zero.
    debt_map = concept_map.get("debt_components") or {}
    derived_metric = str(debt_map.get("derived_metric") or "total_debt")
    debt_entries = {}
    debt_ok = True
    for part in ("current", "noncurrent"):
        concept = debt_map.get(part)
        entry = fact_by_concept.get(str(concept)) if concept else None
        if not entry:
            debt_ok = False
            break
        unit = str(entry.get("unit") or "").strip()
        currency = _currency_from_unit(unit)
        if reporting_currency and currency and currency != reporting_currency:
            debt_ok = False
            summary["limitations"].append(f"debt component {concept} currency {currency} differs from reporting currency {reporting_currency}; not converted")
            break
        latest = _latest_fact_record(entry, cutoff)
        if latest is None or latest.get("value") is None:
            debt_ok = False
            break
        latest_period = _clean_date(latest.get("periodEnd"))
        if anchor_period is not None and latest_period is not None and (anchor_period - latest_period).days > 400:
            debt_ok = False
            summary["limitations"].append(f"debt component {concept} latest period {latest.get('periodEnd')} is stale relative to anchor {anchor_period.isoformat()}; not used")
            break
        try:
            value = round(float(latest["value"]) / 1e6, 6)
        except (TypeError, ValueError):
            debt_ok = False
            break
        debt_entries[part] = (concept, latest, value, unit)
    if debt_ok and len(debt_entries) == 2:
        total = round(debt_entries["current"][2] + debt_entries["noncurrent"][2], 6)
        baseline_period = max(str(debt_entries["current"][1].get("periodEnd") or ""), str(debt_entries["noncurrent"][1].get("periodEnd") or ""))
        components_aligned = str(debt_entries["current"][1].get("periodEnd") or "") == str(debt_entries["noncurrent"][1].get("periodEnd") or "")
        if components_aligned:
            existing_debt = actuals.get(derived_metric)
            source_detail = {
                "current": _fact_source(debt_entries["current"][0], debt_entries["current"][1], debt_entries["current"][3], provenance),
                "noncurrent": _fact_source(debt_entries["noncurrent"][0], debt_entries["noncurrent"][1], debt_entries["noncurrent"][3], provenance),
            }
            if existing_debt is None:
                actuals[derived_metric] = total
                derived_metrics = actuals.setdefault("derived_metrics", {}) if isinstance(actuals.get("derived_metrics"), dict) else {}
                actuals["derived_metrics"] = derived_metrics
                derived_metrics[derived_metric] = "equibles:short-term-debt+long-term-debt"
                claim_evidence[derived_metric] = {
                    "status": "independently_derived",
                    "value_m": total,
                    "basis": (
                        "Equibles financial-facts short-term-debt + long-term-debt for the same period ending "
                        f"{baseline_period}; both components are reported (zero values are explicit, not inferred); "
                        "no finance-lease inclusion flag was exposed, so lease overlap must be assessed separately."
                    ),
                    "provider": "Equibles",
                    "source": source_detail,
                    "period_end": baseline_period,
                    "source_independence": "issuer_filing_extraction",
                }
                summary["accepted_actuals"].append(derived_metric)
                summary["derived"].append({"metric": derived_metric, "value_m": total, "period_end": baseline_period, "formula": "short-term-debt + long-term-debt"})
            else:
                try:
                    existing_float = float(existing_debt)
                except (TypeError, ValueError):
                    existing_float = None
                if existing_float is not None and _values_close(existing_float, total):
                    summary["corroborated_actuals"].append(derived_metric)
                else:
                    summary["conflicting_actuals"].append(
                        {
                            "metric": derived_metric,
                            "existing_value_m": existing_float,
                            "equibles_value_m": total,
                            "equibles_source": source_detail,
                            "resolution": "existing_authoritative_value_retained",
                        }
                    )
        else:
            summary["limitations"].append(
                f"debt components have different period ends ({debt_entries['current'][1].get('periodEnd')} vs {debt_entries['noncurrent'][1].get('periodEnd')}); combined total_debt not derived"
            )
    elif any(fact_by_concept.get(str(debt_map.get(part))) for part in ("current", "noncurrent")):
        summary["limitations"].append("only one debt component had an eligible observation; total_debt not derived without both components")

    inputs.setdefault("source_urls", {})["equibles_financial_facts"] = provenance.get("source_url")
    inputs["equibles_financial_facts"] = summary
    package.setdefault("equibles_enrichment", {})["financial_facts"] = summary
    return summary


def _revenue_group(
    block: dict,
    *,
    kind: str,
    axis: str,
    cutoff: date,
    consolidated: dict[str, float],
) -> dict | None:
    if not isinstance(block, dict):
        return None
    period_ends = [str(item) for item in (block.get("periodEnds") or [])]
    members = [member for member in (block.get("members") or []) if isinstance(member, dict)]
    if not period_ends or not members:
        return None
    eligible_indices = [index for index, period_end in enumerate(period_ends) if (_clean_date(period_end) or date.max) <= cutoff]
    if not eligible_indices:
        return None
    selected_index = None
    for index in reversed(eligible_indices):
        values = [member.get("values", [None] * len(period_ends))[index] if index < len(member.get("values") or []) else None for member in members]
        if sum(1 for value in values if isinstance(value, (int, float))) >= 1:
            selected_index = index
            break
    if selected_index is None:
        return None
    period_end = period_ends[selected_index]
    member_rows = []
    for member in members:
        values = member.get("values") or []
        raw = values[selected_index] if selected_index < len(values) else None
        if not isinstance(raw, (int, float)):
            continue
        label = str(member.get("label") or member.get("member") or "").strip()
        if not label or label.lower() in {"total", "total revenue", "total revenues", "consolidated"}:
            continue
        member_rows.append(
            {
                "member_name": label,
                "member": member.get("member"),
                "value_m": round(float(raw) / 1e6, 6),
                "possible_subtotal": False,
            }
        )
    if not member_rows:
        return None
    member_sum = round(sum(row["value_m"] for row in member_rows), 6)
    consolidated_value = consolidated.get(period_end)
    reconciliation: dict[str, Any] = {"source": "equibles_revenue_breakdown", "member_sum_m": member_sum, "period_end": period_end}
    if consolidated_value is not None:
        diff = round(member_sum - consolidated_value, 6)
        rel = abs(diff) / max(abs(consolidated_value), abs(member_sum), 1.0)
        reconciled = abs(diff) <= max(1.0, rel * 0.005)
        reconciliation.update(
            {
                "status": "reconciled" if reconciled else "material_difference",
                "consolidated_revenue_m": round(consolidated_value, 6),
                "difference_m": diff,
                "relative_difference": round(rel, 8),
                "action": None if reconciled else "no_plug_applied",
            }
        )
    else:
        reconciliation.update({"status": "not_checked", "reason": "no same-period consolidated revenue reported"})
    return {
        "kind": kind,
        "axis": axis,
        "concept": "EquiblesRevenueBreakdown",
        "period_end": period_end,
        "members": member_rows,
        "reconciliation": reconciliation,
        "source": "equibles_revenue_breakdown",
        "source_url": None,
        "available_at": None,
        "other_dimensions": [],
    }


def attach_equibles_revenue_breakdown(
    package: dict,
    payload: dict,
    provenance: dict,
    *,
    as_of: datetime | date | str | None,
) -> dict:
    """Attach Equibles revenue breakdown groups to the existing inline dimensional structures."""
    cutoff = _as_of_date(as_of)
    consolidated: dict[str, float] = {}
    for row in payload.get("consolidatedRevenue") or []:
        if not isinstance(row, dict):
            continue
        period_end = str(row.get("periodEnd") or "")
        value = row.get("value")
        if period_end and isinstance(value, (int, float)):
            consolidated[period_end] = float(value) / 1e6
    summary: dict[str, Any] = {
        "provider": "Equibles",
        "endpoint": "/stocks/{ticker}/revenue-breakdown",
        "provenance": provenance,
        "as_of": cutoff.isoformat(),
        "attached": [],
        "skipped_existing": [],
        "limitations": [],
    }
    existing_segments = package.setdefault("segment_financials", [])
    existing_geo = package.setdefault("geography_revenue", [])
    if any(isinstance(group, dict) and group.get("kind") == "segment" and (group.get("reconciliation") or {}).get("status") == "reconciled" for group in existing_segments):
        summary["skipped_existing"].append("segment_financials")
    else:
        group = _revenue_group(payload.get("segments") or {}, kind="segment", axis="BusinessSegment", cutoff=cutoff, consolidated=consolidated)
        if group:
            group["source_url"] = provenance.get("source_url")
            group["available_at"] = provenance.get("retrieved_at") or f"{cutoff.isoformat()}T00:00:00+00:00"
            existing_segments.append(group)
            summary["attached"].append(
                {
                    "kind": "segment",
                    "period_end": group["period_end"],
                    "members": len(group["members"]),
                    "reconciliation": group["reconciliation"]["status"],
                    "difference_m": group["reconciliation"].get("difference_m"),
                }
            )
        else:
            summary["limitations"].append("no eligible segment revenue periods")
    if any(isinstance(group, dict) and group.get("kind") == "geography" and (group.get("reconciliation") or {}).get("status") == "reconciled" for group in existing_geo):
        summary["skipped_existing"].append("geography_revenue")
    else:
        geo = _revenue_group(payload.get("geographies") or {}, kind="geography", axis="Geography", cutoff=cutoff, consolidated=consolidated)
        if geo:
            geo["source_url"] = provenance.get("source_url")
            geo["available_at"] = provenance.get("retrieved_at") or f"{cutoff.isoformat()}T00:00:00+00:00"
            existing_geo.append(geo)
            summary["attached"].append(
                {
                    "kind": "geography",
                    "period_end": geo["period_end"],
                    "members": len(geo["members"]),
                    "reconciliation": geo["reconciliation"]["status"],
                    "difference_m": geo["reconciliation"].get("difference_m"),
                }
            )
        else:
            summary["limitations"].append("no eligible geography revenue periods")
    package.setdefault("company_inputs", {}).setdefault("source_urls", {})["equibles_revenue_breakdown"] = provenance.get("source_url")
    package.setdefault("equibles_enrichment", {})["revenue_breakdown"] = summary
    return summary


# --- Operating KPI normalization -----------------------------------------------------------------

_CURRENCY_CODES = ("USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "SEK", "NOK", "DKK", "CNY", "HKD", "TWD", "INR", "BRL", "KRW", "MXN")


def _parse_kpi_unit(unit_text: str) -> tuple[str, float, str | None]:
    """Return (family, scale, currency) for an Equibles KPI unit string."""
    text = " ".join(str(unit_text or "").strip().lower().replace("/", " per ").split())
    currency = next((code for code in _CURRENCY_CODES if re.search(rf"\b{code.lower()}\b", text)), None)
    if "per share" in text or re.search(r"\bper share\b", text) or text.endswith(" per share"):
        return "currency_per_share", 1.0, currency
    if "percent" in text or "%" in text:
        return "fraction", 1.0, None
    if re.search(r"\bper (user|subscriber|customer|unit|seat|room|store|employee|ton|tonne|mw|shares?|barrel|ounce)\b", text):
        scale = 1e9 if "billion" in text else 1e6 if "million" in text else 1e3 if "thousand" in text else 1.0
        return "currency_per_unit", scale, currency
    if currency or text in {"dollars", "euros", "pounds"}:
        scale = 1e9 if "billion" in text else 1e6 if "million" in text else 1e3 if "thousand" in text else 1.0
        return "currency", scale, currency or ("USD" if "dollar" in text else "EUR" if "euro" in text else "GBP" if "pound" in text else None)
    if "billion" in text:
        return "count", 1e9, None
    if "million" in text:
        return "count", 1e6, None
    if "thousand" in text:
        return "count", 1e3, None
    return "count", 1.0, None


def _normalise_kpi_value(raw: float, unit_text: str, reporting_currency: str | None) -> tuple[float, str, str | None, str]:
    family, scale, currency = _parse_kpi_unit(unit_text)
    if family == "fraction":
        return round(float(raw) / 100.0, 8), "fraction", None, family
    if family == "currency_per_share":
        return float(raw), "usd_per_share" if (currency or reporting_currency or "USD") == "USD" else "per_share", currency or reporting_currency, family
    if family == "currency_per_unit":
        return float(raw), "currency_per_unit", currency or reporting_currency, family
    if family == "currency":
        # Equibles KPI tables state values in the unit/scale shown; convert to reporting-currency millions.
        return round(float(raw) * scale / 1e6, 6), "m", currency or reporting_currency, family
    # Counts keep magnitude with an explicit scale label; never silently relabel as currency.
    if scale == 1e9:
        return float(raw), "billions", None, family
    if scale == 1e6:
        return float(raw), "millions", None, family
    if scale == 1e3:
        return float(raw), "thousands", None, family
    return float(raw), "units", None, family


def _fiscal_year_end_date(fiscal_year: int, fiscal_year_end: str | None) -> date | None:
    if not fiscal_year_end:
        return None
    match = re.fullmatch(r"(\d{2})-(\d{2})", str(fiscal_year_end).strip())
    if not match:
        return None
    month, day = int(match.group(1)), int(match.group(2))
    try:
        return date(int(fiscal_year), month, day)
    except ValueError:
        return None


def _shift_months(value: date, months: int) -> date:
    month_index = value.year * 12 + (value.month - 1) + months
    year, month0 = divmod(month_index, 12)
    month = month0 + 1
    day = min(value.day, 28)
    return date(year, month, day)


def _resolve_kpi_period(
    point: dict,
    *,
    fiscal_year_end: str | None,
    known_period_ends: list[date],
) -> tuple[date | None, str | None]:
    explicit_end = _clean_date(point.get("periodEnd"))
    cadence_text = f"{point.get('periodCadence') or ''} {point.get('periodShape') or ''}".lower()
    fiscal_quarter = point.get("fiscalQuarter")
    company_fy = point.get("companyFiscalYear") or point.get("fiscalYear")
    if point.get("isAnnual") is True or "annual" in cadence_text:
        kind = "annual"
    elif "quarter" in cadence_text or (fiscal_quarter is not None and point.get("isAnnual") is not True):
        kind = "quarter"
    else:
        return None, None
    resolved = explicit_end
    if resolved is None and company_fy:
        fy_end = _fiscal_year_end_date(int(company_fy), fiscal_year_end)
        if fy_end:
            if kind == "annual":
                resolved = fy_end
            elif fiscal_quarter in (1, 2, 3, 4):
                months_back = (4 - int(fiscal_quarter)) * 3
                resolved = _shift_months(fy_end, -months_back)
    if resolved is None:
        return None, kind
    # Snap to a known financial period end when the derived fiscal-calendar date is within 20 days.
    if known_period_ends:
        nearest = min(known_period_ends, key=lambda item: abs((item - resolved).days))
        if abs((nearest - resolved).days) <= 20:
            resolved = nearest
    return resolved, kind


def normalise_equibles_kpis(
    payload: dict,
    provenance: dict,
    *,
    as_of: datetime | date | str | None,
    reporting_currency: str | None = None,
    fiscal_year_end: str | None = None,
    known_period_ends: list[str] | None = None,
) -> dict:
    """Normalize Equibles KPI series into compact observation points for operating history."""
    cutoff = _as_of_date(as_of)
    known_dates = [parsed for raw in (known_period_ends or []) if (parsed := _clean_date(raw))]
    points_out: list[dict] = []
    summary: dict[str, Any] = {
        "provider": "Equibles",
        "endpoint": "/stocks/{ticker}/kpis",
        "provenance": provenance,
        "as_of": cutoff.isoformat(),
        "series_count": 0,
        "points": 0,
        "skipped_points": 0,
        "limitations": [],
    }
    recent_cutoff = cutoff - timedelta(days=_KPI_WINDOW_DAYS)
    for item in payload.get("data") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        metric_key = str(item.get("metricKey") or "").strip()
        unit_text = str(item.get("unit") or "").strip()
        if not name or not metric_key:
            continue
        series_points = []
        for point in item.get("points") or []:
            if not isinstance(point, dict):
                continue
            filed = _clean_date(point.get("filedDate"))
            if filed is None or filed > cutoff:
                summary["skipped_points"] += 1
                continue
            raw_value = point.get("value")
            if not isinstance(raw_value, (int, float)):
                summary["skipped_points"] += 1
                continue
            period_end, period_kind = _resolve_kpi_period(point, fiscal_year_end=fiscal_year_end, known_period_ends=known_dates)
            if period_end is None or period_kind is None or period_end > cutoff or period_end < recent_cutoff:
                summary["skipped_points"] += 1
                continue
            value, unit, currency, family = _normalise_kpi_value(float(raw_value), unit_text, reporting_currency)
            if unit == "m" and currency and reporting_currency and currency != reporting_currency:
                # No silent FX conversion of operating KPI levels.
                summary["skipped_points"] += 1
                continue
            period_start = period_end - timedelta(days=364) if period_kind == "annual" else period_end - timedelta(days=91)
            source_quote = str(point.get("sourceQuote") or "").strip()
            if len(source_quote) > 600:
                source_quote = source_quote[:597].rstrip() + "..."
            series_points.append(
                {
                    "canonical_label": name,
                    "metric_key": metric_key,
                    "definition": name,
                    "value": value,
                    "raw_value": float(raw_value),
                    "unit_text": unit_text,
                    "unit": unit,
                    "unit_family": family,
                    "currency": currency,
                    "period_start": period_start.isoformat(),
                    "period_end": period_end.isoformat(),
                    "period_kind": period_kind,
                    "published_at": filed.isoformat() + "T00:00:00+00:00",
                    "available_at": filed.isoformat() + "T00:00:00+00:00",
                    "accounting_basis": "adjusted" if item.get("isNonGaap") is True else "reported",
                    "source": point.get("source"),
                    "source_form": point.get("sourceForm"),
                    "source_document_id": point.get("sourceDocumentId"),
                    "source_quote": source_quote,
                }
            )
        if not series_points:
            continue
        series_points.sort(key=lambda row: (row["period_end"], row["published_at"]))
        series_points = series_points[-20:]
        points_out.extend(series_points)
        summary["series_count"] += 1
        summary["points"] += len(series_points)
    summary["kpi_names"] = sorted({point["canonical_label"] for point in points_out})
    if summary["skipped_points"]:
        summary["limitations"].append(f"{summary['skipped_points']} KPI point(s) skipped for missing/incompatible fiscal period, unit/currency or publication after cutoff")
    return {"points": points_out, "summary": summary}


# --- Guidance / transcript / governance evidence ------------------------------------------------


def _normalise_period_text(period: str | None, fiscal_year: Any = None) -> str:
    text = str(period or "").strip()
    if not text:
        return ""

    # Expand two-digit fiscal years deterministically ("Q1 FY27" -> "Q1 FY2027").
    def _expand(match: re.Match) -> str:
        two = int(match.group(1))
        return f"FY{2000 + two if two < 70 else 1900 + two}"

    text = re.sub(r"\bFY\s?(\d{2})\b", _expand, text, flags=re.IGNORECASE)
    if fiscal_year and not re.search(r"\b(?:19|20)\d{2}\b", text):
        text = f"{text} FY{int(fiscal_year)}".strip()
    return text


_GUIDANCE_BASIS_LABELS = {
    "gaap": "GAAP",
    "nongaap": "non-GAAP",
    "ifrs": "IFRS",
    "nonifrs": "non-IFRS",
    "adjusted": "adjusted",
}


def _format_guidance_number(value: Any) -> str | None:
    if not isinstance(value, (int, float)):
        return None
    number = float(value)
    if abs(number) >= 1000:
        return f"{number:,.0f}"
    if number == int(number):
        return f"{number:.0f}"
    return f"{number:g}"


def _format_guidance_value(low: Any, high: Any, unit: str) -> str | None:
    if not isinstance(low, (int, float)) or not isinstance(high, (int, float)):
        return None
    unit_lower = str(unit or "").strip().lower()
    low_float, high_float = float(low), float(high)
    if "percent" in unit_lower or unit_lower in {"%", "pct"}:
        low_text = f"{low_float:g}%"
        high_text = f"{high_float:g}%"
        return low_text if low_text == high_text else f"{low_text} to {high_text}"
    if "share" in unit_lower or "/share" in unit_lower:
        low_text = f"${low_float:,.2f}"
        high_text = f"${high_float:,.2f}"
        return low_text if low_text == high_text else f"{low_text} to {high_text}"
    scale_suffix = ""
    scale = 1.0
    if "billion" in unit_lower:
        scale_suffix, scale = " billion", 1e9
    elif "million" in unit_lower:
        scale_suffix, scale = " million", 1e6
    elif "thousand" in unit_lower:
        scale_suffix, scale = " thousand", 1e3
    if "usd" in unit_lower or unit_lower.startswith("$") or "dollar" in unit_lower:
        low_scaled, high_scaled = low_float / scale, high_float / scale
        if scale == 1.0 and max(abs(low_scaled), abs(high_scaled)) >= 1e9:
            low_scaled, high_scaled, scale_suffix = low_float / 1e9, high_float / 1e9, " billion"
        elif scale == 1.0 and max(abs(low_scaled), abs(high_scaled)) >= 1e6:
            low_scaled, high_scaled, scale_suffix = low_float / 1e6, high_float / 1e6, " million"
        low_text = f"${low_scaled:,.2f}{scale_suffix}" if scale_suffix else f"${low_scaled:,.2f}"
        high_text = f"${high_scaled:,.2f}{scale_suffix}" if scale_suffix else f"${high_scaled:,.2f}"
        return low_text if low_text == high_text else f"{low_text} to {high_text}"
    low_text = f"{_format_guidance_number(low_float)}{(' ' + unit.strip()) if unit.strip() else ''}"
    high_text = f"{_format_guidance_number(high_float)}{(' ' + unit.strip()) if unit.strip() else ''}"
    return low_text if low_text == high_text else f"{low_text} to {high_text}"


def build_equibles_guidance_evidence(
    payload: dict,
    provenance: dict,
    *,
    company_id: str,
    ticker: str,
    as_of: datetime | date | str | None,
) -> dict:
    """Convert structured Equibles guidance rows into existing guidance evidence records.

    Each structured row becomes one normalized guidance sentence (period, accounting basis, metric and
    values) plus the verbatim provider quote retained in metadata for citation. The existing promise
    ledger parser is the only guidance parser; normalized labels prevent transcription/case variants
    (for example a provider's "Gap"/"non-gap" wording) from conflating GAAP and non-GAAP commitments.
    """
    cutoff = _as_of_date(as_of)
    rows = [row for row in (payload.get("data") or []) if isinstance(row, dict)]
    evidence = []
    scorecard_entries: list[dict] = []
    emitted: set[str] = set()
    for row in rows:
        filed = _clean_date(row.get("filedDate"))
        if filed is None or filed > cutoff:
            continue
        quote = str(row.get("quote") or "").strip()
        metric = str(row.get("metric") or "").strip()
        if not metric and not quote:
            continue
        period = _normalise_period_text(row.get("period"), row.get("fiscalYear"))
        basis_raw = str(row.get("basis") or "").strip()
        basis_key = re.sub(r"[^a-z]", "", basis_raw.lower())
        basis_label = _GUIDANCE_BASIS_LABELS.get(basis_key)
        basis_prefix = f"{basis_label} " if basis_label and basis_label != "adjusted" else ""
        value_phrase = _format_guidance_value(row.get("low"), row.get("high"), str(row.get("unit") or ""))
        if value_phrase is None:
            if not quote:
                continue
            # Fall back to the verbatim quote when structured bounds are absent.
            statement = f"{basis_prefix}Guidance for {period}: {quote}" if period else f"{basis_prefix}Guidance: {quote}"
        else:
            label = metric or str(row.get("metricKind") or "metric")
            statement = f"{basis_prefix}Guidance for {period}: {label} of {value_phrase}." if period else f"{basis_prefix}Guidance: {label} of {value_phrase}."
        fingerprint = f"{filed.isoformat()}|{statement}"
        if fingerprint in emitted:
            continue
        emitted.add(fingerprint)
        metric_summary = {
            "metric": row.get("metric"),
            "metric_kind": row.get("metricKind"),
            "low": row.get("low"),
            "high": row.get("high"),
            "midpoint": row.get("midpoint"),
            "unit": row.get("unit"),
            "basis": basis_raw or None,
            "period": period,
            "period_end": row.get("periodEnded"),
            "actual": row.get("actual"),
            "actual_verdict": row.get("actualVerdict"),
            "actual_is_derived": row.get("actualIsDerived"),
            "prior_actual": row.get("priorActual"),
            "change_vs_prior": row.get("changeVsPrior"),
        }
        guidance_evidence_id = _evidence_id("guidance", ticker, filed.isoformat(), statement, row.get("metric"), row.get("basis"))
        scorecard_entries.append(
            {
                **metric_summary,
                "filed_date": filed.isoformat(),
                "quote": quote,
                "evidence_id": guidance_evidence_id,
            }
        )
        evidence.append(
            {
                "evidence_id": guidance_evidence_id,
                "kind": "earnings_release_excerpt",
                "company_id": company_id,
                "ticker": ticker,
                "published_at": filed.isoformat() + "T00:00:00+00:00",
                "available_at": filed.isoformat() + "T00:00:00+00:00",
                "text": statement,
                "excerpt": quote or statement,
                "provider_quote": quote,
                "source_url": row.get("filingUrl") or provenance.get("source_url"),
                "source_locator": f"Equibles guidance {row.get('form') or 'earnings call'} {row.get('documentId') or ''}".strip(),
                "provider": "Equibles",
                "provider_endpoint": "/stocks/{ticker}/guidance",
                "provider_sha256": provenance.get("sha256"),
                "guidance_metric_rows": [metric_summary],
                "guidance_provenance": {
                    "provider": "Equibles",
                    "form": row.get("form"),
                    "document_id": row.get("documentId"),
                    "filed_date": str(row.get("filedDate") or ""),
                    "period": period,
                    "basis": basis_raw or None,
                    "actual": row.get("actual"),
                    "actual_verdict": row.get("actualVerdict"),
                    "actual_is_derived": row.get("actualIsDerived"),
                    "prior_actual": row.get("priorActual"),
                    "change_vs_prior": row.get("changeVsPrior"),
                },
                "actual": row.get("actual"),
                "actual_verdict": row.get("actualVerdict"),
                "actual_is_derived": row.get("actualIsDerived"),
                "prior_actual": row.get("priorActual"),
                "period_ended": row.get("periodEnded"),
                "change_vs_prior": row.get("changeVsPrior"),
            }
        )
    return {
        "evidence": evidence,
        "summary": {
            "provider": "Equibles",
            "endpoint": "/stocks/{ticker}/guidance",
            "provenance": provenance,
            "as_of": cutoff.isoformat(),
            "rows_considered": len(rows),
            "evidence_records": len(evidence),
            "coverage": payload.get("coverage"),
            "scorecard": build_guidance_scorecard(scorecard_entries),
            "limitations": [] if evidence else ["no eligible structured guidance rows before cutoff"],
        },
    }


_TRANSCRIPT_SECTION_RE = re.compile(r"question[- ]and[- ]answer|q\s*&\s*a|question-and-answer session|begin the question", re.IGNORECASE)
_TRANSCRIPT_TOPIC_PATTERNS = (
    "guidance",
    "outlook",
    "forecast",
    "expect",
    "demand",
    "pricing",
    "price",
    "competition",
    "competitive",
    "margin",
    "cost",
    "inflation",
    "capacity",
    "capex",
    "investment",
    "backlog",
    "retention",
    "churn",
    "customer",
    "risk",
    "challenge",
    "question",
    "strategy",
    "priority",
    "acquire",
    "acquisition",
    "dilution",
    "buyback",
    "dividend",
)


def _transcript_section(turns: list[dict]) -> list[str]:
    sections: list[str] = []
    in_qa = False
    for turn in turns:
        text = str(turn.get("text") or "")
        if _TRANSCRIPT_SECTION_RE.search(text):
            in_qa = True
        sections.append("qa" if in_qa else "prepared_remarks")
    return sections


def select_transcript_excerpts(
    payload: dict,
    *,
    max_excerpts: int = 4,
    min_chars: int = 80,
    max_chars: int = 1100,
) -> list[dict]:
    """Select compact, targeted management/analyst excerpts from a transcript response."""
    turns = [turn for turn in (payload.get("data") or []) if isinstance(turn, dict)]
    if not turns:
        return []
    sections = _transcript_section(turns)
    prepared_indices = [i for i, section in enumerate(sections) if section == "prepared_remarks"]
    qa_indices = [i for i, section in enumerate(sections) if section == "qa"]
    selected: list[tuple[int, int, dict]] = []
    seen: set[str] = set()

    def candidate_score(index: int) -> int:
        text = str(turns[index].get("text") or "").lower()
        hits = sum(1 for pattern in _TRANSCRIPT_TOPIC_PATTERNS if pattern in text)
        role = str(turns[index].get("speakerRole") or "").lower()
        if "chief executive" in role or "chief financial" in role or role == "cfo" or role == "ceo":
            hits += 2
        if "operator" in role or "investor relations" in role:
            hits -= 5
        if sections[index] == "qa" and "?" in text:
            hits += 1
        return hits

    # Prefer a handful of prepared remarks (management priorities/guidance) plus Q&A answers/challenges.
    for label, indices, quota in (("prepared_remarks", prepared_indices, max(1, max_excerpts // 2)), ("qa", qa_indices, max(1, max_excerpts - max_excerpts // 2))):
        ranked = sorted(indices, key=lambda idx: (-candidate_score(idx), idx))
        taken = 0
        for index in ranked:
            turn = turns[index]
            text = str(turn.get("text") or "").strip()
            if len(text) < min_chars:
                continue
            fingerprint = text[:120].lower()
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
            if len(text) > max_chars:
                text = text[: max_chars - 3].rstrip() + "..."
            selected.append((index, candidate_score(index), {**turn, "section": label, "excerpt": text}))
            taken += 1
            if taken >= quota:
                break
    selected.sort(key=lambda item: item[0])
    return [item[2] for item in selected[:max_excerpts]]


def build_transcript_evidence(
    transcript_payload: dict,
    event: dict,
    provenance: dict,
    *,
    company_id: str,
    ticker: str,
    as_of: datetime | date | str | None,
) -> dict:
    """Build compact management/analyst transcript excerpt evidence for one earnings call."""
    cutoff = _as_of_date(as_of)
    call_date = _clean_date(event.get("callDate") or transcript_payload.get("callDate"))
    if call_date is None or call_date > cutoff:
        return {"evidence": [], "summary": {"provider": "Equibles", "status": "unavailable", "limitations": ["earnings call is after analytical cutoff"]}}
    fiscal_year = event.get("fiscalYear") or transcript_payload.get("fiscalYear")
    fiscal_quarter = event.get("fiscalQuarter") or transcript_payload.get("fiscalQuarter")
    excerpts = select_transcript_excerpts(transcript_payload)
    evidence = []
    for index, excerpt in enumerate(excerpts):
        speaker = excerpt.get("speakerName") or excerpt.get("speakerRole") or "Unknown speaker"
        role = excerpt.get("speakerRole") or ""
        section_label = "prepared remarks" if excerpt.get("section") == "prepared_remarks" else "Q&A"
        period_label = f"Q{fiscal_quarter} FY{fiscal_year}" if fiscal_year and fiscal_quarter else (f"FY{fiscal_year}" if fiscal_year else "")
        header = f"[{period_label} earnings call, {call_date.isoformat()}, {section_label}" + (f", {speaker} ({role})" if role else f", {speaker}") + "]"
        text = f"{header} {excerpt['excerpt']}"
        evidence_id = _evidence_id("transcript", ticker, fiscal_year, fiscal_quarter, call_date.isoformat(), excerpt.get("speakerIndex"), index)
        evidence.append(
            {
                "evidence_id": evidence_id,
                "kind": "earnings_call_transcript_excerpt",
                "company_id": company_id,
                "ticker": ticker,
                "published_at": str(event.get("callDate") or transcript_payload.get("callDate")),
                "available_at": str(event.get("callDate") or transcript_payload.get("callDate")),
                "text": text,
                "excerpt": excerpt["excerpt"],
                "source_url": f"https://equibles.com/stocks/{ticker.lower()}/earnings-calls/{fiscal_year}/{fiscal_quarter}" if fiscal_year and fiscal_quarter else provenance.get("source_url"),
                "source_locator": f"Equibles transcript {ticker} Q{fiscal_quarter} FY{fiscal_year} turn[{index}] speakerIndex={excerpt.get('speakerIndex')}",
                "provider": "Equibles",
                "provider_endpoint": "/stocks/{ticker}/earnings-calls/{fiscal_year}/{fiscal_quarter}/speakers",
                "provider_sha256": provenance.get("sha256"),
                "speaker": excerpt.get("speakerName"),
                "speaker_role": excerpt.get("speakerRole"),
                "call_date": str(event.get("callDate") or transcript_payload.get("callDate")),
                "fiscal_year": fiscal_year,
                "fiscal_quarter": fiscal_quarter,
                "section": excerpt.get("section"),
                "management_testimony": True,
                "evidence_quality": "management_testimony_not_independent_verification",
                "corrections": transcript_payload.get("corrections") or [],
            }
        )
    summary = {
        "provider": "Equibles",
        "endpoint": "/stocks/{ticker}/investor-events + /earnings-calls/{fiscal_year}/{fiscal_quarter}/speakers",
        "provenance": provenance,
        "event_id": event.get("id") or transcript_payload.get("eventId"),
        "event_title": event.get("title") or payload_title(transcript_payload),
        "call_date": str(event.get("callDate") or transcript_payload.get("callDate")),
        "fiscal_year": fiscal_year,
        "fiscal_quarter": fiscal_quarter,
        "turn_count": transcript_payload.get("totalTurnCount") or transcript_payload.get("turnCount"),
        "total_turn_count": transcript_payload.get("totalTurnCount") or transcript_payload.get("turnCount") or len(transcript_payload.get("data") or []),
        "turns_fetched": len(transcript_payload.get("data") or []),
        "pages_fetched": transcript_payload.get("pagesFetched") or 1,
        "has_more": bool(transcript_payload.get("hasMore")),
        "excerpt_count": len(evidence),
        "corrections": len(transcript_payload.get("corrections") or []),
        "management_testimony": True,
        "limitations": [] if evidence else ["no relevant transcript excerpts selected"],
    }
    return {"evidence": evidence, "summary": summary}


def payload_title(payload: dict) -> str | None:
    """Return the event title from a transcript payload when present."""
    return payload.get("eventTitle")


def choose_transcript_event(events_payload: dict, *, as_of: datetime | date | str | None) -> dict | None:
    """Select the latest eligible earnings-call transcript event at or before the cutoff."""
    cutoff = _as_of_date(as_of)
    candidates = []
    for event in events_payload.get("data") or []:
        if not isinstance(event, dict) or event.get("eventType") != "EarningsCall":
            continue
        if event.get("hasTranscript") is not True:
            continue
        call_date = _clean_date(event.get("callDate"))
        if call_date is None or call_date > cutoff:
            continue
        candidates.append((str(event.get("callDate") or ""), event))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def build_risk_evidence(
    going_concern_payload: dict,
    customer_payload: dict,
    provenance_going: dict,
    provenance_customer: dict,
    *,
    company_id: str,
    ticker: str,
    as_of: datetime | date | str | None,
) -> dict:
    """Build provenance-preserving going-concern and customer-concentration evidence."""
    cutoff = _as_of_date(as_of)
    evidence = []
    risk: dict[str, Any] = {"provider": "Equibles", "as_of": cutoff.isoformat(), "limitations": []}
    going = going_concern_payload or {}
    status = going.get("currentStatus") if isinstance(going, dict) else None
    risk["going_concern"] = {
        "examined": going.get("examined"),
        "coverage_start_date": going.get("coverageStartDate"),
        "current_status": status,
    }
    if isinstance(status, dict):
        flagged = _clean_date(status.get("flaggedDate"))
        cleared = _clean_date(status.get("clearedDate"))
        if (flagged is None or flagged <= cutoff) and (cleared is None or cleared <= cutoff):
            quote = str(status.get("quote") or "").strip()
            if quote:
                filed = flagged or cleared or cutoff
                evidence.append(
                    {
                        "evidence_id": _evidence_id("going-concern", ticker, quote, filed.isoformat()),
                        "kind": "filing_excerpt",
                        "company_id": company_id,
                        "ticker": ticker,
                        "published_at": filed.isoformat() + "T00:00:00+00:00",
                        "available_at": filed.isoformat() + "T00:00:00+00:00",
                        "text": f"[Going-concern disclosure, {status.get('form') or 'filing'} filed {filed.isoformat()}] {quote}",
                        "excerpt": quote,
                        "source_url": status.get("filingUrl") or provenance_going.get("source_url"),
                        "source_locator": f"Equibles going-concern {status.get('form') or 'filing'} flagged={status.get('flaggedDate')}",
                        "provider": "Equibles",
                        "provider_endpoint": "/stocks/{ticker}/going-concern",
                        "provider_sha256": provenance_going.get("sha256"),
                        "risk_kind": "going_concern",
                        "requires_investigation": True,
                        "active_doubt": bool(status.get("isActive")),
                    }
                )
    elif going:
        risk["limitations"].append("no going-concern disclosure on file; absence is not a clean opinion")
    customer = customer_payload or {}
    headline = customer.get("headline") if isinstance(customer, dict) else None
    risk["customer_concentration"] = {
        "has_disclosure": customer.get("hasDisclosure"),
        "miss_reason": customer.get("missReason"),
        "form": customer.get("form"),
        "filed_date": customer.get("filedDate"),
        "headline": headline,
    }
    if isinstance(headline, dict):
        filed = _clean_date(customer.get("filedDate"))
        if filed is None or filed <= cutoff:
            percent = headline.get("percent")
            basis = headline.get("basis")
            customer_count = headline.get("customerCount")
            period = headline.get("period")
            risk["customer_concentration"]["top_customer_share"] = round(float(percent) / 100.0, 6) if isinstance(percent, (int, float)) and str(basis).lower() == "revenue" else None
            if isinstance(percent, (int, float)):
                evidence.append(
                    {
                        "evidence_id": _evidence_id("customer-concentration", ticker, basis, percent, period, customer.get("filedDate")),
                        "kind": "filing_excerpt",
                        "company_id": company_id,
                        "ticker": ticker,
                        "published_at": (filed or cutoff).isoformat() + "T00:00:00+00:00",
                        "available_at": (filed or cutoff).isoformat() + "T00:00:00+00:00",
                        "text": (
                            f"[Customer-concentration disclosure, {customer.get('form') or 'filing'} filed {customer.get('filedDate')}] "
                            f"{headline.get('customerCount') or 'A customer'}{' customers' if headline.get('customerCount') and int(headline.get('customerCount')) != 1 else ''} "
                            f"accounted for {percent:g}% of {basis or 'revenue/ receivables'} in {period or 'the disclosed period'}."
                        ),
                        "excerpt": f"{percent:g}% of {basis} in {period}" if isinstance(percent, (int, float)) else None,
                        "source_url": customer.get("filingUrl") or provenance_customer.get("source_url"),
                        "source_locator": f"Equibles customer-concentration {customer.get('form') or 'filing'} filed={customer.get('filedDate')}",
                        "provider": "Equibles",
                        "provider_endpoint": "/stocks/{ticker}/customer-concentration",
                        "provider_sha256": provenance_customer.get("sha256"),
                        "risk_kind": "customer_concentration",
                        "basis": basis,
                        "percent": percent,
                        "customer_count": customer_count,
                        "period": period,
                    }
                )
    elif customer and customer.get("hasDisclosure") is not True:
        risk["limitations"].append(f"customer concentration unavailable: {customer.get('missReason') or 'no disclosure found'}; absence is not evidence of no concentration risk")
    return {"evidence": evidence, "summary": risk}


def normalise_insider_transactions(payload: dict, *, as_of: datetime | date | str | None, lookback_days: int = 180) -> dict:
    """Normalize insider transactions into existing governance-scope records."""
    cutoff = _as_of_date(as_of)
    start = cutoff - timedelta(days=lookback_days)
    transactions = []
    skipped = 0
    for row in payload.get("data") or []:
        if not isinstance(row, dict):
            continue
        txn_date = _clean_date(row.get("transactionDate"))
        filed = _clean_date(row.get("filingDate"))
        if txn_date is not None and (txn_date > cutoff or txn_date < start):
            skipped += 1
            continue
        if filed is not None and filed > cutoff:
            skipped += 1
            continue
        raw_type = str(row.get("transactionType") or "").strip()
        lowered = raw_type.lower()
        if lowered in {"sell", "sale"}:
            txn_type = "sale"
        elif lowered in {"buy", "purchase"}:
            txn_type = "purchase"
        else:
            txn_type = lowered.replace(" ", "_") or "unknown"
        scheduled = bool(row.get("isRule10b5One"))
        open_market = bool(row.get("isOpenMarketTrade"))
        counterevidence = []
        if not open_market:
            counterevidence.append(f"non-open-market transaction type {raw_type or 'unknown'}")
        if scheduled:
            counterevidence.append("Rule 10b5-1 scheduled plan")
        transactions.append(
            {
                "date": row.get("transactionDate"),
                "filed": row.get("filingDate"),
                "insider": row.get("insiderName"),
                "role": row.get("role"),
                "type": txn_type,
                "provider_transaction_type": raw_type,
                "transaction_code": row.get("transactionCode"),
                "shares": row.get("shares"),
                "price": row.get("pricePerShare"),
                "value": row.get("value"),
                "shares_owned_after": row.get("sharesOwnedAfter"),
                "security": row.get("securityTitle"),
                "security_kind": row.get("securityKind"),
                "ownership_form": row.get("ownershipForm"),
                "scheduled_10b5_1": scheduled,
                "open_market": open_market,
                "counterevidence": counterevidence,
                "source": "Equibles",
            }
        )
    return {
        "insider_transactions": transactions,
        "insider_covered": bool(payload.get("data") is not None),
        "coverage": {
            "provider": "Equibles",
            "endpoint": "/stocks/{ticker}/insider-transactions",
            "limit_used": len(payload.get("data") or []),
            "has_more": bool((payload.get("meta") or {}).get("hasMore")),
            "lookback_days": lookback_days,
            "skipped_outside_window_or_after_cutoff": skipped,
            "regimes": payload.get("regimes"),
        },
    }


def extract_debt_profile_summary(payload: dict, *, as_of: datetime | date | str | None) -> dict:
    """Summarize Equibles debt instruments, balances and coverage for risk evidence."""
    cutoff = _as_of_date(as_of)
    balances = []
    for row in payload.get("reportedBalances") or []:
        if not isinstance(row, dict):
            continue
        as_of_date = _clean_date(row.get("asOfDate"))
        filed = _clean_date(row.get("filedDate"))
        if as_of_date and as_of_date > cutoff:
            continue
        if filed and filed > cutoff:
            continue
        balances.append(
            {
                "label": row.get("label"),
                "concept": row.get("concept"),
                "amount": row.get("amount"),
                "currency": row.get("currency"),
                "as_of": row.get("asOfDate"),
                "filed": row.get("filedDate"),
                "form": row.get("form"),
                "source_url": row.get("sourceUrl"),
            }
        )
    instruments = []
    for row in payload.get("instruments") or []:
        if not isinstance(row, dict):
            continue
        instruments.append(
            {
                "instrument_type": row.get("instrumentType"),
                "status": row.get("status"),
                "legal_issuer": row.get("legalIssuer"),
                "reference": row.get("instrumentReference"),
                "maturity_date": row.get("maturityDate"),
                "currency": row.get("currency"),
                "outstanding_principal": row.get("outstandingPrincipal"),
                "carrying_amount": row.get("carryingAmount"),
                "commitment": row.get("commitment"),
                "availability": row.get("availability"),
                "balance_as_of": row.get("balanceAsOf"),
            }
        )
    coverage = payload.get("coverage") or {}
    return {
        "provider": "Equibles",
        "as_of": cutoff.isoformat(),
        "reported_balances": balances,
        "instruments": instruments,
        "coverage": {
            "examined_through": coverage.get("examinedThrough"),
            "latest_processed_filing_date": coverage.get("latestProcessedFilingDate"),
            "unprocessed_filing_count": coverage.get("unprocessedFilingCount"),
            "unresolved_observation_count": coverage.get("unresolvedObservationCount"),
            "read_limit_reached": coverage.get("readLimitReached"),
            "statement": coverage.get("statement"),
        },
        "limitations": (
            ["Equibles debt-profile coverage is partial; unprocessed filings and unresolved observations remain"]
            if coverage.get("unprocessedFilingCount") or coverage.get("unresolvedObservationCount")
            else []
        ),
    }


# --- Analyst estimates (post-freeze comparison only) ---------------------------------------------


def _parse_estimate_period(period_text: str) -> tuple[str | None, str | None]:
    text = str(period_text or "").strip()
    match = re.search(r"ending\s+(\d{4})-(\d{2})(?:-(\d{2}))?", text)
    end = None
    if match:
        year, month = int(match.group(1)), int(match.group(2))
        day = int(match.group(3)) if match.group(3) else calendar.monthrange(year, month)[1]
        try:
            end = date(year, month, day).isoformat()
        except ValueError:
            end = None
    lowered = text.lower()
    if "fy" in lowered or "fiscal year" in lowered or "year ending" in lowered:
        kind = "annual"
    elif lowered.startswith("q") or "quarter" in lowered or re.search(r"\bq[1-4]\b", lowered):
        kind = "quarter"
    else:
        kind = None
    return kind, end


def _estimate_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "")
    if not text or text.lower() in {"none", "null", "n/a"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def normalise_analyst_estimates(payload: dict, provenance: dict, *, as_of: datetime | date | str | None) -> dict:
    """Normalize Equibles compiled-estimate rows into post-freeze comparison rows.

    Rows are point-in-time filtered by capture date <= analytical cutoff. Average, low, high and
    analyst counts for the same metric/period/basis/dimensions/capture edition are grouped into one
    consensus record; basis and period mismatches remain explicit and are never silently combined.
    """
    cutoff = _as_of_date(as_of)
    parsed: list[dict] = []
    skipped_after_cutoff = 0
    for row in payload.get("data") or []:
        if not isinstance(row, dict):
            continue
        captured = _clean_date(row.get("capturedAt"))
        if captured is not None and captured > cutoff:
            skipped_after_cutoff += 1
            continue
        kind, period_end = _parse_estimate_period(row.get("period") or "")
        if not period_end or _clean_date(period_end) is None:
            continue
        value = _estimate_float(row.get("value"))
        if value is None:
            continue
        statistic = str(row.get("statistic") or "").strip()
        parsed.append(
            {
                "metric": row.get("metric"),
                "period": row.get("period"),
                "period_kind": kind,
                "period_end": period_end,
                "statistic": statistic,
                "value": value,
                "unit": row.get("unit"),
                "display_unit": row.get("displayUnit") or row.get("unit"),
                "basis": row.get("basis"),
                "basis_withheld": row.get("basisWithheld"),
                "provider": row.get("provider"),
                "captured_at": row.get("capturedAt"),
                "verified_at": row.get("verifiedAt"),
                "publication_label": row.get("publicationLabel"),
                "snapshot_id": row.get("snapshotId") or payload.get("snapshotId"),
                "captured_date": captured.isoformat() if captured else None,
                "year_ago": _estimate_float(row.get("yearAgo")),
                "year_ago_kind": row.get("yearAgoKind"),
                "growth_percent": _estimate_float(row.get("growthPercent")),
                "analyst_count": _estimate_float(row.get("analystCount") or row.get("numberOfAnalysts")),
                "dimensions": row.get("dimensions"),
                "revision_note": row.get("revisionNote"),
                "estimate_ticker": row.get("estimateTicker"),
            }
        )
    # Keep only the latest capture edition per metric/period/basis/dimensions.
    latest_capture: dict[tuple, str] = {}
    for item in parsed:
        key = (item["metric"], item["period"], item["basis"], json.dumps(item["dimensions"], sort_keys=True) if item["dimensions"] is not None else "")
        capture = str(item.get("captured_date") or "")
        if key not in latest_capture or capture > latest_capture[key]:
            latest_capture[key] = capture
    # Previous-capture revision differences from superseded editions in the
    # same payload (latest edition stays authoritative for consensus values).
    edition_averages: dict[tuple, dict[str, dict]] = {}
    for item in parsed:
        if item["statistic"].lower() != "average":
            continue
        edition_key = (item["metric"], item["period"], item["basis"], json.dumps(item["dimensions"], sort_keys=True) if item["dimensions"] is not None else "")
        edition_averages.setdefault(edition_key, {})[str(item.get("captured_date") or "")] = item
    previous_by_key: dict[tuple, dict] = {}
    capture_revisions: list[dict] = []
    for edition_key, editions in edition_averages.items():
        edition_dates = sorted(editions)
        if len(edition_dates) < 2:
            continue
        previous_item = editions[edition_dates[-2]]
        latest_item = editions[edition_dates[-1]]
        previous_average = previous_item.get("value")
        revision_difference = round(float(latest_item["value"]) - float(previous_average), 6) if previous_average is not None else None
        revision_percent = round(revision_difference / abs(float(previous_average)), 6) if revision_difference is not None and float(previous_average) != 0 else None
        previous_by_key[edition_key] = {
            "previous_average": previous_average,
            "previous_captured_at": previous_item.get("captured_at"),
            "revision_difference": revision_difference,
            "revision_percent": revision_percent,
        }
        capture_revisions.append(
            {
                "metric": edition_key[0],
                "period": edition_key[1],
                "basis": edition_key[2],
                "previous_captured_at": previous_item.get("captured_at"),
                "current_captured_at": latest_item.get("captured_at"),
                "previous_average": previous_average,
                "current_average": latest_item.get("value"),
                "revision_difference": revision_difference,
                "revision_percent": revision_percent,
            }
        )
    grouped: dict[tuple, list[dict]] = {}
    for item in parsed:
        key = (item["metric"], item["period"], item["basis"], json.dumps(item["dimensions"], sort_keys=True) if item["dimensions"] is not None else "")
        if str(item.get("captured_date") or "") != latest_capture.get(key, ""):
            continue
        grouped.setdefault(key, []).append(item)
    consensus_rows: list[dict] = []
    for _key, items in grouped.items():
        average_item = next((item for item in items if item["statistic"].lower() == "average"), None)
        if average_item is None:
            continue
        companion = {item["statistic"].lower(): item for item in items}
        low = companion.get("low", {}).get("value")
        high = companion.get("high", {}).get("value")
        median = companion.get("median", {}).get("value")
        analyst_count = average_item.get("analyst_count")
        for name, item in companion.items():
            if "analyst" in name and item.get("value") is not None:
                analyst_count = int(item["value"])
        consensus_rows.append(
            {
                "metric": average_item["metric"],
                "period": average_item["period"],
                "period_kind": average_item["period_kind"],
                "period_end": average_item["period_end"],
                "statistic": "Average",
                "average": average_item["value"],
                "low": low,
                "high": high,
                "median": median,
                "analyst_count": int(analyst_count) if analyst_count is not None else None,
                "year_ago": average_item.get("year_ago"),
                "growth_percent": average_item.get("growth_percent"),
                "unit": average_item.get("display_unit") or average_item.get("unit"),
                "unit_raw": average_item.get("unit"),
                "basis": average_item.get("basis"),
                "basis_withheld": average_item.get("basis_withheld"),
                "provider": average_item.get("provider"),
                "captured_at": average_item.get("captured_at"),
                "verified_at": average_item.get("verified_at") or payload.get("verifiedAt"),
                "publication_label": average_item.get("publication_label") or payload.get("publicationLabel"),
                "snapshot_id": average_item.get("snapshot_id") or payload.get("snapshotId"),
                "revision_note": average_item.get("revision_note"),
                "previous_average": (previous_by_key.get(_key) or {}).get("previous_average"),
                "previous_captured_at": (previous_by_key.get(_key) or {}).get("previous_captured_at"),
                "revision_difference": (previous_by_key.get(_key) or {}).get("revision_difference"),
                "revision_percent": (previous_by_key.get(_key) or {}).get("revision_percent"),
                "dimensions": average_item.get("dimensions"),
                "estimate_ticker": average_item.get("estimate_ticker"),
                "statistics_in_edition": sorted({item["statistic"] for item in items if item["statistic"]}),
            }
        )
    consensus_rows.sort(key=lambda row: (str(row.get("period_end") or ""), str(row.get("metric") or ""), str(row.get("basis") or "")))
    annual_revenue = [row for row in consensus_rows if row["period_kind"] == "annual" and str(row["metric"]).lower() == "revenue"]
    annual_eps = [row for row in consensus_rows if row["period_kind"] == "annual" and str(row["metric"]).lower() in {"eps", "earnings per share"}]
    latest_captured = max((str(row.get("captured_at") or "") for row in consensus_rows), default="")
    captured_date = _clean_date(latest_captured)
    stale = bool(captured_date and (cutoff - captured_date).days > 45)
    limitations = []
    if stale:
        limitations.append("estimates snapshot is older than 45 days relative to cutoff")
    if skipped_after_cutoff:
        limitations.append(f"{skipped_after_cutoff} estimate row(s) captured after the analytical cutoff were excluded")
    if not consensus_rows:
        limitations.append("no eligible compiled estimate rows with an average and usable fiscal period")
    basis_conflicts = sorted({str(row.get("basis_withheld")) for row in consensus_rows if row.get("basis_withheld")})
    if basis_conflicts:
        limitations.append(f"EPS basis withheld/conflicted for some rows: {', '.join(basis_conflicts)}")
    snapshots_compact = [
        {"id": snap.get("id"), "captured_at": snap.get("capturedAt"), "verified_at": snap.get("verifiedAt"), "publication_label": snap.get("publicationLabel")}
        for snap in (payload.get("snapshots") or [])
        if isinstance(snap, dict)
    ]
    previous_capture = None
    if len(snapshots_compact) >= 2:
        previous_capture = snapshots_compact[1]
    elif capture_revisions:
        previous_capture = {"captured_at": capture_revisions[0].get("previous_captured_at")}
    return {
        "provider": "Equibles",
        "endpoint": "/stocks/{ticker}/analyst-estimates",
        "provenance": provenance,
        "as_of": cutoff.isoformat(),
        "exported_at": None,
        "captured_at": payload.get("capturedAt"),
        "newest_captured_at": payload.get("newestCapturedAt"),
        "verified_at": payload.get("verifiedAt"),
        "publication_label": payload.get("publicationLabel"),
        "snapshot_id": payload.get("snapshotId"),
        "snapshots": snapshots_compact,
        "previous_capture": previous_capture,
        "capture_revisions": capture_revisions,
        "row_count": len(parsed),
        "consensus_row_count": len(consensus_rows),
        "rows": consensus_rows,
        "annual_revenue": annual_revenue,
        "annual_eps": annual_eps,
        "stale": stale,
        "limitations": limitations,
    }


def build_external_analyst_checks_from_estimates(estimates: dict, *, ticker: str) -> dict:
    """Return the existing external-check structure populated from Equibles estimates."""
    rows = []
    for row in (estimates.get("rows") or [])[:80]:
        if row.get("period_kind") != "annual" or row.get("statistic") != "Average":
            continue
        rows.append(
            {
                "source": "equibles_estimates",
                "metric": row.get("metric"),
                "period": row.get("period"),
                "period_end": row.get("period_end"),
                "average": row.get("average"),
                "low": row.get("low"),
                "high": row.get("high"),
                "analyst_count": row.get("analyst_count"),
                "unit": row.get("unit"),
                "basis": row.get("basis"),
                "growth_percent": row.get("growth_percent"),
                "captured_at": row.get("captured_at"),
                "verified_at": row.get("verified_at"),
                "publication_label": row.get("publication_label"),
                "snapshot_id": row.get("snapshot_id"),
                "revision_note": row.get("revision_note"),
                "previous_average": row.get("previous_average"),
                "revision_difference": row.get("revision_difference"),
            }
        )
    return {
        "provider": "Equibles",
        "available": bool(rows),
        "ticker": ticker,
        "captured_at": estimates.get("captured_at"),
        "verified_at": estimates.get("verified_at"),
        "publication_label": estimates.get("publication_label"),
        "snapshot_id": estimates.get("snapshot_id"),
        "previous_capture": estimates.get("previous_capture"),
        "capture_revisions": estimates.get("capture_revisions") or [],
        "estimates": rows,
        "annual_revenue": estimates.get("annual_revenue") or [],
        "annual_eps": estimates.get("annual_eps") or [],
        "stale": bool(estimates.get("stale")),
        "limitations": list(estimates.get("limitations") or []),
        "scope": "post_freeze_comparison_only; independent forecast and intrinsic valuation were computed before this acquisition",
    }


def compare_forward_consensus(
    independent_forecast: dict | None,
    estimates: dict | None,
    *,
    as_of: datetime | date | str | None,
    valuation_currency: str | None = None,
) -> dict:
    """Compare the frozen independent forecast to Equibles consensus (post-freeze).

    Revenue-growth comparisons keep their original shape and gain consensus
    range/analyst-count/age/revision metadata. Annual EPS comparisons are
    produced only when the independent forecast actually carries an EPS path
    or explicit forecast EPS; basis/currency/staleness incompatibilities are
    reported as limitations with ``difference=None`` instead of implying a
    comparable number. The independent forecast is only read, never mutated.
    """
    cutoff = _as_of_date(as_of)
    forecast = independent_forecast if isinstance(independent_forecast, dict) else {}
    limitations: list[str] = []

    def _age_days(row: dict) -> int | None:
        captured = _clean_date(row.get("captured_at"))
        return (cutoff - captured).days if captured else None

    def _currency_rows_ok(row: dict) -> bool:
        if not valuation_currency:
            return True
        unit_currency = _currency_from_unit(str(row.get("unit") or row.get("unit_raw") or ""))
        return unit_currency is None or unit_currency == str(valuation_currency).upper()

    growth_series = forecast.get("revenue_growth") if isinstance(forecast.get("revenue_growth"), list) else []
    growth_series = [value for value in growth_series if isinstance(value, (int, float)) and not isinstance(value, bool)]
    annual = (estimates or {}).get("annual_revenue") or []
    comparisons = []
    for index, row in enumerate(annual[: max(0, len(growth_series))]):
        if not _currency_rows_ok(row):
            limitations.append(f"revenue consensus for {row.get('period')} is denominated in a currency incompatible with valuation currency {valuation_currency}; comparison withheld")
            continue
        forecast_growth = float(growth_series[index])
        consensus_growth = row.get("growth_percent")
        try:
            consensus_growth_value = float(consensus_growth) / 100.0 if consensus_growth is not None else None
        except (TypeError, ValueError):
            consensus_growth_value = None
        if consensus_growth_value is None:
            continue
        age_days = _age_days(row)
        if age_days is not None and age_days > 45:
            limitations.append(f"revenue consensus for {row.get('period')} is stale (captured {age_days} days before cutoff)")
        comparisons.append(
            {
                "horizon_year": index + 1,
                "period": row.get("period"),
                "period_end": row.get("period_end"),
                "independent_forecast_revenue_growth": round(forecast_growth, 6),
                "equibles_consensus_revenue_growth": round(consensus_growth_value, 6),
                "difference": round(forecast_growth - consensus_growth_value, 6),
                "consensus_revenue_average": row.get("average"),
                "consensus_range": {"low": row.get("low"), "high": row.get("high")},
                "analyst_count": row.get("analyst_count"),
                "captured_at": row.get("captured_at"),
                "age_days": age_days,
                "revision_note": row.get("revision_note"),
                "unit": row.get("unit"),
                "basis": row.get("basis"),
                "interpretation": ("independently derived forecast differs from external consensus; retained for challenge, not overwritten"),
            }
        )

    # Annual EPS comparisons only from an explicit forecast EPS path/value.
    eps_series: list[float] = []
    eps_basis_label = None
    for eps_key in ("eps_diluted", "diluted_eps", "eps_path", "eps", "forecast_eps"):
        eps_value = forecast.get(eps_key)
        if isinstance(eps_value, list):
            eps_series = [float(v) for v in eps_value if isinstance(v, (int, float)) and not isinstance(v, bool)]
            eps_basis_label = forecast.get("eps_basis") or forecast.get("accounting_basis")
            break
        if isinstance(eps_value, dict):
            nested = eps_value.get("values") or eps_value.get("path") or []
            if isinstance(nested, list):
                eps_series = [float(v) for v in nested if isinstance(v, (int, float)) and not isinstance(v, bool)]
            eps_basis_label = eps_value.get("basis") or eps_value.get("accounting_basis") or forecast.get("eps_basis")
            if eps_series:
                break
        if isinstance(eps_value, (int, float)) and not isinstance(eps_value, bool):
            eps_series = [float(eps_value)]
            eps_basis_label = forecast.get("eps_basis") or forecast.get("accounting_basis")
            break
    annual_eps_rows = (estimates or {}).get("annual_eps") or []
    eps_comparisons: list[dict] = []
    for index, row in enumerate(annual_eps_rows[: max(0, len(eps_series))]):
        consensus_basis = row.get("basis")
        basis_withheld = bool(row.get("basis_withheld"))
        basis_key = re.sub(r"[^a-z]", "", str(consensus_basis or "").lower())
        forecast_basis_key = re.sub(r"[^a-z]", "", str(eps_basis_label or "").lower())
        age_days = _age_days(row)
        row_limitations: list[str] = []
        difference = None
        if not _currency_rows_ok(row):
            row_limitations.append(
                f"EPS consensus for {row.get('period')} currency is incompatible with valuation currency {valuation_currency}; difference not computed"
            )
            comparability = "incompatible_currency"
        elif basis_withheld or not consensus_basis:
            row_limitations.append(f"EPS consensus basis for {row.get('period')} is withheld/unspecified; difference not computed and no basis is implied")
            comparability = "basis_withheld"
        elif forecast_basis_key and basis_key and (("non" in basis_key) != ("non" in forecast_basis_key)):
            row_limitations.append(
                f"EPS basis mismatch for {row.get('period')}: consensus basis {consensus_basis!r} vs forecast EPS basis {eps_basis_label!r}; difference not computed"
            )
            comparability = "incompatible_basis"
        else:
            if not forecast_basis_key:
                row_limitations.append(
                    f"forecast EPS basis is not stated for {row.get('period')}; consensus basis is shown as reported ({consensus_basis}) and comparability is labelled accordingly"
                )
            difference = round(float(eps_series[index]) - float(row["average"]), 6) if row.get("average") is not None else None
            comparability = "compared_with_stated_bases"
        if age_days is not None and age_days > 45:
            row_limitations.append(f"EPS consensus for {row.get('period')} is stale (captured {age_days} days before cutoff)")
        limitations.extend(row_limitations)
        eps_comparisons.append(
            {
                "horizon_year": index + 1,
                "period": row.get("period"),
                "period_end": row.get("period_end"),
                "independent_forecast_eps": round(float(eps_series[index]), 6),
                "forecast_eps_basis": eps_basis_label or "not_stated_by_forecast",
                "equibles_consensus_eps_average": row.get("average"),
                "consensus_eps_basis": consensus_basis or "withheld",
                "consensus_range": {"low": row.get("low"), "high": row.get("high")},
                "analyst_count": row.get("analyst_count"),
                "captured_at": row.get("captured_at"),
                "age_days": age_days,
                "revision_note": row.get("revision_note"),
                "difference": difference,
                "comparability": comparability,
                "limitations": row_limitations,
                "unit": row.get("unit"),
                "interpretation": "post-freeze comparison only; the independent forecast EPS is retained unchanged",
            }
        )
    if not comparisons and not eps_comparisons:
        limitations.append("no comparable annual revenue-growth forecast and consensus period matched")
    deduped_limitations: list[str] = []
    for item in limitations:
        if item not in deduped_limitations:
            deduped_limitations.append(item)
    return {
        "available": bool(comparisons or eps_comparisons),
        "basis": "frozen_independent_forecast_vs_post_freeze_equibles_consensus",
        "as_of": cutoff.isoformat(),
        "valuation_currency": valuation_currency,
        "comparisons": comparisons,
        "revenue_comparisons": comparisons,
        "eps_comparisons": eps_comparisons,
        "limitations": deduped_limitations,
    }


# --- Normalizers for remaining evidence families ------------------------------------------------


def _safe_error(exc: Exception) -> dict:
    return {"type": type(exc).__name__, "message": str(exc)[:400]}


def _provider_metric_deltas(http: Any, before: dict, after: dict | None = None) -> dict:
    current = after if after is not None else _provider_metrics(http)
    before_row = before.get("equibles") if isinstance(before, dict) else {}
    after_row = current.get("equibles") if isinstance(current, dict) else {}
    before_row = before_row if isinstance(before_row, dict) else {}
    after_row = after_row if isinstance(after_row, dict) else {}

    def _delta(key: str) -> int:
        return max(0, int(after_row.get(key, 0) or 0) - int(before_row.get(key, 0) or 0))

    return {
        "external_calls": _delta("external_calls"),
        "cache_hits": _delta("cache_hits"),
        "fresh_cache_hits": _delta("fresh_cache_hits"),
        "stale_cache_hits": _delta("stale_cache_hits"),
        "errors": _delta("errors"),
    }


def _provider_metrics(http: Any) -> dict:
    try:
        return (http.metrics() or {}).get("providers") or {}
    except Exception:  # pylint: disable=broad-except
        return {}


def _segment_evidence_from_group(group: dict, provenance: dict, *, company_id: str, ticker: str) -> dict:
    members = group.get("members") or []
    member_text = "; ".join(f"{row.get('member_name')}: {row.get('value_m'):g}m" for row in members if isinstance(row, dict))
    reconciliation = group.get("reconciliation") or {}
    text = (
        f"[Equibles {group.get('kind')} revenue, period ending {group.get('period_end')}] {member_text}. "
        f"Reconciliation: {reconciliation.get('status')} (member sum {reconciliation.get('member_sum_m')}m vs "
        f"consolidated {reconciliation.get('consolidated_revenue_m')}m)."
    )
    return {
        "evidence_id": _evidence_id("segment", ticker, group.get("kind"), group.get("period_end"), group.get("axis")),
        "kind": "segment_revenue_observation",
        "company_id": company_id,
        "ticker": ticker,
        "published_at": group.get("available_at") or group.get("available_at"),
        "available_at": group.get("available_at"),
        "text": text,
        "excerpt": member_text[:500],
        "source_url": group.get("source_url") or provenance.get("source_url"),
        "source_locator": f"Equibles revenue-breakdown {group.get('kind')} period={group.get('period_end')}",
        "provider": "Equibles",
        "provider_endpoint": "/stocks/{ticker}/revenue-breakdown",
        "provider_sha256": provenance.get("sha256"),
        "reconciliation": reconciliation,
        "segment_kind": group.get("kind"),
    }


def _kpi_evidence_records(
    points: list[dict],
    provenance: dict,
    *,
    company_id: str,
    ticker: str,
    max_series: int = 24,
) -> tuple[list[dict], list[str]]:
    grouped: dict[tuple[str, str], list[dict]] = {}
    for point in points:
        key = (str(point.get("metric_key") or ""), str(point.get("definition") or point.get("canonical_label") or ""))
        grouped.setdefault(key, []).append(point)
    ranked = sorted(grouped.items(), key=lambda item: max(str(p.get("period_end") or "") for p in item[1]), reverse=True)
    limitations = []
    if len(ranked) > max_series:
        limitations.append(f"{len(ranked) - max_series} lower-priority KPI series omitted from evidence summaries (retained in operating-history points)")
    records = []
    for (metric_key, definition), series in ranked[:max_series]:
        series = sorted(series, key=lambda row: (str(row.get("period_end")), str(row.get("published_at"))))
        latest = series[-1]
        history_text = "; ".join(f"{row['period_end']}: {row['value']:g} {row['unit']}" + (" (non-GAAP)" if row.get("accounting_basis") == "adjusted" else "") for row in series[-6:])
        quote = str(latest.get("source_quote") or "").strip()
        text = f"[Equibles operating KPI] {definition} (key={metric_key}, unit={latest.get('unit_text')}, basis={latest.get('accounting_basis')}): {history_text}."
        if quote:
            text += f' Latest source quote: "{quote}"'
        records.append(
            {
                "evidence_id": _evidence_id("kpi", ticker, metric_key, definition),
                "kind": "equibles_operating_kpi",
                "company_id": company_id,
                "ticker": ticker,
                "published_at": latest.get("published_at"),
                "available_at": latest.get("available_at"),
                "text": text[:1800],
                "excerpt": quote[:500],
                "source_url": provenance.get("source_url"),
                "source_locator": f"Equibles kpis metricKey={metric_key} definition={definition}",
                "provider": "Equibles",
                "provider_endpoint": "/stocks/{ticker}/kpis",
                "provider_sha256": provenance.get("sha256"),
                "metric_key": metric_key,
                "definition": definition,
                "unit": latest.get("unit"),
                "accounting_basis": latest.get("accounting_basis"),
                "observation_count": len(series),
                "periods": [row.get("period_end") for row in series],
            }
        )
    return records, limitations


def _dividend_distribution_events(dividends: dict) -> dict:
    """Normalise regular-cadence provider dividend rows into canonical DPS event records.

    The endpoint does not label special dividends, so only regular monthly/quarterly/semiannual
    cadences are converted to annualisable interim DPS records. Annual-cadence rows are converted
    only as a fallback annual DPS basis. Downstream distribution logic applies split adjustments,
    cutoffs and filing-derived deduplication.
    """
    rows = dividends.get("rows") or []
    frequency = str(dividends.get("observed_frequency") or "")
    cadence_days = {"monthly": 30, "quarterly": 91, "semiannual": 182}
    valid = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        ex_date = _clean_date(row.get("ex_date"))
        raw_amount = row.get("amount_per_share")
        amount = float(raw_amount) if isinstance(raw_amount, (int, float)) and not isinstance(raw_amount, bool) else None
        currency = str(row.get("currency") or "").strip().upper() or None
        if ex_date is None or amount is None or amount <= 0 or currency is None:
            continue
        valid.append({"index": index, "ex_date": ex_date, "amount": amount, "currency": currency})
    valid.sort(key=lambda item: item["ex_date"])
    limitations = []
    events = []
    annual_events = []
    if not valid:
        return {
            "distribution_events": events,
            "distribution_annual_events": annual_events,
            "event_rows_observed": 0,
            "event_rows_excluded": len(rows),
            "event_conversion_limitations": limitations,
        }
    latest_currency = valid[-1]["currency"]
    filtered = []
    for row in valid:
        if row["currency"] != latest_currency:
            continue
        filtered.append(row)
    excluded = len(rows) - len(filtered)
    if frequency in cadence_days:
        nominal = cadence_days[frequency]
        for idx, row in enumerate(filtered):
            previous = filtered[idx - 1]["ex_date"] if idx > 0 else None
            gap = (row["ex_date"] - previous).days if previous is not None else None
            regular_gap = gap is not None and int(nominal * 0.5) <= gap <= int(nominal * 1.75)
            period_start = previous if regular_gap else row["ex_date"] - timedelta(days=nominal)
            events.append(
                {
                    "concept": "ordinary_dps_provider_reported_interim",
                    "value_kind": "provider_reported_per_share_event_unlabelled_special",
                    "value": row["amount"],
                    "raw_value": row["amount"],
                    "unit": f"{row['currency']}/shares",
                    "currency": row["currency"],
                    "period_end": row["ex_date"].isoformat(),
                    "period_start": period_start.isoformat(),
                    "form": "provider dividend history",
                    "filed": row["ex_date"].isoformat(),
                    "accession": None,
                    "fp": None,
                    "tag": "provider:dividends",
                    "taxonomy": None,
                    "source_type": "provider_dividend_event_history",
                    "source_locator": f"provider_dividend_events.rows[{row['index']}]",
                    "annual_period": False,
                    "provider_special_dividend_labeling": "not_provided",
                    "provider_observed_frequency": frequency,
                }
            )
    elif frequency == "annual":
        for idx, row in enumerate(filtered):
            previous = filtered[idx - 1]["ex_date"] if idx > 0 else None
            gap = (row["ex_date"] - previous).days if previous is not None else None
            period_start = previous if gap is not None and 300 <= gap <= 430 else row["ex_date"] - timedelta(days=365)
            annual_events.append(
                {
                    "concept": "ordinary_dps_provider_reported_annual_event",
                    "value_kind": "provider_reported_per_share_event_unlabelled_special",
                    "value": row["amount"],
                    "raw_value": row["amount"],
                    "unit": f"{row['currency']}/shares",
                    "currency": row["currency"],
                    "period_end": row["ex_date"].isoformat(),
                    "period_start": period_start.isoformat(),
                    "form": "provider dividend history",
                    "filed": row["ex_date"].isoformat(),
                    "accession": None,
                    "fp": "FY",
                    "tag": "provider:dividends",
                    "taxonomy": None,
                    "source_type": "provider_dividend_event_history",
                    "source_locator": f"provider_dividend_events.rows[{row['index']}]",
                    "annual_period": True,
                    "provider_special_dividend_labeling": "not_provided",
                    "provider_observed_frequency": frequency,
                }
            )
    elif filtered:
        limitations.append(f"observed cadence {frequency or 'unknown'} is irregular; provider dividend events are not converted to an annualisable DPS forecast")
    if len(filtered) < len(valid):
        limitations.append("provider dividend events in a different currency than the latest event were not converted")
    return {
        "distribution_events": events,
        "distribution_annual_events": annual_events,
        "event_rows_observed": len(valid),
        "event_rows_excluded": excluded,
        "event_conversion_limitations": limitations,
    }


def normalise_dividend_history(payload: dict, *, as_of: datetime | date | str | None) -> dict:
    """Normalize dividend observations without inferring future recurrence."""
    cutoff = _as_of_date(as_of)
    rows = []
    for row in payload.get("data") or []:
        if not isinstance(row, dict):
            continue
        ex_date = _clean_date(row.get("exDate"))
        if ex_date is None or ex_date > cutoff:
            continue
        rows.append(
            {
                "ex_date": row.get("exDate"),
                "record_date": row.get("recordDate"),
                "payment_date": row.get("paymentDate"),
                "amount_per_share": row.get("amountPerShare"),
                "currency": row.get("currency"),
                "converted_from": row.get("convertedFrom"),
            }
        )
    rows.sort(key=lambda row: str(row.get("ex_date") or ""), reverse=True)
    trailing_start = cutoff - timedelta(days=366)
    trailing = [row for row in rows if (_clean_date(row["ex_date"]) or date.min) > trailing_start]
    # Frequency is the observed count in the trailing year; no forward recurrence is inferred.
    if not rows:
        frequency = "none_observed"
    elif len(trailing) == 4:
        frequency = "quarterly"
    elif len(trailing) == 12:
        frequency = "monthly"
    elif len(trailing) == 2:
        frequency = "semiannual"
    elif len(trailing) == 1:
        frequency = "annual"
    else:
        frequency = "irregular"
    result = {
        "provider": "Equibles",
        "as_of": cutoff.isoformat(),
        "rows": rows,
        "record_count": len(rows),
        "trailing_12m_count": len(trailing),
        "observed_frequency": frequency,
        "latest_ex_date": rows[0]["ex_date"] if rows else None,
        "latest_amount_per_share": rows[0]["amount_per_share"] if rows else None,
        "currency": rows[0]["currency"] if rows else None,
        "verified_zero_distributions_in_window": bool(not rows and payload.get("data") == []),
        "special_dividend_identification": "not_available_from_endpoint; historical totals may include specials and are never extrapolated",
        "limitations": (["no dividends recorded in the requested window"] if not rows else []) + ["endpoint does not label special dividends; special amounts are not assumed to recur"],
    }
    result.update(_dividend_distribution_events(result))
    if result["event_conversion_limitations"]:
        result["limitations"].extend(result["event_conversion_limitations"])
    return result


def merge_equibles_buybacks_history(
    package: dict,
    payload: dict,
    provenance: dict,
    *,
    as_of: datetime | date | str | None,
) -> dict:
    """Merge executed buyback history and authorization metadata into the package."""
    cutoff = _as_of_date(as_of)
    inputs = package.setdefault("company_inputs", {})
    history = inputs.setdefault("history", [])
    added = 0
    corroborated = 0
    conflicts = []
    for row in payload.get("annualHistory") or []:
        if not isinstance(row, dict):
            continue
        period_end = _clean_date(row.get("periodEnd"))
        filed = _clean_date(row.get("filedDate"))
        dollars = row.get("dollarsRepurchased")
        if period_end is None or period_end > cutoff or (filed and filed > cutoff) or not isinstance(dollars, (int, float)):
            continue
        value_m = round(abs(float(dollars)) / 1e6, 6)
        period_key = period_end.isoformat()
        history_row = next((item for item in history if isinstance(item, dict) and str(item.get("period_end")) == period_key), None)
        if history_row is None:
            history_row = {"period_end": period_key, "metrics": {}, "sources": {}, "annual_period": True}
            history.append(history_row)
        metrics = history_row.setdefault("metrics", {})
        sources = history_row.setdefault("sources", {})
        if "buybacks" not in metrics:
            metrics["buybacks"] = value_m
            sources["buybacks"] = {
                "filed": row.get("filedDate"),
                "tag": "equibles:buyback-programs",
                "provider": "Equibles",
                "form": row.get("form"),
                "source_url": provenance.get("source_url"),
                "sha256": provenance.get("sha256"),
            }
            added += 1
        else:
            try:
                existing = float(metrics["buybacks"])
            except (TypeError, ValueError):
                existing = None
            if existing is not None and _values_close(existing, value_m, abs_tol=1.0):
                corroborated += 1
            else:
                conflicts.append({"metric": "buybacks", "period_end": period_key, "existing": existing, "equibles": value_m, "resolution": "existing_value_retained"})
    history.sort(key=lambda item: str(item.get("period_end") or "") if isinstance(item, dict) else "")
    programs = []
    for program in payload.get("programs") or []:
        if not isinstance(program, dict):
            continue
        announced = _clean_date(program.get("announcedDate"))
        if announced and announced > cutoff:
            continue
        programs.append(
            {
                "announced_date": program.get("announcedDate"),
                "authorized_amount": program.get("authorizedAmount"),
                "currency": program.get("currency"),
                "expires_date": program.get("expiresDate"),
                "remaining_amount": program.get("remainingAmount"),
                "remaining_as_of": program.get("remainingAsOf"),
                "authorized_shares": program.get("authorizedShares"),
                "remaining_shares": program.get("remainingShares"),
                "form": program.get("latestForm"),
                "filed": program.get("lastObservedFiledDate"),
                "filing_url": program.get("latestFilingUrl"),
            }
        )
    ytd = payload.get("yearToDate") if isinstance(payload.get("yearToDate"), dict) else None
    ytd_clean = None
    if ytd:
        period_end = _clean_date(ytd.get("periodEnd"))
        filed = _clean_date(ytd.get("filedDate"))
        if (period_end is None or period_end <= cutoff) and (filed is None or filed <= cutoff):
            ytd_clean = {
                "period_start": ytd.get("periodStart"),
                "period_end": ytd.get("periodEnd"),
                "dollars_repurchased": ytd.get("dollarsRepurchased"),
                "shares_repurchased": ytd.get("sharesRepurchased"),
                "currency": ytd.get("unit"),
                "form": ytd.get("form"),
                "filed": ytd.get("filedDate"),
            }
    return {
        "provider": "Equibles",
        "endpoint": "/stocks/{ticker}/buyback-programs",
        "provenance": provenance,
        "as_of": cutoff.isoformat(),
        "authorized_amount": payload.get("authorizedAmount"),
        "authorized_unit": payload.get("authorizedUnit"),
        "authorized_as_of": payload.get("authorizedAsOf"),
        "remaining_authorized_amount": payload.get("remainingAuthorizedAmount"),
        "remaining_authorized_unit": payload.get("remainingAuthorizedUnit"),
        "remaining_authorized_as_of": payload.get("remainingAuthorizedAsOf"),
        "program_expires": payload.get("programExpires"),
        "dollars_combined_equity": payload.get("dollarsAreCombinedEquity"),
        "shares_on_current_split_basis": payload.get("sharesOnCurrentSplitBasis"),
        "programs": programs,
        "year_to_date": ytd_clean,
        "executed_history_added": added,
        "executed_history_corroborated": corroborated,
        "executed_history_conflicts": conflicts,
        "limitations": ["program authorizations are not executed repurchases; executed history comes from annualHistory"],
    }


def attach_equibles_splits(
    package: dict,
    payload: dict,
    provenance: dict,
    *,
    as_of: datetime | date | str | None,
) -> dict:
    """Attach split events to the existing corporate-action inputs."""
    cutoff = _as_of_date(as_of)
    inputs = package.setdefault("company_inputs", {})
    actions = inputs.setdefault("corporate_actions", [])
    added = 0
    rows = []
    for row in payload.get("data") or []:
        if not isinstance(row, dict):
            continue
        effective = _clean_date(row.get("effectiveDate"))
        if effective is None or effective > cutoff:
            continue
        numerator = row.get("numerator")
        denominator = row.get("denominator")
        if not isinstance(numerator, (int, float)) or not isinstance(denominator, (int, float)) or denominator == 0:
            continue
        ratio = round(float(numerator) / float(denominator), 8)
        if ratio <= 0 or ratio == 1.0:
            continue
        action_type = "split" if ratio > 1 else "reverse_split"
        key = (effective.isoformat(), ratio)
        if not any(isinstance(item, dict) and str(item.get("effective_date") or "") == key[0] and abs(float(item.get("ratio") or 0.0) - key[1]) < 1e-6 for item in actions):
            actions.append(
                {
                    "type": action_type,
                    "ratio": ratio,
                    "effective_date": key[0],
                    "numerator": float(numerator),
                    "denominator": float(denominator),
                    "price_history_adjusted": row.get("priceHistoryAdjusted"),
                    "provider": "Equibles",
                    "source_url": provenance.get("source_url"),
                }
            )
            added += 1
        rows.append(
            {
                "effective_date": key[0],
                "numerator": numerator,
                "denominator": denominator,
                "ratio": ratio,
                "type": action_type,
                "price_history_adjusted": row.get("priceHistoryAdjusted"),
            }
        )
    return {
        "provider": "Equibles",
        "endpoint": "/stocks/{ticker}/splits",
        "provenance": provenance,
        "as_of": cutoff.isoformat(),
        "splits": sorted(rows, key=lambda item: item["effective_date"], reverse=True),
        "corporate_actions_added": added,
        "limitations": (["priceHistoryAdjusted=false for some splits: do not compare raw prices across those dates"] if any(row.get("price_history_adjusted") is False for row in rows) else []),
    }


def _shareholder_evidence(
    dividends: dict | None,
    buybacks: dict | None,
    provenance_dividends: dict,
    provenance_buybacks: dict,
    *,
    company_id: str,
    ticker: str,
) -> dict:
    evidence = []
    if dividends is not None:
        rows = dividends.get("rows") or []
        summary = "; ".join(f"{row['ex_date']} {row['amount_per_share']} {row['currency']}" for row in rows[:6]) or "no dividends in window"
        text = (
            f"[Equibles dividend history, window ending {dividends.get('as_of')}] {summary}. "
            f"Observed trailing-12m count={dividends.get('trailing_12m_count')} ({dividends.get('observed_frequency')}); "
            "special dividends are not separately labelled and no forward recurrence is inferred."
        )
        evidence.append(
            {
                "evidence_id": _evidence_id("dividends", ticker, dividends.get("as_of"), summary),
                "kind": "shareholder_distribution_observation",
                "company_id": company_id,
                "ticker": ticker,
                "published_at": f"{dividends.get('as_of')}T00:00:00+00:00",
                "available_at": f"{dividends.get('as_of')}T00:00:00+00:00",
                "text": text,
                "excerpt": summary[:500],
                "source_url": provenance_dividends.get("source_url"),
                "source_locator": "Equibles dividends",
                "provider": "Equibles",
                "provider_endpoint": "/stocks/{ticker}/dividends",
                "provider_sha256": provenance_dividends.get("sha256"),
                "verified_zero_distributions": dividends.get("verified_zero_distributions_in_window"),
                "provider_observed_frequency": dividends.get("observed_frequency"),
                "provider_event_rows_observed": dividends.get("event_rows_observed"),
                "provider_event_rows_excluded": dividends.get("event_rows_excluded"),
                "provider_event_conversion_limitations": dividends.get("event_conversion_limitations") or [],
                "provider_special_dividend_labeling": "not_provided" if rows else None,
                "distribution_events": dividends.get("distribution_events") or [],
                "distribution_annual_events": dividends.get("distribution_annual_events") or [],
            }
        )
    if buybacks is not None:
        programs = buybacks.get("programs") or []
        text = (
            f"[Equibles buyback programs, as of {buybacks.get('as_of')}] "
            f"current authorization={buybacks.get('authorized_amount')} {buybacks.get('authorized_unit') or ''} "
            f"(as of {buybacks.get('authorized_as_of')}), remaining={buybacks.get('remaining_authorized_amount')} "
            f"{buybacks.get('remaining_authorized_unit') or ''}, programs={len(programs)}; "
            f"executed history rows added={buybacks.get('executed_history_added')}. "
            "Authorizations are not executed repurchases."
        )
        evidence.append(
            {
                "evidence_id": _evidence_id("buybacks", ticker, buybacks.get("as_of"), buybacks.get("authorized_amount")),
                "kind": "shareholder_distribution_observation",
                "company_id": company_id,
                "ticker": ticker,
                "published_at": f"{buybacks.get('as_of')}T00:00:00+00:00",
                "available_at": f"{buybacks.get('as_of')}T00:00:00+00:00",
                "text": text,
                "excerpt": text[:500],
                "source_url": provenance_buybacks.get("source_url"),
                "source_locator": "Equibles buyback-programs",
                "provider": "Equibles",
                "provider_endpoint": "/stocks/{ticker}/buyback-programs",
                "provider_sha256": provenance_buybacks.get("sha256"),
            }
        )
    return {"evidence": evidence}


def _equibles_plan(depth: str) -> list[str]:
    override = str(env("INVEST_EQUIBLES_ENRICHMENTS", "") or "").strip()
    if override:
        return [item.strip() for item in override.split(",") if item.strip()]
    if depth == "quick":
        return ["revenue_breakdown", "kpis", "guidance", "dividends", "splits", "transcript"]
    # Equibles Plus additions run at standard/deep only; quick stays lean.
    # financial_statements is conditional on canonical gaps (see acquisition).
    plus_standard = [
        "financial_statements",
        "non_gaap_bridge",
        "atm_programs",
        "insider_ownership",
        "executive_compensation",
        "shareholder_votes",
        "ir_news",
    ]
    if depth == "deep":
        return [
            "revenue_breakdown",
            "kpis",
            "guidance",
            "dividends",
            "splits",
            "buyback_programs",
            *plus_standard,
            "insider_transactions",
            "transcript",
            "risk",
            "debt_profile",
            "earnings_briefs",
        ]
    return [
        "revenue_breakdown",
        "kpis",
        "guidance",
        "dividends",
        "splits",
        "buyback_programs",
        *plus_standard,
        "insider_transactions",
        "transcript",
        "customer_concentration",
    ]


def enrich_equibles_package(
    package: dict,
    *,
    ticker: str,
    http: Any,
    as_of: datetime | date | str | None,
    client: Any = None,
) -> dict:
    """Fetch Equibles financial facts and merge them into the canonical package before reconciliation."""
    from ..data.equibles import EquiblesClient  # pylint: disable=import-outside-toplevel

    client = client or EquiblesClient(http)
    summary: dict[str, Any] = {"provider": "Equibles", "ticker": ticker, "as_of": _as_of_date(as_of).isoformat()}
    if not client.configured:
        summary.update({"status": "skipped", "reason": "EQUIBLES_API_KEY absent or provider disabled"})
        package.setdefault("equibles_enrichment", {})["status"] = "skipped"
        return summary
    offline = isinstance(getattr(http, "transport", None), OfflineTransport)
    if not offline and client.remaining_budget() is not None and client.remaining_budget() <= 0:
        summary.update({"status": "skipped", "reason": "local daily budget exhausted"})
        package.setdefault("equibles_enrichment", {})["financial_facts"] = summary
        return summary
    try:
        response = client.financial_facts(ticker)
        payload = response.json()
    except Exception as exc:  # pylint: disable=broad-except
        summary.update({"status": "unavailable", "error": _safe_error(exc)})
        package.setdefault("equibles_enrichment", {})["financial_facts"] = summary
        return summary
    provenance = response_provenance(response)
    merged = merge_equibles_facts(package, payload, provenance, as_of=as_of)
    summary.update({"status": "available", "merge": merged, "provenance": provenance})
    return summary


def acquire_equibles_evidence(
    *,
    document: dict,
    identity: dict,
    http: Any,
    ticker: str,
    as_of: datetime | date | str | None,
    depth: str = "standard",
    client: Any = None,
) -> dict:
    """Acquire Equibles evidence through shared caching/quota and attach it to the analysis document."""
    from ..data.equibles import EquiblesClient  # pylint: disable=import-outside-toplevel
    from ..data.http import OfflineViolation  # pylint: disable=import-outside-toplevel

    client = client or EquiblesClient(http)
    cutoff = _as_of_date(as_of)
    cutoff_dt = _as_of_datetime(as_of)
    package = document.get("financial_package") if isinstance(document.get("financial_package"), dict) else {}
    inputs = package.get("company_inputs") if isinstance(package.get("company_inputs"), dict) else {}
    company_id = str(identity.get("slug") or inputs.get("company_id") or ticker.lower())
    reporting_currency = str(package.get("reporting_currency") or inputs.get("reporting_currency") or "").upper() or None
    equibles_doc = document.setdefault("equibles", {})
    equibles_doc["provider"] = "Equibles"
    equibles_doc["ticker"] = ticker
    equibles_doc["as_of"] = cutoff.isoformat()
    summary: dict[str, Any] = {
        "provider": "Equibles",
        "ticker": ticker,
        "as_of": cutoff.isoformat(),
        "depth": depth,
        "capabilities": {},
        "evidence_records": 0,
        "limitations": [],
    }
    if not client.configured:
        summary.update({"status": "skipped", "reason": "EQUIBLES_API_KEY absent or provider disabled"})
        equibles_doc["status"] = "skipped"
        equibles_doc["summary"] = summary
        return {"evidence": [], "summary": summary, "provider_calls": {"external_calls": 0, "cache_hits": 0}}
    metrics_before = _provider_metrics(http)
    plan = _equibles_plan(depth)
    all_evidence: list[dict] = []
    stop_for_quota = False
    profile_fiscal_year_end = None
    # Derive fiscal year-end from the existing financial history when the profile is not fetched.
    history = inputs.get("history") if isinstance(inputs.get("history"), list) else []
    history_periods = sorted(str(row.get("period_end")) for row in history if isinstance(row, dict) and row.get("period_end"))
    if history_periods:
        last = history_periods[-1][:10]
        if len(last) == 10:
            profile_fiscal_year_end = last[5:10]

    offline_transport = isinstance(getattr(http, "transport", None), OfflineTransport)

    def _budget_ok() -> tuple[bool, str | None]:
        if offline_transport:
            # Cached responses are free; OfflineTransport/cache freshness decides availability.
            return True, None
        if stop_for_quota:
            return False, "provider_daily_quota_exhausted"
        remaining = client.remaining_budget()
        if remaining is not None and remaining <= 0:
            return False, "local_daily_budget_exhausted"
        return True, None

    def _record(capability: str, status: str, **details: Any) -> None:
        entry = {"status": status, **details}
        summary["capabilities"][capability] = entry

    def _handle_error(capability: str, exc: Exception) -> None:
        nonlocal stop_for_quota
        if isinstance(exc, OfflineViolation):
            _record(capability, "skipped", reason="offline_cache_miss")
            summary["limitations"].append(f"{capability}: offline cache miss; no external request allowed")
            return
        if isinstance(exc, QuotaExhaustedError):
            stop_for_quota = True
            _record(capability, "skipped", reason="quota_exhausted", error=_safe_error(exc))
            summary["limitations"].append(f"{capability}: {exc}")
            return
        if isinstance(exc, (AuthenticationError, MissingDataError, TransientProviderError, ProviderError)):
            _record(capability, "unavailable", error=_safe_error(exc))
            summary["limitations"].append(f"{capability}: {type(exc).__name__}: {str(exc)[:180]}")
            return
        _record(capability, "error", error=_safe_error(exc))
        summary["limitations"].append(f"{capability}: unexpected {type(exc).__name__}")

    def _call(capability: str, fn: Any) -> Any | None:
        ok, reason = _budget_ok()
        if not ok:
            _record(capability, "skipped", reason=reason)
            return None
        try:
            return fn()
        except Exception as exc:  # pylint: disable=broad-except
            _handle_error(capability, exc)
            return None

    # --- Revenue breakdown: segments + geography for SOTP/peer/exposure reuse ---
    if "revenue_breakdown" in plan:
        response = _call("revenue_breakdown", lambda: client.revenue_breakdown(ticker))
        if response is not None:
            try:
                payload = response.json()
                provenance = response_provenance(response)
                attached = attach_equibles_revenue_breakdown(package, payload, provenance, as_of=cutoff_dt)
                evidence = []
                for kind in ("segment", "geography"):
                    for group in (package.get("segment_financials") if kind == "segment" else package.get("geography_revenue")) or []:
                        if isinstance(group, dict) and group.get("source") == "equibles_revenue_breakdown" and group.get("kind") == kind:
                            evidence.append(_segment_evidence_from_group(group, provenance, company_id=company_id, ticker=ticker))
                all_evidence.extend(evidence)
                equibles_doc["revenue_breakdown"] = attached
                _record("revenue_breakdown", "available", summary=attached, evidence_records=len(evidence))
            except Exception as exc:  # pylint: disable=broad-except
                _handle_error("revenue_breakdown", exc)

    # --- Operating KPIs: points feed existing operating history / independent forecast ---
    if "kpis" in plan:
        response = _call("kpis", lambda: client.kpis(ticker))
        if response is not None:
            try:
                payload = response.json()
                provenance = response_provenance(response)
                normalised = normalise_equibles_kpis(
                    payload,
                    provenance,
                    as_of=cutoff_dt,
                    reporting_currency=reporting_currency,
                    fiscal_year_end=profile_fiscal_year_end,
                    known_period_ends=history_periods,
                )
                points = normalised["points"]
                equibles_doc["kpis"] = {"points": points, "summary": normalised["summary"]}
                evidence, evidence_limits = _kpi_evidence_records(points, provenance, company_id=company_id, ticker=ticker)
                all_evidence.extend(evidence)
                if evidence_limits:
                    normalised["summary"]["limitations"].extend(evidence_limits)
                _record("kpis", "available", summary=normalised["summary"], evidence_records=len(evidence))
            except Exception as exc:  # pylint: disable=broad-except
                _handle_error("kpis", exc)

    # --- Period statements: fetch only statements with canonical gaps ---
    if "financial_statements" in plan:
        gaps = statement_gap_metrics(package)
        statements_summary: dict[str, Any] = {"statements": {}, "limitations": []}
        fetched_statements: list[str] = []
        statement_evidence_count = 0
        for stmt in ("balance", "income", "cashflow"):
            if not gaps.get(stmt):
                continue
            response = _call(f"financial_statement_{stmt}", lambda stmt=stmt: client.financial_statement(ticker, stmt, as_of=cutoff_dt))
            if response is None:
                continue
            try:
                payload = response.json()
                provenance = response_provenance(response)
                merged = merge_equibles_statement(package, payload, provenance, statement=stmt, as_of=cutoff_dt)
                statements_summary["statements"][stmt] = merged
                statements_summary["limitations"].extend(merged.get("limitations") or [])
                all_evidence.extend(merged.get("evidence_records") or [])
                statement_evidence_count += len(merged.get("evidence_records") or [])
                fetched_statements.append(stmt)
            except Exception as exc:  # pylint: disable=broad-except
                _handle_error(f"financial_statement_{stmt}", exc)
        equibles_doc["financial_statements"] = statements_summary
        if fetched_statements:
            _record(
                "financial_statements",
                "available",
                summary={
                    "statements_fetched": fetched_statements,
                    "gaps": {stmt: gaps[stmt] for stmt in fetched_statements},
                    "accepted_actuals": {stmt: statements_summary["statements"][stmt].get("accepted_actuals") for stmt in fetched_statements},
                },
                evidence_records=statement_evidence_count,
            )
        elif any(gaps.get(stmt) for stmt in ("balance", "income", "cashflow")):
            _record("financial_statements", "empty", reason="statement fetches unavailable or empty")
        else:
            _record("financial_statements", "skipped", reason="no_canonical_gaps")

    # --- Structured guidance -> existing promise-ledger evidence parser ---
    if "guidance" in plan:
        response = _call("guidance", lambda: client.guidance(ticker, max_releases=8, limit=200))
        if response is not None:
            try:
                payload = response.json()
                provenance = response_provenance(response)
                built = build_equibles_guidance_evidence(payload, provenance, company_id=company_id, ticker=ticker, as_of=cutoff_dt)
                all_evidence.extend(built["evidence"])
                # equibles.guidance is the summary itself (existing shape); the
                # nested copy keeps guidance.summary.scorecard addressable too.
                equibles_doc["guidance"] = {**built["summary"], "summary": dict(built["summary"])}
                _record("guidance", "available", summary=built["summary"], evidence_records=len(built["evidence"]))
            except Exception as exc:  # pylint: disable=broad-except
                _handle_error("guidance", exc)

    # --- Non-GAAP bridge reconciliations ---
    if "non_gaap_bridge" in plan:
        response = _call("non_gaap_bridge", lambda: client.non_gaap_bridge(ticker, limit=12))
        if response is not None:
            try:
                payload = response.json()
                provenance = response_provenance(response)
                normalised = normalise_non_gaap_bridge(payload, provenance, company_id=company_id, ticker=ticker, as_of=cutoff_dt)
                all_evidence.extend(normalised["evidence"])
                equibles_doc["non_gaap"] = {"summary": normalised["summary"], "rows": normalised["rows"], "provenance": provenance}
                _record("non_gaap_bridge", "available", summary=normalised["summary"], evidence_records=len(normalised["evidence"]))
            except Exception as exc:  # pylint: disable=broad-except
                _handle_error("non_gaap_bridge", exc)

    # --- Dividends and splits: shareholder returns / distribution methodology inputs ---
    if "dividends" in plan:
        start = cutoff - timedelta(days=5 * 366)
        response = _call("dividends", lambda: client.dividends(ticker, start_date=start, end_date=cutoff, limit=100))
        if response is not None:
            try:
                payload = response.json()
                provenance = response_provenance(response)
                dividends = normalise_dividend_history(payload, as_of=cutoff_dt)
                equibles_doc["shareholder_returns"] = {**equibles_doc.get("shareholder_returns", {}), "dividends": dividends, "provenance_dividends": provenance}
                built = _shareholder_evidence(dividends, None, provenance, {}, company_id=company_id, ticker=ticker)
                all_evidence.extend(built["evidence"])
                _record("dividends", "available", summary=dividends, evidence_records=len(built["evidence"]))
            except Exception as exc:  # pylint: disable=broad-except
                _handle_error("dividends", exc)
    if "splits" in plan:
        start = cutoff - timedelta(days=10 * 366)
        response = _call("splits", lambda: client.splits(ticker, start_date=start, end_date=cutoff, limit=100))
        if response is not None:
            try:
                payload = response.json()
                provenance = response_provenance(response)
                splits = attach_equibles_splits(package, payload, provenance, as_of=cutoff_dt)
                equibles_doc.setdefault("shareholder_returns", {})["splits"] = splits
                _record("splits", "available", summary=splits)
            except Exception as exc:  # pylint: disable=broad-except
                _handle_error("splits", exc)
    if "buyback_programs" in plan:
        response = _call("buyback_programs", lambda: client.buyback_programs(ticker))
        if response is not None:
            try:
                payload = response.json()
                provenance = response_provenance(response)
                buybacks = merge_equibles_buybacks_history(package, payload, provenance, as_of=cutoff_dt)
                share = equibles_doc.setdefault("shareholder_returns", {})
                share["buybacks"] = buybacks
                share["provenance_buybacks"] = provenance
                built = _shareholder_evidence(
                    None,
                    buybacks,
                    {},
                    provenance,
                    company_id=company_id,
                    ticker=ticker,
                )
                all_evidence.extend(built["evidence"])
                _record("buyback_programs", "available", summary=buybacks, evidence_records=len(built["evidence"]))
            except Exception as exc:  # pylint: disable=broad-except
                _handle_error("buyback_programs", exc)

    # --- ATM programs: authorization vs executed issuance ---
    if "atm_programs" in plan:
        response = _call("atm_programs", lambda: client.atm_programs(ticker))
        if response is not None:
            try:
                payload = response.json()
                provenance = response_provenance(response)
                atm = normalise_atm_programs(payload, provenance, company_id=company_id, ticker=ticker, as_of=cutoff_dt)
                all_evidence.extend(atm["evidence"])
                equibles_doc.setdefault("shareholder_returns", {})["atm_programs"] = {"programs": atm["programs"], "summary": atm["summary"], "provenance": provenance}
                _record("atm_programs", "available", summary=atm["summary"], evidence_records=len(atm["evidence"]))
            except Exception as exc:  # pylint: disable=broad-except
                _handle_error("atm_programs", exc)

    # --- Governance: insider transactions feed the existing governance/red-flag scope ---
    if "insider_transactions" in plan:
        start = cutoff - timedelta(days=180)
        response = _call("insider_transactions", lambda: client.insider_transactions(ticker, start_date=start, end_date=cutoff, limit=100))
        if response is not None:
            try:
                payload = response.json()
                provenance = response_provenance(response)
                insiders = normalise_insider_transactions(payload, as_of=cutoff_dt)
                insiders["provenance"] = provenance
                equibles_doc.setdefault("governance", {})["insider_transactions"] = insiders
                _record("insider_transactions", "available", summary={"transactions": len(insiders["insider_transactions"]), "coverage": insiders["coverage"]})
            except Exception as exc:  # pylint: disable=broad-except
                _handle_error("insider_transactions", exc)

    # --- Governance supplements (separate from insider-transaction redflags path) ---
    if "insider_ownership" in plan:
        response = _call("insider_ownership", lambda: client.insider_ownership(ticker))
        if response is not None:
            try:
                payload = response.json()
                provenance = response_provenance(response)
                ownership = normalise_insider_ownership(payload, provenance, company_id=company_id, ticker=ticker, as_of=cutoff_dt)
                all_evidence.extend(ownership["evidence"])
                equibles_doc.setdefault("governance", {})["insider_ownership"] = {"rows": ownership["rows"], "summary": ownership["summary"], "provenance": provenance}
                _record("insider_ownership", "available", summary=ownership["summary"], evidence_records=len(ownership["evidence"]))
            except Exception as exc:  # pylint: disable=broad-except
                _handle_error("insider_ownership", exc)
    if "executive_compensation" in plan:
        response = _call("executive_compensation", lambda: client.executive_compensation(ticker))
        if response is not None:
            try:
                payload = response.json()
                provenance = response_provenance(response)
                compensation = normalise_executive_compensation(payload, provenance, company_id=company_id, ticker=ticker, as_of=cutoff_dt)
                all_evidence.extend(compensation["evidence"])
                equibles_doc.setdefault("governance", {})["executive_compensation"] = {"years": compensation["years"], "summary": compensation["summary"], "provenance": provenance}
                _record("executive_compensation", "available", summary=compensation["summary"], evidence_records=len(compensation["evidence"]))
            except Exception as exc:  # pylint: disable=broad-except
                _handle_error("executive_compensation", exc)
    if "shareholder_votes" in plan:
        response = _call("shareholder_votes", lambda: client.shareholder_votes(ticker, limit=5))
        if response is not None:
            try:
                payload = response.json()
                provenance = response_provenance(response)
                votes = normalise_shareholder_votes(payload, provenance, company_id=company_id, ticker=ticker, as_of=cutoff_dt)
                all_evidence.extend(votes["evidence"])
                equibles_doc.setdefault("governance", {})["shareholder_votes"] = {"meetings": votes["meetings"], "summary": votes["summary"], "provenance": provenance}
                _record("shareholder_votes", "available", summary=votes["summary"], evidence_records=len(votes["evidence"]))
            except Exception as exc:  # pylint: disable=broad-except
                _handle_error("shareholder_votes", exc)

    # --- Transcripts: investor-events selection + bounded speaker turns ---
    if "transcript" in plan:
        events_response = _call("transcript_events", lambda: client.investor_events(ticker, limit=25))
        if events_response is not None:
            try:
                events_payload = events_response.json()
                events_provenance = response_provenance(events_response)
                event = choose_transcript_event(events_payload, as_of=cutoff_dt)
                if event is None:
                    _record("transcript", "empty", reason="no eligible earnings-call transcript before cutoff")
                    summary["limitations"].append("transcript: no eligible earnings call with transcript before cutoff")
                else:
                    transcript_response = _call(
                        "transcript",
                        lambda: client.earnings_call_transcript(
                            ticker,
                            int(event.get("fiscalYear")),
                            int(event.get("fiscalQuarter")),
                            limit=200,
                        ),
                    )
                    if transcript_response is not None:
                        payload = transcript_response.json()
                        provenance = response_provenance(transcript_response)
                        # Bounded pagination: follow hasMore with offset pages
                        # while the page cap and remaining budget allow.
                        combined_turns = list(payload.get("data") or [])
                        pages_fetched = 1
                        max_turn_pages = 3
                        last_payload = payload
                        while last_payload.get("hasMore") and pages_fetched < max_turn_pages:
                            next_offset = pages_fetched * 200
                            next_response = _call(
                                "transcript",
                                lambda next_offset=next_offset: client.earnings_call_transcript(
                                    ticker,
                                    int(event.get("fiscalYear")),
                                    int(event.get("fiscalQuarter")),
                                    limit=200,
                                    offset=next_offset,
                                ),
                            )
                            if next_response is None:
                                break
                            last_payload = next_response.json()
                            combined_turns.extend(last_payload.get("data") or [])
                            pages_fetched += 1
                        payload = {**payload, "data": combined_turns, "hasMore": bool(last_payload.get("hasMore")), "pagesFetched": pages_fetched}
                        built = build_transcript_evidence(
                            payload,
                            event,
                            provenance,
                            company_id=company_id,
                            ticker=ticker,
                            as_of=cutoff_dt,
                        )
                        all_evidence.extend(built["evidence"])
                        built["summary"]["events_provenance"] = events_provenance
                        built["summary"]["pages_fetched"] = pages_fetched
                        built["summary"]["turns_fetched"] = len(combined_turns)
                        if last_payload.get("totalTurnCount") is not None:
                            built["summary"]["total_turn_count"] = last_payload.get("totalTurnCount")
                        if payload.get("hasMore"):
                            built["summary"]["limitations"].append(
                                f"transcript truncated after {pages_fetched} page(s) ({len(combined_turns)} turns fetched); "
                                "provider reports hasMore=true, so later turns were not acquired within the page/budget bound"
                            )
                        equibles_doc["transcript"] = built["summary"]
                        equibles_doc.setdefault("transcript", {})["excerpts"] = [
                            {
                                "evidence_id": item["evidence_id"],
                                "speaker": item.get("speaker"),
                                "speaker_role": item.get("speaker_role"),
                                "section": item.get("section"),
                                "excerpt": item.get("excerpt"),
                            }
                            for item in built["evidence"]
                        ]
                        _record("transcript", "available", summary=built["summary"], evidence_records=len(built["evidence"]))
            except Exception as exc:  # pylint: disable=broad-except
                _handle_error("transcript", exc)

    # --- Risk disclosures: going concern, customer concentration ---
    if "customer_concentration" in plan or "risk" in plan:
        customer_response = _call("customer_concentration", lambda: client.customer_concentration(ticker))
        going_response = _call("going_concern", lambda: client.going_concern(ticker)) if "risk" in plan else None
        if customer_response is not None or going_response is not None:
            try:
                customer_payload = customer_response.json() if customer_response is not None else {}
                going_payload = going_response.json() if going_response is not None else {}
                customer_provenance = response_provenance(customer_response) if customer_response is not None else {}
                going_provenance = response_provenance(going_response) if going_response is not None else {}
                built = build_risk_evidence(
                    going_payload,
                    customer_payload,
                    going_provenance,
                    customer_provenance,
                    company_id=company_id,
                    ticker=ticker,
                    as_of=cutoff_dt,
                )
                all_evidence.extend(built["evidence"])
                equibles_doc["risk"] = built["summary"]
                _record("risk", "available", summary=built["summary"], evidence_records=len(built["evidence"]))
            except Exception as exc:  # pylint: disable=broad-except
                _handle_error("risk", exc)

    if "debt_profile" in plan:
        response = _call("debt_profile", lambda: client.debt_profile(ticker))
        if response is not None:
            try:
                payload = response.json()
                provenance = response_provenance(response)
                debt = extract_debt_profile_summary(payload, as_of=cutoff_dt)
                debt["provenance"] = provenance
                extended = extend_debt_profile(debt, payload, provenance, company_id=company_id, ticker=ticker, as_of=cutoff_dt)
                all_evidence.extend(extended["evidence"])
                equibles_doc["debt_profile"] = extended["summary"]
                _record("debt_profile", "available", summary=extended["summary"], evidence_records=len(extended["evidence"]))
            except Exception as exc:  # pylint: disable=broad-except
                _handle_error("debt_profile", exc)

    if "earnings_briefs" in plan:
        response = _call("earnings_briefs", lambda: client.earnings_briefs(ticker, limit=2))
        if response is not None:
            try:
                payload = response.json()
                provenance = response_provenance(response)
                briefs = []
                for row in payload.get("data") or []:
                    if not isinstance(row, dict):
                        continue
                    call_date = _clean_date(row.get("callDate"))
                    if call_date and call_date > cutoff:
                        continue
                    briefs.append({key: row.get(key) for key in ("fiscalYear", "fiscalQuarter", "callDate", "tldr", "transcriptOnly")})
                equibles_doc["earnings_briefs"] = {"briefs": briefs, "provenance": provenance}
                brief_evidence = build_earnings_brief_evidence(briefs, provenance, company_id=company_id, ticker=ticker, as_of=cutoff_dt)
                all_evidence.extend(brief_evidence)
                _record("earnings_briefs", "available", summary={"briefs": len(briefs)}, evidence_records=len(brief_evidence))
            except Exception as exc:  # pylint: disable=broad-except
                _handle_error("earnings_briefs", exc)

    # --- Issuer IR news headlines (discovery evidence) ---
    if "ir_news" in plan:
        response = _call("ir_news", lambda: client.ir_news(ticker, limit=10))
        if response is not None:
            try:
                payload = response.json()
                provenance = response_provenance(response)
                news = normalise_ir_news(payload, provenance, company_id=company_id, ticker=ticker, as_of=cutoff_dt)
                all_evidence.extend(news["evidence"])
                equibles_doc["ir_news"] = {"items": news["items"], "summary": news["summary"], "provenance": provenance}
                _record("ir_news", "available", summary=news["summary"], evidence_records=len(news["evidence"]))
            except Exception as exc:  # pylint: disable=broad-except
                _handle_error("ir_news", exc)

    # Deterministic what-changed summary over everything acquired above.
    try:
        equibles_doc["change_summary"] = build_change_summary(equibles_doc, cutoff_dt)
    except Exception as exc:  # pylint: disable=broad-except
        summary["limitations"].append(f"change_summary: {type(exc).__name__}: {str(exc)[:180]}")

    metrics_after = _provider_metrics(http)
    deltas = _provider_metric_deltas(http, metrics_before, metrics_after)
    summary["evidence_records"] = len(all_evidence)
    summary["provider_calls"] = deltas
    summary["remaining_budget"] = client.remaining_budget()
    statuses = [v.get("status") for v in summary["capabilities"].values()]
    if all_evidence or any(status == "available" for status in statuses):
        summary["status"] = "available"
    elif statuses and all(status in {"skipped", "empty"} for status in statuses):
        summary["status"] = "skipped"
    else:
        summary["status"] = "unavailable"
    equibles_doc["summary"] = summary
    equibles_doc["status"] = summary["status"]
    return {"evidence": all_evidence, "summary": summary, "provider_calls": deltas}


def equibles_operating_kpi_points(
    document: dict,
    *,
    cutoff_date: date | None = None,
) -> list[dict]:
    """Return normalized KPI points attached during acquisition, filtered to the analytical cutoff."""
    equibles = document.get("equibles") if isinstance(document.get("equibles"), dict) else {}
    points = ((equibles.get("kpis") or {}).get("points") if isinstance(equibles.get("kpis"), dict) else None) or []
    if cutoff_date is None:
        return [point for point in points if isinstance(point, dict)]
    cutoff_str = cutoff_date.isoformat()
    return [point for point in points if isinstance(point, dict) and str(point.get("period_end") or "") <= cutoff_str and str(point.get("published_at") or "")[:10] <= cutoff_str]


# --- Non-SEC issuer identity and canonical package construction ---------------------------------


def _normalise_company_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").casefold())


def lookup_equibles_listing(
    query: str,
    *,
    http: Any,
    client: Any = None,
    exchange: str | None = None,
    market: str | None = None,
    currency: str | None = None,
    prefer_local_ordinary: bool = True,
) -> dict | None:
    """Resolve a ticker/name/ISIN query to a single Equibles listing (no fuzzy collision guessing).

    ``EXCHANGE:TICKER`` queries parse to an exact exchange-qualified ticker.
    For ISIN queries the candidate whose listing market matches the ISIN
    country prefix (FR -> XPAR/FR, IT -> MTAA/IT, DE -> XETR/DE) is preferred
    over a US/OTC depositary listing of the same issuer; explicit
    exchange/market/currency arguments constrain the pool before ranking.
    Selection is deterministic: provider ``primary`` is only a late tie-break
    and ticker lexicographic order is never used. When distinct issuers or
    equally plausible instruments remain, ``None`` is returned rather than
    guessed. Successful results carry compact ``candidates`` and a
    ``selection_basis`` alongside the existing fields.
    """
    from ..data.equibles import EquiblesClient  # pylint: disable=import-outside-toplevel

    client = client or EquiblesClient(http)
    if not client.configured:
        return None
    text_query = str(query or "").strip()
    if not text_query:
        return None
    offline = isinstance(getattr(http, "transport", None), OfflineTransport)
    remaining = client.remaining_budget()
    if not offline and remaining is not None and remaining <= 0:
        return None
    upper_query = text_query.upper()
    is_isin_query = bool(re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}\d", upper_query) or re.fullmatch(r"[A-Z]{2}[A-Z0-9]{10}", upper_query))
    isin_country = upper_query[:2] if is_isin_query else None
    exchange_ticker_match = re.fullmatch(r"([A-Za-z0-9]{1,12}):([A-Za-z0-9][A-Za-z0-9.\-/]*)", text_query)
    parsed_exchange = exchange_ticker_match.group(1).upper() if exchange_ticker_match else None
    parsed_ticker = exchange_ticker_match.group(2).upper() if exchange_ticker_match else None
    explicit_exchange = (str(exchange).strip().upper() if exchange else None) or parsed_exchange
    try:
        response = client.listings(isin=upper_query, limit=20) if is_isin_query else client.listings(query=text_query, limit=20)
        payload = response.json()
        rows_probe = [row for row in (payload.get("data") or []) if isinstance(row, dict) and row.get("ticker")]
        if parsed_exchange and parsed_ticker and not any(str(row.get("ticker") or "").upper() == upper_query for row in rows_probe):
            # The provider search may not match a qualified ticker verbatim;
            # retry with the bare symbol and filter client-side below.
            try:
                retry_response = client.listings(query=parsed_ticker, limit=20)
                retry_payload = retry_response.json()
                retry_rows = [row for row in (retry_payload.get("data") or []) if isinstance(row, dict) and row.get("ticker")]
                if retry_rows:
                    response = retry_response
                    payload = retry_payload
            except Exception:  # pylint: disable=broad-except
                pass
    except Exception:  # pylint: disable=broad-except
        return None
    rows = [row for row in payload.get("data") or [] if isinstance(row, dict) and row.get("ticker")]
    if not rows:
        return None
    target = upper_query
    target_key = _normalise_company_key(text_query)

    def _row_exchange(row: dict) -> str | None:
        declared = str(row.get("exchange") or "").strip().upper()
        if declared:
            return declared
        ticker_text = str(row.get("ticker") or "")
        return ticker_text.split(":", 1)[0].upper() if ":" in ticker_text else None

    def _compact(row: dict) -> dict:
        return {
            "ticker": str(row.get("ticker") or "").strip(),
            "market": row.get("market"),
            "currency": row.get("currency"),
            "isin": row.get("isin"),
            "security_type": row.get("securityType"),
            "primary": row.get("primary"),
        }

    candidates: list[dict] = []
    seen_compact: set[tuple] = set()
    for row in rows:
        compact = _compact(row)
        dedupe_key = (compact["ticker"].upper(), str(compact["market"] or ""), str(compact["currency"] or ""), str(compact["isin"] or ""), str(compact["security_type"] or ""), str(compact["primary"]))
        if dedupe_key not in seen_compact:
            seen_compact.add(dedupe_key)
            candidates.append(compact)

    # Pool narrowing: ISIN identity, exact exchange:ticker, then exact matches.
    if is_isin_query:
        pool = [row for row in rows if str(row.get("isin") or "").upper() == target]
        if not pool:
            return None
    elif parsed_exchange and parsed_ticker:
        pool = [row for row in rows if str(row.get("ticker") or "").upper() == target]
        if not pool:
            pool = [
                row
                for row in rows
                if str(row.get("ticker") or "").upper().rsplit(":", maxsplit=1)[-1] == parsed_ticker and _row_exchange(row) == parsed_exchange
            ]
        if not pool:
            return None
    else:
        exact = [
            row
            for row in rows
            if str(row.get("ticker") or "").upper() == target
            or str(row.get("ticker") or "").upper().rsplit(":", maxsplit=1)[-1] == target
            or _normalise_company_key(row.get("companyName")) == target_key
            or str(row.get("isin") or "").upper() == target
        ]
        pool = exact or list(rows)

    # Explicit constraints narrow the pool; an empty result is unresolved,
    # never a silent fall-back to an unconstrained listing.
    constraints_applied: list[str] = []
    if explicit_exchange and (exchange or parsed_exchange):
        filtered = [row for row in pool if _row_exchange(row) == explicit_exchange]
        if exchange:
            constraints_applied.append(f"explicit_exchange:{explicit_exchange}")
        if filtered:
            pool = filtered
        elif exchange:
            return None
    if market:
        wanted_market = str(market).strip().upper()
        filtered = [row for row in pool if str(row.get("market") or "").upper() == wanted_market]
        constraints_applied.append(f"explicit_market:{wanted_market}")
        if not filtered:
            return None
        pool = filtered
    if currency:
        wanted_currency = str(currency).strip().upper()
        filtered = [row for row in pool if str(row.get("currency") or "").upper() == wanted_currency]
        constraints_applied.append(f"explicit_currency:{wanted_currency}")
        if not filtered:
            return None
        pool = filtered

    # Distinct issuers in the narrowed pool are never resolved by guessing.
    distinct_issuers = {(_normalise_company_key(row.get("companyName")), str(row.get("cik") or ""), str(row.get("lei") or "")) for row in pool}
    if len(distinct_issuers) != 1:
        return None
    if len({_normalise_company_key(row.get("companyName")) for row in pool}) != 1:
        return None

    def _rank(row: dict) -> tuple[int, int, int, int, int]:
        ticker_text = str(row.get("ticker") or "")
        exact_exchange_match = 1 if parsed_exchange and ticker_text.upper() == target else 0
        isin_country_match = 1 if (is_isin_query and prefer_local_ordinary and str(row.get("market") or "").upper() == isin_country) else 0
        ordinary = 1 if (prefer_local_ordinary and str(row.get("securityType") or "") == "OrdinaryShare") else 0
        exchange_listed = 1 if (prefer_local_ordinary and ":" in ticker_text) else 0
        # Provider primary is deliberately the last, weakest component.
        return (
            exact_exchange_match,
            isin_country_match,
            ordinary,
            exchange_listed,
            1 if row.get("primary") is True else 0,
        )

    ranked = sorted(pool, key=_rank, reverse=True)
    best_rank = _rank(ranked[0])
    tied = [row for row in ranked if _rank(row) == best_rank]
    # Identical-ticker duplicates collapse to one instrument; distinct tickers
    # sharing the top rank are equally plausible and must not be guessed.
    distinct_tied_tickers = {str(row.get("ticker") or "").upper() for row in tied}
    if len(distinct_tied_tickers) > 1:
        return None
    chosen = ranked[0]
    rank_labels = ("exact_exchange_ticker", "isin_country_market_match", "ordinary_share_preferred", "exchange_listed_preferred", "provider_primary_tiebreak")
    basis_parts: list[str] = list(constraints_applied)
    if is_isin_query and prefer_local_ordinary and str(chosen.get("market") or "").upper() == isin_country:
        basis_parts.append(f"isin_country_market_match:{isin_country}")
    if len(ranked) > 1:
        runner_rank = _rank(ranked[1])
        for index, (winner_value, runner_value) in enumerate(zip(best_rank, runner_rank, strict=False)):
            if winner_value != runner_value:
                basis_parts.append(rank_labels[index] if index < len(rank_labels) else "deterministic_rank")
                break
    if parsed_exchange and str(chosen.get("ticker") or "").upper() == target and not exchange:
        basis_parts.append(f"exact_exchange_ticker:{target}")
    if not basis_parts:
        basis_parts.append("unique_exact_listing_match")
    selection_basis = ";".join(dict.fromkeys(basis_parts))
    ticker = str(chosen.get("ticker") or "").strip()
    exchange = ticker.split(":", 1)[0] if ":" in ticker else None
    return {
        "ticker": ticker,
        "company_name": chosen.get("companyName"),
        "market": chosen.get("market"),
        "exchange": exchange,
        "currency": chosen.get("currency"),
        "isin": chosen.get("isin"),
        "cusip": chosen.get("cusip"),
        "cik": str(chosen.get("cik")) if chosen.get("cik") else None,
        "lei": chosen.get("lei"),
        "security_type": chosen.get("securityType"),
        "primary": chosen.get("primary"),
        "candidates": candidates,
        "selection_basis": selection_basis,
        "provenance": response_provenance(response),
    }


def build_equibles_financial_package(
    *,
    ticker: str,
    identity: dict,
    http: Any,
    as_of: datetime | date | str | None,
    client: Any = None,
) -> dict:
    """Build the existing canonical financial package shape from Equibles facts for a non-SEC issuer."""
    from ..data.equibles import EquiblesClient  # pylint: disable=import-outside-toplevel

    client = client or EquiblesClient(http)
    if not client.configured:
        raise AuthenticationError("Equibles API key not configured; Equibles financial package unavailable")
    offline = isinstance(getattr(http, "transport", None), OfflineTransport)
    remaining = client.remaining_budget()
    if not offline and remaining is not None and remaining <= 0:
        raise QuotaExhaustedError("Equibles local daily budget exhausted")
    cutoff_dt = _as_of_datetime(as_of)
    response = client.financial_facts(ticker)
    payload = response.json()
    provenance = response_provenance(response)
    currency = str(identity.get("reporting_currency") or identity.get("currency") or "").upper() or None
    if not currency:
        # Infer reporting currency from the units attached to the returned financial facts.
        for entry in payload.get("data") or []:
            if isinstance(entry, dict) and entry.get("unit") in _CURRENCY_CODES:
                currency = entry.get("unit")
                break
    currency = currency or "USD"
    package = {
        "ticker": str(ticker).upper(),
        "reporting_currency": currency,
        "fx_translation": {
            "rate": 1.0,
            "reporting_per_valuation": 1.0,
            "source": "equibles_primary_listing_currency",
            "status": "verified" if currency == str(identity.get("currency") or currency).upper() else "not_applicable_no_market_conversion",
        },
        "ads_ratio": {"ratio": 1.0, "status": "not_applicable_local_ordinary_listing", "confidence": "medium"},
        "company_inputs": {
            "company_id": str(identity.get("company_id") or identity.get("canonical_ticker") or ticker).lower(),
            "ticker": str(ticker).upper(),
            "entity_name": identity.get("legal_name") or identity.get("canonical_name") or ticker,
            "cik": identity.get("canonical_cik") or identity.get("cik"),
            "reporting_currency": currency,
            "unit": "millions",
            "accounting_standard": identity.get("accounting_basis") or "unknown",
            "actuals": {},
            "facts": {},
            "history": [],
            "missing_metrics": [],
            "stale_metrics": [],
            "notes": [
                (
                    "Canonical package constructed from Equibles structured financial facts for a non-SEC primary listing; "
                    "source provenance retained per fact; accounting basis not inferred without a verified filing description."
                )
            ],
            "source_digests": {"equibles_financial_facts": provenance.get("sha256")},
            "source_urls": {},
            "annual_filing": None,
            "retrieved_at": provenance.get("retrieved_at"),
        },
        "financial_data_quality": {
            "reporting_currency": currency,
            "anchor_basis": "equibles_structured_financial_facts",
            "source": "Equibles",
            "warnings": [],
            "alternative_sources": [
                {
                    "provider": "Equibles",
                    "endpoint": "/stocks/{ticker}/financial-facts",
                    "source_url": provenance.get("source_url"),
                    "sha256": provenance.get("sha256"),
                    "retrieved_at": provenance.get("retrieved_at"),
                }
            ],
        },
        "source": "Equibles",
        "equibles_enrichment": {"status": "available", "provenance": provenance},
    }
    merge = merge_equibles_facts(package, payload, provenance, as_of=cutoff_dt)
    package["equibles_enrichment"]["financial_facts"] = merge
    history_periods = [str(row.get("period_end")) for row in package["company_inputs"]["history"] if isinstance(row, dict) and row.get("period_end")]
    if history_periods:
        latest_period = max(history_periods)
        quality = package.setdefault("financial_data_quality", {})
        quality["annual_report_date"] = latest_period
        quality["annual_report_date_source"] = "Equibles financial-facts latest eligible annual periodEnd"
        quality["metric_periods"] = {"latest_period_end": latest_period, "history_period_count": len(history_periods)}
        quality["reporting_currency"] = package.get("reporting_currency")
    return {"package": package, "summary": merge, "provenance": provenance}
