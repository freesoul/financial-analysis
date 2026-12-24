# pylint: disable=line-too-long,too-many-locals,too-many-branches,too-many-statements,too-many-return-statements
"""Milestone 7.3.1 — research coverage reconciliation and expected-return distribution.

Produces two complementary reports over the *same* assessment set:

* :func:`coverage_report` — per-capability coverage counted by issuer count and by NAV, so a
  capability (e.g. independent valuation) is acknowledged on its own even when another (e.g.
  guidance) is missing. Nothing requires every capability before an individual capability counts.
  It also separates *company-specific* evidence from generic market-baseline substitution.

* :func:`expected_return_distribution` — the cross-sectional distribution of security expected
  returns actually fed to the optimiser: company-specific fundamental returns, valuation-convergence
  contributions, generic market-baseline assumptions, asset-class assumptions, missing/refused
  estimates, confidence-adjusted (post-shrinkage) inputs, and the final optimiser inputs. This is
  how we verify the counterfactual reconciliation is not an artefact of identical returns or
  identifier mismatches.
"""

from __future__ import annotations

CAPABILITIES = (
    "identified",
    "financial_statements",
    "financial_diagnostics",
    "management_assessed",
    "guidance_assessed",
    "dependencies_assessed",
    "independent_valuation",
    "expected_shareholder_return",
    "purchase_permission",
    "implementable_security_decision",
)

_COMPONENT_TO_CAPABILITY = {
    "financial_statements": ("financial_performance",),
    "financial_diagnostics": ("financial_performance", "valuation_uncertainty"),
    "management_assessed": ("management_integrity",),
    "guidance_assessed": ("guidance_credibility",),
    "dependencies_assessed": ("economic_exposure",),
    "independent_valuation": ("intrinsic_valuation",),
}


def _num(value):
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _holding_value(assessments: list[dict], base: dict | None, nav: float) -> dict[str, float]:
    """Map issuer_id -> NAV value (fraction) from listings or the investable base holdings."""
    values: dict[str, float] = {}
    for assessment in assessments:
        issuer_id = str(assessment.get("issuer_id"))
        total = sum(float(row.get("market_value_base") or 0.0) for row in assessment.get("listings") or [])
        values[issuer_id] = values.get(issuer_id, 0.0) + total
    if base:
        for _asset_id, holding in (base.get("holdings") or {}).items():
            issuer_id = str(holding.get("issuer_id") or "")
            if issuer_id:
                values[issuer_id] = values.get(issuer_id, 0.0) + float(holding.get("value_base") or 0.0)
    if nav > 0:
        return {issuer_id: value / nav for issuer_id, value in values.items()}
    return {issuer_id: 0.0 for issuer_id in values}


def _capability_available(assessment: dict, capability: str) -> bool:
    if capability == "identified":
        return bool(assessment.get("issuer_id"))
    components = assessment.get("components") or {}
    if capability in _COMPONENT_TO_CAPABILITY:
        return all((components.get(name) or {}).get("state") in {"available", "partial"} for name in _COMPONENT_TO_CAPABILITY[capability])
    if capability == "expected_shareholder_return":
        return bool((assessment.get("expected_return_bounded") or {}).get("company_specific"))
    return False


