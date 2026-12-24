"""Milestone 7.2F-integration — generic control/restatement disclosure taxonomy.

A control-integrity disclosure is often a *bundle* of distinct statements, and conflating them is
both inaccurate and leads to double counting. This module separates, per disclosure, the exact
category so severity and purchase-eligibility consequences are applied to the right thing:

* ``financial_statement_restatement``         — prior *financial statements* are restated/or no longer
  reliable (a genuine accounting restatement).
* ``non_reliance_financial_statements``       — management advises issued financial statements
  should no longer be relied upon (restatement follow-up / error).
* ``non_reliance_internal_control``           — management's *ICFR effectiveness conclusion* is no
  longer reliable (an internal-control assessment, NOT a financial-statement restatement).
* ``auditor_opinion_financial_statements``    — an auditor opinion on the financial statements is
  qualified/withdrawn.
* ``auditor_opinion_internal_control``        — an auditor opinion on ICFR is no longer reliable
  (e.g. "PricewaterhouseCoopers' report ... insofar as it relates to the effectiveness of ICFR
  ... should no longer be relied upon").
* ``material_weakness_no_misstatement``       — a material weakness was identified but explicitly
  did NOT result in a misstatement of issued financial statements.
* ``confirmed_accounting_misstatement``       — an actual misstatement of financial statements is
  confirmed (not merely a control weakness or a hypothesis).
* ``investigation_or_allegation``             — an investigation, derivative suit, or allegation
  (unproven) relating to controls/conduct.
* ``remediation_or_resolved_historical``      — a historical issue that is remediated/resolved.

The classifier is deterministic and sentence-scoped; it never upgrades a control weakness to a
financial restatement or vice versa. Severity is assigned in the accounting rule based on the
category, with explicit ordering.
"""
# pylint: disable=missing-function-docstring, import-outside-toplevel, too-few-public-methods, invalid-name, line-too-long, too-many-return-statements

from __future__ import annotations

import re

FINANCIAL_STATEMENT_RESTATEMENT = "financial_statement_restatement"
NON_RELIANCE_FINANCIAL_STATEMENTS = "non_reliance_financial_statements"
NON_RELIANCE_INTERNAL_CONTROL = "non_reliance_internal_control"
AUDITOR_OPINION_FINANCIAL_STATEMENTS = "auditor_opinion_financial_statements"
AUDITOR_OPINION_INTERNAL_CONTROL = "auditor_opinion_internal_control"
MATERIAL_WEAKNESS_NO_MISSTATEMENT = "material_weakness_no_misstatement"
CONFIRMED_ACCOUNTING_MISSTATEMENT = "confirmed_accounting_misstatement"
INVESTIGATION_OR_ALLEGATION = "investigation_or_allegation"
REMEDIATION_OR_RESOLVED_HISTORICAL = "remediation_or_resolved_historical"

# Rank de-duplication / dominance: higher wins when collapsing overlapping fragments of ONE event.
CATEGORY_DOMINANCE = {
    CONFIRMED_ACCOUNTING_MISSTATEMENT: 90,
    FINANCIAL_STATEMENT_RESTATEMENT: 85,
    NON_RELIANCE_FINANCIAL_STATEMENTS: 80,
    AUDITOR_OPINION_FINANCIAL_STATEMENTS: 75,
    MATERIAL_WEAKNESS_NO_MISSTATEMENT: 60,
    NON_RELIANCE_INTERNAL_CONTROL: 55,
    AUDITOR_OPINION_INTERNAL_CONTROL: 50,
    INVESTIGATION_OR_ALLEGATION: 40,
    REMEDIATION_OR_RESOLVED_HISTORICAL: 10,
}

# Each category is assigned a distinct severity/purchase consequence in the rule layer. A control
# weakness without a misstatement is NOT a financial restatement and must not block on its own; yet
# it is never "clear" — it is a material-review item.
NON_FINANCIAL_RESTATEMENT_CATEGORIES = frozenset(
    {
        NON_RELIANCE_INTERNAL_CONTROL,
        AUDITOR_OPINION_INTERNAL_CONTROL,
        MATERIAL_WEAKNESS_NO_MISSTATEMENT,
        INVESTIGATION_OR_ALLEGATION,
    }
)

_ICFR = r"(?:internal control(?:s)? over financial reporting|\bicfr\b)"
_MGMT_CONCLUSION = r"(?:management'?s conclusion|management'?s assessment|management concluded|conclusion with respect to the effectiveness)"
_AUDITOR = r"(?:pricewaterhousecoopers|kpmg|ernst\s*&\s*young|deloitte|\bauditor'?s? (?:report|opinion)|independent registered public accounting)"

