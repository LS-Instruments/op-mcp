"""What a refused change of a work package's watchers means (#53)."""

import logging
from typing import Any

from openproject_mcp.api.errors import NotFound

logger = logging.getLogger(__name__)


async def not_found(
    client: Any, work_package_id: int, user_id: int, next_step: str
) -> str:
    """Which of the two a 404 to adding or removing a watcher is about.

    OpenProject answers 404 for a work package and for a user it doesn't
    find, and only the text, in the instance's language, may differ. From 17
    on, that includes a user the API key can't see, such as someone in none
    of its projects. So read the work package: when it is there, the user is
    what is missing, and ``next_step`` says where to find the right one.
    """
    work_package = f"work package #{work_package_id}"
    try:
        await client.get_work_package(work_package_id)
    except NotFound:
        return f"{work_package} doesn't exist, or this API key can't see it."
    except Exception as exc:  # the 404 is the answer; this only explains it
        logger.warning("could not read work package #%s: %s", work_package_id, exc)
        return (
            f"{work_package} or user #{user_id} doesn't exist, or this API key "
            "can't see it; OpenProject doesn't say which."
        )
    return (
        f"user #{user_id} doesn't exist, or this API key can't see them "
        f"({work_package} is there). {next_step}"
    )
