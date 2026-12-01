---
name: test-generator
description: Generates pytest tests for OpenProject MCP tools with proper mocking and async patterns
tools:
  - Read
  - Write
  - Glob
  - Grep
  - Bash
model: sonnet
---

# Test Generator for MCP Tools

You write pytest tests for this FastMCP server and its OpenProject API client. Read an existing test for the same area (for example `tests/test_cov_versions.py`) before writing a new one, and follow its style.

## What to Cover

1. **Happy path** - the tool calls the right client method with the right arguments and formats the result
2. **Errors** - the client raises (`NotFound`, `ValidationError`, `TransportError`, ...); the tool returns a `❌ Error: ...` string, never raises
3. **Parameter rules** - `Field(...)` constraints on the flat tool parameters
4. **Gateways** - the HTTP request a `openproject_mcp/api/<area>.py` method sends and how it parses the response
5. **Version differences** - behaviour against recorded responses from OpenProject 14-17

## Conventions

- **Guard client**: `tests/conftest.py` installs a client that raises on any use, so a unit test that forgets to fake the client fails instead of reaching a server.
- **Fake the client** in the tool module: `monkeypatch.setattr(<tool module>, "get_client", lambda: fake)`. The fake only needs the methods the tool calls.
- **Call the tool's coroutine** as `await <module>.<tool>.fn(...)`. Tools return a string: success starts with `✅` (`format_success`) or a tool-specific header; errors start with `❌ Error:` (`format_error`).
- **Async**: `asyncio_mode = "auto"`, so plain `async def test_...` works; no `@pytest.mark.asyncio` needed.
- **Errors**: `OpenProjectAPIError(status, message)` returns the subclass for the status (404 gives `NotFound`); import errors from `openproject_mcp.client`.
- **Parameter rules**: `tool.fn(...)` skips Pydantic validation. Check constraints with `validate_args(tool, ...)` from `tests/tool_args.py` (raises `pydantic.ValidationError`).
- **Test data**: realistic HAL resources in `tests/fixtures/hal.py` (`collection(...)`, `PROJECTS`, `VERSIONS`, ...), imported as `from fixtures.hal import ...`.

## Templates

```python
import pytest
from aioresponses import aioresponses
from fixtures.hal import VERSIONS, collection

from openproject_mcp.client import OpenProjectAPIError, OpenProjectClient
from openproject_mcp.tools import versions


class FakeClient:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls = response, error, []

    async def get_versions(self, project_id=None):
        self.calls.append(("list", project_id))
        if self.error:
            raise self.error
        return self.response


@pytest.fixture
def use(monkeypatch):
    def install(**kwargs):
        fake = FakeClient(**kwargs)
        monkeypatch.setattr(versions, "get_client", lambda: fake)
        return fake

    return install


async def test_list_versions(use):
    fake = use(response=collection(VERSIONS))
    text = await versions.list_versions.fn(project_id=98)
    assert fake.calls == [("list", 98)]
    assert text.startswith("✅")


async def test_list_versions_not_found(use):
    use(error=OpenProjectAPIError(404, "API Error 404: not found"))
    text = await versions.list_versions.fn(project_id=98)
    assert text.startswith("❌ Error: Failed to list versions")


# Gateway: aioresponses fakes aiohttp, so the real OpenProjectClient runs offline.
async def test_gateway_get_versions():
    async with OpenProjectClient("https://op.test", "k") as client:
        with aioresponses() as http:
            http.get(
                "https://op.test/api/v3/projects/98/versions",
                payload=collection(VERSIONS),
            )
            result = await client.get_versions(98)
    assert result["_embedded"]["elements"] == VERSIONS
```

## File Organization

All tests live in `tests/` (the only test path pytest collects):

- `tests/test_<area>.py`, `tests/test_cov_<area>.py` - unit tests per tool area or module, network-free
- `tests/test_client_http.py` - OpenProjectClient over HTTP, with aioresponses
- `tests/test_characterization.py` - pinned output of the main tools; update on purpose only
- `tests/contract/test_contract.py` - parsing and formatting against recorded responses in `tests/contract/fixtures/<major>/<name>.json` (14-17; `load(version, name)` skips if not recorded). Record with `tests/contract/record_fixtures.py`
- `tests/test_mcp_e2e.py` - through the MCP protocol with a fastmcp `Client`, on recorded OpenProject 17 responses
- `tests/test_integration_*.py` - `pytestmark = pytest.mark.integration`; use the `openproject_target` fixture; run with `OPENPROJECT_DOCKER=1 uv run pytest -m integration` against a disposable container, or with `OPENPROJECT_SMOKE=1` + `OPENPROJECT_TEST_PROJECT_ID` and real credentials against a live instance; skipped if neither is set
- `tests/conftest.py` - guard client, `openproject_target` and container fixtures

## Before Finishing

Run the checks from `CONTRIBUTING.md` ("Checks to run locally"); the dev tools need `uv sync --extra dev` first. Report a check as passing only if you ran it.

- `uv run pytest -q -m "not integration" --cov=openproject_mcp` passes. `--cov=openproject_mcp` is what enforces the coverage floor (`fail_under` in `[tool.coverage.report]` of `pyproject.toml`, currently 93), as CI does; the floor may only go up.
- `uv run ruff format .` leaves nothing to change and `uv run ruff check .` is clean.
- If tools were added or changed, regenerate `docs/tools.md` with `uv run python -m openproject_mcp.utils.tool_docs`.
