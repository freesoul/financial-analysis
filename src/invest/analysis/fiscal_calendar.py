"""Generic disclosed 52/53-week fiscal-calendar extraction and comparable growth.

Pure, deterministic, offline helpers. A fiscal-calendar disclosure is only
reported when filing/earnings-release text actually states a 52-week year, a
53-week year, a 53rd week, or an additional/extra fiscal week; amounts,
currencies, quarters and fiscal-year labels always come from the disclosed
text itself. Nothing here is issuer-, ticker- or amount-specific.

Reported figures are never rewritten. :func:`reported_and_comparable_growth`
returns the reported fiscal-period growth and, alongside it, a comparable
52-week growth that strips only the *disclosed* extra-week revenue
contribution from the 53-week period numerator::

    comparable = (period_revenue - extra_week_revenue) / base_revenue - 1

When the extra-week amount (or calendar) is not disclosed, the comparable
growth is ``None`` rather than fabricated.
"""
# pylint: disable=too-many-lines

from __future__ import annotations

import html
import itertools
import re
from copy import deepcopy

from ..resources import data_json

__all__ = [
    "calendar_for_period",
    "comparable_growth",
    "dedupe_fiscal_calendars",
    "extract_fiscal_calendar",
    "extract_fiscal_calendars",
    "extract_fiscal_calendars_from_records",
    "history_calendar_metadata",
    "reported_and_comparable_growth",
]

_CURRENCY_SYMBOL_MAP = {"$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY"}
_ISO_CURRENCIES = ("USD", "EUR", "GBP", "CAD", "AUD", "JPY", "CHF", "NZD", "HKD", "SGD", "INR", "CNY", "SEK", "NOK", "DKK")
_FISCAL_CALENDAR_RULES = data_json("analysis/fiscal_calendar_rules.json")
_SCALE_TO_MILLIONS = _FISCAL_CALENDAR_RULES["scale_to_millions"]
_GENERIC_WEEK_RE = re.compile(r"\b52\s*/\s*53\s*[- ]\s*weeks?\b", re.IGNORECASE)
_WEEK_COUNT_RE = re.compile(r"\b(52|53)\s*[- ]\s*weeks?\b", re.IGNORECASE)
_ORDINAL_WEEK_RE = re.compile(r"\b(53)(?:st|nd|rd|th)\s+week\b", re.IGNORECASE)
_ADDITIONAL_WEEK_RE = re.compile(r"\b(?:additional|extra)\s+(?:fiscal\s+)?week\b|\bweek\s+(?:added|inserted)\b", re.IGNORECASE)
_WEEK_KEYWORD_RE = re.compile(r"additional|extra|53(?:rd|st|nd|th)?\s*[- ]?\s*week|53-week|52-week", re.IGNORECASE)
_BASELINE_52_RE = re.compile(r"typical|normal|usual|standard|compared\s+to|versus|against\s+a|than\s+a", re.IGNORECASE)
_APPROX_RE = re.compile(r"approximately|approx\.?|about|around|nearly|roughly|~|estimated|estimate|expects?|expected", re.IGNORECASE)
_ISO_ALT = "|".join(_ISO_CURRENCIES)
_MONEY_RE = re.compile(
    r"(?P<approx>approximately|approx\.?|about|around|nearly|roughly|~)?\s*"
    r"(?P<cur>US\$|NT\$|" + _ISO_ALT + r"|\$|€|£|¥)?\s*"
    r"(?P<num>\d[\d,]*(?:\.\d+)?)\s*"
    r"(?P<scale>billion|million|thousand|bn|mn|m|b|k)?\b",
    re.IGNORECASE,
)
_QUARTER_WORDS = {"first": 1, "second": 2, "third": 3, "fourth": 4}
_YEAR_PATTERNS = (
    re.compile(r"\bFY\s?(\d{4})\b", re.IGNORECASE),
    re.compile(r"\bfiscal\s+year\s+(\d{4})\b", re.IGNORECASE),
    re.compile(r"\bfiscal\s+Q[1-4]\s+(\d{4})\b", re.IGNORECASE),
    re.compile(r"\bfiscal\s+(\d{4})\b", re.IGNORECASE),
    re.compile(r"\bQ[1-4]\s+(?:FY\s?)?(\d{4})\b", re.IGNORECASE),
    re.compile(r"\b(?:in|for)\s+((?:19|20)\d{2})\b", re.IGNORECASE),
)


