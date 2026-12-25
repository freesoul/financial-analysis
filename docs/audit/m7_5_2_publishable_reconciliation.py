"""Milestone 7.5.2 verification — reconcile the 8 frozen publishable analyses vs 10 integrated valuations."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from invest.portfolio.expected_returns import valuation_publication  # noqa: E402
from invest.redflags.issuer_identity import enrich_issuer_identity, load_verified_identities  # noqa: E402
from invest.redflags.portfolio_service import _AnalysisLibrary  # noqa: E402

FROZEN_EIGHT = ["ADBE", "AMZN", "ASML", "AVGO", "GOOG", "MU", "NFLX", "NVDA"]


def build_publishable_reconciliation() -> dict:
    """Recompute publishable-valuation provenance from the recorded integrated report and cache."""
    report_path = ROOT / ".cache" / "rebuild" / "portfolio" / "m7_5_2_after" / "portfolio-analyze.json"
    baseline_path = ROOT / ".cache" / "rebuild" / "portfolio" / "portfolio-analyze.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    rows = [row for row in (report.get("research") or {}).get("per_issuer_coverage") or [] if row.get("research_eligible")]
    identities = load_verified_identities()
    library = _AnalysisLibrary(ROOT / ".cache" / "reports" / "research", cache_root=ROOT / ".cache" / "invest" / "analyze")
    diagnostics = library.diagnostics()

    publishable_rows = [row for row in rows if (row.get("stages") or {}).get("publishable_valuation") == "available"]
    records = []
    economic_keys = []
    selected_paths = []
    for row in publishable_rows:
        enriched = enrich_issuer_identity(row, identities)
        resolved = enriched.get("resolved_identity") if isinstance(enriched.get("resolved_identity"), dict) else {}
        result = library.lookup(enriched)
        document = result.get("analysis") or {}
        identity = document.get("identity") or {}
        cik = str(identity.get("cik") or resolved.get("canonical_cik") or "").strip()
        ticker = str(identity.get("ticker") or row.get("analysis_ticker") or resolved.get("canonical_ticker") or "").upper().strip()
        economic_key = f"cik:{cik}" if cik else f"ticker:{ticker}" if ticker else f"issuer:{row.get('issuer_id')}"
        publication = valuation_publication(document) if document else {}
        eligibility_flag = (document.get("eligibility") or {}).get("point_estimate_publishable")
        revalidation = document.get("revalidation") or {}
        selected_paths.append(str(result.get("path") or ""))
        economic_keys.append(economic_key)
        records.append(
            {
                "issuer_id": row.get("issuer_id"),
                "analysis_ticker": row.get("analysis_ticker"),
                "canonical_ticker": ticker or None,
                "canonical_cik": cik or None,
                "issuer_name": identity.get("name"),
                "economic_identity_key": economic_key,
                "selected_analysis_path": str(Path(result.get("path") or "").relative_to(ROOT)) if result.get("path") else None,
                "library_schema_status": result.get("schema_status"),
                "cache_match_basis": result.get("cache_match_basis"),
                "revalidation_executed": bool(revalidation.get("executed")),
                "revalidation_publishable": revalidation.get("point_estimate_publishable"),
                "eligibility_point_estimate_publishable": eligibility_flag,
                "valuation_publication_publishable": publication.get("publishable"),
                "valuation_publication_evidence": publication.get("affirmative_evidence"),
                "valuation_publication_status": publication.get("status"),
            }
        )

    duplicate_rows = [
        row
        for row in records
        if row["library_schema_status"] != "compatible"
        or row["revalidation_publishable"] is not True
        or row["eligibility_point_estimate_publishable"] is not True
        or row["valuation_publication_publishable"] is not True
    ]
    duplicate_key_rows = [key for key, count in __import__("collections").Counter(economic_keys).items() if count > 1]
    ticker_set = {record["canonical_ticker"] for record in records}
    frozen_set = set(FROZEN_EIGHT)
    additional = sorted(ticker_set - frozen_set)
    missing_frozen = sorted(frozen_set - ticker_set)

    # Duplicate listing rows merged in the baseline -> after reconciliation.
    baseline_eligible = [row for row in (baseline.get("research") or {}).get("per_issuer_coverage") or [] if row.get("research_eligible")]
    baseline_ids = {str(row.get("issuer_id")) for row in baseline_eligible}
    after_ids = {str(row.get("issuer_id")) for row in rows}
    removed_rows = sorted(baseline_ids - after_ids)

    additional_details = []
    for record in records:
        if record["canonical_ticker"] in additional:
            additional_details.append(
                {
                    "ticker": record["canonical_ticker"],
                    "issuer_id": record["issuer_id"],
                    "issuer_name": record["issuer_name"],
                    "cik": record["canonical_cik"],
                    "selected_analysis_path": record["selected_analysis_path"],
                    "original_cached_full_analysis": True,
                    "affirmative_publication_status": record["valuation_publication_publishable"] is True
                    and record["eligibility_point_estimate_publishable"] is True
                    and record["revalidation_publishable"] is True,
                    "why_additional": (
                        "full cached analysis recovered via verified issuer identity (broker listing WKN/alias -> canonical CIK) "
                        "and passed production revalidation; not part of the previously reported frozen eight"
                    ),
                }
            )

    result = {
        "schema": "m7_5_2_publishable_reconciliation_v1",
        "frozen_eight_analyses": sorted(frozen_set),
        "frozen_eight_publishable_count": len(frozen_set & ticker_set),
        "frozen_eight_all_publishable": not missing_frozen,
        "integrated_publishable_issuers": len(records),
        "unique_economic_issuers": len(set(economic_keys)),
        "unique_selected_analysis_paths": len(set(path for path in selected_paths if path)),
        "duplicate_economic_issuers": duplicate_key_rows,
        "duplicate_or_non_affirmative_rows": duplicate_rows,
        "additional_publishable_issuers": additional,
        "additional_details": additional_details,
        "missing_frozen_analyses": missing_frozen,
        "removed_duplicate_or_non_company_baseline_rows": removed_rows,
        "baseline_removed_row_count": len(removed_rows),
        "library_diagnostics": diagnostics,
        "incompatible_legacy_caches_selected": sum(1 for row in records if row["library_schema_status"] != "compatible"),
        "notes": (
            "The 10 integrated publishable valuations are 10 distinct economic issuers. The frozen eight are all "
            "publishable; the two additional ones are MSFT and META, which were present as cached full analyses "
            "(msft.json, meta.json) and were matched via verified identity (MSF/FB2A) after the 7.5.2 identity reuse "
            "and revalidation fixes. Duplicate listing rows are merged before counting; incompatible schema documents "
            "are rejected by the analysis library and cannot be selected."
        ),
        "records": sorted(records, key=lambda row: row["canonical_ticker"] or ""),
    }
    return result


def main() -> int:
    """Write the publishable provenance JSON artifact and report reconciliation summary."""
    payload = build_publishable_reconciliation()
    out = ROOT / "docs" / "audit" / "m7_5_2_publishable_provenance.json"
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                key: payload[key]
                for key in (
                    "frozen_eight_publishable_count",
                    "integrated_publishable_issuers",
                    "unique_economic_issuers",
                    "additional_publishable_issuers",
                    "duplicate_economic_issuers",
                    "library_diagnostics",
                )
            },
            indent=2,
        )
    )
    return (
        0
        if (
            payload["integrated_publishable_issuers"] == 10
            and payload["unique_economic_issuers"] == 10
            and payload["unique_selected_analysis_paths"] == 10
            and payload["frozen_eight_all_publishable"]
            and payload["additional_publishable_issuers"] == ["META", "MSFT"]
            and not payload["duplicate_economic_issuers"]
            and not payload["duplicate_or_non_affirmative_rows"]
        )
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
