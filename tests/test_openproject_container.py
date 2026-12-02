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
