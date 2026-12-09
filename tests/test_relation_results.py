"""The relation tools' result models and their text (#277 area 9, ADR 0002,
ADR 0006). Network-free.

The relation tools' text carries every fact their structured content
carries (their parity text pull request): the tests here hold the lines the
parity check can't guard, their wording and order. The rescheduling report's
result (``rescheduling.outcome``) renders in two texts: by default as
``services.rescheduling.report`` writes it, byte for byte, which no write
prints any more, and ``in_full`` for the relation tools and the
work-package writes (tests/test_work_package_writes.py).
"""

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal
from test_rescheduling import FakeOpenProject, ToolFake, _wp, chain

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.mapping import relations as relations_mapping
from openproject_mcp.presentation import render
from openproject_mcp.presentation import rescheduling as rescheduling_text
from openproject_mcp.results import Notice, Page, Ref
from openproject_mcp.results.relations import RelationList
from openproject_mcp.results.rescheduling import (
    RescheduledWorkPackage,
    Rescheduling,
    ScheduleChange,
)
from openproject_mcp.services import rescheduling

# --- the rescheduling report (#176) ------------------------------------------------


async def _both(op, watched, exclude=()):
    """The old text and the result's, of the same comparison."""
    text = await rescheduling.report(op, watched, exclude)
    result = await rescheduling.outcome(op, watched, exclude)
    return text, rescheduling_text.rescheduled(result), result


def _move_chain(op):
    op.move(1, startDate="2027-02-01", dueDate="2027-02-05")
    op.move(2, startDate="2027-02-08", dueDate="2027-02-10")
    op.move(3, startDate="2027-02-11", dueDate="2027-02-17", scheduleManually=True)
    op.move(8, date="2027-02-18")


def _lose_dates_and_mode(op):
    op.move(2, startDate=None, scheduleManually=None, subject="B\nrenamed")
    op.move(5, dueDate="2027-01-26")


SCENARIOS = {
    "moved": ([1], _move_chain, [1]),
    "dates and mode lost, subject renamed": ([1], _lose_dates_and_mode, []),
    "nothing moved": ([1], lambda op: None, [1]),
    "none depend on it": ([7], lambda op: None, [7]),
    "deleted with the write": ([2], lambda op: op.wps.pop(2), [2]),
}


@pytest.mark.parametrize("scenario", SCENARIOS.values(), ids=SCENARIOS)
async def test_the_report_of_the_result_is_todays(scenario):
    around, write, exclude = scenario
    op = chain()
    watched = await rescheduling.watch(op, around)
    write(op)
    text, rendered, _ = await _both(op, watched, exclude)
    assert rendered == text


async def test_the_result_publishes_the_changes_as_values():
    op = chain()
    watched = await rescheduling.watch(op, [1])
    _move_chain(op)
    result = await rescheduling.outcome(op, watched, exclude=[1])
    assert result is not None
    assert (result.checked, result.complete, result.error) == (5, True, None)
    assert [moved.work_package for moved in result.work_packages] == [
        Ref(id=2, name="B"),
        Ref(id=3, name="C"),
        Ref(id=8, name="M"),
    ]
    c = result.work_packages[1]
    assert [change.model_dump(mode="json") for change in c.changes] == [
        {"field": "start_date", "before": "2027-01-14", "after": "2027-02-11"},
        {"field": "due_date", "before": "2027-01-20", "after": "2027-02-17"},
        {"field": "schedule_manually", "before": False, "after": True},
    ]
    assert result.work_packages[2].changes == [
        ScheduleChange(
            field="date",
            before=rescheduling._day("2027-01-21"),
            after=rescheduling._day("2027-02-18"),
        )
    ]


async def test_a_lost_date_and_an_unknown_mode_are_null():
    op = chain()
    watched = await rescheduling.watch(op, [1])
    _lose_dates_and_mode(op)
    result = await rescheduling.outcome(op, watched)
    assert result is not None
    (b,) = [m for m in result.work_packages if m.work_package.id == 2]
    assert b.work_package.name == "B\nrenamed"
    assert [c.model_dump(mode="json") for c in b.changes] == [
        {"field": "start_date", "before": "2027-01-11", "after": None},
        {"field": "schedule_manually", "before": False, "after": None},
    ]


