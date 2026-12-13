"""list_relation_candidates against a real OpenProject (#241).

The candidates of a new relation are those OpenProject would accept: not
the work package itself, nor one already related to it (one relation per
pair), nor its descendants, nor one the relation would close a cycle with.
The type is read as "work_package_id <type> candidate", the reverse types
too. Every word of a query must match: the subject or the project's name,
or "#" and a number the ID; offset is an item index over OpenProject's page
numbers. Checked on 18.0.2 by hand; CI
runs this on every supported major.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_relation_candidates.py -m integration -v
"""

import contextlib
import re
import secrets

import pytest

pytestmark = pytest.mark.integration


def _id(text: str) -> int:
    match = re.search(r"#(\d+)", text)
    assert match, f"no ID in {text!r}"
    return int(match.group(1))


def _candidates(text: str) -> list[int]:
    """The candidates' IDs, in the order listed: "- **#41**: ..." or
    "- **PROJ-41 (#41)**: ..."."""
    return [int(n) for n in re.findall(r"^- \*\*(?:.+ \()?#(\d+)\)?\*\*:", text, re.M)]


@pytest.fixture
async def chain(openproject_target, op_tool):
    """A, B, C, D and A's child, tagged so a query finds only them; A follows
    B, and B follows C (C -> B -> A)."""
    tag = f"[candidates {secrets.token_hex(3)}]"
    created: dict[str, int] = {}

    async def create(name: str, **extra) -> int:
        text = await op_tool(
            "create_work_package",
            project_id=openproject_target.project_id,
            subject=f"{tag} {name}",
            type_id=openproject_target.type_id,
            **extra,
        )
        created[name] = _id(text)
        return created[name]

    for name in ("A", "B", "C", "D"):
        await create(name if name != "D" else "Delta")
    created["D"] = created.pop("Delta")
    await create("A child", parent_id=created["A"])
    await op_tool(
        "create_work_package_relation",
        from_id=created["A"],
        to_id=created["B"],
        type="follows",
    )
    await op_tool(
        "create_work_package_relation",
        from_id=created["B"],
        to_id=created["C"],
        type="follows",
    )
    yield tag, created
    for wp_id in reversed(created.values()):
        with contextlib.suppress(Exception):  # best-effort cleanup
            await op_tool("delete_work_package", work_package_id=wp_id)


async def _listed(op_tool, wp_id: int, type: str, query: str, **paging) -> list[int]:
    text = await op_tool(
        "list_relation_candidates",
        work_package_id=wp_id,
        type=type,
        query=query,
        **paging,
    )
    return _candidates(text)


async def test_the_candidates_leave_out_what_openproject_would_refuse(op_tool, chain):
    tag, wp = chain
    a, b, c, d, child = (wp[name] for name in ("A", "B", "C", "D", "A child"))

    # relates: not A itself, not B (already related), not A's child.
    assert await _listed(op_tool, a, "relates", tag) == [c, d]
    # C follows X: not A or B, which already follow C (a cycle), nor A's
    # child, whose parent does.
    assert await _listed(op_tool, c, "follows", tag) == [d]
    # C precedes X: A and its child may come after C; B is related already.
    assert await _listed(op_tool, c, "precedes", tag) == [a, d, child]
    # A reverse type the other way round: A precedes X can't be C, which A
    # already comes after.
    assert await _listed(op_tool, a, "precedes", tag) == [d]


async def test_the_query_and_the_paging(op_tool, chain):
    tag, wp = chain
    a, c, d, child = (wp[name] for name in ("A", "C", "D", "A child"))

    # Every word must match: the tag and the subject's word, ignoring case,
    # or the tag and an ID that contains the number.
    assert await _listed(op_tool, c, "relates", f"{tag} delta") == [d]
    assert await _listed(op_tool, c, "relates", f"{tag} #{d}") == [d]

    first = await op_tool(
        "list_relation_candidates",
        work_package_id=c,
        type="precedes",
        query=tag,
        page_size=2,
    )
    assert _candidates(first) == [a, d]
    assert "offset=2" in first
    assert await _listed(op_tool, c, "precedes", tag, offset=2, page_size=2) == [child]
    assert await _listed(op_tool, c, "precedes", tag, offset=1, page_size=2) == [
        d,
        child,
    ]
