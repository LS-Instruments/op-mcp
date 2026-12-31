"""Disposable OpenProject instances for integration tests (issue #7).

Starts the all-in-one ``openproject/openproject`` image (bundles PostgreSQL),
waits until the API answers, mints an API token for the seeded admin, and
creates a scratch project. Nothing touches a real instance, so tests can
create and delete freely without using up IDs there.

Uses only the ``docker`` CLI and the standard library, so it has no extra
dependencies and works the same locally and in CI.

Environment variables:
    OPENPROJECT_DOCKER_IMAGE  image to run (default: DEFAULT_IMAGE)
    OPENPROJECT_DOCKER_KEEP   "1" keeps the container after the test session
                              and reuses it next time (skips the slow boot);
                              its API token is created once and reused too
                              (see ``kept_api_token``)
    OPENPROJECT_DOCKER_BOOT_TIMEOUT  seconds to wait for the API (default 900)
    OPENPROJECT_TEST_INSTANCE_SETTINGS  "1" lets tests change instance-wide
                              settings on a kept container too (see ``owned``),
                              and keeps one Rails process in it for every
                              ``rails_runner`` (see ``RailsProcess``)
"""

import atexit
import base64
import collections
import contextlib
import json
import os
import queue
import re
import secrets
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import file_lock

DEFAULT_IMAGE = "openproject/openproject:18.0.3"
LABEL = "op-mcp-test=1"
# supervisord restarts crashing processes; more exits than this means a crash loop.
MAX_PROCESS_EXITS = 5
PROGRESS_EVERY = 30  # seconds
# Deleting a project finishes in a background job: how long to wait for it.
DELETE_TIMEOUT = 60.0  # seconds
DELETE_POLL = 0.25  # seconds
# How long one ``rails runner`` may take; it is then stopped inside the
# container, not only on the host (#366).
RUNNER_TIMEOUT = 600  # seconds
# The exit statuses of a runner coreutils' ``timeout`` stopped: after SIGTERM,
# and after SIGKILL (--kill-after; the kernel's out-of-memory killer too).
TIMED_OUT_STATUSES = (124, 137)
# The administrator OpenProject seeds on first boot (AdminUserSeeder, the same
# on 15-18): login "admin", active, and with the password-reset flag the
# harness turns off (OPENPROJECT_SEED__ADMIN__USER__PASSWORD__RESET=false).
# The harness's API token is this person's, as a real deployment's key is a
# person's: not OpenProject's built-in System user (#249), which is an admin
# too but can't be a project member, an assignee or an author filter value.
ADMIN_LOGIN = "admin"
# The login the harness's API token is for, and ``mint_api_token``'s default:
# ``start`` mints its token for this user. A kept container's cached token is
# filed under it too (see ``kept_api_token``), so a token cached for another
# user is never reused: neither the System user's, which sessions before #249
# minted and filed under "first-admin", nor the old user's after a change here.
HARNESS_TOKEN_LOGIN: str = ADMIN_LOGIN


def _stderr_progress(message: str) -> None:
    print(f"[openproject-harness] {message}", file=sys.stderr, flush=True)


class OpenProjectHarnessError(RuntimeError):
    """The disposable instance could not be started or prepared."""


def _unshared() -> bool:
    """Whether no other session uses the container, a kept one included."""
    return os.getenv("OPENPROJECT_TEST_INSTANCE_SETTINGS") == "1"


