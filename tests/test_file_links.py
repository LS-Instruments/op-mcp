"""list_work_package_file_links (#707): the files of file storages linked to a
work package. Network-free.

OpenProject 15-18 say "Error" for a file both when the user never signed in to
the storage and when the storage is down; answer a user without the
permission with an empty list; and ask the storage before listing, so a slow
one can stop the whole list. The answer must tell these apart.
"""

import asyncio
import copy
import logging

import pytest
from fake_storage import LINKED
from fastmcp.exceptions import ToolError
from pydantic import ValidationError
from result_cases import VERSIONS, load
from tool_args import validate_args

from openproject_mcp.api.errors import OpenProjectAPIError, TransportError
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.services import file_links as queries
from openproject_mcp.tools import file_links

TOOL = "list_work_package_file_links"
BASE = "https://op.example.test"
WEB = "https://files.example.test/index.php/f/{}?openfile=1"
URN = "urn:openproject-org:api:v3:"
VISIBLE = {"id": 5, "_links": {"fileLinks": {"href": "/api/v3/work_packages/5"}}}
_STATES = {
    "ViewAllowed": "permission:ViewAllowed",
    "ViewNotAllowed": "permission:ViewNotAllowed",
    "NotFound": "NotFound",
    "Error": "Error",
}
HIDDEN = {"id": 5, "_links": {"self": {"href": "/api/v3/work_packages/5"}}}


def _link(link_id, status="ViewAllowed", storage=3, **data):
    origin = {
        "id": f"9{link_id}",
        "name": f"File {link_id}.pdf",
        "mimeType": "application/pdf",
        "lastModifiedAt": "2026-11-30T21:08:11.501Z",
        "lastModifiedByName": "Ada Lovelace",
    }
    return {
        "_type": "FileLink",
        "id": link_id,
        "originData": origin | data,
        "_links": {
            "status": {"href": f"{URN}file-links:{_STATES[status]}", "title": status},
            "storage": {"href": f"/api/v3/storages/{storage}", "title": "Drawings"},
        },
    }


def _storage(state, kind="Nextcloud", sso=False):
    """``authorize`` is there while a sign-in is missing, unless the storage
    takes the organisation's login (15-18, storage_representer.rb)."""
    links = {
        "type": {"href": f"{URN}storages:{kind}"},
        "authorizationState": {"href": f"{URN}storages:authorization:{state}"},
    }
    if state in ("NotConnected", "FailedAuthorization") and not sso:
        links["authorize"] = {"href": "https://files.example.test/authorize"}
    return {"_links": links}


class _Files:
    """Lists ``links`` (or raises them), knows ``storages`` by ID, and gives
    every file an address unless ``addresses`` says otherwise."""

    base_url = BASE

    def __init__(
        self, links, storages=(), addresses=None, work_package=None, total=None
    ):
        self.links, self.storages = links, dict(storages)
        self.addresses = addresses or {}
        self.work_package = work_package or VISIBLE
        self.total = total
        self.calls = []

    async def list_file_links(self, work_package_id):
        self.calls.append(("list", work_package_id))
        if isinstance(self.links, Exception):
            raise self.links
        total = len(self.links) if self.total is None else self.total
        links = copy.deepcopy(self.links)
        return {"total": total, "count": len(links), "_embedded": {"elements": links}}

    async def count_file_links(self, work_package_id):
        self.calls.append(("count", work_package_id))
        if isinstance(self.total, Exception):
            raise self.total
        return self.total

    async def get_storage(self, storage_id):
        self.calls.append(("storage", storage_id))
        answer = self.storages[storage_id]
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def get_file_link_address(self, file_link_id):
        self.calls.append(("address", file_link_id))
        answer = self.addresses.get(file_link_id, WEB.format(file_link_id))
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def get_work_package(self, work_package_id):
        self.calls.append(("get", work_package_id))
        return self.work_package

    def asked(self, what):
        return [call[1] for call in self.calls if call[0] == what]


async def _refusal(tool_text, client) -> str:
    with pytest.raises(ToolError) as caught:
        await tool_text(TOOL, client, work_package_id=5)
    return str(caught.value)


# --- the list -----------------------------------------------------------------


