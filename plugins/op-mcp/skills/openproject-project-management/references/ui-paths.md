# Where to click in OpenProject

Some steps the connector can't do. For each one below: the place in
OpenProject's web interface where the user does it, the tool that reads the
result back, and the issue that tracks it. Steps the connector does are not
here: see "What the connector already does" at the end.

## How to hand a step over

1. **Say so plainly**, in one sentence, and why: OpenProject doesn't offer it
   to connectors at all ("Not in the API" below), or op-mcp has no tool for
   it yet ("Not in op-mcp yet").
2. **Give the path** as numbered clicks, with the labels as OpenProject shows
   them, in the user's project. Most pages are under **Project settings**,
   the last entry of the project's menu on the left. Mention who may do it
   when the row says so.
3. **Name the issue** when the row has one: "This is tracked in op-mcp's
   issue #64: https://github.com/LS-Instruments/op-mcp/issues/64. You can
   follow it, or upvote it with a thumbs-up." For a step that isn't in the
   API, say that it depends on OpenProject, not on the connector.
4. **Read it back** once the user says it's done, with the row's tool, and
   say what you found. When the row says "no read-back yet", ask the user
   what they see instead of assuming it worked.
5. **Carry on** with the rest of the request. Steps that needed the click
   (a category to file work under, a module a tool needs) come after it.

**One path per step.** The paths hold on OpenProject 15, 16, 17 and 18; a
row notes where they differ. The connector can read the version only with
an administrator's key (`test_connection`). When a step differs and you
don't know the version, give the user what to look for: "if you see X, it's
the first way; otherwise the second".

**Checked or from the guide.** Paths marked *checked* were opened on
OpenProject 15 to 18. The others come from OpenProject's user guide: give
them the same way, and ask the user to say if their screen shows something
else.

**A missing step with no issue.** When the connector can't do something and
it isn't listed here, offer the user a pre-filled issue they open, check and
submit themselves:
`https://github.com/LS-Instruments/op-mcp/issues/new?title=<title>&body=<body>`,
with the title and body URL-encoded (spaces as %20, line breaks as %0A). The
body says what they wanted to do, what the connector answered, and their
OpenProject version if known. Issues are public: leave out project names,
people's names, addresses and anything else from their OpenProject, unless
the user adds it.

## Not in the API

OpenProject's API doesn't offer these on any supported version, so no op-mcp
release can add them. They are the same as the "Not covered" list of op-mcp's
compatibility page.

### Wiki page content

- **Where** (checked): open the wiki page → **Edit** → change the text →
  **Save**. The text field is *Text* on 15 and 16, and *Page content* on 17
  and 18. A new page: **+ Wiki page** on a wiki page (15, 16), or **Create
  new wiki page** (17, 18). A project without a wiki needs it turned on
  first (see "Enabling a project module").
- **Read back**: `get_wiki_page` gives a page's title and its files, not its
  text: ask the user to confirm the text. It takes the page's ID; its
  description says how the user finds it.
- **Issue**: none, not in the API.

### A version's wiki page

