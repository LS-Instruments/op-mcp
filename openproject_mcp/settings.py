"""Typed configuration (issue #34).

Read from the environment and from one ``.env`` file; real environment
variables win over the file. Which file: by default ``.env`` in the current
directory; ``use_env_file()`` picks another one, or none (``op-mcp
--env-file`` uses it). Exactly one file is read,
never the named file plus the current directory's. Variable names are
unchanged: OPENPROJECT_URL, OPENPROJECT_API_KEY, OPENPROJECT_PROXY, LOG_LEVEL.

The API key is a SecretStr, so it never appears in logs, reprs or validation
errors; use ``settings.openproject_api_key.get_secret_value()`` where the
value is really needed.
"""

from functools import lru_cache
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from pydantic import SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ConfigurationError(RuntimeError):
    """Required settings are missing or invalid."""


DEFAULT_ENV_FILE = Path(".env")  # relative: the current directory when settings load

# The settings file in use; changed only through use_env_file().
_env_file: Path | None = DEFAULT_ENV_FILE


def use_env_file(path: Path | None) -> None:
    """Read settings from this file (``None``: from the environment only).

    The file is also loaded into ``os.environ`` (without overriding real
    variables), for the settings read outside this class: MCP_API_KEYS,
    MCP_HTTP_HOST/PORT, MCP_ALLOW_UNAUTHENTICATED, MCP_ALLOWED_HOSTS,
    LOG_LEVEL at import.
    """
    global _env_file
    _env_file = path
    if path is not None:
        load_dotenv(path, override=False)
    get_settings.cache_clear()


def load_env_file_into_environ() -> None:
    """Load the settings file in use into ``os.environ`` (real variables win).

    op-mcp does this through use_env_file(); this covers the server object
    served some other way (``openproject_mcp.server:mcp``), so the variables read
    outside Settings (MCP_API_KEYS, ...) come from the same single file.
    """
    if _env_file is not None and _env_file.is_file():
        load_dotenv(_env_file, override=False)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file_encoding="utf-8",
        extra="ignore",
    )

    openproject_url: str
    openproject_api_key: SecretStr
    openproject_proxy: str | None = None
    log_level: str = "INFO"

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

    @field_validator("log_level")
    @classmethod
    def _upper_level(cls, value: str) -> str:
        return value.strip().upper() or "INFO"


def load_settings(**overrides: Any) -> Settings:
    """Read the settings, turning validation errors into a readable ConfigurationError."""
    try:
        return Settings(**{"_env_file": _env_file, **overrides})
    except ValidationError as exc:
        problems = []
        for error in exc.errors():
            field = str(error["loc"][0]) if error.get("loc") else "?"
            reason = (
                "missing"
                if error.get("type") == "missing"
                else error.get("msg", "invalid")
            )
            problems.append(f"{field.upper()} ({reason})")
        raise ConfigurationError(
            "OpenProject MCP server is not configured: "
            + ", ".join(problems)
            + ". Set them as environment variables or in a .env file in the current "
            "directory (or pass op-mcp --env-file)."
        ) from None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """The process-wide settings, read once."""
    return load_settings()
