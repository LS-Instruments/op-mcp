"""One typed configuration, read once at start-up (issues #34, #279).

Every setting op-mcp reads is a field of one model, read from the
environment and from one settings file; real environment variables win over
the file. Which file: ``op-mcp --env-file``, otherwise ``.env`` in the
current directory, if there is one. Exactly one file is read, never the named
file plus the current directory's. The file sets op-mcp's settings only: it is
never copied into ``os.environ``, and the variables in it that aren't op-mcp's
are named in a warning (``warn_about_other_variables``).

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

import ipaddress
import logging
import re
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, NamedTuple, Self
from urllib.parse import urlsplit, urlunsplit

from pydantic import (
    Field,
    ModelWrapValidatorHandler,
    PrivateAttr,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticUseDefault
from pydantic_settings import (
    BaseSettings,
    DotEnvSettingsSource,
    NoDecode,
    SettingsConfigDict,
    SettingsError,
)


class ConfigurationError(RuntimeError):
    """Settings are missing or invalid."""


DEFAULT_ENV_FILE = Path(".env")  # relative: the current directory when settings load

logger = logging.getLogger(__name__)

# Loopback from 2.0 (#280): any other address also needs MCP_ALLOWED_HOSTS.
DEFAULT_HTTP_HOST = "127.0.0.1"
DEFAULT_HTTP_PORT = 8000


class ClientKey(NamedTuple):
    """One entry of MCP_API_KEYS: a client's key and its user name."""

    key: SecretStr
    name: str


