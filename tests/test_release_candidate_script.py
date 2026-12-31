"""scripts/release_candidate.py: prepare and publish a release candidate (#457).

Each test works in a scratch git repository holding the release setup, with a
bare repository standing in for GitHub: the script's pushes and fetches name
the repository's URL, and the fake runner below sends them to the bare one
instead. gh is faked too (tags, releases, runs), and so is the unit-test run
prepare starts. No network. CONTRIBUTING.md, "Release candidates", has the
manual steps the script carries out.
"""

import importlib.util
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
import release_setup
from release_setup import BASE

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str):
    spec = importlib.util.spec_from_file_location(
        f"_test_{name}", ROOT / "scripts" / f"{name}.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


script = _load("release_candidate")
set_version = _load("set_version")

REPO = "LS-Instruments/op-mcp"
URL = "https://github.com/LS-Instruments/op-mcp.git"
RC = "2.0.0rc1"
TAG = f"v{RC}"
NOT_FOUND = (1, "", "gh: Not Found (HTTP 404)\n")

SETUP = [
    *set_version.FILES,
    ".release-please-manifest.json",
    "release-please-config.json",
    set_version.RELEASE_WORKFLOW,
    ".python-version",
    "bundle/manifest.json",
    "scripts/set_version.py",
    "scripts/plugin_constraints.py",
]


def _git(repo: Path, *args: str) -> str:
    run = subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8"
    )
    # git's own message in the report: a CalledProcessError shows only the
    # exit status (#584: a `git commit` that exited 128 once, under load).
    assert run.returncode == 0, f"git {' '.join(args)}: {run.returncode}\n{run.stderr}"
    return run.stdout.strip()


def _copy(root: Path) -> None:
    release_setup.copy(root, SETUP, set_version)


class Fake:
    """The runner: gh and uv faked, git run for real with the repository's
    URL replaced by the bare repository; every command logged."""

    def __init__(self, remote: Path):
        self.remote = remote
        self.log: list[list[str]] = []
        self.tags: set[str] = set()  # tags GitHub has besides the remote's
        self.releases: dict[str, bool] = {}  # tag -> draft
        self.runs: list[dict] = []
        self.tests_status = 0
        self.sync_status = 0  # uv sync (#530)
        self.dispatched = ("completed", "success")  # what a new run becomes
        # "tag push", "release create", "workflow run", "rc push", "restore",
        # "run list", "tag lookup" (git ls-remote of a tag), "rc list" (gh's
        # list of the final's candidate tags), "final lookup" (gh's lookup of
        # the final's tag), and "rc release lookup" (gh's list of a
        # candidate's releases).
        self.fail: set[str] = set()
        # "release create", "workflow run": the step takes effect on GitHub,
        # then gh exits non-zero all the same (a 502 after the request).
        self.fail_after: set[str] = set()
        # The same steps, and prepare's "set_version", "tests", "commit" and
        # "rc push": Ctrl-C during them; "after <step>": once it has run.
        self.interrupt: set[str] = set()
        # What someone does in the checkout as a step starts: "set_version",
        # "tests", "restore", "rc lookup" (git ls-remote of the rc/ branch).
        self.meanwhile: dict[str, Callable[[], None]] = {}
        self.before_tag_push = lambda: None  # what happens on GitHub meanwhile
        self.release_notes: dict[str, str] = {}  # tag -> the text gh read
        # The test plan's issue (#515): GitHub's issues, milestones and the
        # roadmap project. self.fail also takes "issue create", "issue list",
        # "milestones", "item-add" and "item-edit"; self.interrupt "issue
        # create", "issue list" and "milestones".
        self.issues: list[dict] = []
        self.milestones = ["2.0.0: platform", "2.1.0: API expansion I"]
        self.project: dict[str, str] = {}  # issue URL -> its status option
        self.issue_status: dict[str, str] = {}  # node id -> its own status
        # The guide to the person's part (#566): issue URL -> comment bodies.
        # self.fail and self.interrupt also take "issue comment"; self.fail
        # "issue view" (reading the comments).
        self.comments: dict[str, list[str]] = {}

    def remote_has(self, ref: str) -> str | None:
        done = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
            cwd=self.remote,
            capture_output=True,
            text=True,
            check=False,
            encoding="utf-8",
        )
        return done.stdout.strip() if done.returncode == 0 else None

    def __call__(self, args: list[str], live: bool) -> tuple[int, str, str]:
        self.log.append(list(args))
        if args[:2] == ["uv", "sync"]:
            if "sync" in self.interrupt:
                raise KeyboardInterrupt
            return (
                self.sync_status,
                "",
                "" if self.sync_status == 0 else "error: no network",
            )
        if args[0] == "uv":
            self.meanwhile.get("tests", lambda: None)()
            if "tests" in self.interrupt:
                raise KeyboardInterrupt
            return self.tests_status, "", ""
        if args[0] == "gh":
            return self.gh(args[1:])
        tag_push = args[:2] == ["git", "push"] and any("refs/tags/" in a for a in args)
        if tag_push:
            self.before_tag_push()
            if "tag push" in self.interrupt:
                raise KeyboardInterrupt
            if "tag push" in self.fail:
                return 1, "", "rejected"
        if self._local_step(args) == "rc push" and "rc push" in self.fail:
            return 1, "", "fatal: Could not resolve host: github.com"
        if args[:2] == ["git", "restore"] and "restore" in self.fail:
            return 1, "", "fatal: Unable to create '.git/index.lock'"
        if (
            args[:2] == ["git", "ls-remote"]
            and any(a.startswith("refs/tags/") for a in args)
            and "tag lookup" in self.fail
        ):
            return 128, "", "fatal: unable to access: Could not resolve host"
        step = self._local_step(args)
        if step:
            self.meanwhile.get(step, lambda: None)()
        if step in self.interrupt:
            raise KeyboardInterrupt
        real = [str(self.remote) if arg == URL else arg for arg in args]
        done = subprocess.run(
            real, capture_output=True, text=True, check=False, encoding="utf-8"
        )
        if step and f"after {step}" in self.interrupt:
            raise KeyboardInterrupt
        return done.returncode, done.stdout, done.stderr

    def _planning(self, args: list[str]) -> tuple[int, str, str]:
        if args[:2] == ["issue", "list"]:
            if "issue list" in self.interrupt:
                raise KeyboardInterrupt
            if "issue list" in self.fail:
                return 1, "", "HTTP 502"
            if "issue list garbage" in self.fail:
                return 0, "<!DOCTYPE html><title>Unicorn!</title>", ""
            state = args[args.index("--state") + 1]
            words = args[args.index("--search") + 1].split('"')[1]
            found = [
                {k: i[k] for k in ("number", "title", "url")}
                for i in self.issues
                if words in i["title"] and (state == "all" or i["state"] == state)
            ]
            return 0, json.dumps(found), ""
        if args[:2] == ["issue", "create"]:
            if "issue create" in self.interrupt:
                raise KeyboardInterrupt
            if "issue create" in self.fail:
                return 1, "", "HTTP 502"
            number = 900 + len(self.issues)
            url = f"https://github.com/{REPO}/issues/{number}"
            body = Path(args[args.index("--body-file") + 1]).read_text(encoding="utf-8")
            milestone = (
                args[args.index("--milestone") + 1] if "--milestone" in args else None
            )
            self.issues.append(
                {
                    "number": number,
                    "title": args[args.index("--title") + 1],
                    "url": url,
                    "state": "open",
                    "body": body,
                    "milestone": milestone,
                    "label": args[args.index("--label") + 1],
                }
            )
            return 0, f"Creating issue\n{url}\n", ""
        if args[:2] == ["issue", "view"] and args[-1] == "comments":
            if "issue view" in self.fail:
                return 1, "", "HTTP 502"
            found = [
                {
                    "body": body,
                    "url": f"{args[2]}#issuecomment-{number}",
                    "viewerDidAuthor": True,
                }
                for number, body in enumerate(self.comments.get(args[2], []), 1)
            ]
            return 0, json.dumps({"comments": found}), ""
        if args[:2] == ["issue", "view"] and args[2] == "992":
            return 0, "<!DOCTYPE html><title>Unicorn!</title>", ""
        if args[:2] == ["issue", "view"] and args[2] == "993":
            title = f"test: release-candidate test plan for {RC}"
            return 0, json.dumps({"title": title}), ""
        if args[:2] == ["issue", "view"] and "title,url" in args:
            for issue in self.issues:
                if str(issue["number"]) == args[2]:
                    return 0, json.dumps({k: issue[k] for k in ("title", "url")}), ""
            return 1, "", f"GraphQL: Could not resolve to an issue ({args[2]})"
        if args[:2] == ["issue", "view"]:
            return 0, f"node-{args[2].rsplit('/', 1)[-1]}\n", ""
        if args[:2] == ["issue", "comment"]:
            if "issue comment" in self.interrupt:
                raise KeyboardInterrupt
            if "issue comment" in self.fail:
                return 1, "", "HTTP 502"
            body = Path(args[args.index("--body-file") + 1]).read_text(encoding="utf-8")
            self.comments.setdefault(args[2], []).append(body)
            return 0, f"{args[2]}#issuecomment-{len(self.comments[args[2]])}\n", ""
        if args[0] == "api" and f"repos/{REPO}/milestones" in args:
            if "milestones" in self.interrupt:
                raise KeyboardInterrupt
            if "milestones" in self.fail:
                return 1, "", "HTTP 502"
            return 0, "".join(f"{m}\n" for m in self.milestones), ""
        if args[0] == "project" and args[1] in self.fail:
            return 1, "", "error: your token lacks the project scope"
        if args[:2] == ["project", "item-add"]:
            url = args[args.index("--url") + 1]
            self.project[url] = ""
            return 0, json.dumps({"id": f"item:{url}"}), ""
        if args[:2] == ["project", "item-edit"]:
            url = args[args.index("--id") + 1].removeprefix("item:")
            self.project[url] = args[args.index("--single-select-option-id") + 1]
            return 0, "", ""
        if args[:2] == ["api", "graphql"]:
            fields = dict(
                a.split("=", 1) for a in args if "=" in a and a[:2] in ("i=", "s=")
            )
            self.issue_status[fields["i"]] = fields["s"]
            return 0, "{}", ""
        raise AssertionError(f"unexpected gh call {args}")

    @staticmethod
    def _local_step(args: list[str]) -> str | None:
        if args[0] == sys.executable:
            return "set_version"
        if args[:2] == ["git", "commit"]:
            return "commit"
        if args[:2] == ["git", "restore"]:
            return "restore"
        if args[:2] == ["git", "push"] and any("refs/heads/rc/" in a for a in args):
            return "rc push"
        if args[:2] == ["git", "ls-remote"] and any(
            a.startswith("refs/heads/rc/") for a in args
        ):
            return "rc lookup"
        return None

    def gh(self, args: list[str]) -> tuple[int, str, str]:
        if args[:3] == ["api", "-X", "PATCH"]:  # a comment edited (retire)
            found = next(a for a in args if "/issues/comments/" in a)
            (bodies,) = self.comments.values()  # one plan in these tests
            file = args[-1].removeprefix("body=@")
            bodies[int(found.rsplit("/", 1)[1]) - 1] = Path(file).read_text(
                encoding="utf-8"
            )
            return 0, "", ""
        prefix = f"repos/{REPO}/git/matching-refs/tags/"
        if args[0] == "api" and (wanted := [a for a in args if a.startswith(prefix)]):
            if "rc list" in self.fail:
                return 1, "", "HTTP 502"
            start = f"refs/tags/{wanted[0].removeprefix(prefix)}"
            remote = _git(self.remote, "for-each-ref", "--format=%(refname)")
            refs = {f"refs/tags/{tag}" for tag in self.tags} | set(remote.split())
            return 0, "".join(f"{r}\n" for r in sorted(refs) if r.startswith(start)), ""
        if args[0] == "api" and (
            match := re.fullmatch(rf"repos/{REPO}/git/ref/tags/(.+)", args[1])
        ):
            tag = match[1]
            if "final lookup" in self.fail and "rc" not in tag:
                return 1, "", "gh: Server Error (HTTP 502)\n"
            found = tag in self.tags or self.remote_has(f"refs/tags/{tag}")
            return (0, "", "") if found else NOT_FOUND
        if args[0] == "api" and args[1] == f"repos/{REPO}/releases":
            (tag,) = re.findall(r'tag_name == "([^"]+)"', args[args.index("--jq") + 1])
            if "rc release lookup" in self.fail and "rc" in tag:
                return 1, "", "HTTP 502"
            if tag not in self.releases:
                return 0, "", ""
            return 0, ("draft\n" if self.releases[tag] else "published\n"), ""
        if (
            args[0] in ("issue", "project")
            or args[:2] == ["api", "graphql"]
            or (args[0] == "api" and f"repos/{REPO}/milestones" in args)
        ):
            return self._planning(args)
        if args[:2] == ["run", "list"]:
            if "run list" in self.fail:
                return 1, "", "HTTP 502"
            branch = args[args.index("--branch") + 1]
            runs = [run for run in self.runs if run["headBranch"] == branch]
            return 0, json.dumps(runs), ""
        if args[:2] == ["workflow", "run"]:
            if "workflow run" in self.interrupt:
                raise KeyboardInterrupt
            if "workflow run" in self.fail:
                return 1, "", "HTTP 500"
            ref = args[args.index("--ref") + 1]
            sha = self.remote_has(f"refs/heads/{ref}") or self.remote_has(
                f"refs/tags/{ref}"
            )
            assert sha, f"no {ref} on the remote"
            number = len(self.runs) + 1
            status, conclusion = self.dispatched
            self.runs.append(
                {
                    "databaseId": number,
                    "headBranch": ref,
                    "headSha": sha,
                    "status": status,
                    "conclusion": conclusion,
                    "url": f"https://github.com/{REPO}/actions/runs/{number}",
                }
            )
            if "workflow run" in self.fail_after:
                return 1, "", "HTTP 502: Bad Gateway"
            return 0, "", ""
        if args[:2] == ["release", "create"]:
            tag = args[2]
            if "release create" in self.interrupt:
                raise KeyboardInterrupt
            if "release create" in self.fail:
                return 1, "", "HTTP 502"
            assert "--verify-tag" in args
            if not self.remote_has(f"refs/tags/{tag}"):
                return 1, "", f"tag {tag} doesn't exist"
            self.releases[tag] = "--draft" in args
            notes = Path(args[args.index("--notes-file") + 1])
            self.release_notes[tag] = notes.read_text(encoding="utf-8")
            if "release create" in self.fail_after:
                return 1, "", "HTTP 502: Bad Gateway"
            return 0, "", ""
        raise AssertionError(f"unexpected gh call {args}")

    def plant(self, ref: str, commit: str) -> None:
        """A ref someone else pushed to GitHub."""
        subprocess.run(["git", "update-ref", ref, commit], cwd=self.remote, check=True)

    def writes(self) -> list[list[str]]:
        """The commands that change something outside this clone, and the
        tag itself."""
        return [
            command
            for command in self.log
            if command[:2] in (["git", "push"], ["git", "tag"])
            and "--delete" not in command
            or command[:3] in (["gh", "release", "create"], ["gh", "workflow", "run"])
        ]


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A checkout of main with the release setup, at main's tip, and its
    stand-in GitHub."""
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
        newline="\n",
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    remote = tmp_path / "github.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    root = tmp_path / "repo"
    root.mkdir()
    _copy(root)
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", f"chore(main): release {BASE}")
    _git(root, "tag", f"v{BASE}")
    (root / "feature.txt").write_text("new\n", encoding="utf-8", newline="\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "feat: a new tool")
    _git(root, "push", "-q", str(remote), "main", f"v{BASE}")
    monkeypatch.chdir(root)
    return root, Fake(remote)


def _ctx(fake: Fake, answer: str | None = RC, *, terminal: bool = True):
    def ask(prompt: str) -> str:
        if answer is None:
            raise EOFError
        return answer

    return script.Context(
        run=fake, ask=ask, interactive=lambda: terminal, sleep=lambda s: None, polls=2
    )


def _prepare(fake: Fake) -> int:
    return script.main(["prepare", RC], _ctx(fake))


def _publish(fake: Fake, answer: str | None = RC, **kw) -> int:
    return script.main(["publish", RC], _ctx(fake, answer, **kw))


def _push_main(fake: Fake, root: Path, message: str) -> None:
    """A commit lands on main on GitHub, after the candidate's base."""
    other = root.parent / "other"
    if not other.exists():
        subprocess.run(["git", "clone", "-q", str(fake.remote), str(other)], check=True)
    _git(other, "pull", "-q", "--ff-only")
    _git(other, "commit", "-q", "--allow-empty", "-m", message)
    _git(other, "push", "-q", "origin", "main")


