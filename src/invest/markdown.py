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
