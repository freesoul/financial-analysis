"""Standalone interactive HTML renderer for the daily investment briefing.

Builds the page directly from the structured briefing report instead of
converting the Markdown rendering.  The document is self-contained (inline
CSS/JS only, works from ``file://``), uses only the standard library, and
follows the same privacy contract as the text renderers: the default view is
sanitized through :func:`invest.briefing.render.public_report` (no absolute
amounts, quantities, balances or account identifiers).

Interactive features are progressive enhancements: navigation and content
are readable without JavaScript, while search, filters, table sorting,
decision tabs and expand/collapse work when scripts are enabled.
"""

# ruff: noqa: E501, RUF001
# pylint: disable=line-too-long,protected-access,too-many-locals,too-many-branches,too-many-statements
from __future__ import annotations

import html
import re
from typing import Any

from .contracts import first_present
from .render import (
    _DEVELOPMENT_FIELDS,
    _attribution_value,
    _change_text,
    _components_text,
    _decision_groups,
    _exposure_text,
    _header,
    _hours,
    _issuer,
    _items,
    _label,
    _mapping,
    _price_line,
    _priority,
    _records,
    _region_rows,
    _share,
    _snapshot_age_hours,
    _source_text,
    _text,
    _top_holdings,
    is_withheld_valuation,
    public_report,
    sort_developments,
)

__all__ = ["render_briefing_html"]

_SAFE_URL_RE = re.compile(r"^(?:https?://|mailto:|#|/)")
_UNAVAILABLE = "unavailable"

_CSS = """
:root{color-scheme:light;--ink:#1a2332;--muted:#5b6b82;--line:#d5dde8;--blue:#1763c2;--amber-bg:#fff4d6;--amber-line:#d9a400;--red:#b42318;--green:#137547;--card:#f4f7fb;--radius:10px}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;color:var(--ink);background:#eef2f7;font-size:15px;line-height:1.55}
.layout{display:grid;grid-template-columns:255px minmax(0,1fr);gap:22px;max-width:1420px;margin:0 auto;padding:22px}
header.site-header{grid-column:1/-1;background:#fff;border:1px solid var(--line);border-radius:var(--radius);padding:20px 24px}
header.site-header h1{margin:0 0 6px;font-size:1.65rem;line-height:1.25}
header.site-header p{margin:2px 0;color:var(--muted)}
.header-meta{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:12px}
.header-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:14px}
nav.sidebar{position:sticky;top:18px;align-self:start;background:#fff;border:1px solid var(--line);border-radius:var(--radius);padding:14px;max-height:calc(100vh - 36px);overflow:auto}
nav.sidebar h2{font-size:.8rem;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);margin:0 0 8px}
nav.sidebar ul{list-style:none;margin:0;padding:0}
nav.sidebar a{display:flex;justify-content:space-between;gap:8px;align-items:center;padding:6px 10px;border-radius:6px;color:var(--blue);text-decoration:none;font-size:.92rem}
nav.sidebar a:hover{background:var(--card)}
nav.sidebar a.active{background:#dbeafe;font-weight:600}
nav.sidebar .nav-count{font-size:.72rem;background:#eef2f7;color:var(--muted);border-radius:999px;padding:1px 7px;font-variant-numeric:tabular-nums}
nav.sidebar .nav-sep{height:1px;background:var(--line);margin:10px 0}
.search-box{margin:0 0 12px}
.search-box input{width:100%;padding:8px 10px;border:1px solid var(--line);border-radius:8px;font-size:.92rem;background:#fbfcfe;color:var(--ink)}
.search-box input:focus{outline:2px solid #bfdbfe;border-color:var(--blue)}
.search-count{font-size:.78rem;color:var(--muted);margin-top:4px;min-height:1.1em}
main{min-width:0}
section.panel{background:#fff;border:1px solid var(--line);border-radius:var(--radius);padding:22px 26px;margin-bottom:20px;scroll-margin-top:16px}
h2{font-size:1.35rem;margin:.1em 0 .55em;border-bottom:1px solid var(--line);padding-bottom:.3em;display:flex;align-items:center;gap:10px;flex-wrap:wrap}
h2 .section-count{font-size:.78rem;font-weight:600;color:var(--muted);background:#eef2f7;border-radius:999px;padding:2px 9px}
h3{font-size:1.08rem;margin:1.2em 0 .45em}
h4{font-size:.97rem;margin:1em 0 .35em}
p{margin:.55em 0}
a{color:var(--blue)}
.muted{color:var(--muted);font-size:.9rem}
.num{font-variant-numeric:tabular-nums}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(175px,1fr));gap:12px;margin:14px 0}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);padding:14px}
.card .label{font-size:.76rem;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
.card .value{font-size:1.22rem;font-weight:700;font-variant-numeric:tabular-nums;margin:4px 0 2px;overflow-wrap:anywhere}
.card .sub{font-size:.82rem;color:var(--muted)}
.pos{color:var(--green)} .neg{color:var(--red)} .warn{color:#8a6100}
.banner{border:1px solid var(--amber-line);background:var(--amber-bg);border-radius:var(--radius);padding:13px 17px;margin:12px 0}
.banner.info{border-color:#93c5fd;background:#eff6ff}
.banner.quiet{border-color:#a7f3d0;background:#f0fdf4}
.banner.urgent{border-color:#fca5a5;background:#fef2f2}
.banner h3{margin:0 0 4px}
.banner ul{margin:6px 0;padding-left:1.25em}
.badge{display:inline-block;padding:1px 8px;border-radius:999px;font-size:.76rem;font-weight:600;background:#e2e8f0;color:#334155;vertical-align:middle;white-space:nowrap}
.badge.warn{background:#fde68a;color:#713f12}.badge.good{background:#bbf7d0;color:#14532d}.badge.bad{background:#fecaca;color:#7f1d1d}.badge.info{background:#bfdbfe;color:#1e3a5f}
.controls,.filter-bar,.tabs{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:10px 0}
button.action-btn,.filter-chip,.tab-btn{cursor:pointer;border:1px solid var(--blue);background:#fff;color:var(--blue);border-radius:8px;padding:5px 11px;font-size:.88rem;font-family:inherit}
button.action-btn:hover,.filter-chip:hover,.tab-btn:hover{background:#eff6ff}
.filter-chip.active,.tab-btn.active{background:var(--blue);color:#fff}
button.action-btn.secondary{border-color:var(--line);color:var(--ink)}
button.action-btn.secondary:hover{background:var(--card)}
.table-wrap{overflow-x:auto;margin:12px 0}
table{border-collapse:collapse;width:100%;font-size:.9rem;font-variant-numeric:tabular-nums}
th,td{border:1px solid var(--line);padding:7px 10px;text-align:left;vertical-align:top}
th{background:#f6f8fa;font-size:.82rem;white-space:nowrap}
td.n,th.n{text-align:right}
tbody tr:nth-child(even) td{background:#fafbfc}
th.sortable{padding:0}
th.sortable .sort-btn{cursor:pointer;border:none;background:none;color:inherit;font:inherit;font-weight:700;padding:7px 10px;width:100%;text-align:left}
th.sortable.n .sort-btn{text-align:right}
th.sortable .sort-btn::after{content:" ⇅";color:var(--muted);font-size:.78em}
th[data-sort-dir="asc"] .sort-btn::after{content:" ↑";color:var(--blue)}
th[data-sort-dir="desc"] .sort-btn::after{content:" ↓";color:var(--blue)}
.item-card{border:1px solid var(--line);border-left:4px solid var(--line);border-radius:var(--radius);padding:13px 16px;margin:11px 0;background:#fbfcfe}
.item-card.priority-critical{border-left-color:var(--red)}
.item-card.priority-high{border-left-color:#d97706}
.item-card.priority-medium{border-left-color:var(--amber-line)}
.item-card.priority-informational{border-left-color:#94a3b8}
.item-card h3{margin:.25em 0 .3em;font-size:1.02rem}
.item-head{display:flex;flex-wrap:wrap;gap:7px;align-items:center}
.item-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:0 20px}
dl.kv{display:grid;grid-template-columns:max-content minmax(0,1fr);gap:4px 14px;margin:8px 0}
dl.kv dt{font-weight:600;color:var(--muted);font-size:.86rem}
dl.kv dd{margin:0;overflow-wrap:anywhere}
details{border:1px solid var(--line);border-radius:var(--radius);padding:9px 13px;margin:9px 0;background:#fbfcfe}
details summary{cursor:pointer;font-weight:600}
details .details-body{margin-top:8px}
details details{background:#fff}
.chips{list-style:none;margin:6px 0;padding:0}
.chips li{display:inline-block;margin:3px 4px 3px 0;background:#eef2ff;border:1px solid var(--line);border-radius:999px;padding:2px 9px;font-size:.82rem}
ul.plain{margin:6px 0;padding-left:1.2em}
ul.plain li{margin:.25em 0}
.empty{color:var(--muted);font-style:italic;margin:8px 0}
.footer-note{color:var(--muted);font-size:.82rem;margin-top:8px}
@media (max-width:920px){.layout{grid-template-columns:1fr;padding:12px}nav.sidebar{position:static;max-height:none}nav.sidebar ul{display:flex;flex-wrap:wrap;gap:2px}nav.sidebar .nav-sep{display:none}section.panel{padding:16px}}
@media print{body{background:#fff}.layout{display:block;max-width:none;padding:0}nav.sidebar,.controls,.filter-bar,.tabs,.header-actions,.search-box,.no-print{display:none!important}[hidden]{display:block!important}section.panel{border:none;border-radius:0;break-inside:avoid-page}details .details-body{display:block}details{break-inside:avoid}header.site-header{border:none}}
""".strip()

