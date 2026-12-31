"""The lowest-dependencies job installs each dependency's floor (#679)."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import dependency_floors  # noqa: E402


def _freeze(**changed: str) -> str:
    """An environment at every floor, but for the versions given."""
    wanted = dependency_floors.floors(
        (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    )
    return "".join(f"{name}=={v}\n" for name, v in {**wanted, **changed}.items())


def _check(monkeypatch: pytest.MonkeyPatch, freeze: str) -> int:
    monkeypatch.setattr(sys, "stdin", io.StringIO(freeze))
    return dependency_floors.main(["check"])


def test_the_floors_are_read_from_the_requirements():
    text = """[project]
dependencies = [
    "mcp>=2.3,<3",
    "Typing_Extensions[x] >= 4.13.0 ; python_version >= '3.14'",
]"""
    assert dependency_floors.floors(text) == {
        "mcp": "2.3",
        "typing-extensions": "4.13.0",
    }


def test_a_dependency_without_a_floor_is_refused():
    with pytest.raises(ValueError, match="no floor"):
        dependency_floors.floors(
            "[project]\ndependencies = [\"mcp<3; python_version >= '3.14'\"]"
        )


def test_every_dependency_gets_an_exact_constraint(capsys):
    assert dependency_floors.main(["constraints"]) == 0
    assert capsys.readouterr().out == _freeze()


def test_the_floors_pass(monkeypatch):
    assert _check(monkeypatch, _freeze()) == 0


def test_a_floor_written_shorter_than_the_release_passes(monkeypatch):
    assert _check(monkeypatch, _freeze(mcp="2.3.0")) == 0


def test_a_newer_version_fails(monkeypatch, capsys):
    """What the job ran with until #679."""
    assert _check(monkeypatch, _freeze(mcp="2.4.1")) == 1
    assert "mcp is 2.4.1, not its floor" in capsys.readouterr().err


def test_a_missing_dependency_fails(monkeypatch, capsys):
    freeze = "".join(
        line for line in _freeze().splitlines(True) if not line.startswith("mcp==")
    )
    assert _check(monkeypatch, freeze) == 1
    assert "mcp is not installed" in capsys.readouterr().err
