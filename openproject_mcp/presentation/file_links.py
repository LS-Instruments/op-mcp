"""The Markdown of the linked files (tools/file_links.py, #707).

Names of files, storages and people in a storage are other people's text:
each on one line, quoted where it could read as list syntax (#423, #463).
"""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import (
    list_value,
    notices_block,
    one_line,
    pagination_footer,
    sent_time,
    truncation_warning,
)
from openproject_mcp.results.file_links import FileLink, FileLinkList

FILES = "linked files"
FILE = "linked file"

# What each access value means, after it; one OpenProject adds later reads
# as unknown.
_ACCESS = {
    "allowed": "the API key's user may open it",
    "not_allowed": "the API key's user may not open it",
    "not_found": "it is no longer in the storage",
    "unknown": "the storage didn't say",
}
_FOLDER = "application/x-op-directory"


def _file(item: FileLink) -> str:
    name = "Unknown" if item.name is None else list_value(item.name)
    text = f"- **{name}** (ID: {item.id})\n"
    storage = item.storage
    if storage is None:
        text += "  Storage: none\n"
    elif storage.id is None:
        text += "  Storage: hidden (one you can't see)\n"
    else:
        text += (
            f"  Storage: {list_value(storage.name or 'Unknown')} (ID: {storage.id})\n"
        )
    kind = "Unknown" if item.mime_type is None else one_line(item.mime_type)
    text += f"  Type: {kind}{' (a folder)' if item.mime_type == _FOLDER else ''}\n"
    changed = item.last_modified_at
    when = "Unknown" if changed is None else sent_time(changed)
    who = item.last_modified_by
    text += f"  Last changed: {when}\n"
    text += f"  Last changed by: {'Unknown' if who is None else list_value(who)}\n"
    meaning = _ACCESS.get(item.access)
    text += f"  Access: {item.access}{f' ({meaning})' if meaning else ''}\n"
    text += f"  Address in the storage: {item.storage_url or 'not known'}\n"
    return text + f"  Open through OpenProject: {item.openproject_url}\n"


@render.register
def _(result: FileLinkList) -> str:
    work_package = f"work package #{result.work_package_id}"
    footer = pagination_footer(result.page, FILES, singular=FILE)
    end = footer + notices_block(result.notices)
    cut = truncation_warning(result.page, FILES, singular=FILE)
    if not result.items:
        if footer:  # a page past the end of the list
            return f"✅ No {FILES} for {work_package} on this page.\n" + cut + end
        return (
            f"No files in the storages of its project are linked to {work_package}."
            + end
        )
    text = f"✅ **Files linked to {work_package}:**\n\n"
    return text + cut + "".join(_file(item) for item in result.items) + end
