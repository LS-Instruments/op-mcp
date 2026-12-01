# Review MCP Tool Implementation

Review the MCP tool implementation provided in $ARGUMENTS (find it with
`grep -n "async def <name>" openproject_mcp/tools/*.py`) for:

1. **Correctness**
   - `@mcp.tool` async function in the right `openproject_mcp/tools/<area>.py`, returning `str`
   - Flat parameters; limits (`gt=0` for IDs, lengths, choices) and descriptions in
     `Annotated[..., Field(...)]` where needed (plain annotations with defaults are fine
     otherwise); optional ones have a default (`None` when unset means "not given")
   - Never raises: errors come back as `format_error(...)`, success as `format_success(...)`
     or a formatter from `openproject_mcp/utils/formatting.py`
   - Every `await` present; no blocking I/O in the coroutine

2. **OpenProject API Integration**
   - HTTP only in a gateway method in `openproject_mcp/api/<area>.py` (via `self._request`), typed with
     `openproject_mcp/api/types.py` where a type exists; the tool calls it through `get_client()`
   - Filters built by a function in `openproject_mcp/services/`, passed as `encode(filters)`
   - Typed errors (`NotFound`, `ValidationError`, `Conflict`, ...) caught in the tool only
     when it handles them specially (e.g. `exc.has(identifier, attribute)`)
   - Lists: `fetch_window` + `pagination_footer`, or `truncation_warning` after a fetch-all
   - Version-gated endpoints use `compat.require(client, feature)`; works on OpenProject 14-17

3. **Code Quality and Tests**
   - The whole docstring reads well as the client-facing description (MCP clients see all
     of it, `Args:`/`Returns:`/`Example:` included)
   - Unit tests fake the client with `monkeypatch.setattr(<module>, "get_client", ...)` and
     call `<tool>.fn(...)`: success, API error, invalid input
   - `docs/tools.md` regenerated (`uv run python -m openproject_mcp.utils.tool_docs`)
   - `uv run ruff format --check .`, `uv run ruff check .`, `uv run mypy` and
     `uv run pytest --cov=openproject_mcp` (coverage floor included) pass; see "Checks to run locally"
     in `CONTRIBUTING.md` (needs `uv sync --extra dev` once)

4. **Security**
   - Values that end up in a URL path are ints or validated strings (no `/`); filter
     values go through the services and `encode`, query strings are `quote`d
   - No hardcoded credentials; the API key stays in `Settings` and the transport headers
   - Error text doesn't expose the API key or request headers

Provide specific, actionable feedback with line numbers.

If no argument provided, ask which tool to review (list them with
`grep -n "^async def" openproject_mcp/tools/*.py` or from `docs/tools.md`).
