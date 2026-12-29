"""Claim-bound reliability and confidence/uncertainty assessment for generic analysis."""

# ruff: noqa: E501
# pylint: disable=line-too-long

from __future__ import annotations

import math


def _compute_claim_bounds(profile: dict, peers: dict, stale_metrics: dict, valuation: dict) -> dict:
    claims = profile["claims"]
    actuals = profile.get("actuals") or {}
    unresolved = list(claims.get("unresolved_claims", []))
    peer_metrics = peers.get("peer_metrics") or {}
    revenue = float(actuals.get("revenue") or 0.0)
    rate = float(profile.get("reporting_to_valuation_rate") or 1.0)
    stale_key_map = {
        "lease_claim": ("lease_liabilities", "operating_lease_liabilities", "finance_lease_liabilities"),
        "minority_interest": ("minority_interest",),
        "preferred_stock": ("preferred_stock",),
        "short_term_investments": ("short_term_investments",),
        "finance_lease_liabilities": ("finance_lease_liabilities",),
    }
    peer_field_map = {
        "lease_claim": "leases_m",
        "finance_lease_liabilities": "leases_m",
        "minority_interest": "minority_m",
        "preferred_stock": "preferred_m",
        "short_term_investments": "short_term_investments_m",
    }
    # Evidence taxonomy for unresolved financial claims. Only issuer-specific evidence (or an
    # issuer-derived/contractual bound) may establish an upper bound for publication. Peer ratios
    # are statistical estimates retained for conditional sensitivity analysis only.
    issuer_bound_classes = {
        "direct_issuer_disclosed_observation",
        "explicit_issuer_disclosed_zero",
        "independently_corroborated_absence",
        "deterministically_derived_issuer_bound",
        "evidence_grounded_contractual_bound",
    }
    non_corroborating_markers = ("peer", "statistical", "analyst_assumption", "assumption")

    def _issuer_corroboration(key: str):
        """Return an issuer-specific bound, if the frozen evidence supplies one."""
        mappings = []
        for label, mapping in (
            ("profile.claims.claim_evidence", claims.get("claim_evidence")),
            ("profile.actuals.claim_evidence", actuals.get("claim_evidence")),
            ("profile.claims.corroborated_bounds", claims.get("corroborated_bounds")),
        ):
            if isinstance(mapping, dict) and isinstance(mapping.get(key), dict):
                mappings.append((label, mapping[key]))
        for source_label, rec in mappings:
            status = str(rec.get("status") or rec.get("evidence_status") or "").strip().lower()
            declared_class = str(rec.get("evidence_class") or rec.get("evidence_type") or "").strip().lower()
            basis = str(rec.get("basis") or rec.get("evidence_basis") or rec.get("source") or "").strip()
            haystack = " ".join((status, declared_class, basis)).lower()
            # Peer/aspect evidence can never corroborate an issuer-specific bound.
            if (rec.get("peer_derived") is True or any(marker in haystack for marker in non_corroborating_markers)) and (declared_class != "independently_corroborated_absence" or "peer" in status):
                continue
            numeric_bound = None
            for field in ("upper_bound_m", "bound_m", "upper_bound", "bound"):
                if rec.get(field) is not None:
                    try:
                        numeric_bound = abs(float(rec[field])) / (rate if abs(rate) > 0 else 1.0)
                    except (TypeError, ValueError):
                        numeric_bound = None
                    if numeric_bound is not None:
                        break
            if (status in {"explicitly_zero", "verified_zero", "explicit_issuer_disclosed_zero", "issuer_disclosed_zero"} or declared_class == "explicit_issuer_disclosed_zero") and not (
                numeric_bound is not None and numeric_bound > 0
            ):
                return {
                    "bound": 0.0,
                    "evidence_class": "explicit_issuer_disclosed_zero",
                    "method": "issuer_explicit_zero_bound",
                    "basis": basis or "issuer explicitly disclosed a zero value for this claim",
                    "source": source_label,
                }
            if status in {"independently_corroborated_absence", "corroborated_absence"} or declared_class == "independently_corroborated_absence":
                return {
                    "bound": 0.0,
                    "evidence_class": "independently_corroborated_absence",
                    "method": "issuer_corroborated_absence_bound",
                    "basis": basis or "issuer-specific absence independently corroborated by complete statements/disclosure structure",
                    "source": source_label,
                }
            if declared_class in {"evidence_grounded_contractual_bound", "deterministically_derived_issuer_bound"} and numeric_bound is not None:
                return {
                    "bound": numeric_bound,
                    "evidence_class": declared_class,
                    "method": "issuer_contractual_bound" if declared_class == "evidence_grounded_contractual_bound" else "issuer_derived_bound",
                    "basis": basis or "issuer-specific deterministic bound from frozen evidence",
                    "source": source_label,
                }
            if status in {"contractual_bound", "contractually_bounded"} and numeric_bound is not None:
                return {
                    "bound": numeric_bound,
                    "evidence_class": "evidence_grounded_contractual_bound",
                    "method": "issuer_contractual_bound",
                    "basis": basis or "issuer-specific contractual bound from frozen evidence",
                    "source": source_label,
                }
            if status in {"deterministically_derived", "derived_upper_bound", "independently_derived_bound"} and numeric_bound is not None:
                return {
                    "bound": numeric_bound,
                    "evidence_class": "deterministically_derived_issuer_bound",
                    "method": "issuer_derived_bound",
                    "basis": basis or "issuer-specific deterministic bound from frozen evidence",
                    "source": source_label,
                }
        return None

    def _peer_estimate(key: str, field: str) -> dict | None:
        observations = []
        missing_peers = []
        for ticker in sorted(peer_metrics):
            peer = peer_metrics[ticker]
            if not isinstance(peer, dict) or not peer.get("included") or not peer.get("revenue_m"):
                continue
            raw = peer.get(field)
            if raw is None:
                # Missing peer field is not an explicit zero.
                missing_peers.append(ticker)
                continue
            try:
                numeric = float(raw)
                ratio = numeric / float(peer["revenue_m"])
            except (TypeError, ValueError, ZeroDivisionError):
                missing_peers.append(ticker)
                continue
            observations.append(
                {
                    "peer": ticker,
                    "value": numeric,
                    "ratio": ratio,
                    "explicit_zero": numeric == 0.0,
                }
            )
        if not observations:
            return {
                "item": key,
                "evidence_class": "statistical_peer_estimate",
                "status": "unavailable_no_peer_reports_field",
                "peer_count": 0,
                "missing_peers": missing_peers,
                "peer_observations": [],
                "note": "no comparable peer explicitly reports this field; missing peer values are not zeros",
            }
        ordered = sorted(row["ratio"] for row in observations)
        p75 = ordered[min(len(ordered) - 1, int(0.75 * (len(ordered) - 1) + 0.5))]
        explicit_zero_peers = [row["peer"] for row in observations if row["explicit_zero"]]
        nonzero_peers = [row["peer"] for row in observations if row["ratio"] != 0.0]
        all_explicit_zero = bool(observations) and len(explicit_zero_peers) == len(observations)
        estimate = (p75 * revenue * 1.25) / rate if rate and rate > 0 else None
        notes = []
        if all_explicit_zero:
            notes.append("all reporting peers explicitly disclosed zero; this does not establish that the subject company's obligation is zero")
        elif p75 == 0.0 and nonzero_peers:
            notes.append("p75 is zero while positive peer observations exist; a zero percentile does not establish that every reporting peer reported zero")
        if missing_peers:
            notes.append(f"{len(missing_peers)} comparable peer(s) did not report the field; missing is not zero")
        return {
            "item": key,
            "evidence_class": "statistical_peer_estimate",
            "status": "conditional_sensitivity_only_not_publishable_bound",
            "estimate_bound": max(0.0, float(estimate)) if estimate is not None else None,
            "percentile_75_ratio": p75,
            "conservatism_factor": 1.25,
            "peer_count": len(observations),
            "peer_observations": observations,
            "missing_peers": missing_peers,
            "explicit_zero_peers": explicit_zero_peers,
            "nonzero_peers": nonzero_peers,
            "all_reporting_peers_explicit_zero": all_explicit_zero,
            "basis": (
                f"statistical peer 75th-percentile {key} ratio {p75:.2%} of revenue x company revenue x 1.25 conservatism "
                f"(peer count {len(observations)}, explicit-zero peers {len(explicit_zero_peers)}, missing peers {len(missing_peers)}); "
                "conditional sensitivity estimate only and not a defensible issuer-specific upper bound"
            ),
            "note": "; ".join(notes) if notes else None,
        }

    valuation_currency = str(valuation.get("valuation_currency") or valuation.get("currency") or profile.get("valuation_currency") or "").strip() or None
    scale_unit = str(valuation.get("unit") or (f"{valuation_currency}_m" if valuation_currency else "")).strip() or None
    claim_bounds = []
    asset_bounds = []
    unbounded = []
    peer_estimates = []
    for key in unresolved:
        if key == "operating_lease_liabilities":
            claim_bounds.append(
                {
                    "item": key,
                    "bound": 0.0,
                    "basis": "US GAAP operating lease remains operating expense; not an EV claim",
                    "status": "not_a_claim",
                    "method": "not_a_claim_bound",
                    "evidence_class": "not_a_claim",
                    "role": "claim",
                    "currency": valuation_currency,
                    "unit": scale_unit,
                }
            )
            continue
        is_asset = key in {"short_term_investments", "nonoperating_assets"}
        stale_value = None
        stale_source = None
        for stale_key in stale_key_map.get(key, (key,)):
            if stale_key in stale_metrics and stale_metrics[stale_key].get("value_m") is not None:
                stale_value = float(stale_metrics[stale_key]["value_m"]) / rate
                stale_source = f"stale_metric:{stale_key}:{stale_metrics[stale_key].get('period_end')}"
                break
        field = peer_field_map.get(key)
        peer_estimate = _peer_estimate(key, field) if field else None
        if peer_estimate is not None:
            peer_estimates.append(peer_estimate)
        corroboration = _issuer_corroboration(key)
        if corroboration is not None:
            bound = max(0.0, float(corroboration["bound"]))
            basis = f"issuer-specific evidence: {corroboration['basis']} (source {corroboration['source']})"
            method = corroboration["method"]
            evidence_class = corroboration["evidence_class"]
            unbounded_with_peer = False
        else:
            # Peer evidence alone cannot establish a material issuer-specific financial bound.
            # It stays in peer_estimates for conditional sensitivity analysis only.
            bound = None
            unbounded_with_peer = True
            evidence_class = "unbounded_unresolved_claim"
            method = "unbounded"
            if peer_estimate is not None and peer_estimate.get("peer_count"):
                basis = (
                    f"peer statistical estimate retained as conditional sensitivity only ({peer_estimate['basis']}); "
                    "no independent issuer-specific corroboration or justified issuer bound, therefore unresolved"
                )
            elif stale_value is not None:
                basis = (
                    f"stale observation ({stale_source}) retained as historical evidence only; no positive evidence it bounds the "
                    f"current {key} claim and no peer observation available, therefore unresolved"
                )
            else:
                basis = "no stale observation and no peer explicitly reports this item; unresolved (missing != zero)"
        record = {
            "item": key,
            "bound": bound,
            "basis": basis,
            "method": method,
            "evidence_class": evidence_class,
            "role": "asset" if is_asset else "claim",
            "currency": valuation_currency,
            "unit": scale_unit,
            "stale_observation": {"source": stale_source, "value": stale_value} if stale_value is not None else None,
            "peer_estimate": peer_estimate if peer_estimate is not None and peer_estimate.get("peer_count") else None,
            "direction_evidence": "not_used_stale_value_has_no_established_upper_bound_direction" if stale_value is not None and bound is None else None,
        }
        if bound is None and unbounded_with_peer:
            unbounded.append(record)
        elif is_asset:
            record["bound"] = max(0.0, float(bound))
            asset_bounds.append(record)
        else:
            record["bound"] = max(0.0, float(bound))
            claim_bounds.append(record)
    total_claim_bound = sum(max(0.0, float(row["bound"] or 0.0)) for row in claim_bounds)
    total_asset_bound = sum(max(0.0, float(row["bound"] or 0.0)) for row in asset_bounds)
    shares_raw = profile.get("shares")
    shares = float(shares_raw) if shares_raw is not None and math.isfinite(float(shares_raw)) and float(shares_raw) > 0 else None
    base_equity_raw = valuation.get("base_equity_value")
    base_equity = float(base_equity_raw) if base_equity_raw is not None and math.isfinite(float(base_equity_raw)) else None
    if base_equity is None and shares is not None:
        base_equity = float(valuation.get("base_value_per_share") or 0.0) * shares
    materiality_assessed = bool(base_equity is not None and math.isfinite(base_equity) and base_equity > 0)
    if materiality_assessed:
        low_equity = base_equity - total_claim_bound
        high_equity = base_equity + total_asset_bound
        low_ps = low_equity / shares if shares is not None else None
        high_ps = high_equity / shares if shares is not None else None
        material_bound = abs(total_claim_bound) > max(1e-6, 0.15 * abs(base_equity))
    else:
        # Missing materiality inputs must not imply immateriality: keep order-safe placeholders
        # that the eligibility validator rejects, and flag materiality explicitly unassessed.
        low_equity = None
        high_equity = None
        low_ps = None
        high_ps = None
        material_bound = True
    # Conditional sensitivity range from statistical peer estimates. This is never a published
    # bound and never satisfies bounded-claim eligibility.
    peer_claim_total = 0.0
    peer_asset_total = 0.0
    for key in unresolved:
        if key == "operating_lease_liabilities":
            continue
        estimate = next((row for row in peer_estimates if row["item"] == key), None)
        if estimate is not None and estimate.get("estimate_bound") is not None:
            if key in {"short_term_investments", "nonoperating_assets"}:
                peer_asset_total += float(estimate["estimate_bound"])
            else:
                peer_claim_total += float(estimate["estimate_bound"])
    peer_sensitivity = {
        "evidence_class": "statistical_peer_estimate",
        "publishable_bound": False,
        "status": "conditional_sensitivity_only",
        "estimates": peer_estimates,
        "total_claim_estimate": peer_claim_total,
        "total_asset_estimate": peer_asset_total,
        "low_equity_value": (base_equity - peer_claim_total) if base_equity is not None else None,
        "high_equity_value": (base_equity + peer_asset_total) if base_equity is not None else None,
        "low_value_per_share": ((base_equity - peer_claim_total) / shares) if base_equity is not None and shares is not None else None,
        "high_value_per_share": ((base_equity + peer_asset_total) / shares) if base_equity is not None and shares is not None else None,
        "note": "Peer-derived percentile x conservatism estimates are statistical scenarios, not issuer-specific upper bounds; they do not establish publishability.",
    }
    refusal = bool(unbounded)
    return {
        "unresolved_items": unresolved,
        "claim_bounds": claim_bounds,
        "asset_bounds": asset_bounds,
        "unbounded_items": unbounded,
        "peer_estimates": peer_estimates,
        "peer_estimate_sensitivity": peer_sensitivity,
        "total_claim_bound": total_claim_bound,
        "total_asset_bound": total_asset_bound,
        "base_equity_value": base_equity,
        "low_equity_value": low_equity,
        "high_equity_value": high_equity,
        "low_value_per_share": low_ps,
        "high_value_per_share": high_ps,
        "shares": shares,
        "shares_evidence": shares is not None,
        "currency": valuation_currency,
        "unit": scale_unit,
        "scale": "millions",
        "materiality_assessed": materiality_assessed,
        "materiality_threshold": 0.15,
        "materiality_basis": "total absolute claim bound vs 15% of base equity value",
        "claim_bounds_material": material_bound,
        "point_estimate_refused": refusal,
        "refusal_reasons": [f"unbounded_claim:{item['item']}" for item in unbounded] if refusal else [],
        "evidence_taxonomy": sorted(issuer_bound_classes | {"statistical_peer_estimate", "analyst_assumption", "unbounded_unresolved_claim"}),
        "method": "Unresolved optional/senior claims assumed zero in reported analytic point value; bounded range deducts only issuer-specific corroborated bounds (direct explicit issuer zero, independently corroborated absence, deterministic issuer derivation, or evidence-grounded contractual bound). Peer-derived percentiles are statistical estimates used only for conditional sensitivity analysis and never establish publishability; stale observations are historical evidence only; unbounded items trigger refusal.",
    }


