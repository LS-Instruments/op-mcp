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
    NOT_IN_TEXT,
    Exempt,
    Gap,
    Key,
)

# Where a gap is closed.
ATTACHMENTS_TEXT = (
    "the attachments area's parity text pull request (ADR 0006, Q7 (b1)), "
    "before the next area starts"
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
        "since #395, versions since #277's area 1), in the wording 'Showing "
        "1-3 of 3 news entries total: the whole list', and the shared default stays as it is; the per-list "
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
    # attachments (#277: migrated byte-identical, ADR 0006 Q7 (b1)). The
    # samples' findings name the field; the differential check's start with
    # the case's label (tests/result_cases.py).
    **{
        (tool, f"{label}{where}author.id", NOT_IN_TEXT): Gap(
            ATTACHMENTS_TEXT,
            "a reference's ID is a fact (ADR 0006, Q2): the text names the "
            "author ('Author: Ada Lovelace') without its ID",
        )
        for tool, labels, where in (
            ("list_attachments", ("",), "items[]."),
            ("get_attachment", ("", "without description: ", "with description: "), ""),
        )
        for label in labels
    },
    ("list_attachments", "notices[].message", NOT_IN_TEXT): Gap(
        ATTACHMENTS_TEXT,
        "the list renderer doesn't print notices_block (ADR 0006, (v)); "
        "list_attachments sends no notice today, so no answer is wrong",
    ),
    ("list_attachments", "page.truncated", NOT_IN_TEXT): Gap(
        ATTACHMENTS_TEXT,
        "the list renderer doesn't print truncation_warning (ADR 0006, (v)); "
        "OpenProject doesn't page a work package's attachments and the page is "
        "page_of_list's, which never cuts, so no answer is wrong today",
    ),
    ("list_attachments", "page.next_offset", NOT_IN_TEXT): Gap(
        ATTACHMENTS_TEXT,
        "the list renderer doesn't print pagination_footer (ADR 0006, (v)); "
        "list_attachments takes no offset and its page never has a next one, "
        "so no answer is wrong today",
    ),
    ("list_attachments", "past the end", NOT_IN_TEXT): Gap(
        ATTACHMENTS_TEXT,
        "the same: without the footer an empty page past the end wouldn't "
        "give the total; list_attachments takes no offset, so it never reads "
        "one",
    ),
    ("list_attachments", "complete list", NOT_IN_TEXT): Gap(
        "#368",
        "the list doesn't say that it holds every attachment; the area's text "
        "pull request turns it on with say_complete=True, as the maintainers "
        "decided on 2026-12-06 (#368)",
    ),
    # upload_attachment's confirmation prints the ID, file name, size and
    # content type, not the rest of the attachment the result publishes.
    **{
        ("upload_attachment", f"{label}{field}", NOT_IN_TEXT): Gap(
            ATTACHMENTS_TEXT,
            f"the confirmation doesn't give the new attachment's {name}, "
            "which the result publishes; get_attachment's text does",
        )
        for label in ("", "without description: ", "with description: ")
        for field, name in (
            ("author.id", "author's ID"),
            ("author.name", "author"),
            ("created_at", "upload time"),
        )
    },
    **{
        ("upload_attachment", f"{label}created_at @precision", NOT_IN_TEXT): Gap(
            ATTACHMENTS_TEXT,
            "the same line: without the upload time the text can't give it to "
            "the millisecond, as a confirmation does (ADR 0006, Q2)",
        )
        for label in ("without description: ", "with description: ")
    },
    **{
        ("upload_attachment", f"{label}description", NOT_IN_TEXT): Gap(
            ATTACHMENTS_TEXT,
            "the confirmation doesn't give the attachment's description, the "
            "one OpenProject stored (the call's description, or none)",
        )
        for label in ("", "without description: ", "with description: ")
    },
    # download_attachment prints the file and its text, not the attachment's
    # ID; a saved file's line doesn't give its content type; and a saved
    # file is never cut, which the text doesn't say.
    **{
        ("download_attachment", f"{label}id", NOT_IN_TEXT): Gap(
            ATTACHMENTS_TEXT,
            "the text names the file ('**notes.txt**', 'Downloaded "
            "'notes.txt'') without the attachment's ID, which the result "
            "publishes",
        )
        for label in ("", "inline: ", "cut: ", "saved: ")
    },
    ("download_attachment", "content_type", NOT_IN_TEXT): Gap(
        ATTACHMENTS_TEXT,
        "a saved file's line ('Downloaded 'drawing.png' (7612 bytes) to ...') "
        "doesn't give its content type, which an inline answer prints",
    ),
    ("download_attachment", "truncated", NOT_IN_TEXT): Gap(
        ATTACHMENTS_TEXT,
        "a saved file's line doesn't say whether the file was cut: a saved "
        "file is always whole (truncated is false), which the text leaves "
        "implied; an inline answer prints the cut with its note",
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
}
