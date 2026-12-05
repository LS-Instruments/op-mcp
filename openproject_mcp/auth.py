"""API-key authentication for the network transports (HTTP and SSE).

The stdio transport is a local process and needs no authentication. The HTTP
and SSE transports expose every tool -- acting with the server's OpenProject
API key -- to anyone who can reach the port, so they require a client key:

    MCP_API_KEYS=key1:Alice,key2:Bob

Clients send one of the keys as ``Authorization: Bearer <key>`` or as an
``X-API-Key: <key>`` header. Requests without a valid key get HTTP 401.

The check is part of the server object (``FastMCP(auth=server_auth())``), so
it applies however the server is run over HTTP/SSE: ``op-mcp``, ``fastmcp
run``, FastMCP Cloud, or code that serves ``mcp.http_app()`` (#133). Only the
MCP endpoints are protected; ``GET /health`` (health.py), the liveness probe,
is open and reveals nothing but "up".

Which authentication applies, in this order:

1. MCP_API_KEYS set: the client keys.
2. Otherwise MCP_ALLOW_UNAUTHENTICATED=1: none (local testing, or a platform
   that authenticates users in front of the server and forwards only them).
3. Otherwise: every HTTP/SSE request is rejected, and a warning says why when
   an HTTP/SSE app is built. ``op-mcp`` refuses to start in this case.

FastMCP's own FASTMCP_SERVER_AUTH is no longer read (fastmcp 4 dropped it; op-mcp
2.0 removes it, #281). So that it can't open a server that relied on it, it
counts as "nothing configured" even with MCP_ALLOW_UNAUTHENTICATED=1, and a
warning names it.
"""

import hmac
import logging
import os

from fastmcp.server.auth import AccessToken, AuthProvider, TokenVerifier
from mcp.server.auth.middleware.auth_context import AuthContextMiddleware
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from starlette.authentication import (
    AuthCredentials,
    AuthenticationBackend,
    BaseUser,
)
from starlette.middleware import Middleware
from starlette.middleware.authentication import AuthenticationMiddleware
from starlette.requests import HTTPConnection
from starlette.types import ASGIApp, Receive, Scope, Send

logger = logging.getLogger(__name__)

API_KEYS_ENV = "MCP_API_KEYS"
ALLOW_UNAUTHENTICATED_ENV = "MCP_ALLOW_UNAUTHENTICATED"
# Read by fastmcp 2 and 3, not by fastmcp 4; refused here so it fails closed.
REMOVED_FASTMCP_AUTH_ENV = "FASTMCP_SERVER_AUTH"


class APIKeyAuth:
    """Validates client API keys against a fixed set."""

    def __init__(self, valid_keys: dict[str, str] | None = None):
        """
        Args:
            valid_keys: Dict mapping API keys to user names, e.g.
                {"user1-key": "User 1"}. If None, loaded from MCP_API_KEYS.
        """
        self.valid_keys = load_api_keys_from_env() if valid_keys is None else valid_keys

    def validate(self, api_key: str | None) -> str | None:
        """Return the user name for a valid key, else None (constant-time compare)."""
        if not api_key:
            return None
        candidate = api_key.encode()
        match = None
        for key, name in self.valid_keys.items():
            if hmac.compare_digest(candidate, key.encode()):
                match = name
        return match


def load_api_keys_from_env() -> dict[str, str]:
    """Load API keys from MCP_API_KEYS (format: key1:User1,key2:User2)."""
    valid_keys: dict[str, str] = {}
    for pair in os.getenv(API_KEYS_ENV, "").split(","):
        if ":" not in pair:
            continue
        key, name = pair.split(":", 1)
        if key.strip():
            valid_keys[key.strip()] = name.strip()
    return valid_keys


def extract_bearer_token(auth_header: str | None) -> str | None:
    """Extract the token from an ``Authorization: Bearer <token>`` header."""
    if not auth_header:
        return None
    scheme, _, token = auth_header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


class _KeyBackend(AuthenticationBackend):
    """Reads the client key from ``X-API-Key`` or ``Authorization: Bearer``.

    Either one may carry it: a proxy or platform in front may put its own
    token in ``Authorization``, with the client key in ``X-API-Key``.
    """

    def __init__(self, verifier: APIKeyVerifier) -> None:
        self.verifier = verifier

    async def authenticate(
        self, conn: HTTPConnection
    ) -> tuple[AuthCredentials, BaseUser] | None:
        candidates = (
            conn.headers.get("x-api-key"),
            extract_bearer_token(conn.headers.get("authorization")),
        )
        for key in candidates:
            if not key:
                continue
            token = await self.verifier.verify_token(key)
            if token is not None:
                return AuthCredentials(token.scopes), AuthenticatedUser(token)
        return None


def _has_bearer(headers: list[tuple[bytes, bytes]]) -> bool:
    return any(
        name.lower() == b"authorization" and value[:7].lower() == b"bearer "
        for name, value in headers
    )


