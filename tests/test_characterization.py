"""Characterization tests: today's output of the main tools, pinned (issue #32).

Each test feeds a tool realistic OpenProject data (tests/fixtures/hal.py)
through a fake client and compares the full output text. They exist so the
Wave 1 refactors (#33-#36) can't change what agents see by accident.

If you change a tool's output ON PURPOSE, update the expected text here in
the same PR, so the change is visible in review.
"""

import pytest
from fixtures import hal

from openproject_mcp.tools import projects as pj
from openproject_mcp.tools import time_entries as te
from openproject_mcp.tools import versions as vs
from openproject_mcp.tools import work_packages as wp


class _FakeClient:
    async def get_work_packages(self, **kwargs):
        return hal.collection(hal.WORK_PACKAGES)

    async def get_projects(self, filters=None):
        return hal.collection(hal.PROJECTS)

    async def get_all_projects(self, filters=None):
        return hal.collection(hal.PROJECTS)

    async def get_project(self, project_id):
        return {
            **hal.PROJECTS[0],
            "public": False,
            "createdAt": "2025-01-01T00:00:00Z",
            "updatedAt": "2026-11-01T00:00:00Z",
        }

    async def get_statuses(self):
        return hal.collection(hal.STATUSES)

    async def get_types(self, project_id=None, scope="projects"):
        return hal.collection(hal.TYPES)

    async def get_priorities(self):
        return hal.collection(hal.PRIORITIES)

    async def get_users(self, filters=None):
        return hal.collection(hal.USERS)

    async def get_time_entries(self, filters=None):
        return hal.collection(hal.TIME_ENTRIES)

    async def get_versions(self, project_id=None, scope="projects"):
        return hal.collection(hal.VERSIONS)


@pytest.fixture(autouse=True)
def fake_client(monkeypatch):
    client = _FakeClient()
    for module in (wp, pj, te, vs):
        monkeypatch.setattr(module, "get_client", lambda: client)


EXPECTED = {
    "list_work_packages": "✅ Found 2 work package(s):\n\n### 🔄 #101: Calibrate laser module\n**Status**: In progress\n  Type: Task\n  Priority: 🟠 High\n  Assignee: Ada Lovelace\n  Progress: 40%\n  Start: 2026-11-02\n  Due: 2026-11-20\n\n### 📋 #102: Write release notes\n**Status**: New\n  Type: Feature\n  Priority: Normal\n  Assignee: Unassigned\n  Progress: 0%\n\n",
    "list_projects": "✅ Found 2 project(s):\n\n- **CS Tasks** (ID: 98, identifier: tasks)\n  Status: Active\n  Description: Customer service tasks...\n\n- **Tasks** (ID: 465, identifier: tasks-2)\n  Status: Active\n\n",
    "get_project": "✅ Project #98\n\n**Name**: CS Tasks\n**Identifier**: tasks\n**Status**: Active\n**Public**: No\n**Parent**: none (top-level project)\n\n**Description**:\nCustomer service tasks\n\n**Created**: 2025-01-01T00:00:00Z\n**Updated**: 2026-11-01T00:00:00Z\n",
    "list_statuses": "✅ **Available Work Package Statuses:**\n\n- **New** (ID: 1)\n  Position: 1\n  ✓ Default status\n- **In progress** (ID: 7)\n  Position: 7\n- **Closed** (ID: 13)\n  Position: 13\n  ✓ Closed status\n",
    "list_types": "✅ **Available Work Package Types:**\n\n- **Task** (ID: 1)\n  ✓ Default type\n- **Milestone** (ID: 2)\n  ✓ Milestone\n",
    "list_priorities": "✅ **Available Work Package Priorities:**\n\n- **Low** (ID: 7)\n  Position: 1\n  ✓ Active\n- **Normal** (ID: 8)\n  Position: 2\n  ✓ Default priority\n  ✓ Active\n",
    "list_users": "✅ **Found 2 user(s):**\n\n- **Ada Lovelace** (ID: 3)\n  Email: ada@example.test\n  Login: ada\n  Status: active\n  ✓ Administrator\n\n- **Alan Turing** (ID: 4)\n  Email: alan@example.test\n  Login: alan\n  Status: locked\n\n",
    "list_time_entries": "✅ **Found 2 time entries:**\n\n**Time Entry #501**\n  Hours: 1.5\n  Date: 2026-11-03\n  Work Package: Calibrate laser module\n  User: Ada Lovelace\n  Activity: Development\n  Comment: Alignment\n\n**Time Entry #502**\n  Hours: 2.0\n  Date: 2026-11-04\n  Work Package: Calibrate laser module\n  User: Alan Turing\n  Activity: Testing\n\n**Total Hours**: 3.5\n",
    "list_versions": "✅ **Versions for Project #98 (1):**\n\n**Version 1** (ID: 181)\n  Description: First release\n  Start: 2026-01-01\n  End: 2026-12-31\n  Status: open\n  Project: CS Tasks\n\n",  # defining project, from _links (#148)
}


CALLS = {
    "list_work_packages": lambda: wp.list_work_packages(project_id=98),
    "list_projects": lambda: pj.list_projects(),
    "get_project": lambda: pj.get_project(project_id=98),
    "list_statuses": lambda: wp.list_statuses(),
    "list_types": lambda: wp.list_types(),
    "list_priorities": lambda: wp.list_priorities(),
    "list_time_entries": lambda: te.list_time_entries(),
    "list_versions": lambda: vs.list_versions(project_id=98),
}


# The tools that take the client as a dependency (#274), called over MCP with
# these arguments.
OVER_MCP = {
    "list_users": {},
}


@pytest.mark.parametrize("tool", sorted(EXPECTED))
async def test_tool_output_is_unchanged(tool, tool_text):
    if tool in OVER_MCP:
        text = await tool_text(tool, _FakeClient(), **OVER_MCP[tool])
    else:
        text = await CALLS[tool]()
    assert text == EXPECTED[tool]
