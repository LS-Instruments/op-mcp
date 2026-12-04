"""scripts/mcp_stdio_smoke.py, which the clean-install workflow runs (#207).

The workflow runs it only on its own schedule and on dependency changes;
running it here too keeps it working as the server changes. It starts the
installed ``op-mcp`` over stdio, so this test needs no OpenProject either.
"""

import subprocess
import sys
from pathlib import Path

from openproject_mcp.version import __version__

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "mcp_stdio_smoke.py"


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=180,
    )


def test_completes_the_handshake_with_the_installed_server():
    out = _run("--expect-version", __version__)
    assert out.returncode == 0, out.stdout + out.stderr
    assert f"initialize: op-mcp {__version__}" in out.stdout
    assert "tools/list:" in out.stdout
    assert out.stdout.rstrip().endswith("ok")


def test_fails_on_another_version():
    out = _run("--expect-version", "0.0.0")
    assert out.returncode != 0
    assert "expected '0.0.0'" in out.stdout + out.stderr
