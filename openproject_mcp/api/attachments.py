"""Attachments (list, metadata, download, upload, delete) of work packages
and wiki pages, and the wiki page they are on. Part of OpenProjectClient
(issue #35; wiki pages #539)."""

import json
import logging
from time import monotonic
from typing import Any, cast
from urllib.parse import urljoin, urlsplit, urlunsplit

import aiohttp

from openproject_mcp.api.errors import (
    OpenProjectAPIError,
    TransportError,
    UnreadableAnswer,
)
from openproject_mcp.api.transport import (
    ATTACHMENT_TIMEOUT,
    REDIRECT_STATUSES,
    Transport,
    _quoted,
    normalize_collection,
    without_userinfo,
)
from openproject_mcp.api.types import (
    Attachment,
    AttachmentContent,
    Collection,
    WikiPage,
)

logger = logging.getLogger(__name__)

_MAX_REDIRECTS = 10  # as many as aiohttp follows by default
_HTML = ("text/html", "application/xhtml+xml")
_DEFAULT_PORTS = {"http": 80, "https": 443}


def _media_type(content_type: str | None) -> str:
    """``text/html; charset=utf-8`` -> ``text/html``."""
    return (content_type or "").split(";")[0].strip().lower()


def _origin(url: str) -> tuple[str, str, int] | None:
    """A URL's scheme, host and port (the default port when none is given);
    None for a URL without a scheme or host, or with an invalid port."""
    parts = urlsplit(url)
    try:
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if not scheme or not parts.hostname:
        return None
    return scheme, parts.hostname, port or _DEFAULT_PORTS.get(scheme, 0)


def _shown_origin(url: str) -> str:
    """A URL's scheme and host (with its port), to name it in an error: never
    its path, its query (a presigned URL's signature) or its credentials. The
    host comes from a Location header, so it is quoted like other server text
    (#422): "?" for each space or character that can't be printed, and at
    most _MAX_SERVER_TEXT characters, with "..." when it is cut."""
    parts = urlsplit(url)
    shown = without_userinfo(urlunsplit((parts.scheme, parts.netloc, "", "", "")))
    printable = "".join(
        c if c.isprintable() and not c.isspace() else "?" for c in shown or ""
    )
    return _quoted(printable)


