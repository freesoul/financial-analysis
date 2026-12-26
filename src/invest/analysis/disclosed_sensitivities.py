# pylint: disable=line-too-long,missing-function-docstring,too-many-locals,too-many-arguments,too-many-positional-arguments
# ruff: noqa: E501
"""Extract directly disclosed quantitative filing sensitivities into structured dependency proposals."""

from __future__ import annotations

import html
import re

from ..data.sec import SecEdgarClient
from ..errors import EvidenceError, ProviderError, ValidationError

BENCHMARK_KEYS = {
    "brent": {
        "subject": "Brent crude",
        "metric": "price",
        "geography": "global",
        "grade": "dated",
        "unit": "USD_per_bbl",
        "currency": "USD",
        "basis": "spot",
        "time_bucket": "quarterly",
    },
    "henry hub": {
        "subject": "US Henry Hub natural gas",
        "metric": "price",
        "geography": "united states",
        "grade": "benchmark",
        "unit": "USD_per_mmbtu",
        "currency": "USD",
        "basis": "spot",
        "time_bucket": "quarterly",
    },
    "ttf": {
        "subject": "European TTF natural gas",
        "metric": "price",
        "geography": "europe",
        "grade": "benchmark",
        "unit": "EUR_per_mwh",
        "currency": "EUR",
        "basis": "spot",
        "time_bucket": "quarterly",
    },
}

SENSITIVITY_PATTERN = re.compile(
    r"For the year (?P<period_year>20\d{2})\s*,?\s*a\s+\$?(?P<per_amount>\d+(?:\.\d+)?)\s+per\s+(?P<per_unit>[A-Za-z][A-Za-z -]{0,35}?)\s+change in the\s+"
    r"(?P<benchmark>[A-Za-z][A-Za-z0-9 ./&-]{0,40}?)\s+price would have an approximately\s+\$?(?P<amount>[0-9,]+(?:\.\d+)?)\s*"
    r"(?P<scale>million|billion|thousand)?\s+annual\s+(?P<tax_basis>after-tax|pre-tax)\s+effect on\s+(?P<scope>[^.]{3,220}?)\s+earnings"
    r"(?:,\s*excluding(?P<exclusion>[^.]{0,160}))?",
    re.IGNORECASE,
)

USD_PER_UNIT = {
    "bbl": 1.0,
    "barrel": 1.0,
    "mmbtu": 1.0,
    "million metric british thermal unit": 1.0,
    "million metric british thermal units": 1.0,
    "mwh": 1.0,
    "megawatt hour": 1.0,
    "megawatt-hour": 1.0,
}


def _clean_text(raw: bytes) -> str:
    text = raw.decode("utf-8", "replace")
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text).replace("\xa0", " ")
    return re.sub(r"\s+", " ", text)


def _scale_amount(value: str, scale: str | None) -> float:
    amount = float(value.replace(",", ""))
    scale_l = str(scale or "").lower()
    if scale_l == "billion":
        return amount * 1000.0
    if scale_l == "million":
        return amount
    if scale_l == "thousand":
        return amount / 1000.0
    return amount


