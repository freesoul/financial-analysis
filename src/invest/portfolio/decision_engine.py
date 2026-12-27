# pylint: disable=cell-var-from-loop,consider-using-enumerate,expression-not-assigned,import-outside-toplevel,line-too-long,missing-function-docstring,redefined-outer-name,too-many-arguments,too-many-branches,too-many-locals,too-many-return-statements,too-many-statements,unused-argument,use-maxsplit-arg,too-many-lines
"""Milestone 7.3 — portfolio decision engine orchestration and reporting.

A bounded orchestrator that reuses the working components instead of duplicating them:

1. ``build_security_inputs`` runs the existing 7.2E red-flag portfolio assessment (M4 research +
   M6 valuation + findings) and reuses the cached analyses.
2. 7.3A builds the unified security assessments, expected returns, eligibility/calibration and the
   research-completion plan.
3. 7.3B builds the investable base, shrunk covariance, optimizer and concentration analysis.
4. 7.3C converts targets into implementable trades with costs, tax lots and funding.
5. 7.3D classifies decisions, compares counterfactuals, and (optionally) runs an advisory AI review.

The report is private (aggregated numbers under the gitignored cache directory) and discloses stale
sessions/prices, missing transaction history and incomplete tax-lot data.  Nothing here places
orders or mutates broker state.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from ..coercion import parse_date, to_float
from ..redflags.portfolio_service import (
    DEFAULT_ANALYSES_DIR,
    DEFAULT_CACHE_DIR,
    _acquire_analyses,
    _load_analysis_file,
    build_portfolio_report,
    resolve_positions,
)
from ..reporting.render import report_to_json
from ..valuation.workbook import write_xlsx
from .ai_review import adversarial_review
from .concentration import analyse_concentration, factor_exposure_by_asset
from .costs import default_cost_profile, disposal_tax, holding_period_months, lot_gains, tax_rules
from .counterfactuals import compare_alternatives
from .coverage import coverage_report, expected_return_distribution
from .decisions import build_decisions
from .eligibility import action_permissions, calibrate_findings
from .expected_returns import canonical_return_basis
from .multiaccount import compute_trades
from .optimizer import asset_class_targets, build_investable_base, optimize_portfolio
from .research_decisions import decisions_for_issuer, load_decisions
from .research_plan import research_plan
from .risk_market import _asset_return_panel
from .security_assessment import build_security_assessment, market_baseline_assessment
from .security_covariance import build_security_covariance, correlation_fingerprint, covariance_for_assets, stress_covariance
from .strategic import equity_sleeve_constraints, implementation_gaps

DEFAULT_OUT_DIR = Path(".cache/rebuild/portfolio")
STALE_SESSION_DAYS = 3
STALE_PRICE_DAYS = 5
DEFAULT_BASELINE_RETURN = 0.05

VIEW_COMMANDS = {
    "security-assessment",
    "opportunities-existing",
    "optimize",
    "rebalance",
    "actions",
    "decision-report",
}


# Shared scalar/date coercion helpers.
_num = to_float
_parse_date = parse_date


def _rekey_listing_covariance(result: dict, listing_to_asset: dict[str, str]) -> dict:
    """Map a listing-level covariance result onto optimiser asset ids (first listing per asset)."""
    est_order = result.get("asset_order") or []
    cov = result.get("covariance") or []
    keep = [(i, listing_to_asset[lid]) for i, lid in enumerate(est_order) if lid in listing_to_asset]
    if not keep:
        return {**result, "asset_order": [], "covariance": [], "missing_assets": []}
    new_order = [asset for _, asset in keep]
    idx = [i for i, _ in keep]
    new_cov = [[cov[a][b] for b in idx] for a in idx]
    return {**result, "asset_order": new_order, "covariance": new_cov}


def _covariance_block(computed: dict, market_data: dict, base: dict, as_of: str | None) -> dict:
    """Security-level covariance via the shared pairwise engine, mapped to the optimiser asset order.

    The engine keys positions by ``issuer:<issuer_id>`` (or listing) in the computed portfolio; the
    optimiser uses the same ``asset_id`` scheme, so the mapping is direct.  Securities the engine
    cannot estimate receive a conservative proxy variance/correlation (never zero correlation).
    """
    if not market_data:
        return {"status": "unavailable", "reason": "no market data supplied", "asset_order": [], "covariance": [], "missing_assets": []}
    # The shared engine keys positions by their listing id. Map each optimiser asset_id (issuer:<id>
    # or listing:<id>) to the listing-level asset that represents it (first investable listing).
    listing_to_asset = {}
    for asset_id in base.get("investable_asset_ids") or []:
        holding = (base.get("holdings") or {}).get(asset_id) or {}
        for listing in holding.get("listings") or []:
            lid = listing.get("listing_id")
            if lid and lid not in listing_to_asset:
                listing_to_asset[lid] = asset_id
                break
    result = build_security_covariance(computed, market_data, assets=None, as_of=as_of)
    # Re-key the engine's listing-level covariance onto optimiser asset ids.
    result = _rekey_listing_covariance(result, listing_to_asset)
    order = base.get("investable_asset_ids") or []
    # Realistic proxy variance: average estimated variance (falls back to a 15%-vol default).
    est = result.get("covariance") or []
    est_order = result.get("asset_order") or []
    if est:
        idx = {aid: i for i, aid in enumerate(est_order)}
        variances = [est[idx[a]][idx[a]] for a in est_order if a in idx]
        proxy_var = (sum(variances) / len(variances)) if variances else 0.0225
    else:
        proxy_var = 0.0225
    mapping = covariance_for_assets(result, order, proxy_var, proxy_variance=proxy_var)
    return {**result, **mapping, "asset_status": result.get("asset_status"), "correlation_extremes": result.get("correlation_extremes")}


def _market_history_by_issuer(computed: dict, market_data: dict, as_of: str | None, issuer_map: dict[str, str] | None = None) -> dict:
    """Expose the shared risk engine's per-asset historical coverage keyed by issuer.

    This is the same return panel used by covariance and market-risk calculations, so the
    integrated report reflects actual stored price/FX observations instead of reporting unknown.
    """
    if not market_data:
        return {}
    as_of_date = _parse_date(as_of) or datetime.now(UTC).date()
    panel = _asset_return_panel(
        computed,
        market_data,
        as_of_date,
        {"data_frequency": "monthly", "periods_per_year": 12, "max_stale_days": 45, "covariance_min_observations": 24},
    )
    coverage = (panel.get("coverage") or {}).get("assets") or {}
    by_issuer: dict[str, dict] = {}
    for asset in panel.get("assets") or []:
        asset_id = str(asset.get("asset_id"))
        cov = coverage.get(asset_id) or {}
        raw_issuer = str(asset.get("issuer_id") or "")
        issuer_lookup = issuer_map if isinstance(issuer_map, dict) else {}
        issuer_id = raw_issuer.split("issuer:", 1)[1] if raw_issuer.startswith("issuer:") else raw_issuer
        if not issuer_id or issuer_id == "None":
            issuer_id = (
                issuer_lookup.get(asset_id)
                or issuer_lookup.get(str(asset.get("listing_id") or ""))
                or issuer_lookup.get(str(asset.get("instrument_id") or ""))
                or issuer_lookup.get(str(asset.get("symbol") or "").upper())
                or asset_id
            )
        if str(issuer_id).startswith("issuer:"):
            issuer_id = str(issuer_id).split("issuer:", 1)[1]
        issuer_id = str(issuer_id)
        is_cash = bool(asset.get("is_cash"))
        status = cov.get("status")
        price_data_present = (not is_cash) and bool(cov.get("price_start")) and status != "missing_price_history"
        currency_converted = bool(cov.get("currency_converted"))
        fx_observations = int(cov.get("fx_observations") or 0)
        listing_currency_matched = (not currency_converted) or fx_observations >= 2
        observations = int(cov.get("observations") or 0)
        local_observations = int(cov.get("local_observations") or 0)
        start = _parse_date(cov.get("price_start"))
        end = _parse_date(cov.get("price_end"))
        duration_days = max(0, (end - start).days) if start and end else 0
        enough_observations = observations >= 24
        enough_duration = duration_days >= 365
        listing_row = {
            "asset_id": asset_id,
            "listing_id": asset.get("listing_id"),
            "symbol": asset.get("symbol"),
            "currency": asset.get("currency"),
            "is_cash": is_cash,
            "status": status,
            "price_data_present": price_data_present,
            "observations": observations,
            "local_observations": local_observations,
            "fx_observations": fx_observations,
            "currency_converted": currency_converted,
            "listing_currency_matched": listing_currency_matched,
            "price_start": cov.get("price_start"),
            "price_end": cov.get("price_end"),
            "duration_days": duration_days,
            "sufficient_observations": enough_observations,
            "sufficient_duration": enough_duration,
            "eligible_for_volatility": bool(
                listing_currency_matched and ((is_cash and status in {"constant_nominal_base_cash", "available_fx_cash"}) or (price_data_present and local_observations >= 12))
            ),
            "eligible_for_covariance": bool(price_data_present and enough_observations and listing_currency_matched),
            "eligible_for_historical_performance_reconstruction": bool(price_data_present and observations >= 20 and enough_duration and listing_currency_matched),
            "return_basis": cov.get("return_basis"),
            "price_adjusted_for_distributions": cov.get("price_adjusted_for_distributions"),
        }
        entry = by_issuer.setdefault(
            issuer_id,
            {
                "issuer_id": issuer_id,
                "source": "portfolio risk market-data return panel",
                "listings": [],
                "not_applicable": False,
                "historical_performance_basis": "reconstructed_current_holdings_history",
                "actual_historical_investor_performance_available": False,
            },
        )
        entry["listings"].append(listing_row)
        if is_cash and status in {"constant_nominal_base_cash", "available_fx_cash"}:
            entry["not_applicable"] = all(row.get("is_cash") for row in entry["listings"])
            entry["reason"] = "nominal cash balances do not require a price-history series"
    return by_issuer


def _stale_sessions(portfolio: dict, as_of: str) -> list[dict]:
    rows = []
    as_of_date = _parse_date(as_of) or datetime.now(UTC).date()
    for account_id, account in (portfolio.get("accounts") or {}).items():
        updated = _parse_date(account.get("updated_at") or account.get("as_of")) or _parse_date(portfolio.get("updated_at") if portfolio else None)
        if updated is not None:
            age = (as_of_date - updated).days
            rows.append({"account_id": account_id, "broker": account.get("broker"), "updated_at": updated.isoformat(), "age_days": age, "stale": age > STALE_SESSION_DAYS})
    return rows


def _stale_prices(computations: dict, as_of: str) -> list[dict]:
    rows = []
    as_of_date = _parse_date(as_of) or datetime.now(UTC).date()
    for position in computations.get("positions") or []:
        price_date = _parse_date(position.get("price_date"))
        if price_date is None:
            continue
        age = (as_of_date - price_date).days
        if age > STALE_PRICE_DAYS:
            rows.append({"symbol": position.get("symbol"), "price_date": price_date.isoformat(), "age_days": age})
    return rows


def _transaction_history(portfolio: dict) -> dict:
    rows = []
    for account_id, account in (portfolio.get("accounts") or {}).items():
        broker = account.get("broker")
        if broker == "ibkr":
            rows.append({"account_id": account_id, "broker": broker, "history_available": False, "reason": "IBKR Flex transaction ledger is not exposed read-only; tax lots come from the snapshot."})
        elif broker == "etoro":
            rows.append({"account_id": account_id, "broker": broker, "history_available": True, "reason": "closed-trade history present where the account allows it."})
    return {"accounts": rows}


def _lot_coverage(computations: dict) -> dict:
    with_dates = 0
    for position in computations.get("positions") or []:
        if position.get("acquisition_date"):
            with_dates += 1
    total = len(computations.get("positions") or [])
    return {
        "positions_with_acquisition_date": with_dates,
        "positions_total": total,
        "fraction": (with_dates / total) if total else None,
        "note": "Acquisition dates are drawn from broker tax lots; where missing, lot-level holding-period and tax-lot selection cannot be computed.",
    }


def _portfolio_restricted(computations: dict) -> dict:
    restricted = computations.get("restricted_assets") or {}
    return {"rows": restricted.get("restricted_positions") or [], "count": len(restricted.get("restricted_positions") or [])}


def _merge_cost_overrides(profiles: dict, overrides: dict | None) -> dict:
    if not overrides:
        return profiles
    merged = {broker: dict(profile) for broker, profile in profiles.items()}
    for broker, patch in overrides.items():
        bucket = merged.setdefault(broker, dict(profiles.get("default") or {}))
        bucket.update(patch)
    return merged


def _legacy_costs(computed: dict) -> dict:
    profiles = {}
    for account in (computed.get("accounts") or {}).values():
        broker = str(account.get("broker") or "default").lower()
        profiles[broker] = default_cost_profile(broker)
    return profiles


def _apply_tax_estimate(trades: dict, base: dict, computed: dict, portfolio: dict, *, as_of: str, jurisdiction: str) -> dict:
    rules = tax_rules(jurisdiction, as_of=as_of)
    lots_by_key: dict[tuple[str, str, str], list[dict]] = {}
    lots_by_symbol: dict[str, list[dict]] = {}

    def _lot_key(account_id, listing_id, symbol):
        return (str(account_id or ""), str(listing_id or ""), str(symbol or "").upper())

    for position in computed.get("positions") or []:
        if position.get("nontradable"):
            continue
        symbol = str(position.get("symbol") or "").upper()
        cost_basis = _num(position.get("cost_basis_base"))
        quantity = _num(position.get("quantity"))
        price = _num(position.get("market_price"))
        base_currency = _num(position.get("market_value_base"))
        per_unit = (cost_basis / quantity) if quantity and cost_basis is not None else None
        currency_price = (base_currency / quantity) if quantity and base_currency is not None else price
        # Never fabricate a true acquisition date from a snapshot: when the broker does not assert
        # a true acquisition source, a snapshot-provided date cannot establish holding period.
        acquisition_source = position.get("acquisition_source") or "snapshot"
        lot = {
            "lot_id": position.get("lot_id"),
            "quantity": quantity,
            "cost_basis_per_unit": per_unit,
            "acquisition_date": position.get("acquisition_date"),
            "acquisition_source": acquisition_source,
            "currency": position.get("currency"),
            "market_price": currency_price,
        }
        lots_by_key.setdefault(_lot_key(position.get("account_id"), position.get("listing_id"), symbol), []).append(lot)
        lots_by_symbol.setdefault(symbol, []).append(lot)
    tax_rows = []
    for sell in trades.get("sells") or []:
        symbol = str(sell.get("symbol") or "").upper()
        key = _lot_key(sell.get("account_id"), sell.get("listing_id"), symbol)
        lots = lots_by_key.get(key) or lots_by_symbol.get(symbol) or []
        if not lots:
            unknown = {"status": "unknown", "tax": None, "confidence": "insufficient_information", "note": "insufficient lot data for disposal; tax not assumed zero"}
            sell["tax"] = {"estimate": unknown, "lot_gains": None, "lot_selection": "fifo", "reason": "insufficient_lot_data"}
            tax_rows.append({"symbol": symbol, "status": "insufficient_lot_data", "tax": None, "confidence": "insufficient_information"})
            continue
        quantity = abs(_num(sell.get("quantity")) or 0.0)
        value_base = abs(_num(sell.get("value_base")) or 0.0)
        unit_base = (value_base / quantity) if quantity > 0 and value_base > 0 else (lots[0].get("market_price") or sell.get("price"))
        if any(lot.get("cost_basis_per_unit") is None for lot in lots):
            unknown = {"status": "unknown", "tax": None, "confidence": "insufficient_information", "note": "cost basis missing for at least one tax lot; tax not assumed zero"}
            sell["tax"] = {
                "rules": {k: rules.get(k) for k in ("jurisdiction", "version", "effective_from", "status", "confidence")},
                "estimate": unknown,
                "lot_gains": None,
                "lot_selection": "fifo",
                "reason": "insufficient_cost_basis",
            }
            tax_rows.append({"symbol": symbol, "status": "insufficient_lot_data", "tax": None, "confidence": "insufficient_information"})
            continue
        gain = lot_gains(lots, quantity, unit_base)
        months = [holding_period_months(lot.get("acquisition_date"), as_of, lot.get("acquisition_source")) for lot in lots]
        months = [m for m in months if m is not None]
        holding = min(months) if months else None
        if not gain["fifo"]["covered"]:
            unknown = {"status": "unknown", "tax": None, "confidence": "insufficient_information", "note": "disposal exceeds documented lot quantity; uncovered gain tax not assumed zero"}
            sell["tax"] = {
                "rules": {k: rules.get(k) for k in ("jurisdiction", "version", "effective_from", "status", "confidence")},
                "estimate": unknown,
                "lot_gains": gain,
                "lot_selection": "fifo",
                "reason": "insufficient_lot_quantity",
            }
            tax_rows.append({"symbol": symbol, "status": "insufficient_lot_data", "tax": None, "confidence": "insufficient_information", "realized_gain": gain["fifo"]["realized_gain"]})
            continue
        tax = disposal_tax(jurisdiction=jurisdiction, realized_gain=gain["fifo"]["realized_gain"], holding_months=holding, rules=rules)
        sell["tax"] = {"rules": {k: rules.get(k) for k in ("jurisdiction", "version", "effective_from", "status", "confidence")}, "estimate": tax, "lot_gains": gain, "lot_selection": "fifo"}
        tax_rows.append({"symbol": symbol, "status": tax.get("status"), "tax": tax.get("tax"), "confidence": tax.get("confidence"), "realized_gain": gain["fifo"]["realized_gain"]})
    return {
        "jurisdiction": jurisdiction,
        "rules": {k: rules.get(k) for k in ("jurisdiction", "version", "effective_from", "status", "confidence", "notes")},
        "rows": tax_rows,
        "note": rules.get("note") if isinstance(rules, dict) else None,
    }


def _decision_redflag_assessment(ai_client, analyses_dir, as_of_text, budget_eur, cache, computed, offline, redflag_report, research_execution, skip_redflags):
    # 1. Reuse the 7.2E portfolio assessment for findings and cached analyses. When the unified
    # analyzer supplies an executed research plan, its per-issuer outcomes are reused so the
    # research engine is not run twice and the budget cap is not bypassed.
    preacquired_outcomes = None
    if research_execution is not None:
        execution_analyses = research_execution.get("analyses") or {}
        preacquired_outcomes = {}
        for issuer_id, outcome in (research_execution.get("outcomes") or {}).items():
            merged = dict(outcome or {})
            if execution_analyses.get(issuer_id) is not None:
                merged["analysis"] = execution_analyses[issuer_id]
                merged.setdefault("source", "research_orchestration")
                merged.setdefault("schema_status", "compatible")
            preacquired_outcomes[issuer_id] = merged
    if skip_redflags and redflag_report is not None:
        redflags = redflag_report
    else:
        redflags = build_portfolio_report(
            computed,
            analyses_dir=analyses_dir,
            cache=cache,
            as_of=as_of_text,
            ai_client=ai_client,
            budget_eur=budget_eur,
            offline=offline,
            preacquired_outcomes=preacquired_outcomes,
        )
    per_issuer = redflags.get("per_issuer") or {}
    issued = redflags.get("issuers") or []
    return issued, per_issuer, redflags


def _decision_acquire_analyses(ai_client, analyses_dir, as_of_text, budget_eur, cache, computed, force_refresh, max_workers, offline, refresh_tickers, research_execution, research_plan_result):
    # 2. Acquire (or reuse cached) company analyses directly, keyed by issuer, reusing the exact
    # 7.2E acquisition chain. The batch acquisition isolates every issuer so a single failure can
    # NEVER discard the successes of the rest: a failure is classified and reported, and every
    # successfully acquired analysis is preserved. When the unified analyzer supplies an executed
    # research plan, its outcomes are reused instead of acquiring twice.
    eligible = []
    outcomes_by_issuer = {}
    acquisition_diagnostics = {"attempted": 0, "succeeded": 0, "failed": 0, "failures": [], "provider": "cached_analysis_library"}
    try:
        resolved_positions = resolve_positions(computed)
        eligible = [row for row in resolved_positions if row.get("research_eligible")]
    except Exception as exc:  # pylint: disable=broad-except
        eligible = []
        resolved_positions = []
        acquisition_diagnostics["failures"].append({"stage": "resolve_positions", "error_type": type(exc).__name__, "error": str(exc)[:300], "retryable": True})

    def _failure_classification(outcome: dict) -> tuple[str, bool]:
        schema_status = str(outcome.get("schema_status") or "").casefold()
        limitation = str(outcome.get("limitation") or "")
        rejection = str(outcome.get("rejection_reason") or "").casefold()
        if schema_status in {"legacy", "legacy_schema"}:
            return "legacy_schema", False
        if schema_status in {"incompatible", "incompatible_schema", "unsupported", "invalid"}:
            return "incompatible_schema", False
        if schema_status == "superseded":
            return "superseded_evidence", False
        if "point_in_time" in rejection or "future" in rejection or ("as_of" in rejection and "later" in rejection):
            return "point_in_time_refused", False
        if "offline" in limitation.casefold():
            return "unavailable_offline", True
        if schema_status in {"stale", "stale_data"}:
            return "stale_data", True
        return "unavailable_or_refused", True

    refresh_set = {str(item).strip().casefold() for item in (refresh_tickers or []) if str(item).strip()}
    if research_execution is not None:
        execution_analyses = research_execution.get("analyses") or {}
        execution_rows = {str(row.get("issuer_id")): row for row in (research_execution.get("issuers") or []) if isinstance(row, dict)}
        for row in eligible:
            issuer_id = str(row.get("issuer_id"))
            exec_row = execution_rows.get(issuer_id) or {}
            outcome = dict((research_execution.get("outcomes") or {}).get(issuer_id) or {})
            analysis = execution_analyses.get(issuer_id)
            if analysis is not None:
                outcome.update(
                    {
                        "analysis": analysis,
                        "source": outcome.get("source") or outcome.get("source_label") or "research_orchestration",
                        "cache_match_basis": outcome.get("cache_match_basis") or exec_row.get("cache_match_basis"),
                        "schema_status": outcome.get("schema_status") or exec_row.get("schema_status") or "compatible",
                        "analysis_as_of": outcome.get("analysis_as_of") or exec_row.get("analysis_as_of"),
                        "auto_analyzed": outcome.get("source_label") == "live_analysis" or outcome.get("auto_analyzed", False),
                    }
                )
            if outcome:
                outcomes_by_issuer[issuer_id] = outcome
    elif eligible:
        acquired: dict = {}
        refresh_rows = []
        batch_rows = []
        for row in eligible:
            keys = {str(row.get(field) or "").strip().casefold() for field in ("issuer_id", "ticker", "symbol", "name", "issuer_name")}
            if refresh_set and keys & refresh_set:
                refresh_rows.append(row)
            else:
                batch_rows.append(row)
        try:
            if batch_rows:
                acquired.update(
                    _acquire_analyses(
                        batch_rows,
                        analyses_dir=Path(analyses_dir) if analyses_dir else DEFAULT_ANALYSES_DIR,
                        cache_root=Path(cache) if cache else DEFAULT_CACHE_DIR,
                        as_of_text=as_of_text,
                        offline=offline,
                        ai_client=ai_client,
                        budget_eur=budget_eur,
                        skip_governance=True,
                        max_workers=max_workers,
                        force_refresh=force_refresh,
                    )
                )
            for row in refresh_rows:
                single = _acquire_analyses(
                    [row],
                    analyses_dir=Path(analyses_dir) if analyses_dir else DEFAULT_ANALYSES_DIR,
                    cache_root=Path(cache) if cache else DEFAULT_CACHE_DIR,
                    as_of_text=as_of_text,
                    offline=offline,
                    ai_client=ai_client,
                    budget_eur=budget_eur,
                    skip_governance=True,
                    max_workers=1,
                    force_refresh=True,
                )
                acquired.update(single)
        except Exception as exc:  # pylint: disable=broad-except
            acquisition_diagnostics["failures"].append(
                {
                    "stage": "acquire_batch",
                    "error_type": type(exc).__name__,
                    "error": str(exc)[:300],
                    "classification": _classify_acquisition_exception(exc)["classification"],
                    "retryable": _classify_acquisition_exception(exc)["retryable"],
                }
            )
        for row in eligible:
            issuer_id = str(row.get("issuer_id"))
            outcome = acquired.get(issuer_id) or {}
            outcomes_by_issuer[issuer_id] = outcome

    source_counts: dict[str, int] = {}
    match_basis_counts: dict[str, int] = {}
    schema_status_counts: dict[str, int] = {}
    limitation_counts: dict[str, int] = {}
    for row in eligible:
        acquisition_diagnostics["attempted"] += 1
        issuer_id = str(row.get("issuer_id"))
        outcome = outcomes_by_issuer.get(issuer_id) or {}
        if outcome.get("analysis"):
            acquisition_diagnostics["succeeded"] += 1
            source = str(outcome.get("source") or "unknown")
            source_counts[source] = source_counts.get(source, 0) + 1
            basis = outcome.get("cache_match_basis")
            if basis:
                match_basis_counts[str(basis)] = match_basis_counts.get(str(basis), 0) + 1
            schema_status = outcome.get("schema_status")
            if schema_status:
                schema_status_counts[str(schema_status)] = schema_status_counts.get(str(schema_status), 0) + 1
            if outcome.get("auto_analyzed"):
                acquisition_diagnostics["auto_analyzed"] = int(acquisition_diagnostics.get("auto_analyzed") or 0) + 1
        else:
            acquisition_diagnostics["failed"] += 1
            classification, retryable = _failure_classification(outcome)
            limitation = outcome.get("limitation") or outcome.get("reason")
            if limitation:
                lim_key = str(limitation)[:120]
                limitation_counts[lim_key] = limitation_counts.get(lim_key, 0) + 1
            acquisition_diagnostics["failures"].append(
                {
                    "issuer_id": row.get("issuer_id"),
                    "ticker": row.get("ticker") or row.get("symbol"),
                    "name": row.get("name") or row.get("issuer_name"),
                    "nav": row.get("nav"),
                    "stage": "acquire_none",
                    "limitation": limitation,
                    "rejection_reason": outcome.get("rejection_reason"),
                    "schema_status": outcome.get("schema_status"),
                    "cache_match_basis": outcome.get("cache_match_basis"),
                    "retryable": retryable,
                    "classification": classification,
                }
            )
    acquisition_diagnostics["affected_nav"] = sum(float(f.get("nav") or 0.0) for f in acquisition_diagnostics["failures"])
    acquisition_diagnostics["success_by_source"] = source_counts
    acquisition_diagnostics["cache_match_basis_counts"] = match_basis_counts
    acquisition_diagnostics["schema_status_counts"] = schema_status_counts
    acquisition_diagnostics["failure_limitation_counts"] = limitation_counts
    if research_plan_result is not None:
        acquisition_diagnostics["research_plan"] = research_plan_result
    if research_execution is not None:
        acquisition_diagnostics["research_execution"] = {
            "status": research_execution.get("status"),
            "estimated_spent_eur": research_execution.get("estimated_spent_eur"),
            "budget_eur": research_execution.get("budget_eur"),
            "summary": research_execution.get("summary"),
            "remaining_priorities": research_execution.get("remaining_priorities"),
        }
    return acquisition_diagnostics, outcomes_by_issuer, resolved_positions


def _decision_build_assessments(
    analyses_dir, as_of_text, base_currency, baseline_return, cache, computed, convergence_primary_case, inflation, issued, market_data, outcomes_by_issuer, per_issuer, redflags,
    research_execution, resolved_positions,
):
    # Issuer-id-keyed successful analyses (the stable key; tickers/names differ across sources).
    analyses_by_issuer = {str(iid): outcome["analysis"] for iid, outcome in outcomes_by_issuer.items() if outcome and outcome.get("analysis")}
    # 2a. Build 7.3A assessments per issuer using the analysis embedded in the red-flag report.
    assessments = []
    positions_by_issuer: dict[str, list[dict]] = {}
    for position in computed.get("positions") or []:
        key = str(position.get("issuer_id") or position.get("symbol"))
        positions_by_issuer.setdefault(key, []).append(position)
    issuer_map = _issuer_map_from_resolved(computed, resolved_positions)
    market_history_by_issuer = _market_history_by_issuer(computed, market_data or {}, as_of_text, issuer_map=issuer_map)
    for issuer in issued:
        issuer_id = str(issuer.get("issuer_id"))
        item = per_issuer.get(issuer_id) or {}
        listings = positions_by_issuer.get(issuer_id) or positions_by_issuer.get(str(issuer.get("symbol"))) or []
        # Prefer an analysis *this* engine acquired (issuer-keyed), falling back to the red-flag
        # report flag and the exported-analysis file. A success in our own acquisition is never
        # discarded because the separate red-flag pass missed it (and vice versa).
        analysis = analyses_by_issuer.get(issuer_id)
        if analysis is None and research_execution is None:
            # Point-in-time / refresh / offline orchestration decisions are authoritative: when a
            # research execution was supplied, a deferred/refused/stale outcome must NOT be bypassed
            # by reloading an arbitrary cached file.
            analysis = _load_issuer_analysis(
                redflags,
                issuer_id,
                cache_root=Path(cache) if cache else DEFAULT_CACHE_DIR,
                analyses_root=Path(analyses_dir) if analyses_dir else DEFAULT_ANALYSES_DIR,
                as_of_text=as_of_text,
            )
        if analysis is None and not item.get("analysis_available"):
            assessments.append(
                market_baseline_assessment(
                    issuer,
                    listings,
                    baseline_return=baseline_return,
                    base_currency=base_currency,
                    reason="no current company analysis",
                    market_history=market_history_by_issuer.get(issuer_id),
                )
            )
            continue
        assessment = build_security_assessment(
            issuer,
            analysis,
            item,
            listings,
            portfolio_id=computed.get("portfolio_id"),
            inflation=inflation,
            base_currency=base_currency,
            primary_case=convergence_primary_case,
            market_history=market_history_by_issuer.get(issuer_id),
        )
        assessments.append(assessment)
    return assessments, issuer_map, positions_by_issuer


def _decision_eligibility_permissions(as_of_text, assessments, issued, per_issuer, positions_by_issuer, redflags, review_decisions_path):
    # 2b. Eligibility/calibration and permissions.
    decisions_store = load_decisions(review_decisions_path)
    permissions_by_issuer = {}
    for assessment in assessments:
        issuer_id = str(assessment.get("issuer_id"))
        restricted = any(position.get("nontradable") for position in positions_by_issuer.get(issuer_id, []))
        overrides = decisions_for_issuer(decisions_store, issuer_id, as_of=as_of_text)
        permissions_by_issuer[issuer_id] = action_permissions(assessment, restricted=restricted, review_overrides=overrides)
    calibration = calibrate_findings(issued, per_issuer, total_nav=redflags.get("total_nav"), eligible_nav=redflags.get("research_eligible_nav"))
    return calibration, decisions_store, permissions_by_issuer


def _decision_portfolio_construction(
    as_of_text, assessments, baseline_return, computed, constraints, covariance, covariance_override, factor_analysis, issuer_map, market_data, mode, permissions_by_issuer,
    strategic_allocation, stress_correlation, user_target,
):
    # 3. Portfolio construction and optimization.
    base = build_investable_base(computed, assessments, baseline_return=baseline_return, issuer_map=issuer_map)
    # Strategic-allocation mode: keep it explicit; the equity sleeve bounds the security solve.
    sleeve = equity_sleeve_constraints(base, strategic=strategic_allocation, mode=mode, user_target=user_target)
    base["strategic_sleeve"] = sleeve
    if sleeve.get("hard_mandate") and sleeve.get("equity_upper") is not None:
        # Reduce the deployable equity budget to the strategic upper band if it is below the current.
        equity_cap = float(sleeve.get("equity_upper") or 1.0)
        base["strategic_equity_cap"] = min(equity_cap, float(base.get("current_investable_share_of_nav") or 0.0))
    cov = covariance_override or (covariance if covariance is not None else _covariance_block(computed, market_data or {}, base, as_of_text))
    if cov.get("status") == "unavailable":
        cov = {**cov, "status": "unavailable"}
    if stress_correlation is not None and cov.get("covariance"):
        cov = stress_covariance(cov, floor_correlation=float(stress_correlation))
    # Translate security permissions into admissible weight bounds applied INSIDE the solve so the
    # optimizer never proposes a target it cannot implement (blocked purchase, locked, restricted).
    weight_bounds = _permission_weight_bounds(base, permissions_by_issuer)
    factor_exposure = _factor_exposure_for_base(base, factor_analysis)
    per_broker_cash = _per_broker_cash_weights(computed, _num(base.get("nav")) or 0.0)
    restricted_assets = {asset_id for asset_id, holding in (base.get("holdings") or {}).items() if isinstance(holding, dict) and (holding.get("restricted") or holding.get("investable") is False)}
    tradable_map = {asset_id: bool(holding.get("investable", True) and not holding.get("restricted")) for asset_id, holding in (base.get("holdings") or {}).items() if isinstance(holding, dict)}
    optimizer_result = optimize_portfolio(
        base,
        assessments,
        covariance=None if cov.get("status") == "unavailable" else cov,
        constraints=constraints,
        baseline_return=baseline_return,
        weight_bounds=weight_bounds,
        factor_exposure=factor_exposure,
        strategic_sleeve=sleeve,
        per_broker_cash=per_broker_cash,
        restricted_assets=restricted_assets,
        tradable=tradable_map,
    )
    target_weights = optimizer_result["methods"].get((optimizer_result.get("recommended_method") or {}).get("method") or "current")["weights"] if optimizer_result.get("methods") else {}
    nav = _num(base.get("nav")) or 0.0
    # Target weights from the optimiser are fractions of NAV already; the optimiser budget is the
    # investable share, so the target never exceeds NAV and never levered up. Missing cash and
    # restricted/external assets stay as residual weights.
    nav_targets = dict(target_weights) if target_weights else dict(base.get("current_weights") or {})
    # The full NAV target includes cash/excluded weights so the trade engine and optimiser share
    # one frame of reference.
    full_targets = {asset_id: float(nav_targets.get(asset_id, 0.0)) for asset_id in (base.get("holdings") or {})}
    current_nav_weights = {asset_id: (holding.get("value_base") or 0.0) / nav for asset_id, holding in (base.get("holdings") or {}).items() if nav} if nav else {}
    # Reuse network-derived covariance and factor analysis for concentration.
    concentration = analyse_concentration(
        base,
        current_nav_weights,
        factor_analysis=factor_analysis,
        covariance_model={"asset_order": cov.get("asset_order") or [], "matrix": cov.get("covariance") or []} if cov.get("covariance") else None,
        expected_returns={a: (r.get("expected_return") or 0.0) for a, r in _expected_map(assessments, base).items()},
    )
    return base, concentration, cov, full_targets, nav, optimizer_result, sleeve, target_weights


def _decision_implementable_trades(
    assessments, base, computed, contributions, contributions_only, cost_profile_overrides, cov, high_confidence_only, nav, no_sales, optimizer_result, permissions_by_issuer,
    withdrawals,
):
    # 4. Multi-broker implementable trades. Purchases are only permitted for issuers whose
    # purchase action is permitted (or permitted under conditions); a blocked/manual-review/insufficient
    # -evidence issuer never receives new capital, even if the optimiser would add weight.
    allowed_issuers = set()
    for issuer_id, perms in permissions_by_issuer.items():
        perm = ((perms.get("actions") or {}).get("increase_existing_position") or {}).get("permission")
        if perm in {"permitted", "permitted_with_conditions"}:
            allowed_issuers.add(str(issuer_id))
    # Map each optimisable asset to its issuer so listing-level assets (unassessed issuers) get the
    # market-baseline path only, while assessed issuers are gated by their purchase permission.
    increase_allowed = set()
    for asset_id, holding in (base.get("holdings") or {}).items():
        issuer_id = holding.get("issuer_id")
        if issuer_id and str(issuer_id) in allowed_issuers:
            increase_allowed.add(asset_id)
    expected_map = _expected_map(assessments, base)
    high_confidence_assets = set()
    for asset_id, holding in (base.get("holdings") or {}).items():
        issuer_id = holding.get("issuer_id")
        if issuer_id and (expected_map.get(f"issuer:{issuer_id}") or {}).get("company_specific"):
            high_confidence_assets.add(asset_id)
    actionable = bool(optimizer_result.get("actionable", True))
    no_sales = no_sales or contributions_only
    expected_map_full = _expected_map(assessments, base)
    covariance_model = {"asset_order": cov.get("asset_order") or [], "covariance": cov.get("covariance") or []}
    current_inv = {aid: base.get("current_investable_weights", {}).get(aid, 0.0) for aid in (base.get("holdings") or {})}

    def _trades_for(targets_weights):
        if not actionable:
            return {
                "status": "no_action",
                "reason": (optimizer_result.get("recommended_method") or {}).get("reason"),
                "trades": [],
                "sells": [],
                "funded_buys": [],
                "unfunded_buys": [],
                "rejected": [],
                "restricted_or_unsellable": [],
                "warnings": ["no feasible actionable plan; no trades proposed"],
                "cash": {},
                "pending_orders": [],
            }
        return compute_trades(
            base,
            targets_weights if nav else {},
            computed,
            contributions=contributions,
            withdrawals=withdrawals,
            cost_profiles=_merge_cost_overrides(_legacy_costs(computed), cost_profile_overrides),
            no_sales=no_sales,
            high_confidence_only=high_confidence_only,
            high_confidence_set=high_confidence_assets & increase_allowed,
            allowed_increase_assets=increase_allowed,
        )
    return _trades_for, covariance_model, current_inv, expected_map_full, no_sales


def _decision_counterfactual_selection(
    _trades_for, as_of_text, base, computed, constraints, contributions, covariance_model, current_inv, expected_map_full, full_targets, jurisdiction, nav, optimizer_result, portfolio,
    strategic_allocation,
):
    # Every alternative builds and costs its OWN implementable transaction plan, then is valued from the
    # reconstructed post-trade portfolio NET of transaction + tax costs.
    base_for_compare = dict(base, expected_returns=expected_map_full, contributions=contributions)
    strategic_targets = None
    if isinstance(strategic_allocation, dict):
        strategic_targets = strategic_allocation.get("target_weights") or strategic_allocation.get("strategic_target_weights")
    if isinstance(strategic_targets, dict) and strategic_targets:
        base_for_compare["strategic_target_weights"] = strategic_targets

    def _build_plan(targets):
        plan = _trades_for(targets)
        return _apply_tax_estimate(plan, base, computed, portfolio, as_of=as_of_text, jurisdiction=jurisdiction)

    counterfactual = compare_alternatives(
        base_for_compare,
        current_weights=current_inv,
        target_weights=full_targets,
        cash_weight=(base.get("cash_weight") or 0.0),
        expected_returns=expected_map_full,
        build_plan=_build_plan,
        constraints=constraints,
        covariance=covariance_model,
        nav=nav,
    )
    feasibility_status = optimizer_result.get("feasibility_status")
    mandate_infeasible = optimizer_result.get("mandate_feasible") is False or str(feasibility_status or "").casefold() == "infeasible_mandate"
    if mandate_infeasible:
        prior_rec = dict(counterfactual.get("recommendation") or {})
        counterfactual["recommendation"] = {
            "selection": "do_nothing",
            "status": "infeasible",
            "reason_code": "infeasible_mandate",
            "reason": "mandate is infeasible: "
            + "; ".join(
                str(item)
                for item in (optimizer_result.get("mandate_infeasible_reasons") or optimizer_result.get("unsatisfied_mandatory_constraints") or ["no portfolio satisfies the hard constraints"])
            )[:800],
            "candidates": prior_rec.get("candidates") or {},
            "rejections": prior_rec.get("rejections") or {},
        }
    return _build_plan, counterfactual


def _decision_final_decisions(
    _build_plan, _trades_for, ai_client, as_of_text, assessments, base, budget_eur, computed, counterfactual, current_inv, full_targets, jurisdiction, no_sales, offline,
    permissions_by_issuer, portfolio,
):
    selection = (counterfactual.get("recommendation") or {}).get("selection")
    # The final proposed transactions must correspond to the SELECTED alternative.
    selected_scenario = (counterfactual.get("alternatives") or {}).get(selection or "") or {}
    effective_targets, effective_trades = _effective_plan(
        selection=selection,
        base=base,
        full_targets=full_targets,
        current_weights=current_inv,
        cash_weight=(base.get("cash_weight") or 0.0),
        trades_full=_build_plan(full_targets),
        build_trades=_trades_for,
        no_sales=no_sales,
        selected_target_weights=selected_scenario.get("target_weights"),
    )
    trades = effective_trades
    tax_block = _apply_tax_estimate(trades, base, computed, portfolio, as_of=as_of_text, jurisdiction=jurisdiction)
    preliminary = build_decisions(base, assessments, permissions_by_issuer, trades, target_weights=effective_targets, portfolio_id=computed.get("portfolio_id"), as_of=as_of_text)
    ai_result = adversarial_review(assessments, preliminary.get("decisions") or [], ai_client=ai_client, budget_eur=budget_eur if not offline else 0.0)
    decisions = build_decisions(
        base,
        assessments,
        permissions_by_issuer,
        trades,
        target_weights=effective_targets,
        portfolio_id=computed.get("portfolio_id"),
        as_of=as_of_text,
        adversarial_review=ai_result.get("reviews") or None,
    )
    return ai_result, decisions, effective_targets, tax_block, trades


def _decision_coverage_research(
    acquisition_diagnostics, as_of_text, assessments, base, computed, counterfactual, decisions, nav, optimizer_result, permissions_by_issuer, redflags, research_plan_result,
):
    rp = research_plan(assessments, portfolio_nav=nav, permissions_by_issuer=permissions_by_issuer)
    relevant_by_class: dict[str, float] = {}
    for holding in (base.get("holdings") or {}).values():
        if not isinstance(holding, dict):
            continue
        asset_class = str(holding.get("asset_class") or "unknown").strip() or "unknown"
        relevant_by_class[asset_class] = relevant_by_class.get(asset_class, 0.0) + float(holding.get("value_base") or 0.0)
    if base.get("cash_weight") and nav:
        relevant_by_class["cash"] = relevant_by_class.get("cash", 0.0) + float(base.get("cash_weight") or 0.0) * nav
    denominators_input = {}
    if relevant_by_class:
        denominators_input["relevant_asset_class_nav"] = relevant_by_class
    cash_totals = computed.get("totals") or {}
    if cash_totals.get("total_cash") is not None and cash_totals.get("available_cash") is not None:
        # Reserved/locked/unsettled/unclassified cash is not deployable and belongs in restricted
        # and unresolved capital so accessible + restricted reconciles to total NAV (WP2 7.5).
        denominators_input["non_deployable_cash"] = max(0.0, float(cash_totals.get("total_cash") or 0.0) - float(cash_totals.get("available_cash") or 0.0))
    coverage = coverage_report(
        assessments,
        base=base,
        permissions_by_issuer=permissions_by_issuer,
        decisions=decisions,
        eligible_nav=redflags.get("research_eligible_nav"),
        redflags=redflags,
        positions=computed.get("positions"),
        denominators=denominators_input or None,
        as_of=as_of_text,
    )
    er_distribution = expected_return_distribution(assessments, optimizer_result)
    research = _research_block(assessments, rp, coverage=coverage, acquisition_diagnostics=acquisition_diagnostics, er_distribution=er_distribution, counterfactual=counterfactual)
    if research_plan_result is not None:
        research["research_plan"] = research_plan_result
    return coverage, research


def build_decision_report(
    portfolio: dict,
    computed: dict,
    *,
    analyses_dir: str | Path | None = DEFAULT_ANALYSES_DIR,
    cache: str | Path | None = DEFAULT_CACHE_DIR,
    market_data: dict | None = None,
    factor_analysis: dict | None = None,
    as_of: str | None = None,
    offline: bool = True,
    ai_client=None,
    budget_eur: float = 0.0,
    constraints: dict | None = None,
    contributions: float = 0.0,
    withdrawals: float = 0.0,
    contributions_only: bool = False,
    no_sales: bool = False,
    high_confidence_only: bool = False,
    what_if: bool = False,
    brokers: list[str] | None = None,
    jurisdiction: str = "LU",
    inflation: float | None = 0.02,
    baseline_return: float = DEFAULT_BASELINE_RETURN,
    review_decisions_path: str | Path | None = None,
    skip_redflags: bool = False,
    redflag_report: dict | None = None,
    covariance: dict | None = None,
    strategic_allocation: dict | None = None,
    mode: str | None = None,
    cost_profile_overrides: dict | None = None,
    convergence_primary_case: str = "partial",
    covariance_override: dict | None = None,
    stress_correlation: float | None = None,
    user_target=None,
    refresh_tickers: list[str] | None = None,
    force_refresh: bool = False,
    max_workers: int = 4,
    research_plan_result: dict | None = None,
    research_execution: dict | None = None,
) -> dict:
    """Build the private 7.3 portfolio decision report."""
    as_of_text = as_of or computed.get("as_of") or datetime.now(UTC).date().isoformat()
    base_currency = computed.get("base_currency") or portfolio.get("base_currency") or "EUR"
    constraints = dict(constraints or {})
    if high_confidence_only:
        constraints.setdefault("max_single_position", 0.15)
    issued, per_issuer, redflags = _decision_redflag_assessment(ai_client, analyses_dir, as_of_text, budget_eur, cache, computed, offline, redflag_report, research_execution, skip_redflags)
    acquisition_diagnostics, outcomes_by_issuer, resolved_positions = _decision_acquire_analyses(
        ai_client, analyses_dir, as_of_text, budget_eur, cache, computed, force_refresh, max_workers, offline, refresh_tickers, research_execution, research_plan_result,
    )
    assessments, issuer_map, positions_by_issuer = _decision_build_assessments(
        analyses_dir, as_of_text, base_currency, baseline_return, cache, computed, convergence_primary_case, inflation, issued, market_data, outcomes_by_issuer, per_issuer, redflags,
        research_execution, resolved_positions,
    )
    calibration, decisions_store, permissions_by_issuer = _decision_eligibility_permissions(as_of_text, assessments, issued, per_issuer, positions_by_issuer, redflags, review_decisions_path)
    base, concentration, cov, full_targets, nav, optimizer_result, sleeve, target_weights = _decision_portfolio_construction(
        as_of_text, assessments, baseline_return, computed, constraints, covariance, covariance_override, factor_analysis, issuer_map, market_data, mode, permissions_by_issuer,
        strategic_allocation, stress_correlation, user_target,
    )
    _trades_for, covariance_model, current_inv, expected_map_full, no_sales = _decision_implementable_trades(
        assessments, base, computed, contributions, contributions_only, cost_profile_overrides, cov, high_confidence_only, nav, no_sales, optimizer_result, permissions_by_issuer,
        withdrawals,
    )
    _build_plan, counterfactual = _decision_counterfactual_selection(
        _trades_for, as_of_text, base, computed, constraints, contributions, covariance_model, current_inv, expected_map_full, full_targets, jurisdiction, nav, optimizer_result,
        portfolio, strategic_allocation,
    )
    ai_result, decisions, effective_targets, tax_block, trades = _decision_final_decisions(
        _build_plan, _trades_for, ai_client, as_of_text, assessments, base, budget_eur, computed, counterfactual, current_inv, full_targets, jurisdiction, no_sales, offline,
        permissions_by_issuer, portfolio,
    )
    coverage, research = _decision_coverage_research(
        acquisition_diagnostics, as_of_text, assessments, base, computed, counterfactual, decisions, nav, optimizer_result, permissions_by_issuer, redflags, research_plan_result,
    )
    return {
        "command": "decision-report",
        "view": "decision-report",
        "portfolio_id": computed.get("portfolio_id") or portfolio.get("portfolio_id"),
        "as_of": as_of_text,
        "base_currency": base_currency,
        "report_metadata": {"what_if": bool(what_if), "contributions": contributions, "withdrawals": withdrawals, "brokers": brokers or ["ibkr", "etoro"], "jurisdiction": jurisdiction},
        "summary": _summary_block(computations=computed, redflags=redflags, decisions=decisions, counterfactual=counterfactual, optimizer_result=optimizer_result, coverage=coverage),
        "disclosures": _disclosures(portfolio, computed, as_of=as_of_text),
        "security_assessments": assessments,
        "eligibility": {
            "permissions": permissions_by_issuer,
            "calibration": calibration,
            "review_decisions_applied": [decision for decision in decisions_store if decision.get("issuer_id")],
        },
        "research": research,
        "portfolio_construction": {
            "base_summary": {
                "nav": nav,
                "cash_weight": base.get("cash_weight"),
                "investable_value": base.get("investable_value"),
                "investable_holdings": len(base.get("investable_asset_ids") or []),
                "current_weights": {asset_id: (holding.get("value_base") or 0.0) / nav for asset_id, holding in (base.get("holdings") or {}).items() if nav},
                "metadata": base.get("metadata"),
                "excluded_holdings": base.get("excluded_holdings"),
            },
            "covariance": {
                **{k: cov.get(k) for k in ("status", "n_observations", "shrinkage", "asset_order", "missing_assets", "substituted_assets", "psd", "basis")},
                "annualized": cov.get("annualized", True) if cov.get("covariance") else None,
                "periods_per_year": cov.get("periods_per_year", 12) if cov.get("covariance") else None,
                "units": "annualized_return_variance" if cov.get("covariance") else None,
                "estimated_assets": cov.get("estimated_assets"),
                "proxy_correlation": cov.get("proxy_correlation"),
                "proxy_variance": cov.get("proxy_variance"),
                "fingerprint": correlation_fingerprint(cov) if cov.get("covariance") else None,
                "stressed": cov.get("stressed", False),
                "floor_correlation": cov.get("floor_correlation"),
                "original_fingerprint": cov.get("original_fingerprint"),
                "changed_pairs": cov.get("changed_pairs"),
            },
            "stress_correlation": cov.get("floor_correlation") if cov.get("stressed") else None,
            "optimizer": {
                "actionable": optimizer_result.get("actionable", False),
                "recommended_method": optimizer_result.get("recommended_method"),
                "convergence": optimizer_result.get("convergence"),
                "methods": _method_rows(base, optimizer_result),
                "current_weights": optimizer_result.get("current_weights") if "current_weights" in optimizer_result else None,
                "expected_returns": optimizer_result.get("expected_returns_used"),
                "expected_return_rows": expected_map_full,
                "optimality_diagnostics": optimizer_result.get("optimality_diagnostics"),
                "covariance_notes": optimizer_result.get("covariance_notes"),
                "feasibility_status": optimizer_result.get("feasibility_status"),
                "mathematical_feasibility": optimizer_result.get("mathematical_feasibility"),
                "economic_eligibility": optimizer_result.get("economic_eligibility"),
                "implementation_feasibility": optimizer_result.get("implementation_feasibility"),
                "recommendation_eligibility": optimizer_result.get("recommendation_eligibility"),
                "mandate_feasible": optimizer_result.get("mandate_feasible"),
                "mandate_infeasible_reasons": optimizer_result.get("mandate_infeasible_reasons"),
                "mandatory_constraints_satisfied": optimizer_result.get("mandatory_constraints_satisfied"),
                "unsatisfied_mandatory_constraints": optimizer_result.get("unsatisfied_mandatory_constraints"),
                "authoritative_recommendation_eligible": optimizer_result.get("authoritative_recommendation_eligible"),
                "constraint_enforcement": optimizer_result.get("constraint_enforcement"),
                "pre_solve_conflicts": optimizer_result.get("pre_solve_conflicts"),
                "strategic_mode": sleeve.get("mode"),
                "strategic_integration_semantic": sleeve.get("integration_semantic"),
            },
            "concentration": concentration,
            "strategic": {**sleeve, "implementation_gaps": implementation_gaps(base, sleeve)},
            "asset_class_targets": asset_class_targets(base, target_weights, cash_weight=(base.get("cash_weight") or 0.0)) if target_weights else None,
        },
        "rebalance": {
            "status": trades.get("status"),
            "targets": _target_rows(base, effective_targets, computed),
            "trades": trades,
            "unfunded_buys": trades.get("unfunded_buys") or [],
            "warnings": trades.get("warnings") or [],
            "tax": tax_block,
            "cash": trades.get("cash") or {},
        },
        "decisions": decisions,
        "counterfactuals": counterfactual,
        "ai_review": ai_result,
        "privacy": "Private report: absolute balances/tax lots are aggregated; the AI review receives public company facts only.",
    }


def _method_rows(base: dict, optimizer_result: dict) -> dict:
    rows = {}
    for method, result in (optimizer_result.get("methods") or {}).items():
        rows[method] = {
            "expected_return": result.get("expected_return"),
            "volatility": result.get("volatility"),
            "cash_weight": result.get("cash_weight"),
            # Milestone 7.5 WP3: expose per-security weights and risk decomposition so the report
            # can reconcile target weights, covariance coverage and risk contributions per holding.
            "weights": result.get("weights") or {},
            "nav_weights": result.get("nav_weights") or {},
            "risk_contributions": result.get("risk_contributions") or {},
            "marginal_risk_contributions": result.get("marginal_risk_contributions") or {},
            "turnover_vs_current": result.get("turnover_vs_current"),
            "constraints": result.get("constraints"),
            "feasible": bool((result.get("constraints") or {}).get("feasible", result.get("feasible", False))),
            "feasibility_status": result.get("feasibility_status") or ("feasible" if (result.get("constraints") or {}).get("feasible", result.get("feasible")) else "infeasible"),
            "solution_status": result.get("solution_status"),
            "mandate_feasible": result.get("mandate_feasible"),
            "authoritative_recommendation_eligible": result.get("authoritative_recommendation_eligible"),
        }
    return rows


def _classify_acquisition_exception(exc: Exception) -> dict:
    """Classify an acquisition exception for diagnostics (retryability and likely cause)."""
    text = str(exc).lower()
    if isinstance(exc, (TimeoutError, ConnectionError)) or "timeout" in text or "connection" in text or "temporarily" in text:
        return {"classification": "transient_network", "retryable": True}
    if isinstance(exc, (FileNotFoundError, PermissionError)) or "no such file" in text or "permission denied" in text:
        return {"classification": "io", "retryable": True}
    if "rate limit" in text or "429" in text or "quota" in text:
        return {"classification": "provider_rate_limit", "retryable": True}
    if isinstance(exc, (ValueError, KeyError, TypeError)) or "parse" in text or "schema" in text:
        return {"classification": "data_or_schema", "retryable": False}
    return {"classification": "unexpected", "retryable": False}


def _issuer_map_from_resolved(computed: dict, resolved_positions: list[dict]) -> dict[str, str]:
    """Map raw position identifiers to the canonical issuer_id resolved by resolve_positions.

    ``resolve_positions`` performs issuer identity resolution (ISIN/name/symbol aliases) while raw
    ``computed`` positions usually lack ``issuer_id``. This reconstructs the listing/isin/symbol ->
    issuer_id mapping so the investable base groups holdings by the SAME issuer used for research.
    """
    by_isin = {}
    by_symbol = {}
    by_name = {}
    for row in resolved_positions or []:
        iid = str(row.get("issuer_id") or "")
        if not iid:
            continue
        if row.get("isin"):
            by_isin[str(row.get("isin")).upper()] = iid
        if row.get("symbol"):
            by_symbol[str(row.get("symbol")).upper()] = iid
        if row.get("ticker"):
            by_symbol.setdefault(str(row.get("ticker")).upper(), iid)
        for name_key in (row.get("name"), row.get("issuer_name")):
            if name_key:
                by_name[str(name_key).casefold()] = iid
    mapping: dict[str, str] = {}
    for position in computed.get("positions") or []:
        iid = str(position.get("issuer_id") or "")
        if not iid:
            iid = by_isin.get(str(position.get("isin") or "").upper()) or by_symbol.get(str(position.get("symbol") or "").upper()) or by_name.get(str(position.get("name") or "").casefold()) or ""
        if not iid:
            continue
        for key in (position.get("listing_id"), position.get("isin"), (str(position.get("symbol") or "").upper())):
            if key:
                mapping[str(key)] = iid
    return mapping


def _permission_weight_bounds(base: dict, permissions_by_issuer: dict[str, dict]) -> dict[str, dict]:
    """Map action permissions to {lower, upper, locked} bounds on optimizable weight (fraction of NAV).

    - restricted/inaccessible -> locked at current weight.
    - purchase blocked (incl. requires_manual_review) -> upper = current weight (cannot add).
    - sale blocked -> lower = current weight (cannot reduce); with a full lock, locked.
    - permitted -> bounds handled by the global single-position cap (no override).
    Assets without an assessment inherit the market-baseline path and are not purchase-eligible
    (upper = current weight) so unresearched names never receive capital.
    """
    bounds: dict[str, dict] = {}
    current = base.get("current_investable_weights") or {}
    for asset_id, holding in (base.get("holdings") or {}).items():
        if not holding.get("investable"):
            continue
        issuer_id = str(holding.get("issuer_id") or "")
        cur = float(current.get(asset_id, 0.0))
        perms = permissions_by_issuer.get(issuer_id) or {}
        actions = perms.get("actions") or {}
        if perms.get("restricted"):
            bounds[asset_id] = {"lower": cur, "upper": cur, "locked": True, "reason": "restricted"}
            continue
        if not issuer_id or not actions:
            # Unresearched/unassessed listing: keep at current weight, never add capital.
            bounds[asset_id] = {"upper": cur, "reason": "no_purchase_permission"}
            continue
        increase_perm = (actions.get("increase_existing_position") or {}).get("permission")
        reduce_perm = (actions.get("reduce_for_risk_management") or {}).get("permission")
        if increase_perm not in {"permitted", "permitted_with_conditions"}:
            bounds[asset_id] = {"upper": cur, "reason": f"purchase_{increase_perm or 'blocked'}"}
        if reduce_perm == "blocked":
            bounds.setdefault(asset_id, {})["lower"] = cur
            bounds[asset_id]["reason"] = "sale_blocked"
    return bounds


def _expected_map(assessments: list[dict], base: dict | None = None, *, baseline_return: float = 0.05) -> dict:
    """Asset-keyed expected returns covering *every* optimizable/covariance asset.

    Each optimisable asset_id (``issuer:<id>`` or ``listing:<id>``) maps to a row carrying the
    company-specific expected return when an assessment exists, otherwise the labelled market
    baseline with its provenance and wide uncertainty.  A security never maps to a silent 0%:
    a missing company return becomes an explicit ``market_baseline`` row, and the provenance is
    preserved so downstream (counterfactuals, decisions) can distinguish it from researched names.
    """
    out = {}
    by_issuer = {str(a.get("issuer_id")): a for a in assessments if a.get("issuer_id")}
    for issuer_id, assessment in by_issuer.items():
        bounded = assessment.get("expected_return_bounded") or {}
        rate = bounded.get("expected_return")
        # WP3/WP1 defence in depth: a valuation-derived company-specific return is served only
        # when affirmative publication evidence exists and allocation eligibility permits it.
        eligibility = assessment.get("eligibility") or {}
        evidence = eligibility.get("publication_evidence") or assessment.get("publication_evidence") or {}
        publishable = evidence.get("publishable") is True if isinstance(evidence, dict) and "publishable" in evidence else eligibility.get("point_estimate_publishable") is True
        allocation_eligible = eligibility.get("eligible_for_valuation_driven_allocation") is True
        supported = bool(bounded.get("available") and rate is not None and bounded.get("basis") != "market_baseline_fallback" and bounded.get("company_specific", False) and publishable)
        served = bool(supported and allocation_eligible)
        served_row = {
            "expected_return": rate if served else baseline_return,
            "observed_expected_return": rate if supported else None,
            "downside": bounded.get("downside") if served else baseline_return - 0.15,
            "upside": bounded.get("upside") if served else baseline_return + 0.15,
            "available": True,
            "company_specific": served,
            "company_specific_observation": supported,
            "allocation_eligible": allocation_eligible,
            "basis": "company_valuation" if served else "market_baseline_fallback",
            "return_basis": bounded.get("return_basis") if served else "generic_market_baseline",
            "total_return_conditional": bounded.get("total_return_conditional") if served else False,
            "distribution_available": bounded.get("distribution_available") if served else False,
            "confidence": (bounded.get("confidence") or "low") if served else "low",
        }
        if served:
            served_row["canonical_return_basis"] = bounded.get("canonical_return_basis") or canonical_return_basis(served_row)
        else:
            served_row["canonical_return_basis"] = "generic_market_baseline"
        out[f"issuer:{issuer_id}"] = served_row
    if base:
        for asset_id in base.get("holdings") or {}:
            if asset_id in out:
                continue
            # No company assessment: explicit baseline, wide uncertainty, labelled provenance.
            out[asset_id] = {
                "expected_return": baseline_return,
                "observed_expected_return": None,
                "downside": baseline_return - 0.15,
                "upside": baseline_return + 0.15,
                "available": True,
                "company_specific": False,
                "company_specific_observation": False,
                "allocation_eligible": False,
                "basis": "market_baseline_fallback",
                "return_basis": "generic_market_baseline",
                "canonical_return_basis": "generic_market_baseline",
                "total_return_conditional": False,
                "distribution_available": False,
                "confidence": "low",
            }
    return out


def _target_rows(base: dict, nav_targets: dict, computed: dict) -> list[dict]:
    # ``nav_targets`` are weights of NAV; current holdings are values in base currency.
    _ = computed
    nav = _num(base.get("nav")) or 0.0
    rows = []
    for asset_id, target in sorted(nav_targets.items(), key=lambda item: -(item[1] or 0.0)):
        holding = (base.get("holdings") or {}).get(asset_id) or {}
        current_value = holding.get("value_base") or 0.0
        rows.append(
            {
                "asset_id": asset_id,
                "symbol": holding.get("symbol"),
                "name": holding.get("name"),
                "current_weight": (current_value / nav) if nav else None,
                "target_weight": target if nav else None,
                "delta_value_base": (target * nav) - current_value if nav else None,
            }
        )
    return rows


def _load_issuer_analysis(redflags: dict, issuer_id: str, *, cache_root: Path, analyses_root: Path, outcomes_by_ticker: dict | None = None, as_of_text: str | None = None) -> dict | None:
    """Return an acquired analysis for the issuer, falling back to the exported analysis file.

    Only used when no research orchestration execution was supplied; still refuses future-dated
    (non-point-in-time) documents.
    """
    ticker = None
    for issuer in redflags.get("issuers") or []:
        if str(issuer.get("issuer_id")) == issuer_id:
            ticker = issuer.get("ticker") or issuer.get("symbol") or issuer_id
            break
    if not ticker:
        return None
    if outcomes_by_ticker:
        for key in (str(ticker).upper(), str(ticker).casefold()):
            if key in outcomes_by_ticker:
                return outcomes_by_ticker[key]
    path_options = [
        analyses_root / f"{str(ticker).casefold()}.json",
        analyses_root / f"{ticker}.json",
        cache_root / str(ticker).casefold() / "analysis.json",
    ]
    for path in path_options:
        if path.is_file():
            analysis = _load_analysis_file(path)
            if analysis is None:
                continue
            if as_of_text:
                doc_as_of = analysis.get("as_of") or analysis.get("analysis_as_of")
                if not doc_as_of and isinstance(analysis.get("point_in_time"), dict):
                    doc_as_of = analysis["point_in_time"].get("requested_as_of") or analysis["point_in_time"].get("as_of")
                if doc_as_of and str(doc_as_of)[:10] > str(as_of_text)[:10]:
                    continue
            return analysis
    return None


def _factor_exposure_for_base(base: dict, factor_analysis: dict | None) -> dict[str, dict[str, float]] | None:
    """Map listing-level factor exposures onto optimiser asset ids (qualified by available data)."""
    raw = factor_exposure_by_asset(factor_analysis or {})
    if not raw:
        return None
    mapped: dict[str, dict[str, float]] = {}
    for asset_id, holding in (base.get("holdings") or {}).items():
        totals: dict[str, float] = {}
        for listing in holding.get("listings") or []:
            listing_id = str(listing.get("listing_id") or "")
            for factor, value in (raw.get(listing_id) or {}).items():
                totals[factor] = totals.get(factor, 0.0) + float(value or 0.0)
        if totals:
            mapped[str(asset_id)] = totals
    return mapped or None


def _per_broker_cash_weights(computed: dict, nav: float) -> dict[str, float] | None:
    """Account-level cash reserves expressed as NAV weights for constraint enforcement."""
    if nav <= 0:
        return None
    try:
        from .multiaccount import available_cash_by_account  # pylint: disable=import-outside-toplevel

        buckets = available_cash_by_account(computed)
    except Exception:  # pylint: disable=broad-except
        return None
    weights = {}
    for account_id, bucket in (buckets or {}).items():
        available = float((bucket or {}).get("available_base") or 0.0)
        weights[str(account_id)] = available / nav
    return weights or None


def _research_block(
    assessments: list[dict],
    rp: dict,
    *,
    coverage: dict | None = None,
    acquisition_diagnostics: dict | None = None,
    er_distribution: dict | None = None,
    counterfactual: dict | None = None,
) -> dict:
    coverage = coverage or {}
    capabilities = coverage.get("capabilities") or {}
    counterfactual = counterfactual or {}
    provenance = counterfactual.get("expected_return_provenance") or counterfactual.get("return_basis_provenance")
    if provenance is None:
        provenance = ((counterfactual.get("alternatives") or {}).get("do_nothing") or {}).get("return_basis_provenance")
    out = {
        "issuers": coverage.get("issuers_assessed") or len(assessments),
        "capabilities_by_issuer_and_nav": capabilities,
        "company_specific_expected_return": coverage.get("company_specific_expected_return"),
        "baseline_or_missing_expected_return": coverage.get("baseline_or_missing_expected_return"),
        "expected_return_distribution": er_distribution,
        "expected_return_provenance": provenance,
        "return_basis_provenance": provenance,
        "acquisition_diagnostics": acquisition_diagnostics,
        "priority": (rp.get("research_priority") or [])[:15],
        "unresolved_holdings": rp.get("unresolved_holdings"),
        "blocked_decision_count": rp.get("blocked_decision_count"),
        "coverage_denominators": coverage.get("denominators"),
        "denominator_navs": coverage.get("denominator_navs"),
        "coverage_funnel": coverage.get("coverage_funnel"),
        "per_issuer_coverage": coverage.get("per_issuer_funnel"),
        "per_instrument_coverage": coverage.get("per_instrument_funnel"),
        "missing_coverage_root_causes": coverage.get("root_causes") or coverage.get("missing_coverage_root_causes"),
        "secondary_coverage_root_causes": coverage.get("secondary_root_causes"),
        "capability_readiness": coverage.get("capability_readiness"),
        "unresolved_coverage_holdings": coverage.get("unresolved_holdings"),
        "note": "Each capability is reported by issuer count and NAV independently; a generic market baseline is not counted as company-specific research. Missing coverage is not treated as healthy.",
    }
    return out


def _effective_plan(
    *, selection: str | None, base: dict, full_targets: dict, current_weights: dict, cash_weight: float, trades_full: dict, build_trades, no_sales: bool, selected_target_weights: dict | None = None
) -> tuple[dict, dict]:
    """Return the effective target weights and trades for the counterfactual-selected alternative.

    Guarantees the reported transactions match the final recommendation: do_nothing/wait ->
    no trades; deferred_pending_research -> no trades (retained pending research);
    lower_turnover -> 50% blend of current and full target; contributions_only -> current
    weights with the trade engine deploying only contributions/available cash;
    risk_reduction_only/strategic_adjustment -> the selected alternative's own target when
    supplied; high_confidence/cash_only/apply -> the plan consistent with that alternative.
    An infeasible full plan falls back to do_nothing.
    """
    if selection in {None, "do_nothing", "wait", "deferred_pending_research"}:
        no_action = {
            "status": "no_action",
            "reason": f"counterfactual recommendation: {selection or 'do_nothing'}",
            "trades": [],
            "sells": [],
            "funded_buys": [],
            "unfunded_buys": [],
            "rejected": [],
            "restricted_or_unsellable": [],
            "warnings": [],
            "cash": trades_full.get("cash") or {},
            "pending_orders": trades_full.get("pending_orders") or [],
        }
        return dict(current_weights), no_action
    if selection == "lower_turnover":
        blended = {aid: 0.5 * (current_weights.get(aid, 0.0) + full_targets.get(aid, 0.0)) for aid in set(current_weights) | set(full_targets)}
        return blended, build_trades(blended)
    # Alternatives with their own stored target weights (high_confidence subset, cash/contribution
    # deployment, risk reduction, strategic adjustment) must execute exactly that target.
    if selection in {"cash_only", "contributions_only", "high_confidence", "risk_reduction_only", "strategic_adjustment"} and isinstance(selected_target_weights, dict):
        return dict(selected_target_weights), build_trades(selected_target_weights)
    if selection in {"cash_only", "contributions_only"}:
        return dict(current_weights), build_trades(current_weights)
    return dict(full_targets), trades_full


def _summary_block(*, computations: dict, redflags: dict, decisions: dict, counterfactual: dict, optimizer_result: dict, coverage: dict | None = None) -> dict:
    by_class = decisions.get("by_classification") or {}
    totals = computations.get("totals") or {}
    enforcement = optimizer_result.get("constraint_enforcement") or {}
    coverage = coverage or {}
    return {
        "nav": totals.get("total_net_assets"),
        "available_cash": totals.get("available_cash"),
        "restricted_or_locked_value": totals.get("illiquid_or_restricted_value"),
        "research_eligible_nav": redflags.get("research_eligible_nav"),
        "recommended_method": (optimizer_result.get("recommended_method") or {}).get("method"),
        "counterfactual_selection": (counterfactual.get("recommendation") or {}).get("selection"),
        "counterfactual_status": (counterfactual.get("recommendation") or {}).get("status"),
        "counterfactual_reason_code": (counterfactual.get("recommendation") or {}).get("reason_code"),
        "expected_return_provenance": counterfactual.get("expected_return_provenance") or counterfactual.get("return_basis_provenance"),
        "by_classification": by_class,
        "actionable_issuers": by_class.get("increase", 0) + by_class.get("reduce", 0) + by_class.get("exit", 0),
        "manual_review_issuers": by_class.get("investigate", 0),
        "insufficient_evidence_issuers": by_class.get("insufficient evidence", 0),
        "mandate_feasible": optimizer_result.get("mandate_feasible"),
        "feasibility_status": optimizer_result.get("feasibility_status"),
        "mandatory_constraints_satisfied": optimizer_result.get("mandatory_constraints_satisfied"),
        "authoritative_recommendation_eligible": optimizer_result.get("authoritative_recommendation_eligible"),
        "constraint_enforcement_statuses": {k: (v or {}).get("status") if isinstance(v, dict) else v for k, v in enforcement.items()} if isinstance(enforcement, dict) else None,
        "coverage_denominators": coverage.get("denominators"),
        "coverage_root_causes": coverage.get("root_causes") or coverage.get("missing_coverage_root_causes"),
    }


def _disclosures(portfolio: dict, computations: dict, *, as_of: str) -> dict:
    from .multiaccount import available_cash_by_account  # pylint: disable=import-outside-toplevel

    data_quality = computations.get("data_quality") or {}
    errors = data_quality.get("errors") or []
    fx_errors = [row for row in errors if isinstance(row, dict) and str(row.get("type") or "").lower() == "missing_fx_rate"]
    fx_currencies = sorted({str(row.get("currency")) for row in fx_errors if row.get("currency")})
    return {
        "stale_broker_sessions": _stale_sessions(portfolio, as_of),
        "stale_prices": _stale_prices(computations, as_of),
        "transaction_history": _transaction_history(portfolio),
        "tax_lot_coverage": _lot_coverage(computations),
        "restricted_assets": _portfolio_restricted(computations),
        "cash_by_account": available_cash_by_account(computations),
        "fx_conversion": {
            "status": "incomplete" if fx_errors else "ok",
            "missing_fx_error_count": len(fx_errors),
            "currencies": fx_currencies,
            "data_quality_status": data_quality.get("status"),
            "note": (
                "Some base-currency values were excluded because no point-in-time FX rate was available; NAV/weights cover included lots only. Supply --market-data or populate document FX rates."
                if fx_errors
                else "All included lots cash were converted with available FX rates."
            ),
        },
        "note": (
            "Stale sessions/prices, missing FX conversion, missing transaction history and incomplete "
            "tax-lot data are disclosed explicitly; no decision is pretended executable when an input is "
            "stale or missing."
        ),
    }


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _cell(value):
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def _table(headers: list[str], rows: list[list]) -> list[str]:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for row in rows:
        out.append("| " + " | ".join(_cell(value) for value in row) + " |")
    return out


def _nav_text(value) -> str:
    value = _num(value)
    return "n/a" if value is None else f"{value:,.2f}"


def render_decision_markdown(report: dict, *, view: str = "decision-report") -> str:
    """Executive summary followed by drill-down analysis (private)."""
    summary = report.get("summary") or {}
    decisions = report.get("decisions") or {}
    lines = [
        f"# Portfolio decision report — {report.get('portfolio_id') or 'default'}",
        "",
        f"- As of: **{report.get('as_of')}**",
        f"- Base currency: **{report.get('base_currency')}**",
        f"- NAV: **{_nav_text(summary.get('nav'))}**; available cash: **{_nav_text(summary.get('available_cash'))}**; restricted/locked: **{_nav_text(summary.get('restricted_or_locked_value'))}**",
        f"- Recommended optimisation method: **{summary.get('recommended_method') or 'none'}**; counterfactual selection: **{summary.get('counterfactual_selection')}**",
        (
            f"- Actionable issuers: **{summary.get('actionable_issuers', 0)}**; "
            f"manual review: **{summary.get('manual_review_issuers', 0)}**; "
            f"insufficient evidence: **{summary.get('insufficient_evidence_issuers', 0)}**"
        ),
        "",
        "## Executive summary",
        "",
    ]
    by_class = summary.get("by_classification") or {}
    lines.extend(_table(["Classification", "Count"], [[k, v] for k, v in by_class.items()]))
    lines.extend(["", "## Prioritised actions", ""])
    actionable = [d for d in decisions.get("decisions") or [] if d.get("classification") in {"increase", "reduce", "exit"}]
    lines.extend(
        _table(
            ["Issuer", "Action", "Current w.", "Target w.", "Capital change", "Cost", "Rationale"],
            [
                [
                    d.get("ticker"),
                    d.get("classification"),
                    _cell(d.get("current_weight")),
                    _cell(d.get("proposed_weight")),
                    _cell(d.get("capital_change_base")),
                    _cell(d.get("estimated_costs_base")),
                    (d.get("reason") or "")[:120],
                ]
                for d in actionable
            ],
        )
        if actionable
        else ["No immediate actions."]
    )
    lines.extend(["", "## Decisions blocked by insufficient evidence", ""])
    blocked = [d for d in decisions.get("decisions") or [] if d.get("classification") in {"insufficient evidence", "investigate"}]
    lines.extend(_table(["Issuer", "Status", "Reason"], [[d.get("ticker"), d.get("classification"), (d.get("reason") or "")[:160]] for d in blocked]) if blocked else ["None."])
    lines.extend(["", "## Security assessment coverage", ""])
    research = report.get("research") or {}
    lines.extend(
        _table(
            ["Category", "Coverage"],
            [[k, v] for k, v in research.items() if k not in {"priority", "unresolved_holdings", "blocked_decision_count", "note", "issuers"}],
        )
    )
    lines.extend(["", f"Issuers assessed: {research.get('issuers')}. Blocked decisions: {research.get('blocked_decision_count')}.", ""])
    lines.extend(["## Counterfactual comparison", ""])
    counterfactual = report.get("counterfactuals") or {}
    lines.extend(
        _table(
            ["Alternative", "Return(covered)", "Unresolved", "Wealth net", "Downside", "Vol", "HHI", "Eligible"],
            [
                [
                    name,
                    _cell(s.get("expected_annual_return_on_covered")),
                    _cell(s.get("unresolved_weight")),
                    _cell(s.get("wealth_after_known_taxes") if s.get("recommendation_eligible", True) else s.get("conditional_net_wealth_low")),
                    _cell(s.get("downside_annual_return")),
                    _cell(s.get("volatility")),
                    _cell((s.get("concentration") or {}).get("hhi")),
                    _cell(s.get("recommendation_eligible")),
                ]
                for name, s in (counterfactual.get("alternatives") or {}).items()
            ],
        )
    )
    _rec = counterfactual.get("recommendation") or {}
    lines.extend(["", f"Recommendation: **{_rec.get('selection')}** ({_rec.get('status')}{'; ' + str(_rec.get('reason_code')) if _rec.get('reason_code') else ''}) — {_rec.get('reason')}", ""])
    _provenance = counterfactual.get("expected_return_provenance") or {}
    if _provenance:
        lines.append(
            "Expected-return provenance (weight fractions): "
            + ", ".join(
                f"{key}={_provenance.get(key)}"
                for key in (
                    "company_specific_financial_research_weight_fraction",
                    "asset_class_assumptions_weight_fraction",
                    "generic_fallback_weight_fraction",
                    "cash_assumptions_weight_fraction",
                    "unresolved_exposures_weight_fraction",
                )
                if _provenance.get(key) is not None
            )
            + ". Generic fallback is not company-specific research."
        )
        lines.append("")
    lines.extend(["## Hidden economic concentration", ""])
    concentration = (report.get("portfolio_construction") or {}).get("concentration") or {}
    factor_rows = concentration.get("factor_exposure") or []
    lines.extend(
        _table(
            ["Factor", "Gross exposure", "Net exposure", "Positions"],
            [[r.get("factor"), _cell(r.get("gross_exposure")), _cell(r.get("net_exposure")), len(r.get("positions") or [])] for r in factor_rows[:15]],
        )
        if factor_rows
        else ["No factor data."]
    )
    lines.extend(["", "## Rebalancing", ""])
    rebalance = report.get("rebalance") or {}
    lines.append(f"- Status: **{rebalance.get('status')}**; jurisdictional tax model: **{(rebalance.get('tax') or {}).get('jurisdiction')}**")
    trades = (rebalance.get("trades") or {}).get("trades") or []
    lines.extend(
        _table(
            ["Symbol", "Broker", "Qty", "Price", "Value", "Cost"],
            [[t.get("symbol"), t.get("broker"), _cell(t.get("quantity")), _cell(t.get("price")), _cell(t.get("value_base")), _cell((t.get("cost") or {}).get("total"))] for t in trades[:40]],
        )
        if trades
        else ["No implementable trades."]
    )
    lines.extend(["", "## Disclosures", ""])
    disclosures = report.get("disclosures") or {}
    stale_sessions = [row for row in disclosures.get("stale_broker_sessions") or [] if row.get("stale")]
    stale_prices = disclosures.get("stale_prices") or []
    lines.append(f"- Stale broker sessions: {len(stale_sessions)}; stale prices: {len(stale_prices)}")
    lot_coverage = disclosures.get("tax_lot_coverage") or {}
    lines.append(f"- Acquisition-date coverage: {lot_coverage.get('positions_with_acquisition_date')}/{lot_coverage.get('positions_total')}")
    risk_ai = report.get("ai_review") or {}
    lines.append(f"- AI adversarial review: {risk_ai.get('status')}")
    lines.extend(["", "## Limitations", "", (disclosures.get("note") or ""), ""])
    return "\n".join(lines)


def render_decision_text(report: dict) -> str:
    summary = report.get("summary") or {}
    decisions = report.get("decisions") or {}
    counterfactual = report.get("counterfactuals") or {}
    lines = [
        f"Portfolio decision report ({report.get('as_of')}) — {report.get('portfolio_id')}",
        f"NAV {_nav_text(summary.get('nav'))} {report.get('base_currency')}; cash {_nav_text(summary.get('available_cash'))}; restricted {_nav_text(summary.get('restricted_or_locked_value'))}",
        f"Recommended method: {summary.get('recommended_method') or 'none'}; counterfactual: {summary.get('counterfactual_selection')}",
        f"Classifications: {summary.get('by_classification')}",
        "Actions:",
    ]
    for d in decisions.get("decisions") or []:
        if d.get("classification") in {"increase", "reduce", "exit"}:
            lines.append(f"  - {d.get('ticker')}: {d.get('classification')} ({(d.get('reason') or '')[:100]})")
    lines.append("Blocked by insufficient evidence:")
    for d in decisions.get("decisions") or []:
        if d.get("classification") in {"insufficient evidence", "investigate"}:
            lines.append(f"  - {d.get('ticker')}: {d.get('classification')} — {(d.get('reason') or '')[:100]}")
    lines.append(f"Rebalance status: {(report.get('rebalance') or {}).get('status')}")
    lines.append(f"Counterfactual recommendation: {(counterfactual.get('recommendation') or {}).get('selection')} — {(counterfactual.get('recommendation') or {}).get('reason')}")
    lines.append(f"AI adversarial review: {(report.get('ai_review') or {}).get('status')} (advisory only)")
    return "\n".join(lines)


def render_security_assessment_markdown(report: dict) -> str:
    lines = [f"# Security assessment — {report.get('portfolio_id')} ({report.get('as_of')})", ""]
    lines.extend(["| Issuer | Coverage | Intrinsic | Market | Exp. return | Confidence | Purchase |", "|---|---|---|---|---|---|---|"])
    for assessment in report.get("security_assessments") or []:
        components = assessment.get("components") or {}
        intrinsic = components.get("intrinsic_valuation") or {}
        expected = assessment.get("expected_return_bounded") or {}
        perm = ((report.get("eligibility") or {}).get("permissions") or {}).get(str(assessment.get("issuer_id"))) or {}
        purchase = (perm.get("actions") or {}).get("increase_existing_position") or {}
        lines.append(
            "| "
            + " | ".join(
                [
                    str(assessment.get("ticker")),
                    _cell((assessment.get("coverage") or {}).get("ratio")),
                    _cell(intrinsic.get("base_value_per_share")),
                    _cell((components.get("listing_price") or {}).get("price")),
                    _cell(expected.get("expected_return")),
                    _cell(expected.get("confidence")),
                    _cell(purchase.get("permission")),
                ]
            )
            + " |"
        )
    lines.extend(["", "## Calibration of frequently-triggered rules", ""])
    calibration = (report.get("eligibility") or {}).get("calibration") or {}
    for row in calibration.get("frequently_triggered_rules") or []:
        lines.append(f"- {row.get('rule_id')}: actionable={row.get('actionable')}, unknown={row.get('unknown')}, likely cause={row.get('likely_cause')}")
    return "\n".join(lines)


def render_opportunities_markdown(report: dict) -> str:
    lines = [f"# Existing-position opportunities — {report.get('portfolio_id')} ({report.get('as_of')})", ""]
    rows = []
    for assessment in report.get("security_assessments") or []:
        expected = assessment.get("expected_return_bounded") or {}
        rows.append(
            [
                assessment.get("ticker"),
                _cell((assessment.get("coverage") or {}).get("ratio")),
                _cell(expected.get("expected_return")),
                _cell(expected.get("downside")),
                _cell(expected.get("upside")),
                _cell(expected.get("fundamental_component")),
                _cell(expected.get("convergence_component")),
            ]
        )
    rows.sort(key=lambda row: row[2] if row[2] != "n/a" else "-1", reverse=True)
    lines.extend(["| Issuer | Coverage | Exp. return | Downside | Upside | Fundamental | Convergence |", "|---|---|---|---|---|---|---|"])
    lines.extend("| " + " | ".join(row) + " |" for row in rows)
    lines.extend(["", "Opportunities are ranked by expected return; fundamentals versus convergence decomposition is shown so a valuation-gap bet is visible."])
    return "\n".join(lines)


def render_optimize_markdown(report: dict) -> str:
    lines = [f"# Portfolio optimization — {report.get('portfolio_id')} ({report.get('as_of')})", ""]
    construction = report.get("portfolio_construction") or {}
    optimizer = construction.get("optimizer") or {}
    lines.append(f"Recommended method: **{(optimizer.get('recommended_method') or {}).get('method') or 'none'}** — {(optimizer.get('recommended_method') or {}).get('reason')}")
    lines.append(f"Convergence: **{optimizer.get('convergence')}**")
    lines.extend(["", "| Method | Exp. return | Volatility | Cash | Turnover | Feasible |", "|---|---|---|---|---|---|"])
    for method, row in (optimizer.get("methods") or {}).items():
        lines.append(
            "| "
            + " | ".join(
                [
                    method,
                    _cell(row.get("expected_return")),
                    _cell(row.get("volatility")),
                    _cell(row.get("cash_weight")),
                    _cell(row.get("turnover_vs_current")),
                    _cell((row.get("constraints") or {}).get("feasible")),
                ]
            )
            + " |"
        )
    lines.extend(["", "| Asset | Current w. | Target w. | Delta |", "|---|---|---|---|"])
    for row in (report.get("rebalance") or {}).get("targets") or []:
        lines.append("| " + " | ".join([str(row.get("symbol")), _cell(row.get("current_weight")), _cell(row.get("target_weight")), _cell(row.get("delta_value_base"))]) + " |")
    return "\n".join(lines)


def render_actions_markdown(report: dict) -> str:
    lines = [f"# Prioritised actions — {report.get('portfolio_id')} ({report.get('as_of')})", ""]
    decisions = (report.get("decisions") or {}).get("decisions") or []
    lines.extend(["| Issuer | Action | Weight | Capital | Cost | Funded |", "|---|---|---|---|---|---|"])
    for d in decisions:
        if d.get("classification") in {"increase", "reduce", "exit"}:
            lines.append(
                "| "
                + " | ".join(
                    [
                        str(d.get("ticker")),
                        d.get("classification"),
                        _cell(d.get("proposed_weight")),
                        _cell(d.get("capital_change_base")),
                        _cell(d.get("estimated_costs_base")),
                        str(bool(d.get("funding"))),
                    ]
                )
                + " |"
            )
    return "\n".join(lines)


def _sheets_for_view(report: dict, view: str) -> list[dict]:
    if view in {"decision-report", "rebalance"}:
        decisions = (report.get("decisions") or {}).get("decisions") or []
        return [
            {
                "name": "Summary",
                "rows": [
                    ["Metric", "Value"],
                    ["Portfolio", report.get("portfolio_id")],
                    ["As of", report.get("as_of")],
                    ["Base currency", report.get("base_currency")],
                    ["Method", (report.get("summary") or {}).get("recommended_method")],
                ],
            },
            {
                "name": "Actions",
                "rows": [["Issuer", "Action", "Current w.", "Target w.", "Capital change", "Reason"]]
                + [[d.get("ticker"), d.get("classification"), d.get("current_weight"), d.get("proposed_weight"), d.get("capital_change_base"), d.get("reason")] for d in decisions],
            },
        ]
    if view == "optimize":
        rows = [["Asset", "Current w.", "Target w.", "Delta"]]
        rows += [[t.get("symbol"), t.get("current_weight"), t.get("target_weight"), t.get("delta_value_base")] for t in (report.get("rebalance") or {}).get("targets") or []]
        return [{"name": "Targets", "rows": rows}]
    if view == "security-assessment":
        rows = [["Issuer", "Coverage", "Intrinsic", "Market", "Expected return", "Confidence"]]
        for a in report.get("security_assessments") or []:
            rows.append(
                [
                    a.get("ticker"),
                    (a.get("coverage") or {}).get("ratio"),
                    ((a.get("components") or {}).get("intrinsic_valuation") or {}).get("base_value_per_share"),
                    ((a.get("components") or {}).get("listing_price") or {}).get("price"),
                    (a.get("expected_return_bounded") or {}).get("expected_return"),
                    (a.get("expected_return_bounded") or {}).get("confidence"),
                ]
            )
        return [{"name": "Assessments", "rows": rows}]
    rows = [["Issuer", "Expected return", "Downside", "Upside"]]
    for a in report.get("security_assessments") or []:
        exp = a.get("expected_return_bounded") or {}
        rows.append([a.get("ticker"), exp.get("expected_return"), exp.get("downside"), exp.get("upside")])
    return [{"name": "Opportunities", "rows": rows}]


def write_decision_reports(report: dict, *, out_dir: str | Path = DEFAULT_OUT_DIR, view: str = "decision-report", formats: tuple[str, ...] = ("md", "json", "xlsx")) -> dict[str, str]:
    """Write the private Markdown/JSON/Excel reports for a view."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    base = f"portfolio-{view}"
    paths = {}
    for output_format in formats:
        if output_format == "md":
            path = out / f"{base}.md"
            path.write_text(_render_markdown_view(report, view), encoding="utf-8")
        elif output_format == "json":
            path = out / f"{base}.json"
            path.write_text(report_to_json(report), encoding="utf-8")
        elif output_format == "xlsx":
            path = out / f"{base}.xlsx"
            write_xlsx(_sheets_for_view(report, view), path)
        else:
            raise ValueError(f"unknown format: {output_format}")
        paths[output_format] = str(path)
    return paths


