"""Internal comments where OpenProject can't store them (#349). Network-free.

OpenProject 15.x and 16.0.x ignore ``internal`` on POST
/work_packages/{id}/activities and store the comment for everyone to see
(activities_by_work_package_api.rb reads it from v16.1.0 on; recorded on
15.5.1: 201 without ``internal``). add_work_package_comment(internal=True)
refuses there before posting, with "Unavailable": from the version (admin
keys) or from the API spec, whose request model ActivityCommentWriteModel
lists ``internal`` from 16.1.0 on (any key; 16.0.1's ActivityModel already
lists it, but its POST ignores it). When neither can be read, it posts and
reports what OpenProject stored, never the argument. From 16.1 on OpenProject
refuses what it can't store itself (422, recorded on 16.6.10, 17.9.10 and
18.0.1 without an Enterprise token).

The tool is called over MCP (the ``tool_text`` fixture), and its requests go
through the real client over a faked aiohttp, answered with the responses
recorded from each supported major (tests/contract/fixtures/<major>/).
"""

import copy
import json
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest
from aioresponses import aioresponses
from fastmcp.exceptions import ToolError

from openproject_mcp import compat
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.utils import compat_docs

BASE = "https://op.test"
API = f"{BASE}/api/v3"
WP = 37
POST_URL = f"{API}/work_packages/{WP}/activities"
CONTRACT = Path(__file__).resolve().parent / "contract" / "fixtures"

# A subset of ActivityModel's properties (with the anchor ``comment``) as
# activity_model.yml declares them: 15.5.1 and 16.0.0 without ``internal``,
# 16.0.1 on with it.
ACTIVITY_PROPERTIES = ["id", "version", "comment", "details", "createdAt"]
ACTIVITY_PROPERTIES_INTERNAL = [*ACTIVITY_PROPERTIES, "internal"]

# The two models as each release's source declares them (activity_model.yml,
# activity_comment_write_model.yml): (ActivityModel's properties,
# ActivityCommentWriteModel's, or None where there is no write model).
SHAPES: dict[str, tuple[list[str], list[str] | None]] = {
    "15.5.1": (ACTIVITY_PROPERTIES, None),
    "16.0.0": (ACTIVITY_PROPERTIES, ["comment"]),
    "16.0.1": (ACTIVITY_PROPERTIES_INTERNAL, ["comment"]),
    "16.1.0": (ACTIVITY_PROPERTIES_INTERNAL, ["comment", "internal"]),
}


def _recorded(major: int, name: str) -> dict:
    return json.loads(
        (CONTRACT / str(major) / f"{name}.json").read_text(encoding="utf-8")
    )


def _spec(major: int, shape: str) -> dict:
    """The spec recorded from ``major`` (its paths), with the activity models
    as release ``shape``'s source declares them."""
    paths = _recorded(major, "api_spec_paths")["body"]["paths"]
    activity, written = SHAPES[shape]
    schemas: dict = {"ActivityModel": {"properties": {p: {} for p in activity}}}
    if written is not None:
        schemas["ActivityCommentWriteModel"] = {"properties": {p: {} for p in written}}
    return {"paths": {path: {} for path in paths}, "components": {"schemas": schemas}}


def _root(major: int, version: str | None = None) -> dict:
    """The API root as an admin key reads it (with ``coreVersion``), or with
    ``version`` in place of the recorded one."""
    root = copy.deepcopy(_recorded(major, "root")["body"])
    if version is not None:
        root["coreVersion"] = version
    return root


def _member_root(major: int) -> dict:
    """The API root as a non-admin key reads it: no ``coreVersion``."""
    root = _recorded(major, "root_member")["body"]
    assert "coreVersion" not in root
    return root


def _stored_internal(major: int) -> dict:
    """The comment as 16.1+ answer when they store it as internal: the
    recorded answer to a public comment, with ``internal: true``."""
    body = copy.deepcopy(_recorded(major, "activity_comment_created")["body"])
    assert body["internal"] is False
    body["internal"] = True
    return body


@pytest.fixture
def http():
    with aioresponses() as mocked:
        yield mocked


@pytest.fixture
async def client():
    async with OpenProjectClient(f"{BASE}/", "secret-key") as c:
        yield c


def _requests(http) -> list[tuple[str, str]]:
    return [
        (method, str(url).split("?", 1)[0])
        for (method, url), calls in http.requests.items()
        for _ in calls
    ]


def _posted(http) -> list[dict]:
    return [
        call.kwargs["json"]
        for (method, url), calls in http.requests.items()
        if method == "POST" and str(url) == POST_URL
        for call in calls
    ]


def _poster(http, major: int, body: dict) -> str:
    """Answer the lookup of the poster's name that the tool makes after
    posting (#355), with the API user recorded from ``major`` (the admin, #249): its URL."""
    url = f"{BASE}{body['_links']['user']['href']}"
    http.get(url, payload=_recorded(major, "users_me")["body"])
    return url


