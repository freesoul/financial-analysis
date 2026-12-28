"""Standalone HTML rendering for Markdown research reports.

The repository is offline-first and has no runtime Markdown dependency, so this module
implements the small, well-defined Markdown subset emitted by the report renderers
(headings, paragraphs, lists, tables, blockquotes, fenced code blocks, rules and basic
inline emphasis/code/links). All report text is escaped before markup is emitted.
"""

from __future__ import annotations

import html
import re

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
    return bool(_SAFE_URL_RE.match(url.strip()))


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


def _render_table(header: list[str], aligns: list[str], rows: list[list[str]]) -> str:
    def _cell(tag: str, value: str, index: int) -> str:
        align = aligns[index] if index < len(aligns) else ""
        style = f' style="text-align: {align}"' if align else ""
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


def _render_blocks(text: str) -> str:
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
            blocks.append(_render_table(header, aligns, rows))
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


__all__ = ["render_markdown_html"]
