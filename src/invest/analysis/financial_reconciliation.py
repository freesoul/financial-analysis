"""Financial reconciliation, capital-claim evidence and readiness bridge (Milestone 7.5.2B).

Reuses existing SEC primary-fact extraction, cached primary documents and statement packages. All
functions are deterministic and, when using cached evidence, offline. No plausible value is
zero-filled and identity-only derivations are never labelled independent.
"""

# pylint: disable=too-many-lines,too-many-branches,too-many-statements,too-many-nested-blocks,too-many-locals,too-many-return-statements,unused-argument

from __future__ import annotations

import copy
import json
import re
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path

from ..coercion import as_text_or_empty as _text
from ..coercion import parse_date as _parse_iso_date
from ..coercion import to_float as _num
from ..config import load_dotenv, sec_user_agent
from ..data.http import CachedHttpClient
from ..resources import data_json
from ..valuation.data import extract_sec_company_inputs
from .capital_claim_ai import ROLE as _CAPITAL_CLAIM_LOCATOR_ROLE
from .capital_claim_ai import SUPPORTED_CAPITAL_CLAIMS as _AI_SUPPORTED_CLAIMS
from .capital_claim_ai import recover_capital_claims_with_ai

_SEC_FACTOR_TOLERANCE = 0.005
_MATERIALITY_THRESHOLD = 0.15
_CLAIM_RULES = data_json("analysis/financial_claim_rules.json")
UNRESOLVED_CLAIM_STATUSES = set(_CLAIM_RULES["unresolved_claim_statuses"])
RESOLVED_CLAIM_STATUSES = set(_CLAIM_RULES["resolved_claim_statuses"])
_INDUSTRIAL_PRIORITY_CLAIMS = tuple(_CLAIM_RULES["industrial_priority_claims"])
_BANK_PRIORITY_CLAIMS = tuple(_CLAIM_RULES["bank_priority_claims"])
_REIT_PRIORITY_CLAIMS = tuple(_CLAIM_RULES["reit_priority_claims"])


@lru_cache(maxsize=8)
def _cache_index(cache_root: str) -> dict:
    """Index cached HTTP metadata by SEC CIK and filing URL fragments (offline)."""
    root = Path(cache_root)
    facts_dirs: dict[str, list[Path]] = {}
    subs_dirs: dict[str, list[Path]] = {}
    filing_bodies: dict[str, Path] = {}
    url_bodies: dict[str, Path] = {}
    if not root.exists():
        return {"facts_dirs": {}, "subs_dirs": {}, "filing_bodies": {}, "url_bodies": {}}
    meta_paths = list(root.glob("*.json")) + list(root.glob("*/*.json"))
    for meta_path in meta_paths:
        if meta_path.name in {"analysis.json", "acquire_financials_result.json", "metrics.json", "quotas.json"}:
            continue
        try:
            url = str(json.loads(meta_path.read_text(encoding="utf-8")).get("url") or "")
        except (OSError, ValueError):
            continue
        if not url:
            continue
        body_path = meta_path.with_suffix(".body")
        if body_path.exists():
            url_bodies[url] = body_path
        match = re.search(r"companyfacts/CIK(\d{10})\.json$", url)
        if match:
            facts_dirs.setdefault(match.group(1), []).append(meta_path.parent)
        match = re.search(r"submissions/CIK(\d{10})\.json$", url)
        if match:
            subs_dirs.setdefault(match.group(1), []).append(meta_path.parent)
        if "/Archives/edgar/data/" in url:
            key = url.split("/Archives/edgar/data/", 1)[1]
            body = meta_path.with_suffix(".body")
            if body.exists():
                filing_bodies[key] = body
    return {"facts_dirs": facts_dirs, "subs_dirs": subs_dirs, "filing_bodies": filing_bodies, "url_bodies": url_bodies}


def _find_sec_cache_dir(cache_root: Path, cik: str) -> Path | None:
    padded = str(cik).strip().zfill(10)
    index = _cache_index(str(cache_root))
    facts = {path.resolve() for path in index["facts_dirs"].get(padded, [])}
    subs = {path.resolve() for path in index["subs_dirs"].get(padded, [])}
    common = facts & subs
    if common:
        return min(common)
    return None


def _find_filing_body(cache_root: Path, accession: str, primary_document: str, source_url: str | None = None) -> Path | None:
    acc = str(accession or "").replace("-", "")
    doc = str(primary_document or "")
    if not acc or not doc:
        return None
    index = _cache_index(str(cache_root))
    if source_url:
        body = index.get("url_bodies", {}).get(str(source_url))
        if body is not None:
            return body
        for url, body in index.get("url_bodies", {}).items():
            if url.endswith(str(source_url).rsplit("/", 1)[-1]):
                return body
    suffix = f"/{acc}/{doc}"
    for key, body in index["filing_bodies"].items():
        if key.endswith(acc + "/" + doc) or key.endswith(suffix.lstrip("/")):
            return body
    # CIK-prefixed key: <cik>/<accession_nodash>/<document>
    for key, body in index["filing_bodies"].items():
        if f"/{acc}/{doc}" in "/" + key:
            return body
    return None


def _plain_document_text(body: Path) -> str:
    raw = body.read_bytes()
    if raw[:2] == b"PK":
        import io  # pylint: disable=import-outside-toplevel
        import zipfile  # pylint: disable=import-outside-toplevel

        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            members = [name for name in archive.namelist() if name.lower().endswith((".xhtml", ".html"))]
            if not members:
                return ""
            member = max(members, key=lambda name: archive.getinfo(name).file_size)
            text = archive.read(member).decode("utf-8", "ignore")
    else:
        text = raw.decode("utf-8", "ignore")
    plain = re.sub(r"<[^>]+>", " ", text)
    plain = re.sub(r"&nbsp;|&#160;|&#x2019;|&#8217;|&#8220;|&#8221;|&#8211;|&#8212;", " ", plain)
    return re.sub(r"\s+", " ", plain)


_PREFERRED_ZERO_PATTERNS = (
    # Cumulative preference wording ("No cumulative preference shares have been issued.").
    r"no\s+shares?\s+of\s+(?:cumulative\s+)?(?:preference|preferred)\s+(?:shares?|stock)\s+(?:have\s+been|has\s+been|are|were|was)?\s*(?:issued|outstanding|subscribed)",
    r"no\s+(?:cumulative\s+)?preference\s+shares?\s+(?:have\s+been|has\s+been|are|were|was)?\s*(?:subscribed|issued|outstanding)",
    r"no\s+(?:cumulative\s+)?preferred\s+(?:stock|shares?)\s+(?:have\s+been|has\s+been|are|were|was)?\s*(?:issued|outstanding)",
    r"no\s+(?:shares\s+of\s+)?preferred\s+(?:stock|shares).{0,180}?(?:issued|outstanding)",
    r"no\s+preferred\s+(?:stock|shares)\s+(?:was|were)\s+outstanding",
    # Table wording with par value / authorization intervening, incl. "none issued and
    # outstanding" and "no shares issued or outstanding" after a semicolon delimiter.
    r"preferred\s+(?:stock|shares?).{0,260}?;\s*(?:no\s+shares?|none)\s+(?:issued\s+and\s+outstanding|issued\s+or\s+outstanding|issued|outstanding)",
    r"preferred\s+stock.{0,140}?no\s+shares.{0,100}?(?:issued|outstanding)",
    r"preferred\s+stock.{0,220}?none\s+(?:issued|outstanding)",
    r"preferred\s+stock.{0,220}?none\s+issued\s+and\s+outstanding",
    r"no\s+preferred\s+shares?\s+(?:are\s+|were\s+)?(?:subscribed|issued|outstanding)",
    r"no\s+preference\s+shares?\s+(?:are\s+|were\s+)?(?:subscribed|issued|outstanding)",
    r"preferred\s+stock\s*[:\-]\s*(?:none|—|-)",
    r"preferred\s+(?:stock|shares).{0,160}?(?:issued\s+and\s+outstanding|outstanding)\s*[:\-]?\s*(?:none|—|-)",
    r"preferred\s+(?:stock|shares)[^.]{0,140}?\b(?:none|no\s+shares)\b[^.]{0,80}?(?:issued|outstanding)",
)
_NCI_EXPLICIT_ZERO_PATTERNS = (
    r"no\s+(?:non-?controlling|minority|outside)\s+(?:interests?|shareholders?|stockholders?|ownership)",
    r"no\s+(?:non-?controlling|minority)\s+interest\s+(?:in|exists?)",
    r"(?:does\s+not|do\s+not|did\s+not)\s+have\s+(?:any\s+)?(?:non-?controlling|minority)\s+(?:interests?|shareholders?|stockholders?|ownership)",
    r"(?:non-?controlling|minority)\s+(?:interests?|shareholders?|stockholders?)[^.]{0,120}(?:were\s+not\s+material|is\s+not\s+material|not\s+material)",
)
_PREFERRED_FINANCIAL_TERM = re.compile(r"preferred\s+(?:stock|shares|equity)|preference\s+shares?", re.IGNORECASE)
_NCI_FINANCIAL_TERM = re.compile(
    r"non-?controlling\s+(?:interests?|shareholders?|stockholders?|ownership|equity)"
    r"|\bminority\s+(?:interests?|shareholders?|stockholders?)\b"
    r"|\bNCI\b"
    r"|redeemable\s+(?:non-?controlling|minority)\s+(?:interests?|equity)"
    r"|\boutside\s+(?:shareholders?|stockholders?|ownership)\b",
    re.IGNORECASE,
)
# Conflicting senior-claim terminology: redeemable noncontrolling interests and
# mezzanine/temporary equity are outstanding claims classified outside permanent
# equity.  Their presence in the filing defeats an absence/zero determination for
# the related bridge claim until the amount and treatment are resolved.
_CONFLICTING_CLAIM_TERMS = (
    re.compile(r"redeemable\s+(?:non-?controlling|minority)\s+(?:interests?|equity)", re.IGNORECASE),
    re.compile(r"\bmezzanine\s+equity\b", re.IGNORECASE),
    re.compile(r"\btemporary\s+equity\b", re.IGNORECASE),
    re.compile(r"redeemable\s+(?:preferred|preference)\s+(?:stock|shares?)", re.IGNORECASE),
)
# A defensible quantitative immateriality bound next to a "not material"
# statement: an explicit amount (millions/billions) or a percentage bound.
_QUANTITATIVE_BOUND_PATTERN = re.compile(
    r"(?:less\s+than|under|below|not\s+exceed\w*|up\s+to)\s*\$?\s*([\d,]+(?:\.\d+)?)\s*(billion|million)\b"
    r"|\$?\s*([\d,]+(?:\.\d+)?)\s*(billion|million)\s+(?:or\s+(?:less|lower)|maximum|max\b)"
    r"|(?:less\s+than|under|below)\s+([\d]+(?:\.\d+)?)\s*%\s+of\s+(?:total\s+)?(?:equity|assets|net\s+assets)",
    re.IGNORECASE,
)

# Out-of-scope mention contexts (Milestone 7.5.6 WP2): a term that only occurs as an
# investment-asset / fair-value mention, a charter authorization in risk-factor text, or a
# third-party holding described outside the financial statements does not by itself create
# an outstanding senior claim when the audited balance-sheet equity composition (checked
# separately by the caller) contains no such class. Generic issuer-issuance notes and
# consolidated-subsidiary ownership mentions are deliberately NOT matched here.
_PREFERRED_INVESTMENT_CONTEXT = (
    re.compile(r"level\s*[123]\s+investments?\s+(?:include|includes|such\s+as)", re.IGNORECASE),
    re.compile(r"pricing\s+methodology\s+applies\s+to\s+our\s+level\s*[123]\s+investments?", re.IGNORECASE),
    re.compile(r"(?:investments?|holdings?)\s+(?:include|includes)\b[^.]{0,180}?preferred\s+(?:stock|shares?)", re.IGNORECASE),
    re.compile(r"preferred\s+(?:stock|shares?)\s+in\s+[A-Z][A-Za-z0-9&.,'\- ]{0,40}"),
    re.compile(r"fair\s+value[^.]{0,250}?preferred\s+(?:stock|shares?)", re.IGNORECASE),
)
_PREFERRED_CHARTER_CONTEXT = (
    re.compile(r"authoriz\w+\s+undesignated\s+preferred\s+(?:stock|shares?)", re.IGNORECASE),
    re.compile(r"certificate\s+of\s+incorporation\s+authoriz\w*[^.]{0,200}?preferred\s+(?:stock|shares?)", re.IGNORECASE),
    re.compile(r"undesignated\s+preferred[^.]{0,250}?without\s+stockholder\s+approval", re.IGNORECASE),
    re.compile(r"risk\s+factors?", re.IGNORECASE),
    re.compile(r"outside\s+(?:the\s+)?(?:balance\s+sheet|financial\s+statements?)", re.IGNORECASE),
)
_NCI_OUT_OF_SCOPE_CONTEXT = (
    re.compile(
        r"(?:we|the\s+company)\s+hold\s+(?:an?\s+)?(?:indirect\s+)?(?:minority|non-?controlling)\s+interest\s+in\s+(?:an?\s+)?(?:entity|company|third[- ]party)",
        re.IGNORECASE,
    ),
    re.compile(r"third[- ]party\s+seller[^.]{0,200}?(?:minority|non-?controlling)\s+interest", re.IGNORECASE),
    re.compile(r"(?:minority|non-?controlling)\s+interest\s+in\s+an?\s+(?:entity|third[- ]party\s+\w+)", re.IGNORECASE),
    re.compile(r"indirect\s+(?:minority|non-?controlling)\s+interest\s+in\s+an?\s+entity", re.IGNORECASE),
    re.compile(r"outside\s+(?:the\s+)?financial\s+statements?", re.IGNORECASE),
    re.compile(r"risk\s+factors?", re.IGNORECASE),
)


def _out_of_scope_mention_reasons(plain_text: str, position: int, *, claim: str, balance_sheet_start: int | None) -> list[str]:
    """Classify one preferred/NCI term mention as describing a non-claim, out-of-scope context."""
    reasons: list[str] = []
    context = plain_text[max(0, position - 700) : position + 700]
    pre_context = plain_text[max(0, position - 2500) : position]
    if claim == "minority_interest" and re.search(r"consolidated\s+subsidiar", context, re.IGNORECASE):
        return []
    if balance_sheet_start is not None and position < balance_sheet_start:
        reasons.append("mention_before_balance_sheet_equity_section")
    patterns = _PREFERRED_INVESTMENT_CONTEXT + _PREFERRED_CHARTER_CONTEXT if claim == "preferred_stock" else _NCI_OUT_OF_SCOPE_CONTEXT
    labels = (
        (["investment_or_fair_value_mention_not_issuer_equity_claim"] * len(_PREFERRED_INVESTMENT_CONTEXT))
        + (["charter_authorization_or_risk_factor_mention_not_outstanding_class"] * len(_PREFERRED_CHARTER_CONTEXT))
        if claim == "preferred_stock"
        else ["third_party_or_outside_financial_statements_mention_not_consolidated_claim"] * len(_NCI_OUT_OF_SCOPE_CONTEXT)
    )
    for pattern, label in zip(patterns, labels, strict=False):
        haystack = pre_context if pattern.pattern.startswith("risk") or "outside" in pattern.pattern else context
        if pattern.search(haystack) and label not in reasons:
            reasons.append(label)
    return reasons


def _nonzero_tags(target: dict, keys: tuple[str, ...]) -> list[str]:
    blockers: list[str] = []
    for key in keys:
        value = _num(target.get(key))
        if value is not None and value != 0.0:
            blockers.append(f"{key}_nonzero")
    return blockers


def _preferred_blocking_tags(target: dict) -> list[str]:
    """Package tags that actually evidence an outstanding preferred claim (authorized alone does not)."""
    # Redeemable/mezzanine/temporary-equity claims are conflicting senior claims:
    # their presence defeats a preferred absence determination at package level.
    keys = (
        "preferred_stock",
        "preferred_stock_shares_issued",
        "preferred_stock_shares_outstanding",
        "redeemable_preferred_stock",
        "temporary_equity",
        "mezzanine_equity",
        "redeemable_noncontrolling_interest",
    )
    return _nonzero_tags(target, keys)


