"""IDs read from HAL links, for the services (#358).

``mapping.base.id_of_href`` does the same for the mappers and the tools. The
services keep their own copy: a mapper may import only the result models, the
typed responses and the compat module, and a service importing a mapper would
make the query logic depend on the output layer (ENGINEERING.md,
Architecture).
"""

import re
from typing import Any


def ascii_id(text: str) -> int | None:
    """``text`` as an ID if it is made of the ASCII digits 0-9 only, else None.

    ``str.isdigit()`` alone is true for "²", which ``int()`` refuses, and for
    "١٢" or "１２", which ``int()`` reads as 12; neither is an ID OpenProject
    sends. A sign, a space or an underscore isn't part of one either.
    """
    if not (text.isascii() and text.isdigit()):
        return None
    try:
        return int(text)
    except ValueError:  # over sys.int_max_str_digits: int() raises
        return None


def id_of_href(href: Any) -> int | None:
    """The ID at the end of an API href ("/api/v3/work_packages/42" -> 42);
    None for no href, or an href that doesn't end in one."""
    return ascii_id(str(href or "").rstrip("/").rsplit("/", 1)[-1])


# The edit form links a work package's assignee and responsible values to its
# own available_assignees, which answers for the project it is in now, also
# when the form proposes another (#511). Every recorded form (OpenProject
# 15-18) links them this way; a link to a project's list is followed as is.
_WORK_PACKAGE_ASSIGNEES = re.compile(
    r"/api/v3/work_packages/\d+/available_assignees(?=\?|$)"
)


def project_assignees(href: str, scope: str, project_id: int) -> str | None:
    """``href``, a work package's available_assignees, pointed at
    ``project_id``'s under ``scope`` ("projects" or "workspaces"), keeping
    the path the server runs under and the query; None for any other href.

    "/api/v3/work_packages/5/available_assignees", "workspaces", 12 ->
    "/api/v3/workspaces/12/available_assignees"
    """
    match = _WORK_PACKAGE_ASSIGNEES.search(href)
    if match is None:
        return None
    return (
        href[: match.start()]
        + f"/api/v3/{scope}/{project_id}/available_assignees"
        + href[match.end() :]
    )
