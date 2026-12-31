"""Build op-mcp's extension for Claude Desktop and Cowork, an MCP Bundle (ADR 0007).

The template is bundle/: a `uv` bundle (manifest 0.4) whose project installs
op-mcp from PyPI. This script writes a copy of it with the release's facts
filled in; the pinned mcpb CLI (ci/mcpb/) then validates and packs it
into op-mcp.mcpb, which the Release workflow attaches to the GitHub release.

    uv run python scripts/build_bundle.py [--out DIR]
        Writes the bundle's files into DIR (default build/bundle), for the
        version in pyproject.toml. DIR is emptied first; the script refuses
        one whose emptying would lose anything: the checkout, a directory
        holding it, the template, and an existing directory outside build/
        that holds anything but an earlier build (check_out).
        - manifest.json, with that version in semver form: X.Y.Z, and
          X.Y.Z-rc.N for a release candidate X.Y.ZrcN;
        - pyproject.toml, with op-mcp==<version>, and the pins of
          plugins/op-mcp/constraints.txt (the release's uv.lock, ADR 0001,
          decision 7) as [tool.uv] constraint-dependencies;
        - .python-version, the entry point, the icon, .mcpbignore, LICENSE
          and NOTICE;
        - uv.lock, generated from those pins with `uv lock` (op-mcp from
          PyPI, so the version must be published), and checked against the
          release's uv.lock: every package in it at the release's version.
    --url URL
        An organisation's bundle: its OpenProject address as the default of
        the address field, so members enter only their token. The same name
        and version as the release's, so an admin's later uploads update it.
        The address is read as op-mcp reads OPENPROJECT_URL.
    --find-links DIR
        Lock op-mcp from the wheel in DIR, before it is on PyPI (the release
        dry runs). Such a lock names DIR: never ship it.
    --lock PATH
        The release's uv.lock to check against (default: the tag's for a
        released version, else the working tree's, as
        scripts/plugin_constraints.py reads it).
    --no-lock
        Write the files only (CI's template check; no network).

    uv run python scripts/build_bundle.py --check-archive FILE [--out DIR]
        Checks the packed bundle against the files in DIR: the same entries,
        byte for byte, and each under 16 KiB compressed, a precaution against
        Desktop builds that hung inflating a larger entry
        (anthropics/claude-code#67865), except uv.lock (see ARCHIVE_LIMIT).

    uv run python scripts/build_bundle.py --start DIR
        Starts the unpacked bundle in DIR as Claude Desktop does: the command
        and arguments of its manifest's mcp_config, with ${__dirname} as DIR
        (uv installs its environment on the first start). Checks that it
        prints its version, completes an MCP handshake and lists its tools
        (scripts/mcp_stdio_smoke.py), and, in its environment, the
        --check-installed below, and that the starts left uv.lock's versions
        as they were: a start that re-locks (a user's uv configuration with
        `upgrade = true`, and a package the pins miss) fails. No OpenProject
        is needed.

    uv run --directory DIR python scripts/build_bundle.py --check-installed DIR
        Run in the bundle's own environment, as Claude Desktop runs it: checks
        that it runs the Python of DIR/.python-version, and op-mcp and every
        package installed at the version in DIR/uv.lock.

The icon is landing/favicon.svg drawn at 512x512.
"""

from __future__ import annotations

import argparse
import functools
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path
from types import ModuleType
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "bundle"
DEFAULT_OUT = ROOT / "build" / "bundle"
CONSTRAINTS = ROOT / "plugins" / "op-mcp" / "constraints.txt"
PROJECT = "op-mcp"

# The template's files, copied as they are; manifest.json and pyproject.toml
# are filled in.
COPIED = (".python-version", ".mcpbignore", "icon.png", "src/op_mcp_bundle.py")
# From the repository's root: the licence of what the bundle ships.
FROM_ROOT = ("LICENSE", "NOTICE")
# What a build leaves in its directory: the files write() and lock() create,
# and the environment uv creates in .venv when --start runs the bundle.
WRITTEN = {"manifest.json", "pyproject.toml", "uv.lock", "src", *COPIED, *FROM_ROOT}
ENVIRONMENT = ".venv"
# What mcpb pack leaves out of the archive itself.
NOT_PACKED = {".mcpbignore"}
# Every entry of the archive stays under this, compressed: Desktop builds hung
# inflating larger entries on Windows (anthropics/claude-code#67865; ADR 0007,
# Consequences). uv.lock can't: it holds a hash for every file of every
# package (ADR 0007, Q3). Whether 18.x builds still need the limit is checked
# in #374.
ARCHIVE_LIMIT = 16 * 1024
OVER_THE_LIMIT = {"uv.lock"}

