"""The saved-query tools against a real OpenProject (#54).

OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_queries.py -m integration -v
"""

import asyncio

import pytest

from openproject_mcp.client import OpenProjectClient

pytestmark = pytest.mark.integration


async def test_saved_queries(openproject_instance, call_tool):
    """List a project's saved queries and run them: one page after the other in
    either kind of order, with groups and sums; a filter OpenProject dropped;
    and as another user, a public query and a private one."""
    if openproject_instance is None:
        pytest.skip("needs an OpenProject to create queries in")

    async def request(method, path, body=None):
        return await asyncio.to_thread(openproject_instance.request, method, path, body)

    def href(path):
        return {"href": f"/api/v3/{path}"}

    project = await asyncio.to_thread(
        openproject_instance.create_scratch_project, "mcp-queries"
    )
    pid = project["id"]
    in_project = {"project": href(f"projects/{pid}")}
    type_id = await asyncio.to_thread(openproject_instance.type_id, pid)
    made = []
    for number in range(1, 4):
        body = {
            "subject": f"Queried {number}",
            "estimatedTime": f"PT{number}H30M",
            "_links": in_project | {"type": href(f"types/{type_id}")},
        }
        made.append((await request("POST", "/work_packages", body))["id"])
    version = await request(
        "POST",
        "/versions",
        {"name": "Doomed", "_links": {"definingProject": in_project["project"]}},
    )

    async def save(name, view="work_packages_table", *, public=True, **fields):
        links = in_project | fields.pop("links", {})
        body = {"name": name, "public": public, "_links": links} | fields
        query = await request("POST", "/queries", body)
        if view:
            shown = {"_links": {"query": href(f"queries/{query['id']}")}}
            await request("POST", f"/views/{view}", shown)
        return query["id"]

    grouped = await save(
        "Grouped",
        "gantt",
        sums=True,
        links={"groupBy": href("queries/group_bys/status")},
    )
    by_hand = await save(
        "By hand", links={"sortBy": [href("queries/sort_bys/manualSorting-asc")]}
    )
    doomed = await save(
        "Doomed",
        filters=[
            {
                "_links": {
                    "filter": href("queries/filters/version"),
                    "operator": href("queries/operators/%3D"),
                    "values": [href(f"versions/{version['id']}")],
                }
            }
        ],
    )
    private = await save("Private", public=False)
    without_view = await save("Without a view", None)

    async def data(tool, **arguments):
        answer = await call_tool(tool, arguments, client)
        assert not answer.is_error, answer.content[0].text
        return answer.structured_content

    async with OpenProjectClient(
        openproject_instance.url, openproject_instance.api_key
    ) as client:
        listed = await data("list_queries", project_id=pid)
        kinds = {item["id"]: item["kind"] for item in listed["items"]}
        assert kinds == {
            grouped: "gantt",
            by_hand: "table",
            doomed: "table",
            private: "table",
        }
        assert without_view not in kinds
        assert [n["code"] for n in listed["notices"]] == ["unsaved_left_out"]
        paged, offset = [], 0
        while offset is not None:
            part = await data(
                "list_queries", project_id=pid, offset=offset, page_size=3
            )
            paged += [item["id"] for item in part["items"]]
            offset = part["page"]["next_offset"]
        assert paged == [item["id"] for item in listed["items"]]

        for query_id in (grouped, by_hand):
            seen, offset = [], 0
            while offset is not None:
                run = await data(
                    "run_query", query_id=query_id, offset=offset, page_size=2
                )
                seen += [item["id"] for item in run["items"]]
                assert run["page"]["total"] == 3
                offset = run["page"]["next_offset"]
            assert sorted(seen) == made

        run = await data("run_query", query_id=grouped)
        assert [group["count"] for group in run["groups"]] == [3]
        assert run["groups"][0]["value"]["id"] and run["groups"][0]["value"]["name"]
        assert run["sums"]["estimated_hours"] == 7.5

        run = await data("run_query", query_id=doomed)
        assert run["page"]["total"] == 0
        assert run["query"]["filters"][0]["values"] == ["Doomed"]
        status, _ = await asyncio.to_thread(
            openproject_instance.call, "DELETE", f"/versions/{version['id']}"
        )
        assert status == 204
        run = await data("run_query", query_id=doomed)
        assert (run["query"]["filters"], run["page"]["total"]) == ([], 3)

    if not openproject_instance.container:
        return  # another user's key can only be made in the container
    user = await asyncio.to_thread(openproject_instance.create_user_with_token)
    roles = await request("GET", "/roles?pageSize=100")
    member = next(r for r in roles["_embedded"]["elements"] if r["name"] == "Member")
    await request(
        "POST",
        "/memberships",
        {
            "_links": in_project
            | {
                "principal": href(f"users/{user['id']}"),
                "roles": [href(f"roles/{member['id']}")],
            }
        },
    )
    async with OpenProjectClient(openproject_instance.url, user["api_key"]) as client:
        listed = await data("list_queries", project_id=pid)
        assert {item["id"] for item in listed["items"]} == {grouped, by_hand, doomed}
        assert (await data("run_query", query_id=grouped))["page"]["total"] == 3
        answer = await call_tool("run_query", {"query_id": private}, client)
        assert answer.is_error
        assert answer.content[0].text.startswith("Not found: ")
