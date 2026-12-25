"""Milestone 7.5.3 WP6/WP7 audit: lightweight guidance-only acquisition and interpretation coverage."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from invest.analysis.guidance import build_structured_guidance  # noqa: E402
from invest.dev.offline import offline_http  # noqa: E402
from invest.redflags.promise_ledger import acquire_guidance_evidence, acquire_guidance_url  # noqa: E402

ISSUERS = {
    "NFLX": {"cik": "1065280", "doc": "docs/audit/m7_2g1_nflx_deep.json", "currency": "USD"},
    "ADBE": {"cik": "796343", "doc": "docs/audit/m7_3_6_1_regression_ADBE.json", "currency": "USD"},
    "ASML": {"cik": "937966", "doc": "docs/audit/m7_3_6_1_regression_ASML.json", "currency": "EUR"},
    "SAP": {"cik": "1000184", "doc": ".cache/invest/dev/m736_groupA/sap_quick.json", "currency": "EUR"},
    "XOM": {"cik": "2115436", "doc": ".cache/invest/dev/m736_groupA/xom_quick.json", "currency": "USD"},
    "DAL": {"cik": "27904", "doc": ".cache/invest/dev/m736_groupA/dal_quick.json", "currency": "USD"},
    "JPM": {"cik": "19617", "doc": ".cache/invest/dev/m736_groupA/jpm_quick.json", "currency": "USD"},
    "O": {"cik": "726728", "doc": None, "currency": "USD"},
}

TARGETED_DOCUMENTS = {
    "XOM": [
        (
            "https://investor.exxonmobil.com/company-information/press-releases/detail/1218/exxonmobil-provides-2027-guidance-and-reaffirms-2030-plans",
            "2026-12-01",
        )
    ],
    "JPM": [
        (
            "https://www.sec.gov/Archives/edgar/data/19617/000162828026065616/a3q26_earningsxpresentat.htm",
            "2026-10-13",
        )
    ],
}


def _load_doc(rel: str | None) -> dict:
    if not rel:
        return {}
    raw = json.loads((ROOT / rel).read_text(encoding="utf-8"))
    return raw["results"][0] if isinstance(raw.get("results"), list) and raw["results"] else raw


def main() -> int:
    rows = []
    for ticker, meta in ISSUERS.items():
        doc = _load_doc(meta["doc"])
        fp = doc.get("financial_package") or {}
        cache_dir = ROOT / ".cache" / "invest" / "analyze" / ticker.lower()
        http = offline_http(cache_dir)
        as_of = "2026-12-25"
        acquired = acquire_guidance_evidence(
            meta["cik"],
            http_client=http,
            as_of=as_of,
            max_releases=20,
            max_documents=50,
            company_id=ticker.lower(),
            metrics_series={},
            currency=meta["currency"],
        )
        disclosures = list(acquired.get("disclosures") or [])
        evidence = list(acquired.get("evidence") or [])
        targeted_limits = []
        for url, published in TARGETED_DOCUMENTS.get(ticker, []):
            extra = acquire_guidance_url(url, http=http, published=published, as_of=as_of, company_id=ticker.lower())
            disclosures.extend(extra.get("disclosures") or [])
            evidence.extend(extra.get("evidence") or [])
            targeted_limits.extend(extra.get("limitations") or [])
        guidance = build_structured_guidance(
            {"evidence": evidence, "financial_package": fp},
            as_of=as_of,
            currency=fp.get("reporting_currency") or meta["currency"],
            subject_id=ticker.lower(),
        )
        commitments = guidance.get("commitments") or []
        forward = [c for c in commitments if str(c.get("status") or "") not in {"realised", "superseded"}]
        rows.append(
            {
                "ticker": ticker,
                "acquisition_mode": "offline cache from SEC EDGAR 8-K/6-K/earnings-release documents" + (" + targeted issuer/presentation URLs" if TARGETED_DOCUMENTS.get(ticker) else ""),
                "sec_diagnostics": acquired.get("diagnostics"),
                "sec_limitations": acquired.get("limitations") or [],
                "targeted_document_limitations": targeted_limits,
                "disclosure_count": len(disclosures),
                "disclosure_dates": sorted({str(d.get("published")) for d in disclosures if d.get("published")}),
                "disclosure_sources": sorted({str(d.get("source_url")) for d in disclosures if d.get("source_url")})[:8],
                "commitment_count": len(commitments),
                "forward_commitment_count": len(forward),
                "metrics": sorted({str(c.get("metric")) for c in commitments}),
                "historical_evaluated": (guidance.get("historical_accuracy") or {}).get("evaluated"),
                "historical_hits": (guidance.get("historical_accuracy") or {}).get("hits"),
                "credibility": guidance.get("credibility"),
                "limitations": guidance.get("limitations") or [],
                "sample_commitments": [
                    {
                        "metric": c.get("metric"),
                        "period": c.get("period"),
                        "low": c.get("low"),
                        "high": c.get("high"),
                        "original_low": c.get("original_low"),
                        "original_high": c.get("original_high"),
                        "unit": c.get("unit"),
                        "currency": c.get("currency"),
                        "basis": c.get("basis"),
                        "accounting_basis": c.get("accounting_basis"),
                        "revision_cue": c.get("revision_cue"),
                        "source_excerpt": (c.get("source_excerpt") or "")[:180],
                    }
                    for c in commitments
                ],
            }
        )
    payload = {
        "schema": "m7_5_3_guidance_acquisition_v1",
        "execution_mode": "ACQUIRE+RECOMPUTE (offline replay of previously acquired public documents; 0 AI)",
        "ai_calls": 0,
        "ai_cost_eur": 0.0,
        "issuers": rows,
        "summary": {
            "issuers": len(rows),
            "with_guidance_documents": sum(1 for r in rows if r["disclosure_count"] > 0),
            "with_commitments": sum(1 for r in rows if r["commitment_count"] > 0),
            "total_commitments": sum(r["commitment_count"] for r in rows),
            "total_disclosures": sum(r["disclosure_count"] for r in rows),
        },
    }
    (ROOT / "docs/audit/m7_5_3_guidance_acquisition.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload["summary"], indent=2))
    for r in rows:
        print(r["ticker"], r["disclosure_count"], r["commitment_count"], r["metrics"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
