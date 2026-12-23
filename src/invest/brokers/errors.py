"""Error hierarchy for read-only broker connectors."""

from ..errors import InvestError


class BrokerError(InvestError):
    """Base error for broker configuration, acquisition and synchronization."""


class BrokerConfigurationError(BrokerError):
    """Raised when required broker configuration is missing or invalid."""


class BrokerAuthenticationError(BrokerError):
    """Raised when broker credentials are rejected, invalid or expired."""


class BrokerPermissionError(BrokerError):
    """Raised when credentials lack a required read permission/scope."""


class BrokerRateLimitError(BrokerError):
    """Raised when a broker rate limit remains exceeded after retries."""

    def __init__(self, message: str, retry_after_seconds: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class BrokerPendingReportError(BrokerError):
    """Raised when an asynchronous report is still being generated."""


class BrokerReportIncompleteError(BrokerError):
    """Raised when a broker response is incomplete or malformed."""


class BrokerUnavailableError(BrokerError):
    """Raised when a broker endpoint is unavailable, timed out or failed transiently."""


class UnsupportedCapabilityError(BrokerError):
    """Raised when a broker connector does not support a requested capability."""


class BrokerHttpError(BrokerError):
    """Raised for non-retryable or exhausted HTTP responses from a broker endpoint."""

    def __init__(self, message: str, *, status: int | None = None, response=None) -> None:
        super().__init__(message)
        self.status = status
        self.response = response
