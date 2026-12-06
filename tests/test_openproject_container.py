"""Unit tests for the disposable-OpenProject harness helpers (no Docker needed)."""

import os
import stat
import subprocess
import threading
import time
import urllib.error

import openproject_container as oc
import pytest


def _fake_logs(monkeypatch, text):
    def fake_docker(*args, check=True, timeout=600):
        return subprocess.CompletedProcess(["docker", *args], 0, stdout=text, stderr="")

    monkeypatch.setattr(oc, "_docker", fake_docker)


def test_crash_loop_detected_with_cause(monkeypatch):
    crash = (
        "======= INSECURE SECRET_KEY_BASE DETECTED =======\n"
        "SECRET_KEY_BASE is set to a well-known default value\n"
        + "2026-12-01 WARN exited: worker (exit status 1; not expected)\n"
        * 6
    )
    _fake_logs(monkeypatch, crash)
    excerpt = oc.crash_loop_excerpt("c")
    assert excerpt is not None
    assert "SECRET_KEY_BASE DETECTED" in excerpt


def test_occasional_restart_is_not_a_crash_loop(monkeypatch):
    _fake_logs(
        monkeypatch, "INFO booting\nWARN exited: worker (exit status 1; not expected)\n"
    )
    assert oc.crash_loop_excerpt("c") is None


def test_container_name_is_per_image_tag():
    assert oc.container_name("openproject/openproject:17.9.8") == "op-mcp-test-17.9.8"
    assert oc.container_name("openproject/openproject:16.6.10") == "op-mcp-test-16.6.10"


def test_backdate_work_package_runs_rails_in_the_container(monkeypatch):
    calls = []

    def fake_docker(*args, check=True, timeout=600):
        calls.append(args)
        return subprocess.CompletedProcess(
            ["docker", *args], 0, stdout="BACKDATED=1\n", stderr=""
        )

    monkeypatch.setattr(oc, "_docker", fake_docker)
    oc.OpenProjectInstance("http://x", "k", container="c").backdate_work_package(7, 10)
    (args,) = calls
    assert args[:3] == ("exec", "-u", "app") and "c" in args
    assert "WorkPackage.where(id: 7)" in args[-1]
    assert "created_at: 10.days.ago, updated_at: 10.days.ago" in args[-1]


def test_backdate_work_package_fails_when_nothing_changed(monkeypatch):
    _fake_logs(monkeypatch, "BACKDATED=0\n")
    instance = oc.OpenProjectInstance("http://x", "k", container="c")
    with pytest.raises(oc.OpenProjectHarnessError, match="could not backdate"):
        instance.backdate_work_package(7, 10)
    with pytest.raises(oc.OpenProjectHarnessError, match="needs the container"):
        oc.OpenProjectInstance("http://x", "k").backdate_work_package(7, 10)


def _fake_rails(monkeypatch, stdout):
    calls = []

    def fake_docker(*args, check=True, timeout=600):
        calls.append(args)
        return subprocess.CompletedProcess(
            ["docker", *args], 0, stdout=stdout, stderr=""
        )

    monkeypatch.setattr(oc, "_docker", fake_docker)
    return calls


def test_convert_project_to_semantic_returns_the_new_ids(monkeypatch):
    calls = _fake_rails(monkeypatch, "noise\nSEMANTIC=7:M22-1\nSEMANTIC=8:M22-2\n")
    instance = oc.OpenProjectInstance("http://x", "k", container="c")
    assert instance.convert_project_to_semantic(5) == {7: "M22-1", 8: "M22-2"}
    (args,) = calls
    assert "ConvertProjectToSemanticService.new(p).call" in args[-1]
    assert "Project.find(5)" in args[-1]
    assert "Setting" not in args[-1]  # the project only, never the instance


def test_convert_project_to_semantic_fails_when_nothing_came_back(monkeypatch):
    _fake_rails(monkeypatch, "error\n")
    with pytest.raises(oc.OpenProjectHarnessError, match="could not convert"):
        oc.OpenProjectInstance(
            "http://x", "k", container="c"
        ).convert_project_to_semantic(5)


