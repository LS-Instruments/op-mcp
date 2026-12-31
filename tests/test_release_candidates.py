"""Release candidates leave latest, the release branch and the latest release
alone, and what is released is main, or main plus its version (#286).

The publishing steps of .github/workflows/release.yml run here in bash, from
the parsed workflow, with a fake `gh` that logs its arguments; the release
checks (scripts/release_checks.py) run in scratch git repositories with a
fake GitHub API; scripts/set_version.py on copies of the repository's files.
No network. CONTRIBUTING.md, "Releasing", has the maintainer's steps.
"""

import importlib.util
import json
import os
import re
import stat
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest
import release_setup
import yaml
from system_env import posix_only

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = yaml.safe_load(
    (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
)
JOBS = WORKFLOW["jobs"]
IMAGE = "ghcr.io/ls-instruments/op-mcp"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


set_version = _load("set_version")
release_checks = _load("release_checks")
plugin_constraints = _load("plugin_constraints")

FINALS = ["2.1.0", "0.0.1", "10.20.30"]
CANDIDATES = ["2.0.0rc1", "2.0.0rc12"]
NEITHER = [
    "2.0.0rc0",
    "2.0.0rc01",
    "2.0.0a1",
    "2.0.0b2",
    "2.0.0.dev1",
    "2.0.0.post1",
    "2.0.0+local",
    "2.0.0rc1+local",
    "2.0",
    "2.0.0-rc.1",
    "v2.0.0",
    "",
]


# --- the workflow's steps, in bash --------------------------------------------


def _step(job: str, name: str) -> dict:
    (step,) = [s for s in JOBS[job]["steps"] if s.get("name") == name]
    return step


class Ran:
    def __init__(self, done: subprocess.CompletedProcess, out: Path, log: Path):
        self.status = done.returncode
        self.stdout = done.stdout
        self.outputs = dict(
            line.split("=", 1)
            for line in out.read_text(encoding="utf-8").splitlines()
            if line
        )
        self.gh = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
        uv = log.with_name("uv.log")
        self.uv = uv.read_text(encoding="utf-8").splitlines() if uv.exists() else []


def _run(
    job: str, name: str, tmp_path: Path, cwd: Path | None = None, **env: str
) -> Ran:
    """A step's run block as GitHub runs it (bash -eo pipefail), with a fake
    gh on PATH that logs each call, answers `.sha` for commits/ and otherwise
    exits with GH_STATUS (default 0), and a fake uv that logs each call and
    exits with UV_STATUS (default 0)."""
    posix_only("shell scripts as programs")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text(
        "#!/bin/sh\n"
        'echo "$*" >> "$GH_LOG"\n'
        'case "$*" in\n'
        "  *commits/*) echo 0123456789abcdef ;;\n"
        '  *git/ref/heads/release*) exit "${RELEASE_BRANCH_MISSING:-0}" ;;\n'
        "esac\n"
        'exit "${GH_STATUS:-0}"\n',
        encoding="utf-8",
    )
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    uv = bin_dir / "uv"
    uv.write_text(
        '#!/bin/sh\necho "$*" >> "$UV_LOG"\nexit "${UV_STATUS:-0}"\n', encoding="utf-8"
    )
    uv.chmod(uv.stat().st_mode | stat.S_IEXEC)
    out = tmp_path / "output"
    out.write_text("", encoding="utf-8")
    log = tmp_path / "gh.log"
    log.unlink(missing_ok=True)
    (tmp_path / "uv.log").unlink(missing_ok=True)
    full_env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "GITHUB_OUTPUT": str(out),
        "GITHUB_REPOSITORY": "LS-Instruments/op-mcp",
        "GH_LOG": str(log),
        "UV_LOG": str(tmp_path / "uv.log"),
        "IMAGE": IMAGE,
        **env,
    }
    done = subprocess.run(
        [
            "bash",
            "--noprofile",
            "--norc",
            "-eo",
            "pipefail",
            "-c",
            _step(job, name)["run"],
        ],
        env=full_env,
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        encoding="utf-8",
    )
    return Ran(done, out, log)


def test_no_run_block_reads_an_expression_directly():
    """Every value reaches the publishing steps through env: (zizmor's
    template-injection rule), so the bash run here is the bash run there."""
    for job in ("build", "ghcr", "bundle", "make-public", "deploy-site"):
        for step in JOBS[job]["steps"]:
            assert "${{" not in step.get("run", ""), (job, step.get("name"))


@pytest.mark.parametrize("version", FINALS + CANDIDATES + NEITHER)
def test_a_version_is_final_or_a_release_candidate(version: str, tmp_path: Path):
    expected = "final" if version in FINALS else "rc" if version in CANDIDATES else None
    ran = _run("build", "Final release or release candidate", tmp_path, VERSION=version)
    if expected:
        assert ran.status == 0
        assert ran.outputs == {"kind": expected}
        assert release_checks.kind(version) == expected
    else:
        assert ran.status == 1
        assert ran.outputs == {}
        with pytest.raises(release_checks.Refused):
            release_checks.kind(version)


# Other spellings of a version: uv and PyPI normalise them (2.0.00rc1 is
# 2.0.0rc1), so the checks would look up the wrong tags. CI passes uv's
# normalised version; a version typed by hand can be any of these.
NOT_CANONICAL = [
    "2.0.0rc1\n",
    "2.0.0\n",
    "2.0.00rc1",
    "02.0.0rc1",
    "2.00.0",
    "\u0662.0.0rc1",
    "2.0.0rc\u0661",
]


@pytest.mark.parametrize("version", NOT_CANONICAL)
def test_a_version_is_written_canonically(version: str):
    with pytest.raises(release_checks.Refused):
        release_checks.kind(version)
    with pytest.raises(release_checks.Refused):
        release_checks.final_of(version)
    with pytest.raises(set_version.Refused):
        set_version.release(version)


def test_the_build_hands_its_kind_to_the_release_checks():
    assert JOBS["build"]["outputs"]["kind"] == "${{ steps.kind.outputs.kind }}"
    step = _step("build", "What is released is main, or main plus its version")
    assert "if" not in step  # every run, dry runs included
    assert step["env"]["PUBLISH"] == "${{ needs.plan.outputs.publish }}"
    assert "scripts/release_checks.py" in step["run"]
    names = [s.get("name") for s in JOBS["build"]["steps"]]
    assert names.index("What is released is main, or main plus its version") < (
        names.index("Run the tests")
    )
    checkout = JOBS["build"]["steps"][0]
    assert checkout["with"]["fetch-depth"] == 0
    assert checkout["with"]["persist-credentials"] is False


@pytest.mark.parametrize(("kind", "version"), [("final", "2.1.0"), ("rc", "2.0.0rc1")])
@pytest.mark.parametrize("status", ["0", "1"])
def test_the_release_checks_step_runs_the_checks_of_its_kind(
    kind: str, version: str, status: str, tmp_path: Path
):
    """The workflow runs scripts/release_checks.py only here: for both kinds,
    and its refusal fails the build."""
    name = "What is released is main, or main plus its version"
    ran = _run("build", name, tmp_path, KIND=kind, VERSION=version, UV_STATUS=status)
    assert ran.uv == [f"run --no-project scripts/release_checks.py {kind} {version}"]
    assert ran.status == int(status)


