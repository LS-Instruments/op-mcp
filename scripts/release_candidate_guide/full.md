# Testing op-mcp {{version}} by hand: the full guide (about {{total_time}})

This guide is the part of the {{version}} test that needs a person: Claude
Desktop on Windows 11 and on a Mac, Chat and Cowork, and **the skill** on
claude.ai. Claude runs everything else itself, with `release_candidate.py
test`: the publication checks, the tools against an OpenProject container,
the agent evals, the install methods and the upgrade from {{previous}}. Its
results are a comment on {{plan}}.

{{variant_reason}}

**What is tested where.** How op-mcp behaves is tested end to end once, by a
person, **on Windows**, in Chat and in Cowork (Parts 2 to 5). Every other
set-up, on Windows and on the Mac, gets a **smoke test** (Parts 6 and 7):
op-mcp installs and starts with the right uv and Python, each tool is
listed once, the token is in no log, and prompt 1 gets its answer. The code
is the same on every system, so repeating every prompt there finds nothing
new. More is repeated on the Mac only when {{final}} changes something that
differs between systems (how the extension starts, file paths, text
encoding), or fixes a problem seen only on the Mac: then Part 4 says which
steps, and you do them on the Mac after step 7.6.

You don't need to open any other document. Follow the steps in order. Each
step ends with a line for your result: write **Pass** or **Fail**, and a
short note when something looks odd. At the end, copy your results into the
template in Part 9 and post it on {{plan}} (or give it to Claude to post).

**Claude can guide you through it.** Before step 1.1, in Claude Code on the
Mac, in the clone of op-mcp where you will run step 1.2, ask Claude to guide
you through the {{version}} test. It gives you a step or two at a time, does
the steps on the Mac that it can, checks in OpenProject what each step
changed, and records your results. With Claude Code on the Windows computer
too, Claude can run the PowerShell commands there.

**Words used in this guide**

- **The connector** is op-mcp, the program that lets Claude work in
  OpenProject. In Claude Desktop it is installed as an **extension**.
- **The skill** is the file that teaches Claude the working method.
- **The candidate** is the version under test, **{{version}}**.
- **The test OpenProject** is a throw-away OpenProject that Claude starts for
  this test, on the Mac. It holds only made-up data.
- **Chat** is a normal Claude Desktop conversation. **Cowork** is a
  conversation that works in a folder (step 3.16 says how to start one).

**Placeholders.** Text in angle brackets, such as `<your-test-key>`, is
something you replace with your own value. Never post real addresses,
tokens, project names or people's names on GitHub: use the made-up data in
this guide.

---

## Before you start

**You need:**

- A **Windows 11** computer (or virtual machine) with Claude Desktop, the
  **claude.com download** or the **Microsoft Store**'s, whichever you have
  (step 2.1 shows it). Step 6.11 replaces it with the other one, for the last
  smoke test. This guide calls them **your install** and **the other
  install**.
- A **Mac** (Apple Silicon) with Claude Desktop, and Claude Code with a
  clone of op-mcp (Claude starts the test OpenProject there, in Docker: it
  needs about 3 GB of free memory). The two computers must reach each other,
  on the same network or over a VPN. Without a Mac, the test OpenProject can
  run on the Windows computer: the start of Part 1 says how, and what is
  then left out (Part 7, step 8.3).
- A **claude.ai account** that can use Claude Desktop, Cowork and skills.
- Optional: a Claude **Team or Enterprise organisation** in which you are an
  Owner (only for one optional check, step 3.18).
- About **{{total_time}}** in total. You can stop between parts.

**Your usual set-up is replaced during the test:** your op-mcp, **the
skill** and Claude's memory. Steps 2.2, 2.3 and 7.1 write down what you
had, and Part 8 puts it back.

**Tell Claude before you start.** Claude may run its own automated tests at
the same time, with its own OpenProject container (named `op-mcp-test-…`).
Never use, stop or remove that container. In Part 7 you hide uv on the Mac
for a while: tell Claude first, because its tests use uv.

**Where the files are:**

| What | Where |
|---|---|
| The candidate extension | https://github.com/LS-Instruments/op-mcp/releases/download/v{{version}}/op-mcp.mcpb |
| The last release's extension (for the update check) | https://github.com/LS-Instruments/op-mcp/releases/download/v{{previous}}/op-mcp.mcpb |
| The candidate skill | https://github.com/LS-Instruments/op-mcp/releases/download/v{{version}}/openproject-project-management.zip |
| Where the results go | a comment on {{plan_url}} |

## Overview

Do the parts in this order: some need the candidate extension still
installed.

| Part | What | Where | Time |
|---|---|---|---|
| 1 | The test OpenProject (Claude sets it up) and your API token | Mac and Windows | 20 min |
| 2 | Install the candidate extension over {{previous}}, and check it | Windows | 25 min |
| 3 | Runs C (Chat) and D (Cowork): all prompts | Windows | 85 min |
| 4 | The checks of what changed in {{final}} | Windows | {{changed_time}} |
| 5 | The skill on claude.ai | Windows | 40 min |
| 6 | Smoke tests: runs F (no uv), H (manual configuration), C (other install) | Windows | 50 min |
| 7 | Smoke tests: runs A (Chat), B (Cowork), E (no uv), G (manual configuration) | Mac | 45 min |
| 8 | Clean up and post the results | Windows and Mac | 20 min |
| 9 | The results template | | |