def test_instance_settings_change_only_on_an_owned_container(monkeypatch):
    monkeypatch.delenv("OPENPROJECT_TEST_INSTANCE_SETTINGS", raising=False)
    calls = _fake_rails(monkeypatch, "MODE=semantic\n")
    shared = oc.OpenProjectInstance("http://x", "k", container="c", owned=False)
    assert not shared.may_change_settings
    with pytest.raises(oc.OpenProjectHarnessError, match="refusing"):
        shared.set_work_package_identifier("semantic")
    assert calls == []

    owned = oc.OpenProjectInstance("http://x", "k", container="c", owned=True)
    owned.set_work_package_identifier("semantic")
    assert 'work_packages_identifier: "semantic"' in calls[0][-1]

    monkeypatch.setenv("OPENPROJECT_TEST_INSTANCE_SETTINGS", "1")
    assert shared.may_change_settings
    assert not oc.OpenProjectInstance("http://x", "k").may_change_settings
    with pytest.raises(ValueError):
        owned.set_work_package_identifier("other")


def test_set_work_package_identifier_checks_the_result(monkeypatch):
    _fake_rails(monkeypatch, "MODE=classic\n")
    owned = oc.OpenProjectInstance("http://x", "k", container="c", owned=True)
    with pytest.raises(oc.OpenProjectHarnessError, match="could not set"):
        owned.set_work_package_identifier("semantic")


@pytest.mark.parametrize("keep, owned", [(False, True), (True, False)])
def test_only_a_container_the_session_removes_is_owned(monkeypatch, keep, owned):
    monkeypatch.setattr(
        oc, "_docker", lambda *a, **k: subprocess.CompletedProcess(a, 0, "", "")
    )
    monkeypatch.setattr(oc, "_is_running", lambda name: True)
    monkeypatch.setattr(oc, "_published_port", lambda name: 1234)
    monkeypatch.setattr(oc, "_free_port", lambda: 1234)
    monkeypatch.setattr(oc, "wait_until_ready", lambda *a, **k: None)
    monkeypatch.setattr(oc, "mint_api_token", lambda name: "token")
    monkeypatch.setattr(oc, "kept_api_token", lambda name, url, progress: "token")
    monkeypatch.setattr(oc, "_api", lambda *a, **k: {"coreVersion": "18.0.1"})
    instance = oc.start(
        image="openproject/openproject:18.0.1", keep=keep, progress=lambda m: None
    )
    assert instance.owned is owned


def _fake_api(monkeypatch, instance, gets_before_gone=2):
    """Record the harness's API calls; a deleted project 404s after a few GETs."""
    log: list[tuple[str, str]] = []
    pending: dict[str, int] = {}

    def request(method, path, body=None):
        log.append((method, path))
        if method == "DELETE":
            pending[path] = gets_before_gone
        return {}

    def call(method, path, body=None):
        log.append((method, path))
        if pending.get(path, 1) == 0:
            return 404, {}
        pending[path] = pending.get(path, 1) - 1
        return 200, {"active": False}

    monkeypatch.setattr(instance, "request", request)
    monkeypatch.setattr(instance, "call", call)
    monkeypatch.setattr(oc, "DELETE_POLL", 0)
    return log


def test_cleanup_deletes_one_project_at_a_time(monkeypatch):
    # Overlapping deletions can archive a project nobody deleted (#334).
    instance = oc.OpenProjectInstance("http://x", "k", _created_projects=[3, 5])
    log = _fake_api(monkeypatch, instance)
    instance.cleanup()
    assert log == [
        ("DELETE", "/projects/5"),
        ("GET", "/projects/5"),
        ("GET", "/projects/5"),
        ("GET", "/projects/5"),
        ("DELETE", "/projects/3"),
        ("GET", "/projects/3"),
        ("GET", "/projects/3"),
        ("GET", "/projects/3"),
    ]
    assert instance._created_projects == []


def test_wait_until_deleted_gives_up_after_the_timeout(monkeypatch):
    instance = oc.OpenProjectInstance("http://x", "k")
    _fake_api(monkeypatch, instance)
    with pytest.raises(oc.OpenProjectHarnessError, match="7 still exists"):
        instance.wait_until_deleted(7, timeout=0)


def test_delete_projects_tries_each_and_raises_the_failures(monkeypatch):
    # A failed deletion must not leave the next projects behind (#334).
    instance = oc.OpenProjectInstance("http://x", "k")
    tried: list[int] = []

    def delete_project(project_id, timeout):
        tried.append(project_id)
        if project_id != 5:
            raise oc.OpenProjectHarnessError(f"project {project_id} still exists")

    monkeypatch.setattr(instance, "delete_project", delete_project)
    with pytest.raises(
        oc.OpenProjectHarnessError,
        match="project 7 still exists; project 3 still exists",
    ):
        instance.delete_projects([7, 5, 3])
    assert tried == [7, 5, 3]


