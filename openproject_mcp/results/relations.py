"""The results of the relation tools (tools/relations.py).

A relation as OpenProject stored it: the reverse types (duplicated, blocked,
precedes, partof, required) are stored, and read back, as their counterpart
with the two ends swapped, "A precedes B" as "B follows A" (#172;
app/models/relation.rb's ``reverse:`` entries and ``reverse_if_needed``, the
same on 15.5.1, 16.6.10, 17.9.10 and 18.0.1), so ``type`` and the two ends
are what OpenProject sent, not what the call asked for. The ends are work-package
references named by their subjects (ADR 0002, Names: ``from_id`` and
``to_id`` give ``from_work_package`` and ``to_work_package``, #277 Q4 (a)).
The lag is in working days, as the ``lag`` parameter takes it (ADR 0005,
Q24 (a)), an exception to ADR 0002's Units row. A write also publishes what
OpenProject rescheduled on its own (``rescheduled``,
results/rescheduling.py). No hidden fields: the text prints only what the
payload carries.

The work packages a new relation may point to (list_relation_candidates,
#241) are a list of their own: each candidate's ID, the ID OpenProject
shows, its subject, type, status and project, as read from the work package
collection OpenProject answers with, which links them (15-18).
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
        "blocks, follows, includes or requires. OpenProject stores each "
        "reverse type as its counterpart, with the two work packages swapped: "
        "duplicated as duplicates, blocked as blocks, precedes as follows, "
        'partof as includes, required as requires ("A blocked B" is read back '
        'as "B blocks A"). New values may be added.'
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
        "precedes only. Negative from OpenProject 16.1 on. On a follows or "
        "precedes relation, null and 0 both mean no lag: null when none was "
        "ever set (a relation created without one), 0 once it was set to 0 "
        "(update_work_package_relation with lag 0). null on the other types."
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
        description="The work packages OpenProject rescheduled on its own: "
        "the relation's successor itself (from OpenProject 15 on, it can also "
        "switch to automatic scheduling) and the work packages that depend on "
        "it; checked counts the successor too. null for a type that doesn't "
        "schedule (all but follows and precedes), for which op-mcp doesn't "
        "check."
    )


class UpdatedRelation(Relation):
    """The relation update_work_package_relation changed, as it is now."""

    rescheduled: Rescheduling | None = Field(
        description="The work packages OpenProject rescheduled on its own "
        "after the lag was set: the relation's successor itself and the work "
        "packages that depend on it; checked counts the successor too. null "
        "when the call didn't pass lag, or the relation doesn't schedule (all "
        "but follows and precedes), for which op-mcp doesn't check."
    )


class DeletedRelation(ResultModel):
    """The relation delete_work_package_relation deleted. Its two work
    packages are kept."""

    id: int = Field(description="ID of the deleted relation.")
    rescheduled: Rescheduling | None = Field(
        description="The work packages OpenProject rescheduled on its own: "
        "the relation's successor itself (one that lost its last predecessor "
        "can go back to manual scheduling) and the work packages that depend "
        "on it; checked counts the successor too. null when the relation "
        "didn't schedule, for which op-mcp doesn't check."
    )


class RelationCandidate(ResultModel):
    """A work package a new relation may point to."""

    id: int = Field(
        description="Work package ID: what create_work_package_relation takes as to_id."
    )
    display_id: str | None = Field(
        description="The ID OpenProject shows: the ID as text, or a "
        "project-based ID such as 'PROJ-42' where the instance uses them; null "
        "where OpenProject doesn't send it (before 17.4)."
    )
    subject: str = Field(description="Its subject.")
    type: Ref = Field(description="Its type (see list_types).")
    status: Ref = Field(description="Its status (see list_statuses).")
    project: Ref = Field(
        description="The project it belongs to, which may be another project "
        "than the work package's own."
    )


class RelationCandidateList(ResultModel):
    """The work packages a new relation of one type from a work package may
    point to: those OpenProject would accept."""

    work_package_id: int = Field(
        description="The work package the relation would start from (a "
        "project-based ID given resolved to its numeric ID)."
    )
    type: str = Field(
        description="The relation type the call asked for (type), read as "
        '"work_package_id <type> candidate": relates, duplicates, duplicated, '
        "blocks, blocked, precedes, follows, includes, partof, requires or "
        "required."
    )
    query: str | None = Field(
        description="The text or ID the candidates were matched against "
        "(query); null when the call gave none."
    )
    items: list[RelationCandidate] = Field(description="The candidates.")
    page: Page = Field(description="Where these candidates sit in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")
