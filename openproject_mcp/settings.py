"""One typed configuration, read once at start-up (issues #34, #279).

Every setting op-mcp reads is a field of one model, read from the
environment and from one settings file; real environment variables win over
the file. Which file: ``op-mcp --env-file``, otherwise ``.env`` in the
current directory, if there is one. Exactly one file is read, never the named
file plus the current directory's.

The model has two parts, so that the server object can be built without the
OpenProject settings (the entry point ``openproject_mcp.server:mcp`` reads
those when it starts serving):

- ``ServerSettings``: the HTTP transport, client keys, files and logging;
  nothing in it is required.
- ``OpenProjectSettings``: the OpenProject URL, API key and proxy.
- ``Settings``: both, what ``op-mcp`` reads at start-up.

``op-mcp`` reads ``Settings`` once (``load_settings``) and passes it down:
``create_server(settings)`` gives it to the authentication, the files
directory and the client. Nothing outside this module reads the environment
(tests/test_settings.py checks it).

Keys are secrets (``SecretStr``), so they never appear in logs, reprs or
validation errors; use ``.get_secret_value()`` where the value is really
needed.
"""

import logging
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, NamedTuple

from dotenv import load_dotenv
from pydantic import Field, SecretStr, ValidationError, field_validator
from pydantic_settings import (
    BaseSettings,
    DotEnvSettingsSource,
    EnvSettingsSource,
    NoDecode,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    SettingsError,
)


class ConfigurationError(RuntimeError):
    """Settings are missing or invalid."""


DEFAULT_ENV_FILE = Path(".env")  # relative: the current directory when settings load

# The settings file in use: ./.env, or the one op-mcp chose
# (copy_env_file_into_environ). The process-wide settings and the server
# module's copy into os.environ read it.
_env_file: Path | None = DEFAULT_ENV_FILE

# Matched in any case, as before #279; every other name is matched exactly.
_ANY_CASE_FIELDS = frozenset(
    {"openproject_url", "openproject_api_key", "openproject_proxy", "log_level"}
)


class ClientKey(NamedTuple):
    """One entry of MCP_API_KEYS: a client's key and its user name."""

    key: SecretStr
    name: str


def _any_case_values(
    settings_cls: type[BaseSettings], values: dict[str, Any]
) -> dict[str, Any]:
    """What a case-insensitive source read, for _ANY_CASE_FIELDS only, under
    their variables' names."""
    names = {
        alias.lower(): alias
        for name, field in settings_cls.model_fields.items()
        if name in _ANY_CASE_FIELDS and isinstance(alias := field.validation_alias, str)
    }
    return {names[k.lower()]: v for k, v in values.items() if k.lower() in names}


class _AnyCaseEnv(EnvSettingsSource):
    """The environment, case-insensitively, for _ANY_CASE_FIELDS only."""

    def __call__(self) -> dict[str, Any]:
        return _any_case_values(self.settings_cls, super().__call__())


class _AnyCaseDotEnv(DotEnvSettingsSource):
    """The settings file, case-insensitively, for _ANY_CASE_FIELDS only."""

    def __call__(self) -> dict[str, Any]:
        return _any_case_values(self.settings_cls, super().__call__())


class _Base(BaseSettings):
    model_config = SettingsConfigDict(
        env_file_encoding="utf-8",
        extra="ignore",
        # Each field reads the exact name of its validation_alias
        # (_ANY_CASE_FIELDS also in any other case, see the sources).
        case_sensitive=True,
        # A rejected value is never echoed: it may be a key.
        hide_input_in_errors=True,
    )

    def __init__(self, **values: Any) -> None:
        # Fields given by name, as code and tests do, go in under their
        # variable's name. (pydantic's validate_by_name would also read a
        # lower-case variable spelled like the field from the environment.)
        fields = type(self).model_fields
        named = {}
        for name, value in values.items():
            alias = fields[name].validation_alias if name in fields else None
            named[alias if isinstance(alias, str) else name] = value
        super().__init__(**named)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        env_file = getattr(dotenv_settings, "env_file", None)
        return (
            init_settings,
            env_settings,
            _AnyCaseEnv(settings_cls, case_sensitive=False),
            dotenv_settings,
            _AnyCaseDotEnv(
                settings_cls,
                env_file=env_file,
                env_file_encoding="utf-8",
                case_sensitive=False,
            ),
        )


