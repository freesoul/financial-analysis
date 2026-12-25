"""Statement component reconstruction for independent component testing (Milestone 7.5.2 WP9/WP11/WP12)."""

from __future__ import annotations

from ..statements.inline_statements import assess_statement_completeness, reconcile_inline_statements


def _value(actuals: dict, *keys: str) -> tuple[float | None, str | None]:
    for key in keys:
        if actuals.get(key) is not None:
            return float(actuals[key]), key
    return None, None


def _claim_state(actuals: dict, statuses: dict, keys: tuple[str, ...], *, suppressed_key: str | None = None) -> dict:
    for key in keys:
        status = str(statuses.get(key) or "")
        if "stale" in status or (suppressed_key and suppressed_key == key):
            return {"state": "stale", "source_key": key, "evidence_status": status or "stale_observation"}
        if "conflict" in status or "material_difference" in status:
            return {"state": "conflicting", "source_key": key, "evidence_status": status}
        if actuals.get(key) is not None:
            value = actuals[key]
            low_status = status.lower()
            if key in statuses:
                if "derived" in low_status:
                    state = "derived"
                elif float(value) == 0.0 and ("zero" in low_status or "reported" in low_status or "verified" in low_status):
                    state = "explicitly_disclosed_zero"
                elif "verified" in low_status or "reported" in low_status:
                    state = "verified"
                else:
                    state = status
            else:
                state = "explicitly_disclosed_zero" if float(value) == 0.0 else "verified"
            return {"state": state, "source_key": key, "value_m": float(value), "evidence_status": status or "observed"}
    return {"state": "missing_and_unresolved", "source_key": None}


def _business_model(actuals: dict) -> str:
    if any(actuals.get(key) is not None for key in ("customer_deposits", "loans_and_advances_to_customers", "debt_securities")):
        return "bank"
    if actuals.get("revenues_from_continuing_activities") is not None and actuals.get("gross_operating_income_from_continuing_activities") is not None:
        return "bank"
    if any("real_estate" in str(actuals.get(key) or "").lower() for key in ("sector", "industry")) or "reit" in str(actuals.get("business_model") or "").lower():
        return "reit"
    return "industrial"


def reconstruct_debt(actuals: dict, statuses: dict | None = None) -> dict:
    """Reconstruct financial debt claims and reconcile components to reported total debt."""
    statuses = statuses if isinstance(statuses, dict) else actuals.get("claim_statuses") or {}
    business_model = _business_model(actuals)
    current, current_key = _value(actuals, "current_financial_debt", "short_term_borrowings", "short_term_debt")
    long_term, long_term_key = _value(actuals, "long_term_financial_debt", "long_term_debt_total", "long_term_debt_noncurrent", "long_term_debt")
    leases, lease_key = _value(actuals, "lease_liabilities", "operating_lease_liabilities", "finance_lease_liabilities")
    reported, reported_key = _value(actuals, "total_debt", "borrowings", "financial_debt")
    debt_securities, debt_sec_key = _value(actuals, "debt_securities")
    subordinated, sub_key = _value(actuals, "subordinated_debt")
    components = {
        "current_debt": {
            "value_m": current,
            "source_key": current_key,
            "state": "reported" if current is not None else ("not_applicable_bank_business_model" if business_model == "bank" else "missing_and_unresolved"),
        },
        "long_term_debt": {
            "value_m": long_term,
            "source_key": long_term_key,
            "state": "reported" if long_term is not None else ("not_applicable_bank_business_model" if business_model == "bank" else "missing_and_unresolved"),
        },
        "lease_liabilities": {
            "value_m": leases,
            "source_key": lease_key,
            "state": "reported" if leases is not None else ("not_applicable_bank_business_model" if business_model == "bank" else "missing_and_unresolved"),
        },
    }
    if business_model == "bank":
        components["debt_securities"] = {"value_m": debt_securities, "source_key": debt_sec_key, "state": "reported" if debt_securities is not None else "missing_and_unresolved"}
        components["subordinated_debt"] = {"value_m": subordinated, "source_key": sub_key, "state": "reported" if subordinated is not None else "missing_and_unresolved"}
        bank_parts = [value for value in (debt_securities, subordinated) if value is not None]
        component_total = sum(bank_parts) if bank_parts else None
    else:
        explicit = [value for value in (current, long_term) if value is not None]
        if explicit:
            component_total = sum(explicit)
            # If finance leases are already included in reported debt, do not add them twice.
            if leases is not None and actuals.get("debt_includes_finance_leases") is not True:
                component_total += leases
        elif leases is not None:
            component_total = leases
        else:
            component_total = None
    reconciliation = None
    if reported is not None and component_total is not None:
        diff = reported - component_total
        rel = abs(diff) / max(abs(reported), abs(component_total), 1.0)
        reconciliation = {
            "status": "reconciled" if abs(diff) <= max(1.0, rel * 0.005) else "material_difference",
            "reported_total_debt_m": reported,
            "component_total_m": round(component_total, 6),
            "difference_m": round(diff, 6),
            "relative_difference": round(rel, 8),
            "note": "component overlap possible when leases are already included in reported total debt" if leases is not None else None,
        }
    claim_classification = {
        "total_debt": _claim_state(actuals, statuses, ("total_debt", "borrowings")),
        "cash_and_equivalents": _claim_state(actuals, statuses, ("cash_and_equivalents",)),
        "short_term_investments": _claim_state(actuals, statuses, ("short_term_investments",)),
        "minority_interest": _claim_state(actuals, statuses, ("minority_interest",)),
        "preferred_stock": _claim_state(actuals, statuses, ("preferred_stock", "preferred_equity")),
        "lease_liabilities": _claim_state(actuals, statuses, ("lease_liabilities", "operating_lease_liabilities", "finance_lease_liabilities")),
    }
    if business_model == "bank":
        claim_classification.update(
            {
                "customer_deposits": _claim_state(actuals, statuses, ("customer_deposits",)),
                "loans_and_advances_to_customers": _claim_state(actuals, statuses, ("loans_and_advances_to_customers",)),
                "debt_securities": _claim_state(actuals, statuses, ("debt_securities",)),
                "subordinated_debt": _claim_state(actuals, statuses, ("subordinated_debt",)),
            }
        )
        for key in ("short_term_investments", "preferred_stock", "lease_liabilities"):
            if claim_classification.get(key, {}).get("state") == "missing_and_unresolved":
                claim_classification[key] = {"state": "not_applicable_bank_business_model", "source_key": None}
    return {
        "business_model": business_model,
        "reported_total_debt": {"value_m": reported, "source_key": reported_key, **_claim_state(actuals, statuses, ("total_debt", "borrowings", "financial_debt"))},
        "current_debt": components["current_debt"],
        "long_term_debt": components["long_term_debt"],
        "lease_liabilities": components["lease_liabilities"],
        "component_total_m": component_total,
        "reported_reconciliation": reconciliation,
        "claim_classification": claim_classification,
    }


