"""The reviewed lists of the parity check (ADR 0006; tests/parity.py).

- ``EXEMPT``: what may stay in one form, by kind (``parity.EXEMPTION_KINDS``:
  ADR 0004's forms, values a list abridges and says so, a notice's code and
  field, the workspace kind; and a leaf that defines the response's shape),
  each with the reason review approved (Q4, Q5, Q6). ADR 0004's "echoed" kind
  is not an exemption: a value the call gave that the text echoes is a gap.
- ``GAPS``: facts in one form only today, with what closes them (Q7). Like
  ``PENDING`` in tests/test_tool_contract.py the list only shrinks: a fixed
  gap that is still listed fails, and so does a new one that isn't. It is
  empty before the first 2.0.0 release candidate, 2.0.0rc1 (ADR 0008):
  ``test_no_gap_is_listed_from_2_0_0`` reads 2.0.0rc1 as 2.0.0.
- ``DESCRIPTIONS_ALLOWED``: what the description check (Q9) lets pass.

An area's migration (#277) adds its result cases (tests/result_cases.py) and
its entries here, in a section of its own; its parity text pull request,
which follows that byte-identical migration, removes its gaps (ADR 0006 Q7,
as amended by ADR 0008). Areas may overlap, at most two at once and never
two work-package areas, so two areas' sections can hold gaps at a time.

Keys are (scope, where, effect): see tests/parity.py. Run
``uv run pytest tests/test_parity.py`` to see what the check finds.
"""

from dataclasses import dataclass

from parity import (
    ABRIDGED,
    NOT_IN_TEXT,
    Exempt,
    Gap,
    Key,
)

# Where the work-package writes' gaps are closed (#277 area 8).
WRITES_TEXT = (
    "the work-package writes' parity text pull request (ADR 0006 Q7, as "
    "amended by ADR 0008), before 2.0.0rc1"
)

# Where the relations' gaps are closed (#277 area 9).
RELATIONS_TEXT = (
    "the relations area's parity text pull request (ADR 0006 Q7, as amended "
    "by ADR 0008), before 2.0.0rc1"
)

# What the rescheduling report of a write (presentation/rescheduling.py)
# leaves out of rescheduled, by path: one renderer for every write that
# reports it, so the same gaps for each (#277 areas 8 and 9).
_RESCHEDULED_LEFT_OUT = (
    (
        "rescheduled.checked",
        "the report counts the work packages checked only when none moved, "
        "not next to the ones that did",
    ),
    (
        "rescheduled.complete",
        "a failed check says only that op-mcp couldn't check, not that the "
        "check is incomplete",
    ),
    (
        "rescheduled.work_packages[].changes[].field",
        "the report names a field as OpenProject does (startDate, dueDate, "
        "date) and the scheduling mode as 'scheduling', not by the published "
        "names (start_date, due_date, date, schedule_manually)",
    ),
    (
        "rescheduled.work_packages[].work_package.name",
        "the report prints each subject on one line (#423), though a write's "
        "confirmation isn't a list (#419)",
    ),
)


def _rescheduled_gaps(closed_by: str, tests: str, *tools: str) -> dict[Key, Gap]:
    """The rescheduling report's gaps for ``tools``, closed by ``closed_by``.
    An entry hides every value of its path the text leaves out, not only the
    one it names: until the text pull request closes it, ``tests`` and the
    contract tests, which compare the text byte for byte, guard the rest."""
    return {
        (tool, where, NOT_IN_TEXT): Gap(
            closed_by,
            f"{why}. Until the text pull request closes it, the entry also "
            "hides any other value of this path left out of the text: the "
            "byte-for-byte tests of the text guard those "
            f"({tests}, the contract tests)",
        )
        for tool in tools
        for where, why in _RESCHEDULED_LEFT_OUT
    }