def parse_disclosed_sensitivities(text: str, *, source_url: str | None = None) -> list[dict]:
    """Parse generic quantified price-to-earnings sensitivities from cleaned filing text."""
    results = []
    seen = set()
    for match in SENSITIVITY_PATTERN.finditer(text):
        benchmark_raw = match.group("benchmark").strip()
        benchmark_key = next((key for key in BENCHMARK_KEYS if key in benchmark_raw.lower()), None)
        if not benchmark_key:
            continue
        unit_raw = match.group("per_unit").strip().lower()
        if not any(token in unit_raw for token in ("barrel", "bbl", "mmbtu", "mwh", "megawatt")):
            continue
        per_amount = float(match.group("per_amount"))
        amount_m = _scale_amount(match.group("amount"), match.group("scale"))
        if per_amount <= 0:
            continue
        # Normalise sensitivity to per-one benchmark unit (e.g. $1/bbl); unit conversion kept explicit.
        sensitivity_per_unit = amount_m / per_amount
        scope = re.sub(r"\s+", " ", match.group("scope")).strip()
        exclusion = re.sub(r"\s+", " ", match.group("exclusion") or "").strip()
        tax_basis = "after_tax" if match.group("tax_basis").lower() == "after-tax" else "pre_tax"
        key_id = (benchmark_key, round(sensitivity_per_unit, 6), match.group("period_year"), scope.lower())
        if key_id in seen:
            continue
        seen.add(key_id)
        mile_price_unit = "USD_per_bbl" if benchmark_key == "brent" else ("USD_per_mmbtu" if benchmark_key == "henry hub" else "EUR_per_mwh")
        results.append(
            {
                "benchmark": benchmark_raw,
                "benchmark_factor_key": BENCHMARK_KEYS[benchmark_key],
                "factor_unit": BENCHMARK_KEYS[benchmark_key]["unit"],
                "period_year": int(match.group("period_year")),
                "period_type": "annual",
                # The filing sensitivity is an annual flow for the stated
                # year; any conversion to the quarterly model period must
                # be recorded explicitly downstream (see proposals below).
                "period_basis": "annual",
                "source_period_basis": "annual",
                "supported_period_type": "annual",
                "supported_period_year": int(match.group("period_year")),
                "supported_duration_months": 12,
                "per_amount": per_amount,
                "per_unit": unit_raw,
                "amount_m": amount_m,
                "sensitivity_per_unit_m": sensitivity_per_unit,
                "sensitivity_units": f"million_{BENCHMARK_KEYS[benchmark_key]['currency']}_per_{mile_price_unit}",
                "tax_basis": tax_basis,
                "financial_metric": "after_tax_earnings" if tax_basis == "after_tax" else "pre_tax_earnings",
                "scope": scope,
                "scope_is_consolidated": not any(term in scope.lower() for term in ("upstream", "downstream", "segment", "equity company", "equity companies", "chemical")),
                "exclusions": exclusion,
                "quote": match.group(0).strip(),
                "source_url": source_url,
                "approximate_language": "approximately" in match.group(0).lower(),
                "limitations": [
                    "Filing labels the sensitivity approximate; no explicit low/high range is disclosed.",
                    f"Disclosed scope: {scope}; not necessarily the consolidated company total.",
                    f"Excludes: {exclusion or 'not specified'}; taxes/government take, price lags, volumes, derivatives and hedging may alter realized outcomes.",
                    f"Disclosed period basis is annual for {int(match.group('period_year'))} (supported duration 12 months); applying the sensitivity beyond that period is extrapolation beyond the supported period, not disclosed permanent validity.",
                ],
            }
        )
    return results


def extract_disclosed_sensitivities(
    sec: SecEdgarClient,
    annual_filing: dict | None,
    *,
    max_chars: int = 1_200_000,
) -> dict:
    if not annual_filing or annual_filing.get("form") not in {"10-K", "20-F", "40-F"}:
        return {"available": False, "reason": "no_annual_filing_10k_or_20f", "sensitivities": [], "errors": []}
    cik = str(annual_filing.get("cik") or "").lstrip("0") or str(annual_filing.get("cik") or "")
    document = annual_filing.get("primary_document")
    if not cik or not document or not annual_filing.get("accession"):
        return {"available": False, "reason": "incomplete_annual_filing_metadata", "sensitivities": [], "errors": []}
    try:
        raw, _ = sec.fetch_filing_document(cik, annual_filing["accession"], document)
        text = _clean_text(raw)
        sensitivities = parse_disclosed_sensitivities(text[:max_chars], source_url=annual_filing.get("source_url"))
    except (EvidenceError, ProviderError, ValidationError, ValueError, OSError) as exc:
        return {"available": False, "reason": f"{type(exc).__name__}: {exc}", "sensitivities": [], "errors": [str(exc)]}
    return {
        "available": bool(sensitivities),
        "source": {
            "filing": annual_filing,
            "text_chars_scanned": min(len(text), max_chars),
            "source_url": annual_filing.get("source_url"),
        },
        "sensitivities": sensitivities,
        "errors": [],
    }


