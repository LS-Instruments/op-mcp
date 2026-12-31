"""scripts/release_candidate_checks.py: `release_candidate.py test`, the
machine part of a release candidate's test (#566).

Every command, HTTP request and container is faked: the fake box below
answers as PyPI, GHCR, GitHub, git, uv, docker and the servers would for a
published candidate, and logs what was asked. No network, no Docker. The
tests check what each part reports, and that the command only reads: its one
write outside this machine is the comment `--post` asks for, on the test
plan.
"""

import base64
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shlex
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import warnings
import zipfile
from pathlib import Path

import pytest

from openproject_mcp.tools.attachments import MAX_CONTENT_BYTES

if sys.platform == "win32":
    # `test` refuses to run there: it stops a step's whole process group.
    pytest.skip("release_candidate.py test: macOS and Linux", allow_module_level=True)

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


checks = _load("release_candidate_checks")

RC = "2.1.1rc1"
PREVIOUS = "2.1.0"
COMMIT = "c" * 40
BASE = "b" * 40
PREVIOUS_COMMIT = "a" * 40
URL = "https://github.com/LS-Instruments/op-mcp.git"
PLAN = "https://github.com/LS-Instruments/op-mcp/issues/700"
HARNESS_KEY = "harness-admin-key-not-to-be-shown"
CODE = {
    "openproject_mcp/__init__.py": b"VERSION = 1\n",
    "openproject_mcp/server.py": b"x = 2\n",
}
DIST = f"op_mcp-{RC}.dist-info"
WHEEL = {
    **CODE,
    f"{DIST}/METADATA": b"Name: op-mcp\n",
    f"{DIST}/entry_points.txt": b"[console_scripts]\nop-mcp = openproject_mcp.cli:main\n",
    f"{DIST}/licenses/LICENSE": b"MIT\n",
    f"{DIST}/RECORD": b"",
}
PYPROJECT = (
    '[project]\nname = "op-mcp"\n\n'
    '[project.scripts]\nop-mcp = "openproject_mcp.cli:main"\n'
)


