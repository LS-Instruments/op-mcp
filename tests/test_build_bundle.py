"""The Claude Desktop extension: bundle/ and scripts/build_bundle.py (#203).

ADR 0007: a `uv` bundle (manifest 0.4) that Claude Desktop installs from
PyPI, with Python and the dependencies pinned as the release pins them, the
settings the plugin has, named op-mcp. The Release workflow builds it with
the script and packs it with the pinned mcpb CLI. These tests need no
network: `uv lock` is left out, and the lock checks run on small locks.
"""

import importlib.util
import json
import os
import re
import shutil
import struct
import sys
import tomllib
import zipfile
from importlib.metadata import distributions
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "bundle"
PYTHON = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
    "project"
]["version"]


def _script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up
    spec.loader.exec_module(module)
    return module


build_bundle = _script("build_bundle")
plugin_constraints = _script("plugin_constraints")


def _manifest() -> dict:
    return json.loads((TEMPLATE / "manifest.json").read_text(encoding="utf-8"))


def _constraints(version: str, pins: dict[str, str] | None = None) -> str:
    return plugin_constraints.render(version, pins or {"aiohttp": "3.14.5"})


# --- the template ---------------------------------------------------------------


def test_the_manifest_is_a_uv_bundle_desktop_can_start_frozen():
    """Manifest 0.4, the only version with the `uv` type. `mcp_config` runs
    the entry point with `uv run --directory ${__dirname}` and nothing else:
    no --python, no UV_ variable, so Claude Desktop can add --frozen (ADR
    0007, Context and Q2)."""
    manifest = _manifest()
    assert manifest["manifest_version"] == "0.4"
    server = manifest["server"]
    assert server["type"] == "uv"
    entry = server["entry_point"]
    assert (TEMPLATE / entry).is_file()
    config = server["mcp_config"]
    assert config["command"] == "uv"
    assert config["args"] == ["run", "--directory", "${__dirname}", entry]
    assert not any(name.startswith("UV_") for name in config["env"])
    assert config["env"] == {
        "OPENPROJECT_URL": "${user_config.openproject_url}",
        "OPENPROJECT_API_KEY": "${user_config.openproject_api_key}",
    }
    assert "platform_overrides" not in config


def test_the_names_are_the_contracts():
    """`name` (organisations update by it), `display_name` (the tools'
    prefix, mcp__op-mcp__<tool>) and the settings' keys (the plugin's) are
    under semver: renaming one is breaking (ADR 0007, Q8 and Q13;
    docs/versioning.md)."""
    manifest = _manifest()
    assert manifest["name"] == "op-mcp"
    assert manifest["display_name"] == "op-mcp"
    assert set(manifest["user_config"]) == {"openproject_url", "openproject_api_key"}
    plugin = json.loads(
        (ROOT / "plugins" / "op-mcp" / ".claude-plugin" / "plugin.json").read_text(
            encoding="utf-8"
        )
    )
    assert set(manifest["user_config"]) == set(plugin["userConfig"])


def test_the_settings_dialog_has_203s_texts():
    """#203 point 1's titles and descriptions, the address's as the
    maintainers decided on #203 (comment 7462552971): it promises no more
    than settings.OPENPROJECT_PAGE_PATHS cut; the token masked and kept in
    the system's store; both required; no address filled in (only an
    organisation's bundle has one, --url)."""
    url = _manifest()["user_config"]["openproject_url"]
    key = _manifest()["user_config"]["openproject_api_key"]
    assert url == {
        "type": "string",
        "title": "OpenProject address",
        "description": "Your OpenProject's address, e.g. "
        "https://openproject.example.com. One copied from a project, a work "
        "package, My page, an admin or an API page is cut back to it; from any "
        "other page, enter just that address.",
        "required": True,
    }
    assert key == {
        "type": "string",
        "title": "OpenProject API token",
        "description": "Your personal token. To create one, open <your "
        "OpenProject address>/my/access_tokens, click + API token, give it a "
        'name such as "Claude on my PC" and copy it. OpenProject shows it '
        "only once.",
        "required": True,
        "sensitive": True,
    }


