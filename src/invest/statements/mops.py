"""Taiwan MOPS inline XBRL filing parser and client."""

import json
import re
from datetime import UTC, date, datetime
from pathlib import Path

from ..data.http import CachedHttpClient
from .model import (
    COMMON_IFRS_METRIC_MAP,
    FactContext,
    StatementFact,
    TranslationEvidence,
    dedupe_statement_facts,
    normalize_statement_fact,
)

MOPS_REPORT_URL = (
    "https://mopsov.twse.com.tw/server-java/t164sb01"
    "?step=1&CO_ID={company_id}&SYEAR={year}&SSEASON={season}&REPORT_ID=C"
)

MOPS_METRIC_MAP = {
    **COMMON_IFRS_METRIC_MAP,
    "ifrs-full:PurchaseOfPropertyPlantAndEquipment": "capex",
}

_TAG_ATTR_RE = re.compile(r'([\w:-]+)\s*=\s*"([^"]*)"')


class MopsClient:
    """Client for public Taiwan MOPS quarterly and annual financial reports."""

    def __init__(self, http: CachedHttpClient) -> None:
        self.http = http

    def fetch_report(self, company_id: str, year: int, season: int) -> tuple[bytes, dict]:
        """Fetch a raw MOPS HTML report and return bytes with response metadata."""
        url = MOPS_REPORT_URL.format(company_id=company_id, year=year, season=season)
        response = self.http.get(url, headers={"Accept": "text/html"})
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ValueError(f"MOPS HTTP {response.status} for {company_id} {year}Q{season}")
        meta = {
            "source_url": response.url,
            "retrieved_at": response.retrieved_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "sha256": response.sha256,
            "http_status": response.status,
            "year": year,
            "season": season,
            "company_id": company_id,
        }
        return response.body, meta


