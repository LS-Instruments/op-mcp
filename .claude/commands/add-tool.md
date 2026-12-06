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

5. **Write the result model, its mapper and renderer, then the tool**
   (`async`, returns a result model; ADR 0002, `docs/adr/0002-output-contract.md`)
   - **Result model** in `openproject_mcp/results/<area>.py`, a subclass of
     `ResultModel`. It is the tool's output contract: its schema is
     published and frozen, so publish what agents need and no more (adding a
     field later is easy, removing one is breaking). Follow the conventions
     table (ADR 0002, part 5):
     - snake_case names, never OpenProject's (`_links`, `_embedded`, `_type`,
       hrefs, camelCase) in a published field; a field matching a parameter
       has its name (`due_date`); a link is a `Ref` named after the parameter
       without `_id` (`status_id` → `status: Ref | None`);
     - `id: int` for every resource; absence is `null`, declared nullable
       from the start, and lists are `[]`; a field is non-null only where
       OpenProject 15–18 guarantee it;
     - vocabularies OpenProject or op-mcp may extend (status, type, priority
       names, notice codes) are `str` with the known values in the
       description, never `enum`; `Literal` only for sets that can't grow;
     - dates are `date`, timestamps `datetime` named `*_at`, durations
       `float` hours named `*_hours` (except as ADR 0005 allows),
       formattable text its raw Markdown;
     - data that depends on the OpenProject version is nullable, with "null
       before OpenProject X" in its description;
     - custom fields are `custom_fields: list[...]` of `{key, name, value}`,
       never dynamic keys; no recursive models, no `dict` or `Any` fields;
     - every field has a short `description`;
     - lists are `{items, page, notices}` with the shared `Page` and
       `Notice`; writes return the written resource, deletes without a
       report `{id}`;
     - never `alias`, `serialization_alias`, `serialize_by_alias`,
       `model_construct`, field or model serializers, `PlainSerializer` or
       `extra="forbid"` (`tests/test_results.py`).
     - a value only the Markdown needs is a hidden field,
       `Field(exclude=True)`, of a kind ADR 0004 allows
       (`docs/adr/0004-render-only-hidden-fields.md`, D1): a presentation
       flag; a value OpenProject sent, in the form the text prints it (a
       link's href or title, raw text such as `createdAt`); a value the call
       gave that the text echoes. The payload carries the same fact in its
       own form (a `Ref`, `created_at`, the call's arguments). A hidden field
       is never in the schema or `structuredContent` (G1, G2), only
       presentation reads it (G3), the mapper fills it and it has no default
       (G4), it is typed as loosely as OpenProject may send it (`str | None`,
       `SentLink | None` for a link) (G5), and its description ends "Not
       sent." (G6). Never `PrivateAttr` or `exclude_if`. Sent or given
       values are added only by an area's #277 migration, to keep its
       Markdown byte-identical; a new tool uses the payload and flags only.
   - **Mapper** in `openproject_mcp/mapping/<area>.py`: a pure function from
     the gateway's TypedDict (`api/types.py`) to the model. Use the shared
     ones in `openproject_mcp.mapping`: `ref_of_link` (null link → `None`,
     a link the API key can't see → `Ref(id=None, name=None)`),
     `ref_of_resource`, and the `Page` of each way of paging
     (`page_of_window`, `page_of_matching_window`, `page_of_fetch_all`,
     `page_of_list`). Version differences go through `compat`. A mapper
     imports only `results`, `api.types` and `compat` (`tests/test_layers.py`).
   - **Renderer** in `openproject_mcp/presentation/<area>.py` (a new module is
     imported in `openproject_mcp/presentation/__init__.py`), registered
     with `@render.register`: the Markdown text, a pure function of the
     model. The text holds no fact the published fields lack, except as
     ADR 0004 allows (the hidden fields above); "Unassigned", "not set"
     and "Unknown" exist only here. Use the shared pieces:
     `pagination_footer(page, noun)`, `truncation_warning(page, noun, hint)`,
     `notices_block(notices)`, `yes_no`, `display_value`. Presentation
     imports only `results`. When an existing tool moves to a model, its
     Markdown stays byte-identical, so its tests keep passing unchanged.
   - **Sample**: add one of each new model to `tests/result_samples.py`
     (`tests/test_result_samples.py` validates it against the tool's listed
     schema and fails for a model without one).
   - **The tool:** register it with `@AREA.tool(annotations=...)`, with the
     annotation from `openproject_mcp/params.py` for its name prefix
     (`tests/test_tool_contract.py` checks it): `get_*`, `list_*`,
     `search_*` take `READ_ONLY`; `create_*`, `add_*`, `upload_*` take
     `ADDITIVE`; `delete_*` takes `DESTRUCTIVE`; `update_*` and `download_*`
     take none (`annotations=None`; the argument is required). Its return
     annotation is the result model: the helper refuses a model without a
     renderer, publishes the whole docstring, the title and the output schema
     fastmcp infers from the model, and its wrapper renders the result and
     sends the Markdown and the model's JSON dump (`structuredContent`). The
     tool doesn't call `render` itself. `tests/test_tool_contract.py` checks
     the published schema (object root, every property required, described
     and snake_case, no `$ref`, `title` or `additionalProperties: false`),
     and an existing tool that moves leaves `PENDING` there. The tool's
     entry in `tests/snapshots/tools_list.json` is new or changes (its
     `outputSchema`), so regenerate it with
     `UPDATE_SNAPSHOTS=1 uv run pytest tests/test_tools_list_snapshot.py`
     and check the diff is only that tool.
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
     exception. Reject bad input with `raise invalid_input("...")`; code
     below the tools (services, paging) raises `InvalidArgument`
     (`openproject_mcp/arguments.py`) for a value the caller got wrong. Any
     other exception, a plain `ValueError` included, reads "Internal error"
     (#275). Never return an error as text.
   - Lists: `offset`/`page_size` with `fetch_window`
     (`openproject_mcp/utils/paging.py`) and `page_of_window(result, offset)`,
     whose `next_offset` is the paging advice the caller gets; or a fetch-all
     client method and `page_of_fetch_all(result)`, which says whether the
     safety limit cut the list (`truncated`). The tool's `offset` is a
     0-based item index; `fetch_window` turns it into the API's 1-based page
     number.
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
     by the fake, and invalid input if the tool takes any. A tool returning a
     result model returns fastmcp's `ToolResult` when called directly: check
     `result.structured_content` and the text, `result.content[0].text`.
     Errors are checked as in `tests/test_cov_versions.py`: the fake raises
     `OpenProjectAPIError(422, "...")` (from `openproject_mcp.api.errors`;
     the status picks the subclass), and the test expects
     `with pytest.raises(ToolError, match=r"^Invalid input: ")`, with
     `from fastmcp.exceptions import ToolError`.
   - Mapper: map the recorded responses in `tests/contract/fixtures/<major>/`
     for every supported major, and validate the dumps against the tool's
     schema, so every major fits it.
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
   - `uv run python -m openproject_mcp.utils.tool_docs` (`docs/tools.md`,
     with the tool's Output table generated from its schema) and
     `uv run python -m openproject_mcp.utils.compat_docs`
     (`docs/compatibility.md`); tests fail when either is stale.
   - `uv run ruff format .`, `uv run ruff check .`, `uv run mypy`,
     `uv run pytest --cov=openproject_mcp` (fails below the coverage floor,
     `fail_under` in `pyproject.toml`; integration tests skip themselves).

8. **Commit** with Conventional Commits: a new tool or a new optional
   parameter is `feat:`. Changing an existing tool's parameters can be a
   breaking change (removing or renaming one, narrowing a type, making it
   required): that is `feat!:`, and so is a change to a published output
   schema that `docs/versioning.md` calls breaking (removing or renaming a
   field, changing its type). See CONTRIBUTING.md "Compatibility rules for
   API work" and `docs/versioning.md`. State the minimum OpenProject version
   of the endpoint in the pull request.

Ask for clarification if the endpoint details are unclear.
