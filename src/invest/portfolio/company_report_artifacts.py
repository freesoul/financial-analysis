"""Per-company research report artifacts for the integrated portfolio report.

Writes individual company Markdown/HTML research reports (the "available
individual stock researches") into a dedicated managed subdirectory
``<analyses_root>/portfolio_companies/`` and returns an alias lookup
(normalized uppercase key -> absolute POSIX path of the individual HTML
file) that the integrated report uses to link tickers to those files.

Generated files never overwrite manual ``invest analyze`` exports directly
in the analyses root: each report is written to a unique temporary file in
the managed directory and moved into place with ``os.replace``, so a
pre-existing destination symlink is replaced as an entry rather than
followed.  Generation is skipped safely when the managed directory is a
symlink escaping the analyses root.

Failures are isolated per analysis: a broken or unrenderable analysis never
fails the integrated build.  When generation fails (or is disabled) but a
matching existing HTML file is already present in the managed directory or
the analyses root, that file is linked instead, matching case-insensitively
by exact ticker/issuer/sanitized-stem keys only (no base-symbol or
hyphen/dot variant guessing).  Rendering imports are lazy to avoid cycles.
"""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Mapping, Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any

__all__ = ["write_company_research_reports"]

_SANITIZE_RE = re.compile(r"[^A-Za-z0-9._-]")
MANAGED_DIRNAME = "portfolio_companies"
# Cache-match bases that prove a row ticker/symbol and an analysis describe
# the same security even when the tickers differ (e.g. broker symbol "ABEC"
# for GOOGL matched by CIK).  Fuzzy bases such as "name" never justify a
# contradictory ticker alias.
IDENTITY_CACHE_BASES = frozenset(
    {
        "cik",
        "isin",
        "figi",
        "lei",
        "sedol",
        "cusip",
        "ticker",
        "symbol",
        "exact_ticker",
        "provider_id",
        "openfigi",
        "security_id",
    }
)


def _text(value: Any) -> str:
    if value is None:
        return ""
    try:
        return str(value).strip()
    except Exception:  # pylint: disable=broad-except
        return ""


def _sanitize(value: Any) -> str:
    """Sanitize a filename base to ``[A-Za-z0-9._-]`` (not yet lowercased)."""
    cleaned = _SANITIZE_RE.sub("-", _text(value)).strip("-.")
    # Collapse runs of dots so a base can never be "." / ".." fragments.
    cleaned = re.sub(r"\.{2,}", ".", cleaned).strip("-.")
    return cleaned


def _absolute_posix(path: Path) -> str:
    try:
        return path.resolve().as_posix()
    except Exception:  # pylint: disable=broad-except
        return path.absolute().as_posix()


def _is_within(path: Path, base: Path) -> bool:
    try:
        path.resolve().relative_to(base.resolve())
    except (ValueError, OSError, RuntimeError):
        return False
    return True


def _managed_dir_valid(managed: Path, root_resolved: Path) -> bool:
    """True only for a distinct real directory directly under the root.

    Any symlink at the managed path is rejected outright — including a
    symlink to the analyses root or another in-root subdirectory, which
    would otherwise alias generated reports over manual root exports.
    """
    try:
        if managed.is_symlink():
            return False
        resolved = managed.resolve()
    except Exception:  # pylint: disable=broad-except
        return False
    return resolved != root_resolved and resolved.parent == root_resolved and _is_within(resolved, root_resolved)


def _write_text_via_replace(dest: Path, text: str) -> bool:
    """Write ``text`` to ``dest`` via a unique temp file plus ``os.replace``.

    ``os.replace`` swaps the destination directory entry itself, so an
    existing symlink at ``dest`` is replaced rather than followed.
    """
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(dest.parent),
            prefix=f".{dest.stem}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(text)
        os.replace(temp_path, dest)  # noqa: PTH105
        return True
    except Exception:  # pylint: disable=broad-except
        if temp_path is not None:
            with suppress(Exception):
                temp_path.unlink(missing_ok=True)
        return False


