"""The rulesets in .github/rulesets/ fit the workflows they require (#272).

The ruleset on main requires checks by name. A required check that no job
reports blocks every merge, and so does one whose job can be left out of a
pull request (a path filter, an `if:` that skips the job without reporting).
So each required check must be the name of exactly one job, in a workflow
that starts on every pull request, and that job must always report.
CONTRIBUTING.md, "Repository settings", says how the files are applied.
"""

import fnmatch
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from system_env import posix_only

ROOT = Path(__file__).resolve().parent.parent
RULESETS = ROOT / ".github" / "rulesets"
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
GITHUB_ACTIONS = 15368  # the GitHub Actions app: only its check runs count


def _ruleset(name: str) -> dict:
    return json.loads((RULESETS / f"{name}.json").read_text(encoding="utf-8"))


def _rules(ruleset: dict) -> dict[str, dict]:
    return {rule["type"]: rule.get("parameters", {}) for rule in ruleset["rules"]}


def _workflow(path: Path) -> dict:
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    workflow["on"] = workflow.pop(True, workflow.get("on"))  # YAML 1.1: on is True
    return workflow


def _jobs_named(context: str) -> list[tuple[Path, dict, dict]]:
    found = []
    for path in WORKFLOWS:
        workflow = _workflow(path)
        for job in workflow.get("jobs", {}).values():
            if job.get("name") == context:
                found.append((path, workflow, job))
    return found


REQUIRED = [
    check["context"]
    for check in _rules(_ruleset("main"))["required_status_checks"][
        "required_status_checks"
    ]
]


@pytest.mark.parametrize("context", REQUIRED)
def test_a_required_check_is_one_job_that_always_reports(context: str):
    found = _jobs_named(context)
    assert len(found) == 1, f"{context!r} is the name of {len(found)} jobs"
    path, workflow, job = found[0]
    triggers = workflow["on"]
    assert "pull_request" in triggers, f"{path.name} doesn't run on pull requests"
    pull_request = triggers["pull_request"] or {}
    assert not {"paths", "paths-ignore", "branches", "branches-ignore", "types"} & set(
        pull_request
    ), f"{path.name} doesn't start on every pull request"
    # A job skipped because a job it needs failed would count as passing.
    expected = "always()" if "needs" in job else None
    assert job.get("if") == expected, f"{context!r} can be skipped without reporting"
    assert "strategy" not in job, f"{context!r} is a matrix job"


@pytest.mark.parametrize("context", [c for c in REQUIRED if c.endswith(" result")])
def test_a_result_job_needs_every_job_of_its_workflow(context: str):
    """A gated job left out of the result job's needs could fail while the
    required check stays green."""
    path, workflow, job = _jobs_named(context)[0]
    others = {name for name, other in workflow["jobs"].items() if other is not job}
    # ci.yml's other required checks report for themselves (#203).
    others -= {
        name
        for name, other in workflow["jobs"].items()
        if other.get("name") in REQUIRED
    }
    others -= {"report"}  # audit.yml's nightly issue: runs after the result
    others -= {"conformance"}  # ci.yml's "MCP conformance": informational for now
    others -= {"coverage-badge"}  # ci.yml's badge: on main only, after the tests
    others -= {"unit-changes"}  # ci.yml's gate of "Unit tests", which reports itself
    if path.name == "ci.yml":
        others -= {"test", "test-legacy"}  # the two eras: "Unit tests" reports them
    assert set(job["needs"]) == others, path.name


def test_the_extension_job_is_required_through_its_result_job():
    """The Claude Desktop extension job runs only when what the bundle is
    built from changed (#203; decided on the issue, comment 7462552971), so
    "Claude Desktop extension result" is the required check, not the job."""
    ci = _workflow(ROOT / ".github" / "workflows" / "ci.yml")
    jobs = ci["jobs"]
    assert jobs["bundle"]["name"] not in REQUIRED
    assert jobs["bundle-changes"]["uses"] == "$/.github/workflows/changes.yml"
    assert jobs["bundle"]["needs"] == "bundle-changes"
    assert jobs["bundle"]["if"] == "needs.bundle-changes.outputs.run == 'true'"
    assert "Claude Desktop extension result" in REQUIRED
    path, _, job = _jobs_named("Claude Desktop extension result")[0]
    assert path.name == "ci.yml"
    assert set(job["needs"]) == {"bundle-changes", "bundle"}
    (step,) = job["steps"]
    assert 'all(.[]; .result == "success" or .result == "skipped")' in step["run"]


