"""OpenProject version detection and feature gating (issue #30). Network-free."""

import re
from pathlib import Path

import pytest
from aioresponses import aioresponses
from fastmcp.exceptions import ToolError

from openproject_mcp import compat
from openproject_mcp.api.errors import TransportError
from openproject_mcp.client import OpenProjectAPIError, OpenProjectClient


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
    [
        ("17.9.8", (17, 9, 8)),
        ("14.6", (14, 6)),
        ("16.6.10-slim", (16, 6, 10)),
        ("", None),
        (None, None),
    ],
)
def test_parse_version(text, expected):
    assert compat.parse_version(text) == expected


@pytest.mark.parametrize(
    "version,fragment",
    [
        ("14.6.3", "older than the supported"),
        ("15.0.0", None),
        ("18.0.1", None),
        ("19.0.0", "newer than the supported versions (15–18): it isn't supported"),
        (None, None),
    ],
)
def test_support_warning(version, fragment):
    warning = compat.support_warning(version)
    assert (warning is None) if fragment is None else (fragment in warning)


@pytest.mark.parametrize(
    "version,supported,code",
    [
        ("14.6.3", False, "version_unsupported"),
        ("15.0.0", True, None),
        ("18.0.1", True, None),
        ("19.0.0", False, "version_untested"),
        ("dev", None, "version_unreadable"),
        ("", None, None),
        (None, None, None),
    ],
)
def test_version_support(version, supported, code):
    """Whether a version is supported, and why not: the code says why it
    isn't, with the warning; a version that isn't reported needs neither."""
    support = compat.version_support(version)
    assert (support.supported, support.code) == (supported, code)
    assert support.warning == compat.support_warning(version)
    assert (support.warning is None) is (code is None)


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
    assert (
        str(exc.value)
        == "Sprints and backlogs need OpenProject 17.3 or later; this server runs 16.6.10."
    )


@pytest.mark.parametrize(
    "client", [_Root(version=None), _Root(error=OpenProjectAPIError(401, "x"))]
)
async def test_require_goes_ahead_when_version_unknown(client):
    await compat.require(client, "sprints")


async def test_sprint_tools_report_unavailable_on_old_servers(tool_text):
    client = _Root("15.5.1")
    for name, arguments in (
        ("list_sprints", {}),
        ("get_sprint", {"sprint_id": 1}),
        ("list_sprint_work_packages", {"sprint_id": 1}),
        ("list_backlog_work_packages", {"project_id": 1}),
    ):
        with pytest.raises(ToolError, match=r"^Unavailable: ") as caught:
            await tool_text(name, client, **arguments)
        assert "need OpenProject 17.3 or later; this server runs 15.5.1" in str(
            caught.value
        )


@pytest.mark.parametrize(
    "version,expected",
    [
        ("17.9.8", "**Supported**: yes"),
        ("13.0.0", "older than the supported versions"),
        (None, "not reported to this API key"),
    ],
)
async def test_connection_reports_version_and_support(tool_text, version, expected):
    client = _Root(version)
    result = await tool_text("test_connection", client)
    assert result.startswith("✅")
    assert expected in result
    assert await compat.server_version(client) == version  # remembered, no extra call
    assert client.calls == 1


async def test_connection_failure_keeps_its_category(tool_text):
    """The registration maps a failed connection test (#274): the category
    of the client's error, and what the tool was doing."""
    client = _Root(error=TransportError("Cannot connect to host op.test:443"))
    with pytest.raises(
        ToolError,
        match=r"^Connection failed: Failed to test connection: Cannot connect",
    ):
        await tool_text("test_connection", client)


def test_supported_range_matches_ci_matrix():
    """compat's range and the integration matrix must name the same majors."""
    workflow = (
        Path(__file__).resolve().parent.parent / ".github/workflows/integration.yml"
    )
    matrix = re.findall(
        r'^\s+- "(\d+)\.\d+\.\d+"', workflow.read_text(encoding="utf-8"), re.M
    )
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
        raise OpenProjectAPIError(
            self.sprint_status, f"API Error {self.sprint_status}: x"
        )


async def test_404_explained_when_version_hidden():
    message = await compat.explain_unavailable(
        _Root(None), "sprints", OpenProjectAPIError(404, "x")
    )
    assert "need OpenProject 17.3 or later" in message
    assert "isn't reported to this API key" in message


async def test_404_not_explained_on_new_enough_servers():
    # On 17.3+ a 404 means the specific sprint/project doesn't exist.
    assert (
        await compat.explain_unavailable(
            _Root("17.9.8"), "sprints", OpenProjectAPIError(404, "x")
        )
        is None
    )


