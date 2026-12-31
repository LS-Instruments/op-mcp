"""File link tools: the files of file storages (Nextcloud, OneDrive,
SharePoint) linked to work packages (#707)."""

from typing import Annotated

from pydantic import Field

from openproject_mcp.api.errors import AuthError, ServerError, TransportError
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
from openproject_mcp.mapping import file_links as file_links_mapping
from openproject_mcp.params import READ_ONLY, WorkPackageRef
from openproject_mcp.registry import Area
from openproject_mcp.results.file_links import FileLinkList
from openproject_mcp.services import file_links as file_link_queries
from openproject_mcp.services import work_package_refs
from openproject_mcp.tool_errors import tool_error
from openproject_mcp.utils.paging import MAX_PAGE_SIZE, check_paging

AREA = Area("file_links", "File links")

# OpenProject 15-18 answer a user without the permission with an empty list,
# and leave the fileLinks link out of the work package.
HIDDEN = (
    "OpenProject doesn't show this API key's user the files linked to it, so "
    "there may be some. Seeing them needs the role permission 'View file links' "
    "in the work package's project."
)


@AREA.tool(
    annotations=READ_ONLY,
    failing="list files linked to work package #{work_package_id}",
)
async def list_work_package_file_links(
    work_package_id: Annotated[
        WorkPackageRef,
        Field(
            description="Work package ID, or a project-based ID such as "
            "'PROJ-42' (OpenProject 17.4+)",
        ),
    ],
    offset: Annotated[
        int,
        Field(
            ge=0,
            description="0-based index of the first file to show; each answer "
            "gives the offset of the next page when there is one",
        ),
    ] = 0,
    page_size: Annotated[
        int,
        Field(ge=1, le=100, description="Number of files to show (1-100)"),
    ] = 20,
    client: OpenProjectClient = CLIENT,
) -> FileLinkList:
    """List the files in SharePoint, OneDrive or Nextcloud that are linked to a
    work package, a page at a time: name, type, who changed each last and
    when, its storage, whether the API key's user may open it, and the links
    to it.

    It doesn't read a file's content: pass the file's address in the storage
    to that storage's own connector. Files uploaded to OpenProject itself are
    attachments: see list_attachments. Only files in the storages set up for
    the work package's project are listed: links to another storage, for
    example from before a move to this project, are left out.

    OpenProject asks each storage about the files, as the API key's user, so a
    slow storage makes this slow. While that user isn't signed in to a
    storage, its files are listed as OpenProject last knew them, and the
    answer says how to sign in.
    """
    check_paging(offset=offset, page_size=page_size, most=MAX_PAGE_SIZE)
    wp_id, work_package = await work_package_refs.lookup(client, work_package_id)
    try:
        listed = await client.list_file_links(wp_id)
    except (TransportError, ServerError) as e:
        why = await file_link_queries.why_no_list(client, wp_id)
        if not why:
            raise
        raise tool_error(
            e,
            f"Failed to list files linked to work package #{work_package_id}: {e}\n\n{why}",
        ) from e
    if not listed.get("total"):
        # Empty also means "not allowed to see them": the work package tells.
        work_package = work_package or await client.get_work_package(wp_id)
        if "fileLinks" not in (work_package.get("_links") or {}):
            raise AuthError(403, HIDDEN)
    window = file_link_queries.window(listed, offset, page_size)
    links = window.links
    storages = await file_link_queries.storages_in_doubt(client, links)
    addresses, failed = await file_link_queries.addresses(client, links, storages)
    return file_links_mapping.file_link_list(
        links,
        offset,
        read=window.read,
        total=window.total,
        work_package_id=wp_id,
        openproject_url=client.base_url,
        storages=storages,
        addresses=addresses,
        failed=failed,
    )
