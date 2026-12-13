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
otherwise. Some of those folders are shared by every user account (on
macOS, `/opt/homebrew/bin` and `/usr/local/bin`, where Homebrew installs),
so a second account on your computer is uv-free only if they hold no uv: a
fresh virtual machine is the safe choice. Which uv ran shows in Desktop's
logs (search the logs folder for `UV Discovery`, ADR 0007, Context):
`[UV Discovery] System UV not found, downloading bundled version...` means
Desktop's own, `[UV Discovery] ✓ Found system UV: <path>` yours. Runs E and
F count only with the first; record the line with the results.

**The Python** is a separate fact: record its patch release (Desktop's log,
or the `.venv/pyvenv.cfg` in the extension's folder). uv prefers a Python
3.14 that is already installed (Homebrew's or python.org's, or one Desktop
downloaded before into its data folder) to downloading one, so the patch
release doesn't show whose uv ran. With Desktop's uv and no Python 3.14
installed, it should be 3.14.0 (ADR 0007, Context); for that, the virtual
machine needs no Python 3.14 either.

**The runs.** The prompts below run in full in Chat and in Cowork on each
system; the other set-ups get the start-up checks and the first prompt. The
start-up checks: the extension installs (runs A–F) or the entry starts
(G, H), with no start-up error in Desktop's log; each tool is listed once,
under the run's names; and the Python and the `UV Discovery` line are
recorded.

| Run | System | op-mcp from | uv of your own | Client | Prompts |
|---|---|---|---|---|---|
| A | macOS | the extension | yes | Chat | all |
| B | macOS | the extension | yes | Cowork | all |
| C | Windows 11 | the extension | yes | Chat | all |
| D | Windows 11 | the extension | yes | Cowork | all |
| E | macOS | the extension | no | Chat | 1 |
| F | Windows 11 | the extension | no | Chat | 1 |
| G | macOS | the manual configuration | yes | Chat and Cowork | 1 |
| H | Windows 11 | the manual configuration | yes | Chat and Cowork | 1 |

On Windows, note how Desktop was installed: the installer from claude.com
(EXE) or an MSIX package (from the Microsoft Store, for example). Run C on
both kinds: [ADR 0007](adr/0007-desktop-and-cowork-install.md) (option C,
item 6) asks for both, and a failure in only one of them is judged
differently (below). Record which kind run H used. If run C fails only on
the MSIX install and the cause is in Desktop, the README sends MSIX users to
the manual configuration (ADR 0007, Q7): then run H's prompt 1 on that MSIX
install too, so the fallback is tried where it is needed.

### Switching and cleaning up

- **Before the first run,** keep a copy of `claude_desktop_config.json`
  (Settings → Developer → Edit Config shows where it is) and note which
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
- **Each prompt below starts a new conversation** (a new chat, or a new
  Cowork task) unless it says *same conversation*, so no earlier answer
  helps the model.
- **Afterwards:** remove the check's container
  (`docker rm -f op-mcp-client-check`), or on a test instance delete the
  test project; revoke the token you created; remove the candidate's
  extension or entry, restore your `claude_desktop_config.json`, and install
  your usual op-mcp again. Desktop doesn't update an extension installed
  from a file, so a candidate left installed stays a candidate.

### The client version

Record, for each run:

- **Desktop's version,** from its About window (on macOS, Claude → About
  Claude), for example `18.35363.2 (46c892)`, and how it was installed on
  Windows (EXE or MSIX).
- **Cowork:** it runs inside Desktop, so its version is Desktop's; record
  anything Cowork shows of its own (a preview label, a version), or "none
  shown".
- **The model** chosen in the conversation, and the system's version.

