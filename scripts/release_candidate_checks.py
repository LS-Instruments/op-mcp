"""The machine part of a release candidate's test (#566).

    uv run --no-project scripts/release_candidate.py test X.Y.ZrcN
        [--only PART[,PART...]] [--skip PART[,PART...]] [--post] [--issue N]
        [--image OPENPROJECT_IMAGE] [--address IPV4]

Runs, once the candidate is published, every check of its test plan a
machine can do, one part after the other, and reports each check as passed,
failed, to look at, or skipped. The report goes to
`.release/X.Y.ZrcN/test/report.md` (git-ignored) and, with `--post`, as a
comment on the candidate's test plan: the only thing this command writes
outside this machine. It never tags, pushes, publishes or releases.

The parts (the first five run by default, in this order):

- `publication`: PyPI has the candidate (its one wheel, the pure-Python
  one, and an sdist), and a final stays
  its default; GHCR has its tag, and `latest`, `X.Y` and `X` don't name it;
  its GitHub release is a published prerelease, not *Latest*, with its four
  assets; the `release` branch is still at the newest final; the extension
  in the release names the candidate (manifest and pin), and so does the
  skill zip; the extension and the image are attested by the release
  workflow on the tag.
- `tools`: the published wheel's `openproject_mcp/` is the tag's, file for
  file (git blob hashes), with nothing beside it but its dist-info, and the
  tag's entry points, requirements and requires-python; then the tag's integration suite against an
  OpenProject container (tests/openproject_container.py, kept and shared:
  OPENPROJECT_DOCKER=1, OPENPROJECT_DOCKER_KEEP=1), from a temporary
  worktree of the tag.
- `evals`: the agent evals with and without the skill
  (scripts/run_evals.py, in the same worktree, on the same container), on a
  claude.ai subscription login only: run_evals refuses an API key.
- `install`: `uvx` and `uv tool install` from PyPI (each `--version`, an
  MCP handshake over stdio and a `test_connection` against the container),
  `op-mcp --help`'s options, HTTP without Docker (on 127.0.0.1, a client
  key, its refusals), the GHCR image over HTTP (healthy, a client key, and
  the refusals the docs promise: no key 401, an unlisted Host 421, a
  foreign Origin 403, GET /mcp 405, no MCP_API_KEYS, 0.0.0.0 without
  MCP_ALLOWED_HOSTS), and the plugin's pins at the tag.
- `upgrade`: the same stdio command, then the same Docker settings, on the
  last release and on the candidate.
- `client-check` (only when named): the client check's OpenProject for the
  person's part, `op-mcp-client-check` at http://ADDRESS:8080, with made-up
  data in private projects with their types and modules on; its numbers go
  to `.release/X.Y.ZrcN/client-check.json` and its admin password to a
  private file beside it, and the guide is rendered with them (posted with
  `--post`).
- `client-check-cleanup` (only when named): removes that container, and its
  data with it, before the tester switches Claude Desktop back.

One OpenProject container runs at a time, besides the client check's when
it is named: the harness's, which is kept (another session may share it;
this command never stops it). The command's own containers are named
`op-mcp-rc-test-…` and always removed. Commands run from argument lists,
never through a shell; each command a step runs has a process group of
its own. Secrets (API
keys, client keys, the password) never reach the report, nor does the
organisation's network (private addresses and host names in an error tail):
it is checked for them before it is posted.

Standard library only, besides git, gh, uv, docker, and claude for the
evals.
"""

from __future__ import annotations

import argparse
import base64
import configparser
import contextlib
import email.parser
import hashlib
import http.client
import importlib.util
import io
import ipaddress
import json
import os
import posixpath
import re
import secrets
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import urllib.parse
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import urlencode, urlsplit

HERE = Path(__file__).resolve().parent
REPO = "LS-Instruments/op-mcp"
REPO_URL = f"https://github.com/{REPO}.git"
IMAGE = "ghcr.io/ls-instruments/op-mcp"
GHCR_REPOSITORY = "ls-instruments/op-mcp"
PYPI_JSON = "https://pypi.org/pypi/op-mcp/json"
PYPI_INDEX = "https://pypi.org/simple"
WORKFLOW = f"{REPO}/.github/workflows/release.yml"
SMOKE = HERE / "mcp_stdio_smoke.py"
STATE_DIR = ".release"
PARTS = ("publication", "tools", "evals", "install", "upgrade")
EXTRA = ("client-check", "client-check-cleanup")
CLIENT_CHECK = "op-mcp-client-check"
CLIENT_CHECK_LABEL = "op-mcp-client-check"
OWN_LABEL = "op-mcp-rc-test"  # its value: the run's own id (Session.own_label)
PASS, FAIL, LOOK, SKIP = "pass", "fail", "look", "skip"
SYMBOL = {PASS: "✅", FAIL: "❌", LOOK: "⚠️", SKIP: "➖"}
ASSETS = (
    "op-mcp.mcpb",
    "openproject-project-management.zip",
    "op_mcp-{version}-py3-none-any.whl",
    "op_mcp-{version}.tar.gz",
)
MANIFEST_ACCEPT = ", ".join(
    [
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    ]
)
# The options README.md names for `op-mcp` ("Running the server").
HELP_OPTIONS = ("--transport", "--host", "--port", "--env-file", "--version")
# How far below the documented baseline (docs/agent-evals.md) the with-skill
# mean may fall before a person looks at it.
EVAL_TOLERANCE = 0.10
# How long a live step's process group has to clean up after a SIGINT (a
# timeout, a Ctrl-C, a SIGTERM) before what is left gets a SIGKILL.
GRACE = 120
# The run's stop signals (_Stops); SIGHUP isn't on Windows (#507).
_STOP_SIGNALS = {
    getattr(signal, name)
    for name in ("SIGINT", "SIGTERM", "SIGHUP")
    if hasattr(signal, name)
}
# Settings of the developer's own that must not reach a child: another
# index, another OpenProject, another server.
_DROPPED = re.compile(
    r"^(VIRTUAL_ENV|UV_INDEX.*|UV_DEFAULT_INDEX|UV_EXTRA_INDEX_URL|UV_FIND_LINKS"
    r"|UV_NO_INDEX|UV_OFFLINE|UV_PYTHON|UV_TOOL_DIR|UV_TOOL_BIN_DIR"
    r"|UV_PROJECT_ENVIRONMENT|PIP_.*|OPENPROJECT_.*|MCP_.*|OP_MCP_.*|FASTMCP_.*"
    r"|ANTHROPIC_API_KEY|ANTHROPIC_AUTH_TOKEN)$"
)


def _load(name: str) -> ModuleType:
    """A script beside this one."""
    path = HERE / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"_rc_checks_{name}", path)
    if spec is None or spec.loader is None or not path.is_file():
        raise SystemExit(f"release_candidate test: {path} is missing.")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


release_checks = _load("release_checks")
guide = _load("release_candidate_guide")


class Stop(Exception):
    """A part can't go on; the message says why."""


@dataclass
class Check:
    name: str
    status: str
    note: str = ""


@dataclass
class Outcome:
    part: str
    checks: list[Check]
    seconds: float
    details: str = ""  # Markdown, shown folded under the table


# --- what the checks run and ask through; the tests replace it -----------------