def test_cleanup_keeps_going_after_a_failed_deletion(monkeypatch):
    instance = oc.OpenProjectInstance("http://x", "k", _created_projects=[3, 5])
    tried: list[int] = []

    def delete_project(project_id, timeout):
        tried.append(project_id)
        raise oc.OpenProjectHarnessError("HTTP 500")

    monkeypatch.setattr(instance, "delete_project", delete_project)
    instance.cleanup()
    assert tried == [5, 3]
    assert instance._created_projects == []


def test_expire_api_tokens_backdates_the_users_tokens(monkeypatch):
    calls = []

    def fake_docker(*args, check=True, timeout=600):
        calls.append(args)
        return subprocess.CompletedProcess(
            ["docker", *args], 0, stdout="EXPIRED=1\n", stderr=""
        )

    monkeypatch.setattr(oc, "_docker", fake_docker)
    instance = oc.OpenProjectInstance("http://x", "k", container="c")
    assert instance.expire_api_tokens(5) is True
    (args,) = calls
    assert "Token::API.where(user_id: 5).update_all(expires_on: 2.days.ago)" in args[-1]


def test_expire_api_tokens_without_the_column_or_a_token(monkeypatch):
    instance = oc.OpenProjectInstance("http://x", "k", container="c")
    _fake_logs(monkeypatch, "EXPIRED=none\n")
    assert instance.expire_api_tokens(5) is False
    _fake_logs(monkeypatch, "EXPIRED=0\n")
    with pytest.raises(oc.OpenProjectHarnessError, match="could not expire"):
        instance.expire_api_tokens(5)
    with pytest.raises(oc.OpenProjectHarnessError, match="needs the container"):
        oc.OpenProjectInstance("http://x", "k").expire_api_tokens(5)


def test_delete_api_tokens(monkeypatch):
    instance = oc.OpenProjectInstance("http://x", "k", container="c")
    _fake_logs(monkeypatch, "DELETED=1\n")
    instance.delete_api_tokens(5)
    _fake_logs(monkeypatch, "boom\n")
    with pytest.raises(oc.OpenProjectHarnessError, match="could not delete"):
        instance.delete_api_tokens(5)


# The kept container's API token, created once (#366).

CONTAINER_A = "a" * 64
CONTAINER_B = "b" * 64


class FakeContainer:
    """The docker CLI and the API of one kept container, for kept_api_token.

    ``mint`` counts the token runners (and how many run at once); the API
    accepts the tokens minted since the container was (re)created.
    """

    def __init__(self, monkeypatch, tmp_path, container_id=CONTAINER_A):
        self.container_id = container_id
        self.valid: set[str] = set()
        self.minted: list[str] = []
        self.running = 0
        self.most_at_once = 0
        self.checks: list[str] = []
        self.mint_seconds = 0.0
        self.counter = threading.Lock()
        self.cache = tmp_path / "tokens"
        self.cache.mkdir(mode=0o700)
        monkeypatch.setattr(oc, "_token_cache_dir", lambda: self.cache)
        monkeypatch.setattr(oc, "_docker", self.docker)
        monkeypatch.setattr(oc, "mint_api_token", self.mint)
        monkeypatch.setattr(oc, "_token_status", self.status)

    def docker(self, *args, check=True, timeout=600):
        assert args[:3] == ("inspect", "-f", "{{.Id}}"), args
        return subprocess.CompletedProcess(args, 0, self.container_id + "\n", "")

    def mint(self, name):
        with self.counter:
            self.running += 1
            self.most_at_once = max(self.most_at_once, self.running)
        time.sleep(self.mint_seconds)
        with self.counter:
            self.running -= 1
            token = f"token-{len(self.minted) + 1}"
            self.minted.append(token)
        self.valid.add(token)
        return token

    def status(self, url, api_key):
        self.checks.append(api_key)
        return 200 if api_key in self.valid else 401

    def recreate(self, container_id):
        """``docker rm`` and ``docker run``: a new ID and a new database."""
        self.container_id = container_id
        self.valid.clear()


