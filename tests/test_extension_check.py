"""scripts/extension_check.ps1, which checks the installed extension (#634).

Runs it on a made-up Claude Desktop folder, wherever a PowerShell is: in CI on
windows-latest with Windows PowerShell 5.1, which every Windows has.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "extension_check.ps1"
SHELL = shutil.which("powershell") or shutil.which("pwsh")
TOKEN = "opapi-made-up-token-0123456789"
START = "2026-12-31T03:00:00.000Z [op-mcp] [info] Initializing server...\n"

needs_powershell = pytest.mark.skipif(SHELL is None, reason="no PowerShell here")


class Desktop:
    """Claude Desktop's folders on a computer where all is well."""

    def __init__(self, top: Path) -> None:
        self.top = top
        self.logs = top / "Logs"
        self.logs.mkdir()
        self.log = self.logs / "mcp-server-op-mcp.log"
        # An error from before the last start doesn't count.
        self.write(self.log, START + "ERROR old\n" + START + "Grüße 📰 ready\n")
        self.write(self.logs / "main.log", "[UV Discovery] Found system UV: uv.exe\n")
        self.token = top / "token.txt"
        self.write(self.token, TOKEN + "\n")
        self.extension = self.install("op-mcp.one")

    def write(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def install(self, name: str, version: str = "2.3.0") -> Path:
        folder = self.top / "Claude Extensions" / name
        manifest = {"name": "op-mcp", "version": version}
        self.write(folder / "manifest.json", json.dumps(manifest))
        self.write(folder / "uv.lock", "")
        self.write(folder / ".venv" / "pyvenv.cfg", "version_info = 3.14.2\n")
        return folder

    def check(self) -> tuple[int, str]:
        assert SHELL is not None
        done = subprocess.run(
            [
                *(SHELL, "-NoProfile", "-ExecutionPolicy", "Bypass"),
                *("-File", str(SCRIPT), "-Version", "2.3.0", "-Python", "3.14"),
                *("-TokenFile", str(self.token), "-Logs", str(self.logs)),
                *("-Extensions", str(self.top / "Claude Extensions")),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        return done.returncode, done.stdout + done.stderr


@pytest.fixture
def desktop(tmp_path: Path) -> Desktop:
    return Desktop(tmp_path)


@needs_powershell
def test_a_good_install_passes(desktop):
    code, shown = desktop.check()
    assert code == 0, shown
    assert "FAIL" not in shown
    assert "| The uv Desktop used | note | the computer's own |" in shown


def _second_extension(desktop: Desktop) -> None:
    desktop.install("op-mcp.two")


def _old_version(desktop: Desktop) -> None:
    desktop.install("op-mcp.one", version="2.2.0")


def _other_python(desktop: Desktop) -> None:
    config = desktop.extension / ".venv" / "pyvenv.cfg"
    desktop.write(config, "version_info = 3.13.9\n")


def _no_lock(desktop: Desktop) -> None:
    (desktop.extension / "uv.lock").unlink()


def _error(desktop: Desktop) -> None:
    desktop.write(desktop.log, START + "ERROR it broke\n")


def _broken_text(desktop: Desktop) -> None:
    desktop.write(desktop.log, START + "Gr\ufffde \\u2705\n")


def _no_log(desktop: Desktop) -> None:
    desktop.log.unlink()


def _leak(desktop: Desktop) -> None:
    desktop.write(desktop.logs / "other.log", f"key={TOKEN}\n")


def _no_token(desktop: Desktop) -> None:
    desktop.write(desktop.token, "\n")


@needs_powershell
@pytest.mark.parametrize(
    ("spoil", "check"),
    [
        (_second_extension, "One op-mcp extension is installed"),
        (_old_version, "Its version"),
        (_other_python, "Its Python"),
        (_no_lock, "Its uv.lock"),
        (_error, "No error since its last start"),
        (_broken_text, "No broken characters since then"),
        (_no_log, "op-mcp's log exists"),
        (_leak, "The token is in no log"),
        (_no_token, "The token is in no log"),
    ],
)
def test_what_is_wrong_is_named(desktop, spoil, check):
    spoil(desktop)
    code, shown = desktop.check()
    failed = [line.split(" | ")[0] for line in shown.splitlines() if "| FAIL |" in line]
    assert (code, failed) == (1, [f"| {check}"]), shown
    assert TOKEN not in shown


def test_windows_powershell_can_read_the_script():
    """5.1 reads a script without a byte order mark as ANSI."""
    assert SCRIPT.read_bytes().isascii()
