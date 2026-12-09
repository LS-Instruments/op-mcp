"""Unit tests for the work package relation tools (openproject_mcp/tools/relations.py). Network-free."""

import json

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal

from openproject_mcp.api.errors import OpenProjectAPIError, TransportError
from openproject_mcp.server import mcp

# A relation as OpenProject 15-18 answer a create, a get and an update: both
# work packages linked and embedded (hal.relation).
RELATION = hal.relation(
    77, kind="follows", lag=2, description="Wait for calibration", embedded=True
)
# The same relation in a list, which only links the work packages.
LISTED = hal.relation(77, kind="follows", lag=2, description="Wait for calibration")


class FakeClient:
    """Records the calls the relation tools make and returns canned responses."""

    def __init__(self, response=None, error=None, answers=None):
        self.response = response
        self.error = error
        # Per call name: a response, or an exception to raise. Overrides
        # response and error for that call.
        self.answers = answers or {}
        self.calls = []

    async def _answer(self, name, *args):
        self.calls.append((name, *args))
        if name in self.answers:
            answer = self.answers[name]
            if isinstance(answer, Exception):
                raise answer
            return answer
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

    async def get_work_packages(self, filters=None, offset=None, page_size=None):
        """The rescheduling check's read (#176), not recorded: no work package
        the API key can see depends on the relation's successor."""
        return hal.collection([])


@pytest.fixture
def fakes():
    """The fake clients a test installed, the last one in use."""
    return []


@pytest.fixture
def use(fakes):
    """Install a new fake client: the relation tools ``call`` makes use it."""

    def install(**kwargs):
        fake = FakeClient(**kwargs)
        fakes.append(fake)
        return fake

    return install


@pytest.fixture
def call(tool_text, fakes):
    """Call a relation tool over MCP with the fake client last installed."""

    async def run(name, **arguments):
        return await tool_text(name, fakes[-1], **arguments)

    return run


# --- create ------------------------------------------------------------------------


