"""Characterisation tests: how op-mcp reads its configuration today (#279).

Each test pins what one configuration variable or option does today, on the
paths that read it: ``op-mcp`` over stdio, ``op-mcp --transport http``, and
the entry point ``openproject_mcp.server:mcp`` (built by ``create_server()``
on first use, which also applies LOG_LEVEL; its lifespan creates the
OpenProject client when it starts serving). They record behaviour as it is, odd
cases included (a traceback, a value silently treated as "off", a flag that
is ignored), not as it should be.

These tests are expected to change with #279's pull requests (one settings
model, then the answers to the maintainers' questions): a PR that changes
one of these behaviours on purpose changes its test in the same PR and names
the change in its description, so no behaviour changes by accident.

Network-free and Docker-free. The few tests that need a fresh import (what
the entry point does at import) run a short Python subprocess.
"""

import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastmcp import Client
from system_env import SYSTEM_ENV

import openproject_mcp.server as server
from openproject_mcp import cli, deps, settings
from openproject_mcp.auth import APIKeyVerifier

ROOT = Path(__file__).resolve().parent.parent

# The variable-name case pins rely on environment names being case-sensitive,
# as they are on POSIX; on Windows they are not.
POSIX_NAMES = pytest.mark.skipif(
    sys.platform == "win32", reason="environment names are case-insensitive"
)

# MCP_ALLOW_UNAUTHENTICATED: exactly "1" is on, exactly "0" or empty off,
# anything else refused (it meant "off" before 2.0, #279).
UNAUTHENTICATED_OFF = ["0", ""]
UNAUTHENTICATED_REFUSED = ["true", "yes", "on", "TRUE", " 1", "1 ", "maybe"]


def _op_mcp_name(name: str) -> bool:
    upper = name.upper()
    return upper.startswith(("MCP_", "OPENPROJECT_", "OP_MCP_")) or upper in (
        "LOG_LEVEL",
        "FASTMCP_SERVER_AUTH",
    )


@pytest.fixture(autouse=True)
def environ_restored():
    """Put os.environ back as it was, whatever wrote to it (before 2.0
    op-mcp copied the settings file into it, past monkeypatch)."""
    saved = dict(os.environ)
    yield
    for name in set(os.environ) - set(saved):
        del os.environ[name]
    for name, value in saved.items():
        if os.environ.get(name) != value:
            os.environ[name] = value


@pytest.fixture
def env(monkeypatch, tmp_path):
    """No op-mcp variable, in any case, then valid OpenProject settings; run
    in an empty directory; the settings-file choice and cache restored."""
    for name in list(os.environ):
        if _op_mcp_name(name):
            monkeypatch.delenv(name)
    monkeypatch.setenv("OPENPROJECT_URL", "https://op.example")
    monkeypatch.setenv("OPENPROJECT_API_KEY", "op-key")
    # raising=False: the module global may go (#279 PR 1), the fixture stays.
    monkeypatch.setattr(settings, "_env_file", settings.DEFAULT_ENV_FILE, raising=False)
    monkeypatch.chdir(tmp_path)
    settings.get_settings.cache_clear()
    yield monkeypatch
    settings.get_settings.cache_clear()


class _Runs(list):
    """The run() calls of the servers main() builds, and those servers."""

    def __init__(self):
        super().__init__()
        self.servers = []


@pytest.fixture
def runs(monkeypatch):
    """Record the servers main() builds and their run() calls, instead of serving."""
    calls = _Runs()
    build = server.create_server

    def create_server(*args, **kwargs):
        app = build(*args, **kwargs)
        monkeypatch.setattr(app, "run", lambda **options: calls.append(options))
        calls.servers.append(app)
        return app

    monkeypatch.setattr(server, "create_server", create_server)
    return calls


@pytest.fixture
def started(env):
    """Run the lifespan of a server main() built for real: it creates the
    OpenProject client, as serving does (main() has already set the root log
    level from the settings, configure_logging). The process-wide client and
    the root level are restored."""
    env.setattr(server, "_client", None)
    root = logging.getLogger()
    level = root.level
    yield
    root.setLevel(level)