def test_the_platforms_are_windows_and_macos():
    """Linux after a test on Desktop's Linux beta (ADR 0007, Q14)."""
    assert _manifest()["compatibility"]["platforms"] == ["darwin", "win32"]


# --- the oldest Claude Desktop (#462) -------------------------------------------

DESKTOP_VERSIONS = ROOT / "tests" / "desktop_versions.toml"
# A semver version without pre-release or build part, as Desktop numbers its
# releases (18.57950.2).
_SEMVER = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")
_COMPARATOR = re.compile(r"(>=|<=|>|<|=)?(\S+)")
_COMPARE = {
    ">=": lambda a, b: a >= b,
    "<=": lambda a, b: a <= b,
    ">": lambda a, b: a > b,
    "<": lambda a, b: a < b,
    "=": lambda a, b: a == b,
}


def _semver(text: str) -> tuple[int, int, int]:
    match = _SEMVER.fullmatch(text)
    if not match:
        raise ValueError(f"{text!r} is not a version MAJOR.MINOR.PATCH")
    major, minor, patch = match.groups()
    return int(major), int(minor), int(patch)


def _semver_range(text: str) -> list[list[tuple[str, tuple[int, int, int]]]]:
    """The comparator sets of a semver range, which the MCPB spec makes
    `claude_desktop` (MANIFEST.md, "Compatibility"); mcpb 2.1.2's `validate`
    checks only that it is a string. npm semver's grammar: sets joined by
    `||`, comparators in a set by spaces. Only plain comparators on full
    versions: a caret, tilde, x-range or hyphen range is refused, not
    misread."""
    sets = []
    for part in text.split("||"):
        if not part.split():
            raise ValueError(f"{text!r} has an empty comparator set")
        comparators = []
        for comparator in part.split():
            match = _COMPARATOR.fullmatch(comparator)
            assert match
            operator, version = match.groups()
            comparators.append((operator or "=", _semver(version)))
        sets.append(comparators)
    return sets


def _satisfies(version: str, semver_range: str) -> bool:
    found = _semver(version)
    return any(
        all(_COMPARE[operator](found, bound) for operator, bound in comparators)
        for comparators in _semver_range(semver_range)
    )


def _desktops_passed() -> dict[str, str]:
    """The Desktop version each release candidate's client check passed on."""
    entries = tomllib.loads(DESKTOP_VERSIONS.read_text("utf-8"))["passed"]
    candidates = [entry["candidate"] for entry in entries]
    assert len(set(candidates)) == len(candidates), "a candidate is listed twice"
    for entry in entries:
        assert re.fullmatch(r"\d+\.\d+\.\d+rc[1-9]\d*", entry["candidate"]), entry
        assert entry["results"].startswith(
            "https://github.com/LS-Instruments/op-mcp/issues/"
        ), entry
    return {entry["candidate"]: entry["desktop"] for entry in entries}


@pytest.mark.parametrize(
    ("version", "semver_range", "expected"),
    [
        ("18.57950.2", ">=18.57950.2", True),
        ("18.57950.1", ">=18.57950.2", False),
        ("18.100000.0", ">=18.57950.2", True),
        ("19.0.0", ">=18.57950.2 <19.0.0", False),
        ("19.0.0", "<18.0.0 || >=19.0.0", True),
        ("18.1.0", "18.1.0", True),
    ],
)
def test_the_range_check_compares_versions_by_number(version, semver_range, expected):
    assert _satisfies(version, semver_range) is expected


@pytest.mark.parametrize(
    "semver_range",
    ["", "^18.0.0", "~18.1.0", ">=18", "18.x", "18.0.0 - 19.0.0", ">=018.1.0", "||"],
)
def test_the_range_check_refuses_what_it_cant_read(semver_range):
    with pytest.raises(ValueError):
        _semver_range(semver_range)


def test_the_desktop_floor_is_a_semver_range():
    _semver_range(_manifest()["compatibility"]["claude_desktop"])


def test_every_desktop_a_candidate_passed_on_is_in_the_range():
    """Desktop refuses to install an extension whose range leaves it out, so
    the range must keep every version a client check passed on."""
    semver_range = _manifest()["compatibility"]["claude_desktop"]
    passed = _desktops_passed()
    assert passed
    outside = {c: v for c, v in passed.items() if not _satisfies(v, semver_range)}
    assert not outside, f"{semver_range} leaves out Desktop versions that passed"