def test_unit_tests_reports_both_eras():
    """The suite runs in the two MCP eras as parallel jobs (#543); "Unit
    tests", the required check, needs both. A skipped legacy era passes only
    when the gate found a docs-only pull request (#542), and the gate's own
    failure doesn't fail it: both eras then run the full suite."""
    ci = _workflow(ROOT / ".github" / "workflows" / "ci.yml")
    jobs = ci["jobs"]
    assert "Unit tests" in REQUIRED
    path, _, job = _jobs_named("Unit tests")[0]
    assert path.name == "ci.yml"
    assert job == jobs["test-result"]
    assert set(job["needs"]) == {"unit-changes", "test", "test-legacy"}
    for era in ("test", "test-legacy"):
        assert jobs[era]["name"] not in REQUIRED
        assert jobs[era]["needs"] == "unit-changes"
        assert jobs[era]["if"].startswith("always()")
        assert "strategy" not in jobs[era]
    legacy = jobs["test-legacy"]
    assert legacy["env"] == jobs["test"]["env"]  # FASTMCP_MCP_CAMELCASE_COMPAT
    assert legacy["timeout-minutes"] == jobs["test"]["timeout-minutes"]
    assert jobs["coverage-badge"]["needs"] == "test"  # the era with coverage


def _needs(gate: str, run: str | None, test: str, legacy: str) -> dict:
    outputs = {} if run is None else {"run": run}
    return {
        "unit-changes": {"result": gate, "outputs": outputs},
        "test": {"result": test, "outputs": {}},
        "test-legacy": {"result": legacy, "outputs": {}},
    }


@pytest.mark.skipif(shutil.which("jq") is None, reason="needs jq, as the runner has")
@pytest.mark.parametrize(
    "needs, passes",
    [
        (_needs("success", "true", "success", "success"), True),
        (_needs("success", "false", "success", "skipped"), True),  # docs only
        (_needs("failure", None, "success", "success"), True),  # gate failed: both ran
        (_needs("success", "true", "success", "skipped"), False),
        (_needs("failure", None, "success", "skipped"), False),
        (_needs("skipped", None, "success", "skipped"), False),
        (_needs("success", "true", "success", "failure"), False),
        (_needs("success", "true", "success", "cancelled"), False),
        (_needs("success", "true", "failure", "success"), False),
        (_needs("success", "true", "cancelled", "success"), False),
        (_needs("success", "false", "skipped", "skipped"), False),
    ],
)
def test_unit_tests_passes_only_when_both_eras_did(needs: dict, passes: bool):
    """Runs the result job's step as GitHub does (bash -e), with
    toJSON(needs) in RESULTS."""
    posix_only("/bin/bash")
    ci = _workflow(ROOT / ".github" / "workflows" / "ci.yml")
    (step,) = ci["jobs"]["test-result"]["steps"]
    done = subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        env={"PATH": os.environ["PATH"], "RESULTS": json.dumps(needs)},
        capture_output=True,
        text=True,
        check=False,
        encoding="utf-8",
    )
    assert (done.returncode == 0) is passes, done.stdout + done.stderr


def test_required_checks_come_from_github_actions():
    checks = _rules(_ruleset("main"))["required_status_checks"]
    assert {check["integration_id"] for check in checks["required_status_checks"]} == {
        GITHUB_ACTIONS
    }


def test_main_takes_pull_requests_merged_with_a_merge_commit():
    """CONTRIBUTING.md, Workflow rule 7: merge commits, never squash or rebase."""
    rules = _rules(_ruleset("main"))
    assert rules["pull_request"]["allowed_merge_methods"] == ["merge"]
    assert {"deletion", "non_fast_forward"} <= set(rules)


def test_release_tags_can_be_created_but_not_moved_or_deleted():
    """release-please creates vX.Y.Z with the workflow token, so creation
    stays allowed; once created, a release tag never changes."""
    ruleset = _ruleset("release-tags")
    assert ruleset["conditions"]["ref_name"]["include"] == ["refs/tags/v*"]
    assert set(_rules(ruleset)) == {"deletion", "non_fast_forward", "update"}


@pytest.mark.parametrize("tag", ["v2.1.0", "v2.0.0rc1", "v2.0.0rc12"])
def test_release_candidate_tags_are_release_tags(tag: str):
    """A maintainer pushes vX.Y.ZrcN (#286); like a release's tag, it can
    never be moved or deleted, so a broken candidate gets the next number."""
    (include,) = _ruleset("release-tags")["conditions"]["ref_name"]["include"]
    assert fnmatch.fnmatchcase(f"refs/tags/{tag}", include)


def test_the_release_branch_only_moves_forward():
    """The Release workflow fast-forwards it (release.yml, force=false), and
    only to a final release: a release candidate's commit is not on main, so
    a later final could never fast-forward it (#286)."""
    ruleset = _ruleset("release-branch")
    assert ruleset["conditions"]["ref_name"]["include"] == ["refs/heads/release"]
    assert set(_rules(ruleset)) == {"deletion", "non_fast_forward"}
    steps = {step.get("name"): step for step in RELEASE["jobs"]["make-public"]["steps"]}
    move = steps["Move the release branch to the tag"]["run"]
    assert "-F force=false" in move
    final, candidate = move.index("final)"), move.index("rc)")
    assert final < move.index("git/refs/heads/release") < candidate
    assert final < move.index("-X POST") < candidate


@pytest.mark.parametrize("name", ["main", "release-tags", "release-branch"])
def test_no_one_bypasses_the_rulesets(name: str):
    ruleset = _ruleset(name)
    assert ruleset["enforcement"] == "active"
    assert ruleset["bypass_actors"] == []


# --- the release workflow's result job (#309) ------------------------------------

