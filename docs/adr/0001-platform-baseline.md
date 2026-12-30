# ADR 0001: The platform baseline for op-mcp 2.x

- **Status:** Accepted, 2026-12-05. The decisions are in [section 7](#7-decisions). Amended by ADR 0007 (decision 7) and ADR 0009 (section 2, caio only).
- **Issue:** [#266](https://github.com/LS-Instruments/op-mcp/issues/266)
- **Revisit:** 2027-07, at the six-monthly dependency review, or earlier if fastmcp 5.0 or a new MCP specification revision ships: [#278](https://github.com/LS-Instruments/op-mcp/issues/278).
- **Scope:** which dependency versions op-mcp adopts, and the architectural gaps between 1.0.x and a modern, long-lived platform.

## Context

1.0.0 was meant to re-engineer op-mcp into a modern, long-lasting platform: its architecture, release management and CI/CD. The re-engineering never evaluated the dependencies, so 1.0.0 shipped on a framework major that was already unsupported. This record is the evaluation done afterwards, on 2026-12-05.

Sections 1–6 are the evaluation: the findings, the options and the recommendations. Section 7 records what the maintainers decided, and where that differs from the recommendation. The work goes into issues and release milestones: the plan stays on GitHub (CONTRIBUTING.md, "Before you start"), not here. The release targets ("When:"), the ordering in §5 and the re-triage notes are the recommendation as of 2026-12-05; where section 7 differs, section 7 holds, and from then on the milestones and issues are authoritative. This record is not updated to follow them.

**Adoption.** op-mcp's adoption is not measured and is most likely zero. Nothing released needs maintenance, and the unreleased 1.1.0 could be redesigned freely. The evaluation was written before this was stated; it assumed "few users".

**How it was made.** Six research tracks (runtime dependencies, the MCP framework, the MCP protocol and its clients, the code architecture, OpenProject's direction, and release management and supply chain), each checked by an independent reviewer trying to refute it, then a synthesis and a completeness review. The evidence: primary sources (PyPI, release notes, specifications, vendor documentation), the repository at 3d9ced5, an OSV/pip-audit scan of `uv.lock`, a trial `uv lock --upgrade` within the current caps (called "the in-range refresh" below), and trial migrations to fastmcp 3.4.13 and 4.2.7 with probes run through fastmcp's in-memory client. The trial files are not in the repository; claims that rest on them name the trial in parentheses, for example "(error probe)". File:line references are to commit 3d9ced5 and are not updated as the files change.

**Labels:** **[V]** means checked against a primary source, the repository, or one of the trial runs above. **[I]** means an inference or an estimate.

## 1. Verdict

The 1.0.x **code** largely fits a long-lived platform. Its **foundations** do not. op-mcp 1.0.0 shipped on 2026-12-02 with these gaps:

- **Unsupported framework.** It runs on fastmcp 2.x, which fastmcp dropped from support on 2026-03-15. The `<3` cap was added later, on 2026-06-25 (e528c3f). [V]
- **Old SDK and protocol.** It locks mcp 1.22.0, which negotiates MCP revisions only up to 2025-06-18. The current revision is 2026-07-28. [V]
- **Stale lock.** uv.lock has never been `uv lock --upgrade`d, only bumped in targeted places. fastmcp 2.13.2, mcp 1.22.0, starlette 0.47.3 and cryptography 46.0.3 are unchanged from the upstream era (147c150, 2025-12-02) to HEAD. Only pydantic (2.11.7 → 2.14.4) and aiohttp (3.12.15 → 3.13.5) moved, at v1.0.2 (`git show v1.0.0:uv.lock`, `git show v1.0.2:uv.lock`). [V]
- **OpenProject support out of date.** OpenProject 18 shipped the same day as op-mcp 1.0.0. Since 18.0, OpenProject's own MCP server is part of the Community edition [V]. That changes the supported range. It also narrows op-mcp's reason to exist [I].

The release pipeline is good: Trusted Publishing, attestations and SBOM. Around it, nothing tells you when a dependency, the protocol or OpenProject has moved. That gap is why this happened.

**The most important decision:** do one deliberate **platform release (2.0.0 is recommended) before the API expansion.** (Decided: decision 2.) It moves op-mcp to fastmcp 4 / mcp 2, `/workspaces` and a written operator contract. It also restructures how tools are registered, so the expansion is not built on the 2.x patterns that would have to be ported later. Two things must come **before** it, in 1.1.x:
- a decision on where 2.0 is built, so that 1.1.x fixes can still ship while it is built (§5, "Where 2.0 is built");
- the OpenProject 15–18 matrix, which the published rolling rule already requires.

(Decided otherwise: there is no 1.1.x line; both are the first part of the 2.0 work. See decision 2.)

Before 2.0, **op-mcp's position next to OpenProject's native MCP server** had to be decided, because that decides whether per-user OAuth is in scope. (Decided: a companion, decision 1.)

## 2. Target platform

| Component | Current | Adopt | Constraint | Support horizon | Why |
|---|---|---|---|---|---|
| Python | 3.14 only (`.python-version`; Dockerfile:14 `3.14.10`). Published 1.0.x still says `requires-python>=3.10`; the narrowing to `>=3.14` is unreleased (6e0bbcc) [V] | **3.14** for 2.0. **3.15 in 2.1**, as its own minor, once the Next-Python canary is green on the fastmcp-4 tree. That is the policy in ENGINEERING.md:177-179 [V]. Bundling it into 2.0 would add a third source of failures to the rc: wheels, the plugin `--python` pin, the Docker tag regex [I] | `requires-python >=3.15`, no upper bound (ENGINEERING.md policy) | 3.14: bug fixes until 2027-10, security fixes until 2030-10 (PEP 745). 3.15: released 2026-10-09, bug fixes until 2028-10, security fixes until 2031-10 (PEP 790, endoflife.date) [V] | Only two things block 3.15. lupa comes in through fastmcp 2.14 and has no cp315 wheel. cryptography ≥49 has no Intel-macOS wheel (gh run 47481294688) [V]. The fastmcp move removes lupa. The Intel-macOS problem exists on 3.14 too, so it needs a policy decision (§7, decision 6). |
| MCP framework | `fastmcp>=2.0.0,<3` (pyproject.toml:24); locked 2.13.2. A fresh install resolves 2.14.7, the last 2.x release (2026-04-13) [V] | **fastmcp 4.2.x** | `>=4.2.7,<5`. Set the floor to whatever the trial run validated: 4.2.7 is one day old, and 4.2.x shipped 7 patches in 3 weeks [V] | 4.x and 3.x are supported, 2.x is not (fastmcp SECURITY.md). No EOL dates are published. When 4.0 shipped, 3.x stayed supported (fastmcp commit 831cc3014e, 2026-09-26), so fastmcp now appears to support N and N-1 [V/I] | 4.x is the only line on mcp 2.x and the 2026-07-28 protocol. It removes authlib, diskcache, httpx and pydocket/fakeredis/lupa. The runtime tree still grows from 68 to 77 packages, adding watchfiles (compiled), opentelemetry-api, joserfc, httpx2 and truststore, so it is a modernisation, not a slimming [V]. 3.x would leave op-mcp on maintenance-only mcp 1.x. **Interim cost:** the 1.1.0 in-range refresh to 2.14.7 *adds* lupa 2.8 (an embedded Lua C runtime), fakeredis 2.34.1 and pydocket 0.33.2 to the image. HEAD's lock has none of them; 2.14.7 requires `fakeredis[lua]<2.35.0` and `pydocket>=0.17.2` (the in-range refresh; PyPI JSON) [V]. They stay until 2.0. |
| MCP SDK / protocol | `mcp>=1.0.0` (pyproject.toml:25), uncapped; locked 1.22.0; protocols 2024-11-05 to 2025-06-18 [V] | **mcp 2.3.x**, serving **2026-07-28 dual-era** (fastmcp 4 also answers legacy `initialize`) | `>=2.3,<3`. Cap it yourself: op-mcp imports mcp directly (auth.py:37-38, params.py:25, tool_errors.py:17), and fastmcp 2.14.0/2.14.1 had no mcp cap [V] | mcp 2.x is the current line, with strict semver (python-sdk VERSIONING.md:7). 1.x gets critical and security fixes only, on the newest release only (SECURITY.md). 2026-07-28 is the "Current" spec revision. Roots, Sampling, Logging and DCR are deprecated, with removal no earlier than 2027-07-28 [V] | Dual-era clients still work against a legacy server, so the urgency is moderate. Staying on legacy loses features that need 2026-07-28 (for example tasks in Claude Code) and the stateless model [V]. 4.x cannot refuse to serve 2026-07-28 (from-fastmcp-3.mdx) [V]. |
| HTTP client to OpenProject | `aiohttp>=3.8.0`; locked 3.13.5 with 31 advisories; 1.0.0 shipped 3.12.15. `multidict` is imported but not declared (transport.py:20) [V] | **Now:** `aiohttp>=3.14.4,<4` and `multidict>=6,<8` (7.0.0 shipped 2026-09-26, PyPI; the refresh locks 7.2.1) [V]. **Later:** httpx2 + truststore as the single HTTP stack, built together with the per-request-credential transport (gap 3.4) | as stated | aiohttp 3.x is active, with no EOL policy. httpx2 has Pydantic stewardship, its first real release in 2026, and no stability policy (2.18.0 on 2026-12-04) [V] | On fastmcp 4, op-mcp would carry two HTTP stacks and two trust sources: `ssl.create_default_context()` at transport.py:161 versus truststore [V]. A port must keep `trust_env=False`, explicit redirects, a total timeout and the `OPENPROJECT_PROXY` semantics. aioresponses ties 8 test files to aiohttp [V]. |
| Settings | pydantic `>=2.0`, pydantic-settings `>=2.0`, python-dotenv `>=1.0`; the locked dotenv 1.1.1 has an advisory [V] | pydantic `>=2.14,<3`; pydantic-settings `>=2.16,<3`; python-dotenv `>=1.2.2,<2` until every setting lives in one `Settings` model | as stated | pydantic v2 promises no intentional breaking changes in minor releases (docs.pydantic.dev version-policy) [V] | The floors must cover Python 3.14/3.15 (pydantic-core has cp315 wheels from 2.48) [V]. |
| ASGI | `starlette>=0.27.0`, `uvicorn>=0.24.0`, both commented "Required for SSE transport", which is wrong [V] | starlette `>=1.3.1,<2` (imported at auth.py:39-46 and health.py:12-13); **drop uvicorn** (never imported; fastmcp owns it) | as stated | starlette 1.0 released 2026-03-22; 1.10 on 2026-10-24 [V] | The locked 0.47.3 has 6 advisories [V]. The 1.1.0 refresh already moves it to 1.10.0 (the in-range refresh) [V]. |
| Packaging / tooling | uv: 0.11.24 in Docker (Dockerfile:15), floating latest in CI (setup-uv@v6). `hatchling` has no upper bound (pyproject.toml:58-60). release-please-action@v4, with a dry run on `npx release-please@17`. Claude Code pinned by npm version in a workflow env (ci.yml:114); ruff pinned in pre-commit (.pre-commit-config.yaml:4) [V] | uv **0.13.13**, pinned once in `[tool.uv] required-version` and matched in the Dockerfile. hatchling `>=1.33,<2` (or uv_build). release-please-action **v5.0.0**, with the dry-run CLI pinned to the same exact version. `SOURCE_DATE_EPOCH` for reproducible builds | as stated | uv is pre-1.0, with breaking minors (0.12.0, 0.13.0) and no LTS [V] | fastmcp SECURITY.md (Oct 2026 CA incident) asks for uv ≥0.13.4 [V]. |
| Docker base | `python:3.14.10-slim-trixie`, tag only [V] | 2.0: `python:3.14.x-slim-trixie` pinned as the **X.Y.Z tag plus digest**; 2.1: `3.15.x` (`3.15.2-slim-trixie` exists) [V]. Change tests/test_python_version.py:52-56 in the same PR, because its regex rejects `@sha256` [V] | digest kept current by automation; each base bump is a `build(docker)` patch | Debian 13: security support until 2028-08-09, LTS until 2030-06-30 (endoflife.date) [V] | Reproducible builds, and every base update becomes a reviewed PR. Distroless ships only 3.13; Chainguard's free tier is `:latest` only [V]. |
| CI actions | 46 unpinned `uses:`, all on node20 majors (checkout@v4, setup-uv@v6, build-push@v6, upload/download-artifact@v4, release-please@v4, setup-node@v4, attest-build-provenance@v2). `pypa/gh-action-pypi-publish@release/v1` is a moving branch [V] | checkout v7.0.1, setup-uv v10.4.2, upload-artifact v7.0.2, download-artifact v8.0.2, docker/* v4/v6/v7, **actions/attest v4.2.2** (replaces attest-build-provenance), pypi-publish v1.14.3, release-please-action v5.0.0, setup-node v7.2.0 with **Node 26**. All pinned by SHA | SHA plus version comment, kept current by automation | Node 20 was removed from runners on 2026-09-23 (GitHub changelog). Node 24 is in maintenance with EOL 2028-04-30; Node 26 is Active LTS with EOL 2029-04-30 [V] | zizmor reports 46 unpinned-uses, 12 artipacked and 1 cache-poisoning (low confidence) [V]. trivy-action tags were force-pushed to malicious commits in March 2026 (GHSA-69fq-xp46-6x23) [V]. |
| Gates (new) | none [V] | pip-audit 2.10.1 on the exported lock **and** on a fresh resolution; Grype or Trivy image scan (SHA-pinned); zizmor; OpenSSF Scorecard | blocking on PRs that change dependencies, and at release; nightly runs open issues | — | See §6. |
| OpenProject | 14–17; matrix 14.6.3/15.5.1/16.6.10/17.9.8 (integration.yml:44-47) [V] | **15–18, in 1.1.x**: 15.5.1, 16.6.10, 17.9.10, 18.0.1 | the published rolling rule (versioning.md:10-12) | OpenProject supports only the latest stable release; critical fixes are "attempted" for the newest versions of the last two minors (statement-on-security README:121-122). 14.x was last patched 2024-10-29 [V] | 18.0 came out on 2026-12-02. 17.9.9 is a security release [V]. |

**Lock hygiene for 2.0.** The fastmcp 4 trial lock moved to fastmcp 4.2.7 / mcp 2.3.0 but kept old transitive pins: urllib3 2.5.0, requests 2.32.5, pyjwt 2.10.1, cryptography 46.0.3 [V]. `uv lock` keeps existing pins, so build the 2.0 lock with `uv lock --upgrade`. The in-range refresh (`uv lock --upgrade`) has advisories only in fastmcp and diskcache (audit of the in-range refresh) [V]. `[tool.uv] constraint-dependencies` could also hold security floors on transitive packages. It protects the lock and `uv run`, but not uvx or plugin installs, which rely on the fresh-resolution audit (§6) [I].

**Drop:**
- **Dependencies:** `certifi` and `uvicorn`, which are declared but never imported. Stop importing `multidict` with the httpx2 port; until then, declare it (above).
- **Transport and auth:**
  - the HTTP+SSE transport (cli.py:25-26), deprecated by the spec since 2025-03-26;
  - the `FASTMCP_SERVER_AUTH` passthrough (auth.py:168-188). fastmcp 3+ removes it. It is also op-mcp's only OAuth path today, so either replace it in the same release or drop it on purpose.
- **Packages leaving with fastmcp 2.x:** authlib, diskcache (an advisory with no fix; unmaintained since 2023), pydocket, fakeredis and lupa.
- **CI:** `attest-build-provenance`.
- **OpenProject:** 14, in 1.1.x.
- **Tests:** the reliance on fastmcp 2 internals: 587 `.fn(` calls in 48 files, `get_tools()`, the `_lifespan_manager` monkeypatch. [V]

**Not now:** MCPServer (mcp 2.x) as the framework. It stays a fallback. Its middleware is "provisional", and it prefixes `ToolError` text with "Error executing tool <name>:", which would break the category-first error contract (python-sdk docs/servers/handling-errors.md:23) [V].

## 3. Architectural gaps, ranked

Effort is in person-days, and all figures are **[I]**. Semver is judged against docs/versioning.md. That document covers only OpenProject servers, the tool interface and the plugin (versioning.md:31-88) [V], so every operator-level change sits in a grey zone until decision 4 in §7. Each gap names a target release.

### Critical

**3.1 Framework, SDK and protocol generation.**
- **What:** fastmcp 2.x is unsupported and mcp 1.x is maintenance-only. op-mcp speaks MCP 2025-06-18.
- **Unfixable on 2.x.** The locked fastmcp 2.13.2 and the newest 2.x release, 2.14.7, both carry PYSEC-2026-2475 and PYSEC-2026-2476, which are fixed only in 3.2.0. diskcache has PYSEC-2026-2447, with no fix (OSV scan of `uv.lock`; audit of the in-range refresh) [V].
  - 2475 (CVE-2025-64340) is Windows command injection in `fastmcp install claude-code/gemini-cli`. op-mcp's runtime never uses that developer CLI path [V].
  - 2476 (CVE-2026-27124) is an OAuthProxy/GitHubProvider consent bypass. It applies only if an operator sets `FASTMCP_SERVER_AUTH` (README.md:154, auth.py:173) to an OAuthProxy-based provider [I].

  Exposure is therefore conditional, but it can't be fixed without leaving 2.x.
- **Cost grows with time:** every new tool adds `.fn`-style tests to port [V].
- **Trial evidence:** The fastmcp 4 trial had 15 failed and 1,578 passed, plus 1 collection error. All failures outside auth came from the test harness [V]. Probes on 3.4.13 and 4.2.7 show:
  - all 9 error categories return `isError`, in both protocol eras (error probe);
  - an `X-API-Key` shim restores the 200 response (header probe);
  - `additionalProperties:false` only documents what op-mcp already does, which is to reject unknown parameters (parameter probe) [V].
- **Caveats:** the probes used the in-memory client only. Argument-validation errors passed only with a patched tool_errors.py or the new middleware [V]. That is why §5 makes the error contract a go/no-go criterion for the spike.
- **Effort:** 5–7 days for a mechanical port, 8–11 days for an idiomatic restructure.
- **Semver:** minor for the tool interface. Operator effects are a grey zone: `X-API-Key`, `FASTMCP_SERVER_AUTH`, and the 30-minute session expiry and 10k-session cap since mcp 1.30.
- **When:** 2.0.

**3.2 OpenProject 18 unsupported; the support contract is false and nothing detects that.**
- **What:** the matrix, README:5, compatibility.md:7 and versioning.md still say 14–17. No issue tracks 18, and no canary watches OpenProject releases [V].
- **What 18.0 changes in areas op-mcp touches:** type-variant forms replace per-project custom-field activation, statuses get categories, custom actions become Automations, and meeting durations become ISO 8601 [V].
- **Bigger long-term issue:** since 17.0, the spec marks the project-scoped endpoints that op-mcp calls as `deprecated: true` and points to `/api/v3/workspaces/{id}/…`. Affected:
  - `/projects/{id}/work_packages`
  - `/projects/{id}/work_packages/form` (api/work_packages.py:314)
  - `/projects/{id}/types` (api/reference.py:24)
  - `/projects/{id}/versions` (api/versions.py:25)
  - the available_assignees links.

  `/workspaces` exists only on 17+. On 17+, `/projects` also returns portfolios and programs, which op-mcp knows nothing about [V]. They will most likely be removed in a future major [I].
- **Effort:**
  - matrix and fixtures for 18: 1–2 days;
  - an OpenProject release canary (new majors and patch drift): 0.5 day;
  - compat-detected `/workspaces` with a fallback: 2–3 days;
  - workspace-type awareness: 1–2 days.
- **Semver:** dropping 14 follows the published rolling rule (versioning.md:10-12). Calling it minor is an interpretation; versioning.md should say it explicitly. A verifier noted that "high" fits better than "critical" for 18 alone. It stays critical for the combination: a false support claim, deprecated endpoints and no detection.
- **When:** the matrix bump (add 18.0.1 and 17.9.10, drop 14.6.3) and the canary in **1.1.x**, now. They are CI and docs work under an existing rule, and deferring them leaves 1.x users on 18 with no tested version. Fix whatever the matrix finds in 1.1.x. `/workspaces` and workspace types go in 2.0.

### High

**3.3 No positioning against OpenProject's native MCP server.**
- **Native today:**
  - introduced in 17.2 as an Enterprise add-on; writes in 17.8; time entries in 17.9; **Community edition since 18.0**;
  - 25 tools and 11 resources;
  - per-user OAuth (scope `mcp`) or personal tokens;
  - admins can turn each tool on or off (system-admin-guide/ai/mcp-server; release notes 17-2…18-0) [V].

  It overlaps about 18–20 of op-mcp's 55 tools [V].
- **Consequence [I]:** under the rolling four-major rule, every supported major will have native MCP in Community from about OpenProject 21. "Older servers" is therefore a shrinking niche.
- **Lasting value:**
  - breadth that native lacks: projects, memberships, news, attachments, sprints and backlog, hierarchy, deletion reports; later views/queries, notifications, watchers and meetings;
  - agent-safety semantics: lock-version handling, rescheduling reports, and a typed error contract under semver;
  - the skill and plugin;
  - it works on 14–17 and on Community servers without the Enterprise add-on.

  Both need the admin setting "Enable API tokens". Native personal tokens need "no further setup" beyond it (openproject.org/docs/system-admin-guide/ai/mcp-server) [V]. So "zero-install" is not an advantage over native on 18+.
- **Effort:** a decision table in the docs (1 day); a backend-agnostic skill (1–2 days); a spike on composing native `/mcp` through fastmcp's proxy (1–2 days).
- **Semver:** none to minor.
- **When:** the decision table with 2.0's docs; the proxy spike after 2.0.

**3.4 One shared OpenProject identity over HTTP, with a transport that can't do anything else.**
- **What:** client keys only decide who gets in. Every call uses one `OPENPROJECT_API_KEY`, sent as Basic auth, built once (transport.py:62-97) into a process-wide singleton (server.py:43-73). Tools reach it through 59 `get_client()` calls [V].
- **What per-user access would need:**
  - per-request credentials;
  - per-user compat and version caches (coreVersion is visible only to admins: versioning.md:14-18);
  - an upstream flow. Token passthrough is forbidden ("MUST NOT accept or transit any other tokens": spec 2026-07-28 authorization), so that means OAuthProxy against OpenProject, or token exchange [V].
- **OpenProject constraints:** its OAuth has no dynamic client registration (oauth_metadata_controller.rb). Bearer API tokens work only for tokens generated on 17.2+ (17.2 release notes, lines 150-151) [V].
- **Longer-term routes:** the MCP extensions OAuth Client Credentials and Enterprise-Managed Authorization are both Stable (modelcontextprotocol.io/extensions/overview) [V]. They are the likely way for agents to act for employees without a browser flow [I]. Track them under decision 1.
- **Not a compliance problem:** MCP authorization is OPTIONAL, and Claude supports static headers. ChatGPT accepts only OAuth or no auth [V].
- **Effort:** the client factory, which lets per-user access come later without a break: 3–4 days. Full per-user OAuth: 10–15 days.
- **Semver:** minor (an additive mode).
- **When:** the factory in 2.0; per-user OAuth only on demand.

**3.5 Tool registration and the error contract are enforced by convention.**
- **What:**
  - tools import the global `mcp`/`get_client` from server.py. That is a circular import and a service locator; ENGINEERING.md:135-136 asks for injection [V];
  - every decorator repeats `output_schema=None, annotations=…` (55 times);
  - there are 57–60 per-tool `try/except → tool_error` blocks;
  - `TOOL_MODULES`, `SECTIONS`, `FEATURES` and the 11-class mixin are kept by hand;
  - adding a resource touches 8–12 files [V].
- **Idiomatic fix on 4.x:**
  - a `create_server(settings)` factory and one `LocalProvider` per area, which keeps the tool order (provider probe);
  - an op-mcp `tool()` helper that sets `description=inspect.getdoc(fn)` explicitly. fastmcp 4.2.7 drops Example sections, 3.4.13 keeps them, and fastmcp changed docstring parsing in patch release 3.2.4 [V]. The helper also sets annotations, `title` and version metadata;
  - one `on_call_tool` error middleware that maps `exc.__cause__` (middleware probe). On 4.x, middleware also sees notifications, so it must stay on `on_call_tool` [V];
  - the client injected through the lifespan and `Depends`, which keeps it out of the schema [V].
- **Error-category soundness:** `category_of` maps every `ValueError` to "Invalid input" (tool_errors.py:56-57). Server faults can therefore blame the caller; transport.py:428 is an example [V].
- **Effort:** 3–5 days, included in the idiomatic 8–11.
- **Semver:** patch for the internal changes. Recategorising internal `ValueError`s is technically major (versioning.md:44-46) and needs decision 9.
- **When:** 2.0.

**3.6 Tests bypass the protocol layer.**
- **What:** 587 `.fn(` calls; tests/tool_args.py:14-24 rebuilds validation by hand; the lifespan monkeypatch (conftest.py:69-102). The contract and e2e tests use only the in-memory client. Nothing runs on both protocol eras, and nothing runs over real stdio or HTTP [V].
- **Fix:**
  - an in-memory `Client` fixture run in `mode='auto'` and `mode='legacy'`;
  - a `tools/list` snapshot;
  - a category matrix over stdio and HTTP;
  - `FASTMCP_MCP_CAMELCASE_COMPAT=false` in CI;
  - the official conformance suite (github.com/modelcontextprotocol/conformance).
- **Effort:** 3–5 days, on top of the port.
- **Semver:** none.
- **When:** 2.0.

**3.7 No dependency freshness or vulnerability process.** Covered in §6. As a process gap it is critical. It costs 1–2 days. **When:** the audit gate in 1.1.0; the rest in 1.1.x.

**3.8 Single-trunk releases with no maintenance line or support policy.**
- **What:** release.yml publishes only from `main` (release.yml:34-35) [V]. Three steps would break a maintenance release:
  - the image tags always move `X.Y`, `X` and `latest` (release.yml:362-371);
  - the plugin `release` branch is fast-forwarded with `force=false` (release.yml:432-448);
  - `gh release edit --latest` (release.yml:454) marks the older patch as the latest release [V].
- **Other gaps:** no release candidates (CONTRIBUTING.md:370), no required checks, and CI on the release PR shows `action_required` [V].
- **Branch-name trap:** a branch named `release` blocks `release/1.0.x` branches. The `release` branch doesn't exist yet (404), but it is already part of the documented contract on `main`: versioning.md:80-81 and README.md:272, :277 [V]. Renaming it is free only until #248 (`chore: release 1.1.0`, open [V]) merges. Naming any maintenance branches `maint/X.Y` avoids the clash without a rename.
- **Effort:** 2–3 days for the support policy and pipeline, plus 1–2 for rc builds and an App token.
- **Semver:** none.
- **When:** decided before the first 2.0 commit (§5, "Where 2.0 is built"). With a `next` branch, these fixes wait until a maintenance line is ever needed. With `maint/1.1`, they are step 0 of the 2.0 work. With neither, no 1.1.x patch is possible during the 2.0 build: the situation of 1.0.x in December 2026, when a security fix could not be released without the unreleased 1.1.0 work on `main`.

### Medium

**3.9 Text-only results.**
- **What:** 0 of 55 tools publish an outputSchema, and there are no resources or prompts (measured). Answer text is built inside tools and services (tools/work_packages.py:948-1293; services/deletion.py:288) [V].
- **Native comparison:** native returns structuredContent but removed its output schemas in 17.8, so the gap against native is smaller than it looks [V].
- **Fix:** typed result models, then a renderer, then structuredContent next to the Markdown. Design each schema first: once a schema is published, changing it is major (versioning.md:47-48). "Adding is minor" comes from tests/test_tool_contract.py:7-8, not from versioning.md [V].
- **Effort:** 3–4 days of infrastructure, then about 0.25–0.5 day per tool.
- **When:** the infrastructure in 2.0. New tools from 2.1 onward use it from day one.

**3.10 Layering drift.**
- **What:**
  - services do I/O and formatting through `client: Any` (rescheduling.py:150-524; deletion.py:134-229);
  - services/filters.py:18 imports the tool-parameter module;
  - version logic sits outside compat.py (api/work_packages.py:458-471; tools/work_packages.py:971-974; utils/formatting.py:330-334) [V].
- **Documentation conflict:** ENGINEERING.md:30-45 and CONTRIBUTING.md:143-144 disagree about what a service is [V]. Resolve that first, then add import-linter contracts.
- **Effort:** 8–12 days, spread over minors.
- **Semver:** patch.
- **When:** across 2.x minors, area by area alongside the expansion.

**3.11 Configuration split.**
- **What:** `Settings` types 4 variables. These are read with `os.getenv` instead, after the `.env` file has been copied into `os.environ` at import:
  - `MCP_API_KEYS`;
  - `MCP_HTTP_HOST` and `MCP_HTTP_PORT` (an unvalidated `int()`);
  - `MCP_ALLOW_UNAUTHENTICATED`;
  - `OP_MCP_FILES_DIR`;
  - `LOG_LEVEL`.

  Sources: settings.py:34-56; auth.py:80,189,210; cli.py:79-80; local_files.py:51; server.py:30-37 [V]. This contradicts ENGINEERING.md:53.
- **Effort:** 1–2 days.
- **Semver:** patch if the variable names stay.
- **When:** 2.0.

**3.12 HTTP deployment model.**
- **What:** sessions are stateful although the tools keep no state. It binds to 0.0.0.0 by default. There is no Host/Origin check [V].
- **Fix:** `stateless_http=True` (available on 2.13.2 too), and `http_host_origin_protection` (3.x+, off by default) with an allowed-hosts setting [V]. On 2.x the framework has no DNS-rebinding protection, but op-mcp could add its own check, so "impossible on 2.x" overstated it [V].
- **Effort:** 0.5–1 day.
- **When:** 2.0.

**3.13 Resilience.**
- **What:**
  - ENGINEERING.md:33 promises retries, but only the 409 retry exists (transport.py:314-357);
  - nothing handles 429/503 or Retry-After;
  - there is no concurrency limit;
  - there is no rate limit on tool calls, although the spec says servers MUST rate-limit them;
  - there is no per-call deadline;
  - downloads are read whole into memory [V].
- **Long operations:** the MCP Tasks extension is "Beta, to Core" (modelcontextprotocol.io/extensions/overview), and Claude Code already runs MCP tasks on 2026-07-28 connections (code.claude.com/docs/en/mcp) [V]. The rescheduling report and deletion previews are candidates [I]. Decide on this together with the per-call deadline.
- **Effort:** 2–4 days.
- **When:** 2.1.

**3.14 Observability.**
- **What:** `basicConfig` at import, no per-call audit line, no OTel [V].
- **Direction:** MCP Logging is deprecated, so use structured logs on stderr plus OpenTelemetry (spec 2026-07-28 deprecated.md) [V]. StructuredLoggingMiddleware already ships in 2.13.2; UsageMiddleware arrived in 4.2.5 [V].
- **Effort:** 2–4 days.
- **When:** 2.1, with 3.13.

**3.15 Tool count, context and result budget.**
- **Size today:** 55 tools take about 63.6k characters of `tools/list`. The instructions use 3,629 of Claude Code's 4,096-character cut-off [V].
- **Result size:** claude.ai and Claude Desktop cap a tool result at about 150,000 characters; Claude Code caps it at 25,000 tokens, configurable with `MAX_MCP_OUTPUT_TOKENS` (claude.com/docs/connectors/building) [V].
- **Growth:** about 75 tools after the first expansion release and 90 or more after the second [I]. Queries and notifications make large results likely [I].
- **Fix:**
  - opt-in toolsets (tags, default `all`) and keyword-first descriptions;
  - a result-size test next to the `tools/list` budget test.

  Don't use the server-side tool search: it routes every write through one generic `call_tool` [V]. The VS Code 128-tool and Cursor 40-tool caps have no current primary source [V].
- **Effort:** 2–3 days.
- **Semver:** minor.
- **When:** 2.1, before the expansion's tools.

**3.16 Attachments over HTTP.** Uploads and downloads use paths on the server, so a remote client can't receive a binary file at all (local_files.py; tools/attachments.py:143-180) [V]. Content-based transfer (embedded resources, resource links, a size cap) costs 2–4 days and is a minor change. **When:** 2.2 [I].

**3.17 Installs outside Docker aren't reproducible.**
- **What:** uv.lock covers only Docker and `uv run`. uvx, pip and the plugin resolve fresh; plugins/op-mcp/constraints.txt pins only `op-mcp==1.0.2` [V]. fastmcp's policy allows a minor release to break things deliberately (releases.mdx:11) [V].
- **Fix:** see decision 7. Generating the plugin's constraints from uv.lock makes the plugin as reproducible as Docker. It also means plugin users get dependency fixes only through op-mcp releases. That works only if the weekly lock refresh uses a releasable commit type (`build(deps)` or `security`, not the hidden `chore`) and those refreshes actually produce patch releases on a cadence. Otherwise the plugin path becomes the new stale lock [I].
- **Separate cleanup:** the published 1.0.x keeps `requires-python>=3.10` and uncapped dependencies indefinitely [V]. Say so in the support policy.
- **When:** 1.1.x.

**3.18 The skill ships in two channels, with two copies.**
- **What:** the skill ships in the plugin and as a zip for claude.ai, and the README warns about two copies of different versions (README.md:281) [V].
- **Option:** Skills over MCP (`io.modelcontextprotocol/skills`) is a Beta extension, "destination not yet stated" (modelcontextprotocol.io/extensions/overview) [V]. Serving the skill from the server would remove the second copy and reach claude.ai connector users who can't install the plugin [I]. Which clients and which fastmcp releases support it was not confirmed (§8).
- **When:** evaluate in 2.1. The decision affects the "backend-agnostic skill" item in 3.3.

### Low

- **Annotations.** No tool has a `title` [V]. The 7 tools without annotations are a deliberate, tested choice (params.py:132-135; test_tool_contract.py:69-79) [V]. The real conflict with Anthropic's directory review is that the `create_*`/`add_*` tools declare `destructiveHint:false` (review-criteria.md) [V]. **When:** 2.0, through the `tool()` helper.
- **Semantic work package IDs (17.4+/17.5+).** `GET`/`PATCH /work_packages/{id}` already accepts "PROJ-42". The fix is to widen 16 `work_package_id: int` parameters to `int | str`, which versioning.md treats as non-breaking [V]. It costs 1 day. It matters more than its size suggests, because migrated instances will use semantic IDs. **When:** 2.0.
- **OpenProject token lifecycle.** API tokens can expire, after which OpenProject rejects requests (openproject.org/docs/system-admin-guide/ai/mcp-server) [V]. The 401 hint ("Please check your API key", transport.py:282) doesn't mention expiry [V]. Mention expiry there, and report scope errors clearly. That gets more important if OpenProject moves to fine-grained token scopes (OpenProject's ADR-0003; not re-checked here). Under 0.5 day. **When:** 1.1.x.
- **The embedding surface.** README.md:150 documents `fastmcp run …:mcp`, FastMCP Cloud and `mcp.http_app()` [V]. Decide whether these are supported entry points (decision 5). If they are, every fastmcp major becomes an op-mcp major.
- **Discovery.** op-mcp is not in the MCP Registry, while three other OpenProject servers are [V]. Adding it is about 1 day. **When:** after 2.0.0.
- **Doc generators.** The generators ship in the wheel. compat_docs uses AST inference, which will miss calls made through services after the layering fix [V/I]. **When:** 2.x, with 3.10.
- **Metadata.** The classifier still says "4 - Beta" (pyproject.toml:15) [V]. **When:** 2.0.

## 4. What 1.0.x got right (keep it)

- **Layering.** One transport, a gateway per area, services, tools, formatters (ENGINEERING.md:28-49). The intent is right, and the drift is fixable.
- **Error contract.** A typed error taxonomy (api/errors.py) and fixed category prefixes under semver.
- **Safety and compatibility logic.** Optimistic locking with a re-read on 409 (transport.py:314-357). Capability detection from spec.json (compat.py:79-157). Hardened local file access.
- **Generated docs.** tools.md and compatibility.md are generated, with drift tests and per-major contract fixtures.
- **CI.**
  - an integration matrix with real OpenProject containers;
  - a nightly newest-dependencies run;
  - a clean-install smoke test on three OSes;
  - the Next-Python canary, which is exactly what found lupa and cryptography.
- **Release pipeline.** [V]
  - release-please, drafts, and merges only by hand;
  - PyPI Trusted Publishing with PEP 740 provenance (verified for 1.0.2);
  - a Sigstore SLSA provenance on GHCR (`gh attestation verify` passes);
  - a BuildKit SBOM.
- **Policies.** docs/versioning.md as a written contract, and the one-Python policy, with a single source of truth plus a drift test.
- **Agent support.** Server instructions, the skill and the plugin.

## 5. Re-baselining options

Context:
- 1.1.0 is unreleased; its release PR is #248, and the milestone has 14 open issues [V].
- Users are few, and nobody has to maintain older versions. (Later stated more strongly: adoption is most likely zero; see Context.)
- The Docker image carries advisories that should be fixed within days (#265).

| Option | Sequence | Rough effort [I] | Pros | Risks |
|---|---|---|---|---|
| **A. Plan as is, platform as 1.2.0** | 1.1.0 (skill + lock refresh) → 1.2.0 fastmcp 4 → API expansion 1.3/1.4. Deprecate SSE and `FASTMCP_SERVER_AUTH` in 1.2; remove them later in 2.0 | 1.2.0 ≈ 8–12 days | Small steps; no major | Operator breaks are spread over two releases; 1.x carries deprecation shims; `/workspaces` and the per-user decisions land later and piecemeal |
| **B. 1.1.0 trimmed now, 1.1.x groundwork, then a 2.0.0 platform release** | **1.1.0 now:** lock refresh, floors and caps, image rebuild, audit gate, skill and plugin. **1.1.x:** the setup for where 2.0 is built (§5, "Where 2.0 is built"), the support-window and upstream-behaviour rules in versioning.md (decision 4), OpenProject 15–18 matrix and release canary, plugin constraints from uv.lock, token-expiry hint. **2.0.0:** fastmcp 4 / mcp 2, `/workspaces` and workspace types, operator contract in versioning.md, drop SSE / `FASTMCP_SERVER_AUTH`, app factory + registration helper + error middleware + typed config, structured-output infrastructure, stateless HTTP + Host/Origin, protocol-level tests on both eras, semantic IDs, rc builds, CI hardening, client factory ready for per-user credentials. **2.1:** Python 3.15, toolsets and size budgets, resilience and observability, then the re-triaged API expansion with structured output from the start (continuing in 2.2) | 1.1.0 + 1.1.x ≈ 6–9 days, including the setup for where 2.0 is built. 2.0.0 ≈ 26–40 days (about 6–8 weeks for one engineer) | Every break in one place, behind a clear contract. Security fixes stay possible throughout, unless 2.0 is built on `main` with no maintenance line. The expansion lands on the final registration pattern, at a lower cost per resource. 2.x becomes the long-lived line | API expansion slips about 7–10 weeks. A large release has to be tested through an rc |
| **C. Fold the platform into 1.1.0** | Rebuild 1.1.0 on the new stack | as B, plus re-accepting the skill | One release | The security fix is delayed (unless a 1.0.3 branch is also built); skill and platform regressions get entangled |
| **D. Platform after the API expansion** | 1.2 and 1.3 on 2.x | the port grows with every tool | Features sooner | Stays on unsupported 2.x with unfixable advisories. `/add-tool` keeps teaching 2.x. Roughly 20–35 more tools' tests to port. 2.x-only tool shapes get frozen under semver |

The 2.0.0 estimate adds up the figures in §3 for the items in its scope [I]:

| Item | Days |
|---|---|
| idiomatic port, including 3.5 and the recategorisation | 8–11 |
| protocol-level tests (3.6) | 3–5 |
| `/workspaces` | 2–3 |
| workspace types | 1–2 |
| semantic IDs | 1 |
| config | 1–2 |
| HTTP model | 0.5–1 |
| operator contract | about 1 |
| client factory | 3–4 |
| structured-output infrastructure | 3–4 |
| SSE and `FASTMCP_SERVER_AUTH` removal | 0.5–1 |
| CI hardening | 1–2 |
| rc testing in three clients | 1–2 |
| **Total** | **about 26–40** |

**Recommendation: B.** (Decided: a variant of B; see decision 2.) Reasons:

1. **It separates the urgent from the structural.** The Docker exposure (the mcp session leak CVE-2026-59951 over HTTP) is fixed within days, in a release that ships anyway. The lock refresh also moves mcp to 1.30.0 (the in-range refresh) [V], which brings the 30-minute idle expiry; test idle clients before release (see gap 3.1).
2. **Few users make a major cheap now, and expensive later.** Bundling the operator-level breaks into 2.0 avoids a year of deprecation shims in 1.x.
3. **The expansion multiplies porting cost and freezes contracts.** Each new tool written for 2.x adds tests to port. Each tool published as text only turns later structured output into a retrofit. Building on the factory and helper first cuts the per-resource cost, which today is 8–12 files plus 4 hand-kept registries.
4. **2.0 is the clean point to end 1.x.** Nobody has to maintain older versions, so 1.x ends when 2.0.0 ships (decision 8). 1.1.x fixes are needed only while 2.0 is being built.

**What 1.1.0 carries until 2.0** [V]:
- three known advisories with no fix in range: PYSEC-2026-2475/2476 on fastmcp 2.14.7 and PYSEC-2026-2447 on diskcache 5.6.3 (audit of the in-range refresh). They go in the audit gate's ignore list (§6);
- extra image surface: lupa, fakeredis and pydocket;
- cryptography 51.0.1, whose macOS wheels are arm64-only, so `uv run` from a clone on an Intel Mac needs Rust.

All of this leaves with 2.0.

**Risks and mitigations:**
- **Start 2.0 with a 1-day fastmcp 4 spike that has go/no-go criteria.** It must preserve `isError` and the category prefix (versioning.md:44-46) for three cases: a malformed `tools/call`, an argument-validation error and an internal error. Each case runs on stdio and HTTP, in both protocol eras. The spike also covers the contract tests, one integration run, the install smoke test and a claude.ai remote connector. Fall back to 3.4.x only if the error/`isError` contract can't be held.
- **Publish `2.0.0rcN` to PyPI and GHCR** (never `latest`), and test in Claude Desktop, Claude Code and claude.ai before the final release (ENGINEERING.md practice 5). With `MCP_PROTOCOL_NEGOTIATION` unset, Claude Code can skip asking a stdio server about the newer revision for up to 7 days (code.claude.com/docs/en/mcp) [V]. Set it to `auto` when testing the rc, and say so in the release notes.
- **Keep per-user OAuth out of 2.0** unless decision 1 says otherwise. Only make the transport ready for it.
- **Keep the httpx2 port out of 2.0** unless it is done together with the transport's per-request rework.

**Where 2.0 is built.** 2.0 takes 6–8 weeks, during which 1.1.x may need a fix (a security advisory, an OpenProject patch that breaks something). Today a release can only come from `main`, and release-please releases everything on `main`. If unfinished 2.0 work sits on `main`, the next release would be a half-done 2.0. There are three ways to handle it (decided: neither, because nothing released needs fixes; see decision 2):

| | How | Cost | Fits when |
|---|---|---|---|
| **`next` branch** (recommended) | 2.0 pull requests merge into a `next` branch. `main` stays 1.1.x and releases as today. `main` is merged into `next` after each 1.1.x release; `next` merges into `main` when 2.0 is ready, and release-please proposes 2.0.0 | a small release.yml change, so release candidates (`2.0.0rcN`, never `latest`) can be published from `next`; CI must also run on pull requests to `next`; one long-lived branch to keep in step | there is no need to maintain old versions, so only the trunk releases |
| **`maint/1.1` branch** | 2.0 merges into `main` as it goes. A 1.1.x fix is made on a `maint/1.1` branch cut from the `v1.1.0` tag and released from there | 2–3 days: release.yml must release from `maint/*` without moving the `latest`, `X` and `X.Y` image tags, the plugin branch or GitHub's "latest release" | old minors need fixes regularly, now or later |
| **Neither** | 2.0 merges into `main`; no 1.1.x release until 2.0.0 | none | a 6–8 week window without fixes is acceptable |

**Ordering:**
0. In 1.1.x, before any 2.0 commit: set up where 2.0 is built (a `next` branch with CI and release candidates, the `maint/*` release machinery from 3.8, or nothing); the OpenProject 18 matrix and canary.
1. The spike, with its go/no-go criteria.
2. The port, plus four fixes: descriptions, `Invalid input`, `X-API-Key`, `FASTMCP_SERVER_AUTH`.
3. The factory, helper and middleware, and the structured-output infrastructure.
4. Tests through the client, on both eras.
5. `/workspaces`, workspace types, semantic IDs.
6. Config, the HTTP model and the operator contract.
7. rc, then final.

**Re-triaging the expansion (2.1/2.2):**
- Several issues rest on assumptions that have changed:
  - #65 (meetings feasibility): the 17 fixture has 29 meeting paths against 2 in 14–16 (tests/contract/fixtures/*/api_spec_paths.json) [V];
  - #62 (custom actions): custom actions became Automations in 18.0 [V];
  - #56 (custom field discovery) must follow 18.0's type-variant forms [V].
- Order the expansion by where native has nothing: watchers, saved queries and views, notifications and meetings, ahead of categories, comment editing and user admin [I].

## 6. Process gaps that let this happen, and the fix

**How it happened** (all [V]):
- **No evaluation step.** The re-engineering never evaluated dependencies.
- **Caps with no review date.** The `<3` cap was added after 2.x had already lost support, and nothing records when a cap must be revisited.
- **The lock was never upgraded.** Every `uv lock` kept the pins.
- **Blind nightly job.** The newest-dependencies nightly resolves inside the cap. It tests what uvx users get, so it stayed green and could not see the stale lock or the end of life of the capped major.
- **Alerts off, no audit.** Dependabot alerts are disabled (the API returns 403), and no workflow runs pip-audit, OSV or an image scan.
- **Nothing watches the outside world.** No job notices a new OpenProject major or a new MCP spec revision.
- **Repository settings at permissive defaults:**
  - `main` is unprotected, with no rulesets;
  - secret scanning, push protection, private vulnerability reporting and immutable releases are all off;
  - the pypi environment has no rules;
  - every workflow does declare `contents: read`, which offsets the "write" default token.
- **Policy conflict.** The newest-dependencies header says "not an upper bound in pyproject.toml" (newest-dependencies.yml:12-14), which conflicts with caps.

**Fix: continuous automation first, a periodic horizon check second.**
1. **Update automation.** Enable the dependency graph, Dependabot alerts and security updates. Add version updates for:
   - `uv`, including indirect dependencies, grouped into one weekly lock refresh;
   - `github-actions`;
   - `docker`.

   Pin SHAs and digests once by hand; Dependabot then keeps them current. Dependabot is first-party and supports transitive uv updates [V]. Renovate (lockFileMaintenance, pinDigests) is the alternative if the organisation accepts a third-party app with write access.

   Two pins sit outside these ecosystems: the Claude Code npm version in a workflow env (ci.yml:114) and the pre-commit ruff rev (.pre-commit-config.yaml:4) [V]. Give them an update path too, such as a Renovate regex manager or a scheduled job that opens an issue.

   **Commit types:** `build(deps)` (shown as "Packaging") for runtime and Docker, `security` when an advisory triggers the update, `ci(deps)` and `chore(deps)` otherwise. release-please hides `chore`, so a `chore(deps)` lock refresh would never be released [V]. That matters twice over once the plugin pins the lock (3.17).
2. **Hard gates.**
   - pip-audit on `uv export --frozen --no-dev` **and** on a fresh highest resolution;
   - an image scan;
   - zizmor.

   They block PRs that touch dependencies, and the release build job. Nightly runs on `main` open or update an issue. Accepted advisories go in a committed ignore list, each with a reason and an expiry date. **On its first run in 1.1.0, the gate will find** PYSEC-2026-2475/2476 (fastmcp 2.14.7) and PYSEC-2026-2447 (diskcache 5.6.3) (audit of the in-range refresh) [V]. 1.1.0 ships with these three in the ignore list, each with its reason and an expiry tied to 2.0.0. Otherwise the gate blocks the release that introduces it.
3. **A canary past every cap.** A nightly job resolves one step beyond each cap (the next fastmcp major, the next mcp major) and runs the contract suite, so the "bump on purpose" policy has a signal. Rule: every upper cap carries an issue link and a review date.
4. **Outside-world canaries.**
   - New OpenProject release tags: open an issue, and bump the matrix patch versions.
   - A new MCP spec revision or SDK major: open an issue.
   - The MCP conformance suite in CI, on both eras.
5. **Repository hardening.**
   - a ruleset on `main` with required checks;
   - tag protection for `v*`;
   - a read-only default token, with SHA pinning required;
   - secret scanning and push protection, private vulnerability reporting, and a SECURITY.md;
   - immutable releases;
   - the pypi environment limited to `main`, the 2.0 working branch (`next`, release candidates only) or `maint/*`, and `v*` tags.
6. **Architecture decision records.** This record starts docs/adr/. Later platform choices get their own records there: framework and pin policy, MCP revisions served, transports, auth model, output contract, tool and result budgets, client matrix, trust store, skill distribution. Add a "Dependencies" policy section to ENGINEERING.md that reconciles the newest-dependencies text with caps.

**How PR #264 (six-monthly review) should change:**
- **Reframe it** as a horizon check, not the update mechanism. Each review looks at:
  - end-of-life dates for Python, Debian, Node, fastmcp, mcp and OpenProject;
  - capped majors and their review dates;
  - spec revisions and extension status;
  - the native-MCP positioning;
  - the support window.

  Routine updates belong to items 1–3 above.
- **Fix its workflow.** Pin actions by SHA (it adds `checkout@v4` and `setup-uv@v6`), pin the `uvx pip-audit` version, and set `persist-credentials: false` while the job holds `issues: write`.
- **Replace "a vulnerability gets a patch release"** with an SLA the pipeline can actually meet:
  - reachable High or Critical: a release within 7 days;
  - others: the next release, within 30 days at most.

  The 7 days hold only if `main` can always release: build large changes such as 2.0 on a working branch (§5, "Where 2.0 is built"), or have the `maint/X.Y` machinery from 3.8.
- **Move its `docs/versioning.md#dependencies` rule** into the operator-contract extension (decision 4), so dependency moves, OpenProject drops and Python moves are classified in one place.
- **Merge it after** the 1.1.0 trimming decision.

## 7. Decisions

Taken by the maintainers on 2026-12-05. Where a decision differs from the recommendation in sections 1–6, it says so.

1. **Positioning: op-mcp is a companion to OpenProject's native MCP server** (as recommended).
   - op-mcp is the extended, agent-safe and skill-driven option: wider API coverage, lock-version safety, rescheduling reports, a typed error contract under semver, and support for OpenProject versions before 18.
   - Teams that need per-user identity for many users on OpenProject 18+ are pointed to the native `/mcp` for now.
   - 2.0 makes the transport ready for per-user credentials (the client factory, gap 3.4). Per-user OAuth is built only on demonstrated demand.
   - A spike on composing the native `/mcp` through fastmcp's proxy follows 2.0. The Stable MCP auth extensions (Client Credentials, Enterprise-Managed Authorization) are tracked as the long-term route for agents that act for employees.
2. **Re-baseline: a small 1.1.0, then 2.0.0 built on `main`** (a variant of option B).
   - **1.1.0** ships what is merged (the skill, the plugin, the skill check) plus the lock refresh (#265) and a short end-to-end check in Claude Desktop and Claude Code. The other open 1.1.0 issues move to 2.0.0 or the backlog. Its point is to give the new release steps (plugin version, skill zip, `release` branch) their first run on a small release.
   - **No 1.1.x line.** Nothing released needs fixes (Context, "Adoption"), so 2.0 is built directly on `main`: "neither" in §5, "Where 2.0 is built". The groundwork that §5 put in 1.1.0 and 1.1.x is the first part of the 2.0 work: OpenProject 15–18 and the release canary, the versioning.md rules, the dependency automation and gates (including the pip-audit gate §6 placed in 1.1.0), the plugin constraints from uv.lock, and the token-expiry hint. With decision 12, that means about 9–15 weeks with no release from `main`; this is accepted because nothing released needs fixes.
   - **2.0.0** is the platform release (§5, option B's scope, as amended by the decisions below).
   - **2.1** brings Python 3.15, toolsets and result budgets, resilience and observability, and the evaluation of serving the skill over MCP. The API expansion follows in 2.1 and 2.2 (formerly the 1.2.0 and 1.3.0 milestones), re-triaged as in §5.
3. **Framework: fastmcp 4.x on mcp 2.x** (as recommended): `fastmcp>=4.2.7,<5` and `mcp>=2.3,<3`, after the 1-day spike passes its go/no-go criteria (§5). The fallback is fastmcp 3.4.x on mcp 1.x (maintenance-only), only if the error/`isError` contract fails over real transports; taking it reopens this decision and the pins in decision 7.
4. **versioning.md covers the operator interface** (as recommended), in 2.0.0 since there is no 1.1.x.
   - An "Operator interface" section: environment variables, headers, CLI flags and transports; Docker tags, port, UID and /health; the supported embedding entry point; the MCP protocol revisions served.
   - Behaviour set upstream (protocol revisions, session lifetime and caps set by the SDK) is not covered, but is named in the release notes.
   - An "OpenProject support window" rule: dropping the oldest major when a new one ships is a minor change.

   This is what makes 2.0.0 a major: its tool-interface changes alone would be minor (3.1).
5. **Removals in 2.0** (as recommended, all three): the SSE transport (`--transport sse`); the `FASTMCP_SERVER_AUTH` passthrough; embedding through `fastmcp run`, FastMCP Cloud and `mcp.http_app()`, except the one documented entry point `openproject_mcp.server:mcp`. OpenProject 14 leaves with the 15–18 matrix.
6. **Python and macOS** (as recommended): macOS support is Apple Silicon only from 1.1.0, because the #265 lock refresh brings cryptography 51.0.1, which has no x86_64 wheels; README.md:49 and the canary are fixed in that release. 2.0 stays on Python 3.14; 2.1 moves to 3.15 as its own minor if the Next-Python canary passes on the fastmcp 4 tree.
7. **Pin policy** (as recommended):
   - fastmcp declared `>=4.2.7,<5` (or the version the spike validates; see decision 3), with an explicit `mcp>=2.3,<3`, guarded by the weekly lock refresh, the nightly full-contract run on the newest dependencies, and a nightly canary one step past each cap, all opening issues. Every upper cap carries an issue link and a review date. If fastmcp breaks the contract in a minor twice within a year, switch to a minor cap.
   - The plugin's constraints are generated from uv.lock at release, so plugin installs are as reproducible as the Docker image. Lock refreshes are committed as `build(deps)` or `security`, never `chore`, and from 2.0.0 on, a refresh leads to a patch release at least monthly. While 2.0 is built on `main` (decision 2), lock refreshes are merged but not released.
8. **Support policy** (follows from "Adoption"): only the latest release is supported, and there are no maintenance branches. Published 1.x versions stay installable and get no fixes; 1.0.x keeps `requires-python>=3.10` and an uncapped mcp, and the 2.0.0 release notes and the README say so. Large changes are built on `main` while nothing released needs fixes. If maintenance lines are ever needed, they are named `maint/X.Y` (so the plugin's `release` branch keeps its name) and need the release.yml changes in 3.8.
9. **Error categories** (as recommended): internal `ValueError`s are reported as "Internal error", not "Invalid input", in 2.0, as a documented break.
10. **Dependency automation: Dependabot** (as recommended): alerts and security updates, plus weekly grouped version updates for uv (including indirect dependencies), GitHub Actions and the Docker base, all pinned by SHA or digest; the npm and pre-commit pins get their own update path. The gates of §6 (pip-audit on the lock and on a fresh resolution, an image scan, zizmor) block dependency PRs and releases. The six-monthly review (#263, PR #264) becomes the horizon check described in §6. The §6 vulnerability deadlines apply from 2.0.0 on; while 2.0 is built on `main`, fixes are merged and ship with 2.0.0.
11. **HTTP client: keep aiohttp in 2.0** (as recommended), `>=3.14.4,<4`, with `multidict` declared. The move to httpx2 comes with per-user credentials, once httpx2 has a stability policy or a longer track record.
12. **Structured output: every tool in 2.0** (**differs** from the recommendation, which was the infrastructure in 2.0 and the tools area by area). Every existing tool publishes a reviewed output schema next to its Markdown text in 2.0, and every new tool does from the start. The reason: once a schema is published, changing it is a major change (versioning.md), so 2.0, a major anyway, is the cheapest moment to publish them all. Cost: about 0.25–0.5 day per tool on top of the 3–4 days of infrastructure, so 2.0 grows from about 26–40 to about 40–68 person-days, plus about 3–5 days of groundwork moved from 1.1.x by decision 2: about 43–73 in all, roughly 9–15 weeks for one engineer [I].
13. **Skill distribution** (as recommended): the plugin and the zip for 1.1.0 and 2.0; serving the skill over MCP is evaluated in 2.1 (3.18), once client and fastmcp support are confirmed.

## 8. Still unverified

- **fastmcp 4.2.7 runs not yet done:**
  - integration tests on OpenProject 15–18;
  - the Docker build and health check;
  - install smoke on 3 OSes;
  - the spike's go/no-go error cases over real stdio and HTTP;
  - claude.ai remote connectors;
  - Claude Desktop/Code end to end.
- **mcp 2.x and the error contract.** Whether mcp 2's MCPError and result-validation changes ever surface on op-mcp's paths. The in-memory probes say the categories hold, and the 3→4 upgrade guide says the wire format is unchanged.
- **A refreshed 4.x lock.** The fastmcp 4 trial lock was not `--upgrade`d, so its transitive advisories (urllib3, requests, pyjwt, cryptography) don't show what an upgraded 4.x lock would contain. Audit the 2.0 lock when it is built.
- **Python 3.15.** The full unit suite on 3.15 with fastmcp 4. The canary ran it only on the 2.x tree.
- **OpenProject 18 at runtime.**
  - Only a path-level spec diff was done. Whether 1.1.x passes the integration suite on 18.0.1 is unknown.
  - Custom fields after type variants, and status categories, are unchecked.
  - Also unknown: whether the MCP server is on by default in 18.0 Community, and which 14–17 versions accept OIDC JWTs or support PKCE S256 and RFC 8414.
- **OpenProject tokens.** The fine-grained-scope plan (OpenProject's ADR-0003, opf/openproject PR #27153) and the default token lifetime were not re-checked.
- **MCP extensions in clients.** Which clients and which fastmcp releases support Skills over MCP, and fastmcp 4's identity-assertion support for the enterprise auth extensions.
- **Dates nobody publishes.** fastmcp 5.0 and an end of life for 3.x/4.x ("about 2027-03 to 2027-07" is extrapolation [I]). No end date for the mcp 1.x line, and no EOL schedule per OpenProject major (endoflife.date has no OpenProject page).
- **Docker CA store.** Whether Debian trixie's ca-certificates already distrusts the emSign/eMudhra chains.
- **Who uses what.** Whether anyone uses `FASTMCP_SERVER_AUTH`, `MCP_ALLOW_UNAUTHENTICATED`, `--transport sse`, `HTTP(S)_PROXY` expectations, a custom CA in OpenSSL paths, or embedding through `fastmcp run`/`http_app()`.
- **Tooling details.**
  - httpx2's stability policy;
  - whether Dependabot or Renovate handle the ARG-based `FROM` digest without a regex manager;
  - whether "Approve and run" alone starts CI on the release-please PR, which would make CONTRIBUTING.md:331 stale.
- **Estimates.** Every person-day figure, and the tool-count growth (75 → 90+), is an estimate.
- **Unconfirmed figures.** h11 0.16.0 as the fix for CVE-2025-43859 is consistent with the OSV scan but not confirmed. The 113-advisory count is for the 1.0.2/main lock, not the 1.0.0 lock (1.0.0 shipped aiohttp 3.12.15); nobody rescanned `git show v1.0.0:uv.lock`.
