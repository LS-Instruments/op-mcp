# OpenProject MCP Server (`op-mcp`)

[![CI](https://github.com/LS-Instruments/op-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/LS-Instruments/op-mcp/actions/workflows/ci.yml) ![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen)

**Supported:** OpenProject 15–18 (the last four major versions), tested against each on every change. The tool interface follows [semantic versioning](https://semver.org) from 1.0.0 (see [Compatibility](#compatibility)). Contributions welcome.

This repository was called `openproject-mcp-server` until December 2026 ([#130](https://github.com/LS-Instruments/op-mcp/issues/130)); old links and clones redirect here.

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

- [uv](https://docs.astral.sh/uv/) (fast Python package manager). It also downloads a suitable Python if your system doesn't have one.
- An OpenProject instance (cloud or self-hosted)
- Windows, Linux, or macOS on Apple Silicon. Intel Macs aren't supported: a dependency (cryptography) publishes no ready-made package for them, so an install there needs a Rust toolchain (see [Troubleshooting](#troubleshooting)).
- OpenProject API key (generated from your user profile)

## Installation

The server is the `op-mcp` command. It needs [uv](https://docs.astral.sh/uv/):

```bash
# macOS/Linux
curl -LsSf https://astral.sh/uv/install.sh | sh
# Windows (PowerShell)
powershell -c "irm https://astral.sh/uv/install.ps1 | iex"
```

### Run it from PyPI (recommended)

The server is published on PyPI as [`op-mcp`](https://pypi.org/project/op-mcp/). `uvx` downloads it, together with Python if needed, into a cached environment and runs it. Nothing is installed system-wide:

<!-- x-release-please-start-version -->
```bash
uvx --python 3.14 op-mcp==1.1.0 --version
```
<!-- x-release-please-end -->

**Pin the Python version** (`--python 3.14`). op-mcp supports one Python version, 3.14, and a fresh install on it is tested on Windows, macOS (Apple Silicon) and Linux. Without the option, uv uses whatever Python it finds or, if there is none, downloads the newest release. Another Python can break the install: a newer one may lack ready-made packages for some dependencies, and uv then tries to compile them (see [Troubleshooting](#troubleshooting)).

**Pin the op-mcp version** (`op-mcp==` and the number, as above) wherever an MCP client starts the server. Every start then runs the same release, and upgrading means changing the number (see the [changelog](https://github.com/LS-Instruments/op-mcp/blob/main/CHANGELOG.md)). Without a pin, `uvx op-mcp` keeps reusing the version it downloaded first. `uvx op-mcp@latest` checks PyPI for the newest release at every start instead.

`uvx` resolves the dependencies itself, within the ranges in `pyproject.toml`; it does not use `uv.lock`. To run exactly the dependency versions the tests run against, use a clone (`uv run op-mcp`) or the Docker image.

### Or install the `op-mcp` command

To have `op-mcp` on your `PATH` instead, install it from PyPI with any of:

```bash
uv tool install --python 3.14 op-mcp    # upgrade later with: uv tool upgrade op-mcp
pipx install --python 3.14 op-mcp
pip install op-mcp                       # into a virtual environment with Python 3.14
```

In client configs, use `op-mcp` (or its full path, from `which op-mcp` or `where op-mcp`) as the command, with no `uvx` in front.

### Or try unreleased changes from GitHub

To run the current `main` branch before it is released, e.g. to try a fix:

```bash
uvx --python 3.14 --from git+https://github.com/LS-Instruments/op-mcp op-mcp --version
```

### Or run it from a clone (for development)

```bash
git clone https://github.com/LS-Instruments/op-mcp.git
cd op-mcp
uv sync
uv run op-mcp --version
```

`python -m openproject_mcp` works too.

### Configure

The server needs your OpenProject URL and API key:

```env
OPENPROJECT_URL=https://your-instance.openproject.com
OPENPROJECT_API_KEY=your-api-key-here
```

- **For an MCP client** (Claude Code, Claude Desktop) that starts the server: put them in the client's config as environment variables, as shown in [Connecting an MCP client](#connecting-an-mcp-client-claude-code-claude-desktop). The client decides which directory the server starts in, so a `.env` file there is not reliable; to use a file anyway, pass `--env-file /absolute/path/to/file` in the arguments.
- **When you run `op-mcp` yourself** (e.g. `--transport http`): put them in a file named `.env` in the directory you run it from, or in any file you pass with `--env-file`. In a clone, `cp env_example.txt .env` gives you a commented template.

## Configuration

### Environment Variables

| Variable | Required | Description | Example |
|----------|----------|-------------|---------|
| `OPENPROJECT_URL` | Yes | Your OpenProject instance URL | `https://mycompany.openproject.com` |
| `OPENPROJECT_API_KEY` | Yes | API key from your OpenProject user profile | `8169846b42461e6e...` |
| `OPENPROJECT_PROXY` | No | HTTP proxy URL if needed | `http://proxy.company.com:8080` |
| `LOG_LEVEL` | No | Logging level (DEBUG, INFO, WARNING, ERROR) | `INFO` |
| `MCP_API_KEYS` | HTTP only | Client keys for the HTTP transport (see "Authentication on the network transport") | `key1:Alice,key2:Bob` |
| `MCP_ALLOW_UNAUTHENTICATED` | No | `1` runs the HTTP transport without client keys, on purpose | `1` |
| `MCP_HTTP_HOST`, `MCP_HTTP_PORT` | No | Address for `--transport http` (default `127.0.0.1`, `8000`); any address other than loopback also needs `MCP_ALLOWED_HOSTS` | `0.0.0.0`, `8000` |
| `MCP_ALLOWED_HOSTS` | HTTP off loopback | The host names clients use to reach the HTTP server (see "Which names reach the server") | `mcp.example.com,*.corp.example` |
| `OP_MCP_FILES_DIR` | No | The one directory the attachment tools may read from and write to when the server is reached over HTTP (see below); also confines them over stdio when set | `/srv/op-mcp/files` |

Settings are read from the environment and from one file: the one `--env-file` names, otherwise `.env` in the directory `op-mcp` runs in, if there is one. Environment variables win over the file. They are checked when the server starts: if `OPENPROJECT_URL` or `OPENPROJECT_API_KEY` is missing or invalid, the server stops right away with a message naming the variable. The API key is never written to logs or error messages.

### Getting an API Key

1. Log in to your OpenProject instance
2. Go to **My account** (click your avatar)
3. Navigate to **Access tokens**
4. Click **+ Add** to create a new token
5. Give it a name and copy the generated token

## Usage

### Running the server

```bash
op-mcp                                     # stdio (default): an MCP client starts the server
op-mcp --transport http --port 8000        # an HTTP server, for several clients (on 127.0.0.1 by default)
op-mcp --env-file /path/to/settings.env    # settings from another file
op-mcp --help
```

<!-- x-release-please-start-version -->

Without installing, run them through `uvx` with both versions, e.g. `uvx --python 3.14 op-mcp==1.1.0 --transport http`. From a clone, prefix them with `uv run`.

<!-- x-release-please-end -->

**Authentication on the network transport (HTTP):** it exposes every tool, acting with your OpenProject API key, to anyone who can reach the server. It therefore requires client keys and refuses to start without them:

```bash
export MCP_API_KEYS="key-for-alice:Alice,key-for-bob:Bob"   # or put the line, without export, in the .env file
op-mcp --transport http
```

Clients send one key as `Authorization: Bearer <key>` (or `X-API-Key: <key>`); anything else gets HTTP 401. To run without authentication on purpose (local testing, or a platform that already authenticates users in front of the server), set `MCP_ALLOW_UNAUTHENTICATED=1`. The stdio transport is a local process and needs no keys.

The check is part of the server itself, so it applies however the server is served: by `op-mcp`, the Docker image, or your own code serving the entry point `openproject_mcp.server:mcp` (see [Embedding](#embedding)). Served by anything other than `op-mcp` without `MCP_API_KEYS`, the server starts but answers every request with 401 (and logs why) until keys are set. The keys are read from the environment or the same `.env` file as the other settings. If something in front of the server uses the `Authorization` header for its own authentication, clients send their key as `X-API-Key: <key>` instead. Only `GET /health` is open without a key.

**Which names reach the server (HTTP):** a web page in your browser could otherwise talk to the server: by DNS rebinding (a site points its own name at your server's address) or by posting to it from another site. Every request, `/health` included, is therefore checked before its client key:

- Its `Host` header must be `localhost`, `127.0.0.1`, `::1`, the address it arrived on, or a name in `MCP_ALLOWED_HOSTS`; otherwise it gets **421 Misdirected Request**. The port isn't checked, nor is `X-Forwarded-Host`, and a trailing dot (`mcp.example.com.`) is ignored.
- A request with an `Origin` header (only browsers send one) must come from the server's own origin, or from a page on this machine (`localhost`, 127.0.0.0/8 or `::1`) to a loopback address; otherwise it gets **403 Forbidden Origin**.

`op-mcp --transport http` listens on `127.0.0.1` by default and then needs nothing more. To serve other machines, listen on another address (`MCP_HTTP_HOST=0.0.0.0` or `--host`) and list the names clients use: without `MCP_ALLOWED_HOSTS` the server refuses to start.

```bash
export MCP_ALLOWED_HOSTS="mcp.example.com,*.corp.example"   # names, IP addresses, or *.<domain>
op-mcp --transport http --host 0.0.0.0
```

`MCP_ALLOWED_HOSTS=*` accepts any `Host`, for a proxy in front that already decides which names reach the server. The `Origin` check stays: a browser request whose name only `*` admits gets 403, so list a name as well (`*,mcp.example.com`) if browser pages on that name must reach the server. `FASTMCP_HTTP_HOST_ORIGIN_PROTECTION`, `FASTMCP_HTTP_ALLOWED_HOSTS` and `FASTMCP_HTTP_ALLOWED_ORIGINS` don't change these checks.

**Files on the server:** `upload_attachment` (`file_path`) and `download_attachment` (`save_path`) read and write files on the machine the server runs on. Over stdio that's your own machine, and any path works. Over HTTP a remote client must not reach the server's files (its `.env` holds your OpenProject API key), so these paths are refused unless you set `OP_MCP_FILES_DIR` to one directory. Paths then stay inside it: a relative path is relative to it, and `..` or a symlink pointing out is refused. Downloads replace the file name rather than write through it, so a symlink or hard link there can't redirect them, and a hard-linked file isn't uploaded while paths are confined.

FastMCP's own authentication (`FASTMCP_SERVER_AUTH`) is not supported from op-mcp 2.0: FastMCP 4 no longer reads it. If it is still set without `MCP_API_KEYS`, `op-mcp` refuses to start over HTTP, and a server run another way rejects every request, even with `MCP_ALLOW_UNAUTHENTICATED=1`; set `MCP_API_KEYS` instead. In order: `MCP_API_KEYS`, then `MCP_ALLOW_UNAUTHENTICATED=1` (no authentication), otherwise every request is rejected.

**Upgrading from 1.x:** op-mcp 2.0 removes three things (#281):

- **The SSE transport** (`--transport sse`), which the MCP specification deprecated in 2025-03-26. Use `--transport http`, MCP's streamable HTTP, and point clients at `http://<host>:<port>/mcp`.
- **`FASTMCP_SERVER_AUTH`**, see above. Use `MCP_API_KEYS`.
- **Running the server through FastMCP's own tools**: `fastmcp run`, FastMCP Cloud and `mcp.http_app()` are no longer documented or supported. Use `op-mcp --transport http` or the Docker image; code that serves the server itself uses the one supported entry point (see [Embedding](#embedding)).

**HTTP listens on `127.0.0.1` and checks names from 2.0** (#280): `op-mcp --transport http` listens on `127.0.0.1` by default (1.x: `0.0.0.0`). A server for other machines sets `MCP_HTTP_HOST=0.0.0.0` (or `--host`) and `MCP_ALLOWED_HOSTS`, the names its clients use; without the list, `op-mcp` refuses to start on any address other than loopback, the Docker image included. Requests for other names get 421, and browser requests from other sites 403 (see "Which names reach the server").

**HTTP is stateless from 2.0** (#280): `op-mcp --transport http` and the Docker image assign no `Mcp-Session-Id` and accept requests without one, and `GET /mcp` (the stream for messages the server would send outside a call) and `DELETE /mcp` (ending a session) answer 405; `GET` does so before the client key is checked. MCP clients need no change: sessions are optional in the 2025-11-25 protocol and gone in 2026-07-28, and op-mcp sends nothing outside a call. Replicas behind a load balancer need no session affinity. `FASTMCP_STATELESS_HTTP` doesn't change this.

**Coming from the old entry scripts?** `openproject-mcp-fastmcp.py`, `openproject-mcp-http.py` and `openproject-mcp-sse.py` were removed in the first release ([#52](https://github.com/LS-Instruments/op-mcp/issues/52)). Replace `python openproject-mcp-fastmcp.py` with `op-mcp` (see [Connecting an MCP client](#connecting-an-mcp-client-claude-code-claude-desktop) for client configs), and both `python openproject-mcp-http.py` and `python openproject-mcp-sse.py` with `op-mcp --transport http` (op-mcp 2.0 removed SSE). They read the `.env` next to the script; `op-mcp` reads the one in the current directory, or pass `--env-file /path/to/.env`.

The code lives in the `openproject_mcp` package; [CONTRIBUTING.md](https://github.com/LS-Instruments/op-mcp/blob/main/CONTRIBUTING.md#code-layout) describes its layout.

### Connecting an MCP client (Claude Code, Claude Desktop)

Both run the server from PyPI with pinned Python and op-mcp versions (see [Run it from PyPI](#run-it-from-pypi-recommended)). Each user needs their own [API key](#getting-an-api-key).

**Claude Code** (CLI or VS Code extension):

<!-- x-release-please-start-version -->
```bash
claude mcp add -s user openproject \
  -e OPENPROJECT_URL=https://your-instance.openproject.com \
  -e OPENPROJECT_API_KEY=your-api-key \
  -- uvx --python 3.14 op-mcp==1.1.0
```
<!-- x-release-please-end -->

`-s user` makes the server available in all your projects; without it, it's added to the current project only. In Windows PowerShell, write the command on one line without the `\`. Check it with `claude mcp list` (it should say `✓ Connected`). To upgrade, remove it (`claude mcp remove -s user openproject`) and add it again with the new version.

To use a server running with `--transport http` instead, add it by URL with one of its client keys:

```bash
claude mcp add --transport http openproject http://your-server:8000/mcp \
  -H "Authorization: Bearer key-for-alice"
```

`your-server` must be one of the server's `MCP_ALLOWED_HOSTS` (or `localhost`); otherwise every request gets 421.

**Claude Desktop** (its Cowork sessions use the same servers): open Settings → Developer → Edit Config. This opens `claude_desktop_config.json` (Windows: `%APPDATA%\Claude\claude_desktop_config.json`; macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`; Linux: `~/.config/Claude/claude_desktop_config.json`). Add the `openproject` entry, next to any servers already under `mcpServers`:

<!-- x-release-please-start-version -->
```json
{
  "mcpServers": {
    "openproject": {
      "command": "/Users/you/.local/bin/uvx",
      "args": ["--python", "3.14", "op-mcp==1.1.0"],
      "env": {
        "OPENPROJECT_URL": "https://your-instance.openproject.com",
        "OPENPROJECT_API_KEY": "your-api-key"
      }
    }
  }
}
```
<!-- x-release-please-end -->

- **`command` is the full path of `uvx`, not `uv`.** Both programs sit in the same folder. Desktop apps usually don't see your shell's `PATH`, so plain `"uvx"` often fails. Find the path with `which uvx` (macOS/Linux, typically `/Users/you/.local/bin/uvx`) or `where uvx` (Windows, typically `C:\Users\you\.local\bin\uvx.exe`). In JSON, write Windows backslashes doubled: `"C:\\Users\\you\\.local\\bin\\uvx.exe"`.
- **Restart Claude Desktop completely**: quit it (macOS: Cmd+Q; Windows: right-click the tray icon → Quit) and open it again. Closing the window is not enough.
- **To upgrade**, change the version in `args` and restart.

To run from a clone instead, use `"command": "uv"` (full path) with `"args": ["run", "--directory", "/path/to/op-mcp", "op-mcp"]`.

If a client fails to connect, check the URL and API key, then run the same command and arguments in a terminal, with `OPENPROJECT_URL` and `OPENPROJECT_API_KEY` set: it prints the reason.

### Docker (HTTP server)

The image runs `op-mcp --transport http` on port 8000 of every interface in the container (`MCP_HTTP_HOST=0.0.0.0`) as a non-root user, with the dependencies from `uv.lock`. Build it from a clone and run it with your OpenProject settings, at least one client key, and the names clients use to reach it:

```bash
docker build -t op-mcp .
docker run -d --name op-mcp -p 8000:8000 \
  -e OPENPROJECT_URL=https://your-instance.openproject.com \
  -e OPENPROJECT_API_KEY=your-api-key \
  -e MCP_API_KEYS="key-for-alice:Alice,key-for-bob:Bob" \
  -e MCP_ALLOWED_HOSTS=your-server \
  op-mcp
```

Or keep the settings in a file and pass `--env-file op-mcp.env` in place of the four `-e` options. Docker reads that file literally: one `KEY=value` per line, no quotes and no `export` (quotes would become part of the value, and a quoted client key would never match):

```env
OPENPROJECT_URL=https://your-instance.openproject.com
OPENPROJECT_API_KEY=your-api-key
MCP_API_KEYS=key-for-alice:Alice,key-for-bob:Bob
MCP_ALLOWED_HOSTS=your-server
```

 MCP clients connect to `http://your-server:8000/mcp` with `Authorization: Bearer key-for-alice` (see "Connecting an MCP client" above). Without `MCP_API_KEYS` the container exits with "Refusing to start without authentication", and without `MCP_ALLOWED_HOSTS` with "Refusing to start: listening on 0.0.0.0 needs MCP_ALLOWED_HOSTS".

- **Allowed hosts:** list every name, and every address of the Docker host, that clients put in the URL: requests arrive on the container's own address, so the Docker host's address is not allowed by itself. Published on loopback only (`-p 127.0.0.1:8000:8000`), `MCP_ALLOWED_HOSTS=localhost` is enough.

- **Health:** `GET /health` answers `{"status":"ok"}` without a client key, and the image's `HEALTHCHECK` uses it, so `docker ps` shows `healthy`. It checks that the server is up, not that OpenProject is reachable (the `test_connection` tool does that).
- **Port:** to publish on another host port, change only `-p`, e.g. `-p 9000:8000`. To change the port inside the container, set `-e MCP_HTTP_PORT=9000` and publish that port, `-p 9000:9000`; the healthcheck follows the variable.
- **Arguments:** anything after the image name replaces the default `--transport http`; without it the server would start on stdio and exit at once. Prefer the environment variables (`MCP_HTTP_PORT`, `LOG_LEVEL`, ...) to arguments.
- **TLS:** the server speaks plain HTTP; put it behind a reverse proxy that terminates HTTPS when clients reach it over a network.
- **Behind a reverse proxy:** the server checks the `Host` the proxy sends. Caddy and Traefik pass the client's on; nginx needs `proxy_set_header Host $host;`. Otherwise list the name the proxy uses for the server (e.g. `op-mcp`). A browser page served over HTTPS by the proxy gets 403 unless the proxy's `X-Forwarded-Proto` is trusted (uvicorn's `FORWARDED_ALLOW_IPS`): the server sees `http`.
- **Published image:** from the first release ([#52](https://github.com/LS-Instruments/op-mcp/issues/52)) every version is also on GHCR as `ghcr.io/ls-instruments/op-mcp` (tags such as `2.1.0`, `2.1` and `latest`; linux/amd64 and linux/arm64). Use it in place of `op-mcp` in the run command above and skip the build. To check that an image was built by this repository's release workflow, from `main`: `gh attestation verify oci://ghcr.io/ls-instruments/op-mcp:<version> -R LS-Instruments/op-mcp --signer-workflow LS-Instruments/op-mcp/.github/workflows/release.yml --source-ref refs/heads/main`. Each release's changes are in its [GitHub release](https://github.com/LS-Instruments/op-mcp/releases) notes and in `CHANGELOG.md`.

### Embedding

To serve op-mcp from your own code or on a hosting platform for MCP servers, use the one supported entry point, the server object **`openproject_mcp.server:mcp`**. It carries every tool, the server instructions and the client-key check, and reads its settings like `op-mcp` does (the environment, then `.env` in the current directory). How you serve it is up to you: FastMCP's own ways of running a server (`fastmcp run`, FastMCP Cloud, `mcp.http_app()`) change with each FastMCP major, so op-mcp doesn't document or test them, and its version numbers don't track their changes. Set `MCP_API_KEYS` as for `--transport http`; without it every request is refused. The `Host` and `Origin` checks (see "Which names reach the server") and stateless HTTP are `op-mcp`'s, not the server object's: if you serve it over HTTP yourself, configure your server's own DNS-rebinding protection.

### Available Tools

The full, always-current tool reference is **[docs/tools.md](https://github.com/LS-Instruments/op-mcp/blob/main/docs/tools.md)**: every tool with its description and parameters (types, required/optional, defaults, limits). It is generated from the registered tools, and a test fails if it is out of date:

```bash
uv run python -m openproject_mcp.utils.tool_docs   # regenerate docs/tools.md after changing a tool
```

Tools are grouped by area: connection and permissions, projects, work packages (incl. allowed values and status transitions, hierarchy and relations), time tracking, users and roles, memberships, versions, news, attachments, and sprints and backlog. All tools take flat parameters.

The server also sends every MCP client short **instructions** on how OpenProject behaves across tools (relations, rescheduling, inherited dates, cascading deletes, list defaults); docs/tools.md shows them.

### Claude plugin and skill

From 1.1.0 on, op-mcp comes with a Claude skill, **[openproject-project-management](https://github.com/LS-Instruments/op-mcp/tree/main/plugins/op-mcp/skills/openproject-project-management)**: a working method for managing projects through these tools. It proposes changes before writing them and verifies them after, creates work in the order that keeps dates right, re-runs a plan without duplicates, lists everything a delete takes with it before asking, and builds status reports. Each release of the skill matches the tools of the same op-mcp release.

**Claude Code: the plugin** installs the skill and the MCP server together. It needs [uv](https://docs.astral.sh/uv/) on your `PATH`, because it runs the server with `uvx`, at the op-mcp version of the plugin.

```bash
claude plugin marketplace add LS-Instruments/op-mcp@release
claude plugin install op-mcp@op-mcp --config openproject_url=https://openproject.example.com
echo '{"openproject_api_key": "<your API key>"}' | claude plugin configure op-mcp@op-mcp --values-stdin
```

Or, in a Claude Code session, run `/plugin marketplace add LS-Instruments/op-mcp@release` and `/plugin install op-mcp@op-mcp`, which asks for the URL and the [API key](#getting-an-api-key). The key is kept in the system's credential store. Restart Claude Code afterwards. The `release` branch holds the latest release.

- If you added op-mcp by hand before (`claude mcp add ... openproject`), remove it with `claude mcp remove openproject`, or every tool appears twice.
- With the plugin, the tools are named `mcp__plugin_op-mcp_openproject__<tool>` instead of `mcp__openproject__<tool>`. Update any permission rules that name them.
- Skills uploaded to claude.ai also appear in Claude Code. If you have uploaded the zip below, delete it there, or Claude Code has two copies of the skill, which can be of different versions.
- **Updates** aren't automatic for this marketplace unless you turn them on (`/plugin` → Marketplaces). To update by hand: `claude plugin marketplace update op-mcp`, then `claude plugin update op-mcp@op-mcp`.

**claude.ai: the skill alone.** Download [`openproject-project-management.zip`](https://github.com/LS-Instruments/op-mcp/releases/latest/download/openproject-project-management.zip) from the latest release, then in claude.ai go to Customize → Skills → **+** → Create skill → Upload a skill. Skills need code execution to be turned on. The skill works only where the chat can also use op-mcp's tools. To update it, delete the skill and upload the new zip.

### Prompting tips

- Give IDs when you have them: "#123" is clearer than "the login task".
- Name the project and give context: "in `<project>`, `<person>`'s work in progress", not "find tasks".
- Be complete: who, what, when ("assign #123 to `<person>`, due `<date>`").
- Names are fine: the agent looks up the IDs of projects, people and statuses.
- Dates: the tools take YYYY-MM-DD. The agent converts other formats, but an unambiguous date avoids mistakes (20/12 or 12/20?).
- Combine filters in one request: "open work in X, assigned to Y, priority High".
- Chain steps: "create A, then log 2 h on it".
- Ask to see an item, and what goes with it, before deleting it.
- For long lists, ask for more: pages hold up to 100.
- If the agent misunderstands, split the request into smaller steps.
- "Not found": ask for the list of projects to get the exact name. "Access denied": ask the agent to run `check_permissions`, then ask an OpenProject admin. Connection problems: ask it to run `test_connection`.
- Not sure what is possible? Ask: "I want to `<goal>`: which OpenProject tools can do that?"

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
# Disposable container (needs Docker): starts openproject/openproject:18.0.1 on
# 127.0.0.1, creates an admin API token and a scratch project, removes it afterwards.
OPENPROJECT_DOCKER=1 uv run pytest -m integration -v

# Keep the container between runs (skips the ~1 minute boot next time):
OPENPROJECT_DOCKER=1 OPENPROJECT_DOCKER_KEEP=1 uv run pytest -m integration -v

# Another OpenProject version:
OPENPROJECT_DOCKER=1 OPENPROJECT_DOCKER_IMAGE=openproject/openproject:16.6.10 uv run pytest -m integration -v

# A live instance instead (creates and deletes work packages in that project):
OPENPROJECT_SMOKE=1 OPENPROJECT_TEST_PROJECT_ID=<id> uv run pytest -m integration -v
```

Remove a kept container with `docker rm -f op-mcp-test-18.0.1`. The harness lives in `tests/openproject_container.py` and the fixtures in `tests/conftest.py`.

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

- **OpenProject versions:** the last four major versions are supported (currently **15–18**). [docs/compatibility.md](https://github.com/LS-Instruments/op-mcp/blob/main/docs/compatibility.md) lists each tool's minimum version and the API endpoints it uses, generated from the code and the API specs recorded from each version. Every pull request that touches the client or the tools runs the integration tests against each of them in disposable containers (`.github/workflows/integration.yml`). See [docs/versioning.md](https://github.com/LS-Instruments/op-mcp/blob/main/docs/versioning.md) for the policy.
- **The tool interface** (tool names, parameters, how failures are reported) follows [semantic versioning](https://semver.org) from 1.0.0: a breaking change comes only with a new major version, announced in the release notes. The wording and layout of the text the tools return may change in any release. Tools marked *experimental* are outside this promise; none is left since the weekly report was removed in 1.1.0. [docs/versioning.md](https://github.com/LS-Instruments/op-mcp/blob/main/docs/versioning.md#the-mcp-tool-interface) has the exact rules.
- **Version-specific features:** sprints and backlogs need OpenProject 17.3 or later; on older servers the sprint tools say so instead of failing with a raw error.
- **Version detection:** `test_connection` shows the OpenProject version and whether it is supported. OpenProject reports its version only to admin API keys; for other keys, the server checks which endpoints the instance offers (from its API description) instead.
- **Instance settings matter too.** Whether `update_work_package` can set `percentage_done` (% Complete) depends on the instance's progress calculation mode, set by an administrator under **Administration › Work packages › Progress tracking › Progress calculation mode**:
  - **Work-based** (the default): % Complete can be written. If *Work* is set, OpenProject keeps *Work*, *Remaining work* and % Complete consistent, so writing % Complete changes *Remaining work*.
  - **Status-based**: each status sets a fixed % Complete, so it changes only with the status, and writing it fails with HTTP 422 `PropertyIsReadOnly`.

  `update_work_package` handles both: if the server rejects `percentage_done` as read-only, it skips that field, applies the rest and says so. To check beforehand, `get_work_package_allowed_values(work_package_id, fields="percentageDone")` shows "(read-only)" when % Complete can't be written; it reads OpenProject's own `writable` flag from the work package form. See OpenProject's guides on [progress tracking](https://www.openproject.org/docs/user-guide/time-and-costs/progress-tracking/) and [its settings](https://www.openproject.org/docs/system-admin-guide/manage-work-packages/work-package-progress-tracking/).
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
2. **421 Misdirected Request** from op-mcp's HTTP server: the name in the client's URL is not in the server's `MCP_ALLOWED_HOSTS`; add it, or use one that is. Behind a reverse proxy, it is the `Host` the proxy sends.
3. **403 Forbidden Origin** from op-mcp's HTTP server: a browser request from a page on another site, or, under `MCP_ALLOWED_HOSTS=*`, on a name that only `*` admits.
4. **403 Forbidden**: Ensure your user has the necessary permissions
5. **404 Not Found**: Verify the OpenProject URL and that resources exist
6. **Proxy Errors**: Check proxy settings and authentication

### Debug Mode

Enable debug logging by setting:
```env
LOG_LEVEL=DEBUG
```

### Starting the server from an MCP client

- **`error: unrecognized subcommand 'op-mcp==…'`**: the client's `command` points to `uv` (`uv.exe`) instead of `uvx` (`uvx.exe`). Use `uvx`, or keep `uv` and put `"tool", "run"` before the other arguments.
- **`Failed to build cryptography` on an Intel Mac** (asking for Rust or `cargo`): cryptography publishes no ready-made package for Intel Macs, so uv tries to compile it. Intel Macs aren't supported ([#230](https://github.com/LS-Instruments/op-mcp/issues/230)); install a Rust toolchain if you want to try anyway, or run op-mcp from the Docker image.
- **`Failed to build lupa` (or another package), often with a `UnicodeDecodeError`**: uv picked a Python newer than the supported one (3.14), found no ready-made package for it, and tried to compile one. Add `--python 3.14` before `op-mcp==…`, as in the examples above, and restart the client. Further information: [#207](https://github.com/LS-Instruments/op-mcp/issues/207).
- **The client only says "Server disconnected"**: its log shows the server's own error. Claude Desktop: Settings → Developer → Open Logs Folder, file `mcp-server-openproject.log`. Or run the same command and arguments in a terminal.

### Common Issues

- **No projects found**: Ensure your API user has project view permissions
- **SSL errors**: May occur with self-signed certificates or proxy SSL interception
- **Timeout errors**: Increase timeout or check network connectivity

## Security Considerations

To report a vulnerability in op-mcp, see [SECURITY.md](https://github.com/LS-Instruments/op-mcp/blob/main/SECURITY.md): use GitHub's private reporting, not a public issue.

- Never commit your `.env` file to version control
- Use environment variables for sensitive data
- Rotate API keys regularly
- Use HTTPS for all OpenProject connections
- Configure proxy authentication securely if needed

## Contributing

See [CONTRIBUTING.md](https://github.com/LS-Instruments/op-mcp/blob/main/CONTRIBUTING.md): the workflow (an issue first, one change per pull request, Conventional Commits, merge commits), the checks to run locally, the kinds of tests, and the compatibility rules for OpenProject API work.

## License

MIT License: see [LICENSE](https://github.com/LS-Instruments/op-mcp/blob/main/LICENSE). This is a fork of [AndyEverything/openproject-mcp-server](https://github.com/AndyEverything/openproject-mcp-server), which declares the MIT License; [NOTICE](https://github.com/LS-Instruments/op-mcp/blob/main/NOTICE) records the provenance and credits the upstream authors and contributors.

## Acknowledgments

- Built for the [Model Context Protocol](https://modelcontextprotocol.io/)
- Integrates with [OpenProject](https://www.openproject.org/)
- Inspired by the MCP community

## Support

- 🐛 Issues: [GitHub Issues](https://github.com/LS-Instruments/op-mcp/issues)
- 🗺️ Plan: the [release milestones](https://github.com/LS-Instruments/op-mcp/milestones) and the [op-mcp roadmap](https://github.com/orgs/LS-Instruments/projects/1) project
