"""Issuer, security, listing and ticker-history identity registry."""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from ..errors import AmbiguousIdentityError, IdentityError, ValidationError


def _parse_date(value: str) -> date:
    return date.fromisoformat(value)


def _parse_optional_date(value: str | None) -> date | None:
    return _parse_date(value) if value else None


def _parse_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValidationError("timestamp requires an explicit timezone")
    return parsed


@dataclass(frozen=True)
class TickerSymbol:
    """Dated ticker symbol mapping for a listing."""

    ticker: str
    valid_from: date | None = None
    valid_to: date | None = None
    source_url: str = ""

    def active_on(self, on_date: date) -> bool:
        """Return whether the ticker symbol is active on the given date."""
        if self.valid_from is not None and on_date < self.valid_from:
            return False
        return self.valid_to is None or on_date <= self.valid_to

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary representation."""
        return {
            "ticker": self.ticker,
            "valid_from": self.valid_from.isoformat() if self.valid_from else None,
            "valid_to": self.valid_to.isoformat() if self.valid_to else None,
            "source_url": self.source_url,
        }


@dataclass(frozen=True)
class Issuer:
    """Issuer identity record including LEI, CIK and jurisdiction."""

    issuer_id: str
    name: str
    legal_name: str
    reporting_currency: str
    lei: str | None = None
    cik: str | None = None
    jurisdiction: str | None = None
    registration_status: str | None = None
    status: str = "active"
    former_names: tuple[str, ...] = ()
    source_urls: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary representation."""
        return {
            "issuer_id": self.issuer_id,
            "name": self.name,
            "legal_name": self.legal_name,
            "reporting_currency": self.reporting_currency,
            "lei": self.lei,
            "cik": self.cik,
            "jurisdiction": self.jurisdiction,
            "registration_status": self.registration_status,
            "status": self.status,
            "former_names": list(self.former_names),
            "source_urls": list(self.source_urls),
        }


@dataclass(frozen=True)
class Security:
    """Security record including ISIN, FIGI and voting rights metadata."""

    security_id: str
    issuer_id: str
    share_class: str
    voting_rights: str
    ordinary_shares_per_unit: float
    currency: str = "EUR"
    isin: str | None = None
    figi: str | None = None
    share_class_figi: str | None = None
    is_depositary_receipt: bool = False
    underlying_security_id: str | None = None
    source_urls: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary representation."""
        return {
            "security_id": self.security_id,
            "issuer_id": self.issuer_id,
            "share_class": self.share_class,
            "voting_rights": self.voting_rights,
            "ordinary_shares_per_unit": self.ordinary_shares_per_unit,
            "currency": self.currency,
            "isin": self.isin,
            "figi": self.figi,
            "share_class_figi": self.share_class_figi,
            "is_depositary_receipt": self.is_depositary_receipt,
            "underlying_security_id": self.underlying_security_id,
            "source_urls": list(self.source_urls),
        }


@dataclass(frozen=True)
class Listing:
    """Venue listing with MIC, currency, validity dates and ticker history."""

    listing_id: str
    security_id: str
    ticker: str
    mic: str
    currency: str
    venue: str
    calendar: str
    valid_from: date | None = None
    valid_to: date | None = None
    figi: str | None = None
    status: str = "active"
    ticker_history: tuple[TickerSymbol, ...] = ()
    source_urls: tuple[str, ...] = ()

    def is_active(self, on_date: date) -> bool:
        """Return whether the listing is active on the given date."""
        if self.valid_from is not None and on_date < self.valid_from:
            return False
        return self.valid_to is None or on_date <= self.valid_to

    def active_symbols(self, on_date: date) -> tuple[TickerSymbol, ...]:
        """Return ticker symbols active on the given date."""
        if not self.is_active(on_date):
            return ()
        if self.ticker_history:
            return tuple(symbol for symbol in self.ticker_history if symbol.active_on(on_date))
        return (TickerSymbol(self.ticker, self.valid_from, self.valid_to),)

    def active_tickers(self, on_date: date) -> tuple[str, ...]:
        """Return active ticker strings on the given date."""
        return tuple(symbol.ticker for symbol in self.active_symbols(on_date))

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary representation."""
        return {
            "listing_id": self.listing_id,
            "security_id": self.security_id,
            "ticker": self.ticker,
            "mic": self.mic,
            "currency": self.currency,
            "venue": self.venue,
            "calendar": self.calendar,
            "valid_from": self.valid_from.isoformat() if self.valid_from else None,
            "valid_to": self.valid_to.isoformat() if self.valid_to else None,
            "figi": self.figi,
            "status": self.status,
            "ticker_history": [symbol.to_dict() for symbol in self.ticker_history],
            "source_urls": list(self.source_urls),
        }