async def test_no_watch_is_no_result():
    assert await rescheduling.outcome(chain(), None) is None
    assert rescheduling_text.rescheduled(None) == ""


@pytest.mark.parametrize("when", ["before", "after"])
async def test_a_failed_check_is_published_as_such(when):
    op = chain()
    if when == "before":
        op.fail = OpenProjectAPIError(500, "boom")
    watched = await rescheduling.watch(op, [1])
    if when == "after":
        op.fail = RuntimeError("gone")
    text, rendered, result = await _both(op, watched)
    assert rendered == text
    assert result == Rescheduling(
        work_packages=[],
        checked=None,
        complete=False,
        error="boom" if when == "before" else "gone",
    )


async def test_a_date_that_isnt_one_is_a_failed_check():
    """OpenProject 15-18 send ISO dates only; anything else fails the check,
    not the write."""
    op = chain()
    watched = await rescheduling.watch(op, [1])
    op.move(2, startDate="soon")
    result = await rescheduling.outcome(op, watched)
    assert result is not None
    assert result.work_packages == [] and result.checked is None
    assert result.error is not None and "soon" in result.error


@pytest.mark.parametrize("found", [False, True], ids=["nothing moved", "moved"])
async def test_a_check_stopped_at_its_limit_says_so(found):
    op = chain()
    watched = await rescheduling.watch(op, [1])
    watched.complete = False
    if found:
        op.move(2, startDate="2027-03-01")
    text, rendered, result = await _both(op, watched)
    assert rendered == text
    assert "stopped at its limit of 50 work packages or 10 steps" in text
    assert result is not None and result.complete is False


def test_the_limits_the_text_names_are_the_services():
    services_text = rescheduling.INCOMPLETE.format(
        limit=rescheduling.MAX_WORK_PACKAGES, rounds=rescheduling.MAX_ROUNDS
    )
    assert services_text == rescheduling_text.INCOMPLETE
    described = Rescheduling.model_fields["complete"].description or ""
    assert f"limit of {rescheduling.MAX_WORK_PACKAGES} work packages" in described
    assert f"or {rescheduling.MAX_ROUNDS} steps" in described


# --- the rescheduling report in full: the relation tools (#277 area 9) -----------


async def _in_full(op, watched, exclude=()):
    result = await rescheduling.outcome(op, watched, exclude)
    return rescheduling_text.rescheduled(result, in_full=True)


async def test_in_full_the_report_counts_the_checked_next_to_the_moved():
    """Each change by its published field name (start_date, due_date, date,
    schedule_manually as true or false), in the order the result gives."""
    op = chain()
    watched = await rescheduling.watch(op, [1])
    _move_chain(op)
    assert await _in_full(op, watched, exclude=[1]) == (
        "\n🔁 OpenProject also changed the schedule of 3 work packages "
        "(of 5 related work packages checked):\n"
        "  - #2 B: start_date 2027-01-11 → 2027-02-08, "
        "due_date 2027-01-13 → 2027-02-10\n"
        "  - #3 C: start_date 2027-01-14 → 2027-02-11, "
        "due_date 2027-01-20 → 2027-02-17, schedule_manually false → true\n"
        "  - #8 M: date 2027-01-21 → 2027-02-18\n"
    )


async def test_in_full_a_lost_value_reads_none_or_unknown_and_a_subject_one_line():
    """A date no longer set reads "none", a scheduling mode OpenProject
    didn't send "unknown"; the subject's line break joins its lines, since
    the report is a bullet list (#423, point 3)."""
    op = chain()
    watched = await rescheduling.watch(op, [1])
    _lose_dates_and_mode(op)
    text = await _in_full(op, watched)
    assert (
        "  - #2 B renamed: start_date 2027-01-11 → none, "
        "schedule_manually false → unknown\n"
    ) in text, text
    assert "\nrenamed" not in text, text


