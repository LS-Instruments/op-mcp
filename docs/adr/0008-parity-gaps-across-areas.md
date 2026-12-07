# ADR 0008: When the parity gaps of #277's areas are closed

- **Status:** Accepted, 2026-12-07. The decisions are in [Decision](#decision).
- **Issue:** [#466](https://github.com/LS-Instruments/op-mcp/issues/466)
- **Revisit:** 2027-01 ([#470](https://github.com/LS-Instruments/op-mcp/issues/470)), or earlier if any of these happens:
  - 2.0.0 is released: `PENDING` and `GAPS` are then empty, #277's areas are done, and this record has nothing left to govern;
  - `main` fails after two overlapping area pull requests have both merged, more than once;
  - resolving the conflicts between two areas in progress takes longer than the overlap saves, as the area durations below would show;
  - a 2.0.0 release candidate is delayed because gaps were left for the end.
- **Scope:** when the parity gaps that an area's byte-identical migration records (ADR 0006) are closed, and how many of #277's areas may be in progress at once. It amends [ADR 0006](0006-text-and-structured-content-parity.md), decision Q7, and the Work item that follows from it. Everything else in ADR 0006 stands, and so do [ADR 0002](0002-output-contract.md) (part 6, the byte-identical migrations, and D5 (d)) and ADR 0004.

## Context

**Labels:** **[V]** means checked against the repository, its git history, GitHub (issues, pull requests, the milestone) or a run of the tests. **[I]** means an inference or an estimate. File:line references are to `main` at 04bb529 unless another commit is named.

### What ADR 0006 decided, and what it already noted

- **Q7, the options** (0006-text-and-structured-content-parity.md:266-270): (a) each area's migration passes the parity check, which relaxes ADR 0002 part 6's byte-identical rule to allow added text; (b1) migrations stay byte-identical, each area's gaps go in a shrinking list, "closed by a text pull request before the next area starts"; (b2) migrations stay byte-identical, "the gaps list carries over between areas and must be empty before the 2.0.0 release pull request"; (c) the rule applies after #277's closing pull request [V].
- **Q7, the decision** (:333): (b1). "The list is empty before the 2.0.0 release pull request." Its Work item (:347) repeats it for each #277 area, with Q8's move of the area's byte-identity tests off utils/formatting.py [V].
- **The cost was stated when it was decided.** Under option B's consequences (:173): closing an area's gaps "before the next area starts" adds a gate between areas "that ADR 0002 D5 (d) (0002:410) doesn't have: areas then run one after another, each waiting on a text pull request". The Recommendation repeats it (:307: "That serializes the areas, which ADR 0002 D5 (d) doesn't; (b2), carrying the list over until the 2.0.0 release pull request, avoids it"; :316) [V].
- **Why there are gaps at all.** ADR 0002 part 6 (0002-output-contract.md:238): "Each area's migration keeps the Markdown byte-identical, so today's text assertions guard the move (ENGINEERING.md principle 1). Wording changes come later, because text is not breaking." ADR 0006 named the collision (:162): closing a gap in the JSON → text direction adds text, so the gaps either wait in a shrinking list or each migration may add text [V].

### What ADR 0002 says about the order of the areas

- **D5 (d), decided** (0002:410): "the infrastructure and the news pilot now; every other area right after its #274 conversion, never on the same area at the same time." The rule is about #274 and #277 on the same area. It says nothing about two areas at once. #274 is closed [V].
- **The order** (0002:302-313) is listed under Options, as "Proposed pull requests after the infrastructure and the pilot [I], in order": 1 versions + connection, 2 attachments, 3 time entries, 4 users + memberships, 5 work-package reads + hierarchy, 6 sprints, 7 work-package reference lists + activities, 8 work-package writes and reports, 9 relations, 10 projects, 11 the closing pull request. The Decision (0002:401-412) doesn't fix an order; #277's checklist follows this one ([#277 comment](https://github.com/LS-Instruments/op-mcp/issues/277#issuecomment-7447243816)) [V].

### Where #277 stands

- **41 of the 55 tools are in `PENDING`** (tests/test_tool_contract.py:44-95): work packages 12, projects 5, users 4, memberships 5, hierarchy 1, relations 5, time entries 5, sprints 4 [V].
- **Done:** the news pilot (5 tools); area 1, versions + connection (4 tools): migration [#430](https://github.com/LS-Instruments/op-mcp/pull/430), text [#436](https://github.com/LS-Instruments/op-mcp/pull/436); area 2, attachments (5 tools): migration [#451](https://github.com/LS-Instruments/op-mcp/pull/451), text [#453](https://github.com/LS-Instruments/op-mcp/pull/453). `GAPS` holds no entry of these areas: each section says its text pull request closed them (tests/parity_lists.py:67-80) [V].
- **Area 3, time entries (5 tools),** is being built on a branch, `feat/277-time-entries`; nothing of it is merged, and no pull request for it is open on 2026-12-07 [V].
- **After area 3, 36 tools in 7 areas, then the closing pull request:** users + memberships (9 tools); sprints (4); relations (5); projects (5); and the 12 work-package tools plus `list_work_package_children` (13), spread over areas 5, 7 and 8 [V for the counts; the split of the 13 between those three areas follows ADR 0002's area names and is not fixed tool by tool]. #466's "8 areas left after area 3" counts the closing pull request [V].

**How long an area takes**, from its migration branch to its text pull request merged:

| Area | Tools | Migration branch created | Migration merged | Text merged | Start to text merged |
|---|---|---|---|---|---|
| 1 versions + connection | 4 | about 2026-12-06T20:32+01:00 [I] | #430, 2026-12-06T23:59:40+01:00 [V] | #436, 2026-12-07T01:58:54+01:00 [V] | about 5.5 h [I] |
| 2 attachments | 5 | about 2026-12-07T04:52+01:00 [I] | #451, 2026-12-07T09:03:55+01:00 [V] | #453, 2026-12-07T11:59:20+01:00 [V] | about 7 h [I] |

The merge times are those of the merge commits on `main` (aefa674, d4c6323, 2ed6a13, 7cbde5d) [V]. The start times are from the maintainers' session log and the branches' creation in their clone, not from GitHub [I]. Each text pull request took about 2 h (area 1) and 3 h (area 2) from its migration's merge to its own; under (b1) the next area couldn't start during that time. Between area 1's text merge and area 2's branch about 3 h passed, spent on other work [I].

### How the gates are enforced today

- **`PENDING`:** `test_no_tool_is_pending_from_2_0_0` (tests/test_tool_contract.py:149-154) fails while a tool is pending and the version is 2.0.0 or later [V].
- **`GAPS`:** `test_no_gap_is_listed_from_2_0_0` (tests/test_parity.py:166-172) fails, from the same version on, while `GAPS` or a `DESCRIPTIONS_ALLOWED` entry of kind "issue" is left [V].
- **Both already fail a 2.0.0 release candidate**, not only the release pull request. Both read the version with `_release` (tests/test_tool_contract.py:145-146), which takes the first three numbers, so `2.0.0rc1` reads as `(2, 0, 0)`; tests/test_tool_contract.py:160 asserts it. A candidate is a commit of `main` plus its version, set by scripts/set_version.py, and its tests run twice: in the candidate's step 1 (CONTRIBUTING.md, "Release candidates") and in the Release workflow's build job, on every run, dry runs included (.github/workflows/release.yml:288-291). CONTRIBUTING.md already says it for `PENDING` ("A 2.0.0 candidate fails its tests while a tool is still pending", "Release candidates", :1124-1126), but not for `GAPS` [V]. The docstrings and docs still name the release pull request or the release as the deadline: "before the 2.0.0 release pull request" (tests/test_parity.py:167, tests/parity_lists.py:11, CONTRIBUTING.md:389-390), "before 2.0.0 is released" (tests/test_tool_contract.py:21-22) and "the release pull request, which sets the version, fails while a tool is still pending" (:150-152) [V].
- **It is a late gate.** `main` carries 1.x, so neither test enforces anything on `main` or on an area's pull request: they fire first on the first 2.0.0 candidate attempt. Nothing fails while the lists shrink, and a gap left over shows up only as a failed candidate. `GAPS` and `PENDING` stay readable on `main` all along [V for the gate; I for the consequence].
- **A final needs a candidate, and a fix after the candidate needs another.** The release pull request's dry run refuses a final with no candidate (scripts/release_checks.py:283) and a final with a releasable change since the last candidate's base (:308). Parity text pull requests are `fix` (ADR 0006, Consequences, :354), so a gap found after rc1 (by the client check of #374, for example) means an rc2 and its end-to-end tests again. A gap still listed can't outlast rc1: the candidate's own tests and the build job fail, so it delays rc1 instead [V].
- **"Before the next area starts" has no test.** It is a process rule, kept by review and stated in CONTRIBUTING.md:386-390, .claude/agents/mcp-reviewer.md:279, tests/parity_lists.py:16 and #277's checklist [V]. Two more places cite Q7 (b1) only for the byte-identical migration, which (b2') keeps: openproject_mcp/presentation/common.py:58-61 and tests/test_parity.py:1128-1129 ("(ADR 0006, Q7 (b1))") [V].

### How the parity check reads two areas' gaps

`compare` (tests/parity.py:991-1016) fails a finding that neither `EXEMPT` nor `GAPS` lists ("new: …") and a `GAPS` entry that nothing finds any more ("fixed, still in GAPS: …"). Keys are `(scope, where, effect)`, and an area's scope is a tool name, so two areas' gaps sit side by side without being confused [V]. One key is shared: `("pagination_footer", "complete list", NOT_IN_TEXT)`, #368's complete-list gap (tests/parity_lists.py:54-66), whose reason names each area that has turned the statement on for its lists; each area's text pull request edits that same string [V]. Lists opt in per call with `say_complete=True`, and the shared default stays as it is (presentation/common.py:39-60), so an area's text pull request needn't change presentation/common.py [V].

`main`'s ruleset doesn't require a branch to be up to date before it merges (CONTRIBUTING.md:1252-1254) [V]. Two pull requests that each pass against an older `main` can therefore merge and leave `main` failing: an area's migration records its gaps against the shared pieces as they were, and the other area's text pull request may change what a shared piece prints [I].

### What an area touches

From the diffs of the four merges (`git diff --stat <merge>^1 <merge>`) [V]:

- **Every migration** (#430, #451): its own `results/`, `mapping/`, `presentation/` and `tools/` modules; the shared production modules `presentation/__init__.py` (registering the renderers), `openproject_mcp/compat.py` (#430: +56 lines), `openproject_mcp/api/types.py` (#451 appended its `Attachment` TypedDict at the end of the file), and `mapping/base.py`, `mapping/__init__.py` and `mapping/news.py` (#430); `utils/formatting.py` (the old text, kept for the byte-identity tests: +91 and +75 lines); the shared test files `tests/parity_lists.py`, `tests/result_cases.py`, `tests/result_samples.py`, `tests/contract/test_contract.py`, `tests/test_tool_contract.py` (`PENDING`, −6 lines each), and others such as `tests/test_mapping.py` (#430) and `tests/test_work_package_refs.py` (#451); and the two generated files, `docs/tools.md` (+68, +75) and `tests/snapshots/tools_list.json` (+473, +420).
- **Every text pull request** (#436, #453): its own presentation module, `utils/formatting.py` (its old text removed: −91, −75), `tests/parity_lists.py` (its gaps removed), `tests/contract/test_contract.py`, and its own tests. #436 also changed `openproject_mcp/compat.py`, its own `mapping/versions.py` and `results/versions.py`, the shared `tests/result_samples.py`, and `tests/parity.py` (+96: a new check of boolean findings), `tests/test_parity.py`, CONTRIBUTING.md, `/add-tool` and the `mcp-reviewer` checklist. A text pull request can also change a tool's docstring, as #453 did in `tools/attachments.py`, and then regenerates `docs/tools.md` and the `tools/list` snapshot.
- **Not touched by any of the four:** `presentation/common.py`, last changed by the news text work (2eccf5d, 2026-12-06), and the skill (`plugins/op-mcp/skills/`), whose changes since 2026-12-06 came from other issues [V].
- **The three work-package areas (5, 7, 8) share one tool module:** all 12 work-package tools are in openproject_mcp/tools/work_packages.py (`list_work_packages` at :124 to `list_work_package_activities` at :1924) [V]. #277's Q4 also names a relation's two ends once for the relations tools and for `delete_work_package`'s deletion report ([#277 comment](https://github.com/LS-Instruments/op-mcp/issues/277#issuecomment-7455140848)), so areas 8 and 9 share a decision on that shape [V/I].

### What forces the decision now

The maintainers asked for this record on 2026-12-07 (#466), which names the gate between areas as 2.0.0's critical path [V]. The 2.0.0 milestone's scope was frozen on 2026-12-07 (its description: a new finding joins only if it is a regression in 2.0.0's own changes, leaks data, or blocks a release candidate), so #277's areas, one after another, are the longest chain to the first candidate [V for the freeze; I for the critical path]. Until this record is accepted, the areas stay one at a time under (b1) (#466) [V].

## Options

Under every option the output schemas and `structuredContent` are unchanged, and so is the text that ships in 2.0.0: each gap is closed before 2.0.0 under every option. The difference is when and in what order the work happens. **No option has a semver impact** under docs/versioning.md: this is a process rule and a test gate, not a change to the tool contract or the operator interface [V/I].

**The projection** used below [I]. Areas 1 and 2 took about 1.4 h per tool from branch to text merged (5.5 h for 4 tools, 7 h for 5). It assumes that rate holds for the 36 tools after area 3 (about 50 h of area work), that the work runs without the idle gaps between areas, and that review keeps up. It likely understates the work-package areas: the 12 tools carry the typed change reports and the allowed-values report (#277 Q3), the largest models of #277. It rests on two small areas.

### (b1) Keep things as they are: one area at a time

Each area's migration and its text pull request run before the next area's migration starts.
- **Critical path:** the sum of the areas, about 50 h after area 3 under the projection [I], plus whatever waits between areas.
- **Conflicts:** none between areas: one area's files are in flight at a time [V/I].
- **Review:** one #277 pull request open at a time.
- **The gate:** held by review only, as today (Context) [V].
- **Each migration starts from the previous area's text work**, including any change to the parity check or the recipes: #436 added a check to tests/parity.py and changed `/add-tool` and the `mcp-reviewer` checklist, and area 2 started from that (Context) [V].
- **Semver:** none.

### (b2) As ADR 0006 described it: the gaps carry over, areas overlap freely

The gaps list carries over between areas, with no limit on how many areas are in progress; the list is empty before the 2.0.0 release pull request (0006:269).
- **Critical path:** as short as the areas allow; the gate between areas is gone [I].
- **The end gate is in effect the first candidate already:** the tests fail a 2.0.0 candidate with a gap left (Context), so "before the release pull request" can't be met any later than rc1 [V]. A gap still listed delays rc1; only a gap found after rc1 needs an rc2 (Context) [V]. The gate fires first on the first candidate attempt, since `main` carries 1.x (Context) [V].
- **Conflicts and review grow with the number of areas at once:** every area adds a section to the same shared test files, and the generated files change in every migration. With three or more areas at once, two work-package areas would be in progress together on one tool module, and text pull requests would bunch up at the end, before rc1 [I].
- **Semver:** none.

### (b2') The recommended variant: at most two areas at once, the gaps closed before 2.0.0rc1

- **At most two areas in progress at once.** An area is in progress from its migration branch's creation until its text pull request is merged.
- **Each area's text pull request still follows its own migration.** Migrations stay byte-identical: ADR 0002 part 6 is unchanged, and so is ADR 0006 Q8 (each text pull request moves its area's byte-identity tests off utils/formatting.py).
- **Every `GAPS` entry is closed, and `PENDING` is empty, before the first 2.0.0 release candidate (2.0.0rc1)**, not only before the release pull request. So the candidate tested end to end (the Claude Desktop and Cowork client check of #374 and, as 2.0.0 changes the skill, the agent evals and the skill acceptance test; CONTRIBUTING.md, "Releasing" and "Release candidates", step 4) carries the final text. This is what the tests already enforce (Context); the record makes it the rule, and the docstrings and docs say so.
- **Merging two overlapping pull requests.** The later of two pull requests from different areas merges `main` into its branch and passes CI before it merges, because the ruleset doesn't require it (Context). Conflicts in the generated files are regenerated, not merged by hand: `docs/tools.md` with `uv run python -m openproject_mcp.utils.tool_docs`, the `tools/list` snapshot with `UPDATE_SNAPSHOTS=1 uv run pytest tests/test_tools_list_snapshot.py` (`tool_docs`: CONTRIBUTING.md, "Checks to run locally", :146; the snapshot: CONTRIBUTING.md, "Code layout", :329, and tests/test_tools_list_snapshot.py:9). In the shared modules that each area appends to (`api/types.py`, `compat.py`, `presentation/__init__.py`) and in the shared test files each area keeps its own block, so a conflict there is resolved by keeping both. Any other conflict, in `mapping/base.py` for example, is resolved by hand and re-checked by CI once `main` is merged in.
- **The shared `GAPS` key** (#368's complete list) is edited by each text pull request: the later one rewrites its sentence on top of the other's [V/I].
- **A shared change lands mid-flight.** A check or recipe change made by one area's text pull request (as #436 changed tests/parity.py) can add "new: …" findings to the other area's migration once it merges `main`; that migration absorbs it mid-flight [I].
- **Critical path:** under the projection, the migration of the next area runs while the previous area's text pull request is written and reviewed. That removes at least each text pull request's span (about 2–3 h per area, about 15–20 h over the 7 areas after area 3) from the chain; pairing whole areas could at best halve it, to about 25 h. A realistic estimate is about 30–35 h against about 50 h under (b1), before what conflicts and a shared review queue add [I].
- **How the rule is checked:**
  - *The end gate:* `test_no_gap_is_listed_from_2_0_0` and `test_no_tool_is_pending_from_2_0_0` already fail at 2.0.0rc1 (Context). No new test is needed; what changes is their docstrings and messages ("before the first 2.0.0 release candidate"), and CONTRIBUTING.md's sentence. `test_the_release_is_read_from_the_version` (tests/test_tool_contract.py:157-161) already pins that a candidate's version counts.
  - *The limit of two:* a process rule, kept by review and by #277's checklist, as (b1)'s gate is today. A test could check part of it: that `GAPS` names the tools of at most two #277 areas, with the shared key left out. It would need a table from tool to #277 area (the code areas of `openproject_mcp.tools.AREAS` don't match #277's: work packages span three #277 areas, users and memberships are one), and it can't see an area whose migration isn't merged yet, or one whose migration recorded no gap. It is proposed as optional (Q4), not as the guard.
- **Semver:** none.

### (a) Let each migration add text

ADR 0006's other option (0006:267): each area's migration passes the parity check itself, so there are no gaps and no text pull requests.
- **Critical path:** the shortest per area: one pull request each [I].
- **Why it is not recommended:** it collides with ADR 0002 part 6. A byte-identical migration is a behaviour-preserving change guarded by today's text assertions (ENGINEERING.md, principle 1, "Safety net before change"); a migration that also changes the text mixes the behaviour-preserving move with a change of behaviour, which ADR 0002 part 6 (0002:238) rules out and ENGINEERING.md principles 1 and 3 (small, independent changes) argue against [V]. It resembles the mix ADR 0002 D5 (b) avoided, though D5 (b) was about #274's refactor and #277's contract change in one pull request (0002:293-294) [I]. It would also amend ADR 0002 part 6 and ADR 0006 Q8, and move each area's byte-identity tests off utils/formatting.py in the migration itself. The two areas done so far each took a text pull request of about 2–3 h; (b2') takes most of that off the critical path without giving up the guard [V/I].
- **Semver:** none.

ADR 0006's option (c), the rule only after #277's closing pull request, is not reopened: the check runs on every pull request, and areas 1 and 2 closed their gaps under it [V].

### Technologies

No option adopts a technology, or keeps one it depends on: this record changes a process rule and the wording of two test gates. The template's evaluation table doesn't apply. No option sets or changes a version cap.

### Open decisions

1. **The option:** (b1), (b2), (b2') or (a)?
2. **The limit:** under (b2'), two areas at once, or another number?
3. **Work-package areas:** may two of areas 5, 7 and 8 be in progress at once, though they share openproject_mcp/tools/work_packages.py? If not, may a later area start ahead of ADR 0002's order when the next one would pair two work-package areas (7 and 8): projects (10), for example? Relations (9) shares the shape of a relation's ends with area 8 (#277 Q4), so it is a weaker candidate for that.
4. **Checks:** only the wording of the two end gates, or also the optional test that `GAPS` names the tools of at most two areas?

## Recommendation

**(b2'): at most two areas in progress at once; each area's text pull request after its own migration; every gap closed and `PENDING` empty before 2.0.0rc1; ADR 0002 part 6 unchanged.**

- **Why not (b1).** Its gate between areas is the one ADR 0006 already said ADR 0002 doesn't have (Context), and it costs each area's text pull request, about 2–3 h so far, on the critical path, seven more times [I]. Nothing in ADR 0002 needs the areas one at a time: D5 (d) is about #274 and #277 on the same area (Context).
- **Why not (b2) as written.** Its end gate is already rc1 in practice (Context), so writing "the release pull request" only misstates it. Without a limit, conflicts in the shared files and the review queue grow with every area at once, and text pull requests can bunch up before rc1; a gap left for the end delays rc1, and the late gate gives no earlier signal [V/I].
- **Why two.** Two lets the next area's migration run while the previous area's text pull request is written and reviewed, which is where (b1) waits. It keeps at most two #277 pull requests open, one per area, so the shared files have at most two sections in flight [I].
- **Why not (a).** It gives up the byte-identical safety net of ADR 0002 part 6 for a saving that (b2') mostly gets anyway (Options).
- **The answers this recommendation proposes to the open decisions:**
  - Q1: (b2');
  - Q2: two;
  - Q3: two work-package areas aren't in progress at once; where ADR 0002's order would pair areas 7 and 8, projects (10) may start ahead. The order was a proposal (0002:302), not a decision, so this needs no amendment of ADR 0002 [I];
  - Q4: the wording of the end gates now; the optional test not added. It would cost a table from tool to #277 area and catch only part of the rule, for a rule that ends with 2.0.0.

## Decision

Taken by the maintainers on 2026-12-07 ([#469 comment](https://github.com/LS-Instruments/op-mcp/pull/469#issuecomment-7484473691)): **every answer the Recommendation proposes**. Nothing differs from it.

- **Q1:** (b2'). Areas may overlap. Each area's text pull request follows its own byte-identical migration. Every gap in `tests/parity_lists.py` is closed and `PENDING` is empty before 2.0.0rc1. ADR 0002 part 6 is unchanged.
- **Q2:** at most two #277 areas in progress at once. An area is in progress from its migration branch's creation until its text pull request is merged.
- **Q3:** two work-package areas (5, 7 and 8) aren't in progress at once. Where ADR 0002's order would pair areas 7 and 8, projects (10) may start ahead. The order was a proposal (0002:302), not a decision, so ADR 0002 isn't amended.
- **Q4:** only the wording of the two end gates is corrected (Consequences, Work); the optional test that `GAPS` names at most two areas isn't added.

This amends ADR 0006 decision Q7 and the Work item that follows from it. ADR 0006 otherwise stands, and is not rewritten (docs/adr/README.md).

## Consequences

If the recommendation is decided:

- **What is amended:** ADR 0006, Q7: (b1) becomes (b2'), and the Work item (0006:347) is read as "closed by a text pull request after the area's own migration, before 2.0.0rc1". ADR 0006 is not rewritten (docs/adr/README.md). As for ADRs 0004, 0005, 0006 and 0007, its Status line gains "Amended by ADR 0008 (Q7)", and the note under the index in docs/adr/README.md says so, when this record is accepted, not while it is proposed: those pointers were added in the accepting commits (52e52a3, 6f5454c, 5f81038, 46e5c3f), and the proposed records added only their index row (2a5102b, 23c4dc9, 4a018a6, 2f7781f) [V].
- **Work** (in #466 and #277, in the 2.0.0 milestone):
  - the wording of the gates: tests/test_parity.py:167 and its message, tests/parity_lists.py:9-16, tests/test_tool_contract.py:21-22 and :150-152, CONTRIBUTING.md:386-390 and .claude/agents/mcp-reviewer.md:279 say "before 2.0.0rc1", and that an area's text pull request follows its own migration, not that it comes before the next area starts;
  - CONTRIBUTING.md, "Release candidates" (:1124-1126): a 2.0.0 candidate also fails while a `GAPS` entry or a `DESCRIPTIONS_ALLOWED` entry of kind "issue" is left (`test_no_gap_is_listed_from_2_0_0`);
  - openproject_mcp/presentation/common.py:60 and tests/test_parity.py:1129 relabel "Q7 (b1)", for example to "ADR 0006 Q7, as amended by ADR 0008";
  - #277's checklist: its #373 line (Q7 (b1)) points at this record; an area is marked in progress from its migration branch's creation until its text pull request merges;
  - the revisit issue "Revisit ADR 0008 (2027-01)", linked from the Revisit line;
  - #466 loses `needs-adr`.
- **Unchanged:** ADR 0002 part 6 (byte-identical migrations), D5 (d) and ADR 0006 Q8. Each area's pull request still updates the skill's references that rely on its answer text (ADR 0002, Consequences, 0002:430); with two areas at once each touches its own references, and the skill checks run on the candidate as before.
- **Rules out:** three or more areas in progress at once; a migration that adds text; a 2.0.0 candidate with a gap left.
- **Semver:** none. Schemas and payloads are unchanged, the text stays outside the contract, and every gap is closed before 2.0.0 under every option.
- **Version caps:** none set or changed.
- **Signals that this is wrong before the revisit:**
  - `main` fails after two overlapping area pull requests have both merged, more than once;
  - an area's merge conflicts take longer to resolve than its overlap saved;
  - reviews of overlapping areas miss findings that a later area or the client check (#374) then finds;
  - `GAPS` grows across areas instead of emptying area by area, so the text pull requests bunch up before rc1.

## Still unverified

- **The projection:** the per-tool rate comes from two small areas; the work-package areas, the largest, may take longer per tool. The savings are estimates.
- **The start times** of areas 1 and 2 come from the maintainers' session log and clone, not from GitHub.
- **Conflicts between two areas** haven't happened yet: areas 1 and 2 never overlapped. That they resolve by keeping both blocks (in the shared test files and in the appended modules `api/types.py`, `compat.py` and `presentation/__init__.py`), that the other shared modules such as `mapping/base.py` rarely conflict, and that `presentation/common.py` stays untouched by the text pull requests to come, rests on the four merges so far.
- **Review capacity** for two #277 pull requests at once is not measured.
