"""A value with a line break keeps a list's layout (#423). Network-free.

A work package's comment keeps its lines instead, each marked
(``marked_lines``, #59), and a list prints the rest as follows.

A list prints each name, title and description that OpenProject 15-18 let
hold a line break with its lines joined by single spaces
(``presentation.common.one_line``, as list_news's summaries since #419), so
its next line can't start at the margin and read as another entry. So do
the bullet lists inside a write's confirmation: the changes OpenProject made
on its own, a delete's work packages and relations, the rescheduling
report's moved work packages (#423, point 3). Detail texts and the rest of
a confirmation, the allowed-values report among them, print the value as
OpenProject sent it.

Which fields can hold one was read from OpenProject's source at v15.5.1,
v16.6.10, v17.9.10 and v18.0.1: work package subjects, version names and
descriptions, news titles, user, group and placeholder user names, sprint
names (17.3 named the sprints it migrated after versions), attachment
descriptions, relation descriptions, time entry comments, project
descriptions and work package comments. Project names (squished) and
attachment file names (sanitized) can't.

Status, type, priority, role and time-entry activity names are joined too.
Their models check only presence, uniqueness and length (the same four
versions), so they can hold a line break, though only an administrator can
set one, outside the API.
"""

import pytest
from fixtures import hal
from fixtures.hal import collection
from test_rescheduling import _tool_fake

from openproject_mcp.mapping import attachments as attachments_mapping
from openproject_mcp.mapping import news as news_mapping
from openproject_mcp.mapping import versions as versions_mapping
from openproject_mcp.mapping import work_packages as wp_mapping
from openproject_mcp.presentation import render
from openproject_mcp.presentation.common import one_line
from openproject_mcp.results.rescheduling import Rescheduling
from openproject_mcp.results.work_packages import DeletedWorkPackage
from openproject_mcp.services.deletion import Subtree, outcome

# The line breaks str.splitlines() knows besides LF; str.split(), and so
# one_line, splits on each of them too.
OTHER_BREAKS = "\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029"
# LF, CRLF, a lone CR, U+2028, NEL and a tab; test_one_line_joins_lines_with_
# single_spaces takes every other line break.
BROKEN = "First\nSecond\r\nThird\rFourth\u2028Fifth\x85Sixth\tSeventh"
FLAT = "First Second Third Fourth Fifth Sixth Seventh"
NEXT_LINES = ("Second", "Third", "Fourth", "Fifth", "Sixth", "Seventh")


def assert_joined(text: str, *expected: str) -> None:
    """``expected`` (each with FLAT in it) is in ``text``, and no line of
    ``text`` starts with what followed a line break in BROKEN."""
    for line in expected:
        assert line in text, (line, text)
    assert not any(c in text for c in OTHER_BREAKS + "\t"), text
    for line in text.splitlines():
        assert not line.lstrip().startswith(NEXT_LINES), (line, text)


class Fake:
    """An OpenProject client that answers each named call with the response
    given for it, whatever the arguments."""

    def __init__(self, **answers):
        self._answers = answers

    def __getattr__(self, name):
        try:
            answer = self._answers[name]
        except KeyError:
            raise AttributeError(name) from None

        async def call(*args, **kwargs):
            return answer

        return call


@pytest.mark.parametrize(
    ("value", "joined"),
    [
        (BROKEN, FLAT),
        ("  padded  ", "padded"),
        ("two  spaces", "two spaces"),
        (" \n\t ", ""),
        ("", ""),
        ("Title\n", "Title"),
        ("a\n\n\nb", "a b"),
        *((f"a{line_break}b", "a b") for line_break in ("\n", "\r\n", *OTHER_BREAKS)),
    ],
)
def test_one_line_joins_lines_with_single_spaces(value, joined):
    assert one_line(value) == joined


# --- news (presentation/news.py) ---------------------------------------------------


