"""Canonical economic factor identities, shared observations and M3 condition integration."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime

from ..artifacts import iso_utc
from ..errors import ValidationError

_CORPORATE_SUFFIXES = {"ag", "inc", "nv", "sa", "plc", "ltd"}
_SUBJECT_ALIASES = {
    "brent": "brent crude",
    "brent crude oil": "brent crude",
    "crude": "brent crude",
    "crude oil": "brent crude",
    "eur usd": "eur usd fx",
    "eur/usd": "eur usd fx",
    "eurusd": "eur usd fx",
    "euro dollar exchange rate": "eur usd fx",
    "us 10 year treasury yield": "us 10 year treasury yield",
    "us10y": "us 10 year treasury yield",
    "us high yield oas": "us high yield credit spread",
    "us hy oas": "us high yield credit spread",
    "jet fuel": "jet fuel",
    "jet crack spread": "jet fuel crack spread",
}

# Conservative basis aliases (WP-C1): ``level`` and ``spot`` name the same
# observation only for an index/level series whose unit and concept are
# identical (e.g. the USD broad trade-weighted index: metric ``level``,
# unit ``index``).  The alias never applies to commodity prices, futures /
# forward curves or spread bases, where spot-vs-level is an economic
# distinction.  Canonical basis for the alias group is ``level``; the raw
# proposal is preserved in the registry proposal/alias logs and stored
# factor identities are never rewritten silently (see
# ``EconomicFactorRegistry.resolve_factor_id``).
_BASIS_ALIAS_GROUP = {"level", "spot"}
_BASIS_ALIAS_CANONICAL = "level"
_BASIS_ALIAS_EXCLUDED_TOKENS = {
    "brent",
    "crude",
    "jet fuel",
    "natural gas",
    "henry hub",
    "copper",
    "wheat",
    "corn",
    "futures",
    "future",
    "forward",
    "curve",
    "oil",
    "gasoline",
    "heating oil",
}


def _basis_alias_eligible(subject: str, metric: str, unit: str, basis: str) -> bool:
    """Return True when ``level``/``spot`` are the same concept for this key."""
    if basis not in _BASIS_ALIAS_GROUP:
        return False
    subject_norm = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", subject.lower())).strip()
    subject_norm = _SUBJECT_ALIASES.get(subject_norm, subject_norm)
    metric_norm = metric.strip().lower()
    unit_norm = unit.strip().lower()
    if any(re.search(rf"\b{re.escape(token)}\b", subject_norm) for token in _BASIS_ALIAS_EXCLUDED_TOKENS):
        return False
    if metric_norm == "price":
        return False
    if metric_norm == "level" and unit_norm == "index":
        return True
    # A spot close of a named index is still not aliased unless the metric says
    # level or the subject itself is an index series; keep the case narrow:
    if unit_norm == "index" and (metric_norm == "level" or "index" in subject_norm):
        return True
    return bool(
        metric_norm == "level" and unit_norm == "percent" and any(word in subject_norm for word in ("yield", "rate", "index"))
    )


def canonical_basis(subject: str, metric: str, unit: str, basis: str) -> str:
    """Return the canonical basis for a factor key after alias resolution."""
    basis_norm = basis.strip().lower()
    if _basis_alias_eligible(subject, metric, unit, basis_norm):
        return _BASIS_ALIAS_CANONICAL
    return basis_norm


def basis_alias_for_key(subject: str, metric: str, unit: str, basis: str) -> dict | None:
    """Describe a basis-alias resolution for a raw key, or None when inapplicable."""
    basis_norm = basis.strip().lower()
    canonical = canonical_basis(subject, metric, unit, basis_norm)
    if canonical == basis_norm:
        return None
    return {
        "from_basis": basis_norm,
        "to_basis": canonical,
        "reason": "level_spot_alias_for_same_index_level_series",
        "detail": (
            "Basis 'spot' and 'level' denote the same observed index level for this "
            "subject/metric/unit; canonical basis is 'level'. Commodity, futures and "
            "curve bases are never aliased."
        ),
    }


def _slug(value: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")
    if not text:
        raise ValidationError("factor identity field cannot be empty")
    return text


@dataclass(frozen=True)
class FactorKey:
    """Canonical identity of an economic variable, independent of consuming companies."""

    subject: str
    metric: str
    geography: str
    grade: str = "standard"
    unit: str = "index"
    currency: str = "none"
    basis: str = "level"
    time_bucket: str = "forward"

    def normalized(self) -> FactorKey:
        """Return a normalised key with subject and conservative basis aliases resolved."""
        subject = re.sub(r"[^a-z0-9 ]+", " ", self.subject.lower())
        subject = re.sub(r"\s+", " ", subject).strip()
        subject = _SUBJECT_ALIASES.get(subject, subject)
        metric = self.metric.strip().lower()
        unit = self.unit.strip()
        return FactorKey(
            subject=subject,
            metric=metric,
            geography=self.geography.strip().lower(),
            grade=self.grade.strip().lower(),
            unit=unit,
            currency=self.currency.strip().upper() if self.currency.strip().lower() not in ("none", "") else "none",
            basis=canonical_basis(subject, metric, unit, self.basis.strip().lower()),
            time_bucket=self.time_bucket.strip().lower(),
        )

    @property
    def canonical_id(self) -> str:
        """Return a stable, readable canonical factor identifier."""
        key = self.normalized()
        return ".".join(
            [
                _slug(key.subject),
                _slug(key.metric),
                _slug(key.geography),
                _slug(key.grade),
                _slug(key.unit),
                _slug(key.currency),
                _slug(key.basis),
                _slug(key.time_bucket),
            ]
        )

    def to_dict(self) -> dict:
        """Return a serializable key representation."""
        key = self.normalized()
        return {
            "subject": key.subject,
            "metric": key.metric,
            "geography": key.geography,
            "grade": key.grade,
            "unit": key.unit,
            "currency": key.currency,
            "basis": key.basis,
            "time_bucket": key.time_bucket,
        }

    @classmethod
    def from_dict(cls, payload: dict) -> FactorKey:
        """Construct a key from an AI or fixture proposal, validating required fields."""
        required = ("subject", "metric", "geography", "unit")
        missing = [name for name in required if not str(payload.get(name, "")).strip()]
        if missing:
            raise ValidationError(f"factor identity missing required fields: {', '.join(missing)}")
        currency = str(payload.get("currency", "none") or "none").strip()
        unit = str(payload["unit"]).strip()
        if ("USD" in unit or "EUR" in unit) and currency.lower() in ("none", ""):
            raise ValidationError(f"monetary factor unit {unit!r} requires an explicit currency")
        return cls(
            subject=str(payload["subject"]),
            metric=str(payload["metric"]),
            geography=str(payload["geography"]),
            grade=str(payload.get("grade") or "standard"),
            unit=unit,
            currency=currency,
            basis=str(payload.get("basis") or "level"),
            time_bucket=str(payload.get("time_bucket") or "forward"),
        )


@dataclass
class FactorObservation:
    """One append-only version of a factor observation, forecast or scenario value."""

    version: str
    available_at: str
    first_observed_at: str
    kind: str
    value: float | None
    unit: str
    scenario: str = "baseline"
    period: str = "current"
    evidence_ids: list[str] = field(default_factory=list)
    source: dict = field(default_factory=dict)
    uncertainty: dict = field(default_factory=dict)
    supersedes: str | None = None
    notes: str = ""

    def to_dict(self) -> dict:
        """Return a serializable observation version."""
        return {
            "version": self.version,
            "available_at": self.available_at,
            "first_observed_at": self.first_observed_at,
            "kind": self.kind,
            "value": self.value,
            "unit": self.unit,
            "scenario": self.scenario,
            "period": self.period,
            "evidence_ids": list(self.evidence_ids),
            "source": dict(self.source),
            "uncertainty": dict(self.uncertainty),
            "supersedes": self.supersedes,
            "notes": self.notes,
        }


@dataclass
class EconomicFactor:
    """Canonical economic factor shared by any number of consuming companies."""

    factor_id: str
    key: dict
    name: str
    unit: str
    currency: str
    category: str = "economic"
    description: str = ""
    origin: str = "proposed"
    validation_status: str = "validated"
    is_shared: bool = True
    observations: list[FactorObservation] = field(default_factory=list)

    def to_dict(self) -> dict:
        """Return a serializable factor definition with history."""
        return {
            "factor_id": self.factor_id,
            "key": dict(self.key),
            "name": self.name,
            "unit": self.unit,
            "currency": self.currency,
            "category": self.category,
            "description": self.description,
            "origin": self.origin,
            "validation_status": self.validation_status,
            "is_shared": self.is_shared,
            "observations": [item.to_dict() for item in self.observations],
        }


class EconomicFactorRegistry:
    """Registry of canonical shared factors with append-only observations."""

    def __init__(self) -> None:
        """Initialize an empty factor registry."""
        self._factors: dict[str, EconomicFactor] = {}
        self._proposal_log: list[dict] = []
        self._basis_alias_log: list[dict] = []
        self.scenario_paths: list[dict] = []

    def propose(self, payload: dict, *, name: str | None = None, description: str = "", category: str = "economic", origin: str = "proposed") -> tuple[str, str]:
        """Canonicalise and register a proposed factor, returning (factor_id, status)."""
        try:
            key = FactorKey.from_dict(payload).normalized()
        except ValidationError as exc:
            self._proposal_log.append({"proposal": payload, "status": "rejected", "reason": str(exc)})
            raise
        factor_id = key.canonical_id
        raw_basis = str(payload.get("basis") or "level").strip().lower()
        alias = basis_alias_for_key(key.subject, key.metric, key.unit, raw_basis)
        if factor_id in self._factors:
            entry = {"proposal": payload, "status": "reused", "factor_id": factor_id}
            if alias:
                entry["basis_alias"] = alias
                self._basis_alias_log.append({**alias, "factor_id": factor_id, "status": "reused"})
            self._proposal_log.append(entry)
            return factor_id, "reused"
        # Reject conflicting definitions of the same economic concept with an inconsistent unit.
        conflict_key = (
            key.subject,
            key.metric,
            key.geography,
            key.grade,
            key.basis,
            key.time_bucket,
        )
        for existing in self._factors.values():
            existing_key = FactorKey.from_dict(existing.key).normalized()
            existing_conflict = (
                existing_key.subject,
                existing_key.metric,
                existing_key.geography,
                existing_key.grade,
                existing_key.basis,
                existing_key.time_bucket,
            )
            if existing_conflict == conflict_key and existing.unit != key.unit:
                reason = f"inconsistent unit for existing factor {existing.factor_id}: proposed {key.unit!r}, existing {existing.unit!r}"
                self._proposal_log.append({"proposal": payload, "status": "rejected", "reason": reason})
                raise ValidationError(reason)
        is_shared = "company" not in key.subject and "company" not in key.geography
        factor = EconomicFactor(
            factor_id=factor_id,
            key=key.to_dict(),
            name=name or f"{key.subject} {key.metric} ({key.geography})",
            unit=key.unit,
            currency=key.currency,
            category=category,
            description=description,
            origin=origin,
            is_shared=is_shared,
        )
        self._factors[factor_id] = factor
        entry = {"proposal": payload, "status": "new", "factor_id": factor_id}
        if alias:
            entry["basis_alias"] = alias
            self._basis_alias_log.append({**alias, "factor_id": factor_id, "status": "new"})
        self._proposal_log.append(entry)
        return factor_id, "new"

    def add_observation(
        self,
        factor_id: str,
        *,
        version: str,
        available_at: datetime | str,
        value: float | None,
        kind: str = "actual",
        scenario: str = "baseline",
        period: str = "current",
        evidence_ids: list[str] | None = None,
        source: dict | None = None,
        uncertainty: dict | None = None,
        supersedes: str | None = None,
        first_observed_at: datetime | str | None = None,
        notes: str = "",
    ) -> FactorObservation:
        """Append a versioned observation; duplicate versions are not rewritten."""
        if factor_id not in self._factors:
            raise ValidationError(f"unknown factor: {factor_id}")
        factor = self._factors[factor_id]
        available = available_at if isinstance(available_at, str) else iso_utc(available_at)
        if first_observed_at is None:
            observed = available
        elif isinstance(first_observed_at, str):
            observed = first_observed_at
        else:
            observed = iso_utc(first_observed_at)
        existing = next(
            (item for item in factor.observations if item.version == version and item.scenario == scenario and item.period == period),
            None,
        )
        if existing is not None:
            if existing.value != value or existing.unit != factor.unit:
                raise ValidationError(f"observation version {version} for {factor_id} is immutable; add a new version")
            return existing
        observation = FactorObservation(
            version=version,
            available_at=available,
            first_observed_at=observed,
            kind=kind,
            value=value,
            unit=factor.unit,
            scenario=scenario,
            period=period,
            evidence_ids=list(evidence_ids or []),
            source=dict(source or {}),
            uncertainty=dict(uncertainty or {}),
            supersedes=supersedes,
            notes=notes,
        )
        factor.observations.append(observation)
        factor.observations.sort(key=lambda item: (item.available_at, item.version, item.scenario, item.period))
        return observation

    def factor_ids(self) -> set[str]:
        """Return the set of registered factor identifiers."""
        return set(self._factors)

    def factor(self, factor_id: str) -> EconomicFactor:
        """Return a factor definition or raise when unknown. Exact identity only."""
        if factor_id not in self._factors:
            raise ValidationError(f"unknown factor: {factor_id}")
        return self._factors[factor_id]

    @staticmethod
    def _key_from_canonical_id(factor_id: str) -> FactorKey | None:
        """Parse an 8-field canonical id back into a key, or None when malformed."""
        parts = str(factor_id).split(".")
        if len(parts) != 8:
            return None
        subject, metric, geography, grade, unit, currency, basis, time_bucket = parts
        return FactorKey(
            subject=subject.replace("_", " "),
            metric=metric.replace("_", " "),
            geography=geography.replace("_", " "),
            grade=grade.replace("_", " "),
            unit=unit,
            currency=currency,
            basis=basis.replace("_", " "),
            time_bucket=time_bucket.replace("_", " "),
        )

    def resolve_factor_id(self, factor_id: str) -> tuple[str, dict | None]:
        """Resolve a factor id through the conservative basis-alias mechanism.

        Returns ``(resolved_id, alias_info)``.  Exact matches return no alias
        info and stored identities are never mutated.  A ``level``/``spot``
        variant resolves only when ``_basis_alias_eligible`` holds for both
        keys and every other identity field (including unit) is identical;
        commodity/futures/curve bases never resolve.
        """
        if factor_id in self._factors:
            return factor_id, None
        requested = self._key_from_canonical_id(factor_id)
        if requested is None:
            return factor_id, None
        for existing_id, existing in self._factors.items():
            try:
                existing_key = FactorKey.from_dict(existing.key).normalized()
            except ValidationError:
                continue
            requested_norm = requested.normalized()
            same_except_basis = (
                requested_norm.subject == existing_key.subject
                and requested_norm.metric == existing_key.metric
                and requested_norm.geography == existing_key.geography
                and requested_norm.grade == existing_key.grade
                # Canonical ids slugify the unit (case/punctuation folded); compare slugified.
                and _slug(requested_norm.unit) == _slug(existing_key.unit)
                and requested_norm.currency == existing_key.currency
                and requested_norm.time_bucket == existing_key.time_bucket
            )
            if not same_except_basis:
                continue
            raw_requested_basis = requested.basis.strip().lower()
            if raw_requested_basis == existing_key.basis:
                continue
            if {raw_requested_basis, existing_key.basis} - _BASIS_ALIAS_GROUP:
                continue
            if not (
                _basis_alias_eligible(requested_norm.subject, requested_norm.metric, requested_norm.unit, raw_requested_basis)
                and _basis_alias_eligible(existing_key.subject, existing_key.metric, existing_key.unit, existing_key.basis)
            ):
                continue
            alias = {
                "from_basis": raw_requested_basis,
                "to_basis": existing_key.basis,
                "reason": "level_spot_alias_for_same_index_level_series",
                "requested_factor_id": factor_id,
                "resolved_factor_id": existing_id,
                "detail": "Scenario/provider basis variant resolved to the registered canonical factor; stored evidence identity unchanged.",
            }
            return existing_id, alias
        return factor_id, None

    def basis_variant_candidates(self, factor_id: str) -> list[str]:
        """Return registered ids differing only by basis (for mismatch reporting)."""
        requested = self._key_from_canonical_id(factor_id)
        if requested is None:
            return []
        candidates = []
        for existing_id, existing in self._factors.items():
            try:
                existing_key = FactorKey.from_dict(existing.key).normalized()
            except ValidationError:
                continue
            req = requested.normalized()
            if (
                req.subject == existing_key.subject
                and req.metric == existing_key.metric
                and req.geography == existing_key.geography
                and req.grade == existing_key.grade
                and _slug(req.unit) == _slug(existing_key.unit)
                and req.currency == existing_key.currency
                and req.time_bucket == existing_key.time_bucket
                and req.basis != existing_key.basis
            ):
                candidates.append(existing_id)
        return sorted(candidates)

    def basis_alias_log(self) -> list[dict]:
        """Return recorded basis-alias resolutions from proposals."""
        return [dict(item) for item in self._basis_alias_log]

    def factors(self) -> list[EconomicFactor]:
        """Return factors sorted by identifier."""
        return [self._factors[key] for key in sorted(self._factors)]

    def latest(self, factor_id: str, *, scenario: str = "baseline", period: str | None = None) -> FactorObservation | None:
        """Return the latest applicable observation for a factor and scenario."""
        factor = self.factor(factor_id)
        candidates = [item for item in factor.observations if item.scenario == scenario and (period is None or item.period == period)]
        return max(candidates, key=lambda item: (item.available_at, item.version)) if candidates else None

    def as_of(self, factor_id: str, cutoff: datetime | str, *, scenario: str = "baseline") -> FactorObservation | None:
        """Select the latest observation publicly available at a cutoff."""
        factor = self.factor(factor_id)
        cutoff_text = cutoff if isinstance(cutoff, str) else iso_utc(cutoff)
        candidates = [item for item in factor.observations if item.scenario == scenario and item.available_at <= cutoff_text]
        return max(candidates, key=lambda item: (item.available_at, item.version)) if candidates else None

    def latest_value(self, factor_id: str, *, scenario: str = "baseline") -> float | None:
        """Return the latest baseline value when available."""
        observation = self.latest(factor_id, scenario=scenario)
        return observation.value if observation else None

    def integrate_conditions(self, conditions_report: dict, *, as_of: datetime | str | None = None) -> list[dict]:
        """Register M3 shared conditions as canonical factors with dated observations."""
        cutoff = as_of or conditions_report.get("as_of") or iso_utc(datetime.now(UTC))
        cutoff_text = cutoff if isinstance(cutoff, str) else iso_utc(cutoff)
        structured = conditions_report.get("structured_inputs", {})
        definitions = {
            "us.inflation.headline_cpi_yoy": {
                "key": {
                    "subject": "us consumer price inflation",
                    "metric": "headline cpi yoy",
                    "geography": "united states",
                    "unit": "percent",
                    "currency": "none",
                    "basis": "yoy",
                    "time_bucket": "monthly",
                },
                "name": "US headline CPI inflation YoY",
                "category": "macro",
            },
            "us.inflation.core_pce_yoy": {
                "key": {
                    "subject": "us consumer price inflation",
                    "metric": "core pce yoy",
                    "geography": "united states",
                    "unit": "percent",
                    "currency": "none",
                    "basis": "yoy",
                    "time_bucket": "monthly",
                },
                "name": "US core PCE inflation YoY",
                "category": "macro",
            },
            "us.employment.unemployment_rate": {
                "key": {"subject": "us unemployment rate", "metric": "rate", "geography": "united states", "unit": "percent", "currency": "none", "basis": "level", "time_bucket": "monthly"},
                "name": "US unemployment rate",
                "category": "labor",
            },
            "us.employment.initial_claims": {
                "key": {
                    "subject": "us initial jobless claims",
                    "metric": "level",
                    "geography": "united states",
                    "unit": "count",
                    "currency": "none",
                    "basis": "level",
                    "time_bucket": "weekly",
                },
                "name": "US initial jobless claims",
                "category": "labor",
            },
            "us.activity.industrial_production_yoy": {
                "key": {
                    "subject": "us industrial production",
                    "metric": "yoy growth",
                    "geography": "united states",
                    "unit": "percent",
                    "currency": "none",
                    "basis": "yoy",
                    "time_bucket": "monthly",
                },
                "name": "US industrial production YoY",
                "category": "activity",
            },
            "us.rates.slope_10y_2y": {
                "key": {"subject": "us yield curve", "metric": "10y 2y slope", "geography": "united states", "unit": "percentage_point", "currency": "none", "basis": "slope", "time_bucket": "daily"},
                "name": "US 10Y-2Y yield curve slope",
                "category": "rates",
            },
            "us.rates.ten_year_real_yield": {
                "key": {"subject": "us ten year real yield", "metric": "level", "geography": "united states", "unit": "percent", "currency": "none", "basis": "real", "time_bucket": "daily"},
                "name": "US 10Y TIPS real yield",
                "category": "rates",
            },
            "us.credit.hy_oas": {
                "key": {"subject": "us high yield credit spread", "metric": "oas", "geography": "united states", "unit": "percent", "currency": "none", "basis": "spread", "time_bucket": "daily"},
                "name": "US high-yield credit spread",
                "category": "credit",
            },
            "us.stress.nfci": {
                "key": {
                    "subject": "us financial conditions",
                    "metric": "nfci",
                    "geography": "united states",
                    "unit": "index",
                    "currency": "none",
                    "basis": "index",
                    "time_bucket": "weekly",
                },
                "name": "Chicago Fed NFCI",
                "category": "financial_conditions",
            },
            "us.recession.sahm": {
                "key": {"subject": "us sahm rule", "metric": "value", "geography": "united states", "unit": "percentage_point", "currency": "none", "basis": "rule", "time_bucket": "monthly"},
                "name": "Sahm recession indicator",
                "category": "macro",
            },
            "europe.policy_rate": {
                "key": {
                    "subject": "euro area policy rate",
                    "metric": "policy rate",
                    "geography": "euro area",
                    "unit": "percent",
                    "currency": "none",
                    "basis": "deposit facility",
                    "time_bucket": "daily",
                },
                "name": "ECB deposit facility rate",
                "category": "rates",
            },
            "europe.hicp_selected": {
                "key": {
                    "subject": "euro area consumer price inflation",
                    "metric": "hicp yoy",
                    "geography": "euro area",
                    "unit": "percent",
                    "currency": "none",
                    "basis": "yoy",
                    "time_bucket": "monthly",
                },
                "name": "Euro area HICP inflation YoY",
                "category": "macro",
            },
            "vix_close": {
                "key": {"subject": "cboe vix", "metric": "close", "geography": "united states", "unit": "index", "currency": "none", "basis": "spot", "time_bucket": "daily"},
                "name": "Cboe VIX close",
                "category": "market_risk",
            },
        }
        integrated = []
        values = structured.get("condition_ids", {})
        for condition_id, value in values.items():
            definition = definitions.get(condition_id)
            if definition is None or value is None:
                continue
            factor_id, status = self.propose(definition["key"], name=definition["name"], category=definition["category"], origin="milestone_3_conditions")
            observation = self.add_observation(
                factor_id,
                version="conditions-v1",
                available_at=cutoff_text,
                value=float(value),
                kind="actual",
                evidence_ids=[f"CONDITION_{condition_id}"],
                source={"condition_id": condition_id, "conditions_as_of": conditions_report.get("as_of"), "provider": "milestone_3_shared_conditions"},
                notes="Integrated from Milestone 3 shared conditions; regional independence preserved.",
            )
            integrated.append({"condition_id": condition_id, "factor_id": factor_id, "status": status, "value": observation.value, "unit": observation.unit})
        volatility = structured.get("volatility_inputs", {})
        if volatility.get("vix_close") is not None:
            # VIX is also present in volatility inputs even when omitted from condition_ids.
            factor_id, status = self.propose(definitions["vix_close"]["key"], name=definitions["vix_close"]["name"], category="market_risk", origin="milestone_3_conditions")
            if not any(item["factor_id"] == factor_id for item in integrated):
                self.add_observation(
                    factor_id,
                    version="conditions-v1",
                    available_at=cutoff_text,
                    value=float(volatility["vix_close"]),
                    evidence_ids=["CONDITION_vix_close"],
                    source={"condition_id": "vix_close", "provider": "milestone_3_shared_conditions"},
                )
                integrated.append({"condition_id": "vix_close", "factor_id": factor_id, "status": status, "value": float(volatility["vix_close"]), "unit": self.factor(factor_id).unit})
        for sector_id, row in sorted(structured.get("sector_inputs", {}).items()):
            relative = row.get("price_relative_6m")
            if relative is None:
                continue
            factor_id, status = self.propose(
                {
                    "subject": f"sector {sector_id}",
                    "metric": "relative price return vs spy 6m",
                    "geography": "us_etf_proxy",
                    "unit": "percent",
                    "currency": "none",
                    "basis": "relative_return",
                    "time_bucket": "6m",
                },
                name=f"{sector_id} sector relative 6m return proxy",
                category="sector",
                origin="milestone_3_conditions",
            )
            self.add_observation(
                factor_id,
                version="conditions-v1",
                available_at=cutoff_text,
                value=float(relative) * 100.0,
                kind="actual",
                evidence_ids=[f"CONDITION_sector.{sector_id}.price_relative_6m"],
                source={"condition_id": f"sector.{sector_id}", "provider": "milestone_3_shared_conditions", "sector_classification": row.get("classification")},
                notes=f"US sector ETF proxy; classification={row.get('classification')}.",
            )
            integrated.append({"condition_id": f"sector.{sector_id}.price_relative_6m", "factor_id": factor_id, "status": status, "value": float(relative) * 100.0, "unit": "percent"})
        event = conditions_report.get("event_duration", {})
        duration_model = event.get("duration_model", {}) if isinstance(event, dict) else {}
        if duration_model.get("expected_duration_months") is not None:
            event_id = event.get("event_id", "event")
            factor_id, status = self.propose(
                {
                    "subject": f"{event.get('name', event_id)} expected duration",
                    "metric": "duration months",
                    "geography": event.get("jurisdiction", "global"),
                    "grade": event.get("product_scope", "standard"),
                    "unit": "count",
                    "currency": "none",
                    "basis": "expected_duration",
                    "time_bucket": "forward",
                },
                name=f"{event.get('name', event_id)} expected duration",
                category="trade_policy_event",
                origin="milestone_3_conditions",
            )
            range_months = duration_model.get("range_months") or [None, None]
            self.add_observation(
                factor_id,
                version="conditions-v1",
                available_at=cutoff_text,
                value=float(duration_model["expected_duration_months"]),
                kind="estimate",
                evidence_ids=[f"CONDITION_{event_id}"],
                source={"condition_id": f"event_duration.{event_id}", "provider": "milestone_3_shared_conditions", "event_id": event_id, "status": event.get("status")},
                uncertainty={"low": range_months[0], "high": range_months[1], "basis": "unweighted resolution scenarios, not probabilities"},
                notes="Integrated from Milestone 3 event-duration conditions; qualitative scenario branches remain separate.",
            )
            integrated.append(
                {
                    "condition_id": f"event_duration.{event_id}",
                    "factor_id": factor_id,
                    "status": status,
                    "value": float(duration_model["expected_duration_months"]),
                    "unit": "count",
                    "uncertainty_months": range_months,
                }
            )
        macro = conditions_report.get("macro_conditions", {})
        self.scenario_paths = list(macro.get("scenario_paths") or macro.get("global", {}).get("scenario_paths") or [])
        if self.scenario_paths:
            for factor in self._factors.values():
                for path in self.scenario_paths:
                    path_id = path["path_id"]
                    self.add_observation(
                        factor.factor_id,
                        version=f"{path_id}-v1",
                        available_at=cutoff_text,
                        value=None,
                        kind="scenario",
                        scenario=path_id,
                        source={"scenario_path": path, "provider": "milestone_3_shared_conditions"},
                        uncertainty={"basis": path.get("uncertainty", "qualitative scenario, not a probability")},
                        notes="Shared qualitative scenario path; numeric scenario values are explicit fixture leaves where supplied.",
                    )
        return integrated

    def export(self) -> dict:
        """Return a serializable registry snapshot."""
        return {
            "factor_count": len(self._factors),
            "factors": [factor.to_dict() for factor in self.factors()],
            "proposals": list(self._proposal_log),
            "basis_alias_resolutions": list(self._basis_alias_log),
            "scenario_paths": list(self.scenario_paths),
        }