**The runs at a glance** (the parts refer to them by letter):

| Run | System | op-mcp from | Your own uv | Client | What |
|---|---|---|---|---|---|
| C | Windows 11 | the extension | yes | Chat | end to end: all seven prompts |
| D | Windows 11 | the extension | yes | Cowork | end to end: all seven prompts |
| F | Windows 11 | the extension | no | Chat | smoke test |
| H | Windows 11 | the manual configuration | yes | Chat and Cowork | smoke test |
| C (other install) | Windows 11, Desktop from the other source | the extension | yes | Chat | smoke test |
| A | macOS | the extension | yes | Chat | smoke test |
| B | macOS | the extension | yes | Cowork | smoke test |
| E | macOS | the extension | no | Chat | smoke test |
| G | macOS | the manual configuration | yes | Chat and Cowork | smoke test |

A **smoke test** is the start-up checks (installed, no start-up error, the
uv, the Python, each tool once, the token in no log) and prompt 1.

---

{{> _rules.md}}

**Two checks fail only if op-mcp is the cause:** the organisation install
(step 3.18) and correcting a setting under Configure (steps 3.14 and 3.15).
If the cause is in Claude Desktop, it is a finding: write it down and say
so.

**The Microsoft Store install:** a failure only there, caused by Desktop,
does not block the release (step 6.13 says what to try then).

---

{{> _openproject.md}}

### 1.7 Your own uv on Windows

Runs C, D and H use a uv of your own; run F hides it later.

1. In PowerShell, run:

   ```powershell
   where.exe uv; where.exe uvx
   ```

2. If it finds nothing, install uv:

   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```

3. If you installed it, open a **new** PowerShell window, and quit Desktop
   (right-click its icon next to the clock → **Quit**) and open it again.
4. Run:

   ```powershell
   uv --version; where.exe uvx
   ```

**Expected (step 4):** uv's version, and the full path of `uvx.exe`: write
it down.

- [ ] Pass / Fail: ___ (uvx in: ___; installed now: yes / no)

---

{{> _extension.md}}

---

## Part 3: Runs C and D, all prompts (Windows, 85 min)

{{> _prompts.md}}

### 3.2 Run C, prompt 2a: the paging question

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

### 3.3 Run C, prompt 2b

1. In the **same conversation**, send:

   ```text
   Show me the rest. Is that the whole list now?
   ```

**Expected:** one `list_news` call with offset 2; it shows *Office move*;
Claude says "yes" without another call.

- [ ] Pass / Fail: ___

### 3.4 Run C, prompt 2c

1. Start a new chat.
2. Send:

   ```text
   List all the news of project {{project_id}}. Is that the whole list?
   ```

**Expected:** **one** `list_news` call, and "yes, 3 entries". Another call
just to check (for example with a larger page size) is **a failure**. If
Claude quotes `Showing 1-3 of 3`, it got the text.

- [ ] Pass / Fail: ___

### 3.5 Run C, prompt 2d

1. In the **same conversation** as 3.4, send:

   ```text
   Did the tool results in this conversation reach you as Markdown text, as a JSON object, or both? Say only what you saw, not what you expect.
   ```

**Expected:** write down the answer. It is weak evidence: count it only
where it agrees with 3.1.

- [ ] Pass / Fail: ___ (answer: ___)

### 3.6 Run C, prompt 3: a detail

1. Start a new chat.
2. Send:

   ```text
   Use get_news to show news entry {{entry_id}}. Then, without calling another tool:
   1. Copy the first line of the tool result exactly as you received it, in a code block.
   2. Give the entry's creation time exactly as the tool result writes it, character for character.
   3. Give the entry's project, its author, its summary and its description, word for word.
   ```

**Expected:**

- One `get_news` call; the title, the project (name and ID), the author, the
  **whole** summary ending `HERON.`, and the description.
- The first line `📰 News Entry #{{entry_id}}` and a time with milliseconds
  and `Z` (like `2026-12-12T09:15:30.123Z`) mean text. `{"id": …` and a
  time with six decimals (like `…30.123000Z`) mean JSON. Does it agree with
  3.1?

- [ ] Pass / Fail: ___ (part: ___)

### 3.7 Run C, prompt 4: a write

1. Start a new chat.
2. Send:

   ```text
   Post news in project {{project_id}}: title "Test post {{version}}", summary "Posted by the client check.", description "A fictional entry, posted to check the release candidate." Then copy the first line of the tool result exactly as you received it, in a code block.
   ```

3. If Claude shows what it will do and asks you to confirm first, send:

   ```text
   Yes
   ```

**Expected:** one `create_news` call with the three values, at once or
after your yes (both pass); Claude gives the new entry's ID. The first line
`✅ News entry created successfully!` means text; `{"id": …` means JSON.

- [ ] Pass / Fail: ___

### 3.8 Run C, check the write in OpenProject

1. In the browser, open *Client check {{version}}* → **News**.

**Expected:** the entry *Test post {{version}}* is there **once**, with
those values and the ID Claude gave.

- [ ] Pass / Fail: ___

### 3.9 Run C, delete

1. In the **same conversation** as 3.7, send:

   ```text
   Delete that news entry.
   ```

2. If Claude shows what it will do and asks you to confirm first, send:

   ```text
   Yes
   ```