def _confidence_and_uncertainty(  # pylint: disable=too-many-branches,too-many-statements,unused-argument
    *,
    profile: dict,
    financial_package: dict,
    research: dict,
    peers: dict,
    dependencies: dict,
    valuation: dict,
    economic_validation: dict,
    adversarial: dict,
    claims_bounds: dict,
    stability: dict | None,
    market: dict,
    redflag_consequences: dict | None = None,
    translation_treatment: dict | None = None,
) -> dict:
    if translation_treatment is None:
        from .translation import assess_translation_treatment  # pylint: disable=import-outside-toplevel

        translation_treatment = assess_translation_treatment(
            identity=profile.get("identity") if isinstance(profile.get("identity"), dict) else None,
            market=market,
            financial_package=financial_package,
            valuation=valuation,
            profile=profile,
        )
    fq = financial_package.get("financial_data_quality") or {}
    data_score = 100.0
    data_issues = []
    # Data-quality confidence reflects core valuation inputs. Archetype/standard-specific optional
    # fields (content assets, IFRS/ finance leases, inventory, periodic interest splits) are still
    # reported separately but cannot dominate confidence when not required by the model.
    missing_required = fq.get("missing_required_metric_count")
    missing_optional = fq.get("missing_optional_metric_count")
    stale_required = fq.get("stale_required_metric_count")
    stale_optional = fq.get("stale_optional_metric_count")
    if missing_required is None:
        missing_required = fq.get("missing_metric_count", 0)
    if missing_optional is None:
        missing_optional = max(0, int(fq.get("missing_metric_count", 0)) - int(missing_required))
    if stale_required is None:
        stale_required = fq.get("stale_metric_count", 0)
    if stale_optional is None:
        stale_optional = 0
    data_score -= 5.0 * min(5, int(missing_required))
    data_score -= min(2.0, 0.25 * int(missing_optional))
    data_score -= 4.0 * min(4, int(stale_required))
    if missing_required:
        data_issues.append(f"{missing_required} required valuation metric groups unavailable")
    if stale_required:
        data_issues.append(f"{stale_required} stale required metrics")
    if (fq.get("annual_reconciliation") or {}).get("warnings"):
        data_score -= 8.0
        data_issues.append("annual/SEC-FMP reconciliation warnings")
    if not (fq.get("interim_reconciliation") or {}).get("available"):
        data_score -= 10.0
        data_issues.append("interim quarterly numeric statements unavailable")
    elif (fq.get("interim_reconciliation") or {}).get("ttm_supersedes_annual"):
        data_issues.append("valuation uses TTM income with annual cash-flow ratios")
    if claims_bounds.get("unresolved_items"):
        data_score -= min(20.0, 5.0 * len(claims_bounds["unresolved_items"]))
        data_issues.append(f"{len(claims_bounds['unresolved_items'])} unresolved claim/bridge items bounded/assumed")
    if claims_bounds.get("point_estimate_refused"):
        data_score -= 35.0
        data_issues.append("point estimate refused due to unbounded claim")
    if claims_bounds.get("claim_bounds_material"):
        data_score -= 12.0
        data_issues.append(f"bounded unresolved claims are material ({claims_bounds.get('total_claim_bound', 0):,.1f} valuation-currency million)")
    model_score_beta_penalty = 6.0 if (market.get("beta_detail") or {}).get("status") == "computed_short_window_provider_limited" else 0.0
    if translation_treatment.get("fx", {}).get("required") and not translation_treatment.get("fx", {}).get("verified"):
        data_score -= 10.0
        data_issues.append("FX translation approximated")
    if translation_treatment.get("instrument", {}).get("is_depositary_receipt") and not translation_treatment.get("share_ratio", {}).get("verified"):
        data_score -= 8.0
        data_issues.append("ADS ratio estimate low confidence")
    if fq.get("subsequent_filings"):
        data_issues.append(f"{len(fq['subsequent_filings'])} subsequent filings captured")
    data_score = max(0.0, min(100.0, data_score))

    model_score = 100.0
    model_issues = []
    terminal_share = (valuation.get("terminal_value_dependence") or {}).get("terminal_value_share") or 0.0
    if terminal_share:
        penalty = max(0.0, (terminal_share - 0.65) * 100.0)
        model_score -= min(25.0, penalty)
        if terminal_share > 0.75:
            model_issues.append(f"terminal value {terminal_share:.0%} of EV")
    if economic_validation.get("material_departures"):
        count = len(economic_validation["material_departures"])
        model_score -= min(20.0, 5.0 * count)
        model_issues.append(f"{count} material forecast departures from history/peers")
    if economic_validation.get("revisions"):
        model_score -= min(15.0, 5.0 * len(economic_validation["revisions"]))
        model_issues.append(f"{len(economic_validation['revisions'])} forecasts revised/rejected by economic validation")
    # Penalize validated blocking highs, not raw AI severity claims. Run the deterministic
    # adversarial validator whenever an embedded validated result is absent (including cached
    # legacy reviews), so scoring never falls back to raw severity. The production orchestrator
    # precomputes this once and embeds it, so the validator still runs only once per analysis;
    # this fallback covers direct/cached callers using the context available here.
    _validation = adversarial.get("validation") if isinstance(adversarial.get("validation"), dict) else None
    _validation_source = "embedded_validation"
    if not _validation or _validation.get("schema") != "adversarial_review_validation_v1":
        from .economic_validation import validate_adversarial_review  # pylint: disable=import-outside-toplevel

        _validation = validate_adversarial_review(
            adversarial if isinstance(adversarial, dict) else {},
            assumptions=(economic_validation.get("accepted_assumptions") if isinstance(economic_validation, dict) else None),
            actuals=(profile.get("actuals") if isinstance(profile, dict) else None),
            forecast={"warnings": list(economic_validation.get("warnings") or [])} if isinstance(economic_validation, dict) else None,
        )
        _validation_source = "computed_in_confidence_scoring"
    if _validation and _validation.get("schema") == "adversarial_review_validation_v1":
        _vrows = _validation.get("challenges") if isinstance(_validation.get("challenges"), list) else []
        _blocking_highs = [row for row in _vrows if isinstance(row, dict) and row.get("blocking")] if _vrows else []
        _blocking_count = len(_blocking_highs) if _vrows else int(_validation.get("blocking_high_count") or 0)
        if _blocking_count:
            model_score -= min(20.0, 7.0 * _blocking_count)
            model_issues.append(f"{_blocking_count} validated blocking high-severity adversarial challenges")
        _credible_rows = [row for row in _vrows if isinstance(row, dict) and row.get("credible_unresolved")] if _vrows else []
        _credible_count = len(_credible_rows) if _vrows else int(_validation.get("credible_unresolved_count") or 0)
        if _credible_count:
            # Credible but unproven challenges widen uncertainty/sensitivity without masquerading
            # as blocking highs; eligibility separately routes them to manual review.
            model_score -= min(10.0, 4.0 * _credible_count)
            model_issues.append(f"{_credible_count} credible unresolved adversarial challenges require manual review/sensitivity")
        if _validation.get("verdict") == "challenged" and _blocking_count:
            model_score -= 8.0
            model_issues.append(f"validated adversarial verdict: {_validation.get('verdict')}")
        elif _validation.get("no_material_challenge_justified"):
            model_issues.append("adversarial review: no material challenge justified")
    else:
        high_challenges = [c for c in (adversarial.get("material_challenges") or []) if isinstance(c, dict) and str(c.get("severity", "")).lower() == "high"]
        if high_challenges:
            model_score -= min(20.0, 7.0 * len(high_challenges))
            model_issues.append(f"{len(high_challenges)} high-severity adversarial challenges")
        if adversarial.get("verdict") in {"challenged", "insufficient_evidence"}:
            model_score -= 8.0
            model_issues.append(f"adversarial verdict: {adversarial.get('verdict')}")
    if not peers.get("baskets") or not any(basket.get("adequate") for basket in (peers.get("baskets") or {}).values()):
        model_score -= 10.0
        model_issues.append("inadequate peer sample")
    if dependencies.get("coverage", {}).get("quantitative_edges", 0) == 0:
        model_score -= 8.0
        model_issues.append("no quantitatively integrated dependency edges")
    if stability and stability.get("material_instability_detected"):
        model_score -= 15.0
        model_issues.append(f"AI generation instability: {', '.join(stability.get('material_unstable_metrics', []))}")
    if stability and (stability.get("primary_comparison") or {}).get("within_observed_range") is False:
        model_score -= 10.0
        model_issues.append("primary AI valuation lies outside the five-run independent generation range; evidence-based reconciliation required")
    model_score -= model_score_beta_penalty
    if model_score_beta_penalty:
        model_issues.append("short-window fallback beta used (FMP beta unavailable)")
    model_score = max(0.0, min(100.0, model_score))

    business_score = 100.0
    business_issues = []
    capex_ratio = ((research.get("financial_position") or {}).get("metrics") or {}).get("capex_intensity")
    if redflag_consequences is None and capex_ratio is not None and capex_ratio > 0.20:
        business_score -= 15.0
        business_issues.append(f"capital intensity {capex_ratio:.0%} of revenue")
    if redflag_consequences is None:
        business_issues.append("advanced red-flag assessment unavailable; legacy flags are not scored")
    else:
        causes = set(redflag_consequences.get("reduced_confidence_causes") or [])
        critical = set(redflag_consequences.get("critical_causes") or [])
        # Five points per noncritical cause, ten per critical cause; cap at 40.
        # Critical causes are included even if absent from the reduced-confidence list.
        penalty = min(40.0, 5.0 * len(causes - critical) + 10.0 * len(critical))
        business_score -= penalty
        if penalty:
            business_issues.append(f"advanced red-flag causes: {', '.join(sorted(causes | critical))} (penalty {penalty:g}, capped at 40)")
    sector = str(market.get("sector") or "").lower()
    if any(term in sector for term in ("energy", "materials", "semiconductor", "auto")):
        business_score -= 8.0
        business_issues.append(f"cyclical/regulatory sector exposure: {market.get('sector')}")
    # Coverage-aware business risk: an issuer whose business/governance risk categories are largely
    # unassessed must never read as low risk. The score is capped by the assessed fraction and the label
    # is downgraded to reflect insufficient evidence rather than a clean bill of health.
    coverage = (redflag_consequences or {}).get("coverage") or {}
    assessed_fraction = coverage.get("assessed_fraction")
    coverage_label = "insufficient_evidence"
    if isinstance(assessed_fraction, (int, float)):
        coverage_cap = 100.0 * float(assessed_fraction) + 25.0  # e.g. 31% assessed -> cap ~56
        if business_score > coverage_cap:
            business_score = coverage_cap
            business_issues.append(f"business risk capped at {coverage_cap:.0f} because only {assessed_fraction:.0%} of risk categories were assessed")
        if assessed_fraction < 0.5:
            coverage_label = "insufficient_evidence"
        elif assessed_fraction < 0.75:
            coverage_label = "partially_assessed"
        else:
            coverage_label = "assessed"
            coverage_cap = 100.0
    business_score = max(0.0, min(100.0, business_score))

    overall = round(0.35 * data_score + 0.40 * model_score + 0.25 * business_score, 1)
    confidence_label = "high" if overall >= 75 else ("medium" if overall >= 50 else "low")
    if claims_bounds.get("point_estimate_refused"):
        confidence_label = "refused"
    drivers = []
    for row in (valuation.get("driver_contributions") or {}).get("drivers", []):
        drivers.append({"input": row.get("driver"), "value_change_per_share": row.get("value_change"), "sensitivity": row.get("sensitivity")})
    drivers.sort(key=lambda row: abs(float(row.get("value_change_per_share") or 0.0)), reverse=True)
    return {
        "overall_score_0_100": overall,
        "confidence_label": confidence_label,
        "category_assessment": {
            "financial_data_quality": {"score": round(data_score, 1), "label": "high" if data_score >= 75 else "medium" if data_score >= 50 else "low", "issues": data_issues},
            "model_uncertainty": {"score": round(model_score, 1), "label": "low" if model_score >= 75 else "medium" if model_score >= 50 else "high", "issues": model_issues},
            "company_business_risk": {
                "score": round(business_score, 1),
                "label": "low" if (business_score >= 75 and coverage_label == "assessed") else "medium" if business_score >= 50 else "high",
                "issues": business_issues,
                "risk_coverage": coverage_label,
                "assessed_fraction": assessed_fraction,
                "note": "Label reflects both assessed risk severity and how much of the risk taxonomy was actually assessed; insufficient coverage cannot read as low risk.",
            },
        },
        "adversarial_validation": _validation,
        "adversarial_validation_source": _validation_source,
        "dominant_uncertainty_inputs": drivers[:5],
        "terminal_value_share": terminal_share,
        "investment_attractiveness_is_separate": True,
        "investment_attractiveness_note": "Valuation upside/downside vs price is reported separately and is not the same as confidence, business risk or data quality.",
        "uncertainty_interval_note": "Valuation range combines scenarios, method outputs, claim-bound adjustments and explicit AI/economic challenges; intervals widen rather than average incompatible theses.",
    }


