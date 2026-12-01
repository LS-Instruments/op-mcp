# Add New MCP Tool

Create a new MCP tool for OpenProject API endpoint: $ARGUMENTS

Setup, once per checkout: `uv sync --extra dev`. pytest, ruff and mypy are in the `dev`
extra; without it `uv run pytest` fails or runs another environment's pytest. The workflow
and the checks are in `CONTRIBUTING.md`.

Follow this workflow:

1. **Research the API Endpoint**
   - Use `/api-docs` for the method, path, parameters, response and permissions
   - Check it exists on every supported version (14-17): `body.paths` in
     `tests/contract/fixtures/<major>/api_spec_paths.json` is a sorted list of the path
     templates in that version's `/api/v3/spec.json` (e.g. `/api/v3/versions/{id}`; the live
     spec has them as the keys of a dict). A path missing there is either absent on that
     version or not in the spec at all (the spec doesn't list `/api/v3/spec.json` itself);
     confirm on a real server before relying on it
   - Check whether a client method already exists: `grep -n "async def" openproject_mcp/api/*.py`

2. **Pick the Module**
   - Add the tool to the matching `openproject_mcp/tools/<area>.py` (projects, work_packages, versions,
     ...; server-level tools such as `test_connection` are in `connection.py`)
   - Only for a new area: create `openproject_mcp/tools/<area>.py`, add `"<area>"` to `TOOL_MODULES` in
     `openproject_mcp/server.py` (its order is the order clients list the tools in), and add a section
     title to `SECTIONS` in `openproject_mcp/utils/tool_docs.py` (docs generation fails for a module
     without one)

3. **Add or Reuse a Client Method** in the area's gateway `openproject_mcp/api/<area>.py`
   (cross-cutting calls such as `get_api_spec` and `test_connection` are on `Transport` in
   `openproject_mcp/api/transport.py`)
   - Async method on the area's gateway class (e.g. `VersionsGateway(Transport)`); a new
     gateway class must also be added to the bases of `OpenProjectClient` in `openproject_mcp/client.py`
   - HTTP through `self._request(method, "/path", payload)` (path is relative to `/api/v3`);
     it raises the typed errors from `openproject_mcp/api/errors.py`, don't catch them here
   - Collections: return `cast(Collection[X], normalize_collection(result))`; use
     `self._get_all_pages(endpoint)` to fetch every page, `self._patch_with_lock(...)` for
     PATCH on resources with `lockVersion`
   - Return a TypedDict from `openproject_mcp/api/types.py` where one exists (`WorkPackage`, `Project`,
     `User`, `TimeEntry`, `Version`, `Relation`, `Membership`), else `dict[str, Any]`

4. **Build Filters in a Service** (only if the tool filters a collection)
   - Add a pure function to `openproject_mcp/services/<area>.py` that composes `where`, `any_of`,
     `between`, `status`, `OPEN`, `OVERDUE`, `compact` from `openproject_mcp/services/filters.py`
   - The tool passes `encode(filters)` to the gateway; tools never build filter JSON

5. **Write the Tool** (`@mcp.tool`, `async`, returns `str`)
   - Flat parameters, no input models; put descriptions and limits in the signature, e.g.
     `project_id: Annotated[int, Field(description="Project ID", gt=0)]`,
     `name: Annotated[str | None, Field(description="...")] = None` (some existing tools
     use plain annotations with defaults, e.g. `active_only: bool = True`)
   - Docstring: MCP clients see the whole docstring as the tool's description, so keep all
     of it client-oriented; `docs/tools.md` shows it without the `Args:`/`Returns:`/
     `Raises:`/`Example(s):`/`Yields:` sections
   - Never raise: wrap the body in `try`/`except Exception as e` and return
     `format_error(f"Failed to ...: {e}")`; return bad input as `format_error(...)` too;
     success via `format_success(...)` or a formatter from `openproject_mcp/utils/formatting.py`. Use
     these even where neighbouring tools build `❌`/`✅` strings by hand (`connection.py`)
   - Lists: `offset`/`page_size` with `fetch_window` and `pagination_footer`, or
     `truncation_warning` after a fetch-all (`openproject_mcp/utils/paging.py`). The tool's `offset` is
     a 0-based item index; `fetch_window` turns it into the API's 1-based page number
   - Version-gated feature: `await compat.require(client, "<feature>")` (add it to
     `compat.FEATURES`), return `format_error(str(e))` on `compat.FeatureUnavailable`

6. **Test the Tool** in the area's test file (e.g. `tests/test_cov_versions.py`,
   `tests/test_news_tools.py`), or a new `tests/test_<area>_tools.py`
   - Fake client class with only the methods used; install it with
     `monkeypatch.setattr(<tool module>, "get_client", lambda: fake)`
     (as in `tests/test_cov_versions.py`)
   - Call `await <module>.<tool>.fn(...)`; cover success, an API error raised by the fake,
     and invalid input if the tool takes any. Raise a typed error such as
     `NotFound(404, "...")` from `openproject_mcp.client` (`test_cov_versions.py` uses a plain
     `RuntimeError`)
   - Parameter limits: `from tool_args import validate_args` (`tests/tool_args.py`), as in
     `tests/test_news_tools.py`
   - New gateway method: HTTP-level test with `aioresponses`, as in `tests/test_client_http.py`
   - Service: test the filter JSON it builds, as in `tests/test_services.py`

7. **Regenerate Docs and Run the Checks** (as CI does; see "Checks to run locally" in
   `CONTRIBUTING.md`)
   - `uv run python -m openproject_mcp.utils.tool_docs` (a test fails if `docs/tools.md` is stale)
   - `uv run ruff format .`, `uv run ruff check .`, `uv run mypy` (checks `openproject_mcp/` only),
     `uv run pytest --cov=openproject_mcp` (fails below the coverage floor, `fail_under` in
     `pyproject.toml`; integration tests skip themselves)

Ask for clarification if endpoint details are unclear.