@pytest.mark.parametrize("name", [None, "", " \n\t "], ids=repr)
def test_in_full_a_moved_work_package_without_a_subject_has_its_id_alone(name):
    """No subject, or one of whitespace only, which one_line makes empty."""
    moved = RescheduledWorkPackage(
        work_package=Ref(id=9, name=name),
        changes=[ScheduleChange(field="due_date", before=None, after=None)],
    )
    result = Rescheduling(work_packages=[moved], checked=1, complete=True, error=None)
    assert "  - #9: due_date none → none\n" in rescheduling_text.rescheduled(
        result, in_full=True
    )


@pytest.mark.parametrize(
    ("around", "expected"),
    [
        (
            [1],
            "\nNo other work package's schedule changed (6 related work "
            "packages checked).\n",
        ),
        (
            [7],
            "\nNo other work package's schedule changed (1 related work "
            "package checked).\n",
        ),
    ],
    ids=["several", "one"],
)
async def test_in_full_nothing_moved_counts_the_checked(around, expected):
    op = chain()
    watched = await rescheduling.watch(op, around)
    assert await _in_full(op, watched) == expected


def test_in_full_none_depend_on_it():
    result = Rescheduling(work_packages=[], checked=0, complete=True, error=None)
    assert rescheduling_text.rescheduled(result, in_full=True) == (
        "\nNo other work package's schedule changed: none depend on it "
        "through follows/precedes relations or the hierarchy.\n"
    )


@pytest.mark.parametrize("found", [False, True], ids=["nothing moved", "moved"])
async def test_in_full_a_check_stopped_at_its_limit_says_so(found):
    op = chain()
    watched = await rescheduling.watch(op, [1])
    watched.complete = False
    if found:
        op.move(2, startDate="2027-03-01")
    text = await _in_full(op, watched)
    assert text.endswith(f"\n  {rescheduling_text.INCOMPLETE}\n"), text
    if found:
        assert "(of 6 related work packages checked):\n" in text, text


@pytest.mark.parametrize("when", ["before", "after"])
async def test_in_full_a_failed_check_says_nothing_was_checked(when):
    op = chain()
    if when == "before":
        op.fail = OpenProjectAPIError(500, "boom")
    watched = await rescheduling.watch(op, [1])
    if when == "after":
        op.fail = RuntimeError("gone")
    error = "boom" if when == "before" else "gone"
    assert await _in_full(op, watched) == (
        "\n⚠️ Could not check whether OpenProject changed the schedule of "
        f"other work packages ({error}).\n"
        "  Nothing was checked: read the dates of the relation's successor and "
        "of the work packages after it with get_work_package.\n"
    )


def test_in_full_no_check_is_no_text():
    assert rescheduling_text.rescheduled(None, in_full=True) == ""


# --- the relation tools ------------------------------------------------------------

EMBEDDED = hal.relation(
    77, kind="follows", lag=2, description="Wait for calibration", embedded=True
)
# A link without a title, an embedded subject that differs from its link's
# title (the embedded one is read), a description of whitespace only, a lag
# of 0, and line breaks (printed on one line in the list only, #423).
ODD = {
    **hal.relation(78, (5, "Old title"), (6, "x"), "follows", lag=0, description=" "),
    "_embedded": {"from": {"id": 5, "subject": "New\nsubject"}},
}
del ODD["_links"]["to"]["title"]
BROKEN = hal.relation(
    79, (7, "Line\r\nbreaks"), (8, ""), description="Two\nlines", embedded=True
)
ANSWERS = {"every field": EMBEDDED, "odd": ODD, "line breaks": BROKEN}


class _Fake(ToolFake):
    """ToolFake whose relation answers are ``answer``."""

    def __init__(self, answer):
        super().__init__(
            [_wp(i, f"WP {i}") for i in (1, 2, 5, 6, 7, 8)],
            [answer],
        )
        self.answer = answer

    async def create_work_package_relation(self, data):
        return self.answer

    async def update_work_package_relation(self, relation_id, data):
        return self.answer


