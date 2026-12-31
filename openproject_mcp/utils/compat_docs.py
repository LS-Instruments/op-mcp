"""Generate the OpenProject version table (docs/compatibility.md) from the code (#68).

Each tool's minimum OpenProject version is derived, not hand-kept:

1. Static analysis of openproject_mcp/tools/*.py finds the client methods each tool calls
   (directly, through helper functions in its module, or through compat).
2. Static analysis of openproject_mcp/api/*.py finds the API endpoints each client method
   requests (paths passed to _request / _read_form / _get_all_pages /
   _patch_with_lock, and the base-URL paths given to _send).
3. The OpenAPI specs recorded from each supported major
   (tests/contract/fixtures/<major>/api_spec_paths.json) say which of those
   endpoints each version offers. A feature a tool requires
   (``@AREA.tool(requires="sprints")``) adds its finer minimum (sprints: 17.3).

tests/test_compat_docs.py checks that the committed page is current and that
every endpoint a tool uses exists in every supported version from the tool's
minimum on, so new API work must declare a newer minimum in compat.FEATURES.

    uv run python -m openproject_mcp.utils.compat_docs           # rewrite docs/compatibility.md
    uv run python -m openproject_mcp.utils.compat_docs --check   # exit 1 if it is out of date
"""

import ast
import inspect
import json
import sys
import typing
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from pydantic.functional_validators import BeforeValidator

from openproject_mcp import compat, params

ROOT = Path(__file__).resolve().parent.parent.parent
OUTPUT = ROOT / "docs" / "compatibility.md"
TOOLS_DIR = ROOT / "openproject_mcp" / "tools"
API_DIR = ROOT / "openproject_mcp" / "api"
FIXTURES = ROOT / "tests" / "contract" / "fixtures"

# Endpoints every supported server has but the spec doesn't list: the spec
# itself (it is how capabilities are detected).
ALWAYS_AVAILABLE = {"/spec.json"}

# Endpoints the spec doesn't list, offered only where a recording proves they
# work: endpoint -> the fixture (per major) that must show a successful call,
# and a key of its body with the value that proves it.
RECORDED_EVIDENCE = {
    "/attachments/{}/content": ("attachment_content", "matchesUpload", True),
    # A project copy's background job (#61, #571).
    "/job_statuses/{}": ("job_status_ended", "_type", "JobStatus"),
    # The specs of 15 and 16 leave the list of meetings out (#661).
    "/meetings": ("meetings_collection", "_type", "Collection"),
}

# Endpoints requested only where the server links them, for a part of the
# answer: endpoint -> the first version that has it. A tool works on an older
# server too, and says there what that version doesn't give.
LINKED_ONLY = {
    f"/meetings/{{}}/{part}": compat.MEETING_AGENDAS
    for part in ("agenda_items", "sections")
}

# Endpoints a client method requests instead of another where the server
# offers them: newer form -> the one used where it doesn't (compat picks;
# compat.project_scope for the workspace endpoints of OpenProject 17+, #270).
# A tool needs one of the two on each version.
ALTERNATIVES = {
    f"/workspaces/{{}}/{rest}": f"/projects/{{}}/{rest}"
    for rest in (
        "work_packages",
        "work_packages/form",
        "types",
        "versions",
        "categories",
    )
}

# compat helpers -> the client methods they call.
COMPAT_CALLS = {
    "project_scope": {"get_api_spec"},
    "get_time_entries_for_work_package": {"get_time_entries"},
    "server_version": {"test_connection"},
    "api_paths": {"get_api_spec"},
    "has_endpoint": {"get_api_spec"},
    "require": {"test_connection", "get_api_spec"},
    "explain_unavailable": {"test_connection"},
    "require_internal_comments": {"test_connection", "get_api_spec"},
    "get_meetings": {"get_meetings"},
    "server_name": {"test_connection"},
    "replaces_participants": {"get_meeting_sections", "test_connection"},
    "sends_invitations": {"test_connection"},
    "create_meeting_section": {"create_meeting_section"},
    "delete_meeting_section": {"delete_meeting_section"},
    "create_meeting_agenda_item": {"create_meeting_agenda_item"},
    "update_meeting_agenda_item": {"update_meeting_agenda_item"},
    "delete_meeting_agenda_item": {"delete_meeting_agenda_item"},
}

