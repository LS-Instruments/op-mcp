"""Unit tests for the work package relation tools (openproject_mcp/tools/relations.py). Network-free."""

import json

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.tools import relations

RELATION = {
    "_type": "Relation",
    "id": 77,
    "type": "follows",
    "lag": 2,
    "description": "Wait for calibration",
    "_embedded": {
        "from": {"id": 2, "subject": "Write release notes"},
        "to": {"id": 1, "subject": "Calibrate laser module"},
    },
}


class FakeClient:
    """Records the calls the relation tools make and returns canned responses."""

    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    async def _answer(self, name, *args):
        self.calls.append((name, *args))
        if self.error:
            raise self.error
        return self.response

    async def create_work_package_relation(self, data):
        return await self._answer("create", data)

    async def list_work_package_relations(self, filters):
        return await self._answer("list", filters)

    async def get_work_package_relation(self, relation_id):
        return await self._answer("get", relation_id)

    async def update_work_package_relation(self, relation_id, data):
        return await self._answer("update", relation_id, data)

    async def delete_work_package_relation(self, relation_id):
        return await self._answer("delete", relation_id)


@pytest.fixture
def use(monkeypatch):
    def install(**kwargs):
        fake = FakeClient(**kwargs)
        monkeypatch.setattr(relations, "get_client", lambda: fake)
        return fake

    return install


# --- create ------------------------------------------------------------------------


async def test_create_sends_all_fields_and_formats_result(use):
    fake = use(response=RELATION)

    text = await relations.create_work_package_relation.fn(
        from_id=2, to_id=1, type="follows", lag=2, description="Wait for calibration"
    )

    assert fake.calls == [
        (
            "create",
            {
                "from_id": 2,
                "to_id": 1,
                "type": "follows",
                "lag": 2,
                "description": "Wait for calibration",
            },
        )
    ]
    assert text.startswith("✅")
    assert "**ID**: #77" in text
    assert "**Type**: follows" in text
    assert "**From**: Write release notes (#2)" in text
    assert "**To**: Calibrate laser module (#1)" in text
    assert "**Lag**: 2 days" in text
    assert "**Description**: Wait for calibration" in text


async def test_create_minimal_omits_optional_fields(use):
    fake = use(response={"id": 5, "type": "relates"})

    text = await relations.create_work_package_relation.fn(
        from_id=3, to_id=4, type="relates"
    )

    assert fake.calls == [("create", {"from_id": 3, "to_id": 4, "type": "relates"})]
    assert "**ID**: #5" in text
    assert "**From**" not in text and "**To**" not in text
    assert "**Lag**" not in text and "**Description**" not in text


async def test_create_keeps_zero_lag(use):
    fake = use(response={"id": 5, "type": "precedes", "lag": 0})

    text = await relations.create_work_package_relation.fn(
        from_id=3, to_id=4, type="precedes", lag=0
    )

    assert fake.calls[0][1]["lag"] == 0
    assert "**Lag**: 0 days" in text  # 0 is shown, unlike no lag (#193)


# --- lag: 0, positive and not reported, in every answer (#193) ----------------------

# OpenProject 17.9 returns lag 0 once a lag of 0 is set, null for a
# precedes/follows relation created without one, and leaves lag out of the
# other types.
LAG_CASES = [
    pytest.param({"lag": 0}, "0 days", id="zero"),
    pytest.param({"lag": 4}, "4 days", id="positive"),
    pytest.param({"lag": None}, None, id="null"),
    pytest.param({}, None, id="missing"),
]


async def _answers(use, lag_field):
    rel = {"id": 12, "type": "follows", **lag_field}
    use(response=rel)
    created = await relations.create_work_package_relation.fn(
        from_id=1, to_id=2, type="follows"
    )
    got = await relations.get_work_package_relation.fn(relation_id=12)
    updated = await relations.update_work_package_relation.fn(
        relation_id=12, description="d"
    )
    use(response={"_embedded": {"elements": [rel]}})
    listed = await relations.list_work_package_relations.fn(work_package_id=1)
    return created, got, updated, listed


@pytest.mark.parametrize("lag_field,shown", LAG_CASES)
async def test_lag_line_in_every_answer(use, lag_field, shown):
    created, got, updated, listed = await _answers(use, lag_field)

    for text in (created, got, updated):
        if shown is None:
            assert "**Lag**" not in text, text
        else:
            assert f"**Lag**: {shown}\n" in text, text
    if shown is None:
        assert "Lag:" not in listed, listed
    else:
        assert f"  Lag: {shown}\n" in listed, listed