def _news(**changes):
    news = {
        "id": 1,
        "title": "Release",
        "summary": "Summary",
        "createdAt": "2025-12-11T10:30:45.123Z",
        "_links": {
            "self": {"href": "/api/v3/news/1"},
            "project": {"href": "/api/v3/projects/1", "title": "My Project"},
            "author": {"href": "/api/v3/users/2", "title": "Jane Smith"},
        },
    }
    news.update(changes)
    return news


async def _news_list_text(tool_text, news):
    return await tool_text("list_news", Fake(get_news=collection([news])))


async def test_list_news_prints_a_title_on_one_line(tool_text):
    listed = await _news_list_text(tool_text, _news(title=BROKEN))
    assert_joined(listed, f"**{FLAT}** (ID: 1)\n")
    # get_news and the confirmations print it as sent.
    for result in (
        news_mapping.news_entry(_news(title=BROKEN)),
        news_mapping.created_news(_news(title=BROKEN)),
        news_mapping.updated_news(_news(title=BROKEN)),
    ):
        assert f"# {BROKEN}\n\n" in render(result)


async def test_list_news_prints_an_author_name_on_one_line(tool_text):
    links = dict(_news()["_links"])
    links["author"] = {"href": "/api/v3/users/2", "title": BROKEN}
    listed = await _news_list_text(tool_text, _news(_links=links))
    assert_joined(listed, f"   👤 Author: {FLAT} (ID: 2)\n")
    detail = render(news_mapping.news_entry(_news(_links=links)))
    assert f"**Author**: {BROKEN} (ID: 2)\n" in detail


# --- versions (presentation/versions.py) -------------------------------------------


def _version(**changes):
    version = {
        "id": 7,
        "name": "1.0",
        "status": "open",
        "sharing": "none",
        "description": {"format": "plain", "raw": "", "html": ""},
        "_links": {"definingProject": {"href": "/api/v3/projects/98", "title": "Ops"}},
    }
    version.update(changes)
    return version


async def _versions_text(tool_text, version):
    fake = Fake(get_versions=collection([version]))
    return await tool_text("list_versions", fake, project_id=98)


async def test_list_versions_prints_a_name_on_one_line(tool_text):
    listed = await _versions_text(tool_text, _version(name=BROKEN))
    assert_joined(listed, f"**{FLAT}** (ID: 7)\n")
    created = render(versions_mapping.created_version(_version(name=BROKEN)))
    assert f"**Name**: {BROKEN}\n" in created


async def test_list_versions_prints_a_description_on_one_line(tool_text):
    description = {"format": "plain", "raw": BROKEN, "html": ""}
    listed = await _versions_text(tool_text, _version(description=description))
    assert_joined(listed, f"  Description: {FLAT}\n")
    created = render(
        versions_mapping.created_version(_version(description=description))
    )
    assert f"**Description**: {BROKEN}\n" in created


async def test_list_versions_prints_no_line_for_a_blank_description(tool_text):
    description = {"format": "plain", "raw": " \n\t ", "html": ""}
    listed = await _versions_text(tool_text, _version(description=description))
    assert "Description" not in listed


# --- attachments (presentation/attachments.py) -------------------------------------


def _attachment(**changes):
    attachment = {
        "id": 577,
        "fileName": "protocol.md",
        "fileSize": 20801,
        "contentType": "text/plain",
        "description": {"format": "plain", "raw": "Notes"},
        "createdAt": "2026-06-26T12:16:05.168Z",
        "status": "uploaded",
        "_links": {"author": {"href": "/api/v3/users/5", "title": "Ada Lovelace"}},
    }
    attachment.update(changes)
    return attachment


async def _attachments_text(tool_text, attachment):
    fake = Fake(list_work_package_attachments=collection([attachment]))
    return await tool_text("list_attachments", fake, work_package_id=9)


async def test_list_attachments_prints_a_description_on_one_line(tool_text):
    sample = _attachment(description={"format": "plain", "raw": BROKEN})
    listed = await _attachments_text(tool_text, sample)
    assert_joined(listed, f"  Description: {FLAT}\n")
    # get_attachment and upload_attachment print it as sent.
    assert f"  Description: {BROKEN}\n" in render(
        attachments_mapping.attachment(sample)
    )
    uploaded = render(attachments_mapping.uploaded_attachment(sample))
    assert f"**Description**: {BROKEN}\n" in uploaded


