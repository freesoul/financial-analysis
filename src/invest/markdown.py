"""Shared Markdown table rendering for report builders."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import Any


def markdown_table(
    headers: Iterable[Any],
    rows: Iterable[Sequence[Any]],
    *,
    formatter: Callable[[Any], str] = str,
    pipe_replacement: str | None = None,
) -> list[str]:
    """Render a GitHub-style Markdown table as a list of lines.

    Produces exactly ``| h1 | h2 |`` / ``|---|---|`` header lines followed by
    one ``| c1 | c2 |`` line per row. Each cell is rendered with ``formatter``
    (default :func:`str`); when ``pipe_replacement`` is given, every ``|`` in
    the rendered cell is replaced with it (e.g. ``"/"`` or ``"\\|"``). When it
    is ``None`` (default), cell text is used verbatim.
    """
    header_list = list(headers)

    def render_cell(value: Any) -> str:
        text = formatter(value)
        if pipe_replacement is not None:
            text = text.replace("|", pipe_replacement)
        return text

    out = ["| " + " | ".join(str(h) for h in header_list) + " |", "|" + "|".join("---" for _ in header_list) + "|"]
    for row in rows:
        out.append("| " + " | ".join(render_cell(value) for value in row) + " |")
    return out


def markdown_cell(value: Any, *, digits: int = 4, summarize_containers: bool = True) -> str:
    """Render one Markdown cell: ``None``->``"n/a"``, bool->``"True"/"False"``, float->``f"{value:.{digits}f}"`` (no thousands).

    With ``summarize_containers`` (integrated) dicts are summarised (at most six entries, then ``"+N more"``) and lists become ``"N item(s)"``;
    without it (decision) containers render via ``str(value)``.
    """
    if value is None:
        return "n/a"
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    if summarize_containers and isinstance(value, dict):
        parts = []
        for index, (key, item) in enumerate(value.items()):
            if index >= 6:
                parts.append(f"+{len(value) - 6} more")
                break
            if isinstance(item, dict):
                parts.append(f"{key}: {len(item)} entries" if item else f"{key}: none")
            elif isinstance(item, (list, tuple)):
                parts.append(f"{key}: {len(item)} item(s)" if item else f"{key}: none")
            elif isinstance(item, float):
                parts.append(f"{key}: {item:.{digits}f}")
            else:
                parts.append(f"{key}: {'n/a' if item is None else item}")
        return "; ".join(parts) if parts else "none"
    if summarize_containers and isinstance(value, (list, tuple)):
        return f"{len(value)} item(s)"
    return str(value)
