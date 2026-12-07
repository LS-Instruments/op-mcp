"""Set a release candidate's version (#286; CONTRIBUTING.md, "Releasing").

    uv run --no-project scripts/set_version.py X.Y.ZrcN [--root DIR]

Writes the version where release-please writes a release's: `[project].version`
in pyproject.toml and the `extra-files` of release-please-config.json (op-mcp's
entry in uv.lock, the pins between the README's markers, the plugin's
plugin.json, constraints.txt and the skill's `metadata.version`), and pins
the plugin's dependencies in constraints.txt from the root's uv.lock, as the
release pull request does with scripts/plugin_constraints.py (#284): the
release build checks a candidate's pins against its tag's uv.lock too. Text
edits only: no network, standard library only (scripts/plugin_constraints.py,
beside this script, needs `packaging` only when uv.lock holds two versions of
a runtime package; without it, this script refuses such a lock).

It refuses:

- a version that is not a release candidate `X.Y.ZrcN` (N from 1; no alpha,
  beta, dev, post or local versions, no semver `X.Y.Z-rc.N`), written
  canonically (ASCII digits, no leading zeros, nothing around it), or whose
  `X.Y.Z` is not above the last release;
- a root that is not a commit of `main`: its version must be the one in
  .release-please-manifest.json (an rc version never lands on `main`);
- a root whose Release workflow predates release candidates (#286): a run on
  the candidate's tag uses the tag's own workflow, and an older one would move
  the `release` branch and mark the candidate as GitHub's latest release;
- a release-please configuration that bumps a file this script doesn't.

The Release workflow runs this script, from the candidate's parent commit, to
check that the candidate is that commit plus its version and nothing else
(scripts/release_checks.py).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
import tomllib
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parent.parent

# Canonical versions only, as uv and PyPI write them: ASCII digits, no leading
# zeros, the whole string (`fullmatch`; `$` would also let a final newline
# through). Another spelling of the same version would name other tags.
NUMBER = r"(0|[1-9][0-9]*)"
FINAL = re.compile(rf"{NUMBER}\.{NUMBER}\.{NUMBER}")
CANDIDATE = re.compile(rf"{NUMBER}\.{NUMBER}\.{NUMBER}rc([1-9][0-9]*)")

# The step of .github/workflows/release.yml that tells release candidates from
# final releases: a base without it can't publish a candidate safely.
RELEASE_WORKFLOW = ".github/workflows/release.yml"
RC_STEP = "name: Final release or release candidate"

PYPROJECT = "pyproject.toml"
LOCK = "uv.lock"
PLUGIN_JSON = "plugins/op-mcp/.claude-plugin/plugin.json"
CONSTRAINTS = "plugins/op-mcp/constraints.txt"
# release-please's generic updater: lines marked x-release-please-version, and
# the lines between x-release-please-start-version and x-release-please-end.
GENERIC = (
    "README.md",
    CONSTRAINTS,
    "plugins/op-mcp/skills/openproject-project-management/SKILL.md",
)
FILES = (PYPROJECT, LOCK, PLUGIN_JSON, *GENERIC)

INLINE = "x-release-please-version"
BLOCK_START = "x-release-please-start-version"
BLOCK_END = "x-release-please-end"
# What the generic updater takes for a version: three numbers, as a word.
VERSION_TEXT = re.compile(r"(?<![\w.])\d+\.\d+\.\d+(?:rc\d+)?(?![\w.])")


class Refused(Exception):
    """The version or the root can't be used; the message says why."""


def release(version: str) -> tuple[int, int, int]:
    match = FINAL.fullmatch(version) or CANDIDATE.fullmatch(version)
    if not match:
        raise Refused(f"{version!r} is not a version X.Y.Z or X.Y.ZrcN.")
    return int(match[1]), int(match[2]), int(match[3])


def _read(root: Path, name: str) -> str:
    try:
        return (root / name).read_bytes().decode("utf-8")
    except FileNotFoundError:
        raise Refused(f"{name} is missing under {root}.") from None


def _replace_once(text: str, pattern: str, new: str, name: str) -> str:
    found = re.findall(pattern, text, flags=re.M)
    if len(found) != 1:
        raise Refused(f"{name}: expected one version to set, found {len(found)}.")
    return re.sub(pattern, new, text, count=1, flags=re.M)