def reconstruct_cash(actuals: dict, statuses: dict | None = None) -> dict:
    """Reconstruct cash and investment claims without silently turning missing values into zero."""
    statuses = statuses if isinstance(statuses, dict) else actuals.get("claim_statuses") or {}
    cash, _cash_key = _value(actuals, "cash_and_equivalents")
    short_inv, _inv_key = _value(actuals, "short_term_investments")
    combined, combined_key = _value(actuals, "cash_and_investments")
    derived_combined = None
    if combined is None and cash is not None:
        derived_combined = cash + (short_inv if short_inv is not None else 0.0)
    return {
        "cash_and_equivalents": {"value_m": cash, **_claim_state(actuals, statuses, ("cash_and_equivalents",))},
        "short_term_investments": {"value_m": short_inv, **_claim_state(actuals, statuses, ("short_term_investments",))},
        "cash_and_investments": {
            "value_m": combined if combined is not None else derived_combined,
            "source_key": combined_key,
            "state": "reported" if combined is not None else ("derived" if derived_combined is not None else "missing_and_unresolved"),
            "basis": ("reported cash_and_investments" if combined is not None else ("cash_and_equivalents + short_term_investments" if derived_combined is not None else None)),
        },
    }


def assess_statement_components(package: dict) -> dict:
    """Return completeness, reconciliation, debt and cash component reconstruction for a package."""
    company_inputs = package.get("company_inputs") if isinstance(package.get("company_inputs"), dict) else {}
    actuals = company_inputs.get("actuals") if isinstance(company_inputs.get("actuals"), dict) else {}
    statuses = actuals.get("claim_statuses") if isinstance(actuals.get("claim_statuses"), dict) else {}
    reconciliation = reconcile_inline_statements(actuals)
    quality = package.get("financial_data_quality") if isinstance(package.get("financial_data_quality"), dict) else {}
    if not quality.get("statement_reconciliation"):
        package.setdefault("financial_data_quality", {})["statement_reconciliation"] = reconciliation
    completeness = assess_statement_completeness(package)
    return {
        "completeness": completeness,
        "reconciliation": reconciliation,
        "debt": reconstruct_debt(actuals, statuses),
        "cash": reconstruct_cash(actuals, statuses),
        "missing_priority_claims": [
            name
            for name, state in (reconstruct_debt(actuals, statuses).get("claim_classification") or {}).items()
            if state.get("state") == "missing_and_unresolved"
            and (
                name in {"cash_and_equivalents", "total_debt", "short_term_investments", "minority_interest", "preferred_stock", "lease_liabilities"}
                if reconstruct_debt(actuals, statuses).get("business_model") != "bank"
                else name in {"cash_and_equivalents", "total_debt", "customer_deposits", "loans_and_advances_to_customers", "debt_securities", "subordinated_debt"}
            )
        ],
    }


__all__ = ["assess_statement_components", "reconstruct_cash", "reconstruct_debt"]
