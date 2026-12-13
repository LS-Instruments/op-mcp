"""The work-package writes as result models (#277, area 8):
create_work_package, update_work_package, delete_work_package and
add_work_package_comment. Network-free.

- The text carries every fact the result publishes (ADR 0006, the area's
  parity text pull request): the tests below spell it out, for what the
  parity check can't see (a line's wording and place, a hidden reference's
  wording, a descendant left unchecked) and the recorded responses of
  OpenProject 15-18 in tests/contract/test_contract.py. The rescheduling
  report is given in full, as the relation writes give it
  (presentation/rescheduling.py).
- The structured content: the written work package as get_work_package
  publishes it, flat, with what the write did beside it (#277, Q23 (a)): the
  custom fields the call set, what OpenProject set or changed on its own
  (typed as #277 Q3 (b) decided), what it rescheduled, the notices; a
  delete's report; the comment as an activity.
- The strict reads (#277, Q6 (a)): an answer op-mcp can't read after
  OpenProject applied the write is an Internal error that says the write
  happened.
"""

import copy
from datetime import date

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal
from result_samples import COMMENT, CREATED_WORK_PACKAGE, UPDATED_WORK_PACKAGE
from test_deletion import tree
from test_rescheduling import _rel, _wp

from openproject_mcp import compat
from openproject_mcp.mapping import work_packages as wp_mapping
from openproject_mcp.presentation import render
from openproject_mcp.results import Notice, Ref
from openproject_mcp.results.rescheduling import RescheduledWorkPackage, Rescheduling
from openproject_mcp.results.work_packages import (
    CustomFieldValue,
    DeletedWorkPackage,
    FieldChange,
)
from openproject_mcp.services import deletion, rescheduling

NOTHING_MOVED = Rescheduling(work_packages=[], checked=0, complete=True, error=None)
SINCE = ".".join(map(str, compat.INTERNAL_COMMENTS))

# --- the text is today's ---------------------------------------------------------

# A written work package in full: every line the confirmation prints.
WRITTEN = hal.answered(
    {
        "id": 101,
        "subject": "Calibrate laser module",
        "startDate": "2026-11-02",
        "dueDate": "2026-11-20",
        "percentageDone": 40,
        "description": {"format": "markdown", "raw": "Align\nthe optics"},
        "customField4": "abc",
        "customField5": {"format": "markdown", "raw": "x" * 250},
        "customField6": True,
        "customField7": 12.5,
        "_embedded": {
            "type": {"id": 1, "name": "Task"},
            "status": {"id": 7, "name": "In progress", "isClosed": False},
            "priority": {"id": 9, "name": "High"},
            "project": {"id": 98, "name": "CS Tasks", "identifier": "tasks"},
        },
        "_links": {
            "assignee": {"href": "/api/v3/users/3", "title": "Ada Lovelace"},
            "responsible": {"href": "/api/v3/users/4", "title": "Grace Hopper"},
            "category": {"href": "/api/v3/categories/2"},
            "parent": {"href": "/api/v3/work_packages/50", "title": "Optics"},
            "version": {"href": "/api/v3/versions/181", "title": "Release 2"},
            "targetVersions": [
                {"href": "/api/v3/versions/181", "title": "Release 2"},
                {"href": "/api/v3/versions/182"},
            ],
            "customField8": {"href": "/api/v3/custom_options/12", "title": "Red"},
            "customField9": [
                {"href": "/api/v3/users/3", "title": "Ada"},
                {"href": "/api/v3/users/5"},
            ],
            "customField10": {"href": None},
        },
    }
)
MILESTONE = hal.answered(
    {
        "id": 102,
        "subject": "Beta",
        "date": "2026-12-21",
        "_embedded": {"type": {"id": 2, "name": "Milestone", "isMilestone": True}},
    }
)
BARE = hal.answered({"id": 103, "subject": "Bare", "percentageDone": None})
CUSTOM_FIELDS = {
    "customField4": "abc",
    "customField5": {"raw": "x" * 250},
    "customField6": True,
    "customField7": 12.5,
    "customField8": {"href": "/api/v3/custom_options/12"},
    "customField9": [{"href": "/api/v3/users/3"}],
    "customField10": {"href": None},
    "customField11": "kept nowhere",
}

CREATES = {
    "subject alone": (WRITTEN, {"project": 98, "subject": "S", "type": 1}),
    "every field set": (
        WRITTEN,
        {
            "project": 98,
            "subject": "S",
            "type": 1,
            "description": "Align",
            "assignee_id": 3,
            "version_id": 181,
            "startDate": "2026-11-02",
            "dueDate": "2026-11-20",
            "parent_id": 50,
            **CUSTOM_FIELDS,
        },
    ),
    "a child takes its parent's dates": (
        WRITTEN,
        {"project": 98, "subject": "S", "type": 1, "parent_id": 50},
    ),
    "a milestone keeps one date": (
        MILESTONE,
        {"startDate": "2026-12-14", "dueDate": "2026-12-21", "parent_id": 50},
    ),
    "a milestone without dates": (MILESTONE, {"project": 98}),
    "fields OpenProject didn't store": (
        BARE,
        {"assignee_id": 3, "version_id": 9, "startDate": "2026-01-02"},
    ),
}


