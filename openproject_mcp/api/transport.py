"""HTTP core of the OpenProject API client (issue #35).

One pooled aiohttp session per client and event loop, a single request path
(_send), JSON handling and error formatting, collection paging, optimistic
locking (_patch_with_lock) and the API root/spec. The per-area gateways in
this package build on it.
"""

import asyncio
import base64
import json
import logging
import re
import ssl
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse, urlsplit, urlunsplit

import aiohttp
from aiohttp.http_exceptions import (
    ContentEncodingError,
    ContentLengthError,
    HttpProcessingError,
    PayloadEncodingError,
    TransferEncodingError,
)
from multidict import CIMultiDict

from openproject_mcp.api.errors import (
    Conflict,
    OpenProjectAPIError,
    TransportError,
    UnreadableAnswer,
    error_details,
)
from openproject_mcp.version import __version__  # single source: pyproject.toml

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 30  # seconds per API request
ATTACHMENT_TIMEOUT = 120  # seconds for attachment downloads/uploads
REDIRECT_STATUSES = (301, 302, 303, 307, 308)


def without_userinfo(url: str | None) -> str | None:
    """``url`` without its userinfo, to log or show it:
    ``http://u:pw@proxy:3128`` -> ``http://proxy:3128``."""
    if not url:
        return url
    parts = urlsplit(url)
    if "@" not in parts.netloc:
        return url
    return urlunsplit(parts._replace(netloc=parts.netloc.rpartition("@")[2]))


# The userinfo of any URL in a text: "https://u:pw@host" -> "https://host".
_USERINFO = re.compile(r"(?<=://)[^/\s?#]*@")


def without_userinfo_in(text: str) -> str:
    """``text`` with the userinfo of every URL in it removed, e.g. an
    aiohttp error message that quotes the request URL."""
    return _USERINFO.sub("", text)


def normalize_collection(result: dict[str, Any]) -> dict[str, Any]:
    """Make sure a collection response has ``_embedded.elements`` (a list)."""
    embedded = result.get("_embedded")
    if not isinstance(embedded, dict):
        result["_embedded"] = {"elements": []}
    elif "elements" not in embedded:
        embedded["elements"] = []
    return result


# Hints for 401 and 403 (#285). With op-mcp's Basic ``apikey:`` login,
# OpenProject 15-18 answer every rejected key the same way (401,
# Unauthenticated, "You did not provide the correct credentials."): a wrong,
# revoked or deleted key, an expired one (API tokens expire from OpenProject
# 18.0), a locked user, API tokens switched off. So the hint names them all.
# op-mcp can't tell how it was installed, so the hint names both places the
# key is set (ADR 0007, Q11): the setting, and the settings of the Claude
# Desktop extension (bundle/manifest.json, its "OpenProject API token" field).
AUTHENTICATION_FAILED_HINT = (
    "Authentication failed: OpenProject did not accept the API key. It may be "
    "wrong, revoked or expired (API tokens can expire from OpenProject 18), its "
    "user may be locked, or API tokens may be disabled on this instance; "
    "OpenProject answers all of these the same way. A new API token can be "
    "created in OpenProject under My account > Access tokens, and set as "
    "op-mcp's API key: OPENPROJECT_API_KEY, or, for the op-mcp extension in "
    'Claude Desktop, its "OpenProject API token" in the extension\'s settings.'
)
MISSING_PERMISSION_HINT = "Access denied. The user lacks required permissions."
# OPENPROJECT_URL as the setting and the extension's field (ADR 0007, Q11), for
# the hints that suspect the address: it is cut at five page paths only
# (settings.OPENPROJECT_PAGE_PATHS), so it can still hold another page's path
# (#203, decided on the issue, comment 7462552971).
_ADDRESS_SETTING = (
    'OPENPROJECT_URL (for the op-mcp extension in Claude Desktop, its "OpenProject '
    'address")'
)
NOT_FOUND_HINT = (
    "Resource not found. Check the ID, and that this account can see it. If "
    f"every call answers this way, check {_ADDRESS_SETTING}: it may hold a page's "
    "path after OpenProject's address."
)

_AUTH_PARAM = re.compile(r'([A-Za-z_][\w-]*)\s*=\s*(?:"((?:[^"\\]|\\.)*)"|([^\s,"]+))')
_MAX_SERVER_TEXT = 200  # characters of a server-supplied description to quote
# An error answer that is a web page (#422): by its content type, or by how
# it starts when a proxy sends it without one or as another type. A page may
# start with a byte order mark, whitespace, an XML declaration and comments
# before <!doctype html, <html, <head or <body (as in the WHATWG MIME
# Sniffing standard's HTML patterns). A comment can't run past its "-->",
# so the match stays linear on any body; only the start is looked at.
_HTML_TYPES = ("text/html", "application/xhtml+xml")
_HTML_START = re.compile(
    r"\ufeff?\s*(?:<\?xml[^>]*>\s*)?(?:<!--(?:(?!-->).)*-->\s*)*"
    r"<(?:!doctype\s+html|html|head|body)[\s>]",
    re.IGNORECASE | re.DOTALL,
)
_HTML_START_LOOKED_AT = 2048  # characters