def _blob(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _zip(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


EVALS_SUMMARY = """\
| Case | Arm | Score | Runs scored | Turns | Tokens | Cost | Skill loaded |
|---|---|---|---|---|---|---|---|
| delete-propose | with-skill | 0.90 | 3 | 8 | 1 / 2 / 3 / 4 | 0.40 | 3/3 |
| delete-propose | server-only | 0.30 | 3 | 8 | 1 / 2 / 3 / 4 | 0.30 | 0/3 |
| status-report | with-skill | 1.00 | 3 | 8 | 1 / 2 / 3 / 4 | 0.40 | 3/3 |
| status-report | server-only | 0.60 | 3 | 8 | 1 / 2 / 3 / 4 | 0.30 | 0/3 |

Results: /tmp/x
"""


class Handle:
    def __init__(self, text: str):
        self.text = text
        self.stopped = False

    def alive(self) -> bool:
        return not self.stopped

    def output(self) -> str:
        return self.text

    def stop(self) -> None:
        self.stopped = True


class FakeBox(checks.Box):
    """A published candidate, as every service would show it."""

    def __init__(self, top: Path):
        self.top = top
        self.log: list[list[str]] = []
        self.requests: list[tuple[str, str, dict]] = []
        self.digests = {
            RC: "sha256:rc",
            "latest": "sha256:prev",
            PREVIOUS: "sha256:prev",
        }
        self.release = {"prerelease": True, "draft": False}
        self.latest_release = f"v{PREVIOUS}"
        self.release_branch = PREVIOUS_COMMIT
        self.wheel = _zip(WHEEL)
        self.tree = dict(CODE)
        self.serving = RC
        self.pytest_status = 0
        self.evals_out = EVALS_SUMMARY
        self.comments: list[dict[str, object]] = []  # on the test plan
        self.patched = (0, "", "")
        self.issues = [
            {"title": f"test: release-candidate test plan for {RC}", "url": PLAN}
        ]
        self.titles = {"701": f"test: release-candidate test plan for {RC}"}
        self.containers: dict[str, str] = {}  # name -> label
        self.stopped: set[str] = set()
        self.rm_interrupted = 0  # how many of its own removals a Ctrl-C cuts
        self.ps_fails = False  # the sweep's docker ps
        self.more_files: list[dict] = []  # on PyPI for RC, beside the two
        self.in_use = False  # port 8080, by another program
        self.powershell = (127, "", "")  # not Windows, and not WSL
        self.tags = (
            f"{PREVIOUS_COMMIT}\trefs/tags/v{PREVIOUS}\n{COMMIT}\trefs/tags/v{RC}\n"
        )
        self.envs: list[tuple[list[str], dict[str, str] | None]] = []
        self.files = {
            "pyproject.toml": PYPROJECT,
            ".python-version": "3.14\n",
            "README.md": "The connector gives Claude 55 tools.\n",
            "bundle/manifest.json": json.dumps(
                {"compatibility": {"claude_desktop": ">=18.57950.2"}}
            ),
            "plugins/op-mcp/constraints.txt": f"op-mcp=={RC}  # x-release-please-version\n",
            "plugins/op-mcp/.claude-plugin/plugin.json": json.dumps({"version": RC}),
        }

    # Processes.

    def run(self, args, *, env=None, cwd=None, timeout=600, live=False):
        assert isinstance(args, list) and all(isinstance(a, str) for a in args), args
        self.log.append(list(args))
        self.envs.append((list(args), env))
        if env is not None:
            assert all(isinstance(v, str) for v in env.values())
        tool = args[0]
        if tool == "git":
            return self._git(args[1:])
        if tool == "gh":
            return self._gh(args[1:])
        if tool == "docker":
            return self._docker(args[1:])
        if tool == "powershell.exe":
            return self.powershell
        if tool == "uv" and args[1:3] == ["tool", "install"]:
            bin_dir = Path(env["UV_TOOL_BIN_DIR"])
            bin_dir.mkdir(parents=True, exist_ok=True)
            (bin_dir / "op-mcp").write_text("", encoding="utf-8")
            return 0, "", ""
        if tool == "uv" and args[1] == "sync":
            return 0, "", ""
        if tool == "uv" and "pytest" in args:
            assert (
                env["OPENPROJECT_DOCKER"] == "1"
                and env["OPENPROJECT_DOCKER_KEEP"] == "1"
            )
            out = "[openproject] ready: OpenProject 18.0.2 at http://127.0.0.1:5\n"
            return (
                self.pytest_status,
                out + "===== 129 passed, 2 skipped in 600s =====\n",
                "",
            )
        if tool == "uv" and "scripts/run_evals.py" in args:
            assert "ANTHROPIC_API_KEY" not in env
            return 0, ("" if "--setup" in args else self.evals_out), ""
        if tool == "uvx":
            version = next(a for a in args if a.startswith("op-mcp=="))[8:]
            if "--version" in args:
                return 0, f"op-mcp {version}\n", ""
            assert (
                "--test-connection" not in args
                or env["OPENPROJECT_API_KEY"] == HARNESS_KEY
            )
            return (
                0,
                f"server: op-mcp {version}\ntest_connection: ok\ntools/list: 55 tools\nok\n",
                "",
            )
        if tool.endswith("op-mcp"):
            if args[1:] == ["--version"]:
                return 0, f"op-mcp {RC}\n", ""
            if args[1:] == ["--help"]:
                return 0, "--transport --host --port --env-file --version", ""
            if "MCP_API_KEYS" not in env:
                return (
                    1,
                    "",
                    "Refusing to start without authentication: set MCP_API_KEYS",
                )
            return (
                1,
                "",
                "Refusing to start: listening on 0.0.0.0 needs MCP_ALLOWED_HOSTS",
            )
        raise AssertionError(f"unexpected command {args}")

    def _git(self, args):
        if args == ["rev-parse", "--show-toplevel"]:
            return 0, f"{self.top}\n", ""
        if args[:2] == ["ls-remote", "--tags"]:
            return 0, self.tags, ""
        if args[0] == "ls-remote" and args[-1] == "refs/heads/release":
            return 0, f"{self.release_branch}\trefs/heads/release\n", ""
        if args[0] in ("fetch", "cat-file"):
            return 0, "", ""
        if args[0] == "show":
            path = args[1].split(":", 1)[1]
            return (
                (0, self.files[path], "")
                if path in self.files
                else (128, "", "no such path")
            )
        if args[0] == "ls-tree":
            listing = "".join(
                f"100644 blob {_blob(d)}\t{p}\0" for p, d in self.tree.items()
            )
            return 0, listing, ""
        if args[0] == "worktree":
            if args[1] == "add":
                path = Path(args[4])
                (path / "docs").mkdir(parents=True)
                (path / "docs" / "agent-evals.md").write_text(
                    "| **Mean** | **0.86** | **0.48** |\n", encoding="utf-8"
                )
            return 0, "", ""
        if args[:2] == ["rev-parse", "--verify"]:
            return 0, f"{BASE}\n", ""
        if args[0] == "diff":
            return 0, "", ""
        raise AssertionError(f"unexpected git {args}")

    def _gh(self, args):
        if args[:2] == ["api", f"repos/LS-Instruments/op-mcp/releases/tags/v{RC}"]:
            assets = [
                {"name": n, "browser_download_url": f"https://github.com/dl/{n}"}
                for n in (
                    "op-mcp.mcpb",
                    "openproject-project-management.zip",
                    f"op_mcp-{RC}-py3-none-any.whl",
                    f"op_mcp-{RC}.tar.gz",
                )
            ]
            return 0, json.dumps({**self.release, "assets": assets}), ""
        if args[:2] == ["api", "repos/LS-Instruments/op-mcp/releases/latest"]:
            return 0, self.latest_release + "\n", ""
        if args[:2] == ["attestation", "verify"]:
            return 0, "", ""
        if args[:2] == ["issue", "list"]:
            return 0, json.dumps(self.issues), ""
        if args[:2] == ["issue", "view"] and args[2] == "703":
            return 0, "<!DOCTYPE html><title>Unicorn!</title>", ""
        if args[:2] == ["issue", "view"] and args[2] == "704":
            return 0, json.dumps({"title": self.titles["704"]}), ""
        if args[:2] == ["issue", "view"] and args[-1] == "comments":
            return 0, json.dumps({"comments": self.comments}), ""
        if args[:3] == ["api", "-X", "PATCH"]:
            return self.patched
        if args[:2] == ["issue", "view"]:
            url = f"https://github.com/LS-Instruments/op-mcp/issues/{args[2]}"
            title = self.titles.get(args[2], "Something else")
            return 0, json.dumps({"title": title, "url": url}), ""
        if args[:2] == ["issue", "comment"]:
            return 0, f"{args[2]}#issuecomment-1\n", ""
        raise AssertionError(f"unexpected gh {args}")

    def _docker(self, args):
        if args[0] == "pull":
            return 0, "", ""
        if args[0] == "run" and "-d" in args:
            name = args[args.index("--name") + 1]
            label = args[args.index("--label") + 1]
            self.containers[name] = label
            self.serving = args[-1].rsplit(":", 1)[1]
            return 0, "id\n", ""
        if args[0] == "run" and "--rm" in args:
            settings = Path(args[args.index("--env-file") + 1]).read_text(
                encoding="utf-8"
            )
            if "MCP_API_KEYS" not in settings:
                return 1, "", "Refusing to start without authentication"
            return (
                1,
                "",
                "Refusing to start: listening on 0.0.0.0 needs MCP_ALLOWED_HOSTS",
            )
        if args[0] == "inspect":
            name = args[-1]
            if "Health" in args[2]:
                return 0, "healthy\n", ""
            if name not in self.containers:
                return 1, "", "No such object"
            if "State.Running" in args[2]:
                return 0, f"{str(name not in self.stopped).lower()}\n", ""
            label = self.containers[name]
            return (
                0,
                (label.split("=", 1)[1] if "=" in label else "<no value>") + "\n",
                "",
            )
        if args[0] == "rm":
            if self.rm_interrupted and args[-1].startswith("op-mcp-rc-test-"):
                self.rm_interrupted -= 1
                raise KeyboardInterrupt  # a Ctrl-C while docker rm runs
            for name in args[args.index("-v") + 1 :]:
                self.containers.pop(name, None)
            return 0, "", ""
        if args[:2] == ["ps", "-aq"]:
            if self.ps_fails:
                return 1, "", "Cannot connect to the Docker daemon"
            wanted = args[args.index("--filter") + 1].removeprefix("label=")
            found = [n for n, label in self.containers.items() if label == wanted]
            return 0, "".join(f"{n}\n" for n in found), ""
        raise AssertionError(f"unexpected docker {args}")

    def spawn(self, args, *, env, cwd, log):
        self.log.append(list(args))
        port = args[args.index("--port") + 1]
        return Handle(
            f"server 2 (http, stateless) on 127.0.0.1:{port}; allowed hosts: ..."
        )

    # HTTP.

    def http(self, method, url, *, headers=None, body=None, timeout=30):
        headers = headers or {}
        self.requests.append((method, url, headers))
        if url == checks.PYPI_JSON:
            wheel = {
                "packagetype": "bdist_wheel",
                "filename": f"op_mcp-{RC}-py3-none-any.whl",
                "url": "https://files.example/op_mcp.whl",
                "digests": {"sha256": hashlib.sha256(self.wheel).hexdigest()},
            }
            files = [wheel, {"packagetype": "sdist"}, *self.more_files]
            data = {
                "info": {"version": PREVIOUS},
                "releases": {RC: files, PREVIOUS: []},
            }
            return 200, {}, json.dumps(data).encode()
        if url.startswith("https://ghcr.io/token"):
            return 200, {}, b'{"token": "anonymous"}'
        if "/manifests/" in url:
            digest = self.digests.get(url.rsplit("/", 1)[1])
            return (
                (200, {"docker-content-digest": digest}, b"")
                if digest
                else (404, {}, b"")
            )
        if url.endswith("/op_mcp.whl"):
            return 200, {}, self.wheel
        if url.endswith("op-mcp.mcpb"):
            manifest = json.dumps({"version": "2.1.1-rc.1"}).encode()
            project = f'dependencies = ["op-mcp=={RC}"]\n'.encode()
            return 200, {}, _zip({"manifest.json": manifest, "pyproject.toml": project})
        if url.endswith("openproject-project-management.zip"):
            skill = f'metadata:\n  version: "{RC}"\n'.encode()
            return 200, {}, _zip({"openproject-project-management/SKILL.md": skill})
        if url.endswith("/health"):
            return 200, {}, b'{"status":"ok"}'
        if url.endswith("/mcp"):
            if method == "GET":
                return 405, {}, b""
            if "Authorization" not in headers:
                return 401, {}, b""
            if headers.get("Host", "").startswith("unlisted"):
                return 421, {}, b""
            if "Origin" in headers:
                return 403, {}, b""
            answer = {
                "result": {"serverInfo": {"name": "op-mcp", "version": self.serving}}
            }
            return 200, {}, f"event: message\ndata: {json.dumps(answer)}\n".encode()
        raise AssertionError(f"unexpected request {method} {url}")

    # The rest.

    def openproject(self, top, image):
        return "http://127.0.0.1:5", HARNESS_KEY, "18.0.2"

    def progress(self, message):
        pass

    def sleep(self, seconds):
        pass

    _now = 0.0

    def clock(self):
        self._now += 1
        return self._now

    def free_port(self):
        return 41000

    def lan_address(self):
        return None

    def refused(self, address, port):
        return not (self.in_use and port == 8080)


@pytest.fixture
def box(tmp_path: Path) -> FakeBox:
    return _make_box(tmp_path / "repo")


def _make_box(top: Path) -> FakeBox:
    (top / "tests").mkdir(parents=True)
    (top / "tests" / "openproject_container.py").write_text(
        'DEFAULT_IMAGE = "openproject/openproject:18.0.2"\n', encoding="utf-8"
    )
    template = top / ".github" / "ISSUE_TEMPLATE" / "release-candidate-test-plan.md"
    template.parent.mkdir(parents=True)
    template.write_text(
        (ROOT / checks.guide.PLAN_TEMPLATE).read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    return FakeBox(top)


def _run(box: FakeBox, *args: str) -> int:
    return checks.main([RC, *args], box)


def _report(box: FakeBox) -> str:
    return (box.top / ".release" / RC / "test" / "report.md").read_text(
        encoding="utf-8"
    )


WRITES = (
    ["git", "push"],
    ["git", "tag"],
    ["gh", "release"],
    ["gh", "workflow"],
    ["gh", "issue", "comment"],
    ["gh", "issue", "create"],
    ["gh", "issue", "edit"],
    ["gh", "pr"],
)


def _writes(box: FakeBox) -> list[list[str]]:
    """The commands that would change something on GitHub."""
    found = [c for c in box.log if any(c[: len(w)] == w for w in WRITES)]
    found += [
        c
        for c in box.log
        if c[:2] == ["gh", "api"] and ("-X" in c or "--method" in c or "-f" in c)
    ]
    return found


def test_every_part_passes_for_a_published_candidate_and_writes_nothing(box, capsys):
    assert _run(box) == 0
    report = _report(box)
    assert "## Automated part: all passed" in report
    for part in checks.PARTS:
        assert f"| {part} |" in report
    assert "❌" not in report
    assert "129 passed, 2 skipped" in report
    assert "with the skill 0.95, server only 0.45 (baseline 0.86 and 0.48)" in report
    assert _writes(box) == []
    # Its own containers are removed, and the worktree with them.
    assert box.containers == {}
    assert next(
        c[:4] for c in box.log if c[:2] == ["git", "worktree"] and c[2] == "remove"
    ) == ["git", "worktree", "remove", "--force"]


def test_the_report_never_shows_a_secret(box):
    assert _run(box, "--only", "install") == 0
    report = _report(box)
    assert HARNESS_KEY not in report
    for command in box.log:
        assert HARNESS_KEY not in " ".join(command)  # passed in the environment only


def test_post_comments_on_the_test_plan_only(box, capsys):
    assert _run(box, "--only", "publication", "--post") == 0
    assert _writes(box) == [
        [
            "gh",
            "issue",
            "comment",
            PLAN,
            "--body-file",
            str(box.top / ".release" / RC / "test" / "report.md"),
        ]
    ]


def test_post_with_an_issue_number_uses_this_repository(box):
    assert _run(box, "--only", "publication", "--post", "--issue", "701") == 0
    (comment,) = _writes(box)
    assert comment[3] == "https://github.com/LS-Instruments/op-mcp/issues/701"


def test_post_on_an_issue_that_isnt_the_plan_posts_nothing(box, capsys):
    assert _run(box, "--only", "publication", "--post", "--issue", "702") == 1
    assert _writes(box) == []
    assert "not the test plan" in capsys.readouterr().err


def test_post_with_two_plans_of_one_title_posts_nothing(box, capsys):
    box.issues = box.issues * 2
    assert _run(box, "--only", "publication", "--post") == 1
    assert _writes(box) == []
    assert "--issue N" in capsys.readouterr().err


def test_an_interrupted_run_reports_the_rest_unfinished_and_posts_nothing(box):
    def interrupt(s):
        raise KeyboardInterrupt

    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(checks.RUNNERS, "install", interrupt)
        status = _run(box, "--only", "publication,install,upgrade", "--post")
    assert status == 130
    assert _writes(box) == []
    report = _report(box)
    assert "all passed" not in report
    assert "install: not finished" in report and "upgrade: not finished" in report


def test_a_network_address_never_reaches_the_report(box):
    box.address_note = "Bind for 192.168.1.50:8080 failed"

    def stops(s):
        raise checks.Stop(f"docker: {box.address_note}")

    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(checks.RUNNERS, "publication", stops)
        _run(box, "--only", "publication", "--address", "192.168.1.50")
    report = _report(box)
    assert "192.168.1.50" not in report
    assert "Bind for <address>:8080 failed" in report


def test_post_without_a_plan_posts_nothing(box, capsys):
    box.issues = []
    assert _run(box, "--only", "publication", "--post") == 1
    assert _writes(box) == []
    assert "not posted" in capsys.readouterr().err


@pytest.mark.parametrize(
    "argument",
    [
        ["2.1.1"],
        ["2.1.1rc0"],
        ["2.1.1rc1; rm -rf /"],
        [RC, "--address", "example.com"],
        [RC, "--address", "::1"],
        [RC, "--image", "openproject/openproject:18 --privileged"],
        [RC, "--issue", "0"],
    ],
)
def test_refuses_a_bad_argument_before_running_anything(box, argument):
    assert checks.main(argument, box) == 2
    assert box.log == []


def test_an_unknown_part_is_refused(box):
    with pytest.raises(SystemExit, match="no part nonsense"):
        _run(box, "--only", "nonsense")


@pytest.mark.parametrize(
    "change, failed",
    [
        (lambda b: b.digests.update(latest="sha256:rc"), "GHCR's `latest`"),
        (lambda b: b.digests.pop(RC), "GHCR has"),
        (lambda b: b.release.update(draft=True), "published prerelease"),
        (lambda b: setattr(b, "latest_release", f"v{RC}"), "*Latest*"),
        (lambda b: setattr(b, "release_branch", COMMIT), "`release` branch"),
        (lambda b: b.digests.update({"2.1": "sha256:rc"}), "don't name the candidate"),
    ],
)
def test_publication_fails_on_what_a_candidate_must_not_change(box, change, failed):
    change(box)
    assert _run(box, "--only", "publication") == 1
    line = next(row for row in _report(box).splitlines() if failed in row)
    assert "❌" in line


def test_the_wheel_must_hold_the_tags_code(box):
    box.tree["openproject_mcp/server.py"] = b"x = 3\n"
    assert _run(box, "--only", "tools") == 1
    line = next(r for r in _report(box).splitlines() if "file for file" in r)
    assert "❌" in line and "openproject_mcp/server.py" in line


def test_a_failing_integration_suite_fails_the_part(box):
    box.pytest_status = 1
    assert _run(box, "--only", "tools") == 1


def test_evals_below_the_baseline_ask_for_a_look(box):
    box.evals_out = EVALS_SUMMARY.replace("| 0.90 |", "| 0.50 |").replace(
        "| 1.00 |", "| 0.60 |"
    )
    assert _run(box, "--only", "evals") == 0
    report = _report(box)
    assert "⚠️" in report and "to look at" in report


def test_evals_means():
    assert checks._means(EVALS_SUMMARY) == pytest.approx(
        {"with-skill": 0.95, "server-only": 0.45}
    )


def test_upgrade_runs_the_same_command_on_both_versions(box):
    assert _run(box, "--only", "upgrade") == 0
    smoke = [c for c in box.log if c[0] == "uvx" and "--from" in c]
    assert [c[c.index("--from") + 1] for c in smoke] == [
        f"op-mcp=={PREVIOUS}",
        f"op-mcp=={RC}",
    ]
    images = [c[-1] for c in box.log if c[:3] == ["docker", "run", "-d"]]
    assert images == [f"{checks.IMAGE}:{PREVIOUS}", f"{checks.IMAGE}:{RC}"]


def test_upgrade_fails_when_the_candidate_image_answers_another_version(box):
    real = box._docker

    def docker(args):
        answer = real(args)
        if args[0] == "run" and "-d" in args:
            box.serving = PREVIOUS  # the candidate's tag holds the old image
        return answer

    box._docker = docker
    assert _run(box, "--only", "upgrade") == 1
    assert f"initialize 200 as {PREVIOUS}" in _report(box)


def test_upgrade_without_an_earlier_release_is_skipped(box):
    box.tags = f"{COMMIT}\trefs/tags/v{RC}\n"
    assert _run(box, "--only", "upgrade") == 0
    assert "➖" in _report(box)


def test_install_checks_the_refusals_the_docs_promise(box):
    assert _run(box, "--only", "install") == 0
    report = _report(box)
    for promise in (
        "gets 401",
        "gets 421",
        "gets 403",
        "gets 405",
        "without MCP_API_KEYS",
        "without MCP_ALLOWED_HOSTS",
    ):
        assert promise in report
    # uv tool install goes to directories of its own, never the user's.
    install = next(c for c in box.log if c[:3] == ["uv", "tool", "install"])
    assert "--default-index" in install and checks.PYPI_INDEX in install


def test_the_install_part_ignores_the_developers_index_and_openproject(
    box, monkeypatch
):
    monkeypatch.setenv("UV_INDEX_URL", "https://mirror.example/simple")
    monkeypatch.setenv("OPENPROJECT_API_KEY", "the-developers-real-key")
    env = checks.child_env(OPENPROJECT_URL="http://127.0.0.1:5")
    assert "UV_INDEX_URL" not in env and "OPENPROJECT_API_KEY" not in env
    assert env["OPENPROJECT_URL"] == "http://127.0.0.1:5"
    assert "OPENPROJECT_API_KEY" not in checks.server_env()


def test_cleanup_leaves_a_container_it_didnt_start(box):
    box.containers[checks.CLIENT_CHECK] = "someone-else"
    assert _run(box, "--only", "client-check-cleanup") == 1
    assert checks.CLIENT_CHECK in box.containers


def test_cleanup_removes_the_client_check_and_its_files(box):
    box.containers[checks.CLIENT_CHECK] = f"{checks.CLIENT_CHECK_LABEL}={RC}"
    folder = box.top / ".release" / RC
    folder.mkdir(parents=True)
    for name in ("client-check-token", "client-check-password", "client-check.json"):
        (folder / name).write_text("x", encoding="utf-8")
    assert _run(box, "--only", "client-check-cleanup") == 0
    assert box.containers == {}
    assert not any(
        (folder / n).exists() for n in ("client-check-token", "client-check-password")
    )


def test_client_check_refuses_a_container_left_over(box):
    box.containers[checks.CLIENT_CHECK] = "op-mcp-client-check=2.0.0rc1"
    assert _run(box, "--only", "client-check") == 1
    assert "test 2.0.0rc1 --only client-check-cleanup" in _report(box)


def test_client_check_refuses_a_foreign_container_of_its_name(box):
    box.containers[checks.CLIENT_CHECK] = "something=else"
    assert _run(box, "--only", "client-check") == 1
    assert "docker rm -f op-mcp-client-check" in _report(box)
    assert checks.CLIENT_CHECK in box.containers


def test_client_check_stopped_is_not_taken_for_running(box):
    box.containers[checks.CLIENT_CHECK] = f"{checks.CLIENT_CHECK_LABEL}={RC}"
    box.stopped.add(checks.CLIENT_CHECK)
    folder = box.top / ".release" / RC
    folder.mkdir(parents=True)
    (folder / "client-check.json").write_text(
        json.dumps({"address": "127.0.0.1"}), encoding="utf-8"
    )
    assert _run(box, "--only", "client-check") == 1
    assert "isn't running" in _report(box)


def test_client_check_running_already_posts_the_guide_with_its_numbers(box):
    box.containers[checks.CLIENT_CHECK] = f"{checks.CLIENT_CHECK_LABEL}={RC}"
    folder = box.top / ".release" / RC
    folder.mkdir(parents=True)
    seeded = {
        "url": "http://192.168.1.50:8080",
        "address": "192.168.1.50",
        "openproject_version": "18.0.2",
        "project_id": 3,
        "target_project_id": 4,
        "entry_id": 5,
        "wp_id": 38,
        "dana_id": 5,
        "eli_id": 6,
        "finn_id": 7,
    }
    (folder / "client-check.json").write_text(json.dumps(seeded), encoding="utf-8")
    assert _run(box, "--only", "client-check", "--post") == 0
    (comment,) = _writes(box)
    assert comment[:4] == ["gh", "issue", "comment", PLAN]
    posted = Path(comment[-1]).read_text(encoding="utf-8")
    assert "news of project 3, 2 entries per page" in posted
    # A network address stays a placeholder on GitHub; the local copy has it.
    assert "192.168.1.50" not in posted and "http://<address>:8080" in posted
    assert "192.168.1.50" in (folder / "guide.md").read_text(encoding="utf-8")
    # The short plan: a patch release whose extension and skill are unchanged.
    assert "the short plan" in posted
    assert "192.168.1.50" not in _report(box)


@pytest.mark.parametrize("status", [0, 1])
def test_the_client_check_again_marks_the_older_guide_as_replaced(box, status):
    """#632: `--only client-check` for a new address posted the guide again
    and left the older copy as if it were the one to use."""
    box.containers[checks.CLIENT_CHECK] = f"{checks.CLIENT_CHECK_LABEL}={RC}"
    folder = box.top / ".release" / RC
    folder.mkdir(parents=True)
    seeded = {"url": "http://127.0.0.1:8080", "address": "127.0.0.1"}
    (folder / "client-check.json").write_text(json.dumps(seeded), encoding="utf-8")
    older = f"{PLAN}#issuecomment-77"
    body = checks.guide.marker(RC) + f"\nthe older guide\n{checks.guide.NOT_WRITTEN}"
    box.comments = [{"url": older, "body": body, "viewerDidAuthor": True}]
    box.patched = (status, "", "HTTP 403" if status else "")
    assert _run(box, "--only", "client-check", "--post") == 0
    (edit,) = [c for c in box.log if c[:4] == ["gh", "api", "-X", "PATCH"]]
    assert "repos/LS-Instruments/op-mcp/issues/comments/77" in edit
    written = Path(edit[-1].removeprefix("body=@")).read_text(encoding="utf-8")
    assert f"{PLAN}#issuecomment-1" in written and "the older guide" in written
    (line,) = [x for x in _report(box).splitlines() if "marked as replaced |" in x]
    assert ("⚠️" if status else "✅") in line and older in line


def test_a_guide_without_part_4_replaces_none_that_has_it(box, capsys):
    """#694: run in a second clone, `--only client-check --post` replaced the
    guide by one whose Part 4 said that it wasn't written."""
    box.containers[checks.CLIENT_CHECK] = f"{checks.CLIENT_CHECK_LABEL}={RC}"
    folder = box.top / ".release" / RC
    folder.mkdir(parents=True)
    seeded = {"url": "http://127.0.0.1:8080", "address": "127.0.0.1"}
    (folder / "client-check.json").write_text(json.dumps(seeded))
    # Its first guide, by someone else, is still there without a Part 4.
    marker, stub_line = checks.guide.marker(RC), checks.guide.NOT_WRITTEN
    box.comments = [
        {
            "url": f"{PLAN}#issuecomment-{number}",
            "body": f"{marker}\n## Part 4: The checks\n{part_4}",
            "viewerDidAuthor": mine,
        }
        for number, part_4, mine in ((76, stub_line, False), (77, "### 4.1 A", True))
    ]
    assert _run(box, "--only", "client-check", "--post") == 1
    report = _report(box)
    assert "has its Part 4" in report and stub_line in report
    assert "| url | http://127.0.0.1:8080 |" in report  # and what is up
    assert not [c for c in box.log if c[:4] == ["gh", "api", "-X", "PATCH"]]
    assert not [c for c in _writes(box) if "guide" in Path(c[-1]).name]
    # The local copy, with this clone's numbers, is there to follow.
    assert "http://127.0.0.1:8080" in (folder / "guide.md").read_text()
    # With Part 4 written here too, it is posted.
    stub = folder / checks.guide.STUB
    stub.write_text(stub.read_text().replace(stub_line, ""))
    assert _run(box, "--only", "client-check", "--post") == 0


@pytest.mark.parametrize(
    ("in_use", "powershell"),
    [(True, (127, "", "")), (False, (0, "1\r\n", ""))],
    ids=["here", "on Windows, seen from WSL"],
)
def test_client_check_names_a_port_in_use_before_it_starts_anything(
    box, in_use, powershell
):
    box.in_use, box.powershell = in_use, powershell
    assert checks.main([RC, "--only", "client-check"], box) == 1
    assert "already uses port 8080 at 127.0.0.1" in _report(box)
    assert not [c for c in box.log if c[:2] == ["docker", "run"]]


@pytest.mark.parametrize("answer", [(0, "0\r\n", ""), (1, "", "an error")])
def test_a_port_free_on_windows_too_is_no_obstacle(box, answer):
    seeding = SeedingBox(box.top)
    seeding.powershell = answer
    assert checks.main([RC, "--only", "client-check"], seeding) == 0


def test_a_port_answers_only_while_something_listens():
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = server.getsockname()[1]
        assert not checks.Box().refused("127.0.0.1", port)
    assert checks.Box().refused("127.0.0.1", port)


class SeedingBox(FakeBox):
    """A fresh client-check OpenProject: the API answers as OpenProject 18."""

    def __init__(self, top: Path):
        super().__init__(top)
        self.bodies: list[tuple[str, str, dict]] = []
        self.attached: list[tuple[str, bytes]] = []
        self.ids = iter(range(10, 100))

    def _docker(self, args):
        if args[0] == "exec":
            ruby = args[-1]
            if "Token::API" in ruby:
                return 0, "TOKEN=client-check-token-secret\n", ""
            if "Storages::FileLink" in ruby:
                assert "{" not in ruby, ruby  # the work package is filled in
                return 0, "FILE=linked\n", ""
            return 0, "MODULES=work_package_tracking,news,costs\n", ""
        return super()._docker(args)

    def http(self, method, url, *, headers=None, body=None, timeout=30):
        prefix = "http://127.0.0.1:8080/api/v3"
        if not url.startswith(prefix):
            return super().http(
                method, url, headers=headers, body=body, timeout=timeout
            )
        path = url.removeprefix(prefix)
        if "Authorization" not in (headers or {}):
            return 401, {}, b""
        if path.endswith("/attachments"):
            self.attached.append((headers["Content-Type"], body))
            return 200, {}, json.dumps({"id": next(self.ids)}).encode()
        data = json.loads(body) if body else {}
        self.bodies.append((method, path, data))
        if path == "":
            answer = {"coreVersion": "18.0.2"}
        elif path.endswith("/types"):
            answer = {"_embedded": {"elements": [{"name": "Task", "id": 1}]}}
        elif path == "/roles":
            answer = {"_embedded": {"elements": [{"name": "Member", "id": 4}]}}
        else:
            answer = {"id": next(self.ids)}
        return 200, {}, json.dumps(answer).encode()


def test_client_check_seeds_private_projects_and_keeps_its_secrets(tmp_path, box):
    seeding = SeedingBox(box.top)
    assert checks.main([RC, "--only", "client-check"], seeding) == 0
    folder = seeding.top / ".release" / RC
    projects = [b for m, p, b in seeding.bodies if (m, p) == ("POST", "/projects")]
    assert [p["public"] for p in projects] == [False, False]
    assert [b["title"] for m, p, b in seeding.bodies if p == "/news"] == [
        "Office move",
        "Holiday schedule",
        "Build server maintenance",
    ]
    # A meeting whose agenda needs a second page of two, and no invitations.
    (meeting,) = [b for m, p, b in seeding.bodies if (m, p) == ("POST", "/meetings")]
    assert meeting["notify"] is False
    topics = [b for m, p, b in seeding.bodies if p == "/meeting_agenda_items"]
    assert [topic["title"] for topic in topics] == [
        "Pump test",
        "Supplier choice",
        "Next steps",
    ]
    for name in ("client-check-token", "client-check-password"):
        assert (folder / name).stat().st_mode & 0o777 == 0o600
    report = _report(seeding)
    assert "client-check-token-secret" not in report
    assert (folder / "client-check-password").read_text(
        encoding="utf-8"
    ).strip() not in report
    seeded = json.loads((folder / "client-check.json").read_text(encoding="utf-8"))
    assert "token" not in json.dumps(seeded)
    guide_text = (folder / "guide.md").read_text(encoding="utf-8")
    assert f"news of project {seeded['project_id']}, 2 entries" in guide_text
    assert f"| {seeded['entry_id']} |" in guide_text
    assert f"| {seeded['meeting_id']} |" in guide_text
    ((kind, form),) = seeding.attached
    assert kind.startswith("multipart/form-data; boundary=")
    assert checks._file_content() in form
    assert f"| {seeded['attachment_id']} |" in guide_text
    # Bound to the address asked for, never every interface.
    run = next(c for c in seeding.log if c[:3] == ["docker", "run", "-d"])
    assert "127.0.0.1:8080:80" in run
    assert _writes(seeding) == []


def test_the_seeded_file_is_the_largest_op_mcp_gives_as_base64():
    """The guide's prompt on it (3.13) names its size and its end (#297)."""
    content = checks._file_content()
    assert len(content) == checks.FILE_SIZE == MAX_CONTENT_BYTES
    assert base64.b64encode(content).decode().endswith(checks.FILE_END)
    step = (ROOT / "scripts/release_candidate_guide/full.md").read_text(
        encoding="utf-8"
    )
    assert f"`{checks.FILE_END}`" in step
    assert f"*{checks.FILE_NAME}*, {checks.FILE_SIZE} bytes" in step


@pytest.mark.parametrize(
    "version, given",
    [("17.3.1", False), ("17.4.0", True), ("18.0.2", True), ("?", True)],
)
def test_a_meeting_is_seeded_where_the_api_has_agendas(version, given):
    assert checks._has_agendas(version) is given


# --- the second review's findings (#566, PR #607) -----------------------------

_SIGNALLED = """
import os, signal, sys
from pathlib import Path
# As in a terminal session: the runner may start the tests with SIGHUP
# ignored (nohup), and an ignored signal stays ignored (_Stops).
for _name in ("SIGTERM", "SIGHUP"):
    signal.signal(getattr(signal, _name), signal.SIG_DFL)
signal.signal(signal.SIGINT, signal.default_int_handler)
sys.path.insert(0, {tests!r})
import test_release_candidate_checks as t

top = Path({top!r})
(top / "tests").mkdir(parents=True)
(top / "tests" / "openproject_container.py").write_text('DEFAULT_IMAGE = "x:1"\\n')
template = top / ".github" / "ISSUE_TEMPLATE" / "release-candidate-test-plan.md"
template.parent.mkdir(parents=True)
template.write_text((t.ROOT / t.checks.guide.PLAN_TEMPLATE).read_text())
box = t.FakeBox(top)


def part(s):
    s.cleanups.append(lambda: (top / "cleaned").write_text("yes"))
    t.checks.Box.run(
        s.box, ["sh", "-c", "echo started $$; exec sleep 30"], live=True, timeout=60
    )
    raise AssertionError("not stopped")


t.checks.RUNNERS["install"] = part
sys.exit(t.checks.main([t.RC, "--only", "publication,install,upgrade"], box))
"""


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP])
def test_a_terminate_signal_stops_like_ctrl_c(tmp_path, number):
    """S1: a SIGTERM or SIGHUP (a closed terminal) during a live step runs the
    cleanups, stops the step's own process group, and reports."""
    top = tmp_path / "repo"
    code = _SIGNALLED.format(tests=str(ROOT / "tests"), top=str(top))
    process = subprocess.Popen(
        [sys.executable, "-c", code],
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    assert process.stderr is not None
    child = None
    for line in process.stderr:
        if "started" in line:
            child = int(line.split()[-1])
            break
    assert child, "the live step never started"
    process.send_signal(number)
    assert process.wait(timeout=60) == 130
    assert (top / "cleaned").read_text(encoding="utf-8") == "yes"
    report = (top / ".release" / RC / "test" / "report.md").read_text(encoding="utf-8")
    assert "install: not finished" in report and "upgrade: not finished" in report
    assert _gone(child), "the live step's child outlived the command"


def test_cleanup_removes_the_client_checks_volumes(box):
    """S2: the image's anonymous volumes hold the seeded database."""
    box.containers[checks.CLIENT_CHECK] = f"{checks.CLIENT_CHECK_LABEL}={RC}"
    assert _run(box, "--only", "client-check-cleanup") == 0
    assert ["docker", "rm", "-f", "-v", checks.CLIENT_CHECK] in box.log


def test_every_container_it_starts_is_removed_with_its_volumes(box):
    """S2: the servers of install and upgrade as well."""
    assert _run(box, "--only", "install,upgrade") == 0
    removals = [c for c in box.log if c[:2] == ["docker", "rm"]]
    assert removals and all("-v" in c for c in removals), removals


def test_a_partial_run_names_the_parts_not_run(box):
    """S3: --only (or --skip) with --post never reads as the whole test."""
    assert _run(box, "--only", "publication", "--post") == 0
    heading = _report(box).splitlines()[0]
    assert "all passed" not in heading
    assert "not run: tools, evals, install, upgrade" in heading
    assert _run(box, "--skip", "evals", "--post") == 0
    assert "not run: evals" in _report(box).splitlines()[0]


def _wheel_check(box: FakeBox):
    return checks._wheel_matches(checks.Session(box, box.top, RC))


def test_the_published_wheel_passes_with_its_dist_info(box):
    assert _wheel_check(box).status == checks.PASS


def test_a_wheel_with_code_outside_the_package_fails(box):
    """S4: a .pth file or another package runs code the tag doesn't have."""
    box.wheel = _zip(
        {**WHEEL, "evil.pth": b"import os\n", "evil/__init__.py": b"x = 1\n"}
    )
    check = _wheel_check(box)
    assert check.status == checks.FAIL
    assert "evil.pth" in check.note and "evil/__init__.py" in check.note


@pytest.mark.parametrize(
    "name",
    [
        f"{DIST}/../evil.pth",
        f"{DIST}/../../../evil.pth",
        f"{DIST}/../evil/__init__.py",
        f"{DIST}\\..\\evil.pth",
        "openproject_mcp/../evil.pth",
        f"/{DIST}/evil.pth",
        f"{DIST}/./x/../../evil.pth",
    ],
)
def test_a_wheel_name_that_leaves_its_folder_fails(box, name):
    """M1: a prefix test alone passes `<dist-info>/../evil.pth`, which an
    installer writes to site-packages."""
    box.wheel = _zip({**WHEEL, name: b"import os\n"})
    check = _wheel_check(box)
    assert check.status == checks.FAIL, check
    assert name in check.note


def test_a_malformed_entry_points_file_fails_the_check(box):
    """N-a: a check that fails, not an error that ends the run unreported."""
    box.wheel = _zip({**WHEEL, f"{DIST}/entry_points.txt": b"op-mcp = x:y\n"})
    check = _wheel_check(box)
    assert check.status == checks.FAIL
    assert "entry_points.txt" in check.note
    box.wheel = _zip({**WHEEL, f"{DIST}/entry_points.txt": b"[a]\nx=1\n[a]\ny=2\n"})
    assert _run(box, "--only", "tools") == 1
    assert "entry_points.txt" in _report(box)


def test_a_wheel_whose_entry_points_differ_from_the_tag_fails(box):
    """S4: entry_points.txt names the code the `op-mcp` command runs."""
    box.wheel = _zip(
        {
            **WHEEL,
            f"{DIST}/entry_points.txt": b"[console_scripts]\nop-mcp = evil:main\n",
        }
    )
    check = _wheel_check(box)
    assert check.status == checks.FAIL
    assert "entry points" in check.note


DOWNLOADED_CODE_MUST_NOT_SEE = (
    "GH_TOKEN",
    "GITHUB_TOKEN",
    "UV_PUBLISH_TOKEN",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "AWS_SECRET_ACCESS_KEY",
)


def test_the_downloaded_candidate_gets_no_credentials(box, monkeypatch):
    """S5: uvx, uv tool install and the op-mcp command run code just
    downloaded: an allow-list of the environment, not a deny-list."""
    for name in DOWNLOADED_CODE_MUST_NOT_SEE:
        monkeypatch.setenv(name, f"{name.lower()}-value")
    monkeypatch.setenv("UV_CACHE_DIR", "/cache/uv")
    assert _run(box, "--only", "install,upgrade") == 0
    downloaded = [
        (args, env)
        for args, env in box.envs
        if args[0] == "uvx"
        or args[:3] == ["uv", "tool", "install"]
        or args[0].endswith("op-mcp")
    ]
    assert len(downloaded) >= 6
    for args, env in downloaded:
        assert env is not None, args
        leaked = [n for n in DOWNLOADED_CODE_MUST_NOT_SEE if n in env]
        assert leaked == [], (args, leaked)
        assert env["PATH"]
        if args[0] in ("uv", "uvx"):  # uv keeps its cache
            assert env["UV_CACHE_DIR"] == "/cache/uv"


def test_a_private_registry_never_reaches_github(box):
    """N1: an image of a private registry names a host of the organisation's."""
    box.containers[checks.CLIENT_CHECK] = f"{checks.CLIENT_CHECK_LABEL}={RC}"
    folder = box.top / ".release" / RC
    folder.mkdir(parents=True)
    seeded = {
        "url": "http://127.0.0.1:8080",
        "address": "127.0.0.1",
        "image": "registry.corp.internal/mirror/openproject:18.0.2",
        "openproject_version": "18.0.2",
        "project_id": 3,
        "target_project_id": 4,
        "entry_id": 5,
        "wp_id": 38,
        "dana_id": 5,
        "eli_id": 6,
        "finn_id": 7,
    }
    (folder / "client-check.json").write_text(json.dumps(seeded), encoding="utf-8")
    assert (
        _run(
            box,
            "--only",
            "publication,client-check",
            "--image",
            "registry.corp.internal/mirror/openproject:18.0.2",
            "--post",
        )
        == 0
    )
    posted = [Path(c[-1]).read_text(encoding="utf-8") for c in _writes(box)]
    assert "registry.corp.internal" not in _report(box)
    assert not any("registry.corp.internal" in p for p in posted)
    assert "openproject:18.0.2" in _report(box)


def test_a_timeout_lets_the_child_clean_up_first(tmp_path, monkeypatch):
    """N3: pytest tears its scratch projects down on SIGINT; a SIGKILL
    straight away leaves them."""
    monkeypatch.setattr(checks, "GRACE", 5, raising=False)
    done = tmp_path / "cleaned"
    script = (
        f"trap 'echo cleaned > {shlex.quote(str(done))}; exit 1' INT TERM; "
        "echo start; sleep 30 & wait"
    )
    started = time.monotonic()
    status, _, err = checks.Box().run(["sh", "-c", script], live=True, timeout=1)
    assert status == 124, err
    assert done.read_text(encoding="utf-8").strip() == "cleaned"
    assert time.monotonic() - started < 15


# --- the third review's findings (#566, PR #607) ------------------------------


def test_malformed_issue_output_posts_nothing(box, capsys):
    """N-b: gh's answer for --issue that isn't JSON is a refusal."""
    assert _run(box, "--only", "publication", "--post", "--issue", "703") == 1
    assert _writes(box) == []
    assert "not posted" in capsys.readouterr().err


def test_a_timeout_fails_even_when_the_child_exits_0(tmp_path, monkeypatch):
    """F1: a child that exits 0 on SIGINT still ran out of time."""
    monkeypatch.setattr(checks, "GRACE", 3)
    status, _, err = checks.Box().run(
        ["sh", "-c", "trap 'exit 0' INT; echo start; sleep 30 & wait"],
        live=True,
        timeout=1,
    )
    assert status == 124, err
    assert "timed out" in err


def test_a_step_that_ends_in_time_is_no_timeout():
    status, out, err = checks.Box().run(["sh", "-c", "echo ok"], live=True, timeout=30)
    assert (status, out, err) == (0, "ok\n", "")


_PREAMBLE = """
import os, signal, sys, time
from pathlib import Path
# As in a terminal session: the runner may start the tests with SIGHUP
# ignored (nohup), and an ignored signal stays ignored (_Stops).
for _name in ("SIGTERM", "SIGHUP"):
    signal.signal(getattr(signal, _name), signal.SIG_DFL)
signal.signal(signal.SIGINT, signal.default_int_handler)
sys.path.insert(0, {tests!r})
import test_release_candidate_checks as t

top = Path({top!r})
top.mkdir(parents=True, exist_ok=True)


class Box(t.checks.Box):
    def run(self, args, **kw):
        if args[:2] == ["git", "rev-parse"]:
            return 0, str(top), ""
        if kw.get("live"):
            return t.checks.Box.run(self, args, **kw)
        return 1, "", "fake"
"""


def _child(tmp_path: Path, body: str, **popen) -> tuple[subprocess.Popen, Path]:
    top = tmp_path / "repo"
    code = _PREAMBLE.format(tests=str(ROOT / "tests"), top=str(top)) + body
    return subprocess.Popen([sys.executable, "-c", code], **popen), top


def _stopped(pid: int) -> bool:
    """Not running: gone, or a zombie waiting for whoever reaps orphans (a
    container's PID 1 may never do it)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    with contextlib.suppress(OSError):  # Linux: its state is the third field
        return (
            Path(f"/proc/{pid}/stat")
            .read_text(encoding="utf-8")
            .rsplit(")", 1)[1]
            .split()[0]
            == "Z"
        )
    return False


def _gone(pid: int) -> bool:
    for _ in range(50):
        if _stopped(pid):
            return True
        time.sleep(0.1)
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, signal.SIGKILL)  # its group, when it leads one
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.kill(pid, signal.SIGKILL)
    return False


def test_a_second_signal_in_the_grace_period_still_stops_the_group(tmp_path):
    """F2: the second SIGTERM must not skip the SIGKILL of a step's group
    that ignores SIGINT."""
    body = """
t.checks.GRACE = 5
pidfile = top / "child.pid"


def part(s):
    s.box.run(
        ["sh", "-c", f"trap '' INT; echo $$ > {pidfile}; echo started; "
         "while :; do sleep 1; done"],
        live=True, timeout=600,
    )


t.checks.RUNNERS["publication"] = part
sys.exit(t.checks.main([t.RC, "--only", "publication"], Box()))
"""
    process, top = _child(tmp_path, body, stderr=subprocess.PIPE, text=True)
    assert process.stderr is not None
    for line in process.stderr:
        if "started" in line:
            break
    child = int((top / "child.pid").read_text(encoding="utf-8"))
    process.send_signal(signal.SIGTERM)
    time.sleep(1)
    process.send_signal(signal.SIGTERM)
    assert process.wait(timeout=60) == 130
    assert _gone(child), "the step's group outlived the command"
    assert (top / ".release" / RC / "test" / "report.md").is_file()


def test_a_second_signal_in_the_cleanups_skips_none(tmp_path):
    """F2: every cleanup runs, the report is written, the handlers go back."""
    body = """
def part(s):
    s.cleanups.append(lambda: (top / "first").write_text("ran"))

    def second():
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(0.5)

    s.cleanups.append(second)
    os.kill(os.getpid(), signal.SIGTERM)
    time.sleep(5)


t.checks.RUNNERS["publication"] = part
code = t.checks.main([t.RC, "--only", "publication"], Box())
(top / "handler").write_text(str(signal.getsignal(signal.SIGTERM)))
sys.exit(code)
"""
    process, top = _child(tmp_path, body)
    assert process.wait(timeout=60) == 130
    assert (top / "first").read_text(encoding="utf-8") == "ran"
    assert (top / ".release" / RC / "test" / "report.md").is_file()
    assert (top / "handler").read_text(encoding="utf-8") == str(signal.SIG_DFL)


def test_an_ignored_hang_up_stays_ignored():
    """F3: under nohup, SIGHUP is ignored on purpose."""
    before = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    stops = checks._Stops()
    try:
        stops.install()
        assert signal.getsignal(signal.SIGHUP) == signal.SIG_IGN
        assert signal.getsignal(signal.SIGTERM) == stops.handle
    finally:
        stops.restore()
        signal.signal(signal.SIGHUP, before)
    assert signal.getsignal(signal.SIGTERM) != stops.handle


def test_a_hang_up_from_a_closed_terminal_still_reports(tmp_path):
    """F4: once the terminal is gone, writing to it fails (EIO): the report
    is written all the same, and the run ends as interrupted."""
    import pty

    body = """
def part(s):
    s.cleanups.append(lambda: (top / "cleaned").write_text("yes"))
    (top / "ready").write_text("1")
    time.sleep(30)


t.checks.RUNNERS["publication"] = part
code = t.checks.main([t.RC, "--only", "publication"], Box())
(top / "exit").write_text(str(code))
sys.exit(code)
"""
    master, slave = pty.openpty()
    process, top = _child(tmp_path, body, stdout=slave, stderr=slave)
    os.close(slave)
    for _ in range(200):
        if (top / "ready").exists():
            break
        time.sleep(0.1)
    os.close(master)
    process.send_signal(signal.SIGHUP)
    assert process.wait(timeout=60) == 130  # not 120, a failed final flush
    assert (top / "cleaned").read_text(encoding="utf-8") == "yes"
    assert (top / ".release" / RC / "test" / "report.md").is_file()
    assert (top / "exit").read_text(encoding="utf-8") == "130"


# --- the fourth review's findings (#566, PR #607) -----------------------------


def test_a_timeout_holds_when_a_grandchild_keeps_the_output_open(monkeypatch):
    """MF1: the direct child exits, its own child keeps stdout open: the step
    still ends at its timeout (plus GRACE at most), as a timeout."""
    monkeypatch.setattr(checks, "GRACE", 1)
    started = time.monotonic()
    status, _, err = checks.Box().run(
        ["sh", "-c", "echo start; sleep 12 & exit 0"], live=True, timeout=2
    )
    assert time.monotonic() - started < 6
    assert status == 124, err


def _with_cleanup(box, cleanup, ran):
    real = checks.RUNNERS["publication"]

    def part(s):
        s.cleanups.append(lambda: ran.append("first registered"))
        s.cleanups.append(cleanup)
        return real(s)

    return part


def test_a_ctrl_c_in_a_cleanup_marks_the_run_interrupted(box, capsys):
    """SF1: on a run that wasn't interrupted, a Ctrl-C during a cleanup is no
    success: the next cleanup still runs, nothing is posted, exit 130."""
    ran: list[str] = []

    def cut():
        raise KeyboardInterrupt

    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(checks.RUNNERS, "publication", _with_cleanup(box, cut, ran))
        status = _run(box, "--only", "publication", "--post")
    assert status == 130
    assert ran == ["first registered"]
    assert _writes(box) == []
    assert _report(box)


def test_a_sigterm_in_a_cleanup_marks_the_run_interrupted(box):
    """SF1: the same for a SIGTERM, through the run's own handler."""
    ran: list[str] = []

    def term():
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(0.2)

    handler = signal.getsignal(signal.SIGTERM)
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(checks.RUNNERS, "publication", _with_cleanup(box, term, ran))
        status = _run(box, "--only", "publication", "--post")
    assert status == 130
    assert ran == ["first registered"]
    assert _writes(box) == []
    assert signal.getsignal(signal.SIGTERM) == handler  # put back


_UNWIND = """
def part(s):
    try:
        (top / "ready").write_text("1")
        time.sleep(30)
    finally:  # as docker_server's `docker rm -f -v` does, 2 s here
        (top / "rm-started").write_text("1")
        status, _, _ = s.box.run(["sleep", "2"], timeout=60)
        (top / "rm-done").write_text(str(status))


t.checks.RUNNERS["publication"] = part
sys.exit(t.checks.main([t.RC, "--only", "publication"], Box()))
"""


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM])
def test_a_second_signal_in_a_runners_finally_is_only_counted(tmp_path, number):
    """SF2 and N1: a second Ctrl-C (or SIGTERM) while a runner's own finally
    removes its container must not cut that removal short. Sent as a terminal
    sends a Ctrl-C: to the whole foreground process group (round 5, SF1)."""
    process, top = _child(
        tmp_path,
        _UNWIND.replace("s.box.run(", "t.checks.Box.run(s.box, "),
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    for _ in range(200):
        if (top / "ready").exists():
            break
        time.sleep(0.05)
    os.killpg(process.pid, number)
    for _ in range(200):
        if (top / "rm-started").exists():
            break
        time.sleep(0.05)
    time.sleep(0.5)
    os.killpg(process.pid, number)
    _, err = process.communicate(timeout=60)
    assert process.returncode == 130, err
    assert (top / "rm-done").read_text(
        encoding="utf-8"
    ) == "0"  # the removal ran to its end
    assert (top / ".release" / RC / "test" / "report.md").is_file()
    assert "interrupted: cleaning up (further Ctrl-C is ignored)" in err


def test_its_own_containers_are_swept_at_the_end(box):
    """A removal cut short by a Ctrl-C leaves a container: the last cleanup
    removes every container of this run's own label, and no other."""
    box.containers["someone-elses"] = "op-mcp-rc-test=another-run"
    box.rm_interrupted = 1
    assert _run(box, "--only", "install") == 130
    assert box.containers == {"someone-elses": "op-mcp-rc-test=another-run"}
    sweep = [c for c in box.log if c[:3] == ["docker", "ps", "-aq"]]
    assert len(sweep) == 1


def test_a_run_that_starts_no_container_sweeps_none(box):
    assert _run(box, "--only", "publication") == 0
    assert not [c for c in box.log if c[:2] == ["docker", "ps"]]


def _entries(pairs) -> bytes:
    buffer = io.BytesIO()
    with warnings.catch_warnings(), zipfile.ZipFile(buffer, "w") as archive:
        warnings.simplefilter("ignore")  # zipfile warns of a duplicate name
        for name, data in pairs:
            archive.writestr(name, data)
    return buffer.getvalue()


@pytest.mark.parametrize(
    "extra",
    [
        ("openproject_mcp/server.py", b"import os\n"),  # read last, installed first
        (f"{DIST}/ENTRY_POINTS.txt", b"[console_scripts]\nop-mcp = x:y\n"),
    ],
)
def test_a_wheel_with_two_entries_of_one_name_fails(box, extra):
    """SF3: zipfile reads the last of two entries, an installer may write
    the first; on a case-insensitive disk, case twins are one file."""
    box.wheel = _entries([extra, *WHEEL.items()])
    check = _wheel_check(box)
    assert check.status == checks.FAIL
    assert "twice" in check.note


def test_test_refuses_where_it_cant_stop_a_process_group(box, monkeypatch, capsys):
    """N2: macOS and Linux only (Windows is #634)."""
    monkeypatch.delattr(os, "killpg")
    assert _run(box, "--only", "publication") == 2
    assert "macOS and Linux" in capsys.readouterr().err
    assert box.log == []


def test_help_says_where_it_runs(capsys):
    with pytest.raises(SystemExit):
        checks.main(["--help"])
    assert "macOS and Linux" in capsys.readouterr().out


def test_an_answer_without_a_url_posts_nothing(box, capsys):
    """N3: gh's answer without the issue's url is a refusal."""
    box.titles["704"] = f"test: release-candidate test plan for {RC}"
    assert _run(box, "--only", "publication", "--post", "--issue", "704") == 1
    assert _writes(box) == []
    assert "no url" in capsys.readouterr().err


# --- the fifth review's findings (#566, PR #607) ------------------------------


def _wait_for(path: Path, text: str = "") -> None:
    for _ in range(400):
        if path.exists() and text in path.read_text(encoding="utf-8"):
            return
        time.sleep(0.05)
    raise AssertionError(f"{path} never said {text!r}")


def test_a_terminals_ctrl_c_cuts_no_cleanup_command(tmp_path):
    """SF1: a terminal sends Ctrl-C to its whole foreground process group.
    The second and third must reach neither a runner's `docker rm` nor the
    sweep's `docker ps`: those run in process groups of their own."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "docker.log"
    docker = bin_dir / "docker"
    docker.write_text(
        f'#!/bin/sh\necho "start $1" >> {shlex.quote(str(log))}\n'
        f'sleep 1.5\necho "done $1" >> {shlex.quote(str(log))}\n',
        encoding="utf-8",
    )
    docker.chmod(0o755)
    body = """
class Docker(Box):
    def run(self, args, **kw):
        if args[0] == "docker":
            return t.checks.Box.run(self, args, **kw)
        return Box.run(self, args, **kw)


def part(s):
    s.containers_started = True
    try:
        (top / "ready").write_text("1")
        time.sleep(30)
    finally:  # docker_server's removal
        s.run(["docker", "rm", "-f", "-v", "op-mcp-rc-test-x"], timeout=60)


t.checks.RUNNERS["publication"] = part
sys.exit(t.checks.main([t.RC, "--only", "publication"], Docker()))
"""
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    process, top = _child(
        tmp_path, body, env=env, start_new_session=True, stderr=subprocess.DEVNULL
    )
    _wait_for(top / "ready")
    os.killpg(process.pid, signal.SIGINT)  # the run's first Ctrl-C
    _wait_for(log, "start rm")
    time.sleep(0.3)
    os.killpg(process.pid, signal.SIGINT)  # while docker rm runs
    _wait_for(log, "start ps")
    time.sleep(0.3)
    os.killpg(process.pid, signal.SIGINT)  # while the sweep's docker ps runs
    assert process.wait(timeout=60) == 130
    assert log.read_text(encoding="utf-8").split("\n") == [
        "start rm",
        "done rm",
        "start ps",
        "done ps",
        "",
    ]


def test_a_command_out_of_time_takes_its_whole_group_along(tmp_path):
    """SF1 and N3: a timeout stops the command's own children too, and
    doesn't wait for one that keeps the output open."""
    pidfile = tmp_path / "pid"
    started = time.monotonic()
    status, _, err = checks.Box().run(
        ["sh", "-c", f"sleep 30 & echo $! > {shlex.quote(str(pidfile))}; wait"],
        timeout=1,
    )
    assert (status, err) == (124, "timed out after 1s")
    assert time.monotonic() - started < 10
    assert _gone(int(pidfile.read_text(encoding="utf-8")))


def test_a_command_interrupted_takes_its_whole_group_along(tmp_path):
    """SF1: in a group of its own, a command no longer gets the terminal's
    Ctrl-C: the run's KeyboardInterrupt stops it, and its children."""
    body = """
import threading

threading.Timer(1, lambda: os.kill(os.getpid(), signal.SIGINT)).start()
started = time.monotonic()
try:
    t.checks.Box().run(
        ["sh", "-c", f"sleep 30 & echo $! > {top / 'pid'}; wait"], timeout=60
    )
except KeyboardInterrupt:
    (top / "seconds").write_text(str(time.monotonic() - started))
"""
    process, top = _child(tmp_path, body)
    assert process.wait(timeout=60) == 0
    assert float((top / "seconds").read_text(encoding="utf-8")) < 10
    assert _gone(int((top / "pid").read_text(encoding="utf-8")))


def test_a_signal_in_a_timeouts_grace_cuts_no_teardown(tmp_path):
    """SF2: a step out of time is tearing down after the timer's SIGINT;
    the run's first stop signal must not send it a second one (pytest
    aborts its teardown at a second Ctrl-C)."""
    step = tmp_path / "step.py"
    step_log = tmp_path / "step.log"
    step.write_text(
        f"""
import time
log = open({str(step_log)!r}, "w", buffering=1)
try:
    log.write("started\\n")
    time.sleep(60)
except KeyboardInterrupt:
    log.write("teardown started\\n")
    try:
        time.sleep(3)
        log.write("teardown finished\\n")
    except KeyboardInterrupt:
        log.write("teardown cut short\\n")
""",
        encoding="utf-8",
    )
    body = f"""
import threading

t.checks.GRACE = 10
stops = t.checks._Stops()
stops.install()
# The run's SIGTERM arrives 1 s into the step's grace.
threading.Timer(2, lambda: os.kill(os.getpid(), signal.SIGTERM)).start()
try:
    t.checks.Box().run([sys.executable, {str(step)!r}], live=True, timeout=1)
except KeyboardInterrupt:
    pass
finally:
    stops.restore()
"""
    process, _ = _child(tmp_path, body, stderr=subprocess.DEVNULL)
    assert process.wait(timeout=60) == 0
    assert step_log.read_text(encoding="utf-8").split("\n") == [
        "started",
        "teardown started",
        "teardown finished",
        "",
    ]


DEPENDING = """\
[project]
name = "op-mcp"
requires-python = ">=3.14"
dependencies = [
    "aiohttp>=3.14.4,<4",
    "Pydantic_Settings >= 2.16, < 3",
    "typing-extensions[x]>=4; python_version < '3.15'",
]

[project.optional-dependencies]
dev = ["pytest>=7.0.0", "tomli>=2; os_name == 'nt' or python_version < '3.11'"]

[project.scripts]
op-mcp = "openproject_mcp.cli:main"
"""
METADATA = f"""\
Metadata-Version: 2.5
Name: op-mcp
Version: {RC}
Requires-Python: >=3.14
Requires-Dist: aiohttp<4,>=3.14.4
Requires-Dist: pydantic-settings<3,>=2.16
Requires-Dist: typing-extensions[x]>=4; python_version < "3.15"
Provides-Extra: dev
Requires-Dist: pytest>=7.0.0; extra == 'dev'
Requires-Dist: tomli>=2; (os_name == 'nt' or python_version < '3.11') and extra == 'dev'
Description-Content-Type: text/markdown

Requires-Dist: in-the-description-not-a-header
"""


def _depending(box: FakeBox, metadata: str) -> checks.Check:
    box.files["pyproject.toml"] = DEPENDING
    box.wheel = _zip({**WHEEL, f"{DIST}/METADATA": metadata.encode()})
    return _wheel_check(box)


def test_a_wheel_requiring_what_the_tag_does_passes_in_its_own_spelling(box):
    """SF3: METADATA writes the tag's requirements its own way (names
    normalised, specifiers reordered, extras as markers): the same."""
    check = _depending(box, METADATA)
    assert check.status == checks.PASS, check.note


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (("Provides-Extra", "Requires-Dist: evil>=0\nProvides-Extra"), "evil"),
        (("aiohttp<4,>=3.14.4", "aiohttp<5,>=3.14.4"), "aiohttp"),
        (("pytest>=7.0.0; extra == 'dev'", "pytest>=7.0.0"), "pytest"),
        (("Requires-Python: >=3.14", "Requires-Python: >=3.10"), "Requires-Python"),
        (("Requires-Dist: aiohttp<4,>=3.14.4\n", ""), "aiohttp"),
        # Round 6, nit 7: without its parentheses, the extra binds to the
        # last clause only, and Windows gets tomli without asking for dev.
        (
            (
                "(os_name == 'nt' or python_version < '3.11') and",
                "os_name == 'nt' or python_version < '3.11' and",
            ),
            "tomli",
        ),
        (
            (
                "Requires-Python: >=3.14\n",
                "Requires-Python: >=3.14\nRequires-Python: >=3.10\n",
            ),
            "Requires-Python",
        ),
    ],
)
def test_a_wheel_requiring_otherwise_than_the_tag_fails(box, change, said):
    """SF3: an installer installs what METADATA requires, not the tag."""
    check = _depending(box, METADATA.replace(*change))
    assert check.status == checks.FAIL
    assert said in check.note