# --- prepare -------------------------------------------------------------------


def test_prepare_makes_the_commit_the_manual_steps_make(world, tmp_path: Path):
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")
    assert _prepare(fake) == 0

    commit = _git(root, "rev-parse", "HEAD")
    assert _git(root, "rev-parse", "HEAD^") == base
    assert _git(root, "log", "-1", "--format=%s") == f"chore: {RC}"
    # Steps 1 by hand, on the same base: set_version.py, then commit.
    manual = tmp_path / "manual"
    _git(root, "worktree", "add", "-q", "--detach", str(manual), base)
    assert set_version.main([RC, "--root", str(manual)]) == 0
    _git(manual, "add", "-A")
    assert _git(manual, "write-tree") == _git(root, "rev-parse", "HEAD^{tree}")

    # On no local branch; main stays the base. The tests ran, with the
    # version set.
    assert subprocess.run(
        ["git", "symbolic-ref", "-q", "HEAD"], cwd=root, check=False
    ).returncode
    assert _git(root, "rev-parse", "main") == base
    assert ["uv", "run", "--locked", "pytest"] in fake.log
    # Pushed to rc/ and dry run there.
    assert fake.remote_has(f"refs/heads/rc/{RC}") == commit
    assert fake.writes() == [
        [
            "git",
            "push",
            "--no-follow-tags",
            "--no-signed",
            "--quiet",
            URL,
            f"{commit}:refs/heads/rc/{RC}",
        ],
        ["gh", "workflow", "run", "release.yml", "--ref", f"rc/{RC}", "-R", REPO],
    ]
    state = json.loads(
        (root / ".release" / RC / "state.json").read_text(encoding="utf-8")
    )
    assert state == {"version": RC, "base": base, "commit": commit}
    notes = (root / ".release" / RC / "notes.md").read_text(encoding="utf-8")
    assert "MCP_PROTOCOL_NEGOTIATION=auto" in notes
    assert f"## What changed since v{BASE}" in notes
    assert "- feat: a new tool (" in notes
    assert f"uvx --python 3.14 op-mcp=={RC}" in notes


def test_prepare_keeps_notes_already_written(world):
    root, fake = world
    notes = root / ".release" / RC / "notes.md"
    notes.parent.mkdir(parents=True)
    notes.write_text("Mine.\n", encoding="utf-8", newline="\n")
    assert _prepare(fake) == 0
    assert notes.read_text(encoding="utf-8") == "Mine.\n"


@pytest.mark.parametrize("change", ["modified", "untracked"])
def test_prepare_refuses_a_dirty_tree(world, change: str, capsys):
    root, fake = world
    if change == "modified":
        (root / "feature.txt").write_text("changed\n", encoding="utf-8", newline="\n")
    else:
        (root / "stray.txt").write_text("stray\n", encoding="utf-8", newline="\n")
    assert _prepare(fake) == 1
    assert "working tree has changes" in capsys.readouterr().err
    assert fake.writes() == []


def test_prepare_refuses_a_base_that_is_not_on_main(world, capsys):
    root, fake = world
    _git(root, "commit", "-q", "--allow-empty", "-m", "feat: only here")
    assert _prepare(fake) == 1
    assert "is not a commit of main" in capsys.readouterr().err
    assert fake.writes() == []


def test_prepare_refuses_a_base_main_has_releasable_changes_beyond(world, capsys):
    """publish would refuse that candidate: no branch or dry run for it."""
    root, fake = world
    _git(root, "switch", "-q", "--detach", "HEAD^")
    assert _prepare(fake) == 1
    assert "main has releasable changes since the base" in capsys.readouterr().err
    assert fake.writes() == []
    assert ["uv", "run", "--locked", "pytest"] not in fake.log


def test_prepare_takes_a_base_main_has_only_unreleasable_changes_beyond(world, capsys):
    root, fake = world
    _push_main(fake, root, "docs: a later note")
    assert _prepare(fake) == 0
    assert "is not main's tip" in capsys.readouterr().out


@pytest.mark.parametrize("runs", ["passed", "in_progress", "none", "unlisted"])
def test_prepare_refuses_an_rc_branch_left_on_github(prepared, runs, capsys):
    """A second prepare makes another commit: it stops before the tests, and
    the state still names the commit whose dry run ran. Like publish, it
    never says to delete the branch while a dry run of it is listed (its jobs
    read the branch), and otherwise only once nothing uses it."""
    root, fake = prepared
    first = _git(root, "rev-parse", "HEAD")
    state = (root / ".release" / RC / "state.json").read_text(encoding="utf-8")
    if runs == "in_progress":
        fake.runs[-1]["status"], fake.runs[-1]["conclusion"] = "in_progress", ""
    elif runs == "none":
        fake.runs.clear()
    elif runs == "unlisted":
        fake.fail.add("run list")
    _git(root, "switch", "-q", "--detach", "HEAD^")
    assert _prepare(fake) == 1
    err = capsys.readouterr().err
    assert f"rc/{RC} exists on GitHub already, at {first[:12]}" in err
    assert "Publish that one from the checkout that prepared it" in err
    assert "prepare the next candidate number, 2.0.0rc2" in err
    delete = f"git push --no-follow-tags --no-signed {URL} --delete rc/{RC}"
    if runs in ("passed", "in_progress"):
        assert f"Its dry run: https://github.com/{REPO}/actions/runs/1" in err
        assert "Don't delete its branch" in err
        assert "--delete" not in err
    else:
        assert "don't delete its branch while anything may use it" in err
        assert ("couldn't be listed" in err) == (runs == "unlisted")
        caveat = err.index("Only if nothing uses that branch any more")
        assert caveat < err.index(delete)
    assert (root / ".release" / RC / "state.json").read_text(encoding="utf-8") == state
    assert ["uv", "run", "--locked", "pytest"] not in fake.log
    assert fake.writes() == []
    assert fake.remote_has(f"refs/heads/rc/{RC}") == first


@pytest.mark.parametrize(
    ("existing", "message"),
    [
        ("tag", f"The tag {TAG} exists already"),
        ("release", f"A GitHub release for {TAG} exists already"),
        ("final tag", "v2.0.0 exists"),
        ("final release", "v2.0.0 exists"),
    ],
)
def test_prepare_refuses_a_spent_number_or_a_final(world, existing, message, capsys):
    root, fake = world
    match existing:
        case "tag":
            fake.tags.add(TAG)
        case "release":
            fake.releases[TAG] = True
        case "final tag":
            fake.tags.add("v2.0.0")
        case "final release":
            fake.releases["v2.0.0"] = False
    assert _prepare(fake) == 1
    assert message in capsys.readouterr().err
    assert fake.writes() == []
    assert _git(root, "status", "--porcelain") == ""


@pytest.mark.parametrize("higher", ["v2.0.0rc2", "v2.0.0rc10"])
@pytest.mark.parametrize("command", ["prepare", "publish"])
def test_a_candidate_never_follows_a_higher_one(prepared, command, higher, capsys):
    """rc1 after rc2 was tagged: the release check's last candidate is the
    highest number, and an older one published later would confuse testers."""
    root, fake = prepared
    fake.tags.add(higher)
    if command == "prepare":
        _git(root, "switch", "-q", "--detach", "HEAD^")
        _git(fake.remote, "update-ref", "-d", f"refs/heads/rc/{RC}")
        fake.log.clear()
        assert _prepare(fake) == 1
    else:
        assert _publish(fake) == 1
    err = capsys.readouterr().err
    number = int(higher.rpartition("rc")[2])
    assert f"{higher} exists already" in err
    assert f"Make 2.0.0rc{number + 1} instead" in err
    assert fake.writes() == []


@pytest.mark.parametrize("command", ["prepare", "publish"])
def test_a_candidate_list_that_fails_refuses(prepared, command, capsys):
    """The lookup is release_checks.py's (#478): its refusal, another class
    than this script's, still ends the command with the cause and changes
    nothing."""
    root, fake = prepared
    fake.fail.add("rc list")
    if command == "prepare":
        _git(root, "switch", "-q", "--detach", "HEAD^")
        _git(fake.remote, "update-ref", "-d", f"refs/heads/rc/{RC}")
        fake.log.clear()
        assert _prepare(fake) == 1
    else:
        assert _publish(fake) == 1
    err = capsys.readouterr().err
    assert "Could not list the tags v2.0.0rc*: HTTP 502" in err
    assert "Traceback" not in err
    assert fake.writes() == []


@pytest.mark.parametrize("command", ["prepare", "publish"])
def test_a_final_beats_a_higher_candidate_in_the_advice(prepared, command, capsys):
    """Once the final exists no number of it is left: the refusal never
    suggests one."""
    root, fake = prepared
    fake.tags |= {"v2.0.0rc2", "v2.0.0"}
    if command == "prepare":
        _git(root, "switch", "-q", "--detach", "HEAD^")
        _git(fake.remote, "update-ref", "-d", f"refs/heads/rc/{RC}")
        fake.log.clear()
        assert _prepare(fake) == 1
    else:
        assert _publish(fake) == 1
    err = capsys.readouterr().err
    assert "v2.0.0 exists: a release candidate comes before its final release" in err
    assert "Make 2.0.0rc3 instead" not in err
    assert fake.writes() == []


def test_a_candidate_may_follow_a_lower_one_or_another_finals(world):
    _, fake = world
    fake.tags |= {"v2.0.0rc1", "v2.0.1rc5", "v2.0.0rc1x"}
    assert script.main(["prepare", "2.0.0rc2"], _ctx(fake)) == 0


# --- an earlier candidate's draft release (#590) -------------------------------


def _delete(tag: str) -> str:
    return f"gh release delete {tag} -R {REPO}"


def _release_run(tag: str, status: str) -> dict:
    return {
        "databaseId": 7,
        "headBranch": tag,
        "headSha": "0" * 40,
        "status": status,
        "conclusion": "failure" if status == "completed" else "",
        "url": f"https://github.com/{REPO}/actions/runs/7",
    }


def test_prepare_refuses_while_an_earlier_candidate_is_a_draft(world, capsys):
    """A candidate that won't be published leaves no draft behind: prepare
    names the command that deletes it, which keeps the tag, and changes
    nothing."""
    root, fake = world
    fake.tags |= {"v2.0.0rc1", "v2.0.0rc2"}
    fake.releases |= {"v2.0.0rc1": True, "v2.0.0rc2": False, "v1.9.0rc1": True}
    fake.runs.append(_release_run("v2.0.0rc1", "completed"))
    assert script.main(["prepare", "2.0.0rc3"], _ctx(fake)) == 1
    err = capsys.readouterr().err
    assert "still a draft GitHub release: v2.0.0rc1." in err
    assert _delete("v2.0.0rc1") in err
    assert "--yes" not in err  # gh asks to confirm: a last look
    assert "its tag stays" in err
    assert "run publish 2.0.0rc1 in the checkout that prepared it" in err
    assert "Then run prepare 2.0.0rc3 again." in err
    # The published rc2 and another final's draft are left alone.
    assert "v2.0.0rc2" not in err
    assert "v1.9.0rc1" not in err
    assert ["uv", "run", "--locked", "pytest"] not in fake.log
    assert fake.writes() == []
    assert not any(command[:3] == ["gh", "release", "delete"] for command in fake.log)
    assert _git(root, "status", "--porcelain") == ""


def test_prepare_names_every_earlier_draft(world, capsys):
    _, fake = world
    fake.tags |= {"v2.0.0rc1", "v2.0.0rc2"}
    fake.releases |= {"v2.0.0rc1": True, "v2.0.0rc2": True}
    assert script.main(["prepare", "2.0.0rc3"], _ctx(fake)) == 1
    err = capsys.readouterr().err
    assert "are still draft GitHub releases: v2.0.0rc1, v2.0.0rc2." in err
    assert err.index(_delete("v2.0.0rc1")) < err.index(_delete("v2.0.0rc2"))
    assert fake.writes() == []


def test_a_draft_whose_release_run_is_in_progress_is_not_deleted(world, capsys):
    """Its run may still publish it, and deleting the draft under it would
    fail the run after PyPI: prepare says to wait, and names no deletion."""
    _, fake = world
    fake.tags.add("v2.0.0rc1")
    fake.releases["v2.0.0rc1"] = True
    fake.runs.append(_release_run("v2.0.0rc1", "in_progress"))
    assert script.main(["prepare", "2.0.0rc2"], _ctx(fake)) == 1
    err = capsys.readouterr().err
    run = f"https://github.com/{REPO}/actions/runs/7"
    assert f"A Release run on v2.0.0rc1 is in progress ({run})" in err
    assert "delete nothing while it runs" in err
    assert "gh release delete" not in err
    assert fake.writes() == []


def test_a_draft_whose_runs_cant_be_listed_is_deleted_only_once_none_runs(
    world, capsys
):
    _, fake = world
    fake.tags.add("v2.0.0rc1")
    fake.releases["v2.0.0rc1"] = True
    fake.fail.add("run list")
    assert script.main(["prepare", "2.0.0rc2"], _ctx(fake)) == 1
    err = capsys.readouterr().err
    assert "Could not list the runs on v2.0.0rc1" in err
    caveat = err.index(
        "Only once gh run list --workflow release.yml --branch v2.0.0rc1"
    )
    assert caveat < err.index(_delete("v2.0.0rc1"))
    assert fake.writes() == []


def test_prepare_fails_closed_when_a_draft_cant_be_looked_up(world, capsys):
    _, fake = world
    fake.tags.add("v2.0.0rc1")
    fake.fail.add("rc release lookup")
    assert script.main(["prepare", "2.0.0rc2"], _ctx(fake)) == 1
    assert "Could not list the GitHub releases" in capsys.readouterr().err
    assert fake.writes() == []


def test_a_published_earlier_candidate_lets_prepare_go_on(world):
    _, fake = world
    fake.tags.add("v2.0.0rc1")
    fake.releases["v2.0.0rc1"] = False
    assert script.main(["prepare", "2.0.0rc2"], _ctx(fake)) == 0


def test_prepare_refuses_when_the_tests_fail(world, capsys):
    """And undoes the version: a 2.0.0 candidate fails them while a tool is
    pending (#277) or a gap is listed (ADR 0008)."""
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")
    fake.tests_status = 1
    assert _prepare(fake) == 1
    err = capsys.readouterr().err
    assert "unit tests failed" in err
    assert "#277" in err
    assert "test_no_gap_is_listed_from_2_0_0" in err
    assert f"The version is undone: the checkout is back at {base[:12]} on main" in err
    assert _git(root, "rev-parse", "HEAD") == base
    assert _git(root, "symbolic-ref", "--short", "HEAD") == "main"
    assert _git(root, "status", "--porcelain") == ""
    assert fake.writes() == []
    assert not (root / ".release" / RC / "state.json").exists()


RESYNC = ["uv", "sync", "--locked", "--inexact"]
SYNC = " ".join(RESYNC)


def test_an_undo_after_the_tests_puts_the_venv_back_on_its_version(world, capsys):
    """The tests installed the candidate in the checkout's .venv (#530): once
    the files are the base's again, a sync installs the base's version."""
    root, fake = world
    fake.tests_status = 1
    assert _prepare(fake) == 1
    err = capsys.readouterr().err
    assert RESYNC in fake.log
    assert fake.log.index(RESYNC) > fake.log.index(["uv", "run", "--locked", "pytest"])
    assert "The checkout's .venv is back on its version too" in err