async def _served(app) -> dict:
    """What the client the server's tools get was built with, and the root
    log level, while the server runs."""

    @app.tool
    async def settings_probe(client=deps.CLIENT) -> dict:
        return {
            "url": client.base_url,
            "api_key": client.api_key,
            "proxy": client.proxy,
            "log_level": logging.getLogger().level,
        }

    async with Client(app) as session:
        result = await session.call_tool("settings_probe", {})
    return result.structured_content


async def _upload_error(session, path: str) -> str:
    """The error upload_attachment gives for a local ``path``: its path check
    runs before any request to OpenProject."""
    result = await session.call_tool(
        "upload_attachment",
        {"work_package_id": 1, "file_path": path},
        raise_on_error=False,
    )
    assert result.is_error
    return result.content[0].text


def _rejects_everything(app) -> bool:
    """The server's auth is the key check with no keys: every HTTP request
    gets 401."""
    return isinstance(app.auth, APIKeyVerifier) and app.auth.keys.valid_keys == {}


def _set(env, tmp_path, source: str, values: dict[str, str]) -> None:
    """Set the variables in the real environment, or in ./.env."""
    if source == "environment":
        for name, value in values.items():
            env.setenv(name, value)
    else:
        lines = "".join(f"{name}={value}\n" for name, value in values.items())
        (tmp_path / ".env").write_text(lines, encoding="utf-8")


def _python(code: str, cwd: Path, **variables: str) -> subprocess.CompletedProcess:
    """Run ``code`` in a fresh interpreter, in ``cwd``, with only these variables."""
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=cwd,
        env={
            **SYSTEM_ENV,
            "PATH": os.environ.get("PATH", ""),
            "PYTHONPATH": str(ROOT),
            **variables,
        },
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
        encoding="utf-8",
    )


# --- MCP_ALLOW_UNAUTHENTICATED: exactly "1" on, "0" or empty off -----------


@pytest.mark.parametrize("value", UNAUTHENTICATED_OFF)
def test_today_http_refuses_to_start_when_allow_unauthenticated_is_not_exactly_1(
    runs, env, value
):
    env.setenv("MCP_ALLOW_UNAUTHENTICATED", value)
    with pytest.raises(SystemExit) as caught:
        cli.main(["--transport", "http"])
    assert "Refusing to start without authentication" in str(caught.value)
    assert runs == []


@pytest.mark.parametrize("value", UNAUTHENTICATED_OFF)
def test_today_entry_point_rejects_everything_when_allow_unauthenticated_is_not_exactly_1(
    env, value
):
    env.setenv("MCP_ALLOW_UNAUTHENTICATED", value)
    assert _rejects_everything(server.create_server())


def test_today_allow_unauthenticated_1_turns_authentication_off(runs, env):
    env.setenv("MCP_ALLOW_UNAUTHENTICATED", "1")
    assert server.create_server().auth is None
    assert cli.main(["--transport", "http"]) == 0
    assert runs.servers[-1].auth is None


@pytest.mark.parametrize("transport", ["stdio", "http"])
@pytest.mark.parametrize("value", UNAUTHENTICATED_REFUSED)
def test_today_allow_unauthenticated_other_than_1_or_0_is_refused(
    runs, env, value, transport
):
    """On every transport, and by the entry point, with one line naming the
    variable (before 2.0 these meant "off", and stdio ignored them)."""
    env.setenv("MCP_ALLOW_UNAUTHENTICATED", value)
    with pytest.raises(SystemExit) as caught:
        cli.main(["--transport", transport])
    assert str(caught.value).startswith(
        "op-mcp: invalid settings: MCP_ALLOW_UNAUTHENTICATED (must be 1, or 0, or unset)"
    )
    assert runs == []
    with pytest.raises(settings.ConfigurationError, match="MCP_ALLOW_UNAUTHENTICATED"):
        server.create_server()


# --- Variable-name case ------------------------------------------------------


@POSIX_NAMES
@pytest.mark.parametrize("source", ["environment", "file"])
@pytest.mark.parametrize(
    "name", ["mcp_api_keys", "Mcp_Api_Keys", "mcp_allow_unauthenticated"]
)
def test_today_lower_case_auth_names_are_ignored_on_http(
    runs, env, tmp_path, source, name
):
    value = "1" if "allow" in name.lower() else "k1:Alice"
    _set(env, tmp_path, source, {name: value})
    with pytest.raises(SystemExit) as caught:
        cli.main(["--transport", "http"])
    assert "Refusing to start without authentication" in str(caught.value)
    assert runs == []


