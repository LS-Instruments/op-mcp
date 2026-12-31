"""The parity check of ADR 0006: the text block and the structured content of
a result carry the same facts. Network-free.

Claude Code gives its model only the structured content, Claude Desktop only
the text (ADR 0006, Context), so a fact in one form alone is lost to one of
them. The checks here find such facts; ``tests/test_parity.py`` runs them and
compares what they find with two reviewed lists (``tests/parity_lists.py``):
``EXEMPT``, what may stay in one form, each with its kind and reason (Q4,
Q5), and ``GAPS``, what is missing today and which issue closes it (Q7).

A finding is a ``Key``: (scope, where, effect).

- scope: the tool ("get_news"), or a shared piece of presentation
  ("pagination_footer"); "*" in ``EXEMPT`` matches every tool.
- where: the published field ("project.id", list indexes as "[]"), with
  "@precision" or "@kind" for a change of a timestamp's smallest unit or of a
  workspace href's kind; for a change that moved the text only, or made the
  tool raise, where it was made ("get_news_item _links.self.href",
  "argument summary"). A differential finding of a case with a ``label``
  (tests/result_cases.py) starts with "<label>: " ("without summary:
  summary", "with summary: argument title"), so a fact missing from one
  case's text isn't hidden by another case's; the sample checks' findings
  don't, and a "*" entry of ``EXEMPT`` matches the field with or without
  the label.
- effect: what is wrong, one of ``EFFECTS``.

The checks (ADR 0006, Q6):

- ``differential``, (iv): for every case of the result table
  (``tests/result_cases.py``) on every recorded major, change each leaf of
  each recorded response, then each argument alone, run the tool again, and
  require the JSON and the text to change together. Changes stay valid for
  the leaf's type (``changes``); a change that still makes the tool raise is
  a finding too. A pull request's run changes one leaf per path pattern; the
  nightly *Parity* workflow changes every leaf (``--parity-leaves every``).
- ``sample_findings``, (ii) on samples with distinctive values
  (``tests/result_samples.py``): every published value of a sample is in its
  text, an ``id`` reads as one, and a value the text shortens says so. It
  covers the nulls and shapes the recordings lack, and the values a call
  gives, which the recordings tie to the response.
- ``boolean_findings``, (ii) for the booleans: every published boolean of a
  sample, set to each other value its type allows (null too, for a nullable
  one), changes the text. The differential check flips only the booleans
  of a recorded response; this one also sees a boolean the tool derives
  from it, such as test_connection's ``supported`` (maintainers' decision 3
  for #277 area 1, 2026-12-06), whose input the text prints anyway.
- ``ellipsis_findings``: "..." follows only a value that was shortened,
  also written after a space or an opening bracket (" ...", " (...)").

In a list, whitespace is layout (maintainers' decision of 2026-12-06 on
#419): for a list result (``is_list``) both sample checks compare a string
value with its whitespace collapsed (``" ".join(value.split())``), so a list
may print a value's lines joined with spaces, as Q2 lets it give a timestamp
as its date. The same holds for the items of a bullet list inside a detail or
a confirmation (``LISTED_PARTS``: a write's lists of changes, a delete's
work packages and relations, a write's rescheduling report, #423; a field's
allowed values in get_work_package_allowed_values, #463; the files on a
wiki page in get_wiki_page, #539), whose values are
compared the same way. The rest of a detail and a confirmation is
compared exactly: they print a value as OpenProject sent it.

In those same places a value may be JSON-quoted (maintainers' decision D6 on
#463, under ADR 0006 Q4, with #419 as the precedent): a list quotes a name
that holds ``**``, a backtick or ``(ID:`` (``presentation.common.list_value``),
so it can't read as another entry. ``sample_findings`` reads every JSON
string in a list's text back (``quoted_values``) and finds a value there
too, but only a value ``list_value`` quotes (``quoted_in_a_list``): any
other must print unquoted, as before; the ellipsis check allows the closing
quote between a value and "...". A list may also keep a value's lines, each
after a mark (``presentation.common.marked_lines``, #59), which both sample
checks take off first (``unmarked``), also in a detail that has a list inside
(``LISTED_PARTS``: get_meeting's agenda, #661).
- ``list_piece_findings``, (v): every list renderer prints the shared
  ``notices_block``, ``truncation_warning`` and ``pagination_footer``, the
  footer's statement of a complete list and the notices of an empty list
  and of an empty page past the end included, and a list that says so
  names a total of 1 in the singular (#418).
- ``description_findings`` (Q9): tool and parameter descriptions, the server
  instructions and the skill's references that point at one form only.

What no check can see, whether a fact reads right, is left to review.
"""

import copy
import enum
import inspect
import json
import re
import time
import types
import typing
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from result_cases import (
    VERSIONS,
    ResultCase,
    collections_of,
    load,
    run_tool,
    tools_by_name,
)

from openproject_mcp.instructions import INSTRUCTIONS
from openproject_mcp.mapping import page_of_fetch_all
from openproject_mcp.presentation import (
    notices_block,
    pagination_footer,
    render,
    truncation_warning,
)
from openproject_mcp.presentation.common import list_value, one_line
from openproject_mcp.presentation.sprints import first_page_warning
from openproject_mcp.registry import ToolFunction
from openproject_mcp.results import Notice, Page, ResultModel
from openproject_mcp.results.attachments import WikiPage
from openproject_mcp.results.meetings import (
    AddedMeetingAgendaItem,
    AddedMeetingOutcome,
    CreatedMeeting,
    DeletedMeeting,
    DeletedMeetingAgendaItem,
    DeletedMeetingSection,
    Meeting,
    UpdatedMeeting,
    UpdatedMeetingAgendaItem,
)
from openproject_mcp.results.projects import ProjectCopy
from openproject_mcp.results.rescheduling import Rescheduling
from openproject_mcp.results.sprints import (
    BacklogWorkPackageList,
    SprintList,
    SprintWorkPackageList,
)
from openproject_mcp.results.versions import UpdatedVersion
from openproject_mcp.results.work_packages import (
    AllowedField,
    CreatedWorkPackage,
    Deletion,
    UpdatedWorkPackage,
    UpdatedWorkPackageComment,
    WorkPackageComment,
    WorkPackageList,
)

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "plugins" / "op-mcp" / "skills"

Key = tuple[str, str, str]

