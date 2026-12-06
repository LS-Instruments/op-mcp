"""An OpenProject version op-mcp can't read is unknown, not supported (#359).

OpenProject sends ``coreVersion`` as "MAJOR.MINOR.PATCH" (its
``OpenProject::VERSION.to_semver``, on 15.5.1, 16.6.10, 17.9.10 and 18.0.1;
on 15 and 16 a distribution may append a suffix such as "RC1"). Anything else
("dev", "18.x", a git hash), from a fork, a proxy or a broken build, is
reported as unknown by test_connection, and every version-gated feature falls
back as for a hidden version (a non-admin key). Network-free.
"""

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp import compat
from openproject_mcp.client import OpenProjectAPIError
from openproject_mcp.services import work_package_refs
from openproject_mcp.tools import connection, sprints

# Values a server could send that name no version op-mcp can read. The git
# hash starts with a letter but holds digits, which the old parser read as
# version 1.2.3; "16.x", "17", "18.x" and "18" have no minor version to gate
# features on (the old parser read "16.x" and "17" as below 17.3, and the gates
# refused from the version instead of asking the spec). A part longer than
# int() reads (4300 digits) made the old parser raise ValueError.
UNREADABLE = [
    "dev",
    "16.x",
    "17",
    "18.x",
    "18",
    "a1b2c3d4e",
    "unknown",
    "١٨.٠.١",
    pytest.param("9" * 5000 + ".0", id="overlong-major"),
    pytest.param("17." + "9" * 5000, id="overlong-minor"),
    pytest.param("17.9." + "9" * 5000, id="overlong-patch"),
]

SPRINTS_SPEC = {"paths": {"/api/v3/sprints": {}}}
NO_SPRINTS_SPEC = {"paths": {"/api/v3/work_packages": {}}}
DISPLAY_ID_SPEC = {
    "paths": {},
    "components": {
        "schemas": {
            "WorkPackageModel": {
                "properties": {"id": {}, "displayId": {}, "subject": {}}
            }
        }
    },
}
NO_DISPLAY_ID_SPEC = {
    "paths": {},
    "components": {
        "schemas": {"WorkPackageModel": {"properties": {"id": {}, "subject": {}}}}
    },
}
DENIED = OpenProjectAPIError(403, "API Error 403: denied")


class _Server:
    """A fake client: the API root reports ``version`` (None: hidden), and the
    spec is ``spec`` (an exception: unreadable)."""

    def __init__(self, version, spec=DENIED, work_package=None):
        self.version, self.spec, self.work_package = version, spec, work_package
        self.calls: list[str] = []

    async def test_connection(self):
        self.calls.append("test_connection")
        root = {"_type": "Root", "instanceName": "Test"}
        if self.version is not None:
            root["coreVersion"] = self.version
        return root

    async def check_permissions(self):
        return {"id": 3, "login": "ada", "admin": True}

    async def get_api_spec(self):
        self.calls.append("get_api_spec")
        if isinstance(self.spec, Exception):
            raise self.spec
        return self.spec

    async def get_sprints(self, **kwargs):
        self.calls.append("get_sprints")
        raise OpenProjectAPIError(404, "API Error 404: not found")

    async def get_work_package(self, ref):
        self.calls.append("get_work_package")
        if isinstance(self.work_package, Exception):
            raise self.work_package
        return {"id": 1234, "displayId": ref}


async def _outcome(coroutine):
    """What a gate did: went ahead (its value) or refused (the message)."""
    try:
        return ("went ahead", await coroutine)
    except compat.FeatureUnavailable as exc:
        return ("refused", str(exc))


# --- parsing -------------------------------------------------------------------


@pytest.mark.parametrize("text", [*UNREADABLE, "", "  ", "v", "17.", ".9.8"])
def test_an_unreadable_value_has_no_version(text):
    assert compat.parse_version(text) is None


@pytest.mark.parametrize(
    "text,expected",
    [
        ("15.5.1", (15, 5, 1)),  # the four recorded coreVersions
        ("16.6.10", (16, 6, 10)),
        ("17.9.10", (17, 9, 10)),
        ("18.0.1", (18, 0, 1)),
        ("18.1.0", (18, 1, 0)),  # OpenProject's dev branch
        ("16.0.0RC1", (16, 0, 0)),  # a distribution's suffix (15, 16)
        ("15.5.1debian-2", (15, 5, 1)),
        ("18.0.1-rc1", (18, 0, 1)),
        ("17.9.8.1a2b3c4d5", (17, 9, 8)),  # OpenProject::VERSION.to_s
        ("v17.9.8", (17, 9, 8)),
        (" 17.9.8 ", (17, 9, 8)),
        ("14.6", (14, 6)),
    ],
)
def test_a_version_is_read_from_its_start(text, expected):
    assert compat.parse_version(text) == expected


