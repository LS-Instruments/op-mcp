"""A work package's children as list_work_package_children's result: the
shared work-package items (``mapping.work_packages``)."""

from openproject_mcp.api.types import Collection, WorkPackage
from openproject_mcp.mapping.base import page_of_window
from openproject_mcp.mapping.work_packages import work_package_item
from openproject_mcp.results.hierarchy import WorkPackageChildList


def child_list(
    result: Collection[WorkPackage], offset: int, work_package_id: int
) -> WorkPackageChildList:
    """The page of children of work package ``work_package_id`` read from
    ``offset`` (``fetch_window``)."""
    elements = (result.get("_embedded") or {}).get("elements") or []
    return WorkPackageChildList(
        work_package_id=work_package_id,
        items=[work_package_item(wp) for wp in elements],
        page=page_of_window(result, offset),
        notices=[],
    )