def _derive_ticker(analysis: Any, issuer_key: Any) -> str:
    if isinstance(analysis, Mapping):
        try:
            if _text(analysis.get("ticker")):
                return _text(analysis.get("ticker"))
            market = analysis.get("market")
            if isinstance(market, Mapping) and _text(market.get("ticker")):
                return _text(market.get("ticker"))
            identity = analysis.get("identity")
            if isinstance(identity, Mapping):
                if _text(identity.get("ticker")):
                    return _text(identity.get("ticker"))
                tickers = identity.get("tickers")
                if isinstance(tickers, (list, tuple)) and tickers and _text(tickers[0]):
                    return _text(tickers[0])
        except Exception:  # pylint: disable=broad-except
            pass
    return _text(issuer_key)


def _ticker_candidates(analysis: Any, canonical: str) -> list[str]:
    candidates: list[str] = []

    def _add(value: Any) -> None:
        text = _text(value)
        if text and text.upper() not in {existing.upper() for existing in candidates}:
            candidates.append(text)

    _add(canonical)
    if isinstance(analysis, Mapping):
        try:
            market = analysis.get("market")
            if isinstance(market, Mapping):
                _add(market.get("ticker"))
            identity = analysis.get("identity")
            if isinstance(identity, Mapping):
                _add(identity.get("ticker"))
                tickers = identity.get("tickers")
                if isinstance(tickers, (list, tuple)):
                    for ticker in tickers:
                        _add(ticker)
                elif isinstance(tickers, str):
                    _add(tickers)
        except Exception:  # pylint: disable=broad-except
            pass
    return candidates


def _plan_rows(plan: Mapping | None) -> list[Mapping]:
    if not isinstance(plan, Mapping):
        return []
    try:
        raw = plan.get("issuers") or plan.get("rows") or []
    except Exception:  # pylint: disable=broad-except
        return []
    if isinstance(raw, (list, tuple)):
        return [row for row in raw if isinstance(row, Mapping)]
    return []


def _execution_rows(rows: Sequence[Mapping] | Mapping | None) -> list[Mapping]:
    if rows is None:
        return []
    if isinstance(rows, Mapping):
        try:
            raw = rows.get("issuers") or rows.get("rows") or []
        except Exception:  # pylint: disable=broad-except
            return []
        if isinstance(raw, (list, tuple)):
            return [row for row in raw if isinstance(row, Mapping)]
        return []
    if isinstance(rows, (list, tuple)):
        return [row for row in rows if isinstance(row, Mapping)]
    try:
        return [row for row in rows if isinstance(row, Mapping)]
    except Exception:  # pylint: disable=broad-except
        return []


def _existing_html_index(directories: Sequence[Path]) -> dict[str, Path]:
    """Map uppercase filename stem (and sanitized stem) -> existing HTML path.

    Directories are searched in order; the first directory wins for a key
    (the managed directory is listed before the analyses root).
    """
    index: dict[str, Path] = {}
    for root in directories:
        try:
            entries = sorted(root.iterdir(), key=lambda p: p.name.lower()) if root.is_dir() else []
        except Exception:  # pylint: disable=broad-except
            continue
        for entry in entries:
            try:
                # Symlinked files are never linked: following one could point
                # outside the managed/root directories (or at a manual report
                # the caller did not intend to alias here).
                if entry.is_symlink() or not entry.is_file() or entry.suffix.lower() != ".html":
                    continue
            except Exception:  # pylint: disable=broad-except
                continue
            for key in {entry.stem.upper(), _sanitize(entry.stem).upper()}:
                if key and key not in index:
                    index[key] = entry
    return index


def _find_existing_html(index: Mapping[str, Path], candidates: Sequence[Any]) -> Path | None:
    """Exact (case-insensitive) ticker/issuer/sanitized-stem lookup only."""
    texts = [_text(candidate) for candidate in candidates if _text(candidate)]
    for text in texts:
        for key in (text.upper(), _sanitize(text).upper()):
            if key and key in index:
                return index[key]
    return None


