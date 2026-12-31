"""op-mcp in both MCP protocol eras (#276).

A client in "auto" mode negotiates the current era, 2026-07-28, through
server/discover, with no initialize handshake; a client in "legacy" mode
uses the initialize handshake of 2025-11-25. op-mcp serves both, with the
same identity and the same tools. These tests run in both eras whatever
``--mcp-era`` the run selects; the rest of the suite runs in the selected one.
"""

import pytest
from conftest import assert_era
from test_tools_list_snapshot import SNAPSHOT, render

BOTH = pytest.mark.parametrize("mcp_era", ["auto", "legacy"])


@pytest.mark.parametrize("mcp_era", ["auto"])
async def test_auto_negotiates_the_current_era_without_a_handshake(mcp_session):
    async with mcp_session() as client:
        assert client.protocol_version == "2026-07-28"
        assert client.initialize_result is None


@pytest.mark.parametrize("mcp_era", ["legacy"])
async def test_legacy_negotiates_the_handshake_era(mcp_session):
    async with mcp_session() as client:
        assert client.protocol_version == "2025-11-25"
        assert client.initialize_result is not None
        assert client.initialize_result.protocol_version == "2025-11-25"


@BOTH
async def test_the_server_names_itself_op_mcp(mcp_session):
    async with mcp_session() as client:
        assert client.server_info is not None
        assert client.server_info.name == "op-mcp"


@BOTH
async def test_tools_list_is_the_snapshot(mcp_session):
    """The same listing in both eras: the one tests/snapshots/tools_list.json
    pins (tests/test_tools_list_snapshot.py)."""
    async with mcp_session() as client:
        assert render(await client.list_tools()) == SNAPSHOT.read_text(encoding="utf-8")


@pytest.mark.parametrize(("mcp_era", "other"), [("auto", "legacy"), ("legacy", "auto")])
async def test_a_session_in_the_other_era_fails_the_check(mcp_session, other):
    """The fixtures' check catches a session in the wrong era, including an
    "auto" session that fell back to the handshake."""
    async with mcp_session() as client:
        with pytest.raises(AssertionError):
            assert_era(client, other)
