"""Unit tests for the parent/child tools (openproject_mcp/tools/hierarchy.py). Network-free.

Setting and removing a parent is update_work_package(parent_id=...) /
clear=["parent"] since #142 (tested in test_cov_work_packages_crud.py); this
module only lists children.
"""

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal
from fixtures.hal import WORK_PACKAGES
from pydantic import ValidationError
from tool_args import validate_args

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.server import mcp
from openproject_mcp.tools import hierarchy


class FakeClient:
    """Serves a fixed list of children, paged like OpenProject (1-based pages)."""

    def __init__(self, children=(), error=None):
        self.children = list(children)
        self.error = error
        self.calls = []

    async def get_statuses(self):
        return hal.statuses_collection()

    async def list_work_package_children(self, parent_id, offset=None, page_size=None):
        self.calls.append(("children", parent_id, offset, page_size))
        if self.error:
            raise self.error
        start = (offset - 1) * page_size
        return {
            "total": len(self.children),
            "_embedded": {"elements": self.children[start : start + page_size]},
        }


def child(i):
    return hal.listed_work_package(
        i, f"Child {i}", _links={"parent": {"href": "/api/v3/work_packages/9"}}
    )


# --- the removed set / remove parent tools (#142) ---------------------------------


@pytest.mark.parametrize(
    "name", ["set_work_package_parent", "remove_work_package_parent"]
)
async def test_removed_parent_tools_are_gone(name):
    assert await mcp.get_tool(name) is None
    assert not hasattr(hierarchy, name)


# --- list children ------------------------------------------------------------------


async def test_list_children_single_page(tool_text):
    fake = FakeClient(children=WORK_PACKAGES)

    text = await tool_text("list_work_package_children", fake, work_package_id=100)

    assert fake.calls == [("children", 100, 1, 20)]
    assert text.startswith(
        "✅ **Children of Work Package #100**: Found 2 work packages\n\n### "
    )
    assert text.count("Found") == 1  # one header, not two (#194)
    assert "#101: Calibrate laser module" in text
    assert "#102: Write release notes" in text
    # No next page: the footer says the list is whole (#368).
    assert text.endswith(
        "\n📄 **Pagination**: Showing 1-2 of 2 work packages total: the whole list\n"
    )


async def test_list_children_window_spans_pages(tool_text):
    fake = FakeClient(children=[child(i) for i in range(1, 26)])

    text = await tool_text(
        "list_work_package_children",
        fake,
        work_package_id=100,
        offset=5,
        page_size=10,
    )

    assert fake.calls == [("children", 100, 1, 10), ("children", 100, 2, 10)]
    assert "#6: Child 6" in text and "#15: Child 15" in text
    assert "#5: Child 5" not in text and "#16: Child 16" not in text
    assert "Showing 6-15 of 25" in text
    assert "offset=15" in text


async def test_list_children_empty(tool_text):
    fake = FakeClient(children=[])
    text = await tool_text("list_work_package_children", fake, work_package_id=100)
    assert text == "Work package #100 has no children."


async def test_list_children_page_past_the_end_keeps_the_total(tool_text):
    """A parent with 45 children, asked for offset 60, has children: the
    header gives the 45 and the footer says the page is past the end (#233)."""
    fake = FakeClient(children=[child(i) for i in range(1, 46)])
    text = await tool_text(
        "list_work_package_children", fake, work_package_id=100, offset=60
    )
    assert text == (
        "✅ **Children of Work Package #100**: Found 45 work packages\n"
        "\n📄 **Pagination**: offset 60 is past the end (45 work packages total)\n"
    )


@pytest.mark.parametrize("kwargs", [{"offset": -1}, {"page_size": 0}])
async def test_list_children_invalid_window_is_an_error(kwargs):
    """fetch_window's own check, behind the schema's (test_children_paging_limits):
    only a direct call reaches it, so the client is passed directly."""
    fake = FakeClient(children=[child(1)])
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await hierarchy.list_work_package_children(
            work_package_id=100, client=fake, **kwargs
        )
    assert "Failed to list children" in str(caught.value)
    assert fake.calls == []


# --- errors ------------------------------------------------------------------------


async def test_client_errors_become_tool_errors(tool_text):
    fake = FakeClient(error=OpenProjectAPIError(422, "parent would create a loop"))
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool_text("list_work_package_children", fake, work_package_id=1)
    text = str(caught.value)
    assert "Failed to list children" in text
    assert "parent would create a loop" in text


@pytest.mark.parametrize(
    "arguments",
    [
        {"work_package_id": 0},
        {"work_package_id": 1, "offset": -1},
        {"work_package_id": 1, "page_size": 0},
    ],
)
def test_children_paging_limits(arguments):
    """Values fetch_window would refuse anyway fail in the schema (#148)."""
    with pytest.raises(ValidationError):
        validate_args(hierarchy.list_work_package_children, **arguments)
