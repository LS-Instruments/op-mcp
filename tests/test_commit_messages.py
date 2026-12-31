"""The commit-message check CI runs on pull requests (scripts/commit_messages.py, #551).

Network-free; the last tests make commits in a throwaway repository.
"""

import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

_spec = importlib.util.spec_from_file_location(
    "commit_messages", ROOT / "scripts" / "commit_messages.py"
)
assert _spec and _spec.loader
commit_messages = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = commit_messages
_spec.loader.exec_module(commit_messages)

TYPES = commit_messages.commit_types()


def _problems(message: str) -> list[str]:
    return commit_messages.problems(message, TYPES)


def test_the_types_are_release_pleases_and_contributings():
    """CONTRIBUTING.md, "Workflow" 3, lists the types release-please knows."""
    text = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    listed = re.search(r"Types used here:(.*?)\. The type decides", text, re.S)
    assert listed, "CONTRIBUTING.md no longer lists the commit types"
    assert sorted(re.findall(r"`(\w+)`", listed[1])) == sorted(TYPES)


@pytest.mark.parametrize(
    "message",
    [
        "feat(versions): add create_version",
        "fix: say which project",
        "feat!: rename list_tasks",
        "feat(work-packages)!: drop the old filter",
        "build(deps): bump aiohttp from 3.13.2 to 3.13.3",
        "chore: release 2.1.0",
        "revert: feat(versions): add create_version\n\nThis reverts commit abc.",
        "fix(x): y\n\nWhy, in a body.\n\nCo-Authored-By: A <a@example.invalid>",
        "feat(x): y\n\nBody.\n\nBREAKING CHANGE: list_tasks is now list_work_packages",
        "feat(x): y\n\nBREAKING-CHANGE: the error reads otherwise",
        # Prose about breaking changes, and issues mentioned without closing.
        "fix(x): y\n\nThis is not a\nbreaking change. See #12; it fixes the\nbug.",
        "docs: the fix for #12 is in #13",
        "test(x): y\n\nThe closing of #12 waits for #13 (refs #14).",
    ],
)
def test_a_well_formed_message_passes(message):
    assert _problems(message) == []


@pytest.mark.parametrize(
    "message,problem",
    [
        ("Add a tool", "not "),
        ("feat add a tool", "not "),
        ("feat: ", "not "),
        ("feat(): add a tool", "not "),
        ("Feat: add a tool", "not "),
        ("feat:add a tool", "not "),
        ("fixup! feat: add a tool", "not "),
        ("wip(148): review fixes", 'type "wip"'),
        ("feature: add a tool", 'type "feature"'),
        ("feat!(x): add a tool", "right before the colon"),
        ('Revert "feat: add a tool"', '"revert: '),
        ("feat: add a tool\nmore subject", "blank line"),
        ("feat(x): y\n\nBREAKING CHANGES: plural", "BREAKING CHANGES: plural"),
        ("feat(x): y\n\nBreaking change: in lowercase", "Breaking change: in"),
        ("feat(x): y\n\nBREAKING CHANGE without colon", "without colon"),
        ("feat(x): y\n\nBREAKING CHANGE:", '"BREAKING CHANGE:" is not'),
        ("feat(x): y\n\nBREAKING_CHANGE: underscore", "underscore"),
        ("feat(x): y\n\nCloses #12", '"Closes #12"'),
        ("fix(x): y\n\nfixes #12", '"fixes #12"'),
        ("fix(x): y\n\nResolved: #12", '"Resolved: #12"'),
        ("fix(x): y\n\nThis closes LS-Instruments/op-mcp#12.", "op-mcp#12"),
        ("fix: close #12", '"close #12"'),
    ],
)
def test_a_message_breaking_a_rule_says_which(message, problem):
    found = _problems(message)
    assert found, message
    assert any(problem in p for p in found), found


def test_every_problem_of_a_message_is_reported():
    found = _problems('Revert "x"\nmore\n\nBREAKING CHANGES: y\n\nCloses #1')
    assert len(found) == 4, found


def test_the_breaking_marks_are_schema_compats():
    """The check accepts the marks the output-schema check counts, no other."""
    schema_compat = sys.modules["_commit_messages_schema_compat"]
    assert commit_messages.MARKED_SUBJECT is schema_compat.MARKED_SUBJECT
    assert commit_messages.MARKED_FOOTER is schema_compat.MARKED_FOOTER
    for message in ("feat!: x", "feat(a)!: x", "fix: x\n\nBREAKING CHANGE: y"):
        assert schema_compat.is_marked(message) and _problems(message) == []


# --- the whole check in a throwaway repository --------------------------------


def _git(repo: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    done = subprocess.run(
        ["git", "-c", "commit.gpgsign=false", *args],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=True,
        encoding="utf-8",
    )
    return done.stdout.strip()


@pytest.fixture
def repo(tmp_path):
    """main with one commit, and a branch with a commit, main merged into it,
    and a bad commit: "Merge branch 'main'" breaks the rules but is skipped."""
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "feat: start")
    _git(tmp_path, "checkout", "-q", "-b", "topic")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "fix(x): good")
    _git(tmp_path, "checkout", "-q", "main")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "Not conventional on main")
    _git(tmp_path, "checkout", "-q", "topic")
    _git(tmp_path, "merge", "-q", "--no-ff", "--no-edit", "main")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "fix(x): y\n\nCloses #1")
    return tmp_path


