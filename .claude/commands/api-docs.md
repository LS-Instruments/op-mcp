# OpenProject API Documentation Lookup

Look up OpenProject API v3 documentation for: $ARGUMENTS

Search for:

1. **Endpoint details** - HTTP method, path, parameters
2. **Request format** - Required/optional fields, data types
3. **Response structure** - Expected response schema
4. **Examples** - Sample requests and responses
5. **Permissions** - Required user permissions
6. **Filters** - Available filter operators and syntax
7. **Version support** - Whether it exists on all supported versions (OpenProject 14-17)

Common endpoints:

- `/api/v3/projects` - Project management
- `/api/v3/work_packages` - Work package CRUD
- `/api/v3/time_entries` - Time tracking
- `/api/v3/memberships` - User/project memberships
- `/api/v3/relations` - Work package relations
- `/api/v3/versions` - Milestones/versions
- `/api/v3/news`, `/api/v3/attachments` - News, file attachments
- `/api/v3/sprints` - Sprints (OpenProject 17.3+, Backlogs module)

Sources: the official docs (https://www.openproject.org/docs/api/) via web search or
WebFetch; in this repo, the endpoint list per version (`body.paths` in
`tests/contract/fixtures/<major>/api_spec_paths.json`), recorded responses next to them,
and the existing gateway methods in `openproject_mcp/api/`.
Return structured summary with examples.
