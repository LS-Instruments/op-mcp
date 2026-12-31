"""Cut a release candidate: prepare it, then publish it (#457); test it (#566).

    uv run --no-project scripts/release_candidate.py prepare X.Y.ZrcN
    uv run --no-project scripts/release_candidate.py publish X.Y.ZrcN
    uv run --no-project scripts/release_candidate.py test X.Y.ZrcN [--post]
    uv run --no-project scripts/release_candidate.py guide X.Y.ZrcN [--post]

`test` is the machine part of the published candidate's test, in
scripts/release_candidate_checks.py (see there): it reads what was published
and runs local tools and containers, and posts only its report, on the test
plan, when asked. `guide` renders the step-by-step guide to the person's part
(scripts/release_candidate_guide.py), with the test OpenProject's numbers once
`test --only client-check` has written them, and posts it with `--post`.

Carries out CONTRIBUTING.md, "Release candidates", steps 1 to 3, except
deleting the dry run's branch (`publish` prints that command), from the
checkout in the current directory; those manual steps stay the fallback.
`prepare` and `publish` run in the same checkout: `publish` reads the state
`prepare` wrote there, `.release/X.Y.ZrcN/state.json`, and the notes beside
it.

`prepare` assumes nobody works in the checkout while it runs: whoever
starts it waits, and doesn't edit, commit or switch branches there until it
ends. The checks below catch common slips of that kind, but don't promise
to catch every one.

`prepare` (an agent or a maintainer may run it), from the `main` commit to
test, checked out with a clean working tree:

- checks that HEAD is a commit of `main` (fetched from the repository's URL,
  never a remote name) that `main` has no releasable change beyond (publish
  would refuse it); that neither the candidate, a higher candidate of the
  same final, nor its final exists; that no lower candidate of the same
  final is still a draft release (#590: it names the command that deletes
  the draft and keeps its tag, or says to wait for a Release run on it still
  in progress); and that GitHub has no branch
  `rc/X.Y.ZrcN` yet (it would hold another commit); then that the working
  tree is still clean (an edit saved meanwhile is never taken for
  set_version.py's);
- runs scripts/set_version.py X.Y.ZrcN (HEAD's own) and the unit tests
  (`uv run --locked pytest`), refusing if HEAD then moved (a commit made in
  the checkout meanwhile) or the working tree changed besides
  set_version.py's files as it wrote them, then commits those files
  on a detached HEAD, so that no branch holds the version commit, and checks
  it the way the Release workflow will (scripts/release_checks.py: HEAD's
  parent plus its version);
- writes a draft of the candidate's notes (from release_candidate_notes.md,
  beside it) and its state to the git-ignored `.release/X.Y.ZrcN/` (an
  existing notes.md is kept);
- pushes the commit to the branch `rc/X.Y.ZrcN` and starts the dry run
  there; every push sends only the ref it names (`--no-follow-tags`), and
  unsigned (`--no-signed`: GitHub takes no signed pushes).
- opens the candidate's test-plan issue from
  .github/ISSUE_TEMPLATE/release-candidate-test-plan.md (#515), in the
  release's milestone and on the roadmap project at Todo, linking the
  previous candidate's plan. The one this checkout opened
  (`.release/X.Y.ZrcN/test-plan.url`), or an open one on GitHub with the
  same title, is reused; two open issues with that title stop the step (and
  the guide's): it can't tell which is the plan. `guide` searches closed
  issues too, so `--issue N` names the plan for it. Any failure there, a Ctrl-C
  included, stops that step only: the candidate stays prepared, and the summary (stdout) says
  what is left, with the `gh issue create` command once the body is written
  (`.release/X.Y.ZrcN/test-plan.md`). A failed lookup opens nothing: it
  can't tell there is no plan already.
- posts the step-by-step guide to the person's part on that issue (#566),
  rendered from scripts/release_candidate_guide/ (the full guide, or the
  short plan for a patch release whose extension and skill are unchanged
  since the last release), once: not when `.release/X.Y.ZrcN/guide.url` or a
  comment on the issue holds it already. A failure there stops that step
  only, and names `guide X.Y.ZrcN --post`.

Until that push, a failure or an interruption (Ctrl-C) undoes
set_version.py's edits: the checkout goes back to the base, on its branch if
it was on one, without what this run wrote to `.release/`, and `prepare`
says so. It restores only set_version.py's files still as it wrote them, and
names every other change it leaves in place (an edit made meanwhile, a file
the tests wrote; a versioned file edited after set_version.py wrote it is
named as still holding the version, if it names the version more often than
it did before, so that an example of it the file had already doesn't count);
a version commit already made is left on no branch, named, unless a branch
holds it (below). If HEAD moved meanwhile, the checkout stays where it moved
to, with nothing of the base restored over it: set_version.py's edits still
uncommitted are undone against HEAD, and it names the commits made since the
base and the versioned files they made hold the version (a `git commit -a`
takes them), to take it out of by hand. The unit tests install the version
in the checkout's .venv (#530): an undo after them runs `uv sync --locked
--inexact` to put the base's back, or names that command when a versioned
file still holds the version or the sync fails. From the push on, the
version commit stays prepared, and an interruption names the steps that
remain; prepare and publish say to run that sync on leaving it.

A commit made after the last of those checks and before the version
commit is refused too, before the push, and so is a switch to a branch.
Right after `git switch --detach`, and again if git commit fails, HEAD and
the branch must still be at the base, and HEAD still detached: one made
before is named as for one made during the tests, and prepare commits
nothing. After that check, the version commit's parent must be the base,
the branch must still point at it, and no branch may hold the version
commit: the undo leaves one made on the detached HEAD under the version
commit, on no branch, and names it there (or names the branch that holds
commits under it, if HEAD was moved onto one). If HEAD was switched to a
branch in between, git commit made the version commit on that branch: the
undo leaves the checkout and the branch as they are, names the branch, and
gives the commands that take the version commit off it.

`publish` (only a maintainer runs it, at a terminal) checks, before anything
that can't be undone, that:

- the working tree is clean and HEAD is exactly the prepared version commit,
  still its parent plus its version;
- the dry run on that commit passed (its latest run);
- neither the tag nor a GitHub release `vX.Y.ZrcN` exists, nor a higher
  candidate's tag `vX.Y.ZrcM`, nor the final `vX.Y.Z` (tag or release);
- `main` has no releasable change since the base (scripts/release_checks.py's
  rule: what would make the release pull request's check fail);
- the notes exist and no longer hold the draft's placeholders.

It shows what it is about to do, the notes included, and asks for the
version to be typed. Then it checks everything again (the notes too), and
only then copies the notes it showed to `notes.published.md`, tags the
commit, pushes the tag to the repository's URL, creates the draft prerelease
(`--verify-tag`) with that copy, and starts the Release workflow on the
tag. A failure before the tag
push changes nothing public (a tag it made locally is deleted again); after
it, or when interrupted (Ctrl-C), the script names the steps that remain and
how to check first whether the one it was in happened all the same (gh can
exit with an error once GitHub has taken the request).
Run again for a tag an earlier publish pushed on the prepared commit,
`publish` refuses and names what remains of that one (the release, the
workflow run, or re-running a failed run's jobs) rather than asking for a new
number. It names no new run while one on the tag is in progress or the runs
can't be listed, and nothing to finish once a higher candidate or the final
exists: then it names the draft release to delete, after cancelling a run on
the tag still in progress, which would publish the candidate after them. If
it can't read which commit GitHub's tag is on, it says what to do for either
commit, in the same order, after looking up the tag's release: a published
one leaves nothing to do, and one it can't look up is deleted only if it
shows as a draft.

Standard library only, besides git, gh and uv. It reuses
scripts/set_version.py and scripts/release_checks.py, beside it.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import os
import re
import string
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType

HERE = Path(__file__).resolve().parent

REPO = "LS-Instruments/op-mcp"
# Every push and fetch names the repository's URL, never a remote name: some
# clones still have the unmaintained upstream as `origin` (CLAUDE.md).
REPO_URL = f"https://github.com/{REPO}.git"
# Every push sends only the ref it names: a user's push.followTags would also
# send the local annotated tags in its history, and a v* tag can never be
# deleted from GitHub. And unsigned: GitHub takes no signed pushes, so a
# user's push.gpgSign would fail every one.
PUSH = ["git", "push", "--no-follow-tags", "--no-signed"]
# What puts the checkout's .venv back on the version its files hold (#530):
# prepare's `uv run --locked pytest` installs the candidate's version there,
# and only a sync installs the checkout's again. --inexact keeps the extras
# the .venv has (uv sync alone would remove the dev tools).
RESYNC = ["uv", "sync", "--locked", "--inexact"]
WORKFLOW = "release.yml"
STATE_DIR = ".release"
# The draft of a candidate's notes, beside this script ($-placeholders).
NOTES_TEMPLATE = "release_candidate_notes.md"
# What the draft says where it can't list the changes: publish refuses notes
# that still say it.
NO_CHANGE = "(no releasable change: say why this candidate is made.)"
NOT_IN_CLONE = "is not in this clone: `git fetch --tags"
# The per-candidate files, outside every check of a clean tree even where
# the checkout's .gitignore predates them.
NOT_TREE = f":(exclude){STATE_DIR}"


def _load(name: str) -> ModuleType:
    """A script beside this one: the same commit's."""
    path = HERE / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"_release_candidate_{name}", path)
    if spec is None or spec.loader is None or not path.is_file():
        raise SystemExit(f"release_candidate: {path} is missing.")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


checks = _load("release_checks")
guide = _load("release_candidate_guide")
# The files scripts/set_version.py writes: prepare commits, and undoes, only
# these.
VERSIONED: tuple[str, ...] = _load("set_version").FILES


class Refused(Exception):
    """A check failed, or the maintainer stopped; the message says why and
    what to do."""


# (command, live) -> (exit status, stdout, stderr). live: the command writes
# to this terminal (the tests' progress) and nothing is captured.
Runner = Callable[[list[str], bool], tuple[int, str, str]]


def _run(args: list[str], live: bool) -> tuple[int, str, str]:
    if live:
        return subprocess.run(args, check=False).returncode, "", ""
    done = subprocess.run(
        args, capture_output=True, text=True, check=False, encoding="utf-8"
    )
    return done.returncode, done.stdout, done.stderr


@dataclass
class Context:
    """What the script runs and asks through; the tests replace it."""

    run: Runner = _run
    ask: Callable[[str], str] = input
    interactive: Callable[[], bool] = field(default=lambda: sys.stdin.isatty())
    sleep: Callable[[float], None] = time.sleep
    # How often to look for a run just started, and how long to wait between.
    polls: int = 10
    poll_seconds: float = 3.0

    def git(self, *args: str) -> str:
        status, out, err = self.run(["git", *args], False)
        if status:
            raise Refused(f"git {' '.join(args)} failed: {err.strip() or out.strip()}")
        return out.strip()

    def gh(self, args: list[str]) -> tuple[int, str, str]:
        """release_checks' Gh: gh, its arguments, its answer."""
        return self.run(["gh", *args], False)


@dataclass(frozen=True)
class Candidate:
    version: str
    final: str
    number: int  # N
    tag: str
    branch: str
    folder: Path

    @property
    def notes(self) -> Path:
        return self.folder / "notes.md"

    @property
    def published_notes(self) -> Path:
        """The notes as publish showed them, written once confirmed: the
        release gets this text even if notes.md changes meanwhile."""
        return self.folder / "notes.published.md"

    @property
    def state(self) -> Path:
        return self.folder / "state.json"


def candidate(version: str, top: Path) -> Candidate:
    if not (match := checks.CANDIDATE.fullmatch(version)):
        raise Refused(
            f"{version!r} is not a release candidate X.Y.ZrcN "
            "(PEP 440, rc only, N from 1)."
        )
    return Candidate(
        version=version,
        final=checks.final_of(version),
        number=int(match[4]),
        tag=f"v{version}",
        branch=f"rc/{version}",
        folder=top / STATE_DIR / version,
    )


# --- checks shared by prepare and publish --------------------------------------


def _changes(ctx: Context) -> list[str]:
    """The changed paths of the working tree, untracked files included."""
    args = ["status", "--porcelain", "-z", "--untracked-files=normal", "--", NOT_TREE]
    status, out, err = ctx.run(["git", *args], False)
    if status:
        raise Refused(f"git status failed: {err.strip()}")
    # "XY path" each; -z: no quoting, and a rename's source follows it.
    entries = out.split("\0")
    paths, skip = [], False
    for entry in entries:
        if skip or not entry:
            skip = False
            continue
        paths.append(entry[3:])
        skip = entry[0] in "RC"
    return paths