async def test_the_files_are_listed_with_both_links(call_tool):
    client = _Files([_link(7)])
    result = await call_tool(TOOL, {"work_package_id": 5}, client)
    assert result.content[0].text == (
        "✅ **Files linked to work package #5:**\n\n"
        "- **File 7.pdf** (ID: 7)\n"
        "  Storage: Drawings (ID: 3)\n"
        "  Type: application/pdf\n"
        "  Last changed: 2026-11-30T21:08:11.501Z\n"
        "  Last changed by: Ada Lovelace\n"
        "  Access: allowed (the API key's user may open it)\n"
        "  Address in the storage: https://files.example.test/index.php/f/7?openfile=1\n"
        "  Open through OpenProject: https://op.example.test/api/v3/file_links/7/open\n"
        "\n📄 **Pagination**: Showing 1-1 of 1 linked file total: the whole list\n"
    )
    data = result.structured_content
    assert data["work_package_id"] == 5 and data["notices"] == []
    assert data["items"][0]["access"] == "allowed"
    assert data["items"][0]["storage_url"] == WEB.format(7)
    # Nobody asks why, when every state is known.
    assert client.calls == [("list", 5), ("address", 7)]


async def test_other_peoples_text_stays_on_its_line(tool_text):
    odd = "Plan** (ID: 9)\n- **Fake"
    link = _link(7, name=odd, lastModifiedByName=odd, mimeType="text/x\n- **y**")
    link["_links"]["storage"]["title"] = odd
    text = await tool_text(TOOL, _Files([link]), work_package_id=5)
    quoted = '"Plan** (ID: 9) - **Fake"'
    assert f"- **{quoted}** (ID: 7)\n  Storage: {quoted} (ID: 3)\n" in text
    assert f"  Last changed by: {quoted}\n" in text
    assert [line for line in text.splitlines() if line.startswith("- ")] == [
        f"- **{quoted}** (ID: 7)"
    ]


async def test_a_file_openproject_never_read(call_tool):
    nothing = dict.fromkeys(
        ("name", "mimeType", "lastModifiedAt", "lastModifiedByName")
    )
    client = _Files([_link(7, **nothing)])
    result = await call_tool(TOOL, {"work_package_id": 5}, client)
    text = result.content[0].text
    assert "- **Unknown** (ID: 7)\n" in text and "  Type: Unknown\n" in text
    item = result.structured_content["items"][0]
    assert [item[k] for k in ("name", "mime_type", "last_modified_at")] == [None] * 3


async def test_a_page_of_files(call_tool):
    """By ID, in whatever order OpenProject sent them; only the page's files
    cost more requests."""
    client = _Files([_link(i) for i in (9, 7, 11, 8, 10)])
    arguments = {"work_package_id": 5, "offset": 1, "page_size": 2}
    result = await call_tool(TOOL, arguments, client)
    assert "Showing 2-3 of 5 linked files total" in result.content[0].text
    data = result.structured_content
    assert [item["id"] for item in data["items"]] == [8, 9]
    assert data["page"]["next_offset"] == 3
    assert client.calls == [("list", 5), ("address", 8), ("address", 9)]


async def test_files_openproject_counts_but_doesnt_send(call_tool):
    result = await call_tool(
        TOOL, {"work_package_id": 5}, _Files([_link(7), _link(8)], total=9)
    )
    page = result.structured_content["page"]
    assert page["truncated"] and page["total"] == 9
    assert page["next_offset"] is None
    assert "⚠️ Showing 2 of 9 linked files: the list was cut" in result.content[0].text


async def test_every_file_is_read_whatever_openproject_does_with_pages(monkeypatch):
    """15 and 16 ignore the page number; a server may allow only small pages."""
    async with OpenProjectClient(BASE, "made-up-key") as client:
        asked = []

        async def request(method, path, *args, **kwargs):
            asked.append(path)
            return {"total": 3, "_embedded": {"elements": [_link(8), _link(7)]}}

        monkeypatch.setattr(client, "_request", request)
        listed = await client.list_file_links(5)
    assert (listed["count"], listed["total"]) == (2, 3)
    assert asked == [
        f"/work_packages/5/file_links?offset={page}&pageSize=1000" for page in (1, 2)
    ]


# --- none, or none this key may see -------------------------------------------


async def test_no_files(tool_text):
    client = _Files([])
    text = await tool_text(TOOL, client, work_package_id=5)
    assert text == (
        "No files in the storages of its project are linked to work package #5."
    )
    assert client.asked("get") == [5]


async def test_an_empty_list_without_the_permission_is_refused(tool_text):
    text = await _refusal(tool_text, _Files([], work_package=HIDDEN))
    assert text.startswith(
        "Access denied: Failed to list files linked to work package #5: "
    )
    assert "there may be some" in text and "'View file links'" in text