async def test_404_explained_when_version_has_no_number():
    # parse_version returns None for it; indexing that raised TypeError (#45).
    message = await compat.explain_unavailable(
        _Root("unknown"), "sprints", OpenProjectAPIError(404, "x")
    )
    assert "need OpenProject 17.3 or later" in message


async def test_other_errors_not_explained():
    assert (
        await compat.explain_unavailable(
            _Root(None), "sprints", OpenProjectAPIError(403, "x")
        )
        is None
    )


async def test_sprint_tool_with_hidden_version(tool_text):
    with pytest.raises(ToolError, match=r"^Unavailable: ") as caught:
        await tool_text("list_sprints", _Hidden())
    assert "need OpenProject 17.3 or later" in str(caught.value)


# --- endpoint detection from /api/v3/spec.json (#75) -------------------------

SPEC_17 = {
    "openapi": "3.1.2",
    "paths": {"/api/v3/work_packages": {}, "/api/v3/sprints": {}},
}
SPEC_16 = {"openapi": "3.1.2", "paths": {"/api/v3/work_packages": {}}}


class _Spec(_Root):
    """Hidden version (non-admin key) with a readable (or failing) spec."""

    def __init__(self, spec=None, spec_error=None, version=None):
        super().__init__(version)
        self.spec, self.spec_error, self.spec_calls, self.sprint_calls = (
            spec,
            spec_error,
            0,
            0,
        )

    async def get_api_spec(self):
        self.spec_calls += 1
        if self.spec_error:
            raise self.spec_error
        return self.spec

    async def get_sprints(self, **kwargs):
        self.sprint_calls += 1
        return {"total": 0, "_embedded": {"elements": []}}


async def test_has_endpoint():
    assert await compat.has_endpoint(_Spec(SPEC_17), "/api/v3/sprints") is True
    assert await compat.has_endpoint(_Spec(SPEC_16), "/api/v3/sprints") is False
    assert (
        await compat.has_endpoint(
            _Spec(spec_error=OpenProjectAPIError(403, "x")), "/api/v3/sprints"
        )
        is None
    )


async def test_spec_read_once_and_denial_remembered():
    client = _Spec(spec_error=OpenProjectAPIError(403, "x"))
    await compat.api_paths(client)
    await compat.api_paths(client)
    assert client.spec_calls == 1


@pytest.mark.parametrize(
    "page,content_type",
    [
        ("<!DOCTYPE html><html><title>Sign in</title></html>", "text/html"),
        ("", "application/json"),
    ],
    ids=["page", "empty"],
)
async def test_a_page_in_place_of_the_api_is_read_once(page, content_type):
    """An address that answers with an HTML page, or with nothing (#203),
    won't answer differently on a retry: the version and the spec are asked
    for once per client, and every fact read from the spec is unknown, as for
    a denial."""
    with aioresponses() as http:
        for path in ("", "/spec.json"):
            http.get(
                f"https://op.test/api/v3{path}",
                body=page,
                headers={"Content-Type": content_type},
                repeat=True,
            )
        async with OpenProjectClient("https://op.test", "key") as client:
            for _ in range(3):
                await compat.require(client, "sprints")
            assert await compat.api_paths(client) is None
            assert await compat.lists_display_id(client) is None
            assert await compat.lists_activity_internal(client) is None
        sent = sorted(str(url) for (_, url) in http.requests)
        counts = [len(calls) for calls in http.requests.values()]
    assert sent == ["https://op.test/api/v3", "https://op.test/api/v3/spec.json"]
    assert counts == [1, 1]


async def test_transient_spec_failure_is_retried():
    client = _Spec(spec_error=OpenProjectAPIError(503, "x"))
    assert await compat.api_paths(client) is None
    client.spec_error, client.spec = None, SPEC_17
    assert "/api/v3/sprints" in await compat.api_paths(client)


async def test_require_uses_spec_when_version_hidden():
    await compat.require(_Spec(SPEC_17), "sprints")
    with pytest.raises(compat.FeatureUnavailable) as exc:
        await compat.require(_Spec(SPEC_16), "sprints")
    assert "not available on this server: its API doesn't offer them" in str(exc.value)
    assert "need OpenProject 17.3 or later" in str(exc.value)


async def test_version_message_wins_when_visible():
    with pytest.raises(compat.FeatureUnavailable) as exc:
        await compat.require(_Spec(SPEC_16, version="16.6.10"), "sprints")
    assert "this server runs 16.6.10" in str(exc.value)


async def test_sprint_tool_stops_before_calling_on_spec_without_sprints(tool_text):
    client = _Spec(SPEC_16)
    with pytest.raises(ToolError, match=r"^Unavailable: ") as caught:
        await tool_text("list_sprints", client)
    assert "its API doesn't offer them" in str(caught.value)
    assert client.sprint_calls == 0
