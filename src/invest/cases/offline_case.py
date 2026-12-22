import hashlib
import json
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

from ..data.evidence import (
    EvidenceCache,
    EvidenceRecord,
    EvidenceService,
    FixtureProvider,
    to_iso,
)
from ..errors import EvidenceError, ValidationError
from ..market.identity import validate_listings
from ..units import Quantity, require_unit
from ..valuation.dcf import value_fcff
from ..valuation.tariff import DutyExposure, temporary_duty_impact
from .offline_fixture import (
    AURORA_ADR_RATIO_KEY,
    CompanySpec,
    DEFAULT_AS_OF,
    DUTY_RATE_KEY,
    FX_EURUSD_KEY,
    fixture_companies,
    fixture_evidence,
)

FORMULAS = {
    "fcff_dcf": (
        "TV_N = FCFF_N * (1 + g) / (WACC - g); "
        "EV = sum(FCFF_t / (1 + WACC)^t) + TV_N / (1 + WACC)^N; "
        "equity = EV - net_debt; per_share = equity / diluted_shares"
    ),
    "temporary_duty": (
        "annual_ebit_loss = customs_value * duty_rate * (1 - recovery_rate) "
        "+ baseline_ebit * volume_decline_rate; "
        "annual_cash_loss = annual_ebit_loss * (1 - tax_rate); "
        "per_share_impact = sum_{t=1..duration} annual_cash_loss / (1 + WACC)^t "
        "/ diluted_shares; terminal value unchanged"
    ),
    "listing_conversion": (
        "listing_value = ordinary_value_per_share * ordinary_shares_per_unit * fx_to_listing_currency"
    ),
}

MODEL_IDENTIFIERS = {
    "valuation": "fcff-dcf-v1",
    "tariff": "temporary-duty-v1",
    "units": "unit-registry-v1",
    "identity": "issuer-security-listing-v1",
}

SKIPPED_WORK = [
    {"work": "live_filings", "reason": "Milestone 0 uses a synthetic offline fixture"},
    {"work": "live_market_data", "reason": "Milestone 0 uses a synthetic offline fixture"},
    {"work": "ai_research", "reason": "No AI model calls are authorized for milestone 0"},
]


