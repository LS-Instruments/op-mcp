"""What a rejected API key or token is told (#285). Network-free.

The responses are the shapes OpenProject 17.9.8 sent (recorded live) and that
OpenProject 15.5.1, 16.6.10 and 18.0.1 send by their source
(``lib/api/root.rb``, ``User.find_by_api_key``, ``Token::Expirable``). With
op-mcp's Basic ``apikey:`` login every rejected key gets the same 401, so the
hint lists the causes, expiry included (API tokens can expire from 18.0). A 403
for a token without the scope the API needs (OAuth/OIDC ``insufficient_scope``)
is told apart from a missing permission. The category stays "Access denied".
"""

import json
from pathlib import Path

import pytest
from aioresponses import aioresponses
from fastmcp.exceptions import ToolError

from openproject_mcp.api.errors import AuthError
from openproject_mcp.api.transport import (
    AUTHENTICATION_FAILED_HINT,
    MISSING_PERMISSION_HINT,
)
from openproject_mcp.client import OpenProjectClient

BASE = "https://op.test"
API = f"{BASE}/api/v3"
RESOURCE_METADATA = f"{BASE}/.well-known/oauth-protected-resource"


def _error(identifier: str, message: str) -> str:
    return json.dumps(
        {
            "_type": "Error",
            "errorIdentifier": f"urn:openproject-org:api:v3:errors:{identifier}",
            "message": message,
        }
    )


WRONG_CREDENTIALS = _error(
    "Unauthenticated", "You did not provide the correct credentials."
)
NOT_AUTHORIZED = _error(
    "MissingPermission", "You are not authorized to access this resource."
)

# A wrong, revoked or deleted key, an expired one (18.x), a locked user's key,
# API tokens disabled: all the same answer to a Basic login.
REJECTED_KEY = {"WWW-Authenticate": 'Basic realm="OpenProject API"'}
# An OAuth token without the api_v3 scope (17.9.8, recorded).
INSUFFICIENT_SCOPE = {
    "WWW-Authenticate": (
        f'Bearer realm="OpenProject API", resource_metadata="{RESOURCE_METADATA}", '
        'scope="api_v3", error="insufficient_scope"'
    )
}
# The same from an OIDC JWT, which also says why (by source, all four majors).
INSUFFICIENT_SCOPE_OIDC = {
    "WWW-Authenticate": (
        'Bearer realm="OpenProject API", scope="api_v3", error="insufficient_scope", '
        'error_description="Requires scope api_v3 to access this resource."'
    )
}
# A Bearer login whose user is locked (17.9.8, recorded).
LOCKED_BEARER = {
    "WWW-Authenticate": (
        f'Bearer realm="OpenProject API", resource_metadata="{RESOURCE_METADATA}", '
        'scope="api_v3", error="invalid_token", '
        'error_description="The user account is locked"'
    )
}


@pytest.fixture
async def client():
    async with OpenProjectClient(BASE, "secret-key") as c:
        yield c


@pytest.fixture
def http():
    with aioresponses() as mocked:
        yield mocked


async def _rejection(client, http, status, body, headers=None) -> AuthError:
    http.get(f"{API}/users/me", status=status, body=body, headers=headers)
    with pytest.raises(AuthError) as caught:
        await client._request("GET", "/users/me")
    return caught.value


async def test_a_rejected_key_names_expiry_and_where_to_make_a_new_one(client, http):
    error = await _rejection(client, http, 401, WRONG_CREDENTIALS, REJECTED_KEY)
    assert str(error) == (
        "API Error 401: You did not provide the correct credentials. "
        f"[Unauthenticated]\n\n{AUTHENTICATION_FAILED_HINT}"
    )
    hint = AUTHENTICATION_FAILED_HINT
    assert hint.startswith("Authentication failed")
    for cause in ("wrong", "revoked", "expired", "OpenProject 18", "locked"):
        assert cause in hint
    assert "My account > Access tokens" in hint
    assert "secret-key" not in str(error)


