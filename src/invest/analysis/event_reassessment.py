"""Deterministically verified reassessment of the selected deep-research event (AI optimisation §3.4).

The deep event flow's scout may discover new primary evidence through validated queries. That
evidence currently changes nothing: deterministic stages stay authoritative and the finds are kept
for audit only. This module is the narrow gate that lets *verified* new evidence change the
assessment of the single selected event, exactly once:

* a new operative official rule (official-government source, final/enacted, not a proposal,
  effective on or before ``as_of``), and
* a new issuer primary disclosure (official-corporate source naming the issuer), substantive,
  matched to the rule and to the selected event on product, destination, effective date and
  exception treatment — or a verified exemption where both sides state the same exclusion.

Regional revenue and mere topical overlap never satisfy the gate, and no quantitative magnitude,
dependency activation or valuation effect is created here. A quantitative path requires an
independently supported product/destination exposure *and* a magnitude backed by a disclosed
sensitivity or existing dependency; otherwise the reassessment stays qualitative. On duplicate,
conflicting, future or insufficient evidence the previous assessment is preserved unchanged and
the record states why.
"""

# pylint: disable=too-many-lines,line-too-long,too-many-return-statements,too-many-statements,too-many-branches,too-many-locals,duplicate-code

from __future__ import annotations

import copy
import re
from datetime import date, datetime

from .event_registry import normalise_claim
from .event_sources import get_source
from .event_understanding import assess_substantive_evidence, classify_event_kind, company_name_matches_text

SCHEMA = "verified_event_reassessment_v1"

_OFFICIAL_GOVERNMENT_FAMILY = "official_government"
_OFFICIAL_CORPORATE_FAMILY = "official_corporate"
_ALLOWED_RULE_KINDS = {"enacted_regulation", "effective_restriction", "material_economic_development"}
_GENERIC_PRODUCT_PHRASES = {
    "product",
    "products",
    "service",
    "services",
    "equipment",
    "technology",
    "technologies",
    "system",
    "systems",
    "goods",
    "items",
    "solutions",
    "solution",
}
_STOP_TOKENS = {
    "about",
    "above",
    "after",
    "against",
    "before",
    "between",
    "company",
    "effective",
    "exports",
    "final",
    "from",
    "into",
    "licensing",
    "requirements",
    "requirements.",
    "rule",
    "subject",
    "that",
    "their",
    "these",
    "they",
    "this",
    "under",
    "with",
}
_DESTINATION_CODES = {
    "united states": "US",
    "usa": "US",
    "u.s.a": "US",
    "u.s.": "US",
    "us": "US",
    "china": "CN",
    "cn": "CN",
    "prc": "CN",
    "taiwan": "TW",
    "tw": "TW",
    "south korea": "KR",
    "korea": "KR",
    "kr": "KR",
    "north korea": "KP",
    "kp": "KP",
    "netherlands": "NL",
    "nl": "NL",
    "germany": "DE",
    "de": "DE",
    "japan": "JP",
    "jp": "JP",
    "india": "IN",
    "in": "IN",
    "united kingdom": "GB",
    "uk": "GB",
    "great britain": "GB",
    "gb": "GB",
    "european union": "EU",
    "eu": "EU",
    "russia": "RU",
    "ru": "RU",
    "iran": "IR",
    "ir": "IR",
    "syria": "SY",
    "sy": "SY",
    "hong kong": "HK",
    "hk": "HK",
    "israel": "IL",
    "il": "IL",
    "uae": "AE",
    "united arab emirates": "AE",
    "ae": "AE",
    "saudi arabia": "SA",
    "sa": "SA",
}
_DESTINATION_NAMES = {}
for _name, _code in _DESTINATION_CODES.items():
    _DESTINATION_NAMES.setdefault(_code, _name.title() if len(_name) > 2 else _code)

_EFFECTIVE_RE = re.compile(
    r"(?:takes?\s+effect|effective|in\s+force)(?:\s+on|\s+as\s+of)?\s*"
    r"(\d{4}-\d{2}-\d{2}|(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{1,2},\s+\d{4})",
    re.IGNORECASE,
)
_FINAL_RULE_RE = re.compile(r"\b(?:final rule|interim final rule|issued (?:a )?final rule|adopts? (?:a )?final rule|enacted|promulgated)\b", re.IGNORECASE)
_PROPOSAL_RE = re.compile(r"\b(?:proposed rule|notice of proposed rulemaking|request for comments?|draft rule|proposes to|public comment period)\b", re.IGNORECASE)
_LICENSE_REQUIRED_RE = re.compile(
    r"\b(?:licensing requirements? (?:apply|are imposed|for)|requires? (?:a |an )?licen[cs]e|must obtain (?:a |an )?(?:licen[cs]e|authorization)|"
    r"subject to (?:these )?licensing|prohibited[^.;]{0,80}without (?:a )?licen[cs]e|authorization is required)\b",
    re.IGNORECASE,
)
_EXEMPT_RE = re.compile(
    r"\b(?:exempt(?:ed|s)?|excluded|carve[- ]?out|no licen[cs]e is required|licen[cs]e not required|"
    r"licensing requirements? do not apply|not subject to (?:these )?licensing|authorization not required|no authorization (?:is )?required)\b",
    re.IGNORECASE,
)
_NO_EXCEPTION_RE = re.compile(
    r"\b(?:no licen[cs]e exception|no exception (?:applies|is available)|exceptions? do not apply|"
    r"licen[cs]e exception[^.;]{0,40}\bnot available|no exemption (?:applies|is available))\b",
    re.IGNORECASE,
)
_EXCEPTION_ID_RE = re.compile(r"\blicen[cs]e exception\s+([A-Za-z]{2,5})\b", re.IGNORECASE)
_MONTH_FORMATS = ("%B %d, %Y", "%b %d, %Y", "%b. %d, %Y")
_FLOW_VERB_RE = re.compile(
    r"\b(?:export\w*|ship\w*|sell|sells|sold|selling|sales?|deliver\w*|supply|supplies|supplied|transfer\w*|provide\w*|import\w*)\b",
    re.IGNORECASE,
)
_PRIOR_INSTRUMENT_RE = re.compile(r"\b(?:prior|previous|earlier|former|superseded|pre-existing|preexisting)\b", re.IGNORECASE)
_OWN_DATE_SIGNAL_RE = re.compile(
    r"\b(?:final rule|this rule|this regulation|this final rule|takes effect|take effect|is effective|becomes effective|effective upon)\b",
    re.IGNORECASE,
)
_DESTINATION_CODES_KNOWN = sorted(set(_DESTINATION_CODES.values()))