async def test_create_sends_all_fields_and_formats_result(use, call):
    fake = use(response=RELATION)

    text = await call(
        "create_work_package_relation",
        from_id=2,
        to_id=1,
        type="follows",
        lag=2,
        description="Wait for calibration",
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
    assert "**Lag**: 2 working days" in text
    assert "**Description**: Wait for calibration" in text


async def test_create_minimal_omits_optional_fields(use, call):
    fake = use(
        response=hal.relation(5, (3, "Order parts"), (4, "Assemble"), embedded=True)
    )

    text = await call(
        "create_work_package_relation", from_id=3, to_id=4, type="relates"
    )

    assert fake.calls == [("create", {"from_id": 3, "to_id": 4, "type": "relates"})]
    assert "**ID**: #5" in text
    assert "**From**: Order parts (#3)\n**To**: Assemble (#4)\n" in text
    assert "**Lag**" not in text and "**Description**" not in text


async def test_create_keeps_zero_lag(use, call):
    # "3 precedes 4" is stored as "4 follows 3" (#172).
    fake = use(
        response=hal.relation(
            5, (4, "Assemble"), (3, "Order parts"), "follows", lag=0, embedded=True
        )
    )

    text = await call(
        "create_work_package_relation", from_id=3, to_id=4, type="precedes", lag=0
    )

    assert fake.calls[0][1]["lag"] == 0
    assert "**Lag**: 0 working days" in text  # 0 is shown, unlike no lag (#193)


# --- lag: 0, positive and not reported, in every answer (#193) ----------------------

# OpenProject 17.9 returns lag 0 once a lag of 0 is set, null for a
# precedes/follows relation created without one, and leaves lag out of the
# other types.
LAG_CASES = [
    pytest.param({"lag": 0}, "0 working days", id="zero"),
    pytest.param({"lag": 4}, "4 working days", id="positive"),
    pytest.param({"lag": 1}, "1 working day", id="one"),
    pytest.param({"lag": -1}, "-1 working day", id="minus one"),
    pytest.param({"lag": -3}, "-3 working days", id="negative"),
    pytest.param({"lag": None}, None, id="null"),
    pytest.param({}, None, id="missing"),
]


async def _answers(use, call, lag_field):
    rel = {**hal.relation(12, (1, "Assemble"), (2, "Order parts")), **lag_field}
    rel["type"] = "follows"
    use(response=rel)
    created = await call(
        "create_work_package_relation", from_id=1, to_id=2, type="follows"
    )
    got = await call("get_work_package_relation", relation_id=12)
    updated = await call(
        "update_work_package_relation", relation_id=12, description="d"
    )
    use(response={"_embedded": {"elements": [rel]}})
    listed = await call("list_work_package_relations", work_package_id=1)
    return created, got, updated, listed


@pytest.mark.parametrize("lag_field,shown", LAG_CASES)
async def test_lag_line_in_every_answer(use, call, lag_field, shown):
    created, got, updated, listed = await _answers(use, call, lag_field)

    for text in (created, got, updated):
        if shown is None:
            assert "**Lag**" not in text, text
        else:
            assert f"**Lag**: {shown}\n" in text, text
    if shown is None:
        assert "Lag:" not in listed, listed
    else:
        assert f"  Lag: {shown}\n" in listed, listed


async def test_update_to_zero_lag_shows_it(use, call):
    """update_work_package_relation(lag=0) answers with the 0 it set (#193)."""
    use(response=hal.relation(77, kind="follows", lag=0, embedded=True))
    text = await call("update_work_package_relation", relation_id=77, lag=0)
    assert "**Lag**: 0 working days\n" in text


# --- list --------------------------------------------------------------------------


async def test_list_filters_by_involved_work_package(use, call):
    fake = use(response={"total": 1, "count": 1, "_embedded": {"elements": [LISTED]}})

    text = await call("list_work_package_relations", work_package_id=2)

    ((name, filters),) = fake.calls
    assert name == "list"
    assert json.loads(filters) == [{"involved": {"operator": "=", "values": ["2"]}}]
    assert text.startswith("✅ **Relation for Work Package #2 (1):**")
    assert "**Relation #77**" in text
    assert "Type: follows" in text
    assert "From: Write release notes (#2)" in text
    assert "To: Calibrate laser module (#1)" in text
    assert "Lag: 2 working days" in text
    assert "Description: Wait for calibration" in text
    assert "⚠️" not in text


async def test_list_relation_without_embedded_parts(use, call):
    blocks = hal.relation(9, (4, "Order parts"), (5, "Assemble"), "blocks")
    use(response={"_embedded": {"elements": [blocks]}})

    text = await call("list_work_package_relations", work_package_id=4)

    assert "**Relation #9**" in text
    assert "Type: blocks" in text
    assert "  From: Order parts (#4)\n  To: Assemble (#5)\n" in text
    assert "Lag:" not in text and "Description:" not in text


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


async def test_list_shows_linked_work_packages(use, call):
    """The relation list doesn't embed from/to: read them from the links (#172)."""
    use(response={"_embedded": {"elements": [LINKED_RELATION]}})

    text = await call("list_work_package_relations", work_package_id=39)

    assert "Type: follows" in text
    assert "  From: Assemble (#40)\n" in text
    assert "  To: Order parts (#39)\n" in text


async def test_get_and_create_show_linked_work_packages(use, call):
    use(response=LINKED_RELATION)
    got = await call("get_work_package_relation", relation_id=10)
    created = await call(
        "create_work_package_relation", from_id=39, to_id=40, type="relates"
    )
    for text in (got, created):
        assert "**From**: Assemble (#40)" in text
        assert "**To**: Order parts (#39)" in text


async def test_link_without_title_shows_unknown(use, call):
    rel = hal.relation(4, (7, "x"), (8, "Other"))
    del rel["_links"]["from"]["title"]
    use(response={"_embedded": {"elements": [rel]}})
    text = await call("list_work_package_relations", work_package_id=7)
    assert "  From: Unknown (#7)\n" in text
    assert "  To: Other (#8)\n" in text


@pytest.mark.parametrize("response", [{}, {"_embedded": {"elements": []}}])
async def test_list_empty(use, call, response):
    use(response=response)
    text = await call("list_work_package_relations", work_package_id=8)
    assert text == "Work package #8 has no relations."


async def test_list_warns_when_truncated(use, call):
    use(response={"total": 478, "count": 1, "_embedded": {"elements": [LISTED]}})
    text = await call("list_work_package_relations", work_package_id=2)
    assert "⚠️ Showing 1 of 478 relations" in text


# --- get ---------------------------------------------------------------------------


async def test_get_formats_relation(use, call):
    fake = use(response=RELATION)

    text = await call("get_work_package_relation", relation_id=77)

    assert fake.calls == [("get", 77)]
    assert text.startswith("✅ **Relation #77**")
    assert "**From**: Write release notes (#2)" in text
    assert "**To**: Calibrate laser module (#1)" in text
    assert "**Lag**: 2 working days" in text
    assert "**Description**: Wait for calibration" in text


async def test_get_minimal(use, call):
    use(response=hal.relation(3, embedded=True))
    text = await call("get_work_package_relation", relation_id=3)
    assert "**Type**: relates" in text
    assert "**Lag**" not in text and "**Description**" not in text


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
async def test_update_sends_given_fields(use, call, kwargs, sent):
    fake = use(
        response=hal.relation(77, kind="follows", lag=3, description="x", embedded=True)
    )

    text = await call("update_work_package_relation", relation_id=77, **kwargs)

    # A new lag can reschedule: the relation is read first to find its
    # successor (#176), which no work package depends on.
    read_first = [("get", 77)] if "lag" in kwargs else []
    assert fake.calls == [*read_first, ("update", 77, sent)]
    assert text.startswith("✅")
    assert "Relation #77 updated" in text
    assert "**Type**: follows" in text
    assert "**Lag**: 3 working days" in text
    assert "**Description**: x" in text


async def test_update_without_fields_is_rejected_before_calling(use, call):
    fake = use(response={})
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await call("update_work_package_relation", relation_id=77)
    assert str(caught.value) == (
        "Invalid input: Failed to update relation: no field to update: pass at "
        "least one of lag, description"
    )
    assert fake.calls == []


# --- delete ------------------------------------------------------------------------


async def test_delete(use, call):
    fake = use(response=True)
    text = await call("delete_work_package_relation", relation_id=12)
    assert fake.calls == [("get", 12), ("delete", 12)]
    assert text.startswith("✅")
    assert "#12" in text


# The refused delete is reported once, not wrapped a second time.
async def test_delete_refused(use, call):
    fake = use(response=False)
    with pytest.raises(ToolError, match=r"^OpenProject error: ") as caught:
        await call("delete_work_package_relation", relation_id=12)
    assert fake.calls == [("get", 12), ("delete", 12)]
    assert str(caught.value) == "OpenProject error: Failed to delete relation #12"


# --- errors ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "tool,arguments,message",
    [
        (
            "create_work_package_relation",
            {"from_id": 2, "to_id": 1, "type": "follows"},
            "Failed to create relation",
        ),
        (
            "list_work_package_relations",
            {"work_package_id": 2},
            "Failed to list relations",
        ),
        (
            "get_work_package_relation",
            {"relation_id": 1},
            "Failed to get relation",
        ),
        (
            "update_work_package_relation",
            {"relation_id": 1, "lag": 1},
            "Failed to update relation",
        ),
        (
            "delete_work_package_relation",
            {"relation_id": 1},
            "Failed to delete relation",
        ),
    ],
)
async def test_client_errors_become_tool_errors(use, call, tool, arguments, message):
    use(error=OpenProjectAPIError(404, "API Error 404: not found"))
    with pytest.raises(ToolError, match=r"^Not found: ") as caught:
        await call(tool, **arguments)
    text = str(caught.value)
    assert message in text
    assert "API Error 404: not found" in text