class _Base(BaseSettings):
    model_config = SettingsConfigDict(
        env_file_encoding="utf-8",
        extra="ignore",
        # Each field reads exactly the upper-case name of its validation_alias.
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


def _empty_is_unset(value: Any) -> Any:
    """An empty value (spaces only included) means the default."""
    if isinstance(value, str) and not value.strip():
        raise PydanticUseDefault()
    return value


def _stripped(value: Any) -> Any:
    return value.strip() if isinstance(value, str) else value


def _items(value: str) -> list[tuple[int, str]]:
    """A comma-separated list's non-empty items, stripped, by position (1-based)."""
    return [
        (position, item.strip())
        for position, item in enumerate(value.split(","), start=1)
        if item.strip()
    ]


def _parse_api_keys(value: Any) -> Any:
    """``key1:Name1,key2:Name2``; an empty item (a trailing comma) is ignored."""
    if not isinstance(value, str):
        return value
    keys: list[ClientKey] = []
    for position, item in _items(value):
        key, colon, name = item.partition(":")
        if not colon or not key.strip():
            raise ValueError(f"entry {position} is not key:Name")
        keys.append(ClientKey(SecretStr(key.strip()), name.strip()))
    return tuple(keys)


def _ip_address(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


_HOST_NAME = re.compile(r"[A-Za-z0-9_.-]+")
_HOST_ONLY = "the address only, e.g. 127.0.0.1 or 0.0.0.0; the port is MCP_HTTP_PORT"


def _listen_address(value: Any) -> Any:
    """MCP_HTTP_HOST: an IP address (IPv6 without brackets) or a host name,
    without a scheme, path or port. Empty: every interface, IPv4 and IPv6."""
    if not isinstance(value, str) or value == "" or _ip_address(value):
        return value
    if not _HOST_NAME.fullmatch(value):
        raise ValueError(_HOST_ONLY)
    return value


# A host name: labels of letters, digits, "-" and "_", separated by single dots.
_HOST_LABELS = re.compile(r"[a-z0-9_-]+(\.[a-z0-9_-]+)*")


def _allowed_host(position: int, item: str) -> str:
    """One MCP_ALLOWED_HOSTS entry, in the form the HTTP transport's guard
    compares it with (http_guard.py, #280): a host name, in lower case and
    without a trailing dot (``mcp.example.com.`` names the same host); an IP
    address, in its standard form (IPv6 given bare or in brackets, kept
    bare); ``*``; or ``*.`` followed by a name."""
    item = item.lower()
    if item == "*":
        return item
    if "/" in item:
        raise ValueError(
            f"entry {position}: list the host name only, e.g. mcp.example.com"
        )
    bracketed = item.startswith("[") and item.endswith("]")
    address = item[1:-1] if bracketed else item.removesuffix(".")
    try:
        return str(ipaddress.ip_address(address))
    except ValueError:
        pass
    if bracketed:
        raise ValueError(f"entry {position} is not an IPv6 address")
    if ":" in item:
        raise ValueError(f"entry {position}: list the name only, without a port")
    if not _HOST_LABELS.fullmatch(address.removeprefix("*.")):
        raise ValueError(
            f"entry {position} is not a host name ('*' only alone or as '*.' "
            "followed by a name)"
        )
    return address


def _port_number(value: Any) -> Any:
    """0-65535; 0 picks a free port."""
    if isinstance(value, bool):
        raise ValueError(_PORT_RANGE)
    if isinstance(value, str):
        try:
            value = int(value.strip())
        except ValueError:
            raise ValueError(_PORT_RANGE) from None
    if isinstance(value, int) and not 0 <= value <= 65535:
        raise ValueError(_PORT_RANGE)
    return value


_PORT_RANGE = "must be a whole number from 0 to 65535; 0 picks a free port"


class ServerSettings(_Base):
    """How the server is served: none of it is required."""

    log_level: str = Field("INFO", validation_alias="LOG_LEVEL")
    mcp_api_keys: Annotated[tuple[ClientKey, ...], NoDecode] = Field(
        (), validation_alias="MCP_API_KEYS"
    )
    mcp_allow_unauthenticated: bool = Field(
        False, validation_alias="MCP_ALLOW_UNAUTHENTICATED"
    )
    # The host names the HTTP transport answers to, besides loopback
    # (http_guard.py); needed to listen off loopback (cli.py, #280).
    mcp_allowed_hosts: Annotated[tuple[str, ...], NoDecode] = Field(
        (), validation_alias="MCP_ALLOWED_HOSTS"
    )
    mcp_http_host: str = Field(DEFAULT_HTTP_HOST, validation_alias="MCP_HTTP_HOST")
    mcp_http_port: int = Field(DEFAULT_HTTP_PORT, validation_alias="MCP_HTTP_PORT")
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
    def _1_or_0(cls, value: Any) -> Any:
        # Exactly "1" is on, exactly "0" or empty off; never pydantic's
        # "true"/"yes", which meant "off" before 2.0.
        if isinstance(value, bool):
            return value
        if value in ("1", "0", ""):
            return value == "1"
        raise ValueError("must be 1, or 0, or unset")

    @field_validator("mcp_allowed_hosts", mode="before")
    @classmethod
    def _allowed_hosts(cls, value: Any) -> Any:
        if not isinstance(value, str):
            return value
        return tuple(_allowed_host(position, item) for position, item in _items(value))

    @field_validator("mcp_http_host", mode="before")
    @classmethod
    def _host(cls, value: Any) -> Any:
        return _listen_address(value)

    @field_validator("mcp_http_port", mode="before")
    @classmethod
    def _port(cls, value: Any) -> Any:
        return _port_number(_empty_is_unset(value))

    @field_validator("op_mcp_files_dir", mode="before")
    @classmethod
    def _files_dir(cls, value: Any) -> Any:
        return _stripped(_empty_is_unset(value))

    @field_validator("op_mcp_files_dir")
    @classmethod
    def _existing_directory(cls, value: Path | None) -> Path | None:
        # Resolved once, at start-up: a relative value is relative to the
        # directory op-mcp starts in.
        if value is None:
            return None
        try:
            directory = value.expanduser()
        except RuntimeError:  # ~name of an unknown user
            raise ValueError("is not a directory") from None
        if not directory.is_dir():
            raise ValueError("is not a directory")
        return directory.resolve()

    @field_validator("fastmcp_server_auth", mode="before")
    @classmethod
    def _set_or_none(cls, value: Any) -> Any:
        return value or None

    @property
    def api_keys(self) -> dict[str, str]:
        """MCP_API_KEYS as {key: user name}."""
        return {k.key.get_secret_value(): k.name for k in self.mcp_api_keys}


_PROXY_FORM = "must be http://host[:port] or https://host[:port]"


def _proxy_url(value: Any) -> Any:
    """An http(s) URL with a host and nothing after it but an optional port
    (credentials allowed); the scheme in any case; surrounding spaces
    stripped; empty: no proxy."""
    if not isinstance(value, str):
        return value
    value = value.strip()
    if not value:
        return None
    try:
        parts = urlsplit(value)
        parts.port  # noqa: B018 - raises ValueError for an invalid port
    except ValueError:
        raise ValueError(_PROXY_FORM) from None
    if (
        parts.scheme.lower() not in ("http", "https")
        or not parts.hostname
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
    ):
        raise ValueError(_PROXY_FORM)
    return value


# The first path segment of an OpenProject page or of its API: an address
# copied from such a page is cut there (ADR 0007, Q10; #203), one copied from
# another page is not (decided on #203, comment 7462552971). An
# installation under a sub-path (https://host/openproject) keeps it, unless
# the sub-path itself is named like one of these.
OPENPROJECT_PAGE_PATHS = ("projects", "work_packages", "my", "admin", "api")
_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://")
_ADDRESS_FORM = "must be an address such as https://openproject.example.com"
_NO_CREDENTIALS = (
    "must not hold a user name or password: op-mcp signs in with "
    "OPENPROJECT_API_KEY only"
)


class OpenProjectAddress(NamedTuple):
    """OPENPROJECT_URL as op-mcp uses it, and what it changed to get there."""

    url: str
    changes: tuple[str, ...]


def openproject_address(value: str) -> OpenProjectAddress:
    """OPENPROJECT_URL read as the address of OpenProject.

    Surrounding spaces and trailing slashes go. Without a scheme, https:// is
    added. The address is cut at the first OpenProject page path (a segment
    in OPENPROJECT_PAGE_PATHS: /projects, /work_packages, /my, /admin, /api),
    and a query or fragment is dropped, so an address copied from one of
    those pages is cut back to OpenProject's; a sub-path before it stays.
    Credentials in the address (a user name, with or without a password) are
    refused (#437): op-mcp signs in with the API key, and aiohttp refuses a
    request with both, so every call would fail. So is an "@" in the sub-path
    that stays, where a mistyped scheme ("https:/user:pw@host") puts them.

    Raises:
        ValueError: a scheme other than http or https, credentials (in the
            host, or pushed into the path by a mistyped scheme), no host,
            a host with whitespace in it, or an invalid port. The message
            never holds the value, nor any part of it.
    """
    changes: list[str] = []
    value = value.strip()
    if not _SCHEME.match(value):
        value = "https://" + value
        changes.append("added https://")
    try:
        parts = urlsplit(value)
        parts.port  # noqa: B018 - raises ValueError for an invalid port
    except ValueError:
        raise ValueError(_ADDRESS_FORM) from None
    if parts.scheme not in ("http", "https"):
        raise ValueError("must start with http:// or https://")
    # Any "@" in the host part is userinfo (urlsplit takes the host after the
    # last one): "user@", "user:password@", "user:@", even an empty "@".
    if "@" in parts.netloc:
        raise ValueError(_NO_CREDENTIALS)
    # A host with whitespace (a typo, a bad paste) could never connect: refuse
    # it at start-up rather than at the first call (#279).
    if not parts.hostname or any(c.isspace() for c in parts.hostname):
        raise ValueError(_ADDRESS_FORM)
    segments = parts.path.split("/")
    for position, segment in enumerate(segments):
        if segment in OPENPROJECT_PAGE_PATHS:
            segments = segments[:position]
            changes.append(f"cut at /{segment}")
            break
    if parts.query:
        changes.append("dropped the query")
    if parts.fragment:
        changes.append("dropped the fragment")
    path = "/".join(segments).rstrip("/")
    # A mistyped scheme ("https:/", "https//") or an invisible character
    # before it makes urlsplit take a fake host and leaves "user:pw@host" in
    # the path: an OpenProject sub-path never holds an "@" (#437). One in a
    # page path that was cut off, or in the query or fragment, is dropped.
    if "@" in path:
        raise ValueError(_NO_CREDENTIALS)
    return OpenProjectAddress(
        urlunsplit((parts.scheme, parts.netloc, path, "", "")), tuple(changes)
    )


class OpenProjectSettings(_Base):
    """The OpenProject instance op-mcp works with."""

    openproject_url: str = Field(validation_alias="OPENPROJECT_URL")
    openproject_api_key: SecretStr = Field(validation_alias="OPENPROJECT_API_KEY")
    # May carry a password: kept out of repr, and logged without it.
    openproject_proxy: str | None = Field(
        None, validation_alias="OPENPROJECT_PROXY", repr=False
    )
    # What reading OPENPROJECT_URL changed (openproject_address), for the
    # start-up log (server.create_client).
    _openproject_url_changes: tuple[str, ...] = PrivateAttr(())

    @field_validator("openproject_url")
    @classmethod
    def _http_url(cls, value: str) -> str:
        return openproject_address(value).url

    @model_validator(mode="wrap")
    @classmethod
    def _remember_the_address_changes(
        cls, data: Any, handler: ModelWrapValidatorHandler[Self]
    ) -> Self:
        settings = handler(data)
        given = data.get("OPENPROJECT_URL") if isinstance(data, dict) else None
        if isinstance(given, str):
            settings._openproject_url_changes = openproject_address(given).changes
        return settings

    @property
    def openproject_url_changes(self) -> tuple[str, ...]:
        """What op-mcp changed to read OPENPROJECT_URL as ``openproject_url``
        ("added https://", "cut at /projects", ...): empty when it changed
        nothing but spaces and trailing slashes."""
        return self._openproject_url_changes

    @field_validator("openproject_api_key")
    @classmethod
    def _non_empty_key(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("must not be empty")
        return value

    @field_validator("openproject_proxy", mode="before")
    @classmethod
    def _proxy(cls, value: Any) -> Any:
        return _proxy_url(value)


class Settings(ServerSettings, OpenProjectSettings):
    """Every setting: what ``op-mcp`` reads at start-up."""


class _FilesDirSetting(_Base):
    """OP_MCP_FILES_DIR alone, unchecked, for a file tool called outside an
    MCP request (local_files.py checks it at each call)."""

    op_mcp_files_dir: Path | None = Field(None, validation_alias="OP_MCP_FILES_DIR")

    @field_validator("op_mcp_files_dir", mode="before")
    @classmethod
    def _files_dir(cls, value: Any) -> Any:
        return _stripped(_empty_is_unset(value))


def _problems(
    exc: ValidationError, labels: Mapping[str, str] | None = None
) -> list[str]:
    """Each problem as "VARIABLE (reason)", never with the value; a value
    that came from a command-line option is named by its label."""
    labels = labels or {}
    problems = []
    for error in exc.errors(include_input=False, include_url=False):
        field = str(error["loc"][0]) if error.get("loc") else "?"
        reason = (
            "missing"
            if error.get("type") == "missing"
            else str(error.get("msg", "invalid")).removeprefix("Value error, ")
        )
        problems.append(f"{labels.get(field, field.upper())} ({reason})")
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
    labels: Mapping[str, str] | None = None,
    **overrides: Any,
) -> S:
    """Read ``model`` from the environment and ``env_file`` (None: no file).

    ``overrides`` (by field name) win over both; None means "not given", so
    "" and 0 count. ``labels`` names the command-line option an override came
    from ({"mcp_http_port": "--port"}), for the error. A validation error
    becomes one readable ConfigurationError that names each variable, never
    its value; so does a settings file that can't be read.
    """
    given = {name: value for name, value in overrides.items() if value is not None}
    fields = model.model_fields
    names = {
        str(fields[name].validation_alias): label
        for name, label in (labels or {}).items()
        if name in given
    }
    try:
        return model(_env_file=env_file, **given)
    except ValidationError as exc:
        raise _invalid(_problems(exc, names)) from None
    except UnicodeDecodeError:
        raise ConfigurationError(
            f"the settings file {env_file} is not UTF-8 text"
        ) from None
    except (OSError, SettingsError) as exc:
        reason = exc.strerror if isinstance(exc, OSError) else "can't be parsed"
        raise ConfigurationError(
            f"the settings file {env_file} can't be read: {reason}"
        ) from None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """The process-wide settings (the environment and ./.env), read once: for
    the entry point's start-up and the process-wide client (server.get_client),
    which servers created without a client serve, and which deps.get_client()
    falls back to outside an MCP request or in a server whose lifespan yields
    no client factory."""
    return load_settings(Settings)


def files_dir_outside_a_request() -> Path | None:
    """OP_MCP_FILES_DIR for a file tool called outside an MCP request (a tool
    function called directly), read now, like the process-wide client.
    Inside a request it is the server's (local_files.py)."""
    return load_settings(_FilesDirSetting).op_mcp_files_dir


# A name the warning may log: upper case, the convention for variables. A
# padded base64 key pasted on a line of its own reads as NAME=value
# ("abcDEF==" is abcDEF="="), so a mixed-case "name" may be a secret.
_LOGGABLE_NAME = re.compile(r"[A-Z_][A-Z0-9_]*")


def warn_about_other_variables(env_file: Path | None) -> None:
    """Log one WARNING naming the variables in the settings file that are not
    op-mcp's settings: the file sets op-mcp's settings only, and is not
    copied into the process environment, so no other program sees them.

    Names only, never values. Only an upper-case NAME=value is named (or one
    of op-mcp's own names in the wrong case); any other line is only
    counted, because its "name" may be a key pasted on a line of its own.
    FASTMCP_* names are left out for .env in the current directory, which
    FastMCP reads itself.
    """
    if env_file is None or not env_file.is_file():
        return
    # The file as the settings read it (quotes, export, ${VAR}), names as
    # written; a line without "=" has the value None.
    entries = DotEnvSettingsSource(
        Settings, env_file=env_file, env_file_encoding="utf-8", case_sensitive=True
    ).env_vars
    ours = {str(field.validation_alias) for field in Settings.model_fields.values()}
    fastmcp_reads_it = env_file.resolve() == (Path.cwd() / ".env").resolve()

    def is_a_name(name: str, value: str | None) -> bool:
        return (
            value is not None
            # "NAME==": the "=" of a padded key, not a value.
            and not (value and value.strip("=") == "")
            and bool(_LOGGABLE_NAME.fullmatch(name) or name.upper() in ours)
        )

    named = [name for name, value in entries.items() if is_a_name(name, value)]
    others = sorted(
        name
        for name in named
        if name not in ours and not (fastmcp_reads_it and name.startswith("FASTMCP_"))
    )
    unreadable = len(entries) - len(named)
    if others:
        logger.warning(
            "op-mcp doesn't read %s in %s: the settings file sets op-mcp's "
            "settings only. Set variables for other programs in the "
            "environment.",
            ", ".join(others),
            env_file,
        )
    if unreadable:
        logger.warning(
            "%d line(s) in %s are not NAME=value with an upper-case NAME and "
            "were ignored (not named: one may be a pasted key).",
            unreadable,
            env_file,
        )
