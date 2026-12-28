"""Standalone interactive HTML research report renderer.

Renders structured analysis results directly to a self-contained HTML
document (inline CSS/JS/SVG only, works from ``file://``). Pure stdlib.
All untrusted text is escaped, source URLs are restricted to a safe
allowlist, and no raw analysis JSON is embedded. Missing values are
shown as ``Unavailable`` (distinct from a real zero) or the enclosing
section is omitted entirely.
"""

# ruff: noqa: E501, RUF001
# pylint: disable=line-too-long,duplicate-code,too-many-lines,too-many-branches,too-many-statements,too-many-locals,too-many-return-statements
from __future__ import annotations

import html
import math
import re
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import unquote

from .dependency_diagram import _extract_dependency_edges, render_dependency_figure

__all__ = ["render_analysis_html"]

_UNAVAILABLE = "Unavailable"
_SAFE_URL_RE = re.compile(r"^(?:https?://|mailto:|file://|#|/|\.{1,2}/)")
_SLUG_RE = re.compile(r"[^A-Za-z0-9_-]+")

_CSS = """
:root{color-scheme:light;--ink:#1a2332;--muted:#5b6b82;--line:#d5dde8;--blue:#1763c2;--amber-bg:#fff4d6;--amber-line:#d9a400;--red:#b42318;--green:#137547;--card:#f4f7fb;--radius:10px}
*{box-sizing:border-box}
body{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;color:var(--ink);background:#eef2f7;font-size:15px;line-height:1.55}
.layout{display:grid;grid-template-columns:250px minmax(0,1fr);gap:22px;max-width:1360px;margin:0 auto;padding:22px}
header.site-header{grid-column:1/-1;background:#fff;border:1px solid var(--line);border-radius:var(--radius);padding:20px 24px}
header.site-header h1{margin:0 0 6px;font-size:1.7rem;line-height:1.25}
header.site-header p{margin:2px 0;color:var(--muted)}
nav.sidebar{position:sticky;top:18px;align-self:start;background:#fff;border:1px solid var(--line);border-radius:var(--radius);padding:14px}
nav.sidebar h2{font-size:.85rem;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);margin:0 0 8px}
nav.sidebar ul{list-style:none;margin:0;padding:0}
nav.sidebar a{display:block;padding:6px 10px;border-radius:6px;color:var(--blue);text-decoration:none;font-size:.93rem;font-variant-numeric:tabular-nums}
nav.sidebar a:hover{background:var(--card)}
nav.sidebar a.active{background:#dbeafe;font-weight:600}
main{min-width:0}
article.company,section.panel{background:#fff;border:1px solid var(--line);border-radius:var(--radius);padding:22px 26px;margin-bottom:20px}
h2{font-size:1.45rem;margin:.2em 0 .5em;border-bottom:1px solid var(--line);padding-bottom:.3em}
h3{font-size:1.18rem;margin:1.4em 0 .45em}
h4{font-size:1rem;margin:1.1em 0 .35em}
p{margin:.6em 0}
a{color:var(--blue)}
.num{font-variant-numeric:tabular-nums}
.muted{color:var(--muted);font-size:.9rem}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:14px 0}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);padding:14px}
.card .label{font-size:.78rem;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
.card .value{font-size:1.45rem;font-weight:700;font-variant-numeric:tabular-nums;margin:4px 0 2px}
.card .sub{font-size:.85rem;color:var(--muted)}
.pos{color:var(--green)} .neg{color:var(--red)} .warn{color:#8a6100}
.banner{border:1px solid var(--amber-line);background:var(--amber-bg);border-radius:var(--radius);padding:14px 18px;margin:14px 0}
.banner h3{margin-top:0}
.banner ul{margin:6px 0;padding-left:1.3em}
.badge{display:inline-block;padding:1px 8px;border-radius:999px;font-size:.78rem;font-weight:600;background:#e2e8f0;color:#334155;vertical-align:middle}
.badge.warn{background:#fde68a;color:#713f12}.badge.good{background:#bbf7d0;color:#14532d}.badge.bad{background:#fecaca;color:#7f1d1d}.badge.info{background:#bfdbfe;color:#1e3a5f}
.evidence-badge{display:inline-block;margin:1px 2px;padding:0 7px;border-radius:999px;background:#dbeafe;color:#1e40af;font-size:.72rem;text-decoration:none;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;word-break:break-all}
.evidence-badge--unresolved{background:#e5e7eb;color:#4b5563}
.claims li{margin:.45em 0}
.table-wrap{overflow-x:auto;margin:12px 0}
table{border-collapse:collapse;width:100%;font-size:.92rem;font-variant-numeric:tabular-nums}
th,td{border:1px solid var(--line);padding:7px 10px;text-align:left;vertical-align:top}
th{background:#f6f8fa}
td.n,th.n{text-align:right}
tbody tr:nth-child(even) td{background:#fafbfc}
tr.subject-row td{background:#eaf2fd;font-weight:600}
.controls,.scenario-buttons,.basket-buttons{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:10px 0}
button.scenario-btn,button.basket-btn,.sort-btn{cursor:pointer;border:1px solid var(--blue);background:#fff;color:var(--blue);border-radius:8px;padding:6px 12px;font-size:.9rem}
button.scenario-btn.active,button.basket-btn.active{background:var(--blue);color:#fff}
.sort-btn{border:none;background:none;color:inherit;font:inherit;font-weight:700;padding:0}
.sort-btn::after{content:" ⇅";color:var(--muted);font-size:.8em}
select.heatmap-select{padding:6px 8px;border-radius:8px;border:1px solid var(--line);font-size:.9rem}
figure.chart{margin:14px 0;background:#fbfcfe;border:1px solid var(--line);border-radius:var(--radius);padding:12px}
figure.chart svg{width:100%;height:auto;display:block}
figure.chart figcaption{color:var(--muted);font-size:.88rem;margin-top:6px}
details{border:1px solid var(--line);border-radius:var(--radius);padding:10px 14px;margin:10px 0;background:#fbfcfe}
details summary{cursor:pointer;font-weight:600}
details .details-body{margin-top:8px}
.score-bar{height:18px;background:#e5e7eb;border-radius:999px;overflow:hidden;margin:8px 0}
.score-bar span{display:block;height:100%;background:var(--blue)}
.kpi-list{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;list-style:none;margin:10px 0;padding:0}
.kpi-list li{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px}
.kpi-list .k{font-size:.78rem;text-transform:uppercase;color:var(--muted);letter-spacing:.04em}
.kpi-list .v{font-size:1.15rem;font-weight:700;font-variant-numeric:tabular-nums}
.chips{list-style:none;margin:8px 0;padding:0}
.chips li{display:inline-block;margin:3px 4px 3px 0;background:#eef2ff;border:1px solid var(--line);border-radius:999px;padding:3px 10px;font-size:.85rem;font-family:ui-monospace,Menlo,Consolas,monospace}
blockquote.evidence-text{margin:8px 0;padding:8px 14px;border-left:4px solid var(--line);color:#374151;background:#fff;white-space:pre-wrap;word-break:break-word}
dl.facts{display:grid;grid-template-columns:max-content 1fr;gap:4px 18px;margin:10px 0}
dl.facts dt{font-weight:600;color:var(--muted)}
dl.facts dd{margin:0;font-variant-numeric:tabular-nums}
code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:.9em;background:#f1f5f9;padding:1px 5px;border-radius:4px}
@media (max-width:900px){.layout{grid-template-columns:1fr;padding:12px}nav.sidebar{position:static}nav.sidebar ul{display:flex;flex-wrap:wrap;gap:2px}article.company,section.panel{padding:16px}}
@media print{body{background:#fff}.layout{display:block;max-width:none;padding:0}nav.sidebar,.controls,.scenario-buttons,.basket-buttons,.no-print{display:none!important}[hidden]{display:block!important}article.company,section.panel{border:none;border-radius:0;box-shadow:none;break-inside:avoid-page}details .details-body{display:block}details{break-inside:avoid}header.site-header{border:none}}
""".strip()

_JS = """
(function(){
"use strict";
function each(list,fn){for(var i=0;i<list.length;i++){fn(list[i],i);}}
function heatCaptionText(select,mode){
  var val=select.getAttribute("data-valuation-currency")||"valuation currency";
  if(mode==="upside"){return "Showing: Upside vs market price (%).";}
  if(mode==="change"){return "Showing: Change vs base value per share ("+val+").";}
  return "Showing: Value per share ("+val+").";
}
function setHeatmapMode(select,mode){
  var opt=select.querySelector('option[value="'+mode+'"]');
  if(opt&&opt.disabled){mode="value";}
  select.value=mode;
  var wrap=document.getElementById(select.getAttribute("data-target"));
  if(!wrap){wrap=select.closest(".heatmap-wrap");}
  if(wrap){
    each(wrap.querySelectorAll("td[data-value]"),function(cell){
      var v=cell.getAttribute("data-"+mode);
      if(v!==null&&v!==""){cell.textContent=v;}
    });
  }
  var cap=document.getElementById(select.getAttribute("data-caption"));
  if(cap){cap.textContent=heatCaptionText(select,mode);}
}
each(document.querySelectorAll(".heatmap-select"),function(select){
  select.addEventListener("change",function(){setHeatmapMode(select,select.value);});
});
function activateTab(btn,btnClass,panelClass){
  var group=btn.getAttribute("data-group");
  var targetId=btn.getAttribute("data-target");
  each(document.querySelectorAll("."+btnClass),function(b){
    if(b.getAttribute("data-group")===group){
      var on=(b===btn);
      b.classList.toggle("active",on);
      b.setAttribute("aria-pressed",on?"true":"false");
    }
  });
  each(document.querySelectorAll("."+panelClass),function(panel){
    if(panel.getAttribute("data-group")===group){panel.hidden=(panel.id!==targetId);}
  });
}
function wireTabs(btnClass,panelClass){
  var firstByGroup={};
  var groupOrder=[];
  each(document.querySelectorAll("."+btnClass),function(btn){
    var group=btn.getAttribute("data-group");
    if(!firstByGroup[group]){firstByGroup[group]=btn;groupOrder.push(group);}
    btn.addEventListener("click",function(){activateTab(btn,btnClass,panelClass);});
  });
  each(groupOrder,function(group){activateTab(firstByGroup[group],btnClass,panelClass);});
}
wireTabs("scenario-btn","scenario-panel");
wireTabs("basket-btn","basket-panel");
var printState=null;
window.addEventListener("beforeprint",function(){
  printState={panels:[],selects:[],details:[]};
  each(document.querySelectorAll(".scenario-panel,.basket-panel"),function(panel){
    printState.panels.push({el:panel,hidden:panel.hidden});
    panel.hidden=false;
  });
  each(document.querySelectorAll(".heatmap-select"),function(select){
    printState.selects.push({el:select,value:select.value});
    setHeatmapMode(select,"value");
  });
  each(document.querySelectorAll("details"),function(details){
    printState.details.push({el:details,open:details.open});
    details.open=true;
  });
});
window.addEventListener("afterprint",function(){
  if(!printState){return;}
  each(printState.panels,function(saved){saved.el.hidden=saved.hidden;});
  each(printState.selects,function(saved){setHeatmapMode(saved.el,saved.value);});
  each(printState.details,function(saved){saved.el.open=saved.open;});
  printState=null;
});
function cellSortValue(cell){
  var raw=cell.getAttribute("data-sort");
  if(raw!==null&&raw!==""){var n=parseFloat(raw);if(!isNaN(n)){return {n:n,s:""};}}
  var text=cell.textContent.replace(/,/g,"").replace(/%/g,"").trim();
  var n2=parseFloat(text);
  if(!isNaN(n2)&&text!==""){return {n:n2,s:""};}
  return {n:null,s:text.toLowerCase()};
}
each(document.querySelectorAll("th.sortable .sort-btn"),function(btn){
  btn.addEventListener("click",function(){
    var th=btn.closest("th");var table=btn.closest("table");if(!th||!table){return;}
    var idx=th.cellIndex;var dir=th.getAttribute("data-sort-dir")==="asc"?"desc":"asc";
    each(table.querySelectorAll("th.sortable"),function(h){h.removeAttribute("data-sort-dir");h.setAttribute("aria-sort","none");});
    th.setAttribute("data-sort-dir",dir);
    th.setAttribute("aria-sort",dir==="asc"?"ascending":"descending");
    var tbody=table.tBodies[0];if(!tbody){return;}
    var rows=[];each(tbody.rows,function(r){rows.push(r);});
    rows.sort(function(a,b){
      var av=cellSortValue(a.cells[idx]||a.children[idx]);var bv=cellSortValue(b.cells[idx]||b.children[idx]);
      var cmp=0;
      if(av.n!==null&&bv.n!==null){cmp=av.n-bv.n;}
      else if(av.n!==null){cmp=-1;}else if(bv.n!==null){cmp=1;}else{cmp=av.s<bv.s?-1:(av.s>bv.s?1:0);}
      return dir==="asc"?cmp:-cmp;
    });
    each(rows,function(r){tbody.appendChild(r);});
  });
});
if("IntersectionObserver" in window){
  var links={};each(document.querySelectorAll("nav.sidebar a"),function(a){links[a.getAttribute("href")]=a;});
  var obs=new IntersectionObserver(function(entries){
    each(entries,function(entry){
      if(entry.isIntersecting){
        each(document.querySelectorAll("nav.sidebar a"),function(a){a.classList.remove("active");});
        var a=links["#"+entry.target.id];if(a){a.classList.add("active");}
      }
    });
  },{rootMargin:"-20% 0px -70% 0px"});
  each(document.querySelectorAll("main section[id],main article[id]"),function(sec){obs.observe(sec);});
}
})();
""".strip()


def _esc_text(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=False)


