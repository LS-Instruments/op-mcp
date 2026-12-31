"""Contract tests: our parsing and formatting against REAL OpenProject responses (issue #47).

The responses in tests/contract/fixtures/<major>/ were recorded from disposable
OpenProject instances (record_fixtures.py; "Record contract fixtures"
workflow), one directory per supported major. Every test runs once per
recorded version, offline, so a response shape that differs between versions
shows up here rather than in production.
"""

import json
import re
from datetime import datetime
from typing import Any

import pytest
import result_cases
from fastmcp import Client
from jsonschema import Draft202012Validator
from multidict import CIMultiDict
from result_cases import FIXTURES, RESULT_CASES, VERSIONS, tools_by_name

import openproject_mcp.server as server
from openproject_mcp import compat
from openproject_mcp.api.time_entries import allowed_activities
from openproject_mcp.client import OpenProjectClient, normalize_collection
from openproject_mcp.mapping import attachments as attachments_mapping
from openproject_mcp.mapping import memberships as memberships_mapping
from openproject_mcp.mapping import news as news_mapping
from openproject_mcp.mapping import page_of_list, principal_kind_of_href, timestamp_of
from openproject_mcp.mapping import projects as projects_mapping
from openproject_mcp.mapping import relations as relations_mapping
from openproject_mcp.mapping import sprints as sprints_mapping
from openproject_mcp.mapping import time_entries as time_entries_mapping
from openproject_mcp.mapping import users as users_mapping
from openproject_mcp.mapping import versions as versions_mapping
from openproject_mcp.mapping import work_packages as work_packages_mapping
from openproject_mcp.mapping.base import date_of, id_of_href
from openproject_mcp.presentation import render, sent_time
from openproject_mcp.presentation.work_packages import work_package_list
from openproject_mcp.services import users as user_queries
from openproject_mcp.services.filters import encode
from openproject_mcp.services.users import SYSTEM_USER_NOTE


def load(version: str, name: str):
    path = FIXTURES / version / f"{name}.json"
    if not path.exists():
        pytest.skip(f"{name} not recorded for OpenProject {version}")
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(params=VERSIONS)
def version(request):
    return request.param


def test_fixtures_exist_for_every_supported_major():
    supported = list(
        range(compat.OLDEST_SUPPORTED_MAJOR, compat.NEWEST_TESTED_MAJOR + 1)
    )
    assert [int(v) for v in VERSIONS] == supported, (
        "record fixtures for every supported major (Record contract fixtures workflow)"
    )


def test_recorded_version_matches_directory(version):
    root = load(version, "root")
    assert compat.parse_version(root["body"]["coreVersion"])[0] == int(version)


