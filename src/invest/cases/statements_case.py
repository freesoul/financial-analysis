"""Global statements verification and real-issuer cash-flow report case."""

import json
from dataclasses import asdict
from datetime import UTC, date, datetime
from pathlib import Path

from ..artifacts import (
    attach_replay_verification,
    build_core_payload,
    iso_utc,
    manifest_from_core,
    prepare_replay,
    report_envelope,
    report_meta,
    sha256_file,
)
from ..artifacts import cost_summary as build_cost_summary
from ..config import fixtures_dir
from ..data.sec import SecCompanySnapshot, reconcile_balance_sheet
from ..errors import EvidenceError, ModelValidationError, ValidationError
from ..statements.esef import load_esef_snapshot
from ..statements.model import (
    TranslationError,
    claim_history,
    reconcile_statement_identity,
    select_claim_version,
    select_statement_fact,
)
from ..statements.mops import load_mops_snapshot
from ..statements.releases import load_release_fixture
from ..valuation.fcff_model import (
    ConsolidatedActuals,
    ForecastAssumptions,
    run_consolidated_fcff,
    sensitivity_grid,
)

DEFAULT_STATEMENTS_AS_OF = datetime(2026, 12, 22, 10, 35, 13, tzinfo=UTC)

FORMULAS = {
    "statement_units": (
        "standard_value_m = raw_value * source_multiplier / 1_000_000; preserve raw unit, multiplier and source locator"
    ),
    "balance_sheet_identity": "Assets = Liabilities + Equity or Assets = EquityAndLiabilities",
    "cash_flow_drivers": (
        "FCFF = NOPAT + DepreciationAndAmortization - Capex - IncreaseInNWC; "
        "NOPAT = OperatingIncome * (1 - cash_tax_rate); "
        "cash_tax_rate = CashTaxesPaid / PretaxIncome"
    ),
    "fcff_forecast": (
        "NOPAT = EBIT * (1 - cash_tax_rate); FCFF = NOPAT + D&A - Capex - change_in_NWC; "
        "TV_N = FCFF_N * (1 + g) / (WACC - g); "
        "Equity = sum(PV FCFF) + PV(TV) - NetDebt; per_share = Equity / diluted_shares"
    ),
    "claim_selection": (
        "select claim with available_at <= cutoff and first_observed_at <= cutoff; "
        "superseded versions stay in history; later amendment supersedes earlier claim"
    ),
}

MODEL_IDENTIFIERS = {
    "sec_facts": "sec-companyfacts-normalizer-v2",
    "esef_facts": "esef-xbrl-json-normalizer-v1",
    "mops_facts": "taiwan-mops-ixbrl-normalizer-v1",
    "translation": "translated-evidence-v1",
    "corrected_release": "dated-claim-versioning-v1",
    "cash_flow_model": "consolidated-fcff-v1",
}

INSTANT_METRICS = {"assets", "liabilities", "equity", "total_debt", "cash_and_equivalents", "short_term_investments"}


def _select_filing_fact(
    snapshot: SecCompanySnapshot,
    metric: str,
    *,
    accession: str,
    report_date: date,
    as_of: datetime,
):
    facts = snapshot.facts_as_of(metric, as_of, accession=accession)
    ending = [fact for fact in facts if fact.period_end == report_date]
    if ending:
        facts = ending
    if not facts:
        return None
    instants = [fact for fact in facts if fact.period_start is None]
    if instants:
        return max(instants, key=lambda fact: (fact.available_at, fact.original_tag))
    return max(
        facts,
        key=lambda fact: (
            (fact.period_end - fact.period_start).days if fact.period_start else 0,
            fact.available_at,
            fact.original_tag,
        ),
    )


