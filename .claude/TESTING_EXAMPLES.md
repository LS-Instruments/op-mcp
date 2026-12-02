# 🧪 OpenProject MCP Server - Testing Examples

Example prompts for testing the server by hand from an MCP client (Claude Desktop, Claude Code). Each example names the tool the client should call. Parameters and defaults for every tool are in [`docs/tools.md`](../docs/tools.md).

These are manual checks against a real OpenProject instance. The automated tests are in `tests/`; [CONTRIBUTING.md](../CONTRIBUTING.md#tests) explains how to run them.

Replace the IDs below with real project, work package, user and sprint IDs from your instance.

---

## 🔌 1. Connection and Permissions

```text
Test the OpenProject connection
```

Tool: `test_connection`. Expected: connection status, the OpenProject version, and whether that version is supported (14-17). The version is shown only with an admin API key; for other keys OpenProject hides it, and the output says it was not reported.

```text
Which user am I connected as? Am I an admin?
```

Tool: `check_permissions`. Expected: name, email, login, status and the admin flag. It lists no project permissions.

---

## 📁 2. Projects

```text
List all active projects
Find the project whose name contains "tasks"
Show project 3
Show project "website-relaunch"
Show the subprojects of project 3
```

Tools: `list_projects` (with `name_contains`), `get_project` (accepts an ID or an identifier), `get_subprojects`.

**Expected:** each project shows its ID and its identifier. Project names are not unique, so check the identifier.

---

## 📋 3. Work Packages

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

Tools: `search_work_packages` for the search, `list_work_packages` for all the others. The `list_work_packages` options each prompt needs (with `project_id: 3` where the prompt names the project):

| Prompt | Options |
|---|---|
| Open work packages | none (`active_only` is the default) |
| Overdue | `overdue_only: true` |
| Due in the next 14 days for user 7 | `due_within_days: 14`, `assignee_id: 7` |
| Unassigned | `unassigned_only: true` |
| High priority | `priority_ids`: the IDs of the high priorities, from `list_priorities` |
| At least 80% done | `percentage_done_min: 80`, `sort_by: "-percentage_done"` |
| Created in the last 3 days | `created_within_days: 3`, `sort_by: "-created_at"` |

**Expected:** overdue items show `⚠️ **N days overdue**`, most overdue first; items due soon show the days left (`🔴 **Due today!**`, `🟠 **Due tomorrow**`, `⏰ **Due in N days**`), soonest first. Overdue and due-soon lists sort by due date unless `sort_by` says otherwise. `sort_by` also takes `due_date`, `updated_at` and `priority`; a leading `-` reverses the order (`-priority` = highest priority first).

### Reading and changing one work package

```text
Show work package #456
Which statuses can work package #456 move to?
Set work package #456 to status 7 and progress 50%
Assign work package #456 to user 7
Unassign work package #456
Add a comment to #456: "Waiting for the supplier's answer"
Show the activity history of #456
```

Tools: `get_work_package`, `get_work_package_allowed_values`, `update_work_package`, `assign_work_package`, `unassign_work_package`, `add_work_package_comment`, `list_work_package_activities`.

### Creating

```text
What types can I use in project 3?
Create a Task "Update the installation guide" in project 3, due 2026-12-15, assigned to user 7
```

Tools: `list_types`, `create_work_package` (`type_id` is required).

### Moving to another project

```text
Can work package #456 move to project 5? Then move it.
```

Tools: `get_work_package_allowed_values` (with `project_id`), then `update_work_package` (with `project_id`).

---

## 🌳 4. Hierarchy and Relations

```text
Make #457 a child of #456
List the children of #456
Remove the parent of #457
#456 must finish before #458 starts, with 2 days of lag
List the relations of #456
```

Tools: `set_work_package_parent`, `list_work_package_children`, `remove_work_package_parent`, `create_work_package_relation` (type `precedes`, `lag`), `list_work_package_relations`.

---

## ⏱️ 5. Time Tracking

```text
Which time activities can I log on #456?
Log 1.5 hours on #456 today as Development, comment "code review"
Show the time entries of user 7 for last week
Log 2 hours on #456 for user 9
```

Tools: `list_time_entry_activities` (with `work_package_id`), `create_time_entry`, `list_time_entries` (`user_id`, `from_date`, `to_date`).

**Expected:** activity IDs come from `list_time_entry_activities`; they differ per instance and project. `list_time_entries` filters by a numeric `user_id` and has no "me"; without it, it lists every user's entries you can see. To find your own ID, look yourself up with `list_users` (`name`). Logging for another user needs the "Log time for other users" permission, otherwise you get a clear error.

---

## 👥 6. Users, Memberships, Versions

```text
List active users named "anna"
Who are the members of project 3?
Add user 9 to project 3 with role 4
List the versions of project 3
Create version "Release 2.1" in project 3, due 2027-01-31
Put #456 in version 12
```

Tools: `list_users`, `list_project_members`, `list_roles`, `create_membership`, `list_versions`, `create_version`, `update_work_package` (`version_id`).

---

## 🏃 7. Sprints and Backlog (OpenProject 17.3+)

```text
List active sprints in project 3
Show sprint 5
Which work packages are in sprint 5?
Show the backlog of project 3
```

Tools: `list_sprints` (status `in_planning`, `active` or `completed`), `get_sprint`, `list_sprint_work_packages`, `list_backlog_work_packages`.

The server has no tools to create sprints or move work into a sprint.

---

## 📊 8. Weekly Reports

```text
Generate this week's report for project 3
Generate last week's report for project 3, team "Platform"
Generate the report for project 3 from three weeks ago
Generate a weekly report for project 3 from 2026-11-23 to 2026-11-29 with sprint goal "Ship the export"
```

Tool: `generate_weekly_report` (experimental), markdown only. Without dates it reports a Monday-Sunday week: `{"project_id": 3}` is this week, `{"project_id": 3, "weeks_ago": 1}` last week (up to 52). Dates go in pairs: `{"project_id": 3, "from_date": "2026-11-23", "to_date": "2026-11-29"}`.

**Expected:** the report has the sections A-H, with Vietnamese headings (general information, executive summary, delivery, capacity, impediments, quality, next week plan, sprint health).

---

## 📎 9. Attachments and News

```text
List the attachments of #456
Download attachment 88 to /Users/me/Downloads
Upload /path/to/spec.pdf to #456
List the news of project 3
Post news in project 3: title "Maintenance on Friday", summary "Server down 18:00-20:00", text "The server is down for maintenance on Friday from 18:00 to 20:00."
```

Tools: `list_attachments`, `download_attachment` (`save_path`: a folder or file path; `~` is not expanded, so use an absolute path), `upload_attachment` (absolute `file_path`), `list_news`, `create_news` (`title`, `summary` and `description` are all required).

---

## 🎯 Scenarios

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

Step 3 needs one `get_work_package` call per item: the `list_sprint_work_packages` output shows no progress, and `list_work_packages` has no sprint filter (`percentage_done_min` filters by progress but the list doesn't show it).

### Weekly reporting

```text
1. Log 3 hours on #456 for yesterday
2. Generate last week's report for project 3
3. Post the summary as news in project 3
```

---

## 🌐 Vietnamese Prompts

The client model translates the request; the tools are the same.

```text
Liệt kê các task quá hạn trong project 3                → list_work_packages (overdue_only)
Giao task #456 cho user 7                               → assign_work_package
Ghi 2 giờ làm việc cho task #456 hôm nay                → create_time_entry
Tạo báo cáo tuần này cho project 3                      → generate_weekly_report
Cho tôi xem các task trong sprint 5                     → list_sprint_work_packages
```

---

## 🔍 Edge Cases to Test

1. **Unknown ID:** `Show work package #999999` → an MCP error starting `Not found: ...`, no crash.
2. **Invalid value:** `Set #456 to progress 150%` → rejected before the API call (0-100).
3. **Read-only progress:** on instances that derive progress from status or work, `percentage_done` is skipped and the other fields are still applied.
4. **Invalid project move:** moving to a project that doesn't enable the type → OpenProject rejects it (422) with a readable message.
5. **Sprints on OpenProject < 17.3:** `List sprints` → a message that sprints need OpenProject 17.3 or later.
6. **Large lists:** list a project with many work packages → a pagination footer (`📄 **Pagination**: Showing 1-20 of N total`); use `offset` for the next page.
7. **Missing permission:** log time for another user without the permission → a clear 403/422 error.
8. **Half a date range:** `Generate the weekly report for project 3 from 2026-11-23` → `Invalid input: Pass both from_date and to_date, or neither` (the client may ask for the end date first).

---

## 📊 Expected Response Patterns

- **Success:** Markdown with IDs. It usually opens with ✅ (`format_success` in `openproject_mcp/utils/formatting.py`) or a header emoji for the area (🔍 search, 🏃 sprints, 📥 backlog, ...). An empty result is a plain line such as `No work packages found.`
- **Error:** a failing tool returns an MCP error (`isError: true`) whose text starts with a category: `Invalid input:`, `Not found:`, `Access denied:`, `Conflict:`, `Unavailable:`, `Connection failed:`, `OpenProject server error:`, `OpenProject error:` or `Internal error:` (#139).
- **Paged list:** a `📄 **Pagination**: Showing a-b of N total` footer with the `offset` for the next page (`pagination_footer` in `openproject_mcp/utils/paging.py`).
- **Cut list:** a `⚠️ Showing N of M ...` line says the list stopped at the safety limit and how to narrow it (`truncation_warning`, or `project_list_header` for projects). A ⚠️ alone doesn't mean a cut list: an overdue listing (`list_work_packages` with `overdue_only`) marks each item `⚠️ **N days overdue**`.
- **Sprint and backlog lists:** `list_sprint_work_packages` and `list_backlog_work_packages` return at most `page_size` items (default 50) and take no `offset`; a cut list ends with `📄 Showing first N of M.`. Raise `page_size` to see the rest. Every `list_work_packages` listing (overdue, due soon, unassigned, ...) is paged with `offset` and the pagination footer.

---

## 🐛 Known Limitations

1. **Supported versions:** OpenProject 14-17. With an admin API key, `test_connection` warns about other versions; other keys don't see the version, so there is no warning.
2. **Sprints:** need OpenProject 17.3+ and the Backlogs module in the project.
3. **Priority IDs:** they differ per instance (High is not always ID 3). Look them up with `list_priorities` before filtering `list_work_packages` by `priority_ids`.
4. **Time entry activities:** configured per instance and project; always look them up with `list_time_entry_activities`.
5. **Permissions:** news, memberships and logging time for others need project permissions.

Found a bug? Open an issue: https://github.com/LS-Instruments/op-mcp/issues