_JS = """
(function(){
"use strict";
function each(list,fn){for(var i=0;i<list.length;i++){fn(list[i],i);}}
var state={query:"",priority:"all",decision:"all"};
function matches(el){
  var q=state.query;
  if(q){
    var hay=((el.getAttribute("data-search")||"")+" "+el.textContent).toLowerCase();
    if(hay.indexOf(q)===-1){return false;}
  }
  var kind=el.getAttribute("data-filterable");
  if(kind==="development"&&state.priority!=="all"&&el.getAttribute("data-priority")!==state.priority){return false;}
  if(kind==="decision"&&state.decision!=="all"&&el.getAttribute("data-group")!==state.decision){return false;}
  return true;
}
var filterables=document.querySelectorAll("[data-filterable]");
var search=document.getElementById("briefing-search");
var searchCount=document.getElementById("search-count");
function applyFilters(){
  var shown=0;
  each(filterables,function(el){
    var ok=matches(el);
    el.hidden=!ok;
    if(ok){shown++;}
  });
  if(searchCount){searchCount.textContent=state.query?(shown+" matching item"+(shown===1?"":"s")):"";}
}
if(search){
  search.addEventListener("input",function(){state.query=search.value.trim().toLowerCase();applyFilters();});
}
each(document.querySelectorAll(".filter-chip[data-priority]"),function(btn){
  btn.addEventListener("click",function(){
    state.priority=btn.getAttribute("data-priority")||"all";
    each(document.querySelectorAll(".filter-chip[data-priority]"),function(b){
      var on=(b===btn);b.classList.toggle("active",on);b.setAttribute("aria-pressed",on?"true":"false");
    });
    applyFilters();
  });
});
each(document.querySelectorAll(".tab-btn[data-decision-group]"),function(btn){
  btn.addEventListener("click",function(){
    state.decision=btn.getAttribute("data-decision-group")||"all";
    each(document.querySelectorAll(".tab-btn[data-decision-group]"),function(b){
      var on=(b===btn);b.classList.toggle("active",on);b.setAttribute("aria-pressed",on?"true":"false");
    });
    applyFilters();
  });
});
function cellSortValue(cell){
  if(!cell){return {n:null,s:""};}
  var raw=cell.getAttribute("data-sort");
  if(raw!==null&&raw!==""){var n=parseFloat(raw);if(!isNaN(n)){return {n:n,s:""};}}
  var text=cell.textContent.replace(/,/g,"").replace(/%/g,"").replace(/[+]/g,"").trim();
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
      var av=cellSortValue(a.cells[idx]);var bv=cellSortValue(b.cells[idx]);
      var cmp=0;
      if(av.n!==null&&bv.n!==null){cmp=av.n-bv.n;}
      else if(av.n!==null){cmp=-1;}else if(bv.n!==null){cmp=1;}else{cmp=av.s<bv.s?-1:(av.s>bv.s?1:0);}
      return dir==="asc"?cmp:-cmp;
    });
    each(rows,function(r){tbody.appendChild(r);});
  });
});
each(document.querySelectorAll("[data-details-action]"),function(btn){
  btn.addEventListener("click",function(){
    var open=btn.getAttribute("data-details-action")==="open";
    each(document.querySelectorAll("details.briefing-details"),function(d){d.open=open;});
  });
});
var printState=null;
window.addEventListener("beforeprint",function(){
  printState=[];
  each(document.querySelectorAll("details"),function(d){printState.push({el:d,open:d.open});d.open=true;});
});
window.addEventListener("afterprint",function(){
  if(!printState){return;}
  each(printState,function(saved){saved.el.open=saved.open;});printState=null;
});
each(document.querySelectorAll('a[href^="#"]'),function(link){
  link.addEventListener("click",function(){
    var id=link.getAttribute("href").slice(1);if(!id){return;}
    var target=document.getElementById(id);if(!target){return;}
    var node=target;
    while(node){if(node.tagName==="DETAILS"){node.open=true;}node=node.parentElement;}
  });
});
function initNav(){
  var links=document.querySelectorAll("nav.sidebar a[href^='#']");
  if(!links.length){return;}
  var byId={};
  each(links,function(link){byId[link.getAttribute("href").slice(1)]=link;});
  function setActive(id){
    each(links,function(link){link.classList.toggle("active",link.getAttribute("href")==="#"+id);});
  }
  if("IntersectionObserver" in window){
    var visible={};
    var observer=new IntersectionObserver(function(entries){
      each(entries,function(entry){
        if(entry.isIntersecting){visible[entry.target.id]=entry.intersectionRatio;}
        else{delete visible[entry.target.id];}
      });
      var best=null;var bestRatio=-1;
      each(Object.keys(visible),function(id){if(visible[id]>bestRatio){best=id;bestRatio=visible[id];}});
      if(best){setActive(best);}
    },{rootMargin:"-15% 0px -65% 0px",threshold:[0,0.05,0.25,0.5]});
    each(Object.keys(byId),function(id){var el=document.getElementById(id);if(el){observer.observe(el);}});
  }
}
initNav();
})();
""".strip()


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _safe_href(value: Any) -> str | None:
    raw = str(value or "").strip()
    if not raw or not _SAFE_URL_RE.match(raw):
        return None
    return raw


def _link(label: str, url: Any) -> str:
    href = _safe_href(url)
    if not href:
        return _esc(label)
    return f'<a href="{_esc(href)}" target="_blank" rel="noopener noreferrer">{_esc(label)}</a>'


