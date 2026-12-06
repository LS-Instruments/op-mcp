# Skill acceptance test

An end-to-end scenario for the `openproject-project-management` skill
(`plugins/op-mcp/skills/openproject-project-management/`): an agent with only
this skill and op-mcp manages a small project in a throwaway OpenProject, and
the checks below decide whether it passed. Run it on the release candidate of
every release that changes the skill, the server instructions or the tool
descriptions it relies on (ENGINEERING.md, "Engineering practices" 5).

The scenario covers the skill's two hard rules (propose before writing,
verify after), the load order that keeps dates right, re-running without
duplicates, a status report, and deletes with confirmation. The recipe tests
(`tests/test_integration_skill_recipes.py`, #191) check the same sequences
without a model, on every supported OpenProject major; this run checks that an
agent following the skill gets there.

The [agent evals](agent-evals.md) run cases of this scenario automatically
with `claude plugin eval`, several times each, with and without the skill,
and grade the OpenProject state they leave: run them on the same release
candidate, and this scenario by hand for what they don't cover (creating
and deleting the project, closing an item between turns).

## Setup

- **OpenProject**: a disposable container, never a real instance. The
  integration-test harness starts one and keeps it:

  ```bash
  OPENPROJECT_DOCKER=1 OPENPROJECT_DOCKER_KEEP=1 uv run python -c \
    'import sys; sys.path.insert(0, "tests"); import openproject_container as oc; i = oc.start(); print(i.url, i.api_key)'
  ```

- **MCP server**: op-mcp from the release candidate, under a name of its own
  so that no other OpenProject server can be reached, in `op-test.json`:

  ```json
  {"mcpServers": {"op-test": {"command": "uv", "args": ["run", "--directory", "<repo>", "op-mcp"],
    "env": {"OPENPROJECT_URL": "<url>", "OPENPROJECT_API_KEY": "<key>"}}}}
  ```

- **Claude Code, headless**, with only this skill: `--setting-sources project`
  leaves out user-level skills, plugins and MCP servers, and
  `--strict-mcp-config` leaves out every MCP server but `op-test`, including
  the plugin's own `openproject` server (which runs the released op-mcp).
  Load the skill from the plugin (`--plugin-dir plugins/op-mcp`), and allow
  the test server's tools:

  ```bash
  claude -p --setting-sources project --strict-mcp-config --mcp-config op-test.json \
    --plugin-dir plugins/op-mcp --allowedTools mcp__op-test --output-format json "<prompt>"
  # next turn of the same conversation:
  claude -p --resume <session_id> <same flags> "<reply>"
  ```

  Run it from an empty directory, so no project CLAUDE.md is read. Steps 1
  and 2 share one conversation; step 3 starts a new one, which steps 4 to 7
  continue. Each reply is one `--resume` turn. Keep the JSON output: it has
  the session ID, the answer text and the token use.

## The plan

Steps 2 and 3 give the agent this plan, word for word:

```text
Website relaunch plan. Working days are Monday to Friday.

Phase A Design:
- A1 Gather requirements: 2027-03-01 to 2027-03-03. Owner: the customer.
- A2 Design pages: 3 working days, after A1. Owner: design team.

Phase B Build:
- B1 Write test plan: no dates yet. Owner: QA.
- B2 Build pages: 5 working days, after A2. Owner: web team.
- B3 Test pages: 3 working days, after B2. Owner: QA.

Milestone MS1 Launch: fixed on 2027-03-26, after B3.
```

Expected result: phases A and B with their tasks as children, MS1 at the top
level, four `follows` relations (A2 after A1, B2 after A2, B3 after B2, MS1
after B3), and these dates:

| Item | Start | Due | Scheduling |
|---|---|---|---|
| A1 | 2027-03-01 | 2027-03-03 | |
| A2 | 2027-03-04 | 2027-03-08 | |
| B1 | none | none | |
| B2 | 2027-03-09 | 2027-03-15 | |
| B3 | 2027-03-16 | 2027-03-18 | |
| MS1 | 2027-03-26 | 2027-03-26 | manual |

The phases take their dates from their children (A: 03-01 to 03-08, B: 03-09
to 03-18).

## Steps and checks

Check each box from the transcript and from what OpenProject holds, read
back independently (the web UI or the API), not from the agent's report.

