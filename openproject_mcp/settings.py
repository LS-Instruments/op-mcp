"""Typed configuration (issue #34).

Read from the environment and from a ``.env`` file in the current directory
(``op-mcp --env-file`` loads another file into the environment); real
environment variables win over ``.env``. Variable names
are unchanged: OPENPROJECT_URL, OPENPROJECT_API_KEY, OPENPROJECT_PROXY,
LOG_LEVEL.

The API key is a SecretStr, so it never appears in logs, reprs or validation
errors; use ``settings.openproject_api_key.get_secret_value()`` where the
value is really needed.
"""

from functools import lru_cache
from typing import Any

from pydantic import SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ConfigurationError(RuntimeError):
    """Required settings are missing or invalid."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",  # relative: the current directory when settings load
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
        return Settings(**overrides)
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