def _generic(text: str, old: str, new: str, name: str) -> str:
    lines = text.split("\n")
    depth = 0
    replaced = 0
    for i, line in enumerate(lines):
        if BLOCK_START in line:
            depth += 1
            continue
        if BLOCK_END in line:
            depth -= 1
            continue
        if depth not in (0, 1):
            raise Refused(f"{name}: release-please markers must not nest.")
        if not (depth or INLINE in line):
            continue
        for version in VERSION_TEXT.findall(line):
            if version != old:
                raise Refused(
                    f"{name}, line {i + 1}: {version} is not the current "
                    f"version {old}; release-please would rewrite it."
                )
        lines[i], count = VERSION_TEXT.subn(new, line)
        replaced += count
    if depth:
        raise Refused(f"{name}: a release-please block is not closed.")
    if not replaced:
        raise Refused(f"{name}: no version to set.")
    return "\n".join(lines)


def plan(root: Path, version: str) -> dict[str, str]:
    """The new text of each file, by its path under root."""
    if not CANDIDATE.fullmatch(version):
        raise Refused(
            f"{version!r} is not a release candidate X.Y.ZrcN "
            "(PEP 440, rc only, N from 1)."
        )
    manifest = json.loads(_read(root, ".release-please-manifest.json"))
    old = manifest.get(".") if isinstance(manifest, dict) else None
    if not isinstance(old, str) or not FINAL.fullmatch(old):
        raise Refused(".release-please-manifest.json has no final version for '.'.")
    current = tomllib.loads(_read(root, PYPROJECT))["project"]["version"]
    if current != old:
        raise Refused(
            f"pyproject.toml has {current}, the manifest {old}: start from a "
            "commit of main, whose version is its last release."
        )
    if release(version) <= release(old):
        raise Refused(f"{version} is not above the last release, {old}.")
    if RC_STEP not in _read(root, RELEASE_WORKFLOW):
        raise Refused(
            f"{RELEASE_WORKFLOW} predates release candidates (#286): start "
            "from a newer commit of main."
        )
    config = json.loads(_read(root, "release-please-config.json"))
    extra = {f["path"] for f in config["packages"]["."]["extra-files"]}
    if extra != set(FILES) - {PYPROJECT}:
        raise Refused(
            "release-please-config.json's extra-files are not the files this "
            f"script sets: {sorted(extra ^ (set(FILES) - {PYPROJECT}))}."
        )

    esc = re.escape(old)
    texts = {name: _read(root, name) for name in FILES}
    new = {
        PYPROJECT: _replace_once(
            texts[PYPROJECT],
            rf'^version = "{esc}"$',
            f'version = "{version}"',
            PYPROJECT,
        ),
        LOCK: _replace_once(
            texts[LOCK],
            rf'^(\[\[package\]\]\nname = "op-mcp"\nversion = )"{esc}"$',
            rf'\g<1>"{version}"',
            LOCK,
        ),
    }
    if json.loads(texts[PLUGIN_JSON]).get("version") != old:
        raise Refused(f"{PLUGIN_JSON}: its version is not {old}.")
    new[PLUGIN_JSON] = _replace_once(
        texts[PLUGIN_JSON],
        rf'^  "version": "{esc}",$',
        f'  "version": "{version}",',
        PLUGIN_JSON,
    )
    for name in GENERIC:
        new[name] = _generic(texts[name], old, version, name)
    # The whole file, as scripts/plugin_constraints.py writes it on the
    # release pull request; the generic update above still checks its
    # release-please marker.
    new[CONSTRAINTS] = _pinned(root, version, new[LOCK])
    return new


def _plugin_constraints() -> ModuleType:
    """scripts/plugin_constraints.py beside this script: the same commit's."""
    path = Path(__file__).resolve().parent / "plugin_constraints.py"
    spec = importlib.util.spec_from_file_location("_set_version_pins", path)
    if spec is None or spec.loader is None or not path.is_file():
        raise Refused(f"{path} is missing: it pins the plugin's dependencies.")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up
    spec.loader.exec_module(module)
    return module


def _pinned(root: Path, version: str, lock: str) -> str:
    """constraints.txt for `version`, its dependencies pinned from `lock`."""
    pins = _plugin_constraints()
    try:
        python = _read(root, ".python-version").strip()
    except Refused:
        python = None
    try:
        return pins.render(version, pins.runtime_pins(tomllib.loads(lock), python))
    except (pins.LockError, ImportError) as error:
        raise Refused(f"{CONSTRAINTS}: can't pin from {LOCK}: {error}") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("version", help="the release candidate, X.Y.ZrcN")
    parser.add_argument(
        "--root", type=Path, default=ROOT, help="the checkout to change"
    )
    args = parser.parse_args(argv)
    try:
        texts = plan(args.root, args.version)
    except Refused as refused:
        print(f"set_version: {refused}", file=sys.stderr)
        return 1
    for name, text in texts.items():
        (args.root / name).write_bytes(text.encode("utf-8"))
        print(f"{name}: {args.version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