def _nci_blocking_tags(target: dict) -> list[str]:
    """Package tags/differences that actually evidence a minority claim.

    ``equity_including_nci`` on its own is never a blocker (it is a total-equity subtotal
    commonly reported even when the NCI portion is zero); a material positive gap between
    total equity including NCI and parent equity is.
    """
    blockers = _nonzero_tags(
        target,
        (
            "minority_interest",
            "noncontrolling_interest_income",
            "redeemable_noncontrolling_interest",
            "temporary_equity",
            "mezzanine_equity",
            "redeemable_preferred_stock",
        ),
    )
    total_equity = _num(target.get("equity_including_nci"))
    parent_equity = _num(target.get("stockholders_equity") if target.get("stockholders_equity") is not None else target.get("equity"))
    if total_equity is not None and parent_equity is not None:
        difference = total_equity - parent_equity
        tolerance = max(1.0, 0.001 * max(abs(total_equity), abs(parent_equity)))
        if abs(difference) > tolerance:
            blockers.append("equity_including_nci_minus_parent_equity_material")
    return blockers


# ---------------------------------------------------------------------------------------------
# SEC companyfacts explicit-zero fallback (Milestone 7.5.6 WP2)
# ---------------------------------------------------------------------------------------------

_SEC_ZERO_TAG_MAP = {
    "preferred_stock": ("PreferredStockSharesOutstanding", "PreferredStockSharesIssued", "PreferredStockValue"),
    "minority_interest": ("MinorityInterest",),
}
# Zero evidence must be current relative to the analytical cutoff: a zero reported
# for a period ended more than 365 days before the cutoff (or filed more than
# 365 days before it) is stale for a present-day equity bridge, even when it was
# accurate when filed.  A 550-day window accepted zeros that predated the claim
# bridge by well over a year; the tighter window requires a recent filing cycle.
_SEC_ZERO_FRESHNESS_DAYS = 365
# Companyfacts tags that evidence a conflicting senior/minority claim.  A fresh
# nonzero value on any of these defeats a zero/absence determination for the
# related claim (redeemable noncontrolling interests and mezzanine/temporary
# equity are real claims presented outside permanent equity).
_SEC_CONFLICTING_TAG_MARKERS = (
    ("redeemable", "noncontrolling"),
    ("redeemable", "minority"),
    ("temporaryequity",),
    ("mezzanine",),
)
_SEC_SCOPE_REJECT_KEYS = set(_CLAIM_RULES["sec_scope_reject_keys"])


def _sec_entry_scope_rejection(entry: dict, tag: str) -> str | None:
    """Return a rejection reason when a companyfacts entry is not consolidated-scope evidence.

    Companyfacts rows normally carry no dimensional breakdown.  When a row does
    carry segment/member/axis dimensions, a related-party marker, a parent-only
    or non-consolidated marker, or a subsidiary scope, it does not evidence the
    consolidated claim on the bridge balance sheet and is rejected.  Unit
    mismatches (share-count tags reported in currency, money tags in shares)
    are rejected for the same reason.
    """
    unit = str(entry.get("unit") or "")
    if "Shares" in tag and unit and unit != "shares":
        return f"unit_mismatch_expected_shares_got_{unit}"
    if tag in {"MinorityInterest", "PreferredStockValue"} and unit and unit == "shares":
        return "unit_mismatch_expected_currency_got_shares"
    for key, value in entry.items():
        normalized = re.sub(r"[^a-z0-9]", "", str(key).lower())
        if normalized not in _SEC_SCOPE_REJECT_KEYS:
            continue
        if value is None or value is False or value == 0 or value == "":
            continue
        if isinstance(value, str) and value.strip().lower() == "consolidated":
            continue
        text = str(value).lower()
        if any(marker in text for marker in ("segment", "related", "nonconsolidated", "non-consolidated", "parentonly", "parent only", "member", "subsidiary")):
            return f"nonconsolidated_or_segment_scope:{key}={value}"
        return f"scoped_entry_not_consolidated:{key}={value}"
    return None


def _sec_conflicting_claim_value(us_gaap: dict, cutoff_date, window_start) -> dict | None:
    """Latest fresh nonzero redeemable/mezzanine/temporary-equity claim, if any."""
    best: dict | None = None
    best_key: tuple | None = None
    for tag, tag_record in (us_gaap or {}).items():
        if not isinstance(tag_record, dict):
            continue
        normalized = re.sub(r"[^a-z0-9]", "", str(tag).lower())
        if not any(all(marker in normalized for marker in markers) for markers in _SEC_CONFLICTING_TAG_MARKERS):
            continue
        units = tag_record.get("units") if isinstance(tag_record.get("units"), dict) else {}
        for unit, entries in units.items():
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                period_end = _parse_iso_date(entry.get("end"))
                filed = _parse_iso_date(entry.get("filed"))
                if period_end is None or filed is None or period_end > cutoff_date or filed > cutoff_date:
                    continue
                value = _num(entry.get("val"))
                if value is None or value == 0.0 or period_end < window_start:
                    continue
                key = (period_end, filed, str(entry.get("accn") or ""))
                if best_key is None or key > best_key:
                    best_key = key
                    best = {
                        "tag": tag,
                        "period_end": str(period_end),
                        "filed": str(filed),
                        "unit": str(unit),
                        "value": value,
                        "accession": entry.get("accn"),
                        "reason": "conflicting_redeemable_mezzanine_temporary_equity_claim_present",
                    }
    return best


def extract_sec_companyfacts_zero_evidence_from_facts(
    facts: dict,
    *,
    cutoff: str | datetime,
    source_url: str | None = None,
    expected_period_end: str | datetime | None = None,
) -> tuple[dict, list[dict]]:
    """Accept only current-period explicit zeros from SEC companyfacts.

    A tag qualifies only when its *latest* entry filed and period-ended on/before the
    analytical cutoff is zero, that period is within ``_SEC_ZERO_FRESHNESS_DAYS`` (365)
    of the cutoff, the entry carries an actual filing date and accession (a missing
    filing date is never replaced by the period end), the entry is consolidated-scope
    (segment/member/related-party/parent-only entries are rejected), and — when the
    claim bridge date (``expected_period_end``) is known — the zero period is not older
    than the bridge period (a zero predating the balance sheet being bridged cannot
    evidence the claim on that balance sheet; a later interim zero supersedes it).
    A fresh nonzero redeemable/mezzanine/temporary-equity claim defeats acceptance.
    Stale historical zeros and latest-nonzero tags are rejected with reasons, never
    treated as current zeros.
    """
    cutoff_dt = cutoff if isinstance(cutoff, datetime) else datetime.fromisoformat(str(cutoff))
    cutoff_dt = cutoff_dt if cutoff_dt.tzinfo else cutoff_dt.replace(tzinfo=UTC)
    cutoff_date = cutoff_dt.date()
    window_start = cutoff_date - timedelta(days=_SEC_ZERO_FRESHNESS_DAYS)
    bridge_date = _parse_iso_date(expected_period_end) if expected_period_end is not None else None
    if bridge_date is not None and bridge_date > window_start:
        # The freshness window cannot extend the zero before the bridge date:
        # qualify only zeros from the bridge period onward, still within 365 days
        # of the cutoff.
        window_start = max(window_start, bridge_date)
    us_gaap = (facts or {}).get("us-gaap") if isinstance(facts, dict) else None
    if not isinstance(us_gaap, dict):
        us_gaap = facts if isinstance(facts, dict) else {}
    accepted: dict[str, dict] = {}
    rejected: list[dict] = []
    for claim, tags in _SEC_ZERO_TAG_MAP.items():
        tag_outcomes: list[tuple[int, str, dict]] = []
        for priority, tag in enumerate(tags):
            tag_record = us_gaap.get(tag)
            if not isinstance(tag_record, dict):
                continue
            units = tag_record.get("units") if isinstance(tag_record.get("units"), dict) else {}
            latest: dict | None = None
            latest_key: tuple | None = None
            missing_filed_seen = False
            for unit, entries in units.items():
                if not isinstance(entries, list):
                    continue
                for entry in entries:
                    if not isinstance(entry, dict):
                        continue
                    period_end = _parse_iso_date(entry.get("end"))
                    # A missing filing date is never replaced by the period end:
                    # currency and as-of ordering cannot be established without it.
                    filed = _parse_iso_date(entry.get("filed"))
                    if filed is None:
                        missing_filed_seen = True
                        continue
                    if period_end is None or period_end > cutoff_date or filed > cutoff_date:
                        continue
                    if not str(entry.get("accn") or "").strip():
                        continue
                    scoped = {**entry, "unit": unit}
                    if _sec_entry_scope_rejection(scoped, tag) is not None:
                        continue
                    key = (period_end, filed, str(entry.get("accn") or ""))
                    if latest_key is None or key > latest_key:
                        latest_key = key
                        latest = {**entry, "_unit": str(unit), "_period_end": period_end, "_filed": filed}
            if latest is None:
                if missing_filed_seen:
                    tag_outcomes.append(
                        (
                            priority,
                            "stale_zero",
                            {
                                "claim": claim,
                                "tag": tag,
                                "period_end": None,
                                "form": None,
                                "filed": None,
                                "unit": None,
                                "value": 0.0,
                                "reason": "missing_filing_date_not_replaced_by_period_end",
                            },
                        )
                    )
                continue
            value = _num(latest.get("val"))
            if value is None:
                continue
            if value != 0.0:
                tag_outcomes.append(
                    (
                        priority,
                        "fresh_nonzero" if latest["_period_end"] >= window_start else "stale_nonzero",
                        {
                            "claim": claim,
                            "tag": tag,
                            "period_end": str(latest["_period_end"]),
                            "form": latest.get("form"),
                            "filed": str(latest["_filed"]),
                            "unit": latest["_unit"],
                            "value": value,
                            "reason": "latest_entry_before_cutoff_is_nonzero",
                        },
                    )
                )
            elif latest["_period_end"] < window_start:
                tag_outcomes.append(
                    (
                        priority,
                        "stale_zero",
                        {
                            "claim": claim,
                            "tag": tag,
                            "period_end": str(latest["_period_end"]),
                            "form": latest.get("form"),
                            "filed": str(latest["_filed"]),
                            "unit": latest["_unit"],
                            "value": 0.0,
                            "reason": f"stale_zero_period_before_window_start:{window_start.isoformat()}",
                        },
                    )
                )
            else:
                period_end_text = str(latest["_period_end"])
                basis = (
                    f"SEC companyfacts {tag} explicitly reports 0 {latest['_unit']} for period ended {period_end_text} "
                    f"(form {latest.get('form')}, filed {latest['_filed']}, accession {latest.get('accn')}); latest consolidated-scope entry "
                    f"before analytical cutoff {cutoff_date.isoformat()} is within the {_SEC_ZERO_FRESHNESS_DAYS}-day freshness window"
                    + (f" and not older than the claim bridge period {bridge_date.isoformat()}" if bridge_date is not None else "")
                )
                tag_outcomes.append(
                    (
                        priority,
                        "accepted",
                        {
                            "status": "explicitly_zero",
                            "value_m": 0.0,
                            "basis": basis,
                            "reasoning": basis,
                            "source": "sec_companyfacts",
                            "source_url": source_url,
                            "source_tag": tag,
                            "tag": tag,
                            "period_end": period_end_text,
                            "period": period_end_text,
                            "form": latest.get("form"),
                            "filed": str(latest["_filed"]),
                            "accession": latest.get("accn"),
                            "unit": latest["_unit"],
                            "locator": f"{source_url}#{tag}/{latest['_unit']}/{period_end_text}" if source_url else f"{tag}/{latest['_unit']}/{period_end_text}",
                        },
                    )
                )
        fresh_nonzero = [row for _priority, kind, row in tag_outcomes if kind == "fresh_nonzero"]
        accepted_rows = [(priority, row) for priority, kind, row in tag_outcomes if kind == "accepted"]
        if fresh_nonzero:
            rejected.extend(fresh_nonzero)
            continue
        if accepted_rows:
            # A fresh nonzero redeemable/mezzanine/temporary-equity claim is a
            # conflicting claim: the zero on the permanent-equity tag does not
            # resolve the bridge while such a claim is outstanding.
            conflict = _sec_conflicting_claim_value(us_gaap, cutoff_date, window_start)
            if conflict is not None:
                rejected.append({"claim": claim, **conflict})
                rejected.extend(row for _priority, kind, row in tag_outcomes if kind == "stale_nonzero" or kind == "stale_zero")
                continue
            accepted_rows.sort(key=lambda item: item[0])
            accepted[claim] = accepted_rows[0][1]
            continue
        rejected.extend(row for _priority, kind, row in tag_outcomes if kind == "stale_nonzero" or kind == "stale_zero")
    return accepted, rejected


