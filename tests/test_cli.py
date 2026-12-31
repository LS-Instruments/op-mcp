"""The op-mcp command (issue #48).

Unit tests run main() with the server's run() replaced; end-to-end tests start the real
server, or load it by file path, in a subprocess.
"""

import asyncio
import json
import os
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import anyio
import fastmcp
import fastmcp.server.mixins.transport as fastmcp_transport
import fastmcp.utilities.cli as fastmcp_cli
import fastmcp.utilities.version_check as fastmcp_version_check
import pytest
from conftest import assert_era
from mcp_servers import StdioServer, server_env, session
from system_env import SYSTEM_ENV

import openproject_mcp.server as server
from openproject_mcp import cli, settings
from openproject_mcp.auth import APIKeyVerifier
from openproject_mcp.http_guard import HostOriginGuard
from openproject_mcp.version import __version__

ROOT = Path(__file__).resolve().parent.parent


class _Runs(list):
    """The run() calls of the servers main() builds, those servers and the
    settings they were built from."""

    def __init__(self):
        super().__init__()
        self.servers = []
        self.settings = []


@pytest.fixture
def runs(monkeypatch):
    """Record the servers main() builds and their run() calls, instead of serving."""
    calls = _Runs()
    build = server.create_server

    def create_server(settings=None, **kwargs):
        app = build(settings, **kwargs)
        monkeypatch.setattr(app, "run", lambda **options: calls.append(options))
        calls.servers.append(app)
        calls.settings.append(settings)
        return app

    monkeypatch.setattr(server, "create_server", create_server)
    return calls


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    """Valid OpenProject settings and no MCP_* ones; run in an empty directory;
    the cached settings cleared before and afterwards."""
    for name in list(os.environ):
        if name.startswith(("MCP_", "OPENPROJECT_")):
            monkeypatch.delenv(name)
    monkeypatch.setenv("OPENPROJECT_URL", "https://op.example")
    monkeypatch.setenv("OPENPROJECT_API_KEY", "op-key")
    monkeypatch.chdir(tmp_path)
    settings.get_settings.cache_clear()
    yield tmp_path
    settings.get_settings.cache_clear()


def test_stdio_is_the_default(runs, clean_env):
    assert cli.main([]) == 0
    assert runs == [{"transport": "stdio", "show_banner": False}]


def test_version(capsys):
    with pytest.raises(SystemExit) as caught:
        cli.main(["--version"])
    assert caught.value.code == 0
    assert capsys.readouterr().out.strip() == f"op-mcp {__version__}"


def test_unknown_transport_is_rejected(capsys):
    with pytest.raises(SystemExit) as caught:
        cli.main(["--transport", "websocket"])
    assert caught.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


@pytest.mark.parametrize("transport", ["stdio", "http"])
def test_missing_settings_stop_with_one_readable_line(
    runs, clean_env, monkeypatch, transport
):
    """Before serving (and before binding a port), not from inside the server."""
    monkeypatch.delenv("OPENPROJECT_URL")
    monkeypatch.setenv("MCP_API_KEYS", "k1:Alice")
    with pytest.raises(SystemExit) as caught:
        cli.main(["--transport", transport])
    message = str(caught.value)
    assert message.startswith("op-mcp: invalid settings: ")
    assert "OPENPROJECT_URL (missing)" in message
    assert runs == []


def test_http_refuses_to_run_without_keys(runs, clean_env):
    """The authentication from #24 applies to the network transport."""
    with pytest.raises(SystemExit) as caught:
        cli.main(["--transport", "http"])
    assert "Refusing to start without authentication" in str(caught.value)
    assert runs == []


def test_http_with_keys_checks_them_and_uses_the_defaults(runs, clean_env, monkeypatch):
    monkeypatch.setenv("MCP_API_KEYS", "k1:Alice")
    assert cli.main(["--transport", "http"]) == 0
    (call,) = runs
    (guard,) = call.pop("middleware")
    assert call == {
        "transport": "http",
        "host": "127.0.0.1",  # #280, decision B1
        "port": 8000,
        "show_banner": False,  # #520
        "stateless_http": True,  # #280; tests/test_http_stateless.py
        "host_origin_protection": False,  # fastmcp's guard: op-mcp has its own
    }
    # op-mcp's Host/Origin guard (tests/test_http_security.py), loopback only.
    assert guard.cls is HostOriginGuard
    assert guard.kwargs == {"allowed_hosts": ()}
    # The server it serves carries the key check (#133), from the current keys.
    (served,) = runs.servers
    assert isinstance(served.auth, APIKeyVerifier)
    assert served.auth.keys.valid_keys == {"k1": "Alice"}