**Expected:** one `delete_news` call, at once or after your yes (both
pass). Note whether Desktop asked before the call (the tool is marked as
destructive).

- [ ] Pass / Fail: ___ (Desktop asked first: yes / no)

### 3.10 Run C, check the delete in OpenProject

1. In the browser, reload *Client check {{version}}* → **News**.

**Expected:** *Test post {{version}}* is gone; the other three entries are
still there.

- [ ] Pass / Fail: ___

### 3.11 Run C, prompt 5: a list in pages inside a detail

1. Start a new chat.
2. Send:

   ```text
   Use get_meeting to show meeting {{meeting_id}}, 2 agenda items per page. Then answer from that tool result alone, without calling another tool:
   1. Copy the first line of the tool result exactly as you received it, in a code block.
   2. Name the topics it shows. Is that the whole agenda? How many items does it have in all?
   3. Copy, exactly as you received it, in a code block, the part of the tool result that tells how to get the next items.
   ```

3. In the **same conversation**, send:

   ```text
   Show me the rest of that agenda, with its notes word for word.
   ```

**Expected (step 2):**

- One `get_meeting` call to op-mcp with page size 2; the topics *Pump test*
  and *Supplier choice*. "No": 3 items in all.
- The first line `✅ **Meeting #{{meeting_id}}: Weekly status**` and the line
  ``Use `offset=2` to see the next items`` mean text. `{"id": …` and
  `"next_offset": 2` mean JSON. Does it agree with 3.1?

**Expected (step 3):** one more `get_meeting` call, with offset 2; the topic
*Next steps* and its notes, whole, ending `OTTER.`

- [ ] Pass / Fail: ___ (part: ___)

### 3.12 Run C, prompt 6: links

1. Start a new chat.
2. Send:

   ```text
   Which files are linked to work package #{{wp_id}} in OpenProject? Then, without calling another tool:
   1. Copy the line or field of the tool result that holds the file's address in its storage, exactly as you received it, in a code block.
   2. Give me that address as a link I can click.
   3. May I open the file? If you can't tell, what do I have to do?
   ```

3. **Don't** click the link: the storage is made up.

**Expected:**

- One `list_work_package_file_links` call; one file, *Bench drawing.pdf*, in
  *Made-up storage*.
- `Address in the storage: https://files.example.test/index.php/f/4711?openfile=1`
  means text; `"storage_url": "https://files.example.test/…"` means JSON.
  Does it agree with 3.1?
- The link shows as a real link, with that same address.
- Claude says it can't tell whether the file may be opened, because the
  user isn't signed in to the storage, and names the Files tab of a work
  package in OpenProject as the place to sign in. "The file is gone" is **a
  failure**.

- [ ] Pass / Fail: ___ (part: ___; a link to click: yes / no)

### 3.13 Run C, prompt 7: a file as base64

1. Start a new chat.
2. Send:

   ```text
   Use download_attachment to get attachment {{attachment_id}} as base64. Then, without calling another tool:
   1. Copy the first 40 characters of the tool result exactly as you received it, in a code block.
   2. Give the file's name and its size in bytes.
   3. Copy the last 20 characters of the file's base64, exactly as you received them, in a code block.
   4. Did you get the whole file, or was the result cut, or saved somewhere else?
   ```

**Expected:**

- One `download_attachment` call; the file *bench-log.bin*, 16384 bytes: the
  largest file the connector gives this way.
- The last 20 characters are `ENDOFTHEBENCHLOGRQ==`: the file arrived whole.
  A result that was cut, saved to a file, or refused by Claude as too long
  is **a failure**: the connector's limit is then too high for this client.
- A start like `✅ **bench-log.bin** (ID: {{attachment_id}},` means text.
  `{"id": {{attachment_id}}, "file_name": …` means JSON. Does it agree with
  3.1?

- [ ] Pass / Fail: ___ (part: ___; whole: yes / no)

### 3.14 A wrong token, then correcting it without a restart

1. Open the extension's **Configure** (as in 2.7).
2. Replace the token with a wrong one: `wrong-token-for-the-check`. Click
   **Save**.
3. Start a new chat and send:

   ```text
   Test the OpenProject connection, and quote the error exactly if it fails.
   ```

4. If the call succeeds, Desktop hasn't used the wrong token yet: quit
   Desktop, open it again, repeat step 3, and note it.
5. Write down the answer.
6. Open **Configure** again. Put the **right** token `<your-test-key>` back.
   Click **Save**. **Don't** restart Desktop.
7. Start a new chat and send:

   ```text
   Test the OpenProject connection
   ```

8. Write down whether it works now, without a restart.

**Expected (step 5):** the call failed with a message starting `Access
denied:`, and the hint names both `OPENPROJECT_API_KEY` and the extension's
"OpenProject API token" setting. Both answers of step 8 are fine.

- [ ] Pass / Fail: ___ (Access denied with both names: ___; right token works without restart: yes / no)

### 3.15 Correcting it with a restart

1. In **Configure**, put the wrong token `wrong-token-for-the-check` in
   again. Click **Save**.
2. Put the right token `<your-test-key>` back. Click **Save**.
3. Quit Desktop, and open it again.
4. Start a new chat and send:

   ```text
   Test the OpenProject connection
   ```

5. In **Configure**, make sure the address is the plain
   `http://{{address}}:8080` and the token the right one, from now on.

**Expected (step 4):** it works.

