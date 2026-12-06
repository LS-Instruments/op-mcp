"""The nightly canaries past the caps and for MCP specification revisions (#290).

ADR 0001, section 6 (items 3 and 4) and decision 7. scripts/canaries.py finds
the caps, the new revisions, and opens or updates the issues;
.github/workflows/canaries.yml runs it. No network: gh is a fake.
"""

import importlib.util
import json
import re
import sys
import tomllib
from pathlib import Path

import pytest
import yaml
from mcp_types.version import SUPPORTED_PROTOCOL_VERSIONS

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = yaml.safe_load(
    (ROOT / ".github" / "workflows" / "canaries.yml").read_text(encoding="utf-8")
)

_spec = importlib.util.spec_from_file_location(
    "canaries", ROOT / "scripts" / "canaries.py"
)
assert _spec and _spec.loader
canaries = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = canaries  # dataclasses look their module up
_spec.loader.exec_module(canaries)

RUN = "https://example.invalid/run/1"


# --- the caps -----------------------------------------------------------------


def test_every_runtime_dependency_has_a_canary_past_its_cap():
    found = {cap.package: cap for cap in canaries.caps()}
    declared = [
        re.match(r"[A-Za-z0-9._-]+", r).group(0).lower()
        for r in tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
            "project"
        ]["dependencies"]
    ]
    assert sorted(found) == sorted(declared)
    assert all(cap.issue.isdigit() for cap in found.values())


def test_the_sdk_cap_is_its_next_major():
    """The canary past mcp's cap is the one that sees a new MCP SDK major
    (ADR 0001, section 6, item 4): that holds while the cap is a major."""
    mcp = next(cap for cap in canaries.caps() if cap.package == "mcp")
    assert mcp.cap.isdigit(), "mcp's cap is no longer a major: watch SDK majors"


def test_a_dependency_without_a_cap_or_its_issue_is_refused():
    base = '[project]\ndependencies = [\n    "{}",  # {}\n]\n'
    with pytest.raises(ValueError, match="no cap"):
        canaries.caps(base.format("fastmcp>=4", "cap: #278"))
    with pytest.raises(ValueError, match="no `cap: #N`"):
        canaries.caps(base.format("fastmcp>=4,<5", "reviewed later"))
    (cap,) = canaries.caps(base.format("Pydantic-Settings<3,>=2.16", "cap: #9"))
    assert cap == canaries.Cap("pydantic-settings", "3", "9")


def test_a_cap_finding_says_what_was_tried_and_how_it_went():
    cap = canaries.Cap("fastmcp", "5", "278")
    finding = canaries.cap_finding(cap, "5.0.0a1", "fails", RUN)
    assert finding["title"] == "Canary: fastmcp past its cap (<5)"
    assert finding["state"] == "fastmcp 5.0.0a1: fails"
    assert "**fail**" in finding["body"] and RUN in finding["body"]
    assert "#278" in finding["body"]
    with pytest.raises(ValueError):
        canaries.cap_finding(cap, "5.0.0", "broken", RUN)


# --- the specification's revisions -------------------------------------------


def _release(tag, prerelease=False, draft=False):
    return {
        "tag_name": tag,
        "prerelease": prerelease,
        "draft": draft,
        "html_url": f"https://example.invalid/releases/{tag}",
    }


def test_only_released_revisions_newer_than_every_one_served_are_found():
    served = ["2025-11-25", "2026-07-28"]
    releases = [
        _release("2026-07-28"),
        _release("2025-03-26"),  # older: no longer served doesn't make it new
        _release("2024-11-05-final"),
        _release("2027-01-15-RC", prerelease=True),
        _release("2027-01-15", draft=True),
        _release("2027-06-30"),
        _release("2027-03-01"),
    ]
    found = canaries.revisions(releases, served, RUN)
    assert [f["title"] for f in found] == [
        "Canary: MCP specification revision 2027-03-01",
        "Canary: MCP specification revision 2027-06-30",
    ]
    assert all(f["state"] == "published" for f in found)
    assert "`2026-07-28`" in found[0]["body"]


def test_the_revisions_served_today_are_not_new():
    releases = [_release(v) for v in SUPPORTED_PROTOCOL_VERSIONS]
    assert canaries.revisions(releases, list(SUPPORTED_PROTOCOL_VERSIONS), RUN) == []
    with pytest.raises(ValueError):
        canaries.revisions(releases, [], RUN)


# --- the issues ---------------------------------------------------------------


class FakeGh:
    def __init__(self, issues):
        self.issues = issues
        self.calls = []

    def __call__(self, args, stdin):
        self.calls.append((args[:2], args, stdin))
        if args[:2] == ["issue", "list"]:
            return json.dumps(self.issues)
        if args[:2] == ["issue", "create"]:
            return "https://example.invalid/issues/99\n"
        return ""

    def writes(self):
        return [
            (kind, args, stdin) for kind, args, stdin in self.calls if kind[1] != "list"
        ]