def test_an_undo_before_the_tests_leaves_the_venv_alone(world, capsys):
    root, fake = world
    fake.interrupt.add("after set_version")
    assert _prepare(fake) == 130
    assert RESYNC not in fake.log
    assert ".venv" not in capsys.readouterr().err


def test_a_ctrl_c_during_the_tests_puts_the_venv_back_too(world, capsys):
    root, fake = world
    fake.interrupt.add("tests")
    assert _prepare(fake) == 130
    assert RESYNC in fake.log
    assert "The checkout's .venv is back on its version too" in capsys.readouterr().err


def test_a_failed_undo_says_to_sync_once_the_version_is_right(world, capsys):
    """The files still hold the version: a sync now would install it again."""
    root, fake = world
    fake.interrupt.add("tests")
    fake.fail.add("restore")
    assert _prepare(fake) == 130
    err = capsys.readouterr().err
    assert RESYNC not in fake.log
    assert (
        f"The unit tests installed {RC} in the checkout's .venv: once the "
        f"checkout holds the version it should have, run {SYNC}" in err
    )


def test_a_ctrl_c_during_the_sync_says_to_run_it(world, capsys):
    """A second Ctrl-C, during the sync: the undo's message still comes, and
    the first interrupt is the one prepare ends with."""
    root, fake = world
    fake.interrupt.update({"tests", "sync"})
    assert _prepare(fake) == 130
    err = capsys.readouterr().err
    assert "The version is undone" in err
    assert (
        "Putting the checkout's .venv back on its version failed (interrupted): "
        f"it still has {RC}. Run {SYNC}" in err
    )


def test_a_failed_sync_says_to_run_it(world, capsys):
    root, fake = world
    fake.tests_status = 1
    fake.sync_status = 2
    assert _prepare(fake) == 1
    err = capsys.readouterr().err
    assert (
        "Putting the checkout's .venv back on its version failed (error: no "
        f"network): it still has {RC}. Run {SYNC}" in err
    )
    # The checkout itself is undone all the same.
    assert "The version is undone" in err


def test_a_prepared_candidate_says_to_sync_when_leaving_it(world, capsys):
    """prepare stays on the version commit, where the .venv's version is
    right; leaving it needs the sync."""
    root, fake = world
    assert _prepare(fake) == 0
    assert RESYNC not in fake.log
    out = capsys.readouterr().out
    assert (
        f"The unit tests installed {RC} in this checkout's .venv: when you leave "
        "the version commit" in out
    )
    assert f"run {SYNC}" in out


def _on_branch(root: Path) -> str:
    return subprocess.run(
        ["git", "symbolic-ref", "-q", "--short", "HEAD"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
        encoding="utf-8",
    ).stdout.strip()


@pytest.mark.parametrize("detached", [False, True])
@pytest.mark.parametrize(
    "step", ["after set_version", "tests", "commit", "after commit", "notes"]
)
def test_ctrl_c_before_the_push_undoes_the_version(
    world, step, detached, monkeypatch, capsys
):
    """As a failed test run does: whether or not the version commit was made,
    the checkout goes back to its base, on its branch if it was on one,
    without the version and without what this run wrote to .release/."""
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")
    notes = script._notes
    if detached:
        _git(root, "switch", "-q", "--detach")
    if step == "notes":  # the state is written by then

        def interrupt(*args):
            assert (root / ".release" / RC / "state.json").is_file()
            raise KeyboardInterrupt

        monkeypatch.setattr(script, "_notes", interrupt)
    else:
        fake.interrupt.add(step)
    assert _prepare(fake) == 130
    err = capsys.readouterr().err
    where = base[:12] + ("" if detached else " on main")
    assert f"The version is undone: the checkout is back at {where}" in err
    assert "interrupted" in err
    assert _git(root, "rev-parse", "HEAD") == base
    assert _on_branch(root) == ("" if detached else "main")
    assert _git(root, "rev-parse", "main") == base
    assert _git(root, "status", "--porcelain", "--ignored") == ""
    # git status lists no empty folder.
    assert not (root / ".release").exists()
    assert fake.writes() == []
    # And prepare can simply run again (monkeypatch.undo would also undo the
    # world's chdir).
    fake.interrupt.clear()
    monkeypatch.setattr(script, "_notes", notes)
    assert _prepare(fake) == 0


def test_ctrl_c_before_set_version_changes_nothing(world, capsys):
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")
    fake.interrupt.add("set_version")
    assert _prepare(fake) == 130
    err = capsys.readouterr().err
    assert "Nothing was changed or pushed." in err
    assert "undone" not in err
    assert _git(root, "rev-parse", "HEAD") == base
    assert _on_branch(root) == "main"
    assert _git(root, "status", "--porcelain", "--ignored") == ""


def test_ctrl_c_before_the_push_keeps_notes_already_written(world):
    root, fake = world
    notes = root / ".release" / RC / "notes.md"
    notes.parent.mkdir(parents=True)
    notes.write_text("Mine.\n", encoding="utf-8", newline="\n")
    fake.interrupt.add("after commit")
    assert _prepare(fake) == 130
    assert notes.read_text(encoding="utf-8") == "Mine.\n"
    assert not (root / ".release" / RC / "state.json").exists()


def test_a_failed_undo_says_what_is_left_to_do(world, capsys):
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")
    fake.interrupt.add("tests")
    fake.fail.add("restore")
    assert _prepare(fake) == 130
    err = capsys.readouterr().err
    assert "Undoing the version failed" in err
    assert "Nothing was pushed" in err
    (restore,) = [line for line in err.splitlines() if "git restore" in line]
    assert restore.startswith(f"  git restore --source={base} --staged --worktree -- ")
    assert set(restore.split()[6:]) == set(set_version.FILES)
    assert "git switch --quiet main" in err
    assert "The version is undone" not in err
    assert _git(root, "rev-parse", "HEAD") == base
    assert fake.writes() == []


def test_a_second_ctrl_c_while_undoing_says_what_is_left_to_do(world, capsys):
    root, fake = world
    fake.interrupt |= {"tests", "restore"}
    assert _prepare(fake) == 130
    err = capsys.readouterr().err
    assert "Undoing the version failed: interrupted" in err
    assert "  git restore --source=" in err
    assert "  git switch --quiet main" in err
    assert "The version is undone" not in err
    assert fake.writes() == []


@pytest.mark.parametrize("stop", ["failed", "ctrl-c"])
def test_a_failed_undo_still_names_a_versioned_file_holding_the_version(
    world, stop, capsys
):
    """The steps by hand leave an edited versioned file as it is: the message
    says it still holds the version, with or without a refusal before it."""
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")
    readme = root / "README.md"
    fake.meanwhile["tests"] = lambda: readme.write_text(
        readme.read_text(encoding="utf-8") + "Mine.\n", encoding="utf-8", newline="\n"
    )
    if stop == "failed":
        fake.fail.add("restore")
    else:
        fake.interrupt |= {"tests", "restore"}
    assert _prepare(fake) == (1 if stop == "failed" else 130)
    err = capsys.readouterr().err
    assert "Undoing the version failed" in err
    (restore,) = [line for line in err.splitlines() if "git restore" in line]
    assert "README.md" not in restore.split()
    after = err.index("  git switch --quiet main")
    holds = "README.md changed after scripts/set_version.py wrote it: it still holds"
    assert err.index(f"{holds} version {RC}") > after
    assert f"  git diff {base[:12]} -- README.md" in err
    assert "The version is undone" not in err
    assert fake.writes() == []


def _version_undone(root: Path, base: str, err: str) -> None:
    """set_version.py's files are back at the base, HEAD too, on main, and
    the message doesn't call the checkout as it was."""
    assert _git(root, "rev-parse", "HEAD") == base
    assert _on_branch(root) == "main"
    assert f"The version is undone: the checkout is back at {base[:12]} on main" in err
    assert "as it was" not in err


@pytest.mark.parametrize("step", ["set_version", "tests"])
def test_an_edit_made_while_prepare_runs_stays(world, step, capsys):
    """It is never committed into the version commit, nor discarded."""
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")
    fake.meanwhile[step] = lambda: (root / "feature.txt").write_text(
        "my work\n", encoding="utf-8", newline="\n"
    )
    assert _prepare(fake) == 1
    err = capsys.readouterr().err
    assert "besides the version: feature.txt" in err
    assert "Left as they are" in err
    _version_undone(root, base, err)
    assert (root / "feature.txt").read_text(encoding="utf-8") == "my work\n"
    assert _git(root, "status", "--porcelain") == "M feature.txt"
    assert fake.writes() == []


@pytest.mark.parametrize("step", ["set_version", "tests"])
def test_an_untracked_file_made_while_prepare_runs_stays(world, step, capsys):
    """An editor's swap file, or a file the tests wrote: named, left alone,
    and the undo still works."""
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")
    fake.meanwhile[step] = lambda: (root / "editor.swp").write_text(
        "swap\n", encoding="utf-8", newline="\n"
    )
    assert _prepare(fake) == 1
    err = capsys.readouterr().err
    assert "besides the version: editor.swp" in err
    assert "Left as they are, since they are not set_version.py's" in err
    _version_undone(root, base, err)
    assert _git(root, "status", "--porcelain") == "?? editor.swp"
    assert fake.writes() == []


def test_an_edit_to_a_versioned_file_during_the_tests_stays(world, capsys):
    """It still holds the version too: never called undone, and the message
    says how to see both."""
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")
    readme = root / "README.md"
    fake.meanwhile["tests"] = lambda: readme.write_text(
        readme.read_text(encoding="utf-8") + "Mine.\n", encoding="utf-8", newline="\n"
    )
    assert _prepare(fake) == 1
    err = capsys.readouterr().err
    assert "changed while the tests ran besides the version: README.md" in err
    assert _git(root, "rev-parse", "HEAD") == base
    assert _on_branch(root) == "main"
    assert "The version is undone:" not in err
    assert "as it was" not in err
    assert "The version is undone except in README.md" in err
    assert f"wrote it: it still holds version {RC} as well as that change" in err
    assert "Take the version back out of it before you commit it" in err
    assert f"  git diff {base[:12]} -- README.md" in err
    assert "Left as they are" not in err  # named once, as holding the version
    assert f"op-mcp=={RC}" in readme.read_text(encoding="utf-8")
    assert readme.read_text(encoding="utf-8").endswith("Mine.\n")
    assert _git(root, "status", "--porcelain") == "M README.md"
    assert fake.writes() == []


def test_two_versioned_files_edited_during_the_tests_are_named_as_two(world, capsys):
    """The message about versioned files holding the version agrees with how
    many it names."""
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")
    names = [
        "README.md",
        "plugins/op-mcp/skills/openproject-project-management/SKILL.md",
    ]

    def edit() -> None:
        for name in names:
            (root / name).write_text(
                (root / name).read_text(encoding="utf-8") + "Mine.\n",
                encoding="utf-8",
                newline="\n",
            )

    fake.meanwhile["tests"] = edit
    assert _prepare(fake) == 1
    err = capsys.readouterr().err
    both = ", ".join(names)
    assert f"The version is undone except in {both}." in err
    assert (
        f"{both} changed after scripts/set_version.py wrote them: they still "
        f"hold version {RC} as well as that change. Take the version back out "
        "of them before you commit them"
    ) in err
    for name in names:
        assert f"  git diff {base[:12]} -- {name}" in err
    assert fake.writes() == []


@pytest.mark.parametrize("version", [RC, "1.0.5rc1"])
def test_an_edit_saved_while_prepare_checks_github_is_refused_first(
    world, version, capsys
):
    """Before set_version.py and outside the undo: the edit is never taken
    for that script's, nor restored, whether or not it would refuse the
    version (1.0.5 is not above the last release)."""
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")
    readme = root / "README.md"
    before = readme.read_text(encoding="utf-8")
    fake.meanwhile["rc lookup"] = lambda: readme.write_text(
        before + "Mine.\n", encoding="utf-8", newline="\n"
    )
    assert script.main(["prepare", version], _ctx(fake)) == 1
    err = capsys.readouterr().err
    assert "The working tree changed while prepare checked GitHub" in err
    assert "README.md" in err
    assert "undone" not in err
    assert readme.read_text(encoding="utf-8") == before + "Mine.\n"
    assert _git(root, "status", "--porcelain") == "M README.md"
    assert _git(root, "rev-parse", "HEAD") == base
    assert _on_branch(root) == "main"
    assert not (root / ".release").exists()
    assert not [c for c in fake.log if c[0] == sys.executable]
    assert fake.writes() == []


@pytest.mark.parametrize("touched", ["doc.txt", "README.md"])
def test_a_head_moved_while_prepare_checks_github_is_refused_first(
    world, touched, capsys
):
    """A commit (a git pull) on the checked-out branch meanwhile: the version
    commit would sit on a commit no check saw, and the undo would restore
    the base's files on top of it."""
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")

    def commit() -> None:
        path = root / touched
        path.write_text(
            (path.read_text(encoding="utf-8") if path.exists() else "") + "More.\n",
            encoding="utf-8",
            newline="\n",
        )
        _git(root, "add", touched)
        _git(root, "commit", "-q", "-m", "docs: more")

    fake.meanwhile["rc lookup"] = commit
    assert _prepare(fake) == 1
    err = capsys.readouterr().err
    assert (
        f"HEAD moved while prepare checked GitHub (it was {base[:12]} on main)" in err
    )
    assert "undone" not in err
    moved = _git(root, "rev-parse", "main")
    assert moved != base
    assert _git(root, "rev-parse", "HEAD") == moved
    assert _on_branch(root) == "main"
    assert _git(root, "status", "--porcelain") == ""
    assert not (root / ".release").exists()
    assert not [c for c in fake.log if c[0] == sys.executable]
    assert fake.writes() == []


@pytest.mark.parametrize("step", ["set_version", "tests"])
def test_a_commit_made_while_prepare_runs_is_refused_and_kept(world, step, capsys):
    """A commit on main while set_version.py or the tests run: prepare
    refuses, leaves main where the commit put it and undoes set_version.py's
    edits against it; never "back at the base"."""
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")

    def commit() -> None:
        (root / "other.txt").write_text("mine\n", encoding="utf-8", newline="\n")
        _git(root, "add", "other.txt")
        _git(root, "commit", "-q", "-m", "docs: mine", "--", "other.txt")

    fake.meanwhile[step] = commit
    assert _prepare(fake) == 1
    err = capsys.readouterr().err
    during = "set_version.py ran" if step == "set_version" else "the tests ran"
    assert f"HEAD moved while {during} (it was {base[:12]} on main)" in err
    moved = _git(root, "rev-parse", "main")
    assert moved != base
    assert (
        f"The checkout moved while prepare ran: main is at {moved[:12]}, not "
        f"{base[:12]} on main. prepare leaves it there"
    ) in err
    assert f"The commits since {base[:12]}:\n  {moved[:7]}" in err
    assert "docs: mine" in err
    assert "are undone against HEAD" in err
    assert "back at" not in err
    assert "as it was" not in err
    assert _git(root, "rev-parse", "HEAD") == moved
    assert _on_branch(root) == "main"
    assert _git(root, "status", "--porcelain") == ""
    assert _git(root, "show", "main:other.txt") == "mine"
    assert not (root / ".release").exists()
    assert ["git", "commit", "--quiet", "-m", f"chore: {RC}"] not in [
        c[:5] for c in fake.log
    ]
    assert fake.writes() == []


def test_a_commit_a_during_the_tests_is_named_holding_the_version(world, capsys):
    """`git commit -a` while the tests run takes set_version.py's edits into
    the commit on main: prepare restores nothing over it, and says that
    commit holds the version, rather than calling it undone."""
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")

    def commit_all() -> None:
        (root / "feature.txt").write_text(
            "typo fixed\n", encoding="utf-8", newline="\n"
        )
        _git(root, "commit", "-qam", "docs: fix a typo")

    fake.meanwhile["tests"] = commit_all
    assert _prepare(fake) == 1
    err = capsys.readouterr().err
    assert f"HEAD moved while the tests ran (it was {base[:12]} on main)" in err
    moved = _git(root, "rev-parse", "main")
    assert f"main is at {moved[:12]}, not {base[:12]} on main" in err
    assert "docs: fix a typo" in err
    files = ", ".join(sorted(set_version.FILES))
    held = f"hold version {RC} at {moved[:12]}: a commit made meanwhile took"
    assert held in err
    named = err[: err.index(held)].rsplit("\n", 1)[1].strip()
    assert ", ".join(sorted(named.split(", "))) == files
    assert f"  git diff {base[:12]} {moved[:12]} -- " in err
    assert "discarding the working tree's changes doesn't take it out" in err
    assert "undone" not in err
    assert "Left as they are" not in err
    # Nothing restored over the user's commit: it holds the version, as said.
    assert _git(root, "rev-parse", "HEAD") == moved
    assert _on_branch(root) == "main"
    assert _git(root, "status", "--porcelain") == ""
    assert f'version = "{RC}"' in _git(root, "show", "main:pyproject.toml")
    assert fake.writes() == []


def test_a_branch_moved_under_the_version_commit_is_named(world, capsys):
    """main moved (another worktree, say) after prepare detached HEAD: the
    undo switches off the version commit to main as it is now, restores
    nothing of the base, and names the commit."""
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")

    def move_main() -> None:
        tree = _git(root, "rev-parse", f"{base}^{{tree}}")
        other = _git(root, "commit-tree", tree, "-p", base, "-m", "docs: elsewhere")
        _git(root, "update-ref", "refs/heads/main", other)

    fake.meanwhile["commit"] = move_main
    fake.interrupt.add("after commit")
    assert _prepare(fake) == 130
    err = capsys.readouterr().err
    moved = _git(root, "rev-parse", "main")
    assert moved != base
    assert f"main is at {moved[:12]}, not {base[:12]} on main" in err
    assert "docs: elsewhere" in err
    assert "is left on no branch" in err
    assert "back at" not in err
    assert _git(root, "rev-parse", "HEAD") == moved
    assert _on_branch(root) == "main"
    assert _git(root, "status", "--porcelain") == ""
    assert fake.writes() == []


def test_an_edit_then_ctrl_c_during_set_version_stays(world, capsys):
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")
    fake.meanwhile["set_version"] = lambda: (root / "feature.txt").write_text(
        "x\n", encoding="utf-8", newline="\n"
    )
    fake.interrupt.add("set_version")
    assert _prepare(fake) == 130
    err = capsys.readouterr().err
    assert "prepare changed nothing and pushed nothing" in err
    assert "Left as they are" in err
    assert "feature.txt" in err
    assert (root / "feature.txt").read_text(encoding="utf-8") == "x\n"
    assert _git(root, "rev-parse", "HEAD") == base


@pytest.mark.parametrize(
    ("names", "them"),
    [(["README.md"], "it"), (["README.md", "pyproject.toml"], "them")],
)
def test_a_versioned_file_edited_after_the_commit_keeps_the_commit(
    world, monkeypatch, names, them, capsys
):
    """The commit holds the edit: prepare doesn't switch away from it, and
    names one file as one."""
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")

    def interrupt(*args):
        for name in names:
            (root / name).write_text(
                (root / name).read_text(encoding="utf-8") + "Mine.\n",
                encoding="utf-8",
                newline="\n",
            )
        raise KeyboardInterrupt

    monkeypatch.setattr(script, "_notes", interrupt)
    assert _prepare(fake) == 130
    err = capsys.readouterr().err
    commit = _git(root, "rev-parse", "HEAD")
    assert _git(root, "rev-parse", "HEAD^") == base
    assert (
        f"Not undone: {', '.join(names)} changed after scripts/set_version.py "
        f"wrote {them}, so the checkout stays on the version commit {commit}, "
        "on no branch"
    ) in err
    assert "  git switch --quiet main" in err
    for name in names:
        assert (root / name).read_text(encoding="utf-8").endswith("Mine.\n")
    assert fake.writes() == []


@pytest.mark.parametrize(
    ("step", "check"),
    [
        ("rc push", "git ls-remote"),
        ("after rc push", "git ls-remote"),
        ("workflow run", "gh run list"),
    ],
)
def test_ctrl_c_from_the_push_on_keeps_the_prepared_commit(world, step, check, capsys):
    """The push may have happened: the version commit and its state stay, and
    following the advice leads to a publish."""
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")
    fake.interrupt.add(step)
    assert _prepare(fake) == 130
    err = capsys.readouterr().err
    commit = _git(root, "rev-parse", "HEAD")
    assert _git(root, "rev-parse", "HEAD^") == base
    state = json.loads(
        (root / ".release" / RC / "state.json").read_text(encoding="utf-8")
    )
    assert state["commit"] == commit
    assert "undone" not in err
    assert "stays prepared in this checkout" in err
    assert check in err
    dispatch = ["gh", "workflow", "run", "release.yml", "--ref", f"rc/{RC}", "-R", REPO]
    assert " ".join(dispatch) in err

    fake.interrupt.clear()
    if not fake.remote_has(f"refs/heads/rc/{RC}"):
        assert (
            f"git push --no-follow-tags --no-signed --quiet {URL} {commit}:refs/heads/rc/{RC}"
            in err
        )
        fake(["git", "push", "-q", URL, f"{commit}:refs/heads/rc/{RC}"], False)
    fake(dispatch, False)
    assert _publish(fake) == 0


@pytest.mark.parametrize(
    "version", ["2.0.0", "2.0.0rc1\n", "2.0.00rc1", "\u0662.0.0rc1", " 2.0.0rc1"]
)
def test_prepare_refuses_a_version_that_is_not_a_candidate(world, version, capsys):
    """Only the canonical spelling: 2.0.00rc1 would check v2.0.00, not v2.0.0."""
    _, fake = world
    assert script.main(["prepare", version], _ctx(fake)) == 1
    assert "not a release candidate" in capsys.readouterr().err
    assert fake.log == [["git", "rev-parse", "--show-toplevel"]]


def test_a_failed_rc_push_names_what_remains(world, capsys):
    """The version commit stays prepared; a branch found there now is another
    checkout's, never to delete."""
    root, fake = world
    fake.fail.add("rc push")
    assert _prepare(fake) == 1
    err = capsys.readouterr().err
    commit = _git(root, "rev-parse", "HEAD")
    assert f"Pushing rc/{RC} failed: fatal: Could not resolve host" in err
    assert "stays prepared in this checkout" in err
    assert f"git ls-remote {URL} refs/heads/rc/{RC}" in err
    assert f"{commit}:refs/heads/rc/{RC}" in err
    assert f"gh workflow run release.yml --ref rc/{RC} -R {REPO}" in err
    assert "don't delete its branch" in err
    assert "  git switch --quiet main" in err
    assert "--delete" not in err
    assert not fake.remote_has(f"refs/heads/rc/{RC}")
    assert not [c for c in fake.log if c[:3] == ["gh", "workflow", "run"]]


@pytest.mark.parametrize("their_run", [True, False])
def test_publish_after_a_failed_rc_push_agrees_with_prepare(world, their_run, capsys):
    """Another checkout's branch, found after prepare's push failed: publish
    from here never says to delete it while its dry run may use it."""
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")
    fake.fail.add("rc push")
    assert _prepare(fake) == 1
    assert "don't delete its branch" in capsys.readouterr().err
    fake.fail.clear()
    fake.plant(f"refs/heads/rc/{RC}", base)  # another checkout's commit
    if their_run:
        fake(["gh", "workflow", "run", "release.yml", "--ref", f"rc/{RC}"], False)
    fake.log.clear()
    assert _publish(fake) == 1
    err = capsys.readouterr().err
    assert f"another checkout prepared {RC} there" in err
    assert "Publish that one from its checkout, or prepare the next" in err
    assert f"  git switch --quiet --detach {base}" in err
    if their_run:
        assert "Don't delete its branch" in err
        assert f"https://github.com/{REPO}/actions/runs/1" in err
        assert "--delete" not in err
    else:
        assert "don't delete its branch while anything may use it" in err
        caveat = err.index("Only if nothing uses that branch any more")
        assert caveat < err.index(f"--delete rc/{RC}")
    assert fake.writes() == []


def test_a_failed_dispatch_says_how_to_start_it_again(world, capsys):
    _, fake = world
    fake.fail.add("workflow run")
    assert _prepare(fake) == 1
    err = capsys.readouterr().err
    assert f"gh workflow run release.yml --ref rc/{RC} -R {REPO}" in err


# --- the test plan's issue (#515) ---------------------------------------------

PLAN = ".github/ISSUE_TEMPLATE/release-candidate-test-plan.md"
PLAN_TITLE = f"test: release-candidate test plan for {RC}"


@pytest.fixture
def planned(world):
    """The world with the test plan's template committed on main."""
    root, fake = world
    template = root / PLAN
    template.parent.mkdir(parents=True)
    template.write_text(
        (ROOT / PLAN).read_text(encoding="utf-8"), encoding="utf-8", newline="\n"
    )
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "docs: the test plan")
    _git(root, "push", "-q", str(fake.remote), "main")
    return root, fake