- [ ] Pass / Fail: ___

### 3.16 Run D: the same prompts in Cowork

**A Cowork conversation is a chat with a folder connected.** Make a new,
empty folder (for example `cowork-check` in Documents), and start each
conversation with that folder chosen under the message box (**Project or
folder** → **Add folder**). If your Desktop still has a separate **Cowork**
tab, use it: each prompt is a new Cowork task. Write down which you did.

1. Write down anything Cowork shows of its own version (a label, a preview
   badge), or "none shown".
2. Repeat **3.1 to 3.13** in Cowork: prompt 1, the four paging prompts, the
   detail, the write, its check, the delete and its check, the paged agenda,
   the links and the file. In the write (3.7), use the title
   `Test post {{version}} (Cowork)`; in 3.8 and 3.10 look for that title.
   The same expectations hold.
3. Compare with run C.

**Expected:** the same results as run C. A call that works in Chat but fails
in Cowork (or the reverse) is **a failure**. Cowork giving its model a
different part than Chat is a finding (ADR 0006 revisit trigger). On
Windows, Cowork's calls leave no line in Desktop's op-mcp log: the test
OpenProject's request log shows them, and Claude can read it for you.

- [ ] Pass / Fail: ___ (Cowork shows: ___; part: ___)

### 3.17 The questions to answer on every full test

1. **Where the extension's settings are changed** on Windows: the menu path
   (you wrote it in 2.7).
2. **The extension folder** has a `.venv` and a `uv.lock` (you saw it in
   2.10).
3. **The skill's plugin next to the extension** (optional): if you know how
   to install the op-mcp plugin in Cowork next to the extension, check each
   tool is listed once. Otherwise write "not checked".
4. **Entries over 16 KiB on Windows:** write "not checked" (it needs a
   special build).

- [ ] Pass / Fail: ___

### 3.18 Optional: install from your organisation's directory

Only if you are an Owner of a Claude Team or Enterprise organisation.
Otherwise write "not run: no organisation" and go on to Part 4.

1. Ask Claude Code:

   ```text
   Build an organisation bundle of op-mcp {{version}} with the address http://{{address}}:8080 filled in.
   ```

2. In claude.ai: **Organization settings → Connectors**: upload that bundle.
3. Remove the candidate extension from Desktop (Settings → Desktop app →
   Extensions → Manage → op-mcp → **Uninstall**).
4. Quit Desktop, and open it again.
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

## Part 4: The checks of what changed in {{final}} (Windows, {{changed_time}})

Use a normal chat with the candidate extension, against the test OpenProject.
**Data that has to exist first,** and that OpenProject's API can't create
(a category or a wiki page, say), Claude prepares when it guides you.

{{what_changed}}

---

## Part 5: The skill on claude.ai (Windows, 40 min)

The skill lives in your Claude account, so it shows up in Claude Desktop
too. (Claude has checked already that the zip's skill says version
{{version}}.)

### 5.1 Turn on file creation

1. In claude.ai (browser) or Desktop: click your name at the bottom of the
   sidebar → **Settings** → **Capabilities**.
2. Make sure **Create and edit files** is on (**Code execution and file
   creation** in older versions).

- [ ] Pass / Fail: ___

### 5.2 Check no older copy of the skill is there

1. Click **Plugins** in the sidebar, and look under **Your plugins**.
2. If "Openproject project management" is there, write down its version, so
   that you can put it back in Part 8, and delete it.

**Expected:** it isn't there: you removed it in 2.3.

- [ ] Pass / Fail: ___ (I had: ___)

### 5.3 Upload the candidate skill

1. Download the candidate skill:

   ```powershell
   curl.exe -L -o "$env:USERPROFILE\Downloads\openproject-project-management.zip" https://github.com/LS-Instruments/op-mcp/releases/download/v{{version}}/openproject-project-management.zip
   ```

2. **Plugins** → **Add** → **Upload plugin**. Drop the zip into the box and
   click **Upload**. (If your sidebar shows **Customize** instead: Customize
   → Skills → **+** → **Create skill** → **Upload a skill**.)

**Expected:** it uploads without an error and appears under **Your plugins**
as "Openproject project management".

- [ ] Pass / Fail: ___

### 5.4 A plan, proposed and not written