def _quoted(text: str) -> str:
    """A server's text as an error quotes it (#422, decided on the issue):
    without surrounding whitespace, and at most _MAX_SERVER_TEXT characters,
    with "..." when it is cut."""
    text = text.strip()
    if len(text) > _MAX_SERVER_TEXT:
        return f"{text[:_MAX_SERVER_TEXT]}..."
    return text


def _error_text(text: str, headers: Mapping[str, str] | None) -> str:
    """What an error answer that isn't JSON says, as the error quotes it (#422,
    decided on the issue): a web page only as its content type, as _quoted
    gives it, never its body; any other text as _quoted gives it; nothing, or
    only whitespace, as "an empty answer"."""
    if not text.strip():
        return "an empty answer"
    content_type = (headers or {}).get("Content-Type", "")
    media_type = content_type.split(";")[0].strip().lower()
    if media_type in _HTML_TYPES or _HTML_START.match(text[:_HTML_START_LOOKED_AT]):
        # A page recognised by its start may come with any header value as
        # its content type: it is cut like other server text.
        named = _quoted(media_type) if media_type else "no content type"
        return f"a web page ({named}), not OpenProject's JSON error"
    return _quoted(text)


def _challenge_params(headers: Mapping[str, str] | None) -> dict[str, str]:
    """The auth-params of a response's WWW-Authenticate header(s).

    OpenProject's OAuth/OIDC answers carry RFC 6750 parameters there, e.g.
    ``Bearer realm="OpenProject API", scope="api_v3", error="insufficient_scope"``.
    The first value of each parameter wins; values are cut to a sane length.
    """
    if not headers:
        return {}
    getall = getattr(headers, "getall", None)
    values = getall("WWW-Authenticate", []) if getall else []
    if not values and headers.get("WWW-Authenticate"):
        values = [headers["WWW-Authenticate"]]
    params: dict[str, str] = {}
    for value in values:
        for name, quoted, token in _AUTH_PARAM.findall(value):
            text = quoted.replace('\\"', '"') if quoted else token
            params.setdefault(name.lower(), text.strip()[:_MAX_SERVER_TEXT])
    return params


def _auth_hint(
    status: int, error: Any, headers: Mapping[str, str] | None
) -> str | None:
    """The hint for a 401 or 403 when OpenProject said more than the status.

    - 403 ``insufficient_scope`` (an OAuth or OIDC token without the scope the
      API needs; OpenProject answers 403 with errorIdentifier Unauthenticated,
      not MissingPermission): names the scope OpenProject asks for.
    - 401 with an ``error_description`` (e.g. "The user account is locked",
      sent to Bearer logins): OpenProject's own reason, which is more specific
      than the generic hint.

    OpenProject's ``error_description``, when it sends one, is quoted in both.

    None means: use the generic hint for the status.
    """
    if status not in (401, 403):
        return None
    params = _challenge_params(headers)
    identifier = ""
    if isinstance(error, dict):
        identifier = str(error.get("errorIdentifier") or "").rsplit(":", 1)[-1]
    description = params.get("error_description")
    reason = f" OpenProject's reason: {description}" if description else ""
    if status == 403 and (
        params.get("error") == "insufficient_scope" or identifier == "Unauthenticated"
    ):
        scope = params.get("scope")
        lacks = f'the scope "{scope}"' if scope else "a scope"
        return (
            f"Access denied: the token lacks {lacks} that OpenProject requires "
            "for this request. This is a token scope error, not a missing "
            f"permission of the user.{reason}"
        )
    if status == 401 and description:
        return f"Authentication failed.{reason}"
    return None


def _without_query(url: str) -> str:
    """``url`` without its userinfo, query or fragment, to name it where its
    query must not show: ``https://u:pw@op/api/v3/x?filters=...`` ->
    ``https://op/api/v3/x``."""
    parts = urlsplit(url)
    netloc = parts.netloc.rpartition("@")[2]
    return urlunsplit(parts._replace(netloc=netloc, query="", fragment=""))


