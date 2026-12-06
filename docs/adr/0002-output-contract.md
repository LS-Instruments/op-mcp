# ADR 0002: Output contract

- **Status:** Accepted, 2026-12-06. The decisions are in [Decision](#decision). Amended by ADR 0003 (D2), ADR 0004 (parts 1, 2 and 5), ADR 0005 (part 5, Units) and ADR 0006 (part 1, D1).
- **Issue:** [#277](https://github.com/LS-Instruments/op-mcp/issues/277)
- **Revisit:** 2027-07, at the six-monthly dependency review: [#317](https://github.com/LS-Instruments/op-mcp/issues/317). Revisit earlier if any of these happens:
  - Claude Desktop or claude.ai turn out to give the model only `structuredContent` for ordinary server tools;
  - a client op-mcp targets changes which part of a result it gives the model;
  - a new MCP specification revision changes structured content or output schemas;
  - fastmcp 5.0 ships.
- **Scope:** how every tool publishes structured output in 2.0: the shape of the results, the layers that build them, how the results are sent, the naming and typing conventions, what goes in the text block, the semver rules for output schemas, the tests, and the order of the work.

## Context

[ADR 0001](0001-platform-baseline.md), decision 12, settles **that** every tool publishes a reviewed output schema next to its Markdown text in 2.0, because changing a published schema later is a major change. It does not settle **how**. CONTRIBUTING.md:415-417 lists "the output contract" among the mechanisms that need a record, and ADR 0001:422 names "output contract" as a record of its own [V]. This record proposes the how. The "Options" and "Recommendation" sections are the proposal, and the open choices are D1–D9. The Decision section records what the maintainers decided. The work goes into issues and the 2.0.0 milestone, not here, and this record is not updated to follow them.

**Today** [V]:
- 55 tools in 12 areas. Each returns a Markdown `str` and is registered with `output_schema=None`. Two tests forbid a schema (tests/test_tool_contract.py:17-30).
- docs/versioning.md:54-55 calls *any* change to an output schema breaking ("none does today"), and :65-68 keeps the text outside the contract. That adding a schema to a tool is additive is written only in tests/test_tool_contract.py:7-8 (ADR 0001:193).
- The answer text is built in the tools and in two services (services/rescheduling.py, services/deletion.py). Shared text builders sit in utils/formatting.py. Two of them, `format_user_list` (:375) and `format_time_entry_list` (:401), are unused.
- The tests make about 530 awaited direct calls to tool functions, in 49 files, and most of them assert on the returned string. About 160 of the calls are in 16 integration-test files. None of the calls use `.fn(`. This counts calls over tests/ at 7bd6df5, without the API-client methods that share a tool's name (`client.`, `admin.`, `op.`, `user_client.`). The "587 `.fn(` calls" in #276 were counted by ADR 0001 at 3d9ced5, on fastmcp 2.

**Where #274 stands** [V]. Its branch, refactor/274-app-factory, is not merged. It has:
- **`Area.tool`.** The registration helper that #274's body calls `tool()`. It returns a `functools.wraps` wrapper that turns what the body raises into the error categories. It also leaves fastmcp's output-schema inference on for every tool that doesn't return `str` (openproject_mcp/registry.py, commit e22ff1c).
- **A backstop.** An `ErrorCategories` `on_call_tool` middleware (b3c2e3a).
- **Test fixtures.** `mcp_session` and `call_tool` run over an in-memory MCP session (cf33899).

#274's body still says that one middleware maps exceptions and that the helper sets "version metadata". The maintainers' choices, given on 2026-12-05, amend it ([#274 comment](https://github.com/LS-Instruments/op-mcp/issues/274#issuecomment-7447177752)) [V]:
- errors are mapped in the wrapper, with the middleware as a backstop;
- the unit tests move onto the shared client fixture;
- no version metadata goes in `_meta`.

This record builds on all three. If #274 lands differently, D8 is weighed again.

**Related state** [V]:
- fastmcp 4.2.7 and mcp 2.3.0 are locked (#262, closed).
- #270 is done (PR #312, merged 2026-12-05 as 0443a9d). It brought the `/workspaces` endpoints on 17+ and the recognition of portfolios and programs (`workspace_kind`, utils/formatting.py:101-102 at 0443a9d).
- Open in the 2.0.0 milestone:
  - #274 (factory, helper, middleware);
  - #275 ("Internal error");
  - #276 (client tests);
  - #283 (semantic work-package IDs as input);
  - #233: `list_work_packages`'s "Found N" header counts the page but reads as the total. `Page` (part 4) keeps `count` and `total` apart. The header is text, outside the contract, so #233 can fix it on its own pull request. Part 6 keeps each migration's Markdown byte-identical, so the fix doesn't belong inside one.

**How it was made.**
- Two research tracks. One covered how fastmcp 4.2.7 and mcp 2.3.0 handle structured output. The other covered what op-mcp's 55 tools return and where their text is built.
- Three designs: sequencing-first, stability-first and incremental-first.
- Two independent judges re-ran the trials and checked the claims.
- Two independent checkers then checked the draft and ran more trials.

The trials ran fastmcp's in-memory client in the legacy era, where it negotiates 2025-11-25, and in the 2026-07-28 era. They are not in the repository. A claim that rests on a trial names it in parentheses:
- (schema trial), (validation trial), (features trial) and (rendering trial);
- (defs trial), (model prototype), (news pilot) and (wrapper trial);
- (wraps trial), (alias trial), (modes trial) and (Claude Code probe).

File:line references point to these sources:
- the repository at 7bd6df5, unless another commit is named;
- fastmcp 4.2.7 (a metapackage over fastmcp-slim 4.2.7), mcp 2.3.0 and mcp-types 2.3.0 as installed (`fastmcp/...`, `mcp/...`, `mcp_types/...`);
- the MCP specification repository at e1effa0222 (`docs/specification/<revision>/server/tools.mdx`).

The references are not updated as the files change.

**Labels:** **[V]** means checked against a primary source, the installed sources, the repository, or one of the trials. **[I]** means an inference or an estimate.

### What the platform does

**Where a schema comes from** [V]:
- fastmcp infers the schema from the return annotation. It calls `json_schema(mode="serialization", by_alias=False, schema_generator=_ToolOutputSchemaGenerator)`, and that private generator honours each model's `serialize_by_alias`. Then it calls `compress_schema(prune_titles=True)` (fastmcp/tools/function_parsing.py:179-202, :366-503, :466-491).
- fastmcp reads the annotation through `inspect.signature`, which follows a `functools.wraps` wrapper's `__wrapped__` to the wrapped function (function_parsing.py:368).
- A non-object return (`-> str`, `-> list[X]`, `-> X | None`) is wrapped as `{"result": ...}` with `x-fastmcp-wrap-result` (function_parsing.py:478-487; tools/base.py:544-549). That wrapper is why every tool says `output_schema=None` today (tests/test_tool_contract.py:1-9).
- A `-> ToolResult` annotation suppresses inference (function_parsing.py:406-409).
- An explicit `output_schema=` is used as given and must be an object schema (fastmcp/tools/function_tool.py:390-401).

**What the text block holds** [V]:
- When a tool returns a model, fastmcp puts the model's JSON dump in the text block, not Markdown (tools/base.py:535).
- A returned `ToolResult(content=..., structured_content=...)` passes through unchanged (base.py:480-481).
- Markdown next to `structuredContent` therefore needs either a `ToolResult` or an override of `convert_result` (base.py:474).

**What clients give the model** [V]:
- **Claude Code gives the model only `structuredContent`** whenever a result has it, serialized as a JSON string. The text block is dropped.
  - Claude's MCP Apps quickstart (claude.com/docs/connectors/building/mcp-apps/quickstart.md, step 4, checked 2026-12-05) says: "because the tool now returns `structuredContent`, the `tool_result` Claude receives is that JSON object as a string … rather than your `content` text".
  - The Claude Code probe confirmed it. Claude Code 2.1.311 ran with `-p --output-format stream-json` against a fastmcp 4.2.7 stdio tool. The tool returned a Markdown text block and `{"code": …}` with an output schema. The model's `tool_result` was exactly the JSON object, and the Markdown's marker appeared nowhere in the transcript.
- **Tools called from an MCP App view are read the other way round.** "Claude reads the `text` blocks in a result's `content`", and it reads `structuredContent` "only when it receives no text at all from `content`" (claude.com/docs/connectors/building/mcp-apps/app-tools.md, "Return text from app tools").
- **Claude's file-download guide** asks a result that has `structuredContent` to describe the file there too (claude.com/docs/connectors/building/files.md, "List the file in the result").

**Who validates** [V]:
- The server never checks `structuredContent` against the schema. A wrong dict goes out with only a pydantic serializer warning (validation trial).
- The mcp `ClientSession` validates every non-error result against the listed schema. It raises `RuntimeError` when the content is missing or doesn't conform (mcp/client/session.py:1101-1102, :1118-1154).
- A schema that one OpenProject version violates therefore breaks the tool for SDK clients. It is not only a semver problem.

**Errors** [V]:
- A raised `ToolError` goes out as `isError` with content only. The client skips validation when `isError` is set (session.py:1101), so errors need no output shape.
- fastmcp tags a pydantic `ValidationError` raised in a tool body as `_ToolBodyError` (function_tool.py:58-115). op-mcp's own error mapping sees it first.
- `category_of` maps op-mcp's `ValidationError` (OpenProject 400/422; api/errors.py:98) and any `ValueError` to "Invalid input" (openproject_mcp/tool_errors.py:57-60). pydantic's `ValidationError` subclasses `ValueError`, so it lands there too.
- A result model that fails to build from an unexpected OpenProject response would therefore blame the caller.

**Schema details** [V]:
- **`$defs` and `$ref`.** The stored schema keeps them. `FastMCP(dereference_schemas=True)`, the default, inlines them on the wire through `DereferenceRefsMiddleware` on `tools/list` (fastmcp/server/server.py:509, :699-704; server/middleware/dereference.py:15; defs trial). Two kinds of schema keep their `$defs`, with only a root-level `$ref` resolved:
  - recursive schemas (features trial);
  - schemas whose inlined form would pass fastmcp's limits of 100,000 nodes, depth 128 or 5,000,000 characters (utilities/json_schema.py:54-56, :410-528).

  These limits are far above op-mcp's sizes, so a "no `$ref` on the wire" test stays a valid guard [I]. fastmcp's docs give the reason for inlining: VS Code Copilot and Claude Desktop don't fully support `$ref` (docs/servers/tools.mdx:221, v4.2.7).
- **Open objects.** `extra="forbid"` publishes `additionalProperties: false`. The default publishes nothing, so objects stay open (defs trial).
- **Required fields and defaults.** Fields with defaults are not `required` in serialization mode unless `json_schema_serialization_defaults_required=True`. fastmcp always sends every field (features trial). `default` keys survive `compress_schema`, for example `"default": []` (model prototype, wrapper trial).
- **The two schema modes differ.** With that setting and a `Field(exclude=True)` field, the validation-mode schema has no `required` list and lists the excluded field. The serialization-mode schema requires the other field and leaves the excluded one out (modes trial).
- **Both eras.** With object roots, both eras list the same schema and send the same payload. Key order differs, so comparisons need `sort_keys` (schema trial, rendering trial).
- **`_meta`.** On 2026-07-28 the mcp SDK stamps `io.modelcontextprotocol/serverInfo` into every result's `_meta`, and on 2025-11-25 it doesn't (mcp/server/runner.py:409-417; mcp_types/_types.py:72; rendering trial).
- **Wire types.** `structuredContent` is any JSON value in 2026-07-28 and an object in 2025-11-25 (mcp_types/_v2026_07_28/\_\_init\_\_.py:3022; mcp_types/_v2025_11_25/\_\_init\_\_.py:3123).
- **The dialect.** An output schema without `$schema` is JSON Schema 2020-12 (2026-07-28 tools.mdx:306; 2025-11-25 :207). pydantic generates 2020-12 (pydantic/json_schema.py:268). The SDK client picks its validator with `validator_for` (session.py:1175), which falls back to `Draft202012Validator` in jsonschema 4.26.
- **Upgrades.** pydantic's version policy allows "changing the format of JSON Schema references" in a minor release (pydantic docs/version-policy.md). A published schema can therefore change with a pydantic or fastmcp upgrade even when op-mcp's models don't.

**The specification** [V]:
- **The SHOULD.** Every revision since structured content arrived in 2025-06-18 says: "For backwards compatibility, a tool that returns structured content SHOULD also return the serialized JSON in a TextContent block" (2026-07-28 tools.mdx:505; 2025-11-25 :326; 2025-06-18 :300).
- **The schema.** "Servers MUST provide structured results that conform to this schema. Clients SHOULD validate" (2026-07-28 :519-520).
- **The examples.** The main output-schema example follows the SHOULD: its text block is the serialized JSON (2026-07-28 :560-579, text at :571). The 2025-11-25 and 2025-06-18 pages have only that example. Two 2026-07-28 examples pair `structuredContent` with prose:
  - the array-output example, "Found 2 users: …" (:609-627, :620), whose root is an array, a shape op-mcp rules out;
  - "Created basket bsk_a1b2c3" (:712), in the "Stateful Tools" section, which says it is "non-normative guidance for tool design" (:688-692).

  The specification does not endorse a Markdown-only text block.

**Three ways to send Markdown and `structuredContent`,** identical on the wire in both eras, are compared in D8 [V].

### What op-mcp has to map

- **Shapes** [V]:
  - 10 single-resource details;
  - 20 lists: 5 paged with `offset`, 2 first-page-only, 5 fetch-all with a safety cap and 8 unpaged reference lists;
  - 15 create/update answers, 4 of them with a rescheduling report;
  - 7 deletes, 2 of them with reports;
  - one dry-run report (`get_work_package_allowed_values`), one connection report and one file download.
- **Paging** comes in four forms in utils/paging.py:
  - `fetch_window` (:17), with an exact total;
  - `MatchingWindow` (:60), a lower bound when incomplete, `capped` at the scan limit;
  - fetch-all with `truncation_warning` (:158);
  - sprints' in-memory filter.

  The footer's "Use `offset=N`" (:154) is advice an agent acts on [V]. Claude Code's model doesn't see the footer once a tool publishes `structuredContent`. It sees `page.next_offset` (part 4) instead.
- **The HAL TypedDicts** in api/types.py are OpenProject's shapes. Every field is optional, and they differ between supported majors [V]:
  - the work-package fixtures have `_links.version` on 15/16 and `_links.targetVersions` on 17/18;
  - `materialCosts`/`overallCosts` are on 15/16 only;
  - `displayId` is only in the 17 and 18 fixtures (recorded on 17.9.10 and 18.0.1, commit 20a7738), as a string: `"38"` for work package 38 (tests/contract/fixtures/{15..18}/work_package.json);
  - custom fields are instance-specific `customFieldN` keys.

  Freezing HAL would promise nothing or break on the next major [I].
- **Links the API key can't see** [V]. OpenProject sends an "undisclosed" URN for a parent project the key can't see (tools/projects.py:94-107). op-mcp already prints "Unknown" when a link has no title (utils/formatting.py:26). A reference model with a required, non-null `id` and `name` would turn those reads into errors.
- **Size** [V/I]:
  - Today's `tools/list` is about 66.8k characters for 55 tools (measured through the in-memory client at 7bd6df5).
  - The news pilot's list schema alone is about 2.7k characters.
  - At 2–4k per tool, output schemas would add roughly 110–220k characters [I].
  - Whether a client passes output schemas to the model is not known.
  - In Claude Code the model reads the JSON dump, with every field present and absent values as `null`. That can be longer or shorter than today's Markdown [I].

### What is not known

- **Which part Claude Desktop, claude.ai and VS Code give the model** for ordinary server tools: the text, `structuredContent` or both. Claude's docs answer it only for Claude Code (through the MCP Apps quickstart) and for app tools ("What clients give the model"). If a client gives the model both, the answer's tokens roughly double [I].
- **Whether any client, Claude Code included, gives the model the output schema** and its field descriptions.
- **What OpenProject's native MCP server does.** It returns `structuredContent` but removed its output schemas in 17.8 (ADR 0001:192). Why is not known.

## Options

### The proposed contract

These parts are proposed together. Each names the alternatives weighed. The maintainers accept or amend them with D1–D9.

**1. Shape.**
- Every tool returns one op-mcp **result model**: pydantic, with op-mcp's own names. The root is always an object, never a bare list, string or `X | None`, so fastmcp never wraps it and both eras see one shape [V].
- The model is the contract. The Markdown is `render(model)`, a pure function of it. The text never holds a fact the model lacks; D4(a) would be the only exception. In Claude Code the model is all the agent sees (Context), so this rule is what keeps Claude Code's agent fully informed.
- Lists are `{items, page, notices}`. Writes return the written resource plus typed side effects (`changes`, `rescheduled`, `deleted`). Deletes with no report return `{id}`.
- Errors are unchanged: `isError`, content only, and the category prefix (versioning.md:51-53). Result models never carry errors.
- Results carry no op-mcp `_meta`. On 2026-07-28 the mcp SDK stamps `io.modelcontextprotocol/serverInfo` itself (mcp/server/runner.py:409-417) [V]. That is set upstream.

*Alternatives:*
- Freeze the HAL TypedDicts (rejected above).
- Send `structuredContent` without published schemas, as OpenProject's native server does. That contradicts decision 12.

**2. Layers.** ENGINEERING.md:35-46 has transport, gateways, services, tools and presentation, and says only the tool adapters call the other layers (:46). The proposal:
- `openproject_mcp/results/` is the contract: models only, with no logic. It imports nothing from op-mcp, so a diff here is a schema diff.
- Mappers are pure functions from the HAL TypedDicts to result models. Version differences go through `compat`, as today. Where the mappers live is D9.
- `openproject_mcp/presentation/` has one renderer per result model (`functools.singledispatch`) and the shared pieces: the paging footer from `Page`, the notices block, `yes_no` and `display_value`. utils/formatting.py and the text parts of utils/paging.py move here and are deleted at the end.
- `services/rescheduling.py` and `services/deletion.py` return models instead of text, and their renderers move to `presentation/`.
- An import test enforces three rules:
  - `results` imports nothing from op-mcp;
  - `presentation` imports only `results`;
  - the mappers import only `results`, `api.types` and `compat`.

This changes ENGINEERING.md's architecture in two ways:
- The mappers are a new step between the gateways and the tools.
- Under D8's M2, the registration wrapper, not the tool adapter, calls presentation. That contradicts ENGINEERING.md:46.

ENGINEERING.md "Architecture" and the CONTRIBUTING.md "Code layout" table (:148-161) are therefore rewritten in the infrastructure pull request.

**3. Mechanism.** How a tool sends the Markdown and `structuredContent` is D8.

**4. Base models** (model prototype, news pilot, wrapper trial) [V]:
- **`ResultModel`.** `frozen=True` and `json_schema_serialization_defaults_required=True`: every field is `required`, and absence is `null`. Never `extra="forbid"`, so objects stay open.
- **`Ref{id: int | null, name: str | null}`** is a linked resource:
  - `null` for the whole reference means none (unassigned);
  - `{id: null}` means it exists but the API key can't see it.
- **`Page{offset, count, total: int | null, total_exact: bool, next_offset: int | null, truncated: bool}`** is built from the four paging forms:
  - `total_exact=false` for an incomplete `MatchingWindow`;
  - `truncated` for the safety cap and for `capped`;
  - `next_offset` replaces "Use `offset=N`". In Claude Code it is the only paging advice the agent gets, so the name has to be clear on its own.

  Unpaged lists use `offset=0` and `total=count`.
- **`Notice{code: str, field: str | null, message: str}`** carries advice and partial results:
  - `code` is a stable snake_case string from an open set.
  - `message` is wording and is outside the contract. Claude Code's model reads it in the JSON with no Markdown around it, so each message is a complete sentence that names what to do.
  - The initial codes are proposals: `percentage_done_read_only`, `schedule_mode_not_applied`, `set_by_openproject`, `progress_unset`, `scan_capped`, `system_user`, `already_related` and `deprecated`.

**5. Conventions** (the schema review checklist; frozen with 2.0.0):

| Topic | Convention |
|---|---|
| Names | snake_case. A field matching a tool parameter has its name (`due_date`, `percentage_done`). A link is a `Ref` named after the parameter without `_id` (`status_id` → `status`). No `_links`, `_embedded`, `_type`, hrefs or camelCase. |
| Identity | `id: int` for every resource. Work packages also have `display_id: str \| null` (D6). Projects have `identifier: str` and `kind` (D6). |
| Absence | `null`, declared nullable from the start. Lists are `[]`, never `null`. "Unassigned", "not set" and "Unknown" exist only in the renderer. A field is non-null only where OpenProject 15–18 guarantee it. |
| Vocabularies | Status, type, priority, relation-type, sprint-status and role names, and notice codes, are `str` with the known values in the description, never `enum`: OpenProject or op-mcp may add values. `Literal` only for sets that can't grow (`action: "created" \| "updated"`). |
| Units | Dates are `date`. Timestamps are `datetime`, named `*_at`. Durations are hours (`float`, `*_hours`). Formattable text is its raw Markdown. |
| Version-dependent data | Nullable, with "null before OpenProject X" in the description. Version branching stays in `compat` and the mappers. |
| Custom fields | `custom_fields: list[{key, name, value: str \| null}]`, never dynamic keys. |
| Structure | No recursive models: the project tree is a flat list with `parent: Ref \| null`, and the tree exists only in the Markdown. No `dict`/`Any` fields, no `$ref` on the wire. |
| Descriptions | Every field has one. Descriptions are not part of the contract. Keep them short (size, above). |
| Banned in `results/` | `model_construct`, `field_serializer`, `model_serializer`, `PlainSerializer`, `extra="forbid"`, and `alias`, `serialization_alias` and `serialize_by_alias`. These bans keep the payload what the model validated, under the names the schema publishes, with objects open. A model with `alias="displayId"` publishes `displayId` in one schema source and sends `display_id`. The SDK client then rejects every result in both eras (alias trial). The published schema is the serialization-mode schema, which differs from the validation-mode one by design (modes trial). |
| Text-only values | `Field(exclude=True)` keeps a value out of the schema and the payload while the renderer reads it [V news pilot; modes trial]. Used only for presentation flags, and for D4 if (a) is chosen. |

**6. Tests and review.**
- **The contract test.** tests/test_tool_contract.py flips from forbidding schemas to requiring them. It checks:
  - an object root;
  - no `x-fastmcp-wrap-result`, `additionalProperties: false`, `$ref` or `title`;
  - every property is `required`, described and snake_case;
  - the return annotation is a result model with a renderer;
  - the listing is the same in both eras.

  During the migration a `PENDING` set lists the unmigrated tools. It may only shrink, and a guard fails while it is non-empty and the version is 2.0.0 or later. If D8 passes an explicit `output_schema=`, the test also compares it, without the keys op-mcp strips, with fastmcp's inference for the same annotation.
- **The snapshot.** Each tool's listed output schema is snapshotted, one file per tool, with `sort_keys=True`, and regenerated by a script. Any diff fails. It merges with #276's `tools/list` snapshot, and it also catches a schema that a fastmcp or pydantic upgrade changed.
- **Samples.** Every result model has a sample, rendered and validated with jsonschema's `Draft202012Validator` against the schema its tool lists.
- **Fixtures.** The contract fixtures for 15–18 go through the mappers, and the dumps are validated against the published schemas: every supported major must map into the frozen schema.
- **Tests through the `Client` fixture** (Context) get the SDK's validation of every result for free (session.py:1101-1154).
- **Each area's migration keeps the Markdown byte-identical,** so today's text assertions guard the move (ENGINEERING.md principle 1). Wording changes come later, because text is not breaking.
- **A schema-compatibility check** (D2) compares the snapshots with the last release tag's and fails a breaking change without `!`. It lands before the 2.0.0 release pull request; before 2.0.0 there is nothing to compare against.
- **docs/tools.md** gets an "Output" table per tool, generated from the schema. Its intro (utils/tool_docs.py:163, "markdown text meant to be read, not parsed") is rewritten.
- **`/add-tool` and the reviewer.** `/add-tool` step 5 (.claude/commands/add-tool.md:59-60, :89) and the `mcp-reviewer` checklist are rewritten to require a model, a mapper, a renderer, a sample and the snapshot.
- **#275** should report a pydantic `ValidationError` caught in the helper's wrapper as "Internal error". Arguments are validated before the wrapper runs (function_tool.py:84-115), so any such error there comes from op-mcp [I].

### Open decisions

**D1. The text block.**
- (a) One Markdown `TextContent`, rendered from the model. It matches decision 12's wording ("next to its Markdown text"). It departs from the spec's SHOULD and from the spec's main output-schema example, whose text block is the serialized JSON. Only an array-output example and a non-normative one pair `structuredContent` with prose (Context).
- (b) Markdown plus a second `TextContent` with the JSON dump. It follows the SHOULD. It roughly doubles the answer's tokens for clients that forward every block [I].
- (c) The JSON dump only, fastmcp's default. It follows the SHOULD, but drops the Markdown that op-mcp's answers, skill and tests are built on.

For Claude Code the three options are the same: its model reads only `structuredContent` (Claude Code probe). The choice matters only for clients that read the text: app tools in Claude, and perhaps Claude Desktop and claude.ai for ordinary tools.

Semver: none for any of them, because the text is outside the contract (versioning.md:65-68).

**D2. Semver rules for output schemas** (versioning.md:54-55 today: any change is breaking).
- (a) A structural rule: *every payload valid under the new schema is valid under the previous release's schema.* Then:
  - **Breaking:**
    - removing or renaming a field;
    - changing a field's type, unit or meaning;
    - making a non-null field nullable;
    - adding a value to an `enum`;
    - removing or repurposing a notice code;
    - changing the root shape;
    - moving a fact from `structuredContent` to the text only.

    These apply to the shared `Page`, `Ref` and `Notice` too.
  - **Not breaking:**
    - a new field: objects are open, so a client validating against a cached listing still accepts the result;
    - making a nullable field non-null;
    - a new notice code or a new value in a string vocabulary;
    - descriptions;
    - everything about the text.
  - The compatibility check (part 6) applies the structural part. Changes of meaning and unit are caught in review.
- (b) Keep "any change is breaking". It is simple, but every added field needs a major, which pushes 2.0 to publish more than agents need.
- (c) Judge each change in review, with no written rule.

Semver: (a) loosens the current rule for additions. That changes what versioning.md covers, which is why it is in this record.

**D3. Shared `Page`, `Ref` and `Notice`, or per tool.**
- (a) Shared and frozen in 2.0: one shape for agents to learn and for review. A breaking change to one of them is a major change for every tool that uses it. Additions stay minor under D2(a).
- (b) A paging, reference and notice model per tool. Changes stay local, but there are about 20 list shapes to learn and review.

On the wire the two look alike: shared types are inlined into each tool's schema (defs trial), so (a) costs no extra size over (b) [V/I].

**D4. `download_attachment`'s file text** (up to `max_inline_chars`, default 50,000; tools/attachments.py:135-141).
- (a) Metadata in `structuredContent` (`attachment`, `saved_to`, `text_included`, `truncated`). The text is only in the Markdown, through `Field(exclude=True)` [V news pilot]. Nothing is duplicated. It is the one exception to "the text holds nothing the model lacks". **In Claude Code the model never receives the file's text**: `Field(exclude=True)` removes it from the payload (modes trial), and Claude Code drops the Markdown (Claude Code probe).
- (b) The text in `structuredContent` too, as a nullable field next to the metadata. It is duplicated on the wire, up to 50,000 characters or more. Claude Code drops the text block, so its model reads the text once. Clients that forward every block read it twice [I].
- (c) The text as a second content block (an embedded text resource). This is the cleanest MCP shape, but which clients show it is unknown. Claude Code dropped the text block of a result that had `structuredContent` (Claude Code probe), so it may drop this block too [I]. ADR 0001 gap 3.16 plans content-based transfer for 2.2.

Under (b), a later move to (c) removes a field, which is breaking under D2(a). Under (a), moving the text between the Markdown and a content block is not a schema change.

**D5. Order against #274 and #276.**
- (a) Sequenced: each area's #277 pull request follows that area's #274 conversion, which also moves its tests onto the `Client` fixture. Bodies are rewritten twice, never at the same time. The #277 pull request is a pure contract change.
- (b) Together: one pull request per area does both. It halves the touches, but it mixes a behaviour-preserving refactor with a contract change (ENGINEERING.md principles 1 and 3).
- (c) Incremental now: every area goes through today's shim (server.py:115-131) ahead of #274. Work starts at once, but each body and its tests are touched twice.
- (d) Hybrid: the infrastructure and a **news** pilot now, through the shim, and the other areas as in (a). The infrastructure has no tool publish a schema, so nothing is frozen.
  - News has 5 tools: a paged list, a detail, create, update and delete. Its formatters are already separate (utils/formatting.py:457-569) [V].
  - The pilot measures what Claude Desktop and claude.ai give the model, how Claude Code's answers do with the JSON in place of the Markdown, and the size of `tools/list`. It does so before the conventions are applied to 50 more tools.
  - Its cost: news is touched twice, once more by #274.
  - Its schemas can still change until 2.0.0, because nothing is released from `main` before then (ADR 0001, decision 2).

Proposed pull requests after the infrastructure and the pilot [I], in order:
1. versions + connection;
2. attachments (after D4);
3. time entries;
4. users + memberships;
5. work-package reads + hierarchy;
6. sprints;
7. work-package reference lists + activities;
8. work-package writes and reports;
9. relations;
10. projects;
11. a closing pull request that empties `PENDING`, deletes utils/formatting.py and adds the compatibility check.

**D6. Work-package identifiers and projects.** #270 is done, so the project identity is known.
- (a) Freeze now:
  - **Work packages** get `id: int` and `display_id: str | null`.
    - `displayId` is absent from the recorded 15 and 16 responses. It is `"38"` for work package 38 in the 17.9.10 and 18.0.1 ones [V].
    - Two things are not checked [I]: whether 17 releases from before semantic IDs (17.4/17.5, ADR 0001:273) send it, and whether it carries a semantic ID such as `"PROJ-42"` where an instance uses them.
    - Until they are checked, the description says "null where OpenProject doesn't send it", not a version.
  - **Projects** get `id`, `identifier` and `kind: str`: `"project"`, `"program"` or `"portfolio"`, always `"project"` before 17.
  - **References** keep the name `project`, matching the `project_id` parameter, whatever the kind.
- (b) Hold the work-package schemas until #283 (semantic IDs as input) lands. #283 changes inputs only, so the output gains nothing by waiting.
- (c) Leave `display_id` out of 2.0 and add it later; under D2(a) that is minor.

**D7. Commit type.**
- (a) `feat(<area>)` for each area. A schema on a tool that had none is additive under D2(a) and the note in tests/test_tool_contract.py:7-8; versioning.md does not say so today. The infrastructure is `refactor`, because nothing visible changes, and the versioning.md rules are `docs(versioning)`. 2.0.0 is a major anyway, through other `!` commits.
- (b) `feat(<area>)!`. This lists each area under "Breaking" in the CHANGELOG, though nothing an existing client relies on breaks.

Either way, each area's migration is visible in Claude Code: its model reads the JSON there instead of the Markdown. That is a change of the text, which is outside the contract, and the CHANGELOG entry says so.

**D8. The mechanism** that sends the Markdown and `structuredContent`. All three are identical on the wire in both eras [V]:

| | How | Checked |
|---|---|---|
| **M1** | A `FunctionTool` subclass overrides `convert_result` to return `ToolResult(content=render(m), structured_content=m.model_dump(mode="json"))`. The schema is inferred from the body's annotation. | rendering trial, news pilot, through today's registration shim (server.py:115-131) |
| **M2** | The registration helper's `functools.wraps` wrapper calls the body, renders the model and returns that `ToolResult`. fastmcp still infers the schema from the body's annotation through `__wrapped__`. | wraps trial: same output and parameter schemas in both eras, Markdown and `structuredContent` returned unchanged. wrapper trial, with an explicit schema: `mypy --strict` clean, `Example:` section kept, the SDK client validates the result |
| **M3** | The body returns `ToolResult` itself, with an explicit `output_schema=`. | rendering trial |

The documentation for each [V]:
- fastmcp documents `ToolResult`, an explicit `output_schema`, and "a wrapper decorator that returns `ToolResult`" for reusable custom serialization (docs/servers/tools.mdx:712-830, v4.2.7). Its example is M2: a `@wraps(fn)` wrapper around a body annotated with the data type (examples/custom_tool_serializer_decorator.py:20-34 at v4.2.7).
- `convert_result` is a public method on `Tool`, listed only in the generated API reference. Overriding it is not documented.
- fastmcp's contract covers "public methods and documented behavior", and minor releases "may include deliberate breaking changes" (docs/development/releases.mdx, v4.2.7).

- **M1.** It was the choice of all three designs and both judges, made before #274's wrapper existed, and it works today through the shim. It relies on overriding a method whose override isn't documented. A renderer failure runs after #274's wrapper, so only the middleware backstop catches it [V news pilot: the failure surfaced with no category before a backstop existed].
- **M2.** #274's wrapper maps errors (Context), so rendering in the same wrapper puts model construction and rendering inside the error mapping. In the wrapper trial, a model that failed to build and a missing renderer both came back as `isError` with the wrapper's category [V]. It follows fastmcp's documented wrapper pattern. It keeps fastmcp's inference as the one schema source, and #274's `Area.tool` already leaves inference on for non-`str` tools. The helper also checks at registration that the return annotation is a result model with a renderer. It needs ENGINEERING.md:46 rewritten (part 2).
- **M3.** All 55 bodies build `ToolResult` themselves, and the schema is written per tool.

*A separate choice, open under any mechanism: an op-mcp `output_schema_of(model)`* that passes an explicit `output_schema=` without the `default` keys fastmcp keeps (Context).
- Its cost is a second schema source that has to match fastmcp's inference:
  - `json_schema(mode="serialization", by_alias=False)`;
  - the private `_ToolOutputSchemaGenerator`'s per-model `serialize_by_alias`;
  - `compress_schema(prune_titles=True)`, a utility listed only in the generated API reference.

  pydantic's `TypeAdapter.json_schema` uses aliases by default, so a copy that misses `by_alias=False` publishes names the payload doesn't use (alias trial).
- The contract test then compares the two (part 6).
- Without it, the `default` keys stay on the wire. In JSON Schema, `default` is an annotation that doesn't change what validates [I].

**D9. Where the mappers live.**
- (a) A new package, `openproject_mcp/mapping/`, which imports `results`, `api.types` and `compat`.
- (b) In `services/<area>.py`. There is no new package, but the services then mix domain logic with HAL projection. ADR 0001 gap 3.10 already notes that what a service is is unclear.
- (c) Next to the models in `results/`. The contract package then holds HAL knowledge, so a mapping fix looks like a contract change in review.

### Technologies this depends on

| Component | Version today | Latest | Declared range | Support horizon / end of life | Alternatives |
|---|---|---|---|---|---|
| fastmcp: `ToolResult`, `output_schema=`, inference through `__wrapped__`, `FunctionTool.from_function`, `dereference_schemas` | 4.2.7 (uv.lock:746-747), a metapackage over fastmcp-slim[client,server] 4.2.7 (uv.lock:758-759; fastmcp METADATA:22) | 4.2.7, 2026-12-04; 3.4.13 the same day (PyPI, GitHub releases) | `>=4.2.7,<5` (pyproject.toml:27); cap reviewed in #278 | 4.x and 3.x supported, 2.x not; no end-of-life dates (SECURITY.md). Minors may break deliberately; the contract covers public methods and documented behaviour (docs/development/releases.mdx, v4.2.7). `compress_schema` (only for D8's `output_schema_of`) is a utility listed only in the generated API reference | M1 (`convert_result` override), M3; MCPServer from mcp 2.x (ADR 0001 §2, "Not now") |
| mcp: `ClientSession` result validation, the `serverInfo` stamp; mcp-types: the wire types | mcp 2.3.0 (uv.lock:1105-1106); mcp-types 2.3.0 (uv.lock:1130-1131), released in lockstep, each mcp requiring the matching mcp-types (mcp METADATA:28) | 2.3.0, 2026-10-02 (PyPI) | mcp `>=2.3,<3` (pyproject.toml:28); cap reviewed in #278 | Semantic versioning: breaking changes to the public API only in a major. 2.x (`main`) gets features and fixes; 1.x gets critical and security fixes only; only the newest release of each line is fixed (python-sdk VERSIONING.md and SECURITY.md at tag v2.3.0, checked 2026-12-05) | none for the wire types |
| pydantic: result models and their JSON Schema | 2.14.4, pydantic-core 2.50.5 (uv.lock:1690-1711) | 2.14.4, 2026-11-19 (PyPI) | `>=2.14,<3` (pyproject.toml:31); cap reviewed in #278 | V2: no intentional breaking changes in minors, but JSON Schema reference formats may change; no V3 release or date (docs/version-policy.md; PyPI has no 3.x). 1.10.27 still shipped 2026-10-29 | dataclasses or TypedDicts (fastmcp infers schemas from them too: schema trial), with no validation on construction; msgspec, which fastmcp doesn't use [I] |
| jsonschema (proposed as a declared dev dependency) | 4.26.0 (uv.lock:966-967), locked through mcp (`jsonschema>=4.20.0`, mcp METADATA:27) and fastmcp-slim's `server` extra (METADATA:72), which fastmcp requires | 4.26.0, 2026-01-07 (PyPI) | not declared; proposed `jsonschema>=4.26` in the `dev` extra, no cap, as for the other dev tools except ruff | only the latest release is supported (jsonschema SECURITY.md); 4.x since 2021-09-29 | rely on the SDK client's validation in `Client` tests only (checks only the calls that run); fastjsonschema; pydantic validation (checks the model, not the published schema) |
| JSON Schema dialect of the output schemas | 2020-12, with no `$schema` published | 2020-12 is the current version (json-schema.org/specification, checked 2026-12-05) | set by the MCP specification: 2020-12 when a schema has no `$schema` (2026-07-28 tools.mdx:306; 2025-11-25 :207) | follows the specification revision | pydantic generates 2020-12 (pydantic/json_schema.py:268); the SDK client validates with `Draft202012Validator` (session.py:1175); the sample tests use the same validator |
| MCP specification | serves 2024-11-05 to 2025-11-25 through `initialize`, and 2026-07-28 (versioning.md:110-112) | 2026-07-28, the "current" revision; a `draft` exists (docs/docs/2026-07-28/learn/versioning.mdx:27 at e1effa0222, 2026-12-03; checked 2026-12-05) | set upstream (versioning.md:128-133) | the revisions op-mcp serves are set by the mcp SDK (versioning.md:128-133) | — |

No new runtime dependency and no new cap. The caps it keeps (fastmcp `<5`, mcp `<3`, pydantic `<3`) are reviewed in #278 in 2027-07.

## Recommendation

The proposed contract (parts 1, 2, 4, 5 and 6), and:

- **D1 (a): Markdown only.** For Claude Code the choice makes no difference, because its model reads only `structuredContent` (Claude Code probe). For clients that read the text, the Markdown is what op-mcp's answers, skill and tests are built on. (b) would double those clients' tokens, and (c) would drop the Markdown. State the departure from the SHOULD in versioning.md. Measure in the news pilot what Claude Desktop and claude.ai give the model, and whether Claude Code's answers are as good with the JSON as they were with the Markdown. A client that shows only `structuredContent` loses presentation, not facts, as long as D4 is not (a).
- **D2 (a):** the structural rule and the lists, written into versioning.md, with the compatibility check from 2.0.0 on.
- **D3 (a):** shared `Page`, `Ref` and `Notice`, kept minimal. Agents learn one shape, and D2(a) still allows additions.
- **D4 (b): the text in `structuredContent` too.** Under (a), Claude Code's agent never receives a downloaded file's text. Under (b) the duplicate costs Claude Code nothing, since it drops the text block. Claude's file-download guide also asks for the file to be described in `structuredContent`. (c) is unverified in every client. Revisit with gap 3.16 in 2.2.
- **D5 (d):** the infrastructure and the news pilot now. The other areas come each right after their #274 conversion, never on the same area at the same time. The `Client` fixture arrives with #274, so the test churn is paid once [I].
- **D6 (a): freeze now.** `displayId` is in the recorded 17.9.10 and 18.0.1 responses, and #270 has fixed the project kinds. Check with #283, before 2.0.0, which 17 releases send `displayId` and that it carries semantic IDs, and settle its description then. A schema with `display_id` from the start serves #283 without a later change.
- **D7 (a):** `feat(<area>)`, and `refactor` for the infrastructure.
- **D8: M2, with fastmcp's inference and no `output_schema_of`.**
  - Model construction and rendering fall inside #274's error mapping.
  - It is fastmcp's documented wrapper pattern.
  - There is one schema source.
  - The `default` keys stay on the wire unless the pilot shows they matter.
- **D9 (a):** a `mapping/` package, so a diff in `results/` is always a contract change and a mapping fix never looks like one.

**Effort** [I]:
- The three designs estimate 23–37 person-days for the whole of #277.
- The recommendation is about 25–33, and less where #274 has already moved an area's tests onto the client.
- ADR 0001 decision 12 estimated 3–4 days of infrastructure plus 0.25–0.5 day per tool, about 17–31.5 days.
- The difference is the snapshot and compatibility tooling, the docs, and the larger work-package and report areas.

## Decision

Taken by the maintainers on 2026-12-06: **the recommendation is accepted as a whole**, with no differences.

- **The proposed contract**, parts 1, 2, 4, 5 and 6: result models with an object root and the Markdown rendered from them; the `results/`, mapping and `presentation/` layers with their import rules; the shared base models; the conventions table as the schema review checklist; the tests and review.
- **D1 (a):** one Markdown text block, rendered from the model. versioning.md states the departure from the specification's SHOULD.
- **D2 (a):** the structural semver rule for output schemas and its lists, written into versioning.md, with the compatibility check from 2.0.0 on.
- **D3 (a):** shared `Page`, `Ref` and `Notice`, kept minimal.
- **D4 (b):** `download_attachment`'s file text goes in `structuredContent` too, as a nullable field next to the metadata.
- **D5 (d):** the infrastructure and the news pilot now; every other area right after its #274 conversion, never on the same area at the same time.
- **D6 (a):** freeze now: `display_id: str | null` on work packages, and `identifier` and `kind` on projects. Which 17 releases send `displayId`, and whether it carries semantic IDs, is checked with #283 before 2.0.0.
- **D7 (a):** `feat(<area>)` per area, `refactor` for the infrastructure, `docs(versioning)` for the rules.
- **D8: M2.** The registration helper's wrapper renders the model and returns the `ToolResult`. fastmcp's inference is the one schema source, with no `output_schema_of`.
- **D9 (a):** the mappers live in a new `openproject_mcp/mapping/` package.

## Consequences

The recommendation was accepted as a whole (Decision):

- **Work** (filed as issues in the 2.0.0 milestone; #277 tracks the area migrations):
  - **The structured-output infrastructure:**
    - `results/`, `mapping/` and `presentation/`;
    - the rendering wrapper in today's shim, then in #274's `Area.tool`;
    - the contract test with `PENDING` = all 55 tools, and the snapshot and its script;
    - `jsonschema` in the dev extra;
    - the docs "Output" table, `/add-tool` and the `mcp-reviewer` checklist;
    - the rewrite of ENGINEERING.md "Architecture" (the layers, the mappers, who calls presentation) and of CONTRIBUTING.md's "Code layout" table;
    - the removal of the two unused formatters.
  - The news pilot, then one pull request per area as in D5.
  - The skill's references, wherever they rely on the answer text, such as "The pagination footer gives the total" (plugins/op-mcp/skills/openproject-project-management/references/requests.md:93). Each area's pull request rewrites them in terms of the result's fields, because Claude Code's agent sees those, not the footer.
  - The versioning.md rules (D2) and the text-block note (D1).
  - The schema-compatibility check, before the 2.0.0 release pull request.
  - In #275: a pydantic `ValidationError` raised while building a result, and a missing renderer, report "Internal error", with tests.
  - A size check on `tools/list` with the output schemas, next to the budget planned for 2.1 (ADR 0001 gap 3.15).
- **Rules out:**
  - HAL in the output;
  - `enum` for vocabularies OpenProject owns;
  - recursive result models;
  - `additionalProperties: false` on results;
  - aliases in result models;
  - free text an agent must parse to act.
- **Semver:**
  - Publishing a schema on a tool is additive.
  - From 2.0.0 on, a change to a published schema is judged by D2.
  - Every field published in 2.0 is kept until 3.0, so publish what agents need and no more: adding later is minor, removing is major.
  - The switch from Markdown to JSON that Claude Code's agent sees is a change of text, so it is not breaking. Each area's CHANGELOG entry says so.
- **Version caps:** none set. fastmcp `<5`, mcp `<3` and pydantic `<3` are kept and reviewed in #278 (2027-07).
- **Signals that this is wrong before the revisit:**
  - Claude Code's answers get worse with the JSON than they were with the Markdown, in the pilot or in the release-candidate tests (ADR 0001 §5).
  - Claude Desktop or claude.ai give the model only `structuredContent` and answers get worse, or a client doubles every answer's tokens.
  - An SDK client raises "Invalid structured content" in the integration matrix on a supported OpenProject major.
  - `tools/list` with output schemas outgrows what clients accept.
  - A fastmcp or pydantic upgrade changes the snapshot without an op-mcp change more than once in a review period.

## Still unverified

- **Clients.**
  - Which part Claude Desktop, claude.ai and VS Code give the model for ordinary server tools: the text, `structuredContent` or both.
  - Whether any client sends output schemas to the model.
  - Claude Code's behaviour is checked on 2.1.311 only. Its own MCP documentation (code.claude.com/docs/en/mcp) doesn't state it; the MCP Apps quickstart does.
- **Content blocks in Claude Code.** Whether Claude Code drops a second content block, such as an embedded resource, when a result has `structuredContent` (D4(c)).
- **M2 at full scale.** The wraps and wrapper trials used small servers, not op-mcp's shim or #274's helper. The news pilot used M1.
- **`display_id`.** Which 17 releases send `displayId`, and whether it carries semantic IDs such as "PROJ-42" (D6).
- **Size.** The 110–220k-character estimate for 55 output schemas extrapolates from one pilot schema. How long the JSON that Claude Code's agent reads is, against today's Markdown, is not measured.
- **OpenProject 18 and undisclosed links.** The "undisclosed" URN is checked on 15–17 only (tools/projects.py:98).
- **Display values in `changes`.** Whether `FieldChange.before`/`after` are display strings or typed values is left to the work-package writes pull request.
- **Estimates.** Every person-day figure.
