"""The MCP server instructions: OpenProject's behaviour across tools (#183).

MCP clients pass ``instructions`` to the model alongside the tool list, so
these lines reach every client (Claude Desktop, Claude Code, others) whether
or not a skill is installed. They hold facts about what OpenProject does, not
a working method: the project-management skill holds the method and refers
here (docs/versioning.md lists the instructions as non-breaking text).

Keep them short and true on every supported OpenProject version. Name a
version only where an integration test checks it. Every tool and parameter
named here must exist: tests/test_instructions.py checks it.
"""

from openproject_mcp.tool_errors import CATEGORIES

_CATEGORY_LIST = ", ".join(CATEGORIES[:-1]) + " or " + CATEGORIES[-1]

INSTRUCTIONS = f"""\
op-mcp works on one OpenProject instance through its API. Each tool's \
description covers that call; these are the behaviours of OpenProject that \
span several calls.

IDs
- The tools take numeric IDs. Look them up by name first: \
list_projects(name_contains), list_users, list_types(project_id), \
list_statuses, list_priorities. Type, status and priority names and IDs \
differ between instances.
- A work package can also be named by a project-based ID such as 'PROJ-42' \
(OpenProject 17.4+): pass it as given, in its case, without looking up the \
numeric ID first.

Relations and scheduling
- OpenProject stores the reverse types (precedes, blocked, duplicated, \
partof, required) as their counterpart, with the two work packages swapped: \
"A precedes B" is read back as "B follows A", "A blocked B" as "B blocks A". \
create_work_package_relation, update_work_package_relation, \
get_work_package_relation and list_work_package_relations give each \
relation's two work packages as OpenProject stored them, from and to: take \
the direction from those.
- A new predecessor moves its successor after it, and work packages further \
down the chain can move too. From OpenProject 15 on, this happens even when \
the successor had dates and was scheduled manually: it switches to automatic \
scheduling. On OpenProject 14, a manually scheduled successor keeps its \
dates. A successor \
without dates gets a start date but no due date.
- update_work_package(schedule_manually=true) pins a work package's dates, \
but from OpenProject 15 on, a predecessor added later switches it back to \
automatic. Set it after adding the relations.
- Removing a work package's last predecessor can switch it back to manual \
scheduling: it keeps its current dates and no longer moves with the chain.
- A new work package can start in manual scheduling, and a work package with \
neither predecessors nor children can stay manual even when \
schedule_manually=false is passed (the answer says so). get_work_package \
shows the scheduling mode.

Dates and hierarchy
- A child created without dates gets its parent's current dates.
- A parent scheduled automatically takes its dates from its children.
- A milestone has a single date. In create_work_package give it as \
start_date or due_date; in update_work_package pass start_date and due_date \
as the same day.
- OpenProject can send a work package whose parent the API key can't see \
as one without a parent. In list_work_packages and search_work_packages it \
then has no Parent line, like a top-level one, and no_parent_only keeps it; \
get_work_package reads its parent as "none (top-level, or one you can't \
see)".

Deleting
- delete_work_package also deletes the work package's descendants, their \
relations and the time logged on them. From OpenProject 17.7 on, descendants \
in projects where the API key may not delete work packages are kept, without \
their parent. Nothing deleted through these tools can be restored.

Lists
- list_work_packages, search_work_packages and list_backlog_work_packages \
show only open work packages unless active_only=false. In \
list_work_packages, status_ids replaces active_only, and overdue_only lists \
open work only, whatever active_only says. \
list_sprint_work_packages shows open and closed work by default. \
list_projects hides archived projects unless active_only=false.
- list_work_packages, search_work_packages, list_work_package_children, \
list_sprints and list_news return a page at a time: pass offset for the \
next one. list_sprint_work_packages and list_backlog_work_packages return \
only the first page (up to 100). list_projects returns every project in \
one answer, and says if a safety limit cut the list. The other list tools \
take no offset.

Answers
- Write tools report what OpenProject did that wasn't asked for: fields it \
set on its own, other work packages whose dates or scheduling mode it \
changed, and for a delete, what was deleted with it and what was kept. Read \
these parts before reporting the result.
- A failed call returns an error whose first line starts with a category: \
{_CATEGORY_LIST}. For Access denied, check_permissions shows which user \
the API key belongs to and whether it is an admin.
"""