class _APIKeyAsBearer:
    """Presents an ``X-API-Key`` as a bearer token when there is none.

    fastmcp 4 answers 401 before any authentication runs when a request has no
    ``Authorization: Bearer`` header (its RequireAuthMiddleware). A client that
    sends only ``X-API-Key`` would never reach the key check, so the key is
    added as a bearer token too, and _KeyBackend decides as before.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            headers = list(scope.get("headers", []))
            key = next((v for n, v in headers if n.lower() == b"x-api-key"), None)
            if key and not _has_bearer(headers):
                headers.append((b"authorization", b"Bearer " + key))
                scope = {**scope, "headers": headers}
        await self.app(scope, receive, send)


class APIKeyVerifier(TokenVerifier):
    """FastMCP auth provider checking the client keys from MCP_API_KEYS.

    The user name for the key is the token's ``client_id``. With no keys it
    rejects every request.
    """

    def __init__(self, keys: dict[str, str]) -> None:
        super().__init__()
        self.keys = APIKeyAuth(keys)

    async def verify_token(self, token: str) -> AccessToken | None:
        user = self.keys.validate(token)
        if user is None:
            return None
        return AccessToken(token=token, client_id=user, scopes=[])

    def get_middleware(self) -> list[Middleware]:
        # As TokenVerifier's, with a backend that also accepts X-API-Key.
        return [
            Middleware(_APIKeyAsBearer),
            Middleware(AuthenticationMiddleware, backend=_KeyBackend(self)),
            Middleware(AuthContextMiddleware),
        ]


class _RejectEverything(APIKeyVerifier):
    """No keys and nothing else configured: every request is rejected."""

    def __init__(self) -> None:
        super().__init__({})

    def get_middleware(self) -> list[Middleware]:
        # Called when an HTTP/SSE app is built, not for stdio.
        logger.warning(
            "No %s: the HTTP/SSE server rejects every request. Set "
            "%s=key1:Name1,..., or %s=1 to serve without authentication.%s",
            API_KEYS_ENV,
            API_KEYS_ENV,
            ALLOW_UNAUTHENTICATED_ENV,
            _removed_auth_note(),
        )
        return super().get_middleware()


def _removed_auth_note() -> str:
    """A sentence for the operator when FASTMCP_SERVER_AUTH is still set."""
    if not os.getenv(REMOVED_FASTMCP_AUTH_ENV):
        return ""
    return (
        f" {REMOVED_FASTMCP_AUTH_ENV} is set, but op-mcp 2.0 no longer supports it:"
        f" use {API_KEYS_ENV}."
    )


def server_auth() -> AuthProvider | None:
    """The auth provider for the server object, from the environment (see the
    module docstring for the order). Never None by accident: a server run by
    something other than op-mcp is not open unless that was asked for."""
    keys = load_api_keys_from_env()
    if keys:
        if os.getenv(REMOVED_FASTMCP_AUTH_ENV):
            logger.warning(
                "%s is set but not used: op-mcp 2.0 no longer supports it.",
                REMOVED_FASTMCP_AUTH_ENV,
            )
        return APIKeyVerifier(keys)
    if os.getenv(ALLOW_UNAUTHENTICATED_ENV) == "1" and not os.getenv(
        REMOVED_FASTMCP_AUTH_ENV
    ):
        return None
    return _RejectEverything()


def require_network_auth() -> str | None:
    """For op-mcp's network transports: which authentication applies, as a
    label for the startup line ("API keys"), or None
    when unauthenticated access was explicitly allowed (logs a warning).

    Raises:
        SystemExit: when nothing is configured and unauthenticated access
            was not explicitly allowed: the server would reject every request.
            Also when FASTMCP_SERVER_AUTH, which op-mcp no longer supports, is set
            without client keys.
    """
    keys = load_api_keys_from_env()
    if keys:
        logger.info("API key authentication enabled (%d key(s))", len(keys))
        return "API keys"
    if os.getenv(REMOVED_FASTMCP_AUTH_ENV):
        raise SystemExit(
            f"Refusing to start: {REMOVED_FASTMCP_AUTH_ENV} is set, but op-mcp 2.0 no "
            f"longer supports it. Set {API_KEYS_ENV}=key1:Name1,key2:Name2 instead "
            f"(clients send 'Authorization: Bearer <key>'), and unset "
            f"{REMOVED_FASTMCP_AUTH_ENV}."
        )
    if os.getenv(ALLOW_UNAUTHENTICATED_ENV) == "1":
        logger.warning(
            "%s=1: the server accepts requests WITHOUT authentication. Anyone who can "
            "reach it can use your OpenProject API key.",
            ALLOW_UNAUTHENTICATED_ENV,
        )
        return None

    raise SystemExit(
        f"Refusing to start without authentication: set {API_KEYS_ENV}=key1:Name1,key2:Name2 "
        f"(clients send 'Authorization: Bearer <key>'), or set {ALLOW_UNAUTHENTICATED_ENV}=1 "
        "to run unauthenticated on purpose."
    )
