# Upgrading from op-mcp 1.x to 2.0

op-mcp 2.0.0 (2026-12-10) changes what some 1.x setups do. This page lists every change you may notice, by what it affects; each release's full list is in [CHANGELOG.md](../CHANGELOG.md) and its [GitHub release](https://github.com/LS-Instruments/op-mcp/releases) notes.

In short: op-mcp 2.0 removes the SSE transport, `FASTMCP_SERVER_AUTH` and running the server through FastMCP's own tools (#281), and its HTTP server listens on `127.0.0.1`, checks host names and is stateless (#280).

## Settings

op-mcp 2.0 checks every setting when it starts, on every transport (#279). Settings 1.x accepted, ignored or read differently now stop it with one line naming the variable:

- an `MCP_API_KEYS` entry that isn't `key:Name` (it was skipped);
- `MCP_ALLOW_UNAUTHENTICATED` other than `1`, `0` or empty: `true` or `yes` meant "off" and now stop the server;
- an `OPENPROJECT_PROXY` that isn't `http://host[:port]` or `https://host[:port]`;
- an `OPENPROJECT_URL` with a user name, with or without a password (`https://user:password@openproject.example.com`, #437): 1.x started, then failed every call, since op-mcp also sends the API key. Remove them: the API key is the only credential op-mcp uses (a proxy's own credentials stay in `OPENPROJECT_PROXY`);
- an `MCP_HTTP_HOST` or `--host` with a scheme, a path or a port, and an `MCP_HTTP_PORT` or `--port` outside 0-65535, also over stdio, where they used to be ignored;
- an `OP_MCP_FILES_DIR` that doesn't exist when the server starts (each file call used to fail);
- names in lower or mixed case: `openproject_url` or `log_level` used to work and are now ignored.

The settings file (`--env-file`, or `.env`) now sets op-mcp's settings only (#279). 1.x copied the whole file into the process environment, so a `SSL_CERT_FILE`, `SSL_CERT_DIR`, `FORWARDED_ALLOW_IPS` or (with `--env-file`) `FASTMCP_*` in it reached OpenSSL, uvicorn or FastMCP. Set those in the environment instead (`docker run -e`, or Docker's own `--env-file`); op-mcp's warning names the ones it finds in the file.

**`OPENPROJECT_URL` is read more leniently from 2.0** (#203, see [the address](https://github.com/LS-Instruments/op-mcp/blob/main/README.md#the-openproject-address)): an address without a scheme gets `https://` (1.x refused it), and an address is cut before the first OpenProject page in its path (`projects`, `work_packages`, `my`, `admin` or `api`), losing its query and fragment. 1.x used such an address as given, so an OpenProject installed under a sub-path with one of those names (`https://example.com/projects`) can't be used from 2.0. An address with a space in its host now stops the server. op-mcp logs the address it uses at start-up.

## Answers and errors

**An answer that isn't JSON is an error from 2.0** (#203): when the address answers a request with success but with something other than OpenProject's JSON object, such as an HTML sign-in or error page, a JSON array or a bare string, or answers a read with no body at all, the call fails with `Internal error`, naming `OPENPROJECT_URL`. 1.x read such an answer as an empty result, so a read could succeed with nothing in it. Reading one of OpenProject's forms is a read too, though it goes over POST (#424): `get_work_package_allowed_values`, `list_time_entry_activities` and the form `create_work_package` reads first, where 1.x read an empty form: no allowed values, no activities, or a work package created without the form. A delete may still answer with no body (its `204 No Content`), but a create (#424) or an update (#431) may not: one whose success answer holds no item, no body or no ID, fails with `Internal error`, saying the item may have been created or changed and how to check it, where 1.x reported a success with no ID or empty fields (`Work package #None created successfully!`, `Work package #None updated successfully!`, `Name: N/A`). After such an error from a tool that writes, check whether the change was made before retrying. `check_permissions` reports a failed request with its category too, like every other tool (`Access denied` for a wrong token); 1.x reported every failure as `OpenProject error: OpenProject returned no information about this API key`.

**A download redirected to a web page is an error from 2.0** (#421): when OpenProject sends `download_attachment` on to where it stores the file, such as an external file storage, and that address answers with a web page (a sign-in or error page) for a file that isn't one, the call fails with `Internal error`, naming only that address's scheme and host, whatever the page's status. 1.x returned the page as the attachment's content, or, with an error status, reported it as OpenProject's (`Access denied` with the API key's hint, for example). An error from that address that isn't a page, such as a storage's XML `403` for an expired link, keeps the category of its status (`Access denied`, `Not found`, ...), but its message names only the address's scheme and host: no longer the answer's body, nor OpenProject's hints about the API key, permissions or `OPENPROJECT_URL`, since the key never went there. The redirects are now followed one by one: a relative one works (1.x failed on it), and the API key goes along only to OpenProject's own address (the same scheme, host and port as `OPENPROJECT_URL`), never to another, such as the file storage, nor to any address after the download has left OpenProject's, even one back on it. A redirect to OpenProject's own address with credentials in it (`https://user:password@...`), which 1.x followed, is refused with `Internal error`.

**`download_attachment` refuses a `max_inline_chars` below 1 from 2.0** (#448): a call with `0` or a negative value fails with `Invalid input` and downloads nothing, with or without `save_path`. 1.x accepted them: `0` returned only its note that the text was cut (an empty file came back whole), and a negative value the file without its last characters, followed by that note. Pass at least `1`, or leave it out for the default, 50,000 characters.

**`upload_attachment` reports a directory as `file_path` as `Invalid input` from 2.0** (#460): a `file_path` that names a directory, or another file that isn't a regular one (a device, a pipe or a socket), fails with `Invalid input`, saying to pass the path of a file. 1.x failed with `Not found: File not found: <path>`, though the path exists. A path with nothing at it is still `Not found`.

**`download_attachment` refuses a `save_path` outside `OP_MCP_FILES_DIR` whether its directory exists or not, from 2.0** (#460): a `save_path` ending in `/` that names a directory outside the allowed one fails with `Access denied`. 1.x answered `Not found` when that directory didn't exist and `Access denied` when it did, which told a client over HTTP which directories exist on the server. A missing directory inside the allowed one is still `Not found`.

## The HTTP server

These changes matter only if you run op-mcp as an HTTP server ([docs/http-server.md](http-server.md)).

op-mcp 2.0 removes three things (#281):

- **The SSE transport** (`--transport sse`), which the MCP specification deprecated in 2025-03-26. Use `--transport http`, MCP's streamable HTTP, and point clients at `http://<host>:<port>/mcp`.
- **`FASTMCP_SERVER_AUTH`**, see [Authentication](http-server.md#authentication). Use `MCP_API_KEYS`.
- **Running the server through FastMCP's own tools**: `fastmcp run`, FastMCP Cloud and `mcp.http_app()` are no longer documented or supported. Use `op-mcp --transport http` or the Docker image; code that serves the server itself uses the one supported entry point (see [Embedding](http-server.md#embedding)).

**HTTP listens on `127.0.0.1` and checks names from 2.0** (#280): `op-mcp --transport http` listens on `127.0.0.1` by default (1.x: `0.0.0.0`). A server for other machines sets `MCP_HTTP_HOST=0.0.0.0` (or `--host`) and `MCP_ALLOWED_HOSTS`, the names its clients use; without the list, `op-mcp` refuses to start on any address other than loopback, the Docker image included. Requests for other names get 421, and browser requests from other sites 403 (see [Which names reach the server](http-server.md#which-names-reach-the-server)).

**HTTP is stateless from 2.0** (#280): `op-mcp --transport http` and the Docker image assign no `Mcp-Session-Id` and accept requests without one, and `GET /mcp` (the stream for messages the server would send outside a call) and `DELETE /mcp` (ending a session) answer 405; `GET` does so before the client key is checked. MCP clients need no change: sessions are optional in the 2025-11-25 protocol and gone in 2026-07-28, and op-mcp sends nothing outside a call. Replicas behind a load balancer need no session affinity. `FASTMCP_STATELESS_HTTP` doesn't change this.

Two command-line values are now taken as given (#279):

- `--host ""` listens on every interface, IPv4 and IPv6, even when `MCP_HTTP_HOST` is set; 1.x fell back to `MCP_HTTP_HOST`, or `0.0.0.0` (IPv4 only);
- `--port 0` picks a free port; 1.x fell back to `MCP_HTTP_PORT`, or 8000.

## The old entry scripts

`openproject-mcp-fastmcp.py`, `openproject-mcp-http.py` and `openproject-mcp-sse.py` were removed in the first release ([#52](https://github.com/LS-Instruments/op-mcp/issues/52)). Replace `python openproject-mcp-fastmcp.py` with `op-mcp` (see [Connecting an MCP client](https://github.com/LS-Instruments/op-mcp/blob/main/README.md#connecting-an-mcp-client-claude-code-claude-desktop) for client configs), and both `python openproject-mcp-http.py` and `python openproject-mcp-sse.py` with `op-mcp --transport http` (op-mcp 2.0 removed SSE). They read the `.env` next to the script; `op-mcp` reads the one in the current directory, or pass `--env-file /path/to/.env`.