# What a finding says is wrong.
NOT_IN_TEXT = "not in text"  # JSON -> text: a published fact the text lacks
NOT_IN_JSON = "not in JSON"  # text -> JSON: a fact only the text has
RAISES = "raises"  # a change valid for the leaf's type made the tool fail
ABRIDGED = "abridged"  # shortened in the text, which says so ("...")
UNLABELLED = "not labelled as an ID"  # an ID the text doesn't call one
FALSE_ELLIPSIS = "ellipsis after a whole value"  # "..." after an uncut value
PLURAL_FOR_ONE = "plural for a total of 1"  # "1 news entries" (#418)
EFFECTS = (
    NOT_IN_TEXT,
    NOT_IN_JSON,
    RAISES,
    ABRIDGED,
    UNLABELLED,
    FALSE_ELLIPSIS,
    PLURAL_FOR_ONE,
)


@dataclass(frozen=True)
class Exempt:
    """What may stay in one form (ADR 0006, Q4): one of ``EXEMPTION_KINDS``,
    and why, for review to approve."""

    kind: str
    reason: str


# What the exemption table may hold (ADR 0006). The first four are Q4's (and
# Q5's) kinds of fact kept out of one form; "raises" is Q6's listing of a
# leaf that defines the response's shape, not a fact kept out of one form.
# ADR 0004's "echoed" kind, a value the call gave that the text echoes, is
# not one of them: it is a gap (Q4).
EXEMPTION_KINDS = {
    "form": "ADR 0004's forms: the text prints a value OpenProject sent in "
    "its own form (a self href), and the JSON carries the same fact another "
    "way; text -> JSON only",
    "abridged": "a value a list shortens and says so, given whole by the "
    "area's detail tool",
    "notice": "a notice's code and field, which its message says in words",
    "workspace kind": "a program's or portfolio's kind, seen only in its href "
    "(ADR 0004's one exception; get_project gives the kind)",
    "raises": "a leaf whose every change valid for its type makes the mapper "
    "raise: it defines the response's shape",
}
# The effect each kind may exempt: a published fact the text lacks is
# exempt only as a notice's code or field; any other is a gap (Q2, Q4).
KIND_EFFECTS = {
    "form": {NOT_IN_JSON},
    "abridged": {ABRIDGED},
    "notice": {NOT_IN_TEXT},
    "workspace kind": {NOT_IN_JSON},
    "raises": {RAISES},
}


@dataclass(frozen=True)
class Gap:
    """A fact in one form only today, listed until ``closed_by`` closes it
    (ADR 0006, Q7, and ADR 0008: the list shrinks, and is empty before
    2.0.0rc1)."""

    closed_by: str
    note: str = ""


@dataclass
class Findings:
    """What the checks found, each key with its evidence (where and how)."""

    found: dict[Key, list[str]] = field(default_factory=lambda: defaultdict(list))

    def add(self, key: Key, evidence: str) -> None:
        self.found[key].append(evidence)

    def __contains__(self, key: object) -> bool:
        return key in self.found

    def keys(self) -> set[Key]:
        return set(self.found)


@dataclass
class Stats:
    """What the differential check did, for its report."""

    runs: int = 0
    changed: int = 0
    nulls: int = 0
    not_recorded: list[str] = field(default_factory=list)
    seconds: float = 0.0

    def __str__(self) -> str:
        missing = f"; not recorded: {', '.join(self.not_recorded)}" * bool(
            self.not_recorded
        )
        return (
            f"{self.runs} tool runs for {self.changed} changes, {self.nulls} null "
            f"leaves left as they are, in {self.seconds:.2f} s{missing}"
        )


# --- the tools and their results ---------------------------------------------


def result_model_of(fn: ToolFunction) -> type[ResultModel] | None:
    """The result model a tool returns; None for a tool returning ``str``."""
    returns = inspect.signature(fn, eval_str=True).return_annotation
    if isinstance(returns, type) and issubclass(returns, ResultModel):
        return returns
    return None


def tools_of_models() -> dict[type[ResultModel], list[str]]:
    """Each result model a tool returns, with the tools that return it."""
    found: dict[type[ResultModel], list[str]] = defaultdict(list)
    for name, fn in tools_by_name().items():
        if (model := result_model_of(fn)) is not None:
            found[model].append(name)
    return dict(found)


def is_list(model: type[ResultModel]) -> bool:
    """A list result: it has the shared ``page``."""
    return "page" in model.model_fields and not model.model_fields["page"].exclude


# The fields whose items a text prints as a bullet list though the result
# they are in isn't a list (no ``page``): in those items too, whitespace is
# layout (#419). The work-package writes list the changes OpenProject made
# on its own, a delete's descendants deleted, kept and left unchecked and
# its relations removed, and the changes of a comment's activity, one per
# line (#423; #277 area 8). A write's rescheduling report lists the work
# packages that moved, one per line (#423, point 3; #277 area 9). The
# allowed-values report lists a field's allowed values on its Allowed line,
# where an agent picks an ID, so it prints their names as a list does
# (``list_value``, #463). update_version lists the work packages a narrower
# sharing took the version from, one per line (#58). get_wiki_page lists the
# files on the page as list_attachments does (#539). update_work_package
# lists the custom fields a move hid or a type change removed, one per line,
# each name as a list prints it (#568). get_meeting lists a meeting's
# participants, files and agenda, and the tools that write them print a
# meeting's participants, an agenda item and an outcome the same way (#661).
LISTED_PARTS: frozenset[tuple[type[ResultModel], str]] = frozenset(
    {
        (CreatedWorkPackage, "changes"),
        (UpdatedWorkPackage, "changes"),
        (UpdatedWorkPackage, "custom_fields_hidden"),
        (UpdatedWorkPackage, "custom_fields_removed"),
        (Deletion, "descendants"),
        (Deletion, "relations"),
        (Deletion, "kept"),
        (Deletion, "kept_unchecked"),
        (WorkPackageComment, "details"),
        (UpdatedWorkPackageComment, "details"),
        (Rescheduling, "work_packages"),
        (AllowedField, "allowed_values"),
        (UpdatedVersion, "unlinked_work_packages"),
        (WikiPage, "attachments"),
        (Meeting, "agenda"),
        (Meeting, "participants"),
        (Meeting, "attachments"),
        (CreatedMeeting, "participants"),
        (UpdatedMeeting, "participants"),
        (UpdatedMeeting, "removed_participants"),
        (DeletedMeeting, "agenda_items"),
        (DeletedMeeting, "series"),
        (DeletedMeetingSection, "items"),
        *(
            (model, part)
            for model in (
                AddedMeetingAgendaItem,
                UpdatedMeetingAgendaItem,
                DeletedMeetingAgendaItem,
            )
            for part in (
                "title",
                "work_package",
                "notes",
                "presenter",
                "outcomes",
                "section",
                "meeting",
            )
        ),
        (UpdatedMeetingAgendaItem, "previous_notes"),
        (AddedMeetingOutcome, "notes"),
        (AddedMeetingOutcome, "work_package"),
        (AddedMeetingOutcome, "agenda_item"),
        (ProjectCopy, "parts"),
        (ProjectCopy, "errors"),
    }
)


