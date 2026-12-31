"""What the Release workflow builds is main, or main plus its version (#286).

Run by .github/workflows/release.yml, in the build job, on every run that
builds (dry runs included), with the checkout's full history:

    uv run --no-project scripts/release_checks.py rc X.Y.ZrcN
    uv run --no-project scripts/release_checks.py final X.Y.Z

It reads GITHUB_EVENT_NAME, GITHUB_REF and GITHUB_REPOSITORY as GitHub
Actions sets them, PUBLISH ("true" when the run publishes, "false" for a dry
run) and, for gh, GH_TOKEN. Standard library only.

A release candidate X.Y.ZrcN (CONTRIBUTING.md, "Releasing"):

- is built only by a manual run: on a branch other than `main` (a dry run),
  or on its own tag `vX.Y.ZrcN` (to publish it); never from `main` or a pull
  request, so an rc version never lands on `main`;
- comes before its final release: `vX.Y.Z` doesn't exist yet. release-please
  reads `vX.Y.ZrcN` as `X.Y.Z` and takes the newest such release as the last
  one, so a candidate published after its final would corrupt the next
  changelog;
- comes after every candidate of its final tagged already: GitHub has no tag
  `vX.Y.ZrcM` with M above N (#478). The final's check takes the highest
  number as the last candidate, so rc1 published after rc2 would be newer
  than the candidate the final is checked against, and testers would take
  rc2 for the newest. The candidate's own tag, which a publishing run is
  on, is not a higher one. A listing of the tags that fails refuses;
- is exactly one commit on top of a commit of `main`: its tree is the
  parent's with scripts/set_version.py X.Y.ZrcN applied (the parent's own
  script), and nothing else.

A final release X.Y.Z:

- is a commit of `main`, when it is published;
- had a release candidate (every release gets one): the highest
  `vX.Y.ZrcN` tag, whose GitHub release is published;
- has no releasable change since that candidate's base, the `main` commit it
  was made from. A commit counts unless its Conventional Commit type is one
  that makes no release (docs, test, ci, refactor, style, chore) and it isn't
  breaking ("!" or a BREAKING CHANGE footer); merge commits are skipped,
  their parents are counted. Otherwise make a new candidate first.

The last two points are the release pull request's: its dry run (a final
version not released yet) refuses them, counting the commits of `main` as
it is at the run too, since a re-run keeps the pull request's old merge
commit. That check is only as fresh as its last run: re-run it right before
merging. When the final is published they are only reported, as a warning
(also in the run's summary): by then release-please has made its tag, which
can't be deleted, and a candidate can't follow it, so a refusal would lose
the version for good. A failure to read the tags, the releases or the
history still fails that run: it decides nothing, and re-running the failed
jobs once the cause is fixed loses nothing.
A dry run of a version already released checks nothing.

The release pull request's dry run also checks its notes (#526): the
`CHANGELOG.md` section of X.Y.Z must name every commit since the last final
release whose type has a visible section in release-please-config.json
(Features, Bug Fixes, ...), by its SHA. release-please reads only its
`commit-search-depth` commits back from `main`, and a release with more
commits than that lost its oldest entries silently (2.0.0 lost 42). With no
earlier final release there is nothing to compare, and it checks nothing.

These checks catch mistakes; they don't limit who can publish: a run on a tag
uses the tag's own workflow file and this script from the tag.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

# Canonical versions only, as uv and PyPI write them: ASCII digits, no leading
# zeros, the whole string (`fullmatch`; `$` would also let a final newline
# through). Another spelling of the same version would name other tags.
NUMBER = r"(0|[1-9][0-9]*)"
FINAL = re.compile(rf"{NUMBER}\.{NUMBER}\.{NUMBER}")
CANDIDATE = re.compile(rf"{NUMBER}\.{NUMBER}\.{NUMBER}rc([1-9][0-9]*)")
MAIN = "refs/remotes/origin/main"

# release-please-config.json's hidden changelog sections: commits of these
# types make no release on their own (CONTRIBUTING.md, "Releasing"). Every
# other type counts, unknown ones and reverts included.
NOT_RELEASABLE = frozenset({"docs", "test", "ci", "refactor", "style", "chore"})
SUBJECT = re.compile(r"^(?P<type>[A-Za-z]+)(?:\([^()\r\n]*\))?(?P<bang>!)?: \S")
BREAKING_FOOTER = re.compile(r"^BREAKING[ -]CHANGE:", re.M)


class Refused(Exception):
    """The run must not build or publish this version; the message says why."""


class NotCovered(Refused):
    """No release candidate covers this final. Once the final's tag exists this
    can't change, so publishing it only warns; anything else still refuses."""


