"""Collection calls that used to stop at OpenProject's first page (20 items).

Checked live on OpenProject 17: users (20 of 39), memberships (20 of 3455),
time entries (20 of 1684) and relations (20 of 478) were cut off without a
warning. Network-free.
"""

import json
from urllib.parse import parse_qs, unquote, urlparse

from fixtures import hal

from openproject_mcp.client import OpenProjectClient
from openproject_mcp.mapping import page_of_fetch_all
from openproject_mcp.presentation import truncation_warning


class _PagedClient(OpenProjectClient):
    """Serves `n` elements per collection with OpenProject's page semantics."""

    def __init__(self, n=45):
        super().__init__("https://op.test", "key")
        self.n = n
        self.endpoints = []

    async def _request(self, method, endpoint, data=None):
        self.endpoints.append(endpoint)
        query = parse_qs(urlparse(endpoint).query)
        page = int(query.get("offset", ["1"])[0])
        size = int(query.get("pageSize", ["20"])[0])
        start = (page - 1) * size
        ids = range(start + 1, min(start + size, self.n) + 1)
        return {"total": self.n, "_embedded": {"elements": [{"id": i} for i in ids]}}


def _filters(endpoint):
    return json.loads(unquote(parse_qs(urlparse(endpoint).query)["filters"][0]))


async def test_collection_methods_follow_pagination():
    for method, kwargs in [
        ("get_users", {}),
        ("get_memberships", {"project_id": 98}),
        (
            "get_time_entries",
            {"filters": '[{"project":{"operator":"=","values":["98"]}}]'},
        ),
        ("list_work_package_relations", {"filters": None}),
    ]:
        client = _PagedClient(n=250)
        result = await getattr(client, method)(**kwargs)
        assert result["count"] == 250 and result["total"] == 250, method
        assert len(client.endpoints) == 3, method  # pages 1-3 of 100
        assert "offset=3&pageSize=100" in client.endpoints[-1], method


async def test_max_items_caps_and_reports_total():
    client = _PagedClient(n=3455)
    result = await client.get_memberships(max_items=1000)
    assert result["count"] == 1000
    assert result["total"] == 3455


async def test_membership_filters_use_principal_and_string_ids():
    client = _PagedClient(n=0)
    await client.get_memberships(project_id=98, user_id=3)
    assert _filters(client.endpoints[0]) == [
        {"project": {"operator": "=", "values": ["98"]}},
        {"principal": {"operator": "=", "values": ["3"]}},
    ]


def test_truncation_warning():
    complete = {"count": 39, "total": 39, "_embedded": {"elements": []}}
    capped = {"count": 1000, "total": 3455, "_embedded": {"elements": []}}
    unknown = {"_embedded": {"elements": [1, 2]}}
    assert truncation_warning(page_of_fetch_all(complete), "users") == ""
    assert truncation_warning(page_of_fetch_all(unknown), "users") == ""
    text = truncation_warning(
        page_of_fetch_all(capped), "memberships", "Filter by project_id."
    )
    assert text == (
        "⚠️ Showing 1000 of 3455 memberships: the list was cut at the safety "
        "limit. Filter by project_id.\n\n"
    )


# --- tools -------------------------------------------------------------------


class _FakeClient:
    def __init__(self, count, total):
        self.count, self.total = count, total
        self.membership_kwargs = []

    def _result(self, element):
        return {
            "count": self.count,
            "total": self.total,
            "_embedded": {"elements": [element] * self.count},
        }

    async def get_memberships(self, **kwargs):
        self.membership_kwargs.append(kwargs)
        return self._result(
            {
                "_type": "Membership",
                "id": 31,
                "_links": {
                    "principal": {"title": "A", "href": "/api/v3/users/3"},
                    "project": {"title": "CS Tasks", "href": "/api/v3/projects/98"},
                    "roles": [{"title": "Member", "href": "/api/v3/roles/4"}],
                },
            }
        )

    async def get_time_entries(self, filters=None):
        return self._result(hal.time_entry(1, "PT1H"))


async def test_list_memberships_filters_by_user(tool_text):
    """A user's projects (formerly list_user_projects): the user filter reaches the client."""
    fake = _FakeClient(count=2, total=2)

    result = await tool_text("list_memberships", fake, user_id=3)

    assert fake.membership_kwargs == [{"project_id": None, "user_id": 3}]
    assert result.startswith("✅ **Found 2 memberships:**")
    assert "⚠️" not in result
    assert result.endswith("Showing 1-2 of 2 memberships total: the whole list\n")


async def test_tools_warn_when_capped(tool_text):
    fake = _FakeClient(count=3, total=3455)

    listed = await tool_text("list_memberships", fake)
    hours = await tool_text("list_time_entries", fake)

    assert "Showing 3 of 3455 memberships" in listed
    assert "Showing 3 of 3455 time entries" in hours
    assert "Totals below cover only the entries shown" in hours
