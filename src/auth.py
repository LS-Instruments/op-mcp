"""API-key authentication for the network transports (HTTP and SSE).

The stdio transport is a local process and needs no authentication. The HTTP
and SSE transports expose every tool -- acting with the server's OpenProject
API key -- to anyone who can reach the port, so they require a client key:

    MCP_API_KEYS=key1:Alice,key2:Bob

Clients send one of the keys as ``Authorization: Bearer <key>`` or as an
``X-API-Key: <key>`` header. Requests without a valid key get HTTP 401.

Without MCP_API_KEYS the network transports refuse to start, unless
MCP_ALLOW_UNAUTHENTICATED=1 is set explicitly (local testing, or a hosting
platform that already authenticates users in front of the server).
"""

import hmac
import logging
import os
from typing import Dict, List, Optional

from starlette.middleware import Middleware
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

logger = logging.getLogger(__name__)

API_KEYS_ENV = "MCP_API_KEYS"
ALLOW_UNAUTHENTICATED_ENV = "MCP_ALLOW_UNAUTHENTICATED"


class APIKeyAuth:
    """Validates client API keys against a fixed set."""

    def __init__(self, valid_keys: Optional[Dict[str, str]] = None):
        """
        Args:
            valid_keys: Dict mapping API keys to user names, e.g.
                {"user1-key": "User 1"}. If None, loaded from MCP_API_KEYS.
        """
        self.valid_keys = load_api_keys_from_env() if valid_keys is None else valid_keys

    def validate(self, api_key: Optional[str]) -> Optional[str]:
        """Return the user name for a valid key, else None (constant-time compare)."""
        if not api_key:
            return None
        candidate = api_key.encode()
        match = None
        for key, name in self.valid_keys.items():
            if hmac.compare_digest(candidate, key.encode()):
                match = name
        return match


def load_api_keys_from_env() -> Dict[str, str]:
    """Load API keys from MCP_API_KEYS (format: key1:User1,key2:User2)."""
    valid_keys: Dict[str, str] = {}
    for pair in os.getenv(API_KEYS_ENV, "").split(","):
        if ":" not in pair:
            continue
        key, name = pair.split(":", 1)
        if key.strip():
            valid_keys[key.strip()] = name.strip()
    return valid_keys


def extract_bearer_token(auth_header: Optional[str]) -> Optional[str]:
    """Extract the token from an ``Authorization: Bearer <token>`` header."""
    if not auth_header:
        return None
    scheme, _, token = auth_header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


class APIKeyMiddleware:
    """ASGI middleware rejecting HTTP requests without a valid client API key.

    On success the user name is stored in ``scope["state"]["mcp_user"]``.
    """

    def __init__(self, app: ASGIApp, auth: APIKeyAuth) -> None:
        self.app = app
        self.auth = auth

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return

        headers = {
            k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in scope.get("headers", [])
        }
        token = extract_bearer_token(headers.get("authorization")) or headers.get(
            "x-api-key"
        )
        user = self.auth.validate(token)

        if user is None:
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
                return
            response = JSONResponse(
                {
                    "error": "unauthorized",
                    "message": "Send a valid API key as 'Authorization: Bearer <key>' "
                    "or 'X-API-Key: <key>'.",
                },
                status_code=401,
                headers={"WWW-Authenticate": 'Bearer realm="openproject-mcp"'},
            )
            await response(scope, receive, send)
            return

        scope.setdefault("state", {})["mcp_user"] = user
        await self.app(scope, receive, send)


def network_transport_middleware() -> List[Middleware]:
    """Middleware for the HTTP/SSE transports; refuses to run unauthenticated by accident.

    Returns:
        The authentication middleware, or an empty list when unauthenticated
        access was explicitly allowed.

    Raises:
        SystemExit: when no keys are configured and unauthenticated access
            was not explicitly allowed.
    """
    keys = load_api_keys_from_env()
    if keys:
        logger.info("API key authentication enabled (%d key(s))", len(keys))
        return [Middleware(APIKeyMiddleware, auth=APIKeyAuth(keys))]

    if os.getenv(ALLOW_UNAUTHENTICATED_ENV) == "1":
        logger.warning(
            "%s=1: the server accepts requests WITHOUT authentication. Anyone who can "
            "reach it can use your OpenProject API key.",
            ALLOW_UNAUTHENTICATED_ENV,
        )
        return []

    raise SystemExit(
        f"Refusing to start without authentication: set {API_KEYS_ENV}=key1:Name1,key2:Name2 "
        f"(clients send 'Authorization: Bearer <key>'), or set {ALLOW_UNAUTHENTICATED_ENV}=1 "
        "to run unauthenticated on purpose."
    )