class Handle:
    """A server process started in the background (spawn)."""

    def __init__(self, process: subprocess.Popen[bytes], log: Path):
        self.process = process
        self.log = log

    def alive(self) -> bool:
        return self.process.poll() is None

    def output(self) -> str:
        try:
            return self.log.read_text(errors="replace", encoding="utf-8")
        except OSError:
            return ""

    def stop(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(10)


class Box:
    """Processes, HTTP, time and progress. Every command is an argument
    list, run without a shell."""

    def run(
        self,
        args: list[str],
        *,
        env: dict[str, str] | None = None,
        cwd: Path | None = None,
        timeout: float = 600,
        live: bool = False,
    ) -> tuple[int, str, str]:
        """(exit status, stdout, stderr). live: each line is shown as it
        comes (stderr merged into stdout). A timeout is exit status 124.

        Every command run here has a process group of its own, so a
        terminal's Ctrl-C reaches only this process (_Stops). A command that
        isn't live runs in a session of its own, without the terminal, and
        gets its group killed at its timeout or at the run's
        KeyboardInterrupt; a live one gets SIGINT and GRACE first (_live)."""
        if live:
            return self._live(args, env, cwd, timeout)
        process: subprocess.Popen[str] | None = None
        try:
            with _held():  # a stop now comes once it can be waited on
                process = subprocess.Popen(
                    args,
                    env=env,
                    cwd=cwd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    errors="replace",
                    # A session of its own and no input: no terminal, so a prompt
                    # (ssh's passphrase, through a git insteadOf) fails at once
                    # rather than waiting until the command's timeout. The
                    # session's process group is killed as a whole (_end).
                    stdin=subprocess.DEVNULL,
                    start_new_session=True,
                    encoding="utf-8",
                )
            out, err = process.communicate(timeout=timeout)
        except FileNotFoundError:
            return 127, "", f"{args[0]}: not found"
        except subprocess.TimeoutExpired:
            assert process is not None
            out, _ = _end(process)
            return 124, out, f"timed out after {timeout:.0f}s"
        except KeyboardInterrupt:
            if process is not None:
                _end(process)
            raise
        return process.returncode, out, err

    def _live(
        self,
        args: list[str],
        env: dict[str, str] | None,
        cwd: Path | None,
        timeout: float,
    ) -> tuple[int, str, str]:
        process: subprocess.Popen[str] | None = None

        def signal_group(number: int) -> None:
            assert process is not None
            _signal_group(process, number)

        def stop() -> None:
            """A SIGINT first, as a Ctrl-C would send: pytest tears its
            scratch projects down. Then, after GRACE at most, a SIGKILL for
            what is left in the group (a child holding the output open), and
            the step reaped."""
            assert process is not None
            try:
                signal_group(signal.SIGINT)
                with contextlib.suppress(subprocess.TimeoutExpired):
                    process.wait(timeout=GRACE)
            finally:
                signal_group(signal.SIGKILL)
                with contextlib.suppress(subprocess.TimeoutExpired):
                    process.wait(timeout=10)

        # Who stops the step, the timer or the main thread, is decided once,
        # under the lock: the step gets one SIGINT, never two (a second
        # Ctrl-C makes pytest abort its teardown).
        claim = threading.Lock()
        done = threading.Event()  # the step ended, or the main thread stops it
        expired = threading.Event()  # the timer stops it
        cancelled = threading.Event()

        def expire() -> None:
            # Not process.poll(): the direct child may have exited while one
            # of its own keeps the output open; the step isn't done then.
            if cancelled.wait(timeout):
                return
            with claim:
                if done.is_set():
                    return
                expired.set()
            stop()

        lines: list[str] = []

        def read() -> None:
            # In a thread of its own, so the output is still read while the
            # step tears down after a Ctrl-C: a full pipe would block it.
            assert process is not None and process.stdout is not None
            for line in process.stdout:
                lines.append(line)
                _write("stderr", f"    {line}")

        reader = _quiet_thread(read)
        timer = _quiet_thread(expire)
        try:
            with _held():  # a stop now comes once the step can be stopped
                process = subprocess.Popen(
                    args,
                    env=env,
                    cwd=cwd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    errors="replace",
                    # Its own process group: `uv run` starts pytest or
                    # run_evals as a child, which a timeout must stop too.
                    process_group=0,
                    encoding="utf-8",
                )
                reader.start()
                timer.start()
            reader.join()
            status = process.wait()
            with claim:
                done.set()
        except FileNotFoundError:
            return 127, "", f"{args[0]}: not found"
        except KeyboardInterrupt:
            if process is None:
                raise
            # The terminal's Ctrl-C reaches only this process: pass it on, so
            # the tests clean up after themselves, then stop what is left.
            # When the timer has stopped the step already, its SIGINT and
            # GRACE are under way: wait for them, and send nothing more. Later
            # signals are only counted (_Stops), so nothing cuts this short.
            cancelled.set()
            with claim:
                timers = expired.is_set()
                done.set()
            if timers:
                timer.join()
            else:
                stop()
            raise
        finally:
            cancelled.set()
        if expired.is_set():  # whatever the child's own exit status
            return 124, "".join(lines), f"timed out after {timeout:.0f}s"
        return status, "".join(lines), ""

    def spawn(
        self, args: list[str], *, env: dict[str, str], cwd: Path, log: Path
    ) -> Handle:
        with log.open("wb") as out:
            process = subprocess.Popen(
                args, env=env, cwd=cwd, stdout=out, stderr=subprocess.STDOUT
            )
        return Handle(process, log)

    def http(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        body: bytes | None = None,
        timeout: float = 30,
    ) -> tuple[int, dict[str, str], bytes]:
        """(status, headers in lower case, body). Follows a GET's redirects
        to https. A Host header given is sent as given."""
        for _ in range(6):
            parts = urlsplit(url)
            if parts.scheme == "https":
                connection: http.client.HTTPConnection = http.client.HTTPSConnection(
                    parts.hostname or "",
                    parts.port,
                    timeout=timeout,
                    context=ssl.create_default_context(),
                )
            elif parts.scheme == "http":
                connection = http.client.HTTPConnection(
                    parts.hostname or "", parts.port, timeout=timeout
                )
            else:
                raise Stop(f"Not an http(s) URL: {url}")
            target = parts.path or "/"
            if parts.query:
                target += f"?{parts.query}"
            try:
                connection.request(method, target, body=body, headers=headers or {})
                response = connection.getresponse()
                data = response.read()
                found = {k.lower(): v for k, v in response.getheaders()}
            finally:
                connection.close()
            location = found.get("location", "")
            if (
                method == "GET"
                and response.status in (301, 302, 303, 307, 308)
                and location.startswith("https://")
            ):
                url = location
                headers = {
                    k: v
                    for k, v in (headers or {}).items()
                    if k.lower() != "authorization"
                }
                continue
            return response.status, found, data
        raise Stop(f"Too many redirects from {url}")

    def openproject(self, top: Path, image: str | None) -> tuple[str, str, str]:
        """The harness's kept OpenProject container, started if it isn't
        running: (URL, admin API key, OpenProject version)."""
        path = top / "tests" / "openproject_container.py"
        spec = importlib.util.spec_from_file_location("_rc_checks_container", path)
        if spec is None or spec.loader is None or not path.is_file():
            raise Stop(f"{path} is missing.")
        sys.path.insert(0, str(path.parent))  # it imports file_lock, beside it
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        instance = module.start(image=image, keep=True, progress=self.progress)
        return instance.url, instance.api_key, instance.core_version or "?"

    def progress(self, message: str) -> None:
        _write("stderr", f"[rc-test {time.strftime('%H:%M:%S')}] {message}\n")

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def clock(self) -> float:
        return time.monotonic()

    def free_port(self) -> int:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return int(s.getsockname()[1])

    def lan_address(self) -> str | None:
        """This machine's address on its network, if it has one (no packet
        is sent: a UDP socket only picks the route)."""
        with (
            contextlib.suppress(OSError),
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s,
        ):
            s.connect(("192.0.2.1", 9))
            address = s.getsockname()[0]
            if not ipaddress.ip_address(address).is_loopback:
                return str(address)
        return None

    def refused(self, address: str, port: int) -> bool:
        """Whether nothing listens there."""
        try:
            with socket.create_connection((address, port), timeout=3):
                return False
        except OSError:
            return True


def _write(stream: str, text: str) -> None:
    """Writes to sys.stdout or sys.stderr. Once the terminal is gone (EIO
    after a hang-up), that stream writes to os.devnull from then on: the run
    goes on to its report, and Python's own last flush fails no more (an
    exit status of 120)."""
    try:
        out = getattr(sys, stream)
        out.write(text)
        out.flush()
    except OSError:
        setattr(sys, stream, open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115


def _quiet_thread(target: Callable[[], None]) -> threading.Thread:
    """A daemon thread that never takes the run's stop signals: the kernel
    hands a process's signal to any thread not blocking it, and only one in
    the main thread wakes a wait there (Linux)."""

    def run() -> None:
        if hasattr(signal, "pthread_sigmask"):
            signal.pthread_sigmask(signal.SIG_BLOCK, _STOP_SIGNALS)
        target()

    return threading.Thread(target=run, daemon=True)


@contextlib.contextmanager
def _held() -> Iterator[None]:
    """No KeyboardInterrupt from the run's stop signals in here: one that
    comes is raised on leaving, once what it must stop is in hand (a
    process started, its threads running)."""
    stops = _Stops.active
    if stops is None:
        yield
        return
    stops.holding += 1
    try:
        yield
    finally:
        stops.holding -= 1
        if not stops.holding and stops.deferred:
            stops.deferred = False
            raise KeyboardInterrupt


def _signal_group(process: subprocess.Popen[str], number: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, number)


def _end(process: subprocess.Popen[str]) -> tuple[str, str]:
    """A command's whole group killed, and what it wrote. A child that left
    the group (setsid) may hold the output open: not waited for long."""
    _signal_group(process, signal.SIGKILL)
    try:
        return process.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        return "", ""


def child_env(**extra: str) -> dict[str, str]:
    """This environment without the settings that would point a child at
    another index, OpenProject or server, plus `extra`."""
    env = {k: v for k, v in os.environ.items() if not _DROPPED.match(k)}
    env.update(extra)
    return env


# What uv needs to download and run the candidate, and nothing else: the
# code it runs was just downloaded, so no token or credential of the
# developer's reaches it (GH_TOKEN, cloud keys, the Claude login). uv's own
# index and Python settings stay out: every command names PyPI and the Python.
_DOWNLOAD_KEPT = re.compile(
    r"^(PATH|HOME|SYSTEMROOT|TMPDIR|TEMP|TMP|LANG|LC_ALL|LC_CTYPE|USERPROFILE"
    r"|APPDATA|LOCALAPPDATA|XDG_CACHE_HOME|XDG_DATA_HOME|XDG_BIN_HOME"
    r"|UV_CACHE_DIR|UV_PYTHON_INSTALL_DIR|UV_PYTHON_CACHE_DIR|UV_NATIVE_TLS"
    r"|UV_HTTP_TIMEOUT|SSL_CERT_FILE|SSL_CERT_DIR"
    r"|(?i:https?_proxy|all_proxy|no_proxy))$"
)


def download_env(**extra: str) -> dict[str, str]:
    """The environment of the candidate's code as uvx or uv tool install
    fetches and runs it: an allow-list (_DOWNLOAD_KEPT), plus `extra`."""
    env = {k: v for k, v in os.environ.items() if _DOWNLOAD_KEPT.match(k)}
    env.update(extra)
    return env


def server_env(**extra: str) -> dict[str, str]:
    """A server's whole environment: the basics only (nothing from the
    developer's settings), plus `extra`."""
    kept = ("PATH", "HOME", "SYSTEMROOT", "TMPDIR", "LANG")
    env = {k: os.environ[k] for k in kept if k in os.environ}
    env.update(extra)
    return env


# --- the session: the candidate, and what its parts share ----------------------


@dataclass
class Session:
    box: Box
    top: Path
    version: str
    image: str | None = None  # the OpenProject image, else the harness's default
    address: str = "127.0.0.1"
    post: bool = False
    issue: int | None = None  # the test plan's number, when given
    secrets: set[str] = field(default_factory=set)
    _tags: dict[str, str] | None = None
    _commit: str | None = None
    _pypi: dict | None = None
    _workspace: Path | None = None
    _openproject: tuple[str, str, str] | None = None
    _scratch: Path | None = None
    cleanups: list[Callable[[], None]] = field(default_factory=list)
    run_id: str = field(default_factory=lambda: secrets.token_hex(6))
    containers_started: bool = False  # the sweep looks for them only then
    left_behind: str = ""  # what a failed sweep may have left

    @property
    def own_label(self) -> str:
        return f"{OWN_LABEL}={self.run_id}"

    @property
    def final(self) -> str:
        return str(release_checks.final_of(self.version))

    @property
    def number(self) -> int:
        return int(release_checks.CANDIDATE.fullmatch(self.version)[4])

    @property
    def tag(self) -> str:
        return f"v{self.version}"

    @property
    def folder(self) -> Path:
        return self.top / STATE_DIR / self.version

    @property
    def logs(self) -> Path:
        path = self.folder / "test"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def scratch(self) -> Path:
        """A private temporary directory, removed at the end."""
        if self._scratch is None:
            self._scratch = Path(tempfile.mkdtemp(prefix="op-mcp-rc-test-"))
            path = self._scratch
            self.cleanups.append(lambda: shutil.rmtree(path, ignore_errors=True))
        return self._scratch

    def run(self, args: list[str], **options) -> tuple[int, str, str]:
        return self.box.run(args, **options)

    def git(self, *args: str) -> str:
        status, out, err = self.run(["git", *args], cwd=self.top)
        if status:
            raise Stop(f"git {' '.join(args[:2])} failed: {(err or out).strip()}")
        return out

    def gh(self, *args: str) -> str:
        status, out, err = self.run(["gh", *args], cwd=self.top)
        if status:
            raise Stop(f"gh {' '.join(args[:2])} failed: {(err or out).strip()}")
        return out

    # GitHub's tags, PyPI, the tag's commit.

    def tags(self) -> dict[str, str]:
        """GitHub's tags: name -> commit (peeled)."""
        if self._tags is None:
            out = self.git("ls-remote", "--tags", REPO_URL)
            found: dict[str, str] = {}
            for line in out.splitlines():
                sha, _, ref = line.partition("\t")
                name = ref.removeprefix("refs/tags/")
                if name.endswith("^{}"):
                    found[name[:-3]] = sha
                else:
                    found.setdefault(name, sha)
            self._tags = found
        return self._tags

    def finals(self) -> list[str]:
        found = []
        for name in self.tags():
            match = release_checks.FINAL.fullmatch(name.removeprefix("v"))
            if name.startswith("v") and match:
                found.append(match[0])
        return sorted(found, key=_numbers)

    def previous(self) -> str | None:
        """The last final release before the candidate's."""
        earlier = [f for f in self.finals() if _numbers(f) < _numbers(self.final)]
        return earlier[-1] if earlier else None

    def newest_final(self) -> str | None:
        finals = self.finals()
        return finals[-1] if finals else None

    def commit(self) -> str:
        """The tag's commit, fetched into this clone."""
        if self._commit is None:
            sha = self.tags().get(self.tag)
            if not sha:
                raise Stop(
                    f"GitHub has no tag {self.tag}: is {self.version} published?"
                )
            self.git("fetch", "--quiet", "--no-tags", REPO_URL, f"refs/tags/{self.tag}")
            self.git("cat-file", "-e", f"{sha}^{{commit}}")
            self._commit = sha
        return self._commit

    def show(self, path: str) -> str:
        return self.git("show", f"{self.commit()}:{path}")

    def python(self) -> str:
        return self.show(".python-version").strip()

    def pypi(self) -> dict:
        if self._pypi is None:
            status, _, body = self.box.http("GET", PYPI_JSON)
            if status != 200:
                raise Stop(f"PyPI answered {status} for {PYPI_JSON}")
            self._pypi = json.loads(body)
        return self._pypi

    def openproject(self) -> tuple[str, str, str]:
        """The harness's container: (URL, admin key, version)."""
        if self._openproject is None:
            self.box.progress("the harness's OpenProject container (kept, shared) ...")
            self._openproject = self.box.openproject(self.top, self.image)
            self.secrets.add(self._openproject[1])
        return self._openproject

    def workspace(self) -> Path:
        """A temporary worktree of the tag, with its dev environment."""
        if self._workspace is None:
            path = self.scratch() / f"op-mcp-{self.version}"
            commit = self.commit()
            self.box.progress(f"a worktree of {self.tag} in {path} ...")
            self.git("worktree", "add", "--quiet", "--detach", str(path), commit)

            def remove() -> None:
                self.box.run(
                    ["git", "worktree", "remove", "--force", str(path)], cwd=self.top
                )

            self.cleanups.append(remove)
            status, out, err = self.run(
                ["uv", "sync", "--locked", "--extra", "dev"],
                cwd=path,
                env=child_env(),
                timeout=900,
            )
            if status:
                raise Stop(
                    f"uv sync in the worktree failed: {(err or out).strip()[-300:]}"
                )
            self._workspace = path
        return self._workspace


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in version.split("."))


# --- publication -------------------------------------------------------------


def _ghcr_token(s: Session) -> str:
    query = urlencode(
        {"scope": f"repository:{GHCR_REPOSITORY}:pull", "service": "ghcr.io"}
    )
    status, _, body = s.box.http("GET", f"https://ghcr.io/token?{query}")
    if status != 200:
        raise Stop(f"GHCR's token endpoint answered {status}")
    return str(json.loads(body)["token"])


def _digest(s: Session, token: str, tag: str) -> str | None:
    status, headers, _ = s.box.http(
        "HEAD",
        f"https://ghcr.io/v2/{GHCR_REPOSITORY}/manifests/{tag}",
        headers={"Authorization": f"Bearer {token}", "Accept": MANIFEST_ACCEPT},
    )
    if status == 404:
        return None
    if status != 200:
        raise Stop(f"GHCR answered {status} for the tag {tag}")
    return headers.get("docker-content-digest")


def _download(s: Session, url: str, name: str) -> Path:
    status, _, body = s.box.http("GET", url, timeout=120)
    if status != 200:
        raise Stop(f"Downloading {name} answered {status}")
    path = s.scratch() / name
    path.write_bytes(body)
    return path


def publication(s: Session) -> Outcome:
    checks: list[Check] = []
    add = checks.append
    v = s.version

    # PyPI.
    data = s.pypi()
    files = _files(s)
    kinds = sorted({str(f.get("packagetype")) for f in files})
    _, wrong = _the_wheel(s)
    add(
        Check(
            f"PyPI has op-mcp=={v} (its one wheel, {_wheel_name(v)}, and an sdist)",
            PASS if "sdist" in kinds and not wrong else FAIL,
            wrong or ", ".join(kinds) or "not on PyPI",
        )
    )
    default = str(data.get("info", {}).get("version"))
    add(
        Check(
            "PyPI's default stays a final release (no `--pre` needed to skip the candidate)",
            PASS if default != v and release_checks.FINAL.fullmatch(default) else FAIL,
            f"default: {default}",
        )
    )

    # GHCR.
    token = _ghcr_token(s)
    digest = _digest(s, token, v)
    add(
        Check(
            f"GHCR has `{IMAGE}:{v}`",
            PASS if digest else FAIL,
            (digest or "missing")[:19],
        )
    )
    newest = s.newest_final()
    latest = _digest(s, token, "latest")
    expected = _digest(s, token, newest) if newest else None
    add(
        Check(
            "GHCR's `latest` is the newest final release, not the candidate",
            PASS if latest and latest != digest and latest == expected else FAIL,
            f"latest = {newest}"
            if latest == expected
            else f"latest {latest}, {newest} {expected}",
        )
    )
    major, minor = s.final.split(".")[:2]
    named = [
        t
        for t in (f"{major}.{minor}", major)
        if digest and _digest(s, token, t) == digest
    ]
    add(
        Check(
            f"`{major}.{minor}` and `{major}` don't name the candidate",
            FAIL if named else PASS,
            ", ".join(named) if named else "",
        )
    )

    # The GitHub release.
    release = json.loads(s.gh("api", f"repos/{REPO}/releases/tags/{s.tag}"))
    names = {a.get("name"): a for a in release.get("assets", [])}
    wanted = [a.format(version=v) for a in ASSETS]
    missing = [a for a in wanted if a not in names]
    add(
        Check(
            "The GitHub release is a published prerelease",
            PASS if release.get("prerelease") and not release.get("draft") else FAIL,
            f"prerelease {release.get('prerelease')}, draft {release.get('draft')}",
        )
    )
    add(
        Check(
            "It has the extension, the skill zip, the wheel and the sdist",
            FAIL if missing else PASS,
            "missing: " + ", ".join(missing) if missing else "",
        )
    )
    latest_release = s.gh(
        "api", f"repos/{REPO}/releases/latest", "--jq", ".tag_name"
    ).strip()
    add(
        Check(
            "The candidate isn't GitHub's *Latest* release",
            PASS if latest_release != s.tag else FAIL,
            f"Latest: {latest_release}",
        )
    )
    release_branch = (
        s.git("ls-remote", REPO_URL, "refs/heads/release").split("\t")[0].strip()
    )
    on_newest = newest and release_branch == s.tags().get(f"v{newest}")
    add(
        Check(
            "The `release` branch is still at the newest final release",
            PASS if on_newest else FAIL,
            f"at v{newest}" if on_newest else f"at {release_branch[:12]}",
        )
    )

    # The extension and the skill zip, as released.
    if "op-mcp.mcpb" in names:
        mcpb = _download(
            s, str(names["op-mcp.mcpb"]["browser_download_url"]), "op-mcp.mcpb"
        )
        with zipfile.ZipFile(mcpb) as bundle:
            manifest = json.loads(bundle.read("manifest.json"))
            project = bundle.read("pyproject.toml").decode()
        want = guide.bundle_version(v)
        pinned = f'"op-mcp=={v}"' in project
        add(
            Check(
                f"The extension is {want} and runs op-mcp=={v}",
                PASS if manifest.get("version") == want and pinned else FAIL,
                f"manifest {manifest.get('version')}, pin {'ok' if pinned else 'missing'}",
            )
        )
        status, out, err = s.run(
            [
                "gh", "attestation", "verify", str(mcpb), "-R", REPO,
                "--signer-workflow", WORKFLOW, "--source-ref", f"refs/tags/{s.tag}",
            ],
            timeout=120,
        )  # fmt: skip
        add(
            Check(
                "The extension is attested by the release workflow on the tag",
                PASS if status == 0 else FAIL,
                "" if status == 0 else (err or out).strip()[-200:],
            )
        )
    if "openproject-project-management.zip" in names:
        url = str(names["openproject-project-management.zip"]["browser_download_url"])
        skill = _download(s, url, "skill.zip")
        with zipfile.ZipFile(skill) as archive:
            texts = [
                archive.read(n).decode()
                for n in archive.namelist()
                if n.endswith("SKILL.md")
            ]
        add(
            Check(
                f"The skill zip's SKILL.md says version {v}",
                PASS if any(f'version: "{v}"' in t for t in texts) else FAIL,
            )
        )
    status, out, err = s.run(
        [
            "gh", "attestation", "verify", f"oci://{IMAGE}:{v}", "-R", REPO,
            "--signer-workflow", WORKFLOW, "--source-ref", f"refs/tags/{s.tag}",
        ],
        timeout=120,
    )  # fmt: skip
    add(
        Check(
            "The image is attested by the release workflow on the tag",
            PASS if status == 0 else FAIL,
            "" if status == 0 else (err or out).strip()[-200:],
        )
    )
    return Outcome("publication", checks, 0)


# --- tools -------------------------------------------------------------------


def _blob(data: bytes) -> str:
    return hashlib.sha1(
        b"blob %d\0" % len(data) + data, usedforsecurity=False
    ).hexdigest()


def _leaves_its_folder(name: str) -> bool:
    """A wheel name an installer may write elsewhere than its prefix says:
    `<dist-info>/../evil.pth` lands in site-packages."""
    return (
        ".." in name.split("/")
        or "\\" in name
        or name.startswith("/")
        or posixpath.normpath(name) != name
    )


def _entry_points(text: str) -> dict[str, dict[str, str]]:
    """entry_points.txt, as {group: {name: object reference}}."""
    parser = configparser.ConfigParser(delimiters=("=",), interpolation=None)
    parser.optionxform = str  # type: ignore[assignment,method-assign]
    parser.read_string(text)
    return {
        group: {name: value.strip() for name, value in parser[group].items()}
        for group in parser.sections()
    }


def _tag_entry_points(pyproject: str) -> dict[str, dict[str, str]]:
    """The entry points the tag's pyproject.toml declares, grouped as a
    wheel's entry_points.txt groups them."""
    project = tomllib.loads(pyproject).get("project", {})
    groups = {
        "console_scripts": project.get("scripts", {}),
        "gui_scripts": project.get("gui-scripts", {}),
        **project.get("entry-points", {}),
    }
    return {group: dict(names) for group, names in groups.items() if names}


def _files(s: Session) -> list[dict]:
    """The candidate's files on PyPI, but the yanked ones."""
    return [
        f
        for f in s.pypi().get("releases", {}).get(s.version, [])
        if isinstance(f, dict) and not f.get("yanked")
    ]


def _wheel_name(version: str) -> str:
    return ASSETS[2].format(version=version)  # the release's own wheel


def _the_wheel(s: Session) -> tuple[dict | None, str]:
    """(the candidate's one wheel, "") or (None, what is wrong). One, and the
    pure-Python one the release builds: an installer prefers a wheel for its
    own platform to it, so a second wheel would install code never looked at."""
    wheels = [f for f in _files(s) if f.get("packagetype") == "bdist_wheel"]
    names = [str(f.get("filename")) for f in wheels]
    if not wheels:
        return None, "no wheel on PyPI"
    if len(wheels) > 1:
        return None, f"{len(wheels)} wheels: " + ", ".join(names[:5])
    if names[0] != _wheel_name(s.version):
        return None, f"its wheel is {names[0]}, not {_wheel_name(s.version)}"
    return wheels[0], ""


def _canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


_MARKER_TOKEN = re.compile(r"\"[^\"]*\"|'[^']*'|[()]|[<>=!~]=*|[^\s()<>=!~\"']+")


def _marker_tokens(marker: str) -> list[str]:
    """A marker's tokens, every string in double quotes: whitespace and
    quote style are all that differ between two spellings of one marker."""
    return [
        f'"{token[1:-1]}"' if token.startswith("'") else token
        for token in _MARKER_TOKEN.findall(marker)
    ]


def _top_level(tokens: list[str], word: str) -> list[list[str]]:
    """The tokens split at `word` (and, or) outside any parentheses."""
    parts: list[list[str]] = [[]]
    depth = 0
    for token in tokens:
        depth += {"(": 1, ")": -1}.get(token, 0)
        if depth == 0 and token == word:
            parts.append([])
        else:
            parts[-1].append(token)
    return parts


def _enclosed(tokens: list[str]) -> bool:
    """`( … )` around the whole of it, one pair."""
    if tokens[:1] != ["("] or tokens[-1:] != [")"]:
        return False
    depth = 0
    for i, token in enumerate(tokens):
        depth += {"(": 1, ")": -1}.get(token, 0)
        if depth == 0 and i < len(tokens) - 1:
            return False
    return True


def _without_redundant_parentheses(tokens: list[str]) -> list[str]:
    """The parentheses that decide nothing taken out, as packaging's
    str(Requirement) leaves them out of METADATA: around the whole marker,
    and around a single comparison. The others decide precedence and stay."""
    changed = True
    while changed:
        changed = False
        for i, token in enumerate(tokens):
            if token != "(":
                continue
            end = next(
                (j for j in range(i + 1, len(tokens)) if tokens[j] in ("(", ")")), None
            )
            inside = tokens[i + 1 : end]
            if (
                end is not None
                and tokens[end] == ")"
                and inside
                and not {"and", "or"} & set(inside)
            ):
                tokens = tokens[:i] + inside + tokens[end + 1 :]
                changed = True
                break
    while tokens and _enclosed(tokens):
        tokens = tokens[1:-1]
    return tokens


def _marker(text: str) -> tuple[str, str]:
    """(the marker, the extra it is under). METADATA writes an optional
    dependency's extra into its marker as a last clause, `(M) and extra ==
    'dev'`: that clause comes out only when it is a conjunct of the whole
    marker. Parentheses that decide nothing go, on both sides, before and
    after; the rest keep theirs: they decide precedence."""
    tokens = _without_redundant_parentheses(_marker_tokens(text))
    conjuncts = _top_level(tokens, "and")
    last = conjuncts[-1]
    if (
        len(_top_level(tokens, "or")) == 1
        and len(last) == 3
        and last[:2] == ["extra", "=="]
        and last[2].startswith('"')
    ):
        rest = [
            token
            for i, conjunct in enumerate(conjuncts[:-1])
            for token in (["and"] if i else []) + conjunct
        ]
        return " ".join(_without_redundant_parentheses(rest)), last[2][1:-1]
    return " ".join(tokens), ""


_REQUIREMENT = re.compile(
    r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[([^\]]*)\])?([^;]*)(?:;(.*))?",
    re.DOTALL,
)


