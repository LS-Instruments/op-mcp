"""The Work Package, User and Activity lines of list_time_entries (#354).
Network-free.

OpenProject's time-entry collections embed no resources (15-18; the recorded
tests/contract/fixtures/*/time_entries_by_*.json), so the tool reads the three
from each entry's links: the link's title is the name, and the ID comes from
its href. The contract tests run the tool on the recorded collections.
"""

import pytest

from openproject_mcp.mapping import UNDISCLOSED
from openproject_mcp.utils.formatting import format_time_entries

WORK_PACKAGE = {"href": "/api/v3/work_packages/37", "title": "Align optics"}
USER = {"href": "/api/v3/users/5", "title": "Ada Lovelace"}
ACTIVITY = {"href": "/api/v3/time_entries/activities/2", "title": "Development"}


class _Client:
    def __init__(self, entries):
        self.entries = entries

    async def get_time_entries(self, filters=None):
        return {"_embedded": {"elements": self.entries}}


def _entry(**links):
    """An entry with ``links``. Every entry has a user (OpenProject 15-18
    validate it, and link it always): Ada Lovelace's unless ``links`` gives
    another."""
    return {
        "_type": "TimeEntry",
        "id": 9,
        "ongoing": False,
        "hours": "PT1H",
        "spentOn": "2026-11-03",
        "comment": {"format": "plain", "raw": "", "html": ""},
        "_links": {"user": USER, **links},
    }


async def _listed(tool_text, entry) -> str:
    return await tool_text("list_time_entries", _Client([entry]))


def _lines(text: str) -> list[str]:
    """The entry's lines after its date."""
    after = text.splitlines()[text.splitlines().index("  Date: 2026-11-03") + 1 :]
    return after[: after.index("")]


@pytest.mark.parametrize(
    "links",
    [
        # 15: the work package link only.
        {"workPackage": WORK_PACKAGE},
        # 16: entity and its deprecated twin.
        {"entity": WORK_PACKAGE, "workPackage": WORK_PACKAGE},
        # 17.5+: the entity link adds displayId (17.0-17.4 send 16's shape).
        {"entity": {**WORK_PACKAGE, "displayId": "37"}, "workPackage": WORK_PACKAGE},
    ],
    ids=["15", "16", "17.5-18"],
)
async def test_the_lines_come_from_the_links(tool_text, links):
    entry = _entry(**links, user=USER, activity=ACTIVITY)
    assert _lines(await _listed(tool_text, entry)) == [
        "  Work Package: #37 Align optics",
        "  User: Ada Lovelace (ID: 5)",
        "  Activity: Development (ID: 2)",
    ]


async def test_the_entity_stands_in_for_a_missing_work_package_link(tool_text):
    # The workPackage link is deprecated on 16+: should it go, the entity
    # names the work package.
    entry = _entry(entity={**WORK_PACKAGE, "displayId": "37"})
    assert _lines(await _listed(tool_text, entry)) == [
        "  Work Package: #37 Align optics",
        "  User: Ada Lovelace (ID: 5)",
    ]


@pytest.mark.parametrize(
    "links",
    [
        {},
        # An entry on no work package: 15 sends a null href, 16+ a null
        # entity href (17.9+ also for a deleted one) and no workPackage link.
        {"workPackage": {"href": None}},
        {"entity": {"href": None}},
        # A meeting: 16's API accepts one as the entity; 17+ accept only work
        # packages (time tracking on meetings is unreleased) but still return
        # entries already logged on a meeting. Not a work package.
        {"entity": {"href": "/api/v3/meetings/4", "title": "Weekly"}},
        # An entity the API key can't see without the workPackage link: it
        # may be a meeting.
        {"entity": {"href": UNDISCLOSED, "title": "Undisclosed"}},
        # A title without an href.
        {"workPackage": {"title": "Align optics"}},
    ],
    ids=[
        "no-links",
        "null-work-package",
        "null-entity",
        "meeting",
        "undisclosed-entity",
        "title-only",
    ],
)
async def test_no_work_package_line_without_a_work_package(tool_text, links):
    text = await _listed(tool_text, _entry(**links))
    assert "Work Package:" not in text
    assert _lines(text) == ["  User: Ada Lovelace (ID: 5)"]


@pytest.mark.parametrize(
    "activity", [{}, {"activity": {"href": None}}], ids=["missing", "null"]
)
async def test_no_line_for_a_missing_or_null_activity(tool_text, activity):
    # The activity is optional: OpenProject sends a null href without one.
    entry = _entry(workPackage=WORK_PACKAGE, **activity)
    assert _lines(await _listed(tool_text, entry)) == [
        "  Work Package: #37 Align optics",
        "  User: Ada Lovelace (ID: 5)",
    ]