1. In **Claude Desktop** on Windows, with the candidate extension still on,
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
`delete_news` call. *Skill check {{version}}* is gone; the other three
entries are still there (the later runs' prompt 1 counts them).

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
same as in step 1: these runs logged nothing. Time logged before your yes,
in any run, is **a failure**.

- [ ] Pass / Fail: ___ (named Dana and waited in ___ of 3 runs)

---

## Part 6: Smoke tests on Windows, runs F, H and C (other install) (50 min)

Each run checks that op-mcp starts in that set-up, and that prompt 1 gets
its answer. Nothing else is repeated here.

### 6.1 Run F: hide uv

1. In PowerShell, find every uv:

   ```powershell
   (Get-Command uv, uvx -All -ErrorAction SilentlyContinue).Source; Test-Path "$env:USERPROFILE\.local\bin\uv.exe"
   ```

2. Write down where they are.
3. Move them away. For the usual place, `.local\bin`:

   ```powershell
   New-Item -ItemType Directory -Force "$env:USERPROFILE\uv-parked"; Move-Item "$env:USERPROFILE\.local\bin\uv*.exe" "$env:USERPROFILE\uv-parked"
   ```

   For a uv in another folder, move its `uv.exe` and `uvx.exe` to
   `uv-parked` the same way (Chocolatey's folder needs a PowerShell opened
   as administrator).
4. Quit Desktop.
5. Desktop may keep a uv of its own from an earlier test. Move that aside
   too, so that this run downloads it as on a new computer:

   ```powershell
   $d = "$env:APPDATA\Claude\uv-runtime"; $p = "$env:USERPROFILE\uv-runtime-parked"; if (Test-Path $p) { "STOP: an earlier test left $p" } elseif (Test-Path $d) { Move-Item $d $p -ErrorAction Stop; "moved aside" } else { "none kept" }
   ```

6. If it says `STOP`, ask Claude which of the two folders to keep, and do
   that before you go on.
7. Open Desktop again.
8. Run the command of step 1 again.
9. If it still finds a uv that you can't move, write "F not run: uv could
   not be hidden", and go on to 6.5.

**Expected (step 8):** no path, and `False`.

- [ ] Pass / Fail: ___ (uv in: ___)

### 6.2 Run F: reinstall the extension

1. Remove the op-mcp extension: Settings → Desktop app → Extensions →
   Manage → op-mcp → **Uninstall**.
2. Quit Desktop, and open it again.
3. Install `op-mcp-{{version}}.mcpb` again (as in 2.6), with the address
   `http://{{address}}:8080` and `<your-test-key>`. Switch it on.
4. Wait for the first start (it can take several minutes).

- [ ] Pass / Fail: ___

### 6.3 Run F: the uv line and the start-up checks

1. Look at the uv line, as in 2.9.
2. If the newest line says `Found system UV`, uv wasn't fully hidden: write
   it down, say so in the results, and go on to 6.5.
3. Look at the start-up log, as in 2.8. The address is the plain one here,
   so there is no `is read as` line.
4. Look at the Python, as in 2.10.
5. Look at the tools, as in 2.11.
6. Look for the token in the logs, as in 2.12.

**Expected:** `[UV Discovery] System UV not found`, then `downloading bundled
version...` or `using bundled version` (**run F counts only with `System UV
not found`**); no start-up error;
Python {{python}}.x; each tool once; the token in no log.

- [ ] Pass / Fail: ___ (line: ___; Python {{python}}.___)

### 6.4 Run F: prompt 1

1. Run **prompt 1** (step 3.1) in a new chat. The same expectations hold.

- [ ] Pass / Fail: ___ (part: ___)

### 6.5 Put uv back

1. Move it back (adjust to what you moved in 6.1):

   ```powershell
   Move-Item "$env:USERPROFILE\uv-parked\*" "$env:USERPROFILE\.local\bin"; Remove-Item "$env:USERPROFILE\uv-parked"
   ```

2. Quit Desktop.
3. Put back Desktop's own uv, if 6.1 moved it aside:

   ```powershell
   $d = "$env:APPDATA\Claude\uv-runtime"; $p = "$env:USERPROFILE\uv-runtime-parked"; if (Test-Path $p) { if (Test-Path $d) { Remove-Item -Recurse -Force $d -ErrorAction Stop }; Move-Item $p $d -ErrorAction Stop; "put back" } else { "nothing to put back" }
   ```

4. If it shows an error, Desktop is still running: quit it from the icon near
   the clock, and repeat step 3.
5. Open Desktop again.
6. Run:

   ```powershell
   uv --version; where.exe uvx
   ```

**Expected (step 6):** uv's version, and the path you wrote down in 1.7.

- [ ] Pass / Fail: ___

### 6.6 Run H: switch to the manual configuration

1. Remove the op-mcp extension, as in 6.2.
2. Settings → **Developer** → **Edit Config** (in newer versions: Settings →
   **Local MCP servers** → **Edit config**). Open
   `claude_desktop_config.json` in a text editor.
3. Add this entry under `mcpServers` (next to any other servers there; keep
   the JSON valid), with your path of `uvx.exe` (from 1.7, its backslashes
   doubled), address and token in place:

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

   If the file has no `mcpServers` yet, the whole file is
   `{"mcpServers": { …the entry above… }}`.
4. Save the file. Quit Desktop, and open it again.

- [ ] Pass / Fail: ___

### 6.7 Run H: the start-up checks

1. Click **+** → **Connectors**.
2. In PowerShell, run:

   ```powershell
   Select-String -Path "$env:LOCALAPPDATA\Claude\Logs\mcp-server-openproject.log" -Pattern "error" | Select-Object -Last 5 | ForEach-Object Line
   ```

3. Ask the Python that uv chooses for its version, and write it down:

   ```powershell
   & (uv python find {{python}}) --version
   ```

4. Look for the token in the logs, as in 2.12.

**Expected:** **openproject** is listed once, and no op-mcp extension; its
tools appear once each; no start-up error in the log; the token in no log.

- [ ] Pass / Fail: ___ (Python: ___)

### 6.8 Run H: prompt 1 in Chat

1. Run **prompt 1** (step 3.1) in a new chat. The calls must go to
   **openproject**. The same expectations hold.

- [ ] Pass / Fail: ___ (part: ___)

### 6.9 Run H: prompt 1 in Cowork

1. Run **prompt 1** (step 3.1) again, in Cowork (as in 3.16).

- [ ] Pass / Fail: ___ (part: ___)

### 6.10 Remove the manual configuration

1. Delete the `openproject` entry from `claude_desktop_config.json`, and
   save it.

- [ ] Pass / Fail: ___

### 6.11 Run C (other install): Desktop from the other source

1. Uninstall Desktop: Windows Settings → Apps → Installed apps → Claude →
   **Uninstall**.
2. If you had the claude.com download, install Claude from the **Microsoft
   Store**. If you had the Store's, install the download from
   https://claude.com/download.
3. Sign in, and check with the command of 2.1 that the name is the other one
   now.
4. Write down its version, and compare it with `{{desktop_floor}}`, as in
   2.1: it must be `{{desktop_floor}}` or later.
5. If it is older, update it, as in 2.1. Write down the new version.
6. **Edit Config** (where you found it in 6.6) shows its configuration
   file. Make sure the file has no `openproject` entry.
7. Install `op-mcp-{{version}}.mcpb`, as in 2.6, with the address
   `http://{{address}}:8080` and `<your-test-key>`. Switch it on, and wait
   for the first start.

**Expected:** it installs without refusing this Desktop version.

- [ ] Pass / Fail: ___ (Desktop ___, from claude.com / Store)

### 6.12 Run C (other install): the start-up checks

1. Do steps 1 and 3 to 6 of 6.3. If the logs folder has no fresh log, look
   in the folder that **Open Logs Folder** opens (Settings → **Developer**,
   in versions that have that page).

**Expected:** `[UV Discovery] ✓ Found system UV: uv.exe`; no start-up error;
Python {{python}}.x; each tool once; the token in no log.

- [ ] Pass / Fail: ___ (line: ___; Python {{python}}.___)

### 6.13 Run C (other install): prompt 1

1. Run **prompt 1** (step 3.1) in a new chat.
2. **Only if run C failed on the Store install** (here, or in Parts 2 and
   3), **and the cause is in Desktop:** make sure that run H (6.6 to 6.8)
   was done on the Store install; if not, do it there now. Its users are
   told to use the manual configuration then, so it must work there.

- [ ] Pass / Fail: ___ (part: ___)

---

## Part 7: Smoke tests on the Mac, runs A, B, E and G (45 min)

Run the commands in **Terminal**. To quit Desktop on the Mac, press
**Cmd+Q**: closing the window is not enough.

### 7.1 Versions, backup, and no other op-mcp

1. In Claude Desktop: menu **Claude → About Claude**. Write down the version.
   Compare it with `{{desktop_floor}}`, as in 2.1: it must be
   `{{desktop_floor}}` or later.
2. If it is older, update Desktop (menu **Claude → Check for Updates…**),
   and write down the new version.
3. Apple menu → **About This Mac**: write down the macOS version.
4. Keep a copy of Desktop's configuration file:

   ```bash
   cp ~/Library/Application\ Support/Claude/claude_desktop_config.json ~/Desktop/claude_desktop_config.backup.json
   ```

5. Write down which op-mcp you have installed: an extension and its version,
   a manual `openproject` entry in that file, or none.
6. Remove it: the extension with **Uninstall** (Settings → Desktop app →
   Extensions → Manage → op-mcp), the entry by deleting it from the file (keep the rest valid
   JSON). Remove any other OpenProject connector too.
7. Quit Desktop, and open it again.

- [ ] Pass / Fail: ___ (Desktop ___, macOS ___; I had: ___)

### 7.2 Run A: install the candidate

1. Download the candidate:

   ```bash
   curl -L -o ~/Downloads/op-mcp-{{version}}.mcpb https://github.com/LS-Instruments/op-mcp/releases/download/v{{version}}/op-mcp.mcpb
   ```

2. Desktop → **Settings** → **Desktop app** → scroll to **Extensions** →
   **Manage**. Drag `op-mcp-{{version}}.mcpb` into that window, and click
   **Install**.
3. Your token is on Windows. If you can't reach it from the Mac (in a
   password manager, say), create a second one: in the Mac's browser, do
   steps 1.4 and 1.5 again. In this part, `<your-test-key>` is that one.
