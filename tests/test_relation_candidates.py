"""list_relation_candidates (#241): the work packages a new relation from a
work package may point to. Network-free.

OpenProject 15-18 answer GET /work_packages/{id}/available_relation_candidates
with a work package collection, ordered by ID, whose work packages link
their type, status and project. It takes the relation ``type`` (every type
create_work_package_relation takes, the reverse ones too), a ``query``
matched against the subject, the ID and the project's name, and refuses a
blank one (400, "Autocomplete can't be blank."); ``offset`` is its page
number (checked live on 18.0.2, and recorded on 15-18).
"""

import copy
import json

import pytest
from fastmcp.exceptions import ToolError
from pydantic import ValidationError
from result_cases import FIXTURES, VERSIONS, load
from tool_args import validate_args

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.mapping import relations as relations_mapping
from openproject_mcp.tools import relations as relation_tools
from openproject_mcp.tools.relations import RelationType


def _candidate(wp_id, subject, *, display_id=None, project=(3, "Optics")):
    links = {
        "self": {"href": f"/api/v3/work_packages/{wp_id}", "title": subject},
        "type": {"href": "/api/v3/types/1", "title": "Task"},
        "status": {"href": "/api/v3/statuses/2", "title": "In progress"},
        "project": {
            "href": f"/api/v3/projects/{project[0]}",
            "title": project[1],
        },
    }
    body = {"_type": "WorkPackage", "id": wp_id, "subject": subject, "_links": links}
    if display_id is not None:
        body["displayId"] = display_id
    return body


def _collection(elements, total=None, page_size=20, offset=1):
    return {
        "_type": "WorkPackageCollection",
        "total": len(elements) if total is None else total,
        "count": len(elements),
        "pageSize": page_size,
        "offset": offset,
        "_embedded": {"elements": copy.deepcopy(elements)},
    }


class _Candidates:
    """Answers list_relation_candidates with one page per OpenProject page
    number, or raises ``error``."""

    def __init__(self, pages=None, error=None):
        self.pages, self.error = pages or {}, error
        self.calls = []

    async def list_relation_candidates(
        self, work_package_id, relation_type, query=None, offset=None, page_size=None
    ):
        self.calls.append((work_package_id, relation_type, query, offset, page_size))
        if self.error:
            raise self.error
        return copy.deepcopy(self.pages.get(offset, _collection([])))


async def test_the_candidates_are_listed_with_the_relation_they_would_make(
    tool_text,
):
    """The heading names the relation and the query, each candidate its ID
    (a project-based one first), subject, type, status and project by name
    and ID; a subject that could read as list syntax is quoted (#463), one
    with a line break on one line (#423); and the footer says the list is
    whole."""
    client = _Candidates(
        {
            1: _collection(
                [
                    _candidate(41, "Calibrate the bench", display_id="BENCH-41"),
                    _candidate(45, "Order\noptics **now**", project=(7, "Lab move")),
                ]
            )
        }
    )
    text = await tool_text(
        "list_relation_candidates",
        client,
        work_package_id=38,
        type="follows",
        query="bench",
    )
    assert text == (
        "✅ **Candidates for \"#38 follows <candidate>\"** matching 'bench': "
        "2 candidates\n\n"
        "- **BENCH-41 (#41)**: Calibrate the bench\n"
        "  Type: Task (ID: 1)\n"
        "  Status: In progress (ID: 2)\n"
        "  Project: Optics (ID: 3)\n"
        '- **#45**: "Order optics **now**"\n'
        "  Type: Task (ID: 1)\n"
        "  Status: In progress (ID: 2)\n"
        "  Project: Lab move (ID: 7)\n"
        "\n📄 **Pagination**: Showing 1-2 of 2 candidates total: the whole list\n"
    )
    assert client.calls == [(38, "follows", "bench", 1, 20)]


async def test_the_candidates_are_published(call_tool):
    client = _Candidates({1: _collection([_candidate(41, "Bench", display_id="41")])})
    result = await call_tool(
        "list_relation_candidates",
        {"work_package_id": 38, "type": "relates"},
        client,
    )
    data = result.structured_content
    assert data["work_package_id"] == 38
    assert data["type"] == "relates"
    assert data["query"] is None
    assert data["items"] == [
        {
            "id": 41,
            "display_id": "41",
            "subject": "Bench",
            "type": {"id": 1, "name": "Task"},
            "status": {"id": 2, "name": "In progress"},
            "project": {"id": 3, "name": "Optics"},
        }
    ]
    assert data["page"] == {
        "offset": 0,
        "count": 1,
        "total": 1,
        "total_exact": True,
        "next_offset": None,
        "truncated": False,
    }
    assert data["notices"] == []
    assert client.calls == [(38, "relates", None, 1, 20)]


async def test_a_page_gives_the_next_offset(call_tool, tool_text):
    """offset is an item index: offset 2 with page_size 2 is OpenProject's
    page 2, and the answer gives the next page's offset."""
    elements = [_candidate(i, f"WP {i}") for i in (50, 51)]
    client = _Candidates({2: _collection(elements, total=5, page_size=2, offset=2)})
    arguments = {"work_package_id": 38, "type": "blocks", "offset": 2, "page_size": 2}
    result = await call_tool("list_relation_candidates", arguments, client)
    assert result.structured_content["page"]["next_offset"] == 4
    assert client.calls == [(38, "blocks", None, 2, 2)]
    text = await tool_text("list_relation_candidates", client, **arguments)
    assert text.startswith(
        '✅ **Candidates for "#38 blocks <candidate>"**: 5 candidates'
    )
    assert "Showing 3-4 of 5 candidates" in text
    assert "offset=4" in text