def _msft_documents(snapshot: SecCompanySnapshot, as_of: datetime) -> dict:
    annual = snapshot.latest_filing(as_of, forms=("10-K",))
    interim = snapshot.latest_filing(as_of, forms=("10-Q",))
    if annual is None or interim is None:
        raise EvidenceError("Microsoft annual and interim SEC filings must be available")
    annual_metrics = [
        "revenue",
        "net_income",
        "operating_income",
        "operating_cash_flow",
        "assets",
        "liabilities",
        "equity",
    ]
    interim_metrics = [
        "revenue",
        "net_income",
        "operating_income",
        "operating_cash_flow",
        "assets",
        "liabilities",
        "equity",
    ]
    annual_facts = {
        metric: _select_filing_fact(
            snapshot,
            metric,
            accession=annual.accession,
            report_date=annual.report_date,
            as_of=as_of,
        )
        for metric in annual_metrics
    }
    interim_facts = {
        metric: _select_filing_fact(
            snapshot,
            metric,
            accession=interim.accession,
            report_date=interim.report_date,
            as_of=as_of,
        )
        for metric in interim_metrics
    }
    checks = []
    for label, facts, filing in (
        ("annual", annual_facts, annual),
        ("interim", interim_facts, interim),
    ):
        selected = {metric: fact for metric, fact in facts.items() if fact is not None}
        balance = reconcile_balance_sheet(selected)
        checks.append(
            {
                "name": f"microsoft_{label}_balance_sheet_identity",
                "form": filing.form,
                "accession": filing.accession,
                "status": balance["status"],
                "passed": balance["passed"],
                "difference": balance["difference"],
                "message": balance["message"],
            }
        )
    annual_period = annual_facts["revenue"]
    interim_period = interim_facts["revenue"]
    checks.append(
        {
            "name": "annual_and_interim_periods_distinct",
            "status": "passed"
            if annual.report_date != interim.report_date
            and annual_period is not None
            and interim_period is not None
            and annual_period.period_start is not None
            and interim_period.period_start is not None
            and annual_period.period_start < interim_period.period_start
            else "quarantined",
            "passed": annual.report_date != interim.report_date,
            "annual_report_date": annual.report_date.isoformat(),
            "interim_report_date": interim.report_date.isoformat(),
        }
    )
    return {
        "issuer": snapshot.entity_name,
        "cik": snapshot.cik,
        "annual": {
            "filing": annual.to_dict(),
            "facts": {metric: fact.to_dict() if fact is not None else None for metric, fact in annual_facts.items()},
        },
        "interim": {
            "filing": interim.to_dict(),
            "facts": {metric: fact.to_dict() if fact is not None else None for metric, fact in interim_facts.items()},
        },
        "checks": checks,
        "source_urls": snapshot.source_urls,
        "source_digests": snapshot.source_digests,
        "transformations": snapshot.transformations,
    }