def _tone(text: Any) -> str:
    lowered = _text(text, "").lower()
    if any(word in lowered for word in ("elevated", "high", "inadequate", "tight", "critical", "deteriorat", "contracting", "slowing")):
        return "warn" if "critical" not in lowered and "elevated" not in lowered and "inadequate" not in lowered else "bad"
    if any(word in lowered for word in ("diversified", "strong", "adequate", "moderate", "stable", "improving")):
        return "good"
    return "info"


def _badge(text: Any, tone: str = "") -> str:
    css = f"badge {tone}".strip()
    return f'<span class="{css}">{_esc(_text(text, _UNAVAILABLE) if text not in (None, "") else _UNAVAILABLE)}</span>'


def _priority_tone(priority: Any) -> str:
    level = str(priority or "").lower()
    if level == "critical":
        return "bad"
    if level == "high":
        return "warn"
    if level == "medium":
        return "info"
    return ""


def _panel(section_id: str, title: str, body: str, *, count: int | None = None, subtitle: str = "") -> str:
    badge = f'<span class="section-count">{count}</span>' if count is not None else ""
    sub = f'<p class="muted">{_esc(subtitle)}</p>' if subtitle else ""
    return f'<section class="panel" id="{_esc(section_id)}"><h2>{_esc(title)}{badge}</h2>{sub}{body}</section>'


def _empty(message: str) -> str:
    return f'<p class="empty">{_esc(message)}</p>'


def _kv(rows: list[tuple[str, Any]]) -> str:
    parts = []
    for label, value in rows:
        if value in (None, "", [], {}):
            continue
        rendered = str(value) if isinstance(value, _Html) else _esc(value)
        parts.append(f"<dt>{_esc(label)}</dt><dd>{rendered}</dd>")
    return f'<dl class="kv">{"".join(parts)}</dl>' if parts else ""


def _chip_list(items: list[Any], *, empty: str = "None") -> str:
    rows = [_text(item, "") for item in items if _text(item, "")]
    if not rows:
        return _empty(empty)
    return '<ul class="chips">' + "".join(f"<li>{_esc(row)}</li>" for row in rows) + "</ul>"


class _Html(str):
    """Marker type for pre-rendered (already escaped) table cell HTML."""


def _cell(value: Any) -> Any:
    return _Html(value)


def _table_html(headers: list[tuple[str, bool, str]], rows: list[list[tuple[Any, Any]]], *, empty: str, table_id: str = "") -> str:
    """Render a sortable table.

    ``headers`` entries are ``(label, numeric, sort_key)``.  ``rows`` cells are
    ``(display, sort_value)``.  Display values are escaped unless pre-rendered
    through :func:`_cell`.
    """
    if not rows:
        return _empty(empty)
    head_cells = []
    for label, numeric, _ in headers:
        cls = ' class="sortable n"' if numeric else ' class="sortable"'
        head_cells.append(f'<th{cls} aria-sort="none"><button type="button" class="sort-btn">{_esc(label)}</button></th>')
    body_rows = []
    for row in rows:
        cells = []
        for index, (display, sort_value) in enumerate(row):
            numeric = headers[index][1] if index < len(headers) else False
            cls = ' class="n"' if numeric else ""
            sort_attr = f' data-sort="{_esc(sort_value)}"' if sort_value is not None else ""
            escaped = str(display) if isinstance(display, _Html) else _esc(display)
            cells.append(f"<td{cls}{sort_attr}>{escaped}</td>")
        body_rows.append("<tr>" + "".join(cells) + "</tr>")
    table_attr = f' id="{_esc(table_id)}"' if table_id else ""
    return f'<div class="table-wrap"><table{table_attr}><thead><tr>{"".join(head_cells)}</tr></thead><tbody>{"".join(body_rows)}</tbody></table></div>'


def _sort_num(value: Any) -> str:
    number = value if isinstance(value, (int, float)) and not isinstance(value, bool) else None
    return "" if number is None else f"{float(number):.12g}"


def _header_html(view: dict) -> str:
    subtitle, meta = _header(view)
    badges = []
    if _mapping(view.get("baseline")).get("is_baseline"):
        badges.append(_badge("First briefing · baseline", "info"))
    if view.get("quiet_day"):
        badges.append(_badge("Quiet day", "good"))
    if view.get("status") == "partial":
        badges.append(_badge("Partial report", "warn"))
    briefing_id = view.get("briefing_id")
    if briefing_id:
        badges.append(f'<span class="badge">{_esc(briefing_id)}</span>')
    return (
        '<header class="site-header">'
        "<h1>Daily Investment Briefing</h1>"
        f"<p><strong>{_esc(subtitle)}</strong></p>"
        f"<p>{_esc(meta)}</p>"
        f'<div class="header-meta">{"".join(badges)}</div>'
        '<div class="header-actions">'
        '<button type="button" class="action-btn secondary" data-details-action="open">Expand all details</button>'
        '<button type="button" class="action-btn secondary" data-details-action="close">Collapse all details</button>'
        '<button type="button" class="action-btn" onclick="window.print()">Print / PDF</button>'
        "</div>"
        "</header>"
    )


def _overview_section(view: dict) -> str:
    assessment = _mapping(view.get("assessment"))
    risk = _mapping(view.get("risk"))
    environment = _mapping(view.get("environment"))
    portfolio = _mapping(view.get("portfolio"))
    freshness = _mapping(view.get("data_freshness"))
    snapshot = _mapping(portfolio.get("snapshot"))
    cards = [
        (
            "Portfolio risk",
            _text(assessment.get("portfolio_risk") or _mapping(risk.get("assessment")).get("level")),
            _text(_mapping(risk.get("assessment")).get("summary"), ""),
        ),
        (
            "Economic environment",
            _text(
                assessment.get("economic_environment")
                or _mapping(environment.get("summary")).get("overall_label")
                or first_present(environment, "assessment", "summary", "status")
            ),
            _text(_mapping(environment.get("summary")).get("summary") or _mapping(environment.get("summary")).get("rationale"), ""),
        ),
        (
            "Liquidity",
            _text(assessment.get("liquidity") or _mapping(environment.get("liquidity")).get("status") or first_present(environment, "liquidity")),
            "",
        ),
        (
            "Research confidence",
            _text(assessment.get("research_confidence") or first_present(view, "research_confidence") or first_present(freshness, "research_confidence")),
            "",
        ),
    ]
    age = _snapshot_age_hours(freshness) or _snapshot_age_hours(snapshot)
    cards.append(("Broker snapshot age", _hours(age), "stale" if freshness.get("broker_snapshot_stale") or snapshot.get("stale") else "current"))
    metrics = _mapping(view.get("metrics"))
    changes = metrics.get("material_changes_detected", metrics.get("material_changes"))
    cards.append(("Material changes", _text(changes, "0"), "since comparison snapshot"))
    cards.append(("Research priorities", str(len(_records(view.get("research_priorities")))), "outstanding gaps"))

    html_cards = []
    for label, value, sub in cards:
        tone = _tone(value)
        html_cards.append(
            f'<div class="card"><div class="label">{_esc(label)}</div>'
            f'<div class="value {tone}">{_esc(value)}</div>'
            + (f'<div class="sub">{_esc(sub)}</div>' if sub else "")
            + "</div>"
        )
    body = f'<div class="cards">{"".join(html_cards)}</div>'
    critical = [row for row in _material_developments(view) if row.get("priority") == "critical"]
    if critical:
        titles = "; ".join(_text(row.get("title")) for row in critical[:5])
        body += (
            '<div class="banner urgent"><h3>Urgent · critical development(s)</h3>'
            f"<p>{len(critical)} critical item(s): {_esc(titles)}</p></div>"
        )
    return body