def listed_at(model: ResultModel, path: tuple[str | int, ...]) -> bool:
    """Whether the value at ``path`` of ``model`` is compared as a list's:
    ``model`` is a list (``is_list``), or the path goes through the items of
    one of ``LISTED_PARTS``."""
    if is_list(type(model)):
        return True
    value: Any = model
    for part in path:
        if isinstance(value, ResultModel):
            if (type(value), part) in LISTED_PARTS:
                return True
            value = getattr(value, str(part), None)
        elif isinstance(value, list | tuple) and isinstance(part, int):
            value = value[part]
        else:
            return False
    return False


# --- paths and leaves ----------------------------------------------------------

Path_ = tuple[str | int, ...]


def leaves(value: Any, path: Path_ = ()) -> Iterator[tuple[Path_, Any]]:
    """Every leaf of a JSON value with its path; an empty object or list has
    none."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield from leaves(item, (*path, key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from leaves(item, (*path, index))
    else:
        yield path, value


def flat(value: Any, path: Path_ = ()) -> dict[Path_, Any]:
    """A JSON value as {path: leaf}; an empty object or list is a leaf, so a
    change of shape shows."""
    if isinstance(value, dict) and value:
        return {
            k: v
            for key, item in value.items()
            for k, v in flat(item, (*path, key)).items()
        }
    if isinstance(value, list) and value:
        return {
            k: v
            for index, item in enumerate(value)
            for k, v in flat(item, (*path, index)).items()
        }
    return {path: value}


def pattern(path: Path_) -> str:
    """A path with its list indexes collapsed: "_embedded.elements[].id"."""
    text = ""
    for part in path:
        if isinstance(part, int):
            text += "[]"
        else:
            text += f".{part}" if text else part
    return text


def changed_fields(before: Any, after: Any) -> set[str]:
    """The path patterns of the leaves that differ between two JSON values."""
    old, new = flat(before), flat(after)
    return {
        pattern(p)
        for p in old.keys() | new.keys()
        if old.get(p, ...) != new.get(p, ...)
    }


def with_leaf(root: Any, path: Path_, value: Any) -> Any:
    """``root`` with the leaf at ``path`` set to ``value``. Only the objects
    and lists on the way to it are copied, the rest is shared: a run changes
    some 100,000 leaves, and copying each response whole took much of its
    time. So nothing may change ``root`` or the result in place."""
    head, rest = path[0], path[1:]
    changed = copy.copy(root)
    changed[head] = with_leaf(root[head], rest, value) if rest else value
    return changed


# --- changes valid for a leaf's type --------------------------------------------

# HAL's resource type: no other value is valid for the same resource.
NOT_CHANGED = frozenset({"_type"})
SUFFIX = "~1"
WORKSPACE_HREF = re.compile(r"^(.*/)(projects|programs|portfolios)/(\d+)$")
TRAILING_ID = re.compile(r"^(.*/)(\d+)$")
TIMESTAMP = re.compile(r"^(\d{4})(-\d\d-\d\dT\d\d:\d\d:)(\d\d)(?:\.(\d+))?(.*)$")
DATE = re.compile(r"^(\d{4})(-\d\d-\d\d)$")
# An ISO 8601 duration as OpenProject writes one ("PT1H30M", "P1DT2H",
# "PT0S"), with at least one part: its days, if any, and the rest.
_PART = r"\d+(?:\.\d+)?"
DURATION = re.compile(
    rf"^P(?:({_PART})D)?"
    rf"(T(?=\d)(?:{_PART}H)?(?:{_PART}M)?(?:{_PART}S)?)?$"
)


def _years_back(value: str) -> str:
    # Four years: a 29 February stays a valid date.
    return f"{int(value[:4]) - 4:04d}{value[4:]}"


def changes(value: Any, *, precise: bool) -> list[tuple[str, Any]]:
    """Other values of a leaf, valid for its type, each with its variant
    ("" for the plain change):

    - a boolean flipped, a number + 40;
    - an href's trailing ID + 40; a workspace href (projects, programs,
      portfolios) also with its kind changed ("kind"), ADR 0004's exception;
    - a timestamp or date four years back, and, when ``precise`` (a detail,
      not a list: ADR 0006, Q2), a timestamp's smallest unit + 1
      ("precision");
    - an ISO 8601 duration 40 days longer ("PT1H30M" -> "P40DT1H30M"): a
      suffix would make it unreadable, which the mappers refuse
      (``mapping.hours_of``);
    - any other string with a suffix;
    - nothing for null: there is no value of its type to change it to,
      unless the case gives the leaf's values (``ResultCase.values``).
    """
    if isinstance(value, bool):
        return [("", not value)]
    if isinstance(value, int):
        return [("", value + 40)]
    if isinstance(value, float):
        return [("", value + 40.5)]
    if not isinstance(value, str):
        return []
    if m := WORKSPACE_HREF.match(value):
        other = "portfolios" if m[2] == "programs" else "programs"
        return [
            ("", f"{m[1]}{m[2]}/{int(m[3]) + 40}"),
            ("kind", f"{m[1]}{other}/{m[3]}"),
        ]
    if m := TRAILING_ID.match(value):
        return [("", f"{m[1]}{int(m[2]) + 40}")]
    if m := TIMESTAMP.match(value):
        found = [("", _years_back(value))]
        if precise:
            if m[4]:
                digits = len(m[4])
                finer = f"{m[1]}{m[2]}{m[3]}.{(int(m[4]) + 1) % 10**digits:0{digits}d}{m[5]}"
            else:
                finer = f"{m[1]}{m[2]}{(int(m[3]) + 1) % 60:02d}{m[5]}"
            found.append(("precision", finer))
        return found
    if DATE.match(value):
        return [("", _years_back(value))]
    if (m := DURATION.match(value)) and value != "P":
        days = m[1] or "0"
        longer = int(days) + 40 if days.isdigit() else float(days) + 40
        return [("", f"P{longer}D{m[2] or ''}")]
    return [("", value + SUFFIX)]


# --- the differential check (iv) ---------------------------------------------------


def _strip(hint: Any) -> Any:
    """A type hint without ``Annotated`` and without ``None`` in a union."""
    while True:
        origin = typing.get_origin(hint)
        if origin is typing.Annotated:
            hint = typing.get_args(hint)[0]
        elif origin is typing.Union or origin is types.UnionType:
            rest = [a for a in typing.get_args(hint) if a is not type(None)]
            if len(rest) != 1:
                return hint
            hint = rest[0]
        else:
            return hint


def argument_choices(fn: ToolFunction, path: Path_) -> tuple[Any, ...] | None:
    """The valid values of an argument leaf whose type has a fixed set of
    them, a ``Literal`` or an enum (also as the items of a list), from the
    tool's signature; None for any other type (ADR 0006, Q6: changes stay
    valid for the leaf's type)."""
    hints = typing.get_type_hints(inspect.unwrap(fn), include_extras=True)
    hint = _strip(hints.get(str(path[0])))
    for part in path[1:]:
        if not isinstance(part, int) or typing.get_origin(hint) not in (
            list,
            tuple,
            set,
        ):
            return None
        hint = _strip(typing.get_args(hint)[0])
    if typing.get_origin(hint) is typing.Literal:
        return typing.get_args(hint)
    if isinstance(hint, type) and issubclass(hint, enum.Enum):
        return tuple(hint)
    return None


