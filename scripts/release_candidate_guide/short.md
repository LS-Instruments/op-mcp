# Testing op-mcp {{version}} by hand: the short plan (Mac, about 45 minutes)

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

**Claude can guide you through it.** Before step 1.2, in Claude Code, in
the clone of op-mcp where you will run step 1.2, ask Claude to guide you
through the {{version}} test: it gives you a step or two at a time, does
the steps on the Mac that it can, and records your results.

**Words used here**

- **The connector** is op-mcp, the program that lets Claude work in
  OpenProject. In Claude Desktop it is installed as an **extension**.
- **The candidate** is the version under test, **{{version}}**.
- **The test OpenProject** is a throw-away OpenProject that Claude starts for
  this test, on this Mac. It holds only made-up data.

**Placeholders.** Text in angle brackets, such as `<your-test-key>`, is
something you replace with your own value. Never post real addresses,
tokens, project names or people's names on GitHub.

**Your usual op-mcp set-up is replaced during the test.** Step 2.2 backs it
up, and Part 5 puts it back.

**Tell Claude before you start.** Claude may run its own automated tests at
the same time, with its own OpenProject container (named `op-mcp-test-…`).
Never use, stop or remove that container.

## Overview

| Part | What | Time |
|---|---|---|
| 1 | The test OpenProject (Claude sets it up) and your API token | 15 min |
| 2 | Install the candidate extension over {{previous}}, and check it | 25 min |
| 3 | One list prompt (run A, prompt 1) | 5 min |
| 4 | The checks of what changed in {{final}} | 15 min |
| 5 | Put your usual set-up back, and report | 10 min |

---

{{> _rules.md}}

---

## Part 1: The test OpenProject (Mac, 15 min)

Claude starts a separate OpenProject in Docker on this Mac, at
`http://{{address}}:8080`, with made-up data: two private projects, three
news entries, three users and a work package. You then create your own API
token in it.

### 1.1 Make room in Docker

1. Ask Claude whether its own test container is running. If Docker Desktop
   has 6 GB of memory or less (Docker Desktop → Settings → Resources), ask
   Claude to finish with it first.

- [ ] Pass / Fail: ___

### 1.2 Ask Claude to set up the test OpenProject

1. In Claude Code, in the op-mcp clone, send:

   ```text
   Set up the client check's OpenProject for {{version}}: run uv run --no-project scripts/release_candidate.py test {{version}} --only client-check --address 127.0.0.1 --post
   ```

   (Without Claude, run the command in that sentence yourself, in a clone
   of op-mcp.)
2. Wait until it ends. It takes about 10 minutes the first time (Docker
   downloads OpenProject).

**Expected:** it ends with `client-check: pass` and posts this guide again
on {{plan}}, with your numbers in place of the placeholders. **From now on,
use that copy.**

- [ ] Pass / Fail: ___

### 1.3 Nothing to do here

The short plan has no Windows run, so the test OpenProject needs to be
reachable from this Mac only. Go on to 1.4.

{{> _token.md}}

---

{{> _extension.md}}

---

## Part 3: One list prompt (Mac, 5 min)

{{> _prompts.md}}

---

## Part 4: The checks of what changed in {{final}} (Mac, 15 min)

Use a normal chat with the candidate extension, against the test OpenProject.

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

   ```bash
   cp ~/Desktop/claude_desktop_config.backup.json ~/Library/Application\ Support/Claude/claude_desktop_config.json
   ```

3. Install your usual op-mcp again (for example the {{previous}} extension),
   with your usual OpenProject address and token. Desktop never updates an
   extension installed from a file: a candidate left installed stays a
   candidate.
4. Quit Desktop with **Cmd+Q**, and open it again.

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
**Manual test of op-mcp {{version}}, short plan, macOS** (YYYY-MM-DD, by hand)

OpenProject {{openproject_version}} (test container), made-up projects and users. Claude Desktop … (…), macOS …, model ….

| Step | Result | Note |
|---|---|---|
| 1.5 "+ API token" on /my/access_tokens | | |
| 2.4–2.5 {{previous}} installed and working | | |
| 2.6 update to {{version}} (settings kept / asked again) | | |
| 2.7 settings dialog | | menu path: |
| 2.8 address cut back | | |
| 2.9 UV Discovery | | line: |
| 2.10 Python {{python}}.… | | |
| 2.11 tools listed once | | |
| 2.12 token in no log | | |
| 2.13 Desktop … ({{desktop_floor}} or later) installed the extension, no refusal | | |
| 3.1 list prompt (part the model got: text / JSON / both) | | |
| 4.… (one row per check of what changed) | | |
| 5.1 test OpenProject removed | | |
| 5.2 usual set-up restored | | |

Failures: none / …
ADR 0006 revisit trigger: no / yes (…)
```
