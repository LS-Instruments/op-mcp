"""Typed settings and client creation without import-time globals (issue #34)."""

import ast
import logging
import os
import subprocess
import sys
from importlib import metadata
from pathlib import Path

import pytest
from fastmcp import Client
from system_env import SYSTEM_ENV

import openproject_mcp.server as server
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.settings import (
    ConfigurationError,
    ServerSettings,
    Settings,
    load_settings,
    openproject_address,
)

ENV_VARS = (
    "OPENPROJECT_URL",
    "OPENPROJECT_API_KEY",
    "OPENPROJECT_PROXY",
    "LOG_LEVEL",
    "MCP_API_KEYS",
    "MCP_HTTP_HOST",
    "MCP_HTTP_PORT",
    "MCP_ALLOWED_HOSTS",
    "MCP_ALLOW_UNAUTHENTICATED",
    "OP_MCP_FILES_DIR",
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
        "OPENPROJECT_URL=https://from-file.example\nOPENPROJECT_API_KEY=file-key\n",
        encoding="utf-8",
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
    [
        ("ftp://op.example", "k"),
        ("https://", "k"),
        ("op.example:99999", "k"),
        # A host with whitespace in it could never connect.
        ("op example", "k"),
        ("https://op .example/x", "k"),
        ("op\u00a0example", "k"),
        ("https://op.example", "  "),
    ],
)
def test_invalid_values_are_rejected_without_leaking_the_key(clean_env, url, key):
    clean_env.setenv("OPENPROJECT_URL", url)
    clean_env.setenv("OPENPROJECT_API_KEY", key)
    with pytest.raises(ConfigurationError) as exc:
        load_settings(Settings, env_file=None)
    assert "OPENPROJECT_" in str(exc.value)


@pytest.mark.parametrize(
    "given,used,changes",
    [
        ("https://op.example", "https://op.example", ()),
        (" https://op.example/// ", "https://op.example", ()),
        # Without a scheme, as typed or copied without it (#203 point 2).
        ("op.example", "https://op.example", ("added https://",)),
        ("op.example:8080/", "https://op.example:8080", ("added https://",)),
        # A page copied from the browser: cut at the first page path.
        (
            "https://op.example/projects/demo/work_packages/12/activity",
            "https://op.example",
            ("cut at /projects",),
        ),
        (
            "https://op.example/work_packages?query_id=3#top",
            "https://op.example",
            ("cut at /work_packages", "dropped the query", "dropped the fragment"),
        ),
        ("https://op.example/my/access_tokens", "https://op.example", ("cut at /my",)),
        ("https://op.example/admin/settings", "https://op.example", ("cut at /admin",)),
        ("https://op.example/api/v3", "https://op.example", ("cut at /api",)),
        # An installation under a sub-path keeps it.
        ("https://op.example/openproject", "https://op.example/openproject", ()),
        (
            "op.example/openproject/projects/demo",
            "https://op.example/openproject",
            ("added https://", "cut at /projects"),
        ),
        (
            "http://op.example:8080/openproject/my/page",
            "http://op.example:8080/openproject",
            ("cut at /my",),
        ),
        # IPv6, in brackets.
        ("[::1]:8080", "https://[::1]:8080", ("added https://",)),
        (
            "https://[2001:db8::1]:8443/projects/x",
            "https://[2001:db8::1]:8443",
            ("cut at /projects",),
        ),
        # A scheme in upper case (1.x refused it).
        ("HTTPS://op.example/", "https://op.example", ()),
        # Only whole segments are page paths.
        ("https://op.example/myprojects/", "https://op.example/myprojects", ()),
        ("https://op.example/?jump=x", "https://op.example", ("dropped the query",)),
        # An "@" after the host is no credential.
        (
            "https://op.example/openproject?owner=a@b#c@d",
            "https://op.example/openproject",
            ("dropped the query", "dropped the fragment"),
        ),
        # Nor in a page path that is cut off.
        (
            "https://op.example/projects/x/wiki/a@b",
            "https://op.example",
            ("cut at /projects",),
        ),
    ],
)
def test_the_address_is_read_as_users_paste_it(clean_env, given, used, changes):
    """ADR 0007, Q10 (#203 point 2), in every mode: https:// added when there
    is no scheme, cut at the first OpenProject page path, a sub-path kept."""
    clean_env.setenv("OPENPROJECT_URL", given)
    clean_env.setenv("OPENPROJECT_API_KEY", "k")
    settings = load_settings(Settings, env_file=None)
    assert settings.openproject_url == used
    assert settings.openproject_url_changes == changes
    assert openproject_address(given) == (used, changes)