def _load_sec_companyfacts_zero_evidence(cache_root: Path, cik: str, cutoff: datetime, *, expected_period_end: str | datetime | None = None) -> tuple[dict, list[dict], str | None]:
    padded = str(cik or "").strip().zfill(10)
    index = _cache_index(str(cache_root))
    url_bodies = index.get("url_bodies", {}) if isinstance(index, dict) else {}
    matches = sorted(url for url in url_bodies if url.endswith(f"companyfacts/CIK{padded}.json"))
    if not matches:
        return {}, [], None
    source_url = matches[0]
    body = url_bodies[source_url]
    try:
        data = json.loads(Path(body).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {}, [{"claim": "preferred_stock", "reason": f"companyfacts_unreadable:{type(exc).__name__}", "source_url": source_url}], source_url
    facts_cik = str((data or {}).get("cik") or "").strip().lstrip("0")
    if facts_cik and facts_cik != padded.lstrip("0"):
        return {}, [{"claim": "preferred_stock", "reason": "companyfacts_cik_mismatch", "source_url": source_url, "cik": facts_cik}], source_url
    accepted, rejected = extract_sec_companyfacts_zero_evidence_from_facts(data.get("facts") or {}, cutoff=cutoff, source_url=source_url, expected_period_end=expected_period_end)
    return accepted, rejected, source_url


def _statement_completeness_markers(plain_text: str) -> dict:
    """Detect whether the supplied text contains sufficiently complete primary statements."""
    balance_sheet = bool(
        re.search(r"total\s+assets", plain_text, re.IGNORECASE) and re.search(r"total\s+(?:liabilities|equity|shareholders\W{0,2}\s+equity|stockholders\W{0,2}\s+equity)", plain_text, re.IGNORECASE)
    )
    income_statement = bool(re.search(r"(?:net\s+income|net\s+loss|profit\s+for\s+the|statements?\s+of\s+(?:operations|income|profit))", plain_text, re.IGNORECASE))
    cash_flow = bool(re.search(r"cash\s+flows?|operating\s+activities", plain_text, re.IGNORECASE))
    return {
        "balance_sheet": balance_sheet,
        "income_statement": income_statement,
        "cash_flow": cash_flow,
        "complete": bool(balance_sheet and income_statement and cash_flow),
    }


def extract_filing_claim_text_evidence(plain_text: str) -> dict:
    """Deterministically extract preferred/NCI evidence from audited annual-report text.

    A keyword non-match is never treated as a verified zero or as economic inapplicability. Absence
    yields either ``independently_corroborated_absence`` (only when the supplied document contains
    complete primary financial statements and the claim term is absent from the full document, or
    every term mention is scoped outside the balance-sheet/equity statement section -- see
    :func:`_out_of_scope_mention_reasons`),
    ``incomplete_document_extraction`` when the statement structure is incomplete, or
    ``no_disclosure_detected`` when the term appears without extractable zero/value evidence.
    Corroborated absence is never a numeric zero: ``value_m`` stays ``None``.
    """
    plain_text = re.sub(r"\s+", " ", plain_text or "")
    evidence: dict = {}
    markers = _statement_completeness_markers(plain_text)
    nci_term_present = bool(_NCI_FINANCIAL_TERM.search(plain_text))
    preferred_term_present = bool(_PREFERRED_FINANCIAL_TERM.search(plain_text))
    short_term_investment_term = re.compile(
        r"\bshort[- ]term\s+investments?\b|\bmarketable\s+securities\b|\bavailable[- ]for[- ]sale\b|"
        r"\bheld[- ]to[- ]maturity\b",
        re.IGNORECASE,
    )
    short_term_investment_term_present = bool(short_term_investment_term.search(plain_text))
    conflicting_claim_hits: list[str] = []
    for _pattern in _CONFLICTING_CLAIM_TERMS:
        _hit = _pattern.search(plain_text)
        if _hit:
            conflicting_claim_hits.append(_hit.group(0))

    # Equity section detection (used as corroborating composition evidence for preferred claims).
    # Prefer an explicit balance-sheet equity heading ("Stockholders' equity:" followed by the
    # equity components); fall back to the wider window search for documents without that colon.
    section = ""
    section_start: int | None = None
    section_end: int | None = None
    balance_sheet_start: int | None = None
    for match in re.finditer(r"(?:stockholders|shareholders|shareowners)\s*'?\s*equity\s*[:\-]", plain_text, re.IGNORECASE):
        forward = plain_text[match.start() : match.start() + 2200]
        if re.search(r"common\s+stock|share\s+capital|ordinary\s+shares", forward, re.IGNORECASE) and re.search(
            r"retained\s+earnings|additional\s+paid|share\s+premium|accumulated\s+other", forward, re.IGNORECASE
        ):
            heading = re.search(
                r"consolidated\s+statements?\s+of\s+(?:operations|income|profit|cash|comprehensive|financial\s+position)"
                r"|statements?\s+of\s+(?:operations|income|cash\s+flows?)",
                plain_text[match.start() + 50 : match.start() + 2200],
                re.IGNORECASE,
            )
            section_end = match.start() + 50 + heading.start() if heading else match.start() + 2200
            section = plain_text[match.start() : min(section_end, match.start() + 1400)]
            section_start = match.start()
            balance_sheet_start = match.start()
            break
    if section_start is None:
        equity_mentions = [m.start() for m in re.finditer(r"(?:total\s+)?(?:stockholders|shareholders|shareowners)\s*'?\s*equity", plain_text, re.IGNORECASE)]
        for position in equity_mentions:
            start = max(0, position - 2800)
            window = plain_text[start : position + 3200]
            if re.search(r"common\s+stock|share\s+capital|ordinary\s+shares", window, re.IGNORECASE) and re.search(
                r"retained\s+earnings|additional\s+paid|share\s+premium|accumulated\s+other", window, re.IGNORECASE
            ):
                section = window
                section_start, section_end = start, position + 3200
                break
        if section_start is None and equity_mentions:
            start = max(0, equity_mentions[-1] - 3500)
            section = plain_text[start : equity_mentions[-1] + 500]
            section_start, section_end = start, equity_mentions[-1] + 500
    # A complete equity section must show both the share-capital class and the
    # total equity subtotal; a window that merely mentions common stock does not
    # corroborate the absence of another equity class.
    equity_section_complete = bool(
        section
        and re.search(r"common\s+stock|share\s+capital|ordinary\s+shares", section, re.IGNORECASE)
        and re.search(r"total\s+(?:stockholders|shareholders|shareowners)\s*'?\s*equity|total\s+equity", section, re.IGNORECASE)
    )

    def _in_equity_section(position: int) -> bool:
        return bool(section_start is not None and section_end is not None and section_start <= position < section_end)

    def _scoped_mentions(pattern, claim: str) -> tuple[list, list, list]:
        mentions = list(pattern.finditer(plain_text))
        in_section = [m for m in mentions if _in_equity_section(m.start())]
        reasons_by_mention = [_out_of_scope_mention_reasons(plain_text, m.start(), claim=claim, balance_sheet_start=balance_sheet_start) if not _in_equity_section(m.start()) else [] for m in mentions]
        return mentions, in_section, reasons_by_mention

    # Preferred stock evidence.
    matched_zero = False
    for pattern in _PREFERRED_ZERO_PATTERNS:
        match = re.search(pattern, plain_text, re.IGNORECASE)
        if match:
            evidence["preferred_stock"] = {
                "status": "explicitly_zero",
                "basis": "annual report disclosure: preferred/preference shares issued or outstanding are zero",
                "snippet": plain_text[max(0, match.start() - 100) : match.end() + 160][:400],
                "source": "annual_filing_text",
                "value_m": 0.0,
                "document_complete": markers["complete"],
            }
            matched_zero = True
            break
    if not matched_zero:
        pref_mentions, pref_in_section, pref_reasons = _scoped_mentions(_PREFERRED_FINANCIAL_TERM, "preferred_stock")
        preferred_in_section = bool(pref_in_section)
        preferred_outside = bool(pref_mentions and not preferred_in_section)
        all_out_of_scope = bool(pref_mentions and not pref_in_section and all(pref_reasons))
        if pref_mentions and markers["complete"] and equity_section_complete and all_out_of_scope:
            first = pref_mentions[0]
            reasons = sorted({reason for row in pref_reasons for reason in row})
            evidence["preferred_stock"] = {
                "status": "independently_corroborated_absence",
                "basis": (
                    "complete audited primary statements and balance-sheet equity composition contain no "
                    "preferred/preference share class; preferred/preference terminology appears only in "
                    f"out-of-scope mention(s) ({len(pref_mentions)}; {', '.join(reasons)}) outside the "
                    "balance-sheet/equity statement section; absence corroborated by complete disclosure "
                    "structure, not treated as a verified numeric zero"
                ),
                "snippet": plain_text[max(0, first.start() - 180) : first.end() + 220][:400],
                "source": "annual_filing_text_complete_disclosure_review",
                "value_m": None,
                "document_complete": True,
                "equity_section_complete": True,
                "term_outside_equity_section": True,
                "term_in_equity_section": False,
                "out_of_scope_mention_count": len(pref_mentions),
                "out_of_scope_reasons": reasons,
                "equity_section_snippet": section[:350],
            }
        elif preferred_term_present or preferred_in_section:
            first_snippet = ""
            if pref_mentions:
                m0 = pref_mentions[0]
                first_snippet = plain_text[max(0, m0.start() - 120) : m0.end() + 180][:400]
            evidence["preferred_stock"] = {
                "status": "no_disclosure_detected",
                "basis": (
                    "preferred/preference share terminology appears in the annual report"
                    + (" outside the selected equity section" if preferred_outside else "")
                    + " but no explicit zero or outstanding value evidence was extracted"
                ),
                "snippet": first_snippet or (section or plain_text)[:350],
                "source": "annual_filing_text",
                "value_m": None,
                "term_outside_equity_section": preferred_outside,
                "term_in_equity_section": preferred_in_section,
                "document_complete": markers["complete"],
            }
        elif not markers["complete"] or not equity_section_complete:
            evidence["preferred_stock"] = {
                "status": "incomplete_document_extraction",
                "basis": ("preferred share term absent from incomplete document/equity-section extraction; absence cannot establish zero or inapplicability"),
                "snippet": (section or plain_text)[:300],
                "source": "annual_filing_text_absence_review",
                "value_m": None,
                "document_complete": markers["complete"],
                "equity_section_complete": equity_section_complete,
            }
        else:
            evidence["preferred_stock"] = {
                "status": "independently_corroborated_absence",
                "basis": (
                    "complete audited primary statements and balance-sheet equity composition contain no "
                    "preferred/preference share class or term; absence corroborated by complete disclosure structure, "
                    "not treated as a verified numeric zero"
                ),
                "snippet": section[:350],
                "source": "annual_filing_text_complete_disclosure_review",
                "value_m": None,
                "document_complete": True,
                "equity_section_complete": True,
            }

    # Minority / non-controlling interest evidence.
    matched_nci_zero = False
    for pattern in _NCI_EXPLICIT_ZERO_PATTERNS:
        match = re.search(pattern, plain_text, re.IGNORECASE)
        if match:
            snippet = plain_text[max(0, match.start() - 100) : match.end() + 160][:400]
            if "not material" in snippet.casefold():
                # A qualitative "not material" statement alone does not bound the
                # claim.  Only an explicit quantitative bound in the surrounding
                # disclosure supports evidence_bounded_immaterial; otherwise the
                # claim stays unresolved (never resolved on prose alone).
                bound_window = plain_text[max(0, match.start() - 200) : match.end() + 320]
                bound_match = _QUANTITATIVE_BOUND_PATTERN.search(bound_window)
                quantitative_bound_m = None
                bound_text = None
                if bound_match:
                    bound_text = bound_match.group(0)
                    amount_text = bound_match.group(1) or bound_match.group(3)
                    unit_text = (bound_match.group(2) or bound_match.group(4) or "").casefold()
                    if amount_text:
                        try:
                            amount = float(amount_text.replace(",", ""))
                            quantitative_bound_m = amount * 1000.0 if unit_text.startswith("billion") else amount
                        except ValueError:
                            quantitative_bound_m = None
                if bound_match and (quantitative_bound_m is not None or bound_match.group(5) is not None):
                    evidence["minority_interest"] = {
                        "status": "evidence_bounded_immaterial",
                        "basis": f"annual report states noncontrolling/minority interests are not material with an explicit quantitative bound ({bound_text})",
                        "snippet": snippet,
                        "source": "annual_filing_text",
                        "value_m": None,
                        "quantitative_bound_m": quantitative_bound_m,
                        "quantitative_bound_text": bound_text,
                        "document_complete": markers["complete"],
                    }
                else:
                    evidence["minority_interest"] = {
                        "status": "unresolved_material_uncertainty",
                        "basis": (
                            "annual report states noncontrolling/minority interests are qualitatively "
                            "'not material' without a defensible quantitative bound; qualitative "
                            "immateriality prose alone leaves the claim unresolved"
                        ),
                        "snippet": snippet,
                        "source": "annual_filing_text",
                        "value_m": None,
                        "document_complete": markers["complete"],
                    }
            else:
                evidence["minority_interest"] = {
                    "status": "explicitly_zero",
                    "basis": "annual report disclosure: no noncontrolling/minority interests",
                    "snippet": snippet,
                    "source": "annual_filing_text",
                    "value_m": 0.0,
                    "document_complete": markers["complete"],
                }
            matched_nci_zero = True
            break
    if not matched_nci_zero:
        nci_mentions, nci_in_section, nci_reasons = _scoped_mentions(_NCI_FINANCIAL_TERM, "minority_interest")
        all_nci_out_of_scope = bool(nci_mentions and not nci_in_section and all(nci_reasons))
        if nci_mentions and markers["complete"] and equity_section_complete and all_nci_out_of_scope:
            first = nci_mentions[0]
            reasons = sorted({reason for row in nci_reasons for reason in row})
            evidence["minority_interest"] = {
                "status": "independently_corroborated_absence",
                "basis": (
                    "complete audited primary statements and balance-sheet equity composition contain no "
                    "noncontrolling/minority interest line; noncontrolling/minority terminology appears only in "
                    f"out-of-scope mention(s) ({len(nci_mentions)}; {', '.join(reasons)}) outside the financial "
                    "statements/balance-sheet equity section; absence corroborated by complete disclosure "
                    "structure, not treated as a verified numeric zero"
                ),
                "snippet": plain_text[max(0, first.start() - 180) : first.end() + 220][:400],
                "source": "annual_filing_text_complete_disclosure_review",
                "value_m": None,
                "document_complete": True,
                "equity_section_complete": True,
                "term_outside_equity_section": True,
                "term_in_equity_section": False,
                "out_of_scope_mention_count": len(nci_mentions),
                "out_of_scope_reasons": reasons,
                "equity_section_snippet": section[:350],
            }
        elif nci_term_present:
            first_snippet = None
            if nci_mentions:
                m0 = nci_mentions[0]
                first_snippet = plain_text[max(0, m0.start() - 120) : m0.end() + 180][:400]
            evidence["minority_interest"] = {
                "status": "no_disclosure_detected",
                "basis": (
                    "annual report mentions noncontrolling/minority interest terminology (including possible alternative wording) but no explicit zero, balance, or reconciliation was extracted"
                ),
                "snippet": first_snippet,
                "source": "annual_filing_text",
                "value_m": None,
                "document_complete": markers["complete"],
                "term_in_equity_section": bool(nci_in_section),
                "term_outside_equity_section": bool(nci_mentions and not nci_in_section),
            }
        elif not markers["complete"] or not equity_section_complete:
            evidence["minority_interest"] = {
                "status": "incomplete_document_extraction",
                "basis": ("noncontrolling/minority interest term absent from incomplete primary-statement/equity-section extraction; absence cannot establish zero or inapplicability"),
                "snippet": None,
                "source": "annual_filing_text_absence_review",
                "value_m": None,
                "document_complete": markers["complete"],
                "equity_section_complete": equity_section_complete,
            }
        else:
            evidence["minority_interest"] = {
                "status": "independently_corroborated_absence",
                "basis": (
                    "complete audited primary statements contain no noncontrolling/minority interest term, line or note; "
                    "absence corroborated by complete disclosure structure, not treated as a verified numeric zero"
                ),
                "snippet": None,
                "source": "annual_filing_text_complete_disclosure_review",
                "value_m": None,
                "document_complete": True,
                "equity_section_complete": True,
            }

    # Conflicting redeemable/mezzanine/temporary-equity terminology defeats a
    # resolved absence/zero determination for the related claim: such claims are
    # outstanding senior/minority claims presented outside permanent equity and
    # must stay unresolved until amount and bridge treatment are established.
    if conflicting_claim_hits:
        for _claim, _markers in (
            ("minority_interest", ("redeemable", "noncontrolling", "minority", "mezzanine", "temporary")),
            ("preferred_stock", ("redeemable", "preferred", "preference", "mezzanine", "temporary")),
        ):
            _record = evidence.get(_claim) or {}
            if _record.get("status") in {"independently_corroborated_absence", "evidence_bounded_immaterial", "explicitly_zero"}:
                _relevant = [hit for hit in conflicting_claim_hits if any(marker in hit.casefold() for marker in _markers)]
                if _relevant:
                    evidence[_claim] = {
                        **_record,
                        "status": "conflicting",
                        "basis": (
                            f"conflicting claim terminology present ({'; '.join(sorted(set(_relevant)))}): "
                            "redeemable/mezzanine/temporary-equity claim defeats absence/zero determination; claim stays unresolved"
                        ),
                        "value_m": None,
                        "conflicting_claim_terms": sorted(set(_relevant)),
                    }

    if "short_term_investments" not in evidence:
        embedded = re.search(
            r"(?:other\s+current\s+assets[^.]{0,240}short-term\s+investments|short-term\s+investments[^.]{0,240}other\s+current\s+assets)",
            plain_text,
            re.IGNORECASE,
        )
        if embedded:
            evidence["short_term_investments"] = {
                "status": "already_included_elsewhere",
                "basis": (
                    "annual report discloses short-term investments within other current assets rather than as a "
                    "separate balance-sheet line; included in reported current assets and not separately added"
                ),
                "snippet": plain_text[max(0, embedded.start() - 80) : embedded.end() + 140][:360],
                "source": "annual_filing_text",
                "value_m": None,
            }
    # Short-term investments absence: only when the supplied document contains complete
    # primary statements and contains no short-term investment / marketable-securities
    # terminology anywhere. Recorded as corroborated absence (value None), never numeric zero.
    if not short_term_investment_term_present and markers["complete"]:
        evidence["short_term_investments"] = {
            "status": "independently_corroborated_absence",
            "basis": (
                "complete audited primary statements and notes contain no short-term investments, "
                "marketable securities, available-for-sale or held-to-maturity disclosures; "
                "absence corroborated by complete disclosure structure with cash and equivalents only, "
                "not treated as a verified numeric zero"
            ),
            "snippet": (section or plain_text)[:350],
            "source": "annual_filing_text_complete_disclosure_review",
            "value_m": None,
            "document_complete": True,
            "term_in_document": False,
        }

    return evidence


def _extract_notes_payable_segment_total(plain_text: str) -> dict | None:
    """Recover consolidated notes-payable total from a segment breakdown in a debt note.

    Some issuers report no structured debt tag but disclose, under a
    "Notes payable and other borrowings:" heading, mutually exclusive segment
    components (first numeric column = latest balance-sheet date), with the same
    component values repeated as segment sub-lines on the consolidated balance
    sheet. The total is accepted only when both segment components are present,
    neither is labelled a total, "in millions" precedes the heading, and each
    component value is corroborated by a balance-sheet occurrence of the same
    label. Incomplete maturity schedules are never summed.
    """
    # Every heading occurrence is tried: multi-year summary tables reuse the same
    # label with older first-column values, which must fail corroboration and
    # fall through to the dated debt-note/balance-sheet occurrence.
    for heading in re.finditer(r"Notes payable and other borrowings\s*:", plain_text, re.IGNORECASE):
        if "in millions" not in plain_text[max(0, heading.start() - 1500) : heading.start()].casefold():
            continue
        window = plain_text[heading.end() : heading.end() + 900]
        stop = re.search(r"December 31,\s*20\d{2}", window)
        # Segment rows precede any subsequent-year comparative heading in the note table.
        components: list[dict] = []
        seen_labels: set[str] = set()
        for match in re.finditer(r"([A-Z][A-Za-z][A-Za-z ,&\-\']{1,60}?)\s+\$?\s*([\d,]+(?:\.\d+)?)", window):
            label = re.sub(r"\s+", " ", match.group(1)).strip(" ,-—")
            if not label or label.casefold() in seen_labels or "total" in label.casefold():
                continue
            if stop is not None and match.start() > stop.start() and components:
                break
            try:
                value = float(match.group(2).replace(",", ""))
            except ValueError:
                continue
            if value <= 0:
                continue
            seen_labels.add(label.casefold())
            components.append({"label": label, "value_m": value})
            if len(components) >= 2:
                break
        if len(components) != 2:
            continue
        # Balance-sheet corroboration: each component value must also appear directly
        # after the same label in the consolidated balance-sheet segment sub-lines.
        corroborated = True
        for component in components:
            value_text = f"{component['value_m']:,.0f}" if float(component["value_m"]).is_integer() else str(component["value_m"])
            if not re.search(rf"Notes payable and other borrowings\s+\$?\s*{re.escape(value_text)}\b", plain_text, re.IGNORECASE):
                corroborated = False
                break
        if not corroborated:
            continue
        total = components[0]["value_m"] + components[1]["value_m"]
        return {
            "value_m": total,
            "basis": (
                "consolidated notes payable and other borrowings recovered from the dated debt-note "
                "segment breakdown (mutually exclusive segment components, latest column) corroborated "
                "by the same segment sub-lines on the consolidated balance sheet; parent-only debt and "
                "incomplete maturity schedules are not included"
            ),
            "snippet": plain_text[heading.start() : heading.end() + 420][:560],
            "source": "annual_filing_text_debt_note",
            "scope": "consolidated_notes_payable_and_other_borrowings_segment_sum",
            "components": components,
            "period_end": None,
        }
    return None


def _extract_no_borrowings_text(plain_text: str) -> dict | None:
    """Extract an explicit funded-borrowings-outstanding-zero disclosure from filing text.

    The statement is scoped to funded borrowings under the disclosed facility:
    letters of credit/guarantees mentioned alongside it are contingent items, not
    funded debt, and are recorded as excluded scope rather than asserted zero.
    """
    patterns = (
        r"no\s+borrowings\s+(?:were\s+)?outstanding",
        r"had\s+no\s+borrowings\s+outstanding",
        r"no\s+outstanding\s+borrowings",
    )
    for pattern in patterns:
        match = re.search(pattern, plain_text, re.IGNORECASE)
        if not match:
            continue
        before = plain_text[max(0, match.start() - 320) : match.start()]
        as_of_text = None
        for date_match in re.finditer(r"[Aa]s of ([A-Z][a-z]+ \d{1,2}, \d{4})", before):
            as_of_text = date_match.group(1)
        after = plain_text[match.end() : match.end() + 260]
        excluded_match = re.search(r"other than(?P<scope>(?:(?!\.\s).){0,180})", after, re.IGNORECASE)
        return {
            "value_m": 0.0,
            "basis": (
                "annual filing text explicitly states no funded borrowings were outstanding"
                + (f" as of {as_of_text}" if as_of_text else "")
                + "; letters of credit/guarantees in the same disclosure are contingent scope excluded from funded debt, not asserted zero"
            ),
            "snippet": plain_text[max(0, match.start() - 180) : match.end() + 220][:460],
            "source": "annual_filing_text",
            "scope": "funded_borrowings_outstanding_zero_under_disclosed_facility",
            "as_of_text": as_of_text,
            "excluded_contingent_scope": excluded_match.group(0) if excluded_match else None,
            "requires_structured_zero_corroboration": True,
        }
    return None


def _funded_debt_zero_corroborated(target: dict, record: dict, facts: dict | None = None) -> bool:
    """Require a compatible structured explicit zero before promoting a text zero to total debt.

    Corroboration needs an observed zero on a scoped borrowing component
    (OtherBorrowings or ShortTermBorrowings) at a period_end not older than the
    text statement date, and no nonzero debt component anywhere in the package.
    """
    facts = facts if isinstance(facts, dict) else {}
    for key in ("long_term_debt", "short_term_debt", "debt_and_capital_leases", "other_borrowings", "short_term_borrowings"):
        value = _num(target.get(key))
        if value is not None and value != 0.0:
            return False
        row = facts.get(key)
        if isinstance(row, dict):
            row_value = _num(row.get("value_m"))
            if row_value is not None and row_value != 0.0:
                return False
    text_date = None
    as_of_text = str(record.get("as_of_text") or "")
    if as_of_text:
        try:
            text_date = datetime.strptime(as_of_text, "%B %d, %Y").date()
        except ValueError:
            text_date = None
    for key in ("other_borrowings", "short_term_borrowings"):
        row = facts.get(key) if isinstance(facts.get(key), dict) else None
        period_text = str((row or {}).get("period_end") or "") if row else ""
        value = _num(target.get(key))
        if value is None and row is not None:
            value = _num(row.get("value_m"))
        if value is None or value != 0.0:
            continue
        if text_date is not None and period_text:
            period_date = _parse_iso_date(period_text)
            if period_date is not None and period_date < text_date:
                continue
        return True
    return False


def extract_filing_text_numeric_observations(plain_text: str) -> dict:
    """Recover simple balance-sheet numeric observations from audited text tables (millions).

    The short-term-investments patterns keep their per-match "in millions" unit
    check; the debt-note segment sum checks units before its heading, and an
    explicit no-borrowings statement needs no unit. A document-level in-millions
    gate must not suppress those scoped debt observations (e.g. filers whose
    statements are presented in thousands).
    """
    result: dict = {}
    for metric, pattern in (
        ("short_term_investments", r"Marketable\s+securities\s+\$?\s*([\d,]+)"),
        ("short_term_investments", r"Short-term\s+investments\s+\$?\s*([\d,]+)"),
    ):
        for match in re.finditer(pattern, plain_text, re.IGNORECASE):
            snippet = plain_text[max(0, match.start() - 160) : match.end() + 200]
            if "in millions" not in snippet.casefold() and "in millions" not in plain_text[max(0, match.start() - 1200) : match.start()].casefold():
                continue
            try:
                value = float(match.group(1).replace(",", ""))
            except ValueError:
                continue
            if value <= 0:
                continue
            result.setdefault(
                metric,
                {
                    "value_m": value,
                    "basis": "audited balance-sheet line extracted deterministically from annual report text (millions)",
                    "snippet": snippet[:400],
                    "source": "annual_filing_text_table",
                },
            )
            break
    debt_note = _extract_notes_payable_segment_total(plain_text)
    if debt_note is not None:
        result.setdefault("total_debt", debt_note)
    elif "total_debt" not in result:
        no_borrowings = _extract_no_borrowings_text(plain_text)
        if no_borrowings is not None:
            result["total_debt"] = no_borrowings
    return result


def _merge_actuals(
    package: dict,
    fresh_actuals: dict,
    *,
    source_meta: dict,
) -> dict:
    ci = package.setdefault("company_inputs", {})
    actuals = ci.setdefault("actuals", {})
    recovered: list[dict] = []
    conflicts: list[dict] = []
    for key, value in fresh_actuals.items():
        if key in {"claim_statuses", "claim_evidence", "derived_metrics"}:
            continue
        if value is None:
            continue
        existing = actuals.get(key)
        if existing is None:
            actuals[key] = value
            recovered.append({"metric": key, "value_m": value, **source_meta})
        elif isinstance(value, (int, float)) and isinstance(existing, (int, float)):
            tolerance = max(1.0, 0.005 * max(abs(float(value)), abs(float(existing))))
            if abs(float(value) - float(existing)) > tolerance:
                conflicts.append({"metric": key, "existing": existing, "recovered": value})
    fresh_statuses = fresh_actuals.get("claim_statuses") or {}
    statuses = actuals.setdefault("claim_statuses", {})
    for key, status in fresh_statuses.items():
        if key in {"nonoperating_assets", "other_claims"}:
            continue
        if statuses.get(key) in {None, *UNRESOLVED_CLAIM_STATUSES} and status:
            statuses[key] = status
    fresh_evidence = fresh_actuals.get("claim_evidence") or {}
    evidence = actuals.setdefault("claim_evidence", {})
    for key, record in fresh_evidence.items():
        if isinstance(record, dict) and not evidence.get(key):
            evidence[key] = {**record, **source_meta}
    for key in ("liability_reconciliation_basis", "total_liabilities_components", "derived_metrics"):
        if fresh_actuals.get(key) is not None and actuals.get(key) is None:
            actuals[key] = fresh_actuals[key]
    if recovered:
        ci.setdefault("recovered_observations", []).extend(recovered)
    if conflicts:
        ci.setdefault("recovery_conflicts", []).extend(conflicts)
    return {"recovered": recovered, "conflicts": conflicts}


def _filing_document_for_package(package: dict) -> dict:
    ci = package.get("company_inputs") or {}
    filing = ci.get("annual_filing") or (package.get("financial_data_quality") or {}).get("annual_filing") or {}
    return filing if isinstance(filing, dict) else {}


def recover_frozen_financial_evidence(
    document: dict,
    *,
    package: dict | None = None,
    cache_root: str | Path = ".cache/invest/analyze",
    as_of: str | datetime | None = None,
    current_run_timestamp: str | datetime | None = None,
) -> tuple[dict, dict]:
    """Refresh missing observations and claim evidence of a frozen document from cached public facts.

    A historical analysis requires its actual supplied analytical cutoff. Missing or malformed
    cutoffs fail explicitly (no fixed-date fallback). Current-mode callers must provide an
    explicitly established ``current_run_timestamp``.
    """
    load_dotenv()
    corrected = copy.deepcopy(document)
    pkg = package if isinstance(package, dict) else corrected.get("financial_package") or {}
    if package is None:
        corrected["financial_package"] = pkg
    if not isinstance(pkg, dict) or not pkg:
        return corrected, {"executed": False, "reason": "no_financial_package"}
    identity = corrected.get("identity") if isinstance(corrected.get("identity"), dict) else {}
    ci = pkg.setdefault("company_inputs", {})
    fdq = pkg.setdefault("financial_data_quality", {})
    filing = _filing_document_for_package(pkg)
    as_of_raw = as_of if as_of is not None else (corrected.get("as_of") or fdq.get("as_of"))
    cutoff_source = "supplied_analytical_cutoff" if as_of is not None else "document_as_of"
    if as_of_raw is None and current_run_timestamp is not None:
        as_of_raw = current_run_timestamp
        cutoff_source = "explicit_current_run_timestamp"
    recovery = {
        "executed": False,
        "cache_root": str(cache_root),
        "status": "not_started",
        "sec_facts_recovered": [],
        "sec_companyfacts_zero_evidence": [],
        "sec_companyfacts_rejected_zero_evidence": [],
        "sec_companyfacts_applied": [],
        "filing_text_claim_evidence": [],
        "conflicts": [],
        "notes": [],
    }
    if as_of_raw is None:
        recovery["status"] = "missing_analytical_cutoff"
        recovery["notes"].append("missing_analytical_cutoff: no supplied as_of or explicit current_run_timestamp; no fixed-date substitute used")
        ci["financial_evidence_recovery"] = recovery
        corrected.setdefault("financial_evidence_recovery", recovery)
        return corrected, recovery
    try:
        cutoff = as_of_raw if isinstance(as_of_raw, datetime) else datetime.fromisoformat(str(as_of_raw))
        cutoff = cutoff if cutoff.tzinfo else cutoff.replace(tzinfo=UTC)
    except ValueError:
        recovery["status"] = "malformed_analytical_cutoff"
        recovery["notes"].append(f"malformed_analytical_cutoff:{as_of_raw}")
        ci["financial_evidence_recovery"] = recovery
        corrected.setdefault("financial_evidence_recovery", recovery)
        return corrected, recovery
    recovery["cutoff"] = cutoff.isoformat()
    recovery["cutoff_source"] = cutoff_source
    as_of = cutoff
    cik = _text(identity.get("cik") or ci.get("cik") or filing.get("cik"))
    if cik:
        cache_dir = _find_sec_cache_dir(Path(cache_root), cik)
        if cache_dir is not None:
            ticker = _text(identity.get("ticker") or corrected.get("ticker") or cik).lower()
            currency = _text(pkg.get("reporting_currency") or identity.get("reporting_currency") or "USD") or "USD"
            try:
                http = CachedHttpClient(cache_dir=cache_dir, user_agent=sec_user_agent())
                fresh = extract_sec_company_inputs(
                    company_id=ticker,
                    ticker=ticker,
                    cik=cik,
                    reporting_currency=currency,
                    as_of=as_of,
                    http=http,
                )
                fresh_filing = fresh.get("annual_filing") or {}
                original_date = _text(fdq.get("annual_report_date") or filing.get("report_date") or filing.get("period_end"))
                fresh_date = _text(fresh_filing.get("report_date") or fresh_filing.get("period_end"))
                if original_date and fresh_date and original_date != fresh_date:
                    recovery["notes"].append(f"report_date_mismatch:{original_date}!={fresh_date}")
                else:
                    merge = _merge_actuals(
                        pkg,
                        fresh.get("actuals") or {},
                        source_meta={
                            "source": "cached_sec_companyfacts",
                            "cache_dir": str(cache_dir),
                            "form": fresh_filing.get("form"),
                            "period_end": fresh_date,
                        },
                    )
                    recovery["executed"] = True
                    recovery["status"] = "executed"
                    recovery["sec_facts_recovered"] = merge["recovered"]
                    recovery["conflicts"].extend(merge["conflicts"])
                    recovery["sec_cache_dir"] = str(cache_dir)
                    # Keep the period-consistent annual snapshot for reconciliation/claims; legacy
                    # full-research packages may have TTM-bridged income metrics in ``actuals``.
                    ci["reconciliation_actuals"] = copy.deepcopy(fresh.get("actuals") or {})
                    ci["reconciliation_actuals_meta"] = {
                        "source": "cached_sec_companyfacts",
                        "form": fresh_filing.get("form"),
                        "period_end": fresh_date,
                        "cache_dir": str(cache_dir),
                    }
            except Exception as exc:  # pylint: disable=broad-exception-caught
                recovery["notes"].append(f"sec_facts_recovery_failed:{type(exc).__name__}:{str(exc)[:140]}")
    # SEC companyfacts explicit-zero fallback: current-period zero tags only; stale zeros rejected.
    if cik:
        try:
            bridge_period_end = _text(filing.get("report_date") or filing.get("period_end") or fdq.get("annual_report_date")) or None
            sec_zero, sec_rejected, sec_source_url = _load_sec_companyfacts_zero_evidence(Path(cache_root), cik, cutoff, expected_period_end=bridge_period_end)
            recovery["sec_companyfacts_zero_evidence"] = [
                {
                    "claim": claim,
                    "status": record.get("status"),
                    "value_m": record.get("value_m"),
                    "tag": record.get("tag"),
                    "period_end": record.get("period_end"),
                    "form": record.get("form"),
                    "unit": record.get("unit"),
                    "source_url": record.get("source_url") or sec_source_url,
                }
                for claim, record in sec_zero.items()
            ]
            recovery["sec_companyfacts_rejected_zero_evidence"] = sec_rejected
            for rejected_row in sec_rejected:
                recovery["notes"].append(
                    f"sec_companyfacts_zero_rejected:{rejected_row.get('claim')}:{rejected_row.get('tag')}:period_end={rejected_row.get('period_end')}:reason={rejected_row.get('reason')}"
                )
            if sec_zero:
                sec_targets: list[dict] = [ci.setdefault("actuals", {})]
                if isinstance(ci.get("reconciliation_actuals"), dict):
                    sec_targets.append(ci["reconciliation_actuals"])
                for target in sec_targets:
                    target_statuses = target.setdefault("claim_statuses", {})
                    target_evidence = target.setdefault("claim_evidence", {})
                    for claim, record in sec_zero.items():
                        existing_value = target.get(claim)
                        if existing_value is not None and float(existing_value) != 0.0:
                            continue
                        if existing_value is None and target_statuses.get(claim) in {
                            "verified",
                            "verified_zero",
                            "explicitly_zero",
                            "independently_derived",
                        }:
                            continue
                        # Preserve SEC provenance even when a zero value was already present
                        # from generic metric mapping without a claim_evidence record.
                        if existing_value is None:
                            target[claim] = 0.0
                            target_statuses[claim] = "verified_zero"
                        if not target_evidence.get(claim):
                            target_evidence[claim] = dict(record)
                            recovery["sec_companyfacts_applied"].append({"claim": claim, "tag": record.get("tag"), "period_end": record.get("period_end")})
                if recovery["sec_companyfacts_applied"]:
                    recovery["executed"] = True
        except Exception as exc:  # pylint: disable=broad-exception-caught
            recovery["notes"].append(f"sec_companyfacts_zero_failed:{type(exc).__name__}:{str(exc)[:140]}")
    # Cached annual-report text evidence for preferred/NCI disclosures.
    source_url = _text(filing.get("source_url"))
    body = _find_filing_body(Path(cache_root), _text(filing.get("accession")), _text(filing.get("primary_document")), source_url)
    if body is None:
        esef_root = Path(cache_root).parent / "esef"
        if esef_root.exists():
            body = _find_filing_body(esef_root, _text(filing.get("accession")), _text(filing.get("primary_document")), source_url)
    if body is not None:
        try:
            plain_text = _plain_document_text(body)
            text_evidence = extract_filing_claim_text_evidence(plain_text)
            numeric_evidence = extract_filing_text_numeric_observations(plain_text)
            targets = [ci.setdefault("actuals", {})]
            if isinstance(ci.get("reconciliation_actuals"), dict):
                targets.append(ci["reconciliation_actuals"])

            def _package_statements_complete(target: dict) -> bool:
                has_balance = bool(
                    (target.get("total_assets") is not None or target.get("assets") is not None)
                    and (target.get("stockholders_equity") is not None or target.get("equity") is not None or target.get("equity_including_nci") is not None)
                )
                has_income = bool(target.get("revenue") is not None or target.get("operating_income") is not None) and target.get("net_income") is not None
                has_cash_flow = target.get("operating_cash_flow") is not None
                return bool(has_balance and has_income and has_cash_flow)

            for target in targets:
                claim_evidence = target.setdefault("claim_evidence", {})
                statuses = target.setdefault("claim_statuses", {})
                for claim, record in text_evidence.items():
                    current_status = statuses.get(claim)
                    current_value = target.get(claim)
                    if current_value is not None or current_status in {"verified", "verified_zero", "explicitly_zero", "independently_derived"}:
                        continue
                    status = record.get("status")
                    effective = dict(record)
                    if status == "independently_corroborated_absence":
                        statements_complete = _package_statements_complete(target)
                        # equity_including_nci alone is not NCI existence; see _nci_blocking_tags.
                        if claim == "preferred_stock":
                            blocking_tags = _preferred_blocking_tags(target)
                        elif claim == "short_term_investments":
                            blocking_tags = (
                                ["short_term_investments_value_present"]
                                if isinstance(target.get("short_term_investments"), (int, float)) and target.get("short_term_investments") not in (0, 0.0)
                                else []
                            )
                        else:
                            blocking_tags = _nci_blocking_tags(target)
                        corroborated = bool(statements_complete and not blocking_tags)
                        if not corroborated:
                            effective["status"] = "no_disclosure_detected" if blocking_tags else "incomplete_document_extraction"
                            effective["basis"] = "text absence not corroborated by complete package financial statements/tags; retained as unresolved/no-disclosure instead of zero/inapplicable"
                            effective["corroboration_blockers"] = blocking_tags
                            effective["value_m"] = None
                            status = effective["status"]
                    claim_evidence[claim] = {
                        **effective,
                        "filing_body": str(body),
                        "document": _text(filing.get("primary_document")) or None,
                        "source_url": source_url or None,
                        "accession": _text(filing.get("accession")) or None,
                        "form": _text(filing.get("form")) or None,
                        "period_end": _text(filing.get("report_date") or filing.get("period_end")) or None,
                        "locator": f"{source_url}#{claim}" if source_url else str(body),
                    }
                    if status == "explicitly_zero":
                        target[claim] = 0.0
                        statuses[claim] = "verified_zero"
                    elif status in {
                        "economically_inapplicable",
                        "evidence_bounded_immaterial",
                        "independently_corroborated_absence",
                        "no_disclosure_detected",
                        "incomplete_document_extraction",
                        "unresolved_material_uncertainty",
                    }:
                        statuses[claim] = status
                    text_evidence[claim] = effective
            for claim, record in text_evidence.items():
                recovery["filing_text_claim_evidence"].append({"claim": claim, "status": record.get("status"), "value_m": record.get("value_m")})
            for metric, record in numeric_evidence.items():
                for target in targets:
                    if target.get(metric) is None or ((target.get("claim_evidence") or {}).get(metric, {}).get("status") in {"already_included_elsewhere", "missing_and_unresolved"}):
                        if metric == "total_debt" and record.get("requires_structured_zero_corroboration"):
                            if not _funded_debt_zero_corroborated(target, record, ci.get("facts") if isinstance(ci.get("facts"), dict) else None):
                                recovery["notes"].append(
                                    "funded_debt_zero_text_not_corroborated_by_structured_zero:total_debt_text_zero_not_promoted"
                                )
                                continue
                            target[metric] = 0.0
                            target.setdefault("claim_evidence", {})[metric] = {
                                "status": "explicitly_zero",
                                "basis": (
                                    record["basis"]
                                    + "; corroborated by explicit structured zero on a scoped borrowing component "
                                    "(OtherBorrowings/ShortTermBorrowings) at a compatible latest-balance date with no "
                                    "nonzero debt component observed"
                                ),
                                "snippet": record["snippet"],
                                "source": record["source"],
                                "scope": record.get("scope"),
                                "as_of_text": record.get("as_of_text"),
                                "excluded_contingent_scope": record.get("excluded_contingent_scope"),
                                "value_m": 0.0,
                            }
                            target.setdefault("claim_statuses", {})[metric] = "verified_zero"
                            continue
                        target[metric] = record["value_m"]
                        _evidence_record = {
                            "status": "directly_verified",
                            "basis": record["basis"],
                            "snippet": record["snippet"],
                            "source": record["source"],
                            "value_m": record["value_m"],
                        }
                        if record.get("components") is not None:
                            _evidence_record["components"] = record["components"]
                            _evidence_record["scope"] = record.get("scope")
                        _evidence_record["period_end"] = _text(filing.get("report_date") or filing.get("period_end")) or record.get("period_end")
                        target.setdefault("claim_evidence", {})[metric] = _evidence_record
                        target.setdefault("claim_statuses", {})[metric] = "verified"
                recovery.setdefault("filing_text_numeric_observations", []).append({"metric": metric, **record})
            try:
                from .specialized_financials import extract_reit_ffo_affo  # pylint: disable=import-outside-toplevel

                reit_evidence = extract_reit_ffo_affo(plain_text)
                if reit_evidence.get("found") and reit_evidence.get("period_kind") == "annual":
                    for target in targets:
                        for metric_key, source_key in (
                            ("ffo", "ffo_available_to_common_m"),
                            ("affo", "affo_available_to_common_m"),
                            ("normalized_ffo", "normalized_ffo_m"),
                            ("ffo_per_share", "ffo_per_share"),
                            ("affo_per_share", "affo_per_share"),
                        ):
                            if reit_evidence.get(source_key) is not None and target.get(metric_key) is None:
                                target[metric_key] = reit_evidence[source_key]
                        target.setdefault("claim_evidence", {})["reit_specialized"] = {
                            "status": "directly_verified",
                            "basis": reit_evidence.get("ffo_reconciliation", {}).get("basis") or "issuer-reported FFO/AFFO annual disclosure",
                            "source": "annual_filing_text",
                            "value_m": reit_evidence.get("ffo_available_to_common_m"),
                        }
                    pkg.setdefault("specialized_financials", {})["reit_ffo_affo"] = reit_evidence
                    recovery["specialized_reit_evidence"] = reit_evidence
            except Exception as exc:  # pylint: disable=broad-exception-caught
                recovery["notes"].append(f"reit_specialized_extraction_failed:{type(exc).__name__}:{str(exc)[:120]}")
            recovery["filing_body"] = str(body)
            recovery["executed"] = True
        except Exception as exc:  # pylint: disable=broad-exception-caught
            recovery["notes"].append(f"filing_text_recovery_failed:{type(exc).__name__}:{str(exc)[:140]}")
    else:
        recovery["notes"].append("annual_filing_document_not_cached")
    ci["financial_evidence_recovery"] = recovery
    _derive_tax_rate_anchors(ci, recovery)
    # ``package`` may be the caller's live acquisition dict while ``corrected`` began as a
    # deep copy; keep the returned document pointing at the mutated package so recovery-derived
    # facts are not lost (analyze_ticker passes document and package separately).
    corrected["financial_package"] = pkg
    return corrected, recovery


def _derive_tax_rate_anchors(ci: dict, recovery: dict) -> None:
    """Derive missing pretax-income/cash-tax-rate anchors from reported statement identities.

    Some filings omit a standalone pretax-income line in the extracted facts while reporting
    net income and income-tax expense. Pre-tax income then follows the accounting identity
    NetIncome = PretaxIncome - IncomeTaxExpense; the cash-tax-rate anchor uses reported cash
    taxes paid (or the income-tax expense when cash taxes are absent) over that pretax base.
    Only missing anchors are filled, values are range-checked, and provenance is recorded.
    """
    for target_name in ("actuals", "reconciliation_actuals"):
        target = ci.get(target_name)
        if not isinstance(target, dict) or not target:
            continue
        derived: list[str] = []
        pretax = target.get("pretax_income")
        tax = target.get("income_tax_expense")
        net_income = target.get("net_income")
        if pretax is None and isinstance(net_income, (int, float)) and isinstance(tax, (int, float)):
            derived_pretax = float(net_income) + abs(float(tax))
            if derived_pretax > 0:
                target["pretax_income"] = derived_pretax
                pretax = derived_pretax
                target.setdefault("claim_statuses", {})["pretax_income"] = "derived_income_statement_identity"
                derived.append("pretax_income=net_income+income_tax_expense")
        if target.get("cash_tax_rate") is None and isinstance(pretax, (int, float)) and float(pretax) > 0:
            candidates = [
                ("cash_taxes_paid", target.get("cash_taxes_paid")),
                ("income_tax_expense", target.get("income_tax_expense")),
            ]
            for source_name, source_value in candidates:
                if not isinstance(source_value, (int, float)):
                    continue
                rate = abs(float(source_value)) / abs(float(pretax))
                if 0.0 <= rate <= 0.6:
                    target["cash_tax_rate"] = rate
                    target.setdefault("claim_statuses", {})["cash_tax_rate"] = f"derived_tax_rate_from_{source_name}"
                    target["cash_tax_rate_basis"] = f"{source_name}_over_pretax_income"
                    periods = (target.get("metric_periods") or {})
                    target["cash_tax_rate_inputs"] = {
                        "numerator_field": source_name,
                        "numerator": source_value,
                        "denominator_field": "pretax_income",
                        "denominator": pretax,
                        "period": periods.get("pretax_income") or periods.get(source_name) or "annual_unstated",
                    }
                    derived.append(f"cash_tax_rate={source_name}/pretax_income")
                    break
        if derived:
            recovery.setdefault("derived_anchors", []).append({"target": target_name, "derived": derived})


# ---------------------------------------------------------------------------------------------
# Reconciliation hierarchy and non-circular checks
# ---------------------------------------------------------------------------------------------


def _tolerance(left: float, right: float, *, rate: float = _SEC_FACTOR_TOLERANCE) -> float:
    return max(1.0, rate * max(abs(left), abs(right), 1.0))


def _check(
    checks: list[dict],
    *,
    name: str,
    identity: str,
    left: float | None,
    right: float | None,
    circular: bool = False,
    tolerance_rate: float = _SEC_FACTOR_TOLERANCE,
    note: str | None = None,
) -> None:
    if left is None or right is None:
        return
    residual = float(left) - float(right)
    tolerance = _tolerance(float(left), float(right), rate=tolerance_rate)
    relative = abs(residual) / max(abs(float(left)), abs(float(right)), 1.0)
    status = "not_independent_circular" if circular else ("reconciled" if abs(residual) <= tolerance else "material_difference")
    checks.append(
        {
            "check": name,
            "identity": identity,
            "status": status,
            "left_m": round(float(left), 6),
            "right_m": round(float(right), 6),
            "residual_m": round(residual, 6),
            "relative_difference": round(relative, 8),
            "tolerance_m": round(tolerance, 6),
            "tolerance_basis": f"max(1.0m, {tolerance_rate:.1%} of larger side)",
            "material": status == "material_difference",
            "circular": circular,
            "action": "no_plug_applied" if status == "material_difference" else None,
            "note": note,
        }
    )


def reconcile_financial_statements(actuals: dict, *, package: dict | None = None) -> dict:
    """Apply non-circular reconciliation hierarchy and compatible accounting relationships."""
    raw = dict(actuals or {})
    derived_metrics = raw.get("derived_metrics") if isinstance(raw.get("derived_metrics"), dict) else {}
    reported_liabilities = _num(raw.get("total_liabilities") if raw.get("total_liabilities") is not None else raw.get("liabilities"))
    current_liabilities = _num(raw.get("total_current_liabilities"))
    noncurrent_liabilities = _num(raw.get("total_noncurrent_liabilities"))
    component_liabilities = current_liabilities + noncurrent_liabilities if current_liabilities is not None and noncurrent_liabilities is not None else None
    assets = _num(raw.get("total_assets") if raw.get("total_assets") is not None else raw.get("assets"))
    parent_equity = _num(raw.get("stockholders_equity") if raw.get("stockholders_equity") is not None else raw.get("equity"))
    equity_including_nci = _num(raw.get("equity_including_nci"))
    minority = _num(raw.get("minority_interest"))
    temporary_equity = _num(raw.get("temporary_equity"))
    redeemable_nci = _num(raw.get("redeemable_noncontrolling_interest"))
    extra_equity_claims = sum(value for value in (temporary_equity, redeemable_nci) if value is not None)

    def _equity_options() -> list[tuple[float, str]]:
        options: list[tuple[float, str]] = []
        if equity_including_nci is not None:
            options.append((equity_including_nci + extra_equity_claims, "reported_total_equity_including_nci"))
            if minority is not None and abs(equity_including_nci - minority) > 1e-9:
                options.append((equity_including_nci - minority + extra_equity_claims, "parent_portion_of_reported_total_equity"))
        if parent_equity is not None:
            options.append((parent_equity + extra_equity_claims, "reported_parent_equity_only"))
            if minority is not None:
                options.append((parent_equity + minority + extra_equity_claims, "reported_parent_equity_plus_nci"))
        return options

    total_equity = None
    equity_basis = None
    checks: list[dict] = []
    liability_record: dict
    balance_sheet_reconciled = False
    balance_sheet_grade = "E"
    liabilities_for_identity = reported_liabilities if reported_liabilities is not None else component_liabilities
    liabilities_status = "directly_verified" if reported_liabilities is not None else ("independently_derived" if component_liabilities is not None else "identity_only_derived")
    liabilities_basis = (
        "direct_reported_liabilities" if reported_liabilities is not None else ("independent_component_reconstruction" if component_liabilities is not None else "identity_only_derivation")
    )
    if assets is not None and liabilities_for_identity is not None:
        options = _equity_options()
        chosen = None
        for total_equity_candidate, basis in options:
            residual = assets - (liabilities_for_identity + total_equity_candidate)
            if abs(residual) <= _tolerance(assets, liabilities_for_identity + total_equity_candidate):
                chosen = (total_equity_candidate, basis, residual)
                break
        if chosen is not None:
            total_equity, equity_basis, _residual = chosen
            if reported_liabilities is not None:
                balance_sheet_grade = "A"
                balance_sheet_reconciled = True
            else:
                balance_sheet_grade = "B"
                balance_sheet_reconciled = True
        else:
            total_equity, equity_basis = options[0] if options else (None, "missing_equity")
        check_name = "balance_sheet_assets_equals_liabilities_plus_equity" if reported_liabilities is not None else "balance_sheet_assets_equals_component_liabilities_plus_equity"
        identity = "Assets = TotalLiabilities + TotalEquity" if reported_liabilities is not None else "Assets = (CurrentLiabilities + NoncurrentLiabilities) + TotalEquity"
        _check(
            checks,
            name=check_name,
            identity=identity,
            left=assets,
            right=liabilities_for_identity + total_equity if total_equity is not None else None,
            note=f"equity_basis={equity_basis}",
        )
        if not balance_sheet_reconciled:
            balance_sheet_grade = "E"
            balance_sheet_reconciled = False
    elif assets is not None and _equity_options():
        total_equity, equity_basis = _equity_options()[0]
        identity_liabilities = assets - total_equity
        balance_sheet_grade = "D"
        balance_sheet_reconciled = False
        _check(
            checks,
            name="balance_sheet_identity_only_derivation",
            identity="Assets = Liabilities + Equity (liabilities derived solely from identity)",
            left=assets,
            right=identity_liabilities + total_equity,
            circular=True,
            note="identity-only derivation cannot verify its own identity",
        )
        liability_record = {
            "value_m": identity_liabilities,
            "status": "identity_only_derived",
            "grade": "D",
            "basis": "identity_only_derivation",
            "reconciliation_status": "identity_only_not_independent",
            "components": None,
            "derived_from_identity": True,
        }
        liabilities_status = "identity_only_derived"
        liabilities_basis = "identity_only_derivation"
    else:
        balance_sheet_grade = "E"

    if "liability_record" not in locals():
        if reported_liabilities is not None:
            liability_record = {
                "value_m": reported_liabilities,
                "status": liabilities_status,
                "grade": balance_sheet_grade,
                "basis": liabilities_basis,
                "reconciliation_status": "reconciled" if balance_sheet_reconciled else "material_difference",
                "components": None,
                "derived_from_identity": False,
            }
        elif component_liabilities is not None:
            liability_record = {
                "value_m": component_liabilities,
                "status": "independently_derived",
                "grade": balance_sheet_grade,
                "basis": "independent_component_reconstruction",
                "reconciliation_status": "reconciled" if balance_sheet_reconciled else "material_difference",
                "components": {"current_liabilities_m": current_liabilities, "noncurrent_liabilities_m": noncurrent_liabilities},
                "derived_from_identity": False,
                "components_tags": raw.get("total_liabilities_components"),
            }
        else:
            liability_record = {
                "value_m": None,
                "status": "missing_and_unresolved",
                "grade": "E",
                "basis": "missing_liabilities_assets_or_equity",
                "reconciliation_status": "unresolved",
                "components": None,
                "derived_from_identity": False,
            }
    # Component subtotal relationship (independent when total liabilities is directly reported).
    if reported_liabilities is not None and component_liabilities is not None:
        _check(
            checks,
            name="liabilities_total_equals_current_plus_noncurrent",
            identity="TotalLiabilities = CurrentLiabilities + NoncurrentLiabilities",
            left=reported_liabilities,
            right=component_liabilities,
        )

    # Additional compatible balance-sheet relationships.
    if parent_equity is not None and minority is not None and equity_including_nci is not None:
        # If minority was derived from total-parent (or nci was absent), this is circular.
        derived_minority = (raw.get("claim_evidence") or {}).get("minority_interest", {}).get("basis", "") if isinstance(raw.get("claim_evidence"), dict) else ""
        circular = "total equity including NCI minus reported parent equity" in str(derived_minority).lower()
        _check(
            checks,
            name="equity_parent_nci_reconciles_to_total_equity",
            identity="ParentEquity + MinorityInterest = TotalEquityIncludingNCI",
            left=equity_including_nci,
            right=parent_equity + minority,
            circular=circular,
            note="NCI derived from equity subtotal difference is non-circular evidence for the NCI value but cannot independently validate the total equity subtotal",
        )
    if parent_equity is not None and minority is not None and temporary_equity is not None and equity_including_nci is not None:
        _check(
            checks,
            name="equity_redeemable_and_nci_reconcile",
            identity="ParentEquity + MinorityInterest + TemporaryEquity = TotalEquity",
            left=equity_including_nci,
            right=parent_equity + minority + temporary_equity,
            circular=False,
        )

    # Financial debt components (never total liabilities).
    debt_total = _num(raw.get("total_debt"))
    short_debt = _num(raw.get("short_term_borrowings") if raw.get("short_term_borrowings") is not None else raw.get("short_term_debt"))
    current_financial = _num(raw.get("current_financial_debt"))
    long_term_debt = _num(raw.get("long_term_financial_debt") if raw.get("long_term_financial_debt") is not None else raw.get("long_term_debt"))
    if debt_total is not None and (current_financial is not None and long_term_debt is not None):
        circular = "current_debt_and_leases + noncurrent_debt_and_leases" in str(raw.get("derived_metrics", {}).get("total_debt", "")).lower()
        _check(
            checks,
            name="debt_total_equals_current_plus_long_term",
            identity="TotalFinancialDebt = CurrentFinancialDebt + LongTermFinancialDebt",
            left=debt_total,
            right=current_financial + long_term_debt,
            circular=circular,
        )
    if debt_total is not None and short_debt is not None and long_term_debt is not None:
        _check(
            checks,
            name="debt_total_equals_short_term_plus_long_term",
            identity="TotalFinancialDebt = ShortTermBorrowings + LongTermDebt",
            left=debt_total,
            right=short_debt + long_term_debt,
        )

    # Income statement relationships, only where observations are directly/reported compatible.
    revenue = _num(raw.get("revenue"))
    cost = _num(raw.get("cost_of_revenue"))
    gross_profit = _num(raw.get("gross_profit"))
    if revenue is not None and cost is not None and gross_profit is not None:
        circular = bool(derived_metrics.get("gross_profit"))
        _check(
            checks,
            name="gross_profit_equals_revenue_minus_cost",
            identity="GrossProfit = Revenue - CostOfRevenue",
            left=gross_profit,
            right=revenue - abs(cost),
            circular=circular,
            note="derived gross profit is not used to validate its own derivation" if circular else None,
        )
    pretax = _num(raw.get("pretax_income"))
    tax = _num(raw.get("income_tax_expense"))
    net_income = _num(raw.get("net_income"))
    if pretax is not None and tax is not None and net_income is not None:
        circular = bool(derived_metrics.get("net_income"))
        _check(
            checks,
            name="net_income_equals_pretax_minus_tax",
            identity="NetIncome = PretaxIncome - IncomeTaxExpense",
            left=net_income,
            right=pretax - abs(tax),
            circular=circular,
        )
    attributable = _num(raw.get("net_income_attributable"))
    nci_income = _num(raw.get("noncontrolling_interest_income"))
    if net_income is not None and attributable is not None and nci_income is not None:
        _check(
            checks,
            name="net_income_attribution_reconciles",
            identity="NetIncome = AttributableToParent + AttributableToNCI",
            left=net_income,
            right=attributable + nci_income,
        )

    # Cash flow statement reconciliation where all flows and cash balance change are available.
    operating_cf = _num(raw.get("operating_cash_flow"))
    investing_cf = _num(raw.get("investing_cash_flow"))
    financing_cf = _num(raw.get("financing_cash_flow"))
    fx_effect = _num(raw.get("fx_effect_on_cash"))
    if None not in (operating_cf, investing_cf, financing_cf):
        net_flows = operating_cf + investing_cf + financing_cf + (fx_effect or 0.0)
        checks.append(
            {
                "check": "cash_flow_components_computed",
                "identity": "OperatingCF + InvestingCF + FinancingCF + FX = NetCashChange",
                "status": "computed_not_validated_without_beginning_ending_cash",
                "net_cash_change_m": round(net_flows, 6),
                "fx_effect_m": fx_effect,
                "material": False,
                "circular": False,
                "note": "beginning/ending cash balance reconciliation is only claimed when both observations exist",
            }
        )

    # Cash and investments: detect combined concept double count.
    cash = _num(raw.get("cash_and_equivalents"))
    short_investments = _num(raw.get("short_term_investments"))
    combined = _num(raw.get("cash_and_investments"))
    if combined is not None and cash is not None and short_investments is not None:
        circular = bool(derived_metrics.get("cash_and_investments")) or str(raw.get("cash_and_investments_basis") or "").endswith("derived")
        _check(
            checks,
            name="cash_and_investments_equals_components",
            identity="CashAndInvestments = CashAndEquivalents + ShortTermInvestments",
            left=combined,
            right=cash + short_investments,
            circular=circular,
        )

    material = [row for row in checks if row.get("status") == "material_difference"]
    balance_sheet_check_names = {
        "balance_sheet_assets_equals_liabilities_plus_equity",
        "balance_sheet_assets_equals_component_liabilities_plus_equity",
        "liabilities_total_equals_current_plus_noncurrent",
        "equity_parent_nci_reconciles_to_total_equity",
        "equity_redeemable_and_nci_reconcile",
        "cash_and_investments_equals_components",
    }
    balance_sheet_material = [row for row in material if row.get("check") in balance_sheet_check_names]
    other_material = [row for row in material if row.get("check") not in balance_sheet_check_names]
    independent_ready = bool(balance_sheet_grade in {"A", "B", "C"} and not balance_sheet_material)
    return {
        "balance_sheet_grade": balance_sheet_grade,
        "balance_sheet_reconciled": bool(independent_ready),
        "grade_definitions": {
            "A": "direct_independent_reconciliation",
            "B": "independent_component_reconstruction",
            "C": "independently_corroborated_derivation",
            "D": "identity_only_derivation",
            "E": "inconsistent_or_unresolved",
        },
        "liability_reconciliation": liability_record,
        "checks": checks,
        "material_differences": balance_sheet_material,
        "other_material_differences": other_material,
        "all_statement_material_differences": material,
        "status": "reconciled"
        if not material and balance_sheet_grade in {"A", "B", "C"}
        else (
            "reconciled_balance_sheet_other_differences"
            if independent_ready and material
            else ("material_difference" if balance_sheet_material else ("identity_only" if balance_sheet_grade == "D" else "unresolved"))
        ),
        "independent_reconciliation_ready": independent_ready,
        "equity_basis": equity_basis,
        "lineage": {
            "derived_metrics": derived_metrics,
            "liability_derived_from_identity": bool(liability_record.get("derived_from_identity")),
        },
    }


# ---------------------------------------------------------------------------------------------
# Capital claims, economic treatment, materiality and equity bridge
# ---------------------------------------------------------------------------------------------


def _claim_value_and_status(actuals: dict, claim: str) -> tuple[float | None, str, str]:
    evidence = actuals.get("claim_evidence") if isinstance(actuals.get("claim_evidence"), dict) else {}
    record = evidence.get(claim) if isinstance(evidence.get(claim), dict) else {}
    status = str(record.get("status") or (actuals.get("claim_statuses") or {}).get(claim) or "").strip()
    value = _num(actuals.get(claim))
    if value is None and record.get("value_m") is not None:
        value = _num(record.get("value_m"))
    basis = str(record.get("basis") or "")
    if status in {"explicitly_zero", "verified_zero"}:
        return 0.0, "explicitly_zero", basis
    if status in {
        "economically_inapplicable",
        "already_included_elsewhere",
        "evidence_bounded_immaterial",
        "independently_corroborated_absence",
        "no_disclosure_detected",
        "incomplete_document_extraction",
        "unresolved_material_uncertainty",
    }:
        return None, status, basis
    if status == "independently_derived":
        return value, "independently_derived", basis
    if status in {"conflicting", "stale"}:
        return (None if status == "conflicting" else value), status, basis
    if value is not None:
        return value, ("explicitly_zero" if value == 0 else "directly_verified"), basis
    if status in {"missing_unresolved", "missing_immaterial"}:
        return None, "missing_and_unresolved", basis
    return None, "missing_and_unresolved", basis or "no verified observation or applicability evidence"


def assess_capital_claims(
    document_or_package: dict,
    *,
    valuation: dict | None = None,
    reconciliation: dict | None = None,
) -> dict:
    """Assess material capital claims, overlap/double counting and enterprise-to-equity bridge."""
    document = document_or_package if isinstance(document_or_package, dict) else {}
    package = document.get("financial_package") if isinstance(document.get("financial_package"), dict) else document_or_package
    package = package if isinstance(package, dict) else {}
    ci = package.get("company_inputs") if isinstance(package.get("company_inputs"), dict) else {}
    actuals = ci.get("reconciliation_actuals") if isinstance(ci.get("reconciliation_actuals"), dict) else (ci.get("actuals") if isinstance(ci.get("actuals"), dict) else {})
    quality = package.get("financial_data_quality") if isinstance(package.get("financial_data_quality"), dict) else {}
    valuation = valuation if isinstance(valuation, dict) else document.get("valuation") if isinstance(document.get("valuation"), dict) else {}
    if not actuals:
        return {"claims": {}, "equity_bridge": {"ready": False, "reason": "no_actuals"}, "materiality": {}}

    # Detect business model without importing inline_statements at module import time.
    from ..statements.inline_statements import detect_business_model  # pylint: disable=import-outside-toplevel

    business_model = detect_business_model(actuals, package)

    claims: dict[str, dict] = {}

    def add_claim(name: str, canonical: str, *, treatment: str, applicable: bool = True, overlap: str | None = None, source: str = "financial_package") -> None:
        value, status, basis = _claim_value_and_status(actuals, canonical)
        claims[name] = {
            "canonical_claim": canonical,
            "issuer": (document.get("identity") or {}).get("name") if isinstance(document.get("identity"), dict) else None,
            "reporting_date": quality.get("annual_report_date") or (ci.get("annual_filing") or {}).get("report_date"),
            "currency": package.get("reporting_currency"),
            "scale": "millions",
            "scope": "consolidated",
            "value_m": value,
            "status": status,
            "evidence_basis": basis,
            "applicable": applicable,
            "economic_treatment": treatment,
            "overlap_assessment": overlap or "no_overlap_identified",
            "evidence_strength": "verified"
            if status in {"directly_verified", "explicitly_zero", "independently_derived"}
            else ("bounded" if status == "evidence_bounded_immaterial" else "unresolved"),
            "source": source,
        }

    # Financial debt: total liabilities never substitute for financial debt.
    debt_value = _num(actuals.get("total_debt"))
    debt_basis_record = actuals.get("total_liabilities_components") if isinstance(actuals.get("total_liabilities_components"), dict) else {}
    derived_debt = bool(debt_basis_record) or bool((actuals.get("derived_metrics") or {}).get("total_debt"))
    if debt_value is not None:
        if business_model == "bank":
            debt_treatment = "bank_operating_funding_distinct_from_industrial_gross_debt"
        elif actuals.get("debt_includes_finance_leases") is True:
            debt_treatment = "gross_financial_debt_includes_finance_leases_do_not_deduct_again"
        else:
            debt_treatment = "deduct_gross_financial_debt_in_enterprise_to_equity_bridge_once"
        claims["financial_debt"] = {
            "canonical_claim": "financial_debt",
            "value_m": debt_value,
            "status": "independently_derived" if derived_debt else "directly_verified",
            "evidence_basis": "debt components"
            if derived_debt and not debt_basis_record.get("derived")
            else str((actuals.get("observation_detail") or {}).get("total_debt", {}).get("derived") or "reported financial debt"),
            "applicable": True,
            "economic_treatment": debt_treatment,
            "overlap_assessment": "lease_liabilities_included_in_debt" if actuals.get("debt_includes_finance_leases") is True else "separate_from_lease_liabilities",
            "evidence_strength": "verified" if not derived_debt else "derived",
            "source": "financial_package",
        }
    else:
        claims["financial_debt"] = {
            "canonical_claim": "financial_debt",
            "value_m": None,
            "status": "missing_and_unresolved",
            "evidence_basis": "no financial debt observation; total liabilities are not substituted for financial debt",
            "applicable": True,
            "economic_treatment": "missing_prevents_common_equity_bridge",
            "overlap_assessment": "total_liabilities_excluded_to_prevent_false_equivalence",
            "evidence_strength": "unresolved",
            "source": "financial_package",
        }
    claims["total_liabilities"] = {
        "canonical_claim": "total_liabilities",
        "value_m": _num(actuals.get("total_liabilities")),
        "status": "directly_verified"
        if actuals.get("total_liabilities") is not None
        else ("identity_only_derived" if _num(actuals.get("total_assets")) is not None and _num(actuals.get("stockholders_equity")) is not None else "missing_and_unresolved"),
        "evidence_basis": "accounting presentation total; not financial debt",
        "applicable": True,
        "economic_treatment": "balance_sheet_reconciliation_only_not_valuation_debt",
        "overlap_assessment": "never_substituted_for_financial_debt",
        "evidence_strength": "verified" if actuals.get("total_liabilities") is not None else "unresolved",
        "source": "financial_package",
    }
    add_claim(
        "minority_interest",
        "minority_interest",
        treatment="deduct_parent_common_equity_once_when_enterprise_value_includes_minority_cash_flows",
        overlap="not_in_parent_equity_or_debt",
    )
    add_claim(
        "preferred_stock",
        "preferred_stock",
        treatment="deduct_senior_equity_claim_once_when_outstanding; authorized_unissued_creates_no_obligation",
        overlap="avoid_double_deduction_if_included_in_debt_or_diluted_shares",
    )
    add_claim(
        "lease_liabilities",
        "lease_liabilities"
        if actuals.get("lease_liabilities") is not None
        else ("finance_lease_liabilities" if actuals.get("finance_lease_liabilities") is not None else "operating_lease_liabilities"),
        treatment=(
            "already_included_in_financial_debt"
            if actuals.get("debt_includes_finance_leases") is True
            else (
                "operating_expense_not_ev_claim_for_us_gaap_operating_leases"
                if business_model == "industrial" and str(actuals.get("lease_policy", "")).startswith("US_GAAP")
                else "deduct_lease_liability_once_if_not_in_debt"
            )
        ),
        overlap="included_in_debt_do_not_double_deduct" if actuals.get("debt_includes_finance_leases") is True else "separate_lease_obligation",
    )
    add_claim("cash_and_equivalents", "cash_and_equivalents", treatment="include_unrestricted_cash_once_in_equity_bridge; not automatically excess cash")
    add_claim(
        "short_term_investments",
        "short_term_investments",
        treatment="include_separately_disclosed_short_term_investments_once; avoid adding if combined cash_and_investments used",
    )
    add_claim("restricted_cash", "restricted_cash", treatment="exclude_restricted_cash_from_unrestricted_excess_cash", applicable=actuals.get("restricted_cash") is not None)
    # Cash/investments combined concept: don't count twice.
    combined = _num(actuals.get("cash_and_investments"))
    st_val = _num(actuals.get("short_term_investments"))
    combined_basis = str(actuals.get("cash_and_investments_basis") or "")
    if combined is not None:
        claims["cash_and_investments"] = {
            "canonical_claim": "cash_and_investments",
            "value_m": combined,
            "status": "directly_verified"
            if "derived" not in combined_basis and "cash_only" not in combined_basis
            else ("independently_derived" if st_val is not None else "missing_and_unresolved_short_term_investments"),
            "evidence_basis": combined_basis or "combined balance-sheet concept",
            "applicable": True,
            "economic_treatment": "use_combined_concept_once_do_not_add_cash_and_short_term_investments_again",
            "overlap_assessment": "overlaps_cash_and_short_term_investments",
            "evidence_strength": "verified" if st_val is not None or "reported" in combined_basis else "unresolved",
            "source": "financial_package",
        }
    # Debt-like other obligations if explicitly supplied by notes/valuation.
    for extra in ("pension_deficit", "asset_retirement_obligation", "deferred_acquisition_payments"):
        if actuals.get(extra) is not None:
            add_claim(extra, extra, treatment="deduct_only_with_explicit_obligation_evidence_once")

    # Equity bridge requirement sets by business model.
    priority_keys = _BANK_PRIORITY_CLAIMS if business_model == "bank" else (_REIT_PRIORITY_CLAIMS if business_model == "reit" else _INDUSTRIAL_PRIORITY_CLAIMS)
    unresolved_priority = [key for key in priority_keys if claims.get(key, {}).get("status") in UNRESOLVED_CLAIM_STATUSES]
    debt_status = claims["financial_debt"]["status"]
    cash_status = claims["cash_and_equivalents"]["status"]
    short_inv_status = claims["short_term_investments"]["status"]
    cash_investments_ok = cash_status not in UNRESOLVED_CLAIM_STATUSES and (
        short_inv_status not in UNRESOLVED_CLAIM_STATUSES or claims.get("cash_and_investments", {}).get("status") in {"directly_verified", "independently_derived"}
    )
    bridge_ready = bool(
        debt_status not in UNRESOLVED_CLAIM_STATUSES
        and cash_investments_ok
        and not unresolved_priority
        and (actuals.get("shares_outstanding") is not None or actuals.get("diluted_shares") is not None)
    )
    # Compute bridge illustration only when verified positive components exist; never fabricate gaps.
    bridge_components: dict = {}
    common_equity = None
    if _num(actuals.get("total_assets")) is not None and _num(actuals.get("total_liabilities")) is not None and _num(actuals.get("stockholders_equity")) is not None:
        # Accounting book equity bridge (not a valuation); shown for claim treatment only.
        common_equity = _num(actuals.get("stockholders_equity"))
        bridge_components["book_parent_equity_m"] = common_equity
    if claims["financial_debt"]["value_m"] is not None:
        bridge_components["financial_debt_deduction_m"] = claims["financial_debt"]["value_m"]
    if claims.get("cash_and_investments", {}).get("status") in {"directly_verified", "independently_derived"}:
        bridge_components["cash_and_investments_addition_m"] = claims["cash_and_investments"]["value_m"]
    else:
        if claims["cash_and_equivalents"]["value_m"] is not None:
            bridge_components["cash_addition_m"] = claims["cash_and_equivalents"]["value_m"]
        if claims["short_term_investments"]["value_m"] is not None and claims.get("cash_and_investments", {}).get("value_m") is None:
            bridge_components["short_term_investments_addition_m"] = claims["short_term_investments"]["value_m"]
    if claims["restricted_cash"]["value_m"] is not None:
        bridge_components["restricted_cash_excluded_m"] = claims["restricted_cash"]["value_m"]
    for claim in ("minority_interest", "preferred_stock"):
        if claims[claim]["value_m"] is not None and abs(float(claims[claim]["value_m"])) > 0.0:
            bridge_components[f"{claim}_deduction_m"] = claims[claim]["value_m"]
    leases = claims["lease_liabilities"]
    if (
        leases["value_m"] is not None
        and claims["financial_debt"].get("overlap_assessment") != "lease_liabilities_included_in_debt"
        and "operating_expense_not_ev_claim" not in leases["economic_treatment"]
    ):
        bridge_components["lease_liability_deduction_m"] = leases["value_m"]

    # Materiality / 15% audit.
    valuation = valuation or {}
    base_equity = _num(valuation.get("base_equity_value"))
    if base_equity is None and _num(valuation.get("base_value_per_share")) is not None and _num(valuation.get("shares")) is not None:
        base_equity = float(valuation["base_value_per_share"]) * float(valuation["shares"])
    shares = _num(valuation.get("shares")) or _num(actuals.get("diluted_shares")) or _num(actuals.get("shares_outstanding"))
    enterprise_value = _num(valuation.get("base_enterprise_value"))
    expected_return = _num(valuation.get("expected_return"))
    materiality_claims: dict[str, dict] = {}
    for name, claim in claims.items():
        value = claim.get("value_m")
        if value is None or not claim.get("applicable"):
            continue
        entry = {"value_m": value, "status": claim["status"]}
        if base_equity:
            entry["pct_of_base_equity"] = round(100.0 * abs(float(value)) / abs(base_equity), 4)
        if enterprise_value:
            entry["pct_of_enterprise_value"] = round(100.0 * abs(float(value)) / abs(enterprise_value), 4)
        if shares:
            entry["per_share_effect"] = round(abs(float(value)) / shares, 6)
        if expected_return is not None and base_equity:
            entry["pct_of_expected_equity_return"] = round(100.0 * abs(float(value)) / max(abs(base_equity * expected_return), 1e-9), 4)
        entry["material_under_legacy_15pct_equity_threshold"] = bool(base_equity and abs(float(value)) > _MATERIALITY_THRESHOLD * abs(base_equity))
        materiality_claims[name] = entry
    total_known_claims = sum(
        abs(float(row.get("value_m") or 0.0))
        for row in claims.values()
        if row.get("status") in {"directly_verified", "independently_derived"} and row.get("canonical_claim") in {"financial_debt", "minority_interest", "preferred_stock"}
    )
    materiality = {
        "threshold": _MATERIALITY_THRESHOLD,
        "threshold_basis": "legacy total absolute claim bound vs 15% of base equity (retained for audit; not treated as sole materiality test)",
        "base_equity_value_m": base_equity,
        "enterprise_value_m": enterprise_value,
        "shares_m": shares,
        "legacy_aggregate_material": bool(base_equity and total_known_claims > _MATERIALITY_THRESHOLD * abs(base_equity)),
        "other_lenses": {
            "equity_share": "individual/aggregate claim as % of common equity value",
            "enterprise_value_share": "claim as % of enterprise value",
            "per_share": "claim / diluted shares",
            "expected_return_effect": "claim as % of expected equity return when available",
            "valuation_range": "claim bound updates low/high common-equity range",
        },
        "claims": materiality_claims,
        "unresolved_claims": unresolved_priority,
        "unresolved_claim_materiality": "unbounded_material_until_evidence_or_bound_exists" if unresolved_priority else "no_unresolved_priority_claims",
        "separate_from_operating_forecast_uncertainty": True,
    }

    recon_result = reconciliation or reconcile_financial_statements(actuals, package=package)
    equity_basis = recon_result.get("equity_basis")
    if equity_basis == "reported_total_equity_including_nci":
        raw_total_equity = actuals.get("equity_including_nci")
    elif equity_basis == "reported_parent_equity_only":
        raw_total_equity = actuals.get("stockholders_equity") if actuals.get("stockholders_equity") is not None else actuals.get("equity")
    elif equity_basis == "reported_parent_equity_plus_nci":
        parent_equity_value = _num(actuals.get("stockholders_equity") if actuals.get("stockholders_equity") is not None else actuals.get("equity")) or 0.0
        raw_total_equity = parent_equity_value + (_num(actuals.get("minority_interest")) or 0.0)
    else:
        raw_total_equity = actuals.get("equity_including_nci")
        if raw_total_equity is None:
            raw_total_equity = actuals.get("stockholders_equity") if actuals.get("stockholders_equity") is not None else actuals.get("equity")
    book_equity_total = _num(raw_total_equity)
    book_common_floor = None
    if book_equity_total is not None and not unresolved_priority and claims["financial_debt"]["status"] not in UNRESOLVED_CLAIM_STATUSES:
        deductions = 0.0
        for key in ("minority_interest", "preferred_stock"):
            value = _num(claims.get(key, {}).get("value_m"))
            if value is not None:
                deductions += value
        book_common_floor = round(book_equity_total - deductions, 6)
    return {
        "business_model": business_model,
        "claims": claims,
        "priority_claims": list(priority_keys),
        "unresolved_priority_claims": unresolved_priority,
        "equity_bridge": {
            "ready": bridge_ready,
            "components": bridge_components,
            "accounting_parent_equity_value_m": common_equity,
            "book_conservative_common_equity_m": book_common_floor,
            "enterprise_to_equity_adjustments": [
                item
                for item in ("financial_debt", "cash_and_equivalents", "short_term_investments", "minority_interest", "preferred_stock", "lease_liabilities")
                if claims.get(item, {}).get("value_m") is not None
            ],
            "double_count_controls": {
                "leases_in_debt_not_deducted_twice": claims["financial_debt"].get("overlap_assessment") == "lease_liabilities_included_in_debt",
                "combined_cash_and_investments_not_added_with_components": claims.get("cash_and_investments", {}).get("value_m") is not None,
                "restricted_cash_not_in_unrestricted_cash": claims["restricted_cash"]["status"] in {"directly_verified", "explicitly_zero", "economically_inapplicable"},
            },
            "missing_claims": [key for key, claim in claims.items() if claim.get("status") in UNRESOLVED_CLAIM_STATUSES and claim.get("applicable")],
        },
        "materiality": materiality,
        "reconciliation": recon_result,
    }


# ---------------------------------------------------------------------------------------------
# Claim-bridge recomputation after claim recovery (Milestone 7.5.6 WP2 revalue-before-unlock)
# ---------------------------------------------------------------------------------------------

_BRIDGE_COMPONENTS = tuple(_CLAIM_RULES["bridge_components"])
_CLAIM_TO_COMPONENT = _CLAIM_RULES["claim_to_component"]
_ABSENCE_STATUSES = set(_CLAIM_RULES["absence_statuses"])


def recompute_equity_bridge_after_claim_recovery(
    valuation: dict,
    recovered_claims: dict,
    *,
    reporting_to_valuation_rate: float | None = 1.0,
    reporting_currency: str | None = None,
    valuation_currency: str | None = None,
) -> dict:
    """Rebuild the enterprise-to-equity bridge with recovered claims before unlocking.

    Uses the production equity bridge (:func:`invest.valuation.general._equity_bridge`)
    per valuation method: enterprise values and forecast discounting are preserved
    unchanged; only claim-bridge components change, by the delta between the
    recovered claim (converted to the valuation currency) and the component already
    present in the frozen bridge.  Double-counting is avoided per the production
    claim policy recorded on each completeness claim row: finance leases already
    embedded in total debt are not deducted again, US-GAAP operating leases are
    operating expenses in FCFF and not an EV claim, short-term investments already
    inside combined cash are not added again, and corroborated absence (value
    ``None``) never becomes a numeric deduction.  Mutates ``valuation`` in place
    (method bridges/outputs, base equity/value per share, claim components) and
    returns a before/after assessment.  When no usable bridge exists nothing is
    mutated and ``executed`` is False (the caller must keep the bridge conditional).
    """
    assessment: dict = {
        "executed": False,
        "valuation_recomputed": False,
        "method": "invest.valuation.general._equity_bridge per method; enterprise values and forecast discounting preserved, claim-bridge deltas only",
        "per_claim": [],
        "blocked_reason": None,
    }
    if not isinstance(valuation, dict):
        assessment["blocked_reason"] = "no_valuation"
        return assessment
    methods = valuation.get("methods") if isinstance(valuation.get("methods"), list) else []
    method_bridges: list[tuple[dict, dict]] = []
    for method in methods:
        if not isinstance(method, dict):
            continue
        calculations = method.get("calculations") if isinstance(method.get("calculations"), dict) else {}
        bridge = calculations.get("equity_bridge") if isinstance(calculations.get("equity_bridge"), dict) else None
        if bridge and _num(bridge.get("enterprise_value")) is not None and (_num(bridge.get("diluted_shares")) or 0) > 0:
            method_bridges.append((method, bridge))
    if not method_bridges:
        assessment["blocked_reason"] = "no_equity_bridge_in_valuation_methods"
        return assessment

    def _components(bridge: dict) -> dict:
        return {name: float(_num(bridge.get(name)) or 0.0) for name in _BRIDGE_COMPONENTS}

    # Base method: the bridge whose equity matches the published base equity, else
    # the largest-enterprise-value DCF bridge (production selection in expected
    # returns' _base_method_bridge).
    base_bridge = None
    base_equity = _num(valuation.get("base_equity_value"))
    for _method, bridge in method_bridges:
        if base_equity is not None and _num(bridge.get("equity_value")) is not None and abs(float(bridge["equity_value"]) - base_equity) <= max(1.0, 0.001 * abs(base_equity)):
            base_bridge = bridge
            break
    if base_bridge is None:
        base_bridge = max(method_bridges, key=lambda pair: float(pair[1]["enterprise_value"]))[1]
    shares = float(_num(base_bridge.get("diluted_shares")) or 0.0)
    before_components = _components(base_bridge)
    before_ps = _num(valuation.get("base_value_per_share"))
    if before_ps is None:
        before_ps = _num(base_bridge.get("value_per_share"))
    before_equity = _num(base_bridge.get("equity_value"))
    assessment["before"] = {
        "base_value_per_share": before_ps,
        "base_equity_value_m": before_equity,
        "enterprise_value_m": _num(base_bridge.get("enterprise_value")),
        "components_m": dict(before_components),
        "diluted_shares_m": shares,
    }

    rate = _num(reporting_to_valuation_rate)
    currencies_differ = bool(reporting_currency and valuation_currency and str(reporting_currency).upper() != str(valuation_currency).upper())
    if currencies_differ and (rate is None or rate <= 0):
        assessment["blocked_reason"] = "missing_reporting_to_valuation_fx_rate_for_recovered_claims"
        return assessment
    if rate is None or rate <= 0:
        rate = 1.0

    claims_block = valuation.get("claims") if isinstance(valuation.get("claims"), dict) else {}
    before_sti = _num(claims_block.get("short_term_investments"))
    before_cash = _num(claims_block.get("cash_and_equivalents"))

    after_components = dict(before_components)
    per_claim: list[dict] = []
    for item in sorted((recovered_claims or {}).keys()):
        record = recovered_claims.get(item) if isinstance(recovered_claims.get(item), dict) else {}
        canonical = str(record.get("canonical_claim") or item)
        component_key = canonical if canonical in _BRIDGE_COMPONENTS else _CLAIM_TO_COMPONENT.get(canonical) or _CLAIM_TO_COMPONENT.get(item)
        status = str(record.get("status") or "")
        treatment = str(record.get("economic_treatment") or "")
        overlap = str(record.get("overlap_assessment") or "")
        raw_value = _num(record.get("value_m"))
        converted = (raw_value / rate) if raw_value is not None else None
        row: dict = {
            "claim": item,
            "canonical_claim": canonical,
            "component": component_key,
            "status": status,
            "value_m_reporting": raw_value,
            "value_m_valuation_ccy": converted,
            "economic_treatment": treatment or None,
            "overlap_assessment": overlap or None,
            "already_included": False,
        }
        if component_key is None:
            row["reason"] = "claim_not_part_of_enterprise_to_equity_bridge"
            row["delta_m"] = 0.0
            per_claim.append(row)
            continue
        component_before = after_components[component_key]
        row["before_component_m"] = component_before
        if status in _ABSENCE_STATUSES or converted is None:
            # Corroborated absence / already-included-elsewhere: never a numeric
            # deduction.  The frozen component already reflects the correct
            # treatment (zero deduction, or inclusion elsewhere), so it is kept.
            row["after_component_m"] = component_before
            row["delta_m"] = 0.0
            row["already_included"] = status == "already_included_elsewhere"
            row["reason"] = f"status_{status}: no numeric claim amount to deduct; bridge component unchanged (absence is not treated as a numeric zero claim)"
            per_claim.append(row)
            continue
        if component_key == "leases":
            if "already_included_in_financial_debt" in treatment or overlap == "lease_liabilities_included_in_debt" or "embedded" in treatment.casefold():
                row["after_component_m"] = component_before
                row["delta_m"] = 0.0
                row["already_included"] = True
                row["reason"] = "lease claim already included in total_debt (embedded finance leases); not deducted twice"
                per_claim.append(row)
                continue
            if "operating_expense_not_ev_claim" in treatment or "not_ev_claim" in treatment:
                row["after_component_m"] = component_before
                row["delta_m"] = 0.0
                row["already_included"] = True
                row["reason"] = (
                    "recovered lease claim is a US-GAAP operating lease expensed in forecast FCFF (operating_expense_not_ev_claim per production lease policy); not an enterprise-value deduction"
                )
                per_claim.append(row)
                continue
        if component_key == "excess_cash":
            if canonical == "short_term_investments":
                already = before_sti if before_sti is not None else 0.0
                delta = converted - already
                if abs(delta) <= max(0.5, 0.001 * max(abs(converted), abs(already))):
                    row["after_component_m"] = component_before
                    row["delta_m"] = 0.0
                    row["already_included"] = True
                    row["reason"] = "short-term investments already included in excess_cash at the recovered amount"
                else:
                    after_components[component_key] = component_before + delta
                    row["after_component_m"] = after_components[component_key]
                    row["delta_m"] = delta
                    row["reason"] = "short-term investments delta added once to excess_cash (combined-cash double count avoided)"
                per_claim.append(row)
                continue
            if canonical == "cash_and_equivalents":
                already = before_cash if before_cash is not None else 0.0
                delta = converted - already
                after_components[component_key] = component_before + delta
                row["after_component_m"] = after_components[component_key]
                row["delta_m"] = delta
                row["reason"] = "cash delta applied once to excess_cash"
                per_claim.append(row)
                continue
        # Deduction components (total_debt, leases, minority, preferred, other):
        # replace the frozen component with the recovered amount (converted).
        after_components[component_key] = converted
        row["after_component_m"] = converted
        row["delta_m"] = converted - component_before
        row["reason"] = "recovered claim replaces frozen bridge component (deducted/added once)"
        if abs(row["delta_m"]) <= max(0.5, 0.001 * max(abs(converted), abs(component_before))):
            row["already_included"] = True
            row["reason"] = "recovered claim already included in the frozen bridge at the same amount; bridge unchanged"
            row["delta_m"] = 0.0
            row["after_component_m"] = component_before
            after_components[component_key] = component_before
        per_claim.append(row)

    try:
        from ..valuation.general import _equity_bridge  # pylint: disable=import-outside-toplevel
    except Exception as exc:  # pylint: disable=broad-exception-caught
        assessment["blocked_reason"] = f"production_equity_bridge_unavailable:{type(exc).__name__}"
        return assessment

    new_base_ps = None
    new_base_equity = None
    try:
        for method, bridge in method_bridges:
            recomputed = _equity_bridge(float(bridge["enterprise_value"]), {**after_components, "diluted_shares": float(bridge["diluted_shares"])})
            bridge.update(recomputed)
            outputs = method.get("outputs") if isinstance(method.get("outputs"), dict) else None
            calculations = method.get("calculations") if isinstance(method.get("calculations"), dict) else {}
            calc_outputs = calculations.get("outputs") if isinstance(calculations.get("outputs"), dict) else None
            for target in (outputs, calc_outputs):
                if isinstance(target, dict) and "equity_value" in target:
                    target["equity_value"] = recomputed["equity_value"]
                if isinstance(target, dict) and "value_per_share" in target:
                    target["value_per_share"] = recomputed["value_per_share"]
            if bridge is base_bridge:
                new_base_ps = recomputed["value_per_share"]
                new_base_equity = recomputed["equity_value"]
    except Exception as exc:  # pylint: disable=broad-exception-caught
        assessment["blocked_reason"] = f"equity_bridge_recomputation_failed:{type(exc).__name__}:{str(exc)[:140]}"
        return assessment
    if new_base_ps is None:
        new_base_ps = (
            float(
                after_components["excess_cash"]
                + after_components["nonoperating_assets"]
                - after_components["total_debt"]
                - after_components["leases"]
                - after_components["minority_interest"]
                - after_components["preferred_stock"]
                - after_components["other_claims"]
            )
            / shares
            if shares
            else before_ps
        )
        new_base_equity = new_base_ps * shares if new_base_ps is not None and shares else before_equity

    valuation["base_value_per_share"] = new_base_ps
    valuation["base_equity_value"] = new_base_equity
    price = _num(valuation.get("price"))
    if price and price > 0 and new_base_ps is not None:
        valuation["base_upside_downside_pct"] = (new_base_ps / price - 1.0) * 100.0
    if isinstance(valuation.get("claims"), dict):
        frozen_claims = valuation["claims"]
        for name in _BRIDGE_COMPONENTS:
            if name in frozen_claims:
                frozen_claims[name] = after_components[name]
        for row in per_claim:
            if row.get("canonical_claim") == "short_term_investments" and row.get("value_m_valuation_ccy") is not None:
                frozen_claims["short_term_investments"] = row["value_m_valuation_ccy"]
            if row.get("canonical_claim") == "cash_and_equivalents" and row.get("value_m_valuation_ccy") is not None:
                frozen_claims["cash_and_equivalents"] = row["value_m_valuation_ccy"]

    delta_equity = (new_base_equity - before_equity) if (new_base_equity is not None and before_equity is not None) else None
    delta_ps = (new_base_ps - before_ps) if (new_base_ps is not None and before_ps is not None) else None
    for row in per_claim:
        sign = -1.0 if row.get("component") in {"total_debt", "leases", "minority_interest", "preferred_stock", "other_claims"} else 1.0
        row["delta_per_share"] = round(sign * float(row.get("delta_m") or 0.0) / shares, 6) if shares else None
    assessment["executed"] = True
    assessment["valuation_recomputed"] = True
    assessment["per_claim"] = per_claim
    assessment["after"] = {
        "base_value_per_share": new_base_ps,
        "base_equity_value_m": new_base_equity,
        "enterprise_value_m": _num(base_bridge.get("enterprise_value")),
        "components_m": dict(after_components),
        "diluted_shares_m": shares,
    }
    assessment["delta_equity_m"] = delta_equity
    assessment["delta_per_share"] = delta_ps
    assessment["unchanged_explanation"] = (
        None
        if delta_ps
        else "per-share value unchanged because every recovered claim was already included in the frozen bridge "
        "(or is corroborated absence / a non-EV operating claim per production policy); see per_claim reasons"
    )
    return assessment


def _attempt_ai_capital_claim_recovery(
    corrected: dict,
    *,
    pkg: dict,
    recovery: dict,
    cache_root: str | Path,
    as_of: str | datetime | None,
    ai_client,
) -> dict:
    """Run the single bounded locator attempt for supported unresolved priority claims, if any.

    Deterministic recovery has already run. A provisional claim assessment identifies unresolved
    material priority claims; only supported, non-conflicting ones are handed to the locator,
    together with text from the filing body selected for this package (never a substitute
    filing). Accepted observations mutate the live actuals targets so the caller's shared
    reconciliation/claims/completeness computation below reruns on them.
    """
    ci = pkg.get("company_inputs") if isinstance(pkg.get("company_inputs"), dict) else {}
    targets: list[dict] = []
    seen_ids: set[int] = set()
    for candidate in (ci.get("actuals"), ci.get("reconciliation_actuals")):
        if isinstance(candidate, dict) and id(candidate) not in seen_ids:
            seen_ids.add(id(candidate))
            targets.append(candidate)
    primary_actuals = ci.get("reconciliation_actuals") if isinstance(ci.get("reconciliation_actuals"), dict) else (ci.get("actuals") or {})
    provisional_reconciliation = reconcile_financial_statements(primary_actuals, package=pkg)
    claims_package = pkg if primary_actuals is (ci.get("actuals") if isinstance(ci.get("actuals"), dict) else {}) else {**pkg, "company_inputs": {**ci, "actuals": primary_actuals}}
    provisional_claims = assess_capital_claims(
        {**corrected, "financial_package": claims_package},
        valuation=corrected.get("valuation"),
        reconciliation=provisional_reconciliation,
    )
    claim_rows = provisional_claims.get("claims") if isinstance(provisional_claims.get("claims"), dict) else {}
    unresolved_supported = [
        key
        for key in (provisional_claims.get("unresolved_priority_claims") or [])
        if key in _AI_SUPPORTED_CLAIMS and str((claim_rows.get(key) or {}).get("status") or "") != "conflicting"
    ]
    filing = _filing_document_for_package(pkg)
    fdq = pkg.get("financial_data_quality") if isinstance(pkg.get("financial_data_quality"), dict) else {}
    expected_period_end = _text(filing.get("report_date") or filing.get("period_end") or fdq.get("annual_report_date")) or None
    plain_text = ""
    if unresolved_supported:
        body = _find_filing_body(Path(cache_root), _text(filing.get("accession")), _text(filing.get("primary_document")), _text(filing.get("source_url")) or None)
        if body is None:
            esef_root = Path(cache_root).parent / "esef"
            if esef_root.exists():
                body = _find_filing_body(esef_root, _text(filing.get("accession")), _text(filing.get("primary_document")), _text(filing.get("source_url")) or None)
        if body is not None:
            plain_text = _plain_document_text(body)
    identity = corrected.get("identity") if isinstance(corrected.get("identity"), dict) else {}
    issuer = {
        "cik": _text(identity.get("cik") or ci.get("cik") or filing.get("cik")) or None,
        "ticker": _text(identity.get("ticker") or corrected.get("ticker")) or None,
        "name": _text(identity.get("name") or identity.get("canonical_name") or identity.get("company_name")) or None,
    }
    return recover_capital_claims_with_ai(
        ai_client=ai_client,
        plain_text=plain_text,
        filing=filing,
        issuer=issuer,
        expected_period_end=expected_period_end,
        reporting_currency=pkg.get("reporting_currency") or identity.get("reporting_currency"),
        cutoff=recovery.get("cutoff") or as_of,
        unresolved_claims=unresolved_supported,
        targets=targets,
    )


def prepare_financial_package_evidence(
    document: dict,
    *,
    package: dict | None = None,
    cache_root: str | Path = ".cache/invest/analyze",
    as_of: str | datetime | None = None,
    current_run_timestamp: str | datetime | None = None,
    ai_client=None,
) -> tuple[dict, dict]:
    """Shared production preparation: recovery + reconciliation + claim assessment + completeness.

    Used by cached research loading and ordinary ``invest analyze`` acquisition so newly acquired
    packages receive equivalent financial evidence processing without duplicating logic.

    When ``ai_client`` is supplied, one bounded capital-claim locator call may follow the
    deterministic recovery (see ``invest.analysis.capital_claim_ai``): it runs only for
    unresolved material priority claims in the supported scope with matching excerpts from the
    selected cached filing, and accepted observations are written before the shared
    reconciliation/claims/completeness rerun below. With no client (the default) behaviour is
    exactly the deterministic preparation.
    """
    corrected, recovery = recover_frozen_financial_evidence(
        document,
        package=package,
        cache_root=cache_root,
        as_of=as_of,
        current_run_timestamp=current_run_timestamp,
    )
    ai_audit: dict = {
        "attempted": False,
        "status": "skipped_no_ai_client",
        "calls": 0,
        "role": _CAPITAL_CLAIM_LOCATOR_ROLE,
        "accepted": [],
        "rejected": [],
    }
    pkg = corrected.get("financial_package") if isinstance(corrected.get("financial_package"), dict) else (package or {})
    if not isinstance(pkg, dict) or not pkg:
        return corrected, {
            "recovery": recovery,
            "completeness": {},
            "capital_claims": {},
            "reconciliation": {},
            "ai_capital_claim_recovery": ai_audit,
        }
    if ai_client is not None:
        try:
            ai_audit = _attempt_ai_capital_claim_recovery(
                corrected,
                pkg=pkg,
                recovery=recovery,
                cache_root=cache_root,
                as_of=as_of,
                ai_client=ai_client,
            )
        except Exception as exc:  # pylint: disable=broad-exception-caught
            ai_audit = {
                "attempted": False,
                "status": f"failed:{type(exc).__name__}",
                "calls": 0,
                "role": _CAPITAL_CLAIM_LOCATOR_ROLE,
                "accepted": [],
                "rejected": [],
                "notes": ["ai capital claim recovery failed before any locator call; deterministic observations unchanged"],
            }
    recovery["ai_capital_claim_recovery"] = ai_audit
    ci = pkg.get("company_inputs") or {}
    actuals = ci.get("reconciliation_actuals") if isinstance(ci.get("reconciliation_actuals"), dict) else (ci.get("actuals") or {})
    reconciliation = reconcile_financial_statements(actuals, package=pkg)
    claims_package = pkg if actuals is (ci.get("actuals") if isinstance(ci.get("actuals"), dict) else {}) else {**pkg, "company_inputs": {**ci, "actuals": actuals}}
    claims_document = {**corrected, "financial_package": claims_package}
    capital_claims = assess_capital_claims(claims_document, valuation=corrected.get("valuation"), reconciliation=reconciliation)
    from ..statements.inline_statements import assess_statement_completeness  # pylint: disable=import-outside-toplevel

    completeness = assess_statement_completeness(pkg, valuation=corrected.get("valuation"))
    pkg["completeness"] = completeness
    pkg.setdefault("financial_data_quality", {})["statement_reconciliation"] = reconciliation
    pkg["capital_claims"] = capital_claims
    corrected["financial_evidence_assessment"] = {
        "recovery": {
            key: value
            for key, value in recovery.items()
            if key
            in {
                "executed",
                "status",
                "cutoff",
                "cutoff_source",
                "sec_facts_recovered",
                "sec_companyfacts_zero_evidence",
                "sec_companyfacts_rejected_zero_evidence",
                "sec_companyfacts_applied",
                "filing_text_claim_evidence",
                "filing_text_numeric_observations",
                "conflicts",
                "notes",
                "sec_cache_dir",
                "filing_body",
                "specialized_reit_evidence",
                "ai_capital_claim_recovery",
            }
        },
        "ai_capital_claim_recovery": ai_audit,
        "completeness_status": completeness.get("status"),
        "balance_sheet_reconciliation_grade": completeness.get("balance_sheet_reconciliation_grade"),
        "unresolved_priority_claims": capital_claims.get("unresolved_priority_claims"),
        "equity_bridge_ready": (capital_claims.get("equity_bridge") or {}).get("ready"),
    }
    return corrected, corrected["financial_evidence_assessment"]


__all__ = [
    "RESOLVED_CLAIM_STATUSES",
    "UNRESOLVED_CLAIM_STATUSES",
    "assess_capital_claims",
    "extract_filing_claim_text_evidence",
    "extract_sec_companyfacts_zero_evidence_from_facts",
    "prepare_financial_package_evidence",
    "recompute_equity_bridge_after_claim_recovery",
    "reconcile_financial_statements",
    "recover_frozen_financial_evidence",
]
