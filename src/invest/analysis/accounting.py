"""Industry-specific accounting bridge for the unified analysis pipeline.

Package I / review #2: a diagnostic warning is not sufficient — industry-specific investment must flow
into the forecast, reinvestment, cash flows and intrinsic value where evidence supports it, and where it
cannot be reconstructed the resulting valuation reliability must be explicitly limited.

Two mandatory cases are handled generically (no ticker-specific branches):

* Streaming / content businesses: content additions are accrued, while cash paid for content reconciles
  to additions less the increase in content liabilities. Reported D&A normally includes content
  amortization, and reported capex normally excludes content spend. The bridge adds the reconciled
  cash-basis content investment to the FCFF capex base only when both bases are established. Overlap
  must be established affirmatively (``content_amortization_included_in_da`` and
  ``content_cash_investment_excluded_from_capex`` on the actuals); magnitude alone is never treated as
  proof. Numeric magnitude checks remain additional sanity guards. If content amortization is not
  inside reported D&A, or if the content investment may already sit in the capex or working-capital
  base, the bridge refuses rather than double count. Amortization is never part of the
  additions-to-cash identity and is never re-added.

* Software / intangible-heavy businesses: capitalized software and acquired intangibles are already in
  `capex_intangible`; the bridge reports capitalized-intangible intensity and the reinvestment gap so the
  negative/negative-reinvestment diagnostics and disclosure reflect real cash investment.

When the required line items are unavailable the bridge records an explicit limitation and returns a
reliability cap that the caller must apply to valuation confidence — it never fabricates the number.
"""

from __future__ import annotations

import math

from .classification import CANONICAL_BUSINESS_ARCHETYPES, canonical_business_archetype, check_business_archetype_consistency

# Canonical archetype -> accounting bridge. Only two bridges are defined; every other
# canonical archetype uses the general bridge. Keeping this map keyed on the canonical
# taxonomy (not free text) makes the bridge stable across research depths (7.2G.1).
CANONICAL_ARCHETYPE_BRIDGE = {
    "media_streaming": "streaming",
    "software_saas": "software",
}


def _bridge_canonical_archetype(profile: dict, classification: dict, canonical_archetype: str | None) -> tuple[str, dict]:
    """Resolve the canonical archetype, falling back to the shared deterministic resolver.

    Precedence: explicit argument > classification canonical > the company classification already
    stored on the profile (``profile["classification"]``) > deterministic recomputation. The bridge
    therefore consumes the canonical archetype computed once by the analysis pipeline instead of
    re-deriving an identity from a volatile free-text label.
    """
    explicit = str(canonical_archetype or "").strip().lower()
    if explicit in CANONICAL_BUSINESS_ARCHETYPES:
        return explicit, classification.get("canonical_evidence") or {}
    stored = str(classification.get("canonical_archetype") or "").strip().lower()
    if stored in CANONICAL_BUSINESS_ARCHETYPES:
        return stored, classification.get("canonical_evidence") or {}
    stored_evidence = classification.get("canonical_evidence") if isinstance(classification.get("canonical_evidence"), dict) else {}
    evidence_archetype = str(stored_evidence.get("archetype") or "").strip().lower()
    if evidence_archetype in CANONICAL_BUSINESS_ARCHETYPES:
        return evidence_archetype, stored_evidence
    profile_classification = (profile or {}).get("classification")
    if isinstance(profile_classification, dict):
        profile_canonical = str(profile_classification.get("canonical_archetype") or "").strip().lower()
        if profile_canonical in CANONICAL_BUSINESS_ARCHETYPES and (profile_canonical != "other" or not classification):
            return profile_canonical, profile_classification.get("canonical_evidence") or {}
        profile_evidence = profile_classification.get("canonical_evidence") if isinstance(profile_classification.get("canonical_evidence"), dict) else {}
        profile_evidence_archetype = str(profile_evidence.get("archetype") or "").strip().lower()
        if profile_evidence_archetype in CANONICAL_BUSINESS_ARCHETYPES and profile_evidence_archetype != "other":
            return profile_evidence_archetype, profile_evidence
    label = str(classification.get("classification") or "")
    tags = classification.get("tags") or []
    text = " ".join(part for part in (label, " ".join(str(tag) for tag in tags), str((profile or {}).get("industry") or "")) if part)
    derived = canonical_business_archetype(
        tags=tags,
        revenue_model_text=text,
        industry=str((profile or {}).get("industry") or ""),
        provider_description=str((profile or {}).get("description") or ""),
        business_text=text,
    )
    # Canonical absent and the stored label/tags conflict with the derived archetype: the
    # legacy label+tags are unreliable evidence for routing. Do not misroute the bridge
    # (streaming/software) on them -- return unresolved "other" (general bridge) with the
    # conflict recorded, leaving the caller to surface the limitation.
    consistency = check_business_archetype_consistency(derived["archetype"], business_model=label)
    if consistency["reasons"]:
        conflicts = [
            *list(derived.get("conflicts") or []),
            {
                "source": "stored_label_tags",
                "detail": f"stored label '{label}' conflicts with derived canonical '{derived['archetype']}'; bridge routing unresolved",
                "kept_archetype": "other",
                "rejected_archetype": derived["archetype"],
                "reasons": consistency["reasons"],
            },
        ]
        unresolved_evidence = {
            **derived,
            "archetype": "other",
            "conflicts": conflicts,
            "unresolved": True,
            "unresolved_reason": (
                f"canonical archetype absent and stored label '{label}' conflicts with derived archetype "
                f"'{derived['archetype']}'; accounting bridge routing unresolved rather than derived from legacy label+tags"
            ),
        }
        return "other", unresolved_evidence
    return derived["archetype"], derived