def test_the_release_checks_step_refuses_an_unknown_kind(tmp_path: Path):
    name = "What is released is main, or main plus its version"
    for kind in ("", "Final", "pre"):
        ran = _run("build", name, tmp_path, KIND=kind, VERSION="2.1.0", PUBLISH="true")
        assert ran.status == 1, kind
        assert ran.uv == [], kind


@pytest.mark.parametrize(
    ("version", "kind", "tags"),
    [
        ("2.1.0", "final", ["2.1.0", "2.1", "2", "latest"]),
        ("10.0.3", "final", ["10.0.3", "10.0", "10", "latest"]),
        ("2.0.0rc1", "rc", ["2.0.0rc1"]),
    ],
)
def test_image_tags(version: str, kind: str, tags: list[str], tmp_path: Path):
    ran = _run("ghcr", "Image tags", tmp_path, VERSION=version, KIND=kind)
    assert ran.status == 0
    assert ran.outputs["tags"].split(",") == [f"{IMAGE}:{tag}" for tag in tags]


@pytest.mark.parametrize(
    ("version", "kind"),
    [
        ("2.0.0rc1", "final"),
        ("2.1.0", "rc"),
        ("2.1.0", ""),
        ("2.0.0rc1", ""),
        ("2.0.0a1", "rc"),
        ("2.0.0-rc.1", "rc"),
        ("", "final"),
    ],
)
def test_image_tags_fail_closed(version: str, kind: str, tmp_path: Path):
    ran = _run("ghcr", "Image tags", tmp_path, VERSION=version, KIND=kind)
    assert ran.status == 1
    assert ran.outputs == {}


def test_the_image_labels_never_add_latest():
    """docker/metadata-action makes only the labels; its tags aren't pushed."""
    labels = _step("ghcr", "Image labels")
    assert labels["with"]["flavor"] == "latest=false"
    push = _step("ghcr", "Build and push (linux/amd64, linux/arm64)")
    assert push["with"]["tags"] == "${{ steps.tags.outputs.tags }}"


@pytest.mark.parametrize(
    ("version", "tag", "kind"),
    [("2.1.0", "v2.1.0", "final"), ("2.0.0rc1", "v2.0.0rc1", "rc")],
)
def test_make_public_classifies_again(
    version: str, tag: str, kind: str, tmp_path: Path
):
    ran = _run(
        "make-public",
        "Final release or release candidate",
        tmp_path,
        VERSION=version,
        TAG=tag,
        BUILD_KIND=kind,
    )
    assert ran.status == 0
    assert ran.outputs == {"kind": kind}


@pytest.mark.parametrize(
    ("version", "tag", "build_kind"),
    [
        ("2.1.0", "v2.1.0", ""),
        ("2.1.0", "v2.1.0", "rc"),
        ("2.0.0rc1", "v2.0.0rc1", "final"),
        ("2.0.0rc1", "v2.0.0", "rc"),
        ("2.1.0", "v2.1.1", "final"),
        ("2.1.0", "", "final"),
        ("2.0.0a1", "v2.0.0a1", "rc"),
        ("", "v", "final"),
    ],
)
def test_make_public_classifies_fail_closed(
    version: str, tag: str, build_kind: str, tmp_path: Path
):
    ran = _run(
        "make-public",
        "Final release or release candidate",
        tmp_path,
        VERSION=version,
        TAG=tag,
        BUILD_KIND=build_kind,
    )
    assert ran.status == 1
    assert ran.outputs == {}


def test_make_public_decides_by_its_own_kind():
    steps = JOBS["make-public"]["steps"]
    assert steps[0]["name"] == "Final release or release candidate"
    for name in ("Move the release branch to the tag", "Publish the release"):
        step = _step("make-public", name)
        assert "if" not in step, name
        assert step["env"]["KIND"] == "${{ steps.kind.outputs.kind }}", name


def test_a_release_candidate_never_moves_the_release_branch(tmp_path: Path):
    name = "Move the release branch to the tag"
    ran = _run("make-public", name, tmp_path, KIND="rc", TAG="v2.0.0rc1")
    assert ran.status == 0
    assert ran.gh == []

    ran = _run("make-public", name, tmp_path, KIND="final", TAG="v2.1.0")
    assert ran.status == 0
    assert any(
        "-X PATCH" in call
        and "git/refs/heads/release" in call
        and "force=false" in call
        for call in ran.gh
    ), ran.gh

    ran = _run(
        "make-public",
        name,
        tmp_path,
        KIND="final",
        TAG="v2.1.0",
        RELEASE_BRANCH_MISSING="1",
    )
    assert ran.status == 0
    assert any("-X POST" in call and "refs/heads/release" in call for call in ran.gh)

    for kind in ("", "Final", "rc1"):
        ran = _run("make-public", name, tmp_path, KIND=kind, TAG="v2.1.0")
        assert ran.status == 1, kind
        assert ran.gh == [], kind


def test_publishing_a_release_candidate_never_marks_it_latest(tmp_path: Path):
    name = "Publish the release"
    ran = _run("make-public", name, tmp_path, KIND="rc", TAG="v2.0.0rc1")
    assert ran.status == 0
    (call,) = ran.gh
    assert call.split() == [
        "release", "edit", "v2.0.0rc1", "--repo", "LS-Instruments/op-mcp",
        "--draft=false", "--prerelease", "--latest=false",
    ]  # fmt: skip

    ran = _run("make-public", name, tmp_path, KIND="final", TAG="v2.1.0")
    assert ran.status == 0
    (call,) = ran.gh
    assert call.split() == [
        "release", "edit", "v2.1.0", "--repo", "LS-Instruments/op-mcp",
        "--draft=false", "--prerelease=false", "--latest",
    ]  # fmt: skip

    for kind in ("", "latest"):
        ran = _run("make-public", name, tmp_path, KIND=kind, TAG="v2.1.0")
        assert ran.status == 1, kind
        assert ran.gh == [], kind


# --- the site, once a final release is public (#590) ---------------------------


def test_only_a_final_release_made_public_deploys_the_site():
    """A candidate is a prerelease, never the latest release the site is
    built from; a dry run publishes nothing. The kind is make-public's own,
    checked against the version and the tag."""
    job = JOBS["deploy-site"]
    assert job["needs"] == ["plan", "make-public"]
    condition = " ".join(job["if"].split())
    assert condition.startswith("!cancelled() &&")
    for part in (
        "github.event_name != 'pull_request'",
        "needs.plan.outputs.publish == 'true'",
        "needs.plan.result == 'success'",
        "needs.make-public.result == 'success'",
        "needs.make-public.outputs.kind == 'final'",
    ):
        assert part in condition, part
    assert JOBS["make-public"]["outputs"] == {"kind": "${{ steps.kind.outputs.kind }}"}
    # It only starts a workflow: no contents, no checkout, no action.
    assert job["permissions"] == {"actions": "write"}
    assert job["timeout-minutes"] <= 10
    assert all("uses" not in step for step in job["steps"])