@POSIX_NAMES
@pytest.mark.parametrize("name", ["mcp_api_keys", "mcp_allow_unauthenticated"])
def test_today_lower_case_auth_names_are_ignored_by_the_entry_point(env, name):
    env.setenv(name, "1" if "allow" in name else "k1:Alice")
    assert _rejects_everything(server.create_server())


@POSIX_NAMES
def test_today_lower_case_fastmcp_server_auth_is_ignored(runs, env):
    env.setenv("MCP_ALLOW_UNAUTHENTICATED", "1")
    env.setenv("fastmcp_server_auth", "some.Provider")
    assert cli.main(["--transport", "http"]) == 0
    assert runs.servers[-1].auth is None


@POSIX_NAMES
@pytest.mark.parametrize("source", ["environment", "file"])
def test_today_lower_case_http_address_names_are_ignored(runs, env, tmp_path, source):
    env.setenv("MCP_API_KEYS", "k1:Alice")
    _set(env, tmp_path, source, {"mcp_http_host": "127.0.0.1", "mcp_http_port": "9000"})
    cli.main(["--transport", "http"])
    # The defaults; loopback from 2.0 (#280).
    assert (runs[0]["host"], runs[0]["port"]) == ("127.0.0.1", 8000)


@POSIX_NAMES
async def test_today_lower_case_files_dir_name_is_ignored(runs, env, started, tmp_path):
    """A missing directory would fail the call if the name were read."""
    env.setenv("op_mcp_files_dir", str(tmp_path / "files"))
    assert cli.main([]) == 0
    async with Client(runs.servers[-1]) as session:
        error = await _upload_error(session, "x.txt")
    assert error.startswith("Not found: Failed to upload attachment: no file at ")
    assert "OP_MCP_FILES_DIR" not in error


@POSIX_NAMES
@pytest.mark.parametrize("source", ["environment", "file"])
async def test_today_lower_case_openproject_and_log_level_names_are_ignored(
    runs, env, started, tmp_path, source
):
    """Like the names above: every name is matched exactly (before 2.0 these
    four were matched in any case)."""
    env.delenv("OPENPROJECT_URL")
    env.delenv("OPENPROJECT_API_KEY")
    _set(
        env,
        tmp_path,
        source,
        {
            "openproject_url": "https://lower.example",
            "Openproject_Api_Key": "lower-key",
            "openproject_proxy": "not a url",
            "log_level": "verbose",
        },
    )
    with pytest.raises(SystemExit) as caught:
        cli.main([])
    assert str(caught.value).startswith(
        "op-mcp: invalid settings: OPENPROJECT_URL (missing), "
        "OPENPROJECT_API_KEY (missing)."
    )
    env.setenv("OPENPROJECT_URL", "https://op.example")
    env.setenv("OPENPROJECT_API_KEY", "op-key")
    assert cli.main([]) == 0
    assert await _served(runs.servers[-1]) == {
        "url": "https://op.example",
        "api_key": "op-key",
        "proxy": None,
        "log_level": logging.INFO,
    }


# --- MCP_HTTP_HOST / MCP_HTTP_PORT, --host / --port --------------------------


@pytest.mark.parametrize(
    "variables,args,name",
    [
        ({"MCP_HTTP_PORT": "abc"}, [], "MCP_HTTP_PORT"),
        ({"MCP_HTTP_PORT": "70000"}, [], "MCP_HTTP_PORT"),
        ({"MCP_HTTP_HOST": "http://x"}, [], "MCP_HTTP_HOST"),
        ({"MCP_HTTP_HOST": "0.0.0.0:8000"}, [], "MCP_HTTP_HOST"),
        ({}, ["--port", "70000"], "--port"),
        ({}, ["--port", "-1"], "--port"),
        ({}, ["--host", "http://x"], "--host"),
    ],
)
def test_today_stdio_refuses_junk_http_values(runs, env, variables, args, name):
    """Every setting is checked on every transport (before 2.0 these were
    read only for --transport http)."""
    for variable, value in variables.items():
        env.setenv(variable, value)
    with pytest.raises(SystemExit) as caught:
        cli.main(args)
    assert str(caught.value).startswith(f"op-mcp: invalid settings: {name} (")
    assert runs == []


