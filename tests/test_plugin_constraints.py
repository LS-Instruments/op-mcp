"""The plugin installs op-mcp with the dependencies of its release's uv.lock (#284).

ADR 0001, decision 7: plugins/op-mcp/constraints.txt pins op-mcp and every
package it needs at run time, at the versions that release's uv.lock holds,
so a plugin install gets the same versions as the Docker image.
scripts/plugin_constraints.py writes the file. Its `--check`, in CI's "Lint
and type check" job (which has the release tags) and in the release build,
compares the file with the lock of the version it pins: the tag's for a
released version, the working tree's on the release pull request. These
tests need no tags and no network: they check the file's shape, the stamp
that fails a release pull request until its dependencies are pinned, and the
script itself.
"""

import importlib.util
import shutil
import subprocess
import sys
import textwrap
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CONSTRAINTS = ROOT / "plugins" / "op-mcp" / "constraints.txt"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
    "project"
]["version"]
PYTHON = (ROOT / ".python-version").read_text(encoding="utf-8").strip()

_spec = importlib.util.spec_from_file_location(
    "plugin_constraints", ROOT / "scripts" / "plugin_constraints.py"
)
assert _spec and _spec.loader
plugin_constraints = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = plugin_constraints  # dataclasses look their module up
_spec.loader.exec_module(plugin_constraints)


def _pins(text: str) -> list[str]:
    return [line for line in text.splitlines() if line and not line.startswith("#")]


# --- the committed file -------------------------------------------------------


def test_the_dependencies_are_pinned_for_this_version():
    """Fails on a release pull request until its dependencies are pinned:
    release-please bumps the version and the op-mcp line, not the stamp."""
    pinned = plugin_constraints.pinned_for(CONSTRAINTS.read_text(encoding="utf-8"))
    assert pinned == VERSION, (
        f"constraints.txt pins the dependencies of op-mcp {pinned}, not {VERSION}: "
        "on the release pull request's branch, run `uv run python "
        "scripts/plugin_constraints.py` and push (CONTRIBUTING.md, Releasing)"
    )


def test_the_file_is_as_the_script_writes_it():
    """No hand edits to its form: the same pins, rendered again, give the same
    file. Whether they are the lock's is the `--check` in CI."""
    text = CONSTRAINTS.read_text(encoding="utf-8")
    pins = _pins(text)
    assert pins[0] == f"op-mcp=={VERSION}  # x-release-please-version"
    deps = dict(pin.split("==", 1) for pin in pins[1:])
    assert len(deps) == len(pins) - 1, "a package is pinned twice"
    # Rendered with the stamp's version, then the op-mcp line release-please
    # bumps: on a release pull request only the test above fails.
    stamp = plugin_constraints.pinned_for(text)
    rendered = plugin_constraints.render(stamp, deps)
    assert text == rendered.replace(f"op-mcp=={stamp}  #", f"op-mcp=={VERSION}  #", 1)
    assert list(deps) == sorted(deps)
    assert all(plugin_constraints.normalize(name) == name for name in deps)
    assert "op-mcp" not in deps


# --- the walk over uv.lock ----------------------------------------------------


@pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv")
def test_the_walk_finds_what_uv_export_does():
    """The packages and versions of the export the audit checks (audit.yml),
    without its markers. Should uv.lock fork a runtime package, the walk keeps
    the plugin's Python's version and may leave out what only the other
    version needs."""
    exported = subprocess.run(
        [
            "uv", "export", "--frozen", "--no-dev", "--no-emit-project",
            "--no-hashes", "--no-header", "--no-annotate",
            "--format", "requirements.txt",
        ],
        cwd=ROOT, capture_output=True, text=True, check=True,encoding="utf-8").stdout  # fmt: skip
    from_uv: dict[str, set[str]] = {}
    for line in exported.splitlines():
        name, version = line.split(";")[0].strip().split("==")
        from_uv.setdefault(plugin_constraints.normalize(name), set()).add(version)
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    pins = plugin_constraints.runtime_pins(lock, PYTHON)
    assert set(pins) <= set(from_uv)
    assert all(pins[name] in from_uv[name] for name in pins)
    if all(len(versions) == 1 for versions in from_uv.values()):
        assert set(pins) == set(from_uv)