@dataclass
class OpenProjectInstance:
    """A running OpenProject reachable at ``url`` with an admin ``api_key``."""

    url: str
    api_key: str
    container: str | None = None
    core_version: str | None = None
    # Whether this test session has the container to itself: it started it
    # and removes it at the end. A kept container may be shared by other
    # sessions at the same time, so tests must not change its instance-wide
    # settings (may_change_settings).
    owned: bool = False
    _created_projects: list = field(default_factory=list)

    @property
    def may_change_settings(self) -> bool:
        """Whether a test may change an instance-wide setting (and restore it):
        on a container this session owns, or when
        OPENPROJECT_TEST_INSTANCE_SETTINGS=1 says the kept one isn't shared."""
        return bool(self.container) and (self.owned or _unshared())

    def request(
        self, method: str, path: str, body: dict | None = None
    ) -> dict[str, Any]:
        """Synchronous API v3 call (for setup/teardown; tests use the real client)."""
        return _api(self.url, self.api_key, method, path, body)

    def call(self, method: str, path: str, body: dict | None = None):
        """(status, parsed body) without raising on error statuses (for recording)."""
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            f"{self.url}/api/v3{path}", data=data, method=method
        )
        token = base64.b64encode(f"apikey:{self.api_key}".encode()).decode()
        req.add_header("Authorization", f"Basic {token}")
        req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                status, text = resp.status, resp.read().decode()
        except urllib.error.HTTPError as exc:
            status, text = exc.code, exc.read().decode()
        try:
            return status, (json.loads(text) if text else {})
        except json.JSONDecodeError:
            return status, {"_raw": text[:2000]}

    def create_scratch_project(self, prefix: str = "mcp-test") -> dict[str, Any]:
        """Create a uniquely named project with work packages enabled."""
        identifier = f"{prefix}-{secrets.token_hex(4)}"
        project = self.request(
            "POST", "/projects", {"name": identifier, "identifier": identifier}
        )
        self._created_projects.append(project["id"])
        return project

    def type_id(self, project_id: int, name: str = "Task") -> int:
        """ID of a work package type enabled in the project (by name, else the first)."""
        types = self.request("GET", f"/projects/{project_id}/types")["_embedded"][
            "elements"
        ]
        if not types:
            raise OpenProjectHarnessError(
                f"project {project_id} has no work package types"
            )
        for t in types:
            if t.get("name") == name:
                return t["id"]
        return types[0]["id"]

    def create_user_with_token(self, *, token: bool = True) -> dict[str, Any]:
        """Create a non-admin, active user and, unless ``token`` is False, an
        API token for it.

        Returns the user resource, with an added ``api_key`` when a token was
        minted. Minting needs the container (the token is minted inside it),
        and boots Rails there, so skip it for a user whose key is never used.
        """
        if token and not self.container:
            raise OpenProjectHarnessError("creating user tokens needs the container")
        login = f"mcp-user-{secrets.token_hex(4)}"
        user = self.request(
            "POST",
            "/users",
            {
                "login": login,
                "email": f"{login}@example.test",
                "firstName": "MCP",
                "lastName": "Test User",
                "status": "active",
                "password": secrets.token_urlsafe(24) + "aA1!",
            },
        )
        if token:
            user["api_key"] = mint_api_token(self.container, login)
        return user

    def backdate_work_package(self, wp_id: int, days: int) -> None:
        """Move a work package's creation and last update ``days`` days back.

        The API can't set either, so this writes the database inside the
        container (needed to test the date filters on old work).
        """
        if not self.container:
            raise OpenProjectHarnessError("backdating work needs the container")
        ruby = (
            f"n = WorkPackage.where(id: {int(wp_id)}).update_all("
            f"created_at: {int(days)}.days.ago, updated_at: {int(days)}.days.ago); "
            'puts "BACKDATED=#{n}"'
        )
        result = rails_runner(self.container, ruby)
        if "BACKDATED=1" not in result.stdout:
            raise OpenProjectHarnessError(
                f"could not backdate work package {wp_id}: "
                f"{result.stdout[-300:]} {result.stderr[-300:]}"
            )

    def create_categories(self, project_id: int, *names: str) -> dict[str, int]:
        """Give a project work package categories, by name; returns name ->
        ID (#57).

        OpenProject 15-18 only read categories through the API (#571), so
        this writes them inside the container, in one rails runner.
        """
        if not self.container:
            raise OpenProjectHarnessError("creating categories needs the container")
        ruby = f"project = Project.find({int(project_id)}); " + "".join(
            f"c = Category.create!(project: project, name: {json.dumps(name)}); "
            'puts "CATEGORY=#{c.id}"; '
            for name in names
        )
        result = rails_runner(self.container, ruby)
        ids = [int(i) for i in re.findall(r"^CATEGORY=(\d+)$", result.stdout, re.M)]
        if len(ids) != len(names):
            raise OpenProjectHarnessError(
                f"could not create categories {names} in project {project_id}: "
                f"{result.stdout[-300:]} {result.stderr[-300:]}"
            )
        return dict(zip(names, ids, strict=True))

    def expire_api_tokens(self, user_id: int) -> bool:
        """Give the user's API tokens an expiry date two days in the past (#285).

        OpenProject 18 rejects such a token; older versions ignore the date or
        have no column for it. The model refuses a date in the past, so this
        writes the database inside the container. False if the tokens table
        has no ``expires_on`` column.
        """
        if not self.container:
            raise OpenProjectHarnessError("expiring tokens needs the container")
        ruby = (
            'if Token::API.column_names.include?("expires_on"); '
            f"n = Token::API.where(user_id: {int(user_id)})"
            ".update_all(expires_on: 2.days.ago); "
            'puts "EXPIRED=#{n}"; else; puts "EXPIRED=none"; end'
        )
        result = rails_runner(self.container, ruby)
        if "EXPIRED=none" in result.stdout:
            return False
        if not re.search(r"EXPIRED=[1-9]", result.stdout):
            raise OpenProjectHarnessError(
                f"could not expire the API tokens of user {user_id}: "
                f"{result.stdout[-300:]} {result.stderr[-300:]}"
            )
        return True

    def delete_api_tokens(self, user_id: int) -> None:
        """Delete the user's API tokens, as revoking them in the web UI does."""
        if not self.container:
            raise OpenProjectHarnessError("deleting tokens needs the container")
        ruby = (
            f"n = Token::API.where(user_id: {int(user_id)}).delete_all; "
            'puts "DELETED=#{n}"'
        )
        result = rails_runner(self.container, ruby)
        if "DELETED=" not in result.stdout:
            raise OpenProjectHarnessError(
                f"could not delete the API tokens of user {user_id}: "
                f"{result.stdout[-300:]} {result.stderr[-300:]}"
            )

    def delete_api_token(self, token_id: int) -> None:
        """Delete one API token by its ID (from ``mint_system_token``)."""
        if not self.container:
            raise OpenProjectHarnessError("deleting tokens needs the container")
        ruby = (
            f"n = Token::API.where(id: {int(token_id)}).delete_all; "
            'puts "DELETED=#{n}"'
        )
        result = rails_runner(self.container, ruby)
        if "DELETED=1" not in result.stdout:
            raise OpenProjectHarnessError(
                f"could not delete API token {token_id}: "
                f"{result.stdout[-300:]} {result.stderr[-300:]}"
            )

    def make_workspace(self, project_id: int, kind: str) -> None:
        """Turn a project into a portfolio or program (OpenProject 17+, #270).

        The API can't create either, and the web form needs an Enterprise
        token, so this writes the database inside the container.
        """
        if not self.container:
            raise OpenProjectHarnessError("making a workspace needs the container")
        if kind not in ("portfolio", "program"):
            raise ValueError(f"not a workspace kind: {kind!r}")
        ruby = (
            f"n = Project.where(id: {int(project_id)}).update_all("
            f'workspace_type: "{kind}"); '
            'puts "CHANGED=#{n}"'
        )
        result = rails_runner(self.container, ruby)
        if "CHANGED=1" not in result.stdout:
            raise OpenProjectHarnessError(
                f"could not make project {project_id} a {kind}: "
                f"{result.stdout[-300:]} {result.stderr[-300:]}"
            )

    def convert_project_to_semantic(self, project_id: int) -> dict[int, str]:
        """Give one project and its work packages project-based IDs ("PROJ-1",
        OpenProject 17.4+, #283), as the instance-wide switch does for every
        project; returns work package ID -> its new ID.

        Changes this project only (its identifier becomes the semantic kind,
        its old ones stay as aliases); the instance's setting is left alone,
        so it is safe on a shared container. Needs the container.
        """
        if not self.container:
            raise OpenProjectHarnessError("converting a project needs the container")
        ruby = (
            f"p = Project.find({int(project_id)}); "
            "ProjectIdentifiers::ConvertProjectToSemanticService.new(p).call; "
            f"WorkPackage.where(project_id: {int(project_id)}).order(:id)"
            '.pluck(:id, :identifier).each { |i, s| puts "SEMANTIC=#{i}:#{s}" }'
        )
        result = rails_runner(self.container, ruby)
        found = {
            int(wp_id): ident
            for wp_id, ident in re.findall(
                r"^SEMANTIC=(\d+):(\S+)$", result.stdout, re.M
            )
        }
        if not found:
            raise OpenProjectHarnessError(
                f"could not convert project {project_id}: "
                f"{result.stdout[-300:]} {result.stderr[-300:]}"
            )
        return found

    def set_work_package_identifier(self, mode: str) -> None:
        """Set the instance-wide work package identifier mode, "classic" or
        "semantic" (OpenProject 17.4+). Refused unless ``may_change_settings``:
        other sessions may be using a kept container."""
        if mode not in ("classic", "semantic"):
            raise ValueError(f"not an identifier mode: {mode!r}")
        if not self.may_change_settings:
            raise OpenProjectHarnessError(
                "refusing to change an instance-wide setting on a container "
                "this session doesn't own"
            )
        ruby = (
            "Settings::UpdateService.new(user: User.system)"
            f'.call(work_packages_identifier: "{mode}"); '
            f'Setting.work_packages_identifier = "{mode}" '
            f'unless Setting.work_packages_identifier == "{mode}"; '
            'puts "MODE=#{Setting.work_packages_identifier}"'
        )
        assert self.container  # may_change_settings needs one
        result = rails_runner(self.container, ruby)
        if f"MODE={mode}" not in result.stdout:
            raise OpenProjectHarnessError(
                f"could not set work_packages_identifier to {mode}: "
                f"{result.stdout[-300:]} {result.stderr[-300:]}"
            )

    def wait_until_deleted(
        self, project_id: int, timeout: float = DELETE_TIMEOUT
    ) -> None:
        """Wait until a project whose deletion was requested is gone (#334).

        ``DELETE /projects/{id}`` archives the project and its subprojects,
        then leaves the deletion to a background job. Delete projects one at
        a time and wait for each: a deletion that overlaps a running one can
        damage projects nobody deleted. That is an OpenProject defect (code
        identical in 17.9.8, 17.9.10 and 18.0.1; opf/openproject):

        - ``Projects::ArchiveService#persist``
          (app/services/projects/archive_service.rb) archives
          ``active_subprojects``, a nested-set range taken from the
          ``lft``/``rgt`` the request loaded when it started. A running
          ``DeleteProjectJob`` shifts the nested set meanwhile, so the range
          can take in the project that follows: in a fresh container, the
          session's scratch project, whose name sorts right after the
          workspaces test's ``mcp-portfolio-*``. An archived project refuses
          every permission, to admins too: each later write in it fails with
          403 ``MissingPermission``.
        - Two ``DeleteProjectJob`` runs at once can deadlock on the nested
          set. The job (app/workers/projects/delete_project_job.rb) logs the
          error and gives up, leaving the project archived and the nested
          set wrong.

        This orders the deletions of one test session only. Sessions that
        share a kept container (``OPENPROJECT_DOCKER_KEEP=1``) can still
        overlap each other's: there, a 403 ``MissingPermission`` in a
        session's scratch project can come from another session's cleanup.
        """
        deadline = time.monotonic() + timeout
        while True:
            status, _ = self.call("GET", f"/projects/{project_id}")
            if status == 404:
                return
            if time.monotonic() >= deadline:
                raise OpenProjectHarnessError(
                    f"project {project_id} still exists {timeout:.0f}s after "
                    f"its deletion (last GET: HTTP {status})"
                )
            time.sleep(DELETE_POLL)

    def delete_project(self, project_id: int, timeout: float = DELETE_TIMEOUT) -> None:
        """Delete a project and wait until it is gone (see wait_until_deleted)."""
        self.request("DELETE", f"/projects/{project_id}")
        self.wait_until_deleted(project_id, timeout)

    def delete_projects(
        self, project_ids: Iterable[int], timeout: float = DELETE_TIMEOUT
    ) -> None:
        """Delete projects in this order, one at a time (see wait_until_deleted).

        A failed deletion doesn't stop the others, which would otherwise stay
        behind in the instance; once each was tried, the failures are raised
        together.
        """
        failures: list[OpenProjectHarnessError] = []
        for project_id in project_ids:
            try:
                self.delete_project(project_id, timeout)
            except OpenProjectHarnessError as exc:
                failures.append(exc)
        if failures:
            raise OpenProjectHarnessError(
                "; ".join(str(exc) for exc in failures)
            ) from failures[0]

    def cleanup(self) -> None:
        """Delete the projects this harness created, one at a time."""
        with contextlib.suppress(OpenProjectHarnessError):
            self.delete_projects(list(reversed(self._created_projects)))
        self._created_projects.clear()