def _require_clean(ctx: Context) -> None:
    if changes := _changes(ctx):
        raise Refused(
            "The working tree has changes; commit, move or remove them first: "
            + ", ".join(changes)
        )


def fetch_main(ctx: Context) -> str:
    """`main` as it is on GitHub now, fetched from the repository's URL."""
    ctx.git("fetch", "--quiet", "--no-tags", REPO_URL, "refs/heads/main")
    return ctx.git("rev-parse", "FETCH_HEAD^{commit}")


def _remote_ref(ctx: Context, ref: str) -> str | None:
    """The commit a ref names on GitHub (a tag peeled), or None if it has no
    such ref; read with git ls-remote from the repository's URL."""
    status, out, err = ctx.run(
        ["git", "ls-remote", REPO_URL, ref, f"{ref}^{{}}"], False
    )
    if status:
        raise Refused(f"git ls-remote {ref} failed: {err.strip() or out.strip()}")
    shas = {}
    for line in out.splitlines():
        sha, _, name = line.partition("\t")
        shas[name] = sha
    return shas.get(f"{ref}^{{}}") or shas.get(ref)


def _release_command(rc: Candidate, notes: Path) -> list[str]:
    return [
        "gh",
        "release",
        "create",
        rc.tag,
        "--verify-tag",
        "--draft",
        "--prerelease",
        "--title",
        rc.tag,
        "--notes-file",
        str(notes),
        "-R",
        REPO,
    ]


def _workflow_command(rc: Candidate) -> list[str]:
    return ["gh", "workflow", "run", WORKFLOW, "--ref", rc.tag, "-R", REPO]


def _shown(command: list[str]) -> str:
    return " ".join(f"'{word}'" if " " in word else word for word in command)


def _listed(commands: list[list[str]]) -> str:
    return "\n".join(f"  {_shown(command)}" for command in commands)


def _release(ctx: Context, tag: str) -> str | None:
    """The tag's GitHub release: "published", "draft", or None without one
    (drafts are listed only to those who may push, like the Release
    workflow's own lookup)."""
    status, out, err = ctx.gh(
        [
            "api",
            f"repos/{REPO}/releases",
            "--paginate",
            "--jq",
            f'.[] | select(.tag_name == "{tag}") '
            '| if .draft then "draft" else "published" end',
        ]
    )
    if status:
        raise Refused(f"Could not list the GitHub releases: {err.strip()}")
    states = out.split()
    if "published" in states:
        return "published"
    return "draft" if states else None


def _release_exists(ctx: Context, tag: str) -> bool:
    """A GitHub release for the tag, drafts included."""
    return _release(ctx, tag) is not None


def _finish_by_hand(ctx: Context, rc: Candidate, commit: str) -> str:
    """For a tag an earlier publish pushed on the prepared commit: what
    remains of publishing it, if anything may still be run."""
    lines = [
        f"GitHub has the tag {rc.tag} on the prepared commit {commit[:12]} "
        "already: an earlier publish pushed it. Don't make a new number for it."
    ]
    view = f"gh release view {rc.tag} -R {REPO}"
    runs_listed = f"gh run list --workflow {WORKFLOW} --branch {rc.tag} -R {REPO}"
    release = _release(ctx, rc.tag)
    if release == "published":
        lines.append(f"Its release is published ({view}): nothing remains.")
        return "\n".join(lines)
    if later := _later(ctx, rc):
        lines.append(
            f"But {later} exists already: don't finish {rc.tag}, since a "
            "candidate never comes after a higher one or after its final. "
            "Leave its tag without a release."
        )
        if release == "draft":
            lines += _drop_draft(ctx, rc, commit, later, runs_listed)
        return "\n".join(lines)
    remaining = []
    if release == "draft":
        lines.append(f"Its draft release exists: {view}")
    else:
        notes = rc.published_notes if rc.published_notes.is_file() else rc.notes
        remaining.append(_release_command(rc, notes))
    workflow = _workflow_command(rc)
    try:
        runs = [run for run in _runs(ctx, rc.tag) if run.get("headSha") == commit]
    except Refused as refused:
        if remaining:
            lines += ["To finish this one by hand, create its release:"]
            lines.append(_listed(remaining))
        lines += [
            f"{refused}: publish can't tell whether the Release workflow runs "
            "on the tag already, and two runs at once would both publish it. "
            f"Start it only if {runs_listed} lists no run on it:",
            _listed([workflow]),
        ]
        return "\n".join(lines)
    if not runs:
        lines += [
            "To finish this one by hand, run what remains (GitHub can take a few "
            f"seconds to list a run just started: if {runs_listed} lists one, "
            "start no other):",
            _listed([*remaining, workflow]),
        ]
        return "\n".join(lines)
    latest = runs[0]
    url, conclusion = latest.get("url"), latest.get("conclusion")
    if latest.get("status") != "completed":
        lines.append(
            f"A Release run on it is in progress: {url}. Wait for it and start "
            "no other: two runs on the tag at once would both publish it. Then "
            "run publish again if the release isn't published."
        )
    elif conclusion == "success":
        lines.append(
            f"The Release run on it passed ({url}), yet its release is "
            + ("still a draft" if release else "missing")
            + f": check the run and the release ({view}) before running anything."
        )
    else:
        rerun = ["gh", "run", "rerun", str(latest.get("databaseId")), "--failed"]
        lines += [
            f"The Release run on it ended {conclusion!r}: {url}. To finish this "
            "one by hand, fix the cause, then re-run its failed jobs "
            '(CONTRIBUTING.md, "Releasing", step 6) rather than start another '
            "run:",
            _listed([*remaining, [*rerun, "-R", REPO]]),
        ]
    return "\n".join(lines)


def _drop_draft(
    ctx: Context, rc: Candidate, commit: str, later: str, runs_listed: str
) -> list[str]:
    """How to delete the draft release of a candidate that must not be
    finished: a Release run on its tag needs only that draft to publish it,
    so one in progress is cancelled first, never waited for."""
    delete = ["gh", "release", "delete", rc.tag, "-R", REPO]
    why = "delete its draft release (release-please reads the releases)"
    try:
        runs = [run for run in _runs(ctx, rc.tag) if run.get("headSha") == commit]
    except Refused as refused:
        return [
            f"{refused}: publish can't tell whether a Release run on the tag is "
            f"in progress. {_cancel_then_delete(rc, later)}"
        ]
    going = [run for run in runs if run.get("status") != "completed"]
    if not going:
        return [f"Then {why}:", _listed([delete])]
    cancel = [
        ["gh", "run", "cancel", str(run.get("databaseId")), "-R", REPO] for run in going
    ]
    return [
        f"A Release run on it is in progress ({going[0].get('url')}): it would "
        f"publish {rc.tag} after {later}. Cancel it; whatever it published "
        "before the cancel (PyPI, GHCR) can't be undone. Then, once it shows "
        f"as completed ({runs_listed}), {why}:",
        _listed([*cancel, delete]),
    ]


def _cancel_then_delete(rc: Candidate, after: str, *, known: bool = True) -> str:
    """_drop_draft's advice when the runs on the tag can't be read: any Release
    run in progress is cancelled, then the draft deleted. after: what the run
    would publish the candidate after. known: the release is known to be a
    draft; else all of it holds only if it shows as one, and a published
    release is never deleted."""
    runs_listed = f"gh run list --workflow {WORKFLOW} --branch {rc.tag} -R {REPO}"
    delete = ["gh", "release", "delete", rc.tag, "-R", REPO]
    steps = (
        f"any Release run that {runs_listed} lists in progress (gh run cancel "
        f"<run id> -R {REPO}): it would publish {rc.tag} after {after}, and what "
        "it publishes can't be undone. Then, once none is in progress, "
    )
    if known:
        return (
            f"Cancel {steps}delete its draft release (release-please reads the "
            "releases):\n" + _listed([delete])
        )
    return (
        "Its release couldn't be listed either: only if gh release view "
        f"{rc.tag} -R {REPO} shows it as a draft, cancel {steps}delete that "
        "draft (release-please reads the releases):\n"
        + _listed([delete])
        + "\nIf it shows it published, or no release, nothing remains to "
        "delete: leave it."
    )


def _unread_tag(ctx: Context, rc: Candidate, prepared: str, refused: Refused) -> str:
    """publish's refusal when GitHub has the candidate's tag but couldn't say
    which commit it is on: what to do for either commit. It may be this
    candidate's own tag, which an earlier publish pushed: then a new number,
    or deleting its draft, would give up what remains of it, and its release
    may be published already (_finish_by_hand's first question)."""
    look = _shown(["git", "ls-remote", REPO_URL, f"refs/tags/{rc.tag}"])
    final = f"v{rc.final}"
    view = f"gh release view {rc.tag} -R {REPO}"
    try:
        release: str | None = _release(ctx, rc.tag)
    except Refused:
        release = "unknown"
    try:
        later = _later(ctx, rc)
    except Refused, checks.Refused:
        # GitHub may be unreachable for these too: say the order.
        other = (
            "the next candidate needs a new number, above any higher candidate "
            f"of {rc.final}, and none is left once {final} exists"
        )
        mine = (
            ": don't make a new number for it. Finish it only if neither "
            f"{final} nor a higher candidate of {rc.final} exists: a candidate "
            "never comes after a higher one or after its final. If one does, "
            "leave its tag without a release"
            + _abandon(rc, release, f"{final} or that candidate")
        )
    else:
        other = (
            f"the number is spent, and {_past(rc, later)}"
            if later
            else "the next candidate needs a new number"
        )
        mine = (
            f", but {later} exists already: don't finish it, since a candidate "
            "never comes after a higher one or after its final. Leave its tag "
            "without a release" + _abandon(rc, release, later)
            if later
            else " (don't make a new number"
            + ("" if release is None else " or delete its draft release")
            + ")."
        )
    if release == "published":
        mine = f", and its release is published ({view}): nothing remains."
    return (
        f"{refused}: GitHub has the tag {rc.tag}, but publish couldn't read "
        f"which commit it is on. Run publish again. If it keeps failing, {look} "
        f"shows it. On another commit, {other}. On {prepared}, an earlier "
        f"publish pushed it{mine}"
    )


def _abandon(rc: Candidate, release: str | None, after: str) -> str:
    """For _unread_tag, after "leave its tag without a release": what to do
    with the release of a candidate that must not be finished, by what
    _release said of it ("unknown" when it couldn't). Only a draft is
    deleted, as _finish_by_hand does."""
    if release == "draft":
        return ". " + _cancel_then_delete(rc, after)
    if release is None:
        return " (it has none)."
    return ". " + _cancel_then_delete(rc, after, known=False)


def _later(ctx: Context, rc: Candidate) -> str | None:
    """What a candidate never comes after: its final (tag or release), or
    else the highest candidate tag of the same final above N; None if neither
    exists. The final first: once it exists no candidate of it can be made,
    so a higher number would be refused too."""
    final = f"v{rc.final}"
    if checks.tag_exists(REPO, final, ctx.gh) or _release_exists(ctx, final):
        return final
    # The Release workflow's own lookup (scripts/release_checks.py, #478).
    if higher := checks.higher_candidates(REPO, rc.version, ctx.gh):
        return f"v{rc.final}rc{higher[-1]}"
    return None


def _past(rc: Candidate, later: str) -> str:
    """What later, _later's answer, leaves to make instead of rc: no
    candidate once the final exists, else the number after the highest
    candidate (not rc's next number, which would be refused in turn)."""
    if later == f"v{rc.final}":
        return (
            f"{later} exists too: a release candidate comes before its final "
            f"release, never after, so no candidate of {rc.final} is left to make"
        )
    number = int(later.rpartition("rc")[2])
    return (
        f"{later} exists too, and a candidate number is never used after a "
        f"higher one: make {rc.final}rc{number + 1} instead"
    )


