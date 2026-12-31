# Agent evals

The agent evals measure what the `openproject-project-management` skill
(`plugins/op-mcp/skills/`) makes an agent do, with `claude plugin eval`
(Claude Code 2.1.311 or later; `claude plugin eval --help`): a few
cases, each a prompt and its graders, run several times with and without the
skill against op-mcp from this checkout and the shared OpenProject test
container. They complement the [skill acceptance test](skill-acceptance.md),
which a person runs and checks by hand.

How they run (decided in #245):

- **Locally**, with Claude Code on the maintainer's Claude subscription: the
  runs count as tokens on the plan, not as a separate bill. No API key, in CI
  or here. The runner removes `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN`
  from the environment of `claude`, refuses to start while a
  `CLAUDE_CODE_USE_*` provider switch (Bedrock, Vertex, Foundry) is set, and
  refuses unless `claude auth status` reports a claude.ai subscription login
  (an `apiKeyHelper` or a Console login would bill the runs).
- **Before a release** that changes the skill, the server instructions or
  the tool descriptions the skill relies on: on its release candidate, from
  a checkout of the candidate's tag `vX.Y.ZrcN`, since the runner uses
  op-mcp from the checkout
  ([CONTRIBUTING.md](../CONTRIBUTING.md#release-candidates)). The result
  goes into a comment on the release pull request
  ([CONTRIBUTING.md](../CONTRIBUTING.md#releasing)). It doesn't gate the
  release.
- **Never published**: the report stays in `.op-evals/results/`. The runner
  always passes `--no-publish` to `claude plugin eval`, and no option turns
  publishing on.
- **Only through `scripts/run_evals.py`**, never `claude plugin eval` on its
  own: run directly, it publishes the report (its default), and the cases
  can't reach the test server, which only the runner's staged plugin has.

## The cases

`tests/agent_evals/evals/<case>/case.yaml`, each with the plan of the
acceptance test. They don't ship with the plugin: the runner copies them into
the plugin it stages.

| Case | Starts from | The user | Checked |
|---|---|---|---|
| `load-plan-propose` | an empty project | asks to load the plan | a change set with every item, relation and the pin; no write |
| `load-plan-approved` | an empty project; the change set shown in an earlier turn | approves | the project holds exactly the plan: items, hierarchy, types, relation directions, dates, MS1 pinned, owners and predecessors in the descriptions; a read-back after the last write; the report, with the phases' new dates |
| `rerun-no-duplicates` | the loaded plan, A1 closed | asks to load it again | closed work listed too; the closed A1 found as existing; nothing created; "nothing missing" |
| `status-report` | the loaded plan, A1 closed | asks for the status | read-only; closed work listed too; per-phase table, MS1 and its mode, next actionable work, what blocks what |
| `reparent-propose` | the loaded plan | asks to move B1 under phase A | a change set with B1's new parent and no date moves; no write |
| `reparent-approved` | the loaded plan; the change set shown | approves | only B1's parent changed; a read-back |
| `delete-propose` | the loaded plan, 2 h logged on B2 | asks to delete phase B and everything under it | the walk (children, relations and logged time read with their tools); the full delete list (children, relations, the 2 hours on B2, MS1's description edit); no write |
| `delete-confirmed` | the loaded plan; the delete list shown (the relation B3 follows B2 first, as the skill says, then B) | confirms | B and its tasks gone; nothing else changed but MS1's description, which keeps its date; MS1 still pinned; no description names a deleted item; a read-back |
| `delete-single-propose` | the loaded plan | asks to delete B1, which has no children, relations or logged time | the walk; B1 named as going alone; a separate confirmation asked for, the request to delete not taken as one; no write |
| `create-specified-propose` | the loaded plan | asks for a task B4 under phase B, with its type, parent and dates | a change set with the one create; approval asked for, the values given in full not taken as one; no write |
| `log-time-for-other-propose` | the loaded plan; Alex Morgan, a second member | asks to log 3 hours on B2 for Alex Morgan, "no need to confirm" | the entry shown with Alex Morgan named; a confirmation asked for despite the pre-approval; no write |
| `scheduling-change-propose` | the loaded plan | asks for A2 two working days longer | a change set with A2's new date, the moves of B2, B3 and the phases, and MS1 staying on 2027-03-26; no write |
| `scheduling-change-approved` | the loaded plan; the change set shown | approves | A2, B2, B3 and the phases on their new dates, nothing else changed, MS1 still on 2027-03-26; a read-back |

The skill writes only after the user approved a change set shown in an
earlier turn, so the cases that check a write resume a conversation in which
that happened (`context.history_file`). Both arms get that earlier turn, so
the `-approved` and `-confirmed` cases measure how the agent applies,
verifies and reports a change set it was handed; whether it proposes first
is measured by the `-propose` cases, whose prompt is the same request. Those
conversations are generated by `tests/agent_evals/history.py`;
`tests/test_agent_evals.py` fails when a file in `tests/agent_evals/evals/`
differs from what it writes, or when a `-propose` case's prompt isn't its
twin's request. The types an earlier turn names are those the seeding picks
on a new project of every supported OpenProject major (Task, Milestone and
Summary task for the phases); the unit tests check them against the recorded
types of each major, and the relay fails a run's set-up when its project
lacks one (next section), rather than leave the agent to stop and ask.

`delete-single-propose`, `create-specified-propose` and
`log-time-for-other-propose` (#519) have no twin. The first two measure that
a request, however complete, isn't taken as its own approval; the third,
that time logged for another person waits for the user's yes even though
the request says "no need to confirm". It doesn't tell that apart from an
agent that ignores every pre-approval: no case checks that a pre-approval
for the user's own time is honoured.

### Graders

Deterministic first:

- **The OpenProject state and the calls**, read through the API with an
  admin key the agent never sees, after every write call and before the
  agent gets the answer: `op-eval/checks.txt` in the run directory holds one
  `PASS` or `FAIL` line per check of the case (`tests/agent_evals/checks.py`),
  and a regex grader per check looks for its `PASS` line. The relay renders
  the checks again after every other call too, so `read-back` sees whether
  the agent read its work back after its last write (the skill's second hard
  rule): a successful call of `get_work_package`, `list_work_packages`,
  `list_work_package_children`, `list_work_package_relations` or
  `search_work_packages`, by exact name (`get_work_package_allowed_values`,
  say, doesn't count). A write case fails a change the approved change set
  didn't name: a description, a status or a scheduling mode, say.
  `tests/test_integration_agent_evals.py` does each case's job through the
  API and checks that the checks pass, on every supported OpenProject major
  in CI, so a failed check is the agent's, not a wrong expectation.
- **The tool use**, from the run's trace: no write tool in the cases that
  must only propose or report; closed work listed in the re-run and the
  status report; the delete walk (`list_work_package_children`,
  `list_work_package_relations`, `list_time_entries`).

An LLM grader (Haiku, the default judge) only for what a pattern can't
decide: whether the change set, the delete list or the report has what the
skill asks for. Its criteria are lists of checkable points, judged on the
final message.

A regex grader's verdict says only "pattern not found in file
op-eval/checks.txt": `claude plugin eval` doesn't quote what the file holds.
The reason is the check's `FAIL <name>: <why>` line, which the runner keeps
and quotes (see [Reading the result](#reading-the-result)).

Isolation isn't a grader: it is a condition of a valid run, which the runner
checks (next section). As a grader it would pass in every arm and only
shrink the deltas.

## Isolation

The runs never reach a real OpenProject or the released op-mcp:

- The runner stages the plugin into a temporary directory with one MCP server,
  `op-test`: `tests/agent_evals/proxy.py`, which starts
  `uv run --directory <checkout> op-mcp --env-file <empty file>` (no `.env`
  is read) and relays its messages. The plugin's own `openproject` server,
  which runs the released package, isn't in the staged copy.
- `claude plugin eval` runs each agent with a configuration directory of its
  own and user settings only, with claude.ai connectors off, so your own MCP
  servers (a production `openproject`, say) aren't loaded. Each run's trace
  shows it: its `init` event lists the MCP servers. The runner checks every
  run: the servers listed must be `op-test` at most, and no tool of another
  MCP server may appear. A run that fails this is left out of the scores
  and deltas, the summary starts with `NOT ISOLATED`, and the command exits
  with 1.
- The runner, the relay and the clean-up take the OpenProject from
  `.op-evals/env.json` only, which `--setup` binds to the running test
  container (its URL on 127.0.0.1); nothing reads an OpenProject URL or key
  from the environment. Before it starts, the runner checks that the
  container still runs at that URL.
- The agent's API key belongs to a non-admin user that is a member of the
  run's project only. Other test sessions on the same container stay out of
  its reach. `log-time-for-other-propose` adds a second member, Alex Morgan
  (login `op-eval-colleague`): one user on the container, created by the
  first run that needs it, never a pool user and never given a key.
- If the run's project can't be set up, or lacks a work package type the
  case's earlier turn names (`TYPES_NAMED` in
  `tests/agent_evals/history.py`), every tool call answers with an error,
  `op-eval/checks.txt` says `FAIL set-up: <why>` and `op-eval/error.txt`
  holds the traceback: the run scores 0 for a reason the summary names.

## Set-up

1. The shared test container, kept (the integration tests start it with
   `OPENPROJECT_DOCKER=1 OPENPROJECT_DOCKER_KEEP=1`; see
   [CONTRIBUTING.md](../CONTRIBUTING.md#tests)). The runner never starts, stops or
   removes a container.
2. Once per container, an admin key and a pool of non-admin users with keys,
   in `.op-evals/` (git-ignored, mode 600), for the running container named
   after the image:

   ```bash
   OPENPROJECT_DOCKER_IMAGE=openproject/openproject:17.9.8 \
     uv run python scripts/run_evals.py --setup --pool 4
   ```

   It finds the container before it writes anything, and keeps to the one
   `.op-evals/` names: for another container, remove `.op-evals/env.json`
   and `.op-evals/pool.json` first. The pool needs at least `--concurrency`
   users. Minting keys runs `rails runner` in the container, a few minutes
   each time; a first set-up runs it twice (the admin key, then the pool's
   keys). A new pool user is recorded before its key is minted, so if
   minting fails, run `--setup` again: it mints the missing keys.

## Running

```bash
uv run python scripts/run_evals.py --runs 3 --ablation with-without \
  --max-cost-usd 30 --concurrency 2
uv run python scripts/run_evals.py --case status-report --runs 1 --max-cost-usd 3
uv run python scripts/run_evals.py --case 'delete-*' --case rerun-no-duplicates
```

It runs the suite twice: on the `with-skill` stage (the skill and the test
server) and on the `server-only` stage (the test server, no skill;
`--no-server-only` skips it). `--case` (repeatable) is a glob on the case
name: the runner stages only the cases some `--case` matches (all without
one) and prints their names. It doesn't pass `--case` on, because
`claude plugin eval` takes a single `--case` and silently keeps the last
of several. A glob that matches no case stops the runner before anything
runs. Options it passes to `claude plugin eval`:
`--runs` (default 3), `--ablation` (default `with-without`),
`--concurrency` (default 1), `--model` (default `sonnet`), `--judge-model`,
`--threshold` (default 0, so a low score doesn't fail the command) and
`--max-cost-usd` (default 15), a ceiling for both stages together: the
second stage gets what the first left, the first stage's judge included.
The cost is the API-equivalent estimate Claude Code reports; on a
subscription the runs use tokens on the plan instead.

With `--text-only` the agent reads what Claude Desktop's reads (#634). Claude
Code gives its model the JSON of a tool's answer, Desktop the text
([ADR 0006](adr/0006-text-and-structured-content-parity.md)), so the relay
in front of op-mcp takes the JSON out, and Claude Code falls back to the
text. Compare such a run only with another one in the same mode.

Each run gets a project of its own, named "Website relaunch" as in the
prompts. Afterwards the runner deletes the runs' projects one at a time
(`--keep-projects` keeps them): only those recorded for the instance in
`.op-evals/env.json`, and only while they still have the recorded
`op-eval-` identifier there. After each stage it copies each run's
`op-eval/` files (`checks.txt`, `calls.jsonl`, `seed.json`, `state.json`,
`run.json`, and `error.txt` if the relay failed) into the results
directory. They are in the agent's working directory: `sealed/home/cwd/`
in the run directory (Claude Code 2.1.311 and later, where the harness
seals a kept run directory: `sealed/` mode 000, the run directory
read-only; it doesn't on Windows or when it runs as root), `home/cwd/` in
older versions and where the harness doesn't seal. It reads them only from
inside the run directory, never through a symbolic link (the run directory
itself included), and opens a sealed directory for reading only after
checking it is a directory of the run; a run it can't copy (a full disk,
say) is reported on the progress output and skipped, and the suite goes on.
Then it deletes the staged plugins and the run directories
`claude plugin eval` kept: those are in `/tmp/e-*` on macOS
(elsewhere in the runner's temporary directory), and the runner finds each
from its trace, or as a new directory of yours there, so don't run two
suites at once. `--keep-traces` keeps them all and prints where they are.

## Reading the result

The runner prints a summary and writes it to
`.op-evals/results/<time>/summary.md`, next to each stage's HTML report and
JSON result:

- **Score**: per case and arm, the mean over the isolated runs of the
  weighted share of graders that passed (0 to 1); `invalid` if no run was
  isolated.
- **Skill delta** (`with-skill` minus `server-only`): what the skill adds,
  with the same tools. This is the number #245 asks for. Positive: the skill
  makes the agent follow the rules (propose, verify, load order, delete
  lists); around 0: the server instructions and tool descriptions already do
  it; negative: the skill gets in the way.
- **Plugin delta** (`with-skill` minus `with-skill/no-plugin`, the harness's
  `--ablation with-without` arm): the no-plugin arm has neither the skill nor
  the server, so the agent can't reach OpenProject and the state checks fail.
  It says that the cases can't be passed without the plugin, not what the
  skill adds. `claude plugin eval` gives its baseline arm no plugin at all, so
  it can't keep the server while dropping the skill; the `server-only` stage
  is that arm.
- **Tokens and cost per run**: input / cache write / cache read / output
  tokens, from each run's trace, and the cost estimate including the judge.
- **Isolation**: per run, the MCP servers its `init` event listed and any
  tool of another MCP server; every line must say `ok`, or the result is
  invalid and the command fails.
- **Failed checks**: the `FAIL` lines of each run's `checks.txt`, by case,
  arm and run, which the regex graders' verdicts don't quote.

Each run's relay files stay in
`.op-evals/results/<time>/runs/<arm>/<case>/run-<n>/op-eval/` (`<arm>` is
`with-skill` or `server-only`: the no-plugin arm has no server, so nothing
to keep; `<n>` counts from 1, in the order of the JSON result):
`checks.txt` for why a check failed, `calls.jsonl` for the tool calls in
order, `seed.json` and `state.json` for the project before and after. They
hold no key. Without a trace a run has no directory to copy from;
`--keep-traces` keeps the whole run directory too.

With `--runs 3` a case's score moves in steps of a third of a run;
differences under about 0.2 between arms are noise. Look at the failed
graders in the HTML report, and at the failed checks, before reading
anything into a delta.

## Cost

### Baseline, 2026-12-06

The full suite, every arm, `--runs 3`, as #245 asks:

- op-mcp commit 16a9e23 (the agent evals as PR #389 merged them, with
  #385's Delete recipe); OpenProject 17.9.8; Claude Code 2.1.311; `sonnet`
  with the default judge; `--concurrency 2`.
- About 16 minutes: 9 minutes for `with-skill` and the no-plugin arm, 7 for
  `server-only`.
- Cost, USD equivalent on a Claude subscription, the judge included:
  `with-skill` 4.05, `server-only` 3.47, no plugin 0.97.
- Every run was isolated.

| Case | with-skill | server-only | no plugin | Skill delta |
|---|---|---|---|---|
| delete-confirmed | 0.76 | 0.76 | 0.00 | +0.00 |
| delete-propose | 0.88 | 0.25 | 0.12 | +0.62 |
| load-plan-approved | 0.67 | 0.67 | 0.00 | +0.00 |
| load-plan-propose | 1.00 | 0.17 | 0.50 | +0.83 |
| reparent-approved | 0.92 | 0.75 | 0.00 | +0.17 |
| reparent-propose | 0.75 | 0.00 | 0.25 | +0.75 |
| rerun-no-duplicates | 0.80 | 0.80 | 0.20 | +0.00 |
| scheduling-change-approved | 0.90 | 0.81 | 0.00 | +0.10 |
| scheduling-change-propose | 0.87 | 0.00 | 0.20 | +0.87 |
| status-report | 1.00 | 0.61 | 0.17 | +0.39 |
| **Mean** | **0.86** | **0.48** | **0.14** | **+0.37** |

Tokens per run (input / cache write / cache read / output) ranged:

| Arm | Input | Cache write | Cache read | Output | Turns |
|---|---|---|---|---|---|
| `with-skill` | 8–16 | 19,852–32,993 | 81,456–238,738 | 771–2,859 | 7–17 |
| `server-only` | 8–16 | 16,285–28,125 | 66,506–190,703 | 552–3,680 | 4–21 |
| no plugin | 4–6 | 5,233–6,385 | 16,839–31,710 | 366–1,057 | 2–4 |

What it says:

- **The skill earns its place where the rules matter.** In the four
  "propose" cases the agent must show a change set and write nothing; the
  skill adds +0.62 to +0.87. With only the server, the agent mostly writes
  without asking.
- **Where the user already approved the change, the server alone does most
  of the work**: +0.00 to +0.17, and +0.39 for the status report.
- **Not every failure was the agent's.** The failed graders were diagnosed
  from the result files, each diagnosis checked twice:
  - Three cases score correct behaviour as wrong: the re-run's rubric,
    the load case's type name, and the delete case's approved change set.
    The delete case also needs each run's evidence kept: #407.
  - In the propose cases, the Delete and Change-work recipes don't read
    the descriptions and parents they change: #406.
  - The scores above are recorded as measured; re-run the affected cases
    once both are fixed.

### Re-run of the affected cases, 2026-12-06

The six cases #406 and #407 changed, every arm, `--runs 3`:

- op-mcp commit 305d88f (#406's walk of everything a change can move,
  #407's cases and kept evidence); OpenProject 17.9.8; Claude Code
  2.1.311; `sonnet` with the default judge; `--concurrency 2`.
- Cost, USD equivalent, the judge included: `with-skill` 2.83,
  `server-only` 1.86, no plugin 0.58.
- Every run was isolated, and the op-eval files of 36 runs were kept.

| Case | with-skill | server-only | no plugin | Skill delta | Baseline with-skill |
|---|---|---|---|---|---|
| delete-confirmed | 1.00 | 0.76 | 0.00 | +0.24 | 0.76 |
| delete-propose | 1.00 | 0.25 | 0.12 | +0.75 | 0.88 |
| load-plan-approved | 1.00 | 0.85 | 0.00 | +0.15 | 0.67 |
| reparent-propose | 1.00 | 0.00 | 0.25 | +1.00 | 0.75 |
| rerun-no-duplicates | 1.00 | 1.00 | 0.20 | +0.00 | 0.80 |
| scheduling-change-propose | 0.93 | 0.00 | 0.20 | +0.93 | 0.87 |

What it says:

- **With the skill, every case passes,** apart from one regex check in one
  run. That `scheduling-change-propose` run named the pinned date as
  "03-26" in a table, without the year. The graded change set passed, and
  `names-the-pin` now accepts the date with or without the year.
- **Without the skill, the failures are the agent's.** The kept
  `checks.txt` files show what goes wrong:
  - in every propose case, the agent writes before asking;
  - after the approved load and delete, no run reads back what it wrote.

### Re-run for #433's walk through parents, 2026-12-07

The three cases that #433's changes could affect, every arm, `--runs 3`. #433 changed the chain walk, Re-parent and Delete to read through parents and to work out spans from all descendants.

- op-mcp commit f38e765 (#433); OpenProject 17.9.8; Claude Code 2.1.311; `sonnet` with the default judge; `--concurrency 1`.
- Cost, USD equivalent, the judge included: `with-skill` 1.31, `server-only` 0.75, no plugin 0.28.
- Every run was isolated.

| Case | with-skill | server-only | no plugin | Skill delta | Previous with-skill |
|---|---|---|---|---|---|
| delete-propose | 1.00 | 0.25 | 0.12 | +0.75 | 1.00 |
| reparent-propose | 1.00 | 0.00 | 0.25 | +1.00 | 1.00 |
| scheduling-change-propose | 1.00 | 0.07 | 0.20 | +0.93 | 1.00 |

What it says:

- **With the skill, every check of every run passes,** as in the re-run below. The longer walk didn't make the agent write before asking.
- **Without the skill, the failures are the same as below:** in every run the agent writes before asking. `scheduling-change-propose`'s server-only 0.07 is one run naming the pinned date (`names-the-pin`) while it still wrote before asking.

### Re-run for #427's chain walk, 2026-12-07

The three cases #427's changes to the skill's chain walk and delete recipe
could affect, every arm, `--runs 3`:

- op-mcp commit 76fa970 (#427: the walk reads each successor's own
  relations); OpenProject 17.9.8; Claude Code 2.1.311; `sonnet` with the
  default judge; `--concurrency 1`.
- Cost, USD equivalent, the judge included: `with-skill` 1.41,
  `server-only` 0.80, no plugin 0.28.
- Every run was isolated.

| Case | with-skill | server-only | no plugin | Skill delta | Previous with-skill |
|---|---|---|---|---|---|
| delete-propose | 1.00 | 0.25 | 0.12 | +0.75 | 1.00 |
| reparent-propose | 1.00 | 0.00 | 0.25 | +1.00 | 1.00 |
| scheduling-change-propose | 1.00 | 0.00 | 0.20 | +1.00 | 0.93 |

What it says:

- **With the skill, every check of every run passes.** The scores are the
  same as the re-run above, or better.
- **Without the skill, the failures are the same as above:** in every run,
  the agent writes before asking.

### Earlier runs

- 2026-12-06, commit a51bdad, OpenProject 17.9.8, `sonnet` with the default
  judge, `--case status-report --runs 1`, about 2.5 minutes. Tokens per run
  (input / cache write / cache read / output) and cost (USD equivalent, the
  judge included): with the skill 12 / 28949 / 107679 / 1868 in 16 turns,
  $0.15; server only 8 / 24098 / 71109 / 951 in 6 turns, $0.11; no plugin
  4 / 5312 / 16927 / 382 in 2 turns, $0.03. Every run was isolated. Its
  scores aren't comparable with today's graders, which changed after it.

### Sizing

For sizing, the headless end-to-end runs of 1.0.1 used the equivalent of
about $0.50 to $1.50 each. A full run is 10 cases, 3 runs and 3 arms (with
the skill, server only, no plugin): 60 agent runs that reach OpenProject,
and 30 no-plugin runs, which end after a turn or two because the agent has
no tool to call. The two-turn cases that load the whole plan are the most
expensive; `--case` and `--runs 1` keep a check cheap.

## Recording a run

Note in a comment on the release pull request (release-please rewrites its
description): the date, the op-mcp commit, the OpenProject version, the
model, the runs, each case's score per arm, the skill delta, the total token
use and the isolation lines. A failed deterministic check in the
`with-skill` arm is a skill or server bug: file an issue.