def _kept_token(name="op-mcp-test-18.0.1"):
    return oc.kept_api_token(name, "http://x", progress=lambda m: None)


def test_kept_container_reuses_its_cached_token(monkeypatch, tmp_path):
    fake = FakeContainer(monkeypatch, tmp_path)
    assert _kept_token() == "token-1"
    assert _kept_token() == "token-1"
    assert fake.minted == ["token-1"]  # one rails runner for both sessions
    assert fake.checks == ["token-1"]  # checked before reuse


def test_cached_token_file_is_private_and_named_after_the_container(
    monkeypatch, tmp_path
):
    fake = FakeContainer(monkeypatch, tmp_path)
    _kept_token()
    token_file = fake.cache / f"{CONTAINER_A}.{oc.KEPT_TOKEN_USER}.token"
    assert token_file.read_text() == "token-1"
    assert stat.S_IMODE(token_file.stat().st_mode) == 0o600
    assert stat.S_IMODE((fake.cache / f"{CONTAINER_A}.lock").stat().st_mode) == 0o600


def test_revoked_cached_token_is_replaced(monkeypatch, tmp_path):
    fake = FakeContainer(monkeypatch, tmp_path)
    assert _kept_token() == "token-1"
    fake.valid.discard("token-1")  # revoked, or expired on OpenProject 18
    assert _kept_token() == "token-2"
    assert _kept_token() == "token-2"
    assert fake.minted == ["token-1", "token-2"]


def test_recreated_container_does_not_reuse_the_old_token(monkeypatch, tmp_path):
    fake = FakeContainer(monkeypatch, tmp_path)
    assert _kept_token() == "token-1"
    fake.recreate(CONTAINER_B)
    assert _kept_token() == "token-2"
    assert fake.checks == []  # the old container's token isn't even tried


def test_token_cached_for_another_user_is_not_reused(monkeypatch, tmp_path):
    fake = FakeContainer(monkeypatch, tmp_path)
    assert _kept_token() == "token-1"
    monkeypatch.setattr(oc, "KEPT_TOKEN_USER", "admin")
    assert _kept_token() == "token-2"
    assert fake.checks == []


def test_parallel_sessions_start_one_runner_between_them(monkeypatch, tmp_path):
    fake = FakeContainer(monkeypatch, tmp_path)
    fake.mint_seconds = 0.3
    sessions = 6
    tokens: list[str] = []
    errors: list[BaseException] = []
    barrier = threading.Barrier(sessions)

    def session():
        barrier.wait()
        try:
            tokens.append(_kept_token())
        except BaseException as exc:  # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=session) for _ in range(sessions)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert errors == []
    assert tokens == ["token-1"] * sessions
    assert fake.minted == ["token-1"]
    assert fake.most_at_once == 1


def test_waiting_session_reports_progress(monkeypatch, tmp_path):
    fake = FakeContainer(monkeypatch, tmp_path)
    holder = os.open(fake.cache / f"{CONTAINER_A}.lock", os.O_RDWR | os.O_CREAT)
    oc.fcntl.flock(holder, oc.fcntl.LOCK_EX)
    messages: list[str] = []
    waiter = threading.Thread(
        target=lambda: oc.kept_api_token("c", "http://x", progress=messages.append)
    )
    waiter.start()
    deadline = time.monotonic() + 10
    while not messages and time.monotonic() < deadline:
        time.sleep(0.01)
    assert fake.minted == []  # still waiting for the lock
    os.close(holder)
    waiter.join(timeout=10)
    assert messages[0] == "waiting for another session's API token"
    assert fake.minted == ["token-1"]


def test_unhealthy_instance_gets_no_extra_runner(monkeypatch, tmp_path):
    fake = FakeContainer(monkeypatch, tmp_path)
    _kept_token()
    monkeypatch.setattr(oc, "_token_status", lambda url, api_key: 503)
    with pytest.raises(oc.OpenProjectHarnessError, match="HTTP 503"):
        _kept_token()
    assert fake.minted == ["token-1"]


def test_container_without_a_usable_id(monkeypatch, tmp_path):
    fake = FakeContainer(monkeypatch, tmp_path, container_id="")
    with pytest.raises(oc.OpenProjectHarnessError, match="no usable ID"):
        _kept_token()
    assert fake.minted == []


