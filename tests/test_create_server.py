"""create_server: each server is built whole, with its own client (#274) and
settings (#279)."""

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

import openproject_mcp.server as server
from openproject_mcp import local_files
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.settings import ServerSettings, Settings


class _Client:
    closed = False

    async def aclose(self):
        self.closed = True

    async def check_permissions(self):
        return {"id": 5, "name": "Ada Lovelace", "login": "ada", "admin": False}


async def test_servers_share_no_registrations():
    first, second = server.create_server(), server.create_server()
    assert not set(map(id, first.providers)) & set(map(id, second.providers))
    names = [t.name for t in await first.list_tools()]
    assert names == [t.name for t in await second.list_tools()]
    assert names == [t.name for t in await server.mcp.list_tools()]


async def test_a_given_client_is_the_tools_and_is_not_closed(monkeypatch):
    fake = _Client()
    monkeypatch.setattr(server, "_client", None)
    async with Client(server.create_server(client=fake)) as session:
        result = await session.call_tool("check_permissions", {})
    assert "Ada Lovelace" in result.content[0].text
    assert not fake.closed  # its owner closes it
    assert server._client is None  # the process-wide client is left alone


async def test_without_a_client_the_server_creates_one_from_its_settings(
    monkeypatch,
):
    settings = Settings(
        _env_file=None, openproject_url="https://given.example", openproject_api_key="k"
    )
    monkeypatch.setattr(server, "_client", None)
    async with Client(server.create_server(settings)) as session:
        await session.list_tools()
        created = server._client
        assert isinstance(created, OpenProjectClient)
        assert created.base_url == "https://given.example"
        opened = await created._get_session()  # as a tool's first request would
    assert opened.closed  # the server closed what it created at shutdown


async def test_every_server_serves_health():
    routes = server.create_server()._get_additional_http_routes()
    assert [getattr(route, "path", None) for route in routes] == ["/health"]


async def test_the_files_dir_of_its_settings_confines_a_given_clients_calls(
    monkeypatch, tmp_path
):
    """OP_MCP_FILES_DIR comes from the server's settings, also when the server
    is given its client (#279): over stdio paths outside it are refused."""
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("do-not-read")
    monkeypatch.delenv("OP_MCP_FILES_DIR", raising=False)
    settings = ServerSettings(_env_file=None, op_mcp_files_dir=str(allowed))
    app = server.create_server(settings, client=_Client())
    async with Client(app) as session:
        result = await session.call_tool(
            "upload_attachment",
            {"work_package_id": 1, "file_path": str(outside)},
            raise_on_error=False,
        )
    assert result.is_error
    assert result.content[0].text.startswith("Access denied: ")
    assert "is outside OP_MCP_FILES_DIR" in result.content[0].text


def test_a_call_whose_server_has_no_files_dir_entry_fails_closed(monkeypatch):
    """Inside an MCP request the files directory is the server's; a context
    without it is refused rather than left unconfined."""

    class _Context:
        lifespan_context: dict = {"client": object()}

    monkeypatch.setattr(local_files, "get_context", lambda: _Context())
    with pytest.raises(ToolError, match=r"^Internal error: .*OP_MCP_FILES_DIR"):
        local_files.resolve("x.txt")