async def test_update_to_zero_lag_shows_it(use):
    """update_work_package_relation(lag=0) answers with the 0 it set (#193)."""
    use(response={"id": 77, "type": "follows", "lag": 0})
    text = await relations.update_work_package_relation.fn(relation_id=77, lag=0)
    assert "**Lag**: 0 days\n" in text


# --- list --------------------------------------------------------------------------


async def test_list_filters_by_involved_work_package(use):
    fake = use(response={"total": 1, "count": 1, "_embedded": {"elements": [RELATION]}})

    text = await relations.list_work_package_relations.fn(work_package_id=2)

    ((name, filters),) = fake.calls
    assert name == "list"
    assert json.loads(filters) == [{"involved": {"operator": "=", "values": ["2"]}}]
    assert text.startswith("✅ **Relations for Work Package #2 (1):**")
    assert "**Relation #77**" in text
    assert "Type: follows" in text
    assert "From: Write release notes (#2)" in text
    assert "To: Calibrate laser module (#1)" in text
    assert "Lag: 2 days" in text
    assert "Description: Wait for calibration" in text
    assert "⚠️" not in text


async def test_list_relation_without_embedded_parts(use):
    use(response={"_embedded": {"elements": [{"id": 9, "type": "blocks"}]}})

    text = await relations.list_work_package_relations.fn(work_package_id=4)

    assert "**Relation #9**" in text
    assert "Type: blocks" in text
    assert "From:" not in text and "Lag:" not in text and "Description:" not in text


# What GET /relations returns on OpenProject 17.9: the work packages are only
# linked, not embedded, and "A precedes B" is stored as "B follows A" (#172).
LINKED_RELATION = {
    "_type": "Relation",
    "id": 10,
    "type": "follows",
    "lag": 0,
    "_links": {
        "self": {"href": "/api/v3/relations/10"},
        "from": {"href": "/api/v3/work_packages/40", "title": "Assemble"},
        "to": {"href": "/api/v3/work_packages/39", "title": "Order parts"},
    },
}


async def test_list_shows_linked_work_packages(use):
    """The relation list doesn't embed from/to: read them from the links (#172)."""
    use(response={"_embedded": {"elements": [LINKED_RELATION]}})

    text = await relations.list_work_package_relations.fn(work_package_id=39)

    assert "Type: follows" in text
    assert "  From: Assemble (#40)\n" in text
    assert "  To: Order parts (#39)\n" in text


async def test_get_and_create_show_linked_work_packages(use):
    use(response=LINKED_RELATION)
    got = await relations.get_work_package_relation.fn(relation_id=10)
    created = await relations.create_work_package_relation.fn(
        from_id=39, to_id=40, type="relates"
    )
    for text in (got, created):
        assert "**From**: Assemble (#40)" in text
        assert "**To**: Order parts (#39)" in text


async def test_link_without_title_shows_unknown(use):
    rel = {
        "id": 4,
        "type": "relates",
        "_links": {"from": {"href": "/api/v3/work_packages/7"}},
    }
    use(response={"_embedded": {"elements": [rel]}})
    text = await relations.list_work_package_relations.fn(work_package_id=7)
    assert "  From: Unknown (#7)\n" in text
    assert "To:" not in text


@pytest.mark.parametrize("response", [{}, {"_embedded": {"elements": []}}])
async def test_list_empty(use, response):
    use(response=response)
    text = await relations.list_work_package_relations.fn(work_package_id=8)
    assert text == "Work package #8 has no relations."


async def test_list_warns_when_truncated(use):
    use(response={"total": 478, "count": 1, "_embedded": {"elements": [RELATION]}})
    text = await relations.list_work_package_relations.fn(work_package_id=2)
    assert "⚠️ Showing 1 of 478 relations" in text


# --- get ---------------------------------------------------------------------------


async def test_get_formats_relation(use):
    fake = use(response=RELATION)

    text = await relations.get_work_package_relation.fn(relation_id=77)

    assert fake.calls == [("get", 77)]
    assert text.startswith("✅ **Relation #77**")
    assert "**From**: Write release notes (#2)" in text
    assert "**To**: Calibrate laser module (#1)" in text
    assert "**Lag**: 2 days" in text
    assert "**Description**: Wait for calibration" in text