def _parse_day(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    if not text:
        return None
    match = re.match(r"(\d{4})-(\d{2})-(\d{2})", text)
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            return None
    match = re.search(r"\d{4}-\d{2}-\d{2}", text)
    if match:
        return _parse_day(match.group(0))
    for fmt in _MONTH_FORMATS:
        try:
            return datetime.strptime(text[:26].strip(), fmt).date()
        except ValueError:
            continue
    return None


def _norm(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()


def _norm_phrase(value: object) -> str:
    return _norm(value)


_DESTINATION_ALIASES_NORMALIZED = sorted({(_norm(name), code) for name, code in _DESTINATION_CODES.items() if len(name) > 2})


def _evidence_id(item: dict) -> str:
    return str(item.get("evidence_id") or item.get("item_id") or item.get("document_id") or item.get("url") or "")


def _evidence_text(item: dict) -> str:
    parts = [item.get("title"), item.get("summary"), item.get("excerpt"), item.get("text"), item.get("text_excerpt")]
    return " ".join(str(part) for part in parts if part)


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple)):
        out: list[str] = []
        for entry in value:
            if isinstance(entry, dict):
                for key in ("name", "label", "country", "product", "jurisdiction", "code"):
                    if isinstance(entry.get(key), str) and entry[key].strip():
                        out.append(entry[key].strip())
                        break
            elif entry is not None and str(entry).strip():
                out.append(str(entry).strip())
        return out
    if isinstance(value, dict):
        return [str(key) for key in value if str(key).strip()]
    return []


def _metadata(item: dict) -> dict:
    return item.get("metadata") if isinstance(item.get("metadata"), dict) else {}


def _source_family(item: dict) -> str:
    source_id = str(item.get("source_id") or "")
    stored = str(item.get("source_family") or "")
    if stored:
        return stored
    try:
        return str(get_source(source_id)["family"])
    except (KeyError, TypeError, ValueError):
        return {
            "sec_edgar": _OFFICIAL_CORPORATE_FAMILY,
            "issuer_ir": _OFFICIAL_CORPORATE_FAMILY,
            "issuer_press_release": _OFFICIAL_CORPORATE_FAMILY,
            "edinet": _OFFICIAL_CORPORATE_FAMILY,
            "opendart": _OFFICIAL_CORPORATE_FAMILY,
            "federal_register": _OFFICIAL_GOVERNMENT_FAMILY,
            "govinfo": _OFFICIAL_GOVERNMENT_FAMILY,
            "bis": _OFFICIAL_GOVERNMENT_FAMILY,
            "ofac": _OFFICIAL_GOVERNMENT_FAMILY,
            "eurlex": _OFFICIAL_GOVERNMENT_FAMILY,
            "uk_gov": _OFFICIAL_GOVERNMENT_FAMILY,
            "mofcom": _OFFICIAL_GOVERNMENT_FAMILY,
            "meti": _OFFICIAL_GOVERNMENT_FAMILY,
        }.get(source_id, "")


def _is_substantive(item: dict) -> bool:
    if item.get("discovery_only"):
        return False
    if item.get("accessible") is False:
        return False
    if "substantive" in item and item.get("substantive") is not None:
        return bool(item.get("substantive"))
    claim = {
        "title": item.get("title") or "",
        "summary": item.get("summary") or "",
        "text": item.get("text") or item.get("excerpt") or item.get("text_excerpt") or "",
        "source_id": item.get("source_id") or "",
        "source_family": _source_family(item),
        "accessible": bool(item.get("accessible", True)),
        "discovery_only": bool(item.get("discovery_only")),
        "metadata": _metadata(item),
        "published_at": item.get("published_at"),
    }
    substance = assess_substantive_evidence(claim)
    return bool(substance.get("substantive") and substance.get("supports_event_claim"))


