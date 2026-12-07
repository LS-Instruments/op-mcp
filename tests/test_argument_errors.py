"""Every argument error a tool raises reads one way (#440).

A value a tool was given that turns out wrong -- checked by the tool itself,
or by the code it calls (services, paging, local files) -- raises
``InvalidArgument``. The tool's registration then adds what the tool was
doing: "Invalid input: Failed to <what the tool does>: <why>". Only the
arguments the input schema rejects read otherwise, before the tool runs
("Invalid input: <parameter>: <why>", built in ``tool_errors``).

An "Invalid input" error built anywhere else would pass the registration
unchanged, without that lead, and the tool would word its argument errors
two ways. This scan fails if any module but ``tool_errors.py`` builds one:
it names the category (``INVALID_INPUT``, or its text), or builds an
``OpError`` itself.
"""

import ast
from pathlib import Path

import pytest

import openproject_mcp
from openproject_mcp import tool_errors as te
from openproject_mcp.arguments import InvalidArgument, nothing_to_update

PACKAGE = Path(openproject_mcp.__file__).parent
# The one module that builds "Invalid input" errors: category_of and the
# schema's own form (ErrorCategories).
ALLOWED = {PACKAGE / "tool_errors.py"}
FORBIDDEN_NAMES = {"INVALID_INPUT", "OpError", "invalid_input"}


def other_forms(source: str) -> list[str]:
    """Where ``source`` builds an "Invalid input" error itself, as
    ``line: what``."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            found.append(f"{node.lineno}: {node.id}")
        elif isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_NAMES:
            found.append(f"{node.lineno}: .{node.attr}")
        elif isinstance(node, ast.ImportFrom):
            found.extend(
                f"{node.lineno}: import {alias.name}"
                for alias in node.names
                if alias.name in FORBIDDEN_NAMES
            )
        elif isinstance(node, ast.Constant) and node.value == te.INVALID_INPUT:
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
def test_no_module_builds_an_invalid_input_error_itself(module):
    assert other_forms(module.read_text(encoding="utf-8")) == [], (
        f"{module.relative_to(PACKAGE)} builds an 'Invalid input' error that "
        "skips the tool's 'Failed to ...:' lead: raise InvalidArgument instead"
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
    ],
)
def test_the_scan_finds_the_other_form(source):
    assert other_forms(source) != []


def test_the_scan_lets_invalid_argument_pass():
    source = (
        "from openproject_mcp.arguments import InvalidArgument\n"
        "raise InvalidArgument('pass user_id or group_id, not both')\n"
    )
    assert other_forms(source) == []


def test_the_registration_adds_the_lead_to_an_invalid_argument():
    error = te.to_tool_error(InvalidArgument("why"), "Failed to update project")
    assert str(error) == "Invalid input: Failed to update project: why"


def test_nothing_to_update_lists_the_fields_to_pass():
    error = nothing_to_update("lag", "description")
    assert isinstance(error, InvalidArgument)
    assert str(error) == "no field to update: pass at least one of lag, description"