@pytest.fixture
def post_comment(client, tool_text) -> Callable[..., Awaitable[str]]:
    """Call add_work_package_comment over MCP with the real client: its text,
    or a ToolError for an error result."""

    async def post(internal: bool = True) -> str:
        return await tool_text(
            "add_work_package_comment",
            client,
            work_package_id=WP,
            comment="Contract internal comment",
            internal=internal,
        )

    return post


# --- refused before posting -------------------------------------------------------


@pytest.mark.parametrize("major, version", [(15, None), (16, "16.0.0"), (16, "16.0.1")])
async def test_refused_from_the_version(post_comment, http, major, version):
    """An admin key reads the version: 15.x and 16.0.x are refused before
    anything is posted, without reading the spec."""
    root = _root(major, version)
    http.get(API, payload=root)
    with pytest.raises(ToolError) as caught:
        await post_comment()
    message = str(caught.value)
    assert message.startswith("Unavailable: Failed to add comment: ")
    assert (
        f"need OpenProject 16.1 or later; this server runs {root['coreVersion']}"
    ) in message
    assert "Nothing was posted" in message
    assert _posted(http) == []
    assert _requests(http) == [("GET", API)]


@pytest.mark.parametrize(
    "major, shape", [(15, "15.5.1"), (16, "16.0.0"), (16, "16.0.1")]
)
async def test_refused_from_the_spec(post_comment, http, major, shape):
    """A non-admin key doesn't see the version; the spec of 15.x and 16.0.x
    has no ``internal`` in the request model, even where 16.0.1's
    ActivityModel lists it (its POST ignores it)."""
    http.get(API, payload=_member_root(major))
    http.get(f"{API}/spec.json", payload=_spec(major, shape))
    with pytest.raises(ToolError) as caught:
        await post_comment()
    message = str(caught.value)
    assert message.startswith("Unavailable: Failed to add comment: ")
    assert "its API doesn't offer them (they need OpenProject 16.1 or later)" in (
        message
    )
    assert _posted(http) == []


# --- posted where it can be stored ----------------------------------------------


@pytest.mark.parametrize("major", [16, 17, 18])
async def test_posted_on_16_1_and_later(post_comment, http, major):
    http.get(API, payload=_root(major))
    http.get(f"{API}/spec.json", payload=_spec(major, "16.1.0"))
    stored = _stored_internal(major)
    http.post(POST_URL, payload=stored, status=201)
    poster = _poster(http, major, stored)
    text = await post_comment()
    # The checks, the post, then the poster's name (#355): nothing else.
    assert _requests(http) == [
        ("GET", API),
        ("GET", f"{API}/spec.json"),
        ("POST", POST_URL),
        ("GET", poster),
    ]
    assert _posted(http) == [
        {
            "comment": {"format": "markdown", "raw": "Contract internal comment"},
            "internal": True,
        }
    ]
    assert "**Internal**: Yes\n" in text
    assert "**Posted by**: OpenProject Admin (ID: " in text
    assert "posted publicly" not in text


@pytest.mark.parametrize("version", ["16.1.0", "16.1.1"])
async def test_posted_from_16_1_0(post_comment, http, version):
    """An admin key on the first releases that store ``internal``."""
    http.get(API, payload=_root(16, version))
    http.get(f"{API}/spec.json", payload=_spec(16, "16.1.0"))
    stored = _stored_internal(16)
    http.post(POST_URL, payload=stored, status=201)
    _poster(http, 16, stored)
    text = await post_comment()
    assert "**Internal**: Yes\n" in text
    assert "**Posted by**: OpenProject Admin (ID: " in text
    assert len(_posted(http)) == 1


@pytest.mark.parametrize("major", [16, 17, 18])
async def test_posted_when_the_spec_lists_it(post_comment, http, major):
    """A non-admin key on 16.1+: the spec says the server stores it."""
    http.get(API, payload=_member_root(major))
    http.get(f"{API}/spec.json", payload=_spec(major, "16.1.0"))
    stored = _stored_internal(major)
    http.post(POST_URL, payload=stored, status=201)
    _poster(http, major, stored)
    text = await post_comment()
    assert "**Internal**: Yes\n" in text
    assert "**Posted by**: OpenProject Admin (ID: " in text
    assert len(_posted(http)) == 1


@pytest.mark.parametrize("major", [16, 17, 18])
async def test_openproject_refuses_what_it_cannot_store(post_comment, http, major):
    """16.1+ without an Enterprise token (and, on 17 and 18, with internal
    comments off in the project) answer 422: "Invalid input", as any request
    OpenProject refuses as invalid (docs/versioning.md)."""
    recorded = _recorded(major, "activity_comment_internal")
    assert recorded["status"] == 422
    http.get(API, payload=_root(major))
    http.get(f"{API}/spec.json", payload=_spec(major, "16.1.0"))
    http.post(POST_URL, payload=recorded["body"], status=422)
    with pytest.raises(ToolError) as caught:
        await post_comment()
    message = str(caught.value)
    assert message.startswith("Invalid input: Failed to add comment: ")
    assert "Professional enterprise plan" in message


# --- the backstop: neither the version nor the spec can be read ---------------