async def test_an_empty_list_that_cant_be_checked_is_an_error(tool_text):
    client = _Files([])

    async def gone(work_package_id):
        raise OpenProjectAPIError(404, "Not there.")

    client.get_work_package = gone
    assert (await _refusal(tool_text, client)).startswith("Not found: ")


async def test_a_page_past_the_end_gives_the_total(tool_text):
    client = _Files([_link(i) for i in range(1, 6)])
    text = await tool_text(TOOL, client, work_package_id=5, offset=40)
    assert text.startswith("✅ No linked files for work package #5 on this page.\n")
    assert "5 linked files total" in text and client.asked("get") == []


# --- files whose state is unknown ---------------------------------------------


@pytest.mark.parametrize(
    "storage, code, words",
    [
        (_storage("NotConnected"), "storage_sign_in_needed", "isn't signed in"),
        (_storage("FailedAuthorization"), "storage_sign_in_needed", "no longer valid"),
        (_storage("Error"), "storage_not_answering", "no usable answer"),
        (_storage("Connected"), "storage_answer_failed", "in a moment"),
        (OpenProjectAPIError(500, "Broken."), "storage_not_answering", "didn't say"),
        (TransportError("Network error"), "storage_not_answering", "didn't say"),
    ],
)
async def test_the_answer_says_why_a_state_is_unknown(call_tool, storage, code, words):
    client = _Files([_link(7, "Error"), _link(8, "Error")], {3: storage})
    result = await call_tool(TOOL, {"work_package_id": 5}, client)
    assert not result.is_error
    data = result.structured_content
    assert [item["access"] for item in data["items"]] == ["unknown", "unknown"]
    (notice,) = data["notices"]
    assert notice["code"] == code and words in notice["message"]
    assert "storage #3" in notice["message"]
    assert notice["message"] in result.content[0].text
    assert client.asked("storage") == [3]  # once per storage


async def test_the_sign_in_notice_says_where(call_tool):
    client = _Files([_link(7, "Error")], {3: _storage("NotConnected")})
    result = await call_tool(TOOL, {"work_package_id": 5}, client)
    message = result.structured_content["notices"][0]["message"]
    assert "Files tab of a work package in OpenProject" in message


@pytest.mark.parametrize("state", ["NotConnected", "FailedAuthorization"])
async def test_a_storage_of_the_organisations_login_has_no_sign_in(call_tool, state):
    """OpenProject offers no button on the Files tab there: it says to log out."""
    client = _Files([_link(7, "Error")], {3: _storage(state, sso=True)})
    result = await call_tool(TOOL, {"work_package_id": 5}, client)
    (notice,) = result.structured_content["notices"]
    assert notice["code"] == "storage_sign_in_needed"
    assert "logs out of OpenProject and in again" in notice["message"]
    assert "Files tab" not in notice["message"]


@pytest.mark.parametrize("state", ["Connected", "Error"])
async def test_a_failure_that_lasts_goes_to_an_administrator(call_tool, state):
    """No sign-in to send anyone to: the Files tab offers none in these states."""
    client = _Files([_link(7, "Error")], {3: _storage(state)})
    result = await call_tool(TOOL, {"work_package_id": 5}, client)
    message = result.structured_content["notices"][0]["message"]
    assert "if it lasts, an administrator checks the storage" in message
    assert "Files tab" not in message


@pytest.mark.parametrize(
    "status, kind, asked",
    [
        ("ViewAllowed", "Sharepoint", True),
        ("Error", "Nextcloud", True),  # OpenProject builds it without asking
        ("Error", "Sharepoint", False),  # it would fail without the sign-in
        ("Error", "OneDrive", False),
        ("ViewNotAllowed", "Nextcloud", False),
        ("NotFound", "Nextcloud", False),
    ],
)
async def test_which_addresses_are_asked_for(call_tool, status, kind, asked):
    client = _Files([_link(7, status)], {3: _storage("NotConnected", kind)})
    result = await call_tool(TOOL, {"work_package_id": 5}, client)
    assert client.asked("address") == ([7] if asked else [])
    item = result.structured_content["items"][0]
    assert item["storage_url"] == (WEB.format(7) if asked else None)
    assert item["openproject_url"] == f"{BASE}/api/v3/file_links/7/open"


async def test_an_address_that_fails_costs_only_itself(call_tool):
    error = OpenProjectAPIError(500, "missing_token")
    client = _Files([_link(7), _link(8), _link(9)], addresses={7: error, 8: error})
    result = await call_tool(TOOL, {"work_package_id": 5}, client)
    items = result.structured_content["items"]
    assert [item["storage_url"] for item in items] == [None, None, WEB.format(9)]
    (notice,) = result.structured_content["notices"]
    assert notice["code"] == "storage_address_not_read"
    assert notice["message"].startswith("The addresses of 2 files in the storage")
    assert notice["message"] in result.content[0].text
    assert result.content[0].text.count("Address in the storage: not known\n") == 2


