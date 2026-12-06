"""What CI runs and builds from is pinned, and the audit gates' list is sound (#271).

ADR 0001, section 6 and decision 10: every action is pinned by commit SHA and
every base image by digest, so a moved tag can't change a build; Dependabot
keeps the pins current. The advisories the audit gates accept live in
.github/accepted-advisories.toml, each with a reason and an expiry date.
"""

import datetime
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))

_spec = importlib.util.spec_from_file_location(
    "accepted_advisories", ROOT / "scripts" / "accepted_advisories.py"
)
assert _spec and _spec.loader
advisories = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = advisories  # dataclasses look their module up
_spec.loader.exec_module(advisories)


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda path: path.name)
def test_every_action_is_pinned_by_commit_sha(workflow: Path):
    """`uses: owner/repo@<40 hex>  # vX.Y.Z`: the comment is the version
    Dependabot updates along with the SHA. This repository's own reusable
    workflows use `$/` (self-repository), never `./`, which loads whatever is
    on the runner's disk (zizmor's self-repository)."""
    uses = re.findall(
        r"^\s*(?:- )?uses:\s*(.+)$", workflow.read_text(encoding="utf-8"), re.M
    )
    unpinned = [
        use
        for use in uses
        if not use.startswith("$/")  # this repository's own, by commit
        and not re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}  # v\d+(\.\d+){0,2}", use)
    ]
    assert unpinned == []


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda path: path.name)
def test_checkouts_do_not_keep_the_token(workflow: Path):
    """persist-credentials: false (zizmor's artipacked): no job pushes with git."""
    text = workflow.read_text(encoding="utf-8")
    checkouts = re.findall(
        r"uses: actions/checkout@.*\n((?:\s+.*\n)*?)\s+(?:- |$)", text
    )
    assert len(checkouts) == text.count("uses: actions/checkout@")
    assert all("persist-credentials: false" in block for block in checkouts)


def _dependabot() -> dict[str, dict]:
    config = yaml.safe_load(
        (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    )
    return {update["package-ecosystem"]: update for update in config["updates"]}


def _dependabot_entries() -> list[dict]:
    config = yaml.safe_load(
        (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    )
    return config["updates"]


def test_dependabot_has_one_entry_per_ecosystem():
    """_dependabot() keys the entries by ecosystem: a second entry would hide
    the first from the tests here. More directories go in `directories`."""
    ecosystems = [update["package-ecosystem"] for update in _dependabot_entries()]
    assert len(ecosystems) == len(set(ecosystems))


def test_dependabot_updates_every_pinned_ecosystem():
    """uv.lock, the base images, the actions, the npm packages CI runs (the
    Claude Code that validates the plugin, .github/plugin-validator, the MCP
    conformance suite, .github/conformance, the Lighthouse that checks the
    landing page, .github/lighthouse, and the mcpb CLI that validates and
    packs the Claude Desktop extension, .github/mcpb) and the pre-commit
    hooks."""
    updates = _dependabot()
    assert set(updates) == {"uv", "docker", "github-actions", "npm", "pre-commit"}
    npm = updates["npm"]
    assert "directory" not in npm
    assert npm["directories"] == [
        "/.github/plugin-validator",
        "/.github/conformance",
        "/.github/lighthouse",
        "/.github/mcpb",
    ]
    lockfiles = {path.parent for path in (ROOT / ".github").glob("*/package-lock.json")}
    assert lockfiles == {
        ROOT / directory.lstrip("/") for directory in npm["directories"]
    }


def test_the_audit_runs_when_an_npm_pin_changes():
    """Every npm pin Dependabot updates triggers the audit, as uv.lock does;
    the dependencies nobody commits (node_modules) don't."""
    audit = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "audit.yml").read_text(encoding="utf-8")
    )
    patterns = audit["jobs"]["changes"]["with"]["patterns"].split()

    def matched(path: str) -> bool:
        return any(re.search(pattern, path) for pattern in patterns)

    for directory in _dependabot()["npm"]["directories"]:
        for name in ("package.json", "package-lock.json"):
            assert matched(f"{directory.lstrip('/')}/{name}"), (directory, name)
    assert not matched(".github/lighthouse/node_modules/lighthouse/package.json")


