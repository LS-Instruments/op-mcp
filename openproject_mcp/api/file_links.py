"""The files of a file storage (Nextcloud, OneDrive, SharePoint) linked to a
work package, and the storages. Part of OpenProjectClient (issue #35)."""

from typing import cast
from urllib.parse import urlsplit

from openproject_mcp.api.transport import Transport
from openproject_mcp.api.types import Collection, FileLink, Storage

# How long a call may take that only adds to an answer op-mcp already has:
# how the sign-in to a storage stands, a file's address. OpenProject asks the
# storage for them, and gives up on it after 10 seconds at most.
EXTRA_TIMEOUT = 10.0

# The largest page OpenProject gives unless its administrator set another.
MOST_FILES = 1000

# How OpenProject 15-18 forward to a linked file. A proxy or a sign-in page in
# front of OpenProject redirects with another status.
_FORWARDS = 303


def _web_address(location: str | None) -> str | None:
    """``location`` when it is a web address to hand to a person or another
    connector: http or https, with a host, without credentials, on one line;
    else None."""
    if not location or not location.isprintable() or " " in location:
        return None
    try:
        parts = urlsplit(location)
        host = parts.hostname
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not host or "@" in parts.netloc:
        return None
    return location


class FileLinksGateway(Transport):
    """The files linked to a work package (#707)."""

    async def list_file_links(self, work_package_id: int) -> Collection[FileLink]:
        """All the files linked to a work package: GET
        /work_packages/{id}/file_links (15-18), in one request unless there
        are more than ``MOST_FILES`` or the server allows only smaller pages.
        ``count`` is lower than ``total`` when some couldn't be read.

        Never a page of them: OpenProject 15 and 16 ignore the page number and
        send the first page again, no version sorts the files, and each asks
        every storage about all of them first, whatever the page. Without the
        permission to view file links the collection is empty, not refused."""
        result = await self._get_all_pages(
            f"/work_packages/{work_package_id}/file_links",
            max_items=MOST_FILES,
            page_size=MOST_FILES,
        )
        return cast(Collection[FileLink], result)

    async def count_file_links(self, work_package_id: int) -> int:
        """How many files are linked to a work package. With a page size of 0
        OpenProject asks no storage and sends no file, only the total."""
        result = await self._request(
            "GET", f"/work_packages/{work_package_id}/file_links?pageSize=0"
        )
        return int(result.get("total") or 0)

    async def get_storage(self, storage_id: int) -> Storage:
        """A file storage, with its kind and how the sign-in of the API key's
        user stands: GET /storages/{id} (15-18). OpenProject asks the storage
        for the latter."""
        return cast(Storage, await self._request("GET", f"/storages/{storage_id}"))

    async def get_file_link_address(self, file_link_id: int) -> str | None:
        """A linked file's own address in its storage, from where OpenProject
        forwards to: GET /file_links/{id}/open (15-18). None when the answer
        forwards to no web address.

        The redirect is read, never followed: nothing is sent to the storage,
        the API key least of all."""
        url = f"{self.base_url}/api/v3/file_links/{file_link_id}/open"
        response = await self._send(
            "GET",
            url,
            headers=self.headers,
            allow_redirects=False,
            timeout=EXTRA_TIMEOUT,
        )
        if response.status >= 400:
            raise self._api_error(response.status, response.text, response.headers)
        if response.status != _FORWARDS:
            return None
        return _web_address(response.headers.get("Location"))