def test_the_site_deploy_is_pages_yml_on_main(tmp_path: Path):
    ran = _run("deploy-site", "Start the Pages workflow", tmp_path)
    assert ran.status == 0
    (call,) = ran.gh
    assert call.split() == [
        "api", "-X", "POST",
        "repos/LS-Instruments/op-mcp/actions/workflows/pages.yml/dispatches",
        "-f", "ref=main", "--silent",
    ]  # fmt: skip
    assert "::warning::" not in ran.stdout
    assert (ROOT / ".github" / "workflows" / "pages.yml").is_file()
    pages = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
    )
    assert "workflow_dispatch" in pages[True]  # YAML 1.1: on is True


def test_a_site_deploy_that_cant_start_only_warns(tmp_path: Path):
    """The release is public by then; pages.yml's nightly run catches up."""
    ran = _run("deploy-site", "Start the Pages workflow", tmp_path, GH_STATUS="1")
    assert ran.status == 0
    assert "::warning::Couldn't start pages.yml" in ran.stdout
    assert "gh workflow run pages.yml --ref main" in ran.stdout


def _needs(**results: str) -> str:
    """The result job's `needs`, every job passed but those given."""
    jobs = JOBS["result"]["needs"]
    return json.dumps(
        {job: {"result": results.get(job, "success"), "outputs": {}} for job in jobs}
    )


@pytest.mark.parametrize("deploy", ["success", "skipped", "failure", "cancelled"])
def test_the_site_deploy_never_fails_the_release_result(deploy: str, tmp_path: Path):
    """deploy-site runs once the release is public: a timeout or a runner fault
    there warns, and the result stays green (#590)."""
    needs = _needs(**{"deploy-site": deploy})
    ran = _run("result", "Every job passed or was skipped", tmp_path, RESULTS=needs)
    assert ran.status == 0
    assert f"deploy-site: {deploy}" in ran.stdout
    name = "The site's deploy started, or a warning"
    ran = _run("result", name, tmp_path, RESULTS=needs)
    assert ran.status == 0
    warned = "::warning::Deploy the site ended" in ran.stdout
    assert warned == (deploy not in ("success", "skipped"))


@pytest.mark.parametrize("job", ["pypi", "make-public", "plan"])
def test_every_other_job_still_fails_the_release_result(job: str, tmp_path: Path):
    needs = _needs(**{job: "failure"})
    ran = _run("result", "Every job passed or was skipped", tmp_path, RESULTS=needs)
    assert ran.status != 0


# --- the Claude Desktop extension (#203) ---------------------------------------


