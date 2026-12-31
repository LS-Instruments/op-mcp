# Testing op-mcp {{version}} by hand: the short plan (Windows, about {{total_time}})

This guide is the part of the {{version}} test that needs a person. Claude
runs everything else itself, with `release_candidate.py test`: the
publication checks, the tools against an OpenProject container, the agent
evals, the install methods and the upgrade from {{previous}}. Its results
are a comment on {{plan}}.

{{variant_reason}}

You don't need to open any other document. Follow the steps in order. Each
step ends with a line for your result: write **Pass** or **Fail**, and a
short note when something looks odd. At the end, give your results to
Claude, or paste them into the template at the bottom and post it on
{{plan}}.

**What is tested where.** How op-mcp behaves is tested by a person **on
Windows**. The Mac needs no test by hand here: the extension is the same as
{{previous}}'s, and Claude's own part starts op-mcp on the Mac. Only when
{{final}} changes something that differs between systems does Part 4 name
steps for the Mac too, with how to install the candidate there.

**You need** a **Windows 11** computer with Claude Desktop, and a **Mac**
with Docker and Claude Code, in a clone of op-mcp, for the test OpenProject.
The two must reach each other, on the same network or over a VPN. Without a
Mac, it can run on the Windows computer: the start of Part 1 says how.

**Claude can guide you through it.** Before step 1.1, in Claude Code on the
Mac, in the clone of op-mcp where you will run step 1.2, ask Claude to guide
you through the {{version}} test. It gives you a step or two at a time, does
the steps on the Mac that it can, checks in OpenProject what each step
changed, and records your results.

**Words used here**

- **The connector** is op-mcp, the program that lets Claude work in
  OpenProject. In Claude Desktop it is installed as an **extension**.
- **The candidate** is the version under test, **{{version}}**.
- **The test OpenProject** is a throw-away OpenProject that Claude starts for
  this test, on the Mac. It holds only made-up data.

**Placeholders.** Text in angle brackets, such as `<your-test-key>`, is
something you replace with your own value. Never post real addresses,
tokens, project names or people's names on GitHub.

**Your usual set-up is replaced during the test:** your op-mcp, **the
skill** and Claude's memory. Steps 2.2 and 2.3 write down what you had, and
Part 5 puts it back.

**Tell Claude before you start.** Claude may run its own automated tests at
the same time, with its own OpenProject container (named `op-mcp-test-…`).
Never use, stop or remove that container.

## Overview

| Part | What | Time |
|---|---|---|
| 1 | The test OpenProject (Claude sets it up) and your API token | 20 min |
| 2 | Install the candidate extension over {{previous}}, and check it | 25 min |
| 3 | One list prompt (run C, prompt 1) | 5 min |
| 4 | The checks of what changed in {{final}} | {{changed_time}} |
| 5 | Put your usual set-up back, and report | 10 min |

---

{{> _rules.md}}

---

{{> _openproject.md}}

---

{{> _extension.md}}

---

## Part 3: One list prompt (Windows, 5 min)

{{> _prompts.md}}

---

## Part 4: The checks of what changed in {{final}} (Windows, {{changed_time}})

Use a normal chat with the candidate extension, against the test OpenProject.
**Data that has to exist first,** and that OpenProject's API can't create
(a category or a wiki page, say), Claude prepares when it guides you.

{{what_changed}}

---

## Part 5: Put your usual set-up back, and report (10 min)

### 5.1 Tell Claude the prompts are done

Do this **before** you switch Desktop back to your usual OpenProject: from
then on, nothing in a test conversation may change data.

1. In Claude Code, send:

   ```text
   The client check of {{version}} is done: remove its OpenProject. Run uv run --no-project scripts/release_candidate.py test {{version}} --only client-check-cleanup
   ```

**Expected:** it ends with `client-check-cleanup: pass`; the test
OpenProject and its data are gone.

- [ ] Pass / Fail: ___

### 5.2 Restore Claude Desktop

1. Remove the candidate extension (Settings → Desktop app → Extensions →
   Manage).
2. Restore the backup from step 2.2:

   ```powershell
   Copy-Item "$env:USERPROFILE\claude_desktop_config.backup.json" "$env:APPDATA\Claude\claude_desktop_config.json"
   ```

3. Install your usual op-mcp again (for example the {{previous}} extension),
   with your usual OpenProject address and token. Desktop never updates an
   extension installed from a file: a candidate left installed stays a
   candidate.
4. Quit Desktop, and open it again.
5. If you had **the skill** (step 2.3), upload it again: **Plugins** →
   **Add** → **Upload plugin**.
6. **Settings** → **Capabilities** → **Memory**: turn back on what was on
   (step 2.3).

- [ ] Pass / Fail: ___

### 5.3 Report

1. Fill in the template below.
2. Post it as a comment on {{plan_url}}, or give it to Claude to post. For
   every failure, Claude opens an issue.

- [ ] Pass / Fail: ___

### 5.4 Record the Claude Desktop version

`tests/desktop_versions.toml` lists the Claude Desktop versions each
candidate's client check passed on; the oldest is the extension's floor
(step 2.13). Record this candidate's only when the client check passed
whole.

1. If a step of Parts 2 or 3 failed, write "not recorded" and the step
   here, and leave the file as it is.
2. Otherwise, in Claude Code, send (with the Desktop version from 2.1
   (after any update), without the part in brackets, for example
   `19.9903.1`, and the link of the comment posted in 5.3):

   ```text
   Every client check of {{version}} passed. Add its [[passed]] entry to tests/desktop_versions.toml: candidate {{version}}, desktop <Desktop version>, results <link of the results comment>.
   ```

**Expected:** Claude opens a pull request that adds the entry, and its
checks pass (`tests/test_build_bundle.py` checks that the extension's range
includes every version listed).

- [ ] Pass / Fail: ___ (recorded: ___ / not recorded, because ___)

## Results template

```markdown
**Manual test of op-mcp {{version}}, short plan, Windows** (YYYY-MM-DD, by hand)

OpenProject {{openproject_version}} (test container), made-up projects and users. Claude Desktop … (…), claude.com download / Microsoft Store, Windows 11 …, model ….

| Step | Result | Note |
|---|---|---|
| 1.5 "+ API token" on /my/access_tokens | | |
| 2.4–2.5 {{previous}} installed and working | | |
| 2.6 update to {{version}} (settings kept / asked again) | | |
| 2.7 settings dialog | | menu path: ; token in Advanced options: shown / hidden |
| 2.8 address cut back | | |
| 2.9 UV Discovery | | line: |
| 2.10 Python {{python}}.… | | |
| 2.11 tools listed once | | |
| 2.12 token in no log | | |
| 2.13 Desktop … ({{desktop_floor}} or later) installed the extension, no refusal | | |
| 3.1 list prompt (part the model got: text / JSON / both) | | |
| 5.1 test OpenProject removed | | |
| 5.2 usual set-up restored (op-mcp, the skill, the memory) | | |

What changed in {{final}}:

{{changed_results}}

Failures: none / …
ADR 0006 revisit trigger: no / yes (…)
```