def _plan(fake: Fake, root: Path, version: str = RC) -> str:
    """_test_plan alone, as prepare runs it once the candidate is pushed."""
    text, _ = script._test_plan(_ctx(fake), script.candidate(version, root), root)
    return text


def _created(fake: Fake) -> list[list[str]]:
    return [c for c in fake.log if c[:3] == ["gh", "issue", "create"]]


def test_prepare_opens_the_test_plan_from_the_template(planned, capsys):
    root, fake = planned
    assert _prepare(fake) == 0
    (issue,) = fake.issues
    assert issue["title"] == PLAN_TITLE
    assert issue["milestone"] == "2.0.0: platform"
    assert issue["label"] == "area:testing"
    body = issue["body"]
    assert "{{" not in body
    assert not body.startswith("---") and "title:" not in body
    assert f"op-mcp=={RC}" in body
    assert f"Upgrade notes from {BASE}" in body  # the last final release, from GitHub
    assert "Follows" not in body  # rc1: no earlier plan
    # On the roadmap at Todo, and the issue's own status mirrored.
    assert fake.project == {issue["url"]: script.PROJECT_TODO}
    assert fake.issue_status == {"node-900": script.ISSUE_TODO}
    out = capsys.readouterr().out
    assert f"The test plan: {issue['url']}" in out
    assert "link it from the release pull request" in out
    # The body and the issue are kept with the candidate's state, git-ignored.
    state = root / ".release" / RC
    assert (state / "test-plan.md").read_text(encoding="utf-8") == body
    assert (state / "test-plan.url").read_text(encoding="utf-8") == issue["url"] + "\n"


def test_a_second_run_reuses_the_issue_it_opened(planned):
    """Not only through GitHub's search, which can lag behind a new issue."""
    root, fake = planned
    first = _plan(fake, root)
    fake.issues[0]["title"] = "renamed meanwhile"  # the search can't find it
    assert _plan(fake, root) == (
        f"The test plan, opened by an earlier run: {fake.issues[0]['url']}"
    )
    assert len(_created(fake)) == 1
    assert first.startswith("The test plan: ")


def test_an_open_plan_on_github_is_reused(planned, capsys):
    root, fake = planned
    url = f"https://github.com/{REPO}/issues/77"
    fake.issues.append({"number": 77, "title": PLAN_TITLE, "url": url, "state": "open"})
    assert _prepare(fake) == 0
    assert _created(fake) == []
    assert f"The test plan, already open: {url}" in capsys.readouterr().out


def test_an_issue_whose_title_only_starts_the_same_is_not_reused(planned):
    """rc1's search also finds rc10's plan: the title must match exactly."""
    root, fake = planned
    fake.issues.append(
        {"number": 5, "title": PLAN_TITLE + "0", "url": "u", "state": "open"}
    )
    assert _plan(fake, root).startswith("The test plan: ")
    assert len(_created(fake)) == 1


def test_the_next_candidate_links_the_previous_plan(planned):
    root, fake = planned
    earlier = "test: release-candidate test plan for 2.0.0rc1"
    fake.issues.append({"number": 514, "title": earlier, "url": "u", "state": "closed"})
    assert _plan(fake, root, "2.0.0rc2").startswith("The test plan: ")
    (plan,) = [i for i in fake.issues if i["title"].endswith("2.0.0rc2")]
    assert "Follows 2.0.0rc1's plan, #514: re-run what the fix touches" in plan["body"]


def test_without_an_earlier_release_the_plan_says_so(planned):
    root, fake = planned
    _plan(fake, root, "0.1.0rc1")
    (plan,) = fake.issues
    assert "Upgrade notes from the last release" in plan["body"]


def test_no_milestone_is_named_not_fatal(planned, capsys):
    root, fake = planned
    fake.milestones = ["2.1.0: API expansion I"]
    assert _prepare(fake) == 0
    (issue,) = fake.issues
    assert issue["milestone"] is None
    assert "No open milestone 2.0.0 was found: set it by hand." in (
        capsys.readouterr().out
    )


@pytest.mark.parametrize(
    "step, left",
    [
        ("item-add", "add it to the roadmap project at Todo"),
        ("item-edit", "it is on the roadmap project; set it at Todo"),
    ],
)
def test_a_failed_project_step_says_what_is_left(planned, step, left):
    root, fake = planned
    fake.fail.add(step)
    summary = _plan(fake, root)
    assert len(fake.issues) == 1  # the issue is opened all the same
    assert fake.issue_status == {}
    assert "(error: your token lacks the project scope)" in summary
    assert left in summary


@pytest.mark.parametrize("how", ["fail", "interrupt"])
def test_a_failed_issue_names_the_command_and_keeps_the_candidate(planned, how, capsys):
    root, fake = planned
    getattr(fake, how).add("issue create")
    assert _prepare(fake) == 0  # the candidate is prepared all the same
    assert fake.issues == []
    out = capsys.readouterr().out
    assert f"Prepared {RC}" in out
    assert (
        "The test plan's issue isn't opened: Opening the test plan's issue failed ("
        in out
    )
    assert "Open it with:\n  gh issue create -R LS-Instruments/op-mcp" in out
    assert str(root / ".release" / RC / "test-plan.md") in out
    assert "Record the tests there" not in out


@pytest.mark.parametrize(
    "how, step",
    [
        ("fail", "issue list"),
        ("interrupt", "issue list"),
        ("fail", "milestones"),
        ("interrupt", "milestones"),
    ],
)
def test_a_lookup_that_fails_opens_no_issue(planned, how, step):
    """A failed search can't tell there is no open plan: opening one could
    make a second. A Ctrl-C stops the step too, not only the call."""
    root, fake = planned
    getattr(fake, how).add(step)
    summary = _plan(fake, root)
    assert _created(fake) == []
    assert summary.startswith("The test plan's issue isn't opened: ")
    assert "failed (" in summary


def test_a_body_that_cant_be_written_opens_no_issue(planned):
    root, fake = planned
    (root / ".release" / RC / "test-plan.md").mkdir(parents=True)
    summary = _plan(fake, root)
    assert _created(fake) == []
    assert summary.startswith("The test plan's issue isn't opened: ")
    assert summary.endswith("Open it by hand (docs/release-candidate-testing.md).")


def test_without_the_template_prepare_says_to_open_it_by_hand(world, capsys):
    root, fake = world
    assert _prepare(fake) == 0
    assert fake.issues == []
    assert f"No test-plan template at {PLAN}" in capsys.readouterr().out


def test_the_template_fills_every_placeholder():
    title, body = script._plan_template(ROOT)
    values = {"version": "a", "final": "b", "previous": "c", "previous_plan": "d"}
    assert "{{" not in script._fill(title, values) + script._fill(body, values)


