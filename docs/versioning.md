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

*OpenProject's own support:* OpenProject supports only its latest stable
release. It attempts critical security fixes only for the newest versions of
its last two minor releases, and it publishes no end-of-life dates
([statement on security](https://www.openproject.org/docs/security-and-privacy/statement-on-security/)).
op-mcp supports the older majors for compatibility, not because OpenProject
still patches them: a server on 15 or 16 can't expect security fixes. The
window itself is under review in #553.

- The client reads `coreVersion` from the API root once and reports it; an
  unknown version is not an error. OpenProject shows `coreVersion` only to
  **admin** API keys (checked on 15–18). Which endpoints a server offers is
  therefore read from its OpenAPI spec (`/api/v3/spec.json`), which any key can
  read; filter/field differences use try-and-fall-back. The version only adds
  detail ("this server runs 16.6.10") for admin keys. A `coreVersion` that
  doesn't start with MAJOR.MINOR ("dev", "18.x") is unknown too:
  `test_connection` says so instead of calling it supported, and the
  version-gated features fall back as for a hidden one.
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
  the reverse (except a *schema correction*, below); changing the category at
  the start of an error message
  (`Not found:`, `Invalid input:`, ...; see `openproject_mcp/tool_errors.py`);
- changing a published output schema, and with it the key structure of the
  JSON a result carries (`structuredContent`), so that a result valid under
  the new schema can be invalid under the previous release's (*Output
  schemas*, below): removing or renaming a field; changing a field's type,
  unit or meaning; making a non-null field nullable (except a *schema
  correction*, below); adding a value to an `enum`; removing or repurposing a
  notice code; changing the root shape; moving a fact from the structured
  content to the text only.

*Not breaking (minor or patch):*

- new tools; new optional parameters;
- widening a parameter: `int` to `int | str`, a value to a list of values, new
  allowed values;
- publishing an output schema on a tool that had none; in a published one, a
  new field (result objects are open, so a client that validates against a
  tool listing it cached still accepts the result), making a nullable field
  non-null, a new notice code or a new value in a string vocabulary (names of
  statuses, types, priorities and the like are strings, never an `enum`);
- new or clearer descriptions, those in output schemas included, and the
  server instructions every client receives (`openproject_mcp/instructions.py`,
  shown in [tools.md](tools.md)); tool annotations (hints such as
  `readOnlyHint`);
- everything about the **text** of an output or of an error message after its
  category: wording, layout, labels, emoji, field order, added fields,
  truncation. Markdown output is meant to be read by people and agents, not
  parsed. From 2.0.0 on, an agent acts on the form its client gives it.
  Claude Code's agent reads the structured content in place of the Markdown
  it read before: for it, the switch is a change of text, so it is not
  breaking. A client that gives its model only the text, such as Claude
  Desktop, has its agent act on the text, which carries the same facts as
  the structured content ([ADR 0006](adr/0006-text-and-structured-content-parity.md);
  *What a result holds*, below). That parity is an engineering rule, kept by
  tests, not a promise of this contract: a change that adds a missing fact to
  the text is a fix, and one that loses a fact from it is a bug, not a
  breaking change.

*Input schemas:* the structural part of the first two items above is
checked automatically by the schema-compatibility check
(`scripts/schema_compat.py`, #458), which CI runs on every pull request. It
applies the output schemas' rule (below) the other way round: a change is
compatible when every call valid under the previous release's input schema
is valid under the new one. So it fails, unless a commit marks the change
as breaking, a parameter removed or renamed, newly required, a type
narrowed, a value removed from an `enum`, a bound, length, format or
pattern added or tightened, the arguments closed to other parameters, a
nullable parameter made non-null, and a default changed or removed. A field
removed from an object open to other fields counts as removed: pydantic
ignores a field a model doesn't name. Tools tagged `experimental` in the
release are listed, never breaking (*Experimental tools*, below). A change
of meaning that rejects or reinterprets calls with the same schema is
judged in review.

*Error categories:* the text of a failed call starts with one of nine
categories, listed in `openproject_mcp/tool_errors.py` and in
[tools.md](tools.md). "Invalid input" means the request itself is wrong: the
schema rejected an argument, op-mcp found a value or a combination of values
it can't use, or OpenProject refused the request as invalid (400 or 422).
Changing the call can fix it. A fault of op-mcp, or a response from
OpenProject that op-mcp can't handle, is "Internal error": such as a value a
result model can't hold (below), or, from 2.0.0, a success answer that isn't
a JSON object (an HTML page, a JSON array or a bare string) or a read's empty
answer, whose message names `OPENPROJECT_URL` (#203; 1.x read those as an
empty result). A read is a GET, or a read of one of OpenProject's forms,
which goes over POST (#424). From 2.0.0 too, a create or an update whose
success answer holds no item (no body, or no ID) is "Internal error", whose
message says the item may have been created or changed and how to check
before retrying (#424, #431; 1.x reported a success, with no ID or with
empty fields); a delete's empty answer (`204 No Content`) is still its
success. A web page, such as a file storage's sign-in page, where
`download_attachment` was redirected to the file is "Internal error" too,
whatever its status (#421; 1.x returned the page as the file, or reported an
error status as OpenProject's; an error from the storage that isn't a page
keeps its status's category). A symbolic link loop in the caller's path to
`upload_attachment` or `download_attachment` is "Internal error" too until
3.0, though the caller's to fix: its message says so, and op-mcp logs it at
debug level as the caller's fault (#472); 3.0 moves it to "Invalid input"
(#587). One exception to the rule on categories, decided by the maintainers
on 2026-12-31 (#714): until 2.2.0, op-mcp on Windows gave some wrong paths to
those two tools another category than on macOS and Linux, because Windows
reports them with other error codes. A name that is too long or that Windows
can't store, a file where a folder should be, a folder in place of the file
and a path that isn't valid Unicode are "Invalid input" there too from 2.3.0
on, without waiting for 3.0. Calls that failed still fail. Until 2.0.0 some of those faults read "Invalid input" (op-mcp
reported every Python `ValueError` that way); 2.0.0 reports them as
"Internal error", a documented breaking change (#275).

*Output schemas* ([ADR 0002](adr/0002-output-contract.md), D2): from 2.0.0
on, a tool's output schema is part of the contract. Until then the schemas on
`main` can still change, because nothing is released from it before 2.0.0
(ADR 0001, decision 2). The rule is structural: a change is compatible when
every payload valid under the new schema is valid under the previous
release's schema. The lists above apply it, to each tool's schema and to the
shared `Page`, `Ref` and `Notice` models alike: a breaking change to one of
those is a major change for every tool that uses it. Every field published
in 2.0 is kept until 3.0, so a schema publishes what agents need and no more:
adding a field later is minor, removing one is major. The structural part is
checked automatically against the last release's schemas by the
schema-compatibility check (`scripts/schema_compat.py`, #321), which CI runs
on every pull request; changes of meaning and unit are judged in review.

*Schema corrections* ([ADR 0003](adr/0003-output-schema-corrections.md)): a
published schema that a supported OpenProject version already violates is
corrected in a **patch** release, not a major one. On that version the tool
already fails for clients that validate: op-mcp either sends a value outside
the schema (the server doesn't validate its results), or, more often, fails
the call with "Internal error" because the result model can't hold the value.
Widening the schema makes those calls succeed, and nobody who succeeded starts
to fail. All four conditions must hold:

1. On a supported OpenProject version, OpenProject's response provably
   violated the schema: op-mcp sent a value outside it, or failed the call
   with "Internal error" because of it. The evidence is a recorded fixture or
   an integration failure, linked in the issue. Turning that error into a
   success is covered too.
2. The fix only widens what the schema accepts for that field, for example by
   making it nullable: no rename, no new meaning, nothing else in the same
   change.
3. It is committed as `fix(<area>)`, and the CHANGELOG names the tool, the
   field and the OpenProject version.
4. The schema-compatibility check (#321) still flags it, and passes it only
   through a reviewed entry in `.github/schema-corrections.toml` that names
   the tool, the field and the widening.

Anything else stays breaking, including a field that "should have been
nullable" when no supported OpenProject version ever sent `null`.

*What a result holds* (ADR 0002, D1 and part 1): from 2.0.0 on, a successful
call returns the structured content and one Markdown text block rendered from
the same result model, so the text holds no fact the structured content lacks,
except as [ADR 0004](adr/0004-render-only-hidden-fields.md) allows: the
model's hidden fields, which the output schema and the structured content
leave out, hold only presentation flags, and values OpenProject sent or the
call gave, in the form the text prints them, whose facts the structured
content or the call's own arguments carry, save the one exception ADR 0004
names (a program's or portfolio's kind, which `get_project` gives). The rule
holds the other way round too
([ADR 0006](adr/0006-text-and-structured-content-parity.md)): every fact the
structured content carries is readable in the text, IDs of references
included, a timestamp to its date in a list and to the precision the payload
carries in a detail. A fact may stay in one form only under an exemption of
four kinds, each listed with its reason: ADR 0004's forms; a value a list
abridges, saying so, and its detail tool gives whole; a notice's code and
field, which its message says in words; and ADR 0004's workspace kind. A value the call gave, which the text echoes,
is no exemption: the text states the published value. No tool or parameter
description, server instruction or skill reference points at a part of one
form only, such as a JSON field path or "the footer". This departs on
purpose from the MCP specification, under which a tool that
returns structured content SHOULD also return it serialized as JSON in a
`TextContent` block: the Markdown is what op-mcp's answers, skill and tests
are built on, and a second block with the JSON would roughly double the
tokens of clients that forward every block.
The text block stays outside the contract (above). A failed call returns
`isError` with text content only, its category first, and no structured
content. No result carries op-mcp's own `_meta`.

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
  on `127.0.0.1:8000`; `--host` and `--port` win over `MCP_HTTP_HOST` and
  `MCP_HTTP_PORT`, port `0` picks a free port, and an empty host listens on
  every interface, IPv4 and IPv6. (SSE was removed in 2.0.0.)
- **Settings,** from the environment and one settings file (`--env-file`,
  otherwise `.env` in the current directory; the environment wins), by
  their exact upper-case names: `OPENPROJECT_URL`, `OPENPROJECT_API_KEY`,
  `OPENPROJECT_PROXY`, `LOG_LEVEL`, `MCP_API_KEYS`,
  `MCP_ALLOW_UNAUTHENTICATED`, `MCP_ALLOWED_HOSTS`, `MCP_HTTP_HOST`,
  `MCP_HTTP_PORT` and `OP_MCP_FILES_DIR`, with the meanings, defaults and
  accepted values the README and [docs/http-server.md](http-server.md) give.
  `OPENPROJECT_URL` is the address of OpenProject (#203): `https://` is
  added when it has no scheme; it is cut
  before the first path segment named like an OpenProject page (`projects`,
  `work_packages`, `my`, `admin`, `api`), so an address copied from such a
  page is cut back to the instance address, and any other path is kept, so
  one copied from another page is not; a query, a fragment and trailing
  slashes are dropped. An address with a user name or password in it is
  refused (#437): op-mcp signs in with `OPENPROJECT_API_KEY` only. op-mcp
  logs the address
  it uses at start-up, never the token. The settings file sets op-mcp's
  settings only: it is not copied into the process environment, and a
  warning names any other variable it holds. Every setting is checked when `op-mcp`
  starts, on every transport (`--host` and `--port` too), and when the entry
  point's server object is first used: an invalid value stops it with a
  message naming the variable, never its value. Without `MCP_API_KEYS`,
  `op-mcp` refuses to serve HTTP unless `MCP_ALLOW_UNAUTHENTICATED=1`.
  Listening on any address other than loopback (`127.0.0.0/8`, `::1`,
  `localhost`; the empty host is every interface), it refuses to serve HTTP
  without `MCP_ALLOWED_HOSTS`. `MCP_ALLOWED_HOSTS` is a comma-separated list
  of host names, IP addresses and `*.`-patterns (`*.example.com`), or `*`,
  which turns the Host check off and leaves the Origin check on.
  `FASTMCP_SERVER_AUTH` is not supported: set without `MCP_API_KEYS`, it
  makes `op-mcp` refuse to serve HTTP, even with
  `MCP_ALLOW_UNAUTHENTICATED=1`.
- **Over HTTP:** every request, `/health` included, is checked before the
  client key:
  - its `Host` (the port aside; `X-Forwarded-Host` is not read) must be
    `localhost`, `127.0.0.1`, `::1`, the address the request arrived on, or
    a name in `MCP_ALLOWED_HOSTS`, otherwise 421;
  - its `Origin`, when it has one, must be its own (`scheme://Host`), or a
    loopback origin on a loopback `Host`, otherwise 403. Under
    `MCP_ALLOWED_HOSTS=*`, a request whose `Host` only `*` allows gets 403
    for any `Origin`.

  Then clients send their key as `Authorization: Bearer <key>` or
  `X-API-Key: <key>`; a missing or wrong key gets 401. `GET` and `HEAD
  /health` answer 200 with `{"status": "ok"}`, without a key. `/mcp` is
  stateless: the server assigns no `Mcp-Session-Id` and needs none, and
  `GET` and `DELETE /mcp` answer 405.
- **The Docker image** `ghcr.io/ls-instruments/op-mcp`: tags `X.Y.Z`, `X.Y`,
  `X` and `latest` for final releases, and only `X.Y.ZrcN` for a release
  candidate (see *Pre-releases* below); `linux/amd64` and
  `linux/arm64`; it runs as UID and GID 10001, serves `--transport http` on
  port 8000 (`MCP_HTTP_PORT`) of every interface (`MCP_HTTP_HOST=0.0.0.0`,
  so it needs `MCP_ALLOWED_HOSTS`), and its healthcheck calls `/health`.
- **The embedding entry point:** the server object `openproject_mcp.server:mcp`,
  with its tools, its instructions and the client-key check. The Host and
  Origin checks and stateless HTTP are `op-mcp`'s, not the object's. How it
  is served (FastMCP's `fastmcp run`, FastMCP Cloud, `mcp.http_app()`) is
  outside the contract.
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
and that op-mcp passes on: which protocol revisions are served, the bodies
and headers of the 405 answers, and FastMCP's own `FASTMCP_*` settings (other
than `FASTMCP_SERVER_AUTH`, which op-mcp refuses, above; none of them makes
`op-mcp` keep HTTP sessions or changes its Host and Origin checks). FastMCP
reads those itself, from the environment and from `.env` in the current
directory; `--env-file` doesn't reach them. When an op-mcp release changes
any of them, its release notes name the change.

## The plugin and the skill

The Claude Code plugin (`plugins/op-mcp/`) and the project-management skill
in it share op-mcp's version (#185): each release pins the server to its own
version and ships the skill written for that version's tools, so the three
always match. Users get them from the `release` branch, which moves only to
the tags of final releases.

- *Breaking:* renaming the plugin, its marketplace, its MCP server
  (`openproject`, part of every tool's name: `mcp__plugin_op-mcp_openproject__…`),
  its settings (`openproject_url`, `openproject_api_key`) or the skill
  (`openproject-project-management`, which organisations' overlay skills
  name: [skill overlays](skill-overlays.md)); making a new setting required.
- *Not breaking:* the skill's text and how it is organised, like a tool
  description; new optional settings; a newer server, which arrives with the
  plugin's version.

## The Claude Desktop extension

From 2.0.0, each release, candidates included, has the Claude Desktop
extension `op-mcp.mcpb` among its files (ADR 0007): an MCP Bundle that
Desktop installs and starts with its own uv, pinned to the release's op-mcp
version and dependencies. It supports macOS and Windows (the manifest's
`platforms`, `darwin` and `win32`; ADR 0007, Q14). The bundle is unsigned and
has a GitHub artifact attestation.

- *Breaking:* renaming its `name` (`op-mcp`, the key Desktop and an
  organisation's upload identify it by), its `display_name` (`op-mcp`, part
  of every tool's name: `mcp__op-mcp__…`), or its settings
  (`openproject_url`, `openproject_api_key`, the plugin's names); making a
  new setting required; dropping a platform.
- *Not breaking:* the settings' titles and descriptions; the icon; new
  optional settings; a newer server, which arrives with the extension's
  version.
- *The version:* the manifest's `version` is op-mcp's in semver form, `X.Y.Z`,
  and `X.Y.Z-rc.N` for a release candidate `X.Y.ZrcN`, so that an organisation's
  "Upload new version" accepts each later release.
- *Claude Desktop:* the manifest's `compatibility.claude_desktop` declares
  the oldest Claude Desktop the extension supports: the oldest a release
  candidate's client check passed on, `>=18.57950.2` from 2.1.0 (the
  versions are in `tests/desktop_versions.toml`). Raising it is not
  breaking, though an older Desktop may then refuse the extension (the
  maintainers' decision on #462): the release notes say so.
- *Python:* the bundle pins its own: `.python-version` and `requires-python`
  `>=3.14,<3.15`, op-mcp's one supported Python
  ([ENGINEERING.md](../ENGINEERING.md#python)). It moves with
  `.python-version`, in a minor release.
- *Updates:* Desktop doesn't update an extension installed from a file; users
  install the newer release's file. As for every channel, only the latest
  release gets fixes.

## Dependencies

op-mcp is an application: `uvx`, the Docker image and the plugin each install
it with its own Python and its own copy of its dependencies, so nobody else's
code has to agree with its version ranges. The Docker image, the plugin and
the Claude Desktop extension install the versions in the release's `uv.lock`
(the extension through `constraint-dependencies` written from the plugin's
pins, and a `uv.lock` of its own checked against the release's); `uvx op-mcp`
and `pip` resolve the newest versions the ranges allow.

- **Ranges:** `pyproject.toml` declares the packages op-mcp imports, each with
  a floor and a cap on the next major (ADR 0001, decision 7), and one it
  doesn't import, caio, only to cap it
  ([ADR 0009](adr/0009-hold-caio-below-1.md)); every cap names
  the issue it is reviewed in, and the six-monthly horizon check looks at
  each ([CONTRIBUTING.md](../CONTRIBUTING.md#horizon-check)).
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
- **Security fixes:** from 2.0.0 on, a fix for a known vulnerability is
  released within the deadlines in [SECURITY.md](../SECURITY.md#deadlines)
  (ADR 0001, decision 10).

## Pre-releases

Every release is first published as a release candidate, `X.Y.ZrcN` (#286;
PEP 440, the same string on PyPI, in the git tag `vX.Y.ZrcN` and in the image
tag; no alpha, beta or dev releases), for testing in real MCP clients.

- **No compatibility promise:** a release candidate may change in any way
  before its final release, and the rules above apply from the final release
  on.
- **Only when asked for:** the image gets only its own tag, `X.Y.ZrcN`, never
  `X.Y`, `X` or `latest`; a release candidate is never GitHub's latest
  release; the plugin's `release` branch doesn't move, so the plugin gets one
  only from its own marketplace ref (`LS-Instruments/op-mcp@vX.Y.ZrcN`); and
  uv installs one only when the requirement names it (`op-mcp==X.Y.ZrcN`).
  Its Claude Desktop extension, `op-mcp.mcpb` with the version
  `X.Y.Z-rc.N`, is attached to its GitHub pre-release only, so
  `releases/latest/download/op-mcp.mcpb` stays the latest final release's.
- **What it is:** the `main` commit it was made from, plus its version. A
  final release ships only when `main` has no releasable change since its
  last release candidate's base; otherwise a new candidate comes first.
