"""Financial reconciliation, capital-claim evidence and readiness bridge (Milestone 7.5.2B).

Reuses existing SEC primary-fact extraction, cached primary documents and statement packages. All
functions are deterministic and, when using cached evidence, offline. No plausible value is
zero-filled and identity-only derivations are never labelled independent.
"""

# pylint: disable=too-many-lines,too-many-branches,too-many-statements,too-many-nested-blocks,too-many-locals,too-many-return-statements,unused-argument

from __future__ import annotations

import copy
import json
import math
import re
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..config import load_dotenv, sec_user_agent
from ..data.http import CachedHttpClient
from ..valuation.data import extract_sec_company_inputs

_SEC_FACTOR_TOLERANCE = 0.005
_MATERIALITY_THRESHOLD = 0.15
UNRESOLVED_CLAIM_STATUSES = {
    "missing_unresolved",
    "missing_and_unresolved",
    "missing_immaterial",
    "unavailable_assumed_zero",
    "conflicting",
    "stale",
    "no_disclosure_detected",
    "incomplete_document_extraction",
    "unresolved_material_uncertainty",
}
RESOLVED_CLAIM_STATUSES = {
    "directly_verified",
    "independently_derived",
    "explicitly_zero",
    "verified_zero",
    "verified",
    "economically_inapplicable",
    "already_included_elsewhere",
    "evidence_bounded_immaterial",
    "independently_corroborated_absence",
}
_INDUSTRIAL_PRIORITY_CLAIMS = ("minority_interest", "preferred_stock", "lease_liabilities")
_BANK_PRIORITY_CLAIMS = ("minority_interest", "preferred_stock")
_REIT_PRIORITY_CLAIMS = ("minority_interest", "preferred_stock", "lease_liabilities")


def _text(value: Any) -> str:
    return str(value or "").strip()