def _packed(tmp_path: Path, manifest: dict) -> Path:
    work = tmp_path / "work"
    (work / "bundle-dist").mkdir(parents=True)
    with zipfile.ZipFile(work / "bundle-dist" / "op-mcp.mcpb", "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
    return work


def _bundle_manifest(version: str, **user_config: dict) -> dict:
    return {
        "name": "op-mcp",
        "version": version,
        "user_config": {"openproject_url": {"type": "string", **user_config}},
    }


@pytest.mark.parametrize(
    ("version", "semver"),
    [("2.1.0", "2.1.0"), ("2.0.0rc1", "2.0.0-rc.1"), ("2.0.0rc12", "2.0.0-rc.12")],
)
def test_the_bundle_carries_the_semver_form_of_the_version(
    version: str, semver: str, tmp_path: Path
):
    name = "The bundle is this version's"
    env = {"VERSION": version, "RUNNER_TEMP": str(tmp_path)}
    work = _packed(tmp_path, _bundle_manifest(semver))
    assert _run("bundle", name, tmp_path, cwd=work, **env).status == 0

    for wrong in (version if version != semver else "2.1.1", "0.0.0"):
        work = _packed(tmp_path / wrong, _bundle_manifest(wrong))
        assert _run("bundle", name, tmp_path, cwd=work, **env).status != 0, wrong

    # Only an organisation's bundle has an address filled in.
    preset = _bundle_manifest(semver, default="https://openproject.example.com")
    work = _packed(tmp_path / "preset", preset)
    assert _run("bundle", name, tmp_path, cwd=work, **env).status != 0


def test_the_bundle_is_built_for_finals_and_candidates_alike():
    """No kind condition: a candidate's bundle is checked and attached as a
    final's is (ADR 0007, Q6), after its op-mcp is on PyPI."""
    job = JOBS["bundle"]
    assert "kind" not in job["if"]
    assert "pypi" in job["needs"]
    assert "needs.pypi.result == 'success'" in job["if"]
    assert "kind" not in JOBS["bundle-attest"]["if"]


def test_the_bundle_is_attested_by_a_job_that_doesnt_run_the_cli():
    attest = JOBS["bundle-attest"]
    assert attest["permissions"] == {
        "contents": "read",
        "id-token": "write",
        "attestations": "write",
    }
    assert not any("mcpb" in step.get("run", "") for step in attest["steps"])
    (step,) = [
        s for s in attest["steps"] if s.get("uses", "").startswith("actions/attest@")
    ]
    assert step["with"]["subject-path"] == "bundle-dist/op-mcp.mcpb"
    assert "permissions" not in JOBS["bundle"]  # the workflow's: contents: read
    assert WORKFLOW["permissions"] == {"contents": "read"}


def test_the_bundle_is_checked_again_where_the_cli_never_ran():
    """bundle-verify builds the bundle anew from the tag, with the uv the
    bundle job locked it with, and compares the archive with it before
    bundle-attest signs it: no Node, no npm, no token of its own."""
    verify = JOBS["bundle-verify"]
    # Its condition's other checks: test_rulesets.py (#506).
    assert "needs.plan.outputs.publish == 'true'" in verify["if"]
    assert "bundle" in verify["needs"]
    assert "permissions" not in verify  # the workflow's: contents: read
    steps = verify["steps"]
    assert not any(
        "mcpb/node_modules" in step.get("run", "")
        or "npm" in step.get("run", "")
        or step.get("uses", "").startswith("actions/setup-node@")
        for step in steps
    )
    (setup_uv,) = [s for s in steps if s.get("uses", "").startswith("astral-sh/")]
    assert setup_uv["with"]["version"] == "${{ steps.uv.outputs.version }}"
    assert JOBS["bundle"]["outputs"]["uv"] == "${{ steps.uv.outputs.version }}"
    (checkout,) = [
        s for s in steps if s.get("uses", "").startswith("actions/checkout@")
    ]
    assert checkout["with"]["ref"] == "${{ needs.plan.outputs.tag }}"
    rebuild = _step("bundle-verify", "Build the bundle again")["run"]
    assert "scripts/build_bundle.py --out" in rebuild and "--find-links" not in rebuild
    assert (
        "--check-archive" in _step("bundle-verify", "The archive is this build")["run"]
    )
    name = "The bundle is this version's"
    assert _step("bundle-verify", name) == _step("bundle", name)
    assert "bundle-verify" in JOBS["bundle-attest"]["needs"]


@pytest.mark.parametrize("version", ["0.11.24", "1.0.0"])
def test_the_verify_job_takes_only_a_uv_version(version, tmp_path):
    name = "The uv the bundle was locked with"
    ran = _run("bundle-verify", name, tmp_path, UV_VERSION=version)
    assert ran.status == 0 and ran.outputs == {"version": version}
    for wrong in ("", "latest", "0.11.24; curl example.test", "0.11"):
        ran = _run("bundle-verify", name, tmp_path, UV_VERSION=wrong)
        assert ran.status != 0 and ran.outputs == {}, wrong


def test_the_bundle_is_attached_under_one_name():
    step = _step(
        "make-public", "Attach the wheel, the sdist, the skill zip and the bundle"
    )
    assert "bundle-dist/op-mcp.mcpb" in step["run"].split()
    assert "bundle-attest" in JOBS["make-public"]["needs"]


# --- scripts/set_version.py ---------------------------------------------------

VERSIONED = [*set_version.FILES, ".release-please-manifest.json"]
SETUP = [
    *VERSIONED,
    "release-please-config.json",
    set_version.RELEASE_WORKFLOW,
    ".python-version",
    "scripts/set_version.py",
    "scripts/plugin_constraints.py",
]


def _manifest_version(root: Path = ROOT) -> str:
    return json.loads(
        (root / ".release-please-manifest.json").read_text(encoding="utf-8")
    )["."]


def _copy(root: Path, names=SETUP) -> Path:
    """The files as a commit of main has them, at release_setup.BASE."""
    release_setup.copy(root, names, set_version)
    return root


def _candidate_of(version: str) -> str:
    major, minor, patch = (int(n) for n in version.split("."))
    return f"{major}.{minor + 1}.0rc1"


def test_set_version_sets_what_release_please_sets():
    config = json.loads(
        (ROOT / "release-please-config.json").read_text(encoding="utf-8")
    )
    extra = {f["path"] for f in config["packages"]["."]["extra-files"]}
    assert set(set_version.FILES) == {"pyproject.toml"} | extra


def test_the_release_workflow_has_the_step_set_version_looks_for():
    assert set_version.RC_STEP in (ROOT / set_version.RELEASE_WORKFLOW).read_text(
        encoding="utf-8"
    )


def test_set_version_changes_only_the_version(tmp_path: Path):
    root = _copy(tmp_path)
    old = _manifest_version(root)
    new = _candidate_of(old)
    main = {
        name: (root / name).read_text(encoding="utf-8").splitlines()
        for name in set_version.FILES
        if name != set_version.CONSTRAINTS  # below
    }
    assert set_version.main([new, "--root", str(root)]) == 0
    for name, before in main.items():
        after = (root / name).read_text(encoding="utf-8").splitlines()
        assert len(before) == len(after), name
        changed = [(b, a) for b, a in zip(before, after, strict=True) if b != a]
        assert changed, name
        for b, a in changed:
            assert old in b, (name, b)
            assert a == b.replace(old, new), (name, a)
    assert _manifest_version(root) == old  # release-please's, untouched
    # The invariants the release build's tests check.
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(rf'^version = "{re.escape(new)}"$', pyproject, re.M)
    lock = (root / "uv.lock").read_text(encoding="utf-8")
    assert f'name = "op-mcp"\nversion = "{new}"\n' in lock
    plugin = json.loads((root / set_version.PLUGIN_JSON).read_text(encoding="utf-8"))
    assert plugin["version"] == new
    constraints = (root / "plugins/op-mcp/constraints.txt").read_text(encoding="utf-8")
    assert f"op-mcp=={new}  # x-release-please-version" in constraints
    assert plugin_constraints.pinned_for(constraints) == new
    readme = (root / "README.md").read_text(encoding="utf-8")
    assert f"op-mcp=={new}" in readme and f"op-mcp=={old}" not in readme


def test_set_version_pins_the_plugins_dependencies_from_the_lock(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    """As the release pull request does (#284), so the release build's check
    of the pins against the tag's uv.lock passes for a candidate too."""
    root = _copy(tmp_path)
    new = _candidate_of(_manifest_version(root))
    lock = (root / "uv.lock").read_text(encoding="utf-8")
    assert set_version.main([new, "--root", str(root)]) == 0
    pins = plugin_constraints.runtime_pins(
        tomllib.loads(lock),
        (root / ".python-version").read_text(encoding="utf-8").strip(),
    )
    constraints = (root / set_version.CONSTRAINTS).read_text(encoding="utf-8")
    assert constraints == plugin_constraints.render(new, pins)
    # The release build's step, on the candidate's tree.
    check = ["--check", "--lock", str(root / "uv.lock")]
    assert plugin_constraints.main(check, root=root) == 0, capsys.readouterr()


def test_set_version_refuses_a_lock_it_cant_pin_from(tmp_path: Path):
    root = _copy(tmp_path)
    lock = root / "uv.lock"
    lock.write_text(
        lock.read_text(encoding="utf-8").replace("version = 1\n", "version = 9\n", 1),
        encoding="utf-8",
        newline="\n",
    )
    with pytest.raises(set_version.Refused, match="can't pin from uv.lock"):
        set_version.plan(root, _candidate_of(_manifest_version(root)))


@pytest.mark.parametrize(
    "version",
    [
        "2.0.0",
        "2.0.0-rc.1",
        "2.0.0a1",
        "2.0.0b1",
        "2.0",
        "2.0.0rc0",
        "2.0.0rc1.dev1",
        "",
        "2.0.0rc1\n",
        "2.0.00rc1",
        "02.0.0rc1",
        "\u0662.0.0rc1",
    ],
)
def test_set_version_makes_only_release_candidates(version: str, tmp_path: Path):
    root = _copy(tmp_path)
    with pytest.raises(set_version.Refused, match="not a release candidate"):
        set_version.plan(root, version)


def test_set_version_needs_a_version_above_the_last_release(tmp_path: Path):
    root = _copy(tmp_path)
    old = _manifest_version(root)
    with pytest.raises(set_version.Refused, match="not above"):
        set_version.plan(root, f"{old}rc1")


def test_set_version_starts_from_a_commit_of_main(tmp_path: Path):
    """Twice in a row, or on a root whose version isn't its manifest's."""
    root = _copy(tmp_path)
    new = _candidate_of(_manifest_version(root))
    assert set_version.main([new, "--root", str(root)]) == 0
    assert set_version.main([new.replace("rc1", "rc2"), "--root", str(root)]) == 1


def test_set_version_refuses_a_base_without_release_candidates(tmp_path: Path):
    """A run on the candidate's tag uses the tag's release.yml: an older one
    would move the release branch and mark the candidate latest."""
    root = _copy(tmp_path)
    workflow = root / set_version.RELEASE_WORKFLOW
    workflow.write_text(
        workflow.read_text(encoding="utf-8").replace(
            set_version.RC_STEP, "name: Other"
        ),
        encoding="utf-8",
    )
    with pytest.raises(set_version.Refused, match="predates release candidates"):
        set_version.plan(root, _candidate_of(_manifest_version(root)))


def test_set_version_refuses_files_release_please_would_not_set(tmp_path: Path):
    root = _copy(tmp_path)
    config = root / "release-please-config.json"
    data = json.loads(config.read_text(encoding="utf-8"))
    data["packages"]["."]["extra-files"].append({"type": "generic", "path": "x.txt"})
    config.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(set_version.Refused, match="extra-files"):
        set_version.plan(root, _candidate_of(_manifest_version(root)))


def test_set_version_refuses_another_version_between_the_markers(tmp_path: Path):
    """release-please would rewrite it too; the script doesn't guess."""
    root = _copy(tmp_path)
    readme = root / "README.md"
    readme.write_text(
        readme.read_text(encoding="utf-8").replace(
            "<!-- x-release-please-end -->",
            "pip install other==3.2.1\n<!-- x-release-please-end -->",
            1,
        ),
        encoding="utf-8",
    )
    with pytest.raises(set_version.Refused, match="3.2.1"):
        set_version.plan(root, _candidate_of(_manifest_version(root)))


# --- scripts/release_checks.py: scratch repositories --------------------------

REPO = "LS-Instruments/op-mcp"
NOT_FOUND = (1, "", "gh: Not Found (HTTP 404)\n")


class FakeGitHub:
    """gh api answers: tags that exist, published prereleases; logs calls.
    listing: the answer to the matching-refs listing instead, when set (a
    failure, say)."""

    # The refs GitHub answers per page: without --paginate, gh gets only
    # the first page.
    PAGE = 30

    def __init__(
        self,
        tags=(),
        prereleases=(),
        error: str | None = None,
        listing: tuple[int, str, str] | None = None,
    ):
        self.tags, self.prereleases, self.error = set(tags), set(prereleases), error
        self.listing = listing
        self.calls: list[list[str]] = []

    def __call__(self, args: list[str]) -> tuple[int, str, str]:
        self.calls.append(args)
        if self.error:
            return 1, "", self.error
        path = next(a for a in args[1:] if a.startswith("repos/"))
        if match := re.fullmatch(rf"repos/{REPO}/git/matching-refs/(tags/.+)", path):
            if self.listing:
                return self.listing
            # A prefix, in GitHub's order (the refs' names).
            refs = sorted(
                f"refs/tags/{t}" for t in self.tags if f"tags/{t}".startswith(match[1])
            )
            if "--paginate" not in args:
                refs = refs[: self.PAGE]
            assert args[args.index("--jq") + 1] == ".[].ref"
            return 0, "".join(f"{r}\n" for r in refs), ""
        if match := re.fullmatch(rf"repos/{REPO}/git/ref/tags/(.+)", path):
            return (0, "", "") if match[1] in self.tags else NOT_FOUND
        if match := re.fullmatch(rf"repos/{REPO}/releases/tags/(.+)", path):
            return (
                (0, "[false,true]\n", "") if match[1] in self.prereleases else NOT_FOUND
            )
        raise AssertionError(f"unexpected gh call {args}")


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
        encoding="utf-8",
    ).stdout.strip()


def _commit(repo: Path, message: str, change: str | None = None) -> str:
    if change:
        (repo / change).write_text(f"{message}\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "--allow-empty", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _publish_main(repo: Path) -> None:
    """origin/main, as the workflow's checkout (fetch-depth: 0) has it."""
    _git(repo, "update-ref", release_checks.MAIN, "main")


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A copy of the release setup on main, the checkout as the cwd."""
    config = tmp_path / "gitconfig"
    # No maintenance in the background after a commit: a detached `git
    # maintenance` may still hold a lock when the test's next git command
    # runs, more likely while other tests load the machine (#584).
    config.write_text(
        "[user]\n\tname = Test\n\temail = test@example.com\n"
        "[commit]\n\tgpgsign = false\n[tag]\n\tgpgsign = false\n"
        "[init]\n\tdefaultBranch = main\n"
        "[maintenance]\n\tauto = false\n[gc]\n\tauto = 0\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)  # CI's own
    root = tmp_path / "repo"
    root.mkdir()
    _copy(root)
    _git(root, "init", "-q")
    _commit(root, "feat: the release setup")
    _publish_main(root)
    monkeypatch.chdir(root)
    return root


def _candidate(repo: Path, version: str, *, extra=None) -> str:
    """The candidate's version commit on top of HEAD, as CONTRIBUTING says."""
    _git(repo, "switch", "-q", "--detach")
    assert set_version.main([version, "--root", str(repo)]) == 0
    if extra:
        extra(repo)
    sha = _commit(repo, f"chore: {version}")
    _git(repo, "tag", f"v{version}")
    return sha


def _check_candidate(version: str, gh: FakeGitHub, **kw) -> None:
    args = {"event": "workflow_dispatch", "ref": "refs/heads/rc/x", "publish": False}
    release_checks.check_candidate(version, repo=REPO, gh=gh, **(args | kw))


RC = "2.0.0rc1"


def test_a_release_candidate_is_main_plus_its_version(repo: Path):
    _candidate(repo, RC)
    gh = FakeGitHub()
    _check_candidate(RC, gh)
    _check_candidate(RC, gh, ref=f"refs/tags/v{RC}", publish=True)
    # The singular endpoint: the plural one would match v2.0.0rc1 itself.
    assert gh.calls[0][:2] == ["api", f"repos/{REPO}/git/ref/tags/v2.0.0"]
    assert "--silent" in gh.calls[0]


@pytest.mark.parametrize(
    "extra",
    [
        lambda r: (r / "README.md").write_text(
            (r / "README.md").read_text(encoding="utf-8") + "more\n", encoding="utf-8"
        ),
        lambda r: (r / "new-file.txt").write_text("added\n", encoding="utf-8"),
        lambda r: (r / "release-please-config.json").unlink(),
        lambda r: (r / "uv.lock").write_text(
            (r / "uv.lock")
            .read_text(encoding="utf-8")
            .replace('version = "', 'version = "9', 1),
            encoding="utf-8",
        ),
    ],
    ids=["changed", "added", "removed", "lock"],
)
def test_a_release_candidate_with_anything_else_is_refused(repo: Path, extra):
    _candidate(repo, RC, extra=extra)
    with pytest.raises(release_checks.Refused, match="not its parent plus"):
        _check_candidate(RC, FakeGitHub())


def test_a_release_candidate_is_made_from_a_commit_of_main(repo: Path):
    _git(repo, "switch", "-q", "-c", "topic")
    _commit(repo, "fix: not merged yet", "topic.txt")
    _candidate(repo, RC)
    with pytest.raises(release_checks.Refused, match="not a commit of main"):
        _check_candidate(RC, FakeGitHub())


def test_a_release_candidate_is_one_commit(repo: Path):
    base = _git(repo, "rev-parse", "HEAD")
    _git(repo, "switch", "-q", "-c", "side")
    _commit(repo, "docs: side", "side.txt")
    _git(repo, "switch", "-q", "--detach", base)
    _git(repo, "merge", "-q", "--no-ff", "-m", "Merge side", "side")
    with pytest.raises(release_checks.Refused, match="2 parents"):
        _check_candidate(RC, FakeGitHub())


def test_a_release_candidate_needs_a_base_that_knows_them(repo: Path):
    (repo / "scripts" / "set_version.py").unlink()
    _commit(repo, "chore: an old main")
    _publish_main(repo)
    _git(repo, "switch", "-q", "--detach")
    _copy(repo, ["scripts/set_version.py"])
    assert set_version.main([RC, "--root", str(repo)]) == 0
    (repo / "scripts" / "set_version.py").unlink()
    _commit(repo, f"chore: {RC}")
    with pytest.raises(release_checks.Refused, match="predates release candidates"):
        _check_candidate(RC, FakeGitHub())


def test_no_release_candidate_after_its_final(repo: Path):
    _candidate(repo, RC)
    with pytest.raises(release_checks.Refused, match="v2.0.0 exists"):
        _check_candidate(RC, FakeGitHub(tags={"v2.0.0"}))


def test_the_final_tag_lookup_fails_closed(repo: Path):
    _candidate(repo, RC)
    with pytest.raises(release_checks.Refused, match="Could not tell"):
        _check_candidate(RC, FakeGitHub(error="gh: Server Error (HTTP 502)"))


# #478: the dry run on the rc branch, and the run on the tag that publishes.
RUNS = [
    pytest.param({}, id="dry-run"),
    pytest.param({"ref": f"refs/tags/v{RC}", "publish": True}, id="publish"),
]


@pytest.mark.parametrize("run", RUNS)
@pytest.mark.parametrize("higher", ["v2.0.0rc2", "v2.0.0rc10"])
def test_a_release_candidate_never_follows_a_higher_one(repo: Path, run, higher):
    """rc1 after rc2 was tagged (by hand: release_candidate.py refuses it
    too): the final's check would take rc2, the highest number, as its last
    candidate, and testers an older candidate as the newest. rc10 too: the
    listing matches a prefix, and rc1's is also rc10's."""
    _candidate(repo, RC)
    gh = FakeGitHub(tags={f"v{RC}", higher})
    number = int(higher.rpartition("rc")[2])
    with pytest.raises(release_checks.Refused) as refused:
        _check_candidate(RC, gh, **run)
    assert f"{higher} exists" in str(refused.value)
    assert f"make 2.0.0rc{number + 1} instead" in str(refused.value)


@pytest.mark.parametrize("run", RUNS)
def test_the_highest_of_the_higher_candidates_is_named(repo: Path, run):
    """The next number is above all of them, not only above the first."""
    _candidate(repo, RC)
    gh = FakeGitHub(tags={f"v{RC}", "v2.0.0rc2", "v2.0.0rc10", "v2.0.0rc3"})
    with pytest.raises(release_checks.Refused, match="v2.0.0rc10 exists.*rc11"):
        _check_candidate(RC, gh, **run)


@pytest.mark.parametrize("publish", [False, True], ids=["dry-run", "publish"])
def test_a_release_candidate_may_follow_a_lower_one_or_another_finals(
    repo: Path, publish: bool, capsys
):
    """rc10 after rc1 and rc9 (rc10 is no prefix of rc1's tags); the
    candidates of other finals, below and above, count for nothing; when
    publishing, the candidate's own tag exists, and the same number is not a
    higher one."""
    version = "2.0.0rc10"
    _candidate(repo, version)
    tags = {"v2.0.0rc1", "v2.0.0rc9", "v1.9.0rc11", "v2.0.1rc12", "v2.1.0rc20"}
    gh = FakeGitHub(tags=tags | {f"v{version}"})
    run = {"ref": f"refs/tags/v{version}", "publish": True} if publish else {}
    _check_candidate(version, gh, **run)
    assert "nor a higher candidate" in capsys.readouterr().out
    listed = [c for c in gh.calls if any("matching-refs" in a for a in c)]
    assert len(listed) == 1
    assert f"repos/{REPO}/git/matching-refs/tags/v2.0.0rc" in listed[0]


def test_the_candidate_lookup_reads_every_page(repo: Path):
    """GitHub answers a page at a time: rc40 is on the second, in its order."""
    version = "2.0.0rc39"
    _candidate(repo, version)
    gh = FakeGitHub(tags={f"v2.0.0rc{n}" for n in range(1, 41)})
    with pytest.raises(release_checks.Refused, match="v2.0.0rc40 exists"):
        _check_candidate(version, gh)


@pytest.mark.parametrize("run", RUNS)
@pytest.mark.parametrize(
    "listing",
    [
        (1, "", "gh: Server Error (HTTP 502)\n"),
        # Unlike a missing tag's, a 404 is no "none" here: GitHub answers
        # an empty list when no tag matches.
        NOT_FOUND,
        (1, "refs/tags/v2.0.0rc1\n", "gh: Bad credentials (HTTP 401)\n"),
    ],
    ids=["502", "404", "partial"],
)
def test_the_candidate_lookup_fails_closed(repo: Path, run, listing):
    _candidate(repo, RC)
    gh = FakeGitHub(tags={f"v{RC}"}, listing=listing)
    with pytest.raises(release_checks.Refused, match="Could not list the tags"):
        _check_candidate(RC, gh, **run)


def test_higher_candidates_reads_only_candidates_of_the_same_final():
    """The listing matches a prefix, and anything may come back: only the
    canonical tags of the same final, above N, count, in order."""
    out = (
        "".join(
            f"refs/tags/{t}\n"
            for t in [
                "v2.0.0rc12",
                "v2.0.0rc1",
                "v2.0.0rc2",
                "v2.0.0rc012",  # not canonical
                "v2.0.0rc13-old",
                "v2.0.0rc14.post1",
                "v2.0.1rc15",
                "v2.0.0",
                "v2.0.0rc3",
            ]
        )
        + "garbage\n\n"
    )
    gh = FakeGitHub(listing=(0, out, ""))
    assert release_checks.higher_candidates(REPO, "2.0.0rc2", gh) == [3, 12]
    assert release_checks.higher_candidates(REPO, "2.0.0rc12", gh) == []
    assert [c[:2] for c in gh.calls] == [["api", "--paginate"]] * 2
    with pytest.raises(release_checks.Refused):
        release_checks.higher_candidates(REPO, "2.0.0", gh)


def test_main_refuses_a_candidate_below_a_higher_one(
    repo: Path, actions_env, monkeypatch: pytest.MonkeyPatch, capsys
):
    """As the workflow runs it, on the tag that publishes."""
    _candidate(repo, RC)
    monkeypatch.setenv("GITHUB_REF", f"refs/tags/v{RC}")
    monkeypatch.setenv("PUBLISH", "true")
    gh = FakeGitHub(tags={f"v{RC}", "v2.0.0rc2"})
    assert release_checks.main(["rc", RC], gh=gh) == 1
    assert "::error::v2.0.0rc2 exists" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("event", "ref", "publish"),
    [
        ("pull_request", "refs/pull/1/merge", False),
        ("push", "refs/heads/main", True),
        ("workflow_dispatch", "refs/heads/main", False),
        ("workflow_dispatch", "refs/tags/v2.0.0rc2", True),
        ("workflow_dispatch", "refs/heads/rc/x", True),
        ("workflow_dispatch", "refs/tags/v2.0.0rc1", False),
        # The right ref, but not a manual run.
        ("push", "refs/tags/v2.0.0rc1", True),
        ("pull_request", "refs/heads/rc/x", False),
    ],
)
def test_a_release_candidate_is_built_only_by_a_manual_run_off_main(
    repo: Path, event: str, ref: str, publish: bool
):
    _candidate(repo, RC)
    with pytest.raises(release_checks.Refused) as refused:
        _check_candidate(RC, FakeGitHub(), event=event, ref=ref, publish=publish)
    if event != "workflow_dispatch":
        assert "only by a manual run" in str(refused.value)


# --- final releases -----------------------------------------------------------

FINAL = "2.0.0"


def _final(repo: Path, *messages: str) -> None:
    """Back on main after a candidate: these commits, then the release."""
    _git(repo, "switch", "-q", "main")
    for i, message in enumerate(messages):
        _commit(repo, message, f"change-{i}.txt")
    _commit(repo, f"chore: release {FINAL}", "CHANGELOG.md")
    _publish_main(repo)


def _check_final(gh: FakeGitHub, publish: bool = False) -> None:
    """The release pull request's dry run by default: vX.Y.Z doesn't exist."""
    release_checks.check_final(FINAL, publish=publish, repo=REPO, gh=gh)


def _published(*tags: str, final: bool = False) -> FakeGitHub:
    """Published candidates; with final, vX.Y.Z exists (it is publishing)."""
    return FakeGitHub(
        tags={*tags, *([f"v{FINAL}"] if final else [])}, prereleases=set(tags)
    )


@pytest.mark.parametrize(
    "messages",
    [
        [],
        ["docs: a", "test: b", "ci: c", "refactor(api): d", "style: e", "chore: f"],
        ["Docs: capitalised"],
    ],
)
def test_a_final_release_after_its_candidate(repo: Path, messages: list[str]):
    _candidate(repo, RC)
    _final(repo, *messages)
    _check_final(_published(f"v{RC}"))
    _check_final(_published(f"v{RC}", final=True), publish=True)


@pytest.mark.parametrize(
    "message",
    [
        "feat: a",
        "fix(news): b",
        "security: c",
        "perf: d",
        "build: e",
        "revert: f",
        'Revert "docs: g"',
        "refactor!: h",
        "docs(api)!: i",
        "chore: j\n\nBREAKING CHANGE: k",
        "test: l\n\nBREAKING-CHANGE: m",
        "wip",
        "feature: unknown type",
    ],
)
def test_a_final_release_with_a_releasable_change_needs_a_new_candidate(
    repo: Path, message: str
):
    _candidate(repo, RC)
    _final(repo, "docs: fine", message)
    with pytest.raises(
        release_checks.Refused, match="new release candidate"
    ) as refused:
        _check_final(_published(f"v{RC}"))
    assert message.splitlines()[0] in str(refused.value)
    assert "docs: fine" not in str(refused.value)


def test_merge_commits_count_by_their_parents(repo: Path):
    _candidate(repo, RC)
    _git(repo, "switch", "-q", "main")
    _git(repo, "switch", "-q", "-c", "topic")
    _commit(repo, "docs: on a branch", "topic.txt")
    _git(repo, "switch", "-q", "main")
    _git(
        repo,
        "merge",
        "-q",
        "--no-ff",
        "-m",
        "Merge pull request #1 from x/topic",
        "topic",
    )
    _final(repo)
    _check_final(_published(f"v{RC}"))


def test_the_last_candidate_is_the_one_that_counts(repo: Path):
    _candidate(repo, RC)
    _final(repo, "fix: after rc1")
    _git(repo, "reset", "-q", "--hard", "HEAD^")  # drop the release commit
    _publish_main(repo)
    _candidate(repo, "2.0.0rc2")
    _final(repo, "docs: after rc2")
    _check_final(_published(f"v{RC}", "v2.0.0rc2"))
    # Not rc10 < rc2 by text: rc10 is the last.
    _git(repo, "tag", "v2.0.0rc10", f"v{RC}")
    with pytest.raises(release_checks.Refused, match="v2.0.0rc10"):
        _check_final(_published(f"v{RC}", "v2.0.0rc2"))


def test_every_release_gets_a_candidate(repo: Path):
    _final(repo)
    _git(repo, "tag", "v2.0.1rc1")  # another version's candidate
    with pytest.raises(release_checks.Refused, match="has no release candidate"):
        _check_final(_published())


def test_the_last_candidate_was_published(repo: Path):
    """A refused candidate's tag stays; its draft is deleted: make the next."""
    _candidate(repo, RC)
    _final(repo)
    with pytest.raises(release_checks.Refused, match="no published prerelease"):
        _check_final(FakeGitHub(tags={f"v{RC}"}))


def test_the_last_candidate_is_in_the_history_of_the_final(repo: Path):
    """A candidate made from a later commit of main doesn't cover a final
    made before it."""
    older = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "docs: later on main", "later.txt")
    _publish_main(repo)
    _candidate(repo, RC)
    _git(repo, "switch", "-q", "--detach", older)
    with pytest.raises(release_checks.Refused, match="not in the history"):
        _check_final(_published(f"v{RC}"))


