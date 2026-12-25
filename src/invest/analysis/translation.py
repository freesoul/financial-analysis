"""Issuer / instrument / currency translation treatment (Milestone 7.5.2 WP2).

This module makes the economic meaning of a currency or share-count conversion explicit and
shared by the production analysis pipeline and isolated component revalidation.  It keeps
issuer domicile, instrument type, listing venue, depositary-receipt ratio, reporting currency,
valuation/forecast currency and trading currency as independent facts, so that a domestic
ordinary share is never penalised for an inapplicable ADR conversion or a same-currency
translation.

Treatment states:

``not_applicable``
    Verified ordinary share with matching reporting and valuation currency; no conversion.
``verified_identity_conversion``
    Same-currency identity conversion (verified) or an ordinary share whose reported and
    forecast currencies agree; no external quote required.
``verified_non_identity_conversion``
    A verified FX conversion and/or a verified depositary-receipt ratio is applied.
``required_but_unavailable``
    A conversion is required by the source/trading currencies but no verified rate exists.
``ambiguous_security_identity``
    The instrument cannot be safely identified as ordinary share or depositary receipt
    (for example a conflicting issuer match); ratio 1 must not be silently assumed.
``unverified_share_class_relationship``
    The instrument is a depositary receipt (or cannot be shown to be an ordinary share)
    and the ordinary-share ratio has not been verified.
"""

# pylint: disable=too-many-return-statements

from __future__ import annotations

from typing import Any

TREATMENT_NOT_APPLICABLE = "not_applicable"
TREATMENT_VERIFIED_IDENTITY = "verified_identity_conversion"
TREATMENT_VERIFIED_NON_IDENTITY = "verified_non_identity_conversion"
TREATMENT_REQUIRED_UNAVAILABLE = "required_but_unavailable"
TREATMENT_AMBIGUOUS = "ambiguous_security_identity"
TREATMENT_UNVERIFIED_SHARE_CLASS = "unverified_share_class_relationship"

BLOCKING_TREATMENTS = frozenset(
    {
        TREATMENT_REQUIRED_UNAVAILABLE,
        TREATMENT_AMBIGUOUS,
        TREATMENT_UNVERIFIED_SHARE_CLASS,
    }
)

_DEPOSITARY_MARKERS = ("american depositary", "depositary share", "depositary receipt", " adr", " ads", "gdr")
_ORDINARY_MARKERS = ("common share", "common stock", "ordinary share", "ordinary stock", "shares of common")
_FUND_MARKERS = ("fund", "etf", "exchange-traded", "unit investment", "money market")


def _text(value: Any) -> str:
    return str(value or "").strip()


def _currency(value: Any) -> str | None:
    text = _text(value).upper()
    return text or None


def _norm_kind(text: str | None) -> str | None:
    low = f" {_text(text).casefold().replace('_', ' ')} "
    if not low.strip():
        return None
    if any(marker in low for marker in _FUND_MARKERS):
        return "fund"
    if any(marker in low for marker in _DEPOSITARY_MARKERS):
        return "depositary_receipt"
    if any(marker in low for marker in _ORDINARY_MARKERS):
        return "ordinary_share"
    return None


def _cover_evidence(financial_package: dict) -> dict:
    quality = financial_package.get("financial_data_quality")
    if not isinstance(quality, dict):
        quality = {}
    listing = quality.get("listing_security")
    if not isinstance(listing, dict):
        listing = financial_package.get("listing_security")
    if not isinstance(listing, dict):
        listing = {}
    cover = listing.get("filing_cover_extraction")
    return cover if isinstance(cover, dict) else {}


def _ads_evidence(identity: dict, market: dict, financial_package: dict, document: dict | None) -> dict:
    for candidate in (
        financial_package.get("ads_ratio"),
        (financial_package.get("financial_data_quality") or {}).get("listing_security", {}).get("ads_ratio_estimate")
        if isinstance(financial_package.get("financial_data_quality"), dict) and isinstance((financial_package.get("financial_data_quality") or {}).get("listing_security"), dict)
        else None,
        financial_package.get("ads_ratio_estimate"),
        (document or {}).get("ads_ratio_estimate"),
        (identity or {}).get("ads_ratio"),
        (market or {}).get("ads_ratio"),
    ):
        if isinstance(candidate, dict) and candidate:
            return candidate
    return {}