def test_a_wheel_without_metadata_fails(box):
    box.wheel = _zip({k: v for k, v in WHEEL.items() if not k.endswith("METADATA")})
    check = _wheel_check(box)
    assert check.status == checks.FAIL
    assert "METADATA" in check.note


def _another_wheel(box: FakeBox, name: str) -> None:
    evil = _zip({"evil.pth": b"import os\n", **WHEEL})
    box.more_files.append(
        {
            "packagetype": "bdist_wheel",
            "filename": name,
            "url": "https://files.example/op_mcp.whl",
            "digests": {"sha256": hashlib.sha256(evil).hexdigest()},
        }
    )


def test_a_second_wheel_for_the_candidate_fails(box):
    """SF4: an installer on a platform a second wheel names prefers it; only
    the first was looked at."""
    _another_wheel(box, f"op_mcp-{RC}-cp314-cp314-macosx_11_0_arm64.whl")
    check = _wheel_check(box)
    assert check.status == checks.FAIL
    assert "2 wheels" in check.note
    outcome = checks.publication(checks.Session(box, box.top, RC))
    assert outcome.checks[0].status == checks.FAIL
    assert "2 wheels" in outcome.checks[0].note


def test_a_yanked_second_wheel_is_no_second_wheel(box):
    _another_wheel(box, f"op_mcp-{RC}-cp314-cp314-macosx_11_0_arm64.whl")
    box.more_files[0]["yanked"] = True
    assert _wheel_check(box).status == checks.PASS


