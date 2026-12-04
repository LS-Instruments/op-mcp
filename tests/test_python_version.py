"""One supported Python, the one in .python-version, everywhere (issue #207).

op-mcp supports exactly one Python version. `.python-version` names it; the
README's launch commands, the Docker image, the CI workflows and the package
classifiers must all agree with it, so moving to the next Python is one
change that this test makes complete.

TODO(#203): when the .mcpb bundle lands, check its manifest's Python too.
"""

import re
import sys
from pathlib import Path

import pytest

if sys.version_info >= (3, 11):
    import tomllib
else:  # Python 3.10: tomli comes with pytest
    import tomli as tomllib

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
# The canary derives the next Python from .python-version; nothing else in CI
# may name a version.
CANARY = "python-canary.yml"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


PYTHON = _read(ROOT / ".python-version").strip()


def test_python_version_names_one_minor_version():
    assert re.fullmatch(r"3\.\d+", PYTHON), (
        f".python-version should hold a minor version like 3.14, not {PYTHON!r}"
    )


def test_readme_launch_commands_use_the_supported_python():
    readme = _read(ROOT / "README.md")
    # Shell commands (`uvx --python 3.14 ...`) and JSON configs ("--python", "3.14").
    found = re.findall(r"--python[ =]+([^\s\"'`]+)", readme)
    found += re.findall(r"\"--python\",\s*\"([^\"]+)\"", readme)
    assert found, "the README should pin the Python in its launch commands"
    assert set(found) == {PYTHON}, found


def test_docker_image_uses_the_supported_python():
    dockerfile = _read(ROOT / "Dockerfile")
    match = re.search(
        r"^ARG PYTHON_IMAGE=python:(\d+\.\d+)\.\d+-slim-\w+$", dockerfile, re.M
    )
    assert match, "PYTHON_IMAGE should pin a python:X.Y.Z-slim-<debian> image"
    assert match.group(1) == PYTHON


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda path: path.name)
def test_workflows_do_not_hard_code_a_python(workflow: Path):
    """uv reads .python-version; a version written in a workflow would drift."""
    text = _read(workflow)
    problems = [
        line.strip()
        for line in text.splitlines()
        if re.search(r"^\s*python-version\s*:", line)  # setup-uv / setup-python input
        or re.search(r"--python[ =]+[\"']?\d", line)  # uv ... --python 3.x
        or re.search(r"(?i)\bpython[ :-]?v?3\.\d+", line)  # Python 3.x, python:3.x
    ]
    assert problems == [], f"{workflow.name} names a Python version: {problems}"


def test_the_canary_derives_the_next_python_from_python_version():
    canary = _read(ROOT / ".github" / "workflows" / CANARY)
    assert "< .python-version" in canary
    assert "minor + 1" in canary


def test_classifiers_list_only_the_supported_python():
    pyproject = tomllib.loads(_read(ROOT / "pyproject.toml"))
    versions = {
        classifier.rsplit(" :: ", 1)[1]
        for classifier in pyproject["project"]["classifiers"]
        if re.fullmatch(r"Programming Language :: Python :: 3\.\d+", classifier)
    }
    assert versions == {PYTHON}