def disclosed_proposals_for_company(company_id: str, unit: str, reporting_currency: str, sensitivities: list[dict], evidence_by_id: dict, *, registry=None) -> list[dict]:
    """Build method-A direct-sensitivity dependency proposals preserving metric, tax, scope and period."""
    proposals = []
    factor_lookup = {}
    if registry is not None:
        from ..dependencies.factors import FactorKey  # pylint: disable=import-outside-toplevel

        for factor in registry.factors():
            if isinstance(factor.key, dict):
                factor_lookup[FactorKey.from_dict(factor.key).normalized().canonical_id] = factor.factor_id
    for sensitivity in sensitivities:
        evidence_id = sensitivity.get("evidence_id")
        if not evidence_id or evidence_id not in evidence_by_id:
            continue
        currency = sensitivity.get("benchmark_factor_key", {}).get("currency")
        if currency and currency != reporting_currency:
            # Keep non-reporting-currency sensitivity visible but do not apply without FX bridge.
            continue
        factor_id = None
        if registry is not None:
            from ..dependencies.factors import FactorKey  # pylint: disable=import-outside-toplevel

            canonical = FactorKey.from_dict(sensitivity["benchmark_factor_key"]).normalized().canonical_id
            factor_id = factor_lookup.get(canonical)
        if not factor_id:
            continue
        if sensitivity.get("financial_metric") == "after_tax_earnings":
            financial_line = "upstream_earnings_after_tax" if "upstream" in sensitivity.get("scope", "").lower() else "after_tax_income"
            if not sensitivity.get("scope_is_consolidated"):
                financial_line = "upstream_earnings_after_tax"
        else:
            financial_line = "operating_profit"
        sensitivity_value = float(sensitivity["sensitivity_per_unit_m"])
        input_name = "disclosed_annual_sensitivity_m"
        proposal = {
            "dependency_id": f"{factor_id.replace('.', '_')}_disclosed_{financial_line}",
            "existing_factor_id": factor_id,
            "factor_name": sensitivity["benchmark"],
            "effect_node": f"{company_id}.net_income" if "earnings" in sensitivity["financial_metric"] else f"{company_id}.operating_profit",
            "effect_unit": unit,
            "financial_line": financial_line,
            "mechanism": f"Directly disclosed filing sensitivity: {sensitivity['quote']}",
            "direction": "positive",
            "estimation_method": "A_direct_disclosed_sensitivity",
            "formula": f"{input_name} / quarters_per_year",
            "inputs": [
                {
                    "name": input_name,
                    "low": sensitivity_value,
                    "base": sensitivity_value,
                    "high": sensitivity_value,
                    "unit": unit,
                    "evidence_ids": [evidence_id],
                    "assumption": False,
                    "note": f"Annual {sensitivity['tax_basis']} sensitivity per ${sensitivity['per_amount']:.0f}/{sensitivity['per_unit']} {sensitivity['benchmark']} move; quarterly conversion divides annual effect by four.",
                }
            ],
            "assumptions": [
                "Disclosed annual sensitivity converted to quarterly model flow using quarters_per_year=4; filed period is annual and forward-year scoped.",
                "Disclosed sensitivity is approximate; no explicit low/high range was provided, so point estimate carries approximation caveat.",
            ],
            "evidence_ids": [evidence_id],
            "confidence": "medium",
            "causal_status": "directly_disclosed_sensitivity_with_metric_scope_period_limitations",
            "limitations": [
                *list(sensitivity.get("limitations") or []),
                "Disclosed scope is partial/segment-level where noted; applying to consolidated valuation is a labelled partial-scope proxy, not proof that unmentioned segments have zero exposure or offsetting effects.",
                "Sensitivity excludes derivatives/hedging and may be forward-year guidance rather than a permanent long-run coefficient.",
            ],
            "missing_information": ["Consolidated-scope bridge across downstream/chemical/equity segments and derivative/hedge offsets"],
            "materiality": {"criticality": "high", "uncertainty": "approximate filing disclosure"},
            "scope": sensitivity.get("scope"),
            # Explicit period basis on both sides of the conversion: the
            # filing source is annual; the computed edge sensitivity (after
            # ``disclosed_annual_sensitivity_m / quarters_per_year``) is a
            # quarterly model-period flow.  The estimator must preserve both
            # on the edge and in its calculation audit.
            "period_basis": "quarterly",
            "source_period_basis": "annual",
            "period_basis_conversion": {
                "from_period_basis": "annual",
                "to_period_basis": "quarterly",
                "factor": 0.25,
                "formula": f"{input_name} / quarters_per_year",
                "annual_sensitivity_per_unit_m": sensitivity_value,
                "model_period_sensitivity_per_unit_m": sensitivity_value / 4.0,
            },
            "period_applicability": {
                "supported_period_type": "annual",
                "supported_period_year": sensitivity.get("period_year"),
                "supported_duration_months": 12,
                "classification": "supported_for_filed_year; application beyond 12 months is extrapolation_beyond_supported_period",
            },
            "period": {
                "period_type": "annual",
                "source_period_basis": "annual",
                "period_basis": "quarterly",
                "model_period_basis": "quarterly",
                "year": sensitivity.get("period_year"),
                "quarters_per_year": 4,
            },
            "tax_basis": sensitivity.get("tax_basis"),
            "financial_metric": sensitivity.get("financial_metric"),
            "disclosed_sensitivity": sensitivity,
            "evidence_class": "disclosed_quantitative_sensitivity",
            "status": "validated_disclosed_sensitivity",
            "duration_periods": 4,
            "lag_periods": 0,
            "research_origin": "direct_filing_disclosure",
        }
        proposals.append(proposal)
    return proposals