# Every line of a work package as a write confirms it: get_work_package's
# fields below the write's heading (#277 area 8).
WRITTEN_LINES = (
    "**Subject**: Calibrate laser module\n\n"
    "**Type**: Task (ID: 1)\n"
    "**Status**: In progress (ID: 7)\n"
    "**Priority**: High (ID: 9)\n"
    "**Project**: CS Tasks (ID: 98, identifier: tasks)\n"
    "**Assignee**: Ada Lovelace (ID: 3)\n"
    "**Parent**: #50 Optics\n"
    "**Version**: Release 2 (ID: 181)\n"
    "**Version**: Unknown (ID: 182)\n"
    "**Category**: Unknown (ID: 2)\n"
    "**Start Date**: 2026-11-02\n"
    "**Due Date**: 2026-11-20\n"
    "**Scheduling mode**: automatic (its dates follow its predecessors and "
    "children)\n"
    "**Created**: 2026-11-02T08:15:00.000Z\n"
    "**Updated**: 2026-11-02T08:15:00.000Z\n\n"
    "**Description**:\nAlign\nthe optics\n\n"
    "**Progress**: 40%\n"
    "**Lock Version**: 1\n"
)
# A bare work package's fields: every one has a line, an empty one too.
BARE_LINES = (
    "**Subject**: Bare\n\n"
    "**Type**: Task (ID: 1)\n"
    "**Status**: New (ID: 1)\n"
    "**Priority**: Normal (ID: 8)\n"
    "**Project**: CS Tasks (ID: 98, identifier: tasks)\n"
    "**Assignee**: Unassigned\n"
    "**Parent**: none (top-level, or one you can't see)\n"
    "**Version**: none\n"
    "**Category**: none\n"
    "**Start Date**: not set\n"
    "**Due Date**: not set\n"
    "**Scheduling mode**: automatic (its dates follow its predecessors and "
    "children)\n"
    "**Created**: 2026-11-02T08:15:00.000Z\n"
    "**Updated**: 2026-11-02T08:15:00.000Z\n\n"
    "**Description**: none\n\n"
    "**Progress**: not set\n"
    "**Lock Version**: 1\n"
)
# The rescheduling report of NOTHING_MOVED.
NONE_MOVED_TEXT = (
    "\nNo other work package's schedule changed: none depend on it through "
    "follows/precedes relations or the hierarchy.\n"
)


def test_a_create_confirms_every_field_and_what_openproject_set():
    """The work package as get_work_package gives it, its displayId, times,
    IDs and description whole; the custom fields the call set, each whole;
    what OpenProject set on its own by its published name; then the
    rescheduling report."""
    created = wp_mapping.created_work_package(
        WRITTEN, CREATES["every field set"][1], rescheduled=NOTHING_MOVED
    )
    assert render(created) == (
        "✅ Work package #101 created successfully!\n\n"
        + WRITTEN_LINES
        + "\nCustom fields the call set, as OpenProject stored them:\n"
        "**customField10**: none\n"
        "**customField11**: none\n"
        "**customField4**: abc\n"
        f"**customField5**: {'x' * 250}\n"
        "**customField6**: Yes\n"
        "**customField7**: 12.5\n"
        "**customField8**: Red (ID: 12)\n"
        "**customField9**: Ada (ID: 3), Unknown (ID: 5)\n"
        "\n⚠️ Set by OpenProject (not requested):\n"
        "  - responsible: Grace Hopper (ID: 4)\n"
        "  - category: Unknown (ID: 2)\n" + NONE_MOVED_TEXT
    )


def test_a_create_names_each_field_openproject_set_by_its_published_name():
    created = wp_mapping.created_work_package(
        WRITTEN,
        CREATES["subject alone"][1],
        rescheduled=None,
        status_notice=wp_mapping.status_not_set("Created, but not in status 9."),
    )
    assert render(created) == (
        "✅ Work package #101 created successfully!\n\n"
        + WRITTEN_LINES
        + "\n⚠️ Set by OpenProject (not requested):\n"
        "  - start_date: 2026-11-02\n"
        "  - due_date: 2026-11-20\n"
        "  - assignee: Ada Lovelace (ID: 3)\n"
        "  - responsible: Grace Hopper (ID: 4)\n"
        "  - category: Unknown (ID: 2)\n"
        "  - versions: Release 2 (ID: 181), Unknown (ID: 182)\n"
        "  - description: filled in, shown whole under **Description** above\n"
        "\n⚠️ Created, but not in status 9.\n"
    )


def test_a_child_says_it_took_its_parent_s_dates():
    created = wp_mapping.created_work_package(
        WRITTEN, CREATES["a child takes its parent's dates"][1], rescheduled=None
    )
    assert render(created).endswith(
        "  - start_date: 2026-11-02\n"
        "  - due_date: 2026-11-20\n"
        "  - assignee: Ada Lovelace (ID: 3)\n"
        "  - responsible: Grace Hopper (ID: 4)\n"
        "  - category: Unknown (ID: 2)\n"
        "  - versions: Release 2 (ID: 181), Unknown (ID: 182)\n"
        "  - description: filled in, shown whole under **Description** above\n"
        "A new child without dates gets its parent's dates; change them with "
        "update_work_package if they don't fit.\n"
    )


def test_a_description_openproject_filled_in_is_given_whole():
    """A type's template: the description the work package gives, whole, not
    its first 80 characters on one line."""
    template = "## Checklist\n\n" + "- [ ] Clean the bench and log the run\n" * 4
    wp = hal.answered({"id": 104, "subject": "S", "description": {"raw": template}})
    text = render(
        wp_mapping.created_work_package(wp, {"subject": "S"}, rescheduled=None)
    )
    assert f"**Description**:\n{template}\n" in text
    assert "  - description: filled in, shown whole under **Description** above\n" in (
        text
    )