# How aiohttp's ClientPayloadError starts when its parser's feed_eof() raises
# as the connection closes (#452). For a body cut short (a content length or
# a chunked body the connection closed before), the cause is a
# ContentLengthError or a TransferEncodingError whose text is aiohttp's own
# (_NOT_ENOUGH_DATA). But aiohttp wraps whatever feed_eof() raises behind
# this prefix: its default C parser re-raises a malformed trailer's
# InvalidHeader there, which quotes the server's bytes. So the prefix alone
# says nothing; the cause decides.
_CUT_SHORT = "Response payload is not completed"
_NOT_ENOUGH_DATA = re.compile(
    r"Not enough data to satisfy (?:transfer length header"
    r"|content length header \(received \d+ of \d+ bytes\))\."
)
# A body aiohttp can't decode (#452): its ContentEncodingError for a
# Content-Encoding it decodes (gzip, deflate, br, zstd) whose bytes its
# decompressor refuses, or for a deflate stream cut short.
# aiohttp raises it while reading the body, wrapped in a ClientPayloadError
# with the same text, or as the connection closes, behind _CUT_SHORT. (Its
# texts for brotli or zstandard without their library come with the headers,
# as a ClientResponseError, which stays refused. So does the C parser's
# "deflate" for a deflate stream that ends with its content length or its
# last chunk, read with the headers; read later, the body's read waits for
# the request's timeout, as for a bad chunk-size line.)
_UNDECODABLE = re.compile(
    r"Can not decode content-encoding: (?:gzip|deflate|br|zstd)|deflate"
)
# The C parser's PayloadEncodingError as the connection closes after a body it
# couldn't decode: llhttp's fixed reason for the error its body callback
# returned, behind _CUT_SHORT (#452).
_BODY_CALLBACK_FAILED = re.compile(r"Span callback error in on_body")
# The causes whose text is aiohttp's or llhttp's own fixed wording, never the
# server's bytes, and the whole message each may have. Keyed by exact class:
# another HttpProcessingError, a subclass included, isn't one of them.
_OWN_WORDING: dict[type[HttpProcessingError], re.Pattern[str]] = {
    ContentLengthError: _NOT_ENOUGH_DATA,
    TransferEncodingError: _NOT_ENOUGH_DATA,
    ContentEncodingError: _UNDECODABLE,
    PayloadEncodingError: _BODY_CALLBACK_FAILED,
}


def _in_aiohttps_own_words(
    error: aiohttp.ClientPayloadError, cause: BaseException
) -> bool:
    """Whether ``error`` is aiohttp's for a body it couldn't read whose text
    is aiohttp's or llhttp's own fixed wording, quoting none of the server's
    bytes (#452): its cause is one of ``_OWN_WORDING``'s classes, its whole
    message that class's pattern, and the error's text either the cause's
    own (raised while reading the body) or the cause's behind
    ``_CUT_SHORT`` (raised as the connection closes, with the connection's
    error after it, if any). That is a body cut short (a
    ``ContentLengthError`` or a ``TransferEncodingError`` with
    ``_NOT_ENOUGH_DATA``), or one aiohttp can't decode (a
    ``ContentEncodingError`` with ``_UNDECODABLE``, or the C parser's
    ``PayloadEncodingError`` with ``_BODY_CALLBACK_FAILED``)."""
    if not isinstance(cause, HttpProcessingError):
        return False
    pattern = _OWN_WORDING.get(type(cause))
    if pattern is None:
        return False
    text = str(error)
    return pattern.fullmatch(str(cause.message)) is not None and (
        text == str(cause) or text.startswith(f"{_CUT_SHORT}: {cause!r}")
    )


# aiohttp's ValueError for a redirect it follows to OpenProject's own origin
# with credentials in the Location: it won't send them with the request's own
# Authorization header (#454). Matched whole: tests/test_client_http.py pins
# it, so a change in aiohttp's wording is noticed.
_CREDENTIALS_IN_REDIRECT = (
    "Cannot combine AUTHORIZATION header with AUTH argument or credentials "
    "encoded in URL"
)


