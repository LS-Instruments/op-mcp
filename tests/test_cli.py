"""The op-mcp command (issue #48).

Unit tests run main() with mcp.run replaced; end-to-end tests start the real
server, or import a deprecated script, in a subprocess.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastmcp import Client
from fastmcp.client.transports import StdioTransport

import openproject_mcp.server as server
from openproject_mcp import cli, settings
from openproject_mcp.version import __version__

ROOT = Path(__file__).resolve().parent.parent
SHIMS = [
    ("openproject-mcp-fastmcp.py", "stdio"),
    ("openproject-mcp-http.py", "http"),
    ("openproject-mcp-sse.py", "sse"),
]


@pytest.fixture
def runs(monkeypatch):
    """Record mcp.run calls instead of serving."""
    calls = []
    monkeypatch.setattr(server.mcp, "run", lambda **kwargs: calls.append(kwargs))
    return calls


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    """Valid OpenProject settings and no MCP_* ones; run in an empty directory;
    the settings-file choice and cached settings restored afterwards."""
    for name in list(os.environ):
        if name.startswith(("MCP_", "OPENPROJECT_")):
            monkeypatch.delenv(name)
    monkeypatch.setenv("OPENPROJECT_URL", "https://op.example")
    monkeypatch.setenv("OPENPROJECT_API_KEY", "op-key")
    monkeypatch.setattr(settings, "_env_file", settings.DEFAULT_ENV_FILE)
    monkeypatch.chdir(tmp_path)
    settings.get_settings.cache_clear()
    yield tmp_path
    settings.get_settings.cache_clear()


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
    assert message.startswith("op-mcp: OpenProject MCP server is not configured")
    assert "OPENPROJECT_URL (missing)" in message
    assert runs == []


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


def test_sse_passes_only_what_was_asked_for(runs, clean_env, monkeypatch, capsys):
    monkeypatch.setenv("MCP_ALLOW_UNAUTHENTICATED", "1")
    cli.main(["--transport", "sse"])
    cli.main(["--transport", "sse", "--port", "9200"])
    assert runs == [
        {"transport": "sse", "middleware": []},
        {"transport": "sse", "middleware": [], "port": 9200},
    ]
    # The startup line names the address FastMCP will really use.
    banners = capsys.readouterr().err
    assert "(sse) on 127.0.0.1:8000;" in banners
    assert "(sse) on 127.0.0.1:9200;" in banners


def test_env_file_in_the_current_directory_is_read(runs, clean_env, monkeypatch):
    (clean_env / ".env").write_text(
        "MCP_API_KEYS=k1:FromFile\nOPENPROJECT_PROXY=http://proxy.example:3128\n"
    )
    cli.main(["--transport", "http"])
    assert os.environ["MCP_API_KEYS"] == "k1:FromFile"
    assert settings.get_settings().openproject_proxy == "http://proxy.example:3128"
    monkeypatch.delenv("MCP_API_KEYS")
    monkeypatch.delenv("OPENPROJECT_PROXY")


def test_explicit_env_file_replaces_the_current_directory_one(
    runs, clean_env, monkeypatch, tmp_path
):
    """Exactly one file is read: --env-file, not --env-file plus ./.env."""
    (clean_env / ".env").write_text(
        "OPENPROJECT_PROXY=http://stray.example:3128\nLOG_LEVEL=DEBUG\n"
    )
    other = tmp_path / "elsewhere.env"
    other.write_text("MCP_HTTP_PORT=9300\nMCP_API_KEYS=k1:FromFile\n")
    monkeypatch.setenv("MCP_HTTP_PORT", "9400")  # a real variable beats the file
    cli.main(["--transport", "http", "--env-file", str(other)])
    assert runs[0]["port"] == 9400
    assert os.environ["MCP_API_KEYS"] == "k1:FromFile"
    current = settings.get_settings()
    assert current.openproject_proxy is None
    assert current.log_level == "INFO"
    monkeypatch.delenv("MCP_API_KEYS")


def test_missing_env_file_is_an_error(clean_env):
    with pytest.raises(SystemExit) as caught:
        cli.main(["--env-file", "nope.env"])
    assert "nope.env does not exist" in str(caught.value)


@pytest.mark.parametrize("script,transport", SHIMS)
def test_deprecated_scripts_delegate_to_the_cli(script, transport):
    """Kept for existing configs until the first release (#52)."""
    text = (ROOT / script).read_text()
    assert "Deprecated" in text
    assert f'serve("{transport}")' in text
    assert "from openproject_mcp.server import mcp" in text  # still importable


@pytest.mark.parametrize("script", [s for s, _ in SHIMS])
def test_imported_deprecated_script_reads_the_env_next_to_it(script, tmp_path):
    """Platforms import `mcp` from the script (.fastmcp.yaml, `fastmcp run`),
    from any directory: the .env next to the script applies, the one in the
    current directory doesn't."""
    home = tmp_path / "checkout"
    home.mkdir()
    (home / script).write_text((ROOT / script).read_text())
    (home / ".env").write_text(
        "OPENPROJECT_URL=https://next-to-script.example\n"
        "OPENPROJECT_API_KEY=k\nMCP_API_KEYS=k1:Alice\n"
    )
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / ".env").write_text("OPENPROJECT_PROXY=http://stray.example:3128\n")
    probe = (
        "import importlib.util, os, sys\n"
        "spec = importlib.util.spec_from_file_location('shim', sys.argv[1])\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        "from openproject_mcp.settings import get_settings\n"
        "s = get_settings()\n"
        "print(s.openproject_url, s.openproject_proxy, os.environ['MCP_API_KEYS'])\n"
    )
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": str(ROOT),
        "LOG_LEVEL": "WARNING",
    }
    result = subprocess.run(
        [sys.executable, "-c", probe, str(home / script)],
        cwd=elsewhere,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == [
        "https://next-to-script.example",
        "None",
        "k1:Alice",
    ]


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
        info = client.initialize_result.serverInfo
    assert tools == set(await server.mcp.get_tools())
    assert (info.name, info.version) == ("openproject-mcp", __version__)