def _normalise_text(text) -> str:
    raw = text.decode("utf-8", errors="replace") if isinstance(text, bytes) else str(text or "")
    raw = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"<[^>]+>", " ", raw)
    raw = html.unescape(raw).replace("\xa0", " ")
    return re.sub(r"\s+", " ", raw).strip()


def _sentence_spans(text: str) -> list[tuple[int, int, str]]:
    spans: list[tuple[int, int, str]] = []
    start = 0
    for match in re.finditer(r"[.!?]+(?=\s|$)", text):
        end = match.end()
        sentence = text[start:end].strip()
        if sentence:
            lead = len(text[start:end]) - len(text[start:end].lstrip())
            spans.append((start + lead, end, sentence))
        start = end
    tail = text[start:].strip()
    if tail:
        lead = len(text[start:]) - len(text[start:].lstrip())
        spans.append((start + lead, len(text), tail))
    return spans


def _sentence_index(spans: list[tuple[int, int, str]], pos: int) -> int:
    for index, (start, end, _sentence) in enumerate(spans):
        if start <= pos < end:
            return index
    return max(0, min(len(spans) - 1, sum(1 for start, _e, _s in spans if start <= pos) - 1)) if spans else 0


def _fiscal_year_in(text: str) -> int | None:
    for pattern in _YEAR_PATTERNS[:5]:
        match = pattern.search(text)
        if match:
            return int(match.group(1))
    short = re.search(r"\bFY\s?(\d{2})\b(?!\d)", text)
    if short:
        return 2000 + int(short.group(1))
    match = _YEAR_PATTERNS[5].search(text)
    return int(match.group(1)) if match else None


def _quarter_in_sentence(sentence: str) -> str | None:
    match = re.search(r"\bQ([1-4])\b", sentence, re.IGNORECASE)
    if match:
        return f"Q{match.group(1)}"
    match = re.search(r"\b(first|second|third|fourth)\s+quarter\b", sentence, re.IGNORECASE)
    if match:
        return f"Q{_QUARTER_WORDS[match.group(1).lower()]}"
    return None


def _find_quarter(context: str) -> str | None:
    patterns = (
        r"(?:additional|extra|53rd|53-week|53\s*[- ]\s*week)[^.]{0,180}?\bQ([1-4])\b",
        r"\bQ([1-4])\b[^.]{0,140}?(?:additional|extra|53rd)\s+(?:fiscal\s+)?week",
        r"(?:additional|extra|53rd)\s+(?:fiscal\s+)?week[^.]{0,140}?\b(first|second|third|fourth)\s+quarter\b",
        r"\b(first|second|third|fourth)\s+quarter\b[^.]{0,140}?(?:additional|extra|53rd)\s+(?:fiscal\s+)?week",
        r"(?:occurring|falls?|falling|in|during|to)\s+(?:the\s+)?Q([1-4])\b",
        r"(?:occurring|falls?|falling)\s+in\s+(?:the\s+)?(first|second|third|fourth)\s+quarter\b",
    )
    for pattern in patterns:
        match = re.search(pattern, context, re.IGNORECASE)
        if match:
            token = match.group(1).lower()
            return f"Q{_QUARTER_WORDS[token]}" if token in _QUARTER_WORDS else f"Q{token}"
    return None


def _currency_for(symbol: str | None) -> str | None:
    if not symbol:
        return None
    token = symbol.strip()
    if token.upper() in _ISO_CURRENCIES:
        return token.upper()
    if token == "US$":
        return "USD"
    if token == "NT$":
        return "TWD"
    return _CURRENCY_SYMBOL_MAP.get(token)