@dataclass(frozen=True)
class SecurityListing:
    """Pairing of a security with one of its listings."""

    security: Security
    listing: Listing

    def __post_init__(self) -> None:
        if self.security.security_id != self.listing.security_id:
            raise ValidationError("listing references a different security")

    def ordinary_equivalents(self, units: float) -> float:
        """Return ordinary-share equivalents for a holding quantity."""
        if units < 0:
            raise ValidationError("holding units cannot be negative")
        return units * self.security.ordinary_shares_per_unit


def validate_listings(
    issuer: Issuer,
    securities: list[Security],
    listings: list[Listing],
) -> list[SecurityListing]:
    """Validate listings against securities and return paired records."""
    security_by_id = {}
    for security in securities:
        if security.issuer_id != issuer.issuer_id:
            raise ValidationError(f"security {security.security_id} does not belong to issuer {issuer.issuer_id}")
        if security.security_id in security_by_id:
            raise ValidationError(f"duplicate security id: {security.security_id}")
        if security.ordinary_shares_per_unit <= 0:
            raise ValidationError("ordinary_shares_per_unit must be positive")
        security_by_id[security.security_id] = security

    seen_listing_ids: set[str] = set()
    result: list[SecurityListing] = []
    for listing in listings:
        if listing.listing_id in seen_listing_ids:
            raise ValidationError(f"duplicate listing id: {listing.listing_id}")
        seen_listing_ids.add(listing.listing_id)
        if len(listing.currency) != 3 or listing.currency != listing.currency.upper():
            raise ValidationError(f"invalid listing currency: {listing.currency!r}")
        security = security_by_id.get(listing.security_id)
        if security is None:
            raise ValidationError(f"listing {listing.listing_id} has unknown security")
        result.append(SecurityListing(security=security, listing=listing))
    return result


