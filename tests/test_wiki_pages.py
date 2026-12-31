"""Wiki pages and their attachments (#539): get_wiki_page, and
upload_attachment with wiki_page_id. Network-free.

What the live checks of #571 found on OpenProject 15-18, which the recorded
responses (tests/contract/fixtures/<major>/wiki_page*.json, #575) hold:
``GET /wiki_pages/{id}`` gives the title, the project and every attachment,
embedded, but no text and no slug; a file is attached with the same
multipart upload as a work package's; a page the API key's user can't see,
one in a project they aren't a member of included, answers 404.
tests/test_integration_wiki_pages.py checks it on every supported major.
"""

import copy
import json
from pathlib import Path

import pytest
from fastmcp.exceptions import ToolError
from pydantic import ValidationError
from tool_args import args_model, validate_args

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.mapping import attachments as attachments_mapping
from openproject_mcp.tools import attachments as attachments_tools
from openproject_mcp.tools.attachments import (
    WIKI_PAGE_ID_HELP,
    WIKI_PAGE_NOT_FOUND_HINT,
)

FIXTURES = Path(__file__).resolve().parent / "contract" / "fixtures"
MAJORS = sorted((d.name for d in FIXTURES.iterdir() if d.is_dir()), key=int)


def _recorded(major, name):
    return json.loads((FIXTURES / major / f"{name}.json").read_text(encoding="utf-8"))[
        "body"
    ]


def _page_with_its_file(major):
    """The recorded page with the file the recorder attached to it after
    reading the page: the elements of its recorded attachments collection,
    embedded as OpenProject embeds them."""
    page = _recorded(major, "wiki_page")
    collection = _recorded(major, "wiki_page_attachments_collection")
    page["_embedded"]["attachments"] = collection
    return page


class _Client:
    """A client with the wiki page methods; each records its call."""

    def __init__(self, page=None, uploaded=None, fail_with=None):
        self.page = page
        self.uploaded = uploaded
        self.fail_with = fail_with
        self.calls = []

    async def get_wiki_page(self, wiki_page_id):
        self.calls.append(("get_wiki_page", wiki_page_id))
        if self.fail_with:
            raise self.fail_with
        return copy.deepcopy(self.page)

    async def upload_wiki_page_attachment(self, **kwargs):
        self.calls.append(("upload_wiki_page_attachment", kwargs))
        if self.fail_with:
            raise self.fail_with
        return copy.deepcopy(self.uploaded)

    async def upload_attachment(self, **kwargs):
        self.calls.append(("upload_attachment", kwargs))
        return copy.deepcopy(self.uploaded)


# --- get_wiki_page ------------------------------------------------------------


@pytest.mark.parametrize("major", MAJORS)
async def test_a_recorded_page_with_its_file(call_tool, major):
    """Over MCP, so the client validates the result against the tool's
    output schema (ADR 0002), on every recorded major."""
    page = _page_with_its_file(major)
    result = await call_tool(
        "get_wiki_page", {"wiki_page_id": page["id"]}, _Client(page=page)
    )
    data = result.structured_content
    assert data["id"] == page["id"]
    assert data["title"] == "Contract report"
    assert data["project"]["id"] == int(
        page["_links"]["project"]["href"].split("/")[-1]
    )
    assert data["project"]["name"] == page["_links"]["project"]["title"]
    (attachment,) = data["attachments"]
    assert attachment["file_name"] == "contract-report.md"
    # A Markdown file sent as text/markdown is stored as text/plain (#571).
    assert attachment["content_type"] == "text/plain"
    assert attachment["status"] == "uploaded"
    assert attachment["container"] == {"id": page["id"], "name": "Contract report"}
    assert attachment["container_kind"] == "wiki_page"


@pytest.mark.parametrize("major", MAJORS)
def test_a_recorded_page_without_files(major):
    page = attachments_mapping.wiki_page(_recorded(major, "wiki_page"))
    assert page.title == "Contract report"
    assert page.attachments == []


