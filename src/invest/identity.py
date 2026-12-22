from dataclasses import dataclass
from datetime import date

from .errors import ValidationError


@dataclass(frozen=True)
class Issuer:
    issuer_id: str
    name: str
    legal_name: str
    reporting_currency: str
    lei: str | None = None
    cik: str | None = None


@dataclass(frozen=True)
class Security:
    security_id: str
    issuer_id: str
    share_class: str
    voting_rights: str
    ordinary_shares_per_unit: float
    currency: str


@dataclass(frozen=True)
class Listing:
    listing_id: str
    security_id: str
    ticker: str
    mic: str
    currency: str
    venue: str
    calendar: str
    valid_from: date
    valid_to: date | None = None

    def is_active(self, on_date: date) -> bool:
        return self.valid_from <= on_date and (self.valid_to is None or on_date <= self.valid_to)


@dataclass(frozen=True)
class SecurityListing:
    security: Security
    listing: Listing

    def __post_init__(self) -> None:
        if self.security.security_id != self.listing.security_id:
            raise ValidationError("listing references a different security")

    def ordinary_equivalents(self, units: float) -> float:
        if units < 0:
            raise ValidationError("holding units cannot be negative")
        return units * self.security.ordinary_shares_per_unit


def validate_listings(
    issuer: Issuer,
    securities: list[Security],
    listings: list[Listing],
) -> list[SecurityListing]:
    security_by_id = {}
    for security in securities:
        if security.issuer_id != issuer.issuer_id:
            raise ValidationError(
                f"security {security.security_id} does not belong to issuer {issuer.issuer_id}"
            )
        if security.security_id in security_by_id:
            raise ValidationError(f"duplicate security id: {security.security_id}")
        security_by_id[security.security_id] = security

    seen_listing_ids: set[str] = set()
    result: list[SecurityListing] = []
    for listing in listings:
        if listing.listing_id in seen_listing_ids:
            raise ValidationError(f"duplicate listing id: {listing.listing_id}")
        seen_listing_ids.add(listing.listing_id)
        security = security_by_id.get(listing.security_id)
        if security is None:
            raise ValidationError(f"listing {listing.listing_id} has unknown security")
        if listing.currency != security.currency:
            raise ValidationError(
                f"listing {listing.listing_id} currency does not match security currency"
            )
        result.append(SecurityListing(security=security, listing=listing))
    return result