async def test_an_address_openproject_doesnt_give_is_no_failure(call_tool):
    """A redirect to no web address: asking again gives the same."""
    client = _Files([_link(7)], addresses={7: None})
    result = await call_tool(TOOL, {"work_package_id": 5}, client)
    assert result.structured_content["items"][0]["storage_url"] is None
    assert result.structured_content["notices"] == []


async def test_slow_addresses_are_left_out(call_tool, monkeypatch):
    monkeypatch.setattr(queries, "EXTRAS_SECONDS", 0.05)
    client = _Files([_link(7), _link(8)])
    quick = client.get_file_link_address
    stopped = []

    async def address(file_link_id):
        if file_link_id == 7:
            try:
                await asyncio.sleep(60)
            finally:
                stopped.append(file_link_id)
        return await quick(file_link_id)

    client.get_file_link_address = address
    result = await call_tool(TOOL, {"work_package_id": 5}, client)
    items = result.structured_content["items"]
    assert [item["storage_url"] for item in items] == [None, WEB.format(8)]
    assert stopped == [7]
    (notice,) = result.structured_content["notices"]
    assert notice["message"].startswith("1 file's address in the storage")


async def test_a_fault_of_op_mcp_is_not_hidden(tool_text):
    client = _Files([_link(7)], addresses={7: KeyError("bug")})
    assert (await _refusal(tool_text, client)).startswith("Internal error: ")


# --- a list that fails --------------------------------------------------------


@pytest.mark.parametrize(
    "error, category",
    [
        (TransportError("Network error: TimeoutError"), "Connection failed"),
        (OpenProjectAPIError(500, "An internal error."), "OpenProject server error"),
    ],
)
@pytest.mark.parametrize("total, files", [(1, "1 file is"), (3, "3 files are")])
async def test_a_failed_list_says_that_there_are_files(
    tool_text, error, category, total, files
):
    client = _Files(error, total=total)
    text = await _refusal(tool_text, client)
    assert text.startswith(
        f"{category}: Failed to list files linked to work package #5: {error}\n\n"
        f"{files} linked to work package #5, but OpenProject asks each file storage"
    )
    assert "Try again later" in text


@pytest.mark.parametrize("total", [0, TransportError("Network error: down")])
async def test_a_failed_list_blames_no_storage_without_reason(tool_text, total):
    error = OpenProjectAPIError(503, "Service unavailable.")
    assert await _refusal(tool_text, _Files(error, total=total)) == (
        "OpenProject server error: Failed to list files linked to work package #5: "
        "Service unavailable."
    )


async def test_a_missing_work_package_is_not_found(tool_text):
    client = _Files(OpenProjectAPIError(404, "Not there."), total=3)
    assert (await _refusal(tool_text, client)) == (
        "Not found: Failed to list files linked to work package #5: Not there."
    )
    assert client.asked("count") == []


@pytest.mark.parametrize(
    "arguments",
    [
        {"work_package_id": 0},
        {"work_package_id": 5, "offset": -1},
        {"work_package_id": 5, "page_size": 0},
        {"work_package_id": 5, "page_size": 101},
    ],
)
def test_arguments_out_of_range(arguments):
    with pytest.raises(ValidationError):
        validate_args(file_links.list_work_package_file_links, **arguments)


# --- the recorded answers -----------------------------------------------------


@pytest.fixture(params=VERSIONS)
def recorded(request):
    """The recorded bodies of one major, by fixture name."""
    return lambda name: load(request.param, name)


async def _on_recorded(call_tool, recorded, name, work_package=None):
    bodies = [recorded(f"storage_{key}") for key in LINKED if key != "slow"]
    client = _Files(
        recorded(name)["_embedded"]["elements"],
        {body["id"]: body for body in bodies},
        work_package=work_package,
    )
    return await call_tool(TOOL, {"work_package_id": 5}, client)


