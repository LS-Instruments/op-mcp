"""The op-mcp command (issue #48).

Unit tests run main() with mcp.run replaced; one end-to-end test starts the
real server over stdio in a subprocess and lists its tools through an MCP
client.
"""

import os
import sys
from pathlib import Path

import pytest
from fastmcp import Client
from fastmcp.client.transports import StdioTransport

import openproject_mcp.server as server
from openproject_mcp import cli
from openproject_mcp.version import __version__

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def runs(monkeypatch):
    """Record mcp.run calls instead of serving."""
    calls = []
    monkeypatch.setattr(server.mcp, "run", lambda **kwargs: calls.append(kwargs))
    return calls


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    """No MCP_* settings from the outside; run in an empty directory."""
    for name in list(os.environ):
        if name.startswith(("MCP_", "OPENPROJECT_")):
            monkeypatch.delenv(name)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_stdio_is_the_default(runs, clean_env):
    assert cli.main([]) == 0
    assert runs == [{"transport": "stdio"}]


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


@pytest.mark.parametrize("transport", ["http", "sse"])
def test_network_transports_refuse_to_run_without_keys(runs, clean_env, transport):
    """The authentication from #24 still applies to every network transport."""
    with pytest.raises(SystemExit) as caught:
        cli.main(["--transport", transport])
    assert "Refusing to start without authentication" in str(caught.value)
    assert runs == []


def test_http_with_keys_uses_the_auth_middleware_and_defaults(
    runs, clean_env, monkeypatch
):
    monkeypatch.setenv("MCP_API_KEYS", "k1:Alice")
    assert cli.main(["--transport", "http"]) == 0
    (call,) = runs
    assert call["transport"] == "http"
    assert (call["host"], call["port"]) == ("0.0.0.0", 8000)
    assert len(call["middleware"]) == 1  # the API-key middleware


def test_http_host_and_port_from_the_environment_and_arguments(
    runs, clean_env, monkeypatch
):
    monkeypatch.setenv("MCP_API_KEYS", "k1:Alice")
    monkeypatch.setenv("MCP_HTTP_HOST", "127.0.0.1")
    monkeypatch.setenv("MCP_HTTP_PORT", "9000")
    cli.main(["--transport", "http"])
    cli.main(["--transport", "http", "--host", "10.0.0.5", "--port", "9100"])
    assert [(c["host"], c["port"]) for c in runs] == [
        ("127.0.0.1", 9000),
        ("10.0.0.5", 9100),
    ]


def test_sse_passes_only_what_was_asked_for(runs, clean_env, monkeypatch):
    monkeypatch.setenv("MCP_ALLOW_UNAUTHENTICATED", "1")
    cli.main(["--transport", "sse"])
    cli.main(["--transport", "sse", "--port", "9200"])
    assert runs == [
        {"transport": "sse", "middleware": []},
        {"transport": "sse", "middleware": [], "port": 9200},
    ]


def test_env_file_in_the_current_directory_is_read(runs, clean_env, monkeypatch):
    (clean_env / ".env").write_text("MCP_API_KEYS=k1:FromFile\n")
    cli.main(["--transport", "http"])
    assert os.environ["MCP_API_KEYS"] == "k1:FromFile"
    monkeypatch.delenv("MCP_API_KEYS")


def test_explicit_env_file_and_real_variables_win(
    runs, clean_env, monkeypatch, tmp_path
):
    other = tmp_path / "elsewhere.env"
    other.write_text("MCP_HTTP_PORT=9300\nMCP_API_KEYS=k1:FromFile\n")
    monkeypatch.setenv("MCP_HTTP_PORT", "9400")  # a real variable beats the file
    cli.main(["--transport", "http", "--env-file", str(other)])
    assert runs[0]["port"] == 9400
    assert os.environ["MCP_API_KEYS"] == "k1:FromFile"
    monkeypatch.delenv("MCP_API_KEYS")


def test_missing_env_file_is_an_error(clean_env):
    with pytest.raises(SystemExit) as caught:
        cli.main(["--env-file", "nope.env"])
    assert "nope.env does not exist" in str(caught.value)


@pytest.mark.parametrize(
    "script,transport",
    [
        ("openproject-mcp-fastmcp.py", "stdio"),
        ("openproject-mcp-http.py", "http"),
        ("openproject-mcp-sse.py", "sse"),
    ],
)
def test_deprecated_scripts_delegate_to_the_cli(script, transport):
    """Kept for existing configs until the first release (#52)."""
    text = (ROOT / script).read_text()
    assert "Deprecated" in text
    assert f'"--transport", "{transport}"' in text
    assert "from openproject_mcp.server import mcp" in text  # still importable


async def test_stdio_server_lists_its_tools_end_to_end(tmp_path):
    """`python -m openproject_mcp` (what op-mcp runs) speaks MCP over stdio."""
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": str(ROOT),
        "OPENPROJECT_URL": "https://op.invalid",  # no request is made to list tools
        "OPENPROJECT_API_KEY": "unused",
        "LOG_LEVEL": "WARNING",
    }
    transport = StdioTransport(
        command=sys.executable,
        args=["-m", "openproject_mcp"],
        env=env,
        cwd=str(tmp_path),
    )
    async with Client(transport) as client:
        tools = {t.name for t in await client.list_tools()}
    assert tools == set(await server.mcp.get_tools())