def _require_unreleased(
    ctx: Context, rc: Candidate, prepared: str | None = None
) -> None:
    """Neither the candidate nor its final, as a tag or a release, nor a
    higher candidate of the same final as a tag. prepared:
    the version commit publish was given, whose tag an earlier publish may
    have pushed already."""
    if checks.tag_exists(REPO, rc.tag, ctx.gh):
        try:
            on = _remote_ref(ctx, f"refs/tags/{rc.tag}")
        except Refused as refused:
            if prepared:
                raise Refused(_unread_tag(ctx, rc, prepared, refused)) from None
            on = None
        if prepared and on == prepared:
            raise Refused(_finish_by_hand(ctx, rc, prepared))
        where = f" (on {on[:12]})" if on else ""
        # _later's order: once the final exists, no number of it is left.
        later = _later(ctx, rc)
        instead = (
            f". {_past(rc, later)}" if later else ": make the next candidate number"
        )
        first = "" if later == f"v{rc.final}" else " first"
        raise Refused(
            f"The tag {rc.tag} exists already{where}, and a tag can never be "
            f"moved or reused{instead}. If the tag has a draft release that "
            f"nothing will publish, delete it{first} (release-please reads the "
            f"releases): gh release delete {rc.tag} -R {REPO}"
        )
    released = _release_exists(ctx, rc.tag)
    later = _later(ctx, rc)
    if released and later:
        # _later's order, as for the tag: the next number may be spent too.
        first = "" if later == f"v{rc.final}" else " first"
        raise Refused(
            f"A GitHub release for {rc.tag} exists already. {_past(rc, later)}. "
            f"If the release is a draft nothing published, delete it{first} "
            f"(release-please reads the releases): gh release delete {rc.tag} "
            f"-R {REPO}"
        )
    if released:
        raise Refused(
            f"A GitHub release for {rc.tag} exists already. If it is a draft "
            "nothing published, delete it; otherwise make the next candidate "
            "number."
        )
    if later == f"v{rc.final}":
        raise Refused(
            f"{later} exists: a release candidate comes before its final release, "
            "never after (release-please would read it as the newest release)."
        )
    if later:
        number = int(later.rpartition("rc")[2])
        raise Refused(
            f"{later} exists already: a candidate number is never used after a "
            f"higher one. Make {rc.final}rc{number + 1} instead."
        )


def _require_no_earlier_draft(ctx: Context, rc: Candidate) -> None:
    """No lower candidate of the same final left as a draft release (#590).
    A candidate that won't be published leaves no draft behind
    (release-please reads the releases), and preparing a higher number is
    when one is given up. Deleting the draft keeps its tag: a candidate
    number is never reused. A Release run in progress on its tag may still
    publish it: then no deletion is named, which would fail that run after
    it published to PyPI."""
    drafts = [
        tag
        for number in range(1, rc.number)
        if _release(ctx, tag := f"v{rc.final}rc{number}") == "draft"
    ]
    if not drafts:
        return
    which = (
        "An earlier candidate of {} is still a draft GitHub release"
        if len(drafts) == 1
        else "Earlier candidates of {} are still draft GitHub releases"
    ).format(rc.final)
    lines = [
        f"{which}: {', '.join(drafts)}. A candidate that won't be published "
        "leaves no draft behind (release-please reads the releases)."
    ]
    for tag in drafts:
        # No --yes: gh asks to confirm, a last look in case the candidate
        # was published since this check.
        delete = ["gh", "release", "delete", tag, "-R", REPO]
        runs_listed = f"gh run list --workflow {WORKFLOW} --branch {tag} -R {REPO}"
        try:
            runs = _runs(ctx, tag)
        except Refused as refused:
            lines += [
                f"{refused}: prepare can't tell whether a Release run on {tag} "
                f"is in progress. Only once {runs_listed} lists none, and if "
                f"{tag} won't be published, delete its draft (its tag stays):",
                _listed([delete]),
            ]
            continue
        if going := [run for run in runs if run.get("status") != "completed"]:
            lines.append(
                f"A Release run on {tag} is in progress ({going[0].get('url')}): "
                "it may still publish it. Wait for it to end, and delete nothing "
                "while it runs."
            )
            continue
        lines += [
            f"If {tag} won't be published, delete its draft (its tag stays: a "
            "candidate number is never reused):",
            _listed([delete]),
            "If it will, finish it first: run publish "
            f"{tag.removeprefix('v')} in the checkout that prepared it: it "
            "names what remains.",
        ]
    lines.append(f"Then run prepare {rc.version} again.")
    raise Refused("\n".join(lines))


def _require_no_branch(ctx: Context, rc: Candidate) -> None:
    """prepare always makes a new commit, so an rc/ branch on GitHub holds
    another one: the push would fail, after the state had named the new one."""
    if not (on := _remote_ref(ctx, f"refs/heads/{rc.branch}")):
        return
    try:
        runs: list[dict] | None = _runs(ctx, rc.branch)
    except Refused:
        runs = None
    raise Refused(
        f"{rc.branch} exists on GitHub already, at {on[:12]}: {rc.version} was "
        "prepared there before, maybe in another checkout. "
        + _their_branch(
            rc,
            on,
            runs,
            "Publish that one from the checkout that prepared it, or prepare "
            f"the next candidate number, {rc.final}rc{rc.number + 1}.",
            "delete it and prepare again",
            [],
        )
    )


def _their_branch(
    rc: Candidate,
    on: str,
    runs: list[dict] | None,
    choice: str,
    then: str,
    after: list[list[str]],
) -> str:
    """What to do about rc/ on GitHub at on, a commit another prepare made:
    its dry run reads the branch, so deleting it is only a fallback once
    nothing uses it, and never offered while a run of it is listed. runs:
    those on the branch, None if they couldn't be listed; choice: what to
    do instead; then and after: what follows the deletion."""
    if theirs := [run for run in runs or [] if run.get("headSha") == on]:
        return f"Its dry run: {theirs[0].get('url')}. Don't delete its branch. {choice}"
    unknown = (
        "It has no dry run listed yet, which may be starting"
        if runs is not None
        else "Its dry runs couldn't be listed"
    )
    delete = [*PUSH, REPO_URL, "--delete", rc.branch]
    return (
        f"{unknown}: don't delete its branch while anything may use it. "
        f"{choice}\nOnly if nothing uses that branch any more, {then}:\n"
        + _listed([delete, *after])
    )


def _require_nothing_releasable(ctx: Context, base: str, main: str) -> None:
    """scripts/release_checks.py's rule: the release pull request's check
    fails while main has a releasable change since its last candidate's base."""
    if changed := checks.releasable_since(base, [main]):
        listed = "\n".join(f"{sha[:12]} {subject}" for sha, subject in changed)
        raise Refused(
            f"main has releasable changes since the base {base[:12]}: the "
            "release pull request's check would refuse this candidate. Prepare "
            f"a new candidate from main instead:\n{listed}"
        )


def _require_version_commit(ctx: Context, rc: Candidate, base: str) -> None:
    """HEAD is base plus scripts/set_version.py X.Y.ZrcN and nothing else: the
    Release workflow's own check (scripts/release_checks.py)."""
    expected = checks.with_version(base, rc.version)
    actual = ctx.git("rev-parse", "HEAD^{tree}")
    if expected != actual:
        changed = ctx.git("diff", "--stat", expected, actual)
        raise Refused(
            f"HEAD is not the base {base[:12]} plus scripts/set_version.py "
            f"{rc.version}:\n" + changed
        )


def _runs(ctx: Context, ref: str) -> list[dict]:
    """The Release workflow's manual runs on a branch or tag, newest first."""
    status, out, err = ctx.gh(
        [
            "run",
            "list",
            "-R",
            REPO,
            "--workflow",
            WORKFLOW,
            "--branch",
            ref,
            # A candidate's dry run and its publishing run are both started
            # by a dispatch (on rc/ and on the tag): no other event publishes
            # a candidate.
            "--event",
            "workflow_dispatch",
            "--json",
            "databaseId,headSha,status,conclusion,url",
            "--limit",
            "50",
        ]
    )
    if status:
        raise Refused(f"Could not list the runs on {ref}: {err.strip()}")
    try:
        runs = json.loads(out or "[]")
    except json.JSONDecodeError:
        raise Refused(
            f"gh run list answered something else than JSON: {out!r}"
        ) from None
    return sorted(runs, key=lambda run: run.get("databaseId", 0), reverse=True)


def _new_run(ctx: Context, ref: str, commit: str, known: set[int]) -> str | None:
    """The URL of the run just started on ref for commit, once GitHub lists it."""
    for attempt in range(ctx.polls):
        if attempt:
            ctx.sleep(ctx.poll_seconds)
        try:
            runs = _runs(ctx, ref)
        except Refused:
            continue
        for run in runs:
            if run.get("headSha") == commit and run.get("databaseId") not in known:
                return str(run.get("url"))
    return None


def _require_dry_run_passed(ctx: Context, rc: Candidate, commit: str, base: str) -> str:
    every = _runs(ctx, rc.branch)
    runs = [run for run in every if run.get("headSha") == commit]
    if not runs:
        dispatch = ["gh", "workflow", "run", WORKFLOW, "--ref", rc.branch, "-R", REPO]
        on = _remote_ref(ctx, f"refs/heads/{rc.branch}")
        if on == commit:
            raise Refused(
                f"No dry run of {commit[:12]} on {rc.branch}. Start one, and "
                f"publish once it has passed:\n{_listed([dispatch])}"
            )
        # A dry run of the branch as it is would test another commit.
        push = [*PUSH, REPO_URL, f"{commit}:refs/heads/{rc.branch}"]
        if not on:
            raise Refused(
                f"No dry run of {commit[:12]}, and {rc.branch} on GitHub is "
                f"missing, not at {commit[:12]}. Push the commit there, start "
                "the dry run, and publish once it has passed:\n"
                + _listed([push, dispatch])
            )
        # prepare never pushes over an rc/ branch: another checkout prepared
        # the same number, and its dry run reads the branch.
        lead = (
            f"No dry run of {commit[:12]}, and {rc.branch} on GitHub is at "
            f"{on[:12]}, not at {commit[:12]}: another checkout prepared "
            f"{rc.version} there."
        )
        next_number = (
            "Publish that one from its checkout, or prepare the next candidate "
            f"number, {rc.final}rc{rc.number + 1}, from the base:\n"
            + _listed([["git", "switch", "--quiet", "--detach", base]])
        )
        raise Refused(
            f"{lead} "
            + _their_branch(
                rc,
                on,
                every,
                next_number,
                "replace it with this commit and dry run it",
                [push, dispatch],
            )
        )
    latest = runs[0]
    url = latest.get("url")
    if latest.get("status") != "completed":
        raise Refused(f"The dry run {url} hasn't finished yet: wait for it to pass.")
    if latest.get("conclusion") != "success":
        raise Refused(
            f"The dry run {url} ended {latest.get('conclusion')!r}, not 'success'. "
            "Re-run it if the cause was outside the commit; otherwise fix the "
            "cause on main and prepare the next candidate number."
        )
    return str(url)


# --- prepare -----------------------------------------------------------------


def _notes(ctx: Context, rc: Candidate, base: str, top: Path) -> str:
    """A draft of the candidate's notes, from NOTES_TEMPLATE: what changed
    since the last release, what to test, and Claude Code's
    MCP_PROTOCOL_NEGOTIATION=auto."""
    manifest = json.loads(
        (top / ".release-please-manifest.json").read_text(encoding="utf-8")
    )
    last = f"v{manifest['.']}"
    python = (top / ".python-version").read_text(encoding="utf-8").strip()
    status, _, _ = ctx.run(["git", "rev-parse", "--verify", "--quiet", last], False)
    if status:
        changes = [
            f"- ({last} {NOT_IN_CLONE} {REPO_URL}`, then list the changes here.)"
        ]
    else:
        changes = [
            f"- {subject} ({sha[:12]})"
            for sha, subject in checks.releasable_since(last, [base])
        ] or [f"- {NO_CHANGE}"]
    template = string.Template((HERE / NOTES_TEMPLATE).read_text(encoding="utf-8"))
    return template.substitute(
        version=rc.version,
        final=rc.final,
        tag=rc.tag,
        last=last,
        python=python,
        changes="\n".join(changes),
    )


@dataclass
class _Local:
    """What prepare changed in this checkout so far, for _undo."""

    # set_version.py's files as it wrote them, once it has run.
    wrote: dict[str, bytes] | None = None
    commit: str | None = None  # the version commit, once made
    detached: bool = False  # once prepare's git switch --detach ran
    committing: bool = False  # from the moment git commit starts
    tested: bool = False  # once the unit tests started: the .venv has the version
    written: list[Path] = field(default_factory=list)  # under .release/
    made: list[Path] = field(default_factory=list)  # folders, deepest first


