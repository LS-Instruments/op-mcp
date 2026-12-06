---
name: acme-openproject-conventions
description: Acme's own conventions for project management in Acme's OpenProject (https://openproject.example.com, instance name "Acme Projects"), on top of the openproject-project-management skill. Use it together with that skill whenever someone at Acme plans, loads, changes, reports on or deletes work in Acme's OpenProject. It holds only what is particular to Acme, namely the work package types and statuses, how projects and work are named, who owns what and the reporting rhythm. The method, the two hard rules and the order of calls come from openproject-project-management.
compatibility: Needs the openproject-project-management skill and the op-mcp MCP server, major version 2, connected to Acme's OpenProject. An example overlay from the op-mcp repository; Acme is a fictional organisation.
metadata:
  version: "1.0.0"
  owner: "Acme Project Office"
  checked-with: "op-mcp 2"
---

# Acme conventions for OpenProject

This skill holds what is particular to Acme. Everything else comes from
the **openproject-project-management** skill: the two hard rules (propose
before you write, verify after you write), the order of calls that keeps
dates right, re-running without duplicates, deletes, the change-set and
report formats. Load it first and follow it. A client may list it with a
prefix, such as `op-mcp:openproject-project-management` (the op-mcp plugin in
Claude Code) or `anthropic-skills:openproject-project-management` (uploaded
to claude.ai, seen from Claude Code). It is the same skill.

Where the two skills differ, Acme's names and conventions below win. They
may change a default of the general skill (an assignee, the report layout)
and never loosen it: nothing here allows a write without a change set the
user approved.

## Does this apply?

`test_connection` reports the instance name. If it is **Acme Projects**,
follow this skill as well. If it names another instance, Acme's conventions
don't apply there: say so, and follow openproject-project-management alone.

## Types

The roles of the general skill's core model have these type names at Acme.
Resolve their IDs with `list_types(project_id)` in each project, as the
general skill says: IDs differ between projects and change when an
administrator recreates a type, so they are never written down here.

| Role in the general skill | Acme type | Notes |
|---|---|---|
| Phase | Workstream | One per team or stream of work. |
| Task | Task | |
| Task whose result leaves Acme | Deliverable | Always has a due date. |
| Milestone | Milestone | |

If a project lacks one of these types, its setup is incomplete: tell the user
and ask before using another type in its place.

## Statuses

| Status | Meaning at Acme |
|---|---|
| New | Not started. |
| In progress | Someone works on it. |
| Blocked | Waiting on something outside the project; the description says what. |
| In review | Finished, waiting for its owner to accept it. |
| Closed | Accepted by its owner. |
| Rejected | Won't be done. Kept, with the reason in a comment. |

Acme's workflow moves work to Closed only from In review: check the
transitions with `get_work_package_allowed_values`, as the general skill
says, before proposing a status change.

**Acme keeps its history.** When the user wants work gone, propose setting it
to Rejected, with the reason as a comment, before proposing a delete. Delete
only when the user asks for a delete after that, following the general
skill's rules for deletes.

## Naming

- **Projects**: the name in title case ("Checkout Redesign"); the identifier
  is the team's code and the short name, lowercase, joined by dashes
  (`web-checkout-redesign`). Team codes: `web`, `ops`, `hw`, `pmo`.
- **Where projects go**: every new project is a subproject of its team's
  portfolio project (`web-portfolio`, and so on). Propose it with
  `parent_id` set to that project's numeric ID, found with
  `list_projects(name_contains=...)`; the user can still ask for something
  else.
- **Subjects**: the item codes of the general skill, with the workstream's
  letter (`A1`, `B3`); milestones `MS1`, `MS2`; deliverables `D1`, `D2`.
- **Versions**: one per quarter, named by the quarter (`2027-Q1`).

## Owners

- **Workstreams** have one owner each. The first line of the description is
  `Owner: <name>`, and the owner is the assignee when they are a project
  member (`list_memberships(project_id)`).
- **Milestones** belong to the project lead: the member with the role
  Project lead in `list_memberships(project_id)`. Propose them as the
  milestone's assignee even when the user names no owner; at Acme this
  replaces the general skill's default of leaving it unset. If there is no
  project lead, ask.
- **Tasks and deliverables**: assign them only when the user names an owner,
  as in the general skill.
- **Outside parties** (customers, suppliers) are never assignees: write
  `Owner: <party> (external)` in the description instead.

## Reporting

- **Weekly status**, on Monday morning, for the week before: the general
  skill's weekly status, with all its sections. In delivery, group the work
  by workstream, each with its Blocked items first. Among the impediments,
  put the Blocked items first, each with what it waits for. A report run on
  Monday also catches that morning's updates: check, as the general skill's
  caveats say, that work counted as done was closed within the week.
- **Project news**: the weekly status also goes out as project news in each
  project.

## What isn't here

This skill doesn't repeat the general one, and it names as few tools as it
can, so that op-mcp's releases rarely touch it. If something isn't covered
here, openproject-project-management decides.
