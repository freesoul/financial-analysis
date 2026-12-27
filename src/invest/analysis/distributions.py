# pylint: disable=line-too-long,too-many-branches,too-many-locals,too-many-statements,too-many-return-statements,missing-function-docstring,consider-using-dict-items,use-maxsplit-arg,unused-argument,too-many-boolean-expressions
"""Milestone 7.5.6 WP4 — deterministic shareholder-distribution evidence (offline).

Extracts dividend / buyback / share-count / SBC timeline evidence from a company
document's ``financial_package.company_inputs`` (history / actuals / facts) and,
when present in the local SEC cache, from the cached SEC companyfacts body whose
metadata URL matches ``source_urls.companyfacts`` (CIK must match).  No network
access is ever made and cached files are never mutated.

Classification is exactly one of::

    verified_non_payer
    payer_with_forecast_evidence
    payer_insufficient_forecast_evidence
    missing_evidence

Rules (conservative, evidence-first):

* Facts filed after the document as-of cutoff are never used (filing/as-of
  cutoff filtering), and currency is assessed explicitly (latest annual and
  interim period/filing dates versus the cutoff).
* ``verified_non_payer`` requires current credible issuer-specific negative
  evidence: an explicit issuer no-dividend disclosure with no contradicting
  positive dividend evidence and no initiation/suspension contradiction,
  verified zero recent annual *and* interim ordinary dividends, or a current
  complete companyfacts dataset (at least three annual cash-flow periods,
  CIK-matched, latest period/filing within the current annual cycle) containing
  no ordinary-dividend tag at all while the document contains no dividend
  payment/policy reference.  Missing or stale data alone (no cache, no history,
  stale filings) is ``missing_evidence``/insufficient, never a verified zero.
* ``payer_with_forecast_evidence`` requires a defensible forecast basis: an
  explicit *issuer* dividend-continue policy statement (filing/board/guidance
  evidence with issuer provenance — analyst/commentary prose never qualifies),
  at least three annual periods of positive ordinary dividends (latest annual
  period positive, spanning at least two years), or positive annual dividends
  plus sustained interim declaration continuity.  The forecast is always an
  explicitly *conditional* hold-current-DPS scenario: it is not proof of
  continuity, and no dividend growth is extrapolated.  Broad dividend totals
  (which may embed specials) are distinguished from ordinary-specific totals;
  specials embedded in a broad total are removed where special-dividend
  evidence for the same period allows.  Special dividends are never extrapolated.
  Interim DPS declarations are included in classification and (annualised only
  when no current annual DPS exists) in the forecast basis.  DPS amounts are
  adjusted for splits/reverse splits after their period and converted for
  ADS/FX only on explicit document evidence, and the yield is evaluated against
  the scenario initial price in its own (valuation/reporting) currency.
* A payer without either basis is ``payer_insufficient_forecast_evidence``.
* Buybacks are evidence only.  They are never converted into a dividend yield
  (the DCF share-count path already reflects buybacks/dilution; adding a
  buyback yield would double count).  Whether historical buybacks are already
  represented in the DCF share forecast is recorded explicitly.

The returned structure is plain JSON-serialisable data.  Raw reported values
and derived values (e.g. annual DPS derived as total dividends divided by
shares) are labelled as such on every record.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..coercion import parse_date as _parse_date
from ..coercion import to_float as _num
from ..resources import data_json

_DISTRIBUTION_RULES = data_json("analysis/distribution_rules.json")
STATES = tuple(_DISTRIBUTION_RULES["states"])

# Tags (lower-cased, taxonomy stripped) carrying ordinary-dividend totals.
# Order is priority order when several tags report the same annual period.
_ORDINARY_TOTAL_PRIORITY = tuple(_DISTRIBUTION_RULES["ordinary_total_priority"])
_BUYBACK_TAGS = tuple(_DISTRIBUTION_RULES["buyback_tags"])
_ISSUANCE_TAGS = (
    "proceedsfromissuanceofcommonstock",
    "proceedsfromissuanceofpreferredstock",
    "proceedsfromissuancecapitalstock",
)
# Annual cash-flow tags whose presence over recent periods proves the cached
# companyfacts dataset is complete for a ``complete_dataset`` negative-evidence
# determination (the cash-flow statement itself is present and annual).
_COMPLETENESS_TAGS = tuple(_DISTRIBUTION_RULES["completeness_tags"])
# Full-year companyfacts durations are ~364-366 days; 9-month YTD rows are
# ~273 days and must NOT be treated as annual periods.  340 separates the two.
_ANNUAL_MIN_DAYS = 340

_NO_DIVIDEND_PATTERNS = tuple(re.compile(row["pattern"], re.IGNORECASE) if row.get("ignore_case") else re.compile(row["pattern"]) for row in _DISTRIBUTION_RULES["no_dividend_patterns"])
_CONTINUE_PATTERNS = tuple(re.compile(row["pattern"], re.IGNORECASE) if row.get("ignore_case") else re.compile(row["pattern"]) for row in _DISTRIBUTION_RULES["continue_patterns"])
_DIVIDEND_REFERENCE_PATTERN = re.compile(
    r"(dividends?\b[^.]{0,70}\b(pay|paid|payable|declared|per share|policy|distribution))|"
    r"(\b(pay|paid|paying|declare|declared|quarterly|annual|regular)\b[^.]{0,70}\bdividends?\b)",
    re.IGNORECASE,
)
# Initiation/suspension contradictions (issuer-source only, see _text_hits).
# Patterns require "dividend" adjacent to the action so that e.g. a suspended
# share-repurchase program never triggers a dividend suspension.
_INITIATION_PATTERNS = (
    re.compile(r"\b(initiated|initiation|commenced|commence|began|begin|started|start)\b[^.]{0,60}\b(first|initial|regular|quarterly|a\s+new)?\s*(cash\s+)?dividends?\b", re.IGNORECASE),
    re.compile(r"\b(first|initial)\s+(cash\s+)?dividends?\b[^.]{0,80}\b(declared|paid|payable|commenced|initiated)\b", re.IGNORECASE),
    re.compile(r"\bdeclared\s+(?:its\s+)?first\s+dividends?\b", re.IGNORECASE),
)
_SUSPENSION_PATTERNS = (
    re.compile(r"\bdividends?\b[^.]{0,60}\b(suspend\w*|discontinu\w*|ceased|halted)\b", re.IGNORECASE),
    re.compile(r"\b(suspend\w*|discontinu\w*|ceased|halted)\b[^.]{0,60}\bdividends?\b", re.IGNORECASE),
    re.compile(r"\bdividend\s+suspension\b", re.IGNORECASE),
)
# Tags whose totals are ordinary-dividend-specific (exclude specials by
# construction) versus broad totals that may embed special dividends.
_ORDINARY_SPECIFIC_TAGS = set(_DISTRIBUTION_RULES["ordinary_specific_tags"])
_BROAD_TOTAL_TAGS = set(_DISTRIBUTION_RULES["broad_total_tags"])
# Currency window for "current" annual-cycle evidence (latest annual period and
# latest filing relative to the as-of cutoff).  Interim continuity uses its own
# tighter trailing window below.
_CURRENT_ANNUAL_WINDOW_DAYS = 550
_INTERIM_CONTINUITY_WINDOW_DAYS = 730
_INTERIM_LATEST_MAX_AGE_DAYS = 400


def _duration_days(row):
    start = _parse_date(row.get("start"))
    end = _parse_date(row.get("end"))
    if start is None or end is None:
        return None
    return (end - start).days


def _document_cutoff(document, inputs=None):
    """Analytical as-of cutoff date for filing/as-of filtering (never invented)."""
    candidates = []
    if isinstance(document, dict):
        candidates.append(document.get("as_of"))
        point_in_time = document.get("point_in_time") if isinstance(document.get("point_in_time"), dict) else {}
        candidates.extend([point_in_time.get("requested_as_of"), point_in_time.get("as_of")])
    if inputs:
        candidates.append(inputs.get("as_of"))
    for candidate in candidates:
        parsed = _parse_date(candidate)
        if parsed is not None:
            return parsed
    return None


def _split_events(document, inputs):
    """Explicit split/reverse-split events recorded on the document, if any.

    Accepts the generic corporate-action shape
    ``{type: split|reverse_split, ratio: new-shares-per-old-share, effective_date}``
    under ``corporate_actions`` (document or company inputs) and an explicit
    ``split_adjustment`` block (``{ratio, effective_date}`` or ``{splits: [...]}``).
    No split is inferred when no such evidence is present.
    """
    events: list[dict] = []

    def add(item, *, require_split_type=False):
        if not isinstance(item, dict):
            return
        action_type = str(item.get("type") or item.get("action_type") or "").lower()
        if require_split_type and "split" not in action_type:
            return
        ratio = _num(item.get("ratio") if item.get("ratio") is not None else item.get("factor"))
        effective = _parse_date(item.get("effective_date") or item.get("date") or item.get("effective"))
        if ratio is None or ratio <= 0 or ratio == 1.0 or effective is None:
            return
        events.append({"effective_date": effective.isoformat(), "ratio": float(ratio), "type": action_type or "split"})

    for source in (document if isinstance(document, dict) else {}, inputs or {}):
        actions = source.get("corporate_actions") if isinstance(source, dict) else None
        if isinstance(actions, list):
            for item in actions:
                add(item, require_split_type=True)
        adjustment = source.get("split_adjustment") if isinstance(source, dict) else None
        if isinstance(adjustment, dict):
            if isinstance(adjustment.get("splits"), list):
                for item in adjustment["splits"]:
                    add(item)
            else:
                add(adjustment)
        elif isinstance(adjustment, list):
            for item in adjustment:
                add(item)
    return sorted(events, key=lambda row: row["effective_date"])


def _annotate_split_adjustment(record, splits):
    """Annotate a per-share record with its current-share-basis value.

    A DPS reported for a period ending before a split is on the pre-split share
    count; expressed per current share it is ``reported / cumulative split ratio``
    (the corporate-action convention: quantity x ratio, price / ratio).
    """
    value = _num(record.get("value"))
    period_end = _parse_date(record.get("period_end"))
    if value is None or period_end is None or not splits:
        record["split_adjusted_value"] = None
        record["split_factor_cumulative"] = 1.0
        return record
    factor = 1.0
    applied = []
    for event in splits:
        effective = _parse_date(event.get("effective_date"))
        if effective is not None and period_end < effective:
            factor *= float(event["ratio"])
            applied.append(event)
    record["split_factor_cumulative"] = factor
    record["split_adjusted_value"] = (value / factor) if factor != 1.0 else value
    if applied:
        record["split_events_applied"] = applied
    return record


def _dps_effective_value(record):
    """Per-share DPS on the current share basis (split-adjusted when evidenced)."""
    if not isinstance(record, dict):
        return None
    adjusted = _num(record.get("split_adjusted_value"))
    if adjusted is not None:
        return adjusted
    return _num(record.get("value"))


def _unwrap(document):
    if not isinstance(document, dict):
        return {}
    if "financial_package" not in document and isinstance(document.get("results"), list) and document["results"]:
        first = document["results"][0]
        if isinstance(first, dict):
            return first
    return document


def _company_inputs(document):
    package = document.get("financial_package") if isinstance(document.get("financial_package"), dict) else {}
    inputs = package.get("company_inputs") if isinstance(package.get("company_inputs"), dict) else {}
    if not inputs and isinstance(document.get("company_inputs"), dict):
        inputs = document["company_inputs"]
    return inputs or {}


def _document_cik(document, inputs):
    for candidate in (
        inputs.get("cik"),
        (document.get("identity") or {}).get("cik") if isinstance(document.get("identity"), dict) else None,
        (document.get("market") or {}).get("cik") if isinstance(document.get("market"), dict) else None,
    ):
        value = _num(candidate)
        if value is not None:
            return int(value)
    return None


def _find_companyfacts(cache_root, url, cik):
    """Locate the cached companyfacts body whose metadata URL matches ``url``.

    Metadata files are the small JSON sidecars next to ``.body`` payloads.
    The body CIK must match the document CIK when the CIK is known.
    Returns ``(metadata_path, body_path, body_dict)`` or ``(None, None, None)``.
    """
    if not url or not cache_root:
        return None, None, None
    root = Path(cache_root)
    if not root.exists():
        return None, None, None
    candidates = []
    for path in root.rglob("*.json"):
        try:
            if path.stat().st_size > 16384:
                continue
        except OSError:
            continue
        candidates.append(path)
    for path in sorted(candidates, key=str):
        try:
            meta = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if meta.get("url") != url:
            continue
        body_path = path.with_suffix(".body")
        if not body_path.exists():
            continue
        try:
            body = json.loads(body_path.read_bytes())
        except (OSError, ValueError):
            continue
        body_cik = _num(body.get("cik"))
        if cik is not None and body_cik is not None and int(body_cik) != int(cik):
            continue
        return path, body_path, body
    return None, None, None


def _dedup_cf_rows(rows):
    """One row per (end, start, unit): latest filed (then accession) wins."""
    best = {}
    for row in rows:
        key = (row.get("end"), row.get("start"), row.get("unit"))
        rank = (str(row.get("filed") or ""), str(row.get("accn") or ""))
        if key not in best or rank > best[key][0]:
            best[key] = (rank, row)
    return [row for _, row in sorted(best.values(), key=lambda item: str(item[1].get("end") or ""))]


def _is_dividend_tag(tag_lower):
    return "dividend" in tag_lower


def _dividend_exclusion(tag_lower):
    """True for dividend-tagged concepts that are NOT ordinary common dividends."""
    if "sharebasedcompensation" in tag_lower or "arrangement" in tag_lower:
        return "sbc_assumption_excluded"
    if "preferred" in tag_lower:
        return "preferred_excluded"
    if "minority" in tag_lower or "noncontrolling" in tag_lower:
        return "minority_interest_excluded"
    if "equitymethod" in tag_lower:
        return "equity_method_excluded"
    if "payable" in tag_lower:
        return "payable_excluded"
    if "expecteddividend" in tag_lower or "dividendrate" in tag_lower:
        return "assumption_rate_excluded"
    return None


def _cf_records(body, body_path, url, cutoff=None):
    """Extract deduped annual/interim companyfacts records by concept.

    ``cutoff`` (the document as-of date) is a hard filing/as-of filter: facts
    filed after the cutoff — or for periods ending after it — are never used,
    regardless of when the cached dataset was retrieved.
    """
    out = {
        "ordinary_totals": [],
        "dps_declared": [],
        "dps_cash_paid": [],
        "special_totals": [],
        "excluded_dividend_records": [],
        "buybacks": [],
        "issuance": [],
        "sbc": [],
        "shares_basic": [],
        "shares_diluted": [],
        "shares_outstanding": [],
        "completeness_annual_periods": [],
        "completeness_records": [],
        "excluded_after_cutoff": [],
    }
    facts = body.get("facts") if isinstance(body.get("facts"), dict) else {}
    for taxonomy, tags in facts.items():
        if not isinstance(tags, dict):
            continue
        for tag, concept in tags.items():
            if not isinstance(concept, dict):
                continue
            tag_lower = str(tag).lower()
            units = concept.get("units") if isinstance(concept.get("units"), dict) else {}
            all_rows = []
            for unit, rows in units.items():
                for row in rows or []:
                    tagged = dict(row)
                    tagged.setdefault("unit", unit)
                    if cutoff is not None:
                        filed_date = _parse_date(tagged.get("filed"))
                        period_end_date = _parse_date(tagged.get("end"))
                        if (filed_date is not None and filed_date > cutoff) or (period_end_date is not None and period_end_date > cutoff):
                            if len(out["excluded_after_cutoff"]) < 20:
                                out["excluded_after_cutoff"].append(
                                    {"tag": f"{taxonomy}:{tag}", "period_end": tagged.get("end"), "filed": tagged.get("filed"), "reason": "filed_or_period_after_asof_cutoff"}
                                )
                            continue
                    all_rows.append(tagged)
            if not all_rows:
                continue

            def record(row, kind, value_kind="raw_reported", _taxonomy=taxonomy, _tag=tag):
                currency = None
                unit = row.get("unit") or ""
                if "/" in unit:
                    currency = unit.split("/")[0] or None
                elif unit:
                    currency = unit
                return {
                    "concept": kind,
                    "value_kind": value_kind,
                    "value": _num(row.get("val")),
                    "raw_value": row.get("val"),
                    "unit": unit or None,
                    "currency": currency,
                    "period_end": row.get("end"),
                    "period_start": row.get("start"),
                    "form": row.get("form"),
                    "filed": row.get("filed"),
                    "accession": row.get("accn"),
                    "fp": row.get("fp"),
                    "tag": f"{_taxonomy}:{_tag}",
                    "taxonomy": _taxonomy,
                    "source_type": "companyfacts_cache",
                    "source_locator": f"{body_path}#{_taxonomy}:{_tag}",
                    "source_url": url,
                }

            annual_rows = _dedup_cf_rows([r for r in all_rows if (_duration_days(r) or 0) >= _ANNUAL_MIN_DAYS])
            interim_rows = _dedup_cf_rows([r for r in all_rows if r.get("start") and (_duration_days(r) or 0) < _ANNUAL_MIN_DAYS])
            instant_rows = _dedup_cf_rows([r for r in all_rows if not r.get("start")])

            if tag_lower in _COMPLETENESS_TAGS:
                for row in annual_rows:
                    out["completeness_annual_periods"].append(row.get("end"))
                    out["completeness_records"].append({"period_end": row.get("end"), "filed": row.get("filed"), "tag": f"{taxonomy}:{tag}"})
            if _is_dividend_tag(tag_lower):
                exclusion = _dividend_exclusion(tag_lower)
                is_special = "special" in tag_lower or "special" in str(concept.get("label") or "").lower()
                is_per_share = any("/shares" in str(r.get("unit") or "") for r in all_rows) or "pershare" in tag_lower.replace("_", "")
                if exclusion or is_special:
                    # Keep a bounded sample of annual exclusions for audit; specials
                    # are kept in full (annual) because they must never be extrapolated.
                    target = out["special_totals"] if (is_special and not exclusion) else out["excluded_dividend_records"]
                    for row in annual_rows:
                        target.append(record(row, "special_dividend_total" if is_special and not exclusion else "excluded_dividend"))
                    continue
                if is_per_share:
                    if "cashpaid" in tag_lower:
                        for row in annual_rows:
                            out["dps_cash_paid"].append(record(row, "ordinary_dps_cash_paid_annual"))
                        for row in interim_rows[-12:]:
                            out["dps_cash_paid"].append(record(row, "ordinary_dps_cash_paid_interim"))
                    else:
                        for row in annual_rows:
                            out["dps_declared"].append(record(row, "ordinary_dps_declared_annual"))
                        for row in interim_rows[-12:]:
                            out["dps_declared"].append(record(row, "ordinary_dps_declared_interim"))
                    continue
                # Currency-total dividend tag.  Ordinary-specific tags exclude
                # specials by construction; broad totals (e.g. PaymentsOfDividends)
                # may embed special dividends and are labelled as such (specials
                # are removed later where same-period special evidence allows).
                rank = _ORDINARY_TOTAL_PRIORITY.index(tag_lower) if tag_lower in _ORDINARY_TOTAL_PRIORITY else len(_ORDINARY_TOTAL_PRIORITY)
                if tag_lower in _ORDINARY_SPECIFIC_TAGS:
                    total_scope = "ordinary_specific"
                elif tag_lower in _BROAD_TOTAL_TAGS:
                    total_scope = "broad_total_including_possible_specials"
                else:
                    total_scope = "generic_dividend_total_ambiguous_scope"
                for row in annual_rows:
                    rec = record(row, "ordinary_dividends_paid_annual")
                    rec["tag_priority"] = rank
                    rec["dividend_total_scope"] = total_scope
                    out["ordinary_totals"].append(rec)
                continue
            if tag_lower in _BUYBACK_TAGS:
                for row in annual_rows:
                    out["buybacks"].append(record(row, "share_repurchases_paid_annual"))
            if tag_lower in _ISSUANCE_TAGS:
                for row in annual_rows:
                    out["issuance"].append(record(row, "share_issuance_proceeds_annual"))
            if tag_lower == "sharebasedcompensation":
                for row in annual_rows:
                    out["sbc"].append(record(row, "share_based_compensation_annual"))
            if tag_lower == "weightedaveragenumberofsharesoutstandingbasic":
                for row in annual_rows:
                    out["shares_basic"].append(record(row, "basic_shares_weighted_average_annual"))
            if tag_lower == "weightedaveragenumberofdilutedsharesoutstanding":
                for row in annual_rows:
                    out["shares_diluted"].append(record(row, "diluted_shares_weighted_average_annual"))
            if tag_lower in ("commonstocksharesoutstanding", "entitycommonstocksharesoutstanding", "sharesoutstanding"):
                for row in instant_rows:
                    out["shares_outstanding"].append(record(row, "shares_outstanding_instant"))
    for key in out:
        if key == "completeness_annual_periods":
            continue
        if isinstance(out[key], list):
            out[key] = sorted(out[key], key=lambda r: (str(r.get("period_end") or ""), str(r.get("tag") or "")))
    out["completeness_annual_periods"] = sorted(set(p for p in out["completeness_annual_periods"] if p))
    return out


def _history_records(inputs):
    out = {"ordinary_totals": [], "buybacks": [], "sbc": [], "shares_basic": [], "shares_diluted": [], "shares_outstanding": [], "annual_periods": []}
    currency = inputs.get("reporting_currency")
    unit = inputs.get("unit")
    history = inputs.get("history") if isinstance(inputs.get("history"), list) else []
    metric_map = {
        "dividends_paid": ("ordinary_totals", "ordinary_dividends_paid_annual"),
        "dividends": ("ordinary_totals", "ordinary_dividends_paid_annual"),
        "buybacks": ("buybacks", "share_repurchases_paid_annual"),
        "share_repurchases": ("buybacks", "share_repurchases_paid_annual"),
        "sbc": ("sbc", "share_based_compensation_annual"),
        "share_based_compensation": ("sbc", "share_based_compensation_annual"),
        "diluted_shares": ("shares_diluted", "diluted_shares_weighted_average_annual"),
        "basic_shares": ("shares_basic", "basic_shares_weighted_average_annual"),
        "shares_outstanding": ("shares_outstanding", "shares_outstanding_instant"),
    }
    annual_metric_keys = {"revenue", "operating_cash_flow", "dividends_paid", "buybacks", "net_income"}
    for entry in history:
        if not isinstance(entry, dict):
            continue
        metrics = entry.get("metrics") if isinstance(entry.get("metrics"), dict) else {}
        sources = entry.get("sources") if isinstance(entry.get("sources"), dict) else {}
        period_end = entry.get("period_end")
        is_annual = (bool(annual_metric_keys.intersection(metrics.keys())) and len(metrics) > 1) or entry.get("annual_period") is True
        if is_annual and period_end:
            out["annual_periods"].append(period_end)
        for metric, (bucket, concept) in metric_map.items():
            if metric not in metrics:
                continue
            value = _num(metrics.get(metric))
            if value is None:
                continue
            source = sources.get(metric) if isinstance(sources.get(metric), dict) else {}
            out[bucket].append(
                {
                    "concept": concept,
                    "value_kind": "raw_reported_in_document_units",
                    "value": value,
                    "raw_value": metrics.get(metric),
                    "unit": unit,
                    "currency": currency,
                    "period_end": period_end,
                    "period_start": None,
                    "form": None,
                    "filed": source.get("filed"),
                    "accession": None,
                    "fp": "FY" if is_annual else None,
                    "tag": source.get("tag"),
                    "taxonomy": None,
                    "source_type": "company_inputs_history",
                    "source_locator": f"financial_package.company_inputs.history[{period_end}].metrics.{metric}",
                    "source_url": (inputs.get("source_urls") or {}).get("companyfacts") if isinstance(inputs.get("source_urls"), dict) else None,
                    "annual_period": is_annual,
                }
            )
    # Facts/actuals supplement: only used per-period below when history has no
    # record for that concept+period.  Facts carry full-unit raw values.
    facts = inputs.get("facts") if isinstance(inputs.get("facts"), dict) else {}
    fact_records = []
    for metric, (bucket, concept) in metric_map.items():
        fact = facts.get(metric)
        if not isinstance(fact, dict):
            continue
        value = _num(fact.get("raw_value") if fact.get("raw_value") is not None else fact.get("value_m"))
        if value is None:
            continue
        fact_records.append(
            {
                "bucket": bucket,
                "concept": concept,
                "value_kind": "raw_reported",
                "value": value,
                "raw_value": fact.get("raw_value"),
                "unit": fact.get("unit"),
                "currency": (str(fact.get("unit") or "").split("/")[0] or None) if fact.get("unit") else currency,
                "period_end": fact.get("period_end"),
                "period_start": fact.get("period_start"),
                "form": fact.get("form"),
                "filed": fact.get("filed"),
                "accession": fact.get("accession"),
                "fp": "FY" if fact.get("period_start") else None,
                "tag": fact.get("original_tag") or fact.get("tag"),
                "taxonomy": fact.get("taxonomy"),
                "source_type": "company_inputs_facts",
                "source_locator": f"financial_package.company_inputs.facts.{metric}",
                "source_url": (inputs.get("source_urls") or {}).get("companyfacts") if isinstance(inputs.get("source_urls"), dict) else None,
                "annual_period": bool(fact.get("period_start")),
            }
        )
    out["fact_records"] = fact_records
    return out


def _dividend_event_records(document, cutoff, splits):
    """Collect canonical provider dividend-event evidence for distribution logic.

    Provider adapters (for example Equibles) normalise their payload into
    ``shareholder_distribution_observation`` evidence records carrying
    ``distribution_events`` / ``distribution_annual_events`` in the existing
    DPS record shape.  This module remains provider-agnostic: it applies the
    analytical cutoff, evidence provenance and split adjustment, then lets the
    existing distribution classifier decide whether the events are usable.
    """
    meta = {
        "present": False,
        "providers": [],
        "rows_observed": 0,
        "rows_excluded": 0,
        "interim_records": [],
        "annual_records": [],
        "frequency": None,
        "as_of": None,
        "verified_zero_in_window": False,
        "limitations": [],
    }
    if not isinstance(document, dict):
        return meta
    evidence = document.get("evidence") if isinstance(document.get("evidence"), list) else []
    for record in evidence:
        if not isinstance(record, dict) or record.get("kind") != "shareholder_distribution_observation":
            continue
        if "distribution_events" not in record and "distribution_annual_events" not in record:
            continue
        meta["present"] = True
        provider = str(record.get("provider") or "").strip()
        if provider and provider not in meta["providers"]:
            meta["providers"].append(provider)
        if record.get("provider_observed_frequency"):
            meta["frequency"] = record.get("provider_observed_frequency")
        if record.get("published_at"):
            meta["as_of"] = str(record.get("published_at"))[:10]
        if record.get("verified_zero_distributions"):
            meta["verified_zero_in_window"] = True
        observed = record.get("provider_event_rows_observed")
        if observed is None:
            observed = len(record.get("distribution_events") or []) + len(record.get("distribution_annual_events") or [])
        meta["rows_observed"] += int(_num(observed) or 0)
        meta["rows_excluded"] += int(_num(record.get("provider_event_rows_excluded")) or 0)
        for limitation in record.get("provider_event_conversion_limitations") or []:
            if limitation not in meta["limitations"]:
                meta["limitations"].append(limitation)
        for source_key, target_key in (("distribution_events", "interim_records"), ("distribution_annual_events", "annual_records")):
            for raw in record.get(source_key) or []:
                if not isinstance(raw, dict):
                    continue
                rec = dict(raw)
                period_end = _parse_date(rec.get("period_end"))
                if cutoff is not None and period_end is not None and period_end > cutoff:
                    meta["rows_excluded"] += 1
                    continue
                if record.get("source_url") and not rec.get("source_url"):
                    rec["source_url"] = record.get("source_url")
                if provider and not rec.get("provider"):
                    rec["provider"] = provider
                if record.get("evidence_id"):
                    rec["evidence_id"] = record.get("evidence_id")
                if rec.get("provider_special_dividend_labeling") == "not_provided":
                    limitation = "provider does not label special dividends; special distributions are not assumed to recur"
                    if limitation not in meta["limitations"]:
                        meta["limitations"].append(limitation)
                _annotate_split_adjustment(rec, splits)
                meta[target_key].append(rec)
    return meta


def _dividend_event_duplicate(record, existing_interim):
    """Classify a provider interim event against filing-derived interim DPS records."""
    rec_date = _parse_date(record.get("period_end"))
    rec_value = _dps_effective_value(record)
    rec_currency = str(record.get("currency") or "").upper()
    if rec_date is None or rec_value is None:
        return None
    near_match = False
    for existing in existing_interim:
        if "interim" not in str(existing.get("concept") or ""):
            continue
        ex_date = _parse_date(existing.get("period_end"))
        if ex_date is None or abs((rec_date - ex_date).days) > 45:
            continue
        ex_currency = str(existing.get("currency") or "").upper()
        if rec_currency and ex_currency and rec_currency != ex_currency:
            continue
        near_match = True
        ex_value = _dps_effective_value(existing)
        if ex_value is None:
            continue
        tolerance = max(0.01, 0.02 * max(abs(rec_value), abs(ex_value)))
        if abs(rec_value - ex_value) <= tolerance:
            return "duplicate"
    return "conflict" if near_match else None


_ISSUER_SOURCE_TOKENS = ("filing", "issuer", "company_disclosure", "annual_report", "sec_edgar", "edgar", "board_statement")
_ANALYST_PATH_SEGMENTS = {"research", "ai_roles", "analyst", "analysts", "commentary", "thesis", "synthesis_claims", "ai_red_flag_claims"}


def _dict_is_issuer_source(node):
    """True when a record carries explicit issuer/filing provenance fields."""
    if not isinstance(node, dict):
        return False
    if node.get("issuer_authored") is True:
        return True
    for field in ("kind", "source_type", "source_kind", "provider", "publisher", "source"):
        value = str(node.get(field) or "").casefold().replace(" ", "_").replace("-", "_")
        if value and any(token in value for token in _ISSUER_SOURCE_TOKENS):
            # Analyst/research claim records reference filings via evidence_ids
            # but carry no filing provenance fields of their own; the tokens
            # above only match explicit kind/provider/publisher/source fields.
            return True
    return False


def _text_hits(document):
    """Search text (outside financial_package data blobs) with issuer provenance.

    Only issuer-source hits (filing excerpts, issuer disclosures, board/guidance
    records carrying filing provenance) can qualify as dividend policy, explicit
    no-dividend disclosure, initiation or suspension evidence.  Analyst/AI
    research prose — including research claims that paraphrase a filing — is
    recorded under ``analyst_policy_references``/``references`` and never
    qualifies as issuer policy.
    """
    no_div_hits, continue_hits, reference_hits, analyst_hits, initiation_hits, suspension_hits = [], [], [], [], [], []
    seen = set()

    def visit(node, path, issuer_context=False):
        if isinstance(node, dict):
            own_issuer = issuer_context or _dict_is_issuer_source(node)
            segments = {seg for seg in re.split(r"[.\[\]]", path.lower()) if seg}
            if segments & _ANALYST_PATH_SEGMENTS and not _dict_is_issuer_source(node):
                own_issuer = False
            if segments & {"filings", "company_filings", "issuer_disclosures", "company_disclosures"}:
                own_issuer = True
            for key, value in node.items():
                if path == "" and key == "financial_package":
                    continue
                visit(value, f"{path}.{key}" if path else str(key), own_issuer)
        elif isinstance(node, list):
            segments = {seg for seg in re.split(r"[.\[\]]", path.lower()) if seg}
            child_context = issuer_context
            if segments & _ANALYST_PATH_SEGMENTS:
                child_context = False
            for idx, value in enumerate(node):
                visit(value, f"{path}[{idx}]", child_context)
        elif isinstance(node, str):
            lowered_path = path.lower()
            if "locator" in lowered_path or len(node) > 2000 or "us-gaap:" in node:
                return
            # Framework/rule labels (e.g. red-flag coverage CAP_DIVIDEND.label)
            # are present for every issuer and are not issuer-specific evidence.
            if lowered_path.endswith(".label") or lowered_path.endswith("label"):
                return
            is_continue = any(p.search(node) for p in _CONTINUE_PATTERNS)
            is_no_div = any(p.search(node) for p in _NO_DIVIDEND_PATTERNS)
            is_initiation = any(p.search(node) for p in _INITIATION_PATTERNS)
            is_suspension = any(p.search(node) for p in _SUSPENSION_PATTERNS)
            is_ref = bool(_DIVIDEND_REFERENCE_PATTERN.search(node)) or is_continue or is_no_div or is_initiation or is_suspension
            _segments = [seg for seg in re.split(r"[.\[\]]", lowered_path) if seg]
            _last_key = _segments[-1] if _segments else ""
            key_is_policy = "dividend" in _last_key and any(word in _last_key for word in ("polic", "guidance", "payout"))
            excerpt = node[:300]
            dedup_key = (path.rsplit("[", 1)[0], excerpt[:80], bool(issuer_context))
            if dedup_key in seen:
                return
            seen.add(dedup_key)
            hit = {"path": path, "excerpt": excerpt, "issuer_source": bool(issuer_context)}
            if issuer_context and is_suspension:
                suspension_hits.append({**hit, "kind": "dividend_suspension_issuer_evidence"})
            if issuer_context and is_initiation:
                initiation_hits.append({**hit, "kind": "dividend_initiation_issuer_evidence"})
            if is_no_div:
                if issuer_context:
                    no_div_hits.append({**hit, "kind": "explicit_no_dividend"})
                else:
                    analyst_hits.append({**hit, "kind": "analyst_no_dividend_prose_not_issuer_evidence"})
            elif is_continue or (key_is_policy and issuer_context):
                if issuer_context:
                    continue_hits.append({**hit, "kind": "dividend_continue_policy"})
                else:
                    analyst_hits.append({**hit, "kind": "analyst_continue_prose_not_issuer_policy"})
            elif is_ref:
                reference_hits.append({**hit, "kind": "dividend_reference"})
            if (is_continue or is_no_div) and not issuer_context and is_ref and not any(row.get("excerpt") == excerpt and row.get("path") == path for row in analyst_hits):
                analyst_hits.append({**hit, "kind": "analyst_dividend_policy_prose_not_issuer_policy"})

    visit(document, "")
    return {
        "no_dividend": no_div_hits[:5],
        "continue_policy": continue_hits[:5],
        "references": reference_hits[:5],
        "analyst_policy_references": analyst_hits[:5],
        "initiation": initiation_hits[:5],
        "suspension": suspension_hits[:5],
    }


def _price_and_currency(document, inputs):
    """Scenario initial price in the valuation currency, with its currency.

    The price series must match the valuation/reporting currency of the scenario:
    a valuation-currency price is preferred; a listing price in another currency
    is only usable through the explicit FX conversion in ``_forecast_yield``.
    Returns ``(price, price_currency, valuation_currency)``.
    """
    market = document.get("market") if isinstance(document.get("market"), dict) else {}
    valuation = document.get("valuation") if isinstance(document.get("valuation"), dict) else {}
    profile = document.get("profile") if isinstance(document.get("profile"), dict) else {}
    valuation_currency = valuation.get("valuation_currency") or profile.get("valuation_currency") or (str(valuation.get("unit") or "").split("_")[0] or None)
    candidates = []
    for raw_price, raw_currency in (
        (valuation.get("price"), valuation.get("price_currency") or valuation_currency),
        (market.get("price"), market.get("price_currency")),
        (profile.get("price"), profile.get("price_currency")),
    ):
        value = _num(raw_price)
        if value is not None and value > 0:
            candidates.append((value, raw_currency))
    if not candidates:
        return None, None, valuation_currency
    if valuation_currency:
        for value, currency in candidates:
            if currency and str(currency).upper() == str(valuation_currency).upper():
                return value, currency, valuation_currency
    value, currency = candidates[0]
    return value, currency, valuation_currency


def _forecast_yield(document, dps_value, dps_currency, price, price_currency, valuation_currency=None):
    """Convert an annual ordinary DPS to a simple cash yield on the initial price.

    ``dps_value`` must already be on the current (post-split) share basis.
    Returns ``(yield_or_None, dps_per_listing_share, dps_currency, fx_note)``.
    Currency conversion is applied only for an unambiguous multiply-rate
    ``fx_translation`` block; ADS/ordinary-share conversion only when the
    document states an ordinary-shares-per-listing-unit ratio.  A price whose
    currency mismatches the valuation currency (with no conversion) is a
    mismatched price series and yields no yield.
    """
    if dps_value is None or price is None or price <= 0:
        return None, dps_value, dps_currency, "yield_unavailable_missing_price_or_dps"
    if valuation_currency and price_currency and str(price_currency).upper() != str(valuation_currency).upper():
        # The scenario initial price is denominated in the valuation currency;
        # a listing price in another currency cannot be substituted silently.
        # Conversion is permitted only via the explicit multiply-rate FX block
        # below (dps_currency -> price_currency), so fall through only when the
        # DPS currency equals the price currency and an FX block exists.
        fx_probe = document.get("fx_translation") if isinstance(document.get("fx_translation"), dict) else {}
        if not (_num(fx_probe.get("rate")) and fx_probe.get("operation") == "multiply"):
            return None, dps_value, dps_currency, "yield_unavailable_price_currency_mismatch_with_valuation_currency"
    reporting = dps_currency
    multiplier = 1.0
    fx_note = "same_currency"
    if reporting and price_currency and reporting != price_currency:
        fx = document.get("fx_translation") if isinstance(document.get("fx_translation"), dict) else {}
        rate = _num(fx.get("rate"))
        label = str(fx.get("label") or "").lower()
        if rate and rate > 0 and fx.get("operation") == "multiply" and f"{str(price_currency).lower()} per {str(reporting).lower()}" in label:
            multiplier = rate
            fx_note = f"converted_{reporting}_to_{price_currency}_at_document_fx_translation_rate_{rate}"
        else:
            return None, dps_value, dps_currency, "yield_unavailable_no_unambiguous_currency_conversion"
    ads = document.get("ads_ratio_estimate") if isinstance(document.get("ads_ratio_estimate"), dict) else {}
    ratio = _num(ads.get("ratio"))
    if ratio is not None and ratio > 0:
        multiplier *= ratio
        fx_note += f";_ordinary_shares_per_listing_unit_{ratio}"
    elif reporting != price_currency:
        return None, dps_value, dps_currency, "yield_unavailable_missing_ads_ratio"
    dps_listing = dps_value * multiplier
    yield_value = dps_listing / price
    if yield_value < 0 or yield_value > 1.0:
        return None, dps_listing, price_currency or reporting, "yield_unavailable_implausible_dps_to_price_ratio"
    return yield_value, dps_listing, price_currency or reporting, fx_note


def extract_distribution_evidence(document, *, cache_root=".cache/invest/analyze") -> dict:
    """Extract distribution (dividend/buyback/share) evidence and classify it.

    Deterministic and offline.  See the module docstring for the exact
    classification rules and safeguards.
    """
    document = _unwrap(document if isinstance(document, dict) else {})
    inputs = _company_inputs(document)
    source_urls = inputs.get("source_urls") if isinstance(inputs.get("source_urls"), dict) else {}
    companyfacts_url = source_urls.get("companyfacts")
    cik = _document_cik(document, inputs)
    cutoff = _document_cutoff(document, inputs)
    splits = _split_events(document, inputs)

    meta_path, body_path, body = _find_companyfacts(cache_root, companyfacts_url, cik)
    cf = (
        _cf_records(body, body_path, companyfacts_url, cutoff=cutoff)
        if body is not None
        else {
            "ordinary_totals": [],
            "dps_declared": [],
            "dps_cash_paid": [],
            "special_totals": [],
            "excluded_dividend_records": [],
            "buybacks": [],
            "issuance": [],
            "sbc": [],
            "shares_basic": [],
            "shares_diluted": [],
            "shares_outstanding": [],
            "completeness_annual_periods": [],
            "completeness_records": [],
            "excluded_after_cutoff": [],
        }
    )
    hist = _history_records(inputs)
    dividend_events = _dividend_event_records(document, cutoff, splits)
    dividend_event_summary = {key: value for key, value in dividend_events.items() if key not in {"interim_records", "annual_records"}}
    dividend_event_summary.update({"interim_records_used": 0, "annual_records_used": 0, "duplicates_excluded": 0, "conflicts": []})
    if dividend_events.get("present") and not dividend_events.get("rows_observed"):
        dividend_event_summary["limitations"].append("provider absence in the requested dividend window is not treated as verified non-payer evidence")
    if cutoff is not None:
        # History/facts filed after the cutoff are likewise never used.
        for bucket in ("ordinary_totals", "buybacks", "sbc", "shares_basic", "shares_diluted", "shares_outstanding"):
            hist[bucket] = [
                r
                for r in hist.get(bucket, [])
                if not (
                    (_parse_date(r.get("filed")) is not None and _parse_date(r.get("filed")) > cutoff) or (_parse_date(r.get("period_end")) is not None and _parse_date(r.get("period_end")) > cutoff)
                )
            ]
        hist["fact_records"] = [
            r
            for r in hist.get("fact_records", [])
            if not ((_parse_date(r.get("filed")) is not None and _parse_date(r.get("filed")) > cutoff) or (_parse_date(r.get("period_end")) is not None and _parse_date(r.get("period_end")) > cutoff))
        ]

    # --- Merge annual ordinary totals per period (companyfacts > history > facts).
    def _period_key(rec):
        return str(rec.get("period_end") or "")

    totals_by_period: dict[str, dict] = {}
    for rec in cf["ordinary_totals"]:
        key = _period_key(rec)
        if not key:
            continue
        current = totals_by_period.get(key)
        rank = rec.get("tag_priority")
        rank = rank if isinstance(rank, (int, float)) else 99
        if current is None or rank < current["_rank"]:
            entry = dict(rec)
            entry["_rank"] = rank
            totals_by_period[key] = entry
    for rec in hist["ordinary_totals"]:
        if not rec.get("annual_period"):
            continue
        key = _period_key(rec)
        if key and key not in totals_by_period:
            totals_by_period[key] = dict(rec)
    for rec in hist.get("fact_records", []):
        if rec["bucket"] != "ordinary_totals" or not rec.get("annual_period"):
            continue
        key = _period_key(rec)
        if key and key not in totals_by_period:
            entry = {k: v for k, v in rec.items() if k != "bucket"}
            totals_by_period[key] = entry
    annual_totals = [totals_by_period[k] for k in sorted(totals_by_period)]

    # --- Remove specials embedded in broad dividend totals where evidenced.
    # A broad total (PaymentsOfDividends) may include a special dividend paid in
    # the same period.  When a special-total record exists for that period, the
    # ordinary amount is broad - special (largest evidenced special for the
    # period, avoiding double-counting duplicate tags).  Ordinary-specific tags
    # already exclude specials and are never adjusted.
    special_by_period: dict[str, dict] = {}
    for rec in cf["special_totals"]:
        key = _period_key(rec)
        value = _num(rec.get("value"))
        if not key or value is None:
            continue
        if key not in special_by_period or value > (_num(special_by_period[key].get("value")) or 0):
            special_by_period[key] = rec
    special_adjustments: list[dict] = []
    for total in annual_totals:
        total["ordinary_adjusted_value"] = _num(total.get("value"))
        scope = str(total.get("dividend_total_scope") or "")
        if scope.startswith("broad_total"):
            key = _period_key(total)
            special = special_by_period.get(key)
            if special is not None:
                raw = _num(total.get("value"))
                special_value = _num(special.get("value")) or 0.0
                if raw is not None:
                    adjusted = raw - special_value
                    total["special_removed_from_broad_total"] = {
                        "value": special_value,
                        "period_end": key,
                        "tag": special.get("tag"),
                        "source_locator": special.get("source_locator"),
                    }
                    if adjusted < 0:
                        total["ordinary_adjusted_value"] = None
                        total["ordinary_value_ambiguous"] = True
                    else:
                        total["ordinary_adjusted_value"] = adjusted
                    special_adjustments.append(
                        {"period_end": key, "broad_total": raw, "special_removed": special_value, "ordinary_adjusted": total["ordinary_adjusted_value"], "tag": total.get("tag")}
                    )

    def _ordinary_value(rec):
        if isinstance(rec, dict) and "ordinary_adjusted_value" in rec:
            return _num(rec.get("ordinary_adjusted_value"))
        return _num(rec.get("value")) if isinstance(rec, dict) else None

    # --- Annual DPS reported (declared preferred over cash-paid), per period.
    dps_by_period: dict[str, dict] = {}
    for rec in cf["dps_cash_paid"]:
        if "annual" in rec["concept"] and _period_key(rec):
            dps_by_period[_period_key(rec)] = rec
    for rec in cf["dps_declared"]:
        if "annual" in rec["concept"] and _period_key(rec):
            dps_by_period[_period_key(rec)] = rec  # declared overrides cash-paid
    annual_dps = [dps_by_period[k] for k in sorted(dps_by_period)]
    for _rec in annual_dps:
        _annotate_split_adjustment(_rec, splits)
    for _rec in cf["dps_declared"] + cf["dps_cash_paid"]:
        _annotate_split_adjustment(_rec, splits)

    # --- Derived annual DPS (total / diluted shares), clearly labelled.
    derived_dps = []
    shares_by_period = {}
    for rec in cf["shares_diluted"]:
        if _period_key(rec):
            shares_by_period[_period_key(rec)] = rec
    for rec in hist["shares_diluted"]:
        key = _period_key(rec)
        if key and key not in shares_by_period and rec.get("annual_period"):
            shares_by_period[key] = rec
    for total in annual_totals:
        key = _period_key(total)
        shares = shares_by_period.get(key)
        total_value = _ordinary_value(total)
        shares_value = _num(shares.get("value")) if shares else None
        if total_value is None or not shares_value:
            continue
        # Scales cancel only within a consistent source family: companyfacts
        # raw USD / raw shares, or history USD_m / shares_m.  The chosen total
        # record and the shares record must come from the same family.
        same_family = total.get("source_type") == (shares.get("source_type") if shares else None)
        if not same_family:
            continue
        derived_dps.append(
            {
                "concept": "derived_annual_ordinary_dps",
                "value_kind": "derived_total_dividends_divided_by_diluted_shares",
                "value": total_value / shares_value,
                "raw_value": total_value / shares_value,
                "unit": f"{total.get('currency')}/shares" if total.get("currency") else None,
                "currency": total.get("currency"),
                "period_end": key,
                "period_start": total.get("period_start"),
                "form": total.get("form"),
                "filed": total.get("filed"),
                "accession": total.get("accession"),
                "tag": None,
                "taxonomy": None,
                "source_type": "derived_from_annual_total_and_shares",
                "source_locator": f"derived:{total.get('source_locator')}/{shares.get('source_locator')}",
                "source_url": total.get("source_url"),
                "inputs": {"annual_total": total_value, "diluted_shares": shares_value},
            }
        )

    for _rec in derived_dps:
        _annotate_split_adjustment(_rec, splits)

    # Equibles annual dividend events are a fallback per-share basis only when no
    # canonical reported or derived annual DPS exists; filing-derived values win.
    dividend_annual_used = 0
    if dividend_events.get("annual_records") and not annual_dps and not derived_dps and not cf["dps_declared"] and not cf["dps_cash_paid"]:
        for rec in dividend_events["annual_records"]:
            key = _period_key(rec)
            if key and key not in dps_by_period:
                dps_by_period[key] = rec
                dividend_annual_used += 1
        annual_dps = [dps_by_period[k] for k in sorted(dps_by_period)]

    # --- Buybacks / issuance / SBC / share counts (evidence only).
    buyback_records = list(cf["buybacks"])
    for rec in hist["buybacks"]:
        if rec.get("annual_period") and all(str(r.get("period_end")) != str(rec.get("period_end")) for r in buyback_records):
            buyback_records.append(rec)
    buyback_records.sort(key=lambda r: str(r.get("period_end") or ""))
    valuation = document.get("valuation") if isinstance(document.get("valuation"), dict) else {}
    forecast_rows = []
    for candidate in ((valuation.get("forecast") or {}).get("rows"), (valuation.get("base_forecast") or {}).get("rows")):
        if isinstance(candidate, list) and candidate:
            forecast_rows = candidate
            break
    dilution_values = [_num(r.get("share_dilution_pct")) for r in forecast_rows if isinstance(r, dict)]
    dilution_values = [v for v in dilution_values if v is not None]
    represented_in_dcf = bool(dilution_values)
    mean_dilution = (sum(dilution_values) / len(dilution_values)) if dilution_values else None
    if represented_in_dcf and mean_dilution is not None and mean_dilution < 0:
        direction_note = "DCF forecast share_dilution_pct is negative (buyback path active)"
    elif represented_in_dcf:
        direction_note = "DCF forecast has a share-count path (share_dilution_pct present)"
    else:
        direction_note = "no share_dilution_pct in the DCF forecast rows"
    buyback_note = (
        "Buybacks are evidence only and are never added as a dividend yield (the DCF share-count "
        f"factor already reflects forecast buybacks/dilution). Represented in DCF share forecast: "
        f"{represented_in_dcf} ({direction_note}); mean forecast share_dilution_pct={mean_dilution}. "
        "Historical buyback cash is not fabricated into a yield when the DCF has no share forecast."
    )

    # --- Text policy evidence.  Only issuer-source hits qualify as policy /
    # disclosure / initiation / suspension evidence (see _text_hits); analyst
    # prose is recorded but never qualifies.
    text = _text_hits(document)
    has_continue = bool(text["continue_policy"])
    has_no_div = bool(text["no_dividend"])
    has_initiation = bool(text.get("initiation"))
    has_suspension = bool(text.get("suspension"))
    has_refs = bool(text["continue_policy"] or text["no_dividend"] or text["references"])

    # --- Interim DPS evidence (declared preferred; single-period rows preferred
    # over year-to-date cumulative rows for the same period end).
    filing_interim = [r for r in cf["dps_declared"] if "interim" in r["concept"]] + [r for r in cf["dps_cash_paid"] if "interim" in r["concept"]]
    accepted_provider_interim = []
    for rec in dividend_events.get("interim_records") or []:
        duplicate = _dividend_event_duplicate(rec, filing_interim)
        if duplicate == "duplicate":
            dividend_event_summary["duplicates_excluded"] += 1
            continue
        if duplicate == "conflict":
            dividend_event_summary["conflicts"].append(
                {
                    "provider_period_end": rec.get("period_end"),
                    "provider_value": rec.get("value"),
                    "currency": rec.get("currency"),
                    "provider": rec.get("provider") or "provider",
                    "resolution": "filing_derived_interim_dps_retained; provider event excluded",
                }
            )
            continue
        accepted_provider_interim.append(rec)
    dividend_event_summary["interim_records_used"] = len(accepted_provider_interim)
    dividend_event_summary["annual_records_used"] = dividend_annual_used
    interim_by_period: dict[str, dict] = {}
    _interim_candidates = filing_interim + accepted_provider_interim
    for rec in _interim_candidates:
        key = _period_key(rec)
        if not key:
            continue
        current = interim_by_period.get(key)
        if current is None:
            interim_by_period[key] = rec
            continue

        # Prefer declared over cash-paid, then the shorter (single-period) row.
        def _rank(row):
            declared = 0 if "declared" in str(row.get("concept") or "") else 1
            days = _duration_days({"start": row.get("period_start"), "end": row.get("period_end")})
            return (declared, days if days is not None else 9999)

        if _rank(rec) < _rank(current):
            interim_by_period[key] = rec
    interim_dps_records = [interim_by_period[k] for k in sorted(interim_by_period)]
    positive_interim_periods = [str(r.get("period_end")) for r in interim_dps_records if (_dps_effective_value(r) or 0) > 0]
    latest_interim_period = positive_interim_periods[-1] if positive_interim_periods else (str(interim_dps_records[-1].get("period_end")) if interim_dps_records else None)
    # Annualised interim run-rate: only from a single-period row (quarterly x4 /
    # semi-annual x2 by duration); YTD cumulative rows are never annualised.
    annualized_interim_record = None
    annualized_interim_dps = None
    if interim_dps_records:
        latest_interim_rec = interim_dps_records[-1]
        days = _duration_days({"start": latest_interim_rec.get("period_start"), "end": latest_interim_rec.get("period_end")})
        latest_value = _dps_effective_value(latest_interim_rec)
        if latest_value is not None and latest_value > 0 and days is not None:
            if days <= 135:
                annualized_interim_dps = latest_value * 4.0
            elif days <= 210:
                annualized_interim_dps = latest_value * 2.0
            if annualized_interim_dps is not None:
                annualized_interim_record = {
                    **latest_interim_rec,
                    "concept": "annualized_interim_ordinary_dps_run_rate",
                    "value_kind": "derived_annualized_from_latest_interim_declaration",
                    "value": annualized_interim_dps,
                    "split_adjusted_value": annualized_interim_dps,
                    "annualization": {"interim_value": latest_value, "interim_duration_days": days, "multiplier": 4.0 if days <= 135 else 2.0},
                }
    # Interim continuity: >=4 positive interim period ends within the trailing
    # window, spanning >=270 days, latest within the recency bound of the cutoff
    # (or of the latest annual period when no cutoff is recorded).
    interim_reference = cutoff or _parse_date(latest_interim_period)
    trailing_positive_interim = []
    for period_text in positive_interim_periods:
        period_date = _parse_date(period_text)
        if period_date is not None and interim_reference is not None and 0 <= (interim_reference - period_date).days <= _INTERIM_CONTINUITY_WINDOW_DAYS:
            trailing_positive_interim.append(period_text)
    interim_span_days = None
    if len(trailing_positive_interim) >= 2:
        _first = _parse_date(trailing_positive_interim[0])
        _last = _parse_date(trailing_positive_interim[-1])
        if _first and _last:
            interim_span_days = (_last - _first).days
    latest_interim_age_days = None
    if interim_reference is not None and latest_interim_period:
        _ld = _parse_date(latest_interim_period)
        if _ld:
            latest_interim_age_days = (interim_reference - _ld).days
    interim_continuity = bool(
        len(trailing_positive_interim) >= 4
        and interim_span_days is not None
        and interim_span_days >= 270
        and latest_interim_age_days is not None
        and 0 <= latest_interim_age_days <= _INTERIM_LATEST_MAX_AGE_DAYS
    )

    # --- Annual dividend timeline classification.
    positive_periods = [r for r in annual_totals if (_ordinary_value(r) or 0) > 0]
    positive_dps_periods = [r for r in annual_dps if (_dps_effective_value(r) or 0) > 0]
    zero_periods = [r for r in annual_totals if _ordinary_value(r) == 0]
    all_annual_periods = sorted(set([str(r.get("period_end")) for r in annual_totals if r.get("period_end")] + [str(r.get("period_end")) for r in annual_dps if r.get("period_end")]))
    latest_annual_period = all_annual_periods[-1] if all_annual_periods else None
    latest_positive_periods = sorted(set([str(r.get("period_end")) for r in positive_periods] + [str(r.get("period_end")) for r in positive_dps_periods]))
    latest_is_positive = latest_annual_period is not None and latest_annual_period in latest_positive_periods
    has_positive = bool(latest_positive_periods) or bool(positive_interim_periods)
    # Multi-year sufficiency: >=3 positive annual periods among the most
    # recent five annual periods, latest annual period positive, span >= 2
    # years.  (Ancient/stray positives outside the recent window do not count.)
    multiyear = False
    recent_periods = all_annual_periods[-5:]
    recent_positives = [p for p in recent_periods if p in latest_positive_periods]
    if len(recent_positives) >= 3 and latest_is_positive:
        first_pos = _parse_date(recent_positives[0])
        last_pos = _parse_date(recent_positives[-1])
        if first_pos and last_pos and (last_pos - first_pos).days >= 730:
            multiyear = True
    # Latest DPS basis (reported annual first, then derived for the latest total period).
    latest_dps_record = None
    if annual_dps:
        latest_dps_record = annual_dps[-1]
    derived_by_period = {str(r.get("period_end")): r for r in derived_dps}
    if latest_dps_record is None and latest_positive_periods:
        latest_dps_record = derived_by_period.get(latest_positive_periods[-1])
    elif latest_dps_record is not None and positive_periods:
        latest_total_period = str(positive_periods[-1].get("period_end"))
        # Prefer a derived DPS for the latest total period when the latest
        # reported annual DPS belongs to an earlier annual period (fresher basis).
        if str(latest_dps_record.get("period_end")) != latest_total_period:
            derived = derived_by_period.get(latest_total_period)
            dps_date = _parse_date(latest_dps_record.get("period_end"))
            total_date = _parse_date(latest_total_period)
            if derived is not None and dps_date and total_date and total_date > dps_date:
                latest_dps_record = derived

    # --- Currency of the annual evidence relative to the as-of cutoff.
    latest_annual_date = _parse_date(latest_annual_period)
    latest_annual_age_days = (cutoff - latest_annual_date).days if (cutoff and latest_annual_date) else None
    annual_is_current = bool(latest_annual_date is not None and (cutoff is None or 0 <= latest_annual_age_days <= _CURRENT_ANNUAL_WINDOW_DAYS))
    annual_is_stale = bool(latest_annual_date is not None and latest_annual_age_days is not None and latest_annual_age_days > _CURRENT_ANNUAL_WINDOW_DAYS)
    # Forecast DPS basis: the latest annual DPS when the annual cycle is current;
    # the annualised interim run-rate only when annual evidence is stale/absent
    # and a later interim declaration exists (interim declarations are otherwise
    # classification/continuity evidence, not a substitute for the annual total).
    forecast_dps_record = latest_dps_record
    forecast_dps_from_interim = False
    if annualized_interim_record is not None:
        interim_end = _parse_date(annualized_interim_record.get("period_end"))
        dps_end = _parse_date(latest_dps_record.get("period_end")) if latest_dps_record else None
        if (annual_is_stale or latest_dps_record is None) and interim_end is not None and (dps_end is None or interim_end > dps_end):
            forecast_dps_record = annualized_interim_record
            forecast_dps_from_interim = True
    interim_latest_is_positive = bool(latest_interim_period and latest_interim_period in positive_interim_periods)

    def _latest_filed(records):
        filed_dates = [_parse_date(r.get("filed")) for r in records if isinstance(r, dict) and _parse_date(r.get("filed")) is not None]
        return max(filed_dates).isoformat() if filed_dates else None

    completeness_records = cf.get("completeness_records") or []
    latest_completeness_period = cf["completeness_annual_periods"][-1] if cf.get("completeness_annual_periods") else None
    latest_completeness_filed = _latest_filed(completeness_records)
    current_evidence = {
        "cutoff": cutoff.isoformat() if cutoff else None,
        "latest_annual_period_end": latest_annual_period,
        "latest_annual_filed": _latest_filed(annual_totals + annual_dps),
        "latest_annual_age_days": latest_annual_age_days,
        "annual_is_current": annual_is_current,
        "annual_is_stale": annual_is_stale,
        "latest_interim_period_end": latest_interim_period,
        "latest_interim_filed": _latest_filed(interim_dps_records),
        "positive_interim_periods": positive_interim_periods,
        "trailing_positive_interim_periods": trailing_positive_interim,
        "interim_continuity": interim_continuity,
        "interim_span_days": interim_span_days,
        "latest_completeness_period_end": latest_completeness_period,
        "latest_completeness_filed": latest_completeness_filed,
        "latest_any_filing_date": max([d for d in (_latest_filed(annual_totals + annual_dps + interim_dps_records), latest_completeness_filed) if d], default=None),
        "facts_excluded_after_cutoff_count": len(cf.get("excluded_after_cutoff") or []),
        "split_events": splits,
    }

    price, price_currency, valuation_currency = _price_and_currency(document, inputs)
    forecast = None
    state = None
    basis = None
    reason = None
    if cf["special_totals"] and not has_positive and not annual_totals and not annual_dps and not interim_dps_records:
        state = "payer_insufficient_forecast_evidence"
        basis = "special_dividends_only_not_extrapolated"
        reason = "Only special-dividend evidence was found; special dividends are never extrapolated into an ordinary forecast."
    elif has_positive:
        # Forecast basis requires current positive evidence and no issuer
        # suspension contradiction.  A stale latest annual period blocks the
        # annual routes unless interim continuity re-establishes currency.
        latest_evidence_positive = bool(latest_is_positive or interim_latest_is_positive)
        annual_route_current = bool(latest_is_positive and not annual_is_stale)
        forecast_basis_ok = bool(
            not has_suspension
            and forecast_dps_record is not None
            and (has_continue or multiyear or interim_continuity)
            and (annual_route_current or interim_continuity or has_continue)
            and latest_evidence_positive
        )
        if forecast_basis_ok:
            dps_value = _dps_effective_value(forecast_dps_record)
            annual_yield, dps_listing, dps_ccy, fx_note = _forecast_yield(document, dps_value, forecast_dps_record.get("currency"), price, price_currency, valuation_currency)
            if splits and forecast_dps_record.get("split_factor_cumulative") not in (None, 1.0):
                fx_note += f";_split_adjusted_by_cumulative_factor_{forecast_dps_record.get('split_factor_cumulative')}"
            if forecast_dps_from_interim:
                basis = "interim_dividend_continuity_conditional_hold_current_dps"
            elif (has_continue and not multiyear and not interim_continuity) or (has_continue and multiyear):
                basis = "explicit_management_dividend_continue_policy_conditional_hold_current_dps"
            elif interim_continuity and not multiyear:
                basis = "interim_dividend_continuity_conditional_hold_current_dps"
            else:
                basis = "multi_year_ordinary_dividend_history_conditional_hold_current_dps"
            special_labeling_uncertain = forecast_dps_record.get("provider_special_dividend_labeling") == "not_provided"
            forecast = {
                "annual_ordinary_dps": dps_listing,
                "annual_ordinary_dps_currency": dps_ccy,
                "annual_ordinary_dps_reported_value": _num(forecast_dps_record.get("value")),
                "annual_ordinary_dps_split_adjusted_value": dps_value,
                "annual_ordinary_dps_source": forecast_dps_record,
                "annual_yield_on_initial_price": annual_yield,
                "yield_basis": "annual_ordinary_dps_divided_by_initial_market_price_simple_cash_yield",
                "yield_basis_note": fx_note,
                "timing_convention": (
                    "simple_additivity_cash_yield_on_initial_price (existing model): cumulative distribution return = annual_yield * years, added to the price return; not compounded"
                ),
                "conditional": True,
                "explicit": False,
                "continuity_proof": False,
                "forecast_kind": "conditional_scenario_hold_current_dps_not_continuity_proof",
                "growth_assumption": None,
                "growth_note": "No dividend growth is extrapolated; the current annual ordinary DPS is held flat conditionally. Three positive years (or interim continuity) define an explicitly conditional scenario only — they do not prove dividend continuity.",  # noqa: E501
                "special_dividends_excluded": not special_labeling_uncertain,
                "special_dividend_labeling": (
                    "provider does not label special dividends; the held-flat DPS may include a special distribution and is not assumed to recur"
                    if special_labeling_uncertain
                    else "specials excluded where evidenced"
                ),
                "special_dividend_records": cf["special_totals"][:10],
                "special_adjustments_to_broad_totals": special_adjustments,
                "buybacks_included_in_yield": False,
                "interim_continuity": interim_continuity,
                "forecast_dps_from_interim_annualized": forecast_dps_from_interim,
                "classification_basis": basis,
            }
            state = "payer_with_forecast_evidence"
            reason = "Positive ordinary dividend history with a defensible conditional hold-current-DPS basis (explicitly conditional scenario; not proof of continuity)."
        elif has_suspension and latest_evidence_positive:
            state = "payer_insufficient_forecast_evidence"
            basis = "issuer_dividend_suspension_contradiction"
            reason = "Issuer evidence indicates a dividend suspension; a hold-current forecast is not defensible."
        elif not latest_evidence_positive:
            state = "payer_insufficient_forecast_evidence"
            basis = "latest_annual_ordinary_dividend_not_positive"
            reason = "The latest complete annual (and interim) period is not a positive ordinary dividend period; a hold-current forecast is not defensible."
        elif annual_is_stale and not interim_continuity:
            state = "payer_insufficient_forecast_evidence"
            basis = "stale_annual_dividend_evidence"
            reason = "The latest annual ordinary-dividend evidence is stale relative to the as-of cutoff and interim continuity does not re-establish currency; distributions remain insufficient for a forecast."  # noqa: E501
        elif forecast_dps_record is None:
            state = "payer_insufficient_forecast_evidence"
            basis = "positive_dividends_but_no_per_share_basis"
            reason = "Positive ordinary dividends exist but no annual/interim DPS (reported, derived, or annualisable) is available for a per-share forecast."
        else:
            state = "payer_insufficient_forecast_evidence"
            basis = "insufficient_positive_annual_history_and_no_explicit_policy"
            reason = "Fewer than three positive annual ordinary-dividend periods, no interim continuity, and no explicit issuer dividend-continue policy evidence."
    if state is None:
        # No positive ordinary evidence: test verified non-payer routes.  Every
        # route requires current evidence relative to the as-of cutoff and no
        # initiation/suspension contradiction; stale or missing data stays
        # missing/insufficient and is never a verified zero.
        contradiction = bool(has_initiation or has_suspension or positive_interim_periods)
        if has_no_div and not contradiction and not has_positive:
            state = "verified_non_payer"
            basis = "explicit_no_dividend_disclosure"
            reason = "Explicit issuer-specific no-dividend disclosure and no positive ordinary dividend evidence."
        elif (
            len(zero_periods) >= 3
            and all_annual_periods
            and zero_periods
            and str(zero_periods[-1].get("period_end")) == (latest_annual_period or "")
            and not has_refs
            and not contradiction
            and cutoff is not None
            and not annual_is_stale
            and not positive_interim_periods
        ):
            state = "verified_non_payer"
            basis = "verified_zero_ordinary_dividends_complete_recent_annual_periods"
            reason = "Verified zero ordinary dividends across at least three complete recent annual periods (and no positive interim declarations) with no dividend references, current relative to the as-of cutoff."  # noqa: E501
        elif (
            body is not None
            and cutoff is not None
            and not cf["ordinary_totals"]
            and not cf["dps_declared"]
            and not cf["dps_cash_paid"]
            and not cf["special_totals"]
            and not interim_dps_records
            and len(cf["completeness_annual_periods"]) >= 3
            and not has_refs
            and not has_positive
            and not contradiction
        ):
            latest_cf_period = _parse_date(cf["completeness_annual_periods"][-1])
            latest_cf_filed = _parse_date(latest_completeness_filed)
            current_complete = bool(
                latest_cf_period is not None
                and 0 <= (cutoff - latest_cf_period).days <= _CURRENT_ANNUAL_WINDOW_DAYS
                and (latest_cf_filed is None or 0 <= (cutoff - latest_cf_filed).days <= _CURRENT_ANNUAL_WINDOW_DAYS)
            )
            history_annual = sorted(set(hist["annual_periods"]))
            complete = current_complete
            if history_annual and latest_cf_period:
                latest_hist = _parse_date(history_annual[-1])
                if latest_hist and (latest_hist - latest_cf_period).days > 450:
                    complete = False
            if complete:
                state = "verified_non_payer"
                basis = "complete_companyfacts_no_ordinary_dividend_tag_no_dividend_references"
                reason = (
                    "CIK-matched companyfacts dataset is complete and current for at least three annual "
                    "cash-flow periods (latest period/filing within the current annual cycle of the "
                    "as-of cutoff) and contains no ordinary-dividend tag, and the document contains no "
                    "dividend payment/policy reference."
                )
        if state is None:
            if has_initiation and not has_positive:
                state = "payer_insufficient_forecast_evidence"
                basis = "issuer_dividend_initiation_without_positive_evidence"
                reason = "Issuer evidence indicates a dividend initiation but no positive ordinary dividend amount is yet evidenced; verified non-payer is contradicted."
            elif has_suspension and not has_positive:
                state = "payer_insufficient_forecast_evidence"
                basis = "issuer_dividend_suspension_without_positive_evidence"
                reason = "Issuer evidence indicates a dividend suspension; verified non-payer on zero/absent data is contradicted."
            else:
                state = "missing_evidence"
                if zero_periods:
                    basis = "incomplete_zero_dividend_evidence_not_verified_non_payer"
                    reason = "Some zero dividend periods exist but verified non-payer currency is not established (fewer than three current complete recent annual zero periods, stale evidence, positive interim declarations, or dividend references remain); missing/incomplete/stale data alone is not a verified zero."  # noqa: E501
                elif annual_is_stale or positive_interim_periods:
                    basis = "stale_or_contradicted_distribution_evidence_not_verified_non_payer"
                    reason = "Distribution evidence is stale relative to the as-of cutoff or contradicted by interim declarations; verified non-payer is not established."
                else:
                    basis = "missing_distribution_evidence"
                    reason = "No usable current ordinary-dividend evidence (history/companyfacts) was found; distributions remain unavailable (price-only)."

    evidence = {
        "state": state,
        "classification": state,
        "classification_basis": basis,
        "classification_reason": reason,
        "is_payer_evidence": state in ("payer_with_forecast_evidence", "payer_insufficient_forecast_evidence"),
        "is_verified_non_payer": state == "verified_non_payer",
        "forecast": forecast,
        "current_evidence": current_evidence,
        "dividends": {
            "annual_ordinary_totals": [{k: v for k, v in r.items() if not k.startswith("_")} for r in annual_totals],
            "annual_ordinary_dps_reported": annual_dps,
            "derived_annual_dps": derived_dps,
            "interim_dps_declared": [r for r in cf["dps_declared"] if "interim" in r["concept"]],
            "interim_dps_cash_paid": [r for r in cf["dps_cash_paid"] if "interim" in r["concept"]],
            "interim_ordinary_dps": interim_dps_records,
            "annualized_interim_dps": annualized_interim_record,
            "interim_continuity": {
                "qualifies": interim_continuity,
                "positive_periods": positive_interim_periods,
                "trailing_positive_periods": trailing_positive_interim,
                "span_days": interim_span_days,
                "latest_period": latest_interim_period,
                "latest_age_days": latest_interim_age_days,
            },
            "special_adjustments_to_broad_totals": special_adjustments,
            "special_dividend_records": cf["special_totals"],
            "excluded_dividend_records": cf["excluded_dividend_records"][:20],
            "latest_annual_ordinary_total": positive_periods[-1] if positive_periods else (annual_totals[-1] if annual_totals else None),
            "latest_annual_ordinary_dps": latest_dps_record,
            "latest_forecast_dps_record": forecast_dps_record,
            "positive_annual_periods": latest_positive_periods,
            "positive_interim_periods": positive_interim_periods,
            "explicit_zero_annual_periods": [str(r.get("period_end")) for r in zero_periods],
            "latest_annual_period": latest_annual_period,
            "initiation_evidence": text.get("initiation") or [],
            "suspension_evidence": text.get("suspension") or [],
        },
        "buybacks_and_shares": {
            "buyback_records": buyback_records,
            "issuance_records": cf["issuance"],
            "sbc_records": cf["sbc"] + [r for r in hist["sbc"] if r.get("annual_period")],
            "share_count_records": {
                "basic": cf["shares_basic"] + [r for r in hist["shares_basic"] if r.get("annual_period")],
                "diluted": cf["shares_diluted"] + [r for r in hist["shares_diluted"] if r.get("annual_period")],
                "outstanding": cf["shares_outstanding"] + hist["shares_outstanding"],
            },
            "latest_buybacks": buyback_records[-1] if buyback_records else None,
            "represented_in_dcf_share_forecast": represented_in_dcf,
            "dcf_mean_share_dilution_pct": mean_dilution,
            "note": buyback_note,
        },
        "policy_text": text,
        "sources": {
            "companyfacts_url": companyfacts_url,
            "companyfacts_metadata_file": str(meta_path) if meta_path else None,
            "companyfacts_cache_file": str(body_path) if body_path else None,
            "companyfacts_cik": int(_num(body.get("cik"))) if body is not None and _num(body.get("cik")) is not None else None,
            "document_cik": cik,
            "dividend_event_evidence": dividend_event_summary,
            "history_source": "financial_package.company_inputs.history",
            "facts_source": "financial_package.company_inputs.facts",
            "completeness_annual_periods_in_companyfacts": cf["completeness_annual_periods"],
            "completeness_records_in_companyfacts": completeness_records,
            "history_annual_periods": sorted(set(hist["annual_periods"])),
            "asof_cutoff": cutoff.isoformat() if cutoff else None,
            "facts_excluded_after_cutoff": (cf.get("excluded_after_cutoff") or [])[:20],
            "split_events_applied": splits,
        },
        "summary": f"Distribution state={state} (basis={basis}); forecast={'yes' if forecast else 'none'}; {reason}",
    }
    return evidence


__all__ = [
    "STATES",
    "extract_distribution_evidence",
]
