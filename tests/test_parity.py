"""The text and the structured content of a result carry the same facts
(ADR 0006; #373). Network-free.

The checks are in tests/parity.py, the tools' adapters in
tests/result_cases.py and the reviewed lists in tests/parity_lists.py. A pull
request's run changes one leaf per path pattern of each recorded response;
the nightly *Parity* workflow (.github/workflows/parity.yml) changes every
leaf: ``uv run pytest tests/test_parity.py --parity-leaves every``.
"""

import json
import re
from datetime import date
from typing import Annotated, Any, Literal

import pytest
from parity import (
    ABRIDGED,
    EFFECTS,
    EXEMPTION_KINDS,
    FALSE_ELLIPSIS,
    KIND_EFFECTS,
    NOT_IN_JSON,
    NOT_IN_TEXT,
    PLURAL_FOR_ONE,
    RAISES,
    UNLABELLED,
    Exempt,
    Findings,
    Gap,
    _picked,
    argument_choices,
    boolean_findings,
    changed_fields,
    changes,
    compare,
    description_findings,
    description_texts,
    differential,
    ellipsis_findings,
    hidden_findings,
    layout,
    list_piece_findings,
    listed_at,
    pattern,
    published_fields,
    result_model_of,
    sample_findings,
    tools_of_models,
)
from parity_lists import (
    ALLOWED_KINDS,
    DESCRIPTIONS_ALLOWED,
    EXEMPT,
    GAPS,
)
from pydantic import Field
from result_cases import (
    FIXTURES,
    RESULT_CASES,
    VERSIONS,
    ResultCase,
    load,
    tools_by_name,
)
from result_samples import SAMPLES, SPACED_NEWS, result_models
from test_tool_contract import PENDING, _release

from openproject_mcp.mapping import page_of_fetch_all
from openproject_mcp.params import READ_ONLY
from openproject_mcp.presentation import (
    notices_block,
    pagination_footer,
    render,
    truncation_warning,
    yes_no,
)
from openproject_mcp.presentation.rescheduling import rescheduled
from openproject_mcp.registry import Area
from openproject_mcp.results import Notice, Page, Ref, ResultModel
from openproject_mcp.results.connection import Connection
from openproject_mcp.results.news import NewsEntry
from openproject_mcp.results.rescheduling import (
    RescheduledWorkPackage,
    Rescheduling,
    ScheduleChange,
)
from openproject_mcp.server import mcp
from openproject_mcp.version import __version__

# A pull request's run took well under a second for news (#373), and 42 s on
# GitHub's runners with #277's areas 1-7 (#494), past the first guard of
# 30 s. Reviewed then (#277): the run stays one leaf per path pattern, as
# ADR 0006 Q6 decides, with room for the areas still to come. Past this,
# the bound on what it changes needs a review again (ADR 0006, Q6). It is
# clock time with the runner to itself: CI runs this test alone, before the
# rest of the suite runs in parallel (#584).
PULL_REQUEST_BUDGET_SECONDS = 90


@pytest.fixture
def every_leaf(request) -> bool:
    return request.config.getoption("--parity-leaves") == "every"


@pytest.fixture
def budgeted(request, every_leaf) -> bool:
    """Whether the run holds the check to its budget, which is clock time
    with the machine to itself (#584): not on every leaf; not on a
    pytest-xdist worker (``-n``), where the other workers share the cores
    (beside three of them on GitHub's runner it took 115 s of CPU time); not
    under pytest-testmon (``--testmon``), whose tracing makes it about four
    times slower. CI runs the check alone first (ci.yml), so the budget
    holds there."""
    config = request.config
    parallel = hasattr(config, "workerinput")
    traced = config.pluginmanager.has_plugin("TestmonCollect") or bool(
        config.getoption("testmon", default=False)
    )
    return not every_leaf and not parallel and not traced


# --- the result table ---------------------------------------------------------------


async def test_every_tool_with_an_output_schema_has_a_result_case():
    """A tool that publishes an output schema is run on recorded responses:
    an area's migration adds its cases to tests/result_cases.py."""
    with_schema = {t.name for t in await mcp.list_tools() if t.output_schema}
    assert with_schema, "no tool publishes an output schema"
    assert sorted(with_schema - {case.tool for case in RESULT_CASES}) == []
    assert sorted({case.tool for case in RESULT_CASES} - with_schema) == []


@pytest.mark.parametrize("case", RESULT_CASES, ids=lambda case: case.name)
def test_a_result_case_names_recorded_responses(case):
    """Each fixture a case names is recorded on at least one major (each of
    its alternatives, "a|b"), a success on one at least, and its tool returns
    a result model."""
    assert result_model_of(tools_by_name()[case.tool]) is not None
    for fixture in case.responses.values():
        for name in fixture.split("|"):
            assert any((FIXTURES / v / f"{name}.json").exists() for v in VERSIONS), name
        assert any(load(v, fixture) is not None for v in VERSIONS), fixture


def test_cases_of_one_tool_are_told_apart():
    names = [case.name for case in RESULT_CASES]
    assert len(names) == len(set(names))


# --- the check -----------------------------------------------------------------------


async def test_the_text_and_the_json_carry_the_same_facts(every_leaf, budgeted):
    """ADR 0006: every published fact is in the text and the text holds no
    fact the JSON lacks, except as EXEMPT allows; what GAPS lists is missing
    today. A finding neither lists fails, and so does an entry nothing
    finds any more."""
    findings = Findings()
    stats = await differential(findings, RESULT_CASES, every_leaf=every_leaf)
    tools = tools_of_models()
    sample_findings(findings, SAMPLES, tools)
    boolean_findings(findings, SAMPLES, tools)
    hidden_findings(findings, SAMPLES, tools)
    ellipsis_findings(findings, SAMPLES, tools)
    list_piece_findings(findings, result_models(), SAMPLES, tools)
    mode = "every leaf" if every_leaf else "one leaf per path pattern"
    print(f"parity ({mode}): {stats}; {len(findings.keys())} findings")
    problems = compare(findings, EXEMPT, GAPS)
    assert problems == [], "\n".join(problems)
    assert stats.changed > 0
    if budgeted:
        assert stats.seconds < PULL_REQUEST_BUDGET_SECONDS, str(stats)


# --- the lists -------------------------------------------------------------------------


def test_every_listed_key_names_a_known_effect():
    for scope, where, effect in [*EXEMPT, *GAPS]:
        assert effect in EFFECTS, (scope, where, effect)
        assert scope and where, (scope, where, effect)


def test_every_exemption_has_an_allowed_kind_and_a_reason():
    """The kinds of ADR 0006, Q4-Q6, each for its effect. ADR 0004's echoed
    kind is not one: an echoed value is a gap (Q4)."""
    assert "echoed" not in EXEMPTION_KINDS
    for key, exempt in EXEMPT.items():
        assert isinstance(exempt, Exempt)
        assert exempt.kind in EXEMPTION_KINDS, key
        assert key[2] in KIND_EFFECTS[exempt.kind], key
        assert len(exempt.reason) > 20, key


def test_every_gap_says_what_closes_it():
    for key, gap in GAPS.items():
        assert isinstance(gap, Gap)
        assert gap.closed_by, key
        assert key not in EXEMPT, f"{key}: a gap or an exemption, not both"
        assert key[2] != RAISES, f"{key}: a raising change is exempt or fixed (Q6)"


