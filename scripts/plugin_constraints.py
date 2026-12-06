"""The Claude Code plugin's constraints, from uv.lock (#284; ADR 0001, decision 7).

The plugin runs `uvx --python X.Y --constraints constraints.txt op-mcp`
(plugins/op-mcp/.claude-plugin/plugin.json), so plugins/op-mcp/constraints.txt
decides what a plugin install gets: op-mcp at the version the plugin ships
with, and every package op-mcp needs at run time at the version that
release's uv.lock holds, the versions the Docker image installs.

The pins are always those of the lock of the version in pyproject.toml:

- when tag vX.Y.Z exists (the version is released: `main` between releases),
  the lock and .python-version are read from the tag, so the file keeps the
  released set while uv.lock moves on;
- when it doesn't (the release pull request, which bumps the version), from
  the working tree: that lock is the one the tag will hold.

    uv run python scripts/plugin_constraints.py
        Writes the file. On the release pull request this pins the new
        release's dependencies (CONTRIBUTING.md, "Releasing"); anywhere else
        it writes the released set again.
    uv run python scripts/plugin_constraints.py --check
        Exits 1, with the difference, if the file isn't what that writes.
    --lock PATH
        Pins from this uv.lock instead, with the working .python-version (the
        release build, on the tag; a fixture).

It needs the release tags (`git fetch --tags`): a missing tag of a released
version reads as a release pull request. CI's "Lint and type check" job has
them all.

Environment markers are left out: a constraint only limits the version of a
package something asks for, so a pin on pywin32 does nothing on Linux, and
one file serves every platform. Where uv.lock holds two versions of a runtime
package (a fork), the version for the plugin's Python (.python-version) on
macOS, Linux and Windows is taken; if that still leaves two, the script
refuses. Hashes are left out too: uvx doesn't check hashes in a constraints
file, so the pins fix the versions, not the files.
"""

from __future__ import annotations

import argparse
import difflib
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CONSTRAINTS = Path("plugins") / "op-mcp" / "constraints.txt"
PROJECT = "op-mcp"
LOCK_FORMAT = 1  # uv.lock's `version`: the shape runtime_pins() reads
STAMP = re.compile(r"^# Dependencies pinned for op-mcp (\S+), from uv\.lock:$", re.M)

HEADER = """\
# What the Claude Code plugin installs (uvx --constraints in plugin.json).
#
# The op-mcp version this plugin runs: the release it ships with, so the
# skill always matches the tools it describes. Release-please updates it
# with the version.
op-mcp=={version}  # x-release-please-version

# Its dependencies, at the versions in that release's uv.lock: the same
# versions as the Docker image (ADR 0001, decision 7). Written by
# scripts/plugin_constraints.py on the release pull request (CONTRIBUTING.md,
# "Releasing"); don't edit them by hand.
# Dependencies pinned for op-mcp {version}, from uv.lock:
"""

# Where the plugin runs: macOS on Apple silicon, Linux and Windows on x86-64
# and ARM (README.md, "Prerequisites"), always on CPython.
PLATFORMS = (
    {"sys_platform": "darwin", "platform_system": "Darwin", "os_name": "posix",
     "platform_machine": "arm64"},
    {"sys_platform": "linux", "platform_system": "Linux", "os_name": "posix",
     "platform_machine": "x86_64"},
    {"sys_platform": "linux", "platform_system": "Linux", "os_name": "posix",
     "platform_machine": "aarch64"},
    {"sys_platform": "win32", "platform_system": "Windows", "os_name": "nt",
     "platform_machine": "AMD64"},
    {"sys_platform": "win32", "platform_system": "Windows", "os_name": "nt",
     "platform_machine": "ARM64"},
)  # fmt: skip


class LockError(Exception):
    """uv.lock has a shape this script can't turn into constraints."""


class SourceError(Exception):
    """The lock to pin from can't be found."""