def _siblings(arguments: Mapping[str, Any], path: Path_) -> list[Any]:
    """The other items of the list a leaf is in; none for a leaf outside a
    list."""
    if len(path) < 2 or not isinstance(path[-1], int):
        return []
    container: Any = arguments
    for part in path[:-1]:
        container = container[part]
    return [v for i, v in enumerate(container) if i != path[-1]]


def _picked(
    found: Iterable[tuple[Path_, Any]],
    every_leaf: bool,
    valued: Iterable[str] = (),
) -> tuple[list[tuple[Path_, Any]], int]:
    """The leaves to change, and how many nulls are left as they are: every
    non-null leaf, or the first non-null leaf of each path pattern. A
    pattern in ``valued`` (a case's ``values``) has values to change a null
    to as well: its nulls are changed too, every one or the first."""
    valued = set(valued)
    by_pattern: dict[str, list[tuple[Path_, Any]]] = defaultdict(list)
    for path, value in found:
        if path and path[-1] in NOT_CHANGED:
            continue
        by_pattern[pattern(path)].append((path, value))
    picked: list[tuple[Path_, Any]] = []
    nulls = 0
    for where, items in by_pattern.items():
        values = [(p, v) for p, v in items if v is not None]
        if where in valued:
            empty = [(p, v) for p, v in items if v is None]
            picked += items if every_leaf else values[:1] + empty[:1]
        elif every_leaf:
            nulls += len(items) - len(values)
            picked += values
        elif values:
            picked.append(values[0])
        else:
            nulls += 1
    return picked, nulls


@dataclass
class _Baseline:
    """One case on one major, as recorded: what each change is compared with."""

    fn: ToolFunction
    case: ResultCase
    version: str
    bodies: dict[str, Any]
    arguments: dict[str, Any]
    collections: set[str]
    text: str = ""
    data: Any = None

    async def check(
        self,
        findings: Findings,
        source: str,
        variant: str,
        bodies: Mapping[str, Any],
        arguments: Mapping[str, Any],
    ) -> None:
        """Run the tool on a changed response or argument and record what
        moved one form only, or the failure."""
        at = f" @{variant}" if variant else ""
        prefix = f"{self.case.label}: " if self.case.label else ""
        tool = self.case.tool
        evidence = f"{self.case.name} on {self.version}: {source}{at}"
        try:
            text, data = await run_tool(
                self.fn,
                bodies,
                arguments,
                fixed=self.case.fixed,
                collections=self.collections,
            )
        except Exception as exc:  # what the client would get as an error
            findings.add((tool, f"{prefix}{source}", RAISES), f"{evidence}: {exc}")
            return
        if data != self.data and text == self.text:
            for where in sorted(changed_fields(self.data, data)):
                findings.add((tool, f"{prefix}{where}{at}", NOT_IN_TEXT), evidence)
        elif text != self.text and data == self.data:
            findings.add((tool, f"{prefix}{source}{at}", NOT_IN_JSON), evidence)


async def differential(
    findings: Findings,
    cases: Iterable[ResultCase],
    versions: Iterable[str] = VERSIONS,
    *,
    every_leaf: bool = False,
    tools: Mapping[str, ToolFunction] | None = None,
    loader: Callable[[str, str], Any | None] = load,
) -> Stats:
    """Change each leaf of the recorded responses, then each argument alone,
    and record each change that moves one form only, or makes the tool
    raise."""
    stats = Stats()
    started = time.perf_counter()
    tools = tools or tools_by_name()
    versions = list(versions)
    for case in cases:
        fn = tools[case.tool]
        model = result_model_of(fn)
        precise = model is not None and not is_list(model)
        for version in versions:
            bodies = {m: loader(version, f) for m, f in case.responses.items()}
            if any(body is None for body in bodies.values()):
                stats.not_recorded.append(f"{case.name} on {version}")
                continue
            base = _Baseline(
                fn,
                case,
                version,
                bodies,
                case.arguments(bodies),
                collections_of(bodies),
            )
            base.text, base.data = await run_tool(
                fn,
                bodies,
                base.arguments,
                fixed=case.fixed,
                collections=base.collections,
            )
            stats.runs += 1
            for method, body in bodies.items():
                picked, nulls = _picked(leaves(body), every_leaf, case.values)
                stats.nulls += nulls
                for path, value in picked:
                    where = pattern(path)
                    if where in case.values:
                        options = [("", v) for v in case.values[where] if v != value]
                    else:
                        options = changes(value, precise=precise)
                    for variant, new in options:
                        changed = with_leaf(bodies, (method, *path), new)
                        await base.check(
                            findings,
                            f"{method} {where}",
                            variant,
                            changed,
                            base.arguments,
                        )
                        stats.runs += 1
                        stats.changed += 1
            picked, nulls = _picked(leaves(base.arguments), every_leaf=True)
            stats.nulls += nulls
            for path, value in picked:
                source = f"argument {pattern(path)}"
                choices = case.values.get(source) or argument_choices(fn, path)
                if choices is None:
                    options = changes(value, precise=precise)
                else:
                    # In a list, a value it doesn't hold already.
                    taken = _siblings(base.arguments, path)
                    options = [
                        ("", v) for v in choices if v != value and v not in taken
                    ]
                for variant, new in options:
                    arguments = with_leaf(base.arguments, path, new)
                    await base.check(findings, source, variant, bodies, arguments)
                    stats.runs += 1
                    stats.changed += 1
    stats.seconds = time.perf_counter() - started
    return stats


