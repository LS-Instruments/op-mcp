"""The Markdown of list_work_package_children's result (tools/hierarchy.py):
the shared work-package list (``presentation.work_packages``) under the
parent's heading, with every fact the structured content carries (ADR 0006,
#277 area 5): each child as the other work-package lists print it, and the
footer, the safety limit's warning and the notices as they end each of
them."""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.work_packages import (
    found_work_packages,
    list_end,
    work_package_list,
)
from openproject_mcp.results.hierarchy import WorkPackageChildList


@render.register
def _(result: WorkPackageChildList) -> str:
    parent = result.work_package_id
    end = list_end(result.page, result.notices)
    # An empty page past the end of a non-empty list isn't "no children":
    # the header gives the total and the footer says where the page is (#233).
    if not result.items and not result.page.total:
        return f"Work package #{parent} has no children." + end
    heading = (
        f"✅ **Children of Work Package #{parent}**: "
        f"{found_work_packages(result.page.total)}"
    )
    return work_package_list(result.items, result.page, heading) + end
