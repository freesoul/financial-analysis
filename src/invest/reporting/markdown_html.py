"""Standalone HTML rendering for Markdown research reports.

The repository is offline-first and has no runtime Markdown dependency, so this module
implements the small, well-defined Markdown subset emitted by the report renderers
(headings, paragraphs, lists, tables, blockquotes, fenced code blocks, rules and basic
inline emphasis/code/links). All report text is escaped before markup is emitted.
"""

# ruff: noqa: E501
from __future__ import annotations

import html
import re
from collections.abc import Mapping

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
_FENCE_RE = re.compile(r"^\s*```(\S*)\s*$")
_FENCE_END_RE = re.compile(r"^\s*```\s*$")
_HR_RE = re.compile(r"^\s*(?:(?:-\s*){3,}|(?:\*\s*){3,}|(?:_\s*){3,})$")
_LIST_RE = re.compile(r"^(\s*)([-*+]|\d+\.)\s+(.*)$")
_TABLE_ALIGN_RE = re.compile(r"^:?-{3,}:?$")
_CODE_SPAN_RE = re.compile(r"(`+)(.+?)\1")
_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_BOLD_STAR_RE = re.compile(r"\*\*(.+?)\*\*")
_BOLD_UNDER_RE = re.compile(r"__(.+?)__")
_ITALIC_STAR_RE = re.compile(r"(?<!\*)\*(?!\*)([^*\n]+)\*(?!\*)")
_ITALIC_UNDER_RE = re.compile(r"(?<!\w)_([^_\n]+)_(?!\w)")
_STRIKE_RE = re.compile(r"~~(.+?)~~")
_SAFE_URL_RE = re.compile(r"^(?:https?://|mailto:|file://|#|/|\.{1,2}/)")
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_SLUG_RE = re.compile(r"[^a-z0-9]+")