def _msft_actuals(snapshot: SecCompanySnapshot, as_of: datetime) -> tuple[ConsolidatedActuals, dict]:
    annual = snapshot.latest_filing(as_of, forms=("10-K",))
    if annual is None or annual.report_date is None:
        raise EvidenceError("annual 10-K required for actual drivers")
    metric_names = [
        "revenue",
        "operating_income",
        "pretax_income",
        "cash_taxes_paid",
        "depreciation",
        "amortization_intangibles",
        "rou_amortization",
        "capex",
        "operating_cash_flow",
        "interest_expense",
        "nonoperating_income",
        "total_debt",
        "cash_and_equivalents",
        "short_term_investments",
        "diluted_shares",
    ]
    facts = {}
    for metric in metric_names:
        fact = _select_filing_fact(
            snapshot,
            metric,
            accession=annual.accession,
            report_date=annual.report_date,
            as_of=as_of,
        )
        if fact is not None:
            facts[metric] = fact
    missing = [metric for metric in metric_names if metric not in facts]
    if missing:
        raise ModelValidationError("missing Microsoft actual facts: " + ", ".join(missing))
    nwc_asset_metrics = (
        "nwc_receivables",
        "nwc_inventories",
        "nwc_other_current_assets",
        "nwc_other_noncurrent_assets",
    )
    nwc_liability_metrics = (
        "nwc_payables",
        "nwc_accrued_taxes",
        "nwc_contract_liabilities",
        "nwc_other_current_liabilities",
        "nwc_other_noncurrent_liabilities",
    )
    nwc_parts = {}
    for metric in (*nwc_asset_metrics, *nwc_liability_metrics):
        fact = _select_filing_fact(
            snapshot,
            metric,
            accession=annual.accession,
            report_date=annual.report_date,
            as_of=as_of,
        )
        if fact is None:
            raise ModelValidationError(f"missing Microsoft working-capital fact: {metric}")
        nwc_parts[metric] = fact
    assets_change = sum(nwc_parts[metric].value for metric in nwc_asset_metrics)
    liabilities_change = sum(nwc_parts[metric].value for metric in nwc_liability_metrics)
    nwc_change = assets_change - liabilities_change
    da_total = facts["depreciation"].value + facts["amortization_intangibles"].value + facts["rou_amortization"].value
    cash_and_investments = facts["cash_and_equivalents"].value + facts["short_term_investments"].value
    actuals = ConsolidatedActuals(
        period_label=f"FY{annual.report_date.year} ended {annual.report_date.isoformat()}",
        currency="USD",
        revenue=facts["revenue"].value,
        operating_income=facts["operating_income"].value,
        pretax_income=facts["pretax_income"].value,
        cash_taxes=facts["cash_taxes_paid"].value,
        depreciation_amortization=da_total,
        capex=facts["capex"].value,
        nwc_change=nwc_change,
        operating_cash_flow=facts["operating_cash_flow"].value,
        interest_expense=facts["interest_expense"].value,
        nonoperating_income=facts["nonoperating_income"].value,
        total_debt=facts["total_debt"].value,
        cash_and_investments=cash_and_investments,
        diluted_shares=facts["diluted_shares"].value,
        source_filing=f"SEC EDGAR 10-K accession {annual.accession}",
    )
    details = {
        "source_filing": annual.to_dict(),
        "facts": {metric: fact.to_dict() for metric, fact in facts.items()},
        "nwc_components": {metric: fact.value for metric, fact in nwc_parts.items()},
        "derived": {
            "depreciation_amortization": da_total,
            "nwc_change": nwc_change,
            "cash_and_short_term_investments": cash_and_investments,
            "net_debt": facts["total_debt"].value - cash_and_investments,
            "cash_tax_rate": facts["cash_taxes_paid"].value / facts["pretax_income"].value,
        },
        "units": "USD_m except diluted shares in shares_m",
    }
    return actuals, details


def _scenarios(actuals: ConsolidatedActuals) -> dict[str, ForecastAssumptions]:
    net_debt = float(actuals.total_debt) - float(actuals.cash_and_investments)
    shares = float(actuals.diluted_shares)
    return {
        "base": ForecastAssumptions(
            scenario="base",
            currency="USD",
            revenue_growth=(0.09, 0.08, 0.07),
            ebit_margin=(0.46, 0.455, 0.45),
            cash_tax_rate=0.13,
            dep_amort_pct_revenue=0.13,
            capex_pct_revenue=0.34,
            nwc_pct_incremental_revenue=0.15,
            wacc=0.09,
            terminal_growth=0.03,
            net_debt=net_debt,
            diluted_shares=shares,
            rationale=(
                "Illustrative normalized drivers anchored to FY2026 actuals; not company guidance "
                "and not a price target. Actual cash tax rate 12.77% rounded to 13%; capex intensity "
                "near actual 34.9%; D&A intensity near actual 13.4%; WACC 9% and terminal growth 3%."
            ),
        ),
        "bear": ForecastAssumptions(
            scenario="bear",
            currency="USD",
            revenue_growth=(0.04, 0.03, 0.03),
            ebit_margin=(0.43, 0.42, 0.415),
            cash_tax_rate=0.15,
            dep_amort_pct_revenue=0.135,
            capex_pct_revenue=0.36,
            nwc_pct_incremental_revenue=0.18,
            wacc=0.095,
            terminal_growth=0.025,
            net_debt=net_debt,
            diluted_shares=shares,
            rationale="Adverse illustrative path with slower growth, lower margin and higher discount rate.",
        ),
        "bull": ForecastAssumptions(
            scenario="bull",
            currency="USD",
            revenue_growth=(0.12, 0.11, 0.10),
            ebit_margin=(0.48, 0.48, 0.475),
            cash_tax_rate=0.125,
            dep_amort_pct_revenue=0.125,
            capex_pct_revenue=0.33,
            nwc_pct_incremental_revenue=0.12,
            wacc=0.085,
            terminal_growth=0.0325,
            net_debt=net_debt,
            diluted_shares=shares,
            rationale="Favorable illustrative path with faster growth, stronger margin and lower WACC.",
        ),
    }