def test_today_stdio_starts_with_an_empty_http_port(runs, env):
    env.setenv("MCP_HTTP_PORT", "")
    assert cli.main([]) == 0
    assert runs == [{"transport": "stdio", "show_banner": False}]


@pytest.mark.parametrize(
    "name,value", [("MCP_HTTP_PORT", "abc"), ("MCP_HTTP_HOST", "http://x")]
)
def test_today_entry_point_refuses_a_junk_http_address(env, name, value):
    """It checks the address it doesn't use (before 2.0 it never read it)."""
    env.setenv(name, value)
    with pytest.raises(settings.ConfigurationError, match=f"{name} \\("):
        server.create_server()


@pytest.mark.parametrize("value", ["abc", "80.5"])
def test_today_a_non_numeric_http_port_is_one_line(runs, env, value):
    """op-mcp's one-line SystemExit naming the variable, not the value (it
    was a ValueError traceback from int() before #279)."""
    env.setenv("MCP_API_KEYS", "k1:Alice")
    env.setenv("MCP_HTTP_PORT", value)
    with pytest.raises(SystemExit) as caught:
        cli.main(["--transport", "http"])
    message = str(caught.value)
    assert message.startswith("op-mcp: invalid settings: MCP_HTTP_PORT (")
    assert value not in message
    assert runs == []


@pytest.mark.parametrize("value", ["", "  "])
def test_today_an_empty_http_port_is_the_default(runs, env, value):
    """Empty means unset: 8000 (a traceback before #279)."""
    env.setenv("MCP_API_KEYS", "k1:Alice")
    env.setenv("MCP_HTTP_PORT", value)
    assert cli.main(["--transport", "http"]) == 0
    assert runs[0]["port"] == 8000


@pytest.mark.parametrize(
    "variables,args,name",
    [
        ({"MCP_HTTP_PORT": "70000"}, [], "MCP_HTTP_PORT"),
        ({"MCP_HTTP_PORT": "65536"}, [], "MCP_HTTP_PORT"),
        ({"MCP_HTTP_PORT": "-1"}, [], "MCP_HTTP_PORT"),
        ({}, ["--port", "70000"], "--port"),
        ({}, ["--port", "65536"], "--port"),
        ({}, ["--port", "-1"], "--port"),
    ],
)
def test_today_an_out_of_range_http_port_is_one_line(runs, env, variables, args, name):
    """Checked by op-mcp (before #279 it reached run(), and the bind failed
    inside the server)."""
    env.setenv("MCP_API_KEYS", "k1:Alice")
    for variable, value in variables.items():
        env.setenv(variable, value)
    with pytest.raises(SystemExit) as caught:
        cli.main(["--transport", "http", *args])
    assert str(caught.value).startswith(f"op-mcp: invalid settings: {name} (")
    assert runs == []


@pytest.mark.parametrize(
    "variables,args,name",
    [
        ({"MCP_HTTP_HOST": "http://x"}, [], "MCP_HTTP_HOST"),
        ({"MCP_HTTP_HOST": "localhost/"}, [], "MCP_HTTP_HOST"),
        ({"MCP_HTTP_HOST": "[::1]"}, [], "MCP_HTTP_HOST"),
        ({"MCP_HTTP_HOST": " "}, [], "MCP_HTTP_HOST"),
        ({}, ["--host", "http://x"], "--host"),
        ({}, ["--host", "0.0.0.0:8000"], "--host"),
    ],
)
def test_today_an_http_host_with_a_scheme_path_or_port_is_refused(
    runs, env, variables, args, name
):
    """One line naming it (before 2.0 it reached run() and failed at bind)."""
    env.setenv("MCP_API_KEYS", "k1:Alice")
    for variable, value in variables.items():
        env.setenv(variable, value)
    with pytest.raises(SystemExit) as caught:
        cli.main(["--transport", "http", *args])
    assert str(caught.value).startswith(
        f"op-mcp: invalid settings: {name} (the address only"
    )
    assert runs == []


@pytest.mark.parametrize("host", ["::", "::1", "fe80::1%lo0", "localhost", "10.0.0.5"])
def test_today_ip_addresses_and_names_are_http_hosts(runs, env, host):
    env.setenv("MCP_API_KEYS", "k1:Alice")
    env.setenv("MCP_ALLOWED_HOSTS", "mcp.example.com")  # off loopback (#280)
    env.setenv("MCP_HTTP_HOST", host)
    cli.main(["--transport", "http"])
    assert runs[0]["host"] == host