DETAILS = (
    "**Type**: follows\n"
    "**From**: Write release notes (#2)\n"
    "**To**: Calibrate laser module (#1)\n"
    "**Lag**: 2 working days\n"
    "**Description**: Wait for calibration\n"
)
# The rescheduling report of a write to a follows relation whose successor
# (from_id 5) nothing depends on, and that didn't move.
UNMOVED = (
    "\nNo other work package's schedule changed (1 related work package checked).\n"
)


async def test_the_texts_of_a_relation(tool_text):
    """Each write gives the relation as create does, the update its two work
    packages too (#277 area 9), and the rescheduling report in full."""
    fake = _Fake(EMBEDDED)
    created = await tool_text(
        "create_work_package_relation", fake, from_id=5, to_id=6, type="follows"
    )
    assert created == (
        "✅ Relation created successfully!\n\n**ID**: #77\n" + DETAILS + UNMOVED
    )
    got = await tool_text("get_work_package_relation", fake, relation_id=77)
    assert got == "✅ **Relation #77**\n\n" + DETAILS
    updated = await tool_text(
        "update_work_package_relation", fake, relation_id=77, lag=4
    )
    assert updated == "✅ Relation #77 updated successfully!\n\n" + DETAILS + UNMOVED
    # Without lag nothing can move, and nothing is checked.
    described = await tool_text(
        "update_work_package_relation", fake, relation_id=77, description="d"
    )
    assert described == "✅ Relation #77 updated successfully!\n\n" + DETAILS
    deleted = await tool_text("delete_work_package_relation", fake, relation_id=77)
    assert deleted == "✅ Relation #77 deleted successfully\n" + UNMOVED


def _detail_arguments(tool, answer):
    """A call of ``tool`` that answers with ``answer``, the relation as
    stored; an update without lag, so nothing is checked."""
    if tool == "create_work_package_relation":
        return {"from_id": 5, "to_id": 6, "type": answer["type"]}
    if tool == "update_work_package_relation":
        return {"relation_id": answer["id"], "description": "d"}
    return {"relation_id": answer["id"]}


@pytest.mark.parametrize(
    "tool",
    [
        "create_work_package_relation",
        "get_work_package_relation",
        "update_work_package_relation",
    ],
)
async def test_a_detail_prints_its_ends_and_description_as_sent(tool_text, tool):
    """A subject and the description keep their line breaks; an end without
    a subject reads "Unknown"; a lag of 0 is printed (#193)."""
    odd = await tool_text(tool, _Fake(ODD), **_detail_arguments(tool, ODD))
    assert (
        "**Type**: follows\n**From**: New\nsubject (#5)\n**To**: Unknown (#6)\n"
        "**Lag**: 0 working days\n**Description**:  \n"
    ) in odd, odd
    broken = await tool_text(tool, _Fake(BROKEN), **_detail_arguments(tool, BROKEN))
    assert (
        "**Type**: relates\n**From**: Line\r\nbreaks (#7)\n**To**: Unknown (#8)\n"
        "**Description**: Two\nlines\n"
    ) in broken, broken
    assert "Lag" not in broken, broken


def _listing(elements, total=None):
    result = {"_embedded": {"elements": elements}, "count": len(elements)}
    if total is not None:
        result["total"] = total

    class Listing(FakeOpenProject):
        async def list_work_package_relations(self, filters):
            return result

    return Listing([])


async def test_the_list_says_it_is_whole(tool_text):
    """Each relation on its lines, its subjects and description on one line
    (#423), none for a description of whitespace only; then the footer,
    which says the list is whole (#368)."""
    elements = [hal.relation(77, kind="follows", lag=2), ODD, BROKEN]
    text = await tool_text(
        "list_work_package_relations", _listing(elements), work_package_id=5
    )
    assert text == (
        "✅ **Relations for Work Package #5 (3):**\n\n"
        "**Relation #77**\n"
        "  Type: follows\n"
        "  From: Write release notes (#2)\n"
        "  To: Calibrate laser module (#1)\n"
        "  Lag: 2 working days\n\n"
        "**Relation #78**\n"
        "  Type: follows\n"
        "  From: New subject (#5)\n"
        "  To: Unknown (#6)\n"
        "  Lag: 0 working days\n\n"
        "**Relation #79**\n"
        "  Type: relates\n"
        "  From: Line breaks (#7)\n"
        "  To: Unknown (#8)\n"
        "  Description: Two lines\n\n"
        "\n📄 **Pagination**: Showing 1-3 of 3 relations total: the whole list\n"
    )