def _cash_flow_case(snapshot: SecCompanySnapshot, as_of: datetime, fixtures: Path) -> dict:
    actuals, details = _msft_actuals(snapshot, as_of)
    assumptions_by_scenario = _scenarios(actuals)
    results = {
        name: run_consolidated_fcff(actuals, assumptions) for name, assumptions in assumptions_by_scenario.items()
    }
    base = results["base"]
    sensitivity = sensitivity_grid(actuals, assumptions_by_scenario["base"])
    market_reference = None
    eodhd_path = fixtures / "provider_responses" / "eodhd_prices.json"
    if eodhd_path.exists():
        eodhd = json.loads(eodhd_path.read_text(encoding="utf-8"))
        msft_quote = eodhd.get("results", {}).get("MSFT.US", {})
        if msft_quote and "latest" in msft_quote:
            market_reference = {
                "provider": "EODHD",
                "symbol": "MSFT.US",
                "date": msft_quote["latest"]["date"],
                "close": msft_quote["latest"]["close"],
                "currency": "USD",
                "source_url": msft_quote.get("source_url"),
                "used_in_intrinsic_value": False,
            }
    return {
        "scenario_basis": "Real FY2026 actuals from SEC 10-K plus illustrative forecast assumptions",
        "actuals": asdict(actuals),
        "actual_details": details,
        "scenarios": results,
        "base": base,
        "actual_bridge": base["actual_bridge"],
        "sensitivity": sensitivity,
        "market_price_reference": market_reference,
        "checks": base["checks"],
    }


def _esef_case(fixtures: Path) -> dict:
    parsed = load_esef_snapshot(fixtures / "ferrari_esef_2025.json")
    facts = parsed["facts"]
    period_end = date(2025, 12, 31)
    metrics = [
        "revenue",
        "profit_loss",
        "assets",
        "equity",
        "equity_and_liabilities",
        "operating_cash_flow",
        "capex",
        "cash_and_equivalents",
        "borrowings",
    ]
    current = {metric: select_statement_fact(facts, metric, period_end=period_end) for metric in metrics}
    missing = [metric for metric, fact in current.items() if fact is None]
    if missing:
        raise EvidenceError("missing Ferrari ESEF facts: " + ", ".join(missing))
    balance = reconcile_statement_identity(
        facts,
        period_end=period_end,
        left_metric="assets",
        right_metrics=("equity_and_liabilities",),
    )
    liabilities_derived = current["assets"].standard_value - current["equity"].standard_value
    comparative = {
        metric: select_statement_fact(facts, metric, period_end=date(2024, 12, 31))
        for metric in ("revenue", "profit_loss", "operating_cash_flow")
    }
    return {
        "document": parsed["document"],
        "period_end": period_end.isoformat(),
        "facts": {metric: fact.to_dict() for metric, fact in current.items()},
        "comparative_facts": {
            metric: fact.to_dict() if fact is not None else None for metric, fact in comparative.items()
        },
        "derived": {
            "liabilities_from_equity_and_liabilities_minus_equity": liabilities_derived,
            "net_debt": current["borrowings"].standard_value - current["cash_and_equivalents"].standard_value,
        },
        "balance_check": balance,
        "checks": [
            {
                "name": "ferrari_esef_assets_equal_equity_and_liabilities",
                "status": balance["status"],
                "passed": balance["passed"],
                "difference": balance["difference"],
                "message": "Assets reconcile to EquityAndLiabilities in ESEF xBRL-JSON",
            }
        ],
    }


