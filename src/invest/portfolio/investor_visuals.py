"""Investor-facing economic-exposure visuals for the integrated HTML report.

Replaces the factor -> position node/edge diagram with two non-overlapping,
CSS-only views that read at a glance and never draw crossing lines:

* a part-to-whole strip showing how NAV is allocated across economic channels
  (rendered only when the allocated shares form a genuine partition of NAV);
* a ranked bar list, one row per channel, where each bar is segmented by its
  largest contributing holdings and underlined by an evidence-quality strip.

Every number is shown as text next to its mark, so the bars are decorative
(``aria-hidden``) and the figure stays accessible, printable and offline.
Sensitivity signs, evidence status and missing amounts are reported as
recorded: an unknown sign is labelled "not established", never inferred.

``INVESTOR_STYLE`` holds the matching CSS plus table polish for the canonical
report tables (``holdings-table``, ``weights-table``, ``num``, ``primary-cell``).
"""

from __future__ import annotations

import html
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from ..coercion import strict_float
from ..formatting import format_number

__all__ = ["INVESTOR_STYLE", "render_investor_exposure"]

_MAX_CHANNELS = 10
_TOP_CONTRIBUTORS = 3
_MIX_LABEL_MIN_SHARE = 0.04
_PARTITION_TOLERANCE = 1.0005
# Channel identity colours; all keep >= 4.5:1 contrast with white numerals.
_PALETTE = (
    "#1763c2",
    "#b45309",
    "#0f766e",
    "#be185d",
    "#6d28d9",
    "#4d7c0f",
    "#475569",
    "#0369a1",
    "#9a3412",
    "#a21caf",
)
_SCALE_STEPS = (0.02, 0.05, 0.1, 0.2, 0.25, 0.4, 0.5, 0.6, 0.75, 0.8, 1.0)
_EVIDENCE_BUCKETS = {
    "verified_quantitative": "verified",
    "assumption_based": "assumption",
    "qualitative_unresolved": "qualitative",
}
_EVIDENCE_LABELS = {
    "verified": "verified quantitative",
    "assumption": "assumption-based",
    "qualitative": "qualitative",
    "unknown": "status not recorded",
}
_POSITIVE_WORDS = {"positive", "pos", "+", "up", "increase", "increases", "higher"}
_NEGATIVE_WORDS = {"negative", "neg", "-", "down", "decrease", "decreases", "lower"}


@dataclass
class _Contributor:
    key: str
    title: str
    amount: float | None = None


@dataclass
class _Channel:
    factor_id: str
    label: str
    dynamic: bool
    amount: float | None
    share: float | None
    unresolved: bool
    contributors: list[_Contributor] = field(default_factory=list)
    evidence: dict[str, float] = field(default_factory=dict)
    signs: dict[str, float] = field(default_factory=dict)
    missing_amounts: int = 0


# --------------------------------------------------------------------------
# Data extraction (integrated report is loose JSON)
# --------------------------------------------------------------------------


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _text(row: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())
    return ""


