"""op-mcp's entry for the official MCP registry (scripts/registry_entry.py, #705)."""

import json
import re
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import registry_entry  # noqa: E402


def test_the_entry_names_the_released_version_and_python():
    server = registry_entry.entry("9.8.7")
    (package,) = server["packages"]
    assert server["version"] == package["version"] == "9.8.7"
    python = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
    assert package["runtimeArguments"] == [
        {"type": "named", "name": "--python", "value": python}
    ]
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert package["identifier"] == project["project"]["name"]


@pytest.mark.parametrize("version", ["2.3.0rc1", "v2.3.0", "2.3", "2.3.0\n", "02.3.0"])
def test_only_a_final_version_gets_an_entry(version, capsys):
    assert registry_entry.main([version]) == 1
    printed = capsys.readouterr()
    assert printed.out == "" and "not a final version" in printed.err


def test_the_command_prints_the_entry(capsys):
    assert registry_entry.main(["9.8.7"]) == 0
    assert json.loads(capsys.readouterr().out) == registry_entry.entry("9.8.7")


def test_the_file_itself_names_no_release():
    server = json.loads((ROOT / registry_entry.TEMPLATE).read_text(encoding="utf-8"))
    assert {server["version"], server["packages"][0]["version"]} == {"0.0.0"}


def test_the_readme_proves_that_the_package_is_ours():
    """The registry looks for this line in the package's description on PyPI,
    which is the README (docs: "Package Types", PyPI)."""
    name = registry_entry.entry("9.8.7")["name"]
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert re.findall(r"mcp-name: *(\S+)", readme) == [name]


def test_the_registrys_limits():
    """From its schema of 2025-12-11: longer texts are refused."""
    server = registry_entry.entry("9.8.7")
    assert len(server["description"]) <= 100
    assert len(server["title"]) <= 100
    assert re.fullmatch(r"[a-zA-Z0-9.-]+/[a-zA-Z0-9._-]+", server["name"])