# Explicit affirmative overlap inputs required before the content bridge may adjust capex. They are
# set by the actuals/extraction adapter only when the filing structure supports them; absent or
# false values refuse the bridge rather than inferring overlap from relative magnitudes.
CONTENT_AMORTIZATION_IN_DA_FLAG = "content_amortization_included_in_da"
CONTENT_CASH_EXCLUDED_FROM_CAPEX_FLAG = "content_cash_investment_excluded_from_capex"


def _content_overlap_evidence(actuals: dict) -> tuple[dict, list[str]]:
    """Return the declared overlap evidence and the precise reasons it is not affirmative.

    The bridge adds content cash investment to capex, so it must know that content amortization is
    already in the D&A base and that content cash is not already in the capex base. Both facts require
    explicit affirmative evidence; a larger D&A or smaller capex number is not proof.
    """
    evidence = {
        CONTENT_AMORTIZATION_IN_DA_FLAG: actuals.get(CONTENT_AMORTIZATION_IN_DA_FLAG),
        CONTENT_CASH_EXCLUDED_FROM_CAPEX_FLAG: actuals.get(CONTENT_CASH_EXCLUDED_FROM_CAPEX_FLAG),
    }
    missing = []
    amortization_in_da = evidence[CONTENT_AMORTIZATION_IN_DA_FLAG]
    if amortization_in_da is not True:
        if amortization_in_da is False:
            missing.append("content amortization is declared not to be included in the reported D&A base; adding content cash investment to capex would double count")
        else:
            missing.append(f"affirmative overlap evidence missing: content amortization is not declared to be included in the reported D&A base ({CONTENT_AMORTIZATION_IN_DA_FLAG} is not true)")
    cash_excluded = evidence[CONTENT_CASH_EXCLUDED_FROM_CAPEX_FLAG]
    if cash_excluded is not True:
        if cash_excluded is False:
            missing.append("content cash investment is declared to be included in the reported capex base; adding it again would double count")
        else:
            missing.append(
                f"affirmative overlap evidence missing: content cash investment is not declared to be excluded from the reported capex base ({CONTENT_CASH_EXCLUDED_FROM_CAPEX_FLAG} is not true)"
            )
    return evidence, missing


def _reconcile_content_cash(
    *,
    additions: float,
    liability_change: float,
    cash_payments: float | None,
    cash_additions: float | None,
    other_adjustments: float,
) -> dict:
    """Reconcile accrued content additions to cash paid via liability movement, never amortization.

    The cash identity is ``additions - increase in content liabilities + identified adjustments``.
    Content amortization is an expense-recognition flow and has no place in an additions-to-cash bridge.
    When both cash observations are present they must agree; missing observations are the caller's
    responsibility (this helper is only called once they exist).
    """
    expected = additions - liability_change + other_adjustments
    observed = cash_payments if cash_payments is not None else cash_additions
    tolerance = max(0.001, 0.05 * max(abs(expected), abs(observed)))
    reasons = []
    if cash_payments is not None and cash_additions is not None:
        cash_tolerance = max(0.001, 0.05 * max(abs(cash_payments), abs(cash_additions)))
        if abs(cash_payments - cash_additions) > cash_tolerance:
            reasons.append(f"content cash observations disagree: cash payments = {cash_payments:.3f}m, cash additions = {cash_additions:.3f}m")
    discrepancy = expected - observed
    if abs(discrepancy) > tolerance:
        reasons.append(f"content reconciliation discrepancy: additions less liability movement = {expected:.3f}m, cash paid = {observed:.3f}m (tolerance {tolerance:.3f}m)")
    return {
        "expected_cash_paid_m": expected,
        "observed_cash_paid_m": observed,
        "reconciliation_discrepancy_m": discrepancy,
        "tolerance_m": tolerance,
        "reconciled": not reasons,
        "reasons": reasons,
    }