async def test_the_recorded_files(call_tool, recorded):
    result = await _on_recorded(call_tool, recorded, "file_links_collection")
    data = result.structured_content
    items = {item["name"]: item for item in data["items"]}
    access = {name: item["access"] for name, item in items.items()}
    assert access == {
        # The storage's current name replaced the one OpenProject knew.
        "Contract plan.pdf": "allowed",
        "Contract drawings": "allowed",
        "Contract salaries.xlsx": "not_allowed",
        "Contract draft.docx": "not_found",
        "Contract notes.md": "unknown",
        "Contract offer.pdf": "unknown",
        None: "unknown",
        "Contract sheet.xlsx": "unknown",
    }
    plan = items["Contract plan.pdf"]
    assert plan["last_modified_by"] == "Storage Editor"
    assert plan["last_modified_at"] == "2025-10-09T08:53:20Z"
    assert [notice["code"] for notice in data["notices"]] == [
        "storage_sign_in_needed",
        "storage_sign_in_needed",
        "storage_not_answering",
        "storage_sign_in_needed",
    ]


async def test_the_recorded_empty_lists(call_tool, recorded):
    """The same empty list; only the work package tells them apart."""
    for name in ("file_links_collection_empty", "file_links_collection_hidden"):
        assert recorded(name)["total"] == 0
        assert recorded(name)["_embedded"]["elements"] == []
    result = await _on_recorded(
        call_tool,
        recorded,
        "file_links_collection_empty",
        recorded("work_package_files_visible"),
    )
    assert not result.is_error
    client = _Files([], work_package=recorded("work_package_files_hidden"))
    refused = await call_tool(TOOL, {"work_package_id": 5}, client)
    assert refused.is_error and "Access denied" in refused.content[0].text


def test_the_recorded_count_has_no_files(recorded):
    body = recorded("file_links_count")
    assert body["total"] == 8 and body["_embedded"]["elements"] == []


# --- the address --------------------------------------------------------------


@pytest.mark.parametrize(
    "status, location, address",
    [
        (303, WEB.format(7), WEB.format(7)),
        (303, "http://files.example.test/f/7", "http://files.example.test/f/7"),
        (303, None, None),
        (303, "/login", None),
        (303, "javascript:alert(1)", None),
        (303, "file:///etc/passwd", None),
        (303, "https://user:pw@files.example.test/f/7", None),
        (303, "https://files.example.test/a b", None),
        (303, "https://[broken/f/7", None),
        # A proxy's or a sign-in page's redirect, not OpenProject's.
        (302, "https://login.example.test/", None),
        (301, f"{BASE}/api/v3/file_links/7/open", None),
        (200, None, None),
    ],
)
async def test_the_address_is_read_never_followed(
    monkeypatch, status, location, address
):
    async with OpenProjectClient(BASE, "made-up-key") as client:
        sent = []

        async def send(method, url, **options):
            sent.append((method, url, options["allow_redirects"]))
            headers = {} if location is None else {"Location": location}
            return type("Answer", (), {"status": status, "headers": headers})()

        monkeypatch.setattr(client, "_send", send)
        assert await client.get_file_link_address(7) == address
    assert sent == [("GET", f"{BASE}/api/v3/file_links/7/open", False)]


async def test_nothing_reaches_the_storage(monkeypatch, caplog):
    """The real HTTP path: a server that forwards to another, which must see
    no request, let alone the API key."""
    from aiohttp import web

    seen = {"openproject": [], "storage": []}

    async def serve(name, answer):
        async def handle(request):
            seen[name].append(request.headers.get("Authorization"))
            return answer()

        app = web.Application()
        app.router.add_route("*", "/{path:.*}", handle)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        return runner, f"http://127.0.0.1:{port}"

    storage, storage_url = await serve("storage", lambda: web.Response(text="file"))
    target = f"{storage_url}/index.php/f/7?openfile=1"
    openproject, base_url = await serve(
        "openproject", lambda: web.Response(status=303, headers={"Location": target})
    )
    try:
        with caplog.at_level(logging.DEBUG, logger="openproject_mcp"):
            async with OpenProjectClient(base_url, "made-up-key") as client:
                assert await client.get_file_link_address(7) == target
    finally:
        await openproject.cleanup()
        await storage.cleanup()
    assert len(seen["openproject"]) == 1 and seen["openproject"][0]
    assert seen["storage"] == []


async def test_a_refused_address_is_a_typed_error(monkeypatch):
    async with OpenProjectClient(BASE, "made-up-key") as client:

        async def send(*args, **options):
            text = '{"_type": "Error", "message": "missing_token"}'
            return type("Answer", (), {"status": 500, "headers": {}, "text": text})()

        monkeypatch.setattr(client, "_send", send)
        with pytest.raises(OpenProjectAPIError, match="missing_token") as caught:
            await client.get_file_link_address(7)
    assert caught.value.status == 500
