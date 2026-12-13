# Versions

Recipes for a project's versions: milestones, releases, or one development
round each. Every write below follows the two hard rules in SKILL.md: propose
a change set first, verify after.

## Read a version

- `list_versions(project_id)`: the project's own versions and those other
  projects share with it, each with its status, its sharing and the project
  that defines it.
- `get_version(version_id)`: one version.
- Its work packages: `list_work_packages(version_ids=[<id>],
  active_only=false)`; only the open ones: `active_only=true` (the default).

## Rename or re-date a version

- `update_version(version_id, name=...)`. The version keeps its ID and its
  work packages, so nothing needs to be reassigned. Verify with
  `get_version`, and with `list_work_packages(version_ids=[<id>],
  active_only=false)`, which lists the same work packages as before.
- Dates: `start_date`, `due_date`. To empty a date or the description, name
  it in `clear` (`start_date`, `due_date`, `description`).

## Share a version with other projects

`update_version(version_id, sharing=...)`, or `sharing` on `create_version`:

- `none`: only its own project;
- `descendants`: its subprojects too;
- `hierarchy`: its ancestors and its subprojects;
- `tree`: every project of its project tree;
- `system`: every project.

Who may set which: `system` needs an OpenProject administrator; `hierarchy`
and `tree` need the *Manage versions* permission in the tree's root project
as well. When OpenProject refuses a value, the error says so: report it and
ask, don't try other values on your own. Verify from the other side:
`list_versions(project_id=<subproject>)` lists a version shared with it.

**Narrowing the sharing** (towards `none`, in the order above) makes
OpenProject remove the version from every work package in a project the new
sharing no longer reaches, without asking. The version's own project never
loses it. Before proposing it:

1. List the version's work packages in every project:
   `list_work_packages(version_ids=[<id>], active_only=false)`, without
   `project_id`. It answers a page at a time: follow the next page's
   `offset` until the list is whole.
2. In the change set, under the sharing change, name each one in a project
   the new sharing won't reach (ID, subject, project): they lose the
   version. With none, say so.
3. After the change, `update_version`'s answer lists the work packages
   OpenProject removed the version from: compare them with the change set
   and report them. If it says the version had too many work packages to
   check, list them again as in step 1. Both lists hold only the work
   packages the API key can see: say so when the user may have work the
   key can't see.

**Moving a project under another parent**
(`update_project(project_id, parent_id=<new parent>)`) can do the same,
without asking. After the move, OpenProject removes a version from every
work package in a project the version's sharing no longer reaches. That
covers work in the moved project and its subprojects using a version from
elsewhere, and work elsewhere using a version of the moved projects. A
`system` version is never removed. Before proposing the move:

1. Name the versions at risk:
   - from `list_versions(project_id=<project>)` for the moved project and
     each subproject: those of a project outside the moved ones, other
     than `system`;
   - the moved projects' own versions shared `hierarchy` or `tree`, which
     other projects may use.

   From each one's sharing (above) and the new parent, work out which
   projects it still reaches after the move.
2. List each of those versions' work packages, as in step 1 of "Narrowing
   the sharing", and name in the change set each one in a project the
   version won't reach (ID, subject, project). With none, say so. The lists
   hold only the work packages the API key can see: say so when the user
   may have work the key can't see.
3. `update_project`'s answer doesn't list them. After the move, list each
   version's work packages again: those in the change set that are missing
   lost their version. Report them.

## Close or lock a version

Lock a version at the last review of a round (it takes no new work
packages), and close it when the round ends. OpenProject closes a version
even while some of its work packages are still open, and doesn't say so:
this check is the only guard.

1. Read the version and its open work packages: `get_version(version_id)`,
   then `list_work_packages(version_ids=[<id>], active_only=true)`, every
   page of it. Open or closed is each status's own setting, not its name
   (a status named "Done" can be an open one): that list picks by it, and
   says for every work package whether its status is closed.
2. Show the change set: the version, with its status before → after, and
   under it every open work package (ID, subject, status, assignee). Ask
   what happens to each: it stays in the version, moves to another version
   (`update_work_package(version_id=<next>)`), or is closed. Moves go in a
   change set of their own, before the close; closing a work package is
   destructive and goes in its own change set too (SKILL.md, "Two hard
   rules"). Never close or move one the user didn't approve. With no open
   work package, say so in the change set.
3. After the go-ahead: `update_version(version_id, status="locked")` or
   `status="closed"`.
4. Verify: `get_version` shows the new status, and
   `list_work_packages(version_ids=[<id>], active_only=true)` shows only the
   open work the user chose to leave in it.

To reopen a version, `update_version(version_id, status="open")`.

## Delete a version

A delete can't be undone, so it goes in a change set of its own (SKILL.md,
"Delete"). OpenProject refuses to delete a version that work packages still
use, closed ones and those of projects it is shared with included, and
answers with its reason.

1. List them: `list_work_packages(version_ids=[<id>], active_only=false)`,
   without `project_id`, so the projects it is shared with count too.
2. If there are any, propose first, in a change set of its own, to move each
   to another version (`update_work_package(version_id=...)`) or to empty its
   version (`update_work_package(clear=["version"])`).
3. Then `delete_version(version_id)`, confirmed on its own. Verify:
   `get_version` answers that the version isn't found.

## The version's wiki page

A version can link a wiki page, but the API doesn't offer it, so give the
user the click path: in the project, *Project settings* → *Versions*, edit the
version, pick the page in the *Wiki page* field (it lists the project's wiki
pages by title) and save. The page must exist first.
