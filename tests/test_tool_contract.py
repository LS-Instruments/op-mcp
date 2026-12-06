"""What every tool publishes, beyond its name and parameters (#147, ADR 0002).

Every tool returns a result model (``openproject_mcp/results/``) and
publishes its output schema next to the Markdown text: the registration
helper (``registry.Area.tool``) renders the model as the text block and sends
its JSON dump as ``structuredContent``, and fastmcp infers the schema from
the function's return annotation. A published schema is part of the
semantic-versioning contract (docs/versioning.md), so each one must pass the
checks of ADR 0002, part 6 (``tests/output_contract.py``):

- the root is an object, never wrapped by fastmcp as ``{"result": ...}``;
- nowhere ``x-fastmcp-wrap-result``, ``additionalProperties: false``,
  ``$ref`` or ``title``;
- every property is required, described and snake_case;
- the function's return annotation is a result model with a renderer;
- clients list the same schema in both protocol eras.

The tools move area by area (#277). Until then the ones still returning
``str`` are in ``PENDING``: they publish no output schema, because fastmcp
would infer ``{result: string}`` and duplicate the text into
``structuredContent``. ``PENDING`` may only shrink, and must be empty before
2.0.0 is released (``test_no_tool_is_pending_from_2_0_0``). Publishing a
schema on a tool that had none is additive.
"""

import inspect
import re

import pytest
from fastmcp import Client
from output_contract import ERAS, listing, schema_of, schema_violations
from pydantic import BaseModel, ConfigDict, Field
from result_area import Sample

import openproject_mcp.server as server
from openproject_mcp.presentation import has_renderer
from openproject_mcp.results import ResultModel
from openproject_mcp.server import mcp
from openproject_mcp.utils.tool_docs import EXPERIMENTAL, render
from openproject_mcp.version import __version__

# The tools that still return str, by area (#277): each area's migration
# removes its tools, and the closing pull request empties the set.
PENDING = frozenset(
    {
        # connection
        "test_connection",
        "check_permissions",
        # work_packages
        "list_work_packages",
        "search_work_packages",
        "create_work_package",
        "update_work_package",
        "get_work_package",
        "get_work_package_allowed_values",
        "delete_work_package",
        "list_types",
        "list_statuses",
        "list_priorities",
        "add_work_package_comment",
        "list_work_package_activities",
        # projects
        "list_projects",
        "get_project",
        "create_project",
        "update_project",
        "delete_project",
        # users
        "list_users",
        "get_user",
        "list_roles",
        "get_role",
        # memberships
        "list_memberships",
        "get_membership",
        "create_membership",
        "update_membership",
        "delete_membership",
        # hierarchy
        "list_work_package_children",
        # relations
        "create_work_package_relation",
        "list_work_package_relations",
        "get_work_package_relation",
        "update_work_package_relation",
        "delete_work_package_relation",
        # time_entries
        "list_time_entries",
        "create_time_entry",
        "update_time_entry",
        "delete_time_entry",
        "list_time_entry_activities",
        # versions
        "list_versions",
        "create_version",
        # news
        "list_news",
        "create_news",
        "get_news",
        "update_news",
        "delete_news",
        # attachments
        "list_attachments",
        "get_attachment",
        "download_attachment",
        "upload_attachment",
        "delete_attachment",
        # sprints
        "list_sprints",
        "get_sprint",
        "list_sprint_work_packages",
        "list_backlog_work_packages",
    }
)


async def _listed(mode: str = "auto") -> dict:
    """The tools as a client lists them, in the protocol era ``mode``."""
    async with Client(server.create_server(client=object()), mode=mode) as client:
        assert client.protocol_version == ERAS[mode]
        return {tool.name: tool for tool in await client.list_tools()}


async def test_pending_names_only_registered_tools():
    tools = {t.name for t in await mcp.list_tools()}
    assert tools, "no tools registered"
    assert sorted(PENDING - tools) == []


async def test_pending_tools_publish_no_output_schema():
    for tools in (
        {t.name: t for t in await mcp.list_tools()},
        await _listed(),
    ):
        with_schema = sorted(n for n in PENDING if tools[n].output_schema)
        assert with_schema == [], (
            "a tool returning str publishes no output schema (registry.Area.tool); "
            "a tool that returns a result model leaves PENDING"
        )


async def test_every_other_tool_publishes_a_reviewed_output_schema():
    registered = {t.name: t for t in await mcp.list_tools()}
    listed = await _listed()
    wrong = {}
    for name in sorted(set(registered) - PENDING):
        returns = inspect.signature(registered[name].fn).return_annotation
        problems = schema_violations(listed[name].output_schema)
        if not (isinstance(returns, type) and issubclass(returns, ResultModel)):
            problems.append(f"returns {returns!r}, not a result model")
        elif not has_renderer(returns):
            problems.append(f"{returns.__name__} has no renderer")
        if problems:
            wrong[name] = problems
    assert wrong == {}


async def test_clients_list_the_same_tools_in_both_eras():
    listings = {mode: listing(list((await _listed(mode)).values())) for mode in ERAS}
    assert listings["auto"] == listings["legacy"]