def test_a_final_release_is_a_commit_of_main(repo: Path):
    _candidate(repo, RC)
    _final(repo)
    _git(repo, "update-ref", release_checks.MAIN, "main^")
    with pytest.raises(release_checks.Refused, match="not a commit of main"):
        _check_final(_published(f"v{RC}", final=True), publish=True)


def test_the_release_pull_request_dry_run_checks_the_candidate(repo: Path):
    """Not released yet: refused before its tag exists, so no version is lost."""
    _candidate(repo, RC)
    _final(repo, "fix: late")
    gh = FakeGitHub(prereleases={f"v{RC}"})
    with pytest.raises(release_checks.Refused, match="new release candidate"):
        _check_final(gh)
    assert gh.calls[0][1] == f"repos/{REPO}/git/ref/tags/v{FINAL}"


def test_the_dry_run_counts_main_as_it_is_now(repo: Path):
    """A re-run keeps the pull request's old merge commit; a change merged to
    main since then is in the release all the same."""
    _candidate(repo, RC)
    _final(repo)
    pull_request = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "fix: merged after the pull request's merge commit", "late.txt")
    _publish_main(repo)
    _git(repo, "switch", "-q", "--detach", pull_request)
    with pytest.raises(release_checks.Refused, match="fix: merged after"):
        _check_final(_published(f"v{RC}"))


