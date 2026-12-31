# Manual testing in an MCP client

Prompts for testing op-mcp by hand from an MCP client (Claude Desktop, Claude
Code) against a real OpenProject instance, with what to expect. Use them for
the end-to-end test on a release candidate (ENGINEERING.md, "Engineering
practices" 5). Each example names the tool the client should call; parameters
and defaults for every tool are in the [tool reference](tools.md).

The automated tests are in `tests/`; [CONTRIBUTING.md](../CONTRIBUTING.md#tests)
explains how to run them.

Replace the IDs below with real project, work package, user and sprint IDs
from your instance. Use a test project: several prompts change data.

## 0. The Claude Desktop extension

On a release candidate, install its `op-mcp.mcpb` (README, "Claude Desktop
and Cowork"), in place of any manual `openproject` entry, end to end on
Windows 11; on macOS a smoke test is enough (it installs, starts, lists each
tool once, keeps the token out of the logs and answers one prompt; decided
by the maintainers, #631,
[release-candidate-testing.md](release-candidate-testing.md)). Check, in Chat
and in Cowork (the
[client check](client-check.md) says how to tell which part of a result
each gives its model, and what to record; its prompts are in the
candidate's guide):

- **The dialog:** the two fields, "OpenProject address" and "OpenProject API
  token", with their descriptions; the token masked. Paste a page address
  such as `https://<your instance>/projects/<project>/work_packages`: the
  tools must still work, and Desktop's log for the extension must show
  `OPENPROJECT_URL is read as https://<your instance> (cut at /projects)`,
  and never the token.
- **The tools:** named `mcp__op-mcp__<tool>`, each listed once. Then run the
  sections below with them.
- **The Python:** the patch release it runs, from Desktop's log or from the
  Python in the extension's `.venv` (`--version`). Desktop's own uv installs
  3.14.0 when no Python 3.14 is installed; uv prefers one that is. So the
  patch release doesn't show whose uv ran: Desktop's `UV Discovery` log
  lines do (the client check's [Claude Desktop](client-check.md#claude-desktop)
  setup).
- **A wrong token:** change it in the extension's settings, after the other
  checks. The next call fails with `Access denied: ...`, and the hint names
  both `OPENPROJECT_API_KEY` and the extension's "OpenProject API token"
  setting. Then set the right token again.
- **An update:** install the candidate over the last release's extension;
  the settings are kept or asked for again, and the tools keep their names.

ADR 0007 adds a few checks and questions for each candidate; the client
check lists them ([The extension's checks from ADR
0007](client-check.md#the-extensions-checks-from-adr-0007)).

## 1. Connection and permissions

```text
Test the OpenProject connection
```

Tool: `test_connection`. Expected: the connection status, the OpenProject
version, and whether that version is supported. The version is shown only
with an admin API key; for other keys OpenProject hides it, and the answer
says it was not reported.

```text
Which user am I connected as? Am I an admin?
```

Tool: `check_permissions`. Expected: name, email, login, status and the admin
flag. It lists no project permissions.

## 2. Projects

```text
List all active projects
Find the project whose name contains "tasks"
Show project 3
Show project "website-relaunch"
Show the subprojects of project 3
```

Tools: `list_projects` (with `name_contains`; with `parent_id: 3` for the
subprojects), `get_project` (takes an ID or an identifier).

**Expected:** each project shows its ID and its identifier. Project names are
not unique, so check the identifier.

```text
Copy project 3 as "Assembly X" (identifier assembly-x) under project 5, with its work packages, categories and versions only
```

Tool: `copy_project` (`template_id: 3`, `parent_id: 5`,
`copy: ["work_packages", "categories", "versions"]`). **Expected:** it waits
for OpenProject's copy, then shows the new project with its ID and its
parent, the parts copied and those left out with how many the template
holds, and the copy job. With members left out of a template that has
members, a warning says that work assigned to them comes out unassigned
(OpenProject 17 and 18) or isn't copied (15 and 16), and that categories with
a default assignee may be missing. A part the server doesn't offer, such as
`sprints` before OpenProject 17, is refused as invalid input, with the parts
it does offer.

## 3. Work packages

### Finding work

```text
List open work packages in project 3
Search for work packages about "login"
Show overdue work packages in project 3
What is due in the next 14 days for user 7?
List unassigned work packages in project 3
List high priority work packages in project 3
Which tasks are at least 80% done?
What was created in the last 3 days?
```

Tools: `search_work_packages` for the search, `list_work_packages` for all the
others. The `list_work_packages` options each prompt needs (with
`project_id: 3` where the prompt names the project):

| Prompt | Options |
|---|---|
| Open work packages | none (`active_only` is the default) |
| Overdue | `overdue_only: true` |
| Due in the next 14 days for user 7 | `due_within_days: 14`, `assignee_id: 7` |
| Unassigned | `unassigned_only: true` |
| High priority | `priority_ids`: the IDs of the high priorities, from `list_priorities` |
| At least 80% done | `percentage_done_min: 80`, `sort_by: "-percentage_done"` |
| Created in the last 3 days | `created_within_days: 3`, `sort_by: "-created_at"` |

**Expected:** overdue items show `⚠️ **N days overdue**`, most overdue first;
items due soon show the days left (`🔴 **Due today!**`, `🟠 **Due tomorrow**`,
`⏰ **Due in N days**`), soonest first. Overdue and due-soon lists sort by due
date unless `sort_by` says otherwise. `sort_by` also takes `due_date`,
`updated_at` and `priority`; a leading `-` reverses the order (`-priority` =
highest priority first).

### Saved views

```text
Which views are saved in project 3?
Run the view "Overdue by person" and tell me who has the most
```

Tools: `list_queries` (`project_id: 3`), `run_query`.

**Expected:** the list gives each view's project, owner, kind and filters, and
says whether it is public or private; two views of the same name can be told
apart. The run shows the same work packages, in the same order, as the view
does in OpenProject. Someone else's private view is not listed.

### Reading and changing one work package

```text
Show work package #456
Which statuses can work package #456 move to?
Set work package #456 to status 7 and progress 50%
Assign work package #456 to user 7
Unassign work package #456
Add a comment to #456: "Waiting for the supplier's answer"
Show the activity history of #456
Correct my last comment on #456: "Waiting for the supplier's offer"
```

Tools: `get_work_package`, `get_work_package_allowed_values`,
`update_work_package` (`status_id`, `percentage_done`; `assignee_id: 7` to
assign; `clear: ["assignee"]` to unassign), `add_work_package_comment`,
`list_work_package_activities`, `update_work_package_comment`.

**Expected:** before correcting the comment, Claude shows its old and new
text and waits for a yes; the answer gives the old text, which OpenProject
doesn't keep.

### Creating

```text
What types can I use in project 3?
Which custom fields does a Task have in project 3, and what do they accept?
Create a Task "Update the installation guide" in project 3, due 2026-12-15, assigned to user 7
```

Tools: `list_types`, `list_custom_fields`, `create_work_package` (`type_id`
is required).

### Moving to another project

```text
Can work package #456 move to project 5? Then move it.
```

Tools: `get_work_package_allowed_values` (with `project_id`), then
`update_work_package` (with `project_id`).

## 4. Hierarchy and relations

```text
Make #457 a child of #456
List the children of #456
Remove the parent of #457
#456 must finish before #458 starts, with 2 days of lag
List the relations of #456
Who watches #456, and who else could?
Add user 9 as a watcher of #456, then remove them again
What's new for me? Who mentioned me?
Mark the first one as read, then as unread again
```

Tools: `update_work_package` (`parent_id: 456` to set the parent;
`clear: ["parent"]` to remove it), `list_work_package_children`,
`create_work_package_relation` (type `precedes`, `lag`),
`list_work_package_relations`, `list_work_package_watchers`,
`list_available_watchers`, `add_work_package_watcher`,
`remove_work_package_watcher`, `list_notifications`,
`mark_notifications_read` (`notification_ids`; `mark_all` only when you ask
for all of them).

**Expected:** when a relation or a date change moves other work packages
(automatic scheduling), the answer lists the ones OpenProject moved. The
answer also says how many related work packages op-mcp checked, and names
each change by its field (`start_date`, `due_date`, `date`,
`schedule_manually`). The relation list ends with "the whole list"
("Showing 1-1 of 1 relation total: the whole list" for one).

## 5. Time tracking

```text
Which time activities can I log on #456?
Log 1.5 hours on #456 today as Development, comment "code review"
Show the time entries of user 7 for last week
Log 2 hours on #456 for user 9
```

Tools: `list_time_entry_activities` (with `work_package_id`),
`create_time_entry`, `list_time_entries` (`user_id`, `from_date`, `to_date`).

**Expected:** activity IDs come from `list_time_entry_activities`; they differ
per instance and project. `list_time_entries` filters by a numeric `user_id`;
without it, it lists every user's entries you can see. `check_permissions`
gives your own user ID. Logging for another user needs the "Log time for other
users" permission, otherwise you get a clear error.

## 6. Users, memberships, versions

```text
List active users named "anna"
Who are the members of project 3?
Add user 9 to project 3 with role 4
List the versions of project 3
Create version "Release 2.1" in project 3, due 2027-01-31
Put #456 in version 12
Rename version 12 to "Release 2.1.1" and share it with the subprojects
Close version 12
Delete version 12
```

Tools: `list_users`, `list_memberships` (`project_id`), `list_roles`,
`create_membership`, `list_versions`, `create_version`, `update_work_package`
(`version_id`), `get_version`, `update_version` (`name`, `sharing`, `status`),
`list_work_packages` (`version_ids`), `delete_version`. Closing lists the
version's open work packages first; deleting it while #456 is in it fails
with OpenProject's reason.

## 7. Sprints and backlog (OpenProject 17.3+)

```text
List active sprints in project 3
Show sprint 5
Which work packages are in sprint 5?
Show the backlog of project 3
```

Tools: `list_sprints` (status `in_planning`, `active` or `completed`),
`get_sprint`, `list_sprint_work_packages`, `list_backlog_work_packages`.

The server has no tools to create sprints or move work into a sprint.

## 8. Attachments, news and meetings

```text
List the attachments of #456
Download attachment 88 to /Users/me/Downloads
Upload /path/to/spec.pdf to #456
Show wiki page 12 and its files
Attach /path/to/round-report.md to wiki page 12
Write three lines about #456 and attach them to it as notes.md, by sending the text
Get attachment 88 as base64 and tell me its size and its first 20 characters
Which SharePoint, OneDrive or Nextcloud files are linked to #456, and may I open them?
List the news of project 3
Post news in project 3: title "Maintenance on Friday", summary "Server down 18:00-20:00", text "The server is down for maintenance on Friday from 18:00 to 20:00."
Which meetings are coming up in project 3?
What is on the agenda of the next one, and what was decided in the last one?
Create a meeting in project 3 tomorrow at 10:00 with two agenda items; invite nobody
Start it, record a decision for the first item, then cancel the meeting
```

Tools: `list_attachments`, `download_attachment` (`save_path`: a folder or
file path; or `as_base64`), `upload_attachment` (`file_path`, or `file_name`
with `content_text` or `content_base64`; and `work_package_id` or
`wiki_page_id`), `get_wiki_page`, `list_work_package_file_links`,
`list_news`, `create_news` (`title`, `summary` and `description` are all
required). A wiki page's ID is in the
link of the *Watch* item of the page's ⋯ menu (`/wiki_pages/<id>/watch`);
the uploaded Markdown file reads `text/plain`. For the meetings:
`list_meetings` (`project_id`; `timing`: `upcoming`, `past` or `all`) and
`get_meeting` (`meeting_id`; `offset` for a long agenda); then
`create_meeting`, `add_meeting_agenda_item`, `update_meeting`
(`state="in_progress"`), `add_meeting_outcome` and `delete_meeting`. Use a test
project, with yourself as the only participant.

**Expected:** a meeting's agenda comes in its sections, with the notes and
outcomes of each item on their own lines. On OpenProject older than 17.4 the
answer says that it doesn't give the agenda, on 17.4 and 17.5 that it doesn't
give the outcomes: never that there are none. Creating a meeting says that
nobody was e-mailed, and works from 17.4 on; an older version answers
"Unavailable" and names 17.4.

**Expected** for the linked files (they need a file storage in OpenProject):
each file with its storage and its address there. Before you have signed in to
the storage in OpenProject, the files are listed with access *unknown*, and
the answer says where to sign in. A user whose role lacks *View file links*
gets "Access denied", never "no files".

The two file paths behave differently by transport:

- Over stdio (Claude Desktop, Claude Code), `~` is expanded, so
  `Download attachment 88 to ~/Downloads` works. Any path is allowed unless
  the server sets `OP_MCP_FILES_DIR`, which confines paths as below.
- Over HTTP, `~` is not expanded and file paths are refused unless the
  server sets `OP_MCP_FILES_DIR`. Then only paths inside that directory work,
  and a relative path is relative to it.

A file's content in the call or the answer (`content_text`, `content_base64`,
`as_base64`) works the same over both, up to 16 KiB; a larger file gets
"Invalid input", which names the limit.

## Scenarios

### Daily triage

```text
1. Show overdue work packages in project 3
2. List unassigned work packages in project 3
3. Assign #456 to user 7
4. What is due in the next 3 days?
```

### Sprint review (OpenProject 17.3+)

```text
1. List active sprints in project 3
2. Which work packages are in sprint 5?
3. Show the progress of each of them
4. Close #456 (check the allowed statuses first)
```

Step 3 needs no extra calls: every `list_sprint_work_packages` entry already
shows its progress (`Progress: N%`, or `Progress: not set`), so the model
should answer from the step 2 list instead of calling `get_work_package` per
item.

## Edge cases to test

1. **Unknown ID:** `Show work package #999999` → an MCP error starting
   `Not found: ...`, no crash.
2. **Invalid value:** `Set #456 to progress 150%` → rejected before the API
   call (0-100), as `Invalid input: ...`.
3. **Read-only progress:** on instances that derive progress from status or
   work, `percentage_done` is skipped and the other fields are still applied.
4. **Invalid project move:** moving to a project that doesn't enable the type
   → OpenProject rejects it (422) with a readable message.
5. **Sprints on OpenProject before 17.3:** `List sprints` → `Unavailable: ...`,
   saying that sprints need OpenProject 17.3 or later.
6. **Large lists:** list a project with many work packages → a pagination
   footer (`📄 **Pagination**: Showing 1-20 of N work packages total`); use
   `offset` for the next page. A list whose first page holds every work
   package says so (`... total: the whole list`).
7. **Missing permission:** log time for another user without the permission →
   a clear error (`Access denied: ...` or `Invalid input: ...`, depending on
   how OpenProject refuses it).

## Expected response patterns

- **Success:** Markdown with IDs. It usually opens with ✅ or a header emoji
  for the area
  (🔍 search, 🏃 sprints, 📥 backlog, ...). An empty result is a plain line
  such as `No work packages found.`
- **Error:** a failing tool returns an MCP error (`isError: true`) whose text
  starts with a category (`openproject_mcp/tool_errors.py`): `Invalid input:`,
  `Not found:`, `Access denied:`, `Conflict:`, `Unavailable:`,
  `Connection failed:`, `OpenProject server error:`, `OpenProject error:` or
  `Internal error:`.
- **Paged list:** a `📄 **Pagination**: Showing a-b of N <items> total`
  footer with the `offset` for the next page, or, when the first page holds
  the whole list, `Showing 1-N of N <items> total: the whole list` (for
  example `Showing 1-3 of 3 news entries total: the whole list`, or
  `of 1 relation total` for a list of one; `pagination_footer` in
  `openproject_mcp/presentation/common.py`).
- **Cut list:** a `⚠️ Showing N of M ...` line says the list stopped at the
  safety limit and how to narrow it (`truncation_warning`). A tool that
  filters on its own side after fetching (`list_work_packages` with its
  client-side filters, `list_sprints` with `status`) also says why, right
  after it: `⚠️ Only the first N of M ... were checked ...`. The count it
  gives is a lower bound: the warning reads `of at least N`, and so does the
  pagination footer, instead of `of N <items> total`. A ⚠️ alone
  doesn't mean a cut list: an overdue listing marks each item
  `⚠️ **N days overdue**`.
- **Sprint and backlog lists:** `list_sprint_work_packages` and
  `list_backlog_work_packages` return at most `page_size` items (default 50)
  and take no `offset`. A first page with more after it ends with the
  footer, without a next offset, and `⚠️ Showing N of M work packages: only
  the first page is returned. ...`. Raise `page_size` to see the rest. Every
  `list_work_packages` listing is paged with `offset` and the pagination
  footer.

## Known limitations

1. **Supported versions:** the OpenProject majors in
   [docs/versioning.md](versioning.md). With an admin API key,
   `test_connection` warns about other versions; other keys don't see the
   version, so there is no warning.
2. **Sprints:** need OpenProject 17.3+ and the Backlogs module in the project.
3. **Priority IDs:** they differ per instance (High is not always ID 3). Look
   them up with `list_priorities` before filtering by `priority_ids`.
4. **Time entry activities:** configured per instance and project; always look
   them up with `list_time_entry_activities`.
5. **Permissions:** news, memberships and logging time for others need project
   permissions.
6. **Claude Desktop extension:** macOS (Apple Silicon) and Windows only; on
   Linux, in third-party deployments of Desktop, and where an organisation's
   allowlist blocks extension files, configure op-mcp by hand (README).

Found a bug? [Open an issue](https://github.com/LS-Instruments/op-mcp/issues).