def test_http_host_and_port_from_the_environment_and_arguments(
    runs, clean_env, monkeypatch
):
    monkeypatch.setenv("MCP_API_KEYS", "k1:Alice")
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", "mcp.example.com")
    monkeypatch.setenv("MCP_HTTP_HOST", "192.0.2.5")
    monkeypatch.setenv("MCP_HTTP_PORT", "9000")
    cli.main(["--transport", "http"])
    cli.main(["--transport", "http", "--host", "10.0.0.5", "--port", "9100"])
    assert [(c["host"], c["port"]) for c in runs] == [
        ("192.0.2.5", 9000),
        ("10.0.0.5", 9100),
    ]


@pytest.mark.parametrize("bind", ["0.0.0.0", "::", "", "192.0.2.5", "server.example"])
@pytest.mark.parametrize("source", ["--host", "MCP_HTTP_HOST"])
def test_http_off_loopback_refuses_to_run_without_allowed_hosts(
    runs, clean_env, monkeypatch, bind, source
):
    """#280, decision A1: one line naming the setting and an example, not
    the wildcard; nothing served."""
    monkeypatch.setenv("MCP_API_KEYS", "k1:Alice")
    argv = ["--transport", "http"]
    if source == "--host" and bind:
        argv += ["--host", bind]
    else:
        monkeypatch.setenv("MCP_HTTP_HOST", bind)
    with pytest.raises(SystemExit) as caught:
        cli.main(argv)
    message = str(caught.value)
    assert message.startswith(f"Refusing to start: listening on {bind or 'every'}")
    assert "MCP_ALLOWED_HOSTS=mcp.example.com" in message
    assert "*" not in message and "\n" not in message
    assert runs == []


@pytest.mark.parametrize("bind", ["127.0.0.1", "127.0.0.2", "::1", "localhost"])
def test_http_on_loopback_needs_no_allowed_hosts(runs, clean_env, monkeypatch, bind):
    monkeypatch.setenv("MCP_API_KEYS", "k1:Alice")
    cli.main(["--transport", "http", "--host", bind])
    assert runs[0]["host"] == bind


def test_http_passes_the_allowed_hosts_to_its_guard(runs, clean_env, monkeypatch):
    monkeypatch.setenv("MCP_API_KEYS", "k1:Alice")
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", "MCP.example.com, *.corp.example")
    cli.main(["--transport", "http", "--host", "0.0.0.0"])
    (guard,) = runs[0]["middleware"]
    assert guard.kwargs == {"allowed_hosts": ("mcp.example.com", "*.corp.example")}


def test_http_refuses_malformed_allowed_hosts_even_on_loopback(
    runs, clean_env, monkeypatch
):
    monkeypatch.setenv("MCP_API_KEYS", "k1:Alice")
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", "https://mcp.example.com")
    with pytest.raises(SystemExit) as caught:
        cli.main(["--transport", "http"])
    assert str(caught.value).startswith(
        "op-mcp: invalid settings: MCP_ALLOWED_HOSTS (entry 1: list the host name only"
    )
    assert runs == []


def test_stdio_refuses_malformed_allowed_hosts_too(runs, clean_env, monkeypatch):
    """Checked with every other setting, on every transport (#279)."""
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", "https://mcp.example.com")
    with pytest.raises(SystemExit) as caught:
        cli.main([])
    assert "MCP_ALLOWED_HOSTS (entry 1:" in str(caught.value)
    assert runs == []


def test_sse_is_refused_with_what_replaced_it(runs, clean_env, capsys):
    """Removed in 2.0 (#281): the error names --transport http and its URL."""
    with pytest.raises(SystemExit) as caught:
        cli.main(["--transport", "sse"])
    assert caught.value.code == 2
    error = capsys.readouterr().err
    assert "sse was removed in op-mcp 2.0" in error
    assert "--transport http" in error and "/mcp" in error
    assert runs == []


def test_http_startup_line_names_the_address(runs, clean_env, monkeypatch, capsys):
    monkeypatch.setenv("MCP_ALLOW_UNAUTHENTICATED", "1")
    cli.main(["--transport", "http", "--host", "127.0.0.1", "--port", "9200"])
    line = capsys.readouterr().err
    assert "(http, stateless) on 127.0.0.1:9200;" in line
    assert line.rstrip().endswith("allowed hosts: localhost, 127.0.0.1, ::1")