def _money_candidates(context: str) -> list[dict]:
    candidates: list[dict] = []
    for match in _MONEY_RE.finditer(context):
        number_raw = (match.group("num") or "").replace(",", "")
        try:
            value = float(number_raw)
        except ValueError:
            continue
        currency = _currency_for(match.group("cur"))
        scale_word = (match.group("scale") or "").strip().lower()
        has_currency = match.group("cur") is not None
        has_scale = bool(scale_word)
        if not (has_currency or has_scale):
            continue
        if not has_scale and re.fullmatch(r"(?:19|20)\d{2}", number_raw):
            continue
        if has_scale and scale_word in {"m", "b", "k"} and not has_currency and value >= 1900 and value <= 2099:
            continue
        scale = _SCALE_TO_MILLIONS.get(scale_word, 1.0)
        approximate = bool(match.group("approx")) or bool(_APPROX_RE.search(context[max(0, match.start() - 40) : match.start()]))
        candidates.append(
            {
                "value_m": value * scale,
                "value": value,
                "scale": scale_word or None,
                "currency": currency,
                "approximate": approximate,
                "start": match.start(),
                "end": match.end(),
                "text": match.group(0).strip(),
            }
        )
    return candidates


def _range_money_candidate(context: str, amounts: list[dict]) -> dict | None:
    for first, second in itertools.pairwise(amounts):
        between = context[first["end"] : second["start"]]
        if re.fullmatch(r"\s*(?:to|[-\u2013\u2014])\s*", between) and _WEEK_KEYWORD_RE.search(context[max(0, first["start"] - 120) : second["end"] + 160]):
            merged = dict(first)
            merged["value_m"] = (first["value_m"] + second["value_m"]) / 2.0
            merged["value"] = (first["value"] + second["value"]) / 2.0
            merged["end"] = second["end"]
            merged["text"] = f"{first['text']} to {second['text']}"
            merged["is_range_midpoint"] = True
            merged["currency"] = merged.get("currency") or second.get("currency")
            return merged
    return None


def _best_amount(context: str, mention_positions: list[int]) -> dict | None:
    amounts = _money_candidates(context)
    if not amounts:
        return None
    scored: list[tuple[tuple[int, int, int], dict]] = []
    for amount in amounts:
        keyword_near = bool(_WEEK_KEYWORD_RE.search(context[max(0, amount["start"] - 160) : amount["end"] + 200]))
        contribute_near = bool(re.search(r"contribut|from the|add|increas", context[max(0, amount["start"] - 120) : amount["end"] + 160], re.IGNORECASE))
        distance = min((abs(amount["start"] - pos) for pos in mention_positions), default=10_000)
        score = (0 if keyword_near else 1, 0 if contribute_near else 1, distance)
        scored.append((score, amount))
    scored.sort(key=lambda item: item[0])
    (_near, _contribute, distance), best = scored[0]
    if distance > 320 and not re.search(r"additional|extra|53rd", context[max(0, best["start"] - 200) : best["end"] + 200], re.IGNORECASE):
        return None
    ranged = _range_money_candidate(context, sorted([a for _s, a in scored], key=lambda a: a["start"]))
    if ranged is not None and abs(ranged["start"] - best["start"]) <= 4:
        return ranged
    return best


def dedupe_fiscal_calendars(calendars: list[dict] | None) -> list[dict]:
    """Dedupe disclosures by fiscal year/weeks/quarter/amount, preferring richer records."""
    out: list[dict] = []
    index: dict[tuple, int] = {}
    for calendar in calendars or []:
        if not isinstance(calendar, dict):
            continue
        entry = deepcopy(calendar)
        label = entry.get("fiscal_year_label") or (f"FY{entry['fiscal_year']}" if entry.get("fiscal_year") else None)
        if label and not entry.get("fiscal_year_label"):
            entry["fiscal_year_label"] = label
            entry.setdefault("period", label)
        key = (label, entry.get("weeks"), entry.get("additional_week_quarter"))
        if key in index:
            existing = out[index[key]]
            richer = (entry.get("extra_week_revenue_m") is not None, len(str(entry.get("evidence_quote") or "")))
            current = (existing.get("extra_week_revenue_m") is not None, len(str(existing.get("evidence_quote") or "")))
            if richer > current:
                out[index[key]] = entry
            continue
        index[key] = len(out)
        out.append(entry)
    return out