# What Area.tool(requires=...) calls before and after the tool's body
# (registry.py): compat.require and compat.explain_unavailable.
REQUIRES_CALLS = COMPAT_CALLS["require"] | COMPAT_CALLS["explain_unavailable"]

# Service modules (as the tools import them) -> their functions -> the client
# methods those call. work_package_refs reads the work package for a
# project-based ID, after the version and spec checks of compat (#283).
_WORK_PACKAGE_REF_CALLS = {"get_work_package", "test_connection", "get_api_spec"}
SERVICE_CALLS = {
    "work_package_refs": {
        name: _WORK_PACKAGE_REF_CALLS
        for name in ("lookup", "resolve", "resolve_optional", "fetch")
    },
    # The activities' users are read by ID for their names (#355).
    "user_queries": {"names": {"get_user"}},
    # Why a file's state is unknown, its address, and the count that explains
    # a list that failed (#707).
    "file_link_queries": {
        "storages_in_doubt": {"get_storage"},
        "addresses": {"get_file_link_address"},
        "why_no_list": {"count_file_links"},
    },
    # The saved queries' kinds, and what one finds (#54).
    "query_services": {"view_types": {"list_views"}, "run": {"run_query"}},
}

_INTERNAL_COMMENTS = ".".join(map(str, compat.INTERNAL_COMMENTS))
_MEETING_AGENDAS = ".".join(map(str, compat.MEETING_AGENDAS))
_MEETING_OUTCOMES = ".".join(map(str, compat.MEETING_OUTCOMES))

# Behaviour that differs between supported versions or instances, per tool.
NOTES = {
    "test_connection": "The OpenProject version is shown only to admin API keys.",
    "add_work_package_comment": (
        f"`internal=true` needs OpenProject {_INTERNAL_COMMENTS}+: older "
        "versions would post the comment publicly, so it fails as unavailable "
        "there when op-mcp can read the server's version (admin keys) or API "
        "spec; otherwise the comment is posted and the answer warns that it "
        "is public. From then on OpenProject refuses it without its "
        "Enterprise plan or the permission to add internal comments in the "
        "project, and from 17.1 on where the project has internal comments "
        "switched off."
    ),
    "list_work_package_file_links": (
        "OpenProject offers OneDrive and SharePoint storages with its "
        "Enterprise edition only, and SharePoint as a kind of its own from 16 "
        "on. The redirect of `/file_links/{id}/open` is read, never followed: "
        "nothing is sent to the storage."
    ),
    "list_time_entries": (
        "The work package filter differs (OpenProject 15 vs. 16+); "
        "openproject_mcp/compat.py picks the right one."
    ),
    "update_work_package": (
        "`percentage_done` is read-only in status-based progress mode; it is "
        "then skipped (see the README). When a move hides custom fields, or "
        "a type change removes them, it reads the schema the work package had "
        "(`/api/v3/work_packages/schemas/{id}`, from its `schema` link) for "
        "their names. A required custom field left empty is refused (422) "
        "only on 15, on any update, a move or a type change included: 15 "
        "checks every custom field, 16–18 only the values the call sets."
    ),
    "get_work_package_allowed_values": (
        "Also follows the allowed-values links in the form (e.g. "
        "`available_assignees`); the server only links what it offers. To "
        "preview a move, it reads the proposed project's "
        "`available_assignees` (under `/workspaces` on 17+), since the form "
        "links the current project's."
    ),
    "list_custom_fields": (
        "Also follows the allowed-values links in the form, as "
        "`get_work_package_allowed_values` does (`/api/v3/principals` for a "
        "user field, `/api/v3/custom_fields/{id}/items` for a hierarchy). On "
        "18 the fields follow the form variant the project uses for the type. "
        "The allowed values need the permission to create work packages in "
        "the project."
    ),
    "download_attachment": (
        "Follows a redirect to external storage when the server sends one."
    ),
    "list_notifications": (
        "Before 17.9, OpenProject filters by the reason `dateAlert` only with "
        "its Enterprise plan; it knows the reason `reminder` from 15.2 on. "
        "Before 17.0, OpenProject can write two notifications for one new work "
        "package: both are listed, and marking one leaves the other."
    ),
    "copy_project": (
        "Waits up to 60 s for OpenProject's copy job. The parts it can copy "
        "depend on the version: `phases` from 16, `sprints` and "
        "`backlog_buckets` from 17."
    ),
    "list_meetings": (
        f"A meeting's state and series need OpenProject {_MEETING_AGENDAS}+; "
        "older versions list the rest. The time filter differs (up to 17.5 "
        "vs. 17.6+); openproject_mcp/compat.py picks the right one."
    ),
    "get_meeting": (
        "The agenda, state, participants and series need OpenProject "
        f"{_MEETING_AGENDAS}+, the outcomes {_MEETING_OUTCOMES}+. An older "
        "version gives the rest, and the answer says which parts are missing. "
        "17.4 and 17.5 don't give a series' backlog with its meetings."
    ),
    "update_meeting": (
        "17.4 and 17.5 only add participants through the API: taking someone "
        "off is refused there, before anything is changed. Before 17.8, "
        "OpenProject sends no invitations for a meeting changed through its "
        "API, only e-mails about a new title, time or place: the answer says so."
    ),
    "delete_meeting": (
        "Before 17.6 the answer can't say how many outcomes went with the meeting."
    ),
    "run_query": (
        "For a query in an order set by hand, OpenProject answers with its "
        "first work packages (250 by default, its setting "
        "`forced_single_page_size`), whatever page is asked for; op-mcp pages "
        "those, and says when there are more."
    ),
    "list_sprints": "Needs the Backlogs module in the project.",
    "get_sprint": "Needs the Backlogs module in the project.",
    "list_sprint_work_packages": "Needs the Backlogs module in the project.",
    "list_backlog_work_packages": "Needs the Backlogs module in the project.",
}

