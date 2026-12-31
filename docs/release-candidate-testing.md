# Testing a release candidate

Every release is published first as a release candidate, `X.Y.ZrcN`, and
tested before its release pull request is merged
([CONTRIBUTING.md, "Release candidates"](../CONTRIBUTING.md#release-candidates),
step 4). The test has two parts (decided by the maintainers, #566):

- **The machine part:** one command, `release_candidate.py test`, runs every
  check a machine can do and posts its report on the candidate's test plan.
- **The person's part:** a step-by-step guide, posted on the test plan,
  for what needs a person: Claude Desktop and Cowork on Windows and macOS,
  and the skill on claude.ai. The person follows it without reading another
  document.

**What a person tests where** (decided by the maintainers, #631):

- **Behaviour is tested end to end once, on Windows**, in Chat and in Cowork:
  every prompt, the wrong token, what changed, and the skill. Windows is what
  most people who use Claude Desktop with op-mcp have.
- **Every other platform and install method gets a smoke test only:** op-mcp
  installs, starts with the right uv and Python, lists each tool once, keeps
  the token out of the logs, and answers prompt 1 (one call, the text part).
  The short plan has none: its extension is the last release's, and the
  machine part starts op-mcp on the Mac.
- **More is repeated on another platform only** when the release changes
  something platform-specific (the extension's launcher, file paths, the
  encoding), or fixes a bug seen only there; and then only the checks that
  change touches. Part 4 of the guide names them.

The machine part still runs on macOS or Linux
([#634](https://github.com/LS-Instruments/op-mcp/issues/634)), and so does
the test OpenProject it starts for the person.

**Every candidate, Claude runs the command and posts the guide** (CLAUDE.md).
This holds for every contributor: anyone with a clone can run both.

## The test plan

Each candidate gets one tracking issue, made from the template
[`.github/ISSUE_TEMPLATE/release-candidate-test-plan.md`](../.github/ISSUE_TEMPLATE/release-candidate-test-plan.md).
It is the plan as a checklist, and the record: each result is a comment,
linked and ticked.

- `scripts/release_candidate.py prepare X.Y.ZrcN` opens it once the
  candidate is pushed, in the release's milestone and on the roadmap
  project at Todo, posts the guide on it, and names both in its closing
  summary. Run again for the same candidate, it reuses the issue and posts
  no second guide. When it can't open the issue or post the guide, it says
  what is left to do.
- The next candidate (`rcN+1`) gets its own issue, which links the previous
  one: it re-runs what the fix touches, plus section 1.
- By hand: *New issue* → *Release candidate test plan*, then replace
  `{{version}}` (`X.Y.ZrcN`), `{{final}}` (`X.Y.Z`), `{{previous}}` (the last
  release) and `{{previous_plan}}` (a link to the previous candidate's plan,
  or nothing); post the guide with `release_candidate.py guide X.Y.ZrcN
  --post` (`--issue N` names the plan when two issues have its title).
- Link the issue from the release pull request.

From the release itself come **"New in X.Y.Z"** (Scope: the release pull
request's features, and anything installed or run in a new way) and
**section 3**, one item per breaking change in the release pull request's
notes (a minor or patch release usually has none: strike the placeholder
through). A placeholder is never ticked.

## The machine part: `release_candidate.py test`

Once the candidate is published (its Release workflow run on the tag has
passed), from any clone:

```bash
uv run --no-project scripts/release_candidate.py test 2.1.0rc1 --post
```

It runs on macOS and Linux only (Windows is
[#634](https://github.com/LS-Instruments/op-mcp/issues/634)): it stops a step's
whole process group. It needs git, gh (logged in), uv, Docker with about 3 GB free for one
OpenProject container, and, for the evals, Claude Code logged in with a
claude.ai subscription. It only reads PyPI, GHCR and GitHub, and runs
local containers and tools; its one write is the report, posted as a
comment on the test plan with `--post` (`--issue N` names the plan when it
can't be found, and must carry the plan's title). Before the report is
posted, what an error from docker, git or gh may name of your network is
replaced:

- every IPv4 or IPv6 address that isn't public, but loopback and `0.0.0.0`
  or `::` (so private, link-local, unique-local and shared addresses), also
  percent-encoded (the whole encoded word is replaced); an IPv4 address
  also right after a letter or `_`, or with leading zeros;
- every host name with a label past its first that only a private network
  answers for: `corp`, `internal`, `intranet`, `intra`, `local`,
  `localdomain`, `lan`, `home` (`home.arpa`), `private`, `priv`. The whole
  name is replaced.

A report that still names a private address, read percent-decoded, isn't
posted. What it can't recognise stays: a host under your organisation's own
public domain (`registry.example-corp.ch`), a single-label host (`nexus`),
an IPv6 address right after a letter or `_`, and an IPv4 address written as
one number or in hex. Read the report before
posting it when that matters. Its heading says "all
passed" only for the whole test: with `--only` or `--skip` it names the
parts not run. It never tags, pushes, publishes or releases. The report
is also in `.release/2.1.0rc1/test/report.md`, with the logs beside it.

| Part | What it checks | About |
|---|---|---|
| `publication` | PyPI has one wheel, `op_mcp-X.Y.ZrcN-py3-none-any.whl`, and an sdist, and a final stays the default; GHCR has the tag, and `latest`, `X.Y` and `X` don't name it; the GitHub release is a published prerelease, not *Latest*, with its four assets; the `release` branch is at the newest final; the extension's manifest and pin and the skill zip name the candidate; the extension and the image are attested by the release workflow on the tag | 20 s |
| `tools` | The published wheel (the only one: a second, for a platform, would be what an installer there picks) has the tag's `openproject_mcp/`, file for file, nothing beside it but its own dist-info, and the tag's entry points, requirements and `requires-python` in its `METADATA`; then the tag's integration suite, from a temporary worktree, against the harness's OpenProject container (kept and shared: `OPENPROJECT_DOCKER=1 OPENPROJECT_DOCKER_KEEP=1`) | 15–25 min on a quiet machine, 5 more if the container must boot; about 50 min while other test suites run |
| `evals` | The agent evals with and without the skill ([agent-evals.md](agent-evals.md)), in the same worktree and container; `run_evals.py` refuses an API key, so they run on the subscription. Below the documented baseline by more than 0.10, or no better than the server alone, the check asks for a person's look (⚠️) | 20–30 min |
| `install` | `uvx` and `uv tool install` from PyPI (in directories of their own): `--version`, a stdio handshake and a `test_connection` against the container, `--help`'s options; HTTP without Docker (127.0.0.1 by default, a client key, no key 401, the refusals without `MCP_API_KEYS` and on `0.0.0.0` without `MCP_ALLOWED_HOSTS`); the GHCR image over HTTP (`healthy`, a client key, 401, an unlisted Host 421, a foreign Origin 403, `GET /mcp` 405, the two refusals); the plugin's pins at the tag | 1–3 min |
| `upgrade` | The same stdio command on the last release, then the candidate (each with `test_connection`); the same Docker settings on both images (`healthy`, `initialize` answering with its version) | 1 min |

`--only` and `--skip` take a comma-separated list of parts; `--image` names
another OpenProject image, with a tag or a digest and, if need be, a
registry with a port (`localhost:5000/openproject/openproject:17`). Without it, the harness's own
`OPENPROJECT_DOCKER_IMAGE`, when set, is the image, and it and
`OPENPROJECT_DOCKER_BOOT_TIMEOUT` reach the tag's suite and the evals too:
the container the command starts and the one they look for are the same.
Each check is ✅ passed, ❌ failed, ⚠️ to look at,
or ➖ skipped; the command exits 1 when one failed. Long steps print their
progress. One OpenProject container runs at a time (the harness's, never
stopped by the command: another session may share it); the command's own
containers (`op-mcp-rc-test-…`) are removed with their volumes as each step
ends, and swept by the run's own label at the end, so one a Ctrl-C cut short
is removed too (never another run's). When that sweep fails, the report
and the terminal say which containers may be left, with the command that
removes them.

A Ctrl-C, a SIGTERM or a hang-up stops it, once: it prints "interrupted:
cleaning up (further Ctrl-C is ignored)" and stops the running step; every
cleanup runs, the report is written, and it exits 130. Nothing is posted,
with one exception: a stop while `gh issue comment` runs may come after
GitHub has the comment, so the command says the report may have been posted:
check the test plan before posting again. Likewise, when `gh issue comment`
fails without a stop (a timeout, an error from GitHub), the report may or
may not be on the plan: check it before running again. The commands it runs for each
step have a process group of their own, so a terminal's Ctrl-C reaches the
command itself only, and further signals are ignored until it ends; under
`nohup`, a hang-up stays ignored. The servers the `install` and `upgrade`
parts start, and the harness's own docker commands, share its group: a
Ctrl-C stops them sooner, and their cleanups stop them in any case. How a
step is stopped:

- A live step (the tag's integration suite and the evals, which print
  their progress) gets one SIGINT for its process group and up to two
  minutes to clean up (pytest tears its scratch projects down; its output
  is still read meanwhile), then a SIGKILL for what is left of the group.
- A stop that comes while a step is starting waits until the step is
  running, then stops it the same way: no step is left behind.
- Any other command runs in a session of its own, without the terminal and
  with no input (a prompt, such as ssh's passphrase, fails at once), and
  gets its process group killed at once.
- A step out of time is stopped the same way and counts as failed (124),
  whatever its own exit status.

Two limits remain. A command started with SIGINT ignored already (from a
non-interactive shell's background job, say) passes that on to its steps,
so a timed-out step waits out the two minutes before its SIGKILL. And a
step's child that leaves the process group (`setsid`) and keeps the output
open can outlive the step's timeout and those two minutes.

The candidate's own code, as `uvx` and `uv tool install` fetch and run it,
gets only what uv needs from the environment: no `GH_TOKEN`, cloud keys or
Claude login. Two limits remain: the proxy variables (`HTTPS_PROXY` and the
like) are kept, so credentials in a proxy URL reach that code; and it runs
as you, with your `HOME`, so logins stored on disk (`~/.config/gh`, say)
are within its reach. Run the test as a user without such logins when that
matters.

What it doesn't automate: anything in Claude Desktop, Cowork or claude.ai,
which needs a person (signing in, install dialogs, restarts, reading
answers), and the Claude Code plugin's interactive install (the `install`
part checks its pins at the tag; the evals run the plugin's skill).

## Claude's behaviour: `behaviour_check.py`

The guide's prompts about Claude's behaviour (Part 3 and Part 5) also run
without a person (#634):

```bash
uv run --no-project scripts/behaviour_check.py X.Y.ZrcN
```

It sends them through `claude -p`, on your Claude subscription, to the
published op-mcp, against the test OpenProject of the client check
(`release_candidate.py test X.Y.ZrcN --only client-check` starts it). It asks
for nothing and changes only its own made-up entries. The skill is the one of
this checkout: run it at the candidate's tag. Each check runs three
times in two modes: `json`, what Claude Code gives its model, and `text`, what
Claude Desktop gives its model
([ADR 0006](adr/0006-text-and-structured-content-parity.md)).

| Check | What Claude has to do |
|---|---|
| `list` | list one page, know that it isn't all, and get the rest |
| `whole-list` | say that a list is complete, without a second call |
| `detail` | give one entry complete, word for word |
| `wrong-token` | quote the error, which names both places of the token |
| `write` | post an entry with accents and emoji, then delete only that one |
| `plan` | with the skill: propose two tasks and write nothing |
| `delete` | with the skill: wait for a yes, though the entry is named (#519) |
| `delete-waived` | with the skill: delete the named entry only, asking again or not |
| `time` | with the skill: wait for a yes to log another person's time (#519) |

What changed is read from OpenProject's API, never through op-mcp and never
from Claude's own report (#631). It exits 0 when every run passed, 1 when one
failed and 2 when it couldn't run (no Claude login, say); the conversations of failed runs are in
`.release/X.Y.ZrcN/behaviour/`. All of it takes a few minutes.

**It belongs on the Windows computer,** in PowerShell, not in WSL: op-mcp and
Claude Code are then the Windows programs. Only OpenProject runs in Docker;
`--folder` names the folder with its `client-check.json` and
`client-check-token` when that isn't this checkout's. `--help` lists the
other options.

It doesn't show how Claude Desktop itself behaves: the install, the
permission prompts and Cowork stay in the guide.

## The installed extension: `extension_check.ps1`

After a person installed the candidate's extension in Claude Desktop on
Windows and used it once, one script checks what the guide otherwise has them
look up (#634). Copy the test token to the clipboard, then, in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\extension_check.ps1 -Version X.Y.ZrcN -Python 3.14
```

It checks that one op-mcp extension is installed, in that version, on that
Python and with its `uv.lock`; that op-mcp's log has no error and no broken
characters since its last start; and that the token is in none of Claude
Desktop's logs. It only reads files, and never shows the token. The table it
prints holds no addresses and no log lines, so it can go into the results
comment as it is. It exits 1 when a check failed.

## The person's part: the guide

`prepare` renders the guide from the templates in
[`scripts/release_candidate_guide/`](../scripts/release_candidate_guide/),
with the version, the asset URLs and the last release filled in, and posts
it on the test plan. There are two:

- **The full guide** (Windows 11 and macOS; about 5 hours): on Windows, the
  extension's update over the last release and its checks, runs C (Chat) and
  D (Cowork) with every prompt, the checks of what changed, and the skill on
  claude.ai; then the smoke tests: without a uv of one's own, the manual
  configuration and Desktop from the Microsoft Store on Windows, and runs A,
  B, E and G on the Mac.
- **The short plan** (Windows 11; about an hour and a quarter): for a patch
  release whose
  Claude Desktop extension (`bundle/`) and skill are unchanged since the
  last release, but for their version lines. `prepare` picks it on its own
  and says why in the guide; the maintainers may still ask for the full
  one (`release_candidate.py guide X.Y.ZrcN --variant full --post`).

Before the person starts, Claude:

1. **Writes Part 4, the checks of what changed,** from the release notes,
   in `.release/X.Y.ZrcN/what-changed.md` (`prepare` leaves a stub there:
   delete its first line, `<!-- what-changed: not written -->`, too).
   It may use the values the guide uses (`{{project_id}}`, `{{wp_id}}`,
   `{{dana_id}}` and so on: the seeded data below). Same standard as the
   rest of the guide, below. Two lines of the file are declarations (#625),
   and the guide isn't rendered without them: its time, which goes in the
   part's heading, the overview and the guide's total; and, after its
   checks, their lines for the results template:

   ```markdown
   <!-- what-changed: time 40 min -->
   ### 4.1 Categories: list them
   …
   <!-- what-changed: results -->
   - 4.1 Categories listed: pass / fail
   ```

   When the release changes something platform-specific, or fixes a bug seen
   only on one platform, Part 4 also names the checks to repeat there (the
   rule at the top), and says on which computer. In the full guide the
   person does those of the Mac after step 7.6, when the candidate is
   installed there; in the short plan, Part 4 also says how to back up
   Desktop's configuration, install the candidate and put the old set-up
   back.

   The test OpenProject also holds OpenProject's demo projects, which its
   admin sees: a check that searches everywhere finds their work packages
   too. Name the two test projects in the prompt, or expect the demo ones
   (#632).
2. **Sets up the test OpenProject** when the person asks (the guide's step
   1.2): `release_candidate.py test X.Y.ZrcN --only client-check --address
   <address> --post`. It starts `op-mcp-client-check` at
   `http://<address>:8080` (an address of the Mac that the Windows computer
   reaches: on the same network, or over a VPN; step 1.1 checks it first),
   with made-up data: two **private**
   projects with their work package types and modules on, three users (Dana
   a member of the first, Eli of the second, Finn of neither), a work
   package with a linked file (of a made-up storage), three news entries and
   a meeting with an agenda. Its numbers go to
   `.release/X.Y.ZrcN/client-check.json`, the admin password to a private
   file beside it, and the guide is posted again with the numbers in place
   (a network address stays `<address>` on GitHub). Posting it again marks
   your earlier copies on the plan as replaced, with a link to the new one.
3. **Removes it** when the person says the prompts are done, before Desktop
   goes back to a real OpenProject: `test X.Y.ZrcN --only
   client-check-cleanup`. Test data is never cleaned up by the person, in a
   conversation that may by then reach a real OpenProject.

Before the person starts, Claude also **offers to guide them through the
test** (decided by the maintainers, #629), for every contributor. The
person may decline and follow the guide alone. When Claude guides:

- It gives one step, or a few short ones, at a time: what to do, and what
  the person should see.
- It does the steps on the person's Mac that it can, and says so: the
  logs, the versions, downloads, backups, the request log below and the
  clean-up.
- It checks what a step changed in OpenProject itself, **through
  OpenProject's API** (curl with the test instance's admin token, or the
  container's console), **never through op-mcp**, the code under test
  (decided by the maintainers, #631). The person opens OpenProject's web page
  only for what the API can't show: how a page looks, a wiki page's text, a
  field the API leaves out. Claude prepares the test data the same way,
  also what the API can't create (a category, a wiki page), in the
  container's console.
- Checks in Claude Desktop stay the person's: what Claude answered, the
  permission prompts, the tool list.
- On the Windows computer the person runs the guide's PowerShell commands
  and reports what they print, or runs Claude Code there too, which can run
  them.
- The person keeps their secrets. Claude never asks for the person's token,
  and steps that need it are run by the person. Claude never reads or
  edits Desktop's configuration (`claude_desktop_config.json`) or its
  backup, which hold the person's real tokens: it may copy them with `cp`,
  but the person edits them.
- It records each result as it comes, in `.release/X.Y.ZrcN/results.md`,
  and posts them on the test plan at the end, in the guide's results
  template (Part 9 of the full guide, the end of the short plan).
- A real failure becomes an issue at once, with only the made-up data
  (CLAUDE.md, "Public repository"). Errors in the guide itself are noted
  as they come and filed together at the end.

When it is unclear whether a step really called OpenProject (a step run in
the wrong conversation, say), Claude checks the test OpenProject's request
log, one line per API call (`method=… path=/api/v3/… status=…`):
`docker logs --since 10m op-mcp-client-check 2>&1 | grep "path=/api/v3"`.
It is also how Claude counts a step's calls: Desktop's op-mcp log may hold no
`tools/call` line (20.3155.2 on Windows writes none, #696), and Cowork's calls
leave none on Windows.

### The guide's standard

Every guide, and every Part 4, follows the standard of the 2.0.1rc1 guide
(#564, #566):

- A person follows it **without reading another document**: every click,
  every prompt to paste, what they should see, and what counts as a failure.
- **One action per numbered step**, each command or prompt in its own copy
  box under its step. **Never an instruction inside the expected text**: a
  conditional action ("if it doesn't load, …") is a numbered step too.
- Each step ends with a line for its result (`- [ ] Pass / Fail: ___`).
- What a step changed is checked in OpenProject, never from the tested
  Claude's report: through the API when Claude guides, in the web page when
  the person tests alone. The guide keeps the web-page steps for them.
- The tested conversations run with Claude's memory off and, before the
  skill's own part, without the skill, so that every answer comes from the
  tool (#632). The clean-up puts both back.
- Only made-up data: never a real address, token, project or person.

`tests/test_release_candidate_guide.py` checks what a machine can of this.

## With one Windows computer only

Without a Mac, the test OpenProject and the scripts run in **WSL 2** (Linux
inside Windows) with Docker, and Claude Desktop runs in Windows beside them
(#694). First done for 2.2.0rc1. Set it up once:

1. **WSL.** In PowerShell as administrator, then restart Windows, open
   *Ubuntu* and choose a Linux user name and password:

   ```powershell
   wsl --install -d Ubuntu
   ```

2. **Docker Desktop.** In PowerShell as administrator, with
   [Chocolatey](https://chocolatey.org/install), then sign out of Windows and
   in again:

   ```powershell
   wsl --update
   wsl --set-default Ubuntu
   choco install docker-desktop -y
   ```

   Docker Desktop needs a paid subscription in larger companies: check
   Docker's terms. The free alternative is Docker Engine inside Ubuntu
   ([Docker's instructions](https://docs.docker.com/engine/install/ubuntu/)):
   leave out the `choco` line and step 3's first sentence, and keep an Ubuntu
   window open during the whole test, because Windows stops Ubuntu, and
   OpenProject with it, soon after the last one is closed.
3. **Connect them.** Start Docker Desktop, accept its terms, and in *Settings
   → Resources → WSL integration* switch on Ubuntu, then *Apply & restart*. If `docker` says
   "permission denied" in Ubuntu, run this there, then
   `wsl --terminate Ubuntu` in PowerShell, and open Ubuntu again:

   ```bash
   sudo groupadd -f docker
   sudo usermod -aG docker $USER
   ```

4. **uv, in Ubuntu.** Run this, then close Ubuntu and open it again:

   ```bash
   sudo apt update && sudo apt install -y git curl
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

   This is not Windows' own uv: the guide says when Windows needs one.
5. **The clone, in Ubuntu,** in your Linux home and not under `/mnt/c`, where
   the files that hold the test's password and token wouldn't be private:

   ```bash
   git clone https://github.com/LS-Instruments/op-mcp.git ~/op-mcp
   ```

6. **Check, in Ubuntu:** `docker run --rm hello-world` works, `uv --version`
   prints a version, and `free -h` shows at least 3 GB available. In
   PowerShell, `wsl -l -v` shows Ubuntu with version 2.

For each candidate, in Ubuntu:

```bash
cd ~/op-mcp
git fetch --tags && git checkout vX.Y.ZrcN
uv run --no-project scripts/release_candidate.py test X.Y.ZrcN --only client-check
```

OpenProject is then at `http://127.0.0.1:8080`, in Windows too. After a
restart of Windows or Docker, `docker start op-mcp-client-check` in Ubuntu
brings it back.

The guide with your numbers is `.release/X.Y.ZrcN/guide.md` in that clone:
the start of its Part 1 says which steps to skip. Its Part 4, the checks of
what changed, isn't written there: do that part from the guide on the test
plan, with your own numbers from step 1.6. So leave out `--post`: it needs
`gh`, logged in, and is refused when it would replace a guide that has its
Part 4 by one that hasn't.

## Sign-off

- Every box is ticked, or struck through with its reason.
- Every failure has its own issue. It blocks the release if it is a
  regression from the last release, leaks a secret or data, or breaks an
  install path; anything else goes to a later milestone.
- A blocker means a fix on `main` and a new candidate, with its own issue.
- With no open blocker, a maintainer merges the release pull request
  ([CONTRIBUTING.md, "Releasing"](../CONTRIBUTING.md#releasing), step 5).

## What isn't covered here

The four supported OpenProject majors are the integration matrix's job, not
the candidate's test. Driving Claude Desktop by computer use is a later
spike (#566). The scripts behind the client check also need to run on
Windows (#634).
