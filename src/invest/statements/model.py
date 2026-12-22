"""Shared statement facts, translation evidence and release version models."""

from dataclasses import dataclass
from datetime import UTC, date, datetime

from ..artifacts import dedupe_and_sort
from ..facts import FactPeriodUnit

COMMON_IFRS_METRIC_MAP = {
    "ifrs-full:Revenue": "revenue",
    "ifrs-full:ProfitLoss": "profit_loss",
    "ifrs-full:Assets": "assets",
    "ifrs-full:Liabilities": "liabilities",
    "ifrs-full:Equity": "equity",
    "ifrs-full:EquityAndLiabilities": "equity_and_liabilities",
    "ifrs-full:CashFlowsFromUsedInOperatingActivities": "operating_cash_flow",
    "ifrs-full:CashAndCashEquivalents": "cash_and_equivalents",
    "ifrs-full:Borrowings": "borrowings",
}


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class TranslationEvidence:
    """Original text and reviewed translation for a local-language claim."""

    evidence_id: str
    source_language: str
    original_text: str
    translated_text: str
    translator: str
    review_status: str
    source_url: str
    locator: str

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary representation."""
        return {
            "evidence_id": self.evidence_id,
            "source_language": self.source_language,
            "original_text": self.original_text,
            "translated_text": self.translated_text,
            "translator": self.translator,
            "review_status": self.review_status,
            "source_url": self.source_url,
            "locator": self.locator,
        }

    def require_reviewed(self) -> str:
        """Return the translated text only when the translation is reviewed."""
        if self.review_status not in (
            "verified_issuer_bilingual",
            "reviewed",
            "reviewed_by_analyst",
        ):
            message = (
                f"translation {self.evidence_id} is {self.review_status!r}; "
                "critical unresolved translation blocks calculation"
            )
            raise TranslationError(message)
        if not self.translated_text.strip():
            raise TranslationError(f"translation {self.evidence_id} is empty")
        return self.translated_text


class TranslationError(ValueError):
    """Raised when a critical translation is not reviewed."""


@dataclass(frozen=True)
class StatementFact(FactPeriodUnit):
    """A normalized fact extracted from a filing document."""

    source_id: str
    entity_id: str
    metric: str
    concept: str
    raw_value: float
    raw_unit: str
    source_multiplier: float
    standard_value: float
    period_kind: str
    cumulative: bool
    dimensions: dict[str, str]
    accounting_basis: str
    language: str
    source_url: str
    locator: str
    available_at: datetime
    original_label: str | None = None
    translated_label: str | None = None
    translation: TranslationEvidence | None = None

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary representation."""
        return {
            "source_id": self.source_id,
            "entity_id": self.entity_id,
            "metric": self.metric,
            "concept": self.concept,
            "raw_value": self.raw_value,
            "raw_unit": self.raw_unit,
            "source_multiplier": self.source_multiplier,
            "standard_value": self.standard_value,
            **self.period_to_dict(),
            "period_kind": self.period_kind,
            "cumulative": self.cumulative,
            "dimensions": dict(self.dimensions),
            "accounting_basis": self.accounting_basis,
            "language": self.language,
            "source_url": self.source_url,
            "locator": self.locator,
            "available_at": _iso(self.available_at),
            "original_label": self.original_label,
            "translated_label": self.translated_label,
            "translation": self.translation.to_dict() if self.translation else None,
        }


@dataclass(frozen=True)
class FactContext:
    """Shared document provenance for a normalized statement fact."""

    source_id: str
    entity_id: str
    currency: str
    available_at: datetime
    accounting_basis: str
    language: str
    source_url: str


def normalize_statement_fact(
    context: FactContext,
    *,
    metric: str,
    concept: str,
    raw_value: float,
    raw_unit: str,
    source_multiplier: float,
    period_start: date | None,
    period_end: date,
    locator: str,
    original_label: str | None = None,
    translated_label: str | None = None,
    translation: TranslationEvidence | None = None,
    dimensions: dict[str, str] | None = None,
    fiscal_period: str | None = None,
) -> StatementFact:
    """Normalize a reported value to millions of its source currency."""
    if source_multiplier <= 0:
        raise ValueError("source_multiplier must be positive")
    standard_value = raw_value * source_multiplier / 1_000_000.0
    if period_start is None:
        period_kind = "instant"
    elif (period_end - period_start).days >= 330:
        period_kind = "annual"
    elif period_start.month in (1, 7) and period_start.day == 1:
        period_kind = "year_to_date"
    else:
        period_kind = "standalone"
    cumulative = period_kind in ("annual", "year_to_date")
    return StatementFact(
        source_id=context.source_id,
        entity_id=context.entity_id,
        metric=metric,
        concept=concept,
        raw_value=raw_value,
        raw_unit=raw_unit,
        source_multiplier=source_multiplier,
        standard_value=standard_value,
        standard_unit=f"{context.currency}_m",
        currency=context.currency,
        period_start=period_start,
        period_end=period_end,
        instant=period_end if period_start is None else None,
        fiscal_period=fiscal_period,
        period_kind=period_kind,
        cumulative=cumulative,
        dimensions=dimensions or {},
        accounting_basis=context.accounting_basis,
        language=context.language,
        source_url=context.source_url,
        locator=locator,
        available_at=context.available_at,
        original_label=original_label,
        translated_label=translated_label,
        translation=translation,
    )


