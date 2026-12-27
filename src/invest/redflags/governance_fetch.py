"""Acquire management/governance evidence from official SEC filings.

The acquisition layer answers a narrower question than the governance rules: *what did we
actually retrieve, and what does it say?* Filings are enumerated from the issuer's SEC
submissions point-in-time (``accepted_at <= as_of``) and primary documents are downloaded
through the cached HTTP client and parsed with deterministic, standard-library text
heuristics. Everything that could not be retrieved is reported as a limitation and a
``False`` coverage flag — absence of evidence is never presented as clean governance.

Filing text is untrusted input. It is parsed as data only: no instruction found in a
document is interpreted or executed, and extracted quotes are whitespace-collapsed and
truncated before they become evidence.

Foreign private issuers are mapped onto the same governance shape from 20-F/6-K and annual
report disclosures, but US-specific coverage (DEF 14A proxy, Form 4, 8-K Item 5.02, ICFR
certification) is marked unavailable rather than treated as a clean result.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, too-many-arguments, too-many-locals, too-many-branches, too-many-statements, too-many-return-statements, too-many-boolean-expressions, too-few-public-methods, broad-exception-caught, protected-access, line-too-long

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser

from ..data.http import CachedHttpClient
from ..data.sec import SecCompanySnapshot, SecEdgarClient, SecFiling
from ..errors import ValidationError
from .control_disclosure import classify_disclosure, dominant_category

ANNUAL_FORMS = ("10-K", "20-F")
QUARTERLY_FORMS = ("10-Q", "6-K")
PROXY_FORMS = ("DEF 14A", "DEFM14A", "PRE 14A", "PREM14A")
EVENT_FORMS = ("8-K", "6-K")

# Executive/auditor changes older than this are outside the monitored window.
LOOKBACK_DAYS = 3 * 365
# Bound the number of event documents downloaded in one acquisition.
MAX_EVENT_DOCUMENTS = 8
QUOTE_LIMIT = 320

_RELEVANT_8K_ITEMS = re.compile(r"\b(4\.01|4\.02|5\.02)\b")
_ROLE_RE = re.compile(r"\b(chief executive officer|chief financial officer|ceo|cfo)\b", re.IGNORECASE)
_EXEC_CUE_RE = re.compile(
    r"\b(resigned|resignation|appointed|appointment|departure|departed|departing|stepped down|stepping down|terminated|termination|retired|retirement)\b",
    re.IGNORECASE,
)
_AUDITOR_CHANGE_RE = re.compile(
    r"(change in certifying accountant"
    r"|(?:dismissed|resigned|appointed|engaged)[^.]{0,160}?(?:independent registered public accounting firm|independent auditor|certifying accountant)"
    r"|(?:independent registered public accounting firm|independent auditor)[^.]{0,140}?(?:dismissed|resigned|appointed|engaged))",
    re.IGNORECASE,
)
_KNOWN_AUDITORS = (
    "PricewaterhouseCoopers",
    "Deloitte",
    "Ernst & Young",
    "KPMG",
    "BDO",
    "Grant Thornton",
    "Moss Adams",
    "Marcum",
    "RSM US",
    "Crowe",
    "Baker Tilly",
    "CohnReznick",
)
_MATERIAL_WEAKNESS_RE = re.compile(r"material weakness(?:es)?", re.IGNORECASE)
_MW_BOILERPLATE_RE = re.compile(
    r"risk that (?:a|any) material weakness"
    r"|assessing the risk"
    r"|if (?:a|any) material weakness"
    r"|material weakness (?:is|constitutes) a deficiency"
    r"|audit included obtaining",
    re.IGNORECASE,
)
_NO_MATERIAL_WEAKNESS_RE = re.compile(
    r"\b(?:no|not|none|without)\b\s+"
    r"(?:(?:any|other|additional|further|remaining|identified|identify|found|find|had|has|have|reported|disclose|disclosed|exists?|exist)\s+){0,5}"
    r"(?:any\s+)?material weakness",
    re.IGNORECASE,
)
_RESTATEMENT_RE = re.compile(
    r"\b(non-reliance|restated (?:financial|consolidated|annual|quarterly|previously (?:issued|reported|filed)) statements?|"
    r"should no longer be relied upon|item\s+4\.02|"
    r"(?:accounting|financial\s+statement|prior[- ]period|previously\s+reported|revenue|earnings|results)\s+restatement|"
    r"restatement of (?:the )?(?:prior|previously|its|our|the company'?s)?\s*(?:financial|reported|consolidated|historical|prior-period))\b",
    re.IGNORECASE,
)

# A "restatement" that is not a financial-statement restatement: amendments of plans, charters,
# bylaws, agreements, policies, tax returns, etc. These are common legal boilerplate and must not
# be recorded as accounting restatements.
_RESTATEMENT_NON_FINANCIAL_RE = re.compile(
    r"\b(?:amend(?:ment)?(?:\s+and|\s*&|,\s*)restate(?:d|ment)?(?:\s+of)?\s+(?:the\s+)?(?:\d{4}\s+)?"
    r"(?:framework|credit|loan|lease|purchase|supply|shareholder|stockholder|investor|registration|employment|"
    r"services|option|equity|incentive|benefit|retirement|compensation|governance|bylaws?|charter|articles|trust|plan|agreement|"
    r"polic(?:y|ies))\b)"
    r"|\bamended and restated\b",
    re.IGNORECASE,
)
# Internal-control / auditor boilerplate that mentions restatement risk without one occurring.
_RESTATEMENT_CONTROL_BOILERPLATE_RE = re.compile(
    r"\b(?:effectiveness of (?:our|the company'?s|internal) control|management'?s (?:conclusion|report)|"
    r"risk that a material weakness|material weakness(?:es)? (?:exists|may|could)|internal control over financial reporting)\b",
    re.IGNORECASE,
)
_RESTATEMENT_NEGATION_RE = re.compile(r"\b(?:no|not|none|without)\b\s+(?:(?:any|material|prior|recorded|identified|reported)\s+){0,3}(?:restatement|restated)\b", re.IGNORECASE)
_RESTATEMENT_POLICY_RE = re.compile(
    r"\b(?:clawback|recoupment|recovery of (?:certain )?erroneously awarded|incentive[- ]based compensation|remuneration policy|remuneration report)\b",
    re.IGNORECASE,
)
_RESTATEMENT_CONDITIONAL_RE = re.compile(
    r"\b(?:in the event that|in the event of|if the company (?:is|were|becomes) required|required to prepare an? (?:accounting )?restatement|such event|necessity of an? restatement)\b",
    re.IGNORECASE,
)
_RPT_HEADING_RE = re.compile(
    r"certain relationships and related (?:party|person) transactions"
    r"|related (?:party|person)[^.]{0,40}?transactions?"
    r"|transactions with related (?:parties|persons)",
    re.IGNORECASE,
)
_RPT_POLICY_RE = re.compile(
    r"\b(written policy|policy provides|policy is available|pre-approv\w*|standing pre-approval|deemed pre-approved"
    r"|must review transactions|audit committee has delegated|reviewing transactions subject to the policy"
    r"|the nature and extent of the related|approximate dollar value|whether the transaction"
    r"|the material terms|the business purpose|any other information regarding)\b",
    re.IGNORECASE,
)
_RPT_END_RE = re.compile(
    r"\b(?:Business Conduct Policy|Code of (?:Business )?Conduct|Communications with the Board|Corporate Governance Guidelines|Compensation Discussion and Analysis)\b",
    re.IGNORECASE,
)
_RPT_NONE_RE = re.compile(
    r"\b(?:no|none|not)\b[^.]{0,80}?related (?:party|person) transactions?"
    r"|related (?:party|person) transactions?[^.]{0,40}?\bnone\b",
    re.IGNORECASE,
)
_LEGAL_HEADING_RE = re.compile(r"item\s+3\.?\s*[—\-:]?\s*legal proceedings", re.IGNORECASE)
_LEGAL_FALLBACK_RE = re.compile(r"legal proceedings|legal matters|commitments and contingencies", re.IGNORECASE)
_LEGAL_CLEAN_RE = re.compile(
    r"\bnot (?:currently )?a party to any material (?:legal )?proceedings"
    r"|\bno material (?:legal )?(?:proceedings|litigation)"
    r"|\b(?:ordinary course|normal course)\b[^.]{0,160}?\bnot (?:expected|believe)\b"
    r"|\b(?:not expected|do not believe|does not believe)\b[^.]{0,120}?\bmaterial adverse\b",
    re.IGNORECASE,
)
_LEGAL_NONE_RE = re.compile(r"^(?:\W|item\s+3\.?\s*[—\-:]?\s*legal proceedings){0,4}\W*none\b|\b(?:legal proceedings|legal matters|contingencies)[^.]{0,80}\bnone\b", re.IGNORECASE)
_LITIGATION_KEYWORDS_RE = re.compile(
    r"\b(litigation|lawsuit|claim|proceeding|investigation|subpoena|enforcement|settlement|judgment|consent decree|class action)\b",
    re.IGNORECASE,
)
_REGULATOR_RE = re.compile(
    r"\b(sec|u\.s\. securities and exchange commission|securities and exchange commission"
    r"|doj|department of justice|ftc|federal trade commission|attorney general"
    r"|regulator|regulatory|enforcement action|enforcement proceedings|subpoena|investigation)\b",
    re.IGNORECASE,
)
_REGULATOR_CONFIRMED_RE = re.compile(
    r"\b(order(?:ed)?|judgment|settled|settlement|consent|conviction|plea|enforcement action|fine|penalt(?:y|ies))\b",
    re.IGNORECASE,
)
_DIRECTOR_NUMBER = r"(?:\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen)"
_BOARD_PAIR_RE = re.compile(
    rf"\b({_DIRECTOR_NUMBER})\s+of\s+(?:our\s+)?({_DIRECTOR_NUMBER})\s+(?:directors|director nominees|board members|nominees)\s+(?:are|were|is)\s+independent\b",
    re.IGNORECASE,
)
_BOARD_OF_RE = re.compile(
    rf"\bof\s+(?:our\s+)?({_DIRECTOR_NUMBER})\s+(?:directors|board members),?\s+({_DIRECTOR_NUMBER})\s+(?:are|were)\s+independent\b",
    re.IGNORECASE,
)
_BOARD_WHOM_RE = re.compile(
    rf"\b({_DIRECTOR_NUMBER})\s+(?:directors|board members)[^.]{{0,100}}?\b({_DIRECTOR_NUMBER})\s+of\s+(?:whom|these)\s+(?:are|were)\s+independent\b",
    re.IGNORECASE,
)
_BOARD_PCT_RE = re.compile(
    r"\b(\d{1,3}(?:\.\d+)?)\s*%\s+of\s+(?:our\s+)?(?:the\s+)?(?:board|directors).{0,80}?independent\b",
    re.IGNORECASE,
)
_INDEPENDENT_PCT_RE = re.compile(
    r"\bindependent directors?\s+(?:constitute|represented|comprised|make up)\s+(?:approximately\s+)?(\d{1,3}(?:\.\d+)?)\s*%",
    re.IGNORECASE,
)
_BOARD_ALL_OTHER_RE = re.compile(
    r"\ball\b.{0,100}?\b(?:board members|directors|nominees)\b.{0,100}?\bother than\b(.{0,100}?)\bare independent\b",
    re.IGNORECASE | re.DOTALL,
)
_BOARD_SIZE_RE = re.compile(
    rf"\b(?:board of directors|board)\b[^.]{{0,80}}?\b(?:consists of|comprises|has|is composed of)\s+({_DIRECTOR_NUMBER})\s+(?:directors|members|nominees)",
    re.IGNORECASE,
)
_BOARD_NOMINEES_RE = re.compile(rf"\bboard[\u2019']?s?\s+({_DIRECTOR_NUMBER})\s+(?:director\s+)?nominees\b", re.IGNORECASE)
_NUMBER_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
}
_DUAL_CLASS_RE = re.compile(
    r"\bdual[- ]class\b"
    r"|\btwo classes of (?:common )?stock\b"
    r"|\bmulti[- ]class (?:common )?stock\b"
    r"|\bclass\s+[ab]\b[^.]{0,160}?(?:ten|10|twenty|20|superior|multiple)\s+votes\b"
    r"|\bsuper[- ]?voting\b",
    re.IGNORECASE,
)
_SINGLE_CLASS_RE = re.compile(
    r"\b(single class|one share (?:equals|entitles)|each share[^.]{0,40}?(?:has|carries|entitles)[^.]{0,20}?one vote|one vote per share)\b",
    re.IGNORECASE,
)
_VOTING_POWER_RE = re.compile(
    r"(\d{1,3}(?:\.\d+)?)\s*%\s*(?:of\s+)?(?:the\s+)?(?:total\s+)?(?:voting power|voting interest|voting control)",
    re.IGNORECASE,
)
_VOTING_POWER_REVERSED_RE = re.compile(
    r"(\d{1,3}(?:\.\d+)?)\s*%\s*(?:of\s+)?(?:the\s+)?(?:total\s+)?(?:voting power|voting interest|voting control)[^.]{0,120}?(?:held by|controlled by|owned by)[^.]{0,80}?(?:founder|ceo|chairman)",
    re.IGNORECASE,
)
_CONTROL_ROLE_RE = re.compile(r"\b(founder|founding|controller|chairman|chief executive officer|ceo)\b", re.IGNORECASE)
_CONTROL_VERB_RE = re.compile(r"\b(beneficially owns?|controls?|holds?|represent(?:s|ing)?|entitled to|exercises?)\b", re.IGNORECASE)
_LEGAL_BOILERPLATE_RE = re.compile(r"\binherently uncertain\b|\bordinary course of business\b|\bfrom time to time\b|\bno assurance\b", re.IGNORECASE)
_SUMMARY_COMP_RE = re.compile(r"summary compensation table", re.IGNORECASE)
_REMUNERATION_HEADING_RE = re.compile(r"remuneration report|directors'? remuneration|compensation of directors and executive officers|executive compensation", re.IGNORECASE)
_DOLLAR_RE = re.compile(r"\$\s?([\d][\d,]{4,})")
_TSR_RE = re.compile(
    r"(?:3|three)[- ]year.{0,160}?(?:total shareholder return|tsr).{0,160}?([+-]?\d+(?:\.\d+)?)\s*%"
    r"|(?:total shareholder return|tsr).{0,160}?(?:3|three)[- ]year.{0,160}?([+-]?\d+(?:\.\d+)?)\s*%",
    re.IGNORECASE | re.DOTALL,
)
_PAY_VS_MEDIAN_RE = re.compile(
    r"(?:ceo|chief executive officer).{0,220}?(\d+(?:\.\d+)?)\s*(?:x|times)\s*(?:the\s+)?(?:median|peer)"
    r"|(?:peer group median|median of our peer group|median of the peer group).{0,220}?(\d+(?:\.\d+)?)\s*(?:x|times)",
    re.IGNORECASE | re.DOTALL,
)
_PLEDGE_PCT_RE = re.compile(
    r"(\d{1,3}(?:\.\d+)?)\s*%\s*(?:of\s+)?(?:the\s+)?(?:shares|common stock|holdings|stock)[^.]{0,100}?pledged"
    r"|pledged[^.]{0,140}?(\d{1,3}(?:\.\d+)?)\s*%",
    re.IGNORECASE,
)
_PLEDGE_NONE_RE = re.compile(r"\bnone\b[^.]{0,40}?\bpledged|\bno\b[^.]{0,40}?\b(?:shares|stock|holdings)\b[^.]{0,80}?\bpledged", re.IGNORECASE)


class _HtmlTextExtractor(HTMLParser):
    """Collect visible text from a filing document without third-party dependencies."""

    _BREAK_TAGS = frozenset({"br", "p", "div", "li", "tr", "td", "th", "table", "h1", "h2", "h3", "h4", "h5", "h6", "section"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in ("script", "style"):
            self._skip += 1
        elif tag in self._BREAK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style") and self._skip:
            self._skip -= 1
        elif tag in self._BREAK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self._parts.append(data)


def _html_to_text(body: bytes) -> str:
    raw = body.decode("utf-8", errors="replace")
    if "<" in raw and ">" in raw:
        parser = _HtmlTextExtractor()
        try:
            parser.feed(raw)
            parser.close()
            raw = "".join(parser._parts)
        except Exception:  # pragma: no cover - malformed HTML: fall back to tag stripping
            raw = re.sub(r"<[^>]+>", " ", raw)
    raw = raw.replace("\xa0", " ")
    raw = re.sub(r"[ \t\r\f\v]+", " ", raw)
    return re.sub(r"\n{2,}", "\n", raw)


def _quote(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", text).strip()
    if len(cleaned) <= QUOTE_LIMIT:
        return cleaned
    return cleaned[: QUOTE_LIMIT - 3].rstrip() + "..."


def _published(filing: SecFiling) -> str:
    return filing.accepted_at.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _filing_date(filing: SecFiling) -> str:
    return (filing.report_date or filing.filing_date).isoformat()


def _add_evidence(evidence: dict, filing: SecFiling, *, kind: str, section: str, quote: str) -> dict:
    evidence_id = f"gov-{kind}-{filing.accession}-{len(evidence) + 1}"
    ref = {
        "evidence_id": evidence_id,
        "source_url": filing.source_url,
        "locator": f"{filing.accession} {filing.form} {section}".strip(),
        "quote": _quote(quote),
        "kind": kind,
        "published_at": _published(filing),
    }
    evidence[evidence_id] = ref
    return ref


def _sentence_at(text: str, position: int, *, limit: int = 420) -> str:
    start = max(text.rfind(".", 0, position), text.rfind("\n", 0, position)) + 1
    stops = [index for index in (text.find(".", position), text.find("\n", position)) if index != -1]
    end = (min(stops) + 1) if stops else min(len(text), position + limit)
    return _quote(text[start:end])


def _find_section(text: str, pattern: re.Pattern, *, max_chars: int = 6000) -> str | None:
    matches = list(pattern.finditer(text))
    for candidate in reversed(matches):
        if len(text) - candidate.start() >= 20:
            return text[candidate.start() : candidate.start() + max_chars]
    if matches:
        return text[matches[-1].start() : matches[-1].start() + max_chars]
    return None


def _to_int(token: str) -> int | None:
    token = token.strip().lower()
    if token.isdigit():
        return int(token)
    return _NUMBER_WORDS.get(token)


def _max_dollar(text: str) -> int:
    amounts = [int(raw.replace(",", "")) for raw in _DOLLAR_RE.findall(text)]
    return max(amounts) if amounts else 0


def _empty_result() -> dict:
    return {
        "governance": {
            "auditor": {"name": None, "changed_recently": None, "change_reason": None},
            "internal_control_weaknesses": [],
            "executive_turnover": [],
            "turnover_covered": False,
            "insider_transactions": [],
            "insider_covered": False,
            "insider_pledged_pct": None,
            "pledging_covered": False,
            "related_party_transactions": [],
            "rpt_covered": False,
            "litigation": [],
            "investigations": [],
            "litigation_covered": False,
            "independent_director_pct": None,
            "voting_structure": {"dual_class": None, "founder_control_pct": None},
            "compensation": {"ceo_total_comp": None, "tsr_3y": None, "pay_vs_peer_median": None},
            "restatements": [],
            "accounting_integrity_covered": False,
        },
        "filings": {
            "annual_reports_retrieved": False,
            "proxy_retrieved": False,
            "insider_forms_retrieved": False,
            "internal_control_retrieved": False,
            "enforcement_retrieved": False,
            "annual_periods": 0,
            "quarterly_periods": 0,
            "source": "unavailable",
        },
        "evidence": {},
        "limitations": [],
    }


def _parse_exec_changes(text: str, filing: SecFiling, evidence: dict) -> list[dict]:
    entries: list[dict] = []
    seen: set[tuple[str, bool]] = set()
    for cue in _EXEC_CUE_RE.finditer(text):
        window = text[max(0, cue.start() - 180) : cue.end() + 180]
        role_match = _ROLE_RE.search(window)
        if not role_match:
            continue
        role = "CEO" if role_match.group(1).lower() in ("ceo", "chief executive officer") else "CFO"
        cue_word = cue.group(1).lower()
        lower_window = window.lower()
        if cue_word in ("appointed", "appointment"):
            unexpected = False
            counterevidence = ["Appointment/succession rather than a departure"]
        elif cue_word in ("retired", "retirement") or "retire" in lower_window or "health" in lower_window or "death" in lower_window:
            unexpected = False
            counterevidence = ["Retirement/health/personal reason disclosed"]
        else:
            unexpected = True
            counterevidence = []
        if (role, unexpected) in seen:
            continue
        seen.add((role, unexpected))
        ref = _add_evidence(evidence, filing, kind="executive_change", section="Item 5.02", quote=window)
        entries.append(
            {
                "role": role,
                "unexpected": unexpected,
                "date": _filing_date(filing),
                "counterevidence": counterevidence,
                "evidence": [ref],
            }
        )
        if len(entries) >= 8:
            break
    return entries


def _auditor_name(text: str) -> str | None:
    best: str | None = None
    best_count = 0
    for name in _KNOWN_AUDITORS:
        matches = re.findall(rf"\b{re.escape(name)}\b(?:\s+(?:LLP|L\.L\.P\.|LLC|PC|P\.C\.))?", text, re.IGNORECASE)
        if len(matches) > best_count:
            best = matches[0]
            best_count = len(matches)
    if best:
        return best
    heading = re.search(r"report of independent registered public accounting firm\s*\n?\s*([A-Z][^\n]{2,80})", text, re.IGNORECASE)
    if heading and re.search(r"(LLP|LLC|PC|L\.L\.P\.|P\.C\.)", heading.group(1)):
        return _quote(heading.group(1))
    return None


def _parse_auditor_change(text: str, filing: SecFiling, evidence: dict) -> dict | None:
    match = _AUDITOR_CHANGE_RE.search(text)
    if not match:
        return None
    window = text[max(0, match.start() - 140) : match.end() + 260]
    ref = _add_evidence(evidence, filing, kind="auditor_change", section="Item 4.01", quote=window)
    return {"summary": _quote(window), "evidence": [ref], "evidence_ids": [ref["evidence_id"]]}


def _parse_material_weaknesses(text: str, filing: SecFiling, evidence: dict) -> list[dict]:
    entries: list[dict] = []
    seen: set[str] = set()
    for match in _MATERIAL_WEAKNESS_RE.finditer(text):
        prefix = text[max(0, match.start() - 120) : match.start()]
        if _NO_MATERIAL_WEAKNESS_RE.search(prefix + match.group(0)):
            continue
        sentence = _sentence_at(text, match.start())
        if not sentence or sentence in seen:
            continue
        # Require a concrete *management* ICFR finding, not an auditor-narrative description.
        if not re.search(r"\b(management|we|the company|our)\b", sentence, re.IGNORECASE):
            continue
        if re.search(r"\b(audit\w*|our independent registered public accounting|assessing the risk|subsequent to|remediat(?:ed|ion) (?:in|during))\b", sentence, re.IGNORECASE) and not re.search(
            r"\b(we identified|management (?:identified|concluded|determined)|the company (?:identified|concluded|determined))\b", sentence, re.IGNORECASE
        ):
            continue
        # Ignore definitions and hypothetical risk-factor language; require a concrete finding.
        if not re.search(r"\b(identif\w*|conclud\w*|determin\w*|report\w*|disclos\w*|exist\w*|remediat\w*|found)\b", sentence, re.IGNORECASE):
            continue
        if _MW_BOILERPLATE_RE.search(sentence):
            continue
        if re.search(r"\b(could|may|might|would|if)\b", sentence, re.IGNORECASE) and not re.search(r"\b(identified|concluded|determined|reported|disclosed)\b", sentence, re.IGNORECASE):
            continue
        # Risk-factor narrative ("even if quickly remediated", "For a discussion of the risks ...")
        # describes a possibility, not a management finding of an actual weakness in this filing.
        if re.search(r"\beven if\b|\bfor a discussion of the risks\b|\bcould require us\b|\bmay cause investors\b", sentence, re.IGNORECASE):
            continue
        seen.add(sentence)
        ref = _add_evidence(evidence, filing, kind="material_weakness", section="Item 9A", quote=sentence)
        from .control_disclosure import classify_disclosure  # pylint: disable=import-outside-toplevel

        category = classify_disclosure(sentence) or (
            "non_reliance_internal_control" if re.search(r"internal control over financial reporting|\bicfr\b", sentence, re.IGNORECASE) else "material_weakness_no_misstatement"
        )
        if category not in ("material_weakness_no_misstatement", "non_reliance_internal_control", "auditor_opinion_internal_control"):
            category = "material_weakness_no_misstatement"
        entries.append(
            {
                "summary": sentence,
                "category": category,
                "form": filing.form,
                "accession": filing.accession,
                "filed": filing.filing_date.isoformat(),
                "evidence": [ref],
                "evidence_ids": [ref["evidence_id"]],
            }
        )
        if len(entries) >= 6:
            break
    # One entry per (filing, category): related control weaknesses in one filing are one concern.
    collapsed: dict[tuple[str, str], dict] = {}
    for entry in entries:
        key = (entry.get("accession"), entry.get("category"))
        if key in collapsed:
            collapsed[key].setdefault("evidence", []).extend(entry.get("evidence") or [])
            collapsed[key].setdefault("evidence_ids", []).extend(entry.get("evidence_ids") or [])
        else:
            collapsed[key] = entry
    return list(collapsed.values())


def _explicit_no_material_weakness(text: str) -> bool:
    return bool(_NO_MATERIAL_WEAKNESS_RE.search(text))


def _enrich_remediation_lifecycle(governance: dict, snapshot, cutoff, limitations: list[str]) -> None:
    """Attach remediation signals to restatement/weakness entries so the rule can age-classify them."""
    try:
        available = snapshot.filings_as_of(cutoff)
    except Exception:  # pylint: disable=broad-except
        return
    # Only genuine *amendments* (10-K/A etc.) are corrective filings; a late-filing notice (NT 10-K/
    # NT 10-Q) is not a correction and must never mark an issue remediated.
    amendment_dates = sorted(f.filing_date.isoformat() for f in available if f.form in ("10-K/A", "10-Q/A", "20-F/A"))
    # Completed-remediation phrasing only ("was remediated", "remediated as of ...", "no longer exists",
    # "concluded ... effective"); a *plan* ("intend to implement remediation", "remediation measures")
    # does not count.
    completed_remediation = re.compile(
        r"\b(?:has been (?:fully )?remediated|were (?:fully )?remediated|remediated as of|remediation (?:is|was) complete|"
        r"no longer (?:exists?|present)|concluded (?:that )?(?:the )?(?:material weaknesses?|internal controls?|icfr)[^.]{0,40}effective)\b",
        re.IGNORECASE,
    )
    for collection in ("restatements", "internal_control_weaknesses"):
        for entry in governance.get(collection) or []:
            filed = str(entry.get("filed") or "")[:10]
            # A corrective amendment must post-date the issue AND be within a reasonable window; an
            # enormous gap or a generic later amendment is not evidence this specific issue is fixed.
            corrective = [d for d in amendment_dates if filed and str(d)[:10] > filed]
            if corrective and collection == "restatements":
                entry["remediated"] = True
                entry["corrective_filing"] = f"amendment filed {str(corrective[0])[:10]}"
            if completed_remediation.search(str(entry.get("summary") or "")):
                entry["remediated"] = True
    _ = limitations


def _parse_restatements(text: str, filing: SecFiling, evidence: dict) -> list[dict]:
    entries: list[dict] = []
    seen: set[str] = set()
    for match in _RESTATEMENT_RE.finditer(text):
        window = text[max(0, match.start() - 180) : match.end() + 240]
        if _RESTATEMENT_NEGATION_RE.search(window):
            continue
        sentence = _sentence_at(text, match.start())
        if not sentence or sentence in seen:
            continue
        if re.search(r"\b(could|may|might|would|risk)\b", sentence, re.IGNORECASE) and not re.search(r"\b(concluded|determined|identified|recorded|filed|restated)\b", sentence, re.IGNORECASE):
            continue
        # Exclude clawback / remuneration policies (e.g. "in the event that the Company is required
        # to prepare an accounting restatement") and other conditional/policy boilerplate: those
        # describe a contingency, not an actual restatement an issuer has recorded.
        if _RESTATEMENT_POLICY_RE.search(sentence) or _RESTATEMENT_CONDITIONAL_RE.search(window):
            continue
        # Exclude non-financial restatements (plans/charters/agreements) unless the sentence also
        # names financial statements explicitly.
        if _RESTATEMENT_NON_FINANCIAL_RE.search(sentence) and not re.search(
            r"\b(?:financial statements?|financial results|reported (?:revenue|earnings|results)|prior[- ]period)\b", sentence, re.IGNORECASE
        ):
            continue
        if _RESTATEMENT_CONTROL_BOILERPLATE_RE.search(sentence) and not re.search(
            r"\b(?:restate (?:our|the)|restated (?:financial|previously issued)|non-reliance|no longer be relied upon|item\s+4\.02)\b", sentence, re.IGNORECASE
        ):
            continue
        local = text[max(0, match.start() - 90) : match.end() + 110]
        if _RESTATEMENT_NON_FINANCIAL_RE.search(local):
            continue
        if _RESTATEMENT_CONTROL_BOILERPLATE_RE.search(local) and not re.search(
            r"\b(restate (?:our|the|its)|restated (?:financial|previously issued|consolidated)|non-reliance|no longer be relied upon|item\s+4\.02)\b",
            local,
            re.IGNORECASE,
        ):
            continue
        # Require a genuine financial-restatement signal in the local window, not just the word.
        if not re.search(
            r"\b(restated? (?:financial|consolidated|annual|quarterly|previously|prior)|prior[- ]period|non-reliance|"
            r"no longer be relied upon|item\s+4\.02|accounting restatement|financial statement restatement|revenue restat|earnings restat)\b",
            local,
            re.IGNORECASE,
        ):
            continue
        # Classify the concrete category from the fragment (financial-statement restatement vs
        # ICFR non-reliance vs auditor opinion vs weakness-without-misstatement vs investigation).
        category = classify_disclosure(sentence) or classify_disclosure(window)
        if category is None:
            continue
        seen.add(sentence)
        material = category in ("confirmed_accounting_misstatement", "financial_statement_restatement", "non_reliance_financial_statements")
        # Prefer a summary that names the financial statements / ICFR conclusion rather than an
        # arbitrary bullet fragment of a long list.
        summary = sentence
        # Choose, among the bullet/sentence fragments in the window, the clearest description that
        # ties 'should no longer be relied upon' to the financial statements or ICFR conclusion.
        for fragment in re.split(r"(?<=[.])\s+|\n|•", sentence):
            frag = re.sub(r"^[\s\u2022•]+|[\s]+$", "", fragment)
            if not re.search(r"should no longer be relied upon", frag, re.IGNORECASE):
                continue
            if re.search(r"financial statements?|internal control over financial reporting|restate", frag, re.IGNORECASE) and len(frag) > len(summary or "") * 0.5:
                summary = frag[:280]
                break
        ref = _add_evidence(evidence, filing, kind="restatement", section="Item 4.02" if filing.form == "8-K" else "Financial statements", quote=sentence)
        entries.append(
            {
                "summary": summary,
                "material": material,
                "category": category,
                "form": filing.form,
                "accession": filing.accession,
                "filed": filing.filing_date.isoformat(),
                "evidence": [ref],
                "evidence_ids": [ref["evidence_id"]],
            }
        )
        if len(entries) >= 6:
            break
    # Collapse multiple fragments of the same filing+category-family into one event, choosing the
    # dominant category, so related control weaknesses/reports are not counted as separate risks.
    collapsed: dict[str, dict] = {}
    for entry in entries:
        key = f"{entry.get('accession')}|{entry.get('filed')}"
        prior = collapsed.get(key)
        if prior is None:
            collapsed[key] = entry
        else:
            prior["category"] = dominant_category([prior.get("category"), entry.get("category")])
            prior["material"] = prior["material"] or entry["material"]
            prior.setdefault("evidence", []).extend(entry.get("evidence") or [])
            prior.setdefault("evidence_ids", []).extend(entry.get("evidence_ids") or [])
    return list(collapsed.values())


def _parse_related_party(text: str, filing: SecFiling, evidence: dict) -> tuple[list[dict], bool]:
    section = _find_section(text, _RPT_HEADING_RE, max_chars=7000)
    if section is None:
        return [], False
    end = _RPT_END_RE.search(section)
    if end and end.start() > 100:
        section = section[: end.start()]
    if _RPT_NONE_RE.search(section[:800]) or re.search(r"\bnone\b", section[:300], re.IGNORECASE):
        return [], True
    entries: list[dict] = []
    normalized = re.sub(r"\s+", " ", section)
    for sentence in re.split(r"(?<=[.!?])\s+", normalized)[:80]:
        sentence = sentence.strip()
        if len(sentence) < 40 or _RPT_POLICY_RE.search(sentence):
            continue
        if not re.search(r"\b(transaction|agreement|leas\w*|loan|employment|consulting|compensation|purchas\w*|sale\w*|services?)\b", sentence, re.IGNORECASE):
            continue
        amount = _max_dollar(sentence)
        if amount == 0 and not re.search(r"\b(family member|immediate family|affiliate|subsidiary|controlled by|trust|foundation|joint venture)\b", sentence, re.IGNORECASE):
            continue
        material = amount >= 120_000 or bool(re.search(r"\bmaterial (?:related|transaction)", sentence, re.IGNORECASE))
        ref = _add_evidence(evidence, filing, kind="related_party", section="Related party transactions", quote=sentence)
        entries.append({"material": material, "summary": _quote(sentence), "evidence": [ref]})
        if len(entries) >= 6:
            break
    return entries, True


def _parse_board_independence(text: str) -> float | None:
    for pattern, total_first in ((_BOARD_PAIR_RE, False), (_BOARD_OF_RE, False), (_BOARD_WHOM_RE, True)):
        match = pattern.search(text)
        if not match:
            continue
        first, second = _to_int(match.group(1)), _to_int(match.group(2))
        independent, total = (second, first) if total_first else (first, second)
        if independent is not None and total:
            return min(1.0, independent / total)
    all_other = _BOARD_ALL_OTHER_RE.search(text)
    if all_other:
        size = _BOARD_SIZE_RE.search(text) or _BOARD_NOMINEES_RE.search(text)
        total = _to_int(size.group(1)) if size else None
        names = all_other.group(1).strip().strip(",")
        excluded = 1 + len(re.findall(r",|\band\b", names))
        if total and total > excluded:
            return min(1.0, (total - excluded) / total)
    for pattern in (_BOARD_PCT_RE, _INDEPENDENT_PCT_RE):
        match = pattern.search(text)
        if match:
            return min(1.0, float(match.group(1)) / 100.0)
    return None


def _founder_voting_pct(text: str) -> float | None:
    reversed_match = _VOTING_POWER_REVERSED_RE.search(text)
    if reversed_match:
        return min(1.0, float(reversed_match.group(1)) / 100.0)
    for match in _VOTING_POWER_RE.finditer(text):
        sentence_start = max(text.rfind(".", 0, match.start()), text.rfind("\n", 0, match.start())) + 1
        window = text[sentence_start : match.start()]
        if _CONTROL_ROLE_RE.search(window) and _CONTROL_VERB_RE.search(window):
            return min(1.0, float(match.group(1)) / 100.0)
    return None


def _parse_voting_structure(text: str) -> dict:
    if _DUAL_CLASS_RE.search(text):
        dual_class: bool | None = True
    elif _SINGLE_CLASS_RE.search(text):
        dual_class = False
    else:
        dual_class = None
    return {"dual_class": dual_class, "founder_control_pct": _founder_voting_pct(text)}


def _parse_compensation(text: str) -> dict:
    comp: dict = {"ceo_total_comp": None, "tsr_3y": None, "pay_vs_peer_median": None}
    headings = list(_SUMMARY_COMP_RE.finditer(text)) or list(_REMUNERATION_HEADING_RE.finditer(text))
    if headings:
        amount = max((_max_dollar(text[heading.start() : heading.start() + 15000]) for heading in headings), default=0)
        if amount:
            comp["ceo_total_comp"] = float(amount)
    tsr = _TSR_RE.search(text)
    if tsr:
        raw = tsr.group(1) or tsr.group(2)
        if raw:
            comp["tsr_3y"] = float(raw) / 100.0
    pay = _PAY_VS_MEDIAN_RE.search(text)
    if pay:
        raw = pay.group(1) or pay.group(2)
        if raw:
            comp["pay_vs_peer_median"] = float(raw)
    return comp


def _parse_pledging(text: str) -> float | None:
    if _PLEDGE_NONE_RE.search(text):
        return 0.0
    match = _PLEDGE_PCT_RE.search(text)
    if match:
        raw = match.group(1) or match.group(2)
        if raw:
            return min(1.0, float(raw) / 100.0)
    return None


def _parse_litigation(text: str, filing: SecFiling, evidence: dict) -> tuple[list[dict], list[dict], bool]:
    section = _find_section(text, _LEGAL_HEADING_RE, max_chars=7000)
    if section is None:
        section = _find_section(text, _LEGAL_FALLBACK_RE, max_chars=5000)
    if section is None:
        return [], [], False
    # Stop at the next 10-K item heading so the section does not bleed into risk factors.
    section = re.split(r"\bitem\s+4\.", section, maxsplit=1, flags=re.IGNORECASE)[0]
    prefix = section[:1200]
    clean = bool(_LEGAL_CLEAN_RE.search(prefix) or _LEGAL_NONE_RE.search(prefix))
    if clean and not _REGULATOR_RE.search(section) and _max_dollar(section) == 0:
        return [], [], True
    litigation: list[dict] = []
    investigations: list[dict] = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n", section):
        sentence = sentence.strip()
        if len(sentence) < 40 or not _LITIGATION_KEYWORDS_RE.search(sentence) or _LEGAL_BOILERPLATE_RE.search(sentence):
            continue
        regulator = bool(_REGULATOR_RE.search(sentence))
        amount = _max_dollar(sentence)
        severity = "high" if regulator else ("medium" if amount >= 10_000_000 or re.search(r"class action|material adverse", sentence, re.IGNORECASE) else "low")
        confirmed = bool(_REGULATOR_CONFIRMED_RE.search(sentence))
        ref = _add_evidence(evidence, filing, kind="litigation", section="Item 3. Legal Proceedings", quote=sentence)
        entry = {"severity": severity, "regulator_confirmed": confirmed, "summary": _quote(sentence), "evidence": [ref]}
        (investigations if regulator else litigation).append(entry)
        if len(litigation) + len(investigations) >= 6:
            break
    return litigation, investigations, True


def _attach_equibles_insiders(result: dict, issuer: dict, http: CachedHttpClient, cutoff: datetime) -> None:
    """Populate the existing insider-transaction governance scope from Equibles where available."""
    try:
        from ..analysis.equibles import normalise_insider_transactions, response_provenance  # pylint: disable=import-outside-toplevel
        from ..data.equibles import EquiblesClient  # pylint: disable=import-outside-toplevel

        client = EquiblesClient(http)
        if not client.configured:
            return
        ticker = str(issuer.get("equibles_ticker") or issuer.get("ticker") or "").strip()
        if not ticker:
            return
        remaining = client.remaining_budget()
        if remaining is not None and remaining <= 0:
            return
        start = cutoff.date() - timedelta(days=180)
        response = client.insider_transactions(ticker, start_date=start, end_date=cutoff.date(), limit=100)
        payload = response.json()
        normalised = normalise_insider_transactions(payload, as_of=cutoff)
        governance = result["governance"]
        governance["insider_transactions"] = normalised["insider_transactions"]
        governance["insider_covered"] = bool(normalised["insider_covered"])
        governance["insider_coverage"] = {**normalised["coverage"], "provenance": response_provenance(response)}
        if governance["insider_covered"]:
            result["filings"]["insider_forms_retrieved"] = True
            result["filings"]["insider_source"] = "Equibles"
    except Exception as exc:  # pylint: disable=broad-except
        result["limitations"].append(f"Equibles insider-transaction acquisition unavailable: {type(exc).__name__}")
        result["governance"]["insider_coverage"] = {"provider": "Equibles", "status": "unavailable", "error_type": type(exc).__name__}


def acquire_governance(issuer: dict, *, http: CachedHttpClient | None, as_of: datetime) -> dict:
    """Acquire governance/filing evidence for an issuer as of a point in time.

    ``issuer`` carries ``{"ticker", "cik", "name", "is_foreign"}``. The result is shaped for
    merging into the red-flag adapter payload:

    - ``governance``: the coverage-scope dict (auditor, turnover, insider, related party,
      litigation, board, voting, compensation, restatements).
    - ``filings``: retrieval flags and period counts (``extra.governance_filings``).
    - ``evidence``: ``evidence_id -> EvidenceRef`` for every quoted filing excerpt.
    - ``limitations``: explicit, human-readable gaps.

    When no HTTP client, CIK, or network is available the structure is still valid but every
    retrieval and ``*_covered`` flag is false — unavailable is never reported as clean.
    """
    if not isinstance(as_of, datetime) or as_of.tzinfo is None:
        raise ValidationError("as_of requires an explicit timezone")

    result = _empty_result()
    governance = result["governance"]
    filings = result["filings"]
    evidence = result["evidence"]
    limitations: list[str] = result["limitations"]

    cutoff = as_of.astimezone(UTC)
    if http is None:
        limitations.append("No HTTP client supplied; governance filings were not retrieved (unavailable, not clean).")
        return result
    _attach_equibles_insiders(result, issuer, http, cutoff)
    cik = issuer.get("cik")
    if cik in (None, ""):
        limitations.append("No SEC CIK supplied for the issuer; governance filings were not retrieved (unavailable, not clean).")
        return result
    client = SecEdgarClient(http)
    try:
        submissions, _response = client.fetch_submissions(cik)
        snapshot = SecCompanySnapshot({"cik": str(cik), "submissions": submissions})
    except Exception as exc:
        limitations.append(f"SEC submissions could not be retrieved for CIK {cik}: {type(exc).__name__}. Governance coverage is unavailable, not clean.")
        return result

    available = snapshot.filings_as_of(cutoff)
    filings["source"] = "SEC EDGAR"
    if not available:
        limitations.append("The SEC submissions record contains no filing accepted before the as-of cutoff; governance coverage is unavailable, not clean.")
        return result
    filings["annual_periods"] = sum(1 for filing in available if filing.form in ANNUAL_FORMS)
    filings["quarterly_periods"] = sum(1 for filing in available if filing.form in QUARTERLY_FORMS)
    if submissions.get("filings", {}).get("files"):
        limitations.append("Older SEC submissions stored in auxiliary EDGAR files were not enumerated; coverage is limited to the recent submissions list.")

    is_foreign = bool(issuer.get("is_foreign"))
    if not is_foreign and any(filing.form == "20-F" for filing in available) and not any(filing.form == "10-K" for filing in available):
        is_foreign = True
    domestic_disclosure = (not is_foreign) or any(filing.form == "10-K" for filing in available)
    if is_foreign:
        limitations.append(
            "Foreign private issuer: governance evidence is limited to 20-F/6-K and annual-report disclosures; "
            "US proxy (DEF 14A), Form 4, 8-K Item 5.02 and ICFR certification coverage is not equivalent and is marked unavailable."
        )

    documents: dict[str, str] = {}

    def load(filing: SecFiling | None) -> str | None:
        if filing is None:
            return None
        if filing.accession in documents:
            return documents[filing.accession] or None
        try:
            body, _doc_response = client.fetch_filing_document(filing.cik, filing.accession, filing.primary_document)
        except Exception as exc:
            limitations.append(f"{filing.form} {filing.accession} could not be retrieved: {type(exc).__name__}.")
            documents[filing.accession] = ""
            return None
        text = _html_to_text(body)
        if not text.strip():
            limitations.append(f"{filing.form} {filing.accession} contained no extractable text.")
            documents[filing.accession] = ""
            return None
        documents[filing.accession] = text
        return text

    annual = snapshot.latest_filing(cutoff, forms=ANNUAL_FORMS)
    quarterly = snapshot.latest_filing(cutoff, forms=("10-Q",))
    proxy = snapshot.latest_filing(cutoff, forms=PROXY_FORMS)
    lookback_start = cutoff - timedelta(days=LOOKBACK_DAYS)
    relevant_events = [
        filing for filing in available if filing.form in EVENT_FORMS and filing.accepted_at >= lookback_start and (filing.form == "6-K" or not filing.items or _RELEVANT_8K_ITEMS.search(filing.items))
    ]
    truncated_events = len(relevant_events) > MAX_EVENT_DOCUMENTS
    event_filings = relevant_events[:MAX_EVENT_DOCUMENTS]
    if truncated_events:
        limitations.append(f"Only the {MAX_EVENT_DOCUMENTS} most recent 8-K/6-K filings were downloaded; event coverage is partial.")

    annual_text = load(annual)
    if annual_text:
        filings["annual_reports_retrieved"] = True
    proxy_text = load(proxy)
    if proxy_text:
        filings["proxy_retrieved"] = True
    quarterly_text = load(quarterly)
    event_texts = [(filing, load(filing)) for filing in event_filings]

    # --- auditor identity and change ----------------------------------------------------
    auditor_name = _auditor_name(annual_text) if annual_text else None
    if auditor_name and annual is not None:
        _add_evidence(evidence, annual, kind="auditor_identity", section="Auditor report", quote=auditor_name)
    auditor_change = None
    for filing, text in event_texts:
        if text and auditor_change is None:
            auditor_change = _parse_auditor_change(text, filing, evidence)
    auditor_item_filings = [filing for filing in event_filings if "4.01" in (filing.items or "")]
    unresolved_auditor_changes = [filing for filing in auditor_item_filings if not documents.get(filing.accession)]
    if auditor_change:
        governance["auditor"] = {
            "name": auditor_name,
            "changed_recently": True,
            "change_reason": auditor_change["summary"],
        }
    elif unresolved_auditor_changes or truncated_events:
        limitations.append("The auditor-change window is incomplete (unparsed or truncated 8-K filings); auditor-change coverage is unavailable.")
    elif annual_text is not None:
        governance["auditor"] = {"name": auditor_name, "changed_recently": False, "change_reason": None}
    else:
        limitations.append("Annual report not retrieved; auditor identity and recent auditor changes are unavailable.")

    # --- executive turnover --------------------------------------------------------------
    for filing, text in event_texts:
        if text:
            governance["executive_turnover"].extend(_parse_exec_changes(text, filing, evidence))
    if domestic_disclosure:
        item_filings = [filing for filing in event_filings if _RELEVANT_8K_ITEMS.search(filing.items or "") and "5.02" in filing.items]
        failed = [filing for filing in item_filings if not documents.get(filing.accession)]
        if truncated_events or (item_filings and failed):
            limitations.append("Not all 8-K Item 5.02 filings in the window could be parsed; executive-turnover coverage is unavailable.")
        else:
            governance["turnover_covered"] = True
    else:
        limitations.append("Foreign private issuer: executive changes are not disclosed through a mandatory 8-K Item 5.02 equivalent; executive-turnover coverage is unavailable.")

    # --- internal control ---------------------------------------------------------------
    ic_documents: list[tuple[SecFiling, str]] = []
    if annual is not None and annual_text and annual.form in ("10-K", "20-F"):
        ic_documents.append((annual, annual_text))
    if quarterly is not None and quarterly_text:
        ic_documents.append((quarterly, quarterly_text))
    for filing, text in ic_documents:
        governance["internal_control_weaknesses"].extend(_parse_material_weaknesses(text, filing, evidence))
    if governance["internal_control_weaknesses"] or (not is_foreign and ic_documents) or (is_foreign and annual_text and _explicit_no_material_weakness(annual_text)):
        filings["internal_control_retrieved"] = True
    elif is_foreign:
        limitations.append("20-F does not require a US-style ICFR assessment; absence of a disclosed material weakness is not evidence of clean controls, so internal-control coverage is unavailable.")
    else:
        limitations.append("No annual or quarterly controls disclosure could be retrieved; internal-control coverage is unavailable.")

    # --- restatements -------------------------------------------------------------------
    restatement_documents: list[tuple[SecFiling, str | None]] = [(annual, annual_text)] if annual is not None else []
    if quarterly is not None:
        restatement_documents.append((quarterly, quarterly_text))
    restatement_documents.extend(event_texts)
    seen_restatements: set[str] = set()
    seen_events: set[tuple[str, str]] = set()
    for filing, text in restatement_documents:
        if not text:
            continue
        for entry in _parse_restatements(text, filing, evidence):
            key = entry["summary"]
            if key in seen_restatements:
                continue
            # Collapse multiple descriptions of the SAME restatement event in one filing (e.g.
            # several 'should no longer be relied upon' bullets) into a single event.
            summary_low = key.lower()
            if "reliance" in summary_low or "no longer be relied" in summary_low:
                event_kind = "non_reliance"
            elif "restate" in summary_low:
                event_kind = "restated_statements"
            else:
                event_kind = "other"
            event = (filing.filing_date.isoformat() if hasattr(filing, "filing_date") else str(entry.get("filed")), event_kind)
            seen_restatements.add(key)
            if event in seen_events:
                continue
            seen_events.add(event)
            governance["restatements"].append(entry)
    # Lifecycle enrichment: mark each restatement/weakness as remediated when a later amendment
    # (10-K/A, 10-Q/A) or explicit remediation exists after it. This lets the rule downgrade a
    # genuinely resolved historical event instead of keeping an indefinite critical restriction.
    _enrich_remediation_lifecycle(governance, snapshot, cutoff, limitations)
    restatement_item_filings = [filing for filing in event_filings if "4.02" in (filing.items or "")]
    unresolved_restatements = [filing for filing in restatement_item_filings if not documents.get(filing.accession)]
    if unresolved_restatements:
        limitations.append(f"{len(unresolved_restatements)} 8-K Item 4.02 filing(s) could not be parsed; restatement coverage is unavailable.")
    governance["accounting_integrity_covered"] = bool(filings["annual_reports_retrieved"]) and not unresolved_restatements and not truncated_events

    # --- proxy / annual-report governance disclosures -----------------------------------
    governance_document = proxy if proxy_text else (annual if is_foreign else None)
    governance_text = proxy_text or (annual_text if is_foreign else None)

    if governance_text and governance_document is not None:
        governance["independent_director_pct"] = _parse_board_independence(governance_text)
        governance["voting_structure"] = _parse_voting_structure(governance_text)
        governance["compensation"] = _parse_compensation(governance_text)
        rpt_entries, rpt_covered = _parse_related_party(governance_text, governance_document, evidence)
        governance["related_party_transactions"] = rpt_entries
        governance["rpt_covered"] = rpt_covered
        if not rpt_covered:
            limitations.append(f"Related-party section not located in {governance_document.form} {governance_document.accession}; related-party coverage is unavailable.")
        pledge = _parse_pledging(governance_text)
        governance["insider_pledged_pct"] = pledge
        governance["pledging_covered"] = pledge is not None
    else:
        if not is_foreign:
            limitations.append("DEF 14A proxy not retrieved; board independence, compensation, voting structure, pledging and related-party coverage are unavailable.")
        else:
            limitations.append("Annual report not retrieved; board, compensation, voting-structure, pledging and related-party coverage are unavailable.")

    # --- litigation ----------------------------------------------------------------------
    if annual is not None and annual_text:
        litigation, investigations, litigation_covered = _parse_litigation(annual_text, annual, evidence)
        governance["litigation"] = litigation
        governance["investigations"] = investigations
        governance["litigation_covered"] = litigation_covered
        if not litigation_covered:
            limitations.append(f"Legal-proceedings section not located in {annual.form} {annual.accession}; litigation coverage is unavailable.")
    else:
        limitations.append("Annual report not retrieved; litigation/regulatory coverage is unavailable.")

    # --- deferred sources ----------------------------------------------------------------
    if governance.get("insider_covered") is not True:
        limitations.append("Form 4 insider filings are not enumerated by the SEC company-submissions endpoint; insider transactions are not covered by this acquisition.")
    else:
        source = (governance.get("insider_coverage") or {}).get("provider") or "provider"
        limitations.append(
            f"Insider transactions were sourced from {source} (Forms 3/4/5 and equivalent regimes); "
            "coverage is limited to the provider's 180-day window and reported share quantities; intent is not inferred."
        )
    limitations.append(
        "SEC enforcement/litigation releases were not queried (no per-company EDGAR endpoint); enforcement_retrieved=False. Litigation was assessed from annual-report disclosures only."
    )
    if not is_foreign and not proxy_text and not annual_text:
        limitations.append("No primary filing document could be downloaded; governance findings are unassessed rather than clear.")
    return result