def _api(
    url: str, api_key: str, method: str, path: str, body: dict | None = None
) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"{url}/api/v3{path}", data=data, method=method)
    token = base64.b64encode(f"apikey:{api_key}".encode()).decode()
    req.add_header("Authorization", f"Basic {token}")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            text = resp.read().decode()
    except urllib.error.HTTPError as exc:
        raise OpenProjectHarnessError(
            f"{method} {path} -> HTTP {exc.code}: {exc.read().decode()[:300]}"
        ) from exc
    return json.loads(text) if text else {}


def _docker(
    *args: str, check: bool = True, timeout: int = 600
) -> subprocess.CompletedProcess:
    try:
        result = subprocess.run(
            ["docker", *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
        )
    except FileNotFoundError as exc:
        raise OpenProjectHarnessError("docker CLI not found") from exc
    except subprocess.TimeoutExpired as exc:
        raise OpenProjectHarnessError(
            f"docker {' '.join(args[:2])} timed out after {timeout}s"
        ) from exc
    if check and result.returncode != 0:
        raise OpenProjectHarnessError(
            f"docker {' '.join(args[:2])} failed: {result.stderr.strip()[:500]}"
        )
    return result


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def container_name(image: str) -> str:
    tag = re.sub(r"[^a-zA-Z0-9_.-]", "-", image.rsplit(":", 1)[-1])
    return f"op-mcp-test-{tag}"


def _published_port(name: str) -> int | None:
    result = _docker("port", name, "80/tcp", check=False)
    match = (
        re.search(r":(\d+)\s*$", result.stdout.strip().splitlines()[0])
        if result.stdout.strip()
        else None
    )
    return int(match.group(1)) if match else None


def _is_running(name: str) -> bool:
    result = _docker("inspect", "-f", "{{.State.Running}}", name, check=False)
    return result.returncode == 0 and result.stdout.strip() == "true"


def crash_loop_excerpt(name: str) -> str | None:
    """If the container's processes keep crashing, return the relevant log lines."""
    logs = _docker("logs", "--tail", "400", name, check=False)
    text = logs.stdout + logs.stderr
    exits = re.findall(r"exited: (\w+) \(exit status", text)
    if len(exits) <= MAX_PROCESS_EXITS:
        return None
    # Show the first error block before the restarts, which names the cause.
    lines = [line for line in text.splitlines() if line.strip()]
    errors = [
        line
        for line in lines
        if re.search(r"error|DETECTED|fatal|exception", line, re.I)
    ]
    return "\n".join((errors or lines)[:12])


def wait_until_ready(
    url: str,
    timeout: float,
    container: str | None = None,
    progress: Callable[[str], None] = _stderr_progress,
) -> None:
    """Poll the API root until the app answers (401/200).

    Reports progress every PROGRESS_EVERY seconds and fails fast when the
    container's processes are crash-looping, instead of waiting out ``timeout``.
    """
    start = time.monotonic()
    next_report = start + PROGRESS_EVERY
    last = "no response"
    while time.monotonic() - start < timeout:
        try:
            with urllib.request.urlopen(f"{url}/api/v3", timeout=10) as resp:
                if resp.status == 200:
                    return
        except urllib.error.HTTPError as exc:
            if exc.code == 401:  # API is up and requires authentication
                return
            last = f"HTTP {exc.code}"
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as exc:
            last = type(exc).__name__
        now = time.monotonic()
        if now >= next_report:
            progress(f"waiting for OpenProject: {now - start:.0f}s, API: {last}")
            next_report = now + PROGRESS_EVERY
            if container:
                excerpt = crash_loop_excerpt(container)
                if excerpt:
                    raise OpenProjectHarnessError(
                        f"container {container} is crash-looping; log excerpt:\n{excerpt}"
                    )
        time.sleep(5)
    raise OpenProjectHarnessError(
        f"OpenProject at {url} not ready after {timeout:.0f}s ({last})"
    )


# What the kept Rails process runs: one JSON line in ({"ruby"}), one out,
# after a mark that no other output has. Each script gets a binding of its own
# and reads the database afresh, as in a new process: no query cache, and none
# of OpenProject's per-request caches (settings, the current user).
RAILS_LOOP = """
require "json"
require "stringio"
answers = STDOUT.dup
answers.sync = true
answers.puts "MARK" + JSON.generate(pid: Process.pid)
while (line = STDIN.gets)
  out, err, status = StringIO.new, StringIO.new, 0
  $stdout, $stderr = out, err
  begin
    RequestStore.clear! if defined?(RequestStore)
    ActiveSupport::CurrentAttributes.clear_all if defined?(ActiveSupport::CurrentAttributes)
    ActiveRecord::Base.connection.clear_query_cache
    ActiveRecord::Base.uncached do
      eval(JSON.parse(line)["ruby"], TOPLEVEL_BINDING.dup)
    end
  rescue SystemExit => e
    status = e.status
  rescue Exception => e
    status = 1
    err.puts e.full_message(highlight: false)
  ensure
    $stdout, $stderr = STDOUT, STDERR
  end
  texts = [out, err].map { |io| io.string.dup.force_encoding("UTF-8").scrub }
  answers.puts "MARK" + JSON.generate(status: status, out: texts[0], err: texts[1])
end
"""


class RailsProcess:
    """One Rails process in a container, for every script of this session.

    ``rails runner`` boots Rails for each script: 25 to 30 seconds on
    OpenProject 18 in CI, most of the live tests' time (#588). This one boots
    once. It holds about 450 MB until the session ends, so it is only for a
    container no other session uses (``_unshared``).
    """

    def __init__(self, name: str) -> None:
        self.name = name
        self.mark = f"op-mcp-{secrets.token_hex(8)} "
        self.pid: int | None = None
        self.other_output: collections.deque[str] = collections.deque(maxlen=20)
        self._answers: queue.Queue[str | None] = queue.Queue()
        command = ["docker", "exec", "-i", "-u", "app", "-w", "/app", name]
        command += ["bundle", "exec", "rails", "runner"]
        try:
            self.process = subprocess.Popen(
                [*command, RAILS_LOOP.replace("MARK", self.mark)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except FileNotFoundError as exc:
            raise OpenProjectHarnessError("docker CLI not found") from exc
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        assert self.process.stdout is not None
        for line in self.process.stdout:
            _, mark, answer = line.partition(self.mark)
            if mark:
                self._answers.put(answer)
            else:
                self.other_output.append(line)
        self._answers.put(None)  # the process ended

    def alive(self) -> bool:
        return self.process.poll() is None

    def _answer(self, deadline: float, timeout: int) -> dict[str, Any]:
        try:
            answer = self._answers.get(timeout=max(0.0, deadline - time.monotonic()))
        except queue.Empty:
            self.stop()
            raise OpenProjectHarnessError(
                f"rails runner in container {self.name} was stopped: it timed "
                f"out after {timeout}s"
            ) from None
        if answer is None:
            self.stop()
            raise OpenProjectHarnessError(
                f"the Rails process in container {self.name} ended: "
                f"{''.join(self.other_output).strip()[-500:]}; is the container "
                "short of memory?"
            )
        return json.loads(answer)

    def run(self, ruby: str, timeout: int) -> subprocess.CompletedProcess:
        deadline = time.monotonic() + timeout
        if self.pid is None:
            self.pid = int(self._answer(deadline, timeout)["pid"])
        assert self.process.stdin is not None
        try:
            # A process that just ended: _answer says so, with its last output.
            with contextlib.suppress(BrokenPipeError):
                self.process.stdin.write(json.dumps({"ruby": ruby}) + "\n")
                self.process.stdin.flush()
            answer = self._answer(deadline, timeout)
        except BaseException:
            # Interrupted (Ctrl-C): the next script must not read this answer.
            self.stop()
            raise
        return subprocess.CompletedProcess(
            ["rails", "runner", ruby], answer["status"], answer["out"], answer["err"]
        )

    def stop(self) -> None:
        """End it, inside the container too: stopping ``docker exec`` on the
        host leaves a script that hangs running there (#366). By its ID, or,
        while Rails still boots, by the mark on its command line. Through the
        shell, whose ``kill`` needs no program in the image."""
        if self.alive():
            find = f"pkill -9 -f {self.mark.strip()}"
            command = find if self.pid is None else f"kill -9 {self.pid}"
            with contextlib.suppress(OpenProjectHarnessError):
                _docker(
                    "exec", self.name, "sh", "-c", command,
                    check=False, timeout=30,
                )  # fmt: skip
        self.process.kill()
        self.process.wait()
        if self.process.stdin is not None:
            with contextlib.suppress(OSError):
                self.process.stdin.close()


_rails_processes: dict[str, RailsProcess] = {}


def _rails_process(name: str) -> RailsProcess:
    """The container's Rails process, started when there is none or it ended."""
    process = _rails_processes.get(name)
    if process is None or not process.alive():
        process = _rails_processes[name] = RailsProcess(name)
    return process


@atexit.register
def stop_rails_processes() -> None:
    while _rails_processes:
        _rails_processes.popitem()[1].stop()


def rails_runner(
    name: str,
    ruby: str,
    timeout: int = RUNNER_TIMEOUT,
    progress: Callable[[str], None] = _stderr_progress,
) -> subprocess.CompletedProcess:
    """Run Ruby with ``rails runner`` inside the container, for ``timeout``
    seconds at most.

    A runner boots Rails (about 450 MB), and test sessions sharing a kept
    container that each started some at once have run it out of memory. So
    the runners of one container take turns, across processes: a host-side
    lock per container name (``<name>.runner.lock``) lets one run at a time.
    One that hangs is stopped inside the container by coreutils' ``timeout``:
    stopping ``docker exec`` on the host would leave it running there (#366).

    With OPENPROJECT_TEST_INSTANCE_SETTINGS=1, one Rails process runs them all
    (``RailsProcess``).
    """
    with _exclusive(
        _cache_dir() / f"{name}.runner.lock",
        f"waiting for another session's rails runner in {name}",
        progress,
    ):
        if _unshared():
            result = _rails_process(name).run(ruby, timeout)
        else:
            result = _docker(
                "exec",
                "-u",
                "app",
                "-w",
                "/app",
                name,
                "timeout",
                "--kill-after=10",
                str(timeout),
                "bundle",
                "exec",
                "rails",
                "runner",
                ruby,
                check=False,
                timeout=timeout + 30,
            )
    if result.returncode in TIMED_OUT_STATUSES:
        raise OpenProjectHarnessError(
            f"rails runner in container {name} was stopped: it timed out after "
            f"{timeout}s, or was killed (exit {result.returncode}); is the "
            "container short of memory?"
        )
    if result.returncode != 0:
        raise OpenProjectHarnessError(
            f"docker exec failed: {result.stderr.strip()[:500]}"
        )
    return result


def mint_api_token(name: str, login: str | None = None) -> str:
    """Create an API token inside the container for the user ``login`` (by
    default HARNESS_TOKEN_LOGIN, the seeded administrator).

    OpenProject 15-18 keep any number of API tokens per user, so on a kept
    container this adds a token and leaves the other sessions' tokens alone.
    """
    if login is None:
        login = HARNESS_TOKEN_LOGIN
    key, _ = _mint(name, f"User.find_by!(login: {json.dumps(login)})", repr(login))
    return key


def mint_system_token(name: str) -> tuple[str, int]:
    """Create an API token inside the container for OpenProject's built-in
    System user (login empty), for tests of what a System-user key gets (#236).

    Returns the key and the token's ID, so a test on a kept container can
    revoke this one token (``OpenProjectInstance.delete_api_token``): never all
    of the System user's, which sessions on older code still authenticate with.
    The token is not cached: ``kept_api_token`` keeps the harness's own only.
    """
    return _mint(name, "User.system", "the System user")


def _mint(name: str, find: str, who: str) -> tuple[str, int]:
    ruby = (
        f"user = {find}; "
        "token = Token::API.create!(user: user); "
        'puts "TOKEN=#{token.plain_value} ID=#{token.id}"'
    )
    result = rails_runner(name, ruby)
    match = re.search(r"TOKEN=(\S+) ID=(\d+)", result.stdout)
    if not match:
        raise OpenProjectHarnessError(
            f"could not mint an API token for {who}: "
            f"{result.stdout[-300:]} {result.stderr[-300:]}"
        )
    return match.group(1), int(match.group(2))


def _cache_dir() -> Path:
    """The harness's host directory, ``$XDG_CACHE_HOME/op-mcp-test``: kept
    containers' API tokens and the locks that make test sessions take turns
    (#366). It must be this user's own directory, and is made private (0700)
    on each call: ``mkdir`` sets the mode of a directory it creates only."""
    base = os.getenv("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    path = Path(base) / "op-mcp-test"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if sys.platform == "win32":  # no owner or mode bits; the profile is private
        return path
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise OpenProjectHarnessError(
            f"{path} must be a directory owned by this user, "
            "not a link or another user's"
        )
    if stat.S_IMODE(info.st_mode) & 0o077:
        path.chmod(0o700)  # made by someone else, e.g. with mkdir -p
    return path


@contextlib.contextmanager
def _exclusive(
    lock: Path, waiting: str, progress: Callable[[str], None]
) -> Iterator[None]:
    """Hold an exclusive lock on the file ``lock`` (created 0600), which
    other processes and threads wait for; reports ``waiting`` when one does.

    Each lock needs a file of its own: the lock belongs to the open file, so
    a process that took it and opens the same file again would wait for
    itself.
    """
    fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if not file_lock.try_lock(fd):
            progress(waiting)
            file_lock.lock(fd)
        yield
    finally:
        os.close(fd)  # releases the lock


def _container_id(name: str) -> str:
    """The container's full ID: a recreated container gets a new one."""
    container_id = _docker("inspect", "-f", "{{.Id}}", name).stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{64}", container_id):
        raise OpenProjectHarnessError(
            f"container {name} has no usable ID: {container_id[:80]!r}"
        )
    return container_id


def _token_status(url: str, api_key: str) -> int:
    """HTTP status of ``GET /api/v3/users/me`` with ``api_key``: 200 when the
    token authenticates, 401 when it is invalid, revoked or expired."""
    req = urllib.request.Request(f"{url}/api/v3/users/me")
    token = base64.b64encode(f"apikey:{api_key}".encode()).decode()
    req.add_header("Authorization", f"Basic {token}")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except (urllib.error.URLError, OSError) as exc:
        raise OpenProjectHarnessError(
            f"could not check the cached API token at {url}: {exc}"
        ) from exc


def _write_private(path: Path, text: str) -> None:
    """Replace ``path`` with ``text``, readable by this user only (0600)."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(
            fd, "w", encoding="utf-8"
        ) as fh:  # mkstemp creates it with mode 0600
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def kept_api_token(
    name: str,
    url: str,
    progress: Callable[[str], None] = _stderr_progress,
) -> str:
    """The API token of the kept container ``name``, created once (#366).

    Each ``mint_api_token`` boots Rails inside the container (about 450 MB),
    and parallel test sessions that each did so have run a shared container
    out of memory. So the token is cached on the host, in a 0600 file named
    after the container and the user it is for (HARNESS_TOKEN_LOGIN), with
    the full ID of the container it was minted in: a recreated container
    has a new ID, so it never gets the old one's token, and its own token
    replaces that one in the same file. The token is reused while
    ``GET /users/me`` accepts it; one it rejects with 401 (revoked or
    expired) is replaced. Any other answer is an error: a struggling
    instance gets no extra runner. A host-side lock (``flock``) lets one
    session at a time check or create the token, so sessions that start
    together run at most one ``rails runner`` between them.
    """
    login = HARNESS_TOKEN_LOGIN
    container_id = _container_id(name)
    cache = _cache_dir()
    token_file = cache / f"{name}.{login}.token"
    with _exclusive(
        cache / f"{name}.token.lock",
        "waiting for another session's API token",
        progress,
    ):
        try:
            stored = token_file.read_text(encoding="utf-8").split()
        except FileNotFoundError:
            stored = []
        if len(stored) == 2 and stored[0] == container_id:
            cached = stored[1]
            status = _token_status(url, cached)
            if status == 200:
                progress("reusing the container's API token")
                return cached
            if status != 401:
                raise OpenProjectHarnessError(
                    "could not check the cached API token: "
                    f"GET /users/me -> HTTP {status}"
                )
            progress("the cached API token was rejected; minting a new one")
        elif stored:
            progress("the cached API token is an earlier container's; minting one")
        else:
            progress("minting the container's API token")
        api_key = mint_api_token(name, login)
        _write_private(token_file, f"{container_id}\n{api_key}\n")
        return api_key


def start(
    image: str | None = None,
    keep: bool | None = None,
    progress: Callable[[str], None] = _stderr_progress,
) -> OpenProjectInstance:
    """Start (or, with keep, reuse) a disposable OpenProject and return its connection."""
    image = image or os.getenv("OPENPROJECT_DOCKER_IMAGE", DEFAULT_IMAGE)
    keep = os.getenv("OPENPROJECT_DOCKER_KEEP") == "1" if keep is None else keep
    timeout = float(os.getenv("OPENPROJECT_DOCKER_BOOT_TIMEOUT", "900"))
    name = container_name(image)

    # Only a container this session starts and removes is its own: a kept
    # one may be in use by another session, now or later.
    owned = not keep
    if keep and _is_running(name):
        port = _published_port(name)
        progress(f"reusing running container {name}")
    else:
        progress(f"starting {image} as {name}")
        _docker("rm", "-f", name, check=False)
        port = _free_port()
        _docker(
            "run",
            "-d",
            "--name",
            name,
            "--label",
            LABEL,
            "-p",
            f"127.0.0.1:{port}:80",
            # SECRET_KEY_BASE (not OPENPROJECT_*): 17.x refuses the default key.
            "-e",
            f"SECRET_KEY_BASE={secrets.token_hex(64)}",
            "-e",
            f"OPENPROJECT_HOST__NAME=127.0.0.1:{port}",
            "-e",
            "OPENPROJECT_HTTPS=false",
            "-e",
            "OPENPROJECT_DEFAULT__LANGUAGE=en",
            "-e",
            f"OPENPROJECT_SEED__ADMIN__USER__PASSWORD={secrets.token_urlsafe(16)}",
            "-e",
            "OPENPROJECT_SEED__ADMIN__USER__PASSWORD__RESET=false",
            # OpenProject refuses to call a private address (SSRF protection):
            # let it reach the made-up storage inside it (tests/fake_storage.py).
            "-e",
            "OPENPROJECT_SSRF__PROTECTION__IP__ALLOWLIST=127.0.0.1",
            image,
        )
    if not port:
        raise OpenProjectHarnessError(f"container {name} has no published port")

    url = f"http://127.0.0.1:{port}"
    try:
        started = time.monotonic()
        wait_until_ready(url, timeout, container=name, progress=progress)
        progress(f"API up after {time.monotonic() - started:.0f}s")
        if keep:
            api_key = kept_api_token(name, url, progress)
        else:
            progress("minting an admin API token")
            api_key = mint_api_token(name, HARNESS_TOKEN_LOGIN)
        root = _api(url, api_key, "GET", "")
        progress(f"ready: OpenProject {root.get('coreVersion', '?')} at {url}")
    except Exception:
        if not keep:
            _docker("rm", "-f", name, check=False)
        raise
    return OpenProjectInstance(
        url=url,
        api_key=api_key,
        container=name,
        core_version=root.get("coreVersion"),
        owned=owned,
    )


def stop(instance: OpenProjectInstance, keep: bool | None = None) -> None:
    """Remove the container (unless keep), after deleting the harness's projects."""
    keep = os.getenv("OPENPROJECT_DOCKER_KEEP") == "1" if keep is None else keep
    if keep:
        instance.cleanup()
        return
    if instance.container:
        _docker("rm", "-f", instance.container, check=False)
