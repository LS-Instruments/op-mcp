"""Weekly reports must see every work package of a project.

The fetch loop passed item offsets (0, 500, ...) where OpenProject expects
page numbers, so page 2 was requested as page 500 and came back empty:
projects with more than 500 work packages lost the rest. Network-free.
"""

from openproject_mcp.tools.weekly_reports import _fetch_all_project_work_packages


class _PagedClient:
    def __init__(self, total):
        self.total = total
        self.pages = []

    async def get_work_packages(
        self, project_id=None, filters=None, offset=None, page_size=None
    ):
        self.pages.append(offset)
        start = (offset - 1) * page_size
        ids = range(start + 1, min(start + page_size, self.total) + 1)
        return {
            "total": self.total,
            "_embedded": {"elements": [{"id": i} for i in ids]},
        }


async def test_fetches_every_page_by_page_number():
    client = _PagedClient(total=1234)
    wps = await _fetch_all_project_work_packages(client, project_id=1)
    assert [wp["id"] for wp in wps] == list(range(1, 1235))
    assert client.pages == [1, 2, 3]


async def test_single_page_project():
    client = _PagedClient(total=42)
    wps = await _fetch_all_project_work_packages(client, project_id=1)
    assert len(wps) == 42
    assert client.pages == [1]


async def test_empty_project():
    client = _PagedClient(total=0)
    assert await _fetch_all_project_work_packages(client, project_id=1) == []
