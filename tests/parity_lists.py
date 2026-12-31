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

Each area's migration (#277) added its result cases (tests/result_cases.py)
and its entries here, in a section of its own, and its parity text pull
request removed its gaps (ADR 0006 Q7, as amended by ADR 0008).

Keys are (scope, where, effect): see tests/parity.py. Run
``uv run pytest tests/test_parity.py`` to see what the check finds.
"""

from dataclasses import dataclass

from parity import (
    ABRIDGED,
    NOT_IN_TEXT,
    RAISES,
    Exempt,
    Gap,
    Key,
)

_WOULD_MAIL = "with notifications on, OpenProject would e-mail the participants unasked"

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
    # The status explanation is cut like the description (#484).
    ("list_projects", "items[].status_explanation", ABRIDGED): Exempt(
        "abridged",
        "the list, in both views, joins a status explanation's lines with "
        "single spaces and shows its first 100 characters and then '...' "
        "(presentation/projects.py, _preview, DESCRIPTION_PREVIEW); "
        "get_project gives it whole",
    ),
    # update_work_package_comment (#59) refuses a comment of another work
    # package than the call's, so neither ID can change alone. That the text
    # gives the work package's ID is checked on the samples.
    **{
        ("update_work_package_comment", where, RAISES): Exempt(
            "raises",
            "the call's work package and the comment's must be the same: the "
            "tool refuses any other before it writes "
            "(tests/test_comment_edits.py)",
        )
        for where in (
            "argument work_package_id",
            "get_activity _links.workPackage.href",
        )
    },
    # The tools that write meetings refuse, before they write, what
    # OpenProject would refuse or e-mail people about (#661).
    **{
        (tool, where, RAISES): Exempt(
            "raises",
            f"{why}: the tool refuses it before it writes "
            "(tests/test_meeting_writes.py)",
        )
        for tool, where, why in (
            ("update_meeting", "get_meeting notify", _WOULD_MAIL),
            ("delete_meeting", "single: get_meeting notify", _WOULD_MAIL),
            (
                "delete_meeting",
                "series: get_meeting template",
                "a series' template goes only with the series",
            ),
            (
                "delete_meeting_section",
                "get_meeting_section backlog",
                "the backlog can't be deleted",
            ),
            (
                "update_meeting_agenda_item",
                "get_meeting_agenda_item itemType",
                "an item that is a work package has no title of its own",
            ),
            *(
                ("add_meeting_outcome", f"{case}: {where}", why)
                for case in ("decision", "work package")
                for where, why in (
                    (
                        "get_meeting state",
                        "outcomes are taken only while the meeting is in progress",
                    ),
                    (
                        "get_meeting_agenda_item _embedded.section.backlog",
                        "an item of the backlog takes no outcome",
                    ),
                )
            ),
        )
    },
}

GAPS: dict[Key, Gap] = {
    # shared pieces: none. Every list's footer says when its first page
    # holds the whole list, in the singular for one (#368, #418); the
    # per-list check (list_piece_findings) asks every list for it.
    #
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
    # relations: none. Their parity text pull request closed their gaps
    # (#277 area 9: the list's shared pieces, its heading in the singular
    # for one, the update's two work packages, and the writes' rescheduling
    # report in full: the work packages checked, a cut check as incomplete
    # and a failed one as checking nothing, and each change by its published
    # field name). The report joins a moved work package's subject onto one
    # line (#423, point 3), which needs no entry: it is a bullet list, and
    # the check compares its items with whitespace collapsed (parity.py,
    # LISTED_PARTS).
    #
    # work-package writes: none. Their parity text pull request closed
    # their gaps (#277 area 8: a created or updated work package as
    # get_work_package gives it, every field on a line of its own, an empty
    # one too, with its times, its displayId, its references' IDs, its lock
    # version, its description whole and a milestone without its date as a
    # milestone; a reference the API key can't see as hidden; each change
    # by its published name, a description OpenProject filled in whole; the
    # text from the published fields only, no longer the hidden fields_given
    # it echoed; a custom field's text whole; a delete's every descendant,
    # relation, kept and unchecked work package; a comment's whole text,
    # kind, user's ID and changes; and the rescheduling report in full, as
    # the relation writes print it: the work packages checked, a cut check
    # as incomplete and a failed one as checking nothing, and each change
    # by its published field name).
}


@dataclass(frozen=True)
class Allowed:
    """Why the description check lets a reference pass:

    - "value": an input value that shares its name with a result field
      (``created_at`` as a ``sort_by`` value);
    - "pending": about a tool that returns ``str`` (``tool``, in
      ``PENDING``), whose text is its only form, so "the footer" is right
      (Q9); the entry fails once the tool has left ``PENDING``. None is
      left since every area moved (#277);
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
    # copy_project (#61): a part to copy is named as the call takes it, and
    # one of them matches the rescheduling report's field
    ("copy_project", "work_packages"): Allowed(
        "value", "the example's copy value, not the result field"
    ),
    ("copy_project copy", "work_packages"): Allowed(
        "value", "a copy value, not the result field"
    ),
}
