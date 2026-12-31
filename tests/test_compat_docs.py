"""docs/compatibility.md and the per-tool OpenProject minimum versions (#68).

The minimums are derived from the code (openproject_mcp/utils/compat_docs.py). These tests
keep the page current, check that the analysis sees every tool and only real
endpoints, and guard the compatibility rule: a tool may only use endpoints that
every supported version from its minimum on offers. New API work that needs a
newer OpenProject must declare it in compat.FEATURES (and the tool name it
with ``@AREA.tool(requires=...)``).
"""

import ast
import asyncio

import pytest

import openproject_mcp.server as server
from openproject_mcp import compat
from openproject_mcp.utils import compat_docs as cd


@pytest.fixture(scope="module")
def tools():
    return {t.name: t for t in cd.tool_versions()}


def test_committed_compatibility_page_is_current():
    assert cd.OUTPUT.read_text(encoding="utf-8") == cd.render(), (
        "docs/compatibility.md is out of date: run "
        "`uv run python -m openproject_mcp.utils.compat_docs` and commit the result"
    )


def test_every_registered_tool_is_analysed(tools):
    assert set(tools) == {t.name for t in asyncio.run(server.mcp.list_tools())}


def test_every_tool_uses_an_endpoint(tools):
    assert [name for name, t in tools.items() if not t.endpoints] == []


def test_every_endpoint_is_a_real_api_endpoint(tools):
    """Each extracted endpoint is in the newest recorded spec, or proven by a
    recording; otherwise the analysis misread something (or the API changed)."""
    specs = cd.recorded_specs()
    newest = max(specs)
    unknown = sorted(
        {
            e
            for t in tools.values()
            for e in t.endpoints
            if e and not cd.offered(e, specs[newest][1], newest)
        }
    )
    assert unknown == []


def test_tools_work_on_every_supported_version_from_their_minimum(tools):
    """The guard: no tool uses an endpoint a supported version lacks."""
    assert {name: t.missing for name, t in tools.items() if t.missing} == {}


def test_recordings_cover_the_supported_range():
    assert sorted(cd.recorded_specs()) == list(
        range(compat.OLDEST_SUPPORTED_MAJOR, compat.NEWEST_TESTED_MAJOR + 1)
    )


def test_requires_names_the_feature_a_tool_needs():
    def first(source: str) -> ast.AST:
        return ast.parse(source).body[0]

    gated = first(
        '@AREA.tool(annotations=None, requires="sprints")\n'
        "async def t(client=CLIENT): ..."
    )
    plain = first("@AREA.tool(annotations=None)\nasync def t(): ...")
    assert cd._required_feature(gated) == "sprints"
    assert cd._required_feature(plain) is None
    assert cd._required_feature(first("async def helper(): ...")) is None
    # A body that calls compat.require itself still counts.
    body = first('async def t(client):\n    await compat.require(client, "sprints")')
    _, features, _ = cd._direct_uses(body, {})
    assert features == {"sprints"}


def test_version_gated_tools_get_the_feature_minimum(tools):
    sprints = {n for n, t in tools.items() if t.module == "sprints"}
    assert sprints, "the sprint tools are analysed"
    assert {tools[n].minimum for n in sprints} == {compat.FEATURES["sprints"][0]}
    outcome = tools["add_meeting_outcome"]
    assert outcome.minimum == compat.FEATURES["meeting_outcomes"][0]
    writes = {n for n, t in tools.items() if t.module == "meetings"} - {
        "list_meetings",
        "get_meeting",
        outcome.name,
    }
    assert writes, "the tools that write meetings are analysed"
    assert {tools[n].minimum for n in writes} == {compat.FEATURES["meeting_writes"][0]}
    assert all(
        t.minimum == (compat.OLDEST_SUPPORTED_MAJOR, 0)
        for n, t in tools.items()
        if n not in sprints | writes | {outcome.name}
    )


# --- the static analysis -----------------------------------------------------


def _expr(source):
    return ast.parse(source, mode="eval").body