def test_no_gap_is_listed_from_2_0_0():
    """The gaps list is empty before the first 2.0.0 release candidate,
    2.0.0rc1 (ADR 0006 Q7, as amended by ADR 0008), as PENDING is
    (tests/test_tool_contract.py). ``_release`` reads 2.0.0rc1 as 2.0.0, so
    this fails the first candidate, not only the release pull request; on
    ``main``, which carries 1.x, it checks nothing."""
    if _release(__version__) >= (2, 0, 0):
        assert sorted(GAPS) == [], "close these gaps before 2.0.0rc1 (ADR 0008)"
        issues = [k for k, a in DESCRIPTIONS_ALLOWED.items() if a.kind == "issue"]
        assert issues == [], "make these descriptions form-neutral before 2.0.0rc1"


# --- the machinery finds what it should --------------------------------------------------


@pytest.mark.parametrize(
    ("value", "precise", "expected"),
    [
        (True, False, [("", False)]),
        (3, False, [("", 43)]),
        (1.5, False, [("", 42.0)]),
        ("Title", False, [("", "Title~1")]),
        ("", False, [("", "~1")]),
        (None, False, []),
        ("/api/v3/users/1", False, [("", "/api/v3/users/41")]),
        (
            "/api/v3/projects/3",
            False,
            [("", "/api/v3/projects/43"), ("kind", "/api/v3/programs/3")],
        ),
        (
            "/op/api/v3/programs/3",
            False,
            [("", "/op/api/v3/programs/43"), ("kind", "/op/api/v3/portfolios/3")],
        ),
        ("2024-02-29", False, [("", "2020-02-29")]),
        # A duration stays one (mapping.hours_of refuses anything else).
        ("PT1H30M", False, [("", "P40DT1H30M")]),
        ("P1DT2H", False, [("", "P41DT2H")]),
        ("P1.5D", False, [("", "P41.5D")]),
        ("PT0S", False, [("", "P40DT0S")]),
        ("P", False, [("", "P~1")]),
        ("PT", False, [("", "PT~1")]),
        ("2026-12-06T09:41:12.495Z", False, [("", "2022-12-06T09:41:12.495Z")]),
        (
            "2026-12-06T09:41:12.999Z",
            True,
            [
                ("", "2022-12-06T09:41:12.999Z"),
                ("precision", "2026-12-06T09:41:12.000Z"),
            ],
        ),
        (
            "2026-12-06T09:41:59Z",
            True,
            [("", "2022-12-06T09:41:59Z"), ("precision", "2026-12-06T09:41:00Z")],
        ),
    ],
)
def test_changes_keep_the_type_of_the_leaf(value, precise, expected):
    assert changes(value, precise=precise) == expected


def test_paths_collapse_list_indexes():
    assert pattern(("_embedded", "elements", 0, "_links", "self", "href")) == (
        "_embedded.elements[]._links.self.href"
    )
    assert pattern(()) == ""
    before = {"items": [{"id": 1, "tags": []}], "page": {"total": 1}}
    after = {"items": [{"id": 1, "tags": ["a"]}], "page": {"total": 2}}
    assert changed_fields(before, after) == {
        "items[].tags",
        "items[].tags[]",
        "page.total",
    }


# A probe area: a tool whose text leaves out a published fact (owner_id),
# prints a value only its hidden field has (self_href), and fails on a kind
# it doesn't know.


class _Probe(ResultModel):
    """A probe result."""

    id: int = Field(description="ID.")
    name: str = Field(description="Name.")
    owner_id: int | None = Field(description="Owner ID.")
    kind: str = Field(description="Kind.")
    self_href: str = Field(exclude=True, description="Self href. Not sent.")


class _ProbeList(ResultModel):
    """A probe list."""

    items: list[_Probe] = Field(description="Items.")
    page: Page = Field(description="Page.")
    notices: list[Notice] = Field(description="Notices.")


@render.register
def _(result: _Probe) -> str:
    return f"Probe #{result.id}: {result.name}... ({result.kind}) [{result.self_href}]"


@render.register
def _(result: _ProbeList) -> str:
    # Prints the IDs as positions, and forgets the kinds, the owners, the
    # notices, the truncation warning and, as 1.x did, the footer of a first
    # page that holds the whole list.
    text = "".join(f"- {item.id}. {item.name}\n" for item in result.items)
    page = result.page
    if page.offset == 0 and page.next_offset is None:
        return text
    return text + pagination_footer(page, "probes")


_PROBE_AREA = Area("probe", "Probe")


@_PROBE_AREA.tool(annotations=READ_ONLY)
async def get_probe(
    probe_id: Annotated[int, Field(gt=0, description="Probe ID")],
    client: Any = None,
) -> _Probe:
    """Get a probe."""
    body = await client.get_probe(probe_id)
    if body["kind"] not in ("alpha", "beta"):
        raise ValueError(f"unknown kind {body['kind']!r}")
    return _Probe(
        id=body["id"],
        name=body["name"],
        owner_id=int(body["owner"]["href"].rsplit("/", 1)[-1]),
        kind=body["kind"],
        self_href=body["self"]["href"],
    )


_PROBE_BODY = {
    "_type": "Probe",
    "id": 7,
    "name": "Seven",
    "kind": "alpha",
    "owner": {"href": "/api/v3/users/3"},
    "self": {"href": "/api/v3/probes/7"},
    "unused": None,
}


async def _probe_findings(case: ResultCase) -> Findings:
    findings = Findings()
    await differential(
        findings,
        [case],
        ["18"],
        tools={"get_probe": get_probe},
        loader=lambda version, fixture: dict(_PROBE_BODY),
    )
    return findings


async def test_the_check_finds_a_fact_missing_from_either_form():
    case = ResultCase(
        "get_probe",
        {"get_probe": "probe"},
        lambda bodies: {"probe_id": bodies["get_probe"]["id"]},
        values={"kind": ("beta",)},
    )
    findings = await _probe_findings(case)
    assert findings.keys() == {
        # the owner's ID is only in the JSON
        ("get_probe", "owner_id", NOT_IN_TEXT),
        # the self href is only in the text
        ("get_probe", "get_probe self.href", NOT_IN_JSON),
    }
    assert compare(findings, {}, {}) == [
        "new: ('get_probe', 'get_probe self.href', 'not in JSON') "
        "(get_probe on 18: get_probe self.href)",
        "new: ('get_probe', 'owner_id', 'not in text') "
        "(get_probe on 18: get_probe owner.href)",
    ]


async def test_a_change_that_makes_the_tool_raise_is_a_finding():
    """Without a valid other value for ``kind``, its change raises: a finding,
    never skipped (ADR 0006, Q6)."""
    case = ResultCase(
        "get_probe",
        {"get_probe": "probe"},
        lambda bodies: {"probe_id": bodies["get_probe"]["id"]},
    )
    findings = await _probe_findings(case)
    assert ("get_probe", "get_probe kind", RAISES) in findings
    exempt = {
        ("get_probe", "get_probe kind", RAISES): Exempt("raises", "a probe's kind"),
        ("get_probe", "get_probe self.href", NOT_IN_JSON): Exempt("form", "a probe"),
    }
    gaps = {("get_probe", "owner_id", NOT_IN_TEXT): Gap("#1", "a probe's owner")}
    assert compare(findings, exempt, gaps) == []