# --- a 422 when the two work packages are already related (#238) -----------------

# OpenProject allows one relation per pair and rejects a second one with a 422
# that doesn't say so. The message (in the server's language) is not matched.
CIRCULAR = OpenProjectAPIError(
    422,
    "API Error 422: This relation would create a circular dependency. "
    "[PropertyConstraintViolation, attribute: base]",
)
PLAIN = f"Invalid input: Failed to create relation: {CIRCULAR}"


def _linked(rel_id, kind, from_id, to_id):
    """A relation as GET /relations returns it: ends linked, not embedded."""
    return {
        "id": rel_id,
        "type": kind,
        "_links": {
            "from": {"href": f"/api/v3/work_packages/{from_id}", "title": "x"},
            "to": {"href": f"/api/v3/work_packages/{to_id}", "title": "y"},
        },
    }


def _listing(*rels):
    return {"total": len(rels), "count": len(rels), "_embedded": {"elements": rels}}


async def test_422_names_the_existing_relation(use, call):
    # "484 follows 483" exists; creating "483 relates 484" fails.
    fake = use(
        answers={
            "create": CIRCULAR,
            "list": _listing(
                _linked(12, "relates", 483, 900),  # another pair: not named
                _linked(66, "follows", 484, 483),
            ),
        }
    )
    with pytest.raises(ToolError) as caught:
        await call(
            "create_work_package_relation", from_id=483, to_id=484, type="relates"
        )

    text = str(caught.value)
    assert text.startswith(PLAIN + "\n\n"), text  # category and error unchanged
    assert "#483 and #484 are already related (relation #66: #484 follows #483)" in text
    assert "relation #12" not in text
    assert "update_work_package_relation" in text
    assert "delete_work_package_relation" in text
    # One lookup: the relations of from_id, filtered on the server.
    assert [call[0] for call in fake.calls] == ["create", "list"]
    assert json.loads(fake.calls[1][1]) == [
        {"involved": {"operator": "=", "values": ["483"]}}
    ]


