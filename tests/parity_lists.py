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
    NOT_IN_JSON,
    NOT_IN_TEXT,
    UNLABELLED,
    Exempt,
    Gap,
    Key,
)

# Where the work-package reference lists' and activities' gaps are closed
# (#277 area 7).
REFERENCES_TEXT = (
    "the work-package reference lists and activities area's parity text pull "
    "request (ADR 0006 Q7, as amended by ADR 0008), before 2.0.0rc1"
)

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

# Where the sprints gaps are closed (#277 area 6).
SPRINTS_TEXT = (
    "the sprints area's parity text pull request (ADR 0006 Q7, as amended by "
    "ADR 0008), before 2.0.0rc1"
)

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
        "work-package reads and hierarchy since its area 5; the work-package "
        "reference lists and activities, #277's area 7, list their own lists "
        "below), in the wording "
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
    # work-package reference lists, activities and allowed values (#277 area
    # 7: migrated byte-identical, ADR 0006 Q7 as amended by ADR 0008).
    #
    # The lists say when they are complete only once the area's text pull
    # request turns it on (#368).
    **{
        (tool, "complete list", NOT_IN_TEXT): Gap(
            REFERENCES_TEXT,
            "the list renderer calls pagination_footer without say_complete, "
            "so a list whose first page holds every item gets no footer (#368)",
        )
        for tool in (
            "list_types",
            "list_statuses",
            "list_priorities",
            "list_work_package_activities",
        )
    },
    # An activity's user by name only, its comment cut at 150 characters,
    # and its changes past the third counted, not printed: no other tool gives
    # an activity whole.
    ("list_work_package_activities", "items[].user.id", NOT_IN_TEXT): Gap(
        REFERENCES_TEXT,
        "a reference's ID is a fact (ADR 0006, Q2): the text names the user "
        "who made an activity without the user's ID",
    ),
    ("list_work_package_activities", "items[].comment", ABRIDGED): Gap(
        REFERENCES_TEXT,
        "the list shows a comment's first 150 characters and then '...', and "
        "no tool gives an activity whole, so it isn't an abridged value its "
        "detail tool gives (ADR 0006, Q4)",
    ),
    ("list_work_package_activities", "items[].details[]", NOT_IN_TEXT): Gap(
        REFERENCES_TEXT,
        "the list prints an activity's first three changes and counts the "
        "others ('... and 2 more'), which the JSON gives",
    ),
    # The allowed-values report: the changes the call proposed are echoed
    # from hidden values (#277, Q1 (a); ADR 0004's echoed kind), which ADR
    # 0006 Q4 makes a gap; an allowed value's ID isn't called one ("7: New");
    # and the report prints each value on one line (#423), a text cut to its
    # first 200 characters and "…", though it isn't a list (#419).
    **{
        ("get_work_package_allowed_values", where, NOT_IN_JSON): Gap(
            REFERENCES_TEXT,
            "a value the call gave that the text echoes is a gap (ADR 0006, "
            f"Q4): the heading repeats the proposed {what} from a hidden value "
            "(AllowedValuesReport, #277 Q1 (a)), which the text pull request "
            "publishes",
        )
        for where, what in (
            ("type change: argument type_id", "type (type_id)"),
            ("status change: argument status_id", "status (status_id)"),
            ("create form: argument type_id", "type (type_id)"),
            ("create form, workspace: argument type_id", "type (type_id)"),
            ("create form: argument status_id", "status (status_id)"),
            ("create form, workspace: argument status_id", "status (status_id)"),
            (
                "project proposed: argument project_id",
                "project to move to (project_id)",
            ),
        )
    },
    (
        "get_work_package_allowed_values",
        "every kind: get_work_package _links.costsByType.href",
        NOT_IN_JSON,
    ): Gap(
        REFERENCES_TEXT,
        "the text prints costsByType's link (OpenProject 15-16) as 1.x did, "
        "'? (ID: summarized_costs_by_type)', from a hidden value (ADR 0004's "
        "sent kind): its href ends in no ID, so its reference has a null ID, "
        "as an undisclosed one has. How the JSON gives a link that is no "
        "resource is open for the maintainers (#277)",
    ),
    ("get_work_package_allowed_values", "fields[].allowed_values[].id", UNLABELLED): (
        Gap(
            REFERENCES_TEXT,
            "an allowed value's ID leads it as '7: New', not as an ID",
        )
    ),
    (
        "get_work_package_allowed_values",
        "fields[].allowed_values[].name",
        NOT_IN_TEXT,
    ): (
        Gap(
            REFERENCES_TEXT,
            "the report joins an allowed value's name on one line (#423), but "
            "it isn't a list, where whitespace is layout (#419): a name of "
            "several lines isn't printed as sent",
        )
    ),
    **{
        ("get_work_package_allowed_values", f"fields[].{value}", NOT_IN_TEXT): Gap(
            REFERENCES_TEXT,
            "the report prints a text value on one line, cut to its first 200 "
            "characters and '…' (#350), but it isn't a list, so a text of "
            "several lines, or a longer one, isn't printed as sent. Until the "
            "text pull request closes it, the entry also hides any other value "
            "of this path left out of the text (a date, a number, a boolean): "
            "the byte-for-byte tests of the text guard those "
            "(test_work_package_references, the contract tests)",
        )
        for value in ("current", "proposed")
    },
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
    # sprints (#277 area 6: migrated byte-identical, ADR 0006 Q7 as amended
    # by ADR 0008). The two work-package lists keep the item lines they
    # printed before the work-package reads' text pull request (area 5)
    # rewrote the shared work_package_list (presentation/sprints.py), so
    # their items have the gaps that area closed in its own lists; this
    # area's text pull request closes them.
    #
    # A sprint's defining project: the text prints the link's title, as
    # sent (the hidden project_link, ADR 0004's "sent" kind), without the
    # project's ID.
    **{
        ("list_sprints" if "items" in where else "get_sprint", where, NOT_IN_TEXT): (
            Gap(
                SPRINTS_TEXT,
                "a reference's ID is a fact (ADR 0006, Q2): the sprint's "
                "Project line names its defining project without its ID",
            )
        )
        for where in (
            "items[].project.id",
            "project: items[].project.id",
            "every sprint: items[].project.id",
            "active: items[].project.id",
            "project.id",
            "active: project.id",
            "planned: project.id",
        )
    },
    # list_sprints' heading and empty answer echo the project the call gave,
    # which the result keeps hidden (project_id_given; #277, Q1 (a)); the
    # status it gave is echoed too (status_given), which the check can't
    # see, since another status changes the sprints listed in both forms:
    # the text pull request settles the two together. Only the "project"
    # case gives a project: the other two read every sprint, as recorded.
    ("list_sprints", "project: argument project_id", NOT_IN_JSON): Gap(
        SPRINTS_TEXT,
        "the heading echoes the project the call gave, which the result keeps "
        "hidden (#277, Q1 (a)); ADR 0006, Q4: an echoed value is a gap, closed "
        "by printing a published field or by leaving the echo out",
    ),
    # The work-package lists' items: a reference's ID, the displayId and the
    # parent, and a milestone without its date, which the work-package lists
    # print since area 5's text pull request. The sprint lists keep their
    # old item lines until this area's text pull request (#277, decision 1
    # of 2026-12-08: option (b)), as a copy in presentation/sprints.py. The
    # recorded sprint's work package has no assignee or parent, so only the
    # samples find those.
    **{
        (tool, f"items[].{field}", NOT_IN_TEXT): Gap(
            SPRINTS_TEXT,
            f"a listed work package's line doesn't give its {what}, which the "
            "item publishes (the sprint lists keep the item lines they printed "
            "before the work-package reads' text pull request); "
            "get_work_package's text does",
        )
        for tool in ("list_sprint_work_packages", "list_backlog_work_packages")
        for field, what in (
            (
                field,
                {
                    "display_id": "displayId",
                    "parent.id": "parent",
                    "parent.name": "parent",
                    "is_milestone": "milestone (one without its date prints "
                    "like any work package without dates)",
                }.get(field, f"{field.removesuffix('.id')}'s ID"),
            )
            for field in (
                "type.id",
                "status.id",
                "priority.id",
                "assignee.id",
                "display_id",
                "parent.id",
                "parent.name",
                "is_milestone",
            )
        )
    },
    # The lists' shared pieces (ADR 0006, (v)). list_sprints prints its
    # notices (at the top, as the warning of a cut scan) and the shared
    # footer; the two work-package lists return their first page only and
    # print "Showing first N of M." in place of a footer (#277, Q22 (a)).
    ("list_sprints", "page.truncated", NOT_IN_TEXT): Gap(
        SPRINTS_TEXT,
        "the list renderer doesn't print truncation_warning (ADR 0006, (v)): "
        "a status scan cut at its safety limit is said by the scan_capped "
        "notice instead, which gives the lower-bound total",
    ),
    **{
        (tool, "complete list", NOT_IN_TEXT): Gap(
            "#368",
            "the list doesn't say that it holds every item; the area's text "
            "pull request turns it on, as the maintainers decided on "
            "2026-12-06 (#368)",
        )
        for tool in (
            "list_sprints",
            "list_sprint_work_packages",
            "list_backlog_work_packages",
        )
    },
    **{
        (tool, where, NOT_IN_TEXT): Gap(SPRINTS_TEXT, why)
        for tool in ("list_sprint_work_packages", "list_backlog_work_packages")
        for where, why in (
            (
                "notices[].message",
                "the list renderer doesn't print notices_block (ADR 0006, "
                "(v)); the tool sends no notice today, so no answer is wrong",
            ),
            (
                "page.truncated",
                "the list prints its own 'Showing first N of M.' line, not "
                "truncation_warning (ADR 0006, (v)); it says the page is cut, "
                "but not how to see the rest: the tool takes no offset, so a "
                "larger page_size (up to 100) or, past 100, narrower filters",
            ),
            (
                "page.next_offset",
                "the list renderer doesn't print pagination_footer (ADR 0006, "
                "(v)); the tool takes no offset, so its page never has a next "
                "offset (#277, Q22 (a)) and no answer is wrong",
            ),
            (
                "past the end",
                "the list renderer doesn't print pagination_footer (ADR 0006, "
                "(v)); the tool reads its first page only, which is never past "
                "the end, so no answer is wrong",
            ),
        )
    },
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