def _requirement(text: str, extra: str = "") -> tuple[str, ...]:
    """A requirement, as one compares however it is written: the name and
    extras normalised, the specifiers sorted, the marker in one spelling
    (_marker), and the extra it is under."""
    match = _REQUIREMENT.fullmatch(text.strip())
    if not match:
        return (f"unreadable {text.strip()!r}", "", "", "", "")
    name, extras, specifiers, marker = match.groups()
    marker, under = _marker(marker or "")
    extra = under or extra
    return (
        _canonical(name),
        ",".join(sorted(_canonical(e) for e in (extras or "").split(",") if e.strip())),
        _specifiers(specifiers),
        marker,
        _canonical(extra) if extra else "",
    )


def _specifiers(text: str) -> str:
    text = re.sub(r"\s+", "", text)
    if text.startswith("(") and text.endswith(")"):
        text = text[1:-1]
    return ",".join(sorted(p for p in text.split(",") if p))


def _metadata_differs(metadata: str, pyproject: str) -> list[str]:
    """What the wheel's METADATA requires otherwise than the tag's
    pyproject.toml: an installer installs what METADATA says."""
    headers = email.parser.HeaderParser().parsestr(metadata)
    project = tomllib.loads(pyproject).get("project", {})
    if {"dependencies", "optional-dependencies", "requires-python"} & set(
        project.get("dynamic", [])
    ):
        return ["the tag's pyproject.toml leaves its requirements dynamic"]
    tagged = sorted(_requirement(r) for r in project.get("dependencies", []))
    for group, requirements in project.get("optional-dependencies", {}).items():
        tagged += [_requirement(r, group) for r in requirements]
    published = [_requirement(r) for r in headers.get_all("Requires-Dist") or []]
    problems = []
    for side, more, less in (
        ("requires what the tag doesn't", published, tagged),
        ("lacks what the tag requires", tagged, published),
    ):
        rest = list(less)
        extra = []
        for requirement in more:
            if requirement in rest:
                rest.remove(requirement)
            else:
                extra.append(requirement)
        if extra:
            shown = (
                r[0]
                + (f"[{r[1]}]" if r[1] else "")
                + r[2]
                + (f" (extra {r[4]})" if r[4] else "")
                for r in extra[:5]
            )
            problems.append(f"its METADATA {side}: " + ", ".join(shown))
    wanted = _specifiers(str(project.get("requires-python", "")))
    if len(headers.get_all("Requires-Python") or []) > 1:
        problems.append("its METADATA has Requires-Python more than once")
    elif _specifiers(headers.get("Requires-Python") or "") != wanted:
        problems.append(
            f"its METADATA's Requires-Python is {headers.get('Requires-Python')!r}, "
            f"the tag's {project.get('requires-python')!r}"
        )
    return problems


