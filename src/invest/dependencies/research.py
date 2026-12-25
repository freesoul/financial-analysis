"""Bounded, citation-grounded autonomous evidence acquisition for dependency research."""

from __future__ import annotations

import hashlib
import html as html_module
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from ..data.fred import FredClient
from ..data.http import CachedHttpClient, sanitize_url
from ..data.sec import SecCompanySnapshot, SecEdgarClient
from ..errors import ProviderError, ValidationError

NEWS_QUERY_BASE = "https://news.google.com/rss/search"
ALLOWED_ROUTES = {"sec_filing_search", "sec_company_facts", "sec_earnings_release", "fred_series", "public_news_rss", "shared_conditions"}
ALLOWED_FILING_FORMS = ("10-K", "20-F", "10-Q", "8-K", "6-K")
ALLOWED_FACT_METRICS = (
    "revenue",
    "operating_income",
    "net_income",
    "operating_cash_flow",
    "assets",
    "total_debt",
    "capex",
    "pretax_income",
)
FROM = "2020-01-01"


@dataclass
class ResearchConfig:
    """Bounded research budgets and extraction limits."""

    max_requests: int = 8
    max_items_per_request: int = 4
    max_snippet_chars: int = 1400
    max_document_bytes: int = 14_000_000
    max_news_items: int = 4
    max_series_points: int = 4000
    max_http_requests: int = 20
    min_meaningful_priority: str = "low"

    def to_dict(self) -> dict:
        """Return serializable research configuration."""
        return {
            "max_requests": self.max_requests,
            "max_items_per_request": self.max_items_per_request,
            "max_snippet_chars": self.max_snippet_chars,
            "max_document_bytes": self.max_document_bytes,
            "max_news_items": self.max_news_items,
            "max_series_points": self.max_series_points,
            "max_http_requests": self.max_http_requests,
            "min_meaningful_priority": self.min_meaningful_priority,
        }


