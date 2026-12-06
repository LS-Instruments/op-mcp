"""Empty answers to form reads (#424). Network-free.

The HTTP layer is faked with aioresponses, so the real client, gateways and
tools run, and only OpenProject's answer is made up. As the maintainers
decided on #424, OpenProject's forms are reads that go over POST (a dry run
that saves nothing). An empty answer to one is the same Internal error naming
OPENPROJECT_URL as an empty answer to a GET, and never says that a change
may have been made.
"""

import re

import pytest
from aioresponses import aioresponses
from fastmcp.exceptions import ToolError

from openproject_mcp.client import OpenProjectClient, UnreadableAnswer

BASE = "https://op.test"
API = f"{BASE}/api/v3"

# A success answer with no body, as a 201 or a 200 can carry.
EMPTY = [(200, ""), (201, ""), (204, ""), (200, "  \n")]


@pytest.fixture
async def client():
    async with OpenProjectClient(f"{BASE}/", "secret-key") as c:
        yield c


@pytest.fixture
def http():
    with aioresponses() as mocked:
        yield mocked


def _posts(http):
    """The URLs POSTed to, in the order made."""
    return [
        str(url)
        for (method, url), calls in http.requests.items()
        for _ in calls
        if method == "POST"
    ]


# --- A: form reads ------------------------------------------------------------

# Every form op-mcp reads: (gateway call, the form's URL).
FORM_READS = [
    pytest.param(
        lambda c: c.get_work_package_form(5, current={"id": 5, "lockVersion": 2}),
        f"{API}/work_packages/5/form",
        id="work-package-form",
    ),
    pytest.param(
        lambda c: c.get_create_form("tasks"),
        f"{API}/projects/tasks/work_packages/form",
        id="create-form",
    ),
    pytest.param(
        lambda c: c.get_create_form("tasks", scope="workspaces"),
        f"{API}/workspaces/tasks/work_packages/form",
        id="create-form-workspaces",
    ),
    pytest.param(
        lambda c: c.get_time_entry_activities(work_package_id=5),
        f"{API}/time_entries/form",
        id="time-entry-form",
    ),
    pytest.param(
        lambda c: c.create_work_package({"project": 1, "type": 2, "subject": "S"}),
        f"{API}/work_packages/form",
        id="create-work-package-form",
    ),
]


@pytest.mark.parametrize("status,body", EMPTY)
@pytest.mark.parametrize("call,url", FORM_READS)
async def test_an_empty_answer_to_a_form_read_names_the_address(
    client, http, call, url, status, body
):
    """As for a GET (#203): an error naming the setting and the extension's
    field. A form saves nothing, so nothing is to be checked before a retry,
    and a create whose form came back empty is never sent."""
    http.post(url, status=status, body=body)
    with pytest.raises(UnreadableAnswer) as exc:
        await call(client)
    text = str(exc.value)
    assert text.startswith(f"The answer to POST {url} (HTTP {status}, ")
    assert "is empty" in text
    assert "OPENPROJECT_URL" in text
    assert '"OpenProject address"' in text
    assert "before retrying" not in text
    assert _posts(http) == [url]  # no create after an empty form


@pytest.mark.parametrize("call,url", FORM_READS)
async def test_a_page_in_answer_to_a_form_read_changed_nothing(client, http, call, url):
    """A page in place of the form is an error naming the setting, as before
    #424, but no longer says the request may have changed something."""
    http.post(
        url,
        status=200,
        body="<html>Sign in</html>",
        headers={"Content-Type": "text/html"},
    )
    with pytest.raises(UnreadableAnswer) as exc:
        await call(client)
    text = str(exc.value)
    assert "OPENPROJECT_URL" in text
    assert "isn't OpenProject's JSON" in text
    assert "before retrying" not in text


async def test_a_form_is_still_read(client, http):
    """The form's answer as before: the activities it allows."""
    http.post(
        f"{API}/time_entries/form",
        payload={
            "_embedded": {
                "schema": {"activity": {"_embedded": {"allowedValues": [{"id": 3}]}}}
            }
        },
    )
    assert await client.get_time_entry_activities(project_id=4) == [{"id": 3}]


async def test_list_time_entry_activities_with_an_empty_form(client, http, tool_text):
    """The issue's example: "Unavailable" (no activities enabled) before;
    an Internal error naming OPENPROJECT_URL now."""
    http.post(f"{API}/time_entries/form", status=200, body="")
    with pytest.raises(ToolError) as exc:
        await tool_text("list_time_entry_activities", client, work_package_id=5)
    text = str(exc.value)
    assert text.startswith("Internal error: ")
    assert "is empty" in text
    assert "OPENPROJECT_URL" in text
    assert "before retrying" not in text


@pytest.mark.parametrize("arguments", [{"work_package_id": 5}, {"project_id": 4}])
async def test_allowed_values_with_an_empty_form(client, http, tool_text, arguments):
    """The edit form of a work package, and the create form of a project
    (OpenProject 15-16: no workspace endpoints in the spec)."""
    http.get(
        f"{API}/work_packages/5",
        payload={"id": 5, "lockVersion": 1, "_links": {}},
    )
    http.get(f"{API}/spec.json", payload={"paths": {}})
    http.post(re.compile(rf"{re.escape(API)}/.*form$"), status=200, body="")
    with pytest.raises(ToolError) as exc:
        await tool_text("get_work_package_allowed_values", client, **arguments)
    text = str(exc.value)
    assert text.startswith("Internal error: ")
    assert "is empty" in text
    assert "OPENPROJECT_URL" in text
    assert "before retrying" not in text


async def test_create_work_package_with_an_empty_form(client, http, tool_text):
    """Nothing was created: the error says so by not asking for a check."""
    http.post(f"{API}/work_packages/form", status=200, body="")
    with pytest.raises(ToolError) as exc:
        await tool_text(
            "create_work_package", client, project_id=1, subject="S", type_id=2
        )
    text = str(exc.value)
    assert text.startswith("Internal error: ")
    assert "OPENPROJECT_URL" in text
    assert "before retrying" not in text
    assert _posts(http) == [f"{API}/work_packages/form"]