def _wheel_matches(s: Session) -> Check:
    """The published wheel against the tag: its openproject_mcp/ by git blob
    hash, file for file; nothing beside it but its own dist-info (a .pth file
    or another package would run code the tag doesn't have); the entry
    points and the requirements the tag's pyproject.toml declares."""
    wheel, wrong = _the_wheel(s)
    if wheel is None:
        return Check("The published wheel's code is the tag's", FAIL, wrong)
    status, _, body = s.box.http("GET", str(wheel["url"]), timeout=120)
    if status != 200:
        raise Stop(f"Downloading the wheel answered {status}")
    if hashlib.sha256(body).hexdigest() != wheel.get("digests", {}).get("sha256"):
        return Check(
            "The published wheel's code is the tag's",
            FAIL,
            "the download's sha256 isn't PyPI's",
        )
    dist = f"op_mcp-{s.version}.dist-info/"
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        # Two entries of one name (or, on a case-insensitive disk, case
        # twins): zipfile reads the last, an installer may write the first.
        seen: dict[str, int] = {}
        for name in archive.namelist():
            seen[name.casefold()] = seen.get(name.casefold(), 0) + 1
        twice = sorted(name for name, count in seen.items() if count > 1)
        names = [n for n in archive.namelist() if not n.endswith("/")]
        published = {
            name: _blob(archive.read(name))
            for name in names
            if name.startswith("openproject_mcp/")
        }
        outside = sorted(
            n
            for n in names
            if _leaves_its_folder(n) or not n.startswith(("openproject_mcp/", dist))
        )
        entry_points = (
            archive.read(f"{dist}entry_points.txt").decode()
            if f"{dist}entry_points.txt" in names
            else ""
        )
        metadata = (
            archive.read(f"{dist}METADATA").decode(errors="replace")
            if f"{dist}METADATA" in names
            else None
        )
    tree = s.git("ls-tree", "-r", "-z", s.commit(), "--", "openproject_mcp")
    tagged = {}
    for entry in tree.split("\0"):
        if entry:
            meta, _, path = entry.partition("\t")
            tagged[path] = meta.split()[2]
    differ = sorted(
        p for p in set(published) | set(tagged) if published.get(p) != tagged.get(p)
    )
    problems = []
    if twice:
        problems.append("names twice: " + ", ".join(twice[:5]))
    if differ:
        problems.append("differ: " + ", ".join(differ[:5]))
    if outside:
        problems.append(
            f"outside openproject_mcp/ and {dist}: " + ", ".join(outside[:5])
        )
    pyproject = s.show("pyproject.toml")
    try:
        declared = _entry_points(entry_points)
    except configparser.Error as error:
        problems.append(f"its entry_points.txt can't be read: {str(error)[:120]}")
    else:
        if declared != _tag_entry_points(pyproject):
            problems.append("its entry points aren't the tag's [project.scripts]")
    if metadata is None:
        problems.append(f"it has no {dist}METADATA")
    else:
        problems += _metadata_differs(metadata, pyproject)
    return Check(
        "The published wheel's `openproject_mcp/` is the tag's, file for file, "
        "with nothing beside it, and the tag's entry points and requirements",
        FAIL if problems else PASS,
        "; ".join(problems) if problems else f"{len(published)} files",
    )


_COUNTS = re.compile(
    r"(\d+) (passed|failed|skipped|errors?|xfailed|xpassed|deselected)"
)


def _harness_settings(s: Session) -> dict[str, str]:
    """The harness's settings for the tag's own tests, the same as `test`
    started or found its container with (Box.openproject): child_env drops
    every OPENPROJECT_ setting of the developer's, these come back."""
    settings = {}
    if s.image:  # --image, else OPENPROJECT_DOCKER_IMAGE (main)
        settings["OPENPROJECT_DOCKER_IMAGE"] = s.image
    if boot := os.environ.get("OPENPROJECT_DOCKER_BOOT_TIMEOUT"):
        settings["OPENPROJECT_DOCKER_BOOT_TIMEOUT"] = boot
    return settings


def tools(s: Session) -> Outcome:
    checks = [_wheel_matches(s)]
    path = s.workspace()
    env = child_env(OPENPROJECT_DOCKER="1", OPENPROJECT_DOCKER_KEEP="1")
    env.update(_harness_settings(s))
    s.box.progress(
        "the integration suite, from the tag, against the harness container ..."
    )
    status, out, err = s.run(
        [
            "uv",
            "run",
            "--locked",
            "pytest",
            "-m",
            "integration",
            "-p",
            "no:cacheprovider",
            "-q",
        ],
        cwd=path,
        env=env,
        timeout=3 * 3600,
        live=True,
    )
    (s.logs / "integration.log").write_text(out + err, encoding="utf-8")
    tail = [line for line in out.splitlines() if _COUNTS.search(line)]
    summary = tail[-1].strip("= ") if tail else (err or "no summary").strip()[-200:]
    counts = (
        dict((kind, int(n)) for n, kind in _COUNTS.findall(tail[-1])) if tail else {}
    )
    version = re.search(r"ready: OpenProject (\S+)", out)
    checks.append(
        Check(
            "The tag's integration suite against OpenProject "
            + (version[1] if version else "(the harness's image)"),
            PASS if status == 0 and counts.get("passed") else FAIL,
            summary,
        )
    )
    return Outcome("tools", checks, 0)


# --- evals -------------------------------------------------------------------


def _means(summary: str) -> dict[str, float]:
    scores: dict[str, list[float]] = {}
    for line in summary.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 3 and re.fullmatch(r"\d+\.\d+", cells[2]):
            scores.setdefault(cells[1], []).append(float(cells[2]))
    return {arm: sum(v) / len(v) for arm, v in scores.items()}


def evals(s: Session) -> Outcome:
    path = s.workspace()
    s.openproject()  # run_evals binds to the running container, never starts one
    env = child_env(**_harness_settings(s))
    s.box.progress("the agent evals: set-up ...")
    status, out, err = s.run(
        ["uv", "run", "--locked", "python", "scripts/run_evals.py", "--setup"],
        cwd=path,
        env=env,
        timeout=1800,
        live=True,
    )
    if status:
        return Outcome(
            "evals",
            [Check("The agent evals' set-up", FAIL, (err or out).strip()[-300:])],
            0,
        )
    s.box.progress("the agent evals, with and without the skill (about 20 minutes) ...")
    status, out, err = s.run(
        ["uv", "run", "--locked", "python", "scripts/run_evals.py"],
        cwd=path,
        env=env,
        timeout=4 * 3600,
        live=True,
    )
    (s.logs / "evals.log").write_text(out + err, encoding="utf-8")
    start = out.find("| Case | Arm |")
    summary = out[start:].split("\nResults:")[0].strip() if start >= 0 else ""
    if summary:
        (s.logs / "evals-summary.md").write_text(summary + "\n", encoding="utf-8")
    means = _means(summary)
    with_skill, server = means.get("with-skill"), means.get("server-only")
    doc = (path / "docs" / "agent-evals.md").read_text(encoding="utf-8")
    base = re.search(r"\| \*\*Mean\*\* \| \*\*([0-9.]+)\*\* \| \*\*([0-9.]+)\*\*", doc)
    baseline = f"baseline {base[1]} and {base[2]}" if base else "no baseline found"
    if status != 0 or with_skill is None or server is None:
        state = FAIL
    elif with_skill <= server or (
        base and with_skill < float(base[1]) - EVAL_TOLERANCE
    ):
        state = LOOK
    else:
        state = PASS
    note = (
        f"with the skill {with_skill:.2f}, server only {server:.2f} ({baseline})"
        if with_skill is not None and server is not None
        else (err or out).strip()[-300:]
    )
    details = (
        f"<details><summary>The agent evals' summary</summary>\n\n{summary}\n\n</details>"
        if summary
        else ""
    )
    return Outcome(
        "evals",
        [
            Check(
                "The agent evals, with and without the skill (subscription login)",
                state,
                note,
            )
        ],
        0,
        details,
    )


# --- install -----------------------------------------------------------------


def _uvx(s: Session) -> list[str]:
    return [
        "uvx",
        "--isolated",
        "--no-config",
        "--default-index",
        PYPI_INDEX,
        "--python",
        s.python(),
    ]


def _smoke(
    s: Session, version: str, server: list[str] | None = None, connect: bool = True
) -> tuple[bool, str]:
    """The stdio handshake (scripts/mcp_stdio_smoke.py) with op-mcp==version's
    environment, and test_connection against the harness container."""
    args = [
        *_uvx(s),
        "--from",
        f"op-mcp=={version}",
        "python",
        str(SMOKE),
        "--expect-version",
        version,
    ]
    extra = {}
    if connect:
        url, key, _ = s.openproject()
        args.append("--test-connection")
        extra = {"OPENPROJECT_URL": url, "OPENPROJECT_API_KEY": key}
    if server:
        args += ["--", *server]
    status, out, err = s.run(
        args, env=download_env(**extra), cwd=s.scratch(), timeout=900
    )
    tools = re.search(r"tools/list: (\d+) tools", out)
    note = f"{tools[1]} tools" if tools else ""
    if connect and "test_connection: ok" in out:
        note += ", test_connection ok"
    if status:
        note = (err or out).strip()[-300:]
    return status == 0, note


def _initialize(
    s: Session, port: int, key: str | None, **headers: str
) -> tuple[int, str | None]:
    """POST /mcp with an initialize request: the status, and the version the
    server names."""
    send = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        **headers,
    }
    if key:
        send["Authorization"] = f"Bearer {key}"
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "release-candidate-test", "version": "1"},
        },
    }
    status, _, body = s.box.http(
        "POST",
        f"http://127.0.0.1:{port}/mcp",
        headers=send,
        body=json.dumps(request).encode(),
    )
    text = body.decode(errors="replace")
    match = re.search(r'"serverInfo"\s*:\s*\{[^}]*"version"\s*:\s*"([^"]+)"', text)
    return status, match[1] if match else None


def _http_checks(
    s: Session, port: int, key: str, version: str, where: str
) -> list[Check]:
    status, named = _initialize(s, port, key)
    checks = [
        Check(
            f"{where}: a client with its key connects",
            PASS if status == 200 and named == version else FAIL,
            f"{status}, version {named}",
        )
    ]
    for name, want, (sent_key, headers, method) in (
        ("no client key", 401, (None, {}, "POST")),
        ("an unlisted Host", 421, (key, {"Host": f"unlisted.example:{port}"}, "POST")),
        ("a foreign Origin", 403, (key, {"Origin": "https://foreign.example"}, "POST")),
        ("GET /mcp", 405, (key, {}, "GET")),
    ):
        if method == "GET":
            got, _, _ = s.box.http(
                "GET",
                f"http://127.0.0.1:{port}/mcp",
                headers={
                    "Authorization": f"Bearer {key}",
                    "Accept": "text/event-stream",
                },
            )
        else:
            got, _ = _initialize(s, port, sent_key, **headers)
        checks.append(
            Check(
                f"{where}: {name} gets {want}", PASS if got == want else FAIL, str(got)
            )
        )
    return checks


def _wait_healthy(s: Session, name: str, timeout: float = 150) -> str:
    started = s.box.clock()
    state = "?"
    while s.box.clock() - started < timeout:
        status, out, _ = s.run(
            ["docker", "inspect", "-f", "{{.State.Health.Status}}", name]
        )
        state = out.strip() if status == 0 else "gone"
        if state in ("healthy", "unhealthy", "gone"):
            return state
        s.box.sleep(5)
    return state