def test_a_milestone_without_its_date_reads_as_a_milestone():
    milestone = hal.answered(
        {
            "id": 102,
            "subject": "Beta",
            "date": None,
            "_embedded": {"type": {"id": 2, "name": "Milestone", "isMilestone": True}},
        }
    )
    text = render(
        wp_mapping.created_work_package(milestone, {"project": 98}, rescheduled=None)
    )
    assert "**Date**: not set (milestone)\n" in text
    assert "Start Date" not in text and "Due Date" not in text


def test_a_milestone_s_date_and_note():
    created = wp_mapping.created_work_package(
        MILESTONE, CREATES["a milestone keeps one date"][1], rescheduled=None
    )
    text = render(created)
    assert "**Date**: 2026-12-21\n" in text
    assert text.endswith(
        "**Lock Version**: 1\n\nℹ️ This is a milestone: it has a single date, not "
        "a start and a due date. From start_date 2026-12-14, due_date 2026-12-21, "
        "OpenProject stored the date 2026-12-21. Not kept: start_date 2026-12-14.\n"
    )


def test_fields_openproject_didnt_store_read_as_they_are_now():
    """What the payload says: no hidden echo of what the call sent (ADR 0006,
    Q4), every field on its line, the empty ones too."""
    created = wp_mapping.created_work_package(
        BARE, CREATES["fields OpenProject didn't store"][1], rescheduled=None
    )
    assert render(created) == (
        "✅ Work package #103 created successfully!\n\n" + BARE_LINES
    )


UPDATES = {
    "a subject": (WRITTEN, WRITTEN, {"subject": "S"}),
    "every field cleared": (
        WRITTEN,
        BARE,
        {
            "assignee_id": None,
            "parent_id": None,
            "version_id": None,
            "startDate": None,
            "dueDate": None,
            "description": None,
            "customField4": "",
            "customField5": {"raw": ""},
            "customField8": {"href": None},
            "customField9": [],
        },
    ),
    "custom fields": (WRITTEN, WRITTEN, CUSTOM_FIELDS),
    "a milestone with two dates": (
        MILESTONE,
        MILESTONE,
        {"startDate": "2026-12-21", "dueDate": "2026-12-28"},
    ),
    "a scheduling mode kept": (
        BARE,
        dict(BARE, scheduleManually=True),
        {"schedule_manually": False},
    ),
    "automatic kept": (BARE, BARE, {"schedule_manually": True}),
    "changes OpenProject made": (
        BARE,
        WRITTEN,
        {"type_id": 1},
    ),
    "changes back": (WRITTEN, BARE, {"subject": "S"}),
}


def test_an_update_confirms_the_fields_it_cleared_as_they_are_now():
    before, after, data = UPDATES["every field cleared"]
    updated = wp_mapping.updated_work_package(
        before, after, data, set(data), rescheduled=None
    )
    assert render(updated) == (
        "✅ Work package #103 updated successfully!\n\n"
        + BARE_LINES
        + "\nCustom fields the call set, as OpenProject stored them:\n"
        "**customField4**: none\n"
        "**customField5**: none\n"
        "**customField8**: none\n"
        "**customField9**: none\n"
        "\n⚠️ Also changed by OpenProject (not requested):\n"
        "  - percentage_done: 40% → none\n"
        "Check these are acceptable; use get_work_package_allowed_values to see "
        "which values are allowed now.\n"
    )


def test_an_update_names_each_change_by_its_published_name():
    before, after, data = UPDATES["changes OpenProject made"]
    requested = set(data) | {"percentage_done"}
    updated = wp_mapping.updated_work_package(
        before,
        after,
        data,
        requested,
        rescheduled=NOTHING_MOVED,
        percentage_done_skipped=True,
    )
    assert render(updated) == (
        "✅ Work package #101 updated successfully!\n\n"
        + WRITTEN_LINES
        + "\n⚠️ percentage_done is read-only on this instance and was skipped; "
        "the other fields were updated.\n"
        "\n⚠️ Also changed by OpenProject (not requested):\n"
        "  - assignee: none → Ada Lovelace (ID: 3)\n"
        "  - responsible: none → Grace Hopper (ID: 4)\n"
        "  - category: none → Unknown (ID: 2)\n"
        "  - versions: none → Release 2 (ID: 181), Unknown (ID: 182)\n"
        "  - parent: none → Optics (ID: 50)\n"
        "  - start_date: none → 2026-11-02\n"
        "  - due_date: none → 2026-11-20\n"
        "Check these are acceptable; use get_work_package_allowed_values to see "
        "which values are allowed now.\n" + NONE_MOVED_TEXT
    )


def test_an_update_s_scheduling_mode_reads_true_or_false():
    before, after, data = UPDATES["a scheduling mode kept"]
    updated = wp_mapping.updated_work_package(
        before, after, {"subject": "S"}, {"subject"}, rescheduled=None
    )
    assert "  - schedule_manually: false → true\n" in render(updated)
    kept = wp_mapping.updated_work_package(
        before, after, data, set(data), rescheduled=None
    )
    assert render(kept).endswith(
        "**Lock Version**: 1\n\n⚠️ schedule_manually=false was not applied: "
        "OpenProject kept manual scheduling. On OpenProject 15 and later, only a "
        "work package with predecessors or children is scheduled automatically.\n"
    )


UNDISCLOSED = {"href": "urn:openproject-org:api:v3:undisclosed", "title": "Hidden"}


