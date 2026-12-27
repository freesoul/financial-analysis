"""Deterministic SEC inline XBRL extraction and generic normalisation (Milestone 7.3.6 WP-A1).

Standard library only. No ticker/company branches: facts are classified by
concept-name semantics, dimensions, units and periods.

Public API:
- :func:`extract_inline_xbrl_facts` -- parse ``ix:nonFraction`` /
  ``ix:nonNumeric`` facts (plus contexts, units, dimensions) from a filing
  document, honouring casing variants, ``scale``/``sign``, continued facts and
  fixed-zero transforms. Returns ``{"facts": [...], "diagnostics": {...}}``;
  every fact carries provenance (concept, namespace, unit/currency, context,
  period, dimensions, decimals, locator/position, source metadata).
- :func:`summarize_inline_xbrl_facts` -- classify parsed facts into
  accounting observations, segment/geography revenue splits and operating KPI
  observations in reporting-currency millions (only for a known declared
  currency; never invented FX), rejecting conflicting same-period values
  instead of picking silently. Produces evidence-record-shaped
  ``xbrl_evidence`` dicts (kind ``filing_fact``) that are subject-owned and
  point-in-time (``available_at <= as_of`` when ``as_of`` is given).
"""

from __future__ import annotations

import hashlib
import html as _html
import re
from datetime import UTC, date, datetime
from itertools import combinations
from typing import NamedTuple

__all__ = [
    "REVENUE_CONCEPT_HINTS",
    "extract_inline_xbrl_facts",
    "summarize_inline_xbrl_facts",
]

_ATTRS_RE = re.compile(r"""([A-Za-z_][\w:.-]*)\s*=\s*("[^"]*"|'[^']*')""")
_NS_RE = re.compile(r"""xmlns:([A-Za-z_][\w.-]*)\s*=\s*["']([^"']+)["']""")
_CONTEXT_RE = re.compile(
    r"""<\s*(?:[A-Za-z_][\w.-]*\s*:\s*)?context\b([^>]*)>(.*?)<\s*/\s*(?:[A-Za-z_][\w.-]*\s*:\s*)?context\s*>""",
    re.IGNORECASE | re.DOTALL,
)
_UNIT_RE = re.compile(
    r"""<\s*(?:[A-Za-z_][\w.-]*\s*:\s*)?unit\b([^>]*)>(.*?)<\s*/\s*(?:[A-Za-z_][\w.-]*\s*:\s*)?unit\s*>""",
    re.IGNORECASE | re.DOTALL,
)
_FACT_OPEN_RE = re.compile(r"""<\s*ix\s*:\s*(nonFraction|nonNumeric)\b([^>]*)>""", re.IGNORECASE)
_FACT_CLOSE_RE = re.compile(r"""<\s*/\s*ix\s*:\s*(?:nonFraction|nonNumeric)\s*>""", re.IGNORECASE)
_FACT_ANY_RE = re.compile(r"""<\s*ix\s*:\s*(?:nonFraction|nonNumeric)\b[^>]*>|<\s*/\s*ix\s*:\s*(?:nonFraction|nonNumeric)\s*>""", re.IGNORECASE)
_DIMENSION_RE = re.compile(
    r"""<\s*(?:[A-Za-z_][\w.-]*\s*:\s*)?(explicitMember|typedMember)\b([^>]*)>(.*?)<\s*/\s*(?:[A-Za-z_][\w.-]*\s*:\s*)?(?:explicitMember|typedMember)\s*>""",
    re.IGNORECASE | re.DOTALL,
)
_MEASURE_RE = re.compile(r"<\s*(?:[A-Za-z_][\w.-]*\s*:\s*)?measure\b[^>]*>([^<]+)<", re.IGNORECASE)
_TAG_STRIP_RE = re.compile(r"<[^>]+>")
_PERIOD_TOKEN_RE = {
    name: re.compile(rf"<\s*(?:[A-Za-z_][\w.-]*\s*:\s*)?{name}\b[^>]*>([^<]+)<", re.IGNORECASE)
    for name in ("startDate", "endDate", "instant")
}

REVENUE_CONCEPT_HINTS = ("revenue", "revenues", "salesrevenuenet")


def _parse_attrs(attr_text: str) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for match in _ATTRS_RE.finditer(attr_text or ""):
        raw = match.group(2)
        value = raw[1:-1] if len(raw) >= 2 else raw
        attrs[match.group(1).lower()] = _html.unescape(value).strip()
    return attrs


def _strip_text(fragment: str) -> str:
    text = _TAG_STRIP_RE.sub("", fragment or "")
    text = _html.unescape(text).replace("\xa0", " ").strip()
    return re.sub(r"\s+", " ", text)


