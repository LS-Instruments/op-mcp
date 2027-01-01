"""The README and the site name what the tools do, for the people who use them.

A new tool reaches docs/tools.md, the skill and the release notes on its own
path; the texts a Claude Desktop user reads were forgotten in 2.2.0. So every
tool is either in USER_TEXTS, with the words that the README and the site use
for it, or in LEFT_OUT, with the reason. The skill has the same check
(tests/test_skill.py, #601).

Site text for a tool no release has yet goes between ``{{#with <tool>}}`` and
``{{/with}}`` in landing/, so it can be written with the tool; for another
feature, ``{{#with X.Y.Z}}`` names its release (scripts/build_site.py).
"""

import asyncio
import dataclasses
import html
import re

import pytest
from test_build_site import ROOT, site
from tool_names import registered_tools

# (the README's words, the site's words, the tools they tell of). Both are
# looked up without regard to case or line breaks.
USER_TEXTS: tuple[tuple[str, str, frozenset[str]], ...] = (
    (
        "phases, tasks, milestones and dependencies",
        "phases, tasks, milestones and dependencies",
        frozenset(
            {"create_project", "create_work_package", "create_work_package_relation"}
        ),
    ),
    (
        "create, copy, change, archive, bring back or delete them",
        "create, copy, change, archive, bring back or delete them",
        frozenset({"copy_project", "update_project", "delete_project"}),
    ),
    (
        "archive a finished project (only an administrator can bring one back)",
        "archive a finished project (only an administrator can bring one back)",
        frozenset({"archive_project", "unarchive_project"}),
    ),
    (
        "see their file storages",
        "see their file storages",
        frozenset({"list_project_storages"}),
    ),
    (
        "see which files in SharePoint, OneDrive or Nextcloud are linked to a "
        "work package",
        "see which files in SharePoint, OneDrive or Nextcloud are linked to a "
        "work package",
        frozenset({"list_work_package_file_links"}),
    ),
    (
        "what was spent on each budget",
        "what was spent on each budget",
        frozenset({"list_budgets"}),
    ),
    (
        "re-parent work, change dependencies",
        "re-parent work, change dependencies",
        frozenset(
            {
                "update_work_package",
                "update_work_package_relation",
                "delete_work_package_relation",
            }
        ),
    ),
    (
        "see who watches a work package, and add or remove watchers",
        "see who watches a work package, and add or remove watchers",
        frozenset(
            {
                "list_work_package_watchers",
                "add_work_package_watcher",
                "remove_work_package_watcher",
            }
        ),
    ),
    (
        "see which custom fields a type of work has in a project",
        "see which custom fields a type of work has in a project",
        frozenset({"list_custom_fields"}),
    ),
    (
        "the views your team saved in OpenProject",
        "the views your team saved in OpenProject",
        frozenset({"list_queries", "run_query"}),
    ),
    (
        "see what is new for you",
        "see what is new for you",
        frozenset({"list_notifications", "mark_notifications_read"}),
    ),
    (
        "correct a comment already posted",
        "correct a comment already posted",
        frozenset({"update_work_package_comment"}),
    ),
    (
        "delete them, edit comments, find what can be linked",
        "delete them, edit comments, find what can be linked",
        frozenset({"delete_work_package"}),
    ),
    (
        "work-package filters by dates, priority, parent and % complete",
        "work-package filters by dates, overdue, priority, parent or % complete, and sorting",
        frozenset({"list_work_packages", "search_work_packages"}),
    ),
    (
        "log, correct and list time entries",
        "log, correct and list time entries",
        frozenset(
            {
                "create_time_entry",
                "update_time_entry",
                "delete_time_entry",
                "list_time_entries",
            }
        ),
    ),
    (
        "add and remove members, change their roles",
        "add and remove members, change their roles",
        frozenset(
            {
                "create_membership",
                "get_membership",
                "list_memberships",
                "update_membership",
                "delete_membership",
            }
        ),
    ),
    (
        "**versions** | create, change and delete them",
        "versions create, change and delete them",
        frozenset(
            {
                "create_version",
                "get_version",
                "list_versions",
                "update_version",
                "delete_version",
            }
        ),
    ),
    (
        "write, change and delete news",
        "write, change and delete news",
        frozenset(
            {
                "create_news",
                "get_news",
                "list_news",
                "update_news",
                "delete_news",
            }
        ),
    ),
    (
        "upload, download and delete attachments, also on wiki pages",
        "upload, download and delete attachments, also on wiki pages",
        frozenset(
            {
                "upload_attachment",
                "download_attachment",
                "get_attachment",
                "list_attachments",
                "delete_attachment",
                "get_wiki_page",
            }
        ),
    ),
    (
        "see which meetings are coming up, what is on the agenda, and what was decided",
        "see which meetings are coming up, what is on the agenda, and what was decided",
        frozenset({"list_meetings", "get_meeting"}),
    ),
    (
        "create a meeting, fill its agenda and record the decisions",
        "creates the meeting, fills its agenda and records what you decide",
        frozenset(
            {
                "create_meeting",
                "update_meeting",
                "add_meeting_section",
                "add_meeting_agenda_item",
                "update_meeting_agenda_item",
                "add_meeting_outcome",
            }
        ),
    ),
    (
        "sprints and backlog",
        "sprints and backlog",
        frozenset(
            {
                "get_sprint",
                "list_sprints",
                "list_sprint_work_packages",
                "list_backlog_work_packages",
            }
        ),
    ),
)

