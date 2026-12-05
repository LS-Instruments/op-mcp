# Versioning and compatibility

The compatibility contract: which OpenProject versions op-mcp supports, and
how its MCP tool interface is versioned. [CONTRIBUTING.md](../CONTRIBUTING.md)
has the short version for contributors; [ENGINEERING.md](../ENGINEERING.md) has
the reasons behind it.

## OpenProject servers

**The last four major versions, rolling.** Today that is **14–17**. When a new
major ships, the oldest drops out of the CI matrix and the supported range in
the README.

- The client reads `coreVersion` from the API root once and reports it; an
  unknown version is not an error. OpenProject shows `coreVersion` only to
  **admin** API keys (checked on 14–17). Which endpoints a server offers is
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

## Dependencies

What op-mcp requires of its dependencies is not part of the tool interface,
so changing it is not breaking in itself. A dependency move is judged by what
users see:

- *Patch:* a refreshed `uv.lock` (what CI and the Docker image use), and a
  higher minimum version in `pyproject.toml` that a patch needs, such as a
  security fix.
- *Minor:* any other higher minimum, or a new major version of a dependency,
  as long as the tool interface, the error contract and the plugin stay as
  above. If they change, the rules above decide.
- *Python:* its own rules ([ENGINEERING.md](../ENGINEERING.md#python)): a new
  version moves in its own minor release.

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