@pytest.mark.parametrize(
    "url",
    [
        "https:///projects",
        "https://:8080",
        "//op.example",
        "::1",
        "ftp://u:s3cret-pw@op.example",
        "https://u:s3cret-pw@op.example:99999",
        "https://u:s3cret-pw@/projects",
        "https://u:s3cret-pw@op example",
    ],
)
def test_a_refused_address_stays_out_of_the_message(clean_env, url):
    """An address without a host, or that can't be one, stops op-mcp; the
    message names the variable but never holds the value or its password."""
    clean_env.setenv("OPENPROJECT_URL", url)
    clean_env.setenv("OPENPROJECT_API_KEY", "k")
    with pytest.raises(ConfigurationError) as exc:
        load_settings(Settings, env_file=None)
    message = str(exc.value)
    assert "OPENPROJECT_URL" in message
    assert url not in message
    assert "s3cret-pw" not in message


# A user name, with or without a password: op-mcp signs in with the API key,
# and aiohttp refuses a request with both, so every call failed (#437).
_USER, _PASSWORD, _HOST = "alice-user", "s3cret-pw", "op-host.example"
_MISTYPED_SCHEMES = ("https:/", "https//", "https;//", "http:/")
# A zero-width space, a byte order mark: str.strip() keeps both.
_INVISIBLE_PREFIXES = ("\u200b", "\ufeff")


@pytest.mark.parametrize(
    "url,parts",
    [
        (f"https://{_USER}@{_HOST}", (_USER,)),
        (f"https://{_USER}:{_PASSWORD}@{_HOST}", (_USER, _PASSWORD)),
        (f"https://{_USER}:@{_HOST}", (_USER,)),  # an empty password
        (f"https://:{_PASSWORD}@{_HOST}", (_PASSWORD,)),  # no user name
        (f"https://@{_HOST}", ()),  # empty credentials
        # An encoded "@" in the user name (an e-mail address) or the password.
        (
            f"https://alice%40mail.example:{_PASSWORD}@{_HOST}",
            ("alice", "alice%40mail.example", "alice@mail.example", _PASSWORD),
        ),
        (
            f"https://{_USER}:pw%40{_PASSWORD}@{_HOST}",
            (_USER, f"pw%40{_PASSWORD}", f"pw@{_PASSWORD}"),
        ),
        # An unencoded "@" in the password: still credentials.
        (f"https://{_USER}:pw@{_PASSWORD}@{_HOST}", (_USER, _PASSWORD)),
        # Without a scheme, and copied from a page: refused all the same.
        (f"{_USER}:{_PASSWORD}@{_HOST}/projects/demo", (_USER, _PASSWORD)),
        (f"http://{_USER}:{_PASSWORD}@{_HOST}:8080/openproject", (_USER, _PASSWORD)),
        # A mistyped scheme: urlsplit takes "https" for the host, and the
        # credentials land in the path.
        *(
            (f"{typo}{_USER}:{_PASSWORD}@{_HOST}", (_USER, _PASSWORD))
            for typo in _MISTYPED_SCHEMES
        ),
        # An invisible character before the scheme, which strip() keeps.
        *(
            (f"{invisible}https://{_USER}:{_PASSWORD}@{_HOST}", (_USER, _PASSWORD))
            for invisible in _INVISIBLE_PREFIXES
        ),
        # Copied from a page, the credentials before the cut.
        (f"https:/{_USER}:{_PASSWORD}@{_HOST}/projects/demo", (_USER, _PASSWORD)),
    ],
)
def test_credentials_in_the_address_are_refused_unnamed(clean_env, url, parts):
    """OPENPROJECT_URL with a user name or password stops op-mcp at start-up,
    like any invalid setting (#437), with a message that names the variable
    and why, but holds neither the user name, the password nor the address."""
    clean_env.setenv("OPENPROJECT_URL", url)
    clean_env.setenv("OPENPROJECT_API_KEY", "k")
    with pytest.raises(ConfigurationError) as exc:
        load_settings(Settings, env_file=None)
    message = str(exc.value)
    assert message.startswith(
        "invalid settings: OPENPROJECT_URL (must not hold a user name or password"
    )
    for part in (*parts, url, _HOST):
        assert part not in message
    with pytest.raises(ValueError) as direct:
        openproject_address(url)
    for part in (*parts, url, _HOST):
        assert part not in str(direct.value)


