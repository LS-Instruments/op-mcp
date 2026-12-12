"""Wiki pages and their attachments against a real OpenProject (#539).

What the live checks of #571 found on 15-18, locked in on every supported
major:

- get_wiki_page reads a page's title, project and attachments;
- upload_attachment(wiki_page_id=...) attaches a file with the same multipart
  upload as a work package's (17's and 18's /prepare isn't needed), and a
  Markdown file is stored as text/plain;
- get_attachment gives the page the file is on as its container (kind
  wiki_page), download_attachment gives
  its bytes and delete_attachment removes it;
- a user who isn't a member of the page's project gets Not found, which says
  so, and a Reader gets Access denied on an upload.

The API can't create a wiki page, so each test makes one in the container
(rails runner), as tests/contract/record_fixtures.py does. Over MCP, so the
SDK client validates each result against the tool's listed output schema
(ADR 0002).

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_wiki_pages.py -m integration -v
"""

import asyncio
import json
import re
import secrets
from typing import Any

import openproject_container as oc
import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.tools.attachments import WIKI_PAGE_NOT_FOUND_HINT

pytestmark = pytest.mark.integration


@pytest.fixture
def call(openproject_target, call_tool):
    """call(tool, client=None, **arguments) -> (text, structured content);
    an error result raises ToolError with its text."""

    async def run(name: str, client: Any = None, /, **arguments: Any):
        result = await call_tool(name, arguments, client or openproject_target.client)
        text = result.content[0].text
        if result.is_error:
            raise ToolError(text)
        return text, result.structured_content

    return run


def _create_wiki_page(instance, project_id: int, title: str) -> int:
    """A wiki page in the project, its wiki module switched on: the API can't
    create one."""
    ruby = f"""
project = Project.find({int(project_id)})
project.enabled_module_names = (project.enabled_module_names + ['wiki']).uniq
project.save!
wiki = project.reload.wiki || Wiki.create!(project: project, start_page: 'Wiki')
page = WikiPage.create!(wiki: wiki, title: {json.dumps(title)}, text: 'Round report', author: User.find_by(login: 'admin'))
puts 'WIKI_PAGE=' + page.id.to_s
"""
    result = oc.rails_runner(instance.container, ruby)
    match = re.search(r"^WIKI_PAGE=(\d+)$", result.stdout, re.M)
    if not match:
        raise oc.OpenProjectHarnessError(
            f"could not create a wiki page: {result.stdout[-300:]} "
            f"{result.stderr[-300:]}"
        )
    return int(match.group(1))


@pytest.fixture
async def wiki_page(openproject_instance, openproject_target) -> int:
    if openproject_instance is None or not openproject_instance.container:
        pytest.skip("needs the disposable container (creates a wiki page)")
    title = f"Round report {secrets.token_hex(3)}"
    return await asyncio.to_thread(
        _create_wiki_page, openproject_instance, openproject_target.project_id, title
    )


async def test_a_file_on_a_wiki_page_end_to_end(
    openproject_target, call, wiki_page, tmp_path
):
    _, page = await call("get_wiki_page", wiki_page_id=wiki_page)
    assert page["id"] == wiki_page
    assert page["title"].startswith("Round report ")
    assert page["project"]["id"] == openproject_target.project_id
    assert page["attachments"] == []

    report = tmp_path / "round-report.md"
    report.write_bytes(b"# Round report\n\nAll green.\n")
    text, uploaded = await call(
        "upload_attachment",
        file_path=str(report),
        wiki_page_id=wiki_page,
        description="The round's report",
    )
    assert uploaded["file_name"] == "round-report.md"
    assert uploaded["content_type"] == "text/plain"  # sent as text/markdown
    assert uploaded["status"] == "uploaded"
    assert uploaded["description"] == "The round's report"
    assert uploaded["container"] == {"id": wiki_page, "name": page["title"]}
    assert uploaded["container_kind"] == "wiki_page"
    assert f"**Attached to**: wiki_page #{wiki_page} " in text

    _, page = await call("get_wiki_page", wiki_page_id=wiki_page)
    assert [a["id"] for a in page["attachments"]] == [uploaded["id"]]

    _, read = await call("get_attachment", attachment_id=uploaded["id"])
    assert read == uploaded

    _, downloaded = await call("download_attachment", attachment_id=uploaded["id"])
    assert downloaded["text"] == "# Round report\n\nAll green.\n"
    assert downloaded["truncated"] is False

    await call("delete_attachment", attachment_id=uploaded["id"])
    _, page = await call("get_wiki_page", wiki_page_id=wiki_page)
    assert page["attachments"] == []
    with pytest.raises(ToolError, match=r"^Not found: "):
        await call("get_attachment", attachment_id=uploaded["id"])


async def test_who_may_read_and_attach(
    openproject_instance, openproject_target, call, wiki_page, tmp_path
):
    """Not a member of a private project: Not found, which names the
    membership (OpenProject answers 404, not 403). A Reader reads the page,
    but its upload is refused (403 MissingPermission)."""
    from openproject_mcp.client import OpenProjectClient

    # A public project's wiki is readable without membership: the 404 holds
    # for a private one only, and the scratch project doesn't say which it is.
    project_path = f"/projects/{openproject_target.project_id}"
    openproject_instance.request("PATCH", project_path, {"public": False})
    report = tmp_path / "refused.md"
    report.write_bytes(b"refused\n")
    user = await asyncio.to_thread(openproject_instance.create_user_with_token)
    as_user = OpenProjectClient(openproject_instance.url, user["api_key"])
    try:
        for tool, arguments in (
            ("get_wiki_page", {"wiki_page_id": wiki_page}),
            (
                "upload_attachment",
                {"file_path": str(report), "wiki_page_id": wiki_page},
            ),
        ):
            with pytest.raises(ToolError) as caught:
                await call(tool, as_user, **arguments)
            assert str(caught.value).startswith("Not found: "), caught.value
            assert str(caught.value).endswith(WIKI_PAGE_NOT_FOUND_HINT)

        roles = {
            r["name"]: r["id"]
            for r in openproject_instance.request("GET", "/roles")["_embedded"][
                "elements"
            ]
        }
        openproject_instance.request(
            "POST",
            "/memberships",
            {
                "_links": {
                    "principal": {"href": f"/api/v3/users/{user['id']}"},
                    "project": {
                        "href": f"/api/v3/projects/{openproject_target.project_id}"
                    },
                    "roles": [{"href": f"/api/v3/roles/{roles['Reader']}"}],
                }
            },
        )
        _, page = await call("get_wiki_page", as_user, wiki_page_id=wiki_page)
        assert page["id"] == wiki_page
        with pytest.raises(ToolError, match=r"^Access denied: Failed to upload "):
            await call(
                "upload_attachment",
                as_user,
                file_path=str(report),
                wiki_page_id=wiki_page,
            )
    finally:
        await as_user.aclose()
    _, page = await call("get_wiki_page", wiki_page_id=wiki_page)
    assert page["attachments"] == []
