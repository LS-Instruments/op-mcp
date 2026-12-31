"""The version is defined once, in pyproject.toml (issue #27)."""

import re
from importlib.metadata import PackageNotFoundError
from pathlib import Path

import openproject_mcp.version as v
from openproject_mcp.client import OpenProjectClient

PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"
DECLARED = re.search(
    r'^version\s*=\s*"([^"]+)"', PYPROJECT.read_text(encoding="utf-8"), re.M
).group(1)


def test_version_matches_pyproject():
    assert v.__version__ == DECLARED


def test_user_agent_uses_the_version():
    client = OpenProjectClient("https://op.test", "key")
    assert client.headers["User-Agent"] == f"OpenProject-MCP/{DECLARED}"


def test_falls_back_to_pyproject_when_not_installed(monkeypatch):
    def not_installed(name):
        raise PackageNotFoundError(name)

    monkeypatch.setattr(v, "version", not_installed)
    assert v._resolve_version() == DECLARED