def _num(value: Any) -> float | None:
    try:
        if value is None or isinstance(value, bool):
            return None
        number = float(value)
        return number if not math.isnan(number) and not math.isinf(number) else None
    except (TypeError, ValueError):
        return None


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
    r"no\s+(?:shares\s+of\s+)?preferred\s+(?:stock|shares).{0,180}?(?:issued|outstanding)",
    r"no\s+preferred\s+(?:stock|shares)\s+(?:was|were)\s+outstanding",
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
    complete primary financial statements and the claim term is absent from the full document),
    ``incomplete_document_extraction`` when the statement structure is incomplete, or
    ``no_disclosure_detected`` when the term appears without extractable zero/value evidence.
    """
    evidence: dict = {}
    markers = _statement_completeness_markers(plain_text)
    nci_term_present = bool(_NCI_FINANCIAL_TERM.search(plain_text))
    preferred_term_present = bool(_PREFERRED_FINANCIAL_TERM.search(plain_text))

    # Equity section detection (used as corroborating composition evidence for preferred claims).
    equity_mentions = [m.start() for m in re.finditer(r"(?:total\s+)?(?:stockholders|shareholders)\s*'?\s*equity", plain_text, re.IGNORECASE)]
    section = ""
    for position in equity_mentions:
        window = plain_text[max(0, position - 2800) : position + 3200]
        if re.search(r"common\s+stock|share\s+capital|ordinary\s+shares", window, re.IGNORECASE) and re.search(
            r"retained\s+earnings|additional\s+paid|share\s+premium|accumulated\s+other", window, re.IGNORECASE
        ):
            section = window
            break
    if not section and equity_mentions:
        start = max(0, equity_mentions[-1] - 3500)
        section = plain_text[start : equity_mentions[-1] + 500]
    equity_section_complete = bool(section and re.search(r"common\s+stock|share\s+capital|ordinary\s+shares", section, re.IGNORECASE))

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
        preferred_in_section = bool(equity_section_complete and _PREFERRED_FINANCIAL_TERM.search(section or ""))
        preferred_outside = bool(preferred_term_present and not preferred_in_section)
        if preferred_term_present or preferred_in_section:
            evidence["preferred_stock"] = {
                "status": "no_disclosure_detected",
                "basis": (
                    "preferred/preference share terminology appears in the annual report"
                    + (" outside the selected equity section" if preferred_outside else "")
                    + " but no explicit zero or outstanding value evidence was extracted"
                ),
                "snippet": (section or plain_text)[:350],
                "source": "annual_filing_text",
                "value_m": None,
                "term_outside_equity_section": preferred_outside,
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
                evidence["minority_interest"] = {
                    "status": "evidence_bounded_immaterial",
                    "basis": "annual report explicitly states noncontrolling/minority interests are not material",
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
        if nci_term_present:
            evidence["minority_interest"] = {
                "status": "no_disclosure_detected",
                "basis": (
                    "annual report mentions noncontrolling/minority interest terminology (including possible alternative wording) but no explicit zero, balance, or reconciliation was extracted"
                ),
                "snippet": None,
                "source": "annual_filing_text",
                "value_m": None,
                "document_complete": markers["complete"],
            }
        elif not markers["complete"]:
            evidence["minority_interest"] = {
                "status": "incomplete_document_extraction",
                "basis": ("noncontrolling/minority interest term absent from incomplete primary-statement extraction; absence cannot establish zero or inapplicability"),
                "snippet": None,
                "source": "annual_filing_text_absence_review",
                "value_m": None,
                "document_complete": False,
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
    return evidence


def extract_filing_text_numeric_observations(plain_text: str) -> dict:
    """Recover simple balance-sheet numeric observations from audited text tables (millions)."""
    result: dict = {}
    if "(in millions)" not in plain_text.casefold() and "in millions" not in plain_text.casefold():
        return result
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
                        if claim == "preferred_stock":
                            preferred_tag_present = any(
                                target.get(key) is not None
                                for key in (
                                    "preferred_stock",
                                    "preferred_stock_shares_authorized",
                                    "preferred_stock_shares_issued",
                                    "preferred_stock_shares_outstanding",
                                )
                            )
                            corroborated = bool(statements_complete and not preferred_tag_present)
                        else:
                            nci_tag_present = any(
                                target.get(key) is not None for key in ("minority_interest", "equity_including_nci", "noncontrolling_interest_income", "redeemable_noncontrolling_interest")
                            )
                            corroborated = bool(statements_complete and not nci_tag_present)
                        if not corroborated:
                            effective["status"] = "no_disclosure_detected" if nci_tag_present or preferred_tag_present else "incomplete_document_extraction"
                            effective["basis"] = "text absence not corroborated by complete package financial statements/tags; retained as unresolved/no-disclosure instead of zero/inapplicable"
                            effective["value_m"] = None
                            status = effective["status"]
                    claim_evidence[claim] = {**effective, "filing_body": str(body)}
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
                        target[metric] = record["value_m"]
                        target.setdefault("claim_evidence", {})[metric] = {
                            "status": "directly_verified",
                            "basis": record["basis"],
                            "snippet": record["snippet"],
                            "source": record["source"],
                            "value_m": record["value_m"],
                        }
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
    return corrected, recovery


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


def prepare_financial_package_evidence(
    document: dict,
    *,
    package: dict | None = None,
    cache_root: str | Path = ".cache/invest/analyze",
    as_of: str | datetime | None = None,
    current_run_timestamp: str | datetime | None = None,
) -> tuple[dict, dict]:
    """Shared production preparation: recovery + reconciliation + claim assessment + completeness.

    Used by cached research loading and ordinary ``invest analyze`` acquisition so newly acquired
    packages receive equivalent financial evidence processing without duplicating logic.
    """
    corrected, recovery = recover_frozen_financial_evidence(
        document,
        package=package,
        cache_root=cache_root,
        as_of=as_of,
        current_run_timestamp=current_run_timestamp,
    )
    pkg = corrected.get("financial_package") if isinstance(corrected.get("financial_package"), dict) else (package or {})
    if not isinstance(pkg, dict) or not pkg:
        return corrected, {"recovery": recovery, "completeness": {}, "capital_claims": {}, "reconciliation": {}}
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
                "filing_text_claim_evidence",
                "filing_text_numeric_observations",
                "conflicts",
                "notes",
                "sec_cache_dir",
                "filing_body",
                "specialized_reit_evidence",
            }
        },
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
    "prepare_financial_package_evidence",
    "reconcile_financial_statements",
    "recover_frozen_financial_evidence",
]
