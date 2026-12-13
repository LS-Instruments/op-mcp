---
name: openproject-project-management
description: Project management in OpenProject through the OpenProject MCP server (op-mcp). Use when the user wants to turn a plan into phases, tasks, milestones and dependencies in OpenProject, load or update a plan, create a project or copy one from a template, re-parent or restructure work packages, add or remove dependencies, delete work, log time, plan sprints or versions, add members, post project news, check status or write a status report. Load it before calling any of the server's write tools, because it sets a propose-before-write and verify-after-write discipline and the order of calls that keeps dates right. Use it even when the user doesn't say "OpenProject" but is planning or tracking project work that belongs in their OpenProject instance.
license: MIT
compatibility: Needs the op-mcp MCP server, the same version as this skill, connected to an OpenProject instance. OpenProject 18 and later also has its own MCP server; if it is connected as well, or instead, see the section Which server.
metadata:
  version: "2.0.1"  # x-release-please-version
---

# OpenProject project management

A working method for managing projects in OpenProject with the tools of the
OpenProject MCP server (op-mcp). Tools are named here without a prefix, e.g.
`create_work_package`. Depending on how the server was installed, a client
lists them with a prefix, such as `mcp__<server>__create_work_package` or
`mcp__plugin_<plugin>_<server>__create_work_package`: they are the same
tools. If OpenProject's own MCP server is connected too, or instead, read
the section Which server, near the end, before the first call.

The server's own instructions, which every MCP client receives, describe what
OpenProject does by itself: how it stores relations, when it reschedules work
packages, which dates a new work package inherits, what a delete takes with
it, and the defaults of the list tools. This skill is the method built on
those facts. Each tool's description gives the details of that call.

## Two hard rules

The user owns the tracker and its data. A write they didn't expect is costly
to find and awkward to undo.

1. **Propose before you write.** Never create, update, re-parent, relate,
   close or delete anything (projects included) without first showing the
   user a change set (format below) and getting an explicit go-ahead. Reads
   (listing, searching, verifying) need no approval.
2. **Verify after you write.** Read the result back (work packages,
   children, relations, dates, scheduling mode) and check that it matches the
   plan. Report what changed with IDs, **including what OpenProject changed on
   its own**: op-mcp's write answers list the fields it set and the other
   work packages it rescheduled. If a side effect breaks the plan (a fixed
   date moved), propose the fix as a new change set; don't correct it
   silently.

**Destructive actions** (any delete, and closing work) go in a change set of
their own, confirmed on its own. Besides the destructive rows, it holds only
the edits that repair what they leave behind: description updates, pins, and
the replacement relation when you change a relation's type or direction. Any
other create or update, even one from the same request, goes in a separate
change set. Before asking, name everything that goes with the delete:
descendants, relations, logged time (see "Delete" below).

**Pre-approval.** When the user approves a batch up front ("go ahead and
create all of these"), that removes the wait, not the change set: still print
the change set, and for deletes the full list of what will go, as visible text
before the first write. A change set that exists only in your reasoning has
not been shown. The approval covers that batch only; anything new, including
fixes for side effects found after writing, goes back to rule 1.

**A call that fails inside an approved batch.** If the corrected call does
exactly what the approved row says (same item, same fields and values), run
it. If the fix changes anything the user approved, or the call can't be
fixed, stop before the remaining rows: report what was applied, with IDs, and
propose the rest as a new change set. A re-run then matches what exists.

## Core model

- **Project**: the container.
- **Phase**: a parent that groups related work (a workstream).
- **Task**: a unit of work, a child of a phase.
- **Milestone**: a checkpoint with a single date, gated by the tasks it
  depends on.
- **Dependency**: "B follows A": A must finish before B starts.
- **Assignee**: left unset unless the user says who owns what.

In OpenProject these are work packages of different **types**, nested with a
parent, and linked with `follows` relations. Type names and IDs differ between
instances: the phase type may be called "Phase", "Summary task" or something
else. Resolve them with `list_types(project_id)` every time; if no type
clearly fits a role, ask the user. Never hard-code IDs.

## Conventions

- **Item codes in the subject.** If the plan has codes (A1, B2, MS1), keep
  them at the start of the subject: items sort and cross-reference cleanly,
  and a re-run can match them.
- **Descriptions carry the context** the fields don't: the owner (a person,
  team or outside party), open questions, and the dependency list in plain
  text, so an item makes sense outside a Gantt view. **Keep that list in
  step:** a change set that adds or removes a dependency also updates the
  description that mentions it.