def test_the_floor_is_the_oldest_desktop_a_candidate_passed_on():
    """No older Desktop has been checked, so none is claimed. A later
    candidate adds a newer version and leaves the floor; raising it is a
    release note, not a breaking change (docs/versioning.md)."""
    oldest = min(_desktops_passed().values(), key=_semver)
    assert _manifest()["compatibility"]["claude_desktop"] == f">={oldest}"


def test_the_template_version_is_a_placeholder():
    """The release fills it in (no release-please file, ADR 0007, Q6)."""
    assert _manifest()["version"] == "0.0.0"
    pyproject = tomllib.loads((TEMPLATE / "pyproject.toml").read_text("utf-8"))
    assert pyproject["project"]["version"] == "0.0.0"
    assert pyproject["project"]["dependencies"] == ["op-mcp==0.0.0"]
    assert pyproject["tool"]["uv"] == {"package": False, "constraint-dependencies": []}


def test_the_icon_is_a_small_png():
    data = (TEMPLATE / _manifest()["icon"]).read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    assert struct.unpack(">II", data[16:24]) == (512, 512)
    assert len(data) < build_bundle.ARCHIVE_LIMIT


def test_the_entry_point_runs_op_mcp():
    source = (TEMPLATE / _manifest()["server"]["entry_point"]).read_text("utf-8")
    assert "from openproject_mcp.cli import main" in source
    assert "sys.exit(main())" in source


def test_no_address_or_key_in_the_template():
    """No organisation's details in this public repository (CLAUDE.md)."""
    for path in TEMPLATE.rglob("*"):
        if path.is_file() and path.suffix != ".png":
            text = path.read_text(encoding="utf-8")
            for host in ("https://", "http://"):
                for line in text.splitlines():
                    if host in line:
                        assert (
                            "example.com" in line
                            or "github.com/LS-Instruments" in line
                            or "ls-instruments.github.io" in line
                        ), (path, line)


# --- versions -------------------------------------------------------------------


@pytest.mark.parametrize(
    "version,semver",
    [
        ("2.0.0", "2.0.0"),
        ("2.0.0rc1", "2.0.0-rc.1"),
        ("2.10.3rc12", "2.10.3-rc.12"),
    ],
)
def test_the_manifest_version_is_semver(version, semver):
    """A candidate X.Y.ZrcN is X.Y.Z-rc.N, which semver orders before X.Y.Z
    (ADR 0007, Q6)."""
    assert build_bundle.manifest_version(version) == semver


@pytest.mark.parametrize(
    "version", ["2.0.0a1", "2.0.0rc0", "2.0", "2.0.0.post1", "2.0.0.dev1", "v2.0.0"]
)
def test_other_versions_are_refused(version):
    with pytest.raises(build_bundle.BundleError, match="neither"):
        build_bundle.manifest_version(version)


# --- writing the bundle ---------------------------------------------------------


def test_the_bundle_pins_the_release(tmp_path):
    """op-mcp at the release's version, and every pin of the plugin's
    constraints as constraint-dependencies (ADR 0007, Q3)."""
    pins = {"aiohttp": "3.14.5", "pywin32": "311", "fastmcp": "4.0.1"}
    out = tmp_path / "bundle"
    build_bundle.write(
        out, version="2.0.0rc1", constraints=_constraints("2.0.0rc1", pins)
    )
    manifest = json.loads((out / "manifest.json").read_text("utf-8"))
    assert manifest["version"] == "2.0.0-rc.1"
    assert "default" not in manifest["user_config"]["openproject_url"]
    pyproject = tomllib.loads((out / "pyproject.toml").read_text("utf-8"))
    assert pyproject["project"]["version"] == "2.0.0rc1"
    assert pyproject["project"]["dependencies"] == ["op-mcp==2.0.0rc1"]
    assert pyproject["project"]["requires-python"] == ">=3.14,<3.15"
    assert pyproject["tool"]["uv"]["constraint-dependencies"] == [
        "aiohttp==3.14.5",
        "fastmcp==4.0.1",
        "pywin32==311",
    ]
    assert (out / ".python-version").read_text("utf-8").strip() == PYTHON
    names = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
    assert names == sorted(
        [
            ".mcpbignore",
            ".python-version",
            "LICENSE",
            "NOTICE",
            "icon.png",
            "manifest.json",
            "pyproject.toml",
            "src/op_mcp_bundle.py",
        ]
    )