def _release(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", version.split("+")[0])[:3])


def test_no_tool_is_pending_from_2_0_0():
    """2.0.0 publishes an output schema on every tool (ADR 0001, decision 12):
    the release pull request, which sets the version, fails while a tool is
    still pending."""
    if _release(__version__) >= (2, 0, 0):
        assert sorted(PENDING) == [], "migrate these tools before 2.0.0 (#277)"


def test_the_release_is_read_from_the_version():
    assert _release("1.1.0") == (1, 1, 0)
    assert _release("2.0.0") >= (2, 0, 0)
    assert _release("2.0.0rc1") >= (2, 0, 0)
    assert _release("0.0.0+unknown") < (2, 0, 0)


# The checks catch what they should: each model below breaks one rule, and
# fastmcp publishes it as it would a tool's.


class _Forbidding(ResultModel):
    """A closed object."""

    model_config = ConfigDict(extra="forbid")

    id: int = Field(description="ID.")


class _Camel(ResultModel):
    """A camelCase field."""

    dueDate: str | None = Field(description="Due date.")


class _Undescribed(ResultModel):
    """A field without a description."""

    id: int


class _Optional(BaseModel):
    """A field with a default, not required without the base's setting."""

    id: int = Field(default=0, description="ID.")


class _Node(ResultModel):
    """A recursive model."""

    children: list[_Node] = Field(description="Children.")


@pytest.mark.parametrize(
    ("returns", "problem"),
    [
        (_Forbidding, "$: additionalProperties: false"),
        (_Camel, "$.dueDate: not snake_case"),
        (_Undescribed, "$.id: no description"),
        (_Optional, "$: not required: id"),
        (_Node, "$.children[]: $ref"),
    ],
)
async def test_the_checks_find_what_breaks_the_contract(returns, problem):
    assert problem in schema_violations(await schema_of(returns))


async def test_a_wrapped_result_is_found():
    """fastmcp wraps a non-object return as {"result": ...}."""
    found = schema_violations(await schema_of(list[Sample]))
    assert "$: x-fastmcp-wrap-result" in found
    assert "$: the root is 'object', not an object" not in found


def test_no_schema_is_a_violation():
    assert schema_violations(None) == ["no output schema"]


async def test_a_sample_tool_passes_the_checks():
    assert schema_violations(await schema_of(Sample)) == []


async def test_experimental_tools_say_so_where_clients_look():
    """Experimental tools are outside semantic versioning (docs/versioning.md, #138):
    the tag marks them in docs/tools.md, the description tells the client."""
    tools = {t.name: t for t in await mcp.list_tools()}
    experimental = {n: t for n, t in tools.items() if EXPERIMENTAL in t.tags}
    for name, tool in experimental.items():
        assert (tool.description or "").startswith("Experimental"), name
    rendered = render(tools)
    for name in experimental:
        assert f"### `{name}` *(experimental)*" in rendered
    stable = sorted(set(tools) - set(experimental))
    assert all(f"### `{name}`\n" in rendered for name in stable)


async def test_the_reference_marks_a_tool_tagged_experimental():
    """No tool is experimental since the weekly report went (#224); the marker
    in docs/tools.md must still work for the next one."""
    tools = {t.name: t for t in await mcp.list_tools()}
    tagged = tools["test_connection"].model_copy(update={"tags": {EXPERIMENTAL}})
    rendered = render({**tools, "test_connection": tagged})
    assert "### `test_connection` *(experimental)*" in rendered
    assert "### `list_projects`\n" in rendered


async def test_every_parameter_has_a_description():
    """Descriptions are what an agent reads to call a tool right (#148)."""
    tools = {t.name: t for t in await mcp.list_tools()}
    missing = sorted(
        f"{name}.{param}"
        for name, tool in tools.items()
        for param, schema in (tool.parameters.get("properties") or {}).items()
        if not schema.get("description")
    )
    assert missing == []


def _expected_hints(name: str) -> dict:
    if name.startswith(("get_", "list_", "search_")) or name in (
        "test_connection",
        "check_permissions",
    ):
        return {"readOnlyHint": True}
    if name.startswith("delete_"):
        return {"readOnlyHint": False, "destructiveHint": True}
    if name.startswith(("create_", "add_", "upload_")):
        return {"readOnlyHint": False, "destructiveHint": False}
    return {}  # update_*, download_* (may write a local file): no claim


async def test_tools_say_whether_they_change_anything():
    """readOnlyHint / destructiveHint by kind of tool (#148)."""
    tools = {t.name: t for t in await mcp.list_tools()}
    wrong = {}
    for name, tool in tools.items():
        hints = (
            tool.annotations.model_dump(by_alias=True, exclude_none=True)
            if tool.annotations
            else {}
        )
        hints = {
            k: v for k, v in hints.items() if k in ("readOnlyHint", "destructiveHint")
        }
        if hints != _expected_hints(name):
            wrong[name] = hints
    assert wrong == {}