- **Assignees** must be project members (`list_memberships(project_id)`).
  Leave them unset unless the user names owners; record ownership in the
  description instead.
- **Fixed dates are pinned**: a deadline or a date the user calls fixed, on
  an item that has or will get a predecessor, because dependencies move work
  packages. Dates you derive from durations aren't pinned: check them in the
  answers instead. The change set says how each fixed date is kept.

## Start of a session (reads)

1. `test_connection`: the server reaches OpenProject.
2. `check_permissions`: which user the API key belongs to; its ID is "me" in
   requests like "my work".
3. `list_projects(name_contains=...)`: the project's numeric ID. Names aren't
   unique, so check the identifier. Tools take the numeric ID
   (`get_project` also accepts the identifier).
4. As needed: `list_types(project_id)`, `list_statuses`, `list_priorities`,
   `list_memberships(project_id)`, `list_users`.

## Create a project

1. Check it doesn't exist: `list_projects(name_contains=<name or identifier>,
   active_only=false)`. Archived projects count, because identifiers must be
   unique among them too.
2. Propose, as a change set:
   - `name` as the user gives it;
   - `identifier`: lowercase words joined by dashes; it becomes the URL;
   - `public=false` unless the user says otherwise;
   - `parent_id` only when the user asks for a subproject.
3. After approval, create it; verify with `get_project`; report the numeric ID
   and the identifier. From a template: [references/projects.md](references/projects.md).

## Load a plan

1. **Map** the plan to the core model: phases, tasks, milestones,
   dependencies, fixed dates, owners.
2. **Resolve** the project and type IDs, and **check for existing work**
   (see "Re-run" below), so a second run doesn't create duplicates.
3. **Propose** the change set, including the date pins and the side effects
   you expect: successors moving, a parent taking its children's dates, and,
   from OpenProject 15 on, a phase still in manual scheduling switching to
   automatic when it gets its first child.
4. **Apply in this order**, because the order decides the dates:
   1. **Phases**, without dates. You need their IDs as parents.
   2. **Tasks and milestones**, with `parent_id` = the phase (milestones
      usually stay top-level). Within a phase, create the **children without
      dates first, then the dated ones**: a child created without dates takes
      its parent's current dates, and the parent gets dates from its first
      dated child.
   3. **Relations**: `create_work_package_relation(from_id=<later>,
      to_id=<earlier>, type="follows")`, for each task chain and for each
      milestone and its gating tasks. Use `follows`, not `precedes`: a
      `precedes` relation reads back the other way round, so it wouldn't match
      your change set (so do `blocked`, `duplicated`, `partof` and
      `required`, read back as `blocks`, `duplicates`, `includes` and
      `requires`).
   4. **Pins**: for each milestone or task whose date the plan fixes,
      `update_work_package(work_package_id, schedule_manually=true,
      start_date=D1, due_date=D2)` (a milestone: the same day twice). Do this
      **after** the relations: from OpenProject 15 on, a predecessor added
      later switches the work package back to automatic scheduling and moves
      it. Pinning last holds on every version.
5. **Verify** (below) and report.

Independent calls within a step can run in parallel, except the
dateless-before-dated order inside a phase. Each step needs the IDs of the
previous one.

**Durations.** A successor without dates gets a start date from its
predecessor but no due date, so a chain of undated tasks carries no durations,
and an unpinned milestone at its end lands far too early. Give every
task a start and due date (ask the user for durations), or say in the change
set that later dates are placeholders.

## Verify (reads)

- `list_work_packages(project_id, active_only=false, page_size=100)`: count
  and list everything; use `offset` for more than 100.
- `list_work_package_children(work_package_id=<phase>, page_size=100)`: the
  nesting.
- `list_work_package_relations(work_package_id)`: each relation's type and
  direction (its from and to work packages, as OpenProject stored them).
- `get_work_package` on every milestone and pinned item: its date and
  scheduling mode show whether the pin held.
- op-mcp's write answers: compare every field OpenProject set and every
  work package it rescheduled with the plan. If an answer says it couldn't
  check what OpenProject changed, nothing is listed: read the dates yourself
  (`get_work_package` on the successors and the parent).

Report the IDs created, every side effect, and anything that doesn't match
the plan.

## Re-run without duplicates

Before creating, look for what already exists with
`list_work_packages(project_id, active_only=false)` or
`search_work_packages(query, project_id, active_only=false)`: both hide
closed work unless `active_only=false`. Match each plan item on the exact
subject, type and parent, not on search hits: the search matches parts of
subjects, so "A1" also finds "A10". Compare relations (type, From, To), pinned
dates and scheduling modes too. Show the result as a change set whose rows
are "exists #id, no change" or the missing create, relate or pin. If nothing
is missing, show the empty change set and say so.

## Change work

1. Read each item you change with `get_work_package`: its parent, dates,
   scheduling mode and description (the list tools give no description and
   no scheduling mode). The change set's "before" comes from that read. Restate
   the request as concrete operations, with the description edits and date
   pins they imply.
2. **Check allowed values first** when changing status, type, project,
   assignee or version: `get_work_package_allowed_values(work_package_id,
   status_id=..., type_id=..., project_id=...)` previews the change without
   saving it. The workflow decides which statuses a work package can move to:
   the allowed statuses are the transitions from the saved status, even with
   another status proposed, so check them again after the update.
3. Propose the change set; apply; verify; report.

How to make common changes:

- **Re-parent**: `update_work_package(work_package_id, parent_id=<new
  parent>)`; to make it top-level, `clear=["parent"]`. First read the new
  parent's relations with `list_work_package_relations`, whatever its
  scheduling mode, and those of each parent above it scheduled
  automatically, stopping before the first one scheduled manually (that
  one's predecessors don't count). If none of them follows a work package
  with dates, a child without dates keeps none and changes neither parent's
  dates. If one does, a child without dates gets a start date after that
  predecessor, even under a new parent scheduled manually, and a due date
  too if it kept a duration (its dates were cleared). A child scheduled
  automatically can move to that date too; but under a new parent scheduled
  manually, a child with predecessors of its own is placed by those alone.
  Then a child scheduled automatically left with no predecessor, its own or
  one of a parent above it scheduled automatically (here a new parent
  scheduled manually doesn't count), can switch to manual with the dates it
  has, as can one whose predecessors came only through its old parent. A child
  with dates, or one that just got them, can change the span of each parent
  scheduled automatically, the old one and the new, and of each above
  them, all the way up (spans as in "Move a date in a chain": the old
  parent's without the child, the new one's with it). An old parent scheduled
  automatically that keeps no child becomes a leaf: it moves to the first
  working day its predecessors allow (its own and those of each parent
  above it, counted as above), earlier or later, and keeps its duration;
  with none, it can switch to manual with its dates. From OpenProject 15
  on, a new parent still in manual scheduling, with no other child and no
  predecessor, its own or one of a parent above it scheduled automatically,
  switches to automatic. From the child and each parent whose dates may
  change, walk on as in "Move a date in a chain", and list what moves with
  its expected dates before → after. List both parents' dates, and the
  child's, in the side effects, even when they don't change.
- **Empty a field**: name it in `clear` (`assignee`, `parent`, `version`,
  `start_date`, `due_date`, `description`). A parameter left out is left
  unchanged; it never empties a field.
- **Change a relation's type or direction**: delete it and create a new one.
  `update_work_package_relation` changes only `lag` and `description`.
- **Move a date in a chain**: a successor scheduled automatically starts
  the first working day after its latest predecessor finishes, each
  relation's lag (in working days) added, and keeps its duration. Its
  predecessors include those of each parent above it scheduled
  automatically, stopping before the first one scheduled manually (its
  predecessors don't count). So it moves, earlier or later, when the item
  you change is or becomes that latest predecessor, and stays while another
  predecessor still finishes later. A successor scheduled manually keeps
  its dates. A parent scheduled automatically isn't placed by its
  predecessors: it spans all its descendants (its children, theirs, and so
  on), from the earliest date of any of them to the latest, and its
  successors move with it. So a successor with children doesn't move as a
  block: each child below it scheduled automatically is placed by the rule
  above, its own predecessors counted with its parents', and keeps its own
  duration; one held by a later predecessor of its own stays. When an item
  moves, each parent above it can change, all the way up: one scheduled
  manually keeps its dates, but one scheduled automatically above it still
  spans the item.
  List every item that moves, parents and children included, with its
  expected dates before → after, and each that stays (scheduled manually,
  or held by a later predecessor, its own or a parent's); check them in the
  answer. The instance's non-working days and a work package's
  working-days setting aren't shown, so the new dates are expected ones. If
  an item's new due date, plus the relation's lag, reaches or passes the
  start of a successor scheduled manually, or of a child scheduled manually
  below a successor scheduled automatically, the dependency no longer
  holds: OpenProject neither moves that item nor warns. Say so in the
  change set, with both dates, and offer
  the options (move the pinned date, unpin it, or shorten or reorder the
  chain) without choosing one: the user's choice is a change set of its
  own. To find these items, walk before proposing, from the item you change
  and from each item that moves in turn, until no new item comes up:
  - list its successors with `list_work_package_relations`, and call it on
    each successor too, whether or not it moves: an answer shows only the
    relations of the item it was called for, so the successor's own answer
    shows its other predecessors and each relation's lag. When the walk
    goes on from that successor, the same answer lists its successors:
    don't call it again. Read those predecessors' dates with
    `get_work_package`: a predecessor can be closed or in another project,
    which `list_work_packages` hides by default or doesn't list. One
    `list_work_packages(project_id, active_only=false)`, paged, will do
    when they are all in that project;
  - read each item the walk reaches with `get_work_package`, for its
    scheduling mode (the list tools don't show it) and its parent. Stop at
    a successor or child scheduled manually: nothing moves through it to
    its successors or its children;
  - read the parent of each successor scheduled automatically and of each
    item that moves, then every parent above it, to the top: past one
    scheduled manually, which keeps its dates, one scheduled automatically
    still spans the item. One scheduled automatically can move, so walk on
    from it: its relations, read then, also show its predecessors. They
    hold back each successor scheduled automatically below it, unless a
    parent scheduled manually stands between them: count them with that
    successor's own, and read their dates as above, except those the walk
    has already read;
  - list the children of each parent scheduled automatically that the walk
    reaches with `list_work_package_children`, those that don't move
    included: its new span runs from the earliest date of all its
    descendants, after the move, to the latest. A child scheduled
    automatically already spans its own; one scheduled manually may not.
    So read each child's mode with `get_work_package`, unless the walk
    already has, list the children of each one scheduled manually, and go
    on down the same way;
  - list the children of each successor scheduled automatically with
    `list_work_package_children`, and of each child that moves in turn, and
    treat each child as a successor: read it with `get_work_package`, call
    `list_work_package_relations` on each one scheduled automatically for
    its own predecessors, and place it by them and its parents', as above.
    For a successor with children, that one answer serves the step above
    too: don't call it twice;
  - don't guess the mode or leave it to check after the write.
- **Unpin**: `update_work_package(work_package_id, schedule_manually=false)`
  lets the item follow its predecessors again. It can move to the date they
  allow: say so in the change set, and read its dates in the answer. A work
  package with neither predecessors nor children can stay manual; the answer
  says so.
- **Add a task to a phase that has dates**: a child created without dates
  takes the phase's dates. Ask for its dates, or list that in the change
  set.

## Delete

Deletes can't be undone. Ask for confirmation of a list that names
everything that will go, item by item:

- **A work package**: it takes its descendants and the time logged on them
  with it, and every relation of the deleted items. Before asking, walk the
  tree with `list_work_package_children`, run `list_work_package_relations`
  on each item that goes and `list_time_entries(work_package_id)` on each, and
  name them all, with "no time logged" for each item without time, the
  deleted parent included. Then read with `get_work_package` each surviving
  item at the other end of those relations, and any other whose description
  may name an item that goes: the list tools show no descriptions. That
  read also shows each survivor's scheduling mode: say for each whether it
  keeps its dates. One that loses only successors keeps them, as does one
  scheduled manually. One scheduled automatically, without children, that
  loses a predecessor may move to the date its other predecessors allow:
  its own, and those of each parent above it scheduled automatically,
  stopping before the first one scheduled manually. Run
  `list_work_package_relations` on each such survivor, for the
  predecessors it keeps (the answers for the items that go show only their
  own relations), and read its parents as in "Move a date in a chain". One
  left with no predecessor, its own or a parent's, can switch back to
  manual with the dates it has. A survivor with children keeps its mode
  and spans its descendants: the predecessor is lost by each child below
  it scheduled automatically, and by theirs in turn, down to one scheduled
  manually. List them with `list_work_package_children` and treat each as
  a survivor without children (one with children of its own, the same
  way). Read the work package you delete with `get_work_package` for its
  parent, and read that parent and every parent above it, to the top: one
  scheduled automatically takes its dates from the descendants it keeps,
  as in "Move a date in a chain", and one that keeps no child becomes a
  leaf, as in "Re-parent". From each item that may move, parents
  included, walk on as in "Move a date in a chain", and list what moves
  with its expected dates before → after. Put an edit of each
  description that names an item that goes, and any pins the
  survivors need, in the same change set. When one item that goes follows
  another that goes, delete that relation first with
  `delete_work_package_relation` (it goes anyway): OpenProject before 16
  fails the delete otherwise.
- **A relation**: the successor loses a predecessor. One without children
  left with none, its own or one of a parent above it scheduled
  automatically (stopping before the first one scheduled manually), can go
  back to manual scheduling with the dates it has at that moment; one that
  keeps some may move to the date they allow. A successor with children
  keeps its mode and spans its descendants: each child below it scheduled
  automatically, and theirs in turn, loses the predecessor, and moves or
  goes back to manual the same way. Update a description that lists the
  dependency in the same change set.
- **A project**: it takes all its work packages and subprojects. Before
  asking, list them (IDs and subjects, with the totals): `list_work_packages(project_id, active_only=false)`,
  `list_projects(parent_id=<project>, active_only=false)` (again for each
  subproject found), and the logged
  time per work package (`list_time_entries` has no project filter). OpenProject
  may finish the deletion in the background: verify with
  `list_projects(name_contains=<identifier>, active_only=false)`, and if the
  project still shows, check again shortly instead of deleting again.

After the delete, read the answer: it lists what went with the work package,
what was kept, and the work packages that lost a predecessor or successor.

## Status and reports

Reads only, so no approval is needed. For a quick status of a plan:
`list_work_packages(project_id, active_only=false)`, grouped by phase with
`list_work_packages(project_id, parent_id=<phase>, active_only=false)`, and
the open predecessors from `list_work_package_relations` (an open
predecessor means blocked), and `get_work_package` on each milestone for its
date and scheduling mode. Print per phase a table
`| ID | Subject | Status | Start | Due | Blocked by |`, the milestones with
their date and scheduling mode, the **next actionable** work (open, not
blocked) and the open tasks **without a due date**.

For weekly reports, stand-ups, executive summaries, sprint reviews and
project news, follow [references/reporting.md](references/reporting.md).

## Change-set format

Present proposed writes as a table the user can scan and approve:

```
Proposed changes to <project>:

| # | Action | Item                | Type      | Key fields / before → after             |
|---|--------|---------------------|-----------|-----------------------------------------|
| 1 | create | A1 Obtain specs     | Task      | parent: Phase A; owner: customer        |
| 2 | update | #123 B4             | Task      | status: New → In progress               |
| 3 | relate | MS1 follows A1      | follows   |                                         |
| 4 | update | MS1                 | Milestone | pin date 2027-03-01 (manual scheduling) |

Expected side effects: without row 4, MS1 moves to the next working day
after A1 finishes, possibly earlier than 2027-03-01.

Reply to approve, or tell me what to change.
```

List the side effects you expect, so the user approves them knowingly.
Destructive rows come in a change set of their own (with the edits they
need), each naming what goes with it.

## Report after writing

Right after verifying, and before the next request:

```
| # | Action | Item | ID | Result |     one row per change-set row

Side effects reported by OpenProject:
- #id subject: field before → after   every work package OpenProject changed
                                      on its own, from the write answers
Mismatches with the plan: ... (or "none")
```

Never say "listed above" unless it is.

## Mistakes to avoid

- **Dependency direction**: `from_id` is the later work package in
  `follows`. Check the from and to work packages in the change set and in
  the read-back.
- **Fixed dates drifting**: a new predecessor can move its successor. Pin
  after relating, and re-check pinned dates after every relation change.
- **Lists that hide things**: the server instructions give each list tool's
  defaults for closed work and paging. When a check must see everything, pass
  `active_only=false` and page with `offset` where the tool takes it.
  `list_work_packages(project_id)` also includes the work of subprojects.
- **Progress filters**: `percentage_done_min` and `percentage_done_max` skip
  work whose progress was never set, so `percentage_done_max=0` may miss
  untouched work. Use statuses for "not started".
- **Failed calls**: op-mcp's error starts with a category such as "Not
  found" or "Invalid input" (the call itself is wrong). Read it, fix the
  call, and don't retry blindly. "Internal error" is a fault of op-mcp, not
  of the call: report it instead of trying other values. After an "Internal
  error" on a write, check whether the change was made (get or list it)
  before retrying: OpenProject may have applied it.

## Which server

OpenProject 18 and later has its own MCP server, built into OpenProject.
Twelve of its tools have the same names as op-mcp's, with other parameters
and answers. The tool names in this skill and its references are op-mcp's.
Tell the servers apart by their other tools: op-mcp's has `test_connection`
and `list_work_package_children`; OpenProject's has neither, but has tools
to search labels and to read a work package's form.

- **Both connected:** make the calls this skill names with op-mcp's tools:
  the steps above rely on op-mcp's answers. Use OpenProject's own server
  only for what op-mcp has no tool for, such as labels and custom fields,
  and say which server you used.
- **Only OpenProject's own server:** the two hard rules, the core model, the
  order of calls and the change-set and report formats still apply. Map each
  call to its tools by their descriptions, and expect these differences:
  - it sends no server instructions: what this skill says OpenProject does
    by itself (successors moving, a parent taking its children's dates) is
    all you have, so read dates back instead of assuming them;
  - its write answers don't list what OpenProject changed on its own: after
    every write that can move dates, read back the successors, the parent
    and the children;
  - it has no list of children and no parent filter: read the parent with
    its `search_work_packages` at the full level of detail and follow the
    `children` links;
  - its updates need the work package's current lock version: read the work
    package first; on a conflict, read it again and re-send only the fields
    you are changing, and if someone else changed one of them, ask the user
    before overwriting it;
  - a call that fails in OpenProject (not found, invalid, a stale lock
    version) is not flagged as an error: it returns an ordinary result with
    an `error` field holding OpenProject's message, without op-mcp's
    categories. Check every answer for it before you treat a write as done;
  - it can't create, change or delete projects, create versions, delete
    work packages, manage memberships, news or attachments, or read sprints
    and the backlog: say so instead of working around it.

## References

- [references/requests.md](references/requests.md): example requests a
  project manager types, with the tools that answer them.
- [references/reporting.md](references/reporting.md): report recipes and
  shapes, caveats, project news, and a report filed on a wiki page.
- [references/versions.md](references/versions.md): rename, share, lock,
  close or delete a version, and its wiki page.
