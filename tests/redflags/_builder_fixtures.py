"""Deterministic fixtures for the red-flag context-builder tests (no network, no cache)."""

from __future__ import annotations

# Five fiscal years of mutually consistent reported facts. The current year is the fifth row.
_RICH_YEARS = [
    {
        "revenue": 800.0,
        "cogs": 500.0,
        "operating_income": 150.0,
        "pretax_income": 150.0,
        "income_tax_expense": 37.5,
        "net_income": 112.5,
        "operating_cash_flow": 180.0,
        "capex": 50.0,
        "receivables": 120.0,
        "inventory": 100.0,
        "payables": 150.0,
        "current_assets": 750.0,
        "current_liabilities": 420.0,
        "ppe": 1000.0,
        "depreciation_ppe": 55.0,
        "sga": 140.0,
        "total_assets": 2100.0,
        "total_debt": 340.0,
        "long_term_debt": 300.0,
        "cash_and_equivalents": 150.0,
        "short_term_investments": 30.0,
        "stockholders_equity": 1340.0,
        "retained_earnings": 700.0,
        "goodwill": 300.0,
        "goodwill_and_intangibles": 400.0,
        "sbc": 25.0,
        "diluted_shares": 104.0,
        "shares_outstanding": 105.0,
        "dividends_paid": 30.0,
        "buybacks": 40.0,
        "interest_expense": 15.0,
    },
    {
        "revenue": 850.0,
        "cogs": 535.0,
        "operating_income": 160.0,
        "pretax_income": 160.0,
        "income_tax_expense": 40.0,
        "net_income": 120.0,
        "operating_cash_flow": 195.0,
        "capex": 55.0,
        "receivables": 130.0,
        "inventory": 105.0,
        "payables": 155.0,
        "current_assets": 790.0,
        "current_liabilities": 440.0,
        "ppe": 1050.0,
        "depreciation_ppe": 60.0,
        "sga": 150.0,
        "total_assets": 2200.0,
        "total_debt": 350.0,
        "long_term_debt": 310.0,
        "cash_and_equivalents": 160.0,
        "short_term_investments": 35.0,
        "stockholders_equity": 1410.0,
        "retained_earnings": 730.0,
        "goodwill": 320.0,
        "goodwill_and_intangibles": 420.0,
        "sbc": 26.0,
        "diluted_shares": 103.0,
        "shares_outstanding": 104.0,
        "dividends_paid": 33.0,
        "buybacks": 42.0,
        "interest_expense": 16.0,
    },
    {
        "revenue": 900.0,
        "cogs": 570.0,
        "operating_income": 170.0,
        "pretax_income": 170.0,
        "income_tax_expense": 42.5,
        "net_income": 127.5,
        "operating_cash_flow": 205.0,
        "capex": 55.0,
        "receivables": 135.0,
        "inventory": 110.0,
        "payables": 165.0,
        "current_assets": 820.0,
        "current_liabilities": 460.0,
        "ppe": 1100.0,
        "depreciation_ppe": 62.0,
        "sga": 160.0,
        "total_assets": 2300.0,
        "total_debt": 360.0,
        "long_term_debt": 320.0,
        "cash_and_equivalents": 180.0,
        "short_term_investments": 40.0,
        "stockholders_equity": 1480.0,
        "retained_earnings": 760.0,
        "goodwill": 340.0,
        "goodwill_and_intangibles": 440.0,
        "sbc": 28.0,
        "diluted_shares": 102.0,
        "shares_outstanding": 103.0,
        "dividends_paid": 35.0,
        "buybacks": 45.0,
        "interest_expense": 17.0,
    },
    {
        "revenue": 950.0,
        "cogs": 580.0,
        "operating_income": 190.0,
        "pretax_income": 190.0,
        "income_tax_expense": 47.5,
        "net_income": 142.5,
        "operating_cash_flow": 240.0,
        "capex": 60.0,
        "receivables": 140.0,
        "inventory": 115.0,
        "payables": 175.0,
        "current_assets": 850.0,
        "current_liabilities": 480.0,
        "ppe": 1150.0,
        "depreciation_ppe": 65.0,
        "sga": 170.0,
        "total_assets": 2400.0,
        "total_debt": 380.0,
        "long_term_debt": 330.0,
        "cash_and_equivalents": 190.0,
        "short_term_investments": 45.0,
        "stockholders_equity": 1540.0,
        "retained_earnings": 780.0,
        "goodwill": 360.0,
        "goodwill_and_intangibles": 460.0,
        "sbc": 29.0,
        "diluted_shares": 101.0,
        "shares_outstanding": 102.0,
        "dividends_paid": 38.0,
        "buybacks": 48.0,
        "interest_expense": 18.0,
    },
    {
        "revenue": 1000.0,
        "cogs": 600.0,
        "operating_income": 190.0,
        "pretax_income": 190.0,
        "income_tax_expense": 47.5,
        "net_income": 142.5,
        "operating_cash_flow": 260.0,
        "capex": 60.0,
        "receivables": 150.0,
        "inventory": 120.0,
        "payables": 180.0,
        "current_assets": 900.0,
        "current_liabilities": 500.0,
        "ppe": 1200.0,
        "depreciation_ppe": 70.0,
        "sga": 180.0,
        "total_assets": 2500.0,
        "total_debt": 400.0,
        "long_term_debt": 350.0,
        "cash_and_equivalents": 200.0,
        "short_term_investments": 50.0,
        "stockholders_equity": 1600.0,
        "retained_earnings": 800.0,
        "goodwill": 380.0,
        "goodwill_and_intangibles": 500.0,
        "sbc": 30.0,
        "diluted_shares": 100.0,
        "shares_outstanding": 101.0,
        "dividends_paid": 40.0,
        "buybacks": 50.0,
        "interest_expense": 20.0,
    },
]

