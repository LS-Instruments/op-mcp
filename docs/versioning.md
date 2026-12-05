# Versioning and compatibility

The compatibility contract: which OpenProject versions op-mcp supports, and
how its MCP tool interface, its operator interface (how it is run and
configured) and its dependencies are versioned. [CONTRIBUTING.md](../CONTRIBUTING.md)
has the short version for contributors; [ENGINEERING.md](../ENGINEERING.md) has
the reasons behind it.

## OpenProject servers

**The last four major versions, rolling.** Today that is **15–18**. When a new
major ships, the oldest drops out of the CI matrix and the supported range in
the README.

*Support window:* dropping the oldest major this way is a **minor** change,
named in the release notes; so is adding the new one. op-mcp keeps working
with a dropped major until something stops it, but no longer tests it or
fixes problems that only it has.

- The client reads `coreVersion` from the API root once and reports it; an
  unknown version is not an error. OpenProject shows `coreVersion` only to
  **admin** API keys (checked on 15–18). Which endpoints a server offers is
  therefore read from its OpenAPI spec (`/api/v3/spec.json`), which any key can
  read; filter/field differences use try-and-fall-back. The version only adds
  detail ("this server runs 16.6.10") for admin keys.
- Version differences live in **one compat module**
  (`openproject_mcp/compat.py`), preferring feature detection with fallback
  over version-number checks.
- Features newer than the oldest supported version (e.g. sprints, 17.3+) fail
  with a clear "not available on OpenProject X" message instead of a raw
  400/404.
- Integration tests run against one disposable container per supported major
  (nightly and on pull requests touching the client/tools).
- [compatibility.md](compatibility.md), generated from the code, lists each
  tool's minimum OpenProject version.

## The MCP tool interface