def _stripped_or_none(value: Any) -> Any:
    if isinstance(value, str):
        return value.strip() or None
    return value


def _parse_api_keys(value: Any) -> Any:
    """``key1:Name1,key2:Name2``; an entry without a key is skipped."""
    if not isinstance(value, str):
        return value
    keys: list[ClientKey] = []
    for pair in value.split(","):
        if ":" not in pair:
            continue
        key, name = pair.split(":", 1)
        if key.strip():
            keys.append(ClientKey(SecretStr(key.strip()), name.strip()))
    return tuple(keys)


class ServerSettings(_Base):
    """How the server is served: none of it is required."""

    log_level: str = Field("INFO", validation_alias="LOG_LEVEL")
    mcp_api_keys: Annotated[tuple[ClientKey, ...], NoDecode] = Field(
        (), validation_alias="MCP_API_KEYS"
    )
    mcp_allow_unauthenticated: bool = Field(
        False, validation_alias="MCP_ALLOW_UNAUTHENTICATED"
    )
    # As given: read only for --transport http (cli.py).
    mcp_http_host: str | None = Field(None, validation_alias="MCP_HTTP_HOST")
    mcp_http_port: str | None = Field(None, validation_alias="MCP_HTTP_PORT")
    op_mcp_files_dir: Path | None = Field(None, validation_alias="OP_MCP_FILES_DIR")
    # Read only to refuse it (auth.py).
    fastmcp_server_auth: str | None = Field(
        None, validation_alias="FASTMCP_SERVER_AUTH"
    )

    @field_validator("log_level")
    @classmethod
    def _known_level(cls, value: str) -> str:
        level = value.strip().upper() or "INFO"
        if level not in logging.getLevelNamesMapping():
            raise ValueError("must be one of DEBUG, INFO, WARNING, ERROR, CRITICAL")
        return level

    @field_validator("mcp_api_keys", mode="before")
    @classmethod
    def _api_keys(cls, value: Any) -> Any:
        return _parse_api_keys(value)

    @field_validator("mcp_allow_unauthenticated", mode="before")
    @classmethod
    def _exactly_1(cls, value: Any) -> Any:
        # Only the exact string "1" turns it on, never pydantic's "true"/"yes".
        return value if isinstance(value, bool) else value == "1"

    @field_validator("op_mcp_files_dir", mode="before")
    @classmethod
    def _files_dir(cls, value: Any) -> Any:
        return _stripped_or_none(value)

    @field_validator("fastmcp_server_auth", mode="before")
    @classmethod
    def _set_or_none(cls, value: Any) -> Any:
        return value or None

    @property
    def api_keys(self) -> dict[str, str]:
        """MCP_API_KEYS as {key: user name}."""
        return {k.key.get_secret_value(): k.name for k in self.mcp_api_keys}