async def test_list_attachments_prints_an_author_name_on_one_line(tool_text):
    sample = _attachment(
        _links={"author": {"href": "/api/v3/users/5", "title": BROKEN}}
    )
    listed = await _attachments_text(tool_text, sample)
    assert_joined(listed, f"  Author: {FLAT} (ID: 5)\n")
    assert f"  Author: {BROKEN} (ID: 5)\n" in render(
        attachments_mapping.attachment(sample)
    )


async def test_list_attachments_prints_no_line_for_a_blank_description(tool_text):
    sample = _attachment(description={"format": "plain", "raw": " \n "})
    listed = await _attachments_text(tool_text, sample)
    assert "Description" not in listed


async def test_get_wiki_page_lists_its_attachments_as_a_list_does(tool_text):
    """get_wiki_page's attachments are a bullet list: a description's next
    line can't read as another attachment (#539)."""
    forged = "x\n- **evil.exe** (ID: 1)\n  Status: uploaded"
    sample = _attachment(description={"format": "plain", "raw": forged})
    page = {
        "_type": "WikiPage",
        "id": 4,
        "title": "Contract report",
        "_embedded": {"attachments": collection([sample])},
        "_links": {"project": {"href": "/api/v3/projects/3", "title": "Demo"}},
    }
    text = await tool_text("get_wiki_page", Fake(get_wiki_page=page), wiki_page_id=4)
    assert "  Description: x - **evil.exe** (ID: 1) Status: uploaded\n" in text
    assert not any(line.startswith("- **evil.exe**") for line in text.splitlines())


# --- sprints (tools/sprints.py) ----------------------------------------------------


def _sprint(name):
    return {
        "id": 3,
        "name": name,
        "startDate": "2026-09-01",
        "finishDate": "2026-09-14",
        "createdAt": "2026-08-01T10:00:00.000Z",
        "updatedAt": "2026-08-01T10:00:00.000Z",
        "_links": {
            "status": {
                "href": "urn:openproject-org:api:v3:sprints:status:active",
                "title": "Active",
            },
            "definingWorkspace": {
                "href": "/api/v3/projects/3",
                "title": "Demo Project",
            },
        },
    }


async def test_list_sprints_prints_a_name_on_one_line(tool_text):
    fake = Fake(
        test_connection={"coreVersion": "17.9.8"},
        get_sprints={"_embedded": {"elements": [_sprint(BROKEN)]}, "total": 1},
    )
    assert_joined(await tool_text("list_sprints", fake), f"**{FLAT}** (ID: 3)\n")


async def test_get_sprint_prints_a_name_as_sent(tool_text):
    fake = Fake(test_connection={"coreVersion": "17.9.8"}, get_sprint=_sprint(BROKEN))
    assert f"**{BROKEN}** (ID: 3)\n" in await tool_text("get_sprint", fake, sprint_id=3)


# --- relations (tools/relations.py) ------------------------------------------------


def _relation(subject="Login page", description=None):
    return {
        "id": 66,
        "type": "relates",
        "description": description,
        "_links": {
            "from": {"href": "/api/v3/work_packages/483", "title": subject},
            "to": {"href": "/api/v3/work_packages/484", "title": "Other"},
        },
    }


async def test_list_relations_prints_a_subject_on_one_line(tool_text):
    fake = Fake(list_work_package_relations=collection([_relation(subject=BROKEN)]))
    text = await tool_text("list_work_package_relations", fake, work_package_id=483)
    assert_joined(text, f"  From: {FLAT} (#483)\n")


async def test_list_relations_prints_a_description_on_one_line(tool_text):
    relation = _relation(description=BROKEN)
    fake = Fake(list_work_package_relations=collection([relation]))
    text = await tool_text("list_work_package_relations", fake, work_package_id=483)
    assert_joined(text, f"  Description: {FLAT}\n")