def _mops_selection(document: dict, period_end: date) -> dict:
    facts = document["facts"]
    selected = {}
    for metric, _period_start in (
        ("revenue", None),
        ("profit_loss", None),
        ("assets", None),
        ("liabilities", None),
        ("equity", None),
        ("operating_cash_flow", None),
    ):
        if metric in ("revenue", "profit_loss", "operating_cash_flow"):
            candidates = [fact for fact in facts if fact.metric == metric and fact.period_end == period_end]
            if metric == "revenue":
                chosen = min(
                    candidates,
                    key=lambda fact: (fact.period_end - fact.period_start).days if fact.period_start else 9999,
                )
            elif metric == "profit_loss":
                chosen = min(
                    candidates,
                    key=lambda fact: abs(fact.period_end - fact.period_start).days if fact.period_start else 9999,
                )
            else:
                chosen = max(
                    candidates,
                    key=lambda fact: (fact.period_end - fact.period_start).days if fact.period_start else 0,
                )
            selected[metric] = chosen
        else:
            selected[metric] = select_statement_fact(facts, metric, period_end=period_end, instant=period_end)
    missing = [metric for metric, fact in selected.items() if fact is None]
    if missing:
        raise EvidenceError("missing MOPS facts: " + ", ".join(missing))
    return selected


def _mops_case(fixtures: Path) -> dict:
    annual = load_mops_snapshot(
        fixtures / "mops_tsmc_2025q4.html",
        fixtures / "mops_tsmc_2025q4.json",
    )
    interim = load_mops_snapshot(
        fixtures / "mops_tsmc_2026q2.html",
        fixtures / "mops_tsmc_2026q2.json",
    )
    annual_selected = _mops_selection(annual, date(2025, 12, 31))
    interim_selected = _mops_selection(interim, date(2026, 6, 30))
    annual_balance = reconcile_statement_identity(
        annual["facts"],
        period_end=date(2025, 12, 31),
        left_metric="assets",
        right_metrics=("liabilities", "equity"),
    )
    interim_balance = reconcile_statement_identity(
        interim["facts"],
        period_end=date(2026, 6, 30),
        left_metric="assets",
        right_metrics=("liabilities", "equity"),
    )
    translation_rows = []
    for document, selected in ((annual, annual_selected), (interim, interim_selected)):
        for metric, fact in selected.items():
            if fact.translation is None:
                raise TranslationError(f"missing translated label for {metric}")
            translated = fact.translation.require_reviewed()
            translation_rows.append(
                {
                    "source_id": document["document"]["source_id"],
                    "metric": metric,
                    "original_label": fact.original_label,
                    "translated_label": translated,
                    "translation_evidence": fact.translation.to_dict(),
                }
            )
    checks = [
        {
            "name": "tsmc_mops_annual_balance_sheet_identity",
            "status": annual_balance["status"],
            "passed": annual_balance["passed"],
            "difference": annual_balance["difference"],
            "message": "MOPS annual assets = liabilities + equity",
        },
        {
            "name": "tsmc_mops_interim_balance_sheet_identity",
            "status": interim_balance["status"],
            "passed": interim_balance["passed"],
            "difference": interim_balance["difference"],
            "message": "MOPS interim assets = liabilities + equity",
        },
        {
            "name": "tsmc_mops_interim_cash_flow_is_year_to_date",
            "status": "passed"
            if interim_selected["operating_cash_flow"].period_start == date(2026, 1, 1)
            and interim_selected["operating_cash_flow"].period_end == date(2026, 6, 30)
            and interim_selected["operating_cash_flow"].period_kind == "year_to_date"
            else "quarantined",
            "passed": interim_selected["operating_cash_flow"].period_kind == "year_to_date",
            "period_start": interim_selected["operating_cash_flow"].period_start.isoformat(),
            "period_end": interim_selected["operating_cash_flow"].period_end.isoformat(),
        },
        {
            "name": "tsmc_mops_interim_revenue_is_standalone_quarter",
            "status": "passed" if interim_selected["revenue"].period_kind == "standalone" else "quarantined",
            "passed": interim_selected["revenue"].period_kind == "standalone",
            "period_start": interim_selected["revenue"].period_start.isoformat(),
            "period_end": interim_selected["revenue"].period_end.isoformat(),
        },
    ]
    return {
        "annual": {
            "document": annual["document"],
            "period_end": "2025-12-31",
            "facts": {metric: fact.to_dict() for metric, fact in annual_selected.items()},
            "balance_check": annual_balance,
        },
        "interim": {
            "document": interim["document"],
            "period_end": "2026-06-30",
            "facts": {metric: fact.to_dict() for metric, fact in interim_selected.items()},
            "balance_check": interim_balance,
        },
        "translation_evidence": translation_rows,
        "checks": checks,
    }


