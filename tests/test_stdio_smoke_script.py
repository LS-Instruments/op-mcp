"""scripts/mcp_stdio_smoke.py, which the clean-install workflow runs (#207).

The workflow runs it only on its own schedule and on dependency changes;
running it here too keeps it working as the server changes. It starts the
installed ``op-mcp`` over stdio, so this test needs no OpenProject either.
"""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from openproject_mcp.version import __version__

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "mcp_stdio_smoke.py"


@pytest.fixture
def smoke() -> ModuleType:
    """The script, imported as a module (scripts/ is not a package)."""
    spec = importlib.util.spec_from_file_location("mcp_stdio_smoke", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(*args: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=180,
        encoding="utf-8",
        env={**os.environ, **env},
    )


def test_completes_the_handshake_with_the_installed_server():
    out = _run("--expect-version", __version__)
    assert out.returncode == 0, out.stdout + out.stderr
    assert f"server: op-mcp {__version__}" in out.stdout
    assert "tools/list:" in out.stdout
    assert "encoding of a tool's text: ok" in out.stdout
    assert "encoding of the log: ok" in out.stdout
    assert out.stdout.rstrip().endswith("ok")


def test_starts_the_server_with_the_command_given():
    """The bundle's check starts the server as Claude Desktop does (#203):
    with the command after --, not op-mcp next to this Python."""
    out = _run(
        "--expect-version", __version__, "--", sys.executable, "-m", "openproject_mcp"
    )
    assert out.returncode == 0, out.stdout + out.stderr
    assert f"starting: {sys.executable} -m openproject_mcp" in out.stdout
    assert out.stdout.rstrip().endswith("ok")


def test_fails_on_another_version():
    out = _run("--expect-version", "0.0.0")
    assert out.returncode != 0
    assert "expected '0.0.0'" in out.stdout + out.stderr


def test_scratch_directory_is_empty_and_removed(smoke):
    with smoke.scratch_directory() as path:
        assert os.listdir(path) == []
    assert not os.path.exists(path)


def test_scratch_directory_still_in_use_is_left_behind(smoke, monkeypatch, capsys):
    """Windows: the server's process tree can hold the directory (WinError 32)
    for a moment after the client closed. That must not fail the smoke test."""
    calls = []

    def busy(path):
        calls.append(path)
        raise PermissionError(13, "being used by another process", path)

    monkeypatch.setattr(smoke.shutil, "rmtree", busy)
    monkeypatch.setattr(smoke.time, "sleep", lambda seconds: None)
    try:
        with smoke.scratch_directory() as path:
            pass
        assert len(calls) == smoke.CLEANUP_ATTEMPTS
        assert f"note: left {path} behind" in capsys.readouterr().out
    finally:
        os.rmdir(path)


def test_scratch_directory_removed_once_released(smoke, monkeypatch):
    real_rmtree = smoke.shutil.rmtree
    calls = []

    def busy_once(path):
        calls.append(path)
        if len(calls) == 1:
            raise PermissionError(13, "being used by another process", path)
        real_rmtree(path)

    monkeypatch.setattr(smoke.shutil, "rmtree", busy_once)
    monkeypatch.setattr(smoke.time, "sleep", lambda seconds: None)
    with smoke.scratch_directory() as path:
        pass
    assert len(calls) == 2
    assert not os.path.exists(path)


def test_placeholders_unless_a_connection_is_tested(smoke, monkeypatch):
    """The release-candidate test (#566) calls test_connection with the
    harness's settings; otherwise a developer's own never reach the server."""
    monkeypatch.setenv("OPENPROJECT_URL", "http://127.0.0.1:5")
    monkeypatch.setenv("OPENPROJECT_API_KEY", "harness-key")
    assert smoke.openproject_settings(False)["OPENPROJECT_API_KEY"] == "placeholder"
    assert smoke.openproject_settings(True) == {
        "OPENPROJECT_URL": "http://127.0.0.1:5",
        "OPENPROJECT_API_KEY": "harness-key",
    }


def test_test_connection_needs_the_settings(smoke, monkeypatch):
    monkeypatch.delenv("OPENPROJECT_URL", raising=False)
    monkeypatch.delenv("OPENPROJECT_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="OPENPROJECT_URL and OPENPROJECT_API_KEY"):
        smoke.openproject_settings(True)


@pytest.mark.parametrize(
    ("log", "why"),
    [
        (b"", "empty"),
        ("client ready für x".encode("cp1252"), "isn't UTF-8"),
        (rb"\u2705 client ready", r"shows \\u2705"),
        (rb"\U0001f680 starting", r"shows \\U0001f680"),
    ],
    ids=["empty", "windows-encoding", "escape", "long-escape"],
)
def test_a_log_that_isnt_plain_utf_8_fails(smoke, log, why):
    with pytest.raises(SystemExit, match=why):
        smoke.check_log(log)


def test_a_utf_8_log_with_a_windows_path_passes(smoke):
    smoke.check_log("client ready ✅ C:\\users\\Ünal".encode())


class _Garbling:
    """A client whose server reads UTF-8 as Windows' own encoding."""

    async def call_tool(self, name, arguments, raise_on_error):
        text = arguments["file_path"].encode().decode("cp1252", "replace")
        part = type("Part", (), {"text": f"no file at '{text}'"})()
        return type("Result", (), {"content": [part]})()


async def test_garbled_text_fails(smoke):
    with pytest.raises(SystemExit, match="came back changed"):
        await smoke.check_encoding(_Garbling())


def test_a_server_that_doesnt_start_says_why():
    code = "import sys; print('no settings \u2705', file=sys.stderr); print('why'); sys.exit(1)"
    # A Windows console's encoding, on every system: it has no emoji.
    out = _run(
        "--", sys.executable, "-X", "utf8", "-c", code, PYTHONIOENCODING="cp1252"
    )
    assert out.returncode != 0
    assert "print('no settings \\u2705'" in out.stdout
    assert "no settings \\u2705\n" in out.stderr
