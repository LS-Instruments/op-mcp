"""Relation direction and lag against a real OpenProject (#172, #193).

list_work_package_relations must show both work packages of every relation,
although OpenProject's relation list only links them (it doesn't embed them),
and the direction must match what OpenProject stored. OpenProject keeps
"follows" as given and stores "A precedes B" as "B follows A".

A lag of 0 must be shown and told apart from a relation without a lag (#193).

OpenProject allows one relation per pair of work packages: creating a second
one must name the first (#238), and a real cycle must not be blamed on one.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_relations.py -m integration -v
"""

import contextlib
import re
from typing import Any

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.server import get_client

pytestmark = pytest.mark.integration


def _id(text: str) -> int:
    match = re.search(r"#(\d+)", text)
    assert match, f"no ID in {text!r}"
    return int(match.group(1))


def _href_id(link: dict[str, Any]) -> int:
    return int(str(link["href"]).rstrip("/").rsplit("/", 1)[-1])


def _blocks(listing: str) -> dict[int, str]:
    """Relation ID -> its block of lines in list_work_package_relations' answer."""
    parts = re.split(r"\*\*Relation #(\d+)\*\*\n", listing)[1:]
    return {
        int(rel_id): body for rel_id, body in zip(parts[::2], parts[1::2], strict=True)
    }


@pytest.fixture
async def three_work_packages(openproject_target, op_tool):
    created: list[int] = []
    for name in ("A", "B", "C"):
        text = await op_tool(
            "create_work_package",
            project_id=openproject_target.project_id,
            subject=f"[relations] {name}",
            type_id=openproject_target.type_id,
        )
        created.append(_id(text))
    yield created
    for wp_id in reversed(created):
        with contextlib.suppress(Exception):  # best-effort cleanup
            await op_tool("delete_work_package", work_package_id=wp_id)


async def test_list_shows_both_work_packages_and_the_stored_direction(
    op_tool,
    three_work_packages,
):
    a, b, c = three_work_packages
    follows = await op_tool(
        "create_work_package_relation", from_id=b, to_id=a, type="follows"
    )
    precedes = await op_tool(
        "create_work_package_relation", from_id=b, to_id=c, type="precedes"
    )
    follows_id = _id(follows.split("**ID**", 1)[1])
    precedes_id = _id(precedes.split("**ID**", 1)[1])

    # What OpenProject stored, read directly: "follows" as given, "precedes"
    # turned round into "follows" with from and to swapped.
    client = get_client()
    stored = {
        rel_id: await client.get_work_package_relation(rel_id)
        for rel_id in (follows_id, precedes_id)
    }
    shape = {
        rel_id: (
            rel["type"],
            _href_id(rel["_links"]["from"]),
            _href_id(rel["_links"]["to"]),
        )
        for rel_id, rel in stored.items()
    }
    assert shape[follows_id] == ("follows", b, a)
    assert shape[precedes_id] == ("follows", c, b)

    # The create answers show what was stored.
    assert f"(#{b})" in follows.split("**From**", 1)[1].split("\n", 1)[0]
    assert f"(#{a})" in follows.split("**To**", 1)[1].split("\n", 1)[0]
    assert f"(#{c})" in precedes.split("**From**", 1)[1].split("\n", 1)[0]
    assert f"(#{b})" in precedes.split("**To**", 1)[1].split("\n", 1)[0]

    # The list shows From and To for both relations, from B's side and from
    # each other end's side.
    for wp_id in (a, b, c):
        blocks = _blocks(
            await op_tool("list_work_package_relations", work_package_id=wp_id)
        )
        for rel_id, (kind, from_id, to_id) in shape.items():
            if wp_id not in (from_id, to_id):
                assert rel_id not in blocks
                continue
            block = blocks[rel_id]
            assert f"Type: {kind}\n" in block, block
            assert re.search(rf"^  From: .+ \(#{from_id}\)$", block, re.M), block
            assert re.search(rf"^  To: .+ \(#{to_id}\)$", block, re.M), block
            assert "[relations]" in block  # the subjects, from the links' titles

    # get_work_package_relation agrees with the list.
    got = await op_tool("get_work_package_relation", relation_id=precedes_id)
    assert f"**From**: [relations] C (#{c})" in got
    assert f"**To**: [relations] B (#{b})" in got


