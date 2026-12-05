---
description: Add an MCP tool, or a whole OpenProject resource, to op-mcp, end to end
argument-hint: <OpenProject resource or endpoint>
---

# Add an MCP tool

Add an op-mcp tool for this OpenProject API endpoint or resource: $ARGUMENTS

Setup, once per checkout: `uv sync --extra dev` (pytest, ruff and mypy are in
the `dev` extra). The workflow (issue, branch, commits, pull request) and the
checks are in `CONTRIBUTING.md`; API expansion adds one OpenProject resource
per pull request.

1. **Research the endpoint**
   - Method, path, parameters, response and permissions: the official
     OpenProject API v3 documentation (<https://www.openproject.org/docs/api/>),
     the recorded responses in `tests/contract/fixtures/<major>/`, and the
     existing gateway methods in `openproject_mcp/api/`.
   - Check it exists on every supported major: `body.paths` in
     `tests/contract/fixtures/<major>/api_spec_paths.json` is a sorted list of
     the path templates in that version's `/api/v3/spec.json` (e.g.
     `/api/v3/versions/{id}`). A path missing there is either absent on that
     version or not in the spec at all; confirm on a real server before
     relying on it (ENGINEERING.md, "Engineering practices" 1).
   - Check whether a client method already exists:
     `grep -n "async def" openproject_mcp/api/*.py`.

2. **Pick the module**
   - Add the tool to the matching `openproject_mcp/tools/<area>.py`
     (server-level tools such as `test_connection` are in `connection.py`).
   - Only for a new area: create `openproject_mcp/tools/<area>.py` with
     `AREA = Area("<area>", "<section title>")` (`openproject_mcp/registry.py`),
     add its `AREA` to `AREAS` in `openproject_mcp/tools/__init__.py` (its
     order is the order clients list the tools in) and `"<area>"` to
     `DOCS_ORDER` in `openproject_mcp/utils/tool_docs.py` (docs generation
     fails for an area missing there; `tests/test_registration.py` for a
     module missing from `AREAS`).

3. **Add or reuse a client method** in the area's gateway
   `openproject_mcp/api/<area>.py`
   - An async method on the area's gateway class (e.g.
     `VersionsGateway(Transport)`); a new gateway class also joins the bases
     of `OpenProjectClient` in `openproject_mcp/client.py`.
   - HTTP through `self._request(method, "/path", payload)` (the path is
     relative to `/api/v3`). It raises the typed errors from
     `openproject_mcp/api/errors.py`; don't catch them here.
   - Collections: `cast(Collection[X], normalize_collection(result))`;
     `self._get_all_pages(endpoint)` to fetch every page;
     `self._patch_with_lock(...)` for PATCH on resources with `lockVersion`.
   - Return a TypedDict from `openproject_mcp/api/types.py` where one exists,
     else `dict[str, Any]`.

4. **Build filters in a service** (only if the tool filters a collection)
   - A pure function in `openproject_mcp/services/<area>.py` composing
     `where`, `any_of`, `between`, `status`, `OPEN`, `OVERDUE`, `compact` from
     `openproject_mcp/services/filters.py`.
   - The tool passes `encode(filters)` to the gateway; tools never build
     filter JSON.