_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)(?:rc([1-9]\d*))?")


class BundleError(Exception):
    """The bundle can't be built or doesn't check out."""


@functools.cache
def _load(name: str) -> ModuleType:
    """A script next to this one, loaded by path (also from the bundle's own
    environment, where scripts/ isn't a package)."""
    spec = importlib.util.spec_from_file_location(
        f"_build_bundle_{name}", Path(__file__).with_name(f"{name}.py")
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up
    spec.loader.exec_module(module)
    return module


def manifest_version(version: str) -> str:
    """The manifest's semver for op-mcp's PEP 440 version: X.Y.Z as it is,
    a release candidate X.Y.ZrcN as X.Y.Z-rc.N, which semver orders before
    X.Y.Z (#286 allows no other pre-release)."""
    match = _VERSION.fullmatch(version)
    if not match:
        raise BundleError(
            f"{version} is neither a final version X.Y.Z nor a release candidate "
            "X.Y.ZrcN"
        )
    major, minor, patch, candidate = match.groups()
    return f"{major}.{minor}.{patch}" + (f"-rc.{candidate}" if candidate else "")


def project_version(root: Path = ROOT) -> str:
    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    return str(pyproject["project"]["version"])


def pins(text: str, version: str) -> dict[str, str]:
    """The dependency pins of constraints.txt, which must be for `version`."""
    stamp = _load("plugin_constraints").pinned_for(text)
    if stamp != version:
        raise BundleError(
            f"plugins/op-mcp/constraints.txt pins the dependencies of op-mcp "
            f"{stamp or 'no version'}, not {version}: pin them first "
            '(CONTRIBUTING.md, "Releasing")'
        )
    found: dict[str, str] = {}
    for line in text.splitlines():
        requirement = line.partition("#")[0].strip()
        if not requirement:
            continue
        name, equals, pin = requirement.partition("==")
        if not equals or not name.strip() or not pin.strip():
            raise BundleError(f"constraints.txt: {line!r} is not name==version")
        found[name.strip()] = pin.strip()
    if found.pop(PROJECT, None) != version:
        raise BundleError(f"constraints.txt doesn't pin op-mcp=={version}")
    return found


def _replace_once(text: str, old: str, new: str, where: str) -> str:
    if text.count(old) != 1:
        raise BundleError(f"{where}: expected {old!r} exactly once in the template")
    return text.replace(old, new)


def render_pyproject(template: str, version: str, pinned: dict[str, str]) -> str:
    text = _replace_once(
        template, 'version = "0.0.0"', f'version = "{version}"', "pyproject.toml"
    )
    text = _replace_once(
        text,
        'dependencies = ["op-mcp==0.0.0"]',
        f'dependencies = ["{PROJECT}=={version}"]',
        "pyproject.toml",
    )
    listed = "".join(f'    "{name}=={pin}",\n' for name, pin in sorted(pinned.items()))
    return _replace_once(
        text,
        "constraint-dependencies = []",
        f"constraint-dependencies = [\n{listed}]",
        "pyproject.toml",
    )


def render_manifest(template: str, version: str, url: str | None) -> str:
    manifest: dict[str, Any] = json.loads(template)
    if manifest.get("version") != "0.0.0":
        raise BundleError('manifest.json: the template\'s version must be "0.0.0"')
    manifest["version"] = manifest_version(version)
    if url is not None:
        manifest["user_config"]["openproject_url"]["default"] = url
    return json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"


def organisation_url(value: str) -> str:
    """--url, read as op-mcp reads OPENPROJECT_URL, which refuses credentials
    (#437): the bundle is shared with every member."""
    from openproject_mcp.settings import openproject_address

    try:
        return openproject_address(value).url
    except ValueError as error:
        raise BundleError(f"--url {error}") from None


def check_out(out: Path, root: Path = ROOT) -> None:
    """Refuse an --out whose emptying would lose anything: the checkout or a
    directory holding it, the template or anything inside it, and an existing
    directory that isn't an earlier build (one holding only what a build
    leaves, WRITTEN and ENVIRONMENT). Anything below build/, which git
    ignores, may be emptied. As scripts/build_site.py guards its own (#346)."""
    resolved, template = out.resolve(), (root / "bundle").resolve()
    for protected in (root.resolve(), template):
        if protected.is_relative_to(resolved):
            raise BundleError(f"--out {out} holds {protected}: refusing to empty it")
    if resolved.is_relative_to(template):
        raise BundleError(f"--out {out} is inside the template {template}")
    if not out.exists():
        return
    if not out.is_dir():
        raise BundleError(f"--out {out} is not a directory")
    scratch = (root / "build").resolve()
    if resolved != scratch and resolved.is_relative_to(scratch):
        return
    for path in out.rglob("*"):
        name = path.relative_to(out).as_posix()
        if name not in WRITTEN and name.partition("/")[0] != ENVIRONMENT:
            raise BundleError(
                f"--out {out} holds files the build doesn't write ({name}): "
                "empty it or choose another directory"
            )


def write(
    out: Path,
    *,
    version: str,
    constraints: str,
    url: str | None = None,
    root: Path = ROOT,
) -> None:
    """The bundle's files, without uv.lock, in a new or emptied `out`."""
    check_out(out, root)
    template = root / "bundle"
    python = (root / ".python-version").read_text(encoding="utf-8").strip()
    bundled = (template / ".python-version").read_text(encoding="utf-8").strip()
    if bundled != python:
        raise BundleError(
            f"bundle/.python-version is {bundled}, .python-version {python}: "
            "they move together (ADR 0007, Q2)"
        )
    pinned = pins(constraints, version)
    if out.exists():
        shutil.rmtree(out)
    (out / "src").mkdir(parents=True)
    (out / "manifest.json").write_text(
        render_manifest(
            (template / "manifest.json").read_text(encoding="utf-8"), version, url
        ),
        encoding="utf-8",
        newline="\n",
    )
    (out / "pyproject.toml").write_text(
        render_pyproject(
            (template / "pyproject.toml").read_text(encoding="utf-8"), version, pinned
        ),
        encoding="utf-8",
        newline="\n",
    )
    for name in COPIED:
        shutil.copyfile(template / name, out / name)
    for name in FROM_ROOT:
        shutil.copyfile(root / name, out / name)


def lock(out: Path, find_links: Path | None = None) -> None:
    """`uv lock` in the bundle's project. The user's uv configuration is
    ignored (--no-config); op-mcp's index entry is refreshed, so a version
    published a moment ago is found."""
    uv = shutil.which("uv")
    if uv is None:
        raise BundleError("uv: not found on PATH")
    command = [uv, "lock", "--no-config", "--refresh-package", PROJECT]
    if find_links is not None:
        command += ["--find-links", str(find_links.resolve())]
    result = subprocess.run(command, cwd=out, check=False)
    if result.returncode:
        raise BundleError(f"uv lock failed in {out} (exit {result.returncode})")


def locked_versions(lock_text: str) -> dict[str, str]:
    """Name -> version of every package in a uv.lock, but the bundle's own
    project (a virtual package)."""
    normalize = _load("plugin_constraints").normalize
    lock_data = tomllib.loads(lock_text)
    versions: dict[str, str] = {}
    for package in lock_data.get("package", []):
        source = package.get("source", {})
        if "virtual" in source or "editable" in source:
            continue
        name = normalize(package["name"])
        if versions.setdefault(name, package["version"]) != package["version"]:
            raise BundleError(f"the bundle's uv.lock holds two versions of {name}")
    return versions


def check_lock(
    bundle_lock: str,
    release_lock: str,
    version: str,
    python: str | None = None,
    find_links: bool = False,
) -> list[str]:
    """Problems with the bundle's uv.lock: every package in it must be at the
    version the release's uv.lock holds for op-mcp's runtime dependencies,
    op-mcp at `version` from PyPI (from a local wheel only with
    `find_links`)."""
    plugin_constraints = _load("plugin_constraints")
    want = plugin_constraints.runtime_pins(tomllib.loads(release_lock), python)
    got = locked_versions(bundle_lock)
    problems = []
    if got.pop(PROJECT, None) != version:
        problems.append(f"op-mcp isn't locked at {version}")
    for name, locked in sorted(got.items()):
        if name not in want:
            problems.append(f"{name} {locked}: not a dependency in the release's lock")
        elif want[name] != locked:
            problems.append(f"{name} {locked}: the release's lock has {want[name]}")
    if not find_links:
        for package in tomllib.loads(bundle_lock).get("package", []):
            registry = package.get("source", {}).get("registry")
            if registry is not None and registry != "https://pypi.org/simple":
                problems.append(f"{package['name']} comes from {registry}, not PyPI")
    return problems


def check_archive(archive: Path, out: Path) -> list[str]:
    """Problems with the packed bundle, against the built files in `out`."""
    built = {
        path.relative_to(out).as_posix(): path
        for path in sorted(out.rglob("*"))
        if path.is_file() and path.relative_to(out).as_posix() not in NOT_PACKED
    }
    problems = []
    with zipfile.ZipFile(archive) as packed:
        entries = {
            info.filename: info for info in packed.infolist() if not info.is_dir()
        }
        for name in sorted(entries.keys() - built.keys()):
            problems.append(f"{name}: in the archive, not in {out}")
        for name in sorted(built.keys() - entries.keys()):
            problems.append(f"{name}: in {out}, not in the archive")
        for name in sorted(entries.keys() & built.keys()):
            info = entries[name]
            if packed.read(name) != built[name].read_bytes():
                problems.append(f"{name}: differs from {out}")
            if info.compress_size > ARCHIVE_LIMIT and name not in OVER_THE_LIMIT:
                problems.append(
                    f"{name}: {info.compress_size} bytes compressed, over "
                    f"{ARCHIVE_LIMIT} (ARCHIVE_LIMIT)"
                )
    return problems


def check_installed(directory: Path) -> list[str]:
    """Problems with the environment this Python runs in, as the bundle in
    `directory` should have it."""
    from importlib.metadata import distributions

    normalize = _load("plugin_constraints").normalize
    problems = []
    python = (directory / ".python-version").read_text(encoding="utf-8").strip()
    running = f"{sys.version_info.major}.{sys.version_info.minor}"
    print(f"python: {sys.version.split()[0]} ({sys.executable})")
    if running != python:
        problems.append(f"runs Python {running}, not {python}")
    locked = locked_versions((directory / "uv.lock").read_text(encoding="utf-8"))
    installed = {normalize(d.metadata["Name"]): d.version for d in distributions()}
    if PROJECT not in installed:
        problems.append("op-mcp isn't installed")
    for name, version in sorted(installed.items()):
        if locked.get(name) != version:
            problems.append(
                f"{name} {version} installed, uv.lock has {locked.get(name, 'none')}"
            )
    return problems


def server_command(directory: Path) -> list[str]:
    """The command Claude Desktop runs for the bundle in `directory`: its
    manifest's mcp_config, with ${__dirname} filled in."""
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    config = manifest["server"]["mcp_config"]
    return [
        word.replace("${__dirname}", str(directory))
        for word in [config["command"], *config.get("args", [])]
    ]


def bundled_version(directory: Path) -> str:
    """The op-mcp version the bundle in `directory` installs."""
    pyproject = tomllib.loads((directory / "pyproject.toml").read_text("utf-8"))
    (requirement,) = pyproject["project"]["dependencies"]
    name, equals, version = requirement.partition("==")
    if name.strip() != PROJECT or not equals:
        raise BundleError(f"the bundle requires {requirement!r}, not op-mcp==<version>")
    return version.strip()


def moved(shipped: dict[str, str], now: dict[str, str]) -> list[str]:
    """The packages whose version in uv.lock differs between two readings."""
    return [
        f"{name}: {shipped.get(name, 'none')} -> {now.get(name, 'none')}"
        for name in sorted(shipped.keys() | now.keys())
        if shipped.get(name) != now.get(name)
    ]


def start(directory: Path) -> None:
    """Start the bundle in `directory` as Claude Desktop does, and check it."""
    directory = directory.resolve()
    lock_file = directory / "uv.lock"
    if not lock_file.is_file():
        raise BundleError(f"{directory} has no uv.lock: build it first")
    # The lock as shipped: --check-installed compares the environment with
    # the uv.lock it finds, which a start that re-locks has rewritten.
    shipped = locked_versions(lock_file.read_text(encoding="utf-8"))
    command = server_command(directory)
    # By its full path: the same uv for each start, whatever PATH the
    # bundle's environment sets for the handshake.
    command[0] = shutil.which(command[0]) or command[0]
    version = bundled_version(directory)
    uv = shutil.which("uv")
    if uv is None:
        raise BundleError("uv: not found on PATH")

    # Desktop starts it outside any virtual environment: not in this
    # script's, which `uv run` announces in VIRTUAL_ENV.
    env = {name: value for name, value in os.environ.items() if name != "VIRTUAL_ENV"}
    env["PYTHONUTF8"] = "1"  # only for what is read here: paths, on Windows

    def run(what: str, words: list[str]) -> str:
        print(f"{what}: {' '.join(words)}", flush=True)
        result = subprocess.run(
            words,
            capture_output=True,
            text=True,
            check=False,
            env=env,
            encoding="utf-8",
        )
        sys.stdout.write(result.stdout)
        sys.stderr.write(result.stderr)
        if result.returncode:
            raise BundleError(f"{what} failed (exit {result.returncode})")
        return result.stdout

    printed = run("first start", [*command, "--version"]).strip()
    if printed != f"op-mcp {version}":
        raise BundleError(f"the bundle prints {printed!r}, not 'op-mcp {version}'")
    in_bundle = [uv, "run", "--directory", str(directory), "python"]
    smoke = Path(__file__).with_name("mcp_stdio_smoke.py")
    run(
        "handshake",
        [*in_bundle, str(smoke), "--expect-version", version, "--", *command],
    )
    run("environment", [*in_bundle, __file__, "--check-installed", str(directory)])
    # By versions, not bytes: uv may rewrite the lock with the same versions.
    changed = moved(shipped, locked_versions(lock_file.read_text(encoding="utf-8")))
    if changed:
        raise BundleError(
            "the start re-locked the bundle, so its constraints didn't hold: "
            + "; ".join(changed)
        )


def _report(problems: list[str], what: str) -> int:
    if problems:
        print(f"{what}:", *problems, sep="\n  ", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(
        description=(__doc__ or "").splitlines()[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--url", help="an organisation's OpenProject address")
    parser.add_argument("--find-links", type=Path, help="lock op-mcp from this wheel")
    parser.add_argument("--lock", type=Path, help="the release's uv.lock")
    parser.add_argument("--no-lock", action="store_true", help="write the files only")
    parser.add_argument("--check-archive", type=Path, metavar="FILE")
    parser.add_argument("--check-installed", type=Path, metavar="DIR")
    parser.add_argument("--start", type=Path, metavar="DIR")
    args = parser.parse_args(argv)
    try:
        if args.start is not None:
            start(args.start)
            print(f"{args.start}: started as Claude Desktop starts it")
            return 0
        if args.check_installed is not None:
            return _report(
                check_installed(args.check_installed), "The bundle's environment"
            )
        if args.check_archive is not None:
            return _report(check_archive(args.check_archive, args.out), "The archive")
        version = project_version(root)
        url = organisation_url(args.url) if args.url is not None else None
        constraints = (root / CONSTRAINTS.relative_to(ROOT)).read_text(encoding="utf-8")
        write(args.out, version=version, constraints=constraints, url=url, root=root)
        print(f"{args.out}: op-mcp {version} ({manifest_version(version)})")
        if url is not None:
            print(f"The address filled in: {url}")
        if args.no_lock:
            return 0
        lock(args.out, args.find_links)
        found = _load("plugin_constraints").source(root, version, args.lock)
        python = found.python.strip() if found.python else None
        problems = check_lock(
            (args.out / "uv.lock").read_text(encoding="utf-8"),
            found.lock,
            version,
            python,
            find_links=args.find_links is not None,
        )
        if problems:
            return _report(problems, f"The bundle's uv.lock against {found.name}")
        print(f"{args.out}/uv.lock: every package at {found.name}'s version")
        return 0
    except BundleError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