FINDING = canaries.cap_finding(canaries.Cap("mcp", "3", "278"), "3.0.0", "fails", RUN)


def _issue(number, state, *states, title=FINDING["title"]):
    texts = [f"text\n\n{canaries._marker(s)}" for s in states]
    return {
        "number": number,
        "title": title,
        "state": state,
        "body": texts[0] if texts else "",
        "comments": [{"body": t} for t in texts[1:]],
    }


def test_a_new_finding_opens_an_issue_with_its_labels_and_state():
    gh = FakeGh(
        [
            _issue(
                5,
                "OPEN",
                "mcp-types 3.0.0: fails",
                title="Canary: mcp-types past its cap (<3)",
            )
        ]
    )
    assert canaries.report([FINDING], "o/r", gh) == [
        "https://example.invalid/issues/99 opened: mcp 3.0.0: fails"
    ]
    ((kind, args, body),) = gh.writes()
    assert kind == ["issue", "create"]
    assert args[args.index("--title") + 1] == FINDING["title"]
    assert args[args.index("--label") + 1] == "area:distribution"
    assert canaries._last_state({"body": body}) == "mcp 3.0.0: fails"


def test_the_same_state_again_changes_nothing():
    for state in ("OPEN", "CLOSED"):
        gh = FakeGh([_issue(7, state, "mcp 3.0.0: passes", "mcp 3.0.0: fails")])
        assert canaries.report([FINDING], "o/r", gh) == [
            "#7 unchanged: mcp 3.0.0: fails"
        ]
        assert gh.writes() == []


def test_a_new_state_comments_on_the_open_issue():
    gh = FakeGh([_issue(7, "OPEN", "mcp 3.0.0a1: passes")])
    assert canaries.report([FINDING], "o/r", gh) == ["#7 updated: mcp 3.0.0: fails"]
    ((kind, args, body),) = gh.writes()
    assert kind == ["issue", "comment"] and args[2] == "7"
    assert "**fail**" in body


def test_a_new_state_after_the_issue_was_closed_opens_a_new_one():
    """Closing acknowledges what the issue reported, not what comes later; the
    newest issue with the title is the one that counts."""
    gh = FakeGh([
        _issue(3, "OPEN", "mcp 3.0.0: fails"),  # older, left open by mistake
        _issue(8, "CLOSED", "mcp 3.0.0a1: passes"),
    ])  # fmt: skip
    assert canaries.report([FINDING], "o/r", gh)[0].endswith("opened: mcp 3.0.0: fails")


def test_nothing_to_report_calls_nothing():
    gh = FakeGh([])
    assert canaries.report([], "o/r", gh) == [] and gh.calls == []


def test_the_state_marker_survives_comment_delimiters_and_newlines():
    state = "x --> y\nz"
    issue = _issue(1, "OPEN", state)
    assert canaries._last_state(issue) == canaries._clean(state) == "x - -> y z"


# --- the workflow -------------------------------------------------------------


def test_only_the_report_job_can_write_and_it_runs_no_canary():
    """The canaries run releases nobody reviewed: they get a read-only token,
    and the job that writes issues installs nothing from them."""
    assert WORKFLOW["permissions"] == {"contents": "read"}
    jobs = WORKFLOW["jobs"]
    for name, job in jobs.items():
        if name != "report":
            assert job.get("permissions", WORKFLOW["permissions"]) == {
                "contents": "read"
            }
    report = jobs["report"]
    assert report["permissions"] == {"contents": "read", "issues": "write"}
    script = "\n".join(step.get("run", "") for step in report["steps"])
    assert "pip install" not in script and "pytest" not in script


def test_pull_requests_run_the_canaries_but_open_no_issues():
    condition = WORKFLOW["jobs"]["report"]["if"]
    assert "github.event_name != 'pull_request'" in condition
    assert "github.ref == 'refs/heads/main'" in condition
    assert "always()" in condition
    on = WORKFLOW[True]  # YAML 1.1 reads the key `on` as True
    assert set(on) == {"schedule", "workflow_dispatch", "pull_request"}


# --- OpenProject releases (#269) ----------------------------------------------


def test_the_matrix_read_is_the_one_github_runs():
    workflow = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "integration.yml").read_text(encoding="utf-8")
    )
    runs = workflow["jobs"]["integration"]["strategy"]["matrix"]["openproject"]
    assert [canaries._dotted(v) for v in canaries.matrix()] == runs


def test_a_matrix_the_canary_cant_read_is_refused():
    with pytest.raises(ValueError, match="no `openproject:` list"):
        canaries.matrix("jobs:\n  x:\n    runs-on: ubuntu-latest\n")
    with pytest.raises(ValueError, match="not a version"):
        canaries.matrix('        openproject:\n          - "18.0"\n')
    with pytest.raises(ValueError, match="one version per major"):
        canaries.matrix(
            '        openproject:\n          - "18.0.0"\n          - "18.0.1"\n'
        )


TESTED = [(15, 5, 1), (16, 6, 10), (17, 9, 10), (18, 0, 1)]