RELEASE = _workflow(ROOT / ".github" / "workflows" / "release.yml")
PUBLISHING = {"release-please", "pypi", "ghcr", "make-public"}


def test_only_pull_requests_ask_whether_the_release_setup_changed():
    """Pushes and manual runs publish, or dry-run, as before: they skip the
    changes job, and no publishing job waits for it."""
    jobs = RELEASE["jobs"]
    assert jobs["changes"]["if"] == "github.event_name == 'pull_request'"
    assert jobs["changes"]["uses"] == "$/.github/workflows/changes.yml"
    for name in PUBLISHING:
        assert "changes" not in jobs[name].get("needs", []), name
    # The jobs that need it run when it is skipped (!cancelled()), and let
    # every other event through.
    for name in ("plan", "release-please-check"):
        condition = " ".join(jobs[name]["if"].split())
        assert condition.startswith("!cancelled() &&"), name
        assert "needs.changes.outputs.run == 'true'" in condition, name
    assert (
        "github.event_name != 'pull_request' || needs.changes.outputs.run == 'true'"
        in " ".join(jobs["plan"]["if"].split())
    )


def test_the_dry_run_follows_the_plan_job():
    """Build, image and audit run only after plan succeeds, which a pull
    request outside the release setup skips."""
    for name in ("build", "image", "audit"):
        job = RELEASE["jobs"][name]
        assert job["needs"] == "plan", name
        assert "needs.plan.result == 'success'" in job["if"], name


def _publishes(job: dict) -> bool:
    """Runs only to publish (build, image and audit also run a dry run)."""
    condition = " ".join(job.get("if", "").split())
    return (
        "&& needs.plan.outputs.publish == 'true'" in condition
        or condition.startswith("needs.plan.outputs.publish == 'true'")
    )


def test_a_publishing_job_runs_when_a_job_up_its_chain_was_skipped():
    """A condition with no status function gets success(), which is false
    when any job up the chain was skipped. A tag's run skips changes and
    release-please, so every publishing job was skipped with them (#506). Each
    one checks for itself that its own needs succeeded."""
    jobs = RELEASE["jobs"]
    publishing = {name: job for name, job in jobs.items() if _publishes(job)}
    assert set(publishing) == {
        "pypi",
        "ghcr",
        "bundle-verify",
        "bundle-attest",
        "make-public",
        "deploy-site",
    }
    for name, job in publishing.items():
        condition = " ".join(job["if"].split())
        assert condition.startswith("!cancelled() &&"), name
        needs = job["needs"] if isinstance(job["needs"], list) else [job["needs"]]
        for need in needs:
            assert f"needs.{need}.result == 'success'" in condition, (name, need)


def test_the_bundle_runs_when_a_job_up_its_chain_was_skipped():
    """bundle also runs on a dry run, so it isn't a publishing job above, but
    it sits on the publishing path after pypi (#506)."""
    condition = " ".join(RELEASE["jobs"]["bundle"]["if"].split())
    assert condition.startswith("!cancelled() &&")
    assert "needs.build.result == 'success'" in condition


def test_the_result_fails_a_release_that_published_nothing():
    """A skipped job passes the result's first check, so a release whose
    publishing jobs were all skipped read as green (#506)."""
    steps = RELEASE["jobs"]["result"]["steps"]
    (step,) = [
        s
        for s in steps
        if s.get("name") == "A release that was to be published was published"
    ]
    check = " ".join(step["run"].split())
    assert '.plan.outputs.publish != "true"' in check
    for name in (
        "pypi",
        "ghcr",
        "bundle",
        "bundle-verify",
        "bundle-attest",
        "make-public",
    ):
        assert (
            f".{name}," in check or f'."{name}",' in check or f'."{name}";' in check
        ), name
    assert '.result == "success"' in check


def test_the_release_setup_patterns_match_what_the_release_reads():
    patterns = RELEASE["jobs"]["changes"]["with"]["patterns"].split()

    def matched(path: str) -> bool:
        return any(re.search(p, path) for p in patterns)

    for path in (
        "release-please-config.json",
        ".release-please-manifest.json",
        ".github/workflows/release.yml",
        ".github/workflows/changes.yml",
        ".github/workflows/audit.yml",
        # The Claude Desktop extension it builds (#203)
        "bundle/manifest.json",
        "bundle/pyproject.toml",
        "scripts/build_bundle.py",
        "ci/mcpb/package.json",
        "ci/mcpb/package-lock.json",
    ):
        assert matched(path), path
    for path in ("README.md", "openproject_mcp/server.py", ".github/workflows/ci.yml"):
        assert not matched(path), path


def test_a_fork_cant_pass_the_release_dry_run_by_skipping_it():
    """The dry run needs the branch in this repository; on a fork's pull
    request that changes the release setup it fails rather than skips, so
    "Release result" isn't green on a change nobody checked."""
    job = RELEASE["jobs"]["release-please-check"]
    assert "head.repo.full_name" not in job["if"]
    guard = job["steps"][0]
    assert "head.repo.full_name != github.repository" in guard["if"]
    assert "exit 1" in guard["run"]