def _env_file(s: Session, name: str, settings: dict[str, str]) -> Path:
    path = s.scratch() / name
    path.write_text(
        "".join(f"{k}={v}\n" for k, v in settings.items()), encoding="utf-8"
    )
    path.chmod(0o600)
    return path


@contextlib.contextmanager
def docker_server(
    s: Session, version: str, settings: Path
) -> Iterator[tuple[str, int]]:
    """The image of `version` serving HTTP on 127.0.0.1, removed afterwards."""
    name = f"op-mcp-rc-test-{secrets.token_hex(4)}"
    port = s.box.free_port()
    s.containers_started = True
    try:  # an interrupt during `docker run` may leave the container too
        status, out, err = s.run(
            [
                "docker", "run", "-d", "--name", name, "--label", s.own_label,
                "-p", f"127.0.0.1:{port}:8000", "--env-file", str(settings),
                f"{IMAGE}:{version}",
            ],
            timeout=600,
        )  # fmt: skip
        if status:
            raise Stop(
                f"docker run {IMAGE}:{version} failed: {(err or out).strip()[-300:]}"
            )
        yield name, port
    finally:
        s.run(["docker", "rm", "-f", "-v", name], timeout=60)


def _refuses(s: Session, args: list[str], expected: str, **options) -> tuple[bool, str]:
    status, out, err = s.run(args, timeout=90, **options)
    said = out + err
    if status == 124:
        return False, "still running after 90 s"
    return status != 0 and expected in said, (
        said.strip().splitlines() or ["no output"]
    )[-1][:160]


def _docker_refusal(
    s: Session, version: str, settings: Path, expected: str
) -> tuple[bool, str]:
    name = f"op-mcp-rc-test-{secrets.token_hex(4)}"
    s.containers_started = True
    try:
        return _refuses(
            s,
            ["docker", "run", "--rm", "--name", name, "--label", s.own_label,
             "--env-file", str(settings), f"{IMAGE}:{version}"],
            expected,
        )  # fmt: skip
    finally:
        s.run(["docker", "rm", "-f", "-v", name], timeout=60)


PLACEHOLDERS = {
    "OPENPROJECT_URL": "https://openproject.invalid",
    "OPENPROJECT_API_KEY": "placeholder",
}


def install(s: Session) -> Outcome:
    checks: list[Check] = []
    add = checks.append
    v = s.version

    # uvx.
    s.box.progress(f"uvx op-mcp=={v} ...")
    status, out, err = s.run(
        [*_uvx(s), f"op-mcp=={v}", "--version"],
        env=download_env(),
        cwd=s.scratch(),
        timeout=900,
    )
    add(
        Check(
            f"`uvx --python {s.python()} op-mcp=={v} --version`",
            PASS if out.strip() == f"op-mcp {v}" else FAIL,
            (out or err).strip()[-120:],
        )
    )
    ok, note = _smoke(s, v)
    add(
        Check(
            "uvx: MCP handshake over stdio, then test_connection",
            PASS if ok else FAIL,
            note,
        )
    )

    # uv tool install, into directories of its own.
    s.box.progress(f"uv tool install op-mcp=={v} ...")
    tools_dir, bin_dir = s.scratch() / "uv-tools", s.scratch() / "uv-bin"
    env = download_env(UV_TOOL_DIR=str(tools_dir), UV_TOOL_BIN_DIR=str(bin_dir))
    status, out, err = s.run(
        [
            "uv",
            "tool",
            "install",
            "--no-config",
            "--default-index",
            PYPI_INDEX,
            "--python",
            s.python(),
            f"op-mcp=={v}",
        ],
        env=env,
        cwd=s.scratch(),
        timeout=900,
    )
    command = bin_dir / ("op-mcp.exe" if os.name == "nt" else "op-mcp")
    if status or not command.exists():
        add(Check(f"`uv tool install op-mcp=={v}`", FAIL, (err or out).strip()[-300:]))
    else:
        _, out, _ = s.run([str(command), "--version"], env=env)
        add(
            Check(
                f"`uv tool install op-mcp=={v}`: `op-mcp --version`",
                PASS if out.strip() == f"op-mcp {v}" else FAIL,
                out.strip(),
            )
        )
        _, out, _ = s.run([str(command), "--help"], env=env)
        missing = [o for o in HELP_OPTIONS if o not in out]
        add(
            Check(
                "`op-mcp --help` lists the README's options",
                FAIL if missing else PASS,
                "missing: " + ", ".join(missing) if missing else "",
            )
        )
        ok, note = _smoke(s, v, [str(command)])
        add(
            Check(
                "The `op-mcp` command: MCP handshake over stdio, then test_connection",
                PASS if ok else FAIL,
                note,
            )
        )
        checks += _http_without_docker(s, command)

    # Docker over HTTP.
    checks += _docker_http(s)

    # The plugin's pins at the tag.
    constraints = s.show("plugins/op-mcp/constraints.txt")
    manifest = json.loads(s.show("plugins/op-mcp/.claude-plugin/plugin.json"))
    pinned = re.search(rf"^op-mcp=={re.escape(v)}(\s|$)", constraints, re.M)
    add(
        Check(
            f"The tag's Claude Code plugin is {v} and pins op-mcp=={v}",
            PASS if pinned and manifest.get("version") == v else FAIL,
            f"plugin.json {manifest.get('version')}, pin {'ok' if pinned else 'missing'}",
        )
    )
    return Outcome("install", checks, 0)


def _http_without_docker(s: Session, command: Path) -> list[Check]:
    checks: list[Check] = []
    key = secrets.token_urlsafe(24)
    s.secrets.add(key)
    port = s.box.free_port()
    cwd = s.scratch() / "http"
    cwd.mkdir(exist_ok=True)
    env = server_env(**PLACEHOLDERS, MCP_API_KEYS=f"{key}:RC test")
    s.box.progress("op-mcp --transport http ...")
    handle = s.box.spawn(
        [str(command), "--transport", "http", "--port", str(port)],
        env=env,
        cwd=cwd,
        log=s.logs / "http.log",
    )
    try:
        started = s.box.clock()
        up = False
        while s.box.clock() - started < 60 and handle.alive():
            with contextlib.suppress(OSError):
                if (
                    s.box.http("GET", f"http://127.0.0.1:{port}/health", timeout=3)[0]
                    == 200
                ):
                    up = True
                    break
            s.box.sleep(1)
        if not up:
            return [
                Check(
                    "HTTP without Docker: starts", FAIL, handle.output().strip()[-300:]
                )
            ]
        said = handle.output()
        lan = s.box.lan_address()
        on_loopback = f"on 127.0.0.1:{port}" in said and (
            lan is None or s.box.refused(lan, port)
        )
        checks.append(
            Check(
                "HTTP without Docker: listens on 127.0.0.1 by default",
                PASS if on_loopback else FAIL,
                "" if on_loopback else said.strip()[-200:],
            )
        )
        status, named = _initialize(s, port, key)
        checks.append(
            Check(
                "HTTP without Docker: a client with its key connects",
                PASS if status == 200 and named == s.version else FAIL,
                f"{status}, version {named}",
            )
        )
        status, _ = _initialize(s, port, None)
        checks.append(
            Check(
                "HTTP without Docker: no client key gets 401",
                PASS if status == 401 else FAIL,
                str(status),
            )
        )
    finally:
        handle.stop()
    ok, said = _refuses(
        s,
        [str(command), "--transport", "http", "--port", "0"],
        "Refusing to start without authentication",
        env=server_env(**PLACEHOLDERS),
        cwd=cwd,
    )
    checks.append(
        Check(
            "HTTP without Docker: refuses to start without MCP_API_KEYS",
            PASS if ok else FAIL,
            said,
        )
    )
    ok, said = _refuses(
        s,
        [str(command), "--transport", "http", "--host", "0.0.0.0", "--port", "0"],
        "MCP_ALLOWED_HOSTS",
        env=env,
        cwd=cwd,
    )
    checks.append(
        Check(
            "HTTP without Docker: refuses 0.0.0.0 without MCP_ALLOWED_HOSTS",
            PASS if ok else FAIL,
            said,
        )
    )
    return checks


def _docker_settings(s: Session, key: str) -> dict[str, str]:
    return {
        **PLACEHOLDERS,
        "MCP_API_KEYS": f"{key}:RC test",
        "MCP_ALLOWED_HOSTS": "localhost,127.0.0.1",
    }


def _docker_http(s: Session) -> list[Check]:
    v = s.version
    s.box.progress(f"docker pull {IMAGE}:{v} ...")
    status, out, err = s.run(["docker", "pull", "--quiet", f"{IMAGE}:{v}"], timeout=900)
    if status:
        return [Check(f"Docker: pull `{IMAGE}:{v}`", FAIL, (err or out).strip()[-300:])]
    key = secrets.token_urlsafe(24)
    s.secrets.add(key)
    settings = _docker_settings(s, key)
    checks: list[Check] = []
    with docker_server(s, v, _env_file(s, "docker.env", settings)) as (name, port):
        state = _wait_healthy(s, name)
        checks.append(
            Check(
                "Docker: the container becomes `healthy`",
                PASS if state == "healthy" else FAIL,
                state,
            )
        )
        if state == "healthy":
            checks += _http_checks(s, port, key, v, "Docker")
    no_keys = {k: val for k, val in settings.items() if k != "MCP_API_KEYS"}
    ok, said = _docker_refusal(
        s,
        v,
        _env_file(s, "no-keys.env", no_keys),
        "Refusing to start without authentication",
    )
    checks.append(
        Check(
            "Docker: refuses to start without MCP_API_KEYS", PASS if ok else FAIL, said
        )
    )
    no_hosts = {k: val for k, val in settings.items() if k != "MCP_ALLOWED_HOSTS"}
    ok, said = _docker_refusal(
        s, v, _env_file(s, "no-hosts.env", no_hosts), "MCP_ALLOWED_HOSTS"
    )
    checks.append(
        Check(
            "Docker: refuses 0.0.0.0 without MCP_ALLOWED_HOSTS",
            PASS if ok else FAIL,
            said,
        )
    )
    return checks


# --- upgrade -----------------------------------------------------------------


def upgrade(s: Session) -> Outcome:
    previous = s.previous()
    if not previous:
        return Outcome(
            "upgrade", [Check("Upgrade", SKIP, "no earlier final release")], 0
        )
    checks: list[Check] = []
    notes = []
    for version in (previous, s.version):
        ok, note = _smoke(s, version)
        notes.append(f"{version}: {note}")
        if not ok:
            break
    checks.append(
        Check(
            f"stdio: the same command with op-mcp=={previous}, then =={s.version}",
            PASS
            if len(notes) == 2 and all("test_connection ok" in n for n in notes)
            else FAIL,
            "; ".join(notes),
        )
    )
    key = secrets.token_urlsafe(24)
    s.secrets.add(key)
    settings = _env_file(s, "upgrade.env", _docker_settings(s, key))
    answers = []
    right = []  # each image answered, as its own version
    for version in (previous, s.version):
        status, out, err = s.run(
            ["docker", "pull", "--quiet", f"{IMAGE}:{version}"], timeout=900
        )
        if status:
            answers.append(f"{version}: pull failed")
            break
        with docker_server(s, version, settings) as (name, port):
            state = _wait_healthy(s, name)
            got = _initialize(s, port, key) if state == "healthy" else (0, None)
            answers.append(f"{version}: {state}, initialize {got[0]} as {got[1]}")
            right.append(got == (200, version))
            if not right[-1]:
                break
    checks.append(
        Check(
            f"Docker: the same settings on the {previous} image, then the {s.version} image",
            PASS if right == [True, True] else FAIL,
            "; ".join(answers),
        )
    )
    return Outcome("upgrade", checks, 0)


# --- the client check's OpenProject (the person's part) ------------------------

