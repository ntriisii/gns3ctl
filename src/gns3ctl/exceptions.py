"""Typed exceptions for gns3ctl."""

from __future__ import annotations


class GNS3Error(Exception):
    """Base error for all gns3ctl operations."""


class GNS3ConnectionError(GNS3Error):
    """Raised when the GNS3 server cannot be reached or times out."""


class GNS3AuthError(GNS3Error):
    """Raised when authentication fails or the cached session has expired."""


class GNS3APIError(GNS3Error):
    """Raised when the GNS3 REST API returns an unexpected HTTP error."""

    def __init__(
        self,
        status_code: int,
        message: str,
        url: str = "",
    ) -> None:
        self.status_code = status_code
        self.message = message
        self.url = url
        super().__init__(f"HTTP {status_code}: {message}")


class GNS3NotFoundError(GNS3APIError):
    """Raised when a requested project, node, link, or resource does not exist (HTTP 404)."""

    def __init__(self, message: str, url: str = "") -> None:
        super().__init__(404, message, url)