_STYLE = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body {
  margin: 0;
  padding: 24px;
  background: #ffffff;
  color: #1f2328;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  font-size: 15px;
  line-height: 1.55;
}
main { max-width: 1280px; margin: 0 auto; }
h1, h2, h3, h4, h5, h6 { line-height: 1.25; margin: 1.6em 0 0.55em; }
h1 { font-size: 1.85rem; border-bottom: 1px solid #d0d7de; padding-bottom: 0.3em; margin-top: 0.2em; }
h2 { font-size: 1.35rem; border-bottom: 1px solid #d8dee4; padding-bottom: 0.2em; }
h3 { font-size: 1.12rem; }
p { margin: 0.75em 0; }
a { color: #0969da; text-decoration: none; }
a:hover { text-decoration: underline; }
code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace;
  font-size: 0.9em;
  background: #f6f8fa;
  padding: 0.12em 0.35em;
  border-radius: 4px;
}
pre { background: #f6f8fa; padding: 12px; border-radius: 6px; overflow-x: auto; }
pre code { padding: 0; background: transparent; }
blockquote {
  margin: 1em 0;
  padding: 0.35em 1em;
  border-left: 4px solid #d0d7de;
  color: #57606a;
  background: #f6f8fa;
}
hr { border: 0; border-top: 1px solid #d0d7de; margin: 2em 0; }
ul, ol { padding-left: 1.6em; margin: 0.75em 0; }
li { margin: 0.22em 0; }
.table-wrap { overflow-x: auto; margin: 1em 0; }
table { border-collapse: collapse; width: max-content; min-width: 100%; font-size: 0.9rem; }
th, td { border: 1px solid #d0d7de; padding: 6px 9px; vertical-align: top; }
th { background: #f6f8fa; text-align: left; }
tbody tr:nth-child(even) td { background: #f6f8fa; }
""".strip()


def _escape(text: str) -> str:
    return html.escape(text, quote=False)


def _safe_href(url: str) -> bool:
    stripped = url.strip()
    if not stripped or any(char.isspace() or ord(char) < 32 for char in stripped):
        return False
    if _SAFE_URL_RE.match(stripped):
        return True
    if _SCHEME_RE.match(stripped):
        # javascript:, data:, vbscript:, ... and any other scheme are unsafe.
        return False
    # Bare relative path (``dir/file.html``, ``file.html``), possibly
    # URL-encoded (``a%20b%23c.html``): the first segment must be colon-free
    # so a scheme-like prefix cannot smuggle a handler through.
    first_segment = stripped.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    if ":" in first_segment:
        return False
    return bool(re.match(r"^[A-Za-z0-9._~%/-]+(?:[?#][^\s]*)?$", stripped))


def _apply_emphasis(text: str) -> str:
    text = _BOLD_STAR_RE.sub(r"<strong>\1</strong>", text)
    text = _BOLD_UNDER_RE.sub(r"<strong>\1</strong>", text)
    text = _ITALIC_STAR_RE.sub(r"<em>\1</em>", text)
    text = _ITALIC_UNDER_RE.sub(r"<em>\1</em>", text)
    return _STRIKE_RE.sub(r"<del>\1</del>", text)


def _render_inline_plain(text: str) -> str:
    escaped = _escape(text)
    links: list[str] = []

    def _link(match: re.Match[str]) -> str:
        label, url = match.group(1), match.group(2).strip()
        rendered_label = _apply_emphasis(label)
        if not _safe_href(url):
            return rendered_label
        href = html.escape(html.unescape(url), quote=True)
        links.append(f'<a href="{href}">{rendered_label}</a>')
        return f"\x00LINK{len(links) - 1}\x00"

    escaped = _LINK_RE.sub(_link, escaped)
    escaped = _apply_emphasis(escaped)
    for index, link in enumerate(links):
        escaped = escaped.replace(f"\x00LINK{index}\x00", link)
    return escaped


def _render_inline(text: str) -> str:
    parts: list[str] = []
    position = 0
    for match in _CODE_SPAN_RE.finditer(text):
        parts.append(_render_inline_plain(text[position : match.start()]))
        parts.append(f"<code>{_escape(match.group(2))}</code>")
        position = match.end()
    parts.append(_render_inline_plain(text[position:]))
    return "".join(parts)


def _split_table_row(line: str) -> list[str]:
    row = line.strip().removeprefix("|")
    if row.endswith("|") and not row.endswith("\\|"):
        row = row[:-1]
    cells: list[str] = []
    buffer: list[str] = []
    index = 0
    while index < len(row):
        char = row[index]
        if char == "\\" and index + 1 < len(row) and row[index + 1] == "|":
            buffer.append("|")
            index += 2
            continue
        if char == "|":
            cells.append("".join(buffer).strip())
            buffer = []
            index += 1
            continue
        buffer.append(char)
        index += 1
    cells.append("".join(buffer).strip())
    return cells


def _is_table_separator(line: str) -> bool:
    if "|" not in line and not line.strip().startswith(":"):
        return False
    cells = _split_table_row(line)
    return bool(cells) and all(_TABLE_ALIGN_RE.match(cell.replace(" ", "")) for cell in cells)


def _table_alignment(cell: str) -> str:
    value = cell.replace(" ", "")
    left = value.startswith(":")
    right = value.endswith(":")
    if left and right:
        return "center"
    if right:
        return "right"
    if left:
        return "left"
    return ""


def _render_table(header: list[str], aligns: list[str], rows: list[list[str]], *, sortable: bool = False) -> str:
    def _cell(tag: str, value: str, index: int) -> str:
        align = aligns[index] if index < len(aligns) else ""
        style = f' style="text-align: {align}"' if align else ""
        if sortable and tag == "th":
            return (
                f'<th scope="col"{style} class="sortable">'
                f'<button type="button" class="sort-btn">{_render_inline(value)}</button></th>'
            )
        return f"<{tag}{style}>{_render_inline(value)}</{tag}>"

    width = len(header)
    parts = ["<div class=\"table-wrap\">", "<table>", "<thead><tr>"]
    parts.extend(_cell("th", value, index) for index, value in enumerate(header))
    parts.extend(["</tr></thead>", "<tbody>"])
    for row in rows:
        cells = (row + [""] * width)[:width]
        parts.append("<tr>")
        parts.extend(_cell("td", value, index) for index, value in enumerate(cells))
        parts.append("</tr>")
    parts.extend(["</tbody>", "</table>", "</div>"])
    return "".join(parts)


def _parse_list_nodes(lines: list[str], start: int) -> tuple[dict, int]:
    root: dict = {"indent": -1, "children": []}
    stack = [root]
    index = start
    while index < len(lines):
        line = lines[index]
        match = _LIST_RE.match(line)
        if match:
            indent = len(match.group(1).expandtabs(4))
            ordered = match.group(2)[0].isdigit()
            node = {"indent": indent, "ordered": ordered, "text": [match.group(3).strip()], "children": []}
            while len(stack) > 1 and indent <= stack[-1]["indent"]:
                stack.pop()
            stack[-1]["children"].append(node)
            stack.append(node)
            index += 1
            continue
        if line.strip() and (line.startswith("  ") or line.startswith("\t")) and stack[-1] is not root:
            stack[-1]["text"].append(line.strip())
            index += 1
            continue
        break
    return root, index


def _render_list_children(children: list[dict]) -> str:
    parts: list[str] = []
    index = 0
    while index < len(children):
        ordered = bool(children[index]["ordered"])
        group: list[dict] = []
        while index < len(children) and bool(children[index]["ordered"]) == ordered:
            group.append(children[index])
            index += 1
        tag = "ol" if ordered else "ul"
        items: list[str] = []
        for node in group:
            content = "<br>".join(_render_inline(part) for part in node["text"])
            if node["children"]:
                content += _render_list_children(node["children"])
            items.append(f"<li>{content}</li>")
        parts.append(f"<{tag}>{''.join(items)}</{tag}>")
    return "".join(parts)


def _is_block_start(lines: list[str], index: int) -> bool:
    line = lines[index]
    stripped = line.strip()
    if not stripped:
        return True
    if _FENCE_RE.match(line) or _HEADING_RE.match(stripped) or _HR_RE.match(stripped):
        return True
    if stripped.startswith(">"):
        return True
    if _LIST_RE.match(line):
        return True
    return bool("|" in stripped and index + 1 < len(lines) and _is_table_separator(lines[index + 1]))


def _render_blocks(text: str, *, sortable_tables: bool = False) -> str:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if not stripped:
            index += 1
            continue

        fence = _FENCE_RE.match(line)
        if fence:
            language = fence.group(1)
            code_lines: list[str] = []
            index += 1
            while index < len(lines) and not _FENCE_END_RE.match(lines[index]):
                code_lines.append(lines[index])
                index += 1
            if index < len(lines):
                index += 1
            class_attr = f' class="language-{html.escape(language, quote=True)}"' if language else ""
            blocks.append(f"<pre><code{class_attr}>{_escape(chr(10).join(code_lines))}</code></pre>")
            continue

        heading = _HEADING_RE.match(stripped)
        if heading:
            level = len(heading.group(1))
            blocks.append(f"<h{level}>{_render_inline(heading.group(2))}</h{level}>")
            index += 1
            continue

        if _HR_RE.match(stripped) and not _LIST_RE.match(line):
            blocks.append("<hr>")
            index += 1
            continue

        if "|" in stripped and index + 1 < len(lines) and _is_table_separator(lines[index + 1]):
            header = _split_table_row(line)
            aligns = [_table_alignment(cell) for cell in _split_table_row(lines[index + 1])]
            index += 2
            rows: list[list[str]] = []
            while index < len(lines) and lines[index].strip() and "|" in lines[index]:
                rows.append(_split_table_row(lines[index]))
                index += 1
            blocks.append(_render_table(header, aligns, rows, sortable=sortable_tables))
            continue

        if stripped.startswith(">"):
            quote_lines: list[str] = []
            while index < len(lines) and lines[index].strip().startswith(">"):
                quoted = lines[index].strip()[1:].removeprefix(" ")
                quote_lines.append(quoted)
                index += 1
            blocks.append(f"<blockquote>{_render_blocks(chr(10).join(quote_lines))}</blockquote>")
            continue

        if _LIST_RE.match(line):
            root, index = _parse_list_nodes(lines, index)
            blocks.append(_render_list_children(root["children"]))
            continue

        paragraph_lines: list[str] = []
        while index < len(lines) and not _is_block_start(lines, index):
            paragraph_lines.append(lines[index].strip())
            index += 1
        if not paragraph_lines:
            paragraph_lines.append(stripped)
            index += 1
        blocks.append("<p>" + "<br>\n".join(_render_inline(part) for part in paragraph_lines) + "</p>")
    return "\n".join(blocks)


def _title_from_markdown(markdown_text: str, fallback: str) -> str:
    for line in markdown_text.splitlines():
        match = _HEADING_RE.match(line.strip())
        if match:
            return re.sub(r"[*_`]", "", match.group(2)).strip() or fallback
    return fallback


def render_markdown_html(markdown_text: str, *, title: str | None = None) -> str:
    """Render a standalone, browser-openable HTML document from report Markdown."""
    document_title = title or _title_from_markdown(markdown_text, "Investment research report")
    body = _render_blocks(markdown_text)
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_escape(document_title)}</title>\n"
        f"<style>\n{_STYLE}\n</style>\n"
        "</head>\n"
        "<body>\n"
        "<main>\n"
        f"{body}\n"
        "</main>\n"
        "</body>\n"
        "</html>\n"
    )


_INTERACTIVE_STYLE = """
:root { color-scheme: light; --ink: #1a2332; --muted: #5b6b82; --line: #d5dde8; --blue: #1763c2; --card: #f4f7fb; --amber-bg: #fff4d6; --amber-line: #d9a400; --radius: 10px; }
* { box-sizing: border-box; }
html { scroll-behavior: smooth; }
body {
  margin: 0;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  color: var(--ink);
  background: #eef2f7;
  font-size: 15px;
  line-height: 1.55;
}
.layout { display: grid; grid-template-columns: 255px minmax(0, 1fr); gap: 22px; max-width: 1420px; margin: 0 auto; padding: 22px; }
header.site-header { grid-column: 1 / -1; background: #fff; border: 1px solid var(--line); border-radius: var(--radius); padding: 20px 24px; }
header.site-header h1 { margin: 0 0 6px; font-size: 1.65rem; line-height: 1.25; }
header.site-header .subtitle { margin: 2px 0; color: var(--muted); }
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin: 14px 0 0; }
.card { background: var(--card); border: 1px solid var(--line); border-radius: var(--radius); padding: 14px; }
.card .label { font-size: .76rem; text-transform: uppercase; letter-spacing: .05em; color: var(--muted); }
.card .value { font-size: 1.28rem; font-weight: 700; font-variant-numeric: tabular-nums; margin: 4px 0 2px; overflow-wrap: anywhere; }
.card .sub { font-size: .82rem; color: var(--muted); }
.banner { border: 1px solid var(--amber-line); background: var(--amber-bg); border-radius: var(--radius); padding: 12px 16px; margin: 12px 0 0; }
.banner.info { border-color: #93c5fd; background: #eff6ff; }
nav.sidebar { position: sticky; top: 18px; align-self: start; background: #fff; border: 1px solid var(--line); border-radius: var(--radius); padding: 14px; max-height: calc(100vh - 36px); overflow: auto; }
nav.sidebar h2 { font-size: .8rem; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); margin: 0 0 8px; }
nav.sidebar ul { list-style: none; margin: 0; padding: 0; }
nav.sidebar li { margin: 0; }
nav.sidebar a { display: block; padding: 6px 10px; border-radius: 6px; color: var(--blue); text-decoration: none; font-size: .92rem; }
nav.sidebar a:hover { background: var(--card); }
nav.sidebar a.active { background: #dbeafe; font-weight: 600; }
.search-box { margin: 0 0 10px; }
.search-box input { width: 100%; padding: 8px 10px; border: 1px solid var(--line); border-radius: 8px; font-size: .92rem; background: #fbfcfe; color: var(--ink); }
.search-box input:focus { outline: 2px solid #bfdbfe; border-color: var(--blue); }
.search-count { font-size: .78rem; color: var(--muted); margin-top: 4px; min-height: 1.1em; }
.controls { display: flex; flex-wrap: wrap; gap: 8px; margin: 10px 0; }
.action-btn { cursor: pointer; border: 1px solid var(--blue); background: #fff; color: var(--blue); border-radius: 8px; padding: 4px 10px; font-size: .82rem; font-family: inherit; }
.action-btn:hover { background: #eff6ff; }
.action-btn.secondary { border-color: var(--line); color: var(--ink); }
.action-btn.secondary:hover { background: var(--card); }
main { min-width: 0; }
section.panel { background: #fff; border: 1px solid var(--line); border-radius: var(--radius); padding: 20px 24px; margin-bottom: 20px; scroll-margin-top: 16px; }
.section-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
section.panel h2 { font-size: 1.3rem; margin: .1em 0 .55em; border-bottom: 1px solid var(--line); padding-bottom: .3em; flex: 1 1 auto; }
section.panel h3 { font-size: 1.08rem; margin: 1.2em 0 .45em; }
p { margin: .55em 0; }
a { color: var(--blue); }
code { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace; font-size: .9em; background: #f1f5f9; padding: 1px 5px; border-radius: 4px; }
pre { background: #f6f8fa; padding: 12px; border-radius: 6px; overflow-x: auto; }
pre code { padding: 0; background: transparent; }
blockquote { margin: 1em 0; padding: .35em 1em; border-left: 4px solid var(--line); color: var(--muted); background: #f6f8fa; }
hr { border: 0; border-top: 1px solid var(--line); margin: 2em 0; }
ul, ol { padding-left: 1.6em; margin: .65em 0; }
li { margin: .22em 0; }
.table-wrap { overflow-x: auto; margin: 12px 0; }
table { border-collapse: collapse; width: 100%; font-size: .9rem; font-variant-numeric: tabular-nums; }
th, td { border: 1px solid var(--line); padding: 7px 10px; text-align: left; vertical-align: top; }
th { background: #f6f8fa; font-size: .82rem; white-space: nowrap; }
tbody tr:nth-child(even) td { background: #fafbfc; }
th.sortable { padding: 0; }
th.sortable .sort-btn { cursor: pointer; border: none; background: none; color: inherit; font: inherit; font-weight: 700; padding: 7px 10px; width: 100%; text-align: left; }
th.sortable .sort-btn::after { content: " ⇅"; color: var(--muted); font-size: .78em; }
th[data-sort-dir="asc"] .sort-btn::after { content: " ↑"; color: var(--blue); }
th[data-sort-dir="desc"] .sort-btn::after { content: " ↓"; color: var(--blue); }
.back-to-top { position: fixed; right: 18px; bottom: 18px; background: var(--blue); color: #fff; text-decoration: none; border-radius: 999px; padding: 8px 13px; font-size: .85rem; box-shadow: 0 2px 8px rgba(0, 0, 0, .16); }
@media (max-width: 920px) { .layout { grid-template-columns: 1fr; padding: 12px; } nav.sidebar { position: static; max-height: none; } nav.sidebar ul { display: flex; flex-wrap: wrap; gap: 2px; } section.panel { padding: 16px; } }
@media print { body { background: #fff; } .layout { display: block; max-width: none; padding: 0; } nav.sidebar, .controls, .section-toggle, .back-to-top, .no-print { display: none !important; } [hidden] { display: block !important; } section.panel { border: none; border-radius: 0; break-inside: avoid-page; } header.site-header { border: none; } }
""".strip()

_INTERACTIVE_JS = r"""
(function(){
"use strict";
function each(list,fn){for(var i=0;i<list.length;i++){fn(list[i],i);}}
function cellSortValue(cell){
  if(!cell){return {n:null,s:""};}
  var raw=cell.getAttribute("data-sort");
  var text=(raw!==null?raw:cell.textContent).trim();
  var numeric=text.replace(/,/g,"").replace(/\u2212/g,"-").replace(/\s*(%|pp)$/,"");
  if(/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(numeric)){return {n:Number(numeric),s:""};}
  return {n:null,s:text.toLowerCase()};
}
each(document.querySelectorAll("th.sortable .sort-btn"),function(btn){
  btn.addEventListener("click",function(){
    var th=btn.closest("th");var table=btn.closest("table");if(!th||!table){return;}
    var idx=th.cellIndex;var dir=th.getAttribute("data-sort-dir")==="asc"?"desc":"asc";
    each(table.querySelectorAll("th.sortable"),function(h){h.removeAttribute("data-sort-dir");h.setAttribute("aria-sort","none");});
    th.setAttribute("data-sort-dir",dir);th.setAttribute("aria-sort",dir==="asc"?"ascending":"descending");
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
function setSectionOpen(section,open){
  if(!section){return;}
  var body=section.querySelector(".section-body");if(body){body.hidden=!open;}
  var btn=section.querySelector("[data-section-toggle]");
  if(btn){btn.setAttribute("aria-expanded",open?"true":"false");btn.textContent=open?"Collapse":"Expand";}
  section.classList.toggle("collapsed",!open);
}
each(document.querySelectorAll("[data-section-toggle]"),function(btn){
  btn.addEventListener("click",function(){
    var section=btn.closest("[data-section]");if(!section){return;}
    setSectionOpen(section,btn.getAttribute("aria-expanded")!=="true");
  });
});
var sections=document.querySelectorAll("[data-section]");
var expandAll=document.getElementById("expand-all");
var collapseAll=document.getElementById("collapse-all");
if(expandAll){expandAll.addEventListener("click",function(){each(sections,function(s){setSectionOpen(s,true);});});}
if(collapseAll){collapseAll.addEventListener("click",function(){each(sections,function(s){setSectionOpen(s,false);});});}
var search=document.getElementById("report-search");
var count=document.getElementById("search-count");
function applyFilter(){
  var q=search?search.value.trim().toLowerCase():"";
  var shown=0;
  each(sections,function(section){
    var match=!q||section.textContent.toLowerCase().indexOf(q)!==-1;
    section.hidden=!match;
    if(match){shown++;}
    each(section.querySelectorAll("tbody tr"),function(row){
      row.hidden=!!q&&row.textContent.toLowerCase().indexOf(q)===-1;
    });
    each(section.querySelectorAll(".table-wrap"),function(wrap){
      if(!q){wrap.hidden=false;return;}
      var visible=0;each(wrap.querySelectorAll("tbody tr"),function(row){if(!row.hidden){visible++;}});
      wrap.hidden=visible===0;
    });
    each(section.querySelectorAll(".section-body > ul > li, .section-body > ol > li"),function(li){
      li.hidden=!!q&&li.textContent.toLowerCase().indexOf(q)===-1;
    });
  });
  if(count){count.textContent=q?(shown+" of "+sections.length+" section"+(sections.length===1?"":"s")):"";}
}
if(search){search.addEventListener("input",applyFilter);}
var navLinks=document.querySelectorAll("nav.sidebar a[href^='#']");
if(navLinks.length&&"IntersectionObserver" in window){
  var byId={};each(navLinks,function(a){byId[a.getAttribute("href").slice(1)]=a;});
  var observer=new IntersectionObserver(function(entries){
    each(entries,function(entry){
      if(entry.isIntersecting){
        each(navLinks,function(a){a.classList.remove("active");});
        var a=byId[entry.target.id];if(a){a.classList.add("active");}
      }
    });
  },{rootMargin:"-15% 0px -75% 0px"});
  each(sections,function(s){observer.observe(s);});
}
each(document.querySelectorAll('a[href^="#"]'),function(link){
  link.addEventListener("click",function(){
    var id=link.getAttribute("href").slice(1);if(!id){return;}
    var target=document.getElementById(id);if(!target){return;}
    var section=target.closest("[data-section]");if(section){setSectionOpen(section,true);}
  });
});
var printState=null;
window.addEventListener("beforeprint",function(){
  printState=[];
  each(sections,function(s){
    var body=s.querySelector(".section-body");
    printState.push({section:s,hidden:s.hidden,body:body,bodyHidden:body?body.hidden:false});
    s.hidden=false;if(body){body.hidden=false;}
  });
});
window.addEventListener("afterprint",function(){
  if(!printState){return;}
  each(printState,function(saved){
    saved.section.hidden=saved.hidden;
    if(saved.body){saved.body.hidden=saved.bodyHidden;}
  });
  printState=null;
});
})();
""".strip()


def _slugify(text: str) -> str:
    return _SLUG_RE.sub("-", text.strip().lower()).strip("-")


def split_markdown_sections(markdown_text: str) -> tuple[list[str], list[tuple[str, list[str]]]]:
    """Split Markdown at level-2 headings, ignoring fenced code blocks."""
    lines = markdown_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    preamble: list[str] = []
    sections: list[tuple[str, list[str]]] = []
    current: tuple[str, list[str]] | None = None
    in_fence = False
    for line in lines:
        if _FENCE_RE.match(line):
            in_fence = not in_fence
        elif not in_fence:
            heading = _HEADING_RE.match(line.strip())
            if heading and len(heading.group(1)) == 2:
                current = (heading.group(2), [])
                sections.append(current)
                continue
        if current is None:
            preamble.append(line)
        else:
            current[1].append(line)
    return preamble, sections


def _normalize_section_extra_key(key: object) -> str:
    text = str(key).strip().lstrip("#").strip()
    return re.sub(r"[*_`]", "", text).strip()


def render_markdown_fragment(markdown_text: str) -> str:
    """Render report blocks with the interactive page's sortable table markup."""
    return _render_blocks(markdown_text, sortable_tables=True)


def render_interactive_markdown_html(
    markdown_text: str,
    *,
    title: str | None = None,
    header_html: str = "",
    include_intro: bool = False,
    section_extras: Mapping[str, str] | None = None,
    extra_css: str = "",
) -> str:
    """Render a standalone interactive HTML document from report Markdown.

    The document stays readable without JavaScript; when scripts are enabled it
    adds section navigation, collapse/expand controls, table sorting and a
    text filter over sections, table rows and top-level list items.

    ``section_extras`` appends trusted raw HTML to the section whose plain
    heading text matches the mapping key (e.g.
    ``"9. Economic exposure and dependency graph"``); default behaviour is
    unchanged when it is not supplied. ``extra_css`` adds trusted page styles.
    """
    document_title = title or _title_from_markdown(markdown_text, "Investment research report")
    preamble, sections = split_markdown_sections(markdown_text)
    normalized_extras: dict[str, str] = {}
    if section_extras:
        for extra_key, extra_html in section_extras.items():
            normalized_key = _normalize_section_extra_key(extra_key)
            if normalized_key and extra_html:
                normalized_extras.setdefault(normalized_key, str(extra_html))
    if not sections:
        sections = [("Report", preamble)]
        preamble = []

    used_ids: set[str] = set()
    toc_items: list[str] = []
    panels: list[str] = []
    for index, (heading_text, body_lines) in enumerate(sections, start=1):
        plain_heading = re.sub(r"[*_`]", "", heading_text).strip() or f"Section {index}"
        base_slug = _slugify(plain_heading) or f"section-{index}"
        slug = base_slug
        duplicate = 2
        while slug in used_ids:
            slug = f"{base_slug}-{duplicate}"
            duplicate += 1
        used_ids.add(slug)
        section_id = f"section-{slug}"
        body_html = _render_blocks("\n".join(body_lines).strip(), sortable_tables=True)
        extra_html = normalized_extras.get(plain_heading)
        if extra_html:
            body_html = f"{body_html}{extra_html}" if body_html else extra_html
        panels.append(
            f'<section class="panel report-section" id="{html.escape(section_id, quote=True)}" data-section>'
            f'<div class="section-head"><h2>{_render_inline(heading_text.strip())}</h2>'
            f'<button type="button" class="section-toggle action-btn secondary no-print" data-section-toggle aria-expanded="true">Collapse</button></div>'
            f'<div class="section-body">{body_html}</div>'
            "</section>"
        )
        toc_items.append(f'<li><a href="#{html.escape(section_id, quote=True)}">{_escape(plain_heading)}</a></li>')

    intro_html = ""
    if include_intro and any(line.strip() for line in preamble):
        intro_body = _render_blocks("\n".join(preamble).strip(), sortable_tables=True)
        intro_html = f'<section class="panel report-intro">{intro_body}</section>'

    header_block = (
        f"<header class=\"site-header\"><h1>{_escape(document_title)}</h1>{header_html}</header>"
        if header_html or document_title
        else ""
    )
    body = (
        '<div class="layout">\n'
        f"{header_block}\n"
        '<nav class="sidebar" aria-label="Report contents">\n'
        '<div class="search-box no-print">'
        '<input id="report-search" type="search" placeholder="Filter sections, tables and lists…" aria-label="Filter report content">'
        '<div class="search-count" id="search-count" aria-live="polite"></div>'
        "</div>\n"
        '<div class="controls no-print">'
        '<button type="button" class="action-btn" id="expand-all">Expand all</button>'
        '<button type="button" class="action-btn" id="collapse-all">Collapse all</button>'
        "</div>\n"
        '<h2>Contents</h2>\n'
        f"<ul>{''.join(toc_items)}</ul>\n"
        "</nav>\n"
        f"<main>\n{intro_html}\n{chr(10).join(panels)}\n</main>\n"
        "</div>\n"
        '<a class="back-to-top no-print" href="#top" aria-label="Back to top">↑ Top</a>\n'
    )
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_escape(document_title)}</title>\n"
        f"<style>\n{_INTERACTIVE_STYLE}\n{extra_css}\n</style>\n"
        "</head>\n"
        '<body id="top">\n'
        f"{body}"
        f"<script>\n{_INTERACTIVE_JS}\n</script>\n"
        "</body>\n"
        "</html>\n"
    )


__all__ = ["render_interactive_markdown_html", "render_markdown_fragment", "render_markdown_html", "split_markdown_sections"]
