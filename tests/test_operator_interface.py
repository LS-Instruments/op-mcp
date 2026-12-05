"""docs/versioning.md lists the operator interface as the code has it (#273).

The operator interface follows semantic versioning (ADR 0001, decision 4), so
its list must name exactly what op-mcp reads and offers: a setting or option
missing from it is outside the contract by accident, and one listed but gone
is a promise nobody keeps. The protocol revisions come from the MCP SDK: when
an update changes them, this test fails so that the list and the release
notes say so.
"""

import ast
import re
from pathlib import Path

from mcp_types.version import HANDSHAKE_PROTOCOL_VERSIONS, MODERN_PROTOCOL_VERSIONS

from openproject_mcp import cli
from openproject_mcp.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
VERSIONING = (ROOT / "docs" / "versioning.md").read_text(encoding="utf-8")
SECTION = VERSIONING.split("## The operator interface", 1)[1].split("\n## ", 1)[0]


def _code_settings() -> set[str]:
    """Every environment variable openproject_mcp reads: os.getenv("X") calls,
    module constants holding a variable's name (*_ENV = "X"), and the
    Settings fields. FASTMCP_SERVER_AUTH is among them: op-mcp reads it to
    refuse it (auth.py), so the section says so."""
    names = {field.upper() for field in Settings.model_fields}
    for path in (ROOT / "openproject_mcp").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "getenv"
                and node.args
                and isinstance(node.args[0], ast.Constant)
            ):
                names.add(node.args[0].value)
            if (
                isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id.endswith("_ENV")
                and isinstance(node.value, ast.Constant)
            ):
                names.add(node.value.value)
    return names


def _listed(pattern: str) -> set[str]:
    return set(re.findall(pattern, SECTION))


def test_every_setting_op_mcp_reads_is_listed_and_no_other():
    listed = _listed(r"`((?:OPENPROJECT|MCP|OP_MCP|FASTMCP)_[A-Z_]+|LOG_LEVEL)`")
    assert sorted(_code_settings() - listed) == [], "read but not listed"
    assert sorted(listed - _code_settings()) == [], "listed but not read"


def test_every_command_line_option_and_transport_is_listed():
    actions = cli.build_parser()._actions
    options = {s for a in actions for s in a.option_strings if s.startswith("--")}
    assert options == _listed(r"`(--[a-z-]+)[` ]")
    transports = set(cli.TRANSPORTS)
    assert transports == _listed(r"`--transport (\w+)`")


def test_the_docker_image_is_described_as_built():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    uid, gid = re.search(r"^USER (\d+):(\d+)$", dockerfile, re.M).groups()
    assert uid == gid and f"UID and GID {uid}" in SECTION
    port = re.search(r"^EXPOSE (\d+)$", dockerfile, re.M).group(1)
    assert f"port {port}" in SECTION
    assert 'CMD ["--transport", "http"]' in dockerfile
    assert "serves `--transport http`" in SECTION
    assert "/health" in re.search(r"^HEALTHCHECK.*\n.*$", dockerfile, re.M).group(0)


def test_the_protocol_revisions_listed_are_the_ones_served():
    line = SECTION.split("**The MCP protocol revisions served:**", 1)[1]
    handshake, modern = line.split("through the `initialize` handshake", 1)
    assert set(re.findall(r"`(\d{4}-\d{2}-\d{2})`", handshake)) == set(
        HANDSHAKE_PROTOCOL_VERSIONS
    ), "the SDK changed the revisions: update versioning.md and the release notes"
    modern = modern.split("\n- ", 1)[0].split("\n\n", 1)[0]
    assert set(re.findall(r"`(\d{4}-\d{2}-\d{2})`", modern)) == set(
        MODERN_PROTOCOL_VERSIONS
    ), "the SDK changed the revisions: update versioning.md and the release notes"