- **Where** (checked): Project settings → **Versions** → the version's edit
  icon (or the version's page → **Edit**) → **Wiki page**, a list of the
  project's wiki pages by title → **Save**. The page must exist first.
- **Read back**: no read-back yet. The versions list in Project settings
  shows a *Wiki page* column the user can check.
- **Issue**: none, not in the API.

### Creating a category

- **Where** (checked): Project settings → **Work packages** → tab
  **Categories** → **+ Category** → **Name**, and **Assignee** for a default
  assignee → **Create**.
- **Read back**: `list_categories(project_id)` lists it, with its ID and
  default assignee. Then file work under it (`category_id`).
- **Issue**: none, not in the API.

### Renaming a category

- **Where** (checked): Project settings → **Work packages** → tab
  **Categories** → the category's edit icon → **Name** → **Save**.
- **Read back**: `list_categories(project_id)` shows the new name. The
  category keeps its ID, so the work filed under it stays there.
- **Issue**: none, not in the API.

### Deleting a category

- **Before**: list the work filed under it,
  `list_work_packages(project_id, category_ids=[<id>], active_only=false)`,
  and tell the user each of them loses the category.
- **Where** (checked up to the icon): Project settings → **Work packages** →
  tab **Categories** → the category's delete icon. What OpenProject asks
  next, when work packages use the category, comes from the page itself:
  ask the user what it offers.
- **Read back**: `list_categories(project_id)` no longer lists it;
  `get_work_package` on the work that was filed under it shows its category
  now.
- **Issue**: none, not in the API.

### Enabling a project module

- **Where** (checked): Project settings → **Modules** → tick the module →
  **Save**. The labels are the same on 15 to 18 (*Work packages*,
  *Backlogs*, *Budgets*, *Time and costs*…). **The wiki differs:** on 15
  and 16 it is **Wiki** in that list; on 17 and 18 it isn't there, but under
  Project settings → **Project wiki** → "Enable the OpenProject wiki for
  this project" → On. Not sure of the version? "Look for Wiki under
  Modules; if it isn't there, open Project wiki." Changing modules usually
  needs a project administrator.
- **Read back**: no read-back yet. A module that is on shows in the
  project's menu on the left: ask the user.
- **Issue**: none, not in the API.

### Creating or editing a budget

- **Where** (checked for a new budget): the Budgets module must be on (see
  above). Project menu → **Budgets** → **+ Budget** → *New budget*:
  **Subject**, **Description**, **Fixed date** (17 and 18 add **Base
  amount**), the planned unit costs, and the planned labour costs
  (**Hours**, **User**, **Comment**) → **Create**. To change one (from
  OpenProject's user guide): the budget list → the budget's subject →
  **Update** → change the planned costs → save.
- **Read back**: `list_budgets(project_id)` lists it by its subject, with
  what was spent on it. The planned amounts aren't in the API: ask the user
  to check them on the page.
- **Issue**: none, not in the API.

### A budget's planned amount

- **Where** (from OpenProject's user guide): project menu → **Budgets** →
  the budget's subject: its planned, spent and available costs.
- **Read back**: `list_budgets(project_id)` gives what was spent, not what
  was planned. For "are we within budget?", ask the user for the planned
  amount, then compare; never guess it.
- **Issue**: none, not in the API.

### Linking a project to a file storage

- **Where** (checked up to choosing the storage): an administrator first
  sets up the storage under Administration → **Files** (the project page
  links to it). Then Project settings → **Files** → tab **External file
  storages** → **+ Storage** → pick the storage → **Continue**. Then (from
  OpenProject's user guide) the project folder: *No specific folder*, *New
  folder with automatically-managed permissions*, or *Existing folder with
  manually-managed permissions* and **Select folder** (OneDrive offers the
  first two) → **Add**.
- **Read back**: `list_project_storages(project_id)` lists the storage, the
  folder mode and the folder's ID (not its name: ask the user whether it is
  the folder they meant). An empty list can also mean that the project's
  *Work packages* module is off, or that the API key's user lacks the *View
  file links* permission.
- **Issue**: none, not in the API.

## Not in op-mcp yet

OpenProject's API offers these, but op-mcp has no tool for them yet. When a
tool ships, its row goes.

### Creating a user account

- **Where** (from OpenProject's user guide), for an administrator only: the
  avatar at the top right → **Administration** → **Users and permissions**
  → **Users** → **+ User** → **First name**, **Last name**, **Email** →
  **Create**. Then add them to the project with `create_membership`, as a
  change set.
- **Read back**: `list_users(name=...)` finds the new account and its status.
- **Issue**: #64.

### Changing or deleting a meeting's outcome

- **Where** (from OpenProject's user guide): project menu → **Meetings** →
  the meeting, while it is in progress → the outcome's **More** menu (three
  dots) → **Edit outcome** or **Remove outcome**. An outcome that is a work
  package can only be removed.
- **Read back**: `get_meeting(meeting_id)` shows the outcomes of each item.
- **Issue**: #733.

### Creating or changing a meeting series

- **Where** (from OpenProject's user guide): project menu → **Meetings** →
  **+ Meeting** → **Recurring** → the title, the first date, the frequency
  and when it ends → **Create meeting series** → fill the template's agenda →
  **Open first meeting**, where OpenProject asks whether to e-mail the
  participants. To change it later: the series in the menu on the left →
  **Edit template**, or its **More** menu.
- **Read back**: `list_meetings(project_id)` lists the dates OpenProject has
  opened, with their series. One date is changed with `update_meeting` and
  cancelled with `delete_meeting`.
- **Issue**: #733.

## What the connector already does

These look like web-interface steps but aren't: propose them as a change set
and run them.

- Move a work package to another project: `update_work_package` with
  `project_id`, previewed with `get_work_package_allowed_values`.
- Copy a project from a template: `copy_project` (see
  [projects.md](projects.md)).
- Create, rename, share, lock, close or delete a version, and put work in
  it: [versions.md](versions.md).
- Add or remove a watcher: `add_work_package_watcher`,
  `remove_work_package_watcher` (see [requests.md](requests.md)).
- Edit a comment: `update_work_package_comment` (see
  [requests.md](requests.md)).
- Create, open, change or cancel a single meeting, fill its agenda and
  record outcomes: `create_meeting`, `update_meeting`, `delete_meeting` and
  the agenda tools (see [requests.md](requests.md), "Meetings").
- See which files of a storage are linked to a work package, and open them:
  `list_work_package_file_links` (see [requests.md](requests.md)).
- File work under an existing category: `category_id`.
- Attach a file to a wiki page: `upload_attachment` with `wiki_page_id`.