async def test_a_list_of_one_says_so_in_the_singular(tool_text):
    """The heading and the footer count one relation in the singular
    (#418)."""
    text = await tool_text(
        "list_work_package_relations",
        _listing([hal.relation(80)]),
        work_package_id=5,
    )
    assert text.startswith("✅ **Relation for Work Package #5 (1):**\n\n"), text
    assert text.endswith(
        "\n📄 **Pagination**: Showing 1-1 of 1 relation total: the whole list\n"
    ), text


async def test_a_cut_list_warns_and_gives_its_total(tool_text):
    text = await tool_text(
        "list_work_package_relations",
        _listing([hal.relation(80)], total=478),
        work_package_id=5,
    )
    assert (
        "✅ **Relation for Work Package #5 (1):**\n\n"
        "⚠️ Showing 1 of 478 relations: the list was cut at the safety limit.\n\n"
        "**Relation #80**\n"
    ) in text, text
    assert text.endswith("\n📄 **Pagination**: Showing 1-1 of 478 relations total\n")


async def test_an_empty_list_says_so(tool_text):
    text = await tool_text(
        "list_work_package_relations", _listing([]), work_package_id=5
    )
    assert text == "Work package #5 has no relations."


@pytest.mark.parametrize(
    ("total", "footer"),
    [
        (3, "\n📄 **Pagination**: offset 40 is past the end (3 relations total)\n"),
        (1, "\n📄 **Pagination**: offset 40 is past the end (1 relation total)\n"),
    ],
    ids=["several", "one"],
)
def test_a_page_past_the_end_gives_the_total_and_the_notices(total, footer):
    """list_work_package_relations reads the whole list today and sends no
    notice; the renderer prints both, as every list does."""
    page = Page(
        offset=40,
        count=0,
        total=total,
        total_exact=True,
        next_offset=None,
        truncated=False,
    )
    notice = Notice(code="example", field=None, message="Read this first.")
    result = RelationList(work_package_id=5, items=[], page=page, notices=[notice])
    assert render(result) == (
        "✅ No relations for work package #5 on this page.\n"
        + footer
        + "\n⚠️ Read this first.\n"
    )


def test_a_page_with_more_after_it_gives_the_next_offset():
    relation = relations_mapping.relation(hal.relation(80))
    page = Page(
        offset=20,
        count=1,
        total=41,
        total_exact=True,
        next_offset=21,
        truncated=False,
    )
    result = RelationList(work_package_id=5, items=[relation], page=page, notices=[])
    assert render(result).endswith(
        "\n📄 **Pagination**: Showing 21-21 of 41 relations total\n"
        "   Use `offset=21` to see the next page\n"
    )


async def test_the_list_publishes_its_work_package_and_page(call_tool):
    class Listing(FakeOpenProject):
        async def list_work_package_relations(self, filters):
            return hal.collection([hal.relation(77, kind="follows", lag=2)], total=3)

    result = await call_tool(
        "list_work_package_relations", {"work_package_id": 1}, Listing([])
    )
    data = result.structured_content
    assert data["work_package_id"] == 1
    assert data["page"] == {
        "offset": 0,
        "count": 1,
        "total": 3,
        "total_exact": True,
        "next_offset": None,
        "truncated": True,
    }
    assert data["items"] == [
        {
            "id": 77,
            "type": "follows",
            "from_work_package": {"id": 2, "name": "Write release notes"},
            "to_work_package": {"id": 1, "name": "Calibrate laser module"},
            "lag": 2,
            "description": None,
        }
    ]