_MANIPULATED_LAST_YEAR = {
    "revenue": 1000.0,
    "cogs": 750.0,
    "operating_income": 300.0,
    "pretax_income": 250.0,
    "income_tax_expense": 50.0,
    "net_income": 200.0,
    "operating_cash_flow": 40.0,
    "capex": 80.0,
    "receivables": 400.0,
    "inventory": 250.0,
    "payables": 120.0,
    "current_assets": 1100.0,
    "current_liabilities": 400.0,
    "ppe": 1200.0,
    "depreciation_ppe": 50.0,
    "sga": 150.0,
    "total_assets": 2500.0,
    "total_debt": 1600.0,
    "long_term_debt": 1500.0,
    "cash_and_equivalents": 100.0,
    "short_term_investments": 0.0,
    "stockholders_equity": 500.0,
    "retained_earnings": 300.0,
    "goodwill": 700.0,
    "goodwill_and_intangibles": 1200.0,
    "sbc": 60.0,
    "diluted_shares": 110.0,
    "shares_outstanding": 112.0,
    "dividends_paid": 40.0,
    "buybacks": 60.0,
    "interest_expense": 100.0,
}

_YEARS = ["2021-12-31", "2022-12-31", "2023-12-31", "2024-12-31", "2025-12-31"]
_FILED = "2026-02-15"
_ACCESSION = "0000000001-26-000001"
_CIK = "0000000001"
_TICKER = "RICH"


def _metric_tag(metric: str) -> str:
    return f"us-gaap:{''.join(part.capitalize() for part in metric.split('_'))}"


def _fact_entry(metric: str, value: float) -> dict:
    return {
        "metric": _metric_tag(metric),
        "taxonomy": "us-gaap",
        "original_tag": _metric_tag(metric),
        "value_m": float(value),
        "unit": "USD",
        "period_end": _YEARS[-1],
        "filed": _FILED,
        "form": "10-K",
        "accession": _ACCESSION,
    }


def _financial_package(values: list[dict]) -> dict:
    current = values[-1]
    history = [
        {
            "period_end": period,
            "metrics": dict(row),
            "sources": {metric: {"tag": _metric_tag(metric), "filed": _FILED} for metric in row},
        }
        for period, row in zip(_YEARS, values, strict=True)
    ]
    actuals = dict(current)
    actuals.update(
        {
            "reporting_standard": "US_GAAP",
            "cash_tax_rate": 0.25,
            "claim_statuses": {"short_term_investments": "verified", "total_debt": "verified", "cash_and_equivalents": "verified"},
        }
    )
    quality = {
        "anchor_basis": "latest_annual_sec",
        "warnings": [],
        "annual_filing": {
            "cik": _CIK,
            "accession": _ACCESSION,
            "form": "10-K",
            "filing_date": _FILED,
            "report_date": _YEARS[-1],
            "accepted_at": "2026-02-15T12:00:00Z",
            "available_at": "2026-02-15T12:00:00Z",
            "primary_document": "rich-20251231.htm",
            "source_url": "https://www.sec.gov/Archives/edgar/data/1/000000000126000001/rich-20251231.htm",
        },
        "interim_reconciliation": {
            "available": True,
            "quarter_count": 10,
            "latest_quarter": {"date": "2025-12-31", "revenue_m": 250.0, "net_income_m": 35.0},
            "ttm": {"period_end": "2025-12-31", "revenue_m": 1000.0, "net_income_m": 142.5},
            "source": "fixture interim statements",
        },
    }
    return {
        "reporting_currency": "USD",
        "company_inputs": {
            "company_id": "rich_co",
            "ticker": _TICKER,
            "cik": _CIK,
            "entity_name": "Rich Industrial Co",
            "reporting_currency": "USD",
            "unit": "USD_m",
            "annual_filing": quality["annual_filing"],
            "actuals": actuals,
            "facts": {metric: _fact_entry(metric, value) for metric, value in current.items()},
            "history": history,
            "missing_metrics": [],
            "stale_metrics": [],
            "source_urls": {
                "companyfacts": "https://data.sec.gov/api/xbrl/companyfacts/CIK0000000001.json",
                "submissions": "https://data.sec.gov/submissions/CIK0000000001.json",
            },
            "retrieved_at": "2026-03-01T00:00:00Z",
            "notes": "Deterministic test fixture.",
        },
        "financial_data_quality": quality,
        "fx_translation": {"rate": 1.0, "reporting_per_valuation": 1.0, "source": "same_currency", "status": "verified"},
        "ads_ratio": {"ratio": 1.0, "status": "not_applicable_single_listing"},
    }


