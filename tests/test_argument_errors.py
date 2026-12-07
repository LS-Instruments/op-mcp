"""Every argument error a tool raises reads one way (#440), and so does every
"Not found" and "Access denied" (#460).

A value a tool was given that turns out wrong -- checked by the tool itself,
or by the code it calls (services, paging, local files) -- raises
``InvalidArgument``. The tool's registration then adds what the tool was
doing: "Invalid input: Failed to <what the tool does>: <why>". Only the
arguments the input schema rejects read otherwise, before the tool runs
("Invalid input: <parameter>: <why>", built in ``tool_errors``). A thing the
caller named that isn't there, or that it may not use, is an exception too:
OpenProject's ``NotFound`` and ``AuthError``, and for a local file
``local_files.MissingPath`` and ``RefusedPath``; the registration words them
"Not found: Failed to ...: <why>" and "Access denied: Failed to ...: <why>".

An error of one of those categories built anywhere else would pass the
registration unchanged, without that lead, and the tool would word its
errors two ways. This scan fails if any module but ``tool_errors.py`` builds
one: it names the category (``INVALID_INPUT``, ``NOT_FOUND``,
``ACCESS_DENIED``, or their text), builds an ``OpError`` itself, picks a
category with ``category_of``, or calls ``tool_error`` with a message that
doesn't start with the "Failed to " lead (``tool_error`` keeps the caught
error's category, which may be any of them). The one ``tool_error`` without
the lead is named in ``OTHER_LEADS``, with why.
"""

import ast
from pathlib import Path

import pytest

import openproject_mcp
from openproject_mcp import local_files
from openproject_mcp import tool_errors as te
from openproject_mcp.arguments import InvalidArgument, nothing_to_update

PACKAGE = Path(openproject_mcp.__file__).parent
# The one module that builds errors of these categories: category_of and the
# schema's own form (ErrorCategories).
ALLOWED = {PACKAGE / "tool_errors.py"}
FORBIDDEN_NAMES = {
    "INVALID_INPUT",
    "NOT_FOUND",
    "ACCESS_DENIED",
    "OpError",
    "invalid_input",
    "category_of",
}
# The categories whose errors come from exceptions, with the tool's lead.
LEAD_CATEGORIES = {te.INVALID_INPUT, te.NOT_FOUND, te.ACCESS_DENIED}
# tool_error messages without the "Failed to " lead, by module: each wraps
# only errors that are never "Invalid input".
OTHER_LEADS = {
    # create_project's parent lookup wraps only NotFound or AuthError (Not
    # found, Access denied); its wording was decided in #409.
    "tools/projects.py": ("Parent project #",),
}
LEAD = "Failed to "


def _message_lead(call: ast.Call) -> str:
    """The literal text a ``tool_error`` call's message starts with ("" for
    no message, or one that doesn't start with a literal)."""
    message = call.args[1] if len(call.args) > 1 else None
    for keyword in call.keywords:
        if keyword.arg == "message":
            message = keyword.value
    if isinstance(message, ast.JoinedStr) and message.values:
        message = message.values[0]
    if isinstance(message, ast.Constant) and isinstance(message.value, str):
        return message.value
    return ""


def _is_tool_error(call: ast.Call) -> bool:
    func = call.func
    return (isinstance(func, ast.Name) and func.id == "tool_error") or (
        isinstance(func, ast.Attribute) and func.attr == "tool_error"
    )