@pytest.mark.parametrize(
    "url",
    [
        f"https://{_USER}:{_PASSWORD}@{_HOST}",
        f"https:/{_USER}:{_PASSWORD}@{_HOST}",
        # A NUL before the scheme, which no environment variable can hold.
        f"\x00https://{_USER}:{_PASSWORD}@{_HOST}",
    ],
)
def test_credentials_given_by_name_are_refused_too(url):
    """The entry point's settings, built in code, are checked the same way."""
    with pytest.raises(ValueError, match="user name or password") as exc:
        Settings(_env_file=None, openproject_url=url, openproject_api_key="k")
    assert _USER not in str(exc.value) and _PASSWORD not in str(exc.value)


def test_a_proxy_keeps_its_credentials(clean_env):
    """OPENPROJECT_PROXY still takes a user name and password: they are the
    proxy's, not OpenProject's."""
    proxy = f"http://{_USER}:{_PASSWORD}@proxy.example:3128"
    clean_env.setenv("OPENPROJECT_URL", f"https://{_HOST}")
    clean_env.setenv("OPENPROJECT_API_KEY", "k")
    clean_env.setenv("OPENPROJECT_PROXY", proxy)
    loaded = load_settings(Settings, env_file=None)
    assert loaded.openproject_url == f"https://{_HOST}"
    assert loaded.openproject_proxy == proxy
    assert server.credentials_from(loaded).proxy == proxy


def test_the_address_changes_are_kept_for_settings_given_by_name():
    settings = Settings(
        _env_file=None, openproject_url="op.example/projects/x", openproject_api_key="k"
    )
    assert settings.openproject_url == "https://op.example"
    assert settings.openproject_url_changes == ("added https://", "cut at /projects")


@pytest.mark.parametrize(
    "given,level,line",
    [
        (
            "https://op.example/openproject/projects/demo?q=1",
            logging.WARNING,
            "OPENPROJECT_URL is read as https://op.example/openproject "
            "(cut at /projects; dropped the query)",
        ),
        (
            "op.example",
            logging.INFO,
            "OPENPROJECT_URL is read as https://op.example (added https://)",
        ),
    ],
)
def test_the_address_used_is_logged_at_start_up(caplog, given, level, line):
    """The client logs the address it uses, and how it read OPENPROJECT_URL
    when that changed it: as a warning when a path was cut, since a sub-path
    named like an OpenProject page is cut too (ADR 0007, Q10)."""
    from openproject_mcp.server import create_client

    settings = Settings(
        _env_file=None, openproject_url=given, openproject_api_key="op-key"
    )
    with caplog.at_level(logging.INFO):
        create_client(settings)
    (record,) = [r for r in caplog.records if "is read as" in r.getMessage()]
    assert record.levelno == level
    assert record.getMessage() == line
    assert "ready for " + line.split()[4] in caplog.text
    assert "op-key" not in caplog.text