def _analysis(values: list[dict]) -> dict:
    package = _financial_package(values)
    peers = {
        "peer_metrics": {
            f"PEER{i}": {
                "included": True,
                "operating_margin": 0.10 + 0.02 * i,
                "ebitda_margin": 0.15 + 0.01 * i,
                "revenue_cagr": 0.04,
                "capex_pct_revenue": 0.05,
                "debt_to_equity": 0.40,
                "ev_ebitda": 8.0 + i,
                "ev_ebit": 9.0 + i,
                "pe": 15.0 + i,
            }
            for i in range(4)
        },
        "candidate_count": 4,
    }
    return {
        "ticker": _TICKER,
        "as_of": "2026-03-31T00:00:00Z",
        "identity": {"company_id": "rich_co", "ticker": _TICKER, "name": "Rich Industrial Co", "cik": _CIK, "reporting_currency": "USD"},
        "market": {
            "ticker": _TICKER,
            "company_name": "Rich Industrial Co",
            "price": 28.0,
            "price_currency": "USD",
            "currency": "USD",
            "market_cap": 2_800_000_000.0,
            "industry": "Industrial Machinery",
            "sector": "Industrials",
            "country": "United States",
            "description": "Industrial pumps, service contracts and aftermarket parts.",
        },
        "financial_package": package,
        "financial_data_quality": package["financial_data_quality"],
        "cost_of_capital": {"wacc": 0.08},
        "research": {
            "business_model": {
                "classification": "industrial_machinery",
                "tags": ["industrials", "machinery"],
                "segments_and_moat_claims": [{"statement": "Industrial pumps and aftermarket service contracts.", "evidence_ids": ["doc:rich-10k#business"], "category": "segment"}],
            },
            "sector_and_cycle": {"shared_conditions": {"operating_cycle_view": {"classification": "expansion"}}},
        },
        "peers": peers,
        "evidence": [
            {
                "evidence_id": "doc:rich-10k#business",
                "kind": "filing_excerpt",
                "source_url": "https://www.sec.gov/Archives/edgar/data/1/000000000126000001/rich-20251231.htm",
                "locator": "Item 1. Business",
                "text": "Rich Industrial Co sells industrial pumps and aftermarket service contracts.",
                "published_at": _FILED,
            }
        ],
        "conditions_context": {"as_of": "2026-03-31T00:00:00Z", "structured_inputs": {"risk_bands": {"global_growth": "stable"}, "condition_ids": ["global_growth"]}},
        "dependency_summary": {"accepted_edges": 1, "quantitative_edges": 1},
        "dependencies": {"edges": [], "material_driver_candidates": []},
        "limitations": [],
    }


def rich_analysis() -> dict:
    """A clean, fully populated analysis fixture with five annual periods."""
    return _analysis(_RICH_YEARS)


def manipulated_analysis() -> dict:
    """Same issuer, but the latest year shows aggressive revenue recognition and a restatement."""
    years = [dict(row) for row in _RICH_YEARS[:-1]] + [dict(_MANIPULATED_LAST_YEAR)]
    return _analysis(years)


def governance_clean() -> dict:
    """A clean, fully covered governance block (all scopes retrieved and clean)."""
    return {
        "auditor": {"name": "Example LLP", "changed_recently": False, "change_reason": None},
        "internal_control_weaknesses": [],
        "executive_turnover": [],
        "turnover_covered": True,
        "insider_transactions": [],
        "insider_covered": True,
        "insider_pledged_pct": 0.0,
        "pledging_covered": True,
        "related_party_transactions": [],
        "rpt_covered": True,
        "litigation": [],
        "investigations": [],
        "litigation_covered": True,
        "independent_director_pct": 0.8,
        "voting_structure": {"dual_class": False, "founder_control_pct": 0.05},
        "compensation": {"ceo_total_comp": 5_000_000.0, "tsr_3y": 0.15, "pay_vs_peer_median": 1.0},
        "restatements": [],
        "accounting_integrity_covered": True,
    }


def capital_clean() -> dict:
    """A clean capital-allocation block with honest coverage flags."""
    return {
        "buyback_spend": 50.0,
        "dividends_paid": 40.0,
        "net_share_reduction": 0.038,
        "sbc_dilution": 0.0,
        "debt_increase_same_period": 20.0,
        "acquisitions": [],
        "acquisitions_covered": True,
    }


def business_clean() -> dict:
    """A clean business/industry block covering all business scopes."""
    return {
        "market_share": 0.20,
        "prior_market_share": 0.20,
        "pricing_change": 0.03,
        "volume_change": 0.02,
        "top_customer_share": 0.10,
        "decline_signals": [],
        "cyclical": False,
        "industry_template_result": {"template": "industrials", "flagged": False, "detail": "stable utilisation and margins"},
        "industry_data": {"template": "industrials", "source": "fixture"},
    }