def _no_candidate(repo: Path) -> None:
    _git(repo, "tag", "-d", f"v{RC}")
    _final(repo)


def _unpublished_candidate(repo: Path) -> None:
    _final(repo)
    _candidate(repo, "2.0.0rc2")
    _git(repo, "switch", "-q", "main")


def _candidate_from_a_later_commit(repo: Path) -> None:
    _git(repo, "switch", "-q", "main")
    _git(repo, "tag", "-d", f"v{RC}")
    older = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "docs: later on main", "later.txt")
    _publish_main(repo)
    _candidate(repo, RC)
    _git(repo, "switch", "-q", "--detach", older)


@pytest.mark.parametrize(
    ("setup", "warning"),
    [
        (lambda repo: _final(repo, "fix: late"), "new release candidate"),
        (_no_candidate, "has no release candidate"),
        (_unpublished_candidate, "v2.0.0rc2"),
        (_candidate_from_a_later_commit, "not in the history"),
    ],
    ids=["releasable-change", "no-candidate", "unpublished-candidate", "later-base"],
)
def test_publishing_a_final_only_warns_about_its_candidate(
    repo: Path, setup, warning: str, capsys, monkeypatch, tmp_path: Path
):
    """When the release pull request was merged on a stale check, its tag
    exists and no candidate can follow it: refusing would lose the version."""
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    _candidate(repo, RC)
    setup(repo)
    capsys.readouterr()  # set_version's output
    _check_final(_published(f"v{RC}", final=True), publish=True)
    captured = capsys.readouterr()
    assert captured.out.startswith("::warning::Published anyway")
    assert warning in captured.err
    assert summary.read_text(encoding="utf-8").startswith(
        "> [!WARNING]\n> Published anyway"
    )
    assert warning in summary.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "error", ["gh: Server Error (HTTP 502)", "gh: Forbidden (HTTP 403)"]
)
def test_publishing_a_final_fails_closed_on_the_release_lookup(
    repo: Path, error: str, capsys
):
    """A lookup that failed decides nothing: it refuses, not warns, and a
    re-run of the failed jobs can pass."""
    _candidate(repo, RC)
    _final(repo)
    capsys.readouterr()
    with pytest.raises(release_checks.Refused, match="Could not read") as refused:
        _check_final(FakeGitHub(error=error), publish=True)
    assert not isinstance(refused.value, release_checks.NotCovered)
    assert "::warning::" not in capsys.readouterr().out