def _annual_form(financial_package: dict) -> str | None:
    quality = financial_package.get("financial_data_quality")
    quality = quality if isinstance(quality, dict) else {}
    annual = quality.get("annual_filing") if isinstance(quality.get("annual_filing"), dict) else None
    if annual is None:
        annual = (financial_package.get("company_inputs") or {}).get("annual_filing")
    if not isinstance(annual, dict):
        return None
    form = _text(annual.get("form")).upper()
    return form or None


def _identity_flags(identity: dict) -> list[dict]:
    return [row for row in (identity.get("resolution_evidence") or identity.get("evidence") or []) if isinstance(row, dict)]


def infer_instrument_kind(
    *,
    identity: dict | None = None,
    market: dict | None = None,
    financial_package: dict | None = None,
    document: dict | None = None,
) -> tuple[str, dict]:
    """Return ``(instrument_kind, evidence)`` where kind is ordinary_share / depositary_receipt / ambiguous / fund.

    Precedence is explicit instrument metadata, then annual-filing cover evidence, then the ADS
    ratio evidence, then a conservative filing-form/listing inference.  A foreign issuer never
    implies a depositary receipt by itself, and a US listing never implies US domicile.
    """
    identity = identity if isinstance(identity, dict) else {}
    market = market if isinstance(market, dict) else {}
    financial_package = financial_package if isinstance(financial_package, dict) else {}
    document = document if isinstance(document, dict) else {}
    evidence: dict = {}
    for source_name, container in (
        ("identity", identity),
        ("instrument", identity.get("instrument") if isinstance(identity.get("instrument"), dict) else {}),
        ("market", market),
        ("financial_package", financial_package),
    ):
        for field in ("security_type", "instrument_type", "share_type", "quote_type", "instrument_kind"):
            value = container.get(field)
            kind = _norm_kind(value)
            if kind:
                evidence = {"source": f"{source_name}.{field}", "value": _text(value), "instrument_kind": kind}
                return kind, evidence
    cover = _cover_evidence(financial_package)
    for field in ("instrument_kind", "security_title", "title_of_class"):
        kind = _norm_kind(cover.get(field))
        if kind:
            evidence = {"source": "annual_filing_cover", "field": field, "value": _text(cover.get(field)), "instrument_kind": kind}
            return kind, evidence
    # An explicit identity-resolution ADR flag is verified evidence from the resolver.
    for entry in _identity_flags(identity):
        if entry.get("adr") is True or str(entry.get("instrument_kind") or "") == "depositary_receipt":
            return "depositary_receipt", {"source": "issuer_resolution", "value": "adr", "instrument_kind": "depositary_receipt"}
        if entry.get("instrument_kind") == "ordinary_share":
            return "ordinary_share", {"source": "issuer_resolution", "value": "ordinary_share", "instrument_kind": "ordinary_share"}
    ads = _ads_evidence(identity, market, financial_package, document)
    ads_status = _text(ads.get("status")).casefold()
    ads_ratio = ads.get("ratio")
    if (
        ads_status.startswith("verified_from")
        or ads_status == "verified"
        or (isinstance(ads_ratio, (int, float)) and abs(float(ads_ratio) - 1.0) > 1e-6 and _text(ads.get("confidence")).casefold() == "high")
    ):
        return "depositary_receipt", {"source": "ads_ratio_evidence", "value": ads_status or "verified", "instrument_kind": "depositary_receipt"}
    form = _annual_form(financial_package)
    if form in {"10-K", "10-K/A"}:
        return "ordinary_share", {"source": "annual_filing_form", "value": form, "instrument_kind": "ordinary_share"}
    if form in {"20-F", "20-F/A", "40-F", "40-F/A"}:
        # Foreign private issuers usually list ADSs on US exchanges, but some (e.g. Ferrari,
        # Ferrari-style dual listings) register ordinary/common shares directly.  Distinguish
        # using the ADS ratio evidence: a market-cap cross-check that reconciles to ratio 1
        # (or a ratio != 1) is verified market evidence; a bare low-confidence fallback is not.
        if ads_status == "estimated_from_sec_shares_vs_market_cap_and_price" and _text(ads.get("confidence")).casefold() in {"medium", "high"}:
            return "depositary_receipt", {"source": "ads_ratio_market_crosscheck", "value": ads_status, "instrument_kind": "depositary_receipt"}
        if ads_status.startswith("fallback_one") or not ads:
            return "ambiguous", {"source": "foreign_20f_low_confidence_ads_ratio", "value": ads_status or "missing", "instrument_kind": "ambiguous"}
        if ads_status.startswith("unresolved"):
            return "ambiguous", {"source": "ads_ratio_mismatch", "value": ads_status, "instrument_kind": "ambiguous"}
    return "ambiguous", {"source": "insufficient_instrument_evidence", "value": form or "unknown", "instrument_kind": "ambiguous"}