NEWS = (
    ("Office move", "The office moves to the second floor on Monday."),
    ("Holiday schedule", "The office is closed from 24 to 26 December."),
    (
        "Build server maintenance",
        "The build server is down for maintenance on Saturday from 08:00 to "
        "12:00 UTC. Builds queued before then start afterwards, and no team "
        "needs to do anything. The code word for this check is HERON.",
    ),
)
# get_meeting's agenda comes in pages: the last topic is on the second one.
MEETING = "Weekly status"
TOPICS = (
    ("Pump test", "The pump ran for 48 hours without a fault."),
    ("Supplier choice", "Two offers are in."),
    (
        "Next steps",
        "Order the spare seals this week. The code word for this check is OTTER.",
    ),
)
# A file at the most download_attachment gives as base64 (MAX_CONTENT_BYTES in
# openproject_mcp/tools/attachments.py), for the prompt on it (#297): bytes no
# text holds, the same in every test, whose base64 ends in words.
FILE_NAME = "bench-log.bin"
FILE_SIZE = 16 * 1024
FILE_END = "ENDOFTHEBENCHLOGRQ=="
PEOPLE = (("dana", "Dana"), ("eli", "Eli"), ("finn", "Finn"))
MODULES_RUBY = """
names = %w[work_package_tracking news costs time_tracking meetings].map(&:to_sym) &
  OpenProject::AccessControl.available_project_modules.map(&:to_sym)
[{ids}].each do |id|
  project = Project.find(id)
  project.enabled_module_names = (project.enabled_module_names.map(&:to_sym) + names).uniq
  project.save!
end
puts "MODULES=#{{names.join(',')}}"
"""
# A file of a made-up storage, linked to the work package, for the prompt on
# links (#707): the API can't make either. Nobody is signed in to the storage,
# so OpenProject never calls it.
FILE_RUBY = """
admin = User.find_by!(login: "admin"); User.current = admin
work = WorkPackage.find({work_package})
storage = Storages::NextcloudStorage.new(name: "Made-up storage", host: "https://files.example.test/", creator: admin)
storage.save!(validate: false)
OAuthClient.create!(client_id: "made-up", client_secret: "made-up", integration: storage)
Storages::ProjectStorage.new(project: work.project, storage: storage, creator: admin, project_folder_mode: "inactive").save!(validate: false)
Storages::FileLink.create!(storage: storage, creator: admin, container: work, origin_id: "4711",
  origin_name: "Bench drawing.pdf", origin_mime_type: "application/pdf",
  origin_last_modified_by_name: "Dana Example", origin_updated_at: Time.utc(2026, 11, 30, 9, 15))
puts "FILE=linked"
"""
TOKEN_RUBY = (
    'user = User.find_by!(login: "admin"); token = Token::API.create!(user: user); '
    'puts "TOKEN=#{token.plain_value}"'
)


class _Api:
    def __init__(self, s: Session, url: str, key: str):
        self.s, self.url, self.key = s, url, key

    def __call__(self, method: str, path: str, body: dict | None = None) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        return self.send(method, path, data, "application/json")

    def send(self, method: str, path: str, body: bytes | None, kind: str) -> dict:
        auth = base64.b64encode(f"apikey:{self.key}".encode()).decode()
        status, _, data = self.s.box.http(
            method,
            f"{self.url}/api/v3{path}",
            headers={
                "Authorization": f"Basic {auth}",
                "Content-Type": kind,
            },
            body=body,
            timeout=60,
        )
        if status >= 300:
            raise Stop(
                f"{method} {path} answered {status}: {data[:200].decode(errors='replace')}"
            )
        return json.loads(data) if data else {}


def _rails(s: Session, ruby: str) -> str:
    status, out, err = s.run(
        [
            "docker",
            "exec",
            "-u",
            "app",
            "-w",
            "/app",
            CLIENT_CHECK,
            "bundle",
            "exec",
            "rails",
            "runner",
            ruby,
        ],
        timeout=600,
    )
    if status:
        raise Stop(
            f"rails runner in {CLIENT_CHECK} failed: {(err or out).strip()[-300:]}"
        )
    return out


def _private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(FileNotFoundError):
        path.unlink()
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as out:
        out.write(text)


def _default_image(s: Session) -> str:
    text = (s.top / "tests" / "openproject_container.py").read_text(encoding="utf-8")
    match = re.search(r'^DEFAULT_IMAGE = "([^"]+)"', text, re.M)
    if not match:
        raise Stop("No DEFAULT_IMAGE in tests/openproject_container.py")
    return match[1]


def _has_agendas(version: str) -> bool:
    """Whether this OpenProject's API writes agendas (17.4+); an unreadable
    version counts as a new one."""
    found = re.match(r"(\d+)\.(\d+)", version)
    return not found or (int(found[1]), int(found[2])) >= (17, 4)