def test_the_mcpb_cli_is_pinned_exactly_with_its_advisories_explained():
    """ADR 0007, Q4: the official CLI at exactly 2.1.2, by package.json and
    its lockfile; the reason its three open advisories are dismissed, and
    when they are rechecked, next to the pin."""
    folder = ROOT / ".github" / "mcpb"
    package = json.loads((folder / "package.json").read_text(encoding="utf-8"))
    (pinned,) = package["dependencies"].values()
    assert package["dependencies"] == {"@anthropic-ai/mcpb": pinned}
    assert re.fullmatch(r"\d+\.\d+\.\d+", pinned), "an exact version, no range"
    lock = json.loads((folder / "package-lock.json").read_text(encoding="utf-8"))
    assert lock["packages"][""]["dependencies"] == package["dependencies"]
    assert lock["packages"]["node_modules/@anthropic-ai/mcpb"]["version"] == pinned
    notes = (folder / "README.md").read_text(encoding="utf-8")
    for advisory in (
        "GHSA-mrhx-c7xc-m3w5",
        "GHSA-ph9p-34f9-6g65",
        "GHSA-52f5-9888-hmc6",
    ):
        assert advisory in notes
    assert "#263" in notes and "mcpb release" in notes


def test_dependabot_refreshes_the_lock_inside_the_ranges():
    """Indirect dependencies too, and never a range (lockfile-only: auto
    would widen an upper bound when a new major ships)."""
    uv = _dependabot()["uv"]
    assert uv["versioning-strategy"] == "lockfile-only"
    assert uv["allow"] == [{"dependency-type": "all"}]
    assert {group["applies-to"] for group in uv["groups"].values()} == {
        "version-updates",
        "security-updates",
    }


def test_what_ships_is_updated_as_build_and_released():
    """release-please hides chore (and ci): a chore(deps) lock refresh would
    never be released. build(deps) is "Packaging" in the changelog."""
    updates = _dependabot()
    for ecosystem in ("uv", "docker"):
        message = updates[ecosystem]["commit-message"]
        assert message == {"prefix": "build", "include": "scope"}, ecosystem
    config = (ROOT / "release-please-config.json").read_text(encoding="utf-8")
    assert '"type": "build",\n      "section": "Packaging"\n    }' in config


def test_version_updates_wait_a_week():
    """A cooldown of at least 7 days on every ecosystem (zizmor's
    dependabot-cooldown, which the audit runs, asks for it)."""
    for ecosystem, update in _dependabot().items():
        assert update["cooldown"]["default-days"] >= 7, ecosystem


def test_the_audit_tools_come_from_the_lock():
    """pip-audit and zizmor are in the `audit` dependency group, so the lock
    refresh updates them; audit.yml runs them from it, not from a pin of its
    own."""
    import tomllib

    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    group = {
        re.split(r"[<>=]", req)[0] for req in pyproject["dependency-groups"]["audit"]
    }
    assert group == {"pip-audit", "zizmor"}
    audit = (ROOT / ".github" / "workflows" / "audit.yml").read_text(encoding="utf-8")
    assert "uv run --frozen --only-group audit pip-audit" in audit
    assert "uv run --frozen --only-group audit zizmor" in audit
    assert not re.search(r"^\s+(?:run: )?uvx ", audit, re.M)


def test_python_stays_on_the_supported_minor_version():
    ignored = _dependabot()["docker"]["ignore"]
    assert {
        "dependency-name": "python",
        "update-types": ["version-update:semver-minor", "version-update:semver-major"],
    } in ignored


def test_every_base_image_is_pinned_by_digest():
    """`FROM image:tag@sha256:<digest>`, written out (Dependabot doesn't read
    ARGs), and one python image for the build and the runtime stages."""
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    images = re.findall(r"^FROM (\S+)", dockerfile, re.M)
    assert len(images) == 3
    unpinned = [
        image
        for image in images
        if not re.fullmatch(r"[\w./-]+:[\w.-]+@sha256:[0-9a-f]{64}", image)
    ]
    assert unpinned == []
    assert len({image for image in images if image.startswith("python:")}) == 1


def _entries(tmp_path: Path, body: str) -> list:
    path = tmp_path / "accepted.toml"
    path.write_text(body, encoding="utf-8")
    return advisories.load(path)


ENTRY = """
[[advisory]]
id = "GHSA-aaaa-bbbb-cccc"
package = "example"
scope = ["python"]
reason = "not reachable from op-mcp; ends with example 2.0"
expires = 2027-03-01
"""


def test_the_committed_list_is_well_formed():
    advisories.load()