def test_only_the_branchs_own_commits_are_read(repo):
    found = commit_messages.commits("main", "topic", repo)
    assert [commit.message.splitlines()[0] for commit in found] == [
        "fix(x): y",
        "fix(x): good",
    ]
    assert all(len(commit.sha) == 40 and commit.utf8 for commit in found)


def test_the_check_fails_on_a_bad_commit_and_names_it(repo, monkeypatch, capsys):
    monkeypatch.setattr(commit_messages, "ROOT", repo)
    assert commit_messages.main(["--base", "main", "--head", "topic"]) == 1
    out = capsys.readouterr().out
    assert '"Closes #1" closes an issue' in out
    assert "1 of 2 commits" in out
    assert commit_messages.main(["--base", "main", "--head", "topic~1"]) == 0


def test_no_line_of_a_message_starts_a_line_of_output(repo, monkeypatch, capsys):
    """In CI, a line starting with "::" is a workflow command."""
    _git(repo, "commit", "-q", "--allow-empty", "-m", "::add-mask::x\n\n::warning::y")
    monkeypatch.setattr(commit_messages, "ROOT", repo)
    assert commit_messages.main(["--base", "main", "--head", "topic"]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert any("::add-mask::x" in line for line in lines)
    assert not any(line.lstrip().startswith("::") for line in lines)


def _commit_raw(repo: Path, message: bytes, encoding: str = "UTF-8") -> None:
    """A commit whose message is exactly these bytes, in this declared encoding."""
    path = repo.parent / "message"
    path.write_bytes(message)
    _git(
        repo,
        *("-c", f"i18n.commitEncoding={encoding}"),
        *("commit", "-q", "--allow-empty", "--cleanup=verbatim", "-F", str(path)),
    )


@pytest.mark.parametrize(
    "body",
    [
        b"\x1e::error::boom",
        b"\x1f::warning::boom\x1e",
        b"::error::boom\n\x1e\x1f::add-mask::x",
    ],
    ids=["record-separator", "unit-separator", "both"],
)
def test_a_message_cant_forge_a_commit_or_a_workflow_command(
    repo, monkeypatch, capsys, body
):
    """git's own separators in a message neither split it into a second
    "commit" nor put its text at the start of an output line."""
    _commit_raw(repo, b"feat: y\n\n" + body + b"\n\nCloses #2\n")
    found = commit_messages.commits("main", "topic", repo)
    assert len(found) == 3
    assert all(re.fullmatch(r"[0-9a-f]{40}", commit.sha) for commit in found)
    assert found[0].message.startswith("feat: y\n\n")
    monkeypatch.setattr(commit_messages, "ROOT", repo)
    assert commit_messages.main(["--base", "main", "--head", "topic"]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert '  - "Closes #2" closes an issue' in "\n".join(lines)  # still checked
    assert "2 of 3 commits" in "\n".join(lines)
    assert not any(line.lstrip().startswith("::") for line in lines)


def test_a_message_that_isnt_utf8_is_a_problem_not_a_crash(repo, monkeypatch, capsys):
    # An encoding git can't convert from: git log passes the bytes on as they are.
    _commit_raw(repo, b"fix(x): caf\xe9 au lait\n", encoding="x-unknown")
    found = commit_messages.commits("main", "topic", repo)
    assert found[0].utf8 is False
    monkeypatch.setattr(commit_messages, "ROOT", repo)
    assert commit_messages.main(["--base", "main", "--head", "topic"]) == 1
    out = capsys.readouterr().out
    assert "not valid UTF-8" in out
    assert "2 of 3 commits" in out


def test_the_hint_says_how_to_reword(repo, monkeypatch, capsys):
    monkeypatch.setattr(commit_messages, "ROOT", repo)
    commit_messages.main(["--base", "main", "--head", "topic"])
    out = capsys.readouterr().out
    # Keeps the merges of main the workflow asks for, onto main as it is now.
    assert "git rebase -i --rebase-merges origin/main" in out  # no remote here
    assert "git push --force-with-lease" in out
    assert "if nobody else has pulled the branch" in out


@pytest.mark.parametrize(
    "message",
    ["feat: ok\r::error::cr-subject\r\n\r\nbody\n", "fix: a\ttab", "fix: bell\x07"],
    ids=["carriage-return", "tab", "bell"],
)
def test_a_control_character_in_the_subject_is_a_problem(message):
    assert any("control character" in p for p in _problems(message))


def test_a_message_starting_with_a_blank_line_is_a_problem():
    assert any("starts with a blank line" in p for p in _problems("\nfeat: x\n"))


def test_git_keeps_both_and_the_check_reports_them(repo, monkeypatch, capsys):
    """git commit --cleanup=verbatim keeps a carriage return in the subject
    and blank lines before it; the check reads the message as git keeps it."""
    _commit_raw(repo, b"feat: ok\r::error::cr-subject\r\n\r\nbody\n")
    _commit_raw(repo, b"\n\nfeat: late subject\n")
    monkeypatch.setattr(commit_messages, "ROOT", repo)
    assert commit_messages.main(["--base", "main", "--head", "topic"]) == 1
    out = capsys.readouterr().out
    assert "control character" in out
    assert "starts with a blank line" in out
    assert "3 of 4 commits" in out  # the fixture's "fix(x): good" passes
    assert " feat: late subject\n" in out  # named by its subject
    assert not any(line.lstrip().startswith("::") for line in out.splitlines())