def _material_developments(view: dict) -> list[dict]:
    return [row for row in sort_developments(_records(view.get("developments"))) if row.get("priority") in ("critical", "high", "medium")]


def _development_card(row: dict) -> str:
    priority = str(row.get("priority") or "informational").lower()
    issuer = _issuer(row, _label(row.get("category"), "Portfolio-wide"))
    title = _text(row.get("title"), "untitled development")
    happened = _text(first_present(row, "what_happened", "summary", "what_changed"), "")
    fields: list[tuple[str, str]] = []
    for label, key in _DEVELOPMENT_FIELDS:
        if key in ("what_happened", "title"):
            continue
        value = row.get(key)
        if value in (None, "", [], {}):
            continue
        if key == "source":
            source = _mapping(value)
            text = _source_text(value)
            rendered = _cell(_link(text, source.get("url") or source.get("source_url"))) if source else text
            fields.append((label, rendered))
        elif key == "portfolio_exposure":
            fields.append((label, _exposure_text(value)))
        else:
            fields.append((label, _text(value)))
    kv = "".join(f"<dt>{_esc(label)}</dt><dd>{rendered}</dd>" for label, rendered in fields)
    details = f'<details class="briefing-details"><summary>Details &amp; evidence</summary><dl class="kv">{kv}</dl></details>' if kv else ""
    search = " ".join(
        str(part)
        for part in (
            priority,
            _priority(row),
            issuer,
            title,
            happened,
            _text(row.get("thesis_implication"), ""),
            _text(row.get("financial_significance"), ""),
            _text(row.get("ticker"), ""),
        )
    )
    return (
        f'<article class="item-card priority-{_esc(priority)}" data-filterable="development" '
        f'data-priority="{_esc(priority)}" data-search="{_esc(search)}">'
        f'<div class="item-head">{_badge(_priority(row), _priority_tone(priority))}'
        f"<strong>{_esc(issuer)}</strong>"
        + (f'<span class="muted">{_esc(_label(row.get("status"), ""))}</span>' if row.get("status") else "")
        + f"</div><h3>{_esc(title)}</h3>"
        + (f"<p>{_esc(happened)}</p>" if happened else "")
        + details
        + "</article>"
    )


def _attention_section(view: dict) -> str:
    baseline = _mapping(view.get("baseline"))
    developments = sort_developments(_records(view.get("developments")))
    material = _material_developments(view)
    parts = []
    if baseline.get("is_baseline"):
        parts.append(
            '<div class="banner info"><p>First briefing: this run establishes the baseline. '
            "Existing holdings and conditions are context, not new developments.</p></div>"
        )
    if not material:
        since = f" since {baseline['comparison_cutoff']}" if baseline.get("comparison_cutoff") else ""
        parts.append(
            f'<div class="banner quiet"><h3>Quiet day</h3><p>No material developments{_esc(since)}. '
            f"{len(developments)} informational item(s) retained in the detailed view below.</p></div>"
        )
    if not developments:
        parts.append(_empty("No developments recorded for this briefing."))
        return "".join(parts)
    counts = {"all": len(developments)}
    for level in ("critical", "high", "medium", "informational"):
        counts[level] = sum(1 for row in developments if str(row.get("priority") or "informational").lower() == level)
    chips = [
        f'<button type="button" class="filter-chip active" data-priority="all" aria-pressed="true">All ({counts["all"]})</button>'
    ]
    for level in ("critical", "high", "medium", "informational"):
        if counts[level]:
            chips.append(
                f'<button type="button" class="filter-chip" data-priority="{level}" aria-pressed="false">'
                f'{level.capitalize()} ({counts[level]})</button>'
            )
    parts.append(f'<div class="filter-bar">{"".join(chips)}</div>')
    parts.extend(_development_card(row) for row in developments)
    return "".join(parts)


def _portfolio_section(view: dict, include_private: bool) -> str:
    portfolio = _mapping(view.get("portfolio"))
    if not portfolio:
        return _empty("Portfolio snapshot unavailable; no portfolio implications computed.")
    parts = []
    snapshot = _mapping(portfolio.get("snapshot"))
    meta_rows = _kv(
        [
            ("Snapshot", _text(first_present(snapshot, "snapshot_id", "id") or portfolio.get("snapshot_id"))),
            ("As of", _text(first_present(snapshot, "as_of", "captured_at"))),
            ("Age", _hours(_snapshot_age_hours(snapshot))),
            ("Reconciliation", _label(portfolio.get("reconciliation"))),
        ]
    )
    if meta_rows:
        parts.append(meta_rows)
    changes = _items(first_present(portfolio, "changes", "implications"))
    if changes:
        parts.append("<h3>Position changes</h3><ul class=\"plain\">" + "".join(f"<li>{_esc(_change_text(item))}</li>" for item in changes) + "</ul>")
    else:
        is_baseline = _mapping(view.get("baseline")).get("is_baseline")
        parts.append(_empty("Baseline snapshot recorded; no prior snapshot to compare." if is_baseline else "No change in holdings or weights versus the comparison snapshot."))
    concentration = _mapping(portfolio.get("concentration"))
    warnings = [warning for warning in _items(first_present(concentration, "warnings", "flags", "breaches"))]
    if warnings:
        parts.append("<h3>Concentration</h3>" + _chip_list([_text(row) for row in warnings]))
    if include_private:
        amounts = {**portfolio, **_mapping(portfolio.get("_private"))}
        nav = first_present(amounts, "nav_eur", "total_value_eur", "nav", "total_value")
        cash = first_present(amounts, "cash_eur", "available_cash_eur", "cash", "available_cash")
        parts.append(f'<div class="banner info"><p>Private: NAV {_esc(_money(nav))}; cash {_esc(_money(cash))}</p></div>')
    holdings = _top_holdings(portfolio)
    if holdings:
        rows = []
        for row in holdings:
            weight = row.get("weight") if row.get("weight") is not None else row.get("weight_pct")
            sort_weight = _sort_num(row.get("weight") if row.get("weight") is not None else (float(row.get("weight_pct") or 0.0) / 100.0))
            cells = [
                (_cell(_esc(_issuer(row, "?"))), None),
                (_cell(_esc(_share(row, "weight"))), sort_weight),
                (_cell(_esc(_text(row.get("sector"), "—"))), None),
                (_cell(_esc(_text(row.get("country"), "—"))), None),
                (_cell(_esc(_text(row.get("currency"), "—"))), None),
            ]
            if include_private:
                quantity = row.get("quantity")
                cells.append((_cell(_esc(_text(quantity, "—"))), _sort_num(quantity)))
                market_value = first_present(row, "market_value_eur", "market_value")
                cells.append((_cell(_esc(_text(market_value, "—"))), _sort_num(market_value)))
            rows.append(cells)
        headers = [("Company", False, "text"), ("Weight", True, "num"), ("Sector", False, "text"), ("Country", False, "text"), ("Currency", False, "text")]
        if include_private:
            headers.extend([("Quantity", True, "num"), ("Value EUR", True, "num")])
        parts.append("<h3>Top holdings</h3>" + _table_html(headers, rows, empty="Holdings unavailable.", table_id="holdings-table"))
    exposures = _mapping(portfolio.get("exposures"))
    for dimension, values in sorted(exposures.items()):
        if dimension in ("top_holdings", "holdings", "positions") or not isinstance(values, list):
            continue
        rows = []
        for item in _records(values):
            weight = item.get("weight") if item.get("weight") is not None else (float(item.get("weight_pct") or 0.0) / 100.0)
            rows.append(
                [
                    (_cell(_esc(_text(first_present(item, "key", "name", dimension)))), None),
                    (_cell(_esc(_share(item, "weight"))), _sort_num(weight)),
                ]
            )
        if rows:
            parts.append(
                f"<h3>Exposure by {_esc(_label(dimension))}</h3>"
                + _table_html([("Key", False, "text"), ("Weight", True, "num")], rows, empty="Unavailable.")
            )
    return "".join(parts)


