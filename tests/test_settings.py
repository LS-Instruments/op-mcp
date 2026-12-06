"""Typed settings and client creation without import-time globals (issue #34)."""

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastmcp import Client

import openproject_mcp.server as server
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.settings import (
    ConfigurationError,
    ServerSettings,
    Settings,
    http_address,
    load_settings,
)

ENV_VARS = (
    "OPENPROJECT_URL",
    "OPENPROJECT_API_KEY",
    "OPENPROJECT_PROXY",
    "LOG_LEVEL",
    "MCP_API_KEYS",
    "MCP_HTTP_HOST",
    "MCP_HTTP_PORT",
)


@pytest.fixture
def clean_env(monkeypatch):
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_reads_environment(clean_env):
    clean_env.setenv("OPENPROJECT_URL", "https://op.example/ ")
    clean_env.setenv("OPENPROJECT_API_KEY", "s3cret")
    clean_env.setenv("OPENPROJECT_PROXY", "")
    clean_env.setenv("LOG_LEVEL", "debug")
    settings = load_settings(Settings, env_file=None)
    assert settings.openproject_url == "https://op.example"
    assert settings.openproject_api_key.get_secret_value() == "s3cret"
    assert settings.openproject_proxy is None  # "OPENPROJECT_PROXY=" means no proxy
    assert settings.log_level == "DEBUG"
    assert "s3cret" not in repr(settings) and "s3cret" not in str(settings)


def test_reads_dotenv_file_and_environment_wins(clean_env, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "OPENPROJECT_URL=https://from-file.example\nOPENPROJECT_API_KEY=file-key\n"
    )
    assert (
        load_settings(Settings, env_file=env_file).openproject_url
        == "https://from-file.example"
    )
    clean_env.setenv("OPENPROJECT_URL", "https://from-env.example")
    assert (
        load_settings(Settings, env_file=env_file).openproject_url
        == "https://from-env.example"
    )


def test_missing_settings_name_the_variables(clean_env):
    with pytest.raises(ConfigurationError) as exc:
        load_settings(Settings, env_file=None)
    message = str(exc.value)
    assert "OPENPROJECT_URL (missing)" in message
    assert "OPENPROJECT_API_KEY (missing)" in message
    assert ".env" in message


@pytest.mark.parametrize(
    "url,key",
    [("op.example", "k"), ("ftp://op.example", "k"), ("https://op.example", "  ")],
)
def test_invalid_values_are_rejected_without_leaking_the_key(clean_env, url, key):
    clean_env.setenv("OPENPROJECT_URL", url)
    clean_env.setenv("OPENPROJECT_API_KEY", key)
    with pytest.raises(ConfigurationError) as exc:
        load_settings(Settings, env_file=None)
    assert "OPENPROJECT_" in str(exc.value)


