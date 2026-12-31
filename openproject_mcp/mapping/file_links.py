"""The files linked to a work package (``api.types.FileLink``) as
list_work_package_file_links' result (#707).

OpenProject 15-18 always send a link's ID, its ``originData`` and its storage;
every value of ``originData`` but the file's ID may be null (checked live: a
link whose file OpenProject never read). The state of a file is one word for
several causes, "Error" when the user never signed in to the storage as when
the storage is down, so the notices tell them apart from the storages.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from openproject_mcp.api.types import FileLink, Storage
from openproject_mcp.mapping.base import ref_of_link, timestamp_of
from openproject_mcp.results import Notice, Page
from openproject_mcp.results.file_links import FileLink as FileLinkResult
from openproject_mcp.results.file_links import FileLinkList

UNKNOWN = "unknown"
# The ends of the status URNs of OpenProject 15-18; "Error" and any other is
# unknown.
_ACCESS = {
    "ViewAllowed": "allowed",
    "ViewNotAllowed": "not_allowed",
    "NotFound": "not_found",
}

_LAST_KNOWN = (
    "The names, people and dates of its files are the last ones OpenProject knew."
)
_FILES_TAB = "on the Files tab of a work package in OpenProject"


def _urn_end(links: Mapping[str, Any], name: str) -> str:
    return str((links.get(name) or {}).get("href") or "").rsplit(":", 1)[-1]


def _file_link(
    item: FileLink, address: str | None, openproject_url: str
) -> FileLinkResult:
    data, links = item["originData"], item["_links"]
    return FileLinkResult(
        id=item["id"],
        name=data.get("name") or None,
        mime_type=data.get("mimeType") or None,
        last_modified_by=data.get("lastModifiedByName") or None,
        last_modified_at=timestamp_of(data.get("lastModifiedAt")),
        storage=ref_of_link(links.get("storage")),
        access=_ACCESS.get(_urn_end(links, "status"), UNKNOWN),
        storage_url=address,
        openproject_url=f"{openproject_url}/api/v3/file_links/{item['id']}/open",
    )


def _sign_in_needed(named: str, state: str, links: Mapping[str, Any]) -> Notice:
    """How the API key's user gets a sign-in to a storage that OpenProject can
    use. It offers one of its own (``authorize``) unless the storage takes the
    organisation's login; its Files tab then says to log out and in again."""
    if not links.get("authorize"):
        why = f"{named} didn't accept the login of the API key's user"
        fix = (
            "OpenProject offers no sign-in of its own to it, usually because the "
            "storage uses the organisation's login: that user logs out of "
            "OpenProject and in again through that login, then list the files "
            "again. If it lasts, an administrator checks the storage in "
            "OpenProject's administration."
        )
        why = why[0].upper() + why[1:]
    else:
        why = (
            f"The API key's user isn't signed in to {named}"
            if state == "NotConnected"
            else f"The sign-in of the API key's user to {named} is no longer valid"
        )
        fix = (
            f"To fix it, that user signs in to the storage {_FILES_TAB}; then "
            "list the files again."
        )
    return Notice(
        code="storage_sign_in_needed",
        field="access",
        message=f"{why}, so OpenProject can't say whether they may open its "
        f"files. {_LAST_KNOWN} {fix}",
    )


def _doubt(storage_id: int, storage: Storage | None) -> Notice:
    """Why the state of a storage's files is unknown, and what to do."""
    named = f"storage #{storage_id}"
    links = (storage or {}).get("_links") or {}
    state = _urn_end(links, "authorizationState")
    if state in ("NotConnected", "FailedAuthorization"):
        return _sign_in_needed(named, state, links)
    if state == "Connected":
        return Notice(
            code="storage_answer_failed",
            field="access",
            message=f"The API key's user is signed in to {named}, but OpenProject "
            f"got an error for its files. {_LAST_KNOWN} List them again in a "
            "moment; if it lasts, an administrator checks the storage in "
            "OpenProject's administration.",
        )
    why = (
        f"OpenProject got no usable answer from {named}"
        if state == "Error"
        else f"OpenProject got no state for the files of {named}, and didn't say why"
    )
    return Notice(
        code="storage_not_answering",
        field="access",
        message=f"{why}: it may be down or slow, set up wrongly, or the sign-in of "
        f"the API key's user has expired. {_LAST_KNOWN} Try again later; if it "
        "lasts, an administrator checks the storage in OpenProject's "
        "administration.",
    )


def _no_address(failed: int) -> Notice:
    """Addresses that OpenProject may give on another try."""
    those = "1 file's address" if failed == 1 else f"The addresses of {failed} files"
    return Notice(
        code="storage_address_not_read",
        field="storage_url",
        message=f"{those} in the storage couldn't be read: OpenProject gave an "
        "error or didn't answer in time. List the files again, fewer at a time "
        "when there are many.",
    )


def file_link_list(
    links: Sequence[FileLink],
    offset: int,
    *,
    read: int,
    total: int,
    work_package_id: int,
    openproject_url: str,
    storages: Mapping[int, Storage | None],
    addresses: Mapping[int, str],
    failed: int,
) -> FileLinkList:
    """The page of linked files from ``offset`` on, of the ``read`` ones that
    OpenProject sent and the ``total`` it counts: those it didn't send can't
    be paged to.

    ``storages`` holds the storages of the files whose state is unknown
    (None: it couldn't be read), ``addresses`` the files' own addresses, by
    file link ID, and ``failed`` how many more couldn't be read;
    ``openproject_url`` is OpenProject's own address."""
    end = offset + len(links)
    page = Page(
        offset=offset,
        count=len(links),
        total=total,
        total_exact=True,
        next_offset=end if links and end < read else None,
        truncated=read < total,
    )
    notices = [_doubt(storage_id, storage) for storage_id, storage in storages.items()]
    if failed:
        notices.append(_no_address(failed))
    return FileLinkList(
        work_package_id=work_package_id,
        items=[
            _file_link(item, addresses.get(item["id"]), openproject_url)
            for item in links
        ],
        page=page,
        notices=notices,
    )
