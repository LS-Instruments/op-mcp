# op-mcp (formerly openproject-mcp-server) — Modernization Roadmap

> Status: **Adopted** (2026-12-01) · Tracked on GitHub as one milestone per release, plus the
> [op-mcp roadmap](https://github.com/orgs/LS-Instruments/projects/1) project (see §7 and §10) · Author:
> architecture review (LS Instruments fork) · Context: the project is an independently-maintained
> ("sail-alone") fork with a mandate to modernize to best-practice architecture. Breaking changes to
> our own tool interface are allowed **until the first release** (Wave 3); OpenProject servers are
> supported across the **last four major versions** (§4a).

This roadmap is grounded in a four-part audit of the *current* code (architecture, testing, API
coverage, distribution & documentation), not on assumptions. Where the audits found something that
contradicts folklore about the repo, the finding wins.

---

## 1. North Star

Moved to [ENGINEERING.md](ENGINEERING.md#purpose): what the project is for and its architecture.

## 2. How to read this

Five workstreams (A–E). Work is sequenced into **waves** (§4) by dependency and risk, not by
workstream — because the "break things" refactors (Workstream A) are only safe *after* a test safety
net exists (Workstream B). Each workstream has a Definition of Done (§5) and a prioritized backlog
(§6). §7 lists the immediate next actions; §8 lists things we will deliberately **not** build.

## 3. Current-state scorecard

| Pillar | Grade | One-line assessment |
|---|---|---|
| **A. Architecture** | **D+** | Works and is better than the legacy monolith, but a 1,701-line god-object client, an **unenforced-auth security hole**, session-per-request, an import-time global (no DI), a split input-model convention, and 3.2k lines of dead shadow code. |
| **B. Testing & CI** | **D** | Good pockets of unit tests, but **no CI at all**, ~15–20% coverage (unmeasured), half the tests aren't even pytest-collected, and the only integration tests need a live instance + secrets. |
| **C. API coverage** | **B–** | Broad already (72 tools across most core domains), but missing the *correctness enablers* (WP schema/`form`/`available_*`, watchers) and high-value reads (queries, notifications). |
| **D. Distribution** | **F** | **Not installable** — no console entry point, `src` package layout, entrypoints not in the wheel, version 1.0.0-vs-2.0.0 split, root-running stdio Docker image, no publish, no tags. |
| **E. Documentation** | **D** | README exists but its tool catalog is materially wrong (claims 40, reality 71; a *phantom* documented tool; dead links); **no `LICENSE` file**; no contributor/architecture/changelog docs. |

*Progress since the audit (2026-12-01):* CI runs the unit tests on every PR (#23, coverage baseline
18%); `get_work_package`, full project listing and work-package move/allowed-values landed via #20;
list truncation and paging fixes via #21.

**Cross-cutting root cause:** too much is **hand-maintained and has drifted** — the tool catalog, the
version string, `requirements.txt`, the docs. The highest-leverage theme across D and E is
**automation & single-source-of-truth**.

## 4. Guiding principles

Moved to [ENGINEERING.md](ENGINEERING.md#principles).

## 4a. Compatibility policy

Moved to [docs/versioning.md](docs/versioning.md): supported OpenProject versions and semantic versioning of the tool interface.

## 5. Definitions of Done (per workstream)

Moved to [ENGINEERING.md](ENGINEERING.md#quality-bar), as the quality bar every change keeps.

## 6. Workstream backlogs (prioritized)

### A. Architecture & code quality
| Pri | Initiative | Evidence / notes |
|---|---|---|
| **P0/Sec** | Fix the **auth hole**: enforce `APIKeyAuth` on the HTTP/SSE transports (FastMCP `auth=`/middleware) **or** remove `auth.py` and stop logging "API Keys loaded". Today it accepts all callers. | `openproject-mcp-http.py`, `src/auth.py` (zero call sites) |
| **P0** | **Correctness:** never default `lockVersion` to 0 after a *failed* fetch (5× bare `except:`); add 409-conflict retry to read-modify-write updates. Lost-update risk for concurrent edits. | `client.py:845,1014,1078,1102,1248`, `update_work_package` |
| **P0** | Delete the **3,213-line legacy monolith** and runtime-dead `as_model`; drop the `get_work_package_children` back-compat alias. | `openproject-mcp.legacy.py`, `utils/inputs.py:45`, `client.py:1164` |
| **P1** | **Pooled HTTP client:** one long-lived session (migrate to `httpx.AsyncClient`), collapse the 3 duplicated request bodies, add lifecycle/`aclose()`. Kills per-request TLS handshakes. | `client.py:82-88, 1496-1502, 1600-1606` |
| **P1** | **Typed config + DI:** `pydantic-settings` `Settings`, `SecretStr` for the key, injected client/context instead of the import-time global + `get_client()` service-locator (also unblocks unit testing). | `server.py:30-60` |
| **P1** | **Break up the god-object:** split 57 methods into per-domain resource gateways over a transport core; extract the 16× `_embedded` guard into `normalize_collection()`; move `_format_error_message` out of transport. | `client.py` (1,701 LOC / 57 methods) |
| **P1** | **Unify input models:** standardize on flat `Annotated` params for *all* tools (recommended, per the documented rationale) or convert `work_packages.py` back — pick one; delete `CoercibleModel` only after client-compat is re-verified. | `work_packages.py:16-20` vs 8 other modules |
| **P2** | **Service/domain layer:** move filter-JSON & payload/`_links` construction out of tools *and* client into `src/services/*`; tools become validate→call→format adapters. | filter-building smeared across tools + client |
| **P2** | **Exception taxonomy:** `OpenProjectError → Auth/NotFound/Conflict/Transport`, mapped from status once; typed responses (`TypedDict`/models) instead of `Dict`. | `client.py:121,129-146` |
| **P2** | Adopt **`ruff`** (replace flake8) + **`mypy --strict`**; fix metadata drift (version, author, `py38`→`py310`). | `pyproject.toml` |

### B. Testing & CI
| Pri | Initiative |
|---|---|
| **P0** | Stand up **GitHub Actions CI** (push/PR): ruff + black `--check` + mypy + `pytest` + coverage on a 3.10/3.11/3.12 matrix. Nothing is enforced today. |
| **P0** | Add **coverage measurement** (`pytest-cov`); publish the honest baseline; set a floor to stop backsliding. |
| **P0** | Fix dead static-analysis config (flake8 in `pyproject` is silently ignored; black `py38`); add **pre-commit**. |
| **P1** | **Migrate the 8 root `test_*.py` scripts into `tests/`** as real pytest (`assert`-based); delete manual PASS/FAIL harnesses & brittle count/docs assertions (`test_tools.py` currently always exits 0). |
| **P1** | **Unit-test `client.py`** — `_request()` retry/error-hints/auth/proxy/SSL + top methods (mocked aiohttp). Biggest untested surface. Backfill `formatting.py`, `report_formatter.py`, `weekly_reports.py`, `auth.py`, and the `format_error` path of every tool ("tools never raise" tripwire). |
| **P1** | **Hermetic integration tier:** testcontainers locally + a GH Actions **service-container** OpenProject; retarget the 3 existing smokes at the ephemeral URL; run nightly/on-label (`@pytest.mark.integration`). *(Note: the ephemeral-Docker harness currently exists only as throwaway scratchpad scripts — it is not in the repo.)* |
| **P2** | **Contract tests** with frozen OP HAL fixtures (WP, collection, the 422 `PropertyIsReadOnly` the code special-cases). A few **MCP-protocol e2e** via in-memory `fastmcp.Client`. Ratchet coverage up *(done: the enforced floor is `fail_under` in `pyproject.toml`, and it only goes up; see [CONTRIBUTING.md](CONTRIBUTING.md#checks-to-run-locally))*. |

### C. OpenProject API coverage (one resource per PR)
| Pri | Gap | Value | Feasibility |
|---|---|---|---|
| **P0** | Register **`get_work_package`** tool (client method already exists; no tool wraps it — and the README documents it as if it exists). | High | Confirmed |
| **P0** | WP **`schema` / `form` / `available_*`** (assignees, watchers, statuses/transitions, versions, relation candidates) — the biggest enabler of *correct* agentic writes (stop guessing IDs). | High | Confirmed |
| **P0** | **Watchers** — list/add/remove on a WP. | High | Confirmed |
| **P1** | **Queries** (saved filters) list/get/execute · **Notifications** list + mark-read · **Custom-field discovery** via `/schemas` · **Categories** CRUD · **Versions** full CRUD (add get/update/delete) · comment **edit/delete**. | High | Confirmed |
| **P2** | **Groups + principals** search · project **copy/archive** · **custom actions** execute · **documents** read · **budgets** read · **users** admin CRUD · **views**. | Med | Copy/archive & cost = **verify** |
| **P3** | Boards/Grids · file links & storages · **meetings (verify — not in v3 index)** · config/help-texts. | Low | mixed |
| **—** | **Do NOT scope:** wiki page *content* (read-only metadata only) · **story points** (no first-class field; custom-field-only). | — | **Not-in-API** |

### D. Distribution & release
| Pri | Initiative |
|---|---|
| **P0** | ~~**Make it installable:**~~ **Done (#48):** the `op-mcp` distribution and command, the `openproject_mcp` package, one CLI with `--transport`. Originally: rename to an importable package `openproject_mcp/`; add `[project.scripts]` `op-mcp = "openproject_mcp.cli:main"`; **collapse the 3 entrypoints into one CLI with `--transport {stdio,http,sse}`**. Unblocks `uvx op-mcp` + clean MCP config. |
| **P0** | **Single-source the version** (kill 1.0.0-vs-2.0.0); fill real authors + `[project.urls]`. |
| **P1** | ~~**Rewrite the Dockerfile:**~~ **Done (#49):** multi-stage uv build from `uv.lock` on pinned `python:3.12.16-slim-trixie`, non-root UID 10001, `op-mcp --transport http` with `EXPOSE 8000` and a `HEALTHCHECK` on `GET /health`; CI builds and checks the image. Originally: multi-stage `uv` build, pinned `python:3.12-slim`, non-root `USER`, **HTTP** CMD + `EXPOSE` + `HEALTHCHECK /health`, install from lockfile. |
| **P1** | ~~**Release pipeline:**~~ **Done (#50, #51):** `.github/workflows/release.yml`, started by merging release-please's release pull request: tests, wheel + sdist checks, image checks, then PyPI (Trusted Publishing, attestations) and GHCR (amd64 + arm64, provenance). Originally: GH Actions on tag → build wheel → publish to **PyPI (OIDC/Trusted Publishing)** + push image to **GHCR**. |
| **P2** | ~~Adopt release-please~~ **Done (#51):** release-please opens the release pull request (version in `pyproject.toml` + `uv.lock`, `CHANGELOG.md`) from Conventional Commits; merging it tags and publishes through `release.yml`; `requirements.txt` removed. Originally: Adopt **release-please / python-semantic-release** (Conventional Commits already in use) → auto tags + CHANGELOG; retire hand-maintained `requirements.txt` in favor of the lockfile. |

### E. Documentation
| Pri | Initiative |
|---|---|
| **P0** | ~~Ship the **`LICENSE`** (+ `NOTICE`)~~ **Done (#8):** shipped after LS Instruments approved option A of the licensing risk memo (rely on the declared MIT; maintain the fork independently). `NOTICE` credits the upstream authors and contributors. |
| **P0** | **Auto-generate the tool catalog** from the registered `@mcp.tool` set — permanently fixes the undercount (40→71), ~15 undocumented tools, the *phantom* `get_work_package`, and the broken numbering. Repoint/remove the 4 dead README links + the upstream MseeP badge; fix stale `black openproject-mcp.py` commands. |
| **P2** | **mkdocs-material** site (architecture, deployment, auth/security, auto-generated tool + client reference) on GH Pages; add **CONTRIBUTING.md** (from the workflow) + auto-fed **CHANGELOG.md**. |
| **P3** | i18n structure (canonical English `docs/`, translations under `docs/vi/`). |

## 7. Release plan

Planned releases, one milestone each. Semantic versioning (§4a) decides where an issue goes: fixes
go to the next patch release, new tools and parameters to the next minor one, and breaking changes
(rare, see §4a) to a major one. The [op-mcp roadmap](https://github.com/orgs/LS-Instruments/projects/1)
project shows the same plan as a timeline.

| Release | Theme | Milestone | Status |
|---|---|---|---|
| 1.0.0 | First public release; tool interface frozen (waves 0–3b below) | [Wave 3](https://github.com/LS-Instruments/op-mcp/milestone/4), [Wave 3b](https://github.com/LS-Instruments/op-mcp/milestone/7) | released 2026-12-02 |
| 1.0.1 | Fixes from the first production test | [1.0.1](https://github.com/LS-Instruments/op-mcp/milestone/8) | released 2026-12-02 |
| 1.0.2 | Polish from the end-to-end runs | [1.0.2](https://github.com/LS-Instruments/op-mcp/milestone/10) | planned |
| 1.1.0 | The `openproject-project-management` Claude skill; README and docs clean-up | [1.1.0](https://github.com/LS-Instruments/op-mcp/milestone/9) | planned |
| 1.2.0 | API expansion I (§6C, P0/P1); the docs site rides along (§6E) | [1.2.0](https://github.com/LS-Instruments/op-mcp/milestone/11) | planned |
| 1.3.0 | API expansion II (§6C, P2) | [1.3.0](https://github.com/LS-Instruments/op-mcp/milestone/12) | planned |

An issue with no milestone is backlog: not planned for a release yet.

### History: the waves that led to 1.0.0

Until the first release the plan was sequenced in waves, each a milestone (now closed). They are kept
here as the record of how the codebase got to 1.0.0. Waves 4 and 5 did not run as waves: their issues
moved to the 1.2.0 and 1.3.0 releases above.

**Wave 0 — Stabilize the floor (fast; critical + safety net).**
CI scaffold + coverage baseline + ruff/mypy/pre-commit (B-P0); fix the **auth hole** and the
**lockVersion lost-update** risk (A-P0); delete the legacy monolith + dead code (A-P0);
single-source version + metadata (D-P0); ship **LICENSE** once the memo is signed (E-P0, done in #8);
auto-generate the tool catalog + fix README links (E-P0); register **`get_work_package`** (C-P0).
*Exit criterion: every PR runs lint+types+tests+coverage in CI.*

**Wave 1 — Build the net wider (incl. compatibility), then re-architect (highest risk).**
First extend tests: hermetic integration harness and the **OpenProject 14–17 matrix** +
characterization tests of current behavior + `client.py` unit coverage (B-P1). Add **version detection
and the compat module**, and fix the pre-17 differences the matrix finds. *Then*, behind that net:
pooled `httpx` client, typed settings/DI, split the god-object into gateways, unify input models,
exception taxonomy (A-P1). Migrate the root test scripts as you touch each module (B-P1).

**Wave 2 — Service layer & typing polish.**
`src/services/*`, typed responses, ruff/mypy-strict clean, contract + a few MCP e2e tests (A-P2, B-P2).

**Wave 3 — Distribution and first release.**
`op-mcp` CLI + package rename, Dockerfile rewrite, PyPI+GHCR publish pipeline, semantic-release (D).
The first published release freezes the tool interface under semantic versioning (§4a).

**Wave 4 — API expansion (continuous, value-ordered).**
C-P0 (schema/`available_*`, watchers) → C-P1 (queries, notifications, CF discovery, categories,
versions CRUD, comment edit/delete) → C-P2. One resource per PR, each unit-tested and green on the
version matrix, with its minimum OpenProject version recorded.

**Wave 5 — Docs site.**
mkdocs-material, CONTRIBUTING, CHANGELOG, i18n (E-P2/P3).

*Waves 3–5 can run partly in parallel with Wave 4 once Wave 2 lands.*

## 8. Explicitly out of scope (so we don't promise the impossible)
- **Wiki page content** write/read of body — OpenProject v3 exposes wiki as read-only metadata only (confirmed by prior spike).
- **Story points** as a first-class field — not exposed via API v3 (custom-field-only, if configured).
- **Meetings / boards / cost-entry write / project archive** — feasibility **unverified**; smoke-test against the live instance before scoping.

## 9. Housekeeping items already known (fold into the above)
- `report_formatter.py:66` `float("PT4H")` crash — same ISO-8601 duration bug as list-time-entries; reuse `_hours_to_float` (→ B-P1 backfill + a shared util).
- `pyproject.toml` `fastmcp>=2.0.0` is **uncapped** (main); should be `<3` like `requirements.txt` (→ A-P2 metadata / D).

---

## 10. Tracking on GitHub

- **Milestones are releases** (§7). Every issue is in exactly one release milestone, or in none
  (backlog). Issues for later releases are refined (scope, details) when their release comes up.
- **The [op-mcp roadmap](https://github.com/orgs/LS-Instruments/projects/1) project** holds every
  open issue, with views for the release timeline (roadmap layout, grouped by milestone), a board by
  status, and a table. Its *Start date* and *Target date* fields place an issue on the timeline.
- **Labels:** `theme:*` for themes that span releases (`theme:api-expansion`, `theme:skill`,
  `theme:docs-site`). `area:architecture`, `area:testing`, `area:api`, `area:distribution` and
  `area:docs` match workstreams A–E (§6). `area:compat` is for version compatibility, and `P0`–`P2`
  for priority.

This document holds the *why* and the sequencing. The milestones and the project hold the *what*
and the status. New work goes in as an issue in the right release milestone; when it changes the
plan, update §7 too.
