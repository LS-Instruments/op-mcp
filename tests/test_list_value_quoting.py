"""A name that could read as list syntax is JSON-quoted in a list (#463).
Network-free.

The model reads a tool's raw text, not rendered Markdown. A version named
``1.0** (ID: 9) **2.0`` would print ``**1.0** (ID: 9) **2.0** (ID: 7)``, two
versions to the eye. A list prints a name that holds ``**``, a backtick or
``(ID:`` as a JSON string (``presentation.common.list_value``), so its bounds
are plain; every other name prints as it is, and a detail prints the name as
OpenProject sent it. The parity check reads a quoted value back
(tests/parity.py, ``quoted_values``; maintainers' decision D6 on #463).

The lists and their fakes are those of the line-break tests (#423), which
reach every list that prints a name.
"""

import copy
import json

import pytest
from fixtures import hal
from fixtures.hal import collection
from test_allowed_values import CURRENT, FORM, _FormClient
from test_list_line_breaks import (
    WORK_PACKAGE_LISTS,
    Fake,
    _activities_text,
    _activity,
    _assignee_link,
    _attachment,
    _attachments_text,
    _news,
    _news_list_text,
    _relation,
    _sprint,
    _time_entry,
    _version,
    _versions_text,
    _work_package,
    _work_package_list_text,
)
from test_rescheduling import _tool_fake

from openproject_mcp.mapping import news as news_mapping
from openproject_mcp.mapping import versions as versions_mapping
from openproject_mcp.mapping import work_packages as wp_mapping
from openproject_mcp.presentation import render
from openproject_mcp.presentation.common import list_value
from openproject_mcp.results.rescheduling import Rescheduling
from openproject_mcp.results.work_packages import DeletedWorkPackage
from openproject_mcp.services.deletion import Subtree, outcome

# Every trigger at once, with a quote, which JSON escapes: the quoted text is
# not the value with quotes around it.
RISKY = 'Say "hi" ** (ID: 9) `x`'
QUOTED = '"Say \\"hi\\" ** (ID: 9) `x`"'


@pytest.mark.parametrize(
    ("value", "printed"),
    [
        ("1.0** (ID: 9) **2.0", '"1.0** (ID: 9) **2.0"'),
        ("Use `make`", '"Use `make`"'),
        ("Bench (ID: 4)", '"Bench (ID: 4)"'),
        (RISKY, QUOTED),
        # Joined first, then quoted: the quote holds one line.
        ("1.0**\n(ID:\t9)", '"1.0** (ID: 9)"'),
        # Not JSON's \u escapes: a name prints in its own letters.
        ("Größe **neu**", '"Größe **neu**"'),
        # Nothing that reads as list syntax: as it is, on one line.
        ("Release 1.0", "Release 1.0"),
        ("my_project *draft* (id 4) #9", "my_project *draft* (id 4) #9"),
        ('Say "hi"', 'Say "hi"'),
        ("Two\nlines", "Two lines"),
        ("", ""),
    ],
)
def test_list_value_quotes_only_what_reads_as_list_syntax(value, printed):
    assert list_value(value) == printed
    if printed.startswith('"'):
        assert json.loads(printed) == " ".join(value.split())


# --- the lists the issue names: versions, news, projects, work packages -------------


async def test_list_versions_quotes_a_name(tool_text):
    """The issue's example: one entry, not two."""
    name = "1.0** (ID: 9) **2.0"
    listed = await _versions_text(tool_text, _version(name=name))
    assert '**"1.0** (ID: 9) **2.0"** (ID: 7)\n' in listed
    # The version's own create confirmation prints it as sent.
    created = render(versions_mapping.created_version(_version(name=name)))
    assert f"**Name**: {name}\n" in created


async def test_list_versions_quotes_a_project_name(tool_text):
    links = {"definingProject": {"href": "/api/v3/projects/98", "title": RISKY}}
    listed = await _versions_text(tool_text, _version(_links=links))
    assert f"  Project: {QUOTED} (ID: 98)\n" in listed


async def test_list_versions_prints_a_plain_name_as_it_is(tool_text):
    listed = await _versions_text(tool_text, _version(name='1.0 "final" *rc*'))
    assert '**1.0 "final" *rc*** (ID: 7)\n' in listed


