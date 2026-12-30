"""Shared exception hierarchy for the research engine."""


class InvestError(Exception):
    """Base class for research engine errors."""


class ValidationError(InvestError):
    """Raised when validation fails on model or evidence input."""


class UnitMismatchError(ValidationError):
    """Raised when a value has an incompatible unit."""


class CycleError(ValidationError):
    """Raised when the calculation graph contains a cycle."""

    def __init__(self, path: tuple[str, ...]):
        self.path = path
        joined = " -> ".join(path)
        super().__init__(f"same-period cycle rejected: {joined}")


class ModelValidationError(ValidationError):
    """Raised when valuation model inputs are refused."""


class EvidenceError(InvestError):
    """Raised when evidence is missing or inconsistent."""


class IdentityError(InvestError):
    """Raised when identity resolution fails."""


class AmbiguousIdentityError(IdentityError):
    """Raised when a ticker or ISIN is ambiguous."""

    def __init__(self, message: str, candidates: tuple[str, ...]):
        self.candidates = candidates
        joined = ", ".join(candidates)
        super().__init__(f"{message}: {joined}")


class ProviderError(InvestError):
    """Raised when an external provider request fails."""


class TransientProviderError(ProviderError):
    """Raised for retryable network, timeout or server failures."""


class ResponseTimeoutError(TransientProviderError):
    """Raised when a provider connection or response times out."""


class MissingDataError(ProviderError):
    """Raised when a provider returns missing data such as HTTP 404."""


class AuthenticationError(ProviderError):
    """Raised when provider credentials or authorization are rejected."""


class EntitlementError(ProviderError):
    """Raised when provider credentials are valid but the plan does not include the requested data."""


class QuotaExhaustedError(ProviderError):
    """Raised when a provider or local quota is exhausted."""

    def __init__(self, message: str, retry_after_seconds: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class CircuitOpenError(TransientProviderError):
    """Raised when a provider circuit breaker is open."""


class FxError(InvestError):
    """Raised when no FX rate is available at a cutoff."""