def _esc_attr(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _safe_href(url: Any) -> str | None:
    if not isinstance(url, str):
        return None
    cleaned = html.unescape(url.strip())
    if not cleaned or any(ord(ch) < 32 for ch in cleaned):
        return None
    # Reject network-path and backslash forms (including percent-encoded
    # separators) before any allowlist prefix is considered.
    decoded = unquote(cleaned)
    decoded_head = decoded.split("?", 1)[0].split("#", 1)[0]
    if decoded_head.startswith(("\\\\", "//", "\\/", "/\\", "\\")):
        return None
    if "\\" in decoded_head:
        return None
    if any(ch.isspace() for ch in cleaned) or any(ch.isspace() for ch in decoded_head):
        return None
    # Scheme detection on the decoded form catches encoded colons.
    d_colon = decoded_head.find(":")
    d_slash = decoded_head.find("/")
    if d_colon != -1 and (d_slash == -1 or d_colon < d_slash):
        scheme = decoded_head[:d_colon].lower()
        if scheme not in ("http", "https", "mailto", "file"):
            return None
    if _SAFE_URL_RE.match(cleaned):
        return cleaned
    # Bare relative allowlist: no scheme colon and no protocol-relative URL.
    colon = cleaned.find(":")
    slash = cleaned.find("/")
    if colon != -1 and (slash == -1 or colon < slash):
        return None
    return cleaned


def _link(url: Any, label: Any) -> str:
    text = _esc_text(label)
    safe = _safe_href(url)
    if safe is None:
        return text
    return f'<a href="{_esc_attr(safe)}">{text}</a>'


def _as_dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list:
    return value if isinstance(value, list) else []


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    result = float(value)
    return result if math.isfinite(result) else None


def _str_val(value: Any) -> str | None:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return None


def _slug(text: Any, fallback: str = "x") -> str:
    slug = _SLUG_RE.sub("-", str(text or "")).strip("-")
    return slug or fallback


_ACRONYMS = {
    "acc": "Accounting",
    "bus": "Business",
    "cagr": "CAGR",
    "cap": "Capital",
    "dcf": "DCF",
    "ebit": "EBIT",
    "ebitda": "EBITDA",
    "eps": "EPS",
    "ev": "EV",
    "fcf": "FCF",
    "fcff": "FCFF",
    "fred": "FRED",
    "gov": "Governance",
    "ind": "Industry",
    "nwc": "NWC",
    "ocf": "OCF",
    "pe": "P/E",
    "roic": "ROIC",
    "roi": "ROI",
    "sbc": "SBC",
    "sec": "SEC",
    "ttm": "TTM",
    "wacc": "WACC",
}

_LABEL_MAP = {
    "accounting_bridge_limitation": "Accounting bridge limitation",
    "adversarial_high_challenges": "High-severity adversarial challenges",
    "capex_minus_1pct_revenue": "Capex -1% of revenue",
    "capex_pct_revenue_and_dep_amort_pct_revenue": "Capex % revenue and D&A % revenue",
    "conditional_claim_bridge": "Conditional claim bridge",
    "conditional_on_unresolved_claims": "Conditional on unresolved claims",
    "consolidated_fcff_dcf": "Consolidated FCFF DCF",
    "dep_amort_pct_revenue": "D&A % revenue",
    "ebit_margin_plus_1pp": "EBIT margin +1 pp",
    "ev_ebit": "EV / EBIT",
    "ev_ebitda": "EV / EBITDA",
    "fcf_margin": "Free cash flow margin",
    "growth_shift": "Revenue growth shift",
    "historical_anchors_and_cash_tax_rate": "Historical anchors and cash tax rate",
    "lease_claim": "Lease claim",
    "margin_shift": "EBIT margin shift",
    "minority_interest": "Minority interest",
    "multi_stage_fade_fcff": "Multi-stage FCFF DCF (fade)",
    "nwc_pct_incremental_revenue": "NWC % of incremental revenue",
    "peer_valuation": "Peer valuation",
    "redflag_coverage_insufficient": "Insufficient red-flag coverage",
    "revenue_growth_ebit_margin": "Revenue growth × EBIT margin",
    "revenue_growth_plus_1pp": "Revenue growth +1 pp",
    "sbc_pct_revenue_and_share_dilution_pct": "SBC % revenue and share dilution %",
    "terminal_growth_plus_50bp": "Terminal growth +50 bp",
    "wacc": "WACC",
    "wacc_plus_1pp": "WACC +1 pp",
    "wacc_terminal_growth": "WACC × terminal growth",
}


def _humanize(key: Any) -> str:
    """Humanize an internal identifier/enum token for investor display.

    Explicit domain mappings win; otherwise underscores become spaces,
    domain acronyms are preserved (WACC, EBIT, ...), ``pct`` becomes
    ``%`` and the first word is capitalized.
    """
    text = str(key or "").strip()
    if not text:
        return text
    mapped = _LABEL_MAP.get(text.lower())
    if mapped:
        return mapped
    tokens = [t for t in re.split(r"[_\s]+", text.lower().replace("+", " + ")) if t]
    if not tokens:
        return text
    rendered: list[str] = []
    for token in tokens:
        if token in _ACRONYMS:
            rendered.append(_ACRONYMS[token])
        elif token == "pct":
            rendered.append("%")
        elif token == "da":
            rendered.append("D&A")
        elif token == "yoy":
            rendered.append("YoY")
        elif token == "dep":
            rendered.append("D&A")
        else:
            rendered.append(token)
    first = rendered[0]
    if first[:1].islower():
        rendered[0] = first[:1].upper() + first[1:]
    return " ".join(rendered)


def _period_label(period: Any) -> str:
    value = _str_val(period)
    if value is None:
        return _UNAVAILABLE
    lowered = value.lower()
    if lowered == "ttm":
        return "TTM"
    if lowered == "annual":
        return "Annual"
    return _humanize(value)


def _sentence(text: Any) -> str:
    """Turn an underscore token phrase into a capitalized plain sentence."""
    value = str(text or "").replace("_", " ").strip()
    value = re.sub(r"\s+", " ", value)
    return value[:1].upper() + value[1:] if value else value


def _flag_label(item: Any) -> str:
    """Humanize an eligibility flag/restriction token, preserving counts."""
    value = str(item or "").strip()
    if not value:
        return value
    head, sep, tail = value.rpartition(":")
    if sep and head and tail.isdigit():
        return f"{_humanize(head)} ({tail})"
    if "_" in value:
        return _humanize(value)
    return value


def _humanize_tokens(text: Any) -> str:
    """Humanize snake_case tokens embedded in generated prose strings."""
    value = str(text or "")

    def replace(match: re.Match) -> str:
        replacement = _humanize(match.group(0))
        first_word = replacement.split(" ", 1)[0]
        keep_capital = first_word.isupper() or any(ch in first_word for ch in "%&/")
        if keep_capital:
            return replacement
        prefix_text = value[: match.start()]
        if prefix_text.strip() == "" or prefix_text.rstrip().endswith((".", ":", ";")):
            return replacement
        return replacement[:1].lower() + replacement[1:] if replacement else replacement

    return re.sub(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)+", replace, value)


def _humanize_prefix(text: Any) -> str:
    """Humanize a leading ``snake_case:`` prefix in a data string."""
    value = str(text or "")
    match = re.match(r"^([A-Za-z][A-Za-z0-9_]*(?::[A-Za-z0-9_]+)?):\s*(.*)$", value, flags=re.DOTALL)
    if not match or "_" not in match.group(1):
        return value
    return f"{_humanize(match.group(1))}: {match.group(2)}"


def _fmt_num(value: Any, decimals: int = 2) -> str:
    number = _num(value)
    if number is None:
        return _UNAVAILABLE
    return f"{number:,.{decimals}f}"


def _fmt_general(value: Any) -> str:
    number = _num(value)
    if number is None:
        return _UNAVAILABLE
    if number == int(number) and abs(number) < 1e15:
        return f"{int(number):,}"
    return f"{number:,.4f}".rstrip("0").rstrip(".") if abs(number) < 1000 else f"{number:,.2f}"


def _fmt_money(value: Any, currency: str | None = None) -> str:
    number = _num(value)
    if number is None:
        return _UNAVAILABLE
    base = f"{number:,.2f}"
    return f"{base} {currency}" if currency else base


def _fmt_frac_pct(value: Any, decimals: int = 1, signed: bool = False) -> str:
    number = _num(value)
    if number is None:
        return _UNAVAILABLE
    sign = "+" if signed else ""
    return f"{number * 100:{sign}.{decimals}f}%"


def _fmt_pct_points(value: Any, decimals: int = 1, signed: bool = True) -> str:
    number = _num(value)
    if number is None:
        return _UNAVAILABLE
    sign = "+" if signed else ""
    return f"{number:{sign}.{decimals}f}%"


def _fmt_bool(value: Any) -> str:
    if value is True:
        return "Yes"
    if value is False:
        return "No"
    return _UNAVAILABLE


def _fmt_scalar(value: Any) -> str:
    if isinstance(value, bool):
        return _fmt_bool(value)
    if _num(value) is not None:
        return _fmt_general(value)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return _UNAVAILABLE


def _truncate(text: Any, limit: int = 400) -> str:
    value = str(text or "")
    return value if len(value) <= limit else value[:limit].rstrip() + "…"


def _join_present(parts: Sequence[Any], sep: str = " · ") -> str:
    return sep.join(str(p) for p in parts if p is not None and str(p).strip() != "")


def _is_conditional(result: Mapping[str, Any]) -> bool:
    eligibility = _as_dict(result.get("eligibility"))
    if eligibility.get("conditional_valuation") is True:
        return True
    valuation = _as_dict(result.get("valuation"))
    status = _str_val(valuation.get("valuation_status"))
    if status and "conditional" in status:
        return True
    if _as_dict(result.get("claims")).get("bridge_conditional") is True:
        return True
    return valuation.get("claim_bridge_conditional") is True


def _explicit_null_published_base(result: Mapping[str, Any]) -> bool:
    """True when the published base key is present but explicitly null."""
    return "base_value_per_share_published" in result and result.get("base_value_per_share_published") is None


def _is_withheld(result: Mapping[str, Any]) -> bool:
    publication = _as_dict(result.get("publication"))
    if publication.get("authoritative_valuation_fields_withheld") is True:
        return True
    if publication.get("point_estimate_publishable") is False or publication.get("publishable") is False:
        return True
    pub_status = (_str_val(publication.get("status")) or "").lower()
    if "withheld" in pub_status or "diagnostic" in pub_status:
        return True
    eligibility = _as_dict(result.get("eligibility"))
    if eligibility.get("point_estimate_publishable") is False:
        return True
    if (_str_val(eligibility.get("status")) or "").lower() == "withheld":
        return True
    if _explicit_null_published_base(result):
        return True
    return bool(result.get("diagnostic_valuation")) and result.get("base_value_per_share_published") is None


def _method_suppression_word(record: Mapping[str, Any]) -> str | None:
    """Return a suppression label for a refused/nonapplicable valuation method."""
    status = (_str_val(record.get("status")) or "").lower()
    refusal = record.get("refusal")
    has_refusal = bool(refusal.strip()) if isinstance(refusal, str) else bool(refusal)
    reasons_raw = record.get("refusal_reasons")
    if isinstance(reasons_raw, str):
        has_reasons = bool(reasons_raw.strip())
    elif isinstance(reasons_raw, list):
        has_reasons = any(bool(_str_val(item)) or (isinstance(item, dict) and bool(item)) for item in reasons_raw)
    else:
        has_reasons = bool(reasons_raw)
    has_refusal_signal = has_refusal or has_reasons or record.get("refused") is True or "refus" in status
    if has_refusal_signal:
        return "Refused"
    if record.get("applicable") is False or any(token in status for token in ("not_applicable", "inapplicable")) or status in ("n/a", "na"):
        return "Not applicable"
    if any(token in status for token in ("withheld", "suppressed", "diagnostic")):
        return "Withheld"
    return None


def _is_refused(result: Mapping[str, Any]) -> bool:
    valuation = _as_dict(result.get("valuation"))
    if valuation.get("refused") is True:
        return True
    status = (_str_val(valuation.get("valuation_status")) or "").lower()
    if "refus" in status:
        return True
    reliability = _as_dict(result.get("valuation_reliability")) or _as_dict(valuation.get("valuation_reliability"))
    if reliability.get("central_estimate_refused") is True:
        return True
    pub_status = (_str_val(_as_dict(result.get("publication")).get("status")) or "").lower()
    if "refus" in pub_status:
        return True
    if result.get("base_value_per_share_published") is None:
        model = _as_dict(result.get("valuation_model"))
        methods = [m for m in _as_list(model.get("methods")) if isinstance(m, dict)]
        if not methods:
            methods = [m for m in _as_list(valuation.get("methods")) if isinstance(m, dict)]
        if methods and all(_method_suppression_word(_as_dict(m)) for m in methods):
            return True
    return False


def _amount_unit_info(result: Mapping[str, Any]) -> tuple[str | None, str, str]:
    """Resolve stored amount unit/scale; returns (display_unit, suffix, scale label)."""
    fdq = _as_dict(result.get("financial_data_quality"))
    forecast = _as_dict(result.get("forecast"))
    base_forecast = _as_dict(forecast.get("base_forecast"))
    valuation = _as_dict(result.get("valuation"))
    identity = _as_dict(result.get("identity"))
    candidates: list[Any] = [
        fdq.get("amount_unit"),
        fdq.get("unit"),
        fdq.get("fact_unit"),
        fdq.get("scale"),
        base_forecast.get("amount_unit"),
        base_forecast.get("unit"),
        valuation.get("unit"),
        identity.get("unit"),
        result.get("amount_unit"),
    ]
    reporting_currency = _str_val(fdq.get("reporting_currency")) or _str_val(identity.get("reporting_currency"))
    for raw in candidates:
        text = _str_val(raw)
        if not text:
            continue
        lowered = text.lower()
        currency_part = reporting_currency
        suffix = ""
        scale_label = "amounts as stored (unit metadata: " + text + ")"
        match = re.match(r"^([a-z]{3})[_-]?([a-z]*)$", lowered)
        if match:
            currency_part = match.group(1).upper()
            code = match.group(2)
            if code in ("m", "mn", "million", "millions"):
                suffix = "m"
                scale_label = "millions"
            elif code in ("k", "thousand", "thousands"):
                suffix = "k"
                scale_label = "thousands"
            elif code in ("bn", "b", "billion", "billions"):
                suffix = "bn"
                scale_label = "billions"
            elif code == "":
                suffix = ""
                scale_label = "units as stored"
            else:
                continue
        elif "million" in lowered:
            suffix = "m"
            scale_label = "millions"
        elif "thousand" in lowered:
            suffix = "k"
            scale_label = "thousands"
        elif "billion" in lowered:
            suffix = "bn"
            scale_label = "billions"
        display = f"{currency_part}{suffix}" if currency_part else suffix
        return display or None, suffix, scale_label
    return reporting_currency, "", "amounts as stored (no stored unit/scale metadata)"


def _valuation_model(result: Mapping[str, Any]) -> dict:
    return _as_dict(result.get("valuation_model"))


def _valuation(result: Mapping[str, Any]) -> dict:
    return _as_dict(result.get("valuation"))


def _cost_of_capital(result: Mapping[str, Any]) -> dict:
    top = _as_dict(result.get("cost_of_capital"))
    if top:
        return top
    nested = _as_dict(_valuation(result).get("cost_of_capital"))
    return nested


def _forecast(result: Mapping[str, Any]) -> dict:
    return _as_dict(result.get("forecast"))


def _research(result: Mapping[str, Any]) -> dict:
    return _as_dict(result.get("research"))


def _confidence(result: Mapping[str, Any]) -> dict:
    top = _as_dict(result.get("confidence"))
    if top:
        return top
    return _as_dict(_valuation_model(result).get("uncertainty_confidence"))


def _coverage(result: Mapping[str, Any]) -> dict:
    top = _as_dict(result.get("redflag_coverage"))
    if top:
        return top
    return _as_dict(_as_dict(result.get("red_flags")).get("coverage"))


def _freshness(result: Mapping[str, Any]) -> dict:
    return _as_dict(_as_dict(result.get("financial_data_quality")).get("financial_freshness"))


def _ctx(result: Mapping[str, Any], prefix: str) -> dict:
    identity = _as_dict(result.get("identity"))
    market = _as_dict(result.get("market"))
    valuation = _valuation(result)
    model = _valuation_model(result)
    withheld_explicit = _is_withheld(result)
    refused_explicit = _is_refused(result)
    suppress_numeric = withheld_explicit or refused_explicit
    conditional = _is_conditional(result)
    ticker = (
        _str_val(result.get("ticker"))
        or _str_val(identity.get("ticker"))
        or (_str_val(identity.get("tickers", [None])[0]) if _as_list(identity.get("tickers")) else None)
        or _str_val(market.get("ticker"))
        or "Company"
    )
    name = _str_val(identity.get("name")) or _str_val(market.get("company_name")) or ticker
    price = _num(market.get("price"))
    if price is None:
        price = _num(valuation.get("market_price"))
    if price is None:
        price = _num(valuation.get("price"))
    price_currency = _str_val(market.get("price_currency")) or _str_val(market.get("currency"))
    valuation_currency = (
        _str_val(valuation.get("valuation_currency")) or _str_val(_as_dict(valuation.get("profile")).get("valuation_currency")) or _str_val(_as_dict(result.get("profile")).get("valuation_currency"))
    )
    reporting_currency = _str_val(_as_dict(result.get("financial_data_quality")).get("reporting_currency")) or _str_val(identity.get("reporting_currency"))
    # Legacy per-share currency: intrinsic values use the valuation currency.
    currency = valuation_currency or price_currency
    valuation_range = _as_dict(model.get("valuation_range")) or _as_dict(valuation.get("valuation_range"))
    # Published base: explicit refusal/nonpublication overrides every numeric
    # fallback. Legacy fallbacks apply only when publication metadata is
    # genuinely absent.
    publication = _as_dict(result.get("publication"))
    eligibility = _as_dict(result.get("eligibility"))
    metadata_present = (
        "base_value_per_share_published" in result
        or any(publication.get(key) is not None for key in ("authoritative_valuation_fields_withheld", "point_estimate_publishable", "publishable", "status"))
        or eligibility.get("point_estimate_publishable") is not None
        or _str_val(valuation.get("valuation_status")) is not None
    )
    base = None
    if not suppress_numeric:
        base = _num(result.get("base_value_per_share_published"))
        if base is None and not metadata_present:
            base = _num(valuation.get("base_value_per_share"))
        if base is None and not metadata_present:
            base = _num(valuation_range.get("base"))
        if base is None and not metadata_present:
            scenarios = _as_dict(model.get("scenarios")) or _as_dict(valuation.get("scenarios"))
            base = _num(_as_dict(scenarios.get("base")).get("value_per_share"))
    if refused_explicit:
        pub_state = "refused"
    elif withheld_explicit:
        pub_state = "withheld"
    elif base is not None:
        pub_state = "conditional" if conditional else "published"
    else:
        pub_state = "unavailable"
    currencies_differ = bool(price_currency and valuation_currency and price_currency.lower() != valuation_currency.lower())
    upside_note = ""
    if currencies_differ:
        upside_note = f"Price currency ({price_currency}) differs from valuation currency ({valuation_currency}); upside is not calculated without a comparable converted value."
    upside = None
    if not suppress_numeric and not currencies_differ:
        upside = _num(valuation.get("base_upside_downside_pct"))
        attract = _as_dict(model.get("investment_attractiveness"))
        if upside is None:
            upside = _num(attract.get("base_upside_downside_pct"))
        if upside is None and base is not None and price not in (None, 0):
            upside = (base / price - 1.0) * 100.0
    evidence_map: dict[str, str] = {}
    for item in _as_list(result.get("evidence")):
        record = _as_dict(item)
        eid = _str_val(record.get("evidence_id"))
        if eid:
            evidence_map[eid] = f"{prefix}evidence-{_slug(eid)}"
    return {
        "prefix": prefix,
        "ticker": ticker,
        "name": name,
        "identity": identity,
        "market": market,
        "valuation": valuation,
        "model": model,
        "withheld": suppress_numeric,
        "pub_state": pub_state,
        "conditional": conditional,
        "price": price,
        "currency": currency,
        "price_currency": price_currency,
        "valuation_currency": valuation_currency,
        "reporting_currency": reporting_currency,
        "currencies_differ": currencies_differ,
        "upside_note": upside_note,
        "base": base,
        "upside": upside,
        "range": valuation_range,
        "evidence_map": evidence_map,
        "cite_numbers": {},
        "cite_next": 1,
        "slug": _slug(ticker).lower(),
    }


def _suppressed_word(ctx: Mapping[str, Any]) -> str:
    state = ctx.get("pub_state")
    if state == "refused":
        return "Refused"
    if state == "withheld":
        return "Withheld"
    return "Withheld" if ctx.get("withheld") else _UNAVAILABLE


def _refusal_reasons(result: Mapping[str, Any]) -> list[str]:
    reasons: list[str] = []

    def add(value: Any) -> None:
        text = _str_val(value)
        if text and text not in reasons:
            reasons.append(text)

    for item in _as_list(result.get("point_estimate_refusal_reasons")):
        add(item)
    valuation = _valuation(result)
    add(valuation.get("refusal_reason"))
    reliability = _as_dict(result.get("valuation_reliability")) or _as_dict(valuation.get("valuation_reliability"))
    for item in _as_list(reliability.get("refusal_reasons")):
        add(item)
    for method in _as_list(_valuation_model(result).get("methods")):
        method_record = _as_dict(method)
        refusal = method_record.get("refusal")
        if isinstance(refusal, str):
            add(refusal)
        elif isinstance(refusal, dict):
            add(refusal.get("reason") or refusal.get("message"))
        for item in _as_list(method_record.get("refusal_reasons")):
            if isinstance(item, dict):
                add(item.get("reason") or item.get("message"))
            else:
                add(item)
    return reasons


def _terminal_growth(result: Mapping[str, Any]) -> float | None:
    fixture = _as_dict(_forecast(result).get("assumptions_fixture"))
    value = _num(fixture.get("terminal_growth"))
    if value is not None:
        return value
    checks = _as_dict(_as_dict(_as_dict(result.get("eligibility")).get("basis")).get("cost_of_capital_reliability")).get("checks")
    value = _num(_as_dict(checks).get("terminal_growth"))
    if value is not None:
        return value
    reliability = _as_dict(result.get("valuation_reliability"))
    value = _num(_as_dict(reliability.get("checks")).get("terminal_growth"))
    if value is not None:
        return value
    for item in _as_list(_forecast(result).get("assumptions")):
        record = _as_dict(item)
        if record.get("metric") == "terminal_growth":
            values = _as_list(record.get("values"))
            value = _num(values[0]) if values else None
            if value is not None:
                return value
    return None


def _terminal_share(result: Mapping[str, Any], ctx: Mapping[str, Any]) -> float | None:
    model = _valuation_model(result)
    value = _num(_as_dict(model.get("terminal_value_dependence")).get("terminal_value_share"))
    if value is not None:
        return value
    value = _num(_as_dict(_valuation(result).get("terminal_value_dependence")).get("terminal_value_share"))
    if value is not None:
        return value
    value = _num(_confidence(result).get("terminal_value_share"))
    if value is not None:
        return value
    for method in _as_list(model.get("methods")):
        value = _num(_as_dict(_as_dict(method).get("outputs")).get("terminal_value_share"))
        if value is not None:
            return value
    return None


_SEVERITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3, "none": 4}


def _warnings(result: Mapping[str, Any], ctx: Mapping[str, Any]) -> list[str]:
    warnings: list[str] = []

    def add(text: Any) -> None:
        value = _str_val(text)
        if value and value not in warnings:
            warnings.append(value)

    eligibility = _as_dict(result.get("eligibility"))
    claims = _as_dict(result.get("claims"))
    if eligibility.get("manual_review_required") is True:
        add("Manual review required before this valuation is used for allocation.")
    conditional = bool(ctx.get("conditional")) or _is_conditional(result)
    if conditional:
        unresolved_items: list[str] = []
        for source in (_as_list(claims.get("unresolved_claims")), _as_list(_as_dict(result.get("claim_bounds")).get("unresolved_items"))):
            for item in source:
                if isinstance(item, str) and item.strip():
                    label = _humanize(item.strip())
                    if label not in unresolved_items:
                        unresolved_items.append(label)
        items_text = f" ({', '.join(unresolved_items)})" if unresolved_items else ""
        if ctx.get("pub_state") in ("withheld", "refused"):
            add(f"Claim bridge is conditional on unresolved claim items{items_text} — the point estimate is not published.")
        elif unresolved_items:
            add(f"Conditional valuation: the published value is conditional on unresolved claim items{items_text}.")
        else:
            add("Conditional valuation: the published value is conditional on unresolved items — see Valuation and Confidence sections.")
    freshness = _freshness(result)
    fresh_status = _str_val(freshness.get("status"))
    if fresh_status and (freshness.get("anchor_may_understate_most_recent_period") is True or "newer" in fresh_status):
        anchor_date = _str_val(freshness.get("anchor_period_end"))
        note = _str_val(freshness.get("note"))
        freshness_text = "Financial freshness: a newer earnings release is not fully incorporated in the financial anchor"
        if anchor_date:
            freshness_text += f" (anchor period ends {anchor_date})"
        freshness_text += "."
        if note:
            freshness_text += f" {_truncate(note, 220)}"
        add(freshness_text)
    adversarial = _as_dict(_forecast(result).get("adversarial_review"))
    verdict = _str_val(adversarial.get("verdict"))
    challenges = _as_list(adversarial.get("material_challenges"))
    high = sum(1 for c in challenges if _as_dict(c).get("severity") == "high")
    if high:
        noun = "challenge requires" if high == 1 else "challenges require"
        add(f"{high} high-severity adversarial {noun} review — see Risks and red flags.")
    elif verdict == "challenged":
        add("Adversarial review challenged key forecast assumptions — see Risks and red flags.")
    coverage = _coverage(result)
    assessed = _num(coverage.get("assessed_fraction"))
    if assessed is not None and assessed < 0.999:
        counts = _as_dict(coverage.get("counts"))
        fully = _fmt_scalar(counts.get("fully_assessed")) if counts.get("fully_assessed") is not None else None
        quantifier = "only " if assessed < 0.8 else ""
        coverage_text = f"Risk coverage: {quantifier}{_fmt_frac_pct(assessed, 1)} of risk rules assessed"
        if fully:
            coverage_text += f" ({fully} fully assessed)"
        coverage_text += " — unassessed risk is not low risk."
        add(coverage_text)
    for item in _as_list(eligibility.get("restrictions")):
        if isinstance(item, str) and item.strip():
            add(f"Allocation restriction: {_flag_label(item)}.")
    if ctx.get("pub_state") == "withheld":
        add("Authoritative point estimate withheld: diagnostic calculations are not published as intrinsic value.")
    elif ctx.get("pub_state") == "refused":
        add("Valuation refused: no publishable point estimate is available; diagnostic figures are not shown as intrinsic value.")
    if ctx.get("pub_state") in ("withheld", "refused"):
        for reason in _refusal_reasons(result)[:8]:
            add(_sentence(reason))
    return warnings


def _cite_badges(ctx: Mapping[str, Any], evidence_ids: Any) -> str:
    badges: list[str] = []
    seen: set[str] = set()
    for raw in _as_list(evidence_ids) if isinstance(evidence_ids, list) else [evidence_ids]:
        eid = _str_val(raw)
        if not eid or eid in seen:
            continue
        seen.add(eid)
        numbers = ctx.get("cite_numbers")  # type: ignore[attr-defined]
        if isinstance(numbers, dict):
            if eid not in numbers:
                numbers[eid] = f"E{ctx.get('cite_next', 1)}"
                ctx["cite_next"] = int(ctx.get("cite_next", 1)) + 1  # type: ignore[attr-defined]
            short_label = str(numbers[eid])
        else:
            short_label = eid
        anchor = ctx["evidence_map"].get(eid)  # type: ignore[attr-defined]
        if anchor:
            badges.append(f'<a class="evidence-badge" href="#{_esc_attr(anchor)}" title="{_esc_attr(eid)}">{_esc_text(short_label)}</a>')
        else:
            badges.append(f'<span class="evidence-badge evidence-badge--unresolved" title="{_esc_attr(eid)}">{_esc_text(short_label)}</span>')
    return " ".join(badges)


def _claim_ids(claim: Mapping[str, Any]) -> Any:
    for key in ("evidence_ids", "supporting_evidence_ids", "evidence_id", "citations"):
        if claim.get(key):
            return claim.get(key)
    return []


def _claim_text(claim: Any) -> str | None:
    if isinstance(claim, str):
        return _str_val(claim)
    record = _as_dict(claim)
    for key in ("statement", "text", "claim"):
        value = _str_val(record.get(key))
        if value:
            return value
    return None


def _claim_li(ctx: Mapping[str, Any], claim: Any) -> str:
    text = _claim_text(claim)
    if not text:
        return ""
    badges = _cite_badges(ctx, _claim_ids(_as_dict(claim))) if isinstance(claim, dict) else ""
    return f"<li>{_esc_text(text)} {badges}</li>".strip()


def _claims_list(ctx: Mapping[str, Any], claims: Any, limit: int = 6) -> str:
    items: list[str] = []
    seen: set[str] = set()
    for claim in _as_list(claims):
        text = _claim_text(claim)
        if not text or text in seen:
            continue
        seen.add(text)
        rendered = _claim_li(ctx, claim)
        if rendered:
            items.append(rendered)
        if len(items) >= limit:
            break
    return f'<ul class="claims">{"".join(items)}</ul>' if items else ""


def _scalar_table(rows: Sequence[tuple[str, str]]) -> str:
    body = "".join(f"<tr><th>{_esc_text(label)}</th><td>{value}</td></tr>" for label, value in rows if value)
    if not body:
        return ""
    return f'<div class="table-wrap"><table><tbody>{body}</tbody></table></div>'


def _dict_scalar_rows(data: Mapping[str, Any], limit: int = 30) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    for key, value in data.items():
        if isinstance(value, (dict, list)) or value is None:
            continue
        rows.append((_humanize(key), _esc_text(_fmt_scalar(value))))
        if len(rows) >= limit:
            break
    return rows


def _svg_num(value: float) -> str:
    return f"{value:.2f}"


