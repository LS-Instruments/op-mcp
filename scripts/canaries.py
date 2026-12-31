"""The nightly canaries (#290, #269): .github/workflows/canaries.yml.

ADR 0001, section 6 (items 3 and 4) and decision 7: a canary one step past
each cap in pyproject.toml, so moving a cap is a decision made on evidence,
and a watch on the MCP specification's revisions and on OpenProject's
releases. Each finding opens an issue, or updates the open one. Standard
library only.

    python scripts/canaries.py caps
        Prints the capped runtime dependencies, one per line:
        package, cap and the issue the cap is reviewed in, tab-separated.
    python scripts/canaries.py cap-finding PACKAGE CAP ISSUE VERSION OUTCOME
        Prints the finding (one JSON line) for a release past a cap.
        OUTCOME is "passes", "fails" or "does not install".
    python scripts/canaries.py revisions [SERVED...] < releases
        Reads the MCP specification repository's GitHub releases (JSON, one
        release per line) and prints a finding (one JSON line) for each
        released revision newer than every revision in SERVED: the ones the
        MCP SDK in uv.lock serves.
    python scripts/canaries.py openproject < releases
        Reads OpenProject's GitHub releases (JSON, one release per line) and
        prints a finding (one JSON line) for each major newer than the
        integration matrix (.github/workflows/integration.yml), and for each
        major in it with a release newer than the one the matrix runs.
    python scripts/canaries.py conformance < registry
        Reads the npm registry's document for the MCP conformance suite
        (JSON) and prints a finding (one JSON line) when a release newer than
        the pin in ci/conformance/package.json is one Dependabot doesn't
        propose: a prerelease on another line than the pin's.
    python scripts/canaries.py report < findings
        Reads findings (JSON, one per line) and, with gh, opens an issue for
        each, or comments on the open one, when what it reports has changed.

A finding is {"title", "state", "body", "labels"}. Its issue is the newest
issue with that exact title, which records the last state it reported in a
hidden marker. The same state again changes nothing. A new state is a comment
on that issue if it is open, or a new issue if it was closed: closing the
issue acknowledges what it reported, not everything that comes later.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = ROOT / "pyproject.toml"
PREFIX = "Canary: "
OUTCOMES = ("passes", "fails", "does not install")
MARKER = re.compile(r"<!-- canary-state: (.*?) -->")
REVISION = re.compile(r"\d{4}-\d{2}-\d{2}")
SPEC = "https://github.com/modelcontextprotocol/modelcontextprotocol"
OPENPROJECT = "https://github.com/opf/openproject"
INTEGRATION = ROOT / ".github" / "workflows" / "integration.yml"
RELEASE = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")
SUITE = ROOT / "ci" / "conformance" / "package.json"
SUITE_PACKAGE = "@modelcontextprotocol/conformance"
NPM_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?")

Version = tuple[int, int, int]

Finding = dict[str, Any]  # {"title", "state", "body", "labels"}


@dataclass(frozen=True)
class Cap:
    package: str
    cap: str  # the version in `<cap`
    issue: str  # the issue the cap is reviewed in, without "#"


def caps(pyproject: str | None = None) -> list[Cap]:
    """Every runtime dependency with its cap, or ValueError if one has none.

    The issue comes from the `cap: #N` comment on the dependency's line
    (tests/test_dependencies.py requires one on each).
    """
    text = pyproject if pyproject is not None else PYPROJECT.read_text("utf-8")
    declared = tomllib.loads(text)["project"]["dependencies"]
    issues = dict(re.findall(r'^\s*"([^"]+)",.*?\bcap: #(\d+)', text, re.M))
    found = []
    for requirement in declared:
        # name[extras] specifier, specifier ; marker
        name = re.match(r"\s*([A-Za-z0-9._-]+)\s*(\[[^\]]*\])?", requirement)
        specifiers = requirement[name.end() if name else 0 :].split(";")[0]
        upper = [
            s.strip()[1:].strip()
            for s in specifiers.split(",")
            if s.strip().startswith("<") and not s.strip().startswith("<=")
        ]
        if not name or len(upper) != 1:
            raise ValueError(f"{requirement}: no cap (`<X`)")
        if requirement not in issues:
            raise ValueError(f"{requirement}: no `cap: #N` comment")
        package = re.sub(r"[-_.]+", "-", name.group(1)).lower()
        found.append(Cap(package, upper[0], issues[requirement]))
    return found


def _clean(state: str) -> str:
    """The state as its marker records it: one line, no comment delimiter."""
    return " ".join(state.replace("--", "- -").split())


def _marker(state: str) -> str:
    return f"<!-- canary-state: {_clean(state)} -->"


def _finding(title: str, state: str, body: str, labels: list[str]) -> Finding:
    return {"title": PREFIX + title, "state": state, "body": body, "labels": labels}


def cap_finding(cap: Cap, version: str, outcome: str, run: str) -> Finding:
    """The finding for `version` of `cap.package`, the newest past its cap."""
    if outcome not in OUTCOMES:
        raise ValueError(f"outcome {outcome!r} is not one of {OUTCOMES}")
    result = {
        "passes": "the unit and contract tests **pass**",
        "fails": "the unit and contract tests **fail**",
        "does not install": "op-mcp **does not install** with it: the "
        "resolver finds no solution (the run's log says which requirement "
        "excludes it)",
    }[outcome]
    body = (
        f"{cap.package} {version} is past op-mcp's cap (`<{cap.cap}` in "
        f"pyproject.toml). The nightly canary installed op-mcp with "
        f"{cap.package} {version} and every other dependency at the newest "
        f"version its range allows: {result}.\n\n"
        f"Run: {run}\n\n"
        f"The cap is reviewed in #{cap.issue}. Moving it is a change of its "
        f"own, which needs an architecture decision record (CONTRIBUTING.md, "
        f'"Architecture decisions"). This issue is updated when a newer '
        f"release past the cap, or a different result, comes up."
    )
    return _finding(
        f"{cap.package} past its cap (<{cap.cap})",
        f"{cap.package} {version}: {outcome}",
        body,
        ["area:distribution"],
    )


def revisions(
    releases: Iterable[dict[str, Any]], served: list[str], run: str
) -> list[Finding]:
    """A finding for each released revision newer than every one served.

    Release candidates (pre-releases), drafts, and tags that aren't a bare
    date (`2024-11-05-final`) aren't revisions.
    """
    if not served or not all(REVISION.fullmatch(s) for s in served):
        raise ValueError(f"served revisions must be dates: {served}")
    newest = max(served)
    found = []
    for release in releases:
        tag = release.get("tag_name", "")
        if release.get("draft") or release.get("prerelease"):
            continue
        if not REVISION.fullmatch(tag) or tag <= newest:
            continue
        body = (
            f"The MCP specification published revision {tag}: "
            f"{release.get('html_url') or SPEC}\n\n"
            f"op-mcp serves {', '.join(f'`{s}`' for s in sorted(served))}, the "
            f'revisions of the MCP SDK in uv.lock (docs/versioning.md, "The '
            f'operator interface"). Find out what the revision changes for '
            f"op-mcp's tools and transports, and when the MCP SDK and fastmcp "
            f"support it.\n\nRun: {run}"
        )
        found.append(
            _finding(
                f"MCP specification revision {tag}",
                "published",
                body,
                ["area:architecture"],
            )
        )
    return sorted(found, key=lambda f: f["title"])


def matrix(workflow: str | None = None) -> list[Version]:
    """The OpenProject versions the integration matrix runs, or ValueError.

    The list under `openproject:` in integration.yml, one quoted version per
    line (tests/test_canaries.py checks it reads the matrix GitHub runs).
    """
    text = workflow if workflow is not None else INTEGRATION.read_text("utf-8")
    block = re.search(r"^(\s*)openproject:\n((?:\1  - .*\n)+)", text, re.M)
    if not block:
        raise ValueError("no `openproject:` list in the integration matrix")
    versions = []
    for line in block.group(2).splitlines():
        match = RELEASE.fullmatch(line.strip().removeprefix("- ").strip("\"'"))
        if not match:
            raise ValueError(f"not a version in the integration matrix: {line!r}")
        major, minor, patch = (int(n) for n in match.groups())
        versions.append((major, minor, patch))
    if len({v[0] for v in versions}) != len(versions):
        raise ValueError(f"one version per major in the integration matrix: {versions}")
    return versions


def _dotted(version: Version) -> str:
    return ".".join(str(n) for n in version)


def openproject(
    releases: Iterable[dict[str, Any]], tested: list[Version], run: str
) -> list[Finding]:
    """A finding for each OpenProject major newer than the matrix, and for
    each major in it whose newest release is newer than the one it runs.

    Only published releases tagged `vX.Y.Z` count: no drafts or pre-releases.
    """
    published: list[Version] = []
    for release in releases:
        match = RELEASE.fullmatch(release.get("tag_name", ""))
        if match and not release.get("draft") and not release.get("prerelease"):
            major, minor, patch = (int(n) for n in match.groups())
            published.append((major, minor, patch))
    newest_tested = max(v[0] for v in tested)
    found = []
    for major in sorted({v[0] for v in published if v[0] > newest_tested}):
        newest = max(v for v in published if v[0] == major)
        body = (
            f"OpenProject {_dotted(newest)} is out ({OPENPROJECT}/releases/tag/"
            f"v{_dotted(newest)}): a major newer than the integration matrix, "
            f"which runs {', '.join(_dotted(v) for v in tested)}. Under the "
            f"rolling rule (docs/versioning.md) it joins the supported range "
            f'and the oldest major drops out: CONTRIBUTING.md, "When a new '
            f'OpenProject major ships". Its Docker image can follow the '
            f"release by some hours.\n\nRun: {run}"
        )
        found.append(
            _finding(f"OpenProject {major} released", "released", body, ["area:compat"])
        )
    for version in tested:
        newer = [v for v in published if v[0] == version[0] and v > version]
        if not newer:
            continue
        newest = max(newer)
        body = (
            f"OpenProject {_dotted(newest)} is out ({OPENPROJECT}/releases/tag/"
            f"v{_dotted(newest)}), newer than the {_dotted(version)} the "
            f"integration matrix runs for {version[0]}. Move the matrix in "
            f".github/workflows/integration.yml and record-contract-fixtures.yml "
            f"to it once its Docker image is published.\n\nRun: {run}"
        )
        found.append(
            _finding(
                f"OpenProject {_dotted(version)} is not the newest {version[0]}.x",
                f"newest: {_dotted(newest)}",
                body,
                ["area:compat"],
            )
        )
    return found


# --- the MCP conformance suite (#276) -----------------------------------------


def _npm_version(version: str) -> tuple[Version, tuple[tuple[int, int | str], ...]]:
    """A version as semver orders it: a release after its prereleases, and
    prerelease identifiers numeric before alphanumeric. ValueError if it isn't
    one."""
    match = NPM_VERSION.fullmatch(version)
    if not match:
        raise ValueError(f"not a version: {version!r}")
    major, minor, patch = (int(n) for n in match.groups()[:3])
    if match[4] is None:
        return (major, minor, patch), ((2, 0),)  # a release: after any prerelease
    identifiers = tuple(
        (0, int(part)) if part.isdigit() else (1, part) for part in match[4].split(".")
    )
    return (major, minor, patch), identifiers


def suite_pin(package_json: str | None = None) -> str:
    """The conformance suite's version in ci/conformance/package.json."""
    text = package_json if package_json is not None else SUITE.read_text("utf-8")
    pin = str(json.loads(text)["dependencies"][SUITE_PACKAGE])
    _npm_version(pin)  # an exact version, or ValueError
    return pin


