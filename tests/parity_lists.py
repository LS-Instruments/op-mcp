"""The reviewed lists of the parity check (ADR 0006; tests/parity.py).

- ``EXEMPT``: what may stay in one form, by kind (``parity.EXEMPTION_KINDS``:
  ADR 0004's forms, values a list abridges and says so, a notice's code and
  field, the workspace kind; and a leaf that defines the response's shape),
  each with the reason review approved (Q4, Q5, Q6). ADR 0004's "echoed" kind
  is not an exemption: a value the call gave that the text echoes is a gap.
- ``GAPS``: facts in one form only today, with what closes them (Q7). Like
  ``PENDING`` in tests/test_tool_contract.py the list only shrinks: a fixed
  gap that is still listed fails, and so does a new one that isn't. It is
  empty before the 2.0.0 release pull request.
- ``DESCRIPTIONS_ALLOWED``: what the description check (Q9) lets pass.

An area's migration (#277) adds its result cases (tests/result_cases.py) and
its entries here, in a section of its own; its parity text pull request
removes its gaps before the next area starts (Q7 (b1)).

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

# Where a gap is closed.
VERSIONS_TEXT = (
    "the versions and connection area's parity text pull request (ADR 0006, "
    "Q7 (b1)), before the next area starts"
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
        "since #395), in the wording 'Showing 1-3 of 3 news entries total: "
        "the whole list', and the shared default stays as it is; the per-list "
        "check (list_piece_findings) asks every list for it, and #368 stays "
        "open until the last area has done so",
    ),
    # news: none. Its parity text pull request closed its gaps (#395, with
    # #367's ellipsis and #368's complete list, IDs and descriptions).
    #
    # versions (#277: migrated byte-identical, ADR 0006 Q7 (b1)). The samples'
    # findings name the field; the differential check's start with the case's
    # label (tests/result_cases.py).
    **{
        ("list_versions", f"{label}items[].project.id", NOT_IN_TEXT): Gap(
            VERSIONS_TEXT,
            "a reference's ID is a fact (ADR 0006, Q2): the list names the "
            "defining project ('Project: Platform') without its ID",
        )
        for label in ("", "admin key: ", "member key: ")
    },
    ("list_versions", "member key: items[].project.name", NOT_IN_TEXT): Gap(
        VERSIONS_TEXT,
        "the list prints the title of the definingProject link as sent (ADR "
        "0004's hidden project_link), not the reference: for a project the key "
        "can't see (17+: the undisclosed URN, so project is {id: null, name: "
        "null}) a change of the href that gives the reference a name leaves the "
        "text as it was. Closed by printing the project from the published "
        "reference, which also closes the title's finding below",
    ),
    (
        "list_versions",
        "member key: get_versions _embedded.elements[]._links.definingProject.title",
        NOT_IN_JSON,
    ): Gap(
        VERSIONS_TEXT,
        "the same line from the other side: the list prints the undisclosed "
        "link's title ('Undisclosed - The project is invisible because of "
        "lacking permissions.'), which the reference {id: null, name: null} "
        "says as null values only",
    ),
    ("list_versions", "notices[].message", NOT_IN_TEXT): Gap(
        VERSIONS_TEXT,
        "the list renderer doesn't print notices_block (ADR 0006, (v)); "
        "list_versions sends no notice today, so no answer is wrong",
    ),
    ("list_versions", "page.truncated", NOT_IN_TEXT): Gap(
        VERSIONS_TEXT,
        "the list renderer doesn't print truncation_warning (ADR 0006, (v)); "
        "OpenProject doesn't page versions and the page is page_of_list's, "
        "which never cuts, so no answer is wrong today",
    ),
    ("list_versions", "page.next_offset", NOT_IN_TEXT): Gap(
        VERSIONS_TEXT,
        "the list renderer doesn't print pagination_footer (ADR 0006, (v)); "
        "list_versions takes no offset and its page never has a next one, so "
        "no answer is wrong today",
    ),
    ("list_versions", "past the end", NOT_IN_TEXT): Gap(
        VERSIONS_TEXT,
        "the same: without the footer an empty page past the end wouldn't "
        "give the total; list_versions takes no offset, so it never reads one",
    ),
    ("list_versions", "complete list", NOT_IN_TEXT): Gap(
        "#368",
        "the list doesn't say that it holds every version; the area's text "
        "pull request turns it on with say_complete=True, as the maintainers "
        "decided on 2026-12-06 (#368)",
    ),
    **{
        ("create_version", f"{label}project.{leaf}", NOT_IN_TEXT): Gap(
            VERSIONS_TEXT,
            "the confirmation doesn't name the project that defines the new "
            "version, which the result publishes (its name and its ID)",
        )
        for label in ("", "every field: ", "name only: ")
        for leaf in ("id", "name")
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
      (ADR 0006, Consequences, Work); none may be left from 2.0.0.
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
    ("list_work_package_children offset", "footer"): Allowed(
        "pending",
        "the hierarchy area still returns str: the footer is its only form",
        tool="list_work_package_children",
    ),
    (
        "skill openproject-project-management/references/requests.md",
        "footer",
    ): Allowed(
        "pending",
        "'The pagination footer gives the total' (requests.md:94-95), about "
        "list_work_packages, which still returns str; made form-neutral as "
        "ADR 0006's Work list says ('The skill's references made "
        "form-neutral'), by the work_packages area at the latest",
        tool="list_work_packages",
    ),
}