def test_a_form_exempts_only_a_fact_the_json_has_another_way():
    """ADR 0004's forms run text -> JSON: a published fact the text lacks is
    no form, but a gap (or a notice's code or field)."""
    assert KIND_EFFECTS["form"] == {NOT_IN_JSON}
    assert all(
        effect != NOT_IN_TEXT or kind == "notice"
        for kind, effects in KIND_EFFECTS.items()
        for effect in effects
    )


async def test_a_labelled_case_keeps_its_findings_apart():
    """A fact missing from one labelled case's text is that case's finding,
    so another case's gap can't hide it; a "*" exemption still matches the
    field."""
    case = ResultCase(
        "get_probe",
        {"get_probe": "probe"},
        lambda bodies: {"probe_id": bodies["get_probe"]["id"]},
        label="as a probe",
        values={"kind": ("beta",)},
    )
    findings = await _probe_findings(case)
    assert findings.keys() == {
        ("get_probe", "as a probe: owner_id", NOT_IN_TEXT),
        ("get_probe", "as a probe: get_probe self.href", NOT_IN_JSON),
    }
    gaps = {("get_probe", "owner_id", NOT_IN_TEXT): Gap("#1", "a probe's owner")}
    exempt = {
        ("*", "owner_id", NOT_IN_TEXT): Exempt("notice", "a probe's owner"),
        ("get_probe", "as a probe: get_probe self.href", NOT_IN_JSON): Exempt(
            "form", "a probe"
        ),
    }
    problems = compare(findings, {}, gaps)
    assert any(
        p.startswith("new: ('get_probe', 'as a probe: owner_id', 'not in text')")
        for p in problems
    )
    assert "fixed, still in GAPS: ('get_probe', 'owner_id', 'not in text')" in problems
    assert compare(findings, exempt, {}) == []


# A probe whose arguments have a fixed set of values, which it looks up: a
# change outside them would raise, so the check changes them only to those.

_PICKS = {"alpha": "first", "beta": "second"}
_CLEARS = {"parent": "the parent", "version": "the version"}
_COLORS = {"red": "warm", "blue": "cold"}


class _Choice(ResultModel):
    """A probe of choices."""

    id: int = Field(description="ID.")
    pick: str = Field(description="What the pick means.")
    cleared: list[str] = Field(description="What was cleared.")
    color: str = Field(description="What the color means.")


@render.register
def _(result: _Choice) -> str:
    cleared = ", ".join(result.cleared)
    return f"Choice #{result.id}: {result.pick}; {result.color}; cleared {cleared}"


@_PROBE_AREA.tool(annotations=READ_ONLY)
async def get_choice(
    choice_id: Annotated[int, Field(gt=0, description="Choice ID")],
    pick: Annotated[Literal["alpha", "beta"], Field(description="Pick")] = "alpha",
    clear: Annotated[
        list[Literal["parent", "version"]] | None, Field(description="Clear")
    ] = None,
    color: Annotated[str, Field(description="Color")] = "red",
    client: Any = None,
) -> _Choice:
    """Get a choice."""
    body = await client.get_choice(choice_id)
    return _Choice(
        id=body["id"],
        pick=_PICKS[pick],
        cleared=[_CLEARS[name] for name in clear or []],
        color=_COLORS[color],
    )


def test_an_argument_s_values_come_from_its_type():
    assert argument_choices(get_choice, ("pick",)) == ("alpha", "beta")
    assert argument_choices(get_choice, ("clear", 0)) == ("parent", "version")
    assert argument_choices(get_choice, ("clear",)) is None
    assert argument_choices(get_choice, ("color",)) is None
    assert argument_choices(get_choice, ("choice_id",)) is None


async def test_an_argument_changes_only_to_a_valid_value():
    """ADR 0006, Q6: a Literal argument changes to its other values (in a
    list, one the list doesn't hold), and a string with a fixed set of values
    to those its case gives; none of these changes raises."""
    case = ResultCase(
        "get_choice",
        {"get_choice": "choice"},
        lambda bodies: {
            "choice_id": bodies["get_choice"]["id"],
            "pick": "alpha",
            "clear": ["parent"],
            "color": "red",
        },
        values={"argument color": ("blue",)},
    )
    findings = Findings()
    stats = await differential(
        findings,
        [case],
        ["18"],
        tools={"get_choice": get_choice},
        loader=lambda version, fixture: {"_type": "Choice", "id": 7301},
    )
    assert findings.keys() == set()
    # the body's ID, then each argument once
    assert stats.changed == 1 + 4
    # Without the color's values, its change makes the tool raise.
    findings = Findings()
    await differential(
        findings,
        [ResultCase(case.tool, case.responses, case.arguments)],
        ["18"],
        tools={"get_choice": get_choice},
        loader=lambda version, fixture: {"_type": "Choice", "id": 7301},
    )
    assert findings.keys() == {("get_choice", "argument color", RAISES)}


# --- every leaf, or one per path pattern ---------------------------------------------------


def test_every_leaf_mode_changes_each_element_and_counts_each_null():
    found = [
        (("items", 0, "name"), "a"),
        (("items", 1, "name"), "b"),
        (("items", 0, "note"), None),
        (("items", 1, "note"), "n"),
        (("items", 0, "gone"), None),
        (("items", 1, "gone"), None),
        (("items", 0, "_type"), "X"),
    ]
    assert _picked(found, every_leaf=False) == (
        [(("items", 0, "name"), "a"), (("items", 1, "note"), "n")],
        1,
    )
    assert _picked(found, every_leaf=True) == (
        [
            (("items", 0, "name"), "a"),
            (("items", 1, "name"), "b"),
            (("items", 1, "note"), "n"),
        ],
        3,
    )
    # A pattern with values of its own (a case's ``values``) has its nulls
    # changed too: to each of those values.
    assert _picked(found, every_leaf=False, valued={"items[].gone"}) == (
        [
            (("items", 0, "name"), "a"),
            (("items", 1, "note"), "n"),
            (("items", 0, "gone"), None),
        ],
        0,
    )
    assert _picked(found, every_leaf=True, valued={"items[].gone"})[1] == 1


class _Named(ResultModel):
    """A named probe."""

    id: int = Field(description="ID.")
    name: str = Field(description="Name.")


class _FirstOnly(ResultModel):
    """A list whose text names its first item only."""

    items: list[_Named] = Field(description="Items.")


@render.register
def _(result: _FirstOnly) -> str:
    lines = [f"- #{item.id}" for item in result.items]
    if result.items:
        lines[0] += f" {result.items[0].name}"
    return "\n".join(lines)


@_PROBE_AREA.tool(annotations=READ_ONLY)
async def list_firsts(client: Any = None) -> _FirstOnly:
    """List probes."""
    body = await client.list_firsts()
    return _FirstOnly(
        items=[
            _Named(id=e["id"], name=e["name"]) for e in body["_embedded"]["elements"]
        ]
    )


async def test_only_every_leaf_mode_sees_an_element_rendered_unlike_the_first():
    """The nightly run (every leaf) changes the second element too, which a
    pull request's run (one leaf per path pattern) leaves as it is."""
    body = {
        "_type": "Collection",
        "count": 2,
        "total": 2,
        "_embedded": {
            "elements": [
                {"_type": "Named", "id": 7301, "name": "Seven"},
                {"_type": "Named", "id": 7302, "name": "Eight"},
            ]
        },
    }
    found = {}
    for every_leaf in (False, True):
        findings = Findings()
        await differential(
            findings,
            [ResultCase("list_firsts", {"list_firsts": "firsts"})],
            ["18"],
            every_leaf=every_leaf,
            tools={"list_firsts": list_firsts},
            loader=lambda version, fixture: body,
        )
        found[every_leaf] = findings.keys()
    assert found == {False: set(), True: {("list_firsts", "items[].name", NOT_IN_TEXT)}}