def test_an_unchanged_address_logs_only_the_ready_line(caplog):
    from openproject_mcp.server import create_client

    settings = Settings(
        _env_file=None, openproject_url="https://op.example/", openproject_api_key="k"
    )
    with caplog.at_level(logging.INFO):
        create_client(settings)
    assert "is read as" not in caplog.text
    assert "OpenProject client ready for https://op.example " in caplog.text
    # On Windows, piped stderr may not be UTF-8 (#616).
    assert caplog.text.isascii()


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
        encoding="utf-8",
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
        env={**SYSTEM_ENV, "PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(root)},
        capture_output=True,
        text=True,
        timeout=60,
        encoding="utf-8",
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
        ({}, None, None, ("127.0.0.1", 8000)),  # loopback from 2.0 (#280)
        ({"MCP_HTTP_HOST": "", "MCP_HTTP_PORT": ""}, None, None, ("", 8000)),
        ({"MCP_HTTP_HOST": "::", "MCP_HTTP_PORT": " 9000 "}, None, None, ("::", 9000)),
        ({"MCP_HTTP_PORT": "0"}, None, None, ("127.0.0.1", 0)),
        ({"MCP_HTTP_HOST": "10.0.0.5", "MCP_HTTP_PORT": "9000"}, "", 0, ("", 0)),
        ({}, "127.0.0.1", 65535, ("127.0.0.1", 65535)),
    ],
)
def test_the_http_address(clean_env, variables, host, port, expected):
    """The flags win when given (None: not given), "" and 0 included."""
    for name, value in variables.items():
        clean_env.setenv(name, value)
    loaded = load_settings(
        ServerSettings, env_file=None, mcp_http_host=host, mcp_http_port=port
    )
    assert (loaded.mcp_http_host, loaded.mcp_http_port) == expected


def test_a_flag_is_named_in_the_error(clean_env):
    clean_env.setenv("MCP_HTTP_PORT", "abc")
    labels = {"mcp_http_port": "--port", "mcp_http_host": "--host"}
    with pytest.raises(ConfigurationError, match=r"^invalid settings: --port \("):
        load_settings(ServerSettings, env_file=None, labels=labels, mcp_http_port=-1)
    with pytest.raises(
        ConfigurationError, match=r"^invalid settings: MCP_HTTP_PORT \("
    ):
        load_settings(ServerSettings, env_file=None, labels=labels)


@pytest.mark.parametrize(
    "value,hosts",
    [
        ("", ()),
        (" , ", ()),
        (
            "mcp.example.com, *.corp.lan,10.0.0.5,[fd00::5],fd00::6,*,",
            ("mcp.example.com", "*.corp.lan", "10.0.0.5", "fd00::5", "fd00::6", "*"),
        ),
        (
            " MCP.example.test , *.corp.example ,, 192.0.2.5,[FD00::5], fd00::6,*",
            (
                "mcp.example.test",
                "*.corp.example",
                "192.0.2.5",
                "fd00::5",
                "fd00::6",
                "*",
            ),
        ),
        ("op-mcp,op_mcp", ("op-mcp", "op_mcp")),
        # IP addresses in their standard form, whatever the notation.
        ("fd00:0:0::5,[0:0:0:0:0:0:0:1]", ("fd00::5", "::1")),
        # Without a trailing dot, which names the same host (#280).
        (
            "MCP.example.test.,*.corp.example.,192.0.2.5.",
            ("mcp.example.test", "*.corp.example", "192.0.2.5"),
        ),
    ],
)
def test_allowed_hosts_are_a_comma_list(clean_env, value, hosts):
    """In the form the HTTP guard compares (http_guard.py, #280): names in
    lower case without a trailing dot, IP addresses in their standard form,
    IPv6 without brackets."""
    clean_env.setenv("MCP_ALLOWED_HOSTS", value)
    assert load_settings(ServerSettings, env_file=None).mcp_allowed_hosts == hosts