def _refused(error: BaseException) -> bool:
    """Whether aiohttp's ``error`` quotes an answer's headers: an answer it
    can't parse (``ClientResponseError``), one cut off before the end of
    its headers, whose parsed part aiohttp's parser hands to
    ``ServerDisconnectedError`` as its message (#438), or a redirect it
    refuses to follow (``RedirectClientError``: a ``Location`` that isn't
    an HTTP URL, or isn't a valid URL), whose message quotes that
    ``Location`` whole, query included (#445). So does a body aiohttp's
    pure-Python parser refuses (#452): a bad chunk-size line raises its
    ``HttpProcessingError`` (``TransferEncodingError``), which isn't a
    ClientError, and a malformed trailer a ``ClientPayloadError`` caused by
    one; both quote the server's bytes. So does a malformed trailer under
    aiohttp's default C parser: its feed_eof() re-raises the trailer's
    ``InvalidHeader`` when the connection closes, which aiohttp wraps in a
    ``ClientPayloadError`` starting with ``_CUT_SHORT``. A
    ``ClientPayloadError`` whose text is aiohttp's or llhttp's own fixed
    wording (``_in_aiohttps_own_words``), or not caused by an
    ``HttpProcessingError``, quotes none and isn't refused: a body cut
    short (caused by a ``ContentLengthError`` or a
    ``TransferEncodingError`` whose text is "Not enough data to satisfy
    ..."), or one aiohttp can't decode (caused by a
    ``ContentEncodingError`` such as "Can not decode content-encoding:
    gzip", or by the C parser's ``PayloadEncodingError`` with llhttp's
    reason). Any other cause, or another text from one of these classes,
    is refused, whatever the message's prefix. A proxy's
    refusal of the CONNECT (``ClientHttpProxyError``, such as a 407 for
    wrong proxy credentials) is an answer aiohttp parsed: its message is
    only the status, the proxy's reason and the proxy's URL, never header
    bytes, and the error keeps them like other network errors, without the
    proxy's credentials."""
    if isinstance(error, HttpProcessingError):
        return True
    if isinstance(error, aiohttp.ClientPayloadError):
        cause = error.__cause__ or error.__context__
        return isinstance(cause, HttpProcessingError) and not _in_aiohttps_own_words(
            error, cause
        )
    if isinstance(error, aiohttp.ClientHttpProxyError):
        return False
    if isinstance(error, aiohttp.ServerDisconnectedError):
        return not isinstance(error.message, str)
    return isinstance(error, (aiohttp.ClientResponseError, aiohttp.RedirectClientError))


@dataclass
class _HTTPResponse:
    """A fully read HTTP response (status, headers, body)."""

    status: int
    headers: CIMultiDict[str]
    body: bytes

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")


