# ADR 0004: Render-only hidden fields

- **Status:** Accepted, 2026-12-06. The decisions are in [Decision](#decision).
- **Issue:** [#338](https://github.com/LS-Instruments/op-mcp/issues/338)
- **Revisit:** 2027-07, with ADR 0002 ([#317](https://github.com/LS-Instruments/op-mcp/issues/317)). Revisit earlier if any of these happens:
  - an area's migration needs a hidden value of a kind D1 doesn't allow;
  - a hidden value turns up in a published schema or in `structuredContent`;
  - #277's closing pull request merges, which ends the byte-identical rule (D3);
  - pydantic changes what `Field(exclude=True)` does to the dump or to the serialization-mode schema.
- **Scope:** which values a result model may hold that the Markdown reads but the output schema and `structuredContent` leave out, what is guaranteed about them, how long they are allowed, and how this amends [ADR 0002](0002-output-contract.md). Everything else in ADR 0002 stands.

## Context

### What ADR 0002 says

ADR 0002 is accepted (2026-12-06, every recommendation). Five places bear on this record. Line numbers are those of docs/adr/0002-output-contract.md at a5f2784 [V]:

- **Part 1, "Shape"** (:166): "The model is the contract. The Markdown is `render(model)`, a pure function of it. The text never holds a fact the model lacks; D4(a) would be the only exception."
- **Part 2, "Layers"** (:176): "`openproject_mcp/results/` is the contract: models only, with no logic. It imports nothing from op-mcp, so a diff here is a schema diff."
- **Part 5, the conventions table**, row "Names" (:213): "No `_links`, `_embedded`, `_type`, hrefs or camelCase."
- **Part 5, row "Text-only values"** (:223): "`Field(exclude=True)` keeps a value out of the schema and the payload while the renderer reads it [V news pilot; modes trial]. Used only for presentation flags, and for D4 if (a) is chosen."
  - D4 was decided as (b) (:409), so the row's second case never applies. Only presentation flags are left.
- **Part 6** (:238): "Each area's migration keeps the Markdown byte-identical, so today's text assertions guard the move (ENGINEERING.md principle 1). Wording changes come later, because text is not breaking."

ADR 0002's D1 (:246-253) keeps the text outside the contract, and D2 (:255-277) judges a change by the schema and the payload alone. Two accepted recommendations repeat parts 1 and 2: D1's "A client that shows only `structuredContent` loses presentation, not facts, as long as D4 is not (a)" (:381), and D9's "so a diff in `results/` is always a contract change" (:393). docs/versioning.md repeats part 1 as "the text holds no fact the structured content lacks" (docs/versioning.md:136-139 at a5f2784), and ENGINEERING.md as "The text holds no fact the model lacks, because some clients give the model only the JSON" (ENGINEERING.md:53-55) [V].

### Why byte-identical Markdown needs values the schema doesn't publish

The Markdown that #277 must keep is today's: utils/formatting.py and the tools' own lines print what OpenProject sent, as it sent it. A result model with only the published fields can't always rebuild that text [V, from the news pilot]:

- **Hrefs.** The detail prints `[Project](<href>)` with the project link's href. ADR 0002 keeps hrefs out of the payload (the "Names" row) and keeps the ID in a `Ref`. An ID can't rebuild every href:
  - a news entry in a program or portfolio (OpenProject 17+) links to `/api/v3/programs/N` or `/api/v3/portfolios/N`, and `Ref` doesn't hold the kind (ADR 0002, D6: references keep the name `project` whatever the kind);
  - an OpenProject served under a sub-path such as `/op` puts that prefix on every href, and the result model doesn't know the base URL.
- **Link titles.** The text names a project or author by the link's title. For an undisclosed project the payload has `Ref(id=null, name=null)` (mapping/base.py:22-41 on the #319 branch), while today's text prints the title OpenProject sent with the undisclosed URN. An empty title is a null `name` in the `Ref` (mapping/base.py:41), while today's text prints it empty.
- **Raw text.** The text prints `createdAt` as sent, cut at the fraction: "10:30:45" of `…T10:30:45.123Z`, but "10:30:45Z" of `…T10:30:45Z` and "10:30:45+00:00" of `…T10:30:45+00:00` (presentation/news.py:35-47 on the #319 branch). The payload's `created_at: datetime` keeps whether there was a non-zero fraction, but not every form: `….000Z`, `…Z` and `…+00:00` parse to the same datetime and dump as `…T10:30:45Z`, so a renderer working from `created_at` can't always print today's text (datetime trial, the locked pydantic 2.14.4 on Python 3.14) [V]. An empty `createdAt` prints as it is (empty), while `created_at` is null for it.
- **Values the call gave.** `create_news` printed the first 100 characters of the summary *the call gave*, not of the summary OpenProject returned.

### What #319 does

The news pilot, branch `feat/319-news-structured-output` at 47e8136 (local; not yet on GitHub when this was drafted), adds hidden fields (`Field(exclude=True)`) [V]:

| Field | Model | Kind | Where |
|---|---|---|---|
| `self_link`, `project_link`, `author_link`: `SentLink \| None` | `NewsItem` (and so `NewsEntry`, `CreatedNews`, `UpdatedNews`) | links as OpenProject sent them: `href`, `title` | results/news.py:35-46 |
| `created_at_text: str \| None` | `NewsItem` | `createdAt` as sent | results/news.py:47-50 |
| `summary_given: str` | `CreatedNews` | the summary the call gave | results/news.py:72-76 |
| `summary_changed: bool` | `UpdatedNews` | a presentation flag | results/news.py:82-86 |

- `SentLink(href, title)` is a `ResultModel` in results/base.py:51-66, whose docstring says it is only ever in a hidden field.
- The mapper fills the hidden fields: the links and `created_at_text` (mapping/news.py:34-58), `summary_given` and `summary_changed` (:88-97). The tools pass the two call values to the mapper as keyword arguments (tools/news.py:125, :189).
- Only the renderers read them (presentation/news.py:30-47, :58-60, :77-88, :98, :106).
- Tests: tests/test_results.py:65-71 (`test_a_sent_link_is_only_in_a_hidden_field`); tests/test_news_tools.py:280-305 (the dump has the published keys only); tests/test_news_tools.py:396-408 (`test_the_text_prints_what_openproject_sent`, over the `AS_SENT` cases at :366-393: program, portfolio and sub-path hrefs, an undisclosed project, empty titles, an empty time, times without milliseconds); tests/test_news_tools.py:419-450 (`test_where_the_text_still_differs`: the JSON OpenProject doesn't send).
- The output schemas and `structuredContent` are unchanged: none of the hidden names appears in the `tools/list` snapshot (tests/snapshots/tools_list.json) [V].

`summary_changed` is a presentation flag, which part 5 allows. The other three kinds are not. The #319 review found the code and ADR 0002 disagree.

### The maintainers' decision on #277

On 2026-12-06 the maintainers decided ([#277 comment](https://github.com/LS-Instruments/op-mcp/issues/277#issuecomment-7448713806)) [V]:

> Decision: a result model may carry the hrefs its Markdown shows as hidden fields (`Field(exclude=True)`), used only by the renderer. This widens ADR 0002's "Text-only values" row, which allowed hidden values only for presentation flags, to the hrefs the text prints. The other rule stands: each area's migration keeps its Markdown byte-identical.
>
> Neither the output schema nor `structuredContent` changes, so this doesn't touch the semver contract and needs no new record. It applies to every area in this checklist.

The comment names hrefs only. #338 records it with "the hrefs and link titles OpenProject sent and the raw text the Markdown shows". An accepted record isn't rewritten (docs/adr/README.md; CONTRIBUTING.md, "Architecture decisions", step 5), so #338 asks for this record, which amends ADR 0002 the way [ADR 0003](0003-output-schema-corrections.md) amended its D2.

### What pydantic and fastmcp do with `Field(exclude=True)`

Run against the locked pydantic 2.14.4, pydantic-core 2.50.5 (uv.lock:1692-1693, :1712-1713) and fastmcp 4.2.7 (uv.lock:746-747), on Python 3.14, with a model shaped like `ResultModel` (`frozen=True`, `json_schema_serialization_defaults_required=True`) and a hidden `SentLink`-like field (exclude trial, not in the repository) [V]:

1. `model_dump()`, `model_dump(mode="json")` and `model_dump_json()` leave the field out, nested in a list too.
2. `model_dump(include={...})` naming the field doesn't bring it back.
3. `model_json_schema(mode="serialization")` leaves the field out, and its nested model leaves no `$defs` entry. The source is `GenerateJsonSchema.field_is_present`, which in serialization mode returns `not field.get('serialization_exclude') and not field.get('init_only')` (pydantic/json_schema.py:1910-1913). pydantic documents the flag as "Whether to exclude the field from the model serialization" (pydantic/fields.py:125).
4. `model_json_schema(mode="validation")` lists the field. A hidden field without a default, as in #319, is also in its `required` list; one with a default isn't (exclude trial, and a re-check with `flag: bool = Field(default=False, exclude=True)`). ADR 0002's modes trial (:104) found the field listed and no `required` list.
5. fastmcp infers the output schema with `json_schema(mode="serialization", by_alias=False, schema_generator=_ToolOutputSchemaGenerator)` (fastmcp/tools/function_parsing.py:466-471). That generator overrides only `model_schema` and `dataclass_schema`, for aliases (:179-202), not `field_is_present`. Through fastmcp's in-memory `Client`, the listed output schema and `structuredContent` both lack the field, and the text block (fastmcp's JSON dump when no renderer runs) lacks it too.
6. The renderer reads it as an ordinary attribute.
7. A hidden field without a default is required by the constructor, so **a model can't be rebuilt from its own payload**: `Model.model_validate(m.model_dump(mode="json"))` fails on every hidden field.
8. Equality and `repr` include hidden fields: two results with the same payload and different hidden values are not equal.

The alternative, `PrivateAttr` (private-attribute trial, same versions) [V]: the constructor silently ignores `_href=...`, the attribute can be set after construction even on a frozen model, it isn't validated (an `int` is accepted for `str | None`), and it is absent from both schema modes. Equality includes it.

No technology is adopted. The options keep and rely on pydantic and fastmcp as ADR 0002 evaluated them (table below).

## Options

The open choices are D1–D4. Under every option, the hidden values change neither an output schema nor `structuredContent` (fact 5), so none of them has a semver impact under ADR 0002, D2, or needs the exception of ADR 0003; the text stays outside the contract (docs/versioning.md:78-83) [V]. Where an option has a semver consequence it is noted.

### D1. What may be hidden

- **(a) Presentation flags only**, as ADR 0002 part 5 says.
  - #319 can't keep its Markdown byte-identical for a program's or portfolio's href, a sub-path, an undisclosed project, an empty title or some forms of `createdAt`. Part 6 forbids the change during the migration, so each case would either wait for #277's end or be broken until then.
  - The maintainers' #277 decision is not recorded.
- **(b) The #277 decision as worded: presentation flags and the hrefs the Markdown prints.**
  - Covers the program, portfolio and sub-path hrefs.
  - Doesn't cover link titles (the undisclosed project), `created_at_text` or `summary_given`. #319 would drop those, and the news text would change for an undisclosed project, an empty link title, an empty `createdAt`, a `createdAt` whose form the datetime doesn't keep (`.000Z` against `Z`, `+00:00` against `Z`) and `create_news`'s summary [I].
- **(c) A closed list of kinds (what #319 does).** A result model may hide only:
  1. a **presentation flag**: a fact about the call that changes the layout, such as `summary_changed`;
  2. a **value OpenProject sent, in the form it sent it**, where the Markdown prints that form: a link's href or title (`SentLink`), or a raw string such as `createdAt` (`created_at_text`);
  3. a **value the call gave** that the Markdown echoes, such as `summary_given`.

  With one condition: a hidden value adds no fact an agent needs that the payload lacks. The payload carries the same fact in its own form: a `Ref` for an href or title, `created_at` for `created_at_text`, the call's own arguments for a value the call gave.
  - What the condition counts as not needed [I]: where a resource sits in OpenProject's API, that is the href's path and any sub-path prefix such as `/op`. The payload has no href or URL at all (results/news.py:18-58), so these are only in the hidden links. An agent addresses resources by ID through op-mcp's tools, never by API path, and the prefix is the server's configuration, not a fact about the entry.
  - One known exception [I]: a program's or portfolio's href says the workspace's kind, which the payload's `Ref` doesn't (ADR 0002, D6 keeps the reference named `project` whatever the kind). An agent can ask `get_project`. The condition makes such a case visible in review rather than forbidding it.
  - A possible second exception [I]: an href that doesn't end in an ID maps to `Ref(id=null, …)` (mapping/base.py:15-19, :41), while the hidden href still names the resource. The news links OpenProject sends end in an ID or are the undisclosed URN, so it doesn't arise there; another area would show it in review.
- **(d) Any input the renderer needs.** Simplest to apply, but nothing bounds it.
  - A result model could grow a second, unreviewed set of facts that Claude Code's agent never sees, because Claude Code gives the model only `structuredContent` (ADR 0002, :79-81).
  - Part 1's "text never holds a fact the model lacks" would hold only in letter.
- **(e) As (c), and publish the facts it would otherwise hide.** The workspace kind becomes a published field, for example a nullable `kind` on the reference of a workspace, so the exception of (c) goes away.
  - It doesn't replace hiding: a sub-path prefix, an undisclosed project's title, the form of `createdAt` and the summary the call gave are forms, not facts, and byte-identical text still needs them hidden.
  - It changes the shared `Ref` that ADR 0002, D3 keeps minimal and frozen in 2.0 (:280), or adds a field next to it, and it is more schema for every agent to read for a fact `get_project` already gives.
  - Semver: additive, so minor under ADR 0002, D2 (a) (:268), before or after 2.0.0; before 2.0.0 nothing is frozen (:300). It can therefore also come later, on its own, if agents turn out to need the kind.

Consequences, by topic:
- **Schema and payload:** unchanged under every option (fact 5).
- **Semver:** none for the hidden values. Two moves *across* the line are judged by ADR 0002, D2: making a hidden field visible adds a field (not breaking under D2 (a)); hiding a published field removes one (breaking). Neither is an ADR 0003 correction.
- **Tests:** D2 below.
- **Reviewers:** under (c) and (e), each hidden field names its kind, and the reviewer checks the condition. Under (d) there is nothing to check.
- **End state:** D3.

### D2. The guarantees, and what enforces them

**The guarantees** proposed under every D1 option except (a), which needs only the first two:

- **G1. Never in an output schema.** A hidden value is a field declared `Field(exclude=True)`. No other way of hiding is used in `results/` (no `PrivateAttr`, no `exclude_if`).
- **G2. Never in `structuredContent`,** at any depth.
- **G3. Only `presentation/` reads them.** Tools, services and mappers never branch on a hidden value.
- **G4. The mapper fills them.** A tool passes a call's value to the mapper as a keyword argument (tools/news.py:125) and never builds a result model with hidden values itself. A hidden field has no default, so a mapper that forgets one fails when the model is built ("Internal error" through #275) and in the tests, instead of printing a default silently.
- **G5. Their types never fail a call.** A hidden value is typed as loosely as OpenProject may send it (`str | None`, `SentLink | None`), so it can't make a result fail to build when the published fields are valid [I].
- **G6. Their description ends with "Not sent."** (the #319 convention), so a reader of `results/` sees which fields aren't published.

**How a value is hidden:**
- **(a) `Field(exclude=True)` on the result model** (#319). Validated on construction, filled through the constructor, out of the dump and the serialization-mode schema (facts 1-5). Costs: `results/` is no longer purely the contract (part 2's "a diff here is a schema diff"), a model can't be rebuilt from its payload (fact 7), and equality includes hidden values (fact 8).
- **(b) `PrivateAttr`.** Out of both schema modes. But the mapper has to set it after building a frozen model, the constructor silently drops it, and nothing validates it.
- **(c) A render-only sidecar** next to the result model, with the renderer taking both. `results/` stays purely the contract. But under ADR 0002, D8 (M2) the registration wrapper renders the model the body returns, and fastmcp infers the schema from the body's return annotation (ADR 0002, :67-68). A body returning two things changes that mechanism, which is accepted [I].

**What enforces the guarantees:**
- **(i) Review only.** The `mcp-reviewer` checklist and `/add-tool` step 5 state G1-G6.
- **(ii) Tests, and review for what a test can't see** (the D1 (c) condition, G5).

Tests that exist on the #319 branch at 47e8136 [V]:
- `test_a_sent_link_is_only_in_a_hidden_field` (tests/test_results.py:65-71): a field holding a `SentLink` is `exclude=True`. It checks `SentLink` only.
- `test_what_the_text_prints_is_kept_hidden`, `test_the_given_summary_of_a_create_is_not_sent`, `test_the_summary_flag_of_an_update_is_not_sent` (tests/test_news_tools.py:280-305): news only.
- The `tools/list` snapshot (tests/test_tools_list_snapshot.py): a hidden field that leaked into a schema shows as a diff.
- `tests/test_layers.py`: `presentation/` imports only `results`. It doesn't stop a tool from reading a hidden field.

Tests proposed, generic over every result model (names are proposals):
- `test_hidden_fields_are_not_published` (tests/test_results.py): each model's serialization-mode schema lists exactly its fields without `exclude=True` (G1).
- `test_a_sample_payload_has_only_published_keys` (tests/test_results.py or the sample tests): every sample's dump validates against its tool's schema with every object closed (`additionalProperties: false` added by the test), so no hidden key survives at any depth (G2).
- `test_hidden_fields_are_read_only_in_presentation` (tests/test_layers.py): no attribute read of a hidden field's name in `openproject_mcp/` outside `presentation/` (G3). An AST scan, like the banned-construct scan; a name shared with an unrelated attribute would be a false alarm [I].
- `test_hidden_fields_are_listed` (tests/test_results.py): every `exclude=True` field is in a reviewed `HIDDEN` table with its D1 kind, and has no default (G4's no-default rule) and a description ending "Not sent." (G6). Its entries of kinds 2 and 3 are what D3 (c) freezes.
- No test is proposed for the rest of G4, that a tool never builds a result model with hidden values itself; review checks it.

### D3. Lifetime

#277 ends with a closing pull request that empties `PENDING` and deletes utils/formatting.py (ADR 0002, :313; #277's checklist). After it, the byte-identical rule (part 6) has done its job, and the Markdown may change. The tests that compare with today's formatters, every use of `format_news_detail` and `format_news_list` (tests/test_news_tools.py:39, :342, :405, :445, :459, the `_todays_list` helper the list tests use, and :693; tests/contract/test_contract.py:29-30, :474, :478), can't stay as they are once utils/formatting.py is deleted: they compare with stored text or with the renderer's own output instead [I].

- **(a) Temporary, then removed.** After the closing pull request, an issue rewrites each renderer from the payload and removes every hidden value but the flags; ADR 0002's row is back to flags.
  - Cost: one text change per area, not breaking (docs/versioning.md:78-83), each with a CHANGELOG line [I: small per area].
  - The program, portfolio and sub-path links can't be rebuilt from the payload: the text drops them or builds them another way (for example a web URL from the configured base URL), a wording change.
  - Hidden values other than flags are never added again; a later tool needing one needs a new record.
- **(b) Permanent.** Any result model may hide D1's kinds, new tools included.
  - No removal work.
  - Hidden values accumulate, and `results/` holds more that isn't contract.
  - A new tool has no old text to match, so it rarely needs more than flags [I].
- **(c) Frozen after the migration.** D1's kinds may be added only by an area's #277 migration, to keep its Markdown byte-identical. After the closing pull request, `HIDDEN` (D2) entries of kinds 2 and 3 may only be removed, like `PENDING`'s; flags (kind 1) may still be added, as ADR 0002 part 5 allowed them before the migration. An area drops its hidden values of kinds 2 and 3 when its text is next reworked for another reason; there is no campaign. A new tool uses the payload and flags only.
  - The exception ends where its reason ends, with no work that brings users nothing.
  - Some hidden values may stay for a long time.

Semver: none under any option. Removing a hidden value is never a schema change.

### D4. How ADR 0002 is amended

This record changes ADR 0002, part 5 ("Text-only values", :223), and the meaning of every sentence of ADR 0002 that says the text holds no fact the model lacks or that a diff in `results/` is a schema diff, and of the ban on hrefs:
- part 1's "The model is the contract … The text never holds a fact the model lacks" (:166);
- part 2's "a diff here is a schema diff" (:176);
- the "Names" row's "No … hrefs" (:213), which then governs published fields only;
- D1's recommendation, "A client that shows only `structuredContent` loses presentation, not facts, as long as D4 is not (a)" (:381), which under D1 (c) holds save the workspace-kind exception;
- D9's recommendation, "so a diff in `results/` is always a contract change" (:393).

D4 (a)'s description, "the one exception to 'the text holds nothing the model lacks'" (:286), was an option not chosen (D4 was decided as (b), :409), so it needs no amendment.

CONTRIBUTING.md ("Architecture decisions", step 5) prescribes how an accepted decision is changed: "write a new record that supersedes it", and in the old record only the Status line (to *Superseded by ADR NNNN*), the Revisit line and the index row change; docs/adr/README.md says the same. Option (b) is that rule. Option (a) follows ADR 0003's precedent instead, which amended ADR 0002 without superseding it, and so departs from the rule's letter.

- **(a) This record amends them; ADR 0002's text isn't rewritten,** like ADR 0003 (0003-output-schema-corrections.md:55). The amendment, if D1 (c) is chosen:
  - Part 5, "Text-only values": `Field(exclude=True)` keeps a value out of the schema and the payload while the renderer reads it; used for the kinds of ADR 0004, D1.
  - Part 1 and D1's recommendation: the contract is the model's published fields. The text never holds a fact the payload lacks, except as ADR 0004 allows.
  - Part 2 and D9's recommendation: a diff in `results/` is a schema diff unless it touches only hidden fields; the snapshot shows which.
  - "Names": the ban on hrefs applies to published fields.

  Under (a1) or (a2), CONTRIBUTING.md step 5 and docs/adr/README.md also gain the practice ADR 0003 started: a record may amend part of an accepted one without superseding it, and the index says which records amend which.

  How a reader of ADR 0002 finds it:
  - **(a1)** ADR 0002's Status line gains a pointer, "Amended by ADR 0003 (D2) and ADR 0004 (parts 1, 2 and 5)", and docs/adr/README.md gets a line under the index saying which records amend which. CONTRIBUTING.md step 5 and docs/adr/README.md, which today allow only the *Superseded by* change to an old record's Status line, get a rule that an amending record may add "Amended by ADR NNNN" to it. tests/test_adr.py passes unchanged: its status pattern matches the line's start [V, tests/test_adr.py:24-26]. The pointer to ADR 0003, missing today, comes with it.
  - **(a2)** Only the index note. ADR 0002 stays untouched, as ADR 0003 left it, and a reader of ADR 0002 alone doesn't learn of either amendment.

  The index's Status column can't carry the note: tests/test_adr.py requires it to equal the record's status (:103-114) [V].
- **(b) Supersede ADR 0002** with a record that restates the whole contract with the change. It is what CONTRIBUTING.md step 5 prescribes, and gives one document to read, but 467 lines restated for a change to one row, with the risk of drifting from what was accepted. ADR 0003's amendment would have to be carried into it too.
- **(c) Edit ADR 0002 in place.** Ruled out: an accepted record isn't rewritten (docs/adr/README.md; CONTRIBUTING.md, step 5).
- **(d) No record,** as the #277 comment first said. The code then contradicts the accepted checklist that `mcp-reviewer` applies, and every area's review finds the conflict again. CONTRIBUTING.md lists "the output contract" among the mechanisms that need a record.

Under (a) or (b), docs/versioning.md:136-139 ("the text holds no fact the structured content lacks") and ENGINEERING.md:53-55 ("The text holds no fact the model lacks") stay true under D1 (c), save the workspace-kind exception [I], and get "except as ADR 0004 allows" (`docs(versioning)`, `docs(engineering)`). Under D1 (d) they have to be rewritten.

### Technologies this depends on

No option adopts a technology. They keep and rely on two, as ADR 0002 evaluated them (0002-output-contract.md:368-370):

| Component | Version today | Latest | Declared range | Support horizon / end of life | Alternatives |
|---|---|---|---|---|---|
| pydantic: `Field(exclude=True)` out of `model_dump` and of the serialization-mode JSON schema | 2.14.4, pydantic-core 2.50.5 (uv.lock:1692-1693, :1712-1713) | 2.14.4, 2026-11-19 (PyPI, checked 2026-12-06) | `>=2.14,<3` (pyproject.toml:31); cap reviewed in #278 (2027-07) | V2: no intentional breaking changes in minors; JSON Schema reference formats may change (pydantic docs/version-policy.md, as in ADR 0002) | `PrivateAttr`; a render-only sidecar (D2) |
| fastmcp: output-schema inference in serialization mode, without overriding `field_is_present` | 4.2.7 (uv.lock:746-747) | 4.2.7, 2026-12-04 (PyPI, checked 2026-12-06) | `>=4.2.7,<5` (pyproject.toml:27); cap reviewed in #278 (2027-07) | as in ADR 0002: minors may break deliberately; `_ToolOutputSchemaGenerator` is private | an explicit `output_schema=` (ADR 0002, D8 rejected `output_schema_of`) |

A pydantic or fastmcp upgrade that changed fact 1, 3 or 5 would show as a `tools/list` snapshot diff and fail the D2 tests.

## Recommendation

- **D1 (c): the three kinds,** presentation flags, values OpenProject sent in the form the Markdown prints, and values the call gave that it echoes, with the condition that the payload carries the same fact. It covers what #319 does, records the #277 decision and the cases #338 adds, and keeps part 1's promise to Claude Code's agent, with the workspace-kind exception visible. (e), publishing the kind, is additive and can follow on its own if agents turn out to need it.
- **D2: `Field(exclude=True)` (a), guarantees G1-G6, enforced by tests (ii).** It is the mechanism ADR 0002 already names, validated on construction and verified against the locked versions. The four proposed tests make G1, G2, G3 (attribute reads by name), G4's no-default rule and G6 hold for every model, not only news; review checks the D1 condition, G5, and that tools build results only through the mappers (the rest of G4).
- **D3 (c): frozen after the migration.** Byte-identical text is a migration guard (part 6); once it is gone, new hidden values other than flags have no reason, and a removal campaign brings users nothing.
- **D4 (a1): this record amends ADR 0002,** with a pointer to both amending records on ADR 0002's Status line and a note under the index, and CONTRIBUTING.md step 5 and docs/adr/README.md allow that pointer. A reader of ADR 0002 then finds both amendments, and no accepted text is rewritten. It departs from step 5's "supersede" as ADR 0003 already did, and writes that practice into the rule.

## Decision

Taken by the maintainers on 2026-12-06 ([#338 comment](https://github.com/LS-Instruments/op-mcp/issues/338#issuecomment-7453756168)): **all recommendations are accepted**, with no differences.

- **D1 (c):** a result model may hide, as render-only values, a closed list of three kinds: presentation flags; values OpenProject sent, in the form the Markdown prints them (href, link title, raw text such as `createdAt`); and values the call itself gave that the text echoes. Condition: the payload carries the same fact in its own form. The one known exception, a program's or portfolio's kind visible only in its href, is reachable through `get_project`.
- **D2 (a) + (ii):** hidden with `Field(exclude=True)`. The guarantees (G1 never in a schema, G2 never in `structuredContent`, G3 read only in `presentation/`, G4 filled by the mapper with no default, G5 loosely typed, G6 description ends "Not sent.") are enforced by four generic tests plus review.
- **D3 (c):** frozen, then shrinking. Only #277's area migrations add sent or echoed hidden values; after #277's closing pull request that list may only shrink, each area dropping them when its text is next reworked. Flags can still be added; new tools use only the payload and flags.
- **D4 (a1):** ADR 0004 amends ADR 0002 as ADR 0003 did. ADR 0002's Status line gets "Amended by ADR 0003 (D2) and ADR 0004 (parts 1, 2 and 5)", the index gets a note, and CONTRIBUTING.md step 5 and docs/adr/README.md allow that pointer.

The Recommendation and the options it names give the detail.

## Consequences

All recommendations were accepted (Decision):

- **What is amended:** D4 (a)'s option text words the amendment for D1 (c): ADR 0002's parts 1, 2 and 5, which the Status pointer names, and with them the recommendations of its D1 and D9 that repeat parts 1 and 2 (Context). ADR 0002 otherwise stands and is not rewritten (docs/adr/README.md); only its Status line gains the pointer.
- **Work:**
  - #319: `HIDDEN` and the four tests of D2 (names as proposed there) land with the news pilot, or in a follow-up before the next area's migration. #319 merges after this record is accepted.
  - Done with this record, in #338, so the rules and the record agree:
    - ADR 0002's Status line points to ADR 0003 and ADR 0004, and docs/adr/README.md has a note under the index saying which records amend which.
    - CONTRIBUTING.md ("Architecture decisions", step 5) and docs/adr/README.md allow a record to amend part of an accepted one, and the amending record to add "Amended by ADR NNNN" to the accepted record's Status line; tests/test_adr.py checks that such a pointer is on an accepted record and names records that exist.
    - docs/versioning.md ("What a result holds") and ENGINEERING.md ("Architecture"): the text holds no fact the structured content lacks "except as ADR 0004 allows", and the hidden fields hold only D1 (c)'s kinds, save the workspace-kind exception; ENGINEERING.md's "a diff in them is a change to the contract" holds unless the diff touches only hidden fields.
    - The docstrings that restate parts 1 and 2: openproject_mcp/results/__init__.py and tests/test_layers.py (a diff in `results/` is a schema diff unless it touches only hidden fields), and openproject_mcp/presentation/base.py (the text holds no fact the published fields lack, except as ADR 0004 allows).
    - `/add-tool` step 5 (.claude/commands/add-tool.md), the `mcp-reviewer` checklist (.claude/agents/mcp-reviewer.md, "Results" and "Architecture decisions") and CONTRIBUTING.md's "Code layout" row for `results/` state the kinds, G1-G6 and that hidden values other than flags are for #277's migrations only.
  - #277's closing pull request freezes `HIDDEN`'s entries of kinds 2 and 3 and moves the byte-identity tests (tests/test_news_tools.py, tests/contract/test_contract.py, and each later area's) off utils/formatting.py.
- **Rules out:** hidden values of any other kind; hiding by `PrivateAttr` or `exclude_if`; a tool or service reading a hidden value; new hidden values, other than flags, after #277's closing pull request.
- **Semver:** none. Schemas and payloads are unchanged; the text stays outside the contract.
- **Version caps:** none set or changed. pydantic `<3` and fastmcp `<5` stay, reviewed in #278 (2027-07).
- **Signals that this is wrong before the revisit:**
  - an area's migration needs a hidden value that carries a fact the payload lacks, beyond the workspace kind;
  - an agent in Claude Code fails a task because a fact was only in a hidden value;
  - a pydantic or fastmcp upgrade changes the snapshot by publishing a hidden field.

## Still unverified

- **The exclude and private-attribute trials** ran on small models, not through op-mcp's registration wrapper; the #319 snapshot and tests cover the news models through it.
- **The workspace kind** in a program's or portfolio's href is the only fact found so far that a hidden value carries, the payload lacks and D1 (c) counts as needed; an href's API path and sub-path prefix are counted as not needed, and an href that doesn't end in an ID doesn't arise for news. Other areas aren't checked.
- **The proposed tests** are not written; their names and where they live are proposals.
- **Line numbers on the #319 branch** are at 47e8136, which was not on GitHub when this was drafted.
- **The cost of D3 (a)**, one text change per area, is an estimate.