def _root(tmp_path: Path) -> Path:
    """A scratch checkout with what write() reads: the template, the licence
    files and .python-version."""
    root = tmp_path / "root"
    shutil.copytree(TEMPLATE, root / "bundle")
    for name in ("LICENSE", "NOTICE", ".python-version"):
        shutil.copyfile(ROOT / name, root / name)
    return root


def test_the_bundle_is_rewritten_from_scratch(tmp_path):
    """Below build/, anything goes; elsewhere, an earlier build (its files
    and the .venv a --start leaves) is emptied too."""
    root = _root(tmp_path)
    for out in (root / "build" / "bundle", tmp_path / "bundle"):
        build_bundle.write(
            out, version="2.0.0", constraints=_constraints("2.0.0"), root=root
        )
        (out / "uv.lock").write_text("old lock", encoding="utf-8")
        (out / ".venv" / "bin").mkdir(parents=True)
        (out / ".venv" / "bin" / "python").write_text("", encoding="utf-8")
        build_bundle.write(
            out, version="2.0.0", constraints=_constraints("2.0.0"), root=root
        )
        assert not (out / ".venv").exists() and not (out / "uv.lock").exists()
    stale = root / "build" / "bundle" / "stale"
    stale.mkdir()
    (stale / "file").write_text("left over", encoding="utf-8")
    build_bundle.write(
        root / "build" / "bundle",
        version="2.0.0",
        constraints=_constraints("2.0.0"),
        root=root,
    )
    assert not stale.exists()


@pytest.mark.parametrize(
    "where,message",
    [
        (".", "holds"),
        ("..", "holds"),
        ("bundle", "holds"),
        ("bundle/src", "is inside the template"),
        ("README.md", "is not a directory"),
        ("notes", "holds files the build doesn't write (notes.txt)"),
        ("old", "holds files the build doesn't write (src/notes.txt)"),
    ],
)
def test_an_out_whose_emptying_loses_anything_is_refused(tmp_path, where, message):
    """A mistaken --out (the checkout, a directory holding it, the template,
    a directory of someone's files) is refused before anything is deleted."""
    root = _root(tmp_path)
    (root / "README.md").write_text("readme", encoding="utf-8")
    (root / "notes").mkdir()
    (root / "notes" / "notes.txt").write_text("mine", encoding="utf-8")
    (root / "old" / "src").mkdir(parents=True)
    (root / "old" / "manifest.json").write_text("{}", encoding="utf-8")
    (root / "old" / "src" / "notes.txt").write_text("mine", encoding="utf-8")
    before = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*"))
    with pytest.raises(build_bundle.BundleError, match=re.escape(message)):
        build_bundle.write(
            root / where,
            version="2.0.0",
            constraints=_constraints("2.0.0"),
            root=root,
        )
    assert sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*")) == before


def test_main_refuses_an_out_of_someone_elses_files(tmp_path, capsys):
    out = tmp_path / "mine"
    out.mkdir()
    (out / "notes.txt").write_text("mine", encoding="utf-8")
    assert build_bundle.main(["--out", str(out), "--no-lock"]) == 2
    assert "holds files the build doesn't write" in capsys.readouterr().err
    assert (out / "notes.txt").read_text(encoding="utf-8") == "mine"


def test_the_pins_must_be_for_the_version(tmp_path):
    with pytest.raises(build_bundle.BundleError, match="of op-mcp 1.1.0, not 2.0.0"):
        build_bundle.write(
            tmp_path / "b", version="2.0.0", constraints=_constraints("1.1.0")
        )
    stale = _constraints("2.0.0").replace("op-mcp==2.0.0", "op-mcp==1.1.0")
    with pytest.raises(build_bundle.BundleError, match="doesn't pin op-mcp==2.0.0"):
        build_bundle.write(tmp_path / "b", version="2.0.0", constraints=stale)


