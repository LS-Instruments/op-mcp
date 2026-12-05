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

## Before you start

- **Start from an issue.** Every change has an issue. Look for an existing
  one first; if you're fixing something new, open one that says what's wrong
  and how to see it.
- **The plan is on GitHub.** There's no plan document: the issues, the
  [release milestones](https://github.com/LS-Instruments/op-mcp/milestones) and the
  [op-mcp roadmap](https://github.com/orgs/LS-Instruments/projects/1) project are the plan.
  - **Milestones are releases.** Each one's description states the release's
    theme. An issue is in exactly one release milestone, or in none.
  - **No milestone means backlog:** not planned for a release yet. Label it
    `backlog`, and remove the label when the issue gets a release milestone.
  - **Pick the release by [semantic versioning](docs/versioning.md):**
    - fixes go to the next release: a patch milestone if one is open,
      otherwise the next minor one;
    - new tools and parameters go to the next minor one;
    - breaking changes (rare) go to a major one.
  - **Issues for later releases are refined** (scope, details) when their
    release comes up. When a release's scope changes, update its milestone's
    description.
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

  The unit tests need no OpenProject and no `.env`. Copy `env_example.txt` to
  `.env` only to run the server or the live tests against a real instance.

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
   The summary says what changes; the body says why, and what someone reading
   the history needs to know. Each commit should pass the checks.
4. **Open the pull request** against `main` of
   `LS-Instruments/op-mcp` (from a fork if you can't push
   branches here). Use the main commit's subject as the title, and put
   `Closes #<issue>` in the description, with what changed, why, and how you
   checked it.
5. **Keep it up to date** by merging `main` into your branch. Don't rebase or
   force-push a branch others have pulled.
6. **CI must pass**: lint, format, types, unit tests, the Docker image checks,
   and, when the PR touches `openproject_mcp/` or the dependencies, the
   integration tests against every supported OpenProject version. When it
   changes the dependencies or the supported Python, the clean-install test
   on Windows, macOS and Linux runs too.
7. **Pull requests are merged with a merge commit**, not squashed or rebased,
   so each commit and its message stay in the history (and
   `.git-blame-ignore-revs` keeps pointing at the right commits). The merge
   commit's message should be just "Merge pull request #N from ..." with no
   body, because release-please reads a pull request title in the merge commit
   as a second commit and lists the change twice in the changelog. GitHub has
   no setting for that (its *Default message* puts the title in the body), so
   empty the body when merging: `gh pr merge N --merge --body ""`, or on the
   website clear the description box under the commit title before confirming.

## Checks to run locally

The same as CI:

```bash
uv run ruff format .                 # format; CI fails on unformatted code
uv run ruff check .                  # lint (rules in pyproject.toml)
uv run mypy                          # strict type check of openproject_mcp/
uv run pytest --cov=openproject_mcp              # unit tests; fails below the coverage floor
```

- Integration tests are skipped unless you ask for them (see below), so the
  plain `pytest` run needs no network and no OpenProject.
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

- The coverage floor (`fail_under` in `pyproject.toml`) only goes up: when your
  tests raise coverage, you may raise the floor with them. To see what one
  module's tests leave uncovered, measure only that module and skip the floor
  (it applies to the full run):

  ```bash
  uv run pytest -q -m "not integration" tests/test_cov_versions.py \
    --cov=openproject_mcp.tools.versions --cov=openproject_mcp.api.versions \
    --cov-report=term-missing --cov-fail-under=0
  ```

- Report a check as passing only if you ran it.

## Code layout

| Where | What |
|---|---|
| `openproject_mcp/tools/` | The MCP tools, one module per area. A tool validates its input, calls a service and the client, and formats the result. A tool that fails raises a `ToolError` (see [Compatibility rules](#compatibility-rules-for-api-work)); it never returns an error as text. |
| `openproject_mcp/services/` | OpenProject query logic (filter JSON) as pure functions. Tools don't build filters themselves. |
| `openproject_mcp/api/` | The HTTP client: `transport.py` and one gateway per area. Typed errors in `errors.py`, typed responses in `types.py`. |
| `openproject_mcp/tool_errors.py` | How tools fail: `tool_error(...)`, `invalid_input(...)` and `failure(...)` build the `ToolError` with its fixed category. |
| `openproject_mcp/params.py` | Shared parameter types (`IdList`, `NameList` for sets of IDs or names) and the tool annotations `READ_ONLY`, `ADDITIVE`, `DESTRUCTIVE`. |
| `openproject_mcp/compat.py` | Everything that differs between OpenProject versions. |
| `openproject_mcp/utils/` | Formatting, paging, durations, the generators of the two references below. |
| `docs/tools.md` | The tool reference, generated from the registered tools. Don't edit by hand. |
| `docs/compatibility.md` | The OpenProject version table, generated from the code and the recorded API specs. Don't edit by hand. |

Tools take flat parameters (`Annotated[..., Field(description=...)]`),
register with `@mcp.tool(output_schema=None, annotations=...)`, and are
imported in order through `TOOL_MODULES` in `openproject_mcp/server.py`,
which is the order clients list them in. A new area module goes into
`TOOL_MODULES` and gets a section title in `SECTIONS`
(`openproject_mcp/utils/tool_docs.py`). An experimental tool carries the
`experimental` tag and a description that starts with "Experimental"
(`tests/test_tool_contract.py` checks both).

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
`claude plugin validate --strict` on them.

## Tests

| Kind | Where | Use it for |
|---|---|---|
| Unit | `tests/test_*.py` | Tools, services and formatting. Fake the client by monkeypatching the tool module's `get_client`; a guard in `tests/conftest.py` fails any test that reaches the real client. Call a tool's coroutine as `tool.fn(...)`. |
| HTTP | `tests/test_client_http.py` and others using `aioresponses` | The client: URLs, payloads, retries, error handling. |
| Contract | `tests/contract/` | Parsing and formatting against responses recorded from real OpenProject 14–17 instances. |
| MCP end to end | `tests/test_mcp_e2e.py` | The full path through an in-memory MCP client. |
| Integration | `tests/test_integration_*.py` (marked `integration`) | Real behaviour against a disposable OpenProject in Docker. |
| Docker image | `tests/test_docker_image.py` (skipped unless `OP_MCP_IMAGE` is set) | The built image: non-root, HTTP with a healthcheck, authentication. `docker build -t op-mcp:dev . && OP_MCP_IMAGE=op-mcp:dev uv run pytest tests/test_docker_image.py`; CI builds and checks the image on every PR. |

**Writing unit tests.** Read an existing test for the same area first (for
example `tests/test_cov_versions.py`) and follow its style.

- **Files:** `tests/test_<area>.py` or `tests/test_cov_<area>.py` per tool
  area or module. `tests/test_characterization.py` pins the output of the
  main tools: change it only on purpose, when the output is meant to change.
- **Fake the client** in the tool module:
  `monkeypatch.setattr(<tool module>, "get_client", lambda: fake)`, where the
  fake has only the methods the tool calls. The guard client in
  `tests/conftest.py` fails any test that forgets and reaches the real one.
- **Call the tool's coroutine** as `await <module>.<tool>.fn(...)`. Async
  tests need no marker (`asyncio_mode = "auto"`). `tool.fn(...)` skips the
  parameter validation; check limits with `validate_args` from
  `tests/tool_args.py`.
- **Errors:** a failing tool raises a `ToolError` whose message starts with
  its category. Have the fake raise a typed error
  (`OpenProjectAPIError(status, message)` from `openproject_mcp.api.errors`
  returns the subclass for the status) and match the category and the text:

  ```python
  from fastmcp.exceptions import ToolError

  with pytest.raises(ToolError, match=r"^Not found: Failed to list versions"):
      await versions.list_versions.fn(project_id=1)
  ```

- **Gateways** (`openproject_mcp/api/`): HTTP-level tests with
  `aioresponses`, as in `tests/test_client_http.py`. **Services:** test the
  filter JSON they build, as in `tests/test_services.py`. Realistic HAL
  resources are in `tests/fixtures/hal.py`.

**Manual tests in an MCP client.** [docs/manual-testing.md](docs/manual-testing.md)
has prompts to try in Claude Desktop or Claude Code against a real instance,
with the expected answers and the edge cases (ENGINEERING.md, "Engineering
practices" 5).

Run the integration tests locally with Docker (see the
[README](README.md#integration-tests-against-a-disposable-openproject) for more
options):

```bash
OPENPROJECT_DOCKER=1 uv run pytest -m integration -v
OPENPROJECT_DOCKER=1 OPENPROJECT_DOCKER_IMAGE=openproject/openproject:14.6.3 uv run pytest -m integration -v
```

**Recorded responses.** `tests/contract/record_fixtures.py` records the
contract fixtures. When you change it, the *Record contract fixtures* workflow
records every supported version and uploads the results as artifacts. Download
them and commit the files you need under `tests/contract/fixtures/<major>/`.

## Supported Python

op-mcp supports **one Python version**, today 3.14, named in
`.python-version`. Why one, which one and when it moves are in
[ENGINEERING.md](ENGINEERING.md#python); this section is how to work with it.

- **How it moves:** change `.python-version`, then make
  `tests/test_python_version.py` pass: the README's `--python` examples, the
  Docker base image, the package classifiers, the `requires-python` floor and
  the ruff and mypy targets (`target-version`, `python_version` in
  `pyproject.toml`) follow it. Apply what ruff's pyupgrade rules then report.
  CI reads the file and needs no change. Refresh `uv.lock` with `uv lock` (it
  records `requires-python`), upgrading any locked package that has no wheel
  for the new version.
- **Checks:** CI runs everything on that version; the *Clean install*
  workflow installs the newest release from PyPI (and, on pull requests that
  change the dependencies, the pull request's wheel) on fresh Windows, macOS
  and Linux runners, as the README tells users to. Its *uv-default* jobs
  install without `--python`, on the Python uv picks by itself; they are
  informational: when that install fails, the job still passes and shows a
  warning.
- **Newest dependencies:** CI's unit tests use `uv.lock`, but a fresh
  `uvx op-mcp` resolves the newest versions `pyproject.toml` allows. The
  *Newest dependencies* workflow runs the unit tests on those too, nightly and
  on pull requests that change the dependencies, and blocks those pull
  requests when they fail. When a new release breaks only the tests (as
  aiohttp 3.14 broke aioresponses), add a shim in `tests/conftest.py` with a
  TODO to remove it, rather than an upper bound in `pyproject.toml`.

## Dependency review

Every six months, in January and July, someone reviews op-mcp's dependencies
(ENGINEERING.md, "Engineering practices" 9). The *Dependency review* workflow
opens the issue for it on 1 January and 1 July, labelled `backlog`. The day it
opens, a maintainer (or the agent working on the repository) adds it to the
op-mcp roadmap project with Status Todo, moves it to the next release
milestone and removes `backlog`. If no issue has opened by the end of the
first week of January or July, GitHub may have disabled the workflow after 60
days without activity in the repository: enable it again in the Actions tab
and run it by hand (*Run workflow*).

1. **What to check.**
   - **Python packages, direct:** the `dependencies` and the `dev` extra in
     `pyproject.toml`, as locked in `uv.lock`. The issue lists the ones with
     a newer version (`uv tree --outdated --depth 1`).
   - **Python packages, all of them:** the issue lists the known
     vulnerabilities in every package of `uv.lock`, transitive ones included
     ([pip-audit](https://pypi.org/project/pip-audit/)). To repeat it:

     ```bash
     uv export --frozen --all-extras --no-emit-project --no-hashes -o requirements.txt
     uvx --python 3.14 pip-audit --no-deps --disable-pip -r requirements.txt
     ```

   - **Python:** the version in `.python-version`, and when it reaches end
     of life. Whether to move follows ENGINEERING.md, "Python", and the *Next
     Python canary*.
   - **Docker images:** `PYTHON_IMAGE` and `UV_IMAGE` in the `Dockerfile`.
   - **GitHub Actions:** the `uses:` versions in `.github/workflows/`, and
     what GitHub has announced as deprecated (runner images, Node versions).
   - **Pinned CI tools:** release-please in `release.yml`; Claude Code and
     the Node.js it runs on (`node-version`) in `ci.yml`'s plugin job. Keep
     the ruff pin in `pyproject.toml` and its pre-commit hook in step.
   - **OpenProject:** the supported range is the last four majors
     ([docs/versioning.md](docs/versioning.md)). Check whether a new major
     has shipped, and the newest patch of each major in the test matrix.
2. **Four questions for each,** answered from the project's own sources:
   its release notes, its security policy or support table, or
   [endoflife.date](https://endoflife.date).
   - **Newer:** what is the newest version, and how far behind are we (patch,
     minor, major)?
   - **Supported:** is our version still supported, and until when?
   - **Vulnerable:** does a security advisory affect the version we use or
     ship?
   - **Move:** is there a **need** (end of life within six months, a known
     vulnerability, another dependency requires it) or an **opportunity**
     (features, fixes, simpler code, a test shim we could drop)? What would
     it cost or break?
3. **Record it in the review issue:** one row per dependency, with ours, the
   newest, supported until, move (now, next release, later, no) and why.
   Dependencies with nothing to report can share one line.
4. **Act on it.**
   - **Refresh the lock:** every review ends with a pull request that runs
     `uv lock --upgrade` (CI, *Newest dependencies* and the integration tests
     check it), so CI and the Docker image get the patch and minor releases
     the ranges in `pyproject.toml` allow, security fixes included. Updates
     that need only this refresh need no row of their own. A major version
     that an open range allows (0.x to 1.x included) still gets the four
     questions.
   - A **need** becomes an issue in the earliest release milestone that
     semantic versioning allows ("Before you start", "Pick the release").
     A known vulnerability in what op-mcp ships is fixed in a patch release.
   - An **opportunity** becomes an issue: in a release milestone, or in the
     backlog.
   - How a dependency move counts for semantic versioning:
     [docs/versioning.md](docs/versioning.md#dependencies).
   - Close the review issue when the lock is refreshed and every other move
     has an issue, linked from it.

Between reviews, a known vulnerability in a locked package needs no review:
refresh the lock in its own pull request and release a patch.

## Compatibility rules for API work

The full policy is [docs/versioning.md](docs/versioning.md). In short:

- **Supported OpenProject versions:** the last four majors, today 14–17. Every
  change must work on all of them; the integration tests run against each.
- **State the minimum version** of anything new you use from the API, in the
  pull request and, if it's newer than the oldest supported major, in the code.
- **Keep version differences in `openproject_mcp/compat.py`.** Prefer detecting what a
  server offers (its API spec, or try and fall back) over comparing version
  numbers: OpenProject only shows its version to admin API keys.
- **Features newer than the oldest supported major** (sprints need 17.3) must
  fail with a clear message on older servers (`compat.require`), not with a
  raw 400 or 404.
- **Verify on a real server before promising.** Some things that look possible
  aren't in the API; check them against the version matrix first.
- **What op-mcp doesn't cover**, because the API doesn't offer it, is listed
  under [Not covered](docs/compatibility.md#not-covered). That list is
  generated from `NOT_COVERED` in `openproject_mcp/utils/compat_docs.py`: add
  a row there when a spike shows the API can't do something.
- **The tool interface follows semantic versioning** from the first release
  (1.0.0). Removing or renaming a tool or parameter, narrowing a type or value
  set, making a parameter required, or changing how a failure is reported is a
  breaking change: mark the commit `feat!:` (or add a `BREAKING CHANGE:` footer),
  and deprecate first where you can. New tools, new optional parameters,
  widened types, descriptions and the wording or layout of text output are
  not breaking. Tools tagged `experimental` are outside this. The full list is
  in [docs/versioning.md](docs/versioning.md#the-mcp-tool-interface).
- **Failures are raised, not returned:** a tool that can't do what it was
  asked raises a `ToolError` from `openproject_mcp/tool_errors.py`, whose
  first line starts with a fixed category (`Not found:`, `Invalid input:`, ...),
  so MCP clients get an error result.
- **When a new OpenProject major ships,** it joins the matrices in
  `.github/workflows/integration.yml` and `record-contract-fixtures.yml`, its
  contract fixtures are recorded, and the oldest major drops out (README and
  `compat.py` included).

## Releasing

Releases are automated with [release-please](https://github.com/googleapis/release-please)
(#51) and published by `.github/workflows/release.yml` (#50): the package to
PyPI as `op-mcp`, the Docker image to GHCR as `ghcr.io/ls-instruments/op-mcp`,
the project-management skill as a zip on the GitHub release, and the Claude
Code plugin on the `release` branch (#185).

**Commit messages decide the version** (Conventional Commits): `feat:` bumps
the minor version, and `feat!:` or a `BREAKING CHANGE:` footer the major one
(from the first release on, a breaking change to a tool's name, parameters or
output; see #52). Every other type the changelog shows (`fix`, `security`,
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
   behind `pyproject.toml`.
2. **Its checks.** release-please opens and updates it with the workflow's
   token, so CI does not start on it by itself. Close and reopen it to run CI,
   including the clean-install test, before merging. When it is merged, the
   release run repeats the tests, the package checks and the image checks
   before publishing; lint and types run on `main` after the merge.
3. **Editing the notes.** release-please regenerates the pull request, both
   `CHANGELOG.md` and the description, whenever something releasable lands on
   `main`, and discards hand edits. To change the notes, edit both
   `CHANGELOG.md` (on the release pull request's branch) and the
   description, right before merging.
4. **Merging it is the release, and only a maintainer does it, by hand.**
   Automation and AI agents may prepare and check the release pull request but
   never merge it: a version published to PyPI can't be withdrawn or
   re-uploaded. release-please tags `vX.Y.Z` and creates
   the GitHub release as a draft. The same run then builds and checks the tag,
   publishes to PyPI (with attestations) and GHCR (linux/amd64 and
   linux/arm64, with a provenance attestation; the amd64 image is checked
   again right before the push, from the same build), attaches the wheel, the
   sdist and the skill zip (`openproject-project-management.zip`, for
   claude.ai) to the release, fast-forwards the `release` branch to the tag,
   and only then makes the release public.
5. **If a check or a publish job fails**, the release stays a draft and
   nothing is public that shouldn't be. Fix the cause, then either re-run the
   failed jobs, or run the Release workflow on the tag (Actions → Release →
   *Run workflow* → *Use workflow from* → Tags → `vX.Y.Z`). A run on a tag
   publishes only while its GitHub release is a draft, so a published version
   can't be pushed again. PyPI never accepts a file twice (the upload skips
   files already there); a broken version that reached PyPI is fixed with a
   new patch release.
6. **Image tags:** a version `2.1.0` gets `2.1.0`, `2.1`, `2` and `latest`.
   **The `release` branch** is the plugin marketplace users add
   (`LS-Instruments/op-mcp@release`): it only moves forward, to each released
   tag, so users get the plugin and skill of the server version the plugin
   pins, and only after that version is on PyPI. Only the Release workflow
   moves it. To try the plugin as it is on `main`, add the marketplace without
   the `@release`, or load a checkout with
   `claude --plugin-dir plugins/op-mcp`; until the next release its pin still
   names the last released server.
7. **To choose the version** (the first release, say), put
   `Release-As: 2.1.0` in the body of a commit on `main`; the release pull
   request then proposes that version. Pre-releases are not supported by this
   setup: release-please would turn `2.1.0rc1` into a final `2.1.0`.

Pushing a tag by hand publishes nothing. Pull requests that change the
release setup (`release.yml`, `release-please-config.json`,
`.release-please-manifest.json`), and manual runs of the Release workflow on
a branch, are dry runs: the build and checks, plus the release pull request
release-please would open from that branch; nothing is published.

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
- **GitHub environment `pypi`** (Settings → Environments; it is created on the
  first run otherwise): add yourself as a required reviewer if each PyPI
  upload should be approved by hand. If you restrict its deployment branches,
  allow `main`, where releases run.
- **Actions may create pull requests** (Settings → Actions → General →
  "Allow GitHub Actions to create and approve pull requests"): release-please
  needs it for the release pull request. It is on for this repository.
- **GHCR:** the first push creates the `op-mcp` package as private. Make it
  public in the organization's Packages → `op-mcp` → Package settings. The
  image's `org.opencontainers.image.source` label links it to this
  repository.

## Code from others

If you bring in code someone else wrote (another fork, an upstream pull
request, a snippet with a license), credit them in [NOTICE](NOTICE) in the
same pull request, with where the code came from. Only bring in code whose
license allows it under MIT.

## Secrets

Never commit `.env`, API keys or tokens, and never paste them into issues or
pull requests. The tests use fake clients and disposable instances so that no
real key is needed.