@pytest.mark.parametrize("source", ["environment", "file"])
def test_today_an_empty_http_host_reaches_run(runs, env, tmp_path, capsys, source):
    """ "" is not replaced by the default: uvicorn then listens on every
    interface, IPv4 and IPv6 (so it needs MCP_ALLOWED_HOSTS, #280)."""
    env.setenv("MCP_API_KEYS", "k1:Alice")
    _set(
        env,
        tmp_path,
        source,
        {"MCP_HTTP_HOST": "", "MCP_ALLOWED_HOSTS": "mcp.example.com"},
    )
    cli.main(["--transport", "http"])
    assert runs[0]["host"] == ""
    assert "(http, stateless) on :8000;" in capsys.readouterr().err


@pytest.mark.parametrize("variable", [None, "10.0.0.5"])
def test_today_an_empty_host_flag_means_every_interface(runs, env, variable):
    """--host "" is given, like MCP_HTTP_HOST="": every interface, IPv4 and
    IPv6 (before #279 it was ignored for MCP_HTTP_HOST, or 0.0.0.0)."""
    env.setenv("MCP_API_KEYS", "k1:Alice")
    env.setenv("MCP_ALLOWED_HOSTS", "mcp.example.com")  # off loopback (#280)
    if variable is not None:
        env.setenv("MCP_HTTP_HOST", variable)
    cli.main(["--transport", "http", "--host", ""])
    assert runs[0]["host"] == ""


@pytest.mark.parametrize("variable", [None, "9000"])
def test_today_port_flag_0_is_any_free_port(runs, env, variable):
    """--port 0 is given: any free port, as MCP_HTTP_PORT=0 (before #279 it
    was ignored for MCP_HTTP_PORT, or 8000)."""
    env.setenv("MCP_API_KEYS", "k1:Alice")
    if variable is not None:
        env.setenv("MCP_HTTP_PORT", variable)
    cli.main(["--transport", "http", "--port", "0"])
    assert runs[0]["port"] == 0


def test_today_http_port_variable_0_reaches_run(runs, env):
    """From the variable, 0 is kept: any free port."""
    env.setenv("MCP_API_KEYS", "k1:Alice")
    env.setenv("MCP_HTTP_PORT", "0")
    cli.main(["--transport", "http"])
    assert runs[0]["port"] == 0


# --- MCP_API_KEYS: a malformed entry is refused, by position ----------------


def test_today_api_keys_ignore_empty_entries(runs, env):
    env.setenv("MCP_API_KEYS", "k1:Alice, , k3 : Carol ,k2:,")
    expected = {"k1": "Alice", "k3": "Carol", "k2": ""}
    assert server.create_server().auth.keys.valid_keys == expected
    assert cli.main(["--transport", "http"]) == 0
    assert runs.servers[-1].auth.keys.valid_keys == expected


@pytest.mark.parametrize("transport", ["stdio", "http"])
@pytest.mark.parametrize(
    "value,position",
    [
        ("k1:Alice,justakey", 2),
        ("k1:Alice,:Nobody", 2),
        (" justakey ", 1),
        ("k1:Alice,, k2 :Bob, :Carol", 4),
    ],
)
def test_today_a_malformed_api_key_entry_is_refused(
    runs, env, value, position, transport
):
    """Named by position, never by value, on every transport and by the
    entry point (before 2.0 it was skipped, silently)."""
    env.setenv("MCP_API_KEYS", value)
    with pytest.raises(SystemExit) as caught:
        cli.main(["--transport", transport])
    message = str(caught.value)
    assert message.startswith(
        f"op-mcp: invalid settings: MCP_API_KEYS (entry {position} is not key:Name)"
    )
    assert "justakey" not in message and "Alice" not in message
    assert runs == []
    with pytest.raises(settings.ConfigurationError, match="MCP_API_KEYS"):
        server.create_server()


# --- OP_MCP_FILES_DIR: an existing directory, checked at start-up -----------