def test_an_entry_is_accepted_until_its_expiry_date(tmp_path: Path):
    entries = _entries(tmp_path, ENTRY)
    before, on = datetime.date(2027, 2, 28), datetime.date(2027, 3, 1)
    assert [entry.id for entry in advisories.active(entries, "python", before)] == [
        "GHSA-aaaa-bbbb-cccc"
    ]
    assert advisories.active(entries, "image", before) == []
    assert advisories.expired(entries, before) == []
    assert advisories.active(entries, "python", on) == []
    assert [entry.id for entry in advisories.expired(entries, on)] == [
        "GHSA-aaaa-bbbb-cccc"
    ]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            ('reason = "not reachable from op-mcp; ends with example 2.0"\n', ""),
            "missing",
        ),
        (
            (
                'reason = "not reachable from op-mcp; ends with example 2.0"',
                'reason = " "',
            ),
            "reason",
        ),
        (('scope = ["python"]', 'scope = ["pip"]'), "scope"),
        (('scope = ["python"]', "scope = []"), "scope"),
        (("expires = 2027-03-01", 'expires = "2027-03-01"'), "date"),
        (("expires = 2027-03-01", "expires = 2027-03-01T00:00:00"), "date"),
        (("expires = 2027-03-01", "expires = 2027-03-01\nseverity = 'low'"), "unknown"),
    ],
)
def test_a_malformed_entry_is_refused(
    tmp_path: Path, change: tuple[str, str], message: str
):
    with pytest.raises(ValueError, match=message):
        _entries(tmp_path, ENTRY.replace(*change))


def test_an_id_listed_twice_is_refused(tmp_path: Path):
    with pytest.raises(ValueError, match="twice"):
        _entries(tmp_path, ENTRY + ENTRY)


def test_pip_audit_gets_one_ignore_option_per_active_entry(
    tmp_path, monkeypatch, capsys
):
    path = tmp_path / "accepted.toml"
    path.write_text(ENTRY.replace("2027-03-01", "2999-01-01"), encoding="utf-8")
    monkeypatch.setattr(advisories, "FILE", path)
    assert advisories.main(["pip-audit-args"]) == 0
    assert capsys.readouterr().out.split() == ["--ignore-vuln", "GHSA-aaaa-bbbb-cccc"]
    assert advisories.main(["grype-config"]) == 0
    assert json.loads(capsys.readouterr().out) == {"ignore": []}
    assert advisories.main(["check"]) == 0


def test_grype_ignores_the_active_image_entries_by_id_and_alias(
    tmp_path, monkeypatch, capsys
):
    path = tmp_path / "accepted.toml"
    entry = ENTRY.replace('["python"]', '["python", "image"]')
    path.write_text(entry.replace("2027-03-01", "2999-01-01"), encoding="utf-8")
    monkeypatch.setattr(advisories, "FILE", path)
    assert advisories.main(["grype-config"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "ignore": [
            {
                "vulnerability": "GHSA-aaaa-bbbb-cccc",
                "include-aliases": True,
                "reason": "not reachable from op-mcp; ends with example 2.0",
            }
        ]
    }


def test_check_fails_on_an_expired_entry(tmp_path, monkeypatch, capsys):
    path = tmp_path / "accepted.toml"
    path.write_text(ENTRY.replace("2027-03-01", "2000-01-01"), encoding="utf-8")
    monkeypatch.setattr(advisories, "FILE", path)
    assert advisories.main(["check"]) == 1
    assert "expired on 2000-01-01" in capsys.readouterr().out


def test_ci_runs_mcpb_on_the_supported_node():
    """Node 26 for the mcpb CLI (ADR 0001, section 2; ADR 0007, Q4), from
    the lockfile, without install scripts."""
    for name in ("release.yml", "ci.yml", "install-smoke.yml"):
        workflow = yaml.safe_load(
            (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
        )
        jobs = [
            job
            for job in workflow["jobs"].values()
            if any(
                ".github/mcpb" in step.get("run", "") for step in job.get("steps", [])
            )
        ]
        assert jobs, f"{name} doesn't run the mcpb CLI"
        for job in jobs:
            nodes = [
                step["with"]["node-version"]
                for step in job["steps"]
                if step.get("uses", "").startswith("actions/setup-node@")
            ]
            assert nodes == [26], (name, nodes)
            installs = [
                step["run"]
                for step in job["steps"]
                if "npm " in step.get("run", "") and ".github/mcpb" in step["run"]
            ]
            assert installs and all(
                "npm ci --prefix .github/mcpb --ignore-scripts" in run
                for run in installs
            ), (name, installs)