def _derived_kind(item: dict, *, as_of_day: date | None) -> str:
    explicit = str(item.get("event_kind") or "").strip()
    if explicit:
        return explicit
    claim = {
        "title": item.get("title") or "",
        "summary": item.get("summary") or "",
        "text": item.get("text") or item.get("excerpt") or item.get("text_excerpt") or "",
        "source_id": item.get("source_id") or "",
        "source_family": _source_family(item),
        "accessible": bool(item.get("accessible", True)),
        "discovery_only": bool(item.get("discovery_only")),
        "metadata": _metadata(item),
        "published_at": item.get("published_at"),
        "claim_type": item.get("claim_type") or "",
    }
    try:
        return str(classify_event_kind(claim, as_of=as_of_day.isoformat() if as_of_day else None))
    except Exception:  # pylint: disable=broad-except
        return ""


def _exception_status(text: str) -> str:
    lowered = text.lower()
    if _NO_EXCEPTION_RE.search(lowered):
        return "no_exception"
    if _EXEMPT_RE.search(lowered):
        return "exempt"
    if re.search(r"\blicen[cs]e exception\b", lowered):
        return "exception_mentioned"
    return "none"


def _tokens(text: str) -> set[str]:
    return {token for token in re.findall(r"[a-z][a-z0-9-]{2,}", text.lower()) if token not in _STOP_TOKENS and len(token) >= 4}


def _destination_code(value: object) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    key = re.sub(r"\s+", " ", raw.lower()).strip(" .")
    if key in _DESTINATION_CODES:
        return _DESTINATION_CODES[key]
    if re.fullmatch(r"[A-Z]{2}", raw):
        return raw.upper()
    return _norm(raw).upper()


def _destination_present(code: str, *, text: str, structured: set[str]) -> bool:
    if code in structured:
        return True
    names = {name for name, mapped in _DESTINATION_CODES.items() if mapped == code}
    normalized_text = f" {_norm(text)} "
    if any(f" {name} " in normalized_text for name in names):
        return True
    return bool(re.search(rf"\b{re.escape(code)}\b", text.upper())) if len(code) == 2 else False


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.;])\s+|\n+", str(text or ""))
    return [part.strip() for part in parts if part and part.strip()]


def _flow_destinations_in_sentence(sentence: str) -> set[str]:
    """Destinations bound by flow language in one sentence (exports/shipments/sales *to/for* X).

    A mere location mention ("headquartered in China") or a structured issuing jurisdiction
    never counts: the alias must follow a flow preposition in a sentence carrying a flow verb,
    or follow a flow noun ("sales in China"), or be named as an included destination.
    """
    if not _FLOW_VERB_RE.search(sentence):
        return set()
    normalized = _norm(sentence)
    codes: set[str] = set()
    for alias, code in _DESTINATION_ALIASES_NORMALIZED:
        escaped = re.escape(alias)
        if (
            re.search(rf"\b(?:to|for|into)\s+{escaped}\b", normalized)
            or re.search(rf"\b(?:sales?|shipments?|exports?|deliveries)\s+in\s+{escaped}\b", normalized)
            or re.search(rf"\b(?:destinations?|countries)\s+(?:including|such as)\s+{escaped}\b", normalized)
        ):
            codes.add(code)
    for code in _DESTINATION_CODES_KNOWN:
        if len(code) == 2 and re.search(rf"\b(?:to|for|into)\s+{re.escape(code)}\b", sentence):
            codes.add(code)
    return codes


def _field_sentences(item: dict) -> list[str]:
    """Sentences per evidence field; flow/date binding never spans two different fields."""
    sentences: list[str] = []
    for key in ("title", "summary", "excerpt", "text", "text_excerpt"):
        value = item.get(key)
        if value:
            sentences.extend(_sentences(str(value)))
    return sentences


def _own_effective_dates(item: dict, *, sentences: list[str], family: str) -> set[str]:
    """The item's own operative effective date(s), bound to this instrument/rule.

    Official-rule production metadata carries the singular ``effective_on`` for the document
    itself; that wins. Otherwise only effective-date mentions in sentences that own the date
    (final-rule / this-rule / takes-effect language, excluding prior-instrument and guidance
    sentences) count. Unbound date lists (e.g. an SEC filing's extracted ``effective_dates``)
    and earlier unrelated effective dates never qualify.
    """
    metadata = _metadata(item)
    if family == _OFFICIAL_GOVERNMENT_FAMILY:
        parsed = _parse_day(metadata.get("effective_on") or metadata.get("effective_date"))
        if parsed:
            return {parsed.isoformat()}
    dates: set[str] = set()
    for sentence in sentences:
        mentions = [parsed for match in _EFFECTIVE_RE.finditer(sentence) if (parsed := _parse_day(match.group(1)))]
        if not mentions:
            continue
        lowered = sentence.lower()
        if _PRIOR_INSTRUMENT_RE.search(lowered):
            continue
        if "guidance" in lowered and "final rule" not in lowered:
            continue
        if not _OWN_DATE_SIGNAL_RE.search(lowered):
            continue
        dates.update(day.isoformat() for day in mentions)
    return dates


