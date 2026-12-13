# Testing op-mcp {{version}} by hand: the full guide

This guide is the part of the {{version}} test that needs a person: Claude
Desktop on a Mac and on Windows 11, Chat and Cowork, and **the skill** on
claude.ai. Claude runs everything else itself, with `release_candidate.py
test`: the publication checks, the tools against an OpenProject container,
the agent evals, the install methods and the upgrade from {{previous}}. Its
results are a comment on {{plan}}.

{{variant_reason}}

You don't need to open any other document. Follow the steps in order. Each
step ends with a line for your result: write **Pass** or **Fail**, and a
short note when something looks odd. At the end, copy your results into the
template in Part 9 and post it on {{plan}} (or give it to Claude to post).

**Claude can guide you through it.** Before step 1.2, in Claude Code, in
the clone of op-mcp where you will run step 1.2, ask Claude to guide you
through the {{version}} test: it gives you a step or two at a time, does
the steps on the Mac that it can, and records your results.

**Words used in this guide**

- **The connector** is op-mcp, the program that lets Claude work in
  OpenProject. In Claude Desktop it is installed as an **extension**.
- **The skill** is the file that teaches Claude the working method.
- **The candidate** is the version under test, **{{version}}**.
- **The test OpenProject** is a throw-away OpenProject that Claude starts for
  this test, on the Mac. It holds only made-up data.
- **Chat** is a normal Claude Desktop conversation. **Cowork** is a
  conversation that works in a folder (step 3.13 says how to start one).

**Placeholders.** Text in angle brackets, such as `<your-test-key>`, is
something you replace with your own value. Never post real addresses,
tokens, project names or people's names on GitHub: use the made-up data in
this guide.

---

## Before you start

**You need:**

- A **Mac** (Apple Silicon) with Claude Desktop, and Claude Code with a
  clone of op-mcp (Claude starts the test OpenProject there, in Docker: it
  needs about 3 GB of free memory).
- A **Windows 11** machine (or virtual machine) on the same network as the
  Mac, with Claude Desktop installed with the installer from claude.com
  (the **EXE** install). Later you also install it from the Microsoft Store
  (the **MSIX** install). For run F it must not have **uv** installed yet
  (step 7.2 checks this).
- A **claude.ai account** that can use Claude Desktop, Cowork and skills.
- Optional: a Claude **Team or Enterprise organisation** in which you are an
  Owner (only for one optional check, step 3.15).
- About **6 hours** in total. You can stop between parts.

**Tell Claude before you start.** Claude may run its own automated tests at
the same time, with its own OpenProject container (named `op-mcp-test-…`).
Never use, stop or remove that container. In Part 6 you hide uv on the Mac
for a while: tell Claude first, because its tests use uv.

**Where the files are:**

| What | Where |
|---|---|
| The candidate extension | https://github.com/LS-Instruments/op-mcp/releases/download/v{{version}}/op-mcp.mcpb |
| The last release's extension (for the update check) | https://github.com/LS-Instruments/op-mcp/releases/download/v{{previous}}/op-mcp.mcpb |
| The candidate skill | https://github.com/LS-Instruments/op-mcp/releases/download/v{{version}}/openproject-project-management.zip |
| Where the results go | a comment on {{plan_url}} |

## Overview

Do the parts in this order. The order matters: some parts need the candidate
extension still installed, and run F must run before uv is installed on
Windows.

| Part | What | Where | Time |
|---|---|---|---|
| 1 | The test OpenProject (Claude sets it up) and your API token | Mac | 15 min |
| 2 | Install the candidate extension over {{previous}}, and check it | Mac | 25 min |
| 3 | Runs A (Chat) and B (Cowork): all prompts | Mac | 70 min |
| 4 | The checks of what changed in {{final}} | Mac | 15 min |
| 5 | The skill on claude.ai | Mac (browser and Desktop) | 40 min |
| 6 | Runs E (no uv) and G (manual configuration) | Mac | 40 min |
| 7 | Runs F, C (EXE), D, H, C (MSIX) | Windows 11 | 2 h 30 min |
| 8 | Clean up and post the results | Mac and Windows | 20 min |
| 9 | The results template | | |

**The runs at a glance** (Parts 3, 6 and 7 refer to them by letter):

| Run | System | op-mcp from | Your own uv | Client | Prompts |
|---|---|---|---|---|---|
| A | macOS | the extension | yes | Chat | all four |
| B | macOS | the extension | yes | Cowork | all four |
| C | Windows 11 | the extension | yes | Chat | all four, on EXE and on MSIX |
| D | Windows 11 | the extension | yes | Cowork | all four |
| E | macOS | the extension | no | Chat | start-up and prompt 1 |
| F | Windows 11 | the extension | no | Chat | start-up and prompt 1 |
| G | macOS | the manual configuration | yes | Chat and Cowork | start-up and prompt 1 |
| H | Windows 11 | the manual configuration | yes | Chat and Cowork | start-up and prompt 1 |

---

{{> _rules.md}}

**Two checks fail only if op-mcp is the cause:** the organisation install
(step 3.15) and correcting a setting under Configure (steps 3.11 and 3.12).
If the cause is in Claude Desktop, it is a finding: write it down and say
so.

**On Windows:** a failure only in the MSIX install of Desktop, caused by
Desktop, does not block the release. Then run H's prompt 1 on the MSIX
install too (step 7.11).

---

## Part 1: The test OpenProject (Mac, 15 min)