async def test_list_relations_prints_no_line_for_a_blank_description(tool_text):
    fake = Fake(list_work_package_relations=collection([_relation(description=" \n")]))
    text = await tool_text("list_work_package_relations", fake, work_package_id=483)
    assert "Description" not in text


async def test_get_relation_prints_subject_and_description_as_sent(tool_text):
    fake = Fake(get_work_package_relation=_relation(subject=BROKEN, description=BROKEN))
    text = await tool_text("get_work_package_relation", fake, relation_id=66)
    assert f"{BROKEN} (#483)" in text
    assert BROKEN in text.replace(f"{BROKEN} (#483)", "")


# --- memberships, users (tools/memberships.py, tools/users.py) ---------------------


@pytest.mark.parametrize("kind", ["users", "groups", "placeholder_users"])
async def test_list_memberships_prints_a_member_name_on_one_line(kind, tool_text):
    membership = {
        "id": 12,
        "_links": {
            "principal": {"href": f"/api/v3/{kind}/5", "title": BROKEN},
            "project": {"href": "/api/v3/projects/98", "title": "Ops"},
            "roles": [{"href": "/api/v3/roles/3", "title": "Member"}],
        },
    }
    fake = Fake(get_memberships=collection([membership]))
    text = await tool_text("list_memberships", fake)
    assert_joined(text, f"- **{FLAT}** (")


async def test_list_memberships_prints_project_and_role_names_on_one_line(tool_text):
    membership = {
        "id": 12,
        "_links": {
            "principal": {"href": "/api/v3/users/5", "title": "Ada Lovelace"},
            "project": {"href": "/api/v3/projects/98", "title": BROKEN},
            "roles": [
                {"href": "/api/v3/roles/3", "title": BROKEN},
                {"href": "/api/v3/roles/4", "title": "Reader"},
            ],
        },
    }
    fake = Fake(get_memberships=collection([membership]))
    text = await tool_text("list_memberships", fake)
    assert_joined(
        text,
        f"  Project: {FLAT} (ID: 98)\n",
        f"  Roles: {FLAT} (ID: 3), Reader (ID: 4)\n",
    )


async def test_list_users_prints_a_name_on_one_line(tool_text):
    user = {"id": 5, "name": BROKEN, "login": "ada", "email": "ada@example.test"}
    fake = Fake(get_users=collection([user]))
    assert_joined(await tool_text("list_users", fake), f"- **{FLAT}** (ID: 5)\n")


# --- time entries (tools/time_entries.py) ------------------------------------------


def _time_entry(**changes):
    entry = {
        "id": 31,
        "hours": "PT1H",
        "ongoing": False,
        "spentOn": "2026-12-01",
        "comment": {"format": "plain", "raw": "Review"},
        "_links": {
            "project": {"href": "/api/v3/projects/98", "title": "CS Tasks"},
            "workPackage": {"href": "/api/v3/work_packages/483", "title": "Login page"},
            "user": {"href": "/api/v3/users/5", "title": "Ada Lovelace"},
            "activity": {"href": "/api/v3/time_entries/activities/1", "title": "Dev"},
        },
    }
    entry.update(changes)
    return entry


async def test_list_time_entries_prints_a_comment_on_one_line(tool_text):
    entry = _time_entry(comment={"format": "plain", "raw": BROKEN})
    text = await tool_text(
        "list_time_entries", Fake(get_time_entries=collection([entry]))
    )
    assert_joined(text, f"  Comment: {FLAT}\n")


async def test_list_time_entries_prints_no_line_for_a_blank_comment(tool_text):
    entry = _time_entry(comment={"format": "plain", "raw": "\n \n"})
    text = await tool_text(
        "list_time_entries", Fake(get_time_entries=collection([entry]))
    )
    assert "Comment" not in text


