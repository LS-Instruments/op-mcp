<br>![status](https://img.shields.io/badge/status-WIP-yellow) ![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen)<br><br>⚠️ This is an early-stage project. Do not use it productively – contributions welcome!<br>

# OpenProject MCP Server

A Model Context Protocol (MCP) server that provides seamless integration with [OpenProject](https://www.openproject.org/) API v3. This server enables LLM applications to interact with OpenProject for project management, work package tracking, and task creation.

## Features

- 🔌 **Full OpenProject API v3 Integration**
- 📋 **Project Management**: List and filter projects
- 📝 **Work Package Management**: Create, list, and filter work packages
- 🏷️ **Type Management**: List available work package types
- 🔐 **Secure Authentication**: API key-based authentication
- 🌐 **Proxy Support**: Optional HTTP proxy configuration
- 🚀 **Async Operations**: Built with modern async/await patterns
- 📊 **Comprehensive Logging**: Configurable logging levels

## Prerequisites

- Python 3.10 or higher
- [uv](https://docs.astral.sh/uv/) (fast Python package manager)
- An OpenProject instance (cloud or self-hosted)
- OpenProject API key (generated from your user profile)

## Installation

### 1. Install uv (if not already installed)

**macOS/Linux:**
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

**Windows:**
```powershell
powershell -c "irm https://astral.sh/uv/install.ps1 | iex"
```

**Alternative (using pip):**
```bash
pip install uv
```

### 2. Clone and Setup the Project

```bash
git clone https://github.com/yourusername/openproject-mcp.git
cd openproject-mcp
```

### 3. Create Virtual Environment and Install Dependencies

```bash
# Create virtual environment and install dependencies in one command
uv sync
```

**Alternative (manual steps):**
```bash
# Create virtual environment
uv venv

# Install dependencies
uv pip install -r requirements.txt
```

### 4. Configure Environment

```bash
# Copy the environment template
cp env_example.txt .env
```

Edit `.env` and add your OpenProject configuration:
```env
OPENPROJECT_URL=https://your-instance.openproject.com
OPENPROJECT_API_KEY=your-api-key-here
```

## Configuration

### Environment Variables

| Variable | Required | Description | Example |
|----------|----------|-------------|---------|
| `OPENPROJECT_URL` | Yes | Your OpenProject instance URL | `https://mycompany.openproject.com` |
| `OPENPROJECT_API_KEY` | Yes | API key from your OpenProject user profile | `8169846b42461e6e...` |
| `OPENPROJECT_PROXY` | No | HTTP proxy URL if needed | `http://proxy.company.com:8080` |
| `LOG_LEVEL` | No | Logging level (DEBUG, INFO, WARNING, ERROR) | `INFO` |
| `MCP_API_KEYS` | HTTP/SSE only | Client keys for the network transports (see "Authentication on the network transports") | `key1:Alice,key2:Bob` |
| `MCP_ALLOW_UNAUTHENTICATED` | No | `1` runs the network transports without client keys, on purpose | `1` |

Settings are read from the environment and from the `.env` file in the project root; environment variables win. They are checked when the server starts: if `OPENPROJECT_URL` or `OPENPROJECT_API_KEY` is missing or invalid, the server stops right away with a message naming the variable. The API key is never written to logs or error messages.

### Getting an API Key

1. Log in to your OpenProject instance
2. Go to **My account** (click your avatar)
3. Navigate to **Access tokens**
4. Click **+ Add** to create a new token
5. Give it a name and copy the generated token

## Usage

### Deployment Options

This MCP server can be deployed in two ways:

1. **Local (stdio)**: Run on your local machine for personal use
2. **Cloud (SSE)**: Deploy to FastMCP Cloud for team/organization access

### Option 1: Local Deployment (stdio)

#### Running the Server

**Using uv (recommended):**
```bash
uv run python openproject-mcp-fastmcp.py
```

**Alternative (manual activation):**
```bash
# Activate virtual environment
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Run the server
python openproject-mcp-fastmcp.py
```

**File Structure:**
- `openproject-mcp-fastmcp.py` - Stdio transport (for local Claude Desktop)
- `openproject-mcp-sse.py` - SSE transport (for FastMCP Cloud)
- `openproject-mcp-http.py` - HTTP transport (self-hosted network server)

**Authentication on the network transports (HTTP and SSE):** these expose every tool, acting with your OpenProject API key, to anyone who can reach the server. They therefore require client keys and refuse to start without them:

```bash
MCP_API_KEYS="key-for-alice:Alice,key-for-bob:Bob"
```

Clients send one key as `Authorization: Bearer <key>` (or `X-API-Key: <key>`); anything else gets HTTP 401. To run without authentication on purpose (local testing, or a platform that already authenticates users in front of the server), set `MCP_ALLOW_UNAUTHENTICATED=1`. The stdio transport (`openproject-mcp-fastmcp.py`) is a local process and needs no keys.
- `src/` - Core implementation using FastMCP framework
  - `src/server.py` - FastMCP server initialization
  - `src/client.py` - OpenProject API client (transport and per-area gateways in `src/api/`, typed errors and responses in `src/api/errors.py` and `src/api/types.py`)
  - `src/services/` - OpenProject query logic (filter JSON) as pure, unit-tested functions
  - `src/tools/` - All 40+ MCP tools organized by category: they validate input, call a service and the client, and format the result

#### Integration with Claude Desktop

**Quick Install Using CLI (Recommended):**

This command works for both **Claude Desktop** and **Claude Code (VSCode extension)**.

```powershell
# Windows - Replace <YOUR_PROJECT_PATH> with your actual path
claude mcp add openproject-fastmcp "<YOUR_PROJECT_PATH>\.venv\Scripts\python.exe" "<YOUR_PROJECT_PATH>\openproject-mcp-fastmcp.py" -e "PYTHONPATH=<YOUR_PROJECT_PATH>" -e "OPENPROJECT_URL=https://your-instance.com" -e "OPENPROJECT_API_KEY=your-api-key"
```

```bash
# macOS/Linux - Replace <YOUR_PROJECT_PATH> with your actual path
claude mcp add openproject-fastmcp "<YOUR_PROJECT_PATH>/.venv/bin/python" "<YOUR_PROJECT_PATH>/openproject-mcp-fastmcp.py" -e "PYTHONPATH=<YOUR_PROJECT_PATH>" -e "OPENPROJECT_URL=https://your-instance.com" -e "OPENPROJECT_API_KEY=your-api-key"
```

**Example (Windows):**
```powershell
# If you cloned the project to C:\Users\YourName\openproject-mcp-server
claude mcp add openproject-fastmcp "C:\Users\YourName\openproject-mcp-server\.venv\Scripts\python.exe" "C:\Users\YourName\openproject-mcp-server\openproject-mcp-fastmcp.py" -e "PYTHONPATH=C:\Users\YourName\openproject-mcp-server" -e "OPENPROJECT_URL=https://manage.example.com" -e "OPENPROJECT_API_KEY=abc123xyz456"
```

**Example (macOS/Linux):**
```bash
# If you cloned the project to /home/yourname/openproject-mcp-server
claude mcp add openproject-fastmcp "/home/yourname/openproject-mcp-server/.venv/bin/python" "/home/yourname/openproject-mcp-server/openproject-mcp-fastmcp.py" -e "PYTHONPATH=/home/yourname/openproject-mcp-server" -e "OPENPROJECT_URL=https://manage.example.com" -e "OPENPROJECT_API_KEY=abc123xyz456"
```

**Important:** Replace the following values:
- `<YOUR_PROJECT_PATH>` with your actual installation directory
- `https://your-instance.com` with your OpenProject URL
- `your-api-key` with your API key from Account Settings

**Verify Installation:**
```powershell
claude mcp list
```

You should see:
```
openproject-fastmcp: ... - ✓ Connected
```

After running the command, restart Claude Desktop or reload VSCode window.

---

**Manual Configuration:**

Add this configuration to your Claude Desktop config file:

**Config file locations:**
- **Windows**: `%APPDATA%\Claude\claude_desktop_config.json`
- **macOS**: `~/Library/Application Support/Claude/claude_desktop_config.json`
- **Linux**: `~/.config/Claude/claude_desktop_config.json`

**Windows Configuration:**
```json
{
  "mcpServers": {
    "openproject-fastmcp": {
      "command": "D:\\Promete\\Project\\mcp-openproject\\openproject-mcp-server\\.venv\\Scripts\\python.exe",
      "args": ["D:\\Promete\\Project\\mcp-openproject\\openproject-mcp-server\\openproject-mcp-fastmcp.py"],
      "env": {
        "PYTHONPATH": "D:\\Promete\\Project\\mcp-openproject\\openproject-mcp-server",
        "OPENPROJECT_URL": "https://your-instance.com",
        "OPENPROJECT_API_KEY": "your-api-key"
      }
    }
  }
}
```

**macOS/Linux Configuration:**
```json
{
  "mcpServers": {
    "openproject-fastmcp": {
      "command": "/path/to/project/.venv/bin/python",
      "args": ["/path/to/project/openproject-mcp-fastmcp.py"],
      "env": {
        "PYTHONPATH": "/path/to/project",
        "OPENPROJECT_URL": "https://your-instance.com",
        "OPENPROJECT_API_KEY": "your-api-key"
      }
    }
  }
}
```

**Note:** Using environment variables in config is more secure than storing credentials in `.env` file.

**Verification:**

Check if the server is connected:
```powershell
claude mcp list
```

You should see:
```
openproject-fastmcp: ... - ✓ Connected
```

If you see `✗ Failed to connect`, check:
1. Python path is correct
2. `openproject-mcp-fastmcp.py` file exists
3. Environment variables are set correctly
4. Restart Claude Desktop after configuration changes

### Option 2: Cloud Deployment (FastMCP Cloud) ☁️

Deploy to FastMCP Cloud for centralized access across your organization. This eliminates the need for each user to install Python and run the server locally.

**Benefits:**
- No local installation required for end users
- Centralized API key and configuration management
- Access from anywhere with internet
- Automatic scaling and monitoring
- Team collaboration features

**Quick Start:**

1. **Ensure you have the SSE entry point:**
   ```bash
   # The project includes openproject-mcp-sse.py for cloud deployment
   ls openproject-mcp-sse.py
   ```

2. **Create/update .fastmcp.yaml config:**
   ```yaml
   name: openproject-mcp
   version: "1.0.0"
   description: "OpenProject MCP Server for Claude Desktop"

   entry_point: openproject-mcp-sse.py

   runtime:
     python_version: "3.11"

   environment:
     - OPENPROJECT_URL
     - OPENPROJECT_API_KEY
     - OPENPROJECT_PROXY
     - MCP_API_KEYS
   ```

3. **Deploy to FastMCP Cloud:**
   ```bash
   # Install FastMCP CLI (if not installed)
   pip install fastmcp

   # Login to FastMCP Cloud
   fastmcp login

   # Deploy your server
   fastmcp deploy
   ```

4. **Configure environment variables** on FastMCP Cloud dashboard:
   - `OPENPROJECT_URL`: Your OpenProject instance URL
   - `OPENPROJECT_API_KEY`: Your API key
   - `OPENPROJECT_PROXY`: (Optional) Proxy URL if needed
   - `MCP_API_KEYS`: Client keys, `key1:Name1,key2:Name2` (required; see "Authentication on the network transports" above)

5. **Users connect via Claude Desktop** with SSE transport:
   ```json
   {
     "mcpServers": {
       "openproject": {
         "url": "https://mcp.fastmcp.com/sse/openproject-mcp",
         "transport": "sse",
         "headers": { "Authorization": "Bearer <your client key>" }
       }
     }
   }
   ```

### Available Tools

The full, always-current tool reference is **[docs/tools.md](docs/tools.md)**: every tool with its description and parameters (types, required/optional, defaults, limits). It is generated from the registered tools, and a test fails if it is out of date:

```bash
uv run python -m src.utils.tool_docs   # regenerate docs/tools.md after changing a tool
```

Tools are grouped by area: connection and permissions, projects, work packages (incl. allowed values and status transitions, hierarchy and relations), time tracking, users and roles, memberships, versions, news, attachments, sprints and backlog, and reports. All tools take flat parameters.

## Development

### Setting up Development Environment

```bash
# Install development dependencies
uv sync --extra dev

# Or install manually
uv pip install -e ".[dev]"
```

### Running Tests

```bash
uv sync --extra dev   # once: installs pytest, ruff, mypy, pre-commit
uv run pytest         # unit tests (network-free)
uv run pytest --cov   # with coverage; fails below the floor in pyproject.toml
```

#### Integration tests against a disposable OpenProject

Tests marked `integration` need a real OpenProject. They never touch your instance unless you point them at it on purpose:

```bash
# Disposable container (needs Docker): starts openproject/openproject:17.9.8 on
# 127.0.0.1, creates an admin API token and a scratch project, removes it afterwards.
OPENPROJECT_DOCKER=1 uv run pytest -m integration -v

# Keep the container between runs (skips the ~1 minute boot next time):
OPENPROJECT_DOCKER=1 OPENPROJECT_DOCKER_KEEP=1 uv run pytest -m integration -v

# Another OpenProject version:
OPENPROJECT_DOCKER=1 OPENPROJECT_DOCKER_IMAGE=openproject/openproject:16.6.10 uv run pytest -m integration -v

# A live instance instead (creates and deletes work packages in that project):
OPENPROJECT_SMOKE=1 OPENPROJECT_TEST_PROJECT_ID=<id> uv run pytest -m integration -v
```

Remove a kept container with `docker rm -f op-mcp-test-17.9.8`. The harness lives in `tests/openproject_container.py` and the fixtures in `tests/conftest.py`.

### Linting and Type Checks

```bash
uv run ruff format .       # format the code; CI checks it (ruff format --check)
uv run ruff check .        # blocking in CI
uv run mypy                # strict, blocking in CI
uv run pre-commit install  # optional: run ruff format and ruff check on every commit
```

The commit that reformatted the code is listed in `.git-blame-ignore-revs`; run `git config blame.ignoreRevsFile .git-blame-ignore-revs` once so `git blame` skips it (GitHub does this automatically).

CI (GitHub Actions) runs all of these on every pull request.

### Adding Dependencies

```bash
# Add a new dependency
uv add package-name

# Add a development dependency
uv add --dev package-name

# Update dependencies
uv sync
```

## Compatibility

- **OpenProject versions:** the last four major versions are supported (currently **14–17**). [docs/compatibility.md](docs/compatibility.md) lists each tool's minimum version and the API endpoints it uses, generated from the code and the API specs recorded from each version. Every pull request that touches the client or the tools runs the integration tests against each of them in disposable containers (`.github/workflows/integration.yml`). See [ROADMAP.md](ROADMAP.md) §4a for the policy.
- **Version-specific features:** sprints and backlogs need OpenProject 17.3 or later; on older servers the sprint tools say so instead of failing with a raw error.
- **Version detection:** `test_connection` shows the OpenProject version and whether it is supported. OpenProject reports its version only to admin API keys; for other keys, the server checks which endpoints the instance offers (from its API description) instead.
- **Instance settings matter too.** Whether `update_work_package` can set `percentage_done` (% Complete) depends on the instance's progress calculation mode, set by an administrator under **Administration › Work packages › Progress tracking › Progress calculation mode** (OpenProject 14.6 and later; before 14.6 it was **Progress calculation** under *Work packages › Settings*):
  - **Work-based** (the default): % Complete can be written. If *Work* is set, OpenProject keeps *Work*, *Remaining work* and % Complete consistent, so writing % Complete changes *Remaining work*.
  - **Status-based**: each status sets a fixed % Complete, so it changes only with the status, and writing it fails with HTTP 422 `PropertyIsReadOnly`.
  - In OpenProject 14.0–14.5, % Complete is read-only in both modes (in 14.5, unless a feature flag is on).

  `update_work_package` handles all of these: if the server rejects `percentage_done` as read-only, it skips that field, applies the rest and says so. To check beforehand, `get_work_package_allowed_values(work_package_id, fields="percentageDone")` shows "(read-only)" when % Complete can't be written; it reads OpenProject's own `writable` flag from the work package form. See OpenProject's guides on [progress tracking](https://www.openproject.org/docs/user-guide/time-and-costs/progress-tracking/) and [its settings](https://www.openproject.org/docs/system-admin-guide/manage-work-packages/work-package-progress-tracking/).
- **Time entry activities** differ per instance and project: list the allowed ones with `list_time_entry_activities(work_package_id=...)` before logging time.

### Permission Requirements
Most create/update/delete operations require appropriate permissions:
- **Project Operations**: Require global "Create project" and "Edit project" permissions. Deletion typically requires admin rights
- **Work Package Operations**: Require "Create/Edit work packages" permission in target projects
- **Work Package Relations & Hierarchy**: Require "Edit work packages" permission for creating/modifying parent-child relationships and dependencies
- **Membership Management**: Require "Manage members" permission for target projects
- **Time Entry Operations**: Require time tracking permissions
- **Version Management**: Require project admin or version management permissions
- **User Operations**: Admin privileges may be needed for comprehensive user management
- **Role Management**: Read-only operations generally available; admin privileges may be needed for detailed role information

Use the `check_permissions` tool to diagnose permission-related issues.

## Troubleshooting

### Connection Issues

1. **401 Unauthorized**: Check your API key is correct and active
2. **403 Forbidden**: Ensure your user has the necessary permissions
3. **404 Not Found**: Verify the OpenProject URL and that resources exist
4. **Proxy Errors**: Check proxy settings and authentication

### Debug Mode

Enable debug logging by setting:
```env
LOG_LEVEL=DEBUG
```

### Common Issues

- **No projects found**: Ensure your API user has project view permissions
- **SSL errors**: May occur with self-signed certificates or proxy SSL interception
- **Timeout errors**: Increase timeout or check network connectivity

## Security Considerations

- Never commit your `.env` file to version control
- Use environment variables for sensitive data
- Rotate API keys regularly
- Use HTTPS for all OpenProject connections
- Configure proxy authentication securely if needed

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md): the workflow (an issue first, one change per pull request, Conventional Commits, merge commits), the checks to run locally, the kinds of tests, and the compatibility rules for OpenProject API work.

## License

MIT License: see [LICENSE](LICENSE). This is a fork of [AndyEverything/openproject-mcp-server](https://github.com/AndyEverything/openproject-mcp-server), which declares the MIT License; [NOTICE](NOTICE) records the provenance and credits the upstream authors and contributors.

## Acknowledgments

- Built for the [Model Context Protocol](https://modelcontextprotocol.io/)
- Integrates with [OpenProject](https://www.openproject.org/)
- Inspired by the MCP community

## Support

- 🐛 Issues: [GitHub Issues](https://github.com/LS-Instruments/openproject-mcp-server/issues)
- 🗺️ Plan: [ROADMAP.md](ROADMAP.md) and the [milestones](https://github.com/LS-Instruments/openproject-mcp-server/milestones)