def _lock(body: str) -> dict:
    return tomllib.loads("version = 1\nrevision = 3\n" + textwrap.dedent(body))


ROOT_PACKAGE = """
[[package]]
name = "op-mcp"
version = "9.9.9"
source = { editable = "." }
dependencies = [{ name = "a" }]
[package.optional-dependencies]
dev = [{ name = "devtool" }]
[package.dev-dependencies]
audit = [{ name = "auditor" }]
[[package]]
name = "devtool"
version = "6.0"
[[package]]
name = "auditor"
version = "7.0"
"""


def test_runtime_only_with_extras_and_markers():
    lock = _lock(
        ROOT_PACKAGE
        + """
    [[package]]
    name = "a"
    version = "1.0"
    dependencies = [
        { name = "B_pkg", extra = ["fast"] },
        { name = "winonly", marker = "sys_platform == 'win32'" },
    ]
    [[package]]
    name = "b-pkg"
    version = "2.0"
    [package.optional-dependencies]
    fast = [{ name = "c" }]
    slow = [{ name = "never" }]
    [[package]]
    name = "c"
    version = "3.0"
    [[package]]
    name = "winonly"
    version = "4.0"
    [[package]]
    name = "never"
    version = "5.0"
    """
    )
    assert plugin_constraints.runtime_pins(lock) == {
        "a": "1.0",
        "b-pkg": "2.0",
        "c": "3.0",
        "winonly": "4.0",
    }


def _forked(marker_1: str, marker_2: str) -> dict:
    return _lock(
        ROOT_PACKAGE
        + f"""
    [[package]]
    name = "a"
    version = "1.0"
    dependencies = [
        {{ name = "x", version = "1", marker = "{marker_1}" }},
        {{ name = "x", version = "2", marker = "{marker_2}" }},
    ]
    [[package]]
    name = "x"
    version = "1"
    [[package]]
    name = "x"
    version = "2"
    dependencies = [{{ name = "only-for-x2" }}]
    [[package]]
    name = "only-for-x2"
    version = "8.0"
    """
    )


def test_a_fork_by_python_takes_the_plugins_python():
    """uv.lock forks at the next Python (python_full_version >= '3.15' in
    its resolution-markers); the plugin always runs .python-version's."""
    lock = _forked("python_full_version < '3.15'", "python_full_version >= '3.15'")
    assert plugin_constraints.runtime_pins(lock, "3.14") == {"a": "1.0", "x": "1"}
    assert plugin_constraints.runtime_pins(lock, "3.15") == {
        "a": "1.0",
        "only-for-x2": "8.0",
        "x": "2",
    }


@pytest.mark.parametrize(
    ("marker_1", "marker_2", "python"),
    [
        ("sys_platform == 'win32'", "sys_platform != 'win32'", "3.14"),
        ("python_full_version < '3.14.5'", "python_full_version >= '3.14.5'", "3.14"),
        ("python_full_version < '3.15'", "python_full_version >= '3.15'", None),
    ],
    ids=["by-platform", "by-patch-release", "no-python"],
)
def test_a_fork_one_constraint_cant_pin_is_refused(marker_1, marker_2, python):
    with pytest.raises(plugin_constraints.LockError):
        plugin_constraints.runtime_pins(_forked(marker_1, marker_2), python)


def test_another_lock_format_is_refused():
    lock = _lock(ROOT_PACKAGE)
    lock["version"] = 2
    with pytest.raises(plugin_constraints.LockError, match="format version 2"):
        plugin_constraints.runtime_pins(lock)


# --- the script, in a repository of its own ---------------------------------------


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
         "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
        cwd=root, capture_output=True, text=True, check=True,encoding="utf-8").stdout  # fmt: skip