@pytest.mark.parametrize(
    ("link", "href", "expected"),
    [
        ("project", "/api/v3/projects/98", f"  Project: {FLAT} (ID: 98)\n"),
        ("workPackage", "/api/v3/work_packages/483", f"  Work Package: #483 {FLAT}\n"),
        ("user", "/api/v3/users/5", f"  User: {FLAT} (ID: 5)\n"),
    ],
)
async def test_list_time_entries_prints_names_on_one_line(
    link, href, expected, tool_text
):
    links = dict(_time_entry()["_links"])
    links[link] = {"href": href, "title": BROKEN}
    entry = _time_entry(_links=links)
    text = await tool_text(
        "list_time_entries", Fake(get_time_entries=collection([entry]))
    )
    assert_joined(text, expected)


# --- projects (presentation/projects.py) --------------------------------------------


def _project(description: str) -> dict:
    return {
        "id": 98,
        "name": "Ops",
        "identifier": "ops",
        "active": True,
        "description": {"format": "markdown", "raw": description},
        "_links": {"parent": {"href": None}},
    }


@pytest.mark.parametrize("tree", [False, True], ids=["flat", "tree"])
async def test_list_projects_prints_a_description_on_one_line(tool_text, tree):
    """In both views."""
    fake = Fake(get_all_projects=collection([_project(BROKEN)]))
    text = await tool_text("list_projects", fake, show_hierarchy=tree)
    assert_joined(text, f"  Description: {FLAT}\n")


async def test_list_projects_cuts_a_description_after_joining_its_lines(tool_text):
    fake = Fake(get_all_projects=collection([_project("word\n\n" * 30)]))
    text = await tool_text("list_projects", fake)
    assert f"  Description: {('word ' * 20)[:100]}...\n" in text


# --- work package lists (presentation/work_packages.py) ----------------------------


def _work_package(**changes):
    """A listed work package as OpenProject 15-18 send it: nothing embedded,
    its type, status and priority linked, titled with their names. The
    links in ``changes`` replace those of the same name."""
    links = changes.pop("_links", {})
    wp = {
        "_type": "WorkPackage",
        "id": 483,
        "subject": "Login page",
        "startDate": None,
        "dueDate": None,
        "percentageDone": None,
        "_links": {
            "type": {"href": "/api/v3/types/1", "title": "Task"},
            "status": {"href": "/api/v3/statuses/1", "title": "New"},
            "priority": {"href": "/api/v3/priorities/8", "title": "Normal"},
            "assignee": {"href": "/api/v3/users/5", "title": "Ada Lovelace"},
            "parent": {"href": None},
            **links,
        },
    }
    wp.update(changes)
    return wp


# Every tool that prints a work package list, with its arguments: all print
# with presentation/work_packages.py, which gives each reference's ID (#277
# area 5; the sprint lists since area 6).
WORK_PACKAGE_LISTS = [
    ("list_work_packages", {}),
    ("search_work_packages", {"query": "login"}),
    ("list_work_package_children", {"work_package_id": 9}),
    ("list_sprint_work_packages", {"sprint_id": 3}),
    ("list_backlog_work_packages", {"project_id": 98}),
]


async def _work_package_list_text(tool_text, tool, arguments, wp, closed=False):
    """``closed``: whether the statuses list says status 1 is closed (#569)."""
    page = collection([wp])
    fake = Fake(
        test_connection={"coreVersion": "17.9.8"},
        get_work_packages=page,
        list_work_package_children=page,
        get_statuses=collection([{"id": 1, "name": "New", "isClosed": closed}]),
    )
    return await tool_text(tool, fake, **arguments)


@pytest.mark.parametrize(("tool", "arguments"), WORK_PACKAGE_LISTS)
async def test_work_package_lists_print_a_subject_on_one_line(
    tool, arguments, tool_text
):
    wp = _work_package(subject=BROKEN)
    text = await _work_package_list_text(tool_text, tool, arguments, wp)
    assert_joined(text, f"#483: {FLAT}\n")