def _render_markdown_view(report: dict, view: str) -> str:
    if view == "security-assessment":
        return render_security_assessment_markdown(report)
    if view == "opportunities-existing":
        return render_opportunities_markdown(report)
    if view == "optimize":
        return render_optimize_markdown(report)
    if view == "actions":
        return render_actions_markdown(report)
    return render_decision_markdown(report, view=view)


def render_view_text(report: dict, view: str) -> str:
    if view == "security-assessment":
        return render_security_assessment_markdown(report)
    if view == "opportunities-existing":
        return render_opportunities_markdown(report)
    if view == "optimize":
        return render_optimize_markdown(report)
    if view == "actions":
        return render_actions_markdown(report)
    return render_decision_text(report)


def public_report(report: dict) -> dict:
    """Strip absolute private values (balances, capital changes) for console/aggregate output."""
    summary = report.get("summary") or {}
    public = {
        "portfolio_id": report.get("portfolio_id"),
        "as_of": report.get("as_of"),
        "base_currency": report.get("base_currency"),
        "summary": {
            **summary,
            "nav": None,
            "available_cash": None,
            "restricted_or_locked_value": None,
        },
        "decisions": {
            "by_classification": (report.get("decisions") or {}).get("by_classification"),
            "decisions": [
                {key: value for key, value in d.items() if key not in {"capital_change_base", "current_price", "quantity", "tax_lots", "estimated_costs_base", "proposed_weight", "current_weight"}}
                for d in (report.get("decisions") or {}).get("decisions") or []
            ],
        },
        "counterfactuals": {"recommendation": (report.get("counterfactuals") or {}).get("recommendation")},
        "ai_review": {"status": (report.get("ai_review") or {}).get("status")},
        "privacy": "aggregate public view; absolute balances withheld",
    }
    return public


__all__ = [
    "DEFAULT_OUT_DIR",
    "STALE_PRICE_DAYS",
    "STALE_SESSION_DAYS",
    "VIEW_COMMANDS",
    "build_decision_report",
    "public_report",
    "render_decision_markdown",
    "render_decision_text",
    "render_view_text",
    "write_decision_reports",
]