async def test_list_news_quotes_a_title_an_author_and_a_project(tool_text):
    links = {
        "self": {"href": "/api/v3/news/1"},
        "project": {"href": "/api/v3/projects/1", "title": RISKY},
        "author": {"href": "/api/v3/users/2", "title": RISKY},
    }
    news = _news(title=RISKY, _links=links)
    listed = await _news_list_text(tool_text, news)
    assert f"**{QUOTED}** (ID: 1)\n" in listed
    assert f"   📁 Project: {QUOTED} (ID: 1)\n" in listed
    assert f"   👤 Author: {QUOTED} (ID: 2)\n" in listed
    # get_news prints them as sent.
    detail = render(news_mapping.news_entry(news))
    assert f"# {RISKY}\n\n" in detail
    assert f"**Author**: {RISKY} (ID: 2)\n" in detail


async def test_list_news_prints_a_plain_title_as_it_is(tool_text):
    listed = await _news_list_text(tool_text, _news(title="Release *1.0*"))
    assert "**Release *1.0*** (ID: 1)\n" in listed


def _project(name="Ops", parent=None):
    return {
        "id": 98,
        "name": name,
        "identifier": "ops",
        "active": True,
        "description": {"format": "markdown", "raw": ""},
        "_links": {"parent": parent or {"href": None}},
    }


@pytest.mark.parametrize("tree", [False, True], ids=["flat", "tree"])
async def test_list_projects_quotes_a_name_and_a_parent(tool_text, tree):
    """In both views."""
    parent = {"href": "/api/v3/projects/7", "title": RISKY}
    fake = Fake(get_all_projects=collection([_project(RISKY, parent)]))
    text = await tool_text("list_projects", fake, show_hierarchy=tree)
    assert f"- **{QUOTED}** (ID: 98, identifier: ops, kind: project)\n" in text
    assert f"  Parent: {QUOTED} (ID: 7" in text


async def test_list_projects_prints_a_plain_name_as_it_is(tool_text):
    fake = Fake(get_all_projects=collection([_project("Ops *beta*")]))
    text = await tool_text("list_projects", fake)
    assert "- **Ops *beta*** (ID: 98, identifier: ops, kind: project)\n" in text


@pytest.mark.parametrize(("tool", "arguments"), WORK_PACKAGE_LISTS)
async def test_work_package_lists_quote_a_subject_and_names(tool, arguments, tool_text):
    links = {
        "type": {"href": "/api/v3/types/2", "title": RISKY},
        "status": {"href": "/api/v3/statuses/1", "title": RISKY},
        "priority": {"href": "/api/v3/priorities/3", "title": RISKY},
        "assignee": {"href": "/api/v3/users/5", "title": RISKY},
        "parent": {"href": "/api/v3/work_packages/9", "title": RISKY},
    }
    wp = _work_package(subject=RISKY, _links=links)
    text = await _work_package_list_text(tool_text, tool, arguments, wp)
    for line in (
        f"#483: {QUOTED}\n",
        f"**Status**: {QUOTED} (ID: 1)\n",
        f"  Type: {QUOTED} (ID: 2)\n",
        f"  Priority: {QUOTED} (ID: 3)\n",
        f"  Assignee: {QUOTED} (ID: 5)\n",
        f"  Parent: #9 {QUOTED}\n",
    ):
        assert line in text, (line, text)


async def test_work_package_lists_read_the_status_name_not_its_quotes(tool_text):
    """The emoji comes from the name itself, "(CLOSED)" from the status's
    setting (#569)."""
    status = {"href": "/api/v3/statuses/1", "title": "Closed `dup`"}
    wp = _work_package(_links={"status": status})
    text = await _work_package_list_text(
        tool_text, "list_work_packages", {}, wp, closed=True
    )
    assert '### ✅ #483: Login page\n**Status**: "Closed `dup`" (ID: 1) (CLOSED)\n' in (
        text
    )


async def test_work_package_lists_print_a_plain_subject_as_it_is(tool_text):
    wp = _work_package(subject="Fix *the* login (#12)")
    text = await _work_package_list_text(tool_text, "list_work_packages", {}, wp)
    assert "#483: Fix *the* login (#12)\n" in text


async def test_get_work_package_prints_names_as_sent(tool_text):
    links = {**_work_package()["_links"], **_assignee_link(RISKY)}
    wp = hal.answered({**_work_package(subject=RISKY), "_links": links})
    fake = Fake(get_work_package=wp)
    text = await tool_text("get_work_package", fake, work_package_id=483)
    assert f"**Subject**: {RISKY}\n" in text
    assert f"**Assignee**: {RISKY} (ID: 5)\n" in text


# --- the other lists ------------------------------------------------------------------


