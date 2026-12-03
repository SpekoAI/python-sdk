"""Error types for the Speko Python SDK."""

from __future__ import annotations

from typing import Optional


class SpekoApiError(Exception):
    """Base error for all Speko API errors.

    The API host sends upper-case codes (PHONE_NUMBER_NOT_FOUND); the router
    sends lower-case ones (insufficient_credit) with an optional hint,
    retryable flag and request id.
    """

    def __init__(
        self,
        message: str,
        status: int,
        code: str = "UNKNOWN",
        *,
        hint: Optional[str] = None,
        retryable: Optional[bool] = None,
        request_id: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.hint = hint
        self.retryable = retryable
        self.request_id = request_id


class SpekoAuthError(SpekoApiError):
    """Raised when the API key is invalid or missing."""

    def __init__(
        self,
        message: str = "Invalid or missing API key",
        code: str = "AUTH_ERROR",
        **details: Optional[object],
    ) -> None:
        super().__init__(message, status=401, code=code, **details)  # type: ignore[arg-type]


class SpekoRateLimitError(SpekoApiError):
    """Raised when the rate limit is exceeded."""

    def __init__(
        self,
        message: str = "Rate limit exceeded",
        retry_after: Optional[int] = None,
        code: str = "RATE_LIMITED",
        **details: Optional[object],
    ) -> None:
        super().__init__(message, status=429, code=code, **details)  # type: ignore[arg-type]
        self.retry_after = retry_after


class SpekoConfigError(ValueError):
    """The client is missing configuration a call needs, such as a host URL.
    Nothing was sent."""
