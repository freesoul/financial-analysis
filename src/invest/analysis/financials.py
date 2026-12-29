# pylint: disable=too-many-lines,unsupported-assignment-operation,unsubscriptable-object
"""Financial statement acquisition, annual/interim reconciliation, FX/ADR translation and claim completeness."""

# ruff: noqa: E501
# pylint: disable=line-too-long

from __future__ import annotations

import html
import re
import urllib.parse
from datetime import UTC, date, datetime
from html.parser import HTMLParser

from ..coercion import parse_number_text
from ..config import env
from ..data.http import CachedHttpClient, OfflineViolation
from ..data.market_reference import MarketReference
from ..data.providers import FmpClient
from ..data.sec import SecCompanySnapshot, SecEdgarClient
from ..errors import ProviderError, ValidationError
from ..valuation.data import METRIC_TAGS, _raw_fact_records, _to_millions, classify_metric_completeness, extract_annual_history, extract_sec_company_inputs, infer_reporting_currency, select_corroborated_flow_metric
from .fiscal_calendar import dedupe_fiscal_calendars, extract_fiscal_calendars, history_calendar_metadata
from .inline_xbrl import INLINE_XBRL_ACCOUNTING_KEYS as _INLINE_XBRL_ACCOUNTING_KEYS
from .inline_xbrl import extract_inline_xbrl_facts, summarize_inline_xbrl_facts
from .support import values_close

SIMPLE_RATIOS = (1.0, 2.0, 3.0, 4.0, 5.0, 8.0, 10.0, 20.0)
EARNINGS_RELEASE_SOURCE = "8-K/6-K earnings release (preliminary)"
EARNINGS_RELEASE_MATERIALITY_THRESHOLD = 0.25


def _m(value) -> float | None:
    if value is None:
        return None
    try:
        return float(value) / 1_000_000.0
    except (TypeError, ValueError):
        return None


def _ratio(a, b):
    try:
        a = float(a)
        b = float(b)
    except (TypeError, ValueError):
        return None
    return a / b if b else None


def _safe_call(fn, *args, **kwargs) -> tuple[dict | None, dict | None]:
    try:
        payload = fn(*args, **kwargs)
        return payload, None
    except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
        return None, {"error": f"{type(exc).__name__}: {exc}"}


def _filing_text(raw) -> str:
    """Convert filing HTML/bytes into normalized plain text for deterministic table parsing."""
    text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text).replace("\xa0", " ")
    return re.sub(r"\s+", " ", text)


_ACCOUNTING_ROWS = (
    ("content_liability_change", r"(?:change|increase|decrease) in content (?:liabilities|accruals)"),
    ("content_cash_additions", r"(?:cash (?:paid|payments) for (?:additions to )?content assets|cash additions to content assets)"),
    ("content_cash_payments", r"(?:cash payments for content|payments for content assets)"),
    ("content_production", r"additions to content assets"),
    ("content_amortization", r"amortization of content assets"),
    ("content_liabilities_noncurrent", r"(?:noncurrent|non-current|long-term) content (?:liabilities|accruals)|content (?:liabilities|accruals)[, ]+(?:noncurrent|non-current|long-term)"),
    ("content_liabilities_current", r"current content (?:liabilities|accruals)|content (?:liabilities|accruals)[, ]+current"),
    ("content_liabilities", r"(?:total )?content (?:liabilities|accruals)"),
    ("software_additions", r"(?:additions to (?:capitalized software|software|intangibles|intangible assets)|capitalized software additions|capitalized software)"),
    ("software_amortization", r"amortization of (?:capitalized software|software|intangibles|intangible assets)"),
)

# Mirrors invest.analysis.accounting.CONTENT_*_FLAG; kept local so the extraction layer does not
# depend on the bridge module.
_CONTENT_OVERLAP_DA_FLAG = "content_amortization_included_in_da"
_CONTENT_OVERLAP_CAPEX_FLAG = "content_cash_investment_excluded_from_capex"
_DA_TOTAL_LABEL = re.compile(r"depreciation.*\b(?:and|&)\b.*amortization", re.IGNORECASE)
_DA_COMPONENT_QUALIFIER = re.compile(r"\b(?:property|equipment|content|intangible|right-of-use|right of use)\b", re.IGNORECASE)
_INCLUDES_CONTENT = re.compile(r"includ(?:ing|es|ed)\s+content|content\s+included", re.IGNORECASE)
_EXCLUDES_CONTENT = re.compile(r"exclud(?:ing|es|ed)\s+content|content\s+excluded", re.IGNORECASE)
_CAPEX_LABEL = re.compile(r"\b(?:capital expenditures?|purchases? of property|payments? for property|acquisition of property|additions to property)", re.IGNORECASE)


def _is_da_total_label(label: str) -> bool:
    """True only for a total D&A line, not a property/equipment/content-specific component."""
    text = label.strip()
    if not _DA_TOTAL_LABEL.search(text):
        return False
    if _INCLUDES_CONTENT.search(text):
        return True
    return not _DA_COMPONENT_QUALIFIER.search(text)


def _is_capex_label(label: str) -> bool:
    text = label.strip()
    if _INCLUDES_CONTENT.search(text):
        return False
    return bool(_CAPEX_LABEL.search(text))