5. **Write the tool** (`async`, returns `str`)
   - Register it with `@AREA.tool(annotations=...)`, with the annotation
     from `openproject_mcp/params.py` for its name prefix
     (`tests/test_tool_contract.py` checks it): `get_*`, `list_*`,
     `search_*` take `READ_ONLY`; `create_*`, `add_*`, `upload_*` take
     `ADDITIVE`; `delete_*` takes `DESTRUCTIVE`; `update_*` and `download_*`
     take none (`annotations=None`; the argument is required). The helper
     publishes the whole docstring, the title and no output schema; the
     tool's entry in `tests/snapshots/tools_list.json` is new, so regenerate
     it with `UPDATE_SNAPSHOTS=1 uv run pytest tests/test_tools_list_snapshot.py`
     and check the diff is only the new tool.
   - Flat parameters, no input models. Every parameter is
     `Annotated[..., Field(description=..., ...)]` with its limits, e.g.
     `project_id: Annotated[int, Field(gt=0, description="Project ID (see list_projects)")]`,
     `name: Annotated[str | None, Field(description="... Omit to ...")] = None`.
     A parameter without a description fails `tests/test_tool_contract.py`.
   - Sets of IDs are `IdList`, sets of names `NameList` (`params.py`); they
     accept a JSON array and the older comma-separated string.
   - Docstring: MCP clients see the whole docstring as the tool's
     description, so keep all of it client-oriented; `docs/tools.md` shows it
     without the `Args:`/`Returns:`/`Raises:`/`Example(s):`/`Yields:`
     sections.
   - If the tool changes what the server instructions
     (`openproject_mcp/instructions.py`) say, such as list defaults, paging or
     what a delete takes with it, update them in the same change. A renamed
     or removed tool or parameter must also go from the skill
     (`plugins/op-mcp/skills/`): `tests/test_skill.py` lists where it is
     still named.
   - **Failures are raised, not returned** (`openproject_mcp/tool_errors.py`):
     wrap the body in `try` and end with
     `except Exception as e: raise tool_error(e, f"Failed to ...: {e}") from e`;
     the category (`Not found:`, `Invalid input:`, ...) follows from the
     exception. Reject bad input with `raise invalid_input("...")`. Never
     return an error as text.
   - Success via `format_success(...)` or a formatter from
     `openproject_mcp/utils/formatting.py`.
   - Lists: `offset`/`page_size` with `fetch_window` and `pagination_footer`,
     or `truncation_warning` after a fetch-all (`openproject_mcp/utils/paging.py`).
     The tool's `offset` is a 0-based item index; `fetch_window` turns it into
     the API's 1-based page number.
   - A feature newer than the oldest supported major: add it to
     `compat.FEATURES`, call `await compat.require(client, "<feature>")`, and
     handle both ways it can be missing, as `tools/sprints.py` does:

     ```python
     except compat.FeatureUnavailable as e:
         raise tool_error(e, str(e)) from e
     except Exception as e:
         if explained := await compat.explain_unavailable(get_client(), "<feature>", e):
             raise failure(UNAVAILABLE, explained) from e
         raise tool_error(e, f"Failed to ...: {e}") from e
     ```

6. **Test it** in the area's test file (e.g. `tests/test_cov_versions.py`,
   `tests/test_news_tools.py`) or a new `tests/test_<area>_tools.py`
   - A fake client class with only the methods the tool calls, installed with
     `monkeypatch.setattr(<tool module>, "get_client", lambda: fake)`.
   - Call `await <module>.<tool>(...)` (the function itself); cover success, an API error raised
     by the fake, and invalid input if the tool takes any. Errors are checked
     as in `tests/test_cov_versions.py`: the fake raises
     `OpenProjectAPIError(422, "...")` (from `openproject_mcp.api.errors`;
     the status picks the subclass), and the test expects
     `with pytest.raises(ToolError, match=r"^Invalid input: ")`, with
     `from fastmcp.exceptions import ToolError`.
   - Parameter limits: `from tool_args import validate_args`
     (`tests/tool_args.py`), as in `tests/test_news_tools.py`.
   - Through the MCP protocol (schema validation, the error result a client
     sees): the `call_tool` or `mcp_session` fixture (`tests/conftest.py`),
     with the fake as the server's client:
     `result = await call_tool("<tool>", {...}, fake)`. These run in the era
     the run selects; run the tests with `--mcp-era legacy` too, as CI does.
   - New gateway method: an HTTP-level test with `aioresponses`, as in
     `tests/test_client_http.py`.
   - Service: test the filter JSON it builds, as in `tests/test_services.py`.
   - Behaviour that depends on the OpenProject version: an integration test
     (`tests/test_integration_*.py`); CI runs it on every supported major.

7. **Regenerate the docs and run the checks** (CONTRIBUTING.md, "Checks to
   run locally")
   - `uv run python -m openproject_mcp.utils.tool_docs` (`docs/tools.md`) and
     `uv run python -m openproject_mcp.utils.compat_docs`
     (`docs/compatibility.md`); tests fail when either is stale.
   - `uv run ruff format .`, `uv run ruff check .`, `uv run mypy`,
     `uv run pytest --cov=openproject_mcp` (fails below the coverage floor,
     `fail_under` in `pyproject.toml`; integration tests skip themselves).

8. **Commit** with Conventional Commits: a new tool or a new optional
   parameter is `feat:`. Changing an existing tool's parameters can be a
   breaking change (removing or renaming one, narrowing a type, making it
   required): that is `feat!:`. See CONTRIBUTING.md "Compatibility rules for
   API work" and `docs/versioning.md`. State the minimum OpenProject version
   of the endpoint in the pull request.

Ask for clarification if the endpoint details are unclear.
