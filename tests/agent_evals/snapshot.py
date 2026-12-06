"""The state of a run's project, read through the API (not through the agent).

A snapshot is plain JSON: the work packages with the fields the checks look
at, the relations between them as (successor, predecessor) pairs, so a
``follows`` and the ``precedes`` OpenProject may store for it compare equal,
and the project's types with whether each is a milestone type.
"""

from typing import Any

from .opapi import Api, link_id, link_title

# OpenProject's relation types where "from" comes after "to", and the reverse.
_FROM_IS_LATER = {"follows"}
_FROM_IS_EARLIER = {"precedes"}


def _work_package(wp: dict[str, Any], closed: set[str]) -> dict[str, Any]:
    status = link_title(wp, "status")
    start = wp.get("startDate")
    due = wp.get("dueDate")
    if start is None and due is None and wp.get("date"):  # a milestone
        start = due = wp["date"]
    return {
        "id": wp["id"],
        "subject": wp.get("subject", ""),
        "type": link_title(wp, "type"),
        "parent": link_id(wp, "parent"),
        "start": start,
        "due": due,
        "manual": bool(wp.get("scheduleManually")),
        "status": status,
        "closed": status in closed,
        "description": (wp.get("description") or {}).get("raw") or "",
    }


def take(api: Api, project_id: int) -> dict[str, Any]:
    """Every work package of the project (closed ones too) and their relations."""
    closed = {s["name"] for s in api.elements("/statuses") if s.get("isClosed") is True}
    wps = api.elements(
        f"/projects/{project_id}/work_packages",
        filters=[{"status": {"operator": "*", "values": []}}],
    )
    work_packages = sorted(
        (_work_package(wp, closed) for wp in wps), key=lambda w: w["id"]
    )
    ids = {w["id"] for w in work_packages}
    pairs: set[tuple[int, int, str]] = set()
    for wp_id in sorted(ids):
        for rel in api.elements(f"/work_packages/{wp_id}/relations"):
            kind = rel.get("type")
            src, dst = link_id(rel, "from"), link_id(rel, "to")
            if src is None or dst is None:
                continue
            if kind in _FROM_IS_LATER:
                pairs.add((src, dst, "follows"))
            elif kind in _FROM_IS_EARLIER:
                pairs.add((dst, src, "follows"))
            else:
                pairs.add((src, dst, str(kind)))
    relations = [
        {"successor": s, "predecessor": p, "type": t} for s, p, t in sorted(pairs)
    ]
    types = sorted(
        (
            {"name": str(t["name"]), "milestone": t.get("isMilestone") is True}
            for t in api.elements(f"/projects/{project_id}/types")
        ),
        key=lambda t: t["name"],
    )
    return {
        "project_id": project_id,
        "work_packages": work_packages,
        "relations": relations,
        "types": types,
    }
