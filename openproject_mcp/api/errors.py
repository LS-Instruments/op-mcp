"""Errors raised by the OpenProject API client (issue #44).

Everything the client raises derives from OpenProjectError:

    OpenProjectError
    ├── TransportError          no HTTP response (connection, DNS, TLS, timeout)
    ├── FeatureUnavailable      the server is too old for a feature (openproject_mcp/compat.py)
    ├── UnreadableAnswer        a success answer that isn't JSON (an HTML page),
    │                           an empty answer to a read (a GET or a form),
    │                           or a web page where an attachment's content
    │                           was redirected
    └── OpenProjectAPIError     an HTTP error response; ``status`` is its code
        ├── AuthError           401, 403, 407
        ├── NotFound            404
        ├── Conflict            409 (stale lockVersion)
        ├── ValidationError     400, 422
        └── ServerError         5xx

The class follows from the status in one place: like ``OSError(errno, ...)``
returning a FileNotFoundError, ``OpenProjectAPIError(404, ...)`` returns a
NotFound, so every raise gets the right class. API errors also carry the error objects OpenProject
sent (``details``: identifier and attribute, one per sub-error of a
MultipleErrors response), so callers can test ``exc.has("PropertyIsReadOnly",
"percentageDone")`` instead of matching the (localizable) message text.
"""

import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any


class OpenProjectError(Exception):
    """Base class of every error the OpenProject client raises."""


class TransportError(OpenProjectError):
    """The request got no HTTP response (connection, DNS, TLS or timeout)."""


class FeatureUnavailable(OpenProjectError):
    """The connected OpenProject is too old for a feature."""


class UnreadableAnswer(OpenProjectError):
    """A success answer (2xx) whose body isn't a JSON object, such as an HTML
    sign-in or error page, or that is empty for a read (a GET, or a form read
    over POST, #424): OPENPROJECT_URL is likely not OpenProject's address
    (#203). Also a web page, such as a file storage's sign-in page, where an
    attachment's content redirect should have led to the file (#421):
    OPENPROJECT_URL is right then, and the message says so. A response
    op-mcp can't handle, so "Internal error"
    (openproject_mcp/tool_errors.py)."""


@dataclass(frozen=True)
class ErrorDetail:
    """One OpenProject error object: its identifier, attribute and message.

    ``identifier`` is the last part of ``errorIdentifier`` (e.g.
    "PropertyIsReadOnly"); ``attribute`` is ``_embedded.details.attribute``
    (e.g. "percentageDone"), when the error is about a field.
    """

    identifier: str | None = None
    attribute: str | None = None
    message: str = ""


class OpenProjectAPIError(OpenProjectError):
    """An error response from the OpenProject API. ``status`` is the HTTP status.

    Constructing it directly returns the subclass for ``status`` (see _BY_STATUS).
    """

    def __new__(
        cls, status: int, message: str = "", details: Iterable[ErrorDetail] = ()
    ) -> OpenProjectAPIError:
        if cls is OpenProjectAPIError:
            cls = _BY_STATUS.get(status) or (
                ServerError if status >= 500 else OpenProjectAPIError
            )
        return super().__new__(cls, status, message)

    def __init__(
        self, status: int, message: str, details: Iterable[ErrorDetail] = ()
    ) -> None:
        super().__init__(message)
        self.status = status
        self.details: tuple[ErrorDetail, ...] = tuple(details)

    def has(self, identifier: str, attribute: str | None = None) -> bool:
        """Whether OpenProject reported ``identifier`` (on ``attribute``, if given)."""
        return any(
            detail.identifier == identifier
            and (attribute is None or detail.attribute == attribute)
            for detail in self.details
        )


class AuthError(OpenProjectAPIError):
    """401/403/407: the API key (or proxy credentials) is missing, wrong or lacks rights."""


class NotFound(OpenProjectAPIError):
    """404: the resource doesn't exist, or isn't visible to this API key."""


class Conflict(OpenProjectAPIError):
    """409: the resource changed in the meantime (stale lockVersion)."""


class ValidationError(OpenProjectAPIError):
    """400/422: OpenProject rejected the request or one of its values."""


class ServerError(OpenProjectAPIError):
    """5xx: the server (or a proxy in front of it) failed."""


_BY_STATUS: dict[int, type[OpenProjectAPIError]] = {
    400: ValidationError,
    401: AuthError,
    403: AuthError,
    404: NotFound,
    407: AuthError,
    409: Conflict,
    422: ValidationError,
}


def error_details(body: Any) -> list[ErrorDetail]:
    """The error objects in an OpenProject error body (JSON text or parsed).

    A single error gives one detail; a MultipleErrors body gives one per entry
    of ``_embedded.errors``. Anything that isn't an OpenProject error gives none.
    """
    if isinstance(body, (str, bytes)):
        try:
            body = json.loads(body) if body else None
        except json.JSONDecodeError, UnicodeDecodeError:
            return []
    if not isinstance(body, dict):
        return []
    sub_errors = (body.get("_embedded") or {}).get("errors")
    errors = sub_errors if isinstance(sub_errors, list) and sub_errors else [body]
    return [_detail(error) for error in errors if isinstance(error, dict)]


def _detail(error: dict[str, Any]) -> ErrorDetail:
    identifier = str(error.get("errorIdentifier") or "").rsplit(":", 1)[-1] or None
    details = (error.get("_embedded") or {}).get("details") or {}
    attribute = details.get("attribute") if isinstance(details, dict) else None
    return ErrorDetail(identifier, attribute, str(error.get("message") or ""))
