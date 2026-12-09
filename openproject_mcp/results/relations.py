"""The results of the relation tools (tools/relations.py).

A relation as OpenProject stored it: "A precedes B" is stored, and read
back, as "B follows A" (#172), so ``type`` and the two ends are what
OpenProject sent, not what the call asked for. The ends are work-package
references named by their subjects (ADR 0002, Names: ``from_id`` and
``to_id`` give ``from_work_package`` and ``to_work_package``, #277 Q4 (a)).
The lag is in working days, as the ``lag`` parameter takes it (ADR 0005,
Q24 (a)), an exception to ADR 0002's Units row. A write also publishes what
OpenProject rescheduled on its own (``rescheduled``,
results/rescheduling.py). No hidden fields: the text prints only what the
payload carries.
"""

from pydantic import Field

from openproject_mcp.results.base import Notice, Page, Ref, ResultModel
from openproject_mcp.results.rescheduling import Rescheduling


class Relation(ResultModel):
    """A relation between two work packages, read as "from <type> to"."""

    id: int = Field(
        description="Relation ID: what get_work_package_relation, "
        "update_work_package_relation and delete_work_package_relation take as "
        "relation_id."
    )
    type: str = Field(
        description="How from_work_package relates to to_work_package, read "
        'as "from <type> to", as OpenProject stored it: relates, duplicates, '
        "duplicated, blocks, blocked, precedes, follows, includes, partof, "
        "requires or required. OpenProject stores a precedes relation as "
        "follows, with the two work packages swapped. New values may be added."
    )
    from_work_package: Ref = Field(
        description='The work package the relation starts from (A in "A '
        '<type> B"), as OpenProject stored it.'
    )
    to_work_package: Ref = Field(
        description='The work package the relation points to (B in "A <type> '
        'B"), as OpenProject stored it.'
    )
    lag: int | None = Field(
        description="Working days between the predecessor's finish and the "
        "successor's start, as the lag parameter takes them; follows and "
        "precedes only. Negative from OpenProject 16.1 on. null when the "
        "relation has none: another type, or a follows or precedes relation "
        "created without one."
    )
    description: str | None = Field(
        description="Its free-text note; null when it has none."
    )


class RelationList(ResultModel):
    """The relations of a work package, from and to it."""

    work_package_id: int = Field(
        description="The work package whose relations these are (a "
        "project-based ID given resolved to its numeric ID): one end of each."
    )
    items: list[Relation] = Field(description="The relations.")
    page: Page = Field(description="Where these relations sit in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")


class CreatedRelation(Relation):
    """The relation create_work_package_relation created, as OpenProject
    stored it."""

    rescheduled: Rescheduling | None = Field(
        description="The other work packages OpenProject rescheduled on its "
        "own; null for a type that doesn't schedule (all but follows and "
        "precedes), for which op-mcp doesn't check."
    )


class UpdatedRelation(Relation):
    """The relation update_work_package_relation changed, as it is now."""

    rescheduled: Rescheduling | None = Field(
        description="The other work packages OpenProject rescheduled on its "
        "own after a new lag; null when the call didn't change the lag, or the "
        "relation doesn't schedule, for which op-mcp doesn't check."
    )


class DeletedRelation(ResultModel):
    """The relation delete_work_package_relation deleted. Its two work
    packages are kept."""

    id: int = Field(description="ID of the deleted relation.")
    rescheduled: Rescheduling | None = Field(
        description="The other work packages OpenProject rescheduled on its "
        "own (a successor that lost its last predecessor can go back to manual "
        "scheduling); null when the relation didn't schedule, for which op-mcp "
        "doesn't check."
    )