# Not covered on purpose: API v3 doesn't offer them. The single source for
# docs/compatibility.md "Not covered"; CONTRIBUTING.md says when to add a row.
NOT_COVERED = [
    (
        "Wiki page content",
        "API v3 exposes wiki pages' metadata only, not their content.",
    ),
    (
        "A version's wiki page",
        "API v3 has no field or link for it (15–18); set it with the "
        '"Wiki page" field on the version\'s edit page in OpenProject.',
    ),
    (
        "Creating a category",
        "API v3 only reads a project's categories (`list_categories`). In the "
        "web interface: Project settings → Work packages → tab Categories → "
        "+ Category → Name (and Assignee) → Create.",
    ),
    (
        "Renaming a category",
        "API v3 only reads categories. In the web interface: Project settings "
        "→ Work packages → tab Categories → the category's edit icon → Name → "
        "Save.",
    ),
    (
        "Deleting a category",
        "API v3 only reads categories. In the web interface: Project settings "
        "→ Work packages → tab Categories → the category's delete icon.",
    ),
    (
        "Enabling a project module",
        "API v3 has no field or endpoint for a project's modules (15–18). In "
        "the web interface: Project settings → Modules; the wiki, from "
        "OpenProject 17 on: Project settings → Project wiki.",
    ),
    (
        "Creating or editing a budget",
        "API v3 only reads budgets (`list_budgets`). In the web interface: the "
        "project's Budgets → + Budget, or a budget → Update.",
    ),
    (
        "A budget's planned amount",
        "API v3 gives a budget's subject only; `list_budgets` adds what was "
        "spent. In the web interface: the project's Budgets → the budget.",
    ),
    (
        "Linking a project to a file storage",
        "API v3 only reads a project's storages (`list_project_storages`). In "
        "the web interface: Project settings → Files → tab External file "
        "storages → + Storage, once an administrator has set up the storage.",
    ),
]


# --- static analysis -------------------------------------------------------------