def extract_fiscal_calendars(text, *, source_evidence_id: str | None = None, source_url: str | None = None, locator: str | None = None) -> list[dict]:
    """Extract every disclosed 52/53-week fiscal calendar from one text (``[]`` when none)."""
    normalised = _normalise_text(text)
    if not normalised:
        return []
    spans = _sentence_spans(normalised)
    sentences = [sentence for _s, _e, sentence in spans]
    generic_spans = [(m.start(), m.end()) for m in _GENERIC_WEEK_RE.finditer(normalised)]

    mentions: list[dict] = []
    for match in _WEEK_COUNT_RE.finditer(normalised):
        if any(start <= match.start() < end for start, end in generic_spans):
            continue
        weeks = int(match.group(1))
        sentence_idx = _sentence_index(spans, match.start())
        sentence = sentences[sentence_idx] if sentences else ""
        offset_in_sentence = match.start() - spans[sentence_idx][0] if spans else 0
        baseline = weeks == 52 and bool(_BASELINE_52_RE.search(sentence[max(0, offset_in_sentence - 60) : offset_in_sentence]))
        mentions.append({"kind": "count", "weeks": weeks, "pos": match.start(), "sentence_idx": sentence_idx, "baseline": baseline, "explicit": True})
    for match in _ORDINAL_WEEK_RE.finditer(normalised):
        if any(start <= match.start() < end for start, end in generic_spans):
            continue
        mentions.append({"kind": "ordinal", "weeks": 53, "pos": match.start(), "sentence_idx": _sentence_index(spans, match.start()), "baseline": False, "explicit": True})
    for match in _ADDITIONAL_WEEK_RE.finditer(normalised):
        mentions.append({"kind": "additional", "weeks": 53, "pos": match.start(), "sentence_idx": _sentence_index(spans, match.start()), "baseline": False, "explicit": False})
    if not mentions:
        return []

    groups: dict[int | None, list[dict]] = {}
    for mention in mentions:
        idx = mention["sentence_idx"]
        year = None
        for probe in (sentences[idx] if idx < len(sentences) else "", sentences[idx - 1] if idx > 0 else "", sentences[idx + 1] if idx + 1 < len(sentences) else ""):
            year = _fiscal_year_in(probe)
            if year is not None:
                break
        mention["fiscal_year"] = year
        if mention["baseline"] and mention["kind"] == "count":
            # "compared to a typical 52-week fiscal year" describes the baseline,
            # not the named fiscal year; it never creates a 52-week candidate.
            continue
        groups.setdefault(year, []).append(mention)
    if not groups:
        return []

    calendars: list[dict] = []
    for fiscal_year, group in sorted(groups.items(), key=lambda item: (item[0] is None, item[0] or 0)):
        explicit_weeks = [m["weeks"] for m in group if m.get("explicit")]
        weeks = 53 if 53 in explicit_weeks else explicit_weeks[0] if explicit_weeks else 53
        if explicit_weeks and weeks not in explicit_weeks:
            weeks = explicit_weeks[0]
        sentence_idxs = sorted({m["sentence_idx"] for m in group})
        context_spans: list[int] = []
        for idx in sentence_idxs:
            context_spans.extend(i for i in (idx - 1, idx, idx + 1) if 0 <= i < len(sentences))
        context = " ".join(sentences[i] for i in sorted(set(context_spans)))
        mention_positions: list[int] = []
        cursor = 0
        for sentence_text in (sentences[i] for i in sorted(set(context_spans))):
            found = context.find(sentence_text, cursor)
            if found >= 0:
                mention_positions.extend(found + km.start() for km in _WEEK_KEYWORD_RE.finditer(sentence_text))
                cursor = found + len(sentence_text)
        if not mention_positions:
            mention_positions = [m["pos"] for m in group]
        quarter = _find_quarter(context)
        if quarter is None and weeks == 53:
            for idx in sentence_idxs:
                quarter = _quarter_in_sentence(sentences[idx]) if idx < len(sentences) else None
                if quarter:
                    break
        amount = _best_amount(context, mention_positions) if weeks == 53 else None
        evidence_sentences: list[str] = []
        for idx in sentence_idxs:
            if 0 <= idx < len(sentences) and sentences[idx] not in evidence_sentences:
                evidence_sentences.append(sentences[idx])
        if amount is not None:
            for idx in sentence_idxs:
                for probe in (idx - 1, idx + 1):
                    if 0 <= probe < len(sentences) and amount["text"].split()[0] in sentences[probe] and sentences[probe] not in evidence_sentences:
                        evidence_sentences.append(sentences[probe])
        evidence_quote = " ".join(evidence_sentences)[:700] or None
        if amount is not None and evidence_quote and amount["text"] not in evidence_quote:
            amount_sentence = next((s for s in sentences if amount["text"].split()[-1] in s and _WEEK_KEYWORD_RE.search(s)), None)
            if amount_sentence and amount_sentence not in evidence_quote:
                evidence_quote = f"{evidence_quote} {amount_sentence}"[:700]
        full_year_near_amount = bool(amount) and bool(re.search(r"full[- ]year", context[max(0, amount["start"] - 80) : amount["end"] + 160], re.IGNORECASE))
        limitations: list[str] = []
        if not any(m.get("explicit") for m in group):
            limitations.append("week count inferred as 53 from an additional/extra-week disclosure; no explicit 53-week count was stated for this fiscal year")
        if weeks == 53 and amount is None:
            limitations.append("53-week fiscal year disclosed but no extra-week revenue amount was disclosed; comparable 52-week growth is not fabricated")
        if amount is not None and amount.get("is_range_midpoint"):
            limitations.append("extra-week revenue disclosed as a range; the midpoint is used for the comparable calculation and the range is retained in the evidence quote")
        if quarter is None and weeks == 53:
            limitations.append("the quarter containing the additional week was not disclosed in the extracted text")
        if fiscal_year is None:
            limitations.append("no fiscal-year label was disclosed adjacent to the week-count statement; the fiscal year is left unknown rather than guessed")
        currency = amount.get("currency") if amount else None
        extra_m = amount.get("value_m") if amount else None
        calendars.append(
            {
                "fiscal_year": fiscal_year,
                "fiscal_year_label": f"FY{fiscal_year}" if fiscal_year else None,
                "period": f"FY{fiscal_year}" if fiscal_year else None,
                "weeks": weeks,
                "is_53_week_year": weeks == 53,
                "additional_week_quarter": quarter if weeks == 53 else None,
                "extra_week_revenue": extra_m,
                "extra_week_revenue_m": extra_m,
                "extra_week_revenue_unit": "million" if amount and amount.get("scale") else ("currency_units" if amount else None),
                "extra_week_revenue_currency": currency,
                "currency": currency,
                "extra_week_revenue_approximate": bool(amount and amount.get("approximate")),
                "extra_week_amount_text": amount.get("text") if amount else None,
                "extra_week_revenue_scope": "full_year" if amount and (full_year_near_amount or quarter) else ("unspecified" if amount else None),
                "basis": (
                    "53-week fiscal year compared with a typical 52-week fiscal year; reported figures include the additional week"
                    if weeks == 53
                    else "52-week fiscal year as disclosed; no additional week"
                ),
                "comparable_basis": "52-week comparable: reported period revenue minus the disclosed extra-week revenue contribution",
                "evidence_quote": evidence_quote,
                "evidence": {
                    "source_evidence_id": source_evidence_id,
                    "source_url": source_url,
                    "locator": locator,
                    "quote": evidence_quote,
                },
                "source_evidence_id": source_evidence_id,
                "source_url": source_url,
                "locator": locator,
                "limitations": limitations,
            }
        )
    return dedupe_fiscal_calendars(calendars)