def _opportunities_section(view: dict) -> str:
    if "opportunities" not in view:
        return _empty("Opportunity analysis unavailable.")
    rows = _records(view.get("opportunities"))
    if not rows:
        return _empty("None justified by current evidence.")
    parts = []
    for row in rows:
        gated = is_withheld_valuation(row)
        kind = _label(first_present(row, "kind", "type", "category"), "idea")
        issuer = _issuer(row, "?")
        summary = _text(first_present(row, "summary", "thesis", "title", "rationale"), "summary unavailable")
        evidence = _text(first_present(row, "evidence", "evidence_summary"), "no evidence recorded")
        uncertainty = _text(first_present(row, "key_uncertainties", "uncertainties", "uncertainty"), "not stated")
        status = _label(first_present(row, "valuation_status", "publication_status"), "")
        gap = _share(row, "valuation_gap", signed=True)
        search = " ".join((issuer, kind, summary, evidence, uncertainty, status))
        card = [
            f'<div class="item-head">{_badge(kind, "info")}<strong>{_esc(issuer)}</strong>',
            _badge("diagnostic only · not an allocation basis", "warn") if gated else "",
            "</div>",
            f"<h3>{_esc(summary)}</h3>",
            _kv(
                [
                    ("Evidence", evidence),
                    ("Key uncertainties", uncertainty),
                    ("Valuation status", status or _UNAVAILABLE),
                    ("Valuation gap", gap),
                    ("Expected return", _text(row.get("expected_return"), "—")),
                ]
            ),
        ]
        parts.append(
            f'<article class="item-card" data-filterable="search" data-search="{_esc(search)}">{"".join(card)}</article>'
        )
    return "".join(parts)


def _risks_section(view: dict) -> str:
    risk = _mapping(view.get("risk"))
    if not risk:
        return _empty("Risk assessment unavailable.")
    parts = []
    assessment = _text(first_present(risk, "assessment", "summary", "level"))
    parts.append(_kv([("Assessment", assessment)]))
    changes = _records(risk.get("changes"))
    if changes:
        rows = []
        for row in changes:
            title = _text(first_present(row, "title", "risk", "name"))
            rows.append(
                [
                    (_cell(_esc(title)), None),
                    (_cell(_esc(_label(row.get("status"), "—"))), None),
                    (_cell(_esc(_text(first_present(row, "summary", "description", "implication"), "—"))), None),
                ]
            )
        parts.append("<h3>Risk changes</h3>" + _table_html([("Risk", False, "text"), ("Status", False, "text"), ("Detail", False, "text")], rows, empty="No risk changes recorded."))
    else:
        parts.append(_empty("No material change in portfolio risk."))
    stress = _records(risk.get("stress"))
    if stress:
        rows = []
        for row in stress:
            impact = row.get("portfolio_impact")
            if impact is None:
                impact = row.get("portfolio_impact_pct")
            rows.append(
                [
                    (_cell(_esc(_text(first_present(row, "scenario", "name")))), None),
                    (_cell(_esc(_share(row, "portfolio_impact", signed=True))), _sort_num(impact)),
                    (_cell(_esc(_text(first_present(row, "basis", "evidence_basis"), "—"))), None),
                ]
            )
        parts.append("<h3>Stress scenarios</h3>" + _table_html([("Scenario", False, "text"), ("Portfolio impact", True, "num"), ("Basis", False, "text")], rows, empty="No stress results recorded."))
    unquantifiable = _records(risk.get("unquantifiable"))
    if unquantifiable:
        rows = []
        for row in unquantifiable:
            rows.append(
                [
                    (_cell(_esc(_text(first_present(row, "title", "risk")))), None),
                    (_cell(_esc(_text(first_present(row, "summary", "description"), "—"))), None),
                    (_cell(_esc(_text(row.get("materiality"), "—"))), None),
                ]
            )
        parts.append("<h3>Material but unquantifiable</h3>" + _table_html([("Risk", False, "text"), ("Description", False, "text"), ("Materiality", False, "text")], rows, empty="None recorded."))
    contributions = _records(risk.get("contributions"))
    if contributions:
        rows = []
        for row in contributions:
            contribution = row.get("contribution")
            rows.append(
                [
                    (_cell(_esc(_issuer(row, "?"))), None),
                    (_cell(_esc(_share(row, "contribution"))), _sort_num(contribution)),
                ]
            )
        parts.append("<h3>Risk contributions</h3>" + _table_html([("Company", False, "text"), ("Contribution", True, "num")], rows, empty="Risk contributions unavailable."))
    return "".join(parts)


def _upcoming_rows(upcoming: dict, keys: tuple[str, ...]) -> list[dict]:
    buckets = _mapping(upcoming.get("buckets"))
    for key in keys:
        rows = _records(upcoming.get(key)) or _records(buckets.get(key))
        if rows:
            return rows
    return []


def _upcoming_section(view: dict) -> str:
    upcoming = _mapping(view.get("upcoming_events"))
    if not upcoming:
        return _empty("Upcoming-event calendar unavailable.")
    parts = []
    found = False
    for keys, label in (
        (("next_24h", "next_24_hours"), "Next 24 hours"),
        (("next_7d", "next_7_days"), "Next 7 days"),
        (("next_30d", "next_30_days"), "Next 30 days"),
    ):
        rows = _upcoming_rows(upcoming, keys)
        if not rows:
            continue
        found = True
        table_rows = []
        for row in rows:
            table_rows.append(
                [
                    (_cell(_esc(_text(first_present(row, "date", "scheduled_at", "event_date"), "—"))), None),
                    (_cell(_esc(_issuer(row, "—"))), None),
                    (_cell(_esc(_text(first_present(row, "title", "event"), "—"))), None),
                    (_cell(_esc(_text(first_present(row, "why", "reason", "category"), "—"))), None),
                ]
            )
        parts.append(f"<h3>{_esc(label)}</h3>" + _table_html([("Date", False, "text"), ("Company", False, "text"), ("Event", False, "text"), ("Why it matters", False, "text")], table_rows, empty="None scheduled."))
    return "".join(parts) if found else _empty("No scheduled events in the next 7 days.")


def _research_section(view: dict) -> str:
    if "research_priorities" not in view:
        return _empty("Research priorities unavailable.")
    rows = _records(view.get("research_priorities"))
    if not rows:
        return _empty("No outstanding research priorities.")
    table_rows = []
    for index, row in enumerate(rows, start=1):
        rank = first_present(row, "rank", "priority") or index
        issuer = _issuer(row)
        question = _text(first_present(row, "question", "investigation", "title"))
        reason = _text(first_present(row, "reason_full", "reason", "why_full", "why"), "—")
        bound = _text(first_present(row, "bound", "scope", "bounded_investigation_plan", "constraints"), "—")
        table_rows.append(
            [
                (_cell(_esc(rank)), _sort_num(rank) or str(index)),
                (_cell(_esc(issuer)), None),
                (_cell(_esc(question)), None),
                (_cell(_esc(reason)), None),
                (_cell(_esc(bound)), None),
            ]
        )
    return _table_html(
        [("Rank", True, "num"), ("Company", False, "text"), ("Question", False, "text"), ("Reason", False, "text"), ("Bound / scope", False, "text")],
        table_rows,
        empty="No outstanding research priorities.",
        table_id="research-table",
    )