async def test_list_attachments_quotes_an_author(tool_text):
    sample = _attachment(_links={"author": {"href": "/api/v3/users/5", "title": RISKY}})
    listed = await _attachments_text(tool_text, sample)
    assert f"  Author: {QUOTED} (ID: 5)\n" in listed


async def test_list_sprints_quotes_a_name_and_a_project(tool_text):
    sprint = _sprint(RISKY)
    sprint["_links"]["definingWorkspace"]["title"] = RISKY
    fake = Fake(
        test_connection={"coreVersion": "17.9.8"},
        get_sprints={"_embedded": {"elements": [sprint]}, "total": 1},
        get_sprint=sprint,
    )
    text = await tool_text("list_sprints", fake)
    assert f"**{QUOTED}** (ID: 3)\n" in text
    assert f"  Project: {QUOTED} (ID: 3)\n" in text
    detail = await tool_text("get_sprint", fake, sprint_id=3)
    assert f"**{RISKY}** (ID: 3)\n" in detail
    assert f"  Project: {RISKY} (ID: 3)\n" in detail


async def test_list_relations_quotes_a_subject(tool_text):
    fake = Fake(list_work_package_relations=collection([_relation(subject=RISKY)]))
    text = await tool_text("list_work_package_relations", fake, work_package_id=483)
    assert f"  From: {QUOTED} (#483)\n" in text


async def test_list_memberships_quotes_member_project_and_role_names(tool_text):
    membership = {
        "id": 12,
        "_links": {
            "principal": {"href": "/api/v3/users/5", "title": RISKY},
            "project": {"href": "/api/v3/projects/98", "title": RISKY},
            "roles": [
                {"href": "/api/v3/roles/3", "title": RISKY},
                {"href": "/api/v3/roles/4", "title": "Reader"},
            ],
        },
    }
    text = await tool_text(
        "list_memberships", Fake(get_memberships=collection([membership]))
    )
    assert f"- **{QUOTED}** (member ID: 5" in text
    assert f"  Project: {QUOTED} (ID: 98)\n" in text
    assert f"  Roles: {QUOTED} (ID: 3), Reader (ID: 4)\n" in text


async def test_list_users_quotes_a_name(tool_text):
    user = {"id": 5, "name": RISKY, "login": "ada", "email": "ada@example.test"}
    text = await tool_text("list_users", Fake(get_users=collection([user])))
    assert f"- **{QUOTED}** (ID: 5)\n" in text


async def test_list_roles_quotes_a_name(tool_text):
    role = {"id": 3, "name": RISKY}
    fake = Fake(get_roles=collection([role]), get_role=role)
    text = await tool_text("list_roles", fake)
    assert f"- **{QUOTED}** (ID: 3, kind: project)\n" in text


@pytest.mark.parametrize(
    ("tool", "answer", "flags"),
    [
        (
            "list_statuses",
            "get_statuses",
            {"position": 4, "isDefault": False, "isClosed": False},
        ),
        ("list_types", "get_types", {"isDefault": False, "isMilestone": False}),
        (
            "list_priorities",
            "get_priorities",
            {"position": 4, "isDefault": False, "isActive": True},
        ),
    ],
)
async def test_work_package_attribute_lists_quote_a_name(
    tool, answer, flags, tool_text
):
    fake = Fake(**{answer: collection([{"id": 4, "name": RISKY, **flags}])})
    assert f"- **{QUOTED}** (ID: 4)\n" in await tool_text(tool, fake)


async def test_list_time_entry_activities_quotes_a_name(tool_text):
    fake = Fake(get_time_entry_activities=[{"id": 1, "name": RISKY, "default": True}])
    text = await tool_text("list_time_entry_activities", fake, project_id=98)
    assert f"- **{QUOTED}** (ID: 1) (default)\n" in text


async def test_list_time_entries_quotes_names(tool_text):
    links = {
        "project": {"href": "/api/v3/projects/98", "title": RISKY},
        "workPackage": {"href": "/api/v3/work_packages/483", "title": RISKY},
        "user": {"href": "/api/v3/users/5", "title": RISKY},
        "activity": {"href": "/api/v3/time_entries/activities/1", "title": RISKY},
    }
    entry = _time_entry(_links=links, comment={"format": "plain", "raw": RISKY})
    text = await tool_text(
        "list_time_entries", Fake(get_time_entries=collection([entry]))
    )
    assert f"  Project: {QUOTED} (ID: 98)\n" in text
    assert f"  Work Package: #483 {QUOTED}\n" in text
    assert f"  User: {QUOTED} (ID: 5)\n" in text
    assert f"  Activity: {QUOTED} (ID: 1)\n" in text
    # A comment is free text on its own line: not a list value.
    assert f"  Comment: {RISKY}\n" in text


