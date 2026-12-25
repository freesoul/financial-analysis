"""Milestone 7.5.3 WP1 — peer-derived claim bound correction revalidation (offline, €0 AI)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from invest.portfolio.expected_returns import bounded_expected_return, investment_return_scenarios, valuation_publication  # noqa: E402
from invest.redflags.issuer_identity import enrich_issuer_identity, load_verified_identities  # noqa: E402
from invest.redflags.portfolio_service import _AnalysisLibrary  # noqa: E402

BASELINE_REPORT = ROOT / ".cache/rebuild/portfolio/m7_5_2b_corrected_after/portfolio-analyze.json"


def _pct(part: float, whole: float) -> float:
    return round(100.0 * part / whole, 2) if whole else 0.0


def _claim_rows(document: dict) -> list[dict]:
    bounds = document.get("claim_bounds") or {}
    rows = []
    for bucket in ("claim_bounds", "asset_bounds", "unbounded_items"):
        for record in bounds.get(bucket) or []:
            rows.append(
                {
                    "item": record.get("item"),
                    "bucket": bucket,
                    "bound": record.get("bound"),
                    "method": record.get("method"),
                    "evidence_class": record.get("evidence_class"),
                    "basis": record.get("basis"),
                    "peer_estimate": (record.get("peer_estimate") or {}).get("status") if isinstance(record.get("peer_estimate"), dict) else None,
                }
            )
    return rows


def main() -> int:
    baseline = json.loads(BASELINE_REPORT.read_text(encoding="utf-8"))
    rows = [row for row in (baseline.get("research") or {}).get("per_issuer_coverage") or [] if row.get("research_eligible")]
    total_nav = sum(float(row.get("value_base") or 0.0) for row in rows)
    identities = load_verified_identities()
    library = _AnalysisLibrary(ROOT / ".cache/reports/research", cache_root=ROOT / ".cache/invest/analyze")

    previous_publishable = [row for row in rows if (row.get("stages") or {}).get("publishable_valuation") == "available"]
    previous_expected = [row for row in rows if (row.get("stages") or {}).get("expected_return_availability") == "available"]
    previous_allocation = [row for row in rows if (row.get("stages") or {}).get("allocation_eligibility") == "available"]

    after_publishable = []
    after_expected = []
    after_allocation = []
    affected = []
    private_rows = []
    for row in rows:
        nav = float(row.get("value_base") or 0.0)
        enriched = enrich_issuer_identity(row, identities)
        found = library.lookup(enriched)
        document = found.get("analysis")
        if not isinstance(document, dict):
            continue
        eligibility = document.get("eligibility") or {}
        publication = valuation_publication(document)
        authoritative = investment_return_scenarios(document)
        bounded = bounded_expected_return(authoritative)
        publishable = bool(publication.get("publishable"))
        expected_available = bool(bounded.get("available"))
        allocation = bool(eligibility.get("eligible_for_valuation_driven_allocation"))
        ticker = str(row.get("analysis_ticker") or row.get("issuer_id") or "").upper()
        if publishable:
            after_publishable.append(row)
        if expected_available:
            after_expected.append(row)
        if allocation:
            after_allocation.append(row)
        raw_path = ROOT / ".cache/reports/research" / f"{ticker.lower()}.json"
        if not raw_path.exists():
            raw_path = ROOT / ".cache/reports/research" / f"{row.get('analysis_ticker') or ''}.json"
        previous_document = json.loads(raw_path.read_text(encoding="utf-8")) if raw_path.exists() else {}
        if isinstance(previous_document.get("results"), list) and previous_document["results"]:
            previous_document = previous_document["results"][0]
        previous_cb = previous_document.get("claim_bounds") or {}
        peer_before = [
            {
                "item": record.get("item"),
                "bucket": bucket,
                "bound": record.get("bound"),
                "method": record.get("method"),
                "basis": record.get("basis"),
            }
            for bucket in ("claim_bounds", "asset_bounds", "unbounded_items")
            for record in (previous_cb.get(bucket) or [])
            if str(record.get("method") or "").startswith("peer_")
        ]
        previous_eligibility = previous_document.get("eligibility") or {}
        if peer_before or ticker in {"AMZN", "AVGO"} or not publishable:
            affected.append(
                {
                    "ticker": ticker,
                    "issuer_id": row.get("issuer_id"),
                    "previous_publishable": (row.get("stages") or {}).get("publishable_valuation") == "available",
                    "corrected_publishable": publishable,
                    "previous_expected_return_available": (row.get("stages") or {}).get("expected_return_availability") == "available",
                    "corrected_expected_return_available": expected_available,
                    "previous_allocation_eligible": (row.get("stages") or {}).get("allocation_eligibility") == "available",
                    "corrected_allocation_eligible": allocation,
                    "corrected_eligibility_flags": eligibility.get("flags"),
                    "corrected_analytical_blockers": eligibility.get("analytical_blockers"),
                    "publication_blockers": (document.get("revalidation") or {}).get("publication_blockers"),
                    "previous_peer_derived_records": peer_before,
                    "previous_eligibility": {
                        key: previous_eligibility.get(key) for key in ("point_estimate_publishable", "conditional_valuation", "bounded_claim_uncertainty", "eligible_for_valuation_driven_allocation")
                    },
                    "corrected_claims": _claim_rows(document),
                    "claim_uncertainty": {
                        "unbounded_items": [record.get("item") for record in (document.get("claim_bounds") or {}).get("unbounded_items") or []],
                        "materiality_assessed": (document.get("claim_bounds") or {}).get("materiality_assessed"),
                        "claim_bounds_material": (document.get("claim_bounds") or {}).get("claim_bounds_material"),
                        "peer_estimate_sensitivity": {
                            key: (document.get("claim_bounds") or {}).get("peer_estimate_sensitivity", {}).get(key)
                            for key in ("status", "publishable_bound", "total_claim_estimate", "total_asset_estimate")
                        },
                    },
                    "evidence_basis": (document.get("eligibility") or {}).get("claim_bounds_validation", {}).get("blockers"),
                }
            )
        private_rows.append(
            {
                "ticker": ticker,
                "issuer_id": row.get("issuer_id"),
                "value_base": nav,
                "previous_publishable": (row.get("stages") or {}).get("publishable_valuation") == "available",
                "corrected_publishable": publishable,
                "corrected_expected_return_available": expected_available,
                "corrected_allocation_eligible": allocation,
            }
        )

    lost_publishable = sorted(
        str(row.get("analysis_ticker") or row.get("issuer_id") or "").upper()
        for row in previous_publishable
        if str(row.get("analysis_ticker") or row.get("issuer_id") or "").upper() not in {str(item.get("analysis_ticker") or item.get("issuer_id") or "").upper() for item in after_publishable}
    )
    payload = {
        "schema": "m7_5_3_peer_bound_correction_v1",
        "execution_mode": "RECOMPUTE",
        "baseline_report": str(BASELINE_REPORT.relative_to(ROOT)),
        "research_eligible_issuers": len(rows),
        "ai_calls": 0,
        "ai_cost_eur": 0.0,
        "defect_corrected": {
            "peer_ratio_bounds_used_for_publishability": True,
            "zero_percentile_all_zero_inference": True,
            "missing_peer_values_distinct_from_explicit_zeros": True,
            "correction": (
                "Peer 75th-percentile ratios x conservatism are now recorded as statistical_peer_estimate under "
                "peer_estimates/peer_estimate_sensitivity (conditional sensitivity only, publishable_bound=false). "
                "They never populate claim_bounds/asset_bounds and never establish publishability without independent "
                "issuer-specific corroboration (explicit issuer zero, independently corroborated absence, deterministic "
                "issuer derivation or evidence-grounded contractual bound)."
            ),
        },
        "before": {
            "publishable_valuations": len(previous_publishable),
            "publishable_nav_pct": _pct(sum(float(row.get("value_base") or 0.0) for row in previous_publishable), total_nav),
            "publishable_tickers": sorted(str(row.get("analysis_ticker") or row.get("issuer_id") or "").upper() for row in previous_publishable),
            "expected_return_available": len(previous_expected),
            "expected_return_nav_pct": _pct(sum(float(row.get("value_base") or 0.0) for row in previous_expected), total_nav),
            "allocation_eligible": len(previous_allocation),
        },
        "after": {
            "publishable_valuations": len(after_publishable),
            "publishable_nav_pct": _pct(sum(float(row.get("value_base") or 0.0) for row in after_publishable), total_nav),
            "publishable_tickers": sorted(str(row.get("analysis_ticker") or row.get("issuer_id") or "").upper() for row in after_publishable),
            "expected_return_available": len(after_expected),
            "expected_return_nav_pct": _pct(sum(float(row.get("value_base") or 0.0) for row in after_expected), total_nav),
            "allocation_eligible": len(after_allocation),
            "valuations_withdrawn": lost_publishable,
        },
        "affected_issuers": [row for row in affected if row["ticker"] in {"AMZN", "AVGO"} or row["previous_publishable"] != row["corrected_publishable"]],
        "notes": (
            "Peer-derived ranges remain available for conditional sensitivity analysis but are not defensible upper bounds. "
            "AMZN and AVGO minority-interest claims were previously bounded solely by peer ratios (AVGO's zero percentile "
            "also incorrectly read as an all-zero peer disclosure); both are now unbounded unresolved claims, so publication "
            "and authoritative expected returns are honestly withheld. Allocation eligibility remains zero; no safeguard was weakened."
        ),
    }
    out = ROOT / "docs/audit/m7_5_3_peer_bound_correction.json"
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    private_dir = ROOT / ".cache/audit"
    private_dir.mkdir(parents=True, exist_ok=True)
    (private_dir / "m7_5_3_peer_bound_issuers.json").write_text(
        json.dumps({"schema": "m7_5_3_peer_bound_private_v1", "issuers": private_rows}, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"before": payload["before"], "after": payload["after"], "affected": [r["ticker"] for r in payload["affected_issuers"]]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