def _template(node: ast.AST) -> str | None:
    """A string or f-string as a path template ("{}" for each placeholder)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        parts = []
        for value in node.values:
            if isinstance(value, ast.Constant):
                parts.append(str(value.value))
            elif (
                isinstance(value, ast.FormattedValue)
                and isinstance(value.value, ast.Attribute)
                and value.value.attr == "base_url"
            ):
                parts.append("<base>")
            else:
                parts.append("{}")
        return "".join(parts)
    return None


def _endpoint(text: str) -> str | None:
    """The API path a string names, if it names a request path.

    "/projects/{}/work_packages?..." -> "/projects/{}/work_packages";
    "<base>/api/v3/attachments/{}/content" -> "/attachments/{}/content".
    "/api/v3/..." strings are link hrefs in payloads, not requests.
    """
    if text.startswith("<base>/api/v3"):
        text = text[len("<base>/api/v3") :]
    elif not text.startswith("/") or text.startswith("/api/v3"):
        return None
    path = text.split("?", 1)[0].rstrip("/")
    # "<base>/api/v3{endpoint}" is the transport's generic URL builder, not an
    # endpoint: a path must start with a fixed segment.
    if not path or path.startswith("{"):
        return None
    return path


@dataclass
class _Method:
    endpoints: set[str] = field(default_factory=set)
    calls: set[str] = field(default_factory=set)


def _gateway_methods() -> dict[str, _Method]:
    """Client method name -> the endpoints it requests and methods it calls."""
    methods: dict[str, _Method] = {}
    for path in sorted(API_DIR.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for cls in (n for n in tree.body if isinstance(n, ast.ClassDef)):
            for fn in cls.body:
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                method = methods.setdefault(fn.name, _Method())
                # The literal parts of an f-string are Constants too; only the
                # whole f-string is a path.
                inside_fstrings = {
                    id(part)
                    for node in ast.walk(fn)
                    if isinstance(node, ast.JoinedStr)
                    for part in node.values
                }
                for node in ast.walk(fn):
                    if id(node) in inside_fstrings:
                        continue
                    if (
                        isinstance(node, ast.Call)
                        and isinstance(node.func, ast.Attribute)
                        and isinstance(node.func.value, ast.Name)
                        and node.func.value.id == "self"
                    ):
                        method.calls.add(node.func.attr)
                        # self._request("GET", "") is the API root
                        if (
                            node.func.attr == "_request"
                            and len(node.args) > 1
                            and isinstance(node.args[1], ast.Constant)
                            and node.args[1].value == ""
                        ):
                            method.endpoints.add("")
                    text = _template(node)
                    if text is not None:
                        endpoint = _endpoint(text)
                        if endpoint:
                            method.endpoints.add(endpoint)
    return methods


def _resolve(name: str, methods: dict[str, _Method], seen: set[str]) -> set[str]:
    if name in seen or name not in methods:
        return set()
    seen.add(name)
    found = set(methods[name].endpoints)
    for called in methods[name].calls:
        found |= _resolve(called, methods, seen)
    return found


def client_endpoints() -> dict[str, set[str]]:
    """Public client method -> every endpoint it requests (transitively)."""
    methods = _gateway_methods()
    return {
        name: _resolve(name, methods, set())
        for name in methods
        if not name.startswith("_")
    }


@dataclass
class ToolUse:
    module: str
    client_methods: set[str] = field(default_factory=set)
    features: set[str] = field(default_factory=set)


def _tool_decorator(fn: ast.AST) -> ast.expr | None:
    """The @AREA.tool(...) (or any other ``.tool``) decorator of ``fn``, if any."""
    for decorator in getattr(fn, "decorator_list", []):
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        if isinstance(target, ast.Attribute) and target.attr == "tool":
            return decorator  # type: ignore[no-any-return]
    return None


def _is_mcp_tool(fn: ast.AST) -> bool:
    """Decorated with @AREA.tool(...) (or any other ``.tool`` decorator)."""
    return _tool_decorator(fn) is not None


def _required_feature(fn: ast.AST) -> str | None:
    """The compat feature the tool's decorator names with ``requires=``."""
    decorator = _tool_decorator(fn)
    if isinstance(decorator, ast.Call):
        for keyword in decorator.keywords:
            if keyword.arg == "requires" and isinstance(keyword.value, ast.Constant):
                return str(keyword.value.value)
    return None


