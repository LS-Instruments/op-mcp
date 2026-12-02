"""Unit tests for the parent/child tools (openproject_mcp/tools/hierarchy.py). Network-free."""

import pytest
from fastmcp.exceptions import ToolError
from fixtures.hal import WORK_PACKAGES
from pydantic import ValidationError
from tool_args import validate_args

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.tools import hierarchy


class FakeClient:
    """Serves a fixed list of children, paged like OpenProject (1-based pages)."""

    def __init__(self, children=(), updated=None, error=None):
        self.children = list(children)
        self.updated = updated or {}
        self.error = error
        self.calls = []

    async def update_work_package(self, work_package_id, data):
        self.calls.append(("update", work_package_id, data))
        if self.error:
            raise self.error
        return self.updated

    async def list_work_package_children(self, parent_id, offset=None, page_size=None):
        self.calls.append(("children", parent_id, offset, page_size))
        if self.error:
            raise self.error
        start = (offset - 1) * page_size
        return {
            "total": len(self.children),
            "_embedded": {"elements": self.children[start : start + page_size]},
        }


@pytest.fixture
def use(monkeypatch):
    def install(**kwargs):
        fake = FakeClient(**kwargs)
        monkeypatch.setattr(hierarchy, "get_client", lambda: fake)
        return fake

    return install


def child(i):
    return {"id": i, "subject": f"Child {i}", "_links": {"status": {"title": "New"}}}


# --- set / remove parent -------------------------------------------------------------


async def test_set_parent(use):
    fake = use(
        updated={
            "id": 102,
            "subject": "Write release notes",
            "_embedded": {"parent": {"id": 101, "subject": "Calibrate laser module"}},
        }
    )

    text = await hierarchy.set_work_package_parent.fn(child_id=102, parent_id=101)

    assert fake.calls == [("update", 102, {"parent_id": 101})]
    assert text.startswith("✅")
    assert "#102 is now child of #101" in text
    assert "**Child**: Write release notes" in text
    assert "**Parent**: Calibrate laser module" in text


async def test_set_parent_without_embedded_parent(use):
    use(updated={"id": 102})
    text = await hierarchy.set_work_package_parent.fn(child_id=102, parent_id=101)
    assert "**Child**: Unknown" in text
    assert "**Parent**" not in text


async def test_remove_parent(use):
    fake = use()
    text = await hierarchy.remove_work_package_parent.fn(work_package_id=102)
    assert fake.calls == [("update", 102, {"parent_id": None})]
    assert text.startswith("✅")
    assert "Removed parent from work package #102" in text


# --- list children ------------------------------------------------------------------


async def test_list_children_single_page(use):
    fake = use(children=WORK_PACKAGES)

    text = await hierarchy.list_work_package_children.fn(work_package_id=100)

    assert fake.calls == [("children", 100, 1, 20)]
    assert text.startswith("✅ **Children of Work Package #100:**")
    assert "#101: Calibrate laser module" in text
    assert "#102: Write release notes" in text
    assert "Pagination" not in text


async def test_list_children_window_spans_pages(use):
    fake = use(children=[child(i) for i in range(1, 26)])

    text = await hierarchy.list_work_package_children.fn(
        work_package_id=100, offset=5, page_size=10
    )

    assert fake.calls == [("children", 100, 1, 10), ("children", 100, 2, 10)]
    assert "#6: Child 6" in text and "#15: Child 15" in text
    assert "#5: Child 5" not in text and "#16: Child 16" not in text
    assert "Showing 6-15 of 25" in text
    assert "offset=15" in text


async def test_list_children_empty(use):
    use(children=[])
    text = await hierarchy.list_work_package_children.fn(work_package_id=100)
    assert text == "Work package #100 has no children."


@pytest.mark.parametrize("kwargs", [{"offset": -1}, {"page_size": 0}])
async def test_list_children_invalid_window_is_an_error(use, kwargs):
    fake = use(children=[child(1)])
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await hierarchy.list_work_package_children.fn(work_package_id=100, **kwargs)
    assert "Failed to list children" in str(caught.value)
    assert fake.calls == []


# --- errors ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "call,message",
    [
        (
            lambda: hierarchy.set_work_package_parent.fn(child_id=1, parent_id=2),
            "Failed to set parent",
        ),
        (
            lambda: hierarchy.remove_work_package_parent.fn(work_package_id=1),
            "Failed to remove parent",
        ),
        (
            lambda: hierarchy.list_work_package_children.fn(work_package_id=1),
            "Failed to list children",
        ),
    ],
)
async def test_client_errors_become_tool_errors(use, call, message):
    use(error=OpenProjectAPIError(422, "parent would create a loop"))
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await call()
    text = str(caught.value)
    assert message in text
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
