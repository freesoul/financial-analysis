"""Milestone 7.2F — free official acquisition for non-SEC EU/UK issuers (ESEF + GLEIF).

US/ADR issuers are covered by SEC (10-K/20-F/40-F). The remaining non-SEC issuers (e.g. BNP
Paribas, Rolls-Royce, ASML's EU line) publish **IFRS annual reports through ESEF**, the EU/UK
mandate for machine-readable Inline-XBRL. `filings.xbrl.org` hosts free `xbrl-json` exports of every
ESEF filing. This module:

1. resolves the issuer's **LEI** via the free GLEIF API (authoritative legal-entity identity);
2. lists the entity's ESEF filings via `filings.xbrl.org` (free, no key) and selects the latest
   annual period at/before the as-of date;
3. fetches the `xbrl-json` and parses it with the existing :func:`invest.statements.esef.parse_esef_xbrl_json`;
4. returns a partial, evidence-grounded statements package with explicit coverage gaps when some
   fields are absent (never fabricated).

It is jurisdiction-reusable (any LEI/ESEF filer), not company-specific, and deterministic. Where no
structured ESEF filing exists (e.g. Rheinmetall), it reports `unavailable` with the reason so the
caller can fall back to direct-report acquisition.
"""
# pylint: disable=missing-function-docstring, too-many-arguments, too-many-positional-arguments, too-many-locals, line-too-long

from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import urljoin

GLEIF_API = "https://api.gleif.org/api/v1/lei-records"
ESEF_API = "https://filings.xbrl.org/api"
ESEF_ROOT = "https://filings.xbrl.org"


def _now(as_of=None) -> datetime:
    return as_of or datetime.now(UTC)


class EsefDiscoveryClient:
    """Resolve LEIs (GLEIF) and list/parse ESEF filings (filings.xbrl.org) with bounded retries."""

    def __init__(self, http):
        self.http = http

    def _get_json(self, url: str, *, retries: int = 3) -> dict:
        headers = {"Accept": "application/vnd.api+json, application/json"}
        last_exc = None
        for _attempt in range(retries):
            try:
                response = self.http.get(url, headers=headers)
            except Exception as exc:  # pylint: disable=broad-except
                last_exc = exc
                continue
            if response.status == 200:
                return response.json()
            if response.status in (429, 500, 502, 503, 504):
                last_exc = RuntimeError(f"HTTP {response.status}")
                continue
            self.http.raise_for_status(response)
            return {}
        if last_exc is not None:
            raise last_exc
        return {}

    def resolve_lei(self, legal_name: str, *, country: str | None = None) -> dict | None:
        """Resolve an issuer's LEI by legal name (GLEIF), preferring an exact legal-name match."""
        if not legal_name:
            return None
        params = {"filter[entity.legalName]": legal_name, "page[size]": "25"}
        if country:
            params["filter[entity.legalAddress.country]"] = country
        url = GLEIF_API + "?" + "&".join(f"{_q(k)}={_q(v)}" for k, v in params.items())
        payload = self._get_json(url)
        records = payload.get("data") or []
        if not records:
            return None
        target = _normalise(legal_name)

        def _rank(record: dict) -> tuple[int, int]:
            entity = record.get("attributes", {}).get("entity", {})
            name = _normalise(entity.get("legalName", {}).get("name"))
            exact = 0 if name == target else 1
            # Prefer the parent form ("ag"/"plc"/"se") and the requested country.
            form_bonus = 0 if name.endswith((" ag", " plc", " se", " nv", " spa", " sa")) and not any(w in name for w in (" gmbh", " holding", " finance", " automotive")) else 1
            country_bonus = 0 if not country or entity.get("legalAddress", {}).get("country") == country else 1
            return (exact, form_bonus + country_bonus)

        best = min(records, key=_rank)
        entity = best.get("attributes", {}).get("entity", {})
        return {
            "lei": best.get("attributes", {}).get("lei"),
            "legal_name": entity.get("legalName", {}).get("name"),
            "country": entity.get("legalAddress", {}).get("country"),
            "source": "gleif",
        }

    def list_filings(self, lei: str, *, as_of: datetime | None = None, annual_only: bool = True) -> list[dict]:
        """List an entity's ESEF filings, newest period first, at/before the as-of date."""
        params = {"filter[entity.identifier]": lei, "page[size]": "50", "sort": "-period_end"}
        url = ESEF_API + "/filings?" + "&".join(f"{_q(k)}={_q(v)}" for k, v in params.items())
        payload = self._get_json(url)
        cutoff = _now(as_of).date()
        rows = []
        for filing in payload.get("data") or []:
            attrs = filing.get("attributes") or {}
            period_end = attrs.get("period_end")
            if not period_end:
                continue
            try:
                period_date = datetime.fromisoformat(period_end).date()
            except ValueError:
                continue
            if period_date > cutoff:
                continue
            if annual_only and not str(period_end).endswith("-12-31"):
                continue
            json_url = attrs.get("json_url")
            rows.append(
                {
                    "period_end": period_end,
                    "country": attrs.get("country"),
                    "json_url": urljoin(ESEF_ROOT, json_url) if json_url else None,
                    "report_url": urljoin(ESEF_ROOT, attrs.get("report_url")) if attrs.get("report_url") else None,
                    "fxo_id": attrs.get("fxo_id"),
                    "error_count": attrs.get("error_count"),
                }
            )
        return rows

    def latest_filing(self, lei: str, *, as_of: datetime | None = None) -> dict | None:
        filings = self.list_filings(lei, as_of=as_of)
        return filings[0] if filings else None