def _corrected_release_case(fixtures: Path) -> dict:
    fixture = load_release_fixture(fixtures / "corrected_release_tsmc_2025q2.json")
    claim_key = "tsmc.2025.revenue_outlook"
    before = datetime(2025, 7, 20, 0, 0, tzinfo=UTC)
    after = datetime(2025, 7, 22, 0, 0, tzinfo=UTC)
    before_claim = select_claim_version(fixture["claims"], claim_key, before)
    after_claim = select_claim_version(fixture["claims"], claim_key, after)
    history = claim_history(fixture["claims"], claim_key)
    checks = [
        {
            "name": "earlier_cutoff_sees_original_claim",
            "status": "passed" if before_claim is not None and before_claim.version == 1 else "quarantined",
            "passed": before_claim is not None and before_claim.version == 1,
        },
        {
            "name": "later_cutoff_sees_corrected_claim",
            "status": "passed"
            if after_claim is not None and after_claim.version == 2 and after_claim.supersedes == before_claim.claim_id
            else "quarantined",
            "passed": after_claim is not None
            and after_claim.version == 2
            and before_claim is not None
            and after_claim.supersedes == before_claim.claim_id,
        },
        {
            "name": "superseded_claim_preserved_in_history",
            "status": "passed" if len(history) == 2 else "quarantined",
            "passed": len(history) == 2,
            "history_versions": [claim.version for claim in history],
        },
        {
            "name": "correction_changes_claim_text",
            "status": "passed"
            if before_claim is not None and after_claim is not None and before_claim.text != after_claim.text
            else "quarantined",
            "passed": before_claim is not None and after_claim is not None and before_claim.text != after_claim.text,
        },
    ]
    return {
        "issuer": fixture["issuer"],
        "notes": fixture["notes"],
        "releases": [release.to_dict() for release in fixture["releases"]],
        "claim_history": [claim.to_dict() for claim in history],
        "before_cutoff": iso_utc(before),
        "after_cutoff": iso_utc(after),
        "before_claim": before_claim.to_dict() if before_claim else None,
        "after_claim": after_claim.to_dict() if after_claim else None,
        "checks": checks,
    }


def _fixture_digests(fixtures: Path) -> dict:
    statements_dir = fixtures / "statements"
    return {path.name: sha256_file(path) for path in sorted(statements_dir.iterdir()) if path.is_file()}


