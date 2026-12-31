"""The result of the file link tool (tools/file_links.py, #707).

A file link is OpenProject's record of a file that lives in a file storage
(Nextcloud, OneDrive, SharePoint): what OpenProject last knew of it, and
whether the API key's user may open it now. No hidden fields.
"""

from datetime import datetime

from pydantic import Field

from openproject_mcp.results.base import Notice, Page, Ref, ResultModel


class FileLink(ResultModel):
    """A file or folder of a file storage, linked to a work package."""

    id: int = Field(description="The link's ID in OpenProject, not the file's.")
    name: str | None = Field(
        description="The file's name in the storage; null when OpenProject never "
        "learned it."
    )
    mime_type: str | None = Field(
        description="Its type, such as application/pdf; "
        "application/x-op-directory for a folder. null when OpenProject doesn't "
        "know it."
    )
    last_modified_by: str | None = Field(
        description="Who changed the file last: a name in the storage, not an "
        "OpenProject user. null when OpenProject doesn't know it."
    )
    last_modified_at: datetime | None = Field(
        description="When the file was changed last; null when OpenProject "
        "doesn't know it."
    )
    storage: Ref | None = Field(
        description="The file storage that holds it, as OpenProject names it; "
        "null when OpenProject sends none."
    )
    access: str = Field(
        description="Whether the API key's user may open the file: allowed; "
        "not_allowed; not_found (it is no longer in the storage); unknown (the "
        "storage didn't say; a notice gives the reason when the storage is known)."
    )
    storage_url: str | None = Field(
        description="The file's own web address in the storage, for the "
        "storage's connector or a browser; null when OpenProject doesn't give it (a "
        "notice says when asking again may help)."
    )
    openproject_url: str = Field(
        description="OpenProject's link to the file. It forwards to the "
        "storage in the browser of a person signed in to OpenProject; a "
        "storage's connector can't use it."
    )


class FileLinkList(ResultModel):
    """The files of file storages linked to a work package."""

    work_package_id: int = Field(
        description="The work package they are linked to (a project-based ID "
        "given resolved to its numeric ID)."
    )
    items: list[FileLink] = Field(
        description="The linked files, in the storages set up for the work "
        "package's project."
    )
    page: Page = Field(description="Where these files sit in the whole list.")
    notices: list[Notice] = Field(
        description="What to know about this answer, such as a storage the "
        "user has to sign in to."
    )