def test_the_template_labels_what_prepare_labels():
    front = (ROOT / PLAN).read_text(encoding="utf-8").split("---")[1]
    assert f"labels: {script.PLAN_LABEL}" in front


def test_the_project_ids_are_claude_mds():
    """The ids CLAUDE.md ("Tracking work") gives for the roadmap project and
    the issue statuses: if one is recreated, both change together."""
    claude = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    for value in (
        script.PROJECT_ID,
        script.STATUS_FIELD,
        script.PROJECT_TODO,
        script.ISSUE_TODO,
    ):
        assert value in claude


# --- publish -------------------------------------------------------------------


def _publish_steps(commit: str, notes: Path) -> list[list[str]]:
    return [
        ["git", "tag", "--no-sign", TAG, commit],
        ["git", "push", "--no-follow-tags", "--no-signed", URL, f"refs/tags/{TAG}"],
        [
            "gh",
            "release",
            "create",
            TAG,
            "--verify-tag",
            "--draft",
            "--prerelease",
            "--title",
            TAG,
            "--notes-file",
            str(notes),
            "-R",
            REPO,
        ],
        ["gh", "workflow", "run", "release.yml", "--ref", TAG, "-R", REPO],
    ]


@pytest.mark.parametrize("change", ["empty", "versioned", "other"])
def test_a_commit_before_the_version_commit_is_caught(world, change, capsys):
    """A commit on the detached HEAD after prepare's check of it and before
    the version commit: the parent check refuses it, whatever it changed,
    before anything is pushed; the undo leaves it on no branch under the
    version commit, names it there, and leaves main at the base."""
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")
    made: list[str] = []

    def commit() -> None:
        if change == "other":
            (root / "feature.txt").write_text("mine\n", encoding="utf-8", newline="\n")
            _git(root, "commit", "-q", "-m", "mine", "--", "feature.txt")
        elif change == "versioned":
            _git(root, "commit", "-q", "-m", "mine", "--", "README.md")
        else:
            _git(root, "commit", "-q", "--allow-empty", "-m", "mine")
        made.append(_git(root, "rev-parse", "HEAD"))

    fake.meanwhile["commit"] = commit
    assert _prepare(fake) == 1
    err = capsys.readouterr().err
    (mine,) = made
    assert "A commit was made while prepare ran: the version commit" in err
    assert f"is not on the base {base[:12]}." in err
    assert "HEAD is not the base" not in err
    assert "left on no branch" in err
    assert (
        f"The version commit is on {mine[:12]}, not on the base: the commits "
        f"under it since {base[:12]}, made while prepare ran, are on no branch "
        "with it, and their changes are not in the checkout, at the base:\n"
        f"  {mine[:7]}"
    ) in err
    assert (
        f" mine\nTo keep them, put a branch on them: git branch <name> {mine[:12]}"
        in err
    )
    assert "as it was" not in err
    assert fake.writes() == []
    assert _git(root, "rev-parse", "main") == base
    assert _git(root, "symbolic-ref", "--short", "HEAD") == "main"
    assert f'version = "{RC}"' not in (root / "pyproject.toml").read_text(
        encoding="utf-8"
    )


def test_a_commit_on_main_just_before_the_detach_is_caught(world, capsys):
    """A commit on the branch after the last check of HEAD and before
    `git switch --detach`, of some of set_version.py's files: prepare's check
    right after the switch refuses it before the version commit, pushes
    nothing, and names main's commit and the file it made hold the
    version."""
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")

    class Wrap:
        def __call__(self, args: list[str], live: bool) -> tuple[int, str, str]:
            if args[:3] == ["git", "switch", "--quiet"] and "--detach" in args:
                _git(root, "commit", "-q", "-m", "chore: bump", "--", "pyproject.toml")
            return fake(args, live)

    ctx = _ctx(fake)
    ctx.run = Wrap()
    assert script.main(["prepare", RC], ctx) == 1
    err = capsys.readouterr().err
    moved = _git(root, "rev-parse", "main")
    assert moved != base
    assert (
        f"A commit was made while prepare ran: HEAD is at {moved[:12]} and main "
        f"is at {moved[:12]}, not at the base {base[:12]}."
    ) in err
    assert f"main is at {moved[:12]}, not {base[:12]} on main" in err
    assert f"pyproject.toml holds version {RC} at {moved[:12]}" in err
    assert ["git", "commit", "--quiet", "-m", f"chore: {RC}"] not in [
        c[:5] for c in fake.log
    ]
    assert _git(root, "rev-parse", "HEAD") == moved
    assert _on_branch(root) == "main"
    assert fake.writes() == []
    assert fake.remote_has(f"refs/heads/rc/{RC}") is None


@pytest.mark.parametrize("where", ["main", "detached HEAD"])
def test_a_commit_a_just_before_the_version_commit_is_named_as_mine(
    world, where, capsys
):
    """`git commit -a` takes all of set_version.py's files just before the
    version commit: on main before `git switch --detach`, or on the detached
    HEAD after prepare's check of it, so that git commit finds nothing to
    commit. Either way prepare names that commit as the user's, holding the
    version, never as its own version commit left on no branch."""
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")

    class Wrap:
        def __call__(self, args: list[str], live: bool) -> tuple[int, str, str]:
            detach = args[:3] == ["git", "switch", "--quiet"] and "--detach" in args
            commit = args[:2] == ["git", "commit"]
            if (where == "main" and detach) or (where != "main" and commit):
                _git(root, "commit", "-q", "-am", "wip: my work")
            return fake(args, live)

    ctx = _ctx(fake)
    ctx.run = Wrap()
    assert script.main(["prepare", RC], ctx) == 1
    err = capsys.readouterr().err
    mine = _git(root, "rev-parse", "HEAD")
    assert mine != base
    assert _git(root, "rev-parse", "HEAD^") == base
    assert "wip: my work" in _git(root, "log", "-1", "--format=%s", mine)
    assert f"A commit was made while prepare ran: HEAD is at {mine[:12]}" in err
    assert "nothing to commit" not in err
    assert "left on no branch" not in err
    assert f"{mine[:7]} wip: my work" in err
    assert f"version {RC} at {mine[:12]}: a commit made meanwhile took" in err
    if where == "main":
        assert _git(root, "rev-parse", "main") == mine
        assert f"main is at {mine[:12]}, not {base[:12]} on main" in err
        assert _on_branch(root) == "main"
    else:
        # On no branch, where the user made it: prepare leaves HEAD there.
        assert _git(root, "rev-parse", "main") == base
        assert f"HEAD is at {mine[:12]}, on no branch, not {base[:12]} on main" in err
        assert _on_branch(root) == ""
    assert _git(root, "status", "--porcelain") == ""
    assert fake.writes() == []


def _wip(root: Path) -> str:
    """A branch of the user's, wip, one commit past the base; HEAD stays on
    main. Returns wip's commit."""
    _git(root, "switch", "-q", "-c", "wip")
    (root / "wip.txt").write_text("wip\n", encoding="utf-8", newline="\n")
    _git(root, "add", "wip.txt")
    _git(root, "commit", "-q", "-m", "wip: my branch")
    wip = _git(root, "rev-parse", "HEAD")
    _git(root, "switch", "-q", "main")
    return wip


def _before_commit(fake: Fake, act: Callable[[], None]) -> script.Context:
    """A context that runs act just before prepare's git commit, after its
    check of the detached HEAD."""

    class Wrap:
        def __call__(self, args: list[str], live: bool) -> tuple[int, str, str]:
            if args[:2] == ["git", "commit"]:
                act()
            return fake(args, live)

    ctx = _ctx(fake)
    ctx.run = Wrap()
    return ctx


@pytest.mark.parametrize(
    "case", ["main", "wip", "main, then Ctrl-C", "detached, then main"]
)
def test_a_switch_to_a_branch_before_the_version_commit_is_named(world, case, capsys):
    """HEAD switched to a branch after prepare's check of the detached HEAD
    and before git commit, which then makes the version commit on that
    branch: back to main, to the user's wip past the base, the same with
    Ctrl-C once git commit returned, or to main from a detached start (where
    the parent check alone would pass). prepare pushes nothing, and names
    the branch, the commit as its own and the commands that take it off,
    never the commit, or the branch's own, as made meanwhile or on no
    branch."""
    root, fake = world
    target = "wip" if case == "wip" else "main"
    if case == "wip":
        _wip(root)
    if case.startswith("detached"):
        _git(root, "switch", "-q", "--detach")
    before = _git(root, "rev-parse", target)
    if "Ctrl-C" in case:
        fake.interrupt.add("after commit")
    ctx = _before_commit(fake, lambda: _git(root, "switch", "-q", target))
    assert script.main(["prepare", RC], ctx) == (130 if "Ctrl-C" in case else 1)
    err = capsys.readouterr().err
    commit = _git(root, "rev-parse", target)
    assert _git(root, "log", "-1", "--format=%s", commit) == f"chore: {RC}"
    assert _git(root, "rev-parse", f"{commit}^") == before
    if "Ctrl-C" not in case:
        assert (
            f"The version commit {commit[:12]} is on {target}, not on a detached "
            "HEAD." in err
        )
    assert (
        f"prepare's version commit {commit[:12]} (chore: {RC}) is on {target}: "
        f"HEAD was switched to {target} while prepare ran, and git commit made "
        f"it there. Nothing was pushed. prepare leaves the checkout and {target} "
        f"as they are; take the version commit off {target}, back to the commit "
        f"under it, with:\n  git switch --quiet {target}\n"
        f"  git reset --quiet --keep {commit[:12]}^"
    ) in err
    for wrong in ("no branch", "meanwhile", "while prepare ran, are", "the base"):
        assert wrong not in err
    assert fake.writes() == []
    assert fake.remote_has(f"refs/heads/rc/{RC}") is None
    assert not (root / ".release").exists()
    assert _on_branch(root) == target
    assert _git(root, "status", "--porcelain") == ""
    # The commands named take it off, back to the branch's tip before it.
    _git(root, "switch", "-q", target)
    _git(root, "reset", "-q", "--keep", f"{commit[:12]}^")
    assert _git(root, "rev-parse", target) == before
    assert _git(root, "status", "--porcelain") == ""
    assert f'version = "{RC}"' not in (root / "pyproject.toml").read_text(
        encoding="utf-8"
    )


def test_a_switch_to_a_branch_after_the_detach_is_caught(world, capsys):
    """HEAD switched back to main right after prepare's git switch --detach:
    its check of the detached HEAD refuses before git commit, and the undo
    puts the checkout back at the base on main."""
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")

    class Wrap:
        def __call__(self, args: list[str], live: bool) -> tuple[int, str, str]:
            done = fake(args, live)
            if args[:3] == ["git", "switch", "--quiet"] and "--detach" in args:
                _git(root, "switch", "-q", "main")
            return done

    ctx = _ctx(fake)
    ctx.run = Wrap()
    assert script.main(["prepare", RC], ctx) == 1
    err = capsys.readouterr().err
    assert (
        f"HEAD was switched to main while prepare ran, after prepare detached it "
        f"at the base {base[:12]}." in err
    )
    assert (
        f"The version is undone: the checkout is back at {base[:12]} on main, as "
        "it was" in err
    )
    assert not [c for c in fake.log if c[:2] == ["git", "commit"]]
    assert _git(root, "rev-parse", "HEAD") == base
    assert _on_branch(root) == "main"
    assert _git(root, "status", "--porcelain") == ""
    assert fake.writes() == []


def test_a_detached_head_moved_onto_a_branch_is_named_as_the_branch_s(world, capsys):
    """The detached HEAD moved onto the user's wip, one commit past the base,
    just before git commit: the version commit is not on the base, and the
    commit under it is wip's, never named as made while prepare ran or on no
    branch."""
    root, fake = world
    base = _git(root, "rev-parse", "HEAD")
    wip = _wip(root)
    ctx = _before_commit(fake, lambda: _git(root, "switch", "-q", "--detach", "wip"))
    assert script.main(["prepare", RC], ctx) == 1
    err = capsys.readouterr().err
    assert (
        f"HEAD was moved to {wip[:12]}, on wip, while prepare ran: the version "
        f"commit" in err
    )
    assert (
        f"The version commit is on {wip[:12]}, not on the base: the commits under "
        f"it since {base[:12]} are on wip, and their changes are not in the "
        f"checkout, at the base:\n  {wip[:7]} wip: my branch"
    ) in err
    assert "made while prepare ran" not in err
    assert "put a branch on them" not in err
    assert "A commit was made" not in err
    assert _git(root, "rev-parse", "wip") == wip
    assert _git(root, "rev-parse", "HEAD") == base
    assert _on_branch(root) == "main"
    assert fake.writes() == []


def _example(root: Path, fake: Fake) -> str:
    """main's README.md already names the candidate's version, as an example
    on a line set_version.py doesn't touch (README.md has one for 2.1.0rc1)."""
    with (root / "README.md").open("a", encoding="utf-8", newline="\n") as readme:
        readme.write(f"\nA candidate gets only its own tag, such as `{RC}`.\n")
    _git(root, "commit", "-q", "-am", "docs: an example")
    _git(root, "push", "-q", str(fake.remote), "main")
    return _git(root, "rev-parse", "HEAD")


def test_a_commit_of_only_my_readme_change_is_not_taken_for_the_version(world, capsys):
    """During the tests the maintainer commits only their own README.md change
    (git add -p): the commit holds no more of the version than the base's
    example, so it is not named as holding it, and the pins set_version.py
    left uncommitted are named as still holding it."""
    root, fake = world
    base = _example(root, fake)
    mine = _git(root, "show", f"{base}:README.md") + "\nMore.\n"

    def commit_my_hunk() -> None:
        readme = root / "README.md"
        readme.write_text(
            readme.read_text(encoding="utf-8") + "More.\n",
            encoding="utf-8",
            newline="\n",
        )
        blob = (
            subprocess.run(
                ["git", "hash-object", "-w", "--stdin"],
                cwd=root,
                input=mine.encode(),  # as text, Windows would send CRLF
                capture_output=True,
                check=True,
            )
            .stdout.decode()
            .strip()
        )
        _git(root, "update-index", "--cacheinfo", f"100644,{blob},README.md")
        _git(root, "commit", "-q", "-m", "docs: more")

    fake.meanwhile["tests"] = commit_my_hunk
    assert _prepare(fake) == 1
    err = capsys.readouterr().err
    moved = _git(root, "rev-parse", "main")
    diff = _git(root, "diff", "--unified=0", base, moved, "--", "README.md")
    assert [line for line in diff.splitlines() if line.startswith(("+", "-"))][2:] == [
        "+More."
    ]
    assert f"op-mcp=={RC}" in _git(root, "diff", "HEAD", "--", "README.md")
    assert "README.md holds version" not in err
    assert (
        f"README.md changed after scripts/set_version.py wrote it: it still "
        f"holds version {RC} as well as that change"
    ) in err
    assert "(this shows what isn't committed):\n  git diff HEAD -- README.md" in err
    assert fake.writes() == []


def test_a_readme_restored_during_the_tests_is_not_named_holding(world, capsys):
    """README.md, restored to the base during the tests, still holds the
    base's example of the version: the undo doesn't name it as holding."""
    root, fake = world
    _example(root, fake)
    fake.meanwhile["tests"] = lambda: _git(root, "restore", "README.md")
    assert _prepare(fake) == 1
    err = capsys.readouterr().err
    assert _git(root, "status", "--porcelain") == ""
    assert "still holds version" not in err
    assert "The version is undone: the checkout is back at" in err


def test_a_commit_a_with_the_example_is_still_named_as_carrying_it(world, capsys):
    """`git commit -a` during the tests takes set_version.py's edits: README.md
    is named as holding the version at that commit, the base's example
    notwithstanding."""
    root, fake = world
    _example(root, fake)
    fake.meanwhile["tests"] = lambda: _git(root, "commit", "-q", "-am", "wip")
    assert _prepare(fake) == 1
    err = capsys.readouterr().err
    moved = _git(root, "rev-parse", "main")
    (carried,) = [line for line in err.splitlines() if "made meanwhile took" in line]
    assert "README.md" in carried
    assert f"version {RC} at {moved[:12]}: a commit made meanwhile took" in carried