async def test_a_write_publishes_what_was_rescheduled(call_tool):
    fake = ToolFake(list(chain().wps.values()), chain().relations)
    fake.on_write = lambda: fake.move(7, startDate="2027-01-11")
    result = await call_tool(
        "create_work_package_relation",
        {"from_id": 7, "to_id": 1, "type": "follows"},
        fake,
    )
    data = result.structured_content
    assert (data["from_work_package"], data["to_work_package"]) == (
        {"id": 7, "name": "X"},
        {"id": 1, "name": "A"},
    )
    assert data["rescheduled"] == {
        "work_packages": [
            {
                "work_package": {"id": 7, "name": "X"},
                "changes": [
                    {
                        "field": "start_date",
                        "before": "2026-12-01",
                        "after": "2027-01-11",
                    }
                ],
            }
        ],
        "checked": 1,
        "complete": True,
        "error": None,
    }
    relates = await call_tool(
        "create_work_package_relation",
        {"from_id": 7, "to_id": 1, "type": "relates"},
        ToolFake(list(chain().wps.values()), chain().relations),
    )
    assert relates.structured_content["rescheduled"] is None


async def test_a_delete_publishes_its_id(call_tool):
    fake = ToolFake(list(chain().wps.values()), chain().relations)
    fake.on_write = lambda: fake.move(2, scheduleManually=True)
    result = await call_tool("delete_work_package_relation", {"relation_id": 10}, fake)
    data = result.structured_content
    assert data["id"] == 10
    assert data["rescheduled"]["work_packages"] == [
        {
            "work_package": {"id": 2, "name": "B"},
            "changes": [{"field": "schedule_manually", "before": False, "after": True}],
        }
    ]


# --- strict reads (#277, Q5 (a) and Q6 (a)) -----------------------------------------


def _without(side):
    rel = hal.relation(81, embedded=True)
    del rel["_links"][side], rel["_embedded"][side]
    return rel


@pytest.mark.parametrize("side", ["from", "to"])
async def test_a_relation_without_an_end_is_an_internal_error(tool_text, side):
    """OpenProject 15-18 link both work packages of every relation, and show
    a relation only when the API key sees both: one without them is no
    answer op-mcp can read."""
    fake = _Fake(_without(side))
    with pytest.raises(ToolError, match=r"^Internal error: ") as caught:
        await tool_text("get_work_package_relation", fake, relation_id=81)
    assert f"the relation has no '{side}' work package" in str(caught.value)


async def test_a_create_whose_answer_cant_be_read_says_it_was_created(tool_text):
    fake = _Fake(_without("to"))
    with pytest.raises(ToolError) as caught:
        await tool_text(
            "create_work_package_relation", fake, from_id=5, to_id=6, type="relates"
        )
    assert str(caught.value).startswith(
        "Internal error: OpenProject created relation #81 between work packages "
        "#5 and #6, but op-mcp couldn't read its answer ("
    )
    assert str(caught.value).endswith(
        "Look for it with list_work_package_relations (work_package_id=5) before "
        "retrying."
    )


async def test_an_update_whose_answer_cant_be_read_says_it_was_updated(tool_text):
    fake = _Fake({**_without("from"), "type": None})
    with pytest.raises(ToolError) as caught:
        await tool_text(
            "update_work_package_relation", fake, relation_id=81, description="d"
        )
    assert str(caught.value).startswith(
        "Internal error: OpenProject updated relation #81, but op-mcp couldn't "
        "read its answer ("
    )
    assert "Check it with get_work_package_relation (relation_id=81)" in str(
        caught.value
    )


def test_an_end_is_read_from_the_embedded_work_package_first():
    assert relations_mapping.end(ODD, "from") == Ref(id=5, name="New\nsubject")
    assert relations_mapping.end(ODD, "to") == Ref(id=6, name=None)
    undisclosed = {
        "_links": {"from": {"href": "urn:openproject-org:api:v3:undisclosed"}}
    }
    assert relations_mapping.end(undisclosed, "from") == Ref(id=None, name=None)
    unread = {
        "_embedded": {"from": {"id": "²", "subject": "A"}},
        "_links": {"from": {"href": "/api/v3/work_packages/9", "title": "B"}},
    }
    assert relations_mapping.end(unread, "from") == Ref(id=9, name="B")
