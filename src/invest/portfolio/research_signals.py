"""Deterministic research-importance signals shared by portfolio planning.

Signals are evidence descriptions, not research-depth decisions. Volume calculations use
one selected listing, never summed volume. News signals retain point-in-time dates,
verification status and provenance so absence is never treated as absence of risk.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from ..coercion import as_text, median, parse_date, to_float

VOLUME_MULTIPLE = 2.0
VOLUME_LOOKBACK_SESSIONS = 20
VOLUME_MIN_PRIOR_SESSIONS = 15
VOLUME_MAX_STALE_DAYS = 7
NEWS_WINDOW_DAYS = 30
NEWS_RECENT_DAYS = 7


def _text(value) -> str:
    return as_text(value)


def _empty_volume(reason: str, **extra) -> dict:
    return {
        "available": False,
        "volume_spike": False,
        "relative_volume": None,
        "latest_volume": None,
        "median_volume": None,
        "observations": 0,
        "missing_reason": reason,
        **extra,
    }


def volume_signal(market_data: dict | None, issuer: dict, *, as_of: str | None) -> dict:
    """Latest completed-session volume / median of up to 20 prior sessions for one listing."""
    if not isinstance(market_data, dict):
        return _empty_volume("no_market_data")
    all_prices = market_data.get("prices") if isinstance(market_data.get("prices"), dict) else {}
    if not all_prices:
        return _empty_volume("no_price_history")
    as_of_date = parse_date(as_of) or datetime.now(UTC).date()
    listings = issuer.get("listings") if isinstance(issuer.get("listings"), list) else []
    candidates: list[tuple[str, str, str | None]] = []
    seen: set[str] = set()
    for listing in listings:
        if not isinstance(listing, dict):
            continue
        for value in (listing.get("listing_id"), listing.get("symbol"), listing.get("ticker")):
            text = _text(value)
            if text and text.upper() not in seen:
                seen.add(text.upper())
                candidates.append((text, text, _text(listing.get("exchange")) or None))
    for field in ("canonical_ticker", "ticker", "symbol"):
        text = _text(issuer.get(field))
        if text and text.upper() not in seen:
            seen.add(text.upper())
            candidates.append((text, text, _text(issuer.get("exchange")) or None))
    if not candidates:
        return _empty_volume("missing_listing_identity")
    upper_map = {str(key).upper(): value for key, value in all_prices.items() if isinstance(value, list)}
    best: tuple[int, str, str, str | None, list[dict]] | None = None
    for key_hint, symbol, exchange in candidates:
        rows = upper_map.get(key_hint.upper()) or []
        valid = []
        for row in rows:
            if not isinstance(row, dict) or parse_date(row.get("date")) is None:
                continue
            close = to_float(row.get("close"))
            volume = to_float(row.get("volume"))
            if close is not None and close <= 0:
                continue
            if volume is not None:
                if volume < 0:
                    continue
                valid.append({**row, "volume": volume})
        if len(valid) > (best[0] if best else 0):
            best = (len(valid), key_hint, symbol, exchange, valid)
    if best is None:
        return _empty_volume("volume_unavailable_for_listed_instruments")
    _, key_hint, symbol, exchange, rows = best
    rows = [row for row in rows if parse_date(row.get("date")) and parse_date(row.get("date")) <= as_of_date]
    rows.sort(key=lambda row: str(row.get("date")))
    # One row per date; reject conflicting duplicates instead of summing venues/history.
    dedup: dict[str, dict] = {}
    for row in rows:
        day = parse_date(row.get("date"))
        if day is None:
            continue
        iso = day.isoformat()
        if iso in dedup and (
            abs(float(dedup[iso]["volume"]) - float(row["volume"])) > 1e-6
            or abs(float(dedup[iso]["close"]) - float(row["close"])) > 1e-6
        ):
            return _empty_volume("conflicting_duplicate_observations", listing_symbol=symbol, listing_id=key_hint, exchange=exchange)
        dedup[iso] = row
    ordered = [dedup[key] for key in sorted(dedup)]
    if not ordered:
        return _empty_volume("no_volume_observations_through_as_of", listing_symbol=symbol, listing_id=key_hint, exchange=exchange)
    latest = ordered[-1]
    latest_date = parse_date(latest.get("date"))
    stale_days = (as_of_date - latest_date).days if latest_date else None
    if stale_days is None or stale_days > VOLUME_MAX_STALE_DAYS:
        return _empty_volume("volume_history_stale_or_partial", listing_symbol=symbol, listing_id=key_hint, exchange=exchange, latest_date=latest.get("date"), stale_days=stale_days)
    prior = ordered[max(0, len(ordered) - 1 - VOLUME_LOOKBACK_SESSIONS) : -1]
    prior_volumes = sorted(float(row["volume"]) for row in prior if float(row["volume"]) > 0)
    if len(prior_volumes) < VOLUME_MIN_PRIOR_SESSIONS:
        return _empty_volume("insufficient_volume_history", listing_symbol=symbol, listing_id=key_hint, exchange=exchange, observations=len(prior_volumes), required=VOLUME_MIN_PRIOR_SESSIONS)
    median_volume = median(prior_volumes)
    if median_volume <= 0:
        return _empty_volume("non_positive_median_volume", listing_symbol=symbol, listing_id=key_hint, exchange=exchange)
    previous_close = to_float(ordered[-2].get("close"))
    latest_close = to_float(latest.get("close"))
    if previous_close and latest_close and (latest_close / previous_close > 2.5 or latest_close / previous_close < 0.4):
        return _empty_volume("split_or_price_discontinuity_unverified", listing_symbol=symbol, listing_id=key_hint, exchange=exchange, latest_date=latest.get("date"))
    relative = float(latest["volume"]) / median_volume
    return {
        "available": True,
        "volume_spike": relative >= VOLUME_MULTIPLE,
        "relative_volume": round(relative, 6),
        "latest_volume": float(latest["volume"]),
        "median_volume": round(float(median_volume), 6),
        "observations": len(prior_volumes),
        "lookback_sessions": VOLUME_LOOKBACK_SESSIONS,
        "latest_date": latest.get("date"),
        "stale_days": stale_days,
        "listing_id": key_hint,
        "listing_symbol": symbol,
        "exchange": exchange,
        "source": latest.get("source") or "market_data",
        "missing_reason": None,
        "as_of": as_of_date.isoformat(),
    }


def news_signal_from_assessment(assessment: dict | None, *, as_of: str | None) -> dict:
    """Structured, point-in-time material-event signal from ``assess_news_evidence``."""
    as_of_date = parse_date(as_of) or datetime.now(UTC).date()
    empty = {
        "available": False,
        "verified_material": False,
        "unresolved_material": False,
        "thesis_changing": False,
        "recent_material_event": False,
        "recently_material_7d": False,
        "material_events": [],
        "evidence_ids": [],
        "provider_queried": False,
        "missing_reason": "no_news_evidence_assessment",
        "as_of": as_of_date.isoformat(),
        "window_days": NEWS_WINDOW_DAYS,
    }
    if not isinstance(assessment, dict) or not isinstance(assessment.get("events"), list):
        return empty
    dedup: dict[str, dict] = {}
    earliest = as_of_date - timedelta(days=NEWS_WINDOW_DAYS)
    for event in assessment.get("events") or []:
        if not isinstance(event, dict):
            continue
        if _text(event.get("relevance")).casefold() not in {"", "material"}:
            continue
        verification = _text(event.get("verdict")).casefold()
        if verification not in {"verified_event", "single_source", "conflicting"}:
            continue
        what_when = event.get("what_when") if isinstance(event.get("what_when"), dict) else {}
        enrichment = event.get("enrichment") if isinstance(event.get("enrichment"), dict) else {}
        when_text = _text(what_when.get("when")) or _text(enrichment.get("when_became_public"))
        if not when_text:
            sources = event.get("sources") if isinstance(event.get("sources"), list) else []
            when_text = next((_text(source.get("published")) for source in sources if isinstance(source, dict) and _text(source.get("published"))), "")
        event_date = parse_date(when_text)
        if event_date is None or event_date > as_of_date or event_date < earliest:
            continue
        level = _text(event.get("materiality_level")).casefold()
        estimated = enrichment.get("estimated_materiality") if isinstance(enrichment.get("estimated_materiality"), dict) else {}
        if not level:
            level = _text(estimated.get("level")).casefold()
        if level not in {"medium", "high", "unknown"}:
            continue
        key = _text(event.get("shared_event_key")) or _text(event.get("event_key")) or f"{event_date.isoformat()}:{_text(event.get('event_key'))}"
        row = {
            "event_key": _text(event.get("event_key")) or key,
            "shared_event_key": _text(event.get("shared_event_key")) or key,
            "verdict": verification,
            "materiality_level": level,
            "when": event_date.isoformat(),
            "thesis_changing": bool(event.get("thesis_changing") or enrichment.get("thesis_changing")),
            "evidence_ids": [str(value) for value in event.get("evidence_ids") or [] if _text(value)],
        }
        previous = dedup.get(key)
        if previous is None or (
            (row["verdict"] == "verified_event", row["materiality_level"] == "high", row["when"])
            > (previous["verdict"] == "verified_event", previous["materiality_level"] == "high", previous["when"])
        ):
            dedup[key] = row
    events = sorted(dedup.values(), key=lambda row: (row["when"], row["event_key"]), reverse=True)
    verified = [row for row in events if row["verdict"] == "verified_event"]
    unresolved = [row for row in events if row["verdict"] in {"single_source", "conflicting"}]
    recent_cutoff = (as_of_date - timedelta(days=NEWS_RECENT_DAYS)).isoformat()
    evidence_ids = sorted({value for row in events for value in row["evidence_ids"]})
    return {
        **empty,
        "available": True,
        "verified_material": bool(verified),
        "unresolved_material": bool(unresolved),
        "thesis_changing": any(row["thesis_changing"] for row in events),
        "recent_material_event": bool(verified or unresolved),
        "recently_material_7d": any(row["when"] >= recent_cutoff for row in events),
        "material_events": events[:12],
        "evidence_ids": evidence_ids,
        "provider_queried": True,
        "missing_reason": None,
    }


def news_signal_from_cached_events(
    events: list[dict] | None,
    *,
    document: dict,
    as_of: str | None,
    thesis_changes: list[dict] | None = None,
) -> dict:
    """Convert cached canonical events into the shared news-assessment signal.

    Reuses the production event verification/relevance evaluators; canonical events
    retained in the events cache are not silently discarded when the acquisition cache
    is absent or empty.
    """
    from ..analysis.event_intelligence import assess_event_relevance, company_context, verify_event

    if not isinstance(events, list):
        return news_signal_from_assessment(None, as_of=as_of)
    context = company_context(document)
    thesis_ids = {
        str(row.get("event_id") or row.get("event_key") or row.get("canonical_event_id"))
        for row in thesis_changes or []
        if isinstance(row, dict) and (row.get("event_id") or row.get("event_key") or row.get("canonical_event_id"))
    }
    verdict_by_status = {
        "verified_primary": "verified_event",
        "verified_primary_and_corroborated": "verified_event",
        "corroborated_independent_reporting": "verified_event",
        "single_source": "single_source",
        "conflicting_or_contested": "conflicting",
    }
    converted: list[dict] = []
    for event in events:
        if not isinstance(event, dict):
            continue
        event_id = _text(event.get("canonical_event_id") or event.get("event_id") or event.get("claim_id"))
        if not event_id:
            continue
        try:
            verification = verify_event(event, as_of=as_of)
            relevance = assess_event_relevance(event, context)
        except (KeyError, TypeError, ValueError):
            continue
        verdict = verdict_by_status.get(_text(verification.get("verification_status")))
        level = _text(relevance.get("level"))
        if not verdict or level not in {"", "material"}:
            continue
        when_text = _text(event.get("announcement_date") or event.get("publication_date") or event.get("first_known_at"))
        if not when_text:
            claims = event.get("claims") if isinstance(event.get("claims"), list) else []
            when_text = next(
                (_text(claim.get("published_at") or claim.get("discovered_at")) for claim in claims if isinstance(claim, dict) and _text(claim.get("published_at") or claim.get("discovered_at"))),
                "",
            )
        evidence_ids = [
            str(value)
            for claim in (event.get("claims") or [])
            if isinstance(claim, dict)
            for value in (claim.get("url"), claim.get("document_id"))
            if _text(value)
        ]
        converted.append(
            {
                "event_key": event_id,
                "shared_event_key": _text(event.get("event_family_id")) or event_id,
                "relevance": level or "material",
                "verdict": verdict,
                "materiality_level": "high" if verdict == "verified_event" else "medium",
                "what_when": {"when": when_text},
                "thesis_changing": bool(event.get("thesis_changing") or event_id in thesis_ids),
                "evidence_ids": sorted(set(evidence_ids)),
            }
        )
    return news_signal_from_assessment({"events": converted}, as_of=as_of)


def prescan_news_signal(
    issuer: dict,
    *,
    as_of: str,
    http,
    event_cache_dir: str | Path,
) -> dict:
    """Bounded one-issuer acquisition reusing the shared live event bundle pipeline."""
    from ..analysis.event_intelligence import build_research_agenda, company_context
    from ..analysis.news import assess_news_evidence
    from ..analysis.news_events import acquire_live_event_bundle, event_document_for_issuer

    ticker = _text(issuer.get("canonical_ticker") or issuer.get("ticker") or issuer.get("issuer_id"))
    if not ticker:
        return news_signal_from_assessment(None, as_of=as_of)
    document = event_document_for_issuer(issuer, ticker=ticker, as_of=as_of)
    context = company_context(document)
    context.setdefault("company_id", document["identity"].get("company_id"))
    agenda = build_research_agenda(context, depth="standard", max_questions=8)
    queries = [q["query"] for q in agenda.get("questions") or [] if isinstance(q, dict) and _text(q.get("query"))][:4]
    bundle = acquire_live_event_bundle(
        ticker=ticker,
        queries=queries,
        cache_dir=Path(event_cache_dir),
        as_of=as_of,
        document=document,
        http=http,
    )
    documents = bundle.get("items") if isinstance(bundle.get("items"), list) else bundle.get("documents") if isinstance(bundle.get("documents"), list) else []
    assessment = assess_news_evidence(items=documents, identity=document["identity"], as_of=as_of)
    signal = news_signal_from_assessment(assessment, as_of=as_of)
    summary = bundle.get("summary") if isinstance(bundle.get("summary"), dict) else {}
    signal["provider_queried"] = bool(summary.get("providers_attempted")) or bool(bundle.get("results"))
    signal["acquisition_summary"] = {
        key: summary.get(key)
        for key in ("providers_attempted", "providers_operational", "provider_errors", "unique_items", "http_attempts", "http_successes")
        if key in summary
    }
    if signal["provider_queried"] and not signal["available"]:
        signal["available"] = True
        signal["missing_reason"] = None
    if not documents and not signal["provider_queried"]:
        signal["missing_reason"] = "news_scan_no_acquired_items"
    return signal


def collect_priority_context(
    issuers: list[dict],
    *,
    market_data: dict | None,
    as_of: str | None,
    cache_root: str | Path,
    analyses_dir: str | Path,
    existing_context: dict | None = None,
    http=None,
    offline: bool = True,
    estimate_only: bool = False,
    depth_mode: str = "auto",
    event_cache_dir: str | Path | None = None,
    include_news: bool = True,
    include_events: bool = True,
    max_event_scan: int = 5,
    scan_cursor: int = 0,
    analysis_library=None,
) -> tuple[dict, int]:
    """Assemble volume + cached news signals and an optional bounded auto-run scan."""
    from ..analysis.news import assess_news_evidence
    from ..analysis.news_events import DEFAULT_EVENT_CACHE_DIR, event_document_for_issuer, load_cached_event_bundle
    from ..redflags.portfolio_service import _AnalysisLibrary

    context = dict(existing_context or {})
    volume_by = dict(context.get("volume_by_issuer") or context.get("volume_signals_by_issuer") or {})
    news_by = dict(context.get("news_by_issuer") or context.get("news_signals_by_issuer") or {})
    event_root = Path(event_cache_dir) if event_cache_dir else Path(DEFAULT_EVENT_CACHE_DIR)
    library = analysis_library if analysis_library is not None else _AnalysisLibrary(Path(analyses_dir), cache_root=Path(cache_root))
    as_of_date = parse_date(as_of) or datetime.now(UTC).date()
    lookup_as_of = datetime(as_of_date.year, as_of_date.month, as_of_date.day, tzinfo=UTC)
    eligible = [issuer for issuer in issuers if isinstance(issuer, dict) and issuer.get("research_eligible", True) is not False]
    for issuer in eligible:
        key = _text(issuer.get("issuer_id") or issuer.get("ticker"))
        alias_keys = {key, _text(issuer.get("issuer_id")), _text(issuer.get("ticker")), _text(issuer.get("symbol")), _text(issuer.get("canonical_ticker"))}
        alias_keys.discard("")
        if not key:
            continue
        existing_volume = next((volume_by[item] for item in alias_keys if isinstance(volume_by.get(item), dict)), None)
        if existing_volume is None:
            volume_by[key] = volume_signal(market_data, issuer, as_of=as_of)
        else:
            volume_by[key] = existing_volume
        existing_news = next((news_by[item] for item in alias_keys if isinstance(news_by.get(item), dict)), None)
        if existing_news is not None:
            news_by[key] = existing_news
            continue
        lookup = library.lookup(issuer, as_of_dt=lookup_as_of)
        analysis = lookup.get("analysis") if isinstance(lookup, dict) else None
        assessment = analysis.get("news_evidence_assessment") if isinstance(analysis, dict) else None
        if isinstance(assessment, dict):
            news_by[key] = {**news_signal_from_assessment(assessment, as_of=as_of), "source": "cached_analysis"}
            continue
        # Reuse the shared portfolio news/event refresh cache before any bounded online scan.
        ticker = _text(issuer.get("canonical_ticker") or issuer.get("ticker") or issuer.get("symbol"))
        bundle = load_cached_event_bundle(ticker, event_root) if ticker else None
        bundle_as_of = parse_date((bundle or {}).get("as_of"))
        if bundle is not None and not (bundle_as_of and as_of_date and bundle_as_of > as_of_date):
            document = event_document_for_issuer(issuer, ticker=ticker, as_of=_text(as_of) or as_of_date.isoformat())
            documents = bundle.get("documents") if isinstance(bundle.get("documents"), list) else []
            if documents:
                assessment = assess_news_evidence(items=documents, identity=document["identity"], as_of=as_of)
                signal = news_signal_from_assessment(assessment, as_of=as_of)
                signal.update({"source": "cached_event_bundle", "provider_queried": True, "missing_reason": None})
            elif bundle.get("events") is not None:
                signal = news_signal_from_cached_events(
                    bundle.get("events"),
                    document=document,
                    as_of=as_of,
                    thesis_changes=bundle.get("thesis_changes"),
                )
                signal.update({"source": "cached_event_bundle", "provider_queried": True, "missing_reason": None})
            else:
                signal = news_signal_from_assessment({"events": []}, as_of=as_of)
                acquisition = bundle.get("source_acquisition") if isinstance(bundle.get("source_acquisition"), dict) else {}
                queried = bool((acquisition.get("summary") or {}).get("providers_attempted")) or bool(acquisition.get("results"))
                signal.update({"source": "cached_event_bundle", "provider_queried": queried, "missing_reason": None if queried else "cached_events_only_assessment_unavailable"})
            news_by[key] = signal

    normalized_mode = _text(depth_mode).casefold()
    auto_online = bool(
        http is not None
        and not offline
        and not estimate_only
        and (include_news or include_events)
        and normalized_mode in {"auto", "adaptive"}
        and max_event_scan > 0
    )
    cursor_out = int(scan_cursor or 0)
    if auto_online:
        candidates = [
            issuer for issuer in eligible
            if not isinstance(news_by.get(_text(issuer.get("issuer_id") or issuer.get("ticker"))), dict)
            or not news_by.get(_text(issuer.get("issuer_id") or issuer.get("ticker")), {}).get("provider_queried")
        ]
        candidates.sort(key=lambda row: _text(row.get("issuer_id") or row.get("ticker")))
        if candidates:
            root = event_root
            start = cursor_out % len(candidates)
            rotated = candidates[start:] + candidates[:start]
            scanned = rotated[: max(0, min(int(max_event_scan), len(rotated)))]
            for posed_index, issuer in enumerate(scanned):
                key = _text(issuer.get("issuer_id") or issuer.get("ticker"))
                if not key:
                    continue
                try:
                    news_by[key] = {**prescan_news_signal(issuer, as_of=_text(as_of) or datetime.now(UTC).date().isoformat(), http=http, event_cache_dir=root), "source": "bounded_event_prescan"}
                except Exception as exc:  # per-issuer failure isolation; never assume absence
                    news_by[key] = {
                        **news_signal_from_assessment(None, as_of=as_of),
                        "missing_reason": f"event_prescan_failed:{type(exc).__name__}",
                        "source": "bounded_event_prescan",
                    }
                if posed_index == len(scanned) - 1:
                    cursor_out = (start + posed_index + 1) % len(candidates)
            if len(scanned) == len(candidates):
                cursor_out = 0
    context["volume_by_issuer"] = volume_by
    context["news_by_issuer"] = news_by
    return context, cursor_out


__all__ = [
    "NEWS_RECENT_DAYS",
    "NEWS_WINDOW_DAYS",
    "VOLUME_MAX_STALE_DAYS",
    "VOLUME_MIN_PRIOR_SESSIONS",
    "VOLUME_MULTIPLE",
    "collect_priority_context",
    "news_signal_from_assessment",
    "news_signal_from_cached_events",
    "prescan_news_signal",
    "volume_signal",
]