@pytest.fixture
def prepared(world):
    root, fake = world
    assert _prepare(fake) == 0
    fake.log.clear()
    return root, fake


def test_publish_tags_releases_and_runs_in_the_safe_order(prepared, capsys):
    root, fake = prepared
    commit = _git(root, "rev-parse", "HEAD")
    notes = Path(_git(root, "rev-parse", "--show-toplevel")) / ".release" / RC
    assert _publish(fake) == 0
    assert fake.writes() == _publish_steps(commit, notes / "notes.published.md")
    assert fake.remote_has(f"refs/tags/{TAG}") == commit
    assert fake.releases == {TAG: True}
    out = capsys.readouterr().out
    assert "can't be undone" in out
    lease = f"--force-with-lease=refs/heads/rc/{RC}:{commit}"
    assert (
        f"Clean up the dry run's branch (the push refuses once it holds another "
        f"commit than {commit[:12]}): git push --no-follow-tags --no-signed "
        f"{lease} {URL} --delete rc/{RC}"
    ) in out
    assert f"https://github.com/{REPO}/actions/runs/2" in out
    assert (
        f"prepare's unit tests installed {RC} in this checkout's .venv: when you "
        f"leave the version commit, run {SYNC}"
    ) in out
    # Nothing is written before every check has run twice.
    first_write = fake.log.index(["git", "tag", "--no-sign", TAG, commit])
    dry_run_lookups = [
        c for c in fake.log[:first_write] if c[:3] == ["gh", "run", "list"]
    ]
    assert len(dry_run_lookups) == 2


@pytest.mark.parametrize("branch", ["theirs", "gone", "unreadable"])
def test_publish_names_the_cleanup_only_for_its_own_branch(prepared, branch, capsys):
    """The dry run passed, then rc/ was deleted and maybe prepared again by
    another checkout: publish goes on (the run tested this commit), but
    never says to delete another checkout's branch."""
    root, fake = prepared
    commit = _git(root, "rev-parse", "HEAD")
    run: Callable[[list[str], bool], tuple[int, str, str]] = fake
    if branch == "theirs":
        theirs = _git(
            root, "commit-tree", "-p", "HEAD^", "-m", "chore: theirs", "HEAD^{tree}"
        )
        _git(root, "push", "-q", "-f", str(fake.remote), f"{theirs}:refs/heads/rc/{RC}")
        fake(["gh", "workflow", "run", "release.yml", "--ref", f"rc/{RC}"], False)
        fake.runs[-1]["status"], fake.runs[-1]["conclusion"] = "in_progress", ""
    elif branch == "gone":
        _git(fake.remote, "update-ref", "-d", f"refs/heads/rc/{RC}")
    else:

        def unreachable(args: list[str], live: bool) -> tuple[int, str, str]:
            """GitHub can't be reached any more once the tag is out."""
            lookup = args[:2] == ["git", "ls-remote"] and any(
                a.startswith("refs/heads/rc/") for a in args
            )
            if lookup and fake.remote_has(f"refs/tags/{TAG}"):
                return 128, "", "fatal: unable to access: Could not resolve host"
            return fake(args, live)

        run = unreachable
    ctx = script.Context(
        run=run,
        ask=lambda _: RC,
        interactive=lambda: True,
        sleep=lambda _: None,
        polls=2,
    )
    assert script.main(["publish", RC], ctx) == 0
    out = capsys.readouterr().out
    assert fake.remote_has(f"refs/tags/{TAG}") == commit
    if branch == "theirs":
        assert f"rc/{RC} on GitHub holds {theirs[:12]} now" in out
        assert "leave that branch to it" in out
        assert "--delete" not in out
    elif branch == "gone":
        assert f"The dry run's branch rc/{RC} is gone already." in out
        assert "--delete" not in out
    else:
        assert f"Couldn't read rc/{RC} on GitHub" in out
        lease = f"--force-with-lease=refs/heads/rc/{RC}:{commit}"
        assert f"{lease} {URL} --delete rc/{RC}" in out


@pytest.mark.parametrize("answer", ["", "yes", "y", "2.0.0rc2", "v2.0.0rc1", None])
def test_publish_stops_unless_the_version_is_typed(prepared, answer, capsys):
    root, fake = prepared
    assert _publish(fake, answer) == 1
    assert "nothing was changed" in capsys.readouterr().out
    assert fake.writes() == []
    assert not fake.remote_has(f"refs/tags/{TAG}")
    assert _git(root, "tag", "--list", TAG) == ""


def test_publish_needs_a_terminal(prepared, capsys):
    _, fake = prepared
    assert _publish(fake, terminal=False) == 1
    assert "at a terminal" in capsys.readouterr().err
    assert fake.writes() == []


def _refused(fake: Fake, capsys, message: str) -> None:
    assert _publish(fake) == 1
    assert message in capsys.readouterr().err
    assert fake.writes() == []


def test_publish_refuses_a_dirty_tree(prepared, capsys):
    root, fake = prepared
    (root / "feature.txt").write_text("changed\n", encoding="utf-8", newline="\n")
    _refused(fake, capsys, "working tree has changes")


def test_publish_refuses_another_head(prepared, capsys):
    root, fake = prepared
    _git(root, "switch", "-q", "--detach", "HEAD^")
    _refused(fake, capsys, "not the prepared version commit")


def test_publish_refuses_a_commit_that_is_more_than_its_version(prepared, capsys):
    root, fake = prepared
    (root / "feature.txt").write_text("changed\n", encoding="utf-8", newline="\n")
    _git(root, "commit", "-q", "--amend", "-a", "--no-edit")
    state = root / ".release" / RC / "state.json"
    data = json.loads(state.read_text(encoding="utf-8"))
    data["commit"] = _git(root, "rev-parse", "HEAD")
    state.write_text(json.dumps(data), encoding="utf-8", newline="\n")
    base = data["base"]
    _refused(fake, capsys, f"not the base {base[:12]} plus scripts/set_version.py")


def test_publish_refuses_without_prepare(world, capsys):
    _, fake = world
    _refused(fake, capsys, "prepare 2.0.0rc1 in this checkout first")


@pytest.mark.parametrize(
    ("run", "message"),
    [
        (None, "No dry run of"),
        (("in_progress", ""), "hasn't finished yet"),
        (("completed", "failure"), "ended 'failure'"),
        (("completed", "cancelled"), "ended 'cancelled'"),
    ],
)
def test_publish_refuses_a_dry_run_that_did_not_pass(prepared, run, message, capsys):
    _, fake = prepared
    if run is None:
        fake.runs.clear()
    else:
        fake.runs[-1]["status"], fake.runs[-1]["conclusion"] = run
    _refused(fake, capsys, message)


@pytest.mark.parametrize("branch", ["elsewhere", "missing"])
def test_no_dry_run_and_the_rc_branch_not_on_the_commit(prepared, branch, capsys):
    """A dry run of the branch as it is would test another commit: the advice
    pushes the prepared one there first."""
    root, fake = prepared
    commit = _git(root, "rev-parse", "HEAD")
    fake.runs.clear()
    if branch == "elsewhere":
        fake.plant(f"refs/heads/rc/{RC}", _git(root, "rev-parse", "HEAD^"))
    else:
        _git(fake.remote, "update-ref", "-d", f"refs/heads/rc/{RC}")
    assert _publish(fake) == 1
    err = capsys.readouterr().err
    assert f"rc/{RC} on GitHub is " in err
    assert (
        f"git push --no-follow-tags --no-signed {URL} {commit}:refs/heads/rc/{RC}"
        in err
    )
    assert (f"--delete rc/{RC}" in err) == (branch == "elsewhere")
    # Another checkout's, maybe in use: deleting it is only a fallback.
    assert ("Only if nothing uses that branch" in err) == (branch == "elsewhere")
    assert f"gh workflow run release.yml --ref rc/{RC}" in err
    assert fake.writes() == []


def test_publish_reads_the_latest_dry_run(prepared, capsys):
    _, fake = prepared
    later = dict(fake.runs[-1], databaseId=9, conclusion="failure")
    fake.runs.append(later)
    _refused(fake, capsys, "ended 'failure'")


@pytest.mark.parametrize(
    ("existing", "message"),
    [
        ("tag", f"The tag {TAG} exists already"),
        ("release", f"A GitHub release for {TAG} exists already"),
        ("final tag", "v2.0.0 exists"),
        ("final release", "v2.0.0 exists"),
    ],
)
def test_publish_refuses_an_existing_tag_or_release(
    prepared, existing, message, capsys
):
    _, fake = prepared
    match existing:
        case "tag":
            fake.tags.add(TAG)
        case "release":
            fake.releases[TAG] = True
        case "final tag":
            fake.tags.add("v2.0.0")
        case "final release":
            fake.releases["v2.0.0"] = True
    _refused(fake, capsys, message)


def test_publish_refuses_a_releasable_change_on_main(prepared, capsys):
    root, fake = prepared
    _push_main(fake, root, "fix: a later fix")
    _refused(fake, capsys, "main has releasable changes since the base")


def test_publish_allows_changes_that_make_no_release(prepared):
    root, fake = prepared
    _push_main(fake, root, "docs: a later note")
    _push_main(fake, root, "test: a later test")
    assert _publish(fake) == 0


def test_publish_checks_again_after_the_answer(prepared, capsys):
    """A change that lands while the maintainer reads stops the publish."""
    root, fake = prepared

    def ask(prompt: str) -> str:
        _push_main(fake, root, "feat: landed meanwhile")
        return RC

    ctx = _ctx(fake)
    ctx.ask = ask
    assert script.main(["publish", RC], ctx) == 1
    assert "main has releasable changes" in capsys.readouterr().err
    assert fake.writes() == []


def test_the_release_gets_the_notes_shown(prepared, capsys):
    root, fake = prepared
    notes = (root / ".release" / RC / "notes.md").read_text(encoding="utf-8")
    assert _publish(fake) == 0
    assert fake.release_notes == {TAG: notes}
    out = capsys.readouterr().out
    assert all(f"  | {line}" in out for line in notes.splitlines() if line)


def test_notes_edited_while_asked_stop_the_publish(prepared, capsys):
    """The maintainer confirms the notes shown: other text is never released."""
    root, fake = prepared

    def ask(prompt: str) -> str:
        (root / ".release" / RC / "notes.md").write_text(
            "Never shown.\n", encoding="utf-8", newline="\n"
        )
        return RC

    ctx = _ctx(fake)
    ctx.ask = ask
    assert script.main(["publish", RC], ctx) == 1
    assert "Something changed while you were asked" in capsys.readouterr().err
    assert fake.writes() == []


@pytest.mark.parametrize("placeholder", [script.NO_CHANGE, script.NOT_IN_CLONE])
def test_publish_refuses_the_drafts_placeholders(prepared, placeholder, capsys):
    root, fake = prepared
    notes = root / ".release" / RC / "notes.md"
    notes.write_text(
        f"{notes.read_text(encoding='utf-8')}\n- ({placeholder} ...)\n",
        encoding="utf-8",
        newline="\n",
    )
    _refused(fake, capsys, "still hold the draft's placeholder")


def test_the_draft_says_its_placeholders(world):
    """The strings publish looks for are the ones the draft writes."""
    root, fake = world
    _git(root, "tag", "-d", f"v{BASE}")
    assert _prepare(fake) == 0
    assert script.NOT_IN_CLONE in (root / ".release" / RC / "notes.md").read_text(
        encoding="utf-8"
    )


def test_a_failed_tag_push_leaves_nothing_behind(prepared, capsys):
    root, fake = prepared
    fake.fail.add("tag push")
    assert _publish(fake) == 1
    err = capsys.readouterr().err
    assert "Pushing the tag failed" in err
    assert _git(root, "tag", "--list", TAG) == ""
    assert not [c for c in fake.log if c[:2] in (["gh", "release"], ["gh", "workflow"])]


@pytest.mark.parametrize("took_effect", [False, True])
def test_a_failed_release_after_the_tag_push_says_check_it_first(
    prepared, took_effect, capsys
):
    """gh can exit non-zero after GitHub created the draft: the advice
    checks for it before creating it again."""
    _, fake = prepared
    (fake.fail_after if took_effect else fake.fail).add("release create")
    assert _publish(fake) == 1
    err = capsys.readouterr().err
    assert "gh release create failed after the tag was pushed" in err
    assert "the step may have happened all the same" in err
    check = err.index(f"Check whether the release exists (gh release view {TAG}")
    create = err.index("if not, create it:\n  gh release create v2.0.0rc1 --verify-tag")
    start = err.index(
        f"Then start the workflow:\n  gh workflow run release.yml --ref {TAG} -R {REPO}"
    )
    assert check < create < start
    assert "Running publish again is safe" in err
    assert not [c for c in fake.log if c[:3] == ["gh", "workflow", "run"]]
    assert (TAG in fake.releases) == took_effect


@pytest.mark.parametrize("took_effect", [False, True])
def test_a_failed_dispatch_after_the_tag_push_says_check_for_a_run_first(
    prepared, took_effect, capsys
):
    """gh can exit non-zero after GitHub started the run: a second one on
    the tag would publish it too, so the advice looks for it first, and
    publish run again starts none."""
    _, fake = prepared
    (fake.fail_after if took_effect else fake.fail).add("workflow run")
    assert _publish(fake) == 1
    err = capsys.readouterr().err
    assert "gh workflow run failed after the tag was pushed" in err
    check = err.index(
        f"Check whether a run started (gh run list --workflow release.yml "
        f"--branch {TAG} -R {REPO})"
    )
    start = err.index(
        f"if not, start it:\n  gh workflow run release.yml --ref {TAG} -R {REPO}"
    )
    assert check < start
    assert "Running publish again is safe" in err
    assert "gh release create" not in err
    on_tag = [run for run in fake.runs if run["headBranch"] == TAG]
    assert len(on_tag) == int(took_effect)
    if took_effect:
        fake.fail_after.clear()
        again = _publish_again(fake, capsys)
        assert f"gh workflow run release.yml --ref {TAG}" not in again


def test_a_failed_tag_push_says_publish_can_run_again(prepared, capsys):
    _, fake = prepared
    fake.fail.add("tag push")
    assert _publish(fake) == 1
    err = capsys.readouterr().err
    assert "GitHub doesn't have the tag: nothing was published" in err
    assert "run publish again" in err
    assert "gh release create" not in err
    fake.fail.clear()
    assert _publish(fake) == 0


def test_a_tag_push_beaten_by_another_tag_runs_nothing_on_it(prepared, capsys):
    """Another checkout pushed the same tag, on another commit, after the
    checks: following the advice must not publish what this run never
    checked."""
    root, fake = prepared
    base = _git(root, "rev-parse", "HEAD^")
    fake.before_tag_push = lambda: fake.plant(f"refs/tags/{TAG}", base)
    assert _publish(fake) == 1
    err = capsys.readouterr().err
    assert f"GitHub has {TAG} on {base[:12]}, not on the prepared commit" in err
    assert "gh release create" not in err
    assert "gh workflow run" not in err
    assert not [c for c in fake.log if c[:2] in (["gh", "release"], ["gh", "workflow"])]


def test_a_tag_push_that_failed_but_arrived_names_what_remains(prepared, capsys):
    root, fake = prepared
    commit = _git(root, "rev-parse", "HEAD")
    fake.before_tag_push = lambda: fake.plant(f"refs/tags/{TAG}", commit)
    fake.fail.add("tag push")
    assert _publish(fake) == 1
    err = capsys.readouterr().err
    assert "the push went through" in err
    assert f"gh release create {TAG} --verify-tag" in err
    assert f"gh workflow run release.yml --ref {TAG} -R {REPO}" in err