def test_a_reference_the_api_key_cant_see_reads_as_hidden():
    """The assignee, the parent and a change's value OpenProject sends as the
    undisclosed link read as hidden, each as the other areas word it."""
    before = hal.answered(
        {"id": 5, "subject": "S", "_links": {"responsible": UNDISCLOSED}}
    )
    after = hal.answered(
        {
            "id": 5,
            "subject": "S",
            "_links": {
                "assignee": UNDISCLOSED,
                "parent": UNDISCLOSED,
                "responsible": {"href": "/api/v3/users/4", "title": "Grace"},
            },
        }
    )
    text = render(
        wp_mapping.updated_work_package(
            before, after, {"subject": "S"}, {"subject"}, rescheduled=None
        )
    )
    assert "**Assignee**: hidden (a user you can't see)\n" in text
    assert "**Parent**: hidden (a work package you can't see)\n" in text
    assert "  - assignee: none → hidden (a user you can't see)\n" in text
    assert "  - parent: none → hidden (a work package you can't see)\n" in text
    assert "  - responsible: hidden (a user you can't see) → Grace (ID: 4)\n" in text


def test_a_custom_field_s_text_is_given_whole_as_sent():
    """Not its first 200 characters on one line: whole, its lines below its
    label."""
    long_text = "Line one\n" + "y" * 250
    wp = hal.answered({"id": 5, "subject": "S", "customField5": {"raw": long_text}})
    text = render(
        wp_mapping.updated_work_package(
            wp,
            wp,
            {"customField5": {"raw": long_text}},
            {"customField5"},
            rescheduled=None,
        )
    )
    assert f"**customField5**:\n{long_text}\n" in text


def test_an_update_of_versions_on_17_7_names_them_versions_once():
    """17.7 sends both version links: each version counts once (#350), as
    versions."""
    before = hal.answered(
        {"id": 5, "_links": {"version": {"href": "/api/v3/versions/1", "title": "A"}}}
    )
    after = hal.answered(
        {
            "id": 5,
            "_links": {
                "version": {"href": "/api/v3/versions/2", "title": "B"},
                "targetVersions": [
                    {"href": "/api/v3/versions/2", "title": "B"},
                    {"href": "/api/v3/versions/3", "title": "C"},
                ],
                "observedInVersions": [],
            },
        }
    )
    updated = wp_mapping.updated_work_package(
        before, after, {"subject": "S"}, {"subject"}, rescheduled=None
    )
    # An empty list of links where there was none is no change.
    assert [change.field for change in updated.changes] == ["versions"]
    assert "  - versions: A (ID: 1) → B (ID: 2), C (ID: 3)\n" in render(updated)


def test_a_create_names_its_versions_versions_whichever_links_were_sent():
    """17.8+ can send only targetVersions: still versions."""
    wp = hal.answered(
        {
            "id": 6,
            "subject": "S",
            "_links": {
                "targetVersions": [{"href": "/api/v3/versions/2", "title": "B"}]
            },
        }
    )
    data = {"project": 98, "subject": "S", "type": 1}
    created = wp_mapping.created_work_package(wp, data, rescheduled=NOTHING_MOVED)
    assert [change.field for change in created.changes] == ["versions"]
    assert "  - versions: B (ID: 2)\n" in render(created)


COMMENTS = {
    "posted": ({"id": 77, "comment": {"raw": "Done"}, "internal": True}, True),
    "public though asked internal": ({"id": 78, "comment": {"raw": "Done"}}, True),
    "no raw text": ({"id": 80, "comment": {}}, False),
}


def _posted(answer, internal=False, names=None):
    answer = hal.comment_answer(
        {"_links": {"user": {"href": "/api/v3/users/3"}}, **answer}
    )
    return wp_mapping.work_package_comment(
        answer,
        42,
        {3: "Ada Lovelace"} if names is None else names,
        comment="the argument",
        internal=internal,
    )


def test_a_comment_confirms_its_kind_its_user_s_id_and_its_text():
    assert render(_posted(*COMMENTS["posted"])) == (
        "✅ Comment added to work package #42 successfully!\n\n"
        "**Activity ID**: 77\n"
        "**Kind**: comment\n"
        "**Internal**: Yes\n"
        "**Comment**: Done\n"
        "**Posted by**: Ada Lovelace (ID: 3)\n"
        "**Created**: 2026-11-30T08:00:00.000Z\n"
    )


def test_a_comment_posted_publicly_though_asked_internal_says_so():
    text = render(_posted(*COMMENTS["public though asked internal"]))
    assert text.startswith(
        "✅ Comment added to work package #42 successfully!\n\n"
        "⚠️ The comment was posted publicly: OpenProject didn't store it as "
        f"internal (internal comments need OpenProject {SINCE} or later), so "
        "everyone who can see the work package can read it.\n\n"
        "**Activity ID**: 78\n"
    )
    assert "**Internal**: No\n" in text


def test_a_comment_is_given_whole_as_sent():
    """Not its first 200 characters: whole, its lines below its label."""
    comment = "Measured:\n" + "y" * 250
    text = render(_posted({"id": 79, "comment": {"raw": comment}}))
    assert f"**Comment**:\n{comment}\n**Posted by**" in text
    # Without raw text, the comment posted.
    assert "**Comment**: the argument\n" in render(_posted(*COMMENTS["no raw text"]))


def test_a_comment_s_user_reads_as_its_link_says():
    hidden = _posted(
        {"id": 81, "comment": {"raw": "c"}, "_links": {"user": UNDISCLOSED}}
    )
    assert "**Posted by**: hidden (a user you can't see)\n" in render(hidden)
    unnamed = _posted({"id": 82, "comment": {"raw": "c"}}, names={})
    assert "**Posted by**: Unknown (ID: 3)\n" in render(unnamed)


