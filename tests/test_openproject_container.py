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
