# Add New MCP Tool

Create a new MCP tool for OpenProject API endpoint: $ARGUMENTS

Follow this workflow:

1. **Research the API Endpoint**
   - Use `/api-docs` for the method, path, parameters, response and permissions
   - Check it exists on every supported version (14-17): `body.paths` in
     `tests/contract/fixtures/<major>/api_spec_paths.json`
   - Check whether a gateway method already exists: `grep -n "async def" src/api/*.py`

2. **Pick the Module**
   - Add the tool to the matching `src/tools/<area>.py` (projects, work_packages, versions, ...)
   - Only for a new area: create `src/tools/<area>.py`, import it in the `try` block of
     `src/server.py`, and add a section title to `SECTIONS` in `src/utils/tool_docs.py`
     (docs generation fails for a module without one)

3. **Add or Reuse a Gateway Method** in `src/api/<area>.py`
   - Async method on the area's gateway class (e.g. `VersionsGateway(Transport)`); a new
     gateway class must also be added to the bases of `OpenProjectClient` in `src/client.py`
   - HTTP through `self._request(method, "/path", payload)` (path is relative to `/api/v3`);
     it raises the typed errors from `src/api/errors.py`, don't catch them here
   - Collections: return `cast(Collection[X], normalize_collection(result))`; use
     `self._get_all_pages(endpoint)` to fetch every page, `self._patch_with_lock(...)` for
     PATCH on resources with `lockVersion`
   - Return a TypedDict from `src/api/types.py` where one exists (`WorkPackage`, `Project`,
     `User`, `TimeEntry`, `Version`, `Relation`, `Membership`), else `Dict[str, Any]`

4. **Build Filters in a Service**
   - Add a pure function to `src/services/<area>.py` that composes `where`, `any_of`,
     `between`, `status`, `OPEN`, `OVERDUE`, `compact` from `src/services/filters.py`
   - The tool passes `encode(filters)` to the gateway; tools never build filter JSON

5. **Write the Tool** (`@mcp.tool`, `async`, returns `str`)
   - Flat parameters with constraints in the signature, e.g.
     `project_id: Annotated[int, Field(description="Project ID", gt=0)]`,
     `name: Annotated[Optional[str], Field(description="...")] = None`; no input models
   - Docstring: first paragraph is the description clients see; `Args:`/`Returns:`/`Example:`
     are left out of `docs/tools.md`
   - Never raise: wrap the body in `try`/`except Exception as e` and return
     `format_error(f"Failed to ...: {e}")`; return bad input as `format_error(...)` too;
     success via `format_success(...)` or a formatter from `src/utils/formatting.py`
   - Lists: `offset`/`page_size` with `fetch_window` and `pagination_footer`, or
     `truncation_warning` after a fetch-all (`src/utils/paging.py`)
   - Version-gated feature: `await compat.require(client, "<feature>")` (add it to
     `compat.FEATURES`), return `format_error(str(e))` on `compat.FeatureUnavailable`

6. **Test the Tool** (see `tests/test_cov_versions.py`)
   - Fake client class with only the methods used; install it with
     `monkeypatch.setattr(<tool module>, "get_client", lambda: fake)`
   - Call `await <module>.<tool>.fn(...)`; cover success, an API error raised by the fake
     (e.g. `NotFound(404, "...")` from `src.client`), and invalid input
   - Parameter limits: `validate_args` from `tests/tool_args.py`
   - New gateway method: HTTP-level test with `aioresponses`, as in `tests/test_client_http.py`
   - Service: test the filter JSON it builds, as in `tests/test_services.py`

7. **Regenerate Docs and Run the Checks**
   - `uv run python -m src.utils.tool_docs` (a test fails if `docs/tools.md` is stale)
   - `uv run pytest -q -m "not integration"`, `uv run ruff check .`, `uv run ruff format .`, `uv run mypy`

Ask for clarification if endpoint details are unclear.