def test_a_value_that_is_not_text_has_no_version():
    assert compat.parse_version(18) is None  # type: ignore[arg-type]


# --- test_connection -----------------------------------------------------------


@pytest.mark.parametrize("version", UNREADABLE)
def test_an_unreadable_version_gets_a_warning(version):
    assert compat.support_warning(version) == (
        f"OpenProject's version '{version}' couldn't be read, so whether it is "
        "one of the supported versions (15–18) is unknown; version-specific "
        "checks are skipped."
    )


@pytest.mark.parametrize("version", [None, ""])
def test_a_version_not_reported_gets_no_warning(version):
    assert compat.support_warning(version) is None


async def _test_connection(monkeypatch, client):
    monkeypatch.setattr(connection, "get_client", lambda: client)
    return await connection.test_connection()


async def test_connection_says_the_version_is_unknown(monkeypatch):
    text = await _test_connection(monkeypatch, _Server("dev"))
    assert text == (
        "✅ API connection successful!\n\n"
        "**Instance**: Test\n"
        "**OpenProject version**: dev\n"
        "\n⚠️ OpenProject's version 'dev' couldn't be read, so whether it is one "
        "of the supported versions (15–18) is unknown; version-specific checks "
        "are skipped.\n"
    )


@pytest.mark.parametrize("version", UNREADABLE)
async def test_connection_never_calls_an_unreadable_version_supported(
    monkeypatch, version
):
    client = _Server(version)
    text = await _test_connection(monkeypatch, client)
    assert "**Supported**: yes" not in text
    assert f"**OpenProject version**: {version}\n" in text
    assert "is unknown; version-specific checks are skipped." in text
    assert await compat.server_version(client) == version  # remembered
    assert client.calls == ["test_connection"]


async def test_connection_reads_an_empty_version_as_not_reported(monkeypatch):
    text = await _test_connection(monkeypatch, _Server(""))
    assert "**OpenProject version**: not reported to this API key" in text
    assert "Supported" not in text


# --- the version-gated features fall back as for a hidden version --------------


@pytest.mark.parametrize("version", UNREADABLE)
@pytest.mark.parametrize("spec", [SPRINTS_SPEC, NO_SPRINTS_SPEC, DENIED])
async def test_the_sprints_gate_treats_it_as_hidden(version, spec):
    unreadable = await _outcome(compat.require(_Server(version, spec), "sprints"))
    hidden = await _outcome(compat.require(_Server(None, spec), "sprints"))
    assert unreadable == hidden


@pytest.mark.parametrize("version", UNREADABLE)
async def test_a_sprint_404_is_explained_as_for_a_hidden_version(version):
    message = await compat.explain_unavailable(
        _Server(version), "sprints", OpenProjectAPIError(404, "x")
    )
    assert message == (
        "Sprints and backlogs are not available here: they need OpenProject 17.3 "
        "or later (with the Backlogs module enabled), and this server didn't "
        f"provide them. Its version '{version}' couldn't be read, so it couldn't "
        "be checked first."
    )


async def test_a_sprint_tool_on_an_unreadable_version(monkeypatch):
    client = _Server("18.x")
    monkeypatch.setattr(sprints, "get_client", lambda: client)
    with pytest.raises(ToolError, match=r"^Unavailable: ") as caught:
        await sprints.list_sprints()
    assert "need OpenProject 17.3 or later" in str(caught.value)
    assert "Its version '18.x' couldn't be read" in str(caught.value)
    assert "get_sprints" in client.calls  # not refused from the version


@pytest.mark.parametrize("version", UNREADABLE)
@pytest.mark.parametrize("spec", [DISPLAY_ID_SPEC, NO_DISPLAY_ID_SPEC, DENIED])
async def test_the_project_based_id_gate_treats_it_as_hidden(version, spec):
    unreadable = await _outcome(compat.require_semantic_ids(_Server(version, spec)))
    hidden = await _outcome(compat.require_semantic_ids(_Server(None, spec)))
    assert unreadable == hidden


@pytest.mark.parametrize("version", UNREADABLE)
async def test_a_refused_project_based_id_is_explained_as_for_a_hidden_version(
    version,
):
    rejected = OpenProjectAPIError(400, "Bad request: id is invalid")

    async def explain(core_version):
        server = _Server(core_version, work_package=rejected)
        return await _outcome(work_package_refs.resolve(server, "PROJ-42"))

    assert await explain(version) == await explain(None)
    assert (await explain(version))[0] == "refused"


@pytest.mark.parametrize("version", UNREADABLE)
async def test_the_workspace_scope_ignores_the_version(version):
    """Not a #359 guard: project_scope never reads the version, and this checks
    it stays that way."""
    assert await compat.project_scope(_Server(version)) == "projects"
