# op-mcp and OpenProject's own MCP server

OpenProject has its own MCP server, built into OpenProject. Since 18.0 it is
part of the Community edition. op-mcp is a companion to it, not a replacement
([ADR 0001](adr/0001-platform-baseline.md), decision 1). This page says what
each one does, so you can pick one or use both.

The facts about OpenProject's server below were checked against OpenProject
18.0.1 (the source at tag `v18.0.1` and the
[admin guide](https://www.openproject.org/docs/system-admin-guide/ai/mcp-server/))
in December 2026. It changes with every OpenProject release: check the admin
guide for the current state.

## OpenProject's MCP server

- **History.** OpenProject 17.2 introduced it as an Enterprise add-on, with
  read-only tools
  ([17.2.0 release notes](https://www.openproject.org/docs/release-notes/17-2-0/)).
  17.8 added writes: creating and updating work packages, comments and
  relations ([17.8.0](https://www.openproject.org/docs/release-notes/17-8-0/)).
  17.9 added time entries
  ([17.9.0](https://www.openproject.org/docs/release-notes/17-9-0/)). Since
  18.0 it is part of the Community edition
  ([18.0.0](https://www.openproject.org/docs/release-notes/18-0-0/)). On
  OpenProject 15, 16 and 17.0–17.1, and on 17.2–17.9 without the Enterprise
  add-on, there is no native server to use.
- **Where it runs.** Inside OpenProject, at `/mcp` on the instance's own
  address
  ([`config/routes.rb`](https://github.com/opf/openproject/blob/v18.0.1/config/routes.rb#L54)).
  There is nothing to install. It answers MCP requests sent by HTTP POST; it
  has no stdio transport
  ([`lib/api/mcp.rb`](https://github.com/opf/openproject/blob/v18.0.1/lib/api/mcp.rb#L45-L69)).
- **On by default.** An 18.0 installation, new or upgraded from 17.x, has
  the server and every tool and resource enabled, unless an admin switched
  them off: the seeder, which runs on every install and upgrade, creates the
  missing ones enabled and leaves existing ones as they are
  ([`mcp_configuration_seeder.rb`](https://github.com/opf/openproject/blob/v18.0.1/app/seeders/mcp_configuration_seeder.rb#L47-L67)),
  and 18.0 dropped the Enterprise check
  ([`lib/api/mcp.rb`](https://github.com/opf/openproject/blob/v18.0.1/lib/api/mcp.rb#L46)).
  Under *Administration → Artificial Intelligence (AI) → Model Context
  Protocol (MCP)* an admin can turn the server off, and turn each tool and
  resource on or off and change its title and description. Tool names stay
  the same
  ([`mcp_tools.rb`](https://github.com/opf/openproject/blob/v18.0.1/app/services/mcp_tools.rb#L40-L44)).
- **Identity.** Every request runs as an OpenProject user, with that user's
  permissions: "Actions performed through MCP use the permissions of the
  authenticated OpenProject user" (admin guide). A user can connect with a
  personal API token; the admin guide says this suits "locally running MCP
  clients that are only used by a single user". For several users sharing a
  web-based client, an admin registers the client once as an OAuth
  application with the `mcp` scope, and each user signs in through OAuth.
  Tokens from an OpenID Connect provider are accepted too
  ([`warden.rb`](https://github.com/opf/openproject/blob/v18.0.1/config/initializers/warden.rb#L56-L58)).
  OpenProject offers no dynamic client registration
  ([`oauth_metadata_controller.rb`](https://github.com/opf/openproject/blob/v18.0.1/app/controllers/oauth_metadata_controller.rb#L35-L48)),
  so each OAuth client is registered by hand.
- **Tools.** 25 tools and 11 resources, no prompts: 21 tools in the core
  ([`config/initializers/mcp.rb`](https://github.com/opf/openproject/blob/v18.0.1/config/initializers/mcp.rb#L46-L79))
  and 4 for time entries from the costs module
  ([`costs/engine.rb`](https://github.com/opf/openproject/blob/v18.0.1/modules/costs/lib/costs/engine.rb#L545-L548)).
  The admin guide lists them. They cover projects, portfolios and programs,
  users, versions, labels, custom fields, statuses and types (search and
  read); work packages (search, read, create, update); comments; relations;
  and time entries.
- **Results.** Tools return structured content and, by default, the same
  JSON as text (as an embedded resource for `current_user`, `list_statuses`
  and `list_types`); an admin can choose one of the two. Output schemas were
  removed in 17.8
  ([17.8.0](https://www.openproject.org/docs/release-notes/17-8-0/)). When a
  tool fails on OpenProject's side (not found, validation, a stale lock
  version), it returns `{"error": "<message>"}` with OpenProject's own
  message and, at 18.0.1, without MCP's `isError` flag
  ([`mcp_tools/base.rb`](https://github.com/opf/openproject/blob/v18.0.1/app/services/mcp_tools/base.rb#L112-L136)).
  Missing or invalid arguments are rejected with `isError` set by the MCP
  library it uses
  ([`mcp` 1.7.0, `server.rb`](https://github.com/modelcontextprotocol/ruby-sdk/blob/v1.7.0/lib/mcp/server.rb#L1240-L1254)).

What it does well:

- it comes with OpenProject 18 and is maintained with it, with nothing to
  deploy;
- each person acts under their own OpenProject identity and permissions, so
  the history shows who did what;
- it covers concepts op-mcp doesn't: labels (new in 18.0), a search over all
  custom fields and hierarchy items (op-mcp lists the fields of one type in
  one project), and the display IDs of work packages (tools accept them as
  well as numeric IDs, since 17.9);
- `get_work_package_form` gives an agent the fields, required flags, allowed
  values and the type's description template before a create or update;
- updates use OpenProject's optimistic locking: `update_work_package` needs
  the work package's lock version and rejects a stale one;
- admins can switch off single tools or retitle them.

## Which one to use

| You need | Use |
|---|---|
| Labels, custom-field discovery across all projects, or display IDs | OpenProject's server |
| Nothing extra to install or run | OpenProject's server |
| Creating, changing, archiving or deleting projects; deleting work packages; editing comments; creating versions; saved views, watchers, your notifications, meetings, memberships, news, attachments, file storages and linked files, budgets, sprints and backlog | op-mcp |
| Work-package filters by dates, overdue, priority, parent or % complete, and sorting | op-mcp |
| A report of what OpenProject rescheduled after a write | op-mcp |
| A tool interface under semantic versioning | op-mcp |
| The project-management skill and the Claude Code plugin | op-mcp |
| OpenProject 15–17 without the Enterprise add-on | op-mcp |

## What op-mcp adds

- **Wider coverage.** 88 tools. Besides what both servers do: projects
  (create, copy, update, archive, delete), deleting work packages, editing
  comments, listing children and filtering by parent, the work packages a
  relation can link to, saved views (list, run), watchers (list, add, remove), your notifications
  (list, mark as read or unread), memberships and roles, versions (create,
  read, update, delete), categories, meetings with their agendas and
  outcomes (create, read, update, delete; outcomes: create and read),
  news, attachments (by path, or by content up to 16 KiB), wiki pages (read), a
  project's file storages and the files linked to a work package (read), what
  was spent on its budgets (read), sprints and backlog (read, OpenProject
  17.3+), priorities and time-entry activities.
  Its work-package list filters by due, overdue, created and updated dates,
  priority, parent, % complete and open or closed, and sorts. See
  [tools.md](tools.md).
- **Rescheduling reports.** After a write that can move dates (creating a
  child, updating or deleting a work package, creating, changing or deleting
  a relation), the answer lists the other work packages whose dates or
  scheduling mode OpenProject changed as a result: successors, parents,
  children. A delete also reports what went with the work package.
  OpenProject's write tools return the resource written, so an agent has to
  read the neighbours back itself.
- **Lock versions handled for the agent.** Both servers use OpenProject's
  optimistic locking. op-mcp reads the lock version before each update and,
  on a conflict, re-reads and retries once, re-sending only the fields being
  changed. The agent never handles a lock version. With OpenProject's server
  the agent passes it, and re-reads on a conflict.
- **A fixed error contract.** A failed call is flagged with `isError` and its
  message starts with one of nine fixed categories (`Not found:`,
  `Invalid input:`, `Conflict:`, …). The tool names, parameters and error
  categories follow [semantic versioning](versioning.md).
- **The skill.** The
  [project-management skill](../plugins/op-mcp/skills/openproject-project-management/SKILL.md)
  and the Claude plugin build a working method on these answers:
  propose before writing, verify after, and create work in the order that
  keeps dates right.
- **Older OpenProject.** op-mcp supports the last four majors, now 15–18
  ([compatibility.md](compatibility.md)). This advantage shrinks with each
  OpenProject major: once 21 is out, every supported major (18–21) has a
  native server in the Community edition.

op-mcp acts as one OpenProject user, the owner of its API key. Over HTTP its
client keys decide who may connect, but every call still uses that one key.

## Tool by tool

op-mcp tools with a counterpart on OpenProject's server. Twelve names are the
same on both; the parameters (all but `list_statuses`) and the answers
differ.

| op-mcp | OpenProject's server |
|---|---|
| `check_permissions` | `current_user` |
| `list_projects` | `search_projects`, `search_portfolios`, `search_programs` |
| `get_project` | the `project` resource |
| `list_users` | `search_users` |
| `get_user` | the `user` resource |
| `list_versions` | `search_versions` |
| `get_version` | `search_versions` |
| `list_statuses` | `list_statuses` |
| `list_types` | `list_types` (for the whole instance; op-mcp can also list a project's) |
| `list_work_packages` | `search_work_packages` (in part: fewer filters, no sorting) |
| `search_work_packages` | `search_work_packages` |
| `get_work_package` | `search_work_packages` with the full level of detail, or the `work_package` resource |
| `get_work_package_allowed_values` | `get_work_package_form` |
| `list_custom_fields` | `get_work_package_form`; `search_custom_fields` searches the whole instance |
| `create_work_package` | `create_work_package` (takes API v3 JSON) |
| `update_work_package` | `update_work_package` (takes API v3 JSON and the lock version) |
| `add_work_package_comment` | `create_work_package_comment` |
| `list_work_package_activities` | `list_work_package_comments` (in part: comments only, no field changes) |
| `list_work_package_relations` | `list_work_package_relations` |
| `create_work_package_relation` | `create_work_package_relation` |
| `update_work_package_relation` | `update_work_package_relation` |
| `delete_work_package_relation` | `delete_work_package_relation` |
| `list_time_entries` | `search_time_entries` |
| `create_time_entry` | `create_time_entry` |
| `update_time_entry` | `update_time_entry` |
| `delete_time_entry` | `delete_time_entry` |

op-mcp tools with no counterpart: `test_connection`; `create_project`,
`copy_project`, `update_project`, `archive_project`, `unarchive_project`,
`delete_project`, `list_project_storages`; `list_budgets`;
`delete_work_package`, `update_work_package_comment`,
`list_work_package_children`, `list_priorities`, `list_categories`;
`list_queries`, `run_query`;
`get_work_package_relation`, `list_relation_candidates`; the four watcher tools;
`list_notifications`, `mark_notifications_read`;
`list_time_entry_activities`; `list_roles`, `get_role`; the five membership
tools; `create_version`, `update_version`, `delete_version`; the five news
tools; the eleven meeting tools; the five attachment tools and
`get_wiki_page`; `list_work_package_file_links`; the four sprint and backlog tools.

OpenProject's tools with no counterpart in op-mcp: `search_labels` and
`search_custom_field_items`. op-mcp also has no MCP resources.

## Using both

Both servers can be connected to the same client and the same OpenProject.
OpenProject's server acts as the signed-in user, op-mcp as the owner of its
API key.

Clients keep the twelve shared tool names apart by server: Claude Code, for
example, calls them `mcp__<server>__<tool>`. An agent still has to know which
server a call is meant for. The skill's tool names are op-mcp's, and its
reference `which-server.md` says what changes when OpenProject's server is
connected too, or instead.
