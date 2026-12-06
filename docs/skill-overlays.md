# Your organisation's conventions on top of the skill

The `openproject-project-management` skill
([plugins/op-mcp/skills/openproject-project-management/](../plugins/op-mcp/skills/openproject-project-management/SKILL.md))
is a general method: it works on any OpenProject instance, and so it knows
nothing about yours. Your organisation has its own instance URL, type and
status names, naming rules and owners. Put them in an **overlay**: a small
skill of your own that holds only those facts and defers everything else to
the general skill. Don't fork the general skill.

The example overlay for a fictional organisation, Acme, is
[docs/examples/skills/acme-openproject-conventions/SKILL.md](examples/skills/acme-openproject-conventions/SKILL.md).
Copy it and replace Acme's facts with yours.

## Why an overlay, not a fork

- **The general skill changes with op-mcp.** Each op-mcp release ships the
  skill written for its tools ([versioning](versioning.md#the-plugin-and-the-skill)).
  A copy you edited stops getting those changes, and drifts from the tools
  it calls.
- **Two skills that say the same things differently confuse the agent.** If
  your copy and the original are both installed, both match the same
  requests, and the agent gets two versions of each rule.
- **An overlay stays small.** Your conventions are a page of facts; the
  method is the rest. Reviewing a page when your conventions change is easy.

## What goes in an overlay

In the overlay, only what is particular to your organisation:

- **When it applies**: your organisation and instance, in the description,
  and how to recognise the instance (the instance name `test_connection`
  reports).
- **Types**: your type names for the general skill's roles (phase, task,
  milestone), and any types of your own.
- **Statuses**: their names, what each means, and the workflow rules the
  agent should know.
- **Naming**: project identifiers, where new projects go, subject codes,
  version names.
- **Owners**: who owns phases and milestones, how outside parties are
  recorded.
- **Your own habits**: the reporting rhythm, and anything you do differently
  (for example, rejecting work instead of deleting it).

Everything else stays in the general skill: the two hard rules (propose
before writing, verify after), the order of calls that keeps dates right,
re-running a plan without duplicates, deletes and what goes with them, the
change-set and report formats, and which server to use when OpenProject's own
MCP server is connected too.

Rules for writing one:

- **Say that it adds to the general skill.** The overlay's description names
  `openproject-project-management`, and its body says to load it first and
  follow it. In Claude Code with the op-mcp plugin, the general skill is
  called `op-mcp:openproject-project-management`.
- **Say which one wins.** Your names and conventions win where the two
  differ; they may narrow the general skill (a default, an extra check), never
  loosen it. Nothing in an overlay should allow a write without an approved
  change set.
- **Names, not IDs.** Write type and status names, and let the agent resolve
  the IDs with `list_types` and `list_statuses`, as the general skill does.
  IDs differ between instances and projects, and change when an
  administrator recreates a type; names are what your people use.
- **Name few tools.** Every tool an overlay names is something to check
  when op-mcp renames one (only in a major release). Describe the convention
  and let the general skill pick the calls.
- **Narrow description.** Name your organisation and instance in the
  description, so the overlay loads for your work and not for anybody
  else's. Keep it within the limits a skill upload accepts: at most 1,024
  characters, no `<` or `>`.
- **No secrets.** A skill is plain text that every user of it can read: no
  API keys, and nothing you wouldn't show everyone who has it.

## Make yours from the example

1. Copy `docs/examples/skills/acme-openproject-conventions/` to a folder
   named after your skill, for example `example-corp-openproject-conventions/`.
   The folder name and the `name` in the frontmatter must match: lowercase
   letters, digits and single dashes.
2. Rewrite the description: your organisation, your instance URL and
   instance name, and the sentence that it is used together with
   `openproject-project-management`.
3. Replace Acme's tables and lists with your types, statuses, naming rules,
   owners and reporting. Delete the sections you don't need; the general
   skill covers them.
4. Set `metadata.version` to your overlay's own version, and the op-mcp major
   you checked it against in `compatibility` and `metadata.checked-with`.
5. Try it: ask the agent to propose a small plan in a test project and check
   that the change set uses your type names, codes and owners.

## Installing it next to the general skill

Install both skills: the overlay doesn't contain the method.

- **Claude Code.** The op-mcp plugin installs the general skill (README,
  [Claude plugin and skill](../README.md#claude-plugin-and-skill)). Put the
  overlay folder in `~/.claude/skills/` for yourself, in `.claude/skills/` of
  a repository your team shares, or in a plugin of your organisation's own
  marketplace.
- **claude.ai.** Zip the folder so the zip holds the folder itself, the way
  op-mcp's release builds the general skill's zip:

  ```bash
  cd docs/examples/skills
  zip -r -X acme-openproject-conventions.zip acme-openproject-conventions
  ```

  Then upload it the way the README describes for the general skill
  (Customize → Skills → **+** → Create skill → Upload a skill).

Don't put your overlay inside op-mcp's plugin: a changed copy of the plugin
is a fork by another name, and a plugin update installs op-mcp's folder
without your skill.

## The update model

- **The general skill updates with op-mcp.** Its `metadata.version` is
  op-mcp's version, and it arrives with each release: through the plugin's
  updates in Claude Code, or by uploading the new zip in claude.ai. Its text
  isn't part of the semver contract ([versioning](versioning.md#the-plugin-and-the-skill)):
  a minor or patch release can improve it, and your overlay keeps working
  because it doesn't repeat it.
- **The overlay updates with your conventions.** It changes when your
  organisation renames a type or status, changes a naming rule or moves an
  owner; give it a new `metadata.version` then.
- **It rarely needs a change for op-mcp.** It names few tools, and op-mcp
  renames or removes a tool only in a major release, whose release notes
  list it. When a new major comes out, read its breaking changes, check the
  tools your overlay names, and update `checked-with`. Between majors there
  is nothing to check.

## Why the example isn't in the plugin

The example lives under `docs/examples/`, not in `plugins/op-mcp/skills/`,
because everything in the plugin's `skills/` folder is installed for every
user of the plugin: Acme's conventions would load in other organisations'
sessions. The release's skill zip holds only the general skill for the same
reason.

`tests/test_skill.py` checks the example as it checks the plugin's skills:
the frontmatter a skill upload accepts, and that every tool, parameter and
value it names exists. It also checks that the example defers to the general
skill by its current name, and that its URLs are on `example.com`.