def test_the_committed_pins_are_for_this_version(tmp_path):
    """The bundle reads plugins/op-mcp/constraints.txt, pinned for the version
    in pyproject.toml (tests/test_plugin_constraints.py)."""
    text = (ROOT / "plugins" / "op-mcp" / "constraints.txt").read_text("utf-8")
    pins = build_bundle.pins(text, VERSION)
    assert pins and "op-mcp" not in pins


def test_the_bundles_python_moves_with_python_version(tmp_path):
    root = tmp_path / "root"
    shutil.copytree(TEMPLATE, root / "bundle")
    for name in ("LICENSE", "NOTICE"):
        shutil.copyfile(ROOT / name, root / name)
    (root / ".python-version").write_text("3.15\n", encoding="utf-8")
    with pytest.raises(build_bundle.BundleError, match="move together"):
        build_bundle.write(
            tmp_path / "b",
            version="2.0.0",
            constraints=_constraints("2.0.0"),
            root=root,
        )


@pytest.mark.parametrize(
    "given,url",
    [
        ("https://openproject.example.com", "https://openproject.example.com"),
        ("openproject.example.com/", "https://openproject.example.com"),
        (
            "https://openproject.example.com/openproject/projects/demo",
            "https://openproject.example.com/openproject",
        ),
    ],
)
def test_an_organisation_bundle_fills_in_the_address(tmp_path, given, url):
    """--url (ADR 0007, Q12): the address as a default, read as op-mcp reads
    OPENPROJECT_URL; the release's name, display name and version, so an
    admin's later uploads update it."""
    out = tmp_path / "bundle"
    build_bundle.write(
        out,
        version="2.0.0",
        constraints=_constraints("2.0.0"),
        url=build_bundle.organisation_url(given),
    )
    manifest = json.loads((out / "manifest.json").read_text("utf-8"))
    assert manifest["user_config"]["openproject_url"]["default"] == url
    assert manifest["name"] == manifest["display_name"] == "op-mcp"
    assert manifest["version"] == "2.0.0"
    assert (
        manifest["user_config"]["openproject_api_key"]
        == _manifest()["user_config"]["openproject_api_key"]
    )


@pytest.mark.parametrize(
    "given,message",
    [
        ("ftp://openproject.example.com", "http:// or https://"),
        ("https://", "an address such as"),
        ("https://admin:pw@openproject.example.com", "user name or password"),
    ],
)
def test_an_organisation_address_is_checked(given, message):
    with pytest.raises(build_bundle.BundleError, match=message):
        build_bundle.organisation_url(given)


@pytest.mark.parametrize(
    "given",
    [
        "admin-user:s3cret-pw@openproject.example.com",
        # A mistyped scheme, or an invisible character before it, puts the
        # credentials in the path: refused all the same.
        "https:/admin-user:s3cret-pw@openproject.example.com",
        "https//admin-user:s3cret-pw@openproject.example.com",
        "https;//admin-user:s3cret-pw@openproject.example.com",
        "http:/admin-user:s3cret-pw@openproject.example.com",
        "\u200bhttps://admin-user:s3cret-pw@openproject.example.com",
        "\ufeffhttps://admin-user:s3cret-pw@openproject.example.com",
        "\x00https://admin-user:s3cret-pw@openproject.example.com",
    ],
)
def test_an_organisation_address_with_credentials_is_refused_unnamed(given):
    """As OPENPROJECT_URL (#437): the error never repeats them."""
    with pytest.raises(build_bundle.BundleError) as exc:
        build_bundle.organisation_url(given)
    assert str(exc.value).startswith("--url must not hold a user name or password")
    for part in ("admin-user", "s3cret-pw", "openproject.example.com"):
        assert part not in str(exc.value)


def test_main_writes_the_files_without_a_lock(tmp_path, capsys):
    out = tmp_path / "bundle"
    assert build_bundle.main(["--out", str(out), "--no-lock"]) == 0
    manifest = json.loads((out / "manifest.json").read_text("utf-8"))
    assert manifest["version"] == build_bundle.manifest_version(VERSION)
    assert not (out / "uv.lock").exists()
    assert f"op-mcp {VERSION}" in capsys.readouterr().out