def conformance(registry: dict[str, Any], pin: str, run: str) -> list[Finding]:
    """A finding for the newest release of the suite, among its npm dist-tags,
    that is newer than the pin and that Dependabot doesn't propose.

    Dependabot proposes final releases and, for a prerelease pin, the next
    prereleases of the same version (0.2.0-alpha.13 after 0.2.0-alpha.12);
    not a prerelease of another one (0.3.0-alpha.0), which is how the suite
    ships what a new revision of the specification needs. Nor a prerelease
    that a newer final release supersedes: npm leaves a dist-tag where it was,
    so `alpha` can still name 0.3.0-alpha.9 once `latest` is 0.3.0, which
    Dependabot proposes.
    """
    pinned = _npm_version(pin)
    tags: dict[str, str] = {}
    for tag, version in (registry.get("dist-tags") or {}).items():
        if NPM_VERSION.fullmatch(version) and _npm_version(version) > pinned:
            tags.setdefault(version, tag)
    final = max(
        (_npm_version(version) for version in tags if "-" not in version),
        default=None,
    )
    unproposed = [
        version
        for version in tags
        if "-" in version
        and _npm_version(version)[0] != pinned[0]
        and (final is None or _npm_version(version) > final)
    ]
    if not unproposed:
        return []
    newest = max(unproposed, key=_npm_version)
    body = (
        f"{SUITE_PACKAGE} {newest} is out (npm dist-tag `{tags[newest]}`), newer "
        f"than the {pin} that ci/conformance/package.json pins for CI's "
        f'"MCP conformance" job. Dependabot doesn\'t propose it: it proposes '
        f"final releases and the pin's own prerelease line only.\n\n"
        f"To move the pin: change package.json, refresh the lockfile "
        f"(`npm install --package-lock-only --ignore-scripts` in "
        f"ci/conformance), run the suite at both revisions and regenerate "
        f'their expected failures (CONTRIBUTING.md, "Tests"). Read what the '
        f"release adds first: a new scenario or revision can need a change in "
        f"op-mcp.\n\nRun: {run}"
    )
    return [
        _finding(
            f"MCP conformance suite past the pin ({pin})",
            f"newest: {newest}",
            body,
            ["area:distribution"],
        )
    ]