def test_a_comment_gives_the_changes_of_its_activity():
    """OpenProject merges a comment into the same user's recent changes
    (#277 area 8, decision 4): the confirmation lists them, each on one
    line."""
    answer = {
        "id": 83,
        "comment": {"raw": "c"},
        "details": [
            {"raw": "Status changed from New to In progress"},
            {"raw": "Subject changed from A to Two\nlines"},
        ],
    }
    assert render(_posted(answer)).endswith(
        "**Created**: 2026-11-30T08:00:00.000Z (when the activity began: "
        "OpenProject merged the comment into it, so this can be before the "
        "comment was posted)\n\n"
        "Changes OpenProject recorded in the same activity (it merges a comment "
        "into the same user's changes of the last few minutes; the comment "
        "didn't make them):\n"
        "  - Status changed from New to In progress\n"
        "  - Subject changed from A to Two lines\n"
    )


# Every notice code of the writes, and one added later.
WRITE_NOTICE_CODES = (
    "milestone_date",
    "dates_from_parent",
    "status_not_set",
    "schedule_mode_not_applied",
    "percentage_done_read_only",
    "internal_ignored",
    "a_code_added_later",
)


@pytest.mark.parametrize("code", WRITE_NOTICE_CODES)
@pytest.mark.parametrize(
    "sample",
    [CREATED_WORK_PACKAGE, UPDATED_WORK_PACKAGE, COMMENT],
    ids=["created", "updated", "comment"],
)
def test_a_write_prints_a_notice_of_every_code(sample, code):
    """A notice of a code another write places, or of a new one, follows
    the rest: no notice is published in the JSON alone."""
    message = "Notice 9001: something to know."
    noticed = sample.model_copy(
        update={"notices": [Notice(code=code, field=None, message=message)]}
    )
    assert message in render(noticed)


async def _subtrees():
    """What delete_work_package found, in each state its report words."""
    collected = await deletion.collect(tree(), 1)
    kept = await deletion.collect(tree(build_project=2), 1)
    op = tree(build_project=2)
    await op.delete_work_package(1)
    await deletion.settle(op, kept)
    unchecked = await deletion.collect(tree(build_project=2), 1)
    unchecked.unchecked, unchecked.settle_error = [3, 4], "boom"
    return {"collected": collected, "kept": kept, "unchecked": unchecked}


def _deleted(found) -> str:
    return render(
        DeletedWorkPackage(
            id=1, deleted=deletion.outcome(found), rescheduled=NOTHING_MOVED
        )
    )


DELETED_RELATIONS = (
    "  - 4 relations to work packages outside it:\n"
    "    - #20: #9 x follows #2 y\n"
    "    - #21: #1 x precedes #10 y\n"
    "    - #22: #3 x follows #11 y\n"
    "    - #23: #4 x relates #10 y\n"
    "  - 1 relation between the deleted work packages\n"
    "  - logged time: 2 time entries, 3.5 h in total\n"
)
LOST = (
    "Work packages outside it that lost a predecessor or successor:\n"
    "  - #9 x lost a predecessor: #2 y (relation #20)\n"
    "  - #10 y lost a predecessor: #1 x (relation #21)\n"
    "  - #11 y lost a successor: #3 x (relation #22)\n"
)


async def test_a_delete_lists_what_went_with_it():
    found = (await _subtrees())["collected"]
    assert _deleted(found) == (
        "✅ Work package #1 deleted successfully\n\n"
        "Deleted with it:\n"
        "  - 3 descendant work packages:\n"
        "    - #2 Design\n"
        "    - #3 Build\n"
        "    - #4 Wire\n" + DELETED_RELATIONS + LOST + NONE_MOVED_TEXT
    )


async def test_a_delete_lists_the_descendants_kept():
    found = (await _subtrees())["kept"]
    assert _deleted(found) == (
        "✅ Work package #1 deleted successfully\n\n"
        "Deleted with it:\n"
        "  - 1 descendant work package:\n"
        "    - #2 Design\n"
        "  - 3 relations to work packages outside it:\n"
        "    - #20: #9 x follows #2 y\n"
        "    - #21: #1 x precedes #10 y\n"
        "    - #24: #2 x relates #3 y\n"
        "  - logged time: 1 time entry, 2.0 h in total\n"
        "Kept: 2 descendant work packages you may not delete. OpenProject "
        "removed the parent of those marked; the others stay under them:\n"
        "  - #3 Build (parent removed)\n"
        "  - #4 Wire\n"
        "Work packages outside it that lost a predecessor or successor:\n"
        "  - #9 x lost a predecessor: #2 y (relation #20)\n"
        "  - #10 y lost a predecessor: #1 x (relation #21)\n" + NONE_MOVED_TEXT
    )


async def test_a_delete_lists_the_descendants_it_couldnt_check():
    """deleted.kept_unchecked: which descendants, not only how many. Their
    IDs and subjects are among the descendants deleted too, so the parity
    check (tests/parity.py) can't tell the unchecked list apart: this test
    guards it."""
    found = (await _subtrees())["unchecked"]
    assert _deleted(found) == (
        "✅ Work package #1 deleted successfully\n\n"
        "Deleted with it:\n"
        "  - 3 descendant work packages:\n"
        "    - #2 Design\n"
        "    - #3 Build\n"
        "    - #4 Wire\n" + DELETED_RELATIONS + "⚠️ Could not check whether "
        "OpenProject kept 2 descendant work packages in other projects, listed "
        "above as deleted (from 17.7 on it keeps those you may not delete, and "
        "removes their parent): boom\n"
        "  - #3 Build\n"
        "  - #4 Wire\n" + LOST + NONE_MOVED_TEXT
    )


