"""The results of the connection tools (tools/connection.py).

No hidden fields: the text prints only what the payload carries.
"""

from pydantic import Field

from openproject_mcp.results.base import Notice, ResultModel


class Connection(ResultModel):
    """What test_connection found: the OpenProject instance, its version and
    whether op-mcp supports that version."""

    instance_name: str | None = Field(
        description="The instance's name; null when OpenProject sends none."
    )
    openproject_version: str | None = Field(
        description="The OpenProject version the server runs, as it reports it; "
        "null when it doesn't report it to this API key (it does to admin keys "
        "only)."
    )
    supported: bool | None = Field(
        description="Whether op-mcp supports that version (the last four major "
        "versions); null when the version isn't reported or can't be read. A "
        "notice says why it is false, or null for a version it can't read."
    )
    notices: list[Notice] = Field(
        description="What to know about this answer. Codes: "
        "version_unsupported (older than the supported versions), "
        "version_untested (newer than the tested ones), version_unreadable "
        "(the version can't be read), system_user (the API key belongs to "
        "OpenProject's built-in System user)."
    )


class CurrentUser(ResultModel):
    """The user the API key belongs to (OpenProject's /users/me)."""

    id: int = Field(
        description="User ID: pass it as user_id or assignee_id for a request "
        "about 'me'."
    )
    name: str = Field(description="The user's name, as OpenProject shows it.")
    email: str | None = Field(
        description="Email address; null when OpenProject sends none (the "
        "System user has none)."
    )
    login: str = Field(
        description="Login name; empty for OpenProject's built-in System user."
    )
    status: str = Field(
        description="Account status: active, registered, locked or invited."
    )
    admin: bool = Field(description="Whether the user is an administrator.")
    notices: list[Notice] = Field(
        description="What to know about this answer. Codes: system_user (the "
        "API key belongs to OpenProject's built-in System user)."
    )