def _op(tag, prerelease=False, draft=False):
    return {"tag_name": tag, "prerelease": prerelease, "draft": draft}


def test_an_up_to_date_matrix_finds_nothing():
    releases = [_op("v18.0.1"), _op("v18.0.0"), _op("v17.9.10"), _op("v14.6.3")]
    # A backport to an older minor isn't newer than the matrix's 17.9.10.
    releases += [_op("v17.8.4"), _op("v15.5.0")]
    assert canaries.openproject(releases, TESTED, RUN) == []


def test_a_new_major_is_found_once_per_major():
    releases = [_op("v19.0.0"), _op("v19.0.1"), _op("v20.0.0-rc1", prerelease=True)]
    (found,) = canaries.openproject(releases, TESTED, RUN)
    assert found["title"] == "Canary: OpenProject 19 released"
    assert found["state"] == "released" and found["labels"] == ["area:compat"]
    assert "19.0.1" in found["body"] and "When a new" in found["body"]


def test_a_newer_release_of_a_tested_major_names_the_newest():
    releases = [
        _op("v17.9.11"),
        _op("v17.10.0"),
        _op("v17.10.1", draft=True),
        _op("v16.6.11-rc", prerelease=True),
        _op("not-a-version"),
    ]
    (found,) = canaries.openproject(releases, TESTED, RUN)
    assert found["title"] == "Canary: OpenProject 17.9.10 is not the newest 17.x"
    assert found["state"] == "newest: 17.10.0"


# --- the MCP conformance suite (#276) -------------------------------------------

PIN = "0.2.0-alpha.12"


def _registry(**tags: str) -> dict:
    return {"name": canaries.SUITE_PACKAGE, "dist-tags": tags}


def test_the_pin_read_is_the_one_ci_installs():
    lock = json.loads(
        (ROOT / ".github" / "conformance" / "package-lock.json").read_text(
            encoding="utf-8"
        )
    )
    package = f"node_modules/{canaries.SUITE_PACKAGE}"
    assert canaries.suite_pin() == lock["packages"][package]["version"]
    with pytest.raises(ValueError, match="not a version"):
        canaries.suite_pin(json.dumps({"dependencies": {canaries.SUITE_PACKAGE: "^1"}}))


def test_versions_are_ordered_as_semver_orders_them():
    ordered = [
        "0.1.16",
        "0.2.0-alpha.2",
        "0.2.0-alpha.12",
        "0.2.0-beta",
        "0.2.0",
        "0.3.0-alpha.0",
        "1.0.0",
    ]
    assert sorted(ordered, key=canaries._npm_version) == ordered


def test_what_dependabot_proposes_is_no_finding():
    """Final releases and the pin's own prerelease line come as Dependabot
    pull requests; an older release under another tag isn't newer."""
    registry = _registry(latest="0.2.0", alpha="0.2.0-alpha.13", old="0.1.16")
    assert canaries.conformance(registry, PIN, RUN) == []
    assert canaries.conformance(_registry(alpha=PIN), PIN, RUN) == []


@pytest.mark.parametrize("pin", [PIN, "0.2.0"])
def test_a_prerelease_a_newer_final_release_supersedes_is_no_finding(pin: str):
    """npm doesn't move `alpha` when a final ships: Dependabot proposes the
    final, which is newer than the prerelease the stale tag still names."""
    registry = _registry(latest="0.3.0", alpha="0.3.0-alpha.9")
    assert canaries.conformance(registry, pin, RUN) == []
    registry = _registry(latest="0.4.0", alpha="0.3.0-alpha.9")
    assert canaries.conformance(registry, pin, RUN) == []
    # A prerelease newer than the newest final is still one to report.
    registry = _registry(latest="0.3.0", alpha="0.4.0-alpha.0")
    (found,) = canaries.conformance(registry, pin, RUN)
    assert found["state"] == "newest: 0.4.0-alpha.0"


def test_a_prerelease_on_a_new_line_is_found():
    registry = _registry(latest="0.1.16", alpha="0.3.0-alpha.1", next="0.3.0-alpha.0")
    (found,) = canaries.conformance(registry, PIN, RUN)
    assert found["title"] == f"Canary: MCP conformance suite past the pin ({PIN})"
    assert found["state"] == "newest: 0.3.0-alpha.1"
    assert found["labels"] == ["area:distribution"]
    assert "`alpha`" in found["body"] and "expected failures" in found["body"]
    # After a final pin, any newer prerelease is one Dependabot won't propose.
    (found,) = canaries.conformance(_registry(alpha="0.3.0-alpha.0"), "0.2.0", RUN)
    assert found["state"] == "newest: 0.3.0-alpha.0"


def test_the_conformance_canary_runs_in_the_workflow():
    jobs = WORKFLOW["jobs"]
    assert "conformance" in jobs["report"]["needs"]
    script = "\n".join(s.get("run", "") for s in jobs["conformance"]["steps"])
    assert "registry.npmjs.org/@modelcontextprotocol%2fconformance" in script
    assert "scripts/canaries.py conformance" in script