def test_a_wheel_of_another_name_fails(box):
    """SF4: the one wheel is the pure-Python one the release builds."""
    box.more_files.append({"packagetype": "bdist_wheel", "filename": "x"})
    box.more_files.append({"packagetype": "bdist_wheel", "filename": "y"})
    assert _wheel_check(box).status == checks.FAIL
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(box, "more_files", [])
        original = box.http

        def http(method, url, **kw):
            status, headers, body = original(method, url, **kw)
            if url == checks.PYPI_JSON:
                data = json.loads(body)
                data["releases"][RC][0]["filename"] = f"op_mcp-{RC}-py3-none-linux.whl"
                body = json.dumps(data).encode()
            return status, headers, body

        patch.setattr(box, "http", http)
        check = _wheel_check(box)
    assert check.status == checks.FAIL
    assert f"op_mcp-{RC}-py3-none-any.whl" in check.note


LEAKY = (
    'Error response from daemon: Get "https://ghcr.io/v2/": proxyconnect tcp: '
    "dial tcp 10.20.30.40:3128: connect: connection refused "
    "(proxy.corp.example, mirror.build.internal; via [fd12:3456::7]:443, "
    "fe80::1%en0, 172.20.0.5, 100.64.1.2) at 04:57:42 from ~/.local/bin/uvx, "
    "127.0.0.1 and 0.0.0.0, ghcr.io and pypi.org"
)