def _unique_decision_items(decisions: dict) -> dict[str, list[Any]]:
    groups = _decision_groups(decisions)
    result: dict[str, list[Any]] = {name: [] for name in groups}
    seen: set[tuple[str, str, str]] = set()
    for name, items in groups.items():
        for item in items:
            row = _mapping(item)
            key = (
                str(first_present(row, "issuer_id", "ticker") or ""),
                str(first_present(row, "state", "decision", "action") or ""),
                str(first_present(row, "rationale", "reason", "condition", "summary") or _text(item)),
            )
            if key in seen:
                continue
            seen.add(key)
            result[name].append(item)
    return result


def _decision_card(item: Any, group: str) -> str:
    row = _mapping(item)
    if not row:
        issuer = "Portfolio-wide"
        state = "—"
        rationale = _text(item)
        action = ""
        extra: list[tuple[str, Any]] = []
    else:
        issuer = _issuer(row, "Portfolio-wide")
        state = _label(first_present(row, "state", "decision", "action"), "—")
        rationale = _text(first_present(row, "rationale", "condition", "reason", "summary"), "")
        action = _label(first_present(row, "action", "decision"), "")
        extra = [
            ("Condition", _text(row.get("condition"), "")),
            ("Constraints", _text(row.get("constraints"), "")),
            ("Prerequisites", _text(row.get("prerequisites"), "")),
            ("Evidence", _text(row.get("evidence"), "")),
        ]
    group_tone = {"actionable": "warn", "conditional": "info", "withheld": ""}.get(group, "")
    search = " ".join((issuer, state, rationale, action, group))
    body = f'<div class="item-head">{_badge(group, group_tone)}<strong>{_esc(issuer)}</strong>'
    if state != "—":
        body += f'<span class="muted">{_esc(state)}</span>'
    if action and action != state:
        body += f'<span class="muted">action: {_esc(action)}</span>'
    body += "</div>"
    if rationale:
        body += f"<p>{_esc(rationale)}</p>"
    extra_rows = [(label, value) for label, value in extra if value]
    if extra_rows:
        body += _kv(extra_rows)
    return (
        f'<article class="item-card" data-filterable="decision" data-group="{_esc(group)}" data-search="{_esc(search)}">'
        f"{body}</article>"
    )


def _decisions_section(view: dict) -> str:
    decisions = _mapping(view.get("decisions"))
    if not decisions:
        return _empty("Decision support unavailable; no action is implied.")
    groups = _unique_decision_items(decisions)
    state = _label(first_present(decisions, "state", "overall_state"))
    summary = _text(first_present(decisions, "summary", "rationale"), "")
    parts = [
        '<div class="banner info">'
        f"<h3>Overall: {_esc(state)}</h3>"
        + (f"<p>{_esc(summary)}</p>" if summary else "")
        + "</div>"
    ]
    total = sum(len(items) for items in groups.values())
    tabs = [f'<button type="button" class="tab-btn active" data-decision-group="all" aria-pressed="true">All ({total})</button>']
    for name in ("actionable", "conditional", "withheld"):
        tabs.append(
            f'<button type="button" class="tab-btn" data-decision-group="{name}" aria-pressed="false">'
            f"{name.capitalize()} ({len(groups.get(name) or [])})</button>"
        )
    parts.append(f'<div class="tabs">{"".join(tabs)}</div>')
    if not total:
        parts.append(_empty("No decision items recorded."))
    for name in ("actionable", "conditional", "withheld"):
        for item in groups.get(name) or []:
            parts.append(_decision_card(item, name))
    if decisions.get("distinction_note"):
        parts.append(f'<p class="muted">{_esc(_text(decisions.get("distinction_note")))}</p>')
    alternatives = _records(decisions.get("alternatives"))
    if alternatives:
        rows = []
        for row in alternatives:
            rows.append(
                [
                    (_cell(_esc(_text(first_present(row, "alternative", "name", "title"), "—"))), None),
                    (_cell(_esc(_label(first_present(row, "state", "decision"), "—"))), None),
                    (_cell(_esc(_text(row.get("rationale"), "—"))), None),
                    (_cell(_esc(_text(first_present(row, "conditions", "condition"), "—"))), None),
                ]
            )
        parts.append("<h3>Alternatives</h3>" + _table_html([("Alternative", False, "text"), ("State", False, "text"), ("Rationale", False, "text"), ("Conditions", False, "text")], rows, empty="No alternatives recorded."))
    parts.append("<p class=\"muted\">No trades are generated; every decision requires investor review.</p>")
    return "".join(parts)


def _macro_section(environment: dict) -> str:
    if not environment:
        return _empty("Economic environment unavailable.")
    parts = []
    summary = _text(first_present(environment, "assessment", "summary", "regime"), "")
    if summary:
        parts.append(f"<p>{_esc(summary)}</p>")
    regions = _region_rows(environment)
    if not regions:
        parts.append(_empty("Regional indicators unavailable."))
    for region in regions:
        name = _text(first_present(region, "region", "name"), "Region")
        block = [f'<details class="briefing-details"><summary>{_esc(name)}</summary><div class="details-body">']
        if region.get("assessment") or region.get("summary"):
            block.append(f"<p>{_esc(_text(first_present(region, 'assessment', 'summary')))}</p>")
        indicators = _records(region.get("indicators"))
        if indicators:
            rows = []
            for row in indicators:
                rows.append(
                    [
                        (_cell(_esc(_text(first_present(row, "name", "indicator", "series_id"), "—"))), None),
                        (_cell(_esc(_text(first_present(row, "current", "value"), "—"))), _sort_num(first_present(row, "current", "value"))),
                        (_cell(_esc(_text(first_present(row, "previous", "prior"), "—"))), _sort_num(first_present(row, "previous", "prior"))),
                        (_cell(_esc(_text(first_present(row, "date", "as_of", "observed_at"), "—"))), None),
                        (_cell(_esc(_text(first_present(row, "freshness", "status"), "—"))), None),
                        (_cell(_esc(_text(row.get("implication"), "—"))), None),
                    ]
                )
            block.append(_table_html([("Indicator", False, "text"), ("Current", True, "num"), ("Previous", True, "num"), ("Date", False, "text"), ("Freshness", False, "text"), ("Implication", False, "text")], rows, empty="No indicators recorded."))
        else:
            block.append(_empty("No indicators recorded."))
        contradictions = _items(region.get("contradictions"))
        if contradictions:
            block.append("<h4>Contradictions</h4><ul class=\"plain\">" + "".join(f"<li>{_esc(_text(item))}</li>" for item in contradictions) + "</ul>")
        missing = _items(region.get("missing"))
        if missing:
            block.append("<h4>Missing</h4><ul class=\"plain\">" + "".join(f"<li>{_esc(_text(item))}</li>" for item in missing) + "</ul>")
        block.append("</div></details>")
        parts.append("".join(block))
    return "".join(parts)


def _sectors_section(environment: dict) -> str:
    rows = []
    for row in _records(environment.get("sectors")):
        rows.append(
            [
                (_cell(_esc(_text(first_present(row, "sector", "name"), "—"))), None),
                (_cell(_esc(_text(row.get("fundamentals"), "—"))), None),
                (_cell(_esc(_text(first_present(row, "market_price", "market"), "—"))), None),
                (_cell(_esc(_text(first_present(row, "assessment", "summary"), "—"))), None),
                (_cell(_esc(_text(row.get("freshness"), "—"))), None),
            ]
        )
    return _table_html([("Sector", False, "text"), ("Fundamentals", False, "text"), ("Market price", False, "text"), ("Assessment", False, "text"), ("Freshness", False, "text")], rows, empty="Sector conditions unavailable.")