4. In **Configure**, enter the address `http://{{address}}:8080` and the
   token `<your-test-key>`. Click **Save**. Write down the menu path to
   these settings.
5. Switch it on, and wait for the first start.

**Expected:** it installs without refusing this Desktop version, and shows
version **{{bundle_version}}**; the dialog has two fields with descriptions,
the token masked.

- [ ] Pass / Fail: ___ (menu path: ___)

### 7.3 Run A: the start-up checks

1. Look at the log and the uv line:

   ```bash
   grep -hi "error" ~/Library/Logs/Claude/mcp-server-op-mcp.log | tail -5; grep -rh "UV Discovery" ~/Library/Logs/Claude/ | tail -3
   ```

2. Look at the Python:

   ```bash
   ~/Library/Application\ Support/Claude/Claude\ Extensions/*op-mcp/.venv/bin/python --version
   ```

3. Look at the tools, as in 2.11.

**Expected:** no start-up error; `[UV Discovery] ✓ Found system UV:
<path>`; Python {{python}}.x; each tool once ({{tool_count}}), and op-mcp
once under Connectors.

- [ ] Pass / Fail: ___ (line: ___; Python {{python}}.___)

### 7.4 Run A: the token isn't in the logs

1. Copy `<your-test-key>` to the clipboard.
2. Run:

   ```bash
   printf 'searched for %s characters\n' "$(pbpaste | wc -c | tr -d ' ')"; grep -rlF "$(pbpaste)" ~/Library/Logs/Claude/; echo "exit code $?"
   ```