def assess_accounting_bridge(profile: dict, classification: dict | None = None, canonical_archetype: str | None = None) -> dict:
    """Return the industry accounting bridge and its forecast propagation / limitation.

    The bridge archetype is derived from the canonical business archetype (passed explicitly,
    stored on the classification, or computed deterministically from the same signals), never
    from a raw free-text label. Result keys:
      - ``archetype``: ``streaming`` | ``software`` | ``general``
      - ``canonical_archetype``: the canonical taxonomy entry that produced the bridge
      - ``content_investment_m``: reconciled cash-basis content investment added to the FCFF capex base (or None)
      - ``applies_to_forecast``: whether a numeric adjustment is applied
      - ``reconciled``: whether accrued additions reconcile to cash paid via liability movement
      - ``limitation``: human-readable limitation when the adjustment could not be reconstructed safely
      - ``reliability_cap``: confidence cap to apply when data are missing for a capital-light archetype
      - ``detail``: supporting values for disclosure
    """
    actuals = (profile or {}).get("actuals") or {}
    classification = classification or {}
    canonical, canonical_evidence = _bridge_canonical_archetype(profile, classification, canonical_archetype)
    bridge_archetype = CANONICAL_ARCHETYPE_BRIDGE.get(canonical, "general")

    revenue = _num(actuals.get("revenue"))
    da = _num(actuals.get("depreciation_amortization"))
    content_prod = _num(actuals.get("content_production"))
    content_amort = _num(actuals.get("content_amortization"))
    capex_tangible = _num(actuals.get("capex_tangible")) if actuals.get("capex_tangible") is not None else _num(actuals.get("capex"))
    capex_intangible = _num(actuals.get("capex_intangible")) or 0.0

    if bridge_archetype == "streaming":
        cash_additions = _num(actuals.get("content_cash_additions"))
        cash_payments = _num(actuals.get("content_cash_payments"))
        liability_change = _num(actuals.get("content_liability_change"))
        # A profile with differing currencies must have been translated by build_profile.
        if profile.get("reporting_currency") and profile.get("valuation_currency") and profile["reporting_currency"] != profile["valuation_currency"]:
            rate = _num(profile.get("reporting_to_valuation_rate"))
            if not rate or rate <= 0 or profile.get("derived_currency") != profile["valuation_currency"]:
                return {
                    "archetype": "streaming",
                    "canonical_archetype": canonical,
                    "content_investment_m": None,
                    "applies_to_forecast": False,
                    "reconciled": False,
                    "limitation": "Content investment unavailable: reporting-to-valuation FX rate missing",
                    "missing_observations": ["reporting-to-valuation FX rate missing"],
                    "reliability_cap": "partial",
                    "detail": {"canonical_evidence": canonical_evidence},
                }
        issues = [issue for issue in actuals.get("_accounting_observation_issues") or [] if issue.startswith("content_")]
        missing = list(issues)
        if actuals.get("_accounting_da_period", "annual") != "annual":
            missing.append("period mismatch between annual content amortization and forecast D&A")
        if content_prod is None and cash_additions is None:
            missing.append("content additions table not found")
        if content_amort is None:
            missing.append("content amortization table not found")

        other_adjustments = 0.0
        other_adjustments_invalid = False
        if "content_other_cash_adjustments" in actuals:
            parsed_adjustments = _num(actuals.get("content_other_cash_adjustments"))
            if parsed_adjustments is None:
                other_adjustments_invalid = True
            else:
                other_adjustments = parsed_adjustments

        # Additions-to-cash identity: accrued additions less the increase in content liabilities
        # (+ any explicitly identified adjustments) must equal cash paid for content.
        identity_missing = []
        if content_prod is None:
            identity_missing.append("total content additions required for reconciliation")
        if liability_change is None:
            identity_missing.append("change in content liabilities not found")
        if cash_payments is None and cash_additions is None:
            derived_cash = _num(actuals.get("content_cash_derived_from_additions"))
            if derived_cash is not None:
                identity_missing.append(
                    "cash payments for content not found (no independently tagged cash-paid concept; "
                    f"derived value {derived_cash:.3f}m from additions less liability movement is a presentation "
                    "identity, not an independent observation)"
                )
            else:
                identity_missing.append("cash payments for content not found")
        if other_adjustments_invalid:
            identity_missing.append("other identified content cash adjustments are not numeric")
        reconciled = False
        discrepancy = None
        identity = None
        if identity_missing:
            missing.extend(identity_missing)
        else:
            identity = _reconcile_content_cash(
                additions=content_prod,
                liability_change=liability_change,
                cash_payments=cash_payments,
                cash_additions=cash_additions,
                other_adjustments=other_adjustments,
            )
            reconciled = bool(identity["reconciled"])
            discrepancy = identity["reconciliation_discrepancy_m"]
            missing.extend(identity["reasons"])

        # The capex adjustment is only safe if content amortization is already inside the D&A base
        # used by the forecast. If reported D&A is smaller than content amortization (or missing),
        # deducting content cash investment again would double count the content cost.
        if content_amort is not None and da is not None:
            if content_amort > da + max(0.001, 0.01 * max(abs(da), abs(content_amort))):
                missing.append(
                    f"content amortization ({content_amort:.3f}m) exceeds reported depreciation & amortization ({da:.3f}m); "
                    "content amortization is not inside the forecast D&A base, so adding content cash investment to capex would double count"
                )
        elif content_amort is not None:
            missing.append("reported depreciation & amortization required to establish that content amortization is inside the forecast D&A base")

        # The content cash investment must not already be inside the capex base. Reported capex that
        # is at least as large as the content cash investment could contain it; that is ambiguous and
        # must refuse rather than risk double counting. Capex smaller than the content spend cannot
        # fully contain it.
        capex_base = _num(actuals.get("capex"))
        observed_cash = identity["observed_cash_paid_m"] if identity is not None else (cash_payments if cash_payments is not None else cash_additions)
        if reconciled:
            if capex_base is None:
                missing.append("reported capex base required to establish that content cash investment is not already in forecast capex")
            elif observed_cash > 0 and capex_base >= observed_cash - max(0.001, 0.01 * abs(observed_cash)):
                missing.append(f"reported capex base ({capex_base:.3f}m) may already include content cash investment ({observed_cash:.3f}m); cannot establish that adding it to capex is incremental")

        # The cash basis is net of content liabilities. The FCFF forecast models NWC as a percentage
        # of incremental revenue and never reads content liabilities, so this bridge is the only place
        # the liability movement enters. An explicit declaration of overlap is still refused because
        # it would count the same movement twice.
        if actuals.get("forecast_nwc_includes_content_liabilities") is True:
            missing.append("change in content liabilities is already included in forecast working capital; adding net content cash investment to capex would double count the liability movement")

        # Overlap must be established affirmatively by the caller/adapter; magnitude checks above are
        # additional sanity guards, never a substitute for proven inclusion/exclusion.
        overlap_evidence, overlap_missing = _content_overlap_evidence(actuals)
        missing.extend(overlap_missing)

        detail = {
            "content_production_m": content_prod,
            "content_amortization_m": content_amort,
            "tangible_capex_m": capex_tangible,
            "capex_base_m": capex_base,
            "depreciation_amortization_m": da,
            "canonical_evidence": canonical_evidence,
            "content_cash_additions_m": cash_additions,
            "content_cash_payments_m": cash_payments,
            "content_liability_change_m": liability_change,
            "content_other_cash_adjustments_m": other_adjustments if "content_other_cash_adjustments" in actuals else None,
            "overlap_evidence": overlap_evidence,
            "reconciliation_identity": "content additions - increase in content liabilities + identified adjustments = cash paid for content",
            "content_assets_m": _num(actuals.get("content_assets")),
            "content_assets_noncurrent_m": _num(actuals.get("content_assets_noncurrent")) or _num(actuals.get("content_assets_net")),
            "content_liabilities_current_m": _num(actuals.get("content_liabilities_current")),
            "content_liabilities_noncurrent_m": _num(actuals.get("content_liabilities_noncurrent")),
            "content_liability_balance_change_m": _num(actuals.get("content_liability_balance_change")),
            "content_asset_rollforward_residual_m": _num(actuals.get("content_asset_rollforward_residual")),
            "content_cash_derived_from_additions_m": _num(actuals.get("content_cash_derived_from_additions")),
            "purchase_obligations_m": _num(actuals.get("purchase_obligations")),
            "purchase_obligations_unrecognized_m": _num(actuals.get("purchase_obligations_unrecognized")),
            "content_commitments_m": _num(actuals.get("content_commitments")),
            "inline_xbrl_search": actuals.get("_inline_xbrl_search") if isinstance(actuals.get("_inline_xbrl_search"), dict) else None,
        }
        if identity is not None:
            detail.update(
                {
                    "expected_cash_paid_m": identity["expected_cash_paid_m"],
                    "reconciliation_discrepancy_m": discrepancy,
                    "reconciliation_tolerance_m": identity["tolerance_m"],
                }
            )
        if not missing and observed_cash <= 0:
            detail["content_cash_investment_m"] = 0.0
            return {
                "archetype": "streaming",
                "canonical_archetype": canonical,
                "content_investment_m": 0.0,
                "applies_to_forecast": False,
                "limitation": "Content cash investment is not positive; no incremental FCFF capex adjustment is required",
                "reliability_cap": None,
                "reconciled": True,
                "overlap_evidence": overlap_evidence,
                "detail": detail,
            }
        if not missing:
            detail.update(
                {
                    "content_cash_investment_m": observed_cash,
                    "content_amortization_in_forecast_da": True,
                    "content_cash_investment_in_forecast_capex": False,
                    "content_liability_change_in_forecast_nwc": False,
                    "definition": (
                        "cash paid for content additions reconciled to reported cash payments"
                        if cash_payments is not None
                        else "cash additions to content assets reconciled to accrued additions less liability movement"
                    ),
                    "note": (
                        "Content amortization remains in D&A and is not re-added; only the reconciled cash-basis content investment is added to the FCFF capex base. "
                        "The bridge applies only with affirmative overlap evidence; reported D&A remains a mandatory sanity anchor and "
                        "verify_accounting_bridge_effect re-checks it against the forecast D&A assumptions."
                    ),
                }
            )
            return {
                "archetype": "streaming",
                "canonical_archetype": canonical,
                "content_investment_m": observed_cash,
                "applies_to_forecast": True,
                "limitation": None,
                "reliability_cap": None,
                "reconciled": True,
                "overlap_evidence": overlap_evidence,
                "detail": detail,
            }
        missing = list(dict.fromkeys(missing))
        return {
            "archetype": "streaming",
            "canonical_archetype": canonical,
            "content_investment_m": None,
            "applies_to_forecast": False,
            "limitation": "Content investment unavailable: " + "; ".join(missing),
            "reliability_cap": "partial",
            "reconciled": reconciled,
            "overlap_evidence": overlap_evidence,
            "missing_observations": missing,
            "detail": detail,
        }

    if bridge_archetype == "software":
        intangible_intensity = (capex_intangible / revenue) if (revenue and capex_intangible) else None
        # Negative-reinvestment plausibility: tangible+intangible capex vs D&A.
        total_invest = (capex_tangible or 0.0) + capex_intangible
        reinvest_gap = total_invest - (da or 0.0)
        software_additions = _num(actuals.get("software_additions"))
        software_amortization = _num(actuals.get("software_amortization"))
        payments_develop = _num(actuals.get("payments_to_develop_software")) or _num(actuals.get("software_cash_payments"))
        payments_intangible = _num(actuals.get("payments_to_acquire_intangible_assets"))
        rd_expense = _num(actuals.get("rd_expense"))
        amortization_intangible = _num(actuals.get("amortization_intangible_assets")) or _num(actuals.get("amortization_intangible"))
        deferred_current = _num(actuals.get("deferred_revenue_current"))
        deferred_noncurrent = _num(actuals.get("deferred_revenue_noncurrent"))
        deferred_revenue = _num(actuals.get("deferred_revenue"))
        if deferred_revenue is None and deferred_current is not None and deferred_noncurrent is not None:
            deferred_revenue = deferred_current + deferred_noncurrent
        rpo_value = _num(actuals.get("rpo"))
        marker = actuals.get("_inline_xbrl_search") if isinstance(actuals.get("_inline_xbrl_search"), dict) else {}
        searched = bool(marker.get("searched"))
        software_detail: dict = {
            "capex_tangible_m": capex_tangible,
            "capex_intangible_m": capex_intangible,
            "depreciation_amortization_m": da,
            "intangible_intensity": intangible_intensity,
            "reinvestment_gap_m": reinvest_gap,
            "canonical_evidence": canonical_evidence,
            "software_additions_m": software_additions,
            "software_amortization_m": software_amortization,
            "software_capitalized_net_m": _num(actuals.get("software_capitalized_net")),
            "payments_to_develop_software_m": payments_develop,
            "payments_to_acquire_intangible_assets_m": payments_intangible,
            "rd_expense_m": rd_expense,
            "amortization_intangible_assets_m": amortization_intangible,
            "deferred_revenue_m": deferred_revenue,
            "rpo_m": rpo_value,
            "inline_xbrl_searched": searched,
            "inline_xbrl_search": marker or None,
            "note": "Capitalized software and acquired intangibles already flow into capex; the gap versus D&A indicates whether negative reinvestment is economically plausible.",
        }

        def _close(left, right) -> bool:
            if left is None or right is None:
                return False
            return abs(float(left) - float(right)) <= max(0.001, 0.01 * max(abs(float(left)), abs(float(right))))

        material_limit = max(0.005 * revenue, 0.001) if revenue else None
        determination = None
        limitation: str | None = None
        cap = None
        applies = False
        software_investment = None
        if software_additions is not None:
            captured_by = None
            if _close(software_additions, capex_intangible):
                captured_by = "capex_intangible"
            elif payments_intangible is not None and _close(capex_intangible, payments_intangible):
                captured_by = "payments_to_acquire_intangible_assets_in_capex_intangible"
            elif payments_develop is not None and _close(capex_intangible, payments_develop):
                captured_by = "payments_to_develop_software_in_capex_intangible"
            if captured_by:
                determination = "no_incremental_adjustment_already_in_capex_intangible"
                software_detail["non_double_count_proof"] = {
                    "captured_by": captured_by,
                    "software_additions_m": software_additions,
                    "capex_intangible_m": capex_intangible,
                    "difference_m": (software_additions - capex_intangible) if capex_intangible is not None else None,
                }
            elif material_limit is not None and abs(software_additions) <= material_limit:
                determination = "no_incremental_adjustment_immaterial_capitalized_software"
                software_detail["non_double_count_proof"] = {"materiality_limit_m": material_limit}
            elif actuals.get("software_additions_excluded_from_capex") is True and actuals.get("software_amortization_included_in_da") is True:
                determination = "incremental_software_investment_affirmatively_excluded_from_capex"
                applies = True
                software_investment = payments_develop if payments_develop is not None else software_additions
                software_detail.update(
                    {
                        "software_cash_investment_m": software_investment,
                        "software_amortization_in_forecast_da": True,
                        "software_cash_investment_in_forecast_capex": False,
                    }
                )
            else:
                determination = "capitalized_software_present_but_capex_exclusion_not_affirmatively_established"
                limitation = (
                    f"Capitalized software additions ({software_additions:.3f}m) are present but reported capex_intangible "
                    f"({capex_intangible}) does not match them and no affirmative evidence establishes that the additions are "
                    "excluded from forecast capex with software amortization inside forecast D&A; an incremental FCFF adjustment would risk double counting."
                )
                cap = "partial"
        elif capex_intangible is not None and capex_intangible != 0:
            determination = "no_incremental_adjustment_intangible_capex_already_in_capex_intangible"
            software_detail["non_double_count_proof"] = {
                "captured_by": "capex_intangible",
                "capex_intangible_m": capex_intangible,
                "payments_to_acquire_intangible_assets_m": payments_intangible,
                "payments_to_develop_software_m": payments_develop,
            }
        elif searched and (payments_develop is not None or payments_intangible is not None):
            payment_value = payments_develop if payments_develop is not None else payments_intangible
            if actuals.get("software_additions_excluded_from_capex") is True and actuals.get("software_amortization_included_in_da") is True:
                determination = "incremental_software_investment_affirmatively_excluded_from_capex"
                applies = True
                software_investment = payment_value
            else:
                determination = "software_cash_payments_present_but_capex_exclusion_not_affirmatively_established"
                limitation = (
                    f"Software/intangible cash payments ({payment_value:.3f}m) are present but no affirmative evidence establishes "
                    "exclusion from forecast capex with amortization inside forecast D&A; an incremental adjustment would risk double counting."
                )
                cap = "partial"
        elif searched and rd_expense is not None:
            determination = "no_capitalized_software_reported_rd_expensed"
            software_detail["non_double_count_proof"] = {
                "captured_by": "rd_expensed_in_operating_income",
                "rd_expense_m": rd_expense,
                "software_additions_present": False,
                "payments_to_develop_software_m": payments_develop,
                "payments_to_acquire_intangible_assets_m": payments_intangible,
                "search": {"form": marker.get("form"), "accession": marker.get("accession"), "accounting_keys_present": marker.get("accounting_keys")},
            }
        elif searched:
            determination = "searched_inline_xbrl_but_no_software_evidence"
            limitation = (
                "Inline XBRL filing was searched "
                f"({marker.get('form') or 'filing'} {marker.get('accession') or ''}) but no capitalized software additions, "
                "payments to develop software, payments to acquire intangibles, or expensed R&D concept was present for the anchor period; "
                "the reinvestment base may understate intangible investment."
            ).strip()
            cap = "partial"
        elif capex_intangible is None or (capex_intangible == 0 and revenue and revenue > 0):
            determination = "capitalized_software_not_separately_acquired"
            limitation = "Capitalized software / acquired-intangible investment was not separately acquired; the reinvestment base may understate "
            "intangible investment. Negative forecast reinvestment should be treated cautiously."
            cap = "partial"
        software_detail["determination"] = determination
        result = {
            "archetype": "software",
            "canonical_archetype": canonical,
            "content_investment_m": None,
            "applies_to_forecast": applies,
            "limitation": limitation,
            "reliability_cap": cap,
            "detail": software_detail,
        }
        if applies:
            result["software_investment_m"] = software_investment
            result["verification_status"] = "pending_fcff_verification"
            result["reconciled"] = True
        return result

    if isinstance(canonical_evidence, dict) and canonical_evidence.get("unresolved"):
        return {
            "archetype": "general",
            "canonical_archetype": canonical,
            "content_investment_m": None,
            "applies_to_forecast": False,
            "limitation": str(canonical_evidence.get("unresolved_reason") or "canonical archetype unresolved"),
            "reliability_cap": "partial",
            "canonical_conflicts": canonical_evidence.get("conflicts") or [],
            "detail": {"canonical_evidence": canonical_evidence},
        }
    return {
        "archetype": "general",
        "canonical_archetype": canonical,
        "content_investment_m": None,
        "applies_to_forecast": False,
        "limitation": None,
        "reliability_cap": None,
        "detail": {"canonical_evidence": canonical_evidence},
    }