async def test_lag_line_tells_zero_from_not_reported(op_tool, three_work_packages):
    """A lag of 0 is shown; a relation without a lag has no Lag line (#193)."""
    a, b, c = three_work_packages
    zero = await op_tool(
        "create_work_package_relation", from_id=b, to_id=a, type="follows", lag=0
    )
    relates = await op_tool(
        "create_work_package_relation", from_id=c, to_id=a, type="relates"
    )
    no_lag = await op_tool(
        "create_work_package_relation", from_id=c, to_id=b, type="follows"
    )
    ids = {
        name: _id(text.split("**ID**", 1)[1])
        for name, text in (("zero", zero), ("relates", relates), ("no_lag", no_lag))
    }

    # What OpenProject stored, read directly. On 17.9 a lag of 0 comes back as
    # 0, a relates relation has no lag and a follows relation created without
    # one has a null lag. Each answer must match what is stored.
    client = get_client()
    stored = {
        name: (await client.get_work_package_relation(rel_id)).get("lag")
        for name, rel_id in ids.items()
    }
    assert stored["zero"] == 0, stored
    assert stored["relates"] is None, stored

    def expected(name: str, label: str) -> str | None:
        lag = stored[name]
        if lag is None:
            return None
        unit = "working day" if abs(lag) == 1 else "working days"
        return f"{label}: {lag} {unit}\n"

    created = {"zero": zero, "relates": relates, "no_lag": no_lag}
    listed = {
        **_blocks(await op_tool("list_work_package_relations", work_package_id=a)),
        **_blocks(await op_tool("list_work_package_relations", work_package_id=c)),
    }
    for name, rel_id in ids.items():
        got = await op_tool("get_work_package_relation", relation_id=rel_id)
        for text, label in (
            (created[name], "**Lag**"),
            (got, "**Lag**"),
            (listed[rel_id], "  Lag"),
        ):
            line = expected(name, label)
            if line is None:
                assert "Lag" not in text, (name, text)
            else:
                assert line in text, (name, text)

    updated = await op_tool(
        "update_work_package_relation", relation_id=ids["zero"], lag=0
    )
    assert "**Lag**: 0 working days\n" in updated


async def test_second_relation_of_a_pair_names_the_first(op_tool, three_work_packages):
    """OpenProject rejects a second relation between two work packages with a
    422 that doesn't say why; the error names the existing one (#238)."""
    b1, b2, _ = three_work_packages
    follows = await op_tool(
        "create_work_package_relation", from_id=b2, to_id=b1, type="follows"
    )
    rel_id = _id(follows.split("**ID**", 1)[1])

    with pytest.raises(ToolError) as caught:
        await op_tool(
            "create_work_package_relation", from_id=b1, to_id=b2, type="relates"
        )

    text = str(caught.value)
    assert text.startswith("Invalid input: Failed to create relation: "), text
    assert "API Error 422" in text, text
    assert (
        f"#{b1} and #{b2} are already related (relation #{rel_id}: #{b2} follows #{b1})"
    ) in text, text
    assert "update_work_package_relation" in text, text
    assert "delete_work_package_relation" in text, text


async def test_cycle_through_other_work_packages_keeps_the_plain_error(
    op_tool,
    three_work_packages,
):
    """A → B → C → A: no relation joins A and C directly, so no hint (#238)."""
    a, b, c = three_work_packages
    await op_tool("create_work_package_relation", from_id=b, to_id=a, type="follows")
    await op_tool("create_work_package_relation", from_id=c, to_id=b, type="follows")

    with pytest.raises(ToolError) as caught:
        await op_tool(
            "create_work_package_relation", from_id=a, to_id=c, type="follows"
        )

    assert "already related" not in str(caught.value), str(caught.value)