def _content(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except OSError:
        return None


def _require_only_version(
    ctx: Context, top: Path, wrote: dict[str, bytes], what: str
) -> None:
    """The working tree holds set_version.py's files as it wrote them, and no
    other change: the version commit takes those files only."""
    edited = [name for name, data in wrote.items() if _content(top / name) != data]
    other = [path for path in _changes(ctx) if path not in wrote]
    if edited or other:
        raise Refused(
            f"{what} besides the version: " + ", ".join(sorted(edited) + sorted(other))
        )


def _branch(ctx: Context) -> str | None:
    """The branch HEAD is on, or None when it is detached."""
    status, out, _ = ctx.run(
        ["git", "symbolic-ref", "--quiet", "--short", "HEAD"], False
    )
    return out.strip() if status == 0 else None


def _require_head(ctx: Context, base: str, branch: str | None, during: str) -> None:
    """HEAD is still base, on branch (or detached): a commit made meanwhile
    would take set_version.py's files, or sit under the version commit, and
    the undo would restore the base's files over it."""
    if ctx.git("rev-parse", "HEAD^{commit}") != base or _branch(ctx) != branch:
        raise Refused(
            f"HEAD moved while {during} (it was {base[:12]}"
            + (f" on {branch}" if branch else "")
            + "): run prepare again from the commit to test."
        )


def _require_on_base(ctx: Context, base: str, branch: str | None) -> None:
    """HEAD, detached by prepare, and branch are both still at base, and HEAD
    still detached, right before the version commit: a commit made on either
    meanwhile, or a switch to a branch (git commit would make the version
    commit on it), is refused before prepare commits, and _undo names it as a
    move of the checkout."""
    head = ctx.git("rev-parse", "HEAD^{commit}")
    tip = ctx.git("rev-parse", f"refs/heads/{branch}^{{commit}}") if branch else base
    if head != base or tip != base:
        moved = [f"HEAD is at {head[:12]}"] if head != base else []
        moved += [f"{branch} is at {tip[:12]}"] if tip != base else []
        raise Refused(
            "A commit was made while prepare ran: "
            + " and ".join(moved)
            + f", not at the base {base[:12]}. Run prepare again from the commit "
            "to test."
        )
    if on := _branch(ctx):
        raise Refused(
            f"HEAD was switched to {on} while prepare ran, after prepare detached "
            f"it at the base {base[:12]}. Run prepare again from the commit to "
            "test."
        )


def _branches(ctx: Context, how: str, commit: str) -> list[str]:
    """The local branches that point at commit (how: "points-at") or contain
    it ("contains"); none when git can't tell."""
    try:
        out = _read(
            ctx,
            "for-each-ref",
            "--format=%(refname:short)",
            f"--{how}={commit}",
            "refs/heads/",
        )
    except Refused:
        return []
    return out.split()


def _version_commit(
    ctx: Context,
    rc: Candidate,
    base: str,
    branch: str | None,
    top: Path,
    local: _Local,
) -> str:
    """set_version.py, the unit tests, the version commit on a detached HEAD
    and its check, then the state and the notes: what prepare does before
    anything leaves this clone. Records what it changed in local."""
    status, out, err = ctx.run(
        [
            sys.executable,
            "-I",
            "-B",
            *("-X", "utf8"),  # its output, which Windows would encode otherwise
            str(top / "scripts" / "set_version.py"),
            rc.version,
            "--root",
            str(top),
        ],
        False,
    )
    if status:
        raise Refused(err.strip() or out.strip())
    print(out.strip())
    local.wrote = {name: (top / name).read_bytes() for name in VERSIONED}
    # Something saved or committed in the checkout since the clean check
    # would go into the version commit, or under it.
    _require_head(ctx, base, branch, "set_version.py ran")
    _require_only_version(
        ctx, top, local.wrote, "The working tree changed while prepare ran"
    )

    print("Running the unit tests (uv run --locked pytest) ...")
    local.tested = True
    status, _, _ = ctx.run(["uv", "run", "--locked", "pytest"], True)
    if status:
        raise Refused(
            f"The unit tests failed with version {rc.version} set. (A 2.0.0 "
            "candidate fails them while a tool is still pending: #277, "
            "test_no_tool_is_pending_from_2_0_0; or while a GAPS entry or a "
            'DESCRIPTIONS_ALLOWED entry of kind "issue" is left: ADR 0008, '
            "test_no_gap_is_listed_from_2_0_0.)"
        )
    # The tests take minutes: a commit made meanwhile (`git commit -a` takes
    # set_version.py's files too) is refused, and _undo names it.
    _require_head(ctx, base, branch, "the tests ran")
    _require_only_version(
        ctx, top, local.wrote, "The working tree changed while the tests ran"
    )

    # Detached: the version commit is reachable only from its rc/ branch and
    # its tag, never from a local branch such as main.
    ctx.git("switch", "--quiet", "--detach")
    local.detached = True
    # A commit made on the branch since the last _require_head (a `git commit
    # -a` takes all of set_version.py's files, and the version commit would
    # find nothing to commit): refused before prepare commits anything.
    _require_on_base(ctx, base, branch)
    local.committing = True
    try:
        ctx.git("commit", "--quiet", "-m", f"chore: {rc.version}", "--", *local.wrote)
    except Refused:
        # git commit failed: HEAD didn't move, prepare made no commit. One
        # made on the detached HEAD since the check may have taken the files.
        local.committing = False
        _require_on_base(ctx, base, branch)
        raise
    commit = local.commit = ctx.git("rev-parse", "HEAD")
    # HEAD switched to a branch after that check: git commit made the version
    # commit on that branch, which still holds it. Before the parent check,
    # which would name the branch's commits as made meanwhile; _undo names the
    # branch and how to take the version commit off it.
    held = ctx.git(
        "for-each-ref",
        "--format=%(refname:short)",
        f"--points-at={commit}",
        "refs/heads/",
    ).split()
    on = _branch(ctx)
    if held:
        raise Refused(
            f"The version commit {commit[:12]} is on {', '.join(held)}, not on a "
            "detached HEAD."
        )
    if on:
        raise Refused(
            f"HEAD was switched to {on} while prepare ran, once the version "
            f"commit {commit[:12]} was made."
        )
    # A commit made on the detached HEAD after that check, and before the
    # version commit, sits under it: the version commit is not on the base
    # (publish would refuse it), and _undo names the commits under it. Before
    # the tree check, which compares with the base plus the version, so that
    # one that changed another file is named as what it is too.
    parents = ctx.git("rev-list", "--parents", "-n", "1", commit).split()[1:]
    tip = ctx.git("rev-parse", f"refs/heads/{branch}^{{commit}}") if branch else base
    if parents != [base] or tip != base:
        # Or HEAD was moved onto a branch's commit: that one is the branch's.
        onto = parents[0] if len(parents) == 1 and parents != [base] else None
        holders = _branches(ctx, "contains", onto) if onto else []
        raise Refused(
            (
                f"HEAD was moved to {onto[:12]}, on {', '.join(holders)}, while "
                "prepare ran"
                if onto and holders
                else "A commit was made while prepare ran"
            )
            + ": the version commit "
            f"{commit[:12]} is not on the base {base[:12]}"
            + (f", and {branch} is at {tip[:12]}" if tip != base else "")
            + ". Run prepare again from the commit to test."
        )
    _require_version_commit(ctx, rc, base)

    for folder in (rc.folder, *rc.folder.parents):
        if folder == top or folder.exists():
            break
        local.made.append(folder)
    rc.folder.mkdir(parents=True, exist_ok=True)
    local.written.append(rc.state)
    rc.state.write_text(
        json.dumps({"version": rc.version, "base": base, "commit": commit}, indent=2)
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    if rc.notes.exists():
        print(f"Kept the notes in {rc.notes}.")
    else:
        local.written.append(rc.notes)
        rc.notes.write_text(_notes(ctx, rc, base, top), encoding="utf-8", newline="\n")
        print(f"Wrote a draft of the notes to {rc.notes}: edit it before publishing.")
    return commit


def _attempt(ctx: Context, command: list[str]) -> tuple[int, str, str]:
    """ctx.run, a second Ctrl-C included as a failure: _undo then still says
    what is left to do."""
    try:
        return ctx.run(command, False)
    except KeyboardInterrupt:
        return 1, "", "interrupted"


def _resync(ctx: Context, rc: Candidate, base: str, local: _Local) -> str:
    """After _undo: the unit tests installed the candidate's version in the
    checkout's .venv (#530). If the versioned files are the base's again, a
    sync installs the base's version; otherwise, or if the sync fails, says
    to run it once the checkout holds the version it should have."""
    if not local.tested:
        return ""
    command = _shown(RESYNC)
    status, _, _ = _attempt(ctx, ["git", "diff", "--quiet", base, "--", *VERSIONED])
    if status:
        return (
            f"\nThe unit tests installed {rc.version} in the checkout's .venv: "
            f"once the checkout holds the version it should have, run {command}"
        )
    print(f"Putting the checkout's .venv back on its version ({command}) ...")
    status, out, err = _attempt(ctx, RESYNC)
    if status:
        why = (err or out).strip().splitlines()
        return (
            "\nPutting the checkout's .venv back on its version failed"
            + (f" ({why[-1]})" if why else "")
            + f": it still has {rc.version}. Run {command}"
        )
    return f"\nThe checkout's .venv is back on its version too ({command})."


def _undo(
    ctx: Context,
    rc: Candidate,
    base: str,
    branch: str | None,
    local: _Local,
    top: Path,
) -> str:
    """Puts the checkout back as prepare found it, before anything was pushed:
    set_version.py's edits undone, HEAD back at the base (on its branch, if it
    was on one; a version commit already made is left on no branch, unless a
    branch holds it: _undo_held), and what this run wrote to .release/
    removed. Only set_version.py's files, and only as it wrote them: every
    other change stays, named, and a versioned file that changed after it
    wrote it, and so still holds the version, is named as such. A checkout
    moved meanwhile stays where it is (_undo_moved). Says what it did, or
    what is left to do by hand."""
    for path in local.written:
        path.unlink(missing_ok=True)
    for folder in local.made:
        with contextlib.suppress(OSError):
            folder.rmdir()  # only when empty: notes kept from before stay
    if local.committing and not local.commit:
        local.commit = _just_made(ctx, rc, base)
    if local.commit and (held := _branches(ctx, "points-at", local.commit)):
        return _undo_held(ctx, rc, local.commit, held)
    left_on = (
        f" The version commit {local.commit} is left on no branch."
        if local.commit
        else ""
    )

    def told(text: str, back: bool = False) -> str:
        """text, then the commits made on the detached HEAD under the version
        commit, if any: named with it, wherever the undo ends."""
        under = _under(ctx, base, local.commit, back) if local.commit else []
        return "\n".join([text, *under])

    back = (
        ["git", "switch", "--quiet", branch]
        if branch
        else ["git", "switch", "--quiet", "--detach", base]
    )
    was = base[:12] + (f" on {branch}" if branch else "")
    try:
        moved = _moved(ctx, base, branch, local)
    except Refused as refused:
        return told(
            f"Undoing the version failed: {refused}\nNothing was pushed.{left_on} "
            f"If HEAD is still {was} or on the version commit, restore the files "
            "of scripts/set_version.py that git status shows changed, then:\n"
            + _listed([back])
            + "\nIf it moved, take the version out of what moved it by hand."
        )
    if moved:
        return told(_undo_moved(ctx, rc, base, branch, local, top, moved, left_on))
    # Versioned files that changed after set_version.py wrote them yet still
    # hold the version: left as they are, but never called undone.
    holding: list[str] = []
    if local.wrote is None:
        # Stopped while set_version.py ran, or it refused: prepare checked the
        # tree clean just before it, so its versioned files that differ from
        # HEAD are that script's (only an edit saved during its own brief run
        # could be among them).
        status, out, err = _attempt(
            ctx, ["git", "diff", "--name-only", "-z", "HEAD", "--", *VERSIONED]
        )
        if status:
            return (
                f"Undoing the version failed: {err.strip() or out.strip()}\n"
                "Nothing was pushed. Restore the files of scripts/set_version.py "
                f"that git status shows changed, then:\n{_listed([back])}"
            )
        paths = [path for path in out.split("\0") if path]
    else:
        paths = [
            name for name, data in local.wrote.items() if _content(top / name) == data
        ]
        edited = sorted(set(local.wrote) - set(paths))
        if edited and local.commit:
            # The commit holds them as they are now: switching away would
            # take that out of the working tree.
            them = "it" if len(edited) == 1 else "them"
            return told(
                "Not undone: " + ", ".join(edited) + " changed after "
                f"scripts/set_version.py wrote {them}, so the checkout stays on "
                f"the version commit {local.commit}, on no branch, with every "
                "change in place, and nothing was pushed. Keep what you need, "
                f"then:\n{_listed([back])}"
            )
        holding = [
            name for name in edited if _adds(ctx, rc, name, base, _content(top / name))
        ]
    if not paths and not holding and not local.commit and _branch(ctx) == branch:
        left = _left(ctx)
        return (
            f"prepare changed nothing and pushed nothing.{left}"
            if left
            else ("Nothing was changed or pushed.")
        )
    steps = [back]
    if paths:
        restore = ["git", "restore", f"--source={base}", "--staged", "--worktree"]
        steps.insert(0, [*restore, "--", *paths])
    for done, step in enumerate(steps):
        status, out, err = _attempt(ctx, step)
        if status:
            # The steps leave the holding files as they are: say so here too.
            still = (
                f"\n{', '.join(holding)} {_holding(rc, base, holding)}"
                if holding
                else ""
            )
            return told(
                f"Undoing the version failed: {err.strip() or out.strip()}\n"
                f"Nothing was pushed.{left_on} Put the checkout back by hand:\n"
                + _listed(steps[done:])
                + still
            )
    where = f"{base[:12]}" + (f" on {branch}" if branch else "")
    left = _left(ctx, holding)
    under = _under(ctx, base, local.commit, True) if local.commit else []
    if holding:
        return "\n".join(
            [
                f"The version is undone except in {', '.join(holding)}. The "
                f"checkout is back at {where}, and nothing was pushed.{left_on} "
                f"{', '.join(holding)} {_holding(rc, base, holding)}"
                + (f"\n{left.strip()}" if left else ""),
                *under,
            ]
        )
    if left or under:
        return "\n".join(
            [
                f"The version is undone: the checkout is back at {where}, and "
                f"nothing was pushed.{left_on}{left}",
                *under,
            ]
        )
    return (
        f"The version is undone: the checkout is back at {where}, as it was, "
        f"and nothing was pushed.{left_on}"
    )


def _read(ctx: Context, *args: str) -> str:
    """ctx.git for _undo: a second Ctrl-C is a failure too."""
    status, out, err = _attempt(ctx, ["git", *args])
    if status:
        raise Refused(f"git {' '.join(args)} failed: {err.strip() or out.strip()}")
    return out.strip()


def _just_made(ctx: Context, rc: Candidate, base: str) -> str | None:
    """The version commit, when prepare stopped once git commit had made it
    but before it was recorded: HEAD, changing only set_version.py's files
    against its one parent, and either detached on base with no branch on it,
    or held by a branch HEAD was switched to meanwhile (git commit then made
    it there) with prepare's subject, `chore: X.Y.ZrcN`. A commit a branch
    holds without that subject is someone else's. None otherwise, or if git
    can't tell."""
    try:
        head = _read(ctx, "rev-parse", "HEAD^{commit}")
        parents = _read(ctx, "rev-list", "--parents", "-n", "1", head).split()[1:]
        if len(parents) != 1 or head == base:
            return None
        (parent,) = parents
        changed = _read(ctx, "diff", "--name-only", "-z", parent, head).split("\0")
        subject = _read(ctx, "log", "-1", "--format=%s", head)
    except Refused:
        return None
    if not set(changed) - {""} <= set(VERSIONED):
        return None
    if _branches(ctx, "points-at", head):
        return head if subject == f"chore: {rc.version}" else None
    detached = _attempt(ctx, ["git", "symbolic-ref", "--quiet", "HEAD"])[0] != 0
    return head if detached and parent == base else None


def _undo_held(ctx: Context, rc: Candidate, commit: str, held: list[str]) -> str:
    """_undo once a branch holds prepare's version commit: HEAD was switched
    to that branch after prepare's last check, and git commit made the version
    commit there. Resetting a branch is not prepare's to do: it leaves the
    checkout and the branch as they are, and names the commands that take the
    version commit off the branch, back to the tip it had before."""
    status, out, _ = _attempt(
        ctx, ["git", "symbolic-ref", "--quiet", "--short", "HEAD"]
    )
    on = out.strip() if status == 0 else None
    names = ", ".join(held)
    how = (
        f"HEAD was switched to {on} while prepare ran, and git commit made it there"
        if on in held
        else "a branch was set to it while prepare ran"
    )
    steps = [
        step
        for name in held
        for step in (
            ["git", "switch", "--quiet", name],
            ["git", "reset", "--quiet", "--keep", f"{commit[:12]}^"],
        )
    ]
    return (
        f"prepare's version commit {commit[:12]} (chore: {rc.version}) is on "
        f"{names}: {how}. Nothing was pushed. prepare leaves the checkout and "
        f"{names} as they are; take the version commit off {names}, back to the "
        f"commit under it, with:\n{_listed(steps)}{_left(ctx)}"
    )


def _since(ctx: Context, base: str, now: str, heading: str) -> list[str]:
    """The commits base..now under heading, one line each (ten at most, then
    how many more); none when there are none, how to list them when git
    can't."""
    try:
        count = int(_read(ctx, "rev-list", "--count", f"{base}..{now}"))
        log = _read(
            ctx, "log", "--oneline", "--no-decorate", "-n", "10", f"{base}..{now}"
        )
    except Refused, ValueError:
        return [f"git log {base[:12]}..{now[:12]} lists the commits since."]
    if not count:
        return []
    lines = [heading, *(f"  {line}" for line in log.splitlines())]
    if count > 10:
        lines.append(f"  ... and {count - 10} more")
    return lines


def _under(ctx: Context, base: str, commit: str, back: bool) -> list[str]:
    """What _undo says of the commits made on the detached HEAD under the
    version commit, when its parent is not the base: they are on no branch
    either, their changes are no longer in the checkout once it is back at
    the base (back), and how to keep them. Nothing when its parent is the
    base."""
    try:
        parents = _read(ctx, "rev-list", "--parents", "-n", "1", commit).split()[1:]
    except Refused:
        return [
            f"If the version commit is not on the base, git log {base[:12]}.."
            f"{commit[:12]}^ lists the commits made under it while prepare ran."
        ]
    if parents == [base] or len(parents) != 1:
        return []
    (parent,) = parents
    gone = ", and their changes are not in the checkout, at the base" if back else ""
    if holders := _branches(ctx, "contains", parent):
        # HEAD was moved onto a branch's commit, not committed on: those
        # commits are that branch's, whenever they were made.
        return _since(
            ctx,
            base,
            parent,
            f"The version commit is on {parent[:12]}, not on the base: the commits "
            f"under it since {base[:12]} are on {', '.join(holders)}{gone}:",
        )
    lines = _since(
        ctx,
        base,
        parent,
        f"The version commit is on {parent[:12]}, not on the base: the commits "
        f"under it since {base[:12]}, made while prepare ran, are on no branch "
        f"with it{gone}:",
    )
    if not lines:
        return []
    lines.append(f"To keep them, put a branch on them: git branch <name> {parent[:12]}")
    return lines


def _moved(
    ctx: Context, base: str, branch: str | None, local: _Local
) -> tuple[str, str, str] | None:
    """Where the checkout is, when not where prepare left it: (the commit,
    how to name it, HEAD) once a commit or a switch made while prepare ran
    moved branch, or HEAD, away from base. None while branch is still at base
    and HEAD on it, or detached at base or at the version commit prepare
    made."""
    head = _read(ctx, "rev-parse", "HEAD^{commit}")
    status, out, _ = _attempt(
        ctx, ["git", "symbolic-ref", "--quiet", "--short", "HEAD"]
    )
    on = out.strip() if status == 0 else None
    tip = _read(ctx, "rev-parse", f"refs/heads/{branch}^{{commit}}") if branch else None
    # prepare's own: base on branch, then detached at base, then the commit.
    if tip in (None, base) and (
        (on == branch and head == base) or (on is None and head in (base, local.commit))
    ):
        return None
    if tip and tip != base:
        return tip, f"{branch} is at {tip[:12]}", head
    where = f"HEAD is at {head[:12]}" + (f" on {on}" if on else ", on no branch")
    return head, where, head


def _undo_moved(
    ctx: Context,
    rc: Candidate,
    base: str,
    branch: str | None,
    local: _Local,
    top: Path,
    moved: tuple[str, str, str],
    left_on: str,
) -> str:
    """_undo once the checkout moved while prepare ran (_moved): HEAD stays
    where the commit or switch made meanwhile put it (off the version commit,
    back to branch, if that is checked out), and nothing of the base is
    restored over it. It names the commits since the base, and the versioned
    files they made hold the version (`git commit -a` takes set_version.py's
    edits), and undoes set_version.py's edits still uncommitted against HEAD,
    so that a commit made meanwhile keeps its own changes."""
    now, where, head = moved
    was = base[:12] + (f" on {branch}" if branch else "")
    lines = [
        f"The checkout moved while prepare ran: {where}, not {was}. prepare "
        "leaves it there and restores nothing of the base over it; nothing "
        f"was pushed.{left_on}"
    ]
    lines += _since(ctx, base, now, f"The commits since {base[:12]}:")
    carried: list[str] = []
    try:
        changed = _read(ctx, "diff", "--name-only", "-z", base, now, "--", *VERSIONED)
        # Added by those commits: a mention the base had already, such as an
        # example in README.md, is not set_version.py's edit.
        carried = [
            name
            for name in changed.split("\0")
            if name and _adds(ctx, rc, name, base, _read(ctx, "show", f"{now}:{name}"))
        ]
    except Refused:
        lines.append(
            f"Check whether those commits hold version {rc.version}:\n"
            + _listed([["git", "diff", base[:12], now[:12], "--", *VERSIONED]])
        )
    if carried:
        them, hold = ("it", "holds") if len(carried) == 1 else ("them", "hold")
        lines.append(
            f"{', '.join(carried)} {hold} version {rc.version} at {now[:12]}: a "
            "commit made meanwhile took set_version.py's edits. Take the version "
            f"back out of {them} by hand, keeping that commit's own changes "
            "(this shows both); discarding the working tree's changes doesn't "
            "take it out:\n"
            + _listed([["git", "diff", base[:12], now[:12], "--", *carried]])
        )
    # Off the version commit, or off the moved branch's tip that prepare's own
    # git switch --detach left HEAD on, back to the branch. HEAD left on a
    # commit made on it, on no branch, stays there, as said.
    ours = False
    if branch and local.detached and not local.commit:
        status, _, _ = _attempt(ctx, ["git", "symbolic-ref", "--quiet", "HEAD"])
        _, tip, _ = _attempt(ctx, ["git", "rev-parse", f"refs/heads/{branch}"])
        ours = status != 0 and tip.strip() == head
    if branch and ((local.commit and head == local.commit) or ours):
        back = ["git", "switch", "--quiet", branch]
        status, out, err = _attempt(ctx, back)
        if status:
            lines.append(
                f"Switching back to {branch} failed: {err.strip() or out.strip()}\n"
                f"Switch by hand:\n{_listed([back])}"
            )
            return "\n".join(lines)
    written = (
        list(VERSIONED)
        if local.wrote is None
        else [n for n, data in local.wrote.items() if _content(top / n) == data]
    )
    try:
        out = _read(ctx, "diff", "--name-only", "-z", "HEAD", "--", *VERSIONED)
    except Refused as refused:
        lines.append(
            f"{refused}: restore the files of scripts/set_version.py that git "
            "status shows changed, against HEAD."
        )
        return "\n".join(lines)
    dirty = [path for path in out.split("\0") if path]
    paths = [name for name in written if name in dirty]
    # Edited after set_version.py wrote them, and not committed: as _undo.
    holding = [
        name
        for name in dirty
        if local.wrote is not None
        and name not in paths
        and name not in carried
        and _adds(ctx, rc, name, "HEAD", _content(top / name))
    ]
    if paths:
        restore = ["git", "restore", "--source=HEAD", "--staged", "--worktree"]
        restore += ["--", *paths]
        status, out, err = _attempt(ctx, restore)
        if status:
            lines.append(
                "Undoing set_version.py's uncommitted edits failed: "
                f"{err.strip() or out.strip()}\nUndo them by hand:\n"
                + _listed([restore])
            )
        else:
            lines.append(
                f"set_version.py's uncommitted edits of {', '.join(paths)} are "
                "undone against HEAD."
            )
    if holding:
        lines.append(f"{', '.join(holding)} {_holding(rc, 'HEAD', holding)}")
    if left := _left(ctx, holding):
        lines.append(left.strip())
    return "\n".join(lines)


def _holding(rc: Candidate, since: str, holding: list[str]) -> str:
    """What _undo says of the versioned files it leaves holding the version
    (after their names): how to take it out and keep the edit. since: the
    commit the diff is against, the base, or HEAD once the checkout moved
    (a commit made meanwhile may hold part of the edit)."""
    ref, shows = (
        ("HEAD", "what isn't committed") if since == "HEAD" else (since[:12], "both")
    )
    diffs = _listed([["git", "diff", ref, "--", name] for name in holding])
    one = len(holding) == 1
    them, they, hold = ("it", "it", "holds") if one else ("them", "they", "hold")
    return (
        f"changed after scripts/set_version.py wrote {them}: {they} still "
        f"{hold} version {rc.version} as well as that change. Take the version "
        f"back out of {them} before you commit {them}, keeping your change "
        f"(this shows {shows}):\n{diffs}"
    )


def _mentions(version: str, text: str | bytes | None) -> int:
    """How often text names version, with set_version.py's boundaries
    (VERSION_TEXT): 2.1.0rc1 is not in 2.1.0rc10."""
    if isinstance(text, bytes):
        text = text.decode(errors="replace")
    found = re.findall(rf"(?<![\w.]){re.escape(version)}(?![\w.])", text or "")
    return len(found)


def _adds(
    ctx: Context, rc: Candidate, name: str, ref: str, text: str | bytes | None
) -> bool:
    """text names the version more often than the versioned file name does at
    ref: it holds set_version.py's edit, not only a mention the file had
    already (README.md's example of a candidate number, say). If git can't
    show the file at ref, any mention counts."""
    try:
        before = _read(ctx, "show", f"{ref}:{name}")
    except Refused:
        before = ""
    return _mentions(rc.version, text) > _mentions(rc.version, before)


def _left(ctx: Context, named: list[str] | None = None) -> str:
    """The changes _undo leaves in place: not set_version.py's as it wrote
    them, so not prepare's to discard. named: those already said."""
    try:
        left = [path for path in _changes(ctx) if path not in (named or [])]
    except Refused, KeyboardInterrupt:
        return " Check git status: prepare couldn't."
    if not left:
        return ""
    return (
        " Left as they are, since they are not set_version.py's edits as it "
        "made them: " + ", ".join(left)
    )


def _prepare_interrupted(
    rc: Candidate,
    commit: str,
    stage: str,
    commands: dict[str, list[str]],
    failed: str | None = None,
) -> str:
    """What to do after prepare stopped at stage, once the version commit was
    made and the push begun: the step it was in may have happened. commands:
    its "push", "dispatch" and the switch "back" to the base; failed: the
    push's error, when it failed rather than stopped."""
    push, dispatch, back = commands["push"], commands["dispatch"], commands["back"]
    kept = (
        f"The version commit {commit[:12]} stays prepared in this checkout ({rc.state})"
    )
    later = "publish it from here once its dry run has passed"
    look = _shown(["git", "ls-remote", REPO_URL, f"refs/heads/{rc.branch}"])
    runs = f"gh run list --workflow {WORKFLOW} --branch {rc.branch} -R {REPO}"
    match stage:
        case "push":
            lead = (
                f"Pushing {rc.branch} failed: {failed}\n"
                if failed
                else f"Stopped while pushing {rc.branch}. "
            )
            fix = "fix the cause, then " if failed else ""
            return (
                f"{lead}{kept}. If {look} shows {commit}, start the dry run, "
                "and publish from here once it has passed:\n"
                f"{_listed([dispatch])}\nIf it shows nothing, {fix}push first, "
                f"then the same:\n{_listed([push, dispatch])}\nIf it shows "
                f"another commit, another checkout prepared {rc.version} meanwhile: "
                "don't delete its branch. Publish that one from its checkout, "
                "or prepare the next candidate number here, from the base:\n"
                + _listed([back])
            )
        case "dispatch":
            return (
                f"Stopped while starting the dry run. {kept}: {later}. Check "
                f"whether it started ({runs}): if not, start it:\n"
                + _listed([dispatch])
            )
        case _:
            return (
                f"Stopped after the dry run was started. {kept}: {later}. Find "
                f"it: {runs}"
            )


def prepare(version: str, ctx: Context, top: Path) -> int:
    rc = candidate(version, top)
    _require_clean(ctx)
    base = ctx.git("rev-parse", "HEAD^{commit}")
    branch = _branch(ctx)
    print(f"Fetching main from {REPO_URL} ...")
    main = fetch_main(ctx)
    if not checks.is_ancestor(base, main):
        raise Refused(
            f"HEAD {base[:12]} is not a commit of main on GitHub: check out the "
            "main commit to test (git switch --detach <commit>) and run prepare "
            "from there."
        )
    # publish would refuse such a candidate: no branch or dry run for it.
    _require_nothing_releasable(ctx, base, main)
    _require_unreleased(ctx, rc)
    _require_no_earlier_draft(ctx, rc)
    _require_no_branch(ctx, rc)
    if base != main:
        print(f"Note: HEAD {base[:12]} is not main's tip, {main[:12]}.")
    # Again, right before set_version.py and outside the undo below: an edit
    # saved while prepare asked GitHub would otherwise count as set_version's
    # (or, if it refused, be restored with its files), and a HEAD moved
    # meanwhile would be undone to the wrong commit, past the checks above.
    _require_head(ctx, base, branch, "prepare checked GitHub")
    if changes := _changes(ctx):
        raise Refused(
            "The working tree changed while prepare checked GitHub; commit, "
            "move or remove the changes first: " + ", ".join(changes)
        )

    # From set_version.py on, until the push: a failure or an interruption
    # (Ctrl-C) puts the checkout back as it was (_undo).
    local = _Local()
    try:
        commit = _version_commit(ctx, rc, base, branch, top, local)
    except (Refused, checks.Refused) as refused:
        undone = _undo(ctx, rc, base, branch, local, top)
        raise Refused(f"{refused}\n{undone}{_resync(ctx, rc, base, local)}") from None
    except BaseException:
        undone = _undo(ctx, rc, base, branch, local, top)
        undone += _resync(ctx, rc, base, local)
        print(f"release_candidate: {undone}", file=sys.stderr)
        raise

    push = [*PUSH, "--quiet", REPO_URL, f"{commit}:refs/heads/{rc.branch}"]
    dispatch = ["gh", "workflow", "run", WORKFLOW, "--ref", rc.branch, "-R", REPO]
    commands = {
        "push": push,
        "dispatch": dispatch,
        "back": ["git", "switch", "--quiet", branch]
        if branch
        else ["git", "switch", "--quiet", "--detach", base],
    }
    stage = "push"
    try:
        print(f"Pushing {commit[:12]} to {rc.branch} ...")
        status, out, err = ctx.run(push, False)
        if status:
            raise Refused(
                _prepare_interrupted(
                    rc, commit, stage, commands, err.strip() or out.strip()
                )
            )
        stage = "dispatch"
        known = {run.get("databaseId") for run in _safe_runs(ctx, rc.branch)}
        status, out, err = ctx.run(dispatch, False)
        if status:
            raise Refused(
                f"Starting the dry run failed: {err.strip() or out.strip()}\n"
                f"Start it again: {' '.join(dispatch)}"
            )
        stage = "done"
        url = _new_run(ctx, rc.branch, commit, known)
    except Refused:
        raise
    except BaseException:
        remains = _prepare_interrupted(rc, commit, stage, commands)
        print(f"release_candidate: {remains}", file=sys.stderr)
        raise
    print("Opening the test plan's issue ...")
    plan, planned = _test_plan(ctx, rc, top)
    if planned:
        print("Posting the guide to the person's part ...")
        plan += "\n" + _post_guide(ctx, rc, planned, commit)
    print(
        "\n".join(
            [
                "",
                f"Prepared {rc.version}: {commit} on {rc.branch}.",
                f"The dry run: {url}"
                if url
                else "The dry run started; find it with: gh run list "
                f"--workflow {WORKFLOW} --branch {rc.branch} -R {REPO}",
                f"Edit the notes in {rc.notes}. Once the dry run has passed, a "
                "maintainer publishes from this checkout, at this commit:",
                f"  uv run --no-project scripts/release_candidate.py publish "
                f"{rc.version}",
                f"The unit tests installed {rc.version} in this checkout's .venv: "
                "when you leave the version commit (once it is published, or to "
                f"drop it), run {_shown(RESYNC)}",
                plan,
                *(
                    [
                        "Record the tests there, once it is published, and link it "
                        "from the release pull request "
                        "(docs/release-candidate-testing.md)."
                    ]
                    if planned
                    else []
                ),
            ]
        )
    )
    return 0


# --- the test plan's issue (#515) ---------------------------------------------

PLAN_TEMPLATE = Path(".github/ISSUE_TEMPLATE/release-candidate-test-plan.md")
PLAN_LABEL = "area:testing"  # the template's labels:, which gh doesn't read
# The "op-mcp roadmap" project and the statuses CLAUDE.md ("Tracking work")
# names; tests/test_release_candidate_script.py checks they are CLAUDE.md's.
PROJECT = ["1", "--owner", "LS-Instruments"]
PROJECT_ID = "PVT_kwDOAhi8X84BuQXx"
STATUS_FIELD = "PVTSSF_lADOAhi8X84BuQXxzhsVuek"
PROJECT_TODO = "f75ad846"
ISSUE_TODO = "IS_kgAD"  # the issue's own status
SET_STATUS = (
    "mutation($i:ID!,$s:ID!){setIssueStatus(input:{issueId:$i,statusId:$s})"
    "{issue{number}}}"
)


class _PlanStopped(Exception):
    """A step of the test plan's issue failed: why, said in its summary."""


class _TwoPlans(_PlanStopped):
    """Two issues have the plan's title: which one is the plan is unknown."""


def _fill(text: str, values: dict[str, str]) -> str:
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def _plan_template(top: Path) -> tuple[str, str] | None:
    """The template's title and body, its front matter dropped."""
    try:
        text = (top / PLAN_TEMPLATE).read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.match(r"---\n(.*?)\n---\n+(.*)", text, re.S)
    title = match and re.search(r'^title: "?(.*?)"?$', match[1], re.M)
    if not match or not title:
        return None
    return title[1], match[2]


def _plan_gh(ctx: Context, what: str, command: list[str]) -> str:
    """Runs a gh step of the plan; a failure or a Ctrl-C stops the plan, so
    nothing after it runs on a half-known state."""
    status, out, err = _attempt(ctx, command)
    if status:
        why = (err or out).strip().splitlines()
        raise _PlanStopped(f"{what} failed" + (f" ({why[-1]})" if why else ""))
    return out


def _plan_issue(
    ctx: Context, title: str, state: str, *, only: bool = True
) -> dict[str, object] | None:
    """The issue titled exactly `title`, in `state` (open or all); None when
    there is none. A failed lookup stops the plan, and with `only`, so do two
    issues of that title: it can't tell which is the plan."""
    out = _plan_gh(
        ctx,
        f"Looking for the issue {title!r}",
        [
            "gh", "issue", "list", "-R", REPO, "--state", state,
            "--search", f'"{title}" in:title', "--json", "number,title,url",
        ],
    )  # fmt: skip
    try:
        found = json.loads(out or "[]")
    except ValueError:
        found = None
    if not isinstance(found, list):
        raise _PlanStopped(
            f"Looking for the issue {title!r}: gh answered {out[:80]!r}, not JSON"
        )
    exact = [i for i in found if isinstance(i, dict) and i.get("title") == title]
    if only and len(exact) > 1:
        numbers = ", ".join(f"#{i.get('number')}" for i in exact)
        raise _TwoPlans(f"{len(exact)} issues are titled {title!r} ({numbers})")
    return exact[0] if exact else None


def _last_release(ctx: Context, rc: Candidate) -> str:
    """The newest final release before rc's, from GitHub's tags (a clone's
    can be stale); a placeholder if there is none."""
    out = _plan_gh(
        ctx,
        "Listing the release tags",
        ["gh", "api", "--paginate", f"repos/{REPO}/git/matching-refs/tags/v",
         "--jq", ".[].ref"],
    )  # fmt: skip
    target = checks.FINAL.fullmatch(rc.final)
    earlier = []
    for ref in out.split():
        match = checks.FINAL.fullmatch(ref.removeprefix("refs/tags/v"))
        if match and target and _numbers(match) < _numbers(target):
            earlier.append((_numbers(match), match[0]))
    return max(earlier)[1] if earlier else "the last release"


def _numbers(match: re.Match[str]) -> tuple[int, ...]:
    return tuple(int(n) for n in match.groups()[:3])


def _milestone(ctx: Context, rc: Candidate) -> str | None:
    """The open milestone of rc's release: titled X.Y.Z, or "X.Y.Z: ..."."""
    out = _plan_gh(
        ctx,
        "Listing the milestones",
        ["gh", "api", "--paginate", f"repos/{REPO}/milestones", "--jq", ".[].title"],
    )
    for title in out.splitlines():
        if title == rc.final or title.startswith(f"{rc.final}:"):
            return title
    return None


def _test_plan(ctx: Context, rc: Candidate, top: Path) -> tuple[str, str | None]:
    """Opens the candidate's test-plan issue from the template, or finds the
    one this checkout opened, or the open one on GitHub: the summary's lines,
    and the issue's URL (None when it isn't there). Runs after the push, so
    nothing here undoes the prepared candidate: a failure, a Ctrl-C included,
    stops this
    step, and its lines (stdout, with the rest of the summary) say what is
    left to do."""
    template = _plan_template(top)
    if template is None:
        return (
            f"No test-plan template at {PLAN_TEMPLATE.as_posix()}: open the plan's issue by "
            "hand (docs/release-candidate-testing.md).",
            None,
        )
    title_template, body_template = template
    title = _fill(title_template, {"version": rc.version, "final": rc.final})
    body = rc.folder / "test-plan.md"
    opened = rc.folder / "test-plan.url"  # the issue this checkout opened
    create = [
        "gh", "issue", "create", "-R", REPO, "--title", title,
        "--body-file", str(body), "--label", PLAN_LABEL,
    ]  # fmt: skip
    try:
        if opened.is_file() and (url := opened.read_text(encoding="utf-8").strip()):
            return f"The test plan, opened by an earlier run: {url}", url
        if found := _plan_issue(ctx, title, "open"):
            url = str(found.get("url") or "")
            return f"The test plan, already open: {url}", url or None
        previous_plan = ""
        if rc.number > 1:
            previous = f"{rc.final}rc{rc.number - 1}"
            before = _plan_issue(
                ctx, _fill(title_template, {"version": previous}), "all", only=False
            )
            if before:
                previous_plan = (
                    f"Follows {previous}'s plan, #{before.get('number')}: re-run "
                    "what the fix touches, plus section 1."
                )
        values = {
            "version": rc.version,
            "final": rc.final,
            "previous": _last_release(ctx, rc),
            "previous_plan": previous_plan,
        }
        body.parent.mkdir(parents=True, exist_ok=True)
        body.write_text(_fill(body_template, values), encoding="utf-8", newline="\n")
        milestone = _milestone(ctx, rc)
        if milestone:
            create += ["--milestone", milestone]
        out = _plan_gh(ctx, "Opening the test plan's issue", create)
        url = out.strip().splitlines()[-1] if out.strip() else ""
        if not url.startswith("https://"):
            raise _PlanStopped(f"Opening the test plan's issue gave {out[:80]!r}")
    except _TwoPlans as stopped:
        # guide searches closed issues too: --issue settles it, closing the
        # other one settles only this search.
        return (
            f"The test plan isn't settled: {stopped}. Close the ones that "
            "aren't the plan, then post the guide on it with: "
            f"{GUIDE_COMMAND.format(rc.version)} --issue N",
            None,
        )
    except (_PlanStopped, OSError, ValueError, KeyboardInterrupt) as stopped:
        why = "interrupted" if isinstance(stopped, KeyboardInterrupt) else stopped
        written = body.is_file()
        return (
            f"The test plan's issue isn't opened: {why}. "
            + (
                f"Open it with:\n  {_shown(create)}"
                if written
                else "Open it by hand (docs/release-candidate-testing.md)."
            ),
            None,
        )
    lines = [f"The test plan: {url}"]
    with contextlib.suppress(OSError):
        opened.write_text(url + "\n", encoding="utf-8", newline="\n")
    if not milestone:
        lines.append(f"  No open milestone {rc.final} was found: set it by hand.")
    if missing := _on_the_roadmap(ctx, url):
        lines.append(f"  {missing}")
    return "\n".join(lines), url


def _on_the_roadmap(ctx: Context, url: str) -> str:
    """Adds the issue to the roadmap project at Todo and sets its own status
    to Todo; what is left to do by hand, or ""."""
    todo = 'at Todo, and its own status to Todo (CLAUDE.md, "Tracking work")'
    try:
        out = _plan_gh(
            ctx,
            "Adding it to the roadmap project",
            ["gh", "project", "item-add", *PROJECT, "--url", url, "--format", "json"],
        )
        item = json.loads(out).get("id")
        if not item:
            raise _PlanStopped(f"Adding it to the roadmap project gave {out[:80]!r}")
    except (_PlanStopped, ValueError, AttributeError, KeyboardInterrupt) as why:
        return f"{_why(why)}: add it to the roadmap project {todo} by hand."
    try:
        _plan_gh(
            ctx,
            "Setting its project status",
            [
                "gh", "project", "item-edit", "--project-id", PROJECT_ID, "--id",
                item, "--field-id", STATUS_FIELD,
                "--single-select-option-id", PROJECT_TODO,
            ],
        )  # fmt: skip
    except (_PlanStopped, KeyboardInterrupt) as why:
        return f"{_why(why)}: it is on the roadmap project; set it {todo} by hand."
    try:
        node = _plan_gh(
            ctx,
            "Reading the issue",
            ["gh", "issue", "view", url, "--json", "id", "-q", ".id"],
        ).strip()
        _plan_gh(
            ctx,
            "Setting the issue's own status",
            [
                "gh", "api", "graphql", "-f", f"query={SET_STATUS}",
                "-f", f"i={node}", "-f", f"s={ISSUE_TODO}",
            ],
        )  # fmt: skip
    except (_PlanStopped, KeyboardInterrupt) as why:
        return f"{_why(why)}: it is on the roadmap at Todo; set its own status to Todo by hand."
    return ""


# --- the guide to the person's part (#566) -------------------------------------

GUIDE_COMMAND = "uv run --no-project scripts/release_candidate.py guide {} --post"


def _previous(ctx: Context, rc: Candidate) -> tuple[str | None, str | None]:
    """The last final release before rc's and its commit, fetched into this
    clone; (None, None) without one, and no commit when it can't be read."""
    last = _last_release(ctx, rc)
    if not checks.FINAL.fullmatch(last):
        return None, None
    try:
        commit = _remote_ref(ctx, f"refs/tags/v{last}")
        if commit:
            ctx.git("fetch", "--quiet", "--no-tags", REPO_URL, f"refs/tags/v{last}")
    except Refused:
        commit = None
    return last, commit


def _post_guide(ctx: Context, rc: Candidate, url: str, commit: str) -> str:
    """Posts the step-by-step guide to the person's part on the test plan,
    once: the summary's lines. Like the plan's issue, a failure (a Ctrl-C
    included) stops this step only, and says how to post it later."""
    command = GUIDE_COMMAND.format(rc.version)
    done = rc.folder / "guide.url"
    try:
        previous, previous_commit = _previous(ctx, rc)

        def run(args: list[str]) -> tuple[int, str, str]:
            return _attempt(ctx, args)

        variant, text, filled = guide.build(
            run,
            version=rc.version,
            commit=commit,
            previous=previous,
            previous_commit=previous_commit,
            plan_url=url,
            folder=rc.folder,
        )
        (rc.folder / "guide.md").write_text(text, encoding="utf-8", newline="\n")
        if done.is_file() and (earlier := done.read_text(encoding="utf-8").strip()):
            return f"The guide, posted by an earlier run: {earlier}"
        if guide.posted(run, url, rc.version):
            return f"The guide is on the test plan already: {url}"
        bodies = guide.comments(text, rc.version, guide.heading(variant))
        urls = guide.post(run, url, bodies, rc.folder)
    except (_PlanStopped, guide.GuideError, OSError, KeyboardInterrupt) as stopped:
        return f"The guide isn't posted: {_why(stopped)}. Post it with: {command}"
    with contextlib.suppress(OSError):
        done.write_text(urls[0] + "\n", encoding="utf-8", newline="\n")
    lines = [f"The guide ({variant}): {urls[0]}"]
    if guide.NOT_WRITTEN in filled["what_changed"]:
        lines.append(
            "  Its Part 4, the checks of what changed, isn't written: write it "
            f"in {rc.folder / guide.STUB}, then post the guide again with "
            f"{command}"
        )
    return "\n".join(lines)


def _plan_url(ctx: Context, rc: Candidate, top: Path, issue: int | None = None) -> str:
    """The candidate's test plan: the issue `issue` names, if it has the
    plan's title; the one this checkout opened; else the only one on GitHub
    with the template's title."""
    template = _plan_template(top)
    if template is None:
        raise Refused(f"No test-plan template at {PLAN_TEMPLATE.as_posix()}.")
    title = _fill(template[0], {"version": rc.version, "final": rc.final})
    if issue:
        status, out, err = ctx.run(
            ["gh", "issue", "view", str(issue), "-R", REPO, "--json", "title,url"],
            False,
        )
        if status:
            raise Refused(f"Reading issue {issue}: {(err or out).strip()[-200:]}")
        try:
            named = json.loads(out)
        except ValueError:
            named = None
        if not isinstance(named, dict):
            raise Refused(f"Reading issue {issue}: gh answered {out[:80]!r}, not JSON.")
        if named.get("title") != title:
            raise Refused(
                f"Issue {issue} is {named.get('title')!r}, not the test plan "
                f"{title!r}: nothing posted."
            )
        if not isinstance(url := named.get("url"), str) or not url:
            raise Refused(f"Reading issue {issue}: gh's answer has no url.")
        return url
    opened = rc.folder / "test-plan.url"
    if opened.is_file() and (url := opened.read_text(encoding="utf-8").strip()):
        return url
    try:
        found = _plan_issue(ctx, title, "all")
    except _TwoPlans as stopped:
        # guide searches closed issues too: closing one doesn't help here.
        raise Refused(f"{stopped}: name the plan with --issue N.") from None
    except _PlanStopped as stopped:
        raise Refused(f"{stopped}.") from None
    if not found or not found.get("url"):
        raise Refused(f"No issue titled {title!r}: prepare opens it.")
    return str(found["url"])


def guide_command(
    version: str,
    ctx: Context,
    top: Path,
    variant: str | None,
    post: bool,
    issue: int | None = None,
) -> int:
    """Renders the guide to .release/X.Y.ZrcN/guide.md, with the test
    OpenProject's numbers once `test --only client-check` has written them;
    with post, posts it on the test plan (again, if it is there already)."""
    rc = candidate(version, top)
    commit = _remote_ref(ctx, f"refs/tags/{rc.tag}")
    if commit:
        ctx.git("fetch", "--quiet", "--no-tags", REPO_URL, f"refs/tags/{rc.tag}")
    else:
        try:
            commit = json.loads(rc.state.read_text(encoding="utf-8")).get("commit")
        except OSError, ValueError, AttributeError:
            commit = None
        if not commit:
            raise Refused(
                f"Neither the tag {rc.tag} nor a prepared {rc.version} in this "
                "checkout: prepare it first."
            )
    url = _plan_url(ctx, rc, top, issue)
    seeded = None
    values_file = rc.folder / "client-check.json"
    if values_file.is_file():
        seeded = json.loads(values_file.read_text(encoding="utf-8"))
    try:
        previous, previous_commit = _previous(ctx, rc)
    except _PlanStopped as stopped:
        raise Refused(str(stopped)) from None

    def run(args: list[str]) -> tuple[int, str, str]:
        return ctx.run(args, False)

    try:
        chosen, text, _ = guide.build(
            run,
            version=rc.version,
            commit=commit,
            previous=previous,
            previous_commit=previous_commit,
            plan_url=url,
            folder=rc.folder,
            seeded=seeded,
            variant=variant,
        )
        path = rc.folder / "guide.md"
        path.write_text(text, encoding="utf-8", newline="\n")
        print(f"The guide ({chosen}): {path}")
        if post:
            shown = guide.public(seeded) if seeded else None
            if shown is not None and shown is not seeded:
                # The posted copy names no address on the network.
                _, text, _ = guide.build(
                    run,
                    version=rc.version,
                    commit=commit,
                    previous=previous,
                    previous_commit=previous_commit,
                    plan_url=url,
                    folder=rc.folder,
                    seeded=shown,
                    variant=chosen,
                )
            bodies = guide.comments(text, rc.version, guide.heading(chosen))
            guide.keep_part_4(run, url, rc.version, bodies)
            urls = guide.post(run, url, bodies, rc.folder)
            for posted in urls:
                print(f"Posted: {posted}")
            for line in guide.retire(run, url, rc.version, urls, rc.folder):
                print(line)
    except guide.GuideError as error:
        raise Refused(str(error)) from None
    return 0


def _why(stopped: BaseException) -> str:
    return "Interrupted" if isinstance(stopped, KeyboardInterrupt) else str(stopped)


# --- publish -----------------------------------------------------------------


@dataclass(frozen=True)
class Plan:
    commit: str
    base: str
    dry_run: str
    tag_made: bool  # the tag exists in this clone already, on the commit
    notes: str  # as shown and confirmed: the re-check compares them too


def check_publish(ctx: Context, rc: Candidate) -> Plan:
    """Every precondition of publishing; raises Refused for the first that
    fails. Changes nothing."""
    _require_clean(ctx)
    try:
        state = json.loads(rc.state.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise Refused(
            f"{rc.state} is missing: prepare {rc.version} in this checkout first."
        ) from None
    except json.JSONDecodeError as error:
        raise Refused(f"{rc.state} is not JSON: {error}") from None
    commit, base = state.get("commit"), state.get("base")
    if state.get("version") != rc.version or not commit or not base:
        raise Refused(f"{rc.state} is not the state of {rc.version}.")
    head = ctx.git("rev-parse", "HEAD")
    if head != commit:
        raise Refused(
            f"HEAD is {head[:12]}, not the prepared version commit {commit[:12]}: "
            f"git switch --detach {commit}"
        )
    if checks.single_parent("HEAD") != base:
        raise Refused(f"The prepared commit's parent is not its base {base[:12]}.")
    _require_version_commit(ctx, rc, base)
    notes = rc.notes.read_text(encoding="utf-8") if rc.notes.is_file() else ""
    if not notes.strip():
        raise Refused(f"The notes, {rc.notes}, are missing or empty.")
    if NO_CHANGE in notes or NOT_IN_CLONE in notes:
        raise Refused(
            f"The notes, {rc.notes}, still hold the draft's placeholder: edit it first."
        )
    status, out, _ = ctx.run(
        ["git", "rev-parse", "--verify", "--quiet", f"refs/tags/{rc.tag}^{{commit}}"],
        False,
    )
    tag_made = status == 0
    if tag_made and out.strip() != commit:
        raise Refused(
            f"This clone has a tag {rc.tag} on {out.strip()[:12]}, not on "
            f"{commit[:12]}: delete it (git tag -d {rc.tag})."
        )

    main = fetch_main(ctx)
    if not checks.is_ancestor(base, main):
        raise Refused(f"The base {base[:12]} is no longer a commit of main.")
    # The tag first: if an earlier publish pushed it, what remains of that
    # one matters, not whether a new candidate could be made.
    _require_unreleased(ctx, rc, commit)
    _require_nothing_releasable(ctx, base, main)
    dry_run = _require_dry_run_passed(ctx, rc, commit, base)
    return Plan(
        commit=commit, base=base, dry_run=dry_run, tag_made=tag_made, notes=notes
    )


def _steps(rc: Candidate, plan: Plan) -> list[list[str]]:
    """What publishing runs, in this order: nothing is public before the tag
    push, and the workflow publishes only a draft release."""
    return [
        # --no-sign: lightweight whatever tag.gpgSign says (a signed tag
        # wants a message, from an editor this script can't show).
        ["git", "tag", "--no-sign", rc.tag, plan.commit],
        [*PUSH, REPO_URL, f"refs/tags/{rc.tag}"],
        _release_command(rc, rc.published_notes),
        _workflow_command(rc),
    ]


def _after_failed_push(
    ctx: Context, rc: Candidate, commit: str, remaining: list[list[str]]
) -> str:
    """What to do once the tag push failed: it depends on where GitHub's tag
    is, if it has one (another checkout may have pushed it meanwhile)."""
    look = _shown(["git", "ls-remote", REPO_URL, f"refs/tags/{rc.tag}"])
    try:
        on = _remote_ref(ctx, f"refs/tags/{rc.tag}")
    except Refused:
        return (
            f"Couldn't read GitHub's tag. If {look} shows {commit}, run what "
            f"remains:\n{_listed(remaining)}\nIf it shows another commit, run "
            "nothing on it; if it shows nothing, nothing was published: fix the "
            "cause and run publish again."
        )
    if on == commit:
        return (
            f"GitHub has {rc.tag} on the prepared commit: the push went through. "
            f"Run what remains:\n{_listed(remaining)}"
        )
    if on:
        return (
            f"GitHub has {rc.tag} on {on[:12]}, not on the prepared commit "
            f"{commit[:12]}: create no release and start no workflow on it, and "
            "find out who pushed it. A tag can never be moved: the next "
            "candidate needs a new number."
        )
    return (
        "GitHub doesn't have the tag: nothing was published. Fix the cause, "
        "then run publish again."
    )


_AGAIN = (
    "Running publish again is safe: it checks what GitHub has and names what remains."
)


def _run_list(rc: Candidate) -> str:
    return f"gh run list --workflow {WORKFLOW} --branch {rc.tag} -R {REPO}"


def _check_then_run(rc: Candidate, stage: str, remaining: list[list[str]]) -> str:
    """What remains of publish after the tag push, from its "release" or
    "workflow" stage, when that stage's step may have happened: a Ctrl-C, or
    a non-zero exit that can come after GitHub took the request (a 502, a
    timeout). Running the step again unchecked could start a second run on
    the tag, which would publish it too."""
    if stage == "release":
        return (
            f"Check whether the release exists (gh release view {rc.tag} "
            f"-R {REPO}): if not, create it:\n{_listed(remaining[:1])}\n"
            f"Then start the workflow:\n{_listed(remaining[1:])}\n{_AGAIN}"
        )
    return (
        f"Check whether a run started ({_run_list(rc)}): if not, start it:\n"
        f"{_listed(remaining)}\n{_AGAIN}"
    )


def _interrupted(
    rc: Candidate, commit: str, stage: str, remaining: list[list[str]]
) -> str:
    """What to do after publish stopped at stage without a failure it caught
    (Ctrl-C, or an error of its own): the step it was in may have happened."""
    look = _shown(["git", "ls-remote", REPO_URL, f"refs/tags/{rc.tag}"])
    match stage:
        case "tag":
            return "Stopped before the tag push: nothing was published."
        case "push":
            return (
                f"Stopped while pushing the tag. If {look} shows {commit}, run "
                f"what remains:\n{_listed(remaining)}\nIf it shows nothing, "
                f"nothing was published. {_AGAIN}"
            )
        case "release":
            return (
                f"Stopped while creating the release; the tag {rc.tag} stays. "
                + _check_then_run(rc, stage, remaining)
            )
        case "workflow":
            return (
                "Stopped while starting the Release workflow; the tag and the "
                "draft release stay. " + _check_then_run(rc, stage, remaining)
            )
        case _:
            return (
                f"Stopped after everything was started. Find the run: {_run_list(rc)}"
            )


def publish(version: str, ctx: Context, top: Path) -> int:
    rc = candidate(version, top)
    if not ctx.interactive():
        raise Refused(
            "publish asks a maintainer to type the version: run it at a terminal."
        )
    plan = check_publish(ctx, rc)
    tag, push, release, workflow = _steps(rc, plan)
    print(
        "\n".join(
            [
                f"Publishing {rc.version} of {REPO} can't be undone: the tag can "
                "never be moved or deleted, and PyPI never takes the version again.",
                "",
                f"Commit:  {plan.commit} (main {plan.base[:12]} plus its version)",
                f"Dry run: {plan.dry_run} (passed)",
                "",
                "It will run:",
                *(
                    f"  {_shown(step)}"
                    for step in ([] if plan.tag_made else [tag])
                    + [push, release, workflow]
                ),
                "",
                f"With these notes, from {rc.notes} (the release reads a copy "
                f"made once you confirm, {rc.published_notes.name}):",
                "",
                *(f"  | {line}" for line in plan.notes.splitlines()),
                "",
            ]
        )
    )
    try:
        answer = ctx.ask(f"Type {rc.version} to publish it, anything else to stop: ")
    except EOFError, KeyboardInterrupt:
        print()
        answer = ""
    if answer.strip() != rc.version:
        print("Stopped: nothing was changed.")
        return 1

    # Right before the irreversible steps: everything again, as it is now.
    if check_publish(ctx, rc) != plan:
        raise Refused("Something changed while you were asked: run publish again.")
    rc.published_notes.write_text(plan.notes, encoding="utf-8", newline="\n")

    # From here on, whatever stops the script (a failure, Ctrl-C) names what
    # remains: the step it was in may have happened.
    stage, remaining = "tag", [release, workflow]
    try:
        if not plan.tag_made:
            ctx.git(*tag[1:])
        stage = "push"
        status, out, err = ctx.run(push, False)
        if status:
            if not plan.tag_made:
                ctx.run(["git", "tag", "--delete", rc.tag], False)
            raise Refused(
                f"Pushing the tag failed: {err.strip() or out.strip()}\n"
                + _after_failed_push(ctx, rc, plan.commit, remaining)
            )
        print(f"Pushed {rc.tag}.")
        known = {run.get("databaseId") for run in _safe_runs(ctx, rc.tag)}
        for name, step in (("release", release), ("workflow", workflow)):
            stage = name
            status, out, err = ctx.run(step, False)
            if status:
                # A non-zero exit doesn't prove GitHub refused the request.
                raise Refused(
                    f"{_shown(step[:3])} failed after the tag was pushed: "
                    f"{err.strip() or out.strip()}\nThe tag {rc.tag} stays, and "
                    "the step may have happened all the same. "
                    + _check_then_run(rc, name, remaining)
                )
            remaining = remaining[1:]
        stage = "done"
        url = _new_run(ctx, rc.tag, plan.commit, known)
        cleanup = _cleanup(ctx, rc, plan.commit)
    except Refused:
        raise
    except BaseException:
        print(
            f"release_candidate: {_interrupted(rc, plan.commit, stage, remaining)}",
            file=sys.stderr,
        )
        raise
    print(
        "\n".join(
            [
                f"Created the draft prerelease {rc.tag} and started the Release "
                "workflow on it.",
                f"The run: {url}"
                if url
                else "Find the run with: gh run list "
                f"--workflow {WORKFLOW} --branch {rc.tag} -R {REPO}",
                "If it refuses the candidate, delete its draft release and make "
                "the next number. Once it has published, test the candidate "
                '(CONTRIBUTING.md, "Release candidates", step 4).',
                cleanup,
                f"prepare's unit tests installed {rc.version} in this checkout's "
                f".venv: when you leave the version commit, run {_shown(RESYNC)}",
            ]
        )
    )
    return 0


def _cleanup(ctx: Context, rc: Candidate, commit: str) -> str:
    """The dry run's branch, once the candidate is published: to delete only
    while it holds the published commit, since another checkout may have
    prepared the same number there meanwhile. The lease makes git check that
    again when the command runs."""
    try:
        on = _remote_ref(ctx, f"refs/heads/{rc.branch}")
    except Refused:
        on = commit
        lead = f"Couldn't read {rc.branch} on GitHub. Clean it up"
    else:
        lead = "Clean up the dry run's branch"
    if not on:
        return f"The dry run's branch {rc.branch} is gone already."
    if on != commit:
        return (
            f"{rc.branch} on GitHub holds {on[:12]} now, another checkout's "
            "commit: leave that branch to it (this tag spends its number)."
        )
    lease = f"--force-with-lease=refs/heads/{rc.branch}:{commit}"
    return (
        f"{lead} (the push refuses once it holds another commit than "
        f"{commit[:12]}): " + _shown([*PUSH, lease, REPO_URL, "--delete", rc.branch])
    )


def _safe_runs(ctx: Context, ref: str) -> list[dict]:
    try:
        return _runs(ctx, ref)
    except Refused:
        return []


def main(argv: list[str] | None = None, ctx: Context | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    if argv[:1] == ["test"]:
        # The machine part of the candidate's test, in a script of its own:
        # it reads what was published and posts only a comment (#566).
        return _load("release_candidate_checks").main(argv[1:])
    # Redirected on Windows, the output is in the system's encoding: what that
    # can't hold (a commit's subject) must not stop a release half way.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (
        ("prepare", "make, push and dry run the version commit"),
        ("publish", "tag, release and publish the prepared commit (maintainers)"),
        ("guide", "render the guide to the person's part (and post it)"),
    ):
        commands.add_parser(name, help=text).add_argument(
            "version", help="the release candidate, X.Y.ZrcN"
        )
    commands.add_parser(
        "test", help="the machine part of the candidate's test (see test --help)"
    )
    guide_options = commands.choices["guide"]
    guide_options.add_argument("--variant", choices=guide.VARIANTS)
    guide_options.add_argument(
        "--post", action="store_true", help="post it on the test plan"
    )
    guide_options.add_argument(
        "--issue",
        type=int,
        help="the test plan's issue number, when its title is found twice",
    )
    args = parser.parse_args(argv)
    ctx = ctx or Context()
    try:
        top = Path(ctx.git("rev-parse", "--show-toplevel"))
        os.chdir(top)  # release_checks runs git in the current directory
        if args.command == "guide":
            if args.issue is not None and args.issue < 1:
                raise Refused(f"--issue {args.issue} is no issue number.")
            return guide_command(
                args.version, ctx, top, args.variant, args.post, args.issue
            )
        action = prepare if args.command == "prepare" else publish
        return action(args.version, ctx, top)
    except (Refused, checks.Refused, guide.GuideError) as refused:
        print(f"release_candidate: {refused}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("release_candidate: interrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