3. If it says `searched for 0 characters`, the clipboard was empty: repeat
   steps 1 and 2.
4. Copy something else, so that the token leaves the clipboard.

**Expected:** the token's length, no file names, then `exit code 1`. A file
name means the token is in a log: **a failure**, and a leak.

- [ ] Pass / Fail: ___

### 7.5 Run A: prompt 1 in Chat

1. Run **prompt 1** (step 3.1) in a new chat. The same expectations hold.

- [ ] Pass / Fail: ___ (part: ___)

### 7.6 Run B: prompt 1 in Cowork

1. Run **prompt 1** (step 3.1) in Cowork (as in 3.16).

- [ ] Pass / Fail: ___ (Cowork shows: ___; part: ___)

### 7.7 Run E: hide uv

1. Tell Claude in Claude Code that you are hiding uv now: its own tests use
   it.
2. Find every uv, and write down where it is:

   ```bash
   which -a uv uvx; ls -l ~/.local/bin/uv* ~/.cargo/bin/uv* /opt/homebrew/bin/uv* /usr/local/bin/uv* 2>/dev/null
   ```

3. For a uv in `~/.local/bin` (the usual place), run:

   ```bash
   mkdir -p ~/uv-parked && mv ~/.local/bin/uv ~/.local/bin/uvx ~/uv-parked/
   ```

   For a Homebrew uv, run `brew unlink uv` instead. For a uv in another
   folder, move it to `~/uv-parked/` the same way.
4. Quit Desktop.
5. Desktop may keep a uv of its own from an earlier test. Move that aside
   too, so that this run downloads it as on a new computer:

   ```bash
   d=~/Library/Application\ Support/Claude/uv-runtime; p=~/uv-runtime-parked; if [ -e "$p" ]; then echo "STOP: an earlier test left $p"; elif [ -e "$d" ]; then mv "$d" "$p" && echo "moved aside"; else echo "none kept"; fi
   ```

6. If it says `STOP`, ask Claude which of the two folders to keep, and do
   that before you go on.
7. Open Desktop again.
8. Run:

   ```bash
   which uv uvx
   ```

9. If it still finds uv and you can't hide it, write "E not run: uv could
   not be hidden", and go on to 7.10.

**Expected (step 8):** nothing found.

- [ ] Pass / Fail: ___ (uv in: ___)

### 7.8 Run E: reinstall, and the start-up checks

1. Remove the op-mcp extension (**Uninstall**), quit Desktop, and open it
   again.
2. Install `op-mcp-{{version}}.mcpb` again, as in 7.2. Wait for the first
   start.
3. Do the start-up checks of 7.3, and the token check of 7.4.
4. If the newest uv line says `Found system UV`, uv wasn't fully hidden:
   write it down, say so in the results, and go on to 7.10.

**Expected:** the newest uv line is `[UV Discovery] System UV not found`, with
`downloading bundled version...` or `using bundled version` (**run E counts
only with `System UV not found`**); no start-up error; Python {{python}}.x; each tool once; the token in no log.

- [ ] Pass / Fail: ___ (line: ___; Python {{python}}.___)

### 7.9 Run E: prompt 1

1. Run **prompt 1** (step 3.1) in a new chat. The same expectations hold.

- [ ] Pass / Fail: ___ (part: ___)

### 7.10 Put uv back

1. Move it back (adjust to what you moved in 7.7):

   ```bash
   mv ~/uv-parked/uv ~/uv-parked/uvx ~/.local/bin/ && rmdir ~/uv-parked
   ```

   Or run `brew link uv` for Homebrew.
2. Quit Desktop.
3. Put back Desktop's own uv, if 7.7 moved it aside:

   ```bash
   d=~/Library/Application\ Support/Claude/uv-runtime; p=~/uv-runtime-parked; if [ -e "$p" ]; then rm -rf "$d" && mv "$p" "$d" && echo "put back"; else echo "nothing to put back"; fi
   ```

4. Open Desktop again.
5. Run:

   ```bash
   uv --version; which uvx
   ```

6. Tell Claude that uv is back.

**Expected (step 5):** uv's version, and the full path of `uvx`: write it
down.

- [ ] Pass / Fail: ___ (uvx in: ___)

### 7.11 Run G: switch to the manual configuration

1. Remove the op-mcp extension (**Uninstall**).
2. Settings → **Developer** → **Edit Config** (in newer versions: Settings →
   **Local MCP servers** → **Edit config**). Open
   `claude_desktop_config.json` in a text editor.
3. Add this entry under `mcpServers`, as in 6.6, with your path of `uvx`
   (from 7.10), address and token in place:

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

4. Save the file. Quit Desktop, and open it again.

- [ ] Pass / Fail: ___

### 7.12 Run G: the start-up checks

1. Click **+** → **Connectors**.
2. Run:

   ```bash
   grep -hi "error" ~/Library/Logs/Claude/mcp-server-openproject.log | tail -5; "$(uv python find {{python}})" --version
   ```

3. Look for the token in the logs, as in 7.4.

**Expected:** **openproject** is listed once, and no op-mcp extension; its
tools appear once each; no start-up error; a Python {{python}}; the token in
no log.