def test_token_status_reads_the_users_me_answer(monkeypatch):
    seen = []

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def urlopen(req, timeout):
        seen.append((req.full_url, req.get_header("Authorization")))
        return Response()

    monkeypatch.setattr(oc.urllib.request, "urlopen", urlopen)
    assert oc._token_status("http://x", "good") == 200
    assert seen[0][0] == "http://x/api/v3/users/me"
    assert seen[0][1].startswith("Basic ")

    def rejected(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

    monkeypatch.setattr(oc.urllib.request, "urlopen", rejected)
    assert oc._token_status("http://x", "bad") == 401

    def refused(req, timeout):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(oc.urllib.request, "urlopen", refused)
    with pytest.raises(oc.OpenProjectHarnessError, match="could not check"):
        oc._token_status("http://x", "any")


def _start(monkeypatch, keep):
    monkeypatch.setattr(
        oc, "_docker", lambda *a, **k: subprocess.CompletedProcess(a, 0, "", "")
    )
    monkeypatch.setattr(oc, "_is_running", lambda name: True)
    monkeypatch.setattr(oc, "_published_port", lambda name: 1234)
    monkeypatch.setattr(oc, "_free_port", lambda: 1234)
    monkeypatch.setattr(oc, "wait_until_ready", lambda *a, **k: None)
    monkeypatch.setattr(oc, "_api", lambda *a, **k: {"coreVersion": "18.0.1"})
    return oc.start(
        image="openproject/openproject:18.0.1", keep=keep, progress=lambda m: None
    )


def test_container_that_is_not_kept_mints_its_own_token(monkeypatch, tmp_path):
    minted: list[str] = []
    monkeypatch.setattr(oc, "mint_api_token", lambda name: minted.append(name) or "t")
    monkeypatch.setattr(
        oc, "kept_api_token", lambda *a, **k: pytest.fail("cached a token")
    )
    monkeypatch.setattr(oc, "_token_cache_dir", lambda: pytest.fail("cache used"))
    assert _start(monkeypatch, keep=False).api_key == "t"
    assert _start(monkeypatch, keep=False).api_key == "t"
    assert minted == ["op-mcp-test-18.0.1"] * 2


def test_kept_container_takes_the_cached_token(monkeypatch):
    calls = []
    monkeypatch.setattr(
        oc, "mint_api_token", lambda name: pytest.fail("minted without the cache")
    )
    monkeypatch.setattr(
        oc,
        "kept_api_token",
        lambda name, url, progress: calls.append((name, url)) or "cached",
    )
    assert _start(monkeypatch, keep=True).api_key == "cached"
    assert calls == [("op-mcp-test-18.0.1", "http://127.0.0.1:1234")]


def test_token_cache_dir_is_private_and_under_the_user_cache(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    path = oc._token_cache_dir()
    assert path == tmp_path / "op-mcp-test" / "tokens"
    assert stat.S_IMODE(path.stat().st_mode) == 0o700


def test_rails_runner_is_stopped_inside_the_container(monkeypatch):
    calls = []

    def fake_docker(*args, check=True, timeout=600):
        calls.append((args, check, timeout))
        return subprocess.CompletedProcess(args, 124, "", "")

    monkeypatch.setattr(oc, "_docker", fake_docker)
    with pytest.raises(oc.OpenProjectHarnessError, match="timed out after 90s"):
        oc.rails_runner("c", "puts 1", timeout=90)
    ((args, check, host_timeout),) = calls
    assert args[5:9] == ("c", "timeout", "--kill-after=10", "90")
    assert args[9:13] == ("bundle", "exec", "rails", "runner")
    assert host_timeout > 90  # the in-container timeout acts first


def test_rails_runner_failure_and_success(monkeypatch):
    _fake_rails(monkeypatch, "TOKEN=x\n")
    assert oc.rails_runner("c", "puts 1").stdout == "TOKEN=x\n"
    monkeypatch.setattr(
        oc,
        "_docker",
        lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "boom"),
    )
    with pytest.raises(oc.OpenProjectHarnessError, match="docker exec failed: boom"):
        oc.rails_runner("c", "puts 1")


def test_docker_timeout_is_a_harness_error(monkeypatch):
    def run(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(oc.subprocess, "run", run)
    with pytest.raises(oc.OpenProjectHarnessError, match="docker exec c timed out"):
        oc._docker("exec", "c", "true", timeout=5)