async def test_list_activities_quotes_a_user_but_not_a_comment(tool_text):
    activity = _activity(
        comment={"format": "markdown", "raw": RISKY},
        _links={"user": {"href": "/api/v3/users/5", "title": RISKY}},
    )
    text = await _activities_text(tool_text, activity)
    assert f"  By: {QUOTED} (ID: 5)\n" in text
    assert f"  Comment: {RISKY}\n" in text


async def test_a_description_is_not_a_list_value(tool_text):
    """Free text on its own labelled line prints as it is."""
    description = {"format": "plain", "raw": RISKY, "html": ""}
    listed = await _versions_text(tool_text, _version(description=description))
    assert f"  Description: {RISKY}\n" in listed


# --- the bullet lists inside a confirmation ---------------------------------------


def test_an_update_quotes_a_reference_in_its_changes():
    before = hal.answered(
        {"id": 483, "subject": "Login page", "_links": _assignee_link("Ada")}
    )
    after = hal.answered(
        {"id": 483, "subject": "Login page", "_links": _assignee_link(RISKY)}
    )
    after["_links"]["assignee"]["href"] = "/api/v3/users/6"
    text = render(
        wp_mapping.updated_work_package(before, after, {}, set(), rescheduled=None)
    )
    side_effects = text.split("Also changed by OpenProject")[1]
    assert f"  - assignee: Ada (ID: 5) → {QUOTED} (ID: 6)\n" in side_effects
    # The work package's own fields print as sent.
    assert f"**Assignee**: {RISKY} (ID: 6)\n" in text


def test_the_deletion_report_quotes_a_subject():
    found = Subtree(root=1, descendants=[(2, RISKY)])
    found.relations = [
        {
            "id": 66,
            "type": "relates",
            "_links": {
                "from": {"href": "/api/v3/work_packages/2", "title": RISKY},
                "to": {"href": "/api/v3/work_packages/9", "title": "Outside"},
            },
        }
    ]
    text = render(
        DeletedWorkPackage(
            id=1,
            deleted=outcome(found),
            rescheduled=Rescheduling(
                work_packages=[], checked=0, complete=True, error=None
            ),
        )
    )
    assert f"    - #2 {QUOTED}\n" in text
    assert f"    - #66: #2 {QUOTED} relates #9 Outside\n" in text


async def test_the_rescheduling_report_quotes_a_subject(tool_text):
    def move_and_rename(op):
        op.move(7, startDate="2027-01-11", subject=RISKY)

    text = await tool_text(
        "create_work_package_relation",
        _tool_fake(move_and_rename),
        from_id=7,
        to_id=1,
        type="follows",
    )
    assert f"  - #7 {QUOTED}: start_date 2026-12-01 → 2027-01-11\n" in text


# --- the allowed values: where an agent picks an ID -------------------------------


class _VersionForm(_FormClient):
    """A work package in version 8, named ``RISKY``, and an edit form that
    proposes version 9 and accepts two versions, the first named like two
    entries."""

    NAME = "Beta (ID: 9), Gamma"

    def __init__(self):
        form = copy.deepcopy(FORM)
        version = {"href": "/api/v3/versions/9", "title": self.NAME}
        form["_embedded"]["payload"]["_links"]["version"] = version
        form["_embedded"]["schema"]["version"]["_links"]["allowedValues"] = [
            version,
            {"href": "/api/v3/versions/10", "title": "Delta"},
        ]
        super().__init__(form)
        self.current = copy.deepcopy(CURRENT)
        self.current["_links"]["version"] = {
            "href": "/api/v3/versions/8",
            "title": RISKY,
        }

    async def get_work_package(self, wp_id):
        return self.current

    async def get_work_package_form(self, wp_id, changes, current=None):
        return self.form


async def test_allowed_values_quote_a_name_but_not_the_field_values(tool_text):
    text = await tool_text(
        "get_work_package_allowed_values",
        _VersionForm(),
        work_package_id=5253,
        fields="version",
    )
    # One allowed value, not two.
    assert '  Allowed (2): "Beta (ID: 9), Gamma" (ID: 9), Delta (ID: 10)\n' in text
    # The field's current and proposed values print as sent: a detail.
    assert (
        f"**Version** (`version`): {RISKY} (ID: 8) → **Beta (ID: 9), Gamma (ID: 9)**"
        in text
    )
