"""Unit tests for the disposable-OpenProject harness helpers (no Docker needed)."""

import os
import stat
import subprocess
import threading
import time
import urllib.error

import openproject_container as oc
import pytest
from system_env import posix_only


@pytest.fixture(autouse=True)
def _private_cache(monkeypatch, tmp_path):
    """Keep the harness's lock and token files out of the user's own cache."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg-cache"))
    # These fake docker's one-off runs; tests/test_rails_process.py has the
    # process kept in an unshared container.
    monkeypatch.delenv("OPENPROJECT_TEST_INSTANCE_SETTINGS", raising=False)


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


def test_create_categories_runs_rails_once_and_returns_their_ids(monkeypatch):
    calls = []

    def fake_docker(*args, check=True, timeout=600):
        calls.append(args)
        return subprocess.CompletedProcess(
            ["docker", *args], 0, stdout="CATEGORY=11\nCATEGORY=12\n", stderr=""
        )

    monkeypatch.setattr(oc, "_docker", fake_docker)
    instance = oc.OpenProjectInstance("http://x", "k", container="c")
    assert instance.create_categories(5, "Assembly", "Spare part") == {
        "Assembly": 11,
        "Spare part": 12,
    }
    (args,) = calls
    assert "Project.find(5)" in args[-1]
    assert 'name: "Spare part"' in args[-1]


def test_create_categories_fails_when_one_is_missing(monkeypatch):
    _fake_logs(monkeypatch, "CATEGORY=11\n")
    instance = oc.OpenProjectInstance("http://x", "k", container="c")
    with pytest.raises(oc.OpenProjectHarnessError, match="could not create"):
        instance.create_categories(5, "Assembly", "Spare part")
    with pytest.raises(oc.OpenProjectHarnessError, match="needs the container"):
        oc.OpenProjectInstance("http://x", "k").create_categories(5, "Assembly")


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
    monkeypatch.setattr(oc, "mint_api_token", lambda name, login=None: "token")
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


def test_the_harness_token_is_the_seeded_admins(monkeypatch):
    # Not OpenProject's System user, the first admin by ID (#249).
    calls = _fake_rails(monkeypatch, "TOKEN=opapi-abc ID=12\n")
    assert oc.mint_api_token("c") == "opapi-abc"
    (args,) = calls
    assert args[:3] == ("exec", "-u", "app") and "c" in args
    assert 'User.find_by!(login: "admin")' in args[-1]
    assert "Token::API.create!(user: user)" in args[-1]


def test_a_token_for_another_login_or_the_system_user(monkeypatch):
    calls = _fake_rails(monkeypatch, "TOKEN=t ID=7\n")
    assert oc.mint_api_token("c", "mcp-user-1") == "t"
    assert oc.mint_system_token("c") == ("t", 7)
    assert 'User.find_by!(login: "mcp-user-1")' in calls[0][-1]
    assert "user = User.system;" in calls[1][-1]
    assert "ID=#{token.id}" in calls[1][-1]


def test_delete_one_api_token(monkeypatch):
    instance = oc.OpenProjectInstance("http://x", "k", container="c")
    calls = _fake_rails(monkeypatch, "DELETED=1\n")
    instance.delete_api_token(7)
    assert "Token::API.where(id: 7).delete_all" in calls[0][-1]
    _fake_rails(monkeypatch, "DELETED=0\n")
    with pytest.raises(oc.OpenProjectHarnessError, match="could not delete"):
        instance.delete_api_token(7)
    with pytest.raises(oc.OpenProjectHarnessError, match="needs the container"):
        oc.OpenProjectInstance("http://x", "k").delete_api_token(7)


def test_minting_fails_loudly_without_a_token(monkeypatch):
    _fake_rails(monkeypatch, "nothing\n")
    with pytest.raises(oc.OpenProjectHarnessError, match="for 'admin'"):
        oc.mint_api_token("c")
    with pytest.raises(oc.OpenProjectHarnessError, match="for the System user"):
        oc.mint_system_token("c")


def test_a_user_without_a_token_needs_no_container(monkeypatch):
    # The list sweep's bystander: a member whose key is never used.
    instance = oc.OpenProjectInstance("http://x", "k")
    posted = []

    def request(method, path, body=None):
        posted.append((method, path, body))
        return {"id": 9, "login": body["login"]}

    monkeypatch.setattr(instance, "request", request)
    monkeypatch.setattr(oc, "_docker", lambda *a, **k: pytest.fail("no Rails boot"))
    user = instance.create_user_with_token(token=False)
    assert user["id"] == 9 and "api_key" not in user
    assert posted[0][:2] == ("POST", "/users")
    with pytest.raises(oc.OpenProjectHarnessError, match="needs the container"):
        instance.create_user_with_token()


# The kept container's API token, created once (#366).

CONTAINER_A = "a" * 64
CONTAINER_B = "b" * 64


class FakeContainer:
    """The docker CLI and the API of one kept container, for kept_api_token.

    ``mint`` counts the token runners (and how many run at once) and the
    logins they were for; the API accepts the tokens minted since the
    container was (re)created.
    """

    def __init__(self, monkeypatch, tmp_path, container_id=CONTAINER_A):
        self.container_id = container_id
        self.valid: set[str] = set()
        self.minted: list[str] = []
        self.logins: list[str | None] = []
        self.running = 0
        self.most_at_once = 0
        self.checks: list[str] = []
        self.mint_seconds = 0.0
        self.counter = threading.Lock()
        self.cache = tmp_path / "op-mcp-test"
        self.cache.mkdir(mode=0o700)
        monkeypatch.setattr(oc, "_cache_dir", lambda: self.cache)
        monkeypatch.setattr(oc, "_docker", self.docker)
        monkeypatch.setattr(oc, "mint_api_token", self.mint)
        monkeypatch.setattr(oc, "_token_status", self.status)

    def docker(self, *args, check=True, timeout=600):
        assert args[:3] == ("inspect", "-f", "{{.Id}}"), args
        return subprocess.CompletedProcess(args, 0, self.container_id + "\n", "")

    def mint(self, name, login=None):
        self.logins.append(login)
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


NAME = "op-mcp-test-18.0.1"


def _kept_token(name=NAME):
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
    posix_only("file modes and owners")
    fake = FakeContainer(monkeypatch, tmp_path)
    _kept_token()
    token_file = fake.cache / f"{NAME}.admin.token"
    assert token_file.read_text(encoding="utf-8") == f"{CONTAINER_A}\ntoken-1\n"
    assert stat.S_IMODE(token_file.stat().st_mode) == 0o600
    lock = fake.cache / f"{NAME}.token.lock"
    assert stat.S_IMODE(lock.stat().st_mode) == 0o600
    assert fake.logins == ["admin"]  # the seeded admin, as the file name says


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
    # The new token replaces the old one: the cache doesn't grow per container.
    assert sorted(path.name for path in fake.cache.iterdir()) == [
        f"{NAME}.admin.token",
        f"{NAME}.token.lock",
    ]
    token_file = fake.cache / f"{NAME}.admin.token"
    assert token_file.read_text(encoding="utf-8") == f"{CONTAINER_B}\ntoken-2\n"
    assert _kept_token() == "token-2"
    assert fake.checks == ["token-2"]


def test_unreadable_cache_entry_is_replaced(monkeypatch, tmp_path):
    fake = FakeContainer(monkeypatch, tmp_path)
    (fake.cache / f"{NAME}.admin.token").write_text("garbage", encoding="utf-8")
    assert _kept_token() == "token-1"
    assert fake.checks == []


def test_token_cached_for_another_user_is_not_reused(monkeypatch, tmp_path):
    fake = FakeContainer(monkeypatch, tmp_path)
    # A session before #249 cached the System user's token, the first admin's,
    # for this very container: it still authenticates, but isn't the admin's.
    fake.valid.add("system-token")
    old = fake.cache / f"{NAME}.first-admin.token"
    old.write_text(f"{CONTAINER_A}\nsystem-token\n", encoding="utf-8")
    assert _kept_token() == "token-1"
    assert fake.checks == []  # the System user's token isn't even tried
    assert fake.logins == ["admin"]  # minted for the user it's filed under
    assert (fake.cache / f"{NAME}.admin.token").exists()
    assert (
        old.read_text(encoding="utf-8") == f"{CONTAINER_A}\nsystem-token\n"
    )  # left alone
    # Another harness user files its token apart from the admin's too.
    monkeypatch.setattr(oc, "HARNESS_TOKEN_LOGIN", "mcp-user-1")
    assert _kept_token() == "token-2"
    assert fake.checks == []
    assert fake.logins == ["admin", "mcp-user-1"]
    assert (fake.cache / f"{NAME}.mcp-user-1.token").exists()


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
    holder = os.open(fake.cache / "c.token.lock", os.O_RDWR | os.O_CREAT)
    oc.file_lock.lock(holder)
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
    minted: list[tuple[str, str | None]] = []
    monkeypatch.setattr(
        oc,
        "mint_api_token",
        lambda name, login=None: minted.append((name, login)) or "t",
    )
    monkeypatch.setattr(
        oc, "kept_api_token", lambda *a, **k: pytest.fail("cached a token")
    )
    monkeypatch.setattr(oc, "_cache_dir", lambda: pytest.fail("cache used"))
    assert _start(monkeypatch, keep=False).api_key == "t"
    monkeypatch.setattr(oc, "HARNESS_TOKEN_LOGIN", "mcp-user-1")
    assert _start(monkeypatch, keep=False).api_key == "t"
    # The same user as a kept container's token (see kept_api_token).
    assert minted == [(NAME, "admin"), (NAME, "mcp-user-1")]


def test_kept_container_takes_the_cached_token(monkeypatch):
    calls = []
    monkeypatch.setattr(
        oc,
        "mint_api_token",
        lambda name, login=None: pytest.fail("minted without the cache"),
    )
    monkeypatch.setattr(
        oc,
        "kept_api_token",
        lambda name, url, progress: calls.append((name, url)) or "cached",
    )
    assert _start(monkeypatch, keep=True).api_key == "cached"
    assert calls == [("op-mcp-test-18.0.1", "http://127.0.0.1:1234")]


def test_cache_dir_is_private_and_under_the_user_cache(monkeypatch, tmp_path):
    posix_only("file modes and owners")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    path = oc._cache_dir()
    assert path == tmp_path / "op-mcp-test"
    assert stat.S_IMODE(path.stat().st_mode) == 0o700


def test_cache_dir_that_already_existed_is_made_private(monkeypatch, tmp_path):
    posix_only("file modes and owners")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    existing = tmp_path / "op-mcp-test"
    existing.mkdir()
    existing.chmod(0o755)  # e.g. made by hand with mkdir -p
    assert stat.S_IMODE(oc._cache_dir().stat().st_mode) == 0o700


def test_cache_dir_must_not_be_a_link(monkeypatch, tmp_path):
    posix_only("file modes and owners")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir(mode=0o700)
    (tmp_path / "op-mcp-test").symlink_to(elsewhere)
    with pytest.raises(oc.OpenProjectHarnessError, match="owned by this user"):
        oc._cache_dir()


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


# The rails runners of one container take turns (#366).


class FakeRunners:
    """``docker exec`` of rails runners: counts how many run at once."""

    def __init__(self, monkeypatch, seconds=0.0):
        self.seconds = seconds
        self.running = 0
        self.most_at_once = 0
        self.runs = 0
        self.counter = threading.Lock()
        monkeypatch.setattr(oc, "_docker", self.docker)

    def docker(self, *args, check=True, timeout=600):
        if args[:3] == ("inspect", "-f", "{{.Id}}"):
            return subprocess.CompletedProcess(args, 0, CONTAINER_A + "\n", "")
        assert args[0] == "exec", args
        with self.counter:
            self.running += 1
            self.runs += 1
            self.most_at_once = max(self.most_at_once, self.running)
        time.sleep(self.seconds)
        with self.counter:
            self.running -= 1
        ruby = args[-1]
        out = "TOKEN=t ID=1\n" if "Token::API.create!" in ruby else "BACKDATED=1\n"
        return subprocess.CompletedProcess(args, 0, out, "")


def _in_threads(*targets, timeout=30):
    errors: list[BaseException] = []
    barrier = threading.Barrier(len(targets))

    def run(target):
        barrier.wait()
        try:
            target()
        except BaseException as exc:  # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(t,), daemon=True) for t in targets]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=timeout)
    assert not any(thread.is_alive() for thread in threads), "a runner never ran"
    assert errors == []


def test_rails_runners_in_one_container_take_turns(monkeypatch):
    runners = FakeRunners(monkeypatch, seconds=0.1)
    instance = oc.OpenProjectInstance("http://x", "k", container="c")
    monkeypatch.setattr(
        instance, "request", lambda method, path, body=None: {"login": "u"}
    )
    _in_threads(
        lambda: instance.backdate_work_package(7, 10),
        lambda: instance.backdate_work_package(8, 10),
        instance.create_user_with_token,
        instance.create_user_with_token,
        lambda: oc.rails_runner("c", "puts 1"),
    )
    assert runners.runs == 5
    assert runners.most_at_once == 1


def test_rails_runners_of_other_containers_do_not_wait(monkeypatch, tmp_path):
    runners = FakeRunners(monkeypatch)
    holder = os.open(oc._cache_dir() / "c.runner.lock", os.O_RDWR | os.O_CREAT)
    oc.file_lock.lock(holder)
    try:
        oc.rails_runner("d", "puts 1", progress=pytest.fail)
    finally:
        os.close(holder)
    assert runners.runs == 1


def test_waiting_rails_runner_reports_progress(monkeypatch):
    runners = FakeRunners(monkeypatch)
    holder = os.open(oc._cache_dir() / "c.runner.lock", os.O_RDWR | os.O_CREAT)
    oc.file_lock.lock(holder)
    messages: list[str] = []
    waiter = threading.Thread(
        target=lambda: oc.rails_runner("c", "puts 1", progress=messages.append),
        daemon=True,
    )
    waiter.start()
    deadline = time.monotonic() + 10
    while not messages and time.monotonic() < deadline:
        time.sleep(0.01)
    assert runners.runs == 0  # still waiting for the lock
    os.close(holder)
    waiter.join(timeout=10)
    assert messages == ["waiting for another session's rails runner in c"]
    assert runners.runs == 1


def test_minting_the_kept_token_takes_the_runner_lock_too(monkeypatch):
    """The token lock and the runner lock are separate files: minting under
    the one takes the other without waiting for itself."""
    runners = FakeRunners(monkeypatch)
    monkeypatch.setattr(oc, "_token_status", lambda url, api_key: 200)
    tokens: list[str] = []
    _in_threads(lambda: tokens.append(_kept_token()), timeout=10)
    assert tokens == ["t"]
    assert runners.runs == 1
    assert sorted(path.name for path in oc._cache_dir().iterdir()) == [
        f"{NAME}.admin.token",
        f"{NAME}.runner.lock",
        f"{NAME}.token.lock",
    ]


def test_a_system_token_is_never_cached(monkeypatch):
    """mint_system_token takes the runner lock like any runner, but neither
    reads nor writes the harness's cached token (#249, #366)."""
    runners = FakeRunners(monkeypatch)
    monkeypatch.setattr(oc, "kept_api_token", lambda *a, **k: pytest.fail("cache"))
    cached = oc._cache_dir() / "c.admin.token"
    cached.write_text(f"{CONTAINER_A}\nadmin-token\n", encoding="utf-8")
    assert oc.mint_system_token("c") == ("t", 1)
    assert runners.runs == 1
    assert sorted(path.name for path in oc._cache_dir().iterdir()) == [
        "c.admin.token",
        "c.runner.lock",
    ]
    assert cached.read_text(encoding="utf-8") == f"{CONTAINER_A}\nadmin-token\n"