def _timestamps(value):
    """Every ``…At`` string in a recorded response (createdAt, updatedAt...)."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key.endswith("At") and isinstance(item, str):
                yield item
            else:
                yield from _timestamps(item)
    elif isinstance(value, list):
        for item in value:
            yield from _timestamps(item)


def test_every_recorded_time_is_printed_as_sent(version):
    """OpenProject sends every timestamp as ``utc.iso8601(3)``, which
    ``sent_time`` writes back: the text needs no hidden copy (#277, Q2)."""
    sent = [
        value
        for path in sorted((FIXTURES / version).glob("*.json"))
        for value in _timestamps(json.loads(path.read_text(encoding="utf-8")))
    ]
    assert sent
    for value in sent:
        assert sent_time(timestamp_of(value)) == value


# --- formatting real resources -------------------------------------------------


def test_work_package_detail(version):
    wp = load(version, "work_package")["body"]
    text = render(work_packages_mapping.work_package(wp))
    assert f"Work Package #{wp['id']}" in text
    assert wp["subject"] in text
    for name in ("status", "type", "priority"):
        embedded = wp["_embedded"][name]
        assert f"{embedded['name']} (ID: {embedded['id']})" in text, text
    assert wp["_embedded"]["project"]["name"] in text
    assert (
        "**Assignee**: Unassigned" in text
    )  # fresh work package: assignee href null (#77)
    # A top-level work package: parent href null on 15-18.
    assert "**Parent**: none (top-level, or one you can't see)\n" in text


def test_work_package_list(version):
    collection = normalize_collection(load(version, "work_packages_collection")["body"])
    elements = collection["_embedded"]["elements"]
    assert elements, "the recorded project has a work package"
    items = [work_packages_mapping.work_package_item(wp, closed={}) for wp in elements]
    text = work_package_list(items, page_of_list(items))
    for wp in elements:
        assert f"#{wp['id']}" in text
    assert "Assignee: Unassigned" in text
    assert "Assignee: Unknown" not in text
    # The list shows % complete from the collection itself (#237): every
    # element carries percentageDone, null on a fresh work package.
    assert all("percentageDone" in wp for wp in elements)
    assert text.count("  Progress: ") == len(elements)
    assert "  Progress: not set\n" in text


# The recorded work-package reads: each list case and each work package
# alone (tests/result_cases.py).
WORK_PACKAGE_READS = [
    case
    for case in RESULT_CASES
    if case.responses
    and case.tool
    in {
        "list_work_packages",
        "search_work_packages",
        "get_work_package",
        "list_work_package_children",
    }
]


def _linked(raw: dict[str, Any], name: str) -> str | None:
    """A recorded work package's type, status, priority or assignee as the
    text gives it: "Task (ID: 1)", the embedded resource first (a work
    package alone embeds them), else the link; None for no link href."""
    embedded = (raw.get("_embedded") or {}).get(name)
    if embedded and embedded.get("name"):
        return f"{embedded['name']} (ID: {embedded['id']})"
    link = raw["_links"][name]
    if not link.get("href"):
        return None
    return f"{link['title']} (ID: {link['href'].rsplit('/', 1)[-1]})"


@pytest.mark.parametrize("case", WORK_PACKAGE_READS, ids=lambda case: case.name)
async def test_the_work_package_text_of_real_responses_states_every_fact(version, case):
    """The text of each recorded list and work package gives what the JSON
    gives (ADR 0006, #277 area 5): the type, status, priority and assignee
    with their IDs, the ID OpenProject shows, the parent, a milestone's
    date, and that a list is whole."""
    bodies = {}
    for method, fixture in case.responses.items():
        bodies[method] = result_cases.load(version, fixture)
        if bodies[method] is None:
            pytest.skip(f"{fixture} not recorded for OpenProject {version}")
    arguments = case.arguments(bodies)
    text, data = await result_cases.run_tool(
        tools_by_name()[case.tool], bodies, arguments, fixed=case.fixed
    )
    (body,) = (bodies[method] for method in bodies if method != "get_statuses")
    closed = {
        status["id"]: status["isClosed"]
        for status in (bodies.get("get_statuses") or {"_embedded": {}})[
            "_embedded"
        ].get("elements", [])
    }
    raws = {raw["id"]: raw for raw in body.get("_embedded", {}).get("elements", [])}
    items = data.get("items", [data])
    assert items, text
    listed = "items" in data
    for item in items:
        raw = raws.get(item["id"], body)
        shown = raw.get("displayId")
        number = f"#{raw['id']}"
        lead = number if shown in (None, raw["id"], str(raw["id"])) else shown
        assert f" {lead}" in text, (lead, text)
        for name in ("type", "status", "priority", "assignee"):
            value = _linked(raw, name)
            if value is not None:
                assert value in text, (name, value, text)
        parent = raw["_links"]["parent"]
        if parent.get("href"):
            parent_id = id_of_href(parent["href"])
            parent_shown = parent.get("displayId")
            parent_lead = (
                f"#{parent_id}"
                if parent_shown in (None, str(parent_id))
                else f"{parent_shown} (#{parent_id})"
            )
            line = f"Parent{'' if listed else '**'}: {parent_lead} "
            assert f"{line}{parent['title']}\n" in text, text
        # Whether its status is closed (#569): the embedded status's, else
        # the statuses list's, "(CLOSED)" after a closed one.
        status = (raw.get("_embedded") or {}).get("status") or {}
        is_closed = status.get(
            "isClosed", closed.get(id_of_href(raw["_links"]["status"]["href"]))
        )
        assert item["is_closed"] is is_closed, (item, is_closed)
        status_line = _linked(raw, "status")
        assert (f"{status_line} (CLOSED)\n" in text) is bool(is_closed), text
        if "date" in raw:
            day = raw["date"] or "not set (milestone)"
            assert f"Date{'' if listed else '**'}: {day}" in text, text
    if listed:
        count = len(items)
        noun = "work package" if count == 1 else "work packages"
        if data["page"]["total"] == count:
            # The notices, if any, follow the footer.
            assert (
                f"Showing 1-{count} of {count} {noun} total: the whole list\n"
            ) in text, text


class _WorkPackagesClient:
    """Answers every work package query with one recorded collection as its
    first page (and nothing after it), its total raised to ``total``: the
    server has more than the page."""

    def __init__(self, version, fixture, total=None):
        self.core_version = load(version, "work_package")["coreVersion"]
        self.body = json.loads(json.dumps(load(version, fixture)["body"]))
        self.returned = len(self.body["_embedded"]["elements"])
        if total is not None:
            self.body["total"] = total
        self.statuses = load(version, "statuses_collection")["body"]

    async def test_connection(self):
        return {"coreVersion": self.core_version}

    async def _page(self, offset=1, **kwargs):
        body = json.loads(json.dumps(self.body))
        if offset != 1:
            body["_embedded"]["elements"] = []
        return normalize_collection(body)

    async def get_work_packages(self, **kwargs):
        return await self._page(**kwargs)

    async def list_work_package_children(self, **kwargs):
        return await self._page(**kwargs)

    async def get_statuses(self):
        return normalize_collection(json.loads(json.dumps(self.statuses)))


WORK_PACKAGE_LISTS = [
    ("list_work_packages", "work_packages_collection", {}, "✅ "),
    (
        "list_work_packages",
        "work_packages_overdue_collection",
        {"overdue_only": True},
        "✅ ",
    ),
    (
        "search_work_packages",
        "work_packages_search_collection",
        {"query": "Contract"},
        "🔍 **Search Results for 'Contract'** (active only): ",
    ),
    (
        "list_work_package_children",
        "work_package_children_collection",
        {"work_package_id": 1},
        "✅ **Children of Work Package #1**: ",
    ),
    (
        "list_sprint_work_packages",
        "sprint_work_packages_collection",
        {"sprint_id": 1},
        "📋 **Sprint #1 Work Packages**: ",
    ),
    (
        "list_backlog_work_packages",
        "backlog_work_packages_collection",
        {"project_id": 1},
        "📥 **Product Backlog — Project #1**: ",
    ),
]


def _found(count: int, at_least: bool = False) -> str:
    """The count a work package list's header gives, in the singular for one,
    as its footer gives it (the sprint lists since #277's area 6)."""
    noun = "work package" if count == 1 else "work packages"
    return f"Found {'at least ' if at_least else ''}{count} {noun}"


@pytest.mark.parametrize("total", [None, 60], ids=["one page", "more pages"])
@pytest.mark.parametrize(
    "tool, fixture, arguments, title",
    WORK_PACKAGE_LISTS,
    ids=[f"{case[0]} {case[1]}" for case in WORK_PACKAGE_LISTS],
)
async def test_work_package_list_header_counts_the_whole_result(
    version, tool_text, tool, fixture, arguments, title, total
):
    """Every work package list's header says "Found N work packages", N
    the total OpenProject reports, not the size of the page (#233): a
    recorded page, with more on the server than the page holds."""
    client = _WorkPackagesClient(version, fixture, total)
    shown = client.returned
    text = await tool_text(tool, client, page_size=shown, **arguments)
    expected = total or shown
    assert text.startswith(f"{title}{_found(expected)}"), text
    assert text.count("Found") == 1, text
    assert text.count("\n### ") == shown, text
    if total:
        assert f"of {total}" in text, text  # the footer: the page is a part


PAGED_WORK_PACKAGE_LISTS = [
    case
    for case in WORK_PACKAGE_LISTS
    if case[0]
    in {"list_work_packages", "search_work_packages", "list_work_package_children"}
]


@pytest.mark.parametrize(
    "tool, fixture, arguments, title",
    PAGED_WORK_PACKAGE_LISTS,
    ids=[f"{case[0]} {case[1]}" for case in PAGED_WORK_PACKAGE_LISTS],
)
async def test_work_package_list_page_past_the_end_keeps_the_total(
    version, tool_text, tool, fixture, arguments, title
):
    """An offset past the end of a result of 45 isn't an empty result: the
    header gives the 45 and the footer says the page is past the end (#233)."""
    client = _WorkPackagesClient(version, fixture, total=45)
    text = await tool_text(tool, client, offset=60, page_size=20, **arguments)
    assert text.startswith(f"{title}{_found(45)}\n"), text
    assert "offset 60 is past the end (45 work packages total)" in text, text
    assert "\n### " not in text, text


async def test_list_work_packages_header_says_at_least_when_not_all_were_checked(
    version, tool_text
):
    """no_parent_only checks the rows itself; when it stops before the end the
    total is a lower bound, and the header says so (#233)."""
    client = _WorkPackagesClient(version, "work_packages_collection", total=60)
    assert client.returned == 1  # a top-level work package
    text = await tool_text(
        "list_work_packages", client, no_parent_only=True, page_size=1
    )
    assert text.startswith("✅ Found at least 1 work package:\n\n### "), text


def test_project_list_shows_identifiers(version):
    collection = _read_whole(load(version, "projects_collection")["body"])
    text = render(projects_mapping.project_list(collection, show_hierarchy=False))
    for project in collection["_embedded"]["elements"]:
        assert f"identifier: {project['identifier']}" in text


PROJECTS = [
    "project",
    "project_subproject",
    "project_undisclosed_parent",
    "project_created",
    "project_updated",
    "project_program",
    "project_in_program",
    "project_created_in_program",
    "project_with_status",
]


def test_a_real_project_status_is_published(version):
    """A project set to "At risk" with an explanation, as recorded on
    OpenProject 15-18 (#484): its status code from the link's href, the
    explanation as raw Markdown, and a project without either as null."""
    flagged = projects_mapping.project(load(version, "project_with_status")["body"])
    assert flagged.status_code == "at_risk"
    assert flagged.status_explanation == (
        "Supplier **late**: boards ship in week 12.\n\nSecond paragraph"
    )
    plain = projects_mapping.project(load(version, "project")["body"])
    assert (plain.status_code, plain.status_explanation) == (None, None)


@pytest.mark.parametrize("fixture", PROJECTS)
def test_real_projects_map_every_field(version, fixture):
    """Every recorded project maps its fields: OpenProject 15-18 send its ID,
    identifier, name, the active and public flags, its description and both
    timestamps, and the parent link, with a null href for a top-level one and
    the undisclosed URN for one the API key can't see; 17 and 18 send a
    program's or portfolio's _type and link one as a parent under its own
    path (#277, Q5 (a), Q25 (a))."""
    raw = load(version, fixture)["body"]
    mapped = projects_mapping.project(raw)
    assert (mapped.id, mapped.identifier, mapped.name) == (
        raw["id"],
        raw["identifier"],
        raw["name"],
    )
    assert (mapped.active, mapped.public) == (raw["active"], raw["public"])
    assert mapped.kind == raw["_type"].lower()
    assert mapped.description == (raw["description"]["raw"] or None)
    assert sent_time(mapped.created_at) == raw["createdAt"]
    assert sent_time(mapped.updated_at) == raw["updatedAt"]
    parent = raw["_links"]["parent"]
    if parent["href"] is None:
        assert (mapped.parent, mapped.parent_kind) == (None, None)
    elif fixture == "project_undisclosed_parent":
        assert parent["href"] == "urn:openproject-org:api:v3:undisclosed"
        assert mapped.parent is not None
        assert (mapped.parent.id, mapped.parent.name, mapped.parent_kind) == (
            None,
            None,
            None,
        )
    else:
        segment, number = parent["href"].rsplit("/", 2)[-2:]
        assert mapped.parent is not None
        assert (mapped.parent.id, mapped.parent.name) == (int(number), parent["title"])
        assert mapped.parent_kind == segment.removesuffix("s")


HIDDEN_PARENT = "hidden (a project you can't see)"


def _parent_text(raw: dict[str, Any]) -> str | None:
    """A recorded project's parent as the text gives it, from its parent
    link: by name, ID and kind, as hidden for the undisclosed URN, None for
    none."""
    href = raw["_links"]["parent"]["href"]
    if href is None:
        return None
    if href == "urn:openproject-org:api:v3:undisclosed":
        return HIDDEN_PARENT
    segment, number = href.rsplit("/", 2)[-2:]
    title = raw["_links"]["parent"]["title"]
    return f"{title} (ID: {number}, kind: {segment.removesuffix('s')})"


@pytest.mark.parametrize("fixture", PROJECTS)
def test_the_text_of_real_projects_states_every_fact(version, fixture):
    """Each recorded project, alone and as a write's answer, gives its kind,
    its parent by name, ID and kind (as hidden when the API key can't see
    it, none for a top-level one), its description, its project status and
    the status's explanation (#484), and when it was created and last
    changed (ADR 0006, #277 area 10)."""
    raw = load(version, fixture)["body"]
    kind = raw["_type"].lower()
    parent = _parent_text(raw) or f"none (top-level {kind})"
    description = raw["description"]["raw"]
    explanation = raw["statusExplanation"]["raw"]
    status_href = raw["_links"]["status"]["href"]
    status = status_href.rsplit("/", 1)[-1] if status_href else "not set"
    status_line = f"**Project status**: {status}\n"
    tail = f"**Parent**: {parent}\n"
    if description:
        tail += f"\n**Description**:\n{description}\n"
    if explanation:
        tail += f"\n**Status explanation**:\n{explanation}\n"
    tail += f"\n**Created**: {raw['createdAt']}\n**Updated**: {raw['updatedAt']}\n"
    public = "Yes" if raw["public"] else "No"
    active = "Yes" if raw["active"] else "No"
    assert render(projects_mapping.project(raw)) == (
        f"✅ {kind.capitalize()} #{raw['id']}\n\n**Name**: {raw['name']}\n"
        f"**Identifier**: {raw['identifier']}\n**Kind**: {kind}\n"
        f"**Active**: {active}\n**Public**: {public}\n" + status_line + tail
    )
    written = (
        f"**Identifier**: {raw['identifier']}\n**Kind**: {kind}\n"
        f"**Public**: {public}\n**Active**: {active}\n" + status_line + tail
    )
    assert render(projects_mapping.created_project(raw)) == (
        "✅ Project created successfully!\n\n"
        f"**Name**: {raw['name']}\n**ID**: #{raw['id']}\n" + written
    )
    assert render(projects_mapping.updated_project(raw)) == (
        f"✅ Project #{raw['id']} updated successfully!\n\n"
        f"**Name**: {raw['name']}\n" + written
    )


@pytest.mark.parametrize(
    "created, parent",
    [("project_created", "project"), ("project_created_in_program", "project_program")],
)
def test_a_created_projects_parent_link_names_the_parent(version, created, parent):
    """create_project prints the created project's parent from its own parent
    link (#277, Q27 (a)), where it printed the name of the parent it read
    first: OpenProject titles the link with that name."""
    link = load(version, created)["body"]["_links"]["parent"]
    recorded = load(version, parent)["body"]
    assert link["href"].rsplit("/", 1)[-1] == str(recorded["id"])
    assert link["title"] == recorded["name"]


@pytest.mark.parametrize(
    "fixture",
    [
        "projects_collection",
        "projects_collection_as_member",
        "projects_collection_subprojects",
        "projects_collection_workspaces",
    ],
)
def test_real_project_lists_map_every_project(version, fixture):
    """The recorded lists map each project, in OpenProject's order, and are
    whole; flat and as a tree, the text gives each project with its kind and
    its parent by name, ID and kind, and says the list is whole (ADR 0006,
    #277 area 10)."""
    collection = _read_whole(load(version, fixture)["body"])
    elements = collection["_embedded"]["elements"]
    for tree in (False, True):
        listed = projects_mapping.project_list(collection, show_hierarchy=tree)
        assert [item.id for item in listed.items] == [e["id"] for e in elements]
        assert [item.kind for item in listed.items] == [
            e["_type"].lower() for e in elements
        ]
        assert listed.page.total == collection["total"] == len(elements)
        assert not listed.page.truncated
        text = render(listed)
        for element in elements:
            assert (
                f"- **{element['name']}** (ID: {element['id']}, identifier: "
                f"{element['identifier']}, kind: {element['_type'].lower()})\n"
            ) in text, text
            parent = _parent_text(element)
            if parent is not None:
                assert f"  Parent: {parent}" in text, text
        # A member's list holds a project whose parent the member can't see.
        # The parity check (result cases "member key") finds the line left
        # out, but not its wording: it reads as hidden, not top-level or
        # Unknown.
        if fixture == "projects_collection_as_member":
            assert f"  Parent: {HIDDEN_PARENT}\n" in text, text
        count = len(elements)
        noun = "project" if count == 1 else "projects"
        assert text.endswith(
            f"Showing 1-{count} of {count} {noun} total: the whole list\n"
        ), text


# No recorded membership has a placeholder-user principal: "placeholder_users"
# rests on OpenProject's source (path_helper.rb `show :placeholder_user`, the
# same on 15-18) and on tests/test_mapping.py.
@pytest.mark.parametrize(
    "fixture, kind", [("membership", "user"), ("membership_group_created", "group")]
)
def test_membership_principal_kind(version, fixture, kind):
    """The member's kind from a real membership's principal link (#353)."""
    principal = load(version, fixture)["body"]["_links"]["principal"]
    assert principal_kind_of_href(principal["href"]) == kind
    assert memberships_mapping.membership(
        load(version, fixture)["body"]
    ).member_kind == (kind)


MEMBERSHIPS = [
    "membership",
    "membership_created",
    "membership_updated",
    "membership_group_created",
    "membership_global_created",
]


@pytest.mark.parametrize("fixture", MEMBERSHIPS)
def test_real_memberships_map_every_field(version, fixture):
    """Every recorded membership maps its fields from its links: OpenProject
    15-18 link the member and the roles (one at least) with their names as
    titles, the project with a null href for a global membership, and send
    createdAt and updatedAt (#277, Q5 (a)). A write's answer embeds the same
    names."""
    raw = load(version, fixture)["body"]
    mapped = memberships_mapping.membership(raw)
    links = raw["_links"]
    assert mapped.id == raw["id"]
    assert mapped.member.id == int(links["principal"]["href"].rsplit("/", 1)[-1])
    assert mapped.member.name == links["principal"]["title"]
    assert mapped.roles
    assert [(r.id, r.name) for r in mapped.roles] == [
        (int(r["href"].rsplit("/", 1)[-1]), r["title"]) for r in links["roles"]
    ]
    if fixture == "membership_global_created":
        assert links["project"] == {"href": None}
        assert mapped.project is None
    else:
        assert mapped.project is not None
        assert mapped.project.name == links["project"]["title"]
    assert sent_time(mapped.created_at) == raw["createdAt"]
    assert sent_time(mapped.updated_at) == raw["updatedAt"]
    embedded = raw.get("_embedded") or {}
    if "principal" in embedded:
        assert embedded["principal"]["name"] == mapped.member.name
        assert [r["name"] for r in embedded["roles"]] == [r.name for r in mapped.roles]
    if "project" in embedded:
        assert mapped.project is not None
        assert embedded["project"]["name"] == mapped.project.name


def _membership_lines(raw: dict[str, Any]) -> tuple[str, str, str]:
    """A recorded membership's project, member and roles as the text gives
    them, from its links: each with its ID, the member with its kind, and a
    global membership's project (a null href) as global."""
    links = raw["_links"]
    project = links["project"]
    if project["href"] is None:
        where = "none (a global membership, outside any project)"
    else:
        where = f"{project['title']} (ID: {project['href'].rsplit('/', 1)[-1]})"
    principal = links["principal"]
    member = (
        f"{principal['title']} (ID: {principal['href'].rsplit('/', 1)[-1]}, "
        f"kind: {principal_kind_of_href(principal['href'])})"
    )
    roles = ", ".join(
        f"{role['title']} (ID: {role['href'].rsplit('/', 1)[-1]})"
        for role in links["roles"]
    )
    return where, member, roles


@pytest.mark.parametrize("fixture", MEMBERSHIPS)
def test_the_text_of_real_memberships_states_every_fact(version, fixture):
    """Each recorded membership, alone and as a write's answer, gives the
    project, the member and the roles with their IDs, the member's kind and
    when it was created and last changed (ADR 0006, #277 area 4); a global
    one, which no tool creates (create_membership takes a project), says it
    is global."""
    raw = load(version, fixture)["body"]
    project, member, roles = _membership_lines(raw)
    lines = (
        f"**Project**: {project}\n**Member**: {member}\n**Roles**: {roles}\n"
        f"**Created**: {raw['createdAt']}\n**Updated**: {raw['updatedAt']}\n"
    )
    membership_id = raw["id"]
    assert render(memberships_mapping.membership(raw)) == (
        f"✅ **Membership #{membership_id}**\n\n" + lines
    )
    assert render(memberships_mapping.created_membership(raw)) == (
        f"✅ Membership created successfully!\n\n**ID**: #{membership_id}\n" + lines
    )
    assert render(memberships_mapping.updated_membership(raw)) == (
        f"✅ Membership #{membership_id} updated successfully!\n\n" + lines
    )


@pytest.mark.parametrize(
    "fixture", ["memberships_collection", "memberships_collection_project"]
)
def test_real_membership_lists_map_every_membership(version, fixture):
    """The recorded lists (a user's, with a global membership, and a
    project's) map each membership and are whole."""
    collection = normalize_collection(load(version, fixture)["body"])
    elements = collection["_embedded"]["elements"]
    listed = memberships_mapping.membership_list(collection)
    assert [item.id for item in listed.items] == [e["id"] for e in elements]
    assert listed.page.total == collection["total"] == len(elements)
    projects = [item.project for item in listed.items]
    if fixture == "memberships_collection":
        assert None in projects
    else:
        assert None not in projects
    text = render(listed)
    for element in elements:
        project, member, roles = _membership_lines(element)
        name, _, about = member.partition(" (")
        assert (
            f"- **{name}** (member {about}, membership ID: {element['id']}\n"
            f"  Project: {project}\n  Roles: {roles}\n\n"
        ) in text, text
    count = len(elements)
    noun = "membership" if count == 1 else "memberships"
    assert text.endswith(
        f"Showing 1-{count} of {count} {noun} total: the whole list\n"
    ), text


@pytest.mark.parametrize(
    "tool,client_method,fixture",
    [
        ("list_statuses", "get_statuses", "statuses_collection"),
        ("list_types", "get_types", "types_collection"),
        ("list_priorities", "get_priorities", "priorities_collection"),
    ],
)
async def test_reference_data_tools(version, tool_text, tool, client_method, fixture):
    body = load(version, fixture)["body"]

    class _Client:
        pass

    async def respond(*args, **kwargs):
        return normalize_collection(json.loads(json.dumps(body)))

    fake = _Client()
    setattr(fake, client_method, respond)
    text = await tool_text(tool, fake)
    assert not text.startswith("❌"), text
    for element in body["_embedded"]["elements"]:
        assert element["name"] in text


# The recorded reference lists, activities and allowed-values reports
# (tests/result_cases.py; #277 area 7).
REFERENCE_READS = [
    case
    for case in RESULT_CASES
    if case.responses
    and case.tool
    in {
        "list_types",
        "list_categories",
        "list_statuses",
        "list_priorities",
        "list_work_package_activities",
        "get_work_package_allowed_values",
    }
]


def _flags(raw: dict[str, Any]) -> list[str]:
    """The lines a recorded type's, status's or priority's flags give: a
    line for each flag that is set, and for a priority OpenProject no longer
    offers (isActive false), whose active ones get no line."""
    lines = {
        "isMilestone": "✓ Milestone",
        "isClosed": "✓ Closed status",
    }
    if "isMilestone" in raw:
        lines["isDefault"] = "✓ Enabled by default in new projects"
    elif "isClosed" in raw:
        lines["isDefault"] = "✓ Default status"
    else:
        lines["isDefault"] = "✓ Default priority"
    flags = [line for key, line in lines.items() if raw.get(key)]
    if "isActive" in raw and not raw["isActive"]:
        flags.append(
            "✗ Inactive: no longer offered (work packages that have it keep it)"
        )
    return flags


def _reference_text(value: Any) -> str:
    """A published reference, or list of them, as the report states it."""
    if isinstance(value, list):
        return ", ".join(_reference_text(item) for item in value) or "none"
    if value["id"] is None and value["name"] is None:
        return "hidden (a value you can't see)"
    if value["id"] is None:
        return value["name"]
    return f"{value['name'] or 'Unknown'} (ID: {value['id']})"


@pytest.mark.parametrize("case", REFERENCE_READS, ids=lambda case: case.name)
async def test_the_reference_text_of_real_responses_states_every_fact(version, case):
    """The text of each recorded reference list, activity list and form
    gives what the JSON gives (ADR 0006, #277 area 7): each item with its ID
    and flags, and that the list is whole; each activity's kind, its user's
    ID, its whole comment and every change; each field's values with their
    IDs, each allowed value's ID labelled, and the proposed changes."""
    bodies = {}
    for method, fixture in case.responses.items():
        bodies[method] = result_cases.load(version, fixture)
        if bodies[method] is None:
            pytest.skip(f"{fixture} not recorded for OpenProject {version}")
    arguments = case.arguments(bodies)
    text, data = await result_cases.run_tool(
        tools_by_name()[case.tool], bodies, arguments, fixed=case.fixed
    )
    if case.tool == "get_work_package_allowed_values":
        for name, value in (
            ("type_id", data["proposed_type_id"]),
            ("status_id", data["proposed_status_id"]),
            ("project_id", data["proposed_project_id"]),
        ):
            assert (value is not None) == (f"{name}={value}" in text), (name, text)
        for field in data["fields"]:
            assert f"**{field['name']}** (`{field['field']}`)" in text, text
            for value in (field["current"], field["proposed"]):
                if isinstance(value, dict | list):
                    assert _reference_text(value) in text, (value, text)
            for value in field["allowed_values"]:
                if isinstance(value, dict) and value["id"] is not None:
                    assert f"{value['name']} (ID: {value['id']})" in text, text
        return
    raws = normalize_collection(next(iter(bodies.values())))["_embedded"]["elements"]
    assert raws, text
    if case.tool == "list_work_package_activities":
        for raw, item in zip(raws, data["items"], strict=True):
            assert f"**Activity #{raw['id']}** - {item['kind']}\n" in text, text
            user = id_of_href(raw["_links"]["user"]["href"])
            assert f"(ID: {user})\n" in text, text
            comment = " ".join(((raw.get("comment") or {}).get("raw") or "").split())
            if comment:
                assert f"  Comment: {comment}\n" in text, text
            for detail in raw["details"]:
                assert f"    - {' '.join(detail['raw'].split())}\n" in text, text
        noun = "activity" if len(raws) == 1 else "activities"
    else:
        for raw in raws:
            row = f"- **{' '.join(raw['name'].split())}** (ID: {raw['id']})\n"
            assert row in text, text
            block = text.split(row, 1)[1].split("\n- ", 1)[0] + "\n"
            for line in _flags(raw):
                assert f"  {line}\n" in block, (raw, block)
        noun = {
            "list_types": ("work package type", "work package types"),
            "list_categories": ("work package category", "work package categories"),
            "list_statuses": ("status", "statuses"),
            "list_priorities": ("priority", "priorities"),
        }[case.tool][len(raws) != 1]
    count = len(raws)
    assert text.endswith(
        f"Showing 1-{count} of {count} {noun} total: the whole list\n"
    ), text


class _Connected:
    """A client whose API root is ``root`` and whose /users/me is ``me``."""

    def __init__(self, me, root=None):
        self.me, self.root = me, root or {}

    async def test_connection(self):
        return self.root

    async def check_permissions(self):
        return self.me


async def test_check_permissions_on_the_system_user(version, tool_text):
    """A key of OpenProject's built-in System user (#236): recorded with a
    token minted for that user; the harness's own key is the admin's (#249)."""
    me = load(version, "users_me_system")["body"]
    # Not told apart by type: the System user is a plain "User" on 15-18.
    assert me["_type"] == "User"
    assert me["login"] == ""

    text = await tool_text("check_permissions", _Connected(me))
    assert f"**ID**: {me['id']}\n" in text  # for user_id / assignee_id = "me" (#118)
    assert me["name"] in text
    assert "**Login**: (empty)\n" in text
    assert "**Admin**: Yes" in text
    assert f"\n⚠️ {SYSTEM_USER_NOTE}\n" in text


async def test_check_permissions_on_a_real_user(version, tool_text):
    """An ordinary person's key: the recorded non-admin member's."""
    me = load(version, "users_me_member")["body"]
    text = await tool_text("check_permissions", _Connected(me))
    assert f"**ID**: {me['id']}\n" in text
    assert f"**Login**: {me['login']}\n" in text
    assert "**Admin**: No" in text
    assert "System user" not in text
    assert "⚠️" not in text


async def test_connection_warns_about_the_system_user(version, tool_text):
    me = load(version, "users_me_system")["body"]
    root = load(version, "root")["body"]
    text = await tool_text("test_connection", _Connected(me, root))
    assert text.startswith("✅ API connection successful!"), text
    assert f"**OpenProject version**: {root['coreVersion']}\n" in text, text
    assert "**Supported**: yes\n" in text, text
    assert text.endswith(f"\n⚠️ {SYSTEM_USER_NOTE}\n"), text


async def test_connection_says_nothing_about_a_real_user(version, tool_text):
    # The member's /users/me with the member's own API root (no coreVersion).
    me = load(version, "users_me_member")["body"]
    root = load(version, "root_member")["body"]
    text = await tool_text("test_connection", _Connected(me, root))
    assert text.startswith("✅ API connection successful!"), text
    assert "not reported to this API key" in text, text
    assert "**Supported**: unknown\n" in text, text
    assert "System user" not in text


# --- real error bodies through our error handling --------------------------------

ERRORS = [
    ("error_404_not_found", "NotFound", None),
    ("error_422_validation", "PropertyConstraintViolation", "subject"),
    ("error_400_invalid_filter", "InvalidQuery", None),
    ("error_409_conflict", "UpdateConflict", None),
    ("percentage_done_update_status_based", "PropertyIsReadOnly", "percentageDone"),
]


@pytest.mark.parametrize("name,identifier,attribute", ERRORS)
def test_error_messages_keep_message_identifier_and_attribute(
    version, name, identifier, attribute
):
    recorded = load(version, name)
    body = recorded["body"]
    message = OpenProjectClient("https://op.test", "k")._format_error_message(
        recorded["status"], json.dumps(body)
    )
    assert message.startswith(f"API Error {recorded['status']}:")
    assert body["message"] in message
    assert identifier in message
    if attribute:
        assert f"attribute: {attribute}" in message


@pytest.mark.parametrize("name,identifier,attribute", ERRORS)
def test_openprojects_json_errors_are_quoted_whatever_their_content_type(
    version, name, identifier, attribute
):
    """OpenProject's own JSON error is formatted as before #422, byte for
    byte: message and identifier, whatever content type came with it. Only an
    answer that isn't JSON is named instead of quoted."""
    recorded = load(version, name)
    body, status = recorded["body"], recorded["status"]
    client = OpenProjectClient("https://op.test", "k")
    text = json.dumps(body)
    message = client._format_error_message(status, text)
    on = f", attribute: {attribute}" if attribute else ""
    assert message.split("\n\n")[0] == (
        f"API Error {status}: {body['message']} [{identifier}{on}]"
    )
    for content_type in ("application/hal+json; charset=utf-8", "text/html"):
        headers = CIMultiDict({"Content-Type": content_type})
        assert client._format_error_message(status, text, headers) == message


async def test_read_only_percentage_retry_on_the_real_error(version, tool_text):
    """update_work_package recognises the real 422 and retries without percentage_done."""
    recorded = load(version, "percentage_done_update_status_based")
    wp = load(version, "work_package")["body"]
    error = OpenProjectClient("https://op.test", "k")._api_error(
        recorded["status"], json.dumps(recorded["body"])
    )
    calls = []

    class _Client:
        async def get_work_package(self, wp_id):
            return wp

        async def update_work_package(self, wp_id, data, current=None):
            calls.append(dict(data))
            if "percentage_done" in data:
                raise error
            return wp

    text = await tool_text(
        "update_work_package",
        _Client(),
        work_package_id=wp["id"],
        subject="x",
        percentage_done=50,
    )
    assert "updated successfully" in text.lower(), text
    assert "read-only" in text
    assert len(calls) == 2 and "percentage_done" not in calls[1]


@pytest.mark.parametrize(
    "tool,client_method,fixture,id_argument,arguments",
    [
        (
            "update_project",
            "update_project",
            "project_updated",
            "project_id",
            {"name": "N"},
        ),
        (
            "update_time_entry",
            "update_time_entry",
            "time_entry_updated",
            "time_entry_id",
            {"hours": 2.0},
        ),
        (
            "update_membership",
            "update_membership",
            "membership_updated",
            "membership_id",
            {"role_ids": [3]},
        ),
        (
            "update_work_package_relation",
            "update_work_package_relation",
            "relation_updated",
            "relation_id",
            {"description": "D"},
        ),
    ],
)
async def test_a_real_update_answer_holds_the_item(
    version, tool_text, tool, client_method, fixture, id_argument, arguments
):
    """Every recorded update answer passes the check that an update's answer
    holds the item (#431), through the tool that reads it: a failed check
    would be an Internal error (``tool_text`` raises)."""
    recorded = load(version, fixture)
    assert recorded["status"] == 200
    body = recorded["body"]

    class _Client:
        pass

    async def respond(*args, **kwargs):
        return json.loads(json.dumps(body))

    fake = _Client()
    setattr(fake, client_method, respond)
    text = await tool_text(tool, fake, **{id_argument: body["id"]}, **arguments)
    assert "updated successfully" in text, text
    assert f"#{body['id']}" in text


def test_work_based_mode_accepts_percentage(version):
    recorded = load(version, "percentage_done_update_work_based")
    assert recorded["status"] == 200


# --- forms, version detection, capabilities --------------------------------------


async def test_allowed_values_from_a_real_form(version, tool_text):
    wp = load(version, "work_package")["body"]
    form = load(version, "work_package_form")["body"]

    class _Client:
        async def get_work_package(self, wp_id):
            return wp

        async def get_work_package_form(self, wp_id, changes, current=None):
            return form

        async def get_by_href(self, href):
            return {"total": 0, "_embedded": {"elements": []}}

    text = await tool_text(
        "get_work_package_allowed_values", _Client(), work_package_id=wp["id"]
    )
    assert not text.startswith("❌"), text
    assert f"**Status** (`status`): {wp['_embedded']['status']['name']}" in text
    assert "Allowed (" in text


@pytest.mark.parametrize(
    "form_fixture,read_only",
    [("work_package_form", False), ("work_package_form_status_based", True)],
    ids=["work-based", "status-based"],
)
async def test_allowed_values_shows_whether_percentage_done_is_writable(
    version, tool_text, form_fixture, read_only
):
    """The form tells before writing whether % Complete is writable (#6).

    In status-based progress mode OpenProject derives % Complete from the
    status: the form's schema marks it writable=false, and a PATCH would fail
    with 422 PropertyIsReadOnly (percentage_done_update_status_based).
    """
    wp = load(version, "work_package")["body"]
    form = load(version, form_fixture)["body"]
    assert form["_embedded"]["schema"]["percentageDone"]["writable"] is not read_only

    class _Client:
        async def get_work_package(self, wp_id):
            return wp

        async def get_work_package_form(self, wp_id, changes, current=None):
            return form

    text = await tool_text(
        "get_work_package_allowed_values",
        _Client(),
        work_package_id=wp["id"],
        fields="percentageDone",
    )
    line = next(row for row in text.splitlines() if "(`percentageDone`)" in row)
    assert line.startswith("**% Complete** (`percentageDone`)"), text
    assert line.endswith("(read-only)") is read_only, line


def test_attachment_upload_and_download(version):
    """The client's upload works, and the content endpoint the download tool uses
    (not in the API spec) serves the file back, on every version (#68)."""
    uploaded = load(version, "attachment_uploaded")
    content = load(version, "attachment_content")
    attachment = uploaded["body"]
    assert uploaded["status"] == 201
    assert attachment["_links"]["downloadLocation"]["href"] == (
        f"/api/v3/attachments/{attachment['id']}/content"
    )
    assert content["status"] == 200
    assert content["body"]["matchesUpload"] is True


async def test_capabilities_from_the_real_spec(version):
    root = load(version, "root")["body"]
    paths = load(version, "api_spec_paths")["body"]["paths"]

    class _Client:
        async def test_connection(self):
            return root

        async def get_api_spec(self):
            return {"paths": {p: {} for p in paths}}

    client = _Client()
    assert await compat.server_version(client) == root["coreVersion"]
    has_sprints = await compat.has_endpoint(client, "/api/v3/sprints")
    assert has_sprints is (compat.parse_version(root["coreVersion"])[:2] >= (17, 3))
    # The endpoint that 404'd in #22 is not part of any supported version's API.
    assert await compat.has_endpoint(client, "/api/v3/time_entries/activities") is False


# --- roles (#196) ------------------------------------------------------------------


async def test_list_roles_marks_the_seeded_special_roles(version, tool_text):
    """The roles filters tell project roles from built-in and global ones."""
    responses = {None: load(version, "roles_collection")}
    for name, filters in (
        ("roles_project", user_queries.project_role_filters()),
        ("roles_global", user_queries.global_role_filters()),
        ("roles_builtin", user_queries.builtin_role_filters()),
    ):
        responses[encode(filters)] = load(version, name)
    assert all(r["status"] == 200 for r in responses.values())

    class _Client:
        async def get_roles(self, filters=None):
            return normalize_collection(responses[filters]["body"])

    text = await tool_text("list_roles", _Client())
    project, _, others = text.partition("**Other roles**")

    assert "- **Member** (ID: " in project
    for name in ("Non member", "Anonymous"):
        assert name not in project
        assert re.search(
            rf"- \*\*{name}\*\* \(ID: \d+, kind: builtin\) "
            r"\(OpenProject applies it itself\)",
            others,
        ), text

    def elements(name):
        return load(version, name)["body"]["_embedded"]["elements"]

    # Every recorded role lands where its filter puts it, on every major.
    marked = {
        "roles_global": ("global", "given outside any project"),
        "roles_builtin": ("builtin", "OpenProject applies it itself"),
    }
    special = set()
    for name, (kind, note) in marked.items():
        assert elements(name), f"{name} is empty for OpenProject {version}"
        for role in elements(name):
            special.add(role["id"])
            line = f"- **{role['name']}** (ID: {role['id']}, kind: {kind}) ({note})\n"
            assert line in others, text
    project_ids = {role["id"] for role in elements("roles_project")}
    assert project_ids, f"roles_project is empty for OpenProject {version}"
    assert not project_ids & special
    for role in elements("roles_collection"):
        line = f"- **{role['name']}** (ID: {role['id']}"
        if role["id"] in project_ids:
            assert f"{line}, kind: project)\n" in project, text
        else:
            assert line not in project, text
            if role["id"] not in special:
                note = (
                    "for example a role for sharing one work package or a project query"
                )
                assert f"{line}, kind: other) ({note})\n" in others, text


async def test_get_role_shows_the_recorded_role(version, tool_text):
    """A recorded role prints its name and kind, and nothing else: OpenProject
    15-18 send no permissions for a role (#352)."""
    role = load(version, "role")
    assert role["status"] == 200
    assert set(role["body"]) == {"_links", "_type", "id", "name"}
    responses = {
        encode(filters): load(version, name)["body"]
        for name, filters in (
            ("roles_project", user_queries.project_role_filters()),
            ("roles_global", user_queries.global_role_filters()),
            ("roles_builtin", user_queries.builtin_role_filters()),
        )
    }

    class _Client:
        async def get_role(self, role_id):
            assert role_id == role["body"]["id"]
            return role["body"]

        async def get_roles(self, filters=None):
            return normalize_collection(responses[filters])

    text = await tool_text("get_role", _Client(), role_id=role["body"]["id"])
    assert text == (
        f"✅ **Role #{role['body']['id']}**\n\n"
        f"**Name**: {role['body']['name']}\n"
        "**Kind**: project (use it in role_ids of create_membership and "
        "update_membership)\n"
    )


def _recorded_role_kinds(version) -> dict[Any, str]:
    """The role kinds the recorded filtered lists give, as the roles tools
    find them."""
    lists = [
        normalize_collection(load(version, name)["body"])
        for name in ("roles_project", "roles_global", "roles_builtin")
    ]
    return users_mapping.role_kinds(*lists)


def test_the_text_of_real_roles_states_every_fact(version):
    """With the kinds the recorded filtered lists give, list_roles and
    get_role give each role's kind as its value (ADR 0006, #277 area 4); the
    project roles come first, each group in OpenProject's order, and the
    list says it is whole. Without kinds, the list prints its notice."""
    collection = normalize_collection(load(version, "roles_collection")["body"])
    kinds = _recorded_role_kinds(version)
    listed = users_mapping.role_list(collection, kinds)
    assert {role.kind for role in listed.items} == {
        "project",
        "global",
        "builtin",
        "other",
    }
    first_other = next(
        i for i, role in enumerate(listed.items) if role.kind != "project"
    )
    assert all(role.kind != "project" for role in listed.items[first_other:])
    text = render(listed)
    for role in listed.items:
        line = f"- **{role.name}** (ID: {role.id}, kind: {role.kind})"
        assert line in text, text
    count = len(listed.items)
    assert text.endswith(f"Showing 1-{count} of {count} roles total: the whole list\n")
    unknown = render(users_mapping.role_list(collection, None))
    for role in listed.items:
        assert f"- **{role.name}** (ID: {role.id})\n" in unknown, unknown
    assert unknown.endswith(f"\n⚠️ {users_mapping.KINDS_UNKNOWN.message}\n")
    role = load(version, "role")["body"]
    mapped = users_mapping.role(role, kinds)
    assert (mapped.id, mapped.name, mapped.kind) == (
        role["id"],
        role["name"],
        "project",
    )
    head = f"✅ **Role #{role['id']}**\n\n**Name**: {role['name']}\n"
    assert render(mapped) == head + (
        "**Kind**: project (use it in role_ids of create_membership and "
        "update_membership)\n"
    )
    assert render(users_mapping.role(role, None)) == head + (
        "**Kind**: not found out (op-mcp couldn't tell whether it can be given "
        "in a project membership)\n"
    )


@pytest.mark.parametrize(
    "fixture", ["user", "users_me", "users_me_member", "users_me_system"]
)
def test_real_users_map_every_field(version, fixture):
    """Every recorded user maps its fields as OpenProject sends them: the
    admin flag only to an admin's key (users_me_member has none: null), no
    email for the System user, and an empty login (#277, Q8)."""
    raw = load(version, fixture)["body"]
    mapped = users_mapping.user(raw)
    assert mapped.id == raw["id"]
    assert mapped.name == raw["name"]
    assert mapped.email == raw.get("email")
    assert mapped.login == raw["login"]
    assert mapped.status == raw["status"]
    assert mapped.admin == raw.get("admin")
    assert sent_time(mapped.created_at) == raw["createdAt"]
    assert sent_time(mapped.updated_at) == raw["updatedAt"]
    assert ("admin" in raw) == (fixture != "users_me_member")
    assert ("email" in raw) == (fixture != "users_me_system")


def test_real_user_lists_map_every_field(version):
    """The recorded users list (an admin's) maps each user's fields, and is
    whole."""
    collection = normalize_collection(load(version, "users_collection")["body"])
    elements = collection["_embedded"]["elements"]
    listed = users_mapping.user_list(collection)
    assert [item.id for item in listed.items] == [e["id"] for e in elements]
    for item, raw in zip(listed.items, elements, strict=True):
        assert (item.name, item.email, item.login, item.status, item.admin) == (
            raw["name"],
            raw["email"],
            raw["login"],
            raw["status"],
            raw["admin"],
        )
    assert listed.page.total == collection["total"] == len(elements)
    assert not listed.page.truncated


# --- time entries (#354) -----------------------------------------------------------


def recorded_time_entries(version):
    """The time entries of the recorded work package: the collection of the
    work-package filter this major accepts (compat._time_entry_wp_filters)."""
    for name in ("time_entries_by_entity", "time_entries_by_work_package"):
        recorded = load(version, name)
        if recorded["status"] == 200:
            return recorded["body"]
    pytest.fail(f"no time-entry filter recorded with 200 for OpenProject {version}")


async def test_list_time_entries_prints_the_linked_names(version, tool_text):
    """A time-entry collection embeds nothing (15-18): the project, work
    package, user and activity lines come from each entry's links."""
    body = recorded_time_entries(version)
    elements = body["_embedded"]["elements"]
    assert elements, "the recorded work package has a time entry"

    class _Client:
        async def get_time_entries(self, filters=None):
            return normalize_collection(json.loads(json.dumps(body)))

    text = await tool_text("list_time_entries", _Client())
    for entry in elements:
        assert "_embedded" not in entry
        links = entry["_links"]
        project_id = links["project"]["href"].rsplit("/", 1)[-1]
        wp_id = links["workPackage"]["href"].rsplit("/", 1)[-1]
        user_id = links["user"]["href"].rsplit("/", 1)[-1]
        activity_id = links["activity"]["href"].rsplit("/", 1)[-1]
        assert (
            f"  Date: {entry['spentOn']}\n"
            f"  Project: {links['project']['title']} (ID: {project_id})\n"
            f"  Work Package: #{wp_id} {links['workPackage']['title']}\n"
            f"  User: {links['user']['title']} (ID: {user_id})\n"
            f"  Activity: {links['activity']['title']} (ID: {activity_id})\n"
        ) in text, text
        if "entity" in links:  # 16+: the same work package
            assert links["entity"]["href"] == links["workPackage"]["href"]


async def test_a_projects_time_entries_hold_time_on_no_work_package(version, tool_text):
    """The project filter (#258) lists the time logged in the project on no
    work package too: on the project alone on 15, on a meeting from 16 on
    (the recorder logs it through rails on 17-18, whose API refuses a
    meeting). The text names its project and no work package."""
    recorded = load(version, "time_entries_by_project")
    assert recorded["status"] == 200, recorded
    body = recorded["body"]

    class _Client:
        async def get_time_entries(self, filters=None):
            return normalize_collection(json.loads(json.dumps(body)))

    text = await tool_text("list_time_entries", _Client())
    elsewhere = [
        entry
        for entry in body["_embedded"]["elements"]
        if not (entry["_links"].get("workPackage") or {}).get("href")
    ]
    assert len(elsewhere) == 1, body
    links = elsewhere[0]["_links"]
    entity = (links.get("entity") or {}).get("href")
    major = int(version.split(".")[0])
    assert (entity or "").startswith("/api/v3/meetings/") == (major >= 16), links
    entry = text.split(f"**Time Entry #{elsewhere[0]['id']}**\n", 1)[1]
    entry = entry.split("\n\n", 1)[0]
    project_id = links["project"]["href"].rsplit("/", 1)[-1]
    assert f"  Project: {links['project']['title']} (ID: {project_id})" in entry
    assert "Work Package" not in entry


# --- results: real responses map into the published output schemas (ADR 0002) ----


async def _output_schemas() -> dict:
    """Each tool's output schema, as a client lists it."""
    async with Client(server.create_server(client=object())) as client:
        return {tool.name: tool.output_schema for tool in await client.list_tools()}


@pytest.mark.parametrize("case", RESULT_CASES, ids=lambda case: case.name)
async def test_recorded_responses_fit_the_published_schema(version, case):
    """Every supported major must map into the frozen schema (#319): each tool
    with structured output, run on recorded responses through its case in
    the result table (tests/result_cases.py), returns a payload its listed
    output schema accepts."""
    bodies = {}
    for method, fixture in case.responses.items():
        bodies[method] = result_cases.load(version, fixture)
        if bodies[method] is None:
            pytest.skip(f"{fixture} not recorded for OpenProject {version}")
    _, payload = await result_cases.run_tool(
        tools_by_name()[case.tool], bodies, case.arguments(bodies), fixed=case.fixed
    )
    schema = (await _output_schemas())[case.tool]
    Draft202012Validator(schema).validate(payload)


def _read_whole(body: dict[str, Any]) -> dict[str, Any]:
    """A recorded collection as the gateway that reads every page returned
    it (Transport._get_all_pages): ``count`` the elements read, ``total`` at
    least as many."""
    elements = normalize_collection(body)["_embedded"]["elements"]
    total = body.get("total", len(elements))
    return {
        "_embedded": {"elements": elements},
        "total": max(total or 0, len(elements)),
        "count": len(elements),
    }


# --- the work-package writes' text (#277 area 8) ---------------------------------


def _report_in_full(rescheduled: dict[str, Any] | None) -> str:
    """The rescheduling report in full a write's text ends with, stated from
    the published ``rescheduled`` (ADR 0006, #277 areas 8 and 9): the work
    packages checked, also next to the ones that moved, each change by its
    published field name, and a cut check as incomplete. The recorded writes
    check without failing."""
    if rescheduled is None:
        return ""
    assert rescheduled["error"] is None, rescheduled
    checked = rescheduled["checked"]
    counted = f"{checked} related work package{'' if checked == 1 else 's'} checked"
    moved = rescheduled["work_packages"]
    if not moved and not checked:
        text = (
            "\nNo other work package's schedule changed: none depend on it "
            "through follows/precedes relations or the hierarchy.\n"
        )
    elif not moved:
        text = f"\nNo other work package's schedule changed ({counted}).\n"
    else:
        noun = "work package" if len(moved) == 1 else "work packages"
        of = f" (of {counted})" if checked else ""
        text = (
            f"\n🔁 OpenProject also changed the schedule of {len(moved)} {noun}{of}:\n"
        )
        for item in moved:
            name = " ".join((item["work_package"]["name"] or "").split())
            changes = ", ".join(
                f"{change['field']} {_schedule_value(change['field'], change['before'])}"
                f" → {_schedule_value(change['field'], change['after'])}"
                for change in item["changes"]
            )
            subject = f" {name}" if name else ""
            text += f"  - #{item['work_package']['id']}{subject}: {changes}\n"
    if not rescheduled["complete"]:
        text += (
            "  The check stopped at its limit of 50 work packages or 10 steps "
            "along the dependencies, so work packages further along may have "
            "changed too: check them with get_work_package.\n"
        )
    return text


WORK_PACKAGE_WRITES = [
    case
    for case in RESULT_CASES
    if case.tool
    in {
        "create_work_package",
        "update_work_package",
        "delete_work_package",
        "add_work_package_comment",
    }
]


def _change_text(value: Any) -> str:
    """A change's value as the confirmation states it."""
    if isinstance(value, list):
        return ", ".join(_change_text(item) for item in value) or "none"
    if isinstance(value, dict):
        name = " ".join((value["name"] or "").split())
        return f"{name or 'Unknown'} (ID: {value['id']})"
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


@pytest.mark.parametrize("case", WORK_PACKAGE_WRITES, ids=lambda case: case.name)
async def test_the_write_text_of_real_responses_states_every_fact(version, case):
    """The text of each recorded write gives what the JSON gives (ADR 0006,
    #277 area 8): a created or updated work package as get_work_package
    gives it, each change by its published name, a delete's descendants and
    relations, a comment's kind, whole text, user's ID and time; and ends
    with the rescheduling report in full."""
    bodies = {}
    for method, fixture in case.responses.items():
        bodies[method] = result_cases.load(version, fixture)
        if bodies[method] is None:
            pytest.skip(f"{fixture} not recorded for OpenProject {version}")
    arguments = case.arguments(bodies)
    text, data = await result_cases.run_tool(
        tools_by_name()[case.tool], bodies, arguments, fixed=case.fixed
    )
    if case.tool == "add_work_package_comment":
        raw = bodies["add_work_package_comment"]
        user = id_of_href(raw["_links"]["user"]["href"])
        assert f"**Activity ID**: {raw['id']}\n**Kind**: comment\n" in text, text
        assert f"**Comment**: {raw['comment']['raw']}\n" in text, text
        # A comment OpenProject merged into older changes: the time is when
        # the activity began, which the line says.
        merged = " (when the activity began: " if data["details"] else "\n"
        created = f"(ID: {user})\n**Created**: {raw['createdAt']}{merged}"
        assert created in text, text
        for detail in data["details"]:
            assert f"  - {' '.join(detail.split())}\n" in text, text
        return
    report = _report_in_full(data["rescheduled"])
    assert text.endswith(report), (report, text)
    if case.tool == "delete_work_package":
        deleted = data["deleted"]
        for ref in deleted["descendants"]:
            assert f"    - #{ref['id']}" in text, text
        for rel in deleted["relations"]:
            assert f"    - #{rel['id']}: #{rel['from_work_package']['id']} " in text
        if deleted["time_entries"]:
            hours = f"{deleted['logged_hours']!r} h in total\n"
            assert f"{deleted['time_entries']} time " in text and hours in text, text
        return
    raw = bodies[case.tool]
    shown = raw.get("displayId")
    lead = f"#{raw['id']}"
    if shown not in (None, raw["id"], str(raw["id"])):
        lead = f"{shown} ({lead})"
    verb = "created" if case.tool == "create_work_package" else "updated"
    assert text.startswith(f"✅ Work package {lead} {verb} successfully!\n\n"), text
    detail = render(work_packages_mapping.work_package(raw))
    for line in detail.split("\n\n", 1)[1].splitlines():
        assert line in text.splitlines(), (line, text)
    for change in data["changes"]:
        if change["field"] == "description" and change["after"] == data["description"]:
            continue
        if case.tool == "create_work_package":
            line = f"  - {change['field']}: {_change_text(change['after'])}\n"
        else:
            line = (
                f"  - {change['field']}: {_change_text(change['before'])} → "
                f"{_change_text(change['after'])}\n"
            )
        assert line in text, (line, text)


def test_real_time_entries_map_every_field(version):
    """Every recorded time entry maps its fields: OpenProject sends each
    one's ID, hours (null while its timer runs), date, comment, and its work
    package, user and activity as titled links, which a write's answer also
    embeds under the same names (#277)."""
    collection = _read_whole(result_cases.load(version, result_cases.TIME_ENTRIES))
    entries = [
        *collection["_embedded"]["elements"],
        *(
            load(version, name)["body"]
            for name in (
                "time_entry_created",
                "time_entry_updated",
                "time_entry_ongoing",
            )
        ),
    ]
    for raw in entries:
        mapped = time_entries_mapping.time_entry(raw)
        links = raw["_links"]
        assert mapped.id == raw["id"]
        assert str(mapped.spent_on) == raw["spentOn"]
        assert mapped.comment == (raw["comment"]["raw"] or None)
        assert mapped.work_package is not None and mapped.activity is not None
        for ref, name, embedded in (
            (mapped.work_package, "workPackage", "subject"),
            (mapped.user, "user", "name"),
            (mapped.activity, "activity", "name"),
        ):
            assert ref.id == int(links[name]["href"].rsplit("/", 1)[-1])
            assert ref.name == links[name]["title"]
            if "_embedded" in raw:
                assert raw["_embedded"][name][embedded] == ref.name
        if raw["ongoing"]:
            assert raw["hours"] is None and mapped.hours is None
        else:
            assert mapped.hours in (1.5, 2.0)
    listed = time_entries_mapping.time_entry_list(collection)
    assert listed.total_hours == 2.0
    assert listed.page.total == collection["total"] == 1


def test_real_time_entry_activities_map_every_field(version):
    """Every activity a recorded form allows maps: its ID, name and whether
    it is the default (#277). The form asked for no work package or
    project allows none."""
    assert not (
        load(version, "time_entry_form_unscoped")["body"]["_embedded"]["schema"][
            "activity"
        ]["_embedded"]["allowedValues"]
    )
    for name in ("time_entry_form_work_package", "time_entry_form_project"):
        allowed = allowed_activities(load(version, name)["body"])
        listed = time_entries_mapping.activity_list(allowed, None, 3)
        assert [(a.id, a.name, a.is_default) for a in listed.items] == [
            (raw["id"], raw["name"], raw["default"]) for raw in allowed
        ]
        assert sum(a.is_default for a in listed.items) == 1


def test_the_time_entries_text_of_real_responses_states_every_fact(version):
    """The text of a recorded list, write and running timer gives what the
    JSON gives (ADR 0006, #277 area 3): hours to every digit, a running
    timer as running, the work package, user and activity with their IDs,
    and that the list is whole."""
    collection = _read_whole(result_cases.load(version, result_cases.TIME_ENTRIES))
    listed = time_entries_mapping.time_entry_list(collection)
    text = render(listed)
    for item in listed.items:
        assert f"**Time Entry #{item.id}**\n  Hours: {item.hours!r}\n" in text, text
    assert f"**Total Hours**: {listed.total_hours!r}\n" in text, text
    count = len(listed.items)
    assert text.endswith(
        f"Showing 1-{count} of {count} "
        f"{'time entry' if count == 1 else 'time entries'} total: the whole list\n"
    ), text
    for name in ("time_entry_created", "time_entry_updated", "time_entry_ongoing"):
        raw = load(version, name)["body"]
        written = time_entries_mapping.updated_time_entry(raw)
        text = render(written)
        links = raw["_links"]
        hours = "none yet, its timer is running" if raw["ongoing"] else written.hours
        assert f"**Hours**: {hours}\n" in text, text
        wp_id = links["workPackage"]["href"].rsplit("/", 1)[-1]
        assert (
            f"**Work Package**: #{wp_id} {links['workPackage']['title']}\n"
        ) in text, text
        for label, link in (("Activity", "activity"), ("User", "user")):
            ref_id = links[link]["href"].rsplit("/", 1)[-1]
            assert f"**{label}**: {links[link]['title']} (ID: {ref_id})\n" in text, text


def test_real_attachments_map_every_field(version):
    """Every recorded attachment maps its fields: OpenProject sends each one's
    file name, size, content type, description ("" for none), author link
    with the user's name as its title, and createdAt (#277)."""
    collection = normalize_collection(load(version, "attachments_collection")["body"])
    elements = collection["_embedded"]["elements"]
    singles = [
        load(version, name)["body"]
        for name in (
            "attachment",
            "attachment_uploaded",
            "attachment_uploaded_described",
        )
    ]
    assert len(elements) == 2
    for raw in [*elements, *singles]:
        mapped = attachments_mapping.attachment(raw)
        assert mapped.id == raw["id"]
        assert mapped.file_name == raw["fileName"]
        assert mapped.size_bytes == raw["fileSize"]
        assert mapped.content_type == raw["contentType"]
        assert mapped.description == (raw["description"]["raw"] or None)
        author = raw["_links"]["author"]
        assert mapped.author.id == int(author["href"].rsplit("/", 1)[-1])
        assert mapped.author.name == author["title"]
        assert mapped.created_at == datetime.fromisoformat(raw["createdAt"])
        assert sent_time(mapped.created_at) == raw["createdAt"]
    described = attachments_mapping.uploaded_attachment(singles[2])
    assert described.description == "Contract attachment description"
    listed = attachments_mapping.attachment_list(collection, 7)
    assert [item.id for item in listed.items] == [e["id"] for e in elements]
    assert listed.page.total == collection["total"] == 2


def test_the_attachments_text_of_real_responses_states_every_fact(version):
    """The text of a recorded list, detail and upload gives what the JSON
    gives (ADR 0006, #277 area 2): each attachment's author by name and ID,
    an upload's description, author and time, and that the list is whole."""
    collection = normalize_collection(load(version, "attachments_collection")["body"])
    listed = attachments_mapping.attachment_list(collection, 7)
    text = render(listed)
    for item in listed.items:
        assert f"- **{item.file_name}** (ID: {item.id})\n" in text, text
        assert (
            f"  Author: {item.author.name} (ID: {item.author.id})\n"
            f"  Created: {sent_time(item.created_at)}\n"
        ) in text, text
    count = len(listed.items)
    assert text.endswith(
        f"Showing 1-{count} of {count} "
        f"{'attachment' if count == 1 else 'attachments'} total: the whole list\n"
    ), text
    for name in ("attachment_uploaded", "attachment_uploaded_described"):
        raw = load(version, name)["body"]
        uploaded = attachments_mapping.uploaded_attachment(raw)
        text = render(uploaded)
        author = raw["_links"]["author"]
        assert f"**ID**: #{raw['id']}\n" in text, text
        assert (
            f"**Author**: {author['title']} "
            f"(ID: {author['href'].rsplit('/', 1)[-1]})\n"
            f"**Created**: {raw['createdAt']}\n"
        ) in text, text
        description = raw["description"]["raw"]
        assert (f"**Description**: {description}\n" in text) is bool(description)


def test_real_versions_map_every_field(version):
    """Every recorded version maps its fields; a version shared by a project
    the member can't see keeps that project as a reference without an ID
    (17+: the undisclosed URN). 15 and 16 still name it to that member: their
    VersionRepresenter is cached with a key that leaves the user out, so the
    skip_render that drops the link for a project the key can't see applies
    only to whoever renders the version first, here the admin's POST. A
    version first rendered for a user who can't see the project has no link
    for anyone, and maps to the same reference without an ID (#277,
    decision 1)."""
    body = normalize_collection(load(version, "versions_collection_member")["body"])
    for raw in body["_embedded"]["elements"]:
        mapped = versions_mapping.version_item(raw)
        assert mapped.id == raw["id"]
        assert mapped.name == raw["name"]
        assert mapped.status == raw["status"]
        assert mapped.description == (raw["description"]["raw"] or None)
        assert str(mapped.start_date or "") == (raw["startDate"] or "")
        assert str(mapped.due_date or "") == (raw["endDate"] or "")
        link = raw["_links"]["definingProject"]
        assert mapped.project is not None
        if link["href"] == "urn:openproject-org:api:v3:undisclosed":
            assert int(version) >= 17
            assert (mapped.project.id, mapped.project.name) == (None, None)
        else:
            assert mapped.project.id == int(link["href"].rsplit("/", 1)[-1])
            assert mapped.project.name == link["title"]
    created = load(version, "version_created")["body"]
    assert versions_mapping.created_version(created).due_date is not None


def test_the_versions_text_of_real_responses_states_every_fact(version):
    """The text of a recorded list and creation gives what the JSON gives
    (ADR 0006, #277 area 1): each version's defining project by its name and
    ID, a project the member can't see as hidden rather than by the
    undisclosed link's title (17+), and that the list is whole."""
    for fixture in ("versions_collection", "versions_collection_member"):
        collection = normalize_collection(load(version, fixture)["body"])
        elements = collection["_embedded"]["elements"]
        assert elements, f"{fixture}: the recorded project has a version"
        listed = versions_mapping.version_list(collection, 7)
        text = render(listed)
        for item in listed.items:
            assert item.project is not None
            if item.project.id is None:
                project = "hidden (a project you can't see)"
            else:
                project = f"{item.project.name} (ID: {item.project.id})"
            entry = f"**{item.name}** (ID: {item.id})\n"
            assert entry in text, (entry, text)
            assert f"  Project: {project}\n" in text, (project, text)
        assert "Undisclosed" not in text, text
        assert text.endswith(
            f"Showing 1-{len(elements)} of {len(elements)} "
            f"{'version' if len(elements) == 1 else 'versions'} total: "
            "the whole list\n"
        ), text
    created = load(version, "version_created")["body"]
    mapped = versions_mapping.created_version(created)
    assert mapped.project is not None and mapped.project.id is not None
    text = render(mapped)
    assert f"**ID**: #{created['id']}\n" in text, text
    assert (
        f"**Project**: {created['_links']['definingProject']['title']} "
        f"(ID: {mapped.project.id})\n"
    ) in text, text


def test_a_real_news_entry_maps_every_field(version):
    news = load(version, "news")["body"]
    entry = news_mapping.news_entry(news)
    assert entry.id == news["id"]
    assert entry.title == news["title"]
    assert entry.summary == news["summary"] == "Contract summary"
    assert entry.description == news["description"]["raw"] == "Contract **body**"
    project = news["_links"]["project"]
    assert entry.project is not None
    # A program or portfolio (17+) links as /api/v3/programs/N or
    # /api/v3/portfolios/N, and a path prefix may come before /api/v3.
    workspace = re.fullmatch(
        r"(?:/[^/]+)*/api/v3/(?:projects|programs|portfolios)/(\d+)", project["href"]
    )
    assert workspace is not None, project["href"]
    assert entry.project.id == int(workspace[1])
    assert entry.project.name == project["title"]
    assert entry.author is not None and entry.author.id is not None
    assert entry.author.name == news["_links"]["author"]["title"]
    assert entry.created_at == datetime.fromisoformat(news["createdAt"])


def test_the_news_text_of_real_responses_states_every_fact(version):
    """The text of a recorded entry and list gives what the JSON gives
    (ADR 0006, #395): the IDs, labelled; the names; createdAt as
    OpenProject sent it in the detail, its date in the list; the content;
    and that the list is whole. It prints no link to OpenProject, whose API
    paths the 1.x text printed (maintainers' decision of 2026-12-06 on #367).
    The recorder publishes the news in a plain project; tests/test_news_tools.py
    checks a program's and a portfolio's links, and a path prefix."""
    news = load(version, "news")["body"]
    links = news["_links"]
    project_id = news_mapping.news_entry(news).project.id
    author_id = news_mapping.news_entry(news).author.id
    text = render(news_mapping.news_entry(news))
    for line in (
        f"📰 News Entry #{news['id']}\n\n# {news['title']}\n",
        f"**Project**: {links['project']['title']} (ID: {project_id})\n",
        f"**Author**: {links['author']['title']} (ID: {author_id})\n",
        f"**Created**: {news['createdAt']}\n",
        f"## Summary\n\n{news['summary']}\n",
        f"## Description\n\n{news['description']['raw']}\n",
    ):
        assert line in text, (line, text)
    assert "/api/v3" not in text, text
    collection = normalize_collection(load(version, "news_collection")["body"])
    elements = collection["_embedded"]["elements"]
    assert elements, "the recorded project has a news entry"
    assert collection["total"] == len(elements)
    listed = render(news_mapping.news_list(collection, 0))
    for element, item in zip(
        elements, news_mapping.news_list(collection, 0).items, strict=True
    ):
        assert item.project is not None and item.author is not None
        entry = (
            f"**{element['title']}** (ID: {element['id']})\n"
            f"   📁 Project: {element['_links']['project']['title']} "
            f"(ID: {item.project.id})\n"
            f"   👤 Author: {element['_links']['author']['title']} "
            f"(ID: {item.author.id})\n"
            f"   📅 Created: {element['createdAt'][:10]}\n"
        )
        assert entry in listed, (entry, listed)
    noun = "news entry" if len(elements) == 1 else "news entries"
    assert listed.endswith(
        f"Showing 1-{len(elements)} of {len(elements)} {noun} total: the whole list\n"
    )


# --- Sprints (17.3+; 15 and 16 have no recordings and skip) ----------------

SPRINT_STATUS_URN = "urn:openproject-org:api:v3:sprints:status:"
# OpenProject's German titles (modules/backlogs/config/locales/crowdin/de.yml).
GERMAN_SPRINT_STATUS = {
    "in_planning": "In Planung",
    "active": "Aktiv",
    "completed": "Abgeschlossen",
}


def _in_german(sprint):
    """The sprint as a German API user gets it: only the status title differs."""
    sprint = json.loads(json.dumps(sprint))
    status = sprint["_links"]["status"]
    status["title"] = GERMAN_SPRINT_STATUS[
        status["href"].removeprefix(SPRINT_STATUS_URN)
    ]
    return sprint


def _recorded_sprints(version):
    collection = load(version, "sprints_all_collection")["body"]
    return [
        load(version, "sprint")["body"],
        load(version, "sprint_planned")["body"],
        *collection["_embedded"]["elements"],
    ]


class _SprintsClient:
    def __init__(self, version, sprint_list=(), work_packages=None):
        self.version = version
        self.core_version = load(version, "sprint")["coreVersion"]
        self.sprint_list = list(sprint_list)
        self.work_packages = work_packages

    async def test_connection(self):
        return {"coreVersion": self.core_version}

    async def get_sprints(self, project_id=None, offset=1, page_size=25):
        elements = self.sprint_list if offset == 1 else []
        return normalize_collection(
            {"_embedded": {"elements": elements}, "total": len(self.sprint_list)}
        )

    async def get_sprint(self, sprint_id):
        return next(s for s in self.sprint_list if s["id"] == sprint_id)

    async def get_work_packages(self, **kwargs):
        return normalize_collection(json.loads(json.dumps(self.work_packages)))

    async def get_statuses(self):
        return normalize_collection(
            json.loads(json.dumps(load(self.version, "statuses_collection")["body"]))
        )


def test_sprint_status_is_read_from_the_urn(version):
    """The recorded status links are the URN, in English and in German (#351)."""
    for sprint in _recorded_sprints(version):
        href = sprint["_links"]["status"]["href"]
        assert href.startswith(SPRINT_STATUS_URN), href
        value = href.removeprefix(SPRINT_STATUS_URN)
        assert value in ("in_planning", "active", "completed")
        assert sprints_mapping.status_of(sprint) == value
        assert sprints_mapping.status_of(_in_german(sprint)) == value


@pytest.mark.parametrize(
    "status,shown",
    [
        ("active", "**Contract sprint** "),
        ("in_planning", "**Contract sprint (planned)** "),
    ],
)
async def test_list_sprints_filters_real_responses_in_german(
    version, tool_text, status, shown
):
    """For a German API user the filter matched nothing (#351)."""
    body = load(version, "sprints_all_collection")["body"]
    german = [_in_german(s) for s in body["_embedded"]["elements"]]
    client = _SprintsClient(version, german)
    text = await tool_text("list_sprints", client, status=status)
    assert "(1 shown)" in text, text
    assert shown in text
    assert f"  Status: {status}\n" in text
    assert "❓" not in text
    if status == "in_planning":
        # The recorded sprint in planning has null dates (#357).
        assert "Dates" not in text and "None" not in text, text

    none = await tool_text("list_sprints", client, status="completed")
    assert none == "No sprints found for all projects with status 'completed'."


async def test_get_sprint_of_a_real_response_in_german(version, tool_text):
    sprint = _in_german(load(version, "sprint")["body"])
    client = _SprintsClient(version, [sprint])
    text = await tool_text("get_sprint", client, sprint_id=sprint["id"])
    assert f"🟢 **{sprint['name']}** (ID: {sprint['id']})\n  Status: active\n" in text


async def test_get_sprint_in_planning_without_dates(version, tool_text):
    """A recorded sprint in planning has null dates (#357)."""
    sprint = load(version, "sprint_planned")["body"]
    assert sprint["startDate"] is None and sprint["finishDate"] is None
    client = _SprintsClient(version, [sprint])
    text = await tool_text("get_sprint", client, sprint_id=sprint["id"])
    assert f"📋 **{sprint['name']}** (ID: {sprint['id']})\n" in text, text
    assert "Dates" not in text and "None" not in text, text


async def test_sprint_work_packages_count_what_came_back(version, tool_text):
    """A recorded page of one work package, with more on the server than the
    requested page size, says it shows 1, not the page size (#351), and how
    to see more: the tool takes no offset (#277, Q22 (a))."""
    body = json.loads(
        json.dumps(load(version, "sprint_work_packages_collection")["body"])
    )
    returned = len(body["_embedded"]["elements"])
    assert returned == body["count"] >= 1
    body["total"] = 60
    client = _SprintsClient(version, work_packages=body)
    text = await tool_text(
        "list_sprint_work_packages", client, sprint_id=1, page_size=50
    )
    assert text.endswith(
        f"\n📄 **Pagination**: Showing 1-{returned} of 60 work packages total\n"
        f"\n⚠️ Showing {returned} of 60 work packages: only the first page is "
        "returned. A larger page_size (up to 100) returns more; past 100, narrow "
        "the filters.\n"
    ), text


def test_real_sprints_map_every_field(version):
    """Every recorded sprint maps (#277 area 6): its status from the URN,
    its defining project from its link, both dates (null when unset), and
    timestamps the text prints back as OpenProject sent them (Q2 (a))."""
    for raw in _recorded_sprints(version):
        mapped = sprints_mapping.sprint(raw)
        links = raw["_links"]
        assert (mapped.id, mapped.name) == (raw["id"], raw["name"])
        assert mapped.status == links["status"]["href"].removeprefix(SPRINT_STATUS_URN)
        assert (mapped.project.id, mapped.project.name) == _link_ref(
            links["definingWorkspace"]
        )
        assert mapped.start_date == date_of(raw["startDate"])
        assert mapped.due_date == date_of(raw["finishDate"])
        assert sent_time(mapped.created_at) == raw["createdAt"]
        assert sent_time(mapped.updated_at) == raw["updatedAt"]
        assert sprints_mapping.sprint_item(raw).model_dump() == mapped.model_dump(
            exclude={"created_at", "updated_at"}
        )


@pytest.mark.parametrize(
    "fixture", ["sprint_work_packages_collection", "backlog_work_packages_collection"]
)
def test_real_sprint_work_package_lists_map_their_first_page(version, fixture):
    """The recorded sprint and backlog pages map into the shared work-package
    items, with no next offset: the tools return the first page only
    (#277, Q22 (a))."""
    body = normalize_collection(load(version, fixture)["body"])
    mapped = sprints_mapping.backlog_work_package_list(body, 3, closed={})
    elements = body["_embedded"]["elements"]
    assert [item.id for item in mapped.items] == [wp["id"] for wp in elements]
    assert mapped.page.count == len(elements) == body["count"]
    assert mapped.page.total == body["total"]
    assert mapped.page.next_offset is None
    assert mapped.page.truncated is (body["total"] > len(elements))


# The recorded sprint reads and the sprint lists of work packages (#277 area
# 6; tests/result_cases.py).
SPRINT_READS = [
    case for case in RESULT_CASES if case.tool in {"list_sprints", "get_sprint"}
]
SPRINT_WORK_PACKAGE_LISTS = [
    case
    for case in RESULT_CASES
    if case.tool in {"list_sprint_work_packages", "list_backlog_work_packages"}
]


@pytest.mark.parametrize("case", SPRINT_READS, ids=lambda case: case.name)
async def test_the_sprint_text_of_real_responses_states_every_fact(version, case):
    """The text of each recorded sprint list and sprint gives what the JSON
    gives (ADR 0006, #277 area 6): each sprint's status and its defining
    project by name and ID, the status the list was filtered by, and that a
    list is whole."""
    bodies = {}
    for method, fixture in case.responses.items():
        bodies[method] = result_cases.load(version, fixture)
        if bodies[method] is None:
            pytest.skip(f"{fixture} not recorded for OpenProject {version}")
    arguments = case.arguments(bodies)
    text, data = await result_cases.run_tool(
        tools_by_name()[case.tool], bodies, arguments, fixed=case.fixed
    )
    listed = "items" in data
    items = data.get("items", [data])
    assert items, text
    for item in items:
        name = " ".join(item["name"].split()) if listed else item["name"]
        assert f"**{name}** (ID: {item['id']})\n" in text, text
        assert f"  Status: {item['status']}\n" in text, text
        project = item["project"]
        if project["id"] is None:
            assert "  Project: hidden (a project you can't see)\n" in text, text
        else:
            line = f"  Project: {project['name']} (ID: {project['id']})\n"
            assert line in text, text
    if listed:
        if data["status"]:
            heading = f"🏃 **Sprints with status '{data['status']}' — "
            assert text.startswith(heading), text
            assert f"** ({len(items)} shown)" in text, text
        count, page = len(items), data["page"]
        noun = "sprint" if count == 1 else "sprints"
        if page["total"] == count and page["total_exact"]:
            assert text.endswith(
                f"Showing 1-{count} of {count} {noun} total: the whole list\n"
            ), text


@pytest.mark.parametrize("case", SPRINT_WORK_PACKAGE_LISTS, ids=lambda case: case.name)
async def test_the_sprint_lists_of_real_responses_state_every_fact(version, case):
    """The sprint and backlog lists print their items as list_work_packages
    does (#277 area 6): the same check of the recorded responses."""
    await test_the_work_package_text_of_real_responses_states_every_fact(version, case)


# --- work packages and their children (#277 area 5) -------------------------------

_WORK_PACKAGE_LISTS = (
    "work_packages_collection",
    "work_packages_overdue_collection",
    "work_packages_search_collection",
    "work_package_children_collection",
    "work_packages_by_id",
)
_WORK_PACKAGES = (
    "work_package",
    "work_package_full",
    "work_package_child",
    "work_package_milestone",
)


def _link_ref(link: dict[str, Any]) -> tuple[int, str]:
    return int(link["href"].rsplit("/", 1)[-1]), link["title"]


def test_real_listed_work_packages_map_every_field(version):
    """Every recorded list's work packages map their fields (#277 area 5): a
    list embeds nothing, so the type, status and priority come from their
    links, titled with their names; displayId only from 17.4 on, as text;
    a milestone's one date as both its start and its due date (Q19 (a))."""
    for name in _WORK_PACKAGE_LISTS:
        body = load(version, name)["body"]
        for raw in normalize_collection(body)["_embedded"]["elements"]:
            item = work_packages_mapping.work_package_item(raw, closed={})
            links = raw["_links"]
            assert "_embedded" not in raw, name
            assert item.id == raw["id"] and item.subject == raw["subject"]
            for ref, link in (
                (item.type, "type"),
                (item.status, "status"),
                (item.priority, "priority"),
            ):
                assert (ref.id, ref.name) == _link_ref(links[link])
            if int(version) >= 17:
                assert item.display_id == str(raw["displayId"])
            else:
                assert item.display_id is None and "displayId" not in raw
            if links["assignee"]["href"]:
                assert item.assignee is not None
                assert (item.assignee.id, item.assignee.name) == _link_ref(
                    links["assignee"]
                )
            else:
                assert item.assignee is None
            if links["parent"]["href"]:
                assert item.parent is not None
                assert (item.parent.id, item.parent.name) == _link_ref(links["parent"])
                # The parent's displayId: on the link from 17.5 on (#569).
                shown = links["parent"].get("displayId")
                assert item.parent.display_id == shown
                assert (shown is not None) is (int(version) >= 17)
            else:
                assert item.parent is None
            assert item.percentage_done == raw["percentageDone"]
            if item.is_milestone:
                assert item.start_date == item.due_date == date_of(raw["date"])
            else:
                assert item.start_date == date_of(raw["startDate"])
                assert item.due_date == date_of(raw["dueDate"])


def test_real_work_packages_map_every_field(version):
    """Every recorded work package maps in full (#277 area 5): its embedded
    type, status, priority and project (with the identifier, Q18 (a)), its
    versions (version up to 17.6, targetVersions from 17.7), and timestamps
    the text prints back as OpenProject sent them (Q2 (a))."""
    for name in _WORK_PACKAGES:
        raw = load(version, name)["body"]
        mapped = work_packages_mapping.work_package(raw)
        embedded, links = raw["_embedded"], raw["_links"]
        for ref, field in (
            (mapped.type, "type"),
            (mapped.status, "status"),
            (mapped.priority, "priority"),
        ):
            assert (ref.id, ref.name) == (
                embedded[field]["id"],
                embedded[field]["name"],
            )
            assert (ref.id, ref.name) == _link_ref(links[field])
        project = embedded["project"]
        assert (mapped.project.id, mapped.project.name, mapped.project.identifier) == (
            project["id"],
            project["name"],
            project["identifier"],
        )
        version_links = [links["version"]] if links.get("version") else []
        version_links += links.get("targetVersions") or []
        assert [(v.id, v.name) for v in mapped.versions] == [
            _link_ref(link) for link in version_links if link["href"]
        ]
        assert mapped.schedule_manually == raw["scheduleManually"]
        assert mapped.lock_version == raw["lockVersion"]
        assert sent_time(mapped.created_at) == raw["createdAt"]
        assert sent_time(mapped.updated_at) == raw["updatedAt"]
        assert mapped.is_milestone == bool(embedded["type"]["isMilestone"])
        assert mapped.description == (raw["description"]["raw"] or None)


def test_a_real_milestone_publishes_its_date_as_start_and_due(version):
    """OpenProject sends a milestone's one date as ``date`` (#174): it is
    both start_date and due_date, and the text prints it once, as "Date"."""
    raw = load(version, "work_package_milestone")["body"]
    mapped = work_packages_mapping.work_package(raw)
    assert "startDate" not in raw and "dueDate" not in raw
    assert mapped.is_milestone
    assert str(mapped.start_date) == str(mapped.due_date) == raw["date"]
    text = render(mapped)
    assert f"**Date**: {raw['date']}\n" in text
    assert "Start Date" not in text and "Due Date" not in text


# --- relations (#277 area 9) ---------------------------------------------------------

_RELATIONS = (
    "relation",
    "relation_created",
    "relation_created_precedes",
    "relation_created_relates",
    "relation_updated",
)


def test_real_relations_map_every_field(version):
    """Every recorded relation maps its fields (#277 area 9): its ID and type
    as stored, both work packages from the links, titled with their
    subjects, which a single relation also embeds; the lag only on follows
    (null when unset, never on relates); the description, null for "" or
    none. OpenProject stores "A precedes B" as "B follows A" (#172)."""
    listed = normalize_collection(load(version, "relations_collection")["body"])
    relations = [
        *(load(version, name)["body"] for name in _RELATIONS),
        *listed["_embedded"]["elements"],
    ]
    for raw in relations:
        mapped = relations_mapping.relation(raw)
        links = raw["_links"]
        assert (mapped.id, mapped.type) == (raw["id"], raw["type"])
        assert mapped.type in ("follows", "relates")
        for ref, side in (
            (mapped.from_work_package, "from"),
            (mapped.to_work_package, "to"),
        ):
            assert (ref.id, ref.name) == _link_ref(links[side])
            if "_embedded" in raw:
                embedded = raw["_embedded"][side]
                assert (embedded["id"], embedded["subject"]) == (ref.id, ref.name)
        assert mapped.lag == raw.get("lag")
        assert ("lag" in raw) is (raw["type"] == "follows")
        assert mapped.description == (raw["description"] or None)
    precedes = load(version, "relation_created_precedes")["body"]
    assert precedes["type"] == "follows" and precedes["lag"] is None


def test_real_relations_list_maps_every_relation(version):
    """The recorded relations of a work package, read whole: every one, the
    work package the list is about, and no safety-limit cut."""
    body = _read_whole(load(version, "relations_collection")["body"])
    involved = result_cases._listed_relations({"list_work_package_relations": body})
    mapped = relations_mapping.relation_list(body, involved["work_package_id"])
    assert [item.id for item in mapped.items] == [
        rel["id"] for rel in body["_embedded"]["elements"]
    ]
    assert mapped.work_package_id == involved["work_package_id"]
    assert (mapped.page.count, mapped.page.truncated) == (body["count"], False)


# The recorded relation reads and writes (tests/result_cases.py; #277 area 9).
RELATION_CASES = [
    case
    for case in RESULT_CASES
    if case.tool
    in {
        "get_work_package_relation",
        "list_work_package_relations",
        "create_work_package_relation",
        "update_work_package_relation",
        "delete_work_package_relation",
    }
]


def _schedule_value(field: str, value: Any) -> str:
    """A published change's value as the report in full states it."""
    if field == "schedule_manually":
        return "unknown" if value is None else str(value).lower()
    return "none" if value is None else value


@pytest.mark.parametrize("case", RELATION_CASES, ids=lambda case: case.name)
async def test_the_relation_text_of_real_responses_states_every_fact(version, case):
    """The text of each recorded relation read and write gives what the JSON
    gives (ADR 0006, #277 area 9): each relation's type, both work packages
    with their IDs (the update's too), its lag and description; that the
    list is whole; and the rescheduling report in full, with the work
    packages checked and each change by its published field name."""
    bodies = {}
    for method, fixture in case.responses.items():
        bodies[method] = result_cases.load(version, fixture)
        if bodies[method] is None:
            pytest.skip(f"{fixture} not recorded for OpenProject {version}")
    text, data = await result_cases.run_tool(
        tools_by_name()[case.tool], bodies, case.arguments(bodies), fixed=case.fixed
    )
    listed = case.tool == "list_work_package_relations"
    if listed:
        relations = data["items"]
        count = len(relations)
        assert relations, text
        noun = "relation" if count == 1 else "relations"
        assert text.endswith(
            f"Showing 1-{count} of {count} {noun} total: the whole list\n"
        ), text
    elif "type" in data:
        relations = [data]
    else:
        relations = []
    for relation in relations:
        label = "  {}: " if listed else "**{}**: "
        assert label.format("Type") + relation["type"] + "\n" in text, text
        for side, ref in (
            ("From", relation["from_work_package"]),
            ("To", relation["to_work_package"]),
        ):
            name = ref["name"] or "Unknown"
            if listed:
                name = " ".join(name.split())
            assert f"{label.format(side)}{name} (#{ref['id']})\n" in text, text
        if relation["lag"] is not None:
            unit = "working day" if abs(relation["lag"]) == 1 else "working days"
            lag = f"{relation['lag']} {unit}"
            assert f"{label.format('Lag')}{lag}\n" in text, text
        description = relation["description"]
        if listed and description:
            description = " ".join(description.split())
        if description:
            assert f"{label.format('Description')}{description}\n" in text, text
    rescheduled = data.get("rescheduled")
    if rescheduled is None:
        assert "schedule changed" not in text and "🔁" not in text, text
        return
    assert rescheduled["error"] is None, rescheduled
    # The check reads the successor, which the key sees as it sees the
    # relation: it counts it.
    checked = rescheduled["checked"]
    assert checked, rescheduled
    noun = "work package" if checked == 1 else "work packages"
    assert f"({checked} related {noun} checked)" in text or (
        f"(of {checked} related {noun} checked):" in text
    ), text
    for moved in rescheduled["work_packages"]:
        ref = moved["work_package"]
        changes = ", ".join(
            f"{change['field']} {_schedule_value(change['field'], change['before'])}"
            f" → {_schedule_value(change['field'], change['after'])}"
            for change in moved["changes"]
        )
        assert f"  - #{ref['id']} {ref['name']}: {changes}\n" in text, text