def other_forms(source: str, other_leads: tuple[str, ...] = ()) -> list[str]:
    """Where ``source`` builds an "Invalid input", "Not found" or "Access
    denied" error itself, or may, as ``line: what``. A ``tool_error``
    message starting with one of ``other_leads`` passes."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and _is_tool_error(node):
            lead = _message_lead(node)
            if not lead.startswith((LEAD, *other_leads)):
                found.append(f"{node.lineno}: tool_error message {lead!r}")
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            found.append(f"{node.lineno}: {node.id}")
        elif isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_NAMES:
            found.append(f"{node.lineno}: .{node.attr}")
        elif isinstance(node, ast.ImportFrom):
            found.extend(
                f"{node.lineno}: import {alias.name}"
                for alias in node.names
                if alias.name in FORBIDDEN_NAMES
            )
        elif isinstance(node, ast.Constant) and node.value in LEAD_CATEGORIES:
            found.append(f"{node.lineno}: {node.value!r}")
    return found


def _modules() -> list[Path]:
    return sorted(p for p in PACKAGE.rglob("*.py") if p not in ALLOWED)


def test_the_scan_covers_the_tools_and_the_code_they_call():
    names = {p.relative_to(PACKAGE).as_posix() for p in _modules()}
    assert {"tools/work_packages.py", "local_files.py", "utils/paging.py"} <= names
    assert "tool_errors.py" not in names


@pytest.mark.parametrize(
    "module", _modules(), ids=lambda p: p.relative_to(PACKAGE).as_posix()
)
def test_no_module_builds_an_error_that_skips_the_lead(module):
    other_leads = OTHER_LEADS.get(module.relative_to(PACKAGE).as_posix(), ())
    assert other_forms(module.read_text(encoding="utf-8"), other_leads) == [], (
        f"{module.relative_to(PACKAGE)} builds an 'Invalid input', 'Not found' "
        "or 'Access denied' error that skips the tool's 'Failed to ...:' lead: "
        "raise an exception of that category instead (InvalidArgument; "
        "local_files.MissingPath, RefusedPath), or start the tool_error message "
        "with the lead"
    )


@pytest.mark.parametrize(
    "source",
    [
        "from openproject_mcp.tool_errors import invalid_input\n",
        "from openproject_mcp.tool_errors import INVALID_INPUT, failure\n",
        "raise failure(INVALID_INPUT, 'no fields')\n",
        "raise te.failure(te.INVALID_INPUT, 'no fields')\n",
        "raise failure('Invalid input', 'no fields')\n",
        "raise OpError('Invalid input', 'no fields')\n",
        "raise failure(category_of(e), 'no fields')\n",
        "raise tool_error(InvalidArgument('x'), 'no fields')\n",
        "raise te.tool_error(e, f'{e}')\n",
        "raise tool_error(e, message=why)\n",
        "raise tool_error(e)\n",
        "from openproject_mcp.tool_errors import NOT_FOUND, failure\n",
        "raise failure(NOT_FOUND, 'File not found: x')\n",
        "raise te.failure(te.ACCESS_DENIED, 'x is a symlink')\n",
        "raise failure('Not found', 'x')\n",
        "raise failure('Access denied', 'x')\n",
    ],
)
def test_the_scan_finds_the_other_form(source):
    assert other_forms(source) != []


@pytest.mark.parametrize(
    "source",
    [
        "raise tool_error(e, f'Failed to create relation: {e}')\n",
        "raise tool_error(e, 'Failed to update work package: ' 'read-only')\n",
        "raise te.tool_error(e, message=f'Failed to update project: {e}')\n",
    ],
)
def test_the_scan_lets_a_tool_error_with_the_lead_pass(source):
    assert other_forms(source) == []


def test_only_the_named_tool_error_may_drop_the_lead():
    source = "raise tool_error(e, f'Parent project #{parent_id} not found')\n"
    assert other_forms(source) != []
    assert other_forms(source, OTHER_LEADS["tools/projects.py"]) == []


def test_the_scan_lets_invalid_argument_pass():
    source = (
        "from openproject_mcp.arguments import InvalidArgument\n"
        "raise InvalidArgument('pass user_id or group_id, not both')\n"
    )
    assert other_forms(source) == []


def test_the_registration_adds_the_lead_to_an_invalid_argument():
    error = te.to_tool_error(InvalidArgument("why"), "Failed to update project")
    assert str(error) == "Invalid input: Failed to update project: why"


@pytest.mark.parametrize(
    ("exception", "category"),
    [
        (local_files.MissingPath, te.NOT_FOUND),
        (local_files.RefusedPath, te.ACCESS_DENIED),
        (local_files.FileSystemFault, te.INTERNAL_ERROR),
    ],
)
def test_the_registration_adds_the_lead_to_a_path_error(exception, category):
    """The local files' errors read like the tool's others (#460)."""
    error = te.to_tool_error(exception("why"), "Failed to upload attachment")
    assert str(error) == f"{category}: Failed to upload attachment: why"


def test_nothing_to_update_lists_the_fields_to_pass():
    error = nothing_to_update("lag", "description")
    assert isinstance(error, InvalidArgument)
    assert str(error) == "no field to update: pass at least one of lag, description"