async def test_422_names_every_relation_of_the_pair_as_stored(use, call):
    # "483 precedes 484" is stored as "484 follows 483" (#172): shown as stored.
    use(
        answers={
            "create": CIRCULAR,
            "list": _listing(
                _linked(66, "follows", 484, 483), _linked(67, "blocks", 483, 484)
            ),
        }
    )
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await call(
            "create_work_package_relation", from_id=484, to_id=483, type="follows"
        )
    assert "(relation #66: #484 follows #483; relation #67: #483 blocks #484)" in str(
        caught.value
    )


@pytest.mark.parametrize(
    "listing",
    [
        # A real cycle through another work package (483 -> 485 -> 484):
        # no relation joins the pair directly.
        pytest.param(
            _listing(
                _linked(70, "follows", 485, 483), _linked(71, "follows", 483, 900)
            ),
            id="chain",
        ),
        pytest.param(_listing(), id="no-relations"),
        pytest.param({}, id="empty-answer"),
    ],
)
async def test_422_without_a_relation_of_the_pair_keeps_the_plain_error(
    use, call, listing
):
    use(answers={"create": CIRCULAR, "list": listing})
    with pytest.raises(ToolError) as caught:
        await call(
            "create_work_package_relation", from_id=483, to_id=484, type="follows"
        )
    assert str(caught.value) == PLAIN


@pytest.mark.parametrize(
    "lookup_error",
    [
        TransportError("connection reset"),
        OpenProjectAPIError(500, "API Error 500: boom"),
        OpenProjectAPIError(403, "API Error 403: no"),
    ],
)
async def test_422_lookup_failure_keeps_the_plain_error(use, call, lookup_error):
    use(answers={"create": CIRCULAR, "list": lookup_error})
    with pytest.raises(ToolError) as caught:
        await call(
            "create_work_package_relation", from_id=483, to_id=484, type="relates"
        )
    assert str(caught.value) == PLAIN


@pytest.mark.parametrize(
    "error,category",
    [
        (OpenProjectAPIError(400, "API Error 400: bad"), "Invalid input"),
        (OpenProjectAPIError(404, "API Error 404: gone"), "Not found"),
    ],
)
async def test_other_errors_are_not_looked_into(use, call, error, category):
    fake = use(
        answers={"create": error, "list": _listing(_linked(66, "follows", 2, 1))}
    )
    with pytest.raises(ToolError, match=rf"^{category}: ") as caught:
        await call("create_work_package_relation", from_id=1, to_id=2, type="relates")
    assert "already related" not in str(caught.value)
    assert [call[0] for call in fake.calls] == ["create"]


# --- schema ------------------------------------------------------------------------


async def test_relation_type_lists_the_openproject_types():
    """The type is an enum of the API v3 relation types, both directions (#148)."""
    tool = await mcp.get_tool("create_work_package_relation")
    schema = tool.parameters["properties"]["type"]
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
