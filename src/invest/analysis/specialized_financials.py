"""Business-model-specific financial evidence extraction (Milestone 7.5.2B WP12).

Deterministic primary-document extraction for REIT FFO/AFFO disclosures. No values are
manufactured from unexplained adjustments; reported figures are reconciled to disclosed components
and to per-share amounts where both are present.
"""

# pylint: disable=too-many-branches,too-many-statements

from __future__ import annotations

import re
from typing import Any


def _num(text: str) -> float | None:
    cleaned = text.strip().replace(",", "").replace("$", "").replace("%", "").replace("(", "-").replace(")", "")
    cleaned = cleaned.replace("—", "").replace("-", "-", 1)
    try:
        return float(cleaned)
    except ValueError:
        return None


def extract_reit_ffo_affo(plain_text: str) -> dict:
    """Extract reported FFO/AFFO and reconcile annual FFO components when present."""
    result: dict = {"found": False}
    ffo_match = None
    for candidate in re.finditer(r"FFO available to common stockholders\s*\$?\s*([\d,]+(?:\.\d+)?)", plain_text, re.IGNORECASE):
        context = plain_text[max(0, candidate.start() - 1800) : candidate.end() + 600]
        if "in millions" in context.casefold() and ("years ended" in context.casefold() or "months ended" in context.casefold()):
            ffo_match = candidate
            break
    if ffo_match is None:
        # Alternate issuer presentation: "FFO (as defined by NAREIT) attributable to <issuer>".
        alt = re.search(
            r"\bFFO(?:\s*\(as defined by NAREIT\))?\s+attributable to [^$]{0,120}\$\s*[^\d]*([\d,]+)",
            plain_text,
            re.IGNORECASE,
        )
        if alt:
            raw_value = _num(alt.group(1))
            if raw_value is not None:
                scale = 1000.0 if raw_value > 10000 else 1.0
                result["found"] = True
                result["presentation"] = "issuer_attributable_ffo_table"
                result["ffo_available_to_common_m"] = raw_value / scale
                period = re.search(r"Years\s+[Ee]nded\s+December\s+31,\s*(\d{4})", plain_text)
                if period:
                    result["period_kind"] = "annual"
                    result["period_end"] = f"{period.group(1)}-12-31"
                result["evidence"] = plain_text[max(0, alt.start() - 200) : alt.end() + 200][:500]
                affo_alt = re.search(
                    r"\bAFFO\s+attributable to [^$]{0,120}\$\s*[^\d]*([\d,]+)",
                    plain_text,
                    re.IGNORECASE,
                )
                if affo_alt:
                    affo_value = _num(affo_alt.group(1))
                    if affo_value is not None:
                        result["affo_available_to_common_m"] = affo_value / scale
                        result["affo_evidence"] = plain_text[max(0, affo_alt.start() - 160) : affo_alt.end() + 160][:400]
                result["ffo_reconciliation"] = {
                    "status": "disclosed_only",
                    "reported_ffo_m": result["ffo_available_to_common_m"],
                    "basis": "issuer-reported NAREIT FFO and AFFO table; detailed component reconciliation not parsed from this presentation",
                    "note": "Reported figures retained with provenance; no balancing adjustment.",
                }
                result["reconciliation_ready"] = True
                return result
        return result
    result["found"] = True
    context_before = plain_text[max(0, ffo_match.start() - 2400) : ffo_match.start()]
    table_block = plain_text[max(0, ffo_match.start() - 6500) : ffo_match.end() + 2400]
    period_match = re.findall(r"Years ended December 31,\s*(\d{4})", context_before, re.IGNORECASE)
    if period_match:
        result["period_kind"] = "annual"
        result["period_end"] = f"{period_match[-1]}-12-31"
    else:
        quarter = re.search(r"(Three|Nine) months ended\s+([A-Z][a-z]+ \d{1,2},\s*\d{4})", context_before, re.IGNORECASE)
        if quarter:
            result["period_kind"] = "quarter" if quarter.group(1).lower() == "three" else "ytd"
            result["period_end_text"] = quarter.group(2)
    result["ffo_available_to_common_m"] = _num(ffo_match.group(1))
    result["evidence"] = plain_text[max(0, ffo_match.start() - 250) : ffo_match.end() + 300][:600]
    for key, pattern in (
        ("ffo_per_share", r"FFO per common share[^$]{0,80}\$?\s*([\d.]+)"),
        ("normalized_ffo_m", r"Normalized FFO available to common stockholders\s*\$?\s*([\d,]+(?:\.\d+)?)"),
        ("normalized_ffo_per_share", r"Normalized FFO per common share[^$]{0,80}\$?\s*([\d.]+)"),
    ):
        match = re.search(pattern, table_block, re.IGNORECASE)
        if match:
            result[key] = _num(match.group(1))
    affo_match = None
    for candidate in re.finditer(r"AFFO available to common stockholders\s*\$?\s*([\d,]+(?:\.\d+)?)", plain_text, re.IGNORECASE):
        context = plain_text[max(0, candidate.start() - 1200) : candidate.end() + 500]
        if "in millions" in context.casefold() and ("years ended" in context.casefold() or "months ended" in context.casefold()):
            affo_match = candidate
            break
    if affo_match:
        result["affo_available_to_common_m"] = _num(affo_match.group(1))
        affo_block = plain_text[max(0, affo_match.start() - 600) : affo_match.end() + 1200]
        per_share = re.search(r"AFFO per common share[^$]{0,80}\$?\s*([\d.]+)", affo_block, re.IGNORECASE)
        if per_share:
            result["affo_per_share"] = _num(per_share.group(1))
        result["affo_evidence"] = plain_text[max(0, affo_match.start() - 180) : affo_match.end() + 260][:500]
    # Find the detailed FFO reconciliation table (usually in thousands) near the summary table.
    detailed_ffo_value = None
    detail_block = ""
    for candidate in re.finditer(r"FFO available to common stockholders\s*\$?\s*([\d,]+)", plain_text[ffo_match.end() :], re.IGNORECASE):
        value = _num(candidate.group(1))
        if value is not None and value > 10000:
            detailed_ffo_value = value
            absolute = ffo_match.end() + candidate.start()
            net_income_anchor = plain_text.rfind("Net income available to common stockholders", 0, absolute)
            start_pos = net_income_anchor if net_income_anchor >= 0 and absolute - net_income_anchor < 5000 else max(0, absolute - 3500)
            detail_block = plain_text[start_pos : absolute + 1200]
            break
    components = {
        "net_income_available_to_common_m": r"Net income available to common stockholders\s*\$?\s*([\d,]+)",
        "depreciation_amortization_real_estate_m": r"Depreciation and amortization(?! of)\s*\$?\s*([\d,]+)",
        "depreciation_ffe_m": r"Depreciation of furniture[^()]{0,80}\(?\s*([\d,]+)",
        "real_estate_impairment_m": r"Provisions for impairment of real estate\s*\$?\s*([\d,]+)",
        "gain_on_real_estate_sales_m": r"Gain on sales of real estate[^()]{0,40}\(?\s*([\d,]+)",
        "proportionate_unconsolidated_adjustments_m": r"Proportionate share of adjustments for unconsolidated entities\s*\$?\s*([\d,]+)",
        "ffo_adjustments_nci_m": r"FFO adjustments allocable to noncontrolling interests[^()]{0,30}\(?\s*([\d,]+)",
    }
    reconciliation: dict[str, Any] = {}
    scale_factor = 1.0
    reported_summary = result.get("ffo_available_to_common_m")
    if detailed_ffo_value is not None and reported_summary:
        ratio = detailed_ffo_value / reported_summary
        if 100.0 <= abs(ratio) <= 100000.0:
            scale_factor = 1000.0
    for key, pattern in components.items():
        match = re.search(pattern, detail_block or table_block, re.IGNORECASE)
        if not match:
            continue
        value = _num(match.group(1))
        if value is not None:
            reconciliation[key] = value / scale_factor
    if "net_income_available_to_common_m" in reconciliation and "depreciation_amortization_real_estate_m" in reconciliation:
        computed = (
            reconciliation["net_income_available_to_common_m"]
            + reconciliation["depreciation_amortization_real_estate_m"]
            - reconciliation.get("depreciation_ffe_m", 0.0)
            + reconciliation.get("real_estate_impairment_m", 0.0)
            - reconciliation.get("gain_on_real_estate_sales_m", 0.0)
            + reconciliation.get("proportionate_unconsolidated_adjustments_m", 0.0)
            - reconciliation.get("ffo_adjustments_nci_m", 0.0)
        )
        reported = result.get("ffo_available_to_common_m")
        residual = computed - reported if reported is not None else None
        tolerance = max(1.0, 0.005 * abs(reported or computed))
        result["ffo_reconciliation"] = {
            "components_m": reconciliation,
            "computed_ffo_m": round(computed, 3),
            "reported_ffo_m": reported,
            "residual_m": round(residual, 3) if residual is not None else None,
            "tolerance_m": round(tolerance, 3),
            "status": ("reconciled" if residual is not None and abs(residual) <= tolerance else "disclosed_only" if reported is None else "material_difference"),
            "basis": (
                "reported FFO = net income available to common + real-estate D&A - FF&E depreciation + real-estate impairments - real-estate gains + unconsolidated adjustments - NCI adjustments"
            ),
            "scale_factor_applied": scale_factor,
            "note": "No balancing plug; residual reported with tolerance based on reported scale.",
        }
    result["per_share_consistency"] = {}
    for prefix in ("ffo", "normalized_ffo", "affo"):
        amount = result.get(f"{prefix}_available_to_common_m")
        per_share = result.get(f"{prefix}_per_share")
        if amount is not None and per_share:
            implied_shares = amount / per_share
            result["per_share_consistency"][prefix] = {
                "amount_m": amount,
                "per_share": per_share,
                "implied_diluted_shares_m": round(implied_shares, 3) if implied_shares else None,
            }
    result["reconciliation_ready"] = bool(result.get("ffo_available_to_common_m") is not None)
    return result


__all__ = ["extract_reit_ffo_affo"]