def test_main_prints_the_address_it_fills_in(tmp_path, capsys):
    out = tmp_path / "bundle"
    pasted = "openproject.example.com/projects/demo/work_packages"
    assert build_bundle.main(["--out", str(out), "--no-lock", "--url", pasted]) == 0
    assert (
        "The address filled in: https://openproject.example.com\n"
        in capsys.readouterr().out
    )


def test_main_refuses_a_bad_address(tmp_path, capsys):
    out = tmp_path / "bundle"
    assert build_bundle.main(["--out", str(out), "--url", "ftp://x.example"]) == 2
    assert "--url must start with http://" in capsys.readouterr().err
    assert not out.exists()


# --- the lock -------------------------------------------------------------------


def _lock(*packages: str) -> str:
    return 'version = 1\nrequires-python = ">=3.14"\n\n' + "\n".join(packages)


def _package(name: str, version: str, source: str, *deps: str) -> str:
    listed = ", ".join(f'{{ name = "{dep}" }}' for dep in deps)
    return (
        f'[[package]]\nname = "{name}"\nversion = "{version}"\n'
        f"source = {source}\ndependencies = [{listed}]\n"
    )


PYPI = '{ registry = "https://pypi.org/simple" }'
RELEASE_LOCK = _lock(
    _package("op-mcp", "2.0.0", '{ editable = "." }', "aiohttp", "fastmcp"),
    _package("aiohttp", "3.14.5", PYPI),
    _package("fastmcp", "4.0.1", PYPI, "httpx"),
    _package("httpx", "0.28.1", PYPI),
    _package("pytest", "9.0.0", PYPI),  # a dev dependency: not op-mcp's
)


def _bundle_lock(**versions: str) -> str:
    pinned = {"aiohttp": "3.14.5", "fastmcp": "4.0.1", "httpx": "0.28.1", **versions}
    return _lock(
        _package("op-mcp-bundle", "2.0.0", '{ virtual = "." }', "op-mcp"),
        _package("op-mcp", pinned.pop("op_mcp", "2.0.0"), PYPI, "aiohttp", "fastmcp"),
        *(_package(name, version, PYPI) for name, version in pinned.items()),
    )


def test_a_lock_at_the_releases_versions_passes():
    assert build_bundle.check_lock(_bundle_lock(), RELEASE_LOCK, "2.0.0") == []


@pytest.mark.parametrize(
    "lock,problem",
    [
        (_bundle_lock(httpx="0.28.2"), "httpx 0.28.2: the release's lock has 0.28.1"),
        (_bundle_lock(pytest="9.0.0"), "pytest 9.0.0: not a dependency"),
        (_bundle_lock(op_mcp="1.1.0"), "op-mcp isn't locked at 2.0.0"),
        (
            _bundle_lock().replace(PYPI, '{ registry = "../dist" }', 2),
            "op-mcp comes from ../dist, not PyPI",
        ),
    ],
)
def test_a_lock_off_the_releases_versions_fails(lock, problem):
    problems = build_bundle.check_lock(lock, RELEASE_LOCK, "2.0.0")
    assert problem in "\n".join(problems)


def test_a_dry_runs_lock_may_take_op_mcp_from_the_wheel():
    """--find-links: the release's dry runs lock op-mcp before it is on
    PyPI; such a bundle is never shipped."""
    lock = _bundle_lock().replace(PYPI, '{ registry = "../dist" }', 2)
    assert build_bundle.check_lock(lock, RELEASE_LOCK, "2.0.0", find_links=True) == []