@pytest.mark.parametrize(("tool", "arguments"), WORK_PACKAGE_LISTS)
async def test_work_package_lists_print_an_assignee_on_one_line(
    tool, arguments, tool_text
):
    links = {
        "status": {"href": "/api/v3/statuses/1", "title": "New"},
        "assignee": {"href": "/api/v3/users/5", "title": BROKEN},
    }
    wp = _work_package(_links=links)
    text = await _work_package_list_text(tool_text, tool, arguments, wp)
    assert_joined(text, f"  Assignee: {FLAT} (ID: 5)\n")


@pytest.mark.parametrize(("tool", "arguments"), WORK_PACKAGE_LISTS)
async def test_work_package_lists_print_a_parent_on_one_line(
    tool, arguments, tool_text
):
    """A parent's subject, which these lists print since #277's area 5 (the
    sprint lists since its area 6)."""
    parent = {"href": "/api/v3/work_packages/9", "title": BROKEN}
    wp = _work_package(_links={**_work_package()["_links"], "parent": parent})
    text = await _work_package_list_text(tool_text, tool, arguments, wp)
    assert_joined(text, f"  Parent: #9 {FLAT}\n")


# Status, type and priority as the collection embeds them, and as links (the
# fallback when nothing is embedded).
EMBEDDED_NAMES = {
    "status": {"id": 1, "name": BROKEN, "isClosed": False},
    "type": {"id": 2, "name": BROKEN},
    "priority": {"id": 3, "name": BROKEN},
}
LINKED_NAMES = {
    "status": {"href": "/api/v3/statuses/1", "title": BROKEN},
    "type": {"href": "/api/v3/types/2", "title": BROKEN},
    "priority": {"href": "/api/v3/priorities/3", "title": BROKEN},
}


@pytest.mark.parametrize("source", ["_embedded", "_links"])
@pytest.mark.parametrize(("tool", "arguments"), WORK_PACKAGE_LISTS)
async def test_work_package_lists_print_status_type_and_priority_on_one_line(
    tool, arguments, source, tool_text
):
    if source == "_embedded":
        wp = _work_package(_embedded=EMBEDDED_NAMES)
    else:
        wp = _work_package(_links={**_work_package()["_links"], **LINKED_NAMES})
    text = await _work_package_list_text(tool_text, tool, arguments, wp)

    def named(ref_id: int) -> str:
        return f"{FLAT} (ID: {ref_id})"

    assert_joined(
        text,
        f"### ⚪ #483: Login page\n**Status**: {named(1)}\n",
        f"  Type: {named(2)}\n",
        f"  Priority: {named(3)}\n",
    )


@pytest.mark.parametrize(
    ("links", "closed", "heading", "status"),
    [
        # The emoji is chosen from the joined name; ✅ from the status's
        # setting (#569).
        ({"title": "In\r\nprogress"}, False, "### 🔄 #483", "In progress (ID: 1)"),
        (
            {"title": "Closed\n(duplicate)"},
            True,
            "### ✅ #483",
            "Closed (duplicate) (ID: 1) (CLOSED)",
        ),
    ],
)
async def test_work_package_lists_read_a_joined_status_name(
    links, closed, heading, status, tool_text
):
    status_link = {"href": "/api/v3/statuses/1", **links}
    wp = _work_package(_links={"status": status_link})
    text = await _work_package_list_text(
        tool_text, "list_work_packages", {}, wp, closed=closed
    )
    assert f"{heading}: Login page\n**Status**: {status}\n" in text


# --- statuses, types, priorities, roles, time entry activities ----------------------


# Each as OpenProject 15-18 send it, with its flags (and a status's and a
# priority's position): the recorded statuses, types and priorities.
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
async def test_work_package_attribute_lists_print_a_name_on_one_line(
    tool, answer, flags, tool_text
):
    fake = Fake(**{answer: collection([{"id": 4, "name": BROKEN, **flags}])})
    assert_joined(await tool_text(tool, fake), f"- **{FLAT}** (ID: 4)\n")