@dataclass(frozen=True)
class IdentityResolution:
    """Resolved issuer, security and listing result."""

    issuer: Issuer
    security: Security
    listing: Listing
    active_listings: tuple[Listing, ...]
    method: str
    matched_ticker: str | None = None
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary representation."""
        return {
            "method": self.method,
            "matched_ticker": self.matched_ticker,
            "issuer": self.issuer.to_dict(),
            "security": self.security.to_dict(),
            "listing": self.listing.to_dict(),
            "active_listings": [listing.to_dict() for listing in self.active_listings],
            "warnings": list(self.warnings),
        }


class IdentityRegistry:
    """Lookup registry for issuers, securities and listings."""

    def __init__(
        self,
        issuers: list[Issuer],
        securities: list[Security],
        listings: list[Listing],
    ) -> None:
        self.issuers = {issuer.issuer_id: issuer for issuer in issuers}
        self.securities = {security.security_id: security for security in securities}
        self.listings = {listing.listing_id: listing for listing in listings}
        self._security_listings: list[SecurityListing] = []
        for issuer in issuers:
            issuer_securities = [security for security in securities if security.issuer_id == issuer.issuer_id]
            security_ids = {security.security_id for security in issuer_securities}
            issuer_listings = [listing for listing in listings if listing.security_id in security_ids]
            if issuer_securities:
                self._security_listings.extend(validate_listings(issuer, issuer_securities, issuer_listings))

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "IdentityRegistry":
        """Build an instance from a dictionary."""
        issuers = []
        for item in payload.get("issuers", []):
            issuers.append(
                Issuer(
                    issuer_id=item["issuer_id"],
                    name=item["name"],
                    legal_name=item.get("legal_name", item["name"]),
                    reporting_currency=item["reporting_currency"],
                    lei=item.get("lei"),
                    cik=item.get("cik"),
                    jurisdiction=item.get("jurisdiction"),
                    registration_status=item.get("registration_status"),
                    status=item.get("status", "active"),
                    former_names=tuple(item.get("former_names", ())),
                    source_urls=tuple(item.get("source_urls", ())),
                )
            )
        securities = []
        for item in payload.get("securities", []):
            securities.append(
                Security(
                    security_id=item["security_id"],
                    issuer_id=item["issuer_id"],
                    share_class=item["share_class"],
                    voting_rights=item["voting_rights"],
                    ordinary_shares_per_unit=float(item["ordinary_shares_per_unit"]),
                    currency=item.get("currency", "EUR"),
                    isin=item.get("isin"),
                    figi=item.get("figi"),
                    share_class_figi=item.get("share_class_figi"),
                    is_depositary_receipt=bool(item.get("is_depositary_receipt", False)),
                    underlying_security_id=item.get("underlying_security_id"),
                    source_urls=tuple(item.get("source_urls", ())),
                )
            )
        listings = []
        for item in payload.get("listings", []):
            listings.append(
                Listing(
                    listing_id=item["listing_id"],
                    security_id=item["security_id"],
                    ticker=item["ticker"],
                    mic=item["mic"],
                    currency=item["currency"],
                    venue=item["venue"],
                    calendar=item["calendar"],
                    valid_from=_parse_optional_date(item.get("valid_from")),
                    valid_to=_parse_optional_date(item.get("valid_to")),
                    figi=item.get("figi"),
                    status=item.get("status", "active"),
                    ticker_history=tuple(
                        TickerSymbol(
                            ticker=symbol["ticker"],
                            valid_from=_parse_optional_date(symbol.get("valid_from")),
                            valid_to=_parse_optional_date(symbol.get("valid_to")),
                            source_url=symbol.get("source_url", ""),
                        )
                        for symbol in item.get("ticker_history", ())
                    ),
                    source_urls=tuple(item.get("source_urls", ())),
                )
            )
        return cls(issuers=issuers, securities=securities, listings=listings)

    def _active_listings_for_security(self, security_id: str, on_date: date) -> tuple[Listing, ...]:
        active = [
            pair.listing
            for pair in self._security_listings
            if pair.security.security_id == security_id and pair.listing.is_active(on_date)
        ]
        return tuple(sorted(active, key=lambda listing: (listing.mic, listing.listing_id)))

    def resolve_by_isin(self, isin: str, on_date: date) -> IdentityResolution:
        """Resolve an issuer, security and listing by ISIN."""
        matches = [
            security
            for security in self.securities.values()
            if security.isin is not None and security.isin.upper() == isin.upper()
        ]
        if not matches:
            raise IdentityError(f"no security with ISIN {isin!r}")
        if len(matches) > 1:
            raise AmbiguousIdentityError(
                f"ISIN {isin!r} matches multiple securities",
                tuple(sorted(security.security_id for security in matches)),
            )
        security = matches[0]
        issuer = self.issuers[security.issuer_id]
        active_listings = self._active_listings_for_security(security.security_id, on_date)
        if not active_listings:
            raise IdentityError(f"security {security.security_id} has no active listing on {on_date.isoformat()}")
        return IdentityResolution(
            issuer=issuer,
            security=security,
            listing=active_listings[0],
            active_listings=active_listings,
            method="isin",
        )

    def resolve_by_ticker(
        self,
        ticker: str,
        mic: str | None,
        on_date: date,
    ) -> IdentityResolution:
        """Resolve an issuer, security and listing by ticker and optional MIC."""
        target = ticker.upper()
        matches: list[tuple[SecurityListing, str]] = []
        for pair in self._security_listings:
            listing = pair.listing
            if mic is not None and listing.mic.upper() != mic.upper():
                continue
            for symbol in listing.active_symbols(on_date):
                if symbol.ticker.upper() == target:
                    matches.append((pair, symbol.ticker))
                    break
        if not matches:
            scope = f" on MIC {mic.upper()}" if mic else ""
            raise IdentityError(f"no active listing for ticker {target!r}{scope} on {on_date.isoformat()}")
        unique_listings = {pair.listing.listing_id for pair, _ in matches}
        if len(unique_listings) > 1:
            raise AmbiguousIdentityError(
                f"ticker {target!r} is ambiguous without a venue or MIC",
                tuple(
                    f"{pair.listing.mic}:{pair.listing.currency}:{pair.listing.listing_id}"
                    for pair, _ in sorted(matches, key=lambda item: item[0].listing.listing_id)
                ),
            )
        pair, matched_ticker = matches[0]
        issuer = self.issuers[pair.security.issuer_id]
        active_listings = self._active_listings_for_security(pair.security.security_id, on_date)
        warnings = ()
        if pair.listing.status not in ("active", "listed"):
            warnings = (f"listing status is {pair.listing.status}",)
        return IdentityResolution(
            issuer=issuer,
            security=pair.security,
            listing=pair.listing,
            active_listings=active_listings,
            method="ticker+mic" if mic else "ticker",
            matched_ticker=matched_ticker,
            warnings=warnings,
        )

    def security_listing(self, listing_id: str) -> SecurityListing:
        """Return the security-listing pair for a listing id."""
        for pair in self._security_listings:
            if pair.listing.listing_id == listing_id:
                return pair
        raise IdentityError(f"unknown listing id: {listing_id}")

    def historical_tickers(self, listing_id: str) -> list[dict]:
        """Return recorded ticker history for a listing."""
        listing = self.listings[listing_id]
        return [symbol.to_dict() for symbol in listing.ticker_history]


def parse_registry_datetime(value: str) -> datetime:
    """Parse a registry timestamp into UTC."""
    return _parse_datetime(value)