@pytest.mark.parametrize(
    "hosts,described",
    [
        ("mcp.example.com", "mcp.example.com, localhost, 127.0.0.1, ::1"),
        ("*", "any (Host not checked; Origin checked)"),
        (
            # The names listed with * still decide which Origins pass.
            "*,mcp.example.com",
            "any (Host not checked; Origin checked: browser requests only to "
            "mcp.example.com, localhost, 127.0.0.1, ::1)",
        ),
    ],
)
def test_http_startup_line_names_the_allowed_hosts(
    runs, clean_env, monkeypatch, capsys, hosts, described
):
    monkeypatch.setenv("MCP_API_KEYS", "k1:Alice")
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", hosts)
    cli.main(["--transport", "http", "--host", "0.0.0.0"])
    assert capsys.readouterr().err.rstrip().endswith(f"allowed hosts: {described}")


@pytest.fixture
def fastmcp_banner(monkeypatch):
    """FastMCP's banner and its update check, recorded instead of run (the
    check would ask the package index), with FastMCP's default, banner on,
    in force: only what op-mcp passes to run() can turn them off."""
    shown = []
    monkeypatch.setattr(fastmcp.settings, "show_server_banner", True)
    monkeypatch.setattr(
        fastmcp_cli, "log_server_banner", lambda server: shown.append("banner")
    )
    for module in (fastmcp_cli, fastmcp_version_check):
        monkeypatch.setattr(
            module, "check_for_newer_version", lambda: shown.append("update check")
        )
    return shown


@asynccontextmanager
async def _client_closes_stdin():
    """FastMCP's stdio streams for a client that closes the server's stdin at
    once: the server starts, reads the end of its input and stops."""
    to_server, read = anyio.create_memory_object_stream(0)
    write, from_server = anyio.create_memory_object_stream(0)
    await to_server.aclose()
    async with read, write, from_server:
        yield read, write


def test_stdio_starts_without_fastmcp_banner(
    clean_env, monkeypatch, capsys, fastmcp_banner
):
    """op-mcp, served through FastMCP's own run(), says which op-mcp and which
    FastMCP run, on stderr; FastMCP's banner, its pip advice and its update
    check stay off (#520)."""
    monkeypatch.setattr(fastmcp_transport, "stdio_server", _client_closes_stdin)
    assert cli.main([]) == 0
    assert fastmcp_banner == []
    output = capsys.readouterr()
    assert output.out == ""  # stdout is the transport's
    assert (
        f"OpenProject MCP server {__version__} with FastMCP {fastmcp.__version__} "
        "(stdio)"
    ) in output.err.splitlines()
    assert "gofastmcp.com" not in output.err


def test_http_startup_line_names_fastmcp(runs, clean_env, monkeypatch, capsys):
    monkeypatch.setenv("MCP_ALLOW_UNAUTHENTICATED", "1")
    cli.main(["--transport", "http"])
    err = capsys.readouterr().err
    assert err.isascii(), "stderr may not be UTF-8 on Windows (#616)"
    assert err.startswith(
        f"OpenProject MCP server {__version__} with FastMCP "
        f"{fastmcp.__version__} (http, stateless) on 127.0.0.1:8000;"
    )
    assert runs[0]["show_banner"] is False  # #520


def test_env_file_in_the_current_directory_is_read(runs, clean_env):
    (clean_env / ".env").write_text(
        "MCP_API_KEYS=k1:FromFile\nOPENPROJECT_PROXY=http://proxy.example:3128\n",
        encoding="utf-8",
    )
    cli.main(["--transport", "http"])
    assert "MCP_API_KEYS" not in os.environ  # the file sets op-mcp's settings only
    assert runs.servers[-1].auth.keys.valid_keys == {"k1": "FromFile"}
    assert runs.settings[-1].openproject_proxy == "http://proxy.example:3128"


