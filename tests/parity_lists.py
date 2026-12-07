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

# Where a gap is closed.
TIME_ENTRIES_TEXT = (
    "the time entries area's parity text pull request (ADR 0006 Q7, as "
    "amended by ADR 0008), before 2.0.0rc1"
)
# What else the hours gaps of a list entry and an update's answer cover.
RUNNING_TIMER = (
    "; it also prints an entry whose timer is running (hours null) as "
    "'Hours: 0.0', the same as a 0-hour entry, where the JSON gives null: "
    "the parity check skips nulls, so the text pull request makes the two "
    "read differently and changes test_a_running_timer_prints_0_hours"
)

# Where the users and memberships gaps are closed (#277 area 4).
USERS_TEXT = (
    "the users and memberships area's parity text pull request (ADR 0006 Q7, "
    "as amended by ADR 0008), before 2.0.0rc1"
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
        "2), in the wording 'Showing 1-3 of 3 news entries total: the whole "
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
    # time entries (#277 area 3: migrated byte-identical, ADR 0006 Q7 as
    # amended by ADR 0008).
    # The hours: the text rounds them to two decimals (round(hours, 2)), so
    # a duration that isn't a whole hundredth of an hour (20 minutes: 0.333...
    # hours) prints 0.33 where the JSON has every digit. It also prints an
    # entry whose timer is running (hours null) as "Hours: 0.0", the same as
    # a 0-hour entry: the text states 0 hours where the JSON says there is no
    # value yet. The parity check can't see that (it skips null leaves:
    # _picked, changes(), sample_findings), so it has no key of its own: it
    # rides on the hours gaps below, and the text pull request closes it
    # with a test of its own (tests/test_cov_time_entries.py,
    # test_a_running_timer_prints_0_hours). A list entry and an update's
    # answer can have one; a create sends hours greater than 0, and the
    # total is published as counting a running timer as 0.
    **{
        (tool, where, NOT_IN_TEXT): Gap(
            TIME_ENTRIES_TEXT,
            f"the text rounds {name} to two decimals ('Hours: 120.33' for "
            "120 hours 20 minutes), the JSON gives every digit; whether the "
            "text prints more or the JSON rounds too is for the text pull "
            f"request{running}",
        )
        for tool, where, name, running in (
            (
                "list_time_entries",
                "items[].hours",
                "an entry's hours",
                RUNNING_TIMER,
            ),
            ("list_time_entries", "total_hours", "the total", ""),
            ("create_time_entry", "hours", "the hours", ""),
            ("update_time_entry", "hours", "the hours", RUNNING_TIMER),
        )
    },
    ("list_time_entries", "notices[].message", NOT_IN_TEXT): Gap(
        TIME_ENTRIES_TEXT,
        "the list renderer doesn't print notices_block (ADR 0006, (v)); "
        "list_time_entries sends no notice today, so no answer is wrong",
    ),
    ("list_time_entries", "page.next_offset", NOT_IN_TEXT): Gap(
        TIME_ENTRIES_TEXT,
        "the list renderer doesn't print pagination_footer (ADR 0006, (v)); "
        "list_time_entries takes no offset and reads the list whole "
        "(page_of_fetch_all), so its page never has a next one and no answer "
        "is wrong today",
    ),
    ("list_time_entries", "past the end", NOT_IN_TEXT): Gap(
        TIME_ENTRIES_TEXT,
        "the same: without the footer an empty page past the end wouldn't "
        "give the total; list_time_entries takes no offset, so it never reads "
        "one",
    ),
    ("list_time_entries", "complete list", NOT_IN_TEXT): Gap(
        "#368",
        "the list doesn't say that it holds every entry; the area's text pull "
        "request turns it on with say_complete=True, as the maintainers "
        "decided on 2026-12-06 (#368)",
    ),
    # A write's confirmation names the work package, user and activity
    # without their IDs; update_time_entry's names neither the work package
    # nor the user.
    **{
        (tool, where, NOT_IN_TEXT): Gap(
            TIME_ENTRIES_TEXT,
            f"a reference's ID is a fact (ADR 0006, Q2): the confirmation {how}",
        )
        for tool, where, how in (
            (
                "create_time_entry",
                "work_package.id",
                "names the work package by its subject, without its ID",
            ),
            ("create_time_entry", "user.id", "names the user without its ID"),
            (
                "create_time_entry",
                "activity.id",
                "names the activity without its ID",
            ),
            (
                "update_time_entry",
                "activity.id",
                "names the activity without its ID",
            ),
        )
    },
    **{
        ("update_time_entry", where, NOT_IN_TEXT): Gap(
            TIME_ENTRIES_TEXT,
            f"the confirmation doesn't give the entry's {name}, which the "
            "result publishes; list_time_entries' text does",
        )
        for where, name in (
            ("work_package.id", "work package"),
            ("work_package.name", "work package"),
            ("user.id", "user"),
            ("user.name", "user"),
        )
    },
    ("list_time_entry_activities", "notices[].message", NOT_IN_TEXT): Gap(
        TIME_ENTRIES_TEXT,
        "the list renderer doesn't print notices_block (ADR 0006, (v)); "
        "list_time_entry_activities sends no notice today, so no answer is "
        "wrong",
    ),
    ("list_time_entry_activities", "page.truncated", NOT_IN_TEXT): Gap(
        TIME_ENTRIES_TEXT,
        "the list renderer doesn't print truncation_warning (ADR 0006, (v)); "
        "the activities come whole from the time entry form and the page is "
        "page_of_list's, which never cuts, so no answer is wrong today",
    ),
    ("list_time_entry_activities", "page.next_offset", NOT_IN_TEXT): Gap(
        TIME_ENTRIES_TEXT,
        "the list renderer doesn't print pagination_footer (ADR 0006, (v)); "
        "list_time_entry_activities takes no offset and its page never has a "
        "next one, so no answer is wrong today",
    ),
    ("list_time_entry_activities", "past the end", NOT_IN_TEXT): Gap(
        TIME_ENTRIES_TEXT,
        "the same: without the footer an empty page past the end wouldn't "
        "give the total; list_time_entry_activities takes no offset, so it "
        "never reads one",
    ),
    ("list_time_entry_activities", "complete list", NOT_IN_TEXT): Gap(
        "#368",
        "the list doesn't say that it holds every activity; the area's text "
        "pull request turns it on with say_complete=True, as the maintainers "
        "decided on 2026-12-06 (#368)",
    ),
    #
    # users and roles (#277 area 4: migrated byte-identical, ADR 0006 Q7 as
    # amended by ADR 0008).
    # Whether a user is an administrator: OpenProject tells admins only, so
    # admin is null for a member's API key; the list prints the line only
    # for an administrator, and get_user prints "No" for null as for false.
    ("list_users", "items[].admin", NOT_IN_TEXT): Gap(
        USERS_TEXT,
        "the list prints '✓ Administrator' for an administrator and nothing "
        "otherwise, so a user who isn't one (false) and one the API key may "
        "not know about (null, a member's key) read the same",
    ),
    ("get_user", "admin", NOT_IN_TEXT): Gap(
        USERS_TEXT,
        "the text prints 'Admin: No' for null (a member's API key, which "
        "OpenProject doesn't tell) as for false",
    ),
    # A role's kind: the text says what it means ("built-in: can't be given
    # in a project"), not the published value ("builtin", "other").
    **{
        (tool, where, NOT_IN_TEXT): Gap(
            USERS_TEXT,
            "the text gives a role's kind in words, not as the published "
            "value builtin or other: list_roles puts a project role under "
            "the 'Project roles' heading and notes each other role ('global "
            "role: ...', 'built-in: can't be given in a project', 'not a "
            "project role: ...'); get_role's Kind line gives the same note "
            "('project role: ...' for a project role)",
        )
        for tool, where in (("list_roles", "items[].kind"), ("get_role", "kind"))
    },
    # The lists' shared pieces (ADR 0006, (v)). Both are read whole: users
    # up to the safety limit (page_of_fetch_all), whose warning the list
    # prints; roles unpaged (page_of_list).
    **{
        (tool, "notices[].message", NOT_IN_TEXT): Gap(USERS_TEXT, reason)
        for tool, reason in (
            (
                "list_users",
                "the list renderer doesn't print notices_block (ADR 0006, "
                "(v)); list_users sends no notice today, so no answer is "
                "wrong",
            ),
            (
                "list_roles",
                "the list prints its one notice (role_kinds_unknown) in "
                "parentheses under the heading, not as notices_block does",
            ),
        )
    },
    **{
        (tool, "page.next_offset", NOT_IN_TEXT): Gap(
            USERS_TEXT,
            "the list renderer doesn't print pagination_footer (ADR 0006, "
            f"(v)); {tool} takes no offset and reads the list whole, so its "
            "page never has a next one and no answer is wrong today",
        )
        for tool in ("list_users", "list_roles")
    },
    **{
        (tool, "past the end", NOT_IN_TEXT): Gap(
            USERS_TEXT,
            "the same: without the footer an empty page past the end wouldn't "
            f"give the total; {tool} takes no offset, so it never reads one",
        )
        for tool in ("list_users", "list_roles")
    },
    ("list_roles", "page.truncated", NOT_IN_TEXT): Gap(
        USERS_TEXT,
        "the list renderer doesn't print truncation_warning (ADR 0006, (v)); "
        "OpenProject doesn't page the roles and list_roles reads them in one "
        "request (page_of_list), so the list is never cut",
    ),
    **{
        (tool, "complete list", NOT_IN_TEXT): Gap(
            "#368",
            f"the list doesn't say that it holds every {noun}; the area's text "
            "pull request turns it on with say_complete=True, as the "
            "maintainers decided on 2026-12-06 (#368)",
        )
        for tool, noun in (("list_users", "user"), ("list_roles", "role"))
    },
    #
    # memberships (#277 area 4: migrated byte-identical, ADR 0006 Q7 as
    # amended by ADR 0008). The text names the member, the project and the
    # roles; only the list gives the member's and the project's IDs, and no
    # answer gives the roles' IDs. A confirmation's "where" carries its
    # case's label ("user: member.id"); the samples' findings carry none.
    **{
        (tool, where, NOT_IN_TEXT): Gap(USERS_TEXT, reason)
        for tool, paths, reason in (
            (
                "list_memberships",
                (
                    "items[].roles[].id",
                    "by user: items[].roles[].id",
                    "by project: items[].roles[].id",
                ),
                "the list names each role without its ID",
            ),
            (
                "list_memberships",
                ("items[].member_kind",),
                "the list labels the member's ID with its kind in words "
                "('Group ID: 9', 'Placeholder user ID: 12'), not with the "
                "published value group or placeholder_user",
            ),
            (
                "get_membership",
                ("member.id", "project.id", "roles[].id"),
                "the detail names the member, the project and the roles "
                "without their IDs",
            ),
            (
                "get_membership",
                ("member_kind",),
                "the detail labels the member 'User/Group' whatever its kind",
            ),
            (
                "create_membership",
                (
                    f"{label}{path}"
                    for label in ("", "user: ", "group: ")
                    for path in ("member.id", "project.id", "roles[].id")
                ),
                "the confirmation names the member, the project and the roles "
                "without their IDs",
            ),
            (
                "create_membership",
                ("member_kind",),
                "the confirmation labels the member 'User/Group' whatever its kind",
            ),
            (
                "create_membership",
                (
                    f"{label}{path}{precision}"
                    for label in ("", "user: ", "group: ")
                    for path in ("created_at", "updated_at")
                    for precision in ("", " @precision")
                    if label or not precision
                ),
                "the confirmation doesn't say when the membership was created "
                "and last changed",
            ),
            (
                "update_membership",
                (
                    "member.id",
                    "member.name",
                    "member_kind",
                    "project.id",
                    "project.name",
                    "roles[].id",
                ),
                "the confirmation gives only the membership's ID and its "
                "roles' names: not the member, the project, or the roles' IDs",
            ),
            (
                "update_membership",
                (
                    f"{path}{precision}"
                    for path in ("created_at", "updated_at")
                    for precision in ("", " @precision")
                ),
                "the confirmation doesn't say when the membership was created "
                "and last changed",
            ),
        )
        for where in paths
    },
    ("list_memberships", "notices[].message", NOT_IN_TEXT): Gap(
        USERS_TEXT,
        "the list renderer doesn't print notices_block (ADR 0006, (v)); "
        "list_memberships sends no notice today, so no answer is wrong",
    ),
    ("list_memberships", "page.next_offset", NOT_IN_TEXT): Gap(
        USERS_TEXT,
        "the list renderer doesn't print pagination_footer (ADR 0006, (v)); "
        "list_memberships takes no offset and reads the list whole "
        "(page_of_fetch_all), so its page never has a next one and no answer "
        "is wrong today",
    ),
    ("list_memberships", "past the end", NOT_IN_TEXT): Gap(
        USERS_TEXT,
        "the same: without the footer an empty page past the end wouldn't "
        "give the total; list_memberships takes no offset, so it never reads "
        "one",
    ),
    ("list_memberships", "complete list", NOT_IN_TEXT): Gap(
        "#368",
        "the list doesn't say that it holds every membership; the area's text "
        "pull request turns it on with say_complete=True, as the maintainers "
        "decided on 2026-12-06 (#368)",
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
    ("list_work_package_children offset", "footer"): Allowed(
        "pending",
        "the hierarchy area still returns str: the footer is its only form",
        tool="list_work_package_children",
    ),
}
