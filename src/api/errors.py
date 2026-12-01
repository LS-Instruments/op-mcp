"""Errors raised by the OpenProject API client."""


class OpenProjectAPIError(Exception):
    """An error response from the OpenProject API. ``status`` is the HTTP status."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