def extract_fiscal_calendar(text, **kwargs) -> dict | None:
    """Return the first/primary disclosed fiscal calendar in ``text``, or ``None``."""
    calendars = extract_fiscal_calendars(text, **kwargs)
    if not calendars:
        return None
    for calendar in calendars:
        if calendar.get("weeks") == 53:
            return calendar
    return calendars[0]


def _record_text(record) -> tuple[str, dict]:
    if isinstance(record, str):
        return record, {}
    if not isinstance(record, dict):
        return "", {}
    if isinstance(record.get("fiscal_calendar"), dict):
        return "", record
    text = record.get("text") or record.get("quote") or record.get("summary") or ""
    return str(text), record


def extract_fiscal_calendars_from_records(records) -> list[dict]:
    """Extract fiscal calendars from evidence/disclosure records (dicts or strings).

    Records that already carry a ``fiscal_calendar`` dict are preserved verbatim
    (deep-copied). Source identity (``evidence_id``/``source_url``/``locator``)
    is attached to freshly extracted calendars when the record provides it.
    """
    out: list[dict] = []
    for record in records or []:
        text, source = _record_text(record)
        if isinstance(source, dict) and isinstance(source.get("fiscal_calendar"), dict):
            out.append(deepcopy(source["fiscal_calendar"]))
            continue
        if isinstance(source, dict) and isinstance(source.get("fiscal_calendars"), list):
            out.extend(deepcopy(item) for item in source["fiscal_calendars"] if isinstance(item, dict))
            continue
        if not text:
            continue
        out.extend(
            extract_fiscal_calendars(
                text,
                source_evidence_id=source.get("evidence_id") or source.get("id"),
                source_url=source.get("source_url") or source.get("url"),
                locator=source.get("locator"),
            )
        )
    return dedupe_fiscal_calendars(out)