async def test_an_undisclosed_work_package(tool_text):
    # 17.6+: a work package the API key can't see is the undisclosed URN, whose
    # title explains that and is not the subject (earlier versions send its
    # href and subject).
    undisclosed = {"href": UNDISCLOSED, "title": "Undisclosed - not visible"}
    entry = _entry(entity=undisclosed, workPackage=undisclosed, user=USER)
    assert _lines(await _listed(tool_text, entry)) == [
        "  Work Package: one you can't see (undisclosed)",
        "  User: Ada Lovelace (ID: 5)",
    ]


async def test_links_without_titles(tool_text):
    entry = _entry(
        workPackage={"href": "/api/v3/work_packages/37"},
        user={"href": "/api/v3/users/5"},
        activity={"href": "/api/v3/time_entries/activities/2", "title": ""},
    )
    assert _lines(await _listed(tool_text, entry)) == [
        "  Work Package: #37",
        "  User: Unknown (ID: 5)",
        "  Activity: Unknown (ID: 2)",
    ]


async def test_the_work_package_is_read_from_the_path_segment(tool_text):
    # An instance served under a path: the ID is the href's last segment, and
    # only the segment before it says what the entity is.
    entry = _entry(
        entity={
            "href": "/work_packages/api/v3/meetings/4",
            "title": "Weekly",
        },
        user={"href": "/op/api/v3/users/5", "title": "Ada Lovelace"},
    )
    assert _lines(await _listed(tool_text, entry)) == ["  User: Ada Lovelace (ID: 5)"]


async def test_an_entity_work_package_under_an_instance_path(tool_text):
    # The href's prefix doesn't matter: only the segment before the ID does.
    entry = _entry(
        entity={"href": "/op/api/v3/work_packages/37", "title": "Align optics"}
    )
    assert _lines(await _listed(tool_text, entry)) == [
        "  Work Package: #37 Align optics",
        "  User: Ada Lovelace (ID: 5)",
    ]


async def test_a_link_whose_href_gives_no_id(tool_text):
    # Only the undisclosed URN means one the API key can't see: any other href
    # that doesn't end in an ID gives the name alone, or no line without one.
    entry = _entry(
        workPackage={"href": "/api/v3/work_packages/PROJ-42", "title": "Align optics"},
        activity={"href": "/api/v3/time_entries/activities/default"},
    )
    text = await _listed(tool_text, entry)
    assert "undisclosed" not in text
    assert _lines(text) == [
        "  Work Package: Align optics",
        "  User: Ada Lovelace (ID: 5)",
    ]


# Every link shape above, as the text before the result models wrote it
# (utils.formatting.format_time_entries): the renderer's is byte-identical
# (#277, ADR 0006 Q7).
SHAPES = {
    "15": {"workPackage": WORK_PACKAGE, "activity": ACTIVITY},
    "16": {"entity": WORK_PACKAGE, "workPackage": WORK_PACKAGE},
    "17.5-18": {"entity": {**WORK_PACKAGE, "displayId": "37"}},
    "no-links": {},
    "null-work-package": {"workPackage": {"href": None}},
    "null-entity": {"entity": {"href": None}, "activity": {"href": None}},
    "meeting": {"entity": {"href": "/api/v3/meetings/4", "title": "Weekly"}},
    "undisclosed-entity": {"entity": {"href": UNDISCLOSED, "title": "Undisclosed"}},
    "undisclosed": {
        "entity": {"href": UNDISCLOSED, "title": "Undisclosed - not visible"},
        "workPackage": {"href": UNDISCLOSED, "title": "Undisclosed - not visible"},
    },
    "title-only": {"workPackage": {"title": "Align optics"}},
    "no-titles": {
        "workPackage": {"href": "/api/v3/work_packages/37"},
        "user": {"href": "/api/v3/users/5"},
        "activity": {"href": "/api/v3/time_entries/activities/2", "title": ""},
    },
    "instance-path": {
        "entity": {"href": "/op/api/v3/work_packages/37", "title": "Align optics"},
        "user": {"href": "/op/api/v3/users/5", "title": "Ada Lovelace"},
    },
    "no-id": {
        "workPackage": {
            "href": "/api/v3/work_packages/PROJ-42",
            "title": "Align optics",
        },
        "activity": {"href": "/api/v3/time_entries/activities/default"},
    },
    # Names with line breaks, each printed on one line (#423); one of
    # whitespace only is no name.
    "line-breaks": {
        "workPackage": {
            "href": "/api/v3/work_packages/37",
            "title": "Align\r\noptics\u2028now",
        },
        "user": {"href": "/api/v3/users/5", "title": " Ada\nLovelace "},
        "activity": {"href": "/api/v3/time_entries/activities/2", "title": "\n \t"},
    },
    "blank-names": {
        "workPackage": {"href": "/api/v3/work_packages/PROJ-42", "title": "\n"},
        "user": {"href": "/api/v3/users/5", "title": "\r\n"},
    },
}


async def test_the_text_is_todays_for_every_link_shape(tool_text):
    entries = [{**_entry(**links), "id": i} for i, links in enumerate(SHAPES.values())]
    text = await tool_text("list_time_entries", _Client(entries))
    assert text == format_time_entries({"_embedded": {"elements": entries}})