def _project(root: Path, version: str, a: str) -> None:
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "op-mcp"\nversion = "{version}"\n', encoding="utf-8"
    )
    (root / "uv.lock").write_text(
        "version = 1\n"
        + ROOT_PACKAGE.replace('version = "9.9.9"', f'version = "{version}"')
        + f'[[package]]\nname = "a"\nversion = "{a}"\n',
        encoding="utf-8",
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """op-mcp 1.0.0 released (tagged) with a==1.0."""
    if shutil.which("git") is None:
        pytest.skip("needs git")
    (tmp_path / "plugins" / "op-mcp").mkdir(parents=True)
    (tmp_path / ".python-version").write_text("3.14\n", encoding="utf-8")
    _project(tmp_path, "1.0.0", "1.0")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "1.0.0")
    _git(tmp_path, "tag", "v1.0.0")
    return tmp_path


def _pinned(root: Path) -> list[str]:
    return _pins((root / plugin_constraints.CONSTRAINTS).read_text(encoding="utf-8"))


def test_a_released_version_keeps_its_tags_pins(repo: Path, capsys):
    """Between releases uv.lock moves on: the pins stay the tag's, and writing
    the file again, as `--check`'s message says, writes them back."""
    _project(repo, "1.0.0", "1.1")  # a lock refresh on main
    assert plugin_constraints.main([], root=repo) == 0
    assert _pinned(repo) == ["op-mcp==1.0.0  # x-release-please-version", "a==1.0"]
    assert plugin_constraints.main(["--check"], root=repo) == 0
    assert "v1.0.0's uv.lock" in capsys.readouterr().out


def test_the_release_pull_request_pins_its_own_lock(repo: Path, capsys):
    assert plugin_constraints.main([], root=repo) == 0
    _project(repo, "1.1.0", "1.1")  # release-please bumps the version
    assert plugin_constraints.main(["--check"], root=repo) == 1
    out = capsys.readouterr()
    assert "+a==1.1" in out.out
    assert "+# Dependencies pinned for op-mcp 1.1.0" in out.out
    assert "release pull request" in out.err
    assert plugin_constraints.main([], root=repo) == 0
    assert _pinned(repo) == ["op-mcp==1.1.0  # x-release-please-version", "a==1.1"]
    assert plugin_constraints.main(["--check"], root=repo) == 0


def test_a_hand_edit_fails_the_check(repo: Path, capsys):
    assert plugin_constraints.main([], root=repo) == 0
    path = repo / plugin_constraints.CONSTRAINTS
    path.write_text(
        path.read_text(encoding="utf-8").replace("a==1.0", "a==1.1"), encoding="utf-8"
    )
    assert plugin_constraints.main(["--check"], root=repo) == 1
    assert "-a==1.1" in capsys.readouterr().out


def test_an_explicit_lock_wins(repo: Path, tmp_path_factory):
    """The release build passes the tag's own uv.lock."""
    other = tmp_path_factory.mktemp("other") / "uv.lock"
    other.write_text(
        (repo / "uv.lock").read_text(encoding="utf-8").replace('"1.0"\n', '"2.0"\n'),
        encoding="utf-8",
    )
    assert plugin_constraints.main(["--lock", str(other)], root=repo) == 0
    assert _pinned(repo)[1:] == ["a==2.0"]


def test_without_the_tags_it_refuses(repo: Path, capsys):
    _git(repo, "tag", "-d", "v1.0.0")
    assert plugin_constraints.main(["--check"], root=repo) == 2
    assert "git fetch --tags" in capsys.readouterr().err


def test_the_plugins_pins_dont_block_a_pull_request_that_cant_change_them():
    """Only the release pull request changes the pins (--check holds every
    other one to the last release's lock), so on any other pull request a
    finding in them is a warning: failing "Audit result" there would block
    the lock refresh that fixes the advisory. Nightly, on demand, in the
    release build and on the release pull request it fails the audit."""
    audit = (ROOT / ".github" / "workflows" / "audit.yml").read_text(encoding="utf-8")
    assert (
        "PLUGIN_BLOCKS: ${{ github.event_name != 'pull_request' || "
        "startsWith(github.head_ref, 'release-please--') }}"
    ) in audit
    plugin_run = audit[audit.index('-r "$RUNNER_TEMP/plugin.txt"') :]
    assert (
        'if [ "$PLUGIN_BLOCKS" = true ]; then\n                status=1' in plugin_run
    )
    assert "::warning" in plugin_run.split('exit "$status"')[0]