@pytest.mark.parametrize("transport", ["stdio", "http"])
def test_today_a_missing_files_dir_is_refused_at_start_up(
    runs, env, tmp_path, transport
):
    """Before 2.0 the server started, and each file call failed."""
    env.setenv("MCP_API_KEYS", "k1:Alice")
    env.setenv("OP_MCP_FILES_DIR", str(tmp_path / "files"))
    with pytest.raises(SystemExit) as caught:
        cli.main(["--transport", transport])
    assert str(caught.value).startswith(
        "op-mcp: invalid settings: OP_MCP_FILES_DIR (is not a directory)"
    )
    # A home directory that can't be found: the same line, not a traceback.
    env.setenv("OP_MCP_FILES_DIR", "~nosuchuser-op-mcp/files")
    with pytest.raises(SystemExit) as caught:
        cli.main(["--transport", transport])
    assert str(caught.value).startswith(
        "op-mcp: invalid settings: OP_MCP_FILES_DIR (is not a directory)"
    )
    assert runs == []
    with pytest.raises(settings.ConfigurationError, match="OP_MCP_FILES_DIR"):
        server.create_server()


async def test_today_a_files_dir_removed_after_the_start_fails_per_call(
    runs, env, started, tmp_path
):
    """The calls go to the server main() built, in process (no HTTP request)."""
    files = tmp_path / "files"
    files.mkdir()
    env.setenv("OP_MCP_FILES_DIR", str(files))
    assert cli.main([]) == 0
    async with Client(runs.servers[-1]) as session:
        files.rmdir()
        error = await _upload_error(session, "x.txt")
        assert error.startswith(
            "Unavailable: Failed to upload attachment: OP_MCP_FILES_DIR is set on "
            "the server but is not a directory"
        )
        files.mkdir()  # back: used from the next call on
        error = await _upload_error(session, "x.txt")
    assert error.startswith("Not found: Failed to upload attachment: no file at ")
    assert repr(str(files.resolve() / "x.txt")) in error


async def test_today_a_relative_files_dir_is_resolved_at_start_up(
    runs, env, started, tmp_path
):
    """Against the working directory op-mcp starts in (before 2.0: of each
    call)."""
    (tmp_path / "a" / "files").mkdir(parents=True)
    (tmp_path / "b" / "files").mkdir(parents=True)
    env.setenv("OP_MCP_FILES_DIR", "files")
    env.chdir(tmp_path / "a")
    assert cli.main([]) == 0
    async with Client(runs.servers[-1]) as session:
        env.chdir(tmp_path / "b")
        error = await _upload_error(session, "x.txt")
    assert repr(str((tmp_path / "a" / "files" / "x.txt").resolve())) in error


# --- OPENPROJECT_PROXY: an http(s) URL with a host ---------------------------


@pytest.mark.parametrize(
    "value,proxy",
    [
        ("HTTP://127.0.0.1:9", "HTTP://127.0.0.1:9"),
        (" http://127.0.0.1:9 ", "http://127.0.0.1:9"),
        (
            "https://user:pass@proxy.example:3128/",
            "https://user:pass@proxy.example:3128/",
        ),
        ("  ", None),
    ],
)
async def test_today_an_http_proxy_is_taken_stripped(runs, env, started, value, proxy):
    """Surrounding spaces go; spaces alone mean no proxy (before 2.0 they
    were taken as the proxy)."""
    env.setenv("OPENPROJECT_PROXY", value)
    assert cli.main([]) == 0
    assert (await _served(runs.servers[-1]))["proxy"] == proxy


@pytest.mark.parametrize(
    "value",
    [
        "not a url",
        "proxy.example:3128",
        "//127.0.0.1:9",
        "socks5://127.0.0.1:9",
        "http://",
        "http://proxy.example:3128/path",
        "http://proxy.example:99999",
    ],
)
def test_today_a_proxy_that_is_not_an_http_url_is_refused(runs, env, value):
    """One line naming it, not the value (before 2.0 it was taken as it was,
    and each request failed, or for //host:port reached the proxy)."""
    env.setenv("OPENPROJECT_PROXY", value)
    with pytest.raises(SystemExit) as caught:
        cli.main([])
    message = str(caught.value)
    assert message.startswith(
        "op-mcp: invalid settings: OPENPROJECT_PROXY (must be http://host[:port] "
        "or https://host[:port])"
    )
    assert value == "http://" or value not in message  # that one is in the text
    assert runs == []


