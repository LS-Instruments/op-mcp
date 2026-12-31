"""The release-please setup stays consistent with the package (issue #51).

release-please bumps the version from the one in its manifest and rewrites
pyproject.toml and uv.lock; if they drift apart (a hand-made `uv version`,
say), the next release would start from the wrong version or leave uv.lock
stale, and the release job's `uv sync --locked` would fail.
"""

import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _toml(name: str) -> dict:
    return tomllib.loads((ROOT / name).read_text(encoding="utf-8"))


def _config() -> dict:
    return json.loads((ROOT / "release-please-config.json").read_text(encoding="utf-8"))


def _release(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.match(r"(\d+)\.(\d+)\.(\d+)", version).groups())


def test_manifest_pyproject_and_lockfile_agree_on_the_version():
    """On main the manifest holds the version. A release candidate's commit
    (#286, scripts/set_version.py) sets X.Y.ZrcN above it and leaves the
    manifest, which is release-please's, at the last release."""
    version = _toml("pyproject.toml")["project"]["version"]
    manifest = json.loads(
        (ROOT / ".release-please-manifest.json").read_text(encoding="utf-8")
    )
    assert list(manifest) == ["."]
    released = manifest["."]
    (locked,) = [p for p in _toml("uv.lock")["package"] if p["name"] == "op-mcp"]
    assert locked["version"] == version
    if re.fullmatch(r"\d+\.\d+\.\d+rc[1-9]\d*", version):
        assert _release(version) > _release(released)
    else:
        assert version == released


def test_release_please_updates_what_the_package_uses():
    package = _config()["packages"]["."]
    assert package["release-type"] == "python"  # updates [project].version
    assert package["package-name"] == _toml("pyproject.toml")["project"]["name"]
    extra = {f["path"]: f for f in package["extra-files"]}
    # The plugin's files: tests/test_plugin_version.py (#185).
    plugin = {
        "plugins/op-mcp/.claude-plugin/plugin.json",
        "plugins/op-mcp/constraints.txt",
        "plugins/op-mcp/skills/openproject-project-management/SKILL.md",
    }
    assert set(extra) == {"uv.lock", "README.md"} | plugin
    assert "op-mcp" in extra["uv.lock"]["jsonpath"]
    assert extra["README.md"]["type"] == "generic"


def test_readme_pins_the_current_version():
    """The README's pinned examples (uvx op-mcp==X) sit between release-please
    markers, so each release PR bumps them; outside the markers a pin would go
    stale (issue #205)."""
    version = _toml("pyproject.toml")["project"]["version"]
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    start, end = "x-release-please-start-version", "x-release-please-end"
    assert readme.count(start) == readme.count(end) > 0
    inside, outside, depth = [], [], 0
    for line in readme.splitlines():
        if start in line:
            depth += 1
        elif end in line:
            depth -= 1
        else:
            (inside if depth else outside).append(line)
        assert depth in (0, 1), "release-please markers must not nest"
    pins = re.findall(r"op-mcp==([0-9][^\s\"`]*)", "\n".join(inside))
    assert pins and set(pins) == {version}
    assert not re.search(r"op-mcp==[0-9]", "\n".join(outside))


def test_tags_are_plain_versions():
    """release.yml checks the tag is exactly v<version>."""
    assert _config()["include-component-in-tag"] is False


def test_release_please_reads_every_commit_of_a_release():
    """release-please reads only `commit-search-depth` commits back from main
    (default 500). 2.0.0 had 958 since 1.1.0, and its notes lost the 42
    oldest releasable ones (#526). scripts/release_checks.py checks the notes
    on the release pull request; this keeps the depth far above a release."""
    assert _config()["commit-search-depth"] >= 2000