def assess_cost_of_capital_valuation_reliability(cost_cap: dict, valuation: dict) -> dict:
    """Flag narrow WACC/terminal spreads and excessive terminal sensitivity; refuse central estimates when justified."""
    wacc = float(cost_cap.get("wacc") or 0.0)
    terminal_growth = None
    for assumption in valuation.get("assumptions") or []:
        if assumption.get("metric") == "terminal_growth":
            values = assumption.get("values") or []
            if values:
                terminal_growth = float(values[0])
            break
    if terminal_growth is None:
        terminal_growth = 0.03
    spread = wacc - terminal_growth
    terminal_dep = valuation.get("terminal_value_dependence") or {}
    terminal_share = float(terminal_dep.get("terminal_value_share") or 0.0)
    base_value = valuation.get("base_value_per_share")
    sensitivity = (valuation.get("sensitivity") or {}).get("wacc_terminal_growth") or {}
    row_values = [float(v) for v in sensitivity.get("row_values") or []]
    col_values = [float(v) for v in sensitivity.get("column_values") or []]
    cells = sensitivity.get("cells") or []
    base_cell_value = None
    wacc_plus_value = None
    growth_reference_value = None
    growth_reference_step = None

    def _nearest_index(values: list[float], target: float):
        if not values:
            return None
        return min(range(len(values)), key=lambda idx: abs(values[idx] - target))

    def _value_at(row_idx, col_idx):
        if row_idx is None or col_idx is None or row_idx >= len(cells):
            return None
        row = cells[row_idx]
        row_cells = row.get("cells") or []
        if col_idx >= len(row_cells):
            return None
        return row_cells[col_idx].get("value")

    if cells and row_values and col_values:
        row_idx = _nearest_index(row_values, wacc)
        col_idx = _nearest_index(col_values, terminal_growth)
        base_cell_value = _value_at(row_idx, col_idx)
        row_plus = _nearest_index(row_values, wacc + 0.01)
        if row_plus is not None and row_values[row_plus] > wacc:
            wacc_plus_value = _value_at(row_plus, col_idx)
        growth_plus_idx = _nearest_index(col_values, terminal_growth + 0.005)
        if growth_plus_idx is not None and col_values[growth_plus_idx] > terminal_growth:
            growth_reference_value = _value_at(row_idx, growth_plus_idx)
            growth_reference_step = col_values[growth_plus_idx] - terminal_growth
        else:
            growth_minus_idx = _nearest_index(col_values, terminal_growth - 0.005)
            if growth_minus_idx is not None and col_values[growth_minus_idx] < terminal_growth:
                growth_reference_value = _value_at(row_idx, growth_minus_idx)
                growth_reference_step = col_values[growth_minus_idx] - terminal_growth
    denominator = float(base_cell_value if base_cell_value not in (None, 0) else (base_value or 0.0))
    wacc_sensitivity = abs(float(wacc_plus_value) / denominator - 1.0) if wacc_plus_value is not None and denominator else None
    growth_sensitivity = abs(float(growth_reference_value) / denominator - 1.0) if growth_reference_value is not None and denominator else None
    beta_reliability = cost_cap.get("beta_reliability") or {}
    beta_status = str(beta_reliability.get("status") or ((cost_cap.get("company_beta_detail") or {}).get("reliability") or "unknown"))
    checks = {
        "wacc": wacc,
        "terminal_growth": terminal_growth,
        "wacc_minus_terminal_growth": spread,
        "narrow_wacc_terminal_spread": bool(spread < 0.015),
        "terminal_value_share": terminal_share,
        "excessive_terminal_value_dependence": bool(terminal_share > 0.85),
        "wacc_plus_1pp_value": wacc_plus_value,
        "terminal_growth_reference_value": growth_reference_value,
        "terminal_growth_reference_step": growth_reference_step,
        "wacc_plus_1pp_relative_change": wacc_sensitivity,
        "terminal_growth_0_5pp_relative_change": growth_sensitivity,
        "excessive_terminal_sensitivity": bool((wacc_sensitivity is not None and wacc_sensitivity > 0.35) or (growth_sensitivity is not None and growth_sensitivity > 0.35)),
        "beta_reliability_status": beta_status,
        "beta_uncertainty_range": cost_cap.get("beta_uncertainty_range"),
        "country_risk_premium_weighted": cost_cap.get("country_risk_premium_weighted"),
        "country_exposure_basis": cost_cap.get("country_exposure_basis"),
    }
    reasons = []
    if checks["narrow_wacc_terminal_spread"]:
        reasons.append("narrow_wacc_minus_terminal_growth_spread")
    if checks["excessive_terminal_value_dependence"] and checks["excessive_terminal_sensitivity"]:
        reasons.append("excessive_terminal_value_dependence_and_sensitivity")
    if checks["narrow_wacc_terminal_spread"] and beta_status in {"low", "unreliable"}:
        reasons.append("narrow_spread_with_low_reliability_beta")
    refused = bool(reasons)
    return {
        "checks": checks,
        "central_estimate_refused": refused,
        "refusal_reasons": reasons,
        "status": "conditional_scenarios_only_wacc_terminal_unreliable" if refused else "central_estimate_allowed_with_reliability_checks",
        "notice": "Narrow WACC-minus-terminal-growth spreads and excessive terminal sensitivity make a single central value unreliable; conditional scenario values are reported instead."
        if refused
        else "WACC/terminal spread and sensitivity within configured reliability thresholds.",
    }
