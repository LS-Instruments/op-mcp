# Contributing

Thanks for helping. This guide covers how changes get made here: the workflow,
the local checks, the tests, and the compatibility rules for OpenProject API
work. For what the server does and how to run it, see the [README](README.md);
for where the project is going, see [ROADMAP.md](ROADMAP.md).

This repository is maintained independently of the project it was forked from
(see [NOTICE](NOTICE)); changes are made here, not sent upstream. Contributions
are accepted under the [MIT License](LICENSE).

## Before you start

- **Start from an issue.** Every change has an issue, filed in the milestone of
  its roadmap wave ([ROADMAP.md §10](ROADMAP.md#10-tracking-on-github)). Look
  for an existing one first; if you're fixing something new, open one that
  says what's wrong and how to see it.
- **Set up once** (needs [uv](https://docs.astral.sh/uv/)):

  ```bash
  uv sync --extra dev          # Python dependencies plus pytest, ruff, mypy, pre-commit
  uv run pre-commit install    # optional: ruff check --fix and ruff format on every commit
  ```

  The unit tests need no OpenProject and no `.env`. Copy `env_example.txt` to
  `.env` only to run the server or the live tests against a real instance.

## Workflow

1. **One change per pull request.** A bug fix, a refactoring, or one new API
   resource (workstream C adds one resource per PR). Unrelated fixes you find
   on the way get their own issue and PR.
2. **Branch** from `main`, named `<type>/<issue>-<short-description>`, e.g.
   `fix/88-version-due-date` or `docs/67-contributing`.
3. **Commit** with [Conventional Commits](https://www.conventionalcommits.org/):
   `<type>(<optional scope>): <summary>`, for example
   `fix(versions): send create_version's due_date as endDate`. Types used here:
   `feat`, `fix`, `docs`, `test`, `refactor`, `chore`, `ci`, `style`, `build`.
   The summary says what changes; the body says why, and what someone reading
   the history needs to know. Each commit should pass the checks.
4. **Open the pull request** against `main` of
   `LS-Instruments/op-mcp` (from a fork if you can't push
   branches here). Use the main commit's subject as the title, and put
   `Closes #<issue>` in the description, with what changed, why, and how you
   checked it.
5. **Keep it up to date** by merging `main` into your branch. Don't rebase or
   force-push a branch others have pulled.
6. **CI must pass**: lint, format, types, unit tests on Python 3.10, 3.11 and
   3.12, the Docker image checks, and, when the PR touches `openproject_mcp/` or the dependencies, the integration
   tests against every supported OpenProject version.
7. **Pull requests are merged with a merge commit**, not squashed or rebased,
   so each commit and its message stay in the history (and
   `.git-blame-ignore-revs` keeps pointing at the right commits).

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
- CI runs the unit tests on Python 3.10, 3.11 and 3.12. Python 3.10 behaves
  differently in places (type hints, `X | None` handling), so for changes to
  tool signatures or types, also run
  `uv run --isolated --python 3.10 --extra dev pytest` (a temporary
  environment; your `.venv` stays as it is).
- If you add, rename or change a tool, its parameters or its docstring,
  regenerate the tool reference, or the test that compares it fails:
  `uv run python -m openproject_mcp.utils.tool_docs`.
- The coverage floor (`fail_under` in `pyproject.toml`) only goes up: when your
  tests raise coverage, you may raise the floor with them.

## Code layout

| Where | What |
|---|---|
| `openproject_mcp/tools/` | The MCP tools, one module per area. A tool validates its input, calls a service and the client, and formats the result. Tools never raise: errors come back as text via `format_error`. |
| `openproject_mcp/services/` | OpenProject query logic (filter JSON) as pure functions. Tools don't build filters themselves. |
| `openproject_mcp/api/` | The HTTP client: `transport.py` and one gateway per area. Typed errors in `errors.py`, typed responses in `types.py`. |
| `openproject_mcp/compat.py` | Everything that differs between OpenProject versions. |
| `openproject_mcp/utils/` | Formatting, paging, durations, the tool-reference generator. |
| `docs/tools.md` | The tool reference, generated from the registered tools. Don't edit by hand. |

Tools take flat parameters (`Annotated[..., Field(...)]`), register with
`@mcp.tool`, and are imported in order through `TOOL_MODULES` in
`openproject_mcp/server.py`, which is the order clients list them in.

## Tests

| Kind | Where | Use it for |
|---|---|---|
| Unit | `tests/test_*.py` | Tools, services and formatting. Fake the client by monkeypatching the tool module's `get_client`; a guard in `tests/conftest.py` fails any test that reaches the real client. Call a tool's coroutine as `tool.fn(...)`. |
| HTTP | `tests/test_client_http.py` and others using `aioresponses` | The client: URLs, payloads, retries, error handling. |
| Contract | `tests/contract/` | Parsing and formatting against responses recorded from real OpenProject 14–17 instances. |
| MCP end to end | `tests/test_mcp_e2e.py` | The full path through an in-memory MCP client. |
| Integration | `tests/test_integration_*.py` (marked `integration`) | Real behaviour against a disposable OpenProject in Docker. |
| Docker image | `tests/test_docker_image.py` (skipped unless `OP_MCP_IMAGE` is set) | The built image: non-root, HTTP with a healthcheck, authentication. `docker build -t op-mcp:dev . && OP_MCP_IMAGE=op-mcp:dev uv run pytest tests/test_docker_image.py`; CI builds and checks the image on every PR. |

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

## Compatibility rules for API work

The full policy is [ROADMAP.md §4a](ROADMAP.md#4a-compatibility-policy). In
short:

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
- **The tool interface** (tool and parameter names) may still change until the
  first published release. After it, changes follow semantic versioning, with
  deprecation before removal.
- **When a new OpenProject major ships,** it joins the matrices in
  `.github/workflows/integration.yml` and `record-contract-fixtures.yml`, its
  contract fixtures are recorded, and the oldest major drops out (README and
  `compat.py` included).

## Releasing

Releases are automated with [release-please](https://github.com/googleapis/release-please)
(#51) and published by `.github/workflows/release.yml` (#50): the package to
PyPI as `op-mcp`, the Docker image to GHCR as `ghcr.io/ls-instruments/op-mcp`.

**Commit messages decide the version**, so follow Conventional Commits:
`fix:` makes a patch release, `feat:` a minor one, and `feat!:` or a
`BREAKING CHANGE:` footer a major one (after the first release, a breaking
change to a tool's name, parameters or output; see #52). `security:`,
`perf:` and `build:` commits are listed too; `docs:`, `test:`, `ci:`,
`refactor:`, `style:` and `chore:` are left out of the changelog.

1. **The release pull request.** On every push to `main`, release-please
   opens or updates a pull request titled `chore: release X.Y.Z`. It bumps the
   version in `pyproject.toml` and `uv.lock` and adds the `CHANGELOG.md` entry,
   written from the commits since the last release. Edit its changelog text
   if it needs it. Its CI checks don't start by themselves (it is opened with
   the workflow's token); the release job runs them all before publishing.
2. **Merging it is the release.** release-please then tags `vX.Y.Z` and
   creates the GitHub release, and the same workflow run publishes it.
3. **Checks before publishing.** The workflow runs the tests, builds the
   wheel and sdist and installs each, and builds the image and runs
   `tests/test_docker_image.py` against it (plus an arm64 build). Only then
   does it publish to PyPI (with attestations), push the image for
   linux/amd64 and linux/arm64 (with a provenance attestation; the amd64
   image is checked again right before the push, from the same build), and
   attach the wheel and sdist to the GitHub release. If any check fails,
   nothing is published.
4. **Image tags:** a final version gets `2.1.0`, `2.1`, `2` and `latest`; a
   pre-release such as `2.1.0rc1` gets only its own version.
5. **To choose the version yourself** (the first release, a pre-release), put
   `Release-As: 2.1.0` in the body of a commit on `main`; the release pull
   request then proposes that version.
6. **If a publish job fails** (a registry outage, say), re-run the failed
   jobs from the Actions page. PyPI never accepts a version twice: once a
   version is on PyPI, a broken release is fixed with a new patch release,
   not a re-upload.

Pushing a tag by hand publishes nothing. Pull requests that change the
release setup (`release.yml`, `release-please-config.json`,
`.release-please-manifest.json`), and manual runs of the Release workflow
(Actions → Release → *Run workflow*), are dry runs: the same build and
checks, plus the release pull request release-please would open; nothing is
published.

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
