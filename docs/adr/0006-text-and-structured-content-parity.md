# ADR 0006: The text and the structured content carry the same facts

- **Status:** Proposed, 2026-12-06.
- **Issue:** [#373](https://github.com/LS-Instruments/op-mcp/issues/373)
- **Revisit:** 2027-07, with ADR 0002 ([#317](https://github.com/LS-Instruments/op-mcp/issues/317)). Revisit earlier if any of these happens:
  - a client op-mcp targets changes which part of a result it gives the model: Claude Code starts reading the text, Claude Desktop starts reading `structuredContent`, or either reads both;
  - the Cowork check (#374) finds that Cowork gives the model something other than what Claude Desktop gives it;
  - a new MCP specification revision changes what a server SHOULD put in the text next to structured content, or how clients choose between them;
  - a fact reaches one client's agent and not another's although the parity check passed, more than once in a review period;
  - fastmcp 5.0 ships.
- **Scope:** what the text block and `structuredContent` of one result must have in common, how that is checked, and what tool and parameter descriptions, the server instructions and the skill may refer to. It amends [ADR 0002](0002-output-contract.md): D1 (the text block) and the rule of part 1 on what the text holds, which today runs in one direction only. Everything else in ADR 0002, D4 (b) included, and ADRs 0003, 0004 and 0005, stand; how each option bears on D4's `download_attachment` is noted under it.

## Context

**Labels:** **[V]** means checked against a primary source, the installed sources, the repository, or one of the trials below. **[I]** means an inference or an estimate. File:line references are to the repository at bcd0838 unless another commit is named; `fastmcp/...` and `mcp_types/...` are fastmcp 4.2.7 and mcp-types 2.3.0 as locked; `tools.mdx` and `schema.ts` are `docs/specification/<revision>/server/tools.mdx` and `schema/<revision>/schema.ts` in the MCP specification repository at e1effa0222 (the commit ADR 0002 used, still the head of `main` on 2026-12-06).

### What ADR 0002 decided

- **Part 1** (0002-output-contract.md:166): "The model is the contract. The Markdown is `render(model)`, a pure function of it. The text never holds a fact the model lacks; D4(a) would be the only exception. In Claude Code the model is all the agent sees (Context), so this rule is what keeps Claude Code's agent fully informed." ADR 0004 widened it to "except as ADR 0004 allows" [V].
- **D1 (a)** (:246-253, decided at :406): one Markdown text block rendered from the model, departing from the specification's SHOULD (below). The recommendation (:381) gives Claude Code's case ("For Claude Code the choice makes no difference"), asks the news pilot to "Measure … what Claude Desktop and claude.ai give the model, and whether Claude Code's answers are as good with the JSON as they were with the Markdown", and ends: "A client that shows only `structuredContent` loses presentation, not facts, as long as D4 is not (a)" [V].
- **D4 (b)** (:285-292, recommended at :384, decided at :409): `download_attachment`'s file text goes in `structuredContent` as well as in the Markdown, because under (a) "Claude Code's agent never receives a downloaded file's text"; Claude's file-download guide asks for the same (:83). For this one tool, ADR 0002 already treated the two forms as reaching different agents and put the content in both [V].
- **Part 6** (:238): each area's migration keeps its Markdown byte-identical; wording changes come later, "because text is not breaking" [V].

The rule runs in one direction: the text holds no fact the JSON lacks. Nothing says the JSON holds no fact the text lacks. ADR 0002 gave its rule a reason only for clients that read the JSON: it "is what keeps Claude Code's agent fully informed" (:166), and a client that shows only `structuredContent` "loses presentation, not facts" (:381). It named Claude Desktop and claude.ai as clients that may read the text (:251), left what they give the model to the news pilot (:154, :298, :381), and, apart from D4, did not ask whether such a client loses facts the JSON has. docs/versioning.md:78-83 states the same view of the JSON: "Markdown output is meant to be read by people and agents, not parsed; from 2.0.0 on, what an agent acts on is in the structured content" [V].

### What clients give the model

| Client | What the model gets | Source |
|---|---|---|
| Claude Code 2.1.311 (probed; latest 2.1.337, not probed) | only `structuredContent`, serialized as JSON; the text block is dropped | ADR 0002, Context (:79-81): the Claude Code probe, and Claude's MCP Apps quickstart, "Check that the server advertises the UI", step 4, "Call the tool and see the structured result" (claude.com/docs/connectors/building/mcp-apps/quickstart.md, re-checked 2026-12-06): "the `tool_result` Claude receives is that JSON object as a string … rather than your `content` text" [V]. The probe ran on 2.1.311 only; Claude Code's CHANGELOG.md has no entry from 2.1.312 to 2.1.337 that changes which part of an MCP result reaches the model, and the quickstart, which names no version, still states the behaviour [V]; that 2.1.337 behaves the same is not re-probed [I] |
| Claude Desktop 18.35363.2 (46c892), macOS, chat | only the text `content`; `structuredContent` is dropped | the news pilot's Desktop check, one session of 4 prompts, op-mcp from the #319 branch over stdio ([#319 comment](https://github.com/LS-Instruments/op-mcp/issues/319#issuecomment-7456623065), 2026-12-06): the model copied `📰 News List (3 items):` byte for byte [V]. That no JSON reached it rests on the model's output and behaviour (it called again with page_size 100 to learn the total, which `structuredContent.page.total` carries), not on the messages Desktop received: Desktop's server log no longer shows payloads, and #374 replaces that step. That the server sent `structuredContent` is shown by tests/test_news_tools.py, and no fastmcp 4.2.7 or mcp 2.3.0 code removes it on any protocol version [V] |
| Cowork | not checked | Cowork sessions use the servers configured in Claude Desktop (README.md:209). Desktop's log shows it trying to start each configured server, op-mcp included, in a shared pool "for Cowork and Code sessions" (#374), so Desktop probably starts op-mcp for them [I]. That Cowork gives the model what Desktop chat gives it is likely but unverified [I]; #374 checks it |
| App tools: tools an MCP App view registers, which Claude calls | the text blocks; `structuredContent` "only when it receives no text at all from `content`" | claude.com/docs/connectors/building/mcp-apps/app-tools.md, "Return text from app tools" (re-checked 2026-12-06) [V]. Tools a view calls on its server with `app.callServerTool` are ordinary server tools, which this rule doesn't cover. Not op-mcp's case: op-mcp has no app tools |
| claude.ai connectors, VS Code | not checked | — |

Other sources:
- **Claude Code's own MCP documentation** (code.claude.com/docs/en/mcp, read 2026-12-06) doesn't say which part of a result reaches the model. Its "MCP output limits and warnings" section speaks of "text content" and a 50,000-character limit for "text results" only [V].
- **Claude Desktop:** no public documentation on the question was found [V: a web search on 2026-12-06 found none].
- **The MCP Python SDK's v2 documentation** (py.sdk.modelcontextprotocol.io/v2/servers/structured-output/, read 2026-12-06) says the opposite of what Claude Code does: "content is for the model. A language model reads text; this is the only part of the result it sees", and `structured_content` "is for the application the model runs inside" [V]. The SDK's own docs therefore can't settle which part a client gives the model.

So **both forms reach real agents, each alone.** Claude Code's agent sees no Markdown; Desktop's agent sees no JSON. A fact in only one form is lost to one of them [V, from the table].

### What the specification and the platform say

- **The SHOULD.** Every revision since structured content arrived says: "For backwards compatibility, a tool that returns structured content SHOULD also return the serialized JSON in a TextContent block." 2025-06-18 tools.mdx:300, 2025-11-25 :326, 2026-07-28 :505, and the `draft` :505, unchanged [V].
- **Which revisions op-mcp serves.** mcp-types 2.3.0 knows 2024-11-05 to 2025-11-25 through `initialize` and 2026-07-28 per request (mcp_types/version.py:24-44) [V]. The SHOULD applies to every revision op-mcp serves that has structured content (2025-06-18 on).
- **The examples.** The main output-schema example's text block is the serialized JSON (2026-07-28 tools.mdx:560-579). The array-output example pairs `structuredContent` with prose, "Found 2 users: Alice (alice@example.com) and Bob (bob@example.com)." (:609-627), and the prose leaves out the users' IDs, which `structuredContent` carries [V]. The specification has no rule that prose and structured content carry the same facts.
- **Content annotations.** Content blocks may carry `annotations.audience` (`"user"`, `"assistant"`; schema/2026-07-28/schema.ts:2285-2291). For resources the specification says clients can use it to "Filter resources based on their intended audience" and "Prioritize which resources to include in context" (2026-07-28 resources.mdx:379-382) [V]. It doesn't say clients must honour it for tool results, and no Claude client is known to [I].
- **fastmcp 4.2.7** [V]:
  - A tool returning a model gets the model's compact JSON dump as its text block (fastmcp/tools/base.py:519 and :535: the model's dump is a dict, which `_convert_to_content` sends to `_convert_to_single_content_block` (:738-739), and that returns `TextContent(text=default_serializer(item))` (:679; `default_serializer`, :77-78)).
  - A `ToolResult` passes through unchanged (:480-481), so op-mcp's wrapper (openproject_mcp/registry.py:165-176) decides the text alone.
  - A `ToolResult` given only `structured_content` gets that JSON as its text (:176-179): `ToolResult(structured_content={"a": 1, "c": None}).content` is one `TextContent` `{"a":1,"c":null}` (checked against the locked version).
- **Who the client is.** A client names itself in `initialize`'s `clientInfo`, and on 2026-07-28 in each request's `_meta` under `io.modelcontextprotocol/clientInfo`, which "Clients SHOULD include … on every request unless specifically configured not to do so" (mcp_types/_v2026_07_28/\_\_init\_\_.py:2826-2828) [V]. The same field's description goes on: "The value is self-reported by the client and is not verified by the protocol. It is intended for display, logging, and debugging. Servers SHOULD NOT use it to change their behavior, and SHOULD NOT rely on it for security decisions." (mcp_types/_v2026_07_28/\_\_init\_\_.py:2833-2836; schema/2026-07-28/schema.ts:85-88, `RequestMetaObject`'s field at :90) [V]. The 2025-11-25 `initialize` `clientInfo` carries no such statement (schema/2025-11-25/schema.ts:261) [V].

### The precedent: arguments, #1 and #36

Before 1.0.0, wrapped `input` models published an opaque object parameter. A client that serialised object arguments as JSON strings failed every such tool, while Claude Code succeeded (#1: its body calls the failing client one that "stringifies object args", and its comments name Claude Cowork as the client the fix unblocks, as #374 does; the stringified path was reproduced there with a simulated client, a fastmcp `Client` sending the argument as a JSON string, not run in Cowork) [V]. The first fix tolerated both encodings (`CoercibleModel`). The root fix was flat parameters for every tool (#36, PR #85, merged 2026-12-01), and tests/test_tool_params.py:22-41 keeps nested object parameters from coming back [V]. That is the pattern this record proposes for the output: a rule at the root, and a test that keeps it.

### The gaps found so far

All in the news pilot, the only migrated area (5 tools; 50 tools are still in `PENDING`, tests/test_tool_contract.py:44) [V]:

- **#368:**
  - a list whose first page holds every item prints no footer (presentation/common.py:31-32), and the header counts only this page, so a text-only agent can't tell "complete" from "may be more";
  - list_news prints `**{id}. {title}**` (presentation/news.py:57), and Desktop's agent read the IDs as positions;
  - list_news's `offset` description says "the result's page.next_offset (the footer, in the text)" (tools/news.py:49-51), a JSON field name a text-only client never sees.
- **#367:**
  - the detail links to API hrefs by a relative path;
  - `create_news` and `update_news` print `...` (three ASCII periods) after every summary, also one that wasn't shortened (presentation/news.py:98, :107; list_news uses the same `...` when it does shorten, :64): the text states a truncation the JSON doesn't have;
  - the entry's own headings collide with the tool's.
- **Found in review of this record:** the create and update confirmations never show the published `summary`. `create_news` prints the summary the call gave (the hidden `summary_given`, its first 100 characters; tools/news.py:116, presentation/news.py:98), and `update_news` prints the summary only when the call changed it (`summary_changed`, tools/news.py:170, presentation/news.py:106-107). So the published `summary` reaches only the JSON: in update_news when the call didn't change it, and in create_news when OpenProject's stored summary differs from the one given or is longer than 100 characters [V].

**The trials** (not in the repository; scripts kept in the session scratchpad). They ran on the recorded responses in tests/contract/fixtures/{15,16,17,18}/ for the four news fixtures that tests/contract/test_contract.py:417-431 maps, with the locked versions:

- **Differential trial.** Each leaf of a recorded HAL response is changed in turn (a number +40, a string suffixed, a trailing ID +40, a timestamp's year −3), mapped and rendered again; a leaf that changes one form and not the other is a parity gap. The same on every major [V]:
  - `get_news`: the author's ID changes only the JSON; the self href changes only the text (the ID in it is the entry's own, which both forms have from the body's `id`).
  - `list_news`: the project's and author's IDs change only the JSON.
  - `create_news`, `update_news`: the project, the author, `createdAt` and the description change only the JSON. Their text shows the ID, the title, and a summary.
  - **What it missed:** the published `summary` of `create_news` and `update_news` (above). The fixture table's mappers set `summary_given=news["summary"]` and `summary_changed=True` (tests/contract/test_contract.py:417-431), so changing the response's summary changed both forms. Holding the call's summary fixed and changing the response's changes only the JSON of both tools, on 15, 16, 17 and 18 [V, review re-run]. The samples hide it too: the `CreatedNews` sample's `summary_given` equals its summary, and the only `UpdatedNews` with `summary_changed=False` has no summary (tests/result_samples.py:115-118) [V].
  - In the text → JSON direction it found only the self href, an ADR 0004 form. The recorded news is in a plain project (tests/contract/test_contract.py:468-470) and the trial changes only trailing IDs, so it can't reach ADR 0004's known exception, a program's or portfolio's kind seen only in its href [V].
  - It took about 2 s for all 16 runs, interpreter start included.
- **Model-perturbation trial.** Changing each *published* field of the mapped model and rendering again leaves the text unchanged for the project and author references and `created_at` even in `get_news`, whose text shows them: the renderer prints them from ADR 0004's hidden fields (`project_link`, `author_link`, `created_at_text`), not from the published ones [V]. Also `page.count`, `page.total_exact` and `page.truncated` of a complete list leave the text unchanged [V].
- **Value-in-text trial.** Looking for each JSON leaf's value in the text, with dates and booleans spelled as the renderers spell them, passes values that aren't shown: in `list_news` on 18 the author's ID `1` is "found" in "1 item", and the project's ID `3` in the entry's ID `3` [V]. Short numbers match by coincidence.
- **Description scan,** over the tool and parameter descriptions of `mcp.list_tools()` (55 tools), not the server instructions [V]:
  - Result-field names with an underscore that are not parameter names (`created_at`, `next_offset`, `total_exact`) find list_news's `page.next_offset`, and a false alarm: `created_at` is also a `sort_by` value of list_work_packages.
  - Bare result-field names that aren't parameter names are ordinary prose. Matched as whole words, ignoring case, `id` hits 98 descriptions, `project` 84, `page` 12, `field` 6, `message` 5, `total` 4, `author` and `count` 1 each; none of them points at the payload.
  - "footer" finds list_news's `offset` and list_work_package_children's `offset` ("the footer gives the offset of the next page", tools/hierarchy.py:33-34). That tool still returns `str` (:41), so it has no output schema (registry.py:142-150) and the footer is its only form: the description is right today, and points at one form once the hierarchy area migrates.
  - "structuredContent" finds nothing. "JSON" ignoring case finds only download_attachment's file types ("e.g. .txt, .md, .csv, .json", tools/attachments.py:150); as a case-sensitive whole word it finds nothing.
  - The server instructions (openproject_mcp/instructions.py), which every client receives and docs/versioning.md:74-76 lists next to descriptions, contain none of these words. They say the relation tools "print From and To lines: take the direction from them" (instructions.py:36): right while those tools return `str`, and pointing at one form once #277 migrates them [V].
- **Size**, news lists of tests/result_samples.py's `NEWS_ITEM` repeated 20 and 100 times on one complete page (offset 0, total = count, no next page), rendered with `presentation.render` and dumped as `registry._respond` sends them (`model_dump(mode="json")`, serialized by fastmcp's `default_serializer`): 20 items are 2,625 characters of Markdown and 4,002 of compact JSON; 100 items 13,026 and 19,524, about 1.5× [V]. Distinct IDs or titles, or a page with a footer, move the ratio between about 1.47× and 1.52×; alternating `NEWS_ITEM` with a bare item gives 1.30× [V]. A single `get_news` on 18 is 273 and 221 [V]. These are today's Markdown: the text B would add (the project's and author's IDs, an ID label, a complete-list line) makes the 20-item list about 2,850 characters, about 8% more [I: estimated by adding those strings to the rendered text]. Tokens weren't measured [I: JSON's punctuation and repeated keys likely cost more tokens per character than the Markdown].

Elsewhere the text points at one form too. The skill says "The pagination footer gives the total; no footer means 0 or 1" (plugins/op-mcp/skills/openproject-project-management/references/requests.md:94-95) [V]. It uses the rule with `page_size=1`, where the text bears it out: a total above 1 leaves a next page, so the footer prints "Showing 1-1 of N total" (utils/paging.py `pagination_footer` today; presentation/common.py:30-32 once the tool is migrated); the one exception is a response with no `total`, which prints no footer [V]. To an agent that sees only the JSON, such as Claude Code's once list_work_packages is migrated, the rule means nothing: it has no footer to look for, and the total is `page.total` [V, from the table]. A reference that names a part of only one form is what the form-neutral rule below is for.

## Options

Under every option, the output schemas and `structuredContent` are unchanged: no option has a semver impact under ADR 0002 D2, unless its rule is written into the contract (B's last point). The text stays outside the contract (docs/versioning.md:78-83, :150) [V].

### A. Keep things as they are: manual client checks only

The Desktop and Cowork check of #374 runs on every release candidate; gaps are filed as found.
- **Cost:** none now; one manual check per release candidate.
- **Risk:** the gaps above are the pilot's, in 5 of 55 tools. The 50 tools to come each have their own, found one client session at a time, after the area is merged [I]. Nothing stops a description from naming a JSON field again.
- **#277's areas:** unchanged.
- **`download_attachment` (ADR 0002 D4 (b)):** unchanged; the file text is in both forms, the metadata in whichever form the attachments area's renderer puts it.
- **Semver:** none.

### B. A parity rule, with automated checks

**The rule.**
- *JSON → text:* every fact the published payload carries is readable in the text, in the same tool's answer, unless an exemption says why not.
- *Text → JSON:* the text holds no fact the payload lacks, which ADR 0002 part 1 and ADR 0004 already require.
- *Descriptions are form-neutral:* no tool or parameter description, no server instruction, and no skill reference points at something only one form has: a JSON field path such as `page.next_offset`, or "the footer".
- *A fact is readable* when the text states it with its meaning: an ID reads as an ID, not as a position (#368). The automated checks can see presence; review sees the reading.

**How it is checked** (the sub-options are alternatives, and may be combined):

- **(i) Declared fields, checked on the model.** A reviewed table in the tests, like ADR 0004's `HIDDEN` (tests/test_results.py:88), lists every published field of every result model as *shown* or *exempt*, with a reason. The test changes each *shown* field on the samples and fixture-mapped models and requires the text to change.
  - Generic, and new fields can't be forgotten: an unlisted field fails, as with `HIDDEN`.
  - The trial shows its catch: where the renderer prints an ADR 0004 hidden twin (`project_link` for `project`), changing the published field alone doesn't change the text. The table must then pair each published field with its hidden twin, and the test change both. A second table to keep [I].
  - The table can't live on the model (`json_schema_extra` would be published in the schema, ADR 0002 part 5).
- **(ii) A generic value-in-text check** on the recorded fixtures: no declarations.
  - The trial shows false passes on short numbers. It also needs a spelling for each type (dates, booleans, hours, truncated summaries), which duplicates the renderers [V/I]. A value with a constant `...` after it passes, since the value is in the text.
  - Weak as the main check; usable on samples whose values are made distinctive (IDs such as 7301) [I].
- **(iii) Hand-written assertions per tool.** Precise and readable, and they can check the reading (an ID labelled as one) and constant text: for example, that every renderer that shortens a value adds `...` only when it shortened it (presentation/news.py:64, :98, :107). Nothing makes them cover a field added later; they drift as the models grow [I].
- **(iv) A differential check at the source.** For every recorded response on 15–18 that a contract test maps (the `NEWS_RESULTS` table, tests/contract/test_contract.py:417-431, grown by each area), change each leaf of the HAL response, map and render again, and require the two forms to change together. An exemption table, keyed by tool and HAL path with list indexes collapsed (`_embedded.elements[*]._links.author.href`), with its kind and reason, lists what may change one form only.
  - Both directions in one check, with no per-field declarations and no knowledge of the renderers: it sees through ADR 0004's hidden fields because it starts before the mapper [V, trial].
  - In the JSON → text direction it found the IDs and the create and update confirmations' project, author, time and description, on all four majors, in about 2 s for news [V]. It missed the published summary of those confirmations, because the table's mappers tie the call's summary to the response's (Context) [V]. In the text → JSON direction it found only the self href, an exemption.
  - It doesn't find #368's silent complete list: making the list incomplete changes both forms (the footer appears), so nothing changes one form only. Nor does it find #367's `...`, which is constant text [V/I].
  - Its exemptions are of a few kinds [I]: an ADR 0004 form (the self href: the text changes, the JSON doesn't, because the entry's ID is the body's `id`); a value abridged in a list and whole in the detail tool; a machine label the text says in words (a notice's `code`).
  - **Each entry of the table is a per-tool adapter**: the fixtures and call arguments that feed the mapper, as `NEWS_RESULTS`'s lambdas already are, and as each area writes anyway for the schema contract test [V]. Beyond news:
    - call arguments are inputs of their own: the check holds them fixed while it changes the response, then changes them alone, and each value of a flag that controls what is shown (`summary_changed` false and true) is a case of its own. The table's `summary_given=news["summary"]` is what hid the summary gap;
    - a composite tool needs an entry fed by several recorded responses, each changed in turn: test_connection reads `/api/v3` and `/users/me` (tools/connection.py:22, :40), and get_work_package_allowed_values the work package, its form and the linked collections (tools/work_packages.py:1458-1459) [V];
    - a page built from a scan (list_work_packages through `fetch_matching_window`, tools/work_packages.py:404, and `page_of_matching_window`, mapping/base.py:95-108) takes `total_exact` and `truncated` from the scan, not from a HAL leaf. Its recorded pages must be fed to the real scan through a fake fetcher, or those facts are left to the shared pieces' tests [V].
  - **Its run time beyond news is unknown.** The fixtures on 18 hold 29,476 JSON leaves, against 269 for the four news fixtures; allowed_parents.json alone holds 7,796 (15: 23,966 and 6,739) [V]. One copy, map and render of the whole body per leaf grows with the square of the body's size: copying allowed_parents alone for each of its leaves is about 50 s per major [I]. Ways to bound it: change every leaf; change one leaf per path pattern, with list indexes collapsed; change only a collection's first element; or run the full set only in the contract job (Q6).
  - **A change can make the mapper raise** or the result fail its schema, for example an enum value or a `_type` given a suffix. Such changes are either chosen to keep the type valid (another value of the same enum, `_type` left alone), skipped and counted, or fail the test unless the leaf is listed as defining the shape (Q6) [I].
  - Its limits:
    - it sees only what the fixtures hold: a value null in every fixture is not changed, so the samples (and (i) or (iii)) cover nulls and rare shapes;
    - it changes only a trailing ID in an href, and the news fixtures hold only plain projects, so a fact in an href's path, such as a program's or portfolio's kind (ADR 0004's exception, a text → JSON gap), is never changed; it needs fixtures with a program and a portfolio, or a change to the href's kind segment;
    - a change that keeps the rendered form passes unnoticed: changing only the time of day of `createdAt` doesn't change the list's text, which shows the date (so precision is a scope question, below);
    - notices never come from a HAL leaf (news always has `notices=[]`, mapping/news.py:84), and changing `total` on a list read whole changes both `truncated` and the footer's "of N total", so a renderer that forgets the notices or the truncation warning passes (iv) [V];
    - it can't see whether a fact reads right (#368's IDs as positions).
- **The shared pieces, checked once.** `Page` and `Notice` are shared by every list (ADR 0002, D3), and so are their renderers: `pagination_footer`, `truncation_warning` and `notices_block` (presentation/common.py:20-72). Hand-written tests of the three over every combination of `Page` values (complete, more to come, a lower bound, cut at the safety limit, past the end) and of notices check the text they write once for every list [I]. The cut is printed only by `truncation_warning`: `pagination_footer` doesn't read `page.truncated` [V]. These tests prove the functions' text, not that each list renderer calls them, and they cover a complete-list statement only if it is written by the shared footer: a fix that puts it in a renderer's own header (presentation/news.py:55) needs its own test [V].
- **(v) A generic per-model check.** For every result model with a `page` field (found from the models, as the `HIDDEN` test finds fields, so a new list model can't be missed), render its sample three times: with a `Notice` carrying a distinctive message, with a page cut at the safety limit as `page_of_fetch_all` builds it (`total > count`, mapping/base.py:111-125), and with a next page. Require the text of `notices_block`, `truncation_warning` and `pagination_footer` for it to appear. Today's truncated `Page` sample (`count=6`, `total=6`, `truncated=True`, tests/result_samples.py:76-78) is a state `page_of_fetch_all` never builds, and the footer prints nothing for it [V]. Another way to the same end: `Area.tool`'s wrapper (registry.py:191) appends the three shared pieces to every list result itself, so a renderer can't leave them out; that changes where the text is built [I].
- **The description check**, under any sub-option: a unit test scans every tool and parameter description, and the server instructions, for dotted result-field paths (`page.next_offset`) and result-field names with an underscore that aren't parameter names (`next_offset`, `total_exact`), and for the form words "footer", "structuredContent" and "JSON", matched case-sensitively as whole words. A reviewed allow-list takes input values that share a name with a field (`created_at` as a `sort_by` value) [V, scan trial]. Bare names (`id`, `project`, `page`) are left to review: they are ordinary prose [V, scan trial]. A tool that returns `str` has one form, so "the footer" is right for it: the form-word rule can apply only to tools with an output schema, or such a description changes ahead of its area's migration (Q9). The skill's references are checked by review, or by the same scan over `plugins/op-mcp/skills/` [I].

**Consequences.**
- **ADR 0002:** part 1's rule gains its other direction, and D1's reason ("loses presentation, not facts") then holds for both kinds of client. D1's choice itself, one Markdown block, stands.
- **ADR 0002 D4 (b)** stands, and already meets the text → JSON direction for the file text. When the attachments area migrates, the JSON → text direction also covers the download's metadata, the fields ADR 0002 names (`attachment`, `saved_to`, `text_included`, `truncated`; 0002:286): stated in the text or exempted. D4's revisit with gap 3.16 (a move to (c)) would have to meet the rule.
- **ADR 0002 part 6 (byte-identical migrations) collides with the rule:** closing a gap in the JSON → text direction adds text. The gaps then either wait in a shrinking list (like `PENDING`) and close in a text pull request after each migration, or each migration is allowed to add text. Which is a maintainer question (Q7).
- **ADR 0004** stands. Its hidden fields are the source of the text's forms; under (iv) its "sent" kind is an exemption kind. Its "echoed" kind (a value the call gave, such as `summary_given`) is either an exemption kind, relying on ADR 0004's condition that the payload carries the same fact, or a gap, with the text taken from the published field (Q4). Its one exception, a program's or portfolio's kind visible only in its href, is a text → JSON gap the exemption table would carry, or that ADR 0004's option (e), publishing the kind, closes.
- **ADR 0004 D3 (c) and the byte-identity tests.** A parity text pull request during #277 changes an area's Markdown before #277's closing pull request. That breaks the area's byte-identity tests against utils/formatting.py, which ADR 0004's Consequences move off only in the closing pull request (0004:245), and removes the reason for the area's hidden values of kinds 2 and 3 before D3 (c)'s freeze. D3 (c) as decided ties dropping them on a rework to the time after the closing pull request (0004:227), so dropping them early isn't required; but such a pull request must say what it does with them. In news, giving the project's ID in the text means choosing between the published `Ref` and the hidden `project_link` (Q8) [V/I].
- **Who the text work serves.** Claude Code's agent sees only the JSON under every option (Context), so B's JSON → text work reaches only clients whose model reads the text: Claude Desktop [V], Cowork if #374 confirms it, and any unchecked client that reads the text (claude.ai, VS Code) [I]. The work lasts as long as there are two forms, not just until 2.0.0.
- **Cost** [I]:
  - the check and its tables for news, about 1–2 days;
  - per area: the adapters in the result table (more for composite tools and scanned pages), an exemption review, and a text pull request for its gaps; plus keeping the exemption table and the gaps list;
  - most of a typical area's gaps are likely reference IDs: under the proposed scope every `Ref`'s ID is a fact (Recommendation), and today's renderers print most references by name only: news's project and author (presentation/news.py:58-59, :77-78), work packages' type, status, priority and assignee (utils/formatting.py:326-346; the project is printed with its ID) [V]. So most pending tools' text grows; by how much is unknown beyond news [I]. "A reference's ID, where its name is shown and the area has a detail tool that gives the ID" is a candidate exemption kind (Q2);
  - the text grows: about 8% for a news list (Context) [I];
  - the run time of (iv) on the full fixture set, bounded as above;
  - for news: #367 and #368, plus the create and update confirmations (project, author, time, description, the published summary). The text changes are `fix`.
- **#277's areas:** each area's pull request adds its adapters to the differential table and its fields to the exemption table, and passes the description check. The text changes come with it or after it (Q7). Closing an area's gaps "before the next area starts" adds a gate between areas that ADR 0002 D5 (d) (0002:410) doesn't have: areas then run one after another, each waiting on a text pull request [V/I].
- **Semver:** none while the rule stays outside the contract: the text remains free to change, and a parity fix is a `fix`. If the maintainers want text-only clients to be able to rely on it, docs/versioning.md can promise it: then removing a published fact from the text becomes breaking (Q10). Either way docs/versioning.md:78-83 ("what an agent acts on is in the structured content") is corrected, a `docs(versioning)` change.

### C. The text block carries the serialized JSON

What the specification's SHOULD asks for, and fastmcp's default: the wrapper returns `ToolResult(structured_content=dump)`, or the model itself, and the text is the compact JSON (Context) [V].
- **Parity is complete and needs no check:** both forms are the same bytes. The description check still applies (no "footer" to point at), but descriptions may then name JSON fields freely.
- **It reverses ADR 0002 D1 (a)**, decided on 2026-12-06, which kept the Markdown because "the Markdown is what op-mcp's answers, skill and tests are built on". The presentation layer, ADR 0004's hidden fields and the byte-identical migrations lose their purpose. ADR 0004 would be superseded, and the test suite's text assertions rewritten [V/I].
- **What it saves:** no parity check, exemption table or gaps list; no renderers for the 50 tools still in `PENDING`; ADR 0004's hidden fields and ADR 0002 part 6's byte-identical rule no longer needed; #367 and #368 moot for the text. Its costs are mostly paid once (reverse D1, supersede ADR 0004, delete the 5 news renderers, rewrite the text tests); B's recur with each area [I].
- **Desktop and Cowork users:** their agent reads JSON, as Claude Code's does. ADR 0002 left two questions to the pilot (:381): what Desktop gives the model, now answered (the text only, Context), and whether answers are as good from the JSON, which no one has measured, in Claude Code or in Desktop [I]. Under C, Desktop's agent would read JSON too, so the second is the one that matters. A person reading a raw tool result in Desktop's UI sees JSON.
- **Size:** news lists are about 1.5× today's Markdown's characters (4,002 against 2,625 for 20 items) [V], and about 1.4× the Markdown B would produce [I]; a detail is about the same or smaller (221 against 273) [V]. Null fields are sent as `null`. The Markdown leaves out a null summary or description, and prints a placeholder for a null project, author or creation time ("Unknown Project", "Unknown Author", "Unknown"; presentation/news.py:40-41, :58-61, :77-83) [V].
- **#367 and #368** become moot for the text. Their facts are in the JSON; the reading problem moves to field names and descriptions.
- **Variant C2:** the JSON for text-only clients, the Markdown for nobody. That is C; Markdown kept only for tests has no reader.
- **#277's areas:** each migration stops at the model; no renderer. The 5 news renderers are deleted.
- **`download_attachment`:** the text block becomes the JSON, so Desktop's agent reads the file text JSON-escaped [I].
- **Semver:** none (text). The agents of clients that give the model the text see a different answer: Claude Desktop's [V], Cowork's if #374 confirms it reads what Desktop does, and any unchecked client that reads the text. Claude Code's agent, which reads only `structuredContent`, sees the same answer as before, because `structuredContent` doesn't change. A CHANGELOG matter.

### D. Two text blocks: the Markdown and the JSON

ADR 0002's D1 (b), declined on 2026-12-06 for doubling the tokens of clients that forward every block (:248, :381).
- **What each client then gives its model:**
  - Claude Code: unchanged, only `structuredContent` [V, as for D1 (a)].
  - Claude Desktop: likely both blocks, since it passes the text content [I: checked with one block only].
- **Parity of facts is complete** for Desktop, as in C. The Markdown stays as the presentation.
- **Size for Desktop:** the Markdown plus the JSON, about 2.5× today's Markdown for news lists (6,627 against 2,625 characters for 20 items) [V], and about 2.4× the Markdown B would produce [I]. Two statements of the same facts may disagree in a way that misleads, for example a list footer the Markdown omits and a `next_offset` the JSON has; only parity prevents that [I].
- **`download_attachment`:** Desktop's agent reads the file text twice, up to about 100,000 characters at the default `max_inline_chars` of 50,000 (0002:285) [I].
- **Cost:** one line in `_respond` (registry.py:173-176): a second `TextContent`, which `ToolResult` passes through (base.py:480-481) [V]. The description check still matters for wording.
- **#277's areas:** unchanged.
- **Semver:** none (text).

### E. Audience annotations

The Markdown block marked `audience: ["user"]` and a JSON block `audience: ["assistant"]`, so a client that honours annotations gives its model the JSON and shows the person the Markdown.
- The specification describes the annotation and that clients can filter on it for resources, but doesn't require it for tool results (Context) [V]. Whether Claude Desktop, Cowork or Claude Code honour it is unknown; a client that ignores it behaves as under D [I].
- Not ready to decide: it would first need a client check (#374) showing that a Claude client honours it.
- **Semver:** none.

### F. A text tailored to the client

Choose the text by `clientInfo`: JSON for clients known to read only the text, Markdown otherwise.
- `clientInfo` is optional on 2026-07-28 requests (Context), client names and versions change without notice, and every client becomes a test case [V/I].
- On 2026-07-28 this departs from the specification's SHOULD NOT on using `clientInfo` to change server behaviour (Context) [V]. The revisions before it say nothing either way [V].
- It treats a symptom in one client the way `CoercibleModel` did for #1, not the root.
- Not recommended (see Recommendation); listed because the platform offers it.

### Technologies the options rely on

No option adopts a technology. A keeps and B, C, D, E rely on the same platform as ADR 0002 (0002-output-contract.md:364-375), and every option relies on client behaviour that isn't documented:

| Component | Version today | Latest | Declared range | Support horizon / end of life | Alternatives |
|---|---|---|---|---|---|
| MCP specification: the SHOULD on serialized JSON in a `TextContent` block; content `annotations.audience` (E); the SHOULD NOT on changing behaviour by `clientInfo` (F) | served: 2024-11-05 to 2025-11-25 through `initialize`, 2026-07-28 per request (mcp_types/version.py:24-44) | 2026-07-28; a `draft` with the same SHOULD (tools.mdx:505 at e1effa0222, 2026-12-03; checked 2026-12-06) | set upstream by the mcp SDK (docs/versioning.md:195, :213-214) | follows the revisions the SDK serves | — |
| fastmcp: `ToolResult` passthrough; the JSON dump as the default text (C) | 4.2.7 (uv.lock) | 4.2.7, 2026-12-04 (PyPI, checked 2026-12-06) | `>=4.2.7,<5` (pyproject.toml:27); cap reviewed in #278 (2027-07) | as in ADR 0002: 4.x and 3.x supported; minors may break deliberately | the mcp SDK's own server (ADR 0001, "Not now") |
| mcp / mcp-types: the protocol revisions and `clientInfo`, with its SHOULD NOT on 2026-07-28 (F) | 2.3.0 (uv.lock) | 2.3.0, 2026-10-02 (PyPI, checked 2026-12-06) | `>=2.3,<3` (pyproject.toml:28); cap reviewed in #278 (2027-07) | as in ADR 0002: semver; 2.x gets features and fixes | — |
| pydantic: the result models and their JSON dump (B's checks, C's text) | 2.14.4 (uv.lock) | 2.14.4, 2026-11-19 (PyPI, checked 2026-12-06) | `>=2.14,<3` (pyproject.toml:31); cap reviewed in #278 (2027-07) | as in ADR 0002: no intentional breaking changes in V2 minors; no V3 release or date | as in ADR 0002 |
| Claude Code: gives the model only `structuredContent` | 2.1.311 (probe, ADR 0002; released 2026-10-26) | 2.1.337, 2026-12-04 (npm dist-tag `latest`; `stable` is 2.1.332; registry.npmjs.org, checked 2026-12-06). Its CHANGELOG.md has no entry from 2.1.312 to 2.1.337 that changes which part of an MCP result reaches the model [V]; not re-probed [I] | none: a client, not a dependency | none published: released continuously, several patch releases a week. The behaviour is undocumented in Claude Code's own docs (stated in Claude's MCP Apps quickstart, Context) and can change in any release | — |
| Claude Desktop: gives the model only the text | 18.35363.2 (46c892), macOS (#319 check) | 18.35363.2, published 2026-12-04: the build checked (Claude Desktop's macOS update feed, downloads.claude.ai/releases/darwin/universal/RELEASES.json, checked 2026-12-06) | none: a client | none published: an auto-updating client. Behaviour undocumented; Cowork unchecked (#374) | — |

claude.ai connectors and the VS Code extension aren't evaluated here: nobody has checked what they give the model (Context, Still unverified). No option sets or changes a version cap.

### Open decisions

The record's open choices. The Decision section records what the maintainers decide; the Recommendation says which answers it proposes.

1. **The option, and when to choose it.** Which option: A (manual client checks), B (a parity rule with automated checks), C (the serialized JSON as the text), D (a second, JSON text block), E (audience annotations) or F (a text chosen by `clientInfo`), or a combination such as B now with C re-evaluated later? Choose now, or first compare Desktop's answers from the Markdown and from the JSON text on the same questions (Recommendation, "Why not C")?
2. **What counts as a fact.** Every published leaf value, or a narrower list (IDs, names, dates, totals, the page, notices)? Is a reference's ID a fact where its name is shown, or an exemption kind where the area's detail tool gives it? A timestamp to the second, or the date in lists? Are a notice's `code` and `field` facts the text must state? Is the download's metadata (ADR 0002 D4) a fact the text must state?
3. **Directions.** Both (JSON → text, and text → JSON as today), or JSON → text only, leaving text → JSON to ADR 0002 part 1 and ADR 0004 as now?
4. **Exemptions.** Which kinds are allowed (ADR 0004 forms, values abridged in lists, machine labels, reference IDs), and does each entry need a reason that review approves, like `HIDDEN`? Is ADR 0004's "echoed" kind (a value the call gave, which the text echoes, such as create_news's `summary_given`) an exemption kind, relying on ADR 0004's condition that the payload carries the same fact, or a gap, so the text comes from the published field? Does its 100-character cut count as an abridged value?
5. **ADR 0004's workspace-kind exception** (a program's or portfolio's kind only in its href): an exemption, or publish the kind (ADR 0004, option (e), additive)?
6. **The mechanism.** Which of these, alone or combined:
   - (iv), the differential check at the source, with the shared pieces' tests;
   - (i), declared fields with their hidden twins;
   - (iii), per-tool assertions, including a targeted test that `...` follows only a shortened value;
   - (v), the generic per-model check that every list renderer prints the shared pieces, or instead `Area.tool`'s wrapper appending them itself.

   Under (iv): how is its run time bounded (every leaf; one leaf per path pattern; a collection's first element only; the full set only in the contract job), and what does a change that makes the mapper raise mean (keep changes type-valid; skip and count; fail unless the leaf is listed)?
7. **When it becomes required for #277's areas.**
   - (a) each area's migration passes the check, which relaxes ADR 0002 part 6's byte-identical rule to allow added text;
   - (b1) migrations stay byte-identical; each area's gaps go in a shrinking list, closed by a text pull request before the next area starts;
   - (b2) migrations stay byte-identical; the gaps list carries over between areas and must be empty before the 2.0.0 release pull request;
   - (c) the rule applies after #277's closing pull request.
8. **ADR 0004 D3 (c) during #277.** Does an area's parity text pull request move that area's byte-identity tests off utils/formatting.py? Does it keep the area's hidden values of kinds 2 and 3, or drop them and render from the published fields (for example the `Ref` in place of `project_link` and `author_link`)?
9. **Descriptions, instructions and the skill.** Does the description check cover tool and parameter descriptions only, or also the server instructions (instructions.py) and the skill's references (requests.md:94-95)? Does the form-word rule apply to every tool, or only to tools with an output schema, so that a `str` tool's description (list_work_package_children's "footer") changes when its area migrates rather than now?
10. **Semver.** Does the rule stay an engineering rule outside the contract, or does docs/versioning.md promise text-only clients that every published fact is in the text, so that removing one from the text becomes breaking?
11. **#367 and #368.** Do they fold into this work as news's first application (#368's complete-list statement, IDs and descriptions; #367's `...`; the confirmations' published summary), or stay separate? Are #367's web links and headings text quality outside the rule, or inside it?
12. **Alternatives kept open.** Is D (a second, JSON text block) the agreed fallback if the exemptions or text changes grow? Does E (audience annotations) get a client check under #374? Is F (a text chosen by `clientInfo`) kept open or dropped?

## Recommendation

**B, a parity rule with automated checks: the differential check (iv), the shared pieces' tests with the per-model check (v), a targeted test for constant text, and the description check, with review for the reading.**

- **Why a rule.** Both forms reach real agents, each alone (Context). ADR 0002 made the text a pure function of the model, so the text → JSON direction largely holds by construction and by ADR 0004's tests. Constant text the renderer adds, such as #367's `...`, is outside what (iv), (ii) and the description check can see: a value-in-text check passes it, because the value is a prefix of the text. It needs review, or a hand-written test that every renderer that shortens a value adds `...` only when it shortened it. The missing half is JSON → text, and the pilot shows it fails in 4 of 5 news tools today [V]. A, manual checks, finds gaps one Desktop session at a time and after the area is merged. #1 showed what a client-specific gap costs and that a root fix with a guard test ends it.
- **B and C side by side** [I, except where marked]:

  | | B | C |
  |---|---|---|
  | One-off cost | the check and its tables for news, about 1–2 days; news's text fixes | reverse D1 (a), supersede ADR 0004, delete the 5 news renderers, rewrite the text tests |
  | Per area (50 tools in `PENDING`) | result-table adapters, an exemption review, a text pull request for its gaps (mostly reference IDs) | none beyond the model |
  | Upkeep | the exemption table and the gaps list; two forms in step for as long as there are two | descriptions only |
  | Whose agent gains | text-only clients: Desktop [V], Cowork if #374 confirms it, unchecked others; Claude Code's agent is unchanged under both | the same clients; Claude Code's agent is unchanged |
  | Main unknown | how many exemptions and text changes the other 50 tools need | whether agents answer as well from the JSON as from the Markdown |

- **Why not C.** C gives parity for free. It would reverse D1 (a), taken on 2026-12-06. ADR 0002 left D1 open to two measurements in the news pilot (0002-output-contract.md:381). The pilot has answered the first for Desktop: Desktop gives the model only the text (Context), a case D1's reason ("loses presentation, not facts") didn't cover. The second, whether agents answer as well from JSON as from Markdown, is still open, and claude.ai is unchecked. On the merits: C saves B's per-area work and upkeep, which recur for 50 tools; B keeps the presentation layer, ADR 0004 and the text tests, which C throws away, and keeps for Desktop's agent the Markdown it reads today. The evidence that would tip the choice is a comparison of Desktop's answers, and Cowork's under #374, from the Markdown and from the JSON text on the same news questions: a #319-style session plus one run in which the wrapper returns fastmcp's default text. Claude Code can't tell B from C, since its agent reads the JSON under both. The comparison is cheap, a few hours [I], and can be taken before the maintainers decide (Q1). B holds unless it shows Desktop answering as well from the JSON; then C becomes the stronger option, and cheap to move to, since the models and the payload are the same under B.
- **Why not D.** D fixes Desktop's facts at about 2.4–2.5× the Markdown's characters on lists (against B's text and today's), for every call, and still needs B's description check. It is the fallback if B's text changes turn out too costly or the exemptions too many. E needs a client check first. F treats a symptom, and on 2026-07-28 departs from the specification's SHOULD NOT on `clientInfo`.
- **Why (iv).** It is the only mechanism in the trials that found missing values in the JSON → text direction without declaring each field and without knowing about ADR 0004's hidden twins, on all four majors; and it reuses the fixture tables the contract tests already keep [V]. It found the IDs and the confirmations' project, author, time and description. It missed the confirmations' published summary, because the table ties call arguments to the response, which is why it must change arguments on their own [V]. In the text → JSON direction it found only an exemption (the self href); the known text → JSON gaps (#367's `...`, ADR 0004's workspace kind) are not in what these fixtures and changes can show. What it can't see is covered elsewhere:
  - the paging facts and notices, by the tests of the shared `pagination_footer`, `truncation_warning` and `notices_block`, together with (v), the check that every list renderer prints them;
  - #368's complete list, by the footer's tests if the shared footer states it, or by its renderer's own test if the header does;
  - constant text, by the targeted test above;
  - the nulls and shapes the fixtures lack, by the samples, with distinctive values (ii), and with the cases the summary gap showed: a `CreatedNews` whose `summary_given` differs from its summary, and an `UpdatedNews` with a summary and `summary_changed=False`;
  - the reading, by hand-written assertions (iii) and review.

  Its cost beyond news (adapters for composite tools and scanned pages, a bounded run time) is part of B's cost above.
- **Scope of the rule, proposed:**
  - every published leaf value: IDs, names, dates and times, totals and the page (`total`, `total_exact`, `next_offset`, `truncated`, and whether the list is complete), and every notice's message;
  - exemptions by kind, each in the table with a reason: ADR 0004's forms; values abridged in a list and whole in its detail tool, where the text says that it abridged them; a notice's `code` and `field` (the message says them in words);
  - a timestamp is a fact to the precision the payload carries only in a detail view; in a list the date is enough (Q2).
- **When it is required.** The check lands now, with news's gaps in a shrinking list (as `PENDING` does) and the description check passing. #368, #367's `...` and the confirmations' summary close news's gaps. Each #277 area keeps its migration byte-identical, as ADR 0002 part 6 requires, records its gaps in the list, and closes them in a text pull request before the next area starts. That serializes the areas, which ADR 0002 D5 (d) doesn't; (b2), carrying the list over until the 2.0.0 release pull request, avoids it. The list is empty before the 2.0.0 release pull request (Q7).
- **Outside semver.** The rule is an engineering rule, enforced by tests, not a promise in docs/versioning.md: the text stays free to improve. docs/versioning.md:78-83's "what an agent acts on is in the structured content" is corrected to say text-only clients' agents act on the text, which carries the same facts.
- **The answers this recommendation proposes to the open decisions:**
  - Q1: B; the Desktop comparison can be taken before the decision;
  - Q2: every published leaf value, reference IDs included; a timestamp's date in lists; a notice's `code` and `field` exempt. No answer is proposed for the download's metadata;
  - Q3: both directions;
  - Q4: the kinds above, each with a reason review approves. No answer is proposed for the echoed kind;
  - Q5: no answer proposed;
  - Q6: (iv) with the shared pieces' tests, (v) and the targeted `...` test. No answer is proposed for bounding (iv)'s run time or for mapper exceptions;
  - Q7: (b1), as in "When it is required"; (b2) avoids its gate between areas;
  - Q8: no answer proposed;
  - Q9: all three scopes; the form-word rule for tools with an output schema;
  - Q10: outside the contract;
  - Q11: fold in; #367's links and headings outside the rule;
  - Q12: D as the fallback; E checked under #374; F not kept, for the reasons above.

## Decision

Empty while the status is Proposed. The maintainers write what they decided,
and say where it differs from the recommendation.

## Consequences

If the recommendation is accepted:

- **What is amended:** ADR 0002 part 1 gains the JSON → text direction, and D1's reason holds for text-only clients too. ADR 0002 is not rewritten; on acceptance its Status line gains "Amended by ADR 0006 (part 1, D1)" and docs/adr/README.md's note says so, as for ADRs 0003–0005.
- **Work** (as issues in the 2.0.0 milestone):
  - #373: the differential check over the contract fixtures' result tables, with call arguments changed on their own, its exemption table and the gaps list; the tests of the shared `pagination_footer`, `truncation_warning` and `notices_block`; the per-model check (v); the targeted `...` test; samples with distinctive values, a notice, a page cut as `page_of_fetch_all` cuts it, a `CreatedNews` whose `summary_given` differs from its summary, and an `UpdatedNews` with a summary and `summary_changed=False`; the description check with its allow-list, over the server instructions too.
  - #368, #367's `...` and the confirmations' published summary: news's gaps closed, and list_news's `offset` description made form-neutral; list_work_package_children's, and the instructions' "From and To lines", when their areas migrate (Q9).
  - The skill's references made form-neutral (requests.md:94-95).
  - docs/versioning.md ("Not breaking", "What a result holds"), ENGINEERING.md ("Architecture"), CONTRIBUTING.md, `/add-tool` step 5 and the `mcp-reviewer` checklist state the rule, the exemption kinds and the description rule.
  - #374: the Desktop and Cowork check on each release candidate stays, now as a check of the rule rather than the only guard; it includes the comparison of answers from the Markdown and from the JSON text.
- **Rules out:** a description, server instruction or skill reference that points at one form only; a published fact only the JSON carries, without an exemption; a text that states what the JSON contradicts (a `...` on a summary that wasn't shortened, caught by the targeted test).
- **Semver:** none. Schemas and payloads are unchanged; the text stays outside the contract; parity fixes are `fix`.
- **Version caps:** none set or changed. fastmcp `<5`, mcp `<3` and pydantic `<3` stay, reviewed in #278 (2027-07).
- **Signals that this is wrong before the revisit:**
  - the exemption table grows faster than the gaps list shrinks, or an area needs more exemptions than shown facts;
  - a Desktop or Cowork check (#374) finds a fact missing although the check passed;
  - Claude Code or Claude Desktop changes which part it gives the model (the Revisit line);
  - a comparison in Desktop shows answers from the JSON text as good as from the Markdown, which makes C cheaper than keeping two forms in step.

## Still unverified

- **Cowork, claude.ai connectors and VS Code:** which part each gives the model.
- **Claude Desktop** is checked in one session, on one build (the latest on 2026-12-06), on macOS, with one text block. That it drops `structuredContent` is inferred from the model's output and behaviour: the messages Desktop received weren't seen, because its log no longer shows payloads (#374).
- **Claude Code after 2.1.311:** which part of a result reaches the model was probed on 2.1.311 (ADR 0002). Releases 2.1.312 to 2.1.337 rest on the changelog and on Claude's MCP Apps quickstart, which names no version.
- **Desktop with two text blocks** (D), and whether any Claude client honours `audience` annotations on tool results (E).
- **The trials** ran on the news area only, outside the repository, with one change per leaf. How many exemptions and reference-ID text changes the other 50 tools need, how many tools need composite or argument-varying adapters, and how long (iv) takes on the full fixture set, are not known.
- **Whether agents answer as well from JSON** as from Markdown, in Claude Code or in Desktop: unmeasured, as in ADR 0002. Nor is it measured how well Desktop's agent answers from the Markdown: the one check found it reading IDs as positions (#368).
- **Tokens:** the size comparisons count characters, not tokens. B's text size is estimated, not rendered.
- **The effort figures** are estimates, and so is how B's recurring per-area cost compares with C's one-off savings.
