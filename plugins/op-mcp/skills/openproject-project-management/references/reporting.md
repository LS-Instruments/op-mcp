# Reports and project news

Reports are reads: they need no change set. Posting a report as project news,
or attaching it to a wiki page, is a write, so it does.

## Check the data first

1. The project exists: `list_projects(name_contains)` or `get_project`.
2. Something changed in the period: `list_work_packages(project_id,
   active_only=false, updated_after=<start>, page_size=1)`.
3. Time was logged: `list_time_entries(project_id, from_date, to_date)`
   (see "Effort" below).

An empty period means nothing was updated in it. Then list without a date
filter (`sort_by="-updated_at"`) to see when the last update was: the project
may be on hold, or the team doesn't update statuses. Ask the user; don't
stretch the period silently.

## Gather the facts

Every `list_work_packages` call below takes the report's `project_id`.

- **Done**: find the closed statuses (`list_statuses` says which are
  closed), then `list_work_packages(project_id, status_ids=<closed>,
  updated_after=<start>, sort_by="-updated_at")`. See the caveats below.
- **In progress**: open work in an in-progress status. Its due date is the
  ETA (to be decided when unset).
- **Planned, not started**: open work still in the initial status, or in the
  sprint or version but not started.
- **Overdue**: `overdue_only`.
- **Impediments and dependencies**: a *Blocked* status, and
  `list_work_package_relations` on the open items that matter (an open
  predecessor means blocked).
- **Effort**: `list_time_entries(project_id, from_date, to_date)`: the time
  logged on the project's work packages, on the project itself and on its
  meetings. Not per work package: that missed the time logged on the
  project alone or on meetings. Group by person and activity.
- **Budget**: `list_budgets(project_id)`: what was spent on each budget,
  over its whole life, not only in the period. The planned amount isn't in
  the API: ask the user for it before saying whether the project is within
  budget ([ui-paths.md](ui-paths.md) says where they see it). Costs the
  connector can't see are not a zero: say they are missing.
- **Quality**: bugs created (`type_ids`, `created_after`,
  `active_only=false`) and bugs closed in the period.
- **Next week**: `due_after` and `due_before` for next week, or the next
  sprint or version.
- **When something changed**: `list_work_package_activities` shows who
  changed a work package's status, and when.

Some facts are not in OpenProject: the sprint goal, leave, test coverage,
incidents, retrospective notes. Ask the user for them, or mark them "to fill
in". Never invent them.

## Report shapes

**Plan status**: per phase, a table `| ID | Subject | Status | Start | Due |
Blocked by |`; the milestones with their date and scheduling mode (from
`get_work_package`); the next
actionable work (open, not blocked); open tasks without a due date. SKILL.md
("Status and reports") gives the calls.

**Stand-up**: what was done since the last stand-up, what is being done
today, and blockers. Nothing else.

**Weekly status**:

- A. General: period, team, project or module, roles (for example Scrum
  Master, Product Owner, Tech Lead), sprint number and goal, links.
- B. Executive summary, 5 lines: status against the goal (on track, at risk,
  off track); the top 3 deliverables done; the biggest blocker; a notable
  risk; support or decisions needed from management.
- C. Delivery and backlog movement: done; in progress; planned but not
  started; de-scoped or re-prioritised (item, reason, who decided, impact).
  Each row: work package, short description, owner, done date or ETA, note.
- D. Capacity: team size by role; capacity this week (minus leave, support,
  meetings and training); staffing changes; bottlenecks. Optionally the share
  of feature, bug and tech-debt work.
- E. Impediments (description, severity high/medium/low, owner, due, state)
  and dependencies on other teams, vendors or infrastructure (what, who
  provides it, deadline, risk if late).
- F. Quality: bugs opened (critical, high), bugs closed, test coverage,
  incidents (cause and fix), tech debt found.
- G. Next week: the top 3 to 5 priorities (owner, ETA), one measurable goal,
  and decisions needed before starting.
- H. Sprint health: what went well, what to improve, 1 to 3 action items
  (owner, due, how success is measured).

**Executive one-pager** (a 5-minute read): status; done; in progress; not
started (planned); main blockers; capacity issues; the ask or decision
needed. A variant: key metrics, top 3 achievements, top 3 risks, next week's
priorities.

**Sprint review**: from sprint start to end; deliverables against the sprint
goal; comparison with the previous sprint.

**Two-period comparison**: work done, hours logged and bugs reported per
period, with the trend.

**Several projects**: one report per project, then the highlights merged.

## Reporting principles

- Report outputs with their work package IDs, not a diary of the day.
- Everything not done gets a reason and the action taken.
- Always include impediments and dependencies: they are what someone has to
  act on.
- Use the same states throughout: Done, In progress, Not started, Blocked,
  De-scoped.
- With story points, optionally add committed against completed.

## Caveats

- The API has no closing date. "Done this week" means: the status is closed
  and the last update is in the period. Work closed earlier but edited in the
  period shows up too. For the exact date, `list_work_package_activities`
  shows when the status changed.
- `updated_after` has no upper bound: for a past period, work updated after
  the period matches as well. Check the dates with `get_work_package` or the
  activities.
- `list_time_entries(project_id)` leaves out the subprojects' time: call it
  for each subproject too, at every level (`list_projects(parent_id)`, again
  for each one found), when they belong in the report. A timer still running
  isn't listed.
- Keep the period to a week or a sprint. `list_work_packages` returns at most
  100 per page: use `offset` for more.
- Without time entries, leave out the capacity numbers, and suggest the team
  logs time before the next report.
- The figures are as of the moment they were read: say when.
- The report is best run at the end of the week or after the sprint review,
  with the manual notes added then.

## A report on a wiki page

When a report goes on a wiki page, such as the page of each development
round, attach it to the page as a file: the API can't write a page's text.

1. Ask the user for the page's ID. The page's address shows its name, not
   its ID: on the page, open the ⋯ (More) menu, right-click *Watch* (or
   *Unwatch*) and copy the link; the number before `/watch` is the ID. If
   the page already has a file, the file's ID is in its link, after
   `/attachments/`, and `get_attachment(attachment_id)` gives the file's
   container, whose kind is a wiki page: the container's ID is the page's ID.
2. Check the page: `get_wiki_page(wiki_page_id)` gives its title, its
   project and the files already on it. Confirm the title with the user.
3. Propose the upload, a write: the file, the name it is stored under and
   its description. Then `upload_attachment(content_text, file_name,
   wiki_page_id, description)` for a report you wrote, up to 16 KiB, or
   with `file_path` instead of `content_text` for a file on the computer the
   connector runs on. A Markdown file is stored as `text/plain`.
4. Verify: `get_wiki_page(wiki_page_id)` lists the new file.

*Not found* also means that the API key's user isn't a member of the page's
project; *Access denied*, that their role can't add files to wiki pages
(a Reader can't).

## Project news

When to post (each post is a write: propose it first):

- After a weekly or sprint report: the summary, with a link to the full
  report.
- When a milestone or release is reached: what shipped and the next steps.
- For an important change, for example a moved deadline: what changed, why,
  and what it means for the remaining work.

Tools: `create_news(project_id, title, summary, description)`, `list_news`,
`get_news`, `update_news`, `delete_news`.

- The description is Markdown: use headings for long entries.
- Keep the summary to 1 or 2 sentences: it is what news lists show.
- Posting needs the "Manage news" permission.
- News is visible to everyone who can see the project's news, including
  non-members in a public project. Check before posting.
- `delete_news` can't be undone: confirm first, like any delete.