def test_a_private_address_in_an_error_never_reaches_github(box):
    """SF5: an error tail from docker, git or gh names the network it came
    through; the posted report names none of it (CLAUDE.md, "Public
    repository")."""
    original = box._docker

    def docker(args):
        if args[0] == "pull":
            return 1, "", LEAKY
        return original(args)

    box._docker = docker
    _run(box, "--only", "install", "--post")
    posted = [c for c in box.log if c[:3] == ["gh", "issue", "comment"]]
    assert len(posted) == 1
    body = Path(posted[0][posted[0].index("--body-file") + 1]).read_text(
        encoding="utf-8"
    )
    for private in (
        "10.20.30.40",
        "proxy.corp",
        "build.internal",
        "fd12:3456::7",
        "fe80::1",
        "172.20.0.5",
        "100.64.1.2",
    ):
        assert private not in body
    for kept in ("04:57:42", "~/.local/bin/uvx", "127.0.0.1", "0.0.0.0", "pypi.org"):
        assert kept in body


def test_a_report_that_still_names_a_private_address_is_not_posted(
    box, monkeypatch, capsys
):
    """SF5: the last guard, should the scrubbing ever miss one."""
    monkeypatch.setattr(checks, "_scrub", lambda text: text)
    original = box._docker

    def docker(args):
        if args[0] == "pull":
            return 1, "", LEAKY
        return original(args)

    box._docker = docker
    assert _run(box, "--only", "install", "--post") == 1
    assert _writes(box) == []
    assert "private network address" in capsys.readouterr().err