@pytest.mark.parametrize(
    "value,reason",
    [
        ("https://x", "entry 1: list the host name only"),
        ("ok.example,x/y", "entry 2: list the host name only"),
        ("x:8443", "entry 1: list the name only, without a port"),
        ("[::1]:8000", "entry 1: list the name only, without a port"),
        ("x y", "entry 1 is not a host name"),
        ("mcp*", "entry 1 is not a host name"),
        ("*example.com", "entry 1 is not a host name"),
        ("mcp.example.com*", "entry 1 is not a host name"),
        ("*.", "entry 1 is not a host name"),
        ("a.*.example.com", "entry 1 is not a host name"),
        ("*.*.example.com", "entry 1 is not a host name"),
        ("ok.example,foo.*.example", "entry 2 is not a host name"),
        # #280's cases, each after a valid entry.
        ("ok.example,https://mcp.example.test", "entry 2: list the host name only"),
        ("ok.example,mcp.example.test/mcp", "entry 2: list the host name only"),
        ("ok.example,mcp.example.test:8443", "entry 2: list the name only, without"),
        ("ok.example,192.0.2.5:8000", "entry 2: list the name only, without a port"),
        ("ok.example,[mcp.example.test]", "entry 2 is not an IPv6 address"),
        ("ok.example,**", "entry 2 is not a host name"),
        ("ok.example,mcp example.test", "entry 2 is not a host name"),
        ("ok.example,mcp..example.test", "entry 2 is not a host name"),
        ("ok.example,mcp.example.test..", "entry 2 is not a host name"),
        ("ok.example,.", "entry 2 is not a host name"),
    ],
)
def test_allowed_hosts_refused(clean_env, value, reason):
    """'*' only alone or as a leading '*.': fastmcp matches with fnmatch, so
    'mcp*' would match mcp.example.com.attacker.net. The reason names the
    entry's position, never its value."""
    clean_env.setenv("MCP_ALLOWED_HOSTS", value)
    with pytest.raises(ConfigurationError) as caught:
        load_settings(ServerSettings, env_file=None)
    message = str(caught.value)
    assert message.startswith(f"invalid settings: MCP_ALLOWED_HOSTS ({reason}")
    problem = message.removeprefix("invalid settings: ").partition(". Set them")[0]
    entry = value.rpartition(",")[2]
    assert entry not in problem.replace("'*.'", "")  # the hint names '*.'


@pytest.mark.parametrize(
    "name",
    [
        "openproject_url",
        "Openproject_Url",
        "log_level",
        "mcp_api_keys",
        "mcp_http_port",
        "op_mcp_files_dir",
    ],
)
@pytest.mark.skipif(sys.platform == "win32", reason="case-insensitive environment")
def test_names_are_matched_exactly(clean_env, tmp_path, name):
    """Lower- or mixed-case spellings are not op-mcp's settings, in the
    environment or the file (#279)."""
    clean_env.setenv(name, "junk value")
    env_file = tmp_path / ".env"
    env_file.write_text(f"{name.lower()}=junk value\n", encoding="utf-8")
    loaded = load_settings(ServerSettings, env_file=env_file)
    assert loaded == ServerSettings(_env_file=None)


@pytest.mark.parametrize("value,expected", [("1", True), ("0", False), ("", False)])
def test_allow_unauthenticated_is_1_or_0(clean_env, value, expected):
    clean_env.setenv("MCP_ALLOW_UNAUTHENTICATED", value)
    loaded = load_settings(ServerSettings, env_file=None)
    assert loaded.mcp_allow_unauthenticated is expected


def test_no_secret_reaches_an_error(clean_env):
    """Neither a client key nor the OpenProject key is ever in the message."""
    clean_env.setenv("MCP_API_KEYS", "k1-secret:Alice,stray-secret-key")
    clean_env.setenv("OPENPROJECT_URL", "op-secret-url")
    clean_env.setenv("OPENPROJECT_API_KEY", "  ")
    clean_env.setenv("OPENPROJECT_PROXY", "http://user:proxy-secret@:x")
    with pytest.raises(ConfigurationError) as caught:
        load_settings(Settings, env_file=None)
    message = str(caught.value)
    for secret in ("k1-secret", "stray-secret-key", "op-secret-url", "proxy-secret"):
        assert secret not in message
    assert "MCP_API_KEYS (entry 2 is not key:Name)" in message
    assert "OPENPROJECT_API_KEY (must not be empty)" in message
    assert "OPENPROJECT_PROXY (must be" in message


