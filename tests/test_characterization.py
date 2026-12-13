"""Characterization tests: today's output of the main tools, pinned (issue #32).

Each test feeds a tool realistic OpenProject data (tests/fixtures/hal.py)
through a fake client and compares the full output text. They exist so the
Wave 1 refactors (#33-#36) can't change what agents see by accident.

If you change a tool's output ON PURPOSE, update the expected text here in
the same PR, so the change is visible in review.
"""

import pytest
from fixtures import hal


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
            "createdAt": "2025-01-01T00:00:00.000Z",
            "updatedAt": "2026-11-01T00:00:00.000Z",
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


EXPECTED = {
    "list_work_packages": "✅ Found 2 work packages:\n\n### 🔄 #101: Calibrate laser module\n**Status**: In progress (ID: 7)\n  Type: Task (ID: 1)\n  Priority: 🟠 High (ID: 9)\n  Assignee: Ada Lovelace (ID: 3)\n  Progress: 40%\n  Start: 2026-11-02\n  Due: 2026-11-20\n\n### 📋 #102: Write release notes\n**Status**: New (ID: 1)\n  Type: Feature (ID: 4)\n  Priority: Normal (ID: 8)\n  Assignee: Unassigned\n  Progress: 0%\n\n\n📄 **Pagination**: Showing 1-2 of 2 work packages total: the whole list\n",
    "list_projects": "✅ Found 2 projects:\n\n- **CS Tasks** (ID: 98, identifier: tasks, kind: project)\n  Active: Yes\n  Description: Customer service tasks\n\n- **Tasks** (ID: 465, identifier: tasks-2, kind: project)\n  Active: Yes\n  Parent: Unknown (ID: 98, kind: project)\n\n\n📄 **Pagination**: Showing 1-2 of 2 projects total: the whole list\n",
    "get_project": "✅ Project #98\n\n**Name**: CS Tasks\n**Identifier**: tasks\n**Kind**: project\n**Active**: Yes\n**Public**: No\n**Project status**: not set\n**Parent**: none (top-level project)\n\n**Description**:\nCustomer service tasks\n\n**Created**: 2025-01-01T00:00:00.000Z\n**Updated**: 2026-11-01T00:00:00.000Z\n",
    "list_statuses": "✅ **Available Work Package Statuses:**\n\n- **New** (ID: 1)\n  Position: 1\n  ✓ Default status\n- **In progress** (ID: 7)\n  Position: 7\n- **Closed** (ID: 13)\n  Position: 13\n  ✓ Closed status\n\n📄 **Pagination**: Showing 1-3 of 3 statuses total: the whole list\n",
    "list_types": "✅ **Available Work Package Types:**\n\n- **Task** (ID: 1)\n  ✓ Enabled by default in new projects\n- **Milestone** (ID: 2)\n  ✓ Milestone\n\n📄 **Pagination**: Showing 1-2 of 2 work package types total: the whole list\n",
    "list_priorities": "✅ **Available Work Package Priorities:**\n\n- **Low** (ID: 7)\n  Position: 1\n- **Normal** (ID: 8)\n  Position: 2\n  ✓ Default priority\n\n📄 **Pagination**: Showing 1-2 of 2 priorities total: the whole list\n",
    "list_users": "✅ **Found 2 users:**\n\n- **Ada Lovelace** (ID: 3)\n  Email: ada@example.test\n  Login: ada\n  Status: active\n  Admin: Yes\n\n- **Alan Turing** (ID: 4)\n  Email: alan@example.test\n  Login: alan\n  Status: locked\n  Admin: No\n\n\n📄 **Pagination**: Showing 1-2 of 2 users total: the whole list\n",
    "list_time_entries": "✅ **Found 2 time entries:**\n\n**Time Entry #501**\n  Hours: 1.5\n  Date: 2026-11-03\n  Project: CS Tasks (ID: 98)\n  Work Package: #101 Calibrate laser module\n  User: Ada Lovelace (ID: 3)\n  Activity: Development (ID: 2)\n  Comment: Alignment\n\n**Time Entry #502**\n  Hours: 2.0\n  Date: 2026-11-04\n  Project: CS Tasks (ID: 98)\n  Work Package: #101 Calibrate laser module\n  User: Alan Turing (ID: 4)\n  Activity: Testing (ID: 3)\n\n**Total Hours**: 3.5\n\n📄 **Pagination**: Showing 1-2 of 2 time entries total: the whole list\n",
    "list_versions": "✅ **Versions for Project #98 (1):**\n\n**Version 1** (ID: 181)\n  Description: First release\n  Start: 2026-01-01\n  End: 2026-12-31\n  Status: open\n  Sharing: none\n  Project: CS Tasks (ID: 98)\n\n\n📄 **Pagination**: Showing 1-1 of 1 version total: the whole list\n",  # defining project, from _links (#148)
}


# The arguments of each call; the tool gets _FakeClient as its OpenProject
# client and is called over MCP, so the text is the one a client sees.
ARGUMENTS = {
    "list_work_packages": {"project_id": 98},
    "list_projects": {},
    "get_project": {"project_id": 98},
    "list_statuses": {},
    "list_types": {},
    "list_priorities": {},
    "list_users": {},
    "list_time_entries": {},
    "list_versions": {"project_id": 98},
}


@pytest.mark.parametrize("tool", sorted(EXPECTED))
async def test_tool_output_is_unchanged(tool_text, tool):
    assert await tool_text(tool, _FakeClient(), **ARGUMENTS[tool]) == EXPECTED[tool]