EXEMPT: dict[Key, Exempt] = {
    # every tool
    ("*", "notices[].code", NOT_IN_TEXT): Exempt(
        "notice", "the notice's message says what it is about in words (Q2)"
    ),
    ("*", "notices[].field", NOT_IN_TEXT): Exempt(
        "notice", "the notice's message names the parameter or field (Q2)"
    ),
    # news. A list also joins a summary's lines (#419), which needs no
    # entry: in a list, whitespace is layout, and the check compares a list
    # with whitespace collapsed (maintainers' decision of 2026-12-06 on
    # #419). Only the cut is listed.
    ("list_news", "items[].summary", ABRIDGED): Exempt(
        "abridged",
        "the list joins a summary's lines with single spaces and shows its "
        "first 150 characters and then '...' (presentation/news.py, "
        "_preview, SUMMARY_PREVIEW); get_news gives it whole",
    ),
    # projects (#277 area 10). The list also joins a description's lines
    # (#423), which needs no entry (#419); only the cut is listed.
    ("list_projects", "items[].description", ABRIDGED): Exempt(
        "abridged",
        "the list, in both views, joins a description's lines with single "
        "spaces and shows its first 100 characters and then '...' "
        "(presentation/projects.py, _preview, DESCRIPTION_PREVIEW); "
        "get_project gives it whole",
    ),
}

GAPS: dict[Key, Gap] = {
    # shared pieces
    ("pagination_footer", "complete list", NOT_IN_TEXT): Gap(
        "#368",
        "by default a list whose first page holds every item gets no footer, "
        "so the text can't tell 'complete' from 'may be more'. As the "
        "maintainers decided on 2026-12-06 (#368), each area's text pull "
        "request turns it on for its own lists with say_complete=True (news "
        "since #395, versions since #277's area 1, attachments since its area "
        "2, time entries and their activities since its area 3, users, roles"
        " and memberships since its area 4, projects since its area 10, the "
        "work-package reads and hierarchy since its area 5, the sprint lists "
        "since its area 6, the work-package reference lists and activities "
        "since its area 7), in the wording "
        "'Showing 1-3 of 3 news entries total: the whole list', and the shared "
        "default stays as it is; the per-list "
        "check (list_piece_findings) asks every list for it, and #368 stays "
        "open until the last area has done so",
    ),
    # news: none. Its parity text pull request closed its gaps (#395, with
    # #367's ellipsis and #368's complete list, IDs and descriptions).
    #
    # versions and connection: none. Their parity text pull request closed
    # their gaps (#277 area 1: the defining project's ID, a hidden project
    # as hidden, the list's shared pieces, and the project of a created
    # version).
    #
    # attachments: none. Their parity text pull request closed their gaps
    # (#277 area 2: the author's ID, the list's shared pieces, the
    # upload's description, author and time, and the download's ID, a
    # saved file's content type and that it is whole).
    #
    # time entries: none. Their parity text pull request closed their gaps
    # (#277 area 3: hours to every digit, the total without float noise, a
    # running timer as running, the lists' shared pieces, and the IDs of a
    # write's work package, user and activity, and the work package and
    # user of an update).
    #
    # work-package reads and hierarchy: none. Their parity text pull request
    # closed their gaps (#277 area 5: the IDs of a work package's type,
    # status, priority and assignee, a listed work package's displayId and
    # parent, a parent the API key can't see as hidden, a milestone without
    # its date as a milestone, search_work_packages' query, project and
    # open-only flag as published fields, the lists' shared pieces, and a
    # cut scan's total as a lower bound in the safety limit's warning).
    #
    # work-package reference lists, activities and allowed values: none.
    # Their parity text pull request closed their gaps (#277 area 7: the
    # lists' complete list, in the singular for one, an activity's kind in
    # op-mcp's words, its user's ID, its whole comment and every change, the
    # proposed changes the report echoes as published fields, a link that
    # names no resource as null and a hidden one as hidden, an allowed value's
    # ID labelled, and the report's values whole and as sent).
    #
    # users, roles and memberships: none. Their parity text pull request
    # closed their gaps (#277 area 4: whether a user is an administrator,
    # null as not shown, a role's kind as its value, the lists' shared
    # pieces, the IDs of a membership's member, project and roles and the
    # member's kind, a global membership as global, and a write's member,
    # project and times).
    #
    # projects: none. Their parity text pull request closed their gaps
    # (#277 area 10: each project's kind, "project" included, and its
    # parent by name, ID and kind in both views of the list, a hidden parent
    # as hidden, the description in the tree and "..." only after a cut one,
    # the view asked for (show_hierarchy, now published), the list's shared
    # pieces, the kinds in get_project, and the writes' kind, description,
    # times and parent).
    #
    # sprints: none. Their parity text pull request closed their gaps (#277
    # area 6: a sprint's defining project by name and ID, a hidden one as
    # hidden, list_sprints' project and status as published fields, its
    # safety limit's warning with a lower-bound total, the sprint lists'
    # items as list_work_packages gives them, through the shared
    # work_package_list, and the three lists' shared pieces, the two
    # first-page lists saying a page with more after it as such).
    #
    # work-package writes: their parity text pull request closed their gaps
    # (#277 area 8: a created or updated work package as get_work_package
    # gives it, every field on a line of its own, an empty one too, with
    # its times, its displayId, its references' IDs, its lock version, its
    # description whole and a milestone without its date as a milestone; a
    # reference the API key can't see as hidden; each change by its
    # published name, a description OpenProject filled in whole; the text
    # from the published fields only, no longer the hidden fields_given it
    # echoed; a custom field's text whole; a delete's every descendant,
    # relation, kept and unchecked work package; a comment's whole text,
    # kind, user's ID and changes), but for the rescheduling report.
    #
    # The rescheduling report of a write (presentation/rescheduling.py), the
    # same renderer as the relation writes': the same gaps, which close when
    # the writes print it in full, after the relations area's text pull
    # request.
    **_rescheduled_gaps(
        WRITES_TEXT,
        "test_work_package_writes",
        "create_work_package",
        "update_work_package",
        "delete_work_package",
    ),
    # relations (#277 area 9: migrated byte-identical, ADR 0006 Q7 as
    # amended by ADR 0008).
    #
    # The list prints no footer and no notices, as 1.x did: it reads every
    # relation, up to the safety limit, whose warning it prints, but doesn't
    # say when it is complete (#368), and has never had a notice to print.
    **{
        ("list_work_package_relations", where, NOT_IN_TEXT): Gap(
            RELATIONS_TEXT,
            "the list renderer calls neither pagination_footer nor "
            f"notices_block, so {what}",
        )
        for where, what in (
            ("complete list", "a list read whole doesn't say so (#368)"),
            ("page.next_offset", "a page with more after it isn't stated"),
            ("past the end", "an empty page past the end gets no total"),
            ("notices[].message", "a notice would not be printed"),
        )
    },
    # update_work_package_relation's confirmation names the type, the lag
    # and the description, not the two work packages.
    **{
        ("update_work_package_relation", f"{end}.{leaf}", NOT_IN_TEXT): Gap(
            RELATIONS_TEXT,
            "the update's confirmation prints no From and To lines, though "
            "the result publishes both work packages",
        )
        for end in ("from_work_package", "to_work_package")
        for leaf in ("id", "name")
    },
    # The rescheduling report of a write (presentation/rescheduling.py, as
    # services.rescheduling.report wrote it).
    **_rescheduled_gaps(
        RELATIONS_TEXT,
        "test_relation_results",
        "create_work_package_relation",
        "update_work_package_relation",
        "delete_work_package_relation",
    ),
}