# Tools that the two texts needn't name, each with the reason in one line.
LEFT_OUT = {
    "add_work_package_comment": "OpenProject's own server does it too",
    "check_permissions": "a check of the set-up, not a use",
    "delete_meeting": "the partner of creating a meeting",
    "delete_meeting_agenda_item": "a step of filling an agenda",
    "delete_meeting_section": "a step of filling an agenda",
    "get_project": "a plain read that every use includes",
    "get_role": "a plain read, a step of managing memberships",
    "get_user": "a plain read, a step of assigning work",
    "get_work_package": "a plain read that every use includes",
    "get_work_package_allowed_values": "a step of creating or changing work packages",
    "get_work_package_relation": "a plain read, a step of changing dependencies",
    "list_available_watchers": "a step of adding a watcher",
    "list_categories": "a plain read, a step of creating work packages",
    "list_priorities": "a plain read, a step of creating work packages",
    "list_projects": "a plain read that every use includes",
    "list_relation_candidates": "a step of creating dependencies",
    "list_roles": "a plain read, a step of managing memberships",
    "list_statuses": "a plain read, a step of changing work packages",
    "list_time_entry_activities": "a plain read, a step of logging time",
    "list_types": "a plain read, a step of creating work packages",
    "list_users": "a plain read, a step of assigning work",
    "list_work_package_activities": "OpenProject's own server lists comments too",
    "list_work_package_children": "a plain read, a step of restructuring",
    "list_work_package_relations": "a plain read, a step of changing dependencies",
    "test_connection": "a check of the set-up, not a use",
}

HELP = (
    "say in the README (What Claude can do, or the comparison) and in "
    "landing/index.html what a user can now do, and add the words to "
    "USER_TEXTS in tests/test_user_texts.py; or add the tool to LEFT_OUT "
    "there with the reason (/add-tool, The users' part)"
)


def _flat(text: str) -> str:
    return " ".join(text.split()).lower()


@pytest.fixture(scope="module")
def tools() -> set[str]:
    return set(asyncio.run(registered_tools()).params)


@pytest.fixture(scope="module")
def readme() -> str:
    """The two README sections that tell users what op-mcp does."""
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    return _flat(
        " ".join(
            text.split(f"\n## {title}\n", 1)[1].split("\n## ", 1)[0]
            for title in (
                "What Claude can do",
                "Why op-mcp, when OpenProject has its own MCP server?",
            )
        )
    )


@pytest.fixture(scope="module")
def page(tmp_path_factory) -> str:
    """The built page's text, with the working tree's tools."""
    out = tmp_path_factory.mktemp("user-texts")
    site.build(out, site.read_facts(site.tree_reader()))
    text = (out / "index.html").read_text(encoding="utf-8")
    text = re.sub(r"<(script|style)\b.*?</\1>|<!--.*?-->", " ", text, flags=re.DOTALL)
    return _flat(html.unescape(re.sub(r"<[^>]+>", " ", text)))


def test_every_tool_is_told_to_users_or_left_out_with_a_reason(tools):
    """A new tool fails here until someone decides what users are told."""
    told = [tool for _, _, group in USER_TEXTS for tool in group]
    assert len(told) == len(set(told)), "a tool is in USER_TEXTS twice"
    undecided = sorted(tools - set(told) - set(LEFT_OUT))
    assert undecided == [], f"users aren't told of {undecided}: {HELP}"
    assert sorted(set(told) & set(LEFT_OUT)) == [], "both told and left out"
    assert sorted((set(told) | set(LEFT_OUT)) - tools) == [], "no such tool"
    assert all(why.strip() and "\n" not in why for why in LEFT_OUT.values())


@pytest.mark.parametrize("words", [group[0] for group in USER_TEXTS])
def test_the_readme_tells_it(readme, words):
    assert _flat(words) in readme, f"the README doesn't say {words!r}: {HELP}"


@pytest.mark.parametrize("words", [group[1] for group in USER_TEXTS])
def test_the_site_tells_it(page, words):
    assert _flat(words) in page, f"the site doesn't say {words!r}: {HELP}"


def test_the_sites_marks_name_real_tools(tools):
    """A misspelt tool would hide its text for good."""
    marked = {
        match[1]
        for path in site.TEMPLATE.rglob("*")
        if path.is_file() and path.suffix in site.FILLED
        for match in site.WITH.finditer(path.read_text(encoding="utf-8"))
    }
    assert sorted(m for m in marked - tools if not m[0].isdigit()) == []


def test_text_about_an_unreleased_tool_stays_off_the_page():
    facts = site.read_facts(site.tree_reader())
    before = dataclasses.replace(facts, tools=facts.tools - {"list_budgets"})
    text = "Report{{#with list_budgets}}, with\nbudgets{{/with}}."
    assert site.only_released(text, before) == "Report."
    assert site.only_released(text, facts) == "Report, with\nbudgets."


@pytest.mark.parametrize(
    ("version", "shown"),
    [("2.9.9", False), ("2.10.0", True), ("2.10.1", True), ("3.0.0", True)],
)
def test_text_about_a_later_release_stays_off_the_page(version, shown):
    facts = dataclasses.replace(site.read_facts(site.tree_reader()), version=version)
    text = "Report{{#with 2.10.0}} faster{{/with}}."
    expected = "Report faster." if shown else "Report."
    assert site.only_released(text, facts) == expected


def test_a_malformed_mark_fails_the_build(tmp_path):
    template = tmp_path / "landing"
    template.mkdir()
    (template / "index.html").write_text(
        "{{#with list_budgets}}no end", encoding="utf-8"
    )
    facts = site.read_facts(site.tree_reader())
    with pytest.raises(ValueError, match="malformed"):
        site.build(tmp_path / "out", facts, template)