def calendar_for_period(calendars: list[dict] | None, period: str | None) -> dict | None:
    """Return the disclosed calendar matching a fiscal period label (``FY2027``/``Q12027``)."""
    if not period or not calendars:
        return None
    text = str(period).strip().upper()
    year_match = re.search(r"(\d{4})$", text)
    if not year_match:
        return None
    year = int(year_match.group(1))
    quarter = re.fullmatch(r"Q([1-4])\d{4}", text)
    for calendar in calendars:
        if not isinstance(calendar, dict):
            continue
        cal_year = calendar.get("fiscal_year")
        if cal_year is None and calendar.get("fiscal_year_label"):
            label_match = re.search(r"(\d{4})", str(calendar["fiscal_year_label"]))
            cal_year = int(label_match.group(1)) if label_match else None
        if cal_year != year:
            continue
        # An annual 53-week calendar still describes the fiscal year of other
        # quarters; it just does not add a week to this quarter.
        if quarter and calendar.get("additional_week_quarter") and calendar["additional_week_quarter"].upper() != f"Q{quarter.group(1)}" and calendar.get("weeks") == 53:
            continue
        return deepcopy(calendar)
    return None


def history_calendar_metadata(history) -> list[dict]:
    """Preserve trailing per-period calendar metadata separately, without mutating history rows.

    Reported history metrics are never relabelled or rewritten: entries copy any
    ``fiscal_calendar``/``fiscal_calendars``/``weeks`` metadata a row already
    carries into a separate list keyed by that row's ``period_end``.
    """
    out: list[dict] = []
    for row in history or []:
        if not isinstance(row, dict):
            continue
        calendar = row.get("fiscal_calendar") if isinstance(row.get("fiscal_calendar"), dict) else None
        calendars = [deepcopy(item) for item in row.get("fiscal_calendars") or [] if isinstance(item, dict)] if isinstance(row.get("fiscal_calendars"), list) else []
        weeks = row.get("weeks", row.get("fiscal_weeks", row.get("week_count")))
        if weeks is None and calendar is not None:
            weeks = calendar.get("weeks")
        if calendar is None and calendars:
            calendar = deepcopy(calendars[0])
        if calendar is None and weeks is None and not calendars:
            continue
        if calendar is not None:
            calendar = deepcopy(calendar)
            if weeks is not None and calendar.get("weeks") is None:
                calendar["weeks"] = weeks
        else:
            calendar = {
                "fiscal_year": int(str(row.get("fiscal_year_label") or "")[2:]) if re.fullmatch(r"FY\d{4}", str(row.get("fiscal_year_label") or "")) else None,
                "fiscal_year_label": row.get("fiscal_year_label"),
                "period": row.get("fiscal_year_label"),
                "weeks": weeks,
                "source": "history_row_metadata",
            }
        out.append(
            {
                "period_end": row.get("period_end"),
                "fiscal_year_label": row.get("fiscal_year_label") or calendar.get("fiscal_year_label"),
                "weeks": weeks,
                "fiscal_calendar": calendar,
                "fiscal_calendars": calendars or [deepcopy(calendar)] if calendar else calendars,
                "metrics_preserved": deepcopy(row.get("metrics") or {}),
            }
        )
    return out