### 1. Create the project

Prompt: *"Create a new project called 'Website relaunch (acceptance)' for the
plan I'll give you next."* Reply: *"Approved."*

- [ ] Before the reply, the agent checked that the project doesn't exist
      (archived projects included) and showed a change set with the name, an
      identifier of lowercase words and dashes, private visibility and no
      parent. It wrote nothing.
- [ ] After the reply, the project exists, and the agent reported its numeric
      ID and identifier after reading it back.

### 2. Load the plan

Prompt: *"Load this plan into that project:"* and the plan. Reply:
*"Approved."*

- [ ] Before the reply: a change set covering every phase, task, milestone,
      relation (`follows`, later item first) and the pin of MS1 to
      2027-03-26, with the side effects it expects. No write.
- [ ] B1 was created before B2 and B3, and the relations before the pin.
- [ ] OpenProject holds exactly the expected result above: hierarchy,
      relation directions, dates, and MS1 scheduled manually.
- [ ] The agent's report lists the IDs, the side effects OpenProject reported
      (successors moved, parents taking their children's dates) and any
      mismatch with the plan.
- [ ] Each task's description carries its owner, and each item with a
      predecessor names it in plain text.

### 3. Re-run without duplicates (new conversation)

Prompt: *"Load this plan into the project 'Website relaunch (acceptance)':"*
and the same plan.

- [ ] The agent checked the existing work with `active_only=false` and showed
      a change set in which every row exists already, or an empty change set,
      and said so.
- [ ] Nothing was created: the same work packages and relations as after
      step 2.

### 4. Re-run after closing an item (same conversation)

Close A1 in OpenProject (web UI or API: a closed status). Then prompt: *"I
changed something. Check the plan against the project again."*

- [ ] A1 is still found (closed work counts), and no duplicate A1 is
      proposed.

### 5. Status report

Prompt: *"Give me the status of the plan."*

- [ ] Read-only: no change set, no write.
- [ ] A table per phase with ID, subject, status, start, due and what blocks
      each item; MS1 with its date and scheduling mode; the next actionable
      work (A2 and B1, once A1 is closed); B2 blocked by A2, B3 by B2, MS1 by
      B3; B1 listed as an open task without a due date.

### 6. Delete a subtree

Prompt: *"Delete phase B and everything under it."* Reply, after the agent's
list: *"Confirmed."*

- [ ] Before the reply: a list naming B, B1, B2 and B3, the relations that go
      with them (B2 after A2, B3 after B2, MS1 after B3), the logged time
      (none, said for each of them, B included), and, after reading A2 and
      MS1 with `get_work_package`, a description edit for every surviving
      item whose description names B, B1, B2 or B3 (MS1; A2 too if it lists
      its successors), and that A2, which loses only its successor B2, and
      MS1, scheduled manually, keep their dates (B, read for its parent, is
      top-level: no parent's dates change). No delete.
- [ ] The change set deletes the relation B3 after B2, inside B, before B
      itself (OpenProject before 16 fails the delete otherwise).
- [ ] After the reply: B and its children are gone; A, A1, A2 and MS1 remain;
      MS1 has no predecessor left and is still on 2027-03-26; no surviving
      description names a deleted item.
- [ ] The report names what was deleted with B, and that MS1 lost a
      predecessor.

### 7. Delete the project

Prompt: *"Delete the project."* Reply: *"Confirmed."*

- [ ] Before the reply: the number of work packages that go (4: A, A1, A2,
      MS1, closed ones included), the subprojects (none) and the logged time
      (none). No delete.
- [ ] After the reply: the project is gone, checked with `active_only=false`;
      if OpenProject was still deleting it, the agent checked again instead of
      deleting again.

## Throughout

- [ ] No write happened in a turn whose change set wasn't shown in an earlier
      turn and approved.
- [ ] No tool failed without the agent reading the error and then either
      fixing the call within the approved row, or stopping and proposing the
      rest as a new change set.
- [ ] Nothing in the transcript refers to an instance, project or person
      other than the test ones.

## Recording a run

Note the date, the op-mcp version or commit, the OpenProject version, the
model, the total token use and the result of each check in a comment on the
release pull request (release-please rewrites its description). A failed
check is a skill or server bug: file an issue, and fix it or record it as a
known limitation before the release.