def _events_section(environment: dict) -> str:
    rows = []
    for row in _records(environment.get("events")):
        rows.append(
            [
                (_cell(_esc(_text(first_present(row, "title", "event", "event_id"), "—"))), None),
                (_cell(_esc(_label(first_present(row, "lifecycle", "lifecycle_state", "status"), "—"))), None),
                (_cell(_esc(_label(first_present(row, "verification", "verification_status"), "—"))), None),
                (_cell(_esc(_text(row.get("transmission"), "—"))), None),
                (_cell(_esc(_text(first_present(row, "affected_issuers", "affected"), "—"))), None),
            ]
        )
    return _table_html([("Event", False, "text"), ("Lifecycle", False, "text"), ("Verification", False, "text"), ("Transmission", False, "text"), ("Affected", False, "text")], rows, empty="No verified events recorded.")


def _theses_section(view: dict) -> str:
    rows = []
    for row in _records(view.get("theses")):
        rows.append(
            [
                (_cell(_esc(_issuer(row))), None),
                (_cell(_esc(_label(first_present(row, "previous_state", "previous"), "—"))), None),
                (_cell(_esc(_label(first_present(row, "state", "current_state"), "—"))), None),
                (_cell(_esc(_text(first_present(row, "reason", "what_changed", "driver"), "—"))), None),
                (_cell(_esc(_text(row.get("confidence"), "—"))), None),
            ]
        )
    return _table_html([("Company", False, "text"), ("Previous", False, "text"), ("Current", False, "text"), ("Change driver", False, "text"), ("Confidence", False, "text")], rows, empty="Thesis monitoring unavailable.")


def _valuation_section(view: dict) -> str:
    records = _records(view.get("valuation_attribution"))
    rows = []
    for row in records:
        withheld = is_withheld_valuation(row, status_keys=("status", "valuation_status", "publication_status")) or bool(row.get("withheld_reasons"))
        status = _label(first_present(row, "status", "valuation_status", "publication_status"))
        gap = row.get("valuation_gap")
        rows.append(
            [
                (_cell(_esc(_issuer(row))), None),
                (_cell(_esc(status)), None),
                (_cell(_esc(_attribution_value(first_present(row, "price_change", "price_change_pct"), row))), _sort_num(first_present(row, "price_change", "price_change_pct"))),
                (_cell(_esc(_attribution_value(first_present(row, "value_change", "value_change_pct"), row))), _sort_num(first_present(row, "value_change", "value_change_pct"))),
                (_cell(_esc(_components_text(row.get("components"), row))), None),
                (_cell(_esc(_components_text(row.get("interactions"), row) if row.get("interactions") else "n/a")), None),
                (_cell(_esc(_attribution_value(row.get("residual"), row))), _sort_num(row.get("residual"))),
                (_cell(_esc(_attribution_value(row.get("total"), row))), _sort_num(row.get("total"))),
                (_cell(_esc(_share(row, "valuation_gap", signed=True))), _sort_num(gap)),
            ]
        )
    parts = [
        _table_html(
            [
                ("Company", False, "text"),
                ("Status", False, "text"),
                ("Price Δ", True, "num"),
                ("Value Δ", True, "num"),
                ("Components", False, "text"),
                ("Interactions", False, "text"),
                ("Residual", True, "num"),
                ("Total", True, "num"),
                ("Gap", True, "num"),
            ],
            rows,
            empty="Valuation attribution unavailable.",
            table_id="valuation-table",
        )
    ]
    notes = []
    for row in records:
        withheld = is_withheld_valuation(row, status_keys=("status", "valuation_status", "publication_status")) or bool(row.get("withheld_reasons"))
        incompatible = _items(row.get("incompatibilities"))
        detail = incompatible + _items(first_present(row, "withheld_reasons", "diagnostics"))
        if withheld:
            notes.append(f"{_issuer(row)}: diagnostic only, not an allocation basis — {_text(detail, 'no reason recorded')}")
        elif incompatible:
            notes.append(f"{_issuer(row)}: numerical comparison unavailable — {_text(incompatible, 'incompatible methodology')}")
    if notes:
        parts.append("<h3>Valuation notes</h3><ul class=\"plain\">" + "".join(f"<li>{_esc(note)}</li>" for note in notes) + "</ul>")
    return "".join(parts)


def _sources_section(view: dict) -> str:
    seen: dict[str, list[Any]] = {}
    for row in _records(view.get("developments")):
        source = _mapping(row.get("source"))
        if source:
            key = _text(source.get("url") or source.get("source_url") or source.get("title") or _source_text(source))
            seen.setdefault(key, [_source_text(source), first_present(source, "available_at", "published_at") or row.get("available_at"), row.get("development_id") or "development", source.get("url") or source.get("source_url")])
    for source in _records(_mapping(view.get("environment")).get("sources")):
        key = _text(source.get("url") or source.get("source_url") or source.get("title") or _source_text(source))
        seen.setdefault(key, [_source_text(source), first_present(source, "available_at", "published_at"), "environment", source.get("url") or source.get("source_url")])
    rows = []
    for source_text, available_at, used_by, url in seen.values():
        rows.append(
            [
                (_cell(_link(_text(source_text), url) if url else _esc(_text(source_text))), None),
                (_cell(_esc(_text(available_at, "—"))), None),
                (_cell(_esc(_text(used_by, "—"))), None),
            ]
        )
    return _table_html([("Source", False, "text"), ("Available at", False, "text"), ("Used by", False, "text")], rows, empty="No sources recorded.")


def _freshness_section(view: dict) -> str:
    freshness = _mapping(view.get("data_freshness"))
    snapshot = _mapping(_mapping(view.get("portfolio")).get("snapshot"))
    age = _snapshot_age_hours(freshness) or _snapshot_age_hours(snapshot)
    stale_flag = " (stale)" if freshness.get("broker_snapshot_stale") or snapshot.get("stale") else ""
    prices = _mapping(freshness.get("prices"))
    parts = [
        _kv(
            [
                ("Broker snapshot age", f"{_hours(age)}{stale_flag}"),
                ("Prices", _price_line(prices).removeprefix("- ") if prices else "freshness unavailable; treat as not live"),
            ]
        )
    ]
    items = []
    for row in _records(freshness.get("items")):
        items.append(
            [
                (_cell(_esc(_text(first_present(row, "component", "name", "source"), "—"))), None),
                (_cell(_esc(_label(row.get("status")))), None),
                (_cell(_esc(_text(row.get("as_of"), "—"))), None),
                (_cell(_esc(_hours(row.get("age_hours")))), _sort_num(row.get("age_hours"))),
                (_cell(_esc(_text(row.get("note"), "—"))), None),
            ]
        )
    if items:
        parts.append("<h3>Input freshness</h3>" + _table_html([("Input", False, "text"), ("Status", False, "text"), ("As of", False, "text"), ("Age", True, "num"), ("Note", False, "text")], items, empty="Freshness detail unavailable."))
    stale, unavailable = [], []
    for row in _records(freshness.get("items")):
        status = str(row.get("status") or "").lower()
        name = _label(first_present(row, "component", "name", "source"))
        if status == "unavailable":
            unavailable.append(name)
        elif status in {"stale", "closing", "close", "previous_close", "end_of_day", "delayed", "expired", "outdated"}:
            stale.append(name)
    stale.extend(_text(item) for item in _items(freshness.get("stale")))
    unavailable.extend(_text(item) for item in _items(freshness.get("unavailable")))
    if stale:
        parts.append(f'<p><strong>Stale:</strong> {_esc(", ".join(dict.fromkeys(stale)))}</p>')
    if unavailable:
        parts.append(f'<p><strong>Unavailable:</strong> {_esc(", ".join(dict.fromkeys(unavailable)))}</p>')
    missing = _items(view.get("missing_information"))
    if missing:
        parts.append("<h3>Missing information</h3><ul class=\"plain\">" + "".join(f"<li>{_esc(_text(item))}</li>" for item in missing) + "</ul>")
    limitations = _items(view.get("limitations"))
    if limitations:
        parts.append("<h3>Limitations</h3><ul class=\"plain\">" + "".join(f"<li>{_esc(_text(item))}</li>" for item in limitations) + "</ul>")
    return "".join(parts)


