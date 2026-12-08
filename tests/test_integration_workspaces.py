"""Workspaces on OpenProject 17+ (#270), against a real server.

On 17+ the project-scoped calls go to /api/v3/workspaces/{id}/..., on 15-16
to /api/v3/projects/{id}/...: a spy on the client's requests checks which
path each tool used, and that the server answered it. On 17+ a portfolio and
a program (made in the database: the API can't create them, and the web form
needs an Enterprise token) are listed and shown as such, and a project under
the program names it as its parent.

    OPENPROJECT_DOCKER=1 OPENPROJECT_DOCKER_IMAGE=openproject/openproject:17.9.10 \\
    uv run pytest tests/test_integration_workspaces.py -m integration -v
"""

import re
import secrets

import pytest

from openproject_mcp import compat
from openproject_mcp.server import get_client

pytestmark = pytest.mark.integration


def _major(target) -> int:
    parsed = compat.parse_version(target.core_version)
    if parsed is None:
        pytest.skip("the server's version isn't reported to this API key")
    return parsed[0]


@pytest.fixture
def requests_made(monkeypatch):
    """Every (method, path) the server's client requests, in order."""
    client = get_client()
    made: list[tuple[str, str]] = []
    original = client._request

    async def spy(method, endpoint, *args, **kwargs):
        made.append((method, endpoint.split("?", 1)[0]))
        return await original(method, endpoint, *args, **kwargs)

    monkeypatch.setattr(client, "_request", spy)
    return made


async def test_project_scoped_calls_use_the_prefix_of_the_version(
    openproject_target,
    requests_made,
    op_tool,
):
    major = _major(openproject_target)
    project_id = openproject_target.project_id
    prefix = "/workspaces" if major >= 17 else "/projects"

    await op_tool("list_work_packages", project_id=project_id)
    await op_tool(
        "search_work_packages", query="nothing-matches-this", project_id=project_id
    )
    types = await op_tool("list_types", project_id=project_id)
    await op_tool("list_versions", project_id=project_id)
    form = await op_tool("get_work_package_allowed_values", project_id=project_id)

    assert "Task" in types, types
    assert "Allowed values for a new work package" in form, form
    scoped = [
        (method, path)
        for method, path in requests_made
        if re.match(r"/(projects|workspaces)/\d+/", path)
    ]
    assert scoped == [
        ("GET", f"{prefix}/{project_id}/work_packages"),
        ("GET", f"{prefix}/{project_id}/work_packages"),
        ("GET", f"{prefix}/{project_id}/types"),
        ("GET", f"{prefix}/{project_id}/versions"),
        ("POST", f"{prefix}/{project_id}/work_packages/form"),
        # Followed from the form's link: the server picks the same prefix.
        ("GET", f"{prefix}/{project_id}/available_assignees"),
    ]


async def _new_project(op_tool, name: str, parent_id: int | None = None) -> int:
    text = await op_tool(
        "create_project", name=name, identifier=name, parent_id=parent_id
    )
    match = re.search(r"\*\*ID\*\*: #(\d+)", text)
    assert match, text
    return int(match.group(1))


@pytest.fixture
def created(openproject_instance):
    """IDs of the projects a test makes, deleted child first when it ends.

    The op-mcp tool makes them, so the harness's cleanup doesn't know them.
    Each one is gone before the next: overlapping deletions can archive the
    project that sorts next, the scratch project (#334). A failed deletion
    doesn't stop the others and is reported as a teardown error, apart from
    the test's own result.
    """
    ids: list[int] = []
    yield ids
    if openproject_instance is not None:
        openproject_instance.delete_projects(list(reversed(ids)))


async def test_portfolios_and_programs_are_reported_as_such(
    openproject_instance, openproject_target, op_tool, created
):
    if openproject_instance is None:
        pytest.skip("making a portfolio needs the container")
    if _major(openproject_target) < 17:
        pytest.skip("portfolios and programs are new in OpenProject 17")

    tag = secrets.token_hex(4)
    portfolio = await _new_project(op_tool, f"mcp-portfolio-{tag}")
    created.append(portfolio)
    openproject_instance.make_workspace(portfolio, "portfolio")
    program = await _new_project(op_tool, f"mcp-program-{tag}", parent_id=portfolio)
    created.append(program)
    openproject_instance.make_workspace(program, "program")
    # A plain project under a program: the Community edition allows it.
    project = await _new_project(op_tool, f"mcp-in-program-{tag}", parent_id=program)
    created.append(project)

    listed = await op_tool("list_projects", name_contains=tag)
    for name, number, kind in (
        (f"mcp-portfolio-{tag}", portfolio, "portfolio"),
        (f"mcp-program-{tag}", program, "program"),
        (f"mcp-in-program-{tag}", project, "project"),
    ):
        label = f"**{name}** (ID: {number}, identifier: {name}, kind: {kind})\n"
        assert label in listed, listed
    in_portfolio = f"Parent: mcp-portfolio-{tag} (ID: {portfolio}, kind: portfolio)\n"
    in_program = f"Parent: mcp-program-{tag} (ID: {program}, kind: program)\n"
    assert in_portfolio in listed, listed
    assert in_program in listed, listed

    tree = await op_tool("list_projects", name_contains=tag, show_hierarchy=True)
    assert f"  - **mcp-program-{tag}** (ID: {program}, " in tree, tree
    assert f"    - **mcp-in-program-{tag}** (ID: {project}, " in tree, tree
    assert f"    {in_portfolio}" in tree, tree
    assert f"      {in_program}" in tree, tree

    shown = await op_tool("get_project", project_id=portfolio)
    assert shown.startswith(f"✅ Portfolio #{portfolio}\n"), shown
    assert "**Parent**: none (top-level portfolio)\n" in shown, shown
    shown = await op_tool("get_project", project_id=program)
    assert shown.startswith(f"✅ Program #{program}\n"), shown
    assert "**Kind**: program\n" in shown, shown
    assert f"(ID: {portfolio}, kind: portfolio)\n" in shown, shown
    shown = await op_tool("get_project", project_id=project)
    assert shown.startswith(f"✅ Project #{project}\n"), shown
    assert f"**Parent**: mcp-program-{tag} (ID: {program}, kind: program)\n" in (
        shown
    ), shown

    # Work in a portfolio is read through /workspaces like a project's.
    listed = await op_tool("list_work_packages", project_id=portfolio)
    assert "No work packages found." in listed, listed