def _decode_mops(raw: bytes) -> str:
    for encoding in ("big5", "cp950", "utf-8"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("big5", errors="replace")


def _parse_contexts(page: str) -> dict[str, dict]:
    contexts = {}
    pattern = re.compile(r'<xbrli:context\s+id="([^"]+)">(.*?)</xbrli:context>', re.DOTALL)
    for context_id, body in pattern.findall(page):
        identifier = re.search(r"<xbrli:identifier[^>]*>(.*?)</xbrli:identifier>", body, re.DOTALL)
        start = re.search(r"<xbrli:startDate>(.*?)</xbrli:startDate>", body, re.DOTALL)
        end = re.search(r"<xbrli:endDate>(.*?)</xbrli:endDate>", body, re.DOTALL)
        instant = re.search(r"<xbrli:instant>(.*?)</xbrli:instant>", body, re.DOTALL)
        explicit = re.findall(
            r'<xbrldi:explicitMember[^>]*dimension="([^"]+)"[^>]*>(.*?)</xbrldi:explicitMember>',
            body,
            re.DOTALL,
        )
        contexts[context_id] = {
            "entity_id": identifier.group(1).strip() if identifier else "",
            "start_date": date.fromisoformat(start.group(1).strip()) if start else None,
            "end_date": date.fromisoformat(end.group(1).strip()) if end else None,
            "instant": date.fromisoformat(instant.group(1).strip()) if instant else None,
            "dimensions": {dim: value.strip() for dim, value in explicit},
        }
    return contexts


def _row_labels(page: str, position: int) -> tuple[str | None, str | None]:
    row_start = page.rfind("<tr", 0, position)
    row_end = page.find("</tr>", position)
    if row_start < 0 or row_end < 0:
        return None, None
    row = page[row_start:row_end]
    zh = re.search(r'<span class="zh">(.*?)</span>', row, re.DOTALL)
    en = re.search(r'<span class="en">(.*?)</span>', row, re.DOTALL)
    return (
        zh.group(1).strip() if zh else None,
        en.group(1).strip() if en else None,
    )


def _parse_header(page: str, metadata: dict) -> dict:
    title_match = re.search(r"<title>(.*?)</title>", page, re.DOTALL)
    title = re.sub(r"\s+", " ", title_match.group(1)).strip() if title_match else ""
    company_match = re.search(r"(\d+)\s+(\d{4})Q([1-4])", title)
    unit_zh_match = re.search(r'<span class="zh">\s*單位\uff1a([^<]+)</span>', page)
    unit_en_match = re.search(r'<span class="en">\s*Unit:\s*([^<]+)</span>', page)
    retrieved = metadata.get("retrieved_at", datetime.now(UTC).isoformat())
    available_at = datetime.fromisoformat(str(retrieved)).astimezone(UTC)
    return {
        "title": title,
        "company_id": metadata.get("company_id") or (company_match.group(1) if company_match else "unknown"),
        "report_year": int(company_match.group(2)) if company_match else metadata.get("year"),
        "report_season": int(company_match.group(3)) if company_match else metadata.get("season"),
        "unit_label_zh": unit_zh_match.group(1).strip() if unit_zh_match else None,
        "unit_label_en": unit_en_match.group(1).strip() if unit_en_match else None,
        "contexts": _parse_contexts(page),
        "available_at": available_at,
        "source_url": metadata.get("source_url", ""),
    }


def parse_mops_report(
    raw: bytes,
    *,
    metadata: dict,
    source_id: str,
) -> dict:
    """Parse a MOPS inline XBRL financial report into normalized facts."""
    page = _decode_mops(raw)
    header = _parse_header(page, metadata)
    title = header["title"]
    company_id = header["company_id"]
    report_year = header["report_year"]
    report_season = header["report_season"]
    unit_label_zh = header["unit_label_zh"]
    unit_label_en = header["unit_label_en"]
    contexts = header["contexts"]
    available_at = header["available_at"]
    source_url = header["source_url"]
    facts: list[StatementFact] = []
    pattern = re.compile(r"<ix:nonFraction(?P<attrs>[^>]*)>(?P<value>[^<]*)</ix:nonFraction>", re.DOTALL)
    for match in pattern.finditer(page):
        attrs = dict(_TAG_ATTR_RE.findall(match.group("attrs")))
        concept = attrs.get("name", "")
        metric = MOPS_METRIC_MAP.get(concept)
        if metric is None:
            continue
        context = contexts.get(attrs.get("contextRef", ""))
        if not context or context["dimensions"]:
            continue
        raw_text = match.group("value").strip().replace(",", "")
        if not raw_text:
            continue
        try:
            raw_value = float(raw_text)
        except ValueError:
            continue
        if attrs.get("sign") == "-":
            raw_value = -raw_value
        scale_power = int(attrs.get("scale", "0") or "0")
        multiplier = 10.0**scale_power
        raw_unit = attrs.get("unitRef", "TWD")
        start_date = context["start_date"]
        end_date = context["end_date"] or context["instant"]
        if end_date is None:
            continue
        original_label, translated_label = _row_labels(page, match.start())
        translation = None
        if original_label and translated_label:
            translation = TranslationEvidence(
                evidence_id=f"TR_{source_id}_{concept.replace(':', '_')}_{attrs.get('contextRef')}",
                source_language="zh-TW",
                original_text=original_label,
                translated_text=translated_label,
                translator="issuer_filing_bilingual_label",
                review_status="verified_issuer_bilingual",
                source_url=source_url,
                locator=f"row label for {concept} context={attrs.get('contextRef')}",
            )
        fiscal_period = f"{report_year}Q{report_season}" if report_year and report_season else None
        fact_context = FactContext(
            source_id=source_id,
            entity_id=str(company_id),
            currency=raw_unit,
            available_at=available_at,
            accounting_basis="IFRS as adopted in Taiwan (TIFRS)",
            language="zh-TW",
            source_url=source_url,
        )
        facts.append(
            normalize_statement_fact(
                fact_context,
                metric=metric,
                concept=concept,
                raw_value=raw_value,
                raw_unit=raw_unit,
                source_multiplier=multiplier,
                period_start=start_date,
                period_end=end_date,
                locator=f"ix:nonFraction {concept} context={attrs.get('contextRef')}",
                original_label=original_label,
                translated_label=translated_label,
                translation=translation,
                dimensions=context["dimensions"],
                fiscal_period=fiscal_period,
            )
        )
    deduped = dedupe_statement_facts(facts)
    return {
        "document": {
            "source_id": source_id,
            "provider": "Taiwan MOPS",
            "title": title,
            "company_id": str(company_id),
            "report_year": report_year,
            "report_season": report_season,
            "source_url": source_url,
            "retrieved_at": metadata.get("retrieved_at"),
            "sha256": metadata.get("sha256"),
            "language": "zh-TW",
            "unit_label_zh": unit_label_zh,
            "unit_label_en": unit_label_en,
        },
        "facts": deduped,
    }


def load_mops_snapshot(html_path: str | Path, metadata_path: str | Path) -> dict:
    """Load a recorded MOPS HTML snapshot and parse it."""
    metadata = json.loads(Path(metadata_path).read_text(encoding="utf-8"))
    source_id = metadata.get("source_id") or Path(metadata_path).stem
    return parse_mops_report(Path(html_path).read_bytes(), metadata=metadata, source_id=source_id)