def coverage_report(
    assessments: list[dict],
    *,
    base: dict | None = None,
    permissions_by_issuer: dict[str, dict] | None = None,
    decisions: dict | None = None,
    eligible_nav: float | None = None,
) -> dict:
    """Per-capability coverage counted by issuer count and NAV, plus company-specific vs baseline."""
    permissions_by_issuer = permissions_by_issuer or {}
    nav = _num((base or {}).get("nav")) or 0.0
    values = _holding_value(assessments, base, nav)
    total_value = sum(values.values()) or 1.0
    decision_rows = (decisions or {}).get("decisions") or []
    issuers_with_decision = {str(d.get("issuer_id")) for d in decision_rows if d.get("classification") not in {None, "insufficient evidence"}}

    rows = []
    for assessment in assessments:
        issuer_id = str(assessment.get("issuer_id"))
        perm = permissions_by_issuer.get(issuer_id) or {}
        inc = ((perm.get("actions") or {}).get("increase_existing_position") or {}).get("permission")
        purchase_ok = inc in {"permitted", "permitted_with_conditions"}
        flags = {
            "identified": bool(issuer_id),
            "financial_statements": _capability_available(assessment, "financial_statements"),
            "financial_diagnostics": _capability_available(assessment, "financial_diagnostics"),
            "management_assessed": _capability_available(assessment, "management_assessed"),
            "guidance_assessed": _capability_available(assessment, "guidance_assessed"),
            "dependencies_assessed": _capability_available(assessment, "dependencies_assessed"),
            "independent_valuation": _capability_available(assessment, "independent_valuation"),
            "expected_shareholder_return": bool((assessment.get("expected_return_bounded") or {}).get("company_specific")),
            "purchase_permission": purchase_ok,
            "implementable_security_decision": issuer_id in issuers_with_decision,
        }
        rows.append((issuer_id, assessment.get("ticker"), values.get(issuer_id, 0.0), flags))

    table = {}
    total_count = len(rows)
    for capability in CAPABILITIES:
        count = sum(1 for _iid, _t, _v, flags in rows if flags[capability])
        value = sum(v for _iid, _t, v, flags in rows if flags[capability])
        table[capability] = {
            "issuers": count,
            "issuers_fraction": round(count / total_count, 4) if total_count else None,
            "nav_fraction": round(value / total_value, 4) if total_value else None,
        }
    # Company-specific vs baseline expected return.
    company_specific = [r for r in rows if r[3]["expected_shareholder_return"]]
    baseline_only = [r for r in rows if not r[3]["expected_shareholder_return"]]
    return {
        "issuers_assessed": total_count,
        "total_nav": nav,
        "eligible_nav": eligible_nav,
        "capabilities": table,
        "company_specific_expected_return": {
            "issuers": len(company_specific),
            "issuers_fraction": round(len(company_specific) / total_count, 4) if total_count else None,
            "nav_fraction": round(sum(r[2] for r in company_specific) / total_value, 4) if total_value else None,
        },
        "baseline_or_missing_expected_return": {
            "issuers": len(baseline_only),
            "issuers_fraction": round(len(baseline_only) / total_count, 4) if total_count else None,
            "nav_fraction": round(sum(r[2] for r in baseline_only) / total_value, 4) if total_value else None,
        },
        "note": (
            "Each capability is acknowledged independently (a company with statements/red-flag diagnostics but no "
            "valuation keeps its diagnostics). NAV fractions use holding value over accounting NAV. A generic "
            "market-baseline expected return is NOT counted as company-specific research."
        ),
    }


def _percentiles(values: list[float]) -> dict:
    if not values:
        return {"count": 0}
    ordered = sorted(values)
    n = len(ordered)

    def pct(p):
        idx = min(n - 1, max(0, round(p * (n - 1))))
        return ordered[idx]

    return {
        "count": n,
        "min": ordered[0],
        "p10": pct(0.10),
        "p25": pct(0.25),
        "median": pct(0.50),
        "p75": pct(0.75),
        "p90": pct(0.90),
        "max": ordered[-1],
        "mean": sum(ordered) / n,
        "stdev": (sum((x - sum(ordered) / n) ** 2 for x in ordered) / n) ** 0.5,
    }


def expected_return_distribution(assessments: list[dict], optimizer_result: dict | None = None) -> dict:
    """Cross-sectional distribution of expected returns by provenance (finding B validation)."""
    company_fundamental = []
    convergence = []
    company_total = []
    baseline = []
    refused = 0
    by_basis = {}
    for assessment in assessments:
        bounded = assessment.get("expected_return_bounded") or {}
        rate = _num(bounded.get("expected_return"))
        basis = bounded.get("basis") or ("company_valuation" if bounded.get("available") and not bounded.get("fallback_applied") else "market_baseline_fallback")
        by_basis[basis] = by_basis.get(basis, 0) + 1
        if not bounded.get("available") or rate is None:
            refused += 1
            continue
        if bounded.get("company_specific"):
            company_total.append(rate)
            fc = _num(bounded.get("fundamental_component"))
            cc = _num(bounded.get("convergence_component"))
            if fc is not None:
                company_fundamental.append(fc)
            if cc is not None:
                convergence.append(cc)
        else:
            baseline.append(rate)
    optimiser_inputs = []
    if optimizer_result:
        optimiser_inputs = [v for _a, v in (optimizer_result.get("expected_returns_used") or {}).items() if v is not None]
    return {
        "company_specific_fundamental": _percentiles(company_fundamental),
        "valuation_convergence_contribution": _percentiles(convergence),
        "company_specific_total": _percentiles(company_total),
        "market_baseline_assumption": _percentiles(baseline),
        "refused_or_missing": refused,
        "by_basis_count": by_basis,
        "optimiser_inputs_confidence_adjusted": _percentiles(optimiser_inputs),
        "note": (
            "company_specific_fundamental is the DCF roll-forward business return (before convergence); "
            "valuation_convergence_contribution is the convergence part; market_baseline_assumption are generic "
            "assumptions for unassessed names (never counted as company research); optimiser_inputs are the "
            "post-shrinkage values actually fed to the solver."
        ),
    }


__all__ = [
    "CAPABILITIES",
    "coverage_report",
    "expected_return_distribution",
]
