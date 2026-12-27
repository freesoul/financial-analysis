"""Milestone 7.6 — daily briefing orchestrator.

Coordinates existing production services into one incremental, stateful, explainable
briefing. It does not recompute the full research/portfolio pipeline: it loads the
authoritative portfolio snapshot, reuses cached company research and conditions,
plans selective recomputation, detects material changes against the previous
authoritative briefing, and renders concise and detailed private reports.

No orders are submitted. No network or paid AI call occurs unless explicitly
requested (``refresh=True`` / ``budget_eur > 0``) and never in offline mode.
"""

# pylint: disable=too-many-locals,too-many-statements,too-many-branches,too-many-arguments,too-many-positional-arguments,import-outside-toplevel,broad-exception-caught
from __future__ import annotations

import contextlib
import time
from pathlib import Path

from ..redflags.portfolio_service import resolve_positions
from . import changes as changes_module
from . import company as company_module
from . import environment as environment_module
from . import portfolio_intel as portfolio_intel_module
from . import transmission as transmission_module
from . import upcoming as upcoming_module
from .calendar import session_context
from .contracts import (
    DEFAULT_REPORT_DIR,
    iso_utc,
    parse_datetime,
    short_hash,
    sort_developments,
    utc_now_iso,
)
from .inputs import (
    DEFAULT_ANALYSES_DIR,
    DEFAULT_CACHE_DIR,
    DEFAULT_THESIS_FILE,
    MAX_AI_BUDGET_EUR,
    _assess_environment_developments,
    _calendar_summaries,
    _collect_analysis_map,
    _enrich_research_issuers,
    _inventory_rows,
    _issuer_exposure_map,
    _latest_cached_conditions,
    _load_conditions_report,
    _load_events,
    _load_market_data,
    _normalise_ticker_list,
    _parse_as_of,
    _parse_since,
    _portfolio_scope,
    _previous_for_companies,
    _research_availability_developments,
    _selective_recomputation,
    _StageTimer,
)
from .privacy import redact_identifiers as _redact_identifiers
from .report_view import (
    _attach_report_compat,
    _build_portfolio_report,
    _build_report_skeleton,
    _build_state_payload,
    _decision_assessment,
    _portfolio_assessment,
    _portfolio_positions,
    _prepare_output_texts,
    _publish_staged,
    _research_coverage,
    _stage_outputs,
)
from .snapshot import load_portfolio_snapshot
from .state import BriefingStateStore, content_fingerprint
from .watchlist import load_watchlist


