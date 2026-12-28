# Projects from a template

Recipes for starting a project as a copy of a template project: the same
work packages, categories, versions, members, boards and views, without the
manual setup. A copy is a write like any other, so it follows the two hard
rules in SKILL.md: propose a change set first, verify after.

## Plan a project from a template

1. **Find the template**: `list_projects(name_contains=...)`, and check its
   identifier, since names aren't unique. Check that the new identifier is
   free: `list_projects(name_contains=<identifier>, active_only=false)`
   (archived projects count).
2. **Choose the parts with the user.** `copy_project` copies every part the
   server offers unless `copy` names some; `copy=[]` copies none, only the
   project itself. The parts depend on the OpenProject version: an unknown
   one is refused with the list of those the server offers. Say what
   leaving a part out takes with it: without `members`, a work package with
   an assignee or an accountable isn't copied at all on OpenProject 15 and
   16 (the answer lists each one), and from 17 on comes out without them,
   which OpenProject doesn't say. A category whose default assignee isn't a
   member of the copy isn't copied either, and its work packages lose their
   category: to keep such categories, copy `members` too.
3. **Propose** it as one change-set row: the template (ID and name), the new
   name and identifier, the parent, and the parts copied and left out.
   Without `parent_id`, the copy keeps the template's parent (top level if
   the template has none, or if you may not create subprojects in its
   parent): give `parent_id` to put it elsewhere. Copying needs the
   permission "Copy projects" ("Duplicate projects" in OpenProject 18) in
   the template, and "Create subprojects" in the parent.
4. **After approval**, run `copy_project(template_id, name, identifier,
   parent_id, copy)`. It waits up to a minute for OpenProject's copy, then
   reads the new project back.
5. **Verify** from the answer: the new project's ID, its identifier and its
   parent; the parts copied and left out, with how many of each the
   template holds; what OpenProject reported it couldn't copy; and the
   notices. Then read the work: `list_work_packages(project_id=<new ID>,
   active_only=false)`, and `list_memberships(project_id=<new ID>)` when
   members were copied. Report the new project's ID and identifier, the
   parts left out, and any notice.
6. **Adapt the copy** to the new project as a new change set: dates,
   assignees (members to add first, with `create_membership`), names that
   still say the template's.

## A copy that is still running or failed

- **Cancelled or timed out**: the copy keeps running in OpenProject. Don't
  copy again: look for it with `list_projects(name_contains=<identifier>)`.
- **Still running** after the wait: OpenProject finishes it in the
  background. Don't copy again: check later with
  `list_projects(name_contains=<identifier>)`, then `get_project` on the
  project it finds, and verify as above.
- **Failed**: the error gives OpenProject's reason and the copy job's
  status. Check with `list_projects(name_contains=<identifier>,
  active_only=false)` whether a project was made anyway before proposing a
  retry.