async def test_today_an_empty_proxy_variable_hides_the_files_proxy(
    runs, env, started, tmp_path
):
    (tmp_path / ".env").write_text(
        "OPENPROJECT_PROXY=http://file-proxy.example:3128\n", encoding="utf-8"
    )
    env.setenv("OPENPROJECT_PROXY", "")
    assert cli.main([]) == 0
    assert (await _served(runs.servers[-1]))["proxy"] is None


# --- The settings file sets op-mcp's settings only ---------------------------

THIRD_PARTY = {
    "FORWARDED_ALLOW_IPS": "10.9.9.9",
    "FASTMCP_CHECK_FOR_UPDATES": "off",
    "WEB_CONCURRENCY": "4",
}


@pytest.mark.parametrize("transport", ["stdio", "http"])
@pytest.mark.parametrize("chosen", ["./.env", "--env-file"])
def test_today_op_mcp_does_not_copy_the_settings_file_into_the_environment(
    runs, env, tmp_path, caplog, chosen, transport
):
    """Variables op-mcp doesn't read stay out of os.environ, and one WARNING
    names them, never their values; FASTMCP_* only for --env-file, because
    FastMCP reads ./.env itself (before 2.0 op-mcp copied the whole file)."""
    for name in (*THIRD_PARTY, "SSL_CERT_DIR"):
        env.delenv(name, raising=False)
    env.setenv("WEB_CONCURRENCY", "1")  # real: kept
    lines = "".join(f"{name}={value}\n" for name, value in THIRD_PARTY.items())
    lines += f"SSL_CERT_DIR={tmp_path}\nMCP_API_KEYS=k1:Alice\n"
    if chosen == "./.env":
        (tmp_path / ".env").write_text(lines, encoding="utf-8")
        args = []
    else:
        (tmp_path / ".env").write_text("STRAY_FROM_DOT_ENV=1\n", encoding="utf-8")
        (tmp_path / "other.env").write_text(lines, encoding="utf-8")
        args = ["--env-file", "other.env"]
    with caplog.at_level(logging.WARNING, logger="openproject_mcp.settings"):
        assert cli.main(["--transport", transport, *args]) == 0
    assert runs.servers[-1].auth.keys.valid_keys == {"k1": "Alice"}  # still read
    for name in ("FORWARDED_ALLOW_IPS", "FASTMCP_CHECK_FOR_UPDATES", "SSL_CERT_DIR"):
        assert name not in os.environ
    assert "MCP_API_KEYS" not in os.environ
    assert os.environ["WEB_CONCURRENCY"] == "1"
    assert "STRAY_FROM_DOT_ENV" not in os.environ
    named = "FORWARDED_ALLOW_IPS, SSL_CERT_DIR, WEB_CONCURRENCY"
    if chosen == "--env-file":
        named = "FASTMCP_CHECK_FOR_UPDATES, " + named
    assert f"op-mcp doesn't read {named} in " in caplog.text
    for value in ("10.9.9.9", "off", "k1", str(tmp_path)):
        assert value not in caplog.text.split(" in ", 1)[0]


