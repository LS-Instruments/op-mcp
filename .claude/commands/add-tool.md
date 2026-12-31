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
       values were added only by #277's area migrations and may only go
       now (`FROZEN` in `tests/test_results.py`); a new tool uses the
       payload and flags only.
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
     and "Unknown" exist only here. And the other way round (ADR 0006,
     `docs/adr/0006-text-and-structured-content-parity.md`): every
     published fact is readable in the text, since Claude Desktop's agent
     reads only the text. That includes a reference's ID (not only its
     name), an ID labelled as one (`#7`, `ID: 7`, not `7.`), a timestamp's
     date in a list and its full precision in a detail, and a value the
     call gave printed from the published field, not echoed. "..." follows
     only a value that was shortened. In a list, whitespace is layout: the
     check compares a list's values with their whitespace collapsed, so a
     list may join a value's lines with spaces (as `list_news` does with a
     summary), while a detail and a confirmation print it exactly as sent
     (maintainers' decision of 2026-12-06 on #419). A list prints every
     value that OpenProject lets hold a line break (a name, title, subject,
     description, comment or change text) through `one_line`
     (`presentation/common.py`), so its next line can't
     read as another entry (#423); one of several lines that a tool takes
     back whole, such as a work package's comment, keeps its line breaks
     through `marked_lines` instead (#59); check the field on every supported
     major, as for the endpoint. A name, subject or title a list prints next
     to an ID or other fields goes through `list_value` instead, which also
     JSON-quotes one that holds `**`, a backtick or `(ID:` (#463). A list renderer prints
     all three shared pieces: `pagination_footer(page, noun, singular=...)`,
     `truncation_warning(page, noun, hint)`, `notices_block(notices)`; also
     `yes_no`, `display_value`. The singular ("news entry") is what the
     footer uses for a total of 1 (#418). The footer says when a first page
     holds the whole list (#368, wording decided there) and gives an empty
     page past the end its total, so a renderer prints "none found" only
     where the footer is empty (an empty list read from offset 0) and the
     footer on any other empty page; `list_piece_findings`
     (`tests/parity.py`) checks both, and the singular. Presentation imports
     only `results`.
   - **Sample**: add one of each new model to `tests/result_samples.py`
     (`tests/test_result_samples.py` validates it against the tool's listed
     schema and fails for a model without one), with distinctive values
     (IDs such as 7301, not 1 or 3), and the cases the recordings lack: a
     list with a notice and items, a value the call gave that differs from
     the stored one, a flag that hides a field.
   - **Result case**: add the tool to `tests/result_cases.py`: which
     recorded fixture each client method it calls returns (`fixed=` for a
     method whose answer isn't a recorded body, such as `delete_news`'s
     True), and the call's arguments: every parameter that shapes the call
     or the result (paging, filters, flags), with the recorded call's
     values, since the check changes only the arguments a case gives. One
     case per value of an argument that changes what the text shows, told
     apart by `label=`. `values=` (path pattern -> other valid values)
     keeps the change of a leaf with a fixed set of values, an enum or a
     URN, valid; an argument typed as a `Literal` or an enum gets its
     values from the signature. The contract test validates its results on
     every recorded major, and the parity check (`tests/test_parity.py`,
     ADR 0006) changes each leaf and each argument and fails when only the
     JSON or only the text changes, or when a change valid for the leaf's
     type makes the tool raise; it also sets each published boolean of the
     samples to its other values, so the text must state a boolean the
     tool works out (such as `supported`) itself. List what it finds in
     `tests/parity_lists.py`: in `EXEMPT` only of the kinds ADR 0006 allows
     (ADR 0004's forms; a value a list abridges, saying so, that the detail
     tool gives whole; a notice's code and field; the workspace kind), and,
     under Q6, a leaf whose every valid change makes the mapper raise
     because it defines the response's shape (kind `raises`), each with its
     reason. A raising change is never a gap. A new tool has no gaps.
   - **The tool:** register it with `@AREA.tool(annotations=...)`, with the
     annotation from `openproject_mcp/params.py` for its name prefix
     (`tests/test_tool_contract.py` checks it): `get_*`, `list_*`,
     `search_*`, `run_*` take `READ_ONLY`; `create_*`, `add_*`, `upload_*`, `copy_*`
     take `ADDITIVE`; `delete_*` and `remove_*` take `DESTRUCTIVE`; `update_*`,
     `mark_*` and `download_*` take none (`annotations=None`; the argument is required). Its return
     annotation is the result model: the helper refuses a model without a
     renderer, publishes the whole docstring, the title and the output schema
     fastmcp infers from the model, and its wrapper renders the result and
     sends the Markdown and the model's JSON dump (`structuredContent`). The
     tool doesn't call `render` itself. `tests/test_tool_contract.py` checks
     the published schema (object root, every property required, described
     and snake_case, no `$ref`, `title` or `additionalProperties: false`),
     and nothing joins `PENDING` there. The tool's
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
     sections. The description and the parameters' are form-neutral
     (ADR 0006, Q9): no JSON field path (`page.next_offset`), result field
     name or "footer", "structuredContent", "JSON"; say "the next page's
     offset", which both forms give. `tests/test_parity.py` checks it, with
     its allow-list in `tests/parity_lists.py`.
   - If the tool changes what the server instructions
     (`openproject_mcp/instructions.py`) say, such as list defaults, paging or
     what a delete takes with it, update them in the same change. A renamed
     or removed tool or parameter must also go from the skill
     (`plugins/op-mcp/skills/`): `tests/test_skill.py` lists where it is
     still named.
   - If the tool does a step the skill sends the user to the web interface
     for (`references/ui-paths.md` in the skill, "Not in op-mcp yet"),
     remove that row in the same change, and add the tool under "What the
     connector already does" there, or as the read-back of the rows it can
     check. A "Not in the API" row goes only with its `NOT_COVERED` row
     (`openproject_mcp/utils/compat_docs.py`): `tests/test_skill.py` checks
     that the two lists match.
   - **The skill's part** (#601). Decide what the skill does with the new
     tool, and say which in the pull request. Ask four questions:
     1. Does it open a new workflow? (`copy_project`: set up a project from
        a template.)
     2. Does it have a side effect the user must hear about before it
        happens? (A type change deletes custom field values.)
     3. Does it replace a workaround, such as a row in
        `references/ui-paths.md`?
     4. Does it change a safe order of steps? (Closing a version checks
        open work by the status's closed setting.)

     A yes to any of them: teach it in the skill, in a recipe or a warning
     that names the tool. No to all of them, as for a plain read or the
     obvious partner of a tool the skill already teaches: add it to
     `LEFT_TO_DESCRIPTION` in `tests/test_skill.py`, with that reason in
     one line. A tool the skill doesn't name fails
     `test_every_tool_is_taught_or_left_to_its_description`, unless it is
     on that list or a recipe test calls it under a section that asks for
     the step (`IMPLIED_TOOLS` in
     `tests/test_integration_skill_recipes.py`). The skill's
     body is at its 500-line limit, and every change to it costs a skill
     acceptance run and the evals at release time: add only what changes
     how the agent works.
   - **The users' part** (#699). Decide what a Claude Desktop user is told
     about the new tool, in plain words, and write it in the same pull
     request:
     - the README: "What Claude can do", or the comparison with
       OpenProject's own server;
     - the site, `landing/index.html`, with the new text between
       `{{#with <tool>}}` and `{{/with}}`: the page leaves it out until a
       release has the tool;
     - the words of both in `USER_TEXTS` in `tests/test_user_texts.py`. A
       tool that is only a step of something they already tell goes in
       `LEFT_OUT` there instead, with the reason in one line.
   - **Failures are raised, not returned** (`openproject_mcp/tool_errors.py`):
     let exceptions propagate; don't wrap the body in `try` to re-raise. The
     helper's wrapper turns what the body raises, rendering included, into a
     `ToolError` with the exception's category (`Not found:`, `Invalid
     input:`, ...) and "Failed to <what the tool does>: <the error>"; say
     what it does with `failing=`, which may name parameters
     (`failing="get work package #{work_package_id}"`; the default is the
     tool's name in words). An error built with `tool_errors` passes it
     unchanged, without that prefix. Build one only where no exception says
     what went wrong:
     - never for an argument error: a value the tool checks itself raises
       `InvalidArgument` (`openproject_mcp/arguments.py`;
       `nothing_to_update(...)` for an update without a field to change), as
       the code below it does (services, paging), so that every argument
       error the tool raises reads "Invalid input: Failed to <what the tool
       does>: <why>" (#440). The why says what is wrong and how to fix the
       call. Only the arguments the input schema rejects read "Invalid
       input: <parameter>: <why>", before the tool runs. An exception with
       no category of its own (`category_of`), a plain `ValueError`
       included, reads "Internal error" (#275);
     - `failure(<category>, "...")` for a failure without an exception, such
       as a delete OpenProject didn't confirm (`OPENPROJECT_ERROR`);
     - `after_write(e, done, check)` when reading OpenProject's answer fails
       after it applied a write: the `try` covers only the mapping, and the
       message tells the caller to check before retrying (`tools/news.py`);
     - `require_created(answer, done, check)` after a create and
       `require_updated(answer, done, check)` after an update: an answer
       with no item (no body, no ID) is an Internal error saying the write
       may have been applied (#424, #431; `tools/news.py`);
     - `tool_error(e, "...")` to keep a caught error's category with a better
       explanation, such as a hint added to a 422 (`tools/relations.py`);
       the message keeps the "Failed to <what the tool does>:" lead
       (`tests/test_argument_errors.py` checks it). The one exception is
       create_project's parent lookup, which wraps only Not found and Access
       denied: "Parent project #N not found or inaccessible: ..." (#409).

     Catch an exception only for one of these, or to carry on without what
     failed: a best-effort extra that mustn't fail the call
     (`tools/connection.py`), a retry without a field OpenProject refuses
     (`tools/work_packages.py`). Never return an error as text.
   - Lists: `offset`/`page_size` with `fetch_window`
     (`openproject_mcp/utils/paging.py`) and `page_of_window(result, offset)`,
     whose `next_offset` is the paging advice the caller gets; or a fetch-all
     client method and `page_of_fetch_all(result)`, which says whether the
     safety limit cut the list (`truncated`). The tool's `offset` is a
     0-based item index; `fetch_window` turns it into the API's 1-based page
     number. A tool that checks its paging arguments before its first
     request (a maximum page size) calls `check_paging` from the same
     module, which raises `InvalidArgument` like every argument check
     (#429, #440).
   - A feature newer than the oldest supported major: add it to
     `compat.FEATURES` and name it in the decorator, as `tools/sprints.py`
     does: `@AREA.tool(annotations=READ_ONLY, requires="<feature>")`, on a
     tool that takes `client: OpenProjectClient = CLIENT`. Before the body
     runs, the wrapper refuses the call on a server known not to offer the
     feature ("Unavailable: ..."), and it explains a 404 when the server's
     version is hidden from the API key; the body handles neither. The
     compatibility page reads `requires=` for the tool's minimum version.

6. **Test it** in the area's test file (e.g. `tests/test_cov_versions.py`,
   `tests/test_news_tools.py`) or a new `tests/test_<area>_tools.py`
   - A fake client class with only the methods the tool calls.
   - Call the tool over MCP with the `tool_text` fixture (`tests/conftest.py`),
     the fake as the server's client and the tool's arguments as keywords:
     `text = await tool_text("<tool>", fake, project_id=1)`. Cover success,
     an API error raised by the fake, and invalid input if the tool takes
     any. Errors: the fake raises `OpenProjectAPIError(422, "...")` (from
     `openproject_mcp.api.errors`; the status picks the subclass), and the
     test expects `with pytest.raises(ToolError, match=r"^Invalid input: ")`,
     with `from fastmcp.exceptions import ToolError`. An argument the tool
     checks itself: assert the whole text, "Invalid input: Failed to <what
     the tool does>: <why>". For a tool returning a
     result model, check `result.structured_content` of
     `result = await call_tool("<tool>", {...}, fake)` too.
   - Mapper: map the recorded responses in `tests/contract/fixtures/<major>/`
     for every supported major, and validate the dumps against the tool's
     schema, so every major fits it.
   - Parameter limits: `from tool_args import validate_args`
     (`tests/tool_args.py`), as in `tests/test_news_tools.py`.
   - These fixtures (and `mcp_session`) run in the era the run selects; run
     the tests with `--mcp-era legacy` too, as CI does.
   - New gateway method: an HTTP-level test with `aioresponses`, as in
     `tests/test_client_http.py`.
   - Service: test the filter JSON it builds, as in `tests/test_services.py`.
   - Behaviour that depends on the OpenProject version: an integration test
     (`tests/test_integration_*.py`) calling the tool with the `op_tool`
     fixture, `await op_tool("<tool>", project_id=openproject_target.project_id)`;
     CI runs it on every supported major.
   - A new kind of answer, one a client may handle differently from a list,
     a detail or a write's confirmation: links, a budgeted or cut result,
     content other than text and JSON (an image, a resource, a resource
     link), or a long-running task. Add a client-check prompt for it in the
     same pull request: a step in the release candidate's guide,
     `scripts/release_candidate_guide/full.md` (Part 3), and its row in the
     table of `docs/client-check.md`, "The prompts". The guide is where the
     prompts live; the subsection "A new kind of answer" of
     `docs/client-check.md` says when a prompt is needed and how to write
     one.

7. **Regenerate the docs and run the checks** (CONTRIBUTING.md, "Checks to
   run locally")
   - `uv run python -m openproject_mcp.utils.tool_docs` (`docs/tools.md`,
     with the tool's Output table generated from its schema) and
     `uv run python -m openproject_mcp.utils.compat_docs`
     (`docs/compatibility.md`); tests fail when either is stale.
   - Before each commit: `uv run ruff format .`, `uv run ruff check .`,
     `uv run mypy` and the tests the change touches.
   - Before pushing: every check in "Checks to run locally", including
     `uv run pytest -n auto --cov=openproject_mcp` (fails below the coverage
     floor, `fail_under` in `pyproject.toml`; integration tests skip themselves),
     the legacy MCP era and `scripts/schema_compat.py` (#447).

8. **Commit** with Conventional Commits: a new tool or a new optional
   parameter is `feat:`. Changing an existing tool's parameters can be a
   breaking change (removing or renaming one, narrowing a type, making it
   required): that is `feat!:`, and so is a change to a published output
   schema that `docs/versioning.md` calls breaking (removing or renaming a
   field, changing its type). `scripts/schema_compat.py` fails either kind
   in CI until a commit carries the mark. See CONTRIBUTING.md
   "Compatibility rules for API work" and `docs/versioning.md`. State the
   minimum OpenProject version of the endpoint in the pull request.

Ask for clarification if the endpoint details are unclear.