def test_explicit_env_file_replaces_the_current_directory_one(
    runs, clean_env, monkeypatch, tmp_path
):
    """Exactly one file is read: --env-file, not --env-file plus ./.env."""
    (clean_env / ".env").write_text(
        "OPENPROJECT_PROXY=http://stray.example:3128\nLOG_LEVEL=DEBUG\n",
        encoding="utf-8",
    )
    other = tmp_path / "elsewhere.env"
    other.write_text("MCP_HTTP_PORT=9300\nMCP_API_KEYS=k1:FromFile\n", encoding="utf-8")
    monkeypatch.setenv("MCP_HTTP_PORT", "9400")  # a real variable beats the file
    cli.main(["--transport", "http", "--env-file", str(other)])
    assert runs[0]["port"] == 9400
    assert "MCP_API_KEYS" not in os.environ
    assert runs.servers[-1].auth.keys.valid_keys == {"k1": "FromFile"}
    current = runs.settings[-1]
    assert current.openproject_proxy is None
    assert current.log_level == "INFO"


def test_no_settings_file_reaches_the_environment_of_a_fresh_process(tmp_path):
    """Neither --env-file nor the current directory's .env is copied into
    the environment, also not by the server module imported afterwards."""
    (tmp_path / ".env").write_text(
        "STRAY_FROM_DOT_ENV=1\nLOG_LEVEL=verbose\n", encoding="utf-8"
    )
    (tmp_path / "other.env").write_text("CHOSEN=1\n", encoding="utf-8")
    probe = (
        "import json, os, sys\n"
        "from openproject_mcp import cli\n"
        "try:\n"
        "    cli.main(['--transport', 'http', '--env-file', 'other.env'])\n"
        "except SystemExit:\n"
        "    pass\n"
        "print(json.dumps([os.environ.get('CHOSEN'),\n"
        "                  os.environ.get('STRAY_FROM_DOT_ENV')]))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=tmp_path,
        env={
            **SYSTEM_ENV,
            "PATH": os.environ.get("PATH", ""),
            "PYTHONPATH": str(ROOT),
            "OPENPROJECT_URL": "https://op.example",
            "OPENPROJECT_API_KEY": "k",
        },
        capture_output=True,
        text=True,
        timeout=60,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr
    assert "Traceback" not in result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == [None, None]


def test_missing_env_file_is_an_error(clean_env):
    with pytest.raises(SystemExit) as caught:
        cli.main(["--env-file", "nope.env"])
    assert "nope.env does not exist" in str(caught.value)


def test_old_entry_scripts_are_gone():
    """Deprecated in #48, removed at the first release (#52)."""
    for script in ("fastmcp", "http", "sse"):
        assert not (ROOT / f"openproject-mcp-{script}.py").exists()


def test_server_file_loaded_by_path_serves_every_tool(tmp_path):
    """Some runners load the entry point by file path
    (`openproject_mcp/server.py:mcp`), as a second module: its server must
    list the same tools, in the same order, as the package's."""
    probe = (
        "import asyncio, importlib.util, json, sys\n"
        "spec = importlib.util.spec_from_file_location('loaded_by_path', sys.argv[1])\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        "print(json.dumps([t.name for t in asyncio.run(module.mcp.list_tools())]))\n"
    )
    env = {
        **SYSTEM_ENV,
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": str(ROOT),
        "LOG_LEVEL": "WARNING",
    }
    result = subprocess.run(
        [sys.executable, "-c", probe, str(ROOT / "openproject_mcp" / "server.py")],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr
    listed = json.loads(result.stdout.strip().splitlines()[-1])
    assert listed == [t.name for t in asyncio.run(server.mcp.list_tools())]


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_stdio_server_lists_its_tools_end_to_end(tmp_path, mode):
    """`python -m openproject_mcp` (what op-mcp runs) speaks MCP over stdio, in
    both protocol eras: the sessionless one a current client negotiates
    ("auto") and the initialize handshake older clients use ("legacy")."""
    # No request is made to OpenProject to list tools.
    env = server_env("https://op.invalid", "unused")
    stdio = StdioServer(env, tmp_path)
    async with session(stdio, stdio.transport(), mode) as client:
        assert_era(client, mode)
        tools = {t.name for t in await client.list_tools()}
        info = client.server_info
    assert info is not None
    assert tools == {t.name for t in await server.mcp.list_tools()}
    assert (info.name, info.version) == ("op-mcp", __version__)
    # What a client keeps as the server's log: op-mcp's start-up line, no
    # FastMCP banner (#520; FASTMCP_SHOW_SERVER_BANNER isn't set).
    log = stdio.server_log()
    assert f"OpenProject MCP server {__version__} with FastMCP" in log
    assert "gofastmcp.com" not in log
