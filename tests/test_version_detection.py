"""OpenProject version detection and feature gating (issue #30). Network-free."""

import re
from pathlib import Path

import pytest

from src import compat
from src.client import OpenProjectAPIError
from src.tools import connection, sprints


class _Root:
    """Fake client whose API root reports `version` (None = not reported)."""

    def __init__(self, version="17.9.8", error=None):
        self.version, self.error, self.calls = version, error, 0

    async def test_connection(self):
        self.calls += 1
        if self.error:
            raise self.error
        root = {"_type": "Root", "instanceName": "Test"}
        if self.version:
            root["coreVersion"] = self.version
        return root

    async def get_sprints(self, **kwargs):
        return {"total": 0, "_embedded": {"elements": []}}


@pytest.mark.parametrize(
    "text,expected",
    [("17.9.8", (17, 9, 8)), ("14.6", (14, 6)), ("16.6.10-slim", (16, 6, 10)), ("", None), (None, None)],
)
def test_parse_version(text, expected):
    assert compat.parse_version(text) == expected


@pytest.mark.parametrize(
    "version,fragment",
    [("13.4.1", "older than the supported"), ("14.0.0", None), ("17.9.8", None), ("18.0.0", "newer than the tested"), (None, None)],
)
def test_support_warning(version, fragment):
    warning = compat.support_warning(version)
    assert (warning is None) if fragment is None else (fragment in warning)


async def test_version_is_read_once_per_client():
    client = _Root("16.6.10")
    assert await compat.server_version(client) == "16.6.10"
    assert await compat.server_version(client) == "16.6.10"
    assert client.calls == 1


async def test_failed_lookup_is_not_cached():
    client = _Root(error=OpenProjectAPIError(503, "API Error 503"))
    with pytest.raises(OpenProjectAPIError):
        await compat.server_version(client)
    client.error = None
    assert await compat.server_version(client) == "17.9.8"


@pytest.mark.parametrize("version", ["17.3.0", "17.9.8", "18.1.0"])
async def test_require_allows_new_enough_servers(version):
    await compat.require(_Root(version), "sprints")


async def test_require_refuses_old_servers_with_clear_message():
    with pytest.raises(compat.FeatureUnavailable) as exc:
        await compat.require(_Root("16.6.10"), "sprints")
    assert str(exc.value) == "Sprints and backlogs need OpenProject 17.3 or later; this server runs 16.6.10."


@pytest.mark.parametrize("client", [_Root(version=None), _Root(error=OpenProjectAPIError(401, "x"))])
async def test_require_goes_ahead_when_version_unknown(client):
    await compat.require(client, "sprints")


async def test_sprint_tools_report_unavailable_on_old_servers(monkeypatch):
    monkeypatch.setattr(sprints, "get_client", lambda: _Root("15.5.1"))
    for result in (
        await sprints.list_sprints.fn(),
        await sprints.get_sprint.fn(sprint_id=1),
        await sprints.list_sprint_work_packages.fn(sprint_id=1),
        await sprints.list_backlog_work_packages.fn(project_id=1),
    ):
        assert result.startswith("❌")
        assert "need OpenProject 17.3 or later; this server runs 15.5.1" in result


@pytest.mark.parametrize(
    "version,expected",
    [
        ("17.9.8", "**Supported**: yes"),
        ("13.0.0", "older than the supported versions"),
        (None, "not reported to this API key"),
    ],
)
async def test_connection_reports_version_and_support(monkeypatch, version, expected):
    client = _Root(version)
    monkeypatch.setattr(connection, "get_client", lambda: client)
    result = await connection.test_connection.fn()
    assert result.startswith("✅")
    assert expected in result
    assert await compat.server_version(client) == version  # remembered, no extra call
    assert client.calls == 1


def test_supported_range_matches_ci_matrix():
    """compat's range and the integration matrix must name the same majors."""
    workflow = Path(__file__).resolve().parent.parent / ".github/workflows/integration.yml"
    matrix = re.findall(r'^\s+- "(\d+)\.\d+\.\d+"', workflow.read_text(), re.M)
    assert sorted(int(m) for m in matrix) == list(
        range(compat.OLDEST_SUPPORTED_MAJOR, compat.NEWEST_TESTED_MAJOR + 1)
    )


# --- fallback when the version is hidden (non-admin keys) --------------------


class _Hidden(_Root):
    """Non-admin key: no coreVersion; sprint endpoints 404 like on < 17.3."""

    def __init__(self, version=None, sprint_status=404):
        super().__init__(version)
        self.sprint_status = sprint_status

    async def get_sprints(self, **kwargs):
        raise OpenProjectAPIError(self.sprint_status, f"API Error {self.sprint_status}: x")


async def test_404_explained_when_version_hidden():
    message = await compat.explain_unavailable(_Root(None), "sprints", OpenProjectAPIError(404, "x"))
    assert "need OpenProject 17.3 or later" in message
    assert "isn't reported to this API key" in message


async def test_404_not_explained_on_new_enough_servers():
    # On 17.3+ a 404 means the specific sprint/project doesn't exist.
    assert await compat.explain_unavailable(_Root("17.9.8"), "sprints", OpenProjectAPIError(404, "x")) is None


async def test_other_errors_not_explained():
    assert await compat.explain_unavailable(_Root(None), "sprints", OpenProjectAPIError(403, "x")) is None


async def test_sprint_tool_with_hidden_version(monkeypatch):
    monkeypatch.setattr(sprints, "get_client", lambda: _Hidden())
    result = await sprints.list_sprints.fn()
    assert result.startswith("❌")
    assert "need OpenProject 17.3 or later" in result
