"""One pooled HTTP session per client (issue #33). Network-free."""

import asyncio

import pytest
from aioresponses import aioresponses
from fastmcp import Client

import openproject_mcp.server as server
from openproject_mcp.client import OpenProjectAPIError, OpenProjectClient

BASE = "https://op.test"
STATUSES = f"{BASE}/api/v3/statuses"


async def test_requests_reuse_one_session():
    with aioresponses() as http:
        http.get(STATUSES, payload={}, repeat=True)
        http.get(f"{BASE}/api/v3/attachments/5", payload={"fileName": "a.txt"})
        http.get(f"{BASE}/api/v3/attachments/5/content", body=b"x")
        async with OpenProjectClient(BASE, "k") as client:
            await client._request("GET", "/statuses")
            first = client._session
            await client._request("GET", "/statuses")
            await client.download_attachment(5)  # attachments share the pool too
            assert client._session is first
            assert not first.closed
    assert first.closed  # closed on leaving the context


async def test_aclose_then_reuse_opens_a_new_session():
    with aioresponses() as http:
        http.get(STATUSES, payload={}, repeat=True)
        client = OpenProjectClient(BASE, "k")
        await client._request("GET", "/statuses")
        first = client._session
        await client.aclose()
        assert first.closed and client._session is None
        await client._request("GET", "/statuses")
        assert client._session is not first and not client._session.closed
        await client.aclose()


async def test_aclose_without_requests_is_a_no_op():
    await OpenProjectClient(BASE, "k").aclose()


def test_a_new_event_loop_gets_a_new_session():
    """aiohttp sessions belong to their loop; e.g. separate test runs."""
    client = OpenProjectClient(BASE, "k")
    loop_a, loop_b = asyncio.new_event_loop(), asyncio.new_event_loop()
    try:
        with aioresponses() as http:
            http.get(STATUSES, payload={}, repeat=True)
            loop_a.run_until_complete(client._request("GET", "/statuses"))
            session_a = client._session
            loop_b.run_until_complete(client._request("GET", "/statuses"))
            assert client._session is not session_a
            loop_b.run_until_complete(client.aclose())
            loop_a.run_until_complete(session_a.close())
    finally:
        loop_a.close()
        loop_b.close()


async def test_server_closes_the_client_on_shutdown(monkeypatch):
    class _Client:
        closed = False

        async def aclose(self):
            self.closed = True

    fake = _Client()
    monkeypatch.setattr(server, "_client", fake)
    async with Client(server.mcp) as mcp_client:
        await mcp_client.list_tools()
        assert not fake.closed
    assert fake.closed


@pytest.mark.parametrize("status", [404, 500])
async def test_errors_leave_the_session_usable(status):
    with aioresponses() as http:
        http.get(STATUSES, status=status, body="{}")
        http.get(STATUSES, payload={"ok": True})
        async with OpenProjectClient(BASE, "k") as client:
            with pytest.raises(OpenProjectAPIError):  # NotFound / ServerError
                await client._request("GET", "/statuses")
            assert await client._request("GET", "/statuses") == {"ok": True}