# --- issues -------------------------------------------------------------------

Gh = Callable[[list[str], str | None], str]


def _gh(args: list[str], stdin: str | None = None) -> str:
    return subprocess.run(
        ["gh", *args],
        input=stdin,
        capture_output=True,
        text=True,
        check=True,
        encoding="utf-8",
    ).stdout


def _last_state(issue: dict[str, Any]) -> str | None:
    texts = [issue.get("body") or ""] + [
        c.get("body") or "" for c in issue.get("comments") or []
    ]
    states = [m for text in texts for m in MARKER.findall(text)]
    return states[-1] if states else None


def report(findings: Iterable[Finding], repo: str, gh: Gh = _gh) -> list[str]:
    """Open or update an issue per finding; returns what was done, per line."""
    findings = list(findings)
    if not findings:
        return []
    listed = json.loads(
        gh(
            [
                "issue", "list", "--repo", repo, "--state", "all",
                "--search", f'"{PREFIX.strip()}" in:title', "--limit", "500",
                "--json", "number,title,state,body,comments",
            ],
            None,
        )
    )  # fmt: skip
    done = []
    for finding in findings:
        title, state = finding["title"], finding["state"]
        body = f"{finding['body']}\n\n{_marker(state)}\n"
        same = [i for i in listed if i["title"] == title]
        issue = max(same, key=lambda i: i["number"], default=None)
        if issue and _last_state(issue) == _clean(state):
            done.append(f"#{issue['number']} unchanged: {state}")
        elif issue and issue["state"].upper() == "OPEN":
            gh(["issue", "comment", str(issue["number"]), "--repo", repo,
                "--body-file", "-"], body)  # fmt: skip
            done.append(f"#{issue['number']} updated: {state}")
        else:
            labels = [x for label in finding["labels"] for x in ("--label", label)]
            url = gh(["issue", "create", "--repo", repo, "--title", title,
                      "--body-file", "-", *labels], body)  # fmt: skip
            done.append(f"{url.strip()} opened: {state}")
    return done


def _json_lines(stream: Iterable[str]) -> list[Finding]:
    return [json.loads(line) for line in stream if line.strip()]


def main(argv: list[str]) -> int:
    run = os.environ.get("RUN", "(not in a workflow run)")
    command, args = (argv[0], argv[1:]) if argv else ("", [])
    if command == "caps" and not args:
        for cap in caps():
            print(f"{cap.package}\t{cap.cap}\t{cap.issue}")
    elif command == "cap-finding" and len(args) == 5:
        package, upper, issue, version, outcome = args
        print(
            json.dumps(cap_finding(Cap(package, upper, issue), version, outcome, run))
        )
    elif command == "revisions" and args:
        for finding in revisions(_json_lines(sys.stdin), args, run):
            print(json.dumps(finding))
    elif command == "openproject" and not args:
        for finding in openproject(_json_lines(sys.stdin), matrix(), run):
            print(json.dumps(finding))
    elif command == "conformance" and not args:
        for finding in conformance(json.load(sys.stdin), suite_pin(), run):
            print(json.dumps(finding))
    elif command == "report" and not args:
        repo = os.environ["GITHUB_REPOSITORY"]
        for line in report(_json_lines(sys.stdin), repo):
            print(line)
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