class _AccountingTables(HTMLParser):
    """Keep table boundaries and cells; flattened filing text loses column associations."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables = []
        self.table = None
        self.row = None
        self.cell = None
        self.context = ""
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        del attrs
        if tag == "table":
            self.depth += 1
            if self.depth == 1:
                self.table = {"context": self.context[-600:], "rows": []}
        elif self.depth == 1 and tag == "tr":
            self.row = []
        elif self.depth == 1 and tag in {"td", "th"} and self.row is not None:
            self.cell = ""

    def handle_endtag(self, tag):
        if self.depth == 1 and tag in {"td", "th"} and self.cell is not None:
            self.row.append(re.sub(r"\s+", " ", self.cell).strip())
            self.cell = None
        elif self.depth == 1 and tag == "tr" and self.row is not None:
            self.table["rows"].append(self.row)
            self.row = None
        elif tag == "table" and self.depth:
            if self.depth == 1:
                self.tables.append(self.table)
                self.table = None
                self.context = ""
            self.depth -= 1

    def handle_data(self, data):
        if self.cell is not None:
            self.cell += data + " "
        elif not self.depth:
            self.context = (self.context + " " + data)[-600:]


def _extract_accounting_tables(raw, annual_end: str, currency: str, locator: str) -> dict:
    """Extract annual table observations without guessing units, columns or periods."""
    parser = _AccountingTables()
    parser.feed(raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw))
    observations = []
    for table_index, table in enumerate(parser.tables, 1):
        rows = table["rows"]
        table_labels = [row[0].strip() for row in rows if row and row[0].strip()]
        table_reports_da_total = any(_is_da_total_label(label) for label in table_labels)
        table_reports_capex = any(_is_capex_label(label) for label in table_labels)
        for row_index, row in enumerate(rows):
            if len(row) < 2:
                continue
            label = row[0].strip()
            metric = next((name for name, pattern in _ACCOUNTING_ROWS if re.fullmatch(pattern, label, re.IGNORECASE)), None)
            if not metric:
                continue
            header_rows = []
            for preceding in rows[:row_index]:
                if preceding and any(re.fullmatch(pattern, preceding[0].strip(), re.IGNORECASE) for _, pattern in _ACCOUNTING_ROWS):
                    break
                header_rows.append(preceding)
            header = " ".join(" ".join(r) for r in header_rows)
            context = re.sub(r"\s+", " ", table["context"]).strip()
            heading = (context + " " + header).strip()
            units = set(re.findall(r"\bin\s+(thousands?|millions?|billions?)\b", heading, re.IGNORECASE))
            units = {unit.lower().rstrip("s") for unit in units}
            years = re.findall(r"\b(?:19|20)\d{2}\b", header)
            values = [cell.replace("$", "").strip() for cell in row[1:] if cell.strip() not in {"", "$"}]
            reason = []
            if len(units) != 1:
                reason.append("units ambiguous or missing")
            if (
                len(years) != len(values)
                or len(set(years)) != len(years)
                or not re.search(r"years? ended|as of|december|january|february|march|april|may|june|july|august|september|october|november", header, re.IGNORECASE)
            ):
                reason.append("period or comparative columns ambiguous")
            month_day = date.fromisoformat(annual_end).strftime("%B %-d")
            if not re.search(r"\b" + re.escape(month_day) + r"\b", header, re.IGNORECASE):
                reason.append("period date ambiguous or mismatched with annual anchor")
            if metric not in {"content_liabilities", "content_liabilities_current", "content_liabilities_noncurrent"} and not re.search(r"years? ended", header, re.IGNORECASE):
                reason.append("annual duration ambiguous")
            if metric == "content_liability_change" and label.lower().startswith("decrease"):
                reason.append("liability change sign ambiguous")
            currencies = set(re.findall(r"\b(?:USD|EUR|GBP|CAD|JPY|AUD)\b", heading, re.IGNORECASE))
            if currencies and {c.upper() for c in currencies} != {currency.upper()}:
                reason.append("currency ambiguous or differs from reporting currency")
            parsed = []
            for value in values:
                if not re.fullmatch(r"\(?-?[\d,]+(?:\.\d+)?\)?", value):
                    reason.append("numeric column ambiguous")
                    break
                parsed.append(-float(value[1:-1].replace(",", "")) if value.startswith("(") else float(value.replace(",", "")))
            unit = next(iter(units)) if len(units) == 1 else None
            scale = {"thousand": 0.001, "million": 1.0, "billion": 1000.0}.get(unit)
            columns = [{"year": year, "value": value, "value_m": value * scale if scale else None} for year, value in zip(years, parsed, strict=False)]
            explicit_bases = {}
            if not reason and annual_end[:4] in years:
                index = years.index(annual_end[:4])
                for base_row in rows:
                    if not base_row:
                        continue
                    base_label = base_row[0].strip()
                    base_metric = None
                    if _is_da_total_label(base_label) and _INCLUDES_CONTENT.search(base_label):
                        base_metric = "depreciation_amortization"
                    elif _CAPEX_LABEL.search(base_label) and _EXCLUDES_CONTENT.search(base_label):
                        base_metric = "capex"
                    cells = [cell.replace("$", "").strip() for cell in base_row[1:] if cell.strip() not in {"", "$"}]
                    if base_metric and len(cells) == len(years) and re.fullmatch(r"[\d,]+(?:\.\d+)?", cells[index]):
                        explicit_bases.setdefault(base_metric, []).append(float(cells[index].replace(",", "")) * scale)
            observations.append(
                {
                    "metric": metric,
                    "row_label": label,
                    "table_heading": heading,
                    "currency": currency,
                    "currency_basis": "filing reporting currency",
                    "unit": unit,
                    "scale_to_millions": scale,
                    "columns": columns,
                    "period_end": annual_end if annual_end[:4] in years and not reason else None,
                    "locator": f"{locator} table {table_index} row {row_index + 1}",
                    "ambiguities": reason,
                    "cash_flow_statement": bool(re.search(r"cash flows?", heading, re.IGNORECASE)),
                    "table_reports_da_total": table_reports_da_total,
                    "table_reports_capex": table_reports_capex,
                    "explicit_overlap_bases": explicit_bases,
                }
            )
    return {"observations": observations}


_AUDITED_FLOW_ROW_LABELS = {
    "total revenue": "revenue",
    "revenue": "revenue",
    "net sales": "revenue",
    "total net revenue": "revenue",
    "total net sales": "revenue",
    "operating income": "operating_income",
    "income from operations": "operating_income",
    "income (loss) from operations": "operating_income",
    "operating income (loss)": "operating_income",
    "profit from operating activities": "operating_income",
    "income before income taxes": "pretax_income",
    "income before income tax": "pretax_income",
    "income from continuing operations before income taxes": "pretax_income",
    "profit before tax": "pretax_income",
    "net income": "net_income",
    "net profit": "net_income",
}


def _fiscal_year_label_matches(year: int, annual_end: date) -> bool:
    """Map a fiscal-year column label to the filing period end.

    Calendar filers label the year ending 31 Dec YYYY as YYYY. January/early-February
    year-ends are commonly labelled with the prior calendar year (e.g. fiscal 2025
    ending 2 Jan 2026); those labels map to the period end in the following year.
    """
    if year == annual_end.year:
        return True
    return year == annual_end.year - 1 and annual_end <= date(annual_end.year, 2, 15)


def _extract_audited_statement_flow_observations(raw, annual_end: str, currency: str, locator: str) -> list[dict]:
    """Extract annual flow values from audited statement tables for duration corroboration.

    Only used to corroborate a suspicious-duration XBRL tag (see
    ``select_corroborated_flow_metric``): the observation alone never creates a metric.
    Tables must carry a single explicit unit, fiscal-year (or years-ended) columns whose
    first label maps to the annual period end, and numeric columns matching the year
    columns exactly. Segment/MD&A tables may match by label, but the corroboration
    selector additionally requires the value to equal the consolidated XBRL fact.
    """
    try:
        end_date = date.fromisoformat(str(annual_end))
    except ValueError:
        return []
    parser = _AccountingTables()
    parser.feed(raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw))
    candidates: list[dict] = []
    for table_index, table in enumerate(parser.tables, 1):
        rows = table["rows"]
        if not rows:
            continue
        header_rows = rows[:6]
        heading = re.sub(r"\s+", " ", table.get("context", "") + " " + " ".join(" ".join(r) for r in header_rows)).strip()
        units = {unit.lower().rstrip("s") for unit in re.findall(r"\bin\s+(thousands?|millions?|billions?)\b", heading, re.IGNORECASE)}
        if len(units) != 1:
            continue
        unit = next(iter(units))
        scale = {"thousand": 0.001, "million": 1.0, "billion": 1000.0}[unit]
        if not re.search(r"fiscal\s+year|years?\s+ended", heading, re.IGNORECASE):
            continue
        currencies = {c.upper() for c in re.findall(r"\b(?:USD|EUR|GBP|CAD|JPY|AUD)\b", heading, re.IGNORECASE)}
        if currencies and currencies != {currency.upper()}:
            continue
        years: list[int] = []
        for header_row in header_rows:
            for token in header_row:
                for year_text in re.findall(r"\b(?:19|20)\d{2}\b", token):
                    year = int(year_text)
                    if year not in years:
                        years.append(year)
        if len(years) < 2 or not _fiscal_year_label_matches(years[0], end_date):
            continue
        audited_context = bool(re.search(r"consolidated\s+statements?\s+of\s+(?:operations|income|earnings|profit)", table.get("context", ""), re.IGNORECASE))
        for row_index, row in enumerate(rows):
            if not row or not row[0].strip():
                continue
            label = re.sub(r"\s+", " ", row[0].strip().rstrip(":")).strip()
            normalized = label.casefold()
            metric = _AUDITED_FLOW_ROW_LABELS.get(normalized)
            if metric is None and (normalized.startswith("net income attributable") or normalized.startswith("net profit attributable")):
                metric = "net_income"
            if metric is None:
                continue
            cells = [cell.strip() for cell in row[1:] if cell.strip() not in {"", "$", "€", "£"}]
            if len(cells) != len(years):
                continue
            parsed: list[float] = []
            valid = True
            for cell in cells:
                text = cell.replace("$", "").replace("€", "").replace("£", "").replace("%", "").replace(" ", "")
                if not re.fullmatch(r"\(?-?[\d,]+(?:\.\d+)?\)?", text):
                    valid = False
                    break
                parsed.append(-float(text[1:-1].replace(",", "")) if text.startswith("(") else float(text.replace(",", "")))
            if not valid or not parsed:
                continue
            candidates.append(
                {
                    "metric": metric,
                    "row_label": label,
                    "value_m": parsed[0] * scale,
                    "period_end": end_date.isoformat(),
                    "currency": currency.upper(),
                    "unit": unit,
                    "scale_to_millions": scale,
                    "locator": f"{locator} table {table_index} row {row_index + 1}",
                    "audited_statement_context": audited_context,
                    "source": "audited_statement_table",
                }
            )
    # Prefer audited consolidated-statement tables, then earliest table, per metric+value.
    candidates.sort(key=lambda obs: (0 if obs["audited_statement_context"] else 1, obs["locator"]))
    deduped: list[dict] = []
    seen: set[tuple[str, float]] = set()
    for obs in candidates:
        key = (obs["metric"], round(float(obs["value_m"]), 6))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(obs)
    return deduped


def _apply_accounting_observations(actuals: dict, result: dict, annual_end: str) -> None:
    """Assign only unambiguous, nonconflicting observations for the annual anchor.

    Explicit inclusion/exclusion labels must match the actual forecast bases; mere
    co-occurrence of separate lines is not evidence of overlap.
    """
    issues = []
    grouped = {}
    assigned_observations = {}
    for obs in result["observations"]:
        if obs["ambiguities"]:
            issues.extend(f"{obs['metric']}: {reason}" for reason in obs["ambiguities"])
        elif obs["period_end"] != annual_end:
            issues.append(f"{obs['metric']}: period mismatch with annual anchor")
        else:
            value = next(column["value_m"] for column in obs["columns"] if column["year"] == annual_end[:4])
            grouped.setdefault(obs["metric"], []).append(value)
            assigned_observations.setdefault(obs["metric"], []).append(obs)
    assigned = set()
    for metric, values in grouped.items():
        if max(values) - min(values) > max(0.001, max(abs(v) for v in values) * 0.001):
            issues.append(f"{metric}: conflicting table observations")
        else:
            actuals[metric] = values[0]
            assigned.add(metric)
    content_amortization_observations = assigned_observations.get("content_amortization", []) if "content_amortization" in assigned else []

    def matches_base(obs, key):
        values = obs["explicit_overlap_bases"].get(key, [])
        base = actuals.get(key)
        return base is not None and values and all(abs(value - base) <= max(0.001, abs(base) * 0.001) for value in values)

    if content_amortization_observations and all(obs["cash_flow_statement"] and matches_base(obs, "depreciation_amortization") for obs in content_amortization_observations):
        actuals.setdefault(_CONTENT_OVERLAP_DA_FLAG, True)
    content_cash_observations = [obs for metric in ("content_cash_payments", "content_cash_additions") if metric in assigned for obs in assigned_observations.get(metric, [])]
    if content_cash_observations and all(obs["cash_flow_statement"] and matches_base(obs, "capex") for obs in content_cash_observations):
        actuals.setdefault(_CONTENT_OVERLAP_CAPEX_FLAG, True)
    if actuals.get("content_liabilities") is None and actuals.get("content_liabilities_current") is not None and actuals.get("content_liabilities_noncurrent") is not None:
        actuals["content_liabilities"] = actuals["content_liabilities_current"] + actuals["content_liabilities_noncurrent"]
    actuals["_accounting_observation_issues"] = list(dict.fromkeys(issues))


def _apply_inline_xbrl_summary(actuals: dict, summary: dict, annual_filing: dict) -> list[str]:
    """Fill only unambiguous anchor-period inline XBRL values into actuals; return conflict issues."""
    issues: list[str] = []
    accounting = summary.get("accounting") or {}
    inline_resolved_keys: set[str] = set()
    for key in _INLINE_XBRL_ACCOUNTING_KEYS:
        if key not in accounting or accounting[key] is None:
            continue
        value = float(accounting[key])
        existing = actuals.get(key)
        if existing is None:
            actuals[key] = value
            inline_resolved_keys.add(key)
        elif not values_close(existing, value):
            issues.append(f"{key}: inline XBRL value {value:.3f}m conflicts with existing actual {existing}; kept existing")
    if actuals.get("total_debt") is None:
        # Rebuild total debt from mutually exclusive balance-sheet debt components when the
        # standard total-debt tag is absent or stale (common after issuer taxonomy changes).
        short_term = float(actuals.get("short_term_borrowings") or 0.0)
        securitization = float(actuals.get("short_term_securitization_borrowings") or 0.0)
        lt_total = actuals.get("long_term_debt_total")
        lt_current = actuals.get("long_term_debt_current")
        lt_noncurrent = actuals.get("long_term_debt_noncurrent")
        if lt_current is not None and lt_noncurrent is not None:
            long_term = float(lt_current) + float(lt_noncurrent)
        elif lt_total is not None:
            long_term = float(lt_total)
        elif lt_noncurrent is not None:
            long_term = float(lt_noncurrent)
        else:
            long_term = None
        if (short_term > 0 or securitization > 0 or long_term is not None) and long_term is not None:
            total_debt = short_term + securitization + float(long_term)
            if total_debt > 0:
                actuals["total_debt"] = total_debt
                actuals["_inline_debt_derived"] = True
                actuals["total_debt_components"] = {
                    "short_term_borrowings": short_term,
                    "short_term_securitization_borrowings": securitization,
                    "long_term_debt": float(long_term),
                    "basis": "sum_of_mutually_exclusive_balance_sheet_debt_components_from_inline_xbrl",
                }
                inline_resolved_keys.add("total_debt")
    if inline_resolved_keys:
        claim_statuses = dict(actuals.get("claim_statuses") or {})
        if actuals.get("_inline_debt_derived") and actuals.get("total_debt") is not None:
            claim_statuses["total_debt"] = "verified" if float(actuals["total_debt"]) != 0 else "verified_zero"
        actuals["claim_statuses"] = claim_statuses
        # Structured inline XBRL facts supersede heuristic table-parser ambiguity/missing issues for
        # the same observation; otherwise a clean XBRL value would still be reported unavailable.
        prior_issues = list(actuals.get("_accounting_observation_issues") or [])
        filtered = []
        for issue in prior_issues:
            text = str(issue)
            metric_key = text.split(":", 1)[0].strip()
            if metric_key in inline_resolved_keys and any(word in text.lower() for word in ("ambiguous", "not found", "missing", "unparseable")):
                continue
            filtered.append(issue)
        actuals["_accounting_observation_issues"] = filtered
    # capex_intangible from explicit cash payments only when not already present and unambiguous.
    if actuals.get("capex_intangible") is None:
        pay_intangible = accounting.get("payments_to_acquire_intangible_assets")
        pay_develop = accounting.get("payments_to_develop_software")
        candidates = [v for v in (pay_intangible, pay_develop) if v is not None]
        if len(candidates) == 1 or (len(candidates) == 2 and values_close(candidates[0], candidates[1])):
            intangible_value = float(candidates[0])
            actuals["capex_intangible"] = intangible_value
            existing_capex = actuals.get("capex")
            existing_tangible = actuals.get("capex_tangible")
            if existing_capex is not None and (existing_tangible is None or values_close(existing_capex, existing_tangible)):
                # Companyfacts capex is the tangible PP&E component when capex_tangible equals it;
                # include the now-observed intangible component consistently in the capex base.
                tangible_base = float(existing_tangible) if existing_tangible is not None else float(existing_capex)
                actuals["capex_tangible"] = tangible_base
                actuals["capex"] = tangible_base + intangible_value
            elif existing_capex is not None:
                issues.append("capex_intangible: inline payment observed but reported capex basis cannot be decomposed without double counting; not added to capex")
        elif len(candidates) == 2:
            issues.append("capex_intangible: conflicting inline payments to acquire intangibles / develop software; not assigned")
    if actuals.get("content_liabilities") is None and actuals.get("content_liabilities_current") is not None and actuals.get("content_liabilities_noncurrent") is not None:
        actuals["content_liabilities"] = float(actuals["content_liabilities_current"]) + float(actuals["content_liabilities_noncurrent"])
    # Derived diagnostics (never presented as independently observed cash payments).
    production = accounting.get("content_production")
    liability_change = accounting.get("content_liability_change")
    if (
        actuals.get("content_cash_payments") is None
        and actuals.get("content_cash_additions") is None
        and production is not None
        and liability_change is not None
        and actuals.get("content_cash_derived_from_additions") is None
    ):
        actuals["content_cash_derived_from_additions"] = float(production) - float(liability_change)
    all_periods = summary.get("accounting_all_periods") or {}
    anchor = summary.get("anchor_period_end")

    def _series_total(keys):
        totals = {}
        dates = set()
        for key in keys:
            dates.update((all_periods.get(key) or {}).keys())
        for end in dates:
            total = 0.0
            complete = True
            for key in keys:
                value = (all_periods.get(key) or {}).get(end)
                if value is None:
                    complete = False
                    break
                total += float(value)
            if complete:
                totals[end] = total
        return totals

    liability_totals = _series_total(("content_liabilities_current", "content_liabilities_noncurrent"))
    liability_totals.update({end: float(v) for end, v in (all_periods.get("content_liabilities") or {}).items()})
    if anchor and liability_totals.get(str(anchor)) is not None and actuals.get("content_liability_balance_change") is None:
        prior_dates = [end for end in liability_totals if end < str(anchor)]
        if prior_dates:
            prior = max(prior_dates)
            actuals["content_liability_balance_change"] = liability_totals[str(anchor)] - liability_totals[prior]
    asset_series = {}
    for key in ("content_assets_noncurrent", "content_assets_net", "content_assets"):
        for end, value in (all_periods.get(key) or {}).items():
            asset_series.setdefault(end, float(value))
    content_amort = accounting.get("content_amortization")
    if anchor and asset_series.get(str(anchor)) is not None and production is not None and content_amort is not None and actuals.get("content_asset_rollforward_residual") is None:
        prior_dates = [end for end in asset_series if end < str(anchor)]
        if prior_dates:
            prior = max(prior_dates)
            actuals["content_asset_rollforward_residual"] = asset_series[str(anchor)] - (asset_series[prior] + float(production) - float(content_amort))
    # Affirmative separate-presentation evidence only: a distinct D&A line far below content
    # amortization (matching the reported D&A base) cannot contain it. Never set the flag True here.
    da_inline = accounting.get("depreciation_amortization_inline")
    actual_da = actuals.get("depreciation_amortization")
    if (
        da_inline is not None
        and content_amort is not None
        and float(da_inline) < 0.99 * float(content_amort)
        and (actual_da is None or values_close(da_inline, actual_da))
        and "content_amortization_included_in_da" not in actuals
    ):
        actuals["content_amortization_included_in_da"] = False
    actuals["_inline_xbrl_search"] = {
        "searched": True,
        "form": annual_filing.get("form"),
        "accession": annual_filing.get("accession"),
        "available_at": annual_filing.get("available_at") or annual_filing.get("accepted_at"),
        "source_url": annual_filing.get("source_url") or summary.get("source", {}).get("source_url") or "",
        "anchor_period_end": anchor,
        "accounting_keys": sorted(accounting.keys()),
    }
    return issues


def _inline_xbrl_lite(summary: dict | None, filing: dict, *, attempted: bool, reason: str | None = None, error: str | None = None) -> dict:
    if summary is None:
        return {
            "available": False,
            "attempted": attempted,
            "reason": reason or error,
            "error": error,
            "form": filing.get("form"),
            "accession": filing.get("accession"),
            "source_url": filing.get("source_url") or "",
            "available_at": filing.get("available_at") or filing.get("accepted_at"),
            "anchor_period_end": None,
            "accounting_keys": [],
            "evidence_count": 0,
        }
    diagnostics = summary.get("diagnostics") or {}
    extraction = diagnostics.get("extraction") or {}
    return {
        "available": bool(extraction.get("facts_emitted")),
        "attempted": attempted,
        "form": filing.get("form") or summary.get("source", {}).get("form"),
        "accession": filing.get("accession") or summary.get("source", {}).get("accession"),
        "source_url": filing.get("source_url") or summary.get("source", {}).get("source_url") or "",
        "available_at": filing.get("available_at") or summary.get("source", {}).get("available_at"),
        "filing_date": filing.get("filing_date"),
        "anchor_period_end": summary.get("anchor_period_end"),
        "facts_emitted": extraction.get("facts_emitted"),
        "numeric_parsed": extraction.get("numeric_parsed"),
        "non_numeric": extraction.get("non_numeric"),
        "continued_joined": extraction.get("continued_joined"),
        "unparseable_numeric": extraction.get("unparseable_numeric"),
        "missing_context": extraction.get("missing_context"),
        "accounting_keys": sorted((summary.get("accounting") or {}).keys()),
        "accounting_observations": diagnostics.get("accounting_observations"),
        "segment_groups": diagnostics.get("segment_groups"),
        "geography_groups": diagnostics.get("geography_groups"),
        "kpi_observations": diagnostics.get("kpi_observations"),
        "evidence_count": len(summary.get("xbrl_evidence") or []),
        "diagnostics": {
            "conflicts": diagnostics.get("conflicts") or [],
            "excluded_foreign_currency": diagnostics.get("excluded_foreign_currency"),
            "excluded_future_available": diagnostics.get("excluded_future_available"),
        },
    }


def _summarize_inline_document(raw, filing: dict, *, reporting_currency, as_of, ticker, company_id, entity_name, consolidated_revenue_m=None, period_end=None) -> dict:
    source_url = filing.get("source_url") or ""
    extraction = extract_inline_xbrl_facts(
        raw,
        source_url=source_url,
        available_at=filing.get("available_at") or filing.get("accepted_at") or filing.get("filing_date"),
        form=filing.get("form"),
        accession=filing.get("accession"),
        filing_date=filing.get("filing_date"),
    )
    return summarize_inline_xbrl_facts(
        extraction,
        reporting_currency=reporting_currency,
        as_of=as_of,
        period_end=period_end,
        consolidated_revenue_m=consolidated_revenue_m,
        company_id=company_id,
        ticker=ticker,
        entity_name=entity_name,
    )


def _parse_iso_timestamp(value) -> datetime | None:
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _fetch_fmp_statements(ticker: str, http: CachedHttpClient, _as_of: datetime, *, refresh: bool = False, allow_fmp: bool = True) -> dict:
    result = {"income_annual": None, "balance_annual": None, "cashflow_annual": None, "income_quarterly": None, "errors": {}}
    if not allow_fmp:
        result["errors"]["fmp_skipped"] = {"error": "FMP quota/access unavailable earlier in run; alternative SEC/EODHD acquisition used"}
        return result
    fmp = FmpClient(http, env("FMP_API_KEY"))
    del refresh  # cache bypass is handled by the HTTP client configuration; endpoint provenance is recorded.
    for key, fn, kwargs in (
        ("income_annual", fmp.income_statement, {"limit": 5}),
        ("balance_annual", fmp.balance_sheet, {"limit": 3}),
        ("cashflow_annual", fmp.cash_flow, {"limit": 5}),
        ("income_quarterly", fmp.income_statement, {"limit": 12, "period": "quarter"}),
    ):
        payload, error = _safe_call(fn, ticker, **kwargs)
        if error:
            result["errors"][key] = error
        else:
            result[key] = payload
    return result


def _latest_row(payload: dict | None, as_of: datetime) -> dict | None:
    if not payload or not payload.get("rows"):
        return None
    rows = [row for row in payload["rows"] if row.get("date") and str(row["date"]) <= as_of.date().isoformat()]
    rows.sort(key=lambda row: str(row.get("date")), reverse=True)
    return rows[0] if rows else None


def _quarters(payload: dict | None, as_of: datetime) -> list[dict]:
    if not payload or not payload.get("rows"):
        return []
    rows = [row for row in payload["rows"] if row.get("date") and str(row["date"]) <= as_of.date().isoformat()]
    rows.sort(key=lambda row: str(row.get("date")), reverse=True)
    return rows


def _apply_fmp_fallbacks(actuals: dict, balance: dict | None, cashflow: dict | None, income_annual: dict | None, market: dict) -> list[dict]:  # pylint: disable=too-many-branches
    """Attempt alternative source acquisition for missing/stale claims and anchors; returns provenance log."""
    log: list[dict] = []
    statuses = actuals.setdefault("claim_statuses", {})

    def _fill(actual_key: str, alt_value, *, source: str, status_key: str | None = None, zero_valid: bool = True) -> None:
        value = _m(alt_value)
        if value is None and not zero_valid:
            return
        if value is None:
            return
        status = "verified_fmp_alternative_zero" if value == 0 else "verified_fmp_alternative"
        actuals[actual_key] = value
        statuses[status_key or actual_key] = status
        log.append({"field": actual_key, "value_m": value, "source": source, "status": status})

    if balance:
        if actuals.get("cash_and_equivalents") is None:
            _fill("cash_and_equivalents", balance.get("cash_and_equivalents"), source="FMP balance sheet")
        if (actuals.get("short_term_investments") is None or statuses.get("short_term_investments") in {"missing_unresolved", "missing_immaterial"}) and balance.get(
            "short_term_investments"
        ) is not None:
            _fill("short_term_investments", balance.get("short_term_investments"), source="FMP balance sheet")
            if actuals.get("cash_and_equivalents") is not None:
                actuals["cash_and_investments"] = float(actuals["cash_and_equivalents"]) + float(actuals.get("short_term_investments", 0.0))
        if actuals.get("total_debt") is None:
            _fill("total_debt", balance.get("total_debt"), source="FMP balance sheet")
        if (actuals.get("preferred_stock") is None or statuses.get("preferred_stock") in {"missing_unresolved", "missing_immaterial"}) and balance.get("preferred_stock") is not None:
            _fill("preferred_stock", balance.get("preferred_stock"), source="FMP balance sheet")
        if (actuals.get("minority_interest") is None or statuses.get("minority_interest") in {"missing_unresolved", "missing_immaterial"}) and balance.get("minority_interest") is not None:
            _fill("minority_interest", balance.get("minority_interest"), source="FMP balance sheet")
        if (actuals.get("operating_lease_liabilities") is None or statuses.get("operating_lease_liabilities") in {"missing_unresolved", "missing_immaterial"}) and balance.get(
            "operating_lease_liabilities"
        ) is not None:
            _fill("operating_lease_liabilities", balance.get("operating_lease_liabilities"), source="FMP balance sheet")
        if (actuals.get("finance_lease_liabilities") is None or statuses.get("finance_lease_liabilities") in {"missing_unresolved", "missing_immaterial"}) and balance.get(
            "finance_lease_liabilities"
        ) is not None:
            _fill("finance_lease_liabilities", balance.get("finance_lease_liabilities"), source="FMP balance sheet")
        if actuals.get("stockholders_equity") is None:
            _fill("stockholders_equity", balance.get("total_stockholders_equity"), source="FMP balance sheet")
        long_term_investments = balance.get("long_term_investments")
        if long_term_investments is None:
            long_term_investments = balance.get("other_long_term_investments")
        if long_term_investments is not None and actuals.get("nonoperating_assets") is None:
            _fill("nonoperating_assets", long_term_investments, source="FMP balance sheet", status_key="nonoperating_assets")
    if cashflow:
        if actuals.get("depreciation_amortization") is None:
            _fill("depreciation_amortization", cashflow.get("depreciation_amortization"), source="FMP cash flow")
        if actuals.get("capex") is None:
            capex = cashflow.get("capital_expenditure")
            if capex is not None:
                _fill("capex", abs(float(capex)), source="FMP cash flow")
        if actuals.get("operating_cash_flow") is None:
            _fill("operating_cash_flow", cashflow.get("operating_cash_flow"), source="FMP cash flow")
        if actuals.get("sbc") is None:
            _fill("sbc", cashflow.get("stock_based_compensation"), source="FMP cash flow")
    if income_annual:
        if actuals.get("shares_outstanding") is None and actuals.get("diluted_shares") is None and income_annual.get("shares_diluted_m") is not None:
            actuals["diluted_shares"] = float(income_annual["shares_diluted_m"])
            actuals["share_basis"] = "fmp_income_statement_diluted"
            log.append({"field": "diluted_shares", "value_m": actuals["diluted_shares"], "source": "FMP income statement", "status": "verified_fmp_alternative"})
        if actuals.get("cash_tax_rate") is None:
            tax_rate = _ratio(income_annual.get("income_tax_expense"), income_annual.get("pretax_income"))
            if tax_rate is not None and 0 <= tax_rate <= 0.6:
                actuals["cash_tax_rate"] = tax_rate
                actuals["cash_tax_rate_basis"] = "income_tax_expense_over_pretax_income_proxy"
                actuals["cash_tax_rate_inputs"] = {
                    "numerator_field": "income_tax_expense",
                    "numerator": income_annual.get("income_tax_expense"),
                    "denominator_field": "pretax_income",
                    "denominator": income_annual.get("pretax_income"),
                    "period": "annual",
                }
                log.append({"field": "cash_tax_rate", "value_m": tax_rate, "source": "FMP income statement tax/pretax", "status": "derived_fmp_alternative"})
    if (actuals.get("diluted_shares") is None or actuals.get("shares_outstanding") is None) and market.get("market_cap") and market.get("price"):
        implied = float(market["market_cap"]) / 1_000_000.0 / float(market["price"])
        if implied > 0:
            actuals["diluted_shares"] = implied
            actuals["share_basis"] = "market_cap_over_price_fallback"
            log.append({"field": "diluted_shares", "value_m": implied, "source": "FMP market cap / price", "status": "derived_market_cap_fallback"})
    return log


def _reconcile_statements(actuals: dict, fmp: dict, as_of: datetime) -> dict:
    income = _latest_row(fmp.get("income_annual"), as_of)
    balance = _latest_row(fmp.get("balance_annual"), as_of)
    cashflow = _latest_row(fmp.get("cashflow_annual"), as_of)
    checks = []
    comparison = {
        "fmp_income_date": income.get("date") if income else None,
        "fmp_balance_date": balance.get("date") if balance else None,
        "fmp_cashflow_date": cashflow.get("date") if cashflow else None,
        "fmp_reported_currency": income.get("reported_currency") if income else None,
        "rows": [],
    }

    def _add(name, sec_value, fmp_value, tolerance=0.05):
        try:
            sec_f = float(sec_value) if sec_value is not None else None
            fmp_f = _m(fmp_value)
        except (TypeError, ValueError):
            sec_f = fmp_f = None
        diff = _ratio((sec_f - fmp_f), abs(sec_f)) if sec_f is not None and fmp_f is not None and sec_f != 0 else None
        status = "unavailable" if sec_f is None or fmp_f is None else ("pass" if abs(diff or 0.0) <= tolerance else "warning")
        comparison["rows"].append({"metric": name, "sec_m": sec_f, "fmp_m": fmp_f, "relative_difference": diff, "status": status})
        checks.append({"metric": name, "status": status, "relative_difference": diff})

    if income:
        _add("revenue", actuals.get("revenue"), income.get("revenue"))
        _add("operating_income", actuals.get("operating_income"), income.get("operating_income"))
        _add("net_income", actuals.get("net_income"), income.get("net_income"))
    if cashflow:
        capex = cashflow.get("capital_expenditure")
        _add("capex", actuals.get("capex"), abs(float(capex)) if capex is not None else None)
        _add("depreciation_amortization", actuals.get("depreciation_amortization"), cashflow.get("depreciation_amortization"))
    comparison["annual_period_compatible"] = bool(
        not income or not actuals.get("_annual_report_date") or abs((date.fromisoformat(str(income.get("date"))) - date.fromisoformat(str(actuals["_annual_report_date"]))).days) <= 45
    )
    comparison["checks"] = checks
    comparison["warnings"] = [row for row in checks if row["status"] == "warning"]
    return comparison


def _interim_ttm(fmp: dict, actuals: dict, as_of: datetime, annual_report_date: str | None) -> dict:
    quarters = _quarters(fmp.get("income_quarterly"), as_of)
    status: dict = {"available": False, "quarter_count": len(quarters), "latest_quarter": None, "ttm": None, "reconciliation": []}
    if not quarters:
        status["reason"] = "no_quarterly_income_statement_available"
        return status
    latest = quarters[0]
    status["available"] = True
    status["latest_quarter"] = {k: latest.get(k) for k in ("date", "fiscal_year", "period", "reported_currency", "revenue", "operating_income", "net_income", "shares_diluted_m")}
    status["latest_quarter"]["revenue_m"] = _m(latest.get("revenue"))
    status["latest_quarter"]["operating_income_m"] = _m(latest.get("operating_income"))
    status["latest_quarter"]["net_income_m"] = _m(latest.get("net_income"))
    yoy_base = quarters[4] if len(quarters) >= 5 else None
    if yoy_base:
        status["latest_quarter"]["revenue_yoy"] = _ratio((latest.get("revenue") or 0) - (yoy_base.get("revenue") or 0), yoy_base.get("revenue"))
        status["latest_quarter"]["operating_income_yoy"] = _ratio((latest.get("operating_income") or 0) - (yoy_base.get("operating_income") or 0), yoy_base.get("operating_income"))
    # Require four consecutive quarters (approx 365 days) without gaps.
    if len(quarters) >= 4:
        dates = [date.fromisoformat(str(row["date"])) for row in quarters[:4]]
        if 300 <= (dates[0] - dates[-1]).days <= 430:
            ttm = {}
            for field in ("revenue", "operating_income", "net_income", "pretax_income", "income_tax_expense", "interest_expense"):
                values = [row.get(field) for row in quarters[:4]]
                ttm[field] = sum(float(v) for v in values if v is not None) if all(v is not None for v in values) else None
                ttm[f"{field}_m"] = _m(ttm[field]) if ttm[field] is not None else None
            ttm["period_start"] = str(quarters[3]["date"])
            ttm["period_end"] = str(quarters[0]["date"])
            status["ttm"] = ttm
            for field in ("revenue", "operating_income", "net_income"):
                sec_val = actuals.get(field)
                ttm_val = ttm.get(f"{field}_m")
                diff = _ratio((ttm_val - float(sec_val)), abs(float(sec_val))) if sec_val is not None and ttm_val is not None and sec_val else None
                status["reconciliation"].append({"metric": field, "annual_anchor_m": sec_val, "ttm_m": ttm_val, "relative_difference": diff})
    # Decide whether TTM is newer than the annual anchor and should replace income anchors.
    if status.get("ttm") and annual_report_date and latest.get("date"):
        age = (date.fromisoformat(str(latest["date"])) - date.fromisoformat(str(annual_report_date))).days
        status["latest_quarter_days_after_annual"] = age
        status["ttm_supersedes_annual"] = age > 60
        status["ttm_days_after_annual"] = (date.fromisoformat(status["ttm"]["period_end"]) - date.fromisoformat(str(annual_report_date))).days
    return status


def _resolve_fx(reporting_currency: str, valuation_currency: str, http: CachedHttpClient, as_of: datetime, reference=None) -> dict:
    reporting_currency = str(reporting_currency or "").upper()
    valuation_currency = str(valuation_currency or "").upper()
    if not valuation_currency:
        raise ValidationError(f"cannot translate {reporting_currency}: price/valuation currency is unknown (no silent USD default)")
    if reporting_currency == valuation_currency:
        return {"rate": 1.0, "reporting_per_valuation": 1.0, "source": "same_currency", "status": "verified"}
    try:
        ref = reference if reference is not None else MarketReference(http, env("FRED_API_KEY"))
        resolved = ref.fx_rate(reporting_currency, valuation_currency, as_of)
        # ``resolved["rate"]`` is valuation units per 1 reporting unit (service contract).
        # ``reporting_per_valuation`` is the reciprocal: reporting units per 1 valuation
        # unit, which is what build_profile divides statement amounts by. Keep both
        # explicit to avoid direction errors.
        val_per_reporting = float(resolved["rate"])
        if val_per_reporting <= 0:
            raise ValidationError(f"non-positive FX rate {reporting_currency}->{valuation_currency}")
        return {
            "rate": val_per_reporting,
            "reporting_per_valuation": 1.0 / val_per_reporting,
            "operation": "quote_per_base",
            "label": f"{valuation_currency} per {reporting_currency}",
            "series_id": resolved.get("series_id"),
            "observation_date": resolved.get("observation_date"),
            "source_url": resolved.get("source_url"),
            "retrieved_at": resolved.get("retrieved_at"),
            "sha256": resolved.get("sha256"),
            "source": resolved.get("source") or f"market_reference {reporting_currency}->{valuation_currency}",
            "path": resolved.get("path"),
            "status": "verified",
        }
    except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
        raise ValidationError(f"unable to obtain FX rate {reporting_currency}->{valuation_currency}: {exc}") from exc


def _extract_cover_share_info(sec: SecEdgarClient, cik: str, annual: dict) -> dict:  # pylint: disable=too-many-locals
    """Best-effort share-count, security-title and ADS-ratio extraction from the latest annual filing cover page."""
    result = {
        "shares_m": None,
        "shares_source": None,
        "ads_ratio": None,
        "ads_ratio_source": None,
        "security_title": None,
        "instrument_kind": None,
        "trading_symbol": None,
        "listing_exchange": None,
        "warning": None,
    }
    try:
        raw, response = sec.fetch_filing_document(cik, annual.get("accession") or "", annual.get("primary_document") or "")
        text = _filing_text(raw)

        # Cover-page security registration table: distinguishes ordinary shares listed directly
        # on a US exchange (e.g. ASML, Ferrari) from American Depositary Shares (e.g. TSM, NVO).
        registration = re.search(
            r"Securities registered (?:or to be registered )?pursuant to Section 12\(b\)(.*?)Securities registered (?:or to be registered )?pursuant to Section 12\(g\)",
            text,
            flags=re.IGNORECASE,
        )
        if registration:
            block = registration.group(1)
            header = re.search(
                r"Title of [Ee]ach [Cc]lass\s*:?\s*(?:Trading Symbol(?:\(s\))?\s*:?\s*)?(?:Name of (?:each|the) [Ee]xchange on [Ww]hich [Rr]egistered\s*:?)?",
                block,
                flags=re.IGNORECASE,
            )
            data_block = block[header.end() :] if header else block
            data_block = re.sub(r"\s+", " ", data_block).strip()
            if data_block:
                result["security_title"] = data_block[:240] or None
            lowered_block = data_block.casefold()
            if any(marker in lowered_block for marker in ("american depositary receipt", "american depositary share", "depositary share", "depositary receipt", " adr", " ads", "gdr")):
                result["instrument_kind"] = "depositary_receipt"
            elif any(marker in lowered_block for marker in ("common share", "common stock", "ordinary share", "ordinary stock", "b shares", "a shares")):
                result["instrument_kind"] = "ordinary_share"
            symbol_match = re.search(r"\b(?:Trading Symbol|Trading Symbol\(s\))\s*:?\s*([A-Z][A-Z0-9.\-]{0,9})\b", data_block)
            if symbol_match:
                result["trading_symbol"] = symbol_match.group(1)
            exchange_match = re.search(
                r"\b(?:Trading Symbol|Trading Symbol\(s\))\s*:?\s*[A-Z][A-Z0-9.\-]{0,9}\s+(.{0,80}?)(?:Securities registered|\Z)",
                block,
                flags=re.IGNORECASE,
            )
            if exchange_match:
                exchange = re.sub(r"\s+", " ", exchange_match.group(1)).strip()
                if exchange:
                    result["listing_exchange"] = exchange

        class_values = [float(v.replace(",", "")) for v in re.findall(r"Class\s+(?:[A-Z][A-Za-z0-9-]*\s+)*common stock\s+([\d,]{6,})", text, flags=re.IGNORECASE)]
        class_values = [v for v in class_values if v >= 1_000]
        if class_values:
            result["shares_m"] = sum(class_values) / 1_000_000.0
            result["shares_source"] = "annual filing cover class share table"
        else:
            single = re.findall(r"(?:there were|were)\s+([\d,]{6,})\s+(?:shares of\s+)?(?:common stock|ordinary shares|shares|common shares)\s+(?:outstanding|issued)", text, flags=re.IGNORECASE)
            single_vals = [float(v.replace(",", "")) for v in single if float(v.replace(",", "")) >= 1_000_000]
            if single_vals:
                result["shares_m"] = max(single_vals) / 1_000_000.0
                result["shares_source"] = "annual filing cover sentence"
        ads_match = re.search(
            r"(?:ADS|American Depositary (?:Shares?|Receipts?))[^.]{0,200}?(?:each\s+)?represent(?:s|ing|ed by)\s+(one|two|three|four|five|six|seven|eight|nine|ten|\d+(?:\.\d+)?)\s*(?:\(\s*\d+(?:\.\d+)?\s*\)\s*)?(?:[A-Z]\s+)?(?:ordinary shares?|common shares?|b shares?|a shares?|shares?)",
            text,
            flags=re.IGNORECASE,
        )
        if ads_match:
            word_map = {"one": 1.0, "two": 2.0, "three": 3.0, "four": 4.0, "five": 5.0, "six": 6.0, "seven": 7.0, "eight": 8.0, "nine": 9.0, "ten": 10.0}
            token = ads_match.group(1).lower()
            result["ads_ratio"] = float(token) if token.replace(".", "", 1).isdigit() else word_map.get(token)
            result["ads_ratio_source"] = "annual filing ADS ratio disclosure"
            result["instrument_kind"] = "depositary_receipt"
        elif result["instrument_kind"] is None and re.search(r"\bcommon\s+stock\b|\bcommon\s+shares?\b|\bordinary\s+shares?\b", text[:20000], flags=re.IGNORECASE):
            result["instrument_kind"] = "ordinary_share"
        result["locator"] = f"{annual.get('form')} {annual.get('accession')} {annual.get('primary_document')} retrieved {getattr(response, 'retrieved_at', '')}"
    except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
        result["warning"] = f"cover share extraction failed: {type(exc).__name__}: {exc}"
    return result


def _resolve_ads_ratio(actuals: dict, market: dict, ads_hint: float | None = None) -> dict:
    if ads_hint and ads_hint > 0:
        return {"ratio": float(ads_hint), "status": "verified_from_annual_filing_cover_ads_disclosure", "confidence": "high", "source": "annual filing cover ADS ratio disclosure"}
    market_cap = market.get("market_cap")
    price = market.get("price")
    sec_shares = actuals.get("shares_outstanding") or actuals.get("diluted_shares")
    if not market_cap or not price or not sec_shares:
        return {"ratio": 1.0, "status": "fallback_one_no_market_cross_check", "confidence": "low"}
    implied_listed_shares_m = float(market_cap) / 1_000_000.0 / float(price)
    raw_ratio = float(sec_shares) / implied_listed_shares_m if implied_listed_shares_m else None
    if raw_ratio is None:
        return {"ratio": 1.0, "status": "fallback_one_no_market_cross_check", "confidence": "low"}
    best = min(SIMPLE_RATIOS, key=lambda r: abs(r - raw_ratio) / r)
    rel_error = abs(best - raw_ratio) / best
    if rel_error <= 0.12:
        return {
            "ratio": best,
            "raw_ratio_estimate": raw_ratio,
            "implied_listed_shares_m": implied_listed_shares_m,
            "relative_error_to_simple_ratio": rel_error,
            "status": "estimated_from_sec_shares_vs_market_cap_and_price",
            "confidence": "medium" if rel_error <= 0.05 else "low",
        }
    return {
        "ratio": 1.0,
        "raw_ratio_estimate": raw_ratio,
        "implied_listed_shares_m": implied_listed_shares_m,
        "status": "unresolved_ads_ratio_mismatch_default_one",
        "confidence": "low",
        "warning": "SEC share count and market-cap/price ratio did not reconcile to a simple ADS ratio; default 1:1 used and disclosed",
    }


def _subsequent_filings(submissions: dict, annual_report_date: str | None, as_of: datetime) -> list[dict]:
    snapshot = SecCompanySnapshot({"cik": submissions.get("cik") or "", "submissions": submissions})
    rows = []
    cutoff = annual_report_date or "0000-00-00"
    for filing in snapshot.filings:
        if filing.accepted_at > as_of or filing.filing_date <= date.fromisoformat(cutoff):
            continue
        if filing.form not in {"8-K", "6-K", "10-Q", "10-K", "20-F", "40-F"}:
            continue
        rows.append(
            {
                "form": filing.form,
                "filing_date": filing.filing_date.isoformat(),
                "accepted_at": filing.accepted_at.isoformat().replace("+00:00", "Z"),
                "accession": filing.accession,
                "primary_document": filing.primary_document,
                "items": filing.items or "",
                "document": filing.primary_document or "",
            }
        )
    rows.sort(key=lambda item: (item["filing_date"], item["accepted_at"], item["accession"]), reverse=True)
    return rows[:20]


def _subsequent_item_available(item: dict, as_of: datetime | None) -> bool:
    """Return whether a subsequent-filing row was accepted by the point-in-time cutoff."""
    if as_of is None:
        return True
    cutoff = as_of.astimezone(UTC) if as_of.tzinfo is not None else as_of.replace(tzinfo=UTC)
    accepted = _parse_iso_timestamp(item.get("accepted_at"))
    if accepted is not None:
        return accepted <= cutoff
    filing_date = str(item.get("filing_date") or "")
    return not filing_date or filing_date <= cutoff.date().isoformat()


def _financial_freshness(anchor_basis: str, annual_report_date: str | None, interim: dict, subsequent: list[dict], as_of: datetime) -> dict:
    """Assess whether newer material financial information post-dates the numeric anchor.

    Detects a later earnings release (8-K/6-K Item 2.02) than the structured statement anchor and marks
    the anchor as potentially stale, so the report discloses the gap instead of presenting the older
    period as current. The release is parsed separately; this function only classifies freshness.
    """
    anchor_period = None
    if str(anchor_basis).startswith("ttm") and (interim or {}).get("ttm"):
        anchor_period = (interim.get("ttm") or {}).get("period_end")
    anchor_period = anchor_period or annual_report_date
    earnings_releases = []
    for item in subsequent or []:
        items = str(item.get("items") or "")
        if "2.02" in items and _subsequent_item_available(item, as_of):
            earnings_releases.append(item)
    status = "current_within_anchor"
    latest_release = None
    anchor_may_understate = False
    same_release_structured = False
    if earnings_releases:
        latest_release = max(earnings_releases, key=lambda r: str(r.get("filing_date") or ""))
        release_date = str(latest_release.get("filing_date") or "")
        interim_filing = (interim or {}).get("filing") or {}
        # A 6-K earnings release already parsed by the structured interim path incorporates its own period.
        same_release_structured = bool(
            interim_filing.get("accession") and interim_filing.get("accession") == latest_release.get("accession") and (interim or {}).get("available") and (interim or {}).get("ttm_supersedes_annual")
        )
        # Structured anchor updates via 10-Q/6-K are reflected in the TTM bridge; a bare 8-K earnings
        # release after the last structured interim means the numeric anchor likely predates it.
        structured_after = same_release_structured or any(
            str(i.get("form")) in {"10-Q", "6-K"} and str(i.get("filing_date") or "") > release_date and _subsequent_item_available(i, as_of) for i in (subsequent or [])
        )
        if anchor_period and release_date > str(anchor_period) and not structured_after:
            anchor_may_understate = True
            status = "newer_earnings_release_not_fully_incorporated"
    return {
        "anchor_period_end": anchor_period,
        "latest_earnings_release": {
            "filing_date": (latest_release or {}).get("filing_date"),
            "form": (latest_release or {}).get("form"),
            "accession": (latest_release or {}).get("accession"),
            "document": (latest_release or {}).get("document"),
        }
        if latest_release
        else None,
        "release": latest_release,
        "release_incorporated_in_structured_interim": same_release_structured,
        "anchor_may_understate_most_recent_period": anchor_may_understate,
        "status": status,
        "note": (
            "A newer earnings release post-dates the numeric statement anchor; its structured figures are not yet parsed, "
            "so recent-quarter results may be under-represented. Latest released period should be reviewed before relying on the anchor."
            if anchor_may_understate
            else "Numeric anchor reflects the latest structured statements or is not superseded by a newer release."
        ),
    }


def _sec_period_record(facts: dict, metric: str, *, min_days: int, max_days: int, as_of: datetime, end_near: date | None = None, end_before: date | None = None) -> dict | None:
    # Keep the same taxonomy concept across the annual+YTD TTM bridge: use METRIC_TAGS
    # preference order rather than lexicographic tag order. Mixing us-gaap:NetIncomeLoss with
    # us-gaap:ProfitLoss (which differ by non-controlling interests) corrupts the bridge.
    for taxonomy, tag in METRIC_TAGS.get(metric, []):
        best = None
        for record in _raw_fact_records(facts, taxonomy, tag, "USD"):
            if record.get("form") != "10-Q" or not record.get("start") or not record.get("end"):
                continue
            try:
                filed = date.fromisoformat(str(record["filed"]))
                end = date.fromisoformat(str(record["end"]))
                start = date.fromisoformat(str(record["start"]))
            except ValueError:
                continue
            if filed > as_of.date() or end > as_of.date():
                continue
            days = (end - start).days
            if not min_days <= days <= max_days:
                continue
            if end_near is not None and abs((end - end_near).days) > 45:
                continue
            if end_before is not None and end <= end_before:
                continue
            key = (end, filed)
            if best is None or key > best[0]:
                best = (key, record, days, start, end, filed)
        if best is not None:
            _, record, days, start, end, filed = best
            return {"value": _to_millions(record, "USD", "flow"), "start": start, "end": end, "days": days, "filed": filed, "tag": tag, "taxonomy": taxonomy, "unit": "USD"}
    return None


def _bridge_periods_comparable(cur: dict, prev: dict, *, current_end: date | None = None, prior_end: date | None = None) -> tuple[bool, str]:
    """Fail-closed comparability for one annual+YTD bridge pair.

    Both YTD records must use the same taxonomy concept (definition/scope and the
    USD unit enforced by ``_sec_period_record``) and aligned fiscal periods: starts
    and ends separated by one year (358-373 days, allowing leap/52-53-week shifts
    of a few days), durations within 10 days, and ends aligned to the revenue-derived
    bridge windows. A Feb-Jul current period against a Jan-Jun prior period, or a
    different tag on either side, is not comparable and must not bridge.
    """
    if cur.get("tag") != prev.get("tag") or cur.get("taxonomy") != prev.get("taxonomy"):
        return False, f"definition_mismatch:{cur.get('taxonomy')}:{cur.get('tag')}_vs_{prev.get('taxonomy')}:{prev.get('tag')}"
    start_delta = (cur["start"] - prev["start"]).days
    end_delta = (cur["end"] - prev["end"]).days
    if not 358 <= start_delta <= 373 or not 358 <= end_delta <= 373:
        return False, f"fiscal_alignment_mismatch:start_delta={start_delta}d:end_delta={end_delta}d"
    if abs(int(cur["days"]) - int(prev["days"])) > 10:
        return False, f"duration_mismatch:{cur['days']}d_vs_{prev['days']}d"
    if current_end is not None and abs((cur["end"] - current_end).days) > 10:
        return False, f"current_period_mismatch_vs_bridge_window:{cur['end'].isoformat()}!=:{current_end.isoformat()}"
    if prior_end is not None and abs((prev["end"] - prior_end).days) > 10:
        return False, f"prior_period_mismatch_vs_bridge_window:{prev['end'].isoformat()}!=:{prior_end.isoformat()}"
    return True, ""


def _sec_interim_ttm(facts: dict, actuals: dict, annual_report_date: str | None, as_of: datetime, reporting_currency: str) -> dict:
    """Build latest 10-Q quarter/YTD and annual+YTD bridge TTM from SEC companyfacts (no FMP dependency)."""
    status: dict = {"available": False, "source": "SEC companyfacts 10-Q bridge", "quarter_count": None, "latest_quarter": None, "ttm": None, "reconciliation": []}
    if reporting_currency.upper() != "USD":
        status["reason"] = "SEC 10-Q XBRL bridge implemented for USD reporters; foreign private issuer uses 20-F/6-K evidence path"
        return status
    if not annual_report_date:
        status["reason"] = "annual report date unavailable"
        return status
    annual_end = date.fromisoformat(str(annual_report_date))
    # Latest quarterly or YTD current-year record must be after the annual period end.
    ytd = _sec_period_record(facts, "revenue", min_days=60, max_days=300, as_of=as_of, end_before=annual_end)
    if ytd is None:
        status["reason"] = "no 10-Q revenue record after latest annual period"
        return status
    current_end, current_days = ytd["end"], ytd["days"]
    prior_end = date(current_end.year - 1, current_end.month, min(current_end.day, 28))
    prior_ytd = _sec_period_record(facts, "revenue", min_days=max(30, current_days - 35), max_days=current_days + 35, as_of=as_of, end_near=prior_end)
    if prior_ytd is None:
        status["reason"] = "prior-year comparative 10-Q YTD record unavailable for annual+YTD TTM bridge"
        status["latest_ytd"] = {"period_end": current_end.isoformat(), "days": current_days, "revenue_m": ytd["value"]}
        return status
    _gate_ok, _gate_reason = _bridge_periods_comparable(ytd, prior_ytd, current_end=current_end, prior_end=prior_end)
    if not _gate_ok:
        status["reason"] = f"prior-year comparative 10-Q YTD period not comparable for annual+YTD TTM bridge: {_gate_reason}"
        status["latest_ytd"] = {"period_end": current_end.isoformat(), "days": current_days, "revenue_m": ytd["value"]}
        status["bridge_gate"] = {
            "status": "not_comparable",
            "reason": _gate_reason,
            "ytd_current_period": {"start": ytd["start"].isoformat(), "end": ytd["end"].isoformat(), "days": ytd["days"], "tag": ytd["tag"]},
            "ytd_prior_period": {"start": prior_ytd["start"].isoformat(), "end": prior_ytd["end"].isoformat(), "days": prior_ytd["days"], "tag": prior_ytd["tag"]},
        }
        return status
    ttm_metrics = {}
    reconciliation = []
    bridge_inputs: dict = {}
    # Income flows plus recurring cash-flow/reinvestment flows (OCF, D&A, SBC, capex) so the
    # TTM anchor does not mix TTM earnings with stale annual cash flows. Capex bridges on the
    # tangible PP&E component (matched to the PaymentsToAcquire... YTD tags); the intangible
    # component bridges separately and is only added when both sides bridge.
    bridge_metrics = (
        "revenue",
        "operating_income",
        "net_income",
        "pretax_income",
        "income_tax_expense",
        "cash_taxes_paid",
        "operating_cash_flow",
        "depreciation_amortization",
        "sbc",
        "capex",
        "capex_intangible",
    )
    for metric in bridge_metrics:
        cur = _sec_period_record(facts, metric, min_days=max(30, current_days - 35), max_days=current_days + 35, as_of=as_of, end_near=current_end)
        prev = _sec_period_record(facts, metric, min_days=max(30, current_days - 35), max_days=current_days + 35, as_of=as_of, end_near=prior_end)
        annual_value = actuals.get(metric)
        annual_basis = "annual_anchor_actuals"
        definition_reason = ""
        if metric == "capex":
            if actuals.get("capex_tangible") is not None:
                annual_value = actuals.get("capex_tangible")
                annual_basis = "capex_tangible_component_matched_to_payments_tag"
            else:
                # The YTD payments tag is tangible PP&E scope; an undecomposed annual
                # capex total may include intangible/software scope. Fail closed
                # rather than mixing definitions in the bridge.
                annual_basis = "capex_reported_basis_undecomposed"
                definition_reason = "annual_capex_definition_undecomposed_vs_tangible_ytd_tag"
        comparable = True
        comparable_reason = definition_reason
        if cur is not None and prev is not None and not definition_reason:
            comparable, comparable_reason = _bridge_periods_comparable(cur, prev, current_end=current_end, prior_end=prior_end)
        if cur is None or prev is None or annual_value is None or not comparable:
            ttm_metrics[f"{metric}_m"] = None
            bridge_inputs[metric] = {
                "status": "not_bridged",
                "reason": comparable_reason or "missing_annual_or_ytd_record",
                "annual_m": annual_value,
                "annual_basis": annual_basis,
                "ytd_current_m": cur["value"] if cur else None,
                "ytd_prior_m": prev["value"] if prev else None,
                "ytd_current_period": (
                    {"start": cur["start"].isoformat(), "end": cur["end"].isoformat(), "days": cur["days"], "tag": cur["tag"], "taxonomy": cur.get("taxonomy"), "unit": cur.get("unit"), "filed": cur["filed"].isoformat()}
                    if cur
                    else None
                ),
                "ytd_prior_period": (
                    {"start": prev["start"].isoformat(), "end": prev["end"].isoformat(), "days": prev["days"], "tag": prev["tag"], "taxonomy": prev.get("taxonomy"), "unit": prev.get("unit"), "filed": prev["filed"].isoformat()}
                    if prev
                    else None
                ),
            }
            continue
        ttm_value = float(annual_value) + float(cur["value"]) - float(prev["value"])
        ttm_metrics[f"{metric}_m"] = ttm_value
        bridge_inputs[metric] = {
            "status": "bridged",
            "annual_m": float(annual_value),
            "annual_basis": annual_basis,
            "ytd_current_m": float(cur["value"]),
            "ytd_prior_m": float(prev["value"]),
            "ttm_m": ttm_value,
            "ytd_current_period": {"start": cur["start"].isoformat(), "end": cur["end"].isoformat(), "days": cur["days"], "tag": cur["tag"], "taxonomy": cur.get("taxonomy"), "unit": cur.get("unit"), "filed": cur["filed"].isoformat()},
            "ytd_prior_period": {"start": prev["start"].isoformat(), "end": prev["end"].isoformat(), "days": prev["days"], "tag": prev["tag"], "taxonomy": prev.get("taxonomy"), "unit": prev.get("unit"), "filed": prev["filed"].isoformat()},
        }
        if metric in {"revenue", "operating_income", "net_income", "operating_cash_flow"}:
            diff = (ttm_value - float(annual_value)) / abs(float(annual_value)) if annual_value else None
            reconciliation.append({"metric": metric, "annual_anchor_m": annual_value, "ttm_m": ttm_value, "relative_difference": diff, "ytd_current_m": cur["value"], "ytd_prior_m": prev["value"]})
    tangible_ttm = ttm_metrics.get("capex_m")
    intangible_ttm = ttm_metrics.get("capex_intangible_m")
    if tangible_ttm is not None:
        ttm_metrics["capex_tangible_m"] = tangible_ttm
        if intangible_ttm is not None:
            ttm_metrics["capex_m"] = float(tangible_ttm) + float(intangible_ttm)
            ttm_metrics["capex_basis"] = "tangible_ttm_plus_intangible_ttm_matched_definitions"
        elif actuals.get("capex_intangible") is not None and float(actuals.get("capex_intangible") or 0.0) != 0.0:
            # The annual total capex anchor includes a nonzero intangible component
            # that could not be bridged. Fail closed for total capex: a tangible-only
            # TTM must never overwrite the decomposed annual total. The tangible TTM
            # remains recorded informationally in capex_tangible_m/bridge_inputs.
            ttm_metrics["capex_m"] = None
            ttm_metrics["capex_basis"] = "tangible_ttm_only_material_intangible_not_bridged_fail_closed"
            if isinstance(bridge_inputs.get("capex"), dict):
                bridge_inputs["capex"]["total_status"] = "not_bridged"
                bridge_inputs["capex"]["total_reason"] = "material_intangible_component_not_bridged"
                bridge_inputs["capex"]["annual_intangible_m"] = float(actuals.get("capex_intangible") or 0.0)
        else:
            ttm_metrics["capex_m"] = tangible_ttm
            ttm_metrics["capex_basis"] = "tangible_ttm_only_no_intangible_component_in_annual_anchor"
    ttm_metrics["bridge_inputs"] = bridge_inputs
    if not ttm_metrics.get("revenue_m"):
        status["reason"] = "10-Q annual+YTD bridge incomplete"
        return status
    ttm_metrics["period_start"] = f"TTM ending {current_end.isoformat()}"
    ttm_metrics["period_end"] = current_end.isoformat()
    ttm_metrics["bridge_formula"] = "latest annual FY value + current-year YTD 10-Q - prior-year YTD 10-Q"
    latest_q = _sec_period_record(facts, "revenue", min_days=60, max_days=120, as_of=as_of, end_near=current_end) or _sec_period_record(
        facts, "revenue", min_days=60, max_days=120, as_of=as_of, end_before=annual_end
    )
    status.update(
        {
            "available": True,
            "latest_ytd": {"period_end": current_end.isoformat(), "days": current_days, "revenue_m": ytd["value"]},
            "latest_quarter": {"date": latest_q["end"].isoformat() if latest_q else None, "revenue_m": latest_q["value"] if latest_q else None, "days": latest_q["days"] if latest_q else None},
            "ttm": ttm_metrics,
            "bridge_inputs": bridge_inputs,
            "reconciliation": reconciliation,
            "ttm_supersedes_annual": True,
            "ttm_days_after_annual": (current_end - annual_end).days,
            "note": "SEC 10-Q annual+YTD bridge used because FMP quarterly statements were unavailable/restricted; quarterly standalone YoY may be incomplete but TTM income anchors and balance-sheet facts are updated from latest 10-Q.",
        }
    )
    return status


def _parse_6k_number(token: str) -> float | None:
    return parse_number_text(token, require_digit=True)


def _row_values(raw_values: list[str], expected: int) -> list[float] | None:
    values: list[float] = []
    for raw in raw_values:
        negative = raw.startswith("(")
        number = _parse_6k_number(raw.strip("()"))
        if number is None:
            return None
        values.append(-number if negative else number)
    return values if len(values) == expected else None


def _extract_6k_row(text: str, patterns: list[str], *, annual_end: date | None = None, filing_date: date | None = None) -> dict | None:
    """Extract a four-column income statement row and map current/prior quarter and YTD values."""
    for pattern in patterns:
        for match in re.finditer(
            pattern + r"\s+(?:\([\d,\.]+\)|[\d][\d,\.]*)\s+(?:\([\d,\.]+\)|[\d][\d,\.]*)\s+(?:\([\d,\.]+\)|[\d][\d,\.]*)\s+(?:\([\d,\.]+\)|[\d][\d,\.]*)", text, flags=re.IGNORECASE
        ):
            raw_values = re.findall(r"\([\d,\.]+\)|[\d][\d,\.]*", match.group(0))[-4:]
            if len(raw_values) != 4:
                continue
            values = _row_values(raw_values, 4)
            if values is None:
                continue
            before = text[max(0, match.start() - 4500) : match.start()]
            years = re.findall(r"\b20\d{2}\b", before)
            if len(years) < 4:
                continue
            years4 = years[-4:]
            max_year = max(years4)
            is_ytd = bool(re.search(r"nine months|9m\b|six months|6m\b", before, flags=re.IGNORECASE))
            is_annual = bool(re.search(r"twelve months|12 months|12m\b|fiscal\s+year(?:\s+ended)?|years?\s+ended", before, flags=re.IGNORECASE)) and not is_ytd
            quarter_headers = re.findall(r"\b([1-4])Q(\d{2})\b", before[-1200:])
            if len(quarter_headers) >= 2:
                q1 = int(quarter_headers[0][1]) * 4 + int(quarter_headers[0][0])
                q2 = int(quarter_headers[1][1]) * 4 + int(quarter_headers[1][0])
                if q1 >= q2:
                    current_q, prior_q = 0, 1
                else:
                    current_q, prior_q = 1, 0
                current_ytd = 2 if (is_ytd or is_annual) else None
                prior_ytd = 3 if (is_ytd or is_annual) else None
            elif years4[0] == max_year and years4[1] != max_year:
                current_q, prior_q, current_ytd, prior_ytd = 0, 1, 2, 3
            else:
                prior_q, current_q, prior_ytd, current_ytd = 0, 1, 2, 3
            current_q_value = values[current_q]
            prior_q_value = values[prior_q]
            current_ytd_value = values[current_ytd] if (is_ytd or is_annual) else None
            prior_ytd_value = values[prior_ytd] if (is_ytd or is_annual) else None
            if current_q_value <= 0 or prior_q_value <= 0:
                continue
            if (is_ytd or is_annual) and (current_ytd_value is None or prior_ytd_value is None or current_ytd_value <= 0 or prior_ytd_value <= 0):
                continue
            header = _release_header_context(text, match.start(), annual_end, filing_date)
            return {
                "values": values,
                "current_q": current_q_value,
                "prior_q": prior_q_value,
                "current_ytd": current_ytd_value,
                "prior_ytd": prior_ytd_value,
                "has_ytd": is_ytd or is_annual,
                "is_annual_full_year": is_annual,
                "match": match.group(0),
                "match_start": match.start(),
                **header,
            }
    return None


def _extract_quarter_pair(text: str, patterns: list[str], *, annual_end: date | None = None, filing_date: date | None = None) -> dict | None:
    """Extract a two-column current/prior-year row and bind it to its own statement header."""
    for pattern in patterns:
        for match in re.finditer(pattern + r"\s+(?:\([\d,\.]+\)|[\d][\d,\.]*)\s+(?:\([\d,\.]+\)|[\d][\d,\.]*)", text, flags=re.IGNORECASE):
            # A third adjacent number means this is a four-column statement handled by _extract_6k_row;
            # do not silently treat its first two columns as a standalone quarterly pair.
            if re.match(r"\s+(?:\([\d,\.]+\)|[\d][\d,\.]*)", text[match.end() : match.end() + 40]):
                continue
            raw_values = re.findall(r"\([\d,\.]+\)|[\d][\d,\.]*", match.group(0))[-2:]
            if len(raw_values) != 2:
                continue
            values = _row_values(raw_values, 2)
            if values is None:
                continue
            before = text[max(0, match.start() - 2000) : match.start()]
            years = re.findall(r"\b20\d{2}\b", before)
            if len(years) < 2 or years[-1] == years[-2]:
                continue
            max_year = max(years[-2:])
            if years[-2] == max_year:
                current_q, prior_q = values[0], values[1]
            else:
                current_q, prior_q = values[1], values[0]
            if current_q <= 0 or prior_q <= 0:
                continue
            header = _release_header_context(text, match.start(), annual_end, filing_date)
            return {
                "values": values,
                "current_q": current_q,
                "prior_q": prior_q,
                "current_ytd": None,
                "prior_ytd": None,
                "has_ytd": False,
                "match": match.group(0),
                "match_start": match.start(),
                **header,
            }
    return None


def _filing_html_document_names(
    http: CachedHttpClient,
    cik: str,
    accession: str,
    *,
    preferred_terms: tuple[str, ...],
    max_documents: int = 6,
) -> tuple[list[str], str]:
    """Return candidate HTML document names for a filing, best-preference first."""
    acc = str(accession).replace("-", "")
    base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc}/"
    try:
        index_resp = http.get(base + "index.json", headers={"Accept": "application/json"})
        if getattr(index_resp, "status", 200) != 200:
            return [], base
        items = index_resp.json().get("directory", {}).get("item", [])
    except (ProviderError, ValidationError, ValueError, KeyError, OSError, AttributeError):
        return [], base
    names = [item["name"] for item in items if str(item.get("name", "")).lower().endswith((".htm", ".html")) and "index" not in str(item.get("name", "")).lower()]
    names.sort(key=lambda name: (0 if any(term in name.lower() for term in preferred_terms) else 1, len(name)))
    return names[:max_documents], base


def _release_period_end(text: str, annual_end: date, filing_date: date) -> date | None:
    """Identify the statement period end from an earnings release without using the filing/event date."""
    candidates: list[date] = []
    header_patterns = (
        (r"(?:three|six|nine|twelve)\s+months?\s+ended\s+([A-Z][a-z]{2,8}\.?\s+\d{1,2},\s+20\d{2})", ("%b %d, %Y", "%B %d, %Y")),
        (r"(?:three|six|nine|twelve)\s+months?\s+ended\s+(\d{1,2}\s+[A-Z][a-z]{2,8}\.?\s+20\d{2})", ("%d %b %Y", "%d %B %Y")),
        (r"(?:quarter|period|fiscal\s+year)\s+ended\s+([A-Z][a-z]{2,8}\.?\s+\d{1,2},\s+20\d{2})", ("%b %d, %Y", "%B %d, %Y")),
    )
    for pattern, formats in header_patterns:
        for value in re.findall(pattern, text, flags=re.IGNORECASE):
            value = re.sub(r"\bSept\b", "Sep", value.replace(".", ""), flags=re.IGNORECASE)
            for fmt in formats:
                try:
                    parsed = datetime.strptime(value, fmt).date()
                except ValueError:
                    continue
                if annual_end < parsed <= filing_date:
                    candidates.append(parsed)
                break
    return max(candidates) if candidates else None


RELEASE_ROW_HEADER_WINDOW = 1800
RELEASE_STATEMENT_UNIT_WINDOW = 3000
RELEASE_UNIT_SCALES = {"thousand": 0.001, "million": 1.0, "billion": 1000.0}
_RELEASE_HEADER_ANCHOR = re.compile(
    r"(?P<duration>three|six|nine|twelve|3|6|9|12)[\s-]*months?\s+ended"
    r"|(?P<quarter>quarter\s+ended)"
    r"|(?P<annual>years?\s+ended|fiscal\s+year(?:\s+ended)?|full\s+year)"
    r"|(?P<bare_years>\b(?:19|20)\d{2}\b\s+\b(?:19|20)\d{2}\b)",
    re.IGNORECASE,
)
_RELEASE_DURATION_BY_TOKEN = {"three": "quarter", "3": "quarter", "six": "ytd", "6": "ytd", "nine": "ytd", "9": "ytd", "twelve": "annual", "12": "annual"}


def _release_header_context(text: str, position: int, annual_end: date | None = None, filing_date: date | None = None) -> dict:
    """Bind a matched statement row to its own column-header duration and statement period end.

    Only the statement headers immediately preceding the row are inspected, so duration cues
    elsewhere in the document (e.g. a headline mentioning the first quarter) cannot classify
    the row. Bare-year column pairs carry no duration and are reported as ``unknown`` so the
    caller refuses a statement that could be annual.
    """
    window = text[max(0, position - RELEASE_ROW_HEADER_WINDOW) : position]
    anchors = list(_RELEASE_HEADER_ANCHOR.finditer(window))
    period_end = _release_period_end(window, annual_end, filing_date) if annual_end is not None and filing_date is not None else None
    durations = []
    for anchor in anchors:
        groups = anchor.groupdict()
        if groups.get("duration"):
            durations.append(_RELEASE_DURATION_BY_TOKEN[groups["duration"].lower()])
        elif groups.get("quarter"):
            durations.append("quarter")
        elif groups.get("annual"):
            durations.append("annual")
        else:
            durations.append("unknown")
    return {"duration": durations[-1] if durations else "unknown", "period_end": period_end, "header_durations": durations}


def _release_unit_multiplier(text: str, position: int | None = None) -> tuple[float | None, str | None, bool]:
    """Return (scale to millions, unit label, statement_local) for a statement-local unit marker.

    Only a marker within a bounded window immediately before the matched statement row is
    accepted; a document-wide marker (e.g. in a different exhibit) is not statement-local and
    returns ``scale=None`` with ``statement_local=False``. Conflicting units inside the window
    also return ``scale=None`` but with ``statement_local=True`` (ambiguous). The caller must
    refuse the numeric bridge in both cases instead of assuming millions.
    """
    end = position if position is not None else len(text)
    window = text[max(0, end - RELEASE_STATEMENT_UNIT_WINDOW) : end]
    unit_pattern = r"(?:\b(?:in|dkk|usd|eur|gbp|jpy|ntd|chf|cad|aud|cny|rmb|sek|nok|inr|brl|mxn|krw|hkd|sgd)\s+|[€£$]\s*)(thousand|million|billion)s?\b"
    markers = list(re.finditer(unit_pattern, window, flags=re.IGNORECASE))
    if not markers:
        return None, None, False
    units = {marker.group(1).lower() for marker in markers}
    if len(units) != 1:
        return None, None, True
    unit = units.pop()
    return RELEASE_UNIT_SCALES[unit], f"{unit}s", True


def _foreign_6k_interim(  # pylint: disable=too-many-nested-blocks,too-many-locals
    sec: SecEdgarClient, http: CachedHttpClient, cik: str, annual: dict, actuals: dict, as_of: datetime, reporting_currency: str
) -> dict:
    """Search post-annual 6-K exhibits (issuer IR releases/quarterly reports) for interim income statements."""
    result: dict = {"available": False, "source": "issuer 6-K exhibit financial statements", "latest_quarter": None, "ttm": None, "reconciliation": [], "searched_filings": 0}
    try:
        submissions, _ = sec.fetch_submissions(cik)
        snapshot = SecCompanySnapshot({"cik": cik, "submissions": submissions})
        annual_date = date.fromisoformat(str(annual.get("report_date")))
        filings = [f for f in snapshot.filings if f.form == "6-K" and f.filing_date > annual_date and f.accepted_at <= as_of]
        filings.sort(key=lambda f: (f.filing_date, f.accepted_at), reverse=True)
        candidates = filings[:30]
        for filing in candidates:
            result["searched_filings"] += 1
            # Prefer financial statements/quarterly reports/press releases, then other HTML exhibits.
            doc_names, base = _filing_html_document_names(
                http,
                cik,
                filing.accession,
                preferred_terms=("financial", "quarter", "press", "report", "result"),
            )
            for doc_name in doc_names:
                try:
                    raw, resp = sec.fetch_filing_document(cik, filing.accession, doc_name)
                except (ProviderError, ValidationError, ValueError, KeyError, OSError):
                    continue
                text = _filing_text(raw)
                if not any(term in text.lower() for term in ("net sales", "operating profit", "income from operations", "net profit")):
                    continue
                revenue = _extract_6k_row(text, [r"Total net sales", r"(?<!Adjusted )(?<!Total )Net sales", r"Total net revenue", r"(?<!Adjusted )(?<!Total )Net revenue"])
                operating = _extract_6k_row(text, [r"Income from operations", r"(?<!Adjusted )Operating profit(?:\s*\(EBIT\))?"])
                net_income = _extract_6k_row(text, [r"(?<!Adjusted )Net income", r"(?<!Adjusted )NET PROFIT"])
                if not (revenue and operating and net_income):
                    continue
                # Find period end date from filing text; prefer a date in the trailing period statement.
                period_end = None
                for date_pattern, fmt in (
                    (r"(?:ended|to|period\s+[^.]{0,40}?to)\s+([A-Z][a-z]{2,8}\s+\d{1,2},\s+20\d{2})", "%b %d, %Y"),
                    (r"(?:ended|to|period\s+[^.]{0,40}?to)\s+(\d{1,2}\s+[A-Z][a-z]+\s+20\d{2})", "%d %B %Y"),
                ):
                    matches = re.findall(date_pattern, text, flags=re.IGNORECASE)
                    for value in matches:
                        try:
                            parsed = datetime.strptime(value, fmt).date()
                        except ValueError:
                            continue
                        if annual_date < parsed <= filing.filing_date and (period_end is None or parsed > period_end):
                            period_end = parsed
                if filing.report_date and filing.report_date > annual_date:
                    period_end = filing.report_date
                period_end = period_end or filing.report_date or filing.filing_date
                if period_end <= annual_date:
                    continue
                latest_quarter = {
                    "date": period_end.isoformat(),
                    "revenue_m": revenue["current_q"],
                    "operating_income_m": operating["current_q"],
                    "net_income_m": net_income["current_q"],
                    "prior_year_revenue_m": revenue["prior_q"],
                    "prior_year_operating_income_m": operating["prior_q"],
                    "prior_year_net_income_m": net_income["prior_q"],
                    "revenue_yoy": ((revenue["current_q"] - revenue["prior_q"]) / abs(revenue["prior_q"])) if revenue["prior_q"] else None,
                    "operating_income_yoy": ((operating["current_q"] - operating["prior_q"]) / abs(operating["prior_q"])) if operating["prior_q"] else None,
                }
                ttm = None
                if (
                    revenue.get("current_ytd") is not None
                    and revenue.get("prior_ytd") is not None
                    and operating.get("current_ytd") is not None
                    and actuals.get("revenue") is not None
                    and actuals.get("operating_income") is not None
                ):
                    ttm = {
                        "revenue_m": float(actuals["revenue"]) + float(revenue["current_ytd"]) - float(revenue["prior_ytd"]),
                        "operating_income_m": float(actuals["operating_income"]) + float(operating["current_ytd"]) - float(operating["prior_ytd"]),
                        "net_income_m": (
                            float(actuals["net_income"]) + float(net_income["current_ytd"]) - float(net_income["prior_ytd"])
                            if actuals.get("net_income") is not None and net_income.get("current_ytd") is not None and net_income.get("prior_ytd") is not None
                            else None
                        ),
                        "period_end": period_end.isoformat(),
                        "bridge_formula": "latest annual FY value + current-year YTD 6-K - prior-year YTD 6-K",
                        "ytd_current": {"revenue_m": revenue["current_ytd"], "operating_income_m": operating["current_ytd"], "net_income_m": net_income["current_ytd"]},
                        "ytd_prior": {"revenue_m": revenue["prior_ytd"], "operating_income_m": operating["prior_ytd"], "net_income_m": net_income["prior_ytd"]},
                    }
                reconciliation = []
                if ttm:
                    for field, ttm_key in (("revenue", "revenue_m"), ("operating_income", "operating_income_m"), ("net_income", "net_income_m")):
                        if actuals.get(field) is not None and ttm.get(ttm_key) is not None:
                            reconciliation.append(
                                {
                                    "metric": field,
                                    "annual_anchor_m": actuals[field],
                                    "ttm_m": ttm[ttm_key],
                                    "relative_difference": (ttm[ttm_key] - float(actuals[field])) / abs(float(actuals[field])) if actuals[field] else None,
                                }
                            )
                return {
                    "available": True,
                    "source": "issuer 6-K exhibit financial statements",
                    "latest_quarter": latest_quarter,
                    "ttm": ttm,
                    "reconciliation": reconciliation,
                    "ttm_supersedes_annual": bool(ttm),
                    "ttm_days_after_annual": (period_end - annual_date).days,
                    "filing": {
                        "form": filing.form,
                        "filing_date": filing.filing_date.isoformat(),
                        "accession": filing.accession,
                        "document": doc_name,
                        "source_url": base + doc_name,
                        "retrieved_at": (resp.retrieved_at.isoformat().replace("+00:00", "Z") if hasattr(getattr(resp, "retrieved_at", ""), "isoformat") else str(getattr(resp, "retrieved_at", ""))),
                    },
                    "searched_filings": result["searched_filings"],
                    "currency": reporting_currency,
                    "units": f"{reporting_currency}_m",
                    "note": "Issuer 6-K exhibit (IR release/quarterly report) parsed deterministically for latest quarter and annual+YTD TTM bridge; full balance-sheet/cash-flow interim reconciliation remains limited to disclosed tables.",
                }
    except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    return result


def _parse_earnings_release_bridge(  # pylint: disable=too-many-locals,too-many-branches,too-many-statements,too-many-return-statements
    sec: SecEdgarClient,
    http: CachedHttpClient,
    cik: str,
    release_filing: dict,
    annual: dict,
    actuals: dict,
    as_of: datetime,
    reporting_currency: str,
) -> dict:
    """Parse a post-anchor 8-K/6-K Item 2.02 release into an unaudited preliminary TTM bridge.

    The bridge uses the same annual+YTD arithmetic as the structured interim paths:
    latest audited annual FY + current-year YTD release figures - prior-year YTD release figures.
    When only a two-column quarterly statement is available, a quarter delta is accepted only if
    the row's own headers identify a quarterly duration and the period end is the first quarter
    after the annual anchor. A numeric bridge requires a statement-local unit marker (absence or
    conflicting units refuse the bridge rather than assuming millions), and each row is bound to
    the period end in its own column headers; bare-year annual-looking statements are refused as
    ``periodicity_ambiguous``. Figures are never fabricated: an unidentifiable statement, unit or
    period returns ``available=False``.
    """
    result: dict = {
        "available": False,
        "source": EARNINGS_RELEASE_SOURCE,
        "latest_quarter": None,
        "ttm": None,
        "reconciliation": [],
        "material_discrepancy": False,
        "material_metrics": [],
        "requires_review": False,
        "unaudited": True,
        "preliminary": True,
        "currency": reporting_currency,
        "units": f"{reporting_currency}_m",
        "searched_documents": [],
        "ttm_supersedes_annual": False,
        "unit_statement_local": False,
        "unit_ambiguous": False,
        "units_assumed_millions": False,
        "fiscal_calendars": [],
    }
    accepted = _parse_iso_timestamp(release_filing.get("accepted_at"))
    filing_date_text = str(release_filing.get("filing_date") or "")
    try:
        filing_date = date.fromisoformat(filing_date_text)
    except ValueError:
        filing_date = accepted.date() if accepted is not None else None
    if accepted is None:
        if filing_date is None:
            result["reason"] = "release filing date/accepted_at unavailable"
            return result
        accepted = datetime.combine(filing_date, datetime.max.time(), tzinfo=UTC)
    cutoff = as_of.astimezone(UTC) if as_of.tzinfo is not None else as_of.replace(tzinfo=UTC)
    if accepted > cutoff:
        result["reason"] = "release_not_yet_accepted_as_of"
        return result
    if filing_date is None:
        filing_date = accepted.date()
    try:
        annual_end = date.fromisoformat(str(annual.get("report_date")))
    except ValueError:
        result["reason"] = "annual anchor report_date unavailable"
        return result
    if annual_end >= cutoff.date():
        result["reason"] = "annual anchor is not before as_of"
        return result
    if actuals.get("revenue") is None or actuals.get("operating_income") is None:
        result["reason"] = "annual revenue/operating income anchor unavailable for the bridge"
        return result
    accession = str(release_filing.get("accession") or "")
    if not accession:
        result["reason"] = "release accession unavailable"
        return result
    primary_document = str(release_filing.get("primary_document") or release_filing.get("document") or "")
    doc_names, base = _filing_html_document_names(
        http,
        cik,
        accession,
        preferred_terms=("press", "release", "financial", "result", "earnings", "exhibit"),
        max_documents=8,
    )
    if primary_document.lower().endswith((".htm", ".html")):
        if primary_document in doc_names:
            doc_names.remove(primary_document)
        doc_names.insert(0, primary_document)
    if not doc_names:
        result["reason"] = "no HTML release document available"
        return result
    patterns = {
        "revenue": [
            r"Total net sales",
            r"Total revenues?",
            r"Total net revenue",
            r"(?<!Adjusted )(?<!Total )Net sales",
            r"(?<!Adjusted )(?<!Total )Net revenues?",
            r"(?<!Adjusted )(?<!Total )Revenues?",
        ],
        "operating_income": [r"Income from operations", r"Operating income(?: \(loss\))?", r"(?<!Adjusted )Operating profit(?: \(EBIT\))?"],
        "net_income": [
            r"Net income(?: \(loss\))?(?: attributable to (?:the Company|shareholders|stockholders|common stockholders|Parent|owners of the parent))?",
            r"(?<!Adjusted )NET PROFIT",
        ],
        "operating_cash_flow": [
            r"Net cash provided by operating activities",
            r"Cash provided by operating activities",
            r"Net cash from operating activities",
            r"Cash flows from operating activities",
            r"(?<!Adjusted )Operating cash flow",
        ],
    }
    rejection_reason = None
    for doc_name in doc_names:
        result["searched_documents"].append(doc_name)
        try:
            raw, response = sec.fetch_filing_document(cik, accession, doc_name)
        except (ProviderError, ValidationError, ValueError, KeyError, OSError, RuntimeError):
            # RuntimeError covers OfflineViolation (uncached document in an offline
            # replay): record/skip this optional preliminary source, never go live.
            continue
        text = _filing_text(raw)
        # Disclosed 52/53-week calendar metadata from the release text itself; this is
        # provenance only and never rewrites any bridged/reported numeric figure.
        try:
            release_calendars = extract_fiscal_calendars(text, source_url=base + doc_name, locator=doc_name)
        except Exception:  # pylint: disable=broad-exception-caught
            release_calendars = []
        if release_calendars:
            result["fiscal_calendars"] = release_calendars
        lowered = text.lower()
        if not any(term in lowered for term in ("net sales", "net revenue", "total revenue", "revenues", "operating income", "income from operations", "operating profit", "net income", "net profit")):
            continue
        rows: dict[str, dict] = {}
        for metric, metric_patterns in patterns.items():
            row = _extract_6k_row(text, metric_patterns, annual_end=annual_end, filing_date=filing_date)
            if row is not None and row.get("has_ytd"):
                rows[metric] = row
                continue
            pair = _extract_quarter_pair(text, metric_patterns, annual_end=annual_end, filing_date=filing_date)
            if pair is not None:
                rows[metric] = pair
        revenue = rows.get("revenue")
        operating = rows.get("operating_income")
        net_income = rows.get("net_income")
        if revenue is None or operating is None:
            continue
        # Bind the bridge to the duration of the matched row's own column headers. A bare-year
        # (possibly annual) statement or a document-level "first quarter" mention cannot classify it.
        if revenue.get("duration") == "ytd":
            use_ytd = True
            use_annual = False
        elif revenue.get("duration") == "quarter":
            use_ytd = False
            use_annual = False
        elif revenue.get("duration") == "annual" and bool(revenue.get("is_annual_full_year")) and "annual" in revenue.get("header_durations", []):
            # A fourth-quarter earnings release reports the full audited-equivalent fiscal year
            # directly ("Twelve Months Ended"); it replaces the prior-year annual anchor when
            # the reported period end is one fiscal year after the annual anchor.
            use_ytd = False
            use_annual = True
        else:
            rejection_reason = rejection_reason or "periodicity_ambiguous"
            continue
        income_rows = {"revenue": revenue, "operating_income": operating}
        if net_income is not None:
            income_rows["net_income"] = net_income
        expected_has_ytd = bool(use_ytd or use_annual)
        if any(row.get("duration") != revenue["duration"] or bool(row.get("has_ytd")) != expected_has_ytd for row in income_rows.values()):
            rejection_reason = rejection_reason or "periodicity_ambiguous"
            continue
        if use_ytd and "quarter" not in revenue.get("header_durations", []):
            # A four-column YTD row is only interpretable when its header identifies both the
            # quarter and YTD durations that the column mapping assumes.
            rejection_reason = rejection_reason or "periodicity_ambiguous"
            continue
        period_ends = {row.get("period_end") for row in income_rows.values()}
        if len(period_ends) != 1 or None in period_ends:
            rejection_reason = rejection_reason or "periodicity_ambiguous"
            continue
        period_end = period_ends.pop()
        if not annual_end < period_end <= cutoff.date():
            continue
        days_after_annual = (period_end - annual_end).days
        if use_annual and not 300 <= days_after_annual <= 400:
            continue
        if use_ytd and not 0 < days_after_annual <= 370:
            continue
        if not use_ytd and not use_annual and not 0 < days_after_annual <= 110:
            continue
        if use_ytd or use_annual:
            if revenue.get("current_ytd") is None or revenue.get("prior_ytd") is None or operating.get("current_ytd") is None or operating.get("prior_ytd") is None:
                continue
            if revenue["current_ytd"] < revenue["current_q"] or revenue["prior_ytd"] < revenue["prior_q"]:
                continue
        scale, unit_label, statement_local = _release_unit_multiplier(text, revenue.get("match_start"))
        if scale is None:
            result["unit_statement_local"] = statement_local
            result["unit_ambiguous"] = statement_local
            result["units_assumed_millions"] = statement_local
            rejection_reason = rejection_reason or ("unit_ambiguous" if statement_local else "unit_not_statement_local")
            continue
        share_patterns = [
            r"Shares used to compute diluted net income per share",
            r"Diluted weighted[- ]average shares(?: outstanding)?",
        ]
        share_row = _extract_6k_row(text, share_patterns, annual_end=annual_end, filing_date=filing_date)
        if share_row is not None and (share_row.get("duration") != revenue.get("duration") or share_row.get("period_end") != period_end):
            share_row = None
        latest_quarter_shares = float(share_row["current_q"]) * scale if share_row is not None and share_row.get("current_q") is not None and share_row.get("has_ytd") == expected_has_ytd else None
        annual_diluted_shares = float(share_row["current_ytd"]) * scale if share_row is not None and use_annual and share_row.get("current_ytd") is not None else None
        prior_year_diluted_shares = float(share_row["prior_ytd"]) * scale if share_row is not None and use_annual and share_row.get("prior_ytd") is not None else None
        if use_annual:
            ttm_revenue = float(revenue["current_ytd"]) * scale
            ttm_operating = float(operating["current_ytd"]) * scale
            ttm_net = float(net_income["current_ytd"]) * scale if net_income is not None and net_income.get("current_ytd") is not None else None
            bridge_formula = "full-year period reported directly in the earnings release (current and prior-year comparatives); unfinalised full-year results replace the prior annual anchor"
            ytd_current = {
                "revenue_m": float(revenue["current_ytd"]) * scale,
                "operating_income_m": float(operating["current_ytd"]) * scale,
                "net_income_m": float(net_income["current_ytd"]) * scale if net_income is not None and net_income.get("current_ytd") is not None else None,
            }
            ytd_prior = {
                "revenue_m": float(revenue["prior_ytd"]) * scale,
                "operating_income_m": float(operating["prior_ytd"]) * scale,
                "net_income_m": float(net_income["prior_ytd"]) * scale if net_income is not None and net_income.get("prior_ytd") is not None else None,
            }
            quarter_current = {
                "revenue_m": float(revenue["current_q"]) * scale,
                "operating_income_m": float(operating["current_q"]) * scale,
                "net_income_m": float(net_income["current_q"]) * scale if net_income is not None else None,
            }
            quarter_prior = {
                "revenue_m": float(revenue["prior_q"]) * scale,
                "operating_income_m": float(operating["prior_q"]) * scale,
                "net_income_m": float(net_income["prior_q"]) * scale if net_income is not None else None,
            }
        elif use_ytd:
            ttm_revenue = float(actuals["revenue"]) + float(revenue["current_ytd"]) * scale - float(revenue["prior_ytd"]) * scale
            ttm_operating = float(actuals["operating_income"]) + float(operating["current_ytd"]) * scale - float(operating["prior_ytd"]) * scale
            ttm_net = (
                float(actuals["net_income"]) + float(net_income["current_ytd"]) * scale - float(net_income["prior_ytd"]) * scale
                if actuals.get("net_income") is not None and net_income is not None and net_income.get("current_ytd") is not None and net_income.get("prior_ytd") is not None
                else None
            )
            bridge_formula = "latest annual FY value + current-year YTD earnings-release value - prior-year YTD earnings-release value"
            ytd_current = {
                "revenue_m": float(revenue["current_ytd"]) * scale,
                "operating_income_m": float(operating["current_ytd"]) * scale,
                "net_income_m": float(net_income["current_ytd"]) * scale if net_income is not None and net_income.get("current_ytd") is not None else None,
            }
            ytd_prior = {
                "revenue_m": float(revenue["prior_ytd"]) * scale,
                "operating_income_m": float(operating["prior_ytd"]) * scale,
                "net_income_m": float(net_income["prior_ytd"]) * scale if net_income is not None and net_income.get("prior_ytd") is not None else None,
            }
            quarter_current = None
            quarter_prior = None
        else:
            ttm_revenue = float(actuals["revenue"]) + float(revenue["current_q"]) * scale - float(revenue["prior_q"]) * scale
            ttm_operating = float(actuals["operating_income"]) + float(operating["current_q"]) * scale - float(operating["prior_q"]) * scale
            ttm_net = (
                float(actuals["net_income"]) + float(net_income["current_q"]) * scale - float(net_income["prior_q"]) * scale
                if actuals.get("net_income") is not None and net_income is not None
                else None
            )
            bridge_formula = "latest annual FY value + current-year first-quarter earnings-release value - prior-year first-quarter earnings-release value"
            ytd_current = None
            ytd_prior = None
            quarter_current = {
                "revenue_m": float(revenue["current_q"]) * scale,
                "operating_income_m": float(operating["current_q"]) * scale,
                "net_income_m": float(net_income["current_q"]) * scale if net_income is not None else None,
            }
            quarter_prior = {
                "revenue_m": float(revenue["prior_q"]) * scale,
                "operating_income_m": float(operating["prior_q"]) * scale,
                "net_income_m": float(net_income["prior_q"]) * scale if net_income is not None else None,
            }
        if ttm_revenue <= 0:
            continue
        latest_quarter = {
            "date": period_end.isoformat(),
            "revenue_m": float(revenue["current_q"]) * scale,
            "operating_income_m": float(operating["current_q"]) * scale,
            "net_income_m": float(net_income["current_q"]) * scale if net_income is not None else None,
            "prior_year_revenue_m": float(revenue["prior_q"]) * scale,
            "prior_year_operating_income_m": float(operating["prior_q"]) * scale,
            "prior_year_net_income_m": float(net_income["prior_q"]) * scale if net_income is not None else None,
            "revenue_yoy": _ratio(float(revenue["current_q"]) - float(revenue["prior_q"]), float(revenue["prior_q"])),
            "operating_income_yoy": _ratio(float(operating["current_q"]) - float(operating["prior_q"]), float(operating["prior_q"])),
            "diluted_shares_m": latest_quarter_shares,
        }
        reconciliation = []
        material_metrics = []
        for metric, ttm_value in (("revenue", ttm_revenue), ("operating_income", ttm_operating), ("net_income", ttm_net)):
            anchor_value = actuals.get(metric)
            if ttm_value is None:
                continue
            if use_annual:
                prior_comparative = (ytd_prior or {}).get(f"{metric}_m")
                yoy = (ttm_value - float(prior_comparative)) / abs(float(prior_comparative)) if prior_comparative else None
                row = {
                    "metric": metric,
                    "prior_year_comparative_m": float(prior_comparative) if prior_comparative is not None else None,
                    "current_full_year_m": ttm_value,
                    "relative_difference_vs_prior_year": yoy,
                    "comparison_basis": "release_prior_year_comparative",
                }
                reconciliation.append(row)
                continue
            if anchor_value is None:
                continue
            difference = (ttm_value - float(anchor_value)) / abs(float(anchor_value)) if anchor_value else None
            row = {"metric": metric, "annual_anchor_m": float(anchor_value), "ttm_m": ttm_value, "relative_difference": difference}
            if metric in {"revenue", "operating_income"} and difference is not None and abs(difference) > EARNINGS_RELEASE_MATERIALITY_THRESHOLD:
                material_metrics.append(metric)
            reconciliation.append(row)
        ttm = {
            "revenue_m": ttm_revenue,
            "operating_income_m": ttm_operating,
            "net_income_m": ttm_net,
            "period_start": f"TTM ending {period_end.isoformat()}",
            "period_end": period_end.isoformat(),
            "bridge_formula": bridge_formula,
            "ytd_current": ytd_current,
            "ytd_prior": ytd_prior,
            "quarter_current": quarter_current,
            "quarter_prior": quarter_prior,
            "diluted_shares_m": annual_diluted_shares,
        }
        share_count_bridge = (
            {
                "latest_quarter_diluted_shares_m": latest_quarter_shares,
                "annual_diluted_shares_m": annual_diluted_shares,
                "prior_year_diluted_shares_m": prior_year_diluted_shares,
                "period_end": period_end.isoformat(),
                "basis": "diluted_weighted_average",
                "source": "earnings_release_diluted_share_row",
            }
            if (latest_quarter_shares is not None or annual_diluted_shares is not None)
            else None
        )
        cash_flow = rows.get("operating_cash_flow")
        if cash_flow is not None and (cash_flow.get("duration") != revenue["duration"] or cash_flow.get("period_end") != period_end):
            # A cash-flow row from a different statement period cannot be bridged with this income statement.
            cash_flow = None
        ttm_operating_cash_flow = None
        if cash_flow is not None and cash_flow.get("has_ytd") == expected_has_ytd and actuals.get("operating_cash_flow") is not None:
            if use_annual and cash_flow.get("current_ytd") is not None:
                ttm_operating_cash_flow = float(cash_flow["current_ytd"]) * scale
            elif use_ytd and cash_flow.get("current_ytd") is not None and cash_flow.get("prior_ytd") is not None:
                ttm_operating_cash_flow = float(actuals["operating_cash_flow"]) + float(cash_flow["current_ytd"]) * scale - float(cash_flow["prior_ytd"]) * scale
            elif not use_ytd and not use_annual and cash_flow.get("current_q") is not None and cash_flow.get("prior_q") is not None:
                ttm_operating_cash_flow = float(actuals["operating_cash_flow"]) + float(cash_flow["current_q"]) * scale - float(cash_flow["prior_q"]) * scale
        if ttm_operating_cash_flow is not None and actuals.get("operating_cash_flow") is not None:
            ttm["operating_cash_flow_m"] = ttm_operating_cash_flow
        material_note = " A material reconciliation discrepancy (>25%) versus the audited annual anchor was detected; the preliminary baseline requires review." if material_metrics else ""
        return {
            **result,
            "available": True,
            "latest_quarter": latest_quarter,
            "ttm": ttm,
            "share_count_bridge": share_count_bridge,
            "reconciliation": reconciliation,
            "material_discrepancy": bool(material_metrics),
            "material_metrics": material_metrics,
            "requires_review": bool(material_metrics),
            "ttm_supersedes_annual": True,
            "ttm_days_after_annual": days_after_annual,
            "anchor_basis": ("unaudited_preliminary_annual_results_from_earnings_release" if use_annual else "ttm_income_from_earnings_release_preliminary"),
            "latest_ytd": {
                "period_end": period_end.isoformat(),
                "revenue_m": float(revenue["current_ytd"]) * scale,
                "operating_income_m": float(operating["current_ytd"]) * scale,
                "scope": "annual" if use_annual else "ytd",
            }
            if (use_ytd or use_annual)
            else None,
            "filing": {
                "form": release_filing.get("form"),
                "filing_date": filing_date.isoformat(),
                "accepted_at": accepted.isoformat().replace("+00:00", "Z"),
                "accession": accession,
                "document": doc_name,
                "source_url": base + doc_name,
                "retrieved_at": (
                    response.retrieved_at.isoformat().replace("+00:00", "Z") if hasattr(getattr(response, "retrieved_at", ""), "isoformat") else str(getattr(response, "retrieved_at", ""))
                ),
            },
            "reporting_currency": reporting_currency,
            "currency": reporting_currency,
            "units": f"{reporting_currency}_m",
            "document_text_units": unit_label,
            "scale_to_millions": scale,
            "unit_statement_local": True,
            "unit_ambiguous": False,
            "units_assumed_millions": False,
            "note": (
                "Post-anchor 8-K/6-K Item 2.02 earnings release parsed deterministically. The TTM figures are UNAUDITED/PRELIMINARY and update the "
                "analytical baseline only; audited annual statements remain separately identifiable." + material_note
            ),
        }
    result["reason"] = rejection_reason or ("no reliable income-statement bridge in release documents" if result["searched_documents"] else "no release documents fetched")
    return result


def _find_predecessor_annual_filer(sec: SecEdgarClient, http: CachedHttpClient, company_name: str, as_of: datetime, forms: tuple[str, ...]) -> dict | None:
    """When a ticker resolves to a newly formed holding company without an annual filing, locate a same-name operating filer."""

    split_name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(company_name or ""))
    tokens = [
        tok for tok in re.findall(r"[A-Za-z0-9]+", split_name) if tok.lower() not in {"inc", "corp", "corporation", "plc", "ltd", "limited", "holdings", "holding", "company", "nv", "ag", "sa", "se"}
    ]
    query = " ".join(tokens[:2]) if tokens else str(company_name or "")
    if not query:
        return None
    candidates = {}
    for form in forms:
        url = "https://www.sec.gov/cgi-bin/browse-edgar?" + urllib.parse.urlencode(
            {"action": "getcompany", "company": query, "type": form, "dateb": "", "owner": "include", "count": "20", "output": "atom"}
        )
        try:
            response = http.get(url, headers={"Accept": "application/atom+xml,application/xml,text/xml"})
            if response.status != 200:
                continue
            body = response.body.decode("utf-8", errors="replace") if isinstance(response.body, bytes) else str(response.body)
        except (ProviderError, ValidationError, ValueError, KeyError, OSError):
            continue
        cik_match = re.search(r"<company-info>.*?<cik>(\d+)</cik>", body, flags=re.DOTALL)
        name_match = re.search(r"<company-info>.*?<conformed-name>(.*?)</conformed-name>", body, flags=re.DOTALL)
        if cik_match:
            candidates[cik_match.group(1)] = name_match.group(1).strip() if name_match else query
    best = None
    for cik, name in candidates.items():
        try:
            submissions, _ = sec.fetch_submissions(cik)
            snapshot = SecCompanySnapshot({"cik": cik, "submissions": submissions})
            filing = snapshot.latest_filing(as_of, forms=forms)
        except (ProviderError, ValidationError, ValueError, KeyError, OSError):
            continue
        if filing is None:
            continue
        name_tokens = {tok.lower() for tok in re.findall(r"[A-Za-z0-9]+", name)}
        overlap = len(name_tokens & {tok.lower() for tok in tokens})
        key = (overlap, filing.report_date or date.min, filing.filing_date)
        if best is None or key > best[0]:
            best = (key, cik, name, submissions, filing)
    if best is None:
        return None
    _, cik, name, submissions, filing = best
    return {"cik": cik, "name": name, "submissions": submissions, "annual_filing": filing.to_dict(), "query": query}


def _foreign_20f_annual_fallback(sec: SecEdgarClient, cik: str, annual: dict) -> dict:
    """Extract current annual income/balance rows from a 20-F text when SEC companyfacts lags the latest annual filing."""
    try:
        raw, response = sec.fetch_filing_document(cik, annual.get("accession") or "", annual.get("primary_document") or "")
        text = _filing_text(raw)
        currency_text = text
        text = re.sub(r"(?:NT|US)?\$|€|£", " ", text)

        def _numbers_after(labels: list[str], *, choose_max: bool = False) -> float | None:
            candidates = []
            for label in labels:
                for match in re.finditer(re.escape(label) + r"\s+((?:\(?[\d,]+(?:\.\d+)?\)?\s*%?\s*){2,})", text, flags=re.IGNORECASE):
                    tokens = []
                    for number_match in re.finditer(r"(\(?[\d,]+(?:\.\d+)?\)?)(\s*%?)", match.group(1)):
                        if number_match.group(2).strip() == "%":
                            continue
                        raw_number = number_match.group(1).replace(",", "")
                        negative = raw_number.startswith("(")
                        try:
                            value = float(raw_number.strip("()"))
                        except ValueError:
                            continue
                        tokens.append(-value if negative else value)
                    if len(tokens) < 2:
                        continue
                    if len(tokens) >= 3 and abs(tokens[-1]) < 0.25 * abs(tokens[-2]):
                        tokens = tokens[:-1]
                    if tokens:
                        candidates.append(tokens[-1])
            if not candidates:
                return None
            return max(candidates) if choose_max else candidates[0]

        currency = "USD"
        if "NT$" in currency_text:
            currency = "TWD"
        elif "€" in currency_text:
            currency = "EUR"
        revenue = _numbers_after([r"Total net revenue", r"Net revenue", r"Total net sales", r"Net sales"])
        operating_income = _numbers_after([r"Income from operations", r"Operating income", r"Operating profit"])
        net_income = _numbers_after([r"Net income attributable to shareholders of the parent", r"Net profit attributable to owners of the parent", r"Net income", r"Net profit"])
        pretax_income = _numbers_after([r"Income before income tax", r"Profit before tax"])
        income_tax = _numbers_after([r"Income tax expense", r"Income tax expenses"])
        cash = _numbers_after([r"Cash and cash equivalents"], choose_max=True)
        debt = None
        debt_match = re.search(r"aggregate long-term debts were\s+(?:NT\$|US\$|€|\$)?\s*([\d,]+(?:\.\d+)?)\s*million", text, flags=re.IGNORECASE)
        if debt_match:
            debt = float(debt_match.group(1).replace(",", ""))
        leases = _numbers_after([r"Lease liabilities"], choose_max=True)
        extracted = {
            "revenue": revenue,
            "operating_income": operating_income,
            "net_income": net_income,
            "pretax_income": pretax_income,
            "income_tax_expense": income_tax,
            "cash_and_equivalents": cash,
            "total_debt": debt,
            "lease_liabilities": leases,
        }
        extracted = {key: value for key, value in extracted.items() if value is not None}
        if not extracted.get("revenue") or extracted.get("operating_income") is None:
            return {"available": False, "reason": "20-F income statement rows not parsed"}
        if extracted.get("cash_and_equivalents") is not None:
            extracted["cash_and_investments"] = extracted["cash_and_equivalents"]
        if extracted.get("pretax_income") and extracted.get("income_tax_expense") is not None:
            tax_rate = abs(extracted["income_tax_expense"]) / abs(extracted["pretax_income"])
            if not 0.0 <= tax_rate <= 0.45:
                tax_rate = 0.17
            extracted["cash_tax_rate"] = tax_rate
            extracted["cash_tax_rate_basis"] = "income_tax_expense_over_pretax_income_proxy"
            extracted["cash_tax_rate_inputs"] = {
                "numerator_field": "income_tax_expense",
                "numerator": extracted.get("income_tax_expense"),
                "denominator_field": "pretax_income",
                "denominator": extracted.get("pretax_income"),
                "period": "annual",
            }
        extracted["reporting_standard"] = "IFRS"
        return {
            "available": True,
            "currency": currency,
            "values": extracted,
            "source_url": annual.get("source_url"),
            "filing": annual.get("primary_document"),
            "retrieved_at": (response.retrieved_at.isoformat().replace("+00:00", "Z") if hasattr(getattr(response, "retrieved_at", ""), "isoformat") else str(getattr(response, "retrieved_at", ""))),
            "note": "Parsed current annual 20-F income/balance rows because SEC companyfacts lagged the latest annual filing; values are in reporting-currency millions from the filing text.",
        }
    except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
        return {"available": False, "error": f"{type(exc).__name__}: {exc}"}


def acquire_financial_package(  # pylint: disable=too-many-branches,too-many-statements,too-many-locals
    *,
    ticker: str,
    cik: str,
    identity_name: str,
    market: dict,
    http: CachedHttpClient,
    as_of: datetime,
    exchange: str | None = None,
    reporting_currency_override: str | None = None,
    refresh: bool = False,
    allow_fmp: bool = True,
    reference=None,
    statement_mode: str = "all",
) -> dict:
    """Acquire annual/interim SEC and FMP financials, reconcile them, translate FX/ADS and assess claim gaps.

    ``statement_mode`` is one of ``all`` (annual + interim/6-K), ``annual`` (skip interim
    acquisition and preliminary earnings-release bridging) or ``interim`` (compute the interim/TTM
    bridge; annual anchor remains as the compatible bridge baseline and is flagged as such).
    """
    _ = identity_name
    sec = SecEdgarClient(http)
    submissions, submissions_response = sec.fetch_submissions(cik)
    filing_snapshot = SecCompanySnapshot({"cik": cik, "submissions": submissions})
    preliminary_annual = filing_snapshot.latest_filing(as_of, forms=("10-K", "20-F", "40-F"))
    filer_fallback = None
    filing_cik = cik
    if preliminary_annual is None:
        filer_fallback = _find_predecessor_annual_filer(sec, http, identity_name, as_of, ("10-K", "20-F", "40-F"))
        if filer_fallback is not None:
            filing_cik = str(filer_fallback["cik"])
            submissions = filer_fallback["submissions"]
            _, submissions_response = sec.fetch_submissions(filing_cik)
    facts, facts_response = sec.fetch_companyfacts(filing_cik)
    inferred_currency = infer_reporting_currency(facts)
    reporting_currency = (reporting_currency_override or inferred_currency or (market.get("currency") or "USD")).upper()
    inputs = extract_sec_company_inputs(
        company_id=ticker.lower(),
        ticker=ticker.upper(),
        cik=filing_cik,
        reporting_currency=reporting_currency,
        as_of=as_of,
        http=http,
    )
    actuals = inputs["actuals"]
    annual_report_date = inputs["annual_filing"]["report_date"]
    actuals["_annual_report_date"] = annual_report_date
    accounting_tables = {"observations": []}
    annual_filing = inputs["annual_filing"]
    inline_summary = None
    inline_lite = _inline_xbrl_lite(None, annual_filing, attempted=False, reason="annual_filing_not_inline_xbrl_supported_form; inline XBRL attempted only on already-fetched 10-K/20-F documents")
    inline_segment_financials: list[dict] = []
    inline_geography_revenue: list[dict] = []
    inline_evidence: list[dict] = []
    inline_interim_lite = None
    annual_fiscal_calendars: list[dict] = []
    audited_flow_observations: list[dict] = []
    corroborated_annual_durations: list[dict] = []
    if annual_filing.get("form") in {"10-K", "20-F"}:
        try:
            raw, response = sec.fetch_filing_document(filing_cik, annual_filing.get("accession") or "", annual_filing.get("primary_document") or "")
            locator = f"{annual_filing.get('form') or '10-K'} {annual_filing.get('accession')} {annual_filing.get('primary_document')} sha256:{getattr(response, 'sha256', '')}"
            try:
                annual_fiscal_calendars = extract_fiscal_calendars(_filing_text(raw), source_url=annual_filing.get("source_url"), locator=locator)
            except Exception:  # pylint: disable=broad-exception-caught
                annual_fiscal_calendars = []
            accounting_tables = _extract_accounting_tables(raw, annual_report_date, reporting_currency, locator)
            try:
                audited_flow_observations = _extract_audited_statement_flow_observations(raw, annual_report_date, reporting_currency, locator)
            except Exception:  # pylint: disable=broad-exception-caught
                audited_flow_observations = []
            try:
                inline_summary = _summarize_inline_document(
                    raw,
                    annual_filing,
                    reporting_currency=reporting_currency,
                    as_of=as_of,
                    ticker=ticker,
                    company_id=ticker.lower(),
                    entity_name=identity_name,
                    consolidated_revenue_m=actuals.get("revenue"),
                    period_end=annual_report_date,
                )
                inline_segment_financials = inline_summary.get("segment_financials") or []
                inline_geography_revenue = inline_summary.get("geography_revenue") or []
                inline_evidence = list(inline_summary.get("xbrl_evidence") or [])
                inline_lite = _inline_xbrl_lite(inline_summary, annual_filing, attempted=True)
                inline_lite["sha256"] = getattr(response, "sha256", "")
            except Exception as inline_exc:  # pylint: disable=broad-exception-caught
                inline_lite = _inline_xbrl_lite(None, annual_filing, attempted=True, error=f"inline XBRL extraction failed: {type(inline_exc).__name__}: {inline_exc}")
        except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
            accounting_tables["error"] = f"annual filing table acquisition failed: {exc}"
            inline_lite = _inline_xbrl_lite(None, annual_filing, attempted=False, reason=f"annual filing document unavailable: {exc}")
        _apply_accounting_observations(actuals, accounting_tables, annual_report_date)
        if inline_summary is not None:
            inline_issues = _apply_inline_xbrl_summary(actuals, inline_summary, annual_filing)
            if inline_issues:
                existing_issues = actuals.get("_accounting_observation_issues") or []
                actuals["_accounting_observation_issues"] = list(dict.fromkeys([*existing_issues, *inline_issues]))
            # Inline facts from the current annual filing supersede stale companyfacts candidates
            # for the same metric; do not keep reporting the resolved metric as stale/missing.
            if inputs.get("stale_metrics"):
                inputs["stale_metrics"] = {key: value for key, value in inputs["stale_metrics"].items() if actuals.get(key) is None}
            if inputs.get("missing_metrics"):
                inputs["missing_metrics"] = [key for key in inputs["missing_metrics"] if actuals.get(key) is None]
        # Suspicious-duration annual tags (e.g. a full-year value tagged with a quarterly
        # context) are recovered only when an independently extracted audited-statement
        # table value matches the consolidated fact at the annual period end. The normal
        # annual-duration check is not relaxed and existing values are never overwritten.
        for _obs in audited_flow_observations:
            _metric = str(_obs.get("metric") or "")
            if not _metric or actuals.get(_metric) is not None:
                continue
            _selected = select_corroborated_flow_metric(
                facts,
                _metric,
                corroboration=_obs,
                as_of=as_of,
                local_unit=reporting_currency,
            )
            if _selected is None:
                continue
            actuals[_metric] = _selected["value_m"]
            if isinstance(inputs.get("facts"), dict):
                inputs["facts"][_metric] = _selected
            if isinstance(inputs.get("stale_metrics"), dict):
                inputs["stale_metrics"].pop(_metric, None)
            if isinstance(inputs.get("missing_metrics"), list):
                inputs["missing_metrics"] = [key for key in inputs["missing_metrics"] if key != _metric]
            _record = {
                "metric": _metric,
                "value_m": _selected["value_m"],
                "period_end": _selected["period_end"],
                "period_start": _selected["period_start"],
                "duration_days": _selected["duration_days"],
                "original_tag": _selected["original_tag"],
                "filed": _selected["filed"],
                "form": _selected["form"],
                "locator": _obs.get("locator"),
                "row_label": _obs.get("row_label"),
                "basis": "suspicious_duration_tag_corroborated_by_audited_statement_table",
            }
            corroborated_annual_durations.append(_record)
            actuals.setdefault("_corroborated_annual_durations", []).append(_record)
    # Bounded latest-10-Q inline XBRL: one additional primary document, only when it postdates
    # the annual anchor and only on the subject CIK (not a predecessor fallback). Offline cache
    # misses are recorded, never raised, and interim values never overwrite the annual anchor.
    include_interim = statement_mode != "annual"
    if include_interim and filer_fallback is None:
        try:
            interim_filing_obj = filing_snapshot.latest_filing(as_of, forms=("10-Q",))
        except Exception:  # pylint: disable=broad-exception-caught
            interim_filing_obj = None
        if interim_filing_obj is not None:
            interim_filing = interim_filing_obj.to_dict()
            interim_report_date = str(interim_filing.get("report_date") or "")
            if interim_report_date and annual_report_date and interim_report_date > str(annual_report_date) and interim_filing.get("primary_document"):
                try:
                    interim_raw, _interim_response = sec.fetch_filing_document(filing_cik, interim_filing.get("accession") or "", interim_filing.get("primary_document") or "")
                    interim_summary = _summarize_inline_document(
                        interim_raw,
                        interim_filing,
                        reporting_currency=reporting_currency,
                        as_of=as_of,
                        ticker=ticker,
                        company_id=ticker.lower(),
                        entity_name=identity_name,
                        consolidated_revenue_m=None,
                    )
                    inline_interim_lite = _inline_xbrl_lite(interim_summary, interim_filing, attempted=True)
                    inline_interim_lite["anchor_accounting"] = interim_summary.get("accounting") or {}
                    inline_evidence.extend(interim_summary.get("xbrl_evidence") or [])
                except OfflineViolation as interim_exc:
                    inline_interim_lite = _inline_xbrl_lite(None, interim_filing, attempted=True, reason=f"offline cache miss for latest 10-Q document: {interim_exc}")
                except Exception as interim_exc:  # pylint: disable=broad-exception-caught
                    inline_interim_lite = _inline_xbrl_lite(None, interim_filing, attempted=True, error=f"latest 10-Q inline XBRL failed: {type(interim_exc).__name__}: {interim_exc}")
    if inline_interim_lite is not None:
        inline_lite["interim_10q"] = inline_interim_lite
    inline_evidence = inline_evidence[:80]
    inline_lite["evidence_count"] = len(inline_evidence)
    inline_package = {
        "inline_xbrl": inline_lite,
        "segment_financials": inline_segment_financials,
        "geography_revenue": inline_geography_revenue,
        "xbrl_evidence": inline_evidence,
    }
    history = extract_annual_history({"facts": facts["facts"]} if "facts" in facts and isinstance(facts.get("facts"), dict) else facts, as_of=as_of, reporting_currency=reporting_currency)
    for _record in corroborated_annual_durations:
        for _row in history:
            if str(_row.get("period_end") or "") == str(_record["period_end"]) and _row.get("metrics", {}).get(_record["metric"]) is None:
                _row["metrics"][_record["metric"]] = _record["value_m"]
                _row.setdefault("sources", {})[_record["metric"]] = {
                    "tag": _record["original_tag"],
                    "filed": _record["filed"],
                    "corroborated_annual_duration": True,
                    "duration_days": _record["duration_days"],
                    "locator": _record["locator"],
                }
    fmp = _fetch_fmp_statements(ticker, http, as_of, refresh=refresh, allow_fmp=allow_fmp)
    income_annual = _latest_row(fmp.get("income_annual"), as_of)
    balance = _latest_row(fmp.get("balance_annual"), as_of)
    cashflow = _latest_row(fmp.get("cashflow_annual"), as_of)
    # Long-term investments are useful non-operating asset candidates when disclosed by FMP.
    if balance is not None:
        raw_balance_payload = fmp.get("balance_annual") or {}
        raw_row = next((row for row in raw_balance_payload.get("rows", []) if row.get("date") == balance.get("date")), None)
        if raw_row:
            balance = {**balance, "long_term_investments": raw_row.get("long_term_investments")}
    fallback_log = _apply_fmp_fallbacks(actuals, balance, cashflow, income_annual, market)
    for _record in corroborated_annual_durations:
        fallback_log.append(
            {
                "field": _record["metric"],
                "value_m": _record["value_m"],
                "source": _record["locator"],
                "status": "corroborated_annual_duration_audited_statement",
            }
        )
    annual_text_fallback = None
    if str((inputs.get("annual_filing") or {}).get("form") or "") == "20-F" and (actuals.get("revenue") is None or actuals.get("operating_income") is None):
        annual_text_fallback = _foreign_20f_annual_fallback(sec, filing_cik, inputs.get("annual_filing") or {})
        if annual_text_fallback.get("available"):
            vals = annual_text_fallback["values"]
            fallback_statuses = actuals.setdefault("claim_statuses", {})
            for key, value in vals.items():
                if key == "total_debt" and actuals.get("_inline_debt_derived") and value is not None:
                    actuals[key] = value
                    fallback_statuses[key] = "verified_20f_text_fallback"
                    actuals.pop("_inline_debt_derived", None)
                    actuals.pop("total_debt_components", None)
                    fallback_log.append({"field": "total_debt", "source": annual_text_fallback.get("filing"), "status": "20f_text_fallback_supersedes_inline_debt_component_synthesis"})
                    continue
                if actuals.get(key) is None or key == "reporting_standard":
                    actuals[key] = value
                    if key not in {"reporting_standard", "cash_tax_rate"}:
                        fallback_statuses[key] = "verified_20f_text_fallback"
            if actuals.get("cash_and_investments") is not None:
                fallback_statuses["cash_and_investments"] = "verified_20f_text_fallback"
            if reporting_currency_override is None and annual_text_fallback.get("currency"):
                reporting_currency = annual_text_fallback["currency"]
                actuals["unit"] = f"{reporting_currency}_m"
            fallback_log.append({"field": "annual_20f_text", "source": annual_text_fallback.get("filing"), "status": "parsed_20f_text_fallback"})
    if actuals.get("operating_income") is None and actuals.get("pretax_income") is not None:
        interest_for_bridge = float(actuals.get("interest_expense") or 0.0)
        derived_operating_income = float(actuals["pretax_income"]) + interest_for_bridge
        actuals["operating_income"] = derived_operating_income
        fallback_log.append(
            {
                "field": "operating_income",
                "value_m": derived_operating_income,
                "source": "derived: pretax_income + interest_expense (operating income tag missing in companyfacts)",
                "status": "derived_operating_income_fallback",
            }
        )
    cover_info = {"shares_m": None, "ads_ratio": None}
    if actuals.get("diluted_shares") is None or actuals.get("shares_outstanding") is None or str((inputs.get("annual_filing") or {}).get("form") or "") == "20-F":
        cover_info = _extract_cover_share_info(sec, cik, inputs.get("annual_filing") or {})
        if cover_info.get("shares_m"):
            actuals.setdefault("shares_outstanding", cover_info["shares_m"])
            if actuals.get("diluted_shares") is None:
                actuals["diluted_shares"] = cover_info["shares_m"]
            actuals["share_basis"] = "sec_filing_cover_page"
            fallback_log.append({"field": "shares_outstanding", "value_m": cover_info["shares_m"], "source": cover_info.get("shares_source"), "status": "verified_filing_cover"})
    # Remove temporary marker before serialization.
    reconciliations = _reconcile_statements(actuals, fmp, as_of)
    annual_report_date = actuals.pop("_annual_report_date", annual_report_date)
    if include_interim:
        interim = _interim_ttm(fmp, actuals, as_of, annual_report_date)
        sec_interim = _sec_interim_ttm(facts, actuals, annual_report_date, as_of, reporting_currency)
        if not interim.get("available") and sec_interim.get("available"):
            interim = sec_interim
        elif interim.get("available") and sec_interim.get("available"):
            interim["alternative_sec_10q_bridge"] = sec_interim
        else:
            interim["sec_10q_bridge"] = sec_interim
        if not interim.get("available"):
            foreign_6k = _foreign_6k_interim(sec, http, filing_cik, inputs.get("annual_filing") or {}, actuals, as_of, reporting_currency)
            if foreign_6k.get("available"):
                interim = foreign_6k
            else:
                interim["foreign_6k_fallback"] = foreign_6k
    else:
        interim = {"available": False, "requested": False, "reason": "annual-only acquisition requested", "metric_periods": {}}
    anchor_basis = "latest_annual_sec"
    annual_anchor_actuals = {
        key: actuals.get(key)
        for key in ("revenue", "operating_income", "net_income", "pretax_income", "income_tax_expense", "operating_cash_flow", "depreciation_amortization", "sbc", "cash_taxes_paid", "capex")
        if actuals.get(key) is not None
    }
    metric_periods = {key: "annual" for key in actuals if isinstance(actuals.get(key), (int, float))}
    if interim.get("ttm_supersedes_annual") and interim.get("ttm"):
        ttm = interim["ttm"]
        if ttm.get("revenue_m") and ttm.get("operating_income_m") is not None:
            actuals["revenue"] = ttm["revenue_m"]
            actuals["operating_income"] = ttm["operating_income_m"]
            metric_periods["revenue"] = "ttm"
            metric_periods["operating_income"] = "ttm"
            if ttm.get("net_income_m") is not None:
                actuals["net_income"] = ttm["net_income_m"]
                metric_periods["net_income"] = "ttm"
            # Keep tax anchors on the same TTM period when the bridge supplies them; otherwise
            # they remain annual and metric_periods records the mismatch explicitly.
            for metric_key, ttm_key in (("pretax_income", "pretax_income_m"), ("income_tax_expense", "income_tax_expense_m"), ("cash_taxes_paid", "cash_taxes_paid_m")):
                if ttm.get(ttm_key) is not None:
                    actuals[metric_key] = ttm[ttm_key]
                    metric_periods[metric_key] = "ttm"
            # Recurring cash-flow flows bridged to TTM where 10-Q YTD data were available; otherwise
            # they remain annual and are explicitly recorded so mixed-period ratios can be refused.
            for metric_key, ttm_key in (("operating_cash_flow", "operating_cash_flow_m"), ("depreciation_amortization", "depreciation_amortization_m"), ("sbc", "sbc_m"), ("capex", "capex_m")):
                if ttm.get(ttm_key) is not None:
                    actuals[metric_key] = ttm[ttm_key]
                    metric_periods[metric_key] = "ttm"
                else:
                    metric_periods[metric_key] = "annual"
            # Components are applied only when total capex itself bridged (fail-closed
            # tangible-only case keeps the decomposed annual components consistent).
            if ttm.get("capex_m") is not None and ttm.get("capex_tangible_m") is not None:
                actuals["capex_tangible"] = ttm["capex_tangible_m"]
                metric_periods["capex_tangible"] = "ttm"
            if ttm.get("capex_m") is not None and ttm.get("capex_intangible_m") is not None:
                actuals["capex_intangible"] = ttm["capex_intangible_m"]
                metric_periods["capex_intangible"] = "ttm"
            if ttm.get("capex_basis"):
                actuals["capex_basis"] = ttm["capex_basis"]
            pretax_value = actuals.get("pretax_income")
            if isinstance(pretax_value, (int, float)) and float(pretax_value) != 0 and metric_periods.get("pretax_income") == "ttm":
                tax_source = None
                tax_inputs = None
                if isinstance(actuals.get("cash_taxes_paid"), (int, float)) and metric_periods.get("cash_taxes_paid") == "ttm":
                    tax_source = "cash_taxes_paid_over_pretax_income"
                    tax_inputs = {
                        "numerator_field": "cash_taxes_paid",
                        "numerator": actuals["cash_taxes_paid"],
                        "denominator_field": "pretax_income",
                        "denominator": pretax_value,
                        "period": "ttm",
                    }
                elif isinstance(actuals.get("income_tax_expense"), (int, float)) and metric_periods.get("income_tax_expense") == "ttm":
                    tax_source = "income_tax_expense_over_pretax_income_proxy"
                    tax_inputs = {
                        "numerator_field": "income_tax_expense",
                        "numerator": actuals["income_tax_expense"],
                        "denominator_field": "pretax_income",
                        "denominator": pretax_value,
                        "period": "ttm",
                    }
                if tax_inputs is not None:
                    candidate_rate = abs(float(tax_inputs["numerator"])) / abs(float(tax_inputs["denominator"]))
                    if 0.0 <= candidate_rate <= 0.6:
                        actuals["cash_tax_rate"] = candidate_rate
                        actuals["cash_tax_rate_basis"] = tax_source
                        actuals["cash_tax_rate_inputs"] = tax_inputs
                        metric_periods["cash_tax_rate"] = "ttm"
            source_label = str(interim.get("source") or "")
            if "6-K" in source_label:
                anchor_basis = "ttm_income_from_6k_exhibit"
            elif source_label.startswith("SEC companyfacts"):
                anchor_basis = "ttm_income_from_sec_10q_bridge"
            else:
                anchor_basis = "ttm_income_from_fmp_quarterly"
            interim["valuation_anchor_applied"] = True
            interim["valuation_anchor_note"] = (
                "TTM revenue/operating income and any available TTM cash-flow flows replace stale annual values; "
                "metrics left annual (e.g. capex without a quarterly bridge) are recorded in metric_periods so mixed-period ratios can be refused."
            )
        else:
            interim["valuation_anchor_applied"] = False
    else:
        interim["valuation_anchor_applied"] = False
    interim["metric_periods"] = metric_periods
    # Interim status for foreign private issuers or missing quarterly data.
    if not interim.get("available"):
        interim["foreign_or_missing_note"] = (
            "Quarterly FMP income statement is unavailable (often a foreign private issuer subscription restriction); latest 6-K/trading updates are acquired as qualitative evidence but no numeric interim replacement is applied."
        )
    fx = _resolve_fx(reporting_currency, market.get("price_currency"), http, as_of, reference=reference)
    ads = _resolve_ads_ratio(actuals, market, ads_hint=cover_info.get("ads_ratio"))
    subsequent = _subsequent_filings(submissions, annual_report_date, as_of)
    if filing_cik != cik:
        # Prefer newer interim filings from the resolved ticker's holding company facts when available.
        try:
            hc_submissions, _ = sec.fetch_submissions(cik)
            newer = _subsequent_filings(hc_submissions, annual_report_date, as_of)
            if newer:
                subsequent = newer
            if filer_fallback is not None:
                filer_fallback["resolved_ticker_cik"] = cik
        except (ProviderError, ValidationError, ValueError, KeyError, OSError):
            pass
    freshness = _financial_freshness(anchor_basis, annual_report_date, interim, subsequent, as_of)
    earnings_release_preliminary = None
    if include_interim and freshness.get("anchor_may_understate_most_recent_period") and freshness.get("latest_earnings_release"):
        release_filing = freshness.get("release") or next(
            (item for item in subsequent if item.get("accession") == (freshness.get("latest_earnings_release") or {}).get("accession")),
            freshness.get("latest_earnings_release") or {},
        )
        earnings_release_preliminary = _parse_earnings_release_bridge(
            sec,
            http,
            filing_cik,
            release_filing,
            inputs.get("annual_filing") or {},
            annual_anchor_actuals,
            as_of,
            reporting_currency,
        )
        preliminary_ttm = earnings_release_preliminary.get("ttm") or {}
        anchor_period_end = str(freshness.get("anchor_period_end") or "")
        preliminary_period_end = str(preliminary_ttm.get("period_end") or "")
        unit_ambiguous = bool(earnings_release_preliminary.get("unit_ambiguous"))
        material_discrepancy = bool(earnings_release_preliminary.get("material_discrepancy"))
        reliable = bool(
            earnings_release_preliminary.get("available")
            and earnings_release_preliminary.get("ttm_supersedes_annual")
            and not unit_ambiguous
            and not material_discrepancy
            and preliminary_ttm.get("revenue_m") is not None
            and preliminary_ttm.get("operating_income_m") is not None
            and (not anchor_period_end or not preliminary_period_end or preliminary_period_end > anchor_period_end)
        )
        if reliable:
            preliminary_anchor_basis = str(earnings_release_preliminary.get("anchor_basis") or "ttm_income_from_earnings_release_preliminary")
            preliminary_is_annual = preliminary_anchor_basis == "unaudited_preliminary_annual_results_from_earnings_release"
            bridged_metrics = ["revenue", "operating_income"]
            actuals["_audited_anchor"] = {"period": "annual", "annual_report_date": annual_report_date, **annual_anchor_actuals}
            actuals["revenue"] = preliminary_ttm["revenue_m"]
            actuals["operating_income"] = preliminary_ttm["operating_income_m"]
            metric_periods["revenue"] = "annual_preliminary" if preliminary_is_annual else "ttm_preliminary"
            metric_periods["operating_income"] = "annual_preliminary" if preliminary_is_annual else "ttm_preliminary"
            if preliminary_ttm.get("net_income_m") is not None:
                actuals["net_income"] = preliminary_ttm["net_income_m"]
                metric_periods["net_income"] = "annual_preliminary" if preliminary_is_annual else "ttm_preliminary"
                bridged_metrics.append("net_income")
            if preliminary_ttm.get("operating_cash_flow_m") is not None:
                actuals["operating_cash_flow"] = preliminary_ttm["operating_cash_flow_m"]
                metric_periods["operating_cash_flow"] = "annual_preliminary" if preliminary_is_annual else "ttm_preliminary"
                bridged_metrics.append("operating_cash_flow")
            share_bridge = earnings_release_preliminary.get("share_count_bridge") or {}
            if share_bridge.get("annual_diluted_shares_m") is not None:
                prior_share_count = actuals.get("diluted_shares")
                actuals["diluted_shares"] = share_bridge["annual_diluted_shares_m"]
                actuals["share_basis"] = "diluted_weighted_average_from_earnings_release"
                actuals["share_count_bridge"] = {
                    **share_bridge,
                    "prior_diluted_shares": prior_share_count,
                    "shares_outstanding": actuals.get("shares_outstanding"),
                    "valuation_denominator_policy": (
                        "Current latest-period diluted weighted-average shares replace a stale prior-year weighted average. "
                        "Future share-count guidance is not applied to the denominator because buyback cash outflow is not "
                        "subtracted from FCFF; this avoids double-counting buyback benefits."
                    ),
                }
                metric_periods["diluted_shares"] = "annual_preliminary"
                bridged_metrics.append("diluted_shares")
            if preliminary_is_annual:
                # A fourth-quarter release reporting the completed fiscal year becomes the latest
                # annual history row so forecast base-period alignment and historical ratios use
                # the current fiscal year rather than the prior year.
                new_metrics = {
                    "revenue": preliminary_ttm["revenue_m"],
                    "operating_income": preliminary_ttm["operating_income_m"],
                }
                if preliminary_ttm.get("net_income_m") is not None:
                    new_metrics["net_income"] = preliminary_ttm["net_income_m"]
                if preliminary_ttm.get("operating_cash_flow_m") is not None:
                    new_metrics["operating_cash_flow"] = preliminary_ttm["operating_cash_flow_m"]
                if share_bridge.get("annual_diluted_shares_m") is not None:
                    new_metrics["diluted_shares"] = share_bridge["annual_diluted_shares_m"]
                history = [row for row in history if str(row.get("period_end") or "")[:10] != preliminary_period_end]
                history.append(
                    {
                        "period_end": preliminary_period_end,
                        "metrics": new_metrics,
                        "sources": {
                            metric: {
                                "tag": "earnings_release_preliminary",
                                "source": "earnings_release_8k_or_6k",
                                "filed": str(earnings_release_preliminary.get("filing_date") or ""),
                            }
                            for metric in new_metrics
                        },
                        "preliminary": True,
                    }
                )
                history.sort(key=lambda row: str(row.get("period_end") or ""))
                inputs["history"] = history
            structured_interim = {
                "source": interim.get("source"),
                "available": interim.get("available"),
                "ttm": interim.get("ttm"),
                "latest_quarter": interim.get("latest_quarter"),
                "reconciliation": interim.get("reconciliation"),
                "quarter_count": interim.get("quarter_count"),
                "valuation_anchor_applied": interim.get("valuation_anchor_applied"),
            }
            for structured_key in ("sec_10q_bridge", "foreign_6k_fallback", "alternative_sec_10q_bridge", "reason", "foreign_or_missing_note"):
                if structured_key in interim:
                    structured_interim[structured_key] = interim[structured_key]
            anchor_basis = preliminary_anchor_basis
            earnings_release_preliminary.update(
                {
                    "structured_interim": structured_interim,
                    "metric_periods": metric_periods,
                    "valuation_anchor_applied": True,
                    "bridged_metrics": bridged_metrics,
                    "valuation_anchor_note": (
                        (
                            "Unaudited/preliminary full-year results from the post-anchor earnings release supersede the prior-year annual anchor for the bridged metrics; "
                            "prior audited annual values remain available in actuals['_audited_anchor'] and history, and the release is retained as the newest history row."
                        )
                        if preliminary_is_annual
                        else (
                            "Unaudited/preliminary TTM from the post-anchor earnings release supersedes the structured anchor for the bridged metrics; "
                            "audited annual values remain available in actuals['_audited_anchor'] and the prior structured interim is preserved in structured_interim."
                        )
                    ),
                }
            )
            interim = earnings_release_preliminary
            freshness.update(
                {
                    "status": "newer_earnings_release_incorporated_preliminary",
                    "anchor_period_end": preliminary_period_end,
                    "anchor_may_understate_most_recent_period": False,
                    "preliminary_incorporated": True,
                    "preliminary_bridge": {
                        "period_end": preliminary_period_end,
                        "filing_date": (earnings_release_preliminary.get("filing") or {}).get("filing_date"),
                        "form": (earnings_release_preliminary.get("filing") or {}).get("form"),
                        "accession": (earnings_release_preliminary.get("filing") or {}).get("accession"),
                        "source": earnings_release_preliminary.get("source"),
                        "unaudited": True,
                        "preliminary": True,
                        "bridged_metrics": bridged_metrics,
                        "material_discrepancy": earnings_release_preliminary.get("material_discrepancy"),
                        "material_metrics": earnings_release_preliminary.get("material_metrics") or [],
                        "requires_review": earnings_release_preliminary.get("requires_review"),
                    },
                    "note": (
                        (
                            "A newer earnings release reported the completed fiscal year; its unaudited/preliminary annual figures now update the analytical baseline "
                            "and the latest history row. Prior audited annual statements remain preserved in actuals['_audited_anchor']."
                        )
                        if preliminary_is_annual
                        else (
                            "A newer earnings release was parsed deterministically and its unaudited/preliminary TTM figures now update the analytical baseline "
                            "for the bridged metrics. The figures remain distinguishable from the audited annual statements, which are preserved in actuals['_audited_anchor']."
                        )
                    ),
                }
            )
        else:
            if earnings_release_preliminary.get("available") and preliminary_period_end and anchor_period_end and preliminary_period_end <= anchor_period_end:
                earnings_release_preliminary["available"] = False
                earnings_release_preliminary["ttm_supersedes_annual"] = False
                earnings_release_preliminary["reason"] = "preliminary_period_not_after_current_anchor"
            elif earnings_release_preliminary.get("available"):
                # Parsed but not trustworthy enough to replace the audited/structured baseline:
                # disclose the release and keep the anchor intact.
                earnings_release_preliminary["valuation_anchor_applied"] = False
                earnings_release_preliminary["ttm_supersedes_annual"] = False
                if unit_ambiguous:
                    earnings_release_preliminary["reason"] = "unit_ambiguous"
                elif material_discrepancy:
                    earnings_release_preliminary["reason"] = "material_discrepancy_requires_review"
            freshness["earnings_release_parse_attempt"] = {
                "available": earnings_release_preliminary.get("available"),
                "reason": earnings_release_preliminary.get("reason"),
                "error": earnings_release_preliminary.get("error"),
                "filing": earnings_release_preliminary.get("filing"),
                "searched_documents": earnings_release_preliminary.get("searched_documents"),
                "unit_ambiguous": unit_ambiguous,
                "material_discrepancy": material_discrepancy,
                "requires_review": earnings_release_preliminary.get("requires_review"),
            }
    actuals["_accounting_da_period"] = metric_periods.get("depreciation_amortization", "annual")
    metric_completeness = classify_metric_completeness(inputs.get("missing_metrics", []), inputs.get("stale_metrics", {}))
    data_quality = {
        "annual_filing": inputs["annual_filing"],
        "annual_report_date": annual_report_date,
        "corroborated_annual_durations": corroborated_annual_durations,
        "financial_freshness": freshness,
        "reporting_currency": reporting_currency,
        "inferred_reporting_currency": inferred_currency,
        "filer_fallback": filer_fallback,
        "reporting_currency_override_used": reporting_currency_override is not None,
        "exchange": exchange,
        "anchor_basis": anchor_basis,
        "metric_periods": interim.get("metric_periods", {}),
        "missing_metric_count": len(inputs.get("missing_metrics", [])),
        "stale_metric_count": len(inputs.get("stale_metrics", {})),
        "missing_required_metric_count": metric_completeness["missing_required_metric_count"],
        "missing_optional_metric_count": metric_completeness["missing_optional_metric_count"],
        "missing_required_metrics": metric_completeness["missing_required_metrics"],
        "missing_optional_metrics": metric_completeness["missing_optional_metrics"],
        "stale_required_metric_count": metric_completeness["stale_required_metric_count"],
        "stale_optional_metric_count": metric_completeness["stale_optional_metric_count"],
        "stale_required_metrics": metric_completeness["stale_required_metrics"],
        "stale_optional_metrics": metric_completeness["stale_optional_metrics"],
        "foreign_20f_text_fallback": annual_text_fallback,
        "alternative_sources": {
            "fmp_available": {
                "income_annual": bool(fmp.get("income_annual")),
                "balance_annual": bool(fmp.get("balance_annual")),
                "cashflow_annual": bool(fmp.get("cashflow_annual")),
                "income_quarterly": bool(fmp.get("income_quarterly")),
            },
            "fmp_errors": fmp.get("errors", {}),
            "fallback_fields": fallback_log,
        },
        "annual_reconciliation": reconciliations,
        "accounting_table_provenance": accounting_tables,
        "inline_xbrl_provenance": inline_lite,
        "interim_reconciliation": interim,
        "earnings_release_preliminary": earnings_release_preliminary,
        "subsequent_filings": subsequent,
        "newer_interim_filed": any(str(item.get("form")) in {"10-Q", "6-K"} for item in subsequent),
        "fx_translation": fx,
        "statement_mode": statement_mode,
        "listing_security": {"price_currency": market.get("price_currency"), "ads_ratio_estimate": ads, "filing_cover_extraction": cover_info},
        "claim_statuses": actuals.get("claim_statuses", {}),
    }
    warnings = []
    if reconciliations.get("warnings"):
        warnings.append(f"annual_reconciliation_warnings:{len(reconciliations['warnings'])}")
    if ads.get("warning"):
        warnings.append(ads["warning"])
    if fx.get("status") != "verified":
        warnings.append(f"fx_status:{fx.get('status')}")
    if not interim.get("available"):
        warnings.append("interim_quarterly_numeric_unavailable_qualitative_filings_used")
    elif interim.get("ttm_supersedes_annual"):
        periods = interim.get("metric_periods", {})
        unbridged_cashflow = sorted(metric for metric in ("operating_cash_flow", "capex", "depreciation_amortization", "sbc") if periods.get(metric) == "annual")
        warnings.append("valuation_anchor_uses_ttm_income; cash-flow metrics carry explicit periods in metric_periods" + (f"; annual-not-bridged:{unbridged_cashflow}" if unbridged_cashflow else ""))
    if freshness.get("anchor_may_understate_most_recent_period"):
        warnings.append(f"newer_earnings_release_postdates_numeric_anchor:{freshness['latest_earnings_release']['filing_date'] if freshness.get('latest_earnings_release') else 'unknown'}")
    if earnings_release_preliminary is not None:
        if freshness.get("preliminary_incorporated"):
            filing = earnings_release_preliminary.get("filing") or {}
            warnings.append(f"preliminary_earnings_release_baseline_applied:{filing.get('filing_date') or 'unknown'}")
            if earnings_release_preliminary.get("material_discrepancy"):
                warnings.append("preliminary_earnings_release_material_discrepancy_requires_review:" + ",".join(earnings_release_preliminary.get("material_metrics") or []))
        elif freshness.get("earnings_release_parse_attempt"):
            warnings.append(f"earnings_release_not_incorporated_disclose_only:{freshness['earnings_release_parse_attempt'].get('reason') or 'unknown'}")
    data_quality["warnings"] = warnings
    # Disclosed fiscal-calendar metadata (annual filing / earnings release / any trailing
    # history-row metadata) is attached separately. History rows and reported metrics are
    # never mutated or relabelled as a 52-week basis here.
    history_fiscal_calendars_list = history_calendar_metadata(history)
    fiscal_package_calendars = dedupe_fiscal_calendars(
        [
            *annual_fiscal_calendars,
            *((earnings_release_preliminary or {}).get("fiscal_calendars") or []),
            *[entry.get("fiscal_calendar") for entry in history_fiscal_calendars_list if isinstance(entry.get("fiscal_calendar"), dict)],
        ]
    )
    data_quality["fiscal_calendars"] = fiscal_package_calendars
    data_quality["fiscal_calendar"] = next((item for item in fiscal_package_calendars if item.get("weeks") == 53), fiscal_package_calendars[0] if fiscal_package_calendars else None)
    data_quality["history_fiscal_calendars"] = history_fiscal_calendars_list
    return {
        "company_inputs": {
            **inputs,
            "actuals": actuals,
            "history": history,
            "fiscal_calendars": fiscal_package_calendars,
            "history_fiscal_calendars": history_fiscal_calendars_list,
            "inline_xbrl": inline_lite,
            "segment_financials": inline_segment_financials,
            "geography_revenue": inline_geography_revenue,
            "source_digests": {
                **inputs.get("source_digests", {}),
                "companyfacts_sha256": facts_response.sha256,
                "submissions_sha256": submissions_response.sha256,
            },
        },
        "reporting_currency": reporting_currency,
        "fx_translation": fx,
        "ads_ratio": ads,
        "financial_data_quality": data_quality,
        "fmp_statements": fmp,
        **inline_package,
    }
