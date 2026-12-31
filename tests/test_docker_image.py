"""The Docker image (issue #49): checks a built image from the outside.

Skipped unless OP_MCP_IMAGE names an image, which CI's "Docker image" job
builds; locally:

    docker build -t op-mcp:dev .
    OP_MCP_IMAGE=op-mcp:dev uv run pytest tests/test_docker_image.py -v

No OpenProject is needed: the server starts with a placeholder URL, and no
check calls a tool.
"""

import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from openproject_mcp.version import __version__

IMAGE = os.getenv("OP_MCP_IMAGE")
# The one supported Python (#207), which the image is built on.
PYTHON = (
    (Path(__file__).parents[1] / ".python-version").read_text(encoding="utf-8").strip()
)
pytestmark = pytest.mark.skipif(
    not IMAGE, reason="set OP_MCP_IMAGE to a built image to test it"
)

SETTINGS = [
    "-e",
    "OPENPROJECT_URL=https://op.invalid",
    "-e",
    "OPENPROJECT_API_KEY=placeholder",
    "-e",
    "MCP_ALLOWED_HOSTS=localhost",  # published on loopback only (#280)
]
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "image-test", "version": "0"},
    },
}


def _docker(*args: str, timeout: float = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        encoding="utf-8",
    )


def _config() -> dict:
    out = _docker("image", "inspect", "--format", "{{json .Config}}", IMAGE)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _request(
    url: str, *, key: str | None = None, body: dict | None = None, host: str = ""
):
    headers = {"Accept": "application/json, text/event-stream"}
    if host:
        headers["Host"] = host
    if body is not None:
        headers["Content-Type"] = "application/json"
    if key:
        headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode() if body is not None else None,
        headers=headers,
        method="POST" if body is not None else "GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()


@pytest.fixture(scope="module")
def server():
    """The image as documented: HTTP on 8000 with a client key."""
    run = _docker(
        "run",
        "-d",
        "-p",
        "127.0.0.1::8000",
        *SETTINGS,
        "-e",
        "MCP_API_KEYS=image-test-key:Tester",
        IMAGE,
    )
    assert run.returncode == 0, run.stderr
    container = run.stdout.strip()
    try:
        port = _docker("port", container, "8000/tcp").stdout.split(":")[-1].strip()
        status = "starting"
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            status = _docker(
                "inspect", "--format", "{{.State.Health.Status}}", container
            ).stdout.strip()
            if status in ("healthy", "unhealthy") or not status:
                break
            time.sleep(1)
        logs = _docker("logs", container).stderr[-3000:]
        assert status == "healthy", f"health: {status!r}\n{logs}"
        yield container, f"http://127.0.0.1:{port}"
    finally:
        _docker("rm", "-f", container)


def test_runs_as_a_fixed_non_root_user():
    assert _config()["User"] == "10001:10001"
    out = _docker("run", "--rm", "--entrypoint", "id", IMAGE)
    assert out.stdout.startswith("uid=10001(op-mcp) gid=10001(op-mcp)"), out.stdout


def test_starts_the_http_transport_with_a_port_and_a_healthcheck():
    config = _config()
    assert config["Entrypoint"] == ["op-mcp"]
    assert config["Cmd"] == ["--transport", "http"]
    assert "8000/tcp" in config["ExposedPorts"]
    assert "/health" in " ".join(config["Healthcheck"]["Test"])


def test_contains_the_installed_package_only():
    """No sources, tests or development tools: a non-editable install."""
    script = (
        "import importlib.util as u, os, openproject_mcp; "
        "print(openproject_mcp.__file__); "
        "print([m for m in ('pytest', 'ruff', 'mypy', 'uv') if u.find_spec(m)]); "
        "print(os.listdir('/app'), os.path.exists('/src'))"
    )
    out = _docker("run", "--rm", "--entrypoint", "python", IMAGE, "-c", script)
    assert out.returncode == 0, out.stderr
    location, extras, layout = out.stdout.splitlines()
    assert location.startswith(f"/opt/op-mcp/lib/python{PYTHON}/site-packages/")
    assert extras == "[]"
    assert layout == "[] False"


def test_version():
    out = _docker("run", "--rm", IMAGE, "--version")
    assert out.stdout.strip() == f"op-mcp {__version__}"


def test_refuses_to_start_without_client_keys():
    out = _docker("run", "--rm", *SETTINGS, IMAGE, timeout=90)
    assert out.returncode != 0
    assert "Refusing to start without authentication" in out.stderr


def test_refuses_to_start_without_allowed_hosts():
    """It listens on 0.0.0.0, so it needs the names clients use (#280)."""
    out = _docker(
        "run",
        "--rm",
        *SETTINGS[:4],
        "-e",
        "MCP_API_KEYS=image-test-key:Tester",
        IMAGE,
        timeout=90,
    )
    assert out.returncode != 0
    assert "Refusing to start: listening on 0.0.0.0 needs MCP_ALLOWED_HOSTS" in (
        out.stderr
    )


def test_healthy_behind_a_proxy():
    """The probe is local: proxy variables set in the container don't break it."""
    run = _docker(
        "run",
        "-d",
        *SETTINGS,
        "-e",
        "MCP_API_KEYS=image-test-key:Tester",
        "-e",
        "http_proxy=http://proxy.invalid:3128",
        "-e",
        "HTTP_PROXY=http://proxy.invalid:3128",
        "-e",
        "no_proxy=localhost",
        "--health-interval=1s",
        "--health-start-period=0s",
        IMAGE,
    )
    assert run.returncode == 0, run.stderr
    container = run.stdout.strip()
    try:
        status = ""
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            status = _docker(
                "inspect", "--format", "{{.State.Health.Status}}", container
            ).stdout.strip()
            if status in ("healthy", "unhealthy"):
                break
            time.sleep(1)
        assert status == "healthy"
    finally:
        _docker("rm", "-f", container)


def test_healthy_and_authenticated(server):
    _, url = server
    assert _request(f"{url}/health") == (200, '{"status":"ok"}')
    status, _ = _request(f"{url}/mcp", body=INITIALIZE)
    assert status == 401
    status, body = _request(f"{url}/mcp", key="image-test-key", body=INITIALIZE)
    assert status == 200
    assert f'"version":"{__version__}"' in body.replace(" ", "")


def test_checks_the_host(server):
    """A name not in MCP_ALLOWED_HOSTS gets 421, before the key; the
    healthcheck, on 127.0.0.1, still passes (the fixture waits for it)."""
    _, url = server
    assert _request(f"{url}/health", host="evil.example")[0] == 421
    status, _ = _request(
        f"{url}/mcp", key="image-test-key", body=INITIALIZE, host="evil.example"
    )
    assert status == 421
    assert _request(f"{url}/health", host="localhost")[0] == 200