def _share_ratio_status(instrument_kind: str, ads: dict) -> dict:
    ratio_raw = ads.get("ratio")
    confidence = _text(ads.get("confidence")).casefold()
    status = _text(ads.get("status")).casefold()
    source = _text(ads.get("source"))
    if instrument_kind == "ordinary_share":
        return {
            "required": False,
            "verified": True,
            "ratio": 1.0,
            "basis": "ordinary_share_no_depositary_ratio",
            "source": "instrument_identity",
            "source_status": status or "ordinary_share",
        }
    if instrument_kind == "fund":
        return {"required": False, "verified": True, "ratio": 1.0, "basis": "fund_not_company_equity", "source": "instrument_identity", "source_status": status}
    if instrument_kind == "ambiguous":
        return {"required": True, "verified": False, "ratio": None, "basis": "instrument_identity_ambiguous", "source": "instrument_identity", "source_status": status or "unknown"}
    # depositary receipt
    verified_disclosure = status.startswith("verified_from") or (confidence == "high" and status != "fallback_one_no_market_cross_check")
    verified_crosscheck = status == "estimated_from_sec_shares_vs_market_cap_and_price" and confidence in {"medium", "high"}
    if ratio_raw is None:
        verified_disclosure = False
        verified_crosscheck = False
    if verified_disclosure:
        basis = "verified_depositary_ratio_disclosure"
        verified = True
    elif verified_crosscheck:
        basis = "verified_depositary_ratio_market_crosscheck"
        verified = True
    else:
        basis = "unverified_depositary_ratio"
        verified = False
    return {
        "required": True,
        "verified": verified,
        "ratio": float(ratio_raw) if verified and ratio_raw is not None else None,
        "basis": basis,
        "source": source or ("annual filing cover" if verified_disclosure else "ads_ratio_estimate"),
        "source_status": status or "unknown",
        "relative_error_to_simple_ratio": ads.get("relative_error_to_simple_ratio"),
    }