# gh api: (exit status, stdout, stderr)
Gh = Callable[[list[str]], tuple[int, str, str]]


def _gh(args: list[str]) -> tuple[int, str, str]:
    done = subprocess.run(
        ["gh", *args], capture_output=True, text=True, check=False, encoding="utf-8"
    )
    return done.returncode, done.stdout, done.stderr


def _git(*args: str, cwd: Path | None = None) -> str:
    done = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        encoding="utf-8",
    )
    if done.returncode:
        raise Refused(f"git {' '.join(args)} failed: {done.stderr.strip()}")
    return done.stdout.strip()


def is_ancestor(commit: str, of: str, cwd: Path | None = None) -> bool:
    """Whether `of` has `commit`. scripts/release_candidate.py uses it too."""
    done = subprocess.run(
        ["git", "merge-base", "--is-ancestor", commit, of],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        encoding="utf-8",
    )
    match done.returncode:
        case 0:
            return True
        case 1:
            return False
        case _:
            raise Refused(f"git merge-base {commit} {of} failed: {done.stderr.strip()}")


def kind(version: str) -> str:
    if FINAL.fullmatch(version):
        return "final"
    if CANDIDATE.fullmatch(version):
        return "rc"
    raise Refused(
        f"{version!r} is neither a final version X.Y.Z nor a release candidate X.Y.ZrcN."
    )


def final_of(version: str) -> str:
    match = FINAL.fullmatch(version) or CANDIDATE.fullmatch(version)
    if not match:
        raise Refused(f"{version!r} is not a version.")
    return f"{match[1]}.{match[2]}.{match[3]}"


def tag_exists(repo: str, tag: str, gh: Gh) -> bool:
    """Asks GitHub, not the checkout: a tag missing from the checkout must not
    pass. The singular git/ref endpoint matches exactly (the plural one also
    returns refs that merely start with the name, like vX.Y.ZrcN)."""
    status, _, err = gh(["api", f"repos/{repo}/git/ref/tags/{tag}", "--silent"])
    if status == 0:
        return True
    if "(HTTP 404)" in err:
        return False
    raise Refused(f"Could not tell whether tag {tag} exists: {err.strip()}")


def higher_candidates(repo: str, version: str, gh: Gh) -> list[int]:
    """The numbers above N of the candidates of X.Y.Z that GitHub has a tag
    for, in order (#478; scripts/release_candidate.py asks it too). Asks
    GitHub, not the checkout, every page; a listing that fails refuses (no
    answer is no "none"). The candidate's own tag, N, is not a higher one."""
    if not (match := CANDIDATE.fullmatch(version)):
        raise Refused(f"{version!r} is not a release candidate X.Y.ZrcN.")
    final, number = final_of(version), int(match[4])
    status, out, err = gh(
        [
            "api",
            "--paginate",
            f"repos/{repo}/git/matching-refs/tags/v{final}rc",
            "--jq",
            ".[].ref",
        ]
    )
    if status:
        raise Refused(f"Could not list the tags v{final}rc*: {err.strip()}")
    numbers = []
    # matching-refs matches a prefix: rc1 is also the start of rc10.
    for ref in out.split():
        found = CANDIDATE.fullmatch(ref.removeprefix("refs/tags/v"))
        if found and final_of(found[0]) == final:
            numbers.append(int(found[4]))
    return sorted(n for n in numbers if n > number)


def published_prerelease(repo: str, tag: str, gh: Gh) -> bool:
    """releases/tags/... answers only for a published release (not a draft)."""
    status, out, err = gh(
        ["api", f"repos/{repo}/releases/tags/{tag}", "--jq", "[.draft, .prerelease]"]
    )
    if status == 0:
        return out.split() == ["[false,true]"]
    if "(HTTP 404)" in err:
        return False
    raise Refused(f"Could not read the GitHub release of {tag}: {err.strip()}")


def releasable(message: str) -> bool:
    subject = message.split("\n", 1)[0]
    match = SUBJECT.match(subject)
    if not match:
        return True
    if match["bang"] or BREAKING_FOOTER.search(message):
        return True
    return match["type"].lower() not in NOT_RELEASABLE


def releasable_since(base: str, tips: list[str]) -> list[tuple[str, str]]:
    """The releasable commits of `tips` that `base` doesn't have, newest
    first, as (sha, subject); merge commits are skipped, their parents
    counted. scripts/release_candidate.py checks main with it too."""
    log = _git("log", "--no-merges", "--format=%H%x1f%B%x1e", *tips, f"^{base}")
    counted = []
    for entry in log.split("\x1e"):
        entry = entry.strip("\n")
        if not entry:
            continue
        sha, message = entry.split("\x1f", 1)
        if releasable(message):
            counted.append((sha, message.splitlines()[0] if message else ""))
    return counted