def dedupe_statement_facts(facts: list[StatementFact]) -> list[StatementFact]:
    """Deduplicate statement facts and sort them deterministically."""
    return dedupe_and_sort(
        facts,
        key_func=lambda fact: (
            fact.metric,
            fact.concept,
            fact.period_start,
            fact.period_end,
            fact.instant,
            fact.raw_value,
        ),
        sort_key=lambda fact: (
            fact.metric,
            fact.period_end,
            fact.period_start or date.min,
            fact.raw_value,
        ),
    )


def select_statement_fact(
    facts: list[StatementFact],
    metric: str,
    *,
    period_end: date | None = None,
    period_start: date | None = None,
    instant: date | None = None,
) -> StatementFact | None:
    """Select one fact by metric and normalized period boundaries."""
    candidates = [fact for fact in facts if fact.metric == metric]
    if period_end is not None:
        candidates = [fact for fact in candidates if fact.period_end == period_end]
    if period_start is not None:
        candidates = [fact for fact in candidates if fact.period_start == period_start]
    if instant is not None:
        candidates = [fact for fact in candidates if fact.instant == instant]
    if not candidates:
        return None
    return max(candidates, key=lambda fact: (fact.available_at, fact.source_id))


def reconcile_statement_identity(
    facts: list[StatementFact],
    *,
    period_end: date,
    left_metric: str,
    right_metrics: tuple[str, ...],
    tolerance_ratio: float = 1e-6,
) -> dict:
    """Reconcile a balance-sheet identity using facts at one instant."""
    left = select_statement_fact(facts, left_metric, period_end=period_end, instant=period_end)
    rights = [
        select_statement_fact(facts, metric, period_end=period_end, instant=period_end) for metric in right_metrics
    ]
    missing = [
        metric for metric, fact in zip((left_metric, *right_metrics), (left, *rights), strict=False) if fact is None
    ]
    if not left or any(fact is None for fact in rights):
        return {
            "name": f"{left_metric}_equals_{'_plus_'.join(right_metrics)}",
            "period_end": period_end.isoformat(),
            "status": "missing_inputs",
            "passed": False,
            "missing": missing,
        }
    right_total = sum(fact.standard_value for fact in rights if fact is not None)
    difference = left.standard_value - right_total
    tolerance = max(0.001, abs(left.standard_value) * tolerance_ratio)
    passed = abs(difference) <= tolerance
    return {
        "name": f"{left_metric}_equals_{'_plus_'.join(right_metrics)}",
        "period_end": period_end.isoformat(),
        "status": "passed" if passed else "quarantined",
        "passed": passed,
        "left": left.standard_value,
        "right_total": right_total,
        "difference": difference,
        "tolerance": tolerance,
        "unit": left.standard_unit,
        "missing": [],
    }


@dataclass(frozen=True)
class ReleaseVersion:
    """One version of a filing or release document."""

    release_id: str
    issuer_id: str
    form: str
    accession: str
    source_url: str
    published_at: datetime
    retrieved_at: datetime
    language: str
    version: int
    supersedes: str | None
    correction_reason: str
    content_digest: str

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary representation."""
        return {
            "release_id": self.release_id,
            "issuer_id": self.issuer_id,
            "form": self.form,
            "accession": self.accession,
            "source_url": self.source_url,
            "published_at": _iso(self.published_at),
            "retrieved_at": _iso(self.retrieved_at),
            "language": self.language,
            "version": self.version,
            "supersedes": self.supersedes,
            "correction_reason": self.correction_reason,
            "content_digest": self.content_digest,
        }


@dataclass(frozen=True)
class ClaimVersion:
    """One version of a dated textual claim in a release."""

    claim_id: str
    claim_key: str
    release_id: str
    text: str
    available_at: datetime
    first_observed_at: datetime
    version: int
    supersedes: str | None
    source_url: str
    locator: str
    numeric_value: float | None = None
    unit: str | None = None

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary representation."""
        return {
            "claim_id": self.claim_id,
            "claim_key": self.claim_key,
            "release_id": self.release_id,
            "text": self.text,
            "available_at": _iso(self.available_at),
            "first_observed_at": _iso(self.first_observed_at),
            "version": self.version,
            "supersedes": self.supersedes,
            "source_url": self.source_url,
            "locator": self.locator,
            "numeric_value": self.numeric_value,
            "unit": self.unit,
        }


def select_claim_version(
    claims: list[ClaimVersion],
    claim_key: str,
    as_of: datetime,
) -> ClaimVersion | None:
    """Select the latest claim available to both publication and observation cutoffs."""
    cutoff = as_of.astimezone(UTC)
    candidates = [
        claim
        for claim in claims
        if claim.claim_key == claim_key and claim.available_at <= cutoff and claim.first_observed_at <= cutoff
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda claim: (claim.version, claim.available_at, claim.claim_id))


def claim_history(claims: list[ClaimVersion], claim_key: str) -> list[ClaimVersion]:
    """Return all recorded claim versions in version order."""
    return sorted(
        (claim for claim in claims if claim.claim_key == claim_key),
        key=lambda claim: (claim.version, claim.available_at, claim.claim_id),
    )