def test_today_the_entry_point_does_not_copy_the_current_directorys_env_file(
    tmp_path,
):
    """./.env stays out of os.environ (before 2.0 it was copied at import),
    through the entry point's start-up, where its lifespan reads the
    OpenProject settings, and the settings in it still decide the entry
    point's authentication."""
    (tmp_path / ".env").write_text(
        "OPENPROJECT_URL=https://op.example.com\n"
        "OPENPROJECT_API_KEY=file-key\n"
        "FORWARDED_ALLOW_IPS=10.9.9.9\n"
        "FASTMCP_CHECK_FOR_UPDATES=off\n"
        f"SSL_CERT_DIR={tmp_path}\n"
        "WEB_CONCURRENCY=4\n"
        "MCP_ALLOW_UNAUTHENTICATED=1\n"
        "OP_MCP_FILES_DIR=files\n",
        encoding="utf-8",
    )
    (tmp_path / "files").mkdir()  # it must exist (#279)
    probe = (
        "import asyncio, json, os\n"
        "import fastmcp\n"
        "import openproject_mcp.server as s\n"
        "async def start():\n"
        "    async with fastmcp.Client(s.mcp):  # runs the lifespan\n"
        "        return s.get_client().base_url\n"
        "base_url = asyncio.run(start())\n"
        "names = ['FORWARDED_ALLOW_IPS', 'FASTMCP_CHECK_FOR_UPDATES',\n"
        "         'SSL_CERT_DIR', 'WEB_CONCURRENCY', 'MCP_ALLOW_UNAUTHENTICATED',\n"
        "         'OP_MCP_FILES_DIR', 'OPENPROJECT_URL', 'OPENPROJECT_API_KEY']\n"
        "print(json.dumps({'environ': {n: os.environ.get(n) for n in names},\n"
        "                  'auth': repr(s.mcp.auth), 'base_url': base_url}))\n"
    )
    result = _python(probe, tmp_path, WEB_CONCURRENCY="1", LOG_LEVEL="WARNING")
    assert result.returncode == 0, result.stderr
    seen = json.loads(result.stdout.strip().splitlines()[-1])
    assert seen == {
        "environ": {
            "FORWARDED_ALLOW_IPS": None,
            "FASTMCP_CHECK_FOR_UPDATES": None,
            "SSL_CERT_DIR": None,
            "WEB_CONCURRENCY": "1",
            "MCP_ALLOW_UNAUTHENTICATED": None,
            "OP_MCP_FILES_DIR": None,
            "OPENPROJECT_URL": None,
            "OPENPROJECT_API_KEY": None,
        },
        "auth": "None",
        "base_url": "https://op.example.com",  # read from the file
    }
    assert (
        "op-mcp doesn't read FORWARDED_ALLOW_IPS, SSL_CERT_DIR, WEB_CONCURRENCY in .env"
        in result.stderr
    )


# --- LOG_LEVEL: checked with the other settings, in any case -----------------


@pytest.mark.parametrize("value", ["debug", " DEBUG", "Warning", ""])
def test_today_the_entry_point_takes_log_level_in_any_case(tmp_path, value):
    """Nothing happens at import; the entry point, built on first use, sets
    the root level (before #279 "debug" was a traceback at import)."""
    probe = (
        "import logging\n"
        "import openproject_mcp.server as s\n"
        "s.mcp\n"
        "print(logging.getLevelName(logging.getLogger().level))\n"
    )
    result = _python(probe, tmp_path, LOG_LEVEL=value)
    assert result.returncode == 0, result.stderr
    expected = value.strip().upper() or "INFO"
    assert result.stdout.strip().splitlines()[-1] == expected


def test_today_an_unknown_log_level_stops_the_entry_point_in_one_line(tmp_path):
    """Importing the module still works; the entry point raises a
    ConfigurationError naming LOG_LEVEL, not the value (a traceback from
    logging at import before #279)."""
    probe = (
        "import openproject_mcp.server as s\n"
        "from openproject_mcp.settings import ConfigurationError\n"
        "try:\n"
        "    s.mcp\n"
        "except ConfigurationError as exc:\n"
        "    print(exc)\n"
    )
    result = _python(probe, tmp_path, LOG_LEVEL="verbose")
    assert result.returncode == 0, result.stderr
    message = result.stdout.strip().splitlines()[-1]
    assert message.startswith("invalid settings: LOG_LEVEL (must be one of")
    assert "verbose" not in message


@pytest.mark.parametrize(
    "value,returncode,line",
    [
        ("debug", 1, "Refusing to start without authentication"),
        ("verbose", 1, "op-mcp: invalid settings: LOG_LEVEL (must be one of"),
    ],
)
def test_today_op_mcp_reads_log_level_from_the_env_file_in_any_case(
    tmp_path, value, returncode, line
):
    """A known level in any case is taken ("debug" reaches the start, which
    then refuses for want of keys); an unknown one stops op-mcp with one line
    (both were tracebacks before #279)."""
    (tmp_path / ".env").write_text(f"LOG_LEVEL={value}\n", encoding="utf-8")
    result = _python(
        "from openproject_mcp.cli import main; main(['--transport', 'http'])",
        tmp_path,
        OPENPROJECT_URL="https://op.example",
        OPENPROJECT_API_KEY="op-key",
    )
    assert result.returncode == returncode
    assert "Traceback" not in result.stderr
    assert line in result.stderr
    assert "verbose" not in result.stderr
    if value == "debug":
        assert " - DEBUG - " in result.stderr  # the level applies
