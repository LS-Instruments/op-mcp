"""Each direct dependency at the lowest version pyproject.toml allows (#679).

`uv --resolution lowest-direct` alone doesn't do it: it took mcp-types, which
mcp pins to its own version, at the newest first, so mcp had to follow, and
the job tested mcp 2.4.1 under a floor of 2.3. As exact constraints, the
floors leave the resolver no choice: it takes them, or fails.

    python scripts/dependency_floors.py constraints > floors-constraints.txt
        One `name==floor` line per runtime dependency, for `uv pip compile -c`.
    uv pip list --format freeze | python scripts/dependency_floors.py check
        Prints a Markdown table row per dependency; exits 1 if one isn't
        installed at its floor.
"""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
FLOOR = re.compile(r">=\s*([^\s,;]+)")


def canonical(name: str) -> str:
    """The name as PyPI compares it: `Typing_Extensions` is `typing-extensions`."""
    return re.sub(r"[-_.]+", "-", name).lower()


def floors(pyproject: str) -> dict[str, str]:
    """The floor of each runtime dependency; ValueError when one has none."""
    found: dict[str, str] = {}
    for requirement in tomllib.loads(pyproject)["project"]["dependencies"]:
        name = NAME.match(requirement)
        floor = FLOOR.search(requirement.partition(";")[0])
        if name is None or floor is None:
            raise ValueError(f"no floor (>=) in {requirement!r}")
        found[canonical(name[1])] = floor[1]
    return found


def release(version: str) -> str:
    """The version without trailing zeros: 2.3 and 2.3.0 are the same."""
    return re.sub(r"(\.0+)+$", "", version)


def installed(freeze: str) -> dict[str, str]:
    """The versions in `uv pip list --format freeze`'s output."""
    pins = (line.strip().split("==", 1) for line in freeze.splitlines() if "==" in line)
    return {canonical(name): version for name, version in pins}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("command", choices=["constraints", "check"])
    command = parser.parse_args(argv).command
    wanted = floors((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    if command == "constraints":
        for name, floor in wanted.items():
            print(f"{name}=={floor}")
        return 0
    got = installed(sys.stdin.read())
    wrong = []
    for name, floor in wanted.items():
        version = got.get(name, "not installed")
        print(f"| {name} | {floor} | {version} |")
        if release(version) != release(floor):
            wrong.append(f"{name} is {version}, not its floor {floor}")
    for problem in wrong:
        print(f"::error::{problem}", file=sys.stderr)
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
