"""The Claude Code plugin and the skill carry the op-mcp version (#185).

The plugin runs op-mcp at the version pinned in plugins/op-mcp/constraints.txt,
and the skill describes the tools of that version, so plugin.json, the pin and
the skill's metadata must all hold the version in pyproject.toml. Release-please
bumps them together (release-please-config.json, extra-files); these tests fail
if one is left behind or drops out of the release configuration. The same file
pins op-mcp's dependencies too, at that release's uv.lock (#284;
tests/test_plugin_constraints.py).
"""

import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "op-mcp"
PLUGIN_JSON = PLUGIN / ".claude-plugin" / "plugin.json"
CONSTRAINTS = PLUGIN / "constraints.txt"
SKILL = PLUGIN / "skills" / "openproject-project-management" / "SKILL.md"
MARKETPLACE = ROOT / ".claude-plugin" / "marketplace.json"

VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
    "project"
]["version"]
PYTHON = (ROOT / ".python-version").read_text(encoding="utf-8").strip()


def _frontmatter(text: str) -> str:
    match = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    assert match, "SKILL.md should start with a --- frontmatter block"
    return match.group(1)


def test_plugin_json_has_the_package_version():
    assert json.loads(PLUGIN_JSON.read_text(encoding="utf-8"))["version"] == VERSION


def test_the_plugin_pins_op_mcp_at_the_package_version():
    pins = [
        line.split("#", 1)[0].strip()
        for line in CONSTRAINTS.read_text(encoding="utf-8").splitlines()
        if line.split("#", 1)[0].strip()
    ]
    # The first pin; the dependencies follow (tests/test_plugin_constraints.py).
    assert pins[0] == f"op-mcp=={VERSION}", pins[0]
    assert [pin for pin in pins if pin.startswith("op-mcp==")] == pins[:1]


def test_the_skill_carries_the_package_version():
    match = re.search(
        r"^metadata:\n(?:  .*\n)*?  version: \"([^\"]+)\"",
        _frontmatter(SKILL.read_text(encoding="utf-8")) + "\n",
        re.MULTILINE,
    )
    assert match, "SKILL.md frontmatter should have metadata.version"
    assert match.group(1) == VERSION


def test_the_marketplace_entry_leaves_the_version_to_plugin_json():
    # plugin.json wins at install time, and `claude plugin validate` warns
    # when both set one.
    for entry in json.loads(MARKETPLACE.read_text(encoding="utf-8"))["plugins"]:
        assert "version" not in entry, entry["name"]


def test_the_plugin_server_runs_on_the_supported_python():
    server = json.loads(PLUGIN_JSON.read_text(encoding="utf-8"))["mcpServers"][
        "openproject"
    ]
    args = server["args"]
    assert args[args.index("--python") + 1] == PYTHON
    constraints = args[args.index("--constraints") + 1]
    assert constraints == "${CLAUDE_PLUGIN_ROOT}/constraints.txt"


def test_release_please_bumps_every_versioned_plugin_file():
    config = json.loads(
        (ROOT / "release-please-config.json").read_text(encoding="utf-8")
    )
    paths = {f["path"] for f in config["packages"]["."]["extra-files"]}
    for path in (PLUGIN_JSON, CONSTRAINTS, SKILL):
        assert path.relative_to(ROOT).as_posix() in paths, path
    # The generic updater changes only lines that carry its marker.
    for path in (CONSTRAINTS, SKILL):
        assert "x-release-please-version" in path.read_text(encoding="utf-8"), path