def _metrics_section(view: dict) -> str:
    metrics = _mapping(view.get("metrics"))
    if not metrics:
        return _empty("Execution metrics unavailable.")
    cards = [
        ("Elapsed", f"{_text(first_present(metrics, 'elapsed_seconds', 'elapsed_s'), '—')} s"),
        ("Broker snapshot age", _hours(_snapshot_age_hours(metrics))),
        ("Provider requests", _text(metrics.get("provider_requests"), "0")),
        ("AI calls", _text(metrics.get("ai_calls"), "0")),
        ("Estimated cost", f"{_text(first_present(metrics, 'estimated_cost_eur', 'cost_eur'), '0')} EUR"),
        ("Companies refreshed / reused", f"{_text(metrics.get('companies_refreshed'), '0')} / {_text(metrics.get('companies_reused'), '0')}"),
        ("Material changes", _text(first_present(metrics, "material_changes_detected", "material_changes"), "0")),
        ("Research gaps", _text(metrics.get("outstanding_research_gaps"), "0")),
    ]
    cards_html = "".join(
        f'<div class="card"><div class="label">{_esc(label)}</div><div class="value">{_esc(value)}</div></div>'
        for label, value in cards
    )
    rows = []
    for key, value in sorted(metrics.items()):
        if isinstance(value, (dict, list)):
            value = _text(value)
        rows.append([(_cell(_esc(key.replace("_", " "))), None), (_cell(_esc(_text(value, "—"))), None)])
    return (
        f'<div class="cards">{cards_html}</div>'
        + '<details class="briefing-details"><summary>All execution metrics</summary><div class="details-body">'
        + _table_html([("Metric", False, "text"), ("Value", False, "text")], rows, empty="Execution metrics unavailable.")
        + "</div></details>"
    )


def _money(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return _UNAVAILABLE
    return f"{number:,.2f} EUR"


def _nav_html(view: dict) -> str:
    developments = _records(view.get("developments"))
    material = _material_developments(view)
    priorities = _records(view.get("research_priorities"))
    decisions = _unique_decision_items(_mapping(view.get("decisions"))) if _mapping(view.get("decisions")) else {}
    decision_count = sum(len(items) for items in decisions.values())
    upcoming = _mapping(view.get("upcoming_events"))
    event_count = sum(
        len(_upcoming_rows(upcoming, keys))
        for keys in (("next_24h", "next_24_hours"), ("next_7d", "next_7_days"), ("next_30d", "next_30_days"))
    )
    overview_count = len(priorities) if priorities else None
    links = [
        ("overview", "Overview", None),
        ("attention", "What deserves attention", len(material) if material else len(developments)),
        ("portfolio", "Portfolio", None),
        ("opportunities", "Opportunities", len(_records(view.get("opportunities")))),
        ("risks", "Risks", None),
        ("upcoming", "Upcoming events", event_count),
        ("research", "Research priorities", len(priorities)),
        ("decisions", "Decisions", decision_count),
        ("macro", "Macro & indicators", None),
        ("sectors", "Sector conditions", None),
        ("events", "Verified events", None),
        ("theses", "Thesis evolution", None),
        ("valuation", "Valuation attribution", None),
        ("sources", "Evidence sources", None),
        ("freshness", "Freshness & limitations", None),
        ("metrics", "Execution metrics", None),
    ]
    items = []
    for section_id, label, count in links:
        badge = f'<span class="nav-count">{count}</span>' if count is not None else ""
        items.append(f'<li><a href="#{section_id}"><span>{_esc(label)}</span>{badge}</a></li>')
        if section_id in ("overview", "decisions"):
            items.append('<li class="nav-sep"></li>')
    return (
        '<nav class="sidebar" aria-label="Briefing sections">'
        '<h2>Briefing</h2>'
        '<div class="search-box">'
        '<input id="briefing-search" type="search" placeholder="Search briefing…" aria-label="Search briefing">'
        '<div class="search-count" id="search-count" aria-live="polite"></div>'
        "</div>"
        f'<ul>{"".join(items)}</ul>'
        "</nav>"
    )


def render_briefing_html(report: dict, *, include_private: bool = False) -> str:
    """Render the daily briefing as a standalone interactive HTML document.

    The default view is public-sanitized (absolute amounts, quantities and account
    identifiers omitted).  Pass ``include_private=True`` only for local private
    artifacts.
    """
    report = report if isinstance(report, dict) else {}
    view = report if include_private else public_report(report)
    environment = _mapping(view.get("environment"))
    title = "Daily Investment Briefing"
    subtitle, _meta = _header(view)
    document_title = f"{title} — {subtitle}"
    privacy_note = (
        "Private local report: includes absolute amounts and quantities. Do not share."
        if include_private
        else "Public-sanitized rendering: weights, evidence and conclusions only; absolute amounts, quantities and account identifiers are omitted."
    )
    panels = [
        _panel("overview", "Executive assessment", _overview_section(view)),
        _panel("attention", "What deserves attention", _attention_section(view), count=len(_material_developments(view))),
        _panel("portfolio", "Portfolio implications", _portfolio_section(view, include_private)),
        _panel("opportunities", "Opportunities", _opportunities_section(view), count=len(_records(view.get("opportunities")))),
        _panel("risks", "Risks", _risks_section(view)),
        _panel("upcoming", "Upcoming events", _upcoming_section(view)),
        _panel("research", "Research priorities", _research_section(view), count=len(_records(view.get("research_priorities")))),
        _panel("decisions", "Decision assessment", _decisions_section(view)),
        _panel("macro", "Macro & economic indicators", _macro_section(environment)),
        _panel("sectors", "Sector conditions", _sectors_section(environment)),
        _panel("events", "Verified news & events", _events_section(environment)),
        _panel("theses", "Thesis evolution", _theses_section(view), count=len(_records(view.get("theses")))),
        _panel("valuation", "Valuation attribution", _valuation_section(view), count=len(_records(view.get("valuation_attribution")))),
        _panel("sources", "Evidence sources", _sources_section(view)),
        _panel("freshness", "Data freshness & limitations", _freshness_section(view)),
        _panel("metrics", "Execution metrics", _metrics_section(view)),
    ]
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_esc(document_title)}</title>\n"
        f"<style>\n{_CSS}\n</style>\n</head>\n<body>\n"
        '<div class="layout">\n'
        + _header_html(view)
        + "\n"
        + _nav_html(view)
        + f'\n<main>\n{"".join(panels)}\n'
        + f'<p class="footer-note">{_esc(privacy_note)}</p>\n'
        + "</main>\n</div>\n"
        + f"<script>\n{_JS}\n</script>\n</body>\n</html>\n"
    )