_RE_MISSTATEMENT = re.compile(r"\b(?:did not result in|no)\s+(?:a\s+)?misstatement", re.IGNORECASE)
_RE_CONFIRMED_MISSTATEMENT = re.compile(r"\b(?:resulted in|results in|constitutes?|amounts? to|there (?:was|were|is|are))\s+(?:a\s+)?(?:material\s+)?misstatement", re.IGNORECASE)
_RE_NON_RELIANCE = re.compile(r"\b(?:should no longer be relied upon|should not be relied upon|no longer be relied)\b", re.IGNORECASE)
_RE_RESTATE_FS = re.compile(
    r"\brestat\w*\b[^.]{0,80}?\b(?:financial statements?|financial results|consolidated (?:financial|statements))\b"
    r"|\b(?:financial|consolidated|prior[- ]period)\s+statements?\s+restatement\b"
    r"|\brestate\s+(?:our|its|the)\b[^.]{0,40}?\b(?:financial|historical|consolidated)\b"
    r"|\b(?:revenue|earnings|sales|profit|income)\s+(?:was\s+|were\s+)?restated\b"
    r"|\brestat\w*\s+(?:revenue|earnings)\b",
    re.IGNORECASE,
)
_RE_INVESTIGATION = re.compile(
    r"\b(?:investigation|subpoena|derivative (?:lawsuit|action|suit)|securities class action|alleg\w+|civil investigative demand|DOJ|Department of Justice|SEC enforcement)\b", re.IGNORECASE
)
_RE_REMEDIATION = re.compile(r"\b(?:remediat\w+|resolved|deemed effective|concluded (?:the )?controls (?:are|were) effective|no longer (?:exists|present))\b", re.IGNORECASE)
_RE_MATERIAL_WEAKNESS = re.compile(r"\bmaterial weakness(?:es)?\b", re.IGNORECASE)
_RE_HYPOTHETICAL = re.compile(r"\b(?:may|might|could|would|if|risk|potential)\b", re.IGNORECASE)


def classify_disclosure(fragment: str) -> str | None:
    """Classify one disclosure fragment into exactly one category (or None if not a control event)."""
    text = str(fragment or "")
    low = text.lower()
    icfr = re.search(_ICFR, low)
    auditor = re.search(_AUDITOR, low)
    non_reliance = _RE_NON_RELIANCE.search(low)
    restate_fs = _RE_RESTATE_FS.search(low)
    mw = _RE_MATERIAL_WEAKNESS.search(low)
    misstatement_none = _RE_MISSTATEMENT.search(low)
    misstatement_confirmed = _RE_CONFIRMED_MISSTATEMENT.search(low)
    mgmt = re.search(_MGMT_CONCLUSION, low)
    investigation = _RE_INVESTIGATION.search(low)
    remediation = _RE_REMEDIATION.search(low)

    if _RE_HYPOTHETICAL.search(low) and not (non_reliance or misstatement_confirmed or (restate_fs and "restated" in low)):
        # Risk-factor / forward-looking hypothetical ("we may be required to restate") is not an event.
        return None

    # 1. A confirmed misstatement / financial-statement restatement.
    if misstatement_confirmed and not misstatement_none:
        return CONFIRMED_ACCOUNTING_MISSTATEMENT
    if restate_fs and not icfr:
        return FINANCIAL_STATEMENT_RESTATEMENT
    if restate_fs and icfr:
        # Restate mentions ICFR only as a qualifier; if it also restates financial statements, prefer FS.
        return FINANCIAL_STATEMENT_RESTATEMENT
    # 2. Non-reliance: about financial statements vs ICFR.
    if non_reliance:
        if icfr and (auditor or mgmt or not re.search(r"financial statements", low)):
            return AUDITOR_OPINION_INTERNAL_CONTROL if auditor else NON_RELIANCE_INTERNAL_CONTROL
        if auditor and re.search(r"financial statements", low) and not icfr:
            return AUDITOR_OPINION_FINANCIAL_STATEMENTS
        if re.search(r"financial statements", low):
            return NON_RELIANCE_FINANCIAL_STATEMENTS
        if icfr:
            return AUDITOR_OPINION_INTERNAL_CONTROL if auditor else NON_RELIANCE_INTERNAL_CONTROL
    # 3. Material weakness, with or without an explicit no-misstatement statement.
    if mw:
        if misstatement_none:
            return MATERIAL_WEAKNESS_NO_MISSTATEMENT
        return MATERIAL_WEAKNESS_NO_MISSTATEMENT  # a weakness alone never equals a misstatement
    # 4. Investigation / allegation.
    if investigation:
        return INVESTIGATION_OR_ALLEGATION
    if remediation:
        return REMEDIATION_OR_RESOLVED_HISTORICAL
    return None


def dominant_category(categories: list[str]) -> str | None:
    """Return the most consequential category among overlapping fragments of one event."""
    present = [c for c in categories if c]
    if not present:
        return None
    return max(present, key=lambda c: CATEGORY_DOMINANCE.get(c, 0))


__all__ = [
    "AUDITOR_OPINION_FINANCIAL_STATEMENTS",
    "AUDITOR_OPINION_INTERNAL_CONTROL",
    "CATEGORY_DOMINANCE",
    "CONFIRMED_ACCOUNTING_MISSTATEMENT",
    "FINANCIAL_STATEMENT_RESTATEMENT",
    "INVESTIGATION_OR_ALLEGATION",
    "MATERIAL_WEAKNESS_NO_MISSTATEMENT",
    "NON_FINANCIAL_RESTATEMENT_CATEGORIES",
    "NON_RELIANCE_FINANCIAL_STATEMENTS",
    "NON_RELIANCE_INTERNAL_CONTROL",
    "REMEDIATION_OR_RESOLVED_HISTORICAL",
    "classify_disclosure",
    "dominant_category",
]
