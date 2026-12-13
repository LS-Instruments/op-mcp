# Which server: op-mcp and OpenProject's own MCP server

OpenProject 18 and later has its own MCP server, built into OpenProject.
Twelve of its tools have the same names as op-mcp's, with other parameters
and answers. The tool names in this skill and its references are op-mcp's.
Tell the servers apart by their other tools: op-mcp's has `test_connection`
and `list_work_package_children`; OpenProject's has neither, but has tools
to search labels and to read a work package's form.

- **Both connected:** make the calls this skill names with op-mcp's tools:
  the skill's steps rely on op-mcp's answers. Use OpenProject's own server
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