The tool interface could change freely **until the first published release**
(1.0.0, #52). From then on it follows semantic versioning, as defined below
(#138). The interface clean-ups decided before the freeze are milestone
Wave 3b.

*Breaking, so only in a major version (with a CHANGELOG entry and, where
possible, deprecation first):*

- removing or renaming a tool, or a parameter;
- changing a parameter's type or meaning in a way that rejects or reinterprets
  calls that worked: narrowing a type or a set of allowed values, making an
  optional parameter required, changing a default;
- reporting as success what used to be reported as an error (`isError`), or
  the reverse; changing the category at the start of an error message
  (`Not found:`, `Invalid input:`, ...; see `openproject_mcp/tool_errors.py`);
- changing an output schema, where a tool publishes one (none does today: the
  tools return text, #147), or the key structure of a JSON output.

*Not breaking (minor or patch):*

- new tools; new optional parameters;
- widening a parameter: `int` to `int | str`, a value to a list of values, new
  allowed values;
- new or clearer descriptions, and the server instructions every client
  receives (`openproject_mcp/instructions.py`, shown in [tools.md](tools.md));
  tool annotations (hints such as `readOnlyHint`);
- everything about the **text** of an output or of an error message after its
  category: wording, layout, labels, emoji, field order, added fields,
  truncation. Markdown output is meant to be read by people and agents, not
  parsed.

*Experimental tools* are outside semantic versioning: they may change or go
away in a minor release. They carry the FastMCP tag `experimental`, say so at
the start of their description, and are marked in [tools.md](tools.md). No tool is experimental at present: the
weekly report tool, the last one, was removed in 1.1.0.

*Conventions the contract relies on:* on update tools, an omitted or `null`
parameter means "unchanged", and fields are cleared only through an explicit
`clear` list. Deprecation means the old name keeps working for at least one
minor release, with a warning line in its output and a CHANGELOG entry, before
it is removed in the next major.

## The operator interface

How op-mcp is run and configured follows semantic versioning too, from 2.0.0
on (ADR 0001, decision 4). The interface is:

- **The command:** `op-mcp` with `--transport stdio` (the default) or
  `--transport http`, `--host`, `--port`, `--env-file`, `--version` and
  `--help`. Over HTTP, MCP is served as streamable HTTP at `/mcp`, by default
  on `0.0.0.0:8000`. (SSE was removed in 2.0.0.)
- **Settings,** from the environment and one settings file (`--env-file`,
  otherwise `.env` in the current directory; the environment wins):
  `OPENPROJECT_URL`, `OPENPROJECT_API_KEY`, `OPENPROJECT_PROXY`, `LOG_LEVEL`,
  `MCP_API_KEYS`, `MCP_ALLOW_UNAUTHENTICATED`, `MCP_HTTP_HOST`,
  `MCP_HTTP_PORT` and `OP_MCP_FILES_DIR`, with the meanings and defaults the
  README gives. Without `MCP_API_KEYS`, `op-mcp` refuses to serve HTTP unless
  `MCP_ALLOW_UNAUTHENTICATED=1`. `FASTMCP_SERVER_AUTH` is not supported: set
  without `MCP_API_KEYS`, it makes `op-mcp` refuse to serve HTTP, even with
  `MCP_ALLOW_UNAUTHENTICATED=1`.
- **Over HTTP:** clients send their key as `Authorization: Bearer <key>` or
  `X-API-Key: <key>`; a missing or wrong key gets 401. `GET` and `HEAD
  /health` answer 200 with `{"status": "ok"}`, without a key.
- **The Docker image** `ghcr.io/ls-instruments/op-mcp`: tags `X.Y.Z` for every
  release and `X.Y`, `X` and `latest` for final ones; `linux/amd64` and
  `linux/arm64`; it runs as UID and GID 10001, serves `--transport http` on
  port 8000 (`MCP_HTTP_PORT`), and its healthcheck calls `/health`.
- **The embedding entry point:** the server object `openproject_mcp.server:mcp`,
  with its tools, its instructions and the client-key check. How it is served
  (FastMCP's `fastmcp run`, FastMCP Cloud, `mcp.http_app()`) is outside the
  contract.
- **The MCP protocol revisions served:** today `2024-11-05`, `2025-03-26`,
  `2025-06-18` and `2025-11-25` through the `initialize` handshake, and
  `2026-07-28` without one. See *Set upstream* below.

*Breaking, so only in a major version:*

- removing or renaming a command-line option, a transport, a setting, a
  header, an endpoint (`/mcp`, `/health`) or the entry point;
- a new required setting; a changed default that changes what a running
  deployment does (an address, a port, what is accepted without a key);
- refusing what used to be accepted: a setting's value, a client key, a
  request that authenticated;
- in the image: a different user, port, default command or healthcheck, a
  tag scheme that drops a tag, or a dropped platform.

*Not breaking:* new optional settings, options or endpoints; the text of log
lines, of the startup line and of error messages; new image tags.

*Set upstream, so not covered:* behaviour that the MCP SDK or FastMCP decide,
and that op-mcp passes on: which protocol revisions are served, how long an
idle HTTP session lives (today 30 minutes) and how many sessions may be open
(today 10,000), and FastMCP's own `FASTMCP_*` settings (other than
`FASTMCP_SERVER_AUTH`, which op-mcp refuses, above). When an op-mcp release
changes any of them, its release notes name the change.

## The plugin and the skill

The Claude Code plugin (`plugins/op-mcp/`) and the project-management skill
in it share op-mcp's version (#185): each release pins the server to its own
version and ships the skill written for that version's tools, so the three
always match. Users get them from the `release` branch, which moves only to
released tags.

- *Breaking:* renaming the plugin, its marketplace, its MCP server
  (`openproject`, part of every tool's name: `mcp__plugin_op-mcp_openproject__…`)
  or its settings (`openproject_url`, `openproject_api_key`); making a new
  setting required.
- *Not breaking:* the skill's text, like a tool description; new optional
  settings; a newer server, which arrives with the plugin's version.

## Dependencies

op-mcp is an application: `uvx`, the Docker image and the plugin each install
it with its own Python and its own copy of its dependencies, so nobody else's
code has to agree with its version ranges.

- **Ranges:** `pyproject.toml` declares the packages op-mcp imports, each with
  a floor and a cap on the next major (ADR 0001, decision 7); every cap names
  the issue it is reviewed in.
- **Tested at both ends:** CI tests the locked versions; the *Newest
  dependencies* workflow tests the newest versions the ranges allow, which a
  fresh install gets, and every dependency at its floor. A release inside the
  ranges that breaks only op-mcp's tests gets a shim in the tests, not a
  tighter range; one that breaks op-mcp itself is fixed in op-mcp. A range
  narrower than the next major is set only on purpose: for fastmcp, after it
  breaks op-mcp's contract in a minor release twice within a year (decision 7).
- **Versioning:** changing a range, or the locked versions, is not breaking by
  itself; what a new dependency version changes for clients or operators is
  judged by the rules above, and what it changes upstream is named in the
  release notes. Moving to the next Python is a minor release
  ([ENGINEERING.md](../ENGINEERING.md#python)).