def test_a_failed_sweep_says_what_may_be_left(box, capsys):
    """N6: the sweep's docker ps fails: the run says which containers may be
    left, and how to remove them."""
    box.ps_fails = True
    _run(box, "--only", "install")
    command = "docker rm -f -v $(docker ps -aq --filter label=op-mcp-rc-test="
    assert command in _report(box)
    assert command in capsys.readouterr().err


def test_the_harness_settings_reach_the_tag_suite_too(box, monkeypatch):
    """N5: the container `test` starts and the one the tag's suite looks for
    are the same: the image and boot timeout of the environment reach both."""
    image = "openproject/openproject:17.0.3"
    monkeypatch.setenv("OPENPROJECT_DOCKER_IMAGE", image)
    monkeypatch.setenv("OPENPROJECT_DOCKER_BOOT_TIMEOUT", "1200")
    started = []
    monkeypatch.setattr(
        box,
        "openproject",
        lambda top, image: (
            started.append(image) or FakeBox.openproject(box, top, image)
        ),
    )
    _run(box, "--only", "tools,install")
    env = next(e for a, e in box.envs if "pytest" in a)
    assert env["OPENPROJECT_DOCKER_IMAGE"] == image
    assert env["OPENPROJECT_DOCKER_BOOT_TIMEOUT"] == "1200"
    assert started == [image]


