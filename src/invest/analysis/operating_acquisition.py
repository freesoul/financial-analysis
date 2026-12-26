"""Lightweight operating-evidence acquisition from already-cached primary filings.

Complements the frozen excerpt list by mining relevant paragraphs/tables from the annual and
interim filings already stored in the per-ticker HTTP cache. Only evidence prior to the request
cutoff is emitted; issuer ownership, form, source URL, report period and locator are preserved.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

_OPERATING_KEYWORDS = (
    "capacity",
    "utilization",
    "shipment",
    "shipments",
    "bookings",
    "backlog",
    "installed base",
    "membership",
    "members",
    "subscriber",
    "subscribers",
    "churn",
    "retention",
    "average revenue per",
    "arpu",
    "annualized recurring revenue",
    "remaining performance obligation",
    "remaining performance obligations",
    "arr",
    "rpo",
    "load factor",
    "available seat miles",
    "revenue passenger miles",
    "asm",
    "rpm",
    "yield",
    "rasm",
    "casm",
    "fuel",
    "production",
    "barrels",
    "boe",
    "reserves",
    "loans",
    "deposits",
    "net interest margin",
    "charge-off",
    "nonperforming",
    "occupancy",
    "same-store",
    "same store",
    "ffo",
    "affo",
    "rent",
    "wafer",
    "process node",
    "advanced node",
    "technology node",
    "installed-base",
    "service revenue",
    "equipment",
    "order intake",
    "orders",
    "units sold",
    "unit sales",
    "average selling price",
    "price per",
    "revenue per",
    "content",
    "capex",
    "capital expenditure",
)
_KEYWORD_RE = re.compile("|".join(re.escape(term) for term in _OPERATING_KEYWORDS), re.IGNORECASE)


def _plain_text(raw: str) -> str:
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    text = re.sub(r"(?is)<(?:br|/p|/div|/tr|/li|/h[1-6])[^>]*>", "\n", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = text.replace("&nbsp;", " ").replace("&amp;", "&").replace("&#8217;", "'").replace("&quot;", '"')
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


def _date_prefix(value: Any) -> str:
    text = str(value or "").strip()
    match = re.match(r"(\d{4}-\d{2}-\d{2})", text)
    return match.group(1) if match else ""


def _cache_url_index(cache_dir: Path) -> dict[str, Path]:
    index: dict[str, Path] = {}
    for meta in cache_dir.glob("*.json"):
        body = meta.with_suffix(".body")
        if not body.exists():
            continue
        try:
            payload = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        url = payload.get("url") if isinstance(payload, dict) else None
        if isinstance(url, str) and url:
            index[url] = body
    return index


def _filing_descriptors(document: dict) -> list[dict]:
    package = document.get("financial_package") or {}
    inputs = package.get("company_inputs") or {}
    quality = package.get("financial_data_quality") or document.get("financial_data_quality") or {}
    descriptors: dict[str, dict] = {}

    def add(filing: Any) -> None:
        if not isinstance(filing, dict):
            return
        url = filing.get("source_url") or filing.get("url")
        if not url or not isinstance(url, str):
            return
        if url in descriptors:
            return
        descriptors[url] = {
            "url": url,
            "form": filing.get("form"),
            "published": _date_prefix(filing.get("accepted_at") or filing.get("filing_date") or filing.get("available_at")),
            "period_end": _date_prefix(filing.get("report_date") or filing.get("period_end")),
            "locator": filing.get("primary_document") or filing.get("document") or filing.get("accession"),
        }

    add(inputs.get("annual_filing"))
    add(quality.get("annual_filing"))
    add(inputs.get("interim_filing"))
    add((inputs.get("interim_reconciliation") or {}).get("filing"))
    add((quality.get("interim_reconciliation") or {}).get("filing"))
    for row in inputs.get("subsequent_filings") or quality.get("subsequent_filings") or []:
        add(row)
    for row in document.get("evidence") or []:
        if not isinstance(row, dict):
            continue
        if str(row.get("kind") or "") not in {"filing_excerpt", "annual_report", "interim_report", "sec_filing", "earnings_release_excerpt"}:
            continue
        add(
            {
                "source_url": row.get("source_url"),
                "form": (row.get("metadata") or {}).get("form") or row.get("form"),
                "accepted_at": row.get("available_at") or row.get("published_at"),
                "report_date": (row.get("metadata") or {}).get("period_end") or row.get("period_end"),
                "primary_document": row.get("locator"),
            }
        )
    return list(descriptors.values())


def acquire_cached_operating_evidence(
    document: dict,
    *,
    cache_dir: str | Path,
    as_of: str,
    ticker: str | None = None,
    max_records: int = 160,
    window_chars: int = 1300,
) -> dict:
    """Return evidence records mined from cached annual/interim filings for operating KPIs."""
    from .cutoffs import resolve_analytical_cutoff

    cutoff_resolution = resolve_analytical_cutoff(as_of=as_of)
    if not cutoff_resolution.ok:
        return {
            "evidence": [],
            "diagnostics": {
                "cache_found": False,
                "documents_used": 0,
                "records": 0,
                "cutoff_resolution": cutoff_resolution.as_dict(),
            },
            "limitations": [f"{cutoff_resolution.status}: no historical operating evidence is acquired without an explicit valid cutoff"],
            "refusal": cutoff_resolution.refusal,
        }
    cutoff = cutoff_resolution.cutoff_date.isoformat()
    cache_root = Path(cache_dir)
    if not cache_root.exists():
        return {
            "evidence": [],
            "diagnostics": {"cache_found": False, "documents_used": 0, "records": 0, "cutoff_resolution": cutoff_resolution.as_dict()},
            "limitations": ["per-ticker filing cache not present"],
        }
    index = _cache_url_index(cache_root)
    identity = document.get("identity") or {}
    ticker_id = str(ticker or identity.get("ticker") or document.get("ticker") or "").lower()
    company_id = str((document.get("financial_package") or {}).get("company_inputs", {}).get("company_id") or ticker_id).lower()
    currency = (document.get("financial_package") or {}).get("reporting_currency") or identity.get("reporting_currency") or (document.get("market") or {}).get("currency")
    records: list[dict] = []
    used_urls: list[str] = []
    limitations: list[str] = []
    for descriptor in _filing_descriptors(document):
        if len(records) >= max_records:
            break
        published = descriptor.get("published") or ""
        if published and published > cutoff:
            continue
        body_path = index.get(descriptor["url"])
        if body_path is None:
            continue
        try:
            raw = body_path.read_bytes().decode("utf-8", errors="ignore")
        except OSError:
            continue
        text = _plain_text(raw)
        if len(text) < 300:
            continue
        used_urls.append(descriptor["url"])
        matches = list(_KEYWORD_RE.finditer(text))
        if not matches:
            continue
        intervals: list[tuple[int, int]] = []
        for match in matches:
            start = max(0, match.start() - 450)
            end = min(len(text), match.end() + 750)
            if intervals and start <= intervals[-1][1]:
                intervals[-1] = (intervals[-1][0], max(intervals[-1][1], end))
            else:
                intervals.append((start, end))
        period_end = descriptor.get("period_end") or _infer_year_hint(text) or ""
        for _index_no, (start, end) in enumerate(intervals):
            if len(records) >= max_records:
                break
            if end - start < 120:
                continue
            snippet = text[start:end][:window_chars].strip()
            if not snippet:
                continue
            record_id = f"OPF_{ticker_id}_{len(records) + 1:03d}"
            records.append(
                {
                    "evidence_id": record_id,
                    "kind": "filing_excerpt",
                    "publisher": f"SEC EDGAR {descriptor.get('form') or ''}".strip(),
                    "source_url": descriptor["url"],
                    "locator": f"{descriptor.get('locator') or ''} char {start}-{min(end, start + window_chars)}".strip(),
                    "published_at": published or None,
                    "available_at": published or None,
                    "text": snippet,
                    "company_id": company_id,
                    "metadata": {
                        "company_id": company_id,
                        "currency": currency,
                        "period_end": period_end or None,
                        "period_type": "annual" if str(descriptor.get("form") or "").upper().startswith("10-K") or str(descriptor.get("form") or "").upper() == "20-F" else "interim",
                        "form": descriptor.get("form"),
                        "acquisition": "cached_primary_filing_operating_windows",
                    },
                }
            )
    if not records:
        limitations.append("No target operating-KPI paragraphs were found in cached annual/interim filings for the ticker.")
    return {
        "evidence": records,
        "diagnostics": {
            "cache_found": True,
            "cached_urls_indexed": len(index),
            "filings_considered": len(_filing_descriptors(document)),
            "documents_used": len(used_urls),
            "records": len(records),
            "as_of": cutoff,
            "cutoff_resolution": cutoff_resolution.as_dict(),
        },
        "limitations": limitations,
    }


def _infer_year_hint(text: str) -> str:
    match = re.search(r"\b(20\d{2})\b", text[:600])
    return f"{match.group(1)}-12-31" if match else ""