def _svg_open(width: int, height: int, title: str) -> str:
    return f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img" aria-label="{_esc_attr(title)}"><title>{_esc_text(title)}</title>'


def _range_svg(ctx: Mapping[str, Any]) -> str:
    if ctx["withheld"]:
        return ""
    valuation_range = _as_dict(ctx["range"])
    plausible = _as_dict(valuation_range.get("plausible_range"))
    low = _num(valuation_range.get("low")) if _num(valuation_range.get("low")) is not None else _num(plausible.get("low"))
    high = _num(valuation_range.get("high")) if _num(valuation_range.get("high")) is not None else _num(plausible.get("high"))
    base = ctx["base"]
    price = ctx["price"]
    price_comparable = not ctx.get("currencies_differ")
    values = [v for v in (low, high, base, price if price_comparable else None, _num(plausible.get("low")), _num(plausible.get("high"))) if v is not None]
    if not values:
        return ""
    lo, hi = min(values), max(values)
    if hi == lo:
        hi = lo + 1.0
    pad = (hi - lo) * 0.08 or 1.0
    lo -= pad
    hi += pad
    width, height, y = 760, 150, 62
    plot_left, plot_right = 30, 730
    plot_w = plot_right - plot_left

    def x_of(v: float) -> float:
        return plot_left + (v - lo) / (hi - lo) * plot_w

    cur = ctx["currency"]
    parts = [_svg_open(width, height, "Valuation range versus market price")]
    # plausible (light) then published (dark) bars
    p_low, p_high = _num(plausible.get("low")), _num(plausible.get("high"))
    if p_low is not None and p_high is not None:
        parts.append(f'<rect x="{_svg_num(x_of(p_low))}" y="{y - 18}" width="{_svg_num(max(2.0, x_of(p_high) - x_of(p_low)))}" height="36" rx="8" fill="#dbeafe"/>')
        parts.append(f'<text x="{_svg_num(x_of(p_low))}" y="{y - 24}" font-size="12" fill="#5b6b82">Plausible low {_esc_text(_fmt_money(p_low, cur))}</text>')
        parts.append(f'<text x="{_svg_num(x_of(p_high))}" y="{y - 24}" font-size="12" fill="#5b6b82" text-anchor="end">Plausible high {_esc_text(_fmt_money(p_high, cur))}</text>')
    if low is not None and high is not None:
        parts.append(f'<rect x="{_svg_num(x_of(low))}" y="{y}" width="{_svg_num(max(2.0, x_of(high) - x_of(low)))}" height="34" rx="8" fill="#1763c2" fill-opacity="0.85"/>')
        parts.append(f'<text x="{_svg_num(x_of(low))}" y="{y + 52}" font-size="12" fill="#5b6b82">Range low {_esc_text(_fmt_money(low, cur))}</text>')
        parts.append(f'<text x="{_svg_num(x_of(high))}" y="{y + 52}" font-size="12" fill="#5b6b82" text-anchor="end">Range high {_esc_text(_fmt_money(high, cur))}</text>')
    if base is not None:
        bx = x_of(base)
        parts.append(f'<path d="M {_svg_num(bx)} {y - 6} L {_svg_num(bx + 8)} {y + 8} L {_svg_num(bx)} {y + 22} L {_svg_num(bx - 8)} {y + 8} Z" fill="#137547"/>')
        parts.append(f'<text x="{_svg_num(bx)}" y="{y - 12}" font-size="13" font-weight="700" fill="#137547" text-anchor="middle">Base {_esc_text(_fmt_money(base, cur))}</text>')
    if price is not None and price_comparable:
        px = x_of(price)
        parts.append(f'<line x1="{_svg_num(px)}" y1="{y - 10}" x2="{_svg_num(px)}" y2="{y + 44}" stroke="#b42318" stroke-width="3"/>')
        parts.append(
            f'<text x="{_svg_num(px)}" y="{y + 68}" font-size="13" font-weight="700" fill="#b42318" text-anchor="middle">Price {_esc_text(_fmt_money(price, ctx.get("price_currency")))}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def _method_svg(ctx: Mapping[str, Any], methods: list) -> str:
    if ctx["withheld"]:
        return ""
    rows = []
    for method in methods:
        record = _as_dict(method)
        if _method_suppression_word(record):
            continue
        outputs = _as_dict(record.get("outputs"))
        value = _num(outputs.get("value_per_share"))
        if value is not None:
            rows.append((str(record.get("template_id") or "method"), value, outputs.get("value_per_share_range")))
    if not rows:
        return ""
    price = ctx["price"]
    price_comparable = not ctx.get("currencies_differ")
    domain_values = [0.0] + [v for _, v, _ in rows] + ([price] if price is not None and price_comparable else [])
    for _label, _value, value_range in rows:
        if isinstance(value_range, list) and len(value_range) == 2:
            for endpoint in (_num(value_range[0]), _num(value_range[1])):
                if endpoint is not None:
                    domain_values.append(endpoint)
    lo = min(domain_values)
    hi = max(domain_values)
    if hi == lo:
        hi = lo + 1.0
    pad = (hi - lo) * 0.08 or 1.0
    lo -= pad
    hi += pad
    width, label_w, plot_w = 760, 210, 470
    height = 70 + len(rows) * 44

    def x_of(v: float) -> float:
        return label_w + (v - lo) / (hi - lo) * plot_w

    zero_x = x_of(0.0)
    parts = [_svg_open(width, height, "Valuation by method versus market price")]
    parts.append(f'<line x1="{_svg_num(zero_x)}" y1="18" x2="{_svg_num(zero_x)}" y2="{height - 12}" stroke="#9aa7ba" stroke-width="1.5"/>')
    for index, (label, value, value_range) in enumerate(rows):
        y = 30 + index * 44
        parts.append(f'<text x="{label_w - 10}" y="{y + 16}" font-size="12" text-anchor="end" fill="#1a2332">{_esc_text(_truncate(_humanize(label), 28))}</text>')
        bar_x = min(zero_x, x_of(value))
        bar_w = max(2.0, abs(x_of(value) - zero_x))
        parts.append(f'<rect x="{_svg_num(bar_x)}" y="{y}" width="{_svg_num(bar_w)}" height="22" rx="4" fill="#1763c2"/>')
        if value >= 0:
            text_x = min(x_of(value) + 8, width - 70)
            text_anchor = "start"
        else:
            text_x = max(x_of(value) - 8, label_w + 2)
            text_anchor = "end"
        parts.append(f'<text x="{_svg_num(text_x)}" y="{y + 16}" font-size="12" text-anchor="{text_anchor}" fill="#1a2332">{_esc_text(_fmt_money(value, ctx["currency"]))}</text>')
        if isinstance(value_range, list) and len(value_range) == 2:
            r_low_raw, r_high_raw = _num(value_range[0]), _num(value_range[1])
            if r_low_raw is not None and r_high_raw is not None:
                r_low, r_high = min(r_low_raw, r_high_raw), max(r_low_raw, r_high_raw)
                parts.append(f'<line x1="{_svg_num(x_of(r_low))}" y1="{y + 30}" x2="{_svg_num(x_of(r_high))}" y2="{y + 30}" stroke="#5b6b82" stroke-width="2"/>')
                parts.append(f'<text x="{_svg_num(x_of(r_low))}" y="{y + 42}" font-size="10" fill="#5b6b82">{r_low:,.2f}–{r_high:,.2f}</text>')
    if price is not None and price_comparable:
        px = x_of(price)
        parts.append(f'<line x1="{_svg_num(px)}" y1="18" x2="{_svg_num(px)}" y2="{height - 12}" stroke="#b42318" stroke-width="3"/>')
        price_label_x = min(max(px, 60.0), width - 60.0)
        parts.append(
            f'<text x="{_svg_num(price_label_x)}" y="14" font-size="12" font-weight="700" fill="#b42318" text-anchor="middle">Price {_esc_text(_fmt_money(price, ctx.get("price_currency")))}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def _history_series(result: Mapping[str, Any]) -> list[tuple[str, float | None, float | None]]:
    indicators = _as_dict(_as_dict(_research(result).get("management_guidance_and_accuracy")).get("historical_indicators"))
    history = _as_list(indicators.get("history"))
    series = []
    for item in history:
        record = _as_dict(item)
        metrics = _as_dict(record.get("metrics"))
        revenue = _num(metrics.get("revenue"))
        ebit = _num(metrics.get("operating_income"))
        if revenue is None and ebit is None:
            continue
        period = _str_val(record.get("period_end")) or "History"
        label = period[:7] if re.match(r"^\d{4}-\d{2}", period) else _truncate(period, 12)
        series.append((label, revenue, ebit))
    return series


def _forecast_rows(result: Mapping[str, Any]) -> list[dict]:
    rows = _as_list(_as_dict(_forecast(result).get("base_forecast")).get("rows"))
    return [r for r in (_as_dict(x) for x in rows) if r]


def _forecast_svg(result: Mapping[str, Any]) -> str:
    history = _history_series(result)
    rows = _forecast_rows(result)
    categories: list[tuple[str, float | None, float | None, bool]] = []
    for label, revenue, ebit in history:
        categories.append((label, revenue, ebit, False))
    for row in rows:
        year = row.get("year")
        label = f"Year {year}" if year is not None else "Forecast"
        revenue = _num(row.get("adjusted_revenue"))
        if revenue is None:
            revenue = _num(row.get("revenue"))
        categories.append((label, revenue, _num(row.get("ebit")), True))
    values = [v for _, rev, ebit, _ in categories for v in (rev, ebit) if v is not None]
    if not categories or not values:
        return ""
    vmin = min([0.0, *values])
    vmax = max([0.0, *values])
    pad = (vmax - vmin) * 0.12 or 1.0
    vmin -= pad
    vmax += pad
    width, height = 760, 310
    left, bottom, plot_h = 80, 250, 185
    step = 620 / max(1, len(categories))
    bar_w = max(10.0, step * 0.55)

    def y_of(value: float) -> float:
        return bottom - (value - vmin) / (vmax - vmin) * plot_h

    zero_y = y_of(0.0)
    parts = [_svg_open(width, height, "Historical and forecast revenue and EBIT")]
    parts.append(
        '<defs><pattern id="fc-hatch" patternUnits="userSpaceOnUse" width="8" height="8" patternTransform="rotate(45)"><rect width="8" height="8" fill="#93c5fd"/><line x1="0" y1="0" x2="0" y2="8" stroke="#1763c2" stroke-width="2"/></pattern></defs>'
    )
    for frac in (0.0, 0.5, 1.0):
        grid_value = vmin + frac * (vmax - vmin)
        y = y_of(grid_value)
        parts.append(f'<line x1="{left}" y1="{_svg_num(y)}" x2="700" y2="{_svg_num(y)}" stroke="#d5dde8"/>')
        parts.append(f'<text x="{left - 6}" y="{_svg_num(y + 4)}" font-size="11" fill="#5b6b82" text-anchor="end">{_esc_text(_fmt_general(grid_value))}</text>')
    parts.append(f'<line x1="{left}" y1="{_svg_num(zero_y)}" x2="700" y2="{_svg_num(zero_y)}" stroke="#5b6b82" stroke-width="1.5"/>')
    segments: list[list[tuple[float, float]]] = []
    current_segment: list[tuple[float, float]] = []
    for index, (label, revenue, ebit, is_forecast) in enumerate(categories):
        cx = left + step * index + step / 2
        if revenue is not None:
            bar_top = min(y_of(revenue), zero_y)
            bar_height = max(1.0, abs(y_of(revenue) - zero_y))
            fill = "url(#fc-hatch)" if is_forecast else "#1763c2"
            parts.append(f'<rect x="{_svg_num(cx - bar_w / 2)}" y="{_svg_num(bar_top)}" width="{_svg_num(bar_w)}" height="{_svg_num(bar_height)}" fill="{fill}"/>')
        if ebit is not None:
            current_segment.append((cx, y_of(ebit)))
        else:
            if len(current_segment) >= 2:
                segments.append(current_segment)
            current_segment = []
        parts.append(f'<text x="{_svg_num(cx)}" y="{bottom + 18}" font-size="11" fill="#5b6b82" text-anchor="middle">{_esc_text(label)}</text>')
    if len(current_segment) >= 2:
        segments.append(current_segment)
    for segment in segments:
        point_str = " ".join(f"{_svg_num(x)},{_svg_num(y)}" for x, y in segment)
        parts.append(f'<polyline points="{point_str}" fill="none" stroke="#137547" stroke-width="3"/>')
    for index, (_label, _rev, ebit, _fc) in enumerate(categories):
        if ebit is not None:
            cx = left + step * index + step / 2
            parts.append(f'<circle cx="{_svg_num(cx)}" cy="{_svg_num(y_of(ebit))}" r="4" fill="#137547"/>')
    parts.append(f'<text x="{left}" y="24" font-size="12" fill="#1763c2">■ Revenue (bars; hatched = forecast)</text>')
    parts.append(f'<text x="{left + 260}" y="24" font-size="12" fill="#137547">● EBIT (line)</text>')
    _curr_label = _str_val(_as_dict(result.get("identity")).get("reporting_currency")) or "reporting currency"
    parts.append(f'<text x="{left}" y="{height - 8}" font-size="11" fill="#5b6b82">Historical (solid) versus forecast (hatched) as stored, {_esc_text(_curr_label)}.</text>')
    parts.append("</svg>")
    return "".join(parts)


def _line_svg(title: str, series: list[tuple[str, list[float | None]]], fmt: str = "pct") -> str:
    points_all = [v for _, vals in series for v in vals if v is not None]
    if not points_all:
        return ""
    lo, hi = min(points_all), max(points_all)
    if hi == lo:
        hi = lo + 0.01
    pad = (hi - lo) * 0.15 or 0.01
    lo -= pad
    hi += pad
    width, height, left, bottom, plot_h, plot_w = 700, 230, 70, 175, 120, 560
    parts = [_svg_open(width, height, title)]
    for frac in (0.0, 1.0):
        y = bottom - frac * plot_h
        val = lo + frac * (hi - lo)
        label = f"{val * 100:.1f}%" if fmt == "pct" else _fmt_general(val)
        parts.append(f'<line x1="{left}" y1="{_svg_num(y)}" x2="{_svg_num(left + plot_w)}" y2="{_svg_num(y)}" stroke="#d5dde8"/>')
        parts.append(f'<text x="{left - 6}" y="{_svg_num(y + 4)}" font-size="11" fill="#5b6b82" text-anchor="end">{_esc_text(label)}</text>')
    colors = ["#1763c2", "#8a6100", "#137547"]
    for s_index, (label, vals) in enumerate(series):
        pts = []
        n = max(1, len(vals) - 1)
        for i, v in enumerate(vals):
            if v is None:
                continue
            x = left + (i / n) * plot_w
            y = bottom - (v - lo) / (hi - lo) * plot_h
            pts.append((x, y))
        if len(pts) >= 2:
            point_str = " ".join(f"{_svg_num(x)},{_svg_num(y)}" for x, y in pts)
            parts.append(f'<polyline points="{point_str}" fill="none" stroke="{colors[s_index % len(colors)]}" stroke-width="3"/>')
        for x, y in pts:
            parts.append(f'<circle cx="{_svg_num(x)}" cy="{_svg_num(y)}" r="3.5" fill="{colors[s_index % len(colors)]}"/>')
        parts.append(f'<text x="{left + s_index * 180}" y="20" font-size="12" fill="{colors[s_index % len(colors)]}">● {_esc_text(label)}</text>')
    parts.append(f'<text x="{left}" y="{height - 8}" font-size="11" fill="#5b6b82">Period 1 to period {max((len(v) for _, v in series), default=0)}.</text>')
    parts.append("</svg>")
    return "".join(parts)


def _tornado_svg(drivers: list[dict], base: float | None) -> str:
    rows = []
    for raw in drivers:
        record = _as_dict(raw)
        value = _num(record.get("value"))
        if value is not None:
            rows.append((str(record.get("driver") or record.get("input") or "driver"), value, _num(record.get("value_change"))))
    if not rows or base is None:
        return ""
    rows.sort(key=lambda item: abs(item[1] - base), reverse=True)
    values = [v for _, v, _ in rows] + [base]
    lo, hi = min(values), max(values)
    pad = (hi - lo) * 0.1 or 1.0
    lo -= pad
    hi += pad
    width, label_w, plot_w = 760, 220, 430
    height = 60 + len(rows) * 40
    parts = [_svg_open(width, height, "Tornado chart of value drivers versus base value")]

    def x_of(v: float) -> float:
        return label_w + (v - lo) / (hi - lo) * plot_w

    bx = x_of(base)
    for index, (label, value, change) in enumerate(rows):
        y = 24 + index * 40
        parts.append(f'<text x="{label_w - 10}" y="{y + 15}" font-size="12" text-anchor="end">{_esc_text(_truncate(_humanize(label), 30))}</text>')
        x1, x2 = min(bx, x_of(value)), max(bx, x_of(value))
        color = "#137547" if value >= base else "#b42318"
        parts.append(f'<rect x="{_svg_num(x1)}" y="{y}" width="{_svg_num(max(2.0, x2 - x1))}" height="20" rx="4" fill="{color}"/>')
        change_text = f" ({change:+,.2f})" if change is not None else ""
        parts.append(
            f'<text x="{_svg_num(x_of(value) + (8 if value >= base else -8))}" y="{y + 15}" font-size="12" text-anchor="{"start" if value >= base else "end"}">{_esc_text(f"{value:,.2f}" + change_text)}</text>'
        )
    parts.append(f'<line x1="{_svg_num(bx)}" y1="16" x2="{_svg_num(bx)}" y2="{height - 10}" stroke="#1a2332" stroke-width="2" stroke-dasharray="5 3"/>')
    parts.append(f'<text x="{_svg_num(bx)}" y="{height - 2}" font-size="11" text-anchor="middle">Base {_esc_text(f"{base:,.2f}")}</text>')
    parts.append("</svg>")
    return "".join(parts)


_MONEY_KEYS = {
    "assets",
    "buybacks",
    "capex",
    "cash_and_equivalents",
    "cash_and_investments",
    "cash_taxes_paid",
    "depreciation_amortization",
    "diluted_shares",
    "dividends_paid",
    "ebit",
    "equity",
    "free_cash_flow",
    "income_tax_expense",
    "interest_expense",
    "net_debt",
    "net_income",
    "operating_cash_flow",
    "operating_income",
    "payables",
    "preferred_stock",
    "pretax_income",
    "prior_revenue",
    "receivables",
    "revenue",
    "sbc",
    "shares_outstanding",
    "short_term_investments",
    "stockholders_equity",
    "total_assets",
    "total_debt",
}

_FRACTION_KEYS = {
    "capex_intensity",
    "cash_tax_rate",
    "debt_to_assets",
    "ebit_margin",
    "equity_ratio",
    "fcf_margin",
    "net_margin",
    "ocf_margin",
    "operating_margin",
    "revenue_growth",
    "revenue_growth_yoy",
}


def _is_fraction_metric(key: str) -> bool:
    k = key.lower()
    if k == "cash_conversion":
        return False
    if k in _FRACTION_KEYS:
        return True
    return k.endswith(("_margin", "_pct_revenue", "_ratio", "_growth", "_yield", "_intensity")) or "_to_" in k


def _is_money_metric(key: str) -> bool:
    return key.lower() in _MONEY_KEYS


def _fmt_metric_value(key: str, value: Any, currency: str | None = None) -> str:
    number = _num(value)
    if number is None:
        return _UNAVAILABLE
    k = key.lower()
    if k == "cash_conversion":
        return f"{number:.2f}×"
    if _is_money_metric(k):
        amount = f"{number:,.0f}"
        return f"{amount} {currency}" if currency else amount
    if _is_fraction_metric(k):
        return _fmt_frac_pct(number, 1)
    return _fmt_general(number)


_PERIOD_ALIASES = {
    "assets": "total_assets",
    "equity": "stockholders_equity",
    "prior_revenue": "revenue",
}

_RATIO_COMPONENTS = {
    "operating_margin": ("operating_income", "revenue"),
    "net_margin": ("net_income", "revenue"),
    "ocf_margin": ("operating_cash_flow", "revenue"),
    "fcf_margin": ("operating_cash_flow", "capex"),
    "cash_conversion": ("operating_cash_flow", "net_income"),
    "debt_to_assets": ("total_debt", "total_assets"),
    "equity_ratio": ("stockholders_equity", "total_assets"),
    "capex_intensity": ("capex", "revenue"),
    "revenue_growth_yoy": ("revenue",),
    "ebit_margin": ("operating_income", "revenue"),
}


def _metric_period_label(key: str, periods: Mapping[str, Any], metrics: Mapping[str, Any] | None = None) -> str:
    k = key.lower()
    direct = _str_val(periods.get(k))
    if direct is None:
        alias = _PERIOD_ALIASES.get(k)
        if alias:
            direct = _str_val(periods.get(alias))
    if direct is not None:
        return _period_label(direct)
    components = _RATIO_COMPONENTS.get(k, ())
    component_periods = [_str_val(periods.get(c)) for c in components]
    known = [p for p in component_periods if p]
    if known and all(p == known[0] for p in known) and len(known) == len(components):
        return _period_label(known[0])
    if known and len(set(known)) > 1:
        return "Mixed periods"
    if metrics is not None and k in ("free_cash_flow", "fcf_margin") and _str_val(metrics.get("fcf_margin_suppressed_reason")):
        return "Mixed periods"
    return _UNAVAILABLE


def _overview_section(result: Mapping[str, Any], ctx: Mapping[str, Any], level: int) -> str:
    prefix = ctx["prefix"]
    confidence = _confidence(result)
    eligibility = _as_dict(result.get("eligibility"))
    score = _num(confidence.get("overall_score_0_100"))
    label = _str_val(confidence.get("confidence_label"))
    valuation_range = _as_dict(ctx["range"])
    range_low = _num(valuation_range.get("low"))
    range_high = _num(valuation_range.get("high"))
    cards: list[str] = []
    cards.append(
        f'<div class="card"><div class="label">Market price</div><div class="value">{_esc_text(_fmt_money(ctx["price"], ctx.get("price_currency")))}</div>'
        f'<div class="sub">{_esc_text(_join_present([_str_val(ctx["market"].get("latest_market_date"))]))}</div></div>'
    )
    if ctx["withheld"]:
        suppressed_word = _suppressed_word(ctx)
        suppressed_sub = "No publishable point estimate (see reasons below)" if ctx.get("pub_state") == "refused" else "Diagnostic only — not published as intrinsic value"
        cards.append(
            f'<div class="card"><div class="label">Base value (per share)</div><div class="value warn">{_esc_text(suppressed_word)}</div><div class="sub">{_esc_text(suppressed_sub)}</div></div>'
        )
        cards.append(f'<div class="card"><div class="label">Upside / downside</div><div class="value warn">{_esc_text(suppressed_word)}</div><div class="sub">{_esc_text(suppressed_sub)}</div></div>')
    else:
        cards.append(
            f'<div class="card"><div class="label">Base value (per share)</div><div class="value">{_esc_text(_fmt_money(ctx["base"], ctx["currency"]))}</div><div class="sub">Published base case</div></div>'
        )
        upside = ctx["upside"]
        cls = "pos" if isinstance(upside, (int, float)) and upside >= 0 else ("neg" if isinstance(upside, (int, float)) else "")
        cards.append(
            f'<div class="card"><div class="label">Upside / downside</div><div class="value {cls}">{_esc_text(_fmt_pct_points(upside, 1))}</div><div class="sub">{_esc_text(ctx.get("upside_note") or "Base value versus market price")}</div></div>'
        )
    if range_low is not None and range_high is not None and not ctx["withheld"]:
        range_text = f"{_fmt_money(range_low, ctx['currency'])} – {_fmt_money(range_high, ctx['currency'])}"
    else:
        range_text = _suppressed_word(ctx) if ctx["withheld"] else _UNAVAILABLE
    cards.append(
        f'<div class="card"><div class="label">Valuation range</div><div class="value" style="font-size:1.05rem">{_esc_text(range_text)}</div><div class="sub">See Valuation section for basis</div></div>'
    )
    if score is not None:
        cards.append(
            f'<div class="card"><div class="label">Confidence</div><div class="value">{_esc_text(_fmt_general(score))}</div><div class="sub">{_esc_text(label or "")} confidence (score /100)</div></div>'
        )
    # Review status card
    if ctx["withheld"]:
        review_html = f'<div class="card"><div class="label">Review status</div><div class="value warn" style="font-size:1.1rem">{_esc_text(_suppressed_word(ctx))}</div><div class="sub">Point estimate not publishable</div></div>'
    elif eligibility.get("manual_review_required") is True:
        review_html = (
            '<div class="card"><div class="label">Review status</div><div class="value warn" style="font-size:1.1rem">Manual review</div><div class="sub">Required before allocation use</div></div>'
        )
    elif ctx.get("conditional"):
        review_html = '<div class="card"><div class="label">Review status</div><div class="value warn" style="font-size:1.1rem">Conditional</div><div class="sub">See warnings below</div></div>'
    elif eligibility:
        review_html = '<div class="card"><div class="label">Review status</div><div class="value" style="font-size:1.1rem">See Confidence</div><div class="sub">Eligibility flags in Confidence section</div></div>'
    else:
        review_html = ""
    if review_html:
        cards.append(review_html)
    warnings = _warnings(result, ctx)
    banner = ""
    if warnings:
        shown = warnings[:8]
        items = "".join(f"<li>{_esc_text(w)}</li>" for w in shown)
        extra = f'<p class="muted">+{len(warnings) - len(shown)} further warnings in the Valuation, Risks and Confidence sections.</p>' if len(warnings) > len(shown) else ""
        banner = f'<div class="banner" role="note"><h3>Material warnings</h3><ul>{items}</ul>{extra}</div>'
    # Thesis / counter-thesis short form
    research = _research(result)
    synthesis = _as_list(research.get("synthesis_claims"))
    if not synthesis:
        _outputs = _as_dict(_as_dict(research.get("ai_roles")).get("outputs"))
        _synth = _as_dict(_outputs.get("synthesis"))
        synthesis = _as_list(_synth.get("claims"))
    thesis_html = _claims_list(ctx, synthesis, limit=3)
    adversarial = _as_dict(_forecast(result).get("adversarial_review"))
    counter = _str_val(adversarial.get("strongest_counter_thesis"))
    counter_html = f"<h3>Strongest counter-thesis</h3><p>{_esc_text(counter)}</p>" if counter else ""
    # KPI cards
    financial_position = _as_dict(research.get("financial_position"))
    facts = _as_dict(financial_position.get("facts"))
    metrics = _as_dict(financial_position.get("metrics"))
    display_unit, _suffix, _scale_label = _amount_unit_info(result)
    kpi_specs = [
        ("Revenue", facts.get("revenue"), "money", "revenue"),
        ("Operating income", facts.get("operating_income"), "money", "operating_income"),
        ("Net income", facts.get("net_income"), "money", "net_income"),
        ("Operating cash flow", facts.get("operating_cash_flow"), "money", "operating_cash_flow"),
        ("Revenue growth (YoY)", metrics.get("revenue_growth_yoy"), "frac", "revenue_growth_yoy"),
        ("Operating margin", facts.get("operating_margin", metrics.get("operating_margin")), "frac", "operating_margin"),
        ("Net margin", metrics.get("net_margin"), "frac", "net_margin"),
        ("Cash conversion", metrics.get("cash_conversion"), "ratio", "cash_conversion"),
        ("Free cash flow", metrics.get("free_cash_flow"), "money", "free_cash_flow"),
        ("Debt to assets", metrics.get("debt_to_assets"), "frac", "debt_to_assets"),
    ]
    periods = _as_dict(_as_dict(result.get("financial_data_quality")).get("metric_periods"))
    if not periods:
        periods = _as_dict(facts.get("_metric_periods"))
    kpi_items: list[str] = []
    kpi_periods: list[str] = []
    for label_text, raw, kind, source_key in kpi_specs:
        if _num(raw) is None:
            continue
        if kind == "money":
            value_text = _fmt_general(raw) + (f" {display_unit}" if display_unit else "")
        elif kind == "frac":
            value_text = _fmt_frac_pct(raw, 1)
        else:
            value_text = f"{float(raw):.2f}×"  # type: ignore[arg-type]
        kpi_items.append(f'<li><div class="k">{_esc_text(label_text)}</div><div class="v">{_esc_text(value_text)}</div></li>')
        period_label = _metric_period_label(source_key, periods, metrics)
        if period_label != _UNAVAILABLE:
            kpi_periods.append(f"{label_text}: {period_label}")
        if len(kpi_items) >= 6:
            break
    kpi_html = f'<ul class="kpi-list">{"".join(kpi_items)}</ul>' if kpi_items else ""
    period_note = ""
    if kpi_periods:
        period_note = '<p class="muted">KPI periods: ' + _esc_text(_join_present(kpi_periods)) + " (see Business and financials).</p>"
    range_svg = _range_svg(ctx)
    if range_svg:
        if ctx.get("currencies_differ"):
            range_caption = (
                "Published valuation range (dark) and combined plausible range (light) versus base value. "
                "Market price is shown separately in its own currency; the price marker is omitted because price and valuation currencies differ."
            )
        else:
            range_caption = "Published valuation range (dark) and combined plausible range (light) versus market price and base value."
        range_chart = f'<figure class="chart">{range_svg}<figcaption>{_esc_text(range_caption)}</figcaption></figure>'
    else:
        range_chart = ""
    if ctx.get("pub_state") == "withheld":
        status_text = "Withheld (diagnostic only)"
    elif ctx.get("pub_state") == "refused":
        status_text = "Refused"
    elif ctx.get("pub_state") == "conditional":
        status_text = _humanize(ctx["valuation"].get("valuation_status")) if _str_val(ctx["valuation"].get("valuation_status")) else "Conditional"
    elif ctx["base"] is not None:
        status_text = "Published base case"
    else:
        status_text = _UNAVAILABLE
    body = (
        f'<section class="panel" id="{prefix}overview"><h{level}>Overview</h{level}>'
        f'<p class="muted"><strong>{_esc_text(ctx["name"])}</strong> ({_esc_text(ctx["ticker"])})'
        + (f" · As of {_esc_text(_str_val(result.get('as_of')) or '')}" if _str_val(result.get("as_of")) else "")
        + f" · Valuation status: {_esc_text(status_text)}</p>"
        f'<div class="cards">{"".join(cards)}</div>{range_chart}{banner}'
        + (f"<h3>Investment thesis (summary)</h3>{thesis_html}" if thesis_html else "")
        + counter_html
        + kpi_html
        + period_note
        + "</section>"
    )
    return body


def _thesis_section(result: Mapping[str, Any], ctx: Mapping[str, Any], level: int) -> str:
    research = _research(result)
    business = _as_dict(research.get("business_model"))
    classification = _str_val(business.get("classification"))
    summary = _str_val(business.get("summary"))
    tags = _as_list(business.get("tags"))
    synthesis = _as_list(research.get("synthesis_claims"))
    if not synthesis:
        outputs = _as_dict(_as_dict(research.get("ai_roles")).get("outputs"))
        synth = _as_dict(outputs.get("synthesis"))
        synthesis = _as_list(synth.get("claims"))
    adversarial = _as_dict(_forecast(result).get("adversarial_review"))
    counter = _str_val(adversarial.get("strongest_counter_thesis"))
    challenges = [c for c in (_as_dict(x) for x in _as_list(adversarial.get("material_challenges")))]
    challenges.sort(key=lambda c: _SEVERITY_RANK.get(str(c.get("severity") or "medium").lower(), 2))
    if not (classification or summary or synthesis or counter or challenges):
        return ""
    parts = [f'<section class="panel" id="{ctx["prefix"]}thesis"><h{level}>Investment thesis</h{level}>']
    if classification:
        tag_text = _join_present([str(t) for t in tags if isinstance(t, str)], ", ")
        parts.append(f"<p><strong>Business classification:</strong> {_esc_text(classification)}" + (f' <span class="muted">({_esc_text(tag_text)})</span>' if tag_text else "") + "</p>")
    if summary:
        parts.append(f"<p>{_esc_text(summary)}</p>")
    claims_html = _claims_list(ctx, synthesis, limit=6)
    if claims_html:
        parts.append(f"<h3>Synthesis claims</h3>{claims_html}")
    if counter:
        parts.append(f"<h3>Strongest counter-thesis</h3><p>{_esc_text(counter)}</p>")
    if challenges:
        items = []
        for challenge in challenges[:3]:
            metric = _esc_text(_humanize(challenge.get("assumption_metric") or "challenge"))
            severity = _esc_text(challenge.get("severity") or "medium")
            text = _esc_text(_truncate(challenge.get("challenge") or "", 320))
            badges = _cite_badges(ctx, challenge.get("evidence_ids") or [])
            items.append(f'<li><span class="badge warn">{severity}</span> <strong>{metric}:</strong> {text} {badges}</li>')
        parts.append(f"<h3>Material challenges</h3><ul>{''.join(items)}</ul>")
    parts.append("</section>")
    return "".join(parts)


def _fact_value(raw: Any) -> float | None:
    if isinstance(raw, dict):
        for key in ("value", "standard_value"):
            number = _num(raw.get(key))
            if number is not None:
                return number
        return None
    return _num(raw)


def _business_section(result: Mapping[str, Any], ctx: Mapping[str, Any], level: int) -> str:
    research = _research(result)
    financial_position = _as_dict(research.get("financial_position"))
    facts = _as_dict(financial_position.get("facts"))
    metrics = _as_dict(financial_position.get("metrics"))
    rows = _forecast_rows(result)
    assumptions = _as_list(_forecast(result).get("assumptions"))
    history = _history_series(result)
    if not (facts or metrics or rows or assumptions or history):
        return ""
    periods = _as_dict(_as_dict(result.get("financial_data_quality")).get("metric_periods"))
    if not periods:
        periods = _as_dict(facts.get("_metric_periods"))
    currency = _str_val(ctx.get("reporting_currency")) or ""
    display_unit, _unit_suffix, scale_label = _amount_unit_info(result)
    parts = [f'<section class="panel" id="{ctx["prefix"]}financials"><h{level}>Business and financials</h{level}>']
    business = _as_dict(research.get("business_model"))
    if _str_val(business.get("classification")):
        parts.append(f"<p><strong>Classification:</strong> {_esc_text(business.get('classification'))}</p>")
    fact_rows = []
    for key in facts:
        if key.startswith("_"):
            continue
        value = _fact_value(facts.get(key))
        if value is None:
            continue
        period_label = _metric_period_label(key, periods, metrics)
        display_value = _fmt_metric_value(key, value, display_unit)
        fact_rows.append(f'<tr><td>{_esc_text(_humanize(key))}</td><td class="n">{_esc_text(display_value)}</td><td>{_esc_text(period_label)}</td></tr>')
    if fact_rows:
        unit_text = _esc_text(display_unit) if display_unit else _esc_text(currency or "reporting currency")
        parts.append(
            '<h3>Financial snapshot</h3><div class="table-wrap"><table><thead><tr><th>Metric</th><th class="n">Value</th><th>Period</th></tr></thead>'
            f"<tbody>{''.join(fact_rows)}</tbody></table></div>"
            f'<p class="muted">Monetary values are in {unit_text} ({_esc_text(scale_label)}); margins and ratios are percentages and are not currency amounts. Periods come from the stored metric periods (TTM = trailing twelve months, Annual = latest annual period).</p>'
        )
    metric_rows = []
    for key, raw in metrics.items():
        if key.endswith("suppressed_reason"):
            continue
        if _num(raw) is None:
            continue
        period_label = _metric_period_label(key, periods, metrics)
        metric_rows.append(f'<tr><td>{_esc_text(_humanize(key))}</td><td class="n">{_esc_text(_fmt_metric_value(key, raw, display_unit))}</td><td>{_esc_text(period_label)}</td></tr>')
    if metric_rows:
        parts.append(
            f'<h3>Financial ratios</h3><div class="table-wrap"><table><thead><tr><th>Ratio</th><th class="n">Value</th><th>Period</th></tr></thead><tbody>{"".join(metric_rows)}</tbody></table></div>'
        )
        suppressed = _str_val(metrics.get("fcf_margin_suppressed_reason"))
        if suppressed:
            parts.append(f'<p class="muted">Free cash flow margin: {_UNAVAILABLE} — {_esc_text(_sentence(suppressed))}.</p>')
        mix = _str_val(metrics.get("period_mix_warning"))
        if mix:
            parts.append(f'<p class="muted">{_esc_text(_sentence(mix))}.</p>')
    chart = _forecast_svg(result)
    if chart:
        parts.append(
            f'<figure class="chart">{chart}<figcaption>Historical revenue and EBIT (solid) with base-case forecast (hatched bars). The EBIT line breaks at missing periods. Forecast values are in the table below.</figcaption></figure>'
        )
    if history:
        hist_rows = "".join(
            f'<tr><td>{_esc_text(label)}</td><td class="n">{_esc_text(_fmt_general(revenue))}</td><td class="n">{_esc_text(_fmt_general(ebit))}</td></tr>' for label, revenue, ebit in history
        )
        parts.append(
            '<h3>Historical data</h3><div class="table-wrap"><table><thead><tr><th>Period</th><th class="n">Revenue</th><th class="n">EBIT</th></tr></thead>'
            f"<tbody>{hist_rows}</tbody></table></div>"
            f'<p class="muted">Historical values as stored ({_esc_text(display_unit or currency or "reporting currency as stored")}).</p>'
        )
    if rows:
        f_rows = []
        for row in rows:
            revenue = _num(row.get("adjusted_revenue")) if _num(row.get("adjusted_revenue")) is not None else _num(row.get("revenue"))
            ebit = _num(row.get("ebit"))
            growth = _num(row.get("revenue_growth"))
            margin = _num(row.get("ebit_margin"))
            fcff = _num(row.get("fcff"))
            f_rows.append(
                f"<tr><td>Year {_esc_text(row.get('year') if row.get('year') is not None else '')}</td>"
                f'<td class="n">{_esc_text(_fmt_general(revenue))}</td><td class="n">{_esc_text(_fmt_general(ebit))}</td>'
                f'<td class="n">{_esc_text(_fmt_frac_pct(growth, 1))}</td><td class="n">{_esc_text(_fmt_frac_pct(margin, 1))}</td>'
                f'<td class="n">{_esc_text(_fmt_general(fcff))}</td></tr>'
            )
        parts.append(
            '<h3>Base forecast</h3><div class="table-wrap"><table><thead><tr><th>Period</th><th class="n">Revenue</th><th class="n">EBIT</th><th class="n">Revenue growth</th><th class="n">EBIT margin</th><th class="n">FCFF</th></tr></thead>'
            f"<tbody>{''.join(f_rows)}</tbody></table></div>"
            f'<p class="muted">Forecast amounts use the stored reporting unit ({_esc_text(display_unit or currency or "reporting currency as stored")}; {_esc_text(scale_label)}); growth and margin are fractions of the row values.</p>'
        )
    # Forecast assumptions table (compact; rationale lives in appendix)
    assumption_rows = []
    for item in assumptions[:12]:
        record = _as_dict(item)
        metric = _str_val(record.get("metric")) or _str_val(record.get("assumption_id"))
        values = _as_list(record.get("values"))
        if not metric:
            continue
        formatted = []
        for v in values[:6]:
            number = _num(v)
            if number is None:
                continue
            formatted.append(_fmt_frac_pct(number, 1) if abs(number) <= 2 else _fmt_general(number))
        badges = _cite_badges(ctx, record.get("evidence_ids") or [])
        assumption_rows.append(
            f"<tr><td>{_esc_text(_humanize(metric))}</td><td>{_esc_text(', '.join(formatted) or _UNAVAILABLE)}</td><td>{_esc_text(_humanize(record.get('confidence')) if _str_val(record.get('confidence')) else _UNAVAILABLE)}</td><td>{badges}</td></tr>"
        )
    if not assumption_rows:
        fixture = _as_dict(_forecast(result).get("assumptions_fixture"))
        fixture_assumptions = _as_dict(fixture.get("assumptions"))
        for metric, values in fixture_assumptions.items():
            if not isinstance(values, list):
                continue
            formatted = [_fmt_frac_pct(v, 1) if _num(v) is not None and abs(float(v)) <= 2 else _fmt_general(v) for v in values[:6]]  # type: ignore[arg-type]
            assumption_rows.append(f"<tr><td>{_esc_text(_humanize(metric))}</td><td>{_esc_text(', '.join(formatted))}</td><td>{_UNAVAILABLE}</td><td></td></tr>")
    if assumption_rows:
        parts.append(
            '<h3>Forecast assumptions</h3><div class="table-wrap"><table><thead><tr><th>Assumption</th><th>Values by forecast year</th><th>Confidence</th><th>Evidence</th></tr></thead>'
            f"<tbody>{''.join(assumption_rows)}</tbody></table></div>"
        )
    parts.append("</section>")
    return "".join(parts)


def _dependencies_section(result: Mapping[str, Any], ctx: Mapping[str, Any], level: int) -> str:
    deps = _as_dict(result.get("dependencies"))
    _labels, edges = _extract_dependency_edges(result)
    figure_raw = render_dependency_figure(result)
    # The investor HTML layer humanizes machine identifiers in prose and
    # tooltips (the existing convention for every other section); the
    # diagram's structure and data are unchanged.
    figure = _humanize_tokens(figure_raw) if figure_raw else ""
    isolated = _as_dict(result.get("isolated_factor_valuations"))
    impacts = _as_dict(result.get("dependency_value_impacts"))
    coverage = _as_dict(deps.get("coverage"))
    dependency_summary = _as_dict(result.get("dependency_summary"))
    if not (deps or edges or figure or isolated or impacts or coverage):
        return ""

    def _dep_label(value: Any) -> str:
        text = _truncate(str(value or ""), 160)
        if "_" in text:
            return _humanize_tokens(text.replace(".", " "))
        return text

    def _coverage_count(*keys: str) -> Any:
        for source in (coverage, dependency_summary):
            for key in keys:
                if source.get(key) is not None:
                    return source.get(key)
        return None

    parts = [f'<section class="panel" id="{ctx["prefix"]}dependencies"><h{level}>Economic dependencies</h{level}>']

    # Concise summary: recorded lifecycle counts where available, otherwise
    # counts derived from the extracted edges (never invented zeros beyond
    # the edges actually present).
    summary_bits: list[str] = []
    quantified_from_edges = sum(1 for edge in edges if edge.get("quantified"))
    active_from_edges = sum(1 for edge in edges if edge.get("active") is True)
    discovered = _coverage_count("discovered_edges")
    if discovered is not None:
        summary_bits.append(f"{_fmt_scalar(discovered)} discovered")
    accepted = _coverage_count("validated_edges", "accepted_edges")
    if accepted is not None:
        summary_bits.append(f"{_fmt_scalar(accepted)} validated/accepted")
    quantified = _coverage_count("quantitative_edges", "quantified_dependencies", "quantified_edges")
    if quantified is not None:
        summary_bits.append(f"{_fmt_scalar(quantified)} quantified")
    elif edges:
        summary_bits.append(f"{quantified_from_edges} quantified")
    qualitative = _coverage_count("qualitative_edges")
    if qualitative is not None:
        summary_bits.append(f"{_fmt_scalar(qualitative)} qualitative")
    elif edges:
        summary_bits.append(f"{len(edges) - quantified_from_edges} qualitative")
    compiled_active = _coverage_count("compiled_active_dependencies")
    if compiled_active is not None:
        summary_bits.append(f"{_fmt_scalar(compiled_active)} compiled active")
    elif edges:
        summary_bits.append(f"{active_from_edges} active")
    affecting_valuation = _coverage_count("dependencies_affecting_valuation", "compiled_active_quantitative_affecting_valuation")
    if affecting_valuation is not None:
        summary_bits.append(f"{_fmt_scalar(affecting_valuation)} affecting valuation")
    material_inactive = _coverage_count("material_inactive_dependencies", "material_inactive_blocked_edges")
    if material_inactive is not None:
        summary_bits.append(f"{_fmt_scalar(material_inactive)} material inactive")
    if summary_bits:
        parts.append(f'<p class="muted">Dependency summary: {_esc_text(" · ".join(summary_bits))}.</p>')

    if figure:
        parts.append(figure)

    if edges:
        rows: list[str] = []
        for edge in edges[:12]:
            active = edge.get("active")
            active_text = _fmt_bool(active) if isinstance(active, bool) else _UNAVAILABLE
            sensitivity_text = _humanize_tokens(_truncate(edge.get("sensitivity_text") or "", 160)) or _UNAVAILABLE
            mechanism_text = _humanize_tokens(_truncate(edge.get("mechanism") or "", 300)) or _UNAVAILABLE
            method_text = _humanize(edge.get("method")) if _str_val(edge.get("method")) else _UNAVAILABLE
            rows.append(
                f"<tr><td>{_esc_text(_dep_label(edge.get('financial_line') or edge.get('target_label')))}</td>"
                f"<td>{_esc_text(_dep_label(edge.get('source_label') or edge.get('source_id')))}</td>"
                f"<td>{_esc_text(_humanize(edge.get('direction') or 'ambiguous'))}</td>"
                f"<td>{_esc_text(method_text)}</td>"
                f"<td>{_esc_text(_fmt_bool(bool(edge.get('quantified'))))}</td>"
                f"<td>{_esc_text(active_text)}</td>"
                f"<td>{_esc_text(sensitivity_text)}</td>"
                f"<td>{_esc_text(mechanism_text)}</td></tr>"
            )
        parts.append(
            '<h3>Dependency edges</h3><div class="table-wrap"><table><thead><tr><th>Financial line</th><th>Driver / factor</th>'
            '<th>Direction</th><th>Method</th><th>Quantified</th><th>Active</th><th>Sensitivity</th><th>Mechanism</th></tr></thead>'
            f"<tbody>{''.join(rows)}</tbody></table></div>"
        )
        if len(edges) > 12:
            parts.append(f'<p class="muted">Showing 12 of {len(edges)} dependency edges; the remaining edges are in the result JSON.</p>')

    inactive_edges = []
    for edge in edges:
        lifecycle = _as_dict(edge.get("lifecycle"))
        if (
            edge.get("active") is False
            or edge.get("blocked_reason")
            or edge.get("inactive_reasons")
            or lifecycle.get("material_inactive")
        ):
            inactive_edges.append(edge)
    if inactive_edges:
        items: list[str] = []
        for edge in inactive_edges[:5]:
            lifecycle = _as_dict(edge.get("lifecycle"))
            reason_bits: list[str] = []
            inactive_reasons = edge.get("inactive_reasons")
            if isinstance(inactive_reasons, (list, tuple)):
                reason_bits.extend(str(item) for item in inactive_reasons if str(item).strip())
            elif inactive_reasons:
                reason_bits.append(str(inactive_reasons))
            blocked_reason = edge.get("blocked_reason")
            if blocked_reason and blocked_reason is not True:
                reason_bits.append(str(blocked_reason))
            elif blocked_reason is True:
                reason_bits.append("blocked (no reason recorded)")
            blocked_detail = edge.get("blocked_detail")
            if blocked_detail:
                reason_bits.append(str(blocked_detail))
            if lifecycle.get("material_inactive"):
                reason_bits.append("material inactive")
            reason_text = _humanize_tokens(_truncate("; ".join(reason_bits), 260)) or "inactive/blocked as recorded"
            financial_label = _dep_label(edge.get("financial_line") or edge.get("target_label"))
            driver_label = _dep_label(edge.get("source_label") or edge.get("source_id"))
            items.append(f"<li><strong>{_esc_text(driver_label)}</strong> → {_esc_text(financial_label)}: {_esc_text(reason_text)}</li>")
        parts.append(f"<h3>Inactive, blocked or unresolved dependencies</h3><ul>{''.join(items)}</ul>")

    if isolated:
        items = []
        for factor_id in sorted(isolated)[:5]:
            impact = _as_dict(isolated.get(factor_id))
            status_text = _humanize(impact.get("status")) if _str_val(impact.get("status")) else _UNAVAILABLE
            value_change = _num(_as_dict(impact.get("intrinsic_value_per_share")).get("value_change"))
            change_text = _fmt_money(value_change, ctx.get("currency")) if value_change is not None else _UNAVAILABLE
            label = _dep_label(factor_id)
            items.append(f"<li><strong>{_esc_text(label)}</strong>: {_esc_text(status_text)}; value change {_esc_text(change_text)}.</li>")
        parts.append(f"<h3>Isolated factor sensitivities</h3><ul>{''.join(items)}</ul>")

    if impacts:
        items = []
        for scenario_id in sorted(impacts)[:5]:
            impact = _as_dict(impacts.get(scenario_id))
            delta = _num(impact.get("value_delta_per_share"))
            delta_text = _fmt_money(delta, ctx.get("currency")) if delta is not None else _UNAVAILABLE
            label = _humanize(scenario_id)
            items.append(f"<li><strong>{_esc_text(label)}</strong>: value delta {_esc_text(delta_text)} per share.</li>")
        parts.append(f"<h3>Combined dependency valuation effects</h3><ul>{''.join(items)}</ul>")

    parts.append("</section>")
    return "".join(parts)


def _valuation_section(result: Mapping[str, Any], ctx: Mapping[str, Any], level: int) -> str:
    model = _valuation_model(result)
    valuation = _valuation(result)
    methods = _as_list(model.get("methods")) or _as_list(valuation.get("methods"))
    cost = _cost_of_capital(result)
    term_growth = _terminal_growth(result)
    term_share = _terminal_share(result, ctx)
    valuation_range = _as_dict(ctx["range"])
    plausible = _as_dict(valuation_range.get("plausible_range"))
    sensitivity_range = _as_dict(valuation_range.get("sensitivity_range"))
    core_values = [
        ("WACC", _num(cost.get("wacc"))),
        ("Cost of equity", _num(cost.get("cost_of_equity"))),
        ("Beta (selected)", _num(cost.get("selected_beta"))),
        ("Terminal growth", term_growth),
        ("Terminal value share", term_share),
    ]
    has_core = any(v is not None for _, v in core_values)
    if not (methods or has_core or valuation_range or ctx["withheld"]):
        return ""
    parts = [f'<section class="panel" id="{ctx["prefix"]}valuation"><h{level}>Valuation</h{level}>']
    if ctx["withheld"]:
        reasons = _refusal_reasons(result)
        suppressed_word = _suppressed_word(ctx)
        parts.append(
            f'<div class="banner" role="note"><h3>Point estimate {_esc_text(suppressed_word.lower())}</h3><p>The authoritative (publishable) valuation is {_esc_text(suppressed_word.lower())}. '
            "Diagnostic calculations are not displayed as intrinsic value, upside/downside or allocation input.</p>"
            + (f"<ul>{''.join(f'<li>{_esc_text(r)}</li>' for r in reasons[:6])}</ul>" if reasons else "")
            + "</div>"
        )
        if methods:
            rows = []
            for method in methods:
                record = _as_dict(method)
                rows.append(
                    f"<tr><td>{_esc_text(_humanize(record.get('template_id') or 'method'))}</td><td>{_esc_text(_humanize(record.get('status')) if _str_val(record.get('status')) else _UNAVAILABLE)}</td><td>{_esc_text(_suppressed_word(ctx))}</td></tr>"
                )
            parts.append(f'<h3>Methods</h3><div class="table-wrap"><table><thead><tr><th>Method</th><th>Status</th><th>Value per share</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>')
    else:
        chart = _method_svg(ctx, methods)
        if chart:
            whisker_note = (
                "Whiskers show the stored per-share output range for each method where available, formatted to two decimals; "
                "see the method table below."
            )
            if ctx.get("currencies_differ"):
                method_caption = (
                    f"Value per share by valuation method (valuation currency: {ctx['currency'] or 'unspecified'}). "
                    f"Market price ({_fmt_money(ctx['price'], ctx.get('price_currency'))}) is shown separately; the price marker is omitted because "
                    f"price and valuation currencies differ. {whisker_note}"
                )
            else:
                method_caption = (
                    f"Value per share by valuation method versus market price ({_fmt_money(ctx['price'], ctx.get('price_currency'))}). "
                    + whisker_note
                )
            parts.append(f'<figure class="chart">{chart}<figcaption>{_esc_text(method_caption)}</figcaption></figure>')
        if methods:
            rows = []
            for method in methods:
                record = _as_dict(method)
                outputs = _as_dict(record.get("outputs"))
                suppression = _method_suppression_word(record)
                value = None if suppression else _num(outputs.get("value_per_share"))
                term = None if suppression else _num(outputs.get("terminal_value_share"))
                refusal_bits: list[str] = []
                refusal = record.get("refusal")
                if isinstance(refusal, str) and refusal.strip():
                    refusal_bits.append(refusal.strip())
                elif isinstance(refusal, dict):
                    for key in ("reason", "message"):
                        text = _str_val(refusal.get(key))
                        if text and text not in refusal_bits:
                            refusal_bits.append(text)
                for item in _as_list(record.get("refusal_reasons")):
                    text = (_str_val(item.get("reason")) or _str_val(item.get("message"))) if isinstance(item, dict) else _str_val(item)
                    if text and text not in refusal_bits:
                        refusal_bits.append(text)
                refusal_text = "; ".join(_humanize_tokens(_truncate(bit, 240)) for bit in refusal_bits)
                warn_text = "; ".join(_humanize_prefix(str(w)) for w in _as_list(record.get("warnings")) if isinstance(w, str))
                notes = _join_present([refusal_text, warn_text], " ")
                stored_range = outputs.get("value_per_share_range")
                range_text = _UNAVAILABLE
                if suppression:
                    range_text = suppression
                    value_text = suppression
                    term_text = suppression
                else:
                    if isinstance(stored_range, list) and len(stored_range) == 2 and _num(stored_range[0]) is not None and _num(stored_range[1]) is not None:
                        range_text = f"{float(stored_range[0]):,.2f}–{float(stored_range[1]):,.2f}"
                    value_text = _fmt_money(value, ctx["currency"])
                    term_text = _fmt_frac_pct(term, 1)
                rows.append(
                    f"<tr><td>{_esc_text(_humanize(record.get('template_id') or 'method'))}</td><td>{_esc_text(_humanize(record.get('status')) if _str_val(record.get('status')) else _UNAVAILABLE)}</td>"
                    f'<td class="n">{_esc_text(value_text)}</td>'
                    f'<td class="n">{_esc_text(range_text)}</td>'
                    f'<td class="n">{_esc_text(term_text)}</td><td>{_esc_text(notes)}</td></tr>'
                )
            parts.append(
                '<h3>Method comparison</h3><div class="table-wrap"><table><thead><tr><th>Method (template)</th><th>Status</th><th class="n">Value / share</th><th class="n">Stored output range / share</th><th class="n">Terminal share</th><th>Warnings / refusal</th></tr></thead>'
                f"<tbody>{''.join(rows)}</tbody></table></div>"
            )
        # Range comparison table
        range_rows = []
        for label, low_key, high_key, source in (
            ("Published range (scenarios / methods)", "low", "high", valuation_range),
            ("Plausible range (incl. sensitivities)", "low", "high", plausible),
            ("Sensitivity range", "low", "high", sensitivity_range),
        ):
            low, high = _num(source.get(low_key)), _num(source.get(high_key))
            if low is None and high is None:
                continue
            range_rows.append(f'<tr><td>{_esc_text(label)}</td><td class="n">{_esc_text(_fmt_money(low, ctx["currency"]))}</td><td class="n">{_esc_text(_fmt_money(high, ctx["currency"]))}</td></tr>')
        if range_rows:
            parts.append(
                f'<h3>Valuation ranges</h3><div class="table-wrap"><table><thead><tr><th>Range</th><th class="n">Low / share</th><th class="n">High / share</th></tr></thead><tbody>{"".join(range_rows)}</tbody></table></div>'
            )
            basis = _str_val(valuation_range.get("basis")) or _str_val(plausible.get("basis"))
            if basis:
                parts.append(f'<p class="muted">{_esc_text(basis)}</p>')
    # Core assumptions (shown even when withheld: inputs, not the withheld output)
    if has_core:
        rows = []
        for label, value in core_values:
            if value is None:
                continue
            formatted = _fmt_general(value) if label == "Beta (selected)" else _fmt_frac_pct(value, 1)
            rows.append(f'<tr><td>{_esc_text(label)}</td><td class="n">{_esc_text(formatted)}</td></tr>')
        extra = [
            ("Risk-free rate", _num(cost.get("risk_free_rate")), "frac"),
            ("Equity risk premium", _num(cost.get("equity_risk_premium")), "frac"),
            ("Tax rate", _num(cost.get("tax_rate")), "frac"),
            ("After-tax cost of debt", _num(cost.get("after_tax_cost_of_debt")), "frac"),
        ]
        for label, value, _kind in extra:
            if value is not None:
                rows.append(f'<tr><td>{_esc_text(label)}</td><td class="n">{_esc_text(_fmt_frac_pct(value, 1))}</td></tr>')
        parts.append(f'<h3>Core assumptions</h3><div class="table-wrap"><table><tbody>{"".join(rows)}</tbody></table></div>')
    terminal_dep = _as_dict(model.get("terminal_value_dependence")) or _as_dict(valuation.get("terminal_value_dependence"))
    if term_share is not None:
        note = _str_val(terminal_dep.get("note"))
        high_flag = terminal_dep.get("high_terminal_dependence")
        parts.append(
            f"<p>Terminal value dependence: <strong>{_esc_text(_fmt_frac_pct(term_share, 1))}</strong> of enterprise value."
            + (f" High dependence: {_esc_text(_fmt_bool(high_flag))}." if high_flag is not None else "")
            + (f" {_esc_text(note)}" if note else "")
            + "</p>"
        )
    parts.append("</section>")
    return "".join(parts)


def _reverse_section(result: Mapping[str, Any], ctx: Mapping[str, Any], level: int) -> str:
    model = _valuation_model(result)
    reverse = _as_dict(model.get("reverse_dcf")) or _as_dict(_valuation(result).get("reverse_dcf"))
    if not reverse:
        reverse = _as_dict(_as_dict(model.get("market_implied")).get("reverse_dcf")) or _as_dict(_valuation(result).get("market_implied_expectations"))
    if not reverse:
        return ""
    labels = {
        "growth_shift": "Revenue growth shift",
        "margin_shift": "EBIT margin shift",
        "terminal_growth": "Terminal growth",
        "wacc": "WACC",
    }
    rows = []
    charts: list[str] = []
    base_rows = _forecast_rows(result)
    base_growth = [_num(r.get("revenue_growth")) for r in base_rows]
    base_margin = [_num(r.get("ebit_margin")) for r in base_rows]
    fixture_assumptions = _as_dict(_as_dict(_forecast(result).get("assumptions_fixture")).get("assumptions"))

    def _first_assumption(metric: str) -> float | None:
        values = _as_list(fixture_assumptions.get(metric))
        return _num(values[0]) if values else None

    internal_map = {
        "growth_shift": base_growth[0] if base_growth and base_growth[0] is not None else _first_assumption("revenue_growth"),
        "margin_shift": base_margin[0] if base_margin and base_margin[0] is not None else _first_assumption("ebit_margin"),
        "wacc": _num(_cost_of_capital(result).get("wacc")),
        "terminal_growth": _terminal_growth(result),
    }
    for key, raw in reverse.items():
        record = _as_dict(raw)
        if not record:
            continue
        label = labels.get(str(key), _humanize(key))
        withheld = ctx["withheld"]
        implied = _num(record.get("implied_parameter"))
        no_solution = record.get("no_solution") is True or (record.get("solved") is False and not _as_list(record.get("solutions")))
        path_values = [v for v in (_num(item) for item in _as_list(record.get("implied_path"))) if v is not None]
        internal_value = internal_map.get(str(key))
        internal_decimals = 2 if str(key) == "wacc" else 1
        if withheld:
            internal_text = _suppressed_word(ctx)
            implied_text = _suppressed_word(ctx)
            adjustment_text = _suppressed_word(ctx)
        elif no_solution:
            internal_text = _fmt_frac_pct(internal_value, internal_decimals) if internal_value is not None else _UNAVAILABLE
            implied_text = "No solution within tested bounds"
            adjustment_text = "-"
        elif implied is not None or path_values:
            internal_text = _fmt_frac_pct(internal_value, internal_decimals) if internal_value is not None else _UNAVAILABLE
            if str(key) in ("growth_shift", "margin_shift"):
                implied_level = path_values[0] if path_values else (internal_value + implied if internal_value is not None and implied is not None else None)
                implied_text = _fmt_frac_pct(implied_level, 1) if implied_level is not None else _UNAVAILABLE
                shift = implied
                if shift is None and implied_level is not None and internal_value is not None:
                    shift = implied_level - internal_value
                adjustment_text = f"{shift * 100:+.2f} pp" if shift is not None else _UNAVAILABLE
            else:
                implied_text = _fmt_frac_pct(implied, 2) if implied is not None else _UNAVAILABLE
                adjustment_text = f"{(implied - internal_value) * 100:+.2f} pp" if implied is not None and internal_value is not None else _UNAVAILABLE
            if record.get("multiple_solutions") is True:
                implied_text += " (multiple solutions)"
        else:
            internal_text = _fmt_frac_pct(internal_value, internal_decimals) if internal_value is not None else _UNAVAILABLE
            implied_text = _UNAVAILABLE
            adjustment_text = _UNAVAILABLE
        bounds = record.get("bounds")
        bounds_text = _UNAVAILABLE
        if isinstance(bounds, list) and len(bounds) == 2 and _num(bounds[0]) is not None:
            bounds_text = f"{_fmt_frac_pct(bounds[0], 1)} to {_fmt_frac_pct(bounds[1], 1)}"
        count = record.get("solution_count")
        count_text = _fmt_scalar(count) if count is not None else _UNAVAILABLE
        base_col = _UNAVAILABLE if withheld else _fmt_money(_num(record.get("target_value_per_share")), ctx["currency"])
        rows.append(
            f'<tr><td>{_esc_text(label)}</td><td class="n">{_esc_text(internal_text)}</td>'
            f'<td class="n">{_esc_text(implied_text)}</td><td class="n">{_esc_text(adjustment_text)}</td>'
            f'<td>{_esc_text(bounds_text)}</td><td class="n">{_esc_text(count_text)}</td>'
            f'<td class="n">{_esc_text(base_col)}</td></tr>'
        )
        if not withheld:
            path = [_num(v) for v in _as_list(record.get("implied_path"))]
            path = [v for v in path if v is not None]
            if len(path) >= 2:
                base_path = base_growth if key == "growth_shift" else (base_margin if key == "margin_shift" else [])
                series = [(f"Market-implied {label.lower()}", path)]
                if len(base_path) >= 2:
                    series.append(("Base forecast", base_path))
                chart = _line_svg(f"Market-implied trajectory: {label}", series, fmt="pct")
                if chart:
                    charts.append(
                        f'<figure class="chart">{chart}<figcaption>Market-implied {label.lower()} path{" versus base forecast" if len(base_path) >= 2 else ""} (independent single-unknown solve).</figcaption></figure>'
                    )
    if not rows:
        return ""
    return (
        f'<section class="panel" id="{ctx["prefix"]}expectations"><h{level}>Market expectations (reverse DCF)</h{level}>'
        "<p>Each row solves <strong>one</strong> unknown independently, holding all other base assumptions fixed, to reproduce the market price. "
        "Internal base is the stored base-case assumption for that unknown; market-implied is the level that reproduces the price, and the adjustment is the difference in percentage points (pp). "
        "These are independent single-unknown solves, not a joint scenario: implied values from different rows must not be combined into one path.</p>"
        f'<div class="table-wrap"><table><thead><tr><th>Unknown solved</th><th class="n">Internal base</th><th class="n">Market-implied</th><th class="n">Adjustment</th><th>Bounds searched</th><th class="n">Solutions</th><th class="n">Target (price) / share</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
        + "".join(charts)
        + "</section>"
    )


def _param_label(param: Any, values: list) -> str:
    nums = [v for v in (_num(x) for x in values) if v is not None]
    signed = bool(nums) and min(nums) < 0
    out = []
    for v in values:
        number = _num(v)
        if number is None:
            out.append(_UNAVAILABLE)
        elif signed:
            out.append(f"{number * 100:+.1f}%")
        elif abs(number) <= 2:
            out.append(f"{number * 100:.2f}%")
        else:
            out.append(_fmt_general(number))
    return out


def _heat_color(value: float, lo: float, hi: float) -> str:
    if hi == lo:
        return "background:#dbeafe"
    t = min(1.0, max(0.0, (value - lo) / (hi - lo)))
    r = int(242 + (147 - 242) * t)
    g = int(246 + (197 - 246) * t)
    b = int(251 + (253 - 251) * t)
    return f"background:rgb({r},{g},{b})"


def _scenario_endpoint_labels(result: Mapping[str, Any], estimates: Mapping[str, Any]) -> tuple[str, str]:
    rows = _forecast_rows(result)
    years = [y for y in (_num(row.get("year")) for row in rows) if y is not None]
    horizon = int(max(years)) if years else None
    start_label = "Year 1"
    if horizon is None:
        return start_label, "Final endpoint (period unspecified in stored estimates)"
    if horizon == 5:
        return start_label, "Year 5"
    if horizon == 1:
        return start_label, "Year 1"
    final_row: dict = {}
    for row in rows:
        if _num(row.get("year")) == horizon:
            final_row = row
            break
    line_keys = {
        "revenue": ("adjusted_revenue", "revenue"),
        "ebit": ("ebit", "operating_income"),
        "operating_income": ("ebit", "operating_income"),
        "fcff": ("fcff",),
    }
    reconciled = True
    checked = 0
    for line_name, raw_vals in estimates.items():
        vals = _as_dict(raw_vals)
        stored_end = _num(vals.get("year5"))
        if stored_end is None:
            stored_end = _num(vals.get(f"year{horizon}")) or _num(vals.get("final")) or _num(vals.get("endpoint"))
        if stored_end is None:
            continue
        checked += 1
        base_values = [
            value
            for key in line_keys.get(str(line_name).lower(), (str(line_name),))
            if (value := _num(final_row.get(key))) is not None
        ]
        if not base_values:
            reconciled = False
            continue
        if not any(abs(stored_end - base_value) <= max(1.0, abs(base_value) * 0.001) for base_value in base_values):
            reconciled = False
    if checked == 0:
        reconciled = False
    end_label = f"Year {horizon}" if reconciled else "Final endpoint (period unspecified in stored estimates)"
    return start_label, end_label


def _sensitivity_section(result: Mapping[str, Any], ctx: Mapping[str, Any], level: int) -> str:
    model = _valuation_model(result)
    valuation = _valuation(result)
    grids_raw = model.get("sensitivities") or valuation.get("sensitivity") or {}
    grids: list[tuple[str, dict]] = []
    if isinstance(grids_raw, dict):
        grids = [(str(k), _as_dict(v)) for k, v in grids_raw.items() if _as_dict(v)]
    elif isinstance(grids_raw, list):
        grids = [(str(_as_dict(v).get("grid_id") or _as_dict(v).get("name") or f"grid-{i}"), _as_dict(v)) for i, v in enumerate(grids_raw) if _as_dict(v)]
    drivers_raw = _as_dict(model.get("driver_contributions"))
    drivers = _as_list(drivers_raw.get("drivers"))
    if not drivers:
        drivers = _as_list(_as_dict(valuation.get("driver_contributions")).get("drivers"))
    if not drivers:
        drivers = [
            {"driver": _as_dict(x).get("input"), "value_change": _as_dict(x).get("value_change_per_share")}
            for x in _as_list(_confidence(result).get("dominant_uncertainty_inputs"))
            if _as_dict(x).get("input")
        ]
    scenarios_raw = model.get("scenarios") or valuation.get("scenarios") or {}
    scenarios: list[tuple[str, dict]] = []
    if isinstance(scenarios_raw, dict):
        scenarios = [(str(k), _as_dict(v)) for k, v in scenarios_raw.items() if _as_dict(v)]
    elif isinstance(scenarios_raw, list):
        scenarios = [(str(_as_dict(v).get("shared_scenario_id") or _as_dict(v).get("scenario_label") or f"scenario-{i}"), _as_dict(v)) for i, v in enumerate(scenarios_raw) if _as_dict(v)]
    if not (grids or drivers or scenarios):
        return ""
    parts = [f'<section class="panel" id="{ctx["prefix"]}sensitivity"><h{level}>Sensitivity and scenarios</h{level}>']
    # Heatmaps
    for grid_index, (grid_key, grid) in enumerate(grids):
        row_param = _str_val(grid.get("row_parameter")) or "row"
        col_param = _str_val(grid.get("column_parameter")) or "column"
        row_values = _as_list(grid.get("row_values"))
        col_values = _as_list(grid.get("column_values"))
        cells_raw = _as_list(grid.get("cells"))
        # Normalize cells to matrix [row_value][col_index] -> value
        matrix: list[list[float | None]] = []
        flat: list[float] = []
        for row_entry in cells_raw:
            record = _as_dict(row_entry)
            inner = _as_list(record.get("cells"))
            row_vals: list[float | None] = []
            for cell in inner:
                cell_record = _as_dict(cell)
                v = _num(cell_record.get("value"))
                row_vals.append(v)
                if v is not None:
                    flat.append(v)
            matrix.append(row_vals)
        if not matrix or not col_values:
            continue
        lo = min(flat) if flat else 0.0
        hi = max(flat) if flat else 1.0
        grid_id = f"{ctx['prefix']}heatmap-{grid_index}"
        col_labels = _param_label(col_param, col_values)
        row_labels = _param_label(row_param, row_values) if row_values else [str(_as_dict(c).get("row_value")) for c in cells_raw]
        header = f"<th>{_esc_text(_humanize(row_param))} \\ {_esc_text(_humanize(col_param))}</th>" + "".join(f'<th class="n">{_esc_text(x)}</th>' for x in col_labels)
        body_rows = []
        for r_index, row_vals in enumerate(matrix):
            label = row_labels[r_index] if r_index < len(row_labels) else str(r_index)
            cells_html = [f"<th>{_esc_text(label)}</th>"]
            for c_index in range(len(col_values)):
                v = row_vals[c_index] if c_index < len(row_vals) else None
                if ctx["withheld"]:
                    cells_html.append(f'<td class="n" data-value="" data-upside="" data-change="">{_esc_text(_suppressed_word(ctx))}</td>')
                    continue
                if v is None:
                    cells_html.append(f'<td class="n">{_UNAVAILABLE}</td>')
                    continue
                value_text = f"{v:,.2f}"
                upside_text = _fmt_pct_points((v / ctx["price"] - 1.0) * 100.0, 1) if ctx["price"] not in (None, 0) and not ctx.get("currencies_differ") else ""
                change_text = f"{v - ctx['base']:+,.2f}" if ctx["base"] is not None else ""
                style = _heat_color(v, lo, hi)
                cells_html.append(
                    f'<td class="n" style="{style}" data-value="{_esc_attr(value_text)}" data-upside="{_esc_attr(upside_text)}" data-change="{_esc_attr(change_text)}">{_esc_text(value_text)}</td>'
                )
            body_rows.append(f"<tr>{''.join(cells_html)}</tr>")
        controls = ""
        caption = ""
        valuation_currency = ctx.get("valuation_currency") or ctx.get("currency") or "valuation currency"
        if ctx["withheld"]:
            controls = (
                f'<div class="controls no-print"><label for="{grid_id}-mode">Sensitivity display:</label> '
                f'<select class="heatmap-select" id="{grid_id}-mode" data-target="{grid_id}" data-caption="{grid_id}-caption" data-valuation-currency="{_esc_attr(valuation_currency)}" disabled>'
                '<option value="value" disabled>Value</option>'
                '<option value="upside" disabled>Upside vs price (Unavailable)</option>'
                '<option value="change" disabled>Change vs base (Unavailable)</option></select> '
                '<span class="muted">Point estimate withheld; sensitivity cells are not displayed.</span></div>'
            )
            caption = f'<p class="heatmap-caption muted" id="{grid_id}-caption">Showing: {_esc_text(_suppressed_word(ctx))}.</p>'
        else:
            can_upside = ctx["price"] not in (None, 0) and not ctx.get("currencies_differ")
            can_change = ctx["base"] is not None
            upside_option = '<option value="upside">Upside vs price</option>' if can_upside else '<option value="upside" disabled>Upside vs price (Unavailable)</option>'
            change_option = '<option value="change">Change vs base</option>' if can_change else '<option value="change" disabled>Change vs base (Unavailable)</option>'
            controls = (
                f'<div class="controls no-print"><label for="{grid_id}-mode">Sensitivity display:</label> '
                f'<select class="heatmap-select" id="{grid_id}-mode" data-target="{grid_id}" data-caption="{grid_id}-caption" data-valuation-currency="{_esc_attr(valuation_currency)}">'
                f'<option value="value">Value</option>{upside_option}{change_option}</select> '
                '<span class="muted">Values shown without JavaScript; use the selector to switch units.</span></div>'
            )
            caption = f'<p class="heatmap-caption muted" id="{grid_id}-caption" aria-live="polite">Showing: Value per share ({_esc_text(valuation_currency)}).</p>'
        parts.append(
            f'<div class="heatmap-wrap">{controls}{caption}'
            f"<h3>Sensitivity: {_esc_text(_humanize(grid_key))}</h3>"
            f'<div class="table-wrap" id="{grid_id}"><table><thead><tr>{header}</tr></thead><tbody>{"".join(body_rows)}</tbody></table></div>'
            f'<p class="muted">Cell values are value per share in the valuation currency ({_esc_text(ctx.get("valuation_currency") or ctx["currency"] or "valuation currency")}). Upside vs price and change vs base are derived from the stored price/base for display only and are unavailable when those inputs or comparable currencies are missing. Without JavaScript, cells always show Value.</p></div>'
        )
    # Tornado
    base_value = ctx["base"]
    if drivers and not ctx["withheld"]:
        derived = []
        for raw in drivers:
            record = _as_dict(raw)
            driver_name = _str_val(record.get("driver")) or _str_val(record.get("input"))
            change = _num(record.get("value_change"))
            if change is None:
                change = _num(record.get("value_change_per_share"))
            value = _num(record.get("value"))
            if value is None and change is not None and base_value is not None:
                value = base_value + change
            if driver_name:
                derived.append({"driver": driver_name, "value": value, "value_change": change, "contribution_pct_of_base": record.get("contribution_pct_of_base")})
        chart = _tornado_svg(derived, base_value) if base_value is not None else ""
        if chart:
            parts.append(
                f'<figure class="chart">{chart}<figcaption>One-at-a-time driver impacts versus base value per share. Contributions are marginal and not additive when drivers interact.</figcaption></figure>'
            )
        rows = []
        for record in derived:
            change = _num(record.get("value_change"))
            contrib = _num(record.get("contribution_pct_of_base"))
            rows.append(
                f'<tr><td>{_esc_text(_humanize(record["driver"]))}</td><td class="n">{_esc_text(_fmt_money(_num(record.get("value")), ctx["currency"]))}</td>'
                f'<td class="n">{_esc_text(f"{change:+,.2f}" if change is not None else _UNAVAILABLE)}</td>'
                f'<td class="n">{_esc_text(_fmt_pct_points(contrib, 1))}</td></tr>'
            )
        if rows:
            parts.append(
                f'<h3>Driver contributions (tornado table)</h3><div class="table-wrap"><table><thead><tr><th>Driver</th><th class="n">Value / share</th><th class="n">Change vs base</th><th class="n">Contribution</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
            )
    elif drivers and ctx["withheld"]:
        parts.append('<h3>Driver contributions</h3><p class="muted">Withheld with the point estimate; driver names are listed in the Confidence section.</p>')
    # Scenarios
    semantics = _as_dict(model.get("scenario_semantics"))
    if scenarios:
        shared_macro = semantics.get("shared_macro_scenarios_are_factor_direction_not_company_level_bear_bull") is True
        needs_warning = shared_macro or any((s.get("is_comprehensive_company_level_bear_bull") is False) or ("factor_direction" in str(s.get("scenario_semantics") or "")) for _, s in scenarios)
        if needs_warning:
            parts.append(
                '<div class="banner" role="note"><h3>Scenario semantics warning</h3><p>Shared macro scenarios are <strong>factor-direction</strong> scenarios, '
                "not comprehensive company-level bear/bull cases. “Bear” / “bull” labels describe the shared factor direction and may invert relative to the base case "
                "when the mapped factor is economically favourable or adverse for this company. Read each scenario’s company outcome label and interpretation before use.</p></div>"
            )
        group = f"{ctx['prefix']}scenarios"
        buttons = []
        panels = []
        table_rows = []
        base_for_change = ctx["base"]
        for s_index, (key, scenario) in enumerate(scenarios):
            label = _str_val(scenario.get("scenario_label")) or _humanize(key)
            outcome = _str_val(scenario.get("company_outcome_label")) or _str_val(scenario.get("company_outcome_class")) or ""
            value = None if ctx["withheld"] else _num(scenario.get("value_per_share"))
            change = _num(scenario.get("value_change_vs_base_per_share"))
            if change is None and value is not None and base_for_change is not None:
                change = value - base_for_change
            upside = _num(scenario.get("upside_downside_pct"))
            if upside is None and value is not None and ctx["price"] not in (None, 0) and not ctx.get("currencies_differ"):
                upside = (value / ctx["price"] - 1.0) * 100.0
            if ctx.get("currencies_differ"):
                upside = None
            panel_id = f"{ctx['prefix']}scenario-{s_index}"
            button_id = f"{ctx['prefix']}scenario-btn-{s_index}"
            buttons.append(
                f'<button type="button" class="scenario-btn{" active" if s_index == 0 else ""}" id="{_esc_attr(button_id)}" data-group="{_esc_attr(group)}" data-target="{panel_id}" aria-pressed="{"true" if s_index == 0 else "false"}" aria-controls="{_esc_attr(panel_id)}">{_esc_text(label)}</button>'
            )
            suppressed_word = _suppressed_word(ctx)
            table_rows.append(
                f'<tr><td>{_esc_text(label)}</td><td class="n">{_esc_text(suppressed_word if ctx["withheld"] else _fmt_money(value, ctx["currency"]))}</td>'
                f'<td class="n">{_esc_text(suppressed_word if ctx["withheld"] else (f"{change:+,.2f}" if change is not None else _UNAVAILABLE))}</td>'
                f'<td class="n">{_esc_text(suppressed_word if ctx["withheld"] else _fmt_pct_points(upside, 1))}</td><td>{_esc_text(_humanize(outcome))}</td></tr>'
            )
            detail_bits = []
            if _str_val(scenario.get("interpretation_note")):
                detail_bits.append(f"<p>{_esc_text(scenario.get('interpretation_note'))}</p>")
            meta_rows = []
            for m_label, m_key in (
                ("Scenario type", "scenario_type"),
                ("Factor direction", "factor_direction"),
                ("Semantics", "scenario_semantics"),
                ("Company outcome", "company_outcome_label"),
                ("Comprehensive company-level bear/bull", "is_comprehensive_company_level_bear_bull"),
            ):
                raw = scenario.get(m_key)
                if raw is None:
                    continue
                meta_rows.append((_humanize(m_label), _esc_text(_fmt_bool(raw) if isinstance(raw, bool) else _humanize(raw) if isinstance(raw, str) else str(raw))))
            modeled = _as_list(scenario.get("channels_modeled"))
            omitted = _as_list(scenario.get("channels_omitted"))
            if modeled:
                meta_rows.append(("Channels modeled", _esc_text(", ".join(_humanize(x) if isinstance(x, str) else str(x) for x in modeled))))
            if omitted:
                meta_rows.append(("Channels omitted", _esc_text(", ".join(_humanize(x) if isinstance(x, str) else str(x) for x in omitted))))
            estimates = _as_dict(scenario.get("financial_estimates"))
            start_label, end_label = _scenario_endpoint_labels(result, estimates)
            for line_name, line_vals in estimates.items():
                vals = _as_dict(line_vals)
                y1, y5 = _num(vals.get("year1")), _num(vals.get("year5"))
                if y1 is not None or y5 is not None:
                    meta_rows.append((f"{_humanize(line_name)} ({start_label} / {end_label})", _esc_text(f"{_fmt_general(y1)} / {_fmt_general(y5)}")))
            panels.append(
                f'<div class="scenario-panel" id="{panel_id}" data-group="{_esc_attr(group)}" role="region" aria-labelledby="{_esc_attr(button_id)}"><h4>{_esc_text(label)}</h4>{"".join(detail_bits)}{_scalar_table(meta_rows)}</div>'
            )
        parts.append("<h3>Scenario explorer</h3>")
        parts.append(f'<div class="scenario-buttons no-print" role="group" aria-label="Scenarios">{"".join(buttons)}</div>')
        _display_unit, _sfx, _scale_label = _amount_unit_info(result)
        if any(_as_dict(s.get("financial_estimates")) for _, s in scenarios):
            parts.append(
                f'<p class="muted">Scenario financial estimates use the stored reporting unit ({_esc_text(_display_unit or "as stored")}; {_esc_text(_scale_label)}), the same scale as the base forecast.</p>'
            )
        parts.append(
            f'<div class="table-wrap"><table><thead><tr><th>Scenario</th><th class="n">Value / share</th><th class="n">Change vs base</th><th class="n">Upside vs price</th><th>Company outcome</th></tr></thead><tbody>{"".join(table_rows)}</tbody></table></div>'
        )
        parts.append("".join(panels))
    parts.append("</section>")
    return "".join(parts)


def _peer_margin_svg(subject_label: str, subject_value: float | None, peers: list[dict], median: float | None) -> str:
    rows: list[tuple[str, float, bool]] = []
    if subject_value is not None:
        rows.append((subject_label, subject_value, True))
    for peer in peers:
        value = _num(peer.get("operating_margin"))
        if value is not None:
            rows.append((f"{peer.get('ticker') or ''} {peer.get('name') or ''}".strip(), value, False))
    if not rows:
        return ""
    rows.sort(key=lambda item: item[1], reverse=True)
    lo = min([0.0] + [v for _, v, _ in rows])
    hi = max([v for _, v, _ in rows] + ([median] if median is not None else []))
    if hi == lo:
        hi = lo + 0.01
    pad = (hi - lo) * 0.08 or 0.01
    lo -= pad
    hi += pad
    width, label_w, plot_w = 760, 230, 440
    height = 60 + len(rows) * 38

    def x_of(v: float) -> float:
        return label_w + (v - lo) / (hi - lo) * plot_w

    parts = [_svg_open(width, height, "Operating margin: subject versus peers")]
    zero_x = x_of(0.0) if lo < 0 < hi else label_w
    parts.append(f'<line x1="{_svg_num(zero_x)}" y1="16" x2="{_svg_num(zero_x)}" y2="{height - 14}" stroke="#9aa7ba" stroke-width="1"/>')
    for index, (label, value, is_subject) in enumerate(rows):
        y = 22 + index * 38
        parts.append(f'<text x="{label_w - 10}" y="{y + 14}" font-size="12" text-anchor="end" font-weight="{"700" if is_subject else "400"}">{_esc_text(_truncate(label, 34))}</text>')
        x1 = min(zero_x, x_of(value))
        parts.append(f'<rect x="{_svg_num(x1)}" y="{y}" width="{_svg_num(max(2.0, abs(x_of(value) - zero_x)))}" height="19" rx="4" fill="{"#b42318" if is_subject else "#1763c2"}"/>')
        anchor = "start" if value >= 0 else "end"
        tx = x_of(value) + (6 if value >= 0 else -6)
        parts.append(f'<text x="{_svg_num(tx)}" y="{y + 14}" font-size="12" text-anchor="{anchor}">{_esc_text(_fmt_frac_pct(value, 1))}</text>')
    if median is not None:
        mx = x_of(median)
        parts.append(f'<line x1="{_svg_num(mx)}" y1="16" x2="{_svg_num(mx)}" y2="{height - 14}" stroke="#137547" stroke-width="3" stroke-dasharray="6 3"/>')
        parts.append(f'<text x="{_svg_num(mx)}" y="{height - 2}" font-size="11" fill="#137547" text-anchor="middle">Peer median {_esc_text(_fmt_frac_pct(median, 1))}</text>')
    parts.append("</svg>")
    return "".join(parts)


def _peers_section(result: Mapping[str, Any], ctx: Mapping[str, Any], level: int) -> str:
    peers_root = _as_dict(result.get("peers"))
    baskets = _as_dict(peers_root.get("baskets"))
    peer_metrics_raw = peers_root.get("peer_metrics")
    all_peers: list[dict] = []
    if isinstance(peer_metrics_raw, dict):
        all_peers = [_as_dict(v) for v in peer_metrics_raw.values() if _as_dict(v)]
    elif isinstance(peer_metrics_raw, list):
        all_peers = [_as_dict(v) for v in peer_metrics_raw]
    primary_key = "business_similarity" if "business_similarity" in baskets else (next(iter(baskets), None) if baskets else None)
    primary_basket = _as_dict(baskets.get(primary_key)) if primary_key else {}
    primary_peers = [_as_dict(p) for p in _as_list(primary_basket.get("peers")) if _as_dict(p)]
    if not primary_peers:
        primary_peers = all_peers
    median = _as_dict(primary_basket.get("median"))
    subject_info = _as_dict(peers_root.get("subject"))
    research = _research(result)
    facts = _as_dict(_as_dict(research.get("financial_position")).get("facts"))
    subject_margin = _fact_value(facts.get("operating_margin"))
    if subject_margin is None:
        subject_margin = _num(_as_dict(_as_dict(research.get("financial_position")).get("metrics")).get("operating_margin"))
    if subject_margin is None:
        anchors = _as_dict(_as_dict(_forecast(result).get("economic_validation")).get("history_anchors"))
        subject_margin = _num(anchors.get("operating_margin_latest"))
    if subject_margin is None:
        revenue = _fact_value(facts.get("revenue"))
        income = _fact_value(facts.get("operating_income"))
        if revenue not in (None, 0) and income is not None:
            subject_margin = income / revenue
    if not (primary_peers or baskets or subject_info):
        return ""
    parts = [f'<section class="panel" id="{ctx["prefix"]}peers"><h{level}>Competitive comparison</h{level}>']
    subject_label = f"{ctx['ticker']} (subject)"
    median_margin = _num(median.get("operating_margin"))
    chart = _peer_margin_svg(subject_label, subject_margin, primary_peers, median_margin)
    if chart:
        parts.append(f'<figure class="chart">{chart}<figcaption>Operating margin: subject (highlighted) versus peers in the primary basket; dashed line is the peer median.</figcaption></figure>')
    # Subject vs median summary
    summary_rows = []
    anchors = _as_dict(_as_dict(_forecast(result).get("economic_validation")).get("history_anchors"))
    subject_cagr = _num(anchors.get("revenue_cagr"))
    comparisons = [
        ("Operating margin", subject_margin, median_margin, "frac"),
        ("Revenue CAGR", subject_cagr, _num(median.get("revenue_cagr")), "frac"),
        ("EV / EBITDA (peer median only)", None, _num(median.get("ev_ebitda")), "multiple"),
        ("EV / EBIT (peer median only)", None, _num(median.get("ev_ebit")), "multiple"),
        ("P / E (peer median only)", None, _num(median.get("pe")), "multiple"),
    ]
    for label, subject_value, median_value, kind in comparisons:
        if subject_value is None and median_value is None:
            continue

        def fmt_val(kind: str, value: float | None) -> str:
            if value is None:
                return _UNAVAILABLE
            return _fmt_frac_pct(value, 1) if kind == "frac" else f"{value:.1f}×"

        summary_rows.append(f'<tr><td>{_esc_text(label)}</td><td class="n">{_esc_text(fmt_val(kind, subject_value))}</td><td class="n">{_esc_text(fmt_val(kind, median_value))}</td></tr>')
    if summary_rows:
        basket_label = str(primary_key or "primary basket").replace("_", " ")
        parts.append(
            f'<h3>Subject versus peer median ({_esc_text(basket_label)})</h3><div class="table-wrap"><table><thead><tr><th>Metric</th><th class="n">Subject</th><th class="n">Peer median</th></tr></thead><tbody>{"".join(summary_rows)}</tbody></table></div>'
        )
    # Sortable peer table
    if primary_peers:
        columns = [
            ("Company", None),
            ("Operating margin", "operating_margin"),
            ("EV / EBITDA", "ev_ebitda"),
            ("EV / EBIT", "ev_ebit"),
            ("P / E", "pe"),
            ("Revenue CAGR", "revenue_cagr"),
            ("Capex % revenue", "capex_pct_revenue"),
            ("Period end", "period_end"),
        ]
        header_cells = []
        for label, key in columns:
            if key is None:
                header_cells.append(f"<th>{_esc_text(label)}</th>")
            else:
                header_cells.append(f'<th class="sortable" aria-sort="none"><button type="button" class="sort-btn">{_esc_text(label)}</button></th>')
        body_rows = []
        for peer in primary_peers:
            ticker = _str_val(peer.get("ticker")) or ""
            name = _str_val(peer.get("name")) or ticker
            cells = [f"<td>{_esc_text(name)} <code>{_esc_text(ticker)}</code></td>"]
            for _label, key in columns[1:]:
                raw = peer.get(key)
                number = _num(raw)
                if key == "period_end":
                    cells.append(f'<td data-sort="{_esc_attr(raw or "")}">{_esc_text(raw or _UNAVAILABLE)}</td>')
                elif number is None:
                    cells.append(f'<td class="n">{_UNAVAILABLE}</td>')
                elif key in ("operating_margin", "revenue_cagr", "capex_pct_revenue"):
                    cells.append(f'<td class="n" data-sort="{number}">{_esc_text(_fmt_frac_pct(number, 1))}</td>')
                else:
                    cells.append(f'<td class="n" data-sort="{number}">{_esc_text(f"{number:.1f}×")}</td>')
            body_rows.append(f"<tr>{''.join(cells)}</tr>")
        period_ends = sorted({str(p.get("period_end")) for p in primary_peers if _str_val(p.get("period_end"))})
        period_note = (
            f'<p class="muted">Peer period ends range from {_esc_text(period_ends[0])} to {_esc_text(period_ends[-1])}; margins and multiples are not strictly period-aligned.</p>'
            if len(period_ends) > 1
            else ""
        )
        parts.append(
            '<h3>Peer table (sortable)</h3><p class="muted">Select a column header to sort. Values remain visible without JavaScript.</p>'
            f'<div class="table-wrap"><table class="sortable-table"><thead><tr>{"".join(header_cells)}</tr></thead><tbody>{"".join(body_rows)}</tbody></table></div>{period_note}'
        )
    # Basket selector / details
    if baskets:
        group = f"{ctx['prefix']}baskets"
        buttons = []
        panels = []
        for b_index, (basket_key, basket_raw) in enumerate(baskets.items()):
            basket = _as_dict(basket_raw)
            label = _humanize(basket_key)
            panel_id = f"{ctx['prefix']}basket-{b_index}"
            button_id = f"{ctx['prefix']}basket-btn-{b_index}"
            buttons.append(
                f'<button type="button" class="basket-btn{" active" if b_index == 0 else ""}" id="{_esc_attr(button_id)}" data-group="{_esc_attr(group)}" data-target="{panel_id}" aria-pressed="{"true" if b_index == 0 else "false"}" aria-controls="{_esc_attr(panel_id)}">{_esc_text(label)}</button>'
            )
            members = _as_list(basket.get("members")) or _as_list(basket.get("included"))
            member_text = ", ".join(str(m) for m in members) or _UNAVAILABLE
            b_rows = []
            for metric in ("ev_ebitda", "ev_ebit", "pe", "revenue_cagr", "operating_margin", "capex_pct_revenue"):
                value = _num(_as_dict(basket.get("median")).get(metric))
                if value is None:
                    continue
                formatted = _fmt_frac_pct(value, 1) if metric in ("revenue_cagr", "operating_margin", "capex_pct_revenue") else f"{value:.1f}×"
                b_rows.append(f'<tr><td>{_esc_text(_humanize(metric))}</td><td class="n">{_esc_text(formatted)}</td></tr>')
            refusal = _str_val(basket.get("refusal_reason"))
            panels.append(
                f'<div class="basket-panel" id="{panel_id}" data-group="{_esc_attr(group)}" role="region" aria-labelledby="{_esc_attr(button_id)}"><h4>{_esc_text(label)}</h4>'
                f"<p>Members: {_esc_text(member_text)} · Count: {_esc_text(_fmt_scalar(basket.get('count')))} · Adequate: {_esc_text(_fmt_bool(basket.get('adequate')))}</p>"
                + (f'<p class="warn">{_esc_text(refusal)}</p>' if refusal else "")
                + (_scalar_table([(f"Median {a}", b) for a, b in []]) if False else "")
                + (f'<div class="table-wrap"><table><thead><tr><th>Median metric</th><th class="n">Value</th></tr></thead><tbody>{"".join(b_rows)}</tbody></table></div>' if b_rows else "")
                + "</div>"
            )
        parts.append("<h3>Peer baskets</h3>")
        parts.append(f'<div class="basket-buttons no-print" role="group" aria-label="Peer baskets">{"".join(buttons)}</div>')
        parts.append("".join(panels))
    warnings = [str(w) for w in _as_list(peers_root.get("warnings")) if isinstance(w, str)]
    refusals = peers_root.get("refusals")
    if isinstance(refusals, list):
        warnings.extend(str(r) for r in refusals if isinstance(r, str))
    peer_warnings: list[str] = []
    for peer in primary_peers:
        for warning in _as_list(peer.get("comparability_warnings")):
            if isinstance(warning, str) and warning not in peer_warnings:
                peer_warnings.append(f"{peer.get('ticker')}: {warning}")
    all_warnings = warnings + peer_warnings
    if all_warnings:
        parts.append(f'<div class="banner" role="note"><h3>Peer warnings</h3><ul>{"".join(f"<li>{_esc_text(w)}</li>" for w in all_warnings[:10])}</ul></div>')
    parts.append("</section>")
    return "".join(parts)


def _coverage_svg(coverage: Mapping[str, Any]) -> str:
    counts = _as_dict(coverage.get("counts"))
    segments = [
        ("Fully assessed", _num(counts.get("fully_assessed")), "#137547"),
        ("Partially assessed", _num(counts.get("partially_assessed")), "#d9a400"),
        ("Insufficient evidence", _num(counts.get("insufficient_evidence")), "#e07a1f"),
        ("Unassessed", _num(counts.get("unassessed")), "#b42318"),
        ("Not applicable", _num(counts.get("not_applicable")), "#cbd5e1"),
    ]
    total = sum(v for _, v, _ in segments if v is not None)
    if not total:
        return ""
    width, height, left, plot_w, y, bar_h = 760, 120, 20, 720, 28, 36
    parts = [_svg_open(width, height, "Risk assessment coverage")]
    x = left
    for label, count, color in segments:
        if count is None or count == 0:
            continue
        seg_w = count / total * plot_w
        parts.append(f'<rect x="{_svg_num(x)}" y="{y}" width="{_svg_num(max(2.0, seg_w))}" height="{bar_h}" fill="{color}"><title>{_esc_text(label)}: {_esc_text(_fmt_general(count))}</title></rect>')
        if seg_w > 64:
            parts.append(f'<text x="{_svg_num(x + seg_w / 2)}" y="{y + 22}" font-size="12" fill="#ffffff" text-anchor="middle">{_esc_text(_fmt_general(count))}</text>')
        x += seg_w
    lx = left
    for label, count, color in segments:
        if count is None:
            continue
        parts.append(f'<rect x="{_svg_num(lx)}" y="76" width="12" height="12" fill="{color}"/>')
        parts.append(f'<text x="{_svg_num(lx + 16)}" y="86" font-size="11" fill="#1a2332">{_esc_text(label)} ({_esc_text(_fmt_general(count))})</text>')
        lx += 150
        if lx > 620:
            lx = left
    parts.append("</svg>")
    return "".join(parts)


def _risks_section(result: Mapping[str, Any], ctx: Mapping[str, Any], level: int) -> str:
    coverage = _coverage(result)
    red_flags_root = _as_dict(result.get("red_flags"))
    findings_raw = _as_list(red_flags_root.get("findings"))
    if not findings_raw:
        findings_raw = _as_list(_research(result).get("red_flags"))
    findings = [_as_dict(f) for f in findings_raw if _as_dict(f)]
    adversarial = _as_dict(_forecast(result).get("adversarial_review"))
    challenges = [_as_dict(c) for c in _as_list(adversarial.get("material_challenges")) if _as_dict(c)]
    challenges.sort(key=lambda c: _SEVERITY_RANK.get(str(c.get("severity") or "medium").lower(), 2))
    unknowns = [str(u) for u in _as_list(_research(result).get("unknowns")) if isinstance(u, str) and u.strip()]
    categories = _as_dict(coverage.get("categories"))
    if not (coverage or findings or challenges or unknowns):
        return ""
    parts = [f'<section class="panel" id="{ctx["prefix"]}risks"><h{level}>Risks and red flags</h{level}>']
    assessed = _num(coverage.get("assessed_fraction"))
    if coverage:
        chart = _coverage_svg(coverage)
        if chart:
            parts.append(
                f'<figure class="chart">{chart}<figcaption>Risk-rule coverage: {_esc_text(_fmt_frac_pct(assessed, 1))} assessed overall. Insufficient coverage is not low risk.</figcaption></figure>'
            )
        elif assessed is not None:
            parts.append(f"<p>Risk coverage: <strong>{_esc_text(_fmt_frac_pct(assessed, 1))}</strong> assessed ({_esc_text(_str_val(coverage.get('overall')) or '')}).</p>")
    if challenges:
        items = []
        for challenge in challenges:
            severity = str(challenge.get("severity") or "medium").lower()
            badge_cls = "badge bad" if severity in ("high", "critical") else ("badge warn" if severity == "medium" else "badge")
            badges = _cite_badges(ctx, challenge.get("evidence_ids") or [])
            review = _str_val(challenge.get("suggested_review"))
            items.append(
                f'<li><span class="{badge_cls}">{_esc_text(severity)}</span> <strong>{_esc_text(_humanize(challenge.get("assumption_metric") or "challenge"))}:</strong> '
                f"{_esc_text(challenge.get('challenge') or '')} {badges}" + (f'<br><span class="muted">Suggested review: {_esc_text(review)}</span>' if review else "") + "</li>"
            )
        parts.append(f"<h3>Prioritized adversarial challenges</h3><ul>{''.join(items)}</ul>")
    if findings:

        def finding_rank(finding: Mapping[str, Any]) -> tuple:
            status = str(finding.get("status") or "").lower()
            severity = str(finding.get("severity") or "").lower()
            actionable = 0 if status not in ("clear", "informational", "none", "") else 1
            return (actionable, _SEVERITY_RANK.get(severity, 3), str(finding.get("name") or finding.get("rule_id") or ""))

        ordered = sorted(findings, key=finding_rank)
        rows = []
        for finding in ordered[:40]:
            name = _str_val(finding.get("name")) or _str_val(finding.get("rule_id")) or _str_val(finding.get("finding_id")) or "Finding"
            statement = _str_val(finding.get("statement")) or ""
            status = _str_val(finding.get("status")) or _UNAVAILABLE
            severity = _str_val(finding.get("severity")) or _UNAVAILABLE
            badges = _cite_badges(ctx, finding.get("evidence_ids") or finding.get("evidence") or [])
            rows.append(f"<tr><td>{_esc_text(_humanize(name))}</td><td>{_esc_text(status)}</td><td>{_esc_text(severity)}</td><td>{_esc_text(_humanize_tokens(statement))} {badges}</td></tr>")
        parts.append(
            f'<h3>Red-flag findings</h3><div class="table-wrap"><table><thead><tr><th>Finding</th><th>Status</th><th>Severity</th><th>Statement</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
        )
    if categories:
        rows = []
        for key, raw in categories.items():
            category = _as_dict(raw)
            label = _str_val(category.get("label")) or _humanize(key)
            state = _str_val(category.get("state")) or _UNAVAILABLE
            frac = _num(category.get("assessed_fraction"))
            applicable = category.get("applicable_rules")
            rows.append(
                f'<tr><td>{_esc_text(label)}</td><td>{_esc_text(_humanize(state))}</td><td class="n">{_esc_text(_fmt_frac_pct(frac, 1))}</td><td class="n">{_esc_text(_fmt_scalar(applicable))}</td></tr>'
            )
        if rows:
            parts.append(
                f'<h3>Coverage by category</h3><div class="table-wrap"><table><thead><tr><th>Category</th><th>State</th><th class="n">Assessed</th><th class="n">Applicable rules</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
            )
    # Unassessed items
    unassessed: list[str] = []
    per_rule = _as_dict(coverage.get("per_rule"))
    for rule_id, raw in per_rule.items():
        state = str(_as_dict(raw).get("state") or "")
        if state in ("unassessed", "insufficient_evidence"):
            unassessed.append(f"{rule_id} ({state})")
    if not unassessed:
        for raw in categories.values():
            for rule in _as_list(_as_dict(raw).get("unassessed_rules")):
                if isinstance(rule, str):
                    unassessed.append(rule)
    if unassessed:
        chips = "".join(f"<li>{_esc_text(u)}</li>" for u in unassessed[:60])
        parts.append(
            f'<details><summary>Unassessed / insufficient-evidence items ({len(unassessed)})</summary><div class="details-body"><ul class="chips">{chips}</ul><p class="muted">Unassessed is not the same as clear: these rules lack sufficient evidence.</p></div></details>'
        )
    if unknowns:
        items = "".join(f"<li>{_esc_text(u)}</li>" for u in unknowns[:20])
        parts.append(f"<h3>Open unknowns</h3><ul>{items}</ul>")
    consequences = _as_dict(result.get("redflag_consequences"))
    if consequences:
        eligibility_note = _as_dict(consequences.get("purchase_eligibility"))
        bits = []
        for key in ("confidence_penalty", "valuation_haircut"):
            if consequences.get(key) is not None:
                bits.append(f"{_humanize(key)}: {_fmt_scalar(consequences.get(key))}")
        if _str_val(eligibility_note.get("note")):
            bits.append(str(eligibility_note.get("note")))
        if bits:
            parts.append(f'<p class="muted">Consequences: {_esc_text("; ".join(bits))}</p>')
    parts.append("</section>")
    return "".join(parts)


def _management_section(result: Mapping[str, Any], ctx: Mapping[str, Any], level: int) -> str:
    research = _research(result)
    governance = _as_dict(research.get("management_and_governance"))
    guidance = _as_dict(research.get("management_guidance_and_accuracy"))
    combined: list[Any] = []
    seen: set[str] = set()
    for source in (_as_list(governance.get("claims")), _as_list(guidance.get("claims"))):
        for claim in source:
            text = _claim_text(claim)
            if text and text not in seen:
                seen.add(text)
                combined.append(claim)
    adversarial = _as_dict(_forecast(result).get("adversarial_review"))
    challenges = [_as_dict(c) for c in _as_list(adversarial.get("material_challenges")) if _as_dict(c)]
    reviews: list[str] = []
    for challenge in challenges:
        review = _str_val(challenge.get("suggested_review"))
        if review and review not in reviews:
            reviews.append(_humanize_tokens(review))
    invalidations: list[str] = []
    for challenge in challenges:
        flaw = _str_val(challenge.get("mechanism_flaw"))
        metric = _str_val(challenge.get("assumption_metric")) or "Challenge"
        if flaw:
            invalidations.append(f"{_humanize(metric)}: {_humanize_tokens(flaw)}")
    keywords = ("buyback", "repurchase", "dividend", "acquisition", "capital allocation", "capex")
    capital_claims = [c for c in combined if any(k in (_claim_text(c) or "").lower() for k in keywords)]
    facts = _as_dict(_as_dict(research.get("financial_position")).get("facts"))
    capital_facts = [(k, _fact_value(facts.get(k))) for k in ("buybacks", "dividends_paid", "capex") if _fact_value(facts.get(k)) is not None]
    if not (combined or reviews or invalidations or capital_claims or capital_facts):
        return ""
    parts = [f'<section class="panel" id="{ctx["prefix"]}management"><h{level}>Management and monitoring</h{level}>']
    claims_html = _claims_list(ctx, combined, limit=8)
    if claims_html:
        parts.append(f"<h3>Management and guidance evidence</h3>{claims_html}")
        guide_count = guidance.get("guidance_evidence_count", governance.get("guidance_evidence_count"))
        if guide_count is not None:
            parts.append(f'<p class="muted">Guidance evidence items: {_esc_text(_fmt_scalar(guide_count))}.</p>')
    if capital_claims or capital_facts:
        parts.append("<h3>Capital allocation</h3>")
        cap_html = _claims_list(ctx, capital_claims, limit=5)
        if cap_html:
            parts.append(cap_html)
        if capital_facts:
            fact_rows = "".join(f'<tr><td>{_esc_text(_humanize(k))}</td><td class="n">{_esc_text(_fmt_general(v))}</td></tr>' for k, v in capital_facts)
            parts.append(f'<div class="table-wrap"><table><tbody>{fact_rows}</tbody></table></div>')
    if invalidations:
        parts.append(f"<h3>Thesis-invalidating conditions (from adversarial review)</h3><ul>{''.join(f'<li>{_esc_text(x)}</li>' for x in invalidations[:8])}</ul>")
    if reviews:
        parts.append(f"<h3>Suggested reviews to monitor</h3><ul>{''.join(f'<li>{_esc_text(x)}</li>' for x in reviews[:10])}</ul>")
    parts.append("</section>")
    return "".join(parts)


def _confidence_section(result: Mapping[str, Any], ctx: Mapping[str, Any], level: int) -> str:
    confidence = _confidence(result)
    eligibility = _as_dict(result.get("eligibility"))
    analysis_status = _as_dict(result.get("analysis_status"))
    categories = _as_dict(confidence.get("category_assessment"))
    score = _num(confidence.get("overall_score_0_100"))
    if not (confidence or eligibility or analysis_status):
        return ""
    parts = [f'<section class="panel" id="{ctx["prefix"]}confidence"><h{level}>Confidence and research status</h{level}>']
    if score is not None:
        label = _str_val(confidence.get("confidence_label")) or ""
        width_pct = max(0.0, min(100.0, score))
        parts.append(
            f"<p>Overall confidence score: <strong>{_esc_text(_fmt_general(score))} / 100</strong>"
            + (f" ({_esc_text(label)})" if label else "")
            + f'</p><div class="score-bar" role="img" aria-label="Confidence score {_esc_attr(_fmt_general(score))} out of 100"><span style="width:{width_pct:.1f}%"></span></div>'
        )
        note = _str_val(confidence.get("investment_attractiveness_note"))
        if note:
            parts.append(f'<p class="muted">{_esc_text(note)}</p>')
    if categories:
        rows = []
        for key, raw in categories.items():
            category = _as_dict(raw)
            issues = _as_list(category.get("issues"))
            issue_text = "; ".join(str(x) for x in issues if isinstance(x, str) and x.strip())
            rows.append(
                f'<tr><td>{_esc_text(_humanize(key))}</td><td class="n">{_esc_text(_fmt_general(_num(category.get("score"))))}</td>'
                f"<td>{_esc_text(_str_val(category.get('label')) or _UNAVAILABLE)}</td><td>{_esc_text(issue_text)}</td></tr>"
            )
        parts.append(
            f'<h3>Confidence by category</h3><div class="table-wrap"><table><thead><tr><th>Category</th><th class="n">Score</th><th>Label</th><th>Issues</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
        )
    status_rows: list[tuple[str, str]] = []
    publication = _as_dict(result.get("publication"))
    publishable = eligibility.get("point_estimate_publishable")
    if publishable is None:
        publishable = publication.get("point_estimate_publishable")
    for label_text, value in (
        ("Manual review required", eligibility.get("manual_review_required")),
        ("Conditional valuation", eligibility.get("conditional_valuation")),
        ("Eligible for valuation-driven allocation", eligibility.get("eligible_for_valuation_driven_allocation")),
        ("Eligible overall", eligibility.get("eligible")),
        ("Eligible for portfolio risk analysis", eligibility.get("eligible_for_portfolio_risk_analysis")),
        ("Point estimate publishable", publishable),
        ("Valuation available", eligibility.get("valuation_available")),
        ("Research available", eligibility.get("research_available")),
        ("Financially reconciled", eligibility.get("financially_reconciled")),
    ):
        if value is None:
            continue
        status_rows.append((label_text, _esc_text(_fmt_bool(value))))
    if analysis_status:
        status_label = _str_val(analysis_status.get("label")) or _str_val(analysis_status.get("status"))
        if status_label:
            status_rows.append(("Analysis status", _esc_text(status_label)))
        reason = _str_val(analysis_status.get("reason"))
        if reason:
            status_rows.append(("Analysis status reason", _esc_text(reason)))
    if status_rows:
        parts.append(f"<h3>Research status</h3>{_scalar_table(status_rows)}")
    if eligibility.get("manual_review_required") is True:
        parts.append('<div class="banner" role="note"><strong>Manual review required.</strong> Do not use this valuation for automatic allocation until the flagged items are reviewed.</div>')
    for field, heading in (("restrictions", "Allocation restrictions"), ("flags", "Eligibility flags"), ("conditions", "Eligibility conditions")):
        items = [str(x) for x in _as_list(eligibility.get(field)) if isinstance(x, str) and x.strip()]
        if items:
            human_items = "".join(f"<li>{_esc_text(_flag_label(x))}</li>" for x in items)
            parts.append(f"<h3>{_esc_text(heading)}</h3><ul>{human_items}</ul>")
            raw_items = "".join(f"<li><code>{_esc_text(x)}</code></li>" for x in items)
            parts.append(f'<details><summary>Technical codes: {_esc_text(heading.lower())}</summary><div class="details-body"><ul>{raw_items}</ul></div></details>')
    reasons = [str(x) for x in _as_list(confidence.get("reasons")) if isinstance(x, str) and x.strip()]
    if reasons:
        parts.append(f"<h3>Confidence reasons</h3><ul>{''.join(f'<li>{_esc_text(_humanize_prefix(_truncate(r, 300)))}</li>' for r in reasons[:8])}</ul>")
    parts.append("</section>")
    return "".join(parts)


def _error_items(errors: Any) -> list[str]:
    items: list[str] = []
    for item in _as_list(errors):
        if isinstance(item, str) and item.strip():
            items.append(item.strip())
            continue
        record = _as_dict(item)
        if not record:
            continue
        parts = []
        for key in ("ticker", "company", "status", "code", "message", "error", "detail", "reason"):
            value = record.get(key)
            if isinstance(value, (str, int, float)) and str(value).strip():
                parts.append(str(value).strip())
        if not parts:
            parts = [str(v) for v in record.values() if isinstance(v, (str, int, float)) and str(v).strip()]
        if parts:
            items.append(" — ".join(parts))
    return items


def _evidence_section(result: Mapping[str, Any], ctx: Mapping[str, Any], level: int, errors: Any) -> str:
    evidence = [_as_dict(e) for e in _as_list(result.get("evidence")) if _as_dict(e)]
    summary = _as_dict(result.get("evidence_summary"))
    cost = _cost_of_capital(result)
    quality = _as_dict(result.get("financial_data_quality"))
    limitations = [str(x) for x in _as_list(result.get("limitations")) if isinstance(x, str) and x.strip()]
    interventions = [str(x) for x in _as_list(result.get("interventions")) if isinstance(x, str) and x.strip()]
    error_items = _error_items(errors)
    has_appendix = bool(evidence or summary or cost or quality or limitations or interventions or error_items or result.get("claim_bounds") or result.get("cache") or result.get("ai_usage"))
    if not has_appendix:
        return ""
    parts = [f'<section class="panel" id="{ctx["prefix"]}evidence"><h{level}>Evidence and methodology</h{level}>']
    if evidence:
        total = summary.get("total_records", len(evidence))
        parts.append(f"<p>{len(evidence)} evidence records ({_esc_text(_fmt_scalar(total))} in summary). Citation badges elsewhere link to the records below by evidence ID.</p>")
        by_kind = _as_dict(summary.get("by_kind"))
        if by_kind:
            kind_rows = "".join(f'<tr><td>{_esc_text(_humanize(str(k)))}</td><td class="n">{_esc_text(_fmt_scalar(v))}</td></tr>' for k, v in sorted(by_kind.items()) if _num(v) is not None)
            if kind_rows:
                parts.append(f'<div class="table-wrap"><table><thead><tr><th>Evidence kind</th><th class="n">Count</th></tr></thead><tbody>{kind_rows}</tbody></table></div>')
        details_parts = []
        for record in evidence:
            eid = _str_val(record.get("evidence_id")) or "evidence"
            anchor = ctx["evidence_map"].get(eid, f"{ctx['prefix']}evidence-{_slug(eid)}")
            kind = _humanize(_str_val(record.get("kind")) or "")
            provider = _str_val(record.get("provider")) or ""
            locator = _str_val(record.get("locator")) or ""
            summary_text = _join_present([eid, kind, provider, _truncate(locator, 90) if locator else None], " · ")
            body_rows: list[tuple[str, str]] = []
            for label_text, key in (
                ("Kind", "kind"),
                ("Provider", "provider"),
                ("Publisher", "publisher"),
                ("Locator", "locator"),
                ("Available at", "available_at"),
                ("Retrieved at", "retrieved_at"),
                ("Rights", "rights"),
            ):
                value = _str_val(record.get(key))
                if value:
                    display_value = _humanize(value) if key == "kind" else value
                    body_rows.append((label_text, _esc_text(display_value)))
            source_url = record.get("source_url")
            safe_source = _safe_href(source_url) if _str_val(source_url) else None
            source_html = _link(safe_source, source_url) if safe_source else ""
            text_value = _str_val(record.get("text")) or ""
            # Strip markdown link syntax so evidence suffixes are never
            # rendered as markup; the remaining text is escaped.
            text_value = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", r"\1", text_value)
            text_html = f'<blockquote class="evidence-text">{_esc_text(_truncate(text_value, 2500))}</blockquote>' if text_value else ""
            details_parts.append(
                f'<details id="{_esc_attr(anchor)}"><summary>{_esc_text(summary_text)}</summary><div class="details-body">'
                + _scalar_table(body_rows)
                + (f"<p>Source: {source_html}</p>" if source_html else "")
                + text_html
                + "</div></details>"
            )
        parts.append(f"<h3>Evidence register</h3><div>{''.join(details_parts)}</div>")
    # Methodology details disclosure
    methodology_parts: list[str] = []
    model = _valuation_model(result)
    valuation_range = _as_dict(ctx["range"])
    basis = _str_val(valuation_range.get("basis"))
    plausible_basis = _str_val(_as_dict(valuation_range.get("plausible_range")).get("basis"))
    if basis or plausible_basis:
        methodology_parts.append(f"<p><strong>Range basis:</strong> {_esc_text(_join_present([basis, plausible_basis], ' '))}</p>")
    combination = model.get("method_combination") or _valuation(result).get("method_combination")
    if isinstance(combination, str) and combination.strip():
        methodology_parts.append(f"<p><strong>Method combination:</strong> {_esc_text(combination.strip())}</p>")
    elif isinstance(combination, dict):
        rows = _dict_scalar_rows(combination)
        if rows:
            methodology_parts.append("<p><strong>Method combination:</strong></p>" + _scalar_table(rows))
    departures = _as_list(_as_dict(_forecast(result).get("economic_validation")).get("material_departures"))
    if departures:
        rows = []
        for item in departures[:8]:
            record = _as_dict(item)
            metric = _str_val(record.get("metric")) or "assumption"
            reasons = ", ".join(_humanize(str(x)) for x in _as_list(record.get("material_reasons")) if isinstance(x, str))
            rows.append(f"<tr><td>{_esc_text(_humanize(metric))}</td><td>{_esc_text(reasons)}</td></tr>")
        methodology_parts.append("<h4>Material forecast departures</h4>" + f'<div class="table-wrap"><table><tbody>{"".join(rows)}</tbody></table></div>')
    fixture = _as_dict(_forecast(result).get("assumptions_fixture"))
    if fixture:
        fixture_rows = []
        for key in ("terminal_growth", "terminal_roi", "terminal_margin", "archetype"):
            if fixture.get(key) is not None:
                value = fixture.get(key)
                formatted = _fmt_frac_pct(value, 1) if _num(value) is not None and key in ("terminal_growth", "terminal_roi", "terminal_margin") else _fmt_scalar(value)
                fixture_rows.append((_humanize(key), _esc_text(formatted)))
        fallback_notes = [str(x) for x in _as_list(fixture.get("fallback_notes")) if isinstance(x, str)]
        if fixture_rows:
            methodology_parts.append("<h4>Forecast fixture assumptions</h4>" + _scalar_table(fixture_rows))
        if fallback_notes:
            methodology_parts.append(f"<ul>{''.join(f'<li>{_esc_text(x)}</li>' for x in fallback_notes[:8])}</ul>")
    if methodology_parts:
        parts.append(f'<details><summary>Methodology</summary><div class="details-body">{"".join(methodology_parts)}</div></details>')
    if cost:
        rows = _dict_scalar_rows(cost, limit=24)
        warning_items = [str(w) for w in _as_list(cost.get("warnings")) if isinstance(w, str)]
        details = ""
        if rows:
            details += _scalar_table(rows)
        if warning_items:
            details += f"<ul>{''.join(f'<li>{_esc_text(_truncate(w, 300))}</li>' for w in warning_items[:12])}</ul>"
        if details:
            parts.append(f'<details><summary>Cost of capital</summary><div class="details-body">{details}</div></details>')
    if quality:
        rows = []
        for key in ("reporting_currency", "annual_report_date", "anchor_basis", "missing_metric_count", "stale_metric_count"):
            if quality.get(key) is not None:
                rows.append((_humanize(key), _esc_text(_fmt_scalar(quality.get(key)))))
        freshness = _freshness(result)
        inner = ""
        if rows:
            inner += _scalar_table(rows)
        if freshness:
            fresh_rows = _dict_scalar_rows(freshness, limit=8)
            # Skip nested earnings release dict (handled by scalar filter)
            if fresh_rows:
                inner += "<h4>Financial freshness</h4>" + _scalar_table(fresh_rows)
            note = _str_val(freshness.get("note"))
            if note:
                inner += f"<p>{_esc_text(note)}</p>"
        periods = _as_dict(quality.get("metric_periods"))
        if periods:
            p_rows = "".join(f"<tr><td>{_esc_text(_humanize(str(k)))}</td><td>{_esc_text(_period_label(str(v)))}</td></tr>" for k, v in sorted(periods.items()))
            inner += f'<h4>Metric periods</h4><div class="table-wrap"><table><tbody>{p_rows}</tbody></table></div>'
        if inner:
            parts.append(f'<details><summary>Data quality</summary><div class="details-body">{inner}</div></details>')
    claim_bounds = _as_dict(result.get("claim_bounds"))
    if claim_bounds:
        _cb_keys = (
            ("claim_bounds_material", "point_estimate_refused")
            if ctx["withheld"]
            else ("total_claim_bound", "low_value_per_share", "high_value_per_share", "claim_bounds_material", "point_estimate_refused")
        )
        rows = _dict_scalar_rows({k: claim_bounds.get(k) for k in _cb_keys if claim_bounds.get(k) is not None})
        unresolved = [_humanize(str(x)) for x in _as_list(claim_bounds.get("unresolved_items")) if isinstance(x, str)]
        inner = _scalar_table(rows) + (f"<p>Unresolved claim items: {_esc_text(', '.join(unresolved))}.</p>" if unresolved else "")
        method_text = _str_val(claim_bounds.get("method"))
        if method_text:
            inner += f"<p>{_esc_text(method_text)}</p>"
        if inner:
            parts.append(f'<details><summary>Claim bounds</summary><div class="details-body">{inner}</div></details>')
    if limitations:
        parts.append(f'<details><summary>Limitations</summary><div class="details-body"><ul>{"".join(f"<li>{_esc_text(x)}</li>" for x in limitations[:20])}</ul></div></details>')
    if interventions:
        parts.append(f'<details><summary>Interventions</summary><div class="details-body"><ul>{"".join(f"<li>{_esc_text(x)}</li>" for x in interventions[:20])}</ul></div></details>')
    # Diagnostics (technical appendix only)
    diag_parts: list[str] = []
    if error_items:
        diag_parts.append(f"<h4>Run errors</h4><ul>{''.join(f'<li>{_esc_text(x)}</li>' for x in error_items[:20])}</ul>")
    ai_usage = _as_dict(result.get("ai_usage"))
    if ai_usage:
        rows = _dict_scalar_rows(ai_usage, limit=12)
        if rows:
            diag_parts.append("<h4>AI usage</h4>" + _scalar_table(rows))
    cache = _as_dict(result.get("cache"))
    if cache:
        cache_rows = []
        if _str_val(cache.get("cache_root")):
            cache_rows.append(("Cache root", _esc_text(cache.get("cache_root"))))
        files = _as_list(cache.get("pre_existing_files"))
        if files:
            cache_rows.append(("Cached files recorded", _esc_text(str(len(files)))))
        if cache_rows:
            diag_parts.append("<h4>Cache</h4>" + _scalar_table(cache_rows))
    reliability = _as_dict(result.get("valuation_reliability"))
    if reliability:
        rows = _dict_scalar_rows(reliability, limit=10)
        if rows:
            diag_parts.append("<h4>Valuation reliability</h4>" + _scalar_table(rows))
    if diag_parts:
        parts.append(f'<details><summary>Diagnostics</summary><div class="details-body">{"".join(diag_parts)}</div></details>')
    parts.append("</section>")
    return "".join(parts)


_SECTION_DEFS = [
    ("overview", "Overview", _overview_section),
    ("thesis", "Investment thesis", _thesis_section),
    ("financials", "Business and financials", _business_section),
    ("dependencies", "Economic dependencies", _dependencies_section),
    ("valuation", "Valuation", _valuation_section),
    ("expectations", "Market expectations", _reverse_section),
    ("sensitivity", "Sensitivity and scenarios", _sensitivity_section),
    ("peers", "Competitive comparison", _peers_section),
    ("risks", "Risks and red flags", _risks_section),
    ("management", "Management and monitoring", _management_section),
    ("confidence", "Confidence and research status", _confidence_section),
    ("evidence", "Evidence and methodology", _evidence_section),
]


def _company_article(result: Mapping[str, Any], prefix: str, multi: bool, errors: Any) -> tuple[str, list[tuple[str, str]]]:
    ctx = _ctx(result, prefix)
    level = 3 if multi else 2
    rendered: list[tuple[str, str, str]] = []
    for section_id, label, renderer in _SECTION_DEFS:
        anchor = f"{prefix}{section_id}"
        html_text = renderer(result, ctx, level, errors) if renderer is _evidence_section else renderer(result, ctx, level)  # type: ignore[operator]
        if html_text.strip():
            rendered.append((anchor, label, html_text))
    nav_items = [(anchor, label) for anchor, label, _ in rendered]
    if multi:
        meta = _join_present(
            [
                ctx["ticker"],
                _str_val(ctx["identity"].get("exchange")),
                _str_val(ctx["market"].get("sector")) or _str_val(ctx["market"].get("industry")),
                f"As of {_str_val(result.get('as_of'))}" if _str_val(result.get("as_of")) else None,
            ]
        )
        subnav = ""
        if nav_items:
            subnav = (
                '<nav class="no-print" aria-label="Company sections"><ul style="display:flex;flex-wrap:wrap;gap:4px;list-style:none;margin:0 0 12px;padding:0">'
                + "".join(f'<li><a href="#{_esc_attr(a)}">{_esc_text(lbl)}</a></li>' for a, lbl in nav_items)
                + "</ul></nav>"
            )
        article = (
            f'<article class="company" id="company-{_esc_attr(ctx["slug"])}">'
            f"<h2>{_esc_text(ctx['name'])} ({_esc_text(ctx['ticker'])})</h2>"
            f'<p class="muted">{_esc_text(meta)}</p>{subnav}' + "".join(html_text for _, _, html_text in rendered) + "</article>"
        )
        return article, nav_items
    return "".join(html_text for _, _, html_text in rendered), nav_items


def _dashboard(results: list, contexts: list[dict]) -> str:
    header_cells = []
    for label, key in (
        ("Ticker", None),
        ("Company", "company"),
        ("Price", "price"),
        ("Base value", "base"),
        ("Upside / downside", "upside"),
        ("Confidence", "confidence"),
        ("Review status", "review"),
    ):
        if key is None:
            header_cells.append(f"<th>{_esc_text(label)}</th>")
        else:
            header_cells.append(f'<th class="sortable" aria-sort="none"><button type="button" class="sort-btn">{_esc_text(label)}</button></th>')
    body_rows = []
    for result, ctx in zip(results, contexts, strict=False):
        anchor = f"company-{ctx['slug']}"
        price = ctx["price"]
        base = ctx["base"]
        upside = ctx["upside"]
        confidence = _confidence(result)
        score = _num(confidence.get("overall_score_0_100"))
        eligibility = _as_dict(result.get("eligibility"))
        if ctx["withheld"]:
            review = _suppressed_word(ctx)
            base_text, upside_text = review, review
            base_sort, upside_sort = "", ""
        else:
            if eligibility.get("manual_review_required") is True:
                review = "Manual review"
            elif ctx.get("conditional"):
                review = "Conditional"
            elif base is not None:
                review = "Published"
            else:
                review = _UNAVAILABLE
            base_text = _fmt_money(base, ctx["currency"])
            upside_text = _fmt_pct_points(upside, 1)
            base_sort = str(base) if base is not None else ""
            upside_sort = str(upside) if upside is not None else ""
        label = _str_val(confidence.get("confidence_label")) or ""
        score_text = f"{_fmt_general(score)} ({label})" if score is not None else _UNAVAILABLE
        body_rows.append(
            f"<tr><td><code>{_esc_text(ctx['ticker'])}</code></td>"
            f'<td data-sort="{_esc_attr(ctx["name"])}"><a href="#{_esc_attr(anchor)}">{_esc_text(ctx["name"])}</a></td>'
            f'<td class="n" data-sort="{_esc_attr(price if price is not None else "")}">{_esc_text(_fmt_money(price, ctx.get("price_currency")))}</td>'
            f'<td class="n" data-sort="{_esc_attr(base_sort)}">{_esc_text(base_text)}</td>'
            f'<td class="n" data-sort="{_esc_attr(upside_sort)}">{_esc_text(upside_text)}</td>'
            f'<td class="n" data-sort="{_esc_attr(score if score is not None else "")}">{_esc_text(score_text)}</td>'
            f"<td>{_esc_text(review)}</td></tr>"
        )
    return (
        '<section class="panel" id="dashboard"><h2>Comparison dashboard</h2>'
        '<p class="muted">Select a column header to sort. Each company below is a full investor report anchored from this dashboard.</p>'
        f'<div class="table-wrap"><table class="sortable-table"><thead><tr>{"".join(header_cells)}</tr></thead><tbody>{"".join(body_rows)}</tbody></table></div></section>'
    )


def _document(title: str, nav_html: str, body_html: str) -> str:
    return (
        '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_esc_text(title)}</title>\n<style>\n{_CSS}\n</style>\n</head>\n<body>\n"
        '<div class="layout">\n'
        f'<header class="site-header"><h1>{_esc_text(title)}</h1><p>Structured investment research report — rendered offline from the frozen analysis result. Markdown and JSON remain the text and data records; this page is the investor view.</p></header>\n'
        f"{nav_html}\n<main>\n{body_html}\n</main>\n</div>\n"
        f"<script>\n{_JS}\n</script>\n</body>\n</html>\n"
    )


def render_analysis_html(
    report: Mapping[str, Any],
    *,
    title: str | None = None,
    errors: Sequence[Mapping[str, Any]] | None = None,
) -> str:
    """Render a standalone interactive HTML research report from structured results."""
    safe_report: Mapping[str, Any] = report if isinstance(report, Mapping) else {}
    raw_results = safe_report.get("results")
    results = [r for r in _as_list(raw_results) if isinstance(r, Mapping)]
    effective_errors: Any = errors if errors is not None else safe_report.get("errors")
    if len(results) == 0:
        doc_title = title or "Investment research report"
        error_items = _error_items(effective_errors)
        bits: list[str] = []
        run_status = _str_val(safe_report.get("run_status")) or _str_val(safe_report.get("status"))
        if run_status:
            bits.append(f"Run status: {run_status}")
        tickers = [str(t) for t in _as_list(safe_report.get("tickers")) if isinstance(t, str) and t.strip()]
        if tickers:
            bits.append(f"Requested tickers: {', '.join(tickers)}")
        as_of = _str_val(safe_report.get("as_of"))
        if as_of:
            bits.append(f"As of: {as_of}")
        errors_html = ""
        if error_items:
            errors_html = f"<h3>Errors</h3><ul>{''.join(f'<li>{_esc_text(x)}</li>' for x in error_items[:20])}</ul>"
        body = (
            '<section class="panel" id="status"><h2>No analysis results available</h2>'
            "<p>No completed company results were available to render. "
            "If a run failed, the errors below summarise the failure; otherwise re-run the analysis.</p>"
            + (f'<p class="muted">{_esc_text(_join_present(bits, " · "))}</p>' if bits else "")
            + errors_html
            + "</section>"
        )
        nav = '<nav class="sidebar" aria-label="Report sections"><h2>Report</h2><ul><li><a href="#status">Status</a></li></ul></nav>'
        return _document(doc_title, nav, body)
    if len(results) == 1:
        result = results[0]
        ctx = _ctx(result, "")
        doc_title = title or f"{ctx['name']} ({ctx['ticker']}) — Investment research report"
        body, nav_items = _company_article(result, "", multi=False, errors=effective_errors)
        nav_links = "".join(f'<li><a href="#{_esc_attr(a)}">{_esc_text(lbl)}</a></li>' for a, lbl in nav_items)
        nav = f'<nav class="sidebar" aria-label="Report sections"><h2>Report sections</h2><ul>{nav_links}</ul></nav>'
        return _document(doc_title, nav, body)
    # Multi-company
    contexts: list[dict] = []
    seen_slugs: dict[str, int] = {}
    articles: list[str] = []
    nav_company_links: list[str] = []
    for result in results:
        probe = _ctx(result, "")
        slug = probe["slug"]
        count = seen_slugs.get(slug, 0)
        seen_slugs[slug] = count + 1
        unique_slug = slug if count == 0 else f"{slug}-{count + 1}"
        prefix = f"{unique_slug}-"
        ctx = _ctx(result, prefix)
        if unique_slug != slug:
            ctx["slug"] = unique_slug
        contexts.append(ctx)
        nav_company_links.append(f'<li><a href="#company-{_esc_attr(unique_slug)}">{_esc_text(ctx["ticker"])} — {_esc_text(ctx["name"])}</a></li>')
        article, _ = _company_article(result, prefix, multi=True, errors=effective_errors)
        # Fix article id when slug was deduplicated
        if unique_slug != slug:
            article = article.replace(f'id="company-{slug}"', f'id="company-{unique_slug}"', 1)
        articles.append(article)
    doc_title = title or "Investment research — comparison report"
    dashboard = _dashboard(results, contexts)
    nav_links = "".join(nav_company_links)
    nav = f'<nav class="sidebar" aria-label="Report sections"><h2>Companies</h2><ul><li><a href="#dashboard">Comparison dashboard</a></li>{nav_links}</ul></nav>'
    body = dashboard + "".join(articles)
    return _document(doc_title, nav, body)
