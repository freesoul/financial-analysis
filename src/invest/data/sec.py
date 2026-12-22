"""SEC EDGAR submissions, company facts normalization and filing selection."""

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from ..artifacts import dedupe_and_sort, iso_utc, parse_iso
from ..errors import ProviderError, ValidationError
from ..facts import FactPeriodUnit
from .http import CachedHttpClient, HttpResponse

TAG_TO_METRIC = {
    ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"): "revenue",
    ("us-gaap", "Revenues"): "revenue",
    ("us-gaap", "SalesRevenueNet"): "revenue",
    ("ifrs-full", "Revenue"): "revenue",
    ("us-gaap", "NetIncomeLoss"): "net_income",
    ("ifrs-full", "ProfitLoss"): "net_income",
    ("us-gaap", "Assets"): "assets",
    ("ifrs-full", "Assets"): "assets",
    ("us-gaap", "Liabilities"): "liabilities",
    ("ifrs-full", "Liabilities"): "liabilities",
    ("us-gaap", "StockholdersEquity"): "equity",
    ("ifrs-full", "Equity"): "equity",
    ("us-gaap", "LiabilitiesAndStockholdersEquity"): "liabilities_and_equity",
    ("ifrs-full", "EquityAndLiabilities"): "liabilities_and_equity",
    ("us-gaap", "NetCashProvidedByUsedInOperatingActivities"): "operating_cash_flow",
    ("ifrs-full", "CashFlowsFromUsedInOperatingActivities"): "operating_cash_flow",
    ("us-gaap", "CashAndCashEquivalentsAtCarryingValue"): "cash_and_equivalents",
    ("ifrs-full", "CashAndCashEquivalents"): "cash_and_equivalents",
    ("us-gaap", "OperatingIncomeLoss"): "operating_income",
    ("us-gaap", "IncomeTaxExpenseBenefit"): "income_tax_expense",
    (
        "us-gaap",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
    ): "pretax_income",
    ("us-gaap", "Depreciation"): "depreciation",
    ("us-gaap", "AmortizationOfIntangibleAssets"): "amortization_intangibles",
    ("us-gaap", "FinanceLeaseRightOfUseAssetAmortization"): "rou_amortization",
    ("us-gaap", "PaymentsToAcquirePropertyPlantAndEquipment"): "capex",
    ("us-gaap", "IncomeTaxesPaidNet"): "cash_taxes_paid",
    ("us-gaap", "InterestExpenseNonoperating"): "interest_expense",
    ("us-gaap", "NonoperatingIncomeExpense"): "nonoperating_income",
    ("us-gaap", "IncreaseDecreaseInAccountsReceivable"): "nwc_receivables",
    ("us-gaap", "IncreaseDecreaseInInventories"): "nwc_inventories",
    ("us-gaap", "IncreaseDecreaseInOtherCurrentAssets"): "nwc_other_current_assets",
    ("us-gaap", "IncreaseDecreaseInOtherNoncurrentAssets"): "nwc_other_noncurrent_assets",
    ("us-gaap", "IncreaseDecreaseInAccountsPayable"): "nwc_payables",
    ("us-gaap", "IncreaseDecreaseInAccruedIncomeTaxesPayable"): "nwc_accrued_taxes",
    ("us-gaap", "IncreaseDecreaseInContractWithCustomerLiability"): "nwc_contract_liabilities",
    ("us-gaap", "IncreaseDecreaseInOtherCurrentLiabilities"): "nwc_other_current_liabilities",
    ("us-gaap", "IncreaseDecreaseInOtherNoncurrentLiabilities"): "nwc_other_noncurrent_liabilities",
    ("us-gaap", "ShortTermInvestments"): "short_term_investments",
    ("us-gaap", "LongTermDebt"): "total_debt",
    ("us-gaap", "WeightedAverageNumberOfDilutedSharesOutstanding"): "diluted_shares",
}

FILING_FORMS = ("10-K", "10-Q", "8-K", "20-F", "6-K", "15-12G", "25-NSE")