async def test_list_roles_prints_a_name_on_one_line(tool_text):
    role = {"id": 3, "name": BROKEN}
    fake = Fake(get_roles=collection([role]), get_role=role)
    assert_joined(
        await tool_text("list_roles", fake), f"- **{FLAT}** (ID: 3, kind: project)\n"
    )
    # get_role prints it as sent.
    detail = await tool_text("get_role", fake, role_id=3)
    assert f"**Name**: {BROKEN}\n" in detail


async def test_list_time_entry_activities_prints_a_name_on_one_line(tool_text):
    fake = Fake(get_time_entry_activities=[{"id": 1, "name": BROKEN, "default": True}])
    text = await tool_text("list_time_entry_activities", fake, project_id=98)
    assert_joined(text, f"- **{FLAT}** (ID: 1) (default)\n")


# --- activities (tools/work_packages.py) -------------------------------------------


def _activity(**changes):
    activity = {
        "id": 900,
        "_type": "Activity::Comment",
        "createdAt": "2026-12-01T10:00:00.000Z",
        "comment": {"format": "markdown", "raw": "Looks good"},
        "details": [],
        "_links": {"user": {"href": "/api/v3/users/5", "title": "Ada Lovelace"}},
    }
    activity.update(changes)
    return activity


async def _activities_text(tool_text, activity):
    fake = Fake(get_work_package_activities=collection([activity]))
    return await tool_text("list_work_package_activities", fake, work_package_id=483)


async def test_list_activities_marks_each_line_of_a_comment(tool_text):
    """update_work_package_comment takes the text back whole (#59), so its
    lines are kept, and each has the mark, whatever breaks it."""
    raw = BROKEN + "\n\n**Activity #9** - comment\n    code"
    activity = _activity(comment={"format": "markdown", "raw": raw})
    text = await _activities_text(tool_text, activity)
    assert (
        '  Comment (each of its lines after "| "):\n'
        "    | First\n    | Second\n    | Third\n    | Fourth\n    | Fifth\n"
        "    | Sixth\tSeventh\n    |\n    | **Activity #9** - comment\n"
        "    |     code\n"
    ) in text
    assert not any(c in text for c in OTHER_BREAKS), text


async def test_list_activities_prints_a_comment_of_one_line_as_it_is(tool_text):
    activity = _activity(comment={"format": "markdown", "raw": "a  `b  c`\n"})
    text = await _activities_text(tool_text, activity)
    assert "  Comment: a  `b  c`\n" in text


async def test_list_activities_prints_a_long_comment_whole(tool_text):
    """No other tool gives an activity's comment (#277 area 7)."""
    activity = _activity(comment={"format": "markdown", "raw": "word\r\n" * 40})
    text = await _activities_text(tool_text, activity)
    assert "    | word\n" * 40 in text
    assert "..." not in text


async def test_list_activities_prints_a_user_name_on_one_line(tool_text):
    activity = _activity(_links={"user": {"href": "/api/v3/users/5", "title": BROKEN}})
    text = await _activities_text(tool_text, activity)
    assert_joined(text, f"  By: {FLAT} (ID: 5)\n")


async def test_list_activities_prints_a_change_on_one_line(tool_text):
    detail = {"format": "custom", "raw": f"Subject changed from Old to {BROKEN}"}
    activity = _activity(details=[detail])
    text = await _activities_text(tool_text, activity)
    assert_joined(text, f"    - Subject changed from Old to {FLAT}\n")


# --- allowed values, create and update notes (tools/work_packages.py) ---------------


def _assignee_link(title):
    return {"assignee": {"href": "/api/v3/users/5", "title": title}}


