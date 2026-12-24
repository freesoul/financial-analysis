"""Milestone 7.2E — operational portfolio red-flag reporting.

This service reads a computed portfolio, resolves one research identity per company
(merging broker accounts and listings so exposure is never double counted), reuses
cached company analyses instead of investigating the same issuer twice, runs the
existing red-flag pipeline and aggregates the result with
:func:`invest.redflags.integration.portfolio_red_flag_summary`.

Privacy: the full report contains portfolio NAV values and must stay in the private
report directory (``.cache/redflags/portfolio`` by default).  :func:`public_report`
produces the sanitized view used for console output; it removes portfolio amounts while
keeping company-level findings, coverage and research evidence.
"""
# pylint: disable=missing-function-docstring, too-many-arguments, too-many-locals, too-many-branches, too-many-statements, too-many-instance-attributes, too-many-positional-arguments, too-many-lines, broad-exception-caught, line-too-long, import-outside-toplevel, protected-access

from __future__ import annotations

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from pathlib import Path

from ..reporting.render import report_to_json
from ..valuation.workbook import write_xlsx
from .context_builder import _apply_governance_block, _fetch_governance, build_payload_from_analysis
from .coverage import CATEGORY_LABELS, FULLY_ASSESSED, PARTIALLY_ASSESSED
from .engine import summarise
from .integration import consequence_model, issuer_assessment, portfolio_red_flag_summary
from .models import ClaimCategory, Confidence, EligibilityEffect, Finding, Materiality, Severity, Status
from .research_eligibility import classify_research_eligibility, research_funnel
from .service import run_red_flags
from .thesis import thesis_finding, thesis_history
from .thesis_automation import auto_create_and_assess

DEFAULT_ANALYSES_DIR = Path(".cache/reports/research")
DEFAULT_CACHE_DIR = Path(".cache/invest/analyze")
DEFAULT_THESIS_FILE = Path(".cache/redflags/thesis.json")
DEFAULT_OUT_DIR = Path(".cache/redflags/portfolio")

_FUND_ASSET_CLASSES = frozenset({"fund", "etf", "etc", "etn", "mutual_fund", "mutual fund", "money_market", "money market"})
_FUND_INSTRUMENT_TYPES = frozenset({"etf", "fund", "mutual fund", "mutualfund", "etc", "etn", "unit investment trust", "closed end fund", "money market fund"})
_FUND_NAME_PATTERN = re.compile(r"\b(?:etf|ucits|fund|funds|spdr|ishares|xtrackers|vanguard|wisdomtree|amundi|lyxor|invesco)\b", re.IGNORECASE)
_LEGAL_SUFFIXES = frozenset(
    {
        "ab",
        "ag",
        "asa",
        "co",
        "company",
        "corp",
        "corporation",
        "group",
        "groupe",
        "holding",
        "holdings",
        "inc",
        "incorporated",
        "kk",
        "limited",
        "ltd",
        "nv",
        "oyj",
        "plc",
        "sa",
        "se",
        "spa",
    }
)
_SHARE_CLASS_PATTERN = re.compile(r"\b(?:class|cl|series)\s+[a-z0-9]+\b", re.IGNORECASE)
_ADR_PATTERN = re.compile(r"\b(?:adr|ads|gdr)\b", re.IGNORECASE)

# Portfolio amounts and balances are removed from the sanitized console view.
_PRIVATE_FIELDS = frozenset(
    {
        "affected_nav",
        "affected_nav_fraction",
        "affected_research_eligible_fraction",
        "affected_research_eligible_nav",
        "assessed_nav",
        "assessed_nav_fraction",
        "cost_basis_base",
        "covered_nav",
        "market_value_base",
        "market_value_local",
        "nav",
        "non_research_eligible_nav",
        "quantity",
        "research_coverage",
        "research_eligible_nav",
        "total_nav",
        "unassessed_nav",
        "unrealized_pnl_base",
    }
)


# --------------------------------------------------------------------------------------
# small value / identity helpers
# --------------------------------------------------------------------------------------