async def test_the_text_states_every_fact(tool_text):
    page = _page_with_its_file("18")
    (file,) = page["_embedded"]["attachments"]["_embedded"]["elements"]
    text = await tool_text("get_wiki_page", _Client(page=page), wiki_page_id=4)
    assert text == (
        "✅ **Wiki page #4: Contract report**\n\n"
        f"Project: {page['_links']['project']['title']} (ID: 3)\n\n"
        "**Attachments (1):**\n\n"
        "- **contract-report.md** (ID: 3)\n"
        "  Size: 18 bytes | Type: text/plain\n"
        "  Description: Contract attachment description\n"
        "  Author: OpenProject Admin (ID: 4)\n"
        f"  Created: {file['createdAt']}\n"
        "  Status: uploaded\n"
        "  Attached to: wiki_page #4 Contract report\n\n"
    )


async def test_a_page_without_files_says_so(tool_text):
    page = _recorded("18", "wiki_page")
    text = await tool_text("get_wiki_page", _Client(page=page), wiki_page_id=4)
    assert text == (
        "✅ **Wiki page #4: Contract report**\n\n"
        f"Project: {page['_links']['project']['title']} (ID: 3)\n"
        "Attachments: none\n"
    )


async def test_a_page_it_cant_see_names_the_membership(tool_text):
    """OpenProject answers 404, not 403, for a page in a project the user
    isn't a member of (#571): the error says so."""
    fake = _Client(fail_with=OpenProjectAPIError(404, "Not found."))
    with pytest.raises(ToolError) as caught:
        await tool_text("get_wiki_page", fake, wiki_page_id=9)
    text = str(caught.value)
    assert text.startswith("Not found: Failed to get wiki page #9: ")
    assert text.endswith(WIKI_PAGE_NOT_FOUND_HINT)


async def test_another_error_keeps_its_category(tool_text):
    fake = _Client(fail_with=OpenProjectAPIError(403, "Forbidden."))
    with pytest.raises(
        ToolError, match=r"^Access denied: Failed to get wiki page #9: "
    ):
        await tool_text("get_wiki_page", fake, wiki_page_id=9)


@pytest.mark.parametrize("value", [0, -1])
def test_the_page_id_is_positive(value):
    with pytest.raises(ValidationError):
        validate_args(attachments_tools.get_wiki_page, wiki_page_id=value)


async def test_a_page_without_its_project_link_is_an_internal_error(tool_text):
    page = _recorded("18", "wiki_page")
    page["_links"]["project"] = {"href": None}
    with pytest.raises(ToolError, match=r"^Internal error: "):
        await tool_text("get_wiki_page", _Client(page=page), wiki_page_id=4)


def test_the_descriptions_say_where_to_find_the_id():
    """The page's ID is in the Watch link of its menu, or an attachment's
    container (#571)."""
    assert "/wiki_pages/" in WIKI_PAGE_ID_HELP
    assert "Watch" in WIKI_PAGE_ID_HELP
    assert "get_attachment" in WIKI_PAGE_ID_HELP
    assert "container (kind wiki_page)" in WIKI_PAGE_ID_HELP
    for tool, parameter in (
        (attachments_tools.get_wiki_page, "wiki_page_id"),
        (attachments_tools.upload_attachment, "wiki_page_id"),
    ):
        fields = args_model(tool).model_fields
        assert WIKI_PAGE_ID_HELP in (fields[parameter].description or "")


# --- upload_attachment(wiki_page_id=...) -------------------------------------


@pytest.fixture
def report(tmp_path):
    path = tmp_path / "contract-report.md"
    path.write_bytes(b"# Contract report\n")
    return path