def test_a_dry_run_of_a_released_version_checks_nothing(repo: Path):
    _final(repo, "feat: no candidate at all")
    _check_final(FakeGitHub(tags={f"v{FINAL}"}), publish=False)


def test_a_dry_run_fails_closed_on_the_tag_lookup(repo: Path):
    _final(repo)
    with pytest.raises(release_checks.Refused, match="Could not tell"):
        _check_final(FakeGitHub(error="gh: Forbidden (HTTP 403)"), publish=False)


# --- the entry point ----------------------------------------------------------


@pytest.fixture
def actions_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("GITHUB_REF", "refs/heads/rc/x")
    monkeypatch.setenv("PUBLISH", "false")


def test_main_runs_the_checks_of_the_kind(repo: Path, actions_env, capsys):
    _candidate(repo, RC)
    assert release_checks.main(["rc", RC], gh=FakeGitHub()) == 0
    assert release_checks.main(["final", RC], gh=FakeGitHub()) == 1
    assert "2.0.0rc1 is a release candidate, not 'final'" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("PUBLISH", ""),
        ("PUBLISH", "True"),
        ("PUBLISH", None),
        ("GITHUB_REPOSITORY", None),
    ],
)
def test_main_fails_closed_on_its_environment(
    repo: Path, actions_env, monkeypatch: pytest.MonkeyPatch, variable, value
):
    _candidate(repo, RC)
    if value is None:
        monkeypatch.delenv(variable)
    else:
        monkeypatch.setenv(variable, value)
    assert release_checks.main(["rc", RC], gh=FakeGitHub()) == 1


