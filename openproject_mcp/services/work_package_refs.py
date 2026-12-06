"""Work package IDs as the tools take them: numeric, or project-based such as
"PROJ-42" (OpenProject 17.4+, #283).

OpenProject resolves a project-based ID in the path of /work_packages/{id}
and of the endpoints under it, but not everywhere else (checked on 17.9.8,
and in the 18.0.1 source):

- the filters (``id``, ``parent``, a relation's ``involved``, a time entry's
  ``entity_id``) refuse it on 17 with 400; 18 resolves the work package ones
  only;
- a link in a request body doesn't resolve it on 17 or 18: a parent link
  fails with 500, a relation's ``to`` with 422, and 17 ignores a time
  entry's work package link without an error.

So a tool resolves a string to the numeric ID once, with GET
/work_packages/{ref}, and sends numeric IDs from there on, which every
supported version takes. A numeric ID costs no request. Nothing is cached
across calls: from 17.6 on, an administrator can release a project's old
identifier, and another project may then take it.
"""

import re
from typing import Any

from openproject_mcp import compat
from openproject_mcp.api.errors import NotFound, OpenProjectAPIError
from openproject_mcp.api.types import WorkPackage
from openproject_mcp.arguments import InvalidArgument
from openproject_mcp.params import not_a_work_package_ref, work_package_ref


def parse(ref: Any) -> int | str:
    """``ref`` as the schema validation leaves it (params.work_package_ref);
    for direct calls, which skip that validation. A value that isn't a work
    package ID raises ``InvalidArgument``: "Invalid input" (#275)."""
    parsed = work_package_ref(ref)
    if parsed is None:
        raise InvalidArgument(not_a_work_package_ref(ref))
    return parsed


# A work package ID with a semantic project identifier: an uppercase letter,
# then up to 9 uppercase letters, digits or "_" (OpenProject's
# Projects::Identifier), "-" and a number. Only such an ID is worth
# suggesting in upper case: a classic identifier is lowercase, and an
# uppercased one with a hyphen in it can't exist.
_SEMANTIC_REF = re.compile(r"[A-Z][A-Z0-9_]{0,9}-[0-9]+")


def _not_found(ref: str, exc: NotFound) -> OpenProjectAPIError:
    message = (
        f"No work package '{ref}' was found: it doesn't exist, or this API key "
        "can't see it."
    )
    if ref != ref.upper() and _SEMANTIC_REF.fullmatch(ref.upper()):
        message += (
            f" Project-based IDs are case-sensitive: if you meant one, try "
            f"'{ref.upper()}'."
        )
    return OpenProjectAPIError(exc.status, message, exc.details)


async def lookup(client: Any, ref: Any) -> tuple[int, WorkPackage | None]:
    """The numeric ID of the work package ``ref`` names, and the work package
    when it had to be read to find out (a project-based ID), else None.

    Raises: ``InvalidArgument`` for a value that isn't a work package ID; a
    not-found error for a project-based ID OpenProject doesn't find (with a
    hint at the case); "Unavailable" where the server is older than 17.4.
    """
    parsed = parse(ref)
    if isinstance(parsed, int):
        return parsed, None
    await compat.require_semantic_ids(client)
    try:
        work_package = await client.get_work_package(parsed)
    except NotFound as exc:
        raise _not_found(parsed, exc) from exc
    except OpenProjectAPIError as exc:
        explained = await compat.explain_semantic_id_rejection(client, parsed, exc)
        if explained:
            raise compat.FeatureUnavailable(explained) from exc
        raise
    return int(work_package["id"]), work_package


async def resolve(client: Any, ref: Any) -> int:
    """The numeric ID of the work package ``ref`` names (see lookup): no
    request for a numeric ID, one GET for a project-based one."""
    wp_id, _ = await lookup(client, ref)
    return wp_id


async def resolve_optional(client: Any, ref: Any) -> int | None:
    """resolve for an optional parameter: None stays None."""
    return None if ref is None else await resolve(client, ref)


async def fetch(client: Any, ref: Any) -> tuple[int, WorkPackage]:
    """The numeric ID and the work package ``ref`` names, read once whatever
    the kind of ID: for the tools that read it anyway (get, update, allowed
    values). The ID is the one given, or the one OpenProject resolved."""
    wp_id, work_package = await lookup(client, ref)
    if work_package is None:
        work_package = await client.get_work_package(wp_id)
    return wp_id, work_package
