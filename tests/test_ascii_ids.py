"""Only the ASCII digits 0-9 make an ID in a link (#358). Network-free.

``str.isdigit()`` is true for "²", which ``int()`` refuses, and for "١٢" or
"１２", which ``int()`` reads as 12. Every function that reads an ID from an
href, or from an embedded resource's ``id``, takes ASCII digits only and
answers None for anything else, instead of raising or reading a number
OpenProject never sends.
"""

import sys
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from openproject_mcp.mapping import id_of_href as mapping_id_of_href
from openproject_mcp.mapping import projects as projects_mapping
from openproject_mcp.mapping import relations as relations_mapping
from openproject_mcp.services import deletion, relations, rescheduling
from openproject_mcp.services.links import ascii_id
from openproject_mcp.services.links import id_of_href as service_id_of_href

# The last segment of an href (or an embedded ``id``), and the ID it gives.
CASES = [
    ("42", 42),
    ("0", 0),
    ("²", None),  # superscript two: isdigit(), but int() raises
    ("١٢", None),  # Arabic-Indic twelve: int() reads 12
    ("１２", None),  # full-width twelve: int() reads 12
    ("", None),
    ("+12", None),
    ("-12", None),
    (" 12", None),
    ("1_2", None),
]
IDS = [repr(tail) for tail, _ in CASES]


def _href(tail: str) -> str:
    return f"/api/v3/work_packages/{tail}"


def _parent(tail: str) -> dict[str, Any]:
    return {"_links": {"parent": {"href": _href(tail)}}}


def _mapped_parent_id(tail: str) -> int | None:
    """The parent ID list_projects publishes for a parent link ending in
    ``tail``; None for no parent too."""
    item = projects_mapping.project_item(
        {
            "id": 1,
            "identifier": "p",
            "name": "P",
            "active": True,
            "_links": {"parent": {"href": f"/api/v3/projects/{tail}"}},
        }
    )
    return None if item.parent is None else item.parent.id


READERS: dict[str, Callable[[str], int | None]] = {
    "mapping.id_of_href": lambda tail: mapping_id_of_href(_href(tail)),
    "services.links.id_of_href": lambda tail: service_id_of_href(_href(tail)),
    "services.links.ascii_id": ascii_id,
    "deletion._parent_of": lambda tail: deletion._parent_of(_parent(tail)),
    "deletion._entry_work_package": lambda tail: deletion._entry_work_package(
        {"_links": {"workPackage": {"href": _href(tail)}}}
    ),
    "rescheduling._parent_id": lambda tail: rescheduling._parent_id(_parent(tail)),
    "relations.end (link)": lambda tail: relations.end(
        {"_links": {"from": {"href": _href(tail), "title": "A"}}}, "from"
    )[0],
    "relations.end (embedded)": lambda tail: relations.end(
        {"_embedded": {"from": {"id": tail, "subject": "A"}}}, "from"
    )[0],
    "mapping.projects (parent)": lambda tail: _mapped_parent_id(tail),
    "mapping.relations.end (link)": lambda tail: (
        relations_mapping.end(
            {"_links": {"from": {"href": _href(tail), "title": "A"}}}, "from"
        ).id
    ),
    "mapping.relations.end (embedded)": lambda tail: (
        relations_mapping.end(
            {
                "_embedded": {"from": {"id": tail, "subject": "A"}},
                "_links": {"from": {"href": "/api/v3/work_packages/x", "title": "A"}},
            },
            "from",
        ).id
    ),
}


@pytest.mark.parametrize("reader", sorted(READERS))
@pytest.mark.parametrize(("tail", "expected"), CASES, ids=IDS)
def test_only_ascii_digits_make_an_id(reader, tail, expected):
    assert READERS[reader](tail) == expected


@pytest.fixture
def int_digit_limit() -> Iterator[int]:
    """Pin CPython's default integer string conversion limit for the test.

    ``int()`` refuses a string of more than ``sys.int_max_str_digits``
    digits, 4300 by default; PYTHONINTMAXSTRDIGITS or ``-X
    int_max_str_digits`` can change the limit, and 0 lifts it.
    """
    saved = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(4300)
    try:
        yield 4300
    finally:
        sys.set_int_max_str_digits(saved)


@pytest.mark.parametrize("reader", sorted(READERS))
def test_more_digits_than_int_converts_is_no_id(reader, int_digit_limit):
    # A tail int() refuses gives None instead of raising ValueError.
    assert READERS[reader]("9" * (int_digit_limit + 1)) is None


def test_a_trailing_slash_is_ignored():
    assert mapping_id_of_href("/api/v3/projects/42/") == 42
    assert service_id_of_href("/api/v3/work_packages/42/") == 42


def test_no_href_is_no_id():
    assert mapping_id_of_href(None) is None
    assert service_id_of_href(None) is None
    item = projects_mapping.project_item(
        {
            "id": 1,
            "identifier": "p",
            "name": "P",
            "active": True,
            "_links": {"parent": {"href": None}},
        }
    )
    assert item.parent is None


def test_an_embedded_non_id_falls_back_to_the_link():
    relation = {
        "_embedded": {"from": {"id": "²", "subject": "Embedded"}},
        "_links": {"from": {"href": _href("7"), "title": "Linked"}},
    }
    assert relations.end(relation, "from") == (7, "Linked")


def test_an_embedded_integer_id_is_read():
    relation = {"_embedded": {"from": {"id": 42, "subject": "A"}}}
    assert relations.end(relation, "from") == (42, "A")