class OpenProjectSettings(_Base):
    """The OpenProject instance op-mcp works with."""

    openproject_url: str = Field(validation_alias="OPENPROJECT_URL")
    openproject_api_key: SecretStr = Field(validation_alias="OPENPROJECT_API_KEY")
    openproject_proxy: str | None = Field(None, validation_alias="OPENPROJECT_PROXY")

    @field_validator("openproject_url")
    @classmethod
    def _http_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if not value.startswith(("http://", "https://")):
            raise ValueError("must start with http:// or https://")
        return value

    @field_validator("openproject_api_key")
    @classmethod
    def _non_empty_key(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("must not be empty")
        return value

    @field_validator("openproject_proxy", mode="before")
    @classmethod
    def _empty_proxy_is_none(cls, value: Any) -> Any:
        return value or None  # "OPENPROJECT_PROXY=" in .env means no proxy


class Settings(ServerSettings, OpenProjectSettings):
    """Every setting: what ``op-mcp`` reads at start-up."""


class _FilesDirSetting(_Base):
    """OP_MCP_FILES_DIR alone, for a file tool called outside an MCP request."""

    op_mcp_files_dir: Path | None = Field(None, validation_alias="OP_MCP_FILES_DIR")

    @field_validator("op_mcp_files_dir", mode="before")
    @classmethod
    def _files_dir(cls, value: Any) -> Any:
        return _stripped_or_none(value)


def _problems(exc: ValidationError) -> list[str]:
    """Each problem as "VARIABLE (reason)", never with the value."""
    problems = []
    for error in exc.errors(include_input=False, include_url=False):
        field = str(error["loc"][0]) if error.get("loc") else "?"
        reason = (
            "missing"
            if error.get("type") == "missing"
            else str(error.get("msg", "invalid")).removeprefix("Value error, ")
        )
        problems.append(f"{field.upper()} ({reason})")
    return problems


def _invalid(problems: list[str]) -> ConfigurationError:
    return ConfigurationError(
        "invalid settings: "
        + ", ".join(problems)
        + ". Set them as environment variables or in the settings file "
        "(op-mcp --env-file, otherwise .env in the current directory)."
    )


def load_settings[S: BaseSettings](
    model: type[S],
    *,
    env_file: Path | None = DEFAULT_ENV_FILE,
    **overrides: Any,
) -> S:
    """Read ``model`` from the environment and ``env_file`` (None: no file),
    with ``overrides`` winning over both. A validation error becomes one
    readable ConfigurationError that names each variable, never its value;
    so does a settings file that can't be read."""
    try:
        return model(_env_file=env_file, **overrides)
    except ValidationError as exc:
        raise _invalid(_problems(exc)) from None
    except UnicodeDecodeError:
        raise ConfigurationError(
            f"the settings file {env_file} is not UTF-8 text"
        ) from None
    except (OSError, SettingsError) as exc:
        reason = exc.strerror if isinstance(exc, OSError) else "can't be parsed"
        raise ConfigurationError(
            f"the settings file {env_file} can't be read: {reason}"
        ) from None


DEFAULT_HTTP_HOST = "0.0.0.0"
DEFAULT_HTTP_PORT = 8000


def http_address(
    settings: ServerSettings, host: str | None = None, port: int | None = None
) -> tuple[str, int]:
    """Where ``--transport http`` listens: ``--host``/``--port`` if given
    (None: not given), else MCP_HTTP_HOST/MCP_HTTP_PORT, else the defaults.
    An empty host means every interface, IPv4 and IPv6; port 0 any free
    port."""
    if host is None:
        host = settings.mcp_http_host
    if host is None:
        host = DEFAULT_HTTP_HOST
    if port is not None:
        return host, _port(port, "--port")
    variable = (settings.mcp_http_port or "").strip()
    if not variable:
        return host, DEFAULT_HTTP_PORT
    try:
        number = int(variable)
    except ValueError:
        raise _invalid([f"MCP_HTTP_PORT ({_PORT_RANGE})"]) from None
    return host, _port(number, "MCP_HTTP_PORT")


_PORT_RANGE = "must be a whole number from 0 to 65535; 0 picks a free port"


def _port(number: int, name: str) -> int:
    if not 0 <= number <= 65535:
        raise _invalid([f"{name} ({_PORT_RANGE})"])
    return number


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """The process-wide settings (the environment and ./.env), read once: for
    the entry point's start-up and the process-wide client stand-in
    (server.get_client), until #274 removes the stand-in."""
    return load_settings(Settings, env_file=_env_file)


def files_dir_outside_a_request() -> Path | None:
    """OP_MCP_FILES_DIR for a file tool called outside an MCP request (a tool
    function called directly), read now, like the process-wide client
    stand-in. Inside a request it is the server's (local_files.py)."""
    return load_settings(_FilesDirSetting).op_mcp_files_dir


def copy_env_file_into_environ(path: Path | None) -> None:
    """Use ``path`` as the settings file in use (None: none), and load it into
    ``os.environ`` (real variables win), for the programs that read their own
    variables (uvicorn, FastMCP, OpenSSL)."""
    global _env_file
    _env_file = path
    get_settings.cache_clear()
    copy_env_file_in_use_into_environ()


def copy_env_file_in_use_into_environ() -> None:
    """Load the settings file in use into ``os.environ`` (real variables win):
    for the server object served by something other than op-mcp."""
    if _env_file is not None and _env_file.is_file():
        load_dotenv(_env_file, override=False)