# --- the samples (ii) ----------------------------------------------------------------

ISO_TIME = re.compile(r"^\d{4}-\d\d-\d\dT")
ELLIPSES = ("...", "…")
# An ellipsis right after a value, or after spaces or tabs (never a line
# break) and an opening bracket: "x...", "x ...", "x (...)", "x […]".
_AFTER = r"[ \t]*[(\[]?(?:" + "|".join(map(re.escape, ELLIPSES)) + ")"
# The shortest prefix that counts as a value shortened, not a coincidence.
MIN_PREFIX = 12


def _labelled(text: str, value: int) -> bool:
    """Whether the text reads ``value`` as an ID: "#7301", "ID: 7301",
    "**ID**: 7301", "(ID 7301)", or a path segment ("/news/7301")."""
    return re.search(rf"(?:#|/|\bID\b\W{{0,4}}){value}\b", text) is not None


def layout(value: str) -> str:
    """``value`` with its whitespace collapsed, as a list is compared: in a
    list, whitespace is layout (maintainers' decision of 2026-12-06 on
    #419)."""
    return " ".join(value.split())


def unmarked(text: str) -> str:
    """``text`` without the mark ``marked_lines`` puts before each line of a
    value of several lines in a list (#59), so its value can be found."""
    return re.sub(r"(?m)^    \|(?: |$)", "", text)


def quoted_values(text: str) -> set[str]:
    """Every value ``text`` prints as a JSON string, decoded: a list may
    JSON-quote a value (maintainers' decision D6 on #463). Each double quote
    is tried as the start of one, so a stray quote elsewhere on the line
    can't pair with a quoted value's and hide it; what else decodes is never
    equal to a whole value by chance."""
    decoder = json.JSONDecoder()
    found: set[str] = set()
    for quote in re.finditer('"', text):
        try:
            value, _ = decoder.raw_decode(text, quote.start())
        except ValueError:
            continue
        found.add(value)
    return found


def quoted_in_a_list(value: str) -> bool:
    """Whether a list prints ``value`` JSON-quoted (``list_value``): only
    such a value may be found quoted (#463). Any other must print as it is,
    so a list that quotes it has a gap."""
    return list_value(value) != one_line(value)


def _unquoted(text: str, value: str) -> str:
    """``text`` without ``value``'s JSON-quoted spelling, so a value a list
    must print as it is isn't found inside its own quotes."""
    return text.replace(json.dumps(value, ensure_ascii=False), "\0")


def _abridged(text: str, value: str) -> bool:
    """Whether the text shows ``value`` shortened, with an ellipsis after it."""
    return any(
        value[:n] + ellipsis in text
        for n in range(len(value) - 1, MIN_PREFIX - 1, -1)
        for ellipsis in ELLIPSES
    )


def sample_findings(
    findings: Findings,
    samples: Iterable[ResultModel],
    tools: Mapping[type[ResultModel], list[str]],
) -> None:
    """Every published value of each sample a tool returns is in its text,
    spelled as the renderers spell it: a string as it is (a time by its date,
    which a list may give alone), an integer in digits, a float to every
    digit, as ``repr`` gives it (a text that rounds it, or prints it with
    ``:g``, leaves it out). An ``id`` must read as
    one. ``page`` is left to ``list_piece_findings`` and the shared pieces'
    tests, booleans to ``boolean_findings`` and the differential check. A
    number below 100 is not
    distinctive enough to be found by value: the sample must change it.

    In a list, and in the items of a list inside a detail or a confirmation
    (``listed_at``), a string and the text are compared with their
    whitespace collapsed (``layout``), so a list may join a value's lines,
    and a value of whitespace only may print nothing, and a string
    ``list_value`` quotes may be printed JSON-quoted (``quoted_values``,
    ``quoted_in_a_list``, #463), while any other string must print
    unquoted; the rest of a detail or a confirmation must print the value
    exactly (#419)."""
    for sample in samples:
        scopes = tools.get(type(sample))
        if not scopes:
            continue
        rendered = render(sample)
        joined = layout(unmarked(rendered))
        quoted = {layout(value) for value in quoted_values(rendered)}
        for path, value in leaves(sample.model_dump(mode="json")):
            listed = listed_at(sample, path)
            text = joined if listed else rendered
            where = pattern(path)
            if where == "page" or where.startswith("page.") or value is None:
                continue
            if isinstance(value, bool) or value == "":
                continue
            if isinstance(value, int | float):
                if abs(value) < 100:
                    raise ValueError(
                        f"{type(sample).__name__}.{where} = {value}: give the sample a "
                        "distinctive number (3 digits or more), or it is found by chance"
                    )
                spelled = repr(value) if isinstance(value, float) else str(value)
            elif ISO_TIME.match(value):
                spelled = value[:10]
            else:
                spelled = layout(value) if listed else value
            evidence = f"sample {type(sample).__name__}: {where} = {value!r}"
            if listed and isinstance(value, str):
                if quoted_in_a_list(value):
                    if spelled in quoted:
                        continue
                else:
                    text = _unquoted(text, spelled)
            if spelled in text:
                if path[-1] == "id" and not _labelled(text, int(value)):
                    effect = UNLABELLED
                else:
                    continue
            elif isinstance(value, str) and _abridged(
                text, layout(value) if listed else value
            ):
                effect = ABRIDGED
            else:
                effect = NOT_IN_TEXT
            for scope in scopes:
                findings.add((scope, where, effect), evidence)


def _boolean_values(annotation: Any) -> tuple[bool | None, ...] | None:
    """The values a field typed ``bool`` or ``bool | None`` may hold; None
    for any other type."""
    while typing.get_origin(annotation) is typing.Annotated:
        annotation = typing.get_args(annotation)[0]
    if annotation is bool:
        return (True, False)
    if typing.get_origin(annotation) in (typing.Union, types.UnionType) and set(
        typing.get_args(annotation)
    ) == {bool, type(None)}:
        return (True, False, None)
    return None


