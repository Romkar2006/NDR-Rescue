"""TMS client error classes. No secrets or raw bodies in messages."""

from __future__ import annotations


class TmsError(Exception):
    """Base error for every TMS client failure."""


class TmsRateLimited(TmsError):
    def __init__(self, retry_after: float = 2.0):
        self.retry_after = float(retry_after)
        super().__init__(f"rate limited, retry after {self.retry_after}s")


class TmsServerError(TmsError):
    def __init__(self, status: int, detail: str = "server error"):
        self.status = status
        self.detail = detail
        super().__init__(f"tms server error {status}: {detail}")


class TmsNotFound(TmsError):
    def __init__(self, detail: str = "not found"):
        self.detail = detail
        super().__init__(f"tms not found: {detail}")


class TmsValidationError(TmsError):
    def __init__(self, status: int, safe_detail: str = "validation error"):
        self.status = status
        self.safe_detail = safe_detail
        super().__init__(f"tms validation error {status}: {safe_detail}")


class TmsUnavailable(TmsError):
    def __init__(self, detail: str = "tms unavailable"):
        self.detail = detail
        super().__init__(f"tms unavailable: {detail}")