async def test_a_file_is_attached_to_a_wiki_page(tool_text, call_tool, report):
    uploaded = _recorded("18", "wiki_page_attachment_uploaded")
    fake = _Client(uploaded=uploaded)
    text = await tool_text(
        "upload_attachment",
        fake,
        file_path=str(report),
        wiki_page_id=4,
        description="Contract attachment description",
    )
    assert fake.calls == [
        (
            "upload_wiki_page_attachment",
            {
                "wiki_page_id": 4,
                "file_content": b"# Contract report\n",
                "file_name": "contract-report.md",
                "description": "Contract attachment description",
                "content_type": "text/markdown",
            },
        )
    ]
    assert text.endswith(
        "**Type**: text/plain\n"
        "**Description**: Contract attachment description\n"
        "**Author**: OpenProject Admin (ID: 4)\n"
        f"**Created**: {uploaded['createdAt']}\n"
        "**Status**: uploaded\n"
        "**Attached to**: wiki_page #4 Contract report\n"
    )
    result = await call_tool(
        "upload_attachment",
        {"file_path": str(report), "wiki_page_id": 4},
        _Client(uploaded=uploaded),
    )
    assert result.structured_content["container"] == {
        "id": 4,
        "name": "Contract report",
    }
    assert result.structured_content["container_kind"] == "wiki_page"


@pytest.mark.parametrize(
    ("ids", "why"),
    [
        (
            {"work_package_id": 7, "wiki_page_id": 4},
            "pass work_package_id or wiki_page_id, not both: a file is attached "
            "to one of them",
        ),
        (
            {},
            "work_package_id or wiki_page_id is required: pass the work package "
            "or the wiki page to attach the file to",
        ),
    ],
    ids=["both", "neither"],
)
async def test_exactly_one_container_is_given(tool_text, report, ids, why):
    fake = _Client()
    with pytest.raises(ToolError) as caught:
        await tool_text("upload_attachment", fake, file_path=str(report), **ids)
    assert str(caught.value) == (f"Invalid input: Failed to upload attachment: {why}")
    assert fake.calls == []


async def test_a_wiki_page_it_cant_see_names_the_membership(tool_text, report):
    fake = _Client(fail_with=OpenProjectAPIError(404, "Not found."))
    with pytest.raises(ToolError) as caught:
        await tool_text(
            "upload_attachment", fake, file_path=str(report), wiki_page_id=9
        )
    text = str(caught.value)
    assert text.startswith("Not found: Failed to upload attachment: ")
    assert text.endswith(WIKI_PAGE_NOT_FOUND_HINT)


async def test_a_read_only_role_is_access_denied(tool_text, report):
    """The Reader role gets 403 MissingPermission on upload (#571)."""
    fake = _Client(fail_with=OpenProjectAPIError(403, "You are not authorized."))
    with pytest.raises(
        ToolError, match=r"^Access denied: Failed to upload attachment: "
    ):
        await tool_text(
            "upload_attachment", fake, file_path=str(report), wiki_page_id=4
        )


async def test_an_empty_answer_says_where_to_look(tool_text, report):
    fake = _Client(uploaded={})
    with pytest.raises(ToolError) as caught:
        await tool_text(
            "upload_attachment", fake, file_path=str(report), wiki_page_id=4
        )
    assert str(caught.value) == (
        'Internal error: OpenProject may have attached "contract-report.md" to '
        "wiki page #4, but its answer was empty. Look for it with get_wiki_page "
        "(wiki_page_id=4) before retrying."
    )


@pytest.mark.parametrize("value", [0, -1])
def test_the_upload_page_id_is_positive(value):
    with pytest.raises(ValidationError):
        validate_args(
            attachments_tools.upload_attachment, file_path="a.md", wiki_page_id=value
        )


def test_the_work_package_is_no_longer_required():
    """Optional now that a wiki page can take the file instead: a widening,
    not a breaking change (docs/versioning.md)."""
    model = validate_args(
        attachments_tools.upload_attachment, file_path="a.md", wiki_page_id=4
    )
    assert model.work_package_id is None