def apply_accounting_bridge_to_actuals(actuals: dict, bridge: dict) -> dict:
    """Return actuals with the reconciled cash-basis content investment added to the FCFF capex base.

    ``capex`` in the forecast is the cash investment base; the bridge's ``content_investment_m`` is the
    cash paid for content additions (additions less liability movement), not additions less amortization.
    The bridge only applies after establishing that content amortization is already inside forecast D&A
    and that the content cash investment is not already in capex or working capital, so no amount is
    counted twice.
    """
    investment = bridge.get("content_investment_m")
    is_software = bridge.get("archetype") == "software"
    if is_software:
        investment = bridge.get("software_investment_m") or investment
    if not bridge.get("applies_to_forecast") or investment is None:
        return actuals
    capex = _num(actuals.get("capex"))
    if capex is None:
        # A missing capex base is not zero; refuse to fabricate an augmented base.
        return actuals
    augmented = dict(actuals)
    augmented["capex"] = capex + float(investment)
    if is_software:
        augmented["software_investment_in_capex"] = float(investment)
    else:
        augmented["content_investment_in_capex"] = float(investment)
    return augmented


def verify_accounting_bridge_effect(*, unadjusted_actuals: dict, adjusted_actuals: dict, bridge: dict, assumptions: list[dict], horizon: int, evidence_by_id: dict | None = None) -> dict:
    """Deterministically verify the bridge actually changes forecast FCFF (counterfactual).

    Rebuilds the FCFF forecast twice with identical assumptions/horizon — once on the un-bridged actuals
    and once on the bridged actuals — and reports the per-year FCFF delta. A bridge that applies to the
    forecast MUST change FCFF above numerical tolerance, and when content amortization is observed the
    forecast D&A must still cover it (otherwise the capex adjustment double counts); either failure is
    reported as ``verification_failed`` rather than silently accepted. Never fabricates a delta when a
    forecast cannot be built.
    """
    from ..valuation.forecasting import build_fcff_forecast  # local import avoids a valuation<->analysis cycle

    result = {
        "applies_to_forecast": bool(bridge.get("applies_to_forecast")),
        "status": "not_applicable",
        "fcff_delta_year1": None,
        "fcff_delta_total": None,
        "method": "fcff_counterfactual_bridged_vs_unbridged",
        "note": None,
    }
    if not bridge.get("applies_to_forecast"):
        result["missing_observations"] = bridge.get("missing_observations", [])
        result["note"] = bridge.get("limitation") or "bridge does not adjust forecast cash flows"
        return result
    try:
        base_fc = build_fcff_forecast(dict(unadjusted_actuals), assumptions, horizon=horizon, evidence_by_id=evidence_by_id)
        adj_fc = build_fcff_forecast(dict(adjusted_actuals), assumptions, horizon=horizon, evidence_by_id=evidence_by_id)
    except Exception as exc:  # pylint: disable=broad-exception-caught
        result["status"] = "not_comparable"
        result["note"] = f"could not rebuild FCFF for the counterfactual: {type(exc).__name__}: {exc}"
        return result
    try:
        base_rows = base_fc.get("rows") or []
        adj_rows = adj_fc.get("rows") or []
        deltas = [float(a.get("fcff", 0.0)) - float(b.get("fcff", 0.0)) for a, b in zip(adj_rows, base_rows, strict=False)]
    except (TypeError, ValueError):  # pragma: no cover - defensive
        result["status"] = "not_comparable"
        result["note"] = "non-numeric FCFF rows"
        return result
    if not deltas:
        result["status"] = "not_comparable"
        result["note"] = "no forecast rows produced"
        return result
    result["fcff_delta_year1"] = deltas[0]
    result["fcff_delta_total"] = sum(deltas)
    result["fcff_deltas_by_year"] = deltas
    is_software = bridge.get("archetype") == "software"
    content_amort = _num(unadjusted_actuals.get("content_amortization"))
    software_amort = _num(unadjusted_actuals.get("software_amortization"))
    overlap_amort = software_amort if is_software else content_amort
    overlap_label = "software amortization" if is_software else "content amortization"
    if overlap_amort is not None and overlap_amort > 0:
        try:
            forecast_da = float(base_rows[0].get("depreciation_amortization") or 0.0)
        except (TypeError, ValueError):  # pragma: no cover - defensive
            forecast_da = None
        if forecast_da is not None:
            result["forecast_da_year1"] = forecast_da
            result["content_amortization_m"] = content_amort
            if is_software:
                result["software_amortization_m"] = software_amort
            if forecast_da < overlap_amort - max(0.001, 0.01 * overlap_amort):
                result["d_and_a_overlap_established"] = False
                result["status"] = "verification_failed"
                result["note"] = (
                    f"forecast D&A ({forecast_da:.3f}m) is below {overlap_label} ({overlap_amort:.3f}m); "
                    f"the forecast D&A basis excludes {overlap_label}, so the cash investment adjustment would double count"
                )
                return result
            result["d_and_a_overlap_established"] = True
    investment = _num(bridge.get("software_investment_m")) if is_software else _num(bridge.get("content_investment_m"))
    if investment is None and is_software:
        investment = _num(bridge.get("content_investment_m"))
    revenue = _num(unadjusted_actuals.get("revenue"))
    expected = [-investment * float(row["adjusted_revenue"]) / revenue for row in base_rows] if investment is not None and revenue and revenue > 0 else []
    if len(deltas) == horizon and len(expected) == horizon and all(delta < -1e-9 and math.isclose(delta, target, rel_tol=1e-9, abs_tol=1e-7) for delta, target in zip(deltas, expected, strict=True)):
        result["status"] = "verified"
        result["note"] = "incremental cash investment reduces forecast FCFF as expected"
    else:
        result["status"] = "verification_failed"
        result["note"] = "bridge FCFF delta does not match the incremental cash investment scaled by forecast revenue"
    return result


def _num(value):
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


__all__ = [
    "CANONICAL_ARCHETYPE_BRIDGE",
    "CONTENT_AMORTIZATION_IN_DA_FLAG",
    "CONTENT_CASH_EXCLUDED_FROM_CAPEX_FLAG",
    "apply_accounting_bridge_to_actuals",
    "assess_accounting_bridge",
    "verify_accounting_bridge_effect",
]
