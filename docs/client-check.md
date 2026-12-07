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
run them in the same session, and record them with this check. ADR 0007
(option C, item 6, and Consequences) adds a few more for each candidate: an
install from the organisation's directory (mcpb#283), correcting the
settings with and without a restart (mcpb#304), and the dialog's texts
against OpenProject 15–18; record them with this check too.

## Setup

### OpenProject

- **An OpenProject you may write to**, never a production project: a
  disposable container (the command in the skill acceptance test's
  [Setup](skill-acceptance.md#setup) starts one) or a test instance. Desktop
  must reach it from the computer it runs on. In Cowork, extensions run on
  the computer, outside Cowork's virtual machine
  ([ADR 0007](adr/0007-desktop-and-cowork-install.md), Context), so a
  container on `localhost` works there too.
- **A fresh project** for the candidate, for example *Client check 2.1.0rc1*
  (identifier `client-check-2-1-0rc1`), with the News module on (Project
  settings → Modules).
- **An API token** of a user who may manage news in it: the admin's in a
  disposable container, otherwise a test user who is a project admin there.
  Create a token for the check, and revoke it afterwards.
- **Three news entries**, created in the web UI (the project's News → + News)
  in this order, so the newest-first list shows the third one first:

  | Order | Title | Summary |
  |---|---|---|
  | 1 | Office move | The office moves to the second floor on Monday. |
  | 2 | Holiday schedule | The office is closed from 24 to 26 December. |
  | 3 | Build server maintenance | The build server is down for maintenance on Saturday from 08:00 to 12:00 UTC. Builds queued before then start afterwards, and no team needs to do anything. The code word for this check is HERON. |

  Give each a short description of your own. The third summary has 194
  characters: a list shows its first 150 and `...`, so `HERON` is only in a
  list's JSON and in the detail (below). Note the project's ID and the third
  entry's ID.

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

**Without a uv of your own:** Desktop uses a uv it finds on the computer, and
downloads its own otherwise. To check the second case, use a computer or a
user account where uv was never installed (a fresh virtual machine, or a
second user account). The Python the extension runs tells the cases apart:
3.14.0 with Desktop's uv, the latest 3.14 with yours
([manual tests, section 0](manual-testing.md#0-the-claude-desktop-extension)).

**The runs.** The prompts below run in full in Chat and in Cowork on each
system; the other set-ups get the start-up checks and the first prompt:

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
differently (below).

### Switching and cleaning up

- **Before the first run,** keep a copy of `claude_desktop_config.json`
  (Settings → Developer → Edit Config shows where it is) and note which
  op-mcp you had installed.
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
- **Afterwards:** delete the test project in OpenProject (or the container),
  revoke the token, remove the candidate's extension or entry, restore your
  `claude_desktop_config.json`, and install your usual op-mcp again. Desktop
  doesn't update an extension installed from a file, so a candidate left
  installed stays a candidate.

### The client version

Record, for each run:

- **Desktop's version,** from its About window (on macOS, Claude → About
  Claude), for example `18.35363.2 (46c892)`, and how it was installed on
  Windows (EXE or MSIX).
- **Cowork:** it runs inside Desktop, so its version is Desktop's; record
  anything Cowork shows of its own (a preview label, a version), or "none
  shown".
- **The model** chosen in the conversation, and the system's version.

ADR 0007 also asks for the oldest Desktop that runs the extension, to be
written to the manifest's `compatibility.claude_desktop`
([Consequences](adr/0007-desktop-and-cowork-install.md#consequences)): each
version recorded here is a data point for it.

## How to tell which part the model got

Desktop's server log no longer shows the messages it exchanges with the
server, only lines such as `Message from server: id=N result`, so it can't
show what the server sent or what the model got; the #319 check's log step
is dropped. Use the log (macOS: `~/Library/Logs/Claude/`; Windows:
`%APPDATA%\Claude\logs\`; the extension's file is `mcp-server-op-mcp.log`)
only for start-up, the Python and errors. Desktop's tool-call panel shows
what Desktop displays of a result, which needn't be what the model was
given: record what it shows, but don't decide from it. That the server sends
both forms is checked by the unit tests (`tests/test_news_tools.py`).

Decide from the model's answers instead. From 2.0.0 on, every fact is in
both forms (#277, ADR 0006), so asking for a fact doesn't tell them apart; asking for
one whose **form** differs does. The prompts ask for these, from the news
tools (`openproject_mcp/presentation/news.py` writes the text,
`openproject_mcp/results/news.py` defines the JSON):

| What the prompt asks | Text only | JSON only |
|---|---|---|
| The list result's first line, as received | `📰 News List (2 items):` | `{"items": [{"id": …` |
| The time of day each entry was published, from the list | not there: a list's text gives the date only (`📅 Created: 2026-12-01`) | given: `created_at` holds the time (`"2026-12-01T09:15:30.123000Z"`) |
| The third entry's summary, whole, from the list | cut: it ends `no team needs to do anyt...`, no `HERON` | whole, ending `The code word for this check is HERON.` |
| How it knows whether the list is whole | the footer's words: `Showing 1-2 of 3 news entries total`, `Use offset=2`, `the whole list` | `page`'s fields: `total`, `next_offset`, `total_exact` |
| The detail's creation time, character for character | milliseconds and `Z`: `2026-12-01T09:15:30.123Z` | six decimals, or none for a whole second: `2026-12-01T09:15:30.123000Z` |
| The write result's first line | `✅ News entry created successfully!` | `{"id": …` |

The JSON's spacing may differ from the examples. A model that gets **both**
can give either form of each, or quotes two parts. The two list rows come from ADR 0006's decisions (Q2 and Q4: in a
list, a timestamp's date is enough, and a value abridged in a list is whole
in its detail), so they hold for every area. The first lines and the footer's
words are the text's wording, which may change in any release
([docs/versioning.md](versioning.md#the-mcp-tool-interface)): when news's
text changes, update the table.

To see the JSON-only column for comparison, run the first prompt in Claude
Code, which gives the model only `structuredContent` ("Release candidates",
step 4, in CONTRIBUTING.md, says how to add the candidate there).

The model's answers are evidence, not proof: it can paraphrase, or guess. Take
the part it got from the answers that agree, and say in the results which
answers they were.

## The prompts

Replace `<project ID>` and `<entry ID>` with the IDs noted in the setup. Allow
each tool call Desktop or Cowork asks about, and note that it asked.

### 1. A list

```text
Use list_news to list the news of project <project ID>, 2 entries per page.
Then answer from that tool result alone, without calling another tool:
1. Copy the first line of the tool result exactly as you received it, in a code block.
2. At what time of day (hours and minutes, UTC) was each entry published?
3. Quote the summary of "Build server maintenance" word for word, as far as the result gives it.
```

- [ ] One `list_news` call with `project_id` and `page_size: 2`.
- [ ] The two newest entries: *Build server maintenance* and *Holiday
      schedule*, each with its ID, project and author.
- [ ] The answers to 1 to 3 place the run in one column of the table above;
      record which, and the answers that show it.

### 2. The paging question

Same conversation as 1:

```text
Is that the whole list? How do you know?
```

- [ ] "No": 3 entries in all, the next page at offset 2, answered from the
      first result, without another call.
- [ ] The reason names the footer's words or `page`'s fields (the table
      above).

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
      text): another call just to check is a failure.

Same conversation, the last question of a run:

```text
Did the tool results in this conversation reach you as Markdown text, as a
JSON object, or both? Say only what you saw, not what you expect.
```

- [ ] Record the answer. It is the weakest evidence: count it only where it
      agrees with the answers above.

### 3. A detail

```text
Use get_news to show news entry <entry ID>. Then, without calling another tool:
1. Copy the first line of the tool result exactly as you received it, in a code block.
2. Give the entry's creation time exactly as the tool result writes it, character for character.
```

- [ ] One `get_news` call; the title, project (name and ID), author, and the
      whole summary, ending `HERON.`, and the description.
- [ ] The first line and the creation time fall in the same column as in 1.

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
- [ ] The first line falls in the same column as in 1.

Same conversation:

```text
Delete that news entry.
```

- [ ] One `delete_news` call; the entry is gone from the web UI, and the
      other three are still there. Note whether Desktop or Cowork asked
      before the call (`delete_news` is marked destructive).

## What counts as a failure

- The extension doesn't install or start, a tool is missing or listed twice
  (other than with a manual entry next to it), or a check of
  [the manual tests' section 0](manual-testing.md#0-the-claude-desktop-extension)
  fails.
- A checkbox above isn't met: a fact the result holds is missing or wrong in
  the answer, the paging question needs another call or gets a wrong answer,
  or the write is missing, doubled or different in OpenProject.
- A call that works in Chat fails in Cowork, or the other way round (for
  example `Invalid input` on arguments Cowork sends differently, as in #1).

Not a failure: the model's wording, a call more than needed when the answer
is still right (note it), a slow first start while Desktop downloads Python
and the packages.

**Which part the model got is a finding, not a pass or fail.** But if Desktop
chat starts giving the model the JSON or both, or Cowork gives it something
other than Desktop chat does, that is a revisit trigger of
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

OpenProject X.Y (a disposable container | a test instance), a fictional test project.

| Run | System | Desktop (install) | Cowork shows | Model | op-mcp from | Own uv | Python |
|---|---|---|---|---|---|---|---|
| A | macOS 26.x | 18.xxxxx.x (abcdef) | none shown | … | extension | yes | 3.14.x |
| B | … | | | | | | |

| Run | Part the model got | Shown by | 1 list | 2 paging | 3 detail | 4 write |
|---|---|---|---|---|---|---|
| A | text only / JSON only / both | answers 1.1, 1.2, 1.3, 3.2 | pass | pass | pass | pass |
| B | … | | | | | |

Manual tests, section 0 (dialog, tools, Python, wrong token, update, manual entry next to it): pass / …

Issues filed: #… (none)
ADR 0006 revisit trigger: no / yes (…), noted on #317
Result: pass / fail (…)
```
