"""The Markdown of list_work_package_children's result (tools/hierarchy.py):
the shared work-package list (``presentation.work_packages``) under the
parent's heading, byte for byte the text the tool wrote before it returned
a result model (ADR 0002, part 6)."""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import pagination_footer
from openproject_mcp.presentation.work_packages import (
    found_work_packages,
    work_package_list,
)
from openproject_mcp.results.hierarchy import WorkPackageChildList


@render.register
def _(result: WorkPackageChildList) -> str:
    parent = result.work_package_id
    # An empty page past the end of a non-empty list isn't "no children":
    # the header gives the total and the footer says where the page is (#233).
    if not result.items and not result.page.total:
        return f"Work package #{parent} has no children."
    heading = (
        f"✅ **Children of Work Package #{parent}**: "
        f"{found_work_packages(result.page.total)}"
    )
    text = work_package_list(result.items, result.page, heading)
    return text + pagination_footer(result.page)
