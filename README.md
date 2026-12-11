# OpenProject MCP Server (`op-mcp`)

[![CI](https://img.shields.io/github/actions/workflow/status/LS-Instruments/op-mcp/ci.yml?branch=main&label=CI)](https://github.com/LS-Instruments/op-mcp/actions/workflows/ci.yml?query=branch%3Amain) [![Integration tests on OpenProject 15–18](https://img.shields.io/github/actions/workflow/status/LS-Instruments/op-mcp/integration.yml?branch=main&label=OpenProject%2015%E2%80%9318)](https://github.com/LS-Instruments/op-mcp/actions/workflows/integration.yml?query=branch%3Amain) [![Coverage](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2FLS-Instruments%2Fop-mcp%2Fbadges%2Fcoverage.json)](https://github.com/LS-Instruments/op-mcp/actions/workflows/ci.yml?query=branch%3Amain) [![PyPI](https://img.shields.io/pypi/v/op-mcp)](https://pypi.org/project/op-mcp/) [![Docker image on GHCR](https://img.shields.io/badge/ghcr.io-ls--instruments%2Fop--mcp-blue?logo=docker&logoColor=white)](https://github.com/LS-Instruments/op-mcp/pkgs/container/op-mcp) [![License: MIT](https://img.shields.io/github/license/LS-Instruments/op-mcp)](https://github.com/LS-Instruments/op-mcp/blob/main/LICENSE)

**Let Claude plan, run and report on your OpenProject projects, and show you every change before it makes it.**

op-mcp is for teams who run their projects in OpenProject and use Claude: project managers, team leads, and whoever keeps the plan up to date. Ask Claude to plan a project from a brief, report on its status, log time or restructure the work. It shows you the change set, waits for your go-ahead, then checks what OpenProject did.

It has two parts, built and tested together:

- **The connector** gives Claude 55 tools for your OpenProject. It runs on your own computer and acts as you, with your API key. In Claude Desktop it installs as an extension; technically, it is an MCP server.
- **The skill** gives Claude the working method: change sets before writes, checks after them, and the order of steps that keeps dates right.

In Claude Code, a plugin installs both. op-mcp supports OpenProject 15–18 (the last four major versions) and is tested against each on every code change and nightly. Its tool interface follows [semantic versioning](https://semver.org) (see [Compatibility](#compatibility)).

**Website:** [ls-instruments.github.io/op-mcp](https://ls-instruments.github.io/op-mcp/), with the quick start in screenshots. op-mcp is an independent open-source project (MIT), not affiliated with OpenProject GmbH.

## Quick start

### Claude Desktop

1. **Install the connector.** Download [`op-mcp.mcpb`](https://github.com/LS-Instruments/op-mcp/releases/latest/download/op-mcp.mcpb). In Claude Desktop, open **Settings**, choose **Desktop app**, scroll down to **Extensions** and click **Manage**. Drag `op-mcp.mcpb` into that window, click **Install**, then **Configure**: enter your OpenProject's address and your [API key](#getting-an-api-key). Switch the extension on.

   <a href="https://ls-instruments.github.io/op-mcp/#desktop-extension"><img src="https://ls-instruments.github.io/op-mcp/img/desktop-extensions.png" width="200" alt="Claude Desktop's Extensions window, with a drop area for .mcpb files"></a> <a href="https://ls-instruments.github.io/op-mcp/#desktop-extension"><img src="https://ls-instruments.github.io/op-mcp/img/desktop-configure.png" width="160" alt="The connector's configuration dialog, with the OpenProject address and API token fields"></a> <a href="https://ls-instruments.github.io/op-mcp/#desktop-extension"><img src="https://ls-instruments.github.io/op-mcp/img/desktop-enabled.png" width="140" alt="The connector installed and switched on"></a>

2. **Add the skill.** Download [`openproject-project-management.zip`](https://github.com/LS-Instruments/op-mcp/releases/latest/download/openproject-project-management.zip). The skill needs **Create and edit files**: click your name at the bottom of the sidebar → **Settings** → **Capabilities** and switch it on (**Code execution and file creation** in older versions). Then click **Plugins** in the sidebar → **Add** → **Upload plugin**, drop the zip into the box and click **Upload**. The skill appears under **Your plugins** as "Openproject project management". If your sidebar shows **Customize** instead of Plugins: Customize → Skills → **+** → **Create skill** → **Upload a skill**. The skill lives in your Claude account, so you add it once; the connector is installed on each computer.

More in [Claude Desktop and Cowork](#claude-desktop-and-cowork).

### Claude Code

In a Claude Code session, the plugin installs the connector and the skill together. It needs [uv](https://docs.astral.sh/uv/):

```text
/plugin marketplace add LS-Instruments/op-mcp@release
/plugin install op-mcp@op-mcp
```

It asks for your OpenProject's address and API key. More, and the shell commands, in [Claude plugin and skill](#claude-plugin-and-skill).

### Other ways

- **claude.ai:** the skill alone, see [Claude plugin and skill](#claude-plugin-and-skill).
- **Claude Desktop by hand, Claude Code without the plugin, any other MCP client:** see [Installation](#installation) and [Connecting an MCP client](#connecting-an-mcp-client-claude-code-claude-desktop).
- **An HTTP server or Docker,** for a shared service account or an agent platform: see [Docker (HTTP server)](#docker-http-server).

## What Claude can do

- **Plan a project from a brief:** phases, tasks, milestones and dependencies, with the fixed dates pinned, shown as a change set before anything is created.
- **Report:** weekly status, stand-ups, sprint reviews and one-page summaries from the work packages and logged time, posted as project news if you ask.
- **Track time:** log, correct and list time entries.
- **Work the backlog and sprints** (OpenProject 17.3 or later): re-prioritise, re-assign, move work between versions.
- **Restructure and clean up:** re-parent work, change dependencies, remove what is no longer needed, with every side effect listed before and after.

Every write reports what OpenProject rescheduled on its own, and every delete what went with it. Claude Desktop and Claude Code get the same facts from each tool: readable text in Desktop, structured data in Claude Code, both built from one result. The connector's tools cover projects, work packages, relations, time tracking, memberships, versions, news, attachments, sprints and backlog: [docs/tools.md](https://github.com/LS-Instruments/op-mcp/blob/main/docs/tools.md) lists them, [docs/compatibility.md](https://github.com/LS-Instruments/op-mcp/blob/main/docs/compatibility.md) gives each one's minimum OpenProject version.

## op-mcp and OpenProject's own MCP server

Since 18.0, OpenProject ships its own [MCP server](https://www.openproject.org/docs/system-admin-guide/ai/mcp-server/) in the Community edition (from 17.2 to 17.9 it was an Enterprise add-on). It is built in at `/mcp`, needs nothing installed, and comes with 25 tools: work packages (search, create, update), comments (list, add), relations and time entries (list, create, update, delete), and search over projects, users, versions, labels and custom fields. Each person connects as themselves, with a personal API token or through OAuth. op-mcp is a companion to it, not a replacement. What op-mcp adds:

- wider coverage: creating, changing and deleting projects; deleting work packages; listing children and filtering by parent; memberships, news, attachments, sprints and backlog; richer work-package filters (55 tools);
- answers that list the work packages OpenProject rescheduled after a write;
- lock versions handled for the agent (both servers use OpenProject's optimistic locking; op-mcp reads the lock version itself and retries once on a conflict);
- failures flagged as errors with one of nine fixed categories, and a tool interface under semantic versioning;
- [the skill](#claude-plugin-and-skill) and the Claude Code plugin;
- OpenProject 15–17, where the Community edition has no MCP server.

OpenProject's server is the simpler choice when its tools cover what you do: there is nothing to install. op-mcp acts as one user, the owner of its API key. Both servers can be connected side by side. [docs/native-mcp.md](https://github.com/LS-Instruments/op-mcp/blob/main/docs/native-mcp.md) compares them tool by tool, with sources.

This repository was called `openproject-mcp-server` until December 2026 ([#130](https://github.com/LS-Instruments/op-mcp/issues/130)); old links and clones redirect here. It started as a fork of [AndyEverything/openproject-mcp-server](https://github.com/AndyEverything/openproject-mcp-server).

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
uvx --python 3.14 op-mcp==2.0.0 --version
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
| `OPENPROJECT_URL` | Yes | Your OpenProject address. `https://` is added when it has no scheme; an address copied from a project, work package, My page, admin or API page is cut back to the instance address; otherwise, enter the instance address itself (see [the address](#the-openproject-address)). No user name or password in it: op-mcp signs in with the API key | `https://mycompany.openproject.com` |
| `OPENPROJECT_API_KEY` | Yes | API key from your OpenProject user profile | `8169846b42461e6e...` |
| `OPENPROJECT_PROXY` | No | HTTP proxy, as `http://host[:port]` or `https://host[:port]` (credentials allowed: `http://user:password@host:port`); empty: none | `http://proxy.company.com:8080` |
| `LOG_LEVEL` | No | Logging level: DEBUG, INFO, WARNING, ERROR or CRITICAL, in any case (empty: INFO) | `INFO` |
| `MCP_API_KEYS` | HTTP only | Client keys for the HTTP transport, comma-separated `key:Name` pairs (see "Authentication on the network transport"); an entry that isn't `key:Name` stops the server | `key1:Alice,key2:Bob` |
| `MCP_ALLOW_UNAUTHENTICATED` | No | `1` runs the HTTP transport without client keys, on purpose; `0` or empty: off. Any other value (`true`, `yes`) stops the server | `1` |
| `MCP_HTTP_HOST`, `MCP_HTTP_PORT` | No | Default address for `--transport http` (`--host`, `--port` override them; default `127.0.0.1`, `8000`). The host is an IP address or a name, without a scheme, path or port; empty listens on every interface, IPv4 and IPv6. Any address other than loopback also needs `MCP_ALLOWED_HOSTS`. The port is 0 to 65535; 0 picks a free port, empty means 8000 | `0.0.0.0`, `8000` |
| `MCP_ALLOWED_HOSTS` | HTTP off loopback | The host names clients use to reach the HTTP server (see "Which names reach the server"). Comma-separated: names, IP addresses (IPv6 in brackets or bare), `*` alone, or `*.` before a name; no scheme, path or port. A malformed entry stops the server, on every transport | `mcp.example.com,*.corp.example` |
| `OP_MCP_FILES_DIR` | No | The one directory the attachment tools may read from and write to when the server is reached over HTTP (see below); also confines them over stdio when set. It must exist when the server starts; a relative path is relative to the directory it starts in | `/srv/op-mcp/files` |

Settings are read from the environment and from one file: the one `--env-file` names, otherwise `.env` in the directory `op-mcp` runs in, if there is one. Environment variables win over the file. The file sets op-mcp's settings only: it is not copied into the process environment, so variables for other programs (`SSL_CERT_FILE` for a company CA, `FORWARDED_ALLOW_IPS` for uvicorn) go in the environment; op-mcp logs a warning naming any such variable it finds in the file, never its value (a line that isn't an upper-case `NAME=value` is only counted: it may be a pasted key). (FastMCP reads its own `FASTMCP_*` settings from `.env` in the current directory itself, not from `--env-file`.) Names are matched exactly, in upper case (`openproject_url` is not `OPENPROJECT_URL`). Every setting is checked when the server starts, whatever the transport: if `OPENPROJECT_URL` or `OPENPROJECT_API_KEY` is missing, or a setting is invalid, the server stops right away with one line naming each variable (`op-mcp: invalid settings: …`), never its value. The API key is never written to logs or error messages.

### The OpenProject address

`OPENPROJECT_URL` is the address of your OpenProject, such as `https://openproject.example.com`. op-mcp reads it the same way whichever way it is set (the environment, a settings file, the extension's or the plugin's address field):

- without a scheme, it adds `https://` (`openproject.example.com` → `https://openproject.example.com`);
- it cuts the address at the first OpenProject page in its path, `projects`, `work_packages`, `my`, `admin` or `api` (`https://openproject.example.com/projects/demo/work_packages/42` → `https://openproject.example.com`), and drops a query, a fragment and trailing slashes;
- it keeps any other path, for an OpenProject installed under a sub-path (`https://example.com/openproject`).

So an address copied from a project, a work package, My page, an admin or an API page is cut back to the instance address, but one copied from any other page (such as `/notifications` or `/news`) is not: enter the instance address itself. With such a path, every call fails: as `Not found`, or as `Internal error` when a web page, or an empty answer to a read, comes back instead of OpenProject's API, and both messages name `OPENPROJECT_URL`.

An OpenProject installed under a sub-path named like one of those pages (`https://example.com/projects`) is therefore cut too, and can't be used. At start-up op-mcp logs the address it uses, and why it differs from the one set (a cut is logged as a warning); it never logs the token. An address with another scheme (`ftp://`), without a host, with a space in its host, or with an invalid port stops the server, like any invalid setting; so does an address with a user name, with or without a password (`https://user:password@openproject.example.com`): op-mcp signs in with `OPENPROJECT_API_KEY` only, and the message never repeats the address.

### Getting an API Key

1. Log in to your OpenProject instance.
2. Click your avatar, then **Account settings** (**My account** before OpenProject 18).
3. Open **Access tokens**.
4. Click **+ API token**, give it a name, such as "Claude on my computer", and choose when it expires.
5. Copy the token: OpenProject shows it only once.

The [website](https://ls-instruments.github.io/op-mcp/#api-key) shows these steps in screenshots.

From OpenProject 18, API tokens can expire: you choose when (or never) as you create one. An expired token is rejected like a wrong one, so every call then fails with `Access denied` and a hint that the key may have expired. Create a new token the same way and set it as `OPENPROJECT_API_KEY`.

## Usage

### Running the server

```bash
op-mcp                                     # stdio (default): an MCP client starts the server
op-mcp --transport http --port 8000        # an HTTP server, for several clients (on 127.0.0.1 by default)
op-mcp --env-file /path/to/settings.env    # settings from another file
op-mcp --help
```

<!-- x-release-please-start-version -->

Without installing, run them through `uvx` with both versions, e.g. `uvx --python 3.14 op-mcp==2.0.0 --transport http`. From a clone, prefix them with `uv run`.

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

op-mcp 2.0 also checks every setting when it starts, on every transport (#279). Settings 1.x accepted, ignored or read differently now stop it with one line naming the variable:

- an `MCP_API_KEYS` entry that isn't `key:Name` (it was skipped);
- `MCP_ALLOW_UNAUTHENTICATED` other than `1`, `0` or empty: `true` or `yes` meant "off" and now stop the server;
- an `OPENPROJECT_PROXY` that isn't `http://host[:port]` or `https://host[:port]`;
- an `OPENPROJECT_URL` with a user name, with or without a password (`https://user:password@openproject.example.com`, #437): 1.x started, then failed every call, since op-mcp also sends the API key. Remove them: the API key is the only credential op-mcp uses (a proxy's own credentials stay in `OPENPROJECT_PROXY`);
- an `MCP_HTTP_HOST` or `--host` with a scheme, a path or a port, and an `MCP_HTTP_PORT` or `--port` outside 0-65535, also over stdio, where they used to be ignored;
- an `OP_MCP_FILES_DIR` that doesn't exist when the server starts (each file call used to fail);
- names in lower or mixed case: `openproject_url` or `log_level` used to work and are now ignored.

Two command-line values are now taken as given (#279):

- `--host ""` listens on every interface, IPv4 and IPv6, even when `MCP_HTTP_HOST` is set; 1.x fell back to `MCP_HTTP_HOST`, or `0.0.0.0` (IPv4 only);
- `--port 0` picks a free port; 1.x fell back to `MCP_HTTP_PORT`, or 8000.

The settings file (`--env-file`, or `.env`) now sets op-mcp's settings only (#279). 1.x copied the whole file into the process environment, so a `SSL_CERT_FILE`, `SSL_CERT_DIR`, `FORWARDED_ALLOW_IPS` or (with `--env-file`) `FASTMCP_*` in it reached OpenSSL, uvicorn or FastMCP. Set those in the environment instead (`docker run -e`, or Docker's own `--env-file`); op-mcp's warning names the ones it finds in the file.

**`OPENPROJECT_URL` is read more leniently from 2.0** (#203, see [the address](#the-openproject-address)): an address without a scheme gets `https://` (1.x refused it), and an address is cut before the first OpenProject page in its path (`projects`, `work_packages`, `my`, `admin` or `api`), losing its query and fragment. 1.x used such an address as given, so an OpenProject installed under a sub-path with one of those names (`https://example.com/projects`) can't be used from 2.0. An address with a space in its host now stops the server. op-mcp logs the address it uses at start-up.

**An answer that isn't JSON is an error from 2.0** (#203): when the address answers a request with success but with something other than OpenProject's JSON object, such as an HTML sign-in or error page, a JSON array or a bare string, or answers a read with no body at all, the call fails with `Internal error`, naming `OPENPROJECT_URL`. 1.x read such an answer as an empty result, so a read could succeed with nothing in it. Reading one of OpenProject's forms is a read too, though it goes over POST (#424): `get_work_package_allowed_values`, `list_time_entry_activities` and the form `create_work_package` reads first, where 1.x read an empty form: no allowed values, no activities, or a work package created without the form. A delete may still answer with no body (its `204 No Content`), but a create (#424) or an update (#431) may not: one whose success answer holds no item, no body or no ID, fails with `Internal error`, saying the item may have been created or changed and how to check it, where 1.x reported a success with no ID or empty fields (`Work package #None created successfully!`, `Work package #None updated successfully!`, `Name: N/A`). After such an error from a tool that writes, check whether the change was made before retrying. `check_permissions` reports a failed request with its category too, like every other tool (`Access denied` for a wrong token); 1.x reported every failure as `OpenProject error: OpenProject returned no information about this API key`.

**A download redirected to a web page is an error from 2.0** (#421): when OpenProject sends `download_attachment` on to where it stores the file, such as an external file storage, and that address answers with a web page (a sign-in or error page) for a file that isn't one, the call fails with `Internal error`, naming only that address's scheme and host, whatever the page's status. 1.x returned the page as the attachment's content, or, with an error status, reported it as OpenProject's (`Access denied` with the API key's hint, for example). An error from that address that isn't a page, such as a storage's XML `403` for an expired link, keeps the category of its status (`Access denied`, `Not found`, ...), but its message names only the address's scheme and host: no longer the answer's body, nor OpenProject's hints about the API key, permissions or `OPENPROJECT_URL`, since the key never went there. The redirects are now followed one by one: a relative one works (1.x failed on it), and the API key goes along only to OpenProject's own address (the same scheme, host and port as `OPENPROJECT_URL`), never to another, such as the file storage, nor to any address after the download has left OpenProject's, even one back on it. A redirect to OpenProject's own address with credentials in it (`https://user:password@...`), which 1.x followed, is refused with `Internal error`.

**`download_attachment` refuses a `max_inline_chars` below 1 from 2.0** (#448): a call with `0` or a negative value fails with `Invalid input` and downloads nothing, with or without `save_path`. 1.x accepted them: `0` returned only its note that the text was cut (an empty file came back whole), and a negative value the file without its last characters, followed by that note. Pass at least `1`, or leave it out for the default, 50,000 characters.

**`upload_attachment` reports a directory as `file_path` as `Invalid input` from 2.0** (#460): a `file_path` that names a directory, or another file that isn't a regular one (a device, a pipe or a socket), fails with `Invalid input`, saying to pass the path of a file. 1.x failed with `Not found: File not found: <path>`, though the path exists. A path with nothing at it is still `Not found`.

**`download_attachment` refuses a `save_path` outside `OP_MCP_FILES_DIR` whether its directory exists or not, from 2.0** (#460): a `save_path` ending in `/` that names a directory outside the allowed one fails with `Access denied`. 1.x answered `Not found` when that directory didn't exist and `Access denied` when it did, which told a client over HTTP which directories exist on the server. A missing directory inside the allowed one is still `Not found`.

**Coming from the old entry scripts?** `openproject-mcp-fastmcp.py`, `openproject-mcp-http.py` and `openproject-mcp-sse.py` were removed in the first release ([#52](https://github.com/LS-Instruments/op-mcp/issues/52)). Replace `python openproject-mcp-fastmcp.py` with `op-mcp` (see [Connecting an MCP client](#connecting-an-mcp-client-claude-code-claude-desktop) for client configs), and both `python openproject-mcp-http.py` and `python openproject-mcp-sse.py` with `op-mcp --transport http` (op-mcp 2.0 removed SSE). They read the `.env` next to the script; `op-mcp` reads the one in the current directory, or pass `--env-file /path/to/.env`.

The code lives in the `openproject_mcp` package; [CONTRIBUTING.md](https://github.com/LS-Instruments/op-mcp/blob/main/CONTRIBUTING.md#code-layout) describes its layout.

### Claude Desktop and Cowork

From op-mcp 2.0.0, each release comes with a **Claude Desktop extension**, `op-mcp.mcpb`: Desktop installs and starts the server itself, asks for the address and the token in a dialog, and keeps the token in the system's credential store. Cowork sessions use it too. It needs no config file, and no Python or uv of your own.

1. Download [`op-mcp.mcpb`](https://github.com/LS-Instruments/op-mcp/releases/latest/download/op-mcp.mcpb) from the latest release.
2. In Claude Desktop, open **Settings**, choose **Desktop app**, scroll down to **Extensions** and click **Manage**. Drag `op-mcp.mcpb` into that window.
3. Fill in the two fields:
   - **OpenProject address**: your OpenProject's address, such as `https://openproject.example.com`. One copied from a project, a work package, My page, an admin or an API page is cut back to it; from any other page, enter just that address (see [the address](#the-openproject-address)).
   - **OpenProject API token**: your personal [API token](#getting-an-api-key), created at `<your OpenProject address>/my/access_tokens`.
4. Check that the extension is switched on. Its tools are named `mcp__op-mcp__<tool>`.

The first start downloads Python and op-mcp's packages, so it takes a while and needs access to PyPI and GitHub. The packages are the versions the release was built and tested with, the same as in the Docker image and the Claude Code plugin.

- **Remove a manual `openproject` entry** from `claude_desktop_config.json` (see [below](#connecting-an-mcp-client-claude-code-claude-desktop)) if you added one before, or every tool appears twice.
- **Installing uv is recommended**, not required ([Installation](#installation)). Desktop uses a uv it finds on your computer; without one, it downloads its own, older uv, which installs Python 3.14.0 rather than the latest 3.14 release with its security fixes.
- **Intel Macs** aren't supported: the first start fails building cryptography (see [Troubleshooting](#starting-the-server-from-an-mcp-client)).
- **A wrong token or address** shows at the first tool call: a wrong token as `Access denied`, with a hint that names the extension's "OpenProject API token" setting, a wrong address as a connection error, or as `Not found` or `Internal error` with a message naming the extension's "OpenProject address" when a server answers at it (`test_connection` checks both). Change them in the extension's settings, where Desktop lists it.
- **To update**, download the new `op-mcp.mcpb` and drag it into the Extensions window (Settings → Desktop app → Extensions → Manage) the same way; Desktop doesn't update an extension installed from a file. Then check its settings. Only the latest release gets fixes ([docs/versioning.md](https://github.com/LS-Instruments/op-mcp/blob/main/docs/versioning.md#the-claude-desktop-extension)).
- **Organisations** (Team and Enterprise): an Owner can upload a bundle with the organisation's OpenProject address filled in, so members enter only their token, under Organization settings → Connectors. [docs/skill-overlays.md](https://github.com/LS-Instruments/op-mcp/blob/main/docs/skill-overlays.md#a-desktop-extension-with-your-address) says how to build it. Where the organisation turned on the extension allowlist, members can't install a file themselves: they use the organisation's extension, or the manual configuration.
- **To check the file** was built by this repository's release workflow, from `main`: `gh attestation verify op-mcp.mcpb -R LS-Instruments/op-mcp --signer-workflow LS-Instruments/op-mcp/.github/workflows/release.yml --source-ref refs/heads/main` (for a release candidate, `--source-ref refs/tags/v<version>`). The extension isn't signed: Desktop's signature check doesn't work yet, so it shows as unsigned.
- **The skill** isn't part of the extension: see [Claude plugin and skill](#claude-plugin-and-skill).

**Configure op-mcp by hand instead** (the `claude_desktop_config.json` entry [below](#connecting-an-mcp-client-claude-code-claude-desktop)):

- on **Linux**, where Desktop is a beta and the extension isn't offered yet;
- in **third-party deployments** of Desktop (Amazon Bedrock, Google Vertex AI, Microsoft Foundry), which can't install extension files;
- in organisations with the **extension allowlist** that don't provide the extension;
- as the **fallback** when the extension won't install or start. On Windows, if it fails only with a Desktop installed as an MSIX package (for example from the Microsoft Store), the cause may be in Desktop: use the manual configuration and look for an [open issue](https://github.com/LS-Instruments/op-mcp/issues) about it.

### Connecting an MCP client (Claude Code, Claude Desktop)

Both run the server from PyPI with pinned Python and op-mcp versions (see [Run it from PyPI](#run-it-from-pypi-recommended)). Each user needs their own [API key](#getting-an-api-key). For Claude Desktop, [the extension](#claude-desktop-and-cowork) is simpler; the manual configuration below is for the cases listed there.

**Claude Code** (CLI or VS Code extension):

<!-- x-release-please-start-version -->
```bash
claude mcp add -s user openproject \
  -e OPENPROJECT_URL=https://your-instance.openproject.com \
  -e OPENPROJECT_API_KEY=your-api-key \
  -- uvx --python 3.14 op-mcp==2.0.0
```
<!-- x-release-please-end -->

`-s user` makes the server available in all your projects; without it, it's added to the current project only. In Windows PowerShell, write the command on one line without the `\`. Check it with `claude mcp list` (it should say `✓ Connected`). To upgrade, remove it (`claude mcp remove -s user openproject`) and add it again with the new version.

To use a server running with `--transport http` instead, add it by URL with one of its client keys:

```bash
claude mcp add --transport http openproject http://your-server:8000/mcp \
  -H "Authorization: Bearer key-for-alice"
```

`your-server` must be one of the server's `MCP_ALLOWED_HOSTS` (or `localhost`); otherwise every request gets 421.

**Claude Desktop, configured by hand** (its Cowork sessions use the same servers; with [the extension](#claude-desktop-and-cowork) installed, don't add this too): open Settings → Developer → Edit Config. This opens `claude_desktop_config.json` (Windows: `%APPDATA%\Claude\claude_desktop_config.json`; macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`; Linux: `~/.config/Claude/claude_desktop_config.json`). Add the `openproject` entry, next to any servers already under `mcpServers`:

<!-- x-release-please-start-version -->
```json
{
  "mcpServers": {
    "openproject": {
      "command": "/Users/you/.local/bin/uvx",
      "args": ["--python", "3.14", "op-mcp==2.0.0"],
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
- **Published image:** from the first release ([#52](https://github.com/LS-Instruments/op-mcp/issues/52)) every version is also on GHCR as `ghcr.io/ls-instruments/op-mcp` (tags such as `2.1.0`, `2.1` and `latest`; linux/amd64 and linux/arm64). A release candidate, published for testing before its release, gets only its own tag, such as `2.1.0rc1`, never `2.1` or `latest` ([pre-releases](https://github.com/LS-Instruments/op-mcp/blob/main/docs/versioning.md#pre-releases)). Use it in place of `op-mcp` in the run command above and skip the build. To check that an image was built by this repository's release workflow, from `main`: `gh attestation verify oci://ghcr.io/ls-instruments/op-mcp:<version> -R LS-Instruments/op-mcp --signer-workflow LS-Instruments/op-mcp/.github/workflows/release.yml --source-ref refs/heads/main` (for a release candidate, `--source-ref refs/tags/v<version>`). Each release's changes are in its [GitHub release](https://github.com/LS-Instruments/op-mcp/releases) notes and in `CHANGELOG.md`.

### Embedding

To serve op-mcp from your own code or on a hosting platform for MCP servers, use the one supported entry point, the server object **`openproject_mcp.server:mcp`**. It carries every tool, the server instructions and the client-key check, and reads its settings like `op-mcp` does (the environment, then `.env` in the current directory): the server settings when the object is first used, which raises `ConfigurationError` naming any invalid one, and the OpenProject settings when it starts serving. How you serve it is up to you: FastMCP's own ways of running a server (`fastmcp run`, FastMCP Cloud, `mcp.http_app()`) change with each FastMCP major, so op-mcp doesn't document or test them, and its version numbers don't track their changes. Set `MCP_API_KEYS` as for `--transport http`; without it every request is refused. The `Host` and `Origin` checks (see "Which names reach the server") and stateless HTTP are `op-mcp`'s, not the server object's: if you serve it over HTTP yourself, configure your server's own DNS-rebinding protection.

### Available Tools

The full, always-current tool reference is **[docs/tools.md](https://github.com/LS-Instruments/op-mcp/blob/main/docs/tools.md)**: every tool with its description and parameters (types, required/optional, defaults, limits). It is generated from the registered tools, and a test fails if it is out of date:

```bash
uv run python -m openproject_mcp.utils.tool_docs   # regenerate docs/tools.md after changing a tool
```

Tools are grouped by area: connection and permissions, projects, work packages (incl. allowed values and status transitions, hierarchy and relations), time tracking, users and roles, memberships, versions, news, attachments, and sprints and backlog. All tools take flat parameters.

The server also sends every MCP client short **instructions** on how OpenProject behaves across tools (relations, rescheduling, inherited dates, cascading deletes, list defaults); docs/tools.md shows them.

### Claude plugin and skill

From 1.1.0 on, op-mcp comes with a Claude skill, **[openproject-project-management](https://github.com/LS-Instruments/op-mcp/tree/main/plugins/op-mcp/skills/openproject-project-management)**: a working method for managing projects through these tools. It proposes changes before writing them and verifies them after, creates work in the order that keeps dates right, re-runs a plan without duplicates, lists everything a delete takes with it before asking, and builds status reports. Each release of the skill matches the tools of the same op-mcp release.

**Claude Code: the plugin** installs the skill and the MCP server together. It needs [uv](https://docs.astral.sh/uv/) on your `PATH`, because it runs the server with `uvx`, at the op-mcp version of the plugin and with the dependency versions that release was built and tested with: the same versions as in the Docker image.

In a Claude Code session:

```text
/plugin marketplace add LS-Instruments/op-mcp@release
/plugin install op-mcp@op-mcp
```

`/plugin install` asks for the URL and the [API key](#getting-an-api-key), and keeps the key in the system's credential store. Restart Claude Code afterwards. The `release` branch holds the latest release.

Or from a shell, one line at a time (bash or zsh). `read -rs` waits for you to paste the key without showing it, so the key stays out of the shell's history file:

```bash
claude plugin marketplace add LS-Instruments/op-mcp@release
claude plugin install op-mcp@op-mcp --config openproject_url=https://openproject.example.com
read -rs OP_KEY
printf '{"openproject_api_key": "%s"}' "$OP_KEY" | claude plugin configure op-mcp@op-mcp --values-stdin
unset OP_KEY
```

Paste and run these lines one at a time: pasted together, `read` takes the next line as the key, and `configure` then reports that its input "isn't a JSON object of strings". Don't put the key in the command itself (`echo '{"openproject_api_key": …}' | …`): the shell would keep it in its history. Alternatively, write the values to a file, run `claude plugin configure op-mcp@op-mcp --values-stdin < values.json`, and delete the file.

- If you added op-mcp by hand before (`claude mcp add ... openproject`), remove it with `claude mcp remove openproject`, or every tool appears twice.
- With the plugin, the tools are named `mcp__plugin_op-mcp_openproject__<tool>` instead of `mcp__openproject__<tool>`. Update any permission rules that name them.
- Skills uploaded to claude.ai also appear in Claude Code. If you have uploaded the zip below, delete it there, or Claude Code has two copies of the skill, which can be of different versions.
- **Updates** aren't automatic for this marketplace unless you turn them on (`/plugin` → Marketplaces). To update by hand: `claude plugin marketplace update op-mcp`, then `claude plugin update op-mcp@op-mcp`.

**claude.ai and Claude Desktop: the skill alone.** Download [`openproject-project-management.zip`](https://github.com/LS-Instruments/op-mcp/releases/latest/download/openproject-project-management.zip) from the latest release, then in Claude click **Plugins** in the sidebar → **Add** → **Upload plugin** (if the sidebar still shows Customize: Customize → Skills → **+** → Create skill → Upload a skill). Skills need **Create and edit files** on: Settings → Capabilities (**Code execution and file creation** in older versions). In a Team or Enterprise organisation, an owner may have to allow skills first. The skill is written for op-mcp's tools, so the chat needs them too; if OpenProject's own MCP server is connected as well, or instead, the skill says what changes. To update it, delete the skill and upload the new zip.

**Your organisation's conventions** (instance, type and status names, naming, owners) go in a small skill of your own next to this one, not in a changed copy of it: see [Your organisation's conventions on top of the skill](https://github.com/LS-Instruments/op-mcp/blob/main/docs/skill-overlays.md), with an example for a fictional organisation.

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

A kept container's admin API token is created once and cached in `$XDG_CACHE_HOME/op-mcp-test` (by default `~/.cache/op-mcp-test`), in a file only you can read, named after the container; sessions that start together wait for one another instead of each creating one, and a token OpenProject no longer accepts, or one from a container since recreated, is replaced. Each `rails runner` the harness starts in a container boots Rails (about 450 MB), so sessions sharing the container take turns running them, through lock files in the same directory. Delete the directory to forget the cached tokens.

A kept container may be shared by several test sessions, so tests that change an instance-wide setting (such as project-based work package IDs) run only on a container the session started and removes, and are skipped on a kept one. Set `OPENPROJECT_TEST_INSTANCE_SETTINGS=1` when a kept container is yours alone, as in CI; each such test restores the setting.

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

1. **401 Unauthorized**: Check your API key is correct and active (`OPENPROJECT_API_KEY`, or the extension's "OpenProject API token" setting)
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

### Settings

- **`op-mcp: invalid settings: NAME (reason), …`**: the variables named are missing or have a value op-mcp can't use; the reason says what it accepts. The value itself is never shown. Fix it in the environment or in the settings file (`--env-file`, otherwise `.env` in the current directory).
- **`op-mcp: the settings file … is not UTF-8 text`**: save the file as UTF-8.

### Starting the server from an MCP client

- **`error: unrecognized subcommand 'op-mcp==…'`**: the client's `command` points to `uv` (`uv.exe`) instead of `uvx` (`uvx.exe`). Use `uvx`, or keep `uv` and put `"tool", "run"` before the other arguments.
- **`Failed to build cryptography` on an Intel Mac** (asking for Rust or `cargo`): cryptography publishes no ready-made package for Intel Macs, so uv tries to compile it. Intel Macs aren't supported ([#230](https://github.com/LS-Instruments/op-mcp/issues/230)); install a Rust toolchain if you want to try anyway, or run op-mcp from the Docker image.
- **`Failed to build lupa` (or another package), often with a `UnicodeDecodeError`**: uv picked a Python newer than the supported one (3.14), found no ready-made package for it, and tried to compile one. Add `--python 3.14` before `op-mcp==…`, as in the examples above, and restart the client. Further information: [#207](https://github.com/LS-Instruments/op-mcp/issues/207).
- **The Claude Code plugin's server doesn't start, and uv says "No solution found" or can't find a version of a dependency**: the plugin pins every dependency at the version its release was tested with, and PyPI no longer serves that version. Update the plugin (see [Claude plugin and skill](#claude-plugin-and-skill)); if the newest release is still affected, [open an issue](https://github.com/LS-Instruments/op-mcp/issues). Until it is fixed, `uvx --python 3.14 op-mcp==…` as in [Connecting an MCP client](#connecting-an-mcp-client-claude-code-claude-desktop) resolves the dependencies afresh.
- **The Claude Desktop extension's first start fails or times out**: it downloads Python and op-mcp's packages from GitHub and PyPI, which a firewall or proxy may block. Desktop's logs (Settings → Developer → Open Logs Folder) show uv's error. The manual configuration is the fallback (see [Claude Desktop and Cowork](#claude-desktop-and-cowork)).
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

How a change goes from an issue to a release, written and reviewed by Claude Code agents with maintainers at the gates: [docs/how-it-is-built.md](https://github.com/LS-Instruments/op-mcp/blob/main/docs/how-it-is-built.md).

## License

MIT License: see [LICENSE](https://github.com/LS-Instruments/op-mcp/blob/main/LICENSE). This is a fork of [AndyEverything/openproject-mcp-server](https://github.com/AndyEverything/openproject-mcp-server), which declares the MIT License; [NOTICE](https://github.com/LS-Instruments/op-mcp/blob/main/NOTICE) records the provenance and credits the upstream authors and contributors.

## Acknowledgments

- Built for the [Model Context Protocol](https://modelcontextprotocol.io/)
- Integrates with [OpenProject](https://www.openproject.org/)
- Inspired by the MCP community

## Support

- 🐛 Issues: [GitHub Issues](https://github.com/LS-Instruments/op-mcp/issues)
- 🗺️ Plan: the [release milestones](https://github.com/LS-Instruments/op-mcp/milestones) and the [op-mcp roadmap](https://github.com/orgs/LS-Instruments/projects/1) project
