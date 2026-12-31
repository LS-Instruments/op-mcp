"""What op-mcp adds to the list of files linked to a work package (#707): why
the state of some is unknown, and each file's own address in its storage.

Both take a request per storage or file, which OpenProject may answer only
after asking the storage. They only add to a list op-mcp already has, so a
failure costs that one fact, never the call, and all of them together get
``EXTRAS_SECONDS``.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from openproject_mcp.api.errors import OpenProjectError
from openproject_mcp.api.types import Collection, FileLink, Storage
from openproject_mcp.services.links import id_of_href

logger = logging.getLogger(__name__)

AT_ONCE = 5  # requests at the same time
EXTRAS_SECONDS = 10.0  # for all the storages, then for all the addresses

# The ends of OpenProject's URNs (15-18): a file's state, a storage's kind.
_VIEW_ALLOWED = "ViewAllowed"
_VIEW_NOT_ALLOWED = "ViewNotAllowed"
_FILE_NOT_FOUND = "NotFound"
_KNOWN_STATES = (_VIEW_ALLOWED, _VIEW_NOT_ALLOWED, _FILE_NOT_FOUND)
_NEXTCLOUD = "Nextcloud"


def _urn_end(links: Mapping[str, Any] | None, name: str) -> str:
    href = ((links or {}).get(name) or {}).get("href")
    return str(href or "").rsplit(":", 1)[-1]


def _storage_id(link: FileLink) -> int | None:
    storage = (link.get("_links") or {}).get("storage") or {}
    return id_of_href(storage.get("href"))


@dataclass
class FileWindow:
    """Some of the linked files, and where they sit in the whole list."""

    links: list[FileLink]
    read: int  # the files OpenProject sent
    total: int  # the files it counts


def window(listed: Collection[FileLink], offset: int, page_size: int) -> FileWindow:
    """The files [offset, offset + page_size) of all those read, by link ID:
    OpenProject sends them in no fixed order."""
    links = sorted(listed["_embedded"]["elements"], key=lambda link: link["id"])
    return FileWindow(
        links=links[offset : offset + page_size],
        read=len(links),
        total=max(int(listed.get("total") or 0), len(links)),
    )


async def _each[T](
    ids: Iterable[int], read: Callable[[int], Awaitable[T]], what: str
) -> dict[int, T]:
    """``read`` for each ID, a few at a time; without those that failed or
    didn't answer in time."""
    gate = asyncio.Semaphore(AT_ONCE)

    async def one(item: int) -> T:
        async with gate:
            return await read(item)

    tasks = {item: asyncio.create_task(one(item)) for item in dict.fromkeys(ids)}
    if not tasks:
        return {}
    try:
        await asyncio.wait(tasks.values(), timeout=EXTRAS_SECONDS)
    finally:
        for task in tasks.values():
            task.cancel()
        await asyncio.gather(*tasks.values(), return_exceptions=True)
    found = {}
    for item, task in tasks.items():
        error = None if task.cancelled() else task.exception()
        if task.cancelled() or isinstance(error, OpenProjectError):
            logger.debug("could not read %s #%s", what, item)
        else:
            found[item] = task.result()
    return found


async def storages_in_doubt(
    client: Any, links: Sequence[FileLink]
) -> dict[int, Storage | None]:
    """The storages that hold a file whose state OpenProject couldn't get, by
    ID, to say why; None for one that can't be read."""
    ids = [
        storage_id
        for link in links
        if _urn_end(link.get("_links"), "status") not in _KNOWN_STATES
        and (storage_id := _storage_id(link)) is not None
    ]
    read = await _each(ids, client.get_storage, "storage")
    return {storage_id: read.get(storage_id) for storage_id in ids}


async def addresses(
    client: Any, links: Sequence[FileLink], storages: Mapping[int, Storage | None]
) -> tuple[dict[int, str], int]:
    """The files' own addresses in their storages, by file link ID, and
    how many more couldn't be read, by an error or in time. One for which
    OpenProject gave no usable web address is neither: asking again won't help.

    Asked only where OpenProject can know it: for a file the user may open,
    and for one whose state is unknown when it is on a Nextcloud, whose
    addresses OpenProject builds itself, without asking it (15-18). OneDrive
    and SharePoint give a file's address only to a user who may see it."""

    def known(link: FileLink) -> bool:
        state = _urn_end(link.get("_links"), "status")
        if state in _KNOWN_STATES:
            return state == _VIEW_ALLOWED
        storage = storages.get(_storage_id(link) or 0) or {}
        return _urn_end(storage.get("_links"), "type") == _NEXTCLOUD

    ids = [link["id"] for link in links if known(link)]
    found = await _each(ids, client.get_file_link_address, "the address of file link")
    given = {link: address for link, address in found.items() if address}
    return given, len(ids) - len(found)


async def why_no_list(client: Any, work_package_id: int) -> str:
    """What to add when OpenProject couldn't list the files, or "".

    A count asks no storage (``count_file_links``). When it answers, and there
    are files, OpenProject itself works and a storage is the likely cause."""
    try:
        async with asyncio.timeout(EXTRAS_SECONDS):
            total = await client.count_file_links(work_package_id)
    except (OpenProjectError, TimeoutError) as exc:
        logger.debug("could not count the file links: %s", type(exc).__name__)
        return ""
    if not total:
        return ""
    files = "1 file is" if total == 1 else f"{total} files are"
    return (
        f"{files} linked to work package #{work_package_id}, but OpenProject asks "
        "each file storage about them before it lists any, so a slow or failing "
        "storage may have stopped the list. Try again later."
    )