def test_a_delete_lists_every_descendant_and_relation():
    """No cap of 25 lines a section (#277 area 8): every one, each on one
    line."""
    relations = [_rel(100 + n, 2 + n, "relates", 90) for n in range(30)]
    found = deletion.Subtree(
        1,
        descendants=[(n, f"Part\n{n}") for n in range(2, 40)],
        complete=False,
        relations=relations,
        entries=[(2, 0.25)],
    )
    text = _deleted(found)
    assert "  - at least 38 descendant work packages:\n" in text
    assert "".join(f"    - #{n} Part {n}\n" for n in range(2, 40)) in text
    assert (
        "    (listing stopped at 200; the relations and time below are those of "
        "the work packages listed)\n"
    ) in text
    assert (
        "".join(f"    - #{100 + n}: #{2 + n} x relates #90 y\n" for n in range(30))
        in text
    )
    assert "more" not in text
    assert "  - logged time: 1 time entry, 0.25 h in total\n" in text


def test_a_delete_lists_every_kept_unchecked_and_lost_work_package():
    """No cap of 25 lines on the kept, unchecked or lost lines either (#277
    area 8): every one, each on one line."""
    kept, unchecked = range(200, 230), range(300, 330)
    found = deletion.Subtree(
        1,
        descendants=[(n, f"Kept {n}") for n in kept]
        + [(n, f"Unchecked {n}") for n in unchecked],
        # 30 outside work packages, each following a deleted descendant
        relations=[_rel(400 + n, 500 + n, "follows", 300 + n) for n in range(30)],
        kept={n: _wp(n, f"Kept {n}") for n in kept},
        unchecked=list(unchecked),
        settle_error="boom",
    )
    text = _deleted(found)
    assert (
        "Kept: 30 descendant work packages you may not delete. OpenProject "
        "removed the parent of those marked; the others stay under them:\n"
        + "".join(f"  - #{n} Kept {n} (parent removed)\n" for n in kept)
    ) in text
    assert (
        "⚠️ Could not check whether OpenProject kept 30 descendant work "
        "packages in other projects, listed above as deleted (from 17.7 on it "
        "keeps those you may not delete, and removes their parent): boom\n"
        + "".join(f"  - #{n} Unchecked {n}\n" for n in unchecked)
    ) in text
    assert (
        "Work packages outside it that lost a predecessor or successor:\n"
        + "".join(
            f"  - #{500 + n} x lost a predecessor: #{300 + n} y (relation #{400 + n})\n"
            for n in range(30)
        )
    ) in text
    assert "more" not in text


def test_a_delete_s_logged_hours_are_given_to_every_digit():
    found = deletion.Subtree(1, entries=[(1, 1 / 3)])
    assert "  - logged time: 1 time entry, 0.3333333333333333 h in total\n" in (
        _deleted(found)
    )


async def test_a_delete_that_took_nothing_else_or_couldnt_tell_says_so():
    nothing = _deleted(deletion.Subtree(11))
    assert nothing.startswith(
        "✅ Work package #1 deleted successfully\n\n"
        "Nothing else was deleted with it: it had no child work packages you "
        "can see, no relations and no logged time.\n"
    )
    kept_only = _deleted(
        deletion.Subtree(1, descendants=[(3, "Build")], kept={3: _wp(3, "Build")})
    )
    assert (
        "\nNothing else was deleted with it.\nKept: 1 descendant work package you "
        "may not delete. OpenProject removed the parent of those marked; the "
        "others stay under them:\n  - #3 Build (parent removed)\n"
    ) in kept_only
    failed = _deleted(deletion.Subtree(1, error="boom"))
    assert (
        "\n⚠️ Could not list what was deleted with it (child work packages, "
        "relations, logged time): boom\n"
    ) in failed


def _written(report: Rescheduling):
    """A create, an update and a delete that rescheduled ``report``."""
    created = wp_mapping.created_work_package(
        WRITTEN, {"parent_id": 50}, rescheduled=report
    )
    updated = wp_mapping.updated_work_package(
        WRITTEN, WRITTEN, {"subject": "S"}, {"subject"}, rescheduled=report
    )
    deleted = DeletedWorkPackage(
        id=1, deleted=deletion.outcome(deletion.Subtree(11)), rescheduled=report
    )
    return created, updated, deleted


def test_a_write_s_rescheduling_report_is_given_in_full():
    """The rescheduling report gives every fact it publishes, as the relation
    writes give it (#277 areas 8 and 9): the work packages checked next to
    the ones that moved, each change by its published field name, the
    scheduling mode as true or false, and a cut check as incomplete."""
    moved = rescheduling.Change(
        7,
        rescheduling.ScheduleState("Mount", "2026-01-01", "2026-01-02", None, False),
        rescheduling.ScheduleState("Mount", "2026-01-05", "2026-01-06", None, True),
    )
    report = Rescheduling(
        work_packages=[
            RescheduledWorkPackage(
                work_package=Ref(id=7, name="Mount"),
                changes=rescheduling.schedule_changes(moved.before, moved.after),
            )
        ],
        checked=3,
        complete=False,
        error=None,
    )
    expected = (
        "\n🔁 OpenProject also changed the schedule of 1 work package (of 3 "
        "related work packages checked):\n"
        "  - #7 Mount: start_date 2026-01-01 → 2026-01-05, due_date 2026-01-02 "
        "→ 2026-01-06, schedule_manually false → true\n"
        "  The check stopped at its limit of 50 work packages or 10 steps along "
        "the dependencies, so work packages further along may have changed "
        "too: check them with get_work_package.\n"
    )
    for result in _written(report):
        assert render(result).endswith(expected), render(result)