def _factor_rows(integrated: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    econ = integrated.get("economic_exposure")
    econ = econ if isinstance(econ, Mapping) else {}
    factors = econ.get("factors")
    factors = factors if isinstance(factors, Mapping) else {}
    for source in (factors.get("factor_exposure_rows"), econ.get("factor_exposure_rows"), integrated.get("factor_exposure_rows")):
        if isinstance(source, Mapping):
            rows = [{**value, "factor_id": value.get("factor_id") or key} for key, value in source.items() if isinstance(value, Mapping)]
        elif isinstance(source, (list, tuple)):
            rows = [row for row in source if isinstance(row, Mapping)]
        else:
            continue
        if rows:
            return rows
    return []


def _sign(value: Any) -> str:
    number = strict_float(value)
    if number is not None:
        return "positive" if number > 0 else "negative" if number < 0 else "unsigned"
    if isinstance(value, str):
        word = value.strip().lower()
        if word in _POSITIVE_WORDS:
            return "positive"
        if word in _NEGATIVE_WORDS:
            return "negative"
    return "unsigned"


def _weighted(amounts: dict[str, float], counts: dict[str, float]) -> dict[str, float]:
    """Prefer amount weighting; fall back to contributor counts when no amounts exist."""
    return amounts if sum(amounts.values()) > 0 else counts


def _channel(row: Mapping[str, Any], nav: float | None) -> _Channel | None:
    factor_id = _text(row, "factor_id", "id", "factor")
    if not factor_id:
        return None
    raw_label = _text(row, "label", "name") or factor_id
    dynamic = raw_label.startswith("dynamic:")
    label = raw_label.removeprefix("dynamic:").replace("_", " ").strip().capitalize() if dynamic else raw_label
    amount = strict_float(row.get("allocated_exposure_base"))
    share = strict_float(row.get("allocated_exposure_pct_nav"))
    if share is None and amount is not None and nav:
        share = amount / nav

    contributors: dict[str, _Contributor] = {}
    evidence_amt: dict[str, float] = {}
    evidence_cnt: dict[str, float] = {}
    sign_amt: dict[str, float] = {}
    sign_cnt: dict[str, float] = {}
    positions = row.get("positions") or row.get("contributors") or []
    for position in positions if isinstance(positions, (list, tuple)) else []:
        if not isinstance(position, Mapping):
            continue
        key = _text(position, "symbol", "ticker", "issuer_id", "position_id") or "Unlabelled holding"
        entry = contributors.setdefault(key, _Contributor(key=key, title=_text(position, "name", "issuer_name", "label") or key))
        value = strict_float(position.get("allocated_exposure_base"))
        if value is not None:
            entry.amount = (entry.amount or 0.0) + value
        weight = abs(value) if value is not None else 0.0
        bucket = _EVIDENCE_BUCKETS.get(_text(position, "sensitivity_status"), "unknown")
        sign = _sign(position.get("direction"))
        evidence_amt[bucket] = evidence_amt.get(bucket, 0.0) + weight
        evidence_cnt[bucket] = evidence_cnt.get(bucket, 0.0) + 1
        sign_amt[sign] = sign_amt.get(sign, 0.0) + weight
        sign_cnt[sign] = sign_cnt.get(sign, 0.0) + 1

    ranked = sorted(
        contributors.values(),
        key=lambda item: (item.amount is None, -abs(item.amount or 0.0), item.key),
    )
    return _Channel(
        factor_id=factor_id,
        label=label,
        dynamic=dynamic,
        amount=amount,
        share=share,
        unresolved=row.get("unresolved_risk") is True,
        contributors=ranked,
        evidence=_weighted(evidence_amt, evidence_cnt),
        signs=_weighted(sign_amt, sign_cnt),
        missing_amounts=sum(1 for item in ranked if item.amount is None),
    )


# --------------------------------------------------------------------------
# Formatting helpers
# --------------------------------------------------------------------------


def _pct(share: float | None) -> str:
    if share is None:
        return "n/a"
    if 0 < abs(share) < 0.001:
        return "<0.1%"
    return f"{share * 100:.1f}%"


def _tick(share: float) -> str:
    text = f"{share * 100:.1f}".rstrip("0").rstrip(".")
    return f"{text}%"


def _money(amount: float | None, currency: str) -> str:
    if amount is None:
        return "amount n/a"
    return f"{format_number(amount, 0)} {currency}".strip()


def _scale_max(peak: float) -> float:
    for step in _SCALE_STEPS:
        if peak <= step:
            return step
    return math.ceil(peak * 4) / 4  # next 25% step above 100% of NAV


def _width(share: float, scale: float) -> str:
    return f"{max(0.0, min(100.0, share / scale * 100)):.3f}%"


def _grow(value: float) -> str:
    return f"{max(value, 0.0):.6g}"


def _sign_tag(signs: dict[str, float]) -> str:
    total = sum(signs.values())
    positive, negative, unsigned = (signs.get(key, 0.0) / total if total else 0.0 for key in ("positive", "negative", "unsigned"))
    title = f"Financial-line sensitivity by allocated amount: positive {positive:.0%}, negative {negative:.0%}, not established {unsigned:.0%}."
    if positive and negative:
        css, text = "mixed", "± Mixed financial-line signs"
    elif positive:
        css, text = "pos", "↑ Positive financial-line sensitivity"
    elif negative:
        css, text = "neg", "↓ Negative financial-line sensitivity"
    else:
        return f'<span class="ix-tag ix-sign-none" title="{_esc(title)}">Sign not established</span>'
    if unsigned >= 0.005:
        text += f" · {unsigned:.0%} unsigned"
    return f'<span class="ix-tag ix-sign-{css}" title="{_esc(title)}">{_esc(text)}</span>'


def _evidence_tag(channel: _Channel) -> str:
    total = sum(channel.evidence.values())
    shares = sorted(((value / total, bucket) for bucket, value in channel.evidence.items() if value > 0), reverse=True) if total else []
    if not shares:
        text, dominant = "Evidence not recorded", "unknown"
    elif len(shares) == 1:
        dominant = shares[0][1]
        text = "Qualitative only" if dominant == "qualitative" else _EVIDENCE_LABELS[dominant].capitalize()
    else:
        dominant = shares[0][1]
        text = " · ".join(f"{share:.0%} {_EVIDENCE_LABELS[bucket].split()[0]}" for share, bucket in shares[:2])
    title = "Evidence behind this channel's sensitivity (by allocated amount)."
    if channel.unresolved:
        title += " Flagged unresolved / assumption risk: reported, not treated as zero impact."
    warn = " ix-warn" if channel.unresolved else ""
    return f'<span class="ix-tag ix-ev{warn}" title="{_esc(title)}"><i class="ix-dot ix-ev-{dominant}"></i>{_esc(text)}</span>'


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------


def _render_mix(channels: list[_Channel], shown: int) -> str:
    """Part-to-whole NAV strip; only when the allocated shares partition NAV."""
    shares = [channel.share for channel in channels]
    if any(share is None or share < 0 for share in shares):
        return ""
    total = sum(share for share in shares if share is not None)
    if not 0 < total <= _PARTITION_TOLERANCE:
        return ""
    segments = []
    for index, channel in enumerate(channels[:shown]):
        share = channel.share or 0.0
        number = f'<span class="ix-mix-num">{index + 1}</span>' if share >= _MIX_LABEL_MIN_SHARE else ""
        segments.append(
            f'<span class="ix-mix-seg" style="flex-grow:{_grow(share)};--ix-c:{_PALETTE[index % len(_PALETTE)]}" title="{index + 1}. {_esc(channel.label)}: {_pct(share)} of NAV">{number}</span>'
        )
    other = sum(channel.share or 0.0 for channel in channels[shown:])
    if other > 0:
        segments.append(f'<span class="ix-mix-seg ix-mix-other" style="flex-grow:{_grow(other)}" title="Other channels: {_pct(other)} of NAV"></span>')
    rest = max(0.0, 1.0 - total)
    if rest >= 0.0005:
        segments.append(f'<span class="ix-mix-seg ix-mix-rest" style="flex-grow:{_grow(rest)}" title="Not allocated to a channel: {_pct(rest)} of NAV"></span>')
    summary = f"{_pct(min(total, 1.0))} of NAV allocated to channels" + (f" · {_pct(rest)} not allocated" if rest >= 0.0005 else "")
    aria = "NAV split across economic channels: " + "; ".join(f"{channel.label} {_pct(channel.share)}" for channel in channels[:shown])
    return (
        '<div class="ix-mix">'
        f'<div class="ix-mix-head"><span class="ix-kicker">How NAV splits across channels</span><span class="ix-mix-sum">{_esc(summary)}</span></div>'
        f'<div class="ix-mix-bar" role="img" aria-label="{_esc(aria)}">{"".join(segments)}</div>'
        "</div>"
    )


def _render_row(index: int, channel: _Channel, scale: float, nav: float | None, currency: str) -> str:
    color = _PALETTE[index % len(_PALETTE)]
    known = sum(abs(item.amount) for item in channel.contributors if item.amount is not None)
    top = channel.contributors[:_TOP_CONTRIBUTORS]
    rest = channel.contributors[_TOP_CONTRIBUTORS:]
    rest_amount = sum(abs(item.amount) for item in rest if item.amount is not None)
    unattributed = max(0.0, abs(channel.amount or 0.0) - known)

    def _contrib_share(amount: float | None) -> str:
        return f" {_pct(amount / nav)}" if amount is not None and nav else ""

    segments: list[str] = []
    chips: list[str] = []
    for position, item in enumerate(top):
        chip_title = f"{item.title}: {_money(item.amount, currency)}"
        if item.amount:
            segments.append(f'<span class="ix-seg ix-s{position}" style="flex-grow:{_grow(abs(item.amount))}" title="{_esc(chip_title)}"></span>')
        chips.append(
            f'<li title="{_esc(chip_title)}"><i class="ix-swatch ix-s{position}"></i>'
            f'<b>{_esc(item.key)}</b>{_esc(_contrib_share(item.amount))}<span class="ix-amt">{_esc(_money(item.amount, currency))}</span></li>'
        )
    if rest:
        rest_title = f"{len(rest)} other holding(s): {_money(rest_amount or None, currency)}"
        if rest_amount:
            segments.append(f'<span class="ix-seg ix-so" style="flex-grow:{_grow(rest_amount)}" title="{_esc(rest_title)}"></span>')
        chips.append(
            f'<li class="ix-more" title="{_esc(rest_title)}"><i class="ix-swatch ix-so"></i>'
            f"+{len(rest)} more{_esc(_contrib_share(rest_amount or None))}"
            f'<span class="ix-amt">{_esc(_money(rest_amount or None, currency))}</span></li>'
        )
    if unattributed > 0.005 * max(known, abs(channel.amount or 0.0), 1.0):
        segments.append(f'<span class="ix-seg ix-sx" style="flex-grow:{_grow(unattributed)}" title="Not attributed to a holding amount"></span>')

    if channel.share is None:
        track = '<div class="ix-track ix-track-na" aria-hidden="true"><span class="ix-na">share n/a</span></div>'
        evidence = ""
    else:
        width = _width(abs(channel.share), scale)
        fill = "".join(segments) or '<span class="ix-seg ix-s0" style="flex-grow:1"></span>'
        track = f'<div class="ix-track" aria-hidden="true"><div class="ix-bar" style="width:{width}">{fill}</div></div>'
        ev_total = sum(channel.evidence.values())
        ev_segments = "".join(
            f'<span class="ix-ev-{bucket}" style="flex-grow:{_grow(channel.evidence.get(bucket, 0.0) / ev_total)}"></span>'
            for bucket in ("verified", "assumption", "qualitative", "unknown")
            if ev_total and channel.evidence.get(bucket, 0.0) > 0
        )
        evidence = f'<div class="ix-evstrip" aria-hidden="true"><div class="ix-evbar" style="width:{width}">{ev_segments}</div></div>' if ev_segments else ""

    dynamic_tag = '<span class="ix-tag ix-dyn" title="Channel identified dynamically from the dependency graph, outside the fixed taxonomy.">dynamic</span>' if channel.dynamic else ""
    return (
        f'<li class="ix-row" style="--ix-c:{color}">'
        f'<span class="ix-rank" aria-hidden="true">{index + 1}</span>'
        '<div class="ix-body">'
        '<div class="ix-head">'
        f'<span class="ix-name" title="{_esc(channel.factor_id)}">{_esc(channel.label)}</span>'
        f'<span class="ix-tags">{dynamic_tag}{_sign_tag(channel.signs)}{_evidence_tag(channel)}</span>'
        f'<span class="ix-value"><strong>{_esc(_pct(channel.share))}</strong> of NAV'
        f'<span class="ix-amt">{_esc(_money(channel.amount, currency))}</span></span>'
        "</div>"
        f"{track}{evidence}"
        f'<ul class="ix-contrib" aria-label="Largest contributing holdings">{"".join(chips)}</ul>'
        "</div>"
        "</li>"
    )


def _render_notes(channels: list[_Channel], shown: int, currency: str) -> str:
    notes = [
        "Bars show allocated exposure as a share of NAV"
        + (f" (amounts in {currency})" if currency else "")
        + ". A holding mapped to several channels has its value split between them; channels overlap economically and are not independent risks."
    ]
    unsigned_only = all(not (channel.signs.get("positive") or channel.signs.get("negative")) for channel in channels)
    if unsigned_only:
        notes.append("No contributor has an established sensitivity sign, so bar length shows how much capital is exposed to a channel — not whether it gains or loses.")
    else:
        notes.append("Sensitivity signs refer to the underlying financial line (such as revenue or expense), not to expected stock gains or losses.")
        unsigned = sum(1 for channel in channels if channel.signs.get("unsigned"))
        if unsigned:
            notes.append(f"{unsigned} channel(s) include holdings whose sensitivity sign is not established; those portions are not assumed positive or negative.")
    unresolved = sum(1 for channel in channels if channel.unresolved)
    if unresolved:
        notes.append(f"{unresolved} of {len(channels)} channel(s) rest on qualitative or assumption-based mapping (unresolved risk); they are reported, not treated as zero impact.")
    missing = sum(channel.missing_amounts for channel in channels)
    if missing:
        notes.append(f"{missing} contributor record(s) carry no allocated amount and are shown as “amount n/a”.")
    if len(channels) > shown:
        notes.append(f"Showing the top {shown} of {len(channels)} channels; the full canonical table follows.")
    return '<ul class="ix-notes">' + "".join(f"<li>{_esc(note)}</li>" for note in notes) + "</ul>"


def _render_legend(scale: float) -> str:
    return (
        '<div class="ix-legend" aria-hidden="true">'
        f'<span><i class="ix-swatch ix-s0 ix-neutral"></i><i class="ix-swatch ix-s1 ix-neutral"></i><i class="ix-swatch ix-s2 ix-neutral"></i><i class="ix-swatch ix-so ix-neutral"></i>'
        f"Largest holdings → others (bar scale 0 to {_tick(scale)} of NAV)</span>"
        '<span><i class="ix-dot ix-ev-verified"></i>Verified quantitative</span>'
        '<span><i class="ix-dot ix-ev-assumption"></i>Assumption-based</span>'
        '<span><i class="ix-dot ix-ev-qualitative"></i>Qualitative</span>'
        "</div>"
    )


def render_investor_exposure(integrated: dict, base_currency: str | None) -> str:
    """Return trusted HTML for the investor economic-exposure figure, or ``""``.

    ``integrated`` is the report's ``integrated`` block; factor rows are read
    from ``economic_exposure.factors.factor_exposure_rows`` (list or mapping by
    factor id) with the same fallbacks as the canonical §9 table. All data
    values are HTML-escaped. Returns ``""`` when no usable factor rows exist.
    """
    summary = integrated.get("executive_summary")
    nav = strict_float(summary.get("nav")) if isinstance(summary, Mapping) else None
    nav = nav if nav and nav > 0 else None
    channels = [channel for channel in (_channel(row, nav) for row in _factor_rows(integrated)) if channel is not None]
    if not channels:
        return ""
    channels.sort(key=lambda item: (item.share is None, -abs(item.share or 0.0), -abs(item.amount or 0.0), item.factor_id))
    currency = (base_currency or "").strip()
    shown = min(len(channels), _MAX_CHANNELS)
    visible = channels[:shown]
    scale = _scale_max(max((abs(channel.share) for channel in visible if channel.share is not None), default=0.0) or 0.01)
    ticks = "".join(f'<span style="left:{fraction * 100:.0f}%">{_tick(scale * fraction)}</span>' for fraction in (0.0, 0.25, 0.5, 0.75, 1.0))
    rows = "".join(_render_row(index, channel, scale, nav, currency) for index, channel in enumerate(visible))
    return (
        '<figure class="ix-exposure" aria-labelledby="ix-exposure-title">'
        '<div class="ix-header">'
        '<h3 id="ix-exposure-title">Where the portfolio is economically exposed</h3>'
        '<p class="ix-lede">Allocated share of NAV by economic channel, ranked, with the holdings that drive each channel and the evidence behind it.</p>'
        "</div>"
        f"{_render_mix(channels, shown)}"
        f'<div class="ix-axis" aria-hidden="true"><span class="ix-axis-pad"></span><div class="ix-axis-scale">{ticks}</div></div>'
        f'<ol class="ix-list">{rows}</ol>'
        f"{_render_legend(scale)}"
        f"<figcaption>{_render_notes(channels, shown, currency)}</figcaption>"
        "</figure>"
    )


INVESTOR_STYLE = """
.ix-exposure {
  --ix-rank-w: 1.9rem; --ix-track-h: 14px; --ix-ok: #137547;
  --ix-hatch: repeating-linear-gradient(135deg, #cbd5e1 0 3px, #f1f5f9 3px 6px);
  margin: 18px 0 8px; padding: 20px 22px 14px; border: 1px solid var(--line); border-radius: var(--radius);
  background: linear-gradient(180deg, #fbfcfe 0, #fff 120px);
}
.ix-exposure .ix-header h3 { margin: 0 0 2px; font-size: 1.08rem; letter-spacing: -.005em; }
.ix-lede { margin: 0 0 14px; color: var(--muted); font-size: .9rem; max-width: 62ch; }
.ix-kicker { font-size: .72rem; font-weight: 700; text-transform: uppercase; letter-spacing: .07em; color: var(--muted); }
.ix-mix { margin: 0 0 18px; }
.ix-mix-head { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 4px 12px; margin-bottom: 6px; }
.ix-mix-sum { font-size: .82rem; color: var(--muted); font-variant-numeric: tabular-nums; }
.ix-mix-bar { display: flex; height: 26px; border-radius: 7px; overflow: hidden; background: #eef2f7; }
.ix-mix-seg { flex: 0 1 0; min-width: 2px; display: flex; align-items: center; justify-content: center; background: var(--ix-c); color: #fff; font-size: .74rem; font-weight: 700; }
.ix-mix-seg + .ix-mix-seg { box-shadow: inset 2px 0 0 #fff; }
.ix-mix-other { background: #94a3b8; }
.ix-mix-rest { background: var(--ix-hatch); }
.ix-axis { display: grid; grid-template-columns: var(--ix-rank-w) minmax(0, 1fr); margin: 0 0 2px; }
.ix-axis-scale { position: relative; height: 1.2em; font-size: .7rem; color: var(--muted); font-variant-numeric: tabular-nums; }
.ix-axis-scale span { position: absolute; transform: translateX(-50%); }
.ix-axis-scale span:first-child { transform: none; }
.ix-axis-scale span:last-child { transform: translateX(-100%); }
.ix-list { list-style: none; margin: 0; padding: 0; }
.ix-row { display: grid; grid-template-columns: var(--ix-rank-w) minmax(0, 1fr); align-items: start; padding: 10px 0 12px; margin: 0; border-top: 1px solid #edf1f6; }
.ix-row:first-child { border-top: 0; }
.ix-rank {
  width: 1.35rem; height: 1.35rem; margin-top: 1px; border-radius: 50%; background: var(--ix-c); color: #fff;
  font-size: .72rem; font-weight: 700; display: grid; place-items: center; font-variant-numeric: tabular-nums;
}
.ix-body { min-width: 0; }
.ix-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; margin-bottom: 6px; }
.ix-name { font-weight: 650; font-size: .97rem; }
.ix-tags { display: inline-flex; flex-wrap: wrap; gap: 5px; flex: 1 1 auto; }
.ix-tag {
  display: inline-flex; align-items: center; gap: 5px; padding: 1px 8px; border-radius: 999px; border: 1px solid var(--line);
  background: #fff; font-size: .72rem; line-height: 1.6; color: var(--muted); white-space: nowrap;
}
.ix-sign-none { border-style: dashed; }
.ix-sign-pos { color: var(--ix-ok); border-color: #a7d7bd; background: #effaf3; }
.ix-sign-neg { color: #b42318; border-color: #f3b8b2; background: #fef3f2; }
.ix-sign-mixed { color: var(--ink); border-color: #c7d2e0; background: var(--card); }
.ix-ev.ix-warn { border-color: #ecd391; background: var(--amber-bg); color: #7a4f00; }
.ix-dyn { border-color: #d8c7f5; color: #5b21b6; background: #f6f2fe; }
.ix-value { margin-left: auto; white-space: nowrap; font-size: .84rem; color: var(--muted); font-variant-numeric: tabular-nums; }
.ix-value strong { font-size: 1.02rem; color: var(--ink); margin-right: 3px; }
.ix-amt { margin-left: 8px; color: var(--muted); font-variant-numeric: tabular-nums; }
.ix-track {
  position: relative; height: var(--ix-track-h); border-radius: 4px; background-color: #f1f4f8;
  background-image: linear-gradient(to right, #dde4ee 1px, transparent 1px); background-size: 25% 100%; box-shadow: inset -1px 0 0 #dde4ee;
}
.ix-track-na { background: none; border: 1px dashed var(--line); display: flex; align-items: center; padding: 0 8px; }
.ix-na { font-size: .7rem; color: var(--muted); }
.ix-bar { display: flex; height: 100%; min-width: 3px; border-radius: 4px; overflow: hidden; transform-origin: left center; animation: ix-grow .55s cubic-bezier(.2, .7, .2, 1) both; }
.ix-seg { flex: 0 1 0; min-width: 1px; background: var(--ix-c); }
.ix-seg + .ix-seg { box-shadow: inset 1.5px 0 0 #fff; }
.ix-s0 { background: var(--ix-c); }
.ix-s1 { background: color-mix(in srgb, var(--ix-c) 72%, #fff); }
.ix-s2 { background: color-mix(in srgb, var(--ix-c) 50%, #fff); }
.ix-so { background: color-mix(in srgb, var(--ix-c) 24%, #fff); }
.ix-sx { background: var(--ix-hatch); }
.ix-evstrip { height: 4px; margin-top: 3px; }
.ix-evbar { display: flex; height: 100%; border-radius: 2px; overflow: hidden; transform-origin: left center; animation: ix-grow .55s cubic-bezier(.2, .7, .2, 1) both; }
.ix-evbar span { flex: 0 1 0; }
.ix-ev-verified { background: var(--ix-ok); }
.ix-ev-assumption { background: var(--amber-line); }
.ix-ev-qualitative, .ix-ev-unknown { background: var(--ix-hatch); }
.ix-ev-unknown { opacity: .55; }
.ix-dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; flex: none; }
.ix-dot.ix-ev-qualitative, .ix-dot.ix-ev-unknown { box-shadow: inset 0 0 0 1px #94a3b8; }
.ix-contrib { list-style: none; display: flex; flex-wrap: wrap; gap: 4px 14px; margin: 7px 0 0; padding: 0; font-size: .8rem; font-variant-numeric: tabular-nums; }
.ix-contrib li { display: inline-flex; align-items: center; gap: 5px; margin: 0; max-width: 100%; min-width: 0; }
.ix-contrib b { font-weight: 600; max-width: 18ch; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ix-contrib .ix-amt { margin-left: 2px; font-size: .76rem; }
.ix-more { color: var(--muted); }
.ix-swatch { display: inline-block; width: 10px; height: 10px; border-radius: 2px; flex: none; }
.ix-neutral { --ix-c: #1763c2; }
.ix-legend { display: flex; flex-wrap: wrap; gap: 6px 18px; margin: 12px 0 0; padding-top: 10px; border-top: 1px solid var(--line); font-size: .76rem; color: var(--muted); }
.ix-legend span { display: inline-flex; align-items: center; gap: 4px; }
.ix-exposure figcaption { margin-top: 8px; }
.ix-notes { margin: 0; padding-left: 1.1em; font-size: .8rem; color: var(--muted); }
.ix-notes li { margin: .15em 0; }
@keyframes ix-grow { from { transform: scaleX(0); } }
@media (prefers-reduced-motion: reduce) { .ix-bar, .ix-evbar { animation: none; } }
@media (max-width: 640px) { .ix-exposure { padding: 14px 12px 10px; } .ix-value { margin-left: 0; width: 100%; } .ix-contrib .ix-amt { display: none; } }
@media print {
  .ix-exposure { break-inside: avoid; background: #fff; }
  .ix-bar, .ix-evbar { animation: none; }
  .ix-exposure, .ix-mix-seg, .ix-rank, .ix-seg, .ix-swatch, .ix-dot, .ix-evbar span { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
}

/* Canonical report tables: numeric alignment, readable holdings/weights grids. */
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
th.num.sortable .sort-btn { text-align: right; }
table.holdings-table, table.weights-table { border-collapse: separate; border-spacing: 0; }
table.holdings-table th, table.holdings-table td, table.weights-table th, table.weights-table td { border-width: 0 0 1px; border-color: #e5eaf1; }
table.holdings-table thead th, table.weights-table thead th {
  background: #f4f7fb; color: var(--muted); font-size: .74rem; text-transform: uppercase; letter-spacing: .04em; border-bottom: 2px solid var(--line);
}
table.holdings-table tbody tr:hover td, table.weights-table tbody tr:hover td { background: #eef5ff; }
.primary-cell { font-weight: 600; color: var(--ink); }
th.sortable .sort-btn:focus-visible { outline: 2px solid var(--blue); outline-offset: -2px; border-radius: 4px; }

/* Holdings and research: the whole table fits the page (fixed layout, wrapping cells, no inner scroll);
   narrow containers switch to one key/value card per holding, keeping the sort buttons as chips. */
.table-wrap:has(> table.holdings-table) { overflow: visible; container: holdings / inline-size; }
table.holdings-table { table-layout: fixed; width: 100%; font-size: .86rem; line-height: 1.4; }
table.holdings-table th, table.holdings-table td { padding: 9px 8px; overflow-wrap: break-word; hyphens: auto; }
table.holdings-table td.primary-cell { overflow-wrap: anywhere; }
table.holdings-table td.num { white-space: normal; }
table.holdings-table td:nth-child(4) { white-space: nowrap; }
table.holdings-table thead th { position: sticky; top: 0; z-index: 2; white-space: normal; vertical-align: bottom; line-height: 1.25; }
table.holdings-table th.sortable .sort-btn { padding: 8px 6px; font-size: .72rem; letter-spacing: .02em; overflow-wrap: normal; hyphens: manual; }
table.holdings-table th:nth-child(1) { width: 22%; }
table.holdings-table th:nth-child(2) { width: 8%; }
table.holdings-table th:nth-child(3) { width: 10%; }
table.holdings-table th:nth-child(4) { width: 10%; }
table.holdings-table th:nth-child(5) { width: 14%; }
table.holdings-table th:nth-child(6) { width: 12%; }
table.holdings-table th:nth-child(7) { width: 12.5%; }
table.holdings-table th:nth-child(8) { width: 11.5%; }
table.holdings-table th:is(:nth-child(2), :nth-child(3), :nth-child(6), :nth-child(7), :nth-child(8)) .sort-btn { text-align: right; }
table.holdings-table td.primary-cell { font-weight: 400; }
table.holdings-table td.primary-cell strong { font-size: .95rem; font-weight: 650; }
table.holdings-table .muted { color: var(--muted); font-size: .76rem; line-height: 1.35; }
table.holdings-table td > strong { font-weight: 600; }
.holding-research-link {
  display: inline-flex; align-items: center; gap: 4px; margin-top: 6px; padding: 2px 9px; border: 1px solid #bfd3ee; border-radius: 999px;
  background: #f3f8ff; color: var(--blue); font-size: .76rem; font-weight: 600; line-height: 1.5; text-decoration: none; white-space: nowrap;
}
.holding-research-link::after { content: "\\2192"; content: "\\2192" / ""; }
.holding-research-link:hover { background: #e3eefc; border-color: var(--blue); }
.holding-research-link:focus-visible { outline: 2px solid var(--blue); outline-offset: 2px; }
@container holdings (max-width: 800px) {
  table.holdings-table, table.holdings-table thead, table.holdings-table tbody, table.holdings-table tr, table.holdings-table td { display: block; width: auto; }
  table.holdings-table thead tr { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: 0 0 12px; }
  table.holdings-table thead tr::before { content: "Sort by"; margin-right: 2px; font-size: .74rem; font-weight: 700; letter-spacing: .05em; text-transform: uppercase; color: var(--muted); }
  table.holdings-table thead th {
    position: static; display: block; flex: none; max-width: 100%; width: auto !important; padding: 0; border: 1px solid var(--line); border-radius: 999px;
    background: #fff; text-transform: none; letter-spacing: 0; font-size: .78rem;
  }
  table.holdings-table th.sortable .sort-btn { padding: 3px 10px; text-align: left !important; white-space: nowrap; color: var(--ink); font-weight: 600; }
  table.holdings-table thead th[aria-sort="ascending"], table.holdings-table thead th[aria-sort="descending"] { border-color: var(--blue); background: #eff6ff; }
  table.holdings-table tbody tr {
    display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px 16px; margin: 0 0 10px; padding: 12px 14px;
    border: 1px solid #e5eaf1; border-radius: var(--radius); background: #fff; break-inside: avoid;
  }
  table.holdings-table tbody td, table.holdings-table tbody tr:nth-child(even) td, table.holdings-table tbody tr:hover td {
    padding: 0; border: 0; background: none; text-align: left; white-space: normal;
  }
  table.holdings-table tbody tr:hover { border-color: #bfd3ee; background: #fbfdff; }
  table.holdings-table td:nth-child(4) { white-space: normal; }
  table.holdings-table td.primary-cell { grid-column: 1 / -1; padding-bottom: 10px; border-bottom: 1px solid #edf1f6; overflow-wrap: break-word; hyphens: manual; }
  table.holdings-table td[data-label]:not(.primary-cell)::before {
    content: attr(data-label); display: block; margin-bottom: 1px; font-size: .7rem; font-weight: 700; letter-spacing: .04em; text-transform: uppercase; color: var(--muted);
  }
}
table.holdings-table tbody tr[hidden] { display: none; }
@container holdings (max-width: 520px) { table.holdings-table tbody tr { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@container holdings (max-width: 280px) { table.holdings-table tbody tr { grid-template-columns: minmax(0, 1fr); } }
@media print {
  .table-wrap:has(> table.holdings-table) { container-type: normal; }
  table.holdings-table { font-size: .7rem; }
  table.holdings-table th, table.holdings-table td { padding: 6px 5px; }
  table.holdings-table th.sortable .sort-btn { display: inline; padding: 0; appearance: none; }
  table.holdings-table thead { display: table-row-group; }
  table.holdings-table thead th { position: static; }
  table.holdings-table th.sortable .sort-btn::after { content: none; }
  table.holdings-table tr { break-inside: avoid; }
  .holding-research-link { padding: 0; border: 0; background: none; }
}
""".strip()