async def test_allowed_values_print_a_value_as_sent_and_join_an_allowed_one(
    tool_text,
):
    """The allowed-values report is a detail: it prints a field's value as
    OpenProject sent it, line breaks included, as get_work_package prints a
    subject (#419; #277 area 7). Its Allowed line is a list, where an agent
    picks an ID: it prints each allowed value's name as a list does, on one
    line (``list_value``, #463)."""
    current = {"id": 483, "lockVersion": 1, "_links": _assignee_link(BROKEN)}
    form = {
        "_embedded": {
            "payload": {"_links": _assignee_link(BROKEN)},
            "schema": {
                "assignee": {
                    "type": "User",
                    "name": "Assignee",
                    "writable": True,
                    "_embedded": {"allowedValues": [{"id": 5, "name": BROKEN}]},
                }
            },
        }
    }
    fake = Fake(get_work_package=current, get_work_package_form=form)
    text = await tool_text(
        "get_work_package_allowed_values", fake, work_package_id=483, fields="assignee"
    )
    assert f"**Assignee** (`assignee`): {BROKEN} (ID: 5)\n" in text, text
    assert f"  Allowed (1): {FLAT} (ID: 5)\n" in text, text


# A write's confirmation prints the work package's own fields as sent, as
# get_work_package does, and joins the values of the lists inside it: the
# changes OpenProject made on its own (#423; #277 area 8).


def test_a_create_prints_each_value_set_by_openproject_on_one_line():
    wp = hal.answered(
        {"id": 483, "subject": "Login page", "_links": _assignee_link(BROKEN)}
    )
    text = render(
        wp_mapping.created_work_package(wp, {"subject": "Login page"}, rescheduled=None)
    )
    assert_joined(
        text.split("Set by OpenProject")[1], f"  - assignee: {FLAT} (ID: 5)\n"
    )


def test_an_update_prints_each_unrequested_change_on_one_line():
    before = hal.answered(
        {"id": 483, "subject": "Login page", "_links": _assignee_link("Ada")}
    )
    after = hal.answered(
        {"id": 483, "subject": "Login page", "_links": _assignee_link(BROKEN)}
    )
    after["_links"]["assignee"]["href"] = "/api/v3/users/6"
    text = render(
        wp_mapping.updated_work_package(before, after, {}, set(), rescheduled=None)
    )
    side_effects = text.split("Also changed by OpenProject")[1]
    assert_joined(side_effects, f"  - assignee: Ada (ID: 5) → {FLAT} (ID: 6)\n")


# --- delete_work_package's report (presentation/work_packages.py) ----------------


def test_the_deletion_report_lists_each_subject_on_one_line():
    found = Subtree(root=1, descendants=[(2, BROKEN)])
    found.relations = [
        {
            "id": 66,
            "type": "relates",
            "_links": {
                "from": {"href": "/api/v3/work_packages/2", "title": BROKEN},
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
    assert_joined(
        text,
        f"    - #2 {FLAT}\n",
        f"    - #66: #2 {FLAT} relates #9 Outside\n",
    )


# --- the rescheduling report (presentation/rescheduling.py) -----------------------
#
# The report is a bullet list (#423, point 3), in the relation writes (#277
# area 9) and the work-package writes (#277 area 8).


async def test_a_relation_write_reports_a_moved_subject_on_one_line(tool_text):
    """The relation tools' report (#277 area 9) is a bullet list: a moved
    work package's subject reads as one bullet, its lines joined, as in the
    work-package writes' report (#423, point 3)."""

    def move_and_rename(op):
        op.move(7, startDate="2027-01-11", subject=BROKEN)

    text = await tool_text(
        "create_work_package_relation",
        _tool_fake(move_and_rename),
        from_id=7,
        to_id=1,
        type="follows",
    )
    assert_joined(text, f"  - #7 {FLAT}: start_date 2026-12-01 → 2027-01-11\n")


async def test_a_work_package_write_reports_a_moved_subject_on_one_line(tool_text):
    """The work-package writes' report (#277 area 8) is a bullet list too
    (#423, point 3)."""

    def move_and_rename(op):
        op.move(1, startDate="2027-02-01", dueDate="2027-02-05")
        op.move(2, startDate="2027-02-08", subject=BROKEN)

    text = await tool_text(
        "update_work_package",
        _tool_fake(move_and_rename),
        work_package_id=1,
        start_date="2027-02-01",
        due_date="2027-02-05",
    )
    assert_joined(text, f"  - #2 {FLAT}: start_date 2027-01-11 → 2027-02-08\n")
