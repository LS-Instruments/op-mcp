"""The MCP server instructions: OpenProject's behaviour across tools (#183).

MCP clients pass ``instructions`` to the model alongside the tool list, so
these lines reach every client (Claude Desktop, Claude Code, others) whether
or not a skill is installed. They hold facts about what OpenProject does, not
a working method: the project-management skill holds the method and refers
here (docs/versioning.md lists the instructions as non-breaking text).

They open with what op-mcp can do (#704): a client that loads tools only when
it needs them shows the model little else. tests/test_instructions.py fails
when a tool area is missing there.

Keep them short and true on every supported OpenProject version. Name a
version only where an integration test checks it. Every tool and parameter
named here must exist: tests/test_instructions.py checks it.
"""

from openproject_mcp.tool_errors import CATEGORIES

_CATEGORY_LIST = ", ".join(CATEGORIES[:-1]) + " or " + CATEGORIES[-1]

INSTRUCTIONS = f"""\
op-mcp works on one OpenProject instance: projects, their members and roles; \
work packages (tasks, bugs, milestones) with hierarchy, relations, custom \
fields, comments, watchers, attachments and linked files; saved queries \
(views); versions, sprints and backlogs; time tracking and budgets; meetings \
with agendas and outcomes; news and notifications. For a question about any \
of these, look for its tool here.

These OpenProject behaviours span several calls; each tool's description \
covers its own.

IDs
- The tools take numeric IDs. Look them up by name first: \
list_projects(name_contains), list_users, list_types(project_id), \
list_categories(project_id), list_custom_fields(project_id, type_id), \
list_statuses, list_priorities. Type, status \
and priority names and IDs differ between instances.
- A work package can also be named by a project-based ID such as 'PROJ-42' \
(OpenProject 17.4+): pass it as given, in its case, with no look-up.

Relations and scheduling
- OpenProject stores the reverse types (precedes, blocked, duplicated, \
partof, required) as their counterpart, with the two work packages swapped: \
"A precedes B" is read back as "B follows A", "A blocked B" as "B blocks A". \
Relation tools that return a relation give its two work packages as \
OpenProject stored them, from and to: take the direction from those.
- A new predecessor moves its successor after it, and work packages further \
down the chain can move too. This happens even when the successor had \
dates and was scheduled manually: it switches to automatic scheduling. A \
successor without dates gets a start date but no due date.
- update_work_package(schedule_manually=true) pins a work package's dates, \
but a predecessor added later switches it back to automatic. Set it after \
adding the relations.
- Removing a work package's last predecessor can switch it back to manual \
scheduling: it keeps its dates and stops moving with the chain.
- A new work package can start in manual scheduling, and a work package with \
neither predecessors nor children can stay manual even when \
schedule_manually=false is passed (the answer says so; get_work_package \
shows the mode).

Dates and hierarchy
- A parent scheduled automatically takes its dates from its children.
- A work package whose parent the API key can't see comes without a \
parent: work-package lists show no Parent line, no_parent_only keeps it, \
and get_work_package reads its parent as "none (top-level, or one you \
can't see)".

Deleting
- delete_work_package also deletes the work package's descendants, their \
relations and the time logged on them. From OpenProject 17.7 on, descendants \
in projects where the API key may not delete work packages are kept, without \
their parent. Nothing deleted through these tools can be restored.

Lists
- list_work_packages, search_work_packages and list_backlog_work_packages \
show only open work packages unless active_only=false. \
list_sprint_work_packages shows open and closed work by default. \
list_projects hides archived projects unless active_only=false.
- list_work_packages, search_work_packages, list_work_package_children, \
list_relation_candidates, list_available_watchers, \
list_work_package_file_links, list_notifications, list_queries, run_query, \
list_sprints, list_news and list_meetings return one page, and get_meeting \
one of its agenda: pass offset for the next. \
list_sprint_work_packages and list_backlog_work_packages return only the \
first page (up to 100). \
list_projects returns every project at once, saying if a safety limit cut \
the list. Other list tools take no offset.

Answers
- Write tools report what OpenProject did unasked: fields it set itself, \
other work packages whose dates or scheduling mode it changed, and for a \
delete, what went with it and what was kept. Read these parts before \
reporting.
- A failed call's error starts with a category: \
{_CATEGORY_LIST}. For Access denied, check_permissions shows the API key's \
user and whether it is an admin.
"""