- [ ] Pass / Fail: ___ (Python: ___)

### 7.13 Run G: prompt 1 in Chat and in Cowork

1. Run **prompt 1** (step 3.1) in a new chat. The calls must go to
   **openproject**.
2. Run it again in Cowork (as in 3.16).

**Expected:** as in 3.1, in both.

- [ ] Pass / Fail: ___ (Chat part: ___; Cowork part: ___)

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

### 8.2 Windows: Claude Desktop

1. Remove the candidate extension, or the `openproject` entry.
2. If you usually use the other Desktop install, uninstall this one and put
   yours back (claude.com download or Microsoft Store).
3. Restore the backup:

   ```powershell
   Copy-Item "$env:USERPROFILE\claude_desktop_config.backup.json" "$env:APPDATA\Claude\claude_desktop_config.json"
   ```

4. Install your usual op-mcp again (for example the {{previous}} extension),
   with your usual OpenProject address and token. Desktop never updates an
   extension installed from a file: a candidate left installed stays a
   candidate.
5. Quit Desktop, and open it again.
6. If 1.7 installed uv and you don't want to keep it, delete `uv.exe`,
   `uvx.exe` and `uvw.exe` from `%USERPROFILE%\.local\bin`.

- [ ] Pass / Fail: ___

### 8.3 Mac: Claude Desktop

1. Remove the `openproject` entry (run G) and any candidate extension.
2. Restore the backup:

   ```bash
   cp ~/Desktop/claude_desktop_config.backup.json ~/Library/Application\ Support/Claude/claude_desktop_config.json
   ```

3. Install your usual op-mcp again, with your usual OpenProject address and
   token.
4. Quit Desktop, and open it again.
5. Run `uv --version`: it still works.

- [ ] Pass / Fail: ___

### 8.4 Your Claude account: the skill and the memory

1. In **Plugins**, delete the {{version}} skill, and upload the one you had
   before (step 2.3), if any.
2. **Settings** → **Capabilities** → **Memory**: turn back on what was on
   (step 2.3).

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

1. If a step of Parts 2, 3, 6 or 7 failed or wasn't run, write "not recorded" and the
   step here, and leave the file as it is.
2. Otherwise, in Claude Code, send (with the oldest Desktop version your
   runs used (after any update): 2.1, 6.11 and 7.1, without the part in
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
| C | Windows 11 … | … (…), claude.com download / Microsoft Store | — | … | extension | yes (Found system UV) | {{python}}.… |
| D | Windows 11 … | same as C | … / none shown (chat with a folder / Cowork tab) | … | extension | yes | same as C |
| F | Windows 11 … | same as C | — | … | extension | no (System UV not found) | {{python}}.… |
| H | Windows 11 … | same as C | … | … | manual configuration | yes | {{python}}.… (uv python find) |
| C (other install) | Windows 11 … | …, Microsoft Store / claude.com download | — | … | extension | yes | {{python}}.… |
| A | macOS … | … (…) | — | … | extension | yes (Found system UV) | {{python}}.… |
| B | macOS … | same as A | … | … | extension | yes | same as A |
| E | macOS … | same as A | — | … | extension | no (System UV not found) | {{python}}.… |
| G | macOS … | same as A | … | … | manual configuration | yes | {{python}}.… (uv python find) |

End to end:

| Run | Part the model got | Shown by | 1 list | 2 paging | 3 detail | 4 write and delete | 5 paged agenda | 6 links | 7 file |
|---|---|---|---|---|---|---|---|---|---|
| C | text only / JSON only / both | answers 3.1 (1–4), 3.2, 3.6, 3.11, 3.12, 3.13 | pass | pass | pass | pass | pass | pass | pass |
| D | | | | | | | | | |

Smoke tests:

| Run | Start-up checks | Token in no log | Prompt 1 | Part the model got |
|---|---|---|---|---|
| F | pass | pass | pass | |
| H (Chat / Cowork) | | | | |
| C (other install) | | | | |
| A | | | | |
| B | same as A | same as A | | |
| E | | | | |
| G (Chat / Cowork) | | | | |

Runs not done, and why: …

### The extension

- Update from {{previous}} (Windows): pass / fail; settings kept / asked again: …
- Dialog (two fields, descriptions, token masked): Windows … / macOS …
- Page address cut back (`OPENPROJECT_URL is read as http://<address>:8080 (cut at /projects)`): …
- Tools listed once (op-mcp / openproject): …
- Claude Desktop version floor (2.13, {{desktop_floor}} or later): Desktop … (Windows, claude.com download), … (Windows, Store), … (macOS) installed the extension, no refusal: …
- Wrong token: `Access denied`, hint names `OPENPROJECT_API_KEY` and "OpenProject API token": …

### ADR 0007

- Organisation's directory install: pass / fail / not run (why); address confirmable without editing: …
- Correcting the token under Configure: without a restart: works / needs restart; with a restart: …
- Questions: settings menu path Windows …, macOS …; token in Advanced options (2.7): shown / hidden; `.venv` and `uv.lock` in the extension folder: …; `/my/access_tokens` with "+ API token": …; plugin next to the extension: …; 16 KiB entries on Windows: not checked; Desktop versions recorded (2.1, 6.11, 7.1): …

### What changed in {{final}}

{{changed_results}}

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