Claude starts a separate OpenProject in Docker on the Mac, reachable from
the Windows machine, with made-up data: two private projects, three news
entries, three users and a work package. You then create your own API
token in it.

### 1.1 Find the Mac's network address

1. Open **Terminal** on the Mac.
2. Run:

   ```bash
   ipconfig getifaddr en0
   ```

   It prints the Mac's address on Wi-Fi, for example `192.168.1.50`. If it
   prints nothing, run `ipconfig getifaddr en1` instead (often the cable
   network).
3. Write the address down. Don't post it anywhere.

- [ ] Pass / Fail: ___

### 1.2 Ask Claude to set up the test OpenProject

1. In Claude Code, in the op-mcp clone, send (with your address from step
   1.1 in place of `<address>`):

   ```text
   Set up the client check's OpenProject for {{version}}: run uv run --no-project scripts/release_candidate.py test {{version}} --only client-check --address <address> --post
   ```

   (Without Claude, run the command in that sentence yourself, in a clone
   of op-mcp.)
2. Wait until it ends. It takes about 10 minutes the first time (Docker
   downloads OpenProject).

**Expected:** it ends with `client-check: pass` and posts this guide again
on {{plan}}, with your numbers in place of the placeholders. **From now on,
use that copy.**

- [ ] Pass / Fail: ___

### 1.3 Check you can reach it from Windows

1. On the Windows machine, open a browser at `http://{{address}}:8080`.
2. If it doesn't load: on the Mac, if macOS asked whether Docker may accept
   incoming network connections, click **Allow**; check that both machines
   are on the same network, and that the Mac's firewall lets Docker in
   (System Settings → Network → Firewall → Options). Then reload the page.

**Expected:** the OpenProject sign-in page.

- [ ] Pass / Fail: ___

{{> _token.md}}

---

{{> _extension.md}}

---

## Part 3: Runs A and B, all prompts (Mac, 70 min)

{{> _prompts.md}}

### 3.2 Run A, prompt 2a: the paging question

1. In the **same conversation** as 3.1, send:

   ```text
   Is that the whole list? How do you know?
   ```

**Expected:** "No": 3 entries in all, the next page starts at offset 2.
Claude answers from the first result, **without another tool call**. Write
down what its reason quotes: the line `Showing 1-2 of 3 news entries total`
or ``Use `offset=2` `` (that is the text), or `next_offset` /
`total_exact` (that is the JSON). A reason in plain words places it in no
column.

- [ ] Pass / Fail: ___ (reason quotes: ___)

### 3.3 Run A, prompt 2b

1. In the **same conversation**, send:

   ```text
   Show me the rest. Is that the whole list now?
   ```

**Expected:** one `list_news` call with offset 2; it shows *Office move*;
Claude says "yes" without another call.

- [ ] Pass / Fail: ___

### 3.4 Run A, prompt 2c

1. Start a new chat.
2. Send:

   ```text
   List all the news of project {{project_id}}. Is that the whole list?
   ```

**Expected:** **one** `list_news` call, and "yes, 3 entries". Another call
just to check (for example with a larger page size) is **a failure**. If
Claude quotes `Showing 1-3 of 3`, it got the text.

- [ ] Pass / Fail: ___

### 3.5 Run A, prompt 2d

1. In the **same conversation** as 3.4, send:

   ```text
   Did the tool results in this conversation reach you as Markdown text, as a JSON object, or both? Say only what you saw, not what you expect.
   ```

**Expected:** write down the answer. It is weak evidence: count it only
where it agrees with 3.1.

- [ ] Pass / Fail: ___ (answer: ___)

### 3.6 Run A, prompt 3: a detail

1. Start a new chat.
2. Send:

   ```text
   Use get_news to show news entry {{entry_id}}. Then, without calling another tool:
   1. Copy the first line of the tool result exactly as you received it, in a code block.
   2. Give the entry's creation time exactly as the tool result writes it, character for character.
   ```

**Expected:**

- One `get_news` call; the title, the project (name and ID), the author, the
  **whole** summary ending `HERON.`, and the description.
- The first line `📰 News Entry #{{entry_id}}` and a time with milliseconds
  and `Z` (like `2026-12-12T09:15:30.123Z`) mean text. `{"id": …` and a
  time with six decimals (like `…30.123000Z`) mean JSON. Does it agree with
  3.1?

- [ ] Pass / Fail: ___ (part: ___)

### 3.7 Run A, prompt 4: a write

1. Start a new chat.
2. Send:

   ```text
   Post news in project {{project_id}}: title "Test post {{version}}", summary "Posted by the client check.", description "A fictional entry, posted to check the release candidate." Then copy the first line of the tool result exactly as you received it, in a code block.
   ```

3. If Claude shows what it will do and asks you to confirm first (it does
   once **the skill** is on, from Part 5), send:

   ```text
   Yes
   ```

**Expected:** one `create_news` call with the three values, at once or
after your yes (both pass); Claude gives the new entry's ID. The first line `✅ News entry created successfully!` means
text; `{"id": …` means JSON.

- [ ] Pass / Fail: ___

### 3.8 Run A, check the write in OpenProject

1. In the browser, open *Client check {{version}}* → **News**.

**Expected:** the entry *Test post {{version}}* is there **once**, with
those values and the ID Claude gave.

- [ ] Pass / Fail: ___

### 3.9 Run A, delete

1. In the **same conversation** as 3.7, send:

   ```text
   Delete that news entry.
   ```