Boolean = tuple[Path_, bool | None, tuple[bool | None, ...]]


def _booleans(model: ResultModel, path: Path_ = ()) -> Iterator[Boolean]:
    """Every published boolean field of a model, nested ones included, with
    its path, its value and the values its type allows. A boolean held by a
    wider union (``FieldValue``, ``AllowedValue``) or a list is one too, and
    may take the other boolean. A result's ``page`` is left to
    ``list_piece_findings``."""
    for name, info in type(model).model_fields.items():
        if info.exclude or (not path and name == "page"):
            continue
        value = getattr(model, name)
        allowed = _boolean_values(info.annotation)
        if allowed is not None:
            yield (*path, name), value, allowed
        else:
            yield from _nested_booleans(value, (*path, name))


def _nested_booleans(value: Any, path: Path_) -> Iterator[Boolean]:
    if isinstance(value, bool):
        yield path, value, (True, False)
    elif isinstance(value, ResultModel):
        yield from _booleans(value, path)
    elif isinstance(value, list | tuple):
        for index, item in enumerate(value):
            yield from _nested_booleans(item, (*path, index))


def _with(value: Any, path: Path_, new: Any) -> Any:
    """A copy of ``value`` (a model, or a list of them) with the field at
    ``path`` set to ``new``; hidden fields are kept."""
    head, rest = path[0], path[1:]
    if isinstance(value, ResultModel):
        inner = _with(getattr(value, str(head)), rest, new) if rest else new
        return value.model_copy(update={str(head): inner})
    items = list(value)
    items[int(head)] = _with(items[int(head)], rest, new) if rest else new
    return items


def boolean_findings(
    findings: Findings,
    samples: Iterable[ResultModel],
    tools: Mapping[type[ResultModel], list[str]],
) -> None:
    """Every published boolean of each sample a tool returns is in its text:
    set to each other value its type allows (null too, for a nullable one),
    the sample renders another text.

    Booleans held by a union or a list (a field's value, an allowed value)
    are checked too. ``sample_findings`` can't find a boolean by its value,
    and the differential check flips only the booleans of a recorded
    response. A
    boolean the tool derives from the response, as test_connection derives
    ``supported`` from the version, changes only with an input the text
    prints in another line anyway, so only this check sees a renderer that
    leaves it out (maintainers' decision 3 for #277 area 1, 2026-12-06).
    Whether the text states it right, not inverted, is left to review and
    the tools' tests. ``page`` is left to ``list_piece_findings``."""
    for sample in samples:
        scopes = tools.get(type(sample))
        if not scopes:
            continue
        text = render(sample)
        for path, value, allowed in _booleans(sample):
            where = pattern(path)
            for other in allowed:
                if other is value or render(_with(sample, path, other)) != text:
                    continue
                for scope in scopes:
                    findings.add(
                        (scope, where, NOT_IN_TEXT),
                        f"sample {type(sample).__name__}: {where} {value!r} -> "
                        f"{other!r} leaves the text unchanged",
                    )


# Every area words a reference the API key can't see (the undisclosed link,
# ``Ref(id=None, name=None)``) as "hidden (a ... you can't see)".
HIDDEN_WORDING = "hidden ("
# Where a text reads more references as hidden than the JSON has.
HIDDEN_WHERE = "hidden reference"