class Transport:
    """Connection, request path and shared helpers of the OpenProject client."""

    def __init__(self, base_url: str, api_key: str, proxy: str | None = None):
        """
        Initialize the OpenProject client.

        Args:
            base_url: The base URL of the OpenProject instance
            api_key: API key for authentication
            proxy: Optional HTTP proxy URL
        """
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.proxy = proxy

        # Setup headers with Basic Auth
        self.headers = {
            "Authorization": f"Basic {self._encode_api_key()}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": f"OpenProject-MCP/{__version__}",
        }

        # One pooled HTTP session per client (and event loop), created on first
        # use; see _get_session. It has no default headers on purpose: auth is
        # passed per request, so the attachment redirect to external storage
        # goes out without credentials.
        self._session: aiohttp.ClientSession | None = None
        self._session_loop: asyncio.AbstractEventLoop | None = None

        # Never the userinfo of the URLs: a proxy's password (#282).
        logger.info(
            "OpenProject Client initialized for: %s", without_userinfo(self.base_url)
        )
        if self.proxy:
            logger.info("Using proxy: %s", without_userinfo(self.proxy))

    def _encode_api_key(self) -> str:
        """Encode API key for Basic Auth"""
        credentials = f"apikey:{self.api_key}"
        return base64.b64encode(credentials.encode()).decode()

    async def _request(
        self,
        method: str,
        endpoint: str,
        data: dict[str, Any] | None = None,
        *,
        read: bool | None = None,
    ) -> dict[str, Any]:
        """
        Execute an API request.

        Args:
            method: HTTP method (GET, POST, etc.)
            endpoint: API endpoint path
            data: Optional request body data
            read: Whether the request only reads (see _parse_json_response);
                None: only a GET does. A form read over POST passes True
                (_read_form).

        Returns:
            Dict: Response data from the API

        Raises:
            Exception: If the request fails
        """
        url = f"{self.base_url}/api/v3{endpoint}"

        logger.debug("API Request: %s %s", method, without_userinfo(url))
        if data:
            logger.debug(f"Request body: {json.dumps(data, indent=2)}")

        response = await self._send(method, url, headers=self.headers, json=data)
        logger.debug(f"Response status: {response.status}")
        return self._parse_json_response(response, method, url, read=read)

    async def _read_form(
        self, endpoint: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """POST ``payload`` to one of OpenProject's form endpoints
        (``.../form``) and return the form.

        A form is a dry run that saves nothing: OpenProject answers it with
        the payload it would store, the schema with the allowed values and
        the validation errors. So it is a read, though it goes over POST: an
        empty answer is an error naming OPENPROJECT_URL, as for a GET, and no
        error says the request may have changed something (#424, decided on
        the issue).
        """
        return await self._request("POST", endpoint, payload, read=True)

    def _parse_json_response(
        self,
        response: _HTTPResponse,
        method: str,
        url: str,
        *,
        read: bool | None = None,
    ) -> dict[str, Any]:
        """The JSON object a response holds.

        An error status (>= 400) raises its OpenProjectAPIError. Any other
        body must be a JSON object, as every answer of OpenProject's API is;
        one that isn't, such as an HTML sign-in or error page from an address
        that isn't OpenProject's API, raises UnreadableAnswer instead of
        reading as an empty result (#203). An empty body is ``{}`` for a write
        or a delete (a delete's 204 No Content), but UnreadableAnswer for a
        read: OpenProject answers every read with a resource, a collection
        or a form (#203, decided on the issue, comment 7463750055). A read is
        a GET, or (``read``) a form read over POST (#424). A create or an
        update that gets ``{}`` back is the tool's to report
        (tool_errors.require_created, #424; require_updated, #431).
        """
        reads = method.upper() == "GET" if read is None else read
        text = response.text
        if response.status >= 400:
            raise self._api_error(response.status, text, response.headers)
        if not text.strip():
            if reads:
                raise self._unreadable_answer(
                    response, method, url, empty=True, read=True
                )
            return {}
        try:
            response_json = json.loads(text)
        except json.JSONDecodeError:
            response_json = None
        if isinstance(response_json, dict):
            return response_json
        logger.debug("Answer that isn't a JSON object: %s...", text[:200])
        raise self._unreadable_answer(response, method, url, read=reads)

    @staticmethod
    def _unreadable_answer(
        response: _HTTPResponse,
        method: str,
        url: str,
        *,
        empty: bool = False,
        read: bool | None = None,
    ) -> UnreadableAnswer:
        """The error for a success answer that isn't a JSON object, or
        (``empty``) for a read's empty answer. A write may have been applied
        all the same, so it says to check first; a read (``read``, None: a
        GET) changed nothing."""
        content_type = _quoted(response.headers.get("Content-Type", "").split(";")[0])
        kind = f"HTTP {response.status}, {content_type or 'no content type'}"
        # The address it went to, without a query (filters) or credentials.
        where = without_userinfo(urlunsplit(urlsplit(url)._replace(query="")))
        what = (
            "is empty, where OpenProject answers with JSON"
            if empty
            else "isn't OpenProject's JSON, as from a sign-in or error page"
        )
        message = (
            f"The answer to {method} {where} ({kind}) {what}. Check "
            f"{_ADDRESS_SETTING}: it should be OpenProject's address, such as "
            "https://openproject.example.com."
        )
        if not (method.upper() == "GET" if read is None else read):
            message += (
                " OpenProject may have applied the change all the same: check "
                "before retrying."
            )
        return UnreadableAnswer(message)

    def _api_error(
        self,
        status: int,
        response_text: str,
        headers: Mapping[str, str] | None = None,
    ) -> OpenProjectAPIError:
        """The typed error for an error response: readable message plus the
        error objects (identifier, attribute) OpenProject sent."""
        return OpenProjectAPIError(
            status,
            self._format_error_message(status, response_text, headers),
            error_details(response_text),
        )

    async def _get_session(self) -> aiohttp.ClientSession:
        """The client's pooled HTTP session, created on first use.

        Requests reuse its connections (no new TCP/TLS handshake per call). A
        session belongs to the event loop it was created in, so a client used
        from a different loop (e.g. in separate test runs) gets a new one.
        """
        loop = asyncio.get_running_loop()
        if (
            self._session is None
            or self._session.closed
            or self._session_loop is not loop
        ):
            self._session = aiohttp.ClientSession(
                connector=aiohttp.TCPConnector(ssl=ssl.create_default_context()),
                timeout=aiohttp.ClientTimeout(total=DEFAULT_TIMEOUT),
            )
            self._session_loop = loop
        return self._session

    async def aclose(self) -> None:
        """Close the pooled HTTP session (the client stays usable: a new one is
        created on the next request)."""
        session, self._session = self._session, None
        if session is not None and not session.closed:
            try:
                same_loop = self._session_loop is asyncio.get_running_loop()
            except RuntimeError:
                same_loop = False
            if same_loop:
                await session.close()
        self._session_loop = None

    async def __aenter__(self) -> Transport:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    async def _send(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        allow_redirects: bool = True,
        # Handed to aiohttp as this request's ClientTimeout (the session's
        # otherwise), not a deadline this coroutine keeps itself.
        timeout: float | None = None,  # noqa: ASYNC109
        shown_url: str | None = None,
        refused_url: str | None = None,
        **body: Any,
    ) -> _HTTPResponse:
        """The single HTTP path: every request of the client goes through here.

        Args:
            method: HTTP method
            url: Absolute URL
            headers: Request headers (None sends none, e.g. to external storage)
            allow_redirects: Whether aiohttp follows redirects
            timeout: Seconds for this request (default DEFAULT_TIMEOUT)
            shown_url: How a network error names the URL, for one that must
                not be shown whole, such as a presigned storage URL; the
                error then gives only the kind of failure, since aiohttp's
                message may quote the whole URL, and doesn't chain aiohttp's
                exception, which may hold it too
            refused_url: How the error names the URL when aiohttp refuses the
                answer (default: the URL without its userinfo or query).
                aiohttp refuses an answer it can't parse
                (``ClientResponseError``), such as one with a NUL or a bare
                CR or LF in a header, one cut off before the end of its
                headers (``ServerDisconnectedError`` holding the part it
                parsed), or a redirect it won't follow, to a Location that
                isn't an HTTP URL or isn't a valid URL
                (``RedirectClientError``), and its message quotes the
                headers, which may hold a Set-Cookie or a Location with a
                presigned signature or a token in its query (#438, #445).
                So does a body aiohttp's parser refuses, whose message
                quotes the server's bytes: with the pure-Python parser, a
                bad chunk-size line (``HttpProcessingError``, which isn't a
                ClientError) or a malformed trailer (``ClientPayloadError``
                caused by one); with the default C parser, a malformed
                trailer it re-raises as the connection closes (the same,
                behind "Response payload is not completed"). Only a body cut
                short, or one aiohttp can't decode for its Content-Encoding,
                keeps aiohttp's reason: their texts are aiohttp's or
                llhttp's own fixed wording, never the server's bytes (#452).
                A redirect aiohttp follows to a host the resolver's IDNA
                codec refuses (an empty label, or one over 63 characters)
                fails the same way (``UnicodeEncodeError``, which isn't a
                ClientError). On every request, the error then gives only the kind of
                failure, the log only that kind, and aiohttp's exception isn't
                chained, as with shown_url; other network errors, a plain
                disconnect and a proxy's refusal of the CONNECT included, keep
                the whole URL and aiohttp's reason (a proxy's refusal isn't
                chained: aiohttp's exception quotes the proxy's credentials).
                A redirect aiohttp follows to OpenProject's own origin with
                credentials in its Location (a ``ValueError``, #454) is named
                the same way, with a reason op-mcp gives.
                shown_url, when given, comes first
            **body: ``json=...`` or ``data=...`` passed to aiohttp

        Returns:
            The fully read response (status, headers, body). A redirect that
            isn't followed here (``allow_redirects=False``) comes back without
            its body, which is never read: the caller that follows it needs
            only its status and headers, as aiohttp does when it follows one

        Raises:
            TransportError: no response ("Network error accessing <url>: ..."),
                including timeouts; <url> without its userinfo, or shown_url
                (for an answer aiohttp refuses, in its headers or in its
                body, or one cut off in its headers, or a followed redirect
                to a host the IDNA codec refuses or to OpenProject's own
                origin with credentials, refused_url or <url> without its
                userinfo or query; a body cut short or that aiohttp can't
                decode keeps <url> and aiohttp's reason)
            UnicodeEncodeError: with ``allow_redirects=False``, a host the
                IDNA codec refuses; the caller names that redirect itself
        """
        session = await self._get_session()
        params: dict[str, Any] = {
            "method": method,
            "url": url,
            "allow_redirects": allow_redirects,
            **body,
        }
        if headers is not None:
            params["headers"] = headers
        if self.proxy:
            params["proxy"] = self.proxy
        if timeout is not None:
            params["timeout"] = aiohttp.ClientTimeout(total=timeout)
        try:
            async with session.request(**params) as response:
                unread = not allow_redirects and response.status in REDIRECT_STATUSES
                return _HTTPResponse(
                    response.status,
                    CIMultiDict(response.headers),
                    b"" if unread else await response.read(),
                )
        except UnicodeEncodeError as e:
            # A redirect aiohttp followed to a host the resolver's IDNA codec
            # refuses (an empty label, or one over 63 characters) fails in
            # getaddrinfo, which aiohttp doesn't turn into a ClientError: a
            # redirect op-mcp can't follow, named like one aiohttp refuses.
            # Any other UnicodeEncodeError (a body's) is op-mcp's own, and a
            # caller that follows its own redirects (download_attachment)
            # names this one itself.
            if not allow_redirects or e.encoding != "idna":
                raise
            named = shown_url or refused_url or _without_query(url)
            logger.error(f"Network error: {type(e).__name__}")
            raise TransportError(
                f"Network error accessing {named}: {type(e).__name__}"
            ) from None
        except (TimeoutError, aiohttp.ClientError, HttpProcessingError) as e:
            shown = shown_url
            if shown is None and _refused(e):
                # aiohttp's message quotes the answer's headers, or its body's
                # bytes, on any request (#445, #452): the error names the URL
                # without its query, as it names one it must not show whole.
                shown = refused_url or _without_query(url)
            # A timeout has no message; aiohttp's may quote the URL, or the
            # headers of an answer it refuses.
            if shown is None:
                reason = without_userinfo_in(str(e) or type(e).__name__)
            else:
                reason = type(e).__name__
            logger.error(f"Network error: {reason}")
            where = without_userinfo(url) if shown is None else shown
            error = TransportError(f"Network error accessing {where}: {reason}")
            if shown is None and not isinstance(e, aiohttp.ClientHttpProxyError):
                raise error from e
            # aiohttp's exception may hold the whole URL or the headers (its
            # message, its request_info), or a proxy's credentials (a proxy's
            # refusal quotes the proxy's URL whole, #282): it isn't chained,
            # since a traceback, or a tracing span that records the tool's
            # exception, would show it.
            raise error from None
        except ValueError as e:
            # A redirect aiohttp followed to OpenProject's own origin, whose
            # Location carries credentials: aiohttp keeps the request's
            # Authorization header there and won't send the Location's
            # credentials with it (#454). A redirect op-mcp won't follow,
            # named like one aiohttp refuses, with op-mcp's own reason. Any
            # other ValueError, and this one for a URL op-mcp itself gave
            # credentials (settings refuse them in OPENPROJECT_URL), is
            # op-mcp's own. This clause comes after ClientError's: aiohttp's
            # InvalidURL errors are ValueErrors too.
            if (
                not allow_redirects
                or str(e) != _CREDENTIALS_IN_REDIRECT
                or "@" in urlsplit(url).netloc
            ):
                raise
            named = shown_url or refused_url or _without_query(url)
            logger.error("Network error: redirect to an address with credentials")
            raise TransportError(
                f"Network error accessing {named}: the server redirected to an "
                "address with credentials, which op-mcp won't follow"
            ) from None

    @staticmethod
    def _describe_api_error(error: dict[str, Any]) -> str:
        """One line for an OpenProject error object: message, identifier, attribute."""
        message = error.get("message") or "Unknown error"
        identifier = str(error.get("errorIdentifier") or "").rsplit(":", 1)[-1]
        details = (error.get("_embedded") or {}).get("details") or {}
        extras = []
        if identifier:
            extras.append(identifier)
        if details.get("attribute"):
            extras.append(f"attribute: {details['attribute']}")
        return f"{message} [{', '.join(extras)}]" if extras else message

    def _format_error_message(
        self,
        status: int,
        response_text: str,
        headers: Mapping[str, str] | None = None,
    ) -> str:
        """Format error message based on HTTP status code.

        OpenProject returns errors as JSON (``message``, ``errorIdentifier``,
        ``_embedded.details.attribute``; validation failures with several
        problems use ``MultipleErrors`` with ``_embedded.errors``). Those are
        turned into readable lines that keep the server's messages verbatim
        together with the error identifier and attribute, so callers can still
        match on them (e.g. ``PropertyIsReadOnly`` / ``percentageDone``).
        No other answer is quoted whole (#422): JSON that isn't OpenProject's
        error (a proxy's ``{"error": ...}``, an array, a storage's JSON) is
        quoted as text, at most _MAX_SERVER_TEXT characters (see _quoted). Of
        a body that isn't JSON, such as a proxy's error page, a web page
        gives only its content type, itself at most _MAX_SERVER_TEXT
        characters, other text at most _MAX_SERVER_TEXT characters, and no
        body "an empty answer" (see _error_text).

        A hint for the status follows. For 401 and 403 it depends on what
        OpenProject said: see _auth_hint.
        """
        try:
            error = json.loads(response_text) if response_text else None
        except json.JSONDecodeError, TypeError:
            error = None

        if isinstance(error, dict) and (
            error.get("_type") == "Error" or "errorIdentifier" in error
        ):
            sub_errors = (error.get("_embedded") or {}).get("errors") or []
            if sub_errors:
                base_msg = f"API Error {status}: {error.get('message', '')}".rstrip()
                for sub in sub_errors:
                    if isinstance(sub, dict):
                        base_msg += f"\n  - {self._describe_api_error(sub)}"
            else:
                base_msg = f"API Error {status}: {self._describe_api_error(error)}"
        elif error is None:
            base_msg = (
                f"API Error {status}: {_error_text(response_text or '', headers)}"
            )
        else:
            base_msg = f"API Error {status}: {_quoted(response_text)}"

        auth_hint = _auth_hint(status, error, headers)
        if auth_hint:
            return f"{base_msg}\n\n{auth_hint}"

        error_hints = {
            401: AUTHENTICATION_FAILED_HINT,
            403: MISSING_PERMISSION_HINT,
            404: NOT_FOUND_HINT,
            407: "Proxy authentication required.",
            409: "Conflict: the resource was changed by someone else in the "
            "meantime (stale lockVersion). Re-read it and retry.",
            422: "Validation failed: OpenProject rejected one or more values "
            "(see the messages above).",
            500: "Internal server error. Please try again later.",
            502: "Bad gateway. The server or proxy is not responding correctly.",
            503: "Service unavailable. The server might be under maintenance.",
        }

        if status in error_hints:
            base_msg += f"\n\n{error_hints[status]}"

        return base_msg

    async def get_api_spec(self) -> dict[str, Any]:
        """
        The server's OpenAPI description (``/api/v3/spec.json``).

        Lists every endpoint this OpenProject offers; used for capability
        detection (openproject_mcp/compat.py), since ``coreVersion`` is admin-only.
        """
        return await self._request("GET", "/spec.json")

    async def test_connection(self) -> dict[str, Any]:
        """Test the API connection and authentication"""
        logger.info("Testing API connection...")
        return await self._request("GET", "")

    async def _patch_with_lock(
        self,
        endpoint: str,
        read_current: Callable[[], Awaitable[Mapping[str, Any]]],
        payload: Mapping[str, Any],
        current: Mapping[str, Any] | None = None,
        retries: int = 1,
    ) -> dict[str, Any]:
        """
        PATCH a resource with OpenProject's optimistic locking.

        Reads the current resource and sends its ``lockVersion`` along with the
        changes, but only if the resource has one (on OpenProject 17 only work
        packages do). A failed read raises; it is never papered over with a
        guessed lock version. On 409 Conflict (someone changed the resource
        since it was read) the resource is re-read and the PATCH retried, at
        most ``retries`` times. The retry only re-sends the fields being
        changed, so unrelated fields edited by the other party are kept.

        Args:
            endpoint: Resource path, e.g. ``/work_packages/42``
            read_current: Coroutine factory returning the current resource
            payload: Fields to change (without lockVersion)
            current: The resource as already read by the caller, if any
            retries: Retries after a 409 conflict

        Returns:
            Dict: The updated resource
        """
        attempt = 0
        while True:
            if current is None:
                current = await read_current()
            body = dict(payload)
            if "lockVersion" in current:
                body["lockVersion"] = current["lockVersion"]
            try:
                return await self._request("PATCH", endpoint, body)
            except Conflict:
                if attempt >= retries:
                    raise
                attempt += 1
                logger.info("409 conflict on %s; re-reading and retrying", endpoint)
                current = None

    async def _get_all_pages(
        self, endpoint: str, max_items: int = 1000, page_size: int = 100
    ) -> dict[str, Any]:
        """
        GET every page of a collection endpoint and merge the elements.

        OpenProject collections are paginated (20 per page by default) and the
        ``offset`` query parameter is a 1-based page number.

        Args:
            endpoint: Collection path, optionally with a query string
            max_items: Safety cap on the number of elements fetched
            page_size: Elements requested per page

        Returns:
            Dict shaped like a collection response: ``_embedded.elements`` holds
            the fetched elements, ``total`` the size of the whole collection as
            reported by the API, and ``count`` the number fetched. ``count`` is
            lower than ``total`` only when ``max_items`` was reached.
        """
        separator = "&" if "?" in endpoint else "?"
        elements: list[dict[str, Any]] = []
        seen_ids: set[Any] = set()
        total: int | None = None
        page = 1

        while True:
            result = await self._request(
                "GET", f"{endpoint}{separator}offset={page}&pageSize={page_size}"
            )
            batch = (result.get("_embedded") or {}).get("elements") or []
            if total is None:
                total = result.get("total", len(batch))

            new = [
                e for e in batch if e.get("id") is None or e.get("id") not in seen_ids
            ]
            seen_ids.update(e.get("id") for e in new if e.get("id") is not None)
            elements.extend(new)

            # Stop on an empty page, a page with nothing new (the server ignored
            # the offset), or once the collection or the safety cap is reached.
            if not new or len(elements) >= min(total, max_items):
                break
            page += 1

        elements = elements[:max_items]
        return {
            "_embedded": {"elements": elements},
            "total": max(total or 0, len(elements)),
            "count": len(elements),
        }

    async def get_by_href(self, href: str) -> dict[str, Any]:
        """
        GET a resource by the href found in an API response's ``_links``.

        Args:
            href: Link such as ``/api/v3/projects/5/available_assignees``

        Returns:
            Dict: API response
        """
        parsed = urlparse(href)
        path, query = parsed.path, parsed.query
        marker = "/api/v3"
        if marker in path:
            path = path.split(marker, 1)[1]
        if not path.startswith("/"):
            raise ValueError(f"Unexpected API link: {href}")
        return await self._request("GET", path + (f"?{query}" if query else ""))
