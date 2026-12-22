"""Fictional issuer, evidence and listing fixtures for the offline case."""

import hashlib
from dataclasses import dataclass
from datetime import UTC, date, datetime

from ..data.evidence import EvidenceRecord
from ..market.identity import Issuer, Listing, Security
from ..valuation.dcf import ValuationInputs

DUTY_RATE_KEY = "policy.eu.import_duty.hs6907.rate"
FX_EURUSD_KEY = "fx.eur_usd.spot"
AURORA_ADR_RATIO_KEY = "security.aurora_adr.ordinary_shares_per_unit"
AURORA_RECOVERY_KEY = "company.aurora.recovery_rate"
AURORA_CUSTOMS_KEY = "company.aurora.customs_value"
AURORA_TAX_KEY = "company.aurora.tax_rate"
BOREALIS_RECOVERY_KEY = "company.borealis.recovery_rate"
BOREALIS_CUSTOMS_KEY = "company.borealis.customs_value"
BOREALIS_TAX_KEY = "company.borealis.tax_rate"

EARLY_AS_OF = datetime(2026, 5, 1, 0, 0, tzinfo=UTC)
REVISED_AS_OF = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
DEFAULT_AS_OF = EARLY_AS_OF


@dataclass(frozen=True)
class CompanySpec:
    """Fictional company specification for the offline case."""

    company_id: str
    issuer: Issuer
    securities: tuple[Security, ...]
    listings: tuple[Listing, ...]
    base_inputs: ValuationInputs
    recovery_key: str
    customs_key: str
    tax_key: str
    recovery_override_key: str
    duration_years: int
    baseline_ebit: float
    volume_decline_rate: float


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _dt(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


def _record(
    evidence_id: str,
    factor_key: str,
    metric: str,
    entity: str,
    value: float,
    unit: str,
    available_at: datetime,
    source_document_id: str,
    source_url: str,
    locator: str,
    publisher: str,
    version: int,
    currency: str | None = None,
    supersedes: str | None = None,
    retrieved_at: datetime | None = None,
) -> EvidenceRecord:
    return EvidenceRecord(
        evidence_id=evidence_id,
        factor_key=factor_key,
        metric=metric,
        entity=entity,
        value=value,
        unit=unit,
        currency=currency,
        available_at=available_at,
        retrieved_at=retrieved_at or available_at,
        source_document_id=source_document_id,
        source_url=source_url,
        locator=locator,
        publisher=publisher,
        content_digest=_digest(f"{source_document_id}|{locator}|{value}|{unit}"),
        version=version,
        supersedes=supersedes,
        rights="synthetic-fixture",
    )


def fixture_evidence() -> list[EvidenceRecord]:
    """Return fictional evidence records for the offline case."""
    published_v1 = _dt(2026, 1, 15, 9)
    published_v2 = _dt(2026, 6, 12, 14, 30)
    return [
        _record(
            "EV_DUTY_RATE_V1",
            DUTY_RATE_KEY,
            "import_duty_rate",
            "EU customs tariff HS6907",
            0.05,
            "fraction",
            published_v1,
            "fixture-duty-rule-v1",
            "fixture://sources/eu-duty-rule-v1",
            "Annex I, line 4",
            "Fictional Customs Authority",
            1,
        ),
        _record(
            "EV_DUTY_RATE_V2",
            DUTY_RATE_KEY,
            "import_duty_rate",
            "EU customs tariff HS6907",
            0.07,
            "fraction",
            published_v2,
            "fixture-duty-rule-v2",
            "fixture://sources/eu-duty-rule-v2",
            "Corrected Annex I, line 4",
            "Fictional Customs Authority",
            2,
            supersedes="EV_DUTY_RATE_V1",
        ),
        _record(
            "EV_FX_EURUSD",
            FX_EURUSD_KEY,
            "fx_rate",
            "EUR/USD",
            1.10,
            "USD_per_EUR",
            published_v1,
            "fixture-fx-snapshot-2026-01-15",
            "fixture://sources/fx-2026-01-15",
            "Daily close table, row EUR/USD",
            "Fictional Market Data Service",
            1,
        ),
        _record(
            "EV_AURORA_ADR_RATIO",
            AURORA_ADR_RATIO_KEY,
            "ordinary_shares_per_adr",
            "Aurora Ceramics AG ADR",
            2.0,
            "shares",
            _dt(2020, 12, 15),
            "fixture-aurora-adr-terms",
            "fixture://sources/aurora-adr-terms",
            "Depositary receipt ratio",
            "Fictional Depositary Bank",
            1,
        ),
        _record(
            "EV_AURORA_RECOVERY_V1",
            AURORA_RECOVERY_KEY,
            "customer_recovery_rate",
            "Aurora Ceramics AG",
            0.60,
            "fraction",
            published_v1,
            "fixture-aurora-tariff-memo-v1",
            "fixture://sources/aurora-tariff-memo-v1",
            "Table 1, customer recovery",
            "Aurora Ceramics AG (fictional)",
            1,
        ),
        _record(
            "EV_AURORA_CUSTOMS",
            AURORA_CUSTOMS_KEY,
            "annual_customs_value",
            "Aurora Ceramics AG",
            1000.0,
            "EUR_m",
            published_v1,
            "fixture-aurora-tariff-memo-v1",
            "fixture://sources/aurora-tariff-memo-v1",
            "Table 1, customs value",
            "Aurora Ceramics AG (fictional)",
            1,
            currency="EUR",
        ),
        _record(
            "EV_AURORA_TAX",
            AURORA_TAX_KEY,
            "tax_rate",
            "Aurora Ceramics AG",
            0.25,
            "fraction",
            published_v1,
            "fixture-aurora-tax-profile",
            "fixture://sources/aurora-tax-profile",
            "Effective cash tax rate",
            "Aurora Ceramics AG (fictional)",
            1,
        ),
        _record(
            "EV_BOREALIS_RECOVERY_V1",
            BOREALIS_RECOVERY_KEY,
            "customer_recovery_rate",
            "Borealis Freight Systems SA",
            0.30,
            "fraction",
            published_v1,
            "fixture-borealis-tariff-memo-v1",
            "fixture://sources/borealis-tariff-memo-v1",
            "Table 1, customer recovery",
            "Borealis Freight Systems SA (fictional)",
            1,
        ),
        _record(
            "EV_BOREALIS_CUSTOMS",
            BOREALIS_CUSTOMS_KEY,
            "annual_customs_value",
            "Borealis Freight Systems SA",
            400.0,
            "EUR_m",
            published_v1,
            "fixture-borealis-tariff-memo-v1",
            "fixture://sources/borealis-tariff-memo-v1",
            "Table 1, customs value",
            "Borealis Freight Systems SA (fictional)",
            1,
            currency="EUR",
        ),
        _record(
            "EV_BOREALIS_TAX",
            BOREALIS_TAX_KEY,
            "tax_rate",
            "Borealis Freight Systems SA",
            0.20,
            "fraction",
            published_v1,
            "fixture-borealis-tax-profile",
            "fixture://sources/borealis-tax-profile",
            "Effective cash tax rate",
            "Borealis Freight Systems SA (fictional)",
            1,
        ),
    ]


def fixture_companies() -> tuple[CompanySpec, ...]:
    """Return fictional company specifications for the offline case."""
    aurora = CompanySpec(
        company_id="aurora",
        issuer=Issuer(
            issuer_id="ISSUER_AURORA",
            name="Aurora Ceramics AG",
            legal_name="Aurora Ceramics Aktiengesellschaft",
            reporting_currency="EUR",
            lei="549300AURORA00000001",
            cik="0000000001",
        ),
        securities=(
            Security(
                security_id="SEC_AURORA_ORD",
                issuer_id="ISSUER_AURORA",
                share_class="ordinary",
                voting_rights="one vote per share",
                ordinary_shares_per_unit=1.0,
                currency="EUR",
            ),
            Security(
                security_id="SEC_AURORA_ADR",
                issuer_id="ISSUER_AURORA",
                share_class="sponsored ADR",
                voting_rights="one vote per two ordinary shares",
                ordinary_shares_per_unit=2.0,
                currency="USD",
            ),
        ),
        listings=(
            Listing(
                listing_id="LST_AURORA_XETR",
                security_id="SEC_AURORA_ORD",
                ticker="AURA",
                mic="XETR",
                currency="EUR",
                venue="Xetra",
                calendar="XETR",
                valid_from=date(2020, 1, 2),
            ),
            Listing(
                listing_id="LST_AURORA_XNYS",
                security_id="SEC_AURORA_ADR",
                ticker="AURAY",
                mic="XNYS",
                currency="USD",
                venue="New York Stock Exchange",
                calendar="XNYS",
                valid_from=date(2021, 3, 1),
            ),
        ),
        base_inputs=ValuationInputs(
            fcff_forecast=(92.0, 96.0),
            terminal_growth=0.03,
            wacc=0.09,
            net_debt=200.0,
            diluted_shares=200.0,
            currency="EUR",
        ),
        recovery_key=AURORA_RECOVERY_KEY,
        customs_key=AURORA_CUSTOMS_KEY,
        tax_key=AURORA_TAX_KEY,
        recovery_override_key="aurora.recovery_rate",
        duration_years=1,
        baseline_ebit=0.0,
        volume_decline_rate=0.0,
    )
    borealis = CompanySpec(
        company_id="borealis",
        issuer=Issuer(
            issuer_id="ISSUER_BOREALIS",
            name="Borealis Freight Systems SA",
            legal_name="Borealis Freight Systems Société Anonyme",
            reporting_currency="EUR",
            lei="549300BOREALIS000001",
        ),
        securities=(
            Security(
                security_id="SEC_BOREALIS_ORD",
                issuer_id="ISSUER_BOREALIS",
                share_class="ordinary",
                voting_rights="one vote per share",
                ordinary_shares_per_unit=1.0,
                currency="EUR",
            ),
        ),
        listings=(
            Listing(
                listing_id="LST_BOREALIS_XPAR",
                security_id="SEC_BOREALIS_ORD",
                ticker="BORE",
                mic="XPAR",
                currency="EUR",
                venue="Euronext Paris",
                calendar="XPAR",
                valid_from=date(2019, 6, 3),
            ),
        ),
        base_inputs=ValuationInputs(
            fcff_forecast=(40.0, 45.0, 48.0),
            terminal_growth=0.025,
            wacc=0.10,
            net_debt=50.0,
            diluted_shares=80.0,
            currency="EUR",
        ),
        recovery_key=BOREALIS_RECOVERY_KEY,
        customs_key=BOREALIS_CUSTOMS_KEY,
        tax_key=BOREALIS_TAX_KEY,
        recovery_override_key="borealis.recovery_rate",
        duration_years=3,
        baseline_ebit=120.0,
        volume_decline_rate=0.0,
    )
    return (aurora, borealis)