@pytest.mark.parametrize(
    "source,endpoint",
    [
        ('"/statuses"', "/statuses"),
        ('f"/work_packages/{wp_id}/activities"', "/work_packages/{}/activities"),
        (
            'f"/projects/{quote(str(p))}/work_packages/form"',
            "/projects/{}/work_packages/form",
        ),
        ('"/work_packages?"', "/work_packages"),
        (
            'f"{self.base_url}/api/v3/attachments/{a}/content"',
            "/attachments/{}/content",
        ),
        ('f"/api/v3/projects/{p}"', None),  # a link href in a payload, not a request
        ('f"{self.base_url}/api/v3{endpoint}"', None),  # the transport's URL builder
        ('"?filters=x"', None),
        ('f"?of={child}"', None),
        ('"application/json"', None),
    ],
)
def test_endpoint_extraction(source, endpoint):
    assert cd._endpoint(cd._template(_expr(source))) == endpoint


@pytest.mark.parametrize(
    "endpoint,spec_path,match",
    [
        ("/work_packages/{}", "/work_packages/{id}", True),
        ("/projects/{}/work_packages/form", "/projects/{id}/work_packages/form", True),
        ("/projects/{}", "/projects/{id}/sprints", False),
        ("/sprints", "/projects/{id}/sprints", False),
        ("/users/me", "/users/{id}", True),  # a literal segment fits a parameter
    ],
)
def test_endpoint_matches_spec_path(endpoint, spec_path, match):
    assert cd._matches(endpoint, spec_path) is match


def test_an_endpoint_missing_from_an_older_version_is_caught():
    old, new = (
        {"/projects", "/projects/{id}"},
        {"/projects", "/projects/{id}", "/sprints"},
    )
    assert cd.offered("/sprints", new) and not cd.offered("/sprints", old)


def test_unlisted_endpoints_need_a_recording():
    """The content endpoint isn't in the spec; only a recorded download counts."""
    assert cd.offered("/attachments/{}/content", set(), major=None) is False
    assert cd.offered("/spec.json", set()) is True


def test_an_endpoint_requested_only_where_linked_is_needed_from_its_version_on():
    """A meeting's agenda (#661): get_meeting works without it before 17.4."""
    agenda = "/meetings/{}/agenda_items"
    assert cd.available(agenda, set(), major=16)
    assert not cd.available(agenda, set(), major=17)
    assert cd.available(agenda, {"/meetings/{id}/agenda_items"}, major=17)
    row = next(line for line in cd.render().splitlines() if "| `get_meeting` " in line)
    assert "| all (15+) |" in row and "agenda_items` (17.4+)" in row


# --- version gates stay in the declaration (#549) -----------------------------

# What Area.tool(requires=...) calls for a gated tool (registry.py): it refuses
# the call before the body runs, and explains a 404 on a server whose version it
# can't tell. A body that calls them itself loses both. The parameter-level gates
# (require_internal_comments, require_semantic_ids) are meant for bodies.
WRAPPER_GATES = {"require", "explain_unavailable"}

# (tool, function) -> why that function may call a wrapper gate itself.
GATE_CALLS_ALLOWED: dict[tuple[str, str], str] = {}


def _gate_calls(fn):
    return [
        f"compat.{node.func.attr} on line {node.lineno}"
        for node in ast.walk(fn)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "compat"
        and node.func.attr in WRAPPER_GATES
    ]


def _gate_calls_in_tools():
    """(tool, function) -> its gate calls, in each tool's body and the helpers of
    its module it calls, transitively (compat_docs' call graph)."""
    return {
        (tool, name): calls
        for tool, code in cd.tool_code().items()
        for name, fn in code.functions.items()
        if (calls := _gate_calls(fn))
    }


def test_no_tool_calls_the_wrappers_version_gates_itself():
    found = {
        key: calls
        for key, calls in _gate_calls_in_tools().items()
        if key not in GATE_CALLS_ALLOWED
    }
    assert found == {}, (
        "name the feature in the decorator instead, "
        '@AREA.tool(..., requires="<feature>"), or add the call to '
        "GATE_CALLS_ALLOWED with the reason"
    )


def test_every_allowed_gate_call_is_still_made():
    assert set(GATE_CALLS_ALLOWED) <= set(_gate_calls_in_tools())


