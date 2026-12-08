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
    Exempt,
    Gap,
    Key,
)

# Where the work-package reads and hierarchy gaps are closed (#277 area 5).
WORK_PACKAGES_TEXT = (
    "the work-package reads and hierarchy area's parity text pull request "
    "(ADR 0006 Q7, as amended by ADR 0008), before 2.0.0rc1"
)

# The cases of the work-package lists and of get_work_package
# (tests/result_cases.py): a finding of the recorded responses starts with
# the case's label; a sample's has none.
_LISTED = ("all", "overdue", "due soon", "top level", "progress")
_GOT = ("parent", "child", "milestone", "plain")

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
        " and memberships since its area 4, projects since its area 10; the "
        "work-package reads and hierarchy, #277's area 5, list their own lists "
        "below), in the wording 'Showing 1-3 of 3 news entries total: the whole "
        "list', and the shared default stays as it is; the per-list "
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
    # work-package reads and hierarchy (#277 area 5: migrated byte-identical,
    # ADR 0006 Q7 as amended by ADR 0008). Every list of work packages prints
    # through presentation/work_packages.py's work_package_list, which the
    # sprint lists will share (area 6).
    #
    # A reference's ID: the text names a work package's type, status,
    # priority and assignee without their IDs (the list and get_work_package
    # alike). Recorded lists have no assignee on some majors' cases, so the
    # assignee's key is listed where a case or a sample finds it.
    **{
        (tool, f"{prefix}{field}.id", NOT_IN_TEXT): Gap(
            WORK_PACKAGES_TEXT,
            "a reference's ID is a fact (ADR 0006, Q2): the text names the "
            f"{field.removeprefix('items[].')} without its ID",
        )
        for tool, prefixes, fields in (
            (
                "list_work_packages",
                ("", *(f"{label}: " for label in _LISTED)),
                ("items[].type", "items[].status", "items[].priority"),
            ),
            (
                "search_work_packages",
                ("",),
                (
                    "items[].type",
                    "items[].status",
                    "items[].priority",
                    "items[].assignee",
                ),
            ),
            (
                "list_work_package_children",
                ("",),
                (
                    "items[].type",
                    "items[].status",
                    "items[].priority",
                    "items[].assignee",
                ),
            ),
            (
                "get_work_package",
                ("", *(f"{label}: " for label in _GOT)),
                ("type", "status", "priority"),
            ),
        )
        for prefix in prefixes
        for field in fields
    },
    **{
        (tool, where, NOT_IN_TEXT): Gap(
            WORK_PACKAGES_TEXT,
            "a reference's ID is a fact (ADR 0006, Q2): the text names the "
            "assignee without its ID",
        )
        for tool, where in (
            ("list_work_packages", "items[].assignee.id"),
            ("list_work_packages", "overdue: items[].assignee.id"),
            ("list_work_packages", "due soon: items[].assignee.id"),
            ("list_work_packages", "top level: items[].assignee.id"),
            ("get_work_package", "assignee.id"),
            ("get_work_package", "parent: assignee.id"),
        )
    },
    # What a list item publishes that its line doesn't print: the displayId
    # (ADR 0002, D6; "PROJ-42" where the instance uses project-based IDs,
    # 17.4+) and the parent (#277, Q21 (b)). get_work_package prints both.
    **{
        (tool, f"{prefix}items[].{field}", NOT_IN_TEXT): Gap(
            WORK_PACKAGES_TEXT,
            f"a listed work package's line doesn't give its {what}, which the "
            "item publishes; get_work_package's text does",
        )
        for tool, prefixes, fields in (
            (
                "list_work_packages",
                ("", *(f"{label}: " for label in _LISTED)),
                ("display_id",),
            ),
            (
                "list_work_packages",
                ("", "overdue: ", "due soon: "),
                ("parent.id", "parent.name"),
            ),
            (
                "search_work_packages",
                ("",),
                ("display_id", "parent.id", "parent.name"),
            ),
            (
                "list_work_package_children",
                ("",),
                ("display_id", "parent.id", "parent.name"),
            ),
        )
        for prefix in prefixes
        for field, what in (
            (field, {"display_id": "displayId"}.get(field, "parent"))
            for field in fields
        )
    },
    # A milestone without its date reads like any work package without
    # dates: the text says "Date" rather than "Start" and "Due" only when
    # there is a date to print.
    **{
        (tool, where, NOT_IN_TEXT): Gap(
            WORK_PACKAGES_TEXT,
            "the text doesn't say that a work package is a milestone: a "
            "milestone without its date prints like any work package "
            "without dates",
        )
        for tool, where in (
            ("list_work_packages", "items[].is_milestone"),
            ("search_work_packages", "items[].is_milestone"),
            ("list_work_package_children", "items[].is_milestone"),
            ("get_work_package", "is_milestone"),
            ("get_work_package", "plain: is_milestone"),
        )
    },
    # The lists' shared pieces (ADR 0006, (v)). list_work_packages prints its
    # notices; search and children send none today, so no answer is wrong.
    # None of the three prints truncation_warning: only list_work_packages'
    # scan can stop at a safety limit, and its scan_capped notice says so.
    **{
        (tool, "notices[].message", NOT_IN_TEXT): Gap(
            WORK_PACKAGES_TEXT,
            "the list renderer doesn't print notices_block (ADR 0006, (v)); "
            "the tool sends no notice today, so no answer is wrong",
        )
        for tool in ("search_work_packages", "list_work_package_children")
    },
    **{
        (tool, "page.truncated", NOT_IN_TEXT): Gap(
            WORK_PACKAGES_TEXT,
            "the list renderer doesn't print truncation_warning (ADR 0006, "
            f"(v)); {why}",
        )
        for tool, why in (
            (
                "list_work_packages",
                "a scan cut at its safety limit (no_parent_only, a percentage "
                "range) is said by the scan_capped notice instead, and "
                "truncation_warning as it stands would print that page's "
                "lower-bound total as exact; how to close the gap is left "
                "open for the area's text pull request",
            ),
            (
                "search_work_packages",
                "the search reads one window (page_of_window), which is never "
                "cut, so no answer is wrong today",
            ),
            (
                "list_work_package_children",
                "the children are read one window at a time (page_of_window), "
                "which is never cut, so no answer is wrong today",
            ),
        )
    },
    **{
        (tool, "complete list", NOT_IN_TEXT): Gap(
            "#368",
            "the list doesn't say that it holds every work package; the "
            "area's text pull request turns it on with say_complete=True, as "
            "the maintainers decided on 2026-12-06 (#368)",
        )
        for tool in (
            "list_work_packages",
            "search_work_packages",
            "list_work_package_children",
        )
    },
    # search_work_packages' heading echoes the query, which the result keeps
    # hidden (query_given; #277, Q1 (a)): ADR 0006, Q4 makes the echo a gap.
    # Its empty answer also echoes the project and the open-only flag
    # (project_id_given, active_only_given), which no recorded search
    # shows: the text pull request settles the three together.
    ("search_work_packages", "argument query", NOT_IN_JSON): Gap(
        WORK_PACKAGES_TEXT,
        "the heading echoes the query the call gave, which the result keeps "
        "hidden (#277, Q1 (a)); ADR 0006, Q4: an echoed value is a gap, "
        "closed by printing a published field or by leaving the echo out",
    ),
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
    # by ADR 0008). The two work-package lists print the shared
    # work_package_list of presentation/work_packages.py, so their items
    # have the gaps of the work-package lists above, which the work-package
    # reads' text pull request closes (area 5), not this area's.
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
    # parent, and a milestone without its date, as in the work-package lists
    # above. They come from the shared work_package_list, so the work-package
    # reads' text pull request (area 5), which rewrites its lines, closes
    # them, not this area's. Whichever of that pull request and this
    # migration merges second removes these entries and updates the sprint
    # lists' byte-identity checks (tests/test_sprint_results.py, TEXT_BEFORE
    # in tests/contract/test_contract.py). The recorded sprint's work package
    # has no assignee or parent, so only the samples find those.
    **{
        (tool, f"items[].{field}", NOT_IN_TEXT): Gap(
            WORK_PACKAGES_TEXT,
            f"a listed work package's line doesn't give its {what}, which the "
            "item publishes (the shared work_package_list, whose lines the "
            "work-package reads' text pull request rewrites); "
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