def normalize(name: str) -> str:
    """PEP 503: names compare lower-case, with runs of -_. as one -."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _may_apply(marker: str, python: str | None) -> bool:
    """Whether an edge's marker holds for the plugin's Python on some platform."""
    if python is None:
        raise LockError(
            "uv.lock holds two versions of a runtime package: choosing one "
            "needs the plugin's Python (.python-version)"
        )
    # Only for a fork, which no lock has had so far; packaging is a runtime
    # dependency of op-mcp, so it is in every synced environment.
    from packaging.markers import Marker

    minor = ".".join(python.split(".")[:2])
    environments = (
        {
            **platform,
            "implementation_name": "cpython",
            "implementation_version": f"{minor}.{patch}",
            "platform_python_implementation": "CPython",
            "platform_release": "",
            "platform_version": "",
            "python_version": minor,
            "python_full_version": f"{minor}.{patch}",
            "extra": "",
        }
        for platform in PLATFORMS
        for patch in ("0", "99")  # every patch release of the minor
    )
    parsed = Marker(marker)
    return any(parsed.evaluate(environment) for environment in environments)


def runtime_pins(lock: dict[str, Any], python: str | None = None) -> dict[str, str]:
    """Name -> version of every package op-mcp needs at run time, on any platform.

    Follows [project].dependencies from op-mcp (not its extras or dependency
    groups), and the extras each edge asks for. Environment markers are
    ignored, except to choose between two versions of one package, for
    `python` (.python-version's X.Y).
    """
    if lock.get("version") != LOCK_FORMAT:
        raise LockError(
            f"uv.lock format version {lock.get('version')}, not {LOCK_FORMAT}: "
            "check that runtime_pins() still reads it right, then update LOCK_FORMAT"
        )
    packages: dict[str, dict[str, dict[str, Any]]] = {}
    for package in lock["package"]:
        packages.setdefault(normalize(package["name"]), {})[package["version"]] = (
            package
        )

    def edges(
        deps: list[dict[str, Any]],
    ) -> list[tuple[str, str | None, tuple[str, ...]]]:
        found = []
        for dep in deps:
            # uv names the version only on an edge to a package it holds in
            # several versions, with the marker that selects it.
            marker = dep.get("marker")
            if "version" in dep and marker and not _may_apply(marker, python):
                continue
            found.append(
                (
                    normalize(dep["name"]),
                    dep.get("version"),
                    tuple(dep.get("extra", ())),
                )
            )
        return found

    (root,) = packages[PROJECT].values()
    todo = edges(root.get("dependencies", []))
    pins: dict[str, str] = {}
    seen: set[tuple[str, str, str | None]] = set()
    while todo:
        name, version, extras = todo.pop()
        candidates = packages[name]
        if version is None:
            if len(candidates) != 1:
                raise LockError(f"uv.lock: an edge to {name} names no version")
            (version,) = candidates
        if pins.setdefault(name, version) != version:
            raise LockError(
                f"op-mcp needs {name} {pins[name]} and {version} on Python {python} "
                "(a fork in uv.lock): a constraint without markers can pin only one"
            )
        package = candidates[version]
        for extra in (None, *extras):
            if (name, version, extra) in seen:
                continue
            seen.add((name, version, extra))
            deps = (
                package.get("dependencies", [])
                if extra is None
                else package.get("optional-dependencies", {}).get(extra, [])
            )
            todo += edges(deps)
    return dict(sorted(pins.items()))


def render(version: str, pins: dict[str, str]) -> str:
    body = "".join(f"{name}=={pin}\n" for name, pin in pins.items())
    return HEADER.format(version=version) + body


def pinned_for(text: str) -> str | None:
    """The version the dependencies were pinned for, from the file's stamp."""
    match = STAMP.search(text)
    return match.group(1) if match else None


# --- where the lock comes from ---------------------------------------------------


@dataclass(frozen=True)
class Source:
    lock: str  # uv.lock's text
    python: str | None  # .python-version's, if there is one
    name: str  # for the messages


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8",
        check=False,
    )  # fmt: skip


def _read(path: Path) -> str | None:
    return path.read_text(encoding="utf-8") if path.exists() else None


def source(root: Path, version: str, lock: Path | None = None) -> Source:
    """The lock of `version`: its tag's if it is released, else the working one."""
    working_python = _read(root / ".python-version")
    if lock is not None:
        return Source(lock.read_text(encoding="utf-8"), working_python, str(lock))
    tag = f"v{version}"
    if (
        _git(root, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}").returncode
        == 0
    ):
        shown = _git(root, "show", f"{tag}:uv.lock")
        if shown.returncode:
            raise SourceError(f"git show {tag}:uv.lock: {shown.stderr.strip()}")
        python = _git(root, "show", f"{tag}:.python-version")
        return Source(
            shown.stdout, python.stdout if python.returncode == 0 else None,
            f"{tag}'s uv.lock",
        )  # fmt: skip
    tags = _git(root, "tag", "--list", "v*")
    if tags.returncode:
        raise SourceError(f"git tag: {tags.stderr.strip()}")
    if not tags.stdout.strip():
        raise SourceError(
            "no release tags here: fetch them (git fetch --tags), so that a "
            "released version's pins come from its tag"
        )
    print(
        f"{tag} isn't tagged here: pinning from the working uv.lock, as on its "
        "release pull request (if it is released, fetch the tags: git fetch --tags)",
        file=sys.stderr,
    )
    return Source(
        (root / "uv.lock").read_text(encoding="utf-8"), working_python, "uv.lock"
    )


def wanted(root: Path, lock: Path | None = None) -> tuple[str, Source]:
    """The file as it should be, and where its pins came from."""
    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    version = pyproject["project"]["version"]
    found = source(root, version, lock)
    python = found.python.strip() if found.python else None
    return render(version, runtime_pins(tomllib.loads(found.lock), python)), found


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(
        description=(__doc__ or "").splitlines()[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--check", action="store_true", help="fail if the file differs")
    parser.add_argument("--lock", type=Path, help="pin from this uv.lock")
    args = parser.parse_args(argv)
    output = root / CONSTRAINTS
    try:
        text, found = wanted(root, args.lock)
    except (LockError, SourceError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    count = len(text.splitlines()) - len(HEADER.splitlines())
    if not args.check:
        output.write_text(text, encoding="utf-8", newline="\n")
        print(f"{CONSTRAINTS}: {count} dependencies, from {found.name}")
        return 0
    # Universal newlines: a Windows checkout (CRLF) compares equal.
    current = output.read_text(encoding="utf-8") if output.exists() else ""
    if current == text:
        print(f"{CONSTRAINTS}: {count} dependencies, as in {found.name}")
        return 0
    sys.stdout.writelines(
        difflib.unified_diff(
            current.splitlines(keepends=True),
            text.splitlines(keepends=True),
            str(CONSTRAINTS),
            f"from {found.name}",
        )
    )
    print(
        f"\n{CONSTRAINTS} isn't pinned to {found.name}. On a release pull request, "
        "run `uv run python scripts/plugin_constraints.py` on its branch and push "
        'the result (CONTRIBUTING.md, "Releasing"); anywhere else the same '
        "command writes the released pins back.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
