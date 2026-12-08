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
    FALSE_ELLIPSIS,
    NOT_IN_JSON,
    NOT_IN_TEXT,
    UNLABELLED,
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

# Where the projects gaps are closed (#277 area 10).
PROJECTS_TEXT = (
    "the projects area's parity text pull request (ADR 0006 Q7, as amended "
    "by ADR 0008), before 2.0.0rc1"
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
    # projects (#277 area 10). The flat list also joins a description's
    # lines (#423), which needs no entry (#419); only the cut is listed.
    ("list_projects", "items[].description", ABRIDGED): Exempt(
        "abridged",
        "the flat list joins a description's lines with single spaces and "
        "shows its first 100 characters and then '...' "
        "(presentation/projects.py, DESCRIPTION_PREVIEW); get_project gives "
        "it whole",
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
        " and memberships since its area 4; the work-package reads and "
        "hierarchy, #277's area 5, list their own lists below), in the "
        "wording 'Showing 1-3 of 3 news entries total: the whole list', and "
        "the shared default stays as it is; the per-list "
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
    # projects (#277 area 10: migrated byte-identical, ADR 0006 Q7 as amended
    # by ADR 0008). A "where" with a label ("workspaces: ...") is the result
    # table's case (tests/result_cases.py); the samples' findings carry none.
    #
    # list_projects: the flat list prints no parent at all; the tree prints
    # a parent only for a project at its top whose parent isn't listed, as
    # "Parent: <kind> <id> (not in this list)", without its name and without
    # calling the number an ID. The flat list prints "..." after every
    # description, and the tree prints none.
    #
    # Not listed, because the check can't find it: a project whose parent
    # the API key can't see (parent {id: null, name: null}, parent_kind null;
    # the member key's recorded list, projects_collection_as_member) reads in
    # both views like a top-level one (parent null). The flat list prints no
    # parent, and the tree puts the project at its top without a Parent line.
    # The sample check skips null leaves, and the result table leaves that
    # recording out (tests/contract/test_contract.py), so a key for it would
    # fail as "fixed, still in GAPS". The projects text pull request closes it
    # with these gaps, as area 4's closed the global membership's null
    # project. Nor can the check find that a project item's own kind,
    # "project", isn't printed (the label names only a program's or
    # portfolio's): the header "Found N project(s)" holds the word.
    **{
        ("list_projects", where, effect): Gap(PROJECTS_TEXT, reason)
        for where, effect, reason in (
            (
                "items[].parent.id",
                NOT_IN_TEXT,
                "the flat list doesn't give a project's parent; the tree gives "
                "it only for a project at its top whose parent isn't listed "
                "and has an ID",
            ),
            (
                "items[].parent.id",
                UNLABELLED,
                "the tree's 'Parent: project 77 (not in this list)' doesn't "
                "call the number an ID",
            ),
            ("items[].parent.name", NOT_IN_TEXT, "neither view names the parent"),
            (
                "items[].parent_kind",
                NOT_IN_TEXT,
                "the flat list doesn't give the parent's kind; the tree gives "
                "it only for a project at its top whose parent isn't listed "
                "and has an ID",
            ),
            (
                "items[].description",
                NOT_IN_TEXT,
                "the tree (show_hierarchy) prints no description",
            ),
            (
                "items[].description",
                FALSE_ELLIPSIS,
                "the flat list prints '...' after every description, also one "
                "it didn't cut",
            ),
        )
    },
    # The same, as the result table finds them on the recorded lists.
    **{
        ("list_projects", f"{label}: {where}", NOT_IN_TEXT): Gap(
            PROJECTS_TEXT, f"the {view} doesn't give {what}; {why}"
        )
        for label, where, view, what, why in (
            *(
                (
                    "subprojects",
                    where,
                    "flat list",
                    what,
                    "the recorded list holds a subproject",
                )
                for where, what in (
                    ("items[].parent.id", "a project's parent"),
                    ("items[].parent.name", "a project's parent"),
                    ("items[].parent_kind @kind", "the parent's kind"),
                )
            ),
            *(
                (
                    "workspaces",
                    where,
                    "flat list",
                    what,
                    "the recorded list (OpenProject 17+) holds a program in a "
                    "portfolio and a project in the program",
                )
                for where, what in (
                    ("items[].parent.id", "a project's parent"),
                    ("items[].parent.name", "a project's parent"),
                    ("items[].parent_kind @kind", "the parent's kind"),
                )
            ),
            (
                "workspaces, tree",
                "items[].parent.name",
                "tree",
                "the parent's name",
                "the recorded list (OpenProject 17+) holds a program in a "
                "portfolio and a project in the program",
            ),
            (
                "workspaces, tree",
                "items[].parent_kind @kind",
                "tree",
                "the kind of a parent it lists",
                "the recorded list (OpenProject 17+) holds a program in a "
                "portfolio and a project in the program",
            ),
            *(
                (
                    label,
                    "items[].description",
                    "tree",
                    "a description",
                    "it prints none",
                )
                for label in ("admin key, tree", "workspaces, tree")
            ),
        )
    },
    # show_hierarchy decides the text's layout and nothing in the structured
    # content, which is the flat list with each project's parent either way
    # (ADR 0002, part 5, "Structure"): a hidden presentation flag (ADR 0004,
    # D1's first kind). The text echoes it ("in hierarchical view"), which
    # ADR 0006, Q4 counts as a gap, not an exemption.
    **{
        ("list_projects", f"{label}: argument show_hierarchy", NOT_IN_JSON): Gap(
            PROJECTS_TEXT,
            "the text shows the list as a tree and says 'in hierarchical "
            "view' when the call asks for it; the structured content is the "
            "same flat list either way. Whether the result publishes the "
            "choice, or the layout counts as no fact, is for the text pull "
            "request",
        )
        for label in (
            "admin key",
            "admin key, tree",
            "subprojects",
            "workspaces",
            "workspaces, tree",
        )
    },
    # The list's shared pieces (ADR 0006, (v)): it is read whole, up to the
    # safety limit (page_of_fetch_all), whose cut its header states in words
    # of its own.
    ("list_projects", "notices[].message", NOT_IN_TEXT): Gap(
        PROJECTS_TEXT,
        "the list renderer doesn't print notices_block (ADR 0006, (v)); "
        "list_projects sends no notice today, so no answer is wrong",
    ),
    ("list_projects", "page.truncated", NOT_IN_TEXT): Gap(
        PROJECTS_TEXT,
        "the list renderer doesn't print truncation_warning (ADR 0006, (v)): "
        "its header says 'Showing 1 of 1500 project(s) -- the list is "
        "truncated' instead, in words of its own",
    ),
    ("list_projects", "page.next_offset", NOT_IN_TEXT): Gap(
        PROJECTS_TEXT,
        "the list renderer doesn't print pagination_footer (ADR 0006, (v)); "
        "list_projects takes no offset and reads the list whole, so its page "
        "never has a next one and no answer is wrong today",
    ),
    ("list_projects", "past the end", NOT_IN_TEXT): Gap(
        PROJECTS_TEXT,
        "the same: without the footer an empty page past the end wouldn't "
        "give the total; list_projects takes no offset, so it never reads one",
    ),
    ("list_projects", "complete list", NOT_IN_TEXT): Gap(
        "#368",
        "the list doesn't say that it holds every project; the area's text "
        "pull request turns it on with say_complete=True, as the maintainers "
        "decided on 2026-12-06 (#368)",
    ),
    # get_project
    ("get_project", "kind", NOT_IN_TEXT): Gap(
        PROJECTS_TEXT,
        "the heading gives the kind capitalized ('✅ Project #7', '✅ "
        "Program #10'), not as the published value project, program or "
        "portfolio",
    ),
    ("get_project", "parent_kind", NOT_IN_TEXT): Gap(
        PROJECTS_TEXT,
        "the parent line names a program's or portfolio's kind ('Launch "
        "(program #2)') but not a project's ('Platform (#2)')",
    ),
    # The confirmations: create_project's gives the name, ID, identifier,
    # the public and active flags and the parent by name and ID;
    # update_project's the name, identifier and the two flags.
    **{
        (tool, where, NOT_IN_TEXT): Gap(PROJECTS_TEXT, reason)
        for tool, paths, reason in (
            (
                "create_project",
                ("kind",),
                "the confirmation doesn't say what it created (a project: "
                "create_project creates no program or portfolio)",
            ),
            (
                "create_project",
                ("description", "subproject: description", "in a program: description"),
                "the confirmation doesn't give the description",
            ),
            (
                "create_project",
                (
                    f"{label}{path}{precision}"
                    for label in ("", "subproject: ", "in a program: ")
                    for path in ("created_at", "updated_at")
                    for precision in ("", " @precision")
                    if label or not precision
                ),
                "the confirmation doesn't say when the project was created "
                "and last changed",
            ),
            (
                "create_project",
                (
                    "parent_kind",
                    "subproject: parent_kind @kind",
                    "in a program: parent_kind @kind",
                ),
                "the confirmation names the parent and its ID, not its kind "
                "(a program, on OpenProject 17+)",
            ),
            (
                "update_project",
                ("kind",),
                "the confirmation doesn't say what the project is",
            ),
            (
                "update_project",
                ("description",),
                "the confirmation doesn't give the description",
            ),
            (
                "update_project",
                ("parent.id", "parent.name", "parent_kind", "parent_kind @kind"),
                "the confirmation doesn't give the parent, also when parent_id "
                "moved the project",
            ),
            (
                "update_project",
                (
                    f"{path}{precision}"
                    for path in ("created_at", "updated_at")
                    for precision in ("", " @precision")
                ),
                "the confirmation doesn't say when the project was created "
                "and last changed",
            ),
        )
        for where in paths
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