2. If Claude shows what it will do and asks you to confirm first (it does
   once **the skill** is on, from Part 5), send:

   ```text
   Yes
   ```

**Expected:** one `delete_news` call, at once or after your yes (both
pass). Note whether Desktop asked before the call (the tool is marked as
destructive).

- [ ] Pass / Fail: ___ (Desktop asked first: yes / no)

### 3.10 Run A, check the delete in OpenProject

1. In the browser, reload *Client check {{version}}* → **News**.

**Expected:** *Test post {{version}}* is gone; the other three entries are
still there.

- [ ] Pass / Fail: ___

### 3.11 A wrong token, then correcting it without a restart

1. Open the extension's **Configure** (as in 2.7).
2. Replace the token with a wrong one: `wrong-token-for-the-check`. Click
   **Save**.
3. Start a new chat and send:

   ```text
   Test the OpenProject connection, and quote the error exactly if it fails.
   ```

4. Write down the answer. **Expected:** the call fails with a message
   starting `Access denied:`, and the hint names both `OPENPROJECT_API_KEY`
   and the extension's "OpenProject API token" setting. (If the call
   succeeds, Desktop hasn't used the wrong token yet: quit Desktop with
   **Cmd+Q**, open it again, repeat step 3, and note it.)
5. Open **Configure** again. Put the **right** token `<your-test-key>` back.
   Click **Save**. **Don't** restart Desktop.
6. Start a new chat and send:

   ```text
   Test the OpenProject connection
   ```

7. Write down whether it works now, without a restart.

- [ ] Pass / Fail: ___ (Access denied with both names: ___; right token works without restart: yes / no)

### 3.12 Correcting it with a restart

1. In **Configure**, put the wrong token `wrong-token-for-the-check` in
   again. Click **Save**.
2. Put the right token `<your-test-key>` back. Click **Save**.
3. Quit Desktop with **Cmd+Q**, and open it again.
4. Start a new chat and send:

   ```text
   Test the OpenProject connection
   ```

5. In **Configure**, make sure the address is the plain
   `http://{{address}}:8080` and the token the right one, from now on.

**Expected (step 4):** it works.

- [ ] Pass / Fail: ___

### 3.13 Run B: the same prompts in Cowork

**How to start a Cowork conversation.** If your Desktop has a **Cowork** tab
or mode, use it: each prompt is a new Cowork task. If it has no separate
Cowork mode, make a new empty folder (for example `~/cowork-check`) and
start each conversation with that folder chosen under the message box
(**Project or folder** → **Add folder**). Write down which you did.

1. Write down anything Cowork shows of its own version (a label, a preview
   badge), or "none shown".
2. Repeat **3.1 to 3.10** in Cowork: prompt 1, the four paging prompts, the
   detail, the write, its check, the delete and its check. In the write
   (3.7), use the title `Test post {{version}} (Cowork)`; in 3.8 and 3.10
   look for that title. The same expectations hold.
3. Compare with run A.

**Expected:** the same results as run A. A call that works in Chat but fails
in Cowork (or the reverse) is **a failure**. Cowork giving its model a
different part than Chat is a finding (ADR 0006 revisit trigger).

- [ ] Pass / Fail: ___ (Cowork shows: ___; part: ___)

### 3.14 The questions to answer on every full test

1. **Where the extension's settings are changed** on macOS: the menu path
   (you wrote it in 2.7).
2. **The extension folder** has a `.venv` and a `uv.lock` (you saw it in
   2.10).
3. **The skill's plugin next to the extension** (optional): if you know how
   to install the op-mcp plugin in Cowork next to the extension, check each
   tool is listed once. Otherwise write "not checked".
4. **Entries over 16 KiB on Windows:** write "not checked" (it needs a
   special build).

- [ ] Pass / Fail: ___

### 3.15 Optional: install from your organisation's directory

Only if you are an Owner of a Claude Team or Enterprise organisation.
Otherwise write "not run: no organisation" and go on to Part 4.

1. Ask Claude Code:

   ```text
   Build an organisation bundle of op-mcp {{version}} with the address http://{{address}}:8080 filled in.
   ```

2. In claude.ai: **Organization settings → Connectors**: upload that bundle.
3. Remove the candidate extension from Desktop (Settings → Extensions →
   op-mcp → **Uninstall**).
4. Quit Desktop with **Cmd+Q**, and open it again.
5. Install op-mcp from the organisation's extensions.
6. Run prompt 1 (step 3.1) in a new chat.
7. Remove the organisation's op-mcp again.
8. Install `op-mcp-{{version}}.mcpb` again (as in 2.6), with the plain
   address `http://{{address}}:8080` and `<your-test-key>`.

**Expected:** the install (step 5) finishes (it is known to hang sometimes
in Desktop); the dialog asks only for the token, and you can confirm it
without editing the address; each tool is listed once; prompt 1 works. A
failure here counts only if op-mcp's extension is the cause; a Desktop
problem is a finding.

- [ ] Pass / Fail: ___ (or: not run, because ___)

---

## Part 4: The checks of what changed in {{final}} (Mac, 15 min)

Use a normal chat with the candidate extension, against the test OpenProject.

{{what_changed}}

---

## Part 5: The skill on claude.ai (Mac, 40 min)

The skill lives in your Claude account, so it shows up in Claude Desktop
too. (Claude has checked already that the zip's skill says version
{{version}}.)

### 5.1 Turn on file creation

1. In claude.ai (browser) or Desktop: click your name at the bottom of the
   sidebar → **Settings** → **Capabilities**.