async def test_none_found(tool_text):
    text = await tool_text(
        "list_relation_candidates",
        _Candidates(),
        work_package_id=38,
        type="partof",
        query="nothing",
    )
    assert text == (
        "No work package can complete \"#38 partof <candidate>\" matching 'nothing'."
    )


async def test_one_candidate_in_the_singular(tool_text):
    client = _Candidates({1: _collection([_candidate(41, "Bench")])})
    text = await tool_text(
        "list_relation_candidates", client, work_package_id=38, type="relates"
    )
    assert text.startswith(
        '✅ **Candidates for "#38 relates <candidate>"**: 1 candidate\n'
    )
    assert text.endswith("Showing 1-1 of 1 candidate total: the whole list\n")


async def test_a_page_past_the_end_gives_the_total(tool_text):
    client = _Candidates({3: _collection([], total=5, page_size=20, offset=3)})
    text = await tool_text(
        "list_relation_candidates",
        client,
        work_package_id=38,
        type="relates",
        offset=40,
    )
    assert text.startswith(
        '✅ **Candidates for "#38 relates <candidate>"**: 5 candidates'
    )
    assert "5 candidates total" in text


@pytest.mark.parametrize("relation_type", RelationType.__args__)
async def test_every_relation_type_is_sent_as_given(tool_text, relation_type):
    """Every type create_work_package_relation takes, the reverse ones too:
    OpenProject 15-18 take each as the relatable filter's operator."""
    client = _Candidates()
    await tool_text(
        "list_relation_candidates", client, work_package_id=38, type=relation_type
    )
    assert client.calls[0][1] == relation_type


async def test_a_blank_query_is_refused_before_asking(tool_text):
    """OpenProject refuses a blank query with "Autocomplete can't be blank."
    (400): the tool says what to do instead, and sends nothing."""
    client = _Candidates()
    with pytest.raises(ToolError) as caught:
        await tool_text(
            "list_relation_candidates",
            client,
            work_package_id=38,
            type="relates",
            query="   ",
        )
    assert str(caught.value) == (
        "Invalid input: Failed to list relation candidates of work package #38: "
        "query is blank: give text to match, or omit it to list every candidate"
    )
    assert client.calls == []


@pytest.mark.parametrize(
    "arguments",
    [
        {"query": ""},
        {"type": "parent"},
        {"type": "unknown"},
        {"offset": -1},
        {"page_size": 0},
        {"page_size": 101},
    ],
)
def test_the_schema_refuses(arguments):
    with pytest.raises(ValidationError):
        validate_args(
            relation_tools.list_relation_candidates,
            **{"work_package_id": 38, "type": "relates", **arguments},
        )


async def test_a_direct_call_checks_the_page_size():
    with pytest.raises(Exception, match="page_size must be between 1 and 100"):
        await relation_tools.list_relation_candidates(
            work_package_id=38, type="relates", page_size=500, client=_Candidates()
        )


@pytest.mark.parametrize(
    "status, category",
    [(404, "Not found"), (400, "Invalid input"), (403, "Access denied")],
)
async def test_an_error_keeps_its_category(tool_text, status, category):
    client = _Candidates(error=OpenProjectAPIError(status, "refused"))
    with pytest.raises(ToolError, match=rf"^{category}: "):
        await tool_text(
            "list_relation_candidates", client, work_package_id=38, type="relates"
        )


def test_a_candidate_without_its_project_is_an_error():
    """The mapping is strict (#277, Q6 (a)): OpenProject 15-18 link every
    work package's type, status and project."""
    candidate = _candidate(41, "Bench")
    del candidate["_links"]["project"]
    with pytest.raises(ValueError, match="'project'"):
        relations_mapping.relation_candidate(candidate)


def test_the_display_id_is_read_as_text():
    """displayId is a string on 17.4+ ("51", or "BENCH-41" where the
    instance uses project-based IDs; every recorded response), and absent
    before; a number is read as text too (``mapping.work_packages``)."""
    for sent, read in (("BENCH-41", "BENCH-41"), ("41", "41"), (41, "41")):
        candidate = relations_mapping.relation_candidate(
            _candidate(41, "Bench", display_id=sent)
        )
        assert candidate.display_id == read
    assert (
        relations_mapping.relation_candidate(_candidate(41, "Bench")).display_id is None
    )


@pytest.mark.parametrize("version", VERSIONS)
def test_the_recorded_candidates_map_on_every_major(version):
    """The recorded "follows" candidates of the relations' predecessor
    (record_fixtures.py): the successor follows it and the other work
    package relates to it, so only the unrelated one is left."""
    body = load(version, "relation_candidates")
    assert body is not None, f"no relation_candidates recorded for {version}"
    result = relations_mapping.relation_candidate_list(
        body, 0, work_package_id=1, relation_type="follows", query="Contract relation"
    )
    assert [item.subject for item in result.items] == ["Contract relation candidate"]
    (item,) = result.items
    assert item.type.name and item.status.name and item.project.name
    assert result.page.total == 1 and result.page.next_offset is None


@pytest.mark.parametrize("version", VERSIONS)
def test_a_blank_query_was_refused_on_every_major(version):
    """Why the tool refuses a blank query itself: OpenProject 15-18 answer
    400 InvalidQuery."""
    path = FIXTURES / version / "error_400_relation_candidates_blank_query.json"
    recorded = json.loads(path.read_text(encoding="utf-8"))
    assert recorded["status"] == 400
    assert recorded["body"]["errorIdentifier"].endswith(":InvalidQuery")