def _hiding(tree):
    """What in a tool module could reach a gate without the scan seeing it.

    A tool module imports compat only as ``from openproject_mcp import
    compat``, uses the name only as ``compat.<attribute>``, and a gate only
    as the function of a call. That catches the accidents: a gate imported
    by name, compat renamed or imported as a dotted module, a gate or compat
    itself put in a variable, passed on, or read with getattr. It is no
    defence against code written to hide a call (exec, importlib, a helper
    in another module); the review is.
    """
    parents = {
        child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)
    }
    hiding = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            hiding += [
                f"line {node.lineno}: import {alias.name}"
                for alias in node.names
                if alias.name.endswith("compat")
            ]
        elif isinstance(node, ast.ImportFrom):
            from_compat = (node.module or "").endswith("compat")
            hiding += [
                f"line {node.lineno}: from {node.module} import {alias.name}"
                for alias in node.names
                if from_compat or (alias.name == "compat" and alias.asname)
            ]
        elif isinstance(node, ast.Name) and node.id == "compat":
            parent = parents.get(node)
            if not (isinstance(parent, ast.Attribute) and parent.value is node):
                hiding.append(f"line {node.lineno}: compat used as a value")
            elif parent.attr in WRAPPER_GATES:
                call = parents.get(parent)
                if not (isinstance(call, ast.Call) and call.func is parent):
                    hiding.append(
                        f"line {node.lineno}: compat.{parent.attr} not called"
                    )
    return hiding


def test_the_tool_modules_reach_the_gates_only_through_compat():
    """The scan sees ``compat.<gate>(...)`` calls; see _hiding for what else
    would hide one from it."""
    hiding = {}
    for module in cd.compat_order_modules():
        tree = ast.parse((cd.TOOLS_DIR / f"{module}.py").read_text(encoding="utf-8"))
        if found := _hiding(tree):
            hiding[module] = found
    assert hiding == {}


@pytest.mark.parametrize(
    "source",
    [
        "from openproject_mcp.compat import require",
        "from openproject_mcp import compat as c",
        "import openproject_mcp.compat as c",
        "import openproject_mcp.compat\nopenproject_mcp.compat.require(client, 'x')",
        "require = compat.require",
        "def f():\n    gate = compat.explain_unavailable",
        "def f():\n    return getattr(compat, 'require')",
        "c = compat",
        "def f():\n    helper(compat)",
    ],
    ids=[
        "gate-by-name",
        "compat-renamed",
        "module-renamed",
        "dotted-module",
        "gate-aliased",
        "gate-referenced",
        "getattr",
        "compat-aliased",
        "compat-passed-on",
    ],
)
def test_what_would_hide_a_gate_from_the_scan_is_caught(source):
    assert _hiding(ast.parse(source))


@pytest.mark.parametrize(
    "source",
    [
        "from openproject_mcp import compat",
        "async def f(client):\n    await compat.require_semantic_ids(client)",
        "async def f(client):\n    return await compat.project_scope(client)",
    ],
)
def test_the_usual_ways_of_using_compat_pass(source):
    assert _hiding(ast.parse(source)) == []


GATED_MODULE = """
@AREA.tool(annotations=READ_ONLY)
async def get_thing(client=CLIENT):
    return await _load(client)


async def _load(client):
    await compat.require(client, "sprints")
    return await _fetch(client)


async def _fetch(client):
    try:
        return await client.get_thing()
    except Exception as exc:
        return await compat.explain_unavailable(client, "sprints", exc)


async def _unused(client):
    await compat.require(client, "sprints")
"""


def test_the_scan_follows_a_tool_into_its_modules_helpers(monkeypatch, tmp_path):
    (tmp_path / "things.py").write_text(GATED_MODULE, encoding="utf-8")
    monkeypatch.setattr(cd, "TOOLS_DIR", tmp_path)
    monkeypatch.setattr(cd, "compat_order_modules", lambda: ["things"])
    assert _gate_calls_in_tools() == {
        ("get_thing", "_load"): ["compat.require on line 8"],
        ("get_thing", "_fetch"): ["compat.explain_unavailable on line 16"],
    }