SEC_SUBMISSIONS_BASE = "https://data.sec.gov/submissions"
SEC_FACTS_BASE = "https://data.sec.gov/api/xbrl/companyfacts"
SEC_ARCHIVES_BASE = "https://www.sec.gov/Archives/edgar/data"


def _utc_now() -> datetime:
    return datetime.now(UTC)


def padded_cik(cik: str | int) -> str:
    """Return a zero-padded 10-digit SEC CIK."""
    return str(cik).strip().lstrip("0").zfill(10)


def submissions_url(cik: str | int) -> str:
    """Build the SEC submissions URL for a CIK."""
    return f"{SEC_SUBMISSIONS_BASE}/CIK{padded_cik(cik)}.json"


def companyfacts_url(cik: str | int) -> str:
    """Build the SEC companyfacts URL for a CIK."""
    return f"{SEC_FACTS_BASE}/CIK{padded_cik(cik)}.json"


def filing_document_url(
    cik: str | int,
    accession: str,
    primary_document: str,
) -> str:
    """Build the SEC filing document URL."""
    return f"{SEC_ARCHIVES_BASE}/{int(str(cik))}/{accession.replace('-', '')}/{primary_document}"


@dataclass(frozen=True)
class SecFiling:
    """SEC filing metadata with acceptance and source URLs."""

    cik: str
    accession: str
    form: str
    filing_date: date
    report_date: date | None
    accepted_at: datetime
    primary_document: str
    items: str
    is_xbrl: bool
    source_url: str

    def available_at(self) -> datetime:
        """Return the timestamp at which the record becomes available."""
        return self.accepted_at

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary representation."""
        return {
            "cik": self.cik,
            "accession": self.accession,
            "form": self.form,
            "filing_date": self.filing_date.isoformat(),
            "report_date": self.report_date.isoformat() if self.report_date else None,
            "accepted_at": iso_utc(self.accepted_at),
            "available_at": iso_utc(self.available_at()),
            "primary_document": self.primary_document,
            "items": self.items,
            "is_xbrl": self.is_xbrl,
            "source_url": self.source_url,
        }


@dataclass(frozen=True)
class NormalizedFact(FactPeriodUnit):
    """Normalized SEC XBRL fact with original tag and period."""

    metric: str
    original_tag: str
    taxonomy: str
    raw_value: float
    source_unit: str
    scale: float
    value: float
    fiscal_year: int | None
    form: str
    accession: str
    filed_date: date
    available_at: datetime
    source_url: str
    dimensions: dict[str, str]
    accounting_basis: str

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary representation."""
        return {
            "metric": self.metric,
            "original_tag": self.original_tag,
            "taxonomy": self.taxonomy,
            "raw_value": self.raw_value,
            "source_unit": self.source_unit,
            "scale": self.scale,
            "value": self.value,
            **self.period_to_dict(),
            "fiscal_year": self.fiscal_year,
            "form": self.form,
            "accession": self.accession,
            "filed_date": self.filed_date.isoformat(),
            "available_at": iso_utc(self.available_at),
            "source_url": self.source_url,
            "dimensions": dict(self.dimensions),
            "accounting_basis": self.accounting_basis,
        }