def test_the_lists_must_match_what_is_found():
    findings = Findings()
    findings.add(("t", "a", NOT_IN_TEXT), "evidence")
    findings.add(("t", "notices[].code", NOT_IN_TEXT), "evidence")
    exempt = {
        ("*", "notices[].code", NOT_IN_TEXT): Exempt("notice", "reason"),
        ("*", "notices[].field", NOT_IN_TEXT): Exempt("notice", "reason"),
    }
    gaps = {("t", "a", NOT_IN_TEXT): Gap("#1"), ("t", "b", NOT_IN_TEXT): Gap("#2")}
    assert compare(findings, exempt, gaps) == [
        "fixed, still in GAPS: ('t', 'b', 'not in text')",
        "not needed, still in EXEMPT: ('*', 'notices[].field', 'not in text')",
    ]


def test_the_sample_checks_find_what_the_text_leaves_out():
    probe = _Probe(
        id=7301, name="Seven", owner_id=7302, kind="alpha", self_href="/p/7301"
    )
    other = _Probe(
        id=7303, name="Eight", owner_id=None, kind="beta", self_href="/p/7303"
    )
    probes = _ProbeList(
        items=[probe, other],
        page=Page(
            offset=0,
            count=2,
            total=2,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
    )
    tools = {_Probe: ["get_probe"], _ProbeList: ["list_probes"]}
    findings = Findings()
    sample_findings(findings, [probe, probes], tools)
    ellipsis_findings(findings, [probe], tools)
    list_piece_findings(findings, [_ProbeList], [probes], tools)
    assert findings.keys() == {
        ("get_probe", "owner_id", NOT_IN_TEXT),
        ("get_probe", "name", FALSE_ELLIPSIS),
        ("list_probes", "items[].id", UNLABELLED),
        ("list_probes", "items[].owner_id", NOT_IN_TEXT),
        ("list_probes", "items[].kind", NOT_IN_TEXT),
        ("list_probes", "notices[].message", NOT_IN_TEXT),
        ("list_probes", "page.truncated", NOT_IN_TEXT),
        # it prints no footer for a list complete on its first page
        ("list_probes", "complete list", NOT_IN_TEXT),
    }


class _QuietList(ResultModel):
    """A probe list whose text says nothing about an empty page."""

    items: list[_Probe] = Field(description="Items.")
    page: Page = Field(description="Page.")
    notices: list[Notice] = Field(description="Notices.")


@render.register
def _(result: _QuietList) -> str:
    if not result.items:
        return "Nothing found." + notices_block(result.notices)
    text = "".join(f"- {item.name} (ID: {item.id})\n" for item in result.items)
    return (
        truncation_warning(result.page, "probes")
        + text
        + pagination_footer(result.page, "probes", singular="probe")
        + notices_block(result.notices)
    )


def test_an_empty_page_past_the_end_must_give_the_total():
    """A renderer that says "nothing found" for any empty page tells a client
    that reads only the text that the list is empty, while the page gives
    its total (#395)."""
    probe = _Probe(
        id=7301, name="Seven", owner_id=7302, kind="alpha", self_href="/p/7301"
    )
    quiet = _QuietList(
        items=[probe],
        page=Page(
            offset=0,
            count=1,
            total=1,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
    )
    findings = Findings()
    list_piece_findings(findings, [_QuietList], [quiet], {_QuietList: ["list_quiet"]})
    assert findings.keys() == {("list_quiet", "past the end", NOT_IN_TEXT)}


class _PluralList(ResultModel):
    """A probe list that says it is complete, but names one probe "probes"."""

    items: list[_Probe] = Field(description="Items.")
    page: Page = Field(description="Page.")
    notices: list[Notice] = Field(description="Notices.")


@render.register
def _(result: _PluralList) -> str:
    footer = pagination_footer(result.page, "probes")
    if not result.items:
        return (
            ("Nothing on this page.\n" if footer else "Nothing found.")
            + footer
            + notices_block(result.notices)
        )
    text = "".join(f"- {item.name} (ID: {item.id})\n" for item in result.items)
    return (
        truncation_warning(result.page, "probes")
        + text
        + footer
        + notices_block(result.notices)
    )


def test_a_list_that_says_it_is_complete_names_one_in_the_singular():
    """A list gives the footer its singular, or a list of one ends with "of
    1 probes total" (#418)."""
    probe = _Probe(
        id=7301, name="Seven", owner_id=7302, kind="alpha", self_href="/p/7301"
    )
    page = Page(
        offset=0, count=1, total=1, total_exact=True, next_offset=None, truncated=False
    )
    plural = _PluralList(items=[probe], page=page, notices=[])
    findings = Findings()
    list_piece_findings(findings, [_PluralList], [plural], {_PluralList: ["list_pl"]})
    assert findings.keys() == {
        ("list_pl", "complete list of one", PLURAL_FOR_ONE),
        ("list_pl", "past the end of one", PLURAL_FOR_ONE),
    }
    # With its singular it passes: _QuietList's renderer, above, gives it,
    # and its only finding is its empty page.


class _UnnoticedList(ResultModel):
    """A probe list that prints its notices only on a page with items."""

    items: list[_Probe] = Field(description="Items.")
    page: Page = Field(description="Page.")
    notices: list[Notice] = Field(description="Notices.")


@render.register
def _(result: _UnnoticedList) -> str:
    footer = pagination_footer(result.page, "probes", singular="probe")
    if not result.items:
        return ("Nothing on this page.\n" if footer else "Nothing found.") + footer
    text = "".join(f"- {item.name} (ID: {item.id})\n" for item in result.items)
    return (
        truncation_warning(result.page, "probes")
        + text
        + footer
        + notices_block(result.notices)
    )


def test_an_empty_page_must_print_its_notices():
    """A renderer that leaves the notices out of its empty branch is found,
    for an empty list and for an empty page past the end, under the key of
    a page with items (#481)."""
    probe = _Probe(
        id=7301, name="Seven", owner_id=7302, kind="alpha", self_href="/p/7301"
    )
    page = Page(
        offset=0, count=1, total=1, total_exact=True, next_offset=None, truncated=False
    )
    unnoticed = _UnnoticedList(items=[probe], page=page, notices=[])
    findings = Findings()
    list_piece_findings(
        findings, [_UnnoticedList], [unnoticed], {_UnnoticedList: ["list_un"]}
    )
    key = ("list_un", "notices[].message", NOT_IN_TEXT)
    assert findings.keys() == {key}
    evidence = findings.found[key]
    assert len(evidence) == 2
    assert "(notices[].message when empty)" in evidence[0]
    assert "(notices[].message past the end)" in evidence[1]


class _Short(ResultModel):
    """A result whose text shortens its name."""

    name: str = Field(description="Name.")


@render.register
def _(result: _Short) -> str:
    return f"{result.name[:20]}..."


class _Cut(ResultModel):
    """A result whose text cuts its name without saying so."""

    name: str = Field(description="Name.")


@render.register
def _(result: _Cut) -> str:
    return result.name[:20]


def test_a_value_the_text_shortens_and_says_so_is_abridged():
    findings = Findings()
    sample_findings(findings, [_Short(name="N" * 40)], {_Short: ["get_short"]})
    assert findings.keys() == {("get_short", "name", ABRIDGED)}
    # Shortened without saying so, it is missing.
    findings = Findings()
    sample_findings(findings, [_Cut(name="N" * 40)], {_Cut: ["get_cut"]})
    assert findings.keys() == {("get_cut", "name", NOT_IN_TEXT)}


class _Owned(ResultModel):
    """A result with references the API key may not see, which its text
    words as ``style`` says."""

    owners: list[Ref | None] = Field(description="Owners.")
    style: str = Field(exclude=True, description="How. Not sent.")


def _owner(owner: Ref | None, style: str) -> str:
    if owner is None:
        return "hidden (an owner you can't see)" if style == "null" else "none"
    if owner.id is None and owner.name is None:
        if style == "drop":
            return ""
        return "Unknown" if style == "unknown" else "hidden (an owner you can't see)"
    return f"{owner.name} (ID: {owner.id})"


@render.register
def _(result: _Owned) -> str:
    return ", ".join(filter(None, (_owner(o, result.style) for o in result.owners)))


@pytest.mark.parametrize(
    ("style", "expected"),
    [
        ("hidden", set()),
        ("unknown", {("get_owned", "owners[]", NOT_IN_TEXT)}),
        ("drop", {("get_owned", "owners[]", NOT_IN_TEXT)}),
        ("null", {("get_owned", "hidden reference", NOT_IN_JSON)}),
    ],
)
def test_a_hidden_reference_must_read_as_hidden(style, expected):
    """A hidden reference dumps as two nulls, which the sample check skips:
    the text must read as many references as hidden as the JSON holds, so a
    hidden one read as "Unknown" or dropped, and a null read as hidden, are
    found."""
    owned = _Owned(
        owners=[Ref(id=7301, name="Seven"), Ref(id=None, name=None), None],
        style=style,
    )
    findings = Findings()
    hidden_findings(findings, [owned], {_Owned: ["get_owned"]})
    assert findings.keys() == expected


class _Dotted(ResultModel):
    """A result whose text puts an ellipsis after its whole name."""

    name: str = Field(description="Name.")
    style: str = Field(exclude=True, description="How. Not sent.")


@render.register
def _(result: _Dotted) -> str:
    return f"{result.name}{result.style}"


@pytest.mark.parametrize(
    ("style", "false"),
    [
        ("...", True),
        ("…", True),
        (" ...", True),
        (" (...)", True),
        ("\t[…]", True),
        ("\n...", False),
        (" (more)", False),
    ],
)
def test_an_ellipsis_after_a_whole_value_is_found_in_any_style(style, false):
    findings = Findings()
    sample = _Dotted(name="Release train", style=style)
    ellipsis_findings(findings, [sample], {_Dotted: ["get_dotted"]})
    assert (("get_dotted", "name", FALSE_ELLIPSIS) in findings) is false


def test_a_sample_number_must_be_distinctive():
    probe = _Probe(id=7, name="Seven", owner_id=None, kind="alpha", self_href="")
    with pytest.raises(ValueError, match="distinctive"):
        sample_findings(Findings(), [probe], {_Probe: ["get_probe"]})


class _Hours(ResultModel):
    """A result whose text spells its hours as ``spelling`` says."""

    hours: float = Field(description="Hours.")
    spelling: str = Field(exclude=True, description="How. Not sent.")


@render.register
def _(result: _Hours) -> str:
    spelled = {
        "repr": repr(result.hours),
        "round 3": str(round(result.hours, 3)),
        "round 4": str(round(result.hours, 4)),
        "g": f"{result.hours:g}",
    }[result.spelling]
    return f"Hours: {spelled}\n"


@pytest.mark.parametrize("spelling", ["repr", "round 3", "round 4", "g"])
def test_a_float_must_be_given_to_every_digit(spelling):
    """A float sample is looked for as ``repr`` spells it: a text that
    rounds it, even to 3 decimals or more, leaves it out (#277 area 3's
    hours)."""
    findings = Findings()
    sample = _Hours(hours=120 + 1 / 3, spelling=spelling)
    sample_findings(findings, [sample], {_Hours: ["get_hours"]})
    expected = set() if spelling == "repr" else {("get_hours", "hours", NOT_IN_TEXT)}
    assert findings.keys() == expected


# In a list, whitespace is layout (maintainers' decision of 2026-12-06 on
# #419): a list may print a value's lines joined with spaces; a detail and a
# confirmation print it exactly.
SPACED = "Two lines:\nthe second\twith a tab"


class _Joined(ResultModel):
    """A detail whose text joins its name's lines."""

    name: str = Field(description="Name.")


@render.register
def _(result: _Joined) -> str:
    return f"Name: {layout(result.name)}\n"


class _SpacedList(ResultModel):
    """A list that prints its names joined or as they are, then ``style``."""

    items: list[_Named] = Field(description="Items.")
    page: Page = Field(description="Page.")
    notices: list[Notice] = Field(description="Notices.")
    joined: bool = Field(exclude=True, description="Join the lines. Not sent.")
    style: str = Field(exclude=True, description="After a name. Not sent.")


@render.register
def _(result: _SpacedList) -> str:
    return "".join(
        f"- {layout(item.name) if result.joined else item.name}{result.style}"
        f" (ID: {item.id})\n"
        for item in result.items
    ) + pagination_footer(result.page, "names")


def _spaced_list(name: str, *, joined: bool, style: str = "") -> _SpacedList:
    page = Page(
        offset=0, count=1, total=1, total_exact=True, next_offset=None, truncated=False
    )
    return _SpacedList(
        items=[_Named(id=7331, name=name)],
        page=page,
        notices=[],
        joined=joined,
        style=style,
    )


@pytest.mark.parametrize("joined", [True, False], ids=["joined", "as sent"])
def test_in_a_list_whitespace_is_layout(joined):
    """A list may join a value's lines, or print them; a value of
    whitespace only may print nothing (#419)."""
    tools = {_SpacedList: ["list_spaced"]}
    for name in (SPACED, " \n\t "):
        findings = Findings()
        sample_findings(findings, [_spaced_list(name, joined=joined)], tools)
        ellipsis_findings(findings, [_spaced_list(name, joined=joined)], tools)
        assert findings.keys() == set(), name


def test_a_detail_that_joins_a_value_s_lines_leaves_the_value_out():
    """A detail is compared exactly: joined, the value is not in its text
    (#419)."""
    findings = Findings()
    sample_findings(findings, [_Joined(name=SPACED)], {_Joined: ["get_joined"]})
    assert findings.keys() == {("get_joined", "name", NOT_IN_TEXT)}


class _Confirmed(ResultModel):
    """A confirmation with a rescheduling report; its text joins the lines of
    its own name and of each moved work package's subject."""

    name: str = Field(description="Name.")
    rescheduled: Rescheduling = Field(description="What moved.")


@render.register
def _(result: _Confirmed) -> str:
    return f"Name: {layout(result.name)}\n" + rescheduled(result.rescheduled)


# Not the confirmation's own name: only the report's bullet can print it.
MOVED_SUBJECT = "Test\nthe\tprototype"


def _confirmed() -> _Confirmed:
    moved = RescheduledWorkPackage(
        work_package=Ref(id=7341, name=MOVED_SUBJECT),
        changes=[
            ScheduleChange(
                field="start_date", before=date(2027, 3, 1), after=date(2027, 3, 8)
            )
        ],
    )
    return _Confirmed(
        name=SPACED,
        rescheduled=Rescheduling(
            work_packages=[moved], checked=120, complete=True, error=None
        ),
    )


def test_in_a_confirmation_s_bullet_list_whitespace_is_layout():
    """The rescheduling report is a bullet list (#423, point 3): a moved work
    package's subject may join its lines, as in a list; the confirmation's
    own name may not (#419)."""
    sample = _confirmed()
    assert listed_at(sample, ("rescheduled", "work_packages", 0, "work_package"))
    assert not listed_at(sample, ("rescheduled", "checked"))
    assert not listed_at(sample, ("name",))
    findings = Findings()
    sample_findings(findings, [sample], {_Confirmed: ["confirm"]})
    ellipsis_findings(findings, [sample], {_Confirmed: ["confirm"]})
    assert findings.keys() == {("confirm", "name", NOT_IN_TEXT)}


class _CutConfirmed(_Confirmed):
    """A confirmation whose report prints only the first line of a moved work
    package's subject."""


@render.register
def _(result: _CutConfirmed) -> str:
    report = result.rescheduled.model_copy(
        update={
            "work_packages": [
                moved.model_copy(
                    update={
                        "work_package": Ref(
                            id=moved.work_package.id,
                            name=(moved.work_package.name or "").splitlines()[0],
                        )
                    }
                )
                for moved in result.rescheduled.work_packages
            ]
        }
    )
    return render(_Confirmed(name=result.name, rescheduled=report))


def test_a_bullet_that_cuts_a_moved_subject_leaves_it_out():
    """The bullet's own subject is checked: printing its first line only is a
    finding, though the report is a list (#423)."""
    sample = _CutConfirmed(**dict(_confirmed()))
    findings = Findings()
    sample_findings(findings, [sample], {_CutConfirmed: ["confirm"]})
    assert (
        "confirm",
        "rescheduled.work_packages[].work_package.name",
        NOT_IN_TEXT,
    ) in findings


class _JoinedNews(NewsEntry):
    """A news entry whose text joins the summary's lines, as a list does."""


@render.register
def _(result: _JoinedNews) -> str:
    fields = {name: getattr(result, name) for name in NewsEntry.model_fields}
    entry = NewsEntry.model_construct(**{**fields, "summary": layout(result.summary)})
    return render(entry)


def test_get_news_must_print_a_multi_line_summary_exactly():
    """get_news prints the summary as OpenProject sent it: a renderer that
    joined its lines, as list_news does, is a finding (#419)."""
    summary = SPACED_NEWS.summary
    assert summary is not None
    assert "\r\n" in summary and "\t" in summary
    assert "\r" in summary.replace("\r\n", "")
    assert summary != summary.strip()
    tools = {NewsEntry: ["get_news"], _JoinedNews: ["get_news"]}
    findings = Findings()
    sample_findings(findings, [SPACED_NEWS], tools)
    assert findings.keys() == set()
    joined = _JoinedNews(
        **SPACED_NEWS.model_dump(),
        project_link=SPACED_NEWS.project_link,
        author_link=SPACED_NEWS.author_link,
        created_at_text=SPACED_NEWS.created_at_text,
    )
    sample_findings(findings, [joined], tools)
    assert findings.keys() == {("get_news", "summary", NOT_IN_TEXT)}


@pytest.mark.parametrize(
    ("style", "false"), [("...", True), (" (...)", True), ("\n...", False)]
)
def test_in_a_list_an_ellipsis_after_a_joined_value_is_found(style, false):
    """A list that joins a whole value's lines and puts "..." after it says
    it was cut when it wasn't; an ellipsis on the next line doesn't (#419)."""
    for joined in (True, False):
        findings = Findings()
        sample = _spaced_list(SPACED, joined=joined, style=style)
        ellipsis_findings(findings, [sample], {_SpacedList: ["list_spaced"]})
        found = ("list_spaced", "items[].name", FALSE_ELLIPSIS) in findings
        assert found is false, joined


# A list value may be JSON-quoted (maintainers' decision D6 on #463, under
# ADR 0006 Q4): a list quotes a name that could read as list syntax, so the
# check reads a quoted value back. A detail still prints the value as sent.
# The quote and the backslash make the quoted text differ from the value.
RISKY = 'Say "hi" ** (ID: 9) `x` \\ done'


class _QuotedList(ResultModel):
    """A list that prints its names as ``style`` says: JSON-quoted, quoted
    after a stray quote on the line, a JSON string of another name, or
    quoted and followed by "..."."""

    items: list[_Named] = Field(description="Items.")
    page: Page = Field(description="Page.")
    notices: list[Notice] = Field(description="Notices.")
    style: str = Field(exclude=True, description="How a name prints. Not sent.")


@render.register
def _(result: _QuotedList) -> str:
    def name(item: _Named) -> str:
        quoted = json.dumps(item.name, ensure_ascii=False)
        return {
            "quoted": f"**{quoted}**",
            "stray": f'5" pipe, **{quoted}**',
            "other": f"**{json.dumps('Another name')}**",
            "cut": f"{quoted}...",
        }[result.style]

    return "".join(
        f"- {name(item)} (ID: {item.id})\n" for item in result.items
    ) + pagination_footer(result.page, "names")


def _quoted_list(style: str, name: str = RISKY) -> _QuotedList:
    page = Page(
        offset=0, count=1, total=1, total_exact=True, next_offset=None, truncated=False
    )
    return _QuotedList(
        items=[_Named(id=7351, name=name)], page=page, notices=[], style=style
    )


class _QuotedDetail(ResultModel):
    """A detail that JSON-quotes its name."""

    name: str = Field(description="Name.")


@render.register
def _(result: _QuotedDetail) -> str:
    return f"Name: {json.dumps(result.name)}\n"


@pytest.mark.parametrize("style", ["quoted", "stray"])
def test_in_a_list_a_value_may_be_json_quoted(style):
    """A JSON-quoted value is read back, also after a stray quote on its line
    (#463)."""
    tools = {_QuotedList: ["list_quoted"]}
    findings = Findings()
    sample_findings(findings, [_quoted_list(style)], tools)
    ellipsis_findings(findings, [_quoted_list(style)], tools)
    assert findings.keys() == set()


def test_a_list_that_quotes_another_value_leaves_the_value_out():
    """A JSON string in a list's text stands for the value it decodes to
    only: a list that prints another one still has a gap (#463)."""
    findings = Findings()
    sample_findings(findings, [_quoted_list("other")], {_QuotedList: ["list_quoted"]})
    assert findings.keys() == {("list_quoted", "items[].name", NOT_IN_TEXT)}


@pytest.mark.parametrize(
    "name",
    [
        # JSON escapes the quote: the value isn't in the text even as a part.
        'Say "hi" plainly',
        # Nothing to escape: the value is found inside its own quotes but
        # for the rule.
        "Ada Lovelace",
    ],
)
def test_a_list_that_quotes_a_value_without_list_syntax_leaves_it_out(name):
    """Only a value ``list_value`` quotes may print quoted; a list that
    quotes any other has a gap (#463)."""
    findings = Findings()
    sample = _quoted_list("quoted", name=name)
    sample_findings(findings, [sample], {_QuotedList: ["list_quoted"]})
    assert findings.keys() == {("list_quoted", "items[].name", NOT_IN_TEXT)}


def test_a_detail_that_quotes_a_value_leaves_the_value_out():
    """A detail is compared exactly: quoted, the value is not in its text
    (#463)."""
    findings = Findings()
    sample_findings(findings, [_QuotedDetail(name=RISKY)], {_QuotedDetail: ["get_q"]})
    assert findings.keys() == {("get_q", "name", NOT_IN_TEXT)}


def test_in_a_list_an_ellipsis_after_a_quoted_value_is_found():
    """A list that quotes a whole value and puts "..." after the closing
    quote says it was cut when it wasn't (#463)."""
    findings = Findings()
    sample = _quoted_list("cut", name="A whole name with `code`")
    ellipsis_findings(findings, [sample], {_QuotedList: ["list_quoted"]})
    assert ("list_quoted", "items[].name", FALSE_ELLIPSIS) in findings


# Booleans: set to each other value their type allows, they change the text
# (maintainers' decision 3 for #277 area 1: the check sees a boolean the tool
# derives, such as test_connection's supported).


class _Flags(ResultModel):
    """A result with booleans its text prints, tells apart in part, or
    leaves out."""

    shown: bool = Field(description="Printed.")
    maybe: bool | None = Field(description="Printed as yes or no only.")
    quiet: bool = Field(description="Left out.")
    hidden: bool = Field(exclude=True, description="Not sent.")


@render.register
def _(result: _Flags) -> str:
    # Tells a null maybe from false not at all, and leaves quiet out.
    return f"Shown: {yes_no(result.shown)}; maybe: {yes_no(bool(result.maybe))}\n"


class _FlagList(ResultModel):
    """A list of flags; its text forgets the page."""

    items: list[_Flags] = Field(description="Items.")
    page: Page = Field(description="Page.")
    notices: list[Notice] = Field(description="Notices.")


@render.register
def _(result: _FlagList) -> str:
    return "".join(render(item) for item in result.items)


def _flags(maybe: bool | None) -> _Flags:
    return _Flags(shown=True, maybe=maybe, quiet=False, hidden=True)


def test_a_boolean_the_text_leaves_out_is_found():
    """A boolean the text leaves out is a finding; one it prints is not, nor
    is a hidden one. A nullable boolean is tried with null too."""
    findings = Findings()
    boolean_findings(findings, [_flags(False)], {_Flags: ["get_flags"]})
    assert findings.keys() == {
        ("get_flags", "quiet", NOT_IN_TEXT),
        ("get_flags", "maybe", NOT_IN_TEXT),
    }
    assert findings.found["get_flags", "maybe", NOT_IN_TEXT] == [
        "sample _Flags: maybe False -> None leaves the text unchanged"
    ]
    # From true, both other values read "no", which the text tells from "yes".
    findings = Findings()
    boolean_findings(findings, [_flags(True)], {_Flags: ["get_flags"]})
    assert findings.keys() == {("get_flags", "quiet", NOT_IN_TEXT)}


def test_a_nested_boolean_is_checked_and_the_page_is_not():
    page = Page(
        offset=0, count=2, total=2, total_exact=True, next_offset=None, truncated=False
    )
    sample = _FlagList(items=[_flags(None), _flags(None)], page=page, notices=[])
    findings = Findings()
    boolean_findings(findings, [sample], {_FlagList: ["list_flags"]})
    assert findings.keys() == {
        ("list_flags", "items[].quiet", NOT_IN_TEXT),
        ("list_flags", "items[].maybe", NOT_IN_TEXT),
    }


class _UnsaidConnection(Connection):
    """test_connection's result, rendered without its Supported line."""


@render.register
def _(result: _UnsaidConnection) -> str:
    text = render(Connection.model_construct(**dict(result)))
    return re.sub(r"\*\*Supported\*\*: \w+\n", "", text)


def test_test_connection_must_say_whether_the_version_is_supported():
    """supported is derived from the version, which the text prints anyway:
    only boolean_findings sees a renderer that leaves it out, in each of its
    three states."""
    connections = [s for s in SAMPLES if type(s) is Connection]
    assert {s.supported for s in connections} == {True, False, None}
    tools = {Connection: ["test_connection"], _UnsaidConnection: ["test_connection"]}
    findings = Findings()
    boolean_findings(findings, connections, tools)
    assert findings.keys() == set()
    unsaid = [_UnsaidConnection(**dict(s)) for s in connections]
    boolean_findings(findings, unsaid, tools)
    assert findings.keys() == {("test_connection", "supported", NOT_IN_TEXT)}
    assert len(findings.found["test_connection", "supported", NOT_IN_TEXT]) == 2 * len(
        connections
    )


# --- the shared pieces state each fact of a page and of the notices ------------------------

PAGES = {
    "more to come": Page(
        offset=20, count=20, total=45, total_exact=True, next_offset=40, truncated=False
    ),
    "last page": Page(
        offset=40,
        count=5,
        total=45,
        total_exact=True,
        next_offset=None,
        truncated=False,
    ),
    "a lower bound": Page(
        offset=0, count=20, total=60, total_exact=False, next_offset=20, truncated=False
    ),
    "no total": Page(
        offset=20,
        count=20,
        total=None,
        total_exact=True,
        next_offset=40,
        truncated=False,
    ),
    "past the end": Page(
        offset=50,
        count=0,
        total=45,
        total_exact=True,
        next_offset=None,
        truncated=False,
    ),
    "cut at the safety limit": page_of_fetch_all(
        {"count": 6, "total": 9, "_embedded": {"elements": [{}] * 6}}
    ),
}


@pytest.mark.parametrize(
    ("name", "says", "never"),
    [
        (
            "more to come",
            ["Showing 21-40", "of 45 entries total", "`offset=40`"],
            ["at least"],
        ),
        ("last page", ["Showing 41-45", "of 45 entries total"], ["offset="]),
        (
            "a lower bound",
            ["Showing 1-20", "of at least 60 entries", "`offset=20`"],
            ["total"],
        ),
        ("no total", ["Showing 21-40", "`offset=40`"], [" of "]),
        (
            "past the end",
            ["offset 50 is past the end", "45 entries total"],
            ["Showing"],
        ),
        (
            "cut at the safety limit",
            ["Showing 1-6", "of 9 entries total"],
            ["offset=", "the whole list"],
        ),
    ],
)
def test_the_footer_states_where_the_page_is(name, says, never):
    """pagination_footer gives the page's place, the total (or its lower
    bound) and the next offset, and nothing it doesn't have."""
    footer = pagination_footer(PAGES[name], "entries")
    for part in says:
        assert part in footer, (name, footer)
    for part in never:
        assert part not in footer, (name, footer)


COMPLETE = Page(
    offset=0, count=3, total=3, total_exact=True, next_offset=None, truncated=False
)


def test_the_footer_says_a_list_is_complete():
    """A first page that holds the whole list says so, with its total
    (#368)."""
    assert pagination_footer(COMPLETE, "entries") == (
        "\n📄 **Pagination**: Showing 1-3 of 3 entries total: the whole list\n"
    )


ONE = {
    "complete": Page(
        offset=0, count=1, total=1, total_exact=True, next_offset=None, truncated=False
    ),
    "past the end": Page(
        offset=5, count=0, total=1, total_exact=True, next_offset=None, truncated=False
    ),
    "a lower bound": Page(
        offset=0, count=1, total=1, total_exact=False, next_offset=1, truncated=False
    ),
}


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("complete", "Showing 1-1 of 1 entry total: the whole list\n"),
        ("past the end", "offset 5 is past the end (1 entry total)\n"),
        (
            "a lower bound",
            "Showing 1-1 of at least 1 entry\n   Use `offset=1` to see the next page\n",
        ),
    ],
)
def test_the_footer_names_a_total_of_1_in_the_singular(name, expected):
    """The singular names a total of 1, in every footer line that gives it
    (#418)."""
    footer = pagination_footer(ONE[name], "entries", singular="entry")
    assert footer == f"\n📄 **Pagination**: {expected}"