def test_the_hint_names_both_places_the_key_is_set():
    """One hint in every mode (ADR 0007, Q11): op-mcp can't tell whether it
    runs as the Claude Desktop extension, so the hint names the setting and
    the extension's field, by the title its settings show."""
    hint = AUTHENTICATION_FAILED_HINT
    assert "OPENPROJECT_API_KEY" in hint
    assert "Claude Desktop" in hint
    manifest = Path(__file__).resolve().parent.parent / "bundle" / "manifest.json"
    fields = json.loads(manifest.read_text(encoding="utf-8"))["user_config"]
    assert f'"{fields["openproject_api_key"]["title"]}"' in hint


@pytest.mark.parametrize(
    "body",
    [
        _error(
            "Unauthenticated", "You need to be authenticated to access this resource."
        ),
        "<html>401 Authorization Required</html>",  # a proxy in front
        "",
    ],
)
async def test_any_other_401_gets_the_same_hint(client, http, body):
    error = await _rejection(client, http, 401, body)
    assert str(error).endswith(f"\n\n{AUTHENTICATION_FAILED_HINT}")


async def test_openprojects_own_reason_replaces_the_list_of_causes(client, http):
    error = await _rejection(client, http, 401, WRONG_CREDENTIALS, LOCKED_BEARER)
    assert str(error).endswith(
        "\n\nAuthentication failed. OpenProject's reason: The user account is locked"
    )
    assert "expired" not in str(error)


async def test_a_missing_permission_keeps_its_hint(client, http):
    error = await _rejection(client, http, 403, NOT_AUTHORIZED)
    assert str(error) == (
        "API Error 403: You are not authorized to access this resource. "
        f"[MissingPermission]\n\n{MISSING_PERMISSION_HINT}"
    )
    assert error.has("MissingPermission")


async def test_a_scope_error_names_the_scope_not_the_permissions(client, http):
    error = await _rejection(client, http, 403, WRONG_CREDENTIALS, INSUFFICIENT_SCOPE)
    assert str(error) == (
        "API Error 403: You did not provide the correct credentials. "
        "[Unauthenticated]\n\n"
        'Access denied: the token lacks the scope "api_v3" that OpenProject '
        "requires for this request. This is a token scope error, not a missing "
        "permission of the user."
    )
    assert MISSING_PERMISSION_HINT not in str(error)


async def test_a_scope_error_quotes_openprojects_description(client, http):
    error = await _rejection(
        client, http, 403, WRONG_CREDENTIALS, INSUFFICIENT_SCOPE_OIDC
    )
    assert 'lacks the scope "api_v3"' in str(error)
    assert str(error).endswith(
        "OpenProject's reason: Requires scope api_v3 to access this resource."
    )


async def test_a_scope_error_is_known_by_its_identifier_without_the_header(
    client, http
):
    """OpenProject answers 403 Unauthenticated only for insufficient_scope
    (lib/api/root.rb), so a proxy that drops WWW-Authenticate changes nothing
    but the scope's name."""
    error = await _rejection(client, http, 403, WRONG_CREDENTIALS)
    assert str(error).endswith(
        "Access denied: the token lacks a scope that OpenProject requires for "
        "this request. This is a token scope error, not a missing permission "
        "of the user."
    )


async def test_attachment_downloads_read_the_header_too(client, http):
    http.get(
        f"{API}/attachments/9",
        payload={"fileName": "a.txt", "contentType": "text/plain"},
    )
    http.get(
        f"{API}/attachments/9/content",
        status=403,
        body=WRONG_CREDENTIALS,
        headers=INSUFFICIENT_SCOPE,
    )
    with pytest.raises(AuthError, match='lacks the scope "api_v3"'):
        await client.download_attachment(9)


@pytest.mark.parametrize(
    "status,body,headers,hint",
    [
        (401, WRONG_CREDENTIALS, REJECTED_KEY, AUTHENTICATION_FAILED_HINT),
        (403, NOT_AUTHORIZED, None, MISSING_PERMISSION_HINT),
        (403, WRONG_CREDENTIALS, INSUFFICIENT_SCOPE, "token scope error"),
    ],
)
async def test_the_category_stays_access_denied(
    client, http, tool_text, status, body, headers, hint
):
    http.get(f"{API}", status=status, body=body, headers=headers)
    with pytest.raises(ToolError) as caught:
        await tool_text("test_connection", client)
    text = str(caught.value)
    assert text.startswith("Access denied: "), text
    assert hint in text