def _canonical_json(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _fingerprint(payload: dict) -> str:
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def parse_iso(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValidationError("timestamp requires an explicit timezone")
    return parsed.astimezone(timezone.utc)


def _require_evidence_amount(record: EvidenceRecord, unit: str) -> float:
    if unit == "EUR_m" and record.currency not in (None, "EUR"):
        raise ValidationError(
            f"evidence {record.evidence_id} has currency {record.currency}, expected EUR"
        )
    return require_unit(record.value, record.unit, unit)


def _factor_keys(companies: tuple[CompanySpec, ...]) -> list[str]:
    keys = [DUTY_RATE_KEY, FX_EURUSD_KEY, AURORA_ADR_RATIO_KEY]
    for company in companies:
        keys.extend((company.recovery_key, company.customs_key, company.tax_key))
    return keys


def _collect_evidence(
    as_of: datetime,
    provider: FixtureProvider,
    cache: EvidenceCache,
) -> tuple[dict[str, EvidenceRecord], EvidenceService]:
    service = EvidenceService(provider, cache)
    companies = fixture_companies()
    records = {}
    for factor_key in _factor_keys(companies):
        records[factor_key] = service.get(factor_key, as_of)
    return records, service


def _listing_value(
    ordinary_value_per_share: float,
    ordinary_shares_per_unit: float,
    listing_currency: str,
    base_currency: str,
    fx_eurusd: float,
) -> float:
    if listing_currency == base_currency:
        fx = 1.0
    elif base_currency == "EUR" and listing_currency == "USD":
        fx = fx_eurusd
    else:
        raise ValidationError(
            f"missing FX conversion from {base_currency} to {listing_currency}"
        )
    return ordinary_value_per_share * ordinary_shares_per_unit * fx


def _build_company_report(
    spec: CompanySpec,
    evidence: dict[str, EvidenceRecord],
    overrides: dict[str, float],
) -> tuple[dict, dict[str, EvidenceRecord], list[dict], list[str]]:
    used: dict[str, EvidenceRecord] = {}

    def use(record: EvidenceRecord) -> EvidenceRecord:
        used[record.evidence_id] = record
        return record

    duty_record = use(evidence[DUTY_RATE_KEY])
    duty_rate = _require_evidence_amount(duty_record, "fraction")
    fx_record = evidence[FX_EURUSD_KEY]
    fx_eurusd = _require_evidence_amount(fx_record, "USD_per_EUR")
    recovery_record = use(evidence[spec.recovery_key])
    recovery_from_evidence = _require_evidence_amount(recovery_record, "fraction")
    customs_record = use(evidence[spec.customs_key])
    customs_value = _require_evidence_amount(customs_record, "EUR_m")
    tax_record = use(evidence[spec.tax_key])
    tax_rate = _require_evidence_amount(tax_record, "fraction")

    if spec.recovery_override_key in overrides:
        recovery_rate = float(overrides[spec.recovery_override_key])
        recovery_origin = "override"
    else:
        recovery_rate = recovery_from_evidence
        recovery_origin = "evidence"

    securities = list(spec.securities)
    ratio_record = None
    if any(security.security_id == "SEC_AURORA_ADR" for security in securities):
        ratio_record = use(evidence[AURORA_ADR_RATIO_KEY])
        ratio = _require_evidence_amount(ratio_record, "shares")
        securities = [
            replace(security, ordinary_shares_per_unit=ratio)
            if security.security_id == "SEC_AURORA_ADR"
            else security
            for security in securities
        ]

    listings = validate_listings(spec.issuer, securities, list(spec.listings))
    base = value_fcff(spec.base_inputs)
    exposure = DutyExposure(
        customs_value=customs_value,
        recovery_rate=recovery_rate,
        tax_rate=tax_rate,
        baseline_ebit=spec.baseline_ebit,
        volume_decline_rate=spec.volume_decline_rate,
        currency=spec.base_inputs.currency,
    )
    duty_result = temporary_duty_impact(
        base=base,
        exposure=exposure,
        duty_rate=Quantity(duty_rate, "fraction"),
        wacc=spec.base_inputs.wacc,
        diluted_shares=spec.base_inputs.diluted_shares,
        duration_years=spec.duration_years,
    )

    listing_payloads = []
    uses_fx = False
    for item in listings:
        ratio = item.security.ordinary_shares_per_unit
        if item.listing.currency != base.currency:
            uses_fx = True
        listing_payloads.append(
            {
                "listing_id": item.listing.listing_id,
                "security_id": item.security.security_id,
                "ticker": item.listing.ticker,
                "mic": item.listing.mic,
                "venue": item.listing.venue,
                "currency": item.listing.currency,
                "calendar": item.listing.calendar,
                "share_class": item.security.share_class,
                "voting_rights": item.security.voting_rights,
                "ordinary_shares_per_unit": ratio,
                "base_value_per_listing_unit": _listing_value(
                    base.value_per_share,
                    ratio,
                    item.listing.currency,
                    base.currency,
                    fx_eurusd,
                ),
                "duty_adjusted_value_per_listing_unit": _listing_value(
                    duty_result.value_per_share,
                    ratio,
                    item.listing.currency,
                    base.currency,
                    fx_eurusd,
                ),
            }
        )

    evidence_by_role = {
        "duty_rate": duty_record.evidence_id,
        "recovery_rate": recovery_record.evidence_id,
        "customs_value": customs_record.evidence_id,
        "tax_rate": tax_record.evidence_id,
    }
    if uses_fx:
        use(fx_record)
        evidence_by_role["fx_eurusd"] = fx_record.evidence_id
    if ratio_record is not None:
        evidence_by_role["adr_ratio"] = ratio_record.evidence_id

    company_payload = {
        "company_id": spec.company_id,
        "issuer": {
            "issuer_id": spec.issuer.issuer_id,
            "name": spec.issuer.name,
            "legal_name": spec.issuer.legal_name,
            "reporting_currency": spec.issuer.reporting_currency,
            "lei": spec.issuer.lei,
            "cik": spec.issuer.cik,
        },
        "listings": listing_payloads,
        "base_valuation": base.to_dict(),
        "duty_exposure": {
            "customs_value": customs_value,
            "customs_value_unit": "EUR_m",
            "duty_rate": duty_rate,
            "duty_rate_unit": "fraction",
            "recovery_rate": recovery_rate,
            "recovery_origin": recovery_origin,
            "tax_rate": tax_rate,
            "duration_years": spec.duration_years,
            "baseline_ebit": spec.baseline_ebit,
            "volume_decline_rate": spec.volume_decline_rate,
        },
        "duty_result": duty_result.to_dict(),
        "evidence_ids": sorted(used),
        "evidence_by_role": evidence_by_role,
    }

    inputs = [
        {
            "name": f"{spec.company_id}.base_valuation",
            "value": {
                "fcff_forecast": list(spec.base_inputs.fcff_forecast),
                "terminal_growth": spec.base_inputs.terminal_growth,
                "wacc": spec.base_inputs.wacc,
                "net_debt": spec.base_inputs.net_debt,
                "diluted_shares": spec.base_inputs.diluted_shares,
                "currency": spec.base_inputs.currency,
            },
            "origin": "synthetic_fixture",
            "evidence_ids": [],
            "rationale": "Milestone 0 hand-check fixture; not a real issuer estimate",
        },
        {
            "name": f"{spec.company_id}.recovery_rate",
            "value": recovery_rate,
            "origin": recovery_origin,
            "evidence_ids": [recovery_record.evidence_id],
            "rationale": "Company-specific customer recovery assumption",
        },
        {
            "name": f"{spec.company_id}.duty_overlay",
            "value": {
                "duration_years": spec.duration_years,
                "baseline_ebit": spec.baseline_ebit,
                "volume_decline_rate": spec.volume_decline_rate,
                "customs_value": customs_value,
                "tax_rate": tax_rate,
            },
            "origin": "synthetic_fixture",
            "evidence_ids": [customs_record.evidence_id, tax_record.evidence_id],
            "rationale": "Temporary tariff overlay with no permanent terminal haircut",
        },
    ]

    diagnostics = [
        (
            f"{spec.issuer.name}: terminal value is "
            f"{base.terminal_value_share:.1%} of enterprise value; production use needs "
            "a longer explicit forecast horizon."
        ),
        (
            f"{spec.issuer.name}: duty overlay runs for {spec.duration_years} year(s); "
            f"terminal value stays at {base.terminal_value:.2f} EUR_m with no permanent haircut."
        ),
    ]
    if recovery_rate == 1.0 and spec.volume_decline_rate == 0.0:
        diagnostics.append(
            f"{spec.issuer.name}: full recovery with fixed volume removes the direct duty cost."
        )
    if spec.volume_decline_rate > 0.0:
        diagnostics.append(
            f"{spec.issuer.name}: volume decline of {spec.volume_decline_rate:.1%} adds a "
            "demand-driven EBIT loss even when duty is fully recovered."
        )
    if recovery_origin == "override":
        diagnostics.append(
            f"{spec.issuer.name}: recovery assumption overridden to {recovery_rate:.2%}."
        )
    return company_payload, used, inputs, diagnostics


def _build_report(
    as_of: datetime,
    evidence: dict[str, EvidenceRecord],
    overrides: dict[str, float],
    cost_summary: dict,
    replay: bool,
) -> dict:
    as_of = as_of.astimezone(timezone.utc)
    companies = fixture_companies()
    company_payloads = []
    used_evidence: dict[str, EvidenceRecord] = {}
    inputs: list[dict] = []
    diagnostics: list[str] = [
        "Offline milestone 0 fixture: synthetic issuers and data, not investment advice.",
        "No paid providers or AI models were called.",
    ]
    identity_payload = {
        "companies": [
            {
                "company_id": company.company_id,
                "issuer": company.issuer.issuer_id,
                "securities": [
                    {
                        "security_id": security.security_id,
                        "share_class": security.share_class,
                        "voting_rights": security.voting_rights,
                        "ordinary_shares_per_unit": security.ordinary_shares_per_unit,
                        "currency": security.currency,
                    }
                    for security in company.securities
                ],
                "listings": [
                    {
                        "listing_id": listing.listing_id,
                        "security_id": listing.security_id,
                        "ticker": listing.ticker,
                        "mic": listing.mic,
                        "currency": listing.currency,
                        "venue": listing.venue,
                        "calendar": listing.calendar,
                        "valid_from": listing.valid_from.isoformat(),
                        "valid_to": listing.valid_to.isoformat() if listing.valid_to else None,
                    }
                    for listing in company.listings
                ],
            }
            for company in companies
        ]
    }

    for company in companies:
        payload, used, company_inputs, company_diagnostics = _build_company_report(
            company, evidence, overrides
        )
        company_payloads.append(payload)
        used_evidence.update(used)
        inputs.extend(company_inputs)
        diagnostics.extend(company_diagnostics)

    if replay:
        diagnostics.append("Replayed from frozen manifest evidence with zero external calls.")

    ordered_evidence = sorted(
        used_evidence.values(),
        key=lambda record: (record.factor_key, record.version, record.evidence_id),
    )
    evidence_payload = [record.to_dict() for record in ordered_evidence]
    config = {
        "overrides": {key: overrides[key] for key in sorted(overrides)},
        "scenario": "base",
        "reporting_currency": "EUR",
        "fixture_version": "milestone0-v1",
    }
    core_payload = {
        "milestone": "0",
        "as_of": to_iso(as_of),
        "configuration": config,
        "identity": identity_payload,
        "evidence": evidence_payload,
        "inputs": inputs,
        "formulas": FORMULAS,
        "model_identifiers": MODEL_IDENTIFIERS,
        "prompt_versions": {},
    }
    fingerprint = _fingerprint(core_payload)
    run_id = f"m0-{fingerprint[:12]}"
    manifest = {
        "manifest_version": 1,
        "milestone": "0",
        "run_id": run_id,
        "fingerprint": fingerprint,
        "as_of": to_iso(as_of),
        "reporting_currency": "EUR",
        "scenario": "base",
        "offline": True,
        "configuration": config,
        "timestamps": {
            "as_of": to_iso(as_of),
            "evidence_publication": {
                record.evidence_id: to_iso(record.available_at)
                for record in ordered_evidence
            },
            "evidence_retrieval": {
                record.evidence_id: to_iso(record.retrieved_at)
                for record in ordered_evidence
            },
        },
        "identity": identity_payload,
        "inputs": inputs,
        "evidence": evidence_payload,
        "formulas": FORMULAS,
        "model_identifiers": MODEL_IDENTIFIERS,
        "prompt_versions": {},
        "costs": cost_summary,
        "errors": [],
        "diagnostics": diagnostics,
        "skipped": SKIPPED_WORK,
        "rights": "synthetic-fixture-only",
    }
    return {
        "title": "Milestone 0 offline research slice",
        "run_id": run_id,
        "as_of": to_iso(as_of),
        "currency": "EUR",
        "companies": company_payloads,
        "evidence": evidence_payload,
        "diagnostics": diagnostics,
        "cost_summary": cost_summary,
        "manifest": manifest,
    }


def run_offline_case(
    as_of: datetime = DEFAULT_AS_OF,
    cache: EvidenceCache | None = None,
    provider: FixtureProvider | None = None,
    overrides: dict[str, float] | None = None,
) -> dict:
    if as_of.tzinfo is None:
        raise ValidationError("as_of requires an explicit timezone")
    provider = provider or FixtureProvider(fixture_evidence())
    cache = cache if cache is not None else EvidenceCache()
    evidence, service = _collect_evidence(as_of, provider, cache)
    override_map = dict(overrides or {})
    allowed_overrides = {spec.recovery_override_key for spec in fixture_companies()}
    unknown_overrides = sorted(set(override_map) - allowed_overrides)
    if unknown_overrides:
        raise ValidationError(
            f"unknown assumption override(s): {', '.join(unknown_overrides)}"
        )
    cost_summary = {
        "external_calls": service.external_calls,
        "cache_hits": service.cache_hits,
        "paid_provider_calls": 0,
        "ai_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "estimated_cost_eur": 0.0,
        "budget_cap_eur": 50.0,
        "replay": False,
    }
    return _build_report(as_of, evidence, override_map, cost_summary, replay=False)


def replay_report(report: dict) -> dict:
    try:
        manifest = report["manifest"]
        fingerprint = manifest["fingerprint"]
        as_of = parse_iso(manifest["as_of"])
        evidence_payload = manifest["evidence"]
        overrides = dict(manifest["configuration"].get("overrides", {}))
    except (KeyError, TypeError, ValueError) as exc:
        raise EvidenceError(f"invalid report for replay: {exc}") from exc
    evidence = {}
    for item in evidence_payload:
        record = EvidenceRecord.from_dict(item)
        if record.factor_key in evidence:
            raise EvidenceError(
                f"manifest contains multiple versions for factor {record.factor_key!r}"
            )
        evidence[record.factor_key] = record
    cost_summary = {
        "external_calls": 0,
        "cache_hits": 0,
        "paid_provider_calls": 0,
        "ai_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "estimated_cost_eur": 0.0,
        "budget_cap_eur": 50.0,
        "replay": True,
    }
    replayed = _build_report(as_of, evidence, overrides, cost_summary, replay=True)
    if replayed["manifest"]["fingerprint"] != fingerprint:
        raise EvidenceError(
            "replay fingerprint mismatch: recomputed calculation differs from manifest"
        )
    replayed["manifest"]["replay_verification"] = {
        "source_run_id": manifest["run_id"],
        "source_fingerprint": fingerprint,
        "verified": True,
        "external_calls": 0,
    }
    return replayed
