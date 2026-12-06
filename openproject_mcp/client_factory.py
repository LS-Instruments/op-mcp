"""Where the tools' OpenProject clients come from (#282).

A ``ClientFactory`` holds one ``OpenProjectClient`` per ``Credentials`` (the
OpenProject URL, API key and proxy). Each client has its own HTTP session and
its own compat cache (compat.py keeps it on the client), so what one key may
see is never answered from what another key saw.

Today a server has one credential, its own (``OPENPROJECT_URL``,
``OPENPROJECT_API_KEY``, ``OPENPROJECT_PROXY``), and so one client: the
factory is the seam that per-user access (ADR 0001, decision 1) would use
without a change to the tools. ``deps.request_credentials`` decides whose
credentials serve a request.

The factory is confined to its event loop, like the aiohttp sessions of its
clients: ``get`` has no ``await``, so two concurrent first calls for the same
credentials get one client.
"""

import secrets
from collections.abc import Callable
from dataclasses import dataclass
from typing import Self
from urllib.parse import urlsplit, urlunsplit

from pydantic import SecretStr

from openproject_mcp.client import OpenProjectClient

_HIDDEN = "SecretStr('**********')"


def _redacted(url: str | None) -> str | None:
    """``url`` without its userinfo: ``http://u:pw@proxy:3128`` ->
    ``http://proxy:3128``."""
    if not url:
        return url
    parts = urlsplit(url)
    if "@" not in parts.netloc:
        return url
    return urlunsplit(parts._replace(netloc=parts.netloc.rpartition("@")[2]))


@dataclass(frozen=True, slots=True, repr=False)
class Credentials:
    """Whom op-mcp acts as, on which OpenProject: the URL, the API key and the
    proxy. Equal, and hashed alike, when all three are.

    The key is a ``SecretStr`` and the representation shows neither it nor
    the userinfo of the URLs, so a credential can be logged or appear in an
    exception without leaking them.
    """

    url: str
    api_key: SecretStr
    proxy: str | None = None

    def __post_init__(self) -> None:
        # As Settings and the transport do: "https://x/" is "https://x".
        object.__setattr__(self, "url", self.url.strip().rstrip("/"))

    def __repr__(self) -> str:
        return (
            f"Credentials(url={_redacted(self.url)!r}, api_key={_HIDDEN}, "
            f"proxy={_redacted(self.proxy)!r})"
        )


def _placeholder() -> Credentials:
    """Credentials equal to no others: the default of a factory serving a
    given client, whose credentials it doesn't know."""
    return Credentials("", SecretStr(secrets.token_urlsafe(32)))


def build_client(credentials: Credentials) -> OpenProjectClient:
    """A new client acting with ``credentials`` (no I/O: the session opens
    on its first request)."""
    return OpenProjectClient(
        base_url=credentials.url,
        api_key=credentials.api_key.get_secret_value(),
        proxy=credentials.proxy,
    )


class ClientFactory:
    """The OpenProject clients of one server: one per credentials.

    ``default`` is the server's own credentials; its client is ``client`` if
    given, else built now. Clients for other credentials are built on their
    first ``get``. The factory closes the clients it owns in ``aclose``: all
    of them but a given ``client`` with ``owned=False``.
    """

    def __init__(
        self,
        default: Credentials,
        client: OpenProjectClient | None = None,
        *,
        owned: bool = True,
        build: Callable[[Credentials], OpenProjectClient] = build_client,
    ) -> None:
        self._default = default
        self._build = build
        self._clients = {default: client if client is not None else build(default)}
        self._borrowed = client if client is not None and not owned else None

    @classmethod
    def serving(cls, client: OpenProjectClient, *, owned: bool = False) -> Self:
        """A factory whose default client is ``client`` (``create_server(client=...)``,
        the tests). Its ``default`` is a placeholder: equal to no other
        credentials, with no URL or key of its own."""
        return cls(_placeholder(), client, owned=owned)

    @property
    def default(self) -> Credentials:
        """The server's own credentials."""
        return self._default

    def get(self, credentials: Credentials) -> OpenProjectClient:
        """The client for ``credentials``, built on first use."""
        client = self._clients.get(credentials)
        if client is None:
            client = self._clients[credentials] = self._build(credentials)
        return client

    async def aclose(self) -> None:
        """Close the HTTP sessions of the clients the factory owns.

        Like ``OpenProjectClient.aclose``, it leaves them usable: a later call
        opens a new session. FastMCP can still serve an in-process session
        after the lifespan that created the factory has ended (the first
        session to enter it ends it), and those calls keep working, as they
        did with the single process-wide client.
        """
        for client in list(self._clients.values()):
            if client is not self._borrowed and hasattr(client, "aclose"):
                await client.aclose()
