# Optimize Code Performance

Analyze and optimize performance for: $ARGUMENTS

Know what already exists before proposing changes: one pooled aiohttp session per
client and event loop (`Transport._get_session` in `openproject_mcp/api/transport.py`), request
timeouts (`DEFAULT_TIMEOUT`, `ATTACHMENT_TIMEOUT`), the server version and API spec
cached per client (`openproject_mcp/compat.py`), and `@lru_cache` on `get_settings()`.

Focus areas:

1. **Async/Await Patterns**
   - Identify blocking I/O that should be async
   - Independent API calls made one after another that could run concurrently
     (`asyncio.gather`), without hammering the server
   - N+1 patterns: one request per element of a list the API could embed or filter

2. **API Call Efficiency**
   - Server-side filters (`openproject_mcp/services/`) instead of fetching everything and filtering
     in Python; set `pageSize` instead of relying on the default of 20
   - `fetch_window` (`openproject_mcp/utils/paging.py`) fetches at most two pages; `_get_all_pages`
     follows every page up to `max_items`, so use it only where the tool needs the
     whole collection, and show `truncation_warning` when the cap is hit
   - Cache only data that rarely changes (statuses, types, priorities, the API spec);
     work packages, time entries and memberships must stay live

3. **Memory Usage**
   - Large collections and attachment downloads
   - Session cleanup: `aclose()` runs on server shutdown (`_lifespan` in `openproject_mcp/server.py`)

4. **Error Handling Overhead**
   - Tools catch `Exception` once around the body and return `format_error(...)`;
     keep that, but don't add nested broad `try` blocks
   - Fast-fail on validation: put limits in the `Field(...)` of the parameter

5. **Response Formatting**
   - Efficient string building in `openproject_mcp/utils/formatting.py` and the tool modules
   - Avoid unnecessary data transformations

Provide:

- Performance bottlenecks identified
- Optimization recommendations with code examples
- Expected impact (latency, number of requests, memory)
- Trade-offs and considerations

Maintain code readability and maintainability. Keep behaviour covered by the existing
tests (`uv run pytest -q -m "not integration"`), and `uv run mypy` clean.