def test_a_write_s_rescheduling_report_counts_the_checked_when_none_moved():
    report = Rescheduling(work_packages=[], checked=1, complete=True, error=None)
    for result in _written(report):
        assert render(result).endswith(
            "\nNo other work package's schedule changed (1 related work "
            "package checked).\n"
        ), render(result)


def test_a_write_s_failed_rescheduling_check_says_nothing_was_checked():
    """A failed check checked nothing: the report says where to read the
    schedule instead, worded for a work package written or deleted."""
    report = Rescheduling(work_packages=[], checked=None, complete=False, error="boom")
    failed = (
        "\n⚠️ Could not check whether OpenProject changed the schedule of "
        "other work packages (boom).\n"
    )
    created, updated, deleted = _written(report)
    for result in (created, updated):
        assert render(result).endswith(
            failed + "  Nothing was checked: read the dates of the work "
            "package's parent, children and successors with get_work_package.\n"
        ), render(result)
    assert render(deleted).endswith(
        failed + "  Nothing was checked: read the dates of the deleted work "
        "package's parent and of the work packages that followed it with "
        "get_work_package.\n"
    ), render(deleted)


# --- what the results publish -------------------------------------------------


async def test_a_create_publishes_what_openproject_set_on_its_own(call_tool):
    class Client:
        async def create_work_package(self, data):
            return copy.deepcopy(WRITTEN)

    result = await call_tool(
        "create_work_package",
        {"project_id": 98, "subject": "S", "type_id": 1, "custom_fields": {}},
        Client(),
    )
    payload = result.structured_content
    assert payload["id"] == 101 and payload["subject"] == "Calibrate laser module"
    assert payload["project"] == {"id": 98, "name": "CS Tasks", "identifier": "tasks"}
    assert payload["custom_fields_set"] == []
    assert payload["changes"] == [
        {"field": "start_date", "before": None, "after": "2026-11-02"},
        {"field": "due_date", "before": None, "after": "2026-11-20"},
        {
            "field": "assignee",
            "before": None,
            "after": {"id": 3, "name": "Ada Lovelace"},
        },
        {
            "field": "responsible",
            "before": None,
            "after": {"id": 4, "name": "Grace Hopper"},
        },
        {"field": "category", "before": None, "after": {"id": 2, "name": None}},
        {
            "field": "versions",
            "before": None,
            "after": [{"id": 181, "name": "Release 2"}, {"id": 182, "name": None}],
        },
        {"field": "description", "before": None, "after": "Align\nthe optics"},
    ]
    # Without a parent nothing else can move: op-mcp didn't check.
    assert payload["rescheduled"] is None
    assert payload["notices"] == []
    assert "fields_given" not in payload


def test_the_custom_fields_the_call_set_are_published_as_stored():
    created = wp_mapping.created_work_package(WRITTEN, CUSTOM_FIELDS, rescheduled=None)
    assert created.custom_fields_set == [
        CustomFieldValue(key="customField10", name=None, value=None),
        CustomFieldValue(key="customField11", name=None, value=None),
        CustomFieldValue(key="customField4", name=None, value="abc"),
        CustomFieldValue(key="customField5", name=None, value="x" * 250),
        CustomFieldValue(key="customField6", name=None, value="Yes"),
        CustomFieldValue(key="customField7", name=None, value="12.5"),
        CustomFieldValue(key="customField8", name=None, value="Red (ID: 12)"),
        CustomFieldValue(
            key="customField9", name=None, value="Ada (ID: 3), Unknown (ID: 5)"
        ),
    ]


def test_an_update_publishes_what_openproject_changed_typed():
    """#277, Q3 (b): a link as a reference, several as a list, a date as a
    date, a number and a boolean as sent; a field the call set is never
    one OpenProject changed on its own."""
    before = hal.answered(
        {
            "id": 5,
            "startDate": "2026-01-05",
            "percentageDone": 0,
            "scheduleManually": True,
            "_links": {"status": {"href": "/api/v3/statuses/1", "title": "New"}},
        }
    )
    after = dict(
        before,
        startDate="2026-01-12",
        percentageDone=100,
        scheduleManually=False,
        _links=dict(
            before["_links"],
            status={"href": "/api/v3/statuses/12", "title": "Closed"},
        ),
    )
    updated = wp_mapping.updated_work_package(
        before, after, {"type_id": 2}, {"type_id"}, rescheduled=None
    )
    assert updated.changes == [
        FieldChange(
            field="status",
            before=Ref(id=1, name="New"),
            after=Ref(id=12, name="Closed"),
        ),
        FieldChange(
            field="start_date",
            before=date(2026, 1, 5),
            after=date(2026, 1, 12),
        ),
        FieldChange(field="percentage_done", before=0, after=100),
        FieldChange(
            field="schedule_manually",
            before=True,
            after=False,
        ),
    ]
    asked = wp_mapping.updated_work_package(
        before,
        after,
        {"status_id": 12, "startDate": "2026-01-12"},
        {"status_id", "startDate"},
        rescheduled=None,
    )
    assert [change.field for change in asked.changes] == [
        "percentage_done",
        "schedule_manually",
    ]


def test_an_update_publishes_its_notices():
    milestone = dict(MILESTONE, scheduleManually=True)
    updated = wp_mapping.updated_work_package(
        milestone,
        milestone,
        {
            "startDate": "2026-12-21",
            "dueDate": "2026-12-28",
            "schedule_manually": False,
        },
        {"startDate", "dueDate", "schedule_manually", "percentage_done"},
        rescheduled=None,
        percentage_done_skipped=True,
    )
    assert [(n.code, n.field) for n in updated.notices] == [
        ("milestone_date", None),
        ("schedule_mode_not_applied", "schedule_manually"),
        ("percentage_done_read_only", "percentage_done"),
    ]
    assert "Not kept: due_date 2026-12-28." in updated.notices[0].message


