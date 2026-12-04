"""Relation queries (issue #43), and reading a relation's two work packages."""

from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Literal

from openproject_mcp.services.filters import Filter, where

Side = Literal["from", "to"]


def involving(work_package_id: int) -> list[Filter]:
    """Relations from or to one work package."""
    return [where("involved", "=", [work_package_id])]


def involving_any(work_package_ids: Sequence[int]) -> list[Filter]:
    """Relations from or to any of several work packages."""
    return [where("involved", "=", work_package_ids)]


def _id_from_href(href: Any) -> int | None:
    tail = str(href or "").rstrip("/").rsplit("/", 1)[-1]
    return int(tail) if tail.isdigit() else None


def end(relation: Mapping[str, Any], side: Side) -> tuple[int | None, str | None]:
    """(ID, subject) of the work package at one end of a relation.

    A single relation (GET /relations/{id}, or the answer to creating one)
    embeds both work packages; the relation collection (GET /relations) does
    not, it only links them (checked on OpenProject 17.9, #172). The link's
    href holds the ID and its title the subject, so fall back to it.
    """
    embedded = (relation.get("_embedded") or {}).get(side)
    if isinstance(embedded, Mapping) and str(embedded.get("id")).isdigit():
        return int(str(embedded["id"])), embedded.get("subject")
    link = (relation.get("_links") or {}).get(side)
    if isinstance(link, Mapping):
        return _id_from_href(link.get("href")), link.get("title")
    return None, None


def between(
    relations: Iterable[Mapping[str, Any]], a: int, b: int
) -> list[Mapping[str, Any]]:
    """The relations that join work packages ``a`` and ``b`` directly: any
    type, either direction. A chain through other work packages
    (a -> c -> b) doesn't count."""
    pair = {a, b}
    return [
        rel for rel in relations if {end(rel, "from")[0], end(rel, "to")[0]} == pair
    ]


# Relation types that schedule one work package after the other. OpenProject
# stores "A precedes B" as "B follows A" (#172), but both are read here in
# case a server hands back either.


def successor(relation: Mapping[str, Any]) -> int | None:
    """ID of the work package a follows/precedes relation schedules after the
    other; None for the other types, which don't move dates."""
    kind = relation.get("type")
    if kind == "follows":
        return end(relation, "from")[0]
    if kind == "precedes":
        return end(relation, "to")[0]
    return None


def predecessor(relation: Mapping[str, Any]) -> int | None:
    """ID of the work package the successor of a follows/precedes relation
    waits for; None for the other types."""
    kind = relation.get("type")
    if kind == "follows":
        return end(relation, "to")[0]
    if kind == "precedes":
        return end(relation, "from")[0]
    return None
