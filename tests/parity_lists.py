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

EXEMPT: dict[Key, Exempt] = {
    # every tool
    ("*", "notices[].code", NOT_IN_TEXT): Exempt(
        "notice", "the notice's message says what it is about in words (Q2)"
    ),
    ("*", "notices[].field", NOT_IN_TEXT): Exempt(
        "notice", "the notice's message names the parameter or field (Q2)"
    ),
    # news
    ("get_news", "get_news_item _links.self.href", NOT_IN_JSON): Exempt(
        "form",
        "the text prints the self link as OpenProject sent it (the hidden "
        "NewsItem.self_link, ADR 0004 'sent'); its fact, the entry's ID, is the "
        "published id, which the recordings take from the body's id",
    ),
    ("get_news", "get_news_item _links.project.href @kind", NOT_IN_JSON): Exempt(
        "workspace kind",
        "the project link's href says whether the workspace is a project, "
        "program or portfolio; the published project Ref doesn't (ADR 0004's "
        "exception, ADR 0006 Q5); get_project gives the kind",
    ),
    ("list_news", "items[].summary", ABRIDGED): Exempt(
        "abridged",
        "the list shows a summary's first 150 characters and then '...' "
        "(presentation/news.py, SUMMARY_PREVIEW); get_news gives it whole",
    ),
}

GAPS: dict[Key, Gap] = {
    # shared pieces
    ("pagination_footer", "complete list", NOT_IN_TEXT): Gap(
        "#368",
        "by default a list whose first page holds every item gets no footer, "
        "so the text can't tell 'complete' from 'may be more'. A list renderer "
        "states it with say_complete=True (news since #395), and the per-list "
        "check (list_piece_findings) asks every list for it; its wording "
        "is provisional until agreed on #368, and whether the default "
        "changes for every list, and when, is open there",
    ),
    # news: none. Its parity text pull request closed its gaps (#395, with
    # #367's ellipsis and #368's complete list, IDs and descriptions).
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