def _profile(item: dict, *, context: dict, event: dict, as_of_day: date | None) -> dict:
    text = _evidence_text(item)
    normalized = _norm(text)
    metadata = _metadata(item)
    family = _source_family(item)
    sentences = _field_sentences(item)
    # Own operative date only (see _own_effective_dates); never an unbound date list.
    own_dates = _own_effective_dates(item, sentences=sentences, family=family)
    # Products: structured phrases when the source actually provides them, plus company/event
    # product phrases actually present in prose. Production Federal Register/SEC raw items
    # carry no products field; absent fields are never inferred, prose presence is the evidence.
    structured_products = {_norm_phrase(p) for p in _strings(item.get("products")) if _norm_phrase(p)}
    product_universe: dict[str, str] = {}
    for phrase in [
        *_strings(item.get("products")),
        *_strings(event.get("products")),
        *_strings(context.get("products")),
        *_strings(metadata.get("products")),
    ]:
        key = _norm_phrase(phrase)
        if key and key not in _GENERIC_PRODUCT_PHRASES:
            product_universe[key] = str(phrase).strip()
    products = {key: product_universe[key] for key in product_universe if key in structured_products or f" {key} " in f" {normalized} " or normalized.startswith(f"{key} ")}
    # Destinations and flow pairs come only from prose flow binding in single sentences.
    # Jurisdiction metadata (issuing jurisdiction on production items) is never a destination,
    # and a destination/product pair must co-occur in one flow sentence.
    destinations: set[str] = set()
    flow_pairs: set[tuple[str, str]] = set()
    for sentence in sentences:
        sentence_destinations = _flow_destinations_in_sentence(sentence)
        if not sentence_destinations:
            continue
        destinations.update(sentence_destinations)
        sentence_normalized = f" {_norm(sentence)} "
        for key in products:
            if f" {key} " in sentence_normalized or sentence_normalized.startswith(f" {key}"):
                flow_pairs.update((key, code) for code in sentence_destinations)
    published_day = _parse_day(item.get("published_at") or item.get("available_at"))
    lowered = text.lower()
    final_signal = bool(_FINAL_RULE_RE.search(lowered)) or str(metadata.get("type") or "").lower() in {"rule", "final rule"} or str(metadata.get("lifecycle_stage") or "").lower() == "enacted"
    proposal_signal = bool(_PROPOSAL_RE.search(lowered)) or str(metadata.get("type") or "").lower() == "proposed rule" or str(metadata.get("lifecycle_stage") or "").lower() == "proposed"
    exception_ids = {match.upper() for match in _EXCEPTION_ID_RE.findall(text)}
    return {
        "item": item,
        "evidence_id": _evidence_id(item),
        "text": text,
        "normalized": normalized,
        "own_dates": own_dates,
        "products": products,
        "destinations": destinations,
        "flow_pairs": flow_pairs,
        "exception_status": _exception_status(text),
        "exception_ids": exception_ids,
        "license_required": bool(_LICENSE_REQUIRED_RE.search(lowered)),
        "final_signal": final_signal,
        "proposal_signal": proposal_signal,
        "kind": _derived_kind(item, as_of_day=as_of_day),
        "substantive": _is_substantive(item),
        "published_future": bool(published_day and as_of_day and published_day > as_of_day),
        "tokens": _tokens(text),
    }


def _mentions_issuer(item: dict, profile: dict, context: dict) -> bool:
    text = profile["text"]
    entities = {str(entity).strip().lower() for entity in _strings(item.get("entities"))}
    tickers = {str(value).strip().lower() for value in [context.get("company_id"), *(context.get("tickers") or [])] if value}
    if entities & tickers:
        return True
    if company_name_matches_text(context, text):
        return True
    return any(re.search(rf"\b{re.escape(str(ticker))}\b", text.upper()) for ticker in tickers if len(str(ticker)) >= 2)


def _event_text(event: dict) -> str:
    claims = event.get("claims") if isinstance(event.get("claims"), list) else []
    parts = [event.get("title"), event.get("summary"), event.get("raw_text"), event.get("text")]
    for claim in claims:
        if isinstance(claim, dict):
            parts.extend([claim.get("title"), claim.get("summary"), claim.get("text_excerpt"), claim.get("text")])
    return " ".join(str(part) for part in parts if part)


def _exceptions_matched(rule: dict, issuer: dict) -> tuple[bool, dict]:
    rule_ids = set(rule["exception_ids"])
    issuer_ids = set(issuer["exception_ids"])
    shared_ids = sorted(rule_ids & issuer_ids)
    detail = {
        "rule_status": rule["exception_status"],
        "issuer_status": issuer["exception_status"],
        "rule_exception_ids": sorted(rule_ids),
        "issuer_exception_ids": sorted(issuer_ids),
        "shared_exception_ids": shared_ids,
    }
    # When either side names an actual license exception, only the same named ID set matches;
    # merely sharing an exception status (e.g. ENC on one side, STA on the other) does not.
    if rule_ids or issuer_ids:
        return rule_ids == issuer_ids and bool(rule_ids), detail
    if rule["exception_status"] != "none" and rule["exception_status"] == issuer["exception_status"]:
        return True, detail
    return False, detail