class SecCompanySnapshot:
    """Recorded SEC submissions and company facts snapshot."""

    def __init__(self, payload: dict[str, Any], base_dir: Path | None = None) -> None:
        self.payload = payload
        self.base_dir = base_dir
        self.cik = str(payload["cik"])
        self.entity_name = payload.get("entity_name", "")
        self.retrieved_at = payload.get("retrieved_at")
        self.source_urls = payload.get("source_urls", {})
        self.source_digests = payload.get("source_digests", {})
        self.transformations = payload.get("transformations", [])
        self._filings = self._parse_filings(payload.get("submissions", {}))
        self._facts = self._parse_facts(payload.get("companyfacts", {}))
        self.primary_document = payload.get("primary_document")

    @classmethod
    def load(cls, path: str | Path) -> "SecCompanySnapshot":
        """Load a recorded snapshot or value from disk."""
        snapshot_path = Path(path)
        payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
        return cls(payload, base_dir=snapshot_path.parent)

    def _parse_filings(self, submissions: dict[str, Any]) -> list[SecFiling]:
        recent = submissions.get("filings", {}).get("recent", {})
        forms = recent.get("form", [])
        filings: list[SecFiling] = []
        for index, form in enumerate(forms):
            accession = recent["accessionNumber"][index]
            filing_date = date.fromisoformat(recent["filingDate"][index])
            report_raw = recent.get("reportDate", [None] * len(forms))[index]
            report_date = date.fromisoformat(report_raw) if report_raw else None
            accepted_raw = recent.get("acceptanceDateTime", [None] * len(forms))[index]
            if accepted_raw:
                accepted_at = parse_iso(accepted_raw)
            else:
                accepted_at = datetime.combine(filing_date + timedelta(days=1), datetime.min.time(), UTC)
            primary_document = recent.get("primaryDocument", [""] * len(forms))[index]
            items = recent.get("items", [""] * len(forms))[index] or ""
            is_xbrl = bool(recent.get("isXBRL", [0] * len(forms))[index])
            filings.append(
                SecFiling(
                    cik=padded_cik(self.cik),
                    accession=accession,
                    form=form,
                    filing_date=filing_date,
                    report_date=report_date,
                    accepted_at=accepted_at,
                    primary_document=primary_document,
                    items=items,
                    is_xbrl=is_xbrl,
                    source_url=filing_document_url(self.cik, accession, primary_document),
                )
            )
        return sorted(
            filings,
            key=lambda filing: (filing.accepted_at, filing.filing_date, filing.accession),
            reverse=True,
        )

    def _parse_facts(self, companyfacts: dict[str, Any]) -> list[NormalizedFact]:
        filing_by_accession = {filing.accession: filing for filing in self._filings}
        facts_root = companyfacts.get("facts", {})
        normalized: list[NormalizedFact] = []
        for taxonomy, tags in facts_root.items():
            if not isinstance(tags, dict):
                continue
            for tag, tag_payload in tags.items():
                metric = TAG_TO_METRIC.get((taxonomy, tag))
                if metric is None:
                    continue
                for unit, records in tag_payload.get("units", {}).items():
                    if unit != "shares" and (len(unit) != 3 or unit != unit.upper()):
                        continue
                    for record in records:
                        if "val" not in record or "end" not in record or "accn" not in record:
                            continue
                        if "filed" not in record or "form" not in record:
                            continue
                        accession = record["accn"]
                        filing = filing_by_accession.get(accession)
                        filed_date = date.fromisoformat(record["filed"])
                        if filing is not None:
                            available_at = filing.accepted_at
                            source_url = filing.source_url
                        else:
                            available_at = datetime.combine(
                                filed_date + timedelta(days=1),
                                datetime.min.time(),
                                UTC,
                            )
                            source_url = companyfacts_url(self.cik)
                        start = date.fromisoformat(record["start"]) if record.get("start") else None
                        end = date.fromisoformat(record["end"])
                        raw_value = float(record["val"])
                        scale = 1_000_000.0
                        normalized.append(
                            NormalizedFact(
                                metric=metric,
                                original_tag=f"{taxonomy}:{tag}",
                                taxonomy=taxonomy,
                                raw_value=raw_value,
                                source_unit=unit,
                                scale=scale,
                                value=raw_value / scale,
                                standard_unit=f"{unit}_m",
                                currency=unit,
                                period_start=start,
                                period_end=end,
                                instant=end if start is None else None,
                                fiscal_year=(int(record["fy"]) if record.get("fy") is not None else None),
                                fiscal_period=record.get("fp"),
                                form=record["form"],
                                accession=accession,
                                filed_date=filed_date,
                                available_at=available_at,
                                source_url=source_url,
                                dimensions={},
                                accounting_basis=("US GAAP" if taxonomy == "us-gaap" else "IFRS"),
                            )
                        )
        return dedupe_and_sort(
            normalized,
            key_func=lambda fact: (
                fact.metric,
                fact.original_tag,
                fact.accession,
                fact.period_start,
                fact.period_end,
                fact.raw_value,
                fact.source_unit,
            ),
            sort_key=lambda fact: (
                fact.metric,
                fact.period_end,
                fact.available_at,
                fact.accession,
                fact.original_tag,
            ),
        )

    @property
    def filings(self) -> list[SecFiling]:
        """Return parsed filings from the snapshot."""
        return list(self._filings)

    @property
    def facts(self) -> list[NormalizedFact]:
        """Return normalized facts from the snapshot."""
        return list(self._facts)

    def filings_as_of(
        self,
        as_of: datetime,
        forms: tuple[str, ...] | None = None,
    ) -> list[SecFiling]:
        """Return filings accepted by the cutoff date."""
        if as_of.tzinfo is None:
            raise ValidationError("as_of requires an explicit timezone")
        cutoff = as_of.astimezone(UTC)
        result = [
            filing
            for filing in self._filings
            if filing.accepted_at <= cutoff and (forms is None or filing.form in forms)
        ]
        return result

    def latest_filing(
        self,
        as_of: datetime,
        forms: tuple[str, ...] = ("10-K", "20-F"),
    ) -> SecFiling | None:
        """Return the latest annual filing available before the cutoff."""
        candidates = self.filings_as_of(as_of, forms=forms)
        if not candidates:
            return None
        return max(
            candidates,
            key=lambda filing: (
                filing.report_date or date.min,
                filing.accepted_at,
                filing.filing_date,
                filing.accession,
            ),
        )

    def facts_as_of(
        self,
        metric: str,
        as_of: datetime,
        accession: str | None = None,
        annual_only: bool = False,
    ) -> list[NormalizedFact]:
        """Return facts available at a cutoff for a metric."""
        if as_of.tzinfo is None:
            raise ValidationError("as_of requires an explicit timezone")
        cutoff = as_of.astimezone(UTC)
        facts = [
            fact
            for fact in self._facts
            if fact.metric == metric
            and fact.available_at <= cutoff
            and (accession is None or fact.accession == accession)
            and (not annual_only or fact.form in ("10-K", "20-F"))
        ]
        return sorted(
            facts,
            key=lambda fact: (
                fact.period_end,
                fact.available_at,
                fact.accession,
                fact.original_tag,
            ),
        )

    def facts_for_accession(self, accession: str) -> list[NormalizedFact]:
        """Return facts belonging to a filing accession."""
        return [fact for fact in self._facts if fact.accession == accession]

    def select_fact(
        self,
        metric: str,
        as_of: datetime,
        accession: str | None = None,
        annual_only: bool = False,
    ) -> NormalizedFact | None:
        """Select the latest available fact for a metric."""
        facts = self.facts_as_of(metric, as_of, accession=accession, annual_only=annual_only)
        if not facts:
            return None
        return max(
            facts,
            key=lambda fact: (
                fact.period_end,
                fact.available_at,
                fact.accession,
                fact.original_tag,
            ),
        )