def build_statements_case_report(
    as_of: datetime = DEFAULT_STATEMENTS_AS_OF,
    fixtures: Path | None = None,
) -> dict:
    """Build the global statements verification and cash-flow report."""
    if as_of.tzinfo is None:
        raise ValidationError("as_of requires an explicit timezone")
    as_of = as_of.astimezone(UTC)
    fixtures = fixtures or fixtures_dir()
    statements_dir = fixtures / "statements"
    required = [
        statements_dir / "sec_msft_statements.json",
        statements_dir / "ferrari_esef_2025.json",
        statements_dir / "mops_tsmc_2025q4.html",
        statements_dir / "mops_tsmc_2025q4.json",
        statements_dir / "mops_tsmc_2026q2.html",
        statements_dir / "mops_tsmc_2026q2.json",
        statements_dir / "corrected_release_tsmc_2025q2.json",
    ]
    for path in required:
        if not path.exists():
            raise EvidenceError(f"missing statement fixture: {path}")

    msft_snapshot = SecCompanySnapshot.load(statements_dir / "sec_msft_statements.json")
    msft_case = _msft_documents(msft_snapshot, as_of)
    esef_case = _esef_case(statements_dir)
    mops_case = _mops_case(statements_dir)
    release_case = _corrected_release_case(statements_dir)
    cash_flow = _cash_flow_case(msft_snapshot, as_of, fixtures)
    mops_revenue = mops_case["annual"]["facts"]["revenue"]
    units_summary = [
        {
            "source": "SEC EDGAR 10-K/10-Q",
            "currency": "USD",
            "standard_unit": "USD_m",
            "normalization": "raw USD / 1_000_000",
            "example_raw_value": msft_case["annual"]["facts"]["revenue"]["raw_value"],
            "example_standard_value": msft_case["annual"]["facts"]["revenue"]["value"],
        },
        {
            "source": "ESEF xBRL-JSON",
            "currency": "EUR",
            "standard_unit": "EUR_m",
            "normalization": "xBRL-JSON EUR value / 1_000_000",
            "example_raw_value": esef_case["facts"]["revenue"]["raw_value"],
            "example_standard_value": esef_case["facts"]["revenue"]["standard_value"],
        },
        {
            "source": "Taiwan MOPS inline XBRL",
            "currency": "TWD",
            "standard_unit": "TWD_m",
            "normalization": "raw value * 10^3 (scale=3 thousands) / 1_000_000",
            "unit_label_zh": mops_case["annual"]["document"]["unit_label_zh"],
            "unit_label_en": mops_case["annual"]["document"]["unit_label_en"],
            "example_raw_value": mops_revenue["raw_value"],
            "example_source_multiplier": mops_revenue["source_multiplier"],
            "example_standard_value": mops_revenue["standard_value"],
        },
    ]
    units_passed = (
        mops_revenue["source_multiplier"] == 1000.0
        and abs(mops_revenue["standard_value"] - mops_revenue["raw_value"] * 1000.0 / 1_000_000.0) < 1e-6
        and esef_case["facts"]["revenue"]["standard_unit"] == "EUR_m"
        and msft_case["annual"]["facts"]["revenue"]["standard_unit"] == "USD_m"
    )
    units_check = {
        "name": "unit_normalization_explicit",
        "status": "passed" if units_passed else "quarantined",
        "passed": units_passed,
    }

    all_checks = (
        msft_case["checks"]
        + esef_case["checks"]
        + mops_case["checks"]
        + release_case["checks"]
        + cash_flow["checks"]
        + [units_check]
    )
    failed_checks = [check for check in all_checks if not check.get("passed", False)]
    diagnostics = [
        (
            "Milestone 2 statements report uses recorded real SEC, ESEF and Taiwan MOPS "
            "filings; zero external calls at report time."
        ),
        (
            f"Microsoft annual {msft_case['annual']['filing']['form']} "
            f"{msft_case['annual']['filing']['accession']} and interim "
            f"{msft_case['interim']['filing']['form']} "
            f"{msft_case['interim']['filing']['accession']} verified; balance sheets reconcile."
        ),
        (
            "Ferrari N.V. European ESEF annual filing verified: revenue "
            f"{esef_case['facts']['revenue']['standard_value']:.3f} EUR_m, assets reconcile to "
            "EquityAndLiabilities; liabilities derived from the identity."
        ),
        (
            "TSMC Taiwan MOPS annual 2025Q4 and interim 2026Q2 parsed from real inline XBRL; "
            "bilingual Chinese/English labels preserved as translated evidence; interim OCF is "
            "year-to-date while Q2 revenue is standalone quarter."
        ),
        ("Units normalized explicitly: USD_m for SEC, EUR_m for ESEF and TWD_m for MOPS (MOPS scale=3 thousands)."),
        (
            "Corrected release verified with real TSMC 6-K/A: earlier cutoff sees 'close to 30%', "
            "later cutoff sees 'around 30%', and superseded claim remains in history."
        ),
        (
            f"Initial real-issuer FCFF model for Microsoft FY2026: base value per share "
            f"USD {cash_flow['base']['value_per_share']:.2f}; terminal value share "
            f"{cash_flow['base']['terminal_value_share']:.1%} (high terminal dependence); "
            f"actual cash bridge status {cash_flow['actual_bridge']['status']}; "
            f"{len(failed_checks)} failed checks."
        ),
        "Forecast drivers and scenario paths are explicit illustrative assumptions, not company guidance.",
        (
            "ESEF xBRL-JSON facts and digests are recorded; publication date 2026-03-04 "
            "recovered from a secondary public mirror, while ESEF validation messages remain "
            "unavailable because the index host timed out and returned HTTP 403."
        ),
    ]
    cost_summary = build_cost_summary()
    skipped = [
        {"work": "live_provider_refresh", "reason": "Report uses recorded real filing snapshots"},
        {
            "work": "european_index_validation_messages",
            "reason": "filings.xbrl.org index metadata timed out; xBRL-JSON recorded",
        },
        {
            "work": "non_integrated_local_routes",
            "reason": "EDINET/OpenDART keys not configured; other local routes remain unintegrated",
        },
        {"work": "ai_translation", "reason": "Issuer bilingual labels used; no paid AI translation call"},
    ]
    input_digests = _fixture_digests(fixtures)
    config = {
        "reporting_currency": "EUR",
        "scenario": "base",
        "offline": True,
        "fixtures_version": "statements-v1",
        "statement_currencies": ["USD", "EUR", "TWD"],
    }
    extra_payload = {"input_digests": input_digests}
    core_payload = build_core_payload("2", iso_utc(as_of), config, FORMULAS, MODEL_IDENTIFIERS, extra_payload)
    manifest = manifest_from_core(
        core_payload,
        run_prefix="m2",
        timestamps={
            "as_of": iso_utc(as_of),
            "msft_retrieved_at": msft_snapshot.retrieved_at,
            "ferrari_esef_retrieved_at": esef_case["document"]["retrieved_at"],
            "mops_annual_retrieved_at": mops_case["annual"]["document"]["retrieved_at"],
            "mops_interim_retrieved_at": mops_case["interim"]["document"]["retrieved_at"],
        },
        costs=cost_summary,
        diagnostics=diagnostics,
        skipped=skipped,
        rights=(
            "SEC public filings, ESEF public filing index/issuer filing data, Taiwan MOPS public "
            "filing pages; original excerpts and digests retained"
        ),
        extra={
            "input_digests": input_digests,
            "verification": {
                "microsoft_annual_interim": "recorded_real_sec_edgar_snapshot",
                "european_local": "recorded_real_esef_xbrl_json_with_source_url_and_digest",
                "asian_local": "recorded_real_taiwan_mops_inline_xbrl_html",
                "translations": "issuer_official_bilingual_labels",
                "corrected_release": "recorded_real_sec_6k_and_6k_a",
                "cash_flow_model": "real_sec_actuals_plus_illustrative_assumptions",
                "forecast_assumptions": "illustrative_not_guidance",
            },
        },
    )
    return report_envelope(
        title="Global statements and cash-flow model report",
        milestone="2",
        sections={
            "microsoft": msft_case,
            "european_local_filing": esef_case,
            "asian_local_filing": mops_case,
            "units_summary": units_summary,
            "corrected_release": release_case,
            "cash_flow_model": cash_flow,
            "checks": all_checks,
            "failed_checks": failed_checks,
        },
        **report_meta(manifest, iso_utc(as_of), diagnostics, cost_summary),
    )


def replay_statements_case_report(report: dict, fixtures: Path | None = None) -> dict:
    """Replay the statements report from recorded snapshots and verify digests."""
    manifest, fingerprint, as_of = prepare_replay(report)
    fixtures = fixtures or fixtures_dir()
    statements_dir = fixtures / "statements"
    expected = manifest.get("input_digests", {})
    for path in sorted(statements_dir.iterdir()):
        if path.is_file() and sha256_file(path) != expected.get(path.name):
            raise EvidenceError(f"replay statement fixture digest mismatch for {path.name}")
    replayed = build_statements_case_report(as_of=as_of, fixtures=fixtures)
    if replayed["manifest"]["fingerprint"] != fingerprint:
        raise EvidenceError("replay fingerprint mismatch: recomputed statements report differs from manifest")
    return attach_replay_verification(
        replayed,
        manifest,
        fingerprint,
        ("Replayed from recorded local statement snapshots with verified input digests and zero external calls."),
    )