def single_parent(commit: str) -> str:
    """The commit's one parent; refuses a merge or a root commit.
    scripts/release_candidate.py uses it too."""
    parents = _git("rev-list", "--parents", "-n", "1", commit).split()[1:]
    if len(parents) != 1:
        raise Refused(f"{commit} has {len(parents)} parents, not one.")
    return parents[0]


def check_candidate(
    version: str, *, event: str, ref: str, publish: bool, repo: str, gh: Gh
) -> None:
    final = final_of(version)
    if event != "workflow_dispatch":
        raise Refused(
            f"A release candidate is built only by a manual run, not on {event}: "
            "an rc version never goes to main or into a pull request."
        )
    if publish:
        if ref != f"refs/tags/v{version}":
            raise Refused(f"Release candidate {version} is published from {ref}.")
    elif not ref.startswith("refs/heads/") or ref == "refs/heads/main":
        raise Refused(
            f"A release candidate's dry run runs on a branch other than main, not {ref}."
        )
    if tag_exists(repo, f"v{final}", gh):
        raise Refused(
            f"v{final} exists: a release candidate comes before its final release, never after."
        )
    if higher := higher_candidates(repo, version, gh):
        raise Refused(
            f"v{final}rc{higher[-1]} exists: a candidate number is never used "
            f"after a higher one (the final's check takes the highest as the "
            f"last candidate): make {final}rc{higher[-1] + 1} instead."
        )
    parent = single_parent("HEAD")
    if not is_ancestor(parent, MAIN):
        raise Refused(f"The candidate's parent {parent} is not a commit of main.")

    expected = with_version(parent, version)
    actual = _git("rev-parse", "HEAD^{tree}")
    if expected != actual:
        changed = _git("diff", "--stat", expected, actual)
        raise Refused(
            f"The candidate is not its parent plus scripts/set_version.py {version}:\n{changed}"
        )
    print(
        f"{version}: {parent} plus its version; neither v{final} nor a higher "
        f"candidate of {final} exists yet."
    )


def with_version(parent: str, version: str) -> str:
    """The tree of parent with the parent's own set_version.py applied.
    scripts/release_candidate.py uses it too."""
    where = Path(tempfile.mkdtemp(prefix="rc-parent-"))
    try:
        _git("worktree", "add", "--detach", str(where), parent)
        script = where / "scripts" / "set_version.py"
        if not script.is_file():
            raise Refused(
                f"{parent} has no scripts/set_version.py: it predates release candidates."
            )
        done = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", str(script)]
            + [version, "--root", str(where)],
            capture_output=True,
            text=True,
            check=False,
            encoding="utf-8",
        )
        if done.returncode:
            raise Refused(
                f"set_version.py {version} refused the parent: {done.stderr.strip()}"
            )
        _git("add", "-A", cwd=where)
        return _git("write-tree", cwd=where)
    finally:
        subprocess.run(
            ["git", "worktree", "remove", "--force", str(where)],
            capture_output=True,
            check=False,
        )
        shutil.rmtree(where, ignore_errors=True)


def previous_final(version: str) -> str | None:
    """The newest final release tag in HEAD's history, other than vVERSION."""
    tags = []
    for tag in _git("tag", "--merged", "HEAD", "--list", "v*").split():
        match = FINAL.fullmatch(tag.removeprefix("v"))
        if match and tag != f"v{version}":
            tags.append((tuple(int(n) for n in match.groups()), tag))
    return max(tags)[1] if tags else None


def visible_types(config: Path = Path("release-please-config.json")) -> set[str]:
    """The commit types release-please-config.json shows in the changelog."""
    sections = json.loads(config.read_text(encoding="utf-8"))["changelog-sections"]
    return {s["type"].lower() for s in sections if not s.get("hidden")}


def changelog_section(version: str, changelog: Path = Path("CHANGELOG.md")) -> str:
    text = changelog.read_text(encoding="utf-8")
    match = re.search(rf"^## \[{re.escape(version)}\].*?(?=^## |\Z)", text, re.M | re.S)
    if not match:
        raise Refused(f"CHANGELOG.md has no section for {version}.")
    return match.group(0)