def test_the_singular_changes_nothing_else():
    """The singular names only a total of 1; without it, a total of 1 takes
    the noun."""
    for name, page in (*PAGES.items(), ("complete", COMPLETE)):
        assert pagination_footer(page, "entries", singular="entry") == (
            pagination_footer(page, "entries")
        ), name
    assert "(1 entries total)" in pagination_footer(ONE["past the end"], "entries")


@pytest.mark.parametrize(
    "page",
    [
        # empty: the renderer says there is nothing
        Page(
            offset=0,
            count=0,
            total=0,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        # no total: whether it is complete isn't known
        Page(
            offset=0,
            count=3,
            total=None,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        # a lower bound: there may be more
        Page(
            offset=0,
            count=3,
            total=3,
            total_exact=False,
            next_offset=None,
            truncated=False,
        ),
    ],
    ids=["empty", "no total", "lower bound"],
)
def test_the_footer_claims_no_complete_list_it_cant_vouch_for(page):
    assert pagination_footer(page, "entries") == ""


def test_the_warning_states_the_cut():
    """truncation_warning says how many items of how many ("of at least N"
    for a total that is a lower bound), that the safety limit cut the list,
    and the hint; nothing for a list read whole."""
    cut = PAGES["cut at the safety limit"]
    assert cut.truncated and cut.total == 9 and cut.count == 6
    warning = truncation_warning(cut, "projects", "Narrow it with name_contains.")
    assert warning.startswith("⚠️ Showing 6 of 9 projects")
    assert "cut at the safety limit" in warning
    assert "Narrow it with name_contains." in warning
    lower = cut.model_copy(update={"total_exact": False})
    warning = truncation_warning(lower, "projects")
    assert warning.startswith("⚠️ Showing 6 of at least 9 projects"), warning
    assert "cut at the safety limit" in warning
    for name, page in PAGES.items():
        if not page.truncated:
            assert truncation_warning(page, "projects") == "", name


def test_the_notices_state_each_message():
    """notices_block prints every message on a line of its own; a notice's
    code and field are exempt (EXEMPT): the message says them in words."""
    notices = [
        Notice(
            code="scan_capped", field=None, message="Only the first 2000 were checked."
        ),
        Notice(code="deprecated", field="status", message="Use status_ids instead."),
    ]
    block = notices_block(notices)
    assert block == (
        "\n⚠️ Only the first 2000 were checked.\n\n⚠️ Use status_ids instead.\n"
    )
    assert notices_block([]) == ""
    assert ("*", "notices[].code", NOT_IN_TEXT) in EXEMPT
    assert ("*", "notices[].field", NOT_IN_TEXT) in EXEMPT


def test_every_list_model_has_a_sample_with_items():
    """(v) renders each list model's sample: the models are found, as the
    HIDDEN check finds fields, so a new list model can't be missed."""
    lists = [m for m in result_models() if "page" in m.model_fields]
    assert lists, "no list model found"
    for model in lists:
        assert any(type(s) is model and s.items for s in SAMPLES), model.__name__


def test_the_samples_hold_the_cases_the_recordings_hide():
    """ADR 0006, Recommendation: a notice, and a page cut as
    page_of_fetch_all cuts it. The create and update results no longer hold
    the summary the call gave or whether it changed it (#395): their text
    prints the published summary, so no sample can hide an echoed one."""
    from openproject_mcp.results.news import CreatedNews, NewsList, UpdatedNews

    assert any(isinstance(s, NewsList) and s.notices for s in SAMPLES)
    assert any(
        isinstance(s, Page)
        and s.truncated
        and s.total > s.count
        and s.next_offset is None
        for s in SAMPLES
    )
    assert "summary_given" not in CreatedNews.model_fields
    assert "summary_changed" not in UpdatedNews.model_fields
    assert any(isinstance(s, CreatedNews) and s.summary for s in SAMPLES)
    assert any(isinstance(s, UpdatedNews) and s.summary for s in SAMPLES)


# --- descriptions, instructions and the skill are form-neutral (Q9) --------------------------


async def _description_findings() -> dict[tuple[str, str], str]:
    tools = await mcp.list_tools()
    parameters = {p for t in tools for p in (t.parameters.get("properties") or {})}
    fields = published_fields(t.output_schema for t in tools)
    return description_findings(description_texts(tools), fields, parameters)


async def test_descriptions_point_at_neither_form_alone():
    """No tool or parameter description, server instruction or skill file
    points at a part of one form only: a JSON field path, a result field
    name, or "footer", "structuredContent", "JSON" (ADR 0006, Q9). A tool
    returning str (none since #277) has one form: DESCRIPTIONS_ALLOWED lets
    its text pass while it is in PENDING."""
    found = await _description_findings()
    unlisted = {k: v for k, v in found.items() if k not in DESCRIPTIONS_ALLOWED}
    assert unlisted == {}, "make these form-neutral (ADR 0006, Q9)"
    stale = sorted(set(DESCRIPTIONS_ALLOWED) - set(found))
    assert stale == [], "no longer found: remove from DESCRIPTIONS_ALLOWED"


def test_every_allowed_description_says_why():
    for key, allowed in DESCRIPTIONS_ALLOWED.items():
        assert allowed.kind in ALLOWED_KINDS, key
        assert len(allowed.reason) > 20, key
        if allowed.kind == "pending":
            assert allowed.tool in PENDING, (
                f"{key}: {allowed.tool!r} returns a result model now: make the "
                "text form-neutral (ADR 0006, Q9)"
            )
        if allowed.kind == "issue":
            assert re.fullmatch(r"#\d+", allowed.issue), key


def test_the_description_scan_finds_what_points_at_one_form():
    texts = [
        ("t", "Pass the result's page.next_offset as offset."),
        ("t p", "The footer gives the next offset; see total_exact."),
        ("u", "Read the JSON or the structuredContent."),
        (
            "v",
            "e.g. project.name is fine prose? no: it is a path. offset and id are prose.",
        ),
        ("w", "Sort by created_at (a value), json files, footers."),
    ]
    fields = {
        "page",
        "next_offset",
        "total_exact",
        "project",
        "name",
        "offset",
        "id",
        "created_at",
    }
    found = description_findings(texts, fields, parameters={"offset", "created_at"})
    assert set(found) == {
        ("t", "page.next_offset"),
        ("t", "next_offset"),
        ("t p", "footer"),
        ("t p", "total_exact"),
        ("u", "JSON"),
        ("u", "structuredContent"),
        ("v", "project.name"),
    }
