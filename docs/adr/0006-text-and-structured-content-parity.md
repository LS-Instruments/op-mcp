# ADR 0006: The text and the structured content carry the same facts

- **Status:** Proposed, 2026-12-06.
- **Issue:** [#373](https://github.com/LS-Instruments/op-mcp/issues/373)
- **Revisit:** 2027-07, with ADR 0002 ([#317](https://github.com/LS-Instruments/op-mcp/issues/317)). Revisit earlier if any of these happens:
  - a client op-mcp targets changes which part of a result it gives the model: Claude Code starts reading the text, Claude Desktop starts reading `structuredContent`, or either reads both;
  - the Cowork check (#374) finds that Cowork gives the model something other than what Claude Desktop gives it;
  - a new MCP specification revision changes what a server SHOULD put in the text next to structured content, or how clients choose between them;
  - a fact reaches one client's agent and not another's although the parity check passed, more than once in a review period;
  - fastmcp 5.0 ships.
- **Scope:** what the text block and `structuredContent` of one result must have in common, how that is checked, and what tool and parameter descriptions may refer to. It amends [ADR 0002](0002-output-contract.md): D1 (the text block) and the rule of part 1 on what the text holds, which today runs in one direction only. Everything else in ADR 0002, and ADRs 0003, 0004 and 0005, stand.

## Context

**Labels:** **[V]** means checked against a primary source, the installed sources, the repository, or one of the trials below. **[I]** means an inference or an estimate. File:line references are to the repository at bcd0838 unless another commit is named; `fastmcp/...` and `mcp_types/...` are fastmcp 4.2.7 and mcp-types 2.3.0 as locked; `tools.mdx` is `docs/specification/<revision>/server/tools.mdx` in the MCP specification repository at e1effa0222 (the commit ADR 0002 used, still the head of `main` on 2026-12-06).

### What ADR 0002 decided

- **Part 1** (0002-output-contract.md:166): "The model is the contract. The Markdown is `render(model)`, a pure function of it. The text never holds a fact the model lacks." ADR 0004 widened it to "except as ADR 0004 allows" [V].
- **D1 (a)** (:246-253, decided at :406): one Markdown text block rendered from the model, departing from the specification's SHOULD (below). The recommendation's reason (:381): "For Claude Code the choice makes no difference … A client that shows only `structuredContent` loses presentation, not facts" [V].
- **Part 6** (:238): each area's migration keeps its Markdown byte-identical; wording changes come later, "because text is not breaking" [V].

The rule runs in one direction: the text holds no fact the JSON lacks. Nothing says the JSON holds no fact the text lacks, because ADR 0002 assumed the agents that matter read the JSON. docs/versioning.md:78-83 says so: "Markdown output is meant to be read by people and agents, not parsed; from 2.0.0 on, what an agent acts on is in the structured content" [V].

### What clients give the model

| Client | What the model gets | Source |
|---|---|---|
| Claude Code 2.1.311 | only `structuredContent`, serialized as JSON; the text block is dropped | ADR 0002, Context (:79-81): the Claude Code probe, and Claude's MCP Apps quickstart, "Check that the server advertises the UI", step 4, "Call the tool and see the structured result" (claude.com/docs/connectors/building/mcp-apps/quickstart.md, re-checked 2026-12-06): "the `tool_result` Claude receives is that JSON object as a string … rather than your `content` text" [V] |
| Claude Desktop 18.35363.2 (46c892), macOS, chat | only the text `content`; `structuredContent` is dropped | the news pilot's Desktop check, op-mcp from the #319 branch over stdio ([#319 comment](https://github.com/LS-Instruments/op-mcp/issues/319#issuecomment-7456623065), 2026-12-06): the model copied `📰 News List (3 items):` byte for byte, and no JSON reached it [V] |
| Cowork | not checked | Cowork sessions run inside Desktop, and Desktop starts op-mcp for them (README.md:209; #374). That Cowork gives the model what Desktop chat gives it is likely but unverified [I]; #374 checks it |
| Tools called from an MCP App view in Claude | the text blocks; `structuredContent` "only when it receives no text at all from `content`" | claude.com/docs/connectors/building/mcp-apps/app-tools.md, "Return text from app tools" (re-checked 2026-12-06) [V]. Not op-mcp's case: op-mcp has no app tools |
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
- **Content annotations.** Content blocks may carry `annotations.audience` (`"user"`, `"assistant"`; schema/2026-07-28/schema.ts:2285-2291 at e1effa0222). For resources the specification says clients can use it to "Filter resources based on their intended audience" and "Prioritize which resources to include in context" (2026-07-28 resources.mdx:379-382) [V]. It doesn't say clients must honour it for tool results, and no Claude client is known to [I].
- **fastmcp 4.2.7** [V]:
  - A tool returning a model gets the model's compact JSON dump as its text block (fastmcp/tools/base.py:535, through `_convert_to_content` and `default_serializer`, :78, :755).
  - A `ToolResult` passes through unchanged (:480-481), so op-mcp's wrapper (openproject_mcp/registry.py:165-176) decides the text alone.
  - A `ToolResult` given only `structured_content` gets that JSON as its text (:176-179): `ToolResult(structured_content={"a": 1, "c": None}).content` is one `TextContent` `{"a":1,"c":null}` (checked against the locked version).
- **Who the client is.** A client names itself in `initialize`'s `clientInfo`, and on 2026-07-28 in each request's `_meta` under `io.modelcontextprotocol/clientInfo`, which clients SHOULD send but may leave out (mcp_types/_v2026_07_28/\_\_init\_\_.py:2822-2829) [V].

### The precedent: arguments, #1 and #36

1.0's wrapped `input` models published an opaque object parameter. A client that serialised object arguments as JSON strings failed every such tool, while Claude Code succeeded (#1, which names the failing client only as one that "stringifies object args"; #374 identifies it as Cowork) [V]. The first fix tolerated both encodings (`CoercibleModel`). The root fix was flat parameters for every tool (#36, PR #85, merged 2026-12-01), and tests/test_tool_params.py:22-41 keeps nested object parameters from coming back [V]. That is the pattern this record proposes for the output: a rule at the root, and a test that keeps it.

### The gaps found so far

All in the news pilot, the only migrated area (5 tools; 50 tools are still in `PENDING`, tests/test_tool_contract.py:44) [V]:

- **#368:**
  - a list whose first page holds every item prints no footer (presentation/common.py:31-32), and the header counts only this page, so a text-only agent can't tell "complete" from "may be more";
  - list_news prints `**{id}. {title}**` (presentation/news.py:57), and Desktop's agent read the IDs as positions;
  - list_news's `offset` description says "the result's page.next_offset (the footer, in the text)" (tools/news.py:49-51), a JSON field name a text-only client never sees.
- **#367:**
  - the detail links to API hrefs by a relative path;
  - `create_news` and `update_news` print "…" after every summary, also one that wasn't shortened (presentation/news.py:98, :107): the text states a truncation the JSON doesn't have;
  - the entry's own headings collide with the tool's.

**The trials** (not in the repository; scripts kept in the session scratchpad). They ran on the recorded responses in tests/contract/fixtures/{15,16,17,18}/ for the four news fixtures that tests/contract/test_contract.py:417-431 maps, with the locked versions:

- **Differential trial.** Each leaf of a recorded HAL response is changed in turn (a number +40, a string suffixed, a trailing ID +40, a timestamp's year −3), mapped and rendered again; a leaf that changes one form and not the other is a parity gap. The same on every major [V]:
  - `get_news`: the author's ID changes only the JSON; the self href changes only the text (the ID in it is the entry's own, which both forms have from the body's `id`).
  - `list_news`: the project's and author's IDs change only the JSON.
  - `create_news`, `update_news`: the project, the author, `createdAt` and the description change only the JSON. Their text shows the ID, the title and the summary.
  - It took about 2 s for all 16 runs, interpreter start included.
- **Model-perturbation trial.** Changing each *published* field of the mapped model and rendering again leaves the text unchanged for the project and author references and `created_at` even in `get_news`, whose text shows them: the renderer prints them from ADR 0004's hidden fields (`project_link`, `author_link`, `created_at_text`), not from the published ones [V]. Also `page.count`, `page.total_exact` and `page.truncated` of a complete list leave the text unchanged [V].
- **Value-in-text trial.** Looking for each JSON leaf's value in the text, with dates and booleans spelled as the renderers spell them, passes values that aren't shown: in `list_news` on 18 the author's ID `1` is "found" in "1 item", and the project's ID `3` in the entry's ID `3` [V]. Short numbers match by coincidence.
- **Description scan.** Result-field names that are not parameter names (`created_at`, `next_offset`, `total_exact`), looked for in every tool and parameter description, find list_news's `page.next_offset`, and a false alarm: `created_at` is also a `sort_by` value of list_work_packages. A search for "footer" adds list_work_package_children's `offset` ("the footer gives the offset of the next page", tools/hierarchy.py:33-34), a tool not yet migrated [V].
- **Size**, news lists rendered from the samples in tests/result_samples.py: 20 items are 2,763 characters of Markdown and 4,041 of compact JSON (fastmcp's form); 100 items 13,326 and 19,723. A single `get_news` on 18 is 273 and 221 [V]. Tokens weren't measured [I: JSON's punctuation and repeated keys likely cost more tokens per character than the Markdown].

Elsewhere the text points at one form too: the skill says "The pagination footer gives the total; no footer means 0 or 1" (plugins/op-mcp/skills/openproject-project-management/references/requests.md:94-95) [V], true of neither form once a tool is migrated: a Claude Code agent sees no footer, and a Desktop agent sees no footer on a complete list of any length.

## Options

Under every option, the output schemas and `structuredContent` are unchanged: no option has a semver impact under ADR 0002 D2, unless its rule is written into the contract (B's last point). The text stays outside the contract (docs/versioning.md:78-83, :150) [V].

### A. Keep things as they are: manual client checks only

The Desktop and Cowork check of #374 runs on every release candidate; gaps are filed as found.
- **Cost:** none now; one manual check per release candidate.
- **Risk:** the gaps above are the pilot's, in 5 of 55 tools. The 50 tools to come each have their own, found one client session at a time, after the area is merged [I]. Nothing stops a description from naming a JSON field again.
- **#277's areas:** unchanged.
- **Semver:** none.

### B. A parity rule, with automated checks

**The rule.**
- *JSON → text:* every fact the published payload carries is readable in the text, in the same tool's answer, unless an exemption says why not.
- *Text → JSON:* the text holds no fact the payload lacks, which ADR 0002 part 1 and ADR 0004 already require.
- *Descriptions are form-neutral:* no tool or parameter description, and no skill reference, points at something only one form has: a JSON field path such as `page.next_offset`, or "the footer".
- *A fact is readable* when the text states it with its meaning: an ID reads as an ID, not as a position (#368). The automated checks can see presence; review sees the reading.

**How it is checked** (the sub-options are alternatives, and may be combined):

- **(i) Declared fields, checked on the model.** A reviewed table in the tests, like ADR 0004's `HIDDEN` (tests/test_results.py:88), lists every published field of every result model as *shown* or *exempt*, with a reason. The test changes each *shown* field on the samples and fixture-mapped models and requires the text to change.
  - Generic, and new fields can't be forgotten: an unlisted field fails, as with `HIDDEN`.
  - The trial shows its catch: where the renderer prints an ADR 0004 hidden twin (`project_link` for `project`), changing the published field alone doesn't change the text. The table must then pair each published field with its hidden twin, and the test change both. A second table to keep [I].
  - The table can't live on the model (`json_schema_extra` would be published in the schema, ADR 0002 part 5).
- **(ii) A generic value-in-text check** on the recorded fixtures: no declarations.
  - The trial shows false passes on short numbers. It also needs a spelling for each type (dates, booleans, hours, truncated summaries), which duplicates the renderers [V/I].
  - Weak as the main check; usable on samples whose values are made distinctive (IDs such as 7301) [I].
- **(iii) Hand-written assertions per tool.** Precise and readable, and they can check the reading (an ID labelled as one). Nothing makes them cover a field added later; they drift as the models grow [I].
- **(iv) A differential check at the source.** For every recorded response on 15–18 that a contract test maps (the `NEWS_RESULTS` table, tests/contract/test_contract.py:417-431, grown by each area), change each leaf of the HAL response, map and render again, and require the two forms to change together. An exemption table, keyed by tool and HAL path with its kind and reason, lists what may change one form only.
  - Both directions in one check, with no per-field declarations and no knowledge of the renderers: it sees through ADR 0004's hidden fields because it starts before the mapper [V, trial].
  - It found every missing value above (the IDs, and the create and update confirmations' project, author, time and description), on all four majors, in about 2 s [V].
  - It doesn't find #368's silent complete list: making the list incomplete changes both forms (the footer appears), so nothing changes one form only. Nor does it find #367's "…", which is constant text [V/I].
  - Its exemptions are of a few kinds [I]: an ADR 0004 form (the self href: the text changes, the JSON doesn't, because the entry's ID is the body's `id`); a value abridged in a list and whole in the detail tool; a machine label the text says in words (a notice's `code`).
  - Its limits:
    - it sees only what the fixtures hold: a value null in every fixture is not changed, so the samples (and (i) or (iii)) cover nulls and rare shapes;
    - a change that keeps the rendered form passes unnoticed: changing only the time of day of `createdAt` doesn't change the list's text, which shows the date (so precision is a scope question, below);
    - facts that come from the call (the offset, `summary_given`) or that op-mcp computes (notices, `total_exact`) need the arguments changed too;
    - it can't see whether a fact reads right (#368's IDs as positions).
- **The shared pieces, checked once.** `Page` and `Notice` are shared by every list (ADR 0002, D3), and so are their renderers (presentation/common.py). Hand-written tests of `pagination_footer` and `notices_block` over every combination of `Page` values (complete, more to come, a lower bound, cut at the safety limit, past the end) check the paging facts for every list at once, including the complete list that (iv) can't see [I].
- **The description check**, under any sub-option: a unit test scans every tool and parameter description for result-field paths and names that aren't parameter names, and for form words ("footer", "structuredContent", "JSON"), with a reviewed allow-list for input values that share a name with a field (`created_at` as a `sort_by` value) [V, scan trial]. The skill's references are checked by review, or by the same scan over `plugins/op-mcp/skills/` [I].

**Consequences.**
- **ADR 0002:** part 1's rule gains its other direction, and D1's reason ("loses presentation, not facts") then holds for both kinds of client. D1's choice itself, one Markdown block, stands.
- **ADR 0002 part 6 (byte-identical migrations) collides with the rule:** closing a gap in the JSON → text direction adds text. The gaps then either wait in a shrinking list (like `PENDING`) and close in a text pull request after each migration, or each migration is allowed to add text. Which is a maintainer question (Q6).
- **ADR 0004** stands. Its hidden fields are the source of the text's forms; under (iv) its "sent" kind is an exemption kind. Its one exception, a program's or portfolio's kind visible only in its href, is a text → JSON gap the exemption table would carry, or that ADR 0004's option (e), publishing the kind, closes.
- **Cost** [I]: the check and its tables, about 1–2 days; per area, an exemption review and the text changes its gaps need. For news: #367 and #368, plus the create/update confirmations (project, author, time, description). The text changes are `fix`.
- **#277's areas:** each area's pull request adds its fixtures to the differential table and its fields to the exemption table, and passes the description check. The text changes come with it or right after it (Q6).
- **Semver:** none while the rule stays outside the contract: the text remains free to change, and a parity fix is a `fix`. If the maintainers want text-only clients to be able to rely on it, docs/versioning.md can promise it: then removing a published fact from the text becomes breaking (Q8). Either way docs/versioning.md:78-83 ("what an agent acts on is in the structured content") is corrected, a `docs(versioning)` change.

### C. The text block carries the serialized JSON

What the specification's SHOULD asks for, and fastmcp's default: the wrapper returns `ToolResult(structured_content=dump)`, or the model itself, and the text is the compact JSON (Context) [V].
- **Parity is complete and needs no check:** both forms are the same bytes. The description check still applies (no "footer" to point at), but descriptions may then name JSON fields freely.
- **It reverses ADR 0002 D1 (a)**, decided on 2026-12-06, which kept the Markdown because "the Markdown is what op-mcp's answers, skill and tests are built on". The presentation layer, ADR 0004's hidden fields and the byte-identical migrations lose their purpose. ADR 0004 would be superseded, and the test suite's text assertions rewritten [V/I].
- **Desktop and Cowork users:** their agent reads JSON, as Claude Code's does. Whether answers are as good from JSON is the open question ADR 0002 left to the pilot (:381, :449) and that no one has measured [I]. A person reading a raw tool result in Desktop's UI sees JSON.
- **Size:** news lists are about 1.46× the Markdown's characters (4,041 against 2,763 for 20 items); a detail is about the same or smaller (221 against 273) [V]. Null fields are sent as `null`; the Markdown leaves them out.
- **#367 and #368** become moot for the text. Their facts are in the JSON; the reading problem moves to field names and descriptions.
- **Variant C2:** the JSON for text-only clients, the Markdown for nobody. That is C; Markdown kept only for tests has no reader.
- **#277's areas:** each migration stops at the model; no renderer. The 5 news renderers are deleted.
- **Semver:** none (text). Every client's agent sees a different answer, a CHANGELOG matter.

### D. Two text blocks: the Markdown and the JSON

ADR 0002's D1 (b), declined on 2026-12-06 for doubling the tokens of clients that forward every block (:248, :381).
- **What each client then gives its model:**
  - Claude Code: unchanged, only `structuredContent` [V, as for D1 (a)].
  - Claude Desktop: likely both blocks, since it passes the text content [I: checked with one block only].
- **Parity of facts is complete** for Desktop, as in C. The Markdown stays as the presentation.
- **Size for Desktop:** the Markdown plus the JSON, about 2.5× the Markdown for news lists (6,804 against 2,763 characters for 20 items) [V/I]. Two statements of the same facts may disagree in a way that misleads, for example a list footer the Markdown omits and a `next_offset` the JSON has; only parity prevents that [I].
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
- It treats a symptom in one client the way `CoercibleModel` did for #1, not the root.
- Rejected here; listed because the platform offers it.

### Technologies the options rely on

No option adopts a technology. A keeps and B, C, D, E rely on the same platform as ADR 0002 (0002-output-contract.md:364-375), and every option relies on client behaviour that isn't documented:

| Component | Version today | Latest | Declared range | Support horizon / end of life | Alternatives |
|---|---|---|---|---|---|
| MCP specification: the SHOULD on serialized JSON in a `TextContent` block; content `annotations.audience` (E) | served: 2024-11-05 to 2025-11-25 through `initialize`, 2026-07-28 per request (mcp_types/version.py:24-44) | 2026-07-28; a `draft` with the same SHOULD (tools.mdx:505 at e1effa0222, 2026-12-03; checked 2026-12-06) | set upstream by the mcp SDK (docs/versioning.md:195, :213-214) | follows the revisions the SDK serves | — |
| fastmcp: `ToolResult` passthrough; the JSON dump as the default text (C) | 4.2.7 (uv.lock) | 4.2.7, 2026-12-04 (PyPI, checked 2026-12-06) | `>=4.2.7,<5` (pyproject.toml:27); cap reviewed in #278 (2027-07) | as in ADR 0002: 4.x and 3.x supported; minors may break deliberately | the mcp SDK's own server (ADR 0001, "Not now") |
| mcp / mcp-types: the protocol revisions and `clientInfo` (F) | 2.3.0 (uv.lock) | 2.3.0, 2026-10-02 (PyPI, checked 2026-12-06) | `>=2.3,<3` (pyproject.toml:28); cap reviewed in #278 (2027-07) | as in ADR 0002: semver; 2.x gets features and fixes | — |
| Claude Code: gives the model only `structuredContent` | 2.1.311 (probe, ADR 0002) | not checked | none: a client, not a dependency | undocumented in Claude Code's own docs; stated in Claude's MCP Apps quickstart (Context) | — |
| Claude Desktop: gives the model only the text | 18.35363.2 (46c892), macOS (#319 check) | not checked | none: a client | undocumented; Cowork unchecked (#374) | — |

No option sets or changes a version cap.

## Recommendation

**B, a parity rule with automated checks: the differential check (iv), the shared pieces' tests, and the description check, with review for the reading.**

- **Why a rule.** Both forms reach real agents, each alone (Context). ADR 0002 made the text a pure function of the model, so the text → JSON direction largely holds by construction and by ADR 0004's tests; constant text the renderer adds, such as #367's "…", is what review and the check still have to catch. The missing half is JSON → text, and the pilot shows it fails in 4 of 5 news tools today [V]. A, manual checks, finds gaps one Desktop session at a time and after the area is merged. #1 showed what a client-specific gap costs and that a root fix with a guard test ends it.
- **Why not C.** C gives parity for free but reverses D1 the day after it was decided, without the evidence ADR 0002 asked for: that agents answer as well from JSON. It throws away the presentation layer, ADR 0004 and the text tests. If the release-candidate tests (ADR 0001 §5) show Claude Code's answers from JSON as good as from Markdown, C becomes cheap to revisit: the models and the payload are the same under B.
- **Why not D.** D fixes Desktop's facts at about 2.5× its tokens on lists, for every call, and still needs B's description check. It is the fallback if B's text changes turn out too costly or the exemptions too many. E needs a client check first, and F treats a symptom.
- **Why (iv).** It is the only mechanism in the trials that found every missing value, in both directions, on all four majors, without declaring each field and without knowing about ADR 0004's hidden twins; and it reuses the fixture tables the contract tests already keep [V]. What it can't see is covered elsewhere: the paging facts, #368's complete list included, by the tests of the shared `pagination_footer` and `notices_block`, once for every list; the nulls and shapes the fixtures lack by the samples, with distinctive values (ii). Hand-written assertions (iii) stay where only a person can judge the reading.
- **Scope of the rule, proposed:**
  - every published leaf value: IDs, names, dates and times, totals and the page (`total`, `total_exact`, `next_offset`, `truncated`, and whether the list is complete), and every notice's message;
  - exemptions by kind, each in the table with a reason: ADR 0004's forms; values abridged in a list and whole in its detail tool, where the text says that it abridged them; a notice's `code` and `field` (the message says them in words);
  - a timestamp is a fact to the precision the payload carries only in a detail view; in a list the date is enough (Q1).
- **When it is required.** The check lands now, with news's gaps in a shrinking list (as `PENDING` does) and the description check passing. #368 and #367's "…" close news's gaps. Each #277 area keeps its migration byte-identical, as ADR 0002 part 6 requires, records its gaps in the list, and closes them in a text pull request before the next area starts. The list is empty before the 2.0.0 release pull request (Q6).
- **Outside semver.** The rule is an engineering rule, enforced by tests, not a promise in docs/versioning.md: the text stays free to improve. docs/versioning.md:78-83's "what an agent acts on is in the structured content" is corrected to say text-only clients' agents act on the text, which carries the same facts.

## Decision

Empty while the status is Proposed. The maintainers write what they decided,
and say where it differs from the recommendation.

**The questions for the maintainers:**

1. **What counts as a fact.** Every published leaf value, or a narrower list (IDs, names, dates, totals, the page, notices)? A timestamp to the second, or the date in lists? Are a notice's `code` and `field` facts the text must state?
2. **Directions.** Both (JSON → text, and text → JSON as today), or JSON → text only, leaving text → JSON to ADR 0002 part 1 and ADR 0004 as now?
3. **Exemptions.** Which kinds are allowed (ADR 0004 forms, values abridged in lists, machine labels), and does each entry need a reason that review approves, like `HIDDEN`?
4. **ADR 0004's workspace-kind exception** (a program's or portfolio's kind only in its href): an exemption, or publish the kind (ADR 0004, option (e), additive)?
5. **The mechanism.** (iv), the differential check at the source, with the shared pieces' tests, as recommended; or (i), declared fields with their hidden twins; or (iii), per-tool assertions; or a combination?
6. **When it becomes required for #277's areas.** (a) Each area's migration passes the check, which relaxes ADR 0002 part 6's byte-identical rule to allow added text; (b) as recommended: migrations stay byte-identical, their gaps go in a shrinking list closed by a text pull request per area, and the list is empty before the 2.0.0 release; or (c) after #277's closing pull request?
7. **Descriptions and the skill.** Is the description check a unit test over tool and parameter descriptions only, or over the skill's references too (requests.md:94-95)?
8. **Semver.** Does the rule stay an engineering rule outside the contract, as recommended, or does docs/versioning.md promise text-only clients that every published fact is in the text, so that removing one from the text becomes breaking?
9. **#367 and #368.** Do they fold into this work as news's first application (#368's complete-list statement, IDs and descriptions; #367's "…"), with #367's web links and headings left as text quality outside the rule?
10. **Alternatives kept open.** Is D (a second, JSON text block) the agreed fallback if the exemptions or text changes grow, and does E (audience annotations) get a client check under #374?

## Consequences

If the recommendation is accepted:

- **What is amended:** ADR 0002 part 1 gains the JSON → text direction, and D1's reason holds for text-only clients too. ADR 0002 is not rewritten; on acceptance its Status line gains "Amended by ADR 0006 (part 1, D1)" and docs/adr/README.md's note says so, as for ADRs 0003–0005.
- **Work** (as issues in the 2.0.0 milestone):
  - #373: the differential check over the contract fixtures' result tables, its exemption table and the gaps list; the tests of the shared paging and notices text; samples with distinctive values; the description check with its allow-list.
  - #368 and #367's "…": news's gaps closed, and list_news's and list_work_package_children's `offset` descriptions made form-neutral.
  - The skill's references made form-neutral (requests.md:94-95).
  - docs/versioning.md ("Not breaking", "What a result holds"), ENGINEERING.md ("Architecture"), CONTRIBUTING.md, `/add-tool` step 5 and the `mcp-reviewer` checklist state the rule, the exemption kinds and the description rule.
  - #374: the Desktop and Cowork check on each release candidate stays, now as a check of the rule rather than the only guard.
- **Rules out:** a description or skill reference that points at one form only; a published fact only the JSON carries, without an exemption; a text that states what the JSON contradicts (a "…" on a summary that wasn't shortened).
- **Semver:** none. Schemas and payloads are unchanged; the text stays outside the contract; parity fixes are `fix`.
- **Version caps:** none set or changed. fastmcp `<5`, mcp `<3` and pydantic `<3` stay, reviewed in #278 (2027-07).
- **Signals that this is wrong before the revisit:**
  - the exemption table grows faster than the gaps list shrinks, or an area needs more exemptions than shown facts;
  - a Desktop or Cowork check (#374) finds a fact missing although the check passed;
  - Claude Code or Claude Desktop changes which part it gives the model (the Revisit line);
  - release-candidate tests show answers from JSON as good as from Markdown, which makes C cheaper than keeping two forms in step.

## Still unverified

- **Cowork, claude.ai connectors and VS Code:** which part each gives the model. Claude Desktop is checked on one version, on macOS, with one text block.
- **Desktop with two text blocks** (D), and whether any Claude client honours `audience` annotations on tool results (E).
- **The trials** ran on the news area only, outside the repository, with one change per leaf. How many exemptions the other 50 tools need is not known.
- **Tokens:** the size comparisons count characters, not tokens.
- **Whether agents answer as well from JSON** as from Markdown: unmeasured, as in ADR 0002.
- **The effort figures** are estimates.