def _iso(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
        return parsed.isoformat().replace("+00:00", "Z")
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
    except ValueError:
        return text
    parsed = parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return parsed.isoformat().replace("+00:00", "Z")


def _parse_date(text: str | None) -> str | None:
    if not text:
        return None
    text = str(text).strip()[:10]
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        return text or None


def _parse_contexts(document: str) -> dict[str, dict]:
    contexts: dict[str, dict] = {}
    for match in _CONTEXT_RE.finditer(document):
        attrs = _parse_attrs(match.group(1))
        context_id = attrs.get("id")
        if not context_id:
            continue
        inner = match.group(2)
        period: dict = {"kind": "unknown", "start": None, "end": None, "instant": None, "forever": False}
        start = _parse_date(_PERIOD_TOKEN_RE["startDate"].search(inner).group(1)) if _PERIOD_TOKEN_RE["startDate"].search(inner) else None
        end = _parse_date(_PERIOD_TOKEN_RE["endDate"].search(inner).group(1)) if _PERIOD_TOKEN_RE["endDate"].search(inner) else None
        instant = _parse_date(_PERIOD_TOKEN_RE["instant"].search(inner).group(1)) if _PERIOD_TOKEN_RE["instant"].search(inner) else None
        if instant:
            period.update({"kind": "instant", "instant": instant, "end": instant})
        elif start or end:
            period.update({"kind": "duration", "start": start, "end": end})
            if start and end:
                try:
                    period["days"] = (date.fromisoformat(end) - date.fromisoformat(start)).days
                except ValueError:
                    period["days"] = None
        elif "forever" in inner.lower():
            period.update({"kind": "forever", "forever": True})
        dimensions = []
        for dim in _DIMENSION_RE.finditer(inner):
            dim_attrs = _parse_attrs(dim.group(2))
            axis = dim_attrs.get("dimension", "")
            member_text = _strip_text(dim.group(3))
            dimensions.append(
                {
                    "axis": axis,
                    "member": member_text,
                    "kind": dim.group(1).lower(),
                }
            )
        contexts[context_id] = {"id": context_id, "period": period, "dimensions": dimensions}
    return contexts


def _parse_units(document: str) -> dict[str, dict]:
    units: dict[str, dict] = {}
    for match in _UNIT_RE.finditer(document):
        attrs = _parse_attrs(match.group(1))
        unit_id = attrs.get("id")
        if not unit_id:
            continue
        inner = match.group(2)
        measures = [re.sub(r"\s+", " ", m).strip() for m in _MEASURE_RE.findall(inner)]
        is_divide = "divide" in inner.lower()
        currency = None
        for measure in measures:
            local = measure.split(":")[-1].strip().upper()
            prefix = measure.split(":")[0].lower() if ":" in measure else ""
            if prefix == "iso4217" and len(local) == 3 and local.isalpha():
                currency = local
                break
            if measures and not is_divide and len(local) == 3 and local.isalpha() and prefix in {"iso4217", ""}:
                currency = local
                break
        if is_divide and len(measures) >= 2:
            num_local = measures[0].split(":")[-1].strip()
            den_local = measures[1].split(":")[-1].strip()
            label = f"{num_local}_per_{den_local}"
        elif measures:
            label = measures[0].split(":")[-1].strip()
        else:
            label = unit_id
        units[unit_id] = {"id": unit_id, "label": label, "currency": currency, "measures": measures, "divide": is_divide}
    return units


def _numeric_value(text: str, attrs: dict, diagnostics: dict) -> float | None:
    fmt = (attrs.get("format") or "").lower()
    if "fixed-zero" in fmt:
        return 0.0
    cleaned = _TAG_STRIP_RE.sub("", text or "")
    cleaned = _html.unescape(cleaned).replace("\xa0", " ").strip()
    if cleaned in {"", "\u2014", "\u2013", "-", "No", "no", "N/A"}:
        return None
    paren_negative = cleaned.startswith("(") and cleaned.endswith(")")
    if paren_negative:
        cleaned = cleaned[1:-1].strip()
    raw_for_float = cleaned.replace(",", "").replace(" ", "").replace("$", "").replace("€", "").replace("£", "")
    raw_for_float = raw_for_float.removesuffix("%")
    if raw_for_float.endswith("-") and len(raw_for_float) > 1:  # trailing-minus presentation
        raw_for_float = "-" + raw_for_float[:-1]
    try:
        value = float(raw_for_float)
    except ValueError:
        diagnostics["unparseable_numeric"] = diagnostics.get("unparseable_numeric", 0) + 1
        return None
    explicit_sign = (attrs.get("sign") or "").strip()
    if paren_negative and not explicit_sign:
        value = -abs(value)
    elif paren_negative and explicit_sign == "+":
        value = abs(value)
    scale_text = attrs.get("scale", "0")
    try:
        scale = int(float(scale_text)) if scale_text not in (None, "") else 0
    except ValueError:
        scale = 0
        diagnostics["invalid_scale"] = diagnostics.get("invalid_scale", 0) + 1
    value = value * (10**scale)
    if explicit_sign == "-":
        value = -abs(value)
    elif explicit_sign == "+":
        value = abs(value)
    return value


def extract_inline_xbrl_facts(
    document,
    *,
    source_url: str = "",
    available_at=None,
    form: str | None = None,
    accession: str | None = None,
    filing_date=None,
) -> dict:
    """Parse inline XBRL facts from a filing document (``str`` or ``bytes``).

    Returns ``{"facts": [...], "diagnostics": {...}, "namespaces": {...},
    "source": {...}}``. Each fact carries provenance: full concept,
    prefix/tag, namespace URI, numeric ``value`` (scale/sign applied) or
    ``None``, unit/currency, context, period, dimensions, decimals, locator
    (fact id + order + character position -- never the whole filing) and the
    source metadata passed in. Malformed-but-common casing (``ix:nonfraction``),
    self-closing/continued facts and unparseable values are handled with
    diagnostics instead of crashes.
    """
    text = document.decode("utf-8", errors="replace") if isinstance(document, (bytes, bytearray)) else str(document or "")
    available_iso = _iso(available_at)
    filing_iso = _iso(filing_date) or _parse_date(str(filing_date)) if filing_date else None
    diagnostics: dict = {
        "facts_seen": 0,
        "numeric_parsed": 0,
        "non_numeric": 0,
        "skipped_no_name": 0,
        "unparseable_numeric": 0,
        "missing_context": 0,
        "missing_unit": 0,
        "continued_joined": 0,
        "continued_missing_target": 0,
        "unclosed_fact": 0,
        "contexts_parsed": 0,
        "units_parsed": 0,
    }
    namespaces: dict[str, str] = {}
    for match in _NS_RE.finditer(text[:200_000]):
        namespaces.setdefault(match.group(1), match.group(2))
    contexts = _parse_contexts(text)
    units = _parse_units(text)
    diagnostics["contexts_parsed"] = len(contexts)
    diagnostics["units_parsed"] = len(units)

    raw_facts: list[dict] = []
    for order, match in enumerate(_FACT_OPEN_RE.finditer(text)):
        kind_tag = match.group(1)
        attr_text = match.group(2)
        self_closing = attr_text.rstrip().endswith("/")
        attrs = _parse_attrs(attr_text)
        diagnostics["facts_seen"] += 1
        if self_closing:
            inner_text = ""
        else:
            # Depth-aware close: text-block facts may nest ix tags.
            depth = 1
            inner_end = None
            for nested in _FACT_ANY_RE.finditer(text, match.end()):
                token = nested.group(0)
                if token.lstrip("<").lstrip().startswith("/"):
                    depth -= 1
                    if depth == 0:
                        inner_end = nested.start()
                        break
                elif not token.rstrip().endswith("/>"):
                    depth += 1
            if inner_end is None:
                diagnostics["unclosed_fact"] += 1
                continue
            inner_text = text[match.end() : inner_end]
        name = attrs.get("name", "")
        if not name:
            diagnostics["skipped_no_name"] += 1
            continue
        raw_facts.append(
            {
                "kind_tag": kind_tag,
                "attrs": attrs,
                "inner_html": inner_text,
                "position": match.start(),
                "order_seen": order,
                "name": name,
            }
        )

    # Continuation segments are <ix:continuation id=...> elements, not facts.
    continuations: dict[str, dict] = {}
    for cont in re.finditer(r"<\s*ix\s*:\s*continuation\b([^>]*)>(.*?)<\s*/\s*ix\s*:\s*continuation\s*>", text, re.IGNORECASE | re.DOTALL):
        cont_attrs = _parse_attrs(cont.group(1))
        cont_id = cont_attrs.get("id")
        if cont_id:
            continuations[cont_id] = {"attrs": cont_attrs, "inner_html": cont.group(2)}
    diagnostics["continuation_segments"] = len(continuations)

    # Join continued facts: a fact with continuedAt points at the next segment id.
    by_id = {item["attrs"].get("id"): idx for idx, item in enumerate(raw_facts) if item["attrs"].get("id")}
    consumed: set[int] = set()
    facts: list[dict] = []
    for idx, item in enumerate(raw_facts):
        if idx in consumed:
            continue
        attrs = dict(item["attrs"])
        joined_text = _TAG_STRIP_RE.sub("", item["inner_html"] or "")
        joined_text = _html.unescape(joined_text).replace("\xa0", " ")
        current_attrs = dict(item["attrs"])
        seen_chain_ids: set[str] = set()
        while current_attrs.get("continuedat"):
            target_id = current_attrs["continuedat"]
            if target_id in seen_chain_ids:
                diagnostics["continued_missing_target"] += 1
                break
            seen_chain_ids.add(target_id)
            if target_id in continuations:
                segment = continuations[target_id]
                joined_text += _html.unescape(_TAG_STRIP_RE.sub("", segment["inner_html"] or "")).replace("\xa0", " ")
                diagnostics["continued_joined"] += 1
                current_attrs = segment["attrs"]
                continue
            target_idx = by_id.get(target_id)
            if target_idx is None or target_idx in consumed:
                diagnostics["continued_missing_target"] += 1
                break
            consumed.add(target_idx)
            diagnostics["continued_joined"] += 1
            target = raw_facts[target_idx]
            joined_text += _html.unescape(_TAG_STRIP_RE.sub("", target["inner_html"] or "")).replace("\xa0", " ")
            current_attrs = target["attrs"]
        name = item["name"]
        prefix, _, local = name.partition(":")
        if not local:
            prefix, local = "", name
        namespace_uri = namespaces.get(prefix)
        if namespace_uri is None and prefix:
            for known_prefix, uri in namespaces.items():
                if known_prefix.lower() == prefix.lower():
                    namespace_uri = uri
                    break
        context_ref = attrs.get("contextref") or attrs.get("contextRef") or ""
        context = contexts.get(context_ref)
        if context is None:
            diagnostics["missing_context"] += 1
        unit_ref = attrs.get("unitref") or ""
        unit_info = units.get(unit_ref) if unit_ref else None
        if attrs.get("unitref") and unit_info is None:
            diagnostics["missing_unit"] += 1
        is_numeric_tag = item["kind_tag"].lower() == "nonfraction"
        text_value = joined_text.strip()
        numeric_value = None
        if is_numeric_tag:
            numeric_value = _numeric_value(joined_text, attrs, diagnostics)
            if numeric_value is not None:
                diagnostics["numeric_parsed"] += 1
        else:
            diagnostics["non_numeric"] += 1
        fact_id = attrs.get("id") or ""
        locator_parts = [f"ix:{item['kind_tag']}"]
        if fact_id:
            locator_parts.append(f"id={fact_id}")
        locator_parts.append(f"order={len(facts)}")
        if context_ref:
            locator_parts.append(f"contextRef={context_ref}")
        decimals_raw = attrs.get("decimals")
        decimals: int | str | None = None
        if decimals_raw is not None:
            try:
                decimals_float = float(decimals_raw)
                decimals = int(decimals_float) if decimals_float not in (float("inf"), float("-inf")) else decimals_raw
            except ValueError:
                decimals = decimals_raw
        try:
            scale_val = int(float(attrs["scale"])) if attrs.get("scale") not in (None, "") else 0
        except ValueError:
            scale_val = 0
        facts.append(
            {
                "concept": name,
                "prefix": prefix,
                "tag": local,
                "local_name": local,
                "taxonomy": prefix or None,
                "namespace_uri": namespace_uri,
                "numeric": bool(is_numeric_tag and numeric_value is not None),
                "is_non_fraction": is_numeric_tag,
                "value": numeric_value,
                "text": text_value,
                "raw_text": text_value,
                "unit_ref": unit_ref or None,
                "unit": (unit_info or {}).get("label") if unit_info else (unit_ref or None),
                "currency": (unit_info or {}).get("currency") if unit_info else None,
                "measures": (unit_info or {}).get("measures", []),
                "context_ref": context_ref or None,
                "period": (context or {}).get("period", {"kind": "unknown", "start": None, "end": None, "instant": None}),
                "dimensions": (context or {}).get("dimensions", []),
                "decimals": decimals,
                "scale": scale_val,
                "sign": attrs.get("sign"),
                "format": attrs.get("format"),
                "fact_id": fact_id or None,
                "label_hint": _label_hint_from_html(text, item.get("position", 0)),
                "order": len(facts),
                "position": item["position"],
                "locator": " ".join(locator_parts),
                "source_url": source_url or "",
                "form": form,
                "accession": accession,
                "filing_date": filing_iso,
                "available_at": available_iso,
                "continued": bool(item["attrs"].get("continuedat")),
            }
        )
    diagnostics["facts_emitted"] = len(facts)
    examples = diagnostics.pop("unparseable_numeric", 0)
    diagnostics["unparseable_numeric"] = examples
    source = {
        "source_url": source_url or "",
        "form": form,
        "accession": accession,
        "filing_date": filing_iso,
        "available_at": available_iso,
        "provider": "SEC EDGAR inline XBRL",
    }
    return {"facts": facts, "diagnostics": diagnostics, "namespaces": namespaces, "source": source}


# ---------------------------------------------------------------------------
# Classification (generic, concept-name semantics only)
# ---------------------------------------------------------------------------

_FLOW_KEYS = {
    "content_production",
    "content_amortization",
    "content_liability_change",
    "content_cash_additions",
    "content_cash_payments",
    "software_additions",
    "software_amortization",
    "payments_to_develop_software",
    "payments_to_acquire_intangible_assets",
    "rd_expense",
    "amortization_intangible_assets",
    "deferred_revenue_change",
    "contract_liability_revenue_recognized",
    "software_cash_payments",
    "depreciation_amortization_inline",
}
_INSTANT_KEYS = {
    "short_term_borrowings",
    "short_term_securitization_borrowings",
    "long_term_debt_current",
    "long_term_debt_noncurrent",
    "long_term_debt_total",
    "content_liabilities",
    "content_liabilities_current",
    "content_liabilities_noncurrent",
    "content_assets",
    "content_assets_net",
    "content_assets_noncurrent",
    "content_commitments",
    "purchase_obligations",
    "purchase_obligations_unrecognized",
    "purchase_obligations_due_next_twelve_months",
    "purchase_obligations_due_second_and_third_year",
    "purchase_obligations_due_fourth_and_fifth_year",
    "purchase_obligations_due_after_fifth_year",
    "purchase_obligations_due_other",
    "purchase_obligations_unrecognized_first_anniversary",
    "purchase_obligations_unrecognized_second_anniversary",
    "purchase_obligations_unrecognized_third_anniversary",
    "purchase_obligations_unrecognized_fourth_anniversary",
    "purchase_obligations_unrecognized_fifth_anniversary",
    "purchase_obligations_unrecognized_due_after",
    "software_capitalized_net",
    "software_capitalized_gross",
    "deferred_revenue",
    "deferred_revenue_current",
    "deferred_revenue_noncurrent",
    "rpo",
    "intangible_assets_net",
}

_GEO_AXIS_HINTS = ("statementgeographicalaxis", "geographicalaxis", "geographicaxis")
_SEGMENT_AXIS_HINTS = (
    "statementbusinesssegmentsaxis",
    "productorserviceaxis",
    "statementsegmentaxis",
    "segmentaxis",
    "businesssegmentsaxis",
    "reportablesegmentaxis",
)


def _label_hint_from_html(text: str, position: int) -> str:
    """Return nearby plain-text label preceding an inline fact (for ambiguous/extension tags)."""
    prefix = text[max(0, position - 1600) : position]
    plain = re.sub(r"<[^>]+>", " ", prefix)
    plain = re.sub(r"&#?\w+;|&nbsp;", " ", plain)
    plain = re.sub(r"\s+", " ", plain).strip()
    return plain[-220:]


def _norm_local(concept: str) -> str:
    local = str(concept or "").split(":")[-1]
    return re.sub(r"[^a-z0-9]", "", local.lower())


class _NormRule(NamedTuple):
    """One ordered accounting-classification rule over a normalised concept name.

    ``result`` is the canonical key (``None`` = terminal exclusion). All ``all_tokens`` must
    appear, at least one token from each ``any_groups`` group must appear, and no
    ``none_tokens`` may appear -- matched against the label hint instead of the concept name
    when ``on_label`` is set. ``exact``/``suffixes`` constrain the concept name itself, and
    every name in ``flags`` must be true in the caller's flag context.
    """

    result: str | None
    all_tokens: tuple = ()
    any_groups: tuple = ()
    none_tokens: tuple = ()
    exact: frozenset | None = None
    suffixes: tuple = ()
    flags: tuple = ()
    on_label: bool = False


def _norm_rule_hit(rule: _NormRule, norm: str, label_lower: str, flags: dict) -> bool:
    if any(not flags.get(name) for name in rule.flags):
        return False
    if rule.exact is not None and norm not in rule.exact:
        return False
    if rule.suffixes and not norm.endswith(rule.suffixes):
        return False
    text = label_lower if rule.on_label else norm
    if any(not any(token in text for token in group) for group in rule.any_groups):
        return False
    if not all(token in text for token in rule.all_tokens):
        return False
    return not any(token in text for token in rule.none_tokens)


# Debt concepts that are cash-flow proceeds, maturities, hedges, rate/disclosure tags etc.
# are never balance-sheet debt and are excluded before any debt rule is consulted.
_DEBT_EXCLUDED_TOKENS = (
    "proceeds", "repayment", "maturit", "issuance", "facility", "fairvalue", "hedg",
    "disposalgroup", "weighted", "interestrate", "lineofcredit", "availableforsale",
    "securities", "collateral", "pledge", "covenant", "repurchase", "conversion",
    "gain", "loss", "discount", "premium", "expense", "income", "value", "offering",
    "creditagreement", "maximum", "remaining",
)
_DEBT_ELIGIBLE = ("debt_eligible",)

_ACCOUNTING_RULES = (
    # Percentage / period-cap concepts that merely mention amortization are not monetary flows.
    _NormRule(None, all_tokens=("amortization",), any_groups=(("percentage", "percent", "periodcap", "usefulllife", "average"),), flags=("is_pure",)),
    _NormRule(None, all_tokens=("remainingperformanceobligation",), any_groups=(("percentage", "percent"),)),
    _NormRule("rpo", all_tokens=("remainingperformanceobligation",)),
    # Balance-sheet debt components (exact concepts first, then label-hint rules).
    _NormRule("short_term_borrowings", exact=frozenset({"shorttermborrowings", "shorttermdebt", "shorttermloans"}), flags=_DEBT_ELIGIBLE),
    _NormRule(
        "long_term_debt_noncurrent",
        exact=frozenset({"longtermdebtandfinanceleasesnoncurrent", "longtermdebtandcapitalleaseobligationsnoncurrent", "longtermdebtnoncurrent"}),
        flags=_DEBT_ELIGIBLE,
    ),
    _NormRule("long_term_debt_current", exact=frozenset({"longtermdebtandfinanceleasescurrent", "longtermdebtandcapitalleaseobligationscurrent", "longtermdebtcurrent"}), flags=_DEBT_ELIGIBLE),
    _NormRule("long_term_debt_total", exact=frozenset({"longtermdebtandfinanceleases", "longtermdebtandcapitalleaseobligations", "longtermdebt", "longtermborrowings"}), flags=_DEBT_ELIGIBLE),
    _NormRule("short_term_securitization_borrowings", all_tokens=("securitization", "borrow"), exact=frozenset({"secureddebt"}), flags=_DEBT_ELIGIBLE, on_label=True),
    _NormRule("short_term_securitization_borrowings", all_tokens=("securitization", "borrow", "short-term"), flags=_DEBT_ELIGIBLE, on_label=True),
    _NormRule("long_term_debt_total", all_tokens=("including current portion",), any_groups=(("long-term", "long term"),), flags=_DEBT_ELIGIBLE, on_label=True),
    _NormRule("long_term_debt_current", all_tokens=("current portion",), any_groups=(("long-term", "long term"),), flags=_DEBT_ELIGIBLE, on_label=True),
    _NormRule("short_term_borrowings", any_groups=(("short-term borrowing", "short term borrowing", "short-term debt"),), none_tokens=("securitization",), flags=_DEBT_ELIGIBLE, on_label=True),
    _NormRule(
        "long_term_debt_noncurrent",
        any_groups=(("long-term borrowing", "long term borrowing", "long-term debt"),),
        none_tokens=("current portion", "maturit", "issuance", "fair value", "carrying", "weighted", "rate"),
        flags=_DEBT_ELIGIBLE,
        on_label=True,
    ),
    # Content cash flows, liabilities and assets.
    _NormRule("content_cash_additions", all_tokens=("content", "addition"), any_groups=(("cashpaid", "cashpayment", "payment"),)),
    _NormRule("content_cash_payments", all_tokens=("content",), any_groups=(("cashpaid", "cashpayment", "payment"),)),
    _NormRule("content_cash_payments", exact=frozenset({"paymentstoacquirecontent", "paymentsforcontent", "paymentstocontent"})),
    _NormRule("content_liability_change", all_tokens=("change", "content", "liabilit")),
    _NormRule("content_liability_change", all_tokens=("content", "liabilit"), any_groups=(("increase", "decrease"),)),
    _NormRule(None, all_tokens=("amortization", "content", "percentage")),
    _NormRule(None, all_tokens=("amortization", "content", "period", "cap")),
    _NormRule("content_amortization", all_tokens=("amortization", "content")),
    _NormRule("content_production", all_tokens=("addition", "content")),
    _NormRule("content_commitments", all_tokens=("content",), any_groups=(("commitment", "obligation"),)),
    _NormRule("content_liabilities_current", all_tokens=("contentliabilitiescurrent",)),
    _NormRule("content_liabilities_noncurrent", all_tokens=("contentliabilitiesnoncurrent",)),
    _NormRule("content_liabilities", suffixes=("contentliabilities",)),
    _NormRule("content_assets_noncurrent", any_groups=(("contentassetsnetnoncurrent", "contentassetsnoncurrent"),)),
    _NormRule("content_assets_net", all_tokens=("contentassetsnet",)),
    _NormRule("content_assets", suffixes=("contentassets",)),
    # Software capitalization.
    _NormRule("software_additions", all_tokens=("capitalizedcomputersoftwareadditions",)),
    _NormRule("payments_to_develop_software", all_tokens=("paymentstodevelopsoftware",)),
    _NormRule("software_amortization", all_tokens=("capitalizedcomputersoftware", "amortization")),
    _NormRule("software_capitalized_net", all_tokens=("capitalizedcomputersoftware",), suffixes=("net",)),
    _NormRule("software_capitalized_gross", all_tokens=("capitalizedcomputersoftware",), suffixes=("gross",)),
    _NormRule("software_amortization", all_tokens=("amortization", "software"), none_tokens=("intangible",)),
    _NormRule("payments_to_acquire_intangible_assets", all_tokens=("paymentstoacquireintangible",)),
    _NormRule("amortization_intangible_assets", exact=frozenset({"amortizationofintangibleassets"})),
    _NormRule("amortization_intangible_assets", all_tokens=("amortization", "intangibleassets"), none_tokens=("content",)),
    _NormRule("intangible_assets_net", exact=frozenset({"otherintangibleassetsnet"})),
    _NormRule("rd_expense", all_tokens=("researchanddevelopment",)),
    # Deferred revenue / contract liabilities.
    _NormRule("contract_liability_revenue_recognized", all_tokens=("contractwithcustomerliabilityrevenuerecognized",)),
    _NormRule("deferred_revenue_change", any_groups=(("increasedecrease", "change"), ("deferredrevenue", "contractwithcustomerliability"))),
    _NormRule("deferred_revenue_current", any_groups=(("contractwithcustomerliabilitycurrent", "deferredrevenuecurrent"),)),
    _NormRule("deferred_revenue_noncurrent", any_groups=(("contractwithcustomerliabilitynoncurrent", "deferredrevenuenoncurrent"),)),
    _NormRule("deferred_revenue", exact=frozenset({"contractwithcustomerliability", "deferredrevenue"})),
    _NormRule("deferred_revenue", suffixes=("deferredrevenue",)),
    # Purchase obligations: anniversary/due buckets are components, not duplicates of the total.
    _NormRule("purchase_obligations_unrecognized_first_anniversary", all_tokens=("unrecorded", "purchaseobligation", "firstanniversary")),
    _NormRule("purchase_obligations_unrecognized_second_anniversary", all_tokens=("unrecorded", "purchaseobligation", "secondanniversary")),
    _NormRule("purchase_obligations_unrecognized_third_anniversary", all_tokens=("unrecorded", "purchaseobligation", "thirdanniversary")),
    _NormRule("purchase_obligations_unrecognized_fourth_anniversary", all_tokens=("unrecorded", "purchaseobligation", "fourthanniversary")),
    _NormRule("purchase_obligations_unrecognized_fifth_anniversary", all_tokens=("unrecorded", "purchaseobligation", "fifthanniversary")),
    _NormRule("purchase_obligations_unrecognized_due_after", all_tokens=("unrecorded", "purchaseobligation", "dueafter")),
    _NormRule("purchase_obligations_unrecognized", all_tokens=("unrecorded", "purchaseobligation")),
    _NormRule("purchase_obligations_due_next_twelve_months", all_tokens=("purchaseobligation", "dueinnexttwelvemonths")),
    _NormRule("purchase_obligations_due_next_twelve_months", all_tokens=("purchaseobligation",), suffixes=("dueinnext12months",)),
    _NormRule("purchase_obligations_due_second_and_third_year", all_tokens=("purchaseobligation", "dueinsecondandthirdyear")),
    _NormRule("purchase_obligations_due_fourth_and_fifth_year", all_tokens=("purchaseobligation", "dueinfourthandfifthyear")),
    _NormRule("purchase_obligations_due_after_fifth_year", all_tokens=("purchaseobligation", "dueafterfifthyear")),
    _NormRule("purchase_obligations_due_other", all_tokens=("purchaseobligation",), any_groups=(("duein", "dueafter"),)),
    _NormRule("purchase_obligations", all_tokens=("purchaseobligation",)),
    _NormRule("depreciation_amortization_inline", exact=frozenset({"depreciationdepletionandamortization", "depreciationandamortization"})),
    _NormRule(None, all_tokens=("capitalizedcontractcostamortization",)),
)


def _classify_accounting(norm: str, fact: dict) -> str | None:
    """Map a normalised local concept name to a canonical accounting key."""
    unit = str(fact.get("unit") or "").lower()
    is_pure = unit in {"pure", "number", "xbrli:pure"} or not fact.get("currency")
    label_lower = str(fact.get("label_hint") or "").lower()
    debt_context = any(token in norm for token in ("debt", "borrow", "secured"))
    debt_excluded = any(token in norm for token in _DEBT_EXCLUDED_TOKENS)
    flags = {"is_pure": is_pure, "debt_eligible": debt_context and not debt_excluded}
    for rule in _ACCOUNTING_RULES:
        if _norm_rule_hit(rule, norm, label_lower, flags):
            return rule.result
    return None


def _kpi_kind(norm: str, fact: dict) -> str | None:
    if "remainingperformanceobligation" in norm:
        return "rpo_percentage" if ("percentage" in norm or "percent" in norm) else "rpo"
    if "backlog" in norm:
        return "backlog"
    if "annualizedrecurringrevenue" in norm or "annualrecurringrevenue" in norm or norm == "arr":
        return "arr"
    if "subscriber" in norm:
        return "subscribers"
    if "paidmembership" in norm or "membershipcount" in norm or norm.endswith("members") or "numberofmembers" in norm or "activemembers" in norm or "paidmembers" in norm:
        return "members"
    if "occupancy" in norm:
        return "occupancy"
    if "productionvolume" in norm or "productionquantity" in norm:
        return "production_volume"
    if "volume" in norm and str(fact.get("unit") or "").lower() in {"pure", "number", "shares", "item", "units"}:
        return "volume"
    if "customercount" in norm or "numberofcustomers" in norm:
        return "customers"
    return None


def _member_name(member: str) -> str:
    local = str(member or "").split(":")[-1]
    local = re.sub(r"Member$", "", local)
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", local)
    spaced = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", spaced)
    return spaced.strip() or str(member)


def _precision_m(fact: dict) -> float | None:
    raw_text = str(fact.get("raw_text") or "")
    match = re.search(r"\.(\d+)", raw_text.replace(",", ""))
    frac_digits = len(match.group(1)) if match else 0
    try:
        scale = int(fact.get("scale") or 0)
    except (TypeError, ValueError):
        scale = 0
    precision_raw = (10**scale) * (10 ** (-frac_digits)) if frac_digits else float(10**scale)
    return precision_raw / 1_000_000.0


def _possible_subtotals(members: list[dict]) -> set[int]:
    """Indices whose value approx. equals the sum of >=2 other presented members."""
    flagged: set[int] = set()
    values = [m.get("value_m") for m in members]
    if len(values) < 3 or any(v is None for v in values):
        return flagged
    for idx, target in enumerate(values):
        if target is None or target <= 0:
            continue
        others = [j for j in range(len(values)) if j != idx]
        tol = max(0.001, 0.0005 * abs(target))
        found = False
        # A total/consolidated row equals the sum of all other presented members regardless of
        # group size; never skip this check for large segment tables.
        if abs(sum(values[j] for j in others) - target) <= tol:
            found = True
        elif len(others) <= 12:
            for size in range(2, min(len(others), 6) + 1):
                for combo in combinations(others, size):
                    if abs(sum(values[j] for j in combo) - target) <= tol:
                        found = True
                        break
                if found:
                    break
        if found:
            flagged.add(idx)
    return flagged


def _iso_date_of(value) -> str | None:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if value is None:
        return None
    text = _iso(value)
    return text[:10] if text else None


def _available_ok(fact: dict, as_of_iso: str | None) -> bool:
    if as_of_iso is None:
        return True
    available = _iso(fact.get("available_at"))
    if available is None:
        return False  # unknown availability is refused for point-in-time queries
    as_of_dt = _iso(as_of_iso)
    return available <= as_of_dt


def summarize_inline_xbrl_facts(
    facts,
    *,
    reporting_currency: str | None = None,
    as_of=None,
    period_end: str | None = None,
    consolidated_revenue_m: float | None = None,
    company_id: str | None = None,
    ticker: str | None = None,
    entity_name: str | None = None,
    retrieved_at=None,
) -> dict:
    """Classify extracted inline XBRL facts generically.

    ``facts`` may be the list from :func:`extract_inline_xbrl_facts` or the
    whole extraction dict. Monetary values are converted to millions only in
    the declared currency; facts in a different declared currency are retained
    in observations but excluded from the reporting-currency ``accounting``
    dict (no invented FX). Conflicting same-period values (beyond rounding
    precision / 0.5%) are rejected with diagnostics, never silently picked.

    Returns accounting observations + an anchor-period ``accounting`` dict,
    ``segment_financials``, ``geography_revenue``, KPI observations,
    diagnostics and (when ``company_id`` is given) ``xbrl_evidence`` records.
    """
    if isinstance(facts, dict):
        fact_list = list(facts.get("facts") or [])
        extraction_diagnostics = dict(facts.get("diagnostics") or {})
        extraction_source = dict(facts.get("source") or {})
    else:
        fact_list = list(facts or [])
        extraction_diagnostics = {}
        extraction_source = {}
    reporting = (str(reporting_currency).upper() if reporting_currency else None)
    as_of_iso = _iso(as_of) if as_of is not None else None
    as_of_date = _iso_date_of(as_of) if as_of is not None else None

    diagnostics: dict = {
        "extraction": extraction_diagnostics,
        "conflicts": [],
        "excluded_foreign_currency": 0,
        "excluded_future_available": 0,
        "excluded_non_numeric": 0,
        "dimensional_accounting_facts": 0,
    }
    accounting_observations: list[dict] = []
    kpi_observations: list[dict] = []
    segment_facts: list[dict] = []
    consolidated_candidates: list[dict] = []

    for fact in fact_list:
        if not isinstance(fact, dict):
            continue
        if not _available_ok(fact, as_of_iso):
            diagnostics["excluded_future_available"] += 1
            continue
        if not fact.get("numeric") or fact.get("value") is None:
            diagnostics["excluded_non_numeric"] += 1
            continue
        norm = _norm_local(fact.get("concept") or fact.get("tag") or "")
        currency = str(fact.get("currency") or "").upper() or None
        period = fact.get("period") or {}
        value = float(fact["value"])
        value_m = None
        if (currency and reporting and currency == reporting) or (currency and not reporting):
            value_m = value / 1_000_000.0
        elif currency and reporting and currency != reporting:
            diagnostics["excluded_foreign_currency"] += 1
        dimensions = list(fact.get("dimensions") or [])
        base_obs = {
            "concept": fact.get("concept"),
            "taxonomy": fact.get("taxonomy"),
            "namespace_uri": fact.get("namespace_uri"),
            "value": value,
            "value_m": value_m,
            "currency": currency,
            "unit": fact.get("unit"),
            "unit_ref": fact.get("unit_ref"),
            "period": period,
            "period_start": period.get("start"),
            "period_end": period.get("end") or period.get("instant"),
            "dimensions": dimensions,
            "locator": fact.get("locator"),
            "fact_id": fact.get("fact_id"),
            "context_ref": fact.get("context_ref"),
            "decimals": fact.get("decimals"),
            "scale": fact.get("scale"),
            "precision_m": _precision_m(fact),
            "source_url": fact.get("source_url") or extraction_source.get("source_url") or "",
            "form": fact.get("form") or extraction_source.get("form"),
            "accession": fact.get("accession") or extraction_source.get("accession"),
            "available_at": fact.get("available_at") or extraction_source.get("available_at"),
            "filing_date": fact.get("filing_date") or extraction_source.get("filing_date"),
        }
        negative_revenue = any(
            token in norm
            for token in (
                "costofrevenue",
                "costofgoodssold",
                "deferredrevenue",
                "unearnedrevenue",
                "revenuepershare",
                "revenuegrowth",
                "revenuepercentage",
                "revenueconcentration",
                "percentageofrevenue",
                "revenuechange",
                "remainingperformance",
                "contractliability",
                "revenuesbys",
                "revenuebys",
            )
        )
        is_revenue = (
            not negative_revenue
            and (
                any(hint in norm for hint in REVENUE_CONCEPT_HINTS)
                or "revenue" in norm
                or norm.endswith("netsales")
                or norm.endswith("salesrevenuenet")
            )
        )
        geo_dims = [d for d in dimensions if any(h in _norm_local(d.get("axis") or "") for h in _GEO_AXIS_HINTS)]
        seg_dims = [d for d in dimensions if any(h in _norm_local(d.get("axis") or "") for h in _SEGMENT_AXIS_HINTS)]
        if is_revenue and not dimensions:
            consolidated_candidates.append(base_obs)
        if is_revenue and (geo_dims or seg_dims) and value_m is not None:
            entry = dict(base_obs)
            entry["geo_dimensions"] = geo_dims
            entry["segment_dimensions"] = seg_dims
            segment_facts.append(entry)
            continue
        key = _classify_accounting(norm, fact)
        kpi = _kpi_kind(norm, fact)
        if key:
            obs = dict(base_obs)
            obs["key"] = key
            obs["dimensional"] = bool(dimensions)
            if dimensions:
                diagnostics["dimensional_accounting_facts"] += 1
            accounting_observations.append(obs)
        if kpi:
            is_monetary_kpi = kpi in {"rpo", "arr", "backlog"} and currency is not None
            kpi_obs = dict(base_obs)
            kpi_obs.update(
                {
                    "key": kpi,
                    "kpi_kind": kpi,
                    "value_m": value_m if is_monetary_kpi else None,
                    "value_display": value_m if is_monetary_kpi else value,
                }
            )
            kpi_observations.append(kpi_obs)

    # Anchor period: explicit, else latest annual-duration flow end, else latest flow end.
    flows = [o for o in accounting_observations if not o["dimensional"] and o["value_m"] is not None and o["key"] in _FLOW_KEYS]
    anchor = period_end
    if not anchor and flows:
        annual_flows = [o for o in flows if (o["period"].get("days") or 0) >= 300]
        pool = annual_flows or flows
        ends = [o["period_end"] for o in pool if o["period_end"]]
        if as_of_date:
            eligible_ends = [e for e in ends if e <= as_of_date]
            ends = eligible_ends or ends
        anchor = max(ends) if ends else None
    if not anchor:
        instant_ends = [o["period_end"] for o in accounting_observations if o["period_end"]]
        anchor = max(instant_ends) if instant_ends else None

    # Group undimensional monetary accounting observations; reject conflicts.
    groups: dict[tuple, list[dict]] = {}
    for obs in accounting_observations:
        if obs["dimensional"] or obs["value_m"] is None:
            continue
        group_key = (obs["key"], obs.get("period_start"), obs.get("period_end"), obs.get("currency"))
        groups.setdefault(group_key, []).append(obs)

    def _group_days(items: list[dict]) -> int:
        days = [int((item.get("period") or {}).get("days") or 0) for item in items]
        return max(days) if days else 0

    # For flows ending on the anchor date, 10-K filings can tag both annual and Q4 durations.
    # Select the longest duration per key as the anchor observation so a 3-month Q4 value can never
    # silently overwrite the annual flow.
    anchor_flow_groups: dict[str, tuple] = {}
    for gkey, items in groups.items():
        key, _start, end, _currency = gkey
        if end == anchor and key in _FLOW_KEYS:
            current = anchor_flow_groups.get(key)
            if current is None or _group_days(items) > _group_days(groups[current]):
                anchor_flow_groups[key] = gkey
    all_periods_days: dict[tuple[str, str], int] = {}
    accounting: dict[str, float] = {}
    accounting_detail: dict[str, dict] = {}
    accounting_all_periods: dict[str, dict[str, float]] = {}
    for (key, _start, end, _currency), items in sorted(groups.items(), key=lambda kv: (str(kv[0][2]), kv[0][0], -_group_days(kv[1]))):
        values = [float(i["value_m"]) for i in items]
        precisions = [float(i["precision_m"] or 0.0) for i in items]
        spread = max(values) - min(values)
        tolerance = max(0.001, 0.005 * max(abs(v) for v in values), sum(precisions))
        is_anchor_flow = key in _FLOW_KEYS and anchor_flow_groups.get(key) == (key, _start, end, _currency)
        is_anchor_instant = end == anchor and key in _INSTANT_KEYS
        if spread > tolerance:
            diagnostics["conflicts"].append(
                {
                    "key": key,
                    "period_end": end,
                    "period_start": _start,
                    "currency": _currency,
                    "values_m": values,
                    "concepts": [i["concept"] for i in items],
                    "reason": "conflicting same-period values; rejected rather than silently picked",
                }
            )
            for item in items:
                item["conflict"] = True
            continue
        chosen = min(items, key=lambda i: (i["precision_m"] if i["precision_m"] is not None else 1e18, str(i.get("locator") or "")))
        for item in items:
            item["chosen"] = item is chosen
            item["group_values_m"] = values
        group_days = _group_days(items)
        previous_days = all_periods_days.get((key, str(end)), -1)
        if key in _FLOW_KEYS:
            if group_days >= previous_days:
                accounting_all_periods.setdefault(key, {})[str(end)] = float(chosen["value_m"])
                all_periods_days[(key, str(end))] = group_days
        else:
            accounting_all_periods.setdefault(key, {})[str(end)] = float(chosen["value_m"])
        if is_anchor_flow or is_anchor_instant:
            accounting[key] = float(chosen["value_m"])
            accounting_detail[key] = {
                "concept": chosen["concept"],
                "value_m": float(chosen["value_m"]),
                "currency": chosen.get("currency"),
                "period": chosen.get("period"),
                "period_end": chosen.get("period_end"),
                "locator": chosen.get("locator"),
                "source_url": chosen.get("source_url"),
                "available_at": chosen.get("available_at"),
                "form": chosen.get("form"),
                "accession": chosen.get("accession"),
                "values_m": values,
            }
    # Alias: content assets net/noncurrent are the same balance when only one is tagged.
    if "content_assets_noncurrent" in accounting and "content_assets" not in accounting:
        accounting["content_assets"] = accounting["content_assets_noncurrent"]
    if "content_assets_net" in accounting and "content_assets" not in accounting:
        accounting["content_assets"] = accounting["content_assets_net"]
    if (
        "content_liabilities" not in accounting
        and "content_liabilities_current" in accounting
        and "content_liabilities_noncurrent" in accounting
    ):
        accounting["content_liabilities"] = accounting["content_liabilities_current"] + accounting["content_liabilities_noncurrent"]
        accounting_detail["content_liabilities"] = {"derived": "current + noncurrent", "value_m": accounting["content_liabilities"]}

    # Consolidated revenue reference per period (undimensional, most precise), keyed by (start, end).
    consolidated_by_period: dict[tuple, float] = {}
    consolidated_by_end: dict[str, float] = {}
    if consolidated_revenue_m is not None and anchor:
        consolidated_by_end[str(anchor)] = float(consolidated_revenue_m)
    for cand in consolidated_candidates:
        end = cand.get("period_end")
        if not end or cand.get("value_m") is None:
            continue
        pkey = (cand.get("period_start"), str(end))
        if pkey not in consolidated_by_period:
            consolidated_by_period[pkey] = float(cand["value_m"])
        consolidated_by_end.setdefault(str(end), float(cand["value_m"]))

    # Segment / geography groups.
    def build_groups(kind_filter: str) -> list[dict]:
        grouped: dict[tuple, list[dict]] = {}
        for entry in segment_facts:
            if kind_filter == "geography" and not entry.get("geo_dimensions"):
                continue
            if kind_filter == "segment" and (entry.get("geo_dimensions") or not entry.get("segment_dimensions")):
                continue
            focus_pool = entry["geo_dimensions"] if kind_filter == "geography" else entry["segment_dimensions"]
            # One focus axis per group; every other dimension stays in the group key.
            def _focus_priority(dim: dict) -> int:
                axis_norm = _norm_local(dim.get("axis") or "")
                for rank, hint in enumerate(_GEO_AXIS_HINTS if kind_filter == "geography" else _SEGMENT_AXIS_HINTS):
                    if hint in axis_norm:
                        return rank
                return 99

            focus_dim = min(focus_pool, key=_focus_priority) if focus_pool else {}
            axis = focus_dim.get("axis") if focus_dim else None
            member = focus_dim.get("member") if focus_dim else None
            other_dims = tuple(
                sorted(
                    (str(d.get("axis") or ""), str(d.get("member") or ""))
                    for d in entry.get("dimensions") or []
                    if d is not focus_dim
                    and not (str(d.get("axis") or "") == str(axis) and str(d.get("member") or "") == str(member))
                )
            )
            gkey = (
                kind_filter,
                entry.get("concept"),
                entry.get("period_start"),
                entry.get("period_end"),
                entry.get("currency"),
                str(axis),
                other_dims,
            )
            grouped.setdefault(gkey, []).append({**entry, "_axis": axis, "_member": member})
        groups_out: list[dict] = []
        for gkey, items in sorted(grouped.items(), key=lambda kv: (str(kv[0][3]), str(kv[0][5]), str(kv[0][6]))):
            kind_filter2, concept, pstart, pend, currency, axis, other_dims = gkey
            # Group by member: identical repeated values dedupe; conflicting same-member values are
            # rejected explicitly instead of becoming duplicate leaves that double-count.
            by_member: dict[str, list[dict]] = {}
            for item in items:
                by_member.setdefault(str(item.get("_member") or ""), []).append(item)
            members: list[dict] = []
            for member_key, member_items in by_member.items():
                vals = [float(entry["value_m"]) for entry in member_items]
                spread = max(vals) - min(vals)
                tol = max(0.001, 0.005 * max(abs(v) for v in vals))
                if spread > tol:
                    diagnostics["conflicts"].append(
                        {
                            "member": member_key,
                            "concept": concept,
                            "period_end": pend,
                            "values_m": vals,
                            "concepts": [entry.get("concept") for entry in member_items],
                            "reason": "conflicting same-member values; rejected rather than silently picked",
                        }
                    )
                    continue
                chosen = min(
                    member_items,
                    key=lambda entry: (
                        entry.get("precision_m") if entry.get("precision_m") is not None else 1e18,
                        str(entry.get("locator") or ""),
                    ),
                )
                members.append(
                    {
                        "axis": chosen.get("_axis"),
                        "member": chosen.get("_member"),
                        "member_name": _member_name(str(chosen.get("_member") or "")),
                        "value_m": float(chosen["value_m"]),
                        "value": float(chosen["value"]),
                        "currency": currency,
                        "concept": chosen.get("concept"),
                        "dimensions": chosen.get("dimensions"),
                        "locator": chosen.get("locator"),
                        "possible_subtotal": False,
                    }
                )
            subtotal_idx = _possible_subtotals(members)
            for i in subtotal_idx:
                members[i]["possible_subtotal"] = True
            leaf_sum = sum(m["value_m"] for i, m in enumerate(members) if i not in subtotal_idx)
            ref = consolidated_by_period.get((pstart, str(pend))) if pend else None
            if ref is None and pend and not pstart:
                ref = consolidated_by_end.get(str(pend))
            if ref is None and consolidated_revenue_m is not None and anchor and str(pend) == str(anchor):
                ref = float(consolidated_revenue_m)
            if ref is None:
                status = "no_consolidated_reference"
                diff = None
                rel = None
            else:
                diff = leaf_sum - float(ref)
                rel = (diff / abs(float(ref))) if ref else None
                status = "reconciled" if ref and abs(diff) <= max(0.001, 0.02 * abs(float(ref))) else "not_reconciled"
            groups_out.append(
                {
                    "kind": kind_filter2,
                    "axis": axis,
                    "concept": concept,
                    "period": {"start": pstart, "end": pend, "instant": pend},
                    "period_start": pstart,
                    "period_end": pend,
                    "currency": currency,
                    "other_dimensions": [{"axis": a, "member": m} for a, m in other_dims],
                    "members": members,
                    "sum_leaf_members_m": leaf_sum if members else None,
                    "sum_presented_members_m": sum(m["value_m"] for m in members) if members else None,
                    "consolidated_revenue_m": float(ref) if ref is not None else None,
                    "reconciliation": {
                        "status": status,
                        "difference_m": diff,
                        "relative_difference": rel,
                        "possible_subtotals_excluded": [members[i]["member"] for i in sorted(subtotal_idx)],
                    },
                    "source_url": items[0].get("source_url") if items else "",
                    "available_at": items[0].get("available_at") if items else None,
                    "form": items[0].get("form") if items else None,
                    "accession": items[0].get("accession") if items else None,
                }
            )
        return groups_out

    segment_financials_all = build_groups("segment")
    geography_all = build_groups("geography")
    if anchor:
        segment_financials = [g for g in segment_financials_all if str(g.get("period_end")) == str(anchor)]
        geography_revenue = [g for g in geography_all if str(g.get("period_end")) == str(anchor)]
        if segment_financials_all and not segment_financials:
            diagnostics["segment_period_misaligned"] = True
        if geography_all and not geography_revenue:
            diagnostics["geography_period_misaligned"] = True
    else:
        segment_financials = segment_financials_all
        geography_revenue = geography_all

    kpi_anchor = [o for o in kpi_observations if str(o.get("period_end")) == str(anchor)] if anchor else kpi_observations

    xbrl_evidence: list[dict] = []
    if company_id:
        xbrl_evidence = _build_evidence(
            accounting_detail=accounting_detail,
            accounting=accounting,
            segment_financials=segment_financials,
            geography_revenue=geography_revenue,
            kpi_anchor=kpi_anchor,
            company_id=str(company_id).lower(),
            ticker=ticker,
            entity_name=entity_name,
            as_of_iso=as_of_iso,
            retrieved_at=_iso(retrieved_at) if retrieved_at else "",
            reporting_currency=reporting,
        )

    diagnostics.update(
        {
            "anchor_period_end": anchor,
            "accounting_observations": len(accounting_observations),
            "accounting_keys": sorted(accounting.keys()),
            "segment_groups": len(segment_financials_all),
            "geography_groups": len(geography_all),
            "kpi_observations": len(kpi_observations),
            "evidence_records": len(xbrl_evidence),
        }
    )
    return {
        "reporting_currency": reporting,
        "as_of": as_of_iso,
        "anchor_period_end": anchor,
        "accounting": accounting,
        "accounting_detail": accounting_detail,
        "accounting_all_periods": accounting_all_periods,
        "accounting_observations": accounting_observations,
        "segment_financials": segment_financials,
        "geography_revenue": geography_revenue,
        "segment_financials_all_periods": segment_financials_all,
        "geography_revenue_all_periods": geography_all,
        "operating_kpi_observations": kpi_observations,
        "operating_kpi_anchor": kpi_anchor,
        "xbrl_evidence": xbrl_evidence,
        "diagnostics": diagnostics,
        "source": extraction_source,
    }


def _evidence_id(ticker_label: str, discriminator: str) -> str:
    digest = hashlib.sha256(discriminator.encode("utf-8")).hexdigest()[:8].upper()
    slug = re.sub(r"[^A-Za-z0-9]+", "_", discriminator)[:60].strip("_").upper()
    return f"XBRL_{ticker_label}_{slug}_{digest}"


def _build_evidence(
    *,
    accounting_detail: dict,
    accounting: dict,
    segment_financials: list[dict],
    geography_revenue: list[dict],
    kpi_anchor: list[dict],
    company_id: str,
    ticker: str | None,
    entity_name: str | None,
    as_of_iso: str | None,
    retrieved_at: str,
    reporting_currency: str | None,
) -> list[dict]:
    label = re.sub(r"[^A-Za-z0-9]+", "", str(ticker or company_id).upper()) or "CO"
    records: list[dict] = []
    seen_discriminators: set[str] = set()

    def add(*, key: str, concept: str | None, value_m, currency, period_start, period_end, locator, source_url, available_at, form, accession, dimensions, extra_text=""):
        if value_m is None or not _available_ok({"available_at": available_at}, as_of_iso):
            return
        discriminator = f"{key}|{concept}|{period_start}|{period_end}|{value_m}|{locator}"
        if discriminator in seen_discriminators:
            return
        seen_discriminators.add(discriminator)
        period_text = ""
        if period_start and period_end:
            period_text = f" for period {period_start} to {period_end}"
        elif period_end:
            period_text = f" at {period_end}"
        dims_text = ""
        if dimensions:
            dims_text = " [" + "; ".join(f"{d.get('axis')}={d.get('member')}" for d in dimensions) + "]"
        text = (
            f"{ticker or company_id} {key} ({concept}) = {float(value_m):,.3f} {currency or reporting_currency or ''} million{period_text}{dims_text}"
            f"{extra_text} from {form or 'filing'} {accession or ''} {source_url or ''}."
        ).strip()
        records.append(
            {
                "evidence_id": _evidence_id(label, discriminator),
                "company_id": company_id,
                "kind": "filing_fact",
                "provider": "SEC EDGAR inline XBRL",
                "publisher": f"SEC EDGAR / {entity_name or ticker or company_id}",
                "source_url": source_url or "",
                "locator": locator or "",
                "available_at": available_at or "",
                "retrieved_at": retrieved_at or "",
                "digest": hashlib.sha256(discriminator.encode("utf-8")).hexdigest(),
                "rights": "SEC public filing facts; cached",
                "text": text,
                "metadata": {
                    "numeric_use_allowed": True,
                    "metric": key,
                    "concept": concept,
                    "period_start": period_start,
                    "period_end": period_end,
                    "value_m": float(value_m),
                    "currency": currency,
                    "dimensions": dimensions or [],
                    "form": form,
                    "accession": accession,
                    "source_url": source_url or "",
                    "available_at": available_at or "",
                    "provenance": {
                        "locator": locator or "",
                        "source_url": source_url or "",
                        "form": form,
                        "accession": accession,
                        "available_at": available_at or "",
                        "extraction": "inline_xbrl",
                    },
                },
            }
        )

    for key in sorted(accounting_detail.keys()):
        detail = accounting_detail[key]
        if detail.get("derived"):
            continue
        add(
            key=key,
            concept=detail.get("concept"),
            value_m=detail.get("value_m"),
            currency=detail.get("currency") or reporting_currency,
            period_start=(detail.get("period") or {}).get("start"),
            period_end=detail.get("period_end"),
            locator=detail.get("locator"),
            source_url=detail.get("source_url"),
            available_at=detail.get("available_at"),
            form=detail.get("form"),
            accession=detail.get("accession"),
            dimensions=[],
            extra_text=(
                f" RPO of {(detail.get('currency') or reporting_currency or 'USD')} {float(detail['value_m']):,.3f} million"
                if key == "rpo" and detail.get("value_m") is not None
                else ""
            ),
        )
    for group in list(segment_financials) + list(geography_revenue):
        group_kind = group.get("kind")
        for member in group.get("members") or []:
            if member.get("possible_subtotal"):
                continue
            axis_local = str(member.get("axis") or "").split(":")[-1]
            extra = ""
            add(
                key=f"{group_kind}_revenue",
                concept=member.get("concept"),
                value_m=member.get("value_m"),
                currency=group.get("currency") or reporting_currency,
                period_start=group.get("period_start"),
                period_end=group.get("period_end"),
                locator=member.get("locator"),
                source_url=group.get("source_url"),
                available_at=group.get("available_at"),
                form=group.get("form"),
                accession=group.get("accession"),
                dimensions=member.get("dimensions") or [],
                extra_text=f" {axis_local} member {member.get('member_name')} ({member.get('member')}){extra}",
            )
    seen_kpi = set()
    for obs in kpi_anchor:
        kpi = obs.get("kpi_kind")
        dedup = (kpi, obs.get("concept"), obs.get("period_end"), obs.get("value_m") or obs.get("value"))
        if dedup in seen_kpi:
            continue
        seen_kpi.add(dedup)
        if obs.get("value_m") is not None:
            extra = ""
            if kpi == "rpo":
                extra = f" RPO of USD {float(obs['value_m']):,.3f} million"
            add(
                key=str(kpi),
                concept=obs.get("concept"),
                value_m=obs.get("value_m"),
                currency=obs.get("currency") or reporting_currency,
                period_start=obs.get("period_start"),
                period_end=obs.get("period_end"),
                locator=obs.get("locator"),
                source_url=obs.get("source_url"),
                available_at=obs.get("available_at"),
                form=obs.get("form"),
                accession=obs.get("accession"),
                dimensions=obs.get("dimensions") or [],
                extra_text=extra,
            )
        elif kpi in {"subscribers", "members", "customers", "volume", "production_volume"} and obs.get("value") is not None:
            raw_value = float(obs["value"])
            word = "subscribers" if kpi == "subscribers" else "members" if kpi == "members" else kpi.replace("_", " ")
            text_value = raw_value
            record_key = str(kpi)
            discriminator = f"{record_key}|{obs.get('concept')}|{obs.get('period_end')}|{raw_value}|{obs.get('locator')}"
            text = f"{ticker or company_id} {record_key} ({obs.get('concept')}) = {raw_value:,.0f} {word} at {obs.get('period_end')} from {obs.get('source_url') or ''}."
            if kpi == "subscribers":
                text = f"{ticker or company_id} subscribers of {raw_value:,.0f} at {obs.get('period_end')} ({obs.get('concept')})."
            records.append(
                {
                    "evidence_id": _evidence_id(label, discriminator),
                    "company_id": company_id,
                    "kind": "filing_fact",
                    "provider": "SEC EDGAR inline XBRL",
                    "publisher": f"SEC EDGAR / {entity_name or ticker or company_id}",
                    "source_url": obs.get("source_url") or "",
                    "locator": obs.get("locator") or "",
                    "available_at": obs.get("available_at") or "",
                    "retrieved_at": retrieved_at or "",
                    "digest": hashlib.sha256(discriminator.encode("utf-8")).hexdigest(),
                    "rights": "SEC public filing facts; cached",
                    "text": text,
                    "metadata": {
                        "numeric_use_allowed": True,
                        "metric": record_key,
                        "concept": obs.get("concept"),
                        "period_start": obs.get("period_start"),
                        "period_end": obs.get("period_end"),
                        "value": text_value,
                        "unit": obs.get("unit"),
                        "currency": obs.get("currency"),
                        "dimensions": obs.get("dimensions") or [],
                        "form": obs.get("form"),
                        "accession": obs.get("accession"),
                        "provenance": {"locator": obs.get("locator") or "", "extraction": "inline_xbrl"},
                    },
                }
            )
    # Cap is applied by the caller in financials; keep deterministic order here.
    return records