@dataclass(frozen=True)
class Allowed:
    """Why the description check lets a reference pass:

    - "value": an input value that shares its name with a result field
      (``created_at`` as a ``sort_by`` value);
    - "pending": about a tool that still returns ``str`` (``tool``, in
      ``PENDING``), whose text is its only form, so "the footer" is right
      until its area migrates (Q9); the entry fails once the tool has left
      ``PENDING``;
    - "issue": a reference to one form that ``issue`` makes form-neutral
      (ADR 0006, Consequences, Work); none may be left at the first 2.0.0
      release candidate, 2.0.0rc1, which ``test_no_gap_is_listed_from_2_0_0``
      reads as 2.0.0.
    """

    kind: str
    reason: str
    tool: str = ""
    issue: str = ""


ALLOWED_KINDS = ("value", "pending", "issue")

DESCRIPTIONS_ALLOWED: dict[tuple[str, str], Allowed] = {
    ("list_work_packages", "created_at"): Allowed(
        "value", "the example's sort_by value, not the result field"
    ),
    ("list_work_packages sort_by", "created_at"): Allowed(
        "value", "a sort_by value, not the result field"
    ),
    # users: get_user's result has updated_at (#277 area 4), which is also a
    # sort_by value
    ("list_work_packages sort_by", "updated_at"): Allowed(
        "value", "a sort_by value, not the result field"
    ),
    ("skill openproject-project-management/references/reporting.md", "updated_at"): (
        Allowed("value", "the example's sort_by value, not the result field")
    ),
}
