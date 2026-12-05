"""Typed settings and client creation without import-time globals (issue #34)."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastmcp import Client

import openproject_mcp.server as server
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.settings import ConfigurationError, Settings, load_settings

ENV_VARS = ("OPENPROJECT_URL", "OPENPROJECT_API_KEY", "OPENPROJECT_PROXY", "LOG_LEVEL")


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
    settings = load_settings(_env_file=None)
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
        load_settings(_env_file=env_file).openproject_url == "https://from-file.example"
    )
    clean_env.setenv("OPENPROJECT_URL", "https://from-env.example")
    assert (
        load_settings(_env_file=env_file).openproject_url == "https://from-env.example"
    )


def test_missing_settings_name_the_variables(clean_env):
    with pytest.raises(ConfigurationError) as exc:
        load_settings(_env_file=None)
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
        load_settings(_env_file=None)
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
        raise ConfigurationError(
            "OpenProject MCP server is not configured: OPENPROJECT_URL (missing)"
        )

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