def assess_translation_treatment(
    *,
    identity: dict | None = None,
    market: dict | None = None,
    financial_package: dict | None = None,
    valuation: dict | None = None,
    profile: dict | None = None,
    document: dict | None = None,
    portfolio_base_currency: str | None = None,
) -> dict:
    """Assess the complete translation treatment for an issuer/listing.

    The returned dictionary is JSON-serialisable and records each independent fact plus the
    treatment label and a ``blocking`` flag.  ``blocking`` is true only when a required
    conversion cannot be verified or the security identity itself is unresolved.
    """
    document = document if isinstance(document, dict) else {}
    identity = identity if isinstance(identity, dict) else (document.get("identity") if isinstance(document.get("identity"), dict) else {})
    market = market if isinstance(market, dict) else (document.get("market") if isinstance(document.get("market"), dict) else {})
    financial_package = financial_package if isinstance(financial_package, dict) else (document.get("financial_package") if isinstance(document.get("financial_package"), dict) else {})
    valuation = (
        valuation
        if isinstance(valuation, dict)
        else (document.get("valuation") if isinstance(document.get("valuation"), dict) else (document.get("frozen_valuation") if isinstance(document.get("frozen_valuation"), dict) else {}))
    )
    profile = profile if isinstance(profile, dict) else (document.get("profile") if isinstance(document.get("profile"), dict) else {})

    instrument_kind, instrument_evidence = infer_instrument_kind(identity=identity, market=market, financial_package=financial_package, document=document)
    ads = _ads_evidence(identity, market, financial_package, document)
    share_ratio = _share_ratio_status(instrument_kind, ads)

    reporting_currency = _currency(financial_package.get("reporting_currency") or identity.get("reporting_currency") or profile.get("reporting_currency"))
    valuation_currency = _currency(valuation.get("currency") or valuation.get("valuation_currency") or profile.get("valuation_currency") or market.get("price_currency") or market.get("currency"))
    trading_currency = _currency(market.get("price_currency") or market.get("currency") or profile.get("price_currency") or valuation_currency)

    fx = financial_package.get("fx_translation")
    if not isinstance(fx, dict):
        fx = document.get("fx_translation") if isinstance(document.get("fx_translation"), dict) else {}
    fx_source = _text(fx.get("source"))
    fx_status = _text(fx.get("status")).casefold()
    fx_rate = fx.get("rate")
    currencies_match = bool(reporting_currency and valuation_currency and reporting_currency == valuation_currency)
    if currencies_match:
        fx_required = False
        fx_verified = True
        fx_basis = "same_currency_no_external_quote"
    else:
        fx_required = bool(reporting_currency and valuation_currency)
        fx_verified = fx_status == "verified" and fx_rate is not None
        if not fx_required:
            fx_basis = "currency_unknown"
        elif fx_verified:
            fx_basis = "verified_external_fx"
        else:
            fx_basis = "required_fx_unavailable"

    issuer_country = _text(identity.get("country") or identity.get("domicile") or market.get("country") or profile.get("country")).upper() or None
    listing_exchange = _text(identity.get("exchange") or market.get("exchange") or profile.get("exchange")) or None
    listing_currency_resolved = trading_currency
    primary_listing = {
        "exchange": listing_exchange,
        "trading_currency": trading_currency,
        "mic": identity.get("mic") or market.get("mic"),
    }
    secondary_listings = []
    for raw in identity.get("secondary_listings") or market.get("secondary_listings") or []:
        if isinstance(raw, dict):
            secondary_listings.append(
                {
                    "exchange": raw.get("exchange"),
                    "trading_currency": _currency(raw.get("currency") or raw.get("price_currency")),
                    "mic": raw.get("mic"),
                }
            )

    if instrument_kind == "fund":
        treatment = TREATMENT_NOT_APPLICABLE
        reason = "fund_or_etf_not_operating_company_equity"
    elif instrument_kind == "ambiguous":
        treatment = TREATMENT_AMBIGUOUS
        reason = "security_identity_unresolved_do_not_assume_ratio_one"
    elif share_ratio["required"] and not share_ratio["verified"]:
        treatment = TREATMENT_UNVERIFIED_SHARE_CLASS
        reason = "depositary_receipt_ratio_unverified"
    elif not share_ratio["verified"]:
        treatment = TREATMENT_UNVERIFIED_SHARE_CLASS
        reason = "share_class_relationship_unverified"
    elif fx_required and not fx_verified:
        treatment = TREATMENT_REQUIRED_UNAVAILABLE
        reason = "required_fx_conversion_unavailable"
    elif fx_required or share_ratio["required"]:
        treatment = TREATMENT_VERIFIED_NON_IDENTITY
        reason = "verified_fx_and_or_depositary_conversion"
    elif currencies_match:
        treatment = TREATMENT_VERIFIED_IDENTITY
        reason = "same_currency_verified_identity"
    else:
        treatment = TREATMENT_NOT_APPLICABLE
        reason = "no_conversion_required"

    blocking = treatment in BLOCKING_TREATMENTS
    return {
        "schema": "translation_treatment_v1",
        "treatment": treatment,
        "blocking": blocking,
        "reason": reason,
        "issuer": {
            "company_id": identity.get("company_id"),
            "name": identity.get("name"),
            "ticker": identity.get("ticker"),
            "cik": identity.get("cik"),
            "domicile_country": issuer_country,
            "reporting_jurisdiction": identity.get("reporting_jurisdiction") or ("US" if identity.get("cik") else None),
        },
        "instrument": {
            "kind": instrument_kind,
            "evidence": instrument_evidence,
            "is_ordinary_share": instrument_kind == "ordinary_share",
            "is_depositary_receipt": instrument_kind == "depositary_receipt",
            "is_ambiguous": instrument_kind == "ambiguous",
        },
        "listings": {
            "primary": primary_listing,
            "secondary": secondary_listings,
        },
        "currencies": {
            "reporting": reporting_currency,
            "forecast": valuation_currency,
            "valuation": valuation_currency,
            "trading": listing_currency_resolved,
            "portfolio_base": _currency(portfolio_base_currency),
        },
        "share_ratio": share_ratio,
        "fx": {
            "required": fx_required,
            "verified": fx_verified,
            "same_currency": currencies_match,
            "basis": fx_basis,
            "source": fx_source or fx.get("source"),
            "status": fx_status or None,
            "rate": fx_rate,
        },
        "listing_currency_matches_trading": bool(trading_currency and trading_currency == valuation_currency),
        "components": {
            "identity_conversion": {
                "applicable": share_ratio["required"] or fx_required,
                "verified": (not share_ratio["required"] or share_ratio["verified"]) and (not fx_required or fx_verified),
            },
            "fx_conversion": {"applicable": fx_required, "verified": fx_verified, "basis": fx_basis},
            "share_ratio": share_ratio,
        },
    }