def _pair_evaluation(rule: dict, issuer: dict, *, event: dict, context: dict) -> dict:
    # Product+destination must be bound in one prose flow sentence on each side; independent
    # topical mentions of a product here and a destination there never combine into a pair.
    shared_flow_pairs = sorted(set(rule["flow_pairs"]) & set(issuer["flow_pairs"]))
    shared_products = sorted({product for product, _code in shared_flow_pairs})
    shared_destinations = sorted({code for _product, code in shared_flow_pairs})
    shared_dates = sorted(set(rule["own_dates"]) & set(issuer["own_dates"]))
    event_text = _event_text(event)
    event_tokens = _tokens(event_text)
    event_product_phrases = {_norm_phrase(p) for p in _strings(event.get("products"))}
    event_destination_codes = {_destination_code(value) for value in [*_strings(event.get("jurisdictions")), *_strings(event.get("jurisdiction"))] if _destination_code(value)}
    event_product = any(phrase in event_product_phrases or f" {phrase} " in f" {_norm(event_text)} " for phrase in shared_products)
    event_destination = any(code in event_destination_codes or _destination_present(code, text=event_text, structured=set()) for code in shared_destinations)
    event_metadata = event.get("metadata") if isinstance(event.get("metadata"), dict) else {}
    event_effective_day = _parse_day(event_metadata.get("effective_on"))
    event_date = any(day in event_text or (event_effective_day is not None and event_effective_day.isoformat() == day) for day in shared_dates)
    shared_event_tokens = sorted(rule["tokens"] & issuer["tokens"] & event_tokens)
    event_signals = {
        "product": bool(event_product),
        "destination": bool(event_destination),
        "effective_date": bool(event_date),
        "shared_tokens": len(shared_event_tokens) >= 2,
    }
    event_matched = sum(1 for value in event_signals.values() if value) >= 2
    exceptions_matched, exception_detail = _exceptions_matched(rule, issuer)
    product_display = [rule["products"].get(key, key) for key in shared_products]
    destination_display = [_DESTINATION_NAMES.get(code, code) for code in shared_destinations]
    dimensions = {
        "event": event_matched,
        "event_signals": event_signals,
        "shared_event_tokens": shared_event_tokens[:8],
        "product": product_display,
        "destination": destination_display,
        "destination_codes": shared_destinations,
        "effective_date": shared_dates[0] if len(shared_dates) == 1 else None,
        "effective_dates": shared_dates,
        "exceptions": exception_detail,
        "exceptions_matched": exceptions_matched,
    }
    rule_exempt = rule["exception_status"] == "exempt"
    issuer_exempt = issuer["exception_status"] == "exempt"
    rule_license = bool(rule["license_required"] and not rule_exempt)
    issuer_license = bool(issuer["license_required"] and not issuer_exempt)
    outcome = None
    conflict = False
    if rule_exempt and issuer_exempt and exceptions_matched:
        outcome = "exempt"
    elif rule_license and issuer_license and exceptions_matched:
        outcome = "applicable"
    elif (rule_exempt != issuer_exempt) and (rule_license or issuer_license or rule_exempt or issuer_exempt):
        # Polarity conflict only counts as a conflict when the pair is otherwise about the
        # same product/destination flow; otherwise it is simply an unmatched pair.
        conflict = bool(shared_products and shared_destinations and (shared_dates or rule["own_dates"] == issuer["own_dates"]))
    missing: list[str] = []
    if not shared_products:
        missing.append("product")
    if not shared_destinations:
        missing.append("destination")
    if not shared_dates:
        # Present-but-different dates on an otherwise matched flow are a conflict, not a gap.
        if rule["own_dates"] and issuer["own_dates"] and shared_products and shared_destinations:
            conflict = True
        missing.append("effective_date")
    if not exceptions_matched:
        missing.append("exceptions")
    if not event_matched:
        missing.append("event")
    if outcome is None and not conflict and (rule_exempt != issuer_exempt or (not (rule_license and issuer_license) and not (rule_exempt and issuer_exempt))):
        missing.append("applicability_language")
    return {
        "rule": rule,
        "issuer": issuer,
        "outcome": outcome,
        "conflict": conflict,
        "matched": outcome is not None and not missing,
        "dimensions": dimensions,
        "missing": missing,
    }


def _quantitative_assessment(
    *,
    pair: dict | None,
    analyst_mechanisms: list[dict] | None,
    context: dict,
) -> dict:
    """Quantitative use requires supported exposure *and* magnitude; regional revenue never qualifies."""
    cited_ids = set()
    if pair is not None:
        cited_ids = {pair["rule"]["evidence_id"], pair["issuer"]["evidence_id"]}
    supported_mechanisms = []
    exposure_supported = False
    for mechanism in analyst_mechanisms or []:
        if not isinstance(mechanism, dict):
            continue
        ids = {str(value) for value in (mechanism.get("evidence_ids") or [])}
        if cited_ids and not (ids & cited_ids):
            continue
        magnitude = mechanism.get("magnitude")
        basis = str(mechanism.get("exposure_basis") or mechanism.get("quantification_basis") or "").lower()
        share = mechanism.get("affected_share", mechanism.get("exposure_share"))
        if isinstance(share, (int, float)) and basis not in {"regional_revenue", "geography_revenue", "geographic_revenue"} and ("product" in basis or "destination" in basis):
            exposure_supported = True
        if isinstance(magnitude, (int, float)) and str(mechanism.get("quantification_status") or "") in {"disclosed_sensitivity", "existing_dependency"}:
            supported_mechanisms.append(
                {
                    "channel": mechanism.get("channel"),
                    "financial_line": mechanism.get("financial_line"),
                    "magnitude": magnitude,
                    "evidence_ids": sorted(ids & cited_ids) if cited_ids else sorted(ids),
                }
            )
    # Structured context keeps product revenue and geography revenue on separate axes; their
    # intersection (the matched product sold to the matched destination) is not independently
    # supported by either axis alone, so regional/product revenue cannot set exposure.
    _ = (context.get("segment_revenue_lines"), context.get("geography_revenue_detail"))
    magnitude_supported = bool(supported_mechanisms)
    allowed = bool(magnitude_supported and exposure_supported)
    return {
        "allowed": allowed,
        "exposure_supported": bool(exposure_supported),
        "magnitude_supported": magnitude_supported,
        "supported_mechanisms": supported_mechanisms,
        "regional_revenue_used": False,
        "activation_created": False,
        "valuation_magnitude": None,
        "reason": (
            "quantitative magnitude and product/destination exposure are independently supported"
            if allowed
            else "quantitative magnitude requires independently supported product/destination exposure and a disclosed-sensitivity magnitude; qualitative path retained"
        ),
    }