async def test_get_minimal(use):
    use(response={"id": 3, "type": "relates"})
    text = await relations.get_work_package_relation.fn(relation_id=3)
    assert "**Type**: relates" in text
    assert "**From**" not in text and "**Lag**" not in text


# --- update ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs,sent",
    [
        ({"lag": 3}, {"lag": 3}),
        ({"lag": 0}, {"lag": 0}),
        ({"description": ""}, {"description": ""}),  # clearing is allowed
        ({"lag": 1, "description": "x"}, {"lag": 1, "description": "x"}),
    ],
)
async def test_update_sends_given_fields(use, kwargs, sent):
    fake = use(response={"id": 77, "type": "follows", "lag": 3, "description": "x"})

    text = await relations.update_work_package_relation.fn(relation_id=77, **kwargs)

    # A new lag can reschedule: the relation is read first to find its
    # successor (#176); this one has none to watch (no links).
    read_first = [("get", 77)] if "lag" in kwargs else []
    assert fake.calls == [*read_first, ("update", 77, sent)]
    assert text.startswith("✅")
    assert "Relation #77 updated" in text
    assert "**Type**: follows" in text
    assert "**Lag**: 3 days" in text
    assert "**Description**: x" in text


async def test_update_without_fields_is_rejected_before_calling(use):
    fake = use(response={})
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await relations.update_work_package_relation.fn(relation_id=77)
    assert "No fields provided" in str(caught.value)
    assert fake.calls == []


# --- delete ------------------------------------------------------------------------


async def test_delete(use):
    fake = use(response=True)
    text = await relations.delete_work_package_relation.fn(relation_id=12)
    assert fake.calls == [("get", 12), ("delete", 12)]
    assert text.startswith("✅")
    assert "#12" in text


# NOTE: fails against the #139 production change. delete_work_package_relation
# raises the "Failed to delete relation #12" ToolError inside its try block, and
# its `except Exception` wraps it a second time, so the client gets
# "OpenProject error: Failed to delete relation: OpenProject error: Failed to
# delete relation #12". Left failing on purpose; production must not double-wrap.
async def test_delete_refused(use):
    fake = use(response=False)
    with pytest.raises(ToolError, match=r"^OpenProject error: ") as caught:
        await relations.delete_work_package_relation.fn(relation_id=12)
    assert fake.calls == [("get", 12), ("delete", 12)]
    assert str(caught.value) == "OpenProject error: Failed to delete relation #12"


# --- errors ------------------------------------------------------------------------


# NOTE: the delete case fails against the #139 production change: the `except`
# of delete_work_package_relation always uses the "OpenProject error" category
# instead of tool_error(), so a 404 from OpenProject is not reported as
# "Not found" like the other relation tools do. Left failing on purpose.
@pytest.mark.parametrize(
    "call,message",
    [
        (
            lambda: relations.create_work_package_relation.fn(
                from_id=2, to_id=1, type="follows"
            ),
            "Failed to create relation",
        ),
        (
            lambda: relations.list_work_package_relations.fn(work_package_id=2),
            "Failed to list relations",
        ),
        (
            lambda: relations.get_work_package_relation.fn(relation_id=1),
            "Failed to get relation",
        ),
        (
            lambda: relations.update_work_package_relation.fn(relation_id=1, lag=1),
            "Failed to update relation",
        ),
        (
            lambda: relations.delete_work_package_relation.fn(relation_id=1),
            "Failed to delete relation",
        ),
    ],
)
async def test_client_errors_become_tool_errors(use, call, message):
    use(error=OpenProjectAPIError(404, "API Error 404: not found"))
    with pytest.raises(ToolError, match=r"^Not found: ") as caught:
        await call()
    text = str(caught.value)
    assert message in text
    assert "API Error 404: not found" in text


# --- schema ------------------------------------------------------------------------


def test_relation_type_lists_the_openproject_types():
    """The type is an enum of the API v3 relation types, both directions (#148)."""
    schema = relations.create_work_package_relation.parameters["properties"]["type"]
    assert schema["enum"] == [
        "relates",
        "duplicates",
        "duplicated",
        "blocks",
        "blocked",
        "precedes",
        "follows",
        "includes",
        "partof",
        "requires",
        "required",
    ]
    assert schema["description"]