def reconcile_balance_sheet(facts: dict[str, NormalizedFact]) -> dict:
    """Check that assets equal liabilities plus equity."""
    assets = facts.get("assets")
    liabilities = facts.get("liabilities")
    equity = facts.get("equity")
    if assets is None or liabilities is None or equity is None:
        return {
            "name": "assets_equal_liabilities_plus_equity",
            "status": "missing_inputs",
            "passed": False,
            "difference": None,
            "tolerance": None,
            "message": "Assets, liabilities or equity fact is missing",
        }
    difference = assets.value - (liabilities.value + equity.value)
    tolerance = max(1.0, abs(assets.value) * 1e-6)
    passed = abs(difference) <= tolerance
    return {
        "name": "assets_equal_liabilities_plus_equity",
        "status": "passed" if passed else "quarantined",
        "passed": passed,
        "assets": assets.value,
        "liabilities": liabilities.value,
        "equity": equity.value,
        "difference": difference,
        "tolerance": tolerance,
        "unit": assets.standard_unit,
        "message": (
            "Assets reconcile to liabilities plus equity"
            if passed
            else "Material balance-sheet difference; show both versions"
        ),
    }


class SecEdgarClient:
    """Live SEC EDGAR client using the cached HTTP layer."""

    def __init__(self, http: CachedHttpClient) -> None:
        self.http = http

    def fetch_submissions(self, cik: str | int) -> tuple[dict, HttpResponse]:
        """Fetch SEC submissions for a CIK."""
        url = submissions_url(cik)
        response = self.http.get(url)
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ProviderError(f"HTTP {response.status} from {url}")
        return response.json(), response

    def fetch_companyfacts(self, cik: str | int) -> tuple[dict, HttpResponse]:
        """Fetch company facts for a CIK."""
        url = companyfacts_url(cik)
        response = self.http.get(url)
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ProviderError(f"HTTP {response.status} from {url}")
        return response.json(), response

    def fetch_filing_document(
        self,
        cik: str | int,
        accession: str,
        primary_document: str,
    ) -> tuple[bytes, HttpResponse]:
        """Fetch a filing primary document from EDGAR."""
        url = filing_document_url(cik, accession, primary_document)
        response = self.http.get(url)
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ProviderError(f"HTTP {response.status} from {url}")
        return response.body, response

    def probe(self, cik: str | int) -> dict:
        """Probe provider endpoints and summarize available fields."""
        result: dict[str, Any] = {"cik": padded_cik(cik)}
        url = submissions_url(cik)
        response = self.http.get(url)
        result["submissions_url"] = url
        result["submissions_status"] = response.status
        result["submissions_bytes"] = len(response.body)
        result["submissions_sha256"] = response.sha256
        if response.status == 200:
            payload = response.json()
            filings = SecCompanySnapshot({"cik": padded_cik(cik), "submissions": payload}).filings
            forms = sorted({filing.form for filing in filings if filing.form in FILING_FORMS})
            result["submissions_name"] = payload.get("name")
            result["submissions_tickers"] = payload.get("tickers", [])
            result["submissions_exchanges"] = payload.get("exchanges", [])
            result["forms"] = forms
            result["latest_filing_date"] = max((filing.filing_date.isoformat() for filing in filings), default=None)
        facts_url = companyfacts_url(cik)
        facts_response = self.http.get(facts_url)
        result["companyfacts_url"] = facts_url
        result["companyfacts_status"] = facts_response.status
        result["companyfacts_bytes"] = len(facts_response.body)
        if facts_response.status == 200:
            facts_payload = facts_response.json()
            counts = {
                taxonomy: len(tags)
                for taxonomy, tags in facts_payload.get("facts", {}).items()
                if isinstance(tags, dict)
            }
            tags = set()
            for taxonomy, mapping in facts_payload.get("facts", {}).items():
                if isinstance(mapping, dict):
                    for tag in mapping:
                        tags.add((taxonomy, tag))
            result["tag_counts"] = counts
            result["core_fields"] = {
                "revenue": any(
                    (taxonomy, tag) in tags
                    for taxonomy, tag in TAG_TO_METRIC
                    if TAG_TO_METRIC[(taxonomy, tag)] == "revenue"
                ),
                "net_income": any(
                    (taxonomy, tag) in tags
                    for taxonomy, tag in TAG_TO_METRIC
                    if TAG_TO_METRIC[(taxonomy, tag)] == "net_income"
                ),
                "assets": any(
                    (taxonomy, tag) in tags
                    for taxonomy, tag in TAG_TO_METRIC
                    if TAG_TO_METRIC[(taxonomy, tag)] == "assets"
                ),
                "operating_cash_flow": any(
                    (taxonomy, tag) in tags
                    for taxonomy, tag in TAG_TO_METRIC
                    if TAG_TO_METRIC[(taxonomy, tag)] == "operating_cash_flow"
                ),
            }
        return result