def run_briefing(
    *,
    as_of: str | None = None,
    since: str | None = None,
    session: str | None = None,
    timezone_name: str | None = None,
    offline: bool = False,
    refresh: bool = False,
    changes_only: bool = False,
    tickers: list[str] | tuple[str, ...] | str | None = None,
    include_watchlist: bool = False,
    watchlist_path: str | None = None,
    research_depth: str = "quick",
    budget_eur: float = 0.0,
    plan_only: bool = False,
    dry_run: bool = False,
    brokers: list[str] | tuple[str, ...] | str | None = ("ibkr", "etoro"),
    portfolio_id: str = "default",
    base_currency: str = "EUR",
    portfolio_path: str | None = None,
    market_data_path: str | None = None,
    conditions_path: str | None = None,
    events_path: str | None = None,
    analyses_dir: str = DEFAULT_ANALYSES_DIR,
    cache_dir: str = DEFAULT_CACHE_DIR,
    thesis_file: str | None = DEFAULT_THESIS_FILE,
    state_dir: str = DEFAULT_REPORT_DIR,
    out_dir: str | None = None,
    restricted_assets_path: str | None = None,
    refresh_fn=None,
    ai_client=None,
    historical: bool = False,
    save_outputs: bool = True,
) -> dict:
    """Run one incremental daily investment briefing and return the report.

    ``offline=True`` forbids any network/AI call. ``refresh=True`` permits bounded
    refresh attempts when not offline; failures preserve the last valid snapshot.
    ``plan_only`` / ``dry_run`` / ``historical`` never advance the authoritative
    baseline state.
    """
    started = time.perf_counter()
    timer = _StageTimer()
    from ..config import load_dotenv

    load_dotenv()
    from .calendar import resolve_timezone

    tz = resolve_timezone(timezone_name)
    as_of_dt = _parse_as_of(as_of, tz)
    observed_at = utc_now_iso()
    since_info = _parse_since(since, as_of_dt, tz)
    session_info = session_context(as_of_dt, timezone_name=tz, session=session or "auto")
    state_root = Path(state_dir)
    store = BriefingStateStore(state_root)
    offline_env = str(__import__("os").environ.get("INVEST_OFFLINE", "")).strip().lower()
    offline_effective = bool(offline) or offline_env in {"1", "true", "yes", "on"}
    if offline_effective or plan_only or dry_run:
        refresh = False
    depth = str(research_depth or "quick").casefold()
    if depth not in {"quick", "standard", "deep", "cached"}:
        depth = "quick"
    budget = max(0.0, float(budget_eur or 0.0))
    if budget > MAX_AI_BUDGET_EUR:
        raise ValueError(f"--budget {budget} exceeds the per-run maximum of EUR {MAX_AI_BUDGET_EUR}")
    # The briefing is deterministic in this milestone. Budget and a client are recorded for
    # auditing, but no paid AI call is made (see docs/daily_briefing.md).

    broker_selection = [str(b).strip() for b in (brokers.split(",") if isinstance(brokers, str) else brokers or []) if str(b).strip()]
    portfolio_scope = _portfolio_scope(brokers=broker_selection, portfolio_id=portfolio_id, base_currency=base_currency, portfolio_path=portfolio_path)

    def _state_scope_id(state: dict | None) -> str | None:
        if not isinstance(state, dict):
            return None
        payload = state.get("state_payload") if isinstance(state.get("state_payload"), dict) else {}
        scope = payload.get("scope") if isinstance(payload.get("scope"), dict) else {}
        return str(scope.get("scope_id")) if scope.get("scope_id") else None

    latest_committed = store.load_latest()
    latest_scope = _state_scope_id(latest_committed)
    if latest_scope and latest_scope != portfolio_scope["scope_id"]:
        latest_committed = None
    latest_as_of = parse_datetime((latest_committed or {}).get("as_of")) if latest_committed else None
    historical_effective = bool(historical) or bool(latest_as_of and as_of_dt < latest_as_of)
    previous_state = store.load_previous(as_of=as_of_dt, since=since_info.get("cutoff"))
    previous_scope = _state_scope_id(previous_state)
    scope_changed = bool(previous_state is not None and previous_scope != portfolio_scope["scope_id"])
    if scope_changed:
        previous_state = None
    baseline = {
        "is_baseline": previous_state is None,
        "previous_briefing_id": (previous_state or {}).get("briefing_id"),
        "comparison_cutoff": (previous_state or {}).get("as_of") if previous_state else since_info.get("cutoff"),
        "comparison_window": since_info,
        "portfolio_scope": portfolio_scope,
        "scope_changed_from_previous": scope_changed,
        "reason": (
            "portfolio scope changed or no comparable previous authoritative briefing; established a new baseline"
            if scope_changed
            else ("no previous authoritative briefing state available; first briefing establishes a baseline" if previous_state is None else "compared with previous authoritative briefing")
        ),
        "authoritative_previous": bool(previous_state and previous_state.get("authoritative", True)),
    }
    mode = {
        "offline": offline_effective,
        "refresh": bool(refresh),
        "research_depth": depth,
        "budget_eur": budget,
        "ai_enabled": False,
        "ai_budget_requested_eur": budget,
        "ai_client_supplied": bool(ai_client is not None),
        "plan_only": bool(plan_only),
        "dry_run": bool(dry_run),
        "historical": historical_effective,
        "changes_only": bool(changes_only),
        "tickers": _normalise_ticker_list([tickers] if isinstance(tickers, str) else tickers),
        "include_watchlist": bool(include_watchlist),
    }
    report = _build_report_skeleton(as_of=as_of_dt, session=session_info, mode=mode, baseline=baseline, observed_at=observed_at)
    partial = False
    limitations: list[str] = []
    if historical_effective and not historical:
        limitations.append("historical cutoff precedes the latest authoritative briefing; baseline was not advanced")
    if scope_changed:
        limitations.append("portfolio comparison scope changed (brokers/portfolio id/base currency/source); previous state was not treated as comparable and a new baseline was established")
    missing_information: list[dict] = []
    private_errors: list[str] = []
    provider_requests = 0
    ai_calls = 0
    ai_cost = 0.0
    tokens_used = 0

    # -------- watchlist / monitored tickers --------
    timer.start("watchlist")
    watchlist = load_watchlist(watchlist_path) if include_watchlist else {"entries": [], "warnings": [], "path": watchlist_path}
    if include_watchlist and watchlist.get("warnings"):
        limitations.extend(f"watchlist: {warning}" for warning in watchlist["warnings"])
    ad_hoc = mode["tickers"]
    timer.stop("watchlist")

    # -------- portfolio snapshot --------
    timer.start("portfolio_snapshot")
    market_data = _load_market_data(market_data_path, cache_dir=state_root / "cache", as_of=as_of_dt)
    snapshot = load_portfolio_snapshot(
        brokers=broker_selection,
        portfolio_id=portfolio_id,
        base_currency=base_currency,
        portfolio_path=portfolio_path,
        market_data=market_data,
        offline=offline_effective,
        refresh=bool(refresh),
        as_of=as_of_dt,
        cache_dir=cache_dir,
        restricted_assets_path=restricted_assets_path,
        refresh_fn=refresh_fn,
    )
    timer.stop("portfolio_snapshot")
    portfolio = snapshot.get("portfolio") if isinstance(snapshot.get("portfolio"), dict) else {}
    computed = snapshot.get("computed") if isinstance(snapshot.get("computed"), dict) else {}
    provider_requests += int(snapshot.get("refresh_attempts") or snapshot.get("provider_requests") or 0)
    if snapshot.get("refresh_status") == "failed":
        if snapshot.get("refresh_error"):
            private_errors.append(f"broker refresh failed: {snapshot.get('refresh_error')}")
        limitations.append("broker refresh failed; preserved the last valid stored snapshot")
    snapshot_ok = snapshot.get("status") in {"available", "ok"}
    if not snapshot_ok:
        partial = True
        reason = "; ".join(snapshot.get("reasons") or []) or snapshot.get("reason") or "; ".join(snapshot.get("reasons") or []) or "no snapshot"
        limitations.append(f"portfolio snapshot unavailable: {reason}")
        missing_information.append({"area": "portfolio", "issue": "authoritative portfolio snapshot unavailable", "reason": reason})
    else:
        if snapshot.get("stale"):
            limitations.append(f"portfolio snapshot is stale ({snapshot.get('age_days')} days old); closing data is not live")
        if snapshot.get("warnings"):
            limitations.extend(snapshot["warnings"])

    timer.start("resolved_positions")
    resolved = resolve_positions(computed) if computed.get("positions") is not None else []
    exposure = _issuer_exposure_map(computed, resolved) if resolved else {}
    timer.stop("resolved_positions")

    # -------- research inventory (targeted, cache-aware) --------
    timer.start("research_inventory")
    research_issuers = _enrich_research_issuers(resolved)
    watchlist_items = list(watchlist.get("entries") or [])
    for ticker in ad_hoc:
        if not any(str(item.get("ticker") or "").upper() == ticker for item in watchlist_items):
            watchlist_items.append({"ticker": ticker, "name": None, "notes": "ad-hoc briefing ticker", "source": "cli"})
    extraction_cache = ((previous_state or {}).get("state_payload") or {}).get("extraction_cache")
    try:
        inventory = company_module.build_research_inventory(
            research_issuers or [],
            analyses_dir=analyses_dir,
            cache_root=cache_dir,
            as_of=as_of_dt,
            extraction_cache=extraction_cache,
            previous_state=previous_state,
            watchlist=watchlist_items,
            include_watchlist=bool(watchlist_items),
        )
    except Exception as exc:
        partial = True
        private_errors.append(f"research inventory: {type(exc).__name__}: {str(exc)[:300]}")
        limitations.append(f"research inventory unavailable ({type(exc).__name__})")
        inventory = {"issuers": {}, "watchlist": [], "cache_stats": {}, "missing": [], "sources": []}
    timer.stop("research_inventory")
    timer.start("exposure_enrichment")
    # Attach watchlist/ad-hoc exposures as zero-weight monitored names when not held.
    for item in watchlist_items:
        ticker = str(item.get("ticker") or "").upper()
        if not ticker or any(str(value.get("ticker") or "").upper() == ticker for value in exposure.values()):
            continue
        for row in _inventory_rows(inventory):
            issuer_id = str(row.get("issuer_id") or "").strip()
            summary = row.get("summary") if isinstance(row.get("summary"), dict) else {}
            if not issuer_id:
                continue
            if str(row.get("ticker") or (summary.get("identity") or {}).get("ticker") or "").upper() == ticker or issuer_id.upper() == ticker:
                exposure[issuer_id] = {
                    "issuer_id": issuer_id,
                    "ticker": ticker,
                    "name": row.get("name") or summary.get("name") or ticker,
                    "weight": 0.0,
                    "value_base": 0.0,
                    "research_eligible": False,
                    "asset_class": "watchlist",
                    "restricted": False,
                    "lookthrough": False,
                    "watchlist": True,
                }
                break
    timer.stop("exposure_enrichment")

    # -------- environment --------
    timer.start("environment")
    conditions_file = _latest_cached_conditions(conditions_path, as_of=as_of_dt)
    if conditions_path and conditions_file is None:
        limitations.append("supplied or cached conditions evidence postdates the analytical cutoff (or is unavailable); refused rather than substituting future evidence")
    conditions_report = _load_conditions_report(conditions_file)
    events = _load_events(events_path, as_of_dt)
    previous_payload = (previous_state or {}).get("state_payload") if isinstance((previous_state or {}).get("state_payload"), dict) else {}
    previous_environment = dict(previous_payload.get("environment") or {})
    if previous_payload.get("macro_conditions") and not previous_environment.get("regions"):
        previous_environment["regions"] = previous_payload.get("macro_conditions")
    if previous_payload.get("sector_conditions") and not previous_environment.get("sector_cycles"):
        previous_environment["sector_cycles"] = previous_payload.get("sector_conditions")
    try:
        env_kwargs = {
            "as_of": as_of_dt,
            "offline": offline_effective,
            "refresh": bool(refresh),
            "previous_environment": previous_environment,
            "portfolio_positions": list(exposure.values()),
            "events": events,
            "market_data": market_data,
            "timezone_name": tz,
            "fred_api_key": __import__("os").environ.get("FRED_API_KEY"),
        }
        if refresh and not offline_effective and not conditions_path:
            provider_requests += 1
            try:
                live_environment = environment_module.build_environment(
                    conditions_report=None,
                    conditions_path=None,
                    cache_dir=None,
                    **env_kwargs,
                )
            except Exception as exc:  # pylint: disable=broad-exception-caught
                private_errors.append(f"live conditions refresh: {type(exc).__name__}: {str(exc)[:300]}")
                live_environment = None
            live_available = isinstance(live_environment, dict) and live_environment.get("status") not in {"unavailable", None, "error"}
            if live_available:
                environment = live_environment
            else:
                fallback_kwargs = {**env_kwargs, "refresh": False}
                environment = environment_module.build_environment(
                    conditions_report=conditions_report,
                    conditions_path=str(conditions_file) if conditions_file else None,
                    cache_dir=cache_dir,
                    **fallback_kwargs,
                )
                limitations.append("live macro/sector refresh unavailable or incomplete; used cached conditions" + (f" from {conditions_file}" if conditions_file else " (none available)"))
        else:
            environment = environment_module.build_environment(
                conditions_report=conditions_report,
                conditions_path=str(conditions_file) if conditions_file else None,
                cache_dir=cache_dir,
                **env_kwargs,
            )
    except Exception as exc:
        partial = True
        private_errors.append(f"environment analysis: {type(exc).__name__}: {str(exc)[:300]}")
        limitations.append(f"environment analysis unavailable ({type(exc).__name__})")
        environment = {
            "status": "unavailable",
            "reason": f"{type(exc).__name__}",
            "regions": {},
            "sector_cycles": {},
            "geopolitical_regulatory": {},
            "changes": {},
            "missing_evidence": [],
        }
    if not offline_effective and environment.get("provider_requests"):
        provider_requests += int(environment.get("provider_requests") or 0)
    timer.stop("environment")
    try:
        environment_summary = environment_module.summarize_environment(environment)
    except Exception:
        environment_summary = {"environment": environment.get("status") or "unavailable", "basis": "environment summary unavailable"}
    environment["summary"] = environment_summary
    environment["fingerprint_payload"] = {
        "status": environment.get("status"),
        "regions": {
            str(region): [
                {key: indicator.get(key) for key in ("indicator_id", "status", "value", "date", "band", "freshness")} for indicator in (payload.get("indicators") or []) if isinstance(indicator, dict)
            ]
            for region, payload in (environment.get("regions") or {}).items()
            if isinstance(payload, dict)
        },
        "sector_cycles": [
            {key: row.get(key) for key in ("sector", "key", "label", "classification", "operating_fundamentals", "market_price_performance")}
            for row in (environment.get("sector_cycles") or [])
            if isinstance(row, dict)
        ],
        "geopolitical_regulatory": [
            {key: item.get(key) for key in ("event_id", "lifecycle_status", "established_fact")}
            for item in ((environment.get("geopolitical_regulatory") or {}).get("items") or [])
            if isinstance(item, dict)
        ],
        "commodities_fx": environment.get("commodities_fx"),
    }

    # -------- company/portfolio intelligence --------
    timer.start("company_developments")
    try:
        developments = company_module.detect_company_developments(
            _previous_for_companies(previous_state),
            inventory,
            events=events,
            conditions=environment,
            portfolio_exposure=exposure,
            baseline=baseline["is_baseline"],
            as_of=as_of_dt,
        )
    except Exception as exc:
        partial = True
        private_errors.append(f"company development detection: {type(exc).__name__}: {str(exc)[:300]}")
        limitations.append(f"company development detection unavailable ({type(exc).__name__})")
        developments = []
    timer.stop("company_developments")
    timer.start("environment_developments")
    environment_developments = _assess_environment_developments(
        environment,
        exposure=exposure,
        previous_environment=((previous_state or {}).get("state_payload") or {}).get("environment"),
        observed_at=observed_at,
    )
    availability_developments = _research_availability_developments(
        previous_state,
        inventory,
        exposure,
        baseline=baseline["is_baseline"],
        observed_at=observed_at,
    )
    timer.stop("environment_developments")
    all_developments = [*developments, *environment_developments, *availability_developments]

    # -------- transmission for material events --------
    timer.start("transmission")
    analysis_map = _collect_analysis_map(inventory)
    try:
        for development in all_developments:
            payload_event = (development.get("payload") or {}).get("event") if isinstance(development.get("payload"), dict) else None
            event_id = development.get("event_id") or (payload_event or {}).get("event_id") or (payload_event or {}).get("canonical_event_id")
            shared_event = str(development.get("dedup_group") or "").startswith("event:")
            if development.get("category") not in {"geopolitical_regulatory", "environment"} and not event_id and not shared_event:
                continue
            try:
                transmission = transmission_module.trace_transmission(
                    development=development,
                    dependency_graph=None,
                    company_summaries=analysis_map,
                    event_assessment=payload_event if isinstance(payload_event, dict) else None,
                    portfolio_positions=list(exposure.values()),
                )
                if transmission:
                    development["transmission"] = transmission
                    if not development.get("portfolio_exposure") and transmission.get("portfolio_exposure"):
                        development["portfolio_exposure"] = transmission["portfolio_exposure"]
            except Exception as exc:  # pylint: disable=broad-exception-caught
                private_errors.append(f"economic transmission: {type(exc).__name__}: {str(exc)[:300]}")
                development["transmission_error"] = type(exc).__name__
                continue
    except Exception as exc:
        private_errors.append(f"economic transmission: {type(exc).__name__}: {str(exc)[:300]}")
        limitations.append(f"economic transmission partly unavailable ({type(exc).__name__})")
    timer.stop("transmission")

    # -------- thesis + valuation + portfolio intel --------
    timer.start("theses")
    try:
        theses = company_module.assess_theses(
            inventory,
            thesis_store_path=thesis_file,
            previous_state=_previous_for_companies(previous_state),
            as_of=as_of_dt,
        )
    except Exception as exc:
        partial = True
        private_errors.append(f"thesis assessment: {type(exc).__name__}: {str(exc)[:300]}")
        limitations.append(f"thesis assessment unavailable ({type(exc).__name__})")
        theses = []
    timer.stop("theses")
    timer.start("valuation_attribution")
    try:
        valuation_attribution = company_module.compare_valuations(_previous_for_companies(previous_state), inventory, as_of=as_of_dt)
    except Exception as exc:
        partial = True
        private_errors.append(f"valuation comparison: {type(exc).__name__}: {str(exc)[:300]}")
        limitations.append(f"valuation comparison unavailable ({type(exc).__name__})")
        valuation_attribution = []
    timer.stop("valuation_attribution")
    timer.start("portfolio_reconciliation")
    try:
        portfolio_info = portfolio_intel_module.reconcile_portfolio_change(
            ((previous_state or {}).get("state_payload") or {}).get("portfolio"),
            snapshot,
            portfolio=portfolio,
            computed=computed,
            transactions=portfolio.get("transactions"),
            as_of=as_of_dt,
        )
    except Exception as exc:
        partial = True
        private_errors.append(f"portfolio reconciliation: {type(exc).__name__}: {str(exc)[:300]}")
        limitations.append(f"portfolio reconciliation unavailable ({type(exc).__name__})")
        portfolio_info = {
            "status": "unavailable",
            "reconciliation": {"status": "unavailable", "reason": type(exc).__name__},
            "downstream_restricted": True,
            "downstream_restricted_reasons": ["portfolio reconciliation failed"],
        }
    timer.stop("portfolio_reconciliation")
    timer.start("risk")
    try:
        risk = portfolio_intel_module.assess_risk_changes(
            computed,
            portfolio,
            previous_state=((previous_state or {}).get("state_payload") or {}).get("portfolio"),
            market_data=market_data,
            analysis_map=analysis_map,
            as_of=as_of_dt,
            factor_analysis=snapshot.get("factor_analysis"),
        )
    except Exception as exc:
        partial = True
        private_errors.append(f"risk assessment: {type(exc).__name__}: {str(exc)[:300]}")
        limitations.append(f"risk assessment unavailable ({type(exc).__name__})")
        risk = {"status": "unavailable", "reason": type(exc).__name__, "unquantifiable_risks": []}
    timer.stop("risk")
    timer.start("opportunities")
    try:
        opportunities = portfolio_intel_module.identify_opportunities(
            inventory,
            portfolio_exposure=exposure,
            watchlist=watchlist_items,
            previous_state=_previous_for_companies(previous_state),
            conditions=environment,
        )
    except Exception as exc:
        partial = True
        private_errors.append(f"opportunity analysis: {type(exc).__name__}: {str(exc)[:300]}")
        limitations.append(f"opportunity analysis unavailable ({type(exc).__name__})")
        opportunities = []
    timer.stop("opportunities")
    timer.start("decisions")
    try:
        decisions = portfolio_intel_module.assess_decisions(
            inventory=inventory,
            computed=computed,
            portfolio=portfolio,
            previous_state=previous_state,
            research_coverage=_research_coverage(inventory, exposure),
            as_of=as_of_dt,
        )
    except Exception as exc:
        partial = True
        private_errors.append(f"decision support: {type(exc).__name__}: {str(exc)[:300]}")
        limitations.append(f"decision support unavailable ({type(exc).__name__})")
        decisions = {"status": "unavailable", "reason": type(exc).__name__, "items": [], "withheld": [], "trade_submitted": False}
    coverage = _research_coverage(inventory, exposure)
    decisions = _decision_assessment(decisions, risk, coverage)
    timer.stop("decisions")
    timer.start("research_priorities")
    try:
        research_priorities = portfolio_intel_module.build_research_priorities(
            inventory=inventory,
            portfolio_exposure=exposure,
            previous_state=_previous_for_companies(previous_state),
            events=events,
            conditions=environment,
            plan_only=bool(plan_only),
            decision_report=decisions,
        )
    except Exception as exc:
        partial = True
        private_errors.append(f"research prioritization: {type(exc).__name__}: {str(exc)[:300]}")
        limitations.append(f"research prioritization unavailable ({type(exc).__name__})")
        research_priorities = []
    timer.stop("research_priorities")
    all_research_priorities = list(research_priorities or [])
    research_priorities = []
    for row in all_research_priorities[:25]:
        if not isinstance(row, dict):
            continue
        trimmed_row = dict(row)
        reason = trimmed_row.get("reason") if trimmed_row.get("reason") is not None else trimmed_row.get("why")
        if isinstance(reason, str) and len(reason) > 100:
            trimmed_row["reason_full"] = reason
            trimmed_row["reason"] = reason[:97].rstrip() + "…"
            if "why" in trimmed_row:
                trimmed_row["why_full"] = trimmed_row.get("why")
                trimmed_row["why"] = trimmed_row["reason"]
        research_priorities.append(trimmed_row)

    # -------- upcoming events --------
    timer.start("upcoming_events")
    try:
        calendar_summaries = _calendar_summaries(analysis_map)
        upcoming_portfolio = {
            "as_of": computed.get("as_of"),
            "base_currency": computed.get("base_currency"),
            "positions": _portfolio_positions(exposure, detailed=False),
        }
        upcoming_market = {"as_of": (market_data or {}).get("as_of"), "source": (market_data or {}).get("source")} if market_data else None
        upcoming_conditions = {
            "as_of": environment.get("as_of"),
            "status": environment.get("status"),
            "regions": environment.get("regions") or {},
            "sector_cycles": environment.get("sector_cycles") or [],
            "geopolitical_regulatory": environment.get("geopolitical_regulatory") or {},
            "commodities_fx": environment.get("commodities_fx") or [],
        }
        upcoming = upcoming_module.build_upcoming_events(
            portfolio=upcoming_portfolio,
            company_summaries=calendar_summaries,
            analyses=None,
            watchlist=watchlist_items,
            conditions=upcoming_conditions,
            events=events,
            as_of=as_of_dt,
            timezone_name=tz,
            market_data=upcoming_market,
        )
    except Exception as exc:
        partial = True
        private_errors.append(f"upcoming events: {type(exc).__name__}: {str(exc)[:300]}")
        limitations.append(f"upcoming events unavailable ({type(exc).__name__})")
        upcoming = {"status": "unavailable", "buckets": {"next_24h": [], "next_7d": [], "next_30d": []}, "missing_evidence": [type(exc).__name__]}
    timer.stop("upcoming_events")

    # -------- materiality, dedup, baseline filtering --------
    timer.start("prioritization")
    weighted: list[dict] = []
    for development in all_developments:
        issuer_id = development.get("issuer_id")
        portfolio_row = exposure.get(issuer_id) if issuer_id else None
        portfolio_weight = (portfolio_row or {}).get("weight")
        materiality = development.get("materiality") or {}
        if not materiality.get("reasons") or materiality.get("level") is None:
            materiality = changes_module.assess_materiality(
                development,
                portfolio_weight=portfolio_weight,
                concentration=portfolio_weight,
                severity=(development.get("payload") or {}).get("severity"),
                quantified=development.get("evidence_basis") in {"verified_numeric", "evidence_based_estimated", "conditional_scenario"},
                novelty=development.get("status") not in {"persistent", "unchanged"},
                source_reliability=(development.get("source") or {}).get("reliability"),
                thesis_sensitive=bool(development.get("thesis_implication")),
                urgency=(development.get("payload") or {}).get("urgency"),
                permanent_impairment=bool((development.get("payload") or {}).get("permanent_impairment")),
            )
        development["materiality"] = materiality
        development["priority"] = materiality.get("level") or development.get("priority") or "informational"
        if portfolio_row is not None:
            development["portfolio_exposure"] = {
                **development.get("portfolio_exposure", {}),
                "weight": portfolio_row.get("weight"),
                "value_base": portfolio_row.get("value_base"),
                "research_eligible": portfolio_row.get("research_eligible"),
                "restricted": portfolio_row.get("restricted"),
                "ticker": portfolio_row.get("ticker"),
                "issuer_name": portfolio_row.get("name"),
            }
            if not development.get("issuer_id"):
                development["issuer_id"] = issuer_id
            if not development.get("ticker"):
                development["ticker"] = portfolio_row.get("ticker")
            if not development.get("issuer_name"):
                development["issuer_name"] = portfolio_row.get("name")
        weighted.append(development)
    with contextlib.suppress(Exception):
        weighted = changes_module.group_shared_developments(weighted)
    for row in weighted:
        payload_row = row.get("payload") if isinstance(row.get("payload"), dict) else {}
        payload_row.setdefault("underlying_status", row.get("status"))
        row["payload"] = payload_row
    deduped, dedup_stats = changes_module.deduplicate_developments(weighted, previous_state=previous_state)
    filtered = changes_module.filter_new_developments(deduped, previous_state=previous_state, baseline=baseline["is_baseline"])
    state_developments = deduped
    ongoing_observations: list[dict] = []
    baseline_observations: list[dict] = []
    if baseline["is_baseline"]:
        baseline_observations = sort_developments(filtered)
        final_developments: list[dict] = []
    else:
        ongoing_observations = sort_developments([row for row in deduped if row.get("status") in {"persistent", "unchanged"}])
        final_developments = sort_developments([row for row in filtered if row.get("status") not in {"persistent", "unchanged"}])
    if changes_only:
        final_developments = [row for row in final_developments if row.get("priority") in {"critical", "high", "medium"}]
    timer.stop("prioritization")

    # -------- selective recomputation record + freshness/limitations --------
    selective = _selective_recomputation(
        previous_state,
        snapshot=snapshot,
        inventory=inventory,
        environment=environment,
        portfolio_info=portfolio_info,
    )
    portfolio_assessment = _portfolio_assessment(snapshot, computed, portfolio_info, risk, exposure=exposure)
    if portfolio_assessment.get("downstream_restricted"):
        limitations.append("portfolio accounting reconciliation failed or is incomplete; affected downstream conclusions are visibly restricted (briefing baseline still recorded)")
    if risk.get("status") in {"unavailable", "error"}:
        missing_information.append({"area": "risk", "issue": risk.get("reason") or "risk inputs unavailable"})
    if environment.get("missing_evidence"):
        missing_information.extend({"area": "environment", **row} if isinstance(row, dict) else {"area": "environment", "issue": str(row)} for row in environment["missing_evidence"][:20])
    if inventory.get("missing"):
        missing_information.extend({"area": "company_research", **row} if isinstance(row, dict) else {"area": "company_research", "issue": str(row)} for row in inventory["missing"][:50])
    if upcoming.get("missing_evidence"):
        missing_information.extend({"area": "upcoming_events", "issue": str(row)} for row in upcoming["missing_evidence"][:10])
    if baseline["is_baseline"]:
        limitations.append("first briefing baseline: existing conditions and historical events are not reported as new developments")
    if plan_only:
        limitations.append("plan-only preview: no research acquisition, AI expenditure or authoritative baseline update was performed")
    limitations.extend(environment.get("limitations") or [])
    limitations.extend(portfolio_info.get("limitations") or [])
    limitations.extend(risk.get("limitations") or [])
    limitations.extend((inventory.get("limitations") or [])[:10])
    if offline_effective:
        limitations.append("offline mode: no network or AI calls were made; all conclusions depend on cached evidence and its age")
    if budget > 0.0:
        reason = "offline mode forbids network/AI expenditure" if offline_effective else "this deterministic briefing makes no paid AI calls; the budget cap is enforced but unused"
        limitations.append(f"requested AI budget was not used: {reason}")
    if refresh and not offline_effective:
        limitations.append("bounded refresh requested: provider availability and budget may have limited coverage; see metrics")

    data_freshness = {
        "as_of": iso_utc(as_of_dt),
        "information_cutoff": iso_utc(as_of_dt),
        "timezone": tz,
        "portfolio_snapshot": {
            "as_of": snapshot.get("snapshot_as_of"),
            "age_days": snapshot.get("age_days"),
            "stale": bool(snapshot.get("stale")),
            "source": snapshot.get("source"),
            "refresh_status": snapshot.get("refresh_status"),
            "brokers": snapshot.get("brokers") or [],
        },
        "market_data": {
            "as_of": (market_data or {}).get("as_of"),
            "source": (market_data or {}).get("source"),
            "available": bool(market_data),
            "note": "market prices are latest available recorded closes, not live quotes unless explicitly stated",
        },
        "company_research": {
            "issuers_total": len(_inventory_rows(inventory)),
            "as_of_dates": sorted({str(row.get("as_of")) for row in _inventory_rows(inventory) if row.get("as_of")})[:20],
            "cache_stats": inventory.get("cache_stats") or {},
        },
        "environment": {
            "status": environment.get("status"),
            "as_of": environment.get("as_of"),
            "stale_series": (environment.get("freshness") or {}).get("stale_series") or environment.get("stale_series") or [],
            "missing_series": (environment.get("freshness") or {}).get("missing_series") or environment.get("missing_series") or [],
        },
        "stale_or_unavailable": [row.get("issuer_id") for row in inventory.get("missing") or [] if isinstance(row, dict) and row.get("issuer_id")][:20]
        + (["portfolio_snapshot"] if snapshot.get("status") not in {"available", "ok"} or snapshot.get("stale") else []),
    }

    # -------- state payload + identity --------
    try:
        company_state = company_module.build_company_state_payload(inventory)
    except Exception:
        company_state = {}
    try:
        portfolio_state = portfolio_intel_module.portfolio_state_payload(snapshot, computed)
    except Exception:
        portfolio_state = {}
    snapshot_identity = snapshot.get("snapshot_fingerprint") or snapshot.get("fingerprint")
    state_payload = _build_state_payload(
        portfolio_scope=portfolio_scope,
        portfolio_state=portfolio_state,
        market_data_timestamps=data_freshness.get("market_data") or {},
        snapshot=snapshot,
        snapshot_identity=snapshot_identity,
        company_state=company_state,
        inventory=inventory,
        theses=theses,
        risk=risk,
        environment=environment,
        state_developments=state_developments,
        missing_information=missing_information,
        research_priorities=research_priorities,
        all_research_priorities=all_research_priorities,
        previous_state=previous_state,
    )
    report.update(
        {
            "status": "partial" if partial else "complete",
            "portfolio": _build_portfolio_report(
                snapshot=snapshot,
                snapshot_identity=snapshot_identity,
                exposure=exposure,
                computed=computed,
                portfolio_info=portfolio_info,
                portfolio_assessment=portfolio_assessment,
                coverage=coverage,
            ),
            "environment": environment,
            "developments": final_developments,
            "baseline_observations": baseline_observations,
            "ongoing_observations": ongoing_observations,
            "theses": theses,
            "valuation_attribution": valuation_attribution,
            "risk": risk,
            "opportunities": opportunities,
            "decisions": decisions,
            "upcoming_events": upcoming,
            "research_priorities": research_priorities,
            "data_freshness": data_freshness,
            "missing_information": missing_information,
            "limitations": sorted(set(str(item) for item in limitations if item)),
            "state_payload": state_payload,
            "incremental": selective,
            "research_coverage": coverage,
            "dedup": dedup_stats,
            "quality": {},
        }
    )
    _attach_report_compat(
        report,
        portfolio_summary=portfolio_assessment,
        coverage=coverage,
        environment=environment,
        snapshot=snapshot,
        market_data=market_data,
    )
    elapsed = round(time.perf_counter() - started, 4)
    report["metrics"] = {
        "elapsed_seconds": elapsed,
        "stage_timings_seconds": timer.timings,
        "broker_snapshot_age_days": snapshot.get("age_days"),
        "provider_requests": provider_requests,
        "cached_responses": int((inventory.get("cache_stats") or {}).get("cache_hits") or 0) + int(snapshot.get("cache_hits") or 0),
        "ai_calls": ai_calls,
        "estimated_cost_eur": round(ai_cost, 6),
        "estimated_ai_budget_eur": budget,
        "ai_enabled": False,
        "ai_budget_requested_eur": budget,
        "tokens_used": tokens_used,
        "companies_refreshed": 0,
        "companies_reused": int((inventory.get("cache_stats") or {}).get("cache_hits") or 0),
        "company_analyses_loaded_cold": int((inventory.get("cache_stats") or {}).get("files_loaded") or 0),
        "material_changes_detected": len(final_developments),
        "outstanding_research_gaps": len([row for row in all_research_priorities if isinstance(row, dict) and not row.get("attempted_successfully")]),
        "components_reused": selective.get("components_reused") or [],
        "components_invalidated": selective.get("components_invalidated") or [],
        "components_recomputed": selective.get("components_recomputed") or [],
        "reasons": selective.get("reasons") or {},
        "avoided_work": selective.get("avoided_work") or {},
        "estimated_avoided_work": selective.get("estimated_avoided_work") or {},
        "note": "Per-run execution summary; zero AI calls and zero incremental provider requests are expected for unchanged offline briefings.",
    }

    # Redact private broker identifiers from public/report strings; raw provider errors
    # are retained only in a private diagnostic field stripped by public_report().
    state_payload_for_persist = report.pop("state_payload", {})
    report = _redact_identifiers(report)
    report["_private_errors"] = list(private_errors)
    report["state_payload"] = state_payload_for_persist

    # Content fingerprint excludes volatile timestamps/metrics/state/write paths.
    fingerprint_payload = {
        "as_of": report["as_of"],
        "baseline": {"is_baseline": baseline["is_baseline"]},
        "developments": final_developments,
        "theses": theses,
        "valuation_attribution": valuation_attribution,
        "risk": risk,
        "opportunities": opportunities,
        "decisions": decisions,
        "upcoming_events": upcoming,
        "research_priorities": research_priorities,
        "environment": environment,
        "portfolio_summary": portfolio_assessment,
    }
    report["content_fingerprint"] = content_fingerprint(fingerprint_payload)
    report["briefing_id"] = f"BRF_{short_hash({'as_of': report['as_of'], 'fingerprint': report['content_fingerprint'], 'baseline': baseline['is_baseline']}, 20)}"

    # -------- quality, outputs, persistence transaction --------
    authoritative = not (partial or plan_only or dry_run or historical_effective or report["status"] == "failed")
    report.pop("state_payload", None)

    def _state_snapshot(*, expected_persisted: bool, expected_committed: bool, state_path=None, latest_path=None, error=None) -> dict:
        return {
            "persisted": expected_persisted,
            "committed": expected_committed,
            "authoritative": authoritative,
            "state_path": state_path,
            "latest_path": latest_path,
            "previous_briefing_id": baseline.get("previous_briefing_id"),
            "error": error,
            "content_fingerprint": report["content_fingerprint"],
        }

    report["state"] = _state_snapshot(expected_persisted=bool(authoritative and save_outputs), expected_committed=bool(authoritative and save_outputs))

    timer.start("quality")
    try:
        from .quality import quality_summary

        report = _redact_identifiers(report)
        report["quality"] = quality_summary(report)
    except Exception as exc:
        report["quality"] = {"status": "unavailable", "reason": type(exc).__name__}
    timer.stop("quality")
    if (report.get("quality") or {}).get("overall") == "fail":
        partial = True
        authoritative = False
        report["status"] = "partial"
        limitations.append("briefing quality gate failed (contradictory/misleading or privacy issue); authoritative baseline was not advanced")
        report["limitations"] = sorted(set(str(item) for item in limitations if item))
        report["state"] = _state_snapshot(expected_persisted=False, expected_committed=False)

    output_root = Path(out_dir or state_dir)
    staged_outputs: dict | None = None
    staging_failed = False
    if save_outputs:
        timer.start("write_outputs")
        try:
            output_root.mkdir(parents=True, exist_ok=True)
            prepared_texts = _prepare_output_texts(report)
            staged_outputs = _stage_outputs(report, prepared_texts, out_dir=output_root)
        except Exception as exc:
            private_errors.append(f"report outputs staging: {type(exc).__name__}: {str(exc)[:300]}")
            staging_failed = True
            partial = True
            authoritative = False
            report["status"] = "partial"
            report["limitations"] = sorted(set([*report["limitations"], f"private report outputs could not be prepared; authoritative baseline was not advanced ({type(exc).__name__})"]))
            report["state"] = _state_snapshot(expected_persisted=False, expected_committed=False)
        timer.stop("write_outputs")

    report["state"]["authoritative"] = authoritative
    persist_result = {"persisted": False, "committed": False, "authoritative": authoritative}
    if save_outputs and not staging_failed:
        try:
            with store.lock(timeout=30.0):
                report_for_persist = {**report, "state_payload": state_payload_for_persist}
                persist_result = store.persist(
                    report_for_persist,
                    authoritative=authoritative,
                    dry_run=bool(dry_run),
                    partial=bool(partial),
                    historical=historical_effective,
                    plan_only=bool(plan_only),
                    failed=bool(report["status"] == "failed"),
                )
        except Exception as exc:
            private_errors.append(f"state persist: {type(exc).__name__}: {str(exc)[:300]}")
            persist_result = {"persisted": False, "committed": False, "error": type(exc).__name__}
            limitations.append(f"briefing state could not be persisted ({type(exc).__name__}); previous authoritative state preserved")
            report["limitations"] = sorted(set(str(item) for item in limitations if item))
        if authoritative and not persist_result.get("persisted"):
            # Do not publish a report whose authoritative baseline failed to persist.
            authoritative = False
            report["status"] = "partial"
            report["state"] = _state_snapshot(expected_persisted=False, expected_committed=False, error=persist_result.get("error"))
            if staged_outputs is not None:
                import shutil

                staging_dir = Path(staged_outputs.get("staging_dir") or "")
                if staging_dir.exists():
                    shutil.rmtree(staging_dir, ignore_errors=True)
                staged_outputs = None
        else:
            report["state"] = _state_snapshot(
                expected_persisted=bool(persist_result.get("persisted")),
                expected_committed=bool(persist_result.get("committed")),
                state_path=persist_result.get("state_path"),
                latest_path=persist_result.get("latest_path"),
                error=persist_result.get("error"),
            )
    if save_outputs and staged_outputs is not None:
        timer.start("write_outputs")
        try:
            report["state"]["outputs"] = _publish_staged(staged_outputs, report_format=None)
        except Exception as exc:
            private_errors.append(f"report outputs publish: {type(exc).__name__}: {str(exc)[:300]}")
            report["limitations"] = sorted(set([*report["limitations"], f"private report outputs could not be published ({type(exc).__name__})"]))
        timer.stop("write_outputs")
    report["_private_errors"] = list(private_errors)
    report["metrics"]["elapsed_seconds"] = round(time.perf_counter() - started, 4)
    report["metrics"]["stage_timings_seconds"] = timer.timings
    return report


__all__ = ["run_briefing"]