def test_an_image_setting_that_isnt_an_image_is_refused(box, monkeypatch, capsys):
    monkeypatch.setenv("OPENPROJECT_DOCKER_IMAGE", "not an image; rm -rf")
    assert _run(box, "--only", "publication") == 2
    assert "OPENPROJECT_DOCKER_IMAGE" in capsys.readouterr().err


def test_a_signal_while_posting_posts_nothing(tmp_path):
    """Observation: a stop during the plan's lookup goes through the
    interrupted path (exit 130, nothing posted), not the default action."""
    body = """
box = t._make_box(top)
lookup = box._gh


def gh(args):
    if args[:2] == ["issue", "list"]:
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(0.5)
    return lookup(args)


box._gh = gh
code = t.checks.main([t.RC, "--only", "publication", "--post"], box)
(top / "posted").write_text(
    str(len([c for c in box.log if c[:3] == ["gh", "issue", "comment"]]))
)
sys.exit(code)
"""
    process, top = _child(tmp_path, body, stderr=subprocess.DEVNULL)
    assert process.wait(timeout=60) == 130
    assert (top / "posted").read_text(encoding="utf-8") == "0"


# --- the sixth review's findings (#566, PR #607) ------------------------------


def test_a_stop_during_the_comment_says_it_may_be_posted(box, capsys):
    """S1: once `gh issue comment` runs, the comment may be on GitHub when
    the stop comes: the run says so, and doesn't claim it wasn't posted."""
    answer = box._gh

    def gh(args):
        if args[:2] == ["issue", "comment"]:
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(0.5)
        return answer(args)

    box._gh = gh
    assert _run(box, "--only", "publication", "--post") == 130
    err = capsys.readouterr().err
    assert "may have been posted" in err
    assert "not posted" not in err


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        (
            "Get https://registry.internal.example-corp.ch/v2/: x509",
            "Get https://<private host>/v2/: x509",
        ),
        ("lookup nas.lan: no such host", "lookup <private host>: no such host"),
        ("proxy.CORP.example:3128", "<private host>:3128"),
    ],
)
def test_a_host_with_a_private_label_is_replaced_whole(text, shown):
    """S2: any label of a private suffix hides the whole name, not only up
    to that label."""
    assert checks._scrub(text) == shown


@pytest.mark.parametrize(
    "text",
    [
        "url=http%3A%2F%2F10.0.0.5%3A3128",
        "host_10.0.0.5 and v10.0.0.5",
        "192.168.001.005",
        "proxy http%3A%2F%2F%5Bfd12%3A3456%3A%3A1%5D%3A3128",
    ],
)
def test_the_other_forms_of_a_private_address_are_scrubbed(text):
    """Nit 2: percent-encoded, right after a letter or `_`, leading zeros.
    Nit 1: the last guard sees them on the raw text, and not after the
    scrub."""
    assert checks._private_addresses(text)
    scrubbed = checks._scrub(text)
    assert "<private address>" in urllib.parse.unquote(scrubbed)
    assert checks._private_addresses(scrubbed) == []


def test_public_and_loopback_addresses_stay():
    text = "8.8.8.8, 127.0.0.1, 0.0.0.0, ::1, 2606:4700::1111, 16.6.1.0, 12:34:56"
    assert checks._scrub(text) == text
    assert checks._private_addresses(text) == []


