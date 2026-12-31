# Contributing

Thanks for helping. This guide covers how changes get made here: the workflow,
the local checks, the tests, and the compatibility rules for OpenProject API
work. For why the project is built the way it is (architecture, principles,
engineering practices, quality bar), see [ENGINEERING.md](ENGINEERING.md). For
what the server does and how to run it, see the [README](README.md); for where
the project is going, see the [release milestones](https://github.com/LS-Instruments/op-mcp/milestones) and the
[op-mcp roadmap](https://github.com/orgs/LS-Instruments/projects/1) project.

This repository is maintained independently of the project it was forked from
(see [NOTICE](NOTICE)); changes are made here, not sent upstream. Contributions
are accepted under the [MIT License](LICENSE). AI coding agents also follow
[CLAUDE.md](CLAUDE.md), which adds rules specific to them.
[docs/how-it-is-built.md](docs/how-it-is-built.md) shows the whole path, from
an issue to a release, and where a maintainer has to act.

## Before you start

- **Start from an issue.** Every change has an issue. Look for an existing
  one first; if you're fixing something new, open one that says what's wrong
  and how to see it.
- **The plan is on GitHub.** There's no plan document: the issues, the
  [milestones](https://github.com/LS-Instruments/op-mcp/milestones) and the
  [op-mcp roadmap](https://github.com/orgs/LS-Instruments/projects/1) project are the plan.
  - **Milestones are releases,** except one. Each release milestone's
    description states the release's theme. An issue is in exactly one
    milestone, or in none.
  - **The exception is *Documentation (continuous)*:** docs and site work
    that ships on merge. The site deploys and the README on GitHub updates
    when a change merges. What the change puts in the package (the README
    page on PyPI, the skill's text) goes out with the next release, whichever
    it is. Docs that describe a release's changes, and changes to the skill's
    method, stay in that release's milestone.
  - **No milestone means backlog:** not planned yet. Label it `backlog`, and
    remove the label when the issue gets a milestone.
  - **Pick the release by [semantic versioning](docs/versioning.md):**
    - fixes go to the next release: a patch milestone if one is open,
      otherwise the next minor one;
    - new tools and parameters go to the next minor one;
    - breaking changes (rare) go to a major one.
  - **Issues for later releases are refined** (scope, details) when their
    release comes up. When a release's scope changes, update its milestone's
    description.
- **Some changes need a decision record first.** A change such as adopting,
  keeping or replacing a framework or major dependency, setting a version
  cap, or changing the architecture, a support policy or the semver contract
  starts with an ADR. The full list is in
  [Architecture decisions](#architecture-decisions).
- **Label it.**
  - `area:*` says which part it touches: `architecture`, `testing`, `api`,
    `distribution`, `docs` or `compat`.
  - `theme:*` groups work that spans releases: `api-expansion`, `skill` or
    `docs-site`.
  - `P0`–`P2` is the priority, P0 first.
- **Keep its status current.** Every issue is on the
  [op-mcp roadmap](https://github.com/orgs/LS-Instruments/projects/1)
  project:
  - its Status is **Todo** when filed;
  - it becomes **In Progress** when someone starts on it;
  - it goes back to **Todo** if the work is parked;
  - closing the issue sets **Done**.

  Set it yourself when you start or stop; without access to the project, say
  so in the issue and a maintainer will.
- **Set up once** (needs [uv](https://docs.astral.sh/uv/)):

  ```bash
  uv sync --extra dev          # Python dependencies plus pytest, ruff, mypy, pre-commit
  uv run pre-commit install    # optional: ruff check --fix and ruff format on every commit
  ```

  On Windows, a clone from before 2.3.0 may still hold files with Windows line
  endings, which the release scripts refuse. Make a new clone, or, with nothing
  uncommitted, run `git rm -rq --cached .` and then `git reset --hard`.

  The unit tests need no OpenProject and no `.env`. Copy `env_example.txt` to
  `.env` only to run the server or the live tests against a real instance.

## Working through a release milestone

*For the team that develops op-mcp.* Planning and running a milestone is
the team's job. **Contributing from outside the team?** None of this is
needed: open an issue or a pull request on your own initiative, as
[Before you start](#before-you-start) and [Workflow](#workflow) say, and the
team fits it into a milestone.

The team works through every release milestone in the same six steps, in
this order (#579, decided by the maintainers on 2026-12-12; 2.1.0 was the
first). Steps 1–3 happen before any of its work is built. A patch milestone
takes the same steps; its step 3 covers only the endpoints its fixes use
that haven't been checked yet.

1. **Groom it.** Re-check every open issue in the milestone against the
   current code and against what merged since it was filed. Each issue then
   either:
   - is still right: say so in a dated comment;
   - needed changes: update its body (the *Done when* list, the decisions,
     the endpoints it uses) and say what changed in a dated comment;
   - doesn't fit the release's theme, its semver level or its size: move it
     to another milestone, or to the backlog (no milestone, label
     `backlog`), with a comment saying why;
   - is done, a duplicate or no longer wanted: close it, saying which.

   Fold in what real use turned up, for example the gaps found in a user's
   session. File new issues for what isn't tracked yet, with no private
   details (see [Secrets](#secrets) and CLAUDE.md's
   [Public repository](CLAUDE.md#public-repository) rule). Label
   `needs-adr` what needs a decision record, and update the milestone's
   description.
2. **Close every decision first.** Collect the open questions of the whole
   milestone and ask the maintainers in one batch: each question in plain
   words, with a small example, the options and what each one means, and a
   recommendation. Record each answer on its issue, with the date. An issue
   whose decision or decision record is still open doesn't start.
3. **Check against a live OpenProject.** One `P0` issue checks the endpoints
   the milestone builds on, on every supported major
   ([compatibility.md](docs/compatibility.md)), with an admin key and a
   non-admin one. Locally, run one OpenProject container at a time; the
   other majors can run on CI. Its results go:
   - on each issue they concern, as a comment;
   - into recorded fixtures: extend `tests/contract/record_fixtures.py` and
     record every major as "Recorded responses" under [Tests](#tests) says.

   A result that contradicts an issue's design is settled on that issue
   first, as a decision if it needs one.
4. **Plan the order.** Group the issues into tracks that don't change the
   same code, and put in each track the small fixes that touch the same
   files. Put first what the release candidate needs. Write the order in the
   milestone's description.
5. **Build it.** One issue, one pull request, following
   [Workflow](#workflow):
   - a feature isn't done until users are told of it: its pull request also
     updates the README ("What Claude can do", or the comparison) and the
     site (#699; "The landing page" under
     [Checks to run locally](#checks-to-run-locally) says how);
   - keep each issue's status current, and report progress as
     [Reporting progress](#reporting-progress) says;
   - review as [CLAUDE.md](CLAUDE.md) ("Reviewing") says;
   - merge once it is reviewed and the checks are green.
6. **Release it.** Follow [Releasing](#releasing):
   - before the release candidate, compare the milestone's features with what
     the README and `landing/index.html` say, marked text included, reading
     both as a Claude Desktop user would (#699). The check in
     `tests/test_user_texts.py` sees new tools, not a new use of an old one;
   - the release candidate, tested with
     [the test plan](docs/release-candidate-testing.md);
   - the release;
   - the checks after it ([Releasing](#releasing), step 9): PyPI, the
     container image and the GitHub release are there; the site shows the
     new version; no draft release is left; every issue of the milestone is
     closed and shows Done; the milestone is closed.

## Reporting progress

*For every contributor,* inside the team or not (#593, decided by the
maintainers on 2026-12-13). When others wait on your work, report it the same
way wherever you write: in issue and pull request comments, in any other
message to the people waiting, and in the reports of AI agents that work for
you. Keep it short and plain,
and cover:

- **what is done,** with what you checked (for example "the tag exists, the
  prerelease is created", "CI passed on every supported OpenProject");
- **what is still running,** and how that shows (for example "PyPI still
  shows the previous version");
- **a rough time to finish,** from timings seen before (a CI run, a review
  round, a release). In a long piece of work, give it for each item and for
  the whole goal. Work the times out again each time from what is left, not
  by counting down an earlier estimate (decided by the maintainers on
  2026-12-12);
- **what happens next,** and what the reader can do then.

For work with several items, such as a milestone or a batch of pull
requests, add a short block with one line per item: a text progress bar, the
percentage, and what is left with its time. End with a line for the whole
goal:

```text
#568 move hides fields     ███████░░░  70%  review fixes (~30 min), CI, merge
#569 closed + parent ID    █████░░░░░  50%  review (~15 min), then CI
2.1.0 overall              ████░░░░░░  40%  15 of 37 closed; ~9 h of work left
```

A bar shows how far along an item is, not when it finishes: the times say
that. When nothing moved, say "no change" and still give the times.

## Workflow

1. **One change per pull request.** A bug fix, a refactoring, or one new API
   resource (API expansion adds one OpenProject resource per PR). Unrelated fixes you find
   on the way get their own issue and PR.
2. **Branch** from `main`, named `<type>/<issue>-<short-description>`, e.g.
   `fix/88-version-due-date` or `docs/67-contributing`.
3. **Commit** with [Conventional Commits](https://www.conventionalcommits.org/):
   `<type>(<optional scope>): <summary>`, for example
   `fix(versions): send create_version's due_date as endDate`. Types used here:
   `feat`, `fix`, `security`, `perf`, `revert`, `build`, `docs`, `test`,
   `refactor`, `chore`, `ci`, `style`. The type decides the next version (see
   "Releasing").
   CI checks each commit a pull request adds, merge commits aside
   (`scripts/commit_messages.py`, #551): a type from this list, which is
   `release-please-config.json`'s; a blank line between the subject and the
   body; a breaking mark release-please reads,
   `!` right before the colon or a `BREAKING CHANGE: <what breaks>` footer;
   no `Closes #N` or other closing keyword, which goes in the pull request's
   description; and `revert:` rather than git's `Revert "..."`.
   The summary says what changes; the body says why, and what someone reading
   the history needs to know. Before each commit, run ruff, mypy and the
   tests the change touches; before each push, every check in "Checks to run
   locally" (#447).
4. **Open the pull request** against `main` of
   `LS-Instruments/op-mcp` (from a fork if you can't push
   branches here). Use the main commit's subject as the title, and put
   `Closes #<issue>` in the description, with what changed, why, and how you
   checked it.
5. **Keep it up to date** by merging `main` into your branch. Don't rebase or
   force-push a branch others have pulled.
6. **CI must pass**: lint, format, types, unit tests (on Linux in both
   protocol eras, on Windows in one), the Docker image checks, and, when the PR touches `openproject_mcp/` or the dependencies, the
   integration tests against every supported OpenProject version. When it
   changes the dependencies or the supported Python, the clean-install test
   on Windows, macOS and Linux runs too; when it changes the dependencies, the
   Dockerfile or the workflows, the audit does (see "Dependency updates and
   audits"). The ruleset on `main` requires these checks (see "Repository
   settings"), so a pull request merges only when they pass. It doesn't
   require the Windows tests (*Windows tests* workflow, #507): whoever merges
   checks that they passed too. A test of something only macOS and Linux have
   skips itself on Windows with `posix_only` (`tests/system_env.py`).
7. **Pull requests are merged with a merge commit**, not squashed or rebased,
   so each commit and its message stay in the history (and
   `.git-blame-ignore-revs` keeps pointing at the right commits). The merge
   commit's message should be just "Merge pull request #N from ..." with no
   body, because release-please reads a pull request title in the merge commit
   as a second commit and lists the change twice in the changelog. GitHub has
   no setting for that (its *Default message* puts the title in the body), so
   empty the body when merging: `gh pr merge N --merge --body ""`, or on the
   website clear the description box under the commit title before confirming.
   The ruleset on `main` allows only merge commits.

## Checks to run locally

The same as CI. Run them all once before each push (#447), so what you push
has passed every check; for a change to docs and the site only,
`--docs-only` replaces the three `pytest` runs (below). Before each commit, a
subset is enough: `ruff format`, `ruff check`, `mypy` and the tests the
change touches (`uv run pytest tests/test_<area>.py ...`, or
`--testmon`, below), or `--docs-only`.

```bash
uv run ruff format .                 # format; CI fails on unformatted code
uv run ruff check .                  # lint (rules in pyproject.toml)
uv run mypy                          # strict type check of openproject_mcp/
uv run pytest -n auto --cov=openproject_mcp      # unit tests; fails below the coverage floor
uv run pytest -n auto --mcp-era legacy           # again, in the legacy MCP protocol era
uv run pytest tests/test_parity.py               # the parity check alone, held to its time budget
uv run python scripts/schema_compat.py           # output and input schemas against the last release
uv run python scripts/plugin_constraints.py --check  # the plugin's pins against their release's uv.lock
uv run python scripts/commit_messages.py           # the branch's commit messages (Workflow, 3)
```

- **A change to docs and the site only** (`docs/`, `landing/`, Markdown
  files): run `uv run pytest --docs-only` instead of the `pytest` runs above,
  and leave the full suite to CI. It runs the tests that read those files
  (`tests/docs_only.py` finds them), in a few minutes instead of about
  twenty. CI's *Unit tests (current era)* job does the same on a pull
  request that changes nothing else (#542), and runs everything otherwise.
- **`-n auto`** runs the unit tests on every core (pytest-xdist, #584), as
  CI does: a few minutes for each era instead of about ten. Each worker is a
  process of its own, and a worker runs whichever tests it is given, in any
  order, so a test must not depend on another test's state or files: write
  to its `tmp_path`, take a free port, and leave a module's globals as it
  found them (the `monkeypatch` fixture restores them). Leave `-n` out to
  debug a test (`pdb`, `print`), and for the integration tests: each worker
  would start an OpenProject container of its own. The parity check's time
  budget (`tests/test_parity.py`) holds only when the check runs alone, so
  under `-n` it isn't checked; CI runs that test alone first, then the rest
  with `-n auto`.
- **`--testmon`**, before a commit: only the tests that run code the change
  touched (pytest-testmon, #584). The first run records which code each test
  runs, in `.testmondata` (ignored by git), and runs everything; later runs
  run only the tests whose code changed since:

  ```bash
  uv run pytest --testmon -n auto
  ```

  It follows the Python code a test runs in the test's own process, nothing
  else. It misses a change to a file the tests read (docs, the snapshot,
  the recorded responses, a workflow) and code that runs in another process
  (op-mcp over stdio or HTTP in `tests/test_wire_errors.py`, the scripts the
  tests start): for those, name the tests (`--docs-only` for docs). It
  measures coverage itself, so leave `--cov` out of the same run. It
  doesn't replace the full runs before a push.
- Integration tests are skipped unless you ask for them (see below), so the
  plain `pytest` run needs no network and no OpenProject.
- A unit test that runs longer than 120 s writes its name to stderr, a
  second later the stack of every thread, and goes on (`tests/hang_guard.py`;
  a test that holds the GIL in C code gets its name only once it lets go);
  integration tests, whose fixtures may boot OpenProject, are left alone.
- The tests that go through the MCP protocol (the `tool_text`, `op_tool`,
  `call_tool` and `mcp_session` fixtures, below) run in one protocol era per run:
  `--mcp-era auto` (the default; also `OP_MCP_TEST_ERA`) negotiates the
  current one, 2026-07-28, and `--mcp-era legacy` the 2025-11-25 initialize
  handshake. CI runs the suite in both, as two parallel jobs, *Unit tests
  (current era)* with coverage and *Unit tests (legacy era)*, each on all
  of its runner's cores, and *Unit tests*, the required check, reports both
  (#543). On a pull request that changes only docs and the site, only the
  docs tests run, in the current era.
- fastmcp's deprecated camelCase aliases (`tool.inputSchema`) are off in the
  tests, and a `FastMCPDeprecationWarning` fails the test that triggers it:
  use the snake_case names (`tool.input_schema`).
- Everything runs on the one supported Python, the version in
  `.python-version` (see "Supported Python" below). uv reads that file, so
  `uv sync` and `uv run` use it, and download it if needed.
- `docs/tools.md` and `docs/compatibility.md` are generated from the code;
  never edit them by hand. If you add, rename or change a tool, its
  parameters, its docstring or the API calls behind it, regenerate both, or
  the tests that compare them (`tests/test_tool_docs.py`,
  `tests/test_compat_docs.py`) fail:

  ```bash
  uv run python -m openproject_mcp.utils.tool_docs     # docs/tools.md
  uv run python -m openproject_mcp.utils.compat_docs   # docs/compatibility.md
  ```

- To see what a tool change costs in context, run the size report: the
  characters of each tool's `tools/list` entry, its description and schemas,
  and of the server instructions (characters are a proxy for tokens). CI's
  *Unit tests (current era)* job adds it to the run's summary. It sets no
  budget yet: the budgets come with #292.

  ```bash
  uv run python -m openproject_mcp.utils.tool_sizes    # Markdown; --json, --era legacy
  ```

- The coverage floor (`fail_under` in `pyproject.toml`) only goes up: when your
  tests raise coverage, you may raise the floor with them. To see what one
  module's tests leave uncovered, measure only that module and skip the floor
  (it applies to the full run):

  ```bash
  uv run pytest -q -m "not integration" tests/test_cov_versions.py \
    --cov=openproject_mcp.tools.versions --cov=openproject_mcp.api.versions \
    --cov-report=term-missing --cov-fail-under=0
  ```

- **The schema check** (`scripts/schema_compat.py`, #321, #458) compares
  each tool's output schema and input schema in the `tools/list` snapshot
  (`tests/snapshots/tools_list.json`) with the ones in the last release (the
  highest `vX.Y.Z` tag reachable from `HEAD`). Output schemas follow the
  structural rule of [ADR 0002, D2](docs/adr/0002-output-contract.md): a
  change is not breaking when every result valid under the new schema is
  also valid under the release's. Input schemas follow the same rule the
  other way round: a change is not breaking when every call valid under the
  release's schema is also valid under the new one. So a parameter, or a
  field of one, removed or renamed, newly required, a type narrowed, an
  enum value removed, a bound, length, format or pattern added or
  tightened, the arguments closed to other parameters, or a default changed
  or removed is breaking; a new optional parameter and every widening are
  not. It lists every change as
  breaking, additive or not breaking, and reports what it can't prove
  compatible as breaking, with the reason. Changes of meaning or unit,
  notice codes (values of a string field) and what a parameter's value does
  are left to review. In CI it runs on pull requests, in "Lint and type
  check", and fails a breaking change, output or input, that no commit of
  the pull request marks: `feat!:` or `feat(<area>)!:`, or a
  `BREAKING CHANGE:` footer (see "Releasing"). An intended input break
  passes the same way, through the mark; there is no list of them. A
  breaking change already on `main` was marked when it landed, so later pull
  requests don't repeat the mark; breaking the same field or parameter again
  needs a mark of its own. Tools tagged `experimental` in the release are
  outside the contract: their changes are listed, never breaking. A schema
  correction of an output schema under
  [ADR 0003](docs/adr/0003-output-schema-corrections.md) passes without a mark
  only through a reviewed entry in `.github/schema-corrections.toml` (its
  header gives the format); input schemas need none, as a widening passes.
  The entry lists the widenings of that one field it was reviewed for, as
  the check reports them, and passes those and nothing else: any other
  change to the field, a later widening included, still needs a mark. Once
  the check no longer reports a listed change against the last release (the
  release contains the correction), the entry is stale and fails the check,
  even with `--allow-breaking`, until it is removed. Locally it needs the
  tags (`git fetch --tags`) and takes the merge base with the
  `LS-Instruments/op-mcp` remote's `main` (otherwise `origin/main`; choose
  with `--base REF`) as the start of the branch's commits. `--against REF`
  compares with another release, and `--allow-breaking` reports breaking
  changes without failing on them. No release up to 1.1.0 has the snapshot,
  so until 2.0.0 every published schema is additive.
- **The plugin's pins** (`scripts/plugin_constraints.py`, #284):
  `plugins/op-mcp/constraints.txt` pins op-mcp and its runtime dependencies,
  at the versions in the `uv.lock` of the version it pins, so that a plugin
  install gets the same versions as the Docker image (ADR 0001, decision 7).
  `--check` compares it with that lock: the tag's (`git show vX.Y.Z:uv.lock`)
  when the version in `pyproject.toml` is released, which is the case on
  `main` between releases, so the file keeps the released set while
  `uv.lock` moves on; the working tree's on the release pull request and on
  a release candidate's version commit (see "Releasing"). Without `--check` it writes the file; anywhere but on a
  release pull request that writes the released pins back. CI runs it in
  "Lint and type check", on every pull request and push. Locally it needs
  the tags (`git fetch --tags`): a released version whose tag is missing
  reads as unreleased, and the check then compares with the working
  `uv.lock`.
- **The landing page** (#346), <https://ls-instruments.github.io/op-mcp/>, is
  built from `landing/` by `scripts/build_site.py`, which fills in the facts
  that change per release (the version, the tools and their areas, the
  supported OpenProject majors, the Python version, the error categories)
  from their sources in the repository. Don't write those numbers into
  `landing/` by hand. `tests/test_build_site.py` builds it and checks the
  facts, the head tags and JSON-LD, the links and the `--python` pins. The
  deployed page takes its facts from the latest published release, and shows
  only what that release does. Put text about a feature that isn't released
  yet between `{{#with <tool>}}` and `{{/with}}`, in the feature's own pull
  request: the page leaves it out until a release has the tool (#699). For a
  feature that is no new tool, name its release instead: `{{#with X.Y.Z}}`.
  No check finds a forgotten mark, so look for one when reviewing. Once the
  feature is released, the marks can go. `tests/test_user_texts.py` fails for a tool that
  the README or the page doesn't tell users about, unless it is listed there
  with a reason. To look at it, or to redraw the social
  preview after changing `landing/og-image.svg` (needs Chrome or Chromium;
  commit both files):

  ```bash
  uv run python scripts/build_site.py                      # into build/landing
  uv run python scripts/build_site.py --facts-from vX.Y.Z  # as deployed: the latest release
  uv run python -m http.server -d build/landing            # http://localhost:8000/
  uv run python scripts/render_og_image.py                 # landing/og-image.png
  ```

  The *Pages* workflow (`.github/workflows/pages.yml`) deploys it on a push
  to `main` that changes it, by hand, when the Release workflow has made a
  final release public (its *Deploy the site* job starts it, #590), and
  nightly when the live site differs from a build of the latest release,
  which catches a deploy that failed or never started. A release candidate
  is a prerelease, never the latest release, so it leaves the page as it
  is. After a release, check the page shows it ("Releasing", step 9). A
  build without `--facts-from` pairs the last release's version with the
  working tree's other facts, which no
  release has between releases: it checks the template, it isn't deployed.
  On pull requests that change it, its *Lighthouse* job runs Lighthouse,
  pinned in `ci/lighthouse/`, and fails below the thresholds in
  `scripts/lighthouse_check.py` (SEO 100, accessibility and best practices
  95, performance 90); the reports are the run's `lighthouse` artifact. It is
  informational, not a required check.
- Report a check as passing only if you ran it.

## Code layout

| Where | What |
|---|---|
| `openproject_mcp/tools/` | The MCP tools, one module per area. A tool validates its input, calls the services, the client and the mappers, and returns a result model; the registration helper renders it. A tool that fails raises; the registration helper turns the exception into a categorised `ToolError` (see "Registering a tool" and [Compatibility rules](#compatibility-rules-for-api-work)). It never returns an error as text. |
| `openproject_mcp/results/` | The result models, the output contract ([ADR 0002](docs/adr/0002-output-contract.md)): models only, importing nothing else from op-mcp, so a diff here changes an output schema, unless it touches only hidden fields. `ResultModel` is the base; `Ref`, `Page` and `Notice` are shared by every tool. A hidden field (`Field(exclude=True)`) is out of the schema and `structuredContent`, and only the renderer reads it: [ADR 0004](docs/adr/0004-render-only-hidden-fields.md) allows presentation flags, values OpenProject sent in the form the text prints them, and values the call gave that the text echoes, when the payload carries the same fact (G1-G6 there). Hidden values other than flags were added only by #277's area migrations, and may now only go (ADR 0004, D3 (c); `FROZEN` in `tests/test_results.py`). |
| `openproject_mcp/mapping/` | Pure functions from the gateways' typed responses (`api/types.py`) to result models; they import only `results`, `api.types` and `compat`. |
| `openproject_mcp/presentation/` | The Markdown text: one renderer per result model, registered with `@render.register`, and the shared pieces (the paging footer, the notices, `yes_no`). Imports only `results`. |
| `openproject_mcp/services/` | OpenProject query logic (filter JSON) as pure functions. Tools don't build filters themselves. |
| `openproject_mcp/api/` | The HTTP client: `transport.py` and one gateway per area. Typed errors in `errors.py`, typed responses in `types.py`. |
| `openproject_mcp/client_factory.py` | Where the tools' clients come from: `Credentials` (the OpenProject URL, key and proxy; the key and the URLs' userinfo are never shown or logged) and `ClientFactory`, one client per credentials, each with its own HTTP session and compat cache. The server's lifespan yields the factory; `deps.request_credentials` decides whose credentials a call uses (today always the server's own). |
| `openproject_mcp/registry.py` | `Area.tool`, the one way to register a tool (below). |
| `openproject_mcp/tool_errors.py` | How tools fail: the categories and the `ToolError` whose first line starts with one. The registration helper reports what a tool raises with it; a tool builds one itself only where no exception says what went wrong (`failure(...)`, `after_write(...)`, `tool_error(...)`; see "Registering a tool"). Only the caller's mistakes are "Invalid input"; any other exception, a plain `ValueError` included, is "Internal error". |
| `openproject_mcp/arguments.py` | `InvalidArgument`, raised for a value the caller got wrong by whatever checks it, the tool itself or the code below it (services, paging, local files): the tool reports it as "Invalid input", after what it was doing. |
| `openproject_mcp/params.py` | Shared parameter types (`IdList`, `NameList` for sets of IDs or names) and the tool annotations `READ_ONLY`, `ADDITIVE`, `DESTRUCTIVE`. |
| `openproject_mcp/compat.py` | Everything that differs between OpenProject versions. |
| `openproject_mcp/utils/` | Durations, paging, the generators of the two references below, and the size report. |
| `docs/tools.md` | The tool reference, generated from the registered tools. Don't edit by hand. |
| `docs/compatibility.md` | The OpenProject version table, generated from the code and the recorded API specs. Don't edit by hand. |
| `landing/` | The landing page's template and assets; `scripts/build_site.py` builds the page (see "Checks to run locally"). |

Tools take flat parameters (`Annotated[..., Field(description=...)]`).

**Registering a tool.** Each tools module defines one area,
`AREA = Area("<module>", "<section title in docs/tools.md>")`
(`openproject_mcp/registry.py`), and registers its tools with
`@AREA.tool(annotations=...)`. `annotations` is required: `READ_ONLY`,
`ADDITIVE`, `DESTRUCTIVE` from `params.py`, or `None`. The helper publishes
the whole docstring as the description, the title (the name in title case),
and the `experimental` tag with `experimental=True`; an experimental tool's
description starts with "Experimental" (`tests/test_tool_contract.py` checks
both). It returns a wrapper that turns whatever the body raises, rendering
included, into a categorised error, "Failed to <tool name in words>: ..."
(`failing=` names it otherwise, e.g.
`failing="get work package #{work_package_id}"`), so a tool doesn't wrap its
body in `try` to re-raise. Every argument error a tool raises reads one way
(#440): a value the tool checks itself raises `InvalidArgument`
(`openproject_mcp/arguments.py`; `nothing_to_update(...)` for an update
without a field to change), as the code below it does (services, paging,
`check_paging`), and the wrapper words it "Invalid input: Failed to <what
the tool does>: <why>". The why says what is wrong and how to fix the call.
Only the arguments the input schema rejects read otherwise, before the tool
runs: "Invalid input: <parameter>: <why>". "Not found" and "Access denied"
come from exceptions too, so they read "Failed to ...: <why>" the same way:
OpenProject's, and for a local file path `local_files.MissingPath` and
`RefusedPath` (#460). An error a tool builds with
`tool_errors` passes unchanged, without that lead; it builds one only where
no exception says what went wrong, never for an argument error, a "Not
found" or an "Access denied":
`failure(category, ...)` for a failure without an exception (a delete
OpenProject didn't confirm), `after_write(exc, done, check)` when reading
the answer fails after OpenProject applied a write (`tools/news.py`),
`require_created(...)` and `require_updated(...)` when a create's or an
update's success answer holds no item (#424, #431), `tool_error(exc, ...)`
to give a caught error a better explanation, keeping the "Failed to ...:"
lead (`tools/relations.py`; `tests/test_argument_errors.py` checks it). The
one exception is create_project's parent lookup, which wraps only Not found
and Access denied and names the parent instead: "Parent project #N not
found or inaccessible: ..." (#409). A tool catches an
exception otherwise only to carry on without what failed: a best-effort extra
(`tools/connection.py`), or a retry (`tools/work_packages.py`).

**What a tool returns** ([ADR 0002](docs/adr/0002-output-contract.md)). The
function returns a result model from `openproject_mcp/results/`, built by a
mapper. The tool publishes the output schema fastmcp infers from the return
annotation, and the helper's wrapper renders the model
(`openproject_mcp/presentation/`) and returns the Markdown as the text and
the model's JSON dump as `structuredContent`. The helper refuses, at import,
a return annotation that is neither a result model with a renderer nor `str`.
Result models follow the conventions table of ADR 0002 (part 5): snake_case
names, `null` for absence and `[]` for an empty list, every field described,
no aliases. `tests/test_tool_contract.py` checks each published schema, and
`tests/test_results.py` the models; every model has a sample in
`tests/result_samples.py`, validated against its tool's schema. Every tool
returns a result model since #277: `PENDING` in
`tests/test_tool_contract.py`, the tools returning `str`, which publish no
output schema, stays empty. A new area
module goes into `AREAS` in `openproject_mcp/tools/__init__.py`, which is
the order clients list the tools in, and into `DOCS_ORDER` in
`openproject_mcp/utils/tool_docs.py`, the order of the sections in
`docs/tools.md`. `create_server()` (`openproject_mcp/server.py`) builds a
server with every area; `tests/test_registration.py` fails on a tool
registered any other way, and `tests/snapshots/tools_list.json` pins what
clients see in `tools/list` (`UPDATE_SNAPSHOTS=1` rewrites it when a change
is meant).

**The text and the JSON carry the same facts**
([ADR 0006](docs/adr/0006-text-and-structured-content-parity.md)): Claude
Code gives its model only the JSON, Claude Desktop only the text. Every fact
the JSON publishes is readable in the text, a reference's ID included, and
the text holds none the JSON lacks. What may stay in one form is an
exemption of one of four kinds (ADR 0004's forms; a value a list abridges,
saying so, and its detail tool gives whole; a notice's code and field; the
workspace kind), each with its reason. A value the call gave is printed from
the published field, not echoed. Tool and parameter descriptions, the server
instructions and the skill point at neither form alone: no JSON field path
(`page.next_offset`), no "footer". `tests/test_parity.py` checks it:

- every tool with an output schema has a case in `tests/result_cases.py`,
  the adapter that runs it on the recorded responses: which fixture each
  client method returns (`fixed=` for a method whose answer isn't a
  recorded body), and the call's arguments, every parameter that shapes the
  call or the result, since only the arguments a case gives are changed.
  One case per value of an argument that changes what the text shows, told
  apart by `label=`; `values=` gives a leaf with a fixed set of values (an
  enum, a URN) its other valid values (an argument typed as a `Literal` or
  an enum gets them from its signature);
- the check changes each leaf of those responses, then each argument alone,
  runs the tool again and fails when only one form changes, or when a change
  valid for the leaf's type makes the tool raise. A pull request's run
  changes one leaf per path pattern; the nightly *Parity* workflow
  (`.github/workflows/parity.yml`) changes every leaf
  (`uv run pytest tests/test_parity.py --parity-leaves every`);
- it also checks the samples (`tests/result_samples.py`, whose values must be
  distinctive, IDs such as 7301, to be found by value), that every list
  renderer prints the notices, the truncation warning and the pagination
  footer, which must say when a first page holds the whole list
  (`pagination_footer`, #368), with the singular noun
  for a total of 1 (`singular=...`, #418), and give an empty page past the
  end its total, that "..." follows only a shortened value, and the
  descriptions. In a list, whitespace is layout: a list's text and values
  are compared with their whitespace collapsed, so a list may print a
  value's lines joined with spaces; a detail or a confirmation must print
  the value exactly (maintainers' decision of 2026-12-06 on #419). A list
  joins the lines of every value OpenProject lets hold a line break, such
  as a name, title, subject, description, comment or change text
  (`one_line`, #423), except a work package's comment, which
  `list_work_package_activities` prints line by line, each after a mark
  (`marked_lines`, #59), and the check reads back. A list value may be JSON-quoted: a list prints a
  name, subject or title next to an ID or other fields through
  `list_value`, which quotes one that holds `**`, a backtick or `(ID:`, so
  it can't read as another entry, and the check reads a quoted value back
  (maintainers' decision D6 on #463, with #419 as the precedent). It also
  sets each published boolean of the samples to its other values, null
  included where the field may be null: the text must change with it, so
  a fact the tool works out, such as test_connection's `supported`, is
  stated in the text, not only implied by another line (#277, decision 3);
- what it finds must be listed in `tests/parity_lists.py`: `EXEMPT` (kind
  and reason, for review to approve), `GAPS` (what is missing today and what
  closes it) or, for descriptions, `DESCRIPTIONS_ALLOWED`. A finding that
  isn't listed fails, and so does an entry nothing finds any more. A change
  that makes the tool raise is never a gap: give the leaf its valid values
  (`values=`), fix the mapper, or, when every change valid for the leaf's
  type makes it raise because the leaf defines the response's shape, list
  it in `EXEMPT` with the kind `raises` and its reason (ADR 0006, Q6). That
  listing is not a fifth kind of fact kept out of one form.

Each #277 area's migration kept its Markdown byte-identical and listed its
gaps in `GAPS`; its parity text pull request closed them as a `fix` (ADR
0006, Q7 and Q8; Q7 as amended by
[ADR 0008](docs/adr/0008-parity-gaps-across-areas.md)). Every `GAPS` entry
is closed, and `PENDING` is empty, before the first 2.0.0 release
candidate, 2.0.0rc1:
`test_no_gap_is_listed_from_2_0_0` and `test_no_tool_is_pending_from_2_0_0`
read a candidate's version such as `2.0.0rc1` as 2.0.0, so they fail the
first candidate, not only the release pull request ("Release candidates",
below). On `main`, which carries 1.x, they check nothing.

When two areas' pull requests are open, the later one merges `main` into
its branch and passes CI before it merges: the ruleset doesn't require an
up-to-date branch, so two green pull requests could otherwise leave `main`
red. Regenerate generated files rather than merging them by hand
(`docs/tools.md` with `tool_docs`, the `tools/list` snapshot with
`UPDATE_SNAPSHOTS=1`). In the shared modules and test files that every
area appends to, keep both areas' blocks (ADR 0008, Options).

A new setting is a field of the settings model,
`openproject_mcp/settings.py`, read once at start-up and passed down through
`create_server(settings)`: nothing else reads the environment
(`tests/test_settings.py` fails if something does). It is part of the
operator interface, so `docs/versioning.md` lists it
(`tests/test_operator_interface.py`), and the README (docs/http-server.md
for one of the HTTP server's) and `env_example.txt` describe it.

Behaviour of OpenProject that spans several tools (relation storage,
rescheduling, cascading deletes, list defaults) goes in the server
instructions, `openproject_mcp/instructions.py`, which every MCP client
receives; the descriptions of the tools concerned repeat the part that applies
to the call. Name an OpenProject version there only where an integration test
checks it. How to plan and run a project with the tools goes in the skill,
`plugins/op-mcp/skills/openproject-project-management/` (ENGINEERING.md,
"Engineering practices" 6). `tests/test_instructions.py` and
`tests/test_skill.py` fail if
either names a tool, a parameter or a parameter's value that doesn't exist,
with the file and line: renaming or removing a tool means updating both. Write
full tool names with a placeholder prefix (`mcp__<server>__create_project`),
never a client's own (`mcp__openproject__...`). `tests/test_skill.py` also
checks each SKILL.md's frontmatter and the plugin manifests, and CI runs
`claude plugin validate --strict` on them. The example overlay in
`docs/examples/skills/` (an organisation's conventions on top of the skill,
[docs/skill-overlays.md](docs/skill-overlays.md)) gets the same tool-name and
frontmatter checks, and checks that it defers to the general skill by its
current name and names only example hosts; it stays out of the plugin, which
would install it for every user.

## Tests

| Kind | Where | Use it for |
|---|---|---|
| Unit | `tests/test_*.py` | Tools, services and formatting. Call a tool with the `tool_text` fixture and a fake client; a guard in `tests/conftest.py` fails any test that reaches the real client. |
| HTTP | `tests/test_client_http.py` and others using `aioresponses` | The client: URLs, payloads, retries, error handling. |
| Contract | `tests/contract/` | Parsing and formatting against responses recorded from real OpenProject 15–18 instances. |
| Parity | `tests/test_parity.py`, with `tests/parity.py`, `tests/result_cases.py` and `tests/parity_lists.py` | The text and the structured content carry the same facts, on the recorded responses and the samples ([ADR 0006](docs/adr/0006-text-and-structured-content-parity.md); "What a tool returns", above). Every leaf nightly in the *Parity* workflow. |
| MCP end to end | `tests/test_mcp_e2e.py`, `tests/test_error_matrix.py`, `tests/test_mcp_eras.py` and other tests using the `mcp_session` or `call_tool` fixture | The full path through an in-memory MCP client, in the run's protocol era (`--mcp-era`). |
| Wire | `tests/test_wire_errors.py`, with `tests/mcp_servers.py` and `tests/fake_openproject.py` | op-mcp as a real process over stdio and over HTTP, in the run's era, with a fake OpenProject: every error category as a client receives it, client keys over HTTP, the OpenProject key the server sends. Everything stays on 127.0.0.1, so these run with the unit tests. |
| Integration | `tests/test_integration_*.py` (marked `integration`) | Real behaviour against a disposable OpenProject in Docker. |
| Agent evals | `tests/agent_evals/` (the cases in `tests/agent_evals/evals/`), `scripts/run_evals.py` | What the project-management skill makes an agent do, with `claude plugin eval` against op-mcp from the checkout and the test container. Run by hand before a release, on a Claude subscription; never in CI. See [docs/agent-evals.md](docs/agent-evals.md). |
| Docker image | `tests/test_docker_image.py` (skipped unless `OP_MCP_IMAGE` is set) | The built image: non-root, HTTP with a healthcheck, authentication. `docker build -t op-mcp:dev . && OP_MCP_IMAGE=op-mcp:dev uv run pytest tests/test_docker_image.py`; CI builds and checks the image on every PR. |
| MCP conformance | `scripts/conformance.py`, `ci/conformance/` (needs Node) | The official MCP conformance suite against op-mcp over HTTP, at each protocol revision op-mcp serves. CI's *MCP conformance* job; see below. |

**Writing unit tests.** Read an existing test for the same area first (for
example `tests/test_cov_versions.py`) and follow its style.

- **Files:** `tests/test_<area>.py` or `tests/test_cov_<area>.py` per tool
  area or module. `tests/test_characterization.py` pins the output of the
  main tools: change it only on purpose, when the output is meant to change.
- **Call the tool over MCP** with the `tool_text` fixture
  (`tests/conftest.py`) and a fake OpenProject client that has only the
  methods the tool calls:

  ```python
  text = await tool_text("list_versions", fake, project_id=1)
  ```

  The keyword arguments are the tool's; they go through its input schema, as
  a client's do. It returns the text a client sees, and an error result
  raises a `ToolError` with the message a direct call raises. Without `fake`
  the tools get the guard client, which fails the test. Every tool takes
  `client: OpenProjectClient = CLIENT` (#274), so this is the way to call
  one: called directly, it gets no client.
- Call a tool directly only to reach what its input schema refuses first,
  passing the fake yourself:
  `await <module>.<tool>(..., client=fake)`. `@AREA.tool` returns a wrapper
  that calls it and raises its failures as categorised errors. For a tool
  that returns a result model, the wrapper returns fastmcp's `ToolResult`:
  the text is `result.content[0].text`, the JSON
  `result.structured_content`. Async tests need no marker
  (`asyncio_mode = "auto"`). A direct call skips the parameter validation;
  check limits with `validate_args` from `tests/tool_args.py`, or read the
  published schema with `await mcp.get_tool("<tool>")`. For the structured
  content or the whole session, use the `call_tool` or `mcp_session` fixture
  (`tests/conftest.py`): an in-memory client on a new server with your fake
  as its OpenProject client (`await call_tool("<tool>", {...}, fake)`). All
  these fixtures run in the era the run selects, and check the client
  negotiated it.
  A `fastmcp.Client` of your own runs in one era only: open one only to test
  the server's startup, or a given era.
- **Errors:** a failing tool raises a `ToolError` whose message starts with
  its category. Have the fake raise a typed error
  (`OpenProjectAPIError(status, message)` from `openproject_mcp.api.errors`
  returns the subclass for the status) and match the category and the text:

  ```python
  from fastmcp.exceptions import ToolError

  with pytest.raises(ToolError, match=r"^Not found: Failed to list versions"):
      await tool_text("list_versions", fake, project_id=1)
  ```

- **Gateways** (`openproject_mcp/api/`): HTTP-level tests with
  `aioresponses`, as in `tests/test_client_http.py`. **Services:** test the
  filter JSON they build, as in `tests/test_services.py`. Realistic HAL
  resources are in `tests/fixtures/hal.py`.

**Manual tests in an MCP client.** [docs/manual-testing.md](docs/manual-testing.md)
has prompts to try in Claude Desktop or Claude Code against a real instance,
with the expected answers and the edge cases (ENGINEERING.md, "Engineering
practices" 5).

**Writing integration tests.** Call a tool with the `op_tool` fixture: as
`tool_text`, with the real client of the `openproject_target` fixture,
`await op_tool("list_versions", project_id=openproject_target.project_id)`.
Give another client as the second argument (a client with another user's
key). `openproject_target.client` is the real client, for setting up and
checking what a test needs; the fixture closes it after the test.

Run the integration tests locally with Docker (see the
[README](README.md#integration-tests-against-a-disposable-openproject) for more
options):

```bash
OPENPROJECT_DOCKER=1 uv run pytest -m integration -v
OPENPROJECT_DOCKER=1 OPENPROJECT_DOCKER_IMAGE=openproject/openproject:15.5.1 uv run pytest -m integration -v
```

CI runs each OpenProject major's integration tests as three parallel jobs,
each with its own container (#584): `--shard K/N` keeps the test files of
part K of N (`tests/shards.py`). The files are dealt by the time each took
on OpenProject 18 in CI, longest first, so the parts take about as long;
a new file needs an estimate there, a few seconds per test. When the
parts drift apart, refresh `SECONDS` in `tests/shards.py` from a run's log.
`tests/test_shards.py` checks that the parts together run every live test
once. To run one part as CI does:

```bash
OPENPROJECT_DOCKER=1 uv run pytest -m integration --shard 2/3 -v
```

On a container that only this run uses, add
`OPENPROJECT_TEST_INSTANCE_SETTINGS=1`, as CI does: the harness then keeps
one Rails process for the scripts it runs in the container, instead of
starting Rails for each (#588). The process holds about 450 MB until the run
ends, so never set it on a kept container that other sessions share.

**Recorded responses.** `tests/contract/record_fixtures.py` records the
contract fixtures. When you change it, the *Record contract fixtures* workflow
records every supported version and uploads the results as artifacts. Download
them and commit the files you need under `tests/contract/fixtures/<major>/`.

**MCP conformance.** CI's *MCP conformance* job runs the official MCP
conformance suite, `@modelcontextprotocol/conformance` pinned in
`ci/conformance/package.json` and its lockfile, against op-mcp at each
protocol revision it serves (2025-11-25 and 2026-07-28). `scripts/conformance.py`
starts op-mcp from its command line on 127.0.0.1, without client
authentication and with no OpenProject behind it, and runs every scenario
that applies at the revision.

- **Informational for now:** the job isn't a required check, so a red run
  doesn't block a merge; read why it failed all the same. Making it required
  is a change to `.github/rulesets/main.json` of its own.
- **Expected failures:** many scenarios call the suite's own test tools,
  prompts and resources (`test_image_content`, `test_simple_prompt`, ...),
  which op-mcp doesn't have, or features op-mcp doesn't declare.
  `ci/conformance/expected-failures-<revision>.yml` lists each such
  check, with the reason on its line. The run fails on a failure that isn't
  listed, on a listed one that no longer fails (it passes, is skipped, or
  is gone after a suite update), and on a scenario that wrote no result.
  When your change makes an entry pass (as #280's Host and Origin check
  did for `dns-rebinding-protection`), regenerate the file in the same pull
  request.
- **Passes that prove little:** `tools-call-simple-text` and
  `tools-call-error` pass because fastmcp answers a call to an unknown tool
  with an `isError` text result (`tests/test_error_matrix.py` pins it), not
  because op-mcp has those test tools.
- **Locally** (Node 22 or newer; the output directory must be new or empty):

  ```bash
  npm ci --prefix ci/conformance --ignore-scripts --no-audit --no-fund
  uv run python scripts/conformance.py run --out /tmp/conformance       # both revisions
  uv run python scripts/conformance.py run --out /tmp/c2 --spec-version 2025-11-25
  # Rewrite a revision's expected failures from that run, keeping the
  # reasons; give each new entry (marked TODO) its reason by hand:
  uv run python scripts/conformance.py baseline --spec-version 2025-11-25 --from /tmp/c2/2025-11-25
  ```

  Each scenario's `checks.json` is in `<out>/<revision>/`, op-mcp's log in
  `<out>/op-mcp-<revision>.log`; CI uploads both as the `conformance`
  artifact. `tests/test_conformance_script.py` fails while an entry has no
  reason, or still has its TODO.

## Supported Python

op-mcp supports **one Python version**, today 3.14, named in
`.python-version`. Why one, which one and when it moves are in
[ENGINEERING.md](ENGINEERING.md#python); this section is how to work with it.

- **How it moves:** change `.python-version`, then make
  `tests/test_python_version.py` pass: the README's `--python` examples, the
  Docker base image, the package classifiers, the `requires-python` floor and
  the ruff and mypy targets (`target-version`, `python_version` in
  `pyproject.toml`) follow it. Apply what ruff's pyupgrade rules then report.
  CI reads the file and needs no change; the same test fails when a workflow,
  a composite action, the Dockerfile or a script CI runs overrides it
  (`UV_PYTHON`, `--python` or `-p`, `uv python install`, a `python-version`
  input), unless its `ALLOWED` list names the override and why it stays.
  Refresh `uv.lock` with `uv lock` (it records `requires-python`), upgrading
  any locked package that has no wheel for the new version. The plugin's pins
  follow at the next release: the plugin runs `--python` with this version
  (`tests/test_plugin_version.py`), and where `uv.lock` holds two versions of
  a runtime package, `scripts/plugin_constraints.py` pins the one for this
  version.
- **Checks:** CI runs everything on that version; the *Clean install*
  workflow installs the newest release from PyPI (and, on pull requests that
  change the dependencies, the pull request's wheel, even when the install
  from PyPI fails) on fresh Windows, macOS and Linux runners, as the README
  tells users to. Its *uv-default* jobs install without `--python`, on the
  Python uv picks by itself; they are informational: when that install fails,
  the job still passes and shows a warning.
- **Newest dependencies:** CI's unit tests use `uv.lock`, but a fresh
  `uvx op-mcp` resolves the newest versions `pyproject.toml` allows. The
  *Newest dependencies* workflow runs the unit tests on those too, nightly and
  on pull requests that change the dependencies, and blocks those pull
  requests when they fail. When a new release breaks only the tests (as
  aiohttp 3.14 broke aioresponses), add a shim in `tests/conftest.py` with a
  TODO to remove it, rather than a tighter bound in `pyproject.toml`.
- **Dependency ranges:** `pyproject.toml` declares exactly the packages
  `openproject_mcp` imports, each with a floor and a cap on the next major,
  and every cap names the issue it is reviewed in (ADR 0001, decision 7;
  `tests/test_dependencies.py` checks all three). The one exception is
  caio, which nothing imports: it is declared only to hold it below 1.0
  (ADR 0009). The same workflow's second
  job runs the unit tests with each of them at its floor, from wheels only.
  Raise a floor when you use something newer, and when its version has no
  wheel for the supported Python.
- **Past the caps:** the nightly *Canaries* workflow looks for a final
  release past each cap, installs
  op-mcp with it and every other dependency at the newest its range allows,
  and runs the unit and contract tests. A release past a cap opens an issue
  "Canary: *package* past its cap (<*N*)" saying whether the tests pass, and
  the open issue gets a comment when a newer release or another result comes
  up; after the issue is closed, the next change opens a new one. A new major
  of the MCP SDK is a release past `mcp`'s cap. Moving a cap needs an
  architecture decision record (see "Architecture decisions"). The same
  workflow opens an issue "Canary: MCP specification revision *date*" when
  the specification releases a revision newer than every one the MCP SDK in
  `uv.lock` serves.

## Dependency updates and audits

ADR 0001 (section 6, decision 10) sets how dependencies are kept current and
checked; this section is how to work with it.

- **Dependabot** (`.github/dependabot.yml`) opens pull requests every week:
  one lock refresh of `uv.lock`, direct and indirect dependencies, inside the
  ranges (it never edits `pyproject.toml`: moving a range is a change of its
  own, see docs/versioning.md, "Dependencies"); the Python and uv base images,
  Python on the supported minor version; the actions, minor and patch updates
  together and each new major on its own; the Claude Code that validates the
  plugin in CI (`ci/plugin-validator/`); the MCP conformance suite
  (`ci/conformance/`); the Lighthouse that checks the landing page
  (`ci/lighthouse/`); and the ruff pre-commit hook. The npm packages are in
  `ci/`, not in `.github/`, where GitHub refused Dependabot's npm pull
  requests (#658). GitHub took this repository out of its fork network on
  2026-12-31 (#705), so version updates run from `.github/dependabot.yml`
  alone; in a fork, a maintainer first has to switch them on (Insights →
  Dependency graph → Dependabot → Enable, web page only).
  The lock refresh also updates the audit's own tools, pip-audit and zizmor
  (the `audit` dependency group). Version updates wait 7 days after a
  release; security updates don't. Dependabot alerts and security updates
  are on too. Review them like any pull request: CI and the audit run on
  each.
- **The plugin gets a lock refresh with the next release.** Its
  `plugins/op-mcp/constraints.txt` pins the released `uv.lock`'s versions
  (see "Checks to run locally"), so a refresh changes nothing for plugin
  users until it is released (ADR 0001, decision 7: from 2.0.0, a refresh
  leads to a patch release at least monthly). A pinned version that PyPI
  yanks keeps being installed, and one that is deleted stops the plugin's
  server from starting, until the next release replaces the pins: another
  reason to release refreshes on that cadence.
- **The conformance suite** is a final release (`0.2.0`, the first final one
  that knows the 2026-07-28 revision). Dependabot proposes final releases
  only; the nightly *Canaries* workflow opens an issue "Canary: MCP
  conformance suite past the pin (*version*)" for a newer prerelease
  (`0.3.0-alpha.0`). A pull request that moves the pin, Dependabot's too,
  regenerates both revisions' expected failures in the same pull request
  (see "Tests", MCP conformance).
- **The MCP registry's publisher** is pinned in `registry.yml` by version and
  checksum, and nothing proposes an update. Before you list a release, check
  that it still works: a pull request that touches the workflow runs its
  checks. To move the pin, take a version at least 7 days old, as Dependabot
  would, and the checksum of `mcp-publisher_linux_amd64.tar.gz` from that
  release's `registry_X.Y.Z_checksums.txt`.
- **Commit types:** a lock refresh, Dependabot's or yours, is `build(deps)`
  (released, as "Packaging"), or `security(deps)` when you make it because of
  an advisory. Never `chore`: release-please hides it, so the refresh would
  never be released. Dependabot has one commit type per ecosystem, so its
  security updates come as `build(deps)` too. Updates to the actions and
  developer tools are `ci(deps)` and `chore(deps)`.
- **Pins:** every action is pinned by commit SHA, with its version as a
  comment (`uses: actions/checkout@<sha>  # v4.4.0`); the base images by tag
  and digest, written out on each `FROM` line (Dependabot doesn't read
  `ARG`s). Pin a new action the same way: `gh api
  repos/OWNER/REPO/commits/vX.Y.Z -q .sha`. This repository's own reusable
  workflows are called with `uses: $/.github/workflows/...`.
  `tests/test_supply_chain.py` checks all of it.
- **The audit** (`.github/workflows/audit.yml`) fails on: a known
  vulnerability in the locked runtime dependencies, in a fresh resolution of
  the ranges or, from 2.0.0, in the plugin's pins (pip-audit); a High or
  Critical vulnerability with a fix in the Docker image (Grype); a finding of
  zizmor's in the workflows; an expired accepted advisory. It runs on pull requests that change the dependencies,
  the Dockerfile or the workflows, in the release build before anything is
  published, and nightly on `main`, where a failure opens an issue (or
  comments on the open one). On a pull request other than the release pull
  request, a finding in the plugin's pins is a warning, not a failure: only
  the release pull request changes them, so fix the advisory in `uv.lock`
  and the next release pins the fix.
- **When the audit fails:** fix the cause (update the dependency or the base
  image, or fix the workflow). An advisory that can't be fixed yet goes in
  `.github/accepted-advisories.toml`, with the reason and an expiry date; from
  that date the audit fails on it again, until the entry is renewed with a new
  reason or removed. A zizmor finding that is wrong for this repository is
  ignored inline (`# zizmor: ignore[<audit>]`), with the reason in a comment.
- **Locally**, with the versions `audit.yml` uses (the `audit` dependency
  group in `pyproject.toml`, locked in `uv.lock`):

  ```bash
  uv export --frozen --no-dev --no-emit-project --format requirements.txt -o /tmp/locked.txt
  uv run --only-group audit pip-audit -r /tmp/locked.txt --require-hashes --disable-pip --strict
  uv run --only-group audit zizmor .
  ```

## Horizon check

Dependabot and the audit keep the dependencies current and free of known
vulnerabilities, and the nightly *Canaries* workflow reports a release past
a cap, a new MCP specification revision and a new OpenProject release. Every
six months, in January and July, a **horizon check** looks at what they
don't see: what is about to reach its end of life or change around op-mcp
(ENGINEERING.md, "Engineering practices" 10; ADR 0001, section 6 and
decision 10). The decision records call it the six-monthly dependency
review (#263). It updates nothing itself: a move it finds becomes an issue.

The *Horizon check* workflow (`.github/workflows/horizon-check.yml`) opens
the issue "Horizon check *YYYY-MM*" on 1 January and 1 July, labelled
`backlog`, `area:distribution` and `P1`; *Run workflow* in the Actions tab
opens this month's by hand, once.
The day it opens, a maintainer (or the agent working on the repository) adds
it to the op-mcp roadmap project with Status Todo, moves it to the next
release milestone and removes `backlog`: the workflow's token can do none of
that. If no issue has opened by the end of the first week of January or
July, GitHub may have disabled the workflow after 60 days without activity in
the repository: enable it again in the Actions tab and run it by hand.

1. **What it looks at.** The issue's checklist, written by
   `scripts/horizon_check.py` with what op-mcp uses today, its upper caps and
   the decision records due:
   - **End of life** of Python (`.python-version`), Debian (the Docker base
     image), Node (CI's `node-version`), fastmcp, mcp and OpenProject (the
     supported majors), each with its source: the project's own release or
     support page, or [endoflife.date](https://endoflife.date).
   - **Capped majors:** each upper cap in `pyproject.toml` and
     `bundle/pyproject.toml`, against its review issue and date: is the next
     major out or announced, and until when is the capped one supported?
   - **The MCP specification:** revisions released or announced, and the
     extensions and their status, against the revisions op-mcp serves
     ([docs/versioning.md](docs/versioning.md#the-operator-interface)).
   - **The positioning** next to OpenProject's native MCP server (ADR 0001,
     decision 1): what the native server covers now, and whether op-mcp's
     place next to it still holds.
   - **The support window:** the OpenProject majors op-mcp supports
     ([docs/versioning.md](docs/versioning.md#openproject-servers)), and
     supporting only the latest op-mcp release ([SECURITY.md](SECURITY.md)).
   - **The decision records whose revisit month has come:** each is
     revisited through its revisit issue (see "Architecture decisions").
   - **The alerts dismissed** in `ci/mcpb/README.md`: do the reasons
     still hold?
   - **From 2.0.0 on, the vulnerability deadlines:** were the fixes since the
     last check released within the deadlines in
     [SECURITY.md](SECURITY.md#deadlines)?
2. **Record it in the issue:** for each line of its table, the date support
   ends, the source and the move (now, next release, later, no); for the
   other items, what changed since the last check, or "nothing".
3. **Act on it.**
   - A **need** (an end of life within twelve months, a capped major whose
     support ends) becomes an issue in the earliest release milestone that
     semantic versioning allows ("Before you start", "Pick the release").
     Twelve months, because the checks are six months apart: each end of
     life is then a need at one check at least, with six months or more left
     to act.
   - An **opportunity** becomes an issue: in a release milestone, or in the
     backlog.
   - Moving a cap, changing the framework, the protocol revisions served or
     a support policy, and reopening a record's decision, need a decision
     record first (see "Architecture decisions"). How a dependency move counts for
     semantic versioning: [docs/versioning.md](docs/versioning.md#dependencies).
   - Close the issue when every move has an issue, linked from it.

The check doesn't replace what runs between checks: Dependabot's pull
requests, the nightly audit and canary issues are handled as they come (see
"Dependency updates and audits"), and from 2.0.0 on a vulnerability fix is
released within SECURITY.md's deadlines, whenever it comes.

## Compatibility rules for API work

The full policy is [docs/versioning.md](docs/versioning.md). In short:

- **Supported OpenProject versions:** the last four majors, today 15–18. Every
  change must work on all of them; the integration tests run against each.
- **State the minimum version** of anything new you use from the API, in the
  pull request and, if it's newer than the oldest supported major, in the code.
- **Keep version differences in `openproject_mcp/compat.py`.** Prefer detecting what a
  server offers (its API spec, or try and fall back) over comparing version
  numbers: OpenProject only shows its version to admin API keys.
- **Features newer than the oldest supported major** (sprints need 17.3) must
  fail with a clear message on older servers, not with a raw 400 or 404: the
  tool names the feature with `@AREA.tool(requires="<feature>")`, which
  checks the server (`compat.require`) before the tool runs. A tool doesn't
  call it itself (`tests/test_compat_docs.py` fails if it does).
- **Verify on a real server before promising.** Some things that look possible
  aren't in the API; check them against the version matrix first.
- **What op-mcp doesn't cover**, because the API doesn't offer it, is listed
  under [Not covered](docs/compatibility.md#not-covered). That list is
  generated from `NOT_COVERED` in `openproject_mcp/utils/compat_docs.py`: add
  a row there when a spike shows the API can't do something, and the step's
  click path to the skill's `references/ui-paths.md` (`tests/test_skill.py`
  checks that the two match).
- **The tool interface follows semantic versioning** from the first release
  (1.0.0). Removing or renaming a tool or parameter, narrowing a type or value
  set, making a parameter required, or changing how a failure is reported is a
  breaking change: mark the commit `feat!:` (or add a `BREAKING CHANGE:` footer),
  and deprecate first where you can. New tools, new optional parameters,
  widened types, descriptions and the wording or layout of text output are
  not breaking. Tools tagged `experimental` are outside this. The full list is
  in [docs/versioning.md](docs/versioning.md#the-mcp-tool-interface). The
  schema check applies the structural part to the input and output schemas
  (see "Checks to run locally"): output schemas by the rule of
  [ADR 0002, D2](docs/adr/0002-output-contract.md), input schemas by the
  same rule the other way round.
- **So does the operator interface** from 2.0.0: the `op-mcp` options and
  transports, the settings, the HTTP headers and `/health`, the Docker image
  and the entry point `openproject_mcp.server:mcp`. Removing or renaming one,
  a new required setting, or refusing what used to be accepted is breaking.
  `tests/test_operator_interface.py` fails when the list in
  [docs/versioning.md](docs/versioning.md#the-operator-interface) and the code
  disagree: update the list in the same change. Behaviour the MCP SDK or
  FastMCP sets (the protocol revisions served) is not covered, but the
  release notes name its changes.
- **So do the plugin and the skill:** renaming the plugin, its marketplace,
  its MCP server, its settings or the skill (`openproject-project-management`,
  which organisations' overlay skills name) is breaking; the skill's text is
  not ([docs/versioning.md](docs/versioning.md#the-plugin-and-the-skill)).
- **Failures are raised, not returned:** a tool that can't do what it was
  asked raises, and MCP clients get an error result whose first line starts
  with a fixed category (`Not found:`, `Invalid input:`, ...;
  `openproject_mcp/tool_errors.py`, see "Registering a tool").
- **When a new OpenProject major ships,** it joins the matrices in
  `.github/workflows/integration.yml` and `record-contract-fixtures.yml`, its
  contract fixtures are recorded, and the oldest major drops out (README and
  `compat.py` included). The nightly *Canaries* workflow opens an issue
  "Canary: OpenProject *N* released" when it does, and "Canary: OpenProject
  *X.Y.Z* is not the newest *X*.x" when a major in the matrix has a newer
  release: move the matrices to it once its Docker image is out.

## Architecture decisions

Some decisions shape op-mcp for years and are expensive to undo. They are
written down as an architecture decision record (ADR) in
[docs/adr/](docs/adr/README.md) **before the work starts**, so the options and
the reasons are reviewed while they can still change the outcome. 1.0.0 shows
why: its re-engineering kept a framework major that was already unsupported,
because nobody evaluated the dependencies
([ADR 0001](docs/adr/0001-platform-baseline.md)).

**A record is needed** for a change that:

- adopts, replaces or drops a framework, a major dependency, an HTTP stack, a
  protocol revision or a runtime (Python, the Docker base image), or moves one
  of them to a new major;
- adds or changes a version cap, or the pin policy;
- changes the architecture: the layers, or a mechanism every tool relies on
  (errors, authentication, configuration, the output contract, version
  gating);
- changes a support policy: Python, OpenProject versions, MCP clients,
  maintained releases;
- changes what the semantic-versioning contract
  ([docs/versioning.md](docs/versioning.md)) covers, or the release and
  branching model.

**No record is needed** for:

- a change that carries out a decision of an *Accepted* record (the issue
  names the record and the decision);
- a move that a written policy already prescribes: the yearly Python move
  (ENGINEERING.md, "Python"), Docker base image patch and digest updates,
  OpenProject patch updates in the matrix, and dropping the oldest OpenProject
  major under the rolling rule;
- a new tool or OpenProject resource that follows the existing patterns
  (`/add-tool`), a bug fix, a dependency update within the caps, or
  documentation.

When in doubt, ask in the issue.

**How:**

1. **The issue** gets the `needs-adr` label. Nobody starts its work until the
   record is *Accepted*; the label comes off then.
2. **Write the record** from [docs/adr/template.md](docs/adr/template.md) as
   the next number, `docs/adr/NNNN-short-title.md`, with status *Proposed*,
   and add it to the index in [docs/adr/README.md](docs/adr/README.md).
   - State the options, including keeping things as they are, and recommend
     one.
   - **Evaluate every technology an option adopts, or keeps and depends on:**
     the version in use, the latest release, the declared range, its support
     horizon or end of life, and the alternatives, each with a source.
   - Every upper cap it sets or keeps names the issue that reviews it and the
     review date.
   - Mark inferences and estimates, and give each option's semver impact.
   - Set a **revisit** month, and the event that would reopen the decision
     earlier.
3. **Open a pull request** (`docs(adr): ...`). Review checks the facts and the
   options; the maintainers decide.
4. **The maintainers decide.** Their decisions are written into the record's
   *Decision* section, saying where they differ from the recommendation, and
   the status becomes *Accepted* (or *Rejected*). For an accepted record,
   open a backlog issue "Revisit ADR NNNN (YYYY-MM)" and link it from the
   record's Revisit line. Only then is the pull request merged and the
   implementing work started. The work goes into issues and milestones, which
   then stay authoritative; the record is not updated to follow the plan.
5. **An accepted record isn't rewritten.** To change a decision, write a new
   record that supersedes it. In the old record, only the Status line (to
   *Superseded by ADR NNNN*), the Revisit line and its index row change.
   A new record may instead amend part of an accepted one, as ADR 0003 and
   ADR 0004 amend ADR 0002: the accepted record's text stays as it is, its
   Status line gains "Amended by ADR NNNN" with the parts amended, and a note
   under the index in [docs/adr/README.md](docs/adr/README.md) says which
   records amend which.

The six-monthly horizon check (#263; see "Horizon check") covers every
runtime dependency and upper cap, whether or not a record covers it, and goes
through the revisit issues that are due.

## Releasing

Releases are automated with [release-please](https://github.com/googleapis/release-please)
(#51) and published by `.github/workflows/release.yml` (#50): the package to
PyPI as `op-mcp`, the Docker image to GHCR as `ghcr.io/ls-instruments/op-mcp`,
the project-management skill as a zip on the GitHub release, and the Claude
Code plugin on the `release` branch (#185). **Every release is tested as a
release candidate first** (ENGINEERING.md, "Engineering practices" 5; #286):
see "Release candidates" below.

**Commit messages decide the version** (Conventional Commits): `feat:` bumps
the minor version, and `feat!:` or a `BREAKING CHANGE:` footer the major one
(from the first release on, a breaking change to a tool's name, parameters or
output; from 2.0.0 also to the operator interface; see docs/versioning.md). Every other type the changelog shows (`fix`, `security`,
`perf`, `build`, `revert`) bumps the patch version. The hidden types (`docs`,
`test`, `ci`, `refactor`, `style`, `chore`) and unknown types make no release
on their own.

1. **The release pull request.** On every push to `main`, release-please
   opens or updates a pull request titled `chore: release X.Y.Z`. It bumps the
   version in `pyproject.toml`, `uv.lock`, the README, and the plugin
   (`plugins/op-mcp/.claude-plugin/plugin.json`, the server pin in
   `plugins/op-mcp/constraints.txt` and the skill's `metadata.version`), and
   adds the `CHANGELOG.md` entry, written from the commits since the last
   release; its description holds the same notes, which become the GitHub
   release's. `tests/test_plugin_version.py` fails if a plugin file falls
   behind `pyproject.toml`. It doesn't pin the plugin's dependencies: that is
   the next step.
2. **Pin the plugin's dependencies** (#284). The release pull request fails
   "Lint and type check" and "Unit tests" until the plugin's dependencies are
   pinned for its version (`tests/test_plugin_constraints.py` names the
   stamp in `plugins/op-mcp/constraints.txt`). Right before merging, on its
   branch:

   ```bash
   uv run python scripts/plugin_constraints.py
   git commit -m "chore(release): pin the plugin's dependencies for X.Y.Z" plugins/op-mcp/constraints.txt
   git push
   ```

   Do it last: any push to `main` can make release-please rewrite the
   branch, which drops the commit, and the checks fail again (#526). It
   rewrites the branch whenever the notes it generates change. A releasable
   commit changes them; in 2.0.0 a `docs` merge did too, by moving
   release-please's commit window (`commit-search-depth`, below). **Once the
   release pull request is prepared (notes edited, pins pushed), merge
   nothing to `main` until it is merged.** A commit that changes `uv.lock`
   and still leaves the branch alone would make the merged release hold
   another lock than the one pinned: if one landed after you pinned, update
   the branch with `main` and pin again. The release build checks the
   pins against the tag's `uv.lock` and leaves a release whose pins differ
   as a draft (step 6), which spends the version. Your push also starts the
   pull request's checks.
3. **Its checks.** release-please opens and updates it with the workflow's
   token, so its workflow runs wait for approval: on the pull request, choose
   *Approve workflows to run* (or close and reopen it) to run CI, including
   the clean-install test, before merging. The ruleset on `main` requires
   their checks, so it can't be merged before they pass. When it is merged, the
   release run repeats the tests, the package checks and the image checks
   before publishing; lint and types run on `main` after the merge.
4. **Editing the notes.** release-please regenerates the pull request, both
   `CHANGELOG.md` and the description, whenever something releasable lands on
   `main`, and discards hand edits. To change the notes, edit both
   `CHANGELOG.md` (on the release pull request's branch) and the
   description, right before merging. Give every commit you add to the
   release pull request a `docs:` or `chore:` message: any other, the web
   editor's "Update CHANGELOG.md" included, counts as a releasable change
   (below), and the release pull request then needs a new release
   candidate.

   The release pull request's dry run (`scripts/release_checks.py`) refuses
   notes that miss a commit: `CHANGELOG.md`'s section must name, by its SHA,
   every commit since the last release whose type has a visible section
   (`feat`, `fix`, `security`, `perf`, `revert`, `build`). release-please
   reads only `commit-search-depth` commits back from `main`
   (`release-please-config.json`, 5000; the default, 500, cut 42 entries
   from 2.0.0's notes). If it lists some, add each entry, in
   release-please's form, to `CHANGELOG.md` and to the description.
5. **Merging it is the release, and only a maintainer does it, by hand.**
   Automation and AI agents may prepare and check the release pull request but
   never merge it: a version published to PyPI can't be withdrawn or
   re-uploaded. release-please tags `vX.Y.Z` and creates
   the GitHub release as a draft. The same run then builds and checks the tag
   (the plugin's pins against its `uv.lock` too), publishes to PyPI (with
   attestations) and GHCR (linux/amd64 and linux/arm64, with a provenance
   attestation; the amd64 image is checked again right before the push, from
   the same build), builds the Claude Desktop extension once the version is
   on PyPI (`scripts/build_bundle.py`, packed by the pinned mcpb CLI in
   `ci/mcpb/`, checked, started once, checked again against a build of
   its own in a job where the CLI never ran, and attested), attaches the wheel,
   the sdist, the skill zip (`openproject-project-management.zip`, for
   claude.ai) and the extension (`op-mcp.mcpb`, the same name for every
   release) to the release, fast-forwards the `release` branch to the tag,
   and only then makes the release public; a final release then starts the
   site's deploy (step 9 checks it). A failure in the extension's
   jobs leaves the release a draft with the version already on PyPI and
   GHCR. Re-run them (step 6) when the cause is outside the tag, such as
   PyPI not yet listing the new file, or an npm or PyPI outage. A cause in
   the tag's own files (`bundle/`, `scripts/build_bundle.py`,
   `ci/mcpb/`, the pins) fails again on every re-run, because a run on
   a tag uses the tag's copy: fix it on `main` and release the next patch
   version. This version stays on PyPI and GHCR, its GitHub release stays a
   draft, and the `release` branch doesn't move to it. The maintainers
   decided this on #203
   ([comment](https://github.com/LS-Instruments/op-mcp/issues/203#issuecomment-7462552971)):
   there is no way to publish a release without its extension. The release pull
   request's dry run builds the extension from the run's own wheel, so it
   shows a broken one first; it doesn't lock op-mcp from PyPI, as the
   release does. Merge it only after its release
   candidate was tested, and only while `main` has no releasable change since
   that candidate's base ("Release candidates", below). Its "Release result"
   checks both, but only as of its last run: nothing re-runs it when a
   candidate is tagged or published, or when a commit lands on `main` that
   leaves the release pull request as it was. So, right before merging, after
   the last candidate is published, re-run its Release workflow (Checks →
   Release → *Re-run all jobs*); the re-run reads the tags, the releases and
   `main` as they are then. Never merge while a newer candidate is tagged but
   not published. Once the release is merged, its tag exists for good and no
   candidate can follow it, so the run that publishes it only warns about a
   missing candidate or a change since it, and publishes. A failure to read
   the tags or releases still fails that run, since it decides nothing: re-run
   its failed jobs (step 6).
6. **If a check or a publish job fails**, the release stays a draft. A
   failure before the pypi job leaves nothing public; one after it leaves
   the version on PyPI (and on GHCR, once pushed), see step 5. Fix the
   cause, then either re-run the
   failed jobs, or run the Release workflow on the tag (Actions → Release →
   *Run workflow* → *Use workflow from* → Tags → `vX.Y.Z`). A run on a tag
   publishes only while its GitHub release is a draft, so a published version
   can't be pushed again. PyPI never accepts a file twice (the upload skips
   files already there); a broken version that reached PyPI is fixed with a
   new patch release.
7. **Image tags:** a version `2.1.0` gets `2.1.0`, `2.1`, `2` and `latest`;
   a release candidate `2.1.0rc1` only `2.1.0rc1`.
   **The `release` branch** is the plugin marketplace users add
   (`LS-Instruments/op-mcp@release`): it only moves forward, to each final
   release's tag (never a release candidate's), so users get the plugin and skill of the server version the plugin
   pins, and only after that version is on PyPI. Only the Release workflow
   moves it. To try the plugin as it is on `main`, add the marketplace without
   the `@release`, or load a checkout with
   `claude --plugin-dir plugins/op-mcp`; until the next release its pins still
   name the last released server and its dependencies.
8. **To choose the version** (the first release, say), put
   `Release-As: 2.1.0` in the body of a commit on `main`; the release pull
   request then proposes that version. release-please makes final releases
   only (it would turn `Release-As: 2.1.0rc1` into a final `2.1.0`); release
   candidates are made with `scripts/release_candidate.py`, below.
9. **Check it once the Release run has passed:**
   - PyPI lists the version (`https://pypi.org/project/op-mcp/X.Y.Z/`), and
     GHCR has its image tags (step 7);
   - the GitHub release is public, the latest, with the wheel, the sdist,
     the skill zip and `op-mcp.mcpb`;
   - the site shows the new version, and names the release's new features
     (#699). The Release workflow starts its deploy
     once the release is public (#590), and only warns if it can't; the
     command below prints `Release <strong>X.Y.Z`. If it prints the previous
     version once the Pages run has finished, run it by hand:
     `gh workflow run pages.yml --ref main -R LS-Instruments/op-mcp`.

     ```bash
     curl -s https://ls-instruments.github.io/op-mcp/ | grep -o 'Release <strong>[^<]*'
     ```

   - the official MCP registry lists the version, from 2.3.0 on (#705).
     Nothing publishes it there by itself, since a published version can't be
     changed: a maintainer reads the text in `ci/registry/server.json` on
     `main`, which is what gets published, and runs the first command. Once
     its run has passed, the second prints the version. After a correction on
     `main`, run the first command again: *Re-run* on the old run uses the old
     text.

     ```bash
     gh workflow run registry.yml --ref main -R LS-Instruments/op-mcp -f version=X.Y.Z
     curl -s 'https://registry.modelcontextprotocol.io/v0.1/servers/io.github.LS-Instruments%2Fop-mcp/versions/latest' | jq -r .server.version
     ```

   - no release candidate's draft is left: the command below prints
     nothing. A candidate that won't be published leaves no draft behind
     (release-please reads the releases); delete one with
     `gh release delete vX.Y.ZrcN -R LS-Instruments/op-mcp`, which asks to
     confirm and keeps its tag, since a candidate number is never reused.
     It lists candidates only: **a final release's draft is never deleted.**
     One whose extension jobs failed after PyPI stays a draft for good, as
     decided on #203 (step 5); that one is expected.

     ```bash
     gh api repos/LS-Instruments/op-mcp/releases --paginate -q '[.[] | select(.draft and (.tag_name | test("rc[0-9]+$")))] | .[].tag_name'
     ```

**The skill checks** (optional; they don't gate the release). If the release
changes the project-management skill, the server instructions or the tool
descriptions the skill relies on, run the [agent evals](docs/agent-evals.md)
and the [skill acceptance test](docs/skill-acceptance.md) on its release
candidate when you test it ("Release candidates", step 4, below), before the
release pull request is merged. Run the evals from a checkout of the
candidate's tag (`git switch --detach v2.1.0rc1`): `scripts/run_evals.py`
runs op-mcp from the checkout, not from PyPI. Record each result as their
"Recording a run" sections say, in a comment on the release pull request, not
in its description, which release-please rewrites (step 4). A failed check
doesn't block the release: file an issue.

Pushing a tag by hand publishes nothing. Pull requests that change the
release setup (`release.yml`, `release-please-config.json`,
`.release-please-manifest.json`), and manual runs of the Release workflow on
a branch, are dry runs (a release candidate's included): the build and checks, plus the release pull request
release-please would open from that branch; nothing is published. The
workflow starts on every pull request, and skips the dry run on one that
changes none of those files (nor `changes.yml` or `audit.yml`, which it
calls); its "Release result" job is a required check (#309). The
release-please dry run can't run on a pull request from a fork (it reads the
branch from this repository), so on one that changes the release setup it
fails: a maintainer pushes the branch here and opens the pull request again.

**The first release** (#52) needs two fixes by hand in its release pull
request, in both `CHANGELOG.md` and the description, before merging: the
"compare" link points at `v2.0.0`, a tag that doesn't exist (the manifest's
starting version), and changes may be listed twice, because
their merge commits carried the pull request title.

**One-time setup** (before the first release, #52):

- **PyPI**, by an account that will own the project: add a *pending* Trusted
  Publisher at <https://pypi.org/manage/account/publishing/> with project name
  `op-mcp`, owner `LS-Instruments`, repository `op-mcp`, workflow
  `release.yml` and environment `pypi`. The first upload creates the project;
  no API token is ever stored.
- **GitHub environment `pypi`** (Settings → Environments): deploys only from
  `main`, where releases run, and from `v*` tags, for a recovery run on a tag
  and for release candidates (see "Repository settings"). Add yourself as a
  required reviewer if each PyPI upload should be approved by hand.
- **Actions may create pull requests** (Settings → Actions → General →
  "Allow GitHub Actions to create and approve pull requests"): release-please
  needs it for the release pull request. It is on for this repository.
- **GHCR:** the first push creates the `op-mcp` package as private. Make it
  public in the organization's Packages → `op-mcp` → Package settings. The
  image's `org.opencontainers.image.source` label links it to this
  repository.

### Release candidates

Every release gets a release candidate `X.Y.ZrcN` (PEP 440: `rc`, N from 1;
no alpha, beta, dev or post releases), tested end to end before the release
pull request is merged (ENGINEERING.md, "Engineering practices" 5;
[docs/manual-testing.md](docs/manual-testing.md); for a release that changes
the skill, [docs/skill-acceptance.md](docs/skill-acceptance.md)).

- **What it publishes:** the wheel and sdist on PyPI, and the image on GHCR
  under its own version only (`2.1.0rc1`; never `2.1`, `2` or `latest`).
  Its GitHub release is a prerelease, never "Latest", with the wheel, the
  sdist, the skill zip and the Claude Desktop extension (`op-mcp.mcpb`,
  version `2.1.0-rc.1` in its manifest). The `release` branch doesn't move. So users of
  `uvx op-mcp` without a pin, of the `latest` image and of the plugin don't
  get it: uv installs a pre-release only when the requirement names one
  (`op-mcp==2.1.0rc1`) or every version of the package is one; pip also
  takes one when no final release satisfies the requirement (`op-mcp>=3`
  while only `3.0.0rcN` exists).
- **What it is:** one commit, a commit of `main` plus its version
  (`scripts/set_version.py`), reachable only from its tag. Like the release
  pull request after step 2, it pins the plugin's dependencies from its own
  `uv.lock`, and the release build checks them. It is never
  merged: `main`, `CHANGELOG.md`, `.release-please-manifest.json` and the
  release pull request stay as they are, and its notes live only on its
  GitHub release.
- **What the Release workflow refuses** (`scripts/release_checks.py`, in the
  build job of every run, dry runs included):
  - a candidate that is not exactly `scripts/set_version.py X.Y.ZrcN` applied
    to a commit of `main` (by the parent's own script; trees compared, so a
    changed, added or removed file fails), whose final `vX.Y.Z` exists
    already (release-please reads `vX.Y.ZrcN` as `X.Y.Z`; a candidate after
    its final would corrupt the next changelog), below a candidate of the
    same final tagged already (GitHub has `v2.1.0rc2` for `2.1.0rc1`, or
    `v2.1.0rc10`; the final's check takes the highest number as the last
    candidate, #478; its own tag, when publishing, doesn't count), when the
    tags can't be listed, or that a run on `main` or a pull request builds;
  - a final release that is not a commit of `main`;
  - in the release pull request's dry run, a final release that has no
    candidate, whose last candidate (the highest N) has no published
    prerelease, or when `main` (the pull request's merge commit, and `main`
    as it is at the run) has a releasable change since that candidate's
    base. Every commit counts but merge commits and those whose type is
    `docs`, `test`, `ci`, `refactor`, `style` or `chore` (not breaking: no
    `!`, no `BREAKING CHANGE:` footer). The run that publishes the final only
    warns about these: its tag exists by then, and refusing would lose the
    version. So re-run the release pull request's check right before merging
    (step 5 above);
  - in the release pull request's dry run, notes that miss a commit: the
    `CHANGELOG.md` section of `X.Y.Z` must name, by its SHA, every commit
    since the last final release whose type has a visible section in
    `release-please-config.json` (#526, step 4 above).

  These checks catch mistakes; they don't limit who can publish: a run on a
  tag uses the tag's own copy of the workflow and of the script. Write
  access bounds who can publish (see "Repository settings").
- **The base** must be a `main` commit that has release candidates (#286):
  a run on the tag uses the tag's workflow, and an older one would move
  `release` and mark the candidate latest; `scripts/set_version.py` refuses
  such a base. A 2.0.0 candidate fails its tests while a tool is still
  pending (#277, `test_no_tool_is_pending_from_2_0_0`), or while a `GAPS`
  entry or a `DESCRIPTIONS_ALLOWED` entry of kind "issue" is left
  (`test_no_gap_is_listed_from_2_0_0`; ADR 0008): both read `2.0.0rc1` as
  2.0.0. So `prepare`, which runs them, refuses 2.0.0rcN until both pass:
  that is intended.
- **Only a maintainer publishes one.** Automation and AI agents may
  prepare the version commit and run its checks (`release_candidate.py
  prepare`: the commit, the unit tests, the push to `rc/X.Y.ZrcN` and its
  dry run), but never push the tag, create the release or run the workflow
  on the tag (`release_candidate.py publish`). A `v*` tag can never be
  moved or deleted, and a published release never changes, so a broken
  candidate is followed by the next number, never re-tagged.

**With the script** (#457), `scripts/release_candidate.py`, for `2.1.0rc1`.
It carries out steps 1 to 3 of the by-hand list below, except deleting the
dry run's branch: `publish` prints that command, with a lease, for you to
run. It checks what they need right before it acts; every push names the
repository's URL, sends only the ref it names (`--no-follow-tags`) and is
unsigned (`--no-signed`).

1. **Prepare** (a maintainer or an agent), from a clean checkout at the
   `main` commit to test, the one the maintainer will publish from:
   `publish` reads the state `prepare` writes there.

   ```bash
   git switch --detach <main commit>
   uv run --no-project scripts/release_candidate.py prepare 2.1.0rc1
   ```

   Start it and wait: it assumes nobody works in that checkout while it
   runs, so don't edit, commit or switch branches there until it ends. Its
   checks catch common slips, but don't promise to catch every one.

   It refuses a dirty working tree, a `HEAD` that is not a commit of `main`
   (fetched from the repository's URL) or that `main` has releasable changes
   beyond (publish would refuse it), a candidate whose tag or GitHub release,
   or whose final's, exists already, or below a candidate tagged already;
   an earlier candidate of the same version still a draft release (#590:
   one that won't be published leaves no draft behind; for `2.1.0rc2` with
   `v2.1.0rc1` a draft, it names the command that deletes the draft and
   keeps its tag, `gh release delete v2.1.0rc1 -R LS-Instruments/op-mcp`
   (it asks to confirm), or says to wait while a Release run on it is in
   progress); and
   an `rc/2.1.0rc1` branch left on GitHub (it holds another commit: publish
   that one from the checkout that prepared it, or prepare the next number;
   it offers deleting that branch only once nothing uses it, never while a
   dry run of it is listed). It checks again that the working tree is still
   clean and `HEAD` still where it was after those lookups, then
   runs `scripts/set_version.py` and the unit tests, refuses if `HEAD` then
   moved (a commit made in the checkout meanwhile) or the working tree
   changed besides that script's files as it wrote them, makes the version
   commit of those files on a detached `HEAD` and checks it as the Release
   workflow will (a commit made meanwhile under it is refused too: its
   parent must be the base, and the branch still there; so is a switch of
   `HEAD` to a branch, on which `git commit` would make the version commit).
   It writes the prepared state to `.release/2.1.0rc1/state.json` and the
   notes' draft, from `scripts/release_candidate_notes.md`, to
   `.release/2.1.0rc1/notes.md` (both git-ignored; an existing notes file is
   kept): edit it. Then it pushes the commit to `rc/2.1.0rc1` and starts the
   dry run there (by-hand step 1, and step 2 up to the dry run: `publish`
   checks that it passed). Then it opens the candidate's test-plan issue
   (step 4 below,
   [docs/release-candidate-testing.md](docs/release-candidate-testing.md)),
   or reuses the open one, and posts on it the step-by-step guide to the
   person's part (once; `release_candidate.py guide 2.1.0rc1 --post` posts
   it again); if it can't, it says what is left to do. Two open issues with
   the plan's title stop that step and the guide. Closing the extra one
   settles `prepare`'s search only: `guide` and `test --post` search closed
   issues too, so name the plan for them with `--issue N` (`guide 2.1.0rc1
   --post --issue N`). A failure or an interruption (Ctrl-C) before that
   push undoes the version and says so: the checkout is back at its `main`
   commit, on its branch if it was on one, without the version or its state
   (a version commit already made is left on no branch, named; one made on a
   branch `HEAD` was switched to meanwhile stays there, and it names the
   commands that take it off that branch). It restores only
   `scripts/set_version.py`'s files still as that script wrote them, and
   names every other change it leaves in place, such as an edit saved
   meanwhile; a versioned file edited after that script wrote it still holds
   the version, and it says so, even when the undo itself fails: take the
   version out before committing it. (Only more mentions of the version than
   the file had count: an example of it in `README.md` doesn't.) If `HEAD`
   moved meanwhile, it leaves the checkout there, restores nothing of the
   base over it and undoes that script's edits still uncommitted against
   `HEAD`; it names the commits made since the base, and the versioned files
   they made hold the version (a `git commit -a` takes them): take it out of
   those by hand. Its unit tests install the version in the checkout's
   `.venv`: an undo after them runs `uv sync --locked --inexact` to put it
   back (or names that command, when the undo left a versioned file
   holding the version or the sync failed). From the push on, the commit
   stays prepared, and an interruption names the steps that remain; once
   you leave the version commit, run `uv sync --locked --inexact` yourself.
2. **Publish** (a maintainer only, at a terminal), once the dry run has
   passed, in the same checkout as `prepare` (it reads
   `.release/2.1.0rc1/state.json`, and refuses without it), at the prepared
   commit:

   ```bash
   uv run --no-project scripts/release_candidate.py publish 2.1.0rc1
   ```

   It checks that the working tree is clean; that `HEAD` is the prepared
   commit, still its parent plus its version; that the latest dry run on it
   passed; that neither the tag nor a release `v2.1.0rc1` exists, nor a
   higher candidate's tag, nor the final `v2.1.0`; that `main` has no
   releasable change since the base (the rule of the release pull request's
   check, above); and that the notes exist, without the draft's placeholders.
   If `rc/2.1.0rc1` holds another commit, another checkout prepared the same
   number: it says not to delete that branch while anything may use it
   (publish that candidate from its checkout, or prepare the next number).
   It then shows the commands and the notes, asks you to type the version,
   checks everything again (the notes too), and runs by-hand step 3: the
   tag, its push, the draft prerelease, with the notes as shown (copied to
   `.release/2.1.0rc1/notes.published.md`), and the Release workflow on the
   tag. Anything but the version stops it, and nothing changes. A failure
   before the tag push changes nothing public. After it, a step that failed
   may have happened all the same (gh can exit with an error once GitHub has
   taken the request), and so may one interrupted (Ctrl-C): the script names
   the commands that remain, and how to check first whether the release
   exists (`gh release view`) or a run started (`gh run list`). Run a step
   only if it didn't happen: a second run on the tag would publish it too.
   Running `publish` again makes that check itself: if GitHub has the tag on
   the prepared commit, it refuses and names what remains of it (the release,
   the workflow run, or re-running the failed jobs of its run), rather than a
   new number. It starts no second run while one on the tag is in progress,
   or when it can't list the runs, and once a higher candidate or the final
   exists it says to leave the tag without a release: to cancel a run on the
   tag still in progress, which would publish the candidate after them, then
   to delete its draft; if it can't read which commit GitHub's tag is on, it
   says what to do for either commit, in the same order, after looking up
   the tag's release: a published one leaves nothing to do or delete, and
   one it can't look up is deleted only if it shows as a draft. It prints the
   run's URL and, while `rc/2.1.0rc1` still holds the published commit, the
   command that deletes it, with a lease: the push refuses once another
   checkout has put its commit there.
3. **Test it** (an agent or anyone with a clone), once the Release
   workflow's run on the tag has passed: the machine part with one command,
   which posts its report on the test plan, then the person's part with the
   guide `prepare` posted (by-hand step 4 below,
   [docs/release-candidate-testing.md](docs/release-candidate-testing.md)):

   ```bash
   uv run --no-project scripts/release_candidate.py test 2.1.0rc1 --post
   ```

   It only reads what was published and runs local tools and containers;
   it never tags, pushes or publishes. Then the final release: by-hand
   step 5 below.

**By hand**, the fallback when the script can't be used, the same steps
for `2.1.0rc1` (pushes name the repository's URL, so they never go to
another remote, and pass `--no-follow-tags`, so that a `push.followTags`
setting can't send other local tags with them, and `--no-signed`, since GitHub
takes no signed pushes and a `push.gpgSign` setting would fail them;
`--no-sign` keeps the tag lightweight under `tag.gpgSign`):

1. **The version commit,** from the `main` commit to test:

   ```bash
   git switch --detach <main commit>
   uv run --no-project scripts/set_version.py 2.1.0rc1
   uv run --locked pytest
   git commit -m "chore: 2.1.0rc1" -- pyproject.toml uv.lock README.md \
     plugins/op-mcp/.claude-plugin/plugin.json plugins/op-mcp/constraints.txt \
     plugins/op-mcp/skills/openproject-project-management/SKILL.md
   ```

2. **Dry run it** on a branch (recommended: a mistake there costs a branch,
   not a candidate number):

   ```bash
   git push --no-follow-tags --no-signed https://github.com/LS-Instruments/op-mcp.git HEAD:refs/heads/rc/2.1.0rc1
   gh workflow run release.yml --ref rc/2.1.0rc1 -R LS-Instruments/op-mcp
   ```

   Wait for the run to finish: its jobs read the branch, so deleting it
   earlier fails the run.

   ```bash
   gh run list --workflow release.yml --branch rc/2.1.0rc1 -R LS-Instruments/op-mcp
   gh run watch <run id> --exit-status -R LS-Instruments/op-mcp
   ```

   When it has passed, delete the branch:

   ```bash
   git push --no-follow-tags --no-signed https://github.com/LS-Instruments/op-mcp.git --delete rc/2.1.0rc1
   ```

3. **Tag it, draft its release, publish it.** The notes say what changed
   since the last release and what to test, and that Claude Code needs
   `MCP_PROTOCOL_NEGOTIATION=auto` (below). Write them to `notes.md` from
   `scripts/release_candidate_notes.md`, the template `release_candidate.py
   prepare` fills in, replacing its placeholders by hand: `$version`
   (2.1.0rc1), `$final` (2.1.0), `$tag` (v2.1.0rc1), `$last` (the last
   release's tag, from `.release-please-manifest.json`), `$python`
   (`.python-version`) and `$changes` (the releasable commits since `$last`):

   ```bash
   git tag --no-sign v2.1.0rc1
   git push --no-follow-tags --no-signed https://github.com/LS-Instruments/op-mcp.git refs/tags/v2.1.0rc1
   gh release create v2.1.0rc1 --verify-tag --draft --prerelease \
     --title v2.1.0rc1 --notes-file notes.md -R LS-Instruments/op-mcp
   gh workflow run release.yml --ref v2.1.0rc1 -R LS-Instruments/op-mcp
   ```

   This is the recovery path of step 6 above: a run on a tag publishes only
   a draft. If the run refuses the candidate, delete its draft (release-please
   reads the releases) and make the next number: above every candidate of the
   same final tagged already, which the refusal names (the run refuses
   `2.1.0rc1` once `v2.1.0rc2` exists, a dry run on the branch too).

4. **Test it** with the release-candidate test plan,
   [docs/release-candidate-testing.md](docs/release-candidate-testing.md):
   `prepare` opens its tracking issue from the template (#515) and posts the
   step-by-step guide to the person's part on it, and the results are
   recorded there. The machine part is one command,
   `uv run --no-project scripts/release_candidate.py test 2.1.0rc1 --post`
   (the publication, the tools against the published package, the agent
   evals, each install method and the upgrade; #566). Every candidate,
   whoever prepares it runs that command and makes sure the guide is posted.
   Together they cover what follows, in Claude Desktop, Claude Code and
   claude.ai:
   - **Claude Code:** start it as `MCP_PROTOCOL_NEGOTIATION=auto claude`;
     without it, Claude Code can skip asking a stdio server about a newer
     protocol revision for up to seven days (ADR 0001). The server:
     `claude mcp add openproject-rc -e OPENPROJECT_URL=… -e OPENPROJECT_API_KEY=… -- uvx --python 3.14 op-mcp==2.1.0rc1`.
     The plugin: remove the `LS-Instruments/op-mcp@release` marketplace
     (`/plugin marketplace remove op-mcp`; one marketplace per name), then
     `/plugin marketplace add LS-Instruments/op-mcp@v2.1.0rc1`; add the
     `@release` one back afterwards.
   - **Claude Desktop and Cowork, the extension**, end to end on Windows 11
     and, in the full guide, with a smoke test on macOS (#631), with the [client check](docs/client-check.md) (its set-up; its prompts
     and results template are in the guide; #374): install
     `https://github.com/LS-Instruments/op-mcp/releases/download/v2.1.0rc1/op-mcp.mcpb`
     as the README says, with and without a uv of your own, in Chat and in
     Cowork; check the Python and its patch release it runs (Desktop's log),
     an update over the last release's extension, a manual entry next to it,
     the settings' dialog and where they are changed
     ([docs/manual-testing.md](docs/manual-testing.md)). Remove the
     extension again before testing the manual configuration.
   - **Claude Desktop, configured by hand:**
     `"args": ["--python", "3.14", "op-mcp==2.1.0rc1"]`.
   - **claude.ai:** the image `ghcr.io/ls-instruments/op-mcp:2.1.0rc1`,
     served where claude.ai can reach it, and the skill zip from
     `https://github.com/LS-Instruments/op-mcp/releases/download/v2.1.0rc1/openproject-project-management.zip`.
   - **The attestations,** of the image and of the extension: as in the
     README, with `--source-ref refs/tags/v2.1.0rc1`.
   - **The skill checks,** if the release changes the skill: the agent evals
     and the skill acceptance test, from a checkout of `v2.1.0rc1` ("The
     skill checks", above).

5. **Then the final release:** re-run the release pull request's Release
   workflow, then merge it (step 5 above). If `main` gained a releasable
   change since the candidate's base, make `rc2` from the new `main` and test
   again.

## Repository settings

ADR 0001 (section 6, item 5) sets how the repository is hardened (#272).
These are the settings as configured; a repository admin changes them, and
this list (and, for the rulesets, the files) should say what they are.

- **Rulesets,** defined in `.github/rulesets/` and applied with `gh api`
  (`tests/test_rulesets.py` checks them against the workflows):
  - `main.json`: no deletion or force-push; changes only through a pull
    request, merged with a merge commit; the required checks are the CI jobs
    (except *MCP conformance*, informational for now, and *Claude Desktop
    extension*, required through *Claude Desktop extension result*, #203)
    and the result jobs of the audit, integration, newest-dependencies,
    clean-install and release workflows, reported by GitHub Actions. Those
    workflows start on every pull request and skip their real jobs when
    nothing they are about changed (`changes.yml`), so their result job always
    reports; CI does the same for its extension job alone.
    Renaming a required job means changing the ruleset in the same pull
    request. Its bypass list is empty.
  - `release-tags.json`: a `v*` tag can be created (release-please does it
    with the workflow token, and maintainers push release-candidate tags)
    but never moved or deleted.
  - `release-branch.json`: the `release` branch can't be deleted and only
    moves forward (the Release workflow fast-forwards it).
  - The `badges` branch has no ruleset. It holds only `coverage.json`, the
    README's coverage badge (#198), which CI's *Coverage badge* job commits
    on every push to `main`; nothing else writes to it, and no pull request
    has it as its head.

  To apply a changed file: `gh api repos/LS-Instruments/op-mcp/rulesets`
  lists the rulesets and their IDs; then
  `gh api -X PUT repos/LS-Instruments/op-mcp/rulesets/<id> --input .github/rulesets/<file>`
  (or `-X POST repos/LS-Instruments/op-mcp/rulesets --input <file>` for a new
  one). Apply a `main.json` that adds a required check only after the pull
  request that adds the job reporting it has merged: until then no pull
  request's CI reports it, and every one of them waits for it. The ruleset
  doesn't require branches to be up to date, so each open pull request then
  needs a new CI run (*Update branch*, or merging `main` into it) to report
  the new check; re-running an old run uses its old workflow file. That
  includes the release pull request: release-please pushes it with the
  workflow token, which starts no run.
- **Actions** (Settings → Actions → General): every action must be pinned by
  a full commit SHA, and the workflow token is read-only by default (each
  workflow and job asks for what it needs in `permissions:`).
- **Security:** Dependabot alerts and
  security updates, secret scanning with push protection, and private
  vulnerability reporting, where `SECURITY.md` sends reporters.
- **Releases are immutable** (Settings → General → Releases): once
  published, a release's files and tag can't change, so a fix is always a
  new version. Drafts stay editable, which the Release workflow relies on:
  it attaches the files to the draft before publishing it.
- **The `pypi` environment** deploys only from `main` and `v*` tags (release
  candidates included), with no required reviewers. So write access bounds
  who can publish: whoever can push a `v*` tag can run the Release workflow
  on it, with that tag's own workflow file, and the workflow's checks catch
  mistakes only. Today only admins have write access. Revisit this (required
  reviewers on `pypi`, or `v*` tag creation limited to admins) before anyone
  else gets write access.
- **The MCP registry** (#705) has no setting here: it lets any workflow, in
  any repository of the organisation, publish under `io.github.LS-Instruments/`
  and never looks at the branch or the environment. So write access to any of
  them is enough to publish there; the checks in `registry.yml` catch mistakes
  only.
- **GitHub Pages** (Settings → Pages) builds from GitHub Actions: the *Pages*
  workflow deploys the landing page through the `github-pages` environment,
  which deploys only from `main` and `v*` tags (Settings → Environments; a
  release published by hand deploys from its tag). Until Pages builds from
  GitHub Actions the workflow doesn't deploy: scheduled runs skip with a
  warning, other runs fail. The About box links the page.
- **Search engines** (optional, outside the repository): the page lives
  under a path of `ls-instruments.github.io`, so crawlers never read its
  `robots.txt` and nothing announces `sitemap.xml`. Verify a Google Search
  Console URL-prefix property for <https://ls-instruments.github.io/op-mcp/>
  and submit `sitemap.xml` there; Google's HTML verification file can go in
  `landing/` (the build copies every file there, and it holds no secret).
  Google shows one favicon per host, taken from the host's home page, so
  results show a generic icon rather than `favicon.svg` unless an
  organisation site (`LS-Instruments/ls-instruments.github.io`) or a custom
  domain serves one; #346 decided against a custom domain.

## Code from others

If you bring in code someone else wrote (another fork, an upstream pull
request, a snippet with a license), credit them in [NOTICE](NOTICE) in the
same pull request, with where the code came from. Only bring in code whose
license allows it under MIT.

## Secrets

Never commit `.env`, API keys or tokens, and never paste them into issues or
pull requests. The tests use fake clients and disposable instances so that no
real key is needed.