async def test_a_delete_publishes_what_went_with_it(call_tool):
    result = await call_tool("delete_work_package", {"work_package_id": 1}, tree())
    payload = result.structured_content
    assert payload["id"] == 1
    deleted = payload["deleted"]
    assert [ref["id"] for ref in deleted["descendants"]] == [2, 3, 4]
    assert [rel["id"] for rel in deleted["relations"]] == [20, 21, 22, 23]
    assert deleted["relations"][1] == {
        "id": 21,
        "type": "precedes",
        "from_work_package": {"id": 1, "name": "x"},
        "to_work_package": {"id": 10, "name": "y"},
    }
    assert (deleted["relations_within"], deleted["time_entries"]) == (1, 2)
    assert deleted["logged_hours"] == 3.5
    assert deleted["kept"] == [] and deleted["error"] is None
    moved = payload["rescheduled"]["work_packages"]
    assert [m["work_package"]["id"] for m in moved] == [9]


async def test_a_delete_publishes_the_descendants_kept():
    found = await deletion.collect(tree(build_project=2), 1)
    op = tree(build_project=2)
    await op.delete_work_package(1)
    await deletion.settle(op, found)
    deleted = deletion.outcome(found)
    assert [ref.id for ref in deleted.descendants] == [2]
    assert [(k.work_package.id, k.parent_removed) for k in deleted.kept] == [
        (3, True),
        (4, False),
    ]


async def test_a_comment_publishes_the_activity(call_tool):
    class Client:
        async def add_work_package_comment(self, **kwargs):
            return hal.comment_answer(
                {
                    "id": 77,
                    "comment": {"raw": "Done"},
                    "_links": {"user": {"href": "/api/v3/users/3"}},
                }
            )

        async def get_user(self, user_id):
            return {"id": user_id, "name": "Ada Lovelace"}

        async def test_connection(self):
            return {}

        async def get_api_spec(self):
            raise RuntimeError("no spec")

    result = await call_tool(
        "add_work_package_comment",
        {"work_package_id": 42, "comment": "Done", "internal": True},
        Client(),
    )
    payload = result.structured_content
    assert payload["work_package_id"] == 42
    assert (payload["id"], payload["kind"], payload["comment"]) == (
        77,
        "comment",
        "Done",
    )
    assert payload["user"] == {"id": 3, "name": "Ada Lovelace"}
    assert payload["internal"] is False
    assert [n["code"] for n in payload["notices"]] == ["internal_ignored"]


def test_a_notice_of_the_writes_is_printed_where_its_note_stood():
    """A notice code the writes publish has its place in the text; one they
    don't know is no notice of theirs."""
    created = wp_mapping.created_work_package(
        MILESTONE,
        {"startDate": "2026-12-14", "parent_id": 50},
        rescheduled=None,
        status_notice=Notice(code="status_not_set", field="status_id", message="M."),
    )
    text = render(created)
    assert text.index("ℹ️ This is a milestone") < text.index("⚠️ M.")


# --- strict reads after the write (#277, Q6 (a)) ---------------------------------


class _Answers:
    """Answers each write with ``answer``, and reads ``current``."""

    def __init__(self, answer, current=None):
        self.answer = answer
        self.current = hal.answered({"id": 5}) if current is None else current

    async def create_work_package(self, data):
        return self.answer

    async def update_work_package(self, wp_id, data, current=None):
        return self.answer

    async def get_work_package(self, wp_id):
        return self.current

    async def add_work_package_comment(self, **kwargs):
        return self.answer

    async def get_user(self, user_id):
        return {"id": user_id, "name": "Ada"}


@pytest.mark.parametrize(
    "tool, arguments, done, check",
    [
        (
            "create_work_package",
            {"project_id": 1, "subject": "S", "type_id": 1},
            "created work package #5",
            "Check it with get_work_package (work_package_id=5)",
        ),
        (
            "update_work_package",
            {"work_package_id": 5, "subject": "S"},
            "updated work package #5",
            "Check it with get_work_package (work_package_id=5)",
        ),
        (
            "add_work_package_comment",
            {"work_package_id": 5, "comment": "c"},
            "posted comment #5 on work package #5",
            "Look for it with list_work_package_activities (work_package_id=5)",
        ),
    ],
    ids=["create", "update", "comment"],
)
async def test_an_answer_op_mcp_cant_read_says_the_write_happened(
    tool_text, tool, arguments, done, check
):
    # Without a scheduling mode or a time: OpenProject 15-18 always send them.
    answer = {"id": 5, "subject": "S", "_type": "Activity::Comment"}
    with pytest.raises(ToolError) as raised:
        await tool_text(tool, _Answers(answer), **arguments)
    message = str(raised.value)
    assert message.startswith(f"Internal error: OpenProject {done}, but op-mcp ")
    assert message.endswith(f"{check} before retrying.")


async def test_a_delete_whose_report_cant_be_read_says_it_was_deleted(tool_text):
    op = tree()
    # A relation of the deleted work package without its type, which
    # OpenProject 15-18 always send.
    op.relations.append(
        {
            "id": 99,
            "_links": {
                "from": {"href": "/api/v3/work_packages/1"},
                "to": {"href": "/api/v3/work_packages/9"},
            },
        }
    )
    with pytest.raises(ToolError) as raised:
        await tool_text("delete_work_package", op, work_package_id=1)
    message = str(raised.value)
    assert message.startswith("Internal error: OpenProject deleted work package #1,")
    assert "get_work_package (work_package_id=1)" in message
    assert ("delete", 1) in op.requests