def build_eligibility_provenance(
    *,
    profile: dict | None = None,
    financial_package: dict | None = None,
    market: dict | None = None,
    valuation: dict | None = None,
    document: dict | None = None,
    portfolio_base_currency: str | None = None,
) -> tuple[dict, dict]:
    """Build the shared eligibility provenance and translation assessment.

    Used by the production orchestrator and isolated component revalidation so both pass the
    same stale-metric, currency/ADS and freshness inputs to :func:`assess_eligibility`.
    """
    document = document if isinstance(document, dict) else {}
    financial_package = financial_package if isinstance(financial_package, dict) else document.get("financial_package") or {}
    profile = profile if isinstance(profile, dict) else document.get("profile") or {}
    market = market if isinstance(market, dict) else document.get("market") or {}
    valuation = valuation if isinstance(valuation, dict) else document.get("valuation") or document.get("frozen_valuation") or {}
    identity = document.get("identity") if isinstance(document.get("identity"), dict) else {}
    translation = assess_translation_treatment(
        identity=identity,
        market=market,
        financial_package=financial_package,
        valuation=valuation,
        profile=profile,
        document=document,
        portfolio_base_currency=portfolio_base_currency,
    )
    quality = financial_package.get("financial_data_quality")
    if not isinstance(quality, dict):
        quality = document.get("financial_data_quality") if isinstance(document.get("financial_data_quality"), dict) else {}
    provenance = {
        "actuals": profile.get("actuals") or {},
        "claims": profile.get("claims") or {},
        "short_window_beta": (market.get("beta_detail") or {}).get("status") == "computed_short_window_provider_limited",
        "fx_ads_low_confidence": bool(translation["blocking"]),
        "translation_treatment": translation,
        "newer_interim_filed": bool(quality.get("newer_interim_filed")),
    }
    return provenance, translation