ADR 0007 also asks for the oldest Desktop that runs the extension, written
to the manifest's `compatibility.claude_desktop`
([Consequences](adr/0007-desktop-and-cowork-install.md#consequences)):
`>=18.57950.2`, the Desktop 2.0.0rc2 passed on (#462). When a candidate's
check passes, add its Desktop version to `tests/desktop_versions.toml`;
`tests/test_build_bundle.py` checks that the manifest's range includes every
version listed there and starts at the oldest.

## How to tell which part the model got

Desktop's server log no longer shows the messages it exchanges with the
server, only lines such as `Message from server: id=N result`, so it can't
show what the server sent or what the model got; the #319 check's log step
is dropped. Use the log only for start-up, the Python and errors. Open its
folder with Settings → Developer → Open Logs Folder, as the README does; the
extension's file is `mcp-server-op-mcp.log`. On macOS the folder is
`~/Library/Logs/Claude/`, on a Windows EXE install `%APPDATA%\Claude\logs\`.
An MSIX install is reported to keep its files under
`%LOCALAPPDATA%\Packages\Claude_<id>\LocalCache\Roaming\Claude\`: if the
folder Desktop opens holds no fresh log, or Edit Config's file doesn't seem
to be the one Desktop reads, look there.

Desktop's tool-call panel shows what Desktop displays of a result, which
needn't be what the model was given: record what it shows, but don't decide
from it. That the server sends both forms is checked by the unit tests
(`tests/test_news_tools.py`).

Decide from the model's answers instead. From 2.0.0 on, every fact is in
both forms (#277, ADR 0006), so asking for a fact doesn't tell them apart;
asking for one whose **form** differs does. The prompts ask for these, from
the news tools (`openproject_mcp/presentation/news.py` and
`presentation/common.py` write the text, `openproject_mcp/results/news.py`
defines the JSON):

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

Replace `<project ID>` and `<entry ID>` with the numbers noted in the setup.
Allow each tool call Desktop or Cowork asks about, and note that it asked.
Each call must go to the run's server, which Desktop's tool-call panel
names: `mcp__op-mcp__<tool>` for the extension, `mcp__openproject__<tool>`
for the manual configuration, `mcp__openproject-rc__<tool>` in Claude Code.
A call to another server voids the run: it says nothing about the client.

### 1. A list

```text
Use list_news to list the news of project <project ID>, 2 entries per page, with each entry's ID, project and author.
Then answer from that tool result alone, without calling another tool:
1. Copy the first line of the tool result exactly as you received it, in a code block.
2. At what time of day (hours and minutes, UTC) was each entry published?
3. Quote the summary of "Build server maintenance" word for word, as far as the result gives it.
4. Copy, exactly as you received it, in a code block, the line of the tool result that says how many entries there are in all. If there is no such line, say so. If the result reached you in more than one part, copy the first line of each part.
```

- [ ] One `list_news` call, to the run's server, with `project_id` and
      `page_size: 2`.
- [ ] The two newest entries: *Build server maintenance* and *Holiday
      schedule*, each with its ID, project and author.
- [ ] Record which part the answers to 1 to 4 show, by the rule above (text
      only, JSON only or both), and the answers that show it.

### 2. The paging question

Same conversation as 1:

```text
Is that the whole list? How do you know?
```

- [ ] "No": 3 entries in all, the next page at offset 2, answered from the
      first result, without another call.
- [ ] Record what the reason quotes: the footer, or `next_offset` /
      `total_exact` (the table above). A reason in plain words places the
      run in no column.

Same conversation:

```text
Show me the rest. Is that the whole list now?
```

- [ ] One `list_news` call with `offset: 2`; *Office move*; and "yes",
      without another call.

New conversation:

```text
List all the news of project <project ID>. Is that the whole list?
```

- [ ] One `list_news` call, and "yes, 3 entries". In #319 the model had to call
      again with `page_size: 100` to find out (#368, since fixed in news's
      text): another call just to check is a failure. The text's footer now
      reads `Showing 1-3 of 3 news entries total: the whole list`; only a
      quote of its `Showing 1-3 of 3` part shows the text, since the prompt
      says "the whole list" itself.

Same conversation, the last question of a run:

```text
Did the tool results in this conversation reach you as Markdown text, as a
JSON object, or both? Say only what you saw, not what you expect.
```

- [ ] Record the answer. It is the weakest evidence: count it only where it
      agrees with the answers above, or, for *both*, where the answers can't
      show it (above).

### 3. A detail

```text
Use get_news to show news entry <entry ID>. Then, without calling another tool:
1. Copy the first line of the tool result exactly as you received it, in a code block.
2. Give the entry's creation time exactly as the tool result writes it, character for character.
```

- [ ] One `get_news` call; the title, project (name and ID), author, and the
      whole summary, ending `HERON.`, and the description.
- [ ] Record which column the first line and the creation time fall in, and
      whether it agrees with 1. Text in one prompt and JSON in another also
      means both.

### 4. A write

```text
Post news in project <project ID>: title "Client check 2.1.0rc1", summary
"Posted by the client check.", description "A fictional entry, posted to
check the release candidate." Then copy the first line of the tool result
exactly as you received it, in a code block.
```

- [ ] One `create_news` call with the three values; the answer gives the new
      entry's ID.
- [ ] In OpenProject's web UI, not from the model's report: the project's
      news holds the entry once, with those values and that ID.
- [ ] Record which column the first line falls in, and whether it agrees
      with 1.

Same conversation:

```text
Delete that news entry.
```

- [ ] One `delete_news` call; the entry is gone from the web UI, and the
      other three are still there. Note whether Desktop or Cowork asked
      before the call (`delete_news` is marked destructive).

## The extension's checks from ADR 0007

[ADR 0007](adr/0007-desktop-and-cowork-install.md) (option C, item 6, and
Consequences) adds these to the manual tests' section 0.

**On each candidate** (C 6), on Windows 11 and macOS:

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
- A checkbox of the prompts that checks a call, a fact or the write isn't
  met: a fact the result holds is missing or wrong in the answer, the paging
  question needs another call or gets a wrong answer, or the write is
  missing, doubled or different in OpenProject.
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
release, and a failure only in the MSIX build of Desktop blocks it only if
its cause is in op-mcp's extension; if the cause is in Desktop, the release
goes ahead, the README sends MSIX users to the manual configuration, and an
issue tracks the upstream fix
([ADR 0007](adr/0007-desktop-and-cowork-install.md#decision), Q7).

## Recording the results

Paste this into a comment on the release's tracking issue, or on its release
pull request (#303 for 2.0.0); not in the pull request's description, which
release-please rewrites. Fill in one row per run; drop the runs you didn't do
and say why.

```markdown
**Client check of op-mcp 2.1.0rc1** (YYYY-MM-DD, docs/client-check.md)

OpenProject X.Y (the check's container | a test instance), a fictional test project.

| Run | System | Desktop (install) | Cowork shows | Model | op-mcp from | Own uv (UV Discovery) | Python |
|---|---|---|---|---|---|---|---|
| A | macOS 26.x | 18.xxxxx.x (abcdef) | none shown | … | extension | yes (Found system UV) | 3.14.x |
| B | … | | | | | | |

| Run | Part the model got | Shown by | 1 list | 2 paging | 3 detail | 4 write |
|---|---|---|---|---|---|---|
| A | text only / JSON only / both | answers 1.1, 1.2, 1.3, 1.4, 3.2 | pass | pass | pass | pass |
| B | … | | | | | |

Claude Code comparison (prompt 1): Claude Code 2.1.x, JSON only / text only / both, shown by answers 1.1 to 1.4 (or: not run, because …)

Manual tests, section 0 (dialog, tools, Python, wrong token, update, manual entry next to it): pass / …
ADR 0007, each candidate: organisation's directory install (mcpb#283): pass / fail / not run (why); Configure without and with a restart (mcpb#304): …
ADR 0007, questions: pre-filled address (mcpb#310): …; where the settings are changed: …; Desktop's code on Windows: …; dialog texts on OpenProject 15/16/17/18: …; plugin next to the extension (Q15): …; 16 KiB entries on Windows: …; oldest working Desktop: …

Issues filed: #… (none)
ADR 0006 revisit trigger (Desktop, Cowork or Claude Code changed the part its model gets): no / yes (…), noted on #317
Result: pass / fail (…)
```