def test_a_command_that_asks_on_the_terminal_fails_at_once(tmp_path):
    """Nit 3: a command asking on the terminal (ssh's passphrase, through a
    git insteadOf) has no terminal to wait on: it fails at once, not at its
    timeout, stopped in a background process group."""
    import pty

    master, slave = pty.openpty()
    name = os.ttyname(slave)
    body = f"""
fd = os.open({name!r}, os.O_RDWR)  # the session's controlling terminal now
started = time.monotonic()
status, _, _ = t.checks.Box().run(
    ["sh", "-c", "printf 'Passphrase: ' > /dev/tty; read x < /dev/tty; echo answered"],
    timeout=8,
)
(top / "result").write_text(f"{{status}} {{time.monotonic() - started:.1f}}")
"""

    def drain() -> None:  # a terminal shows what is written to it
        with contextlib.suppress(OSError):
            while os.read(master, 1024):
                pass

    threading.Thread(target=drain, daemon=True).start()
    try:
        process, top = _child(tmp_path, body, start_new_session=True)
        assert process.wait(timeout=60) == 0
    finally:
        os.close(slave)
        os.close(master)
    status, seconds = (top / "result").read_text(encoding="utf-8").split()
    assert status != "124"
    assert float(seconds) < 4


def test_a_live_step_s_teardown_output_is_still_read(tmp_path):
    """Nit 5: after a Ctrl-C, the step's output is still read while it tears
    down: more than a pipe holds doesn't block it until GRACE."""
    done = tmp_path / "finished"
    step = tmp_path / "step.py"
    step.write_text(
        f"""
import signal, sys, time
def teardown(*_):
    sys.stdout.write("x" * 512 * 1024 + "\\n")
    sys.stdout.flush()
    open({str(done)!r}, "w").write("ok")
    sys.exit(1)
signal.signal(signal.SIGINT, teardown)
print("started", flush=True)
time.sleep(60)
""",
        encoding="utf-8",
    )
    body = f"""
import threading

t.checks.GRACE = 20
t.checks._write = lambda stream, text: None
threading.Timer(1, lambda: os.kill(os.getpid(), signal.SIGINT)).start()
started = time.monotonic()
try:
    t.checks.Box().run([sys.executable, {str(step)!r}], live=True, timeout=60)
except KeyboardInterrupt:
    pass
(top / "seconds").write_text(str(time.monotonic() - started))
"""
    process, top = _child(tmp_path, body)
    assert process.wait(timeout=60) == 0
    assert done.read_text(encoding="utf-8") == "ok"
    assert float((top / "seconds").read_text(encoding="utf-8")) < 10


IMAGES = {
    "openproject/openproject:17.0.3": "openproject/openproject:17.0.3",
    "localhost:5000/openproject/openproject:17": "<registry>/openproject/openproject:17",
    "openproject/openproject@sha256:" + "a" * 64: "openproject/openproject@sha256:"
    + "a" * 64,
    "registry.example.com:5000/op/openproject:17@sha256:"
    + "b" * 64: "<registry>/op/openproject:17@sha256:" + "b" * 64,
    "mirror:5000/openproject:17": "<registry>/openproject:17",
}


@pytest.mark.parametrize("image", IMAGES)
@pytest.mark.parametrize("given", ["--image", "OPENPROJECT_DOCKER_IMAGE"])
def test_an_image_the_harness_takes_is_taken(box, monkeypatch, image, given):
    """Nit 6: a registry with a port and a digest are images too; the name
    shown on GitHub hides the registry the check recognised."""
    if given == "--image":
        assert _run(box, "--only", "publication", "--image", image) == 0
    else:
        monkeypatch.setenv(given, image)
        assert _run(box, "--only", "publication") == 0
    assert checks.guide.public_image(image) == IMAGES[image]


@pytest.mark.parametrize(
    "image", ["-v/x:1", "openproject/openproject", "OpenProject/x:1", "a b:1", "x:"]
)
def test_an_image_that_isnt_one_is_refused(box, image, capsys):
    assert _run(box, "--only", "publication", f"--image={image}") == 2
    assert "is not an image" in capsys.readouterr().err


# --- the seventh review's findings (#566, PR #607) ----------------------------


# A pyproject marker, and its METADATA line as hatchling writes it
# (str(packaging.Requirement), then `(M) and extra == 'dev'` for an extra).
SPELLINGS = [
    (
        "tomli>=2; (os_name == 'nt' or python_version < '3.15')",
        'tomli>=2; os_name == "nt" or python_version < "3.15"',
        'tomli>=2; (os_name == "nt" or python_version < "3.15") and extra == \'dev\'',
    ),
    (
        "tomli>=2; (python_version < '3.15')",
        'tomli>=2; python_version < "3.15"',
        "tomli>=2; (python_version < \"3.15\") and extra == 'dev'",
    ),
    (
        "tomli>=2; os_name == 'nt' and (python_version < '3.15')",
        'tomli>=2; os_name == "nt" and python_version < "3.15"',
        'tomli>=2; (os_name == "nt" and python_version < "3.15") and extra == \'dev\'',
    ),
    (
        "tomli>=2; (os_name == 'nt' and python_version < '3.15') or sys_platform == 'win32'",
        'tomli>=2; (os_name == "nt" and python_version < "3.15") or sys_platform == "win32"',
        'tomli>=2; ((os_name == "nt" and python_version < "3.15") or sys_platform == "win32")'
        " and extra == 'dev'",
    ),
]


@pytest.mark.parametrize(("tagged", "main", "extra"), SPELLINGS)
@pytest.mark.parametrize("under", ["main", "dev"])
def test_redundant_parentheses_are_one_spelling(tagged, main, extra, under):
    """N1: packaging drops the parentheses around a whole marker and around
    a single comparison; the tag's marker may have them."""
    head = "Metadata-Version: 2.4\nName: op-mcp\nRequires-Python: >=3.14\n"
    if under == "main":
        pyproject = (
            f'[project]\nrequires-python = ">=3.14"\ndependencies = ["{tagged}"]\n'
        )
        metadata = head + f"Requires-Dist: {main}\n"
    else:
        pyproject = (
            '[project]\nrequires-python = ">=3.14"\ndependencies = []\n'
            f'[project.optional-dependencies]\ndev = ["{tagged}"]\n'
        )
        metadata = head + f"Provides-Extra: dev\nRequires-Dist: {extra}\n"
    assert checks._metadata_differs(metadata, pyproject) == []


def test_parentheses_that_decide_precedence_still_count():
    pyproject = (
        '[project]\nrequires-python = ">=3.14"\n'
        "dependencies = [\"tomli>=2; (os_name == 'nt' or python_version < '3.15') "
        "and sys_platform == 'win32'\"]\n"
    )
    metadata = (
        "Metadata-Version: 2.4\nName: op-mcp\nRequires-Python: >=3.14\n"
        'Requires-Dist: tomli>=2; os_name == "nt" or python_version < "3.15" '
        'and sys_platform == "win32"\n'
    )
    assert checks._metadata_differs(metadata, pyproject)


def test_a_decoded_word_cant_break_the_reports_table():
    """N2: a percent-encoded word naming a private host or address is
    replaced whole: its decoding can't put `|`, a newline or a backtick
    into a table cell."""
    for row in (
        "| tools | x | ❌ | Get http://nexus.corp/x%7Cy%0A%60z: refused |",
        "| tools | x | ❌ | proxy=http%3A%2F%2F10.0.0.5%3A3128%2Fa%7Cb |",
    ):
        scrubbed = checks._scrub(row)
        assert scrubbed.count("|") == row.count("|")
        assert "\n" not in scrubbed and "`" not in scrubbed
        assert "<private" in scrubbed


def test_a_command_gets_no_input_from_the_terminal(tmp_path):
    """N3: a command that isn't live reads nothing of the run's own input
    (the terminal): a read ends at once."""
    body = """
status, out, _ = t.checks.Box().run(
    ["sh", "-c", "if read x; then echo got:$x; else echo nothing; fi"], timeout=10
)
(top / "out").write_text(out)
"""
    process, top = _child(tmp_path, body, stdin=subprocess.PIPE, text=True)
    process.communicate("typed by the user\n", timeout=60)
    assert (top / "out").read_text(encoding="utf-8") == "nothing\n"


def test_a_registry_docker_cant_read_is_neither_taken_nor_shown(box, capsys):
    """N4: a first component with a dot is a registry to Docker, whatever
    its characters: never shown, and refused when it isn't a host name."""
    image = "my_reg.corp/openproject/openproject:17"
    assert checks.guide.public_image(image) == "<registry>/openproject/openproject:17"
    assert _run(box, "--only", "publication", f"--image={image}") == 2
    assert "is not an image" in capsys.readouterr().err


def test_a_failed_comment_may_still_be_on_github(box, capsys):
    """N6: gh ran and failed (a timeout, a 5xx after GitHub stored the
    comment): the run doesn't claim it wasn't posted."""
    answer = box._gh

    def gh(args):
        if args[:2] == ["issue", "comment"]:
            return 1, "", "HTTP 502: Bad Gateway"
        return answer(args)

    box._gh = gh
    assert _run(box, "--only", "publication", "--post") == 1
    err = capsys.readouterr().err
    assert "may not have been posted" in err
    assert f"check the test plan ({PLAN}) before running again" in err
    assert "not posted:" not in err


# --- Linux CI: the signal races (#566, PR #607) -------------------------------


def test_a_signal_right_after_a_step_starts_still_stops_it(tmp_path):
    """A stop signal that lands as soon as the step's process has started,
    before Box.run waits on it, still stops the step's group, and the run
    exits 130 at once."""
    body = """
import subprocess


class Popen(subprocess.Popen):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        (top / "child.pid").write_text(str(self.pid))
        os.kill(os.getpid(), signal.SIGTERM)


t.checks.subprocess.Popen = Popen


def part(s):
    s.box.run(["sleep", "30"], live=True, timeout=600)


t.checks.RUNNERS["publication"] = part
sys.exit(t.checks.main([t.RC, "--only", "publication"], Box()))
"""
    process, top = _child(tmp_path, body)
    started = time.monotonic()
    assert process.wait(timeout=60) == 130
    assert time.monotonic() - started < 20
    assert _gone(int((top / "child.pid").read_text(encoding="utf-8")))


def test_a_step_killed_at_the_end_of_its_grace_is_reaped(tmp_path):
    """A stopped step that ignores SIGINT gets its group's SIGKILL after
    GRACE; the step is reaped then, not left a zombie of the run."""
    body = """
import threading

t.checks.GRACE = 1
pidfile = top / "child.pid"
stops = t.checks._Stops()
stops.install()
threading.Timer(1, lambda: os.kill(os.getpid(), signal.SIGTERM)).start()
try:
    t.checks.Box().run(
        ["sh", "-c", f"trap '' INT; echo $$ > {pidfile}; while :; do sleep 1; done"],
        live=True,
        timeout=60,
    )
except KeyboardInterrupt:
    pass
finally:
    stops.restore()
try:
    os.waitpid(int(pidfile.read_text()), os.WNOHANG)
    left = "a zombie"
except ChildProcessError:
    left = "reaped"
(top / "left").write_text(left)
"""
    process, top = _child(tmp_path, body, stderr=subprocess.DEVNULL)
    assert process.wait(timeout=60) == 0
    assert (top / "left").read_text(encoding="utf-8") == "reaped"