@pytest.mark.parametrize("failed", ["release create", "workflow run", None])
def test_publish_again_after_the_tag_push_names_what_remains(prepared, failed, capsys):
    """Not a new number: the candidate's tag is on the prepared commit, so
    what remains is at most its release and its run."""
    _, fake = prepared
    if failed:
        fake.fail.add(failed)
    assert _publish(fake) == (1 if failed else 0)
    if failed is None:
        fake.releases[TAG] = False  # the run made it public
    fake.fail.clear()
    capsys.readouterr()
    fake.log.clear()

    assert _publish(fake) == 1
    err = capsys.readouterr().err
    assert "make the next candidate number" not in err
    assert ("finish this one by hand" in err) == (failed is not None)
    assert ("gh release create" in err) == (failed == "release create")
    assert ("gh workflow run" in err) == (failed is not None)
    if failed is None:
        assert "Its release is published" in err
        assert "nothing remains" in err
    else:
        assert "GitHub can take a few seconds to list a run" in err
    assert fake.writes() == []


def _publish_again(fake: Fake, capsys) -> str:
    capsys.readouterr()
    fake.log.clear()
    assert _publish(fake) == 1
    assert fake.writes() == []
    return capsys.readouterr().err


def test_publish_again_while_the_run_is_in_progress_waits(prepared, capsys):
    """A second run on the tag would publish it a second time, in parallel."""
    _, fake = prepared
    fake.dispatched = ("in_progress", "")
    assert _publish(fake) == 0
    err = _publish_again(fake, capsys)
    assert f"A Release run on it is in progress: https://github.com/{REPO}" in err
    assert "start no other" in err
    assert "gh workflow run" not in err
    assert "gh release create" not in err


def test_publish_again_after_a_failed_run_re_runs_its_jobs(prepared, capsys):
    _, fake = prepared
    fake.dispatched = ("completed", "failure")
    assert _publish(fake) == 0
    err = _publish_again(fake, capsys)
    assert "ended 'failure'" in err
    assert '"Releasing", step 6' in err
    assert f"  gh run rerun 2 --failed -R {REPO}" in err
    assert "gh workflow run" not in err


def test_publish_again_when_the_runs_cant_be_listed(prepared, capsys):
    """Unknown is not "no run": the workflow is started only once a run
    listing shows none."""
    _, fake = prepared
    fake.dispatched = ("in_progress", "")
    assert _publish(fake) == 0
    fake.fail.add("run list")
    err = _publish_again(fake, capsys)
    assert "can't tell whether the Release workflow runs on the tag" in err
    assert f"Start it only if gh run list --workflow release.yml --branch {TAG}" in err
    assert "Run what remains" not in err
    assert "gh release create" not in err


@pytest.mark.parametrize("draft", [True, False])
@pytest.mark.parametrize("later", ["v2.0.0rc2", "v2.0.0", "final release"])
def test_a_tag_left_behind_is_never_finished_after_a_later_one(
    prepared, later, draft, capsys
):
    """rc1's publish stopped after its tag push, then rc2 or the final was
    made: finishing rc1 now would publish it after them."""
    root, fake = prepared
    fake.plant(f"refs/tags/{TAG}", _git(root, "rev-parse", "HEAD"))
    if draft:
        fake.releases[TAG] = True
    if later == "final release":
        fake.releases["v2.0.0"] = False
        later = "v2.0.0"
    else:
        fake.tags.add(later)
    err = _publish_again(fake, capsys)
    assert f"But {later} exists already: don't finish {TAG}" in err
    assert "Leave its tag without a release" in err
    assert (f"gh release delete {TAG} -R {REPO}" in err) == draft
    assert "gh release create" not in err
    assert "gh workflow run" not in err


@pytest.mark.parametrize("listed", [True, False])
def test_a_run_left_behind_after_a_later_one_is_cancelled_not_awaited(
    prepared, listed, capsys
):
    """It needs only the draft to publish rc1, after rc2: waiting for it
    would let it, so the advice cancels it before deleting the draft."""
    _, fake = prepared
    fake.dispatched = ("in_progress", "")
    fake.fail.add("workflow run")
    assert _publish(fake) == 1  # the tag and the draft, no run started
    fake.fail.clear()
    fake(_workflow(TAG), False)  # started by hand: run 2, in progress
    fake.tags.add("v2.0.0rc2")
    if not listed:
        fake.fail.add("run list")
    err = _publish_again(fake, capsys)
    assert f"But v2.0.0rc2 exists already: don't finish {TAG}" in err
    delete = err.index(f"  gh release delete {TAG} -R {REPO}")
    if listed:
        assert f"publish {TAG} after v2.0.0rc2. Cancel it" in err
        assert err.index(f"  gh run cancel 2 -R {REPO}") < delete
    else:
        assert "can't tell whether a Release run on the tag is in progress" in err
        assert err.index(f"gh run cancel <run id> -R {REPO}") < delete
    assert "gh workflow run" not in err


def _workflow(ref: str) -> list[str]:
    return ["gh", "workflow", "run", "release.yml", "--ref", ref, "-R", REPO]


def test_publish_again_when_the_tags_commit_cant_be_read(prepared, capsys):
    """It may be this candidate's own tag: no new number, no deleted draft,
    on a failed read."""
    root, fake = prepared
    commit = _git(root, "rev-parse", "HEAD")
    fake.fail.add("release create")
    assert _publish(fake) == 1
    fake.fail = {"tag lookup"}
    fake.releases[TAG] = True
    err = _publish_again(fake, capsys)
    assert "couldn't read which commit it is on. Run publish again" in err
    assert (
        f"On {commit}, an earlier publish pushed it (don't make a new number or "
        "delete its draft release)."
    ) in err
    assert "make the next candidate number" not in err
    assert "gh release delete" not in err


def _cancel_before_delete(err: str) -> None:
    """The draft is deleted only after any run on the tag is cancelled: it
    would publish the candidate after the final or a higher one."""
    cancel = err.index(f"(gh run cancel <run id> -R {REPO})")
    assert f"gh run list --workflow release.yml --branch {TAG} -R {REPO}" in err
    assert cancel < err.index(f"  gh release delete {TAG} -R {REPO}")


@pytest.mark.parametrize(
    ("later", "advice"),
    [
        (
            "v2.0.0rc2",
            "the number is spent, and v2.0.0rc2 exists too, and a candidate "
            "number is never used after a higher one: make 2.0.0rc3 instead",
        ),
        (
            "v2.0.0",
            "the number is spent, and v2.0.0 exists too: a release candidate "
            "comes before its final release, never after, so no candidate of "
            "2.0.0 is left to make",
        ),
        (
            "final release",
            "the number is spent, and v2.0.0 exists too: a release candidate "
            "comes before its final release, never after, so no candidate of "
            "2.0.0 is left to make",
        ),
        (
            "unlisted",
            "the next candidate needs a new number, above any higher "
            "candidate of 2.0.0, and none is left once v2.0.0 exists",
        ),
        (
            "final unlisted",
            "the next candidate needs a new number, above any higher "
            "candidate of 2.0.0, and none is left once v2.0.0 exists",
        ),
    ],
)
def test_an_unread_tag_takes_laters_order_for_either_commit(
    prepared, later, advice, capsys
):
    """The tag's commit couldn't be read, and the final or a higher candidate
    exists, or couldn't be looked up: the "another commit" case never
    suggests a number that would be refused in turn, and the "prepared
    commit" case gives publish's own answer for it (the draft deleted once
    no run on the tag is in progress), or the rule when GitHub couldn't
    say."""
    root, fake = prepared
    commit = _git(root, "rev-parse", "HEAD")
    fake.fail.add("release create")
    assert _publish(fake) == 1
    fake.fail = {"tag lookup"}
    fake.releases[TAG] = True
    match later:
        case "final release":
            fake.releases["v2.0.0"] = False
            later = "v2.0.0"
        case "unlisted":
            fake.fail.add("rc list")
        case "final unlisted":
            fake.fail.add("final lookup")
        case _:
            fake.tags.add(later)
    err = _publish_again(fake, capsys)
    assert "couldn't read which commit it is on. Run publish again" in err
    assert f"On another commit, {advice}." in err
    assert "the next candidate needs a new number." not in err
    assert "make the next candidate number" not in err
    assert "Could not tell whether tag v2.0.0 exists" not in err
    mine = f"On {commit}, an earlier publish pushed it"
    if later.startswith("v"):
        assert f"{mine}, but {later} exists already: don't finish it" in err
        assert f"it would publish {TAG} after {later}" in err
    else:
        # GitHub couldn't say what exists: the rule, never a number, and
        # running publish again stays the first advice.
        assert (
            f"{mine}: don't make a new number for it. Finish it only if neither "
            "v2.0.0 nor a higher candidate of 2.0.0 exists"
        ) in err
        assert f"it would publish {TAG} after v2.0.0 or that candidate" in err
        assert not re.search(r"2\.0\.0rc[2-9]", err)
        assert err.index("Run publish again") < err.index("On another commit")
    assert "Leave its tag without a release" in err or "leave its tag" in err
    _cancel_before_delete(err)


@pytest.mark.parametrize("later", ["v2.0.0rc2", "v2.0.0", "unlisted", None])
def test_an_unread_tag_whose_release_is_published_deletes_nothing(
    prepared, later, capsys
):
    """The tag's commit couldn't be read, and the candidate's release is
    published: on the prepared commit nothing remains, as publish says when
    it can read the tag, whatever came after it. No release is named for
    deletion, no run for cancelling."""
    root, fake = prepared
    commit = _git(root, "rev-parse", "HEAD")
    assert _publish(fake) == 0
    fake.releases[TAG] = False  # the Release run published it
    if later == "unlisted":
        fake.fail.add("rc list")
    elif later:
        fake.tags.add(later)
    if later and later != "unlisted":
        assert "Its release is published" in _publish_again(fake, capsys)
    fake.fail.add("tag lookup")
    err = _publish_again(fake, capsys)
    assert "couldn't read which commit it is on. Run publish again" in err
    assert (
        f"On {commit}, an earlier publish pushed it, and its release is "
        f"published (gh release view {TAG} -R {REPO}): nothing remains."
    ) in err
    assert "gh release delete" not in err
    assert "gh run cancel" not in err


@pytest.mark.parametrize("later", ["v2.0.0rc2", "unlisted"])
def test_an_unread_tag_without_a_release_deletes_nothing(prepared, later, capsys):
    """The tag's commit couldn't be read, and the candidate's tag has no
    release: after a higher candidate or the final, it is left without one,
    and no draft is named for deletion."""
    root, fake = prepared
    commit = _git(root, "rev-parse", "HEAD")
    fake.fail.add("release create")
    assert _publish(fake) == 1
    fake.fail = {"tag lookup"}
    if later == "unlisted":
        fake.fail.add("rc list")
    else:
        fake.tags.add(later)
    err = _publish_again(fake, capsys)
    assert f"On {commit}, an earlier publish pushed it" in err
    assert "without a release (it has none)." in err
    assert "gh release delete" not in err
    assert "gh run cancel" not in err


def test_an_unread_tag_and_no_release_without_a_later_one(prepared, capsys):
    root, fake = prepared
    commit = _git(root, "rev-parse", "HEAD")
    fake.fail.add("release create")
    assert _publish(fake) == 1
    fake.fail = {"tag lookup"}
    err = _publish_again(fake, capsys)
    assert (
        f"On {commit}, an earlier publish pushed it (don't make a new number)." in err
    )
    assert "delete" not in err


@pytest.mark.parametrize("later", ["v2.0.0rc2", "unlisted"])
def test_an_unread_tag_whose_release_cant_be_listed_deletes_only_a_draft(
    prepared, later, capsys
):
    """The tag's commit couldn't be read, nor its release listed: the cancel
    and the delete hold only if the release shows as a draft; a published
    one is left."""
    root, fake = prepared
    assert _publish(fake) == 0
    fake.fail = {"tag lookup", "rc release lookup"}
    if later == "unlisted":
        fake.fail.add("rc list")
    else:
        fake.tags.add(later)
    err = _publish_again(fake, capsys)
    draft = err.index(
        f"Its release couldn't be listed either: only if gh release view {TAG} "
        f"-R {REPO} shows it as a draft, cancel any Release run"
    )
    _cancel_before_delete(err)
    assert draft < err.index(f"  gh release delete {TAG} -R {REPO}")
    assert (
        "If it shows it published, or no release, nothing remains to delete: leave it."
    ) in err


def test_an_unread_tag_with_a_run_in_progress_after_the_final_cancels_it(
    prepared, capsys
):
    """The same advice as when the tag's commit can be read: the run in
    progress would publish rc1 after the final, so it is cancelled before
    the draft is deleted, never kept."""
    root, fake = prepared
    commit = _git(root, "rev-parse", "HEAD")
    fake.dispatched = ("in_progress", "")
    assert _publish(fake) == 0  # the tag, the draft, run 2 in progress
    fake.releases["v2.0.0"] = False
    readable = _publish_again(fake, capsys)
    assert f"  gh run cancel 2 -R {REPO}" in readable
    fake.fail = {"tag lookup"}
    err = _publish_again(fake, capsys)
    assert f"On {commit}, an earlier publish pushed it, but v2.0.0 exists" in err
    assert "don't make a new number or delete its draft release" not in err
    _cancel_before_delete(err)


def test_a_remote_tag_on_another_commit_needs_the_next_number(prepared, capsys):
    root, fake = prepared
    fake.plant(f"refs/tags/{TAG}", _git(root, "rev-parse", "HEAD^"))
    assert _publish(fake) == 1
    err = capsys.readouterr().err
    assert "make the next candidate number" in err
    assert f"gh release delete {TAG} -R {REPO}" in err
    assert fake.writes() == []


@pytest.mark.parametrize(
    ("later", "advice"),
    [
        ("v2.0.0rc2", "make 2.0.0rc3 instead"),
        ("v2.0.0", "no candidate of 2.0.0 is left to make"),
        ("final release", "no candidate of 2.0.0 is left to make"),
        ("both", "no candidate of 2.0.0 is left to make"),
    ],
)
@pytest.mark.parametrize("command", ["prepare", "publish"])
def test_a_spent_tag_never_suggests_a_number_after_a_later_one(
    prepared, command, later, advice, capsys
):
    """The candidate's tag is on another commit, and the final or a higher
    candidate exists too: the refusal takes _later's order, final first, and
    never suggests a number that would be refused in turn."""
    root, fake = prepared
    fake.plant(f"refs/tags/{TAG}", _git(root, "rev-parse", "HEAD^"))
    match later:
        case "final release":
            fake.releases["v2.0.0"] = False
        case "both":
            fake.tags |= {"v2.0.0rc2", "v2.0.0"}
        case _:
            fake.tags.add(later)
    if command == "prepare":
        _git(root, "switch", "-q", "--detach", "HEAD^")
        _git(fake.remote, "update-ref", "-d", f"refs/heads/rc/{RC}")
        fake.log.clear()
        assert _prepare(fake) == 1
    else:
        assert _publish(fake) == 1
    err = capsys.readouterr().err
    assert f"The tag {TAG} exists already" in err
    assert advice in err
    assert "make the next candidate number" not in err
    if advice.startswith("no candidate"):
        assert "make 2.0.0rc" not in err
    assert f"gh release delete {TAG} -R {REPO}" in err
    assert fake.writes() == []


