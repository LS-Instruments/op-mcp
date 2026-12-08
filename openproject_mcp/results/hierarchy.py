"""The result of the hierarchy tool, list_work_package_children
(tools/hierarchy.py): a list of the shared ``WorkPackageItem``
(results/work_packages.py), with the parent it belongs to (#277, Q1 (a))."""

from pydantic import Field

from openproject_mcp.results.base import Notice, Page, ResultModel
from openproject_mcp.results.work_packages import WorkPackageItem


class WorkPackageChildList(ResultModel):
    """The direct children of a work package."""

    work_package_id: int = Field(
        description="The parent work package (a project-based ID given "
        "resolved to its numeric ID)."
    )
    items: list[WorkPackageItem] = Field(description="Its children.")
    page: Page = Field(description="Where these children sit in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")
