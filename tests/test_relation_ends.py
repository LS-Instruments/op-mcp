"""Reading a relation's two work packages (openproject_mcp/services/relations.py, #172)."""

import pytest

from openproject_mcp.services import relations

EMBEDDED = {
    "type": "follows",
    "_embedded": {
        "from": {"id": 2, "subject": "Write release notes"},
        "to": {"id": 1, "subject": "Calibrate laser module"},
    },
    "_links": {
        "from": {"href": "/api/v3/work_packages/2", "title": "ignored"},
        "to": {"href": "/api/v3/work_packages/1", "title": "ignored"},
    },
}
LINKED = {
    "type": "follows",
    "_links": {
        "from": {"href": "/api/v3/work_packages/40", "title": "Assemble"},
        "to": {"href": "/api/v3/work_packages/39/", "title": "Order parts"},
    },
}


def test_end_prefers_the_embedded_work_package():
    assert relations.end(EMBEDDED, "from") == (2, "Write release notes")
    assert relations.end(EMBEDDED, "to") == (1, "Calibrate laser module")


def test_end_falls_back_to_the_link():
    assert relations.end(LINKED, "from") == (40, "Assemble")
    assert relations.end(LINKED, "to") == (39, "Order parts")


@pytest.mark.parametrize(
    "relation",
    [
        {},
        {"_links": {"from": None}},
        {"_links": {"from": {"href": None}}},
        {"_links": {"from": {"href": "/api/v3/work_packages/x"}}},
        {"_embedded": {"from": {"subject": "no id"}}},
    ],
)
def test_end_unknown(relation):
    assert relations.end(relation, "from")[0] is None


def _rel(rel_id, from_id, to_id, kind="follows"):
    return {
        "id": rel_id,
        "type": kind,
        "_links": {
            "from": {"href": f"/api/v3/work_packages/{from_id}"},
            "to": {"href": f"/api/v3/work_packages/{to_id}"},
        },
    }


def test_between_finds_the_pair_in_either_direction():
    """Relations that join two work packages directly (#238)."""
    rels = [
        _rel(1, 10, 20),
        _rel(2, 20, 10, "relates"),
        _rel(3, 10, 30),  # another pair
        _rel(4, 30, 20),  # with 3, a chain 10 -> 30 -> 20: not direct
        {"id": 5, "type": "relates"},  # ends unknown
        EMBEDDED,  # 2 and 1
    ]
    assert [rel["id"] for rel in relations.between(rels, 10, 20)] == [1, 2]
    assert [rel["id"] for rel in relations.between(rels, 20, 10)] == [1, 2]
    assert relations.between(rels, 10, 40) == []
    assert relations.between(rels, 1, 2) == [EMBEDDED]
    assert relations.between([], 10, 20) == []