def acquire_esef_statements(*, legal_name: str, country: str | None = None, as_of: datetime | None = None, http, cache_root=None) -> dict:
    """Acquire ESEF (IFRS) statements for a non-SEC EU/UK issuer, with explicit coverage gaps.

    Returns ``{source, lei, filing, statements, gaps, coverage, error}``. When no ESEF filing exists
    (or resolving the LEI/filing fails), returns ``source=None`` and a reason — never fabricated data.
    """
    try:
        from ..statements.esef import parse_esef_xbrl_json
    except Exception as exc:  # pylint: disable=broad-except
        return {"source": None, "error": f"ESEF parser unavailable: {exc}"}
    client = EsefDiscoveryClient(http)
    try:
        lei_info = client.resolve_lei(legal_name, country=country)
    except Exception as exc:  # pylint: disable=broad-except
        return {"source": None, "error": f"LEI resolution failed: {type(exc).__name__}"}
    if not lei_info or not lei_info.get("lei"):
        return {"source": None, "error": f"no LEI found for {legal_name!r}"}
    try:
        filing = client.latest_filing(lei_info["lei"], as_of=as_of)
    except Exception as exc:  # pylint: disable=broad-except
        return {"source": None, "lei": lei_info, "error": f"ESEF filing listing failed: {type(exc).__name__}"}
    if not filing or not filing.get("json_url"):
        return {"source": None, "lei": lei_info, "error": "no annual ESEF filing available (direct-report route required)"}
    try:
        document = client._get_json(filing["json_url"])  # pylint: disable=protected-access
    except Exception as exc:  # pylint: disable=broad-except
        return {"source": None, "lei": lei_info, "filing": filing, "error": f"ESEF json fetch failed: {type(exc).__name__}"}
    metadata = {
        "source_url": filing["json_url"],
        "retrieved_at": _now(as_of).isoformat().replace("+00:00", "Z"),
        "validation_error_count": filing.get("error_count"),
    }
    parsed = parse_esef_xbrl_json(document, metadata=metadata, source_id=f"esef:{lei_info['lei']}", entity_name=lei_info.get("legal_name"), report_url=filing.get("report_url"))
    facts = parsed.get("facts") or []
    coverage = sorted({getattr(fact, "metric", None) or (fact.get("metric") if isinstance(fact, dict) else None) for fact in facts} - {None})
    core = {"revenue", "profit_loss", "assets", "equity_parent", "operating_cash_flow"}
    gaps = sorted(core - set(coverage))
    return {
        "source": "esef_ifrs",
        "lei": lei_info,
        "filing": filing,
        "statements": parsed,
        "period_end": filing.get("period_end"),
        "coverage": coverage,
        "gaps": gaps,
        "partial": bool(gaps),
    }


def _normalise(name: str | None) -> str:
    import re

    raw = re.sub(r"[^a-z0-9 ]+", " ", str(name or "").lower())
    return " ".join(raw.split())


def _q(value: str) -> str:
    from urllib.parse import quote

    return quote(str(value), safe="")


__all__ = ["EsefDiscoveryClient", "acquire_esef_statements"]