def _file_content() -> bytes:
    """FILE_SIZE bytes whose base64 ends in FILE_END."""
    end = base64.b64decode(FILE_END)
    blocks = (hashlib.sha256(b"bench %d" % n).digest() for n in range(FILE_SIZE // 32))
    return b"".join(blocks)[: FILE_SIZE - len(end)] + end


def _seed_file(api: _Api, work_package_id: object) -> object:
    """The file attached to the work package; its ID."""
    boundary = secrets.token_hex(16)
    parts = (
        (
            'name="metadata"',
            "application/json",
            json.dumps({"fileName": FILE_NAME}).encode(),
        ),
        (
            f'name="file"; filename="{FILE_NAME}"',
            "application/octet-stream",
            _file_content(),
        ),
    )
    form = b"".join(
        f"--{boundary}\r\nContent-Disposition: form-data; {name}\r\n"
        f"Content-Type: {kind}\r\n\r\n".encode()
        + data
        + b"\r\n"
        for name, kind, data in parts
    )
    return api.send(
        "POST",
        f"/work_packages/{work_package_id}/attachments",
        form + f"--{boundary}--\r\n".encode(),
        f"multipart/form-data; boundary={boundary}",
    )["id"]


def _seed_meeting(api: _Api, project_id: object) -> object:
    """A meeting tomorrow with TOPICS on its agenda, in order, and no
    invitations; its ID."""
    start = datetime.now(UTC).replace(microsecond=0) + timedelta(days=1)
    meeting = api(
        "POST",
        "/meetings",
        {
            "title": MEETING,
            "startTime": start.isoformat().replace("+00:00", "Z"),
            "duration": "PT1H",
            "notify": False,
            "_links": {"project": {"href": f"/api/v3/projects/{project_id}"}},
        },
    )
    here = {"meeting": {"href": f"/api/v3/meetings/{meeting['id']}"}}
    section = api("POST", "/meeting_sections", {"title": "Topics", "_links": here})
    there = {"section": {"href": f"/api/v3/meeting_sections/{section['id']}"}}
    for title, notes in TOPICS:
        api(
            "POST",
            "/meeting_agenda_items",
            {"title": title, "notes": {"raw": notes}, "_links": {**here, **there}},
        )
    return meeting["id"]


def client_check(s: Session) -> Outcome:
    values_file = s.folder / "client-check.json"
    status, out, _ = s.run(
        [
            "docker",
            "inspect",
            "-f",
            f'{{{{index .Config.Labels "{CLIENT_CHECK_LABEL}"}}}}',
            CLIENT_CHECK,
        ]
    )
    if status == 0:
        ours = out.strip() == s.version and values_file.is_file()
        running = s.run(["docker", "inspect", "-f", "{{.State.Running}}", CLIENT_CHECK])
        if ours and running[1].strip() != "true":
            raise Stop(
                f"{CLIENT_CHECK} exists but isn't running (a restart of Docker?): "
                f"start it with `docker start {CLIENT_CHECK}`, or remove it with "
                f"`release_candidate.py test {s.version} --only client-check-cleanup`."
            )
        if ours:
            seeded: dict[str, object] = json.loads(
                values_file.read_text(encoding="utf-8")
            )
            return _post_values(
                s,
                seeded,
                [
                    Check(
                        "The client check's OpenProject (running already)",
                        PASS,
                        str(_shown(s, seeded)["url"]),
                    )
                ],
            )
        earlier = out.strip()
        raise Stop(
            f"A container {CLIENT_CHECK} exists already"
            + (
                f", from the test of {earlier}: remove it with "
                f"`release_candidate.py test {earlier} --only client-check-cleanup`."
                if release_checks.CANDIDATE.fullmatch(earlier)
                else f" (left over from an earlier test?): remove it with "
                f"`docker rm -f {CLIENT_CHECK}` if nothing uses it."
            )
        )
    # Before the container: Docker leaves one behind when the port is taken.
    # In WSL 2, a service of Windows can hold the port unseen from Linux, so
    # ask Windows too (#696); elsewhere there is no powershell.exe.
    status, listening, _ = s.run(
        [
            *("powershell.exe", "-NoProfile", "-Command"),
            "@(Get-NetTCPConnection -State Listen -LocalPort 8080 "
            "-ErrorAction SilentlyContinue).Count",
        ],
        timeout=60,
    )
    on_windows = status == 0 and listening.strip() not in ("", "0")
    if on_windows or not s.box.refused(s.address, 8080):
        raise Stop(
            f"Something else already uses port 8080 at {s.address}, which the "
            "client check's OpenProject needs: stop it, or give another address "
            "of this computer with --address."
        )
    image = s.image or _default_image(s)
    url = f"http://{s.address}:8080"
    password = secrets.token_urlsafe(18) + "aA1!"
    s.secrets.add(password)
    settings = _env_file(
        s,
        "client-check.env",
        {
            "SECRET_KEY_BASE": secrets.token_hex(64),
            "OPENPROJECT_HOST__NAME": f"{s.address}:8080",
            "OPENPROJECT_HTTPS": "false",
            "OPENPROJECT_DEFAULT__LANGUAGE": "en",
            "OPENPROJECT_SEED__ADMIN__USER__PASSWORD": password,
            "OPENPROJECT_SEED__ADMIN__USER__PASSWORD__RESET": "false",
        },
    )
    s.box.progress(f"starting {image} as {CLIENT_CHECK} at {url} ...")
    status, out, err = s.run(
        [
            "docker", "run", "-d", "--name", CLIENT_CHECK, "--label", f"{CLIENT_CHECK_LABEL}={s.version}",
            "-p", f"{s.address}:8080:80", "--env-file", str(settings), image,
        ],
        timeout=1800,
    )  # fmt: skip
    if status:
        raise Stop(f"docker run {image} failed: {(err or out).strip()[-300:]}")
    _private(s.folder / "client-check-password", password + "\n")
    started = s.box.clock()
    next_report = started + 30
    while True:
        with contextlib.suppress(OSError, Stop):
            if s.box.http("GET", f"{url}/api/v3", timeout=10)[0] in (200, 401):
                break
        now = s.box.clock()
        if now - started > 900:
            raise Stop(
                f"OpenProject at {url} isn't ready after 15 minutes: docker logs {CLIENT_CHECK}"
            )
        if now >= next_report:
            s.box.progress(f"waiting for OpenProject: {now - started:.0f}s")
            next_report = now + 30
        s.box.sleep(5)
    match = re.search(r"TOKEN=(\S+)", _rails(s, TOKEN_RUBY))
    if not match:
        raise Stop("Couldn't mint the client check's API token.")
    key = match[1]
    s.secrets.add(key)
    _private(s.folder / "client-check-token", key + "\n")
    api = _Api(s, url, key)
    root = api("GET", "")
    seeded = {"url": url, "address": s.address, "image": image}
    seeded["openproject_version"] = root.get("coreVersion", "?")
    ident = guide.identifier(s.version)
    project = api(
        "POST",
        "/projects",
        {"name": f"Client check {s.version}", "identifier": ident, "public": False},
    )
    target = api(
        "POST",
        "/projects",
        {
            "name": f"Move target {s.version}",
            "identifier": ident.replace("client-check", "move-target"),
            "public": False,
        },
    )
    seeded["project_id"], seeded["target_project_id"] = project["id"], target["id"]
    modules = re.search(
        r"MODULES=(\S*)",
        _rails(s, MODULES_RUBY.format(ids=f"{project['id']}, {target['id']}")),
    )
    types = {}
    for pid in (project["id"], target["id"]):
        found = api("GET", f"/projects/{pid}/types")["_embedded"]["elements"]
        types[pid] = {t["name"]: t["id"] for t in found}
    task = types[project["id"]].get("Task")
    roles = api("GET", "/roles")["_embedded"]["elements"]
    member = next((r["id"] for r in roles if r.get("name") == "Member"), None)
    if not task or not types[target["id"]] or not member:
        raise Stop(f"The projects lack types ({types}) or there is no Member role.")
    people = {}
    for login, first in PEOPLE:
        user = api(
            "POST",
            "/users",
            {
                "login": f"{login}.example",
                "email": f"{login}.example@example.test",
                "firstName": first,
                "lastName": "Example",
                "status": "active",
                "password": secrets.token_urlsafe(18) + "aA1!",
            },
        )
        people[login] = user["id"]
        seeded[f"{login}_id"] = user["id"]
    for login, pid in (("dana", project["id"]), ("eli", target["id"])):
        api(
            "POST",
            "/memberships",
            {
                "_links": {
                    "project": {"href": f"/api/v3/projects/{pid}"},
                    "principal": {"href": f"/api/v3/users/{people[login]}"},
                    "roles": [{"href": f"/api/v3/roles/{member}"}],
                }
            },
        )
    wp = api(
        "POST",
        f"/projects/{project['id']}/work_packages",
        {
            "subject": "Move preview test",
            "_links": {"type": {"href": f"/api/v3/types/{task}"}},
        },
    )
    seeded["wp_id"] = wp["id"]
    if "FILE=linked" not in _rails(s, FILE_RUBY.format(work_package=int(wp["id"]))):
        raise Stop("Couldn't link the made-up file to the work package.")
    seeded["attachment_id"] = _seed_file(api, wp["id"])
    for title, summary in NEWS:
        entry = api(
            "POST",
            "/news",
            {
                "title": title,
                "summary": summary,
                "description": {
                    "raw": f"A made-up entry for the client check of {s.version}."
                },
                "_links": {"project": {"href": f"/api/v3/projects/{project['id']}"}},
            },
        )
        seeded["entry_id"] = entry["id"]  # the last: Build server maintenance
    meeting_made = "no meeting (OpenProject before 17.4 has no agendas in its API)"
    if _has_agendas(str(seeded["openproject_version"])):
        seeded["meeting_id"] = _seed_meeting(api, project["id"])
        meeting_made = "a meeting with an agenda"
    values_file.write_text(json.dumps(seeded, indent=2) + "\n", encoding="utf-8")
    checks = [
        Check(
            f"The client check's OpenProject {seeded['openproject_version']} at {_shown(s, seeded)['url']}",
            PASS,
            guide.public_image(image),
        ),
        Check(
            "Two private projects with their types and modules on, three users, "
            f"two memberships, a work package with a linked file and an attached one, three news entries, "
            f"{meeting_made}",
            PASS,
            f"modules: {modules[1] if modules else '?'}",
        ),
    ]
    return _post_values(s, seeded, checks)


def _shown(s: Session, seeded: dict[str, object]) -> dict[str, object]:
    return guide.public(seeded)


def _gh_json(out: str, what: str, kind: type) -> Any:
    """gh's JSON answer, or Stop when it isn't (a proxy's HTML page, say)."""
    try:
        value = json.loads(out)
    except ValueError:
        value = None
    if not isinstance(value, kind):
        raise Stop(f"{what}: gh answered {out.strip()[:80]!r}, not JSON.")
    return value


def _plan_url(s: Session, issue: int | None) -> str:
    """The candidate's test plan: the issue --issue names, if it has the
    plan's title; the one this checkout opened; else the only issue with the
    plan's title."""
    title = guide.plan_title(s.top, s.version)
    if issue:
        named = _gh_json(
            s.gh("issue", "view", str(issue), "-R", REPO, "--json", "title,url"),
            f"Reading issue {issue}",
            dict,
        )
        if named.get("title") != title:
            raise Stop(
                f"Issue {issue} is {named.get('title')!r}, not the test plan "
                f"{title!r}: nothing posted."
            )
        if not isinstance(url := named.get("url"), str) or not url:
            raise Stop(f"Reading issue {issue}: gh's answer has no url.")
        return url
    opened = s.folder / "test-plan.url"
    if opened.is_file() and (url := opened.read_text(encoding="utf-8").strip()):
        return url
    found = _gh_json(
        s.gh(
            "issue",
            "list",
            "-R",
            REPO,
            "--state",
            "all",
            "--search",
            f'"{title}" in:title',
            "--json",
            "title,url",
        ),
        f"Looking for the issue {title!r}",
        list,
    )
    exact = [
        i.get("url") for i in found if isinstance(i, dict) and i.get("title") == title
    ]
    if any(not isinstance(url, str) or not url for url in exact):
        raise Stop(f"Looking for the issue {title!r}: gh's answer has no url.")
    if len(exact) != 1:
        raise Stop(
            f"{'No' if not exact else len(exact)} issues titled {title!r}: "
            "pass the test plan's number with --issue N."
        )
    return str(exact[0])


def _post_values(s: Session, seeded: dict[str, object], checks: list[Check]) -> Outcome:
    """Renders the guide with the client check's numbers; posts it with --post."""
    url = _plan_url(s, s.issue) if s.post else None
    previous = s.previous()
    previous_commit = s.tags().get(f"v{previous}") if previous else None
    if previous_commit:
        s.git("fetch", "--quiet", "--no-tags", REPO_URL, f"refs/tags/v{previous}")

    def run(args: list[str]) -> tuple[int, str, str]:
        return s.run(args, cwd=s.top)

    variant, text, _ = guide.build(
        run,
        version=s.version,
        commit=s.commit(),
        previous=previous,
        previous_commit=previous_commit,
        plan_url=url,
        folder=s.folder,
        seeded=seeded,
    )
    path = s.folder / "guide.md"
    path.write_text(text, encoding="utf-8")
    checks.append(
        Check(
            f"The guide ({variant}) with these numbers",
            PASS,
            str(path.relative_to(s.top)),
        )
    )
    if url:
        shown = _shown(s, seeded)
        if shown is not seeded:  # the posted copy names no network address
            _, text, _ = guide.build(
                run,
                version=s.version,
                commit=s.commit(),
                previous=previous,
                previous_commit=previous_commit,
                plan_url=url,
                folder=s.folder,
                seeded=shown,
                variant=variant,
            )
        bodies = guide.comments(
            text,
            s.version,
            guide.heading(variant) + ", with the test OpenProject's numbers",
        )
        try:
            guide.keep_part_4(run, url, s.version, bodies)
        except guide.GuideError as error:
            # The test OpenProject is up: the checks and values that say so stay.
            checks.append(Check("Posted on the test plan", FAIL, str(error)))
        else:
            posted = guide.post(run, url, bodies, s.folder)
            checks.append(Check("Posted on the test plan", PASS, posted[0]))
            for line in guide.retire(run, url, s.version, posted, s.folder):
                done = line.startswith(guide.RETIRED)
                checks.append(
                    Check(
                        "Earlier copies marked as replaced",
                        PASS if done else LOOK,
                        line,
                    )
                )
    table = "\n".join(f"| {k} | {v} |" for k, v in _shown(s, seeded).items())
    return Outcome("client-check", checks, 0, f"| Value | |\n|---|---|\n{table}")


def client_check_cleanup(s: Session) -> Outcome:
    status, out, _ = s.run(
        [
            "docker",
            "inspect",
            "-f",
            f'{{{{index .Config.Labels "{CLIENT_CHECK_LABEL}"}}}}',
            CLIENT_CHECK,
        ]
    )
    checks = []
    if status != 0:
        checks.append(Check(f"No container {CLIENT_CHECK}", PASS, "gone already"))
    elif out.strip() in ("", "<no value>"):
        raise Stop(f"{CLIENT_CHECK} wasn't started by this command: left as it is.")
    else:
        status, out, err = s.run(
            ["docker", "rm", "-f", "-v", CLIENT_CHECK], timeout=120
        )
        checks.append(
            Check(
                f"Removed {CLIENT_CHECK} (the test OpenProject and its data)",
                PASS if status == 0 else FAIL,
                "" if status == 0 else (err or out).strip()[-200:],
            )
        )
    for name in ("client-check-token", "client-check-password", "client-check.json"):
        with contextlib.suppress(FileNotFoundError):
            (s.folder / name).unlink()
    return Outcome("client-check-cleanup", checks, 0)


RUNNERS: dict[str, Callable[[Session], Outcome]] = {
    "publication": publication,
    "tools": tools,
    "evals": evals,
    "install": install,
    "upgrade": upgrade,
    "client-check": client_check,
    "client-check-cleanup": client_check_cleanup,
}


# --- the report --------------------------------------------------------------


def _duration(seconds: float) -> str:
    return f"{seconds:.0f} s" if seconds < 90 else f"{seconds / 60:.0f} min"


def report(s: Session, outcomes: list[Outcome], commit: str | None) -> str:
    states = [c.status for o in outcomes for c in o.checks]
    if s.left_behind:
        states.append(LOOK)
    ran = {o.part for o in outcomes}
    not_run = [part for part in PARTS if part not in ran]
    if FAIL in states:
        verdict = f"{states.count(FAIL)} failed"
    elif LOOK in states:
        verdict = f"{states.count(LOOK)} to look at, the rest passed"
    else:
        # "all passed" only for the whole test: --only or --skip leaves parts
        # out, and the heading says which.
        verdict = "passed" if not_run else "all passed"
    if not_run:
        verdict += f"; not run: {', '.join(not_run)}"
    lines = [
        f"## Automated part: {verdict} ({time.strftime('%Y-%m-%d')}, `release_candidate.py test`)",
        "",
        f"<!-- op-mcp-rc-test {s.version} -->",
        "",
        f"Candidate **{s.version}** (tag `{s.tag}`"
        + (f", commit {commit[:12]}" if commit else "")
        + f"), compared with **{_previous_shown(s)}**.",
        "",
        "| Part | Check | Result | Note |",
        "|---|---|---|---|",
    ]
    for outcome in outcomes:
        for check in outcome.checks:
            note = check.note.replace("|", "\\|").replace("\n", " ")
            lines.append(
                f"| {outcome.part} | {check.name} | {SYMBOL[check.status]} | {note} |"
            )
    lines += [
        "",
        "Time: " + ", ".join(f"{o.part} {_duration(o.seconds)}" for o in outcomes),
    ]
    for outcome in outcomes:
        if outcome.details:
            lines += ["", outcome.details]
    if s.left_behind:
        lines += ["", f"⚠️ {s.left_behind}"]
    text = "\n".join(lines) + "\n"
    for secret in s.secrets:
        if secret and secret in text:
            text = text.replace(secret, "***")
    if s.image and (shown := guide.public_image(s.image)) != s.image:
        # A private registry names the organisation's network too.
        text = text.replace(s.image.partition("/")[0], shown.partition("/")[0])
    home = str(Path.home())
    if len(home) > 1:  # an error's path names no one's account
        text = text.replace(home, "~")
    if not ipaddress.ip_address(s.address).is_loopback:
        # An address on the network never reaches GitHub (CLAUDE.md, "Public
        # repository"): an error from docker or a check may name it.
        text = re.sub(rf"(?<![0-9.]){re.escape(s.address)}(?![0-9])", "<address>", text)
    # Nor does any other of the organisation's network: an error tail from
    # docker, git or gh may name a proxy, a mirror or a registry on it.
    return _scrub(text)


# What may name an organisation's network in an error from docker, git or gh:
# an address (IPv6 with its zone), and a host name with a label no public DNS
# answers for. What is left is in docs/release-candidate-testing.md: a host
# under the organisation's own public domain, a single-label host, an address
# written as a number or in hex.
_IPV4 = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?!\d|\.\d)")
_IPV6 = re.compile(
    r"(?<![\w:.])[0-9A-Fa-f]{0,4}(?::[0-9A-Fa-f]{0,4}){2,7}(?:%[\w.-]+)?(?![\w:])"
)
# The last guard's: an IPv4 address wherever it starts and ends.
_IPV4_ANYWHERE = re.compile(r"\d{1,3}(?:\.\d{1,3}){3}")
_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
_HOST = re.compile(rf"(?<![\w.-]){_LABEL}(?:\.{_LABEL})+(?![\w-])")
# Labels of a private name, past the first (the first names a host: `local`,
# `home`); `home.arpa` has `home`. "~/.local/bin" names no host.
_PRIVATE_LABELS = frozenset(
    {
        "corp",
        "internal",
        "intranet",
        "intra",
        "local",
        "localdomain",
        "lan",
        "home",
        "private",
        "priv",
    }
)
_ENCODED = re.compile(r"[^\s%]*(?:%[0-9A-Fa-f]{2}[^\s%]*)+")


def _on_a_private_network(candidate: str) -> bool:
    """An address of a network of its own: private, link-local, unique
    local, shared (CGNAT); not loopback or unspecified (0.0.0.0, ::), which
    name no network. An IPv4 address may have leading zeros."""
    candidate = candidate.partition("%")[0]
    if ":" not in candidate:
        octets = [int(o) for o in candidate.split(".")]
        candidate = ".".join(map(str, octets)) if max(octets) < 256 else ""
    try:
        address = ipaddress.ip_address(candidate)
    except ValueError:
        return False
    return not (address.is_global or address.is_loopback or address.is_unspecified)


def _decoded(text: str) -> str:
    """Percent-encoding undone (twice-encoded too)."""
    for _ in range(3):
        if (plain := urllib.parse.unquote(text)) == text:
            break
        text = plain
    return text


def _private_addresses(text: str) -> list[str]:
    """The last guard (_post_report): a private address in the text, its
    percent-encoding undone, wherever it starts or ends."""
    plain = _decoded(text)
    return [
        m[0]
        for pattern in (_IPV4_ANYWHERE, _IPV6)
        for m in pattern.finditer(plain)
        if _on_a_private_network(m[0])
    ]


def _scrub_plain(text: str) -> str:
    for pattern in (_IPV4, _IPV6):
        text = pattern.sub(
            lambda m: "<private address>" if _on_a_private_network(m[0]) else m[0], text
        )
    return _HOST.sub(
        lambda m: (
            "<private host>"
            if _PRIVATE_LABELS & {label.lower() for label in m[0].split(".")[1:]}
            else m[0]
        ),
        text,
    )


def _scrub(text: str) -> str:
    """The text without the network addresses and host names of an
    organisation's own network (CLAUDE.md, "Public repository"). A
    percent-encoded word that names one is replaced whole: decoded, it
    could put a `|`, a newline or a backtick into the report's table."""

    def encoded(match: re.Match[str]) -> str:
        plain = _decoded(match[0])
        scrubbed = _scrub_plain(plain)
        if scrubbed == plain:
            return match[0]
        return (
            "<private address>" if "<private address>" in scrubbed else "<private host>"
        )

    return _scrub_plain(_ENCODED.sub(encoded, text))


def _previous_shown(s: Session) -> str:
    try:
        return s.previous() or "no earlier release"
    except Stop:
        return "the previous release (unknown: the tags couldn't be read)"


# --- the command -------------------------------------------------------------


def _parts(text: str | None) -> list[str]:
    if not text:
        return []
    names = [p.strip() for p in text.split(",") if p.strip()]
    unknown = [n for n in names if n not in RUNNERS]
    if unknown:
        raise SystemExit(
            f"release_candidate test: no part {', '.join(unknown)}; the parts: {', '.join(RUNNERS)}"
        )
    return names


class _Stops:
    """How `test` stops, in one place (#566).

    - Once the arguments are checked and the checkout found, before the
      first part, one handler takes SIGINT, SIGTERM and SIGHUP; a signal
      ignored already (SIGHUP under nohup) stays ignored.
    - Every command Box.run runs has a process group of its own: a
      terminal's Ctrl-C, sent to its whole foreground group, reaches only
      this process, and the handler decides. The servers Box.spawn starts
      and the harness's in-process docker commands share this process's
      group: a Ctrl-C stops them sooner, and their cleanups stop them.
    - The first signal says so and raises KeyboardInterrupt, once. Later ones
      are only counted: a second Ctrl-C cuts nothing short. While a step
      starts (_held), the first waits until the step's process and threads
      are in hand, so it can always be stopped. Only the main thread takes
      the signals (_quiet_thread): a wait there always wakes.
    - A live step, interrupted or out of time, gets one SIGINT for its
      process group, up to GRACE to clean up, then a SIGKILL for what is
      left, and is reaped; a step out of time is 124 whatever its own exit
      status. A
      command that isn't live gets its group killed at its timeout, or at
      the run's KeyboardInterrupt.
    - Every cleanup runs, on every path, the handler still in place; one cut
      short by a KeyboardInterrupt marks the run interrupted, and the next
      still runs. The sweep of the run's own labelled containers runs last,
      and says what may be left when it fails.
    - An interrupted run writes its report first, posts nothing, exits 130.
      The report is posted inside the handlers' window: a stop while
      posting takes the same path, but for one during `gh issue comment`,
      which says the report may have been posted.
    - The handlers are put back at the end, whatever happens.
    """

    NAMES = ("SIGINT", "SIGTERM", "SIGHUP")
    active: _Stops | None = None  # the one installed, for _held

    def __init__(self) -> None:
        self.count = 0
        self.holding = 0  # inside _held: the first signal waits for its end
        self.deferred = False
        self._previous: dict[int, Any] = {}

    def install(self) -> None:
        for name in self.NAMES:
            if (number := getattr(signal, name, None)) is None:
                continue
            with contextlib.suppress(ValueError):  # not the main thread
                current = signal.getsignal(number)
                if current != signal.SIG_IGN:
                    self._previous[number] = current
                    signal.signal(number, self.handle)
        _Stops.active = self

    def handle(self, number: int, frame: object) -> None:
        self.count += 1
        if self.count == 1:
            _write(
                "stderr",
                f"[rc-test {time.strftime('%H:%M:%S')}] interrupted: cleaning up "
                "(further Ctrl-C is ignored)\n",
            )
            if self.holding:
                self.deferred = True
                return
            raise KeyboardInterrupt

    def restore(self) -> None:
        for number, handler in self._previous.items():
            with contextlib.suppress(ValueError, TypeError):
                signal.signal(number, handler)
        self._previous.clear()
        if _Stops.active is self:
            _Stops.active = None


def _sweep(s: Session) -> None:
    """The run's own containers, by its own label: a removal a Ctrl-C cut
    short leaves one. Another run's containers carry another label. When
    the sweep fails, the report says what may be left, and how to remove it."""
    if not s.containers_started:
        return
    status = 1
    try:
        status, out, _ = s.run(
            ["docker", "ps", "-aq", "--filter", f"label={s.own_label}"], timeout=60
        )
        if status == 0 and (left := out.split()):
            status, _, _ = s.run(["docker", "rm", "-f", "-v", *left], timeout=120)
    finally:
        if status:
            s.left_behind = (
                f"Containers labelled `{s.own_label}` may be left; remove them "
                f"with: `docker rm -f -v $(docker ps -aq --filter label={s.own_label})`"
            )


def _clean_up(s: Session) -> bool:
    """Every cleanup, the last registered first, then the sweep. True when a
    KeyboardInterrupt cut one short: the run is interrupted then."""
    cut = False
    for cleanup in [*reversed(s.cleanups), lambda: _sweep(s)]:
        try:
            cleanup()
        except KeyboardInterrupt:
            cut = True
        except Exception:  # noqa: S110 - the next cleanup runs all the same
            pass
    return cut


def _say(text: str, err: bool = False) -> None:
    _write("stderr" if err else "stdout", text + "\n")


def main(argv: list[str] | None = None, box: Box | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="release_candidate.py test",
        description=__doc__.split("\n\n")[0]
        + "\n\nRuns on macOS and Linux only (Windows is #634).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Parts: " + ", ".join(RUNNERS) + " (the last two only when named).",
    )
    parser.add_argument("version", help="the release candidate, X.Y.ZrcN, published")
    parser.add_argument("--only", help="run only these parts (comma-separated)")
    parser.add_argument("--skip", help="leave these parts out (comma-separated)")
    parser.add_argument(
        "--post",
        action="store_true",
        help="post the report (and the client check's guide) on the test plan",
    )
    parser.add_argument(
        "--issue", type=int, help="the test plan's issue number, when it can't be found"
    )
    parser.add_argument(
        "--image", help="the OpenProject image (default: the harness's)"
    )
    parser.add_argument(
        "--address",
        default="127.0.0.1",
        help="client-check: the IPv4 address to serve on (default 127.0.0.1)",
    )
    args = parser.parse_args(argv)
    if not release_checks.CANDIDATE.fullmatch(args.version):
        print(
            f"release_candidate test: {args.version!r} is not a release candidate X.Y.ZrcN.",
            file=sys.stderr,
        )
        return 2
    try:
        address = ipaddress.IPv4Address(args.address)
    except ValueError:
        print(
            f"release_candidate test: --address {args.address!r} is not an IPv4 address.",
            file=sys.stderr,
        )
        return 2
    # The harness's own setting, when --image doesn't name one: the container
    # `test` starts and the one the tag's suite looks for are then the same.
    image, image_from = args.image, "--image"
    if not image and os.environ.get("OPENPROJECT_DOCKER_IMAGE"):
        image, image_from = (
            os.environ["OPENPROJECT_DOCKER_IMAGE"],
            "OPENPROJECT_DOCKER_IMAGE",
        )
    if image and not guide.IMAGE.fullmatch(image):
        print(
            f"release_candidate test: {image_from} {image!r} is not an image "
            "with a tag or a digest ([registry[:port]/]name:tag, name@sha256:…).",
            file=sys.stderr,
        )
        return 2
    if args.issue is not None and args.issue < 1:
        print("release_candidate test: --issue is an issue number.", file=sys.stderr)
        return 2
    if not hasattr(os, "killpg"):
        print(
            "release_candidate test runs on macOS and Linux only (Windows is "
            "#634): it stops a step's whole process group, which needs os.killpg.",
            file=sys.stderr,
        )
        return 2
    selected = _parts(args.only) or list(PARTS)
    skipped = set(_parts(args.skip))
    selected = [p for p in selected if p not in skipped]
    box = box or Box()
    status, out, err = box.run(["git", "rev-parse", "--show-toplevel"])
    if status:
        print(
            f"release_candidate test: not in a git checkout: {err.strip()}",
            file=sys.stderr,
        )
        return 2
    s = Session(
        box,
        Path(out.strip()),
        args.version,
        image,
        str(address),
        args.post,
        args.issue,
    )
    outcomes: list[Outcome] = []
    commit = None
    interrupted = False
    stops = _Stops()
    stops.install()
    try:
        try:
            for part in selected:
                box.progress(f"{part} ...")
                started = box.clock()
                try:
                    outcome = RUNNERS[part](s)
                except (
                    Stop,
                    release_checks.Refused,
                    guide.GuideError,
                    OSError,
                    ValueError,
                    KeyError,
                    zipfile.BadZipFile,
                    http.client.HTTPException,
                    subprocess.SubprocessError,
                ) as stopped:
                    outcome = Outcome(
                        part, [Check(f"{part}: stopped", FAIL, str(stopped)[-300:])], 0
                    )
                outcome.seconds = box.clock() - started
                outcomes.append(outcome)
                failed = [c for c in outcome.checks if c.status == FAIL]
                box.progress(
                    f"{part}: {'fail' if failed else 'pass'} ({_duration(outcome.seconds)})"
                )
            with contextlib.suppress(Stop):
                commit = s.commit()
        except KeyboardInterrupt:
            interrupted = True
            # The parts that didn't finish are in the report, as failed: a
            # report without them would read as "all passed".
            for part in selected[len(outcomes) :]:
                outcomes.append(
                    Outcome(
                        part, [Check(f"{part}: not finished", FAIL, "interrupted")], 0
                    )
                )
        interrupted = _clean_up(s) or interrupted
        # Written before anything is printed: after a hang-up, the terminal
        # may be gone. A first signal here is the only one that can raise.
        path = s.logs / "report.md"
        for _ in range(2):
            try:
                text = report(s, outcomes, commit)
                path.write_text(text, encoding="utf-8")
                break
            except KeyboardInterrupt:
                interrupted = True
        _say(text)
        _say(f"The report: {path}")
        if s._openproject:
            _say(
                "The harness's OpenProject container is kept for other sessions: never remove it while one may use it."
            )
        if s.left_behind:
            _say(f"release_candidate test: {s.left_behind}", err=True)
        any_failed = any(c.status == FAIL for o in outcomes for c in o.checks)
        if args.post and [o for o in outcomes if o.part not in EXTRA]:
            # Inside the handlers' window: a stop during the lookup or the
            # comment takes the interrupted path, like one anywhere else.
            interrupted = interrupted or stops.count > 0
            unposted = interrupted
            if not interrupted:
                try:
                    result = _post_report(s, args.issue, path, text)
                except KeyboardInterrupt:  # before the comment
                    interrupted = unposted = True
                else:
                    if result == 1:
                        return 1
                    interrupted = result == 130  # it said what may be posted
            if unposted:
                _say(
                    "release_candidate test: interrupted: the report is not posted.",
                    err=True,
                )
        interrupted = interrupted or stops.count > 0
    finally:
        stops.restore()
    if interrupted:
        return 130
    return 1 if any_failed else 0


def _post_report(s: Session, issue: int | None, path: Path, text: str) -> int:
    """The report, posted on the test plan: 0; 1 when it is refused; 130
    when a stop came once the comment was under way, when it may be on
    GitHub already. A stop before that raises KeyboardInterrupt."""
    refusal = ""
    if any(secret and secret in text for secret in s.secrets):
        refusal = "the report holds a secret"
    elif _private_addresses(text):
        # The last guard (CLAUDE.md, "Public repository"): report() scrubs
        # them, and a report that still names one isn't posted.
        refusal = "the report names a private network address"
    try:
        if refusal:
            raise Stop(refusal)
        url = _plan_url(s, issue)
        if not guide.ISSUE_URL.fullmatch(url):
            raise Stop(f"{url} is not an issue of {REPO}.")
    except Stop as stopped:
        _say(f"release_candidate test: not posted: {stopped}", err=True)
        return 1
    try:
        status, out, err = s.run(
            ["gh", "issue", "comment", url, "--body-file", str(path)], cwd=s.top
        )
        if status == 127:  # gh never ran
            _say(f"release_candidate test: not posted: {err.strip()}", err=True)
            return 1
        if status:
            # A timeout, or a failure after GitHub may have stored it.
            _say(
                "release_candidate test: the report may not have been posted "
                f"(gh issue comment failed: {(err or out).strip()[-200:]}): check "
                f"the test plan ({url}) before running again.",
                err=True,
            )
            return 1
        _say(f"Posted: {out.strip()}")
    except KeyboardInterrupt:
        _say(
            "release_candidate test: interrupted while posting: the report may "
            f"have been posted: check the test plan ({url}) before posting again.",
            err=True,
        )
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
