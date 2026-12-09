"""The relation tools' result models (#277 area 9, ADR 0002). Network-free.

Before they returned result models, the relation tools wrote their text with
utils.formatting's relation formatters and ended a write's answer with
services.rescheduling.report. The renderers write the same text, byte for
byte, for every answer these tests give (and for every recorded one:
tests/contract/test_contract.py), and the rescheduling report's result
(``rescheduling.outcome``) renders as ``report`` writes it.
"""

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal
from test_rescheduling import FakeOpenProject, ToolFake, _wp, chain

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.mapping import relations as relations_mapping
from openproject_mcp.presentation import rescheduling as rescheduling_text
from openproject_mcp.results import Ref
from openproject_mcp.results.rescheduling import Rescheduling, ScheduleChange
from openproject_mcp.services import rescheduling
from openproject_mcp.utils import formatting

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


@pytest.mark.parametrize("answer", ANSWERS.values(), ids=ANSWERS)
async def test_the_texts_are_todays(tool_text, answer):
    fake = _Fake(answer)
    rel_id = answer["id"]
    stored = await fake.get_work_package_relation(rel_id)
    kind = answer["type"]

    created = await tool_text(
        "create_work_package_relation", fake, from_id=5, to_id=6, type=kind
    )
    watched = await rescheduling.watch_relation(fake, kind, 5, 6)
    assert created == formatting.format_created_relation(
        answer, rel_id
    ) + await rescheduling.report(fake, watched)

    got = await tool_text("get_work_package_relation", fake, relation_id=rel_id)
    assert got == formatting.format_relation(stored)

    updated = await tool_text(
        "update_work_package_relation", fake, relation_id=rel_id, lag=4
    )
    watched = await rescheduling.watch_existing_relation(fake, rel_id)
    assert updated == formatting.format_updated_relation(
        answer, rel_id
    ) + await rescheduling.report(fake, watched)

    described = await tool_text(
        "update_work_package_relation", fake, relation_id=rel_id, description="d"
    )
    assert described == formatting.format_updated_relation(answer, rel_id)

    deleted = await tool_text("delete_work_package_relation", fake, relation_id=rel_id)
    watched = await rescheduling.watch_existing_relation(fake, rel_id)
    assert deleted == formatting.format_deleted_relation(
        rel_id
    ) + await rescheduling.report(fake, watched)


LISTS = {
    "the shapes": [hal.relation(77, kind="follows", lag=2), ODD, BROKEN],
    "one": [hal.relation(80)],
    "empty": [],
}


@pytest.mark.parametrize("elements", LISTS.values(), ids=LISTS)
@pytest.mark.parametrize("total", [None, 478], ids=["whole", "cut"])
async def test_the_list_text_is_todays(tool_text, elements, total):
    result = {"_embedded": {"elements": elements}, "count": len(elements)}
    if total is not None:
        result["total"] = total

    class Listing(FakeOpenProject):
        async def list_work_package_relations(self, filters):
            return result

    text = await tool_text(
        "list_work_package_relations", Listing([]), work_package_id=5
    )
    assert text == formatting.format_relation_list(result, 5)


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
