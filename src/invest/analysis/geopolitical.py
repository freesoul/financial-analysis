"""Milestone 7.2G-R9 — structured, company-specific geopolitical exposure assessment.

The legacy ``research.py`` block treats any evidence containing words such as "tariff",
"sanction", "China" or "Europe" as geopolitical risk evidence. That is a useful lead list,
but it is not an exposure assessment: it does not distinguish headquarters from revenue
geography, it does not require a dated external rule, and it cannot say whether the affected
jurisdiction is quantified, unknown, or part of an undisclosed remainder.

This module replaces keyword excerpts with a deterministic, offline, AI-free assessment:

Public API
----------
``investigate_geopolitical_exposure(*, identity, classification, segments, evidence, conditions, as_of)``

Returned schema
---------------
``available``
    ``True`` only when at least one jurisdiction split or sourced exposure exists.
``jurisdictions``
    Explicit geography disclosures: ``{geography, metric, value_or_share, value_basis, unit,
    reporting_period, denominator, evidence_ids, status}``. ``metric`` is ``revenue``,
    ``assets`` or ``operations``; ``value_basis`` is ``share`` or ``amount``; ``status`` is
    ``reported_share`` or ``reported_amount``.
``exposures``
    ``{jurisdiction, product_market_operation, risk_type, issuer_link_evidence_ids,
    external_rule_evidence_ids, status, limitations}``. ``risk_type`` is ``sanction``,
    ``export_control``, ``tariff`` or ``other``. ``status`` is
    ``identified_with_disclosed_share`` or ``identified_quantification_refused``.
``monitoring_list``
    ``{issue, affected_scope, source, next_check_trigger}``.
``coverage``
    ``{revenue_geography_known, assets_geography_known, disclosed_share_covered,
    undisclosed_remainder}``. The share fields describe the latest revenue period with an
    explicit share split; they are ``None`` when no revenue share is available.
``refusals``
    ``[{reason, scope, detail, evidence_ids}]``; ``reason`` is a stable code.
``limitations``
    Plain-string limitations, including the country-risk double-count boundary.
``narrative_links``
    Compatibility view of the existing keyword block: ``risk_evidence`` records,
    ``keyword_evidence_ids``, ``leads``, ``exposure_evidence_ids`` and the conversion rule.

Extraction and validation rules
-------------------------------
* A split is accepted only when the evidence states a **geography** together with a
  **revenue/assets/operations metric** and a **reporting period**. Percentages need a stated
  denominator ("% of revenue", "% of total assets"); absolute amounts need a stated metric and
  are retained as amounts when the consolidated denominator is unavailable.
* Headquarters/domicile text ("headquartered in ...", "domiciled in ...", "based in ...") is
  never treated as a revenue/asset/operations split.
* Percentages for the same metric and period must sum to <= 100%. A contradictory share for
  the same geography/period, or a sum above 100%, rejects the split with a refusal. A disclosed
  share below 100% is valid and the remainder is reported as ``undisclosed_remainder``.
* An exposure requires **both** a sourced issuer product/market/operation link and a dated
  external rule/official source. A keyword mention without either link stays a lead
  (``narrative_links.leads``), never an exposure.
* Unknown jurisdiction share refuses quantitative exposure. It is never reported as zero.
* The module exposes data only. It does **not** compute or apply a country risk premium;
  cost-of-capital country risk remains in ``valuation/inputs.py`` and its
  ``assert_no_country_double_count`` guard.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime

# ruff: noqa: E501

# ---------------------------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------------------------

_METRIC_PRIORITY = {"revenue": 0, "assets": 1, "operations": 2}
_RISK_PRIORITY = {"sanction": 0, "export_control": 1, "tariff": 2, "other": 3}
_SHARE_TOLERANCE = 0.001
_CONTRADICTION_TOLERANCE = 0.005
_MAX_LINK_DISTANCE = 140
_MAX_REFUSALS = 80
_MAX_LEADS = 20
_MAX_KEYWORD_RECORDS = 8
_MAX_KEYWORD_IDS = 20

_KEYWORD_TERMS = (
    "tariff",
    "export control",
    "sanction",
    "antitrust",
    "regulatory",
    "privacy",
    "geopolitical",
    "china",
    "europe",
    "jurisdiction",
)
_EXTERNAL_RULE_KINDS = frozenset({"shared_condition_event", "shared_condition", "news_headline"})
_ISSUER_EXCLUDED_KINDS = frozenset(
    {
        "shared_condition",
        "shared_condition_event",
        "peer_financial_metric",
        "sec_company_fact",
        "sec_company_fact_history",
        "fred_series",
        "market_profile_observation",
    }
)
_ISSUER_KIND_PRIORITY = {"filing_excerpt": 0, "earnings_release_excerpt": 1, "news_headline": 2}

# Geography aliases are matched longest-first. Short ambiguous abbreviations ("US", "UK",
# "EU") are deliberately omitted; "U.S."/"U.K."/"USA" are unambiguous enough.
_GEOGRAPHY_ALIASES = {
    "united states of america": "United States",
    "united states": "United States",
    "u.s.a.": "United States",
    "u.s.a": "United States",
    "u.s.": "United States",
    "u.s": "United States",
    "usa": "United States",
    "america": "Americas",
    "united kingdom": "United Kingdom",
    "u.k.": "United Kingdom",
    "u.k": "United Kingdom",
    "great britain": "United Kingdom",
    "britain": "United Kingdom",
    "greater china": "Greater China",
    "chinese mainland": "China",
    "china": "China",
    "chinese": "China",
    "hong kong": "Hong Kong",
    "taiwan": "Taiwan",
    "taiwanese": "Taiwan",
    "japan": "Japan",
    "japanese": "Japan",
    "south korea": "South Korea",
    "korean": "South Korea",
    "north korea": "North Korea",
    "korea": "South Korea",
    "india": "India",
    "indian": "India",
    "asia pacific": "Asia Pacific",
    "asia-pacific": "Asia Pacific",
    "apac": "Asia Pacific",
    "asia": "Asia",
    "australia": "Australia",
    "new zealand": "New Zealand",
    "oceania": "Oceania",
    "north american": "North America",
    "south america": "South America",
    "south american": "South America",
    "latin america": "Latin America",
    "latin american": "Latin America",
    "central america": "Central America",
    "central american": "Central America",
    "caribbean": "Caribbean",
    "americas": "Americas",
    "europe, middle east and africa": "EMEA",
    "europe, the middle east and africa": "EMEA",
    "middle east and africa": "EMEA",
    "middle east and north africa": "Middle East",
    "sub-saharan africa": "Africa",
    "southeast asia": "Asia Pacific",
    "south asia": "Asia",
    "east asia": "Asia",
    "central asia": "Asia",
    "european union": "Europe",
    "nordics": "Europe",
    "scandinavia": "Europe",
    "benelux": "Europe",
    "emea": "EMEA",
    "europe": "Europe",
    "european": "Europe",
    "middle east": "Middle East",
    "mena": "Middle East",
    "africa": "Africa",
    "canada": "Canada",
    "canadian": "Canada",
    "mexico": "Mexico",
    "mexican": "Mexico",
    "brazil": "Brazil",
    "brazilian": "Brazil",
    "argentina": "Argentina",
    "chile": "Chile",
    "colombia": "Colombia",
    "peru": "Peru",
    "germany": "Germany",
    "german": "Germany",
    "france": "France",
    "french": "France",
    "italy": "Italy",
    "italian": "Italy",
    "spain": "Spain",
    "spanish": "Spain",
    "netherlands": "Netherlands",
    "dutch": "Netherlands",
    "switzerland": "Switzerland",
    "swiss": "Switzerland",
    "ireland": "Ireland",
    "irish": "Ireland",
    "belgium": "Belgium",
    "austria": "Austria",
    "sweden": "Sweden",
    "norway": "Norway",
    "denmark": "Denmark",
    "finland": "Finland",
    "poland": "Poland",
    "portugal": "Portugal",
    "greece": "Greece",
    "turkey": "Turkey",
    "russia": "Russia",
    "russian": "Russia",
    "ukraine": "Ukraine",
    "israel": "Israel",
    "saudi arabia": "Saudi Arabia",
    "united arab emirates": "United Arab Emirates",
    "uae": "United Arab Emirates",
    "south africa": "South Africa",
    "singapore": "Singapore",
    "malaysia": "Malaysia",
    "indonesia": "Indonesia",
    "thailand": "Thailand",
    "vietnam": "Vietnam",
    "philippines": "Philippines",
    "iran": "Iran",
    "iranian": "Iran",
    "iraqi": "Iraq",
    "iraq": "Iraq",
    "syria": "Syria",
    "syrian": "Syria",
    "afghanistan": "Afghanistan",
    "afghan": "Afghanistan",
    "pakistan": "Pakistan",
    "pakistani": "Pakistan",
    "qatar": "Qatar",
    "kuwait": "Kuwait",
    "oman": "Oman",
    "bahrain": "Bahrain",
    "jordan": "Jordan",
    "lebanon": "Lebanon",
    "egypt": "Egypt",
    "egyptian": "Egypt",
    "libya": "Libya",
    "algeria": "Algeria",
    "morocco": "Morocco",
    "tunisia": "Tunisia",
    "nigeria": "Nigeria",
    "nigerian": "Nigeria",
    "kenya": "Kenya",
    "ethiopia": "Ethiopia",
    "ghana": "Ghana",
    "venezuela": "Venezuela",
    "venezuelan": "Venezuela",
    "cuba": "Cuba",
    "cuban": "Cuba",
    "ecuador": "Ecuador",
    "bolivia": "Bolivia",
    "paraguay": "Paraguay",
    "uruguay": "Uruguay",
    "costa rica": "Costa Rica",
    "panama": "Panama",
    "guatemala": "Guatemala",
    "honduras": "Honduras",
    "nicaragua": "Nicaragua",
    "dominican republic": "Dominican Republic",
    "cambodia": "Cambodia",
    "myanmar": "Myanmar",
    "mongolia": "Mongolia",
    "kazakhstan": "Kazakhstan",
    "uzbekistan": "Uzbekistan",
    "czech republic": "Czechia",
    "czechia": "Czechia",
    "hungary": "Hungary",
    "romania": "Romania",
    "bulgaria": "Bulgaria",
    "croatia": "Croatia",
    "slovakia": "Slovakia",
    "slovenia": "Slovenia",
    "serbia": "Serbia",
    "luxembourg": "Luxembourg",
    "iceland": "Iceland",
    "rest of world": "Rest of world",
    "rest of the world": "Rest of world",
    "rest of asia": "Rest of Asia",
    "rest of europe": "Rest of Europe",
    "rest of americas": "Rest of Americas",
    "other americas": "Rest of Americas",
    "western europe": "Europe",
    "eastern europe": "Europe",
    "central europe and commonwealth of independent states": "Europe",
    "central and eastern europe": "Europe",
    "asia africa oceania and middle east": "Rest of world",
    "asia-pacific and other": "Asia Pacific",
    "rest of asia pacific": "Asia Pacific",
    "greater china region": "Greater China",
    "north america and south america": "Americas",
    "united states and canada": "North America",
    "us and canada": "North America",
    "u.s. and canada": "North America",
    "north america": "North America",
    "non-us americas": "Rest of Americas",
    "other countries": "Other countries",
    "other regions": "Other regions",
    "other geographies": "Other geographies",
    "all other": "Other",
}

# ISO 3166-1 alpha-2 codes used by inline-XBRL geographic dimension members (e.g. US, JP,
# KR, TW, CN, SG). These are admitted only for explicit geography fields / exact uppercase
# member labels, never as free-text abbreviations (where "IN" or "IT" would be ambiguous).
_ISO_GEOGRAPHY = {
    "US": "United States",
    "CA": "Canada",
    "MX": "Mexico",
    "BR": "Brazil",
    "AR": "Argentina",
    "CL": "Chile",
    "CO": "Colombia",
    "PE": "Peru",
    "GB": "United Kingdom",
    "UK": "United Kingdom",
    "IE": "Ireland",
    "FR": "France",
    "DE": "Germany",
    "NL": "Netherlands",
    "BE": "Belgium",
    "LU": "Luxembourg",
    "CH": "Switzerland",
    "AT": "Austria",
    "IT": "Italy",
    "ES": "Spain",
    "PT": "Portugal",
    "SE": "Sweden",
    "NO": "Norway",
    "DK": "Denmark",
    "FI": "Finland",
    "PL": "Poland",
    "CZ": "Czechia",
    "HU": "Hungary",
    "RO": "Romania",
    "GR": "Greece",
    "TR": "Turkey",
    "RU": "Russia",
    "UA": "Ukraine",
    "IL": "Israel",
    "SA": "Saudi Arabia",
    "AE": "United Arab Emirates",
    "ZA": "South Africa",
    "EG": "Egypt",
    "NG": "Nigeria",
    "IN": "India",
    "PK": "Pakistan",
    "CN": "China",
    "HK": "Hong Kong",
    "TW": "Taiwan",
    "JP": "Japan",
    "KR": "South Korea",
    "SG": "Singapore",
    "MY": "Malaysia",
    "TH": "Thailand",
    "VN": "Vietnam",
    "ID": "Indonesia",
    "PH": "Philippines",
    "AU": "Australia",
    "NZ": "New Zealand",
}

_GEOGRAPHY_ALTERNATION = "|".join(re.escape(alias) for alias in sorted(_GEOGRAPHY_ALIASES, key=len, reverse=True))
_GEOGRAPHY_PATTERN = re.compile(rf"(?<![A-Za-z])({_GEOGRAPHY_ALTERNATION})(?![A-Za-z])", re.IGNORECASE)
_UPPER_GEOGRAPHY = {"US": "United States", "UK": "United Kingdom", "EU": "Europe"}
_UPPER_GEOGRAPHY_PATTERN = re.compile(r"(?<![A-Za-z])(US|UK|EU)(?![A-Za-z])")

_MONTH = r"(?:January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)"
_PERIOD_PATTERNS = (
    re.compile(rf"\b(?:fiscal|full[-\s]?year|calendar)\s+(?:year\s+)?(?:ended\s+{_MONTH}\s+\d{{1,2}},?\s+)?(?P<year>20\d{{2}})\b", re.IGNORECASE),
    re.compile(rf"\b(?:three|six|nine)\s+months\s+ended\s+(?P<month>{_MONTH})\s+(?P<day>\d{{1,2}}),?\s+(?P<year>20\d{{2}})\b", re.IGNORECASE),
    re.compile(r"\b(?:first|second|third|fourth)\s+quarter\s+(?:of\s+)?(?:fiscal\s+)?(?P<year>20\d{2})\b", re.IGNORECASE),
    re.compile(r"\bQ(?P<quarter>[1-4])\s*(?:FY)?\s*(?P<year>20\d{2})\b", re.IGNORECASE),
    re.compile(rf"\b(?:year|period)\s+ended\s+(?P<month>{_MONTH})\s+(?P<day>\d{{1,2}}),?\s+(?P<year>20\d{{2}})\b", re.IGNORECASE),
    re.compile(rf"\b(?:as\s+of|at)\s+(?P<month>{_MONTH})\s+(?P<day>\d{{1,2}}),?\s+(?P<year>20\d{{2}})\b", re.IGNORECASE),
    re.compile(r"\bFY\s?(?P<year>20\d{2})\b", re.IGNORECASE),
    re.compile(r"\(\s*(?P<year>20\d{2})\s*\)"),
    re.compile(r"\b(?:in|for|during)\s+(?:the\s+)?(?:fiscal\s+)?(?:year\s+)?(?P<year>20\d{2})\b", re.IGNORECASE),
)
_ISO_DATE_PATTERN = re.compile(r"\b(?P<year>20\d{2})-(?P<month>0[1-9]|1[0-2])-(?P<day>0[1-9]|[12]\d|3[01])\b")
_MONTH_DATE_PATTERN = re.compile(rf"\b(?P<month>{_MONTH})\s+(?P<day>\d{{1,2}}),?\s+(?P<year>20\d{{2}})\b", re.IGNORECASE)

_DENOM_PREFIX = r"(?:(?:total|consolidated|combined|group|company|our)\s+)?"
_METRIC = r"(?P<metric>revenues?|net\s+sales|sales|total\s+assets|assets|operations?)"
_PERCENT_ANCHOR = re.compile(rf"(?P<pct>\d{{1,3}}(?:\.\d+)?)\s*%\s+of\s+{_DENOM_PREFIX}{_METRIC}\b", re.IGNORECASE)
_AMOUNT_METRIC = r"(?P<metric>(?:net\s+)?(?:revenues?|sales)|total\s+assets|assets)"
_AMOUNT_VALUE = r"(?P<currency>US\$|[$€£¥]|USD|EUR|GBP|JPY|CNY|CAD|AUD|CHF)?\s*(?P<amount>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*(?P<scale>trillion|billion|million|thousand|bn|mn)?"
_AMOUNT_PATTERNS = (
    re.compile(rf"(?P<geo>{_GEOGRAPHY_ALTERNATION})\s+{_AMOUNT_METRIC}\s+(?:was|were|of|totaled|reached|amounted\s+to)\s+{_AMOUNT_VALUE}", re.IGNORECASE),
    re.compile(rf"{_AMOUNT_METRIC}\s+(?:in|from)\s+(?P<geo>{_GEOGRAPHY_ALTERNATION})\s+(?:was|were|of|totaled|reached|amounted\s+to)\s+{_AMOUNT_VALUE}", re.IGNORECASE),
    re.compile(rf"{_AMOUNT_METRIC}\s+(?:of|was|were|totaled|reached|amounted\s+to)\s+{_AMOUNT_VALUE}\s+(?:in|from)\s+(?P<geo>{_GEOGRAPHY_ALTERNATION})", re.IGNORECASE),
)
_SCALE_TO_MILLIONS = {"trillion": 1e6, "billion": 1e3, "million": 1.0, "thousand": 1e-3, "bn": 1e3, "mn": 1.0}
_CURRENCY_CODES = {"US$": "USD", "$": "USD", "USD": "USD", "€": "EUR", "EUR": "EUR", "£": "GBP", "GBP": "GBP", "¥": "JPY", "JPY": "JPY", "CNY": "CNY", "CAD": "CAD", "AUD": "AUD", "CHF": "CHF"}

_DOMICILE_CONTEXT = re.compile(r"\b(?:headquarter(?:ed|s)?|domiciled?|incorporated|principal\s+executive\s+offices?|based)\b[^.;]{0,50}$", re.IGNORECASE)
_SENTENCE_BOUNDARY = re.compile(r"[.!?]\s+[A-Z0-9]")

_RISK_PATTERNS = (
    ("sanction", re.compile(r"\bsanctions?\b|\bsanctioned\b", re.IGNORECASE)),
    ("export_control", re.compile(r"\bexport[-\s]?controls?\b|\bexport[-\s]?restrictions?\b|\bexport[-\s]?licen[cs]e\b|\bentity\s+list\b", re.IGNORECASE)),
    ("tariff", re.compile(r"\btariffs?\b|\banti[-\s]?dumping\b|\bcountervailing\s+dut(?:y|ies)\b|\bcustoms\s+dut(?:y|ies)\b", re.IGNORECASE)),
)
_OTHER_RULE_PATTERN = re.compile(r"\bregulations?\b|\bregulatory\b|\bantitrust\b|\brestriction?s?\b|\bbans?\b|\bexport\s+ban\b|\bimport\s+ban\b", re.IGNORECASE)
_ACTION_PATTERN = re.compile(
    r"\b(?:impos(?:e|ed|es|ing)|announc(?:e|ed|es|ing)|issu(?:e|ed|es|ing)|adopt(?:ed|s|ing)?|publish(?:ed|es|ing)?|enact(?:ed|s|ing)?|"
    r"introduc(?:ed|es|ing)|expand(?:ed|s|ing)?|rais(?:ed|es|ing)|lev(?:y|ied|ies)|ban(?:ned|s|ning)?|restrict(?:ed|s|ing)?|"
    r"sanction(?:ed|s|ing)?|approv(?:ed|es|ing)|ordered|effective|final\s+rule|executive\s+order)\b",
    re.IGNORECASE,
)
_STRUCTURED_RULE_MARKER = re.compile(r"\b(?:event_start|effective_date|publication_date|final_rule|status\s*=\s*(?:active|effective))\b", re.IGNORECASE)
_OFFICIAL_BODY = re.compile(
    r"\b(?:federal\s+register|commerce\s+department|department\s+of\s+commerce|treasury|ofac|ustr|"
    r"united\s+states\s+trade\s+representative|european\s+commission|customs|world\s+trade\s+organization|wto|"
    r"bureau\s+of\s+industry\s+and\s+security|bis)\b",
    re.IGNORECASE,
)
_GOVERNMENT_ACTOR = re.compile(
    r"\b(?:white\s+house|congress|u\.?s\.?\s+(?:government|administration|commerce|treasury|customs|trade\s+representative)|"
    r"european\s+union|eu\s+commission|chinese\s+government|ministry\s+of\s+commerce|state\s+council)\b",
    re.IGNORECASE,
)
_PRODUCT_SCOPE_PATTERN = re.compile(r"\b(?:on|covering|affecting|targeting|against|over)\s+(?P<scope>[^.;:]{3,140})", re.IGNORECASE)
_TARGETED_GEOGRAPHY_PATTERN = re.compile(r"\b(?:to|into|targeting|against)\s+([^.;]{3,80})", re.IGNORECASE)

_ISSUER_OPERATION_PATTERN = re.compile(
    r"\b(?:products?|services?|operations?|markets?|customers?|sales?|revenues?|business|segments?|exports?|imports?|"
    r"manufactur\w*|produces?|production|sells?|ships?|shipments?|suppl(?:y|ies)|equipment|devices?|technology|technologies|"
    r"software|platform|semiconductors?|chips?)\b",
    re.IGNORECASE,
)
_TOKEN_SYNONYMS = {
    "chip": "semiconductor",
    "chips": "semiconductor",
    "semiconductor": "semiconductor",
    "semiconductors": "semiconductor",
}
_STOPWORDS = frozenset(
    {
        "about",
        "after",
        "again",
        "against",
        "all",
        "also",
        "among",
        "and",
        "any",
        "are",
        "because",
        "been",
        "before",
        "being",
        "between",
        "both",
        "business",
        "but",
        "can",
        "could",
        "company",
        "customer",
        "customers",
        "during",
        "each",
        "from",
        "global",
        "have",
        "including",
        "into",
        "its",
        "market",
        "markets",
        "more",
        "most",
        "operation",
        "operations",
        "other",
        "over",
        "product",
        "products",
        "related",
        "revenue",
        "revenues",
        "risk",
        "risks",
        "sale",
        "sales",
        "segment",
        "segments",
        "service",
        "services",
        "such",
        "than",
        "that",
        "their",
        "these",
        "they",
        "this",
        "through",
        "under",
        "which",
        "while",
        "will",
        "with",
        "would",
    }
)


# ---------------------------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------------------------


def _as_date(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        pass
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        pass
    for pattern in (_MONTH_DATE_PATTERN,):
        match = pattern.search(text)
        if match:
            try:
                return datetime.strptime(f"{match.group('month')} {match.group('day')} {match.group('year')}", "%B %d %Y").date()
            except ValueError:
                continue
    return None


def _date_from_text(text: str) -> date | None:
    match = _ISO_DATE_PATTERN.search(text)
    if match:
        return _as_date(match.group(0))
    match = _MONTH_DATE_PATTERN.search(text)
    if match:
        return _as_date(match.group(0))
    return None


def _to_float(value) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _normalise_share(value) -> float | None:
    number = _to_float(value)
    if number is None:
        return None
    if 1.0 < number <= 100.0:
        number /= 100.0
    return number


def _canonical_metric(value) -> str | None:
    text = re.sub(r"\s+", " ", str(value or "").strip().lower())
    if not text:
        return None
    if "asset" in text:
        return "assets"
    if "operation" in text:
        return "operations"
    if "sale" in text or "revenue" in text:
        return "revenue"
    return None


def _canonical_geography(value) -> str | None:
    raw = str(value or "").strip()
    if raw in _UPPER_GEOGRAPHY:
        return _UPPER_GEOGRAPHY[raw]
    if len(raw) == 2 and raw.isalpha() and raw.isupper() and raw in _ISO_GEOGRAPHY:
        return _ISO_GEOGRAPHY[raw]
    # Dimension member labels can be qualified (e.g. "country:US" or "srt:JP").
    if ":" in raw:
        tail = raw.rsplit(":", 1)[-1].strip()
        if len(tail) == 2 and tail.isalpha() and tail.isupper() and tail in _ISO_GEOGRAPHY:
            return _ISO_GEOGRAPHY[tail]
    text = re.sub(r"\s+", " ", raw.lower()).strip(" .,;:")
    if not text:
        return None
    if text in _GEOGRAPHY_ALIASES:
        return _GEOGRAPHY_ALIASES[text]
    # A value such as "China and Europe" is not a single jurisdiction; callers split it first.
    return None


def _canonical_geography_loose(value) -> str | None:
    """Canonicalise a label that is explicitly a geography (segment ``geography`` fields).

    Handles filing-style labels such as ``US``, ``U.S``, ``United States (USD)`` or
    ``Americas``. Only used where the payload itself declares the field a geography,
    so a product segment name is never silently converted into a jurisdiction.
    """
    raw = str(value or "").strip()
    if not raw:
        return None
    exact = _canonical_geography(raw)
    if exact:
        return exact
    without_parenthetical = re.sub(r"\([^)]*\)", " ", raw).strip()
    exact = _canonical_geography(without_parenthetical)
    if exact:
        return exact
    if without_parenthetical.upper() in _UPPER_GEOGRAPHY:
        return _UPPER_GEOGRAPHY[without_parenthetical.upper()]
    upper_raw = without_parenthetical.strip().upper()
    if len(upper_raw) == 2 and upper_raw.isalpha() and upper_raw in _ISO_GEOGRAPHY:
        return _ISO_GEOGRAPHY[upper_raw]
    found = _geographies_in_text(without_parenthetical)
    if len(found) == 1 and len(re.findall(r"[A-Za-z]+", without_parenthetical)) <= 4:
        return found[0]
    return None


def _geographies_in_text(text: str) -> list[str]:
    found: list[str] = []
    matches = [(match.start(), match.group(0)) for match in _GEOGRAPHY_PATTERN.finditer(str(text or ""))]
    matches.extend((match.start(), match.group(0)) for match in _UPPER_GEOGRAPHY_PATTERN.finditer(str(text or "")))
    for _start, raw in sorted(matches):
        canonical = _canonical_geography(raw)
        if canonical and canonical not in found:
            found.append(canonical)
    return found


def _is_domicile_mention(text: str, start: int) -> bool:
    prefix = text[max(0, start - 70) : start]
    return bool(_DOMICILE_CONTEXT.search(prefix))


def _same_clause(text: str, start: int, end: int) -> bool:
    if start > end:
        start, end = end, start
    gap = text[start:end]
    if len(gap) > _MAX_LINK_DISTANCE:
        return False
    if ";" in gap or "\n" in gap or "\r" in gap:
        return False
    return not _SENTENCE_BOUNDARY.search(gap)


def _period_year(label: str) -> int:
    match = re.search(r"(20\d{2})", str(label or ""))
    return int(match.group(1)) if match else 0


def _period_rank(label: str) -> tuple[int, int, int, str]:
    text = str(label or "")
    year = _period_year(text)
    match = re.search(r"(20\d{2})-(\d{2})-(\d{2})", text)
    if match:
        return (year, int(match.group(2)), int(match.group(3)), text)
    match = re.search(r"\bQ([1-4])\b", text, re.IGNORECASE)
    if match:
        month = {1: 3, 2: 6, 3: 9, 4: 12}[int(match.group(1))]
        return (year, month, 31 if month == 12 else 30, text)
    match = re.search(r"\bH([12])\b", text, re.IGNORECASE)
    if match:
        month = 6 if match.group(1) == "1" else 12
        return (year, month, 31 if month == 12 else 30, text)
    if re.search(r"\b9M\b", text, re.IGNORECASE):
        return (year, 9, 30, text)
    if re.search(r"\bFY\s?\d{4}\b", text, re.IGNORECASE):
        return (year, 12, 31, text)
    return (year, 0, 0, text)


def _normalise_period(value) -> str | None:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value or "").strip()
    if not text:
        return None
    match = re.search(r"\bFY\s?(20\d{2})\b", text, re.IGNORECASE)
    if match:
        return f"FY{match.group(1)}"
    match = re.search(r"\b(20\d{2})-\d{2}-\d{2}\b", text)
    if match:
        return match.group(0)
    match = re.search(r"\bQ([1-4])\s*(?:FY\s*)?(20\d{2})\b", text, re.IGNORECASE)
    if match:
        return f"Q{match.group(1)} {match.group(2)}"
    match = re.search(r"\bH([12])\s+(20\d{2})\b", text, re.IGNORECASE)
    if match:
        return f"H{match.group(1)} {match.group(2)}"
    match = re.search(r"\b9M\s+(20\d{2})\b", text, re.IGNORECASE)
    if match:
        return f"9M {match.group(1)}"
    match = re.search(r"\b(20\d{2})\b", text)
    if match:
        return f"FY{match.group(1)}"
    return text[:40]


def _period_label_from_match(pattern_index: int, match: re.Match) -> str:
    year = match.group("year")
    groups = match.groupdict()
    if pattern_index == 0:
        return f"FY{year}"
    if pattern_index == 1:
        month = _month_number(groups.get("month"))
        day = int(groups.get("day") or 0)
        months = 3
        raw = match.group(0).lower()
        if "six" in raw:
            months = 6
        elif "nine" in raw:
            months = 9
        quarter = {3: 1, 6: 2, 9: 3, 12: 4}.get(month)
        if months == 3 and quarter and day >= 25:
            return f"Q{quarter} {year}"
        if months == 6 and month in {6, 12} and day >= 25:
            return f"H{1 if month == 6 else 2} {year}"
        if months == 9 and month in {9, 12} and day >= 25:
            return f"9M {year}"
        return f"{months}M ended {year}-{month or 0:02d}-{day:02d}"
    if pattern_index in {2, 3}:
        quarter = groups.get("quarter")
        if not quarter:
            words = {"first": "1", "second": "2", "third": "3", "fourth": "4"}
            raw = match.group(0).lower()
            quarter = next((number for word, number in words.items() if word in raw), None)
        return f"Q{quarter} {year}" if quarter else f"FY{year}"
    if pattern_index == 4:
        month = _month_number(groups.get("month"))
        day = int(groups.get("day") or 0)
        if "year" in match.group(0).lower():
            return f"FY{year}"
        quarter = {3: 1, 6: 2, 9: 3, 12: 4}.get(month)
        if quarter and day >= 25:
            return f"Q{quarter} {year}"
        return f"{year}-{month or 0:02d}-{day:02d}"
    if pattern_index == 5:
        month = _month_number(groups.get("month"))
        day = int(groups.get("day") or 0)
        return f"{year}-{month or 0:02d}-{day:02d}"
    return f"FY{year}"


def _month_number(value) -> int:
    if not value:
        return 0
    text = str(value)[:3].lower()
    months = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
    return months.get(text, 0)


def _period_matches(text: str) -> list[dict]:
    matches = []
    for index, pattern in enumerate(_PERIOD_PATTERNS):
        for match in pattern.finditer(text):
            matches.append({"start": match.start(), "end": match.end(), "label": _period_label_from_match(index, match)})
    # Remove exact duplicates, keep deterministic order.
    seen = set()
    unique = []
    for item in sorted(matches, key=lambda row: (row["start"], row["end"], row["label"])):
        key = (item["start"], item["end"], item["label"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def _period_near(text: str, start: int, end: int, record: dict, metadata: dict) -> str | None:
    centre = (start + end) / 2.0
    matches = _period_matches(text)
    if matches:
        best = min(matches, key=lambda row: (abs((row["start"] + row["end"]) / 2.0 - centre), row["start"]))
        if abs((best["start"] + best["end"]) / 2.0 - centre) <= 260:
            return best["label"]
    for key in ("period_end", "period", "reporting_period", "fiscal_period", "fiscal_year"):
        value = record.get(key) or metadata.get(key)
        label = _normalise_period(value)
        if label:
            return label
    return None


def _add_refusal(refusals: list[dict], reason: str, *, scope: str, detail: str, evidence_ids=()) -> None:
    entry = {
        "reason": reason,
        "scope": scope,
        "detail": detail,
        "evidence_ids": sorted({str(value) for value in (evidence_ids or ()) if value}),
    }
    if entry not in refusals:
        refusals.append(entry)


def _sorted_refusals(refusals: list[dict]) -> list[dict]:
    unique = {}
    for item in refusals:
        key = (item["reason"], item["scope"], item["detail"], tuple(item["evidence_ids"]))
        unique[key] = item
    return [unique[key] for key in sorted(unique)][:_MAX_REFUSALS]


# ---------------------------------------------------------------------------------------------
# Geography split extraction
# ---------------------------------------------------------------------------------------------


def _geography_mentions(text: str) -> list[dict]:
    mentions = []
    matches = [(match.start(), match.end(), match.group(0)) for match in _GEOGRAPHY_PATTERN.finditer(text)]
    matches.extend((match.start(), match.end(), match.group(0)) for match in _UPPER_GEOGRAPHY_PATTERN.finditer(text))
    for start, end, raw in sorted(matches):
        canonical = _canonical_geography(raw)
        if canonical:
            mentions.append({"start": start, "end": end, "geography": canonical})
    return mentions


def _share_anchors(text: str) -> list[dict]:
    anchors = []
    for match in _PERCENT_ANCHOR.finditer(text):
        metric = _canonical_metric(match.group("metric"))
        if not metric:
            continue
        trailing = text[match.end() : match.end() + 30].lower()
        raw = match.group(0).lower()
        # "55% of revenue growth", "55% of segment revenue" are not consolidated geography shares.
        if re.search(r"\b(?:growth|increase|decrease|decline|margin|rate)\b", trailing):
            continue
        if any(term in raw for term in ("segment", "division", "product line", "business unit", "reportable segment")):
            continue
        anchors.append(
            {
                "start": match.start(),
                "end": match.end(),
                "share": float(match.group("pct")) / 100.0,
                "metric": metric,
                "denominator": _denominator_label(metric, raw),
                "raw": match.group(0),
            }
        )
    return anchors


def _denominator_label(metric: str, raw: str) -> str:
    if metric == "assets":
        return "total assets"
    if metric == "operations":
        return "operations"
    return "total revenue" if "total" in raw.lower() else "consolidated revenue"


def _attribute_geography(text: str, anchor: dict, mentions: list[dict]) -> str | None:
    before = [mention for mention in mentions if mention["end"] <= anchor["start"] and _same_clause(text, mention["end"], anchor["start"]) and not _is_domicile_mention(text, mention["start"])]
    before.sort(key=lambda row: (anchor["start"] - row["end"], row["start"]))
    after_explicit = []
    for mention in mentions:
        if mention["start"] < anchor["end"]:
            continue
        gap = text[anchor["end"] : mention["start"]]
        if len(gap) > 70 or not _same_clause(text, anchor["end"], mention["start"]):
            continue
        if re.match(r"^[\s,]*(?:(?:was|were|is|are)\s+)?(?:(?:came|derived|generated|earned|located|held|situated)\s+)?(?:from|in|within|for)\s+(?:(?:the|its|our|their)\s+)?$", gap, re.IGNORECASE):
            after_explicit.append(mention)
    if after_explicit:
        after_explicit.sort(key=lambda row: (row["start"] - anchor["end"], row["start"]))
        return after_explicit[0]["geography"]
    if not before:
        return None
    chosen = before[0]
    for other in before[1:]:
        between = text[other["end"] : chosen["start"]]
        if chosen["start"] - other["end"] <= 16 and re.search(r"\b(?:and|or|&)\b|,", between, re.IGNORECASE):
            return None
    return chosen["geography"]


_HEADER_SCALE_RE = re.compile(r"\(\s*in\s+(thousands?|millions?|billions?)\s*\)", re.IGNORECASE)
_TABLE_AMOUNT_RE = re.compile(
    r"(?P<currency>US\$|[$€£¥]|USD|EUR|GBP|JPY|CNY|CAD|AUD|CHF)?\s*(?P<amount>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*(?P<scale>trillion|billion|million|thousand|bn|mn)?\b",
    re.IGNORECASE,
)
_TABLE_PERCENT_RE = re.compile(r"(?P<pct>\d{1,3}(?:\.\d+)?)\s*%")


def _table_geography_at_start(chunk: str) -> tuple[str, int, int] | None:
    stripped = chunk.lstrip(" \t-•*|")
    offset = len(chunk) - len(stripped)
    match = _UPPER_GEOGRAPHY_PATTERN.match(stripped)
    if match:
        canonical = _canonical_geography(match.group(0))
        if canonical:
            return canonical, offset, offset + match.end()
    match = _GEOGRAPHY_PATTERN.match(stripped)
    if match:
        canonical = _canonical_geography(match.group(0))
        if canonical:
            return canonical, offset, offset + match.end()
    the_match = re.match(r"(?:the\s+)", stripped, re.IGNORECASE)
    if the_match:
        rest = stripped[the_match.end() :]
        match = _GEOGRAPHY_PATTERN.match(rest) or _UPPER_GEOGRAPHY_PATTERN.match(rest)
        if match:
            canonical = _canonical_geography(match.group(0))
            if canonical:
                return canonical, offset + the_match.end(), offset + the_match.end() + match.end()
    # Flattened header-plus-row text: "Revenue (in millions) for FY2024: United States $5,000; ..."
    for match in list(_GEOGRAPHY_PATTERN.finditer(stripped)) + list(_UPPER_GEOGRAPHY_PATTERN.finditer(stripped)):
        prefix = stripped[: match.start()].rstrip()
        if prefix.endswith((":", "-", "–")):  # noqa: RUF001 - en dash is a real filing separator
            canonical = _canonical_geography(match.group(0))
            if canonical:
                return canonical, offset + match.start(), offset + match.end()
    return None


def _header_years(text: str) -> list[str]:
    years: list[str] = []
    for match in re.finditer(r"(?<!\d)(20\d{2})(?!\d)", text):
        label = f"FY{match.group(1)}"
        if label not in years:
            years.append(label)
    # Quarter/half column labels such as Q4 2024 take precedence when present.
    labelled = []
    for match in re.finditer(r"\b(?:Q[1-4]|H[12]|9M)\s*(?:FY\s*)?(20\d{2})\b", text, re.IGNORECASE):
        label = _normalise_period(match.group(0))
        if label and label not in labelled:
            labelled.append(label)
    return labelled or years


def _table_split_candidates(text: str, record: dict, metadata: dict, evidence_id: str, refusals: list[dict]) -> list[dict]:
    """Extract geography table rows (``United States $X`` / ``United States 45%``).

    A row is accepted only with same-row/context anchors: a metric (row or header
    within the preceding chunks), a reporting period (header year columns aligned by
    position, a row year, or record metadata), and -- for amounts -- a currency/scale
    anchor. Domicile rows are excluded. Missing anchors produce explicit refusals.
    """
    candidates: list[dict] = []
    seen: set[tuple] = set()

    def emit(geography, metric, value, basis, unit, denominator, period):
        key = (geography, metric, round(float(value), 6), basis, period)
        if key in seen:
            return
        seen.add(key)
        candidates.append(
            {
                "geography": geography,
                "metric": metric,
                "value": float(value),
                "value_basis": basis,
                "unit": unit,
                "denominator": denominator,
                "reporting_period": period,
                "evidence_ids": [evidence_id],
            }
        )

    chunks = [chunk for chunk in re.split(r"\n+", str(text or "")) if chunk.strip()]
    if len(chunks) <= 1:
        chunks = [chunk for chunk in re.split(r";\s*", str(text or "")) if chunk.strip()]
    metadata_metric = _canonical_metric(metadata.get("metric") or record.get("metric"))
    metadata_period = _normalise_period(record.get("period") or record.get("period_end") or record.get("reporting_period") or metadata.get("period") or metadata.get("period_end") or metadata.get("reporting_period"))
    metadata_currency = str(metadata.get("currency") or record.get("currency") or "").strip().upper() or None
    for index, chunk in enumerate(chunks):
        located = _table_geography_at_start(chunk)
        if not located:
            continue
        geography, _start, geo_end = located
        if _is_domicile_mention(chunk, _start):
            continue
        remainder = chunk[geo_end:]
        if not re.search(r"\d", remainder):
            continue
        context = " ".join(chunks[max(0, index - 6) : index])
        header_metric = _canonical_metric(chunk) or _canonical_metric(context) or metadata_metric
        header_years = _header_years(context) or _header_years(chunk)
        context_years_in_row = _header_years(remainder)
        scale_match = _HEADER_SCALE_RE.search(context) or _HEADER_SCALE_RE.search(chunk)
        header_scale_word = scale_match.group(1).lower().rstrip("s") if scale_match else None
        percent_header = bool(re.search(r"%|percent", context, re.IGNORECASE) and re.search(r"revenue|sales|assets|operations", context, re.IGNORECASE))
        # A flattened sentence ("North America 70% ... Europe 40%") is not a table row:
        # tokens belong to the geography they follow. Only year-column tables (header
        # years aligned one-to-one with row tokens) may carry multiple tokens per row.
        preliminary_pcts = list(_TABLE_PERCENT_RE.finditer(remainder))
        preliminary_amounts = list(_TABLE_AMOUNT_RE.finditer(remainder))
        preliminary_count = len(preliminary_pcts) or len(preliminary_amounts)
        if not (preliminary_count > 1 and len(_header_years(context)) == preliminary_count):
            next_geo = None
            for geo_match in list(_GEOGRAPHY_PATTERN.finditer(remainder)) + list(_UPPER_GEOGRAPHY_PATTERN.finditer(remainder)):
                if geo_match.start() > 0 and _canonical_geography(geo_match.group(0)):
                    next_geo = geo_match.start() if next_geo is None else min(next_geo, geo_match.start())
            if next_geo is not None:
                remainder = remainder[:next_geo]
        pct_tokens = list(_TABLE_PERCENT_RE.finditer(remainder))
        amount_tokens = [match for match in _TABLE_AMOUNT_RE.finditer(remainder) if not (match.group("pct") if "pct" in match.groupdict() else None)]
        # Percent tokens are also number tokens for the amount regex; drop overlaps.
        pct_spans = [(match.start("pct"), match.end()) for match in pct_tokens]
        amount_tokens = [match for match in amount_tokens if not any(match.start("amount") <= start < match.end("amount") for start, _end in pct_spans)]
        row_metric_word = _canonical_metric(remainder)
        metric = row_metric_word or header_metric
        is_percent_table = bool(pct_tokens) or (percent_header and not any(match.group("currency") or match.group("scale") for match in amount_tokens))
        tokens = pct_tokens or amount_tokens
        if not tokens:
            continue
        if not metric:
            _add_refusal(
                refusals,
                "missing_metric_anchor",
                scope=f"{geography}:table_row",
                detail="A geography table row has no revenue/assets/operations metric anchor in the row or its header context; no split is computed.",
                evidence_ids=[evidence_id],
            )
            continue
        periods_for_token = []
        for token_index, _token in enumerate(tokens):
            if context_years_in_row and token_index < len(context_years_in_row):
                periods_for_token.append(context_years_in_row[token_index])
            elif len(header_years) == len(tokens):
                periods_for_token.append(header_years[token_index])
            elif len(header_years) == 1:
                periods_for_token.append(header_years[0])
            elif metadata_period:
                periods_for_token.append(metadata_period)
            else:
                period_match = _period_near(chunk, geo_end, len(chunk), record, metadata)
                periods_for_token.append(period_match)
        for token, period in zip(tokens, periods_for_token, strict=False):
            if not period:
                _add_refusal(
                    refusals,
                    "missing_reporting_period",
                    scope=f"{geography}:{metric}",
                    detail="A geography table row has no reporting period (header year column, row year or metadata); no split is computed.",
                    evidence_ids=[evidence_id],
                )
                continue
            denominator = "total assets" if metric == "assets" else "operations" if metric == "operations" else "consolidated revenue"
            if pct_tokens and token in pct_tokens:
                share = float(token.group("pct")) / 100.0
                if not (0.0 <= share <= 1.0):
                    _add_refusal(refusals, "invalid_share", scope=f"{geography}:{metric}", detail=f"Table-row share {share:.4f} is outside 0%..100%.", evidence_ids=[evidence_id])
                    continue
                emit(geography, metric, share, "share", "share", denominator, period)
                continue
            if is_percent_table:
                number = _to_float(str(token.group("amount") or "").replace(",", ""))
                if number is None:
                    continue
                share = _normalise_share(number)
                if share is None or not (0.0 <= share <= 1.0):
                    _add_refusal(refusals, "invalid_share", scope=f"{geography}:{metric}", detail=f"Table-row percentage {number} is outside 0..100.", evidence_ids=[evidence_id])
                    continue
                emit(geography, metric, share, "share", "share", denominator, period)
                continue
            currency_raw = str(token.group("currency") or "").strip()
            currency = _CURRENCY_CODES.get(currency_raw.upper()) or (currency_raw.upper() if currency_raw.upper() in _CURRENCY_CODES.values() else None) or metadata_currency
            scale_word = str(token.group("scale") or "").lower() or header_scale_word
            amount = _to_float(str(token.group("amount") or "").replace(",", ""))
            if amount is None:
                continue
            if not currency and not scale_word:
                _add_refusal(
                    refusals,
                    "missing_currency_anchor",
                    scope=f"{geography}:{metric}",
                    detail="A geography amount table row has no currency or scale anchor in the row/header; no amount split is computed.",
                    evidence_ids=[evidence_id],
                )
                continue
            value_millions = amount * _SCALE_TO_MILLIONS.get(scale_word, 1.0) if scale_word else amount / 1e6
            unit = f"{currency}_millions" if currency else "millions"
            emit(geography, metric, value_millions, "amount", unit, denominator, period)
    return candidates


def _splits_from_evidence(evidence: list[dict], refusals: list[dict]) -> list[dict]:
    candidates = []
    for record in evidence:
        text = str(record.get("text") or "")
        evidence_id = str(record.get("evidence_id") or "")
        if not text or not evidence_id:
            continue
        metadata = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}
        mentions = _geography_mentions(text)
        for anchor in _share_anchors(text):
            geography = _attribute_geography(text, anchor, mentions)
            if geography is None:
                continue
            if not (0.0 <= anchor["share"] <= 1.0):
                _add_refusal(
                    refusals,
                    "invalid_share",
                    scope=f"{geography}:{anchor['metric']}",
                    detail=f"Disclosed share {anchor['share']:.4f} is outside the valid 0%..100% range.",
                    evidence_ids=[evidence_id],
                )
                continue
            period = _period_near(text, anchor["start"], anchor["end"], record, metadata)
            if not period:
                _add_refusal(
                    refusals,
                    "missing_reporting_period",
                    scope=f"{geography}:{anchor['metric']}",
                    detail="A geography split without a reporting period cannot be used for period-specific exposure.",
                    evidence_ids=[evidence_id],
                )
                continue
            candidates.append(
                {
                    "geography": geography,
                    "metric": anchor["metric"],
                    "value": anchor["share"],
                    "value_basis": "share",
                    "unit": "share",
                    "denominator": anchor["denominator"],
                    "reporting_period": period,
                    "evidence_ids": [evidence_id],
                }
            )
        for anchor in _amount_anchors(text):
            geography = anchor["geography"]
            if _is_domicile_mention(text, anchor["geo_start"]):
                continue
            period = _period_near(text, anchor["start"], anchor["end"], record, metadata)
            if not period:
                _add_refusal(
                    refusals,
                    "missing_reporting_period",
                    scope=f"{geography}:{anchor['metric']}",
                    detail="An amount-denominated geography disclosure without a reporting period cannot be used.",
                    evidence_ids=[evidence_id],
                )
                continue
            candidates.append(
                {
                    "geography": geography,
                    "metric": anchor["metric"],
                    "value": anchor["value_millions"],
                    "value_basis": "amount",
                    "unit": anchor["unit"],
                    "denominator": "total assets" if anchor["metric"] == "assets" else "consolidated revenue",
                    "reporting_period": period,
                    "evidence_ids": [evidence_id],
                }
            )
        candidates.extend(_table_split_candidates(text, record, metadata, evidence_id, refusals))
    return candidates


def _amount_anchors(text: str) -> list[dict]:
    anchors = []
    seen = set()
    for pattern in _AMOUNT_PATTERNS:
        for match in pattern.finditer(text):
            geography = _canonical_geography(match.group("geo"))
            metric = _canonical_metric(match.group("metric"))
            if not geography or metric not in {"revenue", "assets"}:
                continue
            currency = _CURRENCY_CODES.get(str(match.group("currency") or "").upper())
            scale = str(match.group("scale") or "").lower()
            if not currency and not scale:
                continue
            amount = _to_float(str(match.group("amount") or "").replace(",", ""))
            if amount is None:
                continue
            value_millions = amount * _SCALE_TO_MILLIONS.get(scale, 1.0)
            if not scale:
                value_millions = amount / 1e6
            key = (match.start(), match.end(), geography, metric)
            if key in seen:
                continue
            seen.add(key)
            anchors.append(
                {
                    "start": match.start(),
                    "end": match.end(),
                    "geo_start": match.start("geo"),
                    "geography": geography,
                    "metric": metric,
                    "value_millions": value_millions,
                    "unit": f"{currency}_millions" if currency else "millions",
                }
            )
    return sorted(anchors, key=lambda row: (row["start"], row["geo_start"]))


def _segment_rows(segments) -> list[tuple[str, dict, dict]]:
    if not segments:
        return []
    rows: list[tuple[str, dict, dict]] = []
    if isinstance(segments, list):
        for entry in segments:
            if isinstance(entry, dict):
                name = entry.get("name") or entry.get("segment") or entry.get("geography") or entry.get("region") or ""
                rows.append((str(name), entry, {}))
        return rows
    if not isinstance(segments, dict):
        return []
    container = dict(segments)
    raw = container.get("segments")
    if raw is None:
        raw = container.get("geography")
    if raw is None:
        raw = {
            key: value
            for key, value in container.items()
            if key
            not in {
                "segments",
                "geography",
                "period",
                "period_end",
                "reporting_period",
                "consolidated_revenue",
                "total_revenue",
                "total_assets",
                "currency",
                "denominator",
                "evidence_ids",
                "metric",
                "source",
            }
        }
    if isinstance(raw, list):
        for entry in raw:
            if isinstance(entry, dict):
                name = entry.get("name") or entry.get("segment") or entry.get("geography") or entry.get("region") or ""
                rows.append((str(name), entry, container))
    elif isinstance(raw, dict):
        for name, entry in raw.items():
            if isinstance(entry, dict):
                rows.append((str(name), entry, container))
            else:
                rows.append((str(name), {"value": entry}, container))
    return rows


def _splits_from_segments(segments, refusals: list[dict]) -> list[dict]:
    candidates = []
    container_period = None
    container_metric = None
    total_revenue = None
    total_assets = None
    container_evidence = []
    if isinstance(segments, dict):
        container_period = _normalise_period(segments.get("period") or segments.get("period_end") or segments.get("reporting_period"))
        container_metric = _canonical_metric(segments.get("metric"))
        total_revenue = _to_float(segments.get("consolidated_revenue") or segments.get("total_revenue"))
        total_assets = _to_float(segments.get("total_assets"))
        container_evidence = _string_list(segments.get("evidence_ids") or segments.get("evidence_id"))
    for name, entry, container in _segment_rows(segments):
        entry_period = _normalise_period(entry.get("period") or entry.get("period_end") or entry.get("reporting_period")) or container_period
        evidence_ids = sorted({*container_evidence, *_string_list(entry.get("evidence_ids") or entry.get("evidence_id"))})
        explicit_geography = any(key in entry for key in ("geography", "region")) or (isinstance(segments, dict) and "geography" in segments)
        geography = (
            _canonical_geography_loose(entry.get("geography") or entry.get("region"))
            if explicit_geography
            else None
        ) or _canonical_geography(name) or _canonical_geography(entry.get("geography") or entry.get("region") or entry.get("name")) or (_canonical_geography_loose(name) if explicit_geography else None)
        if not geography:
            exposure_map = entry.get("geographic_exposure")
            if isinstance(exposure_map, dict) and total_revenue and _to_float(entry.get("revenue")) is not None:
                base_revenue = _to_float(entry.get("revenue"))
                for raw_geography, raw_share in exposure_map.items():
                    item_geography = _canonical_geography(raw_geography)
                    share = _normalise_share(raw_share)
                    if not item_geography or share is None or base_revenue is None or not total_revenue:
                        continue
                    if not entry_period:
                        _add_refusal(
                            refusals,
                            "missing_reporting_period",
                            scope=f"{item_geography}:revenue",
                            detail="Segment geographic exposure has no reporting period and cannot be used.",
                            evidence_ids=evidence_ids,
                        )
                        continue
                    candidates.append(
                        {
                            "geography": item_geography,
                            "metric": "revenue",
                            "value": min(1.0, max(0.0, base_revenue * share / total_revenue)),
                            "value_basis": "share",
                            "unit": "share",
                            "denominator": "consolidated revenue",
                            "reporting_period": entry_period,
                            "evidence_ids": evidence_ids,
                        }
                    )
            continue
        metric = _canonical_metric(entry.get("metric")) or container_metric
        if not metric:
            if entry.get("assets") is not None or entry.get("assets_share") is not None:
                metric = "assets"
            elif entry.get("operations_share") is not None:
                metric = "operations"
            else:
                metric = "revenue"
        share = None
        scalar = entry.get("value")
        if scalar is not None and not any(key in entry for key in ("revenue_share", "assets_share", "operations_share", "share", "percentage", "pct", "revenue", "assets")):
            number = _to_float(scalar)
            if number is None:
                continue
            if total_revenue and number > 1.0 and metric == "revenue":
                share = number / total_revenue
            elif total_assets and number > 1.0 and metric == "assets":
                share = number / total_assets
            elif number > 100.0:
                _add_refusal(
                    refusals,
                    "denominator_not_stated",
                    scope=f"{geography}:{metric}",
                    detail="A scalar segment geography value is too large to be a share and no consolidated denominator was supplied.",
                    evidence_ids=evidence_ids,
                )
                continue
            else:
                share = _normalise_share(number)
        if share is None:
            share = _normalise_share(entry.get("revenue_share") if metric == "revenue" else entry.get("assets_share") if metric == "assets" else entry.get("operations_share"))
        if share is None:
            share = _normalise_share(entry.get("share") or entry.get("percentage") or entry.get("pct"))
        if share is None and metric == "revenue":
            revenue = _to_float(entry.get("revenue"))
            if revenue is not None and total_revenue and total_revenue > 0:
                share = revenue / total_revenue
        if share is None and metric == "assets":
            assets = _to_float(entry.get("assets"))
            if assets is not None and total_assets and total_assets > 0:
                share = assets / total_assets
        if share is None:
            # Period-keyed segment values, e.g. {"by_period": {"FY2024": 45, "FY2023": 40}}
            # or a list of {"period": ..., "share"/"value": ...} rows. Each period is
            # emitted separately and still requires a denominator for amounts.
            period_rows: list[tuple[str, object]] = []
            share_mapping = False
            for key in ("by_period", "by_year", "period_values", "values_by_period", "shares_by_period", "revenue_by_period"):
                mapping = entry.get(key)
                if isinstance(mapping, dict):
                    share_mapping = key == "shares_by_period"
                    period_rows.extend((str(period_key), period_value) for period_key, period_value in sorted(mapping.items()))
                    break
            if not period_rows and isinstance(entry.get("values_by_period"), list):
                period_rows = []
            if not period_rows and isinstance(entry.get("period_values"), list):
                period_rows = []
            if not period_rows:
                for item in entry.get("values") or []:
                    if isinstance(item, dict) and (item.get("period") or item.get("reporting_period")):
                        period_rows.append((str(item.get("period") or item.get("reporting_period")), item.get("share", item.get("value"))))
            if period_rows:
                denominator = "total assets" if metric == "assets" else "operations" if metric == "operations" else "consolidated revenue"
                for raw_period, raw_value in period_rows:
                    period_label = _normalise_period(raw_period)
                    number = _to_float(raw_value.get("share", raw_value.get("value")) if isinstance(raw_value, dict) else raw_value)
                    if not period_label or number is None:
                        continue
                    if isinstance(raw_value, dict) and raw_value.get("share") is not None:
                        period_share = _normalise_share(raw_value.get("share"))
                    elif share_mapping or number <= 1.0:
                        period_share = _normalise_share(number)
                    elif metric == "revenue" and total_revenue:
                        period_share = number / total_revenue
                    elif metric == "assets" and total_assets:
                        period_share = number / total_assets
                    elif number <= 100.0 and any(key in entry for key in ("by_period", "shares_by_period")):
                        period_share = _normalise_share(number)
                    else:
                        _add_refusal(
                            refusals,
                            "denominator_not_stated",
                            scope=f"{geography}:{metric}",
                            detail="Period-keyed segment amount has no consolidated denominator; no share is computed.",
                            evidence_ids=evidence_ids,
                        )
                        continue
                    if period_share is None or not (0.0 <= period_share <= 1.0):
                        continue
                    candidates.append(
                        {
                            "geography": geography,
                            "metric": metric,
                            "value": period_share,
                            "value_basis": "share",
                            "unit": "share",
                            "denominator": denominator,
                            "reporting_period": period_label,
                            "evidence_ids": evidence_ids,
                        }
                    )
                continue
        if share is None:
            if metric == "revenue" and entry.get("revenue") is not None and not total_revenue:
                _add_refusal(
                    refusals,
                    "denominator_not_stated",
                    scope=f"{geography}:revenue",
                    detail="Segment revenue is disclosed without a consolidated revenue denominator; no share is computed.",
                    evidence_ids=evidence_ids,
                )
            elif metric == "assets" and entry.get("assets") is not None and not total_assets:
                _add_refusal(
                    refusals,
                    "denominator_not_stated",
                    scope=f"{geography}:assets",
                    detail="Segment assets are disclosed without a consolidated asset denominator; no share is computed.",
                    evidence_ids=evidence_ids,
                )
            continue
        if not entry_period:
            _add_refusal(
                refusals,
                "missing_reporting_period",
                scope=f"{geography}:{metric}",
                detail="Segment geography share has no reporting period and cannot be used.",
                evidence_ids=evidence_ids,
            )
            continue
        denominator = str(entry.get("denominator") or (container.get("denominator") if isinstance(container, dict) else "") or "")
        if not denominator:
            denominator = "total assets" if metric == "assets" else "operations" if metric == "operations" else "consolidated revenue"
        candidates.append(
            {
                "geography": geography,
                "metric": metric,
                "value": share,
                "value_basis": "share",
                "unit": "share",
                "denominator": denominator,
                "reporting_period": entry_period,
                "evidence_ids": evidence_ids,
            }
        )
    return candidates


def _string_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (str, dict)):
        value = [value]
    result = []
    for item in value:
        if isinstance(item, dict):
            item = item.get("evidence_id") or item.get("source_evidence_id")
        if item and str(item) not in result:
            result.append(str(item))
    return result


# ---------------------------------------------------------------------------------------------
# Split validation and coverage
# ---------------------------------------------------------------------------------------------


def _validate_splits(candidates: list[dict], refusals: list[dict]) -> list[dict]:
    grouped = defaultdict(list)
    for candidate in candidates:
        grouped[(candidate["metric"], candidate["reporting_period"])].append(candidate)
    valid = []
    for (metric, period), rows in sorted(grouped.items(), key=lambda item: (item[0][0], item[0][1])):
        share_rows = [row for row in rows if row["value_basis"] == "share"]
        amount_rows = [row for row in rows if row["value_basis"] == "amount"]
        by_geography = defaultdict(list)
        for row in share_rows:
            value = float(row["value"])
            if not (0.0 <= value <= 1.0):
                _add_refusal(
                    refusals,
                    "invalid_share",
                    scope=f"{row['geography']}:{metric}:{period}",
                    detail=f"Disclosed share {value:.4f} is outside the valid 0%..100% range.",
                    evidence_ids=row["evidence_ids"],
                )
                continue
            by_geography[row["geography"]].append(row)
        merged_shares = {}
        for geography, geography_rows in sorted(by_geography.items()):
            values = sorted(float(row["value"]) for row in geography_rows)
            if values[-1] - values[0] > _CONTRADICTION_TOLERANCE:
                _add_refusal(
                    refusals,
                    "contradictory_geography_share",
                    scope=f"{geography}:{metric}:{period}",
                    detail=f"Conflicting disclosed shares for the same geography and period: {values}; the geography is rejected rather than choosing one.",
                    evidence_ids=[evidence for row in geography_rows for evidence in row["evidence_ids"]],
                )
                continue
            merged_shares[geography] = {
                "value": values[0],
                "denominator": min({str(row.get("denominator") or "") for row in geography_rows}),
                "evidence_ids": sorted({evidence for row in geography_rows for evidence in row["evidence_ids"]}),
            }
        covered = sum(item["value"] for item in merged_shares.values())
        if covered > 1.0 + _SHARE_TOLERANCE:
            _add_refusal(
                refusals,
                "share_sum_exceeds_100",
                scope=f"{metric}:{period}",
                detail=f"Disclosed {metric} geography shares for {period} sum to {covered:.4f} (>100%); the split is rejected, not normalised.",
                evidence_ids=sorted({evidence for row in share_rows for evidence in row["evidence_ids"]}),
            )
            merged_shares = {}
        for geography, item in sorted(merged_shares.items()):
            valid.append(
                {
                    "geography": geography,
                    "metric": metric,
                    "value_or_share": round(item["value"], 6),
                    "value_basis": "share",
                    "unit": "share",
                    "reporting_period": period,
                    "denominator": item["denominator"] or ("total assets" if metric == "assets" else "operations" if metric == "operations" else "consolidated revenue"),
                    "evidence_ids": item["evidence_ids"],
                    "status": "reported_share",
                }
            )
        # Amount rows are retained only when no share row exists for the same geography.
        amount_by_geography = defaultdict(list)
        for row in amount_rows:
            amount_by_geography[row["geography"]].append(row)
        for geography, geography_rows in sorted(amount_by_geography.items()):
            units = {row["unit"] for row in geography_rows}
            values = sorted(float(row["value"]) for row in geography_rows)
            if len(units) > 1 or (values and values[-1] - values[0] > max(0.005, abs(values[-1]) * 0.005)):
                _add_refusal(
                    refusals,
                    "contradictory_geography_amount",
                    scope=f"{geography}:{metric}:{period}",
                    detail=f"Conflicting amount disclosures or units for the same geography and period: {values} {sorted(units)}; the geography is rejected.",
                    evidence_ids=[evidence for row in geography_rows for evidence in row["evidence_ids"]],
                )
                continue
            if geography in merged_shares:
                existing = next((row for row in valid if row["geography"] == geography and row["metric"] == metric and row["reporting_period"] == period), None)
                if existing is not None:
                    existing["evidence_ids"] = sorted({*existing["evidence_ids"], *(evidence for row in geography_rows for evidence in row["evidence_ids"])})
                    continue
            valid.append(
                {
                    "geography": geography,
                    "metric": metric,
                    "value_or_share": round(float(geography_rows[0]["value"]), 6),
                    "value_basis": "amount",
                    "unit": geography_rows[0]["unit"],
                    "reporting_period": period,
                    "denominator": geography_rows[0]["denominator"],
                    "evidence_ids": sorted({evidence for row in geography_rows for evidence in row["evidence_ids"]}),
                    "status": "reported_amount",
                }
            )
    valid.sort(key=lambda row: (_METRIC_PRIORITY.get(row["metric"], 9), -_period_year(row["reporting_period"]), row["reporting_period"], row["geography"]))
    return valid


def _latest_share_coverage(rows: list[dict]) -> tuple[float | None, float | None, str | None]:
    share_rows = [row for row in rows if row["value_basis"] == "share"]
    if not rows:
        return None, None, None
    latest_period = max({row["reporting_period"] for row in rows}, key=_period_rank)
    latest_rows = [row for row in share_rows if row["reporting_period"] == latest_period]
    if not latest_rows:
        return None, None, latest_period
    covered = min(1.0, max(0.0, sum(float(row["value_or_share"]) for row in latest_rows)))
    remainder = max(0.0, 1.0 - covered)
    return float(round(covered, 6)), float(round(remainder, 6)), latest_period


def _coverage(jurisdictions: list[dict], refusals: list[dict]) -> dict:
    revenue_rows = [row for row in jurisdictions if row["metric"] == "revenue"]
    asset_rows = [row for row in jurisdictions if row["metric"] == "assets"]
    revenue_known = bool(revenue_rows)
    assets_known = bool(asset_rows)
    covered, remainder, latest_period = _latest_share_coverage(revenue_rows)
    if not revenue_known:
        _add_refusal(
            refusals,
            "revenue_geography_unknown",
            scope="revenue",
            detail="No explicit revenue geography split with a reporting period and stated denominator was found; revenue-weighted geopolitical exposure is refused, not zero.",
        )
        _add_refusal(
            refusals,
            "quantitative_exposure_refused_unknown_jurisdiction_share",
            scope="revenue",
            detail="Revenue geography is unknown; no revenue-weighted quantitative exposure is asserted, and unknown is not zero.",
        )
    elif covered is None:
        _add_refusal(
            refusals,
            "revenue_geography_share_undisclosed",
            scope="revenue",
            detail=f"Revenue geography is disclosed as absolute amounts for {latest_period or 'the latest period'} without a share; share-weighted exposure is refused.",
        )
    if not assets_known:
        _add_refusal(
            refusals,
            "assets_geography_unknown",
            scope="assets",
            detail="No explicit asset geography split was found; asset-weighted geopolitical exposure is refused, not zero.",
        )
    return {
        "revenue_geography_known": revenue_known,
        "assets_geography_known": assets_known,
        "disclosed_share_covered": covered,
        "undisclosed_remainder": remainder,
    }


# ---------------------------------------------------------------------------------------------
# External rules
# ---------------------------------------------------------------------------------------------


def _canonical_risk_type(value) -> str | None:
    text = re.sub(r"[\s-]+", "_", str(value or "").strip().lower())
    if not text:
        return None
    if "sanction" in text:
        return "sanction"
    if "export" in text and ("control" in text or "restriction" in text or "license" in text or "licence" in text or "ban" in text):
        return "export_control"
    if "tariff" in text or "duty" in text or "customs" in text:
        return "tariff"
    if any(term in text for term in ("regulation", "regulatory", "antitrust", "restriction", "ban", "investigation")):
        return "other"
    return None


def _risk_types_from_text(text: str) -> tuple[str, ...]:
    found = [risk_type for risk_type, pattern in _RISK_PATTERNS if pattern.search(text)]
    if found:
        return tuple(sorted(set(found), key=lambda item: _RISK_PRIORITY[item]))
    if _OTHER_RULE_PATTERN.search(text):
        return ("other",)
    return ()


def _condition_rows(conditions) -> list[dict]:
    if not isinstance(conditions, dict):
        return []
    rows = []

    def looks_like_rule(value: dict) -> bool:
        return any(key in value for key in ("risk_type", "type", "jurisdiction", "jurisdictions", "countries", "product_scope", "effective_date", "event_start_date"))

    for key in ("event_duration", "external_rules", "regulatory_events", "events", "rules"):
        value = conditions.get(key)
        if isinstance(value, list):
            rows.extend(item for item in value if isinstance(item, dict))
        elif isinstance(value, dict):
            if looks_like_rule(value):
                rows.append(value)
            else:
                rows.extend(item for item in value.values() if isinstance(item, dict))
    if looks_like_rule(conditions):
        rows.append(conditions)
    unique = []
    seen = set()
    for row in rows:
        key = (str(row.get("event_id") or ""), str(row.get("name") or row.get("title") or ""), str(row.get("effective_date") or row.get("event_start_date") or ""))
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return unique


def _date_from_row(row: dict) -> date | None:
    for key in ("effective_date", "publication_date", "event_start_date", "announced_at", "date"):
        parsed = _as_date(row.get(key))
        if parsed:
            return parsed
    timeline = row.get("timeline") or row.get("documents")
    if isinstance(timeline, list):
        dates = []
        for document in timeline:
            if not isinstance(document, dict):
                continue
            parsed = _as_date(document.get("publication_date") or document.get("effective_date") or document.get("date"))
            if parsed:
                dates.append(parsed)
        if dates:
            return min(dates)
    return _date_from_text(" ".join(str(row.get(key) or "") for key in ("name", "title", "description", "product_scope")))


def _first_source(value) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        for item in value:
            source = _first_source(item)
            if source:
                return source
        return ""
    if isinstance(value, dict):
        for key in ("source_url", "url", "source", "publisher", "provider", "name"):
            if isinstance(value.get(key), str) and value[key].strip():
                return value[key].strip()
        for item in value.values():
            source = _first_source(item)
            if source:
                return source
    return ""


def _source_from_row(row: dict) -> str:
    for key in ("source_url", "url", "source", "publisher", "provider"):
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return _first_source(row.get("sources"))


def _match_condition_evidence(row: dict, event_id: str, name: str, evidence: list[dict]) -> list[str]:
    matched = []
    for record in sorted(evidence, key=lambda item: str(item.get("evidence_id") or "")):
        evidence_id = str(record.get("evidence_id") or "")
        if not evidence_id or record.get("kind") not in _EXTERNAL_RULE_KINDS:
            continue
        metadata = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}
        text = str(record.get("text") or "")
        if (event_id and str(metadata.get("event_id") or "") == event_id) or (event_id and event_id in text) or (name and len(name) >= 12 and name.lower() in text.lower()):
            matched.append(evidence_id)
    return sorted(set(matched))


def _date_from_evidence_record(record: dict) -> date | None:
    for key in ("published_at", "date", "event_date", "effective_date"):
        parsed = _as_date(record.get(key))
        if parsed:
            return parsed
    return _date_from_text(str(record.get("text") or ""))


def _product_scope_from_text(text: str) -> str:
    match = _PRODUCT_SCOPE_PATTERN.search(text)
    if not match:
        return ""
    scope = match.group("scope")
    scope = re.split(r"\s+(?:jurisdiction|event_start|effective_date|effective|starting|status)\b", scope, maxsplit=1, flags=re.IGNORECASE)[0]
    return re.sub(r"\s+", " ", scope).strip(" ,")


def _affected_geographies(text: str) -> list[str]:
    targeted = []
    for match in _TARGETED_GEOGRAPHY_PATTERN.finditer(text):
        targeted.extend(_geographies_in_text(match.group(1)))
    if targeted:
        return sorted(set(targeted))
    return sorted(set(_geographies_in_text(text)))


_LIFECYCLE_PATTERNS = (
    ("enforcement", re.compile(r"\benforcement|enforced|fine[sd]? imposed|penalty imposed|sanctions imposed\b", re.IGNORECASE)),
    ("legal_implementation", re.compile(r"\beffective|final rule|enacted|in force|signed into law|implemented|active\b", re.IGNORECASE)),
    ("proposal", re.compile(r"\bpropos(?:e|es|ed|al)|draft rule|under consideration\b", re.IGNORECASE)),
    ("announcement", re.compile(r"\bannounc\w*|published|issued\b", re.IGNORECASE)),
)
_OBSERVED_CONSEQUENCE_RE = re.compile(r"\bresulted in|led to|caused|observed|revenue fell|loss reported|impacted sales\b", re.IGNORECASE)
_COUNTEREVIDENCE_RE = re.compile(r"\bno material impact|not material|denies|denied|does not affect|no exposure|unaffected\b", re.IGNORECASE)


def _lifecycle_stage(text: str, status: str = "") -> str:
    status_text = str(status or "").strip().lower()
    if status_text in {"proposed", "proposal", "draft"}:
        return "proposal"
    if status_text in {"announced", "announcement"}:
        return "announcement"
    if status_text in {"effective", "active", "implemented", "in_force", "final"}:
        return "legal_implementation"
    if status_text in {"enforcement", "enforced"}:
        return "enforcement"
    if status_text in {"observed", "observed_consequence"}:
        return "observed_consequence"
    combined = str(text or "")
    if _OBSERVED_CONSEQUENCE_RE.search(combined):
        return "observed_consequence"
    return next((name for name, pattern in _LIFECYCLE_PATTERNS if pattern.search(combined)), "unknown")


def _external_rules(conditions, evidence: list[dict], as_of: date | None, refusals: list[dict]) -> list[dict]:
    evidence_by_id = {str(record.get("evidence_id")): record for record in evidence if record.get("evidence_id")}
    rules = []
    used_evidence = set()
    for row in _condition_rows(conditions):
        event_id = str(row.get("event_id") or row.get("rule_id") or row.get("id") or "")
        name = str(row.get("name") or row.get("title") or row.get("description") or event_id or "")
        product_scope = str(row.get("product_scope") or row.get("products") or row.get("product") or row.get("scope") or "").strip()
        explicit_risk = _canonical_risk_type(row.get("risk_type") or row.get("type") or row.get("category"))
        risk_types = (explicit_risk,) if explicit_risk else _risk_types_from_text(" ".join(part for part in (name, product_scope) if part))
        if not risk_types:
            _add_refusal(
                refusals,
                "external_rule_risk_type_unknown",
                scope=event_id or name or "condition_event",
                detail="A condition event has no recognized sanction/export-control/tariff/regulation risk type.",
            )
            continue
        raw_jurisdiction = row.get("jurisdiction") or row.get("jurisdictions") or row.get("countries") or row.get("geography") or ""
        if isinstance(raw_jurisdiction, (list, tuple)):
            raw_jurisdiction = "; ".join(str(item) for item in raw_jurisdiction)
        jurisdictions = sorted(set(_geographies_in_text(str(raw_jurisdiction))))
        if not jurisdictions:
            jurisdictions = sorted(set(_geographies_in_text(" ".join(part for part in (name, product_scope) if part))))
        if not jurisdictions:
            _add_refusal(
                refusals,
                "external_rule_jurisdiction_unknown",
                scope=event_id or name or "condition_event",
                detail="A dated condition event names no recognized jurisdiction; exposure cannot be attributed.",
            )
            continue
        explicit_ids = _string_list(row.get("evidence_ids") or row.get("evidence_id") or row.get("source_evidence_ids"))
        matched_ids = _match_condition_evidence(row, event_id, name, evidence)
        lookup_ids = sorted({*explicit_ids, *matched_ids})
        rule_date = _date_from_row(row)
        if rule_date is None:
            for evidence_id in lookup_ids:
                rule_date = _date_from_evidence_record(evidence_by_id.get(evidence_id) or {})
                if rule_date:
                    break
        if rule_date is None:
            _add_refusal(
                refusals,
                "external_rule_undated",
                scope=event_id or name or "condition_event",
                detail="A condition event has no dated publication/effective date; it remains a lead, not a sourced exposure.",
                evidence_ids=lookup_ids,
            )
            continue
        if as_of is not None and rule_date > as_of:
            _add_refusal(
                refusals,
                "external_rule_after_as_of",
                scope=event_id or name or "condition_event",
                detail=f"Condition event dated {rule_date.isoformat()} is after the as_of cutoff {as_of.isoformat()}; not available at this cutoff.",
                evidence_ids=lookup_ids,
            )
            continue
        evidence_ids = lookup_ids
        synthetic_evidence = False
        if not evidence_ids:
            reference = event_id or re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
            if not reference:
                _add_refusal(
                    refusals,
                    "external_rule_unidentified",
                    scope="condition_event",
                    detail="A condition event has no id, name, source or matching evidence id and cannot be cited.",
                )
                continue
            evidence_ids = [f"CONDITION_EVENT_{reference.upper()}"]
            synthetic_evidence = True
        source = _source_from_row(row)
        if not source:
            for evidence_id in lookup_ids:
                record = evidence_by_id.get(evidence_id) or {}
                source = str(record.get("source_url") or record.get("publisher") or record.get("provider") or "")
                if source:
                    break
        status_text = str(row.get("status") or row.get("lifecycle_stage") or "").strip()
        effective_date = _as_date(row.get("effective_date")) or rule_date
        publication_date = _as_date(row.get("publication_date")) or rule_date
        end_date = _as_date(row.get("end_date") or row.get("expiry_date"))
        duration_value = str(row.get("duration") or row.get("expected_duration") or "").strip() or None
        rules.append(
            {
                "risk_types": risk_types,
                "jurisdictions": tuple(jurisdictions),
                "product_scope": product_scope,
                "date": rule_date.isoformat(),
                "effective_date": effective_date.isoformat() if effective_date else rule_date.isoformat(),
                "publication_date": publication_date.isoformat() if publication_date else rule_date.isoformat(),
                "end_date": end_date.isoformat() if end_date else None,
                "duration": duration_value,
                "status": status_text or None,
                "lifecycle_stage": _lifecycle_stage(" ".join(part for part in (name, product_scope, str(row.get("description") or "")) if part), status_text),
                "name": name or event_id or "external rule",
                "event_id": event_id,
                "source": source or "shared conditions",
                "evidence_ids": tuple(evidence_ids),
                "matched_evidence_ids": tuple(matched_ids),
                "synthetic_evidence": synthetic_evidence,
                "origin": "conditions",
            }
        )
        used_evidence.update(lookup_ids)
    for record in sorted(evidence, key=lambda item: str(item.get("evidence_id") or "")):
        evidence_id = str(record.get("evidence_id") or "")
        if not evidence_id or evidence_id in used_evidence:
            continue
        kind = str(record.get("kind") or "")
        if kind not in _EXTERNAL_RULE_KINDS:
            continue
        text = str(record.get("text") or "")
        metadata = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}
        explicit_risk = _canonical_risk_type(metadata.get("risk_type") or metadata.get("type") or record.get("risk_type"))
        risk_types = (explicit_risk,) if explicit_risk else _risk_types_from_text(text)
        if not risk_types:
            continue
        structured = bool(_STRUCTURED_RULE_MARKER.search(text)) or any(
            key in metadata or key in record for key in ("risk_type", "jurisdiction", "jurisdictions", "effective_date", "event_id", "product_scope", "scope")
        )
        action = bool(_ACTION_PATTERN.search(text) or structured)
        official = bool(_OFFICIAL_BODY.search(text) or _GOVERNMENT_ACTOR.search(text) or re.search(r"\bofficial\b", text, re.IGNORECASE))
        if not action:
            continue
        if kind == "news_headline" and not official and not structured:
            continue
        rule_date = _date_from_evidence_record(record)
        if rule_date is None:
            _add_refusal(
                refusals,
                "external_rule_undated",
                scope=evidence_id,
                detail="External-rule evidence has no dated publication/effective date; it remains a lead, not a sourced exposure.",
                evidence_ids=[evidence_id],
            )
            continue
        if as_of is not None and rule_date > as_of:
            _add_refusal(
                refusals,
                "external_rule_after_as_of",
                scope=evidence_id,
                detail=f"External rule dated {rule_date.isoformat()} is after the as_of cutoff {as_of.isoformat()}; not available at this cutoff.",
                evidence_ids=[evidence_id],
            )
            continue
        jurisdictions = sorted(set(_geographies_in_text(str(metadata.get("jurisdiction") or metadata.get("jurisdictions") or metadata.get("geography") or "")))) or _affected_geographies(text)
        if not jurisdictions:
            _add_refusal(
                refusals,
                "external_rule_jurisdiction_unknown",
                scope=evidence_id,
                detail="External-rule evidence names no recognized affected jurisdiction.",
                evidence_ids=[evidence_id],
            )
            continue
        structured_scope = str(metadata.get("product_scope") or metadata.get("scope") or "").strip()
        effective_date = _as_date(metadata.get("effective_date") or record.get("effective_date")) or rule_date
        publication_date = _as_date(metadata.get("publication_date") or record.get("published_at") or record.get("published")) or rule_date
        status_text = str(metadata.get("status") or metadata.get("lifecycle_stage") or record.get("status") or "").strip()
        rules.append(
            {
                "risk_types": risk_types,
                "jurisdictions": tuple(jurisdictions),
                "product_scope": structured_scope or _product_scope_from_text(text),
                "date": rule_date.isoformat(),
                "effective_date": effective_date.isoformat() if effective_date else rule_date.isoformat(),
                "publication_date": publication_date.isoformat() if publication_date else rule_date.isoformat(),
                "end_date": None,
                "duration": str(metadata.get("duration") or metadata.get("expected_duration") or "").strip() or None,
                "status": status_text or None,
                "lifecycle_stage": _lifecycle_stage(text, status_text),
                "name": str(record.get("publisher") or record.get("provider") or "external rule"),
                "event_id": str(metadata.get("event_id") or ""),
                "source": str(record.get("source_url") or record.get("publisher") or record.get("provider") or ""),
                "evidence_ids": (evidence_id,),
                "matched_evidence_ids": (evidence_id,),
                "synthetic_evidence": False,
                "origin": "evidence",
            }
        )
    rules.sort(key=lambda row: (str(row.get("event_id") or ""), row["date"], row["name"], row["evidence_ids"]))
    return rules


# ---------------------------------------------------------------------------------------------
# Issuer links and exposures
# ---------------------------------------------------------------------------------------------


def _tokens(text: str) -> set[str]:
    result = set()
    for raw in re.findall(r"[a-z]{4,}", str(text or "").lower()):
        token = raw
        if token.endswith("ies") and len(token) > 4:
            token = token[:-3] + "y"
        elif token.endswith("s") and not token.endswith(("ss", "us", "is")) and len(token) > 4:
            token = token[:-1]
        token = _TOKEN_SYNONYMS.get(token, token)
        if token not in _STOPWORDS:
            result.add(token)
    return result


def _geography_tokens() -> set[str]:
    tokens = set()
    for alias, canonical in _GEOGRAPHY_ALIASES.items():
        tokens.update(_tokens(alias))
        tokens.update(_tokens(canonical))
    return tokens


_GEOGRAPHY_TOKEN_SET = _geography_tokens()


def _scope_tokens(scope: str) -> set[str]:
    return _tokens(scope) - _GEOGRAPHY_TOKEN_SET


def _issuer_keys(identity: dict) -> set[str]:
    keys = set()
    for key in ("company_id", "ticker", "cik"):
        value = identity.get(key) if isinstance(identity, dict) else None
        if value:
            keys.add(str(value).strip().lower())
    return keys


def _text_mentions_issuer(text: str, identity: dict) -> bool:
    lower = str(text or "").lower()
    for key in ("ticker", "company_id"):
        value = str(identity.get(key) or "").strip().lower() if isinstance(identity, dict) else ""
        if value and len(value) >= 2 and re.search(rf"(?<![a-z0-9]){re.escape(value)}(?![a-z0-9])", lower):
            return True
    name = str(identity.get("name") or "").strip().lower() if isinstance(identity, dict) else ""
    if name and len(name) >= 4 and name in lower:
        return True
    name_tokens = [token for token in re.findall(r"[a-z]{4,}", name) if token not in {"corp", "corporation", "company", "group", "holdings", "limited", "the"}]
    return any(re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", lower) for token in name_tokens)


def _is_issuer_record(record: dict, identity: dict, issuer_keys: set[str]) -> bool:
    kind = str(record.get("kind") or "")
    if kind in _ISSUER_EXCLUDED_KINDS:
        return False
    company_id = str(record.get("company_id") or "").strip().lower()
    if company_id and company_id in issuer_keys:
        return True
    if company_id and company_id not in {"", "global", "unknown"}:
        return False
    return _text_mentions_issuer(str(record.get("text") or ""), identity)


def _segment_labels(classification: dict, segments) -> list[str]:
    labels = []
    if isinstance(classification, dict):
        for key in ("primary_activity", "classification"):
            value = classification.get(key)
            if isinstance(value, str) and value.strip() and not _canonical_geography(value):
                labels.append(value.strip())
        for key in ("segment_classifications", "segments"):
            rows = classification.get(key)
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, dict):
                        name = str(row.get("name") or "").strip()
                        if name and not _canonical_geography(name):
                            labels.append(name)
    for name, _entry, _container in _segment_rows(segments):
        if name and not _canonical_geography(name):
            labels.append(name)
    return list(dict.fromkeys(labels))


def _sentence_span(text: str, position: int) -> str:
    start = max(text.rfind(".", 0, position), text.rfind(";", 0, position), text.rfind("\n", 0, position)) + 1
    endings = [index for index in (text.find(".", position), text.find(";", position), text.find("\n", position)) if index != -1]
    end = min(endings) if endings else len(text)
    return re.sub(r"\s+", " ", text[start:end]).strip()


def _operation_label(text: str, classification: dict, segments) -> str:
    lower = text.lower()
    for label in _segment_labels(classification, segments):
        if label.lower() in lower:
            return label
    for label in _segment_labels(classification, segments):
        tokens = _tokens(label)
        if tokens and tokens.issubset(_tokens(text)):
            return label
    match = _ISSUER_OPERATION_PATTERN.search(text)
    if match:
        sentence = _sentence_span(text, match.start())
        return sentence[:200].strip(" ,;")
    return "issuer operations"


def _rule_matches_text(rule: dict, text: str) -> dict | None:
    text_geographies = set(_geographies_in_text(text))
    mentioned = [jurisdiction for jurisdiction in rule["jurisdictions"] if jurisdiction in text_geographies]
    scope_tokens = _scope_tokens(rule.get("product_scope") or "")
    scope_hit = bool(scope_tokens and scope_tokens.intersection(_tokens(text)))
    if mentioned:
        return {"jurisdictions": mentioned, "scope_hit": scope_hit, "jurisdiction_via_scope_only": False}
    if scope_hit:
        return {"jurisdictions": list(rule["jurisdictions"]), "scope_hit": True, "jurisdiction_via_scope_only": True}
    return None


def _share_for_jurisdiction(jurisdictions: list[dict], geography: str) -> dict | None:
    for metric in ("revenue", "assets", "operations"):
        rows = [row for row in jurisdictions if row["metric"] == metric and row["geography"] == geography and row["value_basis"] == "share"]
        if not rows:
            continue
        latest_period = max({row["reporting_period"] for row in rows}, key=_period_rank)
        latest = [row for row in rows if row["reporting_period"] == latest_period]
        return {"metric": metric, "share": round(sum(float(row["value_or_share"]) for row in latest), 6), "period": latest_period}
    return None


_RISK_MECHANISMS = {
    "tariff": ["cross-border import cost / duty channel", "market access and pricing channel"],
    "sanction": ["market access prohibition channel", "counterparty / asset restriction channel"],
    "export_control": ["licensing / shipment restriction channel", "product market-access channel"],
    "other": ["regulatory compliance cost channel", "market-access restriction channel"],
}
_RISK_VARIABLES = {
    "tariff": ["revenue", "cost_of_revenue", "operating_margin"],
    "sanction": ["revenue", "assets", "operating_margin"],
    "export_control": ["revenue", "production_capacity", "operating_margin"],
    "other": ["revenue", "operating_costs", "operating_margin"],
}
_RISK_MONITORING = {
    "tariff": ["official tariff schedule or exemption update", "issuer filing product/geography disclosure"],
    "sanction": ["official sanctions list update", "issuer filing exposure disclosure"],
    "export_control": ["export licence decisions", "issuer filing shipment/product disclosure"],
    "other": ["regulator decision or enforcement update", "issuer filing compliance disclosure"],
}


def _build_exposures(rules: list[dict], jurisdictions: list[dict], evidence: list[dict], identity: dict, classification: dict, segments, refusals: list[dict]) -> tuple[list[dict], list[dict]]:
    issuer_keys = _issuer_keys(identity)
    issuer_evidence = [record for record in evidence if _is_issuer_record(record, identity, issuer_keys)]
    exposures_by_key = {}
    monitoring = []
    for rule in rules:
        link = None
        candidates = []
        for record in issuer_evidence:
            evidence_id = str(record.get("evidence_id") or "")
            if not evidence_id or evidence_id in rule["evidence_ids"]:
                continue
            text = str(record.get("text") or "")
            operation_terms = _ISSUER_OPERATION_PATTERN.findall(text)
            if not operation_terms:
                continue
            matched = _rule_matches_text(rule, text)
            if matched is None:
                continue
            score = (2 if matched["scope_hit"] else 0) + min(2, len(operation_terms))
            priority = _ISSUER_KIND_PRIORITY.get(str(record.get("kind") or ""), 9)
            candidates.append((-score, priority, evidence_id, text, matched, str(record.get("kind") or "")))
        if candidates:
            _score, _priority, evidence_id, text, matched, kind = min(candidates, key=lambda item: (item[0], item[1], item[2]))
            link = {"evidence_id": evidence_id, "text": text, "match": matched, "kind": kind}
        if link is None:
            for risk_type in rule["risk_types"]:
                monitoring.append(
                    {
                        "issue": f"Unlinked {risk_type.replace('_', ' ')} rule affecting {', '.join(rule['jurisdictions'])}",
                        "affected_scope": rule.get("product_scope") or "company",
                        "source": rule.get("source") or "shared conditions",
                        "next_check_trigger": f"Acquire issuer product/market/operation evidence referencing the dated rule ({rule['date']}); then reassess exposure.",
                    }
                )
            continue
        product_market_operation = _operation_label(link["text"], classification, segments)
        for jurisdiction in link["match"]["jurisdictions"]:
            for risk_type in rule["risk_types"]:
                share = _share_for_jurisdiction(jurisdictions, jurisdiction)
                if share is None:
                    status = "identified_quantification_refused"
                    _add_refusal(
                        refusals,
                        "quantitative_exposure_refused_unknown_jurisdiction_share",
                        scope=f"{jurisdiction}:{risk_type}",
                        detail=f"No disclosed revenue, asset or operations share for {jurisdiction}; quantitative exposure is refused, not zero (the jurisdiction may sit in the undisclosed remainder).",
                        evidence_ids=[*rule["evidence_ids"], link["evidence_id"]],
                    )
                else:
                    status = "identified_with_disclosed_share"
                limitations = [
                    "Exposure is identified qualitatively; no loss, earnings or cash-flow impact is estimated from the rule.",
                    f"Dated external rule {rule['name']} ({rule['date']}); product scope: {rule.get('product_scope') or 'not stated'}.",
                ]
                if share is None:
                    limitations.append("Jurisdiction share is unknown; the exposure is not zero, but it cannot be weighted.")
                else:
                    limitations.append(f"Disclosed {share['metric']} share for {jurisdiction} is {share['share']:.1%} ({share['period']}); a geography weight is not a rule-impact estimate.")
                if not link["match"]["scope_hit"] and _scope_tokens(rule.get("product_scope") or ""):
                    limitations.append("Issuer link references operations in the affected jurisdiction but does not name the rule's product scope; product-level attribution is unverified.")
                if link["match"]["jurisdiction_via_scope_only"]:
                    limitations.append("Jurisdiction attribution comes from the rule; the issuer disclosure matches the product scope but does not name the jurisdiction.")
                if link.get("kind") == "news_headline":
                    limitations.append("Issuer link is a news report, not an issuer filing; verify the product/market statement against a filing or release before weighting.")
                combined_text = " ".join([str(rule.get("name") or ""), str(rule.get("product_scope") or ""), str(link.get("text") or "")])
                # Restrictive/negative rule language takes precedence over generic opportunity words
                # elsewhere in an issuer excerpt (e.g. "tariff ... benefit from exemption").
                if re.search(r"\btariffs?|sanctions?|export controls?|\bban\b|restrict\w*|fine[sd]?|penalt\w*\b", combined_text, re.IGNORECASE):
                    direction = "negative"
                elif re.search(r"\bbenefit|opportunity|positive impact|increased demand\b", combined_text, re.IGNORECASE):
                    direction = "positive"
                else:
                    direction = "unknown"
                scope_tokens = _scope_tokens(rule.get("product_scope") or "")
                risk_terms = {
                    "tariff": {"tariff", "tariffs", "duty", "duties", "customs"},
                    "sanction": {"sanction", "sanctions", "embargo"},
                    "export_control": {"export", "control", "controls", "licence", "license", "shipment"},
                    "other": {"regulation", "regulatory", "compliance"},
                }.get(risk_type, set())
                relevant_counterevidence_ids = sorted(
                    str(record.get("evidence_id"))
                    for record in issuer_evidence
                    if record.get("evidence_id")
                    and _COUNTEREVIDENCE_RE.search(str(record.get("text") or ""))
                    and (
                        jurisdiction.lower() in str(record.get("text") or "").lower()
                        or bool(scope_tokens.intersection(_tokens(str(record.get("text") or ""))))
                        or bool(risk_terms.intersection(_tokens(str(record.get("text") or ""))))
                    )
                )
                lifecycle_stage = rule.get("lifecycle_stage") or _lifecycle_stage(combined_text, str(rule.get("status") or ""))
                if lifecycle_stage == "unknown" and _OBSERVED_CONSEQUENCE_RE.search(str(link.get("text") or "")):
                    lifecycle_stage = "observed_consequence"
                elif lifecycle_stage == "unknown" and _lifecycle_stage(str(link.get("text") or "")) != "unknown":
                    lifecycle_stage = _lifecycle_stage(str(link.get("text") or ""))
                if share is None:
                    materiality = {
                        "level": "unknown",
                        "basis": "jurisdiction share unknown or in the undisclosed remainder; not zero",
                        "quantified_effect": None,
                    }
                else:
                    share_value = float(share["share"])
                    level = "high" if share_value >= 0.20 else "medium" if share_value >= 0.05 else "low"
                    materiality = {
                        "level": level,
                        "basis": f"disclosed {share['metric']} share {share_value:.1%} for {jurisdiction} ({share['period']}); geography weight only, not a rule-impact estimate",
                        "quantified_effect": None,
                    }
                status_lower = str(rule.get("status") or "").strip().lower()
                reversibility = "rule_no_longer_active" if status_lower in {"expired", "ended", "repealed"} else "time_bound_by_rule_end_date" if rule.get("end_date") else "unknown"
                limitations.append(f"Lifecycle stage is {lifecycle_stage}; announcement, proposal, legal implementation, enforcement and observed consequence are distinguished and never collapsed into a quantified effect.")
                key = (jurisdiction, risk_type, product_market_operation, link["evidence_id"])
                row = {
                    "jurisdiction": jurisdiction,
                    "product_market_operation": product_market_operation,
                    "risk_type": risk_type,
                    "issuer_link_evidence_ids": [link["evidence_id"]],
                    "external_rule_evidence_ids": sorted(rule["evidence_ids"]),
                    "status": status,
                    "limitations": limitations,
                    "rule": {
                        "jurisdiction": jurisdiction,
                        "risk_type": risk_type,
                        "effective_date": rule.get("effective_date") or rule.get("date"),
                        "publication_date": rule.get("publication_date") or rule.get("date"),
                        "date": rule.get("date"),
                        "scope": rule.get("product_scope") or None,
                        "name": rule.get("name"),
                        "event_id": rule.get("event_id") or None,
                        "source": rule.get("source"),
                        "status": rule.get("status"),
                        "lifecycle_stage": lifecycle_stage,
                    },
                    "effective_date": rule.get("effective_date") or rule.get("date"),
                    "scope": rule.get("product_scope") or None,
                    "transmission_mechanism": list(_RISK_MECHANISMS.get(risk_type, _RISK_MECHANISMS["other"])),
                    "affected_financial_variables": list(_RISK_VARIABLES.get(risk_type, _RISK_VARIABLES["other"])),
                    "direction": direction,
                    "materiality": materiality,
                    "materiality_level": materiality["level"],
                    "duration": rule.get("duration") or "unknown",
                    "expected_duration": rule.get("duration") or "unknown",
                    "end_date": rule.get("end_date"),
                    "reversibility": reversibility,
                    "counterevidence_evidence_ids": list(relevant_counterevidence_ids),
                    "counterevidence_status": "found_in_supplied_evidence" if relevant_counterevidence_ids else "none_found_in_supplied_evidence",
                    "monitoring_indicators": list(_RISK_MONITORING.get(risk_type, _RISK_MONITORING["other"])),
                    "lifecycle_stage": lifecycle_stage,
                    "valuation_effect": None,
                    "quantified_valuation_effect": None,
                }
                if key in exposures_by_key:
                    existing = exposures_by_key[key]
                    existing["external_rule_evidence_ids"] = sorted({*existing["external_rule_evidence_ids"], *row["external_rule_evidence_ids"]})
                    upgraded = "identified_with_disclosed_share" in {existing["status"], row["status"]}
                    existing["status"] = "identified_with_disclosed_share" if upgraded else existing["status"]
                    if upgraded and row["status"] == "identified_with_disclosed_share":
                        existing["materiality"] = row["materiality"]
                        existing["materiality_level"] = row["materiality_level"]
                    if existing.get("lifecycle_stage") == "unknown" and row.get("lifecycle_stage") != "unknown":
                        existing["lifecycle_stage"] = row["lifecycle_stage"]
                        existing["rule"] = row["rule"]
                    existing["counterevidence_evidence_ids"] = sorted({*existing.get("counterevidence_evidence_ids", []), *row.get("counterevidence_evidence_ids", [])})
                    existing["counterevidence_status"] = "found_in_supplied_evidence" if existing["counterevidence_evidence_ids"] else existing.get("counterevidence_status", "none_found_in_supplied_evidence")
                    existing["limitations"] = list(dict.fromkeys([*existing["limitations"], *row["limitations"]]))
                else:
                    exposures_by_key[key] = row
                monitoring.append(
                    {
                        "issue": f"{risk_type.replace('_', ' ').title()} exposure: {jurisdiction}",
                        "affected_scope": product_market_operation,
                        "source": rule.get("source") or "shared conditions",
                        "next_check_trigger": f"Official rule change or effective-date update after {rule['date']}; next issuer filing with {jurisdiction} geography or product disclosure.",
                    }
                )
    exposures = list(exposures_by_key.values())
    exposures.sort(key=lambda row: (row["jurisdiction"], row["risk_type"], row["product_market_operation"], tuple(row["issuer_link_evidence_ids"]), tuple(row["external_rule_evidence_ids"])))
    return exposures, monitoring


# ---------------------------------------------------------------------------------------------
# Narrative links, monitoring and limitations
# ---------------------------------------------------------------------------------------------


def _narrative_links(evidence: list[dict], exposures: list[dict], rules: list[dict], jurisdictions: list[dict]) -> dict:
    keyword_records = []
    for record in sorted(evidence, key=lambda item: str(item.get("evidence_id") or "")):
        evidence_id = str(record.get("evidence_id") or "")
        if not evidence_id:
            continue
        text = str(record.get("text") or "")
        matched = [term for term in _KEYWORD_TERMS if term in text.lower()]
        if not matched:
            continue
        keyword_records.append({"evidence_id": evidence_id, "locator": record.get("locator"), "text": text[:500], "risk_terms": matched})
    exposure_ids = set()
    for exposure in exposures:
        exposure_ids.update(exposure["issuer_link_evidence_ids"])
        exposure_ids.update(exposure["external_rule_evidence_ids"])
    structured_ids = {evidence_id for row in jurisdictions for evidence_id in row.get("evidence_ids") or []}
    rule_ids = {evidence_id for rule in rules for evidence_id in rule["evidence_ids"]}
    leads = []
    for record in keyword_records:
        if record["evidence_id"] in exposure_ids or record["evidence_id"] in structured_ids:
            continue
        reason = "external_rule_without_issuer_product_market_link" if record["evidence_id"] in rule_ids else "keyword_mention_not_converted_to_sourced_exposure"
        leads.append({"evidence_id": record["evidence_id"], "risk_terms": record["risk_terms"], "reason": reason})
    return {
        "existing_block": "geopolitical_and_regulatory_exposure.risk_evidence",
        "keyword_terms": list(_KEYWORD_TERMS),
        "risk_evidence": keyword_records[:_MAX_KEYWORD_RECORDS],
        "keyword_evidence_ids": [record["evidence_id"] for record in keyword_records[:_MAX_KEYWORD_IDS]],
        "leads": leads[:_MAX_LEADS],
        "exposure_evidence_ids": sorted(exposure_ids),
        "conversion_rule": "Keyword evidence is a lead. An exposure requires both issuer_link_evidence_ids (sourced issuer product/market/operation) and external_rule_evidence_ids (dated rule/official source).",
    }


def _monitoring_list(monitoring: list[dict], coverage: dict, jurisdictions: list[dict]) -> list[dict]:
    items = list(monitoring)
    if not coverage["revenue_geography_known"]:
        items.append(
            {
                "issue": "Revenue geography not disclosed",
                "affected_scope": "company revenue",
                "source": "issuer filings and evidence corpus",
                "next_check_trigger": "Next annual/interim filing geographic revenue note or official company disclosure.",
            }
        )
    if not coverage["assets_geography_known"]:
        items.append(
            {
                "issue": "Asset geography not disclosed",
                "affected_scope": "company assets",
                "source": "issuer filings and evidence corpus",
                "next_check_trigger": "Next annual/interim filing geographic asset note or official company disclosure.",
            }
        )
    revenue_rows = [row for row in jurisdictions if row["metric"] == "revenue"]
    _covered, remainder, latest_period = _latest_share_coverage(revenue_rows)
    if remainder:
        items.append(
            {
                "issue": "Undisclosed revenue geography remainder",
                "affected_scope": f"{remainder:.1%} of revenue ({latest_period})",
                "source": "issuer geographic revenue disclosure",
                "next_check_trigger": "Next filing with a complete geography table; reconcile the remainder before using jurisdiction weights.",
            }
        )
    unique = {}
    for item in items:
        key = (item["issue"], item["affected_scope"], item["source"], item["next_check_trigger"])
        unique[key] = item
    return [unique[key] for key in sorted(unique)]


def _limitations(jurisdictions: list[dict], coverage: dict, exposures: list[dict], rules: list[dict]) -> list[str]:
    limitations = [
        "Headquarters or domicile is not treated as a revenue, asset or operations geography split; only explicit geographic disclosures populate values.",
        "Country risk premium is not computed here. Cost-of-capital country risk remains in valuation/inputs.py, whose assert_no_country_double_count guard refuses charging it in both cash flows and the discount rate.",
        "Percentage splits are accepted only with a stated denominator (revenue/net sales/assets/operations). Disclosed shares below 100% leave an undisclosed remainder that is not allocated; shares above 100% are rejected.",
        "A keyword mention is a lead, not an exposure. An exposure requires a sourced issuer product/market/operation link and a dated external rule/official source; AI or narrative leads cannot set jurisdiction values.",
        "Quantitative exposure is refused, never set to zero, when the affected jurisdiction share is unknown or sits in the undisclosed remainder.",
        "External rules are limited to dates available at as_of; the supplied evidence corpus is assumed already point-in-time filtered. No live network, sanctions-list or AI screening is performed.",
        "External rule matching relies on the supplied conditions/evidence; a missing rule remains unknown, not absent.",
    ]
    if any(row["value_basis"] == "amount" for row in jurisdictions):
        limitations.append("Absolute-amount geography disclosures are retained without a computed share when the consolidated denominator is not supplied.")
    if any(not row.get("evidence_ids") for row in jurisdictions):
        limitations.append("Some segment-derived geography rows have no evidence ids in the supplied segment payload; they are retained as segment data but not cross-cited.")
    if coverage["undisclosed_remainder"]:
        limitations.append(
            f"The latest revenue geography split covers {coverage['disclosed_share_covered']:.1%}; the remaining {coverage['undisclosed_remainder']:.1%} is undisclosed and is not assigned to any jurisdiction."
        )
    if coverage["revenue_geography_known"] and coverage["disclosed_share_covered"] is None:
        limitations.append("Revenue geography is disclosed as absolute amounts only; no revenue share is available for weighting exposure.")
    if not coverage["revenue_geography_known"]:
        limitations.append("Revenue geography is unknown; no quantitative revenue-weighted geopolitical exposure is asserted.")
    if not coverage["assets_geography_known"]:
        limitations.append("Asset geography is unknown; no quantitative asset-weighted geopolitical exposure is asserted.")
    if exposures:
        limitations.append("Identified exposures are qualitative; rule rates, thresholds, exemptions and pass-through are not quantified.")
        limitations.append("No numeric valuation effect is forced from a rule or a geography share; direction/materiality/duration stay unknown unless the supplied evidence states them.")
        limitations.append("Lifecycle stages distinguish announcement, proposal, legal implementation, enforcement and observed consequence; an announcement alone is not an implemented burden.")
    if any(rule.get("synthetic_evidence") for rule in rules):
        limitations.append(
            "Some external rule evidence ids are condition references because no matching evidence record id was supplied; they remain dated official-condition references, not issuer evidence."
        )
    if not rules:
        limitations.append("No dated external rule was supplied; keyword evidence remains a lead and cannot create an exposure.")
    return list(dict.fromkeys(limitations))


# ---------------------------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------------------------


def investigate_geopolitical_exposure(
    *,
    identity: dict,
    classification: dict,
    segments: dict,
    evidence: list[dict],
    conditions: dict,
    as_of,
) -> dict:
    """Return a deterministic, company-specific geopolitical exposure assessment.

    The function is pure and offline: it never calls a network, AI client or provider. It reads
    explicit geography disclosures and dated external rules from the supplied evidence and
    conditions, validates them, and refuses quantification when the jurisdiction share is unknown.
    """
    evidence = [record for record in (evidence or []) if isinstance(record, dict)]
    identity = identity if isinstance(identity, dict) else {}
    classification = classification if isinstance(classification, dict) else {}
    as_of_date = _as_date(as_of)
    refusals: list[dict] = []
    candidates = [*_splits_from_evidence(evidence, refusals), *_splits_from_segments(segments, refusals)]
    jurisdictions = _validate_splits(candidates, refusals)
    coverage = _coverage(jurisdictions, refusals)
    rules = _external_rules(conditions, evidence, as_of_date, refusals)
    exposures, monitoring = _build_exposures(rules, jurisdictions, evidence, identity, classification, segments, refusals)
    return {
        "available": bool(jurisdictions or exposures),
        "jurisdictions": jurisdictions,
        "exposures": exposures,
        "monitoring_list": _monitoring_list(monitoring, coverage, jurisdictions),
        "coverage": coverage,
        "refusals": _sorted_refusals(refusals),
        "limitations": _limitations(jurisdictions, coverage, exposures, rules),
        "narrative_links": _narrative_links(evidence, exposures, rules, jurisdictions),
    }


__all__ = ["investigate_geopolitical_exposure"]
