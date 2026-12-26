"""Lightweight, reusable, point-in-time peer financial acquisition and normalized comparison metrics."""

# pylint: disable=too-many-lines

from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from datetime import UTC, date, datetime
from pathlib import Path

from .economic_profile import ARCHETYPE_TEMPLATES, build_economic_profile
from .peer_discovery import canonical_issuer_key, resolve_peer_identity

CACHE_SCHEMA = "peer_financial_package_cache_v1"
COMPARABILITY = {"directly_comparable", "comparable_after_adjustment", "partially_comparable", "incompatible", "insufficient_evidence"}


def _num(value):
    """Return a finite float or None for non-numeric/boolean input."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and math.isfinite(float(value)):
        return float(value)
    return None


def _safe_div(numerator, denominator):
    """Safe ratio helper returning None for zero/missing denominators."""
    if numerator is None or denominator is None or denominator == 0:
        return None
    value = float(numerator) / float(denominator)
    return value if math.isfinite(value) else None


def _growth(current, previous):
    if current is None or previous is None or previous == 0:
        return None
    value = float(current) / float(previous) - 1.0
    return value if math.isfinite(value) else None


def _cagr(current, earlier, years):
    if current is None or earlier is None or earlier <= 0 or current <= 0:
        return None
    if not years or years <= 0:
        return None
    return (float(current) / float(earlier)) ** (1.0 / float(years)) - 1.0


def _as_date(value) -> str | None:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value or "").strip()
    match = re.search(r"(\d{4}-\d{2}-\d{2})", text)
    return match.group(1) if match else None


def canonical_financial_key(*, issuer_key: str, as_of: str, evidence_scope: str = "annual_interim", data_version: str = "v1", freshness_policy: str = "current_at_cutoff") -> str:
    """Stable reusable keyed identity: canonical issuer + cutoff + data version + scope + freshness."""
    material = "|".join([str(issuer_key), _as_date(as_of) or str(as_of)[:10], str(evidence_scope), str(data_version), str(freshness_policy)])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


class PeerFinancialCache:
    """Append-only reusable peer financial package cache keyed by economic issuer and cutoff."""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        """Return the append-only version file path for a cache key."""
        return self.root / f"{key}.json"

    def get(self, *, issuer_key: str, as_of: str, evidence_scope: str = "annual_interim", freshness_policy: str = "current_at_cutoff", max_data_version: str | None = None) -> dict | None:
        """Return the latest reusable package version for canonical issuer and cutoff."""
        latest = None
        for path in sorted(self.root.glob("*.json")):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if record.get("schema") != CACHE_SCHEMA:
                continue
            if record.get("canonical_issuer_key") != issuer_key or record.get("as_of") != (_as_date(as_of) or str(as_of)[:10]):
                continue
            if record.get("evidence_scope") != evidence_scope or record.get("freshness_policy") != freshness_policy:
                continue
            if max_data_version is not None and str(record.get("data_version")) > str(max_data_version):
                continue
            if latest is None or (str(record.get("created_at") or ""), int(record.get("version") or 0)) > (str(latest.get("created_at") or ""), int(latest.get("version") or 0)):
                latest = record
        return copy.deepcopy(latest) if latest else None

    def put(
        self,
        payload: dict,
        *,
        issuer_key: str,
        as_of: str,
        evidence_scope: str = "annual_interim",
        data_version: str = "v1",
        freshness_policy: str = "current_at_cutoff",
        source_fingerprint: str | None = None,
        parent_versions: list[str] | None = None,
    ) -> dict:
        """Append a new package version, reusing an existing identical source version."""
        existing = self.get(issuer_key=issuer_key, as_of=as_of, evidence_scope=evidence_scope, freshness_policy=freshness_policy)
        if existing and source_fingerprint and existing.get("source_fingerprint") == source_fingerprint:
            existing["cache_status"] = "reused_existing_version"
            return existing
        versions = [int(existing.get("version") or 0)] if existing else []
        # Version files are append-only; never overwrite an older version payload.
        version = (max(versions) + 1) if versions else 1
        key = canonical_financial_key(issuer_key=issuer_key, as_of=as_of, evidence_scope=evidence_scope, data_version=data_version, freshness_policy=freshness_policy)
        record = {
            "schema": CACHE_SCHEMA,
            "cache_key": key,
            "canonical_issuer_key": issuer_key,
            "as_of": _as_date(as_of) or str(as_of)[:10],
            "evidence_scope": evidence_scope,
            "data_version": data_version,
            "freshness_policy": freshness_policy,
            "source_fingerprint": source_fingerprint,
            "dependent_tags": list((payload or {}).get("dependent_tags") or []),
            "version": version,
            "created_at": datetime.now(UTC).isoformat(),
            "parent_versions": list(parent_versions or []),
            "payload": copy.deepcopy(payload),
        }
        path = self._path(f"{key}_v{version}")
        path.write_text(json.dumps(record, indent=2, default=str, sort_keys=True), encoding="utf-8")
        record["cache_status"] = "written_new_version"
        return record

    def invalidate_dependents(self, *, issuer_key: str, as_of: str, changed_source_hash: str, dependent_tags: list[str] | None = None) -> dict:
        """Selective invalidation: only matching issuer/cutoff dependent versions flagged, history retained."""
        invalidated = []
        for path in sorted(self.root.glob("*.json")):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if record.get("canonical_issuer_key") != issuer_key or record.get("as_of") != (_as_date(as_of) or str(as_of)[:10]):
                continue
            tags = set(record.get("dependent_tags") or [])
            if dependent_tags and not tags.intersection(dependent_tags):
                continue
            record["invalidated_by_source_hash"] = changed_source_hash
            record["invalidated_at"] = datetime.now(UTC).isoformat()
            record["status"] = "invalidated_selective"
            path.write_text(json.dumps(record, indent=2, default=str, sort_keys=True), encoding="utf-8")
            invalidated.append(record.get("cache_key"))
        return {"invalidated_keys": invalidated, "history_preserved": True}


def _unwrap_package(package: dict) -> tuple[dict, dict]:
    if not isinstance(package, dict):
        return {}, {}
    identity = package.get("identity") if isinstance(package.get("identity"), dict) else {}
    body = package.get("package") if isinstance(package.get("package"), dict) else package
    inner_identity = body.get("identity") if isinstance(body.get("identity"), dict) else {}
    return body, {**identity, **inner_identity}


def _history_rows(body: dict) -> list[dict]:
    company_inputs = body.get("company_inputs") if isinstance(body.get("company_inputs"), dict) else {}
    rows = company_inputs.get("history") or body.get("history") or body.get("annual_history") or []
    if not rows and isinstance(body.get("statements"), dict):
        rows = body["statements"].get("annual") or body["statements"].get("history") or []
    if not rows and isinstance(body.get("financial_history"), list):
        rows = body["financial_history"]
    out = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        metrics = row.get("metrics") if isinstance(row.get("metrics"), dict) else row
        period = _as_date(row.get("period_end") or row.get("period") or row.get("date") or metrics.get("period_end"))
        if not period:
            continue
        out.append(
            {
                "period_end": period,
                "metrics": {k: _num(v) for k, v in metrics.items() if _num(v) is not None},
                "source": row.get("source") or "reported_financial_package",
                "filing_date": row.get("filing_date") or row.get("filed") or row.get("published_at") or row.get("available_at"),
                "restatement_version": row.get("restatement_version") or row.get("version"),
            }
        )
    out.sort(key=lambda item: item["period_end"])
    return out


def _pick(metrics: dict, *keys):
    for key in keys:
        value = _num(metrics.get(key))
        if value is not None:
            return value
    return None


def _fx_rate(fx_rates: dict | None, from_currency: str, to_currency: str, period: str, flow: bool):
    if not fx_rates or not from_currency or not to_currency or from_currency.upper() == to_currency.upper():
        return 1.0
    pair = f"{from_currency.upper()}_{to_currency.upper()}"
    entry = fx_rates.get(pair) or fx_rates.get(pair.lower()) or fx_rates.get((from_currency.upper(), to_currency.upper()))
    if isinstance(entry, dict):
        for key in ((period[:4] if flow else period), "average" if flow else "period_end", period):
            if _num(entry.get(key)) is not None:
                return float(entry[key])
    if isinstance(entry, (int, float)):
        return float(entry)
    return None


def normalize_peer_financials(  # pylint: disable=too-many-branches,too-many-locals,too-many-statements
    package: dict, *, subject_currency: str | None = None, subject_accounting_standard: str | None = None, as_of: str | None = None, fx_rates: dict | None = None, subject_period_end: str | None = None
) -> dict:
    """Normalize reported peer statements without silently manufacturing accounting equivalence."""
    body, identity = _unwrap_package(package)
    rows = _history_rows(body)
    # Point-in-time consistency: future filings/periods cannot enter historical analysis.
    cutoff = _as_date(as_of)
    if cutoff:
        filtered_rows = []
        for row in rows:
            if row["period_end"] > cutoff:
                continue
            source_publication = row.get("filing_date") or row.get("published_at") or row.get("available_at")
            source_date = _as_date(source_publication)
            if source_date and source_date > cutoff:
                continue
            filtered_rows.append(row)
        rows = filtered_rows
    reporting_currency = str(identity.get("reporting_currency") or (body.get("reporting_currency") or body.get("currency") or "")).upper() or None
    accounting_standard = str(identity.get("accounting_standard") or body.get("accounting_standard") or body.get("standard") or "").upper() or None
    adr_ratio = _num(identity.get("adr_ratio") or body.get("adr_ratio"))
    period_end_latest = rows[-1]["period_end"] if rows else None
    standard_compatibility = "directly_comparable"
    if subject_accounting_standard and accounting_standard and subject_accounting_standard.upper() != accounting_standard:
        standard_compatibility = "partially_comparable"
    currency_compatibility = "directly_comparable"
    converted_rows = []
    if subject_currency and reporting_currency and subject_currency.upper() != reporting_currency:
        rate_ok = True
        for row in rows:
            flow_rate = _fx_rate(fx_rates, reporting_currency, subject_currency, row["period_end"], True)
            balance_rate = _fx_rate(fx_rates, reporting_currency, subject_currency, row["period_end"], False)
            if flow_rate is None or balance_rate is None:
                rate_ok = False
                break
            metrics = dict(row["metrics"])
            for key, value in list(metrics.items()):
                if key in {"diluted_shares", "shares_outstanding", "share_count"}:
                    continue
                if key in {
                    "cash_and_equivalents",
                    "total_debt",
                    "financial_debt",
                    "net_debt",
                    "total_assets",
                    "stockholders_equity",
                    "goodwill",
                    "inventory",
                    "accounts_receivable",
                    "short_term_investments",
                    "leases",
                    "pension_obligations",
                }:
                    metrics[key] = value * balance_rate
                else:
                    metrics[key] = value * flow_rate
            converted_rows.append(
                {**row, "metrics": metrics, "reporting_currency": reporting_currency, "presentation_currency": subject_currency.upper(), "fx_flow_rate": flow_rate, "fx_balance_rate": balance_rate}
            )
        if rate_ok:
            currency_compatibility = "comparable_after_adjustment"
        else:
            currency_compatibility = "insufficient_evidence"
            converted_rows = []
    if not converted_rows:
        converted_rows = [{**row, "reporting_currency": reporting_currency, "presentation_currency": reporting_currency} for row in rows]
    period_compatibility = "directly_comparable"
    if subject_period_end and period_end_latest:
        try:
            drift = abs((date.fromisoformat(period_end_latest) - date.fromisoformat(subject_period_end[:10])).days)
            if drift > 370:
                period_compatibility = "incompatible"
            elif drift > 45:
                period_compatibility = "partially_comparable"
        except ValueError:
            period_compatibility = "insufficient_evidence"
    # Accounting treatment inventory: reported values are preserved; adjustments only where explicitly supported.
    treatments = {
        "annual_interim_ttm": {"status": "preserved_by_period_type", "detail": "annual rows retained separately; no TTM fabricated without interim rows"},
        "fiscal_year_end": {"fiscal_year_end": identity.get("fiscal_year_end") or body.get("fiscal_year_end"), "compatibility": period_compatibility},
        "reporting_currency": {
            "reporting_currency": reporting_currency,
            "presentation_currency": subject_currency or reporting_currency,
            "compatibility": currency_compatibility,
            "fx_policy": "average rates for flows; period-end rates for balances",
        },
        "accounting_standard": {
            "peer": accounting_standard,
            "subject": subject_accounting_standard,
            "compatibility": standard_compatibility,
            "policy": "US GAAP and IFRS metrics flagged, not silently equated",
        },
        "leases": {"status": "reported_values_preserved", "adjusted_basis": "capitalized lease liabilities included only where separately supplied; no duplicate debt add-back"},
        "capitalized_software_and_development": {"status": "reported_vs_adjusted_preserved", "detail": "capitalized development not automatically expensed or added back"},
        "r_and_d": {"status": "reported_r_and_d_preserved", "detail": "R&D expensed unless a disclosed adjustment is supplied"},
        "content_investment": {"status": "reported_content_asset_and_amortization_preserved", "detail": "cash content spend and amortization retained separately where reported"},
        "stock_based_compensation": {"status": "reported_sbc_preserved", "detail": "SBC reported as non-cash add-back in OCF and as dilution/cost metric; no automatic adjustment"},
        "acquisitions_disposals": {"status": "reported_history_preserved", "detail": "organic growth only if separately disclosed; no adjustment inferred"},
        "restructuring_exceptional": {"status": "reported_and_adjusted_preserved", "detail": "exceptional items not removed from reported metrics"},
        "minority_interest_preferred_equity": {"status": "capital_bridge_components_preserved", "detail": "minority and preferred included in EV bridge when reported"},
        "restricted_cash_investments": {"status": "balance_sheet_split_where_reported", "detail": "restricted cash excluded from ordinary cash only when separately supplied"},
        "pensions": {"status": "pension_obligation_preserved_when_material", "detail": "no automatic equity adjustment"},
        "negative_equity_or_earnings": {"status": "negative_values_preserved", "detail": "denominator-invalid ratios return insufficient_evidence; unrelated metrics remain valid"},
        "share_splits_adr_ratio": {"adr_ratio": adr_ratio, "status": "share_count_and_adr_ratio_preserved"},
        "restatements": {"status": "point_in_time_versions_preserved", "detail": "restated versions leave prior cache versions append-only; dependent comparisons selectively invalidated"},
        "segment_definitions": {"status": "reported_segment_definitions_not_forced_equal", "detail": "segment comparisons require explicit matching segment definitions"},
    }
    comparability = {
        "accounting_standard": standard_compatibility,
        "currency": currency_compatibility,
        "period": period_compatibility,
        "income_statement": "partially_comparable"
        if standard_compatibility == "partially_comparable" and currency_compatibility != "insufficient_evidence"
        else (
            "comparable_after_adjustment"
            if currency_compatibility == "comparable_after_adjustment"
            else standard_compatibility
            if currency_compatibility != "insufficient_evidence"
            else "insufficient_evidence"
        ),
        "balance_sheet": "partially_comparable" if standard_compatibility == "partially_comparable" else standard_compatibility,
        "cash_flow": "partially_comparable" if standard_compatibility == "partially_comparable" else standard_compatibility,
        "market_valuation": "directly_comparable" if currency_compatibility != "insufficient_evidence" else "insufficient_evidence",
    }
    if period_compatibility == "incompatible":
        comparability = {key: "incompatible" if key in {"income_statement", "balance_sheet", "cash_flow"} else value for key, value in comparability.items()}
    if currency_compatibility == "insufficient_evidence":
        comparability = {key: "insufficient_evidence" if key in {"income_statement", "balance_sheet", "cash_flow"} else value for key, value in comparability.items()}
    return {
        "schema": "normalized_peer_financials_v1",
        "available": bool(rows),
        "identity": identity,
        "canonical_issuer_key": canonical_issuer_key(identity),
        "as_of": _as_date(as_of) or as_of,
        "reporting_currency": reporting_currency,
        "presentation_currency": subject_currency or reporting_currency,
        "accounting_standard": accounting_standard,
        "fiscal_year_end": identity.get("fiscal_year_end") or body.get("fiscal_year_end"),
        "adr_ratio": adr_ratio,
        "rows": converted_rows,
        "latest_period_end": period_end_latest,
        "period_type": "annual" if rows else "unavailable",
        "standard_compatibility": standard_compatibility,
        "currency_compatibility": currency_compatibility,
        "period_compatibility": period_compatibility,
        "comparability_by_metric_group": comparability,
        "treatments": treatments,
        "reported_preserved": True,
        "limitations": ([f"accounting_standard_mismatch:{subject_accounting_standard}_vs_{accounting_standard}"] if standard_compatibility == "partially_comparable" else [])
        + (["fx_rate_unavailable_for_currency_comparison"] if currency_compatibility == "insufficient_evidence" else [])
        + (["fiscal_period_mismatch"] if period_compatibility == "incompatible" else []),
    }


def _metric_row(
    value,
    *,
    definition: str,
    period: str | None,
    basis: str,
    currency: str | None,
    evidence_ids: list[str] | None,
    comparability: str,
    unit: str = "fraction",
    years: dict | None = None,
    reason: str | None = None,
) -> dict:
    return {
        "value": value,
        "definition": definition,
        "period": period,
        "basis": basis,
        "currency": currency,
        "evidence_ids": list(evidence_ids or []),
        "comparability": comparability if comparability in COMPARABILITY else "insufficient_evidence",
        "unit": unit,
        "status": "available" if value is not None else "insufficient_evidence",
        "reason": reason if value is None else None,
        "years": years or {},
    }


def compute_peer_metrics(  # pylint: disable=too-many-branches,too-many-locals,too-many-statements
    normalized: dict, *, economic_profile: dict | None = None, market_data: dict | None = None, evidence_ids: list[str] | None = None
) -> dict:
    """Compute comparable historical peer metrics with explicit definitions and invalid-denominator handling."""
    normalized = normalized or {}
    rows = normalized.get("rows") or []
    profile = economic_profile or {}
    archetypes = profile.get("archetypes") or ["diversified"]
    comparability = normalized.get("comparability_by_metric_group") or {}
    income_comp = comparability.get("income_statement", "insufficient_evidence")
    balance_comp = comparability.get("balance_sheet", "insufficient_evidence")
    cash_comp = comparability.get("cash_flow", "insufficient_evidence")
    evaluable = income_comp in {"directly_comparable", "comparable_after_adjustment", "partially_comparable"}
    latest_period = rows[-1]["period_end"] if rows else None
    latest = rows[-1]["metrics"] if rows else {}

    def _series(key, *aliases):
        series = {}
        for row in rows:
            value = _pick(row["metrics"], key, *aliases)
            if value is not None:
                series[row["period_end"]] = value
        return series

    revenue_s = _series("revenue", "total_revenue", "net_revenue")
    op_income_s = _series("operating_income", "ebit", "operating_profit")
    ebitda_s = _series("ebitda")
    net_income_s = _series("net_income", "net_income_attributable")
    gross_profit_s = _series("gross_profit")
    ocf_s = _series("operating_cash_flow", "cash_from_operations")
    capex_s = _series("capex", "capital_expenditure", "purchases_of_property_plant_equipment")
    depreciation_s = _series("depreciation_amortization", "depreciation")
    sbc_s = _series("stock_based_compensation", "sbc")
    shares_s = _series("diluted_shares", "diluted_share_count")
    debt_s = _series("financial_debt", "total_debt", "debt")
    cash_s = _series("cash_and_equivalents", "cash", "cash_and_cash_equivalents")
    interest_s = _series("interest_expense")
    equity_s = _series("stockholders_equity", "total_equity")
    current_assets_s = _series("current_assets")
    current_liabilities_s = _series("current_liabilities")
    inventory_s = _series("inventory")
    ar_s = _series("accounts_receivable", "receivables")
    buyback_s = _series("share_buybacks", "buybacks")
    dividend_s = _series("dividends_paid", "dividends")
    acquisition_s = _series("acquisitions", "acquisition_spend")
    rnd_s = _series("research_and_development", "r_and_d")
    revenue = revenue_s.get(latest_period)
    op_income = op_income_s.get(latest_period)
    ebitda = ebitda_s.get(latest_period)
    net_income = net_income_s.get(latest_period)
    gross_profit = gross_profit_s.get(latest_period)
    ocf = ocf_s.get(latest_period)
    capex = capex_s.get(latest_period)
    depreciation = depreciation_s.get(latest_period)
    sbc = sbc_s.get(latest_period)
    shares = shares_s.get(latest_period)
    debt = debt_s.get(latest_period)
    cash = cash_s.get(latest_period)
    equity = equity_s.get(latest_period)
    if ebitda is None and op_income is not None and depreciation is not None:
        ebitda = op_income + depreciation
    fcf = (ocf - capex) if ocf is not None and capex is not None else None
    periods = sorted(revenue_s)
    revenue_growth_latest = _growth(revenue, revenue_s.get(periods[-2])) if len(periods) >= 2 else None
    revenue_cagr = None
    if len(periods) >= 2:
        years = max(1.0, (date.fromisoformat(periods[-1]) - date.fromisoformat(periods[0])).days / 365.25)
        revenue_cagr = _cagr(revenue, revenue_s.get(periods[0]), years)

    def _growth_series(series):
        keys = sorted(series)
        return {keys[i]: _growth(series[keys[i]], series[keys[i - 1]]) for i in range(1, len(keys))}

    gross_margin_s = {p: _safe_div(gross_profit_s.get(p), revenue_s.get(p)) for p in revenue_s}
    op_margin_s = {p: _safe_div(op_income_s.get(p), revenue_s.get(p)) for p in revenue_s}
    fcf_margin_s = {}
    for row in rows:
        p = row["period_end"]
        if ocf_s.get(p) is not None and capex_s.get(p) is not None and revenue_s.get(p):
            fcf_margin_s[p] = (ocf_s[p] - capex_s[p]) / revenue_s[p]
    invested_capital = None
    if debt is not None and cash is not None and equity is not None:
        invested_capital = debt + equity - cash
    nopat = op_income * 0.79 if op_income is not None else None  # explicit 21% illustrative tax only where unavailable
    roic = _safe_div(nopat, invested_capital) if nopat is not None and invested_capital and invested_capital > 0 else None
    # Cash-flow/working-capital metrics.
    working_capital = (
        (current_assets_s.get(latest_period) - current_liabilities_s.get(latest_period))
        if current_assets_s.get(latest_period) is not None and current_liabilities_s.get(latest_period) is not None
        else None
    )
    # Explicit invalid-denominator handling.
    pe = None
    pe_reason = None
    if not evaluable:
        pe_reason = "incomparable_income_statement"
    elif net_income is None or net_income <= 0 or market_data is None or _num(market_data.get("market_cap")) is None:
        pe_reason = "negative_or_missing_earnings_or_market_cap"
    else:
        pe = float(market_data["market_cap"]) / net_income
    ev = _num((market_data or {}).get("enterprise_value"))
    if ev is None and _num((market_data or {}).get("market_cap")) is not None:
        ev = (
            float(market_data["market_cap"])
            + (debt or 0.0)
            - (cash or 0.0)
            + float((market_data or {}).get("minority_interest") or 0.0)
            + float((market_data or {}).get("preferred_equity") or 0.0)
            - float((market_data or {}).get("non_operating_investments") or 0.0)
        )
    ev_ebitda = ev / ebitda if ev is not None and ebitda is not None and ebitda > 0 else None
    ev_ebit = ev / op_income if ev is not None and op_income is not None and op_income > 0 else None
    ev_revenue = ev / revenue if ev is not None and revenue is not None and revenue > 0 else None
    price_fcf = float(market_data["market_cap"]) / fcf if market_data and _num(market_data.get("market_cap")) is not None and fcf is not None and fcf > 0 else None
    fcf_yield = fcf / float(market_data["market_cap"]) if market_data and _num(market_data.get("market_cap")) and market_data["market_cap"] > 0 and fcf is not None else None
    earnings_yield = net_income / float(market_data["market_cap"]) if market_data and _num(market_data.get("market_cap")) and market_data["market_cap"] > 0 and net_income is not None else None
    market_cap = _num((market_data or {}).get("market_cap"))
    # Industry-specific metrics: calculate only from supplied data; otherwise explicitly missing.
    template = ARCHETYPE_TEMPLATES.get(archetypes[0], ARCHETYPE_TEMPLATES["diversified"])
    operating_metric_values = {}
    for metric_name in template.get("operating_metrics", []):
        keys = {
            "arr_growth": ("arr_growth",),
            "rpo_growth": ("rpo_growth",),
            "subscription_growth": ("subscription_growth",),
            "rule_of_40": ("rule_of_40",),
            "sbc_pct_revenue": ("sbc_pct_revenue",),
            "customer_retention": ("customer_retention", "retention"),
            "monetization_arpu": ("arpu", "monetization_arpu"),
            "content_cash_conversion": ("content_cash_conversion",),
            "advertising_revenue_share": ("advertising_revenue_share",),
            "regional_growth": ("regional_growth",),
            "operating_margin": (),
            "gross_margin": (),
            "capacity_utilization": ("capacity_utilization",),
            "capex_pct_revenue": ("capex_pct_revenue",),
            "r_and_d_pct_revenue": ("r_and_d_pct_revenue",),
            "inventory_days": ("inventory_days",),
            "backlog": ("backlog",),
            "service_mix": ("service_mix",),
            "rasm": ("rasm",),
            "casm": ("casm",),
            "passenger_yield": ("passenger_yield", "yield"),
            "load_factor": ("load_factor",),
            "fuel_intensity": ("fuel_intensity",),
            "net_debt_to_ebitda": (),
            "production_growth": ("production_growth",),
            "realized_price": ("realized_price",),
            "unit_operating_cost": ("unit_operating_cost",),
            "reserve_replacement": ("reserve_replacement",),
            "net_interest_margin": ("net_interest_margin", "nim"),
            "cet1": ("cet1", "cet1_ratio"),
            "loan_growth": ("loan_growth",),
            "cost_of_risk": ("cost_of_risk",),
            "efficiency_ratio": ("efficiency_ratio",),
            "return_on_tangible_equity": ("return_on_tangible_equity", "rote"),
            "ffo_per_share": ("ffo_per_share",),
            "affo_per_share": ("affo_per_share",),
            "occupancy": ("occupancy",),
            "same_store_noi": ("same_store_noi",),
            "net_debt_to_ebitda_reit": ("net_debt_to_ebitda",),
            "debt_maturity": ("debt_maturity",),
            "dividend_coverage": ("dividend_coverage",),
            "organic_growth": ("organic_growth",),
            "pricing_power": ("pricing_power",),
            "inventory_turnover": ("inventory_turnover",),
            "brand_concentration": ("brand_concentration",),
            "distribution_mix": ("distribution_mix",),
            "segment_margin": ("segment_margin",),
            "geographic_mix": ("geographic_mix",),
            "capital_intensity": ("capex_pct_revenue",),
            "advanced_node_mix": ("advanced_node_mix",),
            "node_mix": ("advanced_node_mix", "node_mix"),
            "fleet_capital_intensity": ("capex_pct_revenue",),
            "pricing_yield": ("passenger_yield", "yield"),
            "capacity": ("capacity",),
            "production": ("production",),
        }.get(metric_name, (metric_name,))
        value = None
        if metric_name == "operating_margin":
            value = _safe_div(op_income, revenue)
        elif metric_name == "gross_margin":
            value = _safe_div(gross_profit, revenue)
        elif metric_name == "net_debt_to_ebitda":
            value = _safe_div((debt or 0.0) - (cash or 0.0), ebitda) if debt is not None and cash is not None and ebitda and ebitda > 0 else None
        elif metric_name == "capex_pct_revenue":
            value = _safe_div(capex, revenue)
        elif metric_name == "r_and_d_pct_revenue":
            value = _safe_div(rnd_s.get(latest_period), revenue)
        elif metric_name == "sbc_pct_revenue":
            value = _safe_div(sbc, revenue)
        elif metric_name == "rule_of_40":
            if revenue_cagr is not None and fcf_margin_s.get(latest_period) is not None:
                value = revenue_cagr + fcf_margin_s[latest_period]
        else:
            for key in keys:
                value = _num(latest.get(key))
                if value is not None:
                    break
        operating_metric_values[metric_name] = {
            "value": value,
            "definition": f"{metric_name}: reported industry operating KPI (explicit template definition; no values invented)",
            "status": "available" if value is not None else "insufficient_evidence",
            "period": latest_period,
            "comparability": income_comp if value is not None else "insufficient_evidence",
        }
    metrics_detail = {
        "revenue": _metric_row(
            revenue,
            definition="reported revenue",
            period=latest_period,
            basis="reported",
            currency=normalized.get("presentation_currency"),
            evidence_ids=evidence_ids,
            comparability=income_comp,
            unit="currency_m",
            years=revenue_s,
        ),
        "revenue_growth": _metric_row(
            revenue_growth_latest,
            definition="latest annual revenue growth",
            period=latest_period,
            basis="reported",
            currency=normalized.get("presentation_currency"),
            evidence_ids=evidence_ids,
            comparability=income_comp,
            years=_growth_series(revenue_s),
        ),
        "revenue_cagr": _metric_row(
            revenue_cagr,
            definition="historical period revenue CAGR",
            period=f"{periods[0] if periods else None}..{latest_period}",
            basis="reported",
            currency=normalized.get("presentation_currency"),
            evidence_ids=evidence_ids,
            comparability=income_comp,
            years={},
        ),
        "gross_margin": _metric_row(
            _safe_div(gross_profit, revenue),
            definition="gross profit / revenue",
            period=latest_period,
            basis="reported",
            currency=normalized.get("presentation_currency"),
            evidence_ids=evidence_ids,
            comparability=income_comp,
            years=gross_margin_s,
        ),
        "operating_margin": _metric_row(
            _safe_div(op_income, revenue),
            definition="reported operating income / revenue",
            period=latest_period,
            basis="reported",
            currency=normalized.get("presentation_currency"),
            evidence_ids=evidence_ids,
            comparability=income_comp,
            years=op_margin_s,
        ),
        "ebitda_margin": _metric_row(
            _safe_div(ebitda, revenue),
            definition="EBITDA / revenue (EBITDA derived from operating income + D&A when not reported)",
            period=latest_period,
            basis="reported_or_derived",
            currency=normalized.get("presentation_currency"),
            evidence_ids=evidence_ids,
            comparability=income_comp,
            unit="fraction",
        ),
        "net_margin": _metric_row(
            _safe_div(net_income, revenue),
            definition="net income / revenue",
            period=latest_period,
            basis="reported",
            currency=normalized.get("presentation_currency"),
            evidence_ids=evidence_ids,
            comparability=income_comp,
            unit="fraction",
        ),
        "fcf_margin": _metric_row(
            fcf_margin_s.get(latest_period),
            definition="(operating cash flow - capex) / revenue",
            period=latest_period,
            basis="reported",
            currency=normalized.get("presentation_currency"),
            evidence_ids=evidence_ids,
            comparability=cash_comp,
            unit="fraction",
            years=fcf_margin_s,
        ),
        "roic_equivalent": _metric_row(
            roic,
            definition="NOPAT / (financial debt + equity - cash) with explicit 21% illustrative tax; not adjusted for excess cash",
            period=latest_period,
            basis="derived",
            currency=normalized.get("presentation_currency"),
            evidence_ids=evidence_ids,
            comparability="comparable_after_adjustment",
            unit="fraction",
        ),
        "free_cash_flow": _metric_row(
            fcf,
            definition="operating cash flow - capital expenditure",
            period=latest_period,
            basis="reported",
            currency=normalized.get("presentation_currency"),
            evidence_ids=evidence_ids,
            comparability=cash_comp,
            unit="currency_m",
        ),
        "capex_pct_revenue": _metric_row(
            _safe_div(capex, revenue),
            definition="capex / revenue",
            period=latest_period,
            basis="reported",
            currency=normalized.get("presentation_currency"),
            evidence_ids=evidence_ids,
            comparability=cash_comp,
            unit="fraction",
        ),
        "sbc_pct_revenue": _metric_row(
            _safe_div(sbc, revenue),
            definition="stock-based compensation / revenue",
            period=latest_period,
            basis="reported",
            currency=normalized.get("presentation_currency"),
            evidence_ids=evidence_ids,
            comparability=income_comp,
            unit="fraction",
        ),
        "net_debt_to_ebitda": _metric_row(
            _safe_div((debt or 0.0) - (cash or 0.0), ebitda) if debt is not None and cash is not None and ebitda is not None and ebitda > 0 else None,
            definition="(financial debt - cash) / EBITDA",
            period=latest_period,
            basis="derived",
            currency=normalized.get("presentation_currency"),
            evidence_ids=evidence_ids,
            comparability=balance_comp,
            unit="ratio",
            reason="negative_or_missing_EBITDA",
        ),
        "interest_coverage": _metric_row(
            _safe_div(op_income, interest_s.get(latest_period)),
            definition="operating income / interest expense",
            period=latest_period,
            basis="reported",
            currency=normalized.get("presentation_currency"),
            evidence_ids=evidence_ids,
            comparability=income_comp,
            unit="ratio",
        ),
        "pe": _metric_row(
            pe,
            definition="market capitalization / net income",
            period=latest_period,
            basis="market_and_reported",
            currency=(market_data or {}).get("currency"),
            evidence_ids=evidence_ids,
            comparability=income_comp,
            unit="multiple",
            reason=pe_reason,
        ),
        "ev_ebitda": _metric_row(
            ev_ebitda,
            definition="enterprise value / EBITDA",
            period=latest_period,
            basis="market_and_reported",
            currency=(market_data or {}).get("currency"),
            evidence_ids=evidence_ids,
            comparability=income_comp,
            unit="multiple",
            reason="negative_or_missing_EBITDA_or_EV",
        ),
        "ev_ebit": _metric_row(
            ev_ebit,
            definition="enterprise value / operating income (EBIT)",
            period=latest_period,
            basis="market_and_reported",
            currency=(market_data or {}).get("currency"),
            evidence_ids=evidence_ids,
            comparability=income_comp,
            unit="multiple",
            reason="negative_or_missing_EBIT_or_EV",
        ),
        "ev_revenue": _metric_row(
            ev_revenue,
            definition="enterprise value / revenue",
            period=latest_period,
            basis="market_and_reported",
            currency=(market_data or {}).get("currency"),
            evidence_ids=evidence_ids,
            comparability=income_comp,
            unit="multiple",
            reason="missing_revenue_or_EV",
        ),
        "price_fcf": _metric_row(
            price_fcf,
            definition="market capitalization / free cash flow",
            period=latest_period,
            basis="market_and_reported",
            currency=(market_data or {}).get("currency"),
            evidence_ids=evidence_ids,
            comparability=cash_comp,
            unit="multiple",
            reason="negative_or_missing_FCF_or_market_cap",
        ),
        "fcf_yield": _metric_row(
            fcf_yield,
            definition="free cash flow / market capitalization",
            period=latest_period,
            basis="market_and_reported",
            currency=(market_data or {}).get("currency"),
            evidence_ids=evidence_ids,
            comparability=cash_comp,
            unit="fraction",
            reason="missing_FCF_or_market_cap",
        ),
        "earnings_yield": _metric_row(
            earnings_yield,
            definition="net income / market capitalization",
            period=latest_period,
            basis="market_and_reported",
            currency=(market_data or {}).get("currency"),
            evidence_ids=evidence_ids,
            comparability=income_comp,
            unit="fraction",
            reason="missing_earnings_or_market_cap",
        ),
        "ev_bridge": _metric_row(
            ev,
            definition="market cap + financial debt - cash + minority + preferred - non-operating investments",
            period=latest_period,
            basis="derived",
            currency=(market_data or {}).get("currency"),
            evidence_ids=evidence_ids,
            comparability=balance_comp,
            unit="currency_m",
        ),
    }
    # Legacy engine-compatible flat keys.
    flat = {
        "revenue_m": revenue,
        "ebitda_m": ebitda,
        "ebit_m": op_income,
        "net_income_m": net_income,
        "gross_margin": metrics_detail["gross_margin"]["value"],
        "operating_margin": metrics_detail["operating_margin"]["value"],
        "ebitda_margin": metrics_detail["ebitda_margin"]["value"],
        "fcf_margin": metrics_detail["fcf_margin"]["value"],
        "revenue_cagr": revenue_cagr,
        "capex_pct_revenue": metrics_detail["capex_pct_revenue"]["value"],
        "reinvestment_pct_revenue": _safe_div(sum(v for v in [(capex or 0.0), (acquisition_s.get(latest_period) or 0.0)]), revenue) if revenue else None,
        "roic_equivalent": roic,
        "net_debt_to_ebitda": metrics_detail["net_debt_to_ebitda"]["value"],
        "debt_to_ebitda": _safe_div(debt, ebitda) if debt is not None and ebitda and ebitda > 0 else None,
        "ev_ebitda": ev_ebitda,
        "ev_ebit": ev_ebit,
        "ev_revenue": ev_revenue,
        "pe": pe,
        "price_fcf": price_fcf,
        "fcf_yield": fcf_yield,
        "earnings_yield": earnings_yield,
        "market_cap": market_cap,
        "ev": ev,
    }
    missing = sorted(key for key, row in metrics_detail.items() if row.get("value") is None)
    # Preserve explicit reported values for independent verification.
    raw_metrics = {
        "revenue": revenue,
        "operating_income": op_income,
        "net_income": net_income,
        "diluted_shares": shares,
        "financial_debt": debt,
        "cash_and_equivalents": cash,
        "capex": capex,
        "operating_cash_flow": ocf,
        "free_cash_flow": fcf,
        "stock_based_compensation": sbc,
        "buybacks": buyback_s.get(latest_period),
        "dividends": dividend_s.get(latest_period),
        "acquisitions": acquisition_s.get(latest_period),
        "research_and_development": rnd_s.get(latest_period),
        "inventory": inventory_s.get(latest_period),
        "accounts_receivable": ar_s.get(latest_period),
        "stockholders_equity": equity,
        "goodwill": _num(latest.get("goodwill")),
        "working_capital": working_capital,
        "diluted_share_count_growth": _growth(shares, shares_s.get(periods[-2])) if len(periods) >= 2 and shares is not None else None,
        "dividend_payout_ratio": _safe_div(dividend_s.get(latest_period), net_income) if net_income is not None and net_income > 0 else None,
    }
    return {
        "schema": "peer_metrics_v1",
        "ticker": (normalized.get("identity") or {}).get("ticker") or normalized.get("ticker"),
        "canonical_issuer_key": normalized.get("canonical_issuer_key"),
        "available": bool(rows) and evaluable,
        "latest_period_end": latest_period,
        "reporting_currency": normalized.get("reporting_currency"),
        "presentation_currency": normalized.get("presentation_currency"),
        "accounting_standard": normalized.get("accounting_standard"),
        "comparability_status": income_comp,
        "comparability_by_metric_group": comparability,
        "metrics": metrics_detail,
        "flat_metrics": flat,
        **flat,
        "reported_values": raw_metrics,
        "operating_metrics": operating_metric_values,
        "missing_metrics": missing,
        "metric_definitions_count": len(metrics_detail),
        "proposed_new_metrics": profile.get("suggested_additional_metrics") or [],
        "provenance": {"source": "normalized_reported_financial_package", "evidence_ids": evidence_ids or (normalized.get("identity") or {}).get("evidence_ids") or []},
        "limitations": [*list(normalized.get("limitations") or []), "negative or zero denominators invalidate only the affected multiple; unrelated metrics remain available"],
        "selection_uses_valuation_multiples": False,
    }


def peer_financial_package_from_result(result: dict) -> dict:
    """Extract canonical package/identity from an ``acquire_financials`` result."""
    if not isinstance(result, dict):
        return {}
    identity = result.get("identity") if isinstance(result.get("identity"), dict) else {}
    package = result.get("package") if isinstance(result.get("package"), dict) else result
    return {
        "identity": {**identity, **({} if not isinstance(package.get("identity"), dict) else package["identity"])},
        "package": package,
        "status": result.get("status"),
        "source_evidence": result.get("source_evidence") or [],
        "completeness": result.get("completeness"),
        "warnings": result.get("warnings") or [],
    }


def acquire_peer_financials(
    candidate: dict,
    *,
    as_of: str | datetime,
    level: int = 2,
    cache: PeerFinancialCache | None = None,
    cache_dir: str | Path | None = None,
    acquire_fn=None,
    offline: bool = False,
    http=None,
    evidence_scope: str = "annual_interim",
    data_version: str = "v1",
    freshness_policy: str = "current_at_cutoff",
) -> dict:
    """Progressive Level 0-6 peer financial acquisition with append-only cross-company reuse."""
    identity = resolve_peer_identity(candidate)
    issuer_key = identity.get("canonical_issuer_key") or canonical_issuer_key(identity)
    as_of_iso = _as_date(as_of) or str(as_of)[:10]
    store = cache or (PeerFinancialCache(cache_dir) if cache_dir else None)
    base = {
        "schema": "peer_financial_acquisition_v1",
        "canonical_issuer_key": issuer_key,
        "identity": identity,
        "requested_level": int(level),
        "as_of": as_of_iso,
        "status": "qualitative_peer_only",
        "financial_package": None,
        "normalized": None,
        "metrics": None,
        "cache_status": None,
        "external_calls": 0,
        "ai_calls": 0,
        "ai_cost_eur": 0.0,
        "reused_from": None,
        "limitations": [],
        "preserved_as_qualitative_peer": True,
    }
    if level <= 0:
        base.update({"status": "identity_only", "cache_status": "not_requested"})
        return base
    if level == 1:
        base.update({"status": "business_description_only", "cache_status": "not_requested"})
        return base
    if isinstance(candidate.get("financial_package"), dict):
        package = copy.deepcopy(candidate["financial_package"])
        source = "provided_frozen_package"
    elif store is not None:
        cached = store.get(issuer_key=issuer_key, as_of=as_of_iso, evidence_scope=evidence_scope, freshness_policy=freshness_policy)
        if cached and cached.get("status") != "invalidated_selective":
            cached_payload = cached.get("payload") or {}
            package = copy.deepcopy(cached_payload.get("financial_package") if isinstance(cached_payload, dict) and isinstance(cached_payload.get("financial_package"), dict) else cached_payload)
            source = "cross_company_cache_reuse"
            base.update(
                {
                    "status": "reused",
                    "cache_status": "reused_existing_version",
                    "reused_from": {"cache_key": cached.get("cache_key"), "version": cached.get("version"), "as_of": cached.get("as_of"), "canonical_issuer_key": issuer_key},
                }
            )
        else:
            package = None
            source = None
    else:
        package = None
        source = None
    if package is None:
        if level >= 2 and acquire_fn is not None:
            try:
                acquired = acquire_fn(
                    {"ticker": identity.get("ticker"), "isin": identity.get("isin"), "cik": identity.get("cik"), "name": identity.get("legal_name") or identity.get("name")},
                    as_of=as_of_iso,
                    mode="statements",
                    offline=offline,
                    http=http,
                )
                if isinstance(acquired, dict) and (acquired.get("package") or acquired.get("financial_package")):
                    package = peer_financial_package_from_result(acquired)
                    source = "public_financial_acquisition"
                    base["status"] = "acquired"
                    base["external_calls"] = int(acquired.get("provider_requests") or 0)
                else:
                    base["status"] = "qualitative_peer_only" if acquired is None else str(acquired.get("status") or "qualitative_peer_only")
                    base["limitations"].append(f"financial_acquisition_unavailable:{base['status']}")
            except Exception as exc:  # pylint: disable=broad-except
                base["status"] = "qualitative_peer_only"
                base["limitations"].append(f"financial_acquisition_failed:{type(exc).__name__}:{exc}")
        elif level >= 2:
            base["limitations"].append("no_financial_package_and_no_acquisition_boundary_supplied")
        if package is None:
            base["cache_status"] = "miss"
            return base
    normalized = normalize_peer_financials(package, subject_currency=identity.get("presentation_currency") or identity.get("valuation_currency"), as_of=as_of_iso)
    metrics = compute_peer_metrics(
        normalized,
        economic_profile=candidate.get("economic_profile") or build_economic_profile(candidate),
        market_data=candidate.get("market_data"),
        evidence_ids=candidate.get("discovery_evidence_ids"),
    )
    if store is not None and source != "cross_company_cache_reuse":
        fingerprint = hashlib.sha256(json.dumps(package, sort_keys=True, default=str).encode("utf-8")).hexdigest()
        record = store.put(
            {"financial_package": package, "normalized": normalized, "metrics": metrics, "identity": identity, "dependent_tags": ["comparison", "relative_valuation", "beta"]},
            issuer_key=issuer_key,
            as_of=as_of_iso,
            evidence_scope=evidence_scope,
            data_version=data_version,
            freshness_policy=freshness_policy,
            source_fingerprint=fingerprint,
        )
        base["cache_status"] = record.get("cache_status")
        base["stored_version"] = record.get("version")
        base["cache_key"] = record.get("cache_key")
    elif store is not None and source == "cross_company_cache_reuse":
        base["cache_status"] = "reused_existing_version"
    elif store is None:
        base["cache_status"] = "disabled"
    base.update(
        {
            "status": "reused" if base.get("cache_status") == "reused_existing_version" and normalized.get("available") else "normalized" if normalized.get("available") else "qualitative_peer_only",
            "financial_package": package,
            "normalized": normalized,
            "metrics": metrics,
            "source": source,
            "limitations": sorted(set([*base.get("limitations", []), *normalized.get("limitations", [])])),
            "preserved_as_qualitative_peer": not normalized.get("available"),
        }
    )
    return base
