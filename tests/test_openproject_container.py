"""Unit tests for the disposable-OpenProject harness helpers (no Docker needed)."""

import subprocess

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