def evaluate_verified_event_reassessment(
    *,
    selected_event: dict,
    company_context: dict,
    initial_evidence: list[dict],
    combined_evidence: list[dict],
    as_of: str | None,
    previous_assessment: dict | None = None,
    analyst_mechanisms: list[dict] | None = None,
) -> dict:
    """Evaluate the deterministic gate for reassessing only ``selected_event`` once.

    Returns a reassessment record (see module docstring). ``decision`` is
    ``reassessed_applicable``, ``reassessed_exempt`` or ``unchanged``; unchanged records keep
    ``previous_assessment`` as ``new_assessment`` with a stable machine-readable ``reason``.
    """
    event = selected_event if isinstance(selected_event, dict) else {}
    context = company_context if isinstance(company_context, dict) else {}
    as_of_day = _parse_day(as_of)
    previous = copy.deepcopy(previous_assessment) if isinstance(previous_assessment, dict) else None

    def _unchanged(reason: str, reasons: list[str], matched_pair: dict | None = None, *, dimensions: dict | None = None) -> dict:
        return {
            "schema": SCHEMA,
            "event_id": event.get("canonical_event_id") or event.get("event_id"),
            "decision": "unchanged",
            "outcome": None,
            "applied": False,
            "reason": reason,
            "reasons": reasons,
            "previous_assessment": copy.deepcopy(previous),
            "new_assessment": copy.deepcopy(previous),
            "evidence_ids": [matched_pair["rule"]["evidence_id"], matched_pair["issuer"]["evidence_id"]] if matched_pair else [],
            "rule_evidence_id": matched_pair["rule"]["evidence_id"] if matched_pair else None,
            "issuer_evidence_id": matched_pair["issuer"]["evidence_id"] if matched_pair else None,
            "matched_dimensions": dimensions or (matched_pair["dimensions"] if matched_pair else {}),
            "candidate_evidence_ids": [],
            "quantitative": _quantitative_assessment(pair=matched_pair, analyst_mechanisms=analyst_mechanisms, context=context),
            "regional_revenue_used": False,
            "activation_created": False,
            "valuation_magnitude": None,
            "ai_calls": 0,
            "reassessments_applied": 0,
            "limitations": ["assessment unchanged; verified new evidence did not meet the reassessment gate"],
        }

    initial = [item for item in (initial_evidence or []) if isinstance(item, dict)]
    combined = [item for item in (combined_evidence or []) if isinstance(item, dict)]
    initial_ids = {_evidence_id(item) for item in initial if _evidence_id(item)}
    initial_urls = {str(item.get("url") or "") for item in initial if item.get("url")}
    initial_docs = {str(item.get("document_id") or "") for item in initial if item.get("document_id")}
    new_items: list[dict] = []
    seen_new_keys: set[str] = set()
    for item in combined:
        eid = _evidence_id(item)
        url = str(item.get("url") or "")
        document_id = str(item.get("document_id") or "")
        # Duplicate of evidence already consumed by the deterministic stages: same id, URL or
        # document locator as an initial item. AI-discovered items carry fresh ids from the
        # discovery callback, so they are not swallowed by this check.
        if (eid and eid in initial_ids) or (url and url in initial_urls) or (document_id and document_id in initial_docs):
            continue
        key = url or document_id or eid
        if key and key in seen_new_keys:
            continue
        if key:
            seen_new_keys.add(key)
        new_items.append(item)

    if combined and not new_items:
        record = _unchanged("duplicate_evidence", ["no new evidence beyond the evidence already consumed by the deterministic assessment"])
        record["candidate_evidence_ids"] = []
        return record
    if not new_items:
        return _unchanged("insufficient_evidence", ["no new evidence was discovered by the deep investigation"])

    rules: list[dict] = []
    future_rules: list[dict] = []
    ineligible_official: list[dict] = []
    issuers: list[dict] = []
    for item in new_items:
        profile = _profile(item, context=context, event=event, as_of_day=as_of_day)
        family = _source_family(item)
        if family == _OFFICIAL_GOVERNMENT_FAMILY:
            # Exactly one own operative date, bounded to as-of: multiple tied dates are
            # ambiguous (not operative), and an earlier unrelated date never substitutes.
            own_dates = profile["own_dates"]
            sole_own_date = next(iter(own_dates)) if len(own_dates) == 1 else None
            operative = (
                profile["substantive"]
                and not profile["published_future"]
                and profile["final_signal"]
                and not (profile["proposal_signal"] and not profile["final_signal"])
                and not (profile["proposal_signal"] and str((item.get("metadata") or {}).get("type") or "").lower() == "proposed rule")
                and profile["kind"] in _ALLOWED_RULE_KINDS
                and sole_own_date is not None
                and as_of_day is not None
                and sole_own_date <= as_of_day.isoformat()
            )
            future_only = bool(
                profile["substantive"]
                and profile["final_signal"]
                and not profile["proposal_signal"]
                and profile["kind"] in _ALLOWED_RULE_KINDS
                and own_dates
                and as_of_day is not None
                and all(day > as_of_day.isoformat() for day in own_dates)
            )
            if operative:
                rules.append(profile)
            elif future_only:
                future_rules.append(profile)
            else:
                ineligible_official.append(profile)
        elif family == _OFFICIAL_CORPORATE_FAMILY and profile["substantive"] and not profile["published_future"] and _mentions_issuer(item, profile, context):
            issuers.append(profile)

    pairs = [_pair_evaluation(rule, issuer, event=event, context=context) for rule in rules for issuer in issuers]
    matched_pairs = [pair for pair in pairs if pair["matched"]]
    candidate_ids = sorted(profile["evidence_id"] for profile in [*rules, *future_rules, *ineligible_official, *issuers] if profile["evidence_id"])

    if matched_pairs:
        outcomes = {pair["outcome"] for pair in matched_pairs}
        scopes = {(tuple(pair["dimensions"]["product"]), tuple(pair["dimensions"]["destination_codes"]), pair["dimensions"]["effective_date"]) for pair in matched_pairs}
        if len(outcomes) > 1 or len(scopes) > 1:
            best = matched_pairs[0]
            record = _unchanged(
                "conflicting_evidence",
                ["multiple matched verified pairs disagree on outcome or scope; keeping the previous assessment"],
                matched_pair=best,
            )
            record["candidate_evidence_ids"] = candidate_ids
            return record
        pair = min(matched_pairs, key=lambda row: (row["rule"]["evidence_id"], row["issuer"]["evidence_id"]))
        outcome = str(pair["outcome"])
        dimensions = pair["dimensions"]
        return {
            "schema": SCHEMA,
            "event_id": event.get("canonical_event_id") or event.get("event_id"),
            "decision": "reassessed_exempt" if outcome == "exempt" else "reassessed_applicable",
            "outcome": outcome,
            "applied": True,
            "reason": "verified_exemption" if outcome == "exempt" else "verified_direct_applicability",
            "reasons": [
                "new operative official rule and issuer primary disclosure matched on product, destination, effective date and exceptions"
                if outcome == "applicable"
                else "new operative official rule provides, and the issuer primary disclosure confirms, the same exemption for the matched product and destination"
            ],
            "previous_assessment": copy.deepcopy(previous),
            "new_assessment": None,  # filled by the caller after recomputing the reassessed event
            "evidence_ids": [pair["rule"]["evidence_id"], pair["issuer"]["evidence_id"]],
            "rule_evidence_id": pair["rule"]["evidence_id"],
            "issuer_evidence_id": pair["issuer"]["evidence_id"],
            "matched_dimensions": dimensions,
            "candidate_evidence_ids": candidate_ids,
            "quantitative": _quantitative_assessment(pair=pair, analyst_mechanisms=analyst_mechanisms, context=context),
            "regional_revenue_used": False,
            "activation_created": False,
            "valuation_magnitude": None,
            "ai_calls": 0,
            "reassessments_applied": 1,
            "limitations": [
                "reassessment is deterministic and uses no additional AI call",
                "no activation or valuation magnitude is created from regional revenue or topical overlap",
            ],
        }

    # No matched pair: choose a stable reason by priority.
    conflict_pairs = [pair for pair in pairs if pair["conflict"]]
    if conflict_pairs:
        record = _unchanged(
            "conflicting_evidence",
            ["verified candidates disagree on applicability, effective date or exemption for the matched flow"],
            matched_pair=conflict_pairs[0],
        )
        record["candidate_evidence_ids"] = candidate_ids
        return record
    if future_rules and not rules:
        record = _unchanged("future_effective_date", ["the new official rule is not yet operative at the as-of date"])
        record["candidate_evidence_ids"] = candidate_ids
        return record
    if not rules and not future_rules:
        reason = "not_operative_rule" if ineligible_official else "missing_official_rule"
        record = _unchanged(reason, ["no new operative official rule was discovered"])
        record["candidate_evidence_ids"] = candidate_ids
        return record
    if not issuers:
        record = _unchanged("missing_issuer_disclosure", ["no new substantive issuer primary disclosure naming the issuer was discovered"])
        record["candidate_evidence_ids"] = candidate_ids
        return record
    if pairs:
        best = min(pairs, key=lambda pair: (len(pair["missing"]), pair["rule"]["evidence_id"], pair["issuer"]["evidence_id"]))
        missing = best["missing"]
        if "product" in missing or "destination" in missing:
            reason, why = "product_destination_mismatch", "rule and issuer disclosure do not match on the same product and destination"
        elif "exceptions" in missing:
            reason, why = "exceptions_unmatched", "rule and issuer disclosure do not match on exception treatment"
        elif "event" in missing:
            reason, why = "event_mismatch", "new evidence does not match the selected event"
        elif "applicability_language" in missing:
            reason, why = "applicability_language_missing", "disclosures lack explicit licensing/applicability or exemption language for the matched flow"
        else:
            reason, why = "effective_date_mismatch", "rule and issuer disclosure do not share the same effective date"
        record = _unchanged(reason, [why], matched_pair=best)
        record["candidate_evidence_ids"] = candidate_ids
        return record
    record = _unchanged("insufficient_evidence", ["new evidence was insufficient to verify a matched rule and issuer disclosure"])
    record["candidate_evidence_ids"] = candidate_ids
    return record


