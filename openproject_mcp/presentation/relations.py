"""The Markdown of the relation tools' results (tools/relations.py).

Byte for byte what the tools wrote before they returned result models
(utils.formatting's relation formatters; ADR 0002, part 6): the From and To
lines of a relation as OpenProject stored it, "Unknown" for a work package
without a subject, and none for an end without an ID; the lag in days, 0
included, and no Lag line without one (#193); each subject and description
on one line in the list (#423), as OpenProject sent them elsewhere; and a
write's rescheduling report (presentation/rescheduling.py). What the text
doesn't carry yet is in the parity check's GAPS, for the area's parity text
pull request (ADR 0006 Q7, as amended by ADR 0008).
"""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import one_line, truncation_warning
from openproject_mcp.presentation.rescheduling import rescheduled
from openproject_mcp.results import Ref
from openproject_mcp.results.relations import (
    CreatedRelation,
    DeletedRelation,
    Relation,
    RelationList,
    UpdatedRelation,
)

NOUN = "relations"


def _ends(relation: Relation, from_label: str, to_label: str, *, listed: bool) -> str:
    """The "From"/"To" lines: each work package's subject and ID. A list
    prints the subject on one line (#423)."""
    lines = ""
    sides: tuple[tuple[Ref, str], ...] = (
        (relation.from_work_package, from_label),
        (relation.to_work_package, to_label),
    )
    for ref, label in sides:
        if ref.id is not None:
            subject = ref.name
            if listed and subject:
                subject = one_line(subject)
            lines += f"{label}: {subject or 'Unknown'} (#{ref.id})\n"
    return lines


def _lag(relation: Relation, label: str) -> str:
    """The "Lag" line, also for a lag of 0 (#193); none without a lag."""
    return "" if relation.lag is None else f"{label}: {relation.lag} days\n"


def _details(relation: Relation, *, ends: bool) -> str:
    """The type, the ends (``ends``), the lag and the description, as a
    detail prints them: the description as OpenProject sent it."""
    text = f"**Type**: {relation.type}\n"
    if ends:
        text += _ends(relation, "**From**", "**To**", listed=False)
    text += _lag(relation, "**Lag**")
    if relation.description:
        text += f"**Description**: {relation.description}\n"
    return text


def _listed(relation: Relation) -> str:
    text = f"**Relation #{relation.id}**\n"
    text += f"  Type: {relation.type}\n"
    text += _ends(relation, "  From", "  To", listed=True)
    text += _lag(relation, "  Lag")
    # On one line, and none for a description of whitespace only (#423).
    description = one_line(relation.description or "")
    if description:
        text += f"  Description: {description}\n"
    return text + "\n"


@render.register
def _(result: RelationList) -> str:
    if not result.items:
        return f"Work package #{result.work_package_id} has no relations."
    text = (
        f"✅ **Relations for Work Package #{result.work_package_id} "
        f"({len(result.items)}):**\n\n"
    )
    text += truncation_warning(result.page, NOUN)
    return text + "".join(_listed(relation) for relation in result.items)


@render.register
def _(result: Relation) -> str:
    return f"✅ **Relation #{result.id}**\n\n" + _details(result, ends=True)


@render.register
def _(result: CreatedRelation) -> str:
    text = "✅ Relation created successfully!\n\n"
    text += f"**ID**: #{result.id}\n" + _details(result, ends=True)
    return text + rescheduled(result.rescheduled)


@render.register
def _(result: UpdatedRelation) -> str:
    text = f"✅ Relation #{result.id} updated successfully!\n\n"
    return text + _details(result, ends=False) + rescheduled(result.rescheduled)


@render.register
def _(result: DeletedRelation) -> str:
    text = f"✅ Relation #{result.id} deleted successfully\n"
    return text + rescheduled(result.rescheduled)
