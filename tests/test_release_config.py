"""The release-please setup stays consistent with the package (issue #51).

release-please bumps the version from the one in its manifest and rewrites
pyproject.toml and uv.lock; if they drift apart (a hand-made `uv version`,
say), the next release would start from the wrong version or leave uv.lock
stale, and the release job's `uv sync --locked` would fail.
"""

import json
import sys
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # Python 3.10: tomli comes with pytest
    import tomli as tomllib

ROOT = Path(__file__).resolve().parent.parent


def _toml(name: str) -> dict:
    return tomllib.loads((ROOT / name).read_text(encoding="utf-8"))


def _config() -> dict:
    return json.loads((ROOT / "release-please-config.json").read_text())


def test_manifest_pyproject_and_lockfile_agree_on_the_version():
    version = _toml("pyproject.toml")["project"]["version"]
    manifest = json.loads((ROOT / ".release-please-manifest.json").read_text())
    (locked,) = [p for p in _toml("uv.lock")["package"] if p["name"] == "op-mcp"]
    assert manifest == {".": version}
    assert locked["version"] == version


def test_release_please_updates_what_the_package_uses():
    package = _config()["packages"]["."]
    assert package["release-type"] == "python"  # updates [project].version
    assert package["package-name"] == _toml("pyproject.toml")["project"]["name"]
    (lockfile,) = package["extra-files"]
    assert lockfile["path"] == "uv.lock"
    assert "op-mcp" in lockfile["jsonpath"]


def test_tags_are_plain_versions():
    """release.yml checks the tag is exactly v<version>."""
    assert _config()["include-component-in-tag"] is False
