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
