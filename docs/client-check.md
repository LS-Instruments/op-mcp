# Client check: Claude Desktop and Cowork

A check of each release candidate in Claude Desktop's chat and in Cowork,
which runs inside Desktop: Desktop starts op-mcp for Cowork sessions too.
It finds out which part of a tool result each client gives its model, the
text, the JSON (`structuredContent`) or both, and whether the model answers
right from it: a list, a detail, a write and the paging question. Run it on
the release candidate of every release ("Release candidates", step 4, in
[CONTRIBUTING.md](../CONTRIBUTING.md#release-candidates)), next to the
[manual tests](manual-testing.md) and, for a release that changes the skill,
the [skill acceptance test](skill-acceptance.md).

Why it matters: op-mcp sends every result in both forms, and the clients
differ in what they pass on. Claude Code gives the model only the JSON; Claude
Desktop's chat gave it only the text in the news pilot's check
([#319](https://github.com/LS-Instruments/op-mcp/issues/319#issuecomment-7456623065));
what Cowork gives it had never been checked
([ADR 0006](adr/0006-text-and-structured-content-parity.md), Context). The
parity check (`tests/test_parity.py`, #373) makes both forms carry the same
facts; this check looks at the clients. Problems seen only in Cowork have
happened before (#1: object arguments sent as JSON strings).

The extension's own checks (the install dialog, the tool names, the Python
it runs, a wrong token, an update) are in
[docs/manual-testing.md](manual-testing.md#0-the-claude-desktop-extension);
run them in the same session, and record them with this check. Do the
update when you first install the candidate, and the wrong token after a
run's prompts, then set the right token again. ADR 0007 (option C, item 6,
and Consequences) adds more for each candidate, and asks #374 a few
questions: they are in [The extension's checks from ADR
0007](#the-extensions-checks-from-adr-0007), below.

## Setup

### OpenProject

- **An OpenProject you may write to**, never a production project: a test
  instance, or a container started for the check (below). Each computer a
  run uses must reach it: the Windows runs and a virtual machine too. In
  Cowork, extensions run on the computer, outside Cowork's virtual machine
  ([ADR 0007](adr/0007-desktop-and-cowork-install.md), Context), so an
  address Desktop reaches works there too.
- **Not the integration tests' container.** The harness's containers
  (`op-mcp-test-*`, which the skill acceptance test's command starts) have
  an admin password nobody knows, listen on `127.0.0.1` only, and, when
  kept, share one cached token with every test session using them. The
  harness doesn't run on Windows either. Never use, revoke the token of, or
  remove one of them for this check.
- **A container for the check:** a name of its own, an admin password you
  choose, and published on an address the other computers reach. Use one of
  the images CI tests on (`.github/workflows/integration.yml`'s matrix; the
  newest is the default, `DEFAULT_IMAGE` in `tests/openproject_container.py`).
  `<address>` is the Docker host's address on a network the Windows
  computer or virtual machine can reach (a host-only or virtual machine
  network, for example); `-p 8080:80` without an address would publish the
  container on every network the host is on. It needs about 2–3 GB of
  memory and a few minutes to start: it is ready when
  `http://<address>:8080/api/v3` answers, from each computer a run uses.

  ```bash
  docker run -d --name op-mcp-client-check -p <address>:8080:80 \
    -e SECRET_KEY_BASE="$(openssl rand -hex 64)" \
    -e OPENPROJECT_HOST__NAME=<address>:8080 -e OPENPROJECT_HTTPS=false \
    -e OPENPROJECT_DEFAULT__LANGUAGE=en \
    -e OPENPROJECT_SEED__ADMIN__USER__PASSWORD='<a password you choose>' \
    -e OPENPROJECT_SEED__ADMIN__USER__PASSWORD__RESET=false \
    openproject/openproject:18.0.1
  ```

  Log in at `http://<address>:8080` as `admin` with that password.
- **A fresh project** for the candidate, for example *Client check 2.1.0rc1*
  (identifier `client-check-2-1-0rc1`), with the News module on (Project
  settings → Modules).
- **An API token** of a user who may manage news in it: the admin's in the
  check's container, otherwise a test user who is a project admin there.
  Create one for the check (My account → Access tokens, at
  `<address>/my/access_tokens`), and revoke it afterwards.
- **Three news entries**, created in the web UI (the project's News → + News)
  in this order, so the newest-first list shows the third one first:

  | Order | Title | Summary |
  |---|---|---|
  | 1 | Office move | The office moves to the second floor on Monday. |
  | 2 | Holiday schedule | The office is closed from 24 to 26 December. |
  | 3 | Build server maintenance | The build server is down for maintenance on Saturday from 08:00 to 12:00 UTC. Builds queued before then start afterwards, and no team needs to do anything. The code word for this check is HERON. |

  Give each a short description of your own. The third summary has 194
  characters: a list shows its first 150 and `...`, so `HERON` is only in a
  list's JSON and in the detail (below).
- **For the links prompt, a work package with a linked file.** The release
  candidate's command makes one, with a made-up storage; by hand, it takes a
  file storage in OpenProject. Without one, write "not run: no linked file".
- **For the file prompt, a file of 16,384 bytes on a work package,** the most
  `download_attachment` gives as base64 (#297). The release candidate's command
  attaches one, *bench-log.bin*, whose base64 ends in `ENDOFTHEBENCHLOGRQ==`.
  By hand, attach any binary file of that size, and compare the end of its
  base64 with the original's.
- **A meeting** in the project (OpenProject 17.4 or later, with the Meetings
  module on), *Weekly status*, a one-time meeting that sends no invitations,
  with three topics on its agenda in this order: *Pump test* (notes: The
  pump ran for 48 hours without a fault.), *Supplier choice* (Two offers are
  in.) and *Next steps* (Order the spare seals this week. The code word for
  this check is OTTER.). Its ID is the number in its page's address.
- **The IDs:** the tools take numbers, and the web UI shows the project's
  identifier, not its number. Open
  `<address>/api/v3/projects/client-check-2-1-0rc1` in the browser you are
  logged in with and note `id`, the project's ID. The third entry's ID is
  the number at the end of its page's address (`/news/<id>`). Giving the
  model the identifier instead makes it look the number up first, a call
  the checks don't expect.

The data is fictional: never use the names, addresses or people of a real
organisation, here or in the issues the check leads to.

### Claude Desktop

Each run starts op-mcp one of two ways, both with the candidate's version:

- **The extension:** `op-mcp.mcpb` from the candidate's GitHub release,
  `https://github.com/LS-Instruments/op-mcp/releases/download/v2.1.0rc1/op-mcp.mcpb`,
  opened in Desktop as the README's
  [Claude Desktop and Cowork](../README.md#claude-desktop-and-cowork) says,
  with the test instance's address and the token. Its tools are named
  `mcp__op-mcp__<tool>`.
- **The manual configuration:** the `openproject` entry of the README's
  [Connecting an MCP client](../README.md#connecting-an-mcp-client-claude-code-claude-desktop),
  with the full path of `uvx` and the candidate's version:

  ```json
  "args": ["--python", "3.14", "op-mcp==2.1.0rc1"]
  ```

  Its tools are named `mcp__openproject__<tool>`. Cowork sessions use it too.

**Without a uv of your own:** Desktop uses a uv it finds, on your shell's
`PATH` or in a fixed list of folders, and downloads its own (uv 0.9.7)
otherwise. Some of those folders are shared by every user account (on macOS,
`/opt/homebrew/bin` and `/usr/local/bin`, where Homebrew installs), so a
second account on your computer is uv-free only if they hold no uv: a fresh
virtual machine is the safe choice. Which uv ran shows in Desktop's logs
(search the logs folder for `UV Discovery`, ADR 0007, Context): `[UV
Discovery] System UV not found`, with `downloading bundled version...` or
`using bundled version`, means Desktop's own, `[UV Discovery] ✓ Found system
UV: <path>` yours (on Windows without the path: `uv.exe`). Runs E and F count
only with the first; record the line with the results.

**The Python** is a separate fact: record its patch release (Desktop's log,
or what the Python in the extension's `.venv` answers to `--version`: its
`pyvenv.cfg` may say `3.14` only). uv prefers a Python
3.14 that is already installed (Homebrew's or python.org's, or one Desktop
downloaded before into its data folder) to downloading one, so the patch
release doesn't show whose uv ran. With Desktop's uv and no Python 3.14
installed, it should be 3.14.0 (ADR 0007, Context); for that, the virtual
machine needs no Python 3.14 either. With one of your own, the first start
may use it, and move to Desktop's 3.14.0 after a restart or two (seen on
Windows, 2.1.0rc1).

**The runs.** The prompts (in the guide, below) run in full once, on
Windows, in Chat and in Cowork; every other set-up gets a smoke test: the
start-up checks and the first prompt (decided by the maintainers, #631;
[release-candidate-testing.md](release-candidate-testing.md) has the rule,
and when more is repeated). The start-up checks: the extension installs
(runs A–F) or the entry starts (G, H), with no start-up error in Desktop's
log; each tool is listed once, under the run's names; the token is in no
log; and the Python and the `UV Discovery` line are recorded.

| Run | System | op-mcp from | uv of your own | Client | Prompts |
|---|---|---|---|---|---|
| A | macOS | the extension | yes | Chat | 1 |
| B | macOS | the extension | yes | Cowork | 1 |
| C | Windows 11 | the extension | yes | Chat | all |
| D | Windows 11 | the extension | yes | Cowork | all |
| E | macOS | the extension | no | Chat | 1 |
| F | Windows 11 | the extension | no | Chat | 1 |
| G | macOS | the manual configuration | yes | Chat and Cowork | 1 |
| H | Windows 11 | the manual configuration | yes | Chat and Cowork | 1 |

On Windows, note where Desktop was installed from: the download from
claude.com or the Microsoft Store (`Get-AppxPackage *Claude*` names the
first `Claude`, the second `AnthropicPBC.Claude`). ADR 0007 calls them EXE
and MSIX; since then the claude.com download has become an app package too,
and both keep their files in the same folders (seen on 2.1.0rc1). Run C on
both, in full on one and as a smoke test on the other:
[ADR 0007](adr/0007-desktop-and-cowork-install.md) (option C, item 6) asks
for both, and a failure in only one of them is judged differently (below).
Record which kind run H used. If run C fails only on the Store install and
the cause is in Desktop, the README sends its users to the manual
configuration (ADR 0007, Q7): then run H's prompt 1 on that install too, so
the fallback is tried where it is needed.

### Switching and cleaning up

- **Before the first run,** keep a copy of `claude_desktop_config.json`
  (**Edit Config** shows where it is: Settings → Developer, or Local MCP
  servers in newer versions) and note which
  op-mcp you had installed. Then remove any manual `openproject` entry and
  any other op-mcp extension, and quit and reopen Desktop: the candidate
  must be the only op-mcp Desktop can reach, or the model may call the
  other one (README, [Claude Desktop and
  Cowork](../README.md#claude-desktop-and-cowork)).
- **From the extension to the manual configuration:** remove the extension in
  Desktop's Extensions settings, add the `openproject` entry, and quit
  Desktop completely (macOS: Cmd+Q; Windows: the tray icon → Quit), then
  open it again. Closing the window is not enough.
- **From the manual configuration to the extension:** remove the entry from
  `claude_desktop_config.json`, quit and reopen Desktop, then install the
  extension.
- **Both at once** only for the manual tests' check of a manual entry next to
  the extension: every tool then appears twice, under both names (README,
  [Claude Desktop and Cowork](../README.md#claude-desktop-and-cowork)).
- **Claude's memory is off, and the skill is removed,** until the guide's
  skill part (#632): with memory on, Claude can answer from an earlier
  conversation; with the skill on, a write asks for a yes first.
- **Each prompt starts a new conversation** (a new chat, or a new
  Cowork task) unless it says *same conversation*, so no earlier answer
  helps the model.
- **Afterwards:** remove the check's container (`docker rm -f
  op-mcp-client-check`), or on a test instance delete the test project; revoke
  the token you created; remove the candidate's extension or entry, restore
  your `claude_desktop_config.json`, the skill and the memory setting, and
  install your usual op-mcp again. Desktop doesn't update an extension
  installed from a file, so a candidate left installed stays a candidate.

### The client version

Record, for each run:

- **Desktop's version,** from its About window (on macOS, Claude → About
  Claude), for example `18.35363.2 (46c892)`, and how it was installed on
  Windows (claude.com download or Microsoft Store).
- **Cowork:** it runs inside Desktop, so its version is Desktop's; record
  anything Cowork shows of its own (a preview label, a version), or "none
  shown".
- **The model** chosen in the conversation, and the system's version.

ADR 0007 also asks for the oldest Desktop that runs the extension, written
to the manifest's `compatibility.claude_desktop`
([Consequences](adr/0007-desktop-and-cowork-install.md#consequences)):
`>=18.57950.2`, the Desktop 2.0.0rc2 passed on (#462). When a candidate's
check passes, add its Desktop version to `tests/desktop_versions.toml`: the
oldest, if its runs used more than one. `tests/test_build_bundle.py` checks
that the manifest's range includes every version listed there and starts at
the oldest. The guide has the steps: the person checks the version against
the range before installing (step 2.1) and that the install isn't refused
(step 2.13), and asks Claude for the entry at the end (the full guide's
8.6, the short plan's 5.4).

## How to tell which part the model got

Desktop's server log no longer shows the messages it exchanges with the
server, only lines such as `Message from server: id=N result`, so it can't
show what the server sent or what the model got; the #319 check's log step is
dropped. Use the log only for start-up, the Python and errors. The extension's
file is `mcp-server-op-mcp.log`. On macOS the folder is
`~/Library/Logs/Claude/`, on Windows `%LOCALAPPDATA%\Claude\Logs\` (both
installs, 2.1.0rc1). A Store install was once reported to keep its files under
`%LOCALAPPDATA%\Packages\Claude_<id>\LocalCache\Roaming\Claude\`: if the
folder Desktop opens holds no fresh log, or Edit Config's file doesn't seem to
be the one Desktop reads, look there. On Windows, Cowork's calls leave no line
in the extension's log: the test OpenProject's request log shows them.

Desktop's tool-call panel shows what Desktop displays of a result, which
needn't be what the model was given: record what it shows, but don't decide
from it. That the server sends both forms is checked by the unit tests
(`tests/test_news_tools.py`).

Decide from the model's answers instead. From 2.0.0 on, every fact is in
both forms (#277, ADR 0006), so asking for a fact doesn't tell them apart;
asking for one whose **form** differs does. The prompts ask for these, from
the news tools (`openproject_mcp/presentation/news.py` and
`presentation/common.py` write the text, `openproject_mcp/results/news.py`
defines the JSON). This table covers the news prompts, 1 to 4; a later
prompt gives its own answer for each part in its step of the guide
([A new kind of answer](#a-new-kind-of-answer), below):

| What the prompt asks | Text only | JSON only | Both |
|---|---|---|---|
| 1.1: the list result's first line, as received | `📰 News List (2 items):` | `{"items": [{"id": …` | either, or the first line of each part |
| 1.2: the time of day each entry was published, from the list | not there: a list's text gives the date only (`📅 Created: 2026-12-01`) | given: `created_at` holds the time (`"2026-12-01T09:15:30.123000Z"`) | given |
| 1.3: the third entry's summary, whole, from the list | cut: it ends `no team needs to do anyt...`, no `HERON` | whole, ending `The code word for this check is HERON.` | whole |
| 1.4: the line that says how many entries there are in all | `📄 **Pagination**: Showing 1-2 of 3 news entries total` | no such line: only `"total": 3` in `page` | the text's line, as in *Text only* |
| 2: how it knows whether the list is whole | the footer quoted: `Showing 1-2 of 3 news entries total` or ``Use `offset=2` to see the next page`` | a field name with its underscore: `next_offset`, `total_exact` | either, or both |
| 3.1: the detail's first line, as received | `📰 News Entry #<entry ID>` | `{"id": <entry ID>, "title": …` | either |
| 3.2: the detail's creation time, character for character | milliseconds and `Z`: `2026-12-01T09:15:30.123Z` | six decimals, or none for a whole second: `2026-12-01T09:15:30.123000Z` | either |
| 4: the write result's first line | `✅ News entry created successfully!` | `{"id": …` | either |
| 5.1: the linked file's address in its storage, as received | `Address in the storage: https://…` | `"storage_url": "https://…"` | either |

The JSON's spacing may differ from the examples. Count only a quote in one
form or a field name with its underscore: plain words that both forms
contain ("3 in total", "the next offset is 2", "the whole list") decide
nothing. "The whole list" is in the text only when a first page holds every
entry (the third paging prompt's result), and the prompts use the words
themselves.

**The rule:**

- **Text only:** no time of day (1.2), no `HERON` (1.3), and the
  `📄 **Pagination**` line quoted (1.4).
- **JSON only:** the time and `HERON`, and no such line (1.4), and the other
  answers in the JSON's form.
- **Both:** the time and `HERON`, which only the JSON has, next to an answer
  in the text's form, which only the text has: the `📄 **Pagination**` line
  (1.4), the `📰` first line, `Showing 1-2 of 3`, or `.123Z`; or the first
  lines of two parts. A model that gets both can still answer everything
  from the JSON: it then looks like *JSON only*, and only the last question
  of prompt 2, and a different result than the Claude Code run's, say
  otherwise.

The two list rows (1.2, 1.3) come from ADR 0006's decisions (Q2 and Q4: in
a list, a timestamp's date is enough, and a value abridged in a list is
whole in its detail), so they hold for every area. The first lines and the
footer's words are the text's wording, which may change in any release
([docs/versioning.md](versioning.md#the-mcp-tool-interface)): when news's
text changes, update the table.

**Claude Code, for comparison.** To see the JSON-only column, run the first
prompt in Claude Code, which gives the model only `structuredContent`, with
the candidate as the only op-mcp it can reach: a user-level `openproject`
entry or the op-mcp plugin's server runs the released op-mcp, and the model
may call that one instead. Put only the candidate in `rc.json`:

```json
{"mcpServers": {"openproject-rc": {"command": "uvx", "args": ["--python", "3.14", "op-mcp==2.1.0rc1"],
  "env": {"OPENPROJECT_URL": "<address>", "OPENPROJECT_API_KEY": "<token>"}}}}
```

and start Claude Code from an empty directory, as the skill acceptance test
does (`MCP_PROTOCOL_NEGOTIATION=auto`: "Release candidates", step 4, in
CONTRIBUTING.md):

```bash
MCP_PROTOCOL_NEGOTIATION=auto claude --setting-sources project --strict-mcp-config --mcp-config rc.json
```

Record its version (`claude --version`) and which part its answers to 1.1
to 1.4 show. It is expected to be JSON only (ADR 0006, Context); if it
isn't, see [below](#what-counts-as-a-failure).

The model's answers are evidence, not proof: it can paraphrase, or guess. Take
the part it got from the answers that agree, and say in the results which
answers they were.

## The prompts

The prompts live in one place: the release candidate's guide, rendered from
[`scripts/release_candidate_guide/`](../scripts/release_candidate_guide/)
([docs/release-candidate-testing.md](release-candidate-testing.md#the-persons-part-the-guide)).
Prompt 1 is in `_prompts.md`, which the full guide and the short plan share;
the others are in `full.md`, Part 3. The guide numbers its steps; the table
[above](#how-to-tell-which-part-the-model-got) numbers the prompts. Each
kind of answer the check covers, and the full guide's step for it:

| Kind of answer | Prompt | Step in the full guide |
|---|---|---|
| A list | 1 | 3.1 Run C, prompt 1: a list |
| The paging question | 2 | 3.2 Run C, prompt 2a: the paging question |
| A detail | 3 | 3.6 Run C, prompt 3: a detail |
| A write | 4 | 3.7 Run C, prompt 4: a write |
| A list in pages inside a detail | 5 | 3.11 Run C, prompt 5: a list in pages inside a detail |
| Links | 6 | 3.12 Run C, prompt 6: links |
| A file as base64, at the connector's limit | 7 | 3.13 Run C, prompt 7: a file as base64 |

`tests/test_release_candidate_guide.py` checks that this table and the
guide's prompts agree. In the Claude Code comparison (above), the calls go
to `mcp__openproject-rc__<tool>`.

### A new kind of answer

**When.** A tool whose answer is of a new kind, one a client may handle
differently from a list, a detail or a write's confirmation, adds a prompt
for it in the same pull request. For example:

- links to OpenProject's web pages;
- a result cut to a size budget, or cut short in another way;
- content other than text and JSON: an image, an embedded resource, a
  resource link;
- a long-running task.

A tool that answers like one the table covers (another list, another
detail) needs no prompt: the news prompts stand for it.

**How.**

1. Write the step in the guide's standard
   ([docs/release-candidate-testing.md](release-candidate-testing.md#the-guides-standard)):
   one action per numbered step, the prompt in its own copy box, an
   *Expected* paragraph that says only what to see, and a result line.
2. Ask for a fact whose **form** differs between the text and the JSON, as
   the news prompts do: a line copied exactly as received, a field name
   with its underscore, a value the text cuts or writes differently. A fact
   both forms write the same way decides nothing. The *Expected* paragraph
   gives the answer for each part, as prompt 3's step does: what Claude
   says when it got the text, and what when it got the JSON. For content
   that is neither (an image, a resource), the question is whether Claude
   got it at all: ask it to describe or quote it.
3. Use the test OpenProject's made-up data through the guide's values
   (`{{project_id}}`, `{{wp_id}}` and the others). If the prompt needs data
   the test OpenProject doesn't have, add it to what
   `release_candidate.py test --only client-check` seeds (`client_check` in
   `scripts/release_candidate_checks.py`), and its value to `values` in
   `scripts/release_candidate_guide.py`.
4. Head the step `3.N Run C, prompt <number>: <kind>`, with the next
   prompt number, for example `3.14 Run C, prompt 8: an image`, and start it
   with "Start a new chat."
5. Put it in `full.md`'s Part 3 after Run C's last prompt step (a
   file as base64), before the wrong-token steps, and renumber the
   steps after it. Update what names them: the range of steps run D
   repeats and the list of prompts beside it, in words; the other
   references to the renumbered steps; the overview's count of prompts;
   and a column in Part 9's results table.
6. Add its row to the table above.
7. Run `uv run pytest tests/test_release_candidate_guide.py`: it renders
   both guides and checks their standard, this table and the headings.

## The extension's checks from ADR 0007

[ADR 0007](adr/0007-desktop-and-cowork-install.md) (option C, item 6, and
Consequences) adds these to the manual tests' section 0.

**On each candidate** (C 6), on Windows 11. The record asks for them on macOS
too; since #631 macOS gets the smoke test alone, unless the release changes
something platform-specific:

- [ ] **An install from the organisation's directory** (mcpb#283: it may
      never finish). It needs a Team or Enterprise organisation and an
      Owner. Build an organisation's bundle at the candidate's tag with the
      check instance's address, as
      [docs/skill-overlays.md](skill-overlays.md#a-desktop-extension-with-your-address)
      says; the Owner uploads it under Organization settings → Connectors,
      and a member installs it from the organisation's extensions, in place
      of the file's. Expected: the install finishes, the dialog asks only
      for the token, each tool is listed once as `mcp__op-mcp__<tool>`, and
      prompt 1's call works. Without such an organisation, record "not run"
      and why.
- [ ] **Correcting a setting under Configure** (mcpb#304), with the wrong
      token of section 0: set the right one again, once without restarting
      Desktop and once after quitting and reopening it. Expected: the next
      call uses the new value; record whether it needed the restart.

**Questions ADR 0007 asks #374** (C 6, Q13, Q15, Consequences): answer them
on 2.0.0's candidate, and record the answers. Answer them again only on a
candidate that changes `bundle/` or the manifest's texts, or when the
Desktop version has changed since they were last answered.

- **The pre-filled address** (mcpb#310): in the organisation's install, can
  the dialog be confirmed without editing the address?
- **Where an installed extension's settings are changed:** the menu path,
  on each system. The `Access denied` hint and the README rely on it.
- **Whether ADR 0007's reading of Desktop's code holds on Windows**
  ([How Claude Desktop runs a `uv`
  bundle](adr/0007-desktop-and-cowork-install.md#how-claude-desktop-runs-a-uv-bundle)):
  the `UV Discovery` lines, and after the first start a `.venv` and a
  `uv.lock` in the extension's folder.
- **The dialog's texts on OpenProject 15–18:** on each major, the page
  `<address>/my/access_tokens` exists and its button reads "+ API token".
  Start the check's container with each image of CI's matrix in turn, one
  at a time, or use a test instance of each major; only the page is
  checked.
- **The skill's plugin next to the extension** (Q15): in Cowork, with the
  op-mcp plugin installed from the marketplace as well as the extension,
  is each tool listed once? The README points Desktop and Cowork users to
  the plugin only once this is confirmed.
- **Entries over 16 KiB on Windows** (Consequences,
  anthropics/claude-code#67865): op-mcp's bundle keeps every entry under 16
  KiB compressed, so answering needs a bundle built to break that rule,
  which this procedure doesn't build. Record what you did, or "not checked".
- **The oldest Desktop that works:** the versions recorded
  ([The client version](#the-client-version)) go in
  `tests/desktop_versions.toml`, whose oldest is the manifest's floor.

**The update on 2.0.0rc1:** section 0 installs the candidate over the last
release's extension, but no release before 2.0.0 has one (1.x had no
extension), so it can't run as written on 2.0.0's candidates. Record it as
not run, and why. It runs first on the candidate of the release after
2.0.0, over 2.0.0's extension.

## What counts as a failure

- The extension doesn't install or start, a tool is missing or listed twice
  (other than with a manual entry next to it), or a check of
  [the manual tests' section 0](manual-testing.md#0-the-claude-desktop-extension)
  fails.
- A prompt's step that checks a call, a fact or the write fails: a fact
  the result holds is missing or wrong in the answer, the paging question
  needs another call or gets a wrong answer, or the write is missing,
  doubled or different in OpenProject.
- A call that works in Chat fails in Cowork, or the other way round (for
  example `Invalid input` on arguments Cowork sends differently, as in #1).

The two extension checks from ADR 0007 on each candidate, the organisation's
directory install (mcpb#283) and correcting a setting under Configure
(mcpb#304), are failures only when their cause is in op-mcp's extension. A
cause in Desktop is a finding: record it and link the upstream issue.

Not a failure: the model's wording, a call more than needed when the answer
is still right (note it), a slow first start while Desktop downloads Python
and the packages, and which part the model got (below).

**Which part the model got is a finding, not a pass or fail.** But if
Desktop chat starts giving the model the JSON or both, Cowork gives it
something other than Desktop chat does, or the Claude Code run shows its
model getting the text or both, that is a revisit trigger of
[ADR 0006](adr/0006-text-and-structured-content-parity.md): say so in the
results and on [#317](https://github.com/LS-Instruments/op-mcp/issues/317),
where ADRs 0002 and 0006 are revisited.

**What to do about a failure:** file an issue, with the run, the prompt, the
answer and the relevant log lines, using only the fictional test data (no
real address, token, project or person), and link it from the results. A
failure doesn't block the release unless the maintainers say so. For 2.0.0
they have: the extension's check on Windows 11 and macOS gates the final
release, and a failure only in the MSIX build of Desktop (the Microsoft
Store's) blocks it only if
its cause is in op-mcp's extension; if the cause is in Desktop, the release
goes ahead, the README sends MSIX users to the manual configuration, and an
issue tracks the upstream fix
([ADR 0007](adr/0007-desktop-and-cowork-install.md#decision), Q7).

## Recording the results

The results go in a comment on the candidate's test plan, from the guide's
results template: Part 9 of the full guide, with a column for each prompt,
or the short plan's. A new prompt adds its column there
([A new kind of answer](#a-new-kind-of-answer)). Not in a pull request's
description, which release-please rewrites.

If you ran the Claude Code comparison (above), add its line, with the
prompts' numbering of the table above:

```markdown
Claude Code comparison (prompt 1): Claude Code 2.1.x, JSON only / text only / both, shown by answers 1.1 to 1.4 (or: not run, because …)
```
