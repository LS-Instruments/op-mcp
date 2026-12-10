# Running op-mcp as an HTTP server

Most people run op-mcp on their own machine: Claude Desktop, Claude Code or the plugin starts it over stdio, and nothing on this page applies ([README](https://github.com/LS-Instruments/op-mcp/blob/main/README.md#installation)).

op-mcp can also serve MCP's streamable HTTP, to many clients at once, each with its own entry in `MCP_API_KEYS`. But every client acts as the **one OpenProject user** who owns the server's API key (`OPENPROJECT_API_KEY`): OpenProject sees that user, and that user's permissions apply, whoever the client is. A shared deployment is therefore a service account: a team bot, an automation, an agent platform, or one person reaching op-mcp from another machine. For several people each acting as themselves, OpenProject's own MCP server (OpenProject 18 or later) fits better: see [op-mcp and OpenProject's own MCP server](https://github.com/LS-Instruments/op-mcp/blob/main/README.md#op-mcp-and-openprojects-own-mcp-server).

## Starting it

```bash
op-mcp --transport http --port 8000        # an HTTP server, for several clients (on 127.0.0.1 by default)
```

The README says how to [install](https://github.com/LS-Instruments/op-mcp/blob/main/README.md#installation) and [run](https://github.com/LS-Instruments/op-mcp/blob/main/README.md#running-the-server) `op-mcp`, and how to [configure](https://github.com/LS-Instruments/op-mcp/blob/main/README.md#configure) its OpenProject address and API key. To run it in a container, see [Docker](#docker).

## Settings

These settings are for the HTTP server; the others, and how op-mcp reads them, are in the README's [Environment Variables](https://github.com/LS-Instruments/op-mcp/blob/main/README.md#environment-variables).

| Variable | Required | Description | Example |
|----------|----------|-------------|---------|
| `MCP_API_KEYS` | HTTP only | Client keys for the HTTP transport, comma-separated `key:Name` pairs (see [Authentication](#authentication)); an entry that isn't `key:Name` stops the server | `key1:Alice,key2:Bob` |
| `MCP_ALLOW_UNAUTHENTICATED` | No | `1` runs the HTTP transport without client keys, on purpose; `0` or empty: off. Any other value (`true`, `yes`) stops the server | `1` |
| `MCP_HTTP_HOST`, `MCP_HTTP_PORT` | No | Default address for `--transport http` (`--host`, `--port` override them; default `127.0.0.1`, `8000`). The host is an IP address or a name, without a scheme, path or port; empty listens on every interface, IPv4 and IPv6. Any address other than loopback also needs `MCP_ALLOWED_HOSTS`. The port is 0 to 65535; 0 picks a free port, empty means 8000 | `0.0.0.0`, `8000` |
| `MCP_ALLOWED_HOSTS` | HTTP off loopback | The host names clients use to reach the HTTP server (see [Which names reach the server](#which-names-reach-the-server)). Comma-separated: names, IP addresses (IPv6 in brackets or bare), `*` alone, or `*.` before a name; no scheme, path or port. A malformed entry stops the server, on every transport | `mcp.example.com,*.corp.example` |
| `OP_MCP_FILES_DIR` | No | The one directory the attachment tools may read from and write to when the server is reached over HTTP (see [Files on the server](#files-on-the-server)); also confines them over stdio when set. It must exist when the server starts; a relative path is relative to the directory it starts in | `/srv/op-mcp/files` |

## Authentication

The network transport (HTTP) exposes every tool, acting with your OpenProject API key, to anyone who can reach the server. It therefore requires client keys and refuses to start without them:

```bash
export MCP_API_KEYS="key-for-alice:Alice,key-for-bob:Bob"   # or put the line, without export, in the .env file
op-mcp --transport http
```

Clients send one key as `Authorization: Bearer <key>` (or `X-API-Key: <key>`); anything else gets HTTP 401. To run without authentication on purpose (local testing, or a platform that already authenticates users in front of the server), set `MCP_ALLOW_UNAUTHENTICATED=1`. The stdio transport is a local process and needs no keys.

The check is part of the server itself, so it applies however the server is served: by `op-mcp`, the Docker image, or your own code serving the entry point `openproject_mcp.server:mcp` (see [Embedding](#embedding)). Served by anything other than `op-mcp` without `MCP_API_KEYS`, the server starts but answers every request with 401 (and logs why) until keys are set. The keys are read from the environment or the same `.env` file as the other settings. If something in front of the server uses the `Authorization` header for its own authentication, clients send their key as `X-API-Key: <key>` instead. Only `GET /health` is open without a key.

FastMCP's own authentication (`FASTMCP_SERVER_AUTH`) is not supported from op-mcp 2.0: FastMCP 4 no longer reads it. If it is still set without `MCP_API_KEYS`, `op-mcp` refuses to start over HTTP, and a server run another way rejects every request, even with `MCP_ALLOW_UNAUTHENTICATED=1`; set `MCP_API_KEYS` instead. In order: `MCP_API_KEYS`, then `MCP_ALLOW_UNAUTHENTICATED=1` (no authentication), otherwise every request is rejected.

## Which names reach the server

A web page in your browser could otherwise talk to the server: by DNS rebinding (a site points its own name at your server's address) or by posting to it from another site. Every request, `/health` included, is therefore checked before its client key:

- Its `Host` header must be `localhost`, `127.0.0.1`, `::1`, the address it arrived on, or a name in `MCP_ALLOWED_HOSTS`; otherwise it gets **421 Misdirected Request**. The port isn't checked, nor is `X-Forwarded-Host`, and a trailing dot (`mcp.example.com.`) is ignored.
- A request with an `Origin` header (only browsers send one) must come from the server's own origin, or from a page on this machine (`localhost`, 127.0.0.0/8 or `::1`) to a loopback address; otherwise it gets **403 Forbidden Origin**.

`op-mcp --transport http` listens on `127.0.0.1` by default and then needs nothing more. To serve other machines, listen on another address (`MCP_HTTP_HOST=0.0.0.0` or `--host`) and list the names clients use: without `MCP_ALLOWED_HOSTS` the server refuses to start.

```bash
export MCP_ALLOWED_HOSTS="mcp.example.com,*.corp.example"   # names, IP addresses, or *.<domain>
op-mcp --transport http --host 0.0.0.0
```

`MCP_ALLOWED_HOSTS=*` accepts any `Host`, for a proxy in front that already decides which names reach the server. The `Origin` check stays: a browser request whose name only `*` admits gets 403, so list a name as well (`*,mcp.example.com`) if browser pages on that name must reach the server. `FASTMCP_HTTP_HOST_ORIGIN_PROTECTION`, `FASTMCP_HTTP_ALLOWED_HOSTS` and `FASTMCP_HTTP_ALLOWED_ORIGINS` don't change these checks.

## Files on the server

`upload_attachment` (`file_path`) and `download_attachment` (`save_path`) read and write files on the machine the server runs on. Over stdio that's your own machine, and any path works. Over HTTP a remote client must not reach the server's files (its `.env` holds your OpenProject API key), so these paths are refused unless you set `OP_MCP_FILES_DIR` to one directory. Paths then stay inside it: a relative path is relative to it, and `..` or a symlink pointing out is refused. Downloads replace the file name rather than write through it, so a symlink or hard link there can't redirect them, and a hard-linked file isn't uploaded while paths are confined.

## Connecting a client

To use a server running with `--transport http`, add it by URL with one of its client keys, here in Claude Code:

```bash
claude mcp add --transport http openproject http://your-server:8000/mcp \
  -H "Authorization: Bearer key-for-alice"
```

`your-server` must be one of the server's `MCP_ALLOWED_HOSTS` (or `localhost`); otherwise every request gets 421.

## Docker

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

MCP clients connect to `http://your-server:8000/mcp` with `Authorization: Bearer key-for-alice` (see [Connecting a client](#connecting-a-client)). Without `MCP_API_KEYS` the container exits with "Refusing to start without authentication", and without `MCP_ALLOWED_HOSTS` with "Refusing to start: listening on 0.0.0.0 needs MCP_ALLOWED_HOSTS".

- **Allowed hosts:** list every name, and every address of the Docker host, that clients put in the URL: requests arrive on the container's own address, so the Docker host's address is not allowed by itself. Published on loopback only (`-p 127.0.0.1:8000:8000`), `MCP_ALLOWED_HOSTS=localhost` is enough.

- **Health:** `GET /health` answers `{"status":"ok"}` without a client key, and the image's `HEALTHCHECK` uses it, so `docker ps` shows `healthy`. It checks that the server is up, not that OpenProject is reachable (the `test_connection` tool does that).
- **Port:** to publish on another host port, change only `-p`, e.g. `-p 9000:8000`. To change the port inside the container, set `-e MCP_HTTP_PORT=9000` and publish that port, `-p 9000:9000`; the healthcheck follows the variable.
- **Arguments:** anything after the image name replaces the default `--transport http`; without it the server would start on stdio and exit at once. Prefer the environment variables (`MCP_HTTP_PORT`, `LOG_LEVEL`, ...) to arguments.
- **TLS:** the server speaks plain HTTP; put it behind a reverse proxy that terminates HTTPS when clients reach it over a network.
- **Behind a reverse proxy:** the server checks the `Host` the proxy sends. Caddy and Traefik pass the client's on; nginx needs `proxy_set_header Host $host;`. Otherwise list the name the proxy uses for the server (e.g. `op-mcp`). A browser page served over HTTPS by the proxy gets 403 unless the proxy's `X-Forwarded-Proto` is trusted (uvicorn's `FORWARDED_ALLOW_IPS`): the server sees `http`.
- **Published image:** from the first release ([#52](https://github.com/LS-Instruments/op-mcp/issues/52)) every version is also on GHCR as `ghcr.io/ls-instruments/op-mcp` (tags such as `2.1.0`, `2.1` and `latest`; linux/amd64 and linux/arm64). A release candidate, published for testing before its release, gets only its own tag, such as `2.1.0rc1`, never `2.1` or `latest` ([pre-releases](versioning.md#pre-releases)). Use it in place of `op-mcp` in the run command above and skip the build. To check that an image was built by this repository's release workflow, from `main`: `gh attestation verify oci://ghcr.io/ls-instruments/op-mcp:<version> -R LS-Instruments/op-mcp --signer-workflow LS-Instruments/op-mcp/.github/workflows/release.yml --source-ref refs/heads/main` (for a release candidate, `--source-ref refs/tags/v<version>`). Each release's changes are in its [GitHub release](https://github.com/LS-Instruments/op-mcp/releases) notes and in `CHANGELOG.md`.

## Embedding

To serve op-mcp from your own code or on a hosting platform for MCP servers, use the one supported entry point, the server object **`openproject_mcp.server:mcp`**. It carries every tool, the server instructions and the client-key check, and reads its settings like `op-mcp` does (the environment, then `.env` in the current directory): the server settings when the object is first used, which raises `ConfigurationError` naming any invalid one, and the OpenProject settings when it starts serving. How you serve it is up to you: FastMCP's own ways of running a server (`fastmcp run`, FastMCP Cloud, `mcp.http_app()`) change with each FastMCP major, so op-mcp doesn't document or test them, and its version numbers don't track their changes. Set `MCP_API_KEYS` as for `--transport http`; without it every request is refused. The `Host` and `Origin` checks (see [Which names reach the server](#which-names-reach-the-server)) and stateless HTTP are `op-mcp`'s, not the server object's: if you serve it over HTTP yourself, configure your server's own DNS-rebinding protection.

## Upgrading from 1.x

These are the changes in op-mcp 2.0 for the HTTP server. The others, for every transport, are in the README, under [Running the server](https://github.com/LS-Instruments/op-mcp/blob/main/README.md#running-the-server).

op-mcp 2.0 removes three things (#281):

- **The SSE transport** (`--transport sse`), which the MCP specification deprecated in 2025-03-26. Use `--transport http`, MCP's streamable HTTP, and point clients at `http://<host>:<port>/mcp`.
- **`FASTMCP_SERVER_AUTH`**, see [Authentication](#authentication). Use `MCP_API_KEYS`.
- **Running the server through FastMCP's own tools**: `fastmcp run`, FastMCP Cloud and `mcp.http_app()` are no longer documented or supported. Use `op-mcp --transport http` or the Docker image; code that serves the server itself uses the one supported entry point (see [Embedding](#embedding)).

**HTTP listens on `127.0.0.1` and checks names from 2.0** (#280): `op-mcp --transport http` listens on `127.0.0.1` by default (1.x: `0.0.0.0`). A server for other machines sets `MCP_HTTP_HOST=0.0.0.0` (or `--host`) and `MCP_ALLOWED_HOSTS`, the names its clients use; without the list, `op-mcp` refuses to start on any address other than loopback, the Docker image included. Requests for other names get 421, and browser requests from other sites 403 (see [Which names reach the server](#which-names-reach-the-server)).

**HTTP is stateless from 2.0** (#280): `op-mcp --transport http` and the Docker image assign no `Mcp-Session-Id` and accept requests without one, and `GET /mcp` (the stream for messages the server would send outside a call) and `DELETE /mcp` (ending a session) answer 405; `GET` does so before the client key is checked. MCP clients need no change: sessions are optional in the 2025-11-25 protocol and gone in 2026-07-28, and op-mcp sends nothing outside a call. Replicas behind a load balancer need no session affinity. `FASTMCP_STATELESS_HTTP` doesn't change this.

Two command-line values are now taken as given (#279):

- `--host ""` listens on every interface, IPv4 and IPv6, even when `MCP_HTTP_HOST` is set; 1.x fell back to `MCP_HTTP_HOST`, or `0.0.0.0` (IPv4 only);
- `--port 0` picks a free port; 1.x fell back to `MCP_HTTP_PORT`, or 8000.