def load_research_catalog(fixtures: Path) -> dict:
    """Load company identities, peer links and route metadata."""
    path = fixtures / "dependencies" / "research_catalog.json"
    if not path.exists():
        raise ProviderError(f"research catalog missing: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _strip_html(raw: bytes) -> str:
    """Convert filing HTML/XHTML to compact plain text."""
    text = raw.decode("utf-8", errors="replace")
    text = re.sub(r"(?is)<ix:header.*?</ix:header>", " ", text)
    text = re.sub(r"(?is)<script.*?</script>|<style.*?</style>", " ", text)
    text = re.sub(r"(?is)<[^>]+>", " ", text)
    text = html_module.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def extract_snippets(  # pylint: disable=too-many-branches,too-many-locals,too-many-statements
    text: str, terms: list[str], *, max_snippets: int = 4, max_chars: int = 1400
) -> list[dict]:
    """Extract bounded, ranked passages matching query phrases or significant token overlap."""
    normalized = re.sub(r"\s+", " ", text).strip()
    lowered = normalized.lower()
    cleaned_terms = [term.strip().lower() for term in terms if term and term.strip()]
    if not cleaned_terms:
        return []
    stopwords = {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "into",
        "about",
        "under",
        "over",
        "per",
        "are",
        "was",
        "were",
        "has",
        "have",
        "had",
        "its",
        "their",
        "our",
        "or",
        "of",
        "to",
        "in",
        "on",
        "by",
        "as",
        "at",
        "is",
        "be",
        "a",
        "an",
        "which",
        "what",
        "how",
        "company",
        "companies",
        "latest",
        "annual",
        "filing",
        "evidence",
        "data",
        "value",
        "values",
        "effect",
        "effects",
        "impact",
        "impacts",
    }
    token_weights: dict[str, int] = {}
    for term in cleaned_terms:
        for token in re.findall(r"[a-z][a-z0-9%.-]{2,}", term):
            token = token.strip(".-")
            if len(token) >= 3 and token not in stopwords:
                token_weights[token] = token_weights.get(token, 0) + 1
    if not token_weights:
        return []
    # Sentence spans provide better context than arbitrary character windows.
    spans = [(match.start(), match.end()) for match in re.finditer(r"[^.!?]+[.!?]?(?:\s+|$)", normalized)]
    if not spans:
        spans = [(0, len(normalized))]
    candidate_indices = []
    for index, (start, end) in enumerate(spans):
        piece = lowered[start:end]
        matched = [token for token in token_weights if token in piece]
        if matched:
            candidate_indices.append((index, len(matched)))
    if not candidate_indices:
        return []
    candidate_indices.sort(key=lambda item: (-item[1], item[0]))
    windows: list[dict] = []
    seen_centers: set[int] = set()
    for index, _ in candidate_indices[:160]:
        if index in seen_centers:
            continue
        # Include one preceding and one following sentence for context, then trim to max_chars.
        start_index = max(0, index - 1)
        end_index = min(len(spans) - 1, index + 1)
        snippet_start = spans[start_index][0]
        snippet_end = spans[end_index][1]
        # Expand further when the current sentence is short and adjacent sentences share query tokens.
        if index + 2 < len(spans) and snippet_end - snippet_start < max_chars * 0.5:
            snippet_end = spans[index + 2][1]
        if snippet_end - snippet_start > max_chars:
            snippet_start = spans[index][0]
            snippet_end = spans[index][1]
        if snippet_end - snippet_start > max_chars:
            anchor = spans[index][0]
            snippet_start = anchor
            snippet_end = min(len(normalized), anchor + max_chars)
        snippet = normalized[snippet_start:snippet_end].strip()
        if not snippet:
            continue
        if snippet.count("Member") >= 2 or snippet.count("us-gaap:") + snippet.count("ifrs-full:") >= 2:
            continue
        lowered_snippet = snippet.lower()
        matched_tokens = sorted(token for token in token_weights if token in lowered_snippet)
        matched_phrases = sorted(term for term in cleaned_terms if len(term) > 3 and term in lowered_snippet)
        if not matched_phrases and len(token_weights) > 1 and len(matched_tokens) < 2:
            continue
        score = len(matched_tokens) * 3 + len(matched_phrases) * 6 + (2 if matched_phrases else 0)
        # Prefer prose passages over table rows dominated by raw numbers/symbols.
        alpha_words = len(re.findall(r"[A-Za-z]{3,}", snippet))
        if alpha_words >= 12:
            score += 2
        windows.append(
            {
                "start": snippet_start,
                "end": min(snippet_end, len(normalized)),
                "text": snippet,
                "matched_terms": sorted(set(matched_tokens) | set(matched_phrases))[:12],
                "matched_phrases": matched_phrases,
                "score": (score, len(matched_phrases), len(matched_tokens)),
            }
        )
        seen_centers.add(index)
    windows.sort(key=lambda item: (-item["score"][0], -item["score"][1], -item["score"][2], item["start"]))
    selected: list[dict] = []
    for window in windows:
        if len(selected) >= max_snippets:
            break
        overlaps = any(not (window["end"] <= chosen["start"] or window["start"] >= chosen["end"]) for chosen in selected)
        if overlaps:
            continue
        selected.append(window)
    selected.sort(key=lambda item: item["start"])
    for item in selected:
        item.pop("score", None)
    return selected


def _evidence_record(
    *,
    evidence_id: str,
    company_id: str,
    kind: str,
    provider: str,
    publisher: str,
    source_url: str,
    locator: str,
    available_at: str,
    retrieved_at: str,
    digest: str,
    rights: str,
    text: str,
    metadata: dict | None = None,
    external: bool = True,
) -> dict:
    return {
        "evidence_id": evidence_id,
        "company_id": company_id,
        "kind": kind,
        "provider": provider,
        "publisher": publisher,
        "source_url": sanitize_url(source_url),
        "locator": locator,
        "available_at": available_at,
        "retrieved_at": retrieved_at,
        "sha256": digest,
        "rights": rights,
        "text": text,
        "metadata": dict(metadata or {}),
        "external": external,
        "synthetic": False,
    }


class ResearchExecutor:
    """Execute bounded research requests through cached public sources."""

    def __init__(
        self,
        http: CachedHttpClient,
        *,
        fred_api_key: str | None = None,
        config: ResearchConfig | None = None,
        conditions_report: dict | None = None,
        existing_evidence: list[dict] | None = None,
    ) -> None:
        """Initialize executor with cached HTTP, FRED key and optional shared conditions."""
        self.http = http
        self.fred_api_key = fred_api_key or ""
        self.config = config or ResearchConfig()
        self.conditions_report = conditions_report or {}
        self.existing_evidence = {item["evidence_id"]: item for item in (existing_evidence or [])}
        self._executed_cache: dict[str, dict] = {}

    def _job_signature(self, request: dict, company_id: str) -> str:
        payload = {
            "route": request.get("source_route"),
            "company_id": company_id,
            "query_terms": sorted(str(item).lower() for item in request.get("query_terms", [])),
            "forms": sorted(request.get("forms", [])),
            "series_ids": sorted(request.get("series_ids", [])),
            "metrics": sorted(request.get("metrics", [])),
            "max_items": request.get("max_items"),
        }
        return _digest(json.dumps(payload, sort_keys=True, separators=(",", ":")))

    def execute(
        self,
        requests: list[dict],
        catalog: dict,
        *,
        as_of: datetime,
        company_id: str | None = None,
    ) -> dict:
        """Validate and execute bounded research requests, returning evidence and ledger."""
        if as_of.tzinfo is None:
            raise ValidationError("research as_of requires timezone")
        as_of = as_of.astimezone(UTC)
        before = self.http.metrics()["totals"]
        evidence: list[dict] = []
        series: dict[str, dict] = {}
        ledger: list[dict] = []
        rejected: list[dict] = []
        seen_evidence: set[str] = set()
        request_count = 0
        for index, raw_request in enumerate(requests or []):
            if not isinstance(raw_request, dict):
                rejected.append({"index": index, "reason": "research request must be an object"})
                continue
            request_count += 1
            if request_count > self.config.max_requests:
                ledger.append({"request_index": index, "status": "stopped", "reason": "research_request_budget_exhausted"})
                break
            route = str(raw_request.get("source_route") or "")
            if route not in ALLOWED_ROUTES:
                rejected.append({"index": index, "request": raw_request, "reason": f"source_route_not_allowed:{route}"})
                continue
            target_id = str(raw_request.get("company_id") or company_id or "")
            target = catalog.get("companies", {}).get(target_id)
            if route in ("sec_filing_search", "sec_earnings_release", "public_news_rss") and target is None:
                rejected.append({"index": index, "request": raw_request, "reason": f"unknown_research_company:{target_id}"})
                continue
            key = self._job_signature(raw_request, target_id)
            if key in self._executed_cache:
                cached = self._executed_cache[key]
                ledger.append({**cached["ledger"], "status": "reused_from_research_cache", "request_index": index})
                for record in cached["evidence"]:
                    evidence.append(record)
                series.update(cached["series"])
                continue
            request = {**raw_request, "max_items": min(int(raw_request.get("max_items", self.config.max_items_per_request) or self.config.max_items_per_request), self.config.max_items_per_request)}
            metric_before = self.http.metrics()["totals"]
            try:
                if route == "sec_filing_search":
                    result = self._sec_filing_search(request, catalog, target, as_of)
                elif route == "sec_company_facts":
                    result = self._sec_company_facts(request, catalog, target, as_of)
                elif route == "sec_earnings_release":
                    result = self._sec_earnings_release(request, catalog, target, as_of)
                elif route == "fred_series":
                    result = self._fred_series(request, as_of)
                elif route == "public_news_rss":
                    result = self._public_news(request, catalog, target, as_of)
                else:
                    result = self._shared_conditions(request, as_of)
            except (ProviderError, ValidationError, OSError, ValueError, KeyError) as exc:
                result = {"evidence": [], "series": {}, "ledger": {"status": "error", "error": f"{type(exc).__name__}: {exc}"}, "source_urls": []}
            metric_after = self.http.metrics()["totals"]
            external_delta = metric_after["external_calls"] - metric_before["external_calls"]
            cache_hits_delta = metric_after["cache_hits"] - metric_before["cache_hits"]
            new_evidence = []
            for record in result.get("evidence", []):
                if record["evidence_id"] in seen_evidence or record["evidence_id"] in self.existing_evidence:
                    continue
                seen_evidence.add(record["evidence_id"])
                evidence.append(record)
                new_evidence.append(record)
            series.update(result.get("series", {}))
            ledger_entry = {
                "request_index": index,
                "request_id": raw_request.get("request_id"),
                "source_route": route,
                "company_id": target_id or raw_request.get("company_id"),
                "query_terms": raw_request.get("query_terms", []),
                "series_ids": raw_request.get("series_ids", []),
                "reason": raw_request.get("reason", ""),
                "expected_evidence": raw_request.get("expected_evidence", ""),
                **result.get("ledger", {}),
                "evidence_ids": [record["evidence_id"] for record in new_evidence],
                "external_calls": external_delta,
                "cache_hits": cache_hits_delta,
                "source_urls": sorted({sanitize_url(url) for url in result.get("source_urls", []) if url}),
            }
            joined = "\n".join(record["text"] for record in new_evidence)
            ledger_entry["grounding_snippet_preview"] = joined[:280]
            if not new_evidence:
                ledger_entry["status"] = ledger_entry.get("status") or "empty"
            ledger.append(ledger_entry)
            self._executed_cache[key] = {"ledger": ledger_entry, "evidence": new_evidence, "series": result.get("series", {})}
        after = self.http.metrics()["totals"]
        return {
            "evidence": evidence,
            "series": series,
            "ledger": ledger,
            "rejected_requests": rejected,
            "cache_reuse": {
                "http_requests": after["requests"] - before["requests"],
                "external_calls": after["external_calls"] - before["external_calls"],
                "cache_hits": after["cache_hits"] - before["cache_hits"],
                "deduplicated_requests": after["deduplicated_requests"] - before["deduplicated_requests"],
                "errors": after["errors"] - before["errors"],
                "estimated_cost_eur": after["estimated_cost_eur"] - before["estimated_cost_eur"],
            },
            "sources_retrieved": sorted({record["source_url"] for record in evidence if record.get("source_url")}),
            "as_of": as_of.isoformat().replace("+00:00", "Z"),
        }

    @staticmethod
    def _known_filings(target: dict, forms: tuple[str, ...], as_of: datetime) -> list:
        """Return already-resolved annual filings attached to the catalog target.

        Successor registrants can change CIK (for example, a new holding company files the
        interim reports while the last annual report remains under the predecessor CIK). The
        submissions feed for the new CIK then lacks the annual filing; the resolved annual
        filing metadata is supplied by the financial package so business-description, segment
        and accounting-note evidence is still acquired.
        """
        from ..data.sec import SecFiling  # pylint: disable=import-outside-toplevel

        rows = []
        for raw in target.get("known_filings") or []:
            if not isinstance(raw, dict):
                continue
            form = str(raw.get("form") or "")
            if form not in forms:
                continue
            try:
                filing_date = date.fromisoformat(str(raw.get("filing_date"))[:10])
                accepted_raw = str(raw.get("accepted_at") or raw.get("available_at") or raw.get("filing_date") or "")
                accepted_at = datetime.fromisoformat(accepted_raw)
                if accepted_at.tzinfo is None:
                    accepted_at = accepted_at.replace(tzinfo=UTC)
            except ValueError:
                continue
            if accepted_at > as_of:
                continue
            primary_document = str(raw.get("primary_document") or raw.get("document") or "")
            accession = str(raw.get("accession") or "")
            cik = str(raw.get("cik") or target.get("cik") or "")
            if not (cik and accession and primary_document) or not primary_document.lower().endswith((".htm", ".html", ".txt")):
                continue
            report_date = None
            if raw.get("report_date"):
                try:
                    report_date = date.fromisoformat(str(raw.get("report_date"))[:10])
                except ValueError:
                    report_date = None
            rows.append(
                SecFiling(
                    cik=cik,
                    accession=accession,
                    form=form,
                    filing_date=filing_date,
                    report_date=report_date,
                    accepted_at=accepted_at,
                    primary_document=primary_document,
                    items=str(raw.get("items") or ""),
                    is_xbrl=bool(raw.get("is_xbrl")),
                    source_url=str(raw.get("source_url") or ""),
                )
            )
        return rows

    def _latest_filings(
        self,
        cik: str,
        forms: tuple[str, ...],
        as_of: datetime,
        *,
        max_filings: int = 1,
        known_filings: list | None = None,
        diversify_forms: bool = False,
    ) -> tuple[list, dict]:
        sec = SecEdgarClient(self.http)
        payload, response = sec.fetch_submissions(cik)
        snapshot = SecCompanySnapshot({"cik": cik, "submissions": payload})
        filings = [
            filing
            for filing in snapshot.filings
            if filing.form in forms and filing.accepted_at <= as_of and filing.primary_document and filing.primary_document.lower().endswith((".htm", ".html", ".txt"))
        ]
        seen_accessions = {filing.accession for filing in filings}
        for filing in known_filings or []:
            if filing.accession not in seen_accessions:
                filings.append(filing)
                seen_accessions.add(filing.accession)
        form_priority = {"10-K": 0, "20-F": 0, "10-Q": 1, "8-K": 2, "6-K": 2}

        def sort_key(filing):
            # Prefer the requested highest-priority form class (annual first) before recency within that class.
            own_priority = form_priority.get(filing.form, 9)
            return (own_priority, -filing.accepted_at.timestamp(), -filing.filing_date.toordinal(), filing.accession)

        filings.sort(key=sort_key)
        if diversify_forms:
            # Guidance/interim requests need both the annual anchor and the latest filing of each
            # other form class (e.g. the most recent earnings release), rather than only the
            # highest-priority annual filing class.
            selected: list = []
            seen_classes: set[int] = set()
            for filing in filings:
                priority_class = form_priority.get(filing.form, 9)
                if priority_class in seen_classes:
                    continue
                seen_classes.add(priority_class)
                selected.append(filing)
                if len(selected) >= max_filings:
                    break
            filings = selected
        else:
            # When multiple forms are requested, keep only filings in the best available form class.
            if filings:
                best_priority = form_priority.get(filings[0].form, 9)
                filings = [filing for filing in filings if form_priority.get(filing.form, 9) == best_priority]
        return filings[:max_filings], {"submissions_cache_hit": response.from_cache, "submissions_url": response.url}

    def _sec_filing_search(self, request: dict, catalog: dict, target: dict, as_of: datetime) -> dict:  # pylint: disable=unused-argument
        terms = [str(term) for term in request.get("query_terms", []) if str(term).strip()][:10]
        forms = tuple(form for form in (request.get("forms") or ["10-K", "20-F"]) if form in ALLOWED_FILING_FORMS) or ("10-K", "20-F")
        max_items = int(request.get("max_items", 3))
        max_filings = max(1, min(3, int(request.get("max_filings", 1) or 1)))
        filings, meta = self._latest_filings(
            target["cik"],
            forms,
            as_of,
            max_filings=max_filings,
            known_filings=self._known_filings(target, forms, as_of),
            diversify_forms=bool(request.get("diversify_forms")),
        )
        evidence = []
        ledger_sources = [meta["submissions_url"]]
        cache_flags = [meta["submissions_cache_hit"]]
        skipped_filings: list[dict] = []
        bytes_fetched = 0
        for filing in filings:
            sec = SecEdgarClient(self.http)
            try:
                raw, response = sec.fetch_filing_document(filing.cik or target["cik"], filing.accession, filing.primary_document)
            except ProviderError as exc:
                ledger_sources.append(f"error:{exc}")
                continue
            if len(raw) > self.config.max_document_bytes:
                skipped_filings.append(
                    {
                        "form": filing.form,
                        "filing_date": filing.filing_date.isoformat(),
                        "accession": filing.accession,
                        "source_url": response.url,
                        "bytes": len(raw),
                        "max_document_bytes": self.config.max_document_bytes,
                        "reason": "exceeds_max_document_bytes",
                    }
                )
                ledger_sources.append(f"skipped_size:{filing.accession}:{len(raw)}")
                continue
            bytes_fetched += len(raw)
            cache_flags.append(response.from_cache)
            ledger_sources.append(response.url)
            text = _strip_html(raw)
            snippets = extract_snippets(text, terms, max_snippets=max_items, max_chars=self.config.max_snippet_chars)
            for snippet_index, snippet in enumerate(snippets):
                snippet_digest = _digest(f"{filing.accession}:{snippet['start']}:{snippet['text']}")
                evidence.append(
                    _evidence_record(
                        evidence_id=f"RES_SEC_{target.get('tickers', ['NA'])[0]}_{filing.form.replace('-', '')}_{filing.filing_date.isoformat()}_{snippet_index}_{snippet_digest[:8]}",
                        company_id=str(request.get("company_id") or target["name"]),
                        kind="filing_excerpt",
                        provider="SEC EDGAR",
                        publisher=f"SEC EDGAR / {target['name']}",
                        source_url=response.url,
                        locator=f"{filing.form} filed {filing.filing_date.isoformat()} accession {filing.accession} chars {snippet['start']}-{snippet['end']} matched {snippet['matched_terms']}",
                        available_at=filing.accepted_at.isoformat().replace("+00:00", "Z"),
                        retrieved_at=response.retrieved_at.isoformat().replace("+00:00", "Z"),
                        digest=response.sha256,
                        rights="SEC public filing; bounded excerpt; fair-access cache",
                        text=snippet["text"],
                        metadata={
                            "cik": target["cik"],
                            "form": filing.form,
                            "filing_date": filing.filing_date.isoformat(),
                            "accession": filing.accession,
                            "primary_document": filing.primary_document,
                            "matched_terms": snippet["matched_terms"],
                            "query_terms": terms,
                            "document_chars": len(text),
                            "cache_hit": response.from_cache,
                            "numeric_use_allowed": True,
                        },
                    )
                )
        status = "fulfilled" if evidence else ("limited_document_size" if skipped_filings else "empty")
        return {
            "evidence": evidence,
            "series": {},
            "source_urls": ledger_sources,
            "ledger": {
                "status": status,
                "route": "sec_filing_search",
                "company_id": request.get("company_id") or target["name"],
                "cik": target["cik"],
                "forms_requested": list(forms),
                "filings_considered": [f"{f.form}:{f.filing_date.isoformat()}:{f.accession}" for f in filings],
                "bytes_fetched": bytes_fetched,
                "cache_flags": cache_flags,
                "snippet_count": len(evidence),
                "skipped_filings": skipped_filings,
            },
        }

    def _sec_company_facts(self, request: dict, catalog: dict, target: dict, as_of: datetime) -> dict:
        target_id = request.get("peer_company_id") or request.get("company_id") or ""
        entity = catalog.get("companies", {}).get(str(target_id)) or target
        if entity is None:
            raise ValidationError(f"unknown company facts target: {target_id}")
        metrics_requested = [str(metric) for metric in (request.get("metrics") or ["revenue", "operating_income", "net_income", "capex"]) if str(metric) in ALLOWED_FACT_METRICS]
        forms = tuple(form for form in (request.get("forms") or ("10-K", "20-F", "10-Q")) if form in ALLOWED_FILING_FORMS)
        sec = SecEdgarClient(self.http)
        facts_payload, response = sec.fetch_companyfacts(entity["cik"])
        snapshot = SecCompanySnapshot({"cik": entity["cik"], "submissions": {}, "companyfacts": facts_payload})
        evidence = []
        for metric in metrics_requested:
            candidates = [fact for fact in snapshot.facts if fact.metric == metric and fact.available_at <= as_of and fact.form in forms and fact.period_end <= as_of.date()]
            if not candidates:
                continue
            latest = max(candidates, key=lambda fact: (fact.period_end, fact.available_at, fact.accession))
            text = (
                f"{entity['name']} {latest.form} period ending {latest.period_end.isoformat()} reported {metric} "
                f"{latest.value:,.3f} {latest.standard_unit} (original tag {latest.original_tag}; filed {latest.filed_date.isoformat()})."
            )
            digest = _digest(f"{entity['cik']}:{metric}:{latest.accession}:{latest.period_end}:{latest.value}")
            evidence.append(
                _evidence_record(
                    evidence_id=f"RES_FACT_{target_id.upper()}_{metric}_{latest.period_end.isoformat()}_{digest[:8]}",
                    company_id=str(target_id),
                    kind="sec_company_fact",
                    provider="SEC EDGAR",
                    publisher=f"SEC EDGAR / {entity['name']}",
                    source_url=latest.source_url,
                    locator=f"companyfacts {metric} form {latest.form} accession {latest.accession} period {latest.period_end.isoformat()}",
                    available_at=latest.available_at.isoformat().replace("+00:00", "Z"),
                    retrieved_at=response.retrieved_at.isoformat().replace("+00:00", "Z"),
                    digest=response.sha256,
                    rights="SEC XBRL company facts; bounded normalized fact excerpt",
                    text=text,
                    metadata={
                        "cik": entity["cik"],
                        "metric": metric,
                        "value": latest.value,
                        "unit": latest.standard_unit,
                        "original_tag": latest.original_tag,
                        "form": latest.form,
                        "period_end": latest.period_end.isoformat(),
                        "accession": latest.accession,
                        "cache_hit": response.from_cache,
                        "numeric_use_allowed": True,
                    },
                )
            )
        return {
            "evidence": evidence,
            "series": {},
            "source_urls": [response.url],
            "ledger": {
                "status": "fulfilled" if evidence else "empty",
                "route": "sec_company_facts",
                "target_company_id": str(target_id),
                "cik": entity["cik"],
                "metrics_requested": metrics_requested,
                "facts_returned": len(evidence),
                "cache_flag": response.from_cache,
            },
        }

    def _sec_earnings_release(self, request: dict, _catalog: dict, target: dict, as_of: datetime) -> dict:
        terms = [str(term) for term in request.get("query_terms", []) if str(term).strip()][:10]
        max_items = int(request.get("max_items", 2))
        sec = SecEdgarClient(self.http)
        payload, submissions_response = sec.fetch_submissions(target["cik"])
        snapshot = SecCompanySnapshot({"cik": target["cik"], "submissions": payload})
        filings = [filing for filing in snapshot.filings if filing.form == "8-K" and filing.accepted_at <= as_of and "2.02" in (filing.items or "")]
        filings.sort(key=lambda filing: (filing.filing_date, filing.accepted_at, filing.accession), reverse=True)
        evidence = []
        sources = [submissions_response.url]
        cache_flags = [submissions_response.from_cache]
        if not filings:
            return {"evidence": [], "series": {}, "source_urls": sources, "ledger": {"status": "empty", "route": "sec_earnings_release", "reason": "no_8k_item_2_02_filing_before_as_of"}}
        filing = filings[0]
        accession_nodash = filing.accession.replace("-", "")
        index_url = f"https://www.sec.gov/Archives/edgar/data/{int(target['cik'])}/{accession_nodash}/index.json"
        index_response = self.http.get(index_url)
        sources.append(index_response.url)
        cache_flags.append(index_response.from_cache)
        if index_response.status != 200:
            return {"evidence": [], "series": {}, "source_urls": sources, "ledger": {"status": "partial", "route": "sec_earnings_release", "reason": f"filing index HTTP {index_response.status}"}}
        items = index_response.json().get("directory", {}).get("item", [])
        html_candidates = [
            item
            for item in items
            if str(item.get("name", "")).lower().endswith((".htm", ".html"))
            and not re.match(r"^r\d+\.htm$", str(item.get("name", "")), re.IGNORECASE)
            and str(item.get("name", "")) != filing.primary_document
        ]
        preferred = [item for item in html_candidates if re.search(r"(ex-?99|exhibit99|ex99|99\.?1)", str(item.get("name", "")), re.IGNORECASE)]
        if not preferred:
            preferred = sorted(html_candidates, key=lambda item: int(item.get("size") or 0), reverse=True)[:1]
        exhibits = [item["name"] for item in preferred]
        if not exhibits:
            return {"evidence": [], "series": {}, "source_urls": sources, "ledger": {"status": "empty", "route": "sec_earnings_release", "reason": "no_exhibit_document"}}
        asset_url = f"https://www.sec.gov/Archives/edgar/data/{int(target['cik'])}/{accession_nodash}/{exhibits[0]}"
        raw_response = self.http.get(asset_url)
        sources.append(raw_response.url)
        cache_flags.append(raw_response.from_cache)
        if raw_response.status != 200:
            return {"evidence": [], "series": {}, "source_urls": sources, "ledger": {"status": "partial", "route": "sec_earnings_release", "reason": f"exhibit HTTP {raw_response.status}"}}
        text = _strip_html(raw_response.body)
        snippets = extract_snippets(text, terms, max_snippets=max_items, max_chars=self.config.max_snippet_chars)
        for snippet_index, snippet in enumerate(snippets):
            digest = _digest(f"{filing.accession}:{exhibits[0]}:{snippet['start']}:{snippet['text']}")
            evidence.append(
                _evidence_record(
                    evidence_id=f"RES_8K_{target.get('tickers', ['NA'])[0]}_{filing.filing_date.isoformat()}_{snippet_index}_{digest[:8]}",
                    company_id=str(request.get("company_id") or target["name"]),
                    kind="earnings_release_excerpt",
                    provider="SEC EDGAR",
                    publisher=f"SEC EDGAR / {target['name']} 8-K exhibit",
                    source_url=raw_response.url,
                    locator=f"8-K {filing.filing_date.isoformat()} accession {filing.accession} exhibit {exhibits[0]} chars {snippet['start']}-{snippet['end']}",
                    available_at=filing.accepted_at.isoformat().replace("+00:00", "Z"),
                    retrieved_at=raw_response.retrieved_at.isoformat().replace("+00:00", "Z"),
                    digest=raw_response.sha256,
                    rights="SEC public filing exhibit; bounded excerpt",
                    text=snippet["text"],
                    metadata={
                        "cik": target["cik"],
                        "form": "8-K",
                        "items": filing.items,
                        "accession": filing.accession,
                        "exhibit": exhibits[0],
                        "matched_terms": snippet["matched_terms"],
                        "cache_hit": raw_response.from_cache,
                        "numeric_use_allowed": True,
                    },
                )
            )
        return {
            "evidence": evidence,
            "series": {},
            "source_urls": sources,
            "ledger": {
                "status": "fulfilled" if evidence else "empty",
                "route": "sec_earnings_release",
                "company_id": request.get("company_id") or target["name"],
                "filing": f"8-K:{filing.filing_date.isoformat()}:{filing.accession}",
                "exhibit": exhibits[0],
                "snippet_count": len(evidence),
                "cache_flags": cache_flags,
            },
        }

    def _fred_series(self, request: dict, as_of: datetime) -> dict:
        series_ids = [str(value).upper() for value in request.get("series_ids", []) if re.fullmatch(r"[A-Z0-9_]{1,24}", str(value).upper())][:4]
        if not series_ids:
            raise ValidationError("fred_series request requires valid series_ids")
        client = FredClient(self.http, self.fred_api_key)
        evidence = []
        series = {}
        sources = []
        cache_hits = 0
        invalid_series: list[dict] = []
        obs_start = str(request.get("observation_start") or FROM)
        obs_end = str(request.get("observation_end") or as_of.date().isoformat())
        for series_id in series_ids:
            try:
                meta, meta_meta = client.series_metadata(series_id)
                obs_payload, obs_meta = client.observations(
                    series_id,
                    observation_start=obs_start,
                    observation_end=obs_end,
                    realtime_start=as_of.date().isoformat(),
                    realtime_end=as_of.date().isoformat(),
                    limit=self.config.max_series_points,
                )
            except (ProviderError, ValidationError, ValueError, KeyError) as exc:
                invalid_series.append({"series_id": series_id, "error": f"{type(exc).__name__}: {exc}"})
                continue
            rows = obs_payload.get("observations", [])
            sources.extend([meta_meta.get("source_url", ""), obs_meta.get("source_url", "")])
            cache_hits += int(bool(meta_meta.get("http_status") and self.http.metrics().get("providers", {}).get("fred", {}).get("cache_hits", 0)))
            series[series_id] = {
                "series_id": series_id,
                "metadata": meta,
                "observations": rows,
                "provenance": {
                    "provider": "FRED",
                    "source_url": sanitize_url(obs_meta.get("source_url", "")),
                    "retrieved_at": obs_meta.get("retrieved_at"),
                    "sha256": obs_meta.get("sha256"),
                    "realtime_start": as_of.date().isoformat(),
                    "realtime_end": as_of.date().isoformat(),
                    "rights": "FRED/ALFRED public terms; internal research use",
                },
                "evidence_id": f"RES_FRED_{series_id}_{(obs_meta.get('sha256') or '')[:8]}",
                "available_at": as_of.isoformat().replace("+00:00", "Z"),
            }
            summary = (
                f"FRED series {series_id}: {meta.get('title') or series_id}; units={meta.get('units')}; frequency={meta.get('frequency')}; "
                f"observations={len(rows)} from {rows[0]['date'] if rows else 'n/a'} to {rows[-1]['date'] if rows else 'n/a'}; "
                f"latest={rows[-1]['value'] if rows else 'n/a'}; vintage={as_of.date().isoformat()}; "
                f"notes={str(meta.get('notes') or '')[:240]}"
            )
            evidence.append(
                _evidence_record(
                    evidence_id=series[series_id]["evidence_id"],
                    company_id="global",
                    kind="fred_series",
                    provider="FRED",
                    publisher="Federal Reserve Bank of St. Louis (FRED)",
                    source_url=obs_meta.get("source_url", ""),
                    locator=f"FRED series {series_id} observations {obs_start}..{obs_end} vintage {as_of.date().isoformat()}",
                    available_at=as_of.isoformat().replace("+00:00", "Z"),
                    retrieved_at=str(obs_meta.get("retrieved_at") or as_of.isoformat()),
                    digest=str(obs_meta.get("sha256") or ""),
                    rights="FRED/ALFRED public API terms; cached observations; internal research use",
                    text=summary,
                    metadata={
                        "series_id": series_id,
                        "units": meta.get("units"),
                        "frequency": meta.get("frequency"),
                        "observation_count": len(rows),
                        "observation_start": rows[0]["date"] if rows else None,
                        "observation_end": rows[-1]["date"] if rows else None,
                        "numeric_use_allowed": True,
                        "vintage": as_of.date().isoformat(),
                    },
                )
            )
        return {
            "evidence": evidence,
            "series": series,
            "source_urls": sources,
            "ledger": {
                "status": "fulfilled" if evidence else "empty",
                "route": "fred_series",
                "series_ids": series_ids,
                "invalid_series": invalid_series,
                "observations_returned": {sid: len(entry["observations"]) for sid, entry in series.items()},
                "vintage_rule": "realtime_start=realtime_end=as_of_date; observation_end<=as_of; no future observations",
            },
        }

    def _public_news(self, request: dict, catalog: dict, target: dict, as_of: datetime) -> dict:  # pylint: disable=unused-argument
        del catalog
        terms = [str(term).strip() for term in request.get("query_terms", []) if str(term).strip()][:5]
        query = " ".join([target["name"], *terms]) if terms else target["name"]
        url = f"{NEWS_QUERY_BASE}?" + urllib.parse.urlencode({"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"})
        response = self.http.get(url, provider="news_rss")
        if response.status != 200:
            return {"evidence": [], "series": {}, "source_urls": [url], "ledger": {"status": "error", "route": "public_news_rss", "error": f"HTTP {response.status}"}}
        evidence = []
        try:
            root = ET.fromstring(response.body)
            items = root.findall(".//item")
        except ET.ParseError as exc:
            return {"evidence": [], "series": {}, "source_urls": [response.url], "ledger": {"status": "error", "route": "public_news_rss", "error": f"xml parse: {exc}"}}
        for item in items[: self.config.max_news_items]:
            title = re.sub(r"\s+", " ", item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            published = (item.findtext("pubDate") or "").strip()
            summary = re.sub(r"<[^>]+>", " ", item.findtext("description") or "")
            summary = re.sub(r"\s+", " ", summary).strip()[: self.config.max_snippet_chars]
            if not title:
                continue
            digest = _digest(f"{title}:{link}")
            evidence.append(
                _evidence_record(
                    evidence_id=f"RES_NEWS_{target.get('tickers', ['NA'])[0]}_{digest[:10]}",
                    company_id=str(request.get("company_id") or target["name"]),
                    kind="news_headline",
                    provider="Public RSS (Google News)",
                    publisher=(item.findtext("source") or "news publisher"),
                    source_url=link or response.url,
                    locator=f"RSS query {query!r} published {published}",
                    available_at=as_of.isoformat().replace("+00:00", "Z"),
                    retrieved_at=response.retrieved_at.isoformat().replace("+00:00", "Z"),
                    digest=response.sha256,
                    rights="Public RSS headline/snippet metadata only; publisher link retained; no article body copied; not used as sole quantitative evidence",
                    text=f"{title}. {summary}"[: self.config.max_snippet_chars],
                    metadata={"published": published, "query": query, "numeric_use_allowed": False, "cache_hit": response.from_cache},
                )
            )
        return {
            "evidence": evidence,
            "series": {},
            "source_urls": [response.url],
            "ledger": {
                "status": "fulfilled" if evidence else "empty",
                "route": "public_news_rss",
                "company_id": request.get("company_id") or target["name"],
                "query": query,
                "items_returned": len(evidence),
                "cache_flag": response.from_cache,
                "usage_constraint": "context only; numeric claims require filing/statistical corroboration",
            },
        }

    def _shared_conditions(self, request: dict, as_of: datetime) -> dict:
        del as_of
        terms = [str(term).lower() for term in request.get("query_terms", []) if str(term).strip()]
        conditions = self.conditions_report
        if not conditions:
            return {"evidence": [], "series": {}, "source_urls": [], "ledger": {"status": "empty", "route": "shared_conditions", "reason": "conditions_report_not_supplied"}}
        evidence = []
        # Event-duration source rows and scenario paths are structured Milestone 3 public regulatory/macro evidence.
        event = conditions.get("event_duration", {})
        event_text = (
            f"{event.get('name', 'event')} jurisdiction={event.get('jurisdiction')} product_scope={event.get('product_scope')} "
            f"event_start={event.get('event_start_date')} duration_model={json.dumps(event.get('duration_model', {}))} status={event.get('status')}"
        )
        term_tokens = {token for term in terms for token in re.findall(r"[a-z0-9_]+", term) if len(token) >= 3}
        if not terms or any(token in event_text.lower() for token in term_tokens) or any(term in event_text.lower() for term in terms):
            raw_sources = event.get("sources", [])
            source_entries: list[dict] = []
            if isinstance(raw_sources, dict):
                nested = raw_sources.get("sources", raw_sources)
                if isinstance(nested, dict):
                    source_entries = [item for item in nested.values() if isinstance(item, dict)]
                elif isinstance(nested, list):
                    source_entries = [item for item in nested if isinstance(item, dict)]
            elif isinstance(raw_sources, list):
                source_entries = [item for item in raw_sources if isinstance(item, dict)]
            source_url = source_entries[0].get("url", "") if source_entries else ""
            sources = source_entries
            digest = _digest(event_text)
            evidence.append(
                _evidence_record(
                    evidence_id=f"RES_COND_EVENT_{event.get('event_id', 'event')!s}_{digest[:8]}",
                    company_id="global",
                    kind="shared_condition_event",
                    provider="Milestone 3 shared conditions",
                    publisher="Federal Register / public conditions",
                    source_url=source_url or "fixtures/real/conditions",
                    locator=f"event_duration {event.get('event_id')} sources {len(sources)}",
                    available_at=conditions.get("as_of", ""),
                    retrieved_at=conditions.get("as_of", ""),
                    digest=digest,
                    rights="Milestone 3 public source terms; reused from cache/fixture",
                    text=event_text[: self.config.max_snippet_chars],
                    metadata={"event_id": event.get("event_id"), "numeric_use_allowed": True, "reused": True},
                    external=False,
                )
            )
        macro = conditions.get("structured_inputs", {})
        for condition_id, value in sorted(macro.get("condition_ids", {}).items()):
            if terms and not (any(term in condition_id.lower() for term in terms) or any(token in condition_id.lower() for token in term_tokens)):
                continue
            text = f"Shared Milestone 3 condition {condition_id} = {value} as of {conditions.get('as_of')}; source public macro/central bank series."
            digest = _digest(text)
            evidence.append(
                _evidence_record(
                    evidence_id=f"RES_COND_{condition_id.replace('.', '_').upper()}_{digest[:8]}",
                    company_id="global",
                    kind="shared_condition",
                    provider="Milestone 3 shared conditions",
                    publisher="Public macro/regulatory sources",
                    source_url="fixtures/real/conditions",
                    locator=f"structured_inputs.condition_ids.{condition_id}",
                    available_at=conditions.get("as_of", ""),
                    retrieved_at=conditions.get("as_of", ""),
                    digest=digest,
                    rights="Milestone 3 public source terms; reused from cache/fixture",
                    text=text,
                    metadata={"condition_id": condition_id, "value": value, "numeric_use_allowed": True, "reused": True},
                    external=False,
                )
            )
        return {
            "evidence": evidence,
            "series": {},
            "source_urls": [],
            "ledger": {
                "status": "fulfilled" if evidence else "empty",
                "route": "shared_conditions",
                "reused_conditions": len(evidence),
                "cache_flag": True,
            },
        }