def test_main_checks_the_lock_it_generates(tmp_path, monkeypatch, capsys):
    """Offline: `uv lock` replaced by a lock that has one package off."""
    release = tmp_path / "release.lock"
    release.write_text(RELEASE_LOCK.replace("2.0.0", VERSION), encoding="utf-8")

    def fake_lock(out: Path, find_links: Path | None = None) -> None:
        (out / "uv.lock").write_text(
            _bundle_lock(op_mcp=VERSION, httpx="0.28.2"), encoding="utf-8"
        )

    monkeypatch.setattr(build_bundle, "lock", fake_lock)
    out = tmp_path / "bundle"
    assert build_bundle.main(["--out", str(out), "--lock", str(release)]) == 1
    assert "httpx 0.28.2: the release's lock has 0.28.1" in capsys.readouterr().err

    def good_lock(out: Path, find_links: Path | None = None) -> None:
        (out / "uv.lock").write_text(_bundle_lock(op_mcp=VERSION), encoding="utf-8")

    monkeypatch.setattr(build_bundle, "lock", good_lock)
    assert build_bundle.main(["--out", str(out), "--lock", str(release)]) == 0
    assert "every package at" in capsys.readouterr().out


# --- the archive ----------------------------------------------------------------


def _pack(out: Path, archive: Path, extra: dict[str, bytes] | None = None) -> None:
    """What mcpb pack does: every file but its own list, deflated."""
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for path in sorted(out.rglob("*")):
            name = path.relative_to(out).as_posix()
            if path.is_file() and name not in build_bundle.NOT_PACKED:
                z.writestr(name, (extra or {}).pop(name, path.read_bytes()))
        for name, data in (extra or {}).items():
            z.writestr(name, data)


@pytest.fixture
def built(tmp_path) -> Path:
    out = tmp_path / "bundle"
    build_bundle.write(out, version="2.0.0", constraints=_constraints("2.0.0"))
    (out / "uv.lock").write_bytes(os.urandom(40_000))  # incompressible, like hashes
    return out


def test_the_archive_holds_the_built_bundle(built, tmp_path):
    archive = tmp_path / "op-mcp.mcpb"
    _pack(built, archive)
    assert build_bundle.check_archive(archive, built) == []
    assert (
        build_bundle.main(["--check-archive", str(archive), "--out", str(built)]) == 0
    )


def test_a_missing_extra_or_changed_entry_fails(built, tmp_path):
    archive = tmp_path / "op-mcp.mcpb"
    _pack(built, archive, {"manifest.json": b"{}", "notes.txt": b"x"})
    (built / "NOTICE").unlink()
    problems = "\n".join(build_bundle.check_archive(archive, built))
    assert "manifest.json: differs" in problems
    assert "notes.txt: in the archive, not in" in problems
    assert "NOTICE: in the archive, not in" in problems


def test_an_entry_over_16_kib_compressed_fails(built, tmp_path, capsys):
    """Except uv.lock, which can't stay under it (open in #374)."""
    (built / "src" / "blob.bin").write_bytes(os.urandom(20_000))
    archive = tmp_path / "op-mcp.mcpb"
    _pack(built, archive)
    problems = build_bundle.check_archive(archive, built)
    assert len(problems) == 1 and problems[0].startswith("src/blob.bin: ")
    assert (
        build_bundle.main(["--check-archive", str(archive), "--out", str(built)]) == 1
    )
    assert "over 16384" in capsys.readouterr().err


# --- the installed environment --------------------------------------------------


def _installed_lock() -> str:
    """A lock of exactly what this test environment has installed."""
    found = {}
    for dist in distributions():
        found[plugin_constraints.normalize(dist.metadata["Name"])] = dist.version
    return _lock(*(_package(name, v, PYPI) for name, v in sorted(found.items())))


def _environment(tmp_path: Path, python: str, lock: str) -> Path:
    directory = tmp_path / "installed"
    directory.mkdir()
    (directory / ".python-version").write_text(python + "\n", encoding="utf-8")
    (directory / "uv.lock").write_text(lock, encoding="utf-8")
    return directory


def test_the_installed_bundle_runs_its_python_and_pins(tmp_path):
    running = f"{sys.version_info.major}.{sys.version_info.minor}"
    directory = _environment(tmp_path, running, _installed_lock())
    assert build_bundle.check_installed(directory) == []
    assert build_bundle.main(["--check-installed", str(directory)]) == 0


def test_another_python_or_version_fails(tmp_path):
    lock = _installed_lock().replace(
        'name = "pytest"\nversion = "', 'name = "pytest"\nversion = "0.'
    )
    directory = _environment(tmp_path, "3.99", lock)
    problems = "\n".join(build_bundle.check_installed(directory))
    assert "not 3.99" in problems
    assert "pytest" in problems and "uv.lock has 0." in problems