@pytest.mark.parametrize(
    ("later", "advice"),
    [
        ("v2.0.0rc2", "make 2.0.0rc3 instead"),
        ("v2.0.0", "no candidate of 2.0.0 is left to make"),
        ("final release", "no candidate of 2.0.0 is left to make"),
        ("both", "no candidate of 2.0.0 is left to make"),
    ],
)
@pytest.mark.parametrize("command", ["prepare", "publish"])
def test_a_spent_release_never_suggests_a_number_after_a_later_one(
    prepared, command, later, advice, capsys
):
    """A GitHub release for the candidate's tag exists, without the tag, and
    the final or a higher candidate exists too: the refusal takes _later's
    order, as for the tag."""
    root, fake = prepared
    fake.releases[TAG] = True
    match later:
        case "final release":
            fake.releases["v2.0.0"] = False
        case "both":
            fake.tags |= {"v2.0.0rc2", "v2.0.0"}
        case _:
            fake.tags.add(later)
    if command == "prepare":
        _git(root, "switch", "-q", "--detach", "HEAD^")
        _git(fake.remote, "update-ref", "-d", f"refs/heads/rc/{RC}")
        fake.log.clear()
        assert _prepare(fake) == 1
    else:
        assert _publish(fake) == 1
    err = capsys.readouterr().err
    shown = "v2.0.0rc2" if later == "v2.0.0rc2" else "v2.0.0"
    assert f"A GitHub release for {TAG} exists already. {shown} exists too" in err
    assert advice in err
    assert "make the next candidate number" not in err
    if advice.startswith("no candidate"):
        assert "make 2.0.0rc" not in err
        assert "delete it first" not in err
    else:
        assert "delete it first" in err
    assert f"gh release delete {TAG} -R {REPO}" in err
    assert fake.writes() == []


def test_ctrl_c_at_the_prompt_stops(prepared, capsys):
    _, fake = prepared
    ctx = _ctx(fake)

    def ask(prompt: str) -> str:
        raise KeyboardInterrupt

    ctx.ask = ask
    assert script.main(["publish", RC], ctx) == 1
    assert "Stopped: nothing was changed." in capsys.readouterr().out
    assert fake.writes() == []


@pytest.mark.parametrize(
    ("step", "named", "check"),
    [
        ("tag push", ["gh release create", "gh workflow run"], "git ls-remote"),
        ("release create", ["gh release create", "gh workflow run"], "gh release view"),
        ("workflow run", ["gh workflow run"], "gh run list"),
    ],
)
def test_ctrl_c_after_the_tag_names_what_remains(prepared, step, named, check, capsys):
    """subprocess.run raises KeyboardInterrupt once it has stopped the child:
    the step may or may not have happened, so the advice says how to tell."""
    _, fake = prepared
    fake.interrupt.add(step)
    assert _publish(fake) == 130
    err = capsys.readouterr().err
    for command in ("gh release create", "gh workflow run"):
        assert (command in err) == (command in named), command
    assert check in err
    assert "interrupted" in err
    if step == "release create":
        create, then = (
            err.index("create it:\n  gh release create"),
            err.index("Then start the workflow:\n  gh workflow run"),
        )
        assert create < then


def test_ctrl_c_during_the_tag_push_can_be_run_again(prepared):
    _, fake = prepared
    fake.interrupt.add("tag push")
    assert _publish(fake) == 130
    fake.interrupt.clear()
    assert _publish(fake) == 0


def test_publish_takes_a_tag_left_in_this_clone_on_the_commit(prepared):
    """After a failed push, a tag on the commit itself is reused."""
    root, fake = prepared
    _git(root, "tag", TAG)
    assert _publish(fake) == 0
    assert not [c for c in fake.log if c[:2] == ["git", "tag"] and TAG in c]


def test_publish_refuses_a_local_tag_elsewhere(prepared, capsys):
    root, fake = prepared
    _git(root, "tag", TAG, "HEAD^")
    _refused(fake, capsys, f"git tag -d {TAG}")


# --- every push names the repository -------------------------------------------


def test_every_push_and_fetch_names_the_repository_url(prepared):
    root, fake = prepared
    _push_main(fake, root, "docs: a note")
    fake.log.clear()
    assert _publish(fake) == 0
    remote = [c for c in fake.log if c[:2] in (["git", "push"], ["git", "fetch"])]
    assert remote
    for command in remote:
        assert URL in command, command
        assert not {"origin", "fork", "upstream"} & set(command), command


def test_prepare_pushes_name_the_repository_url(world):
    _, fake = world
    assert _prepare(fake) == 0
    remote = [c for c in fake.log if c[:2] in (["git", "push"], ["git", "fetch"])]
    assert len(remote) == 2
    assert all(URL in command for command in remote)


def test_pushes_send_only_their_ref_and_the_tag_stays_lightweight(world, monkeypatch):
    """A user's push.followTags would also send the local annotated tags in
    the pushed history (a v* tag can never be deleted from GitHub),
    push.gpgSign would fail every push (GitHub, like the bare repository
    here, takes no signed pushes), and tag.gpgSign would make `git tag` ask
    an editor for a message."""
    root, fake = world
    _git(root, "tag", "-a", "-m", "stray", "v0.0.1", "HEAD^")
    _git(root, "tag", "-a", "-m", "stray", "stray-head", "HEAD")
    config = Path(os.environ["GIT_CONFIG_GLOBAL"])
    config.write_text(
        config.read_text(encoding="utf-8").replace("[tag]\n\tgpgsign = false\n", "")
        + "[push]\n\tfollowTags = true\n\tgpgSign = true\n[tag]\n\tgpgSign = true\n",
        encoding="utf-8",
        newline="\n",
    )
    monkeypatch.setenv("GIT_EDITOR", "false")
    before = set(_git(fake.remote, "for-each-ref", "--format=%(refname)").split())

    assert _prepare(fake) == 0
    assert _publish(fake) == 0

    after = set(_git(fake.remote, "for-each-ref", "--format=%(refname)").split())
    assert after - before == {f"refs/heads/rc/{RC}", f"refs/tags/{TAG}"}
    assert _git(fake.remote, "cat-file", "-t", f"refs/tags/{TAG}") == "commit"


# --- the repository's own setup --------------------------------------------------


def test_the_state_is_git_ignored():
    done = subprocess.run(
        ["git", "check-ignore", "-q", f".release/{RC}/notes.md"],
        cwd=ROOT,
        check=False,
    )
    assert done.returncode == 0


def test_the_script_names_the_repository_by_its_url():
    text = (ROOT / "scripts" / "release_candidate.py").read_text(encoding="utf-8")
    assert script.REPO_URL == URL
    assert not re.search(r'"(?:origin|fork|upstream)"', text)


# --- the guide to the person's part (#566) ------------------------------------


def _guides(fake: Fake) -> list[str]:
    return [body for bodies in fake.comments.values() for body in bodies]


def test_prepare_posts_the_guide_on_the_plan(planned, capsys):
    root, fake = planned
    assert _prepare(fake) == 0
    (issue,) = fake.issues
    bodies = fake.comments[issue["url"]]
    # The full guide is longer than one comment holds.
    assert all(b.startswith(f"<!-- op-mcp-rc-guide {RC} -->") for b in bodies)
    body = "".join(bodies)
    # 2.0.0 is no patch release: the full guide, every run.
    assert "the full guide" in body and "Run F" in body
    assert f"releases/download/v{RC}/op-mcp.mcpb" in body
    assert f"over {BASE}" in body  # the last release, from GitHub's tags
    assert "<project ID>" in body  # the numbers come with the client check
    assert "{{" not in body
    out = capsys.readouterr().out
    assert f"The guide (full): {issue['url']}#issuecomment-1" in out
    assert "Its Part 4, the checks of what changed, isn't written" in out
    state = root / ".release" / RC
    assert "not written" in (state / "what-changed.md").read_text(encoding="utf-8")
    assert (state / "guide.url").read_text(encoding="utf-8").startswith(issue["url"])


def test_a_second_run_posts_no_second_guide(planned):
    root, fake = planned
    assert _prepare(fake) == 0
    once = _guides(fake)
    (state := root / ".release" / RC / "guide.url").unlink()
    plan = fake.issues[0]["url"]
    commit = _git(root, "rev-parse", "HEAD")
    summary = script._post_guide(_ctx(fake), script.candidate(RC, root), plan, commit)
    assert summary == f"The guide is on the test plan already: {plan}"
    assert _guides(fake) == once
    assert not state.exists()


@pytest.mark.parametrize("how", ["fail", "interrupt"])
def test_a_guide_that_cant_be_posted_keeps_the_candidate(planned, how, capsys):
    root, fake = planned
    getattr(fake, how).add("issue comment")
    assert _prepare(fake) == 0
    assert _guides(fake) == []
    out = capsys.readouterr().out
    assert "The guide isn't posted: " in out
    assert f"scripts/release_candidate.py guide {RC} --post" in out
    assert f"Prepared {RC}" in out


def test_a_failed_comment_lookup_posts_nothing(planned, capsys):
    _, fake = planned
    fake.fail.add("issue view")
    assert _prepare(fake) == 0
    assert _guides(fake) == []
    assert "The guide isn't posted: Reading the plan's comments failed" in (
        capsys.readouterr().out
    )


def test_the_guide_command_posts_it_again(planned, capsys):
    root, fake = planned
    assert _prepare(fake) == 0
    capsys.readouterr()
    ctx = _ctx(fake)
    before = len(_guides(fake))
    assert script.guide_command(RC, ctx, root, "short", post=True) == 0
    *earlier, last = _guides(fake)
    assert len(earlier) == before
    assert "the short plan" in last and "as asked for" in last
    # Every earlier comment points to the new one, whatever their number (#625).
    new = f"{fake.issues[0]['url']}#issuecomment-{before + 1}"
    assert all(f"use the guide posted again, at {new}" in body for body in earlier)
    assert capsys.readouterr().out.count("Marked as replaced: ") == before
    marker = f"<!-- op-mcp-rc-guide {RC} -->"
    assert [marker in body for body in _guides(fake)] == [False] * before + [True]


def test_without_a_plan_no_guide_is_posted(world, capsys):
    """No template, so no plan: nothing to post the guide on."""
    _, fake = world
    assert _prepare(fake) == 0
    assert fake.comments == {}
    assert "Posting the guide" not in capsys.readouterr().out


# --- the test and guide commands, from the command line (#566, PR #607) ------

LAN = "10.77.23.9"  # an address no template names
SEEDED = {
    "url": f"http://{LAN}:8080",
    "address": LAN,
    "image": "openproject/openproject:18.0.2",
    "openproject_version": "18.0.2",
    "project_id": 3,
    "target_project_id": 4,
    "entry_id": 5,
    "wp_id": 38,
    "dana_id": 5,
    "eli_id": 6,
    "finn_id": 7,
}


def _guide(fake: Fake, *args: str) -> int:
    return script.main(["guide", RC, *args], _ctx(fake))


def test_test_hands_over_to_the_checks(capsys):
    """C1: `release_candidate.py test` is the checks script's own command."""
    with pytest.raises(SystemExit) as stopped:
        script.main(["test", "--help"])
    assert stopped.value.code == 0
    out = capsys.readouterr().out
    assert "--only" in out and "--post" in out and "--address" in out


def test_the_guide_posted_from_the_command_line_names_no_network_address(
    planned, capsys
):
    """C1: with the client check's numbers, the posted copy is rendered again
    without the address; the local copy keeps it."""
    root, fake = planned
    assert _prepare(fake) == 0
    folder = root / ".release" / RC
    (folder / "client-check.json").write_text(
        json.dumps(SEEDED), encoding="utf-8", newline="\n"
    )
    assert _guide(fake, "--post") == 0
    (issue,) = fake.issues
    marker = f"<!-- op-mcp-rc-guide {RC} -->"
    posted = "".join(b for b in fake.comments[issue["url"]] if b.startswith(marker))
    assert LAN not in posted and "http://<address>:8080" in posted
    assert "news of project 3" in posted  # the numbers themselves are shown
    assert LAN in (folder / "guide.md").read_text(encoding="utf-8")


def test_without_the_tag_the_guide_takes_the_prepared_commit(planned, capsys):
    """C1: before publish, the tag isn't there: prepare's state names the
    commit; without either, it refuses."""
    root, fake = planned
    assert _prepare(fake) == 0
    assert not fake.remote_has(f"refs/tags/{TAG}")
    assert _guide(fake) == 0
    assert (root / ".release" / RC / "guide.md").is_file()
    script.candidate(RC, root).state.unlink()
    capsys.readouterr()
    assert _guide(fake) == 1
    assert f"Neither the tag {TAG} nor a prepared {RC}" in capsys.readouterr().err


def test_the_guide_without_a_template_is_refused(world, capsys):
    _, fake = world
    assert _prepare(fake) == 0
    capsys.readouterr()
    assert _guide(fake, "--post") == 1
    assert "No test-plan template" in capsys.readouterr().err
    assert fake.comments == {}


def test_the_guide_without_its_plan_is_refused(planned, capsys):
    root, fake = planned
    assert _prepare(fake) == 0
    (root / ".release" / RC / "test-plan.url").unlink()
    fake.issues.clear()
    fake.comments.clear()
    capsys.readouterr()
    assert _guide(fake, "--post") == 1
    assert "No issue titled" in capsys.readouterr().err
    assert fake.comments == {}


def test_two_plans_of_one_title_are_refused(planned, capsys):
    """S6: never one picked at random: --issue names it."""
    root, fake = planned
    assert _prepare(fake) == 0
    (root / ".release" / RC / "test-plan.url").unlink()
    (plan,) = fake.issues
    fake.issues.append({**plan, "number": 990, "url": f"{plan['url']}0"})
    before = _guides(fake)
    capsys.readouterr()
    assert _guide(fake, "--post") == 1
    assert "--issue" in capsys.readouterr().err
    assert _guides(fake) == before


def test_the_guide_goes_on_the_issue_named_only_if_it_is_the_plan(planned, capsys):
    """S6: --issue is checked against the plan's title, as test's is."""
    root, fake = planned
    assert _prepare(fake) == 0
    (plan,) = fake.issues
    other = f"https://github.com/{REPO}/issues/991"
    fake.issues.append({**plan, "number": 991, "title": "Something else", "url": other})
    capsys.readouterr()
    assert _guide(fake, "--post", "--issue", "991") == 1
    assert "not the test plan" in capsys.readouterr().err
    assert other not in fake.comments
    count = len(fake.comments[plan["url"]])
    assert _guide(fake, "--post", "--issue", str(plan["number"])) == 0
    assert len(fake.comments[plan["url"]]) == 2 * count


def test_prepare_with_two_open_plans_of_its_title_posts_no_guide(planned, capsys):
    """S6: prepare's own lookup of the plan refuses to pick one as well."""
    root, fake = planned
    title = f"test: release-candidate test plan for {RC}"
    for number in (980, 981):
        url = f"https://github.com/{REPO}/issues/{number}"
        fake.issues.append(
            {"number": number, "title": title, "url": url, "state": "open"}
        )
    assert _prepare(fake) == 0  # the candidate itself is prepared
    out = capsys.readouterr().out
    assert "2 issues are titled" in out and "#980, #981" in out
    assert fake.comments == {}
    assert _created(fake) == []


def test_malformed_gh_output_is_a_refusal(planned, capsys):
    """N-b: an answer that isn't JSON (a proxy's page) is refused, never a
    traceback, for --issue and for the search alike."""
    root, fake = planned
    assert _prepare(fake) == 0
    capsys.readouterr()
    assert _guide(fake, "--post", "--issue", "992") == 1
    err = capsys.readouterr().err
    assert "Reading issue 992: gh answered '<!DOCTYPE html>" in err
    assert "not JSON" in err
    (root / ".release" / RC / "test-plan.url").unlink()
    fake.fail.add("issue list garbage")
    assert _guide(fake, "--post") == 1
    err = capsys.readouterr().err
    assert "Looking for the issue 'test: release-candidate test plan for" in err
    assert "gh answered '<!DOCTYPE html>" in err and "not JSON" in err
    assert "--issue" not in err  # the hint is for two plans of one title


def test_an_answer_without_a_url_is_a_refusal(planned, capsys):
    """N3: the plan's title, but no url: refused, never a KeyError."""
    root, fake = planned
    assert _prepare(fake) == 0
    capsys.readouterr()
    assert _guide(fake, "--post", "--issue", "993") == 1
    assert "Reading issue 993: gh's answer has no url" in capsys.readouterr().err
