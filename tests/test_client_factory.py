"""The client factory: one OpenProject client per credentials (#282).

Network-free: the clients are fakes, or real clients that send no request.
"""

import asyncio
import logging

import pytest
from pydantic import SecretStr

from openproject_mcp import compat
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.client_factory import ClientFactory, Credentials, build_client

KEY = "s3cr3t-key-4f2a"
PASSWORD = "pr0xy-pa55"


def _credentials(
    url: str = "https://op.example",
    key: str = KEY,
    proxy: str | None = None,
) -> Credentials:
    return Credentials(url, SecretStr(key), proxy)


class _Fake:
    """A fake client: what it was built for, its server's version, and
    whether it was closed."""

    def __init__(self, credentials: Credentials):
        self.credentials = credentials
        self.version = f"17.{len(credentials.api_key.get_secret_value())}.0"
        self.root_calls = 0
        self.closed = 0

    async def test_connection(self):
        self.root_calls += 1
        return {"coreVersion": self.version}

    async def aclose(self):
        self.closed += 1


class _Builder:
    def __init__(self):
        self.built: list[_Fake] = []

    def __call__(self, credentials: Credentials) -> _Fake:
        client = _Fake(credentials)
        self.built.append(client)
        return client


# --- Credentials ---------------------------------------------------------------


def test_credentials_are_equal_when_url_key_and_proxy_are():
    a = _credentials(proxy="http://proxy:3128")
    b = _credentials(proxy="http://proxy:3128")
    assert a == b and hash(a) == hash(b)
    assert _credentials("https://op.example/") == _credentials("https://op.example")


@pytest.mark.parametrize(
    "other",
    [
        _credentials(key="another-key"),
        _credentials(url="https://other.example"),
        _credentials(proxy="http://proxy:3128"),
    ],
)
def test_credentials_differ_when_any_part_does(other):
    assert other != _credentials()


def test_credentials_are_not_a_tuple_or_a_key():
    assert _credentials() != ("https://op.example", SecretStr(KEY), None)
    assert _credentials() != SecretStr(KEY)


def test_credentials_never_show_the_key_or_a_password(caplog):
    credentials = _credentials(
        f"https://user:{PASSWORD}@op.example", proxy=f"http://u:{PASSWORD}@px:3128"
    )
    with caplog.at_level(logging.DEBUG):
        logging.getLogger("test").info("acting as %s / %r", credentials, credentials)
    shown = [
        repr(credentials),
        str(credentials),
        f"{credentials}",
        str(KeyError(credentials)),
        caplog.text,
    ]
    for text in shown:
        assert KEY not in text and PASSWORD not in text
    assert repr(credentials) == (
        "Credentials(url='https://op.example', api_key=SecretStr('**********'), "
        "proxy='http://px:3128')"
    )
    assert repr(_credentials(proxy="http://px:3128")).endswith(
        "proxy='http://px:3128')"
    )


# --- get -------------------------------------------------------------------------


def test_the_default_client_is_built_with_the_factory():
    build = _Builder()
    clients = ClientFactory(_credentials(), build=build)
    assert len(build.built) == 1
    assert clients.default == _credentials()
    assert clients.get(_credentials()) is build.built[0]


def test_one_client_per_credentials():
    build = _Builder()
    clients = ClientFactory(_credentials(), build=build)
    other = _credentials(key="another-key")
    assert clients.get(other) is clients.get(_credentials(key="another-key"))
    assert clients.get(other) is not clients.get(clients.default)
    assert [c.credentials for c in build.built] == [_credentials(), other]


async def test_concurrent_first_calls_build_one_client():
    build = _Builder()
    clients = ClientFactory(_credentials(), build=build)
    other = _credentials(key="another-key")

    async def call():
        await asyncio.sleep(0)
        return clients.get(other)

    got = await asyncio.gather(*(call() for _ in range(50)))
    assert len(build.built) == 2 and all(c is build.built[1] for c in got)


def test_a_client_that_fails_to_build_is_not_kept():
    attempts = []

    def build(credentials):
        attempts.append(credentials)
        if len(attempts) == 2:
            raise RuntimeError("no")
        return _Fake(credentials)

    clients = ClientFactory(_credentials(), build=build)
    with pytest.raises(RuntimeError):
        clients.get(_credentials(key="another-key"))
    assert isinstance(clients.get(_credentials(key="another-key")), _Fake)
    assert len(attempts) == 3


async def test_each_credentials_has_its_own_compat_cache():
    build = _Builder()
    clients = ClientFactory(_credentials(), build=build)
    mine, theirs = clients.get(clients.default), clients.get(_credentials(key="k2"))
    for _ in range(2):
        assert await compat.server_version(mine) == mine.version
        assert await compat.server_version(theirs) == theirs.version
    assert mine.version != theirs.version
    assert mine.root_calls == theirs.root_calls == 1


def test_build_client_acts_with_the_credentials():
    client = build_client(_credentials("https://op.example/", proxy="http://px:3128"))
    assert isinstance(client, OpenProjectClient)
    assert (client.base_url, client.api_key, client.proxy) == (
        "https://op.example",
        KEY,
        "http://px:3128",
    )


# --- serving a given client ---------------------------------------------------------


def test_serving_a_client_makes_it_the_default():
    fake = _Fake(_credentials())
    clients = ClientFactory.serving(fake)
    assert clients.get(clients.default) is fake
    # A placeholder: no URL, and equal to no other credentials.
    assert clients.default.url == ""
    assert clients.default != ClientFactory.serving(fake).default
    assert KEY not in repr(clients.default)


# --- aclose ---------------------------------------------------------------------


async def test_aclose_closes_the_clients_it_owns_and_leaves_them_usable():
    build = _Builder()
    clients = ClientFactory(_credentials(), build=build)
    other = clients.get(_credentials(key="another-key"))
    await clients.aclose()
    assert [c.closed for c in build.built] == [1, 1]
    # A session that outlives the lifespan still gets its client (FastMCP can
    # serve one; test_create_server.py), which opens a new HTTP session.
    assert clients.get(clients.default) is build.built[0]
    assert clients.get(_credentials(key="another-key")) is other


@pytest.mark.parametrize(("owned", "closed"), [(False, 0), (True, 1)])
async def test_a_served_client_is_closed_only_if_owned(owned, closed):
    fake = _Fake(_credentials())
    await ClientFactory.serving(fake, owned=owned).aclose()
    assert fake.closed == closed


async def test_aclose_tolerates_a_client_without_aclose():
    await ClientFactory.serving(object(), owned=True).aclose()  # type: ignore[arg-type]


async def test_the_key_is_never_logged(caplog):
    proxy = f"http://u:{PASSWORD}@px:3128"
    with caplog.at_level(logging.DEBUG):
        clients = ClientFactory(
            _credentials(url=f"https://u:{PASSWORD}@op.example", proxy=proxy),
            build=build_client,
        )
        clients.get(_credentials(key=KEY + "-2", proxy=proxy))
        await clients.aclose()
    assert "OpenProject Client initialized for: https://op.example" in caplog.text
    assert "Using proxy: http://px:3128" in caplog.text
    assert KEY not in caplog.text
    assert PASSWORD not in caplog.text
