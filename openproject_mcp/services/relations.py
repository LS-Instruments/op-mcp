"""Relation queries (issue #43), and reading a relation's two work packages."""

from collections.abc import Mapping
from typing import Any, Literal

from openproject_mcp.services.filters import Filter, where

Side = Literal["from", "to"]


def involving(work_package_id: int) -> list[Filter]:
    """Relations from or to one work package."""
    return [where("involved", "=", [work_package_id])]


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