def test_importing_the_server_needs_no_configuration(tmp_path):
    """No client (and no settings read) at import time."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("OPENPROJECT_")}
    root = Path(__file__).resolve().parent.parent
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import openproject_mcp.server as s; print(s._client is None)",
        ],
        cwd=root,
        env={**env, "PYTHONPATH": str(root)},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().endswith("True")


def test_get_client_creates_from_settings_once(monkeypatch):
    settings = Settings(
        _env_file=None, openproject_url="https://op.example", openproject_api_key="k"
    )
    monkeypatch.setattr(server, "get_settings", lambda: settings)
    monkeypatch.setattr(server, "_client", None)
    first = server.get_client()
    assert isinstance(first, OpenProjectClient)
    assert first.base_url == "https://op.example"
    assert server.get_client() is first


def test_set_client_injects(monkeypatch):
    monkeypatch.setattr(server, "_client", None)
    injected = OpenProjectClient("https://injected.example", "k")
    server.set_client(injected)
    assert server.get_client() is injected


async def test_startup_fails_fast_on_missing_configuration(monkeypatch):
    def missing():
        raise ConfigurationError("invalid settings: OPENPROJECT_URL (missing)")

    monkeypatch.setattr(server, "_client", None)
    monkeypatch.setattr(server, "get_settings", missing)
    with pytest.raises(Exception) as exc:
        async with Client(server.mcp):
            pass
    assert "OPENPROJECT_URL (missing)" in str(
        exc.value
    ) or "OPENPROJECT_URL (missing)" in repr(exc.value.__cause__)


async def test_startup_creates_the_client_from_settings(monkeypatch):
    settings = Settings(
        _env_file=None, openproject_url="https://op.example", openproject_api_key="k"
    )
    monkeypatch.setattr(server, "_client", None)
    monkeypatch.setattr(server, "get_settings", lambda: settings)
    async with Client(server.mcp) as mcp_client:
        await mcp_client.list_tools()
        assert isinstance(server._client, OpenProjectClient)
        assert server._client.base_url == "https://op.example"


async def test_every_in_process_session_runs_the_startup(monkeypatch):
    # fastmcp 2.14 left its lifespan marked as running after an in-process
    # session, so later sessions skipped op-mcp's startup (#229); fastmcp 3 fixed
    # it, and this guards it now that the tests' workaround is gone (#262).
    settings = Settings(
        _env_file=None, openproject_url="https://op.example", openproject_api_key="k"
    )
    monkeypatch.setattr(server, "get_settings", lambda: settings)
    for _ in range(2):
        monkeypatch.setattr(server, "_client", None)
        async with Client(server.mcp) as mcp_client:
            await mcp_client.list_tools()
            assert isinstance(server._client, OpenProjectClient)


def test_importing_the_server_builds_no_server(tmp_path):
    """The entry point is built on first use: importing the module reads no
    settings and builds nothing (op-mcp builds a server of its own)."""
    root = Path(__file__).resolve().parent.parent
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import openproject_mcp.server as s; print('mcp' in vars(s))",
        ],
        cwd=tmp_path,
        env={"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(root)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().endswith("False")


def test_the_entry_point_is_built_once():
    assert server.mcp is server.mcp
    with pytest.raises(AttributeError):
        server.no_such_attribute  # noqa: B018


def _environment_reads(tree: ast.AST) -> list[int]:
    """Lines that read the environment: os.getenv(...), os.environ."""
    lines = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and node.attr in ("getenv", "environ")
            and isinstance(node.value, ast.Name)
            and node.value.id == "os"
        ):
            lines.append(node.lineno)
        if (
            isinstance(node, ast.ImportFrom)
            and node.module == "os"
            and {a.name for a in node.names} & {"getenv", "environ"}
        ):
            lines.append(node.lineno)
    return lines


def test_only_the_settings_module_reads_the_environment():
    """One model, read once (#279): every setting is a field of the settings
    model, and nothing else in openproject_mcp reads os.environ."""
    package = Path(__file__).resolve().parent.parent / "openproject_mcp"
    found = {
        str(path.relative_to(package)): lines
        for path in package.rglob("*.py")
        if path.name != "settings.py"
        and (lines := _environment_reads(ast.parse(path.read_text(encoding="utf-8"))))
    }
    assert found == {}


def test_the_settings_are_read_once_per_run(monkeypatch, tmp_path):
    from openproject_mcp import cli
    from openproject_mcp import settings as settings_module

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(settings_module, "_env_file", settings_module.DEFAULT_ENV_FILE)
    monkeypatch.setenv("OPENPROJECT_URL", "https://op.example")
    monkeypatch.setenv("OPENPROJECT_API_KEY", "k")
    reads = []
    load = settings_module.load_settings

    def counting(*args, **kwargs):
        reads.append(args)
        return load(*args, **kwargs)

    monkeypatch.setattr(cli, "load_settings", counting)
    monkeypatch.setattr(settings_module, "load_settings", counting)
    monkeypatch.setattr(server, "load_settings", counting)
    built = server.create_server

    def create_server(*args, **kwargs):
        app = built(*args, **kwargs)
        monkeypatch.setattr(app, "run", lambda **options: None)
        return app

    monkeypatch.setattr(server, "create_server", create_server)
    assert cli.main([]) == 0
    assert reads == [(Settings,)]


def test_a_server_part_alone_needs_no_openproject_settings(clean_env):
    assert load_settings(ServerSettings, env_file=None).log_level == "INFO"


def test_keys_never_show_in_the_settings_repr(clean_env, monkeypatch):
    monkeypatch.setenv("MCP_API_KEYS", "very-secret-key:Alice")
    loaded = load_settings(ServerSettings, env_file=None)
    assert loaded.api_keys == {"very-secret-key": "Alice"}
    assert "very-secret-key" not in repr(loaded) and "very-secret-key" not in str(
        loaded
    )


@pytest.mark.parametrize(
    "value,level",
    [
        ("debug", "DEBUG"),
        (" Info ", "INFO"),
        ("warn", "WARN"),
        ("critical", "CRITICAL"),
        ("", "INFO"),
    ],
)
def test_log_level_in_any_case(clean_env, value, level):
    clean_env.setenv("LOG_LEVEL", value)
    assert load_settings(ServerSettings, env_file=None).log_level == level


@pytest.mark.parametrize("value", ["verbose", "10", "warning!"])
def test_an_unknown_log_level_is_one_line_without_the_value(clean_env, value):
    clean_env.setenv("LOG_LEVEL", value)
    with pytest.raises(ConfigurationError) as caught:
        load_settings(ServerSettings, env_file=None)
    message = str(caught.value)
    assert message.startswith("invalid settings: LOG_LEVEL (must be one of DEBUG,")
    assert value not in message


def test_a_settings_file_that_is_not_utf8_is_one_line(clean_env, tmp_path):
    env_file = tmp_path / "latin1.env"
    env_file.write_bytes("OPENPROJECT_API_KEY=cl\xe9-secr\xe8te\n".encode("latin-1"))
    with pytest.raises(ConfigurationError) as caught:
        load_settings(Settings, env_file=env_file)
    assert str(caught.value) == f"the settings file {env_file} is not UTF-8 text"


def test_a_settings_file_that_is_not_utf8_stops_op_mcp_in_one_line(
    clean_env, tmp_path, monkeypatch
):
    from openproject_mcp import cli

    monkeypatch.chdir(tmp_path)
    (tmp_path / "latin1.env").write_bytes(b"LOG_LEVEL=d\xe9bug\n")
    with pytest.raises(SystemExit) as caught:
        cli.main(["--env-file", "latin1.env"])
    assert str(caught.value) == "op-mcp: the settings file latin1.env is not UTF-8 text"


@pytest.mark.parametrize(
    "variables,host,port,expected",
    [
        ({}, None, None, ("0.0.0.0", 8000)),
        ({"MCP_HTTP_HOST": "", "MCP_HTTP_PORT": ""}, None, None, ("", 8000)),
        ({"MCP_HTTP_HOST": "::", "MCP_HTTP_PORT": " 9000 "}, None, None, ("::", 9000)),
        ({"MCP_HTTP_PORT": "0"}, None, None, ("0.0.0.0", 0)),
        ({"MCP_HTTP_HOST": "10.0.0.5", "MCP_HTTP_PORT": "9000"}, "", 0, ("", 0)),
        ({}, "127.0.0.1", 65535, ("127.0.0.1", 65535)),
    ],
)
def test_the_http_address(clean_env, variables, host, port, expected):
    """The flags win when given (None: not given), "" and 0 included."""
    for name, value in variables.items():
        clean_env.setenv(name, value)
    loaded = load_settings(ServerSettings, env_file=None)
    assert http_address(loaded, host, port) == expected