# --- starting it as Claude Desktop does -------------------------------------------


def test_the_server_command_is_the_manifests(built):
    """The command and arguments of mcp_config, ${__dirname} filled in."""
    entry = _manifest()["server"]["entry_point"]
    assert build_bundle.server_command(built) == [
        "uv",
        "run",
        "--directory",
        str(built),
        entry,
    ]
    assert build_bundle.bundled_version(built) == "2.0.0"


def _fake_uv(built: Path, tmp_path: Path, monkeypatch) -> tuple[Path, Path]:
    """A uv on PATH that logs its arguments, prints the version on the first
    start, and then copies $RELOCK, if set, over the bundle's uv.lock, as a
    start that re-locks would."""
    (built / "uv.lock").write_text(_bundle_lock(), encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "uv.log"
    fake = bin_dir / "uv"
    fake.write_text(
        "#!/bin/sh\n"
        f'echo "$* VIRTUAL_ENV=${{VIRTUAL_ENV:-unset}}" >> "{log}"\n'
        'case "$*" in *--version) [ "$*" = "${*%--expect-version*}" ] '
        '&& echo "op-mcp ${VERSION:-2.0.0}" '
        f'&& {{ [ -z "$RELOCK" ] || cp "$RELOCK" "{built}/uv.lock"; }} ;; esac\n',
        encoding="utf-8",
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return fake, log


@pytest.mark.skipif(sys.platform == "win32", reason="a POSIX shell script as uv")
def test_start_runs_the_bundle_three_ways(built, tmp_path, monkeypatch, capsys):
    """The first start (--version, where uv installs the environment), the
    handshake and the environment check, each through `uv run` in the
    bundle's folder, outside this test's virtual environment."""
    fake, log = _fake_uv(built, tmp_path, monkeypatch)
    monkeypatch.setenv("VIRTUAL_ENV", str(tmp_path / "venv"))
    assert build_bundle.main(["--start", str(built)]) == 0
    calls = log.read_text(encoding="utf-8").splitlines()
    assert len(calls) == 3
    assert calls[0].startswith(
        f"run --directory {built.resolve()} src/op_mcp_bundle.py --version"
    )
    # The server command names uv by its full path.
    assert (
        f"mcp_stdio_smoke.py --expect-version 2.0.0 -- {fake} run --directory"
        in calls[1]
    )
    assert f"--check-installed {built.resolve()}" in calls[2]
    assert all(call.endswith("VIRTUAL_ENV=unset") for call in calls)

    monkeypatch.setenv("VERSION", "1.1.0")
    assert build_bundle.main(["--start", str(built)]) == 2
    assert "prints 'op-mcp 1.1.0', not 'op-mcp 2.0.0'" in capsys.readouterr().err


@pytest.mark.skipif(sys.platform == "win32", reason="a POSIX shell script as uv")
def test_a_start_that_relocks_fails(built, tmp_path, monkeypatch, capsys):
    """A start that rewrote uv.lock with other versions (a user's
    `upgrade = true`, and a package the pins miss) fails, though the
    environment then matches the rewritten lock; the same versions
    rewritten pass."""
    _fake_uv(built, tmp_path, monkeypatch)
    relock = tmp_path / "relocked.lock"
    relock.write_text(_bundle_lock(httpx="0.28.2"), encoding="utf-8")
    monkeypatch.setenv("RELOCK", str(relock))
    assert build_bundle.main(["--start", str(built)]) == 2
    err = capsys.readouterr().err
    assert "re-locked the bundle" in err and "httpx: 0.28.1 -> 0.28.2" in err

    (built / "uv.lock").write_text(_bundle_lock(), encoding="utf-8")
    relock.write_text("# rewritten\n" + _bundle_lock(), encoding="utf-8")
    assert build_bundle.main(["--start", str(built)]) == 0


def test_a_bundle_without_its_lock_is_not_started(built, capsys):
    (built / "uv.lock").unlink()
    assert build_bundle.main(["--start", str(built)]) == 2
    assert "has no uv.lock" in capsys.readouterr().err