class AttachmentsGateway(Transport):
    """Attachments of work packages and wiki pages (list, metadata, download,
    upload, delete), and a wiki page with its attachments."""

    async def list_work_package_attachments(
        self, work_package_id: int
    ) -> Collection[Attachment]:
        """
        List attachments of a work package.

        Args:
            work_package_id: The work package ID

        Returns:
            The collection of the work package's attachments (OpenProject
            doesn't page it)
        """
        result = await self._request(
            "GET", f"/work_packages/{work_package_id}/attachments"
        )
        return cast(Collection[Attachment], normalize_collection(result))

    async def get_wiki_page(self, wiki_page_id: int) -> WikiPage:
        """
        Read a wiki page: its title, its project and all its attachments,
        embedded (OpenProject 15-18). A page the API key's user can't see,
        one in a project they aren't a member of, answers 404 (#571).

        Args:
            wiki_page_id: The wiki page ID

        Returns:
            The wiki page
        """
        return cast(WikiPage, await self._request("GET", f"/wiki_pages/{wiki_page_id}"))

    async def get_attachment(self, attachment_id: int) -> Attachment:
        """
        Retrieve a single attachment's metadata.

        Args:
            attachment_id: The attachment ID

        Returns:
            The attachment's metadata
        """
        return cast(
            Attachment, await self._request("GET", f"/attachments/{attachment_id}")
        )

    async def download_attachment(self, attachment_id: int) -> AttachmentContent:
        """
        Download an attachment's binary content.

        The ``/attachments/{id}/content`` endpoint may answer with a redirect
        to where the file is stored (an external object storage, for example).
        The redirects are followed one by one: a relative ``Location`` is
        resolved against the URL that answered with it, and the API key
        (``Authorization``) goes only to a target on OpenProject's own origin,
        the same scheme, host and port as OPENPROJECT_URL, never to another,
        nor to any hop after one that left it, even one back on OpenProject's
        origin (#421, decided on the issue). A redirect that ends on a web
        page where the attachment isn't one, such as a storage's sign-in page,
        raises UnreadableAnswer naming only that address's scheme and host,
        whatever the page's status. Any other error status after the chain
        left OpenProject's origin, such as a storage's XML 403, keeps the
        error class of its status, but its message names only that scheme and
        host: no body, and none of OpenProject's hints. A network
        error on a redirect ("Connection failed") and a Location op-mcp can't
        follow ("Internal error"), such as one whose host can't be encoded
        for a lookup, name only a scheme and host too, and so does an
        answer aiohttp refuses, OpenProject's first one included, such as a
        redirect whose Location holds a NUL or a bare CR, or one cut off
        before the end of its headers (#438), or a file aiohttp's parser
        refuses, with a malformed trailer, or with the pure-Python parser a
        bad chunk-size line (#452). A file cut short, or one aiohttp can't
        decode for its Content-Encoding, keeps aiohttp's reason, whose text
        is its own, on OpenProject's first answer, and names only a scheme
        and host on a redirect, as any network error there. The
        request to OpenProject has ATTACHMENT_TIMEOUT, and the redirects after
        it share another, as when aiohttp followed them; a redirect's body is
        never read.

        Args:
            attachment_id: The attachment ID

        Returns:
            The file's bytes, and the file name and content type of its
            metadata.
        """
        # Fetch metadata first to learn the file name and content type.
        meta = await self.get_attachment(attachment_id)
        file_name = meta.get("fileName", f"attachment-{attachment_id}")
        content_type = meta.get("contentType", "application/octet-stream")

        url = f"{self.base_url}/api/v3/attachments/{attachment_id}/content"
        response = await self._send(
            "GET",
            url,
            headers=self.headers,
            allow_redirects=False,
            timeout=ATTACHMENT_TIMEOUT,
            # An answer aiohttp refuses, such as a redirect whose Location
            # holds a NUL, or one cut off in its headers, would be quoted
            # with that Location (#438); a file it refuses, with its bytes
            # (#452).
            refused_url=_shown_origin(url),
        )
        redirects = 0
        deadline: float | None = None
        # Whether every hop so far stayed on OpenProject's origin: once one
        # leaves it, no later hop gets the API key, not even one that comes
        # back (as aiohttp, requests and the Fetch standard do).
        keyed = True
        while response.status in REDIRECT_STATUSES:
            location = response.headers.get("Location")
            if not location:
                raise OpenProjectAPIError(
                    response.status,
                    "Attachment content redirect is missing a Location header",
                )
            if redirects == _MAX_REDIRECTS:
                raise TransportError(
                    f"Too many redirects downloading attachment #{attachment_id}: "
                    f"more than {_MAX_REDIRECTS}, the last from "
                    f"{_shown_origin(url)}."
                )
            redirects += 1
            sender, status = url, response.status
            url = self._redirect_target(attachment_id, url, location, status)
            keyed = keyed and self._same_origin(url)
            # One time budget for all the redirects: each hop gets what is
            # left of it (aiohttp would take a timeout of 0 or less as none).
            if deadline is None:
                deadline = monotonic() + ATTACHMENT_TIMEOUT
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TransportError(
                    f"Timed out downloading attachment #{attachment_id}: its "
                    f"redirects took more than {ATTACHMENT_TIMEOUT} s, the last "
                    f"to {_shown_origin(url)}."
                )
            try:
                response = await self._send(
                    "GET",
                    url,
                    headers=self.headers if keyed else None,
                    allow_redirects=False,
                    timeout=remaining,
                    shown_url=_shown_origin(url),
                )
            except UnicodeError:
                # A host the resolver's IDNA codec refuses (an empty label, or
                # one over 63 characters) fails in getaddrinfo, which aiohttp
                # doesn't turn into a ClientError. A hop sends no body, and
                # only headers already sent, so it can only be the host.
                raise self._unfollowable(attachment_id, sender, status) from None
        # The page check comes first: a storage's sign-in or error page often
        # has an error status, which isn't OpenProject's (#421, as proposed).
        answered = _media_type(response.headers.get("Content-Type"))
        if redirects and answered in _HTML and _media_type(content_type) not in _HTML:
            raise self._page_for_a_file(attachment_id, url, response.status, answered)
        if response.status >= 400:
            if not keyed:
                raise self._error_off_origin(attachment_id, url, response.status)
            raise self._api_error(response.status, response.text, response.headers)

        return AttachmentContent(
            content=response.body,
            file_name=file_name,
            content_type=content_type,
        )

    def _redirect_target(
        self, attachment_id: int, url: str, location: str, status: int
    ) -> str:
        """Where a redirect from ``url`` leads: its ``Location`` resolved
        against ``url``. A Location that isn't a valid URL (an invalid IPv6
        host, say), or that puts credentials in a URL on OpenProject's
        origin, where the API key goes until a redirect leaves it (refused
        on every hop), raises UnreadableAnswer
        naming only the scheme and host that sent it, never the Location
        (it may hold a presigned signature)."""
        try:
            target = urljoin(url, location)
            with_credentials = "@" in urlsplit(target).netloc
        except ValueError:
            target, with_credentials = None, False
        if target is None or (with_credentials and self._same_origin(target)):
            raise self._unfollowable(attachment_id, url, status) from None
        return target

    @staticmethod
    def _unfollowable(attachment_id: int, url: str, status: int) -> UnreadableAnswer:
        """The error for a redirect from ``url`` to an address op-mcp can't
        follow. It names only the scheme and host that sent the redirect,
        never the Location (it may hold a presigned signature)."""
        return UnreadableAnswer(
            f"The download of attachment #{attachment_id} was redirected "
            f"by {_shown_origin(url)} (HTTP {status}) to an address op-mcp "
            "can't follow: not a valid URL, or one with credentials on "
            "OpenProject's own address."
        )

    def _same_origin(self, url: str) -> bool:
        """Whether ``url`` has OpenProject's origin: the scheme, host and port
        of OPENPROJECT_URL."""
        origin = _origin(url)
        return origin is not None and origin == _origin(self.base_url)

    @staticmethod
    def _page_for_a_file(
        attachment_id: int, url: str, status: int, answered: str
    ) -> UnreadableAnswer:
        """The error for a download whose redirect ended on a web page, such as
        a file storage's sign-in or error page (#421). OPENPROJECT_URL is right
        here: OpenProject answered, and sent the download on. The message names
        only the scheme and host that answered, never the page or the
        redirect's path and query (a presigned URL's signature)."""
        where = _shown_origin(url)
        return UnreadableAnswer(
            f"The download of attachment #{attachment_id} was redirected to "
            f"{where}, which answered with a web page (HTTP {status}, {answered}), "
            "such as a sign-in or error page, instead of the file. OpenProject's "
            "address isn't the cause: OpenProject answered and sent the download "
            f"there, to where it stores the file. Check that {where} can be "
            "reached from the machine op-mcp runs on without signing in."
        )

    @staticmethod
    def _error_off_origin(
        attachment_id: int, url: str, status: int
    ) -> OpenProjectAPIError:
        """The error for a download whose redirects left OpenProject's origin
        and ended on an error status that isn't a web page, such as a file
        storage's XML 403 for an expired presigned URL (#421, decided on the
        issue). It keeps the error class of its status, as OpenProject's
        would. Its message names only the scheme and host that answered: not
        the body, which isn't OpenProject's, nor the redirect's path and
        query (a presigned URL's signature), nor OpenProject's hints about
        the API key, permissions or OPENPROJECT_URL, since no API key went
        there."""
        return OpenProjectAPIError(
            status,
            f"The download of attachment #{attachment_id} was redirected to "
            f"{_shown_origin(url)}, which answered with HTTP {status} instead "
            "of the file.",
        )

    async def upload_attachment(
        self,
        work_package_id: int,
        file_content: bytes,
        file_name: str,
        description: str | None = None,
        content_type: str | None = None,
    ) -> Attachment:
        """
        Upload a file as an attachment to a work package (multipart/form-data).

        Args:
            work_package_id: The work package ID
            file_content: Raw bytes of the file
            file_name: File name to store in OpenProject
            description: Optional attachment description
            content_type: Optional MIME type of the file

        Returns:
            The created attachment, as OpenProject returned it
        """
        return await self._upload(
            f"{self.base_url}/api/v3/work_packages/{work_package_id}/attachments",
            file_content,
            file_name,
            description,
            content_type,
        )

    async def upload_wiki_page_attachment(
        self,
        wiki_page_id: int,
        file_content: bytes,
        file_name: str,
        description: str | None = None,
        content_type: str | None = None,
    ) -> Attachment:
        """
        Upload a file as an attachment to a wiki page: the same multipart
        upload as a work package's, on OpenProject 15-18 (17's and 18's
        ``/attachments/prepare`` isn't needed; #571).

        Args:
            wiki_page_id: The wiki page ID
            file_content: Raw bytes of the file
            file_name: File name to store in OpenProject
            description: Optional attachment description
            content_type: Optional MIME type of the file

        Returns:
            The created attachment, as OpenProject returned it
        """
        return await self._upload(
            f"{self.base_url}/api/v3/wiki_pages/{wiki_page_id}/attachments",
            file_content,
            file_name,
            description,
            content_type,
        )

    async def _upload(
        self,
        url: str,
        file_content: bytes,
        file_name: str,
        description: str | None,
        content_type: str | None,
    ) -> Attachment:
        """POST a file to an attachments collection ``url`` as
        multipart/form-data: a ``metadata`` part and a ``file`` part."""
        metadata: dict[str, Any] = {"fileName": file_name}
        if description:
            metadata["description"] = {"raw": description}

        form = aiohttp.FormData()
        form.add_field(
            "metadata", json.dumps(metadata), content_type="application/json"
        )
        form.add_field(
            "file",
            file_content,
            filename=file_name,
            content_type=content_type or "application/octet-stream",
        )

        # For multipart we must NOT send the JSON Content-Type header; aiohttp sets
        # the multipart boundary itself. Keep auth/accept/user-agent only.
        headers = {
            "Authorization": self.headers["Authorization"],
            "Accept": "application/json",
            "User-Agent": self.headers["User-Agent"],
        }

        response = await self._send(
            "POST", url, headers=headers, data=form, timeout=ATTACHMENT_TIMEOUT
        )
        return cast(Attachment, self._parse_json_response(response, "POST", url))

    async def delete_attachment(self, attachment_id: int) -> bool:
        """
        Delete an attachment.

        Args:
            attachment_id: The attachment ID

        Returns:
            bool: True if successful
        """
        await self._request("DELETE", f"/attachments/{attachment_id}")
        return True
