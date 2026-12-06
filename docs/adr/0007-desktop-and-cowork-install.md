# ADR 0007: How op-mcp installs in Claude Desktop and Cowork

- **Status:** Proposed, 2026-12-06.
- **Issue:** [#203](https://github.com/LS-Instruments/op-mcp/issues/203)
- **Revisit:** 2027-07, at the six-monthly dependency review (#263). Revisit earlier if any of these happens:
  - the mcpb project publishes a release after 2.1.2 (a new CLI, manifest 0.5, or working signing), or deprecates the `uv` server type;
  - Claude Desktop documents how it runs `uv` bundles, changes how it names an extension's tools, or stops supporting bundles installed from a file;
  - Cowork starts asking for a plugin's settings, or Desktop chat starts loading a plugin's local servers, so the plugin could serve both (option B);
  - a Desktop update breaks the bundle's install or start on Windows or macOS twice in a review period;
  - offline computers need op-mcp, or the `binary` bundle type works on macOS (#204, option E);
  - op-mcp moves to Python 3.15 (2.1, ADR 0001 decision 6): the bundle's Python pin moves with it.
- **Scope:** how op-mcp is installed in Claude Desktop and Cowork: the channel (the manual configuration, the plugin, or an MCP Bundle and which type), what the bundle pins (Python, dependencies), how it is built, signed, released and tested, what of it semver covers, how the server behaves with the settings the install dialog collects (start-up check, address, 401 message), the organisation bundle, the names, the platforms and the docs. It doesn't change the tool interface or the output contract (ADRs 0002–0006). Claude Code keeps the plugin.

## Context

**Labels:** **[V]** means checked against a primary source, the repository, the GitHub issues, or this Mac's Claude Desktop. **[I]** means an inference or an estimate. File:line references are to the repository at de8eaca (fork/main, 2026-12-06). Every external source below was read on 2026-12-06. Short names:

- **MANIFEST.md** and **the v0.4 schema:** github.com/modelcontextprotocol/mcpb at `main` (last commit 70fe3b3, 2026-04-22): MANIFEST.md and schemas/mcpb-manifest-v0.4.schema.json.
- **mcpb#N:** github.com/modelcontextprotocol/mcpb/issues/N. Most are reports by third parties: that the report exists is [V]; what it says is unconfirmed unless a maintainer or contributor confirmed it, which is said where so.
- **The changelog:** Claude Desktop's changelog, claude.com/docs/cowork/changelog.md. **The MCPB page:** claude.com/docs/connectors/building/mcpb.md. **The admin page:** claude.com/docs/connectors/custom/desktop-extensions-admin.md. **Platform support:** claude.com/docs/plugins/platform-support.md.
- **uv's Python docs:** docs.astral.sh/uv/concepts/python-versions/. **uv's sync docs:** docs.astral.sh/uv/concepts/projects/sync/. **uv's settings:** docs.astral.sh/uv/reference/settings/.
- **The npm registry:** registry.npmjs.org/@anthropic-ai/mcpb.
- **This Mac:** Claude Desktop 18.35363.2 (released 2026-12-04, the changelog), its data folder and logs. Observed behaviour, undocumented, one machine.

### Why now

#203 asks for a one-click install of op-mcp in Claude Desktop and Cowork, as an MCP Bundle (`.mcpb`). It moved to the 2.0.0 milestone on 2026-12-06, so that the release candidate's Desktop and Cowork check (#374) covers it, and is labelled `needs-adr` (#203, comment of 2026-12-06) [V]. Under CONTRIBUTING.md:650-662 it needs a record: it adopts a runtime (Desktop's `uv` bundle runtime) and a build tool (the `mcpb` CLI), adds a release artifact, changes what semver covers, and changes configuration and error behaviour that #279's accepted decisions settled [V for the rule; I for its application].

#203's body holds a research spike of 2026-12-02, a prototype manifest, and decisions dated 2026-12-03 on the install dialog, address normalisation, a bundle mode and an organisation bundle. A comment of 2026-12-04 sets the bundle's Python to 3.12 [V]. This record rechecks the spike and sets the decisions against what was decided since (below).

### How users install op-mcp today

- **Claude Desktop and Cowork:** the user installs uv, finds the full path of `uvx`, and adds an `openproject` entry with `"args": ["--python", "3.14", "op-mcp==X.Y.Z"]` and both settings to `claude_desktop_config.json`, then restarts Desktop (README.md:226-251) [V]. Cowork sessions use the same servers (README.md:226) [V].
- **Claude Code:** the plugin (`plugins/op-mcp/`) runs `uvx --python 3.14 --constraints ${CLAUDE_PLUGIN_ROOT}/constraints.txt op-mcp` and asks for `openproject_url` and `openproject_api_key`, the key as a sensitive setting (plugins/op-mcp/.claude-plugin/plugin.json) [V]. Its server is named `openproject`, so its tools are `mcp__plugin_op-mcp_openproject__<tool>` (docs/versioning.md:243-245) [V].
- **The skill** ships in the plugin and as a zip for claude.ai (ADR 0001 decision 13, 0001-platform-baseline.md:473) [V].

### MCP Bundles

- **What and who.** A `.mcpb` is a zip with a `manifest.json` and the server's files. MCPB moved from Anthropic's DXT to the Model Context Protocol project, with named maintainers; the post doesn't say it is part of the MCP specification, and names Claude's desktop app, Claude Code and MCP for Windows as clients (blog.modelcontextprotocol.io/posts/2025-11-20-adopting-mcpb/, dated 2025-11-21) [V]. Its licence is moving from MIT to Apache-2.0 (LICENSE at `main`); the npm package 2.1.2 says MIT (the npm registry) [V]. op-mcp would use the CLI as a build tool only and ship nothing of it [I].
- **Manifest 0.4** is the newest and the only version with `server.type: "uv"`. `src/shared/constants.ts` has `LATEST_MANIFEST_VERSION = "0.4"`; no 0.5 schema exists. But `schemas/mcpb-manifest-latest.schema.json` is identical to 0.3, and MANIFEST.md's header still says "Current version: 0.3" [V].
- **The `uv` type** declares dependencies in a `pyproject.toml`, and "installed by the host application using UV"; MANIFEST.md lists "Cross-platform support (Windows, macOS, Linux; Intel, ARM)", "Handles compiled dependencies" and "No user Python installation required", and says `mcp_config` "is optional (host manages execution)" (MANIFEST.md, "UV Runtime (v0.4+)") [V].
- **No longer experimental on `main`, still experimental in the release.** Commit a5d9ae8 (2026-03-12, PR #206) "graduate UV runtime from experimental" removed the notes from MANIFEST.md, the README and the 0.4 schemas [V]. The latest published CLI, `@anthropic-ai/mcpb` 2.1.2 (2025-12-04), predates it: its README still says "UV Runtime (Experimental - v0.4+)" (package/README.md:112 in the tarball). There has been no npm or GitHub release since, and no commit on `main` since 2026-04-22 (the npm registry; github.com/modelcontextprotocol/mcpb/releases) [V]. So the spike's "still marked experimental" is out of date for the specification and still true for the released tool.
- **`mcp_config` is required anyway.** The strict 0.4 schema that `mcpb validate` and `mcpb pack` use requires `server.mcp_config` with a `command` for every type, against MANIFEST.md; mcpb#263 and PRs #181 and #270 to relax it are open (the v0.4 schema; mcpb#263) [V]. The official uv examples set `{"command": "uv", "args": ["run", "--directory", "${__dirname}", <entry>]}` and pass settings through `args` and `env` (examples/hello-world-uv, examples/file-manager-python) [V]. Whether Desktop runs that command as written, or builds its own `uv run` and takes only `env`, is documented nowhere [I].
- **`version` is "Semantic version (semver)"** (MANIFEST.md, "Required Fields") [V]. op-mcp's release candidates are PEP 440 strings, `X.Y.ZrcN` (docs/versioning.md:274-277) [V], which aren't semver; semver writes a pre-release with a hyphen, and `1.0.0-rc.1 < 1.0.0` (semver.org, items 9 and 11) [V].
- **`compatibility`** allows only `claude_desktop` (a semver range), `platforms` (`darwin`, `win32`, `linux`) and `runtimes` (`python`, `node`); the schema sets `additionalProperties: false` on it (the v0.4 schema) [V]. It can't name a CPU architecture [V]. Whether Desktop enforces `runtimes.python` for a `uv` bundle, and against which interpreter, is undocumented [I].
- **`user_config`** fields have a `type`, `title`, `description`, `required`, `default` and `sensitive` ("mask input and store securely"); values reach the server through `${user_config.KEY}` in `mcp_config`'s `args` and `env` (MANIFEST.md, "User Configuration") [V]. Anthropic says sensitive values such as API keys "are stored in the OS keychain" (anthropic.com/engineering/desktop-extensions, 2025-06-26) [V]; no source names Windows' store [I].
- **No skill.** MANIFEST.md defines no field for a skill [V].
- **`privacy_policies`** is "Required when the extension connects to external services (first- or third-party) that process user data" (MANIFEST.md, "Optional Fields") [V]. Whether a user's own OpenProject counts is unclear [I].

### How Claude Desktop runs a `uv` bundle

- **uv.** Desktop uses a system uv if it finds one; otherwise it downloads a pinned uv from GitHub releases and checks it against a built-in SHA-256 table. Evidence: Desktop log lines in mcpb#203 (Desktop 1.1.5749, March 2026: "Downloading UV 0.9.7 for win32-arm64 … Verifying download integrity"), and a contributor's reply there (2026-03-12): "Claude Desktop uses a system UV installation when one is available" [V]. A stale ARM64 Windows hash broke every uv extension there until users installed uv themselves (mcpb#203) [V]. Which uv today's Desktop pins is unknown; the latest uv is 0.13.13, 2026-12-04 (github.com/astral-sh/uv/releases/latest) [I/V].
- **Downloads at install and first start.** Since 7.37095.0 (2026-11-24): "Changed Python desktop extensions to keep packages and downloaded Python in Claude's data folder … A computer that can't reach a package index or Python downloads can fail to install, reinstall or start such an extension" (the changelog) [V].
- **A fixed working folder.** Since 18.19841.1 (2026-12-01), local servers and most extensions start in `/` on macOS, `System32` for MSIX installs on Windows, Claude's program folder otherwise, and home on Linux; "Use full paths" (the changelog) [V]. `uv run --directory ${__dirname}` makes the bundle's folder the project folder whatever the working folder [I].
- **How uv picks Python.** Project commands respect `requires-python`; uv looks for `.python-version` in the working directory and its parents within the project; it prefers installed interpreters and downloads one automatically by default (uv's Python docs) [V]. uv 0.9.0 (2025-10-07) made 3.14 the default (github.com/astral-sh/uv/releases/tag/0.9.0) [V]. CPython 3.15 is released (tags v3.15.0 to v3.15.2, github.com/python/cpython) [V]. op-mcp's `requires-python` is `">=3.14"` with no upper bound (pyproject.toml:12) [V], so without a pin uv may choose 3.15 [I].
- **How uv pins packages.** `uv run` locks and syncs the project before running; uv prefers the versions already in `uv.lock`, and doesn't treat a lock as outdated because new versions are released (uv's sync docs) [V]. `[tool.uv] constraint-dependencies` applies "Constraints … when resolving the project's dependencies" in `uv lock`, `uv sync` and `uv run`, from the root `pyproject.toml` (uv's settings) [V]. Since Desktop prefers a system uv, a user's uv configuration (`uv.toml`, `UV_*` variables) can change what the bundle gets [I].

### Installing, updating and distributing

- **Install:** double-click, drag into the window, or Settings > Extensions > Advanced settings > Install Extension…; installs are per user; "Desktop extension listings in the directory are deprecated, and the directory no longer accepts MCPB submissions. To distribute a local MCP server through the directory, include it in a plugin." The page recommends Node.js for bundles and says Desktop runs on macOS and Windows (the MCPB page) [V]. Users edit settings under Settings > Desktop app > Manage next to Extensions (claude.com/docs/connectors/custom/add-unlisted.md) [V].
- **Where it works:** desktop extensions are "only available in Claude Desktop and Claude Code—not on web or mobile" (support.claude.com/en/articles/11725091, updated 2026-10-23) [V]; in Cowork they run on the computer, outside the VM, on its own network (claude.com/docs/cowork/guide/network-access.md) [V].
- **Organisations** (Team and Enterprise): an Owner uploads a `.mcpb` under Organization settings > Connectors; its manifest `name` must be unique; "Upload new version" needs the same `name` and a higher `version`, and members who installed it from the directory are offered the update. With the allowlist on, members can't install any extension from a file, and those installed from a file are turned off. Device keys `isDesktopExtensionEnabled`, `isDesktopExtensionDirectoryEnabled`, `isDesktopExtensionSignatureRequired` and `developerModeEnabled`; with none set, unsigned extensions are allowed (the admin page) [V].
- **Third-party deployments** (Bedrock, Vertex, Foundry): installing local `.mcpb` files was removed in 1.15200.0 (the changelog, "3P" sections) [V].
- **Updating a bundle installed from a file** is not documented [V: absence in the MCPB page, the admin page and the changelog]. mcpb#304 (open, macOS, Desktop 4.4212.0) reports that reinstalling drops the saved settings, that saving new settings doesn't always restart the server, and that a `required` field without a `default` leaves the extension installed but switched off [V: the report].
- **Linux:** Claude Desktop has been a beta on Ubuntu 22.04+ and Debian 12+ since 2026-06-30 (code.claude.com/docs/en/desktop-linux) [V]. That extensions run there is only implied, by 18.19841.1's "home on Linux" (the changelog); the MCPB page names macOS and Windows only [I].

### Signing and the CLI's supply chain

- **Signing doesn't work end to end** [V]: verification never reports "signed" (mcpb#260, #276, open); `mcpb sign` 2.1.2 writes bundles Desktop refuses with "Invalid comment length" (mcpb#278, open; fixed on `main` by #194/#204, unreleased). mcpb#305 (open, 2026-11-02) argues from Desktop 4.4212.0's code that `isDesktopExtensionSignatureRequired` refuses every extension; its author didn't try it [V: the report].
- **The CLI** is the npm package `@anthropic-ai/mcpb`, 1.0.0 (2025-09-11) to 2.1.2 (2025-12-04). No version has a provenance attestation; the repository has only a test workflow, so releases are published from a maintainer's account (the npm registry; `.github/workflows` in the repository) [V]. 2.1.2's ranges hold zod below 4.6.6 (GHSA-mrhx-c7xc-m3w5, high) and tmp 0.0.33 (GHSA-ph9p-34f9-6g65, high) (mcpb#308, open; the advisories on github.com/advisories) [V]. 2.1.2 declares no Node engine (its package.json) [V].
- **op-mcp's pattern for npm tools in CI:** a `package.json` and lockfile under `.github/<tool>/`, installed with `npm ci`, listed in dependabot.yml's npm `directories` (.github/dependabot.yml:88-92), which tests/test_supply_chain.py:81 and :101 check; ci.yml:182-187 runs the plugin validator that way on Node 22 [V]. The audit runs pip-audit, Grype and zizmor, not an npm audit (.github/workflows/audit.yml) [V].

### Reported Desktop problems that bear on the plan

All third-party reports, open, unconfirmed by maintainers [V: the reports]:
- mcpb#281: the install window closes silently on Windows MSIX 1.12603.1. The likely cause is that build hanging on any bundle entry above about 16 KB compressed (anthropics/claude-code#67865); the macOS form was reported fixed in 1.13576.0 (mcpb#279). No Windows confirmation [I].
- mcpb#310: a field showing its `default` must be edited before the dialog can be confirmed (Windows 11, 6.6395.0).
- mcpb#297: fixed `mcp_config.env` values aren't passed to the server (`binary` type, 1.26832.0). A July report of `env` not reaching a `uv` server was said fixed in Desktop (mcpb#291).
- mcpb#244: sensitive values passed through `env` show in plain text in the extension's Environment variables panel.
- mcpb#258: values containing `$` sequences are corrupted.
- mcpb#283 (an org-uploaded extension's install never finishes) and mcpb#284 (dragging onto Settings does nothing; double-click works).

### Plugins in Desktop and Cowork

Desktop and claude.ai can add Claude Code marketplaces from GitHub (claude.com/docs/plugins/overview.md) [V]. But a plugin's local MCP server is ignored in Chat, and in Cowork a server that references `${user_config.*}` without a default is ignored: "Cowork doesn't prompt for values" (platform support) [V]. op-mcp's plugin has two such settings without defaults (plugin.json) [V], so in Desktop and Cowork it would deliver the skill and no tools [I]. In Claude Code a plugin's `mcpServers` can point at a `.mcpb` (code.claude.com/docs/en/plugins/components.md) [V].

### Tool names

On this Mac, an extension's tools are named after its `display_name`, with every character other than letters, digits, `_` and `-` replaced by `_` ("Word (By Anthropic)" gives `mcp__Word__By_Anthropic___<tool>`); a manual entry's are named after its key (`mcp__openproject__<tool>`); an extension whose `display_name` changed between versions left two sets of tool names; logs are filed per `display_name` (Cowork session files, `extensions-installations.json`, `~/Library/Logs/Claude`) [V: observed]. So the spike's display name "OpenProject (op-mcp)" would likely give `mcp__OpenProject__op-mcp___<tool>`, and a bundle next to a manual `openproject` entry would load both, every tool twice [I]. Permission rules name tools by these names (README.md:312) [V]. #184 already made the skill name tools without the prefix, so it works however the server is installed [V].

### What op-mcp has decided since the spike

- **One Python, 3.14.** #207 (closed 2026-12-04): "op-mcp supports exactly one Python version", and "Set the bundle's Python to 3.14 (#203)"; every `--python` in the README and the bundle manifest equals `.python-version` [V]. `.python-version` is 3.14; ENGINEERING.md:216-249 says every way op-mcp ships "brings its own Python: `uvx --python …`, the Docker image, the bundle", and `requires-python` is a floor with no upper bound, because with one "`pip` on a newer Python would quietly install the last op-mcp that allowed it" [V]. tests/test_python_version.py:9 carries "TODO(#203): when the .mcpb bundle lands, check its manifest's Python too." [V]. ADR 0001 decision 6: 2.0 stays on 3.14; macOS is Apple Silicon only (0001:464; README.md:43) [V].
- **Pinned installs.** ADR 0001 decision 7: "The plugin's constraints are generated from uv.lock at release, so plugin installs are as reproducible as the Docker image" (0001:467) [V]. docs/versioning.md:250-255: the Docker image and the plugin install the release's `uv.lock`; `uvx` and `pip` resolve fresh; no bundle [V]. plugins/op-mcp/constraints.txt pins op-mcp and every runtime package; release.yml:261-268 checks them against the tag's `uv.lock`; from 2.0.0 the audit covers them (audit.yml:11-13, :120-155) [V].
- **Settings are checked at start, on every transport.** #279's decisions of 2026-12-06, decision 6: "Settings are validated on every transport: stdio, HTTP, the embedding entry point, and `--host`/`--port`" (#279 comment 7449154832) [V]. docs/versioning.md:188-191: "Every setting is checked when `op-mcp` starts … an invalid value stops it with a message naming the variable, never its value"; README.md:132 the same; cli.py:125-136 exits with `op-mcp: invalid settings: …` [V]. The operator interface follows semver from 2.0.0 (docs/versioning.md:168-171) [V]; 2.0.0 isn't released, so changes to it before 2.0.0 cost nothing under semver [I].
- **The address.** `OPENPROJECT_URL` is stripped of spaces and a trailing `/`, and must start with `http://` or `https://`; no scheme is added and no path cut (openproject_mcp/settings.py:317-323) [V]. tests/test_settings.py:81-89 asserts that `op.example` and `ftp://op.example` are refused [V]. Every request goes to the base plus `/api/v3` plus the endpoint (openproject_mcp/api/transport.py:172, :220) [V], so a sub-path install works today and a pasted page address such as `https://host/projects/x` gives wrong API paths [I].
- **Errors.** Nine fixed categories; changing a category is breaking, the text after it is not (docs/versioning.md:54-56, :81-97; openproject_mcp/tool_errors.py) [V]. A `ConfigurationError` raised inside a tool would fall through `category_of` to "Internal error" (tool_errors.py:72-106) [I]. The 401 hint names wrong, revoked and expired keys, "My account > Access tokens" and `OPENPROJECT_API_KEY` (openproject_mcp/api/transport.py:73-80, #285) [V].
- **Release candidates.** Every release is first `X.Y.ZrcN`, a GitHub prerelease with the wheel, sdist and skill zip (#286; docs/versioning.md:274-290) [V]. `make-public` attaches files to the draft before publishing it (release.yml:537-626, upload at :587) [V]; releases are immutable once published (CONTRIBUTING.md, "Repository settings") [V]. The release's PR dry run runs only on the release configuration and three workflows (release.yml:83-86) [V]. scripts/set_version.py refuses a release-please configuration that bumps a file it doesn't [V]. The candidate's Desktop test uses the JSON configuration (CONTRIBUTING.md:999); #374 (open, 2.0.0) is to write the Desktop and Cowork check [V].

### #203's plan against those decisions

| | #203 (2026-12-02 to 12-04) | Since | Kind |
|---|---|---|---|
| Python | `.python-version` 3.12, `requires-python >=3.10,<3.13`, `runtimes.python >=3.10` (comment of 2026-12-04; prototype) | #207: one Python, 3.14, the bundle included; ADR 0001 decision 6 | conflict, superseded by #207 [V] |
| Dependencies | the bundle's `pyproject.toml` pins only `op-mcp==<version>` | ADR 0001 decision 7 pins the plugin from `uv.lock`; the bundle isn't named | a gap: the bundle would resolve fresh, like `uvx` [I] |
| Start-up with bad settings | bundle mode (`OP_MCP_BUNDLE=1`): start anyway, every tool fails naming the setting (point 3) | #279 decision 6 (2026-12-06): checked on every transport, stop | conflict [V] |
| Address | add `https://`, cut at `/projects`, `/work_packages`, `/my/`, `/admin`, `/api/`, in all modes (point 2) | #279 kept the scheme check; test_settings.py:81-89 | changes settled validation [V/I] |
| OpenProject range to check | 14.6.3 to 17.9.8 (point 1) | 15–18 (docs/versioning.md:11; ADR 0001 decision 5) | out of date [V] |
| Platforms | `darwin`, `win32`, `linux` | Intel Macs unsupported (ADR 0001 decision 6) | the schema can't exclude them [V] |
| Version | `"1.0.1"`, filled in by the release | PEP 440 candidates; semver manifest | needs a mapping [V/I] |
| Settings' names | `openproject_url`, `api_key` | the plugin's `openproject_url`, `openproject_api_key` under semver (docs/versioning.md:243-245) | a choice [V] |
| Error category for missing settings | not chosen | today "Internal error" | open [I] |

## Options

Under every option the tool interface and the output contract are unchanged. A, B and C install op-mcp from PyPI at install time; D and E carry it in the bundle.

### A. Keep the manual configuration

Users of Desktop and Cowork edit `claude_desktop_config.json` (README.md:226-251).
- **Cost:** none now. #374 checks the JSON route.
- **For users:** install uv, find `uvx`'s full path, write JSON with doubled backslashes on Windows, restart. These are the steps #203 sets out to remove (#203, first paragraph) [V]; that they stop inexpert users is #203's judgement, not measured [I]. The key sits in a plain-text file [V].
- **What it pins:** `op-mcp==X.Y.Z` and Python 3.14; dependencies resolve fresh, like `uvx` (docs/versioning.md:252-255) [V].
- **Works where a bundle can't:** third-party deployments, organisations with the allowlist on, Intel Macs with a Rust toolchain, Linux [V/I].
- **Semver:** none.

### B. The plugin in Desktop and Cowork

Users add the op-mcp marketplace in Desktop (Customize > Plugins > Add marketplace).
- **Today it gives the skill and no tools** (Context, "Plugins in Desktop and Cowork") [I].
- A default for `openproject_url` would make Cowork load the server, with values nobody entered, since Cowork doesn't prompt [I]. A plugin pointing `mcpServers` at a `.mcpb` might be prompted for in Cowork; nobody has checked [I]. Chat ignores local plugin servers either way [V].
- Not available until Anthropic changes Cowork or Chat (a Revisit trigger). It stays the Claude Code route, and the skill's route into Desktop and Cowork [I].

### C. A `uv` bundle (#203)

A small `.mcpb` (manifest, `pyproject.toml`, `.python-version`, an entry point, an icon) whose server Desktop installs with uv from PyPI.
- **For users:** double-click, enter the address and the token in Desktop's dialog; Desktop fetches uv (if there is none), Python and the packages; the token goes to the keychain on macOS [V]; nothing to install by hand [V: MANIFEST.md]. Needs the package index and Python downloads reachable at install and first start [V].
- **For organisations:** an admin uploads a bundle; members install it from the directory, and get updates when the admin uploads a higher version [V].
- **Risks:** a thinly maintained upstream (no release in a year, the uv type experimental in the only release); a host whose `uv` handling is undocumented and changes with Desktop's frequent releases; signing unusable; the reports above [V/I]. Updating a file install is undocumented and may ask for the settings again (mcpb#304) [I].
- **Cost:** about 4–7 days for the bundle, the build, the server changes chosen below, the tests and the docs, plus a manual check per release candidate on Windows and macOS [I].
- **Semver:** a new artifact; what of it semver covers is choice 7 below.

The choices within C:

1. **Python.** A `.python-version` with `3.14` next to the bundle's `pyproject.toml`, and `requires-python = ">=3.14,<3.15"` there [I: from uv's Python docs; whether Desktop's uv run honours them is unverified]. The upper bound is in the bundle's private project, not in the published package, so ENGINEERING.md's reason against one (pip choosing an older op-mcp) doesn't arise [I]; the floor alone would let uv choose 3.15 [I]. `--python 3.14` in `mcp_config.args` adds nothing if Desktop honours the files, and helps only if it uses our `args` [I]. `compatibility.runtimes.python`: the same range, or left out; its enforcement for `uv` is undocumented and could refuse machines whose system Python differs [I]. A drift test covers whichever is chosen (tests/test_python_version.py:9). An old Desktop-pinned uv knows only the 3.14 patch releases older than it [I].
2. **Dependencies.**
   - (a) **fresh**, `op-mcp==X.Y.Z` only, as the prototype: each install gets the newest versions the ranges allow, like `uvx`; outside the audit [V/I];
   - (b) **constraints from the release's `uv.lock`**, written into the bundle's `pyproject.toml` as `[tool.uv] constraint-dependencies` from the same pins as plugins/op-mcp/constraints.txt (scripts/plugin_constraints.py), so the audit that covers the plugin's pins covers the bundle's. uv applies them in `uv run`, `uv sync` and `uv lock` (uv's settings) [V], whatever `args` Desktop uses, as long as it runs uv in the bundle's project [I];
   - (c) **a `uv.lock` in the bundle**, generated for its project at build: `uv run` prefers locked versions (uv's sync docs) [V]; a second lock to keep equal to the release's [I].

   (b) and (c) bring the bundle under ADR 0001 decision 7; bundle users then get dependency fixes only with a new bundle, as plugin users do [I].
3. **Packing.** (a) the official CLI, `@anthropic-ai/mcpb` pinned to exactly 2.1.2 in `.github/mcpb/package.json` with its lockfile, `npm ci`, Dependabot's npm entry, Node 22 as in ci.yml; run only in CI on op-mcp's own files. Its high advisories are in a memory-exhaustion and a path-traversal path on inputs op-mcp writes [I: low exposure]. No provenance is published for it [V]. (b) Python: validate against the v0.4 schema with `jsonschema` and write the zip with `zipfile`: no Node in the release job, but Desktop has hung on zip details before (anthropics/claude-code#67865) [V], so it diverges from what Desktop is tested against [I].
4. **Signing and provenance.** (a) unsigned, the only working form today; installable unless a device requires signatures [V]. (b) signed with 2.1.2: Desktop refuses the bundle (mcpb#278) [V]. (c) unsigned plus a GitHub artifact attestation of the `.mcpb` from release.yml, as the image has (release.yml:531), verifiable with `gh attestation verify` as the README shows for the image (README.md:280) [V for the pattern; I that it fits a release asset]. Desktop doesn't check it; it lets a careful user or admin check the file before installing or uploading it [I].
5. **Release.** The bundle built in release.yml for finals and candidates, from a committed `bundle/` template, its version and pins filled from the tag (no release-please file, so set_version.py is unaffected) [I], or bumped by release-please as the plugin is (set_version.py must then learn the file) [V]. Attached in `make-public` before the release is published [V/I]. The manifest version: `X.Y.Z` for a final, `X.Y.Z-rc.N` for a candidate (semver orders it before the final) [V], with `op-mcp==X.Y.ZrcN` in its project [I]. The file name: versioned (`op-mcp-X.Y.Z.mcpb`), or constant (`op-mcp.mcpb`) so that `releases/latest/download/op-mcp.mcpb` always gives the latest final, as the skill zip's link does (README.md:317) [V for the pattern]. The release PR's dry run patterns (release.yml:83-86) gain `bundle/` and `.github/mcpb/` [I].
6. **Testing.** In CI: `mcpb validate` on pull requests that touch `bundle/`; a job on Windows, macOS and Linux that unpacks the built bundle and starts it as the examples do (`uv run --directory <dir> …`), with and without a system uv's configuration, checking that it chooses 3.14 and the pinned versions [I]. By hand, on each candidate under #374: Windows 11 (EXE and MSIX installs of Desktop) and macOS; Desktop chat and Cowork; a machine with and one without uv; install, the dialog's texts, the masked token, `test_connection`, a wrong token, correcting it under Configure (with or without a restart, mcpb#304), an update from the previous bundle (are the settings kept?), and a manual `openproject` entry next to the bundle. The oldest Desktop version that works is recorded and written to `compatibility.claude_desktop` [I].
7. **Semver.** (a) A "Claude Desktop extension" section in docs/versioning.md, like the plugin's: breaking are renaming the manifest `name` (organisations update by it), the `display_name` (tool names derive from it, as observed), or a `user_config` key (saved values are keyed by it [I]); a new required setting; dropping a platform. Not breaking: titles, descriptions, the icon, a newer server. (b) The bundle outside the contract, as a convenience; then a rename can break every organisation's updates and users' permission rules in a minor [I].
8. **Start-up with missing or invalid settings: #203 point 3 against #279 decision 6.** Desktop's dialog requires both fields, so a setting is missing only if Desktop starts the server without them [I]; with the address normalised (choice 9), what's left invalid at start is a key of spaces or an address with another scheme [V: settings.py:317-330]. A wrong but well-formed token or host fails at the first call, with the 401 hint or "Connection failed", in every option [V].
   - (a) **Keep #279's rule in every mode.** Desktop shows a server that failed to start, and the reason is in its log (`mcp-server-<display_name>.log`, observed) [V/I]. No new setting, no new code path; #203 point 3's first half is dropped.
   - (b) **#203's bundle mode.** A signal tells op-mcp it runs as a bundle, and then it starts and every tool fails with a message naming the setting and where to change it. It reverses #279 decision 6 for that mode, and docs/versioning.md:188-191, README.md:132 and cli.py:125-136 change. The signal is operator interface (docs/versioning.md:179-186; tests/test_operator_interface.py): an environment variable `OP_MCP_BUNDLE` in `mcp_config.env` (mcpb#297 says fixed `env` values may not arrive), or a `--bundle` option in `args` (works only if Desktop uses our `args`, unknown) [V/I]. The failing tools need a category: "Internal error" (today's mapping, which says op-mcp is at fault), "Unavailable" (today: a feature missing on the server's OpenProject version), or a tenth category, which changes the closed list in tool_errors.py, tools.md and versioning.md [V/I]. The server object would then be built from `ServerSettings` alone, as the embedding path already allows (server.py `create_server`) [V/I].
   - (c) **A general lenient start**, not tied to the bundle: the same as (b) for every stdio client, through an option. It reverses #279 decision 6 more widely [I].
9. **The address.** (a) As today: a scheme is required, nothing is cut. (b) **#203 point 2 in all modes:** add `https://` when there is no scheme, cut at the first OpenProject page path, keep a sub-path such as `/openproject`. Adding a scheme accepts what is refused today (not breaking, docs/versioning.md:214-219); cutting reinterprets an accepted value, which an install under a sub-path named like an OpenProject route (`/projects`) would feel [I]. Before 2.0.0 the operator contract isn't in force, so either costs nothing under semver now [I]. tests/test_settings.py:81-89 changes. An `http://` server pasted without a scheme gets `https://` and fails to connect [I]. (c) **Scheme only:** add `https://`, cut nothing; a pasted page address still fails, at the first call [I]. (d) **Refuse a page path** with a message saying to keep only the start of the address: strict, but at start-up, which under 8 (a) Desktop shows only in its log [I]. (e) Only in bundle mode: needs 8 (b)'s signal [I].
10. **The 401 message.** (a) One hint for every mode, naming both places: `OPENPROJECT_API_KEY`, and in Claude Desktop the extension's settings (the menu path recorded in the Windows and macOS test), with "restart Claude" if mcpb#304 holds. Text after the category: a patch (docs/versioning.md:81-86) [V]. (b) A bundle-only text, which needs 8 (b)'s signal [I].
11. **The organisation bundle.** `scripts/build_bundle.py --url https://…` writes the same bundle with a `default` for the address (the v0.4 schema allows it) [V], keeping the release's `name` and `version`, so an admin's later uploads update it (the admin page) [V]. A `--name` option for another display name would rename that organisation's tools (Tool names) [I]. A pre-filled field may need editing before the dialog accepts it (mcpb#310) [V: the report]. Its tests use `example.com` only (CLAUDE.md, "Public repository") [V]. Documented in the README, or with the organisation overlays of #187, whose scope is the skill [V].
12. **Names.** Manifest `name`: `op-mcp`, the package's name [I]. `display_name`: what Desktop lists and, as observed, the tools' prefix; "OpenProject (op-mcp)" would give `mcp__OpenProject__op-mcp___<tool>`, "op-mcp" `mcp__op-mcp__<tool>`, "OpenProject" `mcp__OpenProject__<tool>` [I]. Whatever is chosen stays fixed. `user_config` keys: the plugin's `openproject_url` and `openproject_api_key`, or the prototype's `api_key` [V].
13. **Platforms.** `darwin` and `win32`, the platforms Anthropic's MCPB page names and #203's test covers; `linux` too, untested and on a Desktop beta [V/I]. Intel Macs can't be excluded in the manifest; there the install fails building cryptography (README.md:455) [V/I]. Windows on Arm: Desktop moved to an Arm build in 18.35363.0 (the changelog) [V]; op-mcp's clean-install test runs on `windows-latest` only (.github/workflows/install-smoke.yml:79) [V].
14. **The skill.** MCPB carries no skill [V]. Desktop and Cowork users get it from the plugin marketplace (whose server Chat and Cowork ignore, so no tool appears twice) or the zip [I]. ADR 0001 decision 13 is unchanged [I].

### D. A `python` bundle

The server and its dependencies inside the bundle. Compiled dependencies (pydantic-core, cryptography) tie it to one Python version and one platform, and Desktop ships Node, not Python, so the user needs that exact Python (github.com/modelcontextprotocol/mcpb/pull/158, maintainer comment of 2025-11-26; the MCPB page) [V]. Per-platform builds of a few MB each, and a Python the user installs: worse than A for users [I]. **Semver:** as C.

### E. Self-contained `binary` bundles (#204)

A frozen executable per platform: no uv, Python or package index at install, so it works offline [I]. Blocked on macOS: Desktop extracts files without the execute bit, so `binary` servers fail (mcpb#294, open; the fix in `pack`, #209, is unreleased) [V]; unpacked `binary` extensions aren't launched (mcpb#282, open) [V: the report]. A build per OS and architecture, and code-signing questions on macOS and Windows [I]. #204 is in the backlog for when the `uv` bundle proves unreliable or offline computers need it [V].

### F. Not an option here: a remote connector

claude.ai's custom connectors are remote servers that Anthropic's infrastructure reaches on the public internet (claude.com/docs/connectors/custom/add-unlisted.md) [V]. op-mcp's HTTP transport serves that (README.md:253-281) [V], but it needs a hosted deployment, not a per-user install. Out of scope.

### Technologies the options rely on

| Component | Version today | Latest | Declared range | Support horizon / end of life | Alternatives |
|---|---|---|---|---|---|
| MCPB manifest specification (C, D, E) | none (prototype: 0.4) | 0.4 on `main`; MANIFEST.md's header says 0.3; `latest` schema is 0.3 (Context) | `manifest_version: "0.4"` | none published; part of the MCP project since 2025-11 (the blog post); `main` quiet since 2026-04-22 [V] | the manual configuration (A); a plugin (B) |
| `mcpb` CLI, `@anthropic-ai/mcpb` (C 3 (a)) | none | 2.1.2, 2025-12-04 (the npm registry) | exactly 2.1.2, by lockfile | none published; no release in a year; unreleased fixes on `main` (signing, uv graduation) [V] | Python with `jsonschema` and `zipfile` (C 3 (b)) |
| Node.js, to run the CLI (C 3 (a)) | 22 in ci.yml (:184) | 26 is Active LTS (ADR 0001 §2) | 22, as ci.yml | 22: end of life 2027-04-30; 24: 2028-04-30; 26: 2029-04-30 (github.com/nodejs/Release, schedule.json) [V] | no Node (C 3 (b)) |
| Claude Desktop's extension host and its `uv` runtime (C) | 18.35363.2 (this Mac) | 18.35363.2, 2026-12-04 (the changelog) | `compatibility.claude_desktop`: none yet; the oldest version tested (C 6) | none published; auto-updating, renumbered from 1.x to 18.x in 2026 (the changelog); behaviour for `uv` bundles undocumented [V/I] | — |
| uv, as Desktop runs it (C) | Desktop's pin unknown (0.9.7 in March 2026, mcpb#203); or the user's own | 0.13.13, 2026-12-04 (github.com/astral-sh/uv/releases) | none: Desktop chooses it | pre-1.0, breaking minors, no LTS (ADR 0001 §2) [V] | — |
| Python 3.14 (A, C) | 3.14 (`.python-version`) | 3.15.2 (github.com/python/cpython tags) [V] | `>=3.14` (pyproject.toml:12); the bundle `>=3.14,<3.15` (C 1) | bug fixes until 2027-10, security until 2030-10 (PEP 745, ADR 0001 §2) [V] | 3.15 in 2.1 (ADR 0001 decision 6) |
| `actions/attest-build-provenance` (C 4 (c)) | v2.4.0, SHA-pinned (release.yml:531) | ADR 0001 §2 recommends `actions/attest` v4.2.2 in its place [V] | SHA pin | as ADR 0001 | none, or a checksum file |

No option sets or changes a version cap on a runtime dependency. The CLI pin is exact and moves only through Dependabot's pull requests [I].

### Open decisions

The record's open choices. The Decision section records what the maintainers decide; the Recommendation says which answers it proposes.

1. **The channel.** A (manual configuration), B (the plugin, not available today), C (a `uv` bundle), D (a `python` bundle) or E (binary bundles, #204)? If C, is A kept documented next to it, and does it ship in 2.0.0?
2. **Python in the bundle** (C 1). `.python-version` 3.14 with `requires-python >=3.14,<3.15`? Also `--python 3.14` in `args`? `compatibility.runtimes.python` set to the same range, or left out while its enforcement is unknown?
3. **Dependencies** (C 2). Fresh (a), constraints from `uv.lock` (b), or a lock in the bundle (c)? If pinned, does the audit cover the bundle's pins as it does the plugin's?
4. **Packing** (C 3). The official CLI pinned to 2.1.2, with Node in the release job, or Python with schema validation?
5. **Signing** (C 4). Unsigned, and with or without a GitHub attestation of the `.mcpb`?
6. **Release** (C 5). Built from the tag in release.yml, or bumped by release-please? Candidates' manifest version `X.Y.Z-rc.N`? A versioned or a constant file name?
7. **Testing** (C 6). The CI jobs proposed, and the manual check per candidate under #374 (Windows 11 EXE and MSIX, macOS, Chat and Cowork, with and without uv)? Is the Windows test a release gate for 2.0.0?
8. **Semver** (C 7). Is the bundle in the contract, and are its `name`, `display_name` and `user_config` keys breaking to rename?
9. **Start-up with bad settings** (C 8). Keep #279 decision 6 in every mode (a), a bundle mode (b) or a general lenient start (c)? Under (b) or (c): an environment variable or an option, and which error category?
10. **The address** (C 9). As today (a), #203 point 2 in all modes (b), scheme only (c), refuse page paths (d), or bundle only (e)? Is a sub-path named like an OpenProject route a risk worth handling?
11. **The 401 message** (C 10). One hint naming both places, or a bundle-only text?
12. **The organisation bundle** (C 11). A script with `--url` only, or also `--name`? Where is it documented: the README, or #187's overlay docs?
13. **Names** (C 12). The `display_name`, and with it the tools' names in Desktop and Cowork; the `user_config` keys.
14. **Platforms** (C 13). `darwin` and `win32`; `linux` now or after a test on the Linux beta?
15. **The skill** (C 14). Kept out of the bundle, with Desktop and Cowork users pointed to the plugin marketplace or the zip?
16. **#204.** Stays in the backlog, revisited on this record's triggers?

## Recommendation

**C, a `uv` bundle, in 2.0.0, with Python and the dependencies pinned as the other managed channels pin them, packed by the pinned official CLI, unsigned but attested, and checked by hand on Windows and macOS on each release candidate. #279's start-up rule stays.**

- **Why C.** It is the only route that gives Desktop chat and Cowork a local op-mcp with an install dialog and the token in the keychain (Context) [I]. B can't today; D is worse than A for users; E is blocked on macOS. A stays documented: it covers what a bundle can't (third-party deployments, the allowlist, Linux until tested), and it is the fallback if a Desktop update breaks the bundle [I].
- **Why it can be accepted with a thin upstream.** The bundle is a few files op-mcp writes; what op-mcp depends on is Desktop's host, which no choice here controls. The risk is that a Desktop release breaks installs; the candidate check (#374) and A as the fallback bound it [I]. The upstream's state (no release in a year, signing broken, the uv type experimental in the only release) is why the record revisits on an mcpb release, not a reason to wait: nothing indicates a release is coming [I].
- **Why pin.** ADR 0001 decision 7 made the plugin as reproducible as the image; a fresh bundle would reopen gap 3.17 for the channel meant for the least technical users, who can't tell a broken dependency release from a broken op-mcp [I]. (b) reuses the plugin's pins and their audit, and works through uv's own project resolution [V/I].
- **Why keep #279's rule (C 8 (a)).** The dialog requires both fields, and with the address normalised almost nothing invalid is left at start-up; the failures users will meet (a wrong token, a wrong host) come at the first call, where the error text already reaches Desktop's model (ADR 0006, Context) [I]. A bundle mode would add a setting under semver, a category question, a code path, and a signal that may not arrive (mcpb#297, Desktop's use of `args` unknown), to reverse a decision taken three days after #203's. This differs from point 3 of #203's decisions of 2026-12-03, taken before #279's of 2026-12-06 [V for the dates].
- **The answers this recommendation proposes to the open decisions:**
  - Q1: C in 2.0.0, with A kept in the README as the route for Linux, third-party deployments and organisations with the allowlist, and as the fallback;
  - Q2: `.python-version` 3.14 and `requires-python = ">=3.14,<3.15"` in the bundle, checked by tests/test_python_version.py; `--python 3.14` in `args` as well; `compatibility.runtimes` left out until the Windows and macOS test shows what Desktop does with it;
  - Q3: (b), `constraint-dependencies` written from the plugin's pins at build, so the existing audit covers them;
  - Q4: the official CLI, exactly 2.1.2, in `.github/mcpb/` with its lockfile and Dependabot, on Node 22 as ci.yml;
  - Q5: unsigned, with a GitHub attestation of the `.mcpb` and the README's `gh attestation verify` line for it;
  - Q6: built from the tag in release.yml from a committed `bundle/` template, no release-please file; `X.Y.Z-rc.N` for candidates; a constant name, `op-mcp.mcpb`, so the README can link `releases/latest/download/op-mcp.mcpb`;
  - Q7: as C 6; the Windows 11 and macOS check is part of #374 and gates the final release of 2.0.0. No answer is proposed on whether a Windows MSIX failure alone blocks it;
  - Q8: (a), in the contract, with a section in docs/versioning.md;
  - Q9: (a), #279's rule in every mode, no bundle mode;
  - Q10: (b), #203 point 2 in all modes, in 2.0.0 before the operator contract applies, with the cut logged; no answer is proposed on handling a sub-path named like an OpenProject route beyond documenting it;
  - Q11: one hint naming both places;
  - Q12: `--url` only, no `--name`. No answer is proposed on where it is documented;
  - Q13: the plugin's keys, `openproject_url` and `openproject_api_key`. No answer is proposed for the `display_name`; it should give readable tool names (letters, digits, `_`, `-`), and stays fixed once released;
  - Q14: `darwin` and `win32`; `linux` after a test on the Linux beta;
  - Q15: kept out of the bundle; the docs point Desktop and Cowork users to the plugin marketplace for the skill once the check confirms the server doesn't load twice;
  - Q16: #204 stays in the backlog.

## Decision

Empty while the status is Proposed. The maintainers write what they decided,
and say where it differs from the recommendation.

## Consequences

If the recommendation is accepted:

- **Work** (in #203, 2.0.0, unless named otherwise):
  - `bundle/`: the manifest template (manifest 0.4, `server.type: "uv"`, `mcp_config` with `uv run --directory ${__dirname} --python 3.14 …`, the two settings, the API token `sensitive`, `platforms` `darwin` and `win32`), `pyproject.toml` with `requires-python >=3.14,<3.15`, `.python-version`, the entry point, a small icon (under 16 KB compressed, for mcpb#281), `.mcpbignore`;
  - `scripts/build_bundle.py`: the version (semver-mapped for a candidate) and the pins from plugins/op-mcp/constraints.txt; `--url` for an organisation's bundle; tests with `example.com`;
  - `.github/mcpb/` with the CLI pinned and locked; dependabot.yml's npm `directories`, tests/test_supply_chain.py and audit.yml's patterns gain it;
  - release.yml: build, validate, pack and attest the bundle for finals and candidates; attach it in `make-public`; the dry run's patterns gain `bundle/` and `.github/mcpb/`; ci.yml validates the template on pull requests; install-smoke.yml starts the built bundle on three OSes;
  - settings.py: the address normalised (#203 point 2), with tests replacing test_settings.py:81-89's `op.example` case; transport.py: the 401 hint names Desktop's extension settings;
  - tests/test_python_version.py: the TODO(#203) done;
  - #374: the Windows 11 (EXE, MSIX) and macOS check of the bundle, in Chat and Cowork, with and without uv, including an update and a manual entry next to the bundle; the oldest working Desktop recorded in `compatibility.claude_desktop`;
  - docs: README.md (a Claude Desktop and Cowork section that leads with the bundle, the manual configuration after it, "remove the manual `openproject` entry or every tool appears twice", the update procedure, the organisation route, the allowlist and third-party limits, Intel Macs), docs/versioning.md (the extension section; how `OPENPROJECT_URL` is read; the bundle under *Dependencies* and *Pre-releases*), CONTRIBUTING.md (release assets; candidate step 4, :999), ENGINEERING.md (Purpose, :24; Distribution, :201-206), docs/manual-testing.md, landing/index.html (:355), and #187's overlay docs link the organisation bundle. tests/test_docs_links.py:125 changes if the README's "Connecting an MCP client (Claude Code, Claude Desktop)" heading is renamed.
- **Rules out:** a bundle mode that starts with invalid settings; a bundle that resolves dependencies fresh; signing with mcpb 2.1.2; renaming the bundle's `name`, `display_name` or settings outside a major.
- **Unchanged:** #279 decision 6; the tool interface and the output contract; ADR 0001 decisions 6, 7 (extended to the bundle) and 13; the plugin.
- **Semver:** a new, minor, artifact in 2.0.0, covered by docs/versioning.md from 2.0.0 on. Normalising the address accepts values refused today, and reinterprets an accepted address with a page path; in 2.0.0 that costs nothing, and the release notes say it.
- **Version caps:** none set or changed. The CLI is pinned exactly; Node and the attestation action follow ci.yml and ADR 0001.
- **Support:** bundle users get fixes only by installing a newer bundle, as only the latest release is supported (ADR 0001 decision 8); the README says how to update.
- **Signals that this is wrong before the revisit:**
  - a candidate check fails on Windows or macOS because of Desktop, not op-mcp, twice in a review period;
  - users report installs that pick another Python or other package versions than the pins;
  - Desktop names an extension's tools some other way, or drops bundles installed from a file;
  - users with a valid address and token still end with a server that won't start, which #279's rule leaves only in Desktop's log.

## Still unverified

- **How Desktop runs a `uv` bundle:** whether it uses `mcp_config.command` and `args` as written or its own `uv run`; which uv it pins today and which `UV_*` variables it sets; whether install runs `uv sync` up front; the start-up timeout while Python and the packages download; whether it honours `.python-version`, `requires-python`, `constraint-dependencies` and `--python`; whether it enforces `compatibility.runtimes.python`.
- **Whether Desktop's old pinned uv knows `constraint-dependencies`** and 3.14's current patch release.
- **The settings:** whether saving them restarts the server (mcpb#304); whether an update keeps them; whether an extension with required fields installs switched off; whether a pre-filled field must be edited (mcpb#310); where Windows keeps a sensitive value; whether the token shows in plain text (mcpb#244); whether `$` in a token is corrupted (mcpb#258).
- **Windows:** whether mcpb#281 and mcpb#283 are gone on 18.x builds, EXE and MSIX alike; Windows on Arm.
- **Tool names:** observed in Cowork on one Mac; Desktop chat's names, and whether a bundle and a manual entry both load, are unchecked.
- **Linux:** whether extensions install and run on the Linux beta.
- **The oldest Desktop that runs a `uv` bundle:** no source gives one.
- **Plugins:** whether Cowork asks for the settings of a `.mcpb` a plugin points at; whether Desktop's "Add marketplace" accepts a ref such as `@release`.
- **Signing:** whether `isDesktopExtensionSignatureRequired` really refuses every extension (mcpb#305 is read from code, not tried).
- **The address:** whether an OpenProject installed under a sub-path named like one of its routes exists; how `http://` servers are affected.
- **`privacy_policies`:** whether a bundle that connects only to the user's own OpenProject needs one.
- **The effort figures** are estimates.