@pytest.mark.parametrize(
    "argv", [[], ["rc"], ["beta", "2.0.0b1"], ["final", "2.0.0a1"]]
)
def test_main_fails_closed_on_its_arguments(argv, actions_env, capsys):
    assert release_checks.main(argv, gh=FakeGitHub()) == 1
    assert "::error::" in capsys.readouterr().out


# The release notes (#526): CHANGELOG.md's section names every commit of a
# visible type since the last final release.


def _changelog(repo: Path, listed: list[str], older: list[str] = ()) -> None:
    """CHANGELOG.md as release-please writes it: FINAL's section listing these
    SHAs, above 1.0.0's."""

    def entries(shas):
        return "".join(
            f"* an entry ([{s[:7]}](https://github.com/{REPO}/commit/{s}))\n"
            for s in shas
        )

    (repo / "CHANGELOG.md").write_text(
        f"# Changelog\n\n## [{FINAL}](https://example.test) (2026-12-12)\n\n"
        f"### Bug Fixes\n\n{entries(listed)}\n"
        f"## [1.0.0](https://example.test) (2026-12-01)\n\n{entries(older)}",
        encoding="utf-8",
    )
    _commit(repo, f"chore: release {FINAL}")


def _since_last_release(repo: Path) -> dict[str, str]:
    """v1.0.0 on the setup commit, then a commit of each kind."""
    _git(repo, "tag", "v1.0.0")
    messages = [
        "fix(news): a",
        "feat!: b",
        "build: c",
        "security: d",
        "docs: e",
        "refactor!: f",
        'Revert "fix: g"',
        "feature: an unknown type",
    ]
    return {m: _commit(repo, m, f"n{i}.txt") for i, m in enumerate(messages)}


def test_the_notes_name_every_releasable_commit(repo: Path, capsys):
    shas = _since_last_release(repo)
    shown = [shas[m] for m in ("fix(news): a", "feat!: b", "build: c", "security: d")]
    _changelog(repo, shown)
    release_checks.check_notes(FINAL)
    assert "every releasable commit since v1.0.0" in capsys.readouterr().out


def test_notes_missing_a_releasable_commit_are_refused(repo: Path):
    """Only the types release-please-config.json shows count: a hidden type
    (breaking or not), a revert release-please can't parse and an unknown
    type have no entry with a SHA."""
    shas = _since_last_release(repo)
    _changelog(repo, [shas["fix(news): a"]], older=[shas["build: c"]])
    with pytest.raises(release_checks.Refused, match="misses 3 releasable") as refused:
        release_checks.check_notes(FINAL)
    message = str(refused.value)
    for subject in ("feat!: b", "build: c", "security: d"):
        assert subject in message  # build: c is listed under 1.0.0 only
    for subject in ("fix(news): a", "docs: e", "refactor!: f", "Revert", "unknown"):
        assert subject not in message
    assert "commit-search-depth" in message


def test_the_notes_count_from_the_newest_final_release(repo: Path):
    """Not a candidate's tag, and not an older final's."""
    _git(repo, "tag", "v0.9.0")
    old = _commit(repo, "fix: before 1.0.0", "old.txt")
    _git(repo, "tag", "v1.0.0")
    new = _commit(repo, "fix: after 1.0.0", "new.txt")
    _git(repo, "tag", f"v{RC}")
    _changelog(repo, [new])
    release_checks.check_notes(FINAL)
    assert release_checks.previous_final(FINAL) == "v1.0.0"
    assert old not in release_checks.changelog_section(FINAL)


def test_without_an_earlier_release_the_notes_are_not_compared(repo: Path, capsys):
    _commit(repo, "fix: a", "a.txt")
    release_checks.check_notes(FINAL)
    assert "no earlier final release" in capsys.readouterr().out


def test_notes_without_the_versions_section_are_refused(repo: Path):
    _git(repo, "tag", "v1.0.0")
    (repo / "CHANGELOG.md").write_text(
        "# Changelog\n\n## [1.0.0](x)\n", encoding="utf-8"
    )
    _commit(repo, "chore: release")
    with pytest.raises(release_checks.Refused, match=f"no section for {FINAL}"):
        release_checks.check_notes(FINAL)


def test_the_release_pull_request_dry_run_checks_the_notes(repo: Path):
    _git(repo, "tag", "v1.0.0")
    fix = _commit(repo, "fix: before the candidate", "a.txt")
    _candidate(repo, RC)
    _git(repo, "switch", "-q", "main")
    _changelog(repo, [])
    _publish_main(repo)
    with pytest.raises(release_checks.Refused, match="misses 1 releasable") as refused:
        _check_final(_published(f"v{RC}"))
    assert fix[:12] in str(refused.value)
    # When publishing, the notes are the tag's already: not checked again.
    _check_final(_published(f"v{RC}", final=True), publish=True)


def test_the_visible_types_are_release_please_configs():
    assert release_checks.visible_types(ROOT / "release-please-config.json") == {
        "feat",
        "fix",
        "security",
        "perf",
        "revert",
        "build",
    }