def check_notes(version: str) -> None:
    """Every commit of a visible type since the last final release is in the
    CHANGELOG.md section of `version` (#526)."""
    previous = previous_final(version)
    if previous is None:
        print(f"{version}: no earlier final release, no notes to compare.")
        return
    section = changelog_section(version)
    shown = visible_types()
    log = _git("log", "--no-merges", "--format=%H%x1f%s", f"{previous}..HEAD")
    missing = []
    for line in log.splitlines():
        sha, _, subject = line.partition("\x1f")
        match = SUBJECT.match(subject)
        if match and match["type"].lower() in shown and sha not in section:
            missing.append(f"{sha[:12]} {subject}")
    if missing:
        raise Refused(
            f"CHANGELOG.md's {version} section misses {len(missing)} "
            f"releasable commit(s) since {previous}: add them there and in the "
            f"release pull request's description (CONTRIBUTING.md, Releasing, "
            f"step 4), and check commit-search-depth:\n" + "\n".join(missing)
        )
    print(f"{version}: the notes name every releasable commit since {previous}.")


def check_final(version: str, *, publish: bool, repo: str, gh: Gh) -> None:
    if not publish:
        if tag_exists(repo, f"v{version}", gh):
            print(f"{version} is released already: a dry run, nothing to check.")
            return
        # The release pull request: what merging it now would release.
        check_notes(version)
        _check_candidate_covers(version, repo=repo, gh=gh, also=MAIN)
        return
    if not is_ancestor("HEAD", MAIN):
        raise Refused(f"v{version} is not a commit of main: only main is released.")
    try:
        _check_candidate_covers(version, repo=repo, gh=gh)
    except NotCovered as missed:
        # Its tag exists already and no candidate can follow it: refusing
        # would lose the version. The release pull request's dry run is the
        # gate; this says that it was passed stale. A lookup that failed is
        # no NotCovered: it still refuses, and a re-run can pass.
        message = (
            f"Published anyway (its tag v{version} exists; refusing would lose "
            f"the version), but the release pull request's check was stale: {missed}"
        )
        print(f"::warning::{message.splitlines()[0]}")
        print(message, file=sys.stderr)
        if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
            quoted = "".join(f"> {line}\n" for line in message.splitlines())
            with open(summary, "a", encoding="utf-8") as out:
                out.write(f"> [!WARNING]\n{quoted}")


def _check_candidate_covers(
    version: str, *, repo: str, gh: Gh, also: str | None = None
) -> None:
    """`also`: a ref whose commits since the candidate's base count too."""
    numbers = []
    for tag in _git("tag", "--list", f"v{version}rc*").split():
        match = CANDIDATE.fullmatch(tag.removeprefix("v"))
        if match and final_of(tag[1:]) == version:
            numbers.append(int(match[4]))
    if not numbers:
        raise NotCovered(
            f"{version} has no release candidate: every release is tested as "
            f"v{version}rcN first (CONTRIBUTING.md, Releasing)."
        )
    last = f"v{version}rc{max(numbers)}"
    if not published_prerelease(repo, last, gh):
        raise NotCovered(
            f"{last}, the last release candidate, has no published prerelease: "
            "publish it, or make the next one."
        )
    base = single_parent(f"{last}^{{commit}}")
    if not is_ancestor(base, "HEAD"):
        raise NotCovered(f"{last}'s base {base} is not in the history of {version}.")
    tips = ["HEAD", also] if also else ["HEAD"]
    counted = [f"{sha[:12]} {subject}" for sha, subject in releasable_since(base, tips)]
    if counted:
        raise NotCovered(
            f"main has releasable changes since {last} was made (from {base[:12]}); "
            f"make a new release candidate first:\n" + "\n".join(counted)
        )
    print(f"{version}: {last} (from {base[:12]}) covers every releasable change.")


def main(argv: list[str] | None = None, gh: Gh = _gh) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        if len(argv) != 2:
            raise Refused("usage: release_checks.py rc|final VERSION")
        claimed, version = argv
        match os.environ.get("PUBLISH"):
            case "true":
                publish = True
            case "false":
                publish = False
            case other:
                raise Refused(f"PUBLISH is {other!r}, not 'true' or 'false'.")
        repo = os.environ["GITHUB_REPOSITORY"]
        actual = {"final": "a final version", "rc": "a release candidate"}[
            kind(version)
        ]
        if kind(version) != claimed:
            raise Refused(f"{version} is {actual}, not {claimed!r}.")
        match claimed:
            case "rc":
                check_candidate(
                    version,
                    event=os.environ["GITHUB_EVENT_NAME"],
                    ref=os.environ["GITHUB_REF"],
                    publish=publish,
                    repo=repo,
                    gh=gh,
                )
            case "final":
                check_final(version, publish=publish, repo=repo, gh=gh)
            case _:
                raise Refused(f"Unknown kind {claimed!r}.")
    except (Refused, KeyError) as refused:
        message = (
            f"{refused} is not set." if isinstance(refused, KeyError) else str(refused)
        )
        print(f"::error::{message.splitlines()[0]}")
        print(message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
