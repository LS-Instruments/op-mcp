"""The commit messages a pull request adds, against the project's rules (#551).

release-please builds the changelog and the next version from the commit
messages (CONTRIBUTING.md, "Releasing"): a wrong type silently changes or
skips a release. CI checks each commit a pull request adds, merge commits
aside:

- the subject is a Conventional Commit, ``<type>(<scope>)!: <summary>``, with
  a type of the changelog sections in release-please-config.json, and a
  blank line before the body;
- a breaking-change mark is well formed, so that release-please sees it:
  ``!`` right before the colon, or a ``BREAKING CHANGE: <description>`` (or
  ``BREAKING-CHANGE:``) footer, the forms scripts/schema_compat.py reads. A
  near miss fails: ``BREAKING CHANGES:``, ``Breaking change:``, ``BREAKING
  CHANGE`` without its colon or its description, ``feat!(scope):``;
- no GitHub closing keyword with an issue (``Closes #12``, ``fixes
  owner/repo#12``): it belongs in the pull request's description (CLAUDE.md,
  "Tracking work"), since release-please copies a commit's into the release
  pull request;
- ``Revert "..."``, git's own subject for a revert, is written ``revert:``.

Whether a change *is* breaking can't be checked here: that judgement stays
with the review. Standard library only.

    uv run python scripts/commit_messages.py [--base REF] [--head REF]
        Checks the commits in REF..HEAD. The base defaults to main of the
        LS-Instruments/op-mcp remote (otherwise origin/main), as for
        schema_compat.py; CI passes the pull request's base. Exit status 1,
        with each problem, if a commit breaks a rule.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
from collections.abc import Collection, Sequence
from pathlib import Path
from types import ModuleType
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CONFIG = ROOT / "release-please-config.json"


def _load(name: str) -> ModuleType:
    """A script beside this one: the same commit's."""
    path = HERE / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"_commit_messages_{name}", path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"commit_messages: {path} is missing.")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up
    spec.loader.exec_module(module)
    return module


# The breaking-change marks, as schema_compat reads them.
_schema_compat = _load("schema_compat")
MARKED_SUBJECT: re.Pattern[str] = _schema_compat.MARKED_SUBJECT
MARKED_FOOTER: re.Pattern[str] = _schema_compat.MARKED_FOOTER

SUBJECT = re.compile(
    r"^(?P<type>[a-z]+)(?:\((?P<scope>[^()\r\n]+)\))?(?P<mark>!)?: (?P<summary>\S.*)$"
)
# Lines that try to be a breaking-change footer: the words in capitals, or in
# any case before a colon. Prose ("a breaking change.") isn't one.
_FOOTER_ATTEMPT = (
    re.compile(r"^\s*BREAKING[\s_-]*CHANGES?\b"),
    re.compile(r"^\s*breaking[\s_-]*changes?\s*:", re.IGNORECASE),
)
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
# GitHub's closing keywords before an issue reference.
CLOSING = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b:?[ \t]+(?:[\w.-]+/[\w.-]+)?#\d+",
    re.IGNORECASE,
)


def commit_types(config: Path = CONFIG) -> list[str]:
    """The commit types release-please knows: its changelog sections'."""
    sections = json.loads(config.read_text(encoding="utf-8"))["changelog-sections"]
    return [section["type"] for section in sections]


def problems(message: str, types: Collection[str]) -> list[str]:
    """What breaks the rules in one commit message; empty when nothing does."""
    found = []
    if message.startswith("\n"):
        found.append("the message starts with a blank line: the subject comes first")
    subject, _, rest = message.strip("\n").partition("\n")
    if CONTROL.search(subject):
        found.append(
            "the subject has a control character (a tab, a carriage return...), "
            "which release-please would copy into the changelog"
        )
    if subject.startswith('Revert "'):
        found.append('a revert is written "revert: <what is reverted>"')
    elif (match := SUBJECT.match(subject)) is None:
        if "!" in subject.partition(":")[0] and not MARKED_SUBJECT.match(subject):
            found.append('the breaking mark goes right before the colon: "feat!:"')
        found.append(
            'the subject is not "<type>(<scope>): <summary>" (Conventional Commits)'
        )
    elif match["type"] not in types:
        found.append(
            f'type "{match["type"]}" is not one of {", ".join(types)} '
            "(release-please-config.json)"
        )
    if rest and rest.splitlines()[0].strip():
        found.append("a blank line separates the subject from the body")
    for line in rest.splitlines():
        if any(attempt.match(line) for attempt in _FOOTER_ATTEMPT) and not (
            MARKED_FOOTER.match(line) and line.partition(":")[2].strip()
        ):
            found.append(
                f'"{line.strip()}" is not a breaking-change footer release-please '
                'reads: write "BREAKING CHANGE: <what breaks>"'
            )
    for closing in CLOSING.finditer(message):
        found.append(
            f'"{closing[0]}" closes an issue from a commit: put it in the pull '
            "request's description instead"
        )
    return found


SHA = re.compile(r"[0-9a-f]{40}")


class Commit(NamedTuple):
    sha: str  # always 40 hex digits
    message: str
    utf8: bool  # False: the message isn't valid UTF-8 (undecodable bytes replaced)


def _git(repo: Path | None, *args: str) -> bytes:
    return subprocess.run(
        ["git", *args], cwd=repo or ROOT, capture_output=True, check=True
    ).stdout


def commits(base: str, head: str, repo: Path | None = None) -> list[Commit]:
    """Each commit in base..head, merge commits aside, newest first.

    The SHAs come from rev-list, and each message from a git call of its own:
    a message can hold any byte, git's separators included, so no output
    that mixes SHAs and messages is split.
    """
    found = []
    for sha in _git(repo, "rev-list", "--no-merges", f"{base}..{head}").split():
        if not SHA.fullmatch(text := sha.decode("ascii", errors="replace")):
            raise SystemExit(f"commit_messages: git rev-list gave {text!r}")
        raw = _git(repo, "show", "-s", "--format=%B", text)
        try:
            found.append(Commit(text, raw.decode("utf-8"), utf8=True))
        except UnicodeDecodeError:
            found.append(Commit(text, raw.decode("utf-8", errors="replace"), False))
    return found


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", help="where the branch starts (default: main)")
    parser.add_argument("--head", default="HEAD", help="its last commit")
    args = parser.parse_args(argv)
    main_ref = _schema_compat.default_base(_schema_compat.Git(ROOT))
    base = args.base or main_ref
    types = commit_types()
    failed = 0
    checked = commits(base, args.head)
    # Every line printed starts with text of ours, a validated SHA or "  - ":
    # in CI, a line of a commit message at the start of one could be read as
    # a workflow command (::). splitlines() splits on every line break.
    for sha, message, utf8 in checked:
        found = problems(message, types)
        if not utf8:
            found.insert(0, "the message is not valid UTF-8")
        if found:
            failed += 1
            print(f"{sha[:12]} {(message.strip().splitlines() or [''])[0]}")
            for problem in found:
                print(f"  - {problem}")
    if failed:
        print(
            f"\n{failed} of {len(checked)} commits break the commit message rules "
            '(CONTRIBUTING.md, "Workflow" 3). Reword them, if nobody else has '
            f"pulled the branch: `git rebase -i --rebase-merges {main_ref}` (the "
            "LS-Instruments/op-mcp remote's main, which keeps your merges of "
            "it), mark each one `reword`, then `git push --force-with-lease`. "
            'If others have pulled it, ask a maintainer first ("Workflow" 5).'
        )
        return 1
    print(f"Passed: {len(checked)} commits.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
