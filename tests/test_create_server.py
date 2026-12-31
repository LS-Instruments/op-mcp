"""create_server: each server is built whole, with its own client (#274) and
settings (#279)."""

import logging

import pytest
from fastmcp import Client
from fastmcp.server.dependencies import get_context
from pydantic import SecretStr

import openproject_mcp.server as server
from openproject_mcp import deps, local_files
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.client_factory import ClientFactory, Credentials
from openproject_mcp.settings import ServerSettings, Settings


class _Client:
    closed = False

    async def aclose(self):
        self.closed = True

    async def check_permissions(self):
        # /users/me as a non-admin key gets it: no "admin" (sent to admins
        # only), and always the login and the status.
        return {"id": 5, "name": "Ada Lovelace", "login": "ada", "status": "active"}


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
    outside.write_text("do-not-read", encoding="utf-8")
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


async def test_the_files_dir_of_its_settings_confines_the_process_wide_clients_calls(
    monkeypatch, tmp_path
):
    """The same when the server serves the process-wide client (set_client,
    or an earlier start), the lifespan's other client path (#274, #279)."""
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("do-not-read", encoding="utf-8")
    monkeypatch.delenv("OP_MCP_FILES_DIR", raising=False)
    monkeypatch.setattr(server, "_client", _Client())
    settings = ServerSettings(_env_file=None, op_mcp_files_dir=str(allowed))
    async with Client(server.create_server(settings)) as session:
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
        lifespan_context: dict = {"clients": object()}

    monkeypatch.setattr(local_files, "get_context", lambda: _Context())
    # An "Internal error" once the tool's registration words it (#472).
    with pytest.raises(local_files.FileSystemFault, match="OP_MCP_FILES_DIR"):
        local_files.resolve("x.txt")


def _settings(url: str = "https://given.example") -> Settings:
    return Settings(
        _env_file=None,
        openproject_url=url,
        openproject_api_key="k",
        openproject_proxy=None,
    )


def _with_probe(app):
    """``app`` with a tool that reports the client it was given, and opens
    its HTTP session as a first request would (no request is sent)."""

    @app.tool
    async def probe(client: OpenProjectClient = deps.CLIENT) -> str:
        session = await client._get_session()
        return f"{id(client)} {'closed' if session.closed else 'open'}"

    return app


async def test_calls_share_the_client_the_server_created(monkeypatch):
    monkeypatch.setattr(server, "_client", None)
    async with Client(_with_probe(server.create_server(_settings()))) as session:
        first = (await session.call_tool("probe", {})).content[0].text
        second = (await session.call_tool("probe", {})).content[0].text
        assert first == second == f"{id(server._client)} open"


async def test_a_session_that_outlives_the_first_keeps_its_client(monkeypatch):
    # FastMCP's first session to enter the lifespan ends it when it exits, even
    # while another in-process session is open: the server's client is closed
    # under that session, and its calls must still work (they open a new
    # HTTP session, as the client does after aclose).
    monkeypatch.setattr(server, "_client", None)
    app = _with_probe(server.create_server(_settings()))
    first, second = Client(app), Client(app)
    await first.__aenter__()  # the lifespan's owner
    try:
        async with second:
            before = (await second.call_tool("probe", {})).content[0].text
            opened = await server._client._get_session()
            await first.__aexit__(None, None, None)
            assert opened.closed  # the lifespan has ended
            after = (await second.call_tool("probe", {})).content[0].text
    finally:
        if first.is_connected():
            await first.__aexit__(None, None, None)
    assert after == before == f"{id(server._client)} open"
    await server._client.aclose()  # the session the last call opened


async def test_the_lifespan_serves_the_client_from_a_factory(monkeypatch):
    monkeypatch.setattr(server, "_client", None)
    app = server.create_server(_settings())

    @app.tool
    async def factory() -> str:
        clients = get_context().lifespan_context["clients"]
        assert isinstance(clients, ClientFactory)
        assert clients.default == Credentials("https://given.example", SecretStr("k"))
        assert clients.get(clients.default) is server._client
        assert deps.request_credentials(clients) == clients.default
        return "ok"

    async with Client(app) as session:
        assert (await session.call_tool("factory", {})).content[0].text == "ok"


async def test_a_restart_keeps_the_servers_own_credentials(monkeypatch):
    # The second start reuses the process-wide client the first one built;
    # its default is still the settings' credentials, not a placeholder.
    monkeypatch.setattr(server, "_client", None)
    app = server.create_server(_settings())
    seen = []

    @app.tool
    async def factory() -> str:
        clients = get_context().lifespan_context["clients"]
        seen.append((clients.default, clients.get(clients.default)))
        return "ok"

    for _ in range(2):
        async with Client(app) as session:
            await session.call_tool("factory", {})
    own = server.credentials_from(_settings())
    assert [credentials for credentials, _ in seen] == [own, own]
    assert seen[0][1] is seen[1][1] is server._client
    await server._client.aclose()


async def test_an_injected_process_client_has_a_placeholder_default(monkeypatch):
    # set_client's client: op-mcp doesn't know its credentials.
    monkeypatch.setattr(server, "_client", None)
    server._build_process_client(_settings())  # credentials known
    injected = _Client()
    server.set_client(injected)  # type: ignore[arg-type]
    app = server.create_server(_settings())

    @app.tool
    async def factory() -> str:
        clients = get_context().lifespan_context["clients"]
        assert clients.get(clients.default) is injected
        assert clients.default.url == ""
        return "ok"

    async with Client(app) as session:
        assert (await session.call_tool("factory", {})).content[0].text == "ok"
    assert injected.closed  # the server closes the process-wide client


async def test_a_start_after_get_client_keeps_the_servers_own_credentials(
    monkeypatch,
):
    # The process-wide client built outside a server (deps.get_client outside
    # a request, embedding code) still records the server's own credentials.
    monkeypatch.setattr(server, "_client", None)
    monkeypatch.setattr(server, "get_settings", _settings)
    first = server.get_client()
    app = server.create_server(_settings())

    @app.tool
    async def factory() -> str:
        clients = get_context().lifespan_context["clients"]
        assert clients.default == server.credentials_from(_settings())
        assert clients.get(clients.default) is first
        return "ok"

    async with Client(app) as session:
        assert (await session.call_tool("factory", {})).content[0].text == "ok"


def test_the_startup_log_hides_the_proxys_password(caplog):
    # OPENPROJECT_URL can't hold credentials (#437); the proxy can.
    settings = Settings(
        _env_file=None,
        openproject_url="https://given.example",
        openproject_api_key="k",
        openproject_proxy="http://u:pr0xy-pa55@px:3128",
    )
    with caplog.at_level(logging.INFO):
        server.create_client(settings)
    assert "ready for https://given.example (proxy: http://px:3128)" in caplog.text
    assert "pr0xy-pa55" not in caplog.text