def _direct_uses(
    fn: ast.AST, functions: dict[str, ast.AST]
) -> tuple[set[str], set[str], set[str]]:
    """(client methods, compat features, module helpers) one function calls."""
    client: set[str] = set()
    features: set[str] = set()
    helpers: set[str] = set()
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
            if f.value.id == "client":
                client.add(f.attr)
            elif f.value.id in SERVICE_CALLS:
                client |= SERVICE_CALLS[f.value.id].get(f.attr, set())
            elif f.value.id == "compat":
                client |= COMPAT_CALLS.get(f.attr, set())
                if (
                    f.attr == "require"
                    and len(node.args) > 1
                    and isinstance(node.args[1], ast.Constant)
                ):
                    features.add(str(node.args[1].value))
        elif isinstance(f, ast.Name) and f.id in functions:
            helpers.add(f.id)
    return client, features, helpers


@dataclass
class ToolCode:
    module: str
    # The tool's function, then the module's functions it calls, transitively.
    functions: dict[str, ast.AST]


def tool_code() -> dict[str, ToolCode]:
    """Tool name -> its body and the same-module helpers it reaches."""
    code: dict[str, ToolCode] = {}
    for module in compat_order_modules():
        tree = ast.parse((TOOLS_DIR / f"{module}.py").read_text(encoding="utf-8"))
        functions: dict[str, ast.AST] = {
            fn.name: fn
            for fn in tree.body
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        for name, fn in functions.items():
            if not _is_mcp_tool(fn):
                continue
            reached: dict[str, ast.AST] = {}
            todo = [name]
            while todo:
                current = todo.pop()
                if current in reached:
                    continue
                reached[current] = functions[current]
                todo.extend(_direct_uses(functions[current], functions)[2])
            code[name] = ToolCode(module, reached)
    return code


def tool_uses() -> dict[str, ToolUse]:
    """Tool name -> the client methods and compat features it uses."""
    uses: dict[str, ToolUse] = {}
    for name, code in tool_code().items():
        use = ToolUse(code.module)
        if (feature := _required_feature(code.functions[name])) is not None:
            use.features.add(feature)
            use.client_methods |= REQUIRES_CALLS
        for fn in code.functions.values():
            client, features, _ = _direct_uses(fn, code.functions)
            use.client_methods |= client
            use.features |= features
        uses[name] = use
    return uses


def compat_order_modules() -> list[str]:
    """Tool modules in the order clients list their tools (openproject_mcp.tools.AREAS)."""
    from openproject_mcp.tools import AREAS

    return [area.name for area in AREAS]


def _takes_work_package_ref(annotation: object) -> bool:
    """Whether a parameter's annotation is params.WorkPackageRef (or the
    optional one): its metadata holds their validator."""
    for meta in getattr(annotation, "__metadata__", ()):
        if (
            isinstance(meta, BeforeValidator)
            and meta.func is params.as_work_package_ref
        ):
            return True
    return any(_takes_work_package_ref(arg) for arg in typing.get_args(annotation))


def work_package_ref_parameters() -> list[tuple[str, str]]:
    """(tool, parameter) for every parameter that takes a project-based work
    package ID such as "PROJ-42", in docs order (#283)."""
    from openproject_mcp.tools import AREAS

    found = []
    for area in AREAS:
        for tool in area.tools:
            fn = inspect.unwrap(tool)
            hints = typing.get_type_hints(fn, include_extras=True)
            found += [
                (fn.__name__, name)
                for name in inspect.signature(fn).parameters
                if _takes_work_package_ref(hints.get(name))
            ]
    return sorted(found)


# --- versions -------------------------------------------------------------------


def recorded_specs() -> dict[int, tuple[str, set[str]]]:
    """Major -> (recorded version, API paths without /api/v3) from the fixtures."""
    specs = {}
    for directory in sorted(FIXTURES.iterdir()):
        spec_file = directory / "api_spec_paths.json"
        if not spec_file.exists():
            continue
        recorded = json.loads(spec_file.read_text(encoding="utf-8"))
        paths = {p[len("/api/v3") :] for p in recorded["body"]["paths"]}
        specs[int(directory.name)] = (recorded["coreVersion"], paths)
    return specs


def _matches(endpoint: str, spec_path: str) -> bool:
    ours, theirs = endpoint.strip("/").split("/"), spec_path.strip("/").split("/")
    return len(ours) == len(theirs) and all(
        a == b or a == "{}" or (b.startswith("{") and b.endswith("}"))
        for a, b in zip(ours, theirs, strict=True)
    )


def _recorded_ok(major: int, evidence: tuple[str, str, object]) -> bool:
    fixture, key, value = evidence
    path = FIXTURES / str(major) / f"{fixture}.json"
    if not path.exists():
        return False
    recorded = json.loads(path.read_text(encoding="utf-8"))
    return bool(recorded["status"] == 200 and recorded["body"].get(key) == value)


def offered(endpoint: str, paths: Iterable[str], major: int | None = None) -> bool:
    """Whether a server whose spec lists ``paths`` offers ``endpoint``.

    An endpoint the spec doesn't list counts only with a successful recording
    for that major (RECORDED_EVIDENCE), or if it's in ALWAYS_AVAILABLE.
    """
    if endpoint in ALWAYS_AVAILABLE:
        return True
    if endpoint in RECORDED_EVIDENCE and major is not None:
        return _recorded_ok(major, RECORDED_EVIDENCE[endpoint])
    return any(_matches(endpoint, p) for p in paths)


def available(endpoint: str, paths: Iterable[str], major: int | None = None) -> bool:
    """Whether a tool requesting ``endpoint`` works on such a server: it is
    offered, or its older alternative is (ALTERNATIVES), or the server is older
    than an endpoint the tool does without there (LINKED_ONLY)."""
    paths = set(paths)
    if major is not None and major < LINKED_ONLY.get(endpoint, (0, 0))[0]:
        return True
    return offered(endpoint, paths, major) or (
        endpoint in ALTERNATIVES and offered(ALTERNATIVES[endpoint], paths, major)
    )


@dataclass
class ToolVersion:
    name: str
    module: str
    endpoints: list[str]
    minimum: tuple[int, int]  # (major, minor); (OLDEST, 0) = every supported version
    missing: dict[int, list[str]]  # majors >= minimum that lack an endpoint


def tool_versions() -> list[ToolVersion]:
    endpoints_of = client_endpoints()
    specs = recorded_specs()
    result = []
    for name, use in tool_uses().items():
        endpoints = sorted(
            {e for m in use.client_methods for e in endpoints_of.get(m, set())}
        )
        minimum = max(
            [(compat.OLDEST_SUPPORTED_MAJOR, 0)]
            + [compat.FEATURES[f][0] for f in use.features]
        )
        missing = {
            major: [e for e in endpoints if not available(e, paths, major)]
            for major, (_, paths) in specs.items()
            if major >= minimum[0]
        }
        result.append(
            ToolVersion(
                name,
                use.module,
                endpoints,
                minimum,
                {k: v for k, v in missing.items() if v},
            )
        )
    return result


# --- rendering ---------------------------------------------------------------


def _version_label(minimum: tuple[int, int]) -> str:
    if minimum == (compat.OLDEST_SUPPORTED_MAJOR, 0):
        return f"all ({compat.OLDEST_SUPPORTED_MAJOR}+)"
    return f"**{minimum[0]}.{minimum[1]}+**"


def _api_path(endpoint: str) -> str:
    return (
        "`/api/v3" + endpoint.replace("{}", "{id}") + "`" if endpoint else "`/api/v3`"
    )


def _api_paths(endpoints: list[str], specs: dict[int, tuple[str, set[str]]]) -> str:
    """The endpoints for the table; an alternative pair as one entry."""
    shown = []
    for endpoint in endpoints:
        if endpoint in ALTERNATIVES.values() and any(
            ALTERNATIVES.get(e) == endpoint for e in endpoints
        ):
            continue  # shown with the endpoint that replaces it
        text = _api_path(endpoint)
        if endpoint in ALTERNATIVES:
            first = min(
                m for m, (_, paths) in specs.items() if offered(endpoint, paths, m)
            )
            text += f" ({first}+; before: {_api_path(ALTERNATIVES[endpoint])})"
        if endpoint in LINKED_ONLY:
            text += f" ({'.'.join(map(str, LINKED_ONLY[endpoint]))}+)"
        shown.append(text)
    return ", ".join(shown) or "none"


def render() -> str:
    from openproject_mcp.utils.tool_docs import sections

    specs = recorded_specs()
    tools = tool_versions()
    oldest, newest = compat.OLDEST_SUPPORTED_MAJOR, compat.NEWEST_TESTED_MAJOR
    tested = ", ".join(specs[m][0] for m in sorted(specs))
    gated = sorted(
        {(f, v) for f, (v, _, _) in compat.FEATURES.items()}, key=lambda fv: fv[1]
    )
    lines = [
        "# OpenProject compatibility",
        "",
        "<!-- Generated by `uv run python -m openproject_mcp.utils.compat_docs` from the tools, the",
        "     client and the API specs recorded from each supported version. Do not",
        "     edit by hand. -->",
        "",
        f"**Supported OpenProject versions: {oldest}–{newest}**, the last four major",
        "versions (rolling; see [docs/versioning.md](versioning.md)).",
        f"Every pull request that touches the server runs the integration tests against {tested}.",
        "",
        "Each tool's minimum version below is derived from the code: the API endpoints",
        "its client methods can request (some only for certain arguments), checked",
        "against the API spec recorded from every supported",
        "version, plus the minimum of any version-gated feature it needs"
        + (
            " (" + ", ".join(f"{f}: {v[0]}.{v[1]}" for f, v in gated) + ")."
            if gated
            else "."
        ),
        '"all" means every supported version. On an older server, a version-gated',
        "tool says it isn't available there instead of failing with a raw error.",
        'An endpoint marked "(17+; before: ...)" is requested from that version on,',
        "where the server offers it; older versions get the one it replaces. One",
        'marked "(17.4+)" is requested only from that version on: on an older one the',
        "tool works without it, and its answer says what is missing.",
        "",
    ]
    by_module: dict[str, list[ToolVersion]] = {}
    for tool in tools:
        by_module.setdefault(tool.module, []).append(tool)
    for module, title in sections().items():
        if module not in by_module:
            continue
        lines += [
            f"## {title}",
            "",
            "| Tool | OpenProject | API endpoints | Notes |",
            "|---|---|---|---|",
        ]
        for tool in sorted(by_module[module], key=lambda t: t.name):
            endpoints = _api_paths(tool.endpoints, specs)
            lines.append(
                f"| `{tool.name}` | {_version_label(tool.minimum)} | {endpoints} | "
                f"{NOTES.get(tool.name, '')} |"
            )
        lines.append("")
    needed = ".".join(map(str, compat.SEMANTIC_IDS))
    by_tool: dict[str, list[str]] = {}
    for tool_name, parameter in work_package_ref_parameters():
        by_tool.setdefault(tool_name, []).append(f"`{parameter}`")
    lines += [
        "## Project-based work package IDs",
        "",
        f"From OpenProject {needed} on, a work package can also be named by a",
        "project-based ID such as `PROJ-42`, wherever a tool takes a work package",
        "ID. Administrators can switch an instance to them from 17.5 on; finding a",
        "work package by one, or by an alias an older project identifier left,",
        "doesn't depend on that setting. op-mcp reads the work package once to get",
        "its numeric ID, and sends numeric IDs on (OpenProject doesn't accept the",
        "other form in filters or links). On an older server, such an ID fails as",
        "unavailable; numeric IDs work on every supported version. The answers",
        f"give a work package's project-based ID from {needed} on, and its",
        "parent's from 17.5 on, where OpenProject sends them.",
        "",
        "| Tool | Parameters |",
        "|---|---|",
    ]
    lines += [
        f"| `{tool_name}` | {', '.join(names)} |"
        for tool_name, names in sorted(by_tool.items())
    ]
    lines += [
        "",
        "## Not covered",
        "",
        "Left out on purpose, because OpenProject's API v3 doesn't offer them:",
        "",
    ]
    lines += [f"- **{what}**: {why}" for what, why in NOT_COVERED]
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    text = render()
    if "--check" in argv:
        if not OUTPUT.exists() or OUTPUT.read_text(encoding="utf-8") != text:
            print(
                f"{OUTPUT} is out of date; run: uv run python -m openproject_mcp.utils.compat_docs"
            )
            return 1
        print(f"{OUTPUT} is up to date")
        return 0
    OUTPUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUTPUT} ({len(tool_versions())} tools)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
