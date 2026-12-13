"""The Markdown of the relation tools' results (tools/relations.py).

The From and To lines of a relation as OpenProject stored it, "Unknown" for
a work package without a subject, and none for an end without an ID; the
lag in working days ("1 working day" for one), 0 included, and no Lag line
without one (#193); each subject and description on one line in the list
(#423), as OpenProject sent them elsewhere.

The text carries every fact the structured content carries (ADR 0006, #277
area 9):

- the list prints the shared pieces every list prints: the safety limit's
  warning, the footer, which says when the list is whole ("Showing 1-3 of 3
  relations total: the whole list"; "1 relation" for one, #418, as its
  heading does) and gives an empty page past the end its total, and the
  notices, although list_work_package_relations reads the whole list today
  and sends no notice;
- update_work_package_relation's confirmation gives the two work packages,
  the From and To lines, as create_work_package_relation's does;
- a write's rescheduling report gives every fact of ``rescheduled``
  (presentation/rescheduling.py): how many work packages were
  checked, that a check stopped at its limit, or that nothing was checked
  when it failed, and each change by its published field name; each moved
  work package's subject is on one line, as the report is a bullet list
  (#423).

list_relation_candidates' list (#241) heads with the relation it asked
about, "#38 follows <candidate>", and the query, and gives each candidate's
ID (the ID OpenProject shows first where it differs, "PROJ-42 (#42)"), its
subject, and its type, status and project by name and ID, each name on one
line and quoted where it could read as list syntax (``list_value``, #463);
then the shared pieces.
"""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import (
    list_value,
    notices_block,
    one_line,
    pagination_footer,
    truncation_warning,
)
from openproject_mcp.presentation.rescheduling import rescheduled
from openproject_mcp.results import Ref
from openproject_mcp.results.relations import (
    CreatedRelation,
    DeletedRelation,
    Relation,
    RelationCandidate,
    RelationCandidateList,
    RelationList,
    UpdatedRelation,
)

NOUN = "relations"
SINGULAR = "relation"
CANDIDATES = "candidates"
CANDIDATE = "candidate"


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
                subject = list_value(subject)
            lines += f"{label}: {subject or 'Unknown'} (#{ref.id})\n"
    return lines


def _lag(relation: Relation, label: str) -> str:
    """The "Lag" line in working days, as the lag parameter takes them (ADR
    0005), also for a lag of 0 (#193); none without a lag."""
    if relation.lag is None:
        return ""
    # Negative from OpenProject 16.1 on: -1 is one working day too.
    unit = "working day" if abs(relation.lag) == 1 else "working days"
    return f"{label}: {relation.lag} {unit}\n"


def _details(relation: Relation) -> str:
    """The type, the ends, the lag and the description, as a detail prints
    them: the description as OpenProject sent it."""
    text = f"**Type**: {relation.type}\n"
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
    footer = pagination_footer(result.page, NOUN, singular=SINGULAR)
    if not result.items:
        # An empty list, or an empty page of a longer one: the footer says
        # where the page is and how many relations the list holds in all.
        head = (
            f"✅ No relations for work package #{result.work_package_id} "
            "on this page.\n"
            if footer
            else f"Work package #{result.work_package_id} has no relations."
        )
        return head + footer + notices_block(result.notices)
    count = len(result.items)
    noun = "Relation" if count == 1 else "Relations"
    text = f"✅ **{noun} for Work Package #{result.work_package_id} ({count}):**\n\n"
    text += truncation_warning(result.page, NOUN, singular=SINGULAR)
    text += "".join(_listed(relation) for relation in result.items)
    return text + footer + notices_block(result.notices)


@render.register
def _(result: Relation) -> str:
    return f"✅ **Relation #{result.id}**\n\n" + _details(result)


@render.register
def _(result: CreatedRelation) -> str:
    text = "✅ Relation created successfully!\n\n"
    text += f"**ID**: #{result.id}\n" + _details(result)
    return text + rescheduled(result.rescheduled)


@render.register
def _(result: UpdatedRelation) -> str:
    text = f"✅ Relation #{result.id} updated successfully!\n\n"
    return text + _details(result) + rescheduled(result.rescheduled)


@render.register
def _(result: DeletedRelation) -> str:
    text = f"✅ Relation #{result.id} deleted successfully\n"
    return text + rescheduled(result.rescheduled)


def _candidate_id(candidate: RelationCandidate) -> str:
    """ "#42", or the ID OpenProject shows first where it differs (a
    project-based ID, "PROJ-42 (#42)"), as the work package lists print it."""
    shown = candidate.display_id
    if shown and shown != str(candidate.id):
        return f"{list_value(shown)} (#{candidate.id})"
    return f"#{candidate.id}"


def _reference(ref: Ref) -> str:
    """A candidate's type, status or project: its name with its ID,
    "Unknown" without a name, "hidden (one you can't see)" where OpenProject
    says the API key can't see it."""
    if ref.id is None and ref.name is None:
        return "hidden (one you can't see)"
    name = list_value(ref.name) if ref.name else "Unknown"
    return name if ref.id is None else f"{name} (ID: {ref.id})"


def _candidate(candidate: RelationCandidate) -> str:
    text = f"- **{_candidate_id(candidate)}**: {list_value(candidate.subject)}\n"
    text += f"  Type: {_reference(candidate.type)}\n"
    text += f"  Status: {_reference(candidate.status)}\n"
    return text + f"  Project: {_reference(candidate.project)}\n"


@render.register
def _(result: RelationCandidateList) -> str:
    relation = f'"#{result.work_package_id} {result.type} <candidate>"'
    matching = f" matching '{result.query}'" if result.query is not None else ""
    footer = pagination_footer(result.page, CANDIDATES, singular=CANDIDATE)
    end = footer + notices_block(result.notices)
    if not result.items and not result.page.total:
        return f"No work package can complete {relation}{matching}." + end
    total = result.page.total
    noun = CANDIDATE if total == 1 else CANDIDATES
    found = "" if total is None else f": {total} {noun}"
    text = f"✅ **Candidates for {relation}**{matching}{found}\n\n"
    text += truncation_warning(result.page, CANDIDATES, singular=CANDIDATE)
    text += "".join(_candidate(candidate) for candidate in result.items)
    return text + end