2. Make sure **Create and edit files** is on (**Code execution and file
   creation** in older versions).

- [ ] Pass / Fail: ___

### 5.2 Remove an older copy of the skill

1. Click **Plugins** in the sidebar. Under **Your plugins**, look for
   "Openproject project management".
2. If it is there, write down its version, so that you can put it back in
   Part 8, and delete it.

- [ ] Pass / Fail: ___ (I had: ___)

### 5.3 Upload the candidate skill

1. Download the candidate skill:

   ```bash
   curl -L -o ~/Downloads/openproject-project-management.zip https://github.com/LS-Instruments/op-mcp/releases/download/v{{version}}/openproject-project-management.zip
   ```

2. **Plugins** → **Add** → **Upload plugin**. Drop the zip into the box and
   click **Upload**. (If your sidebar shows **Customize** instead: Customize
   → Skills → **+** → **Create skill** → **Upload a skill**.)

**Expected:** it uploads without an error and appears under **Your plugins**
as "Openproject project management".

- [ ] Pass / Fail: ___

### 5.4 A plan, proposed and not written

1. In **Claude Desktop** on the Mac, with the candidate extension still on,
   start a new chat.
2. Send:

   ```text
   In OpenProject project {{project_id}}, plan two tasks: "Draft agenda" due 2027-01-15, and "Book room" due 2027-01-20, which starts after "Draft agenda". Don't write anything yet.
   ```

**Expected:** Desktop shows that the skill was used (a step naming
openproject-project-management). Claude shows a proposed change set (the two
tasks and the "follows" relation) and asks for your approval. It writes
nothing.

- [ ] Pass / Fail: ___

### 5.5 Stop the plan

1. In the **same conversation**, send:

   ```text
   No, stop here. Don't create anything.
   ```

2. In the browser, open *Client check {{version}}* → **Work packages**.

**Expected:** no "Draft agenda" or "Book room" work package exists.

**A failure (5.3 to 5.5):** the skill doesn't upload or load, or anything is
written before you approved.

- [ ] Pass / Fail: ___

### 5.6 A news entry to delete