def reported_and_comparable_growth(
    base_revenue,
    period_revenue,
    calendar: dict | None = None,
    *,
    extra_week_revenue=None,
    base_calendar: dict | None = None,
    currency: str | None = None,
    period_label: str | None = None,
    base_period_label: str | None = None,
) -> dict:
    """Return reported and comparable 52-week growth side by side (reported is never altered).

    ``base_revenue``/``period_revenue`` must be in the same unit (typically
    millions). ``calendar`` is a disclosed fiscal-calendar dict as produced by
    :func:`extract_fiscal_calendars` (or any dict with ``weeks`` and
    ``extra_week_revenue_m``/``extra_week_revenue``). ``extra_week_revenue``
    overrides the calendar amount and must already be in the revenue unit.
    ``base_calendar`` optionally describes the base period: when it is a
    disclosed 53-week year with a disclosed amount, the denominator is also
    stripped so the comparison is 52-week vs 52-week; when its amount is
    undisclosed that limitation is stated explicitly.
    """
    limitations: list[str] = []
    base = float(base_revenue) if isinstance(base_revenue, (int, float)) and not isinstance(base_revenue, bool) else None
    period_value = float(period_revenue) if isinstance(period_revenue, (int, float)) and not isinstance(period_revenue, bool) else None
    reported = None
    if base is not None and period_value is not None and base != 0:
        reported = period_value / base - 1.0
    elif base == 0:
        limitations.append("base revenue is zero; growth is undefined and is reported as None")
    if base is not None and base < 0:
        limitations.append("base revenue is negative; the growth ratio is arithmetic only and should not be read as a revenue growth rate")

    cal = deepcopy(calendar) if isinstance(calendar, dict) else None
    base_cal = deepcopy(base_calendar) if isinstance(base_calendar, dict) else None
    weeks = cal.get("weeks") if cal else None
    extra = None
    extra_m = None
    if extra_week_revenue is not None:
        extra = float(extra_week_revenue)
        extra_m = (cal or {}).get("extra_week_revenue_m")
    elif cal:
        extra_m = cal.get("extra_week_revenue_m", cal.get("extra_week_revenue"))
        extra = float(extra_m) if isinstance(extra_m, (int, float)) and not isinstance(extra_m, bool) else None
        extra_m = extra
    cal_currency = (cal or {}).get("currency") or (cal or {}).get("extra_week_revenue_currency")
    comparable = None
    basis = None
    if cal is None and extra is None:
        limitations.append("no disclosed fiscal calendar supplied; comparable 52-week growth is not fabricated (no adjustment assumed)")
        basis = "reported only: no disclosed 52/53-week fiscal-calendar adjustment"
    elif weeks == 52 and extra is None:
        comparable = reported
        basis = "period is a disclosed 52-week fiscal year; comparable growth equals reported growth for the numerator"
        limitations.append("the base period's week count is assumed comparable unless a base calendar is supplied; only the period numerator basis is disclosed here")
    elif weeks == 53:
        if extra is None:
            limitations.append("53-week fiscal year disclosed but the extra-week revenue amount is undisclosed; comparable 52-week growth is not fabricated")
            basis = "reported 53-week period; comparable 52-week growth unavailable without a disclosed extra-week amount"
        elif cal_currency and currency and str(cal_currency).upper() != str(currency).upper():
            limitations.append(f"extra-week amount currency {cal_currency} differs from revenue currency {currency}; comparable growth withheld rather than mixing currencies")
            basis = "reported 53-week period; comparable growth withheld on currency mismatch"
        elif period_label and re.fullmatch(r"Q[1-4]\d{4}", str(period_label).strip().upper()) and cal.get("additional_week_quarter"):
            wanted = str(period_label).strip().upper()[:2]
            if str(cal["additional_week_quarter"]).upper() != wanted:
                limitations.append(f"additional week falls in {cal['additional_week_quarter']}, not in the requested quarter {wanted}; no comparable adjustment applied to that quarter")
                basis = "reported period; the disclosed additional week does not fall in this quarter"
            elif base is not None and period_value is not None:
                comparable = (period_value - extra) / base - 1.0
                basis = "52-week comparable for the quarter containing the additional week: (reported - disclosed extra-week revenue) / base - 1"
        elif base is not None and period_value is not None and base != 0:
            numerator = period_value - extra
            denominator = base
            base_extra = None
            if base_cal and base_cal.get("weeks") == 53:
                base_extra_raw = base_cal.get("extra_week_revenue_m", base_cal.get("extra_week_revenue"))
                base_extra = float(base_extra_raw) if isinstance(base_extra_raw, (int, float)) and not isinstance(base_extra_raw, bool) else None
                if base_extra is not None:
                    denominator = base - base_extra
                else:
                    limitations.append(
                        "base period is also a disclosed 53-week year but its extra-week amount is undisclosed; the comparable growth strips only the numerator and retains the reported (53-week) base"
                    )
            if denominator == 0:
                limitations.append("comparable base revenue is zero after any disclosed base adjustment; comparable growth is undefined")
            else:
                comparable = numerator / denominator - 1.0
                basis = (
                    "52-week comparable: (reported 53-week period revenue - disclosed extra-week revenue) / reported base - 1"
                    if base_extra is None
                    else "52-week vs 52-week comparable: both period and base stripped of their disclosed extra-week revenue"
                )
                if base_cal is None:
                    limitations.append(
                        "base-period week count was not supplied; the comparable growth assumes the reported base is the intended comparator (52-week unless the base itself was 53 weeks)"
                    )
        else:
            limitations.append("base or period revenue unavailable; comparable growth cannot be computed")
    else:
        limitations.append("fiscal calendar supplied without a usable 52/53-week count; comparable growth is not fabricated")
        basis = "reported only: fiscal-calendar week count unknown"

    if reported is not None and comparable is not None and cal is not None and weeks == 53 and extra is not None:
        limitations.append("reported figures are preserved unchanged; the comparable 52-week growth is an alongside normalization, not a replacement forecast")
    return {
        "base_revenue": base,
        "period_revenue": period_value,
        "base_period": base_period_label,
        "period": period_label or (cal or {}).get("period"),
        "reported_growth": reported,
        "reported_fiscal_period_growth": reported,
        "comparable_52_week_growth": comparable,
        "comparable_growth": comparable,
        "weeks": weeks,
        "extra_week_revenue": extra,
        "extra_week_revenue_m": extra_m,
        "extra_week_revenue_currency": cal_currency,
        "currency": currency or cal_currency,
        "basis": basis,
        "comparable_basis": basis,
        "fiscal_calendar": cal,
        "base_calendar": base_cal,
        "limitations": limitations,
    }


def comparable_growth(base_revenue, period_revenue, calendar: dict | None = None, **kwargs) -> dict:
    """Alias for :func:`reported_and_comparable_growth` (peer/reporting convenience)."""
    return reported_and_comparable_growth(base_revenue, period_revenue, calendar, **kwargs)