def write_company_research_reports(
    analyses: Mapping[str, Mapping],
    *,
    analyses_root: str | Path,
    plan: Mapping | None = None,
    execution_rows: Sequence[Mapping] | None = None,
    generate: bool = True,
) -> dict[str, str]:
    """Generate per-company research ``.md``/``.html`` files and an alias map.

    Generated reports are written only into the managed subdirectory
    ``<analyses_root>/portfolio_companies/`` (never directly over manual
    exports in the analyses root), and only when ``generate`` is true; with
    ``generate=False`` existing HTML files are merely linked (and the
    analyses root is not created when it does not exist).  Generation is
    skipped safely unless the managed directory is a distinct real
    directory directly under the analyses root — any symlink at the managed
    path (even one pointing inside the root) is rejected.

    Returns a map of normalized uppercase keys (issuer ids, exact tickers,
    symbols and identity/market tickers — never derived base symbols) to the
    absolute POSIX path of the individual company's HTML research report.
    A key claimed by two different reports is ambiguous and omitted.  Only
    paths that exist as files are mapped.  Per-analysis failures are isolated.
    """
    root = Path(analyses_root)
    if generate:
        with suppress(Exception):
            root.mkdir(parents=True, exist_ok=True)
    try:
        root_resolved = root.resolve()
    except Exception:  # pylint: disable=broad-except
        root_resolved = root.absolute()

    managed = root / MANAGED_DIRNAME
    managed_valid = _managed_dir_valid(managed, root_resolved)
    if managed_valid and generate:
        try:
            managed.mkdir(parents=True, exist_ok=True)
        except Exception:  # pylint: disable=broad-except
            managed_valid = False
        else:
            managed_valid = _managed_dir_valid(managed, root_resolved) and managed.is_dir()

    # Lazy imports to avoid import cycles with the reporting layer.
    render_company_report = None
    render_analysis_html = None
    try:
        from ..analysis.reporting import render_company_report as _render_company_report

        render_company_report = _render_company_report
    except Exception:  # pylint: disable=broad-except
        render_company_report = None
    try:
        from ..reporting.research_html import render_analysis_html as _render_analysis_html

        render_analysis_html = _render_analysis_html
    except Exception:  # pylint: disable=broad-except
        render_analysis_html = None

    analysis_items: list[tuple[Any, Any]] = []
    if isinstance(analyses, Mapping):
        try:
            analysis_items = list(analyses.items())
        except Exception:  # pylint: disable=broad-except
            analysis_items = []

    used_bases: dict[str, str] = {}
    entries: list[dict[str, Any]] = []

    for issuer_key, analysis in analysis_items:
        try:
            ticker = _derive_ticker(analysis, issuer_key) or _text(issuer_key) or "unknown"
            ticker_candidates = _ticker_candidates(analysis, ticker)
            base = _sanitize(ticker).lower() or _sanitize(issuer_key).lower() or "unknown"
            issuer_norm = _text(issuer_key).upper()
            if base in used_bases and used_bases[base] != issuer_norm:
                suffix = _sanitize(issuer_key).lower() or "unknown"
                candidate = f"{base}-{suffix}"
                counter = 2
                while candidate in used_bases and used_bases[candidate] != issuer_norm:
                    candidate = f"{base}-{suffix}-{counter}"
                    counter += 1
                base = candidate
            used_bases[base] = issuer_norm

            md_path = managed / f"{base}.md"
            html_path = managed / f"{base}.html"

            if generate and managed_valid and isinstance(analysis, Mapping) and (render_company_report is not None or render_analysis_html is not None):
                if render_company_report is not None:
                    try:
                        md_argument: Any = analysis if isinstance(analysis, dict) else dict(analysis)
                        md_text = render_company_report(md_argument)
                        _write_text_via_replace(md_path, str(md_text))
                    except Exception:  # pylint: disable=broad-except
                        pass
                if render_analysis_html is not None:
                    try:
                        as_of = analysis.get("as_of") if isinstance(analysis, Mapping) else None
                        html_text = render_analysis_html(
                            {"results": [analysis], "tickers": [ticker], "mode": "single", "as_of": as_of},
                            title=f"Investment research report — {ticker}",
                        )
                        _write_text_via_replace(html_path, str(html_text))
                    except Exception:  # pylint: disable=broad-except
                        pass

            resolved_html: Path | None = html_path if (generate and managed_valid and html_path.is_file()) else None
            entries.append(
                {
                    "issuer_key": issuer_key,
                    "ticker": ticker,
                    "ticker_candidates": ticker_candidates,
                    "html_path": resolved_html,
                    "base_file": base,
                }
            )
        except Exception:  # pylint: disable=broad-except
            continue

    # Fall back to already-existing HTML files (managed dir first, then the
    # analyses root) for analyses that could not be (re)generated, matching
    # case-insensitively by exact ticker/issuer/sanitized stem only.
    search_dirs = [managed, root] if managed_valid else [root]
    existing_index = _existing_html_index(search_dirs)
    for entry in entries:
        if entry["html_path"] is None:
            candidates: list[Any] = [entry["ticker"], *entry["ticker_candidates"], entry["issuer_key"]]
            found = _find_existing_html(existing_index, candidates)
            if found is not None:
                entry["html_path"] = found

    # Exact-key claims only.  A key claimed by two different reports is
    # ambiguous and omitted from the final map (never first-wins).
    claims: dict[str, set[str]] = {}

    def _claim(key: Any, path_text: str) -> None:
        norm = _text(key).upper()
        if norm:
            claims.setdefault(norm, set()).add(path_text)

    usable_entries: list[dict[str, Any]] = []
    for entry in entries:
        html_path = entry["html_path"]
        if html_path is None:
            continue
        try:
            if not Path(html_path).is_file():
                continue
        except Exception:  # pylint: disable=broad-except
            continue
        path_text = _absolute_posix(Path(html_path))
        exact_keys: list[Any] = [entry["issuer_key"], entry["ticker"], *entry["ticker_candidates"]]
        exact_norms = {_text(key).upper() for key in exact_keys if _text(key)}
        ticker_norms = {_text(key).upper() for key in [entry["ticker"], *entry["ticker_candidates"]] if _text(key)}
        usable_entries.append(
            {
                "path_text": path_text,
                "exact_norms": exact_norms,
                "issuer_norm": _text(entry["issuer_key"]).upper(),
                "ticker_norms": ticker_norms,
            }
        )
        for key in exact_keys:
            _claim(key, path_text)

    # Plan / execution row aliases: match rows to a generated (or existing)
    # report by exact issuer id, ticker or symbol only.  End-to-end identity
    # validation: when a row matches an entry by issuer_id but its
    # ticker/symbol contradicts every explicit analysis ticker candidate,
    # the alias is allowed only for identity cache-match bases (cik, isin,
    # ...); a fuzzy basis ("name", ...) skips that entry/row alias entirely
    # so e.g. a BRK.B row can never link to the BRK.A report.
    all_rows = [*_plan_rows(plan), *_execution_rows(execution_rows)]
    for row in all_rows:
        try:
            row_keys = [row.get("issuer_id"), row.get("ticker"), row.get("symbol")]
            row_norms = {_text(key).upper() for key in row_keys if _text(key)}
            if not row_norms:
                continue
            row_issuer_norm = _text(row.get("issuer_id")).upper()
            row_ticker_norms = {_text(row.get(field)).upper() for field in ("ticker", "symbol") if _text(row.get(field))}
            basis = _text(row.get("cache_match_basis")).casefold()
            matched_paths: set[str] = set()
            for entry in usable_entries:
                if not (row_norms & entry["exact_norms"]):
                    continue
                if (
                    row_issuer_norm
                    and row_issuer_norm == entry["issuer_norm"]
                    and row_ticker_norms
                    and not (row_ticker_norms & entry["ticker_norms"])
                    and basis not in IDENTITY_CACHE_BASES
                ):
                    continue
                matched_paths.add(entry["path_text"])
            if len(matched_paths) == 1:
                path_text = next(iter(matched_paths))
                for key in row_keys:
                    _claim(key, path_text)
            elif len(matched_paths) > 1:
                continue
            else:
                found = _find_existing_html(
                    existing_index,
                    [row.get("ticker"), row.get("symbol"), row.get("issuer_id")],
                )
                if found is not None and Path(found).is_file():
                    path_text = _absolute_posix(Path(found))
                    for key in row_keys:
                        _claim(key, path_text)
        except Exception:  # pylint: disable=broad-except
            continue

    links = {key: next(iter(paths)) for key, paths in claims.items() if len(paths) == 1}
    return {key: value for key, value in links.items() if Path(value).is_file()}