def build_reassessed_event(selected_event: dict, reassessment: dict, evidence_by_id: dict, *, as_of: str | None = None) -> dict | None:
    """Return a copy of the selected event enriched with the verified rule/issuer claims.

    Only the two cited evidence items are added; products, jurisdictions, effective date and
    lifecycle are set from the matched dimensions so deterministic stages can recompute.
    Returns ``None`` when the reassessment is not an applied reassessment.
    """
    if not isinstance(reassessment, dict) or not reassessment.get("applied"):
        return None
    event = copy.deepcopy(selected_event if isinstance(selected_event, dict) else {})
    dimensions = reassessment.get("matched_dimensions") or {}
    products = [str(value) for value in (dimensions.get("product") or [])]
    destination_codes = [str(value) for value in (dimensions.get("destination_codes") or [])]
    destination_names = [str(value) for value in (dimensions.get("destination") or [])]
    jurisdictions = list(dict.fromkeys([*destination_names, *destination_codes]))
    existing_claim_keys = {str(claim.get("url") or claim.get("document_id") or claim.get("claim_id") or "") for claim in (event.get("claims") or []) if isinstance(claim, dict)}
    claims = list(event.get("claims") or [])
    rule_kind = ""
    for evidence_id in reassessment.get("evidence_ids") or []:
        item = (evidence_by_id or {}).get(str(evidence_id))
        if not isinstance(item, dict):
            continue
        claim_item = {
            "item_id": str(evidence_id),
            "source_id": item.get("source_id"),
            "title": item.get("title") or "",
            "summary": item.get("summary") or "",
            "text": item.get("text") or item.get("excerpt") or item.get("text_excerpt") or "",
            "url": item.get("url"),
            "document_id": item.get("document_id") or str(evidence_id),
            "published_at": item.get("published_at"),
            "accessible": bool(item.get("accessible", True)),
            "discovery_only": False,
            "publisher": item.get("publisher"),
            "entities": item.get("entities") or [],
            "jurisdiction": item.get("jurisdictions") or item.get("jurisdiction") or jurisdictions,
            "products": products or item.get("products") or [],
            "metadata": item.get("metadata") if isinstance(item.get("metadata"), dict) else {},
            "event_category": item.get("event_category"),
            "lifecycle_status": item.get("lifecycle_status"),
        }
        key = str(claim_item["url"] or claim_item["document_id"] or claim_item["item_id"])
        if key in existing_claim_keys or claim_item["item_id"] in existing_claim_keys:
            continue
        claim = normalise_claim(claim_item, as_of=as_of, discovered_at=as_of)
        claims.append(claim)
        existing_claim_keys.add(key)
        if evidence_id == reassessment.get("rule_evidence_id") and claim.get("event_kind") in _ALLOWED_RULE_KINDS:
            rule_kind = str(claim.get("event_kind"))
    event["claims"] = claims
    if products:
        event["products"] = list(dict.fromkeys([*(event.get("products") or []), *products]))
    if jurisdictions:
        event["jurisdictions"] = list(dict.fromkeys([*(event.get("jurisdictions") or []), *jurisdictions]))
    metadata = dict(event.get("metadata") or {}) if isinstance(event.get("metadata"), dict) else {}
    if dimensions.get("effective_date"):
        metadata["effective_on"] = dimensions["effective_date"]
    event["metadata"] = metadata
    if rule_kind:
        event["event_kind"] = rule_kind
    event["event_category"] = "export_control"
    event["lifecycle_status"] = "effective"
    publishers = {str(claim.get("publisher") or claim.get("source_id") or "").lower() for claim in claims if isinstance(claim, dict) and claim.get("accessible") and not claim.get("discovery_only")}
    event["independent_source_count"] = max(int(event.get("independent_source_count") or 0), len(publishers))
    # Append a version so point-in-time reconstruction (used by verification) sees the new
    # claims as supporting claims of the latest version instead of filtering them out.
    facts = {
        "event_category": event.get("event_category"),
        "event_kind": event.get("event_kind"),
        "lifecycle_status": event.get("lifecycle_status"),
        "products": event.get("products"),
        "jurisdictions": event.get("jurisdictions"),
        "metadata": event.get("metadata"),
        "independent_source_count": event.get("independent_source_count"),
    }
    versions = list(event.get("versions") or [])
    version_id = f"{event.get('canonical_event_id') or 'event'}-verified-reassessment"
    versions.append(
        {
            "version_id": version_id,
            "known_at": as_of,
            "changed_fields": ["products", "jurisdictions", "lifecycle_status", "event_kind"],
            "facts_fingerprint": event.get("facts_fingerprint"),
            "facts": facts,
            "supporting_claim_ids": [claim.get("claim_id") for claim in claims if isinstance(claim, dict) and claim.get("claim_id")],
            "lifecycle_status": event.get("lifecycle_status"),
            "is_initial_version": False,
        }
    )
    event["versions"] = versions
    event["current_version"] = version_id
    return event


__all__ = ["SCHEMA", "build_reassessed_event", "evaluate_verified_event_reassessment"]
