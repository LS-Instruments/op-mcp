"""What MCP clients see in tools/list, pinned (#274).

Every tool as a client receives it, in order: name, title, description, input
and output schemas, annotations, ``_meta`` and the rest of the listing. A
change to how tools are registered (the helper, providers, the server factory)
must leave this byte-identical; a change to a tool itself updates the snapshot
on purpose, in the same commit:

    UPDATE_SNAPSHOTS=1 uv run pytest tests/test_tools_list_snapshot.py

docs/tools.md covers the parts a reader needs; this covers the whole listing.
"""

import json
import os
from pathlib import Path

SNAPSHOT = Path(__file__).resolve().parent / "snapshots" / "tools_list.json"


def render(tools) -> str:
    """The listing as deterministic JSON: the tools in the order the server
    lists them, the keys of each sorted."""
    listing = [tool.model_dump(mode="json", by_alias=True) for tool in tools]
    return json.dumps(listing, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


async def test_tools_list_is_unchanged(mcp_session):
    async with mcp_session() as client:
        text = render(await client.list_tools())
    if os.getenv("UPDATE_SNAPSHOTS") == "1":
        SNAPSHOT.parent.mkdir(exist_ok=True)
        SNAPSHOT.write_text(text, encoding="utf-8")
    assert SNAPSHOT.read_text(encoding="utf-8") == text, (
        "tools/list changed; if on purpose, rerun with UPDATE_SNAPSHOTS=1 "
        "and commit tests/snapshots/tools_list.json"
    )