@pytest.mark.parametrize("spec_status", [403, 500])
async def test_a_comment_stored_publicly_is_reported_as_public(
    post_comment, http, spec_status
):
    """15.5.1 answers 201 without ``internal``: the answer says the comment
    was posted publicly and "Internal: No", never "Yes" from the argument."""
    recorded = _recorded(15, "activity_comment_internal")
    assert recorded["status"] == 201 and "internal" not in recorded["body"]
    http.get(API, payload=_member_root(15))
    http.get(f"{API}/spec.json", status=spec_status, payload={"message": "no"})
    http.post(POST_URL, payload=recorded["body"], status=201)
    _poster(http, 15, recorded["body"])
    text = await post_comment()
    assert len(_posted(http)) == 1
    assert "**Internal**: No\n" in text
    assert "**Posted by**: OpenProject Admin (ID: " in text
    assert "**Internal**: Yes" not in text
    assert "⚠️ The comment was posted publicly" in text


async def test_unknown_version_and_spec_post_and_report_what_was_stored(
    post_comment, http
):
    http.get(API, payload=_member_root(17))
    http.get(f"{API}/spec.json", status=403, payload={"message": "no"})
    stored = _stored_internal(17)
    http.post(POST_URL, payload=stored, status=201)
    _poster(http, 17, stored)
    text = await post_comment()
    assert "**Internal**: Yes\n" in text
    assert "**Posted by**: OpenProject Admin (ID: " in text
    assert "posted publicly" not in text


# --- internal=False is unchanged -------------------------------------------------


@pytest.mark.parametrize("major", [15, 16, 17, 18])
async def test_a_public_comment_needs_no_check(post_comment, http, major):
    recorded = _recorded(major, "activity_comment_created")
    http.post(POST_URL, payload=recorded["body"], status=201)
    poster = _poster(http, major, recorded["body"])
    text = await post_comment(internal=False)
    # No version or spec check: the post, then the poster's name (#355).
    assert _requests(http) == [("POST", POST_URL), ("GET", poster)]
    assert _posted(http) == [
        {"comment": {"format": "markdown", "raw": "Contract internal comment"}}
    ]
    assert "**Internal**: No\n" in text
    assert "**Posted by**: OpenProject Admin (ID: " in text
    assert "posted publicly" not in text


# --- the capability signal in the API spec -------------------------------------


@pytest.mark.parametrize(
    "spec, expected",
    [
        (_spec(15, "15.5.1"), False),
        (_spec(16, "16.0.0"), False),
        (_spec(16, "16.0.1"), False),
        (_spec(16, "16.1.0"), True),
        # The write model decides, whatever ActivityModel lists.
        (
            {
                "components": {
                    "schemas": {
                        "ActivityCommentWriteModel": {
                            "properties": {"comment": {}, "internal": {}}
                        }
                    }
                }
            },
            True,
        ),
        # No write model: only an ActivityModel without ``internal`` (15.x)
        # says no; one with it can't tell.
        (
            {
                "components": {
                    "schemas": {
                        "ActivityModel": {"properties": {"comment": {}, "internal": {}}}
                    }
                }
            },
            None,
        ),
        (
            {
                "components": {
                    "schemas": {
                        "ActivityCommentWriteModel": {"properties": {}},
                        "ActivityModel": {"properties": {"comment": {}}},
                    }
                }
            },
            False,
        ),
        (
            {
                "components": {
                    "schemas": {
                        "ActivityModel": {
                            "allOf": [{"$ref": "x"}, {"properties": {"comment": {}}}]
                        }
                    }
                }
            },
            False,
        ),
        ({"paths": {}}, None),
        ({"components": {"schemas": {"ActivityModel": {"properties": {}}}}}, None),
        ({"components": {"schemas": {"ActivityModel": "?"}}}, None),
        ([], None),
    ],
)
def test_internal_in_the_spec(spec, expected):
    assert compat._lists_activity_internal(spec) is expected


async def test_the_spec_is_read_once_for_every_fact(client, http):
    spec = _spec(17, "16.1.0")
    spec["components"]["schemas"]["WorkPackageModel"] = {
        "properties": {"subject": {}, "displayId": {}}
    }
    http.get(f"{API}/spec.json", payload=spec)
    assert await compat.lists_activity_internal(client) is True
    assert await compat.lists_display_id(client) is True
    assert await compat.has_endpoint(client, "/api/v3/work_packages/{id}") is True
    assert await compat.lists_activity_internal(client) is True
    assert _requests(http) == [("GET", f"{API}/spec.json")]


async def test_a_denied_spec_is_unknown_and_remembered(client, http):
    http.get(f"{API}/spec.json", status=403, payload={"message": "no"})
    assert await compat.lists_activity_internal(client) is None
    assert await compat.lists_activity_internal(client) is None
    assert _requests(http) == [("GET", f"{API}/spec.json")]


def test_the_compatibility_page_says_where_internal_comments_fail():
    note = compat_docs.NOTES["add_work_package_comment"]
    assert "`internal=true` needs OpenProject 16.1+" in note
    # Where the version and spec can't be read, it says what happens instead.
    assert "the answer warns that it is public" in note
    assert "the permission to add internal comments" in note