def _num(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number


def _text(value) -> str:
    return str(value or "").strip()


def _enum_value(value):
    return getattr(value, "value", value)


def _date_text(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        return text[:10]
    return text or None


def _as_datetime(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime(value.year, value.month, value.day, tzinfo=UTC)
    else:
        text = str(value).strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _normalise_name(value) -> str:
    text = _text(value).lower().replace("&", " and ").replace("'", "").replace("\u2019", "")
    text = re.sub(r"\.com\b", "", text)
    text = _SHARE_CLASS_PATTERN.sub(" ", text)
    text = _ADR_PATTERN.sub(" ", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    words = text.split()
    while len(words) > 1 and words[-1] in _LEGAL_SUFFIXES:
        words.pop()
    return " ".join(words)


def _normalise_symbol(value) -> str:
    return re.sub(r"[^A-Z0-9]", "", _text(value).upper())


def _symbol_quality(value: str) -> tuple[int, int, str]:
    return (0 if re.fullmatch(r"[A-Za-z0-9.\-]{1,15}", value) else 1, len(value), value.upper())


def _is_fund_like(position: dict, asset_class: str) -> bool:
    if asset_class in _FUND_ASSET_CLASSES:
        return True
    instrument_type = _text(position.get("instrument_type")).casefold().replace("_", " ")
    if instrument_type in _FUND_INSTRUMENT_TYPES:
        return True
    classification = position.get("classification") or {}
    if _text(classification.get("fund_structure")).casefold() in {"etf", "etc", "fund"}:
        return True
    return bool(_FUND_NAME_PATTERN.search(_text(position.get("name"))))


def _research_eligible(position: dict, asset_class: str, fund_like: bool) -> bool:
    """Market-aware research eligibility (replaces the equity-only default).

    Delegates to the authoritative classifier so REITs, banks, insurers, ADRs and broker
    ``other/real_asset`` operating companies are eligible, while funds/ETC/cash/crypto/restricted
    are not. An explicit ``research_eligible`` flag still wins.
    """
    explicit = position.get("research_eligible")
    if explicit is not None and not fund_like:
        return bool(explicit)
    verdict = classify_research_eligibility(position)
    return bool(verdict["research_eligible"]) and not fund_like


def _position_aliases(position: dict, eligible: bool, asset_class: str, index: int) -> set[str]:
    scope = "research" if eligible else f"nonresearch:{asset_class or 'other'}"
    aliases: set[str] = set()
    issuer_id = _text(position.get("issuer_id"))
    if issuer_id:
        aliases.add(f"{scope}:issuer:{issuer_id.casefold()}")
    for raw in (
        position.get("isin"),
        (position.get("classification") or {}).get("isin"),
        (position.get("instrument") or {}).get("isin"),
    ):
        isin = _text(raw).upper()
        if isin:
            aliases.add(f"{scope}:isin:{isin}")
    for raw in (position.get("name"), position.get("issuer_name")):
        name = _normalise_name(raw)
        if name:
            aliases.add(f"{scope}:name:{name}")
    for raw in (position.get("symbol"), position.get("ticker")):
        symbol = _normalise_symbol(raw)
        if symbol:
            aliases.add(f"{scope}:symbol:{symbol}")
            raw_symbol = _text(raw)
            if "." in raw_symbol:
                base = _normalise_symbol(raw_symbol.split(".", 1)[0])
                if base:
                    aliases.add(f"{scope}:symbol:{base}")
    if not aliases:
        fallback = _text(position.get("instrument_id")) or _text(position.get("lot_id")) or str(index)
        aliases.add(f"{scope}:instrument:{fallback}")
    return aliases


def _union_groups(alias_sets: list[set[str]]) -> list[list[int]]:
    parent = list(range(len(alias_sets)))

    def find(node: int) -> int:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    def union(left: int, right: int) -> None:
        left_root, right_root = find(left), find(right)
        if left_root != right_root:
            parent[right_root] = left_root

    known: dict[str, int] = {}
    for index, aliases in enumerate(alias_sets):
        for alias in aliases:
            if alias in known:
                union(index, known[alias])
            else:
                known[alias] = index
    groups: dict[int, list[int]] = {}
    for index in range(len(alias_sets)):
        groups.setdefault(find(index), []).append(index)
    return list(groups.values())


def _merge_positions(items: list[tuple[dict, bool, str, bool, set[str]]], ordinal: int) -> dict:
    positions = [item[0] for item in items]
    eligible = bool(items[0][1])
    asset_classes = [item[2] for item in items]
    fund_like = any(item[3] for item in items)
    nav = 0.0
    value_missing = False
    for position in positions:
        value = _num(position.get("market_value_base"))
        if value is None:
            value_missing = True
        else:
            nav += value
    issuer_ids = [_text(position.get("issuer_id")) for position in positions if _text(position.get("issuer_id"))]
    symbols = [_text(position.get("symbol") or position.get("ticker")) for position in positions if _text(position.get("symbol") or position.get("ticker"))]
    names = [_text(position.get("name")) or _text(position.get("issuer_name")) for position in positions if _text(position.get("name")) or _text(position.get("issuer_name"))]
    issuer_names = [_text(position.get("issuer_name")) for position in positions if _text(position.get("issuer_name"))]
    ticker = min(symbols, key=_symbol_quality) if symbols else ""
    issuer_id = issuer_ids[0] if issuer_ids else (ticker or (max(names, key=len) if names else f"unidentified-{ordinal}"))
    name = max(names, key=len) if names else (ticker or issuer_id)
    isin = next((_text(position.get("isin")).upper() for position in positions if _text(position.get("isin"))), None)
    sector = next((_text(position.get("sector")) for position in positions if _text(position.get("sector"))), None)
    exchange = next((_text(position.get("exchange")) for position in positions if _text(position.get("exchange"))), None)
    accounts = {_text(position.get("account_id")) for position in positions if _text(position.get("account_id"))}
    return {
        "issuer_id": issuer_id,
        "ticker": ticker or issuer_id,
        "symbol": ticker or issuer_id,
        "name": name,
        "issuer_name": max(issuer_names, key=len) if issuer_names else name,
        "asset_class": "equity" if eligible else next((value for value in asset_classes if value), "other"),
        "research_eligible": eligible,
        "fund_like": fund_like,
        "nav": round(nav, 2),
        "market_value_base": round(nav, 2),
        "value_missing": value_missing,
        "isin": isin,
        "sector": sector,
        "exchange": exchange,
        "position_count": len(positions),
        "account_count": len(accounts),
    }


def _cash_position(portfolio: dict) -> dict | None:
    rows = [row for row in (portfolio.get("cash_positions") or []) if isinstance(row, dict)]
    total = _num((portfolio.get("totals") or {}).get("total_cash"))
    value_missing = False
    if total is None:
        total = 0.0
        for row in rows:
            parts = [_num(row.get("settled_base")), _num(row.get("unsettled_base")), _num(row.get("unclassified_base"))]
            if any(part is None for part in parts):
                value_missing = True
            total += sum(part for part in parts if part is not None)
    if not rows and not total:
        return None
    accounts = {_text(row.get("account_id")) for row in rows if _text(row.get("account_id"))}
    return {
        "issuer_id": "CASH",
        "ticker": "CASH",
        "symbol": "CASH",
        "name": "Cash",
        "issuer_name": "Cash",
        "asset_class": "cash",
        "research_eligible": False,
        "fund_like": False,
        "nav": round(total or 0.0, 2),
        "market_value_base": round(total or 0.0, 2),
        "value_missing": value_missing,
        "isin": None,
        "sector": None,
        "exchange": None,
        "position_count": len(rows) or (1 if total else 0),
        "account_count": len(accounts),
    }


def _identity_key(position: dict) -> str:
    for field in ("issuer_id", "symbol", "name"):
        value = _text(position.get(field))
        if value:
            return value.casefold()
    return ""


def _research_exempt_issuers(portfolio: dict) -> set[str]:
    """Honour a sync-provided research-eligibility override.

    Some brokers classify exchange-traded funds, notes and commodity trusts as ``equity`` with
    no usable name, so a symbol cannot be told apart from an operating company. The latest
    sync may attach ``research_eligible`` or ``exempt_issuers`` metadata; when present it
    decides eligibility rather than guessing from the asset class. Unresolvable securities are
    excluded from *research-eligible* NAV and reported as a limitation, never researched as a
    company.
    """
    exempt: set[str] = set()
    rows = portfolio.get("exempt_issuers") or (portfolio.get("classification") or {}).get("exempt_issuers") or []
    for row in rows:
        key = _text(row if isinstance(row, str) else row.get("symbol") or row.get("identifier") or "")
        if key:
            exempt.add(key.casefold())
    for position in portfolio.get("positions") or []:
        if not isinstance(position, dict) or position.get("research_eligible") is not False:
            continue
        if _text(position.get("asset_class")).casefold() != "equity":
            continue
        key = _identity_key(position)
        if key:
            exempt.add(key)
    return exempt


def resolve_positions(portfolio: dict) -> list[dict]:
    """Resolve unique companies from a computed portfolio.

    Positions are grouped by normalized issuer identity (``issuer_id``, ISIN, name and
    symbol aliases).  Broker accounts and listings of the same company are merged so
    their base-currency values are summed once.  Funds/ETFs, cash, crypto, commodities
    and other non-company positions are kept in the totals but flagged as not
    research-eligible; a fund is never merged into a company even when its name matches
    an underlying holding.
    """
    positions = [position for position in (portfolio.get("positions") or []) if isinstance(position, dict)]
    prepared: list[tuple[dict, bool, str, bool, set[str]]] = []
    exempt = _research_exempt_issuers(portfolio)
    for index, position in enumerate(positions):
        asset_class = _text(position.get("asset_class")).casefold() or "other"
        fund_like = _is_fund_like(position, asset_class) or _identity_key(position) in exempt
        eligible = _research_eligible(position, asset_class, fund_like)
        prepared.append((position, eligible, asset_class, fund_like, _position_aliases(position, eligible, asset_class, index)))
    groups = _union_groups([item[4] for item in prepared])
    resolved = [_merge_positions([prepared[index] for index in members], ordinal) for ordinal, members in enumerate(groups, start=1)]
    cash = _cash_position(portfolio)
    if cash is not None:
        resolved.append(cash)
    resolved.sort(key=lambda row: (-float(row.get("nav") or 0.0), row.get("issuer_id") or ""))
    return resolved


# --------------------------------------------------------------------------------------
# cached company-analysis reuse
# --------------------------------------------------------------------------------------


def _load_analysis_file(path: Path) -> dict | None:
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(document, dict) and ("financial_package" in document or "company_inputs" in document):
        return document
    return None


def _analysis_lookup_keys(document: dict, path: Path) -> set[tuple[str, str]]:
    keys: set[tuple[str, str]] = set()

    def add_symbol(value) -> None:
        symbol = _normalise_symbol(value)
        if symbol:
            keys.add(("symbol", symbol))

    def add_name(value) -> None:
        name = _normalise_name(value)
        if name:
            keys.add(("name", name))

    identity = document.get("identity") or {}
    profile = document.get("profile") or {}
    market = document.get("market") or {}
    research = document.get("research") or {}
    for value in (document.get("ticker"), identity.get("ticker"), profile.get("ticker")):
        add_symbol(value)
    for value in (document.get("company_name"), identity.get("name"), profile.get("name"), research.get("company_name")):
        add_name(value)
    for value in (identity.get("isin"), market.get("isin"), profile.get("isin")):
        isin = _text(value).upper()
        if isin:
            keys.add(("isin", isin))
    add_symbol(path.stem)
    return keys


def _issuer_lookup_keys(issuer: dict) -> list[tuple[str, str]]:
    keys: list[tuple[str, str]] = []
    for value in (issuer.get("ticker"), issuer.get("symbol"), issuer.get("issuer_id")):
        symbol = _normalise_symbol(value)
        if symbol:
            keys.append(("symbol", symbol))
    isin = _text(issuer.get("isin")).upper()
    if isin:
        keys.append(("isin", isin))
    for value in (issuer.get("name"), issuer.get("issuer_name")):
        name = _normalise_name(value)
        if name:
            keys.append(("name", name))
    return list(dict.fromkeys(keys))


class _AnalysisLibrary:
    """Lazy reader over explicitly exported company analyses (``<ticker>.json``)."""

    def __init__(self, root: Path | None) -> None:
        self.root = Path(root) if root else None
        self._files = sorted(self.root.glob("*.json")) if self.root and self.root.is_dir() else []
        self._loaded: dict[Path, dict | None] = {}
        self._lock = threading.Lock()
        self._index: dict[tuple[str, str], Path] | None = None

    def _load(self, path: Path) -> dict | None:
        with self._lock:
            if path in self._loaded:
                return self._loaded[path]
        document = _load_analysis_file(path)
        with self._lock:
            self._loaded[path] = document
        return document

    def get(self, issuer: dict) -> tuple[dict | None, Path | None]:
        root = self.root
        if root is not None:
            for raw in (issuer.get("ticker"), issuer.get("symbol"), issuer.get("issuer_id"), issuer.get("isin")):
                key = _text(raw)
                if not key:
                    continue
                for path in (root / f"{key}.json", root / f"{key.casefold()}.json", root / key.casefold() / "analysis.json", root / f"{key.casefold()}_analysis.json"):
                    if path.is_file():
                        document = self._load(path)
                        if document is not None:
                            return document, path
        index = self._build_index()
        for key in _issuer_lookup_keys(issuer):
            path = index.get(key)
            if path is not None:
                document = self._load(path)
                if document is not None:
                    return document, path
        return None, None

    def _build_index(self) -> dict[tuple[str, str], Path]:
        if self._index is not None:
            return self._index
        index: dict[tuple[str, str], Path] = {}
        for path in self._files:
            document = self._load(path)
            if document is None:
                continue
            for key in _analysis_lookup_keys(document, path):
                index.setdefault(key, path)
        with self._lock:
            if self._index is None:
                self._index = index
        return self._index


def _analysis_from_cache_root(cache_root: Path | None, ticker: str) -> tuple[dict | None, Path | None]:
    if cache_root is None or not ticker:
        return None, None
    root = Path(cache_root)
    candidates = (root / ticker.casefold() / "analysis.json", root / f"{ticker.casefold()}_analysis.json")
    for path in candidates:
        if path.is_file():
            document = _load_analysis_file(path)
            if document is not None:
                return document, path
    return None, None


def _analysis_is_current(analysis: dict, as_of_dt: datetime | None) -> bool:
    if as_of_dt is None:
        return True
    analysis_as_of = _as_datetime(analysis.get("as_of") or analysis.get("point_in_time"))
    if analysis_as_of is None:
        return True
    return analysis_as_of <= as_of_dt


def _looks_like_ticker(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.\-]{0,14}", _text(value)))


def _governance_block(issuer: dict, analysis: dict, cache_root: Path, as_of_text: str, skip_governance: bool, offline: bool) -> dict | None:
    if skip_governance or offline:
        return None
    ticker = _text(analysis.get("ticker") or issuer.get("ticker") or issuer.get("issuer_id"))
    if not ticker:
        return None
    target = Path(cache_root) / ticker.casefold()
    target.mkdir(parents=True, exist_ok=True)
    try:
        from .governance_fetch import acquire_governance

        return _fetch_governance(acquire_governance, analysis, target, as_of_text)
    except Exception as exc:  # pragma: no cover - defensive around optional network acquisition
        return {"limitations": [f"governance acquisition unavailable: {type(exc).__name__}: {exc}"]}


def _join_note(note: str, limitation: str | None) -> str:
    return f"{note} {limitation}" if limitation else note


def _issuer_http(cache_root: Path):
    from ..config import load_dotenv, sec_user_agent
    from ..data.http import CachedHttpClient

    load_dotenv()
    target = Path(cache_root) / "_sec_acq"
    target.mkdir(parents=True, exist_ok=True)
    return CachedHttpClient(cache_dir=target, user_agent=sec_user_agent(), min_interval_seconds=0.12)


def identification_http(cache_root: Path):
    """A resolver-specific HTTP client tuned for bulk identification.

    Identification fans out one Finnhub ``/search`` per issuer; a short burst can return HTTP 429,
    and the default circuit breaker opens after five failures and then rejects the rest of the
    batch. This client raises the breaker threshold and paces Finnhub so a 429 on one issuer never
    blocks the others (each issuer is independent and its negative/transient outcome is TTL-cached).
    """
    from dataclasses import replace

    from ..config import load_dotenv, sec_user_agent
    from ..data.http import CachedHttpClient
    from ..data.policies import get_policy

    load_dotenv()
    target = Path(cache_root) / "_identity"
    target.mkdir(parents=True, exist_ok=True)
    overrides = {
        "finnhub": replace(get_policy("finnhub"), circuit_failure_threshold=200, circuit_cooldown_seconds=5.0, min_interval_seconds=1.05, requests_per_minute=50, daily_quota=4800),
        "openfigi": replace(get_policy("openfigi"), circuit_failure_threshold=200, min_interval_seconds=0.25),
        "fmp": replace(get_policy("fmp"), circuit_failure_threshold=200),
        "sec": replace(get_policy("sec"), min_interval_seconds=0.12),
    }
    return CachedHttpClient(cache_dir=target, user_agent=sec_user_agent(), policies=overrides, min_interval_seconds=None)


def _acquire_one(
    issuer: dict,
    *,
    library: _AnalysisLibrary,
    cache_root: Path,
    as_of_dt: datetime | None,
    as_of_text: str,
    offline: bool,
    ai_client,
    budget_eur: float,
    skip_governance: bool,
    resolve_ticker=None,
    issuer_resolver=None,
) -> dict:
    analysis, source = library.get(issuer)
    ticker = _text(issuer.get("ticker") or issuer.get("issuer_id") or issuer.get("name"))
    if resolve_ticker is not None and ticker and not issuer.get("ticker"):
        resolved = resolve_ticker(ticker)
        if resolved:
            ticker = resolved
    if analysis is None:
        analysis, cached_path = _analysis_from_cache_root(cache_root, ticker)
        if analysis is not None:
            source = cached_path
    limitation = None
    if analysis is not None and _analysis_is_current(analysis, as_of_dt):
        governance = _governance_block(issuer, analysis, cache_root, as_of_text, skip_governance, offline)
        return {"analysis": analysis, "source": str(source) if source else None, "auto_analyzed": False, "governance": governance, "limitation": None}
    if analysis is not None:
        limitation = f"cached analysis dated {analysis.get('as_of')} is later than the requested as-of {as_of_text}; point-in-time reuse refused."
        analysis = None
    if offline:
        note = "offline mode: no current cached company analysis was available."
        return {"analysis": None, "source": None, "auto_analyzed": False, "governance": None, "limitation": f"{note} {limitation}" if limitation else note}

    primary_ticker = ticker if _looks_like_ticker(ticker) else None
    errors: list[str] = []

    # 1. Statements-only acquisition first: it is keyless (SEC 10-K/20-F), works for foreign
    #    private issuers and broker "other/real_asset" companies, needs no valuation, and is
    #    resilient to a rate-limited FMP/EODHD. A company with valid statements gets all
    #    applicable deterministic diagnostics (partial reuse).
    if issuer_resolver is not None:
        resolved = issuer_resolver.resolve(
            issuer.get("issuer_id") or ticker,
            name=issuer.get("name"),
            symbol=issuer.get("ticker") or (primary_ticker or ticker),
            isin=issuer.get("isin"),
            exchange=issuer.get("exchange"),
        )
        if resolved.get("resolved") and resolved.get("cik"):
            from .international_acquisition import acquire_statements_only

            acq_ticker = resolved.get("ticker") or primary_ticker or ticker
            acq = acquire_statements_only(
                acq_ticker,
                cik=resolved["cik"],
                identity_name=resolved.get("name") or issuer.get("name") or ticker,
                http=_issuer_http(cache_root),
                as_of=as_of_dt,
                cache_root=Path(cache_root) / acq_ticker.casefold(),
            )
            if acq.get("analysis"):
                note = f"statements-only acquisition ({resolved.get('source')}); deterministic financial diagnostics; valuation/peers/governance not acquired."
                return {"analysis": acq["analysis"], "source": acq.get("source"), "auto_analyzed": True, "governance": None, "ticker": acq_ticker, "limitation": _join_note(note, limitation)}
            errors.append(f"statements-only: {acq.get('error')}")
        else:
            errors.append("identifier not resolved to a verified SEC filer")

    # 2. Full unified analysis (adds valuation/peers/governance when an SEC ticker is usable).
    if primary_ticker:
        try:
            from ..analysis.orchestrator import analyze_ticker

            target = Path(cache_root) / primary_ticker.casefold()
            target.mkdir(parents=True, exist_ok=True)
            analysis = analyze_ticker(primary_ticker.upper(), as_of=as_of_dt, cache_dir=target, ai_client=ai_client, budget_eur=float(budget_eur or 0.0))
            governance = _governance_block(issuer, analysis, cache_root, as_of_text, skip_governance, offline)
            return {"analysis": analysis, "source": "live_analysis", "auto_analyzed": True, "governance": governance, "ticker": primary_ticker.upper(), "limitation": limitation}
        except Exception as exc:  # pylint: disable=broad-except
            errors.append(f"{type(exc).__name__}: {exc}")
    else:
        errors.append(f"no SEC-usable ticker for '{issuer.get('issuer_id')}'")
    note = "automatic acquisition failed (" + "; ".join(errors) + "); issuer is unassessed, not healthy."
    return {"analysis": None, "source": None, "auto_analyzed": False, "governance": None, "limitation": f"{note} {limitation}" if limitation else note}


def _acquire_analyses(
    issuers: list[dict],
    *,
    analyses_dir: Path,
    cache_root: Path,
    as_of_text: str,
    offline: bool,
    ai_client,
    budget_eur: float,
    skip_governance: bool,
    max_workers: int,
    resolve_ticker=None,
    issuer_resolver=None,
) -> dict[str, dict]:
    library = _AnalysisLibrary(analyses_dir)
    as_of_dt = _as_datetime(as_of_text)

    def acquire(issuer: dict) -> dict:
        return _acquire_one(
            issuer,
            library=library,
            cache_root=cache_root,
            as_of_dt=as_of_dt,
            as_of_text=as_of_text,
            offline=offline,
            ai_client=ai_client,
            budget_eur=budget_eur,
            skip_governance=skip_governance,
            resolve_ticker=resolve_ticker,
            issuer_resolver=issuer_resolver,
        )

    workers = max(1, int(max_workers or 1))
    if workers == 1 or len(issuers) <= 1:
        return {issuer["issuer_id"]: acquire(issuer) for issuer in issuers}
    results: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=min(workers, len(issuers))) as pool:
        futures = [(issuer["issuer_id"], pool.submit(acquire, issuer)) for issuer in issuers]
        for issuer_id, future in futures:
            try:
                results[issuer_id] = future.result()
            except Exception as exc:  # pragma: no cover - defensive
                results[issuer_id] = {
                    "analysis": None,
                    "source": None,
                    "auto_analyzed": False,
                    "governance": None,
                    "limitation": f"company analysis worker failed ({type(exc).__name__}: {exc}); issuer is unassessed, not healthy.",
                }
    return results


# --------------------------------------------------------------------------------------
# issuer assessment and portfolio aggregation
# --------------------------------------------------------------------------------------


def _finding_row(finding) -> dict:
    return {
        "rule_id": _enum_value(getattr(finding, "rule_id", None)),
        "category": _enum_value(getattr(finding, "category", None)),
        "status": _enum_value(getattr(finding, "status", None)),
        "severity": _enum_value(getattr(finding, "severity", None)),
        "confidence": _enum_value(getattr(finding, "confidence", None)),
        "materiality": _enum_value(getattr(finding, "materiality", None)),
        "lifecycle": _enum_value(getattr(finding, "lifecycle", None)),
        "statement": getattr(finding, "statement", None),
        "recommended_investigation": list(getattr(finding, "recommended_investigation", None) or [])[:3],
    }


def _unassessed_item(issuer: dict, outcome: dict) -> tuple[dict, list]:
    limitation = outcome.get("limitation") or "no current company analysis was available; issuer is unassessed, not healthy."
    item = {
        "issuer_id": issuer["issuer_id"],
        "ticker": issuer.get("ticker"),
        "name": issuer.get("name"),
        "asset_class": issuer.get("asset_class"),
        "nav": issuer.get("nav"),
        "research_eligible": True,
        "analysis_available": False,
        "analysis_ticker": None,
        "analysis_source": None,
        "auto_analyzed": False,
        "limitations": [limitation],
        "findings": [],
        "summary": {"total": 0, "by_status": {}, "actionable_count": 0, "highest_severity": "none", "unknown_count": 0},
        "assessment": {"covered": False, "unassessed": True, "highest_severity": None, "actionable_count": 0, "purchase_eligibility": "unassessed", "note": limitation},
        "coverage": None,
        "coverage_gaps": [],
        "ledger": None,
        "thesis": None,
    }
    return item, []


def _append_thesis_finding(result: dict, payload: dict, assessment: dict) -> None:
    """Attach the thesis assessment as a finding without relying on the buggy payload path.

    ``service._thesis_findings`` passes non-Finding keys (material_changes/origin) into
    ``Finding.from_dict``, which raises.  Building the finding here also lets us carry the
    thesis evolution in ``lifecycle`` so portfolio aggregation can see invalidated theses.
    """
    state = _text(assessment.get("evolution")) or "insufficient_evidence"
    row = thesis_finding(payload.get("issuer_id") or result.get("issuer_id"), assessment)
    finding = Finding(
        finding_id=row["finding_id"],
        issuer_id=row["issuer_id"],
        rule_id=row["rule_id"],
        rule_version="1",
        category=row["category"],
        subcategory=row["subcategory"],
        segment=None,
        detection="deterministic_rule",
        status=Status(row["status"]),
        severity=Severity(row["severity"]),
        confidence=Confidence(row["confidence"]),
        materiality=Materiality(row["materiality"]),
        claim_category=ClaimCategory(row["claim_category"]),
        lifecycle=state,
        statement=row["statement"],
        valuation_impact=EligibilityEffect.NONE,
        observation_date=payload.get("period_end"),
        availability_date=payload.get("as_of"),
        first_detected=payload.get("as_of"),
        last_verified=payload.get("as_of"),
    )
    result["all_findings"].append(finding)
    if result.get("findings") is not result["all_findings"]:
        result["findings"].append(finding)
    result.setdefault("findings_dict", []).append(finding.to_dict())
    result["summary"] = summarise(result["all_findings"])
    result["assessment"] = issuer_assessment(result["all_findings"], covered=True, coverage=result.get("coverage"))
    result["consequence"] = consequence_model(result["all_findings"])
    result["thesis"] = assessment


def _assess_issuer(issuer: dict, outcome: dict, *, as_of_text: str, thesis_store: Path | None, ai_client) -> tuple[dict, list]:
    analysis = outcome.get("analysis")
    if analysis is None:
        return _unassessed_item(issuer, outcome)
    try:
        payload = build_payload_from_analysis(analysis, as_of=as_of_text)
        if outcome.get("governance"):
            _apply_governance_block(payload, outcome["governance"])
        result = run_red_flags(payload)
    except Exception as exc:
        note = f"cached company analysis could not be evaluated ({type(exc).__name__}: {exc}); issuer is unassessed, not healthy."
        return _unassessed_item(issuer, {"limitation": f"{note} {outcome['limitation']}" if outcome.get("limitation") else note})
    thesis_result = None
    thesis_error = None
    if thesis_store is not None:
        try:
            thesis_result = auto_create_and_assess(thesis_store, payload, result["all_findings"], as_of=as_of_text, ai_client=ai_client)
        except Exception as exc:
            thesis_error = f"{type(exc).__name__}: {exc}"
            thesis_result = {"error": thesis_error}
        assessment = (thesis_result or {}).get("assessment") if isinstance(thesis_result, dict) else None
        if assessment:
            try:
                _append_thesis_finding(result, payload, assessment)
            except Exception as exc:
                thesis_error = f"thesis finding attachment failed: {type(exc).__name__}: {exc}"
    limitations = list((payload.get("extra") or {}).get("limitations") or [])
    if outcome.get("limitation"):
        limitations.append(outcome["limitation"])
    if thesis_error:
        limitations.append(f"thesis automation failed: {thesis_error}")
    item = {
        "issuer_id": issuer["issuer_id"],
        "ticker": issuer.get("ticker"),
        "name": issuer.get("name"),
        "asset_class": issuer.get("asset_class"),
        "nav": issuer.get("nav"),
        "research_eligible": True,
        "analysis_available": True,
        "analysis_ticker": payload.get("issuer_id"),
        "analysis_source": outcome.get("source"),
        "auto_analyzed": bool(outcome.get("auto_analyzed")),
        "limitations": limitations,
        "findings": [_finding_row(finding) for finding in result["all_findings"]],
        "summary": result["summary"],
        "assessment": result["assessment"],
        "coverage": result["coverage"],
        "coverage_gaps": result["coverage_gaps"],
        "ledger": result.get("ledger"),
        "thesis": thesis_result,
    }
    return item, list(result["all_findings"])


def _category_coverage(issuers: list[dict], per_issuer: dict[str, dict], eligible_nav: float) -> dict:
    categories: set[str] = set()
    for issuer in issuers:
        coverage = (per_issuer.get(issuer["issuer_id"]) or {}).get("coverage") or {}
        categories.update((coverage.get("categories") or {}).keys())
    if not categories:
        categories = set(CATEGORY_LABELS)
    rows = {}
    for category in sorted(categories):
        assessed = 0
        assessed_nav = 0.0
        for issuer in issuers:
            item = per_issuer.get(issuer["issuer_id"]) or {}
            coverage = item.get("coverage") or {}
            detail = (coverage.get("categories") or {}).get(category) or {}
            if detail.get("state") in (FULLY_ASSESSED, PARTIALLY_ASSESSED):
                assessed += 1
                assessed_nav += float(item.get("nav") or 0.0)
        rows[category] = {
            "label": CATEGORY_LABELS.get(category, category),
            "issuers": len(issuers),
            "assessed_issuers": assessed,
            "nav": round(eligible_nav, 2),
            "assessed_nav": round(assessed_nav, 2),
            "assessed_nav_fraction": round(assessed_nav / eligible_nav, 4) if eligible_nav else None,
        }
    return rows


def _management_summary(issuers: list[dict], per_issuer: dict[str, dict]) -> dict:
    rows = []
    assessed_issuers = 0
    assessed_nav = 0.0
    unassessed: list[str] = []
    finding_count = 0
    for issuer in issuers:
        item = per_issuer.get(issuer["issuer_id"]) or {}
        coverage = item.get("coverage") or {}
        detail = (coverage.get("categories") or {}).get("management_and_governance") or {}
        state = detail.get("state") or (coverage.get("overall") if coverage else "unassessed")
        gov_findings = [row for row in (item.get("findings") or []) if _text(row.get("rule_id")).startswith("GOV_")]
        finding_count += len(gov_findings)
        if state in (FULLY_ASSESSED, PARTIALLY_ASSESSED):
            assessed_issuers += 1
            assessed_nav += float(item.get("nav") or 0.0)
        else:
            unassessed.append(issuer["issuer_id"])
        rows.append(
            {
                "issuer_id": issuer["issuer_id"],
                "ticker": issuer.get("ticker"),
                "nav": issuer.get("nav"),
                "state": state,
                "assessed_fraction": detail.get("assessed_fraction"),
                "evidence_sources": coverage.get("evidence_sources") or {},
                "findings": gov_findings,
            }
        )
    return {
        "category": "management_and_governance",
        "issuers": rows,
        "assessed_issuers": assessed_issuers,
        "assessed_nav": round(assessed_nav, 2),
        "unassessed_issuers": unassessed,
        "finding_count": finding_count,
    }


def _guidance_summary(issuers: list[dict], per_issuer: dict[str, dict]) -> dict:
    rows = []
    commitment_count = 0
    evaluated_count = 0
    hit_count = 0
    finding_count = 0
    for issuer in issuers:
        item = per_issuer.get(issuer["issuer_id"]) or {}
        ledger = item.get("ledger")
        counts = (ledger or {}).get("counts") or {}
        guide_findings = [row for row in (item.get("findings") or []) if _text(row.get("rule_id")).startswith("GUIDE_")]
        finding_count += len(guide_findings)
        commitment_count += int(counts.get("total") or 0)
        evaluated_count += int(counts.get("evaluated") or 0)
        hit_count += int(counts.get("hits") or 0)
        rows.append(
            {
                "issuer_id": issuer["issuer_id"],
                "ticker": issuer.get("ticker"),
                "nav": issuer.get("nav"),
                "available": ledger is not None,
                "commitments": int(counts.get("total") or 0),
                "evaluated": int(counts.get("evaluated") or 0),
                "hits": int(counts.get("hits") or 0),
                "hit_rate": (ledger or {}).get("hit_rate"),
                "directional_accuracy": (ledger or {}).get("directional_accuracy"),
                "optimism_rate": (ledger or {}).get("optimism_rate"),
                "counts": counts,
                "findings": guide_findings,
            }
        )
    return {
        "issuers": rows,
        "commitment_count": commitment_count,
        "evaluated_count": evaluated_count,
        "hit_rate": round(hit_count / evaluated_count, 4) if evaluated_count else None,
        "issuers_with_guidance": sum(1 for row in rows if row["commitments"] > 0),
        "issuers_without_guidance": sum(1 for row in rows if row["commitments"] == 0),
        "finding_count": finding_count,
    }


def _thesis_dates(thesis_store: Path | None, issuer: str | None) -> tuple[str | None, str | None]:
    if thesis_store is None or not issuer:
        return None, None
    history = thesis_history(thesis_store, issuer)
    dates = sorted(str(revision.get("as_of")) for revision in history if revision.get("as_of"))
    user_dates = sorted(str(revision.get("as_of")) for revision in history if revision.get("origin") == "user" and revision.get("as_of"))
    return (dates[0] if dates else None, user_dates[0] if user_dates else None)


def _thesis_changes(issuers: list[dict], per_issuer: dict[str, dict], thesis_store: Path | None) -> list[dict]:
    rows = []
    for issuer in issuers:
        item = per_issuer.get(issuer["issuer_id"]) or {}
        thesis = item.get("thesis") or {}
        assessment = thesis.get("assessment") if isinstance(thesis, dict) else None
        thesis_key = item.get("analysis_ticker") or issuer.get("ticker") or issuer["issuer_id"]
        original_as_of, user_original_as_of = _thesis_dates(thesis_store, thesis_key)
        if not original_as_of:
            original_as_of, user_original_as_of = _thesis_dates(thesis_store, issuer["issuer_id"])
        if assessment:
            user_assessment = thesis.get("user_assessment") if isinstance(thesis, dict) else None
            rows.append(
                {
                    "issuer_id": issuer["issuer_id"],
                    "ticker": item.get("analysis_ticker") or issuer.get("ticker"),
                    "evolution": assessment.get("evolution"),
                    "price_vs_fundamentals": assessment.get("price_vs_fundamentals"),
                    "material_changes": list(assessment.get("material_changes") or []),
                    "original_as_of": original_as_of or thesis.get("original_as_of"),
                    "assessed_original_as_of": thesis.get("original_as_of"),
                    "user_original_as_of": user_original_as_of,
                    "created": bool(thesis.get("created")),
                    "assessed": True,
                    "user_evolution": (user_assessment or {}).get("evolution"),
                }
            )
            continue
        if thesis_store is None:
            continue
        history = thesis_history(thesis_store, thesis_key)
        if not history:
            history = thesis_history(thesis_store, issuer["issuer_id"])
        if history:
            rows.append(
                {
                    "issuer_id": issuer["issuer_id"],
                    "ticker": item.get("analysis_ticker") or issuer.get("ticker"),
                    "evolution": "insufficient_evidence",
                    "price_vs_fundamentals": None,
                    "material_changes": ["No current company analysis is available; the stored thesis could not be re-assessed."],
                    "original_as_of": original_as_of or history[0].get("as_of"),
                    "assessed_original_as_of": None,
                    "user_original_as_of": user_original_as_of,
                    "created": False,
                    "assessed": False,
                    "user_evolution": None,
                }
            )
    return rows


def _merge_invalidated_theses(summary: dict, thesis_changes: list[dict]) -> None:
    bucket = summary.setdefault("invalidated_theses", [])
    known = {_text(row.get("issuer_id")) for row in bucket}
    for row in thesis_changes:
        if row.get("evolution") in ("partially_invalidated", "invalidated") and row.get("issuer_id") not in known:
            bucket.append(
                {
                    "issuer_id": row.get("issuer_id"),
                    "rule_id": "THESIS_MONITORING",
                    "state": row.get("evolution"),
                    "statement": "; ".join(row.get("material_changes") or []) or "Investment thesis materially changed.",
                }
            )
            known.add(row.get("issuer_id"))


def _build_issuer_resolver(offline: bool, resolve_ticker=None):
    """Create a shared, cached issuer resolver for statement acquisition (network unless offline)."""
    if offline:
        return None
    try:
        from .international_acquisition import IssuerResolver

        return IssuerResolver(http=identification_http(DEFAULT_CACHE_DIR), external_resolver=resolve_ticker)
    except Exception:  # pylint: disable=broad-except
        return None


def _reconcile_nav(stated_total, resolved_nav: float, portfolio: dict) -> tuple[float, dict]:
    """Return (authoritative_total, reconciliation_block) without silently swapping totals.

    Rules: use the authoritative accounting total when present; never replace it with a larger
    reconstructed sum. Report the signed difference, the source, and any residual/unallocated
    exposure explicitly rather than absorbing it.
    """
    totals = portfolio.get("totals") or {}
    if stated_total is None:
        return resolved_nav, {
            "authoritative_source": "reconstructed_positions",
            "authoritative_nav": resolved_nav,
            "reconstructed_nav": resolved_nav,
            "difference": 0.0,
            "note": "no stated accounting total in the document; the reconstructed sum is authoritative.",
        }
    stated = round(float(stated_total), 2)
    difference = round(stated - resolved_nav, 2)
    # Fund look-through rows are excluded from invested value to avoid double counting; the stated
    # total may therefore exceed the resolved non-look-through sum without error.
    lookthrough_excluded = round(float(totals.get("lookthrough_excluded_value") or 0.0), 2)
    return stated, {
        "authoritative_source": "portfolio_accounting_total_net_assets",
        "authoritative_nav": stated,
        "reconstructed_positions_nav": resolved_nav,
        "difference": difference,
        "difference_fraction": round(difference / stated, 6) if stated else None,
        "lookthrough_excluded_value": lookthrough_excluded,
        "residual_or_unallocated": abs(difference) > max(1.0, 0.001 * stated),
        "note": (
            "Total NAV is the authoritative accounting total; the reconstructed position sum is "
            "reported for reconciliation and never substituted even when it is larger. A residual "
            "is preserved (not absorbed) when the two differ by more than 0.1% or EUR 1."
        ),
    }


def build_portfolio_report(
    portfolio: dict,
    *,
    analyses_dir: str | Path | None = DEFAULT_ANALYSES_DIR,
    cache: str | Path | None = None,
    thesis_store: str | Path | None = None,
    as_of: str | None = None,
    ai_client=None,
    budget_eur: float = 0.0,
    skip_governance: bool = False,
    offline: bool = False,
    max_workers: int = 1,
    resolve_ticker=None,
) -> dict:
    """Build the private portfolio red-flag report.

    Existing analyses under ``analyses_dir`` (and the per-issuer acquisition cache) are
    reused when current for the requested point-in-time cutoff.  ``offline`` disables
    automatic company/governance acquisition entirely, so missing issuers are reported
    as unassessed rather than treated as healthy. ``resolve_ticker`` optionally maps a broker's
    local symbol to an analyzable public ticker (e.g. ``NVD`` -> ``NVDA``); resolution uses
    public instrument identifiers only.
    """
    portfolio = portfolio or {}
    as_of_text = _date_text(as_of) or _date_text(portfolio.get("as_of")) or datetime.now(UTC).date().isoformat()
    cache_root = Path(cache) if cache else DEFAULT_CACHE_DIR
    analyses_root = Path(analyses_dir) if analyses_dir else DEFAULT_ANALYSES_DIR
    thesis_path = Path(thesis_store) if thesis_store else None
    resolved = resolve_positions(portfolio)
    eligible = [row for row in resolved if row.get("research_eligible")]
    resolved_nav = round(sum(float(row.get("nav") or 0.0) for row in resolved), 2)
    research_nav = round(sum(float(row.get("nav") or 0.0) for row in eligible), 2)
    stated_total = _num((portfolio.get("totals") or {}).get("total_net_assets"))
    # The authoritative accounting total (``compute_portfolio``/``nav-bridge``) is never silently
    # replaced by a larger reconstructed sum. The resolved rows can legitimately be smaller (e.g.
    # fund look-through rows are excluded to avoid double counting) or, on a stale/enriched
    # document, larger. We keep the stated total and report any difference explicitly, preserving
    # unresolved exposure so it is never hidden.
    total_nav, nav_reconciliation = _reconcile_nav(stated_total, resolved_nav, portfolio)
    outcomes = _acquire_analyses(
        eligible,
        analyses_dir=analyses_root,
        cache_root=cache_root,
        as_of_text=as_of_text,
        offline=offline,
        ai_client=ai_client,
        budget_eur=budget_eur,
        skip_governance=skip_governance,
        max_workers=max_workers,
        resolve_ticker=resolve_ticker,
        issuer_resolver=_build_issuer_resolver(offline, resolve_ticker),
    )
    per_issuer: dict[str, dict] = {}
    raw_findings: dict[str, list] = {}
    holdings = []
    for issuer in eligible:
        outcome = outcomes.get(issuer["issuer_id"]) or {"analysis": None, "limitation": "company analysis was not attempted."}
        item, findings = _assess_issuer(issuer, outcome, as_of_text=as_of_text, thesis_store=thesis_path, ai_client=ai_client)
        per_issuer[issuer["issuer_id"]] = item
        raw_findings[issuer["issuer_id"]] = findings
        holdings.append(
            {
                "issuer_id": issuer["issuer_id"],
                "nav": issuer.get("nav"),
                "research_eligible": True,
                "covered": not bool((item.get("assessment") or {}).get("unassessed")),
                "coverage": item.get("coverage"),
                "findings": findings,
            }
        )
    # Only issuers that actually produced an analysis have a verified resolvable identifier; a
    # broker code with no verified mapping stays unresolved so the funnel is honest.
    resolved_tickers = {iid: item.get("analysis_ticker") for iid, item in per_issuer.items() if item.get("analysis_available")}
    assessed_ids = {iid for iid, item in per_issuer.items() if item.get("analysis_available")}
    funnel = research_funnel(
        resolved,
        resolved_tickers=resolved_tickers,
        assessed=assessed_ids,
    )
    summary = portfolio_red_flag_summary(holdings)
    summary["research_funnel"] = funnel
    summary["total_nav"] = total_nav
    summary["nav_reconciliation"] = nav_reconciliation
    summary["research_eligible_nav"] = research_nav
    summary["non_research_eligible_nav"] = round(total_nav - research_nav, 2)
    summary["affected_nav_fraction"] = round(float(summary.get("affected_nav") or 0.0) / total_nav, 4) if total_nav else None
    summary["category_coverage"] = _category_coverage(eligible, per_issuer, research_nav)
    summary["unassessed_nav"] = round(sum(float(row.get("nav") or 0.0) for row in summary.get("unassessed") or []), 2)
    summary["finding_count"] = sum(len(item.get("findings") or []) for item in per_issuer.values())
    summary["actionable_issuer_count"] = len(summary.get("highest_severity_findings") or [])
    highest_rows = summary.get("highest_severity_findings") or []
    summary["highest_severity"] = highest_rows[0].get("highest_severity") if highest_rows else "none"
    thesis_changes = _thesis_changes(eligible, per_issuer, thesis_path)
    _merge_invalidated_theses(summary, thesis_changes)
    management = _management_summary(eligible, per_issuer)
    guidance = _guidance_summary(eligible, per_issuer)
    limitations: list[str] = []
    if offline:
        limitations.append("offline mode: only current cached company analyses were used; automatic investigation and governance acquisition were disabled.")
    if skip_governance:
        limitations.append("governance acquisition skipped: management/governance coverage is unknown, not clear.")
    if thesis_path is None:
        limitations.append("no thesis store supplied: thesis changes were not assessed.")
    unassessed_count = len(summary.get("unassessed") or [])
    if unassessed_count:
        limitations.append(f"{unassessed_count} research-eligible issuer(s) are unassessed; their NAV is reported as unassessed exposure, not as covered research.")
    missing_values = sum(1 for row in resolved if row.get("value_missing"))
    if missing_values:
        limitations.append(f"{missing_values} resolved issuer(s) have positions without a base-currency market value; they contribute zero to NAV.")
    if nav_reconciliation.get("residual_or_unallocated"):
        limitations.append(
            f"NAV reconciliation: authoritative total {nav_reconciliation['authoritative_nav']:,.2f} vs reconstructed "
            f"position sum {nav_reconciliation['reconstructed_positions_nav']:,.2f} (difference {nav_reconciliation['difference']:,.2f}); "
            "the authoritative total is used and the residual is preserved, never substituted."
        )
    return {
        "schema": "7.2E-portfolio-redflags",
        "portfolio_id": portfolio.get("portfolio_id") or "default",
        "as_of": as_of_text,
        "base_currency": portfolio.get("base_currency") or "EUR",
        "issuers": resolved,
        "issuer_count": len(resolved),
        "research_eligible_issuer_count": len(eligible),
        "total_nav": total_nav,
        "nav_reconciliation": nav_reconciliation,
        "research_eligible_nav": research_nav,
        "non_research_eligible_nav": round(total_nav - research_nav, 2),
        "summary": summary,
        "portfolio_red_flag_summary": summary,
        "coverage_by_category": summary["category_coverage"],
        "per_issuer": per_issuer,
        "thesis_changes": thesis_changes,
        "management": management,
        "guidance_history": guidance,
        "unassessed": summary.get("unassessed") or [],
        "unassessed_nav": summary["unassessed_nav"],
        "limitations": limitations,
        "inputs": {
            "analyses_dir": str(analyses_root),
            "cache_dir": str(cache_root),
            "thesis_store": str(thesis_path) if thesis_path else None,
            "offline": offline,
            "governance": not skip_governance,
            "max_workers": max(1, int(max_workers or 1)),
        },
        "privacy": "Private: contains portfolio NAV values; keep this report in the private report directory.",
    }


# --------------------------------------------------------------------------------------
# rendering and writing
# --------------------------------------------------------------------------------------


def _strip_private(value):
    if isinstance(value, dict):
        return {key: _strip_private(item) for key, item in value.items() if key not in _PRIVATE_FIELDS}
    if isinstance(value, list):
        return [_strip_private(item) for item in value]
    return value


def public_report(report: dict) -> dict:
    """Return a sanitized copy without portfolio NAV/balance/quantity fields."""
    sanitized = _strip_private(report)
    sanitized["privacy"] = "Sanitized: portfolio NAV/balance/quantity fields removed; company findings and coverage retained."
    return sanitized


def _nav_text(value) -> str:
    number = _num(value)
    return "n/a" if number is None else f"{number:,.2f}"


def _finding_line(row: dict) -> str:
    return f"{row.get('rule_id')} [{row.get('severity')}/{row.get('status')}] {row.get('statement') or ''}".strip()


def _text_redflags(report: dict, summary: dict) -> list[str]:
    lines = []
    highest = summary.get("highest_severity_findings") or []
    lines.append(f"Highest-severity findings: {len(highest)}")
    for row in highest[:20]:
        detail = row.get("statement") or ", ".join(row.get("causes") or [])
        severity = row.get("severity") or row.get("highest_severity") or ""
        status = row.get("status") or "actionable"
        lines.append(f"  - {row.get('issuer_id')} ({_nav_text(row.get('nav'))}): {row.get('rule_id') or 'multiple'} {severity}/{status}; {detail}")
    for key, label in (("newly_emerging", "Newly emerging"), ("worsening", "Worsening"), ("resolved", "Resolved")):
        rows = summary.get(key) or []
        lines.append(f"{label}: {len(rows)}")
        for row in rows[:10]:
            lines.append(f"  - {row.get('issuer_id')}: {row.get('rule_id')} {row.get('severity')}/{row.get('status')}")
    invalidated = summary.get("invalidated_theses") or []
    lines.append(f"Invalidated/partially invalidated theses: {len(invalidated)}")
    for row in invalidated[:10]:
        lines.append(f"  - {row.get('issuer_id')}: {row.get('state')}; {row.get('statement') or ''}")
    manual = summary.get("manual_review") or []
    lines.append(f"Manual-review holdings: {len(manual)}")
    for row in manual[:15]:
        lines.append(f"  - {row.get('issuer_id')}: {row.get('purchase_eligibility') or row.get('eligibility') or row.get('reason') or 'manual review'}")
    overlapping = summary.get("overlapping_causes") or {}
    if overlapping:
        lines.append("Overlapping economic causes:")
        for cause, rows in overlapping.items():
            issuers = [row.get("issuer_id") if isinstance(row, dict) else row for row in rows] if isinstance(rows, list) else [rows]
            lines.append(f"  - {cause}: {', '.join(str(issuer) for issuer in issuers)}")
    coverage = summary.get("category_coverage") or {}
    lines.append("Research coverage by category:")
    for row in coverage.values():
        fraction = row.get("assessed_nav_fraction")
        assessed = _nav_text(row.get("assessed_nav")) if "assessed_nav" in row else "n/a"
        suffix = "" if fraction is None else f" ({fraction:.0%})"
        lines.append(f"  - {row.get('label')}: {row.get('assessed_issuers')}/{row.get('issuers')} issuers, NAV coverage {assessed}{suffix}")
    unassessed = summary.get("unassessed") or []
    lines.append(f"Unassessed research-eligible issuers: {len(unassessed)}")
    for row in unassessed[:25]:
        lines.append(f"  - {row.get('issuer_id')} ({_nav_text(row.get('nav'))}): {row.get('reason') or 'no current analysis'}")
    actionable = []
    for issuer_id, item in sorted((report.get("per_issuer") or {}).items()):
        for row in item.get("findings") or []:
            if row.get("status") in ("warning", "serious", "critical"):
                actionable.append((issuer_id, row))
    lines.append(f"Actionable findings (top 30 of {len(actionable)}):")
    for issuer_id, row in actionable[:30]:
        lines.append(f"  - {issuer_id}: {_finding_line(row)}")
    return lines


def _text_thesis(report: dict) -> list[str]:
    rows = report.get("thesis_changes") or []
    lines = [f"Thesis changes: {len(rows)}"]
    for row in rows:
        changes = "; ".join(row.get("material_changes") or []) or "none"
        lines.append(f"  - {row.get('issuer_id')}: {row.get('evolution')} (original {row.get('original_as_of') or 'unknown'}); {changes}")
    return lines


def _text_management(report: dict) -> list[str]:
    management = report.get("management") or {}
    rows = management.get("issuers") or []
    lines = [f"Governance coverage: {management.get('assessed_issuers', 0)}/{len(rows)} issuers assessed; {management.get('finding_count', 0)} GOV findings"]
    for row in rows:
        findings = row.get("findings") or []
        lines.append(f"  - {row.get('issuer_id')}: {row.get('state')} ({row.get('assessed_fraction')}); {len(findings)} GOV findings")
        for finding in findings[:5]:
            lines.append(f"      {_finding_line(finding)}")
    return lines


def _text_guidance(report: dict) -> list[str]:
    guidance = report.get("guidance_history") or {}
    rows = guidance.get("issuers") or []
    lines = [f"Guidance ledger: {guidance.get('commitment_count', 0)} commitments, {guidance.get('evaluated_count', 0)} evaluated, portfolio hit rate {guidance.get('hit_rate')}"]
    for row in rows:
        lines.append(
            f"  - {row.get('issuer_id')}: commitments {row.get('commitments')}, evaluated {row.get('evaluated')}, "
            f"hit rate {row.get('hit_rate')}, directional {row.get('directional_accuracy')}, optimism {row.get('optimism_rate')}"
        )
    return lines


def render_portfolio_text(report: dict, *, view: str = "red-flags") -> str:
    """Render a concise operator view (safe for sanitized console output)."""
    summary = report.get("summary") or {}
    lines = [f"Portfolio red flags — {report.get('portfolio_id') or 'default'} (as of {report.get('as_of') or 'unknown'}, {report.get('base_currency') or 'EUR'})"]
    lines.append(
        f"Issuers: {report.get('issuer_count', 0)} unique, {report.get('research_eligible_issuer_count', 0)} research-eligible; "
        f"findings {summary.get('finding_count', 0)}, actionable issuers {summary.get('actionable_issuer_count', 0)}; "
        f"highest severity {summary.get('highest_severity') or 'none'}."
    )
    if "total_nav" in report:
        lines.append(
            f"NAV: total {_nav_text(report.get('total_nav'))}, research-eligible {_nav_text(report.get('research_eligible_nav'))}, "
            f"non-research {_nav_text(report.get('non_research_eligible_nav'))}; affected (research-eligible) {_nav_text(summary.get('affected_research_eligible_nav'))}."
        )
        lines.append(f"Research coverage: {summary.get('research_coverage')}; unassessed exposure {_nav_text(report.get('unassessed_nav'))}.")
    else:
        lines.append("Portfolio NAV amounts are redacted from this view; see the private report for monetary values.")
    if view == "thesis-changes":
        lines.extend(_text_thesis(report))
    elif view == "management":
        lines.extend(_text_management(report))
    elif view == "guidance-history":
        lines.extend(_text_guidance(report))
    else:
        lines.extend(_text_redflags(report, summary))
    if report.get("limitations"):
        lines.append("Limitations:")
        lines.extend(f"  - {item}" for item in report["limitations"])
    return "\n".join(lines) + "\n"


def _md_cell(value) -> str:
    return _text(value).replace("|", "\\|")


def _md_table(headers: list[str], rows: list[list]) -> list[str]:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for row in rows:
        lines.append("| " + " | ".join(_md_cell(value) for value in row) + " |")
    return lines


def render_portfolio_markdown(report: dict, *, view: str = "red-flags") -> str:
    """Render the full private Markdown report."""
    _ = view  # the private Markdown keeps every section; ``view`` only shapes the console text
    summary = report.get("summary") or {}
    lines = [
        f"# Portfolio red flags — {report.get('portfolio_id') or 'default'}",
        "",
        f"- As of: **{report.get('as_of') or 'unknown'}**",
        f"- Base currency: **{report.get('base_currency') or 'EUR'}**",
        f"- Unique issuers: **{report.get('issuer_count', 0)}** ({report.get('research_eligible_issuer_count', 0)} research-eligible)",
        (
            f"- Total NAV: **{_nav_text(report.get('total_nav'))}**; "
            f"research-eligible NAV: **{_nav_text(report.get('research_eligible_nav'))}**; "
            f"non-research: **{_nav_text(report.get('non_research_eligible_nav'))}**"
        ),
        f"- Affected research-eligible NAV: **{_nav_text(summary.get('affected_research_eligible_nav'))}**; research coverage: **{summary.get('research_coverage')}**",
        f"- Unassessed research-eligible exposure: **{_nav_text(report.get('unassessed_nav'))}**",
        "",
        "## Highest-severity findings",
        "",
    ]
    highest = summary.get("highest_severity_findings") or []
    lines.extend(
        _md_table(
            ["Issuer", "NAV", "Rule", "Severity", "Status", "Actionable", "Statement"],
            [[row.get("issuer_id"), _nav_text(row.get("nav")), row.get("rule_id"), row.get("severity"), row.get("status"), row.get("actionable_count"), row.get("statement")] for row in highest[:50]],
        )
        if highest
        else ["No actionable findings."]
    )
    for key, title in (("newly_emerging", "Newly emerging"), ("worsening", "Worsening"), ("resolved", "Resolved"), ("manual_review", "Manual review"), ("invalidated_theses", "Invalidated theses")):
        rows = summary.get(key) or []
        lines.extend(["", f"## {title}", ""])
        if not rows:
            lines.append("None.")
            continue
        lines.extend(
            _md_table(
                ["Issuer", "Detail"],
                [[row.get("issuer_id"), row.get("statement") or row.get("state") or row.get("purchase_eligibility") or row.get("eligibility") or row.get("reason")] for row in rows[:100]],
            )
        )
    lines.extend(["", "## Research coverage by category", ""])
    coverage_rows = [
        [row.get("label"), row.get("issuers"), row.get("assessed_issuers"), _nav_text(row.get("nav")), _nav_text(row.get("assessed_nav")), row.get("assessed_nav_fraction")]
        for row in (summary.get("category_coverage") or {}).values()
    ]
    lines.extend(_md_table(["Category", "Issuers", "Assessed", "NAV", "Assessed NAV", "Assessed fraction"], coverage_rows) if coverage_rows else ["No category coverage available."])
    funnel = summary.get("research_funnel") or {}
    if funnel:
        lines.extend(["", "## Instrument-level coverage funnel", ""])
        stage_rows = [[stage, row.get("count"), _nav_text(row.get("nav"))] for stage, row in (funnel.get("stages") or {}).items()]
        lines.extend(_md_table(["Stage", "Issuers", "NAV"], stage_rows))
        lines.extend(["", "### Excluded instruments (not single operating companies)", ""])
        excluded = funnel.get("excluded") or []
        lines.extend(_md_table(["Issuer", "NAV", "Kind", "Reason"], [[r.get("issuer_id"), _nav_text(r.get("nav")), r.get("kind"), r.get("reason")] for r in excluded]) if excluded else ["None."])
        if funnel.get("eligible_but_unresolved"):
            lines.extend(["", "### Research-eligible but unresolved (unassessed, not healthy)", ""])
            lines.extend(_md_table(["Issuer", "NAV", "Reason"], [[r.get("issuer_id"), _nav_text(r.get("nav")), r.get("reason")] for r in funnel["eligible_but_unresolved"]]))
        if funnel.get("eligible_acquisition_failed"):
            lines.extend(["", "### Research-eligible but acquisition failed", ""])
            lines.extend(
                _md_table(["Issuer", "Ticker", "NAV", "Reason"], [[r.get("issuer_id"), r.get("ticker"), _nav_text(r.get("nav")), r.get("reason")] for r in funnel["eligible_acquisition_failed"]])
            )
    lines.extend(["", "## Unassessed exposure", ""])
    unassessed = summary.get("unassessed") or []
    lines.extend(
        _md_table(["Issuer", "NAV", "Reason"], [[row.get("issuer_id"), _nav_text(row.get("nav")), row.get("reason") or "no current analysis"] for row in unassessed]) if unassessed else ["None."]
    )
    lines.extend(["", "## Thesis changes", ""])
    thesis = report.get("thesis_changes") or []
    lines.extend(
        _md_table(
            ["Issuer", "Evolution", "Original as-of", "Assessed", "Material changes"],
            [[row.get("issuer_id"), row.get("evolution"), row.get("original_as_of"), row.get("assessed"), "; ".join(row.get("material_changes") or [])] for row in thesis],
        )
        if thesis
        else ["None."]
    )
    lines.extend(["", "## Management and governance", ""])
    management = report.get("management") or {}
    management_rows = [[row.get("issuer_id"), _nav_text(row.get("nav")), row.get("state"), row.get("assessed_fraction"), len(row.get("findings") or [])] for row in management.get("issuers") or []]
    lines.extend(_md_table(["Issuer", "NAV", "Coverage state", "Assessed fraction", "GOV findings"], management_rows) if management_rows else ["No governance coverage available."])
    lines.extend(["", "## Guidance history", ""])
    guidance = report.get("guidance_history") or {}
    guidance_rows = [
        [row.get("issuer_id"), _nav_text(row.get("nav")), row.get("commitments"), row.get("evaluated"), row.get("hit_rate"), row.get("directional_accuracy"), row.get("optimism_rate")]
        for row in guidance.get("issuers") or []
    ]
    lines.extend(_md_table(["Issuer", "NAV", "Commitments", "Evaluated", "Hit rate", "Directional", "Optimism"], guidance_rows) if guidance_rows else ["No guidance coverage available."])
    lines.extend(["", "## Actionable findings", ""])
    actionable = []
    for issuer_id, item in sorted((report.get("per_issuer") or {}).items()):
        for row in item.get("findings") or []:
            if row.get("status") in ("warning", "serious", "critical"):
                actionable.append([issuer_id, _nav_text(item.get("nav")), row.get("rule_id"), row.get("severity"), row.get("status"), row.get("category"), row.get("statement")])
    lines.extend(_md_table(["Issuer", "NAV", "Rule", "Severity", "Status", "Category", "Statement"], actionable[:250]) if actionable else ["None."])
    if report.get("limitations"):
        lines.extend(["", "## Limitations", ""])
        lines.extend(f"- {item}" for item in report["limitations"])
    lines.extend(["", f"<!-- {report.get('privacy') or 'Private portfolio report.'} -->", ""])
    return "\n".join(lines)


def _workbook_sheets(report: dict) -> list[dict]:
    summary = report.get("summary") or {}
    summary_rows = [
        ["Metric", "Value"],
        ["Portfolio", report.get("portfolio_id")],
        ["As of", report.get("as_of")],
        ["Base currency", report.get("base_currency")],
        ["Total NAV", report.get("total_nav")],
        ["Research-eligible NAV", report.get("research_eligible_nav")],
        ["Non-research eligible NAV", report.get("non_research_eligible_nav")],
        ["Affected research-eligible NAV", summary.get("affected_research_eligible_nav")],
        ["Research coverage", summary.get("research_coverage")],
        ["Unassessed NAV", report.get("unassessed_nav")],
        ["Unique issuers", report.get("issuer_count")],
        ["Research-eligible issuers", report.get("research_eligible_issuer_count")],
        ["Findings", summary.get("finding_count")],
        ["Highest severity", summary.get("highest_severity")],
    ]
    finding_rows = [["Issuer", "NAV", "Rule", "Category", "Status", "Severity", "Confidence", "Materiality", "Lifecycle", "Statement"]]
    for issuer_id, item in sorted((report.get("per_issuer") or {}).items()):
        for row in item.get("findings") or []:
            finding_rows.append(
                [
                    issuer_id,
                    item.get("nav"),
                    row.get("rule_id"),
                    row.get("category"),
                    row.get("status"),
                    row.get("severity"),
                    row.get("confidence"),
                    row.get("materiality"),
                    row.get("lifecycle"),
                    row.get("statement"),
                ]
            )
    coverage_rows = [["Issuer", "NAV", "Overall", "Assessed fraction", "Category", "Category state", "Category assessed fraction", "Applicable rules", "Actionable findings"]]
    for issuer_id, item in sorted((report.get("per_issuer") or {}).items()):
        coverage = item.get("coverage") or {}
        if not coverage:
            coverage_rows.append([issuer_id, item.get("nav"), "unassessed", None, "all", "unassessed", None, None, None])
            continue
        for category, detail in (coverage.get("categories") or {}).items():
            coverage_rows.append(
                [
                    issuer_id,
                    item.get("nav"),
                    coverage.get("overall"),
                    coverage.get("assessed_fraction"),
                    category,
                    detail.get("state"),
                    detail.get("assessed_fraction"),
                    detail.get("applicable_rules"),
                    detail.get("actionable_findings"),
                ]
            )
    thesis_rows = [["Issuer", "Ticker", "Evolution", "Price vs fundamentals", "Original as-of", "Assessed", "Material changes"]]
    for row in report.get("thesis_changes") or []:
        thesis_rows.append(
            [
                row.get("issuer_id"),
                row.get("ticker"),
                row.get("evolution"),
                row.get("price_vs_fundamentals"),
                row.get("original_as_of"),
                row.get("assessed"),
                "; ".join(row.get("material_changes") or []),
            ]
        )
    management_rows = [["Issuer", "NAV", "Coverage state", "Assessed fraction", "GOV findings", "GOV rules"]]
    for row in (report.get("management") or {}).get("issuers") or []:
        management_rows.append(
            [
                row.get("issuer_id"),
                row.get("nav"),
                row.get("state"),
                row.get("assessed_fraction"),
                len(row.get("findings") or []),
                ", ".join(_text(finding.get("rule_id")) for finding in row.get("findings") or []),
            ]
        )
    guidance_rows = [["Issuer", "NAV", "Commitments", "Evaluated", "Hits", "Hit rate", "Directional accuracy", "Optimism rate", "Deadline slips", "Definition changes", "Abandoned"]]
    for row in (report.get("guidance_history") or {}).get("issuers") or []:
        counts = row.get("counts") or {}
        guidance_rows.append(
            [
                row.get("issuer_id"),
                row.get("nav"),
                row.get("commitments"),
                row.get("evaluated"),
                row.get("hits"),
                row.get("hit_rate"),
                row.get("directional_accuracy"),
                row.get("optimism_rate"),
                counts.get("deadline_slips"),
                counts.get("definition_changes"),
                counts.get("abandoned"),
            ]
        )
    return [
        {"name": "Summary", "rows": summary_rows},
        {"name": "Findings", "rows": finding_rows},
        {"name": "Coverage", "rows": coverage_rows},
        {"name": "Thesis", "rows": thesis_rows},
        {"name": "Management", "rows": management_rows},
        {"name": "Guidance", "rows": guidance_rows},
    ]


def write_portfolio_xlsx(report: dict, path: str | Path) -> Path:
    """Write the private multi-sheet Excel workbook."""
    target = Path(path)
    write_xlsx(_workbook_sheets(report), target)
    return target


def write_portfolio_reports(report: dict, *, out_dir: str | Path = DEFAULT_OUT_DIR, formats: tuple[str, ...] = ("md", "json", "xlsx")) -> dict[str, str]:
    """Write private Markdown/JSON/Excel reports under ``out_dir`` and return their paths."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    command = _text(report.get("command") or report.get("view") or "report").casefold().replace(" ", "-") or "report"
    base = f"portfolio-{command}"
    paths: dict[str, str] = {}
    for output_format in formats:
        if output_format == "md":
            path = out / f"{base}.md"
            path.write_text(render_portfolio_markdown(report), encoding="utf-8")
        elif output_format == "json":
            path = out / f"{base}.json"
            path.write_text(report_to_json(report), encoding="utf-8")
        elif output_format == "xlsx":
            path = out / f"{base}.xlsx"
            write_portfolio_xlsx(report, path)
        else:
            raise ValueError(f"unknown portfolio report format: {output_format}")
        paths[output_format] = str(path)
    return paths


__all__ = [
    "DEFAULT_ANALYSES_DIR",
    "DEFAULT_CACHE_DIR",
    "DEFAULT_OUT_DIR",
    "DEFAULT_THESIS_FILE",
    "build_portfolio_report",
    "public_report",
    "render_portfolio_markdown",
    "render_portfolio_text",
    "resolve_positions",
    "write_portfolio_reports",
    "write_portfolio_xlsx",
]