def test_a_proxy_password_is_neither_logged_nor_shown(clean_env, caplog):
    """OPENPROJECT_PROXY may carry credentials: the logs and repr show the
    proxy without them."""
    from openproject_mcp.server import create_client

    clean_env.setenv("OPENPROJECT_URL", "https://op.example.com")
    clean_env.setenv("OPENPROJECT_API_KEY", "op-key")
    clean_env.setenv("OPENPROJECT_PROXY", "http://alice:pr0xy-pass@192.0.2.5:3128")
    loaded = load_settings(Settings, env_file=None)
    assert "pr0xy-pass" not in repr(loaded)
    with caplog.at_level(logging.INFO):
        client = create_client(loaded)
    assert client.proxy == "http://alice:pr0xy-pass@192.0.2.5:3128"
    assert "(proxy: http://192.0.2.5:3128)" in caplog.text
    assert "Using proxy: http://192.0.2.5:3128" in caplog.text
    assert "pr0xy-pass" not in caplog.text and "alice" not in caplog.text


def test_the_files_dir_is_resolved_at_start_up(clean_env, tmp_path, monkeypatch):
    (tmp_path / "files").mkdir()
    monkeypatch.chdir(tmp_path)
    clean_env.setenv("OP_MCP_FILES_DIR", " files ")
    loaded = load_settings(ServerSettings, env_file=None)
    assert loaded.op_mcp_files_dir == (tmp_path / "files").resolve()
    clean_env.setenv("OP_MCP_FILES_DIR", "")
    assert load_settings(ServerSettings, env_file=None).op_mcp_files_dir is None


def test_the_warning_names_other_variables_never_values(tmp_path, caplog):
    """The settings file sets op-mcp's settings only (#279): what else it
    holds is named, any other line only counted. A key pasted on a line of
    its own would otherwise be logged as a name: a hex key reads as a name
    without a value, a padded base64 key as a name with the value "="."""
    from openproject_mcp.settings import warn_about_other_variables

    pasted = (
        "9f8e7d6c5b4a-pasted-api-token",
        "abcdef0123456789abcdef0123456789",
        "abcDEFghi==",
        "QmFzZTY0VG9rZW4=",
        "ABCDEF0123==",
        "FEDCBA9876543210",
    )
    env_file = tmp_path / "op-mcp.env"
    env_file.write_text(
        "OPENPROJECT_URL=https://op.example\n"
        + "".join(f"{line}\n" for line in pasted)
        + 'export SSL_CERT_FILE="/etc/ssl/corp-ca.pem"\n'
        "openproject_api_key=lower-case-secret\n"
        "FASTMCP_CHECK_FOR_UPDATES=off\n"
        "EMPTY_ONE=\n",
        encoding="utf-8",
    )
    with caplog.at_level(logging.WARNING, logger="openproject_mcp.settings"):
        warn_about_other_variables(env_file)
    assert (
        "op-mcp doesn't read EMPTY_ONE, FASTMCP_CHECK_FOR_UPDATES, SSL_CERT_FILE, "
        f"openproject_api_key in {env_file}" in caplog.text
    )
    # pydantic-settings 2.17 drops a line without "=" before op-mcp sees it, so
    # the warning misses those lines until op-mcp counts them itself (#748).
    major, minor = metadata.version("pydantic-settings").split(".")[:2]
    drops = (int(major), int(minor)) >= (2, 17)
    counted = [line for line in pasted if "=" in line or not drops]
    assert (
        f"{len(counted)} line(s) in {env_file} are not NAME=value with an "
        "upper-case NAME" in caplog.text
    )
    for secret in ("corp-ca.pem", "lower-case-secret", "off\n"):
        assert secret not in caplog.text
    for line in pasted:
        assert line.rstrip("=")[:10] not in caplog.text


def test_the_warning_leaves_fastmcp_names_to_fastmcp_in_its_env_file(
    tmp_path, monkeypatch, caplog
):
    """FastMCP reads FASTMCP_* from .env in the current directory itself."""
    from openproject_mcp.settings import warn_about_other_variables

    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(
        "FASTMCP_CHECK_FOR_UPDATES=off\nLOG_LEVEL=INFO\n", encoding="utf-8"
    )
    with caplog.at_level(logging.WARNING, logger="openproject_mcp.settings"):
        warn_about_other_variables(Path(".env"))
        warn_about_other_variables(None)
    assert caplog.text == ""