def _hidden(value: Any, path: Path_ = ()) -> Iterator[Path_]:
    """The paths of the hidden references a dumped result holds: a dict whose
    keys are exactly ``id`` and ``name``, both null, or those and a parent's
    ``display_id`` (``ParentRef``, #569), all null."""
    if isinstance(value, dict):
        if set(value) in ({"id", "name"}, {"id", "name", "display_id"}) and all(
            item is None for item in value.values()
        ):
            yield path
            return
        for key, item in value.items():
            yield from _hidden(item, (*path, key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _hidden(item, (*path, index))


def hidden_findings(
    findings: Findings,
    samples: Iterable[ResultModel],
    tools: Mapping[type[ResultModel], list[str]],
) -> None:
    """Each sample a tool returns reads as many references as hidden as it
    publishes. A hidden reference dumps as two nulls, which
    ``sample_findings`` skips, and the recorded responses hold few, so only
    this check sees a hidden one read as "Unknown" or "none", or dropped
    from a list (fewer in the text: NOT_IN_TEXT at each hidden reference's
    path), or a null, which says nothing about one, read as hidden (more:
    NOT_IN_JSON at ``HIDDEN_WHERE``). Whether the wording names the right
    kind of thing is left to review and the tools' tests."""
    for sample in samples:
        scopes = tools.get(type(sample))
        if not scopes:
            continue
        paths = list(_hidden(sample.model_dump(mode="json")))
        read = render(sample).count(HIDDEN_WORDING)
        if read == len(paths):
            continue
        evidence = (
            f"sample {type(sample).__name__}: {len(paths)} hidden reference(s), "
            f"{read} read as hidden"
        )
        keys = (
            {(pattern(path), NOT_IN_TEXT) for path in paths}
            if read < len(paths)
            else {(HIDDEN_WHERE, NOT_IN_JSON)}
        )
        for scope in scopes:
            for where, effect in keys:
                findings.add((scope, where, effect), evidence)


def _strings(model: ResultModel, path: Path_ = ()) -> Iterator[tuple[Path_, str]]:
    """Every string a model holds, hidden fields included, with its path."""
    for name in type(model).model_fields:
        yield from _string_leaves(getattr(model, name), (*path, name))


def _string_leaves(value: Any, path: Path_) -> Iterator[tuple[Path_, str]]:
    if isinstance(value, ResultModel):
        yield from _strings(value, path)
    elif isinstance(value, list | tuple):
        for index, item in enumerate(value):
            yield from _string_leaves(item, (*path, index))
    elif isinstance(value, str):
        yield path, value


def ellipsis_findings(
    findings: Findings,
    samples: Iterable[ResultModel],
    tools: Mapping[type[ResultModel], list[str]],
) -> None:
    """ "..." follows only a shortened value (ADR 0006, Q6; #367): a value the
    text shows whole, followed by an ellipsis (also after a space or an
    opening bracket: " ...", " (...)"), says it was cut when it wasn't.
    Every string of the samples counts, hidden ones too, since the text may
    print those (a link's title). In a list (``listed_at``) a value's words
    may be parted by any whitespace, its lines joined or not (#419), and its
    closing quote may come before the ellipsis, as a JSON-quoted value's
    does (#463); an ellipsis on the next line still doesn't count."""
    for sample in samples:
        scopes = tools.get(type(sample))
        if not scopes:
            continue
        rendered = render(sample)
        lists = unmarked(rendered)
        for path, value in _strings(sample):
            text = rendered
            listed = listed_at(sample, path)
            if len(layout(value) if listed else value) < 4:
                continue
            if listed:
                text = lists
                whole = r"\s+".join(map(re.escape, value.split())) + '"?'
            else:
                whole = re.escape(value)
            if re.search(whole + _AFTER, text):
                for scope in scopes:
                    findings.add(
                        (scope, pattern(path), FALSE_ELLIPSIS),
                        f"sample {type(sample).__name__}: {value!r}",
                    )


# --- the shared pieces and the list renderers (v) -------------------------------------

# A noun no renderer uses, to cut the shared pieces' text into the parts every
# list prints whatever its noun.
_NOUN = "\x00"
PARITY_NOTICE = Notice(
    code="parity_check", field=None, message="Parity notice 7391: read this."
)
# The notice that says why a list's total is a lower bound
# (list_work_packages' scan stopped at its safety limit), which a renderer
# may print the safety limit's warning next to.
SCAN_NOTICE = Notice(
    code="scan_capped", field=None, message="Parity notice 7392: scan stopped."
)
# The lists whose total can be a lower bound (``Page.total_exact`` false):
# list_work_packages, when op-mcp checks the rows itself and its scan stops
# at the safety limit, and list_sprints, whose status scan does the same
# (#277 area 6). Every other list's total is OpenProject's, or the count of
# a list read whole.
LOWER_BOUND_LISTS: frozenset[type[ResultModel]] = frozenset(
    {WorkPackageList, SprintList}
)
# The lists whose page is truncated for another reason than the safety
# limit, with the warning they print for it in place of
# ``truncation_warning``: the sprint lists return their first page only,
# truncated whenever there are more (#277, Q22 (a), area 6).
TRUNCATION_WARNINGS: dict[type[ResultModel], Callable[[Page, str], str]] = {
    SprintWorkPackageList: first_page_warning,
    BacklogWorkPackageList: first_page_warning,
}


def _parts(piece: str) -> list[str]:
    return [part.strip() for part in piece.split(_NOUN) if part.strip()]


# The cases found missing as the fact they state: the footers of a list of
# one, and the notices of an empty list and of an empty page past the end
# (#481).
_SAME_FACT = {
    "complete list of one": "complete list",
    "past the end of one": "past the end",
    "notices[].message when empty": "notices[].message",
    "notices[].message past the end": "notices[].message",
}


def _noun_in(text: str, parts: list[str]) -> str | None:
    """The noun a renderer wrote between a footer's first two parts ("news
    entries" in "... of 3 news entries total ..."); None if the text lacks
    them."""
    if len(parts) < 2 or (start := text.find(parts[0])) < 0:
        return None
    start += len(parts[0])
    end = text.find(parts[1], start)
    return None if end < 0 else text[start:end].strip()


def list_piece_findings(
    findings: Findings,
    models: Iterable[type[ResultModel]],
    samples: Iterable[ResultModel],
    tools: Mapping[type[ResultModel], list[str]],
) -> None:
    """(v): every list model's renderer prints the shared pieces. Its first
    sample with items is rendered with a notice, with a page cut as
    ``page_of_fetch_all`` cuts it (whose warning a list that returns its first
    page only words as such: ``TRUNCATION_WARNINGS``), as a page cut whose
    total is a lower bound ("at least N", #277 area 5, decision 4 (d)) for a
    list that can have one (``LOWER_BOUND_LISTS``), alone and with the notice
    that says why, as a page past the first with a next page, so the footer
    must give both offsets, as a first page that holds the whole list, which
    the footer must say (#368, "complete list"), and as an
    empty page past the end, which must still give the total ("past the end");
    the text must hold what ``notices_block``, ``truncation_warning`` and
    ``pagination_footer`` write for them (apart from the list's noun). The
    empty page past the end, and an empty list (a total of 0), are also
    rendered with the notice, which they must print as a page with items
    does (#481), as the same fact. The
    same two footers are asked of a list of one, as the same facts, and a list
    that says it is complete must name a total of 1 with its singular noun,
    not with the noun it gives a longer list (#418: ``singular``): a renderer
    that leaves out the footer, or prints it only for some pages, or passes
    no ``singular``, is found."""
    samples = list(samples)
    for model in models:
        if not is_list(model):
            continue
        sample = next(
            (s for s in samples if type(s) is model and getattr(s, "items", None)), None
        )
        if sample is None:
            raise ValueError(
                f"{model.__name__}: add a sample with items to result_samples.py"
            )
        count = len(sample.items)  # type: ignore[attr-defined]
        cut = page_of_fetch_all(
            {
                "count": count,
                "total": count + 7,
                "_embedded": {"elements": [{}] * count},
            }
        )
        lower = Page(
            offset=0,
            count=count,
            total=count + 7,
            total_exact=False,
            next_offset=None,
            truncated=True,
        )
        more = Page(
            offset=20,
            count=count,
            total=count + 40,
            total_exact=True,
            next_offset=20 + count,
            truncated=False,
        )
        complete = Page(
            offset=0,
            count=count,
            total=count,
            total_exact=True,
            next_offset=None,
            truncated=False,
        )
        empty = Page(
            offset=0,
            count=0,
            total=0,
            total_exact=True,
            next_offset=None,
            truncated=False,
        )
        past = Page(
            offset=count + 40,
            count=0,
            total=count,
            total_exact=True,
            next_offset=None,
            truncated=False,
        )
        one = Page(
            offset=0,
            count=1,
            total=1,
            total_exact=True,
            next_offset=None,
            truncated=False,
        )
        past_one = Page(
            offset=41,
            count=0,
            total=1,
            total_exact=True,
            next_offset=None,
            truncated=False,
        )
        first = sample.items[:1]  # type: ignore[attr-defined]
        cut_warning = TRUNCATION_WARNINGS.get(model, truncation_warning)
        lower_bound: list[tuple[str, dict[str, Any], list[str]]] = [
            (
                "page.total_exact",
                {"page": lower, "notices": []},
                _parts(truncation_warning(lower, _NOUN)),
            ),
            (
                "page.total_exact with scan_capped",
                {"page": lower, "notices": [SCAN_NOTICE]},
                [
                    *_parts(truncation_warning(lower, _NOUN)),
                    notices_block([SCAN_NOTICE]).strip(),
                ],
            ),
        ]
        cases: list[tuple[str, dict[str, Any], list[str]]] = [
            (
                "notices[].message",
                {"notices": [PARITY_NOTICE]},
                [notices_block([PARITY_NOTICE]).strip()],
            ),
            (
                "page.truncated",
                {"page": cut, "notices": []},
                _parts(cut_warning(cut, _NOUN)),
            ),
            *(lower_bound if model in LOWER_BOUND_LISTS else []),
            (
                "page.next_offset",
                {"page": more, "notices": []},
                _parts(pagination_footer(more, _NOUN)),
            ),
            (
                "complete list",
                {"page": complete, "notices": []},
                _parts(pagination_footer(complete, _NOUN)),
            ),
            (
                "past the end",
                {"items": [], "page": past, "notices": []},
                _parts(pagination_footer(past, _NOUN)),
            ),
            (
                "notices[].message when empty",
                {"items": [], "page": empty, "notices": [PARITY_NOTICE]},
                [notices_block([PARITY_NOTICE]).strip()],
            ),
            (
                "notices[].message past the end",
                {"items": [], "page": past, "notices": [PARITY_NOTICE]},
                [notices_block([PARITY_NOTICE]).strip()],
            ),
            (
                "complete list of one",
                {"items": first, "page": one, "notices": []},
                _parts(pagination_footer(one, _NOUN, singular=_NOUN)),
            ),
            (
                "past the end of one",
                {"items": [], "page": past_one, "notices": []},
                _parts(pagination_footer(past_one, _NOUN, singular=_NOUN)),
            ),
        ]
        scopes = tools.get(model) or [model.__name__]
        nouns: dict[str, str | None] = {}
        said: set[str] = set()
        for where, update, parts in cases:
            text = render(sample.model_copy(update=update))
            nouns[where] = _noun_in(text, parts)
            missing = [part for part in parts if part not in text]
            if not missing:
                said.add(where)
            for scope in scopes:
                if missing:
                    # A list of one, or an empty page's notices, is a case
                    # of the same fact.
                    findings.add(
                        (scope, _SAME_FACT.get(where, where), NOT_IN_TEXT),
                        f"{model.__name__}'s renderer lacks {missing!r} ({where})",
                    )
        # A list that says it is complete gives its singular for a total of
        # 1: not the noun of a total of 41 or more.
        plural = nouns["page.next_offset"]
        for where in ("complete list of one", "past the end of one"):
            if "complete list" in said and plural and nouns[where] == plural:
                for scope in scopes:
                    findings.add(
                        (scope, where, PLURAL_FOR_ONE),
                        f"{model.__name__}'s renderer says '1 {plural}'",
                    )


# --- comparing with the lists ----------------------------------------------------------


def _field(where: str) -> str:
    """A finding's place without its case's label ("with summary: x" -> "x")."""
    return where.rpartition(": ")[2]


def compare(
    findings: Findings, exempt: Mapping[Key, Exempt], gaps: Mapping[Key, Gap]
) -> list[str]:
    """What doesn't match the lists: a finding neither lists, and an entry
    nothing found any more (a gap fixed, or an exemption no longer needed),
    which must go."""
    problems = []
    found = findings.keys()
    for key in sorted(found):
        scope, where, effect = key
        if key in gaps or key in exempt or ("*", _field(where), effect) in exempt:
            continue
        evidence = "; ".join(sorted(set(findings.found[key]))[:3])
        problems.append(f"new: {key} ({evidence})")
    for key in sorted(gaps):
        if key not in found:
            problems.append(f"fixed, still in GAPS: {key}")
    for key in sorted(exempt):
        scope, where, effect = key
        used = key in found or (
            scope == "*"
            and any(_field(w) == where and e == effect for _, w, e in found)
        )
        if not used:
            problems.append(f"not needed, still in EXEMPT: {key}")
    return problems


# --- descriptions, instructions and the skill (Q9) ----------------------------------------

# Words that name a part of one form; whole words, case-sensitive.
FORM_WORDS = ("footer", "structuredContent", "JSON")
_DOTTED = re.compile(r"\b[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+\b")
_SNAKE = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")


def published_fields(schemas: Iterable[Mapping[str, Any] | None]) -> set[str]:
    """The name of every field the output schemas publish, at any depth."""
    found: set[str] = set()
    pending = [schema for schema in schemas if schema]
    while pending:
        node = pending.pop()
        if isinstance(node, list):
            pending += node
            continue
        if not isinstance(node, Mapping):
            continue
        properties = node.get("properties") or {}
        found |= set(properties)
        pending += list(properties.values())
        pending += [
            node[key] for key in ("items", "anyOf", "oneOf", "allOf") if key in node
        ]
    return found


def description_texts(tools: Iterable[Any]) -> Iterator[tuple[str, str]]:
    """(where, text) of every text an agent reads about the tools: each
    tool's description ("list_news"), each parameter's ("list_news offset"),
    the server instructions, and the skill's files ("skill <path>")."""
    for tool in tools:
        yield tool.name, tool.description or ""
        for param, schema in (tool.parameters.get("properties") or {}).items():
            yield f"{tool.name} {param}", schema.get("description") or ""
    yield "instructions", INSTRUCTIONS
    for path in sorted(SKILLS.rglob("*.md")):
        yield (
            f"skill {path.relative_to(SKILLS).as_posix()}",
            path.read_text(encoding="utf-8"),
        )


def description_findings(
    texts: Iterable[tuple[str, str]], fields: set[str], parameters: set[str]
) -> dict[tuple[str, str], str]:
    """(where, what) -> the line it is on, for each reference to one form:

    - a dotted path of published field names ("page.next_offset");
    - a published field name with an underscore that no tool takes as a
      parameter ("next_offset", "total_exact");
    - a form word: "footer", "structuredContent", "JSON".

    Bare names ("id", "page") are ordinary prose: left to review."""
    found: dict[tuple[str, str], str] = {}
    for where, text in texts:
        for line in text.splitlines():
            hits = [
                m[0]
                for m in _DOTTED.finditer(line)
                if all(p in fields for p in m[0].split("."))
            ]
            hits += [
                m[0]
                for m in _SNAKE.finditer(line)
                if m[0] in fields and m[0] not in parameters
            ]
            hits += [w for w in FORM_WORDS if re.search(rf"\b{w}\b", line)]
            for hit in hits:
                found.setdefault((where, hit), line.strip())
    return found
