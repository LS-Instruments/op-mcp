"""The release setup as a commit of main has it, for the stand-in
repositories of the release tests (tests/test_release_candidates.py,
tests/test_release_candidate_script.py).

The copy is at BASE, whatever this checkout's version is: the tests prepare
fixed candidates (2.0.0rcN) that must stay above the stand-in's last release,
on main, on the release pull request and after the release (#516).
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ".release-please-manifest.json"

# The stand-in repository's last release.
BASE = "1.1.0"


def copy(root: Path, names: list[str], set_version: ModuleType) -> None:
    """Copy names from this checkout under root, at BASE. In a release
    candidate's own build this checkout is at X.Y.ZrcN: back to the
    manifest's version first."""
    current = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]["version"]
    released = json.loads((ROOT / MANIFEST).read_text(encoding="utf-8"))["."]
    for name in names:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        text = (ROOT / name).read_bytes().decode()
        if name in set_version.FILES and current != released:
            text = text.replace(current, released)
        (root / name).write_bytes(text.encode())
    if released != BASE:
        _rebase(root, names, set_version, released)


def _rebase(root: Path, names: list[str], set_version: ModuleType, old: str) -> None:
    """Move the copied files from old to BASE where set_version.py writes a
    version, with its patterns, and the manifest with them."""
    esc = re.escape(old)
    patterns = {
        set_version.PYPROJECT: (rf'^version = "{esc}"$', f'version = "{BASE}"'),
        set_version.LOCK: (
            rf'^(\[\[package\]\]\nname = "op-mcp"\nversion = )"{esc}"$',
            rf'\g<1>"{BASE}"',
        ),
        set_version.PLUGIN_JSON: (
            rf'^  "version": "{esc}",$',
            f'  "version": "{BASE}",',
        ),
    }
    for name in names:
        if name not in set_version.FILES:
            continue
        path = root / name
        text = path.read_bytes().decode()
        if name in patterns:
            pattern, new = patterns[name]
            text = set_version._replace_once(text, pattern, new, name)
        else:
            text = set_version._generic(text, old, BASE, name)
        path.write_bytes(text.encode())
    if MANIFEST in names:
        manifest = root / MANIFEST
        data = json.loads(manifest.read_text(encoding="utf-8"))
        manifest.write_text(
            manifest.read_text(encoding="utf-8").replace(
                json.dumps(data["."]), json.dumps(BASE), 1
            ),
            encoding="utf-8",
            newline="\n",
        )