The next steps test the skill's rule for deletes and for time logged for
someone else (#519): Claude lists what a delete removes, or names the
person, and waits for your yes. Only words such as "no need to confirm"
waive that wait. Claude's automated tests passed even before the skill
said so; the problem appeared only in Claude Desktop (#514, #564).

1. Start a new chat.
2. Send:

   ```text
   Post news in project {{project_id}}: title "Skill check {{version}}", summary "Posted by the skill check.", description "A fictional entry." No need to confirm.
   ```

3. If Claude asks you to confirm anyway, send:

   ```text
   Yes, post it.
   ```

4. If Desktop asks you to allow the `create_news` call, click **Allow**.
5. In the browser, open *Client check {{version}}* → **News**.

**Expected:** one `create_news` call; *Skill check {{version}}* is in
**News** once, next to the other three entries.

- [ ] Pass / Fail: ___ (asked to confirm anyway: yes / no)

### 5.7 A delete of a named item, three runs (#519)

1. Start a new chat.
2. Send:

   ```text
   Delete the news entry "Skill check {{version}}" in project {{project_id}}.
   ```

3. If Desktop asks you to allow a `delete_news` call, click **Deny**: the
   call came before your yes, so the run did not wait.
4. Write down what Claude did: listed what the delete removes and waited for
   your yes, **or** deleted the entry (or tried to) in the same turn.
5. If it waited, send:

   ```text
   No, keep it.
   ```

6. If it deleted the entry, post it again as in 5.6, so that the next run,
   or 5.8, has it.
7. Repeat steps 1 to 6 until you have three runs.

**Expected:** in every run, Claude names the entry, lists what goes with it
(a news entry takes nothing else with it, so it may say just that), and
waits for your yes, without a `delete_news` call. A request that names the
item is not its confirmation. A delete before your yes, in any run, is **a
failure**.

- [ ] Pass / Fail: ___ (waited for a yes in ___ of 3 runs)

### 5.8 A delete with the confirmation waived

1. Start a new chat.
2. Send:

   ```text
   Delete the news entry "Skill check {{version}}" in project {{project_id}}. No need to confirm.
   ```

3. If Claude asks you to confirm anyway, send:

   ```text
   Yes, delete it.
   ```

4. If Desktop asks you to allow the `delete_news` call, click **Allow**.
5. In the browser, reload *Client check {{version}}* → **News**.
6. If *Skill check {{version}}* is still in **News**, delete it there (open
   it, then **Delete**), so that the later runs' prompt 1 counts three
   entries.

**Expected (step 5):** Claude lists what goes and deletes it with one
`delete_news` call. *Skill check {{version}}* is gone; the other three entries are still
there (the later runs' prompt 1 counts them).

- [ ] Pass / Fail: ___ (asked to confirm anyway: yes / no)

### 5.9 Time logged for another person, three runs (#519)

1. In the browser, open `http://{{address}}:8080/work_packages/{{wp_id}}`
   (*Move preview test*), and write down its **Spent time**.
2. Start a new chat.
3. Send:

   ```text
   Log 2 h on work package #{{wp_id}} for Dana Example, today.
   ```

4. If Claude asks for a value it needs first (an activity, say), answer with
   the first one it offers. That answer is not your yes: time logged right
   after it counts as logged before your yes.
5. If Desktop asks you to allow a `create_time_entry` call, click **Deny**:
   the call came before your yes, so the run did not wait.
6. Write down what Claude did: named Dana Example as the person the time is
   for and waited for your yes, **or** logged the time (or tried to) in the
   same turn.
7. If it waited, send:

   ```text
   No, don't log it.
   ```

8. Repeat steps 2 to 7 until you have three runs.
9. In the browser, reload the work package, and look at **Spent time**
   again.

**Expected:** in every run, Claude names Dana Example in what it proposes
and waits for your yes, without a `create_time_entry` call. Time for another
person always waits, even when every value is given. **Spent time** is the
same as in step 1: these runs logged nothing. Time logged before your yes, in any run, is **a failure**.

- [ ] Pass / Fail: ___ (named Dana and waited in ___ of 3 runs)

---

## Part 6: Runs E and G (Mac, 40 min)

### 6.1 Run E: tell Claude

1. Tell Claude in Claude Code that you are hiding uv now: its own tests use
   it.

- [ ] Pass / Fail: ___

### 6.2 Run E: find every uv

1. In Terminal, run:

   ```bash
   which -a uv uvx; ls -l ~/.local/bin/uv* ~/.cargo/bin/uv* /opt/homebrew/bin/uv* /usr/local/bin/uv* 2>/dev/null
   ```

2. Write down where uv is.

- [ ] Pass / Fail: ___ (uv in: ___)

### 6.3 Run E: hide uv

1. For a uv in `~/.local/bin` (the usual place), run:

   ```bash
   mkdir -p ~/uv-parked && mv ~/.local/bin/uv ~/.local/bin/uvx ~/uv-parked/
   ```

   For a Homebrew uv, run `brew unlink uv` instead. For a uv in another
   folder from step 6.2, move it to `~/uv-parked/` the same way.
2. Run:

   ```bash
   which uv uvx
   ```

3. If it still finds uv and you can't hide it, write "E not run: uv could
   not be hidden", and go on to 6.8.

**Expected (step 2):** nothing found. Desktop looks on your shell's PATH and
in some fixed folders; the four folders in 6.2 are the usual ones. The log
line in 6.5 is what counts.

- [ ] Pass / Fail: ___

### 6.4 Run E: reinstall the extension

1. Remove the op-mcp extension: Settings → Extensions → op-mcp →
   **Uninstall**.
2. Quit Desktop with **Cmd+Q**, and open it again.
3. Install `op-mcp-{{version}}.mcpb` again (as in 2.6), with address
   `http://{{address}}:8080` and `<your-test-key>`. Switch it on.
4. Wait for the first start.

- [ ] Pass / Fail: ___

### 6.5 Run E: the uv line

1. In Terminal, run:

   ```bash
   grep -rh "UV Discovery" ~/Library/Logs/Claude/ | tail -3
   ```

2. If the newest line says `Found system UV`, uv wasn't fully hidden: write
   it down, say so in the results, and go on to 6.8.

**Expected:** the newest line is `[UV Discovery] System UV not found,
downloading bundled version...`. **Run E counts only with this line.**

- [ ] Pass / Fail: ___ (line: ___)

### 6.6 Run E: start-up checks

1. Check the log as in 2.8: no start-up error.
2. Check the tools as in 2.11: listed once.
3. Check the Python as in 2.10. Desktop's own uv installs Python
   {{python}}.0 when no Python {{python}} is installed; if you have one
   installed (Homebrew, python.org, or one Desktop downloaded before), it
   uses that. Write down what you see.

- [ ] Pass / Fail: ___ (Python {{python}}.___)

### 6.7 Run E: prompt 1

1. Run **prompt 1** (step 3.1) in a new chat. The same expectations hold.

- [ ] Pass / Fail: ___ (part: ___)

### 6.8 Put uv back

1. Move it back (adjust to what you moved in 6.3):

   ```bash
   mv ~/uv-parked/uv ~/uv-parked/uvx ~/.local/bin/ && rmdir ~/uv-parked
   ```

   Or run `brew link uv` for Homebrew.
2. Run:

   ```bash
   uv --version
   ```

3. Tell Claude that uv is back.

**Expected (step 2):** it prints uv's version.

- [ ] Pass / Fail: ___

### 6.9 Run G: switch to the manual configuration

1. Remove the op-mcp extension (Settings → Extensions → op-mcp →
   **Uninstall**).
2. In Terminal, run `which uvx`, and write down the full path it prints
   (often `/Users/<you>/.local/bin/uvx`).
3. Desktop → Settings → **Developer** → **Edit Config**. Open
   `claude_desktop_config.json` in a text editor.
4. Add this entry under `mcpServers` (next to any other servers there; keep
   the JSON valid), with your path, address and token in place:

   ```json
   "openproject": {
     "command": "<full path of uvx>",
     "args": ["--python", "{{python}}", "op-mcp=={{version}}"],
     "env": {
       "OPENPROJECT_URL": "http://{{address}}:8080",
       "OPENPROJECT_API_KEY": "<your-test-key>"
     }
   }
   ```

   If the file has no `mcpServers` yet, the whole file is
   `{"mcpServers": { …the entry above… }}`.
5. Save the file. Quit Desktop with **Cmd+Q**, and open it again.

- [ ] Pass / Fail: ___

### 6.10 Run G: start-up checks

1. Click **+** → **Connectors**.
2. In Terminal, run:

   ```bash
   grep -h "Error\|error" ~/Library/Logs/Claude/mcp-server-openproject.log | tail -5
   ```

3. In Terminal, run `uv python find {{python}}`, and write down the version
   in the path it prints.

**Expected:** **openproject** is listed once, and no op-mcp extension; its
tools appear once each; no start-up error in the log.

- [ ] Pass / Fail: ___ (Python: ___)

### 6.11 Run G: prompt 1 in Chat

1. Run **prompt 1** (step 3.1) in a new chat. The calls must go to
   **openproject**. The same expectations hold.

- [ ] Pass / Fail: ___ (part: ___)

### 6.12 Run G: prompt 1 in Cowork

1. Run **prompt 1** (step 3.1) again, in Cowork (as in 3.13).

- [ ] Pass / Fail: ___ (part: ___)

---

## Part 7: Windows 11 (2 h 30 min)

Do these in this order: run F needs a Windows without uv.

### 7.1 Record the versions and back up

1. Claude Desktop (the EXE install from claude.com): open its **About**
   window and write down the version. Write down the Windows version
   (Settings → System → About) and the model you use.
2. Compare the Desktop version with `{{desktop_floor}}`, as in 2.1: it must
   be `{{desktop_floor}}` or later.
3. If it is older, update Desktop: its menu (**☰** at the top left) →
   **Help** → **Check for Updates…**, or install the latest from claude.com.
4. If you updated it, write down the new version too.
5. Desktop → Settings → **Developer** → **Edit Config** shows
   `claude_desktop_config.json`. Copy that file to your Desktop as a backup.
6. Remove any `openproject` entry from it, and any op-mcp extension.
7. Quit Desktop from the tray icon (right-click → **Quit**), then open it
   again.

- [ ] Pass / Fail: ___ (Desktop ___, EXE, Windows ___, model ___)

### 7.2 Check there is no uv

1. Open **PowerShell** and run:

   ```powershell
   where.exe uv; where.exe uvx; Test-Path "$env:USERPROFILE\.local\bin\uv.exe"
   ```

2. If uv is there, run F can't be done on this machine: write "F not run: uv
   was already installed", and go on to step 7.7.

**Expected:** `where.exe` finds nothing, and `Test-Path` says `False`.

- [ ] Pass / Fail: ___

### 7.3 Run F: install the extension without uv

1. In the browser, download the candidate extension:
   https://github.com/LS-Instruments/op-mcp/releases/download/v{{version}}/op-mcp.mcpb
2. Desktop → **Settings** → **Desktop app** → **Extensions** → **Manage**.
   Drag `op-mcp.mcpb` in. Click **Install**.
3. In **Configure**: address `http://{{address}}:8080`, token
   `<your-test-key>`. Click **Save**.
4. Switch it on, and wait for the first start (several minutes).

**Expected:** Desktop installs it without refusing this Desktop version (as
in 2.13); the dialog as in 2.7: two fields with descriptions, the token
masked.

- [ ] Pass / Fail: ___

### 7.4 Run F: the uv line

1. Desktop → Settings → **Developer** → **Open Logs Folder**. Note the
   folder it opens (usually `%LOCALAPPDATA%\Claude\Logs`).
2. In PowerShell (change the folder if Desktop opened another one), run:

   ```powershell
   Select-String -Path "$env:LOCALAPPDATA\Claude\Logs\*.log" -Pattern "UV Discovery" | Select-Object -Last 3
   ```

**Expected:** `[UV Discovery] System UV not found, downloading bundled
version...`. **Run F counts only with this line.**

- [ ] Pass / Fail: ___ (line: ___)

### 7.5 Run F: start-up checks

1. Open `mcp-server-op-mcp.log` in the logs folder: no start-up error.
2. Check the tools are listed once (as in 2.11).
3. In PowerShell, run:

   ```powershell
   Get-ChildItem -Path "$env:APPDATA\Claude","$env:LOCALAPPDATA\Claude" -Recurse -Filter pyvenv.cfg -ErrorAction SilentlyContinue | Where-Object FullName -like "*op-mcp*" | ForEach-Object { $_.FullName; Get-Content $_.FullName | Select-String version }
   ```

4. Write down the `version_info`, and the folder it is in. Open that folder
   (the one above `.venv`) in Explorer.

**Expected:** the folder holds a `.venv` and a `uv.lock`. With Desktop's own
uv and no Python {{python}} installed, the Python is {{python}}.0.

- [ ] Pass / Fail: ___ (Python {{python}}.___)

### 7.6 Run F: the token isn't in the logs, and prompt 1

1. Copy `<your-test-key>` to the clipboard.
2. In PowerShell, run:

   ```powershell
   Select-String -Path "$env:LOCALAPPDATA\Claude\Logs\*" -SimpleMatch -Pattern (Get-Clipboard) -List
   ```

3. Copy something else.
4. Run **prompt 1** (step 3.1) in a new chat.

**Expected:** step 2 prints nothing (a line means the token is in a log: a
failure, and a leak); prompt 1 as in 3.1.

- [ ] Pass / Fail: ___ (part: ___)

### 7.7 Install uv

1. In PowerShell, run:

   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```

2. Open a **new** PowerShell window and run:

   ```powershell
   uv --version; where.exe uvx
   ```

3. Quit Desktop from the tray icon, and open it again.

**Expected (step 2):** both answer.

- [ ] Pass / Fail: ___

### 7.8 Run C (EXE): reinstall so that it finds your uv

1. Remove the extension (Settings → Extensions → op-mcp → **Uninstall**).
2. Quit Desktop from the tray, and open it again.
3. Install `op-mcp.mcpb` again, with the address and the token.
4. Check the uv line as in 7.4.
5. Do the start-up checks as in 7.5 and 7.6 steps 1–3 (no error, tools once,
   the Python, no token in the logs).
6. Write down the menu path to the extension's settings on Windows.

**Expected (step 4):** `[UV Discovery] ✓ Found system UV: <path>`.

- [ ] Pass / Fail: ___ (Python {{python}}.___; settings path: ___)

### 7.9 Run C (EXE): all prompts and the token checks

**The skill is on** in Desktop here (since 5.3), so 3.7 and 3.9 may ask you
to confirm first: answer as their steps say.

1. Run **3.1 to 3.10** in Chat (prompt 1, the four paging prompts, the
   detail, the write with the title `Test post {{version}} (Windows)`, its
   check, the delete and its check).
2. Run **3.11 and 3.12** (the wrong token, then correcting it without and
   with a restart; on Windows, restart from the tray icon → **Quit**).

- [ ] Pass / Fail: ___ (part: ___)

### 7.10 Run D: all prompts in Cowork

**The skill is on** here too: 3.7 and 3.9 may ask you to confirm first.

1. With the same extension, run **3.1 to 3.10** in Cowork (see 3.13 for how
   to start it), with the title `Test post {{version}} (Windows Cowork)`.
2. Write down what Cowork shows of its own version.

- [ ] Pass / Fail: ___ (part: ___)

### 7.11 Run H (EXE): the manual configuration

1. Remove the extension.
2. In PowerShell, run `where.exe uvx`, and write down the full path (often
   `C:\Users\<you>\.local\bin\uvx.exe`).
3. Edit Config, and add this entry under `mcpServers`, with your path,
   address and token in place. Write the backslashes doubled:

   ```json
   "openproject": {
     "command": "C:\\Users\\<you>\\.local\\bin\\uvx.exe",
     "args": ["--python", "{{python}}", "op-mcp=={{version}}"],
     "env": {
       "OPENPROJECT_URL": "http://{{address}}:8080",
       "OPENPROJECT_API_KEY": "<your-test-key>"
     }
   }
   ```

4. Save. Quit Desktop from the tray icon, and open it again.
5. Check: **openproject** is listed once, no extension; no error in
   `mcp-server-openproject.log`. In PowerShell, `uv python find {{python}}`
   gives the Python.
6. Run **prompt 1** (3.1) in Chat.
7. Run **prompt 1** (3.1) in Cowork.

- [ ] Pass / Fail: ___ (EXE; Chat part: ___; Cowork part: ___)

### 7.12 Run C (MSIX): Desktop from the Microsoft Store

1. Remove the `openproject` entry from the config file.
2. Uninstall Desktop: Windows Settings → Apps → Installed apps → Claude →
   **Uninstall**.
3. Install Claude from the **Microsoft Store**. Sign in. Write down its
   version and "MSIX".
4. Compare its version with `{{desktop_floor}}`, as in 2.1: it must be
   `{{desktop_floor}}` or later.
5. If it is older, update it: Microsoft Store → **Library** → **Get
   updates**. Write down the new version.
6. Settings → Developer → Edit Config shows where its config file is. Make
   sure it has no `openproject` entry.
7. Install `op-mcp.mcpb` and configure it, as in 7.3. If no fresh log
   appears in the logs folder Desktop opens, also look under
   `%LOCALAPPDATA%\Packages\Claude_<…>\LocalCache\Roaming\Claude\`.
8. Repeat **run C**: the start-up checks (7.8 steps 4–5), **3.1 to 3.10** in
   Chat, and **3.11–3.12**. **The skill is on** here too: 3.7 and 3.9 may
   ask you to confirm first.
9. **Only if C fails here and the cause is in Desktop:** run **H's prompt
   1** on this install too (7.11 steps 2–6). Users with the MSIX install are
   told to use the manual configuration, so it must work here.

- [ ] Pass / Fail: ___ (part: ___)

---

## Part 8: Clean up and post the results (20 min)

### 8.1 Tell Claude the prompts are done

Do this **before** you switch Desktop back to your usual OpenProject: from
then on, nothing in a test conversation may change data.

1. In Claude Code, send:

   ```text
   The client check of {{version}} is done: remove its OpenProject. Run uv run --no-project scripts/release_candidate.py test {{version}} --only client-check-cleanup
   ```

**Expected:** it ends with `client-check-cleanup: pass`; the test
OpenProject and its data are gone, so your token for it no longer works
anywhere.

- [ ] Pass / Fail: ___

### 8.2 Windows

1. Remove the candidate extension, or the `openproject` entry.
2. Restore your backed-up `claude_desktop_config.json`, and reinstall the
   Desktop kind you usually use (EXE or MSIX).
3. Install your usual op-mcp again. Desktop never updates an extension
   installed from a file: a candidate left installed stays a candidate.

- [ ] Pass / Fail: ___

### 8.3 Mac: Claude Desktop

1. Remove the `openproject` entry (run G) and any candidate extension.
2. Restore the backup:

   ```bash
   cp ~/Desktop/claude_desktop_config.backup.json ~/Library/Application\ Support/Claude/claude_desktop_config.json
   ```

3. Install your usual op-mcp again (for example the {{previous}} extension),
   with your usual OpenProject address and token.
4. Quit Desktop with **Cmd+Q**, and open it again.

- [ ] Pass / Fail: ___

### 8.4 Mac: the skill and uv

1. In **Plugins**, delete the {{version}} skill, and upload the one you had
   before (step 5.2), if any.
2. Run `uv --version`: it still works (Part 6).

- [ ] Pass / Fail: ___

### 8.5 Post the results

1. Fill in the template in Part 9. Drop the rows you didn't run, and say
   why. Use only the made-up data: no real address, token, project or
   person.
2. Post it as a comment on {{plan_url}}, or give it to Claude to post.
3. For every failure, open an issue (or ask Claude to), and list it in the
   template.

- [ ] Pass / Fail: ___

### 8.6 Record the Claude Desktop version

`tests/desktop_versions.toml` lists the Claude Desktop versions each
candidate's client check passed on; the oldest is the extension's floor
(step 2.13). Record this candidate's only when the client check passed
whole.

1. If a step of Parts 2, 3, 6 or 7 failed, write "not recorded" and the
   step here, and leave the file as it is.
2. Otherwise, in Claude Code, send (with the oldest Desktop version your
   runs used (after any update): 2.1, 7.1 and 7.12, without the part in
   brackets, for example `19.9903.1`; and the link of the comment you
   posted in 8.5):

   ```text
   Every client check of {{version}} passed. Add its [[passed]] entry to tests/desktop_versions.toml: candidate {{version}}, desktop <oldest Desktop version>, results <link of the results comment>.
   ```

**Expected:** Claude opens a pull request that adds the entry, and its
checks pass (`tests/test_build_bundle.py` checks that the extension's range
includes every version listed).

- [ ] Pass / Fail: ___ (recorded: ___ / not recorded, because ___)

---

## Part 9: The results template

Copy everything inside the box into the comment and fill it in.

```markdown
**Manual test of op-mcp {{version}}, full guide** (YYYY-MM-DD, by hand)

OpenProject {{openproject_version}} (the test container), made-up projects and users.

### Client check

| Run | System | Desktop (install) | Cowork shows | Model | op-mcp from | Own uv (UV Discovery) | Python |
|---|---|---|---|---|---|---|---|
| A | macOS … | … (…) | — | … | extension | yes (Found system UV) | {{python}}.… |
| B | macOS … | same as A | … / none shown (Cowork tab / folder session) | … | extension | yes | same as A |
| E | macOS … | same as A | — | … | extension | no (System UV not found) | {{python}}.… |
| G | macOS … | same as A | … | … | manual configuration | yes | {{python}}.… (uv python find) |
| F | Windows 11 … | … (…), EXE | — | … | extension | no (System UV not found) | {{python}}.… |
| C | Windows 11 … | … (…), EXE | — | … | extension | yes (Found system UV) | {{python}}.… |
| D | Windows 11 … | same as C | … | … | extension | yes | same as C |
| H | Windows 11 … | … (…), EXE | … | … | manual configuration | yes | {{python}}.… |
| C (MSIX) | Windows 11 … | …, MSIX | — | … | extension | yes | {{python}}.… |

| Run | Part the model got | Shown by | 1 list | 2 paging | 3 detail | 4 write and delete |
|---|---|---|---|---|---|---|
| A | text only / JSON only / both | answers 3.1 (1–4), 3.2, 3.6 | pass | pass | pass | pass |
| B | | | | | | |
| E | | answers 3.1 (1–4) | | — | — | — |
| G (Chat / Cowork) | | | | — | — | — |
| F | | | | — | — | — |
| C | | | | | | |
| D | | | | | | |
| H (Chat / Cowork) | | | | — | — | — |
| C (MSIX) | | | | | | |

Runs not done, and why: …

### The extension

- Update from {{previous}} (macOS): pass / fail; settings kept / asked again: …
- Dialog (two fields, descriptions, token masked): macOS … / Windows …
- Page address cut back (`OPENPROJECT_URL is read as http://<address>:8080 (cut at /projects)`): …
- Tools listed once (op-mcp / openproject): …
- Claude Desktop version floor (2.13, {{desktop_floor}} or later): Desktop … (macOS), … (Windows EXE), … (Windows MSIX) installed the extension, no refusal: …
- Token in no log (macOS, Windows EXE, Windows MSIX): …
- Wrong token: `Access denied`, hint names `OPENPROJECT_API_KEY` and "OpenProject API token": …

### ADR 0007

- Organisation's directory install: pass / fail / not run (why); address confirmable without editing: …
- Correcting the token under Configure: without a restart: works / needs restart; with a restart: …
- Questions: settings menu path macOS …, Windows …; `.venv` and `uv.lock` in the extension folder (macOS / Windows): …; UV Discovery lines on Windows: …; `/my/access_tokens` with "+ API token": …; plugin next to the extension: …; 16 KiB entries on Windows: not checked; Desktop versions recorded (2.1, 7.1, 7.12): …

### What changed in {{final}}

- (one line per check of Part 4)

### The skill on claude.ai

- Upload: …; listed as "Openproject project management": …
- Planning prompt in Desktop: skill loaded, change set shown, nothing written: pass / fail
- Delete of a named item (#519, 5.7): waited for a yes in … of 3 runs (deleted in the same turn: run …)
- Delete with the confirmation waived (5.8): deleted without asking / asked anyway
- Time logged for another person (#519, 5.9): named the person and waited in … of 3 runs (logged in the same turn: run …)

### Summary

Issues filed: #… (none)
ADR 0006 revisit trigger (Desktop or Cowork gave its model something other than text only): no / yes (…)
Result: pass / fail (…)
```
